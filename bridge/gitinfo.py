from __future__ import annotations

import asyncio
import os
import subprocess
import time
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path


async def run_git(folder: Path, args: list[str], *, timeout: float, env: Mapping[str, str] | None = None) -> tuple[int, str]:
    """git's exit code and output, or its complaint when that is not 0; (-1, "") when it could not be run or took too long.

    ``env`` is added to Bridge's own environment.
    It runs in a thread: asyncio's own processes wait for ever when the loop closes while one is just starting.
    """

    def _run() -> tuple[int, str]:
        try:
            done = subprocess.run(
                ["git", "-C", str(folder), *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=timeout,
                env={**os.environ, **env} if env else None,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.TimeoutExpired):
            return -1, ""
        return done.returncode, (done.stderr if done.returncode else done.stdout).decode("utf-8", errors="replace").strip()

    return await asyncio.to_thread(_run)


async def get_git_branch(folder: Path, *, timeout: float = 2.0) -> str | None:
    """Return the current git branch name for `folder`, or None if not a git repo."""
    path = Path(folder)
    if not path.is_dir():
        return None

    code, out = await run_git(path, ["rev-parse", "--abbrev-ref", "HEAD"], timeout=timeout)
    if code == 0 and out:
        return out

    # Unborn repository (git init with no commits yet)
    code2, out2 = await run_git(path, ["symbolic-ref", "--short", "HEAD"], timeout=timeout)
    if code2 == 0 and out2:
        return out2

    return None


class GitBranchCache:
    """TTL cache for async git branch lookups keyed by normalised folder path."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 15.0,
        lookup: Callable[[Path], Awaitable[str | None]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = float(ttl_seconds)
        self._lookup = lookup or get_git_branch
        self._clock = clock
        self._entries: dict[str, tuple[float, str | None]] = {}

    @staticmethod
    def _key(folder: Path) -> str:
        return os.path.normcase(os.path.normpath(str(folder)))

    def peek(self, folder: Path) -> str | None:
        entry = self._entries.get(self._key(folder))
        return entry[1] if entry is not None else None

    async def get(self, folder: Path, *, force: bool = False) -> str | None:
        key = self._key(folder)
        now = self._clock()
        if not force:
            cached = self._entries.get(key)
            if cached is not None and (now - cached[0]) < self._ttl:
                return cached[1]

        branch = await self._lookup(Path(folder))
        self._entries[key] = (self._clock(), branch)
        return branch

    def invalidate(self, folder: Path) -> None:
        self._entries.pop(self._key(folder), None)
