"""Account quotas from agy usage, separate from the tokens in Bridge's ledger (ON-055)."""
from __future__ import annotations

import json
import time
from datetime import datetime
from typing import Any

from bridge import system
from bridge.check import ask_program
from bridge.codex_limits import expire_windows


def windows_from(output: str) -> list[dict[str, Any]]:
    command = json.loads(output)["command"]
    if command["name"] != "usage":
        return []
    windows = []
    for group in command["data"]["groups"]:
        name = group["name"]
        if not isinstance(name, str) or not name:
            continue
        for bucket in group["buckets"]:
            period = bucket["window"]
            minutes = {"weekly": 10080, "5h": 300}.get(period)
            if not minutes:
                continue
            left = bucket.get("remaining_fraction")
            valid = type(left) in (int, float) and 0 <= left <= 1
            reset = bucket.get("reset_time")
            windows.append({
                "label": f"{name} · {period}",
                "group": name,
                "window": period,
                "minutes": minutes,
                "used_percent": round((1 - left) * 100, 2) if valid else None,
                "resets_at": datetime.fromisoformat(reset).timestamp() if reset else None,
            })
    return windows


class AgyLimits:
    def __init__(self, program: str) -> None:
        self.program = program
        self._reading: dict[str, Any] | None = None

    async def refresh_limits(self) -> bool:
        before = self._reading
        try:
            code, output = await ask_program([self.program, "usage", "--json"], system.harness_job())
            windows = windows_from(output) if code == 0 else []
        except (OSError, KeyError, TypeError, AttributeError, ValueError, OverflowError):
            windows = []
        if windows:
            self._reading = {"source": "live", "as_of": time.time(), "windows": windows}
        elif before:
            self._reading = {**before, "source": "log"}
        return before != self._reading

    def limits(self, now: float) -> dict[str, Any] | None:
        return expire_windows(self._reading, now) if self._reading else None
