from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from bridge.events import Event, to_record


class GapError(Exception):
    """Raised when a subscriber requests a sequence number past the log's end."""


class EventLog:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._last_seq = 0
        self._subscribers: set[asyncio.Queue[dict[str, Any] | None]] = set()
        self._recover()

    def _recover(self) -> None:
        if not self.path.exists():
            return
        valid_end = 0
        last_seq = 0
        needs_truncate = False
        needs_newline = False
        with self.path.open("rb") as f:
            while True:
                raw = f.readline()
                if not raw:
                    break
                if not raw.strip():
                    valid_end = f.tell()
                    continue
                try:
                    rec = json.loads(raw.decode("utf-8"))
                    if not isinstance(rec, dict) or not isinstance(rec.get("seq"), int):
                        raise ValueError("invalid record")
                except Exception:
                    needs_truncate = True
                    break
                last_seq = rec["seq"]
                valid_end = f.tell()
                needs_newline = not raw.endswith(b"\n")

        if needs_truncate:
            with self.path.open("r+b") as f:
                f.truncate(valid_end)
                if valid_end > 0:
                    f.seek(valid_end - 1)
                    if f.read(1) != b"\n":
                        f.seek(valid_end)
                        f.write(b"\n")
                f.flush()
        elif needs_newline:
            with self.path.open("ab") as f:
                f.write(b"\n")
                f.flush()

        self._last_seq = last_seq

    @property
    def last_seq(self) -> int:
        return self._last_seq

    def append(self, event: Event) -> dict[str, Any]:
        next_seq = self._last_seq + 1
        record = to_record(event, next_seq, time.time())
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self.path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(line)
            f.flush()
        self._last_seq = next_seq
        for queue in list(self._subscribers):
            queue.put_nowait(record)
        return record

    def read(self, from_seq: int = 1) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    break
                if isinstance(rec, dict) and isinstance(rec.get("seq"), int):
                    if rec["seq"] >= from_seq:
                        records.append(rec)
        return records

    def close_subscribers(self) -> None:
        for queue in list(self._subscribers):
            queue.put_nowait(None)

    def subscribe(self, from_seq: int) -> AsyncIterator[dict[str, Any]]:
        if from_seq < 1 or from_seq > self._last_seq + 1:
            raise GapError(
                f"Requested seq {from_seq} is outside available range 1..{self._last_seq + 1}"
            )
        backlog = self.read(from_seq)
        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._subscribers.add(queue)
        backlog_last = backlog[-1]["seq"] if backlog else from_seq - 1

        async def _stream() -> AsyncIterator[dict[str, Any]]:
            try:
                for rec in backlog:
                    yield rec
                while True:
                    rec = await queue.get()
                    if rec is None:
                        break
                    if rec["seq"] > backlog_last:
                        yield rec
            finally:
                self._subscribers.discard(queue)

        return _stream()
