"""Tests for the figures that two computers swap (ON-044)."""
from __future__ import annotations

import asyncio
import copy
import json
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from bridge import opencode_limits, share, usage
from bridge.ledger import Ledger
from bridge.share import NotReached, NotUnderstood, Swap
from bridge.usage import Counter
from tests.programs import make_program

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"
NOW = datetime(2026, 12, 26, 12, 0, 0)


class Computer:
    """A data folder with a ledger."""

    def __init__(self, folder: Path, harnesses: set[str] = frozenset({"claude", "opencode"})) -> None:
        self.data = folder
        self.ledger = Ledger(folder / "ledger.sqlite", PRICES)
        self.counter = Counter(self.ledger, folder, harnesses=lambda: harnesses, claude_dir=folder / "no claude here")

    def turn(self, at: datetime, dollars: float | None, harness: str = "claude", **more: Any) -> None:
        source = "unknown" if dollars is None else "subscription" if harness == "opencode" else "reported"
        said = {"model": f"{harness}-model", "input": 10, "output": 2, "cache_read": 3, "cache_write": 4, "thinking": 5, "dollars": dollars, "dollars_source": source, **more}
        self.ledger.record("chat-4711", "/home/op/x", harness, "high", said, at.timestamp(), harness_session_id="secret-number")

    def says(self, now: datetime = NOW) -> dict[str, Any]:
        """What it sends, as the other one gets it."""
        return share.read(json.dumps(asyncio.run(share.own(self.counter, self.ledger, self.data, now))))

    def takes(self, figures: dict[str, Any], now: datetime = NOW) -> bool:
        return share.take(self.ledger, self.data, figures, now)

    def others(self, now: datetime = NOW) -> list[dict[str, Any]]:
        return share.others(self.data, now)


@pytest.fixture()
def desk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Computer:
    monkeypatch.setattr(share.socket, "gethostname", lambda: "desk.example.org")
    computer = Computer(tmp_path / "desk")
    computer.turn(NOW - timedelta(hours=1), 1.0)
    return computer


@pytest.fixture()
def tower(tmp_path: Path) -> Computer:
    computer = Computer(tmp_path / "tower")
    computer.turn(NOW - timedelta(hours=2), 3.0)
    computer.turn(NOW - timedelta(days=2), 4.0)
    computer.turn(NOW - timedelta(days=2), None)
    computer.turn(NOW - timedelta(hours=2), 0.5, "opencode")
    computer.turn(NOW - timedelta(days=40), 99.0)
    return computer


# ---- what is sent ----


def test_what_a_computer_says_about_itself(tower: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower.example.org")
    said = tower.says()
    assert (said["version"], said["name"], said["at"], said["month"], said["today"]) == (1, "tower", NOW.timestamp(), "2026-12", "2026-12-26")
    assert said["month_by_harness"] == {
        "claude": {"dollars": 7.0, "unknown_turns": 1, "turns": 3},
        "opencode": {"dollars": None, "quota_dollars": 0.5, "unknown_turns": 0, "turns": 1},
    }
    assert said["today_total"] == {"dollars": 3.0, "quota_dollars": 0.5, "unknown_turns": 0, "turns": 2}
    assert said["month_total"] == {"dollars": 7.0, "quota_dollars": 0.5, "unknown_turns": 1, "turns": 4}
    assert len(said["turns"]) == 4  # of the last 31 days
    first = NOW - timedelta(hours=2)
    assert said["turns"][0] == [1, first.timestamp(), "claude", "claude-model", "high", "/home/op/x", 10, 2, 3, 4, 5, 3.0, "reported"]
    assert said["turns"][2][-2:] == [None, "unknown"]
    assert tower.says()["computer"] == said["computer"]  # made once


def test_nothing_of_a_chat_is_in_it(tower: Computer) -> None:
    text = json.dumps(tower.says())
    for word in ("chat-4711", "secret-number", "session", "title"):
        assert word not in text, word


# ---- what is taken ----


def test_the_figures_of_another_computer(desk: Computer, tower: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    before = desk.ledger.totals(0, "harness")
    assert desk.others() == []
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower")
    said = tower.says(NOW - timedelta(minutes=5))
    assert desk.takes(said) is True
    [other] = desk.others()
    assert other == {
        "id": said["computer"], "name": "tower", "at": NOW.timestamp(),  # by this computer's own clock
        "today": said["today_total"], "month": said["month_total"], "month_by_harness": said["month_by_harness"],
    }
    assert desk.ledger.totals(0, "harness") == before
    assert {row["key"]: row["turns"] for row in desk.ledger.totals(0, "harness", machine="*")} == {"claude": 4, "opencode": 1}
    assert desk.takes(tower.says()) is False  # the same once more
    assert {row["key"]: row["turns"] for row in desk.ledger.totals(0, "harness", machine="*")} == {"claude": 4, "opencode": 1}

    tower.turn(NOW, 2.0)
    assert desk.takes(tower.says()) is True
    assert desk.others()[0]["today"]["dollars"] == 5.0


def test_a_computer_with_a_new_name_is_still_the_same(desk: Computer, tower: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("tower", "attic"):
        monkeypatch.setattr(share.socket, "gethostname", lambda: name)
        desk.takes(tower.says())
    assert [other["name"] for other in desk.others()] == ["attic"]
    assert desk.ledger.totals(0, "harness", machine="*")[0]["turns"] == 4


def test_a_computer_that_begins_anew_is_not_a_second_one(desk: Computer, tower: Computer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its data folder was deleted, say, and with it its number. Its name is the same."""
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower")
    desk.takes(tower.says())
    again = Computer(tmp_path / "again")
    again.turn(NOW, 6.0)
    desk.takes(again.says())
    [other] = desk.others()
    assert other["id"] == again.says()["computer"] != tower.says()["computer"] and other["today"]["dollars"] == 6.0
    monkeypatch.setattr(share.socket, "gethostname", lambda: "attic")
    desk.takes(tower.says())
    assert sorted(one["name"] for one in desk.others()) == ["attic", "tower"]  # and this one has another name


def test_both_ask_each_other(desk: Computer, tower: Computer) -> None:
    for _ in range(3):
        desk.takes(tower.says())
        tower.takes(desk.says())
    assert (desk.others()[0]["today"]["dollars"], tower.others()[0]["today"]["dollars"]) == (3.0, 1.0)
    assert len(desk.says()["turns"]) == 1 and len(tower.says()["turns"]) == 4  # nobody sends on what it was sent
    assert [row["turns"] for c in (desk, tower) for row in c.ledger.totals(0, "harness", machine="*") if row["key"] == "claude"] == [4, 5]


def test_figures_of_yesterday_and_of_last_month_are_not_added_to_this_one(desk: Computer, tower: Computer) -> None:
    desk.takes(tower.says())
    [tomorrow] = desk.others(NOW + timedelta(days=1))
    assert tomorrow["today"] is None and tomorrow["month_by_harness"]["claude"]["dollars"] == 7.0 and tomorrow["month"]["turns"] == 4
    [next_month] = desk.others(NOW + timedelta(days=10))
    assert (next_month["today"], next_month["month"], next_month["month_by_harness"]) == (None, None, {})
    assert next_month["at"] == NOW.timestamp()


def test_claudes_month_ends_by_utc(desk: Computer, tower: Computer) -> None:
    """In America that is in the afternoon of the last day: Claude's month is a new one there, and nobody else's is."""
    last = datetime(2026, 12, 31, 23, 50, tzinfo=timezone.utc).timestamp()
    before, now = datetime.fromtimestamp(last), datetime.fromtimestamp(last + 900)
    said = tower.says()
    desk.takes({**said, "month": share._month(now), "today": share._today(now)}, before)
    [other] = desk.others(now)
    assert other["month_by_harness"] == {"claude": None, "opencode": said["month_by_harness"]["opencode"]}
    assert (other["month"], other["today"]) == (said["month_total"], said["today_total"])
    here = {"today": {}, "month": {}, "month_by_harness": {"claude": {"dollars": 2.0, "unknown_turns": 0, "turns": 1}}}
    both = usage.together(here, [other])
    assert both["month_by_harness"]["claude"] == here["month_by_harness"]["claude"]
    assert both["computers"][1]["month_by_harness"]["claude"] is None  # not known, and not nothing


def test_a_plan_whose_use_could_not_be_read_is_not_nothing(desk: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    class Unread:
        async def month(self, _since: float) -> opencode_limits.GoMonth:
            return opencode_limits._NOT_KNOWN

        def limits(self, _now: float) -> None:
            return None

    desk.counter = Counter(desk.ledger, desk.data, harnesses=lambda: {"claude", "opencode"}, claude_dir=desk.data / "no claude here", opencode=Unread())
    assert desk.says()["month_by_harness"]["opencode"] == {"quota_dollars": None, "unknown_turns": 1, "turns": 1}


def test_an_unknown_cost_stays_unknown(desk: Computer, tmp_path: Path) -> None:
    other = Computer(tmp_path / "other")
    other.turn(NOW, None)
    desk.takes(other.says())
    [known] = desk.others()
    assert known["today"] == {"dollars": None, "unknown_turns": 1, "turns": 1, "quota_dollars": None}
    [row] = [r for r in desk.ledger.totals(0, "model", machine=known["id"])]
    assert (row["dollars"], row["unknown_turns"]) == (None, 1)


def test_an_address_that_was_taken_out(desk: Computer, tower: Computer) -> None:
    desk.takes(tower.says())
    share.forget(desk.data)
    assert desk.others() == []
    share.forget(desk.data)  # there is nothing left to forget
    desk.takes(tower.says())
    assert len(desk.others()) == 1


# ---- what is not understood ----


def _broken(figures: dict[str, Any], how: str) -> dict[str, Any]:
    bad = copy.deepcopy(figures)
    turn = bad["turns"][0]
    if how == "a turn is too short":
        turn.pop()
    elif how == "a time is a text":
        turn[1] = "yesterday"
    elif how == "a number is no number":
        turn[6] = "10; DROP TABLE turns"
    elif how == "dollars below zero":
        turn[11] = -5
    elif how == "dollars without end":
        turn[11] = float("inf")
    elif how == "a harness with odd signs":
        turn[2] = "<img src=x>"
    elif how == "the same turn twice":
        bad["turns"].append(turn)
    elif how == "turns are no list":
        bad["turns"] = {"a": 1}
    elif how == "a total is a text":
        bad["today_total"] = "much"
    elif how == "a sum is true":
        bad["month_by_harness"]["claude"]["dollars"] = True
    elif how == "no number of its own":
        bad["computer"] = "../../x"
    elif how == "no name":
        bad["name"] = ["tower"]
    elif how == "no month":
        bad["month"] = 12
    elif how == "no time":
        bad["at"] = None
    return bad


@pytest.mark.parametrize(
    "how",
    [
        "a turn is too short", "a time is a text", "a number is no number", "dollars below zero", "dollars without end", "a harness with odd signs", "the same turn twice", "turns are no list",
        "a total is a text", "a sum is true", "no number of its own", "no name", "no month", "no time",
    ],
)
def test_rubbish_changes_nothing(desk: Computer, tower: Computer, how: str) -> None:
    desk.takes(tower.says())
    before = desk.others(), desk.ledger.totals(0, "harness", machine="*")
    with pytest.raises(NotUnderstood, match="does not understand"):
        desk.takes(_broken(tower.says(), how))
    assert (desk.others(), desk.ledger.totals(0, "harness", machine="*")) == before


def test_another_version_says_which_computer_needs_the_newer_bridge(desk: Computer, tower: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower")
    figures = tower.says()
    with pytest.raises(NotUnderstood, match="tower has a newer Bridge.*this computer"):
        desk.takes({**figures, "version": 2, "turns": "in a way of tomorrow"})
    with pytest.raises(NotUnderstood, match="tower has an older Bridge"):
        desk.takes({**figures, "version": 0})
    assert desk.others() == []


def test_its_own_figures(desk: Computer) -> None:
    with pytest.raises(NotUnderstood, match="this computer itself"):
        desk.takes(desk.says())
    assert desk.others() == []


def test_a_file_that_somebody_broke(desk: Computer, tower: Computer) -> None:
    desk.takes(tower.says())
    for text in ("{not json", "[]", '{"x": 5}', '{"x": {"name": 7}}'):
        (desk.data / "computers.json").write_text(text, encoding="utf-8")
        assert desk.others() == [], text
        assert desk.takes(tower.says()) is True
        assert len(desk.others()) == 1


def test_what_came_over_the_line() -> None:
    assert share.read('Welcome to the tower!\n\n{"version": 1}\n') == {"version": 1}
    assert share.read('{"a": 1}\r\n') == {"a": 1}
    for text in ("", "Welcome!", "{broken", "[1]", "5"):
        with pytest.raises(NotUnderstood):
            share.read(text)
    with pytest.raises(NotUnderstood, match="too much"):
        share.read('{"a": "' + "x" * share.MOST + '"}')


# ---- the swap ----


# Stands in for ssh. What it was given lies in "given.json"; what it does is in "does.json".
_SSH = """
import json, pathlib, sys, time
here = pathlib.Path(__file__).parent
calls = here / "given.json"
known = json.loads(calls.read_text()) if calls.exists() else []
calls.write_text(json.dumps([*known, {"args": sys.argv[1:], "input": sys.stdin.read()}]))
does = json.loads((here / "does.json").read_text())
time.sleep(does.get("waits", 0))
sys.stdout.write(does.get("says", "")); sys.stderr.write(does.get("complains", ""))
raise SystemExit(does.get("code", 0))
"""


class Ssh:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        make_program(folder, "ssh", _SSH)

    def does(self, **how: Any) -> None:
        (self._folder / "does.json").write_text(json.dumps(how), encoding="utf-8")

    def given(self) -> list[dict[str, Any]]:
        calls = self._folder / "given.json"
        return json.loads(calls.read_text(encoding="utf-8")) if calls.exists() else []


@pytest.fixture()
def ssh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ssh:
    monkeypatch.setenv("PATH", str(tmp_path / "programs"))
    return Ssh(tmp_path / "programs")


def _swap(desk: Computer, address: str | Callable[[], str] = "me@tower") -> share.State:
    return asyncio.run(Swap(desk.counter, desk.ledger, desk.data, address if callable(address) else lambda: address).now())


def test_one_connection_serves_both(desk: Computer, tower: Computer, ssh: Ssh, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower")
    ssh.does(says=f"Welcome to the tower!\n{json.dumps(tower.says())}\n")
    before = time.time()
    state = _swap(desk)
    assert (state.kind, "tower" in state.said) == ("ok", True) and before <= state.at <= time.time()
    [call] = ssh.given()
    assert call["args"] == ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ClearAllForwardings=yes", "--", "me@tower", "~/.local/share/bridge/usage-share"]
    assert share.others(desk.data)[0]["id"] == tower.says()["computer"]
    tower.takes(share.read(call["input"]))
    assert tower.others()[0]["id"] == desk.says()["computer"]


@pytest.mark.parametrize(
    ("how", "words"),
    [
        ({"code": 255, "complains": "ssh: connect to host tower port 22: Connection refused\n"}, ["me@tower could not be reached: connect to host tower port 22: Connection refused. Try it in a terminal: ssh me@tower"]),
        ({"code": 255, "complains": "Host key verification failed.\n"}, ["Host key verification failed", "ssh me@tower"]),
        ({"code": 127, "complains": "sh: 1: usage-share: not found\n"}, ["Bridge", "Open it there once"]),
        ({"code": 126, "complains": "Permission denied\n"}, ["Bridge", "Open it there once"]),
        ({"code": 1, "complains": "Traceback\nValueError: no\n"}, ["ValueError: no"]),
        ({"says": "Welcome!\n"}, ["does not understand"]),
        ({"says": '{"version": 9, "name": "tower"}'}, ["tower has a newer Bridge"]),
    ],
)
def test_what_goes_wrong_is_said_and_the_last_figures_stay(desk: Computer, tower: Computer, ssh: Ssh, how: dict[str, Any], words: list[str]) -> None:
    desk.takes(tower.says())
    before = desk.others()
    ssh.does(**how)
    state = _swap(desk)
    assert state.kind == "failed" and all(word in state.said for word in words), state.said
    assert desk.others() == before


def test_no_ssh_here(desk: Computer, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    state = _swap(desk)
    assert state.kind == "failed" and "ssh was not found" in state.said


def test_a_computer_that_never_answers_is_given_up(desk: Computer, ssh: Ssh, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(share, "PATIENCE_S", 1.5)
    ssh.does(waits=60)
    started = time.monotonic()
    state = _swap(desk)
    assert state.kind == "failed" and "no answer" in state.said and time.monotonic() - started < 10


def test_without_an_address_nobody_is_asked(desk: Computer, ssh: Ssh) -> None:
    assert _swap(desk, "").kind == "off" and ssh.given() == []


def test_an_address_that_goes_while_it_is_asked(desk: Computer, tower: Computer, ssh: Ssh) -> None:
    ssh.does(says=json.dumps(tower.says()))
    answers = iter(["me@tower", ""])
    assert _swap(desk, lambda: next(answers, "")).kind == "off"
    assert desk.others() == []


def test_an_address_that_is_corrected_while_the_wrong_one_is_tried(desk: Computer, tower: Computer) -> None:
    """The wrong one can take half a minute to fail. What it said then is not about the address that is there now."""
    asked: list[str] = []
    settings, said = {"address": "me@towr"}, json.dumps(tower.says())

    async def run(address: str, _text: str) -> str:
        asked.append(address)
        if len(asked) == 1:
            settings["address"] = then
            raise NotReached("me@towr could not be reached.")
        return said

    then = "me@tower"
    state = asyncio.run(Swap(desk.counter, desk.ledger, desk.data, lambda: settings["address"], run=run).now())
    assert asked == ["me@towr", "me@tower"] and state.kind == "ok" and len(desk.others()) == 1

    then, settings["address"] = "", "me@towr"
    asked.clear()
    state = asyncio.run(Swap(desk.counter, desk.ledger, desk.data, lambda: settings["address"], run=run).now())
    assert asked == ["me@towr"] and state == share.State("off")


def test_two_swaps_at_once_are_one(desk: Computer, tower: Computer, ssh: Ssh) -> None:
    ssh.does(says=json.dumps(tower.says()), waits=0.3)

    async def run() -> list[share.State]:
        swap = Swap(desk.counter, desk.ledger, desk.data, lambda: "me@tower")
        both = await asyncio.gather(swap.now(), swap.now())
        return [*both, await swap.now()]

    states = asyncio.run(run())
    assert [state.kind for state in states] == ["ok"] * 3 and states[0] == states[1]
    assert len(ssh.given()) == 2


def test_the_other_one_does_not_take_these_figures(desk: Computer, tower: Computer, ssh: Ssh, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower")
    ssh.does(says=json.dumps({**tower.says(), "refused": "Something is odd."}))
    state = _swap(desk)
    assert state.kind == "failed" and "tower did not take" in state.said and "Something is odd." in state.said
    assert len(desk.others()) == 1


def test_a_mistake_of_ours_is_said_too(desk: Computer, monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(_address: str, _text: str) -> str:
        raise RuntimeError("a mistake of ours")

    swap = Swap(desk.counter, desk.ledger, desk.data, lambda: "me@tower", run=broken)
    state = asyncio.run(swap.now())
    assert state.kind == "failed" and "a mistake of ours" in state.said


def test_closing_ends_the_asking(desk: Computer, ssh: Ssh) -> None:
    ssh.does(waits=60)

    async def run() -> float:
        swap = Swap(desk.counter, desk.ledger, desk.data, lambda: "me@tower")
        asking = asyncio.create_task(swap.now())
        async with asyncio.timeout(20):
            while not ssh.given():
                await asyncio.sleep(0.05)
        started = time.monotonic()
        await swap.close()
        await asyncio.gather(asking, return_exceptions=True)
        return time.monotonic() - started

    assert asyncio.run(run()) < 5
