"""A second start asks the Bridge that is open to show its window (ON-044).

Windows finds the window of another process by itself. On Linux the open Bridge listens on a socket for that, named
after its data folder, from when its window shows until that closes. So a start that nobody answers waits, as on
Windows: the other one is closing, or not there yet.
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
import threading
from collections.abc import Callable
from pathlib import Path

from bridge.scopes import runtime_dir

logger = logging.getLogger(__name__)

_COMING = b"coming\n"


def address(data_dir: Path) -> Path:
    """The socket of the Bridge on this data folder. OSError where there is no user session."""
    return runtime_dir() / f"{hashlib.sha256(os.fsencode(Path(data_dir).resolve())).hexdigest()[:16]}.sock"


class Doorbell:
    """``on_ring`` brings the window to the front, and says whether it came."""

    def __init__(self, data_dir: Path, on_ring: Callable[[], bool]) -> None:
        self._data_dir, self._on_ring = Path(data_dir), on_ring
        self._socket: socket.socket | None = None
        self._address: Path | None = None

    def open(self) -> None:
        """Only the Bridge that has the place on this folder may do that (see `one_bridge`)."""
        if self._socket is not None:
            return
        door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            at = address(self._data_dir)
            at.unlink(missing_ok=True)  # one that was killed leaves its own behind
            door.bind(str(at))
            at.chmod(0o600)
            door.listen()
        except OSError as exc:
            door.close()
            logger.warning("Starting Bridge again will not bring this window to the front: %s", exc)
            return
        self._socket, self._address = door, at
        threading.Thread(target=self._answer, args=(door,), name="bridge-doorbell", daemon=True).start()

    def _answer(self, door: socket.socket) -> None:
        while True:
            try:
                visitor, _ = door.accept()
            except OSError:
                return  # the door is closed
            with visitor:
                try:
                    if self._on_ring():
                        visitor.sendall(_COMING)
                    else:
                        logger.warning("Bridge was started again, and the window did not come forward: it hangs")
                except OSError:
                    pass  # it did not wait
                except Exception:
                    logger.exception("The window did not come forward")

    def close(self) -> None:
        door, self._socket = self._socket, None
        if door is None:
            return
        self._address.unlink(missing_ok=True)
        try:
            door.shutdown(socket.SHUT_RDWR)  # wakes the thread that waits for visitors
        except OSError:
            pass
        door.close()


def ring(data_dir: Path, timeout: float = 2.0) -> bool:
    """Whether a Bridge with a window on this data folder has answered. It is showing that window then."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as bell:
            bell.settimeout(timeout)
            bell.connect(str(address(data_dir)))
            return bell.recv(len(_COMING)) == _COMING
    except OSError:
        return False
