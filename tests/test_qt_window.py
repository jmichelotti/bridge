"""Bridge's window on Linux, with stand-ins for Qt's objects (ON-044). The real one is in tests/e2e."""

from __future__ import annotations

import ctypes
import json
import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

if os.name == "nt":
    pytest.skip("Linux: the window that Qt draws", allow_module_level=True)
pytest.importorskip("PySide6", reason="the window needs PySide6")

from PySide6.QtWebEngineCore import QWebEnginePage, QWebEnginePermission

import bridge.app as app_mod
from bridge import qt_window, system

pytestmark = pytest.mark.window

URL = "http://127.0.0.1:5000/?token=secret"
KIND = QWebEnginePermission.PermissionType
CRASHED = QWebEnginePage.RenderProcessTerminationStatus.CrashedTerminationStatus


class Signal:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    def connect(self, fn: Any) -> None:
        self.calls.append(fn)

    def disconnect(self, *_fn: Any) -> None:
        self.calls.clear()

    def emit(self, *args: Any) -> None:
        for fn in list(self.calls):
            fn(*args)


class Handlers(list):
    """Those of a pywebview event."""

    def __iadd__(self, fn: Any) -> Handlers:
        self.append(fn)
        return self


class Page:
    def __init__(self) -> None:
        self.renderProcessTerminated, self.permissionRequested, self.featurePermissionRequested = Signal(), Signal(), Signal()
        self.featurePermissionRequested.connect(lambda *_a: pytest.fail("pywebview answers, with arguments Qt does not take"))
        self.loadFinished = Signal()
        self.loaded: list[str] = []
        self.caches: list[str] = []

    def load(self, url: Any) -> None:
        self.loaded.append(url.toString())

    def profile(self) -> Any:
        return SimpleNamespace(setPersistentPermissionsPolicy=lambda _p: None, setCachePath=self.caches.append)


def a_window(page: Page, in_front: bool = False) -> Any:
    native = SimpleNamespace(webview=SimpleNamespace(page=lambda: page), isActiveWindow=lambda: in_front, injected=0)

    def on_load_finished() -> None:  # pywebview puts its own scripts into the page
        native.injected += 1

    native.on_load_finished = on_load_finished
    page.loadFinished.connect(lambda _ok: on_load_finished())
    return SimpleNamespace(native=native)


@pytest.fixture(autouse=True)
def _at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """There is no window's thread here."""
    monkeypatch.setattr(qt_window, "on_window_thread", lambda fn: fn())


@pytest.mark.parametrize(
    ("kind", "origin", "expected"),
    [
        (KIND.ClipboardReadWrite, "http://127.0.0.1:5000/", True),
        (KIND.ClipboardReadWrite, "http://127.0.0.1:5001/", False),  # some other program's page
        (KIND.ClipboardReadWrite, "http://localhost:5000/", False),
        (KIND.ClipboardReadWrite, "https://127.0.0.1:5000/", False),
        (KIND.ClipboardReadWrite, "https://example.org/", False),
        (KIND.ClipboardReadWrite, "", False),
        (KIND.MediaAudioCapture, "http://127.0.0.1:5000/", False),
        (KIND.Notifications, "http://127.0.0.1:5000/", False),
        (KIND.Geolocation, "http://127.0.0.1:5000/", False),
    ],
)
def test_only_the_clipboard_and_only_for_bridge(tmp_path: Path, kind: Any, origin: str, expected: bool) -> None:
    from PySide6.QtCore import QUrl

    assert qt_window.may_have(kind, origin, URL) is expected
    page, said = Page(), []
    qt_window.PageGuard(a_window(page), URL, tmp_path).attach()
    asked = SimpleNamespace(permissionType=lambda: kind, origin=lambda: QUrl(origin), grant=lambda: said.append(True), deny=lambda: said.append(False))
    page.permissionRequested.emit(asked)
    page.featurePermissionRequested.emit(origin, kind)  # pywebview's own answer is out of the way
    assert said == [expected]


def test_a_page_that_dies_is_loaded_again_three_times_a_minute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    told: list[tuple[str, Any]] = []
    monkeypatch.setattr(qt_window, "tell", lambda _window, text, again, close: told.append((text, again)))
    page = Page()
    guard = qt_window.PageGuard(a_window(page), URL, tmp_path, clock=lambda: now)
    guard.attach()

    for at in (1000.0, 1010.0, 1020.0):
        now = at
        page.renderProcessTerminated.emit(CRASHED, 139)
    assert page.loaded == [URL] * 3 and told == []

    now = 1030.0
    page.renderProcessTerminated.emit(CRASHED, 139)
    assert page.loaded == [URL] * 3  # it may die because of what it shows
    [(text, again)] = told
    assert "4 times" in text and "crashed" in text and "139" in text and str(tmp_path / "logs" / "crashes.jsonl") in text
    again()
    assert page.loaded == [URL] * 4

    now = 1091.0  # quiet for 61 seconds
    page.renderProcessTerminated.emit(CRASHED, 9)
    assert page.loaded == [URL] * 5 and len(told) == 1

    lines = [json.loads(line) for line in (tmp_path / "logs" / "crashes.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(line["kind"], line["exit_code"], line["crash_count"]) for line in lines] == [
        ("RenderProcessExited", 139, 1), ("RenderProcessExited", 139, 2), ("RenderProcessExited", 139, 3), ("RenderProcessExited", 139, 4),
        ("RenderProcessExited", 9, 5),
    ]
    assert lines[0]["reason"] == "crashed" and lines[0]["runtime_version"]


def test_a_page_that_goes_with_the_window_is_not_loaded_again(tmp_path: Path) -> None:
    page = Page()
    guard = qt_window.PageGuard(a_window(page), URL, tmp_path)
    guard.attach()
    guard.stop()
    page.renderProcessTerminated.emit(CRASHED, 9)
    assert page.loaded == [] and not (tmp_path / "logs").exists()


def test_nothing_is_put_into_a_page_that_did_not_load(tmp_path: Path) -> None:
    """A load that another one cuts short has "finished" too, and the next page is only beginning then."""
    page = Page()
    window = a_window(page)
    qt_window.PageGuard(window, URL, tmp_path).attach()
    page.loadFinished.emit(False)
    assert window.native.injected == 0
    page.loadFinished.emit(True)
    assert window.native.injected == 1


def test_the_pages_engine_is_given_no_folder_to_keep_it_in(tmp_path: Path) -> None:
    """A private profile keeps it in memory. A cache path would put the address with the token on the disk again."""
    page = Page()
    qt_window.PageGuard(a_window(page), URL, tmp_path).attach()
    assert page.caches == []


def test_a_window_that_hangs_says_that_it_did_not_come_forward(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The window's process says it to the service, which then puts a new one in its place (test_window_process.py)."""
    came: list[Any] = []
    monkeypatch.setattr(qt_window, "bring_forward", came.append)
    monkeypatch.setattr("bridge.system_linux._window", None)
    assert system.show_own_window() is False  # there is none yet
    window = a_window(Page())
    window.events = SimpleNamespace(before_show=Handlers(), shown=Handlers(), closed=Handlers())
    system.watch_window(window, URL, tmp_path, tmp_path / "webview", False)
    monkeypatch.setattr(qt_window, "on_window_thread", lambda fn: fn())
    assert system.show_own_window() is True and came == [window]
    monkeypatch.setattr(qt_window, "on_window_thread", lambda _fn: None)  # it does not get to it
    assert system.show_own_window() is False


def test_the_page_can_be_loaded_again_by_hand(tmp_path: Path) -> None:
    page = Page()
    guard = qt_window.PageGuard(a_window(page), URL, tmp_path)
    guard.attach()
    assert guard.restart_engine(disable_accessibility=True)["ok"] is True
    assert page.loaded == [URL]
    guard.stop()
    assert guard.restart_engine()["ok"] is False


@pytest.mark.parametrize("in_front", [True, False])
def test_only_a_window_that_is_not_in_front_is_marked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, in_front: bool) -> None:
    marked: list[Any] = []
    monkeypatch.setattr(qt_window, "mark", marked.append)
    monkeypatch.setattr("bridge.system_linux._window", None)
    system.needs_you("Bridge")  # before there is a window
    window = a_window(Page(), in_front)
    window.events = SimpleNamespace(before_show=Handlers(), shown=Handlers(), closed=Handlers())
    system.watch_window(window, URL, tmp_path, tmp_path / "webview", False)
    system.needs_you("Bridge")
    assert marked == ([] if in_front else [window])


def test_from_the_menu_it_writes_a_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from bridge import service

    monkeypatch.setattr(sys, "stderr", SimpleNamespace(isatty=lambda: True))
    assert service.setup_stderr_log(tmp_path) is None
    monkeypatch.setattr(sys, "stderr", SimpleNamespace(isatty=lambda: False))
    redirect = service.setup_stderr_log(tmp_path)
    assert redirect is not None and redirect.path.parent == tmp_path / "logs" and redirect.path.name.startswith("bridge_")
    service.close_stderr_log(redirect)


NOT_THERE = "libxcb-cursor.so.0: cannot open shared object file: No such file or directory"
IN_WORDS = "Bridge needs the system package libxcb-cursor0. Run: sudo apt install libxcb-cursor0"


@pytest.fixture
def _no_cursor_library(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuses(*_a: Any, **_k: Any) -> None:
        raise OSError(NOT_THERE)

    monkeypatch.setattr(ctypes, "CDLL", refuses)
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    monkeypatch.setattr(qt_window, "_make_application", lambda *_a: None)


def test_a_missing_library_is_said_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_cursor_library: None) -> None:
    with pytest.raises(qt_window.MissingLibrary, match=f"^{IN_WORDS}$"):
        qt_window.prepare("bridge", tmp_path / "bridge.png", False)
    qt_window.prepare("bridge", tmp_path / "bridge.png", True)  # nothing is drawn then
    monkeypatch.setenv("QT_QPA_PLATFORM", "")
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    qt_window.prepare("bridge", tmp_path / "bridge.png", False)  # Qt draws there without that library


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        ("libxkbfile.so.1: cannot open shared object file: No such file or directory", "Bridge needs the system package libxkbfile1. Run: sudo apt install libxkbfile1"),
        ("libstrange-2.so.7: cannot open shared object file: No such file or directory", "Bridge needs the system library libstrange-2.so.7, which is not installed."),
    ],
)
def test_other_missing_libraries_have_a_name_too(problem: str, expected: str) -> None:
    assert str(qt_window.missing_library(ImportError(problem))) == expected
    assert qt_window.missing_library(ImportError("cannot import name 'x'")) is None


@pytest.fixture
def _notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `notify-send` that writes down what it is to show."""
    programs, said = tmp_path / "programs", tmp_path / "said"
    programs.mkdir()
    (programs / "notify-send").write_text(f'#!/bin/sh\nfor word in "$@"; do echo "$word"; done > "{said}"\n', encoding="utf-8")
    (programs / "notify-send").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")
    return said


@pytest.fixture
def _started(monkeypatch: pytest.MonkeyPatch) -> None:
    """The start of Bridge up to its window."""
    from bridge import service

    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(service, "resolve_adapters", lambda **_kw: ({}, {}))
    monkeypatch.setattr(service, "_forget_venv", lambda: None)

    class _WindowProblem:
        failed = False
        unexplained = None

        def __init__(self, url, wanted, on_gone):
            self.wanted = wanted

        @property
        def is_open(self):
            return False

        def open(self, display):
            system.prepare_engine(self.wanted.accessibility, self.wanted.data_path, self.wanted.offscreen)

        def needs_you(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(service, "WindowHost", _WindowProblem)


def test_who_starts_it_from_the_menu_reads_what_is_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], _no_cursor_library: None, _notes: Path, _started: None
) -> None:
    data = tmp_path / "data"
    monkeypatch.setattr(system, "has_console", lambda: False)
    assert app_mod.main(["--until-closed", "--data-dir", str(data)]) == 1
    [log] = (data / "logs").glob("bridge_*.log")
    assert IN_WORDS in log.read_text(encoding="utf-8")
    assert IN_WORDS in _notes.read_text(encoding="utf-8")

    _notes.unlink()
    monkeypatch.setattr(system, "has_console", lambda: True)  # and in a terminal there
    assert app_mod.main(["--until-closed", "--data-dir", str(data)]) == 1
    assert IN_WORDS in capfd.readouterr().err and not _notes.exists()


def test_any_other_problem_at_the_start_is_shown_with_its_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _notes: Path, _started: None) -> None:
    def fails(*_a: Any) -> str:
        raise RuntimeError("something odd")

    monkeypatch.setattr(system, "prepare_engine", fails)
    monkeypatch.setattr(system, "has_console", lambda: False)
    with pytest.raises(RuntimeError):
        app_mod.main(["--until-closed", "--data-dir", str(tmp_path / "data")])
    [log] = (tmp_path / "data" / "logs").glob("bridge_*.log")
    said = _notes.read_text(encoding="utf-8")
    assert "something odd" in said and str(log) in said
    _notes.unlink()
    monkeypatch.setattr(system, "has_console", lambda: True)
    with pytest.raises(RuntimeError):
        app_mod.main(["--until-closed", "--data-dir", str(tmp_path / "data")])
    assert not _notes.exists()  # the terminal has it


# The rest needs a Qt application, and a process can have only one.
_APPLICATION = """
import os, sys
from pathlib import Path
from bridge import qt_window
os.environ["QTWEBENGINE_REMOTE_DEBUGGING"] = "127.0.0.1:1"
os.environ["QT_STYLE_OVERRIDE"] = "fusion"
os.environ.pop("QT_API", None)
qt_window.prepare("bridge-test", Path(sys.argv[1]), True)
from PySide6.QtWidgets import QApplication
app = QApplication.instance()
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--from-pywebview"
os.environ["QT_STYLE_OVERRIDE"] = ""
print(app.applicationName(), app.desktopFileName(), app.platformName(), app.windowIcon().isNull())
print(os.environ["QT_QUICK_BACKEND"], os.environ["QT_XCB_GL_INTEGRATION"])
qt_window.leave_no_traces()
print({k: v for k, v in os.environ.items() if k.startswith("QT")})
"""


def test_the_application_has_bridges_name_and_leaves_the_environment_as_it_was() -> None:
    """What a chat starts would take these for its own: another program's Qt, a test's port."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("QT")}
    icon = Path(app_mod.__file__).with_name("gui") / "bridge.png"
    done = subprocess.run([sys.executable, "-c", _APPLICATION, str(icon)], capture_output=True, text=True, env=env, timeout=40)
    about, drawn, left = done.stdout.strip().splitlines()
    assert about == "bridge-test bridge-test offscreen False", done
    assert drawn == "software none"  # Qt draws in Bridge's own process, and a graphics driver that fails would end every chat
    assert left == str({"QT_STYLE_OVERRIDE": "fusion"})


_IN_FRONT = """
from pathlib import Path
from types import SimpleNamespace
from bridge import qt_window
qt_window.prepare("bridge-test", Path("none.png"), True)
from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox
app = QApplication.instance()
native = QMainWindow()
window = SimpleNamespace(native=native)

for show in (native.showNormal, native.showMaximized):
    show(); app.processEvents(); native.showMinimized(); app.processEvents()
    before = native.isMinimized()
    qt_window.bring_forward(window); app.processEvents()
    print(before, native.isMinimized(), native.isMaximized())

def answer(words):
    did = []
    qt_window.tell(window, "It stopped.", lambda: did.append("again"), lambda: did.append("closed"))
    app.processEvents()
    [box] = [w for w in app.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]
    next(b for b in box.buttons() if b.text() == words).click()
    app.processEvents()
    return did
print(answer("Load it again"), answer("Close this window"))
"""


def test_the_box_about_a_page_that_keeps_dying_closes_only_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []
    monkeypatch.setattr(qt_window, "tell", lambda _window, text, *_a: said.append(text))
    monkeypatch.setattr(qt_window, "on_window_thread", lambda _fn: None)
    guard = qt_window.PageGuard(a_window(Page()), URL, tmp_path)
    for _ in range(qt_window.LOADS_A_MINUTE + 1):
        guard._died(SimpleNamespace(name="CrashedTerminationStatus"), 11)
    assert len(said) == 1 and "Your chats go on" in said[0] and "close this window" in said[0]


def test_the_window_comes_back_as_it_was_and_a_page_that_keeps_dying_does_not_lock_it() -> None:
    """The box about such a page is in front of the window, whose cross does nothing meanwhile."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("QT")}
    done = subprocess.run([sys.executable, "-c", _IN_FRONT], capture_output=True, text=True, env=env, timeout=40)
    assert done.stdout.splitlines() == ["True False False", "True False True", "['again'] ['closed']"], done


_PAGE_IS_GONE = """
from pathlib import Path
from threading import Semaphore
from bridge import qt_window
qt_window.prepare("bridge-test", Path("none.png"), True)
import webview.util
webview.util.Thread(target=Semaphore(0).acquire).start()  # as pywebview starts them, and nobody will answer this one
print("closed", flush=True)
"""


def test_a_page_that_is_gone_does_not_keep_bridge_running() -> None:
    """pywebview answers a call of the page in a thread that waits for the page. Where that was closed or loaded again, it waits for ever."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("QT")}
    done = subprocess.run([sys.executable, "-c", _PAGE_IS_GONE], capture_output=True, text=True, env=env, timeout=10)
    assert (done.stdout.strip(), done.returncode) == ("closed", 0), done


_TOLD_TO_CLOSE = """
import sys
from pathlib import Path
from bridge import qt_window
qt_window.prepare("bridge-test", Path("none.png"), True)
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication.instance()
tick = QTimer(); tick.timeout.connect(lambda: None); tick.start(50)
print("up", flush=True)
app.exec()
print("closed", flush=True)
"""


@pytest.mark.parametrize("told", [signal.SIGTERM, signal.SIGHUP])
def test_it_closes_when_the_session_ends(told: signal.Signals) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("QT")}
    proc = subprocess.Popen([sys.executable, "-c", _TOLD_TO_CLOSE], stdout=subprocess.PIPE, text=True, env=env)
    try:
        assert proc.stdout.readline().strip() == "up"
        proc.send_signal(told)
        out, _ = proc.communicate(timeout=20)
        assert out.strip() == "closed" and proc.returncode == 0
    finally:
        proc.kill()
