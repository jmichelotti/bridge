"""Is there a newer Bridge, and may this copy take it? (ON-044)

Bridge runs from a git checkout, so a newer version is a newer commit on `main` of its `origin`. It is offered only when its
tests passed on both systems, and only to a checkout that nobody works in. Looking changes nothing in the checkout but
what git knows about `origin`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import aiohttp

from bridge import system
from bridge.gitinfo import run_git

PATIENCE_S = 60.0  # for one answer of git's
JOBS = ("windows", "linux")  # in .github/workflows/tests.yml
_TIMEOUT = 15.0  # for GitHub
_TITLES = 20
_NEWEST = "refs/remotes/origin/main"
_ALONE = {  # git asks nobody anything, and writes nothing down on the way
    "GIT_TERMINAL_PROMPT": "0",
    "GCM_INTERACTIVE": "never",
    "SSH_ASKPASS_REQUIRE": "never",
    "GIT_OPTIONAL_LOCKS": "0",
}
_ON_GITHUB = re.compile(r"(?:https://(?:[^/@]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?")


@dataclass(frozen=True)
class State:
    kind: str  # "none", "ready", "testing", "failed_tests", "blocked" or "unknown"
    said: str
    sha: str = ""  # the version that is ready
    titles: tuple[str, ...] = ()  # what it brings, newest first
    at: float = 0.0


class _CannotTell(Exception):
    """Why nobody can say whether there is a newer version."""


# ---- GitHub ----


def slug_of(url: str) -> str | None:
    """`owner/name` of a repository on GitHub; None for any other address."""
    found = _ON_GITHUB.fullmatch(url)
    return found[1] if found and found[1].split("/")[1] not in (".", "..") else None


async def passed_on_github(slug: str, sha: str, *, api: str = "https://api.github.com") -> bool | None:
    """Whether the tests of this version passed on both systems. None: they are not finished, or nobody can tell."""
    url, headers = f"{api}/repos/{slug}/commits/{sha}/check-runs?per_page=100", {"Accept": "application/vnd.github+json", "User-Agent": "bridge"}
    try:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_TIMEOUT)) as http,
            http.get(url, headers=headers) as reply,
        ):
            if reply.status != 200:
                return None
            runs = json.loads(await reply.text())["check_runs"]
        went = [_went([run for run in runs if run["name"] == job]) for job in JOBS]
    except (aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError):
        return None
    return False if False in went else None if None in went else True


def _went(runs: list[dict[str, Any]]) -> bool | None:
    """How one job went. The same version can be tested more than once; that it passed once is enough."""
    if any(run["conclusion"] == "success" for run in runs):
        return True
    return False if runs and all(run["status"] == "completed" for run in runs) else None


# ---- this checkout ----


class Updates:
    def __init__(self, repo: Path, tests: Callable[[str, str], Awaitable[bool | None]] = passed_on_github) -> None:
        self._repo, self._tests = Path(repo), tests
        self._one_at_a_time = asyncio.Lock()  # git locks what it writes

    async def look(self) -> State:
        async with self._one_at_a_time:
            try:
                state = await self._look()
            except _CannotTell as why:
                state = State("unknown", f"Could not look for a newer Bridge: {why}.")
            return replace(state, at=time.time())

    async def _look(self) -> State:
        address = await self._origin()
        await self._fetch()
        ahead, behind = (await self._git("rev-list", "--left-right", "--count", f"HEAD...{_NEWEST}")).split()
        if behind == "0":
            return State("none", "This is the newest version.")
        in_the_way = await self._in_the_way(own_commits=ahead != "0")
        if in_the_way:
            return State("blocked", f"There is a newer Bridge, but this copy is left alone: {in_the_way}.")
        slug = slug_of(address)
        if slug is None:
            raise _CannotTell("there is one, but its origin is not on GitHub, so nobody can say whether its tests passed")
        sha = await self._git("rev-parse", _NEWEST)
        passed = await self._tests(slug, sha)
        if passed is None:
            return State("testing", "There is a newer Bridge. Its tests on GitHub have not passed yet.")
        if not passed:
            return State("failed_tests", "There is a newer Bridge, but its tests failed, so it is not offered.")
        titles = (await self._git("log", "--format=%s", f"--max-count={_TITLES}", f"HEAD..{_NEWEST}")).splitlines()
        return State("ready", "A newer Bridge is ready.", sha, tuple(titles))

    async def _origin(self) -> str:
        if shutil.which("git") is None:
            raise _CannotTell("git is not installed")
        code, below = await self._run("rev-parse", "--show-prefix") if self._repo.is_dir() else (1, "not a git repository")
        if code != 0 and "not a git repository" not in below:
            raise _CannotTell(_complaint(below))
        if code != 0 or below:
            raise _CannotTell("this copy of Bridge is not a git checkout")
        code, address = await self._run("config", "--get", "remote.origin.url")
        if code != 0 or not address:
            raise _CannotTell("this checkout has no origin")
        return address

    async def _in_the_way(self, *, own_commits: bool) -> str:
        """Why the checkout is not moved; empty when nobody works in it."""
        code, branch = await self._run("symbolic-ref", "--quiet", "--short", "HEAD")
        reasons = []
        if code != 0:
            reasons.append("it is on no branch")
        elif branch != "main":
            reasons.append(f"it is on the branch {branch}, not on main")
        if await self._git("status", "--porcelain", "--untracked-files=no"):
            reasons.append("files in it were changed")
        if own_commits:
            reasons.append("it has commits of its own")
        return " and ".join(filter(None, [", ".join(reasons[:-1]), *reasons[-1:]]))

    async def _run(self, *args: str) -> tuple[int, str]:
        return await run_git(self._repo, list(args), timeout=PATIENCE_S, env=_ALONE)

    async def _git(self, *args: str) -> str:
        code, out = await self._run(*args)
        if code != 0:
            raise _CannotTell(_complaint(out))
        return out

    async def _fetch(self) -> None:
        """Ask `origin` for its newest `main`. The asking is done by programs that git starts, so all of them are ended when
        it takes too long or Bridge closes: a program that waits for the network would keep Bridge from ending."""
        argv = ["git", "-C", str(self._repo), "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-auto-maintenance", "origin", f"+refs/heads/main:{_NEWEST}"]
        given_up = threading.Event()
        started: list[subprocess.Popen[bytes]] = []

        def _ask() -> tuple[int, str]:
            if given_up.is_set():
                return -1, ""
            how: dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}  # to be ended together
            nothing = subprocess.DEVNULL
            with subprocess.Popen(argv, stdin=nothing, stdout=nothing, stderr=subprocess.PIPE, env={**os.environ, **_ALONE}, **how) as proc:
                started.append(proc)
                said = proc.communicate()[1]
            return proc.returncode, said.decode("utf-8", errors="replace").strip()

        asking = asyncio.ensure_future(asyncio.to_thread(_ask))
        try:
            code, said = await asyncio.wait_for(asyncio.shield(asking), PATIENCE_S)
        except TimeoutError:
            raise _CannotTell(f"no answer within {PATIENCE_S:.0f} seconds") from None
        except OSError as exc:
            raise _CannotTell(str(exc)) from None
        finally:
            given_up.set()
            while not asking.done():
                for proc in started:
                    await system.kill_tree(proc.pid)
                await asyncio.wait([asking], timeout=0.5)  # or it was just about to start
        if code != 0:
            raise _CannotTell(_complaint(said))


def _complaint(said: str) -> str:
    """What git says first; the rest is advice."""
    lines = [line.strip() for line in said.splitlines() if line.strip() and not line.startswith(("warning:", "hint:", "remote:"))]
    return re.sub(r"^(fatal|error|ssh): ", "", lines[0]).rstrip(".") if lines else "git did not answer"
