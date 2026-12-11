#!/usr/bin/env python3
"""Interactive GitHub profile manager for MoonBorn0.

Subcommands:
  issue     Handle a GitHub issue event (Moon Four move or Guestbook entry).
  activity  Fetch recent public GitHub activity and update the README.
  render    Re-render README sections from current local JSON state.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
from typing import Any
import unicodedata
from urllib.request import Request, urlopen

OWNER = "MoonBorn0"
REPO = "MoonBorn0/MoonBorn0"
PROFILE_URL = f"https://github.com/{OWNER}"
REPO_URL = f"https://github.com/{REPO}"

ROWS = 6
COLS = 7
EMPTY = ""
FULL_MOON = "full"
NEW_MOON = "new"

SIDE_EMOJI = {
    EMPTY: "⚫",
    FULL_MOON: "🌕",
    NEW_MOON: "🌑",
}
SIDE_LABEL = {
    FULL_MOON: "🌕 Full Moon",
    NEW_MOON: "🌑 New Moon",
}

HISTORY_LIMIT = 5
LEADERBOARD_LIMIT = 5
GUESTBOOK_LIMIT = 8
GUESTBOOK_MAX_LEN = 80
ACTIVITY_LIMIT = 6
COMMIT_MSG_MAX_LEN = 70

USERNAME_RE = re.compile(r"^[A-Za-z0-9-]+$")
COLUMN_RE = re.compile(r"^[1-7]$")
REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")
FORBIDDEN_CHARS = set("<>[]()`*_|#~!@")
BIDI_CONTROL_CHARS = {
    "\u200e",
    "\u200f",
    "\u202a",
    "\u202b",
    "\u202c",
    "\u202d",
    "\u202e",
    "\u2066",
    "\u2067",
    "\u2068",
    "\u2069",
}

FOUR_ISSUE_BODY_PARAM = (
    "Just+press+Submit+new+issue+%E2%80%94+you+don%27t+need+to+write+anything."
)
GUESTBOOK_NEW_URL = (
    f"{REPO_URL}/issues/new"
    "?title=guestbook%7CHello%20from%20..."
    "&body=Write+your+message+in+the+title+after+guestbook%7C"
)


def utc_today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def empty_board() -> list[list[str]]:
    return [[EMPTY for _ in range(COLS)] for _ in range(ROWS)]


def default_game_state() -> dict[str, Any]:
    return {
        "board": empty_board(),
        "turn": FULL_MOON,
        "moves": 0,
        "current_players": [],
        "last_move": None,
        "totals": {
            FULL_MOON: 0,
            NEW_MOON: 0,
            "draws": 0,
        },
        "player_moves": {},
        "history": [],
    }


def default_guestbook_state() -> dict[str, Any]:
    return {"entries": []}


def is_valid_username(username: str) -> bool:
    return bool(username and USERNAME_RE.fullmatch(username))


def sanitize_text(text: str, max_len: int = GUESTBOOK_MAX_LEN, ellipsis: bool = False) -> str:
    """Strip control chars/newlines and unsafe markdown/HTML chars, collapse spaces, and cap length."""
    text = text.replace("\r", " ").replace("\n", " ").replace("\t", " ")
    cleaned_chars: list[str] = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cc", "Cs") or ch in BIDI_CONTROL_CHARS:
            continue
        if ch in FORBIDDEN_CHARS:
            continue
        cleaned_chars.append(ch)
    cleaned = "".join(cleaned_chars)
    # Break GitHub autolinks (scheme://... and www....) so visitors cannot post links.
    cleaned = re.sub(r"(?i)([a-z][a-z0-9+.-]*):/+", r"\1 ", cleaned)
    cleaned = re.sub(r"(?i)\bwww\.", "www ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) <= max_len:
        return cleaned
    if ellipsis and max_len >= 2:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned[:max_len].rstrip()


def load_json(path: Path, default: dict[str, Any]) -> dict[str, Any]:
    if not path.exists():
        return json.loads(json.dumps(default))
    return json.loads(path.read_bytes().decode("utf-8"))


def save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    path.write_bytes(serialized.encode("utf-8"))


def replace_marker_section(readme: str, marker: str, content: str) -> str:
    """Replace only the text between <!-- MARKER:START --> and <!-- MARKER:END -->."""
    start_tag = f"<!-- {marker}:START -->"
    end_tag = f"<!-- {marker}:END -->"
    start_idx = readme.find(start_tag)
    if start_idx == -1:
        raise ValueError(f"Missing start marker: {start_tag}")
    end_idx = readme.find(end_tag, start_idx + len(start_tag))
    if end_idx == -1:
        raise ValueError(f"Missing end marker: {end_tag}")
    before = readme[: start_idx + len(start_tag)]
    after = readme[end_idx:]
    inner = content.strip("\n")
    return f"{before}\n{inner}\n{after}"


def get_marker_section(readme: str, marker: str) -> str:
    start_tag = f"<!-- {marker}:START -->"
    end_tag = f"<!-- {marker}:END -->"
    start_idx = readme.find(start_tag)
    if start_idx == -1:
        raise ValueError(f"Missing start marker: {start_tag}")
    end_idx = readme.find(end_tag, start_idx + len(start_tag))
    if end_idx == -1:
        raise ValueError(f"Missing end marker: {end_tag}")
    return readme[start_idx + len(start_tag) : end_idx]


def update_readme_sections(readme_path: Path, sections: dict[str, str]) -> None:
    raw = readme_path.read_bytes().decode("utf-8")
    updated = raw
    for marker, content in sections.items():
        updated = replace_marker_section(updated, marker, content)
    if updated != raw:
        readme_path.write_bytes(updated.encode("utf-8"))


def check_win(board: list[list[str]], row: int, col: int, side: str) -> bool:
    directions = ((0, 1), (1, 0), (1, 1), (1, -1))
    for dr, dc in directions:
        count = 1
        for sign in (1, -1):
            r = row + sign * dr
            c = col + sign * dc
            while 0 <= r < ROWS and 0 <= c < COLS and board[r][c] == side:
                count += 1
                r += sign * dr
                c += sign * dc
        if count >= 4:
            return True
    return False


def is_board_full(board: list[list[str]]) -> bool:
    return all(cell != EMPTY for row in board for cell in row)


def _increment_player_moves(player_moves: dict[str, int], username: str) -> None:
    lower = username.lower()
    for existing in player_moves:
        if existing.lower() == lower:
            player_moves[existing] += 1
            return
    player_moves[username] = 1


def _add_unique_player(players: list[str], username: str) -> None:
    lower = username.lower()
    if not any(p.lower() == lower for p in players):
        players.append(username)


def _reset_board_state(state: dict[str, Any]) -> None:
    state["board"] = empty_board()
    state["turn"] = FULL_MOON
    state["moves"] = 0
    state["current_players"] = []
    state["last_move"] = None


def handle_four_issue(
    state: dict[str, Any],
    title: str,
    username: str,
    today: str | None = None,
) -> tuple[bool, str]:
    """Process a `four|drop|N` issue. Returns (state_changed, comment_markdown)."""
    if not is_valid_username(username):
        return (
            False,
            f"Could not process your move because the username is invalid.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    parts = title.strip().split("|")
    if (
        len(parts) != 3
        or parts[0] != "four"
        or parts[1].strip() != "drop"
        or not COLUMN_RE.fullmatch(parts[2].strip())
    ):
        return (
            False,
            f"Invalid Moon Four command. Use `four|drop|N` where `N` is a column from `1` to `7`.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    col_num = int(parts[2].strip())
    col_idx = col_num - 1

    last_move = state.get("last_move")
    if last_move and str(last_move.get("user", "")).lower() == username.lower():
        return (
            False,
            f"@{username}, you made the last move — please wait for someone else to play before making another move.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    board: list[list[str]] = state["board"]
    target_row: int | None = None
    for r in range(ROWS - 1, -1, -1):
        if board[r][col_idx] == EMPTY:
            target_row = r
            break

    if target_row is None:
        return (
            False,
            f"Column **{col_num}** is already full! Please pick another column.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    side = state["turn"]
    board[target_row][col_idx] = side
    state["moves"] = int(state.get("moves", 0)) + 1
    current_players: list[str] = state.setdefault("current_players", [])
    _add_unique_player(current_players, username)
    player_moves: dict[str, int] = state.setdefault("player_moves", {})
    _increment_player_moves(player_moves, username)

    date_str = today or utc_today()

    if check_win(board, target_row, col_idx, side):
        moves_count = state["moves"]
        players_snapshot = list(current_players)
        state["totals"][side] = int(state["totals"].get(side, 0)) + 1
        history = state.setdefault("history", [])
        history.insert(
            0,
            {
                "winner": side,
                "moves": moves_count,
                "players": players_snapshot,
                "date": date_str,
            },
        )
        state["history"] = history[:HISTORY_LIMIT]
        _reset_board_state(state)
        return (
            True,
            f"🎉 @{username} dropped {SIDE_LABEL[side]} in column **{col_num}** and won the game in **{moves_count}** moves!\n\n"
            f"The board has been reset — {SIDE_LABEL[FULL_MOON]} starts the next game.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    if is_board_full(board):
        moves_count = state["moves"]
        players_snapshot = list(current_players)
        state["totals"]["draws"] = int(state["totals"].get("draws", 0)) + 1
        history = state.setdefault("history", [])
        history.insert(
            0,
            {
                "winner": "draw",
                "moves": moves_count,
                "players": players_snapshot,
                "date": date_str,
            },
        )
        state["history"] = history[:HISTORY_LIMIT]
        _reset_board_state(state)
        return (
            True,
            f"🤝 @{username} dropped {SIDE_LABEL[side]} in column **{col_num}** — the board is full and the game ends in a draw after **{moves_count}** moves!\n\n"
            f"The board has been reset — {SIDE_LABEL[FULL_MOON]} starts the next game.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    next_turn = NEW_MOON if side == FULL_MOON else FULL_MOON
    state["turn"] = next_turn
    state["last_move"] = {
        "user": username,
        "column": col_num,
        "side": side,
    }
    return (
        True,
        f"@{username} dropped {SIDE_LABEL[side]} in column **{col_num}**!\n\n"
        f"Next turn: {SIDE_LABEL[next_turn]}.\n\n"
        f"Back to the profile: {PROFILE_URL}\n",
    )


def handle_guestbook_issue(
    state: dict[str, Any],
    title: str,
    body: str,
    username: str,
    today: str | None = None,
) -> tuple[bool, str]:
    """Process a `guestbook|<message>` issue. Returns (state_changed, comment_markdown)."""
    if not is_valid_username(username):
        return (
            False,
            f"Could not sign the guestbook because the username contains unsupported characters.\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    raw_msg = title.split("|", 1)[1] if "|" in title else ""
    if not raw_msg.strip():
        lines = (body or "").splitlines()
        raw_msg = next((line for line in lines if line.strip()), "")

    message = sanitize_text(raw_msg, max_len=GUESTBOOK_MAX_LEN, ellipsis=False)
    if not message:
        return (
            False,
            f"Your guestbook message was empty after sanitization. Put your message after `guestbook|` in the title (or on the first line of the body).\n\n"
            f"Back to the profile: {PROFILE_URL}\n",
        )

    date_str = today or utc_today()
    entries: list[dict[str, str]] = state.setdefault("entries", [])
    entries.insert(
        0,
        {
            "user": username,
            "message": message,
            "date": date_str,
        },
    )
    state["entries"] = entries[:GUESTBOOK_LIMIT]
    return (
        True,
        f"Thanks for signing the guestbook, @{username}!\n\n"
        f"Recorded entry: **{message}**\n\n"
        f"Back to the profile: {PROFILE_URL}\n",
    )


def render_moonfour(state: dict[str, Any]) -> str:
    board: list[list[str]] = state["board"]
    turn: str = state["turn"]
    last_move = state.get("last_move")
    totals = state.get("totals", {})
    player_moves: dict[str, int] = state.get("player_moves", {})
    history: list[dict[str, Any]] = state.get("history", [])

    if last_move:
        last_move_text = f"@{last_move['user']} dropped in column {last_move['column']}"
    else:
        last_move_text = "None yet"

    header_cells: list[str] = []
    for col_idx in range(COLS):
        col_num = col_idx + 1
        if board[0][col_idx] == EMPTY:
            url = (
                f"{REPO_URL}/issues/new"
                f"?title=four%7Cdrop%7C{col_num}"
                f"&body={FOUR_ISSUE_BODY_PARAM}"
            )
            header_cells.append(f"[{col_num}]({url})")
        else:
            header_cells.append(str(col_num))

    table_lines = [
        "| " + " | ".join(header_cells) + " |",
        "| " + " | ".join(":---:" for _ in range(COLS)) + " |",
    ]
    for row in board:
        cells = [SIDE_EMOJI.get(cell, SIDE_EMOJI[EMPTY]) for cell in row]
        table_lines.append("| " + " | ".join(cells) + " |")

    full_wins = int(totals.get(FULL_MOON, 0))
    new_wins = int(totals.get(NEW_MOON, 0))
    draws = int(totals.get("draws", 0))

    sorted_players = sorted(
        player_moves.items(),
        key=lambda item: (-int(item[1]), item[0].lower()),
    )[:LEADERBOARD_LIMIT]
    if sorted_players:
        leaderboard_lines = [
            f"{idx}. [@{user}](https://github.com/{user}) — {count} {'move' if count == 1 else 'moves'}"
            for idx, (user, count) in enumerate(sorted_players, start=1)
        ]
        leaderboard_block = "\n".join(leaderboard_lines)
    else:
        leaderboard_block = "No moves recorded yet."

    if history:
        history_lines: list[str] = []
        for entry in history[:HISTORY_LIMIT]:
            winner = entry.get("winner")
            moves_count = entry.get("moves", 0)
            players_list = ", ".join(entry.get("players", []))
            date_str = entry.get("date", "")
            if winner in SIDE_LABEL:
                outcome = f"{SIDE_LABEL[winner]} won in {moves_count} moves"
            else:
                outcome = f"🤝 Draw in {moves_count} moves"
            history_lines.append(f"- {outcome} ({players_list}) · {date_str}")
        history_block = "\n".join(history_lines)
    else:
        history_block = "No completed games yet."

    lines = [
        "## 🌗 Moon Four · play with me",
        "",
        "Click a column to drop a moon. It opens an issue — press **Submit new issue** and the board updates in about a minute.",
        "",
        f"**Turn:** {SIDE_LABEL[turn]} · **Last move:** {last_move_text}",
        "",
        *table_lines,
        "",
        f"**Totals:** 🌕 Full Moon {full_wins} · 🌑 New Moon {new_wins} · 🤝 Draws {draws}",
        "",
        "<details>",
        "<summary><b>🏆 Leaderboard & recent games</b></summary>",
        "",
        "**Most moves (top 5)**",
        "",
        leaderboard_block,
        "",
        "**Recent games (last 5)**",
        "",
        history_block,
        "",
        "</details>",
    ]
    return "\n".join(lines)


def render_guestbook(state: dict[str, Any]) -> str:
    entries: list[dict[str, str]] = state.get("entries", [])
    lines = [
        "## ✍️ Guestbook",
        "",
        f"[Sign the guestbook]({GUESTBOOK_NEW_URL})",
        "",
    ]
    if entries:
        for entry in entries[:GUESTBOOK_LIMIT]:
            user = entry["user"]
            msg = entry["message"]
            date_str = entry["date"]
            lines.append(f"- **[@{user}](https://github.com/{user})** — {msg} · {date_str}")
    else:
        lines.append("Be the first to sign!")
    return "\n".join(lines)


def fetch_public_events(username: str = OWNER, token: str | None = None) -> list[dict[str, Any]]:
    url = f"https://api.github.com/users/{username}/events/public"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{OWNER}-profile-bot",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    with urlopen(request, timeout=20) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload if isinstance(payload, list) else []


def format_activity_event(event: dict[str, Any]) -> str | None:
    repo_name = str((event.get("repo") or {}).get("name") or "")
    if not repo_name or repo_name.lower() == REPO.lower():
        return None
    if not REPO_NAME_RE.fullmatch(repo_name):
        return None

    date_str = str(event.get("created_at") or "")[:10]
    repo_link = f"[{repo_name}](https://github.com/{repo_name})"
    event_type = event.get("type")
    payload = event.get("payload") or {}

    if event_type == "PushEvent":
        commits = payload.get("commits") or []
        summary = ""
        if commits and isinstance(commits[-1], dict):
            raw_msg = str(commits[-1].get("message") or "")
            first_line = raw_msg.splitlines()[0] if raw_msg.splitlines() else ""
            summary = sanitize_text(first_line, max_len=COMMIT_MSG_MAX_LEN, ellipsis=True)
        if summary:
            return f"- 🔨 Pushed to {repo_link} — {summary} · {date_str}"
        return f"- 🔨 Pushed to {repo_link} · {date_str}"

    if event_type == "CreateEvent":
        if payload.get("ref_type") != "repository":
            return None
        return f"- 🌱 Created {repo_link} · {date_str}"

    if event_type == "ReleaseEvent":
        release = payload.get("release") or {}
        tag = sanitize_text(str(release.get("tag_name") or ""), max_len=40)
        if tag:
            return f"- 🚀 Released {tag} in {repo_link} · {date_str}"
        return f"- 🚀 Released in {repo_link} · {date_str}"

    if event_type == "PullRequestEvent":
        action = payload.get("action")
        pr = payload.get("pull_request") or {}
        if action == "opened":
            return f"- 🔀 Opened PR in {repo_link} · {date_str}"
        if action == "merged" or (action == "closed" and pr.get("merged") is True):
            return f"- 🎉 Merged PR in {repo_link} · {date_str}"
        return None

    return None


def enrich_push_messages(events: list[dict[str, Any]], token: str | None = None, max_lookups: int = 10) -> None:
    """The events API no longer includes commits in PushEvent; look up the head commit message."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": f"{OWNER}-profile-bot"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    lookups = 0
    seen: set[tuple[str, str]] = set()
    for event in events:
        if lookups >= max_lookups:
            break
        payload = event.get("payload") or {}
        repo_name = str((event.get("repo") or {}).get("name") or "")
        head = str(payload.get("head") or "")
        if event.get("type") != "PushEvent" or payload.get("commits") or not head:
            continue
        key = (repo_name, str(event.get("created_at") or "")[:10])
        if key in seen:  # render_activity shows only the newest push per repo and day
            continue
        seen.add(key)
        if not REPO_NAME_RE.fullmatch(repo_name) or not re.fullmatch(r"[0-9a-f]{7,40}", head):
            continue
        lookups += 1
        try:
            request = Request(f"https://api.github.com/repos/{repo_name}/commits/{head}", headers=headers)
            with urlopen(request, timeout=20) as response:
                commit = json.loads(response.read().decode("utf-8"))
            message = str((commit.get("commit") or {}).get("message") or "")
        except Exception:
            continue
        if message:
            payload["commits"] = [{"message": message}]


def render_activity(events: list[dict[str, Any]], limit: int = ACTIVITY_LIMIT) -> str:
    items: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for event in events:
        if len(items) >= limit:
            break
        # Show at most one line per event type, repo and day so a busy day doesn't fill the list.
        key = (
            str(event.get("type") or ""),
            str((event.get("repo") or {}).get("name") or ""),
            str(event.get("created_at") or "")[:10],
        )
        if key in seen:
            continue
        formatted = format_activity_event(event)
        if formatted:
            seen.add(key)
            items.append(formatted)

    lines = [
        "## ⚡ Recently",
        "",
        "*Updated automatically every 6 hours.*",
        "",
    ]
    if items:
        lines.extend(items)
    else:
        lines.append("*No recent public activity yet.*")
    return "\n".join(lines)


def write_comment_file(comment_file: str, text: str) -> None:
    if not comment_file:
        return
    path = Path(comment_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def cmd_issue(root: Path, today: str | None = None) -> int:
    title = os.environ.get("ISSUE_TITLE", "")
    body = os.environ.get("ISSUE_BODY", "")
    user = os.environ.get("ISSUE_USER", "")
    _issue_number = os.environ.get("ISSUE_NUMBER", "")
    comment_file = os.environ.get("COMMENT_FILE", "")

    data_dir = root / "data"
    readme_path = root / "README.md"

    if title.startswith("four|"):
        game_path = data_dir / "game.json"
        state = load_json(game_path, default_game_state())
        changed, reply = handle_four_issue(state, title, user, today=today)
        if changed:
            save_json(game_path, state)
            update_readme_sections(readme_path, {"MOONFOUR": render_moonfour(state)})
    elif title.startswith("guestbook|"):
        gb_path = data_dir / "guestbook.json"
        state = load_json(gb_path, default_guestbook_state())
        changed, reply = handle_guestbook_issue(state, title, body, user, today=today)
        if changed:
            save_json(gb_path, state)
            update_readme_sections(readme_path, {"GUESTBOOK": render_guestbook(state)})
    else:
        reply = (
            "Unrecognized command title. Supported titles are `four|drop|1`..`7` "
            "for Moon Four and `guestbook|<message>` for the Guestbook.\n\n"
            f"Back to the profile: {PROFILE_URL}\n"
        )

    write_comment_file(comment_file, reply)
    return 0


def cmd_activity(root: Path) -> int:
    token = os.environ.get("GITHUB_TOKEN", "").strip() or None
    events = fetch_public_events(OWNER, token=token)
    enrich_push_messages(events, token=token)
    readme_path = root / "README.md"
    update_readme_sections(readme_path, {"ACTIVITY": render_activity(events)})
    return 0


def cmd_render(root: Path) -> int:
    data_dir = root / "data"
    readme_path = root / "README.md"
    game_state = load_json(data_dir / "game.json", default_game_state())
    guestbook_state = load_json(data_dir / "guestbook.json", default_guestbook_state())

    sections: dict[str, str] = {
        "MOONFOUR": render_moonfour(game_state),
        "GUESTBOOK": render_guestbook(guestbook_state),
    }
    raw_readme = readme_path.read_bytes().decode("utf-8")
    if not get_marker_section(raw_readme, "ACTIVITY").strip():
        sections["ACTIVITY"] = render_activity([])
    update_readme_sections(readme_path, sections)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="MoonBorn0 interactive profile manager")
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Repository root directory (defaults to parent of scripts/).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("issue", help="Process an opened GitHub issue")
    sub.add_parser("activity", help="Fetch public GitHub activity and update README")
    sub.add_parser("render", help="Re-render README sections from current state")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    root: Path = args.root
    if args.command == "issue":
        return cmd_issue(root)
    if args.command == "activity":
        return cmd_activity(root)
    if args.command == "render":
        return cmd_render(root)
    parser.error(f"Unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
