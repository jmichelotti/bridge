"""What Bridge needs from the system it runs on: the Linux half (see `bridge/system.py`)."""

from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bridge import at_login, doorbell, qt_window, scopes
from bridge.names import APP_NAME, TEST_APP_NAME, WINDOW_TITLE
from bridge.scopes import ProcessJob

NAME = "linux"

WINDOW_START_FLAGS = 0

_ICON = Path(__file__).with_name("gui") / "bridge.png"
_DISPLAY_VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_ID")


def own_display() -> dict[str, str]:
    """The display variables this process has."""
    return {name: os.environ[name] for name in _DISPLAY_VARIABLES if name in os.environ}


def window_environment(base: Mapping[str, str], display: Mapping[str, str]) -> dict[str, str]:
    """The service's environment with exactly the four display variables replaced by what was sent."""
    env = dict(base)
    for name in _DISPLAY_VARIABLES:
        if name in display:
            env[name] = display[name]
        else:
            env.pop(name, None)
    if scopes.own():
        env[scopes.SCOPE_ENV] = scopes.own()
    return env


def ended_by_somebody(returncode: int) -> bool:
    """Whether a process ended because somebody told it to: not by its own failing, such as a crash or an abort."""
    return -returncode in (signal.SIGTERM, signal.SIGKILL, signal.SIGINT, signal.SIGHUP)


def join_bridge() -> None:
    """In the window's process: it is in Bridge's scope already, and has to know it, or what it opens would end with that."""
    if os.environ.get(scopes.SCOPE_ENV):
        scopes.hold_bridge()


# ---- files ----


def data_dir() -> Path:
    share = os.environ.get("XDG_DATA_HOME", "")
    return (Path(share) if os.path.isabs(share) else Path.home() / ".local" / "share") / "bridge"


def phone_keys_path() -> Path:
    """The phones' public keys (docs/phone.md)."""
    return Path("/etc/bridge/phone-keys")


def could_change(path: Path) -> str | None:
    """Why this user could change the file, replace it, or give themself the right to; None when they could not."""
    try:
        real = Path(os.path.realpath(path, strict=True))
        # Whoever can write where a link lies puts another file in its place, and there may be many links on the way.
        if os.path.normcase(real) != os.path.normcase(os.path.abspath(path)):
            return "it is reached through a link"
        for each in (real, *real.parents):
            if os.stat(each).st_uid == os.geteuid():
                return f"{each} belongs to Bridge's own user"
            if os.access(each, os.W_OK, effective_ids=True):
                return f"Bridge's own user can write {each}"
    except OSError as exc:
        return f"it cannot be told who can write it ({exc})"
    return None


def full_name(folder: Path) -> Path:
    """Windows has short names for folders, which some programs refuse. Linux has none."""
    return folder


LOCK_FLAGS = os.O_CLOEXEC


def lock(fd: int) -> bool:
    """Lock an open file, at once. False when somebody else has it. The lock belongs to the open file, not to
    the process, and goes when that ends, however it ends."""
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def unlock(fd: int) -> None:
    fcntl.flock(fd, fcntl.LOCK_UN)


# ---- the doorbell ----


def bell_address(data_dir: Path) -> Path:
    """The socket of the Bridge on this data folder. OSError where there is no user session."""
    return scopes.runtime_dir() / f"{at_login.folder_key(data_dir)}.sock"


def bell_listen(data_dir: Path) -> Any:
    """Open the socket that callers ring, for this user only. Raises OSError when it cannot."""
    at = bell_address(data_dir)
    door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        at.unlink(missing_ok=True)  # one that was killed leaves its own behind
        door.bind(str(at))
        at.chmod(0o600)
        door.listen()
    except OSError:
        door.close()
        raise
    return door


def bell_accept(listener: Any) -> Any:
    """The next caller. Raises OSError when the listener cannot accept."""
    visitor, _ = listener.accept()
    return visitor


def bell_read(visitor: Any, max_bytes: int, timeout: float) -> bytes | None:
    """One line of at most max_bytes, without its newline. None on silence, a close, or too much."""
    deadline = time.monotonic() + max(0.0, timeout)
    data = bytearray()
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            room = max_bytes + 1 - len(data)
            if room <= 0:
                return None
            visitor.settimeout(remaining)
            chunk = visitor.recv(min(4096, room))
            if not chunk:
                return None
            data.extend(chunk)
            if b"\n" in data:
                line, _, _rest = bytes(data).partition(b"\n")
                return line if len(line) <= max_bytes else None
            if len(data) > max_bytes:
                return None
    except OSError:
        return None


def bell_write(visitor: Any, data: bytes, timeout: float) -> None:
    """One JSON object on one line."""
    if timeout <= 0:
        raise OSError("the doorbell timed out")
    visitor.settimeout(timeout)
    visitor.sendall(data + b"\n")


def bell_wake(listener: Any, address: Any) -> None:
    """Wake a thread that waits in accept."""
    try:
        listener.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def bell_close(thing: Any) -> None:
    try:
        thing.shutdown(socket.SHUT_RDWR)  # wakes a thread that waits
    except OSError:
        pass
    try:
        thing.close()
    except OSError:
        pass


def bell_remove(address: Any) -> None:
    try:
        Path(address).unlink(missing_ok=True)
    except OSError:
        pass


def bell_exchange(data_dir: Path, data: bytes, timeout: float) -> bytes | None:
    """Send one frame and get one back, all within timeout."""
    if timeout <= 0:
        return None
    deadline = time.monotonic() + timeout
    try:
        at = bell_address(data_dir)
        door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except OSError:
        return None
    try:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        door.settimeout(remaining)
        door.connect(str(at))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        door.settimeout(remaining)
        door.sendall(data + b"\n")
        return bell_read(door, doorbell.MAX_FRAME, max(0.0, deadline - time.monotonic()))
    except OSError:
        return None
    finally:
        try:
            door.close()
        except OSError:
            pass


# ---- processes ----


def hold_bridge() -> None:
    """Everything that Bridge starts ends with it."""
    scopes.hold_bridge()


def cannot_hold() -> str | None:
    """Why no harness can be started here; None when it can."""
    return scopes.cannot_hold()


START_FLAGS = 0


def harness_job() -> ProcessJob | None:
    """What every harness process is held in. An OSError says why it cannot be."""
    return ProcessJob()


async def kill_tree(pid: int) -> None:
    """End a process and everything it started."""
    await scopes.kill_tree(pid)


def start_detached(argv: list[str], folder: Path) -> subprocess.Popen[bytes]:
    """A program that has nothing of the caller's terminal and outlives it. It stays in the caller's scope until it
    makes one of its own."""
    nothing = subprocess.DEVNULL
    return subprocess.Popen(argv, cwd=folder, stdin=nothing, stdout=nothing, stderr=nothing, start_new_session=True)


# ---- starting at the login: a systemd user unit ----

_STARTS_WITHIN_S = 45.0  # a start waits for one that is still ending
_FROM_THE_DESKTOP = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "SSH_AUTH_SOCK", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")


def _unit(data_dir: Path) -> tuple[str, Path]:
    unit = f"{at_login.name_for(data_dir)}.service"
    return unit, at_login.unit_dir() / unit


def _systemctl(*words: str, timeout: float = 30.0) -> str:
    return at_login.must(["systemctl", "--user", *words], timeout=timeout)


def _enabled(unit: str) -> bool:
    return at_login.run(["systemctl", "--user", "is-enabled", unit])[0] == 0


def at_login_on(data_dir: Path, uv: Path, repo: Path) -> list[str]:
    """Write the unit and, for the usual data folder, enable it. Nothing is started. The sentences to say."""
    unit, file = _unit(data_dir)
    usual = unit == f"{at_login.USUAL}.service"
    own = os.environ.get("VIRTUAL_ENV", "")  # `uv run` has put this in front, for this run only
    path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if not own or Path(p) != Path(own) / "bin")
    text = at_login.unit_text(unit, [str(uv), *at_login.arguments(repo, None if usual else data_dir, "--background")], path)
    try:
        before = file.read_bytes()
    except FileNotFoundError:
        before = None
    if before != text.encode():
        file.parent.mkdir(parents=True, exist_ok=True)
        new = file.with_name(f"{file.name}.{os.getpid()}.tmp")
        new.write_bytes(text.encode())
        os.replace(new, file)
        try:
            _systemctl("daemon-reload")
        except OSError:
            # Left there, the next `on` would find the same text and never reload.
            file.unlink() if before is None else file.write_bytes(before)
            raise
    if not usual:
        return [at_login.NEXT_START.format("unit"), f"The unit {unit} is for this data folder only and is not started at the login."]
    if not _enabled(unit):
        _systemctl("enable", unit)
    said = [f"Bridge now starts at the login. {at_login.NEXT_START.format('unit')}"]
    if at_login.run(["loginctl", "show-user", str(os.getuid()), "--property=Linger", "--value"])[1].strip() == "no":
        said.append("This user does not linger, so Bridge starts at the login and not before it. `loginctl enable-linger` changes that; run it yourself.")
    return said


def at_login_off(data_dir: Path) -> None:
    """Disable and remove the unit. A Bridge that runs goes on: its chats are the operator's."""
    unit, file = _unit(data_dir)
    enabled = unit == f"{at_login.USUAL}.service" and _enabled(unit)
    if not enabled and not file.exists():
        return
    if enabled:
        _systemctl("disable", unit)
    file.unlink(missing_ok=True)
    _systemctl("daemon-reload")


def at_login_state(data_dir: Path) -> bool:
    unit, file = _unit(data_dir)
    return file.exists() and (unit != f"{at_login.USUAL}.service" or _enabled(unit))


def start_background(data_dir: Path) -> bool:
    """Start the unit of this data folder. False where there is none."""
    unit, file = _unit(data_dir)
    if not file.exists():
        return False
    at_login.run(["systemctl", "--user", "reset-failed", unit])  # one that has failed too often would not start
    _systemctl("start", unit, timeout=_STARTS_WITHIN_S)
    return True


def end_background(data_dir: Path, asked: float) -> None:
    """End what `start_background` started and did not come to answer. A stop of the unit ends nothing else, so it does
    not matter when it was asked."""
    unit, file = _unit(data_dir)
    if file.exists():
        _systemctl("stop", unit, timeout=_STARTS_WITHIN_S)


def renew_desktop_variables() -> None:
    """A unit that began at boot has no desktop, and keeps an old one's variables. systemd's user manager knows the
    ones of now. Only in the unit: a Bridge that was started on the desktop has the right ones."""
    if not at_login.is_unit(scopes.own()):
        return
    code, said = at_login.run(["systemctl", "--user", "show-environment", "--output=json"], timeout=2.0)
    if code != 0:
        return
    try:
        there = json.loads(said)
    except ValueError:
        return
    if not isinstance(there, dict):
        return
    for name in _FROM_THE_DESKTOP:
        # Only what differs: this is a thread beside the loop's, which may be starting a program with these.
        value = there.get(name)
        if not isinstance(value, str):
            if name in os.environ:
                del os.environ[name]
        elif os.environ.get(name) != value:
            os.environ[name] = value


def end_what_was_left() -> None:
    """For the service, before it loads its chats."""
    scopes.end_what_was_left()


# ---- what the operator opens ----
# All of it runs outside Bridge's scope: an editor or a browser stays when Bridge closes.

_PROGRAMS = frozenset({".desktop", ".sh", ".run", ".appimage", ".jar"})
_IN_THE_EDITOR = 'gtk-launch "$(xdg-mime query default text/plain)" "$1" || exec xdg-open "$1"'
_IN_ITS_FOLDER = (
    "busctl --user call org.freedesktop.FileManager1 /org/freedesktop/FileManager1 org.freedesktop.FileManager1"
    ' ShowItems ass 1 "$1" "" || exec xdg-open "$2"'
)


def local_file(url_path: str) -> str | None:
    """The file that the path of a ``file://`` address names; None when it names none on this PC."""
    return url_path if re.match(r"^/(?!/)(?![A-Za-z]:[/\\]).", url_path) else None


def is_program(path: Path) -> bool:
    """Whether opening it would run it, though its ending does not say so."""
    if path.suffix.lower() in _PROGRAMS:
        return True
    try:
        return bool(path.stat().st_mode & 0o111)
    except OSError:
        return False


def opener(preset: str, target: Any, which: Callable[[str], str | None]) -> list[str] | None:
    """The command that shows a file (an `openers.FileTarget`) in one of the known programs. None: `open_path` does it."""
    if preset == "vscode":
        code = which("code")
        if not code:
            return None
        return [code, "-g", f"{target.path}:{target.line}"] if target.line is not None else [code, str(target.path)]
    if preset == "notepad":
        return ["sh", "-c", _IN_THE_EDITOR, "sh", target.path.as_uri()]
    if preset == "explorer":
        return ["sh", "-c", _IN_ITS_FOLDER, "sh", target.path.as_uri(), str(target.path.parent)]
    return None


def open_url(url: str) -> bool:
    try:
        start_program(["xdg-open", url])
    except OSError:
        return False
    return True


def open_path(path: Path) -> None:
    start_program(["xdg-open", str(path)])


def start_program(argv: list[str]) -> None:
    if shutil.which(argv[0]) is None:
        raise FileNotFoundError(f"{argv[0]} was not found")
    nothing = subprocess.DEVNULL
    subprocess.Popen(scopes.outside(argv), stdin=nothing, stdout=nothing, stderr=nothing, start_new_session=True)


def leave_command(argv: list[str], variables: Mapping[str, str]) -> None:
    """Write down how another computer, which signs in over ssh, gets what this one has used: always at the same place, and
    with the variables that Bridge itself was started with."""
    path = Path.home() / ".local" / "share" / "bridge" / "usage-share"
    command = shlex.join(["env", *(f"{name}={value}" for name, value in sorted(variables.items())), *argv])
    text = f"#!/bin/sh\n# Bridge writes this file at every start. Your other computer runs it over ssh to count the usage of both.\nexec {command}\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except (OSError, ValueError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    new.write_text(text, encoding="utf-8")
    new.chmod(0o700)
    os.replace(new, path)


def start_after(argv: list[str], folder: Path) -> None:
    """Start a program that is still there when Bridge has ended. Nothing has to be put into ``folder`` for it here."""
    start_program(argv)


class _Browser(webbrowser.BaseBrowser):
    """What pywebview opens when a page asks for a new window goes the same way."""

    def open(self, url: str, new: int = 0, autoraise: bool = True) -> bool:
        if urlsplit(url).scheme not in ("http", "https"):
            return True  # and nothing is opened. "No" would have Python ask the next browser it knows
        return open_url(url)


def _links_go_outside() -> None:
    webbrowser.register("bridge", None, _Browser(), preferred=True)


# ---- the window ----


def window_problem() -> tuple[str, str] | None:
    """Why the window cannot open here, and what helps; None when it can."""
    return qt_window.problem()


def has_console() -> bool:
    """From the menu there is a stderr too, but nobody reads it."""
    return sys.stderr is not None and sys.stderr.isatty()


def unheard() -> bool:
    """Whether a sentence on stderr may reach nobody, so that it has to be shown too. A desktop may give a program a
    file of its own as stderr, so here only a terminal counts. Showing it does not hold anybody up."""
    return not has_console()


def name_app(app_id: str) -> None:
    """Qt's application has the name, from `prepare_engine` on."""


def show_window(title: str, pid: int, data_dir: Path) -> str | None:
    """Ask the other Bridge to show its window: "coming", "wait", or None when nobody answers."""
    reply = doorbell.ring(data_dir, {"ask": "window", "display": own_display()})
    if isinstance(reply, dict):
        said = reply.get("said")
        if said in ("coming", "wait"):
            return said
    return None


_window: Any = None
_COMES_WITHIN_S = 1.5  # less than a second start waits for an answer


def show_own_window() -> bool:
    """Bring this Bridge's window to the front. False when there is none, or it hangs."""
    window = _window
    if window is None:
        return False
    done = threading.Event()

    def _bring() -> None:
        try:
            qt_window.bring_forward(window)
        finally:
            done.set()

    qt_window.on_window_thread(_bring)
    return done.wait(_COMES_WITHIN_S)


def needs_you(title: str) -> None:
    """Mark the window's button in the panel, unless the window is in front."""
    window = _window
    if window is None:
        return

    def _mark() -> None:
        if not window.native.isActiveWindow():
            qt_window.mark(window)

    qt_window.on_window_thread(_mark)


def prepare_engine(disable_accessibility: bool | None, data_dir: Path, offscreen: bool) -> str:
    """Before pywebview makes its window. The text is for the log."""
    qt_window.prepare(TEST_APP_NAME if offscreen else APP_NAME, _ICON, offscreen)
    _links_go_outside()
    return "the window is Qt's"


def window_options(offscreen: bool) -> dict[str, Any]:
    """More arguments for `webview.create_window`."""
    return {}


def start_options(icon_dir: Path) -> dict[str, Any]:
    """More arguments for `webview.start`."""
    return {"gui": "qt", "icon": str(_ICON)}


def watch_window(window: Any, url: str, data_dir: Path, storage_dir: Path, offscreen: bool) -> qt_window.PageGuard:
    """Between making the window and showing it: wires what has to happen to it."""
    global _window
    _window = window
    guard = qt_window.PageGuard(window, url, data_dir)
    window.events.before_show += guard.attach  # pywebview calls this on the window's thread
    window.events.shown += qt_window.leave_no_traces
    return guard


def cannot_open(problem: Exception, log: Path | None) -> int | None:
    """Tell the operator why Bridge does not open. The exit code; None when the error goes on as it is."""
    from bridge.one_bridge import NoPlace

    if isinstance(problem, NoPlace):
        if log is None:
            print(problem, file=sys.stderr, flush=True)
        elif shutil.which("notify-send"):
            subprocess.run(
                ["notify-send", "--app-name", WINDOW_TITLE, "--urgency", "critical", "Bridge did not open", str(problem)],
                check=False,
                timeout=10,
            )
        return 1
    return qt_window.cannot_open(problem, log)
