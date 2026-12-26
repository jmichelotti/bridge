"""What Bridge needs from the system it runs on: the Linux half (see `bridge/system.py`)."""

from __future__ import annotations

import fcntl
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bridge import doorbell, qt_window, scopes
from bridge.names import APP_NAME, TEST_APP_NAME
from bridge.scopes import ProcessJob

NAME = "linux"

_ICON = Path(__file__).with_name("gui") / "bridge.png"


# ---- files ----


def data_dir() -> Path:
    share = os.environ.get("XDG_DATA_HOME", "")
    return (Path(share) if os.path.isabs(share) else Path.home() / ".local" / "share") / "bridge"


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


# ---- processes ----


def hold_bridge() -> None:
    """Everything that Bridge starts ends with it."""
    scopes.hold_bridge()


def cannot_hold() -> str | None:
    """Why no harness can be started here; None when it can."""
    return scopes.cannot_hold()


def forget_venv() -> None:
    """`uv run` puts Bridge's own Python first on the PATH. A chat would take it for the machine's, and install into it."""
    own = os.environ.get("VIRTUAL_ENV", "")
    if own and Path(own) == Path(sys.prefix):
        del os.environ["VIRTUAL_ENV"]
        os.environ["PATH"] = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if Path(p) != Path(own) / "bin")


START_FLAGS = 0


def harness_job() -> ProcessJob | None:
    """What every harness process is held in. An OSError says why it cannot be."""
    return ProcessJob()


async def kill_tree(pid: int) -> None:
    """End a process and everything it started."""
    await scopes.kill_tree(pid)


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


def name_app(app_id: str) -> None:
    """Qt's application has the name, from `prepare_engine` on."""


def show_window(title: str, pid: int, data_dir: Path) -> bool:
    """Bring the window of another Bridge to the front. False when it has none."""
    return doorbell.ring(data_dir)


_window: Any = None
_COMES_WITHIN_S = 1.5  # less than a second start waits for an answer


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
    guard = qt_window.PageGuard(window, url, data_dir, storage_dir)

    def _come_forward() -> bool:
        """Whether the window's thread has seen to it. One that hangs does not, and then nobody waits for the window."""
        done = threading.Event()

        def _bring() -> None:
            try:
                qt_window.bring_forward(window)
            finally:
                done.set()

        qt_window.on_window_thread(_bring)
        return done.wait(_COMES_WITHIN_S)

    bell = doorbell.Doorbell(data_dir, _come_forward)
    window.events.before_show += guard.attach  # pywebview calls this on the window's thread
    window.events.shown += qt_window.leave_no_traces
    window.events.shown += bell.open
    window.events.closed += bell.close
    return guard


def cannot_open(problem: Exception, log: Path | None) -> int | None:
    """Tell the operator why Bridge does not open. The exit code; None when the error goes on as it is."""
    return qt_window.cannot_open(problem, log)
