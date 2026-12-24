"""The deck's list with real sessions behind it (ON-039): what Bridge itself writes into a chat's log, not what a stand-in thinks it writes."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from bridge.adapter import AdapterError
from bridge.adapters.claude_map import MapState, map_message
from bridge.events import Event
from bridge.manager import Manager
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


class World:
    def __init__(self, tmp_path: Path) -> None:
        _app, self.manager, _ledger, hooks, _data = _setup(tmp_path)
        self.feed = hooks.deck.feed
        self.folder = tmp_path / "work"
        self.folder.mkdir()
        self.manager.adapters["fake"]._script = {"two": [_two_cards], "status": [_allowed_by_the_rules], "workers": [_workers], "refused": [_refused]}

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
