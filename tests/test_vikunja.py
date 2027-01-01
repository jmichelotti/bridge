"""Vikunja, as Bridge reads it and tags its tasks (ON-047).

The first part runs against the stand-in of `tests/vikunja_double.py`, and against a real one where its address is given:

    docker run -d --rm --name throwaway -p 127.0.0.1:34560:3456 --tmpfs /db:uid=1000 --tmpfs /app/vikunja/files:uid=1000 \\
        -e VIKUNJA_SERVICE_SECRET=anything -e VIKUNJA_SERVICE_PUBLICURL=http://127.0.0.1:34560/ -e VIKUNJA_RATELIMIT_NOAUTHLIMIT=9999 \\
        -e VIKUNJA_DATABASE_TYPE=sqlite -e VIKUNJA_DATABASE_PATH=/db/vikunja.db vikunja/vikunja:2.7.1
    BRIDGE_TEST_VIKUNJA=http://127.0.0.1:34560 uv run pytest -q tests/test_vikunja.py

It has to be on this computer and let people sign up, which one in use does not: every test is an owner of its own, who
makes a bot, shares a project with it, and gives it a key with exactly the permissions that the operator is asked for.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
import urllib.error
import urllib.request
from collections.abc import Coroutine, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from bridge import vikunja
from bridge.tasksource import KeyProblem, Keys, NoAnswer, NotAllowed, NotNow, NotTaken, SourceError
from bridge.vikunja import Vikunja, check_address
from tests.vikunja_double import PERMISSIONS, Double

REAL = os.environ.get("BRIDGE_TEST_VIKUNJA", "").rstrip("/")


class RealOwner:
    """Somebody who has just signed up at a real Vikunja. Has the same methods as the stand-in."""

    def __init__(self, address: str) -> None:
        assert urlsplit(address).hostname == "127.0.0.1", "only a Vikunja on this computer, made for these tests"
        self.url, self._token = address, ""
        me = {"username": "owner" + secrets.token_hex(5), "password": secrets.token_hex(16)}
        self.me = self.ask("POST", "/register", {**me, "email": me["username"] + "@example.org"})["id"]
        self._token = self.ask("POST", "/login", me)["token"]
        self._bot = self.ask("POST", "/user/bots", {"username": "bot-" + secrets.token_hex(5), "name": "Bridge"})
        wants = {"title": "test", "owner_id": self._bot["id"], "permissions": PERMISSIONS, "expires_at": "2099-01-01T00:00:00Z"}
        self.key = self.ask("POST", "/tokens", wants)["token"]
        self._boards: dict[str, tuple[int, dict[str, int]]] = {}

    def ask(self, method: str, path: str, body: Any = None, key: str | None = None) -> Any:
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key or self._token}"}
        request = urllib.request.Request(f"{self.url}/api/v2{path}", None if body is None else json.dumps(body).encode(), headers, method=method)
        for left in (2, 1, 0):
            try:
                with urllib.request.urlopen(request, timeout=10) as answer:
                    said = answer.read()
                break
            except urllib.error.HTTPError as no:  # "database is locked": 2.7.0 is still writing down the change before this one
                if no.code != 500 or not left:
                    raise
                time.sleep(0.2)
        return json.loads(said) if said else None

    def project(self, title: str, parent: str | None = None, description: str = "", shared: bool = True) -> str:
        made = self.ask("POST", "/projects", {"title": title, "description": description, "parent_project_id": int(parent or 0)})
        key = str(made["id"])
        view = next(v["id"] for v in made["views"] if v["view_kind"] == "kanban")
        buckets = self.ask("GET", f"/projects/{key}/views/{view}/buckets")["items"]
        self._boards[key] = view, {b["title"]: b["id"] for b in buckets}
        if shared and parent is None:
            self.ask("POST", f"/projects/{key}/users", {"username": self._bot["username"], "permission": 1})
        return key

    def archive(self, project: str, title: str) -> None:
        self.ask("PUT", f"/projects/{project}", {"title": title, "is_archived": True})

    def task(self, project: str, **fields: Any) -> str:
        done = fields.pop("done", False)
        key = str(self.ask("POST", f"/projects/{project}/tasks", fields)["id"])
        if done:
            self.close(key)
        return key

    def close(self, task: str) -> None:
        self.ask("PUT", "/tasks/bulk", {"task_ids": [int(task)], "fields": ["done"], "values": {"done": True}})

    def move(self, task: str, column: str) -> None:
        view, buckets = self._boards[str(self.raw(task)["project_id"])]
        project = self.raw(task)["project_id"]
        self.ask("PUT", f"/projects/{project}/views/{view}/buckets/{buckets[column]}/tasks", {"task_id": int(task)})

    def labels(self) -> list[str]:
        return [label["title"] for label in self.ask("GET", "/labels")["items"] or []]

    def make_label(self, title: str) -> int:
        return self.ask("POST", "/labels", {"title": title})["id"]

    def label(self, task: str, title: str) -> None:
        there = {label["title"]: label["id"] for label in self.ask("GET", "/labels")["items"] or []}
        self.ask("POST", f"/tasks/{task}/labels", {"label_id": there.get(title) or self.make_label(title)})

    def unlabel(self, task: str, title: str) -> None:
        for label in self.raw(task)["labels"]:
            if label["title"] == title:
                self.ask("DELETE", f"/tasks/{task}/labels/{label['id']}")

    def full_task(self, project: str) -> str:
        """One with everything a task can have."""
        dates = {"start_date": "2027-01-01T08:00:00Z", "due_date": "2027-01-05T08:00:00Z", "end_date": "2027-01-06T08:00:00Z"}
        rest = {"repeat_after": 86400, "hex_color": "ff8800", "percent_done": 0.5, "priority": 3, "reminders": [{"reminder": "2027-01-04T08:00:00Z"}]}
        key = self.task(project, title="Water the plants", description="<p>All of <em>them</em></p>", **dates, **rest)
        self.ask("POST", f"/tasks/{key}/assignees", {"user_id": self.me})
        self.ask("POST", f"/tasks/{key}/comments", {"comment": "<p>The big one too</p>"})
        self.ask("POST", f"/tasks/{key}/relations", {"other_task_id": int(self.task(project, title="Buy a can")), "relation_kind": "related"})
        self.label(key, "home")
        self.label(key, "weekly")
        self.move(key, "Doing")
        return key

    def raw(self, task: str) -> dict[str, Any]:
        return self.ask("GET", f"/tasks/{task}?expand=buckets")


@dataclass
class There:
    loop: asyncio.AbstractEventLoop
    owner: Any
    vikunja: Vikunja
    keys: Keys

    def run(self, coroutine: Coroutine[Any, Any, Any]) -> Any:
        return self.loop.run_until_complete(coroutine)


@pytest.fixture(params=["stand-in", "real"] if REAL else ["stand-in"])
def there(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[There]:
    if request.param == "real" and "double" in request.fixturenames:
        pytest.skip("only the stand-in can be made to fail")
    with asyncio.Runner() as runner:
        loop, double = runner.get_loop(), Double()
        owner = RealOwner(REAL) if request.param == "real" else double
        runner.run(double.start())
        keys = Keys(tmp_path / "sources")
        keys.save("vikunja", owner.url, owner.key)
        made = Vikunja(keys)
        try:
            yield There(loop, owner, made, keys)
        finally:
            runner.run(made.close())
            runner.run(double.stop())


@pytest.fixture
def double(there: There) -> Double:
    return there.owner


# ---- what holds for both ----


def test_open_tasks(there: There) -> None:
    dev = there.owner.project("Dev")
    sub = there.owner.project("Website", parent=dev, description="<p>All about it</p><p>folder: my_site</p>")
    there.owner.task(dev, title="Speed up the export", description="<p>It takes <strong>40</strong> seconds.</p>", priority=5)
    two = there.owner.task(sub, title="Second")
    there.owner.move(two, "Doing")
    there.owner.label(two, "/Demoapp")
    there.owner.label(two, "urgent")
    there.owner.task(dev, title="Old", done=True)
    tasks = {t.title: t for t in there.run(there.vikunja.open_tasks())}
    assert set(tasks) == {"Speed up the export", "Second"}
    first, second = tasks["Speed up the export"], tasks["Second"]
    assert (first.text, first.priority, first.stage, first.folder, first.done) == ("It takes **40** seconds.", "urgent", "", "", False)
    assert first.url == f"{there.owner.url}/tasks/{first.key}" and abs(first.made - time.time()) < 60
    assert (second.key, second.stage, second.place, second.folder, second.tags) == (two, "Doing", sub, "Demoapp", ("urgent",))
    places = {p.title: p for p in there.run(there.vikunja.places())}
    assert (places["Dev"].key, places["Dev"].parent, places["Website"].parent, places["Website"].folder) == (dev, None, dev, "my_site")


@pytest.mark.parametrize(
    ("description", "folder"),
    [
        ("<p>About<br>Folder:  demo_app <br>more</p>", "demo_app"),
        ("<p>folder: /demo-app</p>", "demo-app"),
        ("<p>The folder: demoapp is meant</p>", ""),
        ("<p>folder:</p>", ""),
        ("", ""),
    ],
)
def test_the_folder_of_a_project(there: There, description: str, folder: str) -> None:
    dev = there.owner.project("Dev", description=description)
    assert [p.folder for p in there.run(there.vikunja.places()) if p.key == dev] == [folder]


@pytest.mark.parametrize(("there_is", "here"), [(0, None), (1, "low"), (2, "medium"), (3, "high"), (4, "urgent"), (5, "urgent"), (9, "urgent"), (2**40, "urgent"), (-1, None)])
def test_priorities(there: There, there_is: int, here: str | None) -> None:
    there.owner.task(there.owner.project("Dev"), title="x", priority=there_is)
    assert [t.priority for t in there.run(there.vikunja.open_tasks())] == [here]


@pytest.mark.parametrize(
    ("typed", "text"),
    [
        ("<p>See https://example.org/a_b_c and my_file</p>", "See https://example.org/a_b_c and my\\_file"),  # an address that a chat can open
        ("<p>a &lt; b and c &gt; d</p>", "a < b and c > d"),
        ("<p>&gt; no quotation</p><p>x</p>", "\\> no quotation\n\nx"),
        ("<p><code>x &lt; &amp;lt; a_b</code> &lt; 2</p>", "`x < &lt; a_b` < 2"),  # what is code stays as it is
    ],
)
def test_a_text_can_be_read(there: There, typed: str, text: str) -> None:
    """Vikunja's Markdown has a backslash before each `_` and writes `<` as `&lt;`, for a program and not for a reader."""
    there.owner.task(there.owner.project("Dev"), title="x", description=typed)
    assert there.run(there.vikunja.open_tasks())[0].text == text


def test_whether_vikunja_is_there(there: There) -> None:
    there.run(there.vikunja.greet())
    for path in ("/projects/1/4", "/login"):  # what a browser shows, and where Vikunja answers with its page
        with pytest.raises(SourceError, match=r"^There is no Vikunja at this address\. ") as no:
            there.run(Vikunja(there.keys, there.owner.url + path).greet())
        assert not isinstance(no.value, NoAnswer)


def test_a_greeting_has_no_key(there: There, double: Double) -> None:
    there.run(there.vikunja.greet())
    assert double.calls == ["GET /info"] and double.key not in str(double.heard)
    double.fail("GET /info", 302)
    with pytest.raises(SourceError, match="leads to another one"):
        there.run(there.vikunja.greet())
    for how in ("rubbish", 404, "another shape"):
        double.fail("GET /info", how)
        with pytest.raises(SourceError, match="There is no Vikunja at this address"):
            there.run(there.vikunja.greet())
    for how in ("drop", 502):
        double.fail("GET /info", how, 2)
        with pytest.raises(NoAnswer):
            there.run(there.vikunja.greet())
        double._failing.clear()
    with pytest.raises(NoAnswer):
        there.run(Vikunja(there.keys, "https://no address.example").greet())


def test_a_folder_tag_touches_nothing_else(there: There) -> None:
    full = there.owner.full_task(there.owner.project("Dev"))
    before = there.owner.raw(full)
    run, source = there.run, there.vikunja
    task = run(source.set_folder(run(source.task(full)), "demoapp"))
    assert task.folder == "demoapp" and run(source.folder_names()) == ["demoapp"]
    task = run(source.set_folder(task, "DEMOAPP"))  # the tag that is there, and no second one
    assert task.folder == "demoapp" and run(source.folder_names()) == ["demoapp"]
    task = run(source.set_folder(task, "tools"))
    assert task.folder == "tools"
    task = run(source.set_folder(task, ""))
    assert (task.folder, task.tags) == ("", ("home", "weekly"))
    after = there.owner.raw(full)
    assert before["assignees"] and before["reminders"] and before["related_tasks"]
    assert {name for name in before if before[name] != after[name]} <= {"updated"}


def test_two_folder_tags(there: There) -> None:
    dev = there.owner.project("Dev")
    for title in ("/older", "/newer"):
        there.owner.make_label(title)
    key = there.owner.task(dev, title="x")
    for title in ("/newer", "/older"):  # which one was put on first does not matter
        there.owner.label(key, title)
    task = there.run(there.vikunja.task(key))
    assert (task.folder, task.tags) == ("older", ("/newer",))
    assert there.run(there.vikunja.set_folder(task, "")).tags == ()


def test_who_sees_a_tag(there: There) -> None:
    key = there.owner.task(there.owner.project("Dev"), title="x")
    there.owner.make_label("/Demoapp")
    task = there.run(there.vikunja.set_folder(there.run(there.vikunja.task(key)), "demoapp"))
    assert task.folder == "Demoapp" and there.owner.labels() == ["/Demoapp"]
    there.run(there.vikunja.set_folder(task, "tools"))
    there.run(there.vikunja.set_folder(there.run(there.vikunja.task(key)), ""))
    assert sorted(there.owner.labels()) == ["/Demoapp", "/tools"]  # no task has them, and the owner can still pick them


def test_somebody_else_was_quicker(there: There) -> None:
    """The other computer sorted the same task between Bridge's look and its change."""
    key = there.owner.task(there.owner.project("Dev"), title="x")
    as_it_was = there.run(there.vikunja.task(key))
    there.owner.label(key, "/demoapp")
    task = there.run(there.vikunja.set_folder(as_it_was, "demoapp"))
    assert task.folder == "demoapp"
    there.owner.unlabel(key, "/demoapp")
    assert there.run(there.vikunja.set_folder(task, "")).folder == ""


def test_three_pages(there: There) -> None:
    dev = there.owner.project("Dev")
    made = [there.owner.task(dev, title=f"Task {n}") for n in range(101)]
    assert [t.key for t in there.run(there.vikunja.open_tasks())] == made


def test_an_archived_project(there: There) -> None:
    dev = there.owner.project("Dev")
    old = there.owner.project("Old site", parent=dev)
    key = there.owner.task(old, title="x")
    there.owner.archive(old, "Old site")
    assert {p.title: p.archived for p in there.run(there.vikunja.places())} == {"Dev": False, "Old site": True}
    assert there.run(there.vikunja.open_tasks()) == []
    assert there.run(there.vikunja.task(key)).place == old  # by its number it can still be seen


def test_a_task_that_is_done_or_gone(there: There) -> None:
    key = there.owner.task(there.owner.project("Dev"), title="x")
    hidden = there.owner.task(there.owner.project("Private", shared=False), title="x")
    there.owner.close(key)
    assert there.run(there.vikunja.task(key)).done is True
    assert there.run(there.vikunja.task(hidden)) is None
    assert there.run(there.vikunja.task("999999")) is None


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PUT", "/tasks/bulk", {"task_ids": [1], "fields": ["title"], "values": {"title": "x"}}),
        ("PUT", "/tasks/1", {"title": "x"}),
        ("DELETE", "/tasks/1", None),
        ("DELETE", "/labels/1", None),
        ("POST", "/projects/1/tasks", {"title": "x"}),
        ("POST", "/tasks/1/comments", {"comment": "x"}),
    ],
)
def test_the_key_can_do_no_more_than_that(there: There, method: str, path: str, body: Any) -> None:
    with pytest.raises(urllib.error.HTTPError) as refused:
        there.run(asyncio.to_thread(RealOwner.ask, there.owner, method, path, body, there.owner.key))
    assert refused.value.code == 401


# ---- when something is wrong ----


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ("https://tasks.example", "https://tasks.example"),
        (" https://tasks.example/ ", "https://tasks.example"),
        ("https://home.example/vikunja/", "https://home.example/vikunja"),
        ("https://tasks.example/api/v1", "https://tasks.example"),
        ("http://127.0.0.1:3456", "http://127.0.0.1:3456"),
        ("http://localhost:3456/", "http://localhost:3456"),
        ("http://[::1]:3456", "http://[::1]:3456"),
    ],
)
def test_an_address(typed: str, kept: str) -> None:
    assert check_address(typed) == kept


@pytest.mark.parametrize(
    "typed",
    ["", "tasks.example", "http://tasks.example", "http://127.0.0.1.example", "ftp://tasks.example", "https://", "https://me:pw@tasks.example", "https://me@tasks.example", "https://tasks.example/?a=b", "https://[", "https://tasks.example:port"],
)
def test_no_address(typed: str) -> None:
    with pytest.raises(ValueError, match=r"^The address "):
        check_address(typed)


def _said(there: There, kind: type[SourceError], coroutine: Coroutine[Any, Any, Any]) -> str:
    with pytest.raises(SourceError) as problem:
        there.run(coroutine)
    assert type(problem.value) is kind, repr(problem.value)
    texts = [repr(problem.value), str(problem.value), repr(problem.value.__cause__), repr(problem.value.__context__)]
    assert not any(there.owner.key in text for text in texts)
    return str(problem.value)


def test_a_key_that_is_refused(there: There, double: Double) -> None:
    double.key = "tk_another"
    for coroutine in (there.vikunja.places(), there.vikunja.open_tasks(), there.vikunja.task("1"), there.vikunja.folder_names()):
        assert _said(there, KeyProblem, coroutine) == "Vikunja refuses the key. It may have run out: enter a new one in Settings."


@pytest.mark.parametrize(
    ("missing", "said"),
    [
        ("labels create", "The key may not make tags."),
        ("tasks_labels create", "The key may not set tags."),
        ("tasks_labels delete", "The key may not take off tags."),
        ("labels read_all", "The key may not read tags."),
        ("tasks read_one", "The key may not read a single task."),
    ],
)
def test_a_permission_that_is_missing(there: There, double: Double, missing: str, said: str) -> None:
    key = double.task(double.project("Dev"), title="x")
    double.label(key, "/old")
    task = there.run(there.vikunja.task(key))
    double.may.remove(missing)
    asked = there.vikunja.task(key) if missing == "tasks read_one" else there.vikunja.set_folder(task, "demoapp")
    assert _said(there, NotAllowed, asked) == said


@pytest.mark.parametrize(("missing", "said"), [("projects read_all", "The key may not read projects."), ("tasks read_all", "The key may not read tasks.")])
def test_a_permission_to_read_that_is_missing(there: There, double: Double, missing: str, said: str) -> None:
    double.may.remove(missing)
    double.project("Dev")
    assert _said(there, NotAllowed, there.vikunja.places() if "projects" in missing else there.vikunja.open_tasks()) == said


@pytest.mark.parametrize("status", [400, 403, 404, 422])
def test_a_change_that_is_refused(there: There, double: Double, status: int) -> None:
    key = double.task(double.project("Dev"), title="x")
    task = there.run(there.vikunja.task(key))
    double.fail("POST /labels", status, said="Not a good\nname. " + "x" * 300)
    said = _said(there, NotTaken, there.vikunja.set_folder(task, "demoapp"))
    assert said.startswith("Vikunja says: Not a good name. xxx") and len(said) <= 220


@pytest.mark.parametrize("how", [500, 502, 429, "hang", "drop", "rubbish", "another shape"])
@pytest.mark.parametrize("call", ["GET /projects", "GET /tasks"])
def test_no_answer(there: There, double: Double, monkeypatch: pytest.MonkeyPatch, how: int | str, call: str) -> None:
    monkeypatch.setattr(vikunja, "TIMEOUT", 0.2 if how == "hang" else 30.0)
    double.task(double.project("Dev"), title="x")
    double.fail(call, how, 9)  # a request that only reads is sent once more when the connection breaks off
    kind = NotNow if how in (500, 502) else NoAnswer  # an error of its own can be for this one request alone
    assert _said(there, kind, there.vikunja.places() if call == "GET /projects" else there.vikunja.open_tasks()) == "Vikunja does not answer."


def test_whether_a_change_can_have_arrived(there: There, double: Double) -> None:
    task = there.run(there.vikunja.task(double.task(double.project("Dev"), title="x")))
    double.fail("POST /labels", "drop")
    with pytest.raises(NoAnswer) as problem:
        there.run(there.vikunja.set_folder(task, "demoapp"))
    assert problem.value.begun is True
    there.run(double.stop())
    with pytest.raises(NoAnswer) as problem:
        there.run(there.vikunja.set_folder(task, "demoapp"))
    assert problem.value.begun is False


def test_a_page_that_fails_is_no_answer_at_all(there: There, double: Double) -> None:
    dev = double.project("Dev")
    for n in range(60):
        double.task(dev, title=f"Task {n}")
    double.fail("GET /tasks", 500, after=1)
    _said(there, NotNow, there.vikunja.open_tasks())


def test_an_address_that_leads_elsewhere(there: There, double: Double) -> None:
    double.fail("GET /projects", 302)
    assert _said(there, SourceError, there.vikunja.places()) == "This address leads to another one. Enter that one in Settings."
    assert double.calls == ["GET /projects"]


def test_more_than_bridge_takes(there: There, double: Double, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vikunja, "MOST", 60)
    dev = double.project("Dev")
    for n in range(61):
        double.task(dev, title=f"Task {n}")
    assert _said(there, SourceError, there.vikunja.open_tasks()) == "Vikunja has 61 open tasks for Bridge, and it takes at most 60."


def test_a_board_without_a_first_column(there: There, double: Double) -> None:
    dev = double.project("Dev")
    double.projects[dev]["views"][0]["default_bucket_id"] = 0
    begun = double.task(dev, title="Begun")
    double.move(begun, "Doing")
    double.task(dev, title="New")
    assert {t.title: t.stage for t in there.run(there.vikunja.open_tasks())} == {"Begun": "Doing", "New": ""}


def test_the_key_goes_only_where_it_belongs(there: There, double: Double, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    other = Double()
    there.run(other.start())
    try:
        elsewhere = Vikunja(there.keys, other.url)
        assert _said(there, KeyProblem, elsewhere.places()) == "The key was entered for another address. Enter the one for this address in Settings."
        assert other.calls == [] and other.heard == []
        there.keys.save("vikunja", other.url, other.key)
        there.run(elsewhere.places())
        _said(there, KeyProblem, there.vikunja.places())
        there.run(elsewhere.close())
    finally:
        there.run(other.stop())
    assert double.calls == [] and all(double.key not in str(heard) for heard in other.heard)
    assert other.heard[0]["Authorization"] == f"Bearer {other.key}" and other.heard[0]["User-Agent"] == "bridge"
    assert double.key not in caplog.text and other.key not in caplog.text


def test_a_filter_is_no_project(there: There, double: Double) -> None:
    """Vikunja lists saved filters and favourites among the projects, with numbers below zero."""
    double.project("Dev")
    double.filters = [{"id": -1, "title": "Favorites"}, {"id": -29, "title": "My Open Tasks"}]
    assert [p.title for p in there.run(there.vikunja.places())] == ["Dev"]


def test_what_it_is_called(there: There) -> None:
    assert there.vikunja.id == f"vikunja {there.owner.url}" and there.vikunja.label == "Vikunja" and there.vikunja.takes == {"folder"}


def test_without_an_address_there_is_no_source(tmp_path: Path) -> None:
    with pytest.raises(KeyProblem):
        Vikunja(Keys(tmp_path))
