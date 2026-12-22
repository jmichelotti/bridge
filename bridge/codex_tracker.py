"""Keeps Codex's imported turns and remaining limits current while Bridge runs (ON-032)."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from bridge.codex_limits import CodexLimitsError, expire_windows, normalize_limits, read_live_limits
from bridge.codex_usage import CodexImporter

logger = logging.getLogger(__name__)


class CodexTracker:
    def __init__(self, importer: CodexImporter, argv: list[str]) -> None:
        self.argv = argv
        self._importer = importer
        self._live: dict[str, Any] | None = None
        self._live_ok = False

    async def import_logs(self) -> bool:
        """Import new Codex turns; true when the ledger changed."""
        return await asyncio.to_thread(self._importer.scan) > 0

    async def refresh_limits(self) -> bool:
        """Look the limits up; true when what Bridge shows changed."""
        before = self._current()
        try:
            self._live = await read_live_limits(self.argv)
            self._live_ok = True
        except CodexLimitsError as exc:
            if self._live_ok or self._live is None:
                logger.warning("Codex limits lookup failed: %s", exc)
            self._live_ok = False
        after = self._current()
        return _shown(before) != _shown(after)

    def limits(self, now: float) -> dict[str, Any] | None:
        current = self._current()
        return None if current is None else expire_windows(current, now)

    def _current(self) -> dict[str, Any] | None:
        """The live reading, or the newest known one marked ``log`` when the lookup is failing."""
        if self._live_ok:
            return self._live
        known = [] if self._live is None else [{**self._live, "source": "log"}]
        raw, at = self._importer.latest_limits, self._importer.latest_limits_at
        if raw is not None and at is not None:
            logged = normalize_limits(raw, source="log", as_of=at)
            if logged is not None:
                known.append(logged)
        return max(known, key=lambda limits: limits["as_of"], default=None)


def _shown(limits: dict[str, Any] | None) -> Any:
    # A live reading's time is not shown, so a newer identical one is not a change.
    if limits is None or limits["source"] == "log":
        return limits
    return limits["windows"]
