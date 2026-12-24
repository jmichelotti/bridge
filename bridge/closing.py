"""Keeps a Bridge that is closing and one that is just starting out of each other's files.

Closing takes some seconds: every chat is stopped and its last record written. Somebody who closes
Bridge and starts it again right away had both of them in the same chat logs meanwhile: on
2026-12-23, for ten seconds, and one chat got two records with the same number (ON-040).

A closing Bridge holds a lock on `closing.lock` in its data folder, and a new one waits for it before
it reads the chats. Windows lets go of the lock when the process ends, however it ends.
"""

from __future__ import annotations

import msvcrt
import time
from pathlib import Path
from typing import BinaryIO

LOCK_NAME = "closing.lock"
# Longer than closing should ever take; after that a start goes on rather than never.
WAIT_S = 30.0
_POLL_S = 0.1


def _try_lock(file: BinaryIO) -> bool:
    file.seek(0)
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        return False
    return True


def _unlock(file: BinaryIO) -> None:
    file.seek(0)
    try:
        msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass


class Closing:
    """The closing Bridge's side: `begin` before the first chat is stopped, `end` after the last."""

    def __init__(self, data_dir: Path) -> None:
        self._path = Path(data_dir) / LOCK_NAME
        self._file: BinaryIO | None = None

    def begin(self) -> None:
        if self._file is not None:
            return
        try:
            file = self._path.open("a+b")
        except OSError:
            return  # without the lock everything works as it did before there was one
        # Somebody who starts at this very moment holds it for the blink of its own check.
        for _ in range(10):
            if _try_lock(file):
                self._file = file
                return
            time.sleep(0.02)
        file.close()

    def end(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            _unlock(file)
            file.close()


def wait_for_the_last_one(data_dir: Path, *, timeout: float = WAIT_S) -> float:
    """Wait until no other Bridge is closing on this folder; the seconds that took."""
    started = time.monotonic()
    waited = 0.0
    while True:
        try:
            file = (Path(data_dir) / LOCK_NAME).open("r+b")
        except OSError:
            return waited  # nobody ever closed here
        with file:
            if _try_lock(file):
                _unlock(file)
                return waited
        waited = time.monotonic() - started
        if waited >= timeout:
            return waited
        time.sleep(_POLL_S)
        waited = time.monotonic() - started
