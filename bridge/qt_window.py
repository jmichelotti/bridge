"""Bridge's window on Linux: what pywebview's Qt side leaves open (ON-044).

pywebview draws the window with PySide6. Bridge makes the application itself, so that it has Bridge's name and icon
before there is a window; answers what the page asks permission for; and loads the page again when its process dies.
"""

from __future__ import annotations

import ctypes
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from bridge.names import WINDOW_TITLE
from bridge.webview_guard import CrashRecord, crash_log_path, record_crash

# A page that dies more often than this within a minute may do so because of what it shows.
LOADS_A_MINUTE = 3
_MINUTE_S = 60.0
_COMES_WITHIN_MS = 500

# What Mint and Ubuntu call the packages of the libraries that a fresh installation may lack.
_PACKAGES = {"libxcb-cursor.so.0": "libxcb-cursor0", "libxkbfile.so.1": "libxkbfile1"}

# Set for Bridge's own window. A program that a chat starts would take them for its own.
_OURS = ("QT_API", "QT_QPA_PLATFORM", "QT_STYLE_OVERRIDE", "QT_QUICK_BACKEND", "QT_XCB_GL_INTEGRATION", "QTWEBENGINE_CHROMIUM_FLAGS")
_DEBUGGING = "QTWEBENGINE_REMOTE_DEBUGGING"
_before: dict[str, str | None] = {}


class MissingLibrary(RuntimeError):
    """A system library that Qt needs is not installed. The text says which one, and the command for it."""


def missing_library(problem: Exception) -> MissingLibrary | None:
    """What the system says when it cannot load something, in words for the operator; None if it is about something else."""
    found = re.search(r"(\S+\.so[.\d]*): cannot open shared object file", str(problem))
    if found is None:
        return None
    package = _PACKAGES.get(found[1])
    if package is None:
        return MissingLibrary(f"Bridge needs the system library {found[1]}, which is not installed.")
    return MissingLibrary(f"Bridge needs the system package {package}. Run: sudo apt install {package}")


def _draws_with_x11() -> bool:
    chosen = os.environ.get("QT_QPA_PLATFORM", "")
    return chosen.startswith("xcb") if chosen else os.environ.get("XDG_SESSION_TYPE") != "wayland"


def _load() -> None:
    """Everything of Qt's that the window needs."""
    import PySide6
    from PySide6 import QtWebEngineWidgets  # noqa: F401  # Qt wants it loaded before there is an application

    if _draws_with_x11():
        # Qt itself would end the whole process with a text that nobody sees.
        ctypes.CDLL(str(Path(PySide6.__file__).parent / "Qt" / "plugins" / "platforms" / "libqxcb.so"))


def problem() -> tuple[str, str] | None:
    """Why no window can open here, and the command that helps, if there is one. It opens none."""
    try:
        _load()
    except (ImportError, OSError) as exc:
        said, _, command = str(missing_library(exc) or exc).partition(" Run: ")
        return said, command
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return "there is no desktop in this session. Try it in a terminal on the desktop", ""
    return None


def prepare(name: str, icon: Path, offscreen: bool) -> None:
    """Before pywebview makes its window: the application that window will belong to."""
    _before.update({key: os.environ.get(key) for key in _OURS})
    os.environ["QT_API"] = "pyside6"
    # Qt draws in this process, where Windows has one for that. A graphics driver that fails would take Bridge and every
    # chat along, so Bridge draws without it. That costs little: it is a page of text.
    os.environ["QT_QUICK_BACKEND"] = "software"
    os.environ["QT_XCB_GL_INTEGRATION"] = "none"
    if offscreen:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    try:
        _load()
    except (ImportError, OSError) as exc:
        missing = missing_library(exc)
        if missing is None:
            raise
        raise missing from exc
    _let_threads_go()
    _make_application(name, icon)


def _let_threads_go() -> None:
    """pywebview answers a call of the page in a thread that waits for the page. One whose page was closed or loaded
    again waits for ever, and would keep the process running after the window has closed."""
    import webview.util

    class Answer(threading.Thread):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **{**kwargs, "daemon": True})

    webview.util.Thread = Answer


def _make_application(name: str, icon: Path) -> None:
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    # The panel finds the menu entry of a window by this name (StartupWMClass).
    app = QApplication.instance() or QApplication([name])
    app.setApplicationName(name)
    app.setDesktopFileName(name)
    app.setWindowIcon(QIcon(str(icon)))
    for told in (signal.SIGTERM, signal.SIGHUP):  # at the end of the session; pywebview sees to SIGINT itself
        signal.signal(told, lambda *_: on_window_thread(app.quit))


def leave_no_traces() -> None:
    """Once the window shows: the environment as it was, for what Bridge starts from now on."""
    os.environ.pop(_DEBUGGING, None)  # a test's
    for key, value in _before.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def on_window_thread(fn: Callable[[], None]) -> None:
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    QTimer.singleShot(0, QApplication.instance(), fn)


def mark(window: Any) -> None:
    """Mark the window's button in the panel, until the operator comes."""
    from PySide6.QtWidgets import QApplication

    QApplication.alert(window.native)


def bring_forward(window: Any) -> None:
    """Show the window in front of the others. A desktop may not allow that; then its button is marked."""
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication

    native = window.native
    native.setWindowState(native.windowState() & ~Qt.WindowState.WindowMinimized)  # and maximized if it was that before
    native.show()
    native.raise_()
    native.activateWindow()
    QTimer.singleShot(_COMES_WITHIN_MS, QApplication.instance(), lambda: mark(window))  # does nothing to a window that is in front


def may_have(permission: Any, origin: str, own: str) -> bool:
    """Whether a page gets what it asks for: Bridge's own the clipboard, and nothing else to anybody."""
    from PySide6.QtWebEngineCore import QWebEnginePermission

    asks, is_ours = urlsplit(origin), urlsplit(own)
    return permission == QWebEnginePermission.PermissionType.ClipboardReadWrite and (asks.scheme, asks.netloc) == (is_ours.scheme, is_ours.netloc)


def tell(window: Any, text: str, again: Callable[[], None], close: Callable[[], None]) -> None:
    """A box over the window, drawn by Qt: a page would need the process that does not stay. The window's own cross
    does nothing while it is there."""
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(QMessageBox.Icon.Warning, WINDOW_TITLE, text, parent=window.native)
    box.addButton("Load it again", QMessageBox.ButtonRole.AcceptRole)
    leave = box.addButton("Close Bridge", QMessageBox.ButtonRole.DestructiveRole)
    box.finished.connect(lambda _result: close() if box.clickedButton() is leave else again())
    box.open()


class PageGuard:
    """Loads the page again when its process dies. Bridge and its chats run in another and notice nothing."""

    def __init__(self, window: Any, url: str, data_dir: Path, storage_dir: Path, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._window, self._url, self._data_dir, self._clock = window, url, Path(data_dir), clock
        self._cache = Path(storage_dir) / "Cache"
        self._deaths: list[float] = []
        self._count = 0
        self._stopped = False

    def attach(self) -> None:
        """Once the window is made, on its thread."""
        from PySide6.QtWebEngineCore import QWebEngineProfile

        native = self._window.native
        page = native.webview.page()
        page.loadFinished.disconnect()  # pywebview's puts its scripts also into a page that has only begun to load
        page.loadFinished.connect(lambda ok: native.on_load_finished() if ok else None)
        page.featurePermissionRequested.disconnect()  # pywebview's answer fails, and then the page waits for ever
        page.permissionRequested.connect(self._asked)
        page.profile().setPersistentPermissionsPolicy(QWebEngineProfile.PersistentPermissionsPolicy.StoreInMemory)
        page.profile().setCachePath(str(self._cache))  # else all Bridges of a user would write into the same one
        page.renderProcessTerminated.connect(self._died)

    def stop(self) -> None:
        """The window is closed. Its page goes too, and that is no crash."""
        self._stopped = True

    def restart_engine(self, *, disable_accessibility: bool = False) -> dict[str, Any]:
        """Load the page again, as its own button for that asks."""
        if self._stopped:
            return {"ok": False, "error": "The window is closed."}
        on_window_thread(self._load)
        return {"ok": True}

    def _asked(self, permission: Any) -> None:
        if may_have(permission.permissionType(), permission.origin().toString(), self._url):
            permission.grant()
        else:
            permission.deny()

    def _load(self) -> None:
        from PySide6.QtCore import QUrl

        if not self._stopped:
            self._window.native.webview.page().load(QUrl(self._url))

    def _died(self, status: Any, exit_code: int) -> None:
        if self._stopped:
            return
        reason = status.name.removesuffix("TerminationStatus").lower()
        self._count += 1
        self._write_down(reason, exit_code)
        now = self._clock()
        self._deaths = [at for at in self._deaths if now - at < _MINUTE_S] + [now]
        if len(self._deaths) <= LOADS_A_MINUTE:
            on_window_thread(self._load)
            return
        text = (
            f"Bridge's page stopped {len(self._deaths)} times within a minute, so Bridge does not load it again by itself. "
            f"Your chats go on.\n\nThe last time it {_IN_WORDS.get(reason, reason)} (code {exit_code}). More is in {crash_log_path(self._data_dir)}."
        )
        tell(self._window, text, self._load, lambda: on_window_thread(self._window.native.close))

    def _write_down(self, reason: str, exit_code: int) -> None:
        from PySide6.QtWebEngineCore import qWebEngineChromiumVersion

        record = CrashRecord(
            timestamp=datetime.now().isoformat(timespec="seconds"),
            kind="RenderProcessExited",
            reason=reason,
            exit_code=exit_code,
            exit_label=str(exit_code),
            process_description="",
            source_module="",
            crash_count=self._count,
            log_path=str(crash_log_path(self._data_dir)),
            crashpad_dir="",
            runtime_version=qWebEngineChromiumVersion(),
        )
        record_crash(self._data_dir, record)


_IN_WORDS = {"normal": "ended", "abnormal": "ended with an error", "crashed": "crashed", "killed": "was killed"}


def cannot_open(problem: Exception, log: Path | None) -> int | None:
    """Bridge does not open, and whoever clicked its icon would see nothing. ``log`` is None in a terminal."""
    known = isinstance(problem, MissingLibrary)
    if log is None:
        if known:
            print(problem, file=sys.stderr, flush=True)
    elif notify := shutil.which("notify-send"):
        text = str(problem) if known else f"{type(problem).__name__}: {problem}\nMore is in {log}"
        subprocess.run([notify, "--app-name", WINDOW_TITLE, "--urgency", "critical", "Bridge did not open", text], check=False, timeout=10)
    return 1 if known else None
