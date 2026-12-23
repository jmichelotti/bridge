"""What a chat still waits for after its turn (ON-039)."""
from __future__ import annotations

import pytest

from bridge.background import waits_for

NOW = 10_000.0


def _task(what: str = "command", command: str = "pytest -q", age: float = 5.0, background: bool = True) -> dict:
    return {"task_id": "t", "tool_id": "x", "what": what, "description": "d", "background": background, "command": command, "ts": NOW - age}


REVIEW = "python ~/.claude/skills/round-table/rt-codex.py --thread 2026-12-23-x --stage 02 --role review --task-file t.md"


@pytest.mark.parametrize(
    ("tasks", "what"),
    [
        ([], ""),
        ([_task()], "a command"),
        ([_task(), _task()], "2 commands"),
        ([_task("agent", "")], "a subagent"),
        ([_task("agent", ""), _task("agent", "")], "2 subagents"),
        ([_task(command=REVIEW)], "the reviewer"),
        ([_task(command=REVIEW), _task(command=REVIEW)], "2 reviewers"),
        ([_task(), _task("agent", "")], "2 tasks"),
        ([_task(background=False)], ""),  # its step is still open, so the turn is too
        ([_task(age=3601)], ""),  # whatever it is, nobody waits for it any more
        ([_task(command="python -m http.server 8765 --bind 127.0.0.1")], ""),
        ([_task(command="npm run dev")], ""),
        ([_task(command="npx vite --port 3000")], ""),
        ([_task(command="uvicorn app:app --reload")], ""),
        ([_task(command="tail -f build.log")], ""),
        ([_task(command="npm run dev"), _task()], "a command"),
        ([_task(command="python scripts/reserve_ids.py")], "a command"),
        ([_task(command="python tests/test_server.py")], "a command"),
        ([_task(command="cat rt-codex.py")], "a command"),
    ],
)
def test_waits_for(tasks, what):
    assert waits_for(tasks, NOW) == what
