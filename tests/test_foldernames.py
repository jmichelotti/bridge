"""Which folder on this computer a name means (ON-047)."""

from __future__ import annotations

from pathlib import Path

import pytest

from bridge.foldernames import FolderNames, name_of


def test_which_folder_a_name_means(tmp_path: Path) -> None:
    dev, other = tmp_path / "dev", tmp_path / "other"
    for made in (dev / "demo-app", dev / "Music", dev / "tools" / ".git", other / "demo-app"):
        made.mkdir(parents=True)
    names = FolderNames(lambda: [str(dev / "demo-app")], lambda: [str(other / "demo-app"), str(other / "notes")])
    names.scan()
    assert names.find("Demo-App") == dev / "demo-app"  # pinned before used, and case does not matter
    assert names.find("notes") == other / "notes"  # the operator's own word counts, whatever is on the disk
    assert names.find("tools") == dev / "tools"  # a repository right beside a pinned folder
    assert names.find("Music") is None and names.find("") is None and names.find("Demo App") is None
    assert names.find_loose("Demo App") == dev / "demo-app" and names.find_loose("--") is None
    assert list(names.here()) == ["demo-app", "notes", "tools"]


def test_a_worktree_beside_a_pinned_folder_counts_too(tmp_path: Path) -> None:
    (tmp_path / "demoapp").mkdir()
    (tmp_path / "second").mkdir()
    (tmp_path / "second" / ".git").write_text("gitdir: elsewhere", encoding="utf-8")  # git keeps a file there
    names = FolderNames(lambda: [str(tmp_path / "demoapp")], list)
    names.scan()
    assert names.find("second") == tmp_path / "second"


def test_a_hidden_repository_is_no_project(tmp_path: Path) -> None:
    for name in (".nvm", "demoapp", "tools"):
        (tmp_path / name / ".git").mkdir(parents=True)
    names = FolderNames(lambda: [str(tmp_path / "demoapp")], list)
    names.scan()
    assert list(names.here()) == ["demoapp", "tools"]
    assert ".nvm" in FolderNames(lambda: [str(tmp_path / ".nvm")], list).here()  # unless the operator pinned it


def test_a_parent_that_cannot_be_read_is_no_error(tmp_path: Path) -> None:
    pinned = tmp_path / "not there" / "demoapp"
    names = FolderNames(lambda: [str(pinned)], list)
    names.scan()
    assert names.here() == {"demoapp": pinned}


def test_it_looks_anew_each_time(tmp_path: Path) -> None:
    pinned: list[str] = []
    names = FolderNames(lambda: pinned, list)
    assert names.find("demoapp") is None
    pinned.append(str(tmp_path / "demoapp"))
    assert names.find("demoapp") == tmp_path / "demoapp"


def test_only_a_scan_waits_for_a_disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A drive that cannot be reached must not hold up the service. A scan is done in a thread."""
    (tmp_path / "tools" / ".git").mkdir(parents=True)

    def no_disk(*_: object) -> None:
        raise AssertionError("it asked the disk")

    names = FolderNames(lambda: [str(tmp_path / "demoapp")], list)
    with monkeypatch.context() as patch:
        patch.setattr("bridge.foldernames.os.scandir", no_disk)
        assert list(names.here()) == ["demoapp"] and names.find("tools") is None and names.find_loose("Demo App") is not None
    names.scan()
    monkeypatch.setattr("bridge.foldernames.os.scandir", no_disk)
    assert list(names.here()) == ["demoapp", "tools"]


def test_many_names_at_once(tmp_path: Path) -> None:
    """A look needs one for each task. The folders are worked out only once for it."""
    asked = 0

    def pinned() -> list[str]:
        nonlocal asked
        asked += 1
        return [str(tmp_path / "demoapp")]

    names = FolderNames(pinned, list)
    with names.held():
        assert [names.find("demoapp"), names.find("x"), names.find_loose("Demo App")] == [tmp_path / "demoapp", None, tmp_path / "demoapp"]
        assert asked == 1
    names.find("demoapp")
    assert asked == 2


def test_a_repository_that_came_since(tmp_path: Path) -> None:
    (tmp_path / "demoapp").mkdir()
    names = FolderNames(lambda: [str(tmp_path / "demoapp")], list)
    assert names.find("tools") is None
    (tmp_path / "tools" / ".git").mkdir(parents=True)
    names.scan()
    assert names.find("tools") == tmp_path / "tools"


@pytest.mark.parametrize(
    ("folder", "name"),
    [("/home/op/dev/demoapp", "demoapp"), ("/home/op/dev/demoapp/", "demoapp"), (Path("/x/Demo App"), "Demo App"), ("", ""), (None, ""), ("/", "")],
)
def test_the_name_of_a_folder(folder: str | Path | None, name: str) -> None:
    assert name_of(folder) == name
