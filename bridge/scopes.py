"""On Linux what a chat starts ends with it, and everything with Bridge: systemd scopes (ON-044).

A scope is a group of processes that the kernel keeps (cgroup v2). A child is born into its parent's, and
nothing gets out by detaching, by clearing its environment or by losing its parent. That is what a job object
is on Windows. Bridge puts itself into one, and starts every harness process in another that is bound to it: when
Bridge ends, however it ends, systemd ends those too, with SIGTERM and after two seconds with SIGKILL. At the end of
the session it tells Bridge first, so that Bridge can close its chats itself.

There is no weaker way. Where no scope can be made, no harness starts, and the chat says why.
"""

from __future__ import annotations

import itertools
import os
import re
import shlex
import signal
import subprocess
import time
from collections.abc import Iterable
from pathlib import Path

from bridge import at_login

# Names the scope that whoever starts Bridge has already put it into. A process can be in one only.
SCOPE_ENV = "BRIDGE_SCOPE"

_SLICE = "app.slice"  # where systemd puts what a user starts
_GROUPS = Path("/sys/fs/cgroup")
_PATIENCE_S = 10.0
CLOSES_WITHIN_S = 20  # after that systemd ends a Bridge that it has told to; it would hold up the end of the session
_ENDS_WITHIN_S = 2  # the same for a harness, whose Bridge is gone then
_TICK_S = 1 / os.sysconf("SC_CLK_TCK")

_own: str | None = None  # Bridge's own scope
_why_not: str | None = "Bridge has not asked systemd for a scope yet"
_numbers = itertools.count(1)


class CannotHold(OSError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"Bridge cannot hold what this chat starts, so it did not start it: {reason}")


def runtime_dir() -> Path:
    """Bridge's folder for as long as the user's session lasts, for this user only. OSError where there is no session."""
    session = os.environ.get("XDG_RUNTIME_DIR", "")
    if not os.path.isabs(session):
        raise FileNotFoundError("XDG_RUNTIME_DIR is not set, so there is no user session")
    folder = Path(session) / "bridge"
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder


def group_of(pid: int | str) -> Path:
    """The folder of the group a process is in. OSError when it is gone."""
    for line in Path(f"/proc/{pid}/cgroup").read_text(encoding="utf-8").splitlines():
        if line.startswith("0::"):
            return _GROUPS / line[3:].lstrip("/")
    raise CannotHold("this system does not use the kernel's control groups in version 2")


def _ask_for_a_scope(name: str) -> str | None:
    """Move this process into a new scope. What went wrong, or None."""
    around = group_of("self").name
    properties = (
        ("Description", "s", "Bridge"),
        ("Slice", "s", _SLICE),
        ("PIDs", "au", "1", str(os.getpid())),
        ("CollectMode", "s", "inactive-or-failed"),
        ("TimeoutStopUSec", "t", str(CLOSES_WITHIN_S * 1_000_000)),
        # Else systemd would end Bridge and every chat when the kernel ends one process for lack of memory.
        ("OOMPolicy", "s", "continue"),
        # One that a chat has started, say in its tests, ends with that chat.
        *((bond, "as", "1", around) for bond in ("BindsTo", "Before") if re.fullmatch(r"bridge-[\d-]+\.scope", around)),
    )
    manager = ("org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager")
    call = ["busctl", "--user", "call", *manager, "StartTransientUnit", "ssa(sv)a(sa(sv))", name, "fail", str(len(properties))]
    try:
        done = subprocess.run([*call, *(word for p in properties for word in p), "0"], capture_output=True, text=True, timeout=_PATIENCE_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"systemd's user session cannot be asked over the bus: {exc}"
    if done.returncode != 0:
        return (done.stderr.strip().splitlines() or ["systemd's user session did not answer on the bus"])[0]
    until = time.monotonic() + _PATIENCE_S
    while group_of("self").name != name:
        if time.monotonic() > until:
            return "systemd did not put Bridge into its scope"
        time.sleep(0.002)
    if not (group_of("self") / "cgroup.kill").exists():
        return "this kernel cannot end a scope at once; Linux 5.14 or newer is needed"
    return None


def hold_bridge() -> None:
    """Put this process into a scope of its own, unless somebody has done that. Never raises: where it cannot be
    done Bridge opens all the same, and `cannot_hold` says why its chats do not."""
    global _own, _why_not
    given = os.environ.pop(SCOPE_ENV, "")  # what Bridge starts must not take it for its own
    if _own is not None:
        return
    try:
        if given and group_of("self").name == given:
            _own, _why_not = given, None
            return
        name = f"bridge-{os.getpid()}.scope"
        _why_not = _ask_for_a_scope(name)
        if _why_not is None:
            _own = name
    except OSError as exc:
        _why_not = str(exc)


def end_what_was_left() -> None:
    """In a service: end the chats' scopes that an earlier run of the unit left. `systemctl restart` leaves alone
    what they still hold. Never in `hold_bridge`: the window's process calls that while the chats run."""
    if _own is None or not _own.endswith(".service"):
        return
    code, said = at_login.run(["systemctl", "--user", "show", "--property=BoundBy", "--value", _own])
    if code != 0:
        return
    for name in said.split():
        chat = re.fullmatch(r"bridge-(\d+)-\d+\.scope", name)
        if chat and int(chat[1]) != os.getpid():
            end_all(group_of("self").parent / name)


def own() -> str | None:
    """The scope that `hold_bridge` put this process in."""
    return _own


def cannot_hold() -> str | None:
    """Why no harness can be started here; None when it can."""
    return _why_not


def _run(what: str, *more: str) -> list[str]:
    """systemd-run becomes the program, under the same process id, once the scope is there. `what` goes into the
    system's journal. Without it systemd-run would write the whole command line there."""
    return ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--expand-environment=no", f"--description={what}", f"--slice={_SLICE}", *more, "--"]


def outside(argv: list[str]) -> list[str]:
    """Started like this, a program outlives Bridge: an editor, a browser. Where Bridge is in no scope, nothing
    ends with it anyway."""
    return list(argv) if _own is None else [*_run("Opened from Bridge"), *argv]


class ProcessJob:
    """What one process starts ends with it. Start what `wrap` gives, then `adopt` it; from when `holds` is true
    on, the program runs. Or let somebody else start what `program` gives."""

    def __init__(self, ends_within: int = _ENDS_WITHIN_S) -> None:
        if _own is None:
            raise CannotHold(_why_not or "Bridge is in no scope")
        self._ends_within = ends_within
        # Named by the process and not by what holds Bridge: a service keeps its name when it starts anew.
        self.name = f"bridge-{os.getpid()}-{next(_numbers)}.scope"
        self._group = group_of("self").parent / self.name
        self._pid = 0
        self._handle: int | None = None
        self._script: Path | None = None
        self._closed = False

    def wrap(self, argv: list[str]) -> list[str]:
        # What is bound with `Before` is told to end after Bridge, not ahead of it.
        bound = ("-p", f"BindsTo={_own}", "-p", f"Before={_own}", "-p", "OOMPolicy=continue", "-p", f"TimeoutStopSec={self._ends_within}")
        return [*_run("A chat of Bridge's", f"--unit={self.name}", *bound), *argv]

    def program(self, path: str) -> str:
        """A program that starts `path` held, for a caller that takes nothing but the path of one. In a session of
        its own, as `held_start` does it: Ctrl+C in a terminal is for Bridge."""
        self._script = runtime_dir() / f"{self.name}.sh"
        self._script.write_text(f'#!/bin/sh\nexec setsid {shlex.join(self.wrap([path]))} "$@"\n', encoding="utf-8")
        self._script.chmod(0o700)
        return str(self._script)

    def adopt(self, pid: int) -> None:
        """Take in the process that was started with `wrap`. OSError when it is gone or the job is closed."""
        if self._closed:
            raise OSError("The job is closed.")
        self._handle = os.pidfd_open(pid)  # stays this process, also when its id is used again
        self._pid = pid

    def holds(self) -> bool:
        """Whether the process is in its scope by now, which takes systemd a moment."""
        try:
            return group_of(self._pid) == self._group
        except OSError:
            return False

    def pids(self) -> list[int]:
        """Every process in the scope now."""
        return members(self._group)

    def strays(self, root: int, since: float | None = None, until: float | None = None) -> set[int]:
        """The processes in the scope that no longer hang under ``root``, because a parent on the way has ended.

        With ``since`` or ``until`` (a ``time.time()``), only those created after or before it. The kernel tells the
        moment in steps of a hundredth of a second, and one within the same step counts as both.
        """
        known = {pid: about for pid in self.pids() if (about := _about(pid)) is not None}
        found: set[int] = set()
        for pid, (_parent, earliest) in known.items():
            seen: set[int] = set()
            at = pid
            while at != root and at in known and at not in seen:
                seen.add(at)
                at = known[at][0]
            if at != root and (since is None or earliest + _TICK_S >= since) and (until is None or earliest <= until):
                found.add(pid)
        return found

    def end(self, pids: Iterable[int]) -> None:
        """End these processes, each only if it is in the scope: an id may have been used again since."""
        for pid in pids:
            try:
                handle = os.pidfd_open(pid)
            except OSError:
                continue
            try:
                group = group_of(pid)
                if group == self._group or self._group in group.parents:
                    signal.pidfd_send_signal(handle, signal.SIGKILL)
            except OSError:
                pass
            finally:
                os.close(handle)

    def close(self) -> None:
        """End everything still in the scope."""
        if self._closed:
            return
        self._closed = True
        end_all(self._group)
        if self._handle is not None:
            try:
                signal.pidfd_send_signal(self._handle, signal.SIGKILL)  # it may still be on its way into the scope
            except OSError:
                pass
            os.close(self._handle)
        if self._script is not None:
            self._script.unlink(missing_ok=True)


def members(group: Path) -> list[int]:
    """Every process in a group and in those under it."""
    found: list[int] = []
    try:
        for folder in (group, *(p for p in group.rglob("*") if p.is_dir())):
            found += [int(line) for line in (folder / "cgroup.procs").read_text().split()]
    except OSError:
        pass  # a scope goes when its last process has ended
    return found


def end_all(group: Path) -> None:
    """End every process in a group and in those under it, whatever they do about signals."""
    try:
        (group / "cgroup.kill").write_text("1")
    except OSError:
        pass  # it is gone already


def _about(pid: int) -> tuple[int, float] | None:
    """A process's parent and when it was created, rounded down to a step of the kernel's; None when it is gone."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()
    except OSError:
        return None
    booted = time.time() - time.clock_gettime(time.CLOCK_BOOTTIME)
    return int(fields[1]), booted + int(fields[19]) * _TICK_S


async def kill_tree(pid: int) -> None:
    """End a process and everything it started: its scope, if it is in one of Bridge's for a harness; else its group, if
    it leads one; else it alone."""
    try:
        group = group_of(pid)
        if _own is not None and group.name.startswith(f"bridge-{os.getpid()}-"):
            end_all(group)
        elif os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass  # it has ended by itself
