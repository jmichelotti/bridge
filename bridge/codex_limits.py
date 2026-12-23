"""How much of the Codex allowance is used (ON-032, ON-034).

Asks ``codex app-server`` for ``account/rateLimits/read``, an account lookup that runs no model
turn. The same figures also appear in Codex's session logs, in a slightly different shape.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import subprocess
import time
from typing import Any

logger = logging.getLogger(__name__)

STREAM_LIMIT = 4 * 1024 * 1024


class CodexLimitsError(Exception):
    """The limits could not be read."""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _label(minutes: int) -> str:
    if minutes % 1440 == 0:
        return f"{minutes // 1440}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def normalize_limits(raw: dict[str, Any], *, source: str, as_of: float) -> dict[str, Any] | None:
    """Reduce either shape of Codex's snapshot to what Bridge shows; None without any window."""
    windows: list[dict[str, Any]] = []
    for slot in ("primary", "secondary"):
        window = raw.get(slot)
        if not isinstance(window, dict):
            continue
        used = _number(window.get("usedPercent", window.get("used_percent")))
        minutes = _number(window.get("windowDurationMins", window.get("window_minutes")))
        if used is None or minutes is None or minutes < 1:
            continue
        windows.append(
            {
                "label": _label(int(minutes)),
                "minutes": int(minutes),
                "used_percent": max(0, min(100, round(used))),
                "resets_at": _number(window.get("resetsAt", window.get("resets_at"))),
            }
        )
    if not windows:
        return None
    windows.sort(key=lambda w: w["minutes"])
    return {"source": source, "as_of": as_of, "windows": windows}


def expire_windows(limits: dict[str, Any], now: float) -> dict[str, Any]:
    """A copy in which a window that has reset since the reading has no known percentage."""
    windows = [
        {**w, "used_percent": None} if w["resets_at"] is not None and w["resets_at"] <= now else dict(w)
        for w in limits["windows"]
    ]
    return {**limits, "windows": windows}


async def _ask(proc: asyncio.subprocess.Process) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None

    async def send(message: dict[str, Any]) -> None:
        proc.stdin.write(json.dumps(message).encode("utf-8") + b"\n")
        await proc.stdin.drain()

    async def reply(request_id: int) -> dict[str, Any]:
        while True:
            line = await proc.stdout.readline()
            if not line:
                raise CodexLimitsError("codex app-server closed without answering")
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict) or message.get("id") != request_id:
                continue
            result = message.get("result")
            if not isinstance(result, dict):
                raise CodexLimitsError(f"codex app-server refused: {message.get('error')}")
            return result

    client = {"name": "bridge", "version": "0.1.0"}
    await send({"id": 0, "method": "initialize", "params": {"clientInfo": client}})
    await reply(0)
    await send({"method": "initialized"})
    await send({"id": 1, "method": "account/rateLimits/read", "params": None})
    return await reply(1)


async def kill_tree(pid: int) -> None:
    """End a process and everything it started (Windows)."""
    killer = await asyncio.create_subprocess_exec(
        "taskkill", "/T", "/F", "/PID", str(pid),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    await killer.wait()


async def _end(proc: asyncio.subprocess.Process) -> None:
    """Let the server leave on end of input, else end its whole process tree.

    An npm install runs codex behind a ``.cmd`` shim. Killing only the shim leaves the real server
    holding the pipes, and ``proc.wait()`` would then never return.
    """
    if proc.stdin is not None:
        proc.stdin.close()
    try:
        await asyncio.wait_for(proc.wait(), 2.0)
        return
    except TimeoutError:
        pass
    if os.name == "nt":
        await kill_tree(proc.pid)
    else:
        proc.kill()
    try:
        await asyncio.wait_for(proc.wait(), 5.0)
    except TimeoutError:
        logger.warning("codex app-server (pid %s) did not end", proc.pid)


async def read_live_limits(argv: list[str], *, timeout: float = 20.0) -> dict[str, Any]:
    """Run ``argv`` (``codex app-server``) once and return the normalized limits."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=STREAM_LIMIT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as exc:
        raise CodexLimitsError(f"could not start codex: {exc}") from exc
    try:
        result = await asyncio.wait_for(_ask(proc), timeout)
    except TimeoutError as exc:
        raise CodexLimitsError("codex app-server did not answer in time") from exc
    except (OSError, ValueError) as exc:
        raise CodexLimitsError(f"could not talk to codex: {exc}") from exc
    finally:
        await _end(proc)

    raw = result.get("rateLimits")
    limits = (
        normalize_limits(raw, source="live", as_of=time.time()) if isinstance(raw, dict) else None
    )
    if limits is None:
        raise CodexLimitsError("codex reported no limits")
    return limits
