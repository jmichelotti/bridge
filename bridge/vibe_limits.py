"""How much of the Mistral Vibe monthly allowance is used (ON-037).

Open sessions report it after each turn. Without one, a short ``vibe-app-server`` run asks for ``account/read`` in a
session that Vibe does not save. No prompt is sent, so no model runs.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bridge.adapters.acp import AcpError
from bridge.adapters.vibe import SETUP_TIMEOUT, VibeClient, ignore, refuse_request, start_server
from bridge.adapters.vibe_options import NOTHING, read_user_config, session_env, vibe_home
from bridge.codex_limits import expire_windows

logger = logging.getLogger(__name__)

MIN_AGE = 1800.0  # each run takes about 5 s of processor time
_MONTH_MINUTES = 43200


class VibeLimitsError(Exception):
    """The allowance could not be read."""


def normalize_vibe_limits(reply: dict[str, Any], *, as_of: float) -> dict[str, Any] | None:
    """Reduce the reply to what Bridge shows; None for an account without an allowance."""
    account = reply.get("account")
    if not isinstance(account, dict):
        raise VibeLimitsError("vibe sent an unreadable answer")
    budget = account.get("budget")
    if budget is None and account.get("status") == "ready":
        return None
    used = budget.get("usagePercentage") if isinstance(budget, dict) else None
    if isinstance(used, bool) or not isinstance(used, (int, float)) or not math.isfinite(used):
        raise VibeLimitsError("vibe reported no allowance")
    resets_at: float | None = None
    try:
        at = datetime.fromisoformat(str(budget.get("resetAt")))
        resets_at = (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()
    except ValueError:
        pass
    window = {"label": "month", "minutes": _MONTH_MINUTES, "used_percent": max(0, min(100, round(used))), "resets_at": resets_at}
    return {"source": "live", "as_of": as_of, "windows": [window]}


async def read_vibe_limits(argv: list[str], folder: Path) -> dict[str, Any]:
    """Run ``argv`` once and return its ``account/read`` reply."""
    client: VibeClient | None = None
    try:
        env = session_env(read_user_config(vibe_home()), os.environ, folder, NOTHING)
        client = VibeClient(argv, folder, ignore, refuse_request, ignore, env=env)
        await start_server(client)
        agent = {"cwd": str(folder), "agent": "ask", "enabledTools": NOTHING.enabled, "disabledTools": ["cron"]}
        started = await client.call("session/start", {"agentConfig": agent, "kind": "ephemeral"}, timeout=SETUP_TIMEOUT)
        return await client.call("account/read", {"sessionId": started["state"]["session"]["id"]}, timeout=SETUP_TIMEOUT)
    except (AcpError, KeyError, TypeError, ValueError) as exc:
        raise VibeLimitsError(f"could not ask vibe: {exc}") from exc
    finally:
        if client is not None:
            await client.close()


class VibeLimits:
    """Keeps the last reading, from a session's turn or from a run of its own; marked ``log`` while the runs fail."""

    def __init__(self, argv: list[str], folder: Path) -> None:
        self.argv = argv
        self.folder = folder
        self.changed = asyncio.Event()  # a session's reading changed what Bridge shows
        self._reading: dict[str, Any] | None = None
        self._looked_at = -math.inf

    def note(self, account_reply: dict[str, Any], now: float) -> bool:
        """Take a reading an open session made; true when what Bridge shows changed."""
        before = self._shown()
        try:
            self._take(normalize_vibe_limits(account_reply, as_of=now))
        except VibeLimitsError as exc:
            logger.info("Unusable Vibe allowance reading: %s", exc)
            return False
        self._looked_at = time.monotonic()
        if self._shown() == before:
            return False
        self.changed.set()
        return True

    async def refresh_limits(self) -> bool:
        """Look the allowance up if the last look is old enough; true when what Bridge shows changed."""
        if time.monotonic() - self._looked_at < MIN_AGE:
            return False
        self._looked_at = time.monotonic()
        before = self._shown()
        try:
            self._take(normalize_vibe_limits(await read_vibe_limits(self.argv, self.folder), as_of=time.time()))
        except VibeLimitsError as exc:
            logger.warning("Vibe allowance lookup failed: %s", exc)
            if self._reading is not None:
                self._reading = {**self._reading, "source": "log"}
        return self._shown() != before

    def _take(self, reading: dict[str, Any] | None) -> None:
        # Vibe also reports no allowance when its own billing lookup was slow, so that does not erase one that is known.
        if reading is not None:
            self._reading = reading

    def limits(self, now: float) -> dict[str, Any] | None:
        return None if self._reading is None else expire_windows(self._reading, now)

    def _shown(self) -> Any:
        # A live reading's time is not shown, so a newer identical one is not a change.
        return self._reading and (self._reading["source"], self._reading["windows"])
