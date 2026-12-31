from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

from bridge.events import Event, to_record


# How much of the end of a log is looked at when it is opened.
END_BYTES = 64 * 1024


class GapError(Exception):
    """Raised when a subscriber requests a sequence number past the log's end."""


def _record(raw: bytes) -> dict[str, Any] | None:
    try:
        rec = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    return rec if isinstance(rec, dict) and isinstance(rec.get("seq"), int) else None


class EventLog:
    """One chat's records, a line each.

    Bridge opens every log when it starts, so opening one looks only at its end (ON-043). All of it is
    looked at when it is read or written for the first time: from a line that is no record on, the file
    is cut off. Damage is found at once where a crash leaves it, which is at the end.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._last_seq = 0
        self._subscribers: set[asyncio.Queue[dict[str, Any] | None]] = set()
        self._checked = not self.path.exists()
        if not self._checked and not self._end_is_whole():
            self._check()

    def _from_end(self) -> Iterator[bytes]:
        """The lines from the last to the first, without their ends. What follows the last line end comes first."""
        with self.path.open("rb") as f:
            at = f.seek(0, 2)
            size = END_BYTES
            rest = b""
            while at > 0:
                size = min(size, at)
                at = f.seek(at - size)
                first, *lines = (f.read(size) + rest).split(b"\n")
                yield from reversed(lines)
                rest = first  # it may begin further up
                size *= 2  # or a very long line would be put together from thousands of pieces
            yield rest

    def _end_is_whole(self) -> bool:
        """Take the last number from the end of the file, if the records there follow one another."""
        lines = self._from_end()
        if next(lines):
            return False  # the last line has no end
        seen = 0
        following: int | None = None
        for raw in lines:
            rec = _record(raw)
            if rec is None or following not in (None, rec["seq"] + 1):
                return False
            if following is None:
                self._last_seq = rec["seq"]
            following = rec["seq"]
            seen += len(raw)
            if seen >= END_BYTES // 2:  # so that one block is enough, unless the lines are very long
                return True
        return following is not None

    def _check(self, from_seq: int | None = None) -> list[dict[str, Any]]:
        """Look at the whole file, cut off what is no record, and give the records from ``from_seq`` on."""
        self._checked = True
        records: list[dict[str, Any]] = []
        if not self.path.exists():
            return records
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
                rec = _record(raw)
                if rec is None:
                    needs_truncate = True
                    break
                if from_seq is not None and rec["seq"] >= from_seq:
                    records.append(rec)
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
        return records

    @property
    def last_seq(self) -> int:
        return self._last_seq

    def append(self, event: Event) -> dict[str, Any]:
        if not self._checked:
            self._check()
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

    def ends(self, *wanted: Callable[[dict[str, Any]], bool]) -> list[dict[str, Any]]:
        """The first record, and the last ones back to where each of ``wanted`` was met; all, if one never is."""
        if not self._last_seq:
            return []
        missing = list(wanted)
        last: list[dict[str, Any]] = []
        for raw in self._from_end():
            if not raw.strip():
                continue
            rec = _record(raw)
            if rec is None:
                return self.read()
            last.append(rec)
            missing = [is_it for is_it in missing if not is_it(rec)]
            if not missing:
                break
        with self.path.open("rb") as f:
            first = _record(f.readline())
        if first is None:
            return self.read()
        if first["seq"] != last[-1]["seq"]:
            last.append(first)
        return last[::-1]

    def back(self) -> Iterator[dict[str, Any]]:
        """The records from the last to the first, read as far as they are taken. What is no record is passed over."""
        if not self.path.exists():
            return
        for raw in self._from_end():
            rec = _record(raw)
            if rec is not None:
                yield rec

    def read(self, from_seq: int = 1) -> list[dict[str, Any]]:
        if not self._checked:
            return self._check(from_seq)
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
        backlog = self.read(from_seq)  # first, as it may find that the log ends earlier
        if from_seq < 1 or from_seq > self._last_seq + 1:
            raise GapError(
                f"Requested seq {from_seq} is outside available range 1..{self._last_seq + 1}"
            )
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
