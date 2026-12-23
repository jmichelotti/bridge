"""Which work in the background a chat still waits for after its turn (ON-039)."""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

WAIT_SECONDS = 3600.0

# Commands that are made to stay. Nobody waits for a dev server to end.
_STAYS = re.compile(
    r"\bhttp\.server\b|\brunserver\b|(?:^|[\s;&|/\\])(?:uvicorn|gunicorn|vite|nodemon|live-server|serve|webpack-dev-server)(?:\.exe|\.cmd)?(?=\s|$)"
    r"|\s--?(?:reload|watch)\b|\btail\s+(?:-\w+\s+)*-\w*[fF]\b|\b(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?(?:dev|start|serve|watch)\b"
)
_DRIVER = re.compile(r"rt-codex\.py[\"']?\s")


def reviewer_of(command: str) -> dict[str, str] | None:
    """The round-table turn a command runs, or None when it runs none: it may only read or list the driver."""
    found = _DRIVER.search(command)
    if found is None:
        return None
    rest = command[found.end() :]
    given = {name: value for name, value in re.findall(r"--(thread|stage|role|model|participant)[=\s]+[\"']?([\w.\-]+)", rest)}
    return given if given.get("thread") and given.get("stage") else None


def waits_for(tasks: Iterable[dict[str, Any]], now: float) -> str:
    """What to say of a chat whose turn is over: "a command", "the reviewer", "2 subagents". "" when there is nothing to wait for."""
    sorts: list[str] = []
    for task in tasks:
        command = str(task.get("command") or "")
        if not task.get("background") or now - float(task.get("ts") or now) > WAIT_SECONDS or _STAYS.search(command):
            continue
        sorts.append("subagent" if task.get("what") == "agent" else "reviewer" if reviewer_of(command) else "command")
    if not sorts:
        return ""
    if len(sorts) == 1:
        return "the reviewer" if sorts[0] == "reviewer" else f"a {sorts[0]}"
    return f"{len(sorts)} {sorts[0] if len(set(sorts)) == 1 else 'task'}s"
