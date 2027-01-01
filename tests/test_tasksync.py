"""How the tasks of a source and the Backlog are kept alike (ON-047), with an invented source and no network."""

from __future__ import annotations

import asyncio
import itertools
from collections.abc import Callable, Iterable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from bridge.backlog import BacklogStore
from bridge.foldernames import FolderNames
from bridge.tasksource import KeyProblem, NoAnswer, NotAllowed, NotNow, NotTaken, Place, SourceError, Task
from bridge.tasksync import TaskSync, judge, stands_in

SILENT = NoAnswer("Shelf does not answer.")
REFUSED = KeyProblem("Shelf refuses the key.")


class Shelf:
    """An invented source. It keeps its tasks in a dict, and `wrong` makes it fail."""

    label = "Shelf"

    def __init__(self, id: str = "s 1", takes: Iterable[str] = ("folder",)) -> None:
        self.id, self.takes = id, frozenset(takes)
        self.projects = {"1": Place("1", "Dev"), "2": Place("2", "Website", "1", "my-site"), "3": Place("3", "Film Lab", "1"), "4": Place("4", "Blog", "1")}
        self.tasks: dict[str, Task] = {}
        self.wrong: dict[str, Exception] = {}  # by the name of the method, or "" for all
        self.meanwhile: dict[str, Callable[[], None]] = {}  # done once, after that method has got its answer
        self.calls: list[tuple[str, ...]] = []

    def put(self, key: str, title: str = "x", place: str = "1", **rest: Any) -> None:
        self.tasks[key] = Task(key, f"https://shelf.example/tasks/{key}", place, title, **rest)

    def change(self, key: str, **fields: Any) -> None:
        self.tasks[key] = replace(self.tasks[key], **fields)

    def sent(self) -> list[tuple[str, ...]]:
        return [call[1:] for call in self.calls if call[0] == "set_folder"]

    def _asked(self, *call: str) -> None:
        self.calls.append(call)
        wrong = self.wrong.get(call[0]) or self.wrong.get("")
        if wrong is not None:
            raise wrong

    def _then(self, name: str) -> None:
        self.meanwhile.pop(name, lambda: None)()

    async def places(self) -> list[Place]:
        self._asked("places")
        return list(self.projects.values())

    async def folder_names(self) -> list[str]:
        self._asked("folder_names")
        return sorted({t.folder for t in self.tasks.values() if t.folder})

    async def open_tasks(self) -> list[Task]:
        self._asked("open_tasks")
        found = [t for t in self.tasks.values() if not t.done and t.place in self.projects and not self.projects[t.place].archived]
        self._then("open_tasks")
        return found

    async def task(self, key: str) -> Task | None:
        self._asked("task", key)
        found = self.tasks.get(key)
        self._then("task")
        return found if found and found.place in self.projects else None

    async def set_folder(self, task: Task, name: str) -> Task:
        self._asked("set_folder", task.key, name)
        self.change(task.key, folder=name)
        self._then("set_folder")
        return self.tasks[task.key]

    async def close(self) -> None: ...


class Counting(BacklogStore):
    writes = 0

    def add_outside(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.writes += 1
        return super().add_outside(*args, **kwargs)

    def set_outside(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        self.writes += 1
        return super().set_outside(*args, **kwargs)


class Desk:
    """A computer with a Backlog, some pinned folders and a source."""

    def __init__(self, path: Path, shelf: Shelf | None = None, folders: Iterable[str] = ("demoapp", "my-site", "film-lab", "dev"), place: str = "") -> None:
        path.mkdir(parents=True, exist_ok=True)
        self.root = path
        self.pinned = [str(path / name) for name in folders]
        self.store = Counting(path / "backlog.sqlite")
        self.changes = 0
        self.sync = TaskSync(self.store, FolderNames(lambda: self.pinned, list), self._changed)
        self.shelf = shelf or Shelf()
        self.use(self.shelf, place)

    def _changed(self) -> None:
        self.changes += 1

    def use(self, shelf: Shelf | None, place: str = "", left_out: Iterable[str] = ()) -> None:
        self.shelf = shelf or self.shelf
        self.sync.use(shelf, {"place": place, "left_out": list(left_out)})

    def look(self, *keys: str) -> None:
        asyncio.run(self.sync.look(set(keys) or None))

    def send(self) -> None:
        asyncio.run(self.sync.send())

    def shown(self) -> list[str]:
        """The numbers of the tasks that the Backlog lists, hidden ones too."""
        return sorted(i["external_key"] for i in self.store.list_items(include_archived=True))

    def item(self, key: str, source: str | None = None) -> dict[str, Any]:
        return next(i for i in self.store.outside(source or self.shelf.id) if i["external_key"] == key)

    def outside(self, key: str) -> dict[str, Any]:
        said = self.sync.outside(self.item(key))
        assert said is not None
        return said

    def stands(self, key: str) -> tuple[str, str]:
        section = self.outside(key)["section"]
        return section["kind"], section["name"]

    def sort(self, key: str, name: str) -> dict[str, Any]:
        return self.sync.sort(self.item(key)["id"], name)


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def test_where_a_task_would_go(desk: Desk) -> None:
    """What `sort` would do or refuse, asked before the operator sees it (a triage offers it to them)."""
    desk.shelf.put("7", folder="demoapp")
    desk.shelf.put("8", folder="sample-repo")
    desk.shelf.put("9", place="2")
    desk.look()
    before = [desk.store.get(desk.item(key)["id"]) for key in "789"]
    assert [stands_in(item) for item in before] == ["demoapp", "sample-repo", "my-site"]
    assert desk.sync.goes_to(desk.item("7"), "MY-SITE") == (desk.root / "my-site", "")
    assert desk.sync.goes_to(desk.item("7"), "sample-repo") == (None, "sample-repo") and desk.sync.goes_to(desk.item("7"), "") == (None, "")
    for key, name, said in (("7", "nowhere", "Bridge knows no folder called 'nowhere'."), ("9", "", "Its project Website belongs to this folder.")):
        with pytest.raises(ValueError, match=said):
            desk.sync.goes_to(desk.item(key), name)
        with pytest.raises(ValueError, match=said):
            desk.sort(key, name)
    assert [desk.store.get(desk.item(key)["id"]) for key in "789"] == before and desk.shelf.sent() == []

    own = desk.store.create(title="Made here", folder=desk.root / "demoapp")
    assert stands_in(own) == "demoapp"


def test_judge_everywhere() -> None:
    for here, there, h, t, goes_back in itertools.product("abc", "abc", "abc", "abc", (True, False)):
        said = judge(here, there, (h, t), goes_back=goes_back)
        if here == h:
            assert said in ("same", "take")  # never a write for what did not change here
        if here == h and there == t:
            assert said == "same"
        if here != h and there == t:
            assert said == ("send" if goes_back else "keep")
        if here != h and there != t and here != there:
            assert said == ("take" if goes_back else "keep")  # the source wins
        if here == h and there != t and here != there:
            assert said == "take"


def test_tasks_come_in(desk: Desk) -> None:
    desk.store.create(title="Made here")
    desk.shelf.put("7", "Speed up the\nexport", text="It takes **40** s.\r\nNow.", priority="high", made=5.0, tags=("later",), stage="Doing")
    desk.shelf.put("8", " ")
    desk.look()
    assert [i["title"] for i in desk.store.list_items()] == ["(untitled)", "Speed up the export", "Made here"]
    item = desk.item("7")
    assert (item["kind"], item["status"], item["body"], item["priority"], item["folder"]) == ("task", "backlog", "It takes **40** s.\nNow.", "high", None)
    assert desk.sync.outside(item) == {
        "label": "Shelf", "key": "7", "url": "https://shelf.example/tasks/7", "stage": "Doing", "tags": ["later"], "made": 5.0, "place": "Dev", "main": True,
        "section": {"kind": "sort", "name": ""}, "fixed": ["title", "body", "priority", "done"], "unsent": False, "said": "", "gone": False,
    }  # fmt: skip
    assert desk.sync.outside(desk.store.list_items()[-1]) is None
    assert desk.sync.state.kind == "ok" and desk.sync.state.at is not None and desk.sync.state.said == ""
    writes = desk.store.writes
    desk.look()
    assert desk.store.writes == writes and desk.shelf.sent() == []


@pytest.mark.parametrize(
    ("task", "here", "elsewhere"),
    [
        ({"folder": "demoapp"}, ("folder", "demoapp"), ("elsewhere", "demoapp")),
        ({"folder": "DemoApp"}, ("folder", "demoapp"), ("elsewhere", "DemoApp")),
        ({"folder": "tools"}, ("elsewhere", "tools"), ("elsewhere", "tools")),
        ({"tags": ("demoapp",)}, ("sort", ""), ("sort", "")),  # without the slash it is a tag like any other
        ({}, ("sort", ""), ("sort", "")),  # the main project has no folder, though one here has its name
        ({"place": "2"}, ("folder", "my-site"), ("elsewhere", "my-site")),  # the line in the project's description
        ({"place": "3"}, ("folder", "film-lab"), ("place", "Film Lab")),  # the project's name, found loosely
        ({"place": "4"}, ("place", "Blog"), ("place", "Blog")),
        ({"place": "2", "folder": "demoapp"}, ("folder", "demoapp"), ("elsewhere", "demoapp")),  # the tag before the project
    ],
)
def test_where_a_task_stands(tmp_path: Path, task: dict[str, Any], here: tuple[str, str], elsewhere: tuple[str, str]) -> None:
    shelf = Shelf()
    shelf.put("7", **task)
    has_them, has_none = Desk(tmp_path / "a", shelf), Desk(tmp_path / "b", shelf, folders=())
    for desk in (has_them, has_none):
        desk.look()
    assert (has_them.stands("7"), has_none.stands("7")) == (here, elsewhere)
    assert has_them.outside("7")["main"] is (task.get("place", "1") == "1")
    assert has_them.item("7")["folder"] == (str(tmp_path / "a" / here[1]) if here[0] == "folder" else None)
    assert shelf.sent() == []  # nobody sorted anything


def test_several_projects_at_the_top(desk: Desk) -> None:
    """None of them is the main one by itself. A folder with the name of one is no sign: "dev" can be where all folders lie."""
    desk.shelf.projects["9"] = Place("9", "Film Lab")
    desk.shelf.put("7")
    desk.shelf.put("8", place="9")
    desk.shelf.put("9", place="3")
    desk.look()
    assert desk.sync.main is None and desk.sync.state.kind == "ok"
    assert desk.sync.state.said == "There are several projects at the top. Choose the main one in Settings, or leave out the others."
    assert (desk.stands("7"), desk.stands("8"), desk.stands("9")) == (("place", "Dev"), ("place", "Film Lab"), ("folder", "film-lab"))
    desk.look("7")
    assert desk.sync.state.said.startswith("There are several projects")  # it stays until one is chosen
    desk.shelf.projects["9"] = Place("9", "Film Lab", folder="tools")  # but a line in its description is one
    desk.look()
    assert desk.stands("8") == ("elsewhere", "tools")
    desk.use(desk.shelf, place="1")
    desk.look()
    assert desk.sync.state.said == "" and desk.stands("7") == ("sort", "")


def test_which_project_is_the_main_one(desk: Desk) -> None:
    desk.look()
    assert desk.sync.main == "1"
    desk.shelf.projects["9"] = Place("9", "Garden")
    desk.shelf.put("7")
    desk.shelf.put("8", place="9")
    desk.look()
    assert desk.sync.main is None  # two at the top, and none chosen
    assert (desk.stands("7"), desk.stands("8")) == (("place", "Dev"), ("place", "Garden"))
    desk.use(desk.shelf, place="9")
    desk.look()
    assert desk.sync.main == "9" and (desk.stands("7"), desk.stands("8")) == (("folder", "dev"), ("sort", ""))
    desk.shelf.projects["9"] = replace(desk.shelf.projects["9"], archived=True)
    desk.use(desk.shelf)
    desk.look()
    assert desk.sync.main == "1"  # an archived one does not count
    desk.shelf.projects["1"] = replace(desk.shelf.projects["1"], parent="77")
    desk.look()
    assert desk.sync.main == "1"  # what it lies in cannot be seen


def _with_an_archive(desk: Desk) -> None:
    """A second project at the top, with one below it and a task in each."""
    desk.shelf.projects |= {"9": Place("9", "Archive"), "10": Place("10", "Old things", "9")}
    for key, place in (("7", "1"), ("8", "9"), ("9", "10"), ("11", "2")):
        desk.shelf.put(key, place=place)


def test_a_project_that_is_left_out(desk: Desk) -> None:
    """It shows nowhere, with what lies in it, and does not count as one at the top (ON-048)."""
    _with_an_archive(desk)
    desk.look()
    assert desk.sync.main is None and desk.shown() == ["11", "7", "8", "9"]
    desk.store.link_session(desk.item("8")["id"], "chat")
    desk.store.update(desk.item("8")["id"], {"status": "in_progress", "default_model": "claude-opus-5-6"})
    desk.use(desk.shelf, left_out=["9"])
    assert desk.shown() == ["11", "7"]  # at once, and not after the next answer
    desk.look()
    assert desk.shown() == ["11", "7"] and desk.store.counts()["open_tasks"] == 2
    assert (desk.sync.main, desk.sync.state.kind, desk.sync.state.said, desk.stands("7")) == ("1", "ok", "", ("sort", ""))
    assert [p.key for p in desk.sync.places] == ["1", "2", "3", "4"]
    assert [p.key for p in desk.sync.all_places] == ["1", "2", "3", "4", "9", "10"]  # so that Settings can offer it again
    desk.shelf.put("12", place="9")
    desk.shelf.change("9", done=True)
    desk.shelf.calls.clear()
    desk.look()
    assert desk.shelf.calls == [("places",), ("open_tasks",), ("folder_names",)] and len(desk.store.outside("s 1")) == 4
    desk.use(desk.shelf)
    desk.look()
    assert desk.shown() == ["11", "12", "7", "8", "9"] and desk.item("9")["status"] == "done"
    assert (desk.item("8")["status"], desk.item("8")["default_model"], len(desk.item("8")["sessions"])) == ("in_progress", "claude-opus-5-6", 1)


def test_first_a_project_is_left_out_and_then_only_the_one_below_it(desk: Desk) -> None:
    _with_an_archive(desk)
    desk.look()
    desk.use(desk.shelf, left_out=["9"])
    desk.look()
    desk.shelf.change("9", done=True)
    desk.shelf.change("8", done=True)
    desk.look()
    desk.use(desk.shelf, left_out=["10"])
    desk.look()
    assert desk.shown() == ["11", "7", "8"]  # "9" lies in the lower one, and is out of sight although it is done


def test_the_project_below_one_that_is_left_out_goes_while_bridge_is_shut(desk: Desk, tmp_path: Path) -> None:
    """Nobody has to be told of it. Its tasks were out of sight before."""
    _with_an_archive(desk)
    desk.look()
    desk.use(desk.shelf, left_out=["9"])
    desk.look()
    desk.shelf.projects.pop("10")
    desk.shelf.tasks.pop("9")
    again = Desk(tmp_path, desk.shelf)
    again.use(desk.shelf, left_out=["9"])
    again.look()
    assert (again.sync.state.kind, again.shown()) == ("ok", ["11", "7"])


def test_after_a_turn_nothing_is_asked_for_what_is_left_out(desk: Desk) -> None:
    _with_an_archive(desk)
    desk.look()
    desk.use(desk.shelf, left_out=["9"])
    desk.look()
    desk.shelf.calls.clear()
    desk.look("7", "8", "9")
    assert desk.shelf.calls == [("task", "7")]


def test_a_task_that_is_moved_into_a_project_that_is_left_out(desk: Desk) -> None:
    """That is how the operator archives one, often from a chat that is linked to it."""
    _with_an_archive(desk)
    desk.use(desk.shelf, left_out=["9"])
    for key in ("13", "14", "15"):
        desk.shelf.put(key)
    desk.look()
    desk.shelf.change("7", place="9")
    desk.shelf.change("13", place="10", done=True)
    desk.shelf.change("14", place="9", folder="demoapp", title="Another title")
    desk.look("7")
    assert desk.shown() == ["11", "13", "14", "15"]
    desk.look()
    assert desk.shown() == ["11", "15"] and desk.sync.state.kind == "ok"
    again = Desk(desk.root, desk.shelf)  # Bridge is started again, and the source is silent
    again.use(desk.shelf, left_out=["9"])
    desk.shelf.wrong[""] = SILENT
    again.look()
    assert again.shown() == ["11", "15"]
    desk.shelf.wrong.clear()
    for key in ("7", "14"):
        desk.shelf.change(key, place="1")
    again.look()
    assert again.shown() == ["11", "14", "15", "7"]
    assert again.stands("14") == ("folder", "demoapp") and again.item("14")["title"] == "Another title"
    again.use(desk.shelf)
    again.look()
    assert again.shown() == ["11", "13", "14", "15", "7", "8", "9"] and (again.item("13")["status"], again.outside("13")["place"]) == ("done", "Old things")


def test_a_project_that_is_left_out_and_archived_there(desk: Desk) -> None:
    """Its tasks are not put away under "Archived" here either."""
    _with_an_archive(desk)
    desk.shelf.projects["9"] = Place("9", "Archive", archived=True)
    desk.use(desk.shelf, left_out=["9"])
    desk.look()
    desk.shelf.change("7", place="9")
    desk.look()
    assert desk.shown() == ["11"] and desk.sync.main == "1"


def test_nothing_is_said_or_sent_for_what_is_left_out(desk: Desk) -> None:
    _with_an_archive(desk)
    desk.look()
    desk.shelf.wrong["set_folder"] = SILENT
    desk.sort("8", "demoapp")
    desk.send()
    desk.shelf.wrong.clear()
    desk.shelf.calls.clear()
    desk.use(desk.shelf, left_out=["9"])
    del desk.shelf.projects["9"]  # the key does not see it any more
    del desk.shelf.projects["10"]
    desk.look()
    desk.send()
    assert desk.sync.state.kind == "ok" and desk.shelf.sent() == [] and desk.shown() == ["11", "7"]
    desk.shelf.projects["9"] = Place("9", "Archive")
    desk.use(desk.shelf)
    desk.look()
    assert desk.shelf.sent() == [("8", "demoapp")]  # what was sorted before is sent when it shows again


def test_a_folder_that_is_pinned_later(desk: Desk) -> None:
    desk.shelf.put("7", folder="tools")
    desk.look()
    assert desk.stands("7") == ("elsewhere", "tools") and desk.sync.folder_names()[1] == ["tools"]
    desk.pinned.append(str(desk.root / "tools"))
    desk.look()
    assert desk.stands("7") == ("folder", "tools") and desk.item("7")["folder"] == str(desk.root / "tools")
    assert desk.sync.folder_names()[1] == [] and "tools" in desk.sync.folder_names()[0] and desk.shelf.sent() == []


def test_the_folders_there_are(desk: Desk) -> None:
    desk.shelf.projects["4"] = replace(desk.shelf.projects["4"], folder="pages")
    desk.shelf.put("7", folder="tools")
    desk.shelf.put("8", folder="DEMOAPP")
    desk.look()
    here, elsewhere = desk.sync.folder_names()
    assert set(here) == {"demoapp", "my-site", "film-lab", "dev"} and elsewhere == ["pages", "tools"]


def test_of_two_folders_with_one_name_the_operators_choice_stays(desk: Desk) -> None:
    desk.shelf.put("7", folder="demoapp")
    desk.look()
    other = str(desk.root / "old" / "demoapp")
    desk.store.reorder(desk.item("7")["id"], folder=other)
    desk.look()
    assert desk.item("7")["folder"] == other and desk.shelf.sent() == []


def test_it_stands_where_it_did_before_the_first_answer(tmp_path: Path) -> None:
    """Bridge has been started again, and the source is silent."""
    before = Desk(tmp_path)
    for key, place in (("7", "1"), ("8", "4")):
        before.shelf.put(key, place=place)
    before.shelf.put("9", folder="tools")
    before.look()
    after = Desk(tmp_path)
    assert (after.stands("7"), after.stands("8"), after.stands("9")) == (("sort", ""), ("place", "Blog"), ("elsewhere", "tools"))
    assert after.sync.state.kind == "asking" and after.sync.folder_names()[1] == ["tools"]


def test_what_is_taken(desk: Desk) -> None:
    for key in ("7", "8", "9"):
        desk.shelf.put(key, f"Task {key}")
    desk.look()
    order = [i["external_key"] for i in desk.store.list_items()]
    desk.store.update(desk.item("7")["id"], {"status": "in_progress", "default_model": "claude-opus-5-6"})
    desk.shelf.change("7", title="Another title", text="Another text", priority="low", stage="Doing", tags=("new",))
    desk.look()
    item = desk.item("7")
    assert (item["title"], item["body"], item["priority"], item["status"], item["default_model"]) == ("Another title", "Another text", "low", "in_progress", "claude-opus-5-6")
    assert (desk.outside("7")["stage"], desk.outside("7")["tags"]) == ("Doing", ["new"])
    assert [i["external_key"] for i in desk.store.list_items()] == order
    desk.shelf.change("7", done=True)
    desk.look()
    assert desk.item("7")["status"] == "done" and desk.item("7")["completed_at"] is not None
    desk.shelf.change("7", done=False)
    desk.look()
    assert desk.item("7")["status"] == "backlog" and desk.item("7")["completed_at"] is None
    desk.shelf.change("8", folder="demoapp")
    desk.look()
    assert desk.stands("8") == ("folder", "demoapp") and desk.shelf.sent() == []


def test_sorting(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.shelf.put("8", folder="tools")
    desk.look()
    assert desk.sort("7", "DemoApp")["folder"] == str(desk.root / "demoapp") and desk.outside("7")["unsent"] is True
    desk.send()
    assert desk.shelf.sent() == [("7", "demoapp")] and desk.outside("7")["unsent"] is False
    desk.sort("7", "tools")  # only the other computer has it
    assert desk.stands("7") == ("elsewhere", "tools") and desk.item("7")["folder"] is None
    desk.send()
    desk.sort("7", "")
    desk.send()
    assert desk.shelf.sent()[1:] == [("7", "tools"), ("7", "")] and desk.stands("7") == ("sort", "")
    desk.look()
    desk.send()
    assert len(desk.shelf.sent()) == 3


def test_a_sorting_that_makes_no_sense(desk: Desk) -> None:
    desk.shelf.put("7", place="2")
    desk.look()
    with pytest.raises(ValueError, match=r"^Bridge knows no folder called 'x'\.$"):
        desk.sort("7", "x")
    with pytest.raises(ValueError, match=r"^Its project Website belongs to this folder\.$"):
        desk.sort("7", "")
    desk.shelf.put("8", place="4")
    desk.look()
    with pytest.raises(ValueError, match=r"^This task lies in the project Blog\.$"):
        desk.sort("8", "")
    own = desk.store.create(title="Made here")
    with pytest.raises(ValueError, match=r"^This task is not from elsewhere\.$"):
        desk.sync.sort(own["id"], "demoapp")
    desk.send()
    assert desk.shelf.sent() == [] and desk.stands("7") == ("folder", "my-site")


@pytest.mark.parametrize(("place", "home"), [("2", ("folder", "my-site")), ("3", ("folder", "film-lab")), ("4", ("place", "Blog"))])
@pytest.mark.parametrize("wrong", ["demoapp", "tools"])
@pytest.mark.parametrize("sent", [True, False])
def test_out_of_a_wrong_folder_again(desk: Desk, place: str, home: tuple[str, str], wrong: str, sent: bool) -> None:
    """A task of a sub-project that was sorted into the wrong folder goes back to where its project puts it."""
    desk.shelf.put("7", place=place)
    desk.shelf.put("8", folder="tools")  # so that this folder is known
    desk.look()
    assert desk.stands("7") == home
    desk.sort("7", wrong)
    if sent:
        desk.send()
    desk.sort("7", "")
    desk.send()
    assert desk.shelf.tasks["7"].folder == "" and desk.outside("7")["unsent"] is False
    desk.look()
    assert desk.stands("7") == home


def test_both_sides_sorted(desk: Desk) -> None:
    for key in ("7", "8"):
        desk.shelf.put(key)
    desk.look()
    desk.sort("7", "demoapp")
    desk.sort("8", "demoapp")
    desk.shelf.change("7", folder="my-site")
    desk.shelf.change("8", folder="Demoapp")
    desk.send()
    assert desk.shelf.sent() == [] and desk.stands("7") == ("folder", "my-site") and desk.stands("8") == ("folder", "demoapp")
    assert desk.outside("7")["unsent"] is desk.outside("8")["unsent"] is False


def test_another_choice_while_the_first_is_on_its_way(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    desk.sort("7", "demoapp")
    desk.shelf.meanwhile["set_folder"] = lambda: desk.sort("7", "my-site")
    desk.send()
    assert desk.stands("7") == ("folder", "my-site") and desk.outside("7")["unsent"] is True
    desk.send()
    assert desk.shelf.sent() == [("7", "demoapp"), ("7", "my-site")]


def test_a_choice_during_a_look(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    desk.shelf.meanwhile["open_tasks"] = lambda: desk.sort("7", "demoapp")
    desk.look()
    assert desk.stands("7") == ("folder", "demoapp") and desk.shelf.sent() == [("7", "demoapp")]


def test_not_among_the_open_ones(desk: Desk) -> None:
    for key, place in (("7", "1"), ("8", "1"), ("9", "4"), ("10", "1")):
        desk.shelf.put(key, place=place)
    desk.look()
    desk.store.update(desk.item("10")["id"], {"status": "archived"})  # hidden by the operator
    del desk.shelf.tasks["7"]
    desk.shelf.change("8", done=True)
    desk.shelf.projects["4"] = replace(desk.shelf.projects["4"], archived=True)
    desk.look()
    assert [(desk.item(k)["status"], desk.outside(k)["gone"]) for k in ("7", "8", "9", "10")] == [("archived", True), ("done", False), ("archived", True), ("archived", False)]
    writes = desk.store.writes
    desk.look()
    assert desk.store.writes == writes and desk.shelf.calls.count(("task", "7")) == 1  # it is not asked for again and again
    desk.shelf.put("7", "It is back")
    desk.shelf.projects["4"] = replace(desk.shelf.projects["4"], archived=False)
    desk.look()
    assert [(desk.item(k)["status"], desk.outside(k)["gone"]) for k in ("7", "9", "10")] == [("backlog", False), ("backlog", False), ("archived", False)]


def test_in_a_project_below_an_archived_one(desk: Desk) -> None:
    desk.shelf.projects["5"] = Place("5", "Drafts", "4")
    desk.shelf.put("7", place="5")
    desk.look()
    desk.shelf.projects["4"] = replace(desk.shelf.projects["4"], archived=True)
    desk.shelf.tasks["7"] = replace(desk.shelf.tasks["7"], done=False)
    open_tasks, desk.shelf.open_tasks = desk.shelf.open_tasks, _nothing  # Vikunja leaves these out as well
    desk.look()
    assert desk.item("7")["status"] == "archived" and desk.outside("7")["gone"] is True
    desk.shelf.open_tasks = open_tasks


async def _nothing() -> list[Task]:
    return []


@pytest.mark.parametrize("method", ["places", "open_tasks", "folder_names", "task"])
def test_half_an_answer_counts_for_nothing(desk: Desk, method: str) -> None:
    desk.shelf.put("7")
    desk.shelf.put("8")
    desk.look()
    before, last = [desk.item(k) for k in ("7", "8")], desk.sync.state.at
    desk.shelf.change("7", title="Changed")
    desk.shelf.change("8", done=True)
    desk.shelf.wrong[method] = SILENT
    changes = desk.changes
    desk.look()
    assert [desk.item(k) for k in ("7", "8")] == before
    assert (desk.sync.state.kind, desk.sync.state.said, desk.sync.state.at) == ("silent", "Shelf does not answer.", last) and desk.changes > changes
    desk.shelf.wrong.clear()
    desk.look()
    assert desk.item("7")["title"] == "Changed" and desk.item("8")["status"] == "done" and desk.sync.state.kind == "ok"


def test_silence(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    desk.shelf.wrong[""] = SILENT
    desk.sort("7", "demoapp")
    desk.send()
    desk.sort("7", "my-site")
    for _ in range(3):
        desk.look()
    desk.send()
    assert (desk.outside("7")["unsent"], desk.outside("7")["said"]) == (True, "Shelf does not answer.") and desk.shelf.sent() == []
    desk.shelf.wrong.clear()
    desk.look()
    desk.send()
    assert desk.shelf.sent() == [("7", "my-site")] and (desk.outside("7")["unsent"], desk.outside("7")["said"]) == (False, "")


def test_a_look_is_always_answered(desk: Desk) -> None:
    """The page says that it asks until it hears something, so it has to hear also that nothing is new."""
    desk.shelf.wrong[""] = SILENT
    desk.look()
    before = desk.changes
    desk.look()
    assert desk.changes == before + 1
    desk.send()
    assert desk.changes == before + 2  # after a silence this is a look too


def test_a_change_that_arrived_without_an_answer(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    desk.sort("7", "demoapp")
    desk.shelf.wrong["set_folder"] = SILENT
    desk.send()
    desk.shelf.wrong.clear()
    desk.shelf.change("7", folder="demoapp")
    desk.look()
    assert desk.shelf.sent() == [("7", "demoapp")] and desk.outside("7")["unsent"] is False


def test_a_key_that_runs_out(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    desk.shelf.wrong[""] = REFUSED
    desk.sort("7", "demoapp")
    desk.look()
    assert (desk.sync.state.kind, desk.sync.state.said) == ("key", "Shelf refuses the key.") and desk.item("7")["status"] == "backlog"
    desk.shelf.wrong.clear()
    desk.look()
    assert desk.sync.state.kind == "ok" and desk.shelf.sent() == [("7", "demoapp")]


@pytest.mark.parametrize("wrong", [NotAllowed("The key may not read tags."), SourceError("Shelf has 2,000 open tasks for Bridge, and it takes at most 1,000.")])
def test_what_only_the_operator_can_change_is_said_as_it_is(desk: Desk, wrong: Exception) -> None:
    desk.shelf.wrong["folder_names"] = wrong
    desk.look()
    assert (desk.sync.state.kind, desk.sync.state.said) == ("key", str(wrong))


def test_refused_for_good(desk: Desk) -> None:
    for key in ("7", "8"):
        desk.shelf.put(key)
    desk.look()
    desk.sort("7", "demoapp")
    desk.sort("8", "demoapp")
    desk.shelf.wrong["set_folder"] = NotTaken("Shelf says: no")
    desk.send()
    assert (desk.outside("7")["unsent"], desk.outside("7")["said"]) == (True, "Shelf says: no") and desk.sync.state == replace(desk.sync.state, kind="ok", said="")
    assert len(desk.shelf.sent()) == 2  # one that is refused does not hold up the next
    desk.shelf.wrong.clear()
    desk.look()
    desk.send()
    assert len(desk.shelf.sent()) == 2
    desk.sort("7", "my-site")
    desk.send()
    assert desk.shelf.sent()[2:] == [("7", "my-site")] and desk.outside("7")["said"] == ""
    desk.sync.retry()
    desk.send()
    assert desk.shelf.sent()[3:] == [("8", "demoapp")]


def test_a_permission_that_is_missing(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    desk.sort("7", "demoapp")
    desk.shelf.wrong["set_folder"] = NotAllowed("The key may not set tags.")
    desk.send()
    assert (desk.sync.state.kind, desk.sync.state.said, desk.outside("7")["said"]) == ("ok", "The key may not set tags.", "The key may not set tags.")
    desk.look()
    assert (desk.sync.state.kind, desk.sync.state.said) == ("ok", "The key may not set tags.") and len(desk.shelf.sent()) == 1
    desk.shelf.wrong.clear()
    desk.use(desk.shelf)  # with a new key
    desk.look()
    assert desk.sync.state.said == "" and len(desk.shelf.sent()) == 2 and desk.outside("7")["unsent"] is False


def test_a_project_that_is_gone(desk: Desk) -> None:
    for key in ("7", "8", "9", "10", "11"):
        desk.shelf.put(key, place="2")
    desk.shelf.put("12")
    desk.look()
    desk.store.update(desk.item("11")["id"], {"status": "archived"})
    gone = desk.shelf.projects.pop("2")
    desk.look()
    assert (desk.sync.state.kind, desk.sync.state.said) == ("lost", "Bridge can no longer see the project Website. Its 4 tasks stay as they are here. Click to put them away.")
    assert [desk.item(k)["status"] for k in ("7", "8", "9", "10", "11", "12")] == ["backlog"] * 4 + ["archived", "backlog"] and ("task", "7") not in desk.shelf.calls
    desk.sync.retry()
    assert [(desk.item(k)["status"], desk.outside(k)["gone"]) for k in ("7", "11", "12")] == [("archived", True), ("archived", False), ("backlog", False)]
    assert desk.sync.state.kind == "ok"
    desk.look()
    assert desk.sync.state.kind == "ok"
    desk.shelf.projects["2"] = gone
    desk.look()
    assert [desk.item(k)["status"] for k in ("7", "8", "9", "10", "11")] == ["backlog"] * 4 + ["archived"]


def test_one_that_is_brought_back_during_a_look(desk: Desk) -> None:
    for key in ("7", "8"):
        desk.shelf.put(key)
    desk.look()
    number = desk.item("7")["id"]
    desk.store.update(number, {"status": "archived"})
    for key in ("7", "8"):
        desk.shelf.change(key, done=True)
    desk.shelf.meanwhile["task"] = lambda: desk.store.update(number, {"status": "backlog"})  # while it asks for the other one
    desk.look()
    assert desk.sync.state.kind == "ok" and desk.item("7")["status"] == "backlog"  # its project is there, so it is not lost
    desk.look()
    assert desk.item("7")["status"] == "done"


def test_many_new_tasks_do_not_hold_up_the_others(desk: Desk) -> None:
    """Each one waits for the disk. A chat must get its turn in between."""
    for n in range(60):
        desk.shelf.put(str(n), f"Task {n}")
    turns, seen, add = 0, set(), desk.store.add_outside

    def noted(*args: Any, **kwargs: Any) -> dict[str, Any]:
        seen.add(turns)
        return add(*args, **kwargs)

    desk.store.add_outside = noted

    async def others() -> None:
        nonlocal turns
        while True:
            turns += 1
            await asyncio.sleep(0)

    async def both() -> None:
        busy = asyncio.create_task(others())
        await desk.sync.look()
        busy.cancel()

    asyncio.run(both())
    assert len(seen) == 60 and [i["title"] for i in desk.store.list_items()] == [f"Task {n}" for n in reversed(range(60))]


def test_more_projects_that_are_gone(desk: Desk) -> None:
    desk.shelf.put("7", place="2")
    desk.look()
    kept = dict(desk.shelf.projects)
    del desk.shelf.projects["2"]
    desk.look()
    assert desk.sync.state.said == "Bridge can no longer see the project Website. Its task stays as it is here. Click to put it away."
    desk.shelf.projects = kept
    desk.shelf.put("8", place="4")
    desk.look()
    desk.shelf.projects = {}
    desk.look()
    assert desk.sync.state.said == "Bridge can no longer see the projects Blog and Website. Their 2 tasks stay as they are here. Click to put them away."


def test_one_task_after_a_turn(desk: Desk) -> None:
    for key in ("7", "8"):
        desk.shelf.put(key)
    desk.look()
    at = desk.sync.state.at
    desk.shelf.calls.clear()
    desk.shelf.change("7", done=True)
    del desk.shelf.tasks["8"]
    desk.look("7", "8", "99")
    assert sorted(desk.shelf.calls) == [("task", "7"), ("task", "8")]
    assert desk.item("7")["status"] == "done" and desk.item("8")["status"] == "backlog"  # whether it is gone, the next full look tells
    assert desk.sync.state.at == at


def test_two_addresses_are_two_sources(desk: Desk) -> None:
    one, two = desk.shelf, Shelf("s 2")
    one.put("7", "In the first")
    two.put("7", "In the second")
    desk.look()
    one.wrong[""] = SILENT
    desk.sort("7", "demoapp")
    desk.send()
    first = desk.item("7")
    desk.use(two)
    desk.look()
    desk.send()
    assert two.sent() == [] and [i["title"] for i in desk.store.list_items()] == ["In the second"]
    with pytest.raises(ValueError, match=r"^This task is from another address\.$"):
        desk.sync.sort(first["id"], "my-site")
    assert desk.sync.outside(first)["section"] == {"kind": "folder", "name": "demoapp"} and desk.sync.outside(first)["fixed"] == ["title", "body", "priority", "done"]
    one.wrong.clear()
    desk.use(one)
    desk.look()
    assert one.sent() == [("7", "demoapp")]


def test_one_task_that_the_source_cannot_give(desk: Desk) -> None:
    """It answers for this one with an error of its own, again and again. All others go on (they used to wait too)."""
    for key in ("7", "8", "9"):
        desk.shelf.put(key)
    desk.look()
    for key in ("7", "8"):
        desk.shelf.change(key, done=True)
    ask, tell = desk.shelf.task, desk.shelf.set_folder

    async def task(key: str) -> Task | None:
        if key == "7":
            raise NotNow("Shelf does not answer.")
        return await ask(key)

    async def set_folder(task: Task, name: str) -> Task:
        if task.key == "9":
            raise NotNow("Shelf does not answer.")
        return await tell(task, name)

    desk.shelf.task, desk.shelf.set_folder = task, set_folder
    desk.look()
    assert (desk.sync.state.kind, desk.item("7")["status"], desk.item("8")["status"]) == ("ok", "backlog", "done")
    for key in ("10", "11"):
        desk.shelf.put(key)
    desk.look()
    for key in ("9", "10", "11"):
        desk.sort(key, "demoapp")
    desk.send()
    assert desk.shelf.sent() == [("10", "demoapp"), ("11", "demoapp")] and desk.outside("9")["unsent"] is True
    assert (desk.sync.state.kind, desk.sync.state.said) == ("silent", "Shelf does not answer.")
    desk.shelf.task, desk.shelf.set_folder = ask, tell
    desk.look()
    assert desk.sync.state.kind == "ok" and desk.outside("9")["unsent"] is False and desk.item("7")["status"] == "done"


def test_a_failure_that_nobody_expected_is_said(desk: Desk) -> None:
    """The Backlog must not go on as if it were up to date."""
    desk.shelf.put("7")
    desk.look()
    at, changes = desk.sync.state.at, desk.changes
    desk.sort("7", "demoapp")
    desk.shelf.wrong["open_tasks"] = RuntimeError("something new")

    async def a_while() -> None:
        async def window() -> None: ...

        running = asyncio.create_task(desk.sync.run(window))
        async with asyncio.timeout(15):
            while desk.sync.state.kind != "failed":
                await asyncio.sleep(0.01)
        running.cancel()

    asyncio.run(a_while())
    assert (desk.sync.state.kind, desk.sync.state.at) == ("failed", at) and "take over" in desk.sync.state.said and desk.changes > changes
    assert desk.outside("7")["said"] == desk.sync.state.said
    desk.shelf.wrong.clear()
    desk.look()
    assert desk.sync.state.kind == "ok" and desk.sync.state.said == "" and desk.shelf.sent() == [("7", "demoapp")]


def test_a_refusal_by_a_source_that_was_replaced_meanwhile(desk: Desk) -> None:
    """The operator enters a new key while the old one is refused. The new one has not been asked yet."""
    desk.shelf.put("7")
    desk.look()
    desk.sort("7", "demoapp")
    new = Shelf()
    new.tasks = desk.shelf.tasks

    async def refuse(task: Task, name: str) -> Task:
        desk.sync.use(new, {})
        raise NotAllowed("The key may not set tags.")

    desk.shelf.set_folder = refuse
    desk.send()
    assert desk.outside("7")["said"] == ""
    desk.look()
    assert new.sent() == [("7", "demoapp")] and desk.sync.state.said == ""


def test_the_folders_are_worked_out_once_in_a_look(tmp_path: Path) -> None:
    """It was once for each task of a sub-project."""
    asked: list[int] = []
    desk = Desk(tmp_path)
    desk.sync = TaskSync(desk.store, FolderNames(lambda: asked.append(1) or desk.pinned, list), lambda: None)
    desk.use(desk.shelf)
    for n in range(30):
        desk.shelf.put(str(n), place="4")
    desk.look()
    asked.clear()
    desk.look()
    assert len(asked) <= 2  # to look beside them, and to know their names


def test_another_source_while_one_is_asked(desk: Desk) -> None:
    desk.shelf.put("7", "In the first")
    desk.shelf.meanwhile["open_tasks"] = lambda: desk.sync.use(None, None)
    desk.look()
    assert desk.store.outside("s 1") == [] and desk.sync.state.kind == "off"


def test_a_source_that_takes_nothing(tmp_path: Path) -> None:
    desk = Desk(tmp_path, Shelf(takes=()))
    desk.shelf.put("7")
    desk.look()
    desk.sort("7", "demoapp")
    desk.send()
    desk.shelf.change("7", folder="my-site", title="New")
    desk.look()
    assert desk.stands("7") == ("folder", "demoapp") and desk.item("7")["title"] == "New" and desk.shelf.sent() == []
    assert desk.outside("7")["unsent"] is False


def test_without_a_source(desk: Desk) -> None:
    desk.shelf.put("7")
    desk.look()
    calls = len(desk.shelf.calls)
    desk.use(None)
    desk.look()
    desk.send()
    assert len(desk.shelf.calls) == calls and desk.sync.state.kind == "off" and desk.store.list_items() == []
    desk.use(desk.shelf)
    assert [i["external_key"] for i in desk.store.list_items()] == ["7"]
