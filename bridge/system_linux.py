"""What Bridge needs from the system it runs on: the Linux half (see `bridge/system.py`)."""

from __future__ import annotations

import fcntl
import os
import sys
from pathlib import Path
from typing import Any

NAME = "linux"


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
    raise NotImplementedError("Task 3")


def cannot_hold() -> str | None:
    """Why no harness can be started here; None when it can."""
    raise NotImplementedError("Task 3")


START_FLAGS = 0


class ProcessJob:
    def __init__(self) -> None:
        raise NotImplementedError("Task 3")


def harness_job() -> ProcessJob | None:
    """What every harness process is held in."""
    raise NotImplementedError("Task 3")


async def kill_tree(pid: int) -> None:
    """End a process and everything it started."""
    raise NotImplementedError("Task 3")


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
    raise NotImplementedError("Task 4")


def show_window(title: str, pid: int, data_dir: Path) -> bool:
    """Bring the window of another Bridge to the front. False when it has none."""
    raise NotImplementedError("Task 5")


def needs_you(title: str) -> None:
    raise NotImplementedError("Task 4")


def prepare_engine(disable_accessibility: bool | None, data_dir: Path, offscreen: bool) -> str:
    """Before pywebview makes its window. The text is for the log."""
    raise NotImplementedError("Task 4")


def window_options(offscreen: bool) -> dict[str, Any]:
    """More arguments for `webview.create_window`."""
    return {}


def start_options(icon_dir: Path) -> dict[str, Any]:
    """More arguments for `webview.start`."""
    raise NotImplementedError("Task 4")


def watch_window(window: Any, url: str, data_dir: Path, storage_dir: Path, offscreen: bool) -> Any:
    """Between making the window and showing it: wires what has to happen to it."""
    raise NotImplementedError("Task 4")
