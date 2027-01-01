"""How much of Claude's 5-hour and 7-day plan limits is used (ON-034).

Asks Claude Code for ``get_usage`` over a short SDK connection. No prompt is sent, so no model turn
runs. The SDK has no public method for this request: if a Claude update drops it, the lookup fails
and the statusline goes back to showing only dollars.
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

from bridge import system
from bridge.adapters.claude_front import load
from bridge.codex_limits import expire_windows

logger = logging.getLogger(__name__)

_wait_for = asyncio.wait_for  # a test can keep the limit from running out until the lookup has connected

_WINDOWS = (("five_hour", "5h", 300), ("seven_day", "7d", 10080))


class ClaudeLimitsError(Exception):
    """The limits could not be read."""


def _timestamp(value: Any) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def normalize_claude_limits(reply: dict[str, Any], *, as_of: float) -> dict[str, Any] | None:
    """Reduce the reply to what Bridge shows; None for an account without plan limits."""
    if reply.get("rate_limits_available") is False:
        return None
    raw = reply.get("rate_limits")
    windows: list[dict[str, Any]] = []
    for key, label, minutes in _WINDOWS:
        window = raw.get(key) if isinstance(raw, dict) else None
        used = window.get("utilization") if isinstance(window, dict) else None
        if isinstance(used, bool) or not isinstance(used, (int, float)) or not math.isfinite(used):
            continue
        windows.append(
            {
                "label": label,
                "minutes": minutes,
                "used_percent": max(0, min(100, round(used))),
                "resets_at": _timestamp(window.get("resets_at")),
            }
        )
    if not windows:
        raise ClaudeLimitsError("claude reported no limits")
    return {"source": "live", "as_of": as_of, "windows": windows}


def _blanked_env() -> dict[str, str]:
    """Blank an outer Claude session's variables and any API key, for the lookup's process only.

    Bridge's own environment is left alone: other work reads it while a lookup runs.
    """
    keep = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_ENTRYPOINT"}  # the second is set by the SDK
    return {
        key: ""
        for key in os.environ
        if key.upper() not in keep
        and (key.upper().startswith("CLAUDE") or key.upper() == "ANTHROPIC_API_KEY")
    }


async def _ask(cli_path: str, cwd: Path) -> dict[str, Any]:
    sdk = await load("claude_agent_sdk")
    job = system.harness_job()
    try:
        client = sdk.ClaudeSDKClient(
            options=sdk.ClaudeAgentOptions(
                cli_path=cli_path if job is None else job.program(cli_path),
                cwd=str(cwd),
                # Nothing of the operator's runs for a lookup: no hooks, tools or MCP servers.
                setting_sources=[],
                tools=[],
                strict_mcp_config=True,
                env=_blanked_env(),
            )
        )
        try:
            await client.connect()
            return await client._query._send_control_request({"subtype": "get_usage"})  # type: ignore[union-attr]
        finally:
            await client.disconnect()
    finally:
        if job is not None:
            job.close()


async def read_claude_limits(
    cli_path: str, cwd: Path, *, timeout: float = 20.0
) -> dict[str, Any] | None:
    """Look the limits up once; None for an account without plan limits."""
    try:
        reply = await _wait_for(_ask(cli_path, cwd), timeout)
    except TimeoutError as exc:
        raise ClaudeLimitsError("claude did not answer in time") from exc
    except Exception as exc:
        raise ClaudeLimitsError(f"could not ask claude: {exc}") from exc
    if not isinstance(reply, dict):
        raise ClaudeLimitsError("claude sent an unreadable answer")
    return normalize_claude_limits(reply, as_of=time.time())


class ClaudeLimitsTracker:
    """Keeps the last reading; it is marked ``log`` while the lookup is failing."""

    def __init__(self, cli_path: str, cwd: Path) -> None:
        self.cli_path = cli_path
        self.cwd = cwd
        self._reading: dict[str, Any] | None = None
        self._failing = False

    async def refresh_limits(self) -> bool:
        """Look the limits up; true when what Bridge shows changed."""
        before = self._shown()
        try:
            self._reading = await read_claude_limits(self.cli_path, self.cwd)
            self._failing = False
        except ClaudeLimitsError as exc:
            if not self._failing:
                logger.warning("Claude limits lookup failed: %s", exc)
            self._failing = True
            if self._reading is not None:
                self._reading = {**self._reading, "source": "log"}
        return self._shown() != before

    def limits(self, now: float) -> dict[str, Any] | None:
        return None if self._reading is None else expire_windows(self._reading, now)

    def _shown(self) -> Any:
        # A live reading's time is not shown, so a newer identical one is not a change.
        return self._reading and (self._reading["source"], self._reading["windows"])
