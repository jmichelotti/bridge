"""Is there a newer Bridge, and may this copy take it? (ON-044)

Bridge runs from a git checkout, so a newer version is a newer commit on `main` of its `origin`. It is offered only when its
tests passed on both systems, and only to a checkout that nobody works in. Looking changes nothing in the checkout but
what git knows about `origin`.

To take it, the checkout is moved, and a small program outside Bridge (`after.py`) opens the next Bridge once this one has
ended: `uv run` brings the packages up to date on the way. What can fail is tried first. Until everything is there, nothing
moves.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import aiohttp

from bridge import programs, system
from bridge.gitinfo import run_git

logger = logging.getLogger(__name__)

LOOKS_EVERY_S = 6 * 3600.0
LOOKS_AGAIN_S = 900.0  # after a look that told nothing: no network, or its tests were still running
PATIENCE_S = 60.0  # for one answer of git's
PACKAGES_WITHIN_S = 1200.0  # Qt alone is some hundred megabytes
TAKES_OVER_WITHIN_S = 20.0  # the small program that opens the next Bridge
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
_AFTER = Path(__file__).with_name("after.py").read_text(encoding="utf-8")  # this version's, whatever the checkout has later
_PACKAGES = ("pyproject.toml", "uv.lock")  # they say which there are
_ON_GITHUB = re.compile(r"(?:https://(?:[^/@]+@)?github\.com/|ssh://git@github\.com/|git@github\.com:)([\w.-]+/[\w.-]+?)(?:\.git)?/?")


@dataclass(frozen=True)
class State:
    kind: str  # "none", "ready", "testing", "failed_tests", "blocked" or "unknown"; from an `Offer` also "installing", "installed" or "failed"
    said: str
    sha: str = ""  # the version that is ready
    titles: tuple[str, ...] = ()  # what it brings, newest first
    at: float = 0.0


class UpdateError(Exception):
    """Why the newer version is not running, in words for the operator."""


class _CannotTell(Exception):
    """Why nobody can say whether there is a newer version."""


# ---- GitHub ----


def slug_of(url: str) -> str | None:
    """`owner/name` of a repository on GitHub; None for any other address."""
    found = _ON_GITHUB.fullmatch(url)
    return found[1] if found and found[1].split("/")[1] not in (".", "..") else None


async def passed_on_github(slug: str, sha: str, *, api: str = "https://api.github.com") -> bool | None:
    """Whether the tests of this version passed on both systems. None: they are not finished. Raises `_CannotTell` when GitHub
    does not say."""
    url, headers = f"{api}/repos/{slug}/commits/{sha}/check-runs?per_page=100", {"Accept": "application/vnd.github+json", "User-Agent": "bridge"}
    try:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=_TIMEOUT)) as http,
            http.get(url, headers=headers) as reply,
        ):
            if reply.status != 200:
                raise _CannotTell(f"there is one, but GitHub does not say whether its tests passed (it answered {reply.status})")
            runs = json.loads(await reply.text())["check_runs"]
        went = [_went([run for run in runs if run["name"] == job]) for job in JOBS]
    except (aiohttp.ClientError, TimeoutError):
        raise _CannotTell("there is one, but GitHub gave no answer whether its tests passed") from None
    except (ValueError, KeyError, TypeError):
        raise _CannotTell("there is one, but GitHub's answer about its tests is not one that Bridge understands") from None
    return False if False in went else None if None in went else True


def _went(runs: list[dict[str, Any]]) -> bool | None:
    """How one job went. The same version can be tested more than once; that it passed once is enough."""
    if any(run["conclusion"] == "success" for run in runs):
        return True
    return False if runs and all(run["status"] == "completed" for run in runs) else None


# ---- this checkout ----


class Updates:
    """`repo` is the checkout Bridge runs from, `folder` one of Bridge's own, for what an update needs on its way."""

    def __init__(self, repo: Path, folder: Path, tests: Callable[[str, str], Awaitable[bool | None]] = passed_on_github) -> None:
        self._repo, self._folder, self._tests = Path(repo), Path(folder), tests
        self._one_at_a_time = asyncio.Lock()  # git locks what it writes
        self.came_from = self.went_to = ""  # the version that was here before `install`, and the one it has put in place

    async def look(self) -> State:
        async with self._one_at_a_time:
            try:
                state = await self._look()
            except _CannotTell as why:
                state = State("unknown", f"Could not look for a newer Bridge: {why}.")
            return replace(state, at=time.time())

    async def install(self, sha: str) -> None:
        """Move the checkout to a version that `look` has shown as ready. After an `UpdateError` it is where it was."""
        async with self._one_at_a_time:
            try:
                state = await self._look()
                if state.kind != "ready":
                    raise UpdateError(state.said)
                if state.sha != sha:
                    raise UpdateError("Meanwhile there is an even newer Bridge. Have a look at that one first.")
                if await self._git("diff", "--name-only", "HEAD", sha, "--", *_PACKAGES):
                    await self._fetch_packages(sha)
                in_the_way = await self._in_the_way()  # somebody may have begun to work here since the first look: minutes can have passed
                if in_the_way:
                    raise UpdateError(f"The newer Bridge was not installed, and this copy is left alone: {in_the_way}.")
                await self._move_to(sha)
            except _CannotTell as why:
                raise UpdateError(f"The newer Bridge could not be installed: {why}.") from None

    async def _move_to(self, sha: str) -> None:
        """git replaces one file after the other, and stops half-way at one that somebody has open. What it has replaced by then
        goes back, for half of a newer Bridge may not start. Whatever else is in a file is somebody's work, and stays."""
        before = await self._git("rev-parse", "HEAD")
        added = [name for name in await self._names("--diff-filter=A", before, sha) if not os.path.lexists(self._repo / name)]
        code, said = await run_git(self._repo, ["merge", "--quiet", "--ff-only", sha], timeout=PACKAGES_WITHIN_S, env=_ALONE)
        if code == 0:
            self.came_from, self.went_to = before, sha
            return
        others = set(await self._names(sha))  # what is here now and says something else than the newer version
        replaced = [name for name in await self._names("--diff-filter=a", before, sha) if name not in others]
        done = await programs.run(["git", "-C", str(self._repo), "checkout-index", "--force", "-z", "--stdin"], PACKAGES_WITHIN_S, given="\0".join(replaced))
        for name in added:
            with contextlib.suppress(OSError):
                (self._repo / name).unlink()
        why = " ".join(said.partition("Please ")[0].split()).removeprefix("error: ") or "git did not answer"
        if done.code != 0:
            why += f'. Not everything could be put back ({_complaint(done.complained)}). This does it, in a terminal: git -C "{self._repo}" restore .'
        raise UpdateError(f"The newer Bridge could not be installed: {why}")

    async def _names(self, *between: str) -> list[str]:
        """The files that differ. A file that was only given another name is one that is gone and one that is new."""
        return [name for name in (await self._git("diff", "--name-only", "--no-renames", "-z", *between)).split("\0") if name]

    async def _fetch_packages(self, sha: str) -> None:
        """Have uv get what the newer version needs into its own store, with the version's files in a folder of their own. The
        next Bridge finds everything there, also without a network, and what is missing shows now."""
        self._folder.mkdir(parents=True, exist_ok=True)
        for left in self._folder.glob("next-*"):
            await asyncio.to_thread(shutil.rmtree, left, ignore_errors=True)
        # Windows does not delete a library that this Bridge has loaded, by whatever name. `after.py` does it then.
        with tempfile.TemporaryDirectory(prefix="next-", dir=self._folder, ignore_cleanup_errors=True) as folder:
            packed, project = Path(folder) / "bridge.zip", Path(folder) / "bridge"
            await self._git("archive", "--format=zip", f"--output={packed}", sha)
            await asyncio.to_thread(_unpack, packed, project)
            env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(project / ".venv")}
            env.pop("VIRTUAL_ENV", None)
            argv = [str(_uv()), "sync", "--project", str(project), "--frozen", "--no-progress", "--python", str(_free_python())]
            code, said = await _run_with_all(argv, PACKAGES_WITHIN_S, env)
            if code != 0:
                raise _CannotTell(f"its packages are not to be had ({_complaint(said)})")

    def hand_over(self, args: list[str], log: Path) -> None:
        """Start the small program that opens the next Bridge with these arguments. When this returns, the program is there and
        waits for this Bridge to end. It takes a moment, so this is called from a thread."""
        note = self._folder / "next.json"
        try:
            uv = _uv()
            windowless = uv.with_name("uvw" + uv.suffix)  # Windows has one
            plan = {
                "pid": os.getpid(),
                "folder": str(self._repo),
                "command": [str(windowless if windowless.is_file() else uv), "run", "--project", str(self._repo), "bridge", *args],
                "log": str(log),
                "back": self.came_from,
                "version": self.went_to,
                "git": shutil.which("git"),
            }
            self._folder.mkdir(parents=True, exist_ok=True)
            program = self._folder / "after.py"
            program.write_text(_AFTER, encoding="utf-8", newline="\n")
            note.write_text(json.dumps(plan), encoding="utf-8")
            system.start_after([str(_free_python(windowless=True)), "-I", str(program)], self._folder)
        except (OSError, RuntimeError, _CannotTell) as why:
            note.unlink(missing_ok=True)
            raise UpdateError(f"The newest version is in place. Close Bridge and open it again: it cannot do that by itself here ({why}).") from None
        until = time.monotonic() + TAKES_OVER_WITHIN_S
        while note.exists():
            if time.monotonic() > until:
                try:
                    note.unlink()  # one that comes late finds nothing to do
                except FileNotFoundError:
                    return
                raise UpdateError("The newest version is in place. Close Bridge and open it again: the program that does it did not start.")
            time.sleep(0.05)

    async def _look(self) -> State:
        address = await self._origin()
        await self._fetch()
        if await self._git("rev-list", "--count", f"HEAD..{_NEWEST}") == "0":
            return State("none", "This is the newest version.")
        in_the_way = await self._in_the_way()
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

    async def _in_the_way(self) -> str:
        """Why the checkout is not moved; empty when nobody works in it."""
        code, branch = await self._run("symbolic-ref", "--quiet", "--short", "HEAD")
        reasons = []
        if code != 0:
            reasons.append("it is on no branch")
        elif branch != "main":
            reasons.append(f"it is on the branch {branch}, not on main")
        if await self._git("status", "--porcelain", "--untracked-files=no"):
            reasons.append("files in it were changed")
        if await self._git("rev-list", "--count", f"{_NEWEST}..HEAD") != "0":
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
        """Ask `origin` for its newest `main`."""
        what = ["--quiet", "--no-tags", "--no-write-fetch-head", "--no-auto-maintenance", "origin", f"+refs/heads/main:{_NEWEST}"]
        code, said = await _run_with_all(["git", "-C", str(self._repo), "fetch", *what], PATIENCE_S, {**os.environ, **_ALONE})
        if code != 0:
            raise _CannotTell(_complaint(said))


# ---- what the page is told ----


class Offer:
    """What is known about a newer Bridge, for the page: it looks now and then, and takes a version when the operator says so.
    ``wanted`` tells whether the operator wants to know at all, and ``changed`` is called when there is something new to show."""

    def __init__(self, updates: Updates, wanted: Callable[[], bool], changed: Callable[[], Awaitable[None]]) -> None:
        self.state: State | None = None  # None: nobody has looked
        self._updates, self._wanted, self._changed = updates, wanted, changed
        self._now = asyncio.Event()
        self._installing: asyncio.Task[None] | None = None

    def look_now(self) -> None:
        self._now.set()

    async def run(self) -> None:
        try:
            while True:
                self._now.clear()
                try:
                    await self._look()
                except Exception:
                    logger.exception("Looking for a newer Bridge failed")
                told_nothing = self.state is not None and self.state.kind in ("unknown", "testing")
                try:
                    await asyncio.wait_for(self._now.wait(), LOOKS_AGAIN_S if told_nothing else LOOKS_EVERY_S)
                except TimeoutError:
                    pass
        finally:
            if self._installing is not None:
                self._installing.cancel()
                await asyncio.gather(self._installing, return_exceptions=True)

    def _is_taken(self) -> bool:
        """From then on a look would only find the version that is already in place, and not the one that runs."""
        return self.state is not None and self.state.kind in ("installing", "installed")

    async def _look(self) -> None:
        if self._is_taken():
            return
        state = await self._updates.look() if self._wanted() else None
        if self._is_taken():
            return
        state = state if self._wanted() else None  # it may have been switched off meanwhile
        if state is not None or self.state is not None:
            self.state = state
            await self._changed()

    def take(self, sha: str) -> None:
        """Install the version that is on offer, in the background: its packages can take minutes, and the page goes on."""
        ready = self.state
        if ready is None or ready.sha != sha:
            raise UpdateError("This version is not on offer any more.")
        if not self._is_taken():
            self.state = replace(ready, kind="installing", said="Getting the newer Bridge. That can take some minutes.")
            self._installing = asyncio.create_task(self._install(ready))

    async def _install(self, ready: State) -> None:
        await self._changed()
        try:
            await self._updates.install(ready.sha)
        except UpdateError as exc:
            self.state = replace(ready, kind="failed", said=str(exc))
        except Exception as exc:
            logger.exception("Installing a newer Bridge failed")
            self.state = replace(ready, kind="failed", said=f"The newer Bridge could not be installed: {exc}")
        else:
            self.state = State("installed", "The newer Bridge is in place. It runs from the next start on.", at=time.time())
        await self._changed()


# ---- other programs ----


async def _run_with_all(argv: list[str], patience: float, env: Mapping[str, str]) -> tuple[int, str]:
    """A program's exit code and what it complained about."""
    try:
        done = await programs.run(argv, patience, env=env)
    except TimeoutError:
        raise _CannotTell(f"no answer within {patience:.0f} seconds") from None
    except OSError as exc:
        raise _CannotTell(f"{argv[0]} could not be started: {exc.strerror or exc}") from None
    return done.code, done.complained


def find_uv() -> Path | None:
    """The uv that runs Bridge. It says so itself to what it starts."""
    found = os.environ.get("UV") or shutil.which("uv")
    return Path(found) if found else None


def _uv() -> Path:
    found = find_uv()
    if found is None:
        raise _CannotTell("uv was not found")
    return found


def _free_python(windowless: bool = False) -> Path:
    """The Python that Bridge's own was made from. An update leaves it alone."""
    free = Path(getattr(sys, "_base_executable", None) or sys.executable)
    without = free.with_name("pythonw" + free.suffix)  # Windows has one
    return without if windowless and without.is_file() else free


def _unpack(packed: Path, folder: Path) -> None:
    with zipfile.ZipFile(packed) as files:
        files.extractall(folder)


def _complaint(said: str) -> str:
    """What git says first; the rest is advice."""
    lines = [line.strip() for line in said.splitlines() if line.strip() and not line.startswith(("warning:", "hint:", "remote:"))]
    return re.sub(r"^(fatal|error|ssh): ", "", lines[0]).rstrip(".") if lines else "git did not answer"
