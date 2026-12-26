"""What a task source is to Bridge, and where its key lies (ON-047)."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from bridge.tasksource import KeyProblem, Keys, NoAnswer, NotAllowed, NotTaken, SourceError, Task, make


def test_a_key_goes_with_its_address(tmp_path: Path) -> None:
    keys = Keys(tmp_path / "sources")
    keys.save("vikunja", "https://a.example", "tk_1")
    assert keys.address("vikunja") == "https://a.example"
    assert keys.key_for("vikunja", "https://a.example") == "tk_1"
    with pytest.raises(KeyProblem):
        keys.key_for("vikunja", "https://b.example")
    keys.save("vikunja", "https://b.example", "tk_2")
    assert keys.key_for("vikunja", "https://b.example") == "tk_2"
    with pytest.raises(KeyProblem):
        keys.key_for("vikunja", "https://a.example")
    assert os.listdir(tmp_path / "sources") == ["vikunja.json"]  # nothing is left beside it
    if os.name != "nt":
        assert stat.S_IMODE((tmp_path / "sources" / "vikunja.json").stat().st_mode) == 0o600


def test_a_key_that_was_pasted_into_the_file(tmp_path: Path) -> None:
    """The operator may put it there by hand: a file with the address in it is opened for them."""
    (tmp_path / "vikunja.json").write_text('\ufeff{"address": "https://a.example", "key": " tk_1\\n"}', encoding="utf-8")
    assert Keys(tmp_path).key_for("vikunja", "https://a.example") == "tk_1"


@pytest.mark.parametrize("kept", [None, "", "no JSON", "[]", '{"address": "https://a.example"}', '{"address": "https://a.example", "key": ""}', '{"address": 7, "key": "tk_1"}'])
def test_no_key(tmp_path: Path, kept: str | None) -> None:
    keys = Keys(tmp_path)
    if kept is not None:
        (tmp_path / "vikunja.json").write_text(kept, encoding="utf-8")
    with pytest.raises(KeyProblem) as said:
        keys.key_for("vikunja", "https://a.example")
    assert str(said.value) == "There is no key for Vikunja. Enter it in Settings."


def test_a_source_nobody_knows(tmp_path: Path) -> None:
    with pytest.raises(SourceError) as said:
        make("jira", Keys(tmp_path))
    assert str(said.value) == "Bridge knows no task source called 'jira'."


def test_what_went_wrong() -> None:
    assert issubclass(NotAllowed, NotTaken) and not issubclass(NotTaken, KeyProblem)
    assert NoAnswer("x").begun is True and NoAnswer("x", begun=False).begun is False


def test_two_tasks_are_the_same_whatever_the_source_keeps_beside_them() -> None:
    one = Task("7", "https://a.example/tasks/7", "1", "Speed up the export", raw={"id": 7})
    assert one == Task("7", "https://a.example/tasks/7", "1", "Speed up the export") and "raw" not in repr(one)
