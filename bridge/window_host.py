"""The Bridge service's end of the window process (Task 3).

The service never loads window code. It starts `bridge.window`, gives it the address and token on
its first line on stdin, and tells it what to do on the lines after that. The process ends when its
stdin ends, so a killed service leaves no window behind.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bridge import system

if TYPE_CHECKING:
    from bridge.service import Wanted

CLOSE_S = 5.0
FRONT_TIMEOUT_S = 3.0
# A window that is not shown yet cannot come to the front, and is no worse for that until this long after its start.
START_PATIENCE_S = 30.0
# A window that is being replaced writes what its page keeps, if it can do so this fast.
_LEAVES_S = 1.0
_LAST_WORDS_S = 1.0
_KILL_S = 2.0
_PACKAGE_IN = Path(__file__).resolve().parent.parent


class WindowDied(RuntimeError):
    """A window's process ended before its window showed, and said nothing about why. Its text is for the operator."""


class WindowHost:
    """One window process for this Bridge. Never two, whatever comes at once."""

    def __init__(self, url: str, wanted: Wanted, on_gone: Callable[[], None]) -> None:
        self._url = url
        self._wanted = wanted
        self._on_gone = on_gone
        self._op = threading.Lock()
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._window_closed = False
        self._gone_notified = False
        self._front_event: threading.Event | None = None
        self._front_ok: bool | None = None
        self._front_proc: subprocess.Popen[str] | None = None
        self._shown = False
        self._started_at = 0.0
        self._ever_shown = False
        self._said = False
        self.failed = False  # no window has ever been shown, and the last one did not get there by nobody's doing
        self.unexplained: int | None = None  # how the last window ended that never showed and did not say why

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None and not self._window_closed

    def open(self, display: Mapping[str, str]) -> None:
        """Open a window, or bring the open one to the front. A closing one gives way to a new one."""
        with self._op:  # one open or close at a time; _lock is never held while waiting for a process
            event: threading.Event | None = None
            old: subprocess.Popen[str] | None = None
            sent = False
            with self._lock:
                proc = self._proc
                if proc is not None and proc.poll() is None and not self._window_closed:
                    if not self._shown and time.monotonic() - self._started_at < START_PATIENCE_S:
                        return  # it is coming
                    event = threading.Event()
                    self._front_event, self._front_ok, self._front_proc = event, None, proc
                    sent = self._write(proc, {"do": "front"})
                elif proc is not None:
                    old = self._detach(proc)
            if event is not None:
                answered = event.wait(FRONT_TIMEOUT_S) if sent else False
                with self._lock:
                    if answered and self._front_ok is True:
                        return
                    old = self._detach(proc)
            if old is not None:
                self._see_off(old)
            with self._lock:
                self._window_closed = False
                self._gone_notified = False
                self._front_event = None
                self._front_ok = None
                self._front_proc = None
                self._shown = self._said = False
                self.failed = False
                self.unexplained = None
                self._start(display)

    def needs_you(self) -> None:
        with self._lock:
            proc = self._proc
            if proc is not None and proc.poll() is None and not self._window_closed:
                self._write(proc, {"do": "needs_you"})

    def close(self) -> None:
        with self._op:
            with self._lock:
                proc = self._proc
                if proc is None:
                    return
                self._gone_notified = True
                self._write(proc, {"do": "close"})
            try:
                proc.wait(timeout=CLOSE_S)
            except subprocess.TimeoutExpired:
                self._terminate(proc)
            with self._lock:
                self._close_stdin(proc)
                if self._proc is proc:
                    self._proc = None
                self._window_closed = False
                self._gone_notified = False

    def _start(self, display: Mapping[str, str]) -> None:
        env = system.window_environment(os.environ, display)
        argv = [sys.executable, "-m", "bridge.window"]
        proc = subprocess.Popen(
            argv,
            cwd=_PACKAGE_IN,  # `-m` looks in this folder first, and whoever started Bridge may stand anywhere
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
            text=True,
            encoding="utf-8",
            bufsize=1,
            creationflags=system.WINDOW_START_FLAGS,
        )
        first = {
            "url": self._url,
            "data_dir": os.path.abspath(self._wanted.data_path),
            "offscreen": bool(self._wanted.offscreen),
            "accessibility": self._wanted.accessibility,
        }
        if not self._write(proc, first):
            proc.kill()  # it takes nothing: there is nothing to wait for
            raise OSError("the window process did not take its first line")
        self._proc = proc
        self._started_at = time.monotonic()
        reader = threading.Thread(target=self._read, args=(proc,), name="bridge-window-read", daemon=True)
        reader.start()
        threading.Thread(target=self._watch, args=(proc, reader), name="bridge-window-watch", daemon=True).start()

    def _read(self, proc: subprocess.Popen[str]) -> None:
        stream = proc.stdout
        if stream is None:
            return
        try:
            for raw in stream:
                try:
                    message = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                kind = message.get("bridge")
                if kind == "shown":
                    with self._lock:
                        if self._proc is proc:
                            self._shown = self._ever_shown = True
                elif kind == "said":
                    with self._lock:
                        if self._proc is proc:
                            self._said = True
                elif kind == "closed":
                    notify = False
                    with self._lock:
                        if self._proc is proc:
                            self._window_closed = True
                            if not self._gone_notified:
                                self._gone_notified = True
                                notify = True
                    if notify:
                        self._on_gone()
                    # It ends by itself now; one that hangs in closing must not stay.
                    ends = threading.Timer(CLOSE_S, self._terminate, (proc,))
                    ends.daemon = True
                    ends.start()
                elif kind == "fronted":
                    with self._lock:
                        if self._proc is proc and self._front_event is not None and self._front_proc is proc:
                            self._front_ok = bool(message.get("ok"))
                            self._front_event.set()
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def _watch(self, proc: subprocess.Popen[str], reader: threading.Thread) -> None:
        proc.wait()
        reader.join(_LAST_WORDS_S)  # what it said last counts; a process of its engine may hold the pipe open longer
        notify = False
        event = None
        with self._lock:
            if self._proc is proc:
                self._proc = None
                self._close_stdin(proc)
                if not self._gone_notified and not self._window_closed:
                    self._gone_notified = True
                    notify = True
                    if not self._shown and not system.ended_by_somebody(proc.returncode):
                        self.failed = not self._ever_shown
                        self.unexplained = None if self._said else proc.returncode
                if self._front_event is not None and self._front_ok is None and self._front_proc is proc:
                    self._front_ok = False
                    event = self._front_event
            elif self._front_event is not None and self._front_proc is proc:
                event = self._front_event
        if event is not None:
            event.set()
        if notify:
            self._on_gone()

    def _detach(self, proc: subprocess.Popen[str]) -> subprocess.Popen[str]:
        """Under _lock: this is no longer the window, and its end is no news. What is left is to see it off."""
        self._gone_notified = True
        self._close_stdin(proc)
        if self._proc is proc:
            self._proc = None
        return proc

    def _see_off(self, proc: subprocess.Popen[str]) -> None:
        try:
            proc.wait(timeout=_LEAVES_S)
        except subprocess.TimeoutExpired:
            self._terminate(proc)

    def _write(self, proc: subprocess.Popen[str], message: dict[str, Any]) -> bool:
        stream = proc.stdin
        if stream is None:
            return False
        try:
            stream.write(json.dumps(message) + "\n")  # ASCII: the other end reads in the system's encoding
            stream.flush()
            return True
        except (OSError, ValueError):
            return False

    @staticmethod
    def _close_stdin(proc: subprocess.Popen[str]) -> None:
        stream = proc.stdin
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass
            proc.stdin = None

    @staticmethod
    def _terminate(proc: subprocess.Popen[str]) -> None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=_KILL_S)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
