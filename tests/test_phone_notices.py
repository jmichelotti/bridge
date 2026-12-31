"""Notices to a phone (Task 10): the two switches of a chat, and what is said when one of them is on."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace

import pytest

from phone_client import example, unlike
from test_phone_acts import Broken, done, on, ready_to_start, refused, starting, words
from test_phone_door import Bridge, run, say, until

from bridge import phone_door, phone_notices
from bridge.adapter import AdapterError
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.phone_list import without_path
from bridge.server import MAILBOX
from bridge.session import Refused


def ask(request_id: str, command: str) -> Event:
    tool = {"name": "Bash", "shape": "command", "command": command, "raw": {"command": command}}
    return Event("request_opened", {"request_id": request_id, "kind": "permission", "answer_by": "request", "tool": tool, "outside_sandbox": False})


def said(text: str, message: str = "m1", parent: str | None = None) -> Event:
    return Event("text", {"text": text, "message_id": message}, parent_id=parent)


ENDS = Event("turn_done", {"ended": "normal"})


def scripted(**script) -> dict:
    return {"fake": FakeAdapter(script=script)}


async def watched(bridge, *, waiting: bool = True, finished: bool = True, folder: str = "work"):
    session = await bridge.chat(folder)
    session.set_notify(waiting, finished)
    return session


async def listening(bridge):
    phone = await bridge.phone()
    await phone.ask("hello")
    return phone


async def notices(phone) -> list[dict]:
    """Those that have come and were not taken yet. What was written before an answer is there when the answer is."""
    await phone.ask("hello")
    came = [push for push in phone.pushes if push["push"] == "notice"]
    phone.pushes = [push for push in phone.pushes if push["push"] != "notice"]
    return came


async def kinds(phone) -> list[str]:
    return [notice["kind"] for notice in await notices(phone)]


async def turn(session, text: str, state: str = "idle") -> None:
    before = session.log.last_seq
    await say(session, text)
    await until(lambda: session.state == state and session.turn_id is None if state != "waiting" else session.state == state)
    assert session.log.last_seq > before


def test_waiting_sends_once_for_two_cards_at_once(tmp_path):
    async def test():
        async with Bridge(tmp_path, scripted(two=[ask("a", "git push origin one"), ask("b", "git push origin two")])) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await say(session, "two")
            await until(lambda: len(session.cards()) == 2)
            (notice,) = await notices(phone)
            assert unlike(notice, example("notice.json")["push"]) is None
            assert (notice["kind"], notice["text"], notice["chat"]) == ("waiting", "Bash: git push origin one", session.session_id)
            assert notice["title"] == f"work · {session.title}: waiting" and notice["number"] == 1 and notice["run"] == bridge.door.run
            assert abs(notice["at"] - time.time()) < 5 and type(notice["at"]) is int
            first = session.cards()[0]
            await session.answer_card(session.incarnation, first["id"], first["hash"], {"kind": "allow"})
            assert session.state == "waiting" and await notices(phone) == []

    run(test)


def test_after_an_answer_the_next_card_sends_again(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge, finished=False)
            phone = await listening(bridge)
            for number, (text, shown) in enumerate(
                (("perm", "Bash: git push origin main"), ("question", "Target: Which branch should receive the change?"), ("plan", "Plan: 1. Inspect affected files")), 1
            ):
                await turn(session, text, "waiting")
                (notice,) = await notices(phone)
                assert (notice["kind"], notice["number"], notice["text"]) == ("waiting", number, shown)
                await session.interrupt(session.incarnation)
                await until(lambda: session.state == "idle")

    run(test)


def test_a_plan_taken_as_a_message_waits_and_is_no_finish(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "msgplan", "waiting")
            await until(lambda: session.turn_id is None)
            (notice,) = await notices(phone)
            assert (notice["kind"], notice["text"]) == ("waiting", "Plan: 1. Do it")

    run(test)


def test_a_card_that_could_not_be_written_is_named_by_its_title(tmp_path):
    async def test():
        async with Bridge(tmp_path, scripted(big=[ask("a", "git push " + "x" * 300_000)])) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "big", "waiting")
            assert [n["text"] for n in await notices(phone)] == ["Bash"]

    run(test)


def test_a_finish_waits_for_the_helpers_work(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            session.work_out = True
            await turn(session, "hi")
            assert await notices(phone) == []
            session.work_out = False  # the report starts another turn, and that end counts
            await turn(session, "report")
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("finished", "echo: report")]
            await turn(session, "background")
            assert await notices(phone) == []
            await turn(session, "background done")
            (notice,) = await notices(phone)
            assert (notice["kind"], notice["text"]) == ("finished", "It has ended.") and notice["title"].endswith(": finished")

    run(test)


def test_a_queued_message_that_goes_out_is_no_finish(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await say(session, "long")
            await say(session, "then this")
            await until(lambda: session.state == "idle", 10)
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("finished", "echo: then this")]

    run(test)


def test_interrupt_and_stop_are_silent(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await say(session, "long")
            await session.interrupt(session.incarnation)
            await until(lambda: session.state == "idle")
            assert await notices(phone) == []
            await say(session, "long")
            await session.stop()
            assert await notices(phone) == []
            await bridge.manager.resume(session.session_id)
            assert session.state == "idle" and await notices(phone) == []
            await turn(session, "perm", "waiting")
            assert await kinds(phone) == ["waiting"]
            await session.stop()
            assert await notices(phone) == []

    run(test)


def test_a_chat_that_dies_sends_ended(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "crash", "failed")
            (notice,) = await notices(phone)
            assert (notice["kind"], notice["text"]) == ("ended", "Fake harness process exited unexpectedly")
            assert notice["title"] == f"work · {session.title}: ended"

            other = await watched(bridge, folder="other")  # and one whose tool dies between two turns, without a word
            await turn(other, "hi")
            assert await kinds(phone) == ["finished"]
            await other._on_adapter_event(Event("turn_done", {"ended": "failed"}))
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("ended", "The chat has ended.")]

    run(test)


def test_a_failed_turn_after_which_the_chat_goes_on_sends_ended_once(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)

            async def refuse(blocks, turn_id):
                raise AdapterError("The tool did not take that.")

            session._adapter_session.send = refuse
            await say(session, "hi")
            assert session.state == "idle"
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("ended", "The tool did not take that.")]

    run(test)


def test_a_chat_that_does_not_start_is_silent(tmp_path):
    async def test():
        adapter = Broken()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            session = await watched(bridge)
            await session.stop()
            phone = await listening(bridge)
            adapter.broken = True
            with pytest.raises(Refused):
                await bridge.manager.resume(session.session_id)
            assert session.state == "failed" and await notices(phone) == []

    run(test)


def test_a_helper_never_sends(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = tmp_path / "work"
            where.mkdir()
            helper = {"question": "1", "kind": "folder", "lead": "x", "open": False}
            session = await bridge.manager.create(where, "fake", {}, helper=helper)
            session.set_notify(True, True)
            phone = await listening(bridge)
            for text in ("hi", "perm"):
                await turn(session, text)
            await turn(session, "crash", "failed")
            assert await notices(phone) == []

    run(test)


def test_off_sends_nothing(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            assert (session.notify_waiting, session.notify_finished) == (False, False)
            phone = await listening(bridge)
            await turn(session, "hi")
            await turn(session, "perm", "waiting")
            session.set_notify(True, True)  # tells nothing of what has been
            assert await notices(phone) == []
            session.set_notify(False, True)
            await session.interrupt(session.incarnation)
            await until(lambda: session.state == "idle")
            await turn(session, "perm", "waiting")
            assert await notices(phone) == []
            session.set_notify(True, False)
            card = session.cards()[0]
            await session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "allow"})
            await until(lambda: session.state == "idle")
            await turn(session, "crash", "failed")
            assert await notices(phone) == []

    run(test)


def test_the_switches_survive_a_restart(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            both = await watched(bridge)
            one = await watched(bridge, waiting=False, folder="one")
            odd = await watched(bridge, folder="odd")
            meta = bridge.data / "sessions" / odd.session_id / "session.json"
        raw = json.loads(meta.read_text(encoding="utf-8"))
        raw |= {"notify_waiting": "true", "notify_finished": 1}
        meta.write_text(json.dumps(raw), encoding="utf-8")
        async with Bridge(tmp_path) as bridge:
            switches = {s.session_id: (s.notify_waiting, s.notify_finished) for s in bridge.manager.sessions()}
            assert switches == {both.session_id: (True, True), one.session_id: (False, True), odd.session_id: (False, False)}
            phone = await listening(bridge)
            listed = {c["id"]: c["notify"] for c in (await phone.ask("list"))["chats"]}
            assert listed[one.session_id] == {"waiting": False, "finished": True}
            assert await notices(phone) == []
            session = bridge.manager.get(both.session_id)
            await bridge.manager.resume(session.session_id)  # coming back says nothing
            assert await notices(phone) == []

    run(test)


def test_a_phone_turns_the_switches_and_a_chat_starts_with_them(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = await ready_to_start(bridge)
            phone = await listening(bridge)
            await phone.ask("list")
            on_ = {"waiting": False, "finished": True}
            result = await done(bridge, phone, "start", **starting(where, notify=on_))
            session = bridge.manager.get(result["chat"])
            await until(lambda: session.state == "idle" and session.turn_id is None)
            assert [(n["kind"], n["chat"]) for n in await notices(phone)] == [("finished", result["chat"])]
            off = {"waiting": False, "finished": False}
            assert await done(bridge, phone, "notify", **on(session, **{"from": on_, "to": off})) == {}
            assert (session.notify_waiting, session.notify_finished) == (False, False)
            meta = json.loads((bridge.data / "sessions" / result["chat"] / "session.json").read_text(encoding="utf-8"))
            assert meta["notify_finished"] is False
            (listed,) = (await phone.ask("list"))["chats"]
            assert listed["notify"] == off

    run(test)


def test_a_change_of_a_switch_is_a_change_of_the_list(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await phone.ask("list")
            session.set_notify(True, False)
            while True:
                push = await phone.push("list")
                if any(chat["notify"] == {"waiting": True, "finished": False} for chat in push["chats"]):
                    return

    run(test)


def test_a_chat_that_is_started_and_does_not_start_keeps_its_switches(tmp_path):
    async def test():
        adapter = Broken()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            where = await ready_to_start(bridge)
            phone = await listening(bridge)
            adapter.broken = True
            assert await refused(bridge, phone, "start", **starting(where, notify={"waiting": True, "finished": True}, parts=words("go"))) == "failed"
            (session,) = bridge.manager.sessions()
            assert (session.notify_waiting, session.notify_finished) == (True, True) and await notices(phone) == []

    run(test)


def test_a_notice_comes_with_every_connection_for_ten_minutes(tmp_path, monkeypatch):
    async def test():
        now = [time.time()]
        for module in (phone_notices, phone_door):
            monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: now[0]))
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            await turn(session, "one")  # nobody is there
            await turn(session, "two")
            phone = await listening(bridge)
            came = await notices(phone)
            assert [(n["number"], n["text"]) for n in came] == [(1, "echo: one"), (2, "echo: two")]
            await turn(session, "three")
            (third,) = await notices(phone)  # a viewer that is there gets it once
            now[0] += 599 - (now[0] - came[0]["at"])
            assert await notices(await listening(bridge)) == [*came, third]
            now[0] += 3
            assert await notices(await listening(bridge)) == []

    run(test)


def test_notices_come_right_after_the_first_answer(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            await turn(session, "one")
            await turn(session, "two")
            phone = await bridge.phone()
            await phone.send({"id": 1, "op": "hello", "args": {}})
            lines = [await phone.read() for _ in range(3)]
            assert lines[0]["id"] == 1 and [line["number"] for line in lines[1:]] == [1, 2]

    run(test)


def test_numbers_begin_anew_with_a_new_run(tmp_path):
    async def test():
        runs = []
        for _ in range(2):
            async with Bridge(tmp_path) as bridge:
                session = await watched(bridge)
                phone = await listening(bridge)
                await turn(session, "hi")
                (notice,) = await notices(phone)
                assert notice["number"] == 1
                runs.append(notice["run"])
        assert runs[0] != runs[1]

    run(test)


def test_no_more_than_200_notices_are_kept():
    notices_ = phone_notices.Notices("r", lambda _push: None, lambda _chat: False)
    chat = SimpleNamespace(session_id="c", helper=None, state="idle", folder=Path("work"), title="t", notify_finished=True, work_out=False, background={}, open_cards=lambda: [])
    for _ in range(205):
        notices_.on_ended(chat, "t1", "normal")
        notices_.on_state(chat)
    kept = notices_.offered(time.time())
    assert [n["number"] for n in kept] == list(range(6, 206))


def test_a_turn_without_words_says_so(tmp_path):
    async def test():
        script = scripted(quiet=[ENDS], sub=[said("from below", parent="p1"), ENDS], words=[said("Of the turn before."), ENDS])
        async with Bridge(tmp_path, script) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "words")
            await turn(session, "quiet")
            await turn(session, "sub")
            assert [n["text"] for n in await notices(phone)] == ["Of the turn before.", "The turn is finished.", "The turn is finished."]

    run(test)


def test_the_last_text_is_said_from_its_start_in_one_short_line(tmp_path):
    async def test():
        script = scripted(
            long=[said("First.", "a"), said("Then ", "b"), said("word " * 100, "b"), ENDS],
            lines=[said("One\nTwo\r\n\tThree\x00\x1b[0m \ud800 end"), ENDS],
            tools=[said("Before."), Event("tool_started", {"tool_id": "t", "name": "read", "title": "read", "shape": "read", "input": {}}), said("After."), ENDS],
        )
        async with Bridge(tmp_path, script) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            for text in ("long", "lines", "tools"):
                await turn(session, text)
            long, lines, tools = [n["text"] for n in await notices(phone)]
            assert len(long) <= 200 and long.startswith("Then word word") and long.endswith("…")
            assert lines == "One Two Three [0m � end"
            assert tools == "After."

    run(test)


def test_a_title_or_text_holds_no_path(tmp_path):
    async def test():
        where = str(tmp_path / "work")
        async with Bridge(tmp_path, scripted(tell=[said(f"Changed {where}/a.py"), ENDS], two=[ask("a", f"git push {where}/a.py")])) as bridge:
            session = await watched(bridge)
            session.title = f"Look at {where} \ud800\nnow"
            phone = await listening(bridge)
            await turn(session, "tell")
            await turn(session, "two", "waiting")
            came = await notices(phone)
            assert len(came) == 2 and str(tmp_path) not in json.dumps(came) and json.dumps(str(tmp_path))[1:-1] not in json.dumps(came)
            assert came[0]["title"] == "work · Look at work � now: finished"

    run(test)


def test_a_long_title_is_cut_before_what_has_happened(tmp_path):
    async def test():
        async with Bridge(tmp_path, scripted(tell=[said("Done."), ENDS])) as bridge:
            session = await watched(bridge)
            session.title = "word " * 60
            phone = await listening(bridge)
            await turn(session, "tell")
            title = (await notices(phone))[0]["title"]
            assert title.startswith("work · word word") and title.endswith("…: finished") and 110 < len(title) <= 120

    run(test)


def test_an_error_in_the_notices_reaches_no_chat(tmp_path, monkeypatch, caplog):
    async def test():
        def broken(*_args):
            raise RuntimeError("boom")

        async with Bridge(tmp_path) as bridge:
            session = await watched(bridge)
            monkeypatch.setattr(bridge.door._notices, "on_state", broken)
            monkeypatch.setattr(bridge.door._notices, "on_ended", broken)
            await turn(session, "hi")
            assert "could not tell" in caplog.text

    run(test)


# ---- a finish that is held back ----


def clocked(bridge) -> list[float]:
    """The clock of the ten seconds, in the test's hand."""
    now = [1000.0]
    bridge.door._notices.clock = lambda: now[0]
    return now


def later(bridge, now: list[float], seconds: float) -> None:
    """One look now, and one that many seconds on."""
    bridge.door._notices.look()
    now[0] += seconds
    bridge.door._notices.look()


async def command_ends(session) -> None:
    """The command in the background ends, and the tool begins no turn for it."""
    await session._on_adapter_event(Event("task_ended", {"task_id": "b1", "tool_id": "bg-1", "what": "command", "status": "completed"}))


def test_a_command_that_ends_without_a_turn_gives_the_finish_after_ten_seconds(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "background")
            later(bridge, now, 3000)
            assert await notices(phone) == []
            await command_ends(session)
            later(bridge, now, 9.9)
            assert await notices(phone) == []
            now[0] += 0.1
            bridge.door._notices.look()
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("finished", "It runs in the background.")]
            later(bridge, now, 100)
            assert await notices(phone) == []

    run(test)


def test_the_ten_seconds_are_ten_in_a_row(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            phone = await listening(bridge)
            session.work_out = True
            await turn(session, "hi")
            for _ in range(3):
                session.work_out = False
                later(bridge, now, 9)
                session.work_out = True
                later(bridge, now, 9)
            assert await notices(phone) == []
            session.work_out = False
            later(bridge, now, 10)
            assert await kinds(phone) == ["finished"]

    run(test)


def test_a_command_that_ends_and_starts_a_turn_gives_one_notice(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "background")
            await turn(session, "background done")
            later(bridge, now, 100)
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("finished", "It has ended.")]

    run(test)


def test_a_command_that_never_ends_holds_the_finish_for_an_hour(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "background")
            later(bridge, now, 100)
            assert await notices(phone) == []
            session.background["b1"]["ts"] -= 3601
            later(bridge, now, 10)
            assert await kinds(phone) == ["finished"]

    run(test)


def test_a_report_that_waits_when_the_turn_ends_gives_one_notice_after_its_turn(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            phone = await listening(bridge)
            await say(session, "long")
            bridge.app[MAILBOX].put(session.session_id, "1", "the report")
            await until(lambda: session.state == "idle" and "the report" in str(session.log.read()[-6:]), 10)
            later(bridge, now, 100)
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("finished", "echo: the report")]

    run(test)


def test_a_held_report_keeps_no_finish_back(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            phone = await listening(bridge)
            session.work_out = True
            await turn(session, "hi")
            bridge.app[MAILBOX].put(session.session_id, "1", "the report", held=True)
            session.work_out = False
            later(bridge, now, 9)
            assert await notices(phone) == [] and session.held_reports == ["1"]
            later(bridge, now, 1)
            assert [(n["kind"], n["text"]) for n in await notices(phone)] == [("finished", "echo: hi")]

    run(test)


@pytest.mark.parametrize("what", ["stop", "crash", "turn", "card"])
def test_what_comes_within_the_ten_seconds_takes_the_finish_away(tmp_path, what):
    async def test():
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            session.work_out = True
            phone = await listening(bridge)
            await turn(session, "hi")
            session.work_out = False
            later(bridge, now, 9)
            if what == "stop":
                await session.stop()
            elif what == "crash":
                await turn(session, "crash", "failed")
            elif what == "turn":
                await say(session, "long")
                await session.interrupt(session.incarnation)
                await until(lambda: session.state == "idle")
            else:
                session.open_own_card({"name": "Bridge", "shape": "other"})
            later(bridge, now, 100)
            assert await kinds(phone) == {"stop": [], "crash": ["ended"], "turn": [], "card": ["waiting"]}[what]

    run(test)


def test_a_finish_that_was_held_back_comes_with_nobody_there(tmp_path, monkeypatch):
    async def test():
        monkeypatch.setattr(phone_door, "LOOK_S", 0.01)
        async with Bridge(tmp_path) as bridge:
            now = clocked(bridge)
            session = await watched(bridge)
            await turn(session, "background")
            await command_ends(session)
            await asyncio.sleep(0.1)
            now[0] += 10
            await asyncio.sleep(0.1)
            assert await kinds(await listening(bridge)) == ["finished"]

    run(test)


@pytest.mark.parametrize("own_card", [False, True])
def test_a_card_that_is_taken_back_gives_no_finish_after_it(tmp_path, own_card):
    async def test():
        gate = asyncio.Event()
        plan = Event("request_opened", {"request_id": "p", "kind": "plan", "answer_by": "message", "plan": "Do it", "outside_sandbox": False})
        async with Bridge(tmp_path, scripted(plan=[plan, gate.wait, ENDS])) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await say(session, "plan")
            await until(lambda: session.cards())
            if own_card:  # the chat stands at "waiting" already when the turn ends
                session.open_own_card({"name": "Bridge", "shape": "other"})
            gate.set()
            await until(lambda: session.turn_id is None and session.state == "waiting")
            assert await kinds(phone) == ["waiting"]
            await session._on_adapter_event(Event("request_closed", {"request_id": "p", "outcome": "lost", "by": "auto"}))
            assert session.state == "idle" and await notices(phone) == []

    run(test)


def test_what_a_subagent_reports_is_not_why_the_chat_ended(tmp_path):
    async def test():
        below = Event("error", {"message": "from below"}, parent_id="p1")
        async with Bridge(tmp_path, scripted(dies=[below, Event("turn_done", {"ended": "failed"})])) as bridge:
            session = await watched(bridge)
            phone = await listening(bridge)
            await turn(session, "dies", "failed")
            assert [n["text"] for n in await notices(phone)] == ["The chat has ended."]

    run(test)


# ---- never a path ----


def test_the_folders_own_spelling_is_replaced(tmp_path):
    folder = tmp_path / "work"
    assert without_path(f"cat {folder}{os.sep}a, {folder}", folder) == f"cat work{os.sep}a, work"


def test_the_spelling_with_forward_slashes_is_replaced():
    folder = PureWindowsPath(r"C:\here\work")
    assert without_path("cat C:/here/work/a and C:\\here\\work\\a", folder) == "cat work/a and work\\a"


@pytest.mark.skipif(os.name != "nt", reason="only Windows takes no notice of the case of a path")
def test_on_windows_any_case_is_replaced():
    assert without_path(r"cat c:\HERE\Work\a, C:/Here/WORK", Path(r"C:\here\work")) == r"cat work\a, work"


def test_a_folder_of_one_character_is_not_replaced():
    assert without_path("a/b", Path("/")) == "a/b"
