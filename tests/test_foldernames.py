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
    assert FolderNames(lambda: [str(tmp_path / "demoapp")], list).find("second") == tmp_path / "second"


def test_a_hidden_repository_is_no_project(tmp_path: Path) -> None:
    for name in (".nvm", "demoapp", "tools"):
        (tmp_path / name / ".git").mkdir(parents=True)
    assert list(FolderNames(lambda: [str(tmp_path / "demoapp")], list).here()) == ["demoapp", "tools"]
    assert ".nvm" in FolderNames(lambda: [str(tmp_path / ".nvm")], list).here()  # unless the operator pinned it


def test_a_parent_that_cannot_be_read_is_no_error(tmp_path: Path) -> None:
    pinned = tmp_path / "not there" / "demoapp"
    assert FolderNames(lambda: [str(pinned)], list).here() == {"demoapp": pinned}


def test_it_looks_anew_each_time(tmp_path: Path) -> None:
    pinned: list[str] = []
    names = FolderNames(lambda: pinned, list)
    assert names.find("demoapp") is None
    pinned.append(str(tmp_path / "demoapp"))
    assert names.find("demoapp") == tmp_path / "demoapp"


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
