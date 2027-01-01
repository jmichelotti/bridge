"""Tests for what is used of the OpenCode Go plan (ON-042). opencode is never run and its meter never asked."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from aiohttp import test_utils, web

import bridge.opencode_limits as opencode_limits
from bridge.opencode_limits import GoUsageError, OpencodeLimits, normalize_go_usage, opencode_home

KEY = "sk-go-heron-7781"
NOW = 1798200000.0  # 2026-12-25 UTC
SINCE = 1798000000.0


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _reply(rolling: Any = 12, weekly: Any = 9, monthly: Any = 4, begun: float = 600.0, at: float | None = None) -> dict[str, Any]:
    at = time.time() if at is None else at
    meter = lambda percent, resets_at: {"status": "ok", "percent": percent, "resetsAt": _iso(resets_at)}  # noqa: E731
    return {"usage": {"rolling": meter(rolling, at + 5 * 3600 - begun), "weekly": meter(weekly, at + 3 * 86400), "monthly": meter(monthly, at + 9 * 86400)}}


# ---- the meter ----


def test_normalize() -> None:
    assert normalize_go_usage(_reply(at=NOW), as_of=NOW) == {
        "source": "live",
        "as_of": NOW,
        "windows": [
            {"label": "5h", "minutes": 300, "used_percent": 12, "resets_at": NOW + 5 * 3600 - 600},
            {"label": "7d", "minutes": 10080, "used_percent": 9, "resets_at": NOW + 3 * 86400},
            {"label": "month", "minutes": 43200, "used_percent": 4, "resets_at": NOW + 9 * 86400},
        ],
    }
    assert [w["used_percent"] for w in normalize_go_usage(_reply(130, -2, 99.6, at=NOW), as_of=NOW)["windows"]] == [100, 0, 100]
    odd = _reply(at=NOW)
    odd["usage"]["weekly"]["resetsAt"] = None
    del odd["usage"]["monthly"]
    assert [(w["label"], w["resets_at"]) for w in normalize_go_usage(odd, as_of=NOW)["windows"]] == [("5h", NOW + 5 * 3600 - 600), ("7d", None)]


def test_five_hours_that_have_not_begun_have_no_reset() -> None:
    """Until the plan is used, the meter says "five hours from now", which moves along with the clock."""
    at = lambda **how: normalize_go_usage(_reply(at=NOW, **how), as_of=NOW + 1.5)["windows"][0]["resets_at"]  # noqa: E731
    assert at(rolling=0, begun=0) is None
    assert at(rolling=0, begun=600) == NOW + 5 * 3600 - 600  # begun, and less than half a percent used
    assert at(rolling=1, begun=0) == NOW + 5 * 3600


@pytest.mark.parametrize("bad", [None, [], {}, {"usage": None}, {"usage": {}}, {"usage": {"rolling": 5}}, _reply("a lot"), _reply(True), _reply(float("nan")), _reply(None)])
def test_an_answer_that_is_no_answer(bad: Any) -> None:
    with pytest.raises(GoUsageError):
        normalize_go_usage(bad, as_of=NOW)


def test_where_opencode_keeps_its_things(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BRIDGE_OPENCODE_DIR", str(tmp_path / "own"))
    assert opencode_home() == tmp_path / "own"
    monkeypatch.delenv("BRIDGE_OPENCODE_DIR")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    assert opencode_home() == tmp_path / "data" / "opencode"
    monkeypatch.delenv("XDG_DATA_HOME")
    assert opencode_home() == Path.home() / ".local" / "share" / "opencode"


def test_tests_never_look_into_the_real_folder(tmp_path: Path) -> None:
    assert opencode_home().is_relative_to(tmp_path)


def _login(home: Path, entry: Any = {"type": "api", "key": KEY}) -> Path:  # noqa: B006
    home.mkdir(parents=True, exist_ok=True)
    (home / "auth.json").write_text(json.dumps({"other": {"type": "api", "key": "not this one"}, "opencode-go": entry}), encoding="utf-8")
    return home


HANGS_UP = web.Response(status=599)  # aiohttp then asks once more by itself, so it takes two


class Meter:
    """Stands in for opencode.ai."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.asked: list[tuple[str, str, str | None]] = []
        self.elsewhere: list[str | None] = []

    async def __aenter__(self) -> Meter:
        app = web.Application()
        app.router.add_route("*", "/usage", self._usage)
        app.router.add_route("*", "/elsewhere", self._elsewhere)
        self._server = test_utils.TestServer(app)
        await self._server.start_server()
        self.url = str(self._server.make_url("/usage"))
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        await self._server.close()

    async def _usage(self, request: web.Request) -> web.StreamResponse:
        self.asked.append((request.method, await request.text(), request.headers.get("Authorization")))
        answer = self.answers.pop(0) if self.answers else _reply()
        if answer is HANGS_UP:
            assert request.transport is not None
            request.transport.abort()
        return answer if isinstance(answer, web.Response) else web.json_response(answer)

    async def _elsewhere(self, request: web.Request) -> web.StreamResponse:
        self.elsewhere.append(request.headers.get("Authorization"))
        return web.json_response(_reply())


def test_one_request_with_the_key(tmp_path: Path) -> None:
    async def main() -> None:
        async with Meter() as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            assert limits.limits(time.time()) is None
            assert await limits.refresh_limits()
            assert meter.asked == [("GET", "", f"Bearer {KEY}")]
            shown = limits.limits(time.time())
            assert shown["source"] == "live" and [w["used_percent"] for w in shown["windows"]] == [12, 9, 4]
            assert KEY not in json.dumps(shown) and KEY not in repr(vars(limits))  # and Bridge does not keep it

    asyncio.run(main())


@pytest.mark.parametrize("entry", [None, "text", {}, {"type": "api"}, {"type": "api", "key": ""}, {"type": "api", "key": 7}])
def test_without_a_key_nobody_is_asked(tmp_path: Path, entry: Any) -> None:
    async def main() -> None:
        async with Meter() as meter:
            for home in (_login(tmp_path / "home", entry), tmp_path / "none"):
                limits = OpencodeLimits(home, meter.url)
                assert not await limits.refresh_limits() and limits.limits(time.time()) is None
            assert meter.asked == []
            _login(tmp_path / "none")  # the operator logs in while Bridge runs
            assert await limits.refresh_limits()

    asyncio.run(main())


def test_the_key_goes_nowhere_else_and_into_no_message(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    async def main() -> None:
        moved = web.Response(status=307, headers={"Location": "/elsewhere"})
        refused = web.json_response({"type": "error", "error": {"type": "AuthError", "message": f"not valid: {KEY}"}}, status=401)
        async with Meter(moved, refused, web.Response(text=f"<html>{KEY}</html>"), web.json_response({"usage": {"rolling": KEY}}), HANGS_UP, HANGS_UP) as meter:
            for n in (1, 2, 3, 4, 6):
                limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
                assert not await limits.refresh_limits() and limits.limits(time.time()) is None
                assert len(meter.asked) == n
            assert meter.elsewhere == []
        odd = OpencodeLimits(_login(tmp_path / "odd", {"type": "api", "key": f"{KEY}\r\nX: y"}), meter.url)
        assert not await odd.refresh_limits()

    caplog.set_level(logging.DEBUG)
    asyncio.run(main())
    own = [r for r in caplog.records if r.name == "bridge.opencode_limits"]
    assert len(own) == 6 and "307" in own[0].getMessage() and "401" in own[1].getMessage()
    for record in own:
        assert record.levelno == logging.WARNING and record.exc_info is None
        assert "heron" not in record.getMessage() + repr(record.args)


def test_asked_about_every_half_hour(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [1000.0]
    monkeypatch.setattr(opencode_limits, "_clock", lambda: clock[0])

    async def main() -> None:
        async with Meter(_reply(1), _reply(1), web.Response(status=500), _reply(2)) as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            assert await limits.refresh_limits()
            clock[0] += 1700
            assert not await limits.refresh_limits() and len(meter.asked) == 1
            clock[0] += 200
            await limits.refresh_limits()
            assert len(meter.asked) == 2
            clock[0] += 1900
            assert await limits.refresh_limits()  # refused: the last reading stays, marked as old
            assert limits.limits(time.time())["source"] == "log" and limits.limits(time.time())["windows"][0]["used_percent"] == 1
            clock[0] += 300
            assert not await limits.refresh_limits() and len(meter.asked) == 3
            clock[0] += 1600
            assert await limits.refresh_limits()
            assert limits.limits(time.time())["source"] == "live" and limits.limits(time.time())["windows"][0]["used_percent"] == 2

    asyncio.run(main())


def test_nobody_answered_so_it_asks_again_soon(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The PC has just woken up and has no network yet: half an hour without numbers would be long."""

    async def main() -> None:
        async with Meter(HANGS_UP, HANGS_UP, _reply(), HANGS_UP, HANGS_UP) as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            assert not await limits.refresh_limits()
            assert await limits.refresh_limits() and len(meter.asked) == 3
            monkeypatch.setattr(opencode_limits, "MIN_AGE", 0.0)
            assert await limits.refresh_limits() and limits.limits(time.time())["source"] == "log"

    asyncio.run(main())


def test_offline_it_does_not_ask_without_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [time.time()]
    monkeypatch.setattr(opencode_limits, "_clock", lambda: clock[0])

    async def main() -> None:
        async with Meter(_reply(12), *[HANGS_UP] * 90) as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            await limits.refresh_limits()
            for _ in range(12 * 12):  # half a day, and Bridge looks every five minutes; the five hours are over meanwhile
                clock[0] += 300
                await limits.refresh_limits()
            tries = (len(meter.asked) - 1) // 2
            assert 24 <= tries <= 30, tries
            meter.answers.clear()
            clock[0] += 1800
            assert await limits.refresh_limits() and limits.limits(clock[0])["source"] == "live"

    asyncio.run(main())


def test_logged_out_no_old_reading_is_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(opencode_limits, "MIN_AGE", 0.0)

    async def main() -> None:
        async with Meter() as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            assert await limits.refresh_limits() and limits.limits(time.time()) is not None
            (tmp_path / "home" / "auth.json").write_text("{}", encoding="utf-8")
            assert await limits.refresh_limits() and limits.limits(time.time()) is None
            assert not await limits.refresh_limits() and len(meter.asked) == 1

    asyncio.run(main())


def test_a_refusal_after_a_reset_is_enough_for_half_an_hour(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [time.time()]
    monkeypatch.setattr(opencode_limits, "_clock", lambda: clock[0])

    async def main() -> None:
        async with Meter(_reply(80, begun=5 * 3600 - 400), *[web.Response(status=500) for _ in range(9)]) as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            await limits.refresh_limits()
            for _ in range(6):
                clock[0] += 300
                await limits.refresh_limits()
            assert len(meter.asked) == 2  # once when the five hours were over
            clock[0] += 900
            await limits.refresh_limits()
            assert len(meter.asked) == 3

    asyncio.run(main())


def test_asked_again_once_a_window_has_begun_anew(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [time.time()]
    monkeypatch.setattr(opencode_limits, "_clock", lambda: clock[0])

    async def main() -> None:
        now = clock[0]
        soon = _reply(80, at=now - 5 * 3600 + 601)  # its five hours are over in a second
        async with Meter(soon, _reply(0, begun=0, at=now)) as meter:
            limits = OpencodeLimits(_login(tmp_path / "home"), meter.url)
            assert await limits.refresh_limits()
            assert not await limits.refresh_limits() and len(meter.asked) == 1
            clock[0] += 2.0
            assert limits.limits(clock[0])["windows"][0]["used_percent"] is None  # not known until the next look
            assert await limits.refresh_limits() and len(meter.asked) == 2
            assert limits.limits(clock[0])["windows"][0]["used_percent"] == 0
            assert not await limits.refresh_limits() and len(meter.asked) == 2

    asyncio.run(main())


# ---- the history ----


class History:
    """A history as opencode 1.19.5 writes it."""

    def __init__(self, home: Path) -> None:
        home.mkdir(parents=True, exist_ok=True)
        self.path = home / "opencode.db"
        self.con = sqlite3.connect(self.path, isolation_level=None)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, time_created INTEGER NOT NULL, time_updated INTEGER NOT NULL, data TEXT NOT NULL)")
        self.n = 0

    def add(self, cost: Any, *, turn: str = "t1", ts: float = NOW, tokens: int = 900, **over: Any) -> None:
        self.n += 1
        data = {"role": "assistant", "parentID": turn, "providerID": "opencode-go", "modelID": "deepseek-v4.1-flash", "cost": cost, "tokens": {"input": tokens, "output": tokens // 3, "cache": {"read": 0, "write": 0}}, **over}
        self.con.execute("INSERT INTO message VALUES (?, 's1', ?, ?, ?)", (f"m{self.n:04}", int(ts * 1000), int(ts * 1000), json.dumps(data)))

    def close(self) -> None:
        self.con.close()


def _month(home: Path) -> tuple[float | None, int, int]:
    got = asyncio.run(OpencodeLimits(home, "http://127.0.0.1:9/").month(SINCE))
    return got.dollars, got.turns, got.unpriced


def test_what_this_pc_used(tmp_path: Path) -> None:
    history = History(tmp_path)
    assert _month(tmp_path) == (0.0, 0, 0)
    history.add(0.25)
    history.add(0.5)
    history.add(1.0, turn="t2", modelID="glm-5.3")
    history.add(5.0, turn="t3", ts=SINCE - 1)  # last month
    history.add(7.0, turn="t4", providerID="anthropic")  # not on the plan
    history.add(None, turn="t5", role="user", providerID=None)
    history.add(0, turn="t6", modelID="beam-free")  # opencode's free models cost nothing
    history.add(0, turn="t7", tokens=0, error={"name": "MessageAbortedError"})  # opencode wrote down no use
    assert _month(tmp_path) == (pytest.approx(1.75), 4, 0)
    history.add(0, turn="t8")  # tokens, and no price for them
    assert _month(tmp_path) == (pytest.approx(1.75), 5, 1)
    history.close()


def test_nothing_with_a_price_is_unknown_and_not_zero(tmp_path: Path) -> None:
    history = History(tmp_path)
    history.add(0, turn="t1")
    history.add(None, turn="t2")
    history.close()
    assert _month(tmp_path) == (None, 2, 2)


def test_no_history_is_nothing_used_and_a_strange_one_is_unknown(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    assert _month(tmp_path / "never used") == (0.0, 0, 0)
    (tmp_path / "opencode.db").write_bytes(b"something else entirely" * 100)
    assert _month(tmp_path) == (None, 1, 0)
    other = tmp_path / "newer"
    other.mkdir()
    con = sqlite3.connect(other / "opencode.db")
    con.execute("CREATE TABLE message_v2 (id TEXT)")
    con.close()
    assert _month(other) == (None, 1, 0)
    assert "history" in caplog.text


def test_reading_leaves_no_trace(tmp_path: Path) -> None:
    history = History(tmp_path)
    history.add(0.25)
    history.close()
    files = {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    assert set(files) == {"opencode.db"}
    assert _month(tmp_path)[0] == 0.25
    assert {p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.iterdir()} == files

    history = History.__new__(History)
    history.con, history.n = sqlite3.connect(tmp_path / "opencode.db", isolation_level=None), 1
    history.add(0.5)  # opencode is open: the newest turns are only in the -wal so far
    assert (tmp_path / "opencode.db-wal").stat().st_size > 0
    assert _month(tmp_path)[0] == 0.75
    history.close()


def test_the_history_is_read_seldom(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clock, reads = [1000.0], []
    monkeypatch.setattr(opencode_limits, "_clock", lambda: clock[0])
    real = opencode_limits._read_history
    monkeypatch.setattr(opencode_limits, "_read_history", lambda *args: reads.append(args) or real(*args))
    history = History(tmp_path)
    history.add(0.25)
    history.close()

    async def main() -> None:
        limits = OpencodeLimits(tmp_path, "http://127.0.0.1:9/")
        first = await asyncio.gather(*(limits.month(SINCE) for _ in range(5)))
        assert {m.dollars for m in first} == {0.25} and len(reads) == 1
        clock[0] += 3600
        assert (await limits.month(SINCE)).dollars == 0.25 and len(reads) == 1  # nothing was written since

        writing = History.__new__(History)
        writing.con, writing.n = sqlite3.connect(tmp_path / "opencode.db", isolation_level=None), 1
        writing.add(0.5)
        assert (await limits.month(SINCE)).dollars == 0.75 and len(reads) == 2
        writing.add(0.5)
        clock[0] += 5
        assert (await limits.month(SINCE)).dollars == 0.75 and len(reads) == 2  # not at every question
        clock[0] += 6
        assert (await limits.month(SINCE)).dollars == 1.25 and len(reads) == 3
        writing.close()
        assert (await limits.month(NOW + 1)).dollars == 0.0 and len(reads) == 4  # a new month begins at once

    asyncio.run(main())


def test_the_page_is_told_when_the_dollars_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """opencode was used in a terminal, and Bridge had nothing to do with it."""
    monkeypatch.setattr(opencode_limits, "HISTORY_AGE", 0.0)

    async def main() -> None:
        limits = OpencodeLimits(tmp_path, "http://127.0.0.1:9/")
        history = History(tmp_path)
        history.add(0.25)
        assert not await limits.refresh_limits()  # nobody has asked for the dollars yet
        await limits.month(SINCE)
        assert not await limits.refresh_limits()
        history.add(0.001)
        assert not await limits.refresh_limits()  # not a cent
        history.add(0.5)
        assert await limits.refresh_limits()
        assert not await limits.refresh_limits()
        history.close()

    asyncio.run(main())


def test_the_history_does_not_block(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    started, release, answered = threading.Event(), threading.Event(), threading.Event()

    def slow(*_args: Any) -> opencode_limits.GoMonth:
        started.set()
        release.wait(10)
        assert answered.is_set(), "reading the history kept the event loop from running"
        return opencode_limits.GoMonth(1.0, 1, 0)

    monkeypatch.setattr(opencode_limits, "_read_history", slow)
    History(tmp_path).close()

    async def main() -> None:
        reading = asyncio.create_task(OpencodeLimits(tmp_path, "http://127.0.0.1:9/").month(SINCE))
        async with asyncio.timeout(15):
            while not started.is_set():
                await asyncio.sleep(0.001)
        answered.set()
        release.set()
        assert (await asyncio.wait_for(reading, 15)).dollars == 1.0

    asyncio.run(main())
