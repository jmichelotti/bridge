"""Claude Code is started by its SDK, and what it starts still ends with the chat (ON-044)."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from bridge import system
from bridge.adapter import AdapterError
from bridge.adapters import claude as claude_mod
from bridge.adapters.claude import ClaudeAdapter

did: list[str] = []


class _Job:
    def program(self, path: str) -> str:
        did.append("program")
        return f"{path} (held)"

    def close(self) -> None:
        did.append("close")


class _Client:
    """Claude's client as far as opening a session needs it. `fails` names the step that goes wrong, `hangs` the one that takes for ever."""

    options: Any = None
    fails = hangs = ""

    def __init__(self, options: Any) -> None:
        type(self).options = options

    async def _step(self, name: str) -> None:
        did.append(name)
        if name == self.hangs:
            await asyncio.Event().wait()
        if name == self.fails:
            raise RuntimeError("no such luck")

    async def connect(self) -> None:
        await self._step("connect")

    async def get_server_info(self) -> dict[str, Any]:
        await self._step("info")
        return {"models": [], "commands": []}

    async def receive_messages(self):
        await asyncio.Event().wait()
        yield None

    async def disconnect(self) -> None:
        await self._step("disconnect")


@pytest.fixture(autouse=True)
def _stub(monkeypatch: pytest.MonkeyPatch) -> None:
    did.clear()
    monkeypatch.setattr(claude_mod, "ClaudeSDKClient", _Client)
    monkeypatch.setattr(system, "harness_job", _Job)
    monkeypatch.setattr(_Client, "options", None)


async def _open(folder: Path) -> Any:
    async def emit(_event: Any) -> None: ...

    return await ClaudeAdapter(cli_path="/fake/claude").open(folder, {}, None, emit)


def test_a_chat_is_started_held_and_takes_everything_along(tmp_path: Path) -> None:
    async def run() -> None:
        session = await _open(tmp_path)
        assert _Client.options.cli_path == "/fake/claude (held)"
        assert did == ["program", "connect", "info"]
        await session.close()
        await session.close()

    asyncio.run(run())
    assert did[3:] == ["disconnect", "close"]  # Claude Code saves its chat first


def test_without_a_job_nothing_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """On Windows Bridge's own job object holds it."""
    monkeypatch.setattr(system, "harness_job", lambda: None)

    async def run() -> None:
        await (await _open(tmp_path)).close()

    asyncio.run(run())
    assert _Client.options.cli_path == "/fake/claude" and did == ["connect", "info", "disconnect"]


@pytest.mark.parametrize(("step", "then"), [("connect", ["close"]), ("info", ["disconnect", "close"])])
def test_a_chat_that_does_not_open_leaves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, step: str, then: list[str]) -> None:
    monkeypatch.setattr(_Client, "fails", step)
    with pytest.raises(AdapterError, match="no such luck"):
        asyncio.run(_open(tmp_path))
    assert did[did.index(step) + 1 :] == then


def test_a_chat_given_up_while_it_opens_leaves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_Client, "hangs", "connect")

    async def run() -> None:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(_open(tmp_path), 0.05)

    asyncio.run(run())
    assert did == ["program", "connect", "close"]


def test_an_end_that_fails_still_ends_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        session = await _open(tmp_path)
        monkeypatch.setattr(_Client, "fails", "disconnect")
        await session.close()

    asyncio.run(run())
    assert did[-1] == "close"


def test_claude_that_cannot_be_held_does_not_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuses() -> None:
        raise OSError("Bridge cannot hold what this chat starts, so it did not start it: no bus")

    monkeypatch.setattr(system, "harness_job", refuses)
    with pytest.raises(AdapterError, match="^Bridge cannot hold what this chat starts, so it did not start it: no bus$"):
        asyncio.run(_open(tmp_path))
    assert _Client.options is None and did == []
