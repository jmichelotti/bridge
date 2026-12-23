"""Tests for the Mistral Vibe allowance reading (vibe itself is never run)."""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

import bridge.vibe_limits as vibe_limits
from bridge.vibe_limits import VibeLimits, VibeLimitsError, normalize_vibe_limits, read_vibe_limits

RESET = 1798761600.0  # 2027-01-01 UTC


def _reply(used: float = 4.55, **budget: object) -> dict:
    return {
        "account": {
            "status": "ready",
            "plan": {"kind": "chat", "name": "EDU"},
            "apiKey": {"preview": "****abcd"},
            "budget": {"usagePercentage": used, "resetAt": "2027-01-01T00:00:00Z", "paygEnabled": False, **budget},
        }
    }


def _window(used: int | None) -> dict:
    return {"label": "month", "minutes": 43200, "used_percent": used, "resets_at": RESET}


def test_normalize() -> None:
    assert normalize_vibe_limits(_reply(), as_of=7.0) == {"source": "live", "as_of": 7.0, "windows": [_window(5)]}
    assert normalize_vibe_limits(_reply(130), as_of=7.0)["windows"][0]["used_percent"] == 100
    assert normalize_vibe_limits(_reply(resetAt=None), as_of=7.0)["windows"][0]["resets_at"] is None
    assert normalize_vibe_limits({"account": {"status": "ready", "budget": None}}, as_of=7.0) is None
    for bad in ({}, {"account": {"status": "unavailable", "budget": None}}, _reply(float("nan")), {"account": {"budget": {}}}):
        with pytest.raises(VibeLimitsError):
            normalize_vibe_limits(bad, as_of=7.0)


def test_note_reports_only_a_change_that_shows() -> None:
    limits = VibeLimits(["vibe-app-server"], Path("."))
    assert limits.limits(0) is None
    assert limits.note(_reply(4.55), 10.0) and limits.changed.is_set()
    limits.changed.clear()
    assert not limits.note(_reply(4.7), 20.0) and not limits.changed.is_set()
    assert limits.limits(30.0) == {"source": "live", "as_of": 20.0, "windows": [_window(5)]}
    assert limits.limits(RESET + 1)["windows"] == [_window(None)]  # the month is over
    assert not limits.note({"nonsense": 1}, 40.0)
    # Vibe answers like this when its own billing call was slow, too.
    assert not limits.note({"account": {"status": "ready", "budget": None}}, 40.0)
    assert limits.limits(30.0)["windows"] == [_window(5)]


def test_own_runs_are_rare_and_a_failed_one_keeps_the_last_reading(monkeypatch: pytest.MonkeyPatch) -> None:
    replies: list = [_reply(4), VibeLimitsError("no"), _reply(9)]
    runs = 0

    async def read(_argv: list[str], _folder: Path) -> dict:
        nonlocal runs
        runs += 1
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(vibe_limits, "read_vibe_limits", read)

    async def main() -> None:
        limits = VibeLimits(["vibe-app-server"], Path("."))
        assert await limits.refresh_limits()
        assert not limits.changed.is_set()  # the caller already knows
        assert not await limits.refresh_limits() and runs == 1
        monkeypatch.setattr(vibe_limits, "MIN_AGE", 0.0)
        assert await limits.refresh_limits()
        assert (limits.limits(0)["source"], limits.limits(0)["windows"]) == ("log", [_window(4)])
        assert await limits.refresh_limits()
        assert (limits.limits(0)["source"], limits.limits(0)["windows"]) == ("live", [_window(9)])
        monkeypatch.setattr(vibe_limits, "MIN_AGE", 1800.0)
        limits.note(_reply(10), 1.0)  # a turn's reading counts as a look
        assert not await limits.refresh_limits() and runs == 3

    asyncio.run(main())


_SERVER = """
import json, os, sys
for line in sys.stdin:
    msg = json.loads(line)
    with open(LOG, "a") as fh: fh.write(json.dumps([msg, os.environ.get("VIBE_ENABLE_MCP")]) + "\\n")
    m = msg["method"]
    if m == "initialized": continue
    result = {"initialize": {}, "session/start": {"state": {"session": {"id": "s1"}}}, "account/read": REPLY}[m]
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
"""


def test_the_run_saves_no_session_and_allows_nothing(tmp_path: Path) -> None:
    log, script = tmp_path / "log", tmp_path / "server.py"
    script.write_text(f"LOG = {str(log)!r}\nREPLY = {_reply()!r}\n{_SERVER}", encoding="utf-8")
    assert asyncio.run(asyncio.wait_for(read_vibe_limits([sys.executable, "-B", str(script)], tmp_path), 20)) == _reply()
    lines = [json.loads(x) for x in log.read_text().splitlines()]
    assert [m["method"] for m, _ in lines] == ["initialize", "initialized", "session/start", "account/read"]
    start = lines[2][0]["params"]
    assert start["kind"] == "ephemeral" and start["agentConfig"]["enabledTools"] == ["bridge-allows-nothing"]
    assert {mcp for _, mcp in lines} == {"false"}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["log", "server.py"]


def test_a_run_that_fails_says_so(tmp_path: Path) -> None:
    script = tmp_path / "server.py"
    script.write_text("raise SystemExit(3)", encoding="utf-8")
    for argv in ([sys.executable, "-B", str(script)], [str(tmp_path / "gone.exe")]):
        with pytest.raises(VibeLimitsError):
            asyncio.run(asyncio.wait_for(read_vibe_limits(argv, tmp_path), 20))
