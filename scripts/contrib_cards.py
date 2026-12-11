#!/usr/bin/env python3
"""Daily-generated animated SVG contribution cards for MoonBorn0.

Fetches the GitHub contribution calendar via GraphQL and writes 6 deterministic
SVG cards (30 / 90 / 365 days x dark / light themes) to `assets/`.
"""

from __future__ import annotations

from datetime import date
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
from urllib.request import Request, urlopen
from xml.sax.saxutils import escape

OWNER = "MoonBorn0"
GRAPHQL_URL = "https://api.github.com/graphql"
SVG_NS = "http://www.w3.org/2000/svg"
PERIODS: tuple[int, ...] = (30, 90, 365)
THEMES: tuple[str, ...] = ("dark", "light")
MONTH_NAMES: tuple[str, ...] = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
LOGIN_RE = re.compile(r"^[A-Za-z0-9-]+$")

CARD_WIDTH = 840
CARD_HEIGHT = 300
FONT_FAMILY = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif"

PALETTES: dict[str, dict[str, Any]] = {
    "dark": {
        "bg": "#081817",
        "panel": "#173530",
        "border": "#28423c",
        "muted": "#a8bbad",
        "text": "#d5f5e6",
        "levels": ("#315044", "#32674f", "#4c966a", "#79c889", "#9be6b7"),
        "up": "#79c889",
        "down": "#d47a7a",
        "best_stroke": "#d5f5e6",
        "bar_zero": "#28423c",
    },
    "light": {
        "bg": "#ffffff",
        "panel": "#f3faf6",
        "border": "#d5e8dc",
        "muted": "#5d7268",
        "text": "#0f2a22",
        "levels": ("#d5f5e6", "#9be6b7", "#79c889", "#4c966a", "#2f6b4f"),
        "up": "#2f6b4f",
        "down": "#b85c5c",
        "best_stroke": "#0f2a22",
        "bar_zero": "#d5e8dc",
    },
}


def _xml_escape(value: Any) -> str:
    return escape(str(value), {'"': "&quot;", "'": "&apos;"})


def _format_short_date(iso_date: str) -> str:
    parsed = date.fromisoformat(iso_date)
    return f"{MONTH_NAMES[parsed.month - 1]} {parsed.day:02d}"


def _format_change_pct(change_pct: float) -> tuple[str, str]:
    magnitude = f"{abs(change_pct):.1f}".rstrip("0").rstrip(".")
    if change_pct > 0:
        return (f"▲ {magnitude}%", "up")
    if change_pct < 0:
        return (f"▼ {magnitude}%", "down")
    return ("0%", "muted")


def _quartile_thresholds(counts: list[int]) -> tuple[int, int, int]:
    non_zero = sorted(c for c in counts if c > 0)
    if not non_zero:
        return (0, 0, 0)
    m = len(non_zero)
    return (
        non_zero[int((m - 1) * 0.25)],
        non_zero[int((m - 1) * 0.50)],
        non_zero[int((m - 1) * 0.75)],
    )


def _intensity_level(count: int, thresholds: tuple[int, int, int]) -> int:
    if count <= 0:
        return 0
    q1, q2, q3 = thresholds
    if count <= q1:
        return 1
    if count <= q2:
        return 2
    if count <= q3:
        return 3
    return 4


def fetch_calendar(token: str, login: str = OWNER) -> list[tuple[str, int]]:
    """Fetch the GitHub contribution calendar (~371 days) sorted by YYYY-MM-DD."""
    if not token or not token.strip():
        raise ValueError("GitHub token must not be empty")
    if not LOGIN_RE.fullmatch(login):
        raise ValueError(f"Invalid GitHub login: {login!r}")

    query = (
        'query{user(login:"'
        + login
        + '"){contributionsCollection{contributionCalendar{weeks{contributionDays{date contributionCount}}}}}}'
    )
    body = json.dumps({"query": query}).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {token.strip()}",
        "Content-Type": "application/json",
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{OWNER}-contrib-cards",
    }
    request = Request(GRAPHQL_URL, data=body, headers=headers, method="POST")
    with urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if payload.get("errors"):
        raise RuntimeError(f"GitHub GraphQL API error: {payload['errors']}")

    user = (payload.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user not found: {login}")

    weeks = (
        (user.get("contributionsCollection") or {})
        .get("contributionCalendar", {})
        .get("weeks", [])
    )
    by_date: dict[str, int] = {}
    for week in weeks:
        for day in week.get("contributionDays", []):
            by_date[str(day["date"])] = int(day["contributionCount"])

    return sorted(by_date.items(), key=lambda item: item[0])


def compute_stats(days: list[tuple[str, int]], period: int) -> dict[str, Any]:
    """Compute contribution summary metrics for the last `period` days."""
    if period <= 0:
        raise ValueError(f"period must be positive, got {period!r}")
    if not days:
        raise ValueError("days must not be empty")

    ordered = sorted(((str(d), int(c)) for d, c in days), key=lambda item: item[0])
    window = ordered[-period:]

    total = sum(count for _, count in window)
    active_days = sum(1 for _, count in window if count > 0)
    best_day = max(window, key=lambda item: (item[1], item[0]))

    # Current streak: consecutive days > 0 ending at latest day;
    # if the latest day is 0, the streak ending yesterday still counts.
    idx = len(window) - 1
    if idx >= 0 and window[idx][1] == 0:
        idx -= 1
    current_streak = 0
    while idx >= 0 and window[idx][1] > 0:
        current_streak += 1
        idx -= 1

    longest_streak = 0
    running = 0
    for _, count in window:
        if count > 0:
            running += 1
            if running > longest_streak:
                longest_streak = running
        else:
            running = 0

    daily_avg = round(total / len(window), 1)

    if len(ordered) >= 2 * period:
        prev_window = ordered[-2 * period : -period]
        previous_total = sum(count for _, count in prev_window)
    else:
        previous_total = 0

    if previous_total == 0:
        change_pct: float | None = None
    else:
        change_pct = round(((total - previous_total) / previous_total) * 100.0, 1)

    return {
        "period": period,
        "start_date": window[0][0],
        "end_date": window[-1][0],
        "total": total,
        "active_days": active_days,
        "best_day": best_day,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "daily_avg": daily_avg,
        "previous_total": previous_total,
        "change_pct": change_pct,
    }


def _render_bar_chart(
    window: list[tuple[str, int]],
    stats: dict[str, Any],
    palette: dict[str, Any],
) -> list[str]:
    lines: list[str] = []
    plot_left = 42.0
    plot_right = 798.0
    plot_w = plot_right - plot_left
    baseline_y = 256.0
    max_bar_h = 102.0

    lines.append(
        f'    <line x1="{plot_left:.1f}" y1="205.0" x2="{plot_right:.1f}" y2="205.0" '
        f'stroke="{palette["border"]}" stroke-width="1" stroke-dasharray="3 4" opacity="0.55" />'
    )
    lines.append(
        f'    <line x1="{plot_left:.1f}" y1="{baseline_y + 0.5:.1f}" x2="{plot_right:.1f}" y2="{baseline_y + 0.5:.1f}" '
        f'stroke="{palette["border"]}" stroke-width="1" />'
    )

    n = len(window)
    step = plot_w / n
    gap = min(6.0, max(1.5, step * 0.24))
    bar_w = min(24.0, max(2.0, step - gap))
    total_span = (n - 1) * step + bar_w
    start_x = plot_left + (plot_w - total_span) / 2.0
    rx = min(3.0, max(1.0, bar_w * 0.25))

    counts = [count for _, count in window]
    max_count = max(counts) if counts else 0
    thresholds = _quartile_thresholds(counts)
    best_date, best_count = stats["best_day"]
    best_cx: float | None = None
    best_top_y: float | None = None

    lines.append('    <g class="bars">')
    for i, (day_str, count) in enumerate(window):
        x = start_x + i * step
        delay = (i / max(n - 1, 1)) * 0.90
        is_best = best_count > 0 and day_str == best_date

        if count <= 0 or max_count <= 0:
            bar_h = 2.0
            y = baseline_y - bar_h
            fill = palette["bar_zero"]
            classes = "bar bar-zero"
            extra_attrs = ' opacity="0.7"'
        else:
            bar_h = max(4.0, (count / max_count) * max_bar_h)
            y = baseline_y - bar_h
            level = _intensity_level(count, thresholds)
            fill = palette["levels"][level]
            classes = "bar best-bar" if is_best else "bar"
            extra_attrs = (
                f' stroke="{palette["best_stroke"]}" stroke-width="1.5"'
                if is_best
                else ""
            )

        if is_best:
            best_cx = x + bar_w / 2.0
            best_top_y = y

        lines.append(
            f'      <rect class="{classes}" data-date="{_xml_escape(day_str)}" data-count="{count}" '
            f'x="{x:.2f}" y="{y:.2f}" width="{bar_w:.2f}" height="{bar_h:.2f}" '
            f'rx="{rx:.2f}" ry="{rx:.2f}" fill="{fill}"{extra_attrs} '
            f'style="animation-delay: {delay:.3f}s" />'
        )
    lines.append("    </g>")

    if best_cx is not None and best_top_y is not None:
        label_x = min(max(best_cx, plot_left + 40.0), plot_right - 40.0)
        label_y = best_top_y - 6.0
        best_label = f"{best_count} · {_format_short_date(best_date)}"
        lines.append(
            f'    <text x="{label_x:.1f}" y="{label_y:.1f}" text-anchor="middle" '
            f'class="best-label" font-size="10" font-weight="600" fill="{palette["text"]}">'
            f"{_xml_escape(best_label)}</text>"
        )

    # X-axis date ticks (up to 6 evenly spaced labels including start and end).
    tick_count = min(6, n)
    tick_indices: list[int] = []
    if tick_count == 1:
        tick_indices = [0]
    else:
        for t in range(tick_count):
            idx = round(t * (n - 1) / (tick_count - 1))
            if not tick_indices or idx != tick_indices[-1]:
                tick_indices.append(idx)

    lines.append('    <g class="axis-labels">')
    for pos, idx in enumerate(tick_indices):
        day_str = window[idx][0]
        label = _format_short_date(day_str)
        if pos == 0:
            tx = plot_left
            anchor = "start"
        elif pos == len(tick_indices) - 1:
            tx = plot_right
            anchor = "end"
        else:
            tx = start_x + idx * step + bar_w / 2.0
            anchor = "middle"
        lines.append(
            f'      <text x="{tx:.1f}" y="274" text-anchor="{anchor}" '
            f'font-size="10" fill="{palette["muted"]}">{_xml_escape(label)}</text>'
        )
    lines.append("    </g>")

    return lines


def _render_heatmap(
    window: list[tuple[str, int]],
    stats: dict[str, Any],
    palette: dict[str, Any],
) -> list[str]:
    lines: list[str] = []
    cell_size = 11.0
    cell_gap = 2.5
    step = cell_size + cell_gap  # 13.5

    first_date = date.fromisoformat(window[0][0])
    first_row = (first_date.weekday() + 1) % 7  # Sunday = 0

    placed: list[tuple[str, int, int, int, date]] = []
    max_col = 0
    for day_str, count in window:
        d = date.fromisoformat(day_str)
        offset = (d - first_date).days
        col = (first_row + offset) // 7
        row = (d.weekday() + 1) % 7
        if col > max_col:
            max_col = col
        placed.append((day_str, count, col, row, d))

    num_cols = max_col + 1
    grid_w = max_col * step + cell_size
    grid_x = 74.0
    if grid_x + grid_w > 802.0:
        grid_x = max(56.0, 802.0 - grid_w)
    grid_y = 163.0

    # Weekday labels (Mon, Wed, Fri -> rows 1, 3, 5 in Sunday-first grid).
    lines.append('    <g class="weekday-labels">')
    for row_idx, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        ly = grid_y + row_idx * step + cell_size - 2.0
        lines.append(
            f'      <text x="{grid_x - 8.0:.1f}" y="{ly:.1f}" text-anchor="end" '
            f'font-size="9" fill="{palette["muted"]}">{label}</text>'
        )
    lines.append("    </g>")

    # Month labels across the top of the heatmap.
    month_candidates: list[tuple[int, str]] = [(0, MONTH_NAMES[first_date.month - 1])]
    for _, _, col, _, d in placed:
        if d.day == 1:
            month_candidates.append((col, MONTH_NAMES[d.month - 1]))

    month_labels: list[tuple[int, str]] = []
    for col, m_name in month_candidates:
        if not month_labels:
            month_labels.append((col, m_name))
            continue
        prev_col, prev_name = month_labels[-1]
        if m_name == prev_name and col - prev_col < 4:
            continue
        if col - prev_col < 3:
            if prev_col == 0 and col > 0:
                month_labels[-1] = (col, m_name)
            continue
        month_labels.append((col, m_name))

    lines.append('    <g class="month-labels">')
    for col, m_name in month_labels:
        mx = grid_x + col * step
        lines.append(
            f'      <text x="{mx:.1f}" y="156" text-anchor="start" '
            f'font-size="10" fill="{palette["muted"]}">{_xml_escape(m_name)}</text>'
        )
    lines.append("    </g>")

    counts = [count for _, count in window]
    thresholds = _quartile_thresholds(counts)
    best_date, best_count = stats["best_day"]
    best_cx: float | None = None

    lines.append('    <g class="heatmap-cells">')
    for day_str, count, col, row, _ in placed:
        cx = grid_x + col * step
        cy = grid_y + row * step
        level = _intensity_level(count, thresholds)
        fill = palette["levels"][level]
        delay = (col / max(num_cols - 1, 1)) * 1.05
        is_best = best_count > 0 and day_str == best_date
        classes = "cell best-cell" if is_best else "cell"
        extra_attrs = (
            f' stroke="{palette["best_stroke"]}" stroke-width="1.6"'
            if is_best
            else ""
        )
        if is_best:
            best_cx = cx + cell_size / 2.0

        lines.append(
            f'      <rect class="{classes}" data-date="{_xml_escape(day_str)}" '
            f'data-count="{count}" data-level="{level}" '
            f'x="{cx:.1f}" y="{cy:.1f}" width="{cell_size:.1f}" height="{cell_size:.1f}" '
            f'rx="2" ry="2" fill="{fill}"{extra_attrs} '
            f'style="animation-delay: {delay:.3f}s" />'
        )
    lines.append("    </g>")

    if best_cx is not None:
        label_x = min(max(best_cx, grid_x + 40.0), grid_x + grid_w - 40.0)
        best_label = f"{best_count} · {_format_short_date(best_date)}"
        lines.append(
            f'    <text x="{label_x:.1f}" y="142" text-anchor="middle" '
            f'class="best-label" font-size="10" font-weight="600" fill="{palette["text"]}">'
            f"{_xml_escape(best_label)}</text>"
        )

    # Bottom-right intensity legend (uses distinct class `legend-swatch`).
    legend_right = grid_x + grid_w
    swatch_size = 10.0
    swatch_gap = 3.0
    legend_y = 264.0
    swatches_w = 5 * swatch_size + 4 * swatch_gap
    more_w = 28.0
    swatches_start_x = legend_right - more_w - swatches_w
    lines.append('    <g class="legend">')
    lines.append(
        f'      <text x="{swatches_start_x - 6.0:.1f}" y="273" text-anchor="end" '
        f'font-size="9" fill="{palette["muted"]}">Less</text>'
    )
    for lvl, color in enumerate(palette["levels"]):
        sx = swatches_start_x + lvl * (swatch_size + swatch_gap)
        lines.append(
            f'      <rect class="legend-swatch" x="{sx:.1f}" y="{legend_y:.1f}" '
            f'width="{swatch_size:.1f}" height="{swatch_size:.1f}" rx="2" ry="2" fill="{color}" />'
        )
    lines.append(
        f'      <text x="{legend_right:.1f}" y="273" text-anchor="end" '
        f'font-size="9" fill="{palette["muted"]}">More</text>'
    )
    lines.append("    </g>")

    return lines


def render_card(days: list[tuple[str, int]], period: int, theme: str) -> str:
    """Render an animated SVG contribution card for `period` (30/90/365) and `theme`."""
    if period not in PERIODS:
        raise ValueError(f"Unsupported period {period!r}; expected one of {PERIODS}")
    if theme not in THEMES:
        raise ValueError(f"Unsupported theme {theme!r}; expected one of {THEMES}")
    if not days:
        raise ValueError("days must not be empty")

    ordered = sorted(((str(d), int(c)) for d, c in days), key=lambda item: item[0])
    window = ordered[-period:]
    stats = compute_stats(ordered, period)
    palette = PALETTES[theme]

    total: int = stats["total"]
    active_days: int = stats["active_days"]
    current_streak: int = stats["current_streak"]
    longest_streak: int = stats["longest_streak"]
    daily_avg: float = stats["daily_avg"]
    best_date, best_count = stats["best_day"]
    change_pct: float | None = stats["change_pct"]
    updated_date: str = stats["end_date"]

    title_text = (
        f"{OWNER} contributions, last {period} days: "
        f"{total} contributions on {active_days} active days"
    )
    desc_text = (
        f"{OWNER} GitHub contributions from {stats['start_date']} to {updated_date}: "
        f"{total} total contributions across {active_days} of {period} days "
        f"(daily average {daily_avg:.1f}), current streak {current_streak} days, "
        f"longest streak {longest_streak} days, best day {best_count} on {_format_short_date(best_date)}."
    )

    css = (
        f"    text {{ font-family: {FONT_FAMILY}; }}\n"
        "    @keyframes fade-up {\n"
        "      from { opacity: 0; transform: translateY(6px); }\n"
        "      to { opacity: 1; transform: translateY(0); }\n"
        "    }\n"
        "    @keyframes fade-in {\n"
        "      from { opacity: 0; }\n"
        "      to { opacity: 1; }\n"
        "    }\n"
        "    @keyframes bar-grow {\n"
        "      from { transform: scaleY(0); opacity: 0.2; }\n"
        "      to { transform: scaleY(1); opacity: 1; }\n"
        "    }\n"
        "    @keyframes cell-in {\n"
        "      from { opacity: 0; transform: scale(0.5); }\n"
        "      to { opacity: 1; transform: scale(1); }\n"
        "    }\n"
        "    .stat-val { animation: fade-up 0.45s ease-out both; }\n"
        "    .best-label { animation: fade-in 0.35s ease-out 0.95s both; }\n"
        "    .bar { transform-box: fill-box; transform-origin: bottom; animation: bar-grow 0.55s cubic-bezier(0.22, 1, 0.36, 1) both; }\n"
        "    .cell { transform-box: fill-box; transform-origin: center; animation: cell-in 0.35s ease-out both; }\n"
        "    @media (prefers-reduced-motion: reduce) { * { animation: none !important; } }"
    )

    streak_unit = "day" if current_streak == 1 else "days"
    tiles: list[dict[str, Any]] = [
        {
            "label": "Contributions",
            "value": f"{total:,}",
            "sub": f"{daily_avg:.1f}/day",
            "badge": _format_change_pct(change_pct) if change_pct is not None else None,
            "delay": 0.05,
        },
        {
            "label": "Active days",
            "value": f"{active_days} / {period}",
            "sub": None,
            "badge": None,
            "delay": 0.12,
        },
        {
            "label": "Current streak",
            "value": f"{current_streak} {streak_unit}",
            "sub": None,
            "badge": (f"max {longest_streak}d", "muted"),
            "delay": 0.19,
        },
        {
            "label": "Best day",
            "value": f"{best_count} · {_format_short_date(best_date)}",
            "sub": None,
            "badge": None,
            "delay": 0.26,
        },
    ]

    lines: list[str] = [
        f'<svg xmlns="{SVG_NS}" width="{CARD_WIDTH}" height="{CARD_HEIGHT}" '
        f'viewBox="0 0 {CARD_WIDTH} {CARD_HEIGHT}" role="img" aria-labelledby="card-title card-desc">',
        f'  <title id="card-title">{_xml_escape(title_text)}</title>',
        f'  <desc id="card-desc">{_xml_escape(desc_text)}</desc>',
        "  <style>",
        css,
        "  </style>",
        f'  <rect x="0.5" y="0.5" width="{CARD_WIDTH - 1}" height="{CARD_HEIGHT - 1}" '
        f'rx="14" ry="14" fill="{palette["bg"]}" stroke="{palette["border"]}" stroke-width="1" />',
        '  <g class="header">',
        f'    <text x="24" y="38" font-size="18" font-weight="700" fill="{palette["text"]}">'
        f"{_xml_escape(f'Last {period} days')}</text>",
        f'    <text x="816" y="37" text-anchor="end" font-size="12" fill="{palette["muted"]}">'
        f"{_xml_escape(f'Updated {updated_date}')}</text>",
        "  </g>",
        '  <g class="stats">',
    ]

    tile_w = 189
    tile_h = 62
    tile_y = 54
    tile_gap = 12
    for idx, tile in enumerate(tiles):
        tx = 24 + idx * (tile_w + tile_gap)
        lines.append(
            f'    <rect x="{tx}" y="{tile_y}" width="{tile_w}" height="{tile_h}" '
            f'rx="10" ry="10" fill="{palette["panel"]}" stroke="{palette["border"]}" stroke-width="1" />'
        )
        lines.append(
            f'    <text x="{tx + 14}" y="{tile_y + 20}" font-size="11" font-weight="600" '
            f'fill="{palette["muted"]}">{_xml_escape(tile["label"])}</text>'
        )
        badge = tile["badge"]
        if badge is not None:
            badge_text, color_key = badge
            lines.append(
                f'    <text x="{tx + tile_w - 14}" y="{tile_y + 20}" text-anchor="end" '
                f'class="stat-val" font-size="11" font-weight="600" fill="{palette[color_key]}" '
                f'style="animation-delay: {tile["delay"]:.2f}s">{_xml_escape(badge_text)}</text>'
            )
        lines.append(
            f'    <text x="{tx + 14}" y="{tile_y + 48}" class="stat-val" '
            f'font-size="19" font-weight="700" fill="{palette["text"]}" '
            f'style="animation-delay: {tile["delay"]:.2f}s">{_xml_escape(tile["value"])}</text>'
        )
        if tile["sub"] is not None:
            lines.append(
                f'    <text x="{tx + tile_w - 14}" y="{tile_y + 47}" text-anchor="end" '
                f'class="stat-val" font-size="11" fill="{palette["muted"]}" '
                f'style="animation-delay: {tile["delay"]:.2f}s">{_xml_escape(tile["sub"])}</text>'
            )

    lines.append("  </g>")
    lines.append('  <g class="chart">')
    lines.append(
        f'    <rect x="24" y="128" width="792" height="156" rx="10" ry="10" '
        f'fill="{palette["panel"]}" stroke="{palette["border"]}" stroke-width="1" />'
    )

    if period == 365:
        lines.extend(_render_heatmap(window, stats, palette))
    else:
        lines.extend(_render_bar_chart(window, stats, palette))

    lines.append("  </g>")
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def main(output_dir: Path | None = None, login: str = OWNER) -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        sys.stderr.write(
            "Error: GITHUB_TOKEN environment variable is missing. "
            "Set GITHUB_TOKEN to fetch the GitHub contribution calendar.\n"
        )
        return 1

    days = fetch_calendar(token, login=login)
    if not days:
        sys.stderr.write("Error: GitHub contribution calendar returned no days.\n")
        return 1

    target_dir = output_dir or (Path(__file__).resolve().parent.parent / "assets")
    target_dir.mkdir(parents=True, exist_ok=True)

    for period in PERIODS:
        for theme in THEMES:
            svg = render_card(days, period, theme)
            svg_lf = svg.replace("\r\n", "\n").replace("\r", "\n")
            if not svg_lf.endswith("\n"):
                svg_lf += "\n"
            out_path = target_dir / f"contrib-{period}-{theme}.svg"
            out_path.write_bytes(svg_lf.encode("utf-8"))

    return 0


if __name__ == "__main__":
    sys.exit(main())
