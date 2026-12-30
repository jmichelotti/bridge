"""`uv run bridge --check` says what Bridge lacks on a computer (ON-044)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from bridge import app as app_mod
from bridge import check, system
from bridge.check import TRIED, Line, as_text, look
from bridge.paths import save_settings
from bridge.tasksource import Keys
from bridge.vibe_limits import VibeLimitsError
from tests.vikunja_double import Double

SIGNED_IN = {"loggedIn": True, "email": "somebody@example.org", "orgName": "Somebody's Organization", "authMethod": "claude.ai"}
OPENCODE = "\x1b[0m\n┌  Credentials \x1b[90m~/.local/share/opencode/auth.json\n│\n●  OpenCode Go \x1b[90mapi\n│\n└  1 credentials\n"


class Computer:
    """What is installed, and what each program answers."""

    def __init__(self) -> None:
        self.programs = {"git", "claude", "codex", "opencode", "vibe-app-server", "vibe"}
        self.answers: dict[str, tuple[int, str]] = {
            "git --version": (0, "git version 2.43.0\n"),
            "claude --version": (0, f"{TRIED['claude']} (Claude Code)\n"),
            "claude auth status": (0, json.dumps(SIGNED_IN)),
            "codex --version": (0, f"codex-cli {TRIED['codex']}\n"),
            "codex login status": (0, "Logged in using ChatGPT\n"),
            "opencode --version": (0, f"{TRIED['opencode']}\n"),
            "opencode auth list": (0, OPENCODE),
            "vibe --version": (0, f"vibe {TRIED['vibe']}\n"),
        }
        self.vibe: Exception | None = None

    def which(self, name: str) -> str | None:
        return f"/bin/{name}" if name in self.programs else None

    async def ask(self, argv: list[str]) -> tuple[int, str]:
        assert argv[0].startswith("/bin/"), argv
        return self.answers[" ".join([argv[0].removeprefix("/bin/"), *argv[1:]])]

    async def ask_vibe(self, _program: str) -> None:
        if self.vibe is not None:
            raise self.vibe

    def look(self, home: Path, path: str = "/usr/bin") -> list[Line]:
        return asyncio.run(look(ask=self.ask, ask_vibe=self.ask_vibe, which=self.which, home=home, environ={"PATH": path}))


@pytest.fixture(params=["windows", "linux"])
def on(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(system, "NAME", request.param)
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    monkeypatch.setattr(system, "window_problem", lambda: None)
    monkeypatch.setattr(check, "_start_entry", lambda _home, _environ: Line("ok", "Start", "Bridge is in the menu"))
    monkeypatch.setattr(system, "at_login_state", lambda _data: True)
    return request.param


def _of(lines: list[Line], what: str) -> Line:
    [line] = [line for line in lines if line.what == what]
    return line


def test_everything_is_there(on: str, tmp_path: Path) -> None:
    lines = Computer().look(tmp_path)
    assert _of(lines, "Claude Code") == Line("ok", "Claude Code", f"{TRIED['claude']}, signed in")
    assert _of(lines, "Codex") == Line("ok", "Codex", f"{TRIED['codex']}, signed in")
    assert _of(lines, "OpenCode") == Line("ok", "OpenCode", f"{TRIED['opencode']}, signed in")
    assert _of(lines, "Mistral Vibe") == Line("ok", "Mistral Vibe", f"{TRIED['vibe']}, signed in")
    assert _of(lines, "git") == Line("ok", "git", "2.43.0")
    assert {line.state for line in lines if line.what != "Antigravity"} == {"ok"}
    text = as_text(lines)
    assert text.isascii() and "Claude Code" in text
    for private in ("example.org", "Organization", "auth.json", "ChatGPT"):
        assert private not in text


def test_another_version_is_named_and_is_no_fault(on: str, tmp_path: Path) -> None:
    computer = Computer()
    computer.answers["codex --version"] = (0, "codex-cli 9.9.9\n")
    assert _of(computer.look(tmp_path), "Codex") == Line("ok", "Codex", f"9.9.9, signed in (Bridge was tried with {TRIED['codex']})")


@pytest.mark.parametrize(
    ("what", "asked", "answer", "command"),
    [
        ("Claude Code", "claude auth status", (1, '{"loggedIn": false}'), "claude"),
        ("Codex", "codex login status", (1, "Not logged in\n"), "codex login"),
        ("OpenCode", "opencode auth list", (0, "┌  Credentials ~/.local/share/opencode/auth.json\n│\n└  0 credentials\n"), "opencode auth login"),
    ],
)
def test_who_is_not_signed_in(on: str, tmp_path: Path, what: str, asked: str, answer: tuple[int, str], command: str) -> None:
    computer = Computer()
    computer.answers[asked] = answer
    line = _of(computer.look(tmp_path), what)
    assert (line.state, line.do) == ("note", command) and "not signed in" in line.said


def test_vibe_without_its_sign_in(on: str, tmp_path: Path) -> None:
    computer = Computer()
    computer.vibe = VibeLimitsError("could not ask vibe: Missing MISTRAL_API_KEY environment variable for mistral provider")
    line = _of(computer.look(tmp_path), "Mistral Vibe")
    assert (line.state, line.do) == ("note", "vibe --setup") and "not signed in" in line.said and "MISTRAL" not in line.said
    computer.vibe = VibeLimitsError("could not ask vibe: somebody@example.org has no plan")
    line = _of(computer.look(tmp_path), "Mistral Vibe")
    assert line.state == "note" and "could not tell whether it is signed in" in line.said and "example.org" not in line.said


def test_what_is_not_installed_has_its_command(on: str, tmp_path: Path) -> None:
    computer = Computer()
    computer.programs = {"git", "claude"}
    lines = computer.look(tmp_path)
    for what in ("Codex", "OpenCode", "Mistral Vibe"):
        line = _of(lines, what)
        assert line.state == "note" and line.said == "not installed" and line.do
    assert _of(lines, "Codex").do == "npm install -g @openai/codex" + (" --prefix ~/.local" if on == "linux" else "")
    assert _of(lines, "Mistral Vibe").do == "uv tool install mistral-vibe"
    assert not [line for line in lines if line.state == "missing"]  # one harness is enough
    computer.programs = {"git"}
    line = next(line for line in computer.look(tmp_path) if line.state == "missing")
    assert line.what == "Harnesses" and "at least one" in line.said


@pytest.mark.parametrize("answer", [(-1, ""), (0, "\x00rubbish {"), (3, "")])
def test_a_program_that_hangs_or_talks_rubbish(on: str, tmp_path: Path, answer: tuple[int, str]) -> None:
    computer = Computer()
    for asked in ("claude --version", "claude auth status"):
        computer.answers[asked] = answer
    lines = computer.look(tmp_path)
    line = _of(lines, "Claude Code")
    assert line.state == "note" and "could not tell" in line.said
    assert _of(lines, "Codex").state == "ok"


def test_what_bridge_itself_lacks(on: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "cannot_hold", lambda: "systemd's user session did not answer on the bus")
    monkeypatch.setattr(system, "window_problem", lambda: ("Bridge needs the system package libx.", "sudo apt install libx"))
    computer = Computer()
    computer.programs.discard("git")
    lines = computer.look(tmp_path)
    assert _of(lines, "Chats") == Line("missing", "Chats", "no chat can start: systemd's user session did not answer on the bus")
    assert _of(lines, "Window") == Line("missing", "Window", "Bridge needs the system package libx.", "sudo apt install libx")
    assert _of(lines, "git").state == "missing"
    text = as_text(lines).splitlines()
    at = next(n for n, line in enumerate(text) if "libx." in line)
    assert text[at].split()[0] == "MISSING" and text[at + 1].strip() == "sudo apt install libx"


def _entry(home: Path, path: str) -> None:
    file = home / ".local" / "share" / "applications" / "bridge.desktop"
    file.parent.mkdir(parents=True)
    file.write_text(f'[Desktop Entry]\nExec=env "PATH={path}" "/home/op/uv" run --project "/x" bridge\n', encoding="utf-8")


@pytest.mark.skipif(os.name == "nt", reason="Linux: a PATH with colons between its folders")
def test_the_menu_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "NAME", "linux")
    entry: Callable[[str], Line] = lambda path: check._start_entry(tmp_path, {"PATH": path})
    assert entry("/usr/bin") == Line("note", "Start", "Bridge is not in the menu", "uv run python tools/make_shortcut.py")
    _entry(tmp_path, f"{tmp_path}/.local/bin:/usr/bin")
    assert entry("/usr/bin").state == "ok"  # it may know more than this terminal
    line = entry(f"/usr/bin:/opt/x y/bin:{tmp_path}/tools:{tmp_path}/tools")
    assert (line.state, line.do) == ("note", "uv run python tools/make_shortcut.py")
    assert "/opt/x y/bin, ~/tools" in line.said and str(tmp_path) not in line.said


def test_the_shortcut(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "NAME", "windows")
    monkeypatch.setattr(check, "REPO", tmp_path)
    assert check._start_entry(tmp_path, {}).state == "note"
    (tmp_path / "Bridge.lnk").touch()
    assert check._start_entry(tmp_path, {}).state == "ok"


def test_check_says_whether_bridge_starts_at_login(on: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")

    def said(data: Path | None = None) -> Line:
        computer = Computer()
        return _of(asyncio.run(look(ask=computer.ask, ask_vibe=computer.ask_vibe, which=computer.which, home=tmp_path, environ={}, data=data)), "At login")

    assert said() == said(tmp_path / "usual") == Line("ok", "At login", "Bridge starts at the login")
    monkeypatch.setattr(system, "at_login_state", lambda _data: False)
    assert said() == Line("note", "At login", "Bridge does not start at the login", "uv run bridge --at-login on")
    monkeypatch.setattr(system, "at_login_state", lambda _data: pytest.fail("another folder's Bridge never does"))
    assert said(tmp_path / "other").state == "note" and said(tmp_path / "other").do == ""


def test_the_program_that_is_asked(tmp_path: Path) -> None:
    ask = check.ask_program
    assert asyncio.run(ask([sys.executable, "-c", "print('said'); import sys; sys.exit(3)"])) == (3, "said\n")
    assert asyncio.run(ask([str(tmp_path / "none")])) == (-1, "")


def test_how_the_source_of_tasks_is(tmp_path: Path) -> None:
    """Asked for with the double of `tests/vikunja_double.py`; without a source there is no line."""

    async def said(data: Path) -> list[Line]:
        lines = await look(ask=Computer().ask, ask_vibe=Computer().ask_vibe, which=lambda _name: None, home=tmp_path, environ={}, data=data)
        return [line for line in lines if line.what == "Vikunja"]

    async def run() -> None:
        double = Double()
        dev = double.project("Dev")
        await double.start()
        assert await said(tmp_path) == [] and double.calls == []
        save_settings(tmp_path, {"task_source": {"on": True}})
        assert await said(tmp_path) == [Line("note", "Vikunja", "There is no key for Vikunja. Enter it in Settings")]
        Keys(tmp_path / "sources").save("vikunja", double.url, double.key)
        double.task(dev, title="x")
        assert await said(tmp_path) == [Line("ok", "Vikunja", "answers, 1 open task")]
        double.task(dev, title="y")
        assert await said(tmp_path) == [Line("ok", "Vikunja", "answers, 2 open tasks")]
        await double.stop()
        assert await said(tmp_path) == [Line("note", "Vikunja", "does not answer")]

    asyncio.run(run())


def test_a_program_that_does_not_end(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(check, "PATIENCE_S", 0.5)
    assert asyncio.run(check.ask_program([sys.executable, "-c", "import time; time.sleep(60)"])) == (-1, "")


def test_from_the_command_line_it_only_looks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    async def lines(**_given: object) -> list[Line]:
        return [Line("ok", "git", "2.43.0"), Line(states.pop(0), "Harnesses", "x")]

    states = ["ok", "missing"]
    monkeypatch.setattr(check, "look", lines)
    monkeypatch.setattr(app_mod, "take_place", lambda *_a, **_k: pytest.fail("it takes no place on the data folder"))
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _path: pytest.fail("it writes no log"))
    assert app_mod.main(["--check", "--data-dir", str(tmp_path / "data")]) == 0
    assert app_mod.main(["--check", "--data-dir", str(tmp_path / "data")]) == 1
    assert "git" in capsys.readouterr().out and not (tmp_path / "data").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows: WebView2")
def test_the_window_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    import winreg

    assert system.window_problem() is None  # these tests run in it
    monkeypatch.setattr(winreg, "OpenKey", lambda *_a: (_ for _ in ()).throw(FileNotFoundError()))
    said, do = system.window_problem()
    assert "WebView2" in said and do.startswith("https://")


@pytest.mark.skipif(os.name == "nt", reason="Linux: Qt's libraries")
@pytest.mark.window
def test_the_window_on_linux(monkeypatch: pytest.MonkeyPatch) -> None:
    from bridge import qt_window

    monkeypatch.setenv("DISPLAY", ":0")
    assert system.window_problem() is None
    monkeypatch.setattr(qt_window, "_load", lambda: (_ for _ in ()).throw(OSError("libxcb-cursor.so.0: cannot open shared object file: No such file or directory")))
    assert system.window_problem() == ("Bridge needs the system package libxcb-cursor0.", "sudo apt install libxcb-cursor0")
    monkeypatch.undo()
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    said, do = system.window_problem()
    assert "no desktop" in said and do == ""


@pytest.mark.skipif(os.name == "nt", reason="Linux: a shell without a session")
def test_the_real_thing_without_a_session(tmp_path: Path) -> None:
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8"}
    done = subprocess.run([sys.executable, "-m", "bridge.app", "--check"], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 1 and "MISSING" in done.stdout and "no chat can start" in done.stdout, done
    assert not (tmp_path / ".local").exists()
