"""What Bridge needs from the system it runs on: the Linux half (see `bridge/system.py`)."""

from __future__ import annotations

import fcntl
import os
import sys
from pathlib import Path
from typing import Any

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


def open_url(url: str) -> bool:
    raise NotImplementedError("Task 6")


def open_path(path: Path) -> None:
    raise NotImplementedError("Task 6")


def start_program(argv: list[str]) -> None:
    raise NotImplementedError("Task 6")


# ---- the window ----


def has_console() -> bool:
    """From the menu there is a stderr too, but nobody reads it."""
    return sys.stderr is not None and sys.stderr.isatty()


def name_app(app_id: str) -> None:
    """Qt's application has the name, from `prepare_engine` on."""


def show_window(title: str, pid: int, data_dir: Path) -> bool:
    """Bring the window of another Bridge to the front. False when it has none."""
    return doorbell.ring(data_dir)


_window: Any = None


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
    bell = doorbell.Doorbell(data_dir, lambda: qt_window.on_window_thread(lambda: qt_window.bring_forward(window)))
    window.events.before_show += guard.attach  # pywebview calls this on the window's thread
    window.events.shown += qt_window.leave_no_traces
    window.events.shown += bell.open
    window.events.closed += bell.close
    return guard


def cannot_open(problem: Exception, log: Path | None) -> int | None:
    """Tell the operator why Bridge does not open. The exit code; None when the error goes on as it is."""
    return qt_window.cannot_open(problem, log)
