"""The bell beside the lock: a second start asks the Bridge that holds the folder (ON-044).

The Linux door is a socket in the user's runtime folder; the Windows door is a named pipe. Both
carry one JSON object of at most 64 KiB each way, and only `send_bytes`/`recv_bytes` on Windows:
whatever another program sends is never unpickled.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

MAX_FRAME = 64 * 1024
_READ_S = 1.0
_WRITE_S = 1.0
_CLOSE_WAIT_S = 2.0
_ACCEPT_PAUSE_S = 0.1


def _system() -> Any:
    from bridge import system

    return system


def _encode(value: Any) -> bytes | None:
    if not isinstance(value, dict):
        return None
    try:
        data = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError):
        return None
    return data if len(data) <= MAX_FRAME else None


def _decode(data: bytes) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None


def address(data_dir: Path) -> Any:
    """The socket of the Bridge on this data folder. OSError where there is no user session."""
    return _system().bell_address(Path(data_dir))


class Doorbell:
    """Answers each caller with `answer(ask)`, in a thread of the bell. Its text is the reply."""

    def __init__(self, data_dir: Path, answer: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
        self._data_dir = Path(data_dir)
        self._answer = answer
        self._listener: Any = None
        self._address: Any = None
        self._thread: threading.Thread | None = None
        self._closed = False

    def open(self) -> None:
        """Only the Bridge that has the place on this folder may do that (see `one_bridge`)."""
        if self._listener is not None:
            return
        system = _system()
        try:
            at = system.bell_address(self._data_dir)
            listener = system.bell_listen(self._data_dir)
        except OSError as exc:
            logger.warning("Starting Bridge again will not bring this window to the front: %s", exc)
            return
        self._address = at
        self._listener = listener
        self._closed = False
        self._thread = threading.Thread(target=self._accept, args=(listener,), name="bridge-doorbell", daemon=True)
        self._thread.start()

    def _accept(self, listener: Any) -> None:
        system = _system()
        while True:
            try:
                visitor = system.bell_accept(listener)
            except OSError as exc:
                if self._closed:
                    return  # the door is closed
                logger.warning("The doorbell could not accept a caller: %s", exc)
                time.sleep(_ACCEPT_PAUSE_S)
                continue
            if self._closed:
                system.bell_close(visitor)
                return
            threading.Thread(target=self._serve, args=(visitor,), name="bridge-doorbell-visitor", daemon=True).start()

    def _serve(self, visitor: Any) -> None:
        system = _system()
        try:
            raw = system.bell_read(visitor, MAX_FRAME, _READ_S)
            if raw is None or self._closed:
                return
            asking = _decode(raw)
            if not isinstance(asking, dict) or self._closed:
                return
            try:
                reply = self._answer(asking)
            except Exception:
                logger.exception("The doorbell could not answer")
                return
            if self._closed:
                return
            data = _encode(reply)
            if data is None:
                return
            try:
                system.bell_write(visitor, data, _WRITE_S)
            except OSError:
                pass  # it did not wait
        finally:
            system.bell_close(visitor)

    def close(self) -> None:
        self._closed = True
        system = _system()
        listener, self._listener = self._listener, None
        at, self._address = self._address, None
        thread, self._thread = self._thread, None
        if listener is None:
            return
        try:
            system.bell_wake(listener, at)
        except OSError:
            pass  # it is already awake or gone
        if thread is not None:
            thread.join(_CLOSE_WAIT_S)
        system.bell_close(listener)
        if at is not None:
            system.bell_remove(at)


def ring(data_dir: Path, ask: dict[str, Any], timeout: float = 2.0) -> dict[str, Any] | None:
    """What the Bridge on this folder answered, or None when nobody answered within `timeout`."""
    data = _encode(ask)
    if data is None:
        return None
    raw = _system().bell_exchange(Path(data_dir), data, max(0.0, timeout))
    if raw is None:
        return None
    if raw == b"coming":  # a Linux Bridge of before says only that, and whoever updates under one meets it
        return {"said": "coming"}
    reply = _decode(raw)
    return reply if isinstance(reply, dict) else None
