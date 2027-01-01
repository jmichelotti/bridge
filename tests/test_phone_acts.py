"""Acting from a phone (Task 9): signed acts, their numbers, and what each one does and refuses."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import time
import uuid

import pytest

from phone_client import Closed, Phone, example, new_key, signature
from test_phone_door import Bridge, run, say, until

from bridge.adapter import AdapterError
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.phone_list import folder_id
from bridge.server import serve


def text_of(bridge, act: str, *, action_id: str | None = None, op: str = "bridge", run: str | None = None, **fields) -> str:
    args = {"run": run or bridge.door.run, "act": act, **fields}
    return json.dumps({"op": op, "action_id": action_id or str(uuid.uuid4()), "args": args, "service": "front"})


def signed(bridge, text: str) -> dict:
    return {"signed": text, "sig": signature(bridge.key, text)}


def number_of(args: dict) -> str:
    return json.loads(args["signed"])["action_id"]


def on(session, **fields) -> dict:
    return {"chat": session.session_id, "incarnation": session.incarnation, **fields}


def words(text: str) -> list[dict]:
    return [{"kind": "text", "text": text}]


async def take(bridge, phone: Phone, act: str, **fields) -> str:
    args = signed(bridge, text_of(bridge, act, **fields))
    assert await phone.ask("act", **args) == {"taken": True}
    return number_of(args)


async def outcome(phone: Phone, number: str, timeout: float = 8.0) -> dict:
    push = await phone.push("outcome", timeout, action_id=number)
    assert set(push) == {"push", "action_id", "state", "code", "words", "result"}
    return push


async def done(bridge, phone: Phone, act: str, **fields):
    said = await outcome(phone, await take(bridge, phone, act, **fields))
    assert (said["state"], said["code"], said["words"]) == ("done", None, None), said
    return said["result"]


async def refused(bridge, phone: Phone, act: str, **fields) -> str:
    said = await outcome(phone, await take(bridge, phone, act, **fields))
    assert said["state"] == "refused" and said["words"] and said["result"] is None, said
    return said["code"]


def said_to(session) -> list[str]:
    return [r["data"]["blocks"][0]["text"] for r in session.log.read() if r["kind"] == "user_message"]


def closed(session) -> list[str]:
    return [r["data"]["outcome"] for r in session.log.read() if r["kind"] == "request_closed"]


def open_cards(session) -> list[dict]:
    return [{"id": c["id"], "hash": c["hash"]} for c in session.cards() if c["answer_by"] == "message"]


async def idle(session):
    await until(lambda: session.state == "idle")


def box(bridge, chat: str) -> str:
    try:
        return json.loads((bridge.data / "unsent.json").read_text(encoding="utf-8")).get(chat, "")
    except FileNotFoundError:
        return ""


# ---- before an act is taken ----


def test_what_is_refused_before_it_is_taken_uses_no_number(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            number = str(uuid.uuid4())
            fields = on(session, title="New")
            good = text_of(bridge, "rename", action_id=number, **fields)

            async def error(args: dict) -> str:
                said = await phone.answer("act", **args)
                assert not said["ok"] and said["error"]["words"], said
                return said["error"]["code"]

            def changed(**how) -> dict:
                return signed(bridge, text_of(bridge, how.pop("act", "rename"), action_id=how.pop("action_id", number), **{**fields, **how}))

            right = signature(bridge.key, good)
            for args in (
                {"signed": good, "sig": signature(new_key(), good)},
                {"signed": good.replace("New", "Now"), "sig": right},
                {"signed": good + " ", "sig": right},
                {"signed": good, "sig": right + "\n"},
                {"signed": good, "sig": right.rstrip("=") if right.endswith("=") else right + "===="},
                {"signed": good, "sig": "é"},
                {"signed": good, "sig": ""},
                {"signed": good, "sig": 7},
                {"signed": good},
                {"sig": right},
                {"signed": 7, "sig": right},
                {"signed": "\ud800", "sig": right},
            ):
                assert await error(args) == "bad_signature", args
            no_args = json.dumps({"op": "bridge", "action_id": number})
            for bad in ("no json", "[1]", "{}", no_args, "[" * 100_000):
                assert await error(signed(bridge, bad)) == "bad_request", bad[:40]
            for wrong in (number.upper(), number[:-1], number + "\n", 7):
                assert await error(changed(action_id=wrong)) == "bad_request", wrong
            for how in ({"title": 5}, {"title": None}, {"chat": None}, {"incarnation": "1"}, {"incarnation": True}, {"incarnation": 1.0}, {"run": 5}, {"act": 5}):
                asked = json.loads(good)
                asked["args"] |= how
                assert await error(signed(bridge, json.dumps(asked))) == "bad_request", how
            for missing in ("run", "act", "chat", "incarnation", "title"):
                asked = json.loads(good)
                del asked["args"][missing]
                assert await error(signed(bridge, json.dumps(asked))) == "bad_request", missing
            other = await phone.answer("act", **changed(run="f" * 32))
            assert other["error"] == example("act_other_run.json")["answer"]["error"]
            assert await error(changed(act="delete")) == "unknown_op"
            assert await phone.ask("outcome", action_id=number) == {"state": "not_here"}
            assert session.title != "New"

            assert await phone.ask("act", **signed(bridge, good)) == {"taken": True}
            assert (await outcome(phone, number))["result"] == {"title": "New"}
            assert await error(signed(bridge, good)) == "used_before"
            assert await error(changed(title="Other")) == "used_before"
            assert session.title == "New"

    run(test)


def test_a_text_signed_for_another_op_is_no_act(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            args = signed(bridge, text_of(bridge, "rename", op="seen", **on(session, title="no")))
            assert (await phone.answer("act", **args))["error"]["code"] == "bad_request"
            assert await phone.ask("outcome", action_id=number_of(args)) == {"state": "not_here"} and session.title != "no"

    run(test)


def test_an_act_with_an_ill_typed_field_is_no_act(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            start = {"folder": "0" * 16, "tool": "fake", "options": {}, "ask_more": None, "notify": {"waiting": False, "finished": False}, "title": None, "parts": words("x")}
            wrong = [
                ("send", on(session, parts="x", cards=[])),
                ("send", on(session, parts=[{"kind": "text"}], cards=[])),
                ("send", on(session, parts=[{"text": "x"}], cards=[])),
                ("send", on(session, parts=words("x"), cards=None)),
                ("send", on(session, parts=words("x"), cards=[{"id": "a", "hash": None}])),
                ("send", on(session, parts=words("x"))),
                ("answer", on(session, card="a", hash="b", answer="allow")),
                ("set", on(session, name="approval", **{"from": "auto", "to": "ask"})),
                ("set", on(session, name="mode", **{"from": "auto", "to": 3})),
                ("set", on(session, name="ask_more", **{"from": False, "to": "true"})),
                ("set", on(session, name="mode", to="plan")),
                ("notify", on(session, **{"from": {"waiting": False}, "to": {"waiting": False, "finished": False}})),
                ("queued", on(session, number="1", do="send")),
                ("queued", on(session, number=1, do="delete")),
                ("queued", on(session, number=1, do="replace", parts=words("x"))),
                ("start", start | {"folder": None}),
                ("start", start | {"options": {"mode": None}}),
                ("start", start | {"options": []}),
                ("start", start | {"ask_more": "yes"}),
                ("start", start | {"notify": None}),
                ("start", start | {"title": 3}),
                ("start", {k: v for k, v in start.items() if k != "title"}),
            ]
            for act, fields in wrong:
                said = await phone.answer("act", **signed(bridge, text_of(bridge, act, **fields)))
                assert not said["ok"] and said["error"]["code"] == "bad_request", (act, fields, said)

    run(test)


def test_a_full_disk_takes_nothing_and_does_nothing(tmp_path, monkeypatch, caplog):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()

            def full(*_args, **_how):
                raise sqlite3.OperationalError("database or disk is full")

            args = signed(bridge, text_of(bridge, "send", **on(session, parts=words("do not"), cards=[])))
            with monkeypatch.context() as broken:
                broken.setattr(sqlite3, "connect", full)
                said = await phone.answer("act", **args)
            assert said["error"]["code"] == "internal"
            await asyncio.sleep(0.2)
            assert said_to(session) == [] and await phone.ask("outcome", action_id=number_of(args)) == {"state": "not_here"}
            assert "do not" not in caplog.text

    run(test)


def test_an_end_that_cannot_be_written_still_goes_out(tmp_path, monkeypatch, caplog):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()

            def full(*_args, **_how):
                raise sqlite3.OperationalError("database or disk is full")

            monkeypatch.setattr(bridge.door._acts.record, "end", full)
            assert await done(bridge, phone, "rename", **on(session, title="Kept")) == {"title": "Kept"}
            assert "could not be written" in caplog.text

    run(test)


def test_nothing_of_an_act_that_goes_wrong_is_logged(tmp_path, monkeypatch, caplog):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()

            def broken(chat, title):
                raise RuntimeError(f"cannot take {title}")

            monkeypatch.setattr(bridge.manager, "rename", broken)
            with caplog.at_level(logging.DEBUG):
                args = signed(bridge, text_of(bridge, "rename", **on(session, title="very-private")))
                await phone.ask("act", **args)
                said = await outcome(phone, number_of(args))
            assert (said["state"], said["code"]) == ("refused", "failed") and "very-private" not in said["words"]
            assert "very-private" not in caplog.text and "rename" in caplog.text and number_of(args) in caplog.text

    run(test)


# ---- taken, then done ----


class SlowToOpen(FakeAdapter):
    delay = 0.0

    async def open(self, *args, **how):
        if (started := getattr(self, "started", None)) is not None:
            started.set()
        gate = getattr(self, "gate", None)
        if gate is not None:
            await gate.wait()
        else:
            await asyncio.sleep(self.delay)
        return await super().open(*args, **how)


def test_taken_is_answered_before_the_tool_has_opened(tmp_path):
    async def test():
        adapter = SlowToOpen()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            session = await bridge.chat()
            await session.stop()
            phone = await bridge.phone()
            adapter.gate, adapter.started = asyncio.Event(), asyncio.Event()
            opened_before = len(adapter.opened)
            try:
                number = await asyncio.wait_for(take(bridge, phone, "send", **on(session, parts=words("hi"), cards=[])), 15)
                await asyncio.wait_for(adapter.started.wait(), 15)
                assert len(adapter.opened) == opened_before
                assert (await phone.ask("outcome", action_id=number))["state"] == "taken"
            finally:
                adapter.gate.set()
            assert (await outcome(phone, number))["result"] == {"queued": False}

    run(test)


def test_two_acts_on_one_chat_are_done_in_order_and_another_chat_is_not_held_up(tmp_path):
    async def test():
        adapter = SlowToOpen()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            first, other = await bridge.chat(), await bridge.chat("other")
            await first.stop()
            phone = await bridge.phone()
            adapter.delay = 0.6
            stood = on(first)
            slow = await take(bridge, phone, "send", **stood, parts=words("one"), cards=[])
            # Written for the chat as it stood. By its turn the chat has been started anew, so it is stale.
            late = await take(bridge, phone, "rename", **stood, title="Late")
            quick = await take(bridge, phone, "rename", **on(other, title="Quick"))
            order = []
            while len(order) < 3:
                said = await phone.read()
                if said.get("push") == "outcome":
                    order.append(said)
            assert [s["action_id"] for s in order] == [quick, slow, late]
            assert [(s["state"], s["code"]) for s in order] == [("done", None), ("done", None), ("refused", "stale")]

    run(test)


def test_a_stop_after_taken_is_unknown_and_is_not_done_again(tmp_path):
    number = str(uuid.uuid4())
    seen = {}

    async def first():
        adapter = SlowToOpen()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            session = await bridge.chat()
            await session.stop()
            phone = await bridge.phone()
            adapter.delay = 30
            await take(bridge, phone, "send", action_id=number, **on(session, parts=words("never"), cards=[]))
            waiting = await take(bridge, phone, "rename", **on(session, title="Never"))
            seen.update(chat=session.session_id, waiting=waiting)

    async def second():
        async with Bridge(tmp_path) as bridge:
            session = bridge.manager.get(seen["chat"])
            phone = await bridge.phone()
            for one in (number, seen["waiting"]):
                assert await phone.ask("outcome", action_id=one) == {"action_id": one, "state": "unknown", "code": None, "words": None, "result": None}
            args = signed(bridge, text_of(bridge, "send", action_id=number, **on(session, parts=words("never"), cards=[])))
            assert (await phone.answer("act", **args))["error"]["code"] == "used_before"
            assert said_to(session) == [] and session.title != "Never"

    run(first)
    run(second)


def test_not_here_comes_only_after_what_was_sent_before(tmp_path, monkeypatch):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            real = bridge.door._acts.record.take

            def slow(*args):
                time.sleep(0.3)
                return real(*args)

            monkeypatch.setattr(bridge.door._acts.record, "take", slow)
            args = signed(bridge, text_of(bridge, "rename", **on(session, title="A")))
            number = number_of(args)
            await phone.send({"id": 1, "op": "act", "args": args}, {"id": 2, "op": "outcome", "args": {"action_id": number}})
            answers = []
            while len(answers) < 2:
                said = await phone.read()
                if "push" not in said:
                    answers.append(said)
            assert answers[0]["result"] == {"taken": True} and answers[1]["result"]["state"] in ("taken", "done")

            args = signed(bridge, text_of(bridge, "rename", **on(session, title="B")))
            await phone.send({"id": 3, "op": "act", "args": args})
            await asyncio.sleep(0.1)  # its line is being read
            second = await bridge.phone()
            assert (await second.ask("outcome", action_id=number_of(args)))["state"] in ("taken", "done")

    run(test)


# ---- the chat of an act ----


def test_every_act_on_a_chat_that_was_started_anew_is_stale(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            old = on(session)
            title = session.title
            await session.stop()
            await bridge.manager.resume(session.session_id)
            phone = await bridge.phone()
            off = {"waiting": False, "finished": False}
            acts = [
                ("send", {"parts": words("x"), "cards": []}),
                ("answer", {"card": "a", "hash": "b", "answer": {"kind": "allow"}}),
                ("interrupt", {}),
                ("stop", {}),
                ("set", {"name": "mode", "from": "auto", "to": "plan"}),
                ("notify", {"from": off, "to": off}),
                ("queued", {"number": 0, "do": "discard"}),
                ("rename", {"title": "no"}),
            ]
            for act, fields in acts:
                assert await refused(bridge, phone, act, **old, **fields) == "stale", act
                assert await refused(bridge, phone, act, chat="nowhere", incarnation=1, **fields) == "not_here", act
            assert session.state == "idle" and said_to(session) == [] and session.title == title

    run(test)


def test_a_helpers_chat_takes_no_act(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = tmp_path / "work"
            where.mkdir()
            session = await bridge.manager.create(where, "fake", {}, helper={"question": "1", "kind": "folder", "lead": "x", "open": True})
            phone = await bridge.phone()
            for open_still in (True, False):
                if not open_still:
                    session.end_helping()
                for act, fields in [("send", {"parts": words("x"), "cards": []}), ("stop", {}), ("rename", {"title": "no"}), ("set", {"name": "mode", "from": "auto", "to": "plan"})]:
                    assert await refused(bridge, phone, act, **on(session), **fields) == "failed", act
            assert session.state == "idle" and said_to(session) == [] and session.options["mode"] == "auto"

    run(test)


# ---- send ----


def test_a_message_is_sent_or_waits(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            parts = words("first") + words("  ") + words("second \ud800")
            assert await done(bridge, phone, "send", **on(session, parts=parts, cards=[])) == {"queued": False}
            await idle(session)
            record = next(r["data"] for r in session.log.read() if r["kind"] == "user_message")
            assert record["origin"] == "operator" and record["blocks"] == [{"type": "text", "text": "first"}, {"type": "text", "text": "second \ufffd"}]
            await say(session, "long")
            assert await done(bridge, phone, "send", **on(session, parts=words("later"), cards=[])) == {"queued": True}
            await until(lambda: "later" in said_to(session))
            await idle(session)

    run(test)


@pytest.mark.parametrize(
    ("parts", "cards", "code"),
    [
        ([{"kind": "picture", "name": "a.png"}], [], "part_unknown"),
        (words("x") + [{"kind": "file"}], [], "part_unknown"),
        ([], [], "does_not_fit"),
        (words(" \n "), [], "does_not_fit"),
        (words("x"), [{"id": "req-1", "hash": "0" * 64}], "cards_changed"),
        ([{"kind": "picture"}], [{"id": "req-1", "hash": "0" * 64}], "cards_changed"),  # the cards come first
    ],
)
@pytest.mark.parametrize("stopped", [False, True])
def test_a_message_that_does_not_fit_is_not_sent_and_starts_nothing(tmp_path, parts, cards, code, stopped):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            if stopped:
                await session.stop()
            phone = await bridge.phone()
            assert await refused(bridge, phone, "send", **on(session, parts=parts, cards=cards)) == code
            assert session.state == ("stopped" if stopped else "idle") and said_to(session) == []

    run(test)


def test_a_message_behind_an_open_request_or_to_a_tool_that_does_not_take_it_fails(tmp_path, monkeypatch):
    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter(app_rules=False)}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "perm")
            await until(lambda: session.state == "waiting")
            assert await refused(bridge, phone, "send", **on(session, parts=words("x"), cards=[])) == "failed"
            await session.interrupt(session.incarnation)
            await idle(session)

            async def no(*_args):
                raise AdapterError("The tool is busy.")

            monkeypatch.setattr(session._adapter_session, "send", no)
            args = signed(bridge, text_of(bridge, "send", **on(session, parts=words("y"), cards=[])))
            await phone.ask("act", **args)
            said = await outcome(phone, number_of(args))
            assert (said["code"], said["words"]) == ("failed", "The tool is busy.")

    run(test)


def test_a_message_written_before_a_plan_appeared_is_not_its_answer(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "msgplan")
            await until(lambda: session.state == "waiting")
            assert await refused(bridge, phone, "send", **on(session, parts=words("add titles"), cards=[])) == "cards_changed"
            cards = open_cards(session)
            assert len(cards) == 2
            for wrong in (cards[:1], cards + cards[:1], [cards[0], {**cards[1], "hash": "0" * 64}]):
                assert await refused(bridge, phone, "send", **on(session, parts=words("add titles"), cards=wrong)) == "cards_changed", wrong
            assert said_to(session) == ["msgplan"] and closed(session) == []
            assert await done(bridge, phone, "send", **on(session, parts=words("add titles"), cards=cards[::-1])) == {"queued": False}
            assert said_to(session) == ["msgplan", "add titles"] and closed(session) == ["answered", "answered"]

    run(test)


def test_a_card_a_phone_cannot_show_keeps_its_messages_back_and_says_why(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.card_text.MAX_BYTES", 10)

    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "msgq")
            await until(lambda: session.state == "waiting")
            assert open_cards(session)[0]["hash"] is None
            said = await outcome(phone, await take(bridge, phone, "send", **on(session, parts=words("x"), cards=[])))
            assert (said["code"], said["words"]) == ("cards_changed", "A card is open that can only be answered at the computer.")
            assert said_to(session) == ["msgq"] and closed(session) == []

    run(test)


class Mid:
    """A turn that asks by message while it goes on: the card appears on `ask`, the turn ends on `end`."""

    def __init__(self) -> None:
        self.ask, self.end = asyncio.Event(), asyncio.Event()

    def adapter(self) -> FakeAdapter:
        async def turn(fake, turn_id):
            waits = [asyncio.create_task(e.wait()) for e in (self.ask, fake._interrupted)]
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            if not fake._interrupted.is_set():
                plan = {"request_id": "plan-1", "kind": "plan", "answer_by": "message", "plan": "## Plan", "outside_sandbox": False}
                await fake._emit(Event("request_opened", plan, turn_id=turn_id))
                waits.append(asyncio.create_task(self.end.wait()))
                await asyncio.wait([waits[1], waits[2]], return_when=asyncio.FIRST_COMPLETED)
            for wait in waits:
                wait.cancel()
            return Event("turn_done", {"ended": "interrupted" if fake._interrupted.is_set() else "normal"}, turn_id=turn_id)

        return FakeAdapter(script={"mid": [turn]})


@pytest.mark.parametrize("how", ["the turn ends", "the phone says send", "the turn ends after the phone said send"])
def test_a_queued_message_checks_the_cards_again_when_it_goes_out(tmp_path, how):
    async def test():
        mid = Mid()
        async with Bridge(tmp_path, {"fake": mid.adapter()}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "mid")
            assert await done(bridge, phone, "send", **on(session, parts=words("go on"), cards=[])) == {"queued": True}
            if how == "the turn ends after the phone said send":
                # The card comes between the phone's yes and the end of the turn.
                async def interrupt():
                    mid.ask.set()
                    await until(lambda: session.cards())

                session._adapter_session.interrupt = interrupt
                assert await done(bridge, phone, "queued", **on(session, number=session.queue_number, do="send")) == {}
                mid.end.set()
            else:
                mid.ask.set()
                await until(lambda: session.cards())
                if how == "the phone says send":
                    assert await refused(bridge, phone, "queued", **on(session, number=session.queue_number, do="send")) == "cards_changed"
                    assert session.state == "working"  # nothing was interrupted
                mid.end.set()
            await until(lambda: session.turn_id is None)
            assert session.state == "waiting" and session.queued_blocks is not None and said_to(session) == ["mid"] and closed(session) == []
            assert await refused(bridge, phone, "queued", **on(session, number=session.queue_number, do="send")) == "cards_changed"
            # The desk sees both, and its click stands.
            await session.send_queued(session.incarnation)
            assert said_to(session) == ["mid", "go on"] and closed(session) == ["answered"]

    run(test)


def test_a_queued_message_written_past_the_card_goes_out(tmp_path):
    async def test():
        mid = Mid()
        async with Bridge(tmp_path, {"fake": mid.adapter()}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "mid")
            mid.ask.set()
            await until(lambda: session.cards())
            assert await done(bridge, phone, "send", **on(session, parts=words("go on"), cards=open_cards(session))) == {"queued": True}
            mid.end.set()
            await until(lambda: said_to(session) == ["mid", "go on"])
            assert closed(session) == ["answered"]

    run(test)


@pytest.mark.parametrize("who", ["phone", "desk"])
def test_an_interrupt_that_sends_checks_the_phones_cards_unless_the_desk_said_send(tmp_path, who):
    async def test():
        mid = Mid()
        async with Bridge(tmp_path, {"fake": mid.adapter()}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "mid")
            await done(bridge, phone, "send", **on(session, parts=words("go on"), cards=[]))
            adapter_session = session._adapter_session
            real = adapter_session.interrupt

            async def interrupt():
                mid.ask.set()  # a card the phone has not seen comes first
                await until(lambda: session.cards())
                await real()

            adapter_session.interrupt = interrupt
            if who == "phone":
                await done(bridge, phone, "queued", **on(session, number=session.queue_number, do="send"))
                await until(lambda: session.turn_id is None)
                await asyncio.sleep(0.1)
                assert said_to(session) == ["mid"] and session.queued_blocks is not None and session.state == "idle"
            else:
                await session.send_queued(session.incarnation)
                await until(lambda: said_to(session) == ["mid", "go on"])

    run(test)


def test_a_message_put_in_place_of_one_the_desk_said_to_send_checks_its_cards(tmp_path):
    async def test():
        mid = Mid()
        async with Bridge(tmp_path, {"fake": mid.adapter()}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "mid")
            await say(session, "the desk's")
            adapter_session = session._adapter_session
            real, asked = adapter_session.interrupt, []

            async def later():
                asked.append(True)  # the desk's "send now" is on its way, and the turn goes on a little

            adapter_session.interrupt = later
            await session.send_queued(session.incarnation)
            replace = {"number": session.queue_number, "do": "replace", "parts": words("the phone's"), "cards": []}
            await done(bridge, phone, "queued", **on(session), **replace)
            mid.ask.set()
            await until(lambda: session.cards())
            await real()
            await until(lambda: session.turn_id is None)
            await asyncio.sleep(0.1)
            assert asked and said_to(session) == ["mid"] and session.queued_blocks == [{"type": "text", "text": "the phone's"}]

    run(test)


def test_a_plain_interrupt_leaves_a_phones_message_waiting(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "long")
            await done(bridge, phone, "send", **on(session, parts=words("later"), cards=[]))
            assert await done(bridge, phone, "interrupt", **on(session)) == {}
            await idle(session)
            assert said_to(session) == ["long"] and session.queued_blocks is not None

    run(test)


# ---- a stopped chat ----


@pytest.mark.parametrize("how", ["stopped", "failed"])
def test_a_stopped_chat_goes_on_with_a_message(tmp_path, how):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            if how == "stopped":
                await session.stop()
            else:
                await say(session, "crash")
                await until(lambda: session.state == "failed")
            before = session.incarnation
            phone = await bridge.phone()
            assert await done(bridge, phone, "send", **on(session, parts=words("go on"), cards=[])) == {"queued": False}
            await idle(session)
            assert session.incarnation == before + 1 and said_to(session)[-1] == "go on" and box(bridge, session.session_id) == ""

    run(test)


def test_a_chat_that_is_just_starting_takes_no_message(tmp_path):
    async def test():
        adapter = SlowToOpen()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            session = await bridge.chat()
            await session.stop()
            adapter.gate, adapter.started = asyncio.Event(), asyncio.Event()
            resuming = asyncio.create_task(bridge.manager.resume(session.session_id))
            try:
                await asyncio.wait_for(adapter.started.wait(), 15)
                await until(lambda: session.state == "starting", timeout=15)
                phone = await bridge.phone()
                code = await refused(bridge, phone, "send", **on(session, parts=words("x"), cards=[]))
            finally:
                adapter.gate.set()
            await asyncio.wait_for(resuming, 15)
            assert code == "not_running"
            assert said_to(session) == []

    run(test)


class Broken(FakeAdapter):
    broken = False

    async def open(self, folder, *args, **how):
        if self.broken:
            raise AdapterError(f"No sign-in for {folder}.")
        return await super().open(folder, *args, **how)


def test_a_chat_that_does_not_start_keeps_the_text_in_its_box(tmp_path):
    async def test():
        adapter = Broken()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            session = await bridge.chat()
            await session.stop()
            adapter.broken = True
            told = []

            class Window:
                closed = False

                async def send_json(self, payload):
                    told.append(payload)

            bridge.hooks.sockets.add(Window())
            phone = await bridge.phone()
            args = signed(bridge, text_of(bridge, "send", **on(session, parts=words("keep me"), cards=[])))
            await phone.ask("act", **args)
            said = await outcome(phone, number_of(args))
            assert (said["state"], said["code"]) == ("refused", "failed") and "No sign-in" in said["words"]
            assert str(tmp_path) not in said["words"]
            assert box(bridge, session.session_id) == "keep me"
            assert await refused(bridge, phone, "send", **on(session, parts=words("and me"), cards=[])) == "failed"
            assert box(bridge, session.session_id) == "keep me\n\nand me"  # behind what stands there
            await until(lambda: any(p["type"] == "unsent" for p in told))
            assert [p["text"] for p in told if p["type"] == "unsent"] == ["keep me", "keep me\n\nand me"]
            # A box that would become too long to be kept stays as it is.
            long = "x" * 200_000
            args = signed(bridge, text_of(bridge, "send", **on(session, parts=words(long), cards=[])))
            await phone.ask("act", **args)
            assert "phone" in (await outcome(phone, number_of(args)))["words"]
            assert box(bridge, session.session_id) == "keep me\n\nand me"
            bridge.hooks.sockets.clear()

    run(test)


# ---- answer, interrupt, stop, rename, notify ----


def test_a_card_is_answered_once(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter(app_rules=False)}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "perm")
            await until(lambda: session.state == "waiting")
            (card,) = session.cards()
            fields = on(session, card=card["id"], hash=card["hash"], answer={"kind": "allow"})
            assert await refused(bridge, phone, "answer", **fields | {"hash": "0" * 64}) == "card_closed"
            assert await refused(bridge, phone, "answer", **fields | {"answer": {"kind": "approve"}}) == "does_not_fit"
            assert await done(bridge, phone, "answer", **fields) == {"outcome": "allowed"}
            assert await refused(bridge, phone, "answer", **fields) == "card_closed"
            await idle(session)
            assert closed(session) == ["allowed"]
            await session.stop()
            assert await refused(bridge, phone, "answer", **fields) == "not_running"

    run(test)


def test_the_desk_and_the_phone_answer_at_once(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter(app_rules=False)}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "perm")
            await until(lambda: session.state == "waiting")
            (card,) = session.cards()
            number, desk = await asyncio.gather(
                take(bridge, phone, "answer", **on(session, card=card["id"], hash=card["hash"], answer={"kind": "allow"})),
                session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "allow"}),
                return_exceptions=True,
            )
            said = await outcome(phone, number)
            got = [desk if isinstance(desk, str) else desk.code, said["result"]["outcome"] if said["result"] else said["code"]]
            assert sorted(got) == ["allowed", "card_closed"] and closed(session) == ["allowed"]

    run(test)


def test_interrupt_and_stop(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            assert await refused(bridge, phone, "interrupt", **on(session)) == "not_running"
            await say(session, "long")
            assert await done(bridge, phone, "interrupt", **on(session)) == {}
            await idle(session)
            settled = []
            stop_chat = bridge.manager.stop_chat

            async def stop(chat):
                settled.append(chat)
                await stop_chat(chat)

            bridge.manager.stop_chat = stop  # what the server does around it
            assert await done(bridge, phone, "stop", **on(session)) == {}
            assert session.state == "stopped" and settled == [session.session_id]
            assert await refused(bridge, phone, "stop", **on(session)) == "not_running"
            assert await refused(bridge, phone, "interrupt", **on(session)) == "not_running"
            assert settled == [session.session_id]

    run(test)


def test_rename_and_notify(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            title = session.title
            assert await refused(bridge, phone, "rename", **on(session, title="  ")) == "does_not_fit"
            assert session.title == title
            assert await done(bridge, phone, "rename", **on(session, title=" Fixed ")) == {"title": "Fixed"}
            off, on_ = {"waiting": False, "finished": False}, {"waiting": True, "finished": False}
            assert await refused(bridge, phone, "notify", **on(session, **{"from": on_, "to": off})) == "value_changed"
            assert await done(bridge, phone, "notify", **on(session, **{"from": off, "to": on_})) == {}
            assert (session.notify_waiting, session.notify_finished) == (True, False)
            assert await refused(bridge, phone, "notify", **on(session, **{"from": off, "to": off})) == "value_changed"
            assert await done(bridge, phone, "notify", **on(session, **{"from": on_, "to": off})) == {}
            assert (session.notify_waiting, session.notify_finished) == (False, False)

    run(test)


# ---- the message that waits ----


def test_a_queue_that_the_desk_replaced_is_not_discarded(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            fields = on(session)
            assert await refused(bridge, phone, "queued", **fields, number=session.queue_number, do="discard") == "queue_changed"
            await say(session, "long")
            await say(session, "first")
            number = session.queue_number
            await say(session, "second")
            for do, more in (("discard", {}), ("send", {}), ("replace", {"parts": words("x"), "cards": []})):
                assert await refused(bridge, phone, "queued", **fields, number=number, do=do, **more) == "queue_changed", do
            assert session.queued_blocks == [{"type": "text", "text": "second"}] and session.state == "working"
            assert await done(bridge, phone, "queued", **fields, number=session.queue_number, do="discard") == {}
            assert session.queued_blocks is None
            await session.interrupt(session.incarnation)

    run(test)


def test_a_send_does_not_replace_what_the_desk_has_queued(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "long")
            await say(session, "the desk's")
            fields = on(session, parts=words("mine"), cards=[])
            assert await refused(bridge, phone, "send", **fields) == "queue_changed"
            assert session.queued_blocks == [{"type": "text", "text": "the desk's"}]
            await session.interrupt(session.incarnation)
            await idle(session)
            assert await refused(bridge, phone, "send", **fields) == "queue_changed"  # also when no turn runs
            await session.stop()
            assert await refused(bridge, phone, "send", **on(session, parts=words("mine"), cards=[])) == "queue_changed"
            assert session.state == "stopped" and session.queued_blocks == [{"type": "text", "text": "the desk's"}]

    run(test)


def test_queued_send_and_replace(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "long")
            await say(session, "the desk's")
            replace = {"number": session.queue_number, "do": "replace", "parts": words("the phone's"), "cards": []}
            assert await refused(bridge, phone, "queued", **on(session), **replace | {"cards": [{"id": "a", "hash": "b"}]}) == "cards_changed"
            assert await refused(bridge, phone, "queued", **on(session), **replace | {"parts": [{"kind": "picture"}]}) == "part_unknown"
            assert await refused(bridge, phone, "queued", **on(session), **replace | {"parts": words(" ")}) == "does_not_fit"
            assert await refused(bridge, phone, "queued", **on(session), **replace | {"parts": []}) == "does_not_fit"
            assert session.queued_blocks == [{"type": "text", "text": "the desk's"}]
            assert await done(bridge, phone, "queued", **on(session), **replace) == {}
            assert session.queued_blocks == [{"type": "text", "text": "the phone's"}] and session.state == "working"
            assert await done(bridge, phone, "queued", **on(session), number=session.queue_number, do="send") == {}
            await until(lambda: said_to(session) == ["long", "the phone's"])
            await idle(session)
            # With no turn running it goes out at once, by `replace` and by `send`.
            for do, sent in (("replace", "new"), ("send", "old")):
                await say(session, "long")
                await say(session, "old")
                await session.interrupt(session.incarnation)
                await idle(session)
                more = {"parts": words("new"), "cards": []} if do == "replace" else {}
                assert await done(bridge, phone, "queued", **on(session), number=session.queue_number, do=do, **more) == {}
                assert said_to(session)[-1] == sent and session.queued_blocks is None
                await idle(session)
            await say(session, "long")
            await say(session, "old")
            await session.stop()
            for do, more in (("send", {}), ("replace", {"parts": words("new"), "cards": []})):
                assert await refused(bridge, phone, "queued", **on(session), number=session.queue_number, do=do, **more) == "not_running", do
            assert session.queued_blocks == [{"type": "text", "text": "old"}]

    run(test)


def test_a_replaced_message_waits_behind_an_open_request(tmp_path):
    async def test():
        async def turn(fake, turn_id):
            data = {"request_id": "r1", "kind": "permission", "answer_by": "request", "tool": {"name": "Bash"}, "outside_sandbox": False}
            await fake._emit(Event("request_opened", data, turn_id=turn_id))
            await fake._interrupted.wait()
            return Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id)

        async with Bridge(tmp_path, {"fake": FakeAdapter(script={"ask": [Event("text", {"text": "a", "message_id": "m"}), turn]}, app_rules=False)}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()

            async def slow(fake, turn_id):
                await asyncio.sleep(0.3)
                await turn(fake, turn_id)

            session._adapter_session._script["ask"] = [slow]
            await say(session, "ask")
            await say(session, "old")
            await until(lambda: session.state == "waiting")
            number = session.queue_number
            assert await refused(bridge, phone, "queued", **on(session), number=number, do="send") == "failed"
            assert await done(bridge, phone, "queued", **on(session), number=number, do="replace", parts=words("new"), cards=[]) == {}
            assert session.queued_blocks == [{"type": "text", "text": "new"}] and said_to(session) == ["ask"]

    run(test)


# ---- settings ----


def test_a_setting_is_changed_and_read_back(tmp_path, monkeypatch):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            mode = {"name": "mode", "from": "auto", "to": "plan"}
            assert await done(bridge, phone, "set", **on(session), **mode) == {"value": "plan"}
            assert session.options["mode"] == "plan"
            assert await done(bridge, phone, "set", **on(session), **{"name": "model", "from": "fake-1", "to": "fake-2"}) == {"value": "fake-2"}
            for wrong in ({"name": "mode", "from": "plan", "to": "everything"}, {"name": "effort", "from": "medium", "to": "max"}):
                assert await refused(bridge, phone, "set", **on(session), **wrong) == "not_offered", wrong
            monkeypatch.setattr("bridge.phone_acts.SETTLE_S", 0.2)

            async def deaf(*_args):
                pass

            monkeypatch.setattr(session._adapter_session, "set_option", deaf)
            assert await refused(bridge, phone, "set", **on(session), **{"name": "mode", "from": "plan", "to": "auto"}) == "failed"

            async def no(*_args):
                raise AdapterError("Not now.")

            monkeypatch.setattr(session._adapter_session, "set_option", no)
            assert await refused(bridge, phone, "set", **on(session), **{"name": "mode", "from": "plan", "to": "auto"}) == "failed"
            await session.stop()
            assert await refused(bridge, phone, "set", **on(session), **{"name": "mode", "from": "plan", "to": "auto"}) == "not_running"

    run(test)


def test_what_is_offered_is_for_this_model_and_for_a_running_chat(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat(model="fake-2")
            phone = await bridge.phone()
            options = bridge.manager.cached_options("fake")
            for option in options:
                if option["name"] == "effort":
                    option["choices_by_model"] = {"fake-2": [{"value": "low"}, {"value": "medium"}]}
                if option["name"] == "mode":
                    option["midsession"] = False
            bridge.manager._options_cache["fake"] = options
            assert await refused(bridge, phone, "set", **on(session), **{"name": "effort", "from": "medium", "to": "high"}) == "not_offered"
            assert await refused(bridge, phone, "set", **on(session), **{"name": "mode", "from": "auto", "to": "plan"}) == "not_offered"
            assert await refused(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": False, "to": True}) == "not_offered"
            assert await done(bridge, phone, "set", **on(session), **{"name": "effort", "from": "medium", "to": "low"}) == {"value": "low"}

    run(test)


def test_a_late_setting_does_not_undo_a_newer_one(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await session.set_option(session.incarnation, "mode", "plan")  # the desk was first
            assert await refused(bridge, phone, "set", **on(session), **{"name": "mode", "from": "auto", "to": "default"}) == "value_changed"
            assert await refused(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": True, "to": False}) == "value_changed"
            assert session.options["mode"] == "plan"

    run(test)


def agy() -> dict:
    return {"agy": FakeAdapter(name="agy")}


def test_ask_more_is_read_back_and_a_refused_half_is_undone(tmp_path, monkeypatch):
    async def test():
        async with Bridge(tmp_path, agy()) as bridge:
            session = await bridge.chat(mode="plan")
            phone = await bridge.phone()

            async def no(*_args):
                raise AdapterError("No.")

            with monkeypatch.context() as refusing:
                refusing.setattr(session, "set_approval", no)
                assert await refused(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": False, "to": True}) == "failed"
            assert (session.options["mode"], session.approval) == ("plan", "auto")
            assert await done(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": False, "to": True}) == {"value": True}
            assert (session.options["mode"], session.approval) == ("default", "ask")
            assert await done(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": True, "to": False}) == {"value": False}
            assert (session.options["mode"], session.approval) == ("default", "auto")
            await session.stop()
            assert await refused(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": False, "to": True}) == "not_running"
            assert session.approval == "auto"

    run(test)


def test_a_tool_without_a_pair_offers_no_ask_more(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"opencode": FakeAdapter(name="opencode")}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            for was in (None, False):
                code = await refused(bridge, phone, "set", **on(session), **{"name": "ask_more", "from": was, "to": True})
                assert code == ("not_offered" if was is None else "value_changed")

    run(test)


# ---- start ----


async def ready_to_start(bridge, tool: str = "fake"):
    """A saved folder, and the tool's choices as Bridge knows them."""
    where = bridge.tmp / "work"
    where.mkdir(exist_ok=True)
    await bridge.save(where)
    await bridge.manager.probe(tool)
    return where


def starting(where, **fields) -> dict:
    off = {"waiting": False, "finished": False}
    return {"folder": folder_id(where), "tool": "fake", "options": {}, "ask_more": None, "notify": off, "title": None, "parts": words("Look around.")} | fields


def test_a_chat_is_started(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = await ready_to_start(bridge)
            phone = await bridge.phone()
            # A field that `start` does not have is passed over, whatever it holds.
            result = await done(bridge, phone, "start", **starting(where, options={"model": "fake-2", "mode": "plan"}, title="Mine", chat={}))
            session = bridge.manager.get(result["chat"])
            await idle(session)
            assert session.folder == where and session.title == "Mine" and session.approval == "auto"
            assert session._adapter_session.opened_options == {"model": "fake-2", "effort": "medium", "mode": "plan"}
            assert said_to(session) == ["Look around."]
            assert next(r["data"]["origin"] for r in session.log.read() if r["kind"] == "user_message") == "operator"
            # What is not given is what `tools` shows for a new chat: here, what the last chat in this folder had.
            result = await done(bridge, phone, "start", **starting(where))
            again = bridge.manager.get(result["chat"])
            assert again._adapter_session.opened_options == {"model": "fake-2", "effort": "medium", "mode": "auto"}

    run(test)


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"folder": "PATH"}, "not_here"),
        ({"folder": "0" * 16}, "not_here"),
        ({"tool": "nothing"}, "not_offered"),
        ({"options": {"model": "fake-3"}}, "not_offered"),
        ({"options": {"effort": "max"}}, "not_offered"),
        ({"options": {"mode": "bypassPermissions"}}, "not_offered"),
        ({"options": {"helper": "work"}}, "not_offered"),
        ({"options": {"tools": "Bash"}}, "not_offered"),
        ({"ask_more": True, "options": {"mode": "plan"}}, "does_not_fit"),
        ({"parts": [{"kind": "picture"}]}, "part_unknown"),
        ({"parts": words("  ")}, "does_not_fit"),  # a message was meant, unlike with no parts at all
    ],
)
def test_a_start_that_does_not_fit_starts_nothing(tmp_path, fields, code):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = await ready_to_start(bridge)
            phone = await bridge.phone()
            given = starting(where, **fields)
            if given["folder"] == "PATH":
                given["folder"] = str(where)
            assert await refused(bridge, phone, "start", **given) == code
            assert bridge.manager.sessions() == []

    run(test)


def test_a_folder_that_is_gone_or_not_saved_starts_nothing(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = await ready_to_start(bridge)
            phone = await bridge.phone()
            unsaved = tmp_path / "unsaved"
            unsaved.mkdir()
            assert await refused(bridge, phone, "start", **starting(where, folder=folder_id(unsaved))) == "not_here"
            where.rmdir()
            assert await refused(bridge, phone, "start", **starting(where)) == "not_here"
            assert bridge.manager.sessions() == []

    run(test)


def test_a_tool_without_a_pair_is_not_started_with_ask_more(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"opencode": FakeAdapter(name="opencode")}) as bridge:
            where = await ready_to_start(bridge, "opencode")
            phone = await bridge.phone()
            for ask_more in (True, False):
                assert await refused(bridge, phone, "start", **starting(where, tool="opencode", ask_more=ask_more)) == "not_offered"
            assert bridge.manager.sessions() == []

    run(test)


def test_a_chat_started_with_ask_more_asks_at_its_first_command(tmp_path):
    async def test():
        async with Bridge(tmp_path, agy()) as bridge:
            where = await ready_to_start(bridge, "agy")
            phone = await bridge.phone()
            result = await done(bridge, phone, "start", **starting(where, tool="agy", options={"mode": "plan"} | {"mode": "default"}, ask_more=True, parts=words("sandbox")))
            session = bridge.manager.get(result["chat"])
            await until(lambda: session.state == "waiting")
            assert session.approval == "ask" and session.options["mode"] == "default" and closed(session) == []

    run(test)


def test_a_chat_that_is_started_and_does_not_start_keeps_the_text(tmp_path):
    async def test():
        adapter = Broken()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            where = await ready_to_start(bridge)
            phone = await bridge.phone()
            adapter.broken = True
            assert await refused(bridge, phone, "start", **starting(where, parts=words("one") + words("two"))) == "failed"
            (session,) = bridge.manager.sessions()
            assert session.state == "failed" and box(bridge, session.session_id) == "one\ntwo"

    run(test)


def test_a_chat_is_started_without_a_message(tmp_path):
    async def test():
        async with Bridge(tmp_path, agy()) as bridge:
            where = await ready_to_start(bridge, "agy")
            phone = await bridge.phone()
            given = starting(where, tool="agy", ask_more=True, title="For later", notify={"waiting": True, "finished": True}, parts=[])
            result = await done(bridge, phone, "start", **given)
            assert set(result) == {"chat"}
            session = bridge.manager.get(result["chat"])
            assert session.state == "idle" and session.title == "For later" and session.approval == "ask"
            assert (session.notify_waiting, session.notify_finished) == (True, True)
            assert said_to(session) == [] and session.queued_blocks is None and box(bridge, session.session_id) == ""
            assert [p for p in phone.pushes if p["push"] == "notice"] == []  # nothing has finished
            # It goes on as any other chat does, also when it was stopped before anything was said.
            assert await done(bridge, phone, "stop", **on(session)) == {}
            assert await done(bridge, phone, "send", **on(session, parts=words("hello"), cards=[])) == {"queued": False}
            await idle(session)
            assert said_to(session) == ["hello"]

    run(test)


def test_a_chat_that_was_to_ask_more_and_did_not_start_asks_more_when_it_goes_on(tmp_path):
    async def test():
        adapter = Broken(name="agy")
        async with Bridge(tmp_path, {"agy": adapter}) as bridge:
            where = await ready_to_start(bridge, "agy")
            phone = await bridge.phone()
            adapter.broken = True
            assert await refused(bridge, phone, "start", **starting(where, tool="agy", ask_more=True)) == "failed"
            (session,) = bridge.manager.sessions()
            assert session.state == "failed" and session.approval == "ask"
            adapter.broken = False
            await done(bridge, phone, "send", **on(session, parts=words("sandbox"), cards=[]))
            await until(lambda: session.state == "waiting")
            assert session.approval == "ask" and closed(session) == []

    run(test)


def test_a_chat_without_a_message_that_does_not_start_leaves_no_text(tmp_path):
    async def test():
        adapter = Broken()
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            where = await ready_to_start(bridge)
            phone = await bridge.phone()
            adapter.broken = True
            said = await outcome(phone, await take(bridge, phone, "start", **starting(where, parts=[], notify={"waiting": True, "finished": False})))
            assert (said["state"], said["code"]) == ("refused", "failed") and "message" not in said["words"]
            (session,) = bridge.manager.sessions()
            assert session.state == "failed" and session.notify_waiting is True
            assert not (bridge.data / "unsent.json").exists()

    run(test)


# ---- helpers ----


def test_a_phones_words_start_a_helper_without_a_card(tmp_path):
    async def test():
        adapter = FakeAdapter(asks_helpers=True, helper_kinds=frozenset({"folder"}))
        async with Bridge(tmp_path, {"fake": adapter}) as bridge:
            runner, _port = await serve(bridge.app, bridge.hooks, port=0)
            try:
                session = await bridge.chat()
                phone = await bridge.phone()
                await done(bridge, phone, "send", **on(session, parts=words("ask fake-1: what is here?"), cards=[]))
                await until(lambda: any(r["kind"] in ("helper_call", "request_opened") for r in session.log.read()), 10)
                kinds = [r["kind"] for r in session.log.read()]
                assert "helper_call" in kinds and "request_opened" not in kinds
                await idle(session)
            finally:
                await runner.cleanup()

    run(test)
