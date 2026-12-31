"""What Bridge needs from the system it runs on: the Windows half (see `bridge/system.py`)."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import multiprocessing.connection as mp_connection
import msvcrt
import os
import re
import stat
import subprocess
import sys
import threading
import time
import webbrowser
import winreg
from collections.abc import Callable, Iterator, Mapping
from ctypes import wintypes
from pathlib import Path
from typing import Any

from bridge import at_login, doorbell, procjob, shortcut_windows, taskbar
from bridge.flash import find_window, flash_window, is_foreground
from bridge.flash import show_window as _show_window
from bridge.jobobject import assign_kill_on_close_job
from bridge.names import APP_ID, WINDOW_TITLE
from bridge.webview_guard import WebViewGuard, configure_webview_env, keep_user_data_folder, strip_debugging_switches

NAME = "windows"

WINDOW_START_FLAGS = subprocess.CREATE_NO_WINDOW

_ICON = Path(__file__).with_name("gui") / "bridge.ico"


def own_display() -> dict[str, str]:
    """Windows has none of the display variables to pass on."""
    return {}


def window_environment(base: Mapping[str, str], display: Mapping[str, str]) -> dict[str, str]:
    """On Windows nothing is replaced."""
    return dict(base)


def ended_by_somebody(returncode: int) -> bool:
    """Windows has no signal that says so: a window that ends before it shows has failed."""
    return False


def join_bridge() -> None:
    """The window's process is in Bridge's job as every child is."""


# ---- files ----


def data_dir() -> Path:
    local = os.environ.get("LOCALAPPDATA")
    return Path(local) / "Bridge" if local else Path.home() / "AppData" / "Local" / "Bridge"


def phone_keys_path() -> Path:
    """The phones' public keys (docs/phone.md)."""
    return Path(r"C:\ProgramData\Bridge\phone-keys")


# What would let somebody change a file, or a folder on the way to it, or give themself the right to. Each right is
# asked for by itself: a generic one is refused as soon as one of its parts is, and would hide the others.
_WRITE_DATA, _APPEND_DATA = 0x0002, 0x0004  # on a folder: ADD_FILE and ADD_SUBDIRECTORY
_DELETE_CHILD, _DELETE, _WRITE_DAC, _WRITE_OWNER = 0x0040, 0x00010000, 0x00040000, 0x00080000
_FILE_RIGHTS = (_WRITE_DATA, _APPEND_DATA, _DELETE, _WRITE_DAC, _WRITE_OWNER)
_ABOVE_RIGHTS = (_DELETE_CHILD, _DELETE, _WRITE_DAC, _WRITE_OWNER)
# New things may be made in a folder further up, as in C:\\ProgramData; not in the file's own.
_PARENT_RIGHTS = (_WRITE_DATA, _APPEND_DATA, *_ABOVE_RIGHTS)


def _denied(path: str, right: int) -> bool:
    """Whether the system refuses to open this with that right. Opening changes nothing."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    # Share everything, only what is there, and folders as well.
    handle = kernel32.CreateFileW(path, right, 0x7, None, 3, 0x02000000, None)
    if handle == ctypes.c_void_p(-1).value:
        return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED; anything else does not tell
    kernel32.CloseHandle(handle)
    return False


def could_change(path: Path) -> str | None:
    """Why this user could change the file, replace it, or give themself the right to; None when they could not. What
    cannot be told is "could"."""
    try:
        real = Path(os.path.realpath(path, strict=True))
        if os.path.normcase(real) != os.path.normcase(os.path.abspath(path)):
            return "it is reached through a link"
        for up, each in enumerate((real, *real.parents)):
            for right in _FILE_RIGHTS if up == 0 else _PARENT_RIGHTS if up == 1 else _ABOVE_RIGHTS:
                if not _denied(str(each), right):
                    return f"Bridge's own user could change {each} (right {right:#x})"
    except OSError as exc:
        return f"it cannot be told who can write it ({exc})"
    return None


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


# ---- the doorbell ----


def bell_address(data_dir: Path) -> str:
    """The named pipe of the Bridge on this data folder."""
    return rf"\\.\pipe\bridge-{at_login.folder_key(data_dir)}"


def bell_listen(data_dir: Path) -> Any:
    """Open the pipe that callers ring. Raises OSError when it cannot."""
    return mp_connection.Listener(bell_address(data_dir), family="AF_PIPE")


def bell_accept(listener: Any) -> Any:
    """The next caller. Raises OSError when the listener cannot accept."""
    return listener.accept()


def bell_read(visitor: Any, max_bytes: int, timeout: float) -> bytes | None:
    """One message of at most max_bytes. None on silence, a close, or too much. Never unpickles."""
    try:
        if timeout <= 0 or not visitor.poll(timeout):
            return None
        data = visitor.recv_bytes(max_bytes)
    except (OSError, EOFError, ValueError):
        return None
    if not isinstance(data, (bytes, bytearray)) or len(data) > max_bytes:
        return None
    return bytes(data)


def bell_write(visitor: Any, data: bytes, timeout: float) -> None:
    """One JSON object as bytes, never pickled."""
    if timeout <= 0:
        raise OSError("the doorbell timed out")
    visitor.send_bytes(data)


def bell_wake(listener: Any, address: Any) -> None:
    """Wake a thread that waits in accept, with a connection of our own."""
    done = threading.Event()

    def _wake() -> None:
        conn = None
        try:
            conn = mp_connection.Client(address, family="AF_PIPE")
        except (OSError, EOFError):
            conn = None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        done.set()

    threading.Thread(target=_wake, name="bridge-doorbell-wake", daemon=True).start()
    done.wait(1.0)


def bell_close(thing: Any) -> None:
    try:
        thing.close()
    except OSError:
        pass


def bell_remove(address: Any) -> None:
    """A named pipe leaves nothing behind."""
    return None


def bell_exchange(data_dir: Path, data: bytes, timeout: float) -> bytes | None:
    """Connect, send and receive as one exchange, in a thread that ring waits for until its deadline."""
    if timeout <= 0:
        return None
    deadline = time.monotonic() + timeout
    box: list[bytes | None] = []
    done = threading.Event()

    def _exchange() -> None:
        conn = None
        try:
            conn = mp_connection.Client(bell_address(data_dir), family="AF_PIPE")
            conn.send_bytes(data)
            remaining = deadline - time.monotonic()
            if remaining > 0 and conn.poll(remaining):
                got = conn.recv_bytes(doorbell.MAX_FRAME)
                box.append(bytes(got) if isinstance(got, (bytes, bytearray)) else None)
            else:
                box.append(None)
        except (OSError, EOFError, ValueError):
            box.append(None)
        finally:
            if conn is not None:
                try:
                    conn.close()
                except OSError:
                    pass
            done.set()

    threading.Thread(target=_exchange, name="bridge-doorbell-ring", daemon=True).start()
    done.wait(timeout)
    if not done.is_set() or not box:
        return None
    answer = box[0]
    return answer if isinstance(answer, bytes) and len(answer) <= doorbell.MAX_FRAME else None


# ---- processes ----


def hold_bridge() -> None:
    """Everything that Bridge starts ends with it."""
    assign_kill_on_close_job()


def cannot_hold() -> str | None:
    """Why no harness can be started here; None when it can."""
    return None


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


def start_detached(argv: list[str], folder: Path) -> subprocess.Popen[bytes]:
    """A program without a console, in a process group of its own and, where the caller's job lets it, out of that job,
    so that it does not end with whoever started it."""
    nothing = subprocess.DEVNULL
    how: dict[str, Any] = {"cwd": folder, "stdin": nothing, "stdout": nothing, "stderr": nothing}
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        return subprocess.Popen(argv, creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB, **how)
    except OSError:
        return subprocess.Popen(argv, creationflags=flags, **how)  # the job does not allow it


# ---- starting at the login: a task of Task Scheduler, and a shortcut in the Startup folder ----


def _task(data_dir: Path) -> tuple[str, Path | None]:
    """The task of this data folder, and for the usual one the shortcut that runs it at the logon."""
    name = at_login.name_for(data_dir)
    if name != at_login.USUAL:
        return name, None
    return "Bridge", at_login.startup_dir() / "Bridge.lnk"


def _registered(name: str) -> bool:
    return at_login.run(["schtasks", "/query", "/tn", name])[0] == 0


def _powershell(argv: list[str], variables: Mapping[str, str]) -> None:
    at_login.must(argv, env={**os.environ, **variables}, timeout=60.0)


def at_login_on(data_dir: Path, uv: Path, repo: Path) -> list[str]:
    """Register the task and, for the usual data folder, write the shortcut. Nothing is started. The sentences to say."""
    name, link = _task(data_dir)
    windowless = uv.with_name("uvw" + uv.suffix)
    program = str(windowless if windowless.is_file() else uv)
    _powershell(*at_login.task(name, program, at_login.arguments(repo, None if link else data_dir, "--background"), str(repo)))
    if link is None:
        return [at_login.NEXT_START.format("task"), f"The task {name} is for this data folder only and is not started at the logon."]
    # Through `bridge --start` and not schtasks, which would flash a console.
    shortcut_windows.write_shortcut(
        {"path": str(link), "target": program, "arguments": subprocess.list2cmdline(at_login.arguments(repo, None, "--start")), "working_directory": str(repo), "description": "Starts Bridge"}
    )
    return [f"Bridge now starts at the logon. {at_login.NEXT_START.format('task')}"]


def at_login_off(data_dir: Path) -> None:
    """Remove the shortcut and the task. A Bridge that runs goes on: its chats are the operator's."""
    name, link = _task(data_dir)
    if link is not None:
        link.unlink(missing_ok=True)
    if _registered(name):
        _powershell(["powershell", "-NoProfile", "-NonInteractive", "-Command", at_login.UNREGISTER], {"BRIDGE_TASK_NAME": name})


def at_login_state(data_dir: Path) -> bool:
    name, link = _task(data_dir)
    return (link is None or link.exists()) and _registered(name)


def start_background(data_dir: Path) -> bool:
    """Run the task of this data folder. False where there is none."""
    name, _link = _task(data_dir)
    if not _registered(name):
        return False
    at_login.must(["schtasks", "/run", "/tn", name])
    return True


_GONE_WITHIN_S = 10.0  # for a process that was ended to let go of the folder


@contextlib.contextmanager
def _created(pid: int) -> Iterator[float | None]:
    """When a process was created, as a `time.time()`; None where that cannot be read. While inside, the number stays
    that process's: Windows gives it to no other as long as a handle is open."""
    kernel = procjob._api()[0]
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not handle or not kernel.GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            yield None
        else:
            ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
            yield ticks / 1e7 - 11644473600  # 100 ns steps since 1601 -> seconds since 1970
    finally:
        if handle:
            kernel.CloseHandle(handle)


def end_background(data_dir: Path, asked: float) -> None:
    """End what `start_background` started and did not come to answer. Ending the task ends uv only, so the Bridge that
    has the folder is ended by its number, and only where `at_login.may_end` says that the task can have started it."""
    from bridge.one_bridge import LOCK_NAME, Place

    name, _link = _task(data_dir)
    if not _registered(name):
        return
    at_login.run(["schtasks", "/end", "/tn", name])  # it fails where the task does not run any more
    if not (Path(data_dir) / LOCK_NAME).exists():
        return
    place = Place(data_dir)
    if place.take(sign=False):
        place.leave()
        return
    if not (holder := place.holder()):
        return
    with _created(holder) as created:
        reply = doorbell.ring(data_dir, {"ask": "start"}) or {}
        if not at_login.may_end(created, asked, reply.get("said")):
            return
        at_login.run(["taskkill", "/T", "/F", "/PID", str(holder)])
    until = time.monotonic() + _GONE_WITHIN_S  # the lock goes a moment after the process
    while time.monotonic() < until:
        if place.take(sign=False):
            place.leave()
            return
        time.sleep(0.05)


def renew_desktop_variables() -> None:
    """The task runs in the session of whoever is logged on, and has its variables."""


def end_what_was_left() -> None:
    """Bridge's job object has ended all of an earlier one's."""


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
    link = shortcut_windows.write_shortcut(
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


def unheard() -> bool:
    """Whether a sentence on stderr may reach nobody, so that it has to be shown too. A message box waits to be
    clicked, and whoever gave a file as stderr (`after.py`) reads it and must not be held up."""
    if sys.stderr is None:
        return True
    if has_console():
        return False
    try:
        return not stat.S_ISREG(os.fstat(sys.stderr.fileno()).st_mode)
    except (OSError, ValueError):
        return True


def name_app(app_id: str) -> None:
    """Before there is a window: its own place in the taskbar, not Python's."""
    taskbar._set_app_id(app_id)


def _allow_set_foreground_window() -> None:
    try:
        ctypes.windll.user32.AllowSetForegroundWindow(wintypes.DWORD(0xFFFFFFFF))  # ASFW_ANY
    except Exception:  # whatever it is: the second start must ring
        pass


def show_window(title: str, pid: int, data_dir: Path) -> str | None:
    """Pass on this process's foreground right, then ask the other Bridge to show its window."""
    _allow_set_foreground_window()
    reply = doorbell.ring(data_dir, {"ask": "window", "display": own_display()})
    if isinstance(reply, dict):
        said = reply.get("said")
        if said in ("coming", "wait"):
            return said
    return None


def show_own_window() -> bool:
    """Bring this Bridge's window to the front. False when there is none, or it hangs."""
    return _show_window(WINDOW_TITLE, os.getpid())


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
    window.events.before_show += lambda: keep_user_data_folder()  # by then pywebview has loaded its engine's code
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


def _message_box(title: str, text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
    except (AttributeError, OSError):
        pass


def cannot_open(problem: Exception, log: Path | None) -> int | None:
    """Tell the operator why Bridge does not open. The exit code; None when the error goes on as it is."""
    from bridge.one_bridge import NoPlace
    from bridge.window_host import WindowDied

    if isinstance(problem, (NoPlace, WindowDied)):
        if has_console():
            print(problem, file=sys.stderr, flush=True)
        else:
            _message_box("Bridge did not open", str(problem))
        return 1
    return None
