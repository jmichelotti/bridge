"""This computer's own share, as a phone reads it (Task 11): the rows, the plans, the door and the loops that read limits."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from acme_tool import AcmeAdapter
from phone_client import example, unlike
from test_phone_door import PRICES, Bridge, run, until

from bridge import phone_door, server
from bridge.about_tools import about
from bridge.adapters.fake import FakeAdapter
from bridge.ledger import Ledger
from bridge.phone_list import folder_id
from bridge.usage import Counter

FIGURES = ("turns", "input", "output", "cached", "thinking", "dollars", "plan", "unknown")
NOW = datetime(2026, 12, 30, 12, 0).timestamp()  # by this computer's clock
KNOWN = {"acme": AcmeAdapter()}


def tool_about(harness: str):
    return about(harness, KNOWN.get(harness))


def turn(ledger: Ledger, harness: str, model: str, folder: str, ts: float, dollars: float | None, source: str, **tokens: Any) -> None:
    said = {"input": 100, "output": 10, "cache_read": 5, "thinking": 2, **tokens}
    ledger.record(f"s-{harness}", folder, harness, None, {**said, "model": model, "dollars": dollars, "dollars_source": source}, ts)


def fill(ledger: Ledger, tmp_path: Path) -> None:
    a, b = str(tmp_path / "a" / "notes"), str(tmp_path / "b" / "notes")
    at = NOW - 3600
    turn(ledger, "claude", "claude-sonnet", a, at, 1.25, "reported")
    turn(ledger, "claude", "claude-opus", a, at, 2.5, "reported")
    turn(ledger, "opencode", "std", b, at, 1.0, "subscription")
    turn(ledger, "opencode", "std", b, at, 0.5, "reported")
    turn(ledger, "opencode", "unheard-of", a, at, None, "unknown")
    turn(ledger, "agy", "gemini-4-hydrogen", b, at, 0.25, "estimated")
    turn(ledger, "acme", "acme-1", a, at, 0.0, "reported")
    turn(ledger, "claude", "claude-sonnet", a, NOW - 40 * 86400, 99.0, "reported")


def counter_of(ledger: Ledger, tmp_path: Path, **how: Any) -> Counter:
    return Counter(ledger, tmp_path, harnesses=lambda: {"claude", "opencode", "agy", "acme"}, claude_dir=tmp_path / "none", **how)


def answer(ledger: Ledger, counter: Counter, since: str = "today", now: float = NOW) -> dict[str, Any]:
    from bridge import phone_usage

    return asyncio.run(phone_usage.usage(counter, ledger, tool_about, since, now))


@pytest.fixture()
def made(tmp_path: Path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    fill(ledger, tmp_path)
    counter = counter_of(ledger, tmp_path, model_label=lambda tool, model: {"claude-opus": "Claude Opus"}.get(model, model))
    yield ledger, counter
    counter.close()


def rows(result: dict[str, Any], group: str) -> dict[Any, dict[str, Any]]:
    return {row["key"]: row for row in result[group]}


def test_the_other_computers_turns_are_not_in_it(made):
    ledger, counter = made
    before = answer(ledger, counter)
    assert before["totals"]["turns"] == 7
    there = {"ts": NOW - 60, "harness": "claude", "model": "claude-far", "effort": None, "folder": "/far", "input": 9, "output": 9, "cache_read": 9, "cache_write": 9, "thinking": 9, "dollars": 7.0, "dollars_source": "reported"}
    assert ledger.take_turns("x", [{"number": 1, **there}], 0.0) == 1
    assert answer(ledger, counter) == before


def test_the_sums_are_those_of_the_page(made):
    ledger, counter = made
    got = answer(ledger, counter)
    since = datetime.fromtimestamp(NOW).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    page = ledger.totals(since, "harness", with_quota=True)
    for name, column in (("turns", "turns"), ("input", "input"), ("output", "output"), ("cached", "cache_read"), ("thinking", "thinking")):
        assert got["totals"][name] == sum(row[column] for row in page), name
    money = lambda row: (row["dollars"] or 0.0) + (row["quota_dollars"] or 0.0)  # noqa: E731
    assert got["totals"]["dollars"] + got["totals"]["plan"] == pytest.approx(sum(map(money, page)))
    for row in page:
        mine = rows(got, "tools")[row["key"]]
        assert (mine["dollars"] or 0.0) + (mine["plan"] or 0.0) == pytest.approx(money(row))
        assert mine["turns"] == row["turns"]


def test_the_four_groups_add_up_to_the_same_totals(made):
    got = answer(*made)
    for group in ("tools", "models", "folders"):
        for field in FIGURES:
            assert sum(row[field] or 0 for row in got[group]) == pytest.approx(got["totals"][field]), (group, field)
        assert [row["turns"] for row in got[group]] == sorted((row["turns"] for row in got[group]), reverse=True)
    assert got["totals"] == {**got["totals"], "key": "all", "label": "This computer", "turns": 7}


def test_plan_use_and_dollars_stand_apart(made):
    tools = rows(answer(*made), "tools")
    # Claude Code names money although a plan covers it; OpenCode says which of its turns a plan covered.
    assert (tools["claude"]["dollars"], tools["claude"]["plan"]) == (0.0, 3.75)
    assert (tools["opencode"]["dollars"], tools["opencode"]["plan"]) == (0.5, 1.0)
    assert (tools["agy"]["dollars"], tools["agy"]["plan"]) == (0.25, 0.0)


def test_a_turn_of_unknown_cost_is_counted_and_not_zero(made):
    ledger, counter = made
    got = answer(ledger, counter)
    assert got["totals"]["unknown"] == 1 and rows(got, "tools")["opencode"]["unknown"] == 1
    lost = rows(got, "models")["unheard-of"]
    assert (lost["turns"], lost["unknown"], lost["dollars"], lost["plan"]) == (1, 1, None, None)


def test_a_number_that_no_turn_told_is_null(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    turn(ledger, "codex", "", "", NOW - 60, None, "unknown", input=None, output=None, cache_read=None, thinking=None)
    got = answer(ledger, counter_of(ledger, tmp_path))
    assert [got["totals"][name] for name in FIGURES] == [1, None, None, None, None, None, None, 1]
    assert [(row["key"], row["label"]) for row in got["models"]] == [(None, "Unknown model")]
    assert [(row["key"], row["label"]) for row in got["folders"]] == [(None, "Unknown folder")]
    empty = answer(ledger, counter_of(ledger, tmp_path), now=NOW + 3 * 86400)
    assert [empty["totals"][name] for name in FIGURES] == [0, 0, 0, 0, 0, 0.0, 0.0, 0]
    assert empty["tools"] == empty["models"] == empty["folders"] == empty["plans"] == []


def test_a_made_up_tool_that_costs_nothing_has_its_row(made):
    ledger, counter = made
    turn(ledger, "acme", "acme-1", "", NOW - 60, None, "unknown")  # it costs nothing all the same
    row = rows(answer(ledger, counter), "tools")["acme"]
    assert (row["label"], row["turns"], row["dollars"], row["plan"], row["unknown"]) == ("Acme Coder", 2, 0.0, 0.0, 0)


def test_a_model_used_by_two_tools(made):
    ledger, counter = made
    turn(ledger, "agy", "std", "", NOW - 60, 0.25, "estimated")
    std = rows(answer(ledger, counter), "models")["std"]
    assert (std["turns"], std["dollars"], std["plan"]) == (3, 0.75, 1.0)


def test_labels_and_keys(made, tmp_path):
    got = answer(*made)
    assert rows(got, "models")["claude-opus"]["label"] == "Claude Opus" and rows(got, "models")["std"]["label"] == "std"
    assert rows(got, "tools")["agy"]["label"] == "Antigravity"
    assert set(rows(got, "folders")) == {folder_id(tmp_path / "a" / "notes"), folder_id(tmp_path / "b" / "notes")}
    assert {row["label"] for row in got["folders"]} == {"notes"}


def test_no_path_is_in_the_answer(made, tmp_path):
    got = answer(*made)
    assert got["folders"]
    text = json.dumps(got)
    assert str(tmp_path) not in text and json.dumps(str(tmp_path))[1:-1] not in text


def test_the_ranges_are_those_of_the_page(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    for ago in (60, 6 * 86400, 8 * 86400, 29 * 86400, 31 * 86400):
        turn(ledger, "claude", "claude-x", "", NOW - ago, 1.0, "reported")
    counter = counter_of(ledger, tmp_path)
    assert [answer(ledger, counter, since)["totals"]["turns"] for since in ("today", "7d", "30d")] == [1, 2, 4]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="Windows: a process cannot change its time zone")
def test_a_range_that_begins_at_midnight_in_a_time_zone_other_than_utc(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "AAA-05:30")  # east of UTC by five and a half hours
    time.tzset()
    try:
        now = datetime(2026, 12, 30, 1, 0)
        ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
        midnight = now.replace(hour=0)
        for ts, model in ((midnight + timedelta(minutes=30), "new"), (midnight - timedelta(minutes=30), "old")):
            turn(ledger, "claude", model, "", ts.timestamp(), 1.0, "reported")
        got = answer(ledger, counter_of(ledger, tmp_path), now=now.timestamp())
        assert [row["key"] for row in got["models"]] == ["new"]
    finally:
        monkeypatch.undo()
        time.tzset()


class Reading:
    """A tracker with what it last read; asking it anew would be a failure."""

    def __init__(self, reading: dict[str, Any] | None) -> None:
        self.reading = reading

    def limits(self, now: float) -> dict[str, Any] | None:
        from bridge.codex_limits import expire_windows

        return None if self.reading is None else expire_windows(self.reading, now)


def window(label: str, minutes: int, used: int | None, resets: float | None) -> dict[str, Any]:
    return {"label": label, "minutes": minutes, "used_percent": used, "resets_at": resets}


def test_a_window_past_its_reset_has_no_percentage(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    claude = Reading({"source": "live", "as_of": NOW - 30.5, "windows": [window("5h", 300, 41, NOW - 1), window("7d", 10080, 23, NOW + 600)]})
    go = Reading({"source": "log", "as_of": NOW - 90, "windows": [window("month", 43200, None, None)]})
    counter = counter_of(ledger, tmp_path, claude_limits=claude, opencode=go, vibe=Reading(None))
    assert answer(ledger, counter)["plans"] == [
        {
            "tool": "claude", "name": "Claude plan", "at": int(NOW - 30.5),
            "windows": [
                {"name": "5 h", "seconds": 18000, "used": None, "resets": int(NOW - 1)},
                {"name": "7 d", "seconds": 604800, "used": 23.0, "resets": int(NOW + 600)},
            ],
        },
        {"tool": "opencode", "name": "OpenCode Go", "at": int(NOW - 90), "windows": [{"name": "month", "seconds": 2592000, "used": None, "resets": None}]},
    ]


# ---- the door ----


def test_a_phone_reads_usage_in_the_contracts_shape(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter()}) as bridge:
            where = str(tmp_path / "work")
            turn(bridge.door._ledger, "fake", "fake-standard", where, time.time(), 0.5, "reported")
            bridge.door._counter._claude_limits = Reading({"source": "live", "as_of": time.time(), "windows": [window("5h", 300, 41, time.time() + 600)]})
            phone = await bridge.phone()
            assert not bridge.door.wants_usage()
            for wrong in (None, "yesterday", 7, ["today"]):
                said = await phone.answer("usage", since=wrong)
                assert said["error"]["code"] == "bad_request"
            assert not bridge.door.wants_usage()
            got = await phone.ask("usage", since="today")
            assert unlike(got, example("usage.json")["answer"]["result"]) is None
            assert got["totals"]["turns"] == 1 and got["plans"][0]["tool"] == "claude" and abs(got["at"] - time.time()) < 5
            assert bridge.door.wants_usage()

    run(test)


# ---- the loops that read the limits ----


class Looked:
    def __init__(self) -> None:
        self.times = 0

    async def refresh_limits(self) -> bool:
        self.times += 1
        return False

    async def import_logs(self) -> bool:
        return False

    def limits(self, _now: float) -> None:
        return None


@pytest.mark.parametrize("which", ["claude_limits", "codex", "vibe", "opencode"])
def test_the_limits_are_read_for_a_phone_that_asks_and_not_for_one_that_does_not(tmp_path, monkeypatch, which):
    monkeypatch.setattr(server, "LIMITS_SECONDS", 0.05)
    monkeypatch.setattr(server, "PHONE_LOOK_SECONDS", 0.02)
    monkeypatch.setattr(phone_door, "USAGE_ASKED_S", 0.4)
    clock = [1000.0]
    monkeypatch.setattr(phone_door, "_monotonic", lambda: clock[0])
    looked = Looked()
    if which == "vibe":
        looked.changed = asyncio.Event()

    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter()}) as bridge:
            app = server.build_app(bridge.manager, bridge.door._ledger, bridge.hooks, "t", Path(server.__file__).parent / "gui", bridge.data, **{which: looked})
            runner, _port = await server.serve(app, bridge.hooks)
            try:
                phone = await bridge.phone()
                await phone.ask("list")
                await asyncio.sleep(0.2)
                assert looked.times == 0  # a phone that asks for something else is no window
                await phone.ask("usage", since="today")
                await until(lambda: looked.times >= 2, timeout=15)
                clock[0] += phone_door.USAGE_ASKED_S + 1
                stopped = looked.times
                await asyncio.sleep(0.2)
                assert looked.times == stopped
                await phone.ask("usage", since="today")
                await until(lambda: looked.times > stopped, timeout=15)
            finally:
                await runner.cleanup()

    run(test)
