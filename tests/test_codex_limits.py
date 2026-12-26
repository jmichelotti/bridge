"""Codex's usage limits (ON-032). A stand-in script plays `codex app-server`."""
from __future__ import annotations

import asyncio
import json
import os
import shlex
import sys
import time

import pytest

from bridge.codex_limits import (
    CodexLimitsError,
    expire_windows,
    normalize_limits,
    read_live_limits,
)
from tests.processes import alive

LIVE = {
    "limitId": "codex",
    "primary": {"usedPercent": 11, "windowDurationMins": 300, "resetsAt": 5_000},
    "secondary": {"usedPercent": 15, "windowDurationMins": 10080, "resetsAt": 9_000},
    "credits": {"hasCredits": False, "unlimited": False, "balance": "SECRET-BALANCE"},
}
LOGGED = {
    "limit_id": "codex",
    "primary": {"used_percent": 11.0, "window_minutes": 300, "resets_at": 5_000},
    "secondary": {"used_percent": 15.0, "window_minutes": 10080, "resets_at": 9_000},
}

SERVER = """
import json, sys, time
mode, record = sys.argv[1], sys.argv[2]
for line in sys.stdin:
    msg = json.loads(line)
    with open(record, "a", encoding="utf-8") as fh:
        fh.write(msg["method"] + "\\n")
    if mode == "hang":
        open(record + ".pid", "w").write(str(__import__("os").getpid()))
        time.sleep(60)
    if msg["method"] == "initialize":
        print(json.dumps({"id": msg["id"], "result": {}}), flush=True)
    elif msg["method"] == "account/rateLimits/read":
        if mode == "error":
            print(json.dumps({"id": msg["id"], "error": {"code": -1, "message": "signed out"}}), flush=True)
        elif mode == "quit":
            sys.exit(3)
        else:
            print(json.dumps({"method": "account/updated", "params": {}}), flush=True)
            print("not json", flush=True)
            print(json.dumps({"id": msg["id"], "result": {"rateLimits": LIVE, "accountId": "SECRET-ID"}}), flush=True)
"""


@pytest.fixture
def server(tmp_path):
    script = tmp_path / "standin.py"
    script.write_text(f"LIVE = {LIVE!r}\n" + SERVER, encoding="utf-8")
    record = tmp_path / "methods.txt"

    def argv(mode):
        return [sys.executable, str(script), mode, str(record)]

    argv.record = record
    return argv


def summary(limits):
    return [(w["label"], w["minutes"], w["used_percent"], w["resets_at"]) for w in limits["windows"]]


def test_both_shapes_normalize_alike():
    expected = [("5h", 300, 11, 5_000.0), ("7d", 10080, 15, 9_000.0)]
    live = normalize_limits(LIVE, source="live", as_of=1.0)
    logged = normalize_limits(LOGGED, source="log", as_of=2.0)
    assert summary(live) == summary(logged) == expected
    assert (live["source"], live["as_of"]) == ("live", 1.0)
    assert (logged["source"], logged["as_of"]) == ("log", 2.0)


@pytest.mark.parametrize(
    "minutes,label", [(300, "5h"), (10080, "7d"), (1440, "1d"), (90, "90m"), (43200, "30d")]
)
def test_window_labels(minutes, label):
    raw = {"primary": {"usedPercent": 1, "windowDurationMins": minutes, "resetsAt": 1}, "secondary": None}
    assert normalize_limits(raw, source="live", as_of=0)["windows"][0]["label"] == label


def test_windows_sorted_by_length():
    raw = {"primary": LIVE["secondary"], "secondary": LIVE["primary"]}
    assert [w["label"] for w in normalize_limits(raw, source="live", as_of=0)["windows"]] == ["5h", "7d"]


def test_used_percent_is_clamped():
    raw = {"primary": {"usedPercent": 104, "windowDurationMins": 300, "resetsAt": 1}}
    assert normalize_limits(raw, source="live", as_of=0)["windows"][0]["used_percent"] == 100


@pytest.mark.parametrize("raw", [{}, {"primary": None, "secondary": None}, {"primary": {"usedPercent": "x"}}])
def test_no_usable_window_gives_none(raw):
    assert normalize_limits(raw, source="live", as_of=0) is None


def test_passed_reset_has_no_percent():
    limits = normalize_limits(LIVE, source="log", as_of=1.0)
    later = expire_windows(limits, 5_000)
    assert [w["used_percent"] for w in later["windows"]] == [None, 15]
    assert [w["used_percent"] for w in limits["windows"]] == [11, 15]


def test_live_lookup_sends_only_the_allowed_methods(server):
    before = time.time()
    limits = asyncio.run(read_live_limits(server("ok")))
    assert summary(limits) == [("5h", 300, 11, 5_000.0), ("7d", 10080, 15, 9_000.0)]
    assert limits["source"] == "live"
    assert before <= limits["as_of"] <= time.time()
    assert server.record.read_text(encoding="utf-8").split() == [
        "initialize",
        "initialized",
        "account/rateLimits/read",
    ]


def test_result_holds_no_account_details(server):
    limits = asyncio.run(read_live_limits(server("ok")))
    assert "SECRET" not in json.dumps(limits)


def test_hung_lookup_is_killed(server, tmp_path):
    started = time.monotonic()
    with pytest.raises(CodexLimitsError):
        asyncio.run(read_live_limits(server("hang"), timeout=2.0))
    assert time.monotonic() - started < 10
    assert not alive(int((tmp_path / "methods.txt.pid").read_text()))


@pytest.mark.scope
@pytest.mark.skipif(os.name == "nt", reason="Linux: npm's codex is a script that starts the program and waits")
@pytest.mark.parametrize("mode", ["ok", "hang"])
def test_lookup_through_a_script_ends(server, tmp_path, mode):
    """Killing the script alone would leave the real server, which also keeps the pipes open."""
    script = tmp_path / "codex"
    script.write_text(f"#!/bin/sh\nsleep 60 &\n{shlex.join(server(mode))}\n", encoding="utf-8")
    script.chmod(0o755)

    async def lookup():
        return await asyncio.wait_for(read_live_limits([str(script)], timeout=2.0), 15)

    started = time.monotonic()
    if mode == "ok":
        assert summary(asyncio.run(lookup()))[0][2] == 11
    else:
        with pytest.raises(CodexLimitsError):
            asyncio.run(lookup())
        assert not alive(int((tmp_path / "methods.txt.pid").read_text()))
    assert time.monotonic() - started < 6


def test_lookup_that_cannot_be_held_does_not_start(server, monkeypatch):
    def refuses():
        raise OSError("no bus")

    monkeypatch.setattr("bridge.system.harness_job", refuses)
    with pytest.raises(CodexLimitsError, match="no bus"):
        asyncio.run(read_live_limits(server("ok")))
    assert not server.record.exists()


@pytest.mark.parametrize("mode", ["error", "quit"])
def test_error_reply_raises(server, mode):
    with pytest.raises(CodexLimitsError):
        asyncio.run(read_live_limits(server(mode)))


def test_missing_program_raises(tmp_path):
    with pytest.raises(CodexLimitsError):
        asyncio.run(read_live_limits([str(tmp_path / "nope.exe")]))


@pytest.mark.skipif(os.name != "nt", reason="Windows: an npm install starts codex through a .cmd file")
@pytest.mark.parametrize("mode", ["ok", "hang"])
def test_lookup_through_a_cmd_shim_ends(server, tmp_path, mode):
    """An npm install puts codex.cmd on PATH: killing the shim alone leaves the real server."""
    direct = server(mode)
    shim = tmp_path / "codex.cmd"
    shim.write_text("@echo off\r\n" + " ".join(f'"{a}"' for a in direct) + "\r\n", encoding="utf-8")

    async def lookup():
        return await asyncio.wait_for(read_live_limits([str(shim)], timeout=2.0), 15)

    if mode == "ok":
        assert summary(asyncio.run(lookup()))[0][2] == 11
        return
    with pytest.raises(CodexLimitsError):
        asyncio.run(lookup())
    import ctypes

    pid = int((tmp_path / "methods.txt.pid").read_text())
    handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)
    if handle:
        try:
            assert ctypes.windll.kernel32.WaitForSingleObject(handle, 2_000) == 0
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
