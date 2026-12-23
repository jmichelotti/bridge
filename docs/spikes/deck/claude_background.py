"""What does Claude Code say about work that goes on in the background? (ON-039, the deck)

    uv run python docs/spikes/deck/claude_background.py OUT.jsonl

One real Claude Code turn on haiku in a scratch repository, with Bridge's own adapter: a command in the background that
ends well, one that fails, and a subagent. Writes every system message about them, and every tool step, as they came:
{"at": seconds, "raw": {...}} and {"at": seconds, "event": {...}}. About $0.03 at list price.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from bridge.adapters import claude  # noqa: E402
from bridge.events import Event  # noqa: E402

ASK = (
    "Do exactly this, in one step with three tool calls: 1. Bash with run_in_background true: `sleep 5; echo all good`. "
    "2. Bash with run_in_background true: `sleep 7; echo broken; exit 3`. 3. The Agent tool with subagent_type Explore and description "
    "'Count the files': ask it to say how many files are in this folder, and nothing else. Then end your turn with the word started. When you are told that they have ended, say only: ok."
)
QUIET = 14.0


async def main(out: Path) -> None:
    began, last = time.monotonic(), time.monotonic()
    lines: list[dict[str, Any]] = []
    real = claude.map_message

    def spy(message: Any, turn_id: str | None, state: Any) -> list[Event]:
        nonlocal last
        raw = message if isinstance(message, dict) else {"type": "system", "subtype": getattr(message, "subtype", None), **(getattr(message, "data", None) or {})}
        if raw.get("type") == "system" and ("task" in str(raw.get("subtype")) or raw.get("subtype") in ("session_state_changed", "background_tasks_changed")):
            lines.append({"at": round(time.monotonic() - began, 2), "raw": raw})
            last = time.monotonic()
        return real(message, turn_id, state)

    claude.map_message = spy
    done = 0

    async def emit(event: Event) -> None:
        nonlocal done, last
        last = time.monotonic()
        if event.kind in ("tool_started", "tool_updated", "turn_done", "state"):
            lines.append({"at": round(time.monotonic() - began, 2), "event": {"kind": event.kind, "data": event.data, "turn_id": event.turn_id, "parent_id": event.parent_id}})
        done += event.kind == "turn_done"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        repo = Path(tmp) / "work"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        for name in ("a.txt", "b.txt"):
            (repo / name).write_text("x\n", encoding="utf-8")
        session = await claude.ClaudeAdapter().open(repo, {"model": "haiku", "effort": "low", "mode": "auto"}, None, emit)
        try:
            await session.send([{"type": "text", "text": ASK}], "turn-1")
            while time.monotonic() - began < 90 and (not done or time.monotonic() - last < QUIET):
                await asyncio.sleep(0.2)
        finally:
            await session.close()
    out.write_text("".join(json.dumps(line, ensure_ascii=False, default=str) + "\n" for line in lines), encoding="utf-8")
    print(len(lines), "lines,", done, "turns ended")


asyncio.run(main(Path(sys.argv[1])))
