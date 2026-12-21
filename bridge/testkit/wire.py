"""Bridge's own wire records, indexed by session ``seq`` and ``turn_id``.

The sandbox feeds every server-to-page WebSocket frame (JSON-decoded) into
``WireLog.feed``. Waits return at once if the record already arrived and
raise ``asyncio.TimeoutError`` otherwise.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Any, TypeVar

T = TypeVar("T")


def _text_of(data: dict[str, Any]) -> str:
    blocks = data.get("blocks") or []
    return "".join(
        str(b.get("text", ""))
        for b in blocks
        if isinstance(b, dict) and b.get("type") == "text"
    )


class WireLog:
    def __init__(self) -> None:
        self._records: dict[str, dict[int, dict[str, Any]]] = {}
        self._waiters: list[asyncio.Future[None]] = []

    def feed(self, frame: dict[str, Any]) -> None:
        if not isinstance(frame, dict) or frame.get("type") != "event":
            return
        session = frame.get("session")
        record = frame.get("record")
        if not isinstance(session, str) or not isinstance(record, dict):
            return
        seq = record.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            return
        by_seq = self._records.setdefault(session, {})
        if seq in by_seq:
            return
        by_seq[seq] = record
        waiters, self._waiters = self._waiters, []
        for fut in waiters:
            if not fut.done():
                fut.set_result(None)

    def snapshot(self) -> dict[str, int]:
        return {s: max(r) for s, r in self._records.items() if r}

    def records(self, session_id: str) -> list[dict[str, Any]]:
        by_seq = self._records.get(session_id, {})
        return [by_seq[k] for k in sorted(by_seq)]

    async def _wait(self, find: Callable[[], T | None], timeout: float) -> T:
        deadline = time.monotonic() + timeout
        while True:
            found = find()
            if found is not None:
                return found
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise asyncio.TimeoutError
            fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
            self._waiters.append(fut)
            try:
                await asyncio.wait_for(fut, remaining)
            finally:
                if fut in self._waiters:
                    self._waiters.remove(fut)

    def _first(self, kind: str, match: Callable[[dict[str, Any]], bool],
               sessions: list[str] | None = None) -> tuple[str, dict[str, Any]] | None:
        for session in sessions if sessions is not None else list(self._records):
            for rec in self.records(session):
                if rec.get("kind") == kind and match(rec):
                    return session, rec
        return None

    async def wait_user_message(
        self,
        text: str,
        since: dict[str, int],
        *,
        session_id: str | None = None,
        timeout: float = 10.0,
    ) -> tuple[str, str]:
        sessions = [session_id] if session_id is not None else None

        def find() -> tuple[str, str] | None:
            best: tuple[str, str] | None = None
            for session in sessions if sessions is not None else list(self._records):
                floor = since.get(session, 0)
                for rec in self.records(session):
                    if (
                        rec.get("kind") == "user_message"
                        and rec["seq"] > floor
                        and _text_of(rec.get("data") or {}) == text
                    ):
                        turn = rec.get("turn_id")
                        if turn is not None:
                            best = best or (session, turn)
                            break
                if best is not None:
                    return best
            return None

        return await self._wait(find, timeout)

    async def wait_turn_done(self, turn_id: str, *, timeout: float = 10.0) -> str:
        def find() -> str | None:
            hit = self._first("turn_done", lambda r: r.get("turn_id") == turn_id)
            return None if hit is None else str((hit[1].get("data") or {}).get("ended", "normal"))

        return await self._wait(find, timeout)

    async def wait_request(self, turn_id: str, *, timeout: float = 10.0) -> dict[str, Any]:
        def find() -> dict[str, Any] | None:
            hit = self._first("request_opened", lambda r: r.get("turn_id") == turn_id)
            return None if hit is None else dict(hit[1].get("data") or {})

        return await self._wait(find, timeout)
