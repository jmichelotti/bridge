"""How much of the OpenCode Go plan is used (ON-042).

opencode.ai tells the percentages, for the whole account, in answer to one small request. The dollars come from opencode's own history on
this PC, so they cover its use outside Bridge too. Bridge reads that history and the key for the request from opencode's folder and writes
nothing there. The key goes to the meter and nowhere else: it is read anew for each request, and no message ever holds it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import sqlite3
import time
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import aiohttp

from bridge.codex_limits import expire_windows

logger = logging.getLogger(__name__)

METER = "https://opencode.ai/inference/go/v1/usage"  # https://opencode.ai/docs/go/, "Usage"
MIN_AGE = 1800.0
QUICK_TRIES = 3  # after nobody answered, before it waits for MIN_AGE again: the PC may just have woken up
HISTORY_AGE = 10.0  # every open page asks when a turn ends
_TIMEOUT = 15.0
_WINDOWS = (("rolling", "5h", 300), ("weekly", "7d", 10080), ("monthly", "month", 43200))
# One answer is one message, and a turn has as many as it has steps. Free models cost 0; with any other, 0 for tokens means that opencode knows no price.
_MONTH = """
    SELECT SUM(cost), COUNT(DISTINCT turn), COUNT(DISTINCT CASE WHEN unpriced THEN turn END)
    FROM (
        SELECT
            json_extract(data, '$.parentID') AS turn,
            json_extract(data, '$.cost') AS cost,
            COALESCE(json_extract(data, '$.cost'), 0) = 0
                AND json_extract(data, '$.tokens.input') + json_extract(data, '$.tokens.output') > 0
                AND json_extract(data, '$.modelID') NOT LIKE '%-free' AS unpriced
        FROM message
        WHERE time_created >= ? AND json_extract(data, '$.role') = 'assistant' AND json_extract(data, '$.providerID') = 'opencode-go'
    )
"""


def _clock() -> float:
    return time.time()


class GoUsageError(Exception):
    """The meter could not be read."""


class _NoAnswer(GoUsageError):
    """Nobody answered."""


def opencode_home() -> Path:
    """Where opencode keeps its login and its history."""
    own = os.environ.get("BRIDGE_OPENCODE_DIR")
    if own:
        return Path(own)
    data = os.environ.get("XDG_DATA_HOME")
    return (Path(data) if data else Path.home() / ".local" / "share") / "opencode"


# ---- the meter ----


def normalize_go_usage(reply: Any, *, as_of: float) -> dict[str, Any]:
    """Reduce the meter's answer to what Bridge shows."""
    usage = reply.get("usage") if isinstance(reply, dict) else None
    windows = []
    for name, label, minutes in _WINDOWS:
        meter = usage.get(name) if isinstance(usage, dict) else None
        if meter is None:
            continue
        used = meter.get("percent") if isinstance(meter, dict) else None
        if isinstance(used, bool) or not isinstance(used, (int, float)) or not math.isfinite(used):
            raise GoUsageError("opencode sent an unreadable answer")
        resets_at: float | None = None
        try:
            at = datetime.fromisoformat(str(meter.get("resetsAt")))
            resets_at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()
        except ValueError:
            pass
        if name == "rolling" and used == 0 and resets_at is not None and abs(resets_at - as_of - minutes * 60) < 60:
            resets_at = None  # it has not begun: opencode then says "five hours from now", whenever it is asked
        windows.append({"label": label, "minutes": minutes, "used_percent": max(0, min(100, round(used))), "resets_at": resets_at})
    if not windows:
        raise GoUsageError("opencode sent an unreadable answer")
    return {"source": "live", "as_of": as_of, "windows": windows}


def _go_key(home: Path) -> str | None:
    try:
        key = json.loads((home / "auth.json").read_text(encoding="utf-8"))["opencode-go"]["key"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return key if isinstance(key, str) and key else None


async def _ask(url: str, key: str) -> Any:
    """The meter's answer. An exception of aiohttp's can hold the request with its key, so none gets out of here."""
    problem: GoUsageError
    try:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_TIMEOUT)) as http,
            http.get(url, headers={"Authorization": f"Bearer {key}"}, allow_redirects=False) as reply,
        ):
            if reply.status == 200:
                return json.loads(await reply.text())
            problem = GoUsageError(f"opencode answered {reply.status}")
    except (aiohttp.ClientConnectionError, TimeoutError) as exc:
        problem = _NoAnswer(f"nobody answered ({type(exc).__name__})")
    except (aiohttp.ClientError, ValueError) as exc:
        problem = GoUsageError(f"opencode sent an unreadable answer ({type(exc).__name__})")
    raise problem


# ---- the history ----


@dataclass(frozen=True)
class GoMonth:
    """What this PC used of the plan since a moment, at opencode's list prices."""

    dollars: float | None  # None: not known
    turns: int
    unpriced: int  # turns with an answer that opencode knows no price for


_NOT_KNOWN = GoMonth(None, 1, 0)  # one turn, so that the page shows a dash and no zero


def _state(path: Path) -> tuple[bool, tuple[int, int] | None]:
    """Whether opencode has its history open, and how the file is. While it is open, neither size nor time need to change with a new turn."""
    try:
        file = path.stat()
    except OSError:
        return False, None
    return path.with_name(f"{path.name}-wal").exists(), (file.st_size, file.st_mtime_ns)


def history_connection(path: Path, is_open: bool) -> sqlite3.Connection:
    # Read plainly, a history that nobody has open would get two new files beside it. Read as unchangeable, an open one would lack its newest turns.
    how = "mode=ro" if is_open else "mode=ro&immutable=1"
    return sqlite3.connect(f"{path.as_uri()}?{how}", uri=True, timeout=2.0)


def _read_history(path: Path, is_open: bool, since: float) -> GoMonth:
    with closing(history_connection(path, is_open)) as con:
        dollars, turns, unpriced = con.execute(_MONTH, (int(since * 1000),)).fetchone()
    if turns and turns == unpriced:
        return GoMonth(None, turns, unpriced)
    return GoMonth(float(dollars or 0.0), turns, unpriced)


class OpencodeLimits:
    """Keeps the meter's last answer, marked ``log`` while it cannot be asked, and what this PC used since the month began."""

    def __init__(self, home: Path | None = None, url: str = METER) -> None:
        self.home = home or opencode_home()
        self._url = url
        self._reading: dict[str, Any] | None = None
        self._asked_at = -math.inf
        self._unanswered = 0  # in a row
        self._history = asyncio.Lock()
        self._month: GoMonth | None = None
        self._since = 0.0
        self._state: tuple[bool, tuple[int, int] | None] | None = None
        self._read_at = -math.inf

    async def refresh_limits(self) -> bool:
        """Ask the meter if its last answer is old enough, and look into the history; true when what Bridge shows changed."""
        before = self._shown()
        if self._is_due(_clock()):
            key = _go_key(self.home)
            if key is None:
                self._reading = None  # logged out, so nobody can say how much is used now
            else:
                await self._read_meter(key)
        if self._month is not None:
            await self.month(self._since)
        return self._shown() != before

    async def _read_meter(self, key: str) -> None:
        self._asked_at = _clock()
        try:
            self._reading = normalize_go_usage(await _ask(self._url, key), as_of=time.time())
            self._unanswered = 0
        except GoUsageError as exc:
            logger.warning("Asking for the use of OpenCode Go failed: %s", exc)
            if self._reading is not None:
                self._reading = {**self._reading, "source": "log"}
            self._unanswered = self._unanswered + 1 if isinstance(exc, _NoAnswer) else 0
            if 0 < self._unanswered <= QUICK_TRIES:
                self._asked_at = -math.inf

    def limits(self, now: float) -> dict[str, Any] | None:
        return None if self._reading is None else expire_windows(self._reading, now)

    async def month(self, since: float) -> GoMonth:
        """What this PC used since then. The history is read again only if it can have changed, and not at every question."""
        async with self._history:
            path = self.home / "opencode.db"
            state = _state(path)
            unchanged = state == self._state and not state[0]
            if self._month is not None and since == self._since and (unchanged or _clock() - self._read_at < HISTORY_AGE):
                return self._month
            if state[1] is None:
                month = GoMonth(0.0, 0, 0)  # opencode was never used here
            else:
                try:
                    month = await asyncio.to_thread(_read_history, path, state[0], since)
                except sqlite3.Error as exc:
                    logger.warning("Reading opencode's history failed: %s", exc)
                    month = _NOT_KNOWN
            self._month, self._since, self._state, self._read_at = month, since, state, _clock()
            return month

    def _is_due(self, now: float) -> bool:
        if now - self._asked_at >= MIN_AGE:
            return True
        windows = self._reading["windows"] if self._reading is not None else []  # one that began anew since then has no number now
        return any(w["resets_at"] is not None and self._asked_at < w["resets_at"] <= now for w in windows)

    def _shown(self) -> Any:
        # The time of a live answer is not shown, so a newer one that says the same is not a change.
        dollars = self._month.dollars if self._month is not None else None
        return self._reading and (self._reading["source"], self._reading["windows"]), None if dollars is None else round(dollars, 2)
