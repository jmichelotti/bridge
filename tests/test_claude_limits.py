"""Claude's plan limits (ON-034). A stand-in client plays the SDK; Claude is never run."""
from __future__ import annotations

import asyncio
import contextlib
import json
import time
from datetime import datetime, timezone

import pytest

import bridge.claude_limits as claude_limits
from bridge.claude_limits import (
    ClaudeLimitsError,
    ClaudeLimitsTracker,
    normalize_claude_limits,
    read_claude_limits,
)

FIVE_RESET = datetime(2026, 12, 22, 23, 50, tzinfo=timezone.utc).timestamp()
WEEK_RESET = datetime(2026, 12, 26, 18, 0, tzinfo=timezone.utc).timestamp()


def reply(five=34, week=43, **extra):
    """The parts of a real get_usage reply (Claude Code 2.1.356) that matter here."""
    return {
        "rate_limits_available": True,
        "subscription_type": "SECRET-PLAN",
        "rate_limits": {
            "five_hour": {"utilization": five, "resets_at": "2026-12-22T23:50:00+00:00"},
            "seven_day": {"utilization": week, "resets_at": "2026-12-26T18:00:00+00:00"},
            "seven_day_opus": None,
            "spend": {"balance": "SECRET-BALANCE"},
            **extra,
        },
    }


def summary(limits):
    return [(w["label"], w["minutes"], w["used_percent"], w["resets_at"]) for w in limits["windows"]]


def test_both_windows():
    limits = normalize_claude_limits(reply(), as_of=7.0)
    assert summary(limits) == [("5h", 300, 34, FIVE_RESET), ("7d", 10080, 43, WEEK_RESET)]
    assert (limits["source"], limits["as_of"]) == ("live", 7.0)
    assert "SECRET" not in json.dumps(limits)


def test_only_one_window():
    assert [w["label"] for w in normalize_claude_limits(reply(five_hour=None), as_of=0)["windows"]] == ["7d"]


@pytest.mark.parametrize("used,shown", [(0, 0), (104, 100), (33.9, 34)])
def test_percent_is_rounded_and_clamped(used, shown):
    assert normalize_claude_limits(reply(five=used), as_of=0)["windows"][0]["used_percent"] == shown


@pytest.mark.parametrize("resets_at", [None, "soon", 5])
def test_unreadable_reset_time_is_unknown(resets_at):
    raw = reply(five_hour={"utilization": 1, "resets_at": resets_at})
    assert normalize_claude_limits(raw, as_of=0)["windows"][0]["resets_at"] is None


def test_account_without_plan_limits():
    assert normalize_claude_limits({"rate_limits_available": False, "rate_limits": None}, as_of=0) is None


@pytest.mark.parametrize(
    "raw",
    [{}, {"rate_limits_available": True, "rate_limits": None}, reply(five="x", seven_day=None), reply(five=True, seven_day={})],
)
def test_no_usable_window_is_an_error(raw):
    with pytest.raises(ClaudeLimitsError):
        normalize_claude_limits(raw, as_of=0)


@pytest.fixture
def client(monkeypatch):
    class Client:
        """Plays ClaudeSDKClient: ``mode`` picks what goes wrong."""

        mode = "ok"
        calls: list = []
        options = None
        entered = None

        def __init__(self, options):
            type(self).options = options
            self._query = self

        async def connect(self, prompt=None):
            assert prompt is None
            self.calls.append("connect")
            if type(self).entered is not None:
                type(self).entered.set()
            if self.mode == "no start":
                raise RuntimeError("no such program")
            if self.mode == "hang":
                await asyncio.Event().wait()

        async def _send_control_request(self, request):
            self.calls.append(request)
            if self.mode == "refused":
                raise RuntimeError("Unsupported control request subtype")
            return reply()

        async def disconnect(self):
            self.calls.append("disconnect")

    Client.calls, Client.entered = [], None
    monkeypatch.setattr("claude_agent_sdk.ClaudeSDKClient", Client)
    return Client


def _timeout_after_connect(monkeypatch, entered):
    real_wait_for = claude_limits._wait_for

    async def wait_for(awaitable, timeout):
        task = asyncio.ensure_future(awaitable)
        await entered.wait()
        return await real_wait_for(task, timeout)

    monkeypatch.setattr(claude_limits, "_wait_for", wait_for)


def test_lookup_asks_only_for_usage(client, tmp_path):
    before = time.time()
    limits = asyncio.run(read_claude_limits("claude.exe", tmp_path))
    assert [w["used_percent"] for w in limits["windows"]] == [34, 43]
    assert before <= limits["as_of"] <= time.time()
    assert client.calls == ["connect", {"subtype": "get_usage"}, "disconnect"]
    options = client.options
    assert (options.cli_path, options.cwd) == ("claude.exe", str(tmp_path))
    # No hooks or settings of the operator's, no tools, no MCP servers.
    assert (options.setting_sources, options.tools, options.strict_mcp_config) == ([], [], True)


@pytest.mark.parametrize("mode", ["ok", "no start", "refused", "hang"])
def test_lookup_is_held_and_ends_with_its_job(client, tmp_path, monkeypatch, mode):
    class Job:
        def program(self, path):
            return f"{path} (held)"

        def close(self):
            client.calls.append("close")

    monkeypatch.setattr("bridge.system.harness_job", Job)
    client.mode = mode
    client.entered = asyncio.Event()
    _timeout_after_connect(monkeypatch, client.entered)
    with contextlib.suppress(ClaudeLimitsError):
        asyncio.run(read_claude_limits("claude.exe", tmp_path, timeout=0.2 if mode == "hang" else 30.0))
    assert client.options.cli_path == "claude.exe (held)"
    assert client.calls[-2:] == ["disconnect", "close"]


def test_lookup_that_cannot_be_held_does_not_start(client, tmp_path, monkeypatch):
    def refuses():
        raise OSError("no bus")

    monkeypatch.setattr("bridge.system.harness_job", refuses)
    with pytest.raises(ClaudeLimitsError, match="no bus"):
        asyncio.run(read_claude_limits("claude.exe", tmp_path))
    assert client.calls == []


@pytest.mark.parametrize("mode", ["no start", "refused", "hang"])
def test_lookup_failure_raises_and_disconnects(client, tmp_path, monkeypatch, mode):
    client.mode = mode
    client.entered = asyncio.Event()
    _timeout_after_connect(monkeypatch, client.entered)
    with pytest.raises(ClaudeLimitsError):
        asyncio.run(asyncio.wait_for(read_claude_limits("claude.exe", tmp_path, timeout=0.2 if mode == "hang" else 30.0), 15))
    assert client.calls[-1] == "disconnect"


def test_lookup_cleans_only_its_own_environment(client, tmp_path, monkeypatch):
    """Bridge's environment and its session lock stay free while a lookup runs."""
    import os

    from bridge.adapters.claude import _ENV_LOCK

    monkeypatch.setenv("ANTHROPIC_API_KEY", "key")
    monkeypatch.setenv("CLAUDE_CODE_TEST_MARK", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    client.mode = "hang"
    client.entered = asyncio.Event()
    looked = asyncio.Event()  # the limit runs only once this test has seen the lookup at work
    _timeout_after_connect(monkeypatch, looked)

    async def run():
        lookup = asyncio.create_task(read_claude_limits("claude.exe", tmp_path, timeout=0.3))
        await asyncio.wait_for(client.entered.wait(), 15)
        assert client.calls == ["connect"]
        assert (os.environ["ANTHROPIC_API_KEY"], os.environ["CLAUDE_CODE_TEST_MARK"]) == ("key", "1")
        assert not _ENV_LOCK.locked()
        looked.set()
        with pytest.raises(ClaudeLimitsError):
            await lookup

    asyncio.run(run())
    env = client.options.env
    assert (env["ANTHROPIC_API_KEY"], env["CLAUDE_CODE_TEST_MARK"]) == ("", "")
    # The month's dollars are read from this folder too; the SDK sets its own entrypoint.
    assert "CLAUDE_CONFIG_DIR" not in env and "CLAUDE_CODE_ENTRYPOINT" not in env


@pytest.fixture
def lookup(monkeypatch):
    answers = []

    async def fake(cli_path, cwd):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(claude_limits, "read_claude_limits", fake)
    return answers


def live(used, as_of):
    window = {"label": "5h", "minutes": 300, "used_percent": used, "resets_at": 9_000.0}
    return {"source": "live", "as_of": as_of, "windows": [window]}


def shown(tracker, now=1_000):
    limits = tracker.limits(now)
    return limits and (limits["source"], limits["as_of"], limits["windows"][0]["used_percent"])


def test_tracker_reports_change_once(lookup, tmp_path):
    t = ClaudeLimitsTracker("claude.exe", tmp_path)
    assert shown(t) is None
    lookup += [live(11, 500.0), live(11, 800.0), live(12, 900.0), None]
    assert [asyncio.run(t.refresh_limits()) for _ in range(2)] == [True, False]
    assert shown(t) == ("live", 800.0, 11)
    assert asyncio.run(t.refresh_limits()) is True
    assert asyncio.run(t.refresh_limits()) is True  # signed in without a plan now
    assert shown(t) is None


def test_failed_lookup_keeps_the_last_reading_marked_old(lookup, tmp_path, caplog):
    t = ClaudeLimitsTracker("claude.exe", tmp_path)
    lookup += [live(11, 500.0), ClaudeLimitsError("a"), ClaudeLimitsError("b"), live(11, 900.0)]
    asyncio.run(t.refresh_limits())
    assert asyncio.run(t.refresh_limits()) is True
    assert shown(t) == ("log", 500.0, 11)
    assert asyncio.run(t.refresh_limits()) is False
    assert len(caplog.records) == 1
    assert asyncio.run(t.refresh_limits()) is True
    assert shown(t) == ("live", 900.0, 11)


def test_failure_without_a_reading_warns_once(lookup, tmp_path, caplog):
    t = ClaudeLimitsTracker("claude.exe", tmp_path)
    lookup += [ClaudeLimitsError("a"), ClaudeLimitsError("b")]
    assert [asyncio.run(t.refresh_limits()) for _ in range(2)] == [False, False]
    assert shown(t) is None
    assert len(caplog.records) == 1


def test_reset_window_is_unknown(lookup, tmp_path):
    t = ClaudeLimitsTracker("claude.exe", tmp_path)
    lookup += [live(11, 500.0)]
    asyncio.run(t.refresh_limits())
    assert shown(t, now=9_000) == ("live", 500.0, None)
