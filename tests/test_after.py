"""Tests for the small program that opens the next Bridge (ON-044). It runs outside Bridge, from a copy in the data folder."""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bridge import after
from tests.processes import alive, gone

FREE_PYTHON = getattr(sys, "_base_executable", sys.executable)  # the one the venv was made from
SAYS_WHERE = "import os, sys, pathlib; pathlib.Path(sys.argv[1]).write_text(os.getcwd() + '|' + str(pathlib.Path(sys.argv[2]).exists()))"


def _sleeper(seconds: float, then: Path | None = None) -> subprocess.Popen[bytes]:
    code = f"import pathlib, time; time.sleep({seconds})" + (f"; pathlib.Path({str(then)!r}).touch()" if then else "")
    return subprocess.Popen([FREE_PYTHON, "-I", "-c", code])


@pytest.fixture()
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A folder with the copy, as Bridge leaves it."""
    folder = tmp_path / "ein Ordner ü"
    folder.mkdir()
    shutil.copy(after.__file__, folder / "after.py")
    monkeypatch.setattr(after, "SETTLES_S", 0.0)
    monkeypatch.setattr(after, "__file__", str(folder / "after.py"))
    return folder


def _leave(place: Path, command: list[str], *, pid: int = 0, repo: Path | None = None, **more: Any) -> None:
    version = _git(repo, "rev-parse", "HEAD") if repo and (repo / ".git").exists() else ""
    plan = {"pid": pid, "folder": str(repo or place), "command": command, "log": str(place / "logs" / "update.log"), "back": "", "version": version, "git": shutil.which("git"), **more}
    (place / "next.json").write_text(json.dumps(plan), encoding="utf-8")


@pytest.fixture()
def told(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    heard: list[str] = []
    monkeypatch.setattr(after, "tell", heard.append)
    return heard


def test_it_waits_for_the_last_bridge_and_opens_the_next_one(place: Path, tmp_path: Path) -> None:
    ended, opened = tmp_path / "ended", tmp_path / "opened"
    last = _sleeper(2.0, then=ended)
    _leave(place, [FREE_PYTHON, "-I", "-c", SAYS_WHERE, str(opened), str(ended)], pid=last.pid, repo=tmp_path)
    program = subprocess.Popen([FREE_PYTHON, "-I", str(place / "after.py")])
    until = time.monotonic() + 1.5
    while (place / "next.json").exists() and time.monotonic() < until:
        time.sleep(0.02)
    assert not (place / "next.json").exists() and last.poll() is None  # the sign for the last Bridge that it may close
    assert program.wait(20) == 0
    assert last.wait(5) == 0
    assert opened.read_text() == f"{tmp_path}|True"
    assert sorted(p.name for p in place.iterdir()) == ["after.py", "logs"]


def test_what_the_update_could_not_delete_goes_now(place: Path, told: list[str]) -> None:
    """On Windows a library that the last Bridge had loaded, by another name."""
    for name in ("next-abc", "next-def"):
        (place / name / "bridge" / ".venv").mkdir(parents=True)
        (place / name / "bridge" / ".venv" / "x.pyd").touch()
    _leave(place, [FREE_PYTHON, "-I", "-c", "import pathlib, sys; raise SystemExit(len(list(pathlib.Path(sys.argv[1]).glob('next-*'))))", str(place)])
    assert after.main() == 0 and told == []  # it is gone before the next one starts


def test_it_uses_nothing_that_an_update_could_replace() -> None:
    tree = ast.parse(Path(after.__file__).read_text(encoding="utf-8"))
    names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    names |= {node.module or "." for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert {name.split(".")[0] for name in names} <= set(sys.stdlib_module_names)


def test_one_that_keeps_running_is_taken_to_work(place: Path, told: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(after, "STARTS_WITHIN_S", 1.0)
    pid = tmp_path / "pid"
    _leave(place, [FREE_PYTHON, "-I", "-c", f"import os, pathlib, time; pathlib.Path({str(pid)!r}).write_text(str(os.getpid())); time.sleep(30)"])
    started = time.monotonic()
    assert after.main() == 0
    assert time.monotonic() - started < 10
    try:
        assert alive(int(pid.read_text())) and told == []
    finally:
        os.kill(int(pid.read_text()), 9)


def test_a_last_bridge_that_does_not_end_is_not_waited_for_for_ever(place: Path, told: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(after, "ENDS_WITHIN_S", 0.5)
    last = _sleeper(30)
    try:
        opened = tmp_path / "opened"
        _leave(place, [FREE_PYTHON, "-I", "-c", SAYS_WHERE, str(opened), "x"], pid=last.pid)
        assert after.main() == 0
        assert opened.exists() and last.poll() is None and told == []
    finally:
        last.kill()
        last.wait()


def test_a_last_bridge_that_is_gone_already(place: Path, told: list[str], tmp_path: Path) -> None:
    last = _sleeper(0)
    last.wait()
    assert gone(last.pid)
    opened = tmp_path / "opened"
    _leave(place, [FREE_PYTHON, "-I", "-c", SAYS_WHERE, str(opened), "x"], pid=last.pid)
    started = time.monotonic()
    assert after.main() == 0 and opened.exists()
    assert time.monotonic() - started < 5


@pytest.mark.parametrize(
    ("command", "said"),
    [([FREE_PYTHON, "-I", "-c", "print('error: the packages are not there', flush=True); raise SystemExit(3)"], "error: the packages are not there"), (["no-such-program"], "no-such-program")],
)
def test_one_that_does_not_start_is_told(place: Path, told: list[str], command: list[str], said: str) -> None:
    _leave(place, command)
    assert after.main() == 1
    log = place / "logs" / "update.log"
    assert said in log.read_text(encoding="utf-8", errors="replace")
    [text] = told
    assert "did not start" in text and str(log) in text and said in text


def _git(folder: Path, *args: str) -> str:
    who = ["-c", "user.name=Somebody", "-c", "user.email=somebody@example.com", "-c", "core.autocrlf=false"]
    return subprocess.run(["git", "-C", str(folder), *who, *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    """Two versions of a program. The newer one, which is checked out, does not start."""
    folder = tmp_path / "repo"
    folder.mkdir()
    _git(folder, "init", "-q", "-b", "main")
    for number, code in enumerate(("import pathlib; pathlib.Path('../opened').write_text('one')", "raise SystemExit('two is broken')"), 1):
        (folder / "start.py").write_text(code, encoding="utf-8")
        _git(folder, "add", "start.py")
        _git(folder, "commit", "-q", "-m", f"Number {number}")
    return folder


def test_the_version_before_comes_back(place: Path, told: list[str], repo: Path, tmp_path: Path) -> None:
    before = _git(repo, "rev-parse", "HEAD~1")
    _leave(place, [FREE_PYTHON, "-I", "start.py"], repo=repo, back=before)
    assert after.main() == 1
    assert (tmp_path / "opened").read_text() == "one"
    assert _git(repo, "rev-parse", "HEAD") == before and _git(repo, "branch", "--show-current") == "main"
    [text] = told
    assert "newer Bridge did not start" in text and "one before" in text and "two is broken" in text


def test_the_operator_hears_of_it_while_the_version_before_opens(place: Path, told: list[str], repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Its window is there after seconds, and a word a minute later would be about nothing."""
    monkeypatch.setattr(after, "BACK_WITHIN_S", 1.0)
    _git(repo, "checkout", "-q", "-B", "main", "HEAD~1")
    (repo / "start.py").write_text(f"import os, pathlib, time; pathlib.Path({str(tmp_path / 'pid')!r}).write_text(str(os.getpid())); time.sleep(40)", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "One that stays")
    before = _git(repo, "rev-parse", "HEAD")
    (repo / "start.py").write_text("raise SystemExit('broken')", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "One that is broken")
    _leave(place, [FREE_PYTHON, "-I", "start.py"], repo=repo, back=before)
    started = time.monotonic()
    assert after.main() == 1
    assert time.monotonic() - started < 20 and "one before is back" in told[0]
    os.kill(int((tmp_path / "pid").read_text()), 9)


def test_a_newer_bridge_that_does_not_answer_gives_way_to_the_one_before(place: Path, told: list[str], repo: Path, tmp_path: Path) -> None:
    """`bridge --start` waits for its Bridge and then ends badly: that has to be seen here, or the newer one would be taken to work."""
    from bridge import app

    assert after.STARTS_WITHIN_S >= app.START_WITHIN_S + 30  # uv is on the way there, and brings packages up to date
    (repo / "start.py").write_text("import sys, time; time.sleep(2); raise SystemExit('Bridge did not answer ' + sys.argv[1])", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "One that does not answer")
    before = _git(repo, "rev-parse", "HEAD~2")
    _leave(place, [FREE_PYTHON, "-I", "start.py", "--start"], repo=repo, back=before)
    assert after.main() == 1
    assert (tmp_path / "opened").read_text() == "one" and _git(repo, "rev-parse", "HEAD") == before
    [text] = told
    assert "one before is back" in text and "did not answer --start" in text


_EVERY_KIND = [
    [*kind, *more]
    for kind in (
        ["--background"],
        ["--until-closed"],
        ["--browser"],
        ["--fake"],
        ["--offscreen"],
        ["--fake", "--offscreen"],
        ["--fake", "--background"],
        ["--offscreen", "--background"],
        ["--fake", "--browser"],
        ["--fake", "--until-closed"],
    )
    for more in ([], ["--data-dir", "other"], ["--data-dir", "other", "--disable-webview-accessibility"], ["--data-dir", "other", "--enable-webview-accessibility"])
    if "--data-dir" in more or not {"--fake", "--background"} <= set(kind)  # made-up tools in the background need a folder
]


@pytest.mark.parametrize("window_open", [False, True])
@pytest.mark.parametrize("given", _EVERY_KIND, ids=" ".join)
def test_what_the_next_bridge_is_started_with_means_the_same_bridge(given: list[str], window_open: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The stand-ins above take any arguments. This asks the real parser."""
    from bridge import app, service, system

    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.delenv("BRIDGE_DATA_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    def bridge_of(argv: list[str]) -> tuple[Any, ...]:
        """What `bridge` with these arguments ends up as, and whether it has a window."""
        args = app._parse_args(argv)
        data = Path(args.data_dir or system.data_dir()).resolve()
        one_tree = args.fake or args.offscreen or args.until_closed or args.browser
        if args.start or not (one_tree or args.background):  # the small program: it starts a background Bridge
            return ("background", args.fake, args.offscreen, data, args.disable_webview_accessibility), not args.start
        wanted = app._wanted(args, data)
        kind = "browser" if args.browser else "background" if args.background else "one tree"
        return (kind, wanted.fake, wanted.offscreen, data, wanted.accessibility), wanted.window

    first = app._parse_args(given)
    wanted = app._wanted(first, Path(first.data_dir or system.data_dir()))
    kind, _ = bridge_of(given)
    again, window = bridge_of(service._arguments_again(wanted, window_open))
    assert again == kind
    if kind[0] == "background":
        assert window == (window_open and not (wanted.fake or wanted.offscreen))


def test_a_file_that_somebody_changed_meanwhile_is_not_overwritten(place: Path, told: list[str], repo: Path, tmp_path: Path) -> None:
    newest = _git(repo, "rev-parse", "HEAD")
    (repo / "start.py").write_text("raise SystemExit('mine is broken too')", encoding="utf-8")
    _leave(place, [FREE_PYTHON, "-I", "start.py"], repo=repo, back=_git(repo, "rev-parse", "HEAD~1"))
    assert after.main() == 1
    assert _git(repo, "rev-parse", "HEAD") == newest and "mine" in (repo / "start.py").read_text(encoding="utf-8")
    [text] = told
    assert "Bridge did not start" in text and "one before" not in text


def _commits(repo: Path) -> None:
    (repo / "mine.txt").write_text("mine", encoding="utf-8")
    _git(repo, "add", "mine.txt")
    _git(repo, "commit", "-q", "-m", "Mine")


@pytest.mark.parametrize(
    "work",
    [_commits, lambda repo: _git(repo, "checkout", "-q", "-b", "work"), lambda repo: (_git(repo, "checkout", "-q", "-b", "work"), _commits(repo))],
    ids=["a commit", "a branch", "a commit on a branch"],
)
def test_what_was_done_here_since_the_update_stays(place: Path, told: list[str], repo: Path, tmp_path: Path, work: Callable[[Path], object]) -> None:
    """Bridge can go on for hours after an update before it is opened again."""
    _leave(place, [FREE_PYTHON, "-I", "start.py"], repo=repo, back=_git(repo, "rev-parse", "HEAD~1"))
    work(repo)
    now = _git(repo, "for-each-ref"), _git(repo, "symbolic-ref", "HEAD")
    assert after.main() == 1
    assert (_git(repo, "for-each-ref"), _git(repo, "symbolic-ref", "HEAD")) == now and not (tmp_path / "opened").exists()
    [text] = told
    assert "Bridge did not start" in text and "two is broken" in text and "since the update" in text


def test_without_a_plan_it_does_nothing(place: Path, told: list[str]) -> None:
    assert after.main() == 0
    assert told == [] and [p.name for p in place.iterdir()] == ["after.py"]
