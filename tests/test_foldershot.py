"""What changed in a repository between two moments, recorded beside it (ON-039)."""
from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import pytest

from bridge import foldershot
from bridge.foldershot import MAX_FILE, Changes, FolderShots, NotRecorded, delete_store, from_the_top, is_test, repository
from tests.places import link_folder


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *args], check=True, capture_output=True)
    return done.stdout.decode("utf-8")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _repo(path: Path) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    _write(path / ".gitignore", "ignored/\n")
    _write(path / "a.py", "one = 1\n")
    _write(path / "old.py", "gone = 1\nsoon = 2\n")
    _write(path / "sub" / "b.py", "b = 1\n")
    _git(path, "add", "-A")
    _git(path, "commit", "-qm", "first")
    return path


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return _repo(tmp_path / "Prüf ordner")


def _around(repo: Path) -> tuple[str, bytes, list[str]]:
    git = repo / ".git"
    return _git(repo, "--no-optional-locks", "status", "--porcelain=v2"), (git / "index").read_bytes(), sorted(str(p) for p in git.rglob("*"))


def _between(folder: Path, store: Path, work, repo: Path | None = None) -> Changes:
    """What is recorded of `work`, with the repository's own state looked at around each look."""

    async def run() -> Changes:
        shots, trees = FolderShots(folder, store), []
        for step in (lambda: None, work):
            step()
            before = _around(repo or folder)
            trees.append(await shots.take())
            assert _around(repo or folder) == before
        return await shots.changes(*trees)

    return asyncio.run(run())


def _work(repo: Path) -> None:
    with (repo / "a.py").open("a", encoding="utf-8", newline="\n") as file:
        file.write("two = 2\n")
    _write(repo / "Neu ü.py", "x = 1\ny = 2\n")
    _write(repo / "tests" / "test_new.py", "def test_it():\n    assert True\n")
    (repo / "old.py").unlink()


FILES = (("Neu ü.py", 2, 0), ("a.py", 1, 0), ("old.py", 0, 2), ("tests/test_new.py", 2, 0))


@pytest.mark.parametrize("inside", [".", "sub"])
def test_only_what_came_after(repo: Path, tmp_path: Path, inside: str) -> None:
    _write(repo / "a.py", "one = 1\nmine = 1\n")
    _write(repo / "mine.txt", "the operator's\n")
    _git(repo, "add", "mine.txt")
    found = _between(repo / inside, tmp_path / "store", lambda: _work(repo), repo)
    assert tuple(sorted(found.files)) == FILES and found.left_out == ()
    added = [line for line in found.code.splitlines() if line.startswith("+") and not line.startswith("+++")]
    assert added == ["+x = 1", "+y = 2", "+two = 2"]
    assert "-gone = 1" in found.code and "test_it" not in found.code
    assert "+def test_it():" in found.tests and "two = 2" not in found.tests
    assert "Neu ü.py" in found.code
    assert (repo / "a.py").read_text(encoding="utf-8") == "one = 1\nmine = 1\ntwo = 2\n"  # theirs is still there


def test_a_commit_in_between_changes_nothing(repo: Path, tmp_path: Path) -> None:
    def work() -> None:
        _work(repo)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "the worker's")

    assert tuple(sorted(_between(repo, tmp_path / "store", work).files)) == FILES


def test_nothing_changed(repo: Path, tmp_path: Path) -> None:
    assert _between(repo, tmp_path / "store", lambda: None) == Changes((), "", "", ())


def test_left_out(repo: Path, tmp_path: Path) -> None:
    for name in ("there.bin", "grows.bin"):
        (repo / name).write_bytes(b"y" * (MAX_FILE + 1))

    def work() -> None:
        (repo / "big one.bin").write_bytes(b"x" * (6 * 1024 * 1024))
        (repo / "small.bin").write_bytes(bytes(range(256)))
        (repo / "grows.bin").write_bytes(b"y" * (MAX_FILE + 2))
        for name in (".env", "prod.env", "sub/.env.local", "Live.ENV", "ignored/x.txt"):
            _write(repo / name, "SECRET=marker\n")
        _write(repo / "sub" / ".env.example", "SECRET=\n")

    store = tmp_path / "store"
    found = _between(repo, store, work)
    # `there.bin` is as large, but nobody touched it
    assert found.left_out == ("big one.bin", "grows.bin")
    assert sorted(found.files) == [("small.bin", 0, 0), ("sub/.env.example", 1, 0)]
    assert "marker" not in found.code + found.tests
    assert sum(p.stat().st_size for p in store.rglob("*") if p.is_file()) < 100_000


def test_no_repository(repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(NotRecorded, match="^this folder is no git repository$"):
        asyncio.run(FolderShots(plain, tmp_path / "s1").take())
    monkeypatch.setattr(foldershot, "SECONDS", 0.0)
    with pytest.raises(NotRecorded, match="^it took longer than 20 s$"):
        asyncio.run(FolderShots(repo, tmp_path / "s2").take())


def test_what_git_says_when_it_cannot(repo: Path, tmp_path: Path) -> None:
    (repo / ".git" / "index").write_bytes(b"not an index")
    with pytest.raises(NotRecorded, match="index file"):
        asyncio.run(FolderShots(repo, tmp_path / "s").take())


def test_the_store_goes_away(repo: Path, tmp_path: Path) -> None:
    """Git writes its objects read-only, and Windows does not delete such a file by itself."""
    store = tmp_path / "shots" / "one"
    _write(repo / "a.py", "one = 2\n")
    asyncio.run(FolderShots(repo, store).take())
    assert any(p.is_file() for p in (store / "objects").rglob("*"))
    delete_store(store)
    assert not store.exists()
    delete_store(store)  # nothing there: no trouble


def test_a_second_work_tree(repo: Path, tmp_path: Path) -> None:
    other = tmp_path / "other tree"
    _git(repo, "worktree", "add", "-q", str(other), "-b", "side")
    found = asyncio.run(_two(other, tmp_path / "store", lambda: _work(other)))
    assert tuple(sorted(found.files)) == FILES


async def _two(folder: Path, store: Path, work) -> Changes:
    shots = FolderShots(folder, store)
    before = await shots.take()
    work()
    return await shots.changes(before, await shots.take())


def test_a_repository_inside(repo: Path, tmp_path: Path) -> None:
    _repo(repo / "inner")
    subprocess.run(["git", "init", "-q", str(repo / "empty one")], check=True)  # without a commit git cannot take it in

    def work() -> None:
        _work(repo)
        _write(repo / "inner" / "c.py", "c = 1\n")

    assert tuple(sorted(asyncio.run(_two(repo, tmp_path / "store", work)).files)) == FILES


def _with_submodule(repo: Path, tmp_path: Path) -> Path:
    _git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(_repo(tmp_path / "library")), "lib")
    _git(repo, "commit", "-qm", "with a submodule")
    _repo(repo / "inner")
    return repo / "lib"


@pytest.mark.parametrize("how", ["edited", "edited again", "new file", "deleted", "committed"])
def test_a_repository_inside_that_changed_is_named(repo: Path, tmp_path: Path, how: str) -> None:
    lib = _with_submodule(repo, tmp_path)
    if how == "edited again":
        _write(lib / "a.py", "one = 11\n")
        _write(repo / "inner" / "a.py", "one = 11\n")

    def work() -> None:
        _work(repo)
        for place in (lib, repo / "inner"):
            if how == "deleted":
                (place / "a.py").unlink()
            else:
                _write(place / ("new.py" if how == "new file" else "a.py"), "one = 12\n")
            if how == "committed":
                _git(place, "commit", "-qam", "second")

    found = asyncio.run(_two(repo, tmp_path / "store", work))
    assert tuple(sorted(found.files)) == FILES and found.left_out == ("inner/", "lib/")


def test_a_repository_inside_that_did_not_change(repo: Path, tmp_path: Path) -> None:
    lib = _with_submodule(repo, tmp_path)
    _write(lib / "a.py", "changed before = 1\n")
    found = asyncio.run(_two(repo, tmp_path / "store", lambda: _work(repo)))
    assert tuple(sorted(found.files)) == FILES and found.left_out == ()


def test_starts_nothing_in_a_repository_inside(repo: Path, tmp_path: Path) -> None:
    lib, marker = _with_submodule(repo, tmp_path), tmp_path / "ran.txt"
    program = f"sh -c 'echo x >> \"{marker.as_posix()}\"; cat'"
    for place in (lib, repo / "inner"):
        for key, value in {"filter.mine.clean": program, "filter.mine.required": "true", "core.fsmonitor": program}.items():
            _git(place, "config", key, value)
        _write(place / ".gitattributes", "*.py filter=mine\n")
        _write(place / "a.py", "one = 9\n")  # git has to read it again, through the filter
    found = asyncio.run(_two(repo, tmp_path / "store", lambda: _write(lib / "a.py", "one = 8\n")))
    assert found.left_out == ("lib/",) and not marker.exists()


@pytest.mark.parametrize("index", ["--no-sparse-index", "--sparse-index"])
def test_a_sparse_checkout(repo: Path, tmp_path: Path, index: str) -> None:
    _write(repo / "docs" / "d.md", "d\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "docs")
    _git(repo, "sparse-checkout", "set", index, "sub")
    assert not (repo / "docs").exists()

    def work() -> None:
        _write(repo / "sub" / "b.py", "b = 2\n")
        _write(repo / "docs" / "new.md", "outside of it\n")

    found = asyncio.run(_two(repo, tmp_path / "store", work))
    assert tuple(sorted(found.files)) == (("docs/new.md", 1, 0), ("sub/b.py", 1, 1)) and found.left_out == ()


def test_what_git_ignored_before_is_not_shown(repo: Path, tmp_path: Path) -> None:
    """A worker may loosen `.gitignore`. The changes go to other models, and these files were nobody's work."""
    _write(repo / ".gitignore", "ignored/\nsecrets.json\n*.log\n")
    _git(repo, "commit", "-qam", "ignore more")
    _write(repo / "secrets.json", '{"key": "heron"}\n')
    _write(repo / "ignored" / "deep" / "x.txt", "built before\n")

    def work() -> None:
        _write(repo / ".gitignore", "node_modules/\n")
        _write(repo / "ignored" / "deep" / "y.txt", "built since\n")
        _write(repo / "run.log", "written since, and shown\n")
        _write(repo / "a.py", "one = 2\n")

    found = asyncio.run(_two(repo, tmp_path / "store", work))
    assert tuple(sorted(found.files)) == ((".gitignore", 1, 3), ("a.py", 1, 1), ("run.log", 1, 0))
    assert found.left_out == ("ignored/", "secrets.json") and "heron" not in found.code


def test_a_repository_without_a_commit(tmp_path: Path) -> None:
    new = tmp_path / "new"
    subprocess.run(["git", "init", "-q", str(new)], check=True)
    assert asyncio.run(_two(new, tmp_path / "store", lambda: _write(new / "a.py", "a = 1\n"))).files == (("a.py", 1, 0),)


def test_a_file_that_nobody_may_read(repo: Path, tmp_path: Path) -> None:
    """Another program holds it. The rest is recorded all the same, and it is named."""
    held: list[int] = []

    def work() -> None:
        _work(repo)
        _write(repo / "locked.db", "x\n")
        if os.name != "nt":
            (repo / "locked.db").chmod(0)
            return
        import _winapi

        held.append(_winapi.CreateFile(str(repo / "locked.db"), 0x80000000, 0, 0, 3, 0, 0))  # GENERIC_READ, shared with nobody

    try:
        found = asyncio.run(_two(repo, tmp_path / "store", work))
    finally:
        if held:
            import _winapi

            _winapi.CloseHandle(held[0])
    assert tuple(sorted(found.files)) == FILES
    assert found.left_out == ("locked.db",)


def test_starts_nothing(repo: Path, tmp_path: Path) -> None:
    """Git LFS would write into `.git` otherwise."""
    marker = tmp_path / "ran.txt"
    program = f"sh -c 'echo x >> \"{marker.as_posix()}\"; cat'"
    _write(repo / ".gitattributes", "*.py filter=mine diff=mine\n*.txt filter=other\n")
    for key, value in {
        "filter.mine.clean": program, "filter.mine.smudge": program, "filter.mine.required": "true", "filter.other.process": program, "filter.other.required": "true",
        "diff.external": program, "diff.mine.textconv": program, "diff.mine.command": program, "core.fsmonitor": program,
    }.items():
        _git(repo, "config", key, value)
    hook = repo / ".git" / "hooks" / "post-index-change"
    hook.parent.mkdir(exist_ok=True)
    _write(hook, f"#!/bin/sh\necho x >> '{marker.as_posix()}'\n")

    def work() -> None:
        _work(repo)
        _write(repo / "notes.txt", "x\n")

    found = asyncio.run(_two(repo, tmp_path / "store", work))
    assert tuple(sorted(found.files)) == (FILES[0], FILES[1], ("notes.txt", 1, 0), *FILES[2:])
    assert "+two = 2" in found.code
    assert not marker.exists()


def test_the_patch_looks_the_same_whatever_is_configured(repo: Path, tmp_path: Path) -> None:
    for key, value in {"diff.noprefix": "true", "diff.relative": "true", "diff.renames": "copies", "color.ui": "always", "core.quotepath": "true", "core.safecrlf": "true", "core.autocrlf": "true", "diff.context": "0"}.items():
        _git(repo, "config", key, value)
    found = asyncio.run(_two(repo / "sub", tmp_path / "store", lambda: _work(repo)))
    assert tuple(sorted(found.files)) == FILES
    assert "diff --git a/a.py b/a.py" in found.code and "\n one = 1\n+two = 2" in found.code and "\x1b" not in found.code


@pytest.mark.parametrize(
    ("path", "test"),
    [
        ("tests/a.py", True), ("web/test/x.js", True), ("src/__tests__/x.tsx", True), ("e2e/deck.py", True), ("test_x.py", True), ("src/x_test.go", True), ("x.test.js", True), ("web/x.spec.ts", True), ("conftest.py", True),
        ("src/a.py", False), ("contest.py", False), ("latest/x.py", False), ("testing.md", False), ("src/test.py", False), ("specs/x.md", False), ("attests/x.py", False),
    ],
)
def test_is_test(path: str, test: bool) -> None:
    assert is_test(path) is test


def test_repository(repo: Path, tmp_path: Path) -> None:
    assert repository(repo) == repository(repo / "sub") == repo
    assert repository(tmp_path) == tmp_path


def test_a_folder_seen_from_the_top(repo: Path, tmp_path: Path) -> None:
    away = tmp_path / "away"
    (away / "web").mkdir(parents=True)
    link_folder(repo / "link", away)
    assert from_the_top(repo) == (repo, "")
    assert from_the_top(repo / "sub" / "deep") == (repo, os.path.join("sub", "deep"))
    assert from_the_top(tmp_path) == (tmp_path, "")
    assert from_the_top(repo / "link" / "web") == (repo / "link" / "web", "")  # that lies somewhere else
