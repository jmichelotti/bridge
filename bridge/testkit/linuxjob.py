"""The test kit's process on Linux: Bridge in a systemd scope of its own (ON-044).

A process can be in one scope only, so the test kit makes it and tells Bridge its name, and Bridge stays in it. The
scopes of its chats are bound to that one, and that one to the scope of whoever drives the test, so nothing is left
when the driver is killed. ``--offscreen`` draws on no screen, so there is no desktop to hide.
"""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import time
from collections.abc import Mapping
from pathlib import Path

from bridge import scopes

__all__ = ["ENGINE_VARIABLES", "Desktop", "JobError", "JobProcess", "debugging", "debugging_port", "listeners"]

# Variables that begin like this could point Bridge's window elsewhere, or tell it another scope.
ENGINE_VARIABLES = ("QTWEBENGINE_", "BRIDGE_SCOPE")
_PATIENCE_S = 10.0
_LISTENS = "0A"


class JobError(OSError):
    """The process could not be started in a scope of its own."""


def debugging_port() -> int:
    """A free one. Qt does not say which it took if it is left to choose."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def debugging(port: int) -> dict[str, str]:
    """What makes the window's engine listen for the test kit, on this PC only."""
    return {"QTWEBENGINE_REMOTE_DEBUGGING": f"127.0.0.1:{port}"}


class Desktop:
    """There is none to make: a window that is off-screen is on nobody's."""

    path: str | None = None

    @classmethod
    def create(cls, prefix: str = "bridge-sandbox") -> Desktop:
        return cls()

    def close(self) -> None:
        pass


class JobProcess:
    """The main process of a tree in a scope of its own. What it writes goes to ``output.txt`` in its folder."""

    def __init__(self, job: scopes.ProcessJob, process: subprocess.Popen) -> None:
        self._job, self._process, self._closed = job, process, False
        self.pid = process.pid
        self.desktop: str | None = None

    @classmethod
    def spawn(cls, argv: list[str], *, env: Mapping[str, str], cwd: Path, desktop: str | None = None) -> JobProcess:
        if shutil.which(argv[0], path=env.get("PATH")) is None:
            raise JobError(f"there is no program {argv[0]}")
        scopes.hold_bridge()
        job = scopes.ProcessJob(ends_within=scopes.CLOSES_WITHIN_S)  # it is a Bridge
        with open(Path(cwd) / "output.txt", "ab") as output:
            process = subprocess.Popen(
                job.wrap(argv), env={**env, scopes.SCOPE_ENV: job.name}, cwd=cwd,
                stdin=subprocess.DEVNULL, stdout=output, stderr=output, start_new_session=True,
            )  # fmt: skip
        made = cls(job, process)
        try:
            job.adopt(process.pid)
            until = time.monotonic() + _PATIENCE_S
            while not job.holds() and process.poll() is None:
                if time.monotonic() > until:
                    raise JobError("systemd did not put the process into its scope")
                time.sleep(0.005)
        except BaseException:
            made.close()
            raise
        return made

    def _groups(self) -> list[Path]:
        """Its scope and those of the chats in it."""
        name = self._job.name.removesuffix(".scope")
        folder = scopes.group_of("self").parent
        return [folder / self._job.name, *folder.glob(f"{name}-*.scope")]

    def pids(self) -> list[int]:
        return [] if self._closed else [pid for group in self._groups() for pid in scopes.members(group)]

    def alive(self) -> bool:
        return self._process.poll() is None

    def post_close(self) -> int:
        """Ask Bridge to close, as Ctrl+C does. How many were asked."""
        if not self.alive():
            return 0
        self._process.send_signal(signal.SIGINT)
        return 1

    def wait_exit(self, timeout: float) -> int | None:
        try:
            return self._process.wait(timeout)
        except subprocess.TimeoutExpired:
            return None

    def terminate(self) -> None:
        for group in self._groups():
            scopes.end_all(group)

    def close(self) -> None:
        if self._closed:
            return
        self.terminate()
        self._job.close()
        self._closed = True
        self.wait_exit(5)


def listeners(port: int) -> list[tuple[str, int]]:
    """IPv4 listeners on ``port`` as (address, owning pid); 0 for a process that is not ours to look into."""
    found: dict[str, str] = {}
    for line in Path("/proc/net/tcp").read_text().splitlines()[1:]:
        fields = line.split()
        address, _, at = fields[1].partition(":")
        if fields[3] == _LISTENS and int(at, 16) == port:
            found[f"socket:[{fields[9]}]"] = socket.inet_ntoa(bytes.fromhex(address)[::-1])
    owners = dict.fromkeys(found, 0)
    for handle in Path("/proc").glob("[0-9]*/fd/*") if found else ():
        try:
            target = os.readlink(handle)
        except OSError:
            continue
        if target in owners:
            owners[target] = int(handle.parts[2])
    return [(address, owners[name]) for name, address in found.items()]
