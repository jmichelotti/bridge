from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from bridge.events import Event

Emit = Callable[[Event], Awaitable[None]]


@dataclass(frozen=True)
class Capabilities:
    images: bool
    deny_note: bool
    app_rules: bool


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
