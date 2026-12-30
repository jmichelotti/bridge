"""One place for what differs between Windows and Linux (ON-044)."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bridge import at_login, system

BRIDGE = Path(__file__).resolve().parent.parent / "bridge"
WINDOWS, LINUX = BRIDGE / "system_windows.py", BRIDGE / "system_linux.py"
# The files that are Windows' own, and `after.py`, which runs without the rest of Bridge. Nothing else may use these parts of Python.
WINDOWS_ONLY = {"system_windows.py", "taskbar.py", "flash.py", "jobobject.py", "procjob.py", "webview_guard.py", "shortcut_windows.py", "after.py", "testkit/winjob.py"}
_REAL_RUN = at_login.run  # taken before a test puts a stand-in there
WINDOWS_PARTS = {"msvcrt", "winreg", "_winapi", "wintypes", "WinDLL", "windll", "oledll", "WINFUNCTYPE", "startfile"}


def _parameters(node: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple:
    a = node.args
    return (
        type(node).__name__,
        [x.arg for x in (*a.posonlyargs, *a.args)],
        [x.arg for x in a.kwonlyargs],
        len(a.defaults),
        [d is not None for d in a.kw_defaults],
    )


def public(path: Path) -> dict[str, object]:
    """What a half offers, from its source, so that each can be looked at on either system."""
    found: dict[str, object] = {}
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith("_"):
            found[node.name] = _parameters(node)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                if isinstance(target, ast.Name) and target.id.isupper() and not target.id.startswith("_"):
                    found[target.id] = "a value"
        elif isinstance(node, ast.ClassDef | ast.ImportFrom):
            for name in [node.name] if isinstance(node, ast.ClassDef) else [n.asname or n.name for n in node.names]:
                if name == "ProcessJob":  # its methods are held to the same tests on both (test_procjob.py)
                    found[name] = "a class"
    return found


def test_both_halves_offer_the_same():
    windows, linux = public(WINDOWS), public(LINUX)
    assert windows == linux
    assert {"NAME", "data_dir", "lock", "hold_bridge", "ProcessJob", "harness_job", "watch_window", "open_url"} <= set(windows)
    assert set(windows) <= set(vars(system))


def test_what_the_rest_asks_for_is_on_both():
    offered = set(public(WINDOWS))
    for path in sorted(BRIDGE.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "system":
                assert node.attr in offered, f"{path.name}: system.{node.attr}"
            elif isinstance(node, ast.ImportFrom) and node.module == "bridge.system":
                assert {n.name for n in node.names} <= offered, path.name


def test_the_rest_asks_only_the_front():
    for path in sorted(BRIDGE.rglob("*.py")):
        name = path.relative_to(BRIDGE).as_posix()
        if name in WINDOWS_ONLY:
            continue
        used = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import | ast.ImportFrom):
                used |= {n.name.split(".")[0] for n in node.names} | {(getattr(node, "module", None) or "").split(".")[-1]}
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
        assert not used & WINDOWS_PARTS, name


def test_name():
    assert system.NAME == ("windows" if os.name == "nt" else "linux")


def test_the_windows_half_takes_only_names_that_multiprocessing_connection_has():
    import multiprocessing.connection as connection

    tree = ast.parse(WINDOWS.read_text(encoding="utf-8"))
    aliases: dict[str, object] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            touched = [a for a in node.names if a.name == "multiprocessing.connection"]
            if touched:
                assert node in tree.body
                for alias in touched:
                    aliases[alias.asname or alias.name] = connection
        elif isinstance(node, ast.ImportFrom) and node.module == "multiprocessing.connection":
            assert node in tree.body
            for alias in node.names:
                assert alias.name != "*"
                assert hasattr(connection, alias.name), alias.name
        elif isinstance(node, ast.ImportFrom) and node.module == "multiprocessing":
            for alias in node.names:
                if alias.name == "connection":
                    assert node in tree.body
                    aliases[alias.asname or alias.name] = connection

    def root_and_attrs(node: ast.AST) -> tuple[str | None, list[str]]:
        attrs: list[str] = []
        while isinstance(node, ast.Attribute):
            attrs.append(node.attr)
            node = node.value
        return (node.id, list(reversed(attrs))) if isinstance(node, ast.Name) else (None, [])

    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            root, attrs = root_and_attrs(node)
            if root in aliases:
                obj = aliases[root]
                for attr in attrs:
                    assert hasattr(obj, attr), attr
                    obj = getattr(obj, attr)


@pytest.mark.skipif(os.name != "nt", reason="Windows: where programs keep their data")
def test_data_folder_on_windows(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\op\AppData\Local")
    assert system.data_dir() == Path(r"C:\Users\op\AppData\Local\Bridge")
    monkeypatch.delenv("LOCALAPPDATA")
    assert system.data_dir() == Path.home() / "AppData" / "Local" / "Bridge"


@pytest.mark.skipif(os.name == "nt", reason="Linux: where programs keep their data")
def test_data_folder_on_linux(monkeypatch):
    monkeypatch.setenv("HOME", "/home/op")
    monkeypatch.setenv("XDG_DATA_HOME", "/data/op")
    assert system.data_dir() == Path("/data/op/bridge")
    for unusable in ("", "data"):  # the standard says that a relative one does not count
        monkeypatch.setenv("XDG_DATA_HOME", unusable)
        assert system.data_dir() == Path("/home/op/.local/share/bridge")
    monkeypatch.delenv("XDG_DATA_HOME")
    assert system.data_dir() == Path("/home/op/.local/share/bridge")


@pytest.mark.skipif(os.name == "nt", reason="Linux: from the menu there is a stderr, but nobody reads it")
def test_a_terminal_is_what_counts_as_a_console(monkeypatch):
    class Stream:
        def __init__(self, terminal: bool) -> None:
            self.isatty = lambda: terminal

    for stream, expected in ((None, False), (Stream(False), False), (Stream(True), True)):
        monkeypatch.setattr(sys, "stderr", stream)
        assert system.has_console() is expected


@pytest.mark.skipif(os.name == "nt", reason="Linux: there are no short names")
def test_a_folder_keeps_its_name(tmp_path):
    assert system.full_name(tmp_path / "a~1") == tmp_path / "a~1"


@pytest.mark.skipif(os.name != "nt", reason="Windows: the desktop starts it, outside Bridge's job")
def test_a_program_that_stays_is_started_by_the_desktop(monkeypatch, tmp_path):
    folder, started = tmp_path / "ein Ordner ü", []
    argv = [sys.executable, "-I", str(folder / "after.py")]
    with monkeypatch.context() as patched:
        patched.setattr("bridge.system_windows.subprocess.Popen", lambda argv, **_how: started.append(argv))
        system.start_after(argv, folder)
    [[explorer, link]] = started
    assert Path(explorer).is_file() and Path(explorer).name.lower() == "explorer.exe" and Path(link).parent == folder
    ask = "$l = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); ConvertTo-Json @($l.TargetPath, $l.Arguments, $l.WorkingDirectory)"
    said = subprocess.run(["powershell", "-NoProfile", "-Command", f"[Console]::OutputEncoding = [Text.Encoding]::UTF8; {ask}"], env={**os.environ, "LINK": link}, capture_output=True, check=True, timeout=60).stdout
    assert json.loads(said.decode("utf-8-sig")) == [sys.executable, f'-I "{folder / "after.py"}"', str(folder)]


@pytest.mark.skipif(os.name == "nt", reason="Linux: outside Bridge's scope")
def test_a_program_that_stays_is_started(tmp_path):
    said = tmp_path / "said"
    system.start_after([sys.executable, "-c", "import pathlib, sys; pathlib.Path(sys.argv[1]).write_text('here')", str(said)], tmp_path)
    until = time.monotonic() + 10
    while not (said.exists() and said.read_text()) and time.monotonic() < until:
        time.sleep(0.02)
    assert said.read_text() == "here"


def test_the_command_that_another_computer_runs(monkeypatch, tmp_path):
    """It lies at the same place on every Linux machine, so that an address is all it takes to find it (ON-044)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "elsewhere"))
    program, said = tmp_path / "my uv", tmp_path / "said"
    program.write_text(f'#!{sys.executable}\nimport json, os, sys\nopen({str(said)!r}, "w").write(json.dumps([sys.argv[1:], os.environ["CODEX_HOME"], os.environ["PATH"]]))\n', encoding="utf-8")
    program.chmod(0o755)
    system.leave_command([str(program), "run", "--project", "/home/op/my repo"], {"CODEX_HOME": "it's $HOME", "PATH": "/a b:/usr/bin"})
    command = tmp_path / ".local" / "share" / "bridge" / "usage-share"
    if os.name == "nt":
        assert not command.exists()  # nobody signs in there for it
        return
    assert command.stat().st_mode & 0o777 == 0o700
    subprocess.run([str(command)], check=True, env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"})
    assert json.loads(said.read_text()) == [["run", "--project", "/home/op/my repo"], "it's $HOME", "/a b:/usr/bin"]
    before = command.stat().st_mtime_ns
    system.leave_command([str(program), "run", "--project", "/home/op/my repo"], {"CODEX_HOME": "it's $HOME", "PATH": "/a b:/usr/bin"})
    assert command.stat().st_mtime_ns == before  # written only when it changes


_LOADS_NOTHING = """
import pathlib, subprocess, sys
from bridge import system, updates

class No:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "bridge":
            raise AssertionError(f"{name} is loaded only now")

sys.meta_path.insert(0, No())
subprocess.Popen = lambda argv, **_: print("started", argv)
system.start_after([sys.executable, "-c", "pass"], pathlib.Path(sys.argv[1]))
"""


def test_opening_the_next_bridge_loads_nothing_any_more(tmp_path):
    """The checkout is the newer version's by then, and this Bridge would take a part of it for its own (ON-044)."""
    done = subprocess.run([sys.executable, "-c", _LOADS_NOTHING, str(tmp_path)], capture_output=True, text=True, cwd=BRIDGE.parent)
    assert done.returncode == 0 and done.stdout.startswith("started"), done.stderr


def test_a_detached_program_has_nothing_of_the_callers(tmp_path):
    """No terminal, no console, a session of its own: it goes on when the caller's terminal closes."""
    said = tmp_path / "said"
    code = "import os, sys, pathlib; pathlib.Path(sys.argv[1]).write_text(f'{os.getcwd()}|{getattr(os, \'getsid\', lambda _p: 0)(0) == os.getpid()}|{sys.stdin.read()!r}')"
    started = system.start_detached([sys.executable, "-c", code, str(said)], tmp_path)
    assert started.wait(30) == 0
    folder, own_session, read = said.read_text().split("|")
    assert Path(folder) == tmp_path and read == "''"
    assert own_session == str(os.name != "nt")


@pytest.mark.skipif(os.name != "nt", reason="Windows: the job of the caller")
def test_it_leaves_the_callers_job_where_it_may(monkeypatch, tmp_path):
    from bridge import system_windows

    flags: list[int] = []

    def popen(_argv, **kwargs):
        flags.append(kwargs["creationflags"])
        if len(flags) == 1:
            raise PermissionError(13, "access is denied")
        return "started"

    monkeypatch.setattr(system_windows.subprocess, "Popen", popen)
    assert system_windows.start_detached(["x"], tmp_path) == "started"
    always = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    assert flags == [always | subprocess.CREATE_BREAKAWAY_FROM_JOB, always]


def test_who_reads_what_is_said_on_stderr(monkeypatch, tmp_path):
    """Whether a sentence has to be shown as well. A file that was given as stderr is read by whoever gave it, on Windows;
    on Linux a desktop may give a file of its own that nobody reads."""
    with (tmp_path / "log").open("w") as log:
        monkeypatch.setattr(sys, "stderr", log)
        assert system.unheard() == (os.name != "nt")
    monkeypatch.setattr(sys, "stderr", None)
    assert system.unheard() is True


# ---- the desktop's variables, for a Bridge that may have started before anybody logged on ----

FROM_THE_DESKTOP = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "DBUS_SESSION_BUS_ADDRESS", "SSH_AUTH_SOCK", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE")


@pytest.fixture
def _in_the_unit(monkeypatch):
    if os.name != "nt":
        monkeypatch.setattr("bridge.scopes._own", "bridge.service")
    for name in FROM_THE_DESKTOP:
        monkeypatch.setenv(name, "before")
    monkeypatch.setenv("XDG_SESSION_ID", "before")


@pytest.mark.skipif(os.name == "nt", reason="Linux: a unit that began at boot has none of them")
def test_variables_come_and_go_with_the_desktop(monkeypatch, _in_the_unit):
    there = {"DISPLAY": ":1", "XAUTHORITY": "/a b/$x", "SSH_AUTH_SOCK": "", "XDG_SESSION_ID": "7", "HOME": "/elsewhere"}
    asked = []
    monkeypatch.setattr("bridge.at_login.run", lambda argv, **how: asked.append((argv, how)) or (0, json.dumps(there)))
    home = os.environ.get("HOME")
    system.renew_desktop_variables()
    assert asked == [(["systemctl", "--user", "show-environment", "--output=json"], {"timeout": 2.0})]
    assert {n: os.environ.get(n) for n in FROM_THE_DESKTOP} == {**dict.fromkeys(FROM_THE_DESKTOP), "DISPLAY": ":1", "XAUTHORITY": "/a b/$x", "SSH_AUTH_SOCK": ""}
    assert os.environ["XDG_SESSION_ID"] == "before" and os.environ.get("HOME") == home


@pytest.mark.skipif(os.name == "nt", reason="Linux: a unit that began at boot has none of them")
def test_only_a_variable_that_differs_is_touched(monkeypatch, _in_the_unit):
    """It runs on a thread of its own while another may be starting a program, and before every chat."""
    touched = []

    class Environment(dict):
        def __setitem__(self, name, value):
            touched.append(name)
            super().__setitem__(name, value)

        def __delitem__(self, name):
            touched.append(name)
            super().__delitem__(name)

        def pop(self, name, *default):
            touched.append(name)
            return super().pop(name, *default)

    there = {"DISPLAY": ":0", "XAUTHORITY": "/x"}
    monkeypatch.setattr(os, "environ", Environment({**{n: v for n, v in os.environ.items() if n not in FROM_THE_DESKTOP}, **there}))
    monkeypatch.setattr("bridge.at_login.run", lambda _argv, **_how: (0, json.dumps(there)))
    system.renew_desktop_variables()
    assert touched == []
    there["DISPLAY"] = ":1"
    del there["XAUTHORITY"]
    system.renew_desktop_variables()
    assert touched == ["DISPLAY", "XAUTHORITY"]


@pytest.mark.skipif(os.name == "nt", reason="Linux: a unit that began at boot has none of them")
@pytest.mark.parametrize("answer", [(1, ""), (-1, "timed out"), (0, "DISPLAY=:1\n"), (0, "[]")])
def test_no_answer_from_systemd_changes_nothing(monkeypatch, _in_the_unit, answer):
    monkeypatch.setattr("bridge.at_login.run", lambda _argv, **_how: answer)
    system.renew_desktop_variables()
    assert all(os.environ[name] == "before" for name in FROM_THE_DESKTOP)


@pytest.mark.parametrize("held_in", [None, "bridge-12.scope", "bridge-1-2.scope"])
def test_a_bridge_that_was_started_on_the_desktop_keeps_its_variables(monkeypatch, _in_the_unit, held_in):
    """It has the right ones, and one of the test kit must never get the real desktop's. `at_login.run` fails the test."""
    if os.name != "nt":
        monkeypatch.setattr("bridge.scopes._own", held_in)
    system.renew_desktop_variables()
    assert all(os.environ[name] == "before" for name in FROM_THE_DESKTOP)


def test_a_program_that_is_run_for_what_starts_at_login_does_no_harm(tmp_path):
    """Its exit code and what it wrote; -1 for one that is not there or does not end in time."""
    run = _REAL_RUN  # here only for Python
    assert run([sys.executable, "-c", "import sys; print('said'); sys.exit(3)"]) == (3, "said\n")
    assert run([str(tmp_path / "none")])[0] == -1
    assert run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.5)[0] == -1
