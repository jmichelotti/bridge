"""What changed in a repository between two moments (ON-039).

Git itself writes down how the files are, as a tree, but into an index and an object store of Bridge's own. Nothing under the
operator's `.git` is touched, and nothing that the repository has configured is started for it, such as Git LFS, which would
write there.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import stat
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bridge.gitinfo import run_git

MAX_FILE = 5 * 1024 * 1024
SECONDS = 20.0  # for one look

_NO_REPOSITORY = "this folder is no git repository"
_TOO_LONG = "it took longer than 20 s"

# `.env` files, as git's own patterns.
NO_ENV = [f":(exclude,glob,icase)**/{name}" for name in (".env", ".env.*", "*.env", "*.env.*")]

_TEST = re.compile(r"(?:^|/)(?:tests?|__tests__|e2e)/|(?:^|/)(?:test_[^/]*|conftest)\.py$|_test\.[^/.]+$|\.(?:test|spec)\.[^/.]+$")
_PROGRAMS = r"^filter\..*\.(clean|smudge|process|required)$"  # settings that make git start a program for a file
_MISSED = re.compile(r"unable to index file '([^\n]+)'")


@dataclass(frozen=True)
class Changes:
    files: tuple[tuple[str, int, int], ...]  # path from the top of the repository, lines added, lines removed (0, 0 for a binary file)
    code: str  # the patch without the test files
    tests: str  # the patch of the test files
    left_out: tuple[str, ...]  # files that changed and are not recorded, because they are above MAX_FILE or could not be read


class NotRecorded(Exception):
    """The text says why."""


@dataclass
class _Look:
    tree: str
    large: dict[str, tuple[int, int]]  # a file above MAX_FILE -> its size and time, which show whether it changed
    missed: set[str] = field(default_factory=set)


def is_test(path: str) -> bool:
    return _TEST.search(path.lower()) is not None


def repository(folder: Path) -> Path:
    """The top of the repository this folder is in, or else the folder."""
    for place in (folder, *folder.parents):
        git = place / ".git"
        if git.is_file() or (git / "HEAD").is_file():
            return place
    return folder


def delete_store(store: Path) -> None:
    """Delete a store, or a folder full of them. Git writes its objects read-only, and Windows does not delete such a file by itself."""

    def _again(remove: Callable[[str], Any], path: str, _exc: BaseException) -> None:
        with suppress(OSError):
            os.chmod(path, stat.S_IWRITE)
            remove(path)

    shutil.rmtree(store, onexc=_again)


class FolderShots:
    """Looks at the whole repository, also from a subfolder. ``store`` is a folder of Bridge's own; the caller deletes it with `delete_store`."""

    def __init__(self, folder: Path, store: Path) -> None:
        self._top = repository(Path(folder))
        self._store = Path(store)
        self._env: dict[str, str] = {}
        self._looks: list[_Look] = []

    async def take(self) -> str:
        """Write down how the files are now. The answer is a tree. Raises NotRecorded."""
        until = time.monotonic() + SECONDS
        if "GIT_INDEX_FILE" not in self._env:
            await self._prepare(until)
        listed = await self._git(["ls-files", "-z", "--others", "--modified", "--exclude-standard"], until)
        names = [name for name in dict.fromkeys(listed.split("\0")) if name]
        large, examples = await asyncio.to_thread(self._look_at, names)
        # A repository inside this one, which git lists as a folder, is left alone.
        leave = [*large, *(name.rstrip("/") for name in names if name.endswith("/"))]
        missed = await self._add([".", *NO_ENV, *(f":(exclude,literal){name}" for name in leave)], until)
        if examples:
            missed |= await self._add([f":(literal){name}" for name in examples], until)
        look = _Look(await self._git(["write-tree"], until), large, missed)
        self._looks.append(look)
        return look.tree

    async def changes(self, before: str, after: str) -> Changes:
        """What lies between two trees that `take` gave. Raises NotRecorded."""
        until = time.monotonic() + SECONDS
        show = ["diff-tree", "-r", "--no-ext-diff", "--no-textconv", "--no-color", "--no-renames", "--submodule=short"]
        numbers = await self._git([*show, "--numstat", "-z", before, after], until)
        files = tuple(
            (name, int(added) if added.isdigit() else 0, int(removed) if removed.isdigit() else 0)
            for added, removed, name in (line.split("\t", 2) for line in numbers.split("\0") if line)
        )
        patch = await self._git([*show, "-U3", before, after], until) if files else ""
        parts: tuple[list[str], list[str]] = [], []
        for part in re.split(r"(?m)^(?=diff --git )", patch):
            if part:
                both = part.partition("\n")[0].removeprefix("diff --git ")  # "a/x b/x"
                parts[is_test(both[2 : len(both) // 2])].append(part)
        first = next((look for look in self._looks if look.tree == before), None)
        last = next((look for look in reversed(self._looks) if look.tree == after), None)
        left_out: set[str] = set()
        if first is not None and last is not None:
            left_out = {name for name in {*first.large, *last.large} if first.large.get(name) != last.large.get(name)} | first.missed | last.missed
        return Changes(files, "".join(parts[False]).strip("\n"), "".join(parts[True]).strip("\n"), tuple(sorted(left_out)))

    async def _prepare(self, until: float) -> None:
        """An index and an object store beside the repository's, and nothing configured that starts a program."""
        settings = {"core.fsmonitor": "false", "core.hooksPath": str(self._store / "no-hooks"), "core.safecrlf": "false", "core.splitIndex": "false", "core.quotepath": "false", "advice.addEmbeddedRepo": "false"}
        self._env = {"GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C", **_settings(settings)}
        index, objects = (await self._git(["rev-parse", "--git-path", "index", "--git-path", "objects"], until)).splitlines()
        code, found = await run_git(self._top, ["config", "-z", "--name-only", "--get-regexp", _PROGRAMS], timeout=max(0.0, until - time.monotonic()), env=self._env)
        if code == 0:
            settings |= {name: "false" if name.endswith(".required") else "" for name in found.split("\0") if name}

        def _copy() -> None:
            (self._store / "objects").mkdir(parents=True, exist_ok=True)
            if (self._top / index).is_file():
                shutil.copy2(self._top / index, self._store / "index")  # with its time, by which git knows which files it has to read again

        try:
            await asyncio.to_thread(_copy)
        except OSError as exc:
            raise NotRecorded(str(exc)) from exc
        theirs = (self._top / objects).as_posix()
        self._env |= _settings(settings)
        self._env |= {
            "GIT_INDEX_FILE": str(self._store / "index"),
            "GIT_OBJECT_DIRECTORY": str(self._store / "objects"),
            "GIT_ALTERNATE_OBJECT_DIRECTORIES": f'"{theirs}"' if ";" in theirs else theirs,
        }

    def _look_at(self, names: list[str]) -> tuple[dict[str, tuple[int, int]], list[str]]:
        """The files that are too large, and the examples of `.env` files, which hold no secret."""
        large: dict[str, tuple[int, int]] = {}
        examples: list[str] = []
        for name in names:
            try:
                info = os.lstat(self._top / name)
            except (OSError, ValueError):
                continue  # deleted
            if info.st_size > MAX_FILE and not name.endswith("/"):
                large[name] = info.st_size, info.st_mtime_ns
            elif name.lower().endswith(".env.example"):
                examples.append(name)
        return large, examples

    async def _add(self, paths: list[str], until: float) -> set[str]:
        """Take these into the index. The answer is what could not be read."""
        listed = self._store / "paths"
        listed.write_bytes("\0".join(paths).encode("utf-8", "replace"))
        args = ["add", "-A", "--ignore-errors", f"--pathspec-from-file={listed}", "--pathspec-file-nul"]
        code, text = await run_git(self._top, args, timeout=max(0.0, until - time.monotonic()), env=self._env)
        missed = set(_MISSED.findall(text)) if code else set()
        if code and not missed:
            raise _problem(code, text, until)
        return missed

    async def _git(self, args: list[str], until: float) -> str:
        code, text = await run_git(self._top, args, timeout=max(0.0, until - time.monotonic()), env=self._env)
        if code:
            raise _problem(code, text, until)
        return text


def _settings(settings: dict[str, str]) -> dict[str, str]:
    """Settings for one call of git. As environment, because a name may hold a `=`, which `-c` could not tell from its own."""
    env = {"GIT_CONFIG_COUNT": str(len(settings))}
    for n, (name, value) in enumerate(settings.items()):
        env |= {f"GIT_CONFIG_KEY_{n}": name, f"GIT_CONFIG_VALUE_{n}": value}
    return env


def _problem(code: int, text: str, until: float) -> NotRecorded:
    if time.monotonic() >= until:
        return NotRecorded(_TOO_LONG)
    if "not a git repository" in text:
        return NotRecorded(_NO_REPOSITORY)
    words = next((line for line in text.splitlines() if line.startswith(("fatal: ", "error: "))), text.strip())
    return NotRecorded(words.partition(": ")[2][:200] or words[:200] or f"git could not be run ({code})")
