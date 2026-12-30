"""Bridge starts at the login, as a systemd user unit or a task of Task Scheduler. Nothing here reaches either: a
stand-in takes the place of whatever runs such a program, and what would be run and written is compared."""

from __future__ import annotations

import ast
import contextlib
import os
import subprocess
import time
from pathlib import Path

import pytest

from bridge import at_login, system

LINUX = pytest.mark.skipif(os.name == "nt", reason="Linux: a systemd user unit")
WINDOWS = pytest.mark.skipif(os.name != "nt", reason="Windows: a task and a shortcut in the Startup folder")


class Programs:
    """What stands in for systemctl, loginctl, schtasks, taskkill and PowerShell."""

    def __init__(self) -> None:
        self.ran: list[list[str]] = []
        self.variables: list[dict[str, str]] = []
        self.enabled: set[str] = set()
        self.tasks: set[str] = set()
        self.linger = "yes"
        self.fails: str | None = None  # a word of the command that fails

    def __call__(self, argv: list[str], *, env: dict[str, str] | None = None, timeout: float = 30.0) -> tuple[int, str]:
        self.ran.append(list(argv))
        self.variables.append({name: value for name, value in (env or {}).items() if name.startswith("BRIDGE_TASK")})
        if self.fails in argv:
            return 1, "it did not work\n"
        program = argv[0]
        if program == "loginctl":
            return 0, f"{self.linger}\n"
        if program == "systemctl":
            what, unit = argv[2], argv[-1]
            if what == "is-enabled":
                return (0, "enabled\n") if unit in self.enabled else (1, "disabled\n")
            if what == "enable":
                self.enabled.add(unit)
            elif what == "disable":
                self.enabled.discard(unit)
        if program == "schtasks" and argv[1] == "/query":
            return (0 if argv[-1] in self.tasks else 1), ""
        if program == "powershell":
            name = (env or {})["BRIDGE_TASK_NAME"]
            self.tasks.discard(name) if "Unregister" in argv[-1] else self.tasks.add(name)
        return 0, ""

    def did(self) -> list[str]:
        """What was done that changes something or starts it, without what only asks."""
        asks = {"is-enabled", "/query", "show-user", "show", "show-environment"}
        return [" ".join(argv[:-1] if argv[0] == "powershell" else argv) for argv in self.ran if not asks & set(argv)]


@pytest.fixture
def programs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Programs:
    stand_in = Programs()
    monkeypatch.setattr(at_login, "run", stand_in)
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.setenv("PATH", "/opt/tools:/usr/bin")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    return stand_in


# ---- the texts, the same on every system ----


def test_the_unit_says_what_it_should() -> None:
    command = ["/opt/made up/uv", "run", "--quiet", "--project", "/opt/made up/bridge", "bridge", "--background"]
    assert at_login.unit_text("bridge.service", command, "/opt/x y/bin:/usr/bin") == (
        "[Unit]\n"
        "Description=Bridge\n"
        "StartLimitIntervalSec=120\n"
        "StartLimitBurst=5\n"
        "\n"
        "[Service]\n"
        "Type=exec\n"
        'ExecStart=:"/opt/made up/uv" "run" "--quiet" "--project" "/opt/made up/bridge" "bridge" "--background"\n'
        'Environment="PATH=/opt/x y/bin:/usr/bin"\n'
        "Environment=BRIDGE_SCOPE=bridge.service\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "TimeoutStopSec=30\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def test_a_folder_with_a_space_a_percent_and_a_dollar() -> None:
    """`%` is a specifier in every value of a unit. `$` is not looked at after the `:` of ExecStart, nor in Environment."""
    odd = '/opt/a %h $HOME "b" \\c'
    text = at_login.unit_text("bridge.service", [f"{odd}/uv", "--data-dir", odd], odd)
    written = '/opt/a %%h $HOME \\"b\\" \\\\c'
    assert f'ExecStart=:"{written}/uv" "--data-dir" "{written}"\n' in text
    assert f'Environment="PATH={written}"\n' in text


def test_a_line_break_is_refused() -> None:
    """It would end the line and begin a setting of its own."""
    for command, path in ((["/opt/uv\nExecStartPre=/bin/x"], "/usr/bin"), (["/opt/uv"], "/usr/bin\r")):
        with pytest.raises(ValueError, match="line break"):
            at_login.unit_text("bridge.service", command, path)


def test_the_name_of_the_usual_folder_and_of_another(programs: Programs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))  # where the socket of a Linux session would be
    assert at_login.name_for(tmp_path / "usual") == "bridge"
    other = at_login.name_for(tmp_path / "other")
    assert other == f"bridge-{at_login.folder_key(tmp_path / 'other')}" and len(other) == len("bridge-") + 16
    assert str(system.bell_address(tmp_path / "other")).removesuffix(".sock").endswith(at_login.folder_key(tmp_path / "other"))
    assert at_login.is_unit("bridge.service") and at_login.is_unit(f"{other}.service")
    for not_one in (None, "", "bridge-12.scope", "bridge-1-2.scope", "x.service"):
        assert not at_login.is_unit(not_one)


def test_the_task_is_registered_with_these_settings() -> None:
    """No time limit, on batteries too, normal priority, one at a time, and only while the user is logged on."""
    argv, variables = at_login.task("Bridge", r"C:\a b\$x's\uvw.exe", ["run", "--project", r"C:\a b\$x's", "bridge", "--background"], r"C:\a b\$x's")
    assert argv == ["powershell", "-NoProfile", "-NonInteractive", "-Command", at_login.REGISTER]
    assert variables == {
        "BRIDGE_TASK_NAME": "Bridge",
        "BRIDGE_TASK_PROGRAM": r"C:\a b\$x's\uvw.exe",
        "BRIDGE_TASK_ARGUMENTS": subprocess.list2cmdline(["run", "--project", r"C:\a b\$x's", "bridge", "--background"]),
        "BRIDGE_TASK_FOLDER": r"C:\a b\$x's",
    }
    # Nothing of the folder is in the script itself, so there is nothing that PowerShell could take for its own.
    assert at_login.REGISTER == (
        "$ErrorActionPreference = 'Stop'\n"
        "$action = New-ScheduledTaskAction -Execute $env:BRIDGE_TASK_PROGRAM -Argument $env:BRIDGE_TASK_ARGUMENTS -WorkingDirectory $env:BRIDGE_TASK_FOLDER\n"
        "$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 5 -MultipleInstances IgnoreNew\n"
        "$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited\n"
        "Register-ScheduledTask -TaskName $env:BRIDGE_TASK_NAME -Description 'Bridge' -Action $action -Settings $settings -Principal $principal -Force | Out-Null\n"
    )


# ---- on, off, state and start on Linux ----


def _on(programs: Programs, data: Path, uv: str = "/opt/uv") -> list[str]:
    return system.at_login_on(data, Path(uv), Path("/opt/bridge"))


def _unit(name: str = "bridge") -> Path:
    return at_login.unit_dir() / f"{name}.service"


@LINUX
def test_on_writes_and_enables_and_starts_nothing(programs: Programs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    venv = tmp_path / "venv"
    monkeypatch.setenv("VIRTUAL_ENV", str(venv))  # `uv run` puts Bridge's own Python first
    monkeypatch.setenv("PATH", f"{venv}/bin:/opt/tools:/usr/bin")
    said = _on(programs, tmp_path / "usual")
    command = ["/opt/uv", "run", "--quiet", "--project", "/opt/bridge", "bridge", "--background"]
    assert _unit().read_text(encoding="utf-8") == at_login.unit_text("bridge.service", command, "/opt/tools:/usr/bin")
    assert programs.did() == ["systemctl --user daemon-reload", "systemctl --user enable bridge.service"]
    assert said == ["Bridge now starts at the login. A Bridge that runs now goes on as it is; the next start is by the unit."]


@LINUX
def test_on_twice_and_off_twice_is_fine(programs: Programs, tmp_path: Path) -> None:
    data = tmp_path / "usual"
    _on(programs, data)
    programs.ran.clear()
    _on(programs, data)
    assert programs.did() == []  # nothing is changed and nothing reloaded
    system.at_login_off(data)
    assert programs.did() == ["systemctl --user disable bridge.service", "systemctl --user daemon-reload"]
    assert not _unit().exists() and not programs.enabled
    programs.ran.clear()
    system.at_login_off(data)
    assert programs.did() == []  # and at no time is a Bridge stopped


@LINUX
def test_another_folder_has_a_unit_of_its_own_that_is_never_enabled(programs: Programs, tmp_path: Path) -> None:
    data = tmp_path / "a b %h $x"
    name = at_login.name_for(data)
    said = _on(programs, data)
    text = _unit(name).read_text(encoding="utf-8")
    assert f'"--background" "--data-dir" "{tmp_path}/a b %%h $x"\n' in text and f"BRIDGE_SCOPE={name}.service\n" in text
    assert programs.did() == ["systemctl --user daemon-reload"] and not _unit().exists()
    assert any(name in sentence and "not started at the login" in sentence for sentence in said)
    assert system.at_login_state(data) is True and system.at_login_state(tmp_path / "usual") is False
    system.at_login_off(data)
    assert not _unit(name).exists() and system.at_login_state(data) is False


@LINUX
def test_on_says_when_the_user_does_not_linger(programs: Programs, tmp_path: Path) -> None:
    programs.linger = "no"
    said = _on(programs, tmp_path / "usual")
    assert any("at the login and not before it" in s and "loginctl enable-linger" in s for s in said)
    assert ["loginctl", "show-user", str(os.getuid()), "--property=Linger", "--value"] in programs.ran
    assert not [argv for argv in programs.ran if "enable-linger" in argv]  # the operator runs it


@LINUX
def test_state_is_what_is_there(programs: Programs, tmp_path: Path) -> None:
    data = tmp_path / "usual"
    assert system.at_login_state(data) is False
    _on(programs, data)
    assert system.at_login_state(data) is True
    programs.enabled.clear()  # disabled by hand
    assert system.at_login_state(data) is False
    programs.ran.clear()
    _on(programs, data)
    assert programs.did() == ["systemctl --user enable bridge.service"]


@LINUX
def test_the_unit_is_started_where_there_is_one(programs: Programs, tmp_path: Path) -> None:
    data = tmp_path / "usual"
    assert system.start_background(data) is False and programs.ran == []
    _on(programs, data)
    programs.ran.clear()
    assert system.start_background(data) is True
    # A unit that has failed too often is not started until that is forgotten.
    assert programs.did() == ["systemctl --user reset-failed bridge.service", "systemctl --user start bridge.service"]
    programs.ran.clear()
    system.end_background(data, time.time())
    assert programs.did() == ["systemctl --user stop bridge.service"]
    programs.fails = "start"
    with pytest.raises(OSError, match="it did not work"):
        system.start_background(data)


@LINUX
def test_a_reload_that_fails_leaves_no_unit_behind(programs: Programs, tmp_path: Path) -> None:
    """Else the next `on` would find the same text, and never reload."""
    programs.fails = "daemon-reload"
    with pytest.raises(OSError, match="it did not work"):
        _on(programs, tmp_path / "usual")
    assert not _unit().exists()


# ---- the same on Windows ----


@pytest.fixture
def shortcuts(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    written: list[dict[str, str]] = []

    def write(spec: dict[str, str]) -> Path:
        written.append(dict(spec))
        Path(spec["path"]).parent.mkdir(parents=True, exist_ok=True)
        Path(spec["path"]).touch()
        return Path(spec["path"])

    monkeypatch.setattr("bridge.shortcut_windows.write_shortcut", write)
    return written


@WINDOWS
def test_on_registers_the_task_and_the_startup_entry(programs: Programs, shortcuts: list, tmp_path: Path) -> None:
    data, repo = tmp_path / "usual", tmp_path / "a b $x's"
    (tmp_path / "uvw.exe").touch()
    system.at_login_on(data, tmp_path / "uv.exe", repo)
    assert programs.ran == [at_login.task("Bridge", "", [], "")[0]]
    argv = ["run", "--quiet", "--project", str(repo), "bridge", "--background"]
    assert programs.variables == [at_login.task("Bridge", str(tmp_path / "uvw.exe"), argv, str(repo))[1]]
    [link] = shortcuts
    assert link["path"] == str(at_login.startup_dir() / "Bridge.lnk") and link["target"] == str(tmp_path / "uvw.exe")
    assert link["arguments"] == subprocess.list2cmdline(["run", "--quiet", "--project", str(repo), "bridge", "--start"])
    assert system.at_login_state(data) is True

    programs.ran.clear()
    assert system.start_background(data) is True and programs.did() == ["schtasks /run /tn Bridge"]
    system.at_login_off(data)
    assert not Path(link["path"]).exists() and not programs.tasks and system.at_login_state(data) is False
    system.at_login_off(data)
    programs.ran.clear()
    assert system.start_background(data) is False and programs.did() == []


@WINDOWS
def test_another_folder_has_a_task_of_its_own_and_no_startup_entry(programs: Programs, shortcuts: list, tmp_path: Path) -> None:
    data = tmp_path / "other"
    system.at_login_on(data, tmp_path / "uv.exe", tmp_path)
    assert programs.tasks == {at_login.name_for(data)} and shortcuts == [] and system.at_login_state(data) is True
    assert "--data-dir" in programs.variables[0]["BRIDGE_TASK_ARGUMENTS"]


@pytest.mark.parametrize(
    ("created", "said", "may"),
    [
        (101.0, None, True),
        (101.0, "wait", True),
        (99.0, None, False),  # it was there before the task was run
        (100.0, None, False),
        (None, None, False),  # nobody can tell when it began
        (101.0, "open", False),  # it serves, so it may have chats
        (101.0, "coming", False),  # and so says one of before
    ],
)
def test_what_a_given_up_start_may_end(created: float | None, said: str | None, may: bool) -> None:
    assert at_login.may_end(created, 100.0, said) is may


@WINDOWS
@pytest.mark.parametrize(("created", "said", "ended"), [(101.0, None, True), (99.0, None, False), (None, None, False), (101.0, "open", False)])
def test_a_start_that_is_given_up_ends_the_task_and_perhaps_what_has_the_folder(
    programs: Programs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, created: float | None, said: str | None, ended: bool
) -> None:
    """Ending the task ends uv only. The Bridge that has the folder is ended only where the task can have started it."""
    from bridge import doorbell, system_windows
    from bridge.one_bridge import Place

    data = tmp_path / "usual"
    programs.tasks.add("Bridge")
    system.end_background(data, 100.0)
    assert programs.did() == ["schtasks /end /tn Bridge"]
    monkeypatch.setattr(system_windows, "_created", lambda _pid: contextlib.nullcontext(created))
    monkeypatch.setattr(system_windows, "_GONE_WITHIN_S", 0.1)
    monkeypatch.setattr(doorbell, "ring", lambda _data, _ask, **_how: None if said is None else {"said": said})
    held = Place(data)
    assert held.take()
    programs.ran.clear()
    try:
        system.end_background(data, 100.0)
    finally:
        held.leave()
    assert programs.did() == ["schtasks /end /tn Bridge", *([f"taskkill /T /F /PID {os.getpid()}"] if ended else [])]


@WINDOWS
def test_when_a_process_was_created() -> None:
    from bridge import system_windows

    with system_windows._created(os.getpid()) as created:
        assert created is not None and time.time() - 3600 < created <= time.time()
    with system_windows._created(0) as created:  # nobody may open it
        assert created is None


# ---- the command, and what it never does ----


def test_at_login_says_and_ends_with_what_it_is(programs: Programs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from bridge import app

    state = [False]
    calls: list = []
    monkeypatch.setattr(system, "at_login_state", lambda _data: state[0])
    monkeypatch.setattr(system, "at_login_on", lambda data, uv, repo: calls.append(("on", data, uv, repo)) or ["One.", "Two."])
    monkeypatch.setattr(system, "at_login_off", lambda data: calls.append(("off", data)))
    monkeypatch.setattr(system, "hold_bridge", lambda: pytest.fail("it makes no scope"))
    monkeypatch.setenv("UV", "/opt/uv")
    data = ["--data-dir", str(tmp_path / "usual")]
    assert app.main(["--at-login", "state", *data]) == 1 and len(capsys.readouterr().out.splitlines()) == 1
    state[0] = True
    assert app.main(["--at-login", "state", *data]) == 0 and len(capsys.readouterr().out.splitlines()) == 1
    assert app.main(["--at-login", "on", *data]) == 0 and capsys.readouterr().out == "One.\nTwo.\n"
    assert app.main(["--at-login", "off", *data]) == 0 and "goes on" in capsys.readouterr().out
    repo = Path(app.__file__).resolve().parent.parent
    assert calls == [("on", tmp_path / "usual", Path("/opt/uv"), repo), ("off", tmp_path / "usual")]

    def fails(*_args: object) -> None:
        raise OSError("no user session")

    monkeypatch.setattr(system, "at_login_off", fails)
    assert app.main(["--at-login", "off", *data]) == 1 and "no user session" in capsys.readouterr().err


def test_everything_that_is_run_goes_through_one_way(programs: Programs, shortcuts: list, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Everything that could change what starts on this computer goes through `at_login.run`, which the stand-in replaces."""
    def real(*argv: object, **_how: object) -> None:
        pytest.fail(f"a real program was started: {argv}")

    monkeypatch.setattr(subprocess, "Popen", real)
    if os.name != "nt":
        from bridge import scopes  # it cannot be loaded on Windows

        monkeypatch.setattr(scopes, "_own", "bridge.service")
    data = tmp_path / "usual"
    system.at_login_on(data, tmp_path / "uv", tmp_path)
    system.at_login_state(data)
    system.start_background(data)
    system.end_background(data, time.time())
    system.renew_desktop_variables()
    system.end_what_was_left()
    system.at_login_off(data)
    reached = {argv[0] for argv in programs.ran}
    assert reached and reached <= {"systemctl", "loginctl", "schtasks", "powershell", "taskkill"}


def test_no_real_program_is_reached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The safeguard itself (tests/conftest.py): without a stand-in, whatever would run such a program fails the test."""

    def past_it(*argv: object, **_how: object) -> None:
        raise AssertionError(f"the safeguard let this through: {argv}")  # and nothing real is run all the same

    monkeypatch.setattr(subprocess, "run", past_it)
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.setenv("UV", str(tmp_path / "uv"))
    at_login.unit_dir().mkdir(parents=True)
    (at_login.unit_dir() / "bridge.service").touch()  # so that Linux has something to start
    for call in (
        lambda: at_login.run(["systemctl"]),
        lambda: at_login.must(["systemctl"]),
        lambda: system.start_background(tmp_path / "usual"),
        lambda: at_login.main("on", tmp_path / "usual"),
    ):
        with pytest.raises(pytest.fail.Exception, match="a real program would have been run"):
            call()


def test_nothing_holds_on_to_the_real_way_of_running() -> None:
    """The safeguard replaces `at_login.run` by its name. Whoever took the function itself before would get past it."""
    for path in sorted((at_login.REPO / "bridge").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[-1] == "at_login":
                assert not {name.name for name in node.names} & {"run", "*"}, path.name
            elif isinstance(node, ast.Attribute) and node.attr == "run" and ast.unparse(node.value).split(".")[-1] == "at_login":
                assert id(node) in called, path.name
