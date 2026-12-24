"""One Bridge for one data folder (ON-040).

Two of them write into the same chat logs. That happened on 2026-12-23: closing takes some
seconds, because every chat is stopped and its last record written, and the operator had started
Bridge again meanwhile.

The Bridge that runs holds a lock in its data folder from before it reads the chats until the last
one is closed. Whoever starts another one gets the window of the first. If that has no window,
because it is closing or not there yet, the new one waits. Windows lets go of the lock when the
process ends, however it ends.
"""

from __future__ import annotations

import msvcrt
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO

LOCK_NAME = "running.lock"
# Longer than starting or closing should ever take; after that a start goes on rather than never.
WAIT_S = 30.0
_POLL_S = 0.1
# The locked byte lies far behind the text, so that others can read who holds it.
_LOCKED_BYTE = 1 << 20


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

    def take(self) -> bool:
        """Raises OSError if the folder cannot be written; False if somebody else has the place."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_CREAT | os.O_BINARY | os.O_NOINHERIT)
        file = os.fdopen(fd, "r+b", buffering=0)
        file.seek(_LOCKED_BYTE)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            file.close()
            return False
        file.seek(0)
        file.truncate()
        file.write(f"{self._pid}\n".encode("ascii"))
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
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        file.close()


def take_place(
    data_dir: Path,
    *,
    show: Callable[[int], bool],
    pid: int | None = None,
    timeout: float = WAIT_S,
) -> Place | None:
    """The place on this data folder, or None if another Bridge is open there and `show(its pid)`
    has brought its window to the front. After `timeout` seconds with a holder that neither shows
    a window nor ends, the start goes on without the place."""
    place = Place(data_dir, pid)
    started = since = time.monotonic()
    holder = None
    while True:
        try:
            if place.take():
                return place
        except OSError:
            return place  # without the lock everything works as it did before there was one
        now = place.holder()
        if now != holder:
            holder, since = now, time.monotonic()  # another one was faster: its window is coming
        if holder and show(holder):
            return None
        if time.monotonic() - since >= timeout:
            return place
        time.sleep(_POLL_S)
        place.waited = time.monotonic() - started
