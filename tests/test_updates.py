"""Tests for looking for a newer Bridge (ON-044). Git is real, in temp folders. Nobody is asked: GitHub is a small server
of the test's own."""
from __future__ import annotations

import asyncio
import re
import subprocess
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from bridge import updates
from bridge.updates import State, Updates, passed_on_github, slug_of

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
    return asyncio.run(Updates(folder, tests or Tests()).look())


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
            state = await Updates(places.here, Tests()).look()
            assert state.kind == "unknown" and "no answer" in state.said
            assert time.monotonic() - started < 15
            await asyncio.wait_for(silent.hung_up.wait(), 10)  # git's own helpers are gone too

    asyncio.run(run())


def test_nothing_of_git_stays_when_bridge_closes(places: Places) -> None:
    async def run() -> None:
        async with _Silent() as silent:
            git(places.here, "remote", "set-url", "origin", silent.address)
            looking = asyncio.create_task(Updates(places.here, Tests()).look())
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
        both = Updates(places.here, Tests())
        return await asyncio.gather(both.look(), both.look(), both.look())

    assert [(state.kind, state.sha) for state in asyncio.run(run())] == [("ready", sha)] * 3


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
    async def _say(_request: web.Request) -> web.Response:
        return answer

    assert _ask(_say) is None


def test_nobody_answers_for_github(monkeypatch: pytest.MonkeyPatch) -> None:
    assert asyncio.run(passed_on_github("a/b", "abc", api="http://127.0.0.1:9")) is None
    monkeypatch.setattr(updates, "_TIMEOUT", 0.3)

    async def _never(_request: web.Request) -> web.Response:
        await asyncio.sleep(3)
        return web.Response()

    assert _ask(_never) is None


def test_the_jobs_are_those_of_the_workflow() -> None:
    text = (REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    jobs = re.findall(r"^  ([\w-]+):\s*$", text[text.index("\njobs:") :], re.M)
    assert sorted(jobs) == sorted(updates.JOBS)
    assert not re.search(r"^    name:", text, re.M)  # it would be the job's name in GitHub's answer
