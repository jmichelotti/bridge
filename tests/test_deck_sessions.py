"""The deck's list with real sessions behind it (ON-039): what Bridge itself writes into a chat's log, not what a stand-in thinks it writes."""
from __future__ import annotations

import asyncio
import json
import subprocess
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from bridge.adapter import AdapterError
from bridge.adapters.claude_map import MapState, map_message
from bridge.events import Event
from bridge.manager import Manager
from bridge.server import DESK
from bridge.session import Session
from tests.test_server import _setup

DRIVER = "python ~/.claude/skills/round-table/rt-codex.py --thread 2026-12-23-x --stage 02 --role review --model gpt-6.3-astra --task-file t.md"


def _command(number: str, command: str) -> dict[str, Any]:
    tool = {"name": "Bash", "shape": "command", "command": command, "raw": {"command": command}}
    return {"request_id": number, "kind": "permission", "answer_by": "request", "tool": tool, "outside_sandbox": False}


async def _two_cards(fake: Any, turn_id: str) -> list[Event]:
    first = asyncio.create_task(fake._ask_and_wait(turn_id, _command("one", "git push origin main")))
    await asyncio.sleep(0.01)
    await asyncio.gather(first, fake._ask_and_wait(turn_id, _command("two", "git push --force")))
    return [Event("turn_done", {"ended": "normal"})]


async def _allowed_by_the_rules(fake: Any, turn_id: str) -> list[Event]:
    await fake._ask_and_wait(turn_id, _command("status", "git status"))
    return [Event("turn_done", {"ended": "normal"})]


async def _workers(fake: Any, turn_id: str) -> list[Event]:
    """A subagent and a reviewer in the background, and the turn ends."""
    steps = [("a1", "Agent", {"description": "Count the files"}, "other"), ("r1", "Bash", {"command": DRIVER}, "command")]
    for number, name, given, shape in steps:
        await fake._emit(Event("tool_started", {"tool_id": number, "name": name, "title": name, "shape": shape, "input": given}, turn_id=turn_id))
        what = "agent" if name == "Agent" else "command"
        await fake._emit(Event("task_started", {"task_id": f"k-{number}", "tool_id": number, "what": what, "description": "", "background": True, "command": given.get("command", "")}, turn_id=turn_id))
        await fake._emit(Event("tool_updated", {"tool_id": number, "status": "done", "output": "started"}, turn_id=turn_id))
    return [Event("turn_done", {"ended": "normal"})]


async def _refused(_fake: Any, _turn_id: str) -> list[Event]:
    return [Event("error", {"message": "Your plan is used up."}), Event("turn_done", {"ended": "interrupted"})]


async def _until_told(fake: Any, _turn_id: str) -> list[Event]:
    fake.over = asyncio.Event()
    await fake.over.wait()
    return [Event("turn_done", {"ended": "normal"})]


class World:
    def __init__(self, tmp_path: Path) -> None:
        app, self.manager, _ledger, hooks, _data = _setup(tmp_path)
        self.desk = app[DESK]
        self.feed = hooks.deck.feed
        self.folder = tmp_path / "work"
        self.folder.mkdir()
        self.manager.adapters["fake"]._script = {"two": [_two_cards], "status": [_allowed_by_the_rules], "workers": [_workers], "refused": [_refused], "hold": [_until_told]}

    async def chat(self, **given: Any) -> Session:
        return await self.manager.create(self.folder, "fake", {}, **given)

    async def say(self, chat: Session, text: str, until: str = "idle", origin: str = "operator") -> None:
        await chat.send(chat.incarnation, [{"type": "text", "text": text}], origin=origin)
        async with asyncio.timeout(5):
            while chat.state != until:
                await asyncio.sleep(0.005)

    def agents(self) -> dict[str, dict[str, Any]]:
        self.feed.take_changes()
        return {a["id"]: a for a in self.feed.snapshot()["agents"]}

    def one(self, chat: Session) -> tuple[str, str]:
        agent = self.agents()[f"s:{chat.session_id}"]
        return agent["state"], agent["doing"]

    def messages(self) -> list[str]:
        self.feed.take_changes()
        return [f"{m['kind']}: {m['text']}" for m in self.feed.snapshot()["messages"]]


def run(tmp_path: Path, body: Callable[[World], Awaitable[None]]) -> None:
    async def main() -> None:
        w = World(tmp_path)
        try:
            await body(w)
        finally:
            await w.manager.stop_all()

    asyncio.run(main())


def test_cards(tmp_path):
    async def body(w: World) -> None:
        a = await w.chat()
        await w.say(a, "status")
        assert w.messages() == [] and w.one(a)[0] == "done"  # the operator's rules allow it, so nobody was asked
        await w.say(a, "two", until="waiting")
        async with asyncio.timeout(5):
            while len(a._requests.open_requests()) < 2:
                await asyncio.sleep(0.005)
        assert w.one(a) == ("needs_you", "Wants to run: git push origin main (and 1 more)")
        cards = {r.request_id: r for r in a._requests.open_requests()}
        await a.answer(a.incarnation, "two", cards["two"].input_hash, {"allow": False, "note": None})
        assert w.one(a) == ("needs_you", "Wants to run: git push origin main")
        await a.answer(a.incarnation, "one", cards["one"].input_hash, {"allow": True, "note": None})
        assert w.messages() == ["ask: Wants to run: git push origin main", "ask: Wants to run: git push --force", "answer: Denied", "answer: Allowed"]

        helper = await w.chat(helper={"question": "q", "kind": "folder", "lead": a.session_id, "open": True, "label": "GLM 5.3"}, relation="helper")
        await w.say(helper, "perm", origin="lead")
        assert len(w.messages()) == 4  # Bridge refused it, and nobody was asked

    run(tmp_path, body)


def test_turns_that_do_not_come_to_their_end(tmp_path):
    async def body(w: World) -> None:
        a = await w.chat()
        assert w.one(a) == ("new", "Nothing sent yet")
        await w.say(a, "refused")
        assert w.one(a) == ("failed", "Your plan is used up.")
        await w.say(a, "hi")
        assert w.one(a)[0] == "done"

        await w.say(a, "long", until="working")
        await a.stop()
        assert w.agents() == {}
        await w.manager.resume(a.session_id)
        assert w.one(a) == ("stopped", "Stopped early")

        async def gone(_blocks: Any, _turn_id: str) -> None:
            raise AdapterError("The connection is gone.")

        a._adapter_session.send = gone
        await w.say(a, "hi")
        assert w.one(a) == ("failed", "The connection is gone.")
        await a.stop()
        await w.manager.resume(a.session_id)
        await w.say(a, "crash", until="failed")
        assert w.one(a)[0] == "failed"

    run(tmp_path, body)


def test_bridge_was_closed_in_the_middle_of_a_turn(tmp_path):
    async def body(w: World) -> None:
        a = await w.chat()
        await w.say(a, "long", until="working")
        await w.manager.stop_all()
        again = World.__new__(World)
        _app, again.manager, _ledger, hooks, _data = _setup_again(tmp_path)
        again.feed, again.folder = hooks.deck.feed, w.folder
        await again.manager.recover_after_restart()
        assert again.agents() == {}
        await again.manager.resume(a.session_id)
        assert again.one(again.manager.get(a.session_id)) == ("stopped", "Stopped early")
        await again.manager.stop_all()

    run(tmp_path, body)


def _setup_again(tmp_path: Path) -> tuple[Any, Manager, Any, Any, Path]:
    (tmp_path / "gui" / "index.html").unlink()
    (tmp_path / "gui").rmdir()
    return _setup(tmp_path)


def test_a_worker_on_the_deck(tmp_path):
    """Two pieces of work for the same helper. Looked at after every record and every change of a state."""

    async def body(w: World) -> None:
        subprocess.run(["git", "init", "-q", str(w.folder)], check=True)
        fake = w.manager.adapters["fake"]
        fake._caps = replace(fake._caps, helper_kinds=frozenset({"folder", "work"}), asks_helpers=True)
        lead = await w.chat()
        me = f"s:{lead.session_id}"
        moments: list[tuple[Any, ...]] = []

        def look() -> None:
            agents = w.agents()
            if me not in agents:
                return  # Bridge is closing
            helper = next((a for a in agents.values() if a["kind"] == "helper"), None)
            moments.append((lead.state, lead.work_out, *(agents[me][k] for k in ("state", "doing", "fresh")), helper and (helper["state"], helper["doing"])))

        for name in ("on_record", "on_change"):

            def also(*args: Any, told: Any = getattr(w.feed, name)) -> None:
                told(*args)
                look()

            setattr(w.feed, name, also)

        async def give(**more: Any) -> None:
            await w.say(lead, "hold", until="working")
            text, is_error = await w.desk.call(lead.session_id, "give_work", {"task": "Do it slowly.", "check": "pytest -q", **more}, {}, lambda _line: None)
            assert not is_error, text
            lead._adapter_session.over.set()

        async def finished(n: int) -> None:
            async with asyncio.timeout(10):
                while len([r for r in lead.log.read() if r["kind"] == "user_message" and r["data"]["origin"] == "report"]) < n or lead.state != "idle":
                    if hasattr(fake.opened[-1], "release"):
                        fake.opened[-1].release.set()
                    await asyncio.sleep(0.01)

        await w.say(lead, "Use fake-1 for this.")
        await give(model="fake-1")
        await finished(1)
        assert w.one(lead)[0] == "done" and w.agents()[me]["fresh"] is True
        await give(helper=[r for r in lead.log.read() if r["kind"] == "helper_call"][0]["data"]["question"])
        await finished(2)

        out = [m for m in moments if m[0] == "idle" and m[1]]  # the chat has nothing to do, and work is out
        assert out and {m[2:5] for m in out} == {("waiting", "Waiting for fake-1", False)}
        while_out = [m[5] for m in moments if m[1] and m[5] is not None]
        assert {state for state, _doing in while_out} == {"working"}, while_out
        doing = {d for _s, d in while_out}
        assert {"Starting", "Between two steps", "Editing worked.txt", "Running: pytest -q", "Writing"} <= doing and not any("Done" in d or "Nothing" in d for d in doing)
        [helper] = [a for a in w.agents().values() if a["kind"] == "helper"]
        assert (helper["state"], helper["doing"]) == ("done", "Report sent") and w.one(lead) == ("done", "Done. Waiting for your next message") and w.agents()[me]["fresh"]
        w.feed.take_changes()
        kinds = [(m["kind"], m["from"], m["to"]) for m in w.feed.snapshot()["messages"]]
        assert kinds == [("handover", me, helper["id"]), ("report", helper["id"], me)] * 2

    run(tmp_path, body)


def test_a_review_on_the_deck(tmp_path):
    async def body(w: World) -> None:
        subprocess.run(["git", "init", "-q", str(w.folder)], check=True)
        fake = w.manager.adapters["fake"]
        fake._caps = replace(fake._caps, helper_kinds=frozenset({"folder", "work"}), asks_helpers=True)
        lead = await w.chat()
        await w.say(lead, "Use fake-1 for this and have fake-2 review it.")
        await w.say(lead, "long", until="working")
        given = {"task": "Write 30 lines. The review waits.", "model": "fake-1", "reviewer": "fake-2", "check": "pytest -q"}
        text, is_error = await w.desk.call(lead.session_id, "give_work", given, {}, lambda _line: None)
        assert not is_error, text
        await lead.interrupt(lead.incarnation)

        def reading() -> bool:
            return any(a["doing"] == "Reading worked.txt" for a in w.agents().values())

        async with asyncio.timeout(10):
            while not reading():
                await asyncio.sleep(0.01)
        agents = {a["id"]: a for a in w.agents().values()}
        [reviewer] = [a for a in agents.values() if a["doing"] == "Reading worked.txt"]
        [worker] = [a for a in agents.values() if a["kind"] == "helper" and a is not reviewer]
        me = f"s:{lead.session_id}"
        assert (reviewer["kind"], reviewer["model"], reviewer["state"], reviewer["of"]) == ("helper", "fake-2", "working", me)
        assert (worker["model"], worker["state"], worker["doing"], worker["of"]) == ("fake-1", "waiting", "Waiting for fake-2", me)
        assert (agents[me]["state"], agents[me]["doing"], agents[me]["fresh"]) == ("waiting", "Waiting for fake-1", False)

        fake.opened[-1].release.set()
        async with asyncio.timeout(10):
            while lead.work_out:
                await asyncio.sleep(0.01)
        w.feed.take_changes()
        said = [(m["kind"], m["from"], m["to"], m["from_name"], m["to_name"], m["text"]) for m in w.feed.snapshot()["messages"]]
        assert ("handover", worker["id"], reviewer["id"], "fake-1", "fake-2", "Review these changes") in said
        assert ("report", reviewer["id"], worker["id"], "fake-2", "fake-1", "1. worked.txt, line 1: it does not say when.") in said
        assert [s[:3] for s in said if s[0] in ("handover", "report")] == [("handover", me, worker["id"]), ("handover", worker["id"], reviewer["id"]), ("report", reviewer["id"], worker["id"]), ("report", worker["id"], me)]
        assert w.agents()[reviewer["id"]]["doing"] == "Report sent"

    run(tmp_path, body)


def test_stop_and_resume_leave_nobody_behind(tmp_path):
    async def body(w: World) -> None:
        a = await w.chat()
        await w.say(a, "workers")  # no window shows the deck
        await a.stop()
        await w.manager.resume(a.session_id)
        assert list(w.agents()) == [f"s:{a.session_id}"]
        assert w.one(a)[0] == "done"
        await w.say(a, "workers")
        assert w.one(a) == ("waiting", "Waiting for 2 tasks") and sorted(x["kind"] for x in w.agents().values()) == ["chat", "reviewer", "subagent"]
        await w.manager.delete_session(a.session_id)
        assert w.agents() == {} and w.messages() == []

    run(tmp_path, body)


def test_a_command_claude_code_moved_to_the_background(tmp_path):
    """From the recorded messages of Claude Code 2.1.356, through its adapter's mapping and a real session."""
    lines = [json.loads(line) for line in (Path(__file__).parent / "fixtures" / "claude" / "moved_to_background.jsonl").read_text(encoding="utf-8").splitlines()]
    tool_id = lines[0]["tool_use_id"]

    async def body(w: World) -> None:
        a = await w.chat()
        await w.say(a, "long", until="working")
        state = MapState()
        state.tool_inputs[tool_id] = {"command": "ping -n 14 127.0.0.1"}
        turn = a.turn_id

        async def tell(message: dict[str, Any]) -> None:
            for event in map_message(message, turn, state):
                await a._on_adapter_event(event)

        moved = next(n for n, line in enumerate(lines) if (line.get("patch") or {}).get("is_backgrounded"))
        for line in lines[: moved + 1]:
            await tell(line)
        await a._on_adapter_event(Event("turn_done", {"ended": "normal"}, turn_id=turn))
        assert w.one(a) == ("waiting", "Waiting for a command")
        for line in lines[moved + 1 :]:
            await tell(line)
        assert w.one(a)[0] == "done" and a.background == {}

    run(tmp_path, body)
