"""The window is a process of its own; the service talks to it on stdin (Task 3)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import signal
import subprocess
import sys
import threading
import time
import types
import uuid
from pathlib import Path

import pytest

from bridge import system, window_host
from bridge.service import Wanted
from bridge.window_host import WindowHost
from tests.processes import running

_CHILD = """
import json, pathlib, sys, time
log = pathlib.Path({log!r})
pid = __import__("os").getpid()
with log.open("a", encoding="utf-8") as out:
    for line in sys.stdin:
        out.write(json.dumps([pid, line]) + "\\n")
        out.flush()
        try:
            command = json.loads(line)
        except ValueError:
            continue
        if isinstance(command, dict) and command.get("do") == "close":
            time.sleep({close_delay})
            break
time.sleep(0.2)
"""


def _fake_window(monkeypatch, log: Path, *, close_delay: float = 0.0):
    real = subprocess.Popen

    def popen(argv, **kwargs):
        code = _CHILD.format(log=str(log), close_delay=close_delay)
        assert argv[-2:] == ["-m", "bridge.window"]
        return real([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(window_host.subprocess, "Popen", popen)


def _wanted(tmp_path: Path) -> Wanted:
    return Wanted(tmp_path / "data", True, True, False, False, None)


def _lines(log: Path) -> list[tuple[int, dict]]:
    if not log.exists():
        return []
    return [(pid, json.loads(line)) for pid, line in (json.loads(row) for row in log.read_text(encoding="utf-8").splitlines())]


def test_the_token_is_in_no_command_line_environment_or_file(monkeypatch, tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    log = tmp_path / "stdin.jsonl"
    seen: list[tuple[list[str], dict[str, str]]] = []
    real = subprocess.Popen

    def popen(argv, **kwargs):
        seen.append((list(argv), dict(kwargs["env"])))
        code = _CHILD.format(log=str(log), close_delay=0.0)
        return real([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(window_host.subprocess, "Popen", popen)
    token = "tok-9f3a7c1d5e"
    host = WindowHost(f"http://127.0.0.1:4321/?token={token}", _wanted(tmp_path), lambda: None)
    try:
        host.open({})
        until = time.monotonic() + 5
        while not _lines(log):
            assert time.monotonic() < until
            time.sleep(0.02)
        [argv, env] = seen[0]
        assert all(token not in part for part in argv)
        assert all(token not in value for value in env.values())
        pid, first = _lines(log)[0]
        assert first["url"] == f"http://127.0.0.1:4321/?token={token}"
        assert first["data_dir"] == str(data)
        for path in data.rglob("*"):
            if path.is_file():
                assert token.encode() not in path.read_bytes()
        assert log.exists()
    finally:
        host.close()


def test_a_window_whose_process_is_killed_can_be_opened_again(monkeypatch, tmp_path):
    log = tmp_path / "stdin.jsonl"
    _fake_window(monkeypatch, log)
    gone = threading.Event()
    host = WindowHost("http://127.0.0.1:1/?token=x", _wanted(tmp_path), gone.set)
    try:
        host.open({})
        assert host.is_open
        first = host._proc.pid
        host._proc.kill()
        assert gone.wait(5)
        deadline = time.monotonic() + 5
        while host.is_open:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        host.open({})
        assert host.is_open and host._proc.pid != first
    finally:
        host.close()


def test_open_while_one_is_closing_gives_a_new_one(monkeypatch, tmp_path):
    log = tmp_path / "stdin.jsonl"
    _fake_window(monkeypatch, log, close_delay=0.4)
    host = WindowHost("http://127.0.0.1:1/?token=x", _wanted(tmp_path), lambda: None)
    host.open({})
    first = host._proc.pid
    closing = threading.Thread(target=host.close, daemon=True)
    closing.start()
    _wait(lambda: any(message.get("do") == "close" for _, message in _lines(log)), timeout=15)
    host.open({})
    closing.join(15)
    try:
        assert host.is_open and host._proc.pid != first
    finally:
        host.close()


def test_only_the_display_is_taken_from_who_asks():
    base = {
        "DISPLAY": "old",
        "WAYLAND_DISPLAY": "old-wayland",
        "XAUTHORITY": "old-auth",
        "XDG_SESSION_ID": "3",
        "LD_PRELOAD": "keep-me",
        "PYTHONPATH": "keep-too",
    }
    display = {
        "DISPLAY": "new",
        "XAUTHORITY": "new-auth",
        "LD_PRELOAD": "must-not-arrive",
        "PYTHONPATH": "must-not-arrive",
    }
    env = system.window_environment(base, display)
    if system.NAME == "windows":
        assert env == base
    else:
        assert env["DISPLAY"] == "new" and env["XAUTHORITY"] == "new-auth"
        assert "WAYLAND_DISPLAY" not in env and "XDG_SESSION_ID" not in env
        assert env["LD_PRELOAD"] == "keep-me" and env["PYTHONPATH"] == "keep-too"


_IGNORING_CHILD = """
import pathlib, sys, time
log = pathlib.Path({log!r})
seen = pathlib.Path({marker!r})
pid = __import__("os").getpid()
with log.open("a", encoding="utf-8") as out:
    out.write(str(pid) + "\\n")
    out.flush()
    print('{{"bridge": "shown"}}', flush=True)
    for line in sys.stdin:
        out.write(str(pid) + " " + line)
        out.flush()
        if {closed!r} and not seen.exists():
            seen.write_text("1")
            print({closed!r}, flush=True)
        if '"close"' in line:
            sys.exit(0)
time.sleep(30)
"""


def test_a_process_that_no_longer_answers_front_is_replaced(monkeypatch, tmp_path):
    log = tmp_path / "pids.txt"
    real = subprocess.Popen

    def popen(_argv, **kwargs):
        code = _IGNORING_CHILD.format(log=str(log), marker=str(tmp_path / "seen"), closed="")
        return real([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(window_host.subprocess, "Popen", popen)
    monkeypatch.setattr(window_host, "FRONT_TIMEOUT_S", 0.25)
    host = WindowHost("http://127.0.0.1:1/?token=x", _wanted(tmp_path), lambda: None)
    try:
        host.open({})
        first = host._proc.pid
        _wait(lambda: host._shown)
        host.open({})
        assert host.is_open and host._proc.pid != first
    finally:
        host.close()


def test_a_window_that_said_it_closed_is_replaced(monkeypatch, tmp_path):
    log = tmp_path / "pids.txt"
    real = subprocess.Popen

    def popen(_argv, **kwargs):
        code = _IGNORING_CHILD.format(log=str(log), marker=str(tmp_path / "seen"), closed='{"bridge":"closed"}')
        return real([sys.executable, "-c", code], **kwargs)

    monkeypatch.setattr(window_host.subprocess, "Popen", popen)
    host = WindowHost("http://127.0.0.1:1/?token=x", _wanted(tmp_path), lambda: None)
    try:
        host.open({})
        first = host._proc.pid
        deadline = time.monotonic() + 5
        while host.is_open:
            assert time.monotonic() < deadline
            time.sleep(0.02)
        host.open({})
        assert host.is_open and host._proc.pid != first
    finally:
        host.close()


def _wait(what, timeout: float = 5.0) -> None:
    until = time.monotonic() + timeout
    while not what():
        assert time.monotonic() < until
        time.sleep(0.02)


def _children(monkeypatch, code: str) -> list:
    """Every window process is this code instead; gives the processes that were started."""
    real = subprocess.Popen
    started: list = []

    def popen(argv, **kwargs):
        if argv[-1] != "bridge.window":
            return real(argv, **kwargs)  # the tests' own list of processes comes from a program on Windows
        started.append(real([sys.executable, "-c", code], **kwargs))
        return started[-1]

    monkeypatch.setattr(window_host.subprocess, "Popen", popen)
    return started


_READS = "import sys\nfor line in sys.stdin: pass"
_DEAF = "import time\ntime.sleep(60)"


def _host(tmp_path: Path, gone=lambda: None) -> WindowHost:
    return WindowHost("http://127.0.0.1:1/?token=x", _wanted(tmp_path), gone)


def test_two_asks_while_a_window_starts_make_one_window(monkeypatch, tmp_path):
    """It does not answer yet, and that is no reason to end it."""
    started = _children(monkeypatch, _READS)
    monkeypatch.setattr(window_host, "FRONT_TIMEOUT_S", 0.1)
    host = _host(tmp_path)
    try:
        both = [threading.Thread(target=host.open, args=({},)) for _ in range(2)]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join(10)
        host.open({})
        assert len(started) == 1 and started[0].poll() is None
    finally:
        host.close()


def test_a_window_that_never_shows_is_replaced_in_the_end(monkeypatch, tmp_path):
    started = _children(monkeypatch, _READS)
    monkeypatch.setattr(window_host, "FRONT_TIMEOUT_S", 0.1)
    monkeypatch.setattr(window_host, "START_PATIENCE_S", 0.0)
    host = _host(tmp_path)
    try:
        host.open({})
        host.open({})
        assert len(started) == 2 and started[0].poll() is not None and host.is_open
    finally:
        host.close()


def test_a_window_that_dies_while_it_starts_is_gone_and_can_be_asked_for_again(monkeypatch, tmp_path):
    started = _children(monkeypatch, "raise SystemExit(1)")
    gone = threading.Event()
    host = _host(tmp_path, gone.set)
    try:
        try:
            host.open({})
        except OSError:
            pass  # it was gone before it took its first line
        else:
            assert gone.wait(5) and not host.is_open and host.failed
        started_before = len(started)
        try:
            host.open({})
        except OSError:
            pass
        assert len(started) == started_before + 1
    finally:
        host.close()


def test_a_window_that_was_shown_and_then_dies_has_not_failed(monkeypatch, tmp_path):
    _children(monkeypatch, 'print(\'{"bridge": "shown"}\', flush=True)\nimport sys\nsys.stdin.readline()\nraise SystemExit(1)')
    gone = threading.Event()
    host = _host(tmp_path, gone.set)
    try:
        host.open({})
        assert gone.wait(5) and not host.failed
    finally:
        host.close()


def test_close_ends_a_window_that_hangs(monkeypatch, tmp_path):
    started = _children(monkeypatch, _DEAF)
    monkeypatch.setattr(window_host, "CLOSE_S", 0.3)
    host = _host(tmp_path)
    host.open({})
    before = time.monotonic()
    host.close()
    assert time.monotonic() - before < 5 and started[0].poll() is not None and not host.is_open


def test_a_window_that_says_closed_and_stays_is_ended(monkeypatch, tmp_path):
    started = _children(monkeypatch, 'print(\'{"bridge": "closed"}\', flush=True)\nimport time\ntime.sleep(60)')
    monkeypatch.setattr(window_host, "CLOSE_S", 0.3)
    host = _host(tmp_path)
    try:
        host.open({})
        _wait(lambda: started[0].poll() is not None)
    finally:
        host.close()


def test_the_first_line_is_plain_ascii_and_names_the_folder_in_full(monkeypatch, tmp_path):
    """The window reads its stdin in the system's encoding, and runs in another folder than whoever started Bridge."""
    log = tmp_path / "raw"
    started = _children(monkeypatch, f"import sys, pathlib\npathlib.Path({str(log)!r}).write_bytes(sys.stdin.buffer.readline())")
    monkeypatch.chdir(tmp_path)
    host = WindowHost("http://127.0.0.1:1/?token=x", Wanted(Path("d\u00e4ta"), True, True, False, False, None), lambda: None)
    try:
        host.open({})
        started[0].wait(10)
        raw = log.read_bytes()
        assert raw.isascii() and json.loads(raw)["data_dir"] == str(tmp_path / "d\u00e4ta")
    finally:
        host.close()


@pytest.mark.skipif(os.name == "nt", reason="Linux: what a window opens must outlive Bridge's scope")
def test_the_window_learns_which_scope_is_bridges(monkeypatch):
    from bridge import scopes

    monkeypatch.setattr(scopes, "_own", "bridge-1.scope")
    assert system.window_environment({}, {})[scopes.SCOPE_ENV] == "bridge-1.scope"
    monkeypatch.setattr(scopes, "_own", None)
    assert scopes.SCOPE_ENV not in system.window_environment({}, {})


# ---- the window's own process ----


def _first(tmp_path: Path, offscreen: bool) -> str:
    return json.dumps({"url": "http://127.0.0.1:1/?token=x", "data_dir": str(tmp_path), "offscreen": offscreen, "accessibility": None}) + "\n"


@pytest.mark.parametrize("offscreen, app_id", [(True, "Bridge.Test"), (False, "Bridge.Desktop")])
def test_the_window_has_its_name_first_and_says_why_it_cannot_open(monkeypatch, tmp_path, offscreen, app_id):
    from bridge import window

    order: list = []

    def prepare(*_a):
        order.append("engine")
        raise RuntimeError("no engine")

    monkeypatch.setattr(system, "has_console", lambda: True)
    monkeypatch.setattr(system, "join_bridge", lambda: None)
    monkeypatch.setattr(system, "name_app", order.append)
    monkeypatch.setattr(system, "prepare_engine", prepare)
    monkeypatch.setattr(system, "cannot_open", lambda problem, log: order.append((str(problem), log)))
    monkeypatch.setattr(sys, "stdin", io.StringIO(_first(tmp_path, offscreen)))
    assert window.main() == 1
    assert order == [app_id, "engine", ("no engine", None)]


_HANGS = """
import sys, time, types
from bridge import system, window

events = type("E", (), {"__iadd__": lambda self, fn: self})()
window.webview.create_window = lambda *a, **k: types.SimpleNamespace(events=types.SimpleNamespace(shown=events, closed=events), destroy=lambda: None)
window.webview.start = lambda **k: time.sleep(60)  # it does not close
for name in ("join_bridge", "name_app"):
    setattr(system, name, lambda *a: None)
system.prepare_engine = lambda *a: "made up"
system.watch_window = lambda *a: types.SimpleNamespace(stop=lambda: None)
window.GIVE_UP_S = 0.5
raise SystemExit(window.main())
"""


def test_the_window_ends_with_its_stdin_also_when_it_hangs(tmp_path):
    done = subprocess.run([sys.executable, "-c", _HANGS], input=_first(tmp_path, True), text=True, capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr


# ---- how a window's process ends, and who is told ----


def _dies(tmp_path: Path, monkeypatch, code: str) -> WindowHost:
    """A window whose process runs this and ends; the host once it has noticed."""
    _children(monkeypatch, "import sys, os, signal\nsys.stdin.readline()\n" + code)
    gone = threading.Event()
    host = _host(tmp_path, gone.set)
    host.open({})
    assert gone.wait(10)
    return host


@pytest.mark.skipif(os.name == "nt", reason="Linux: a signal ends it")
@pytest.mark.parametrize("how", ["SIGABRT", "SIGSEGV"])
def test_a_window_that_a_crash_ends_before_it_shows_has_failed(monkeypatch, tmp_path, how):
    """Qt ends a process that finds no display with SIGABRT."""
    number = getattr(signal, how)
    host = _dies(tmp_path, monkeypatch, f"signal.signal({int(number)}, signal.SIG_DFL)\nimport resource\nresource.setrlimit(resource.RLIMIT_CORE, (0, 0))\nos.kill(os.getpid(), {int(number)})")
    assert host.failed and host.unexplained == -number


@pytest.mark.skipif(os.name == "nt", reason="Linux: a signal ends it")
@pytest.mark.parametrize("how", ["SIGTERM", "SIGKILL", "SIGINT", "SIGHUP"])
def test_a_window_that_somebody_ended_has_not_failed(monkeypatch, tmp_path, how):
    number = int(getattr(signal, how))
    catch = "" if how == "SIGKILL" else f"signal.signal({number}, signal.SIG_DFL)\n"
    host = _dies(tmp_path, monkeypatch, catch + f"os.kill(os.getpid(), {number})")
    assert not host.failed and host.unexplained is None


def test_an_end_without_a_word_before_it_shows_is_a_failure_whatever_the_code(monkeypatch, tmp_path):
    host = _dies(tmp_path, monkeypatch, "raise SystemExit(0)")
    assert host.failed and host.unexplained == 0


def test_a_window_that_said_why_it_ends_is_not_explained_twice(monkeypatch, tmp_path):
    host = _dies(tmp_path, monkeypatch, 'print(\'{"bridge": "said"}\', flush=True)\nraise SystemExit(1)')
    assert host.failed and host.unexplained is None


def test_nothing_that_marks_the_window_waits_for_one_that_is_ending(monkeypatch, tmp_path):
    """`needs_you` runs on the loop that the chats run on."""
    started = _children(monkeypatch, 'import time\nprint(\'{"bridge": "shown"}\', flush=True)\ntime.sleep(60)')
    monkeypatch.setattr(window_host, "FRONT_TIMEOUT_S", 0.1)
    monkeypatch.setattr(window_host, "_LEAVES_S", 2.0)
    host = _host(tmp_path)
    try:
        host.open({})
        _wait(lambda: host._shown)
        replacing = threading.Thread(target=host.open, args=({},))
        replacing.start()
        time.sleep(0.8)  # front was not answered: the old one is being seen off
        assert replacing.is_alive() and started[0].poll() is None
        before = time.monotonic()
        host.needs_you()
        assert time.monotonic() - before < 0.5
        replacing.join(10)
        assert len(started) == 2
    finally:
        monkeypatch.setattr(window_host, "CLOSE_S", 0.2)
        host.close()


def test_no_process_of_a_window_is_left_after_it_was_replaced_or_closed(monkeypatch, tmp_path):
    """On Windows the python of a virtual environment is a launcher that runs the real one as its child, and only the
    launcher is what was started. Found by the command line, so that a child whose parent is gone still counts."""
    mark = f"made-up-window-{uuid.uuid4().hex}"
    _children(monkeypatch, f'import time  # {mark}\nprint(\'{{"bridge": "shown"}}\', flush=True)\ntime.sleep(60)')  # never reads stdin
    for name, seconds in (("FRONT_TIMEOUT_S", 0.1), ("CLOSE_S", 0.3), ("_LEAVES_S", 0.3)):
        monkeypatch.setattr(window_host, name, seconds)

    def left() -> set[int]:
        return {pid for pid, _parent, line in running() if mark in line}

    host = _host(tmp_path)
    try:
        host.open({})
        _wait(lambda: host._shown)
        first = left()
        assert host._proc.pid in first
        host.open({})  # front is not answered
        _wait(lambda: host._shown)
        _wait(lambda: not left() & first, 10)
        assert left()
        host.close()
        _wait(lambda: not left(), 10)
    finally:
        host.close()
        for pid in left():
            os.kill(pid, signal.SIGTERM)


# ---- what the window's process loads, writes and keeps ----


def test_the_window_loads_neither_the_service_nor_the_server_nor_a_tool():
    code = """import json, sys
from bridge import window
print(json.dumps(sorted(m for m in sys.modules if m in ("bridge.service", "bridge.server") or m.startswith("bridge.adapters"))))
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parent.parent, capture_output=True, text=True, timeout=60)
    assert (done.stdout.strip(), done.returncode) == ("[]", 0), done.stderr


def test_the_window_writes_a_log_of_its_own(monkeypatch, tmp_path):
    """On Windows two processes that append to one file write over each other."""
    from bridge import window

    monkeypatch.setattr(system, "has_console", lambda: False)
    monkeypatch.setattr(system, "join_bridge", lambda: None)
    monkeypatch.setattr(system, "name_app", lambda _id: None)
    monkeypatch.setattr(system, "prepare_engine", lambda *_a: (_ for _ in ()).throw(RuntimeError("no engine")))
    monkeypatch.setattr(system, "cannot_open", lambda *_a: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO(_first(tmp_path, True)))
    assert window.main() == 1
    [log] = (tmp_path / "logs").iterdir()
    assert log.name.startswith("window_") and log.suffix == ".log" and "no engine" in log.read_text(encoding="utf-8")


_STARTS = """
import types
from bridge import system, window

events = type("E", (), {"__iadd__": lambda self, fn: self})()
window.webview.create_window = lambda *a, **k: types.SimpleNamespace(events=types.SimpleNamespace(shown=events, closed=events), destroy=lambda: None)
window.webview.start = lambda **k: print("private", k["private_mode"], flush=True)
for name in ("join_bridge", "name_app"):
    setattr(system, name, lambda *a: None)
system.prepare_engine = lambda *a: "made up"
system.watch_window = lambda *a: types.SimpleNamespace(stop=lambda: None)
raise SystemExit(window.main())
"""


def test_the_engine_keeps_nothing_of_the_page(tmp_path):
    """Its cache and its icons would hold the address with the token, and the page with what was written."""
    done = subprocess.run([sys.executable, "-c", _STARTS], input=_first(tmp_path, True), text=True, capture_output=True, timeout=30)
    assert "private True" in done.stdout, done.stdout + done.stderr


def test_a_private_window_does_not_take_the_engines_folder_with_it(monkeypatch):
    """The next window may be opening in it at that moment, and the crash reports are there."""
    from bridge import webview_guard

    deleted: list = []
    package = types.ModuleType("webview.platforms")
    package.edgechromium = types.SimpleNamespace(EdgeChrome=type("EdgeChrome", (), {"clear_user_data": lambda self: deleted.append(self)}))
    monkeypatch.setitem(sys.modules, "webview.platforms", package)
    monkeypatch.setitem(sys.modules, "webview.platforms.edgechromium", package.edgechromium)
    webview_guard.keep_user_data_folder()
    package.edgechromium.EdgeChrome().clear_user_data()
    assert deleted == []


def test_the_engines_package_still_deletes_it_where_bridge_looks():
    platforms = Path(importlib.util.find_spec("webview").origin).parent / "platforms"
    assert "def clear_user_data(self):" in (platforms / "edgechromium.py").read_text(encoding="utf-8")
    assert "self.browser.clear_user_data()" in (platforms / "winforms.py").read_text(encoding="utf-8")


windows_only = pytest.mark.skipif(os.name != "nt", reason="Windows: the right to the foreground")


@windows_only
def test_the_right_to_the_foreground_is_passed_on_by_the_real_function(monkeypatch):
    import ctypes

    from bridge import system_windows

    real, answered = ctypes.windll.user32.AllowSetForegroundWindow, []
    monkeypatch.setattr(ctypes.windll.user32, "AllowSetForegroundWindow", lambda who: answered.append(real(who)))
    system_windows._allow_set_foreground_window()
    assert len(answered) == 1  # the call went through; what it says depends on who is in front


@windows_only
def test_a_second_start_rings_whatever_the_foreground_call_does(monkeypatch, tmp_path):
    import ctypes

    from bridge import system_windows

    def fails(_who):
        raise ctypes.ArgumentError("made up")

    rung: list = []
    monkeypatch.setattr(ctypes.windll.user32, "AllowSetForegroundWindow", fails)
    monkeypatch.setattr(system_windows.doorbell, "ring", lambda *a: rung.append(a) or {"said": "coming"})
    assert system_windows.show_window("Bridge", 1, tmp_path) == "coming" and rung


@windows_only
def test_windows_shows_a_box_for_a_window_that_died(monkeypatch):
    from bridge import system_windows

    boxes: list = []
    monkeypatch.setattr(system_windows, "has_console", lambda: False)
    monkeypatch.setattr(system_windows, "_message_box", lambda *a: boxes.append(a))
    assert system_windows.cannot_open(window_host.WindowDied("it ended"), None) == 1
    assert boxes == [("Bridge did not open", "it ended")]
