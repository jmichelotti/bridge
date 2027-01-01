from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from bridge.events import Event

Emit = Callable[[Event], Awaitable[None]]


@dataclass(frozen=True)
class Capabilities:
    images: bool
    deny_note: bool
    app_rules: bool
    helper_kinds: frozenset[str] = frozenset()  # what a helper on this harness can be held to: "folder", "web"
    asks_helpers: bool = False
    plain_only: bool = False  # with app_rules: they judge only requests its adapter marks as `plain_command`, not all it asks
    triage: bool = False  # takes a per-session server for a trusted triage blueprint


@dataclass(frozen=True)
class ToolServer:
    """Bridge's own tool server, as one session is given it (ON-039)."""

    url: str
    key: str = field(repr=False)
    tools: tuple[str, ...]
    seen: Callable[[], bool]  # whether its tools were asked for with this key

    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}

    def acp(self) -> dict[str, Any]:
        return {"type": "http", "name": "bridge", "url": self.url,
                "headers": [{"name": k, "value": v} for k, v in self.headers().items()]}


@dataclass(frozen=True)
class SessionInfo:
    harness_session_id: str
    title: str
    updated: float


class AdapterError(Exception):
    """Raised when an adapter hand-off fails or the session has died."""


class AdapterSession(Protocol):
    harness_session_id: str

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None: ...
    async def answer(self, request_id: str, answer: dict[str, Any]) -> None: ...
    async def interrupt(self) -> None: ...
    async def set_option(self, name: str, value: str) -> None: ...
    async def close(self) -> None: ...


# `open` also gets `tool_server: ToolServer` when Bridge supplies helper or triage tools.
# An adapter may also have `about: about_tools.About`, what the tool is, and `ready() -> tuple[str, str | None]`, whether it
# can be used now and a sentence, cheap and without waiting.
class Adapter(Protocol):
    name: str

    def capabilities(self) -> Capabilities: ...
    async def list_sessions(self, folder: Path) -> list[SessionInfo]: ...
    async def open(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
    ) -> AdapterSession: ...
