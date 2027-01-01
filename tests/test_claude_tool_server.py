"""Bridge's own tool server in a Claude chat (ON-039): passed at launch, checked, and called without a card."""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny

from bridge.adapter import ToolServer
from bridge.adapters import claude as claude_mod
from bridge.adapters.claude import ClaudeAdapter
from bridge.adapters.claude_map import MapState, map_message
from bridge.events import Event

URL = "http://127.0.0.1:5000/tools/c1"
KEY = "KEY-secret"
OURS = {"name": "bridge", "status": "connected", "config": {"type": "http", "url": URL}}


class StubClient:
    """Claude's client as far as opening a session needs it; `servers` is what the CLI says about its tool servers."""

    servers: list[dict[str, Any]] = [OURS]
    opened: list[Any] = []

    def __init__(self, options: Any) -> None:
        type(self).opened.append(options)

    async def connect(self) -> None: ...

    async def get_server_info(self) -> dict[str, Any]:
        return {"models": [], "commands": []}

    async def get_mcp_status(self) -> dict[str, Any]:
        return {"mcpServers": list(type(self).servers)}

    async def receive_messages(self):
        await asyncio.sleep(60)
        yield None

    async def disconnect(self) -> None: ...


@pytest.fixture(autouse=True)
def _stub(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(claude_mod, "ClaudeSDKClient", StubClient)
    monkeypatch.setattr(claude_mod, "TOOL_SERVER_POLL", 0.01)
    monkeypatch.setattr(claude_mod, "TOOL_SERVER_WAIT", 0.2)
    StubClient.opened, StubClient.servers = [], [OURS]


def _run(tmp_path: Path, body: Callable[[Any, list[Event]], Awaitable[None]], *, seen: Callable[[], bool] = lambda: True, server: bool = True) -> None:
    async def main() -> None:
        events: list[Event] = []

        async def emit(ev: Event) -> None:
            events.append(ev)

        kwargs = {"tool_server": ToolServer(URL, KEY, ("ask_helper", "helper_result"), seen)} if server else {}
        session = await ClaudeAdapter(cli_path="C:/fake/claude.exe").open(tmp_path, {}, None, emit, **kwargs)
        try:
            await body(session, events)
        finally:
            await session.close()

    asyncio.run(main())


async def _ask(session: Any, events: list[Event], tool: str) -> tuple[Any, list[Event]]:
    """The answer to one permission question; a card that comes up is denied."""
    before = len(events)
    asking = asyncio.create_task(session._can_use_tool(tool, {"task": "x"}, SimpleNamespace(tool_use_id=f"id-{tool}")))
    while not asking.done():
        await asyncio.sleep(0.005)
        for ev in events[before:]:
            if ev.kind == "request_opened":
                await session.answer(ev.data["request_id"], {"allow": False, "note": None})
    return asking.result(), [ev for ev in events[before:] if ev.kind == "request_opened"]


def test_server_is_passed(tmp_path):
    async def body(_session, _events): ...

    _run(tmp_path, body)
    opts = StubClient.opened[-1]
    assert opts.mcp_servers == {"bridge": {"type": "http", "url": URL, "headers": {"Authorization": f"Bearer {KEY}"}, "alwaysLoad": True}}
    assert opts.allowed_tools == []
    _run(tmp_path, body, server=False)
    assert StubClient.opened[-1].mcp_servers == {}


def test_the_key_is_not_in_a_repr():
    assert KEY not in repr(ToolServer(URL, KEY, ("ask_helper",), lambda: True))


def test_only_claude_asks_helpers():
    assert ClaudeAdapter().capabilities().asks_helpers is True


def test_own_tools_need_no_card(tmp_path):
    async def body(session, events):
        for tool in ("mcp__bridge__ask_helper", "mcp__bridge__helper_result"):
            answer, cards = await _ask(session, events, tool)
            assert isinstance(answer, PermissionResultAllow) and answer.updated_input == {"task": "x"} and cards == []
        for tool in ("mcp__bridge__other", "mcp__files__ask_helper", "ask_helper"):
            answer, cards = await _ask(session, events, tool)
            assert isinstance(answer, PermissionResultDeny) and len(cards) == 1
        assert [ev for ev in events if ev.kind == "error"] == []

    _run(tmp_path, body)


@pytest.mark.parametrize(
    ("servers", "seen"),
    [
        ([OURS, {"name": "bridge", "status": "connected"}], True),
        ([{"name": "bridge", "status": "failed", "error": "refused"}], True),
        ([{"name": "bridge", "status": "disabled"}], True),
        ([OURS], False),
        ([], True),
        ([{**OURS, "config": {"type": "http", "url": "http://127.0.0.1:9/else"}}], True),
    ],
    ids=["two", "failed", "disabled", "never-asked-for-its-tools", "missing", "another-address"],
)
def test_not_ours(tmp_path, servers, seen):
    StubClient.servers = servers

    async def body(session, events):
        for _ in range(2):
            answer, cards = await _ask(session, events, "mcp__bridge__ask_helper")
            assert isinstance(answer, PermissionResultDeny) and len(cards) == 1
        [error] = [ev for ev in events if ev.kind == "error"]
        assert error.data["message"].startswith("Helpers are off in this chat: ")
        assert KEY not in error.data["message"]

    _run(tmp_path, body, seen=lambda: seen)


def test_without_a_server_its_tools_are_just_tools(tmp_path):
    async def body(session, events):
        await asyncio.sleep(0.05)
        _answer, cards = await _ask(session, events, "mcp__bridge__ask_helper")
        assert len(cards) == 1 and [ev for ev in events if ev.kind == "error"] == []

    _run(tmp_path, body, server=False)


def test_first_turn_waits_for_the_check(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_mod, "TOOL_SERVER_WAIT", 30.0)
    StubClient.servers = [{"name": "bridge", "status": "pending"}]
    polled = asyncio.Event()
    original = StubClient.get_mcp_status

    async def status(self):
        result = await original(self)
        if StubClient.servers == [{"name": "bridge", "status": "pending"}]:
            polled.set()
        return result

    monkeypatch.setattr(StubClient, "get_mcp_status", status)

    async def body(session, events):
        asking = asyncio.create_task(session._can_use_tool("mcp__bridge__ask_helper", {}, SimpleNamespace(tool_use_id="t1")))
        await asyncio.wait_for(polled.wait(), 15)
        assert not asking.done() and [ev for ev in events if ev.kind == "request_opened"] == []
        StubClient.servers = [OURS]
        assert isinstance(await asyncio.wait_for(asking, 15), PermissionResultAllow)

    _run(tmp_path, body)


def test_closing_ends_the_check(tmp_path):
    StubClient.servers = [{"name": "bridge", "status": "pending"}]

    async def body(session, events):
        await session.close()
        await asyncio.sleep(0.3)
        assert [ev for ev in events if ev.kind == "error"] == []

    _run(tmp_path, body)


@pytest.mark.parametrize(
    ("tool", "given", "title"),
    [
        ("ask_helper", {"model": "GLM 5.3", "task": "x"}, "Ask GLM 5.3"),
        ("ask_helper", {"task": "x"}, "Ask a model"),
        ("helper_result", {}, "Wait for the answer"),
        ("give_work", {"model": "DeepSeek V4.1 Flash", "task": "x"}, "Give work to DeepSeek V4.1 Flash"),
        ("give_work", {"task": "x", "helper": "ab12"}, "Give work to a helper"),
        ("use_for_this_chat", {"model": "DeepSeek V4.1 Flash"}, "Let DeepSeek V4.1 Flash do the coding work"),
        ("use_for_this_chat", {"off": True}, "End the arrangement"),
    ],
)
def test_tool_step_title(tool, given, title):
    message = {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": f"mcp__bridge__{tool}", "input": given}]}}
    [started] = [ev for ev in map_message(message, "turn-1", MapState()) if ev.kind == "tool_started"]
    assert (started.data["name"], started.data["title"], started.data["input"]) == ("Helper", title, given)


@pytest.mark.parametrize(
    ("tool", "given", "title"),
    [
        ("look_at_tasks", {}, "Look at the tasks"),
        ("look_at_tasks", {"place": "Website"}, "Look at the tasks in Website"),
        ("look_at_tasks", {"place": "All"}, "Look at all tasks"),
        ("look_at_tasks", {"tasks": ["198"]}, "Read task 198"),
        ("look_at_tasks", {"tasks": ["198", 209]}, "Read tasks 198, 209"),
        ("look_at_computer", {}, "Look at the computer"),
        ("note_tasks", {"next": [{"task": "198"}]}, "Put the tasks in order"),
        ("offer_sorting", {"folders": []}, "Offer to sort tasks"),
        ("offer_chat", {"tasks": ["198"], "model": "Opus 5.6"}, "Offer a chat with Opus 5.6"),
        ("offer_chat", {"tasks": "what?", "model": None}, "Offer a chat"),
    ],
)
def test_title_of_a_step_of_the_triage(tool, given, title):
    """These are tools of Bridge's too, and none of them asks a model."""
    message = {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "id": "t1", "name": f"mcp__bridge__{tool}", "input": given}]}}
    [started] = [ev for ev in map_message(message, "turn-1", MapState()) if ev.kind == "tool_started"]
    assert (started.data["name"], started.data["title"], started.data["input"]) == ("Triage", title, given)
