"""Tests for looking for a newer Bridge (ON-044). Git is real, in temp folders. Nobody is asked: GitHub is a small server
of the test's own."""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from bridge import programs, system, updates
from bridge.updates import Offer, State, UpdateError, Updates, passed_on_github, slug_of
from tests.programs import make_program

ADDRESS = "https://github.com/someone/bridge.git"
REPO = Path(__file__).resolve().parent.parent


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


class Places:
    """`here` is the checkout that Bridge runs from; its origin has a GitHub address, and lies next door. `desk` is where the
    next version is written."""

    def __init__(self, root: Path) -> None:
        self.root, self.origin, self.here, self.desk = root, root / "origin.git", root / "here", root / "desk"
        root.mkdir()
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(root, "clone", "-q", str(self.origin), str(self.desk))
        git(self.desk, "checkout", "-q", "-b", "main")
        for name in ("pyproject.toml", "uv.lock"):
            (self.desk / name).write_text("version = 1\n", encoding="utf-8")
            git(self.desk, "add", name)
        self.write("The first version")
        git(root, "clone", "-q", str(self.origin), str(self.here))
        git(self.here, "remote", "set-url", "origin", ADDRESS)
        git(self.here, "config", f"url.{self.origin.as_posix()}.insteadOf", ADDRESS)

    def write(self, *titles: str) -> str:
        """Commits at the desk, pushed to the origin; the newest one's name."""
        for title in titles:
            with (self.desk / "bridge.txt").open("a", encoding="utf-8") as f:
                f.write(f"{title}\n")
            git(self.desk, "add", "bridge.txt")
            git(self.desk, "commit", "-q", "-m", f"{title}\n\nAnd why.")
        git(self.desk, "push", "-q", "origin", "main")
        return git(self.desk, "rev-parse", "HEAD")


@pytest.fixture()
def places(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Places:
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = Somebody\n\temail = somebody@example.com\n[core]\n\tautocrlf = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return Places(tmp_path / "places")


class Tests:
    """Says how the tests of a version went, and keeps what it was asked."""

    __test__ = False

    def __init__(self, said: bool | None = True) -> None:
        self.said = said
        self.asked: list[tuple[str, str]] = []

    async def __call__(self, slug: str, sha: str) -> bool | None:
        self.asked.append((slug, sha))
        return self.said


def look(folder: Path, tests: Tests | None = None) -> State:
    return asyncio.run(Updates(folder, folder.parent / "update", tests or Tests()).look())


# ---- what is there ----


def test_the_newest_version_has_nothing_to_offer(places: Places) -> None:
    tests, before = Tests(), time.time()
    state = look(places.here, tests)
    assert (state.kind, state.sha, state.titles) == ("none", "", ())
    assert "newest" in state.said
    assert before <= state.at <= time.time()
    assert tests.asked == []


def test_a_newer_one_that_passed_its_tests_is_ready(places: Places) -> None:
    sha = places.write("Say hello", "Say good-bye – in every language")
    tests = Tests()
    state = look(places.here, tests)
    assert (state.kind, state.sha) == ("ready", sha)
    assert state.titles == ("Say good-bye – in every language", "Say hello")
    assert tests.asked == [("someone/bridge", sha)]


def test_no_more_than_twenty_titles(places: Places) -> None:
    places.write(*(f"Number {n}" for n in range(1, 24)))
    assert look(places.here).titles == tuple(f"Number {n}" for n in range(23, 3, -1))


@pytest.mark.parametrize(("said", "kind", "word"), [(None, "testing", "not passed yet"), (False, "failed_tests", "failed")])
def test_one_whose_tests_did_not_pass_is_not_offered(places: Places, said: bool | None, kind: str, word: str) -> None:
    places.write("Say hello")
    state = look(places.here, Tests(said))
    assert (state.kind, state.sha, state.titles) == (kind, "", ())
    assert word in state.said


# ---- a checkout that somebody works in is left alone ----


def _on_another_branch(here: Path) -> None:
    git(here, "checkout", "-q", "-b", "work")


def _on_no_branch(here: Path) -> None:
    git(here, "checkout", "-q", "--detach")


def _with_a_changed_file(here: Path) -> None:
    (here / "bridge.txt").write_text("mine\n", encoding="utf-8")


def _with_a_staged_file(here: Path) -> None:
    (here / "new.txt").write_text("mine\n", encoding="utf-8")
    git(here, "add", "new.txt")


def _with_a_commit(here: Path) -> None:
    (here / "mine.txt").write_text("mine\n", encoding="utf-8")
    git(here, "add", "mine.txt")
    git(here, "commit", "-q", "-m", "Mine")


@pytest.mark.parametrize(
    ("so", "words"),
    [
        ((_on_another_branch,), ["branch work"]),
        ((_on_no_branch,), ["on no branch"]),
        ((_with_a_changed_file,), ["changed"]),
        ((_with_a_staged_file,), ["changed"]),
        ((_with_a_commit,), ["commits of its own"]),
        ((_on_another_branch, _with_a_commit, _with_a_changed_file), ["branch work", "changed", "commits of its own"]),
    ],
)
def test_a_checkout_that_somebody_works_in_says_what_is_in_the_way(places: Places, so: tuple[Callable[[Path], None], ...], words: list[str]) -> None:
    places.write("Say hello")
    for make in so:
        make(places.here)
    tests = Tests()
    state = look(places.here, tests)
    assert (state.kind, state.sha, state.titles) == ("blocked", "", ())
    everything = ["branch work", "on no branch", "changed", "commits of its own"]
    assert [word for word in everything if word in state.said] == words
    assert tests.asked == []


def test_files_that_git_does_not_know_are_in_nobodys_way(places: Places) -> None:
    sha = places.write("Say hello")
    (places.here / "notes.txt").write_text("mine\n", encoding="utf-8")
    assert look(places.here).sha == sha


def test_one_that_is_only_ahead_has_nothing_to_take(places: Places) -> None:
    _with_a_commit(places.here)
    _with_a_changed_file(places.here)
    assert look(places.here).kind == "none"


def test_looking_changes_nothing_in_the_checkout(places: Places) -> None:
    sha = places.write("Say hello")
    own = places.here / "bridge.txt"
    own.touch()  # git would now like to write down that it is still the same

    def _now() -> dict[str, Any]:
        files = [p for p in places.here.rglob("*") if p.is_file() and ".git" not in p.relative_to(places.here).parts]
        inside = {p.name: p.read_bytes() for p in (places.here / ".git").iterdir() if p.is_file()}
        refs = [line for line in git(places.here, "for-each-ref").splitlines() if "refs/remotes/origin/" not in line]
        return {"files": {p: p.read_bytes() for p in files}, "inside": inside, "refs": refs}

    before = _now()
    assert look(places.here).kind == "ready"
    assert _now() == before
    assert git(places.here, "rev-parse", "refs/remotes/origin/main") == sha


# ---- nobody can tell ----


def test_no_network(places: Places) -> None:
    git(places.here, "remote", "set-url", "origin", "http://127.0.0.1:9/bridge.git")
    state = look(places.here)
    assert (state.kind, state.sha) == ("unknown", "")
    assert "127.0.0.1" in state.said


def test_no_origin(places: Places) -> None:
    git(places.here, "remote", "remove", "origin")
    state = look(places.here)
    assert state.kind == "unknown" and "origin" in state.said


def test_no_checkout(places: Places, tmp_path: Path) -> None:
    plain, inside = tmp_path / "plain", places.here / "lib" / "bridge"
    plain.mkdir()
    inside.mkdir(parents=True)
    for folder in (plain, inside, tmp_path / "nowhere"):
        state = look(folder)
        assert state.kind == "unknown" and "checkout" in state.said, folder


def test_no_git(places: Places, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    state = look(places.here)
    assert state.kind == "unknown" and "git is not installed" in state.said


def test_an_origin_that_is_not_on_github(places: Places) -> None:
    git(places.here, "remote", "set-url", "origin", str(places.origin))
    places.write("Say hello")
    tests = Tests()
    state = look(places.here, tests)
    assert state.kind == "unknown" and "GitHub" in state.said
    assert tests.asked == []


class _Silent:
    """Somebody who takes the call and says nothing."""

    async def __aenter__(self) -> _Silent:
        self.called, self.hung_up = asyncio.Event(), asyncio.Event()
        self._server = await asyncio.start_server(self._listen, "127.0.0.1", 0)
        self.address = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}/bridge.git"
        return self

    async def __aexit__(self, *_exc: object) -> None:
        self._server.close()

    async def _listen(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.called.set()
        try:
            while await reader.read(4096):
                pass
        except ConnectionError:
            pass
        self.hung_up.set()
        writer.close()


def test_an_origin_that_never_answers_is_given_up(places: Places, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(updates, "PATIENCE_S", 3.0)

    async def run() -> None:
        async with _Silent() as silent:
            git(places.here, "remote", "set-url", "origin", silent.address)
            started = time.monotonic()
            state = await Updates(places.here, places.root / "update", Tests()).look()
            assert state.kind == "unknown" and "no answer" in state.said
            assert time.monotonic() - started < 15
            await asyncio.wait_for(silent.hung_up.wait(), 10)  # git's own helpers are gone too

    asyncio.run(run())


def test_nothing_of_git_stays_when_bridge_closes(places: Places) -> None:
    async def run() -> None:
        async with _Silent() as silent:
            git(places.here, "remote", "set-url", "origin", silent.address)
            looking = asyncio.create_task(Updates(places.here, places.root / "update", Tests()).look())
            await asyncio.wait_for(silent.called.wait(), 30)
            started = time.monotonic()
            looking.cancel()
            with pytest.raises(asyncio.CancelledError):
                await looking
            assert time.monotonic() - started < 10
            await asyncio.wait_for(silent.hung_up.wait(), 10)

    asyncio.run(run())


def test_two_looks_at_once_are_not_in_each_others_way(places: Places) -> None:
    sha = places.write("Say hello")

    async def run() -> list[State]:
        both = Updates(places.here, places.root / "update", Tests())
        return await asyncio.gather(both.look(), both.look(), both.look())

    assert [(state.kind, state.sha) for state in asyncio.run(run())] == [("ready", sha)] * 3


# ---- taking it ----


# Stands in for uv: writes down how it was called, and what it found where it was sent.
_UV = """
import json, os, pathlib, subprocess, sys
said = pathlib.Path(os.environ["SAID"])
project = pathlib.Path(sys.argv[sys.argv.index("--project") + 1])
head = subprocess.run(["git", "-C", os.environ["HERE"], "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
names = ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT")
found = {p.relative_to(project).as_posix(): p.read_text() for p in project.rglob("*") if p.is_file()}
said.write_text(json.dumps({"args": sys.argv[1:], "project": str(project), "found": found, "head": head, "env": {n: os.environ.get(n) for n in names}}))
print("Resolved 3 packages")
if os.environ.get("FAILS"):
    print("error: Failed to fetch: `https://pypi.org/simple/aiohttp/`\\n  Caused by: dns error", file=sys.stderr)
    raise SystemExit(2)
"""


@pytest.fixture()
def uv(places: Places, monkeypatch: pytest.MonkeyPatch) -> Path:
    said = places.root / "said.json"
    monkeypatch.setenv("UV", str(make_program(places.root / "programs", "uv", _UV)))
    monkeypatch.setenv("SAID", str(said))
    monkeypatch.setenv("HERE", str(places.here))
    monkeypatch.setenv("VIRTUAL_ENV", str(places.root / "venv"))
    monkeypatch.setenv("UV_PROJECT_ENVIRONMENT", str(places.root / "venv"))
    return said


def install(places: Places, sha: str, tests: Tests | None = None) -> Updates:
    own = Updates(places.here, places.root / "update", tests or Tests())
    asyncio.run(own.install(sha))
    return own


def test_the_newer_version_is_put_in_place(places: Places, uv: Path) -> None:
    before = git(places.here, "rev-parse", "HEAD")
    sha = places.write("Say hello")
    own = install(places, sha)
    assert git(places.here, "rev-parse", "HEAD") == sha and git(places.here, "branch", "--show-current") == "main"
    assert (places.here / "bridge.txt").read_text(encoding="utf-8").endswith("Say hello\n")
    assert git(places.here, "status", "--porcelain") == ""
    assert own.came_from == before
    assert not uv.exists()  # the packages are the same
    assert asyncio.run(own.look()).kind == "none"


@pytest.mark.parametrize(("name"), ["uv.lock", "pyproject.toml"])
def test_other_packages_are_fetched_before_anything_moves(places: Places, uv: Path, name: str) -> None:
    before = git(places.here, "rev-parse", "HEAD")
    (places.desk / name).write_text("version = 2\n", encoding="utf-8")
    git(places.desk, "add", name)
    sha = places.write("Need another package")
    (places.root / "update" / "next-old" / "bridge").mkdir(parents=True)  # of an update that was not followed by a restart
    install(places, sha)
    assert list((places.root / "update").iterdir()) == []
    said = json.loads(uv.read_text(encoding="utf-8"))
    assert said["head"] == before
    assert said["found"][name] == "version = 2\n" and "Need another package" in said["found"]["bridge.txt"]
    assert said["args"][0] == "sync" and "--frozen" in said["args"]
    assert said["args"][said["args"].index("--python") + 1] == getattr(sys, "_base_executable", sys.executable)
    # Not the packages of the Bridge that is running.
    assert said["env"]["VIRTUAL_ENV"] is None and Path(said["env"]["UV_PROJECT_ENVIRONMENT"]).is_relative_to(said["project"])
    assert not Path(said["project"]).exists()
    assert git(places.here, "rev-parse", "HEAD") == sha


def test_packages_that_cannot_be_fetched_leave_everything_as_it_is(places: Places, uv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = git(places.here, "rev-parse", "HEAD")
    (places.desk / "uv.lock").write_text("version = 2\n", encoding="utf-8")
    git(places.desk, "add", "uv.lock")
    sha = places.write("Need another package")
    monkeypatch.setenv("FAILS", "1")
    with pytest.raises(UpdateError, match="packages.*Failed to fetch"):
        install(places, sha)
    said = json.loads(uv.read_text(encoding="utf-8"))
    assert git(places.here, "rev-parse", "HEAD") == before and not Path(said["project"]).exists()
    monkeypatch.setenv("UV", str(places.root / "no-such-uv"))
    with pytest.raises(UpdateError, match="uv"):
        install(places, sha)
    monkeypatch.delenv("UV")
    monkeypatch.setattr(updates.shutil, "which", lambda name: None if name == "uv" else "git")
    with pytest.raises(UpdateError, match="uv was not found"):
        install(places, sha)
    assert git(places.here, "rev-parse", "HEAD") == before


@pytest.mark.parametrize(("make", "word"), [(_on_another_branch, "branch work"), (_with_a_changed_file, "changed"), (_with_a_commit, "commits of its own")])
def test_a_checkout_that_somebody_works_in_is_not_moved(places: Places, make: Callable[[Path], None], word: str) -> None:
    sha = places.write("Say hello")
    make(places.here)
    before = git(places.here, "rev-parse", "HEAD")
    with pytest.raises(UpdateError, match=word):
        install(places, sha)
    assert git(places.here, "rev-parse", "HEAD") == before


@pytest.mark.parametrize(("make", "word"), [(_on_another_branch, "branch work"), (_with_a_changed_file, "changed"), (_with_a_commit, "commits of its own")])
def test_nor_one_that_somebody_begins_to_work_in_meanwhile(places: Places, make: Callable[[Path], None], word: str) -> None:
    """GitHub is asked and packages are fetched on the way, which can take minutes."""
    sha, left = places.write("Say hello"), []

    def _now() -> tuple[str, str, str]:
        return git(places.here, "rev-parse", "HEAD"), git(places.here, "status", "--porcelain"), (places.here / "bridge.txt").read_text(encoding="utf-8")

    class Meanwhile(Tests):
        async def __call__(self, slug: str, name: str) -> bool | None:
            make(places.here)
            left.append(_now())
            return await super().__call__(slug, name)

    with pytest.raises(UpdateError, match=word) as refused:
        install(places, sha, Meanwhile())
    assert "hint" not in str(refused.value)
    assert [_now()] == left


def test_a_commit_of_the_very_last_moment_is_not_mixed_in(places: Places, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _nothing(self: Updates) -> str:
        return ""

    sha = places.write("Say hello")
    _with_a_commit(places.here)
    before = git(places.here, "rev-parse", "HEAD")
    monkeypatch.setattr(Updates, "_in_the_way", _nothing)  # it comes just after that look
    with pytest.raises(UpdateError):
        install(places, sha)
    assert git(places.here, "rev-parse", "HEAD") == before


@contextmanager
def _in_use(path: Path) -> Iterator[None]:
    """git cannot replace this file."""
    if system.NAME == "windows":
        with path.open("rb"):
            yield
        return
    path.parent.chmod(0o555)
    try:
        yield
    finally:
        path.parent.chmod(0o755)


def test_a_file_in_use_leaves_nothing_half_done(places: Places) -> None:
    """git replaces one file after the other. A Bridge of which one half is the newer version may not even start."""
    desk, here = places.desk, places.here
    (desk / "part").mkdir()
    for name in ("a.txt", "gone.txt", "part/held.txt", "says something.txt", "z.txt"):
        (desk / name).write_text(f"{name}, the first\n" * 9, encoding="utf-8")
    git(desk, "add", "-A")
    git(here, "pull", "-q", places.origin.as_posix(), places.write("With more files") and "main")
    before = git(here, "rev-parse", "HEAD")

    def _files() -> dict[str, str]:
        return {p.relative_to(here).as_posix(): p.read_text(encoding="utf-8") for p in here.rglob("*") if p.is_file() and ".git" not in p.relative_to(here).parts}

    for name in ("a.txt", "part/held.txt", "z.txt"):
        (desk / name).write_text("the second\n", encoding="utf-8")
    (desk / "new ü.txt").write_text("new\n", encoding="utf-8")
    git(desk, "rm", "-q", "gone.txt")
    git(desk, "mv", "says something.txt", "says it elsewhere.txt")
    git(desk, "add", "-A")
    sha = places.write("Change much")
    (here / "notes.txt").write_text("mine\n", encoding="utf-8")
    was = _files()
    with _in_use(here / "part" / "held.txt"), pytest.raises(UpdateError, match="held.txt"):
        install(places, sha)
    assert _files() == was
    assert git(here, "rev-parse", "HEAD") == before and git(here, "status", "--porcelain") == "?? notes.txt"
    install(places, sha)
    assert git(here, "rev-parse", "HEAD") == sha and git(here, "status", "--porcelain") == "?? notes.txt"


def test_what_could_not_be_put_back_is_said(places: Places, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _run(argv: list[str], patience: float, **more: Any) -> programs.Done:
        if "checkout-index" in argv:
            return programs.Done(1, "", "error: unable to create file a.txt: Permission denied")
        return await real(argv, patience, **more)

    (places.desk / "part").mkdir()
    (places.desk / "part" / "held.txt").write_text("the first\n", encoding="utf-8")
    git(places.desk, "add", "-A")
    places.write("With one more file")
    git(places.here, "pull", "-q", places.origin.as_posix(), "main")
    (places.desk / "part" / "held.txt").write_text("the second\n", encoding="utf-8")
    git(places.desk, "add", "-A")
    sha, real = places.write("Say hello"), programs.run
    monkeypatch.setattr(programs, "run", _run)
    with _in_use(places.here / "part" / "held.txt"), pytest.raises(UpdateError) as refused:
        install(places, sha)
    said = str(refused.value)
    assert "held.txt" in said and "a.txt: Permission denied" in said and f'git -C "{places.here}" restore .' in said


def test_what_somebody_saves_while_that_goes_wrong_is_not_lost(places: Places, monkeypatch: pytest.MonkeyPatch) -> None:
    sha, real = places.write("Say hello"), updates.run_git

    async def _run(folder: Path, args: list[str], **more: Any) -> tuple[int, str]:
        if args[0] == "merge":
            (places.here / "bridge.txt").write_text("mine\n", encoding="utf-8")
        return await real(folder, args, **more)

    monkeypatch.setattr(updates, "run_git", _run)
    with pytest.raises(UpdateError, match="bridge.txt"):
        install(places, sha)
    assert (places.here / "bridge.txt").read_text(encoding="utf-8") == "mine\n"


def test_only_the_version_that_was_shown_is_taken(places: Places) -> None:
    before = git(places.here, "rev-parse", "HEAD")
    shown = places.write("Say hello")
    places.write("Say good-bye")
    with pytest.raises(UpdateError, match="even newer"):
        install(places, shown)
    with pytest.raises(UpdateError, match="tests failed"):
        install(places, shown, Tests(False))
    assert git(places.here, "rev-parse", "HEAD") == before


def test_a_file_in_the_way_is_named(places: Places) -> None:
    before = git(places.here, "rev-parse", "HEAD")
    (places.desk / "notes.txt").write_text("theirs\n", encoding="utf-8")
    git(places.desk, "add", "notes.txt")
    sha = places.write("Bring notes along")
    (places.here / "notes.txt").write_text("mine\n", encoding="utf-8")
    with pytest.raises(UpdateError, match="notes.txt"):
        install(places, sha)
    assert git(places.here, "rev-parse", "HEAD") == before
    assert (places.here / "notes.txt").read_text(encoding="utf-8") == "mine\n"


# ---- handing over to the next Bridge ----


def test_the_next_bridge_is_asked_for(places: Places, uv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before, sha = git(places.here, "rev-parse", "HEAD"), places.write("Say hello")
    own, folder, started = install(places, sha), places.root / "update", []

    def _starts(argv: list[str], where: Path) -> None:
        started.append((argv, where, json.loads((folder / "next.json").read_text(encoding="utf-8"))))
        (folder / "next.json").unlink()  # as the small program does it

    monkeypatch.setattr(system, "start_after", _starts)
    own.hand_over(["--data-dir", "my data"], places.root / "update.log")
    [(argv, where, plan)] = started
    free = Path(getattr(sys, "_base_executable", sys.executable))
    assert where == folder and Path(argv[0]).parent == free.parent and argv[1:] == ["-I", str(folder / "after.py")]
    assert (folder / "after.py").read_text(encoding="utf-8") == Path(updates.__file__).with_name("after.py").read_text(encoding="utf-8")
    assert plan == {
        "pid": os.getpid(),
        "folder": str(places.here),
        "command": [os.environ["UV"], "run", "--project", str(places.here), "bridge", "--data-dir", "my data"],
        "log": str(places.root / "update.log"),
        "back": before,
        "version": sha,
        "git": updates.shutil.which("git"),
    }


def test_after_an_update_the_next_bridge_is_started_by_start(places: Places, uv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a window it is `bridge --start`, with one that was open just `bridge` (Task 4)."""
    from bridge import service

    taken: list[list[str]] = []

    def _starts(_argv: list[str], where: Path) -> None:
        taken.append(json.loads((where / "next.json").read_text(encoding="utf-8"))["command"])
        (where / "next.json").unlink()

    monkeypatch.setattr(system, "start_after", _starts)
    usual = system.data_dir()
    wanted = service.Wanted(usual, False, False, False, False, None)
    for window_open in (False, True):
        Updates(places.here, places.root / "update").hand_over(service._arguments_again(wanted, window_open), places.root / "update.log")
    bridge = [os.environ["UV"], "run", "--project", str(places.here), "bridge"]
    assert taken == [[*bridge, "--start"], bridge]


def test_the_windowless_uv_is_taken_where_there_is_one(places: Places, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("uv.exe", "uvw.exe"):
        (tmp_path / name).touch()
    monkeypatch.setenv("UV", str(tmp_path / "uv.exe"))
    taken: list[str] = []

    def _starts(_argv: list[str], where: Path) -> None:
        taken.extend(json.loads((where / "next.json").read_text(encoding="utf-8"))["command"])
        (where / "next.json").unlink()

    monkeypatch.setattr(system, "start_after", _starts)
    Updates(places.here, places.root / "update").hand_over([], places.root / "update.log")
    assert taken[0] == str(tmp_path / "uvw.exe")


def test_bridge_does_not_close_when_nobody_takes_over(places: Places, uv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system, "start_after", lambda _argv, _where: None)
    monkeypatch.setattr(updates, "TAKES_OVER_WITHIN_S", 0.3)
    own = Updates(places.here, places.root / "update")
    with pytest.raises(UpdateError, match="Quit Bridge and start it again"):
        own.hand_over([], places.root / "update.log")
    assert not (places.root / "update" / "next.json").exists()  # one that comes late finds nothing to do

    def _cannot(_argv: list[str], _where: Path) -> None:
        raise OSError("no explorer")

    monkeypatch.setattr(system, "start_after", _cannot)
    with pytest.raises(UpdateError, match="Quit Bridge and start it again.*no explorer"):
        own.hand_over([], places.root / "update.log")


# ---- what the page is told ----


class _Looks:
    """Stands in for `Updates`: each look gives the next of these, and the last one from then on."""

    def __init__(self, *states: State) -> None:
        self._states = list(states)
        self.looks = 0
        self.asked: list[str] = []
        self.goes_wrong = ""
        self.go_on = asyncio.Event()

    async def look(self) -> State:
        self.looks += 1
        return self._states.pop(0) if len(self._states) > 1 else self._states[0]

    async def install(self, sha: str) -> None:
        self.asked.append(sha)
        await self.go_on.wait()
        if self.goes_wrong:
            raise UpdateError(self.goes_wrong)


NOTHING, READY = State("none", "This is the newest version."), State("ready", "A newer Bridge is ready.", "abc", ("Say hello",))


def _offer(own: _Looks, body: Callable[..., Awaitable[None]], *, wanted: bool = True) -> None:
    """Runs `body(offer, told, switch)`; `told` gets the kind of every state the page is told, `switch["on"]` is the setting."""

    async def run() -> None:
        told: list[str | None] = []
        switch = {"on": wanted}

        async def changed() -> None:
            told.append(offer.state.kind if offer.state else None)

        offer = Offer(own, lambda: switch["on"], changed)
        running = asyncio.create_task(offer.run())
        try:
            async with asyncio.timeout(10):
                await body(offer, told, switch)
        finally:
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)

    asyncio.run(run())


async def _until(test: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not test():
            await asyncio.sleep(0.005)


def test_nobody_looks_until_the_operator_wants_it() -> None:
    own = _Looks(READY)

    async def body(offer: Offer, told: list[str | None], switch: dict[str, bool]) -> None:
        await asyncio.sleep(0.05)
        assert (own.looks, offer.state, told) == (0, None, [])
        switch["on"] = True
        offer.look_now()
        await _until(lambda: told == ["ready"])
        assert offer.state == READY
        switch["on"] = False
        offer.look_now()
        await _until(lambda: told == ["ready", None])
        assert own.looks == 1

    _offer(own, body, wanted=False)


def test_it_looks_again_after_hours_and_sooner_when_that_told_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[float] = []
    real = asyncio.wait_for

    async def _wait_for(what: Any, seconds: float) -> Any:
        waits.append(seconds)
        return await real(what, 0.01)

    monkeypatch.setattr(updates.asyncio, "wait_for", _wait_for)
    own = _Looks(NOTHING, State("unknown", "Could not look."), State("testing", "Not yet."), READY)

    async def body(offer: Offer, told: list[str | None], _switch: dict[str, bool]) -> None:
        await _until(lambda: own.looks >= 5)
        assert told[:4] == ["none", "unknown", "testing", "ready"]
        assert waits[:4] == [6 * 3600, 900, 900, 6 * 3600]

    _offer(own, body)


def test_what_has_gone_wrong_and_what_is_done(monkeypatch: pytest.MonkeyPatch) -> None:
    own = _Looks(READY)

    async def body(offer: Offer, told: list[str | None], _switch: dict[str, bool]) -> None:
        await _until(lambda: told == ["ready"])
        own.goes_wrong = "Its packages are not to be had."
        offer.take("abc")
        offer.take("abc")  # another window, or a second click
        await _until(lambda: offer.state.kind == "installing")
        assert offer.state.titles == READY.titles
        offer.look_now()  # that would only say what is known
        await asyncio.sleep(0.05)
        assert own.looks == 1
        own.go_on.set()
        await _until(lambda: offer.state.kind == "failed")
        assert (offer.state.said, offer.state.sha, offer.state.titles) == ("Its packages are not to be had.", "abc", READY.titles)
        assert own.asked == ["abc"]
        own.goes_wrong = ""
        offer.take("abc")
        await _until(lambda: offer.state.kind == "installed")
        assert "next start" in offer.state.said
        offer.look_now()  # the checkout has the newest version now, and still an older one runs
        await asyncio.sleep(0.05)
        assert own.looks == 1 and offer.state.kind == "installed"
        assert told == ["ready", "installing", "failed", "installing", "installed"]

    _offer(own, body)


def test_a_look_that_ends_during_the_update_says_nothing() -> None:
    class _Slow(_Looks):
        async def look(self) -> State:
            state = await super().look()
            if self.looks > 1:
                await self.looked.wait()
            return state

    own = _Slow(READY)

    async def body(offer: Offer, told: list[str | None], _switch: dict[str, bool]) -> None:
        own.looked = asyncio.Event()
        await _until(lambda: told == ["ready"])
        offer.look_now()
        await _until(lambda: own.looks == 2)
        offer.take("abc")
        await _until(lambda: offer.state.kind == "installing")
        own.looked.set()
        await asyncio.sleep(0.05)
        assert offer.state.kind == "installing" and told == ["ready", "installing"]

    _offer(own, body)


def test_a_mistake_of_ours_leaves_no_bar_that_hangs() -> None:
    class _Broken(_Looks):
        async def install(self, sha: str) -> None:
            raise RuntimeError("a mistake of ours")

    async def body(offer: Offer, told: list[str | None], _switch: dict[str, bool]) -> None:
        await _until(lambda: told == ["ready"])
        offer.take("abc")
        await _until(lambda: offer.state.kind == "failed")
        assert "a mistake of ours" in offer.state.said

    _offer(_Broken(READY), body)


# ---- GitHub ----


@pytest.mark.parametrize(
    ("url", "slug"),
    [
        ("https://github.com/a/b", "a/b"),
        ("https://github.com/a/b.git", "a/b"),
        ("https://github.com/a/b.git/", "a/b"),
        ("https://somebody@github.com/a/b.c.git", "a/b.c"),
        ("git@github.com:a/b.git", "a/b"),
        ("ssh://git@github.com/a/b", "a/b"),
        ("https://github.com/a", None),
        ("https://github.com/a/b/c", None),
        ("https://github.com.example.com/a/b", None),
        ("https://example.com/github.com/a/b", None),
        ("https://github.com/a/..", None),
        ("git@gitlab.com:a/b.git", None),
        ("/srv/github.com/a/b.git", None),
        (r"C:\dev\bridge", None),
        ("", None),
    ],
)
def test_the_name_on_github(url: str, slug: str | None) -> None:
    assert slug_of(url) == slug


def _run(name: str, conclusion: str | None = "success", status: str = "completed") -> dict[str, Any]:
    return {"name": name, "status": status, "conclusion": conclusion}


def _ask(answer: Callable[[web.Request], Awaitable[web.StreamResponse]]) -> bool | None:
    async def run() -> bool | None:
        app = web.Application()
        app.router.add_get("/repos/a/b/commits/{sha}/check-runs", answer)
        async with TestServer(app) as server:
            return await passed_on_github("a/b", "abc", api=str(server.make_url("")).rstrip("/"))

    return asyncio.run(run())


@pytest.mark.parametrize(
    ("runs", "passed"),
    [
        ([_run("windows"), _run("linux")], True),
        ([_run("windows"), _run("linux"), _run("something else", "failure")], True),
        ([_run("windows"), _run("linux", "failure")], False),
        ([_run("windows", "cancelled"), _run("linux")], False),
        ([_run("windows", "timed_out"), _run("linux", None, "in_progress")], False),
        ([_run("windows"), _run("linux", None, "in_progress")], None),
        ([_run("windows", None, "queued"), _run("linux", None, "queued")], None),
        ([_run("windows")], None),
        ([], None),
        # The same version is tested once more when it reaches another branch, or because somebody asked for it.
        ([_run("windows"), _run("linux"), _run("windows", None, "in_progress"), _run("linux", None, "queued")], True),
        ([_run("windows", "failure"), _run("linux"), _run("windows")], True),
        ([_run("windows", "failure"), _run("linux"), _run("windows", None, "in_progress")], None),
    ],
)
def test_the_tests_on_github(runs: list[dict[str, Any]], passed: bool | None) -> None:
    asked: list[web.Request] = []

    async def answer(request: web.Request) -> web.Response:
        asked.append(request)
        return web.json_response({"total_count": len(runs), "check_runs": runs})

    assert _ask(answer) is passed
    assert asked[0].match_info["sha"] == "abc"
    assert asked[0].headers["User-Agent"] == "bridge"
    assert "Authorization" not in asked[0].headers


@pytest.mark.parametrize(
    "answer",
    [
        web.Response(status=404, text="{}"),
        web.Response(status=403, text='{"message": "API rate limit exceeded"}'),
        web.Response(text="<html>Sign in to the hotel's network</html>", content_type="text/html"),
        web.Response(text="[]", content_type="application/json"),
        web.Response(text='{"check_runs": [1, null, {"name": "windows"}]}', content_type="application/json"),
        web.Response(text='{"check_runs": 7}', content_type="application/json"),
    ],
    ids=["unknown there", "asked too often", "a page", "a list", "rubbish in it", "no list"],
)
def test_an_answer_that_says_nothing(answer: web.Response) -> None:
    """That is not "not passed yet": somebody would wait for ever for tests that have long passed."""

    async def _say(_request: web.Request) -> web.Response:
        return answer

    with pytest.raises(updates._CannotTell, match=f"GitHub.*{answer.status if answer.status != 200 else 'understand'}"):
        _ask(_say)


def test_nobody_answers_for_github(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(updates._CannotTell, match="GitHub gave no answer"):
        asyncio.run(passed_on_github("a/b", "abc", api="http://127.0.0.1:9"))
    monkeypatch.setattr(updates, "_TIMEOUT", 0.3)

    async def _never(_request: web.Request) -> web.Response:
        await asyncio.sleep(3)
        return web.Response()

    with pytest.raises(updates._CannotTell, match="GitHub gave no answer"):
        _ask(_never)


def test_when_github_cannot_be_asked_that_is_what_is_said(places: Places) -> None:
    async def _asks(slug: str, sha: str) -> bool | None:
        return await passed_on_github(slug, sha, api="http://127.0.0.1:9")

    sha = places.write("Say hello")
    own = Updates(places.here, places.root / "update", _asks)
    state = asyncio.run(own.look())
    assert state.kind == "unknown" and "there is one, but GitHub gave no answer" in state.said
    with pytest.raises(UpdateError, match="GitHub gave no answer"):
        asyncio.run(own.install(sha))


def test_the_jobs_are_those_of_the_workflow() -> None:
    text = (REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    jobs = re.findall(r"^  ([\w-]+):\s*$", text[text.index("\njobs:") :], re.M)
    assert sorted(jobs) == sorted(updates.JOBS)
    assert not re.search(r"^    name:", text, re.M)  # it would be the job's name in GitHub's answer
