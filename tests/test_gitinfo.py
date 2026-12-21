from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

from bridge.gitinfo import GitBranchCache, get_git_branch


def _init_git_repo(repo: Path, branch: str = "main") -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["git", "init", "-b", branch],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@example.com"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test User"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_git_branch_in_real_repo_and_after_branch_switch(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    _init_git_repo(repo, branch="main")

    async def run() -> None:
        cache = GitBranchCache(ttl_seconds=60.0)
        assert await cache.get(repo) == "main"
        assert cache.peek(repo) == "main"

        subprocess.run(
            ["git", "checkout", "-b", "feature/stage2"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
        # Cached value is returned until invalidated or forced
        assert await cache.get(repo) == "main"

        cache.invalidate(repo)
        assert await cache.get(repo) == "feature/stage2"

        subprocess.run(
            ["git", "checkout", "main"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
        assert await cache.get(repo, force=True) == "main"

    asyncio.run(run())


def test_git_branch_in_non_git_and_missing_dirs_returns_none(tmp_path: Path) -> None:
    plain = tmp_path / "not_a_repo"
    plain.mkdir()
    missing = tmp_path / "does_not_exist"

    async def run() -> None:
        assert await get_git_branch(plain) is None
        assert await get_git_branch(missing) is None
        cache = GitBranchCache()
        assert await cache.get(plain) is None
        assert cache.peek(plain) is None

    asyncio.run(run())


def test_git_branch_cache_hits_ttl_and_invalidation(tmp_path: Path) -> None:
    folder = tmp_path / "proj"
    folder.mkdir()
    now = [100.0]
    calls = [0]
    branches = ["main", "dev", "release"]

    async def fake_lookup(_folder: Path) -> str | None:
        idx = min(calls[0], len(branches) - 1)
        calls[0] += 1
        return branches[idx]

    async def run() -> None:
        cache = GitBranchCache(ttl_seconds=10.0, lookup=fake_lookup, clock=lambda: now[0])
        assert await cache.get(folder) == "main"
        assert calls[0] == 1

        # Within TTL -> cache hit
        now[0] = 105.0
        assert await cache.get(folder) == "main"
        assert calls[0] == 1

        # Expired TTL -> refreshes
        now[0] = 115.0
        assert await cache.get(folder) == "dev"
        assert calls[0] == 2

        # Explicit invalidate -> refreshes immediately
        cache.invalidate(folder)
        assert await cache.get(folder) == "release"
        assert calls[0] == 3

    asyncio.run(run())
