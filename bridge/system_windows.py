"""What Bridge needs from the system it runs on: the Windows half (see `bridge/system.py`)."""

from __future__ import annotations

import asyncio
import ctypes
import msvcrt
import os
import re
import subprocess
import sys
import webbrowser
import winreg
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from bridge import procjob, taskbar
from bridge.flash import find_window, flash_window, is_foreground
from bridge.flash import show_window as _show_window
from bridge.jobobject import assign_kill_on_close_job
from bridge.names import APP_ID, WINDOW_TITLE
from bridge.webview_guard import WebViewGuard, configure_webview_env, strip_debugging_switches

NAME = "windows"

_ICON = Path(__file__).with_name("gui") / "bridge.ico"


# ---- files ----


def data_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Bridge" if local else Path.home() / "AppData" / "Local" / "Bridge"


def full_name(folder: Path) -> Path:
    """The folder without Windows short names: codex's sandbox refuses to write in ``LONGNA~1``."""
    if "~" not in str(folder):
        return folder
    buffer = ctypes.create_unicode_buffer(32768)
    size = ctypes.windll.kernel32.GetLongPathNameW(str(folder), buffer, len(buffer))
    return Path(buffer.value) if 0 < size < len(buffer) else folder


LOCK_FLAGS = os.O_BINARY | os.O_NOINHERIT


def lock(fd: int) -> bool:
    """Lock an open file where it stands, at once. False when somebody else has it; Windows lets go of it
    when the process ends, however it ends."""
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    except OSError:
        return False
    return True


def unlock(fd: int) -> None:
    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


# ---- processes ----


def hold_bridge() -> None:
    """Everything that Bridge starts ends with it."""
    assign_kill_on_close_job()


def cannot_hold() -> str | None:
    """Why no harness can be started here; None when it can."""
    return None


def forget_venv() -> None:
    """Chats find Bridge's own Python first here, as they always have."""


START_FLAGS = procjob.CREATE_SUSPENDED


class ProcessJob(procjob.ProcessJob):
    """What one process starts ends with it. Start what `wrap` gives with `START_FLAGS`, then `adopt` it."""

    def wrap(self, argv: list[str]) -> list[str]:
        return list(argv)

    def program(self, path: str) -> str:
        return path

    def holds(self) -> bool:
        return True


def harness_job() -> ProcessJob | None:
    """What every harness process is held in. None: Bridge's own job object is enough here."""
    return None


async def kill_tree(pid: int) -> None:
    """End a process and everything it started."""
    killer = await asyncio.create_subprocess_exec(
        "taskkill", "/T", "/F", "/PID", str(pid),
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    await killer.wait()


# ---- what the operator opens ----


def local_file(url_path: str) -> str | None:
    """The file that the path of a ``file://`` address names; None when it names none on this PC."""
    path = url_path[1:] if re.match(r"^/[A-Za-z]:(?:[/\\]|$)", url_path) else url_path
    return path if re.match(r"^[A-Za-z]:[/\\]", path) else None


def is_program(path: Path) -> bool:
    """Whether opening it would run it, though its ending does not say so. Here it always does."""
    return False


def opener(preset: str, target: Any, which: Callable[[str], str | None]) -> list[str] | None:
    """The command that shows a file (an `openers.FileTarget`) in one of the known programs. None: `open_path` does it."""
    if preset == "vscode":
        code = which("code") or which("code.cmd")
        if not code:
            return None
        return [code, "-g", f"{target.path}:{target.line}"] if target.line is not None else [code, str(target.path)]
    if preset == "notepad":
        return [which("notepad.exe") or which("notepad") or "notepad.exe", str(target.path)]
    if preset == "explorer":
        return [which("explorer.exe") or which("explorer") or "explorer.exe", f"/select,{target.path}"]
    return None


def open_url(url: str) -> bool:
    return bool(webbrowser.open(url))


def open_path(path: Path) -> None:
    os.startfile(str(path))


def start_program(argv: list[str]) -> None:
    subprocess.Popen(argv, shell=False, close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW)


def leave_command(argv: list[str], variables: Mapping[str, str]) -> None:
    """How another computer gets what this one has used. For now nobody signs in to a Windows computer for that: it is the
    one that asks."""


def start_after(argv: list[str], folder: Path) -> None:
    """Start a program that is still there when Bridge has ended. Bridge's job holds everything that Bridge starts itself, so
    the desktop does it, by way of a shortcut in ``folder``, a place for such things."""
    from bridge.shortcut_windows import write_shortcut

    link = write_shortcut(
        {"path": str(folder / "start.lnk"), "target": argv[0], "arguments": subprocess.list2cmdline(argv[1:]), "working_directory": str(folder), "description": "Opens Bridge again"}
    )
    explorer = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
    subprocess.Popen([str(explorer), str(link)], close_fds=True)


# ---- the window ----


_WEBVIEW2 = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def window_problem() -> tuple[str, str] | None:
    """Why the window cannot open here, and what helps; None when it can."""
    for root, folder in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"), (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE"), (winreg.HKEY_CURRENT_USER, "SOFTWARE")):
        try:
            with winreg.OpenKey(root, f"{folder}\\{_WEBVIEW2}") as key:
                if str(winreg.QueryValueEx(key, "pv")[0]) not in ("", "0", "0.0.0.0"):
                    return None
        except OSError:
            continue
    return "Microsoft's WebView2 runtime is not installed", "https://developer.microsoft.com/microsoft-edge/webview2/"


def has_console() -> bool:
    if sys.stderr is None:
        return False
    try:
        return bool(ctypes.windll.kernel32.GetConsoleWindow())
    except (AttributeError, OSError):
        return True


def name_app(app_id: str) -> None:
    """Before there is a window: its own place in the taskbar, not Python's."""
    taskbar._set_app_id(app_id)


def show_window(title: str, pid: int, data_dir: Path) -> bool:
    """Bring the window of another Bridge to the front. False when it has none."""
    return _show_window(title, pid)


def needs_you(title: str) -> None:
    """Flash the taskbar button, unless the window is in front."""
    hwnd = find_window(title)
    if not is_foreground(hwnd):
        flash_window(hwnd)


def prepare_engine(disable_accessibility: bool | None, data_dir: Path, offscreen: bool) -> str:
    """Before pywebview makes its window. The text is for the log."""
    disabled = configure_webview_env(disable_accessibility=disable_accessibility, data_dir=data_dir)
    return f"webview renderer accessibility {'disabled' if disabled else 'enabled'}"


def window_options(offscreen: bool) -> dict[str, Any]:
    """More arguments for `webview.create_window`."""
    return {"x": -32000, "y": -32000, "focus": False} if offscreen else {}


def start_options(icon_dir: Path) -> dict[str, Any]:
    """More arguments for `webview.start`."""
    icon = icon_dir / "bridge.ico"
    return {"icon": str(icon)} if icon.is_file() else {}


def watch_window(window: Any, url: str, data_dir: Path, storage_dir: Path, offscreen: bool) -> WebViewGuard:
    """Between making the window and showing it: wires what has to happen to it."""
    guard = WebViewGuard(window, url, data_dir, storage_dir)

    taskbar_stamped = False
    relaunch_cmd = taskbar._relaunch_command()
    icon_res = f"{_ICON.resolve()},0" if _ICON.is_file() else None

    def _stamp_window_taskbar() -> None:
        nonlocal taskbar_stamped
        if taskbar_stamped:
            return
        hwnd = taskbar._window_hwnd(window)
        if hwnd and taskbar._stamp_window_taskbar_props(
            hwnd,
            app_id=APP_ID,
            relaunch_command=relaunch_cmd,
            display_name=WINDOW_TITLE,
            icon_resource=icon_res,
        ):
            taskbar_stamped = True

    def _tool_window_style() -> None:
        hwnd = taskbar._window_hwnd(window)
        if hwnd:
            taskbar._apply_tool_window_style(hwnd)

    if not offscreen:
        window.events.before_show += _stamp_window_taskbar
    window.events.before_show += guard.attach
    if offscreen:
        window.events.shown += _tool_window_style
    else:
        window.events.shown += _stamp_window_taskbar
    window.events.shown += guard.attach

    def _strip_debugging_env() -> None:
        try:
            strip_debugging_switches(os.environ)
        except Exception:
            pass

    window.events.shown += _strip_debugging_env
    return guard


def cannot_open(problem: Exception, log: Path | None) -> int | None:
    """Tell the operator why Bridge does not open. The exit code; None when the error goes on as it is."""
    return None
