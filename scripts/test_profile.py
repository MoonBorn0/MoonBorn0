"""Unit tests for scripts/profile.py (standard library only, no network calls)."""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = Path(__file__).resolve().parent / "profile.py"

_SPEC = importlib.util.spec_from_file_location("moonborn_profile", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
profile = importlib.util.module_from_spec(_SPEC)
sys.modules["moonborn_profile"] = profile
_SPEC.loader.exec_module(profile)


class TestMoonFour(unittest.TestCase):
    def test_drop_into_column_and_stacking(self) -> None:
        state = profile.default_game_state()

        changed, reply = profile.handle_four_issue(state, "four|drop|3", "alice", today="2026-12-11")
        self.assertTrue(changed)
        self.assertEqual(state["board"][5][2], profile.FULL_MOON)
        self.assertEqual(state["turn"], profile.NEW_MOON)
        self.assertEqual(state["moves"], 1)
        self.assertEqual(
            state["last_move"],
            {"user": "alice", "column": 3, "side": profile.FULL_MOON},
        )
        self.assertEqual(state["player_moves"], {"alice": 1})
        self.assertIn(profile.PROFILE_URL, reply)

        changed, _ = profile.handle_four_issue(state, "four|drop|3", "bob", today="2026-12-11")
        self.assertTrue(changed)
        self.assertEqual(state["board"][4][2], profile.NEW_MOON)
        self.assertEqual(state["turn"], profile.FULL_MOON)
        self.assertEqual(state["moves"], 2)

        rendered = profile.render_moonfour(state)
        self.assertIn("@bob dropped in column 3", rendered)
        self.assertIn("🌕", rendered)
        self.assertIn("🌑", rendered)
        self.assertIn("⚫", rendered)

    def test_same_user_cannot_move_twice_in_a_row(self) -> None:
        state = profile.default_game_state()
        changed, _ = profile.handle_four_issue(state, "four|drop|1", "Alice", today="2026-12-11")
        self.assertTrue(changed)

        changed, reply = profile.handle_four_issue(state, "four|drop|2", "Alice", today="2026-12-11")
        self.assertFalse(changed)
        self.assertIn("wait", reply.lower())
        self.assertIn(profile.PROFILE_URL, reply)
        self.assertEqual(state["moves"], 1)
        self.assertEqual(state["board"][5][1], profile.EMPTY)

        # Case-insensitive check on username.
        changed, _ = profile.handle_four_issue(state, "four|drop|2", "alice", today="2026-12-11")
        self.assertFalse(changed)
        self.assertEqual(state["moves"], 1)

    def test_full_column_rejected_and_header_not_linked(self) -> None:
        state = profile.default_game_state()
        players = ["alice", "bob"]
        for i in range(profile.ROWS):
            changed, _ = profile.handle_four_issue(
                state, "four|drop|1", players[i % 2], today="2026-12-11"
            )
            self.assertTrue(changed)

        rendered = profile.render_moonfour(state)
        self.assertNotIn("title=four%7Cdrop%7C1", rendered)
        self.assertIn("title=four%7Cdrop%7C2", rendered)
        self.assertIn("| 1 | [2](", rendered)

        changed, reply = profile.handle_four_issue(state, "four|drop|1", "alice", today="2026-12-11")
        self.assertFalse(changed)
        self.assertIn("full", reply.lower())
        self.assertEqual(state["moves"], profile.ROWS)

    def test_horizontal_win_resets_and_records_history(self) -> None:
        state = profile.default_game_state()
        sequence = [
            ("alice", 1),
            ("bob", 1),
            ("alice", 2),
            ("bob", 2),
            ("alice", 3),
            ("bob", 3),
            ("alice", 4),
        ]
        reply = ""
        for user, col in sequence:
            changed, reply = profile.handle_four_issue(
                state, f"four|drop|{col}", user, today="2026-12-11"
            )
            self.assertTrue(changed)

        self.assertIn("won", reply.lower())
        self.assertEqual(state["totals"], {"full": 1, "new": 0, "draws": 0})
        self.assertEqual(state["board"], profile.empty_board())
        self.assertEqual(state["turn"], profile.FULL_MOON)
        self.assertEqual(state["moves"], 0)
        self.assertIsNone(state["last_move"])
        self.assertEqual(state["current_players"], [])
        self.assertEqual(state["player_moves"], {"alice": 4, "bob": 3})
        self.assertEqual(
            state["history"],
            [
                {
                    "winner": profile.FULL_MOON,
                    "moves": 7,
                    "players": ["alice", "bob"],
                    "date": "2026-12-11",
                }
            ],
        )

    def test_vertical_win(self) -> None:
        state = profile.default_game_state()
        sequence = [
            ("alice", 4),
            ("bob", 5),
            ("alice", 4),
            ("bob", 5),
            ("alice", 4),
            ("bob", 5),
            ("alice", 4),
        ]
        for user, col in sequence:
            changed, _ = profile.handle_four_issue(
                state, f"four|drop|{col}", user, today="2026-12-11"
            )
            self.assertTrue(changed)

        self.assertEqual(state["totals"]["full"], 1)
        self.assertEqual(state["board"], profile.empty_board())
        self.assertEqual(state["history"][0]["winner"], profile.FULL_MOON)
        self.assertEqual(state["history"][0]["moves"], 7)

    def test_diagonal_win_up_right(self) -> None:
        state = profile.default_game_state()
        sequence = [
            ("alice", 1),  # (5,0) F
            ("bob", 2),    # (5,1) N
            ("alice", 2),  # (4,1) F
            ("bob", 3),    # (5,2) N
            ("alice", 4),  # (5,3) F
            ("bob", 3),    # (4,2) N
            ("alice", 3),  # (3,2) F
            ("bob", 4),    # (4,3) N
            ("alice", 7),  # (5,6) F
            ("bob", 4),    # (3,3) N
            ("alice", 4),  # (2,3) F -> diagonal /
        ]
        for user, col in sequence[:-1]:
            changed, _ = profile.handle_four_issue(
                state, f"four|drop|{col}", user, today="2026-12-11"
            )
            self.assertTrue(changed)
            self.assertEqual(state["totals"]["full"], 0)

        changed, reply = profile.handle_four_issue(
            state, "four|drop|4", "alice", today="2026-12-11"
        )
        self.assertTrue(changed)
        self.assertIn("won", reply.lower())
        self.assertEqual(state["totals"]["full"], 1)
        self.assertEqual(state["history"][0]["moves"], 11)
        self.assertEqual(state["board"], profile.empty_board())

    def test_diagonal_win_down_right(self) -> None:
        state = profile.default_game_state()
        sequence = [
            ("alice", 3),  # (5,2) F
            ("bob", 4),    # (5,3) N
            ("alice", 2),  # (5,1) F
            ("bob", 3),    # (4,2) N
            ("alice", 2),  # (4,1) F
            ("bob", 2),    # (3,1) N
            ("alice", 1),  # (5,0) F
            ("bob", 1),    # (4,0) N
            ("alice", 1),  # (3,0) F
            ("bob", 1),    # (2,0) N -> diagonal \
        ]
        for user, col in sequence[:-1]:
            changed, _ = profile.handle_four_issue(
                state, f"four|drop|{col}", user, today="2026-12-11"
            )
            self.assertTrue(changed)
            self.assertEqual(state["totals"]["new"], 0)

        changed, reply = profile.handle_four_issue(
            state, "four|drop|1", "bob", today="2026-12-11"
        )
        self.assertTrue(changed)
        self.assertIn("won", reply.lower())
        self.assertEqual(state["totals"]["new"], 1)
        self.assertEqual(state["history"][0]["winner"], profile.NEW_MOON)
        self.assertEqual(state["history"][0]["moves"], 10)
        self.assertEqual(state["turn"], profile.FULL_MOON)
        self.assertEqual(state["board"], profile.empty_board())

    def test_draw_detection_and_reset(self) -> None:
        f_side, n_side, empty = profile.FULL_MOON, profile.NEW_MOON, profile.EMPTY
        state = profile.default_game_state()
        state["board"] = [
            [f_side, n_side, f_side, n_side, f_side, n_side, empty],
            [f_side, n_side, f_side, n_side, f_side, n_side, f_side],
            [n_side, f_side, n_side, f_side, n_side, f_side, f_side],
            [n_side, f_side, n_side, f_side, n_side, f_side, n_side],
            [f_side, n_side, f_side, n_side, f_side, n_side, n_side],
            [f_side, n_side, f_side, n_side, f_side, n_side, f_side],
        ]
        state["turn"] = n_side
        state["moves"] = 41
        state["current_players"] = ["alice", "bob"]
        state["last_move"] = {"user": "alice", "column": 1, "side": f_side}

        changed, reply = profile.handle_four_issue(
            state, "four|drop|7", "bob", today="2026-12-11"
        )
        self.assertTrue(changed)
        self.assertIn("draw", reply.lower())
        self.assertEqual(state["totals"], {"full": 0, "new": 0, "draws": 1})
        self.assertEqual(state["board"], profile.empty_board())
        self.assertEqual(state["turn"], profile.FULL_MOON)
        self.assertEqual(state["moves"], 0)
        self.assertEqual(
            state["history"][0],
            {
                "winner": "draw",
                "moves": 42,
                "players": ["alice", "bob"],
                "date": "2026-12-11",
            },
        )

    def test_history_capped_at_5_and_leaderboard_top_5(self) -> None:
        state = profile.default_game_state()
        state["player_moves"] = {
            "p1": 10,
            "p2": 8,
            "p3": 6,
            "p4": 5,
            "p5": 4,
            "p6": 1,
        }
        for game_idx in range(6):
            for user, col in [
                ("alice", 1),
                ("bob", 2),
                ("alice", 1),
                ("bob", 2),
                ("alice", 1),
                ("bob", 2),
                ("alice", 1),
            ]:
                profile.handle_four_issue(
                    state, f"four|drop|{col}", user, today=f"2026-12-0{game_idx + 1}"
                )

        self.assertEqual(len(state["history"]), 5)
        self.assertEqual(state["history"][0]["date"], "2026-12-06")
        self.assertEqual(state["totals"]["full"], 6)

        rendered = profile.render_moonfour(state)
        self.assertIn("[@alice](https://github.com/alice)", rendered)
        self.assertNotIn("[@p6](https://github.com/p6)", rendered)


class TestGuestbook(unittest.TestCase):
    def test_sanitization_blocks_markdown_html_and_controls(self) -> None:
        cases = [
            ("<img src=x>", "img src=x"),
            ("[link](http://evil)", "linkhttp evil"),
            ("visit https://spam.example now", "visit https spam.example now"),
            ("go to WWW.spam.example", "go to www spam.example"),
            ("Hello @mention!", "Hello mention"),
            ("`code` | **bold** _italic_ # h1 ~s~", "code bold italic h1 s"),
            ("line1\nline2\r\nline3\x00\x07\t  end", "line1 line2 line3 end"),
        ]
        for raw, expected in cases:
            cleaned = profile.sanitize_text(raw, max_len=80)
            self.assertEqual(cleaned, expected)
            for forbidden in "<>[]()`*_|#~!@\n\r\x00":
                self.assertNotIn(forbidden, cleaned)

    def test_length_cap(self) -> None:
        gb = profile.default_guestbook_state()
        long_msg = "x" * 150
        changed, _ = profile.handle_guestbook_issue(
            gb, f"guestbook|{long_msg}", "", "alice", today="2026-12-11"
        )
        self.assertTrue(changed)
        self.assertEqual(len(gb["entries"][0]["message"]), 80)

    def test_empty_title_falls_back_to_first_line_of_body(self) -> None:
        gb = profile.default_guestbook_state()
        changed, _ = profile.handle_guestbook_issue(
            gb,
            "guestbook|",
            "Hello from body\nSecond line should not appear",
            "alice",
            today="2026-12-11",
        )
        self.assertTrue(changed)
        self.assertEqual(gb["entries"][0]["message"], "Hello from body")

    def test_rejects_empty_message_and_invalid_username(self) -> None:
        gb = profile.default_guestbook_state()
        changed, reply = profile.handle_guestbook_issue(
            gb, "guestbook|<>[]()@|!*`#", "", "alice", today="2026-12-11"
        )
        self.assertFalse(changed)
        self.assertIn(profile.PROFILE_URL, reply)
        self.assertEqual(gb["entries"], [])

        for bad_user in ("", "bad_user", "bad user", "../evil", "a@b"):
            changed, _ = profile.handle_guestbook_issue(
                gb, "guestbook|Hello", "", bad_user, today="2026-12-11"
            )
            self.assertFalse(changed)
        self.assertEqual(gb["entries"], [])

        changed, _ = profile.handle_guestbook_issue(
            gb, "guestbook|Hello", "", "Valid-User-09", today="2026-12-11"
        )
        self.assertTrue(changed)

    def test_latest_8_entries_and_rendering(self) -> None:
        gb = profile.default_guestbook_state()
        self.assertIn("Be the first to sign!", profile.render_guestbook(gb))

        for i in range(1, 11):
            changed, _ = profile.handle_guestbook_issue(
                gb, f"guestbook|Message {i}", "", f"user-{i}", today="2026-12-11"
            )
            self.assertTrue(changed)

        self.assertEqual(len(gb["entries"]), 8)
        self.assertEqual(gb["entries"][0]["user"], "user-10")
        self.assertEqual(gb["entries"][-1]["user"], "user-3")

        rendered = profile.render_guestbook(gb)
        self.assertIn("## ✍️ Guestbook", rendered)
        self.assertIn("**[@user-10](https://github.com/user-10)** — Message 10 · 2026-12-11", rendered)
        self.assertNotIn("user-2", rendered)


class TestActivity(unittest.TestCase):
    def test_activity_filtering_sanitization_and_limit(self) -> None:
        long_commit = "Fix <img src=x> " + ("a" * 90) + "\nSecond line ignored"
        events = [
            {
                "type": "PushEvent",
                "repo": {"name": "MoonBorn0/MoonBorn0"},
                "created_at": "2026-12-11T12:00:00Z",
                "payload": {"commits": [{"message": "Should be skipped"}]},
            },
            {
                "type": "PushEvent",
                "repo": {"name": "MoonBorn0/DevSnippetManager"},
                "created_at": "2026-12-11T11:00:00Z",
                "payload": {
                    "commits": [
                        {"message": "Earlier commit"},
                        {"message": long_commit},
                    ]
                },
            },
            {
                "type": "CreateEvent",
                "repo": {"name": "MoonBorn0/DevSnippetManager"},
                "created_at": "2026-12-10T10:00:00Z",
                "payload": {"ref_type": "branch"},
            },
            {
                "type": "CreateEvent",
                "repo": {"name": "MoonBorn0/new-tool"},
                "created_at": "2026-12-10T09:00:00Z",
                "payload": {"ref_type": "repository"},
            },
            {
                "type": "ReleaseEvent",
                "repo": {"name": "MoonBorn0/LojistikDepo"},
                "created_at": "2026-12-09T08:00:00Z",
                "payload": {"release": {"tag_name": "v1.4.0"}},
            },
            {
                "type": "PullRequestEvent",
                "repo": {"name": "MoonBorn0/LearnWordGame"},
                "created_at": "2026-12-08T07:00:00Z",
                "payload": {"action": "opened"},
            },
            {
                "type": "PullRequestEvent",
                "repo": {"name": "MoonBorn0/LearnWordGame"},
                "created_at": "2026-12-08T06:00:00Z",
                "payload": {"action": "closed", "pull_request": {"merged": False}},
            },
            {
                "type": "PullRequestEvent",
                "repo": {"name": "MoonBorn0/LearnWordGame"},
                "created_at": "2026-12-07T05:00:00Z",
                "payload": {"action": "closed", "pull_request": {"merged": True}},
            },
            {
                "type": "WatchEvent",
                "repo": {"name": "someorg/somerepo"},
                "created_at": "2026-12-07T04:00:00Z",
                "payload": {"action": "started"},
            },
            {
                "type": "PushEvent",
                "repo": {"name": "MoonBorn0/proje-ii"},
                "created_at": "2026-12-06T03:00:00Z",
                "payload": {"commits": [{"message": "Sixth item"}]},
            },
            {
                "type": "PushEvent",
                "repo": {"name": "MoonBorn0/overflow-repo"},
                "created_at": "2026-12-05T02:00:00Z",
                "payload": {"commits": [{"message": "Seventh item ignored"}]},
            },
        ]

        rendered = profile.render_activity(events)
        self.assertIn("## ⚡ Recently", rendered)
        self.assertIn("*Updated automatically every 6 hours.*", rendered)
        self.assertNotIn("MoonBorn0/MoonBorn0", rendered)
        self.assertNotIn("someorg/somerepo", rendered)
        self.assertNotIn("overflow-repo", rendered)
        self.assertNotIn("Second line ignored", rendered)
        self.assertNotIn("<img", rendered)

        bullet_lines = [line for line in rendered.splitlines() if line.startswith("- ")]
        self.assertEqual(len(bullet_lines), 6)

        # Verify commit message truncation <= 70 chars.
        push_line = bullet_lines[0]
        self.assertIn("2026-12-11", push_line)
        msg_part = push_line.split(" — ", 1)[1].split(" · ", 1)[0]
        self.assertLessEqual(len(msg_part), 70)
        self.assertTrue(msg_part.endswith("…"))

        self.assertIn("Created [MoonBorn0/new-tool]", rendered)
        self.assertIn("Released v1.4.0 in [MoonBorn0/LojistikDepo]", rendered)
        self.assertIn("Opened PR in [MoonBorn0/LearnWordGame]", rendered)
        self.assertIn("Merged PR in [MoonBorn0/LearnWordGame]", rendered)

    def test_activity_collapses_repeated_pushes_same_day(self) -> None:
        def push(day: str, msg: str, repo: str = "MoonBorn0/LojistikDepo") -> dict:
            return {"type": "PushEvent", "repo": {"name": repo}, "created_at": f"{day}T10:00:00Z",
                    "payload": {"commits": [{"message": msg}]}}

        events = [push("2026-12-11", "newest"), push("2026-12-11", "older"),
                  push("2026-12-11", "other repo", "MoonBorn0/kalfa"), push("2026-12-10", "yesterday")]
        bullets = [l for l in profile.render_activity(events).splitlines() if l.startswith("- ")]
        self.assertEqual(len(bullets), 3)
        self.assertIn("newest", bullets[0])
        self.assertNotIn("older", "\n".join(bullets))


class TestReadmeAndCli(unittest.TestCase):
    def _make_temp_repo(self) -> tempfile.TemporaryDirectory[str]:
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        shutil.copy2(REPO_ROOT / "README.md", root / "README.md")
        shutil.copytree(REPO_ROOT / "data", root / "data")
        return tmp

    def test_marker_rewrite_leaves_rest_of_readme_byte_identical(self) -> None:
        with self._make_temp_repo() as tmp_dir:
            readme_path = Path(tmp_dir) / "README.md"
            original_bytes = readme_path.read_bytes()

            for marker in ("MOONFOUR", "GUESTBOOK", "ACTIVITY"):
                start_bytes = f"<!-- {marker}:START -->".encode("utf-8")
                end_bytes = f"<!-- {marker}:END -->".encode("utf-8")
                before = original_bytes[: original_bytes.index(start_bytes) + len(start_bytes)]
                after = original_bytes[original_bytes.index(end_bytes) :]

                profile.update_readme_sections(readme_path, {marker: f"Custom content for {marker}"})
                updated_bytes = readme_path.read_bytes()

                self.assertTrue(updated_bytes.startswith(before))
                self.assertTrue(updated_bytes.endswith(after))
                self.assertIn(f"Custom content for {marker}".encode("utf-8"), updated_bytes)

                # Reset before next marker check.
                readme_path.write_bytes(original_bytes)

    def test_invalid_titles_exit_zero_and_leave_files_untouched(self) -> None:
        with self._make_temp_repo() as tmp_dir:
            root = Path(tmp_dir)
            readme_before = (root / "README.md").read_bytes()
            game_before = (root / "data" / "game.json").read_bytes()
            gb_before = (root / "data" / "guestbook.json").read_bytes()
            comment_path = root / "comment.md"

            invalid_titles = [
                "random issue title",
                "four|drop|0",
                "four|drop|8",
                "four|drop|abc",
                "four|jump|1",
                "four|drop|1|extra",
            ]
            for bad_title in invalid_titles:
                env = {
                    "ISSUE_TITLE": bad_title,
                    "ISSUE_BODY": "",
                    "ISSUE_USER": "alice",
                    "ISSUE_NUMBER": "42",
                    "COMMENT_FILE": str(comment_path),
                }
                with mock.patch.dict(os.environ, env, clear=False):
                    rc = profile.main(["--root", str(root), "issue"])
                self.assertEqual(rc, 0)
                comment_text = comment_path.read_text(encoding="utf-8")
                self.assertIn(profile.PROFILE_URL, comment_text)
                self.assertEqual((root / "README.md").read_bytes(), readme_before)
                self.assertEqual((root / "data" / "game.json").read_bytes(), game_before)
                self.assertEqual((root / "data" / "guestbook.json").read_bytes(), gb_before)

    def test_cli_render_and_issue_end_to_end(self) -> None:
        with self._make_temp_repo() as tmp_dir:
            root = Path(tmp_dir)
            initial_readme = (root / "README.md").read_bytes()
            comment_path = root / "reply.md"

            # Initial README must already match `render` byte-for-byte.
            self.assertEqual(profile.main(["--root", str(root), "render"]), 0)
            self.assertEqual((root / "README.md").read_bytes(), initial_readme)

            # Play a move via `issue` subcommand.
            env_four = {
                "ISSUE_TITLE": "four|drop|4",
                "ISSUE_BODY": "",
                "ISSUE_USER": "alice",
                "ISSUE_NUMBER": "1",
                "COMMENT_FILE": str(comment_path),
            }
            with mock.patch.dict(os.environ, env_four, clear=False):
                self.assertEqual(profile.main(["--root", str(root), "issue"]), 0)

            game_state = json.loads((root / "data" / "game.json").read_text(encoding="utf-8"))
            self.assertEqual(game_state["board"][5][3], profile.FULL_MOON)
            self.assertIn("@alice dropped in column 4", (root / "README.md").read_text(encoding="utf-8"))
            self.assertIn("column **4**", comment_path.read_text(encoding="utf-8"))

            # Sign guestbook via `issue` subcommand.
            env_gb = {
                "ISSUE_TITLE": "guestbook|Hello MoonBorn0!",
                "ISSUE_BODY": "",
                "ISSUE_USER": "bob",
                "ISSUE_NUMBER": "2",
                "COMMENT_FILE": str(comment_path),
            }
            with mock.patch.dict(os.environ, env_gb, clear=False):
                self.assertEqual(profile.main(["--root", str(root), "issue"]), 0)

            gb_state = json.loads((root / "data" / "guestbook.json").read_text(encoding="utf-8"))
            self.assertEqual(gb_state["entries"][0]["message"], "Hello MoonBorn0")
            self.assertIn("**[@bob](https://github.com/bob)** — Hello MoonBorn0", (root / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
