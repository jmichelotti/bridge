import asyncio
from pathlib import Path

import pytest
from aiohttp import test_utils, web

from bridge.adapter import AdapterError, Capabilities, ToolServer
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.toolserver import add_tool_routes


def _text_block(text: str) -> list[dict]:
    return [{"type": "text", "text": text}]


def test_open_emits_options_and_commands(tmp_path):
    async def run():
        events: list[Event] = []

        async def emit(ev: Event) -> None:
            events.append(ev)

        adapter = FakeAdapter()
        session = await adapter.open(tmp_path, {}, None, emit)
        kinds = [e.kind for e in events]
        assert "options" in kinds
        assert "commands" in kinds
        cmds = next(e.data["commands"] for e in events if e.kind == "commands")
        assert cmds and all(not c["name"].startswith("/") for c in cmds)
        assert session.harness_session_id
        await session.close()

    asyncio.run(run())


def test_send_long_returns_before_turn_done(tmp_path):
    async def run():
        events: list[Event] = []
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "turn_done":
                done.set()

        adapter = FakeAdapter()
        session = await adapter.open(tmp_path, {}, None, emit)
        events.clear()

        await session.send(_text_block("long"), "t1")
        # Must return before the turn finishes
        assert not any(e.kind == "turn_done" for e in events)
        await session.interrupt()
        await asyncio.wait_for(done.wait(), timeout=2.0)
        turn_done = [e for e in events if e.kind == "turn_done"]
        assert len(turn_done) == 1
        assert turn_done[0].data["ended"] == "interrupted"
        await session.close()

    asyncio.run(run())


def test_canned_reply_ends_with_one_turn_done_after_usage(tmp_path):
    async def run():
        events: list[Event] = []
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "turn_done":
                done.set()

        adapter = FakeAdapter()
        session = await adapter.open(tmp_path, {}, None, emit)
        events.clear()

        await session.send(_text_block("hello world"), "t1")
        await asyncio.wait_for(done.wait(), timeout=2.0)

        kinds = [e.kind for e in events]
        assert kinds.count("turn_done") == 1
        assert "usage" in kinds
        assert kinds.index("usage") < kinds.index("turn_done")
        texts = [e.data["text"] for e in events if e.kind == "text"]
        assert "".join(texts) == "echo: hello world"
        assert all(e.turn_id == "t1" for e in events)
        await session.close()

    asyncio.run(run())


def test_perm_waits_for_answer_and_emits_no_request_closed(tmp_path):
    async def run():
        events: list[Event] = []
        opened = asyncio.Event()
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "request_opened":
                opened.set()
            elif ev.kind == "turn_done":
                done.set()

        adapter = FakeAdapter()
        session = await adapter.open(tmp_path, {}, None, emit)
        events.clear()

        await session.send(_text_block("perm"), "t1")
        await asyncio.wait_for(opened.wait(), timeout=2.0)
        await asyncio.sleep(0.05)

        assert not done.is_set()
        req = [e for e in events if e.kind == "request_opened"][0]
        assert req.data["kind"] == "permission"
        assert req.data["tool"]["command"] == "git push origin main"
        assert "input_hash" not in req.data

        await session.answer(req.data["request_id"], {"allow": True, "note": None})
        await asyncio.wait_for(done.wait(), timeout=2.0)

        assert not any(e.kind == "request_closed" for e in events)
        turn_done = [e for e in events if e.kind == "turn_done"]
        assert len(turn_done) == 1
        assert turn_done[0].data["ended"] == "normal"
        await session.close()

    asyncio.run(run())


def test_crash_emits_error_then_failed_and_later_send_raises(tmp_path):
    async def run():
        events: list[Event] = []
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "turn_done":
                done.set()

        adapter = FakeAdapter()
        session = await adapter.open(tmp_path, {}, None, emit)
        events.clear()

        await session.send(_text_block("crash"), "t1")
        await asyncio.wait_for(done.wait(), timeout=2.0)

        kinds = [e.kind for e in events]
        assert "error" in kinds
        assert "turn_done" in kinds
        assert kinds.index("error") < kinds.index("turn_done")
        assert events[kinds.index("turn_done")].data["ended"] == "failed"

        with pytest.raises(AdapterError):
            await session.send(_text_block("after crash"), "t2")
        await session.close()

    asyncio.run(run())


def test_capabilities_configurable():
    adapter = FakeAdapter(app_rules=False, deny_note=False)
    caps = adapter.capabilities()
    assert isinstance(caps, Capabilities)
    assert caps.app_rules is False
    assert caps.deny_note is False
    assert caps.images is True


def test_a_tool_of_bridges_by_its_name(tmp_path):
    """"tool <name> <json>" calls it as a model would, and shows the answer (ON-047)."""

    class Backend:
        calls: list[tuple] = []

        def check(self, chat_id, key):
            return (chat_id, key) == ("c1", "k1")

        def listed(self, chat_id):
            pass

        def tools(self, chat_id):
            return []

        async def call(self, chat_id, name, args, meta, say):
            self.calls.append((chat_id, name, args))
            return (f"{name} says yes.", False) if name == "two" else (f"There is no tool {name!r} here.", True)

    async def run():
        app = web.Application()
        add_tool_routes(app, Backend())
        events: list[Event] = []

        async def emit(ev: Event) -> None:
            events.append(ev)

        async def told(text: str) -> list[Event]:
            events.clear()
            await session.send(_text_block(text), "t1")
            for _ in range(400):
                if events and events[-1].kind == "turn_done":
                    return list(events)
                await asyncio.sleep(0.005)
            raise AssertionError(events)

        async with test_utils.TestServer(app) as server:
            tools = ToolServer(str(server.make_url("/tools/c1")), "k1", ("two",), lambda: True)
            session = await FakeAdapter().open(tmp_path, {}, None, emit, tool_server=tools)
            started, done, said, *_rest = await told('tool two {"to": [1, 2], "of": "a {b}"}')
            assert (started.kind, started.data["name"], started.data["input"]) == ("tool_started", "mcp__bridge__two", {"to": [1, 2], "of": "a {b}"})
            assert (done.data["status"], done.data["output"], said.data["text"]) == ("done", "two says yes.", "two says yes.")
            assert (await told("tool three"))[1].data["output"] == "There is no tool 'three' here."
            assert Backend.calls == [("c1", "two", {"to": [1, 2], "of": "a {b}"}), ("c1", "three", {})]
            await session.close()

    asyncio.run(run())
