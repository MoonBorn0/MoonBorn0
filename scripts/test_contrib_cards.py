"""Offline unit tests for scripts/contrib_cards.py (standard library only)."""

from __future__ import annotations

from datetime import date, timedelta
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import xml.etree.ElementTree as ET

SCRIPT_PATH = Path(__file__).resolve().parent / "contrib_cards.py"

_SPEC = importlib.util.spec_from_file_location("moonborn_contrib_cards", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
contrib_cards = importlib.util.module_from_spec(_SPEC)
sys.modules["moonborn_contrib_cards"] = contrib_cards
_SPEC.loader.exec_module(contrib_cards)

SVG_NS = "{http://www.w3.org/2000/svg}"


def _make_days(
    counts: list[int],
    end: date = date(2026, 12, 11),
) -> list[tuple[str, int]]:
    start = end - timedelta(days=len(counts) - 1)
    return [((start + timedelta(days=i)).isoformat(), c) for i, c in enumerate(counts)]


def _sample_year(end: date = date(2026, 12, 11)) -> list[tuple[str, int]]:
    counts: list[int] = []
    for i in range(371):
        if i == 355:
            counts.append(47)
        elif i % 5 == 0:
            counts.append(0)
        else:
            counts.append((i * 7) % 19 + 1)
    return _make_days(counts, end=end)


class _FakeResponse:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> bool:
        return False


class TestComputeStats(unittest.TestCase):
    def test_totals_active_days_average_best_day_and_positive_change(self) -> None:
        prev_counts = [2] * 30  # sum = 60
        curr_counts = [1] * 20 + [0] * 5 + [10, 25, 0, 15, 20]  # sum = 90, len = 30
        days = _make_days(prev_counts + curr_counts, end=date(2026, 12, 11))

        stats = contrib_cards.compute_stats(days, 30)
        self.assertEqual(stats["total"], 90)
        self.assertEqual(stats["active_days"], 24)
        self.assertEqual(stats["daily_avg"], 3.0)
        self.assertEqual(stats["best_day"], ("2026-12-08", 25))
        self.assertEqual(stats["current_streak"], 2)
        self.assertEqual(stats["longest_streak"], 20)
        self.assertEqual(stats["previous_total"], 60)
        self.assertEqual(stats["change_pct"], 50.0)
        self.assertEqual(stats["end_date"], "2026-12-11")

    def test_negative_change_percent(self) -> None:
        days = _make_days([4] * 30 + [3] * 30)
        stats = contrib_cards.compute_stats(days, 30)
        self.assertEqual(stats["previous_total"], 120)
        self.assertEqual(stats["total"], 90)
        self.assertEqual(stats["change_pct"], -25.0)

    def test_change_percent_none_when_previous_total_is_zero(self) -> None:
        days = _make_days([0] * 30 + [2] * 30)
        stats = contrib_cards.compute_stats(days, 30)
        self.assertEqual(stats["previous_total"], 0)
        self.assertIsNone(stats["change_pct"])

    def test_change_percent_none_when_previous_period_incomplete(self) -> None:
        days = _make_days([1] * 371)
        stats = contrib_cards.compute_stats(days, 365)
        self.assertEqual(stats["total"], 365)
        self.assertEqual(stats["previous_total"], 0)
        self.assertIsNone(stats["change_pct"])

    def test_change_percent_computed_for_365_with_two_full_years(self) -> None:
        days = _make_days([2] * 365 + [3] * 365)
        stats = contrib_cards.compute_stats(days, 365)
        self.assertEqual(stats["previous_total"], 730)
        self.assertEqual(stats["total"], 1095)
        self.assertEqual(stats["change_pct"], 50.0)

    def test_streaks_including_latest_day_zero_rule(self) -> None:
        active_today = _make_days([0] * 26 + [2, 3, 4, 1])
        self.assertEqual(contrib_cards.compute_stats(active_today, 30)["current_streak"], 4)

        zero_today_active_yesterday = _make_days([0] * 25 + [2, 3, 4, 1, 0])
        stats_yday = contrib_cards.compute_stats(zero_today_active_yesterday, 30)
        self.assertEqual(stats_yday["current_streak"], 4)
        self.assertEqual(stats_yday["longest_streak"], 4)

        two_zeros_at_end = _make_days([0] * 24 + [2, 3, 4, 1, 0, 0])
        stats_broken = contrib_cards.compute_stats(two_zeros_at_end, 30)
        self.assertEqual(stats_broken["current_streak"], 0)
        self.assertEqual(stats_broken["longest_streak"], 4)

    def test_longest_streak_is_within_period(self) -> None:
        prev_30 = [5] * 25 + [0] * 5
        curr_30 = [0] * 10 + [1, 2, 3, 4, 5] + [0] * 12 + [1, 2, 0]
        days = _make_days(prev_30 + curr_30)
        stats = contrib_cards.compute_stats(days, 30)
        self.assertEqual(stats["longest_streak"], 5)
        self.assertEqual(stats["current_streak"], 2)

    def test_daily_avg_rounded_to_one_decimal(self) -> None:
        days = _make_days([1] * 10 + [0] * 20)
        stats = contrib_cards.compute_stats(days, 30)
        self.assertEqual(stats["daily_avg"], 0.3)

    def test_all_zero_days(self) -> None:
        days = _make_days([0] * 60, end=date(2026, 12, 11))
        stats = contrib_cards.compute_stats(days, 30)
        self.assertEqual(stats["total"], 0)
        self.assertEqual(stats["active_days"], 0)
        self.assertEqual(stats["current_streak"], 0)
        self.assertEqual(stats["longest_streak"], 0)
        self.assertEqual(stats["daily_avg"], 0.0)
        self.assertEqual(stats["best_day"], ("2026-12-11", 0))
        self.assertIsNone(stats["change_pct"])

    def test_unsorted_input_days_produces_same_stats(self) -> None:
        days = _sample_year()
        expected = contrib_cards.compute_stats(days, 90)
        reversed_stats = contrib_cards.compute_stats(list(reversed(days)), 90)
        self.assertEqual(reversed_stats, expected)


class TestRenderCard(unittest.TestCase):
    def test_all_six_variants_parse_xml_and_satisfy_svg_constraints(self) -> None:
        days = _sample_year(end=date(2026, 12, 11))

        for period in (30, 90, 365):
            for theme in ("dark", "light"):
                with self.subTest(period=period, theme=theme):
                    svg = contrib_cards.render_card(days, period, theme)
                    root = ET.fromstring(svg)

                    self.assertEqual(root.tag, f"{SVG_NS}svg")
                    self.assertEqual(root.attrib.get("width"), "840")
                    self.assertEqual(root.attrib.get("height"), "300")

                    # Accessibility elements.
                    title_el = root.find(f"{SVG_NS}title")
                    desc_el = root.find(f"{SVG_NS}desc")
                    self.assertIsNotNone(title_el)
                    self.assertIsNotNone(desc_el)
                    assert title_el is not None and title_el.text is not None
                    assert desc_el is not None and desc_el.text is not None
                    self.assertIn(f"last {period} days", title_el.text)
                    self.assertIn("active days", title_el.text)

                    # Animations play for every viewer (owner's choice).
                    self.assertIn("@keyframes", svg)
                    self.assertNotIn("prefers-reduced-motion", svg)

                    # GitHub <img> SVG safety constraints.
                    lower = svg.lower()
                    self.assertNotIn("<script", lower)
                    self.assertNotIn("foreignobject", lower)
                    self.assertNotIn(":hover", lower)
                    without_ns = svg.replace("http://www.w3.org/2000/svg", "")
                    self.assertNotIn("http", without_ns.lower())

                    # Header & best day text.
                    self.assertIn(f"Last {period} days", svg)
                    self.assertIn("Updated 2026-12-11", svg)
                    self.assertIn("47 · Nov 26", svg)

                    # Theme palette colors.
                    palette = contrib_cards.PALETTES[theme]
                    self.assertIn(palette["bg"], svg)
                    self.assertIn(palette["panel"], svg)
                    self.assertIn(palette["border"], svg)

                    rects = root.findall(f".//{SVG_NS}rect")
                    if period in (30, 90):
                        bars = [
                            r
                            for r in rects
                            if "bar" in r.attrib.get("class", "").split()
                        ]
                        self.assertEqual(len(bars), period)
                        best_bars = [
                            r
                            for r in bars
                            if "best-bar" in r.attrib.get("class", "").split()
                        ]
                        self.assertEqual(len(best_bars), 1)
                        self.assertEqual(best_bars[0].attrib.get("data-date"), "2026-11-26")
                        self.assertIn("stroke", best_bars[0].attrib)

                        zero_bars = [
                            r
                            for r in bars
                            if r.attrib.get("data-count") == "0"
                        ]
                        self.assertGreater(len(zero_bars), 0)
                        for zb in zero_bars:
                            self.assertAlmostEqual(float(zb.attrib["height"]), 2.0)
                    else:
                        cells = [
                            r
                            for r in rects
                            if "cell" in r.attrib.get("class", "").split()
                        ]
                        self.assertEqual(len(cells), 365)
                        best_cells = [
                            r
                            for r in cells
                            if "best-cell" in r.attrib.get("class", "").split()
                        ]
                        self.assertEqual(len(best_cells), 1)
                        self.assertEqual(best_cells[0].attrib.get("data-date"), "2026-11-26")
                        self.assertIn("stroke", best_cells[0].attrib)

                        # All 5 quartile intensity levels used across the synthetic year.
                        used_fills = {r.attrib["fill"] for r in cells}
                        self.assertEqual(used_fills, set(palette["levels"]))

                        # Month labels present.
                        for month in ("Jan", "Jun", "Dec"):
                            self.assertIn(f">{month}<", svg)

                        # 371 days has no full previous 365-day period -> delta omitted.
                        self.assertNotIn("▲", svg)
                        self.assertNotIn("▼", svg)

    def test_change_indicator_shown_for_up_and_down_and_omitted_for_none(self) -> None:
        up_days = _make_days([2] * 30 + [4] * 30)
        up_svg = contrib_cards.render_card(up_days, 30, "dark")
        self.assertIn("▲ 100%", up_svg)
        self.assertIn(contrib_cards.PALETTES["dark"]["up"], up_svg)

        down_days = _make_days([4] * 30 + [2] * 30)
        down_svg = contrib_cards.render_card(down_days, 30, "light")
        self.assertIn("▼ 50%", down_svg)
        self.assertIn(contrib_cards.PALETTES["light"]["down"], down_svg)

        none_days = _make_days([0] * 30 + [4] * 30)
        none_svg = contrib_cards.render_card(none_days, 30, "dark")
        self.assertNotIn("▲", none_svg)
        self.assertNotIn("▼", none_svg)

    def test_all_zero_data_renders_valid_svg_for_all_variants(self) -> None:
        zero_days = _make_days([0] * 371)
        for period in (30, 90, 365):
            for theme in ("dark", "light"):
                svg = contrib_cards.render_card(zero_days, period, theme)
                root = ET.fromstring(svg)
                self.assertEqual(root.tag, f"{SVG_NS}svg")

    def test_render_card_is_deterministic(self) -> None:
        days = _sample_year()
        for period in (30, 90, 365):
            for theme in ("dark", "light"):
                first = contrib_cards.render_card(days, period, theme)
                second = contrib_cards.render_card(days, period, theme)
                self.assertEqual(first, second)

    def test_invalid_arguments_raise_value_error(self) -> None:
        days = _sample_year()
        with self.assertRaises(ValueError):
            contrib_cards.render_card(days, 14, "dark")
        with self.assertRaises(ValueError):
            contrib_cards.render_card(days, 30, "sepia")
        with self.assertRaises(ValueError):
            contrib_cards.render_card([], 30, "dark")


class TestFetchAndMain(unittest.TestCase):
    def test_fetch_calendar_posts_graphql_query_and_sorts_days(self) -> None:
        payload = {
            "data": {
                "user": {
                    "contributionsCollection": {
                        "contributionCalendar": {
                            "weeks": [
                                {
                                    "contributionDays": [
                                        {"date": "2026-12-11", "contributionCount": 9},
                                        {"date": "2026-12-09", "contributionCount": 0},
                                    ]
                                },
                                {
                                    "contributionDays": [
                                        {"date": "2026-12-10", "contributionCount": 4},
                                    ]
                                },
                            ]
                        }
                    }
                }
            }
        }
        captured_requests: list = []

        def fake_urlopen(req, timeout=20):
            captured_requests.append(req)
            return _FakeResponse(payload)

        with mock.patch.object(contrib_cards, "urlopen", side_effect=fake_urlopen):
            days = contrib_cards.fetch_calendar("secret-token", login="MoonBorn0")

        self.assertEqual(
            days,
            [
                ("2026-12-09", 0),
                ("2026-12-10", 4),
                ("2026-12-11", 9),
            ],
        )
        self.assertEqual(len(captured_requests), 1)
        req = captured_requests[0]
        self.assertEqual(req.full_url, "https://api.github.com/graphql")
        self.assertEqual(req.get_method(), "POST")
        headers = {k.lower(): v for k, v in req.header_items()}
        self.assertEqual(headers.get("authorization"), "Bearer secret-token")
        self.assertTrue(headers.get("user-agent"))
        sent_body = json.loads(req.data.decode("utf-8"))
        self.assertEqual(
            sent_body["query"],
            'query{user(login:"MoonBorn0"){contributionsCollection{contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}',
        )

    def test_main_missing_token_returns_exit_code_one(self) -> None:
        stderr_buf = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp_dir:
            with mock.patch.dict(os.environ, {}, clear=True):
                with mock.patch("sys.stderr", stderr_buf):
                    rc = contrib_cards.main(output_dir=Path(tmp_dir))

        self.assertEqual(rc, 1)
        self.assertIn("GITHUB_TOKEN", stderr_buf.getvalue())

    def test_main_writes_six_utf8_lf_svg_files(self) -> None:
        days = _sample_year()
        with tempfile.TemporaryDirectory() as tmp_dir:
            out_dir = Path(tmp_dir)
            with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "test-token"}, clear=False):
                with mock.patch.object(contrib_cards, "fetch_calendar", return_value=days):
                    rc = contrib_cards.main(output_dir=out_dir)

            self.assertEqual(rc, 0)
            expected_files = [
                f"contrib-{period}-{theme}.svg"
                for period in (30, 90, 365)
                for theme in ("dark", "light")
            ]
            actual_files = sorted(p.name for p in out_dir.iterdir())
            self.assertEqual(actual_files, sorted(expected_files))

            for filename in expected_files:
                raw = (out_dir / filename).read_bytes()
                self.assertNotIn(b"\r", raw)
                text = raw.decode("utf-8")
                root = ET.fromstring(text)
                self.assertEqual(root.tag, f"{SVG_NS}svg")


if __name__ == "__main__":
    unittest.main()
