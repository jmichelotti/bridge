"""What goes into the container when the tests run on Linux from a Windows PC (ON-044)."""

from __future__ import annotations

import io
import subprocess
import tarfile
from pathlib import Path

import pytest

from tools.linux_tests import files_for_linux, packed


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "core.autocrlf=false", *args],
        check=True,
        capture_output=True,
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "Prüf repo"
    (repo / "sub").mkdir(parents=True)
    _git(repo, "init", "-q")
    (repo / ".gitignore").write_bytes(b".env\n")
    (repo / "tracked.py").write_bytes(b"a = 1\n")
    (repo / "sub" / "gone.py").write_bytes(b"b = 1\n")
    (repo / "windows.txt").write_bytes(b"kept\r\nas it is\r\n")
    _git(repo, "add", "-A")
    _git(repo, "update-index", "--chmod=+x", "tracked.py")
    _git(repo, "commit", "-qm", "x")
    (repo / "sub" / "gone.py").unlink()
    (repo / "sub" / "ü new.py").write_bytes(b"c = 1\r\n")
    (repo / ".env").write_bytes(b"KEY=1\n")
    return repo


def test_only_what_git_knows_goes_over(repo):
    assert files_for_linux(repo) == [".gitignore", "sub/ü new.py", "tracked.py", "windows.txt"]


def test_it_arrives_as_a_checkout_on_linux_would_have_it(repo):
    """A checkout on Windows has CRLF where the repository has LF, and knows no executable bit."""
    (repo / "tracked.py").write_bytes(b"a = 1\r\n")
    (repo / "picture.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\r\n")
    with tarfile.open(fileobj=io.BytesIO(packed(repo))) as tar:
        got = {m.name: (tar.extractfile(m).read(), m.mode) for m in tar.getmembers()}
    assert got["tracked.py"] == (b"a = 1\n", 0o755)
    assert got["sub/ü new.py"] == (b"c = 1\n", 0o644)
    assert got["windows.txt"][0] == b"kept\r\nas it is\r\n"  # the repository itself has it like this
    assert got["picture.png"][0] == b"\x89PNG\r\n\x1a\n\x00\r\n"
