"""One Bridge for one data folder (ON-040).

Two of them write into the same chat logs. That happened on 2026-12-23: closing takes some
seconds, because every chat is stopped and its last record written, and the operator had started
Bridge again meanwhile.

The Bridge that runs holds a lock in its data folder from before it reads the chats until the last
one is closed. Whoever starts another one asks the Bridge that holds it. While it loads or closes
it says "wait", and the new start goes on trying. Once its window is there it says "coming": the
window comes to the front, and the new start goes away. A start that gets neither the lock nor an
answer ends with NoPlace and a sentence, and never goes on beside another Bridge. The system lets
go of the lock when the process ends, however it ends.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

from bridge import system

LOCK_NAME = "running.lock"
# Longer than starting or closing should ever take.
WAIT_S = 30.0
# However often the other one says "wait", a start does not wait longer than this.
WAIT_CAP_S = 300.0
_WAIT_FACTOR = 10.0
_POLL_S = 0.1
# The locked byte lies far behind the text, so that others can read who holds it.
_LOCKED_BYTE = 1 << 20


class NoPlace(Exception):
    """Bridge cannot take this data folder. Its text is a sentence for the operator."""


class Place:
    """The one place on a data folder. `held` tells whether this process has it."""

    def __init__(self, data_dir: Path, pid: int | None = None) -> None:
        self._path = Path(data_dir) / LOCK_NAME
        self._pid = os.getpid() if pid is None else pid
        self._file: BinaryIO | None = None
        self.waited = 0.0

    @property
    def held(self) -> bool:
        return self._file is not None

    def take(self, *, sign: bool = True) -> bool:
        """Raises OSError if the folder cannot be written; False if somebody else has the place. Without `sign` the file
        is left as it is: for who only looks whether the place is free."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT | system.LOCK_FLAGS, 0o666)
        file = os.fdopen(fd, "r+b", buffering=0)
        try:
            file.seek(_LOCKED_BYTE)
            if not system.lock(file.fileno()):
                file.close()
                return False
            if sign:
                file.seek(0)
                file.truncate()
                file.write(f"{self._pid}\n".encode("ascii"))
        except BaseException:
            file.close()
            raise
        self._file = file
        return True

    def holder(self) -> int:
        """The process that has the place, or had it last; 0 if that is not known."""
        try:
            return int(self._path.read_text(encoding="ascii"))
        except (OSError, ValueError):
            return 0

    def leave(self) -> None:
        file, self._file = self._file, None
        if file is None:
            return
        try:
            file.seek(_LOCKED_BYTE)
            system.unlock(file.fileno())
        except OSError:
            pass
        file.close()


def take_place(
    data_dir: Path,
    *,
    ask: Callable[[], str | None],
    pid: int | None = None,
    timeout: float = WAIT_S,
) -> Place | None:
    """The place on this data folder, or None if the other Bridge said that its window is coming.

    `ask()` rings the Bridge that holds the folder. "coming" means its window is shown; "wait"
    means it loads or closes, and the wait begins anew; None means nobody answered, and the start
    goes on trying until `timeout`. No answer for longer than `timeout`, or "wait" for longer than
    the upper bound, raises NoPlace. A folder whose lock file cannot be opened or locked raises
    NoPlace too. A returned Place is always held.
    """
    place = Place(data_dir, pid)
    started = time.monotonic()
    limit = max(0.0, timeout)
    deadline = started + limit
    cap = started + min(WAIT_CAP_S, limit * _WAIT_FACTOR)
    while True:
        try:
            if place.take():
                return place
        except OSError as exc:
            raise NoPlace(
                f"Bridge cannot use this folder: its lock file cannot be opened or locked ({exc}). Check the folder's permissions and start Bridge again."
            ) from exc
        if time.monotonic() >= cap:
            raise NoPlace(
                "Another Bridge is already open on this folder, but it did not close. Wait for it to finish, or end its process, and start Bridge again."
            )
        answer = ask()
        now = time.monotonic()
        if answer == "coming":
            return None
        if answer == "wait":
            deadline = min(cap, now + limit)
        if now >= deadline or now >= cap:
            raise NoPlace(
                "Another Bridge is already open on this folder, but it did not answer. Close it, or end its process, and start Bridge again."
            )
        time.sleep(_POLL_S)
        place.waited = time.monotonic() - started
