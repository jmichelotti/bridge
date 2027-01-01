"""Tasks from elsewhere in the service (ON-047): what a page asks for and gets, with the stand-in for Vikunja."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

import pytest
from aiohttp import test_utils

from bridge import tasksync, vikunja
from bridge.paths import load_settings, save_settings
from tests.test_server import _setup, _ws_call
from tests.vikunja_double import Double


class Page:
    """The connection of a window, and everything it was told."""

    def __init__(self, ws: Any) -> None:
        self._ws, self._numbers = ws, itertools.count()
        self.frames: list[dict[str, Any]] = []

    async def call(self, op: str, **params: Any) -> dict[str, Any]:
        reply, seen = await _ws_call(self._ws, op, f"r{next(self._numbers)}", **params)
        self.frames += [*seen, reply]
        return reply

    async def ok(self, op: str, **params: Any) -> dict[str, Any]:
        reply = await self.call(op, **params)
        assert reply["ok"] is True, reply
        return reply["result"]

    async def refused(self, op: str, **params: Any) -> str:
        reply = await self.call(op, **params)
        assert reply["ok"] is False, reply
        return reply["error"]

    async def backlog(self) -> dict[str, Any]:
        return await self.ok("backlog_list", include_archived=True)

    async def until(self, what: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
        for _ in range(150):
            listed = await self.backlog()
            if what(listed):
                return listed
            await asyncio.sleep(0.02)
        raise AssertionError(listed)

    async def item(self, title: str) -> dict[str, Any]:
        listed = await self.until(lambda b: any(i["title"] == title for i in b["items"]))
        return next(i for i in listed["items"] if i["title"] == title)


class Room:
    def __init__(self, root: Path, manager: Any, client: Any) -> None:
        self.root, self.manager, self.client, self.data = root, manager, client, root / "app"

    @contextlib.asynccontextmanager
    async def page(self) -> AsyncIterator[Page]:
        async with self.client.ws_connect("/ws?token=secret-token") as ws:
            yield Page(ws)

    def folder(self, name: str) -> str:
        """A folder that is pinned."""
        path = self.root / name
        path.mkdir(exist_ok=True)
        kept = load_settings(self.data)["saved_folders"]
        save_settings(self.data, {"saved_folders": [*kept, {"path": str(path)}]})
        return str(path)


@contextlib.asynccontextmanager
async def _bridge(root: Path) -> AsyncIterator[Room]:
    root.mkdir(exist_ok=True)
    app, manager, *_ = _setup(root)
    async with test_utils.TestClient(test_utils.TestServer(app)) as client:
        yield Room(root, manager, client)
    await manager.stop_all()


@contextlib.asynccontextmanager
async def _vikunja() -> AsyncIterator[Double]:
    double = Double()
    await double.start()
    try:
        yield double
    finally:
        await double.stop()


@contextlib.asynccontextmanager
async def _connected(root: Path) -> AsyncIterator[tuple[Room, Page, Double, dict[str, str]]]:
    async with _vikunja() as double, _bridge(root) as room, room.page() as page:
        made = double.examples()
        await page.ok("tasks_connect", kind="vikunja", address=double.url, key=double.key)
        await page.until(lambda b: len(b["items"]) == len(made) and b["source"]["kind"] == "ok")
        yield room, page, double, made


def test_without_a_source_nothing_is_asked(tmp_path: Path) -> None:
    async def run() -> None:
        async with _bridge(tmp_path) as room, room.page() as page:
            made = (await page.ok("backlog_create", title="Made here", folder=str(tmp_path / "demoapp")))["item"]
            assert made["outside"] is None and "external_meta" not in made
            listed = await page.backlog()
            assert listed["source"] is None and [i["title"] for i in listed["items"]] == ["Made here"] and listed["counts"] == {"open_tasks": 1, "total": 1}
            known = await page.ok("tasks_known")
            assert (known["kind"], known["label"], known["address"], known["key"]) == ("vikunja", "Vikunja", None, False)
            assert "tasks labels: create, delete" in known["help"] and "folder: demoapp" in known["help"]
            assert "no task source" in await page.refused("tasks_look")
            assert (await page.ok("backlog_delete", item_id=made["id"])) == {"deleted": True}
            assert not (room.data / "sources").exists()

    asyncio.run(run())


def test_connect(tmp_path: Path) -> None:
    async def run() -> None:
        async with _vikunja() as double, _vikunja() as second, _bridge(tmp_path) as room, room.page() as page:
            double.examples()
            second.task(second.project("Garden"), title="Water the plants")
            assert await page.refused("tasks_connect", kind="jira", address=double.url, key="x") == "Bridge knows no task source called 'jira'."
            assert (await page.refused("tasks_connect", kind="vikunja", address="http://tasks.example", key="x")).startswith("The address has to begin with https://")
            assert await page.refused("tasks_connect", kind="vikunja", address=double.url, key=" ") == "Enter the key too."
            assert (await page.refused("tasks_connect", kind="vikunja", address=double.url, key="tk_wrong")).startswith("Vikunja refuses the key.")
            assert await page.refused("tasks_connect", kind="vikunja", address="http://127.0.0.1:9", key="x") == "Vikunja does not answer."
            double.heard.clear()
            copied = await page.refused("tasks_connect", kind="vikunja", address=double.url + "/projects/1/4", key=double.key)  # as the browser shows it
            assert copied.startswith("There is no Vikunja at this address.") and double.key not in str(double.heard)
            assert not (room.data / "sources").exists() and load_settings(room.data)["task_source"]["on"] is False and (await page.backlog())["source"] is None

            answer = await page.ok("tasks_connect", kind="vikunja", address=double.url + "/", key=f" {double.key}\n")
            assert answer["source"]["label"] == "Vikunja" and answer["source"]["address"] == double.url
            assert answer["source"]["kind"] == "ok" and len(answer["source"]["places"]) == 2  # it has looked already
            listed = await page.until(lambda b: len(b["items"]) == 5 and b["source"]["kind"] == "ok")
            assert any(f.get("type") == "backlog_changed" for f in page.frames)
            source = listed["source"]
            assert abs(source["at"] - time.time()) < 5 and (source["said"], source["takes"], source["first_line"]) == ("", ["folder"], "Take {source} task {key}.")
            assert {p["title"]: p["parent"] for p in source["places"]} == {"Dev": None, "Website": source["main"]} and source["elsewhere"] == ["sample-repo"]
            known = await page.ok("tasks_known")
            assert (known["address"], known["key"]) == (double.url, True)

            assert await page.refused("tasks_connect", kind="vikunja", address=second.url, key="") == "Enter the key too."
            save_settings(room.data, {"task_source": {"place": source["main"]}})
            await page.ok("tasks_connect", kind="vikunja", address=second.url, key=second.key)
            listed = await page.until(lambda b: [i["title"] for i in b["items"]] == ["Water the plants"])
            assert load_settings(room.data)["task_source"]["place"] == ""  # that was a project of the other one
            assert double.key not in str(second.heard) and second.key not in str(double.heard)

    asyncio.run(run())


def test_a_key_that_was_pasted_into_its_file(tmp_path: Path) -> None:
    async def run() -> None:
        async with _vikunja() as double, _bridge(tmp_path) as room, room.page() as page:
            double.examples()
            await page.ok("save_settings", patch={"task_source": {"on": True}})
            source = (await page.backlog())["source"]
            assert (source["kind"], source["said"], source["label"]) == ("key", "There is no key for Vikunja. Enter it in Settings.", "Vikunja")
            await page.ok("save_settings", patch={"task_source": {"on": False}})
            (room.data / "sources").mkdir()
            (room.data / "sources" / "vikunja.json").write_text(json.dumps({"address": double.url, "key": double.key}))
            known = await page.ok("tasks_known")
            assert (known["address"], known["key"]) == (double.url, True)
            await page.ok("save_settings", patch={"task_source": {"on": True}})
            await page.until(lambda b: len(b["items"]) == 5)

    asyncio.run(run())


def test_sorting_reaches_the_source(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (room, page, double, made):
            demoapp, tools = room.folder("demoapp"), room.folder("tools")

            def tags(short: str) -> list[str]:
                return [label["title"] for label in double.raw(made[short])["labels"] or [] if label["title"].startswith("/")]

            async def tagged(short: str, *names: str) -> None:
                await page.until(lambda b: tags(short) == list(names) and not any(i["outside"]["unsent"] for i in b["items"]))

            pages, look = await page.item("Export forgets the last page"), await page.item("Look into this")
            assert pages["outside"]["section"] == {"kind": "sort", "name": ""}
            sorted_ = (await page.ok("tasks_sort", item_id=pages["id"], name="DemoApp"))["item"]
            assert sorted_["folder"] == demoapp and sorted_["outside"]["unsent"] is True
            await tagged("pages", "/demoapp")
            assert await page.refused("tasks_sort", item_id=pages["id"], name="nowhere") == "Bridge knows no folder called 'nowhere'."
            await page.ok("tasks_sort", item_id=pages["id"], name="sample-repo")  # the other computer has it
            await tagged("pages", "/sample-repo")
            await page.ok("tasks_sort", item_id=pages["id"], name="")
            await tagged("pages")

            moved = (await page.ok("backlog_reorder", item_id=look["id"], folder=tools))["item"]
            assert moved["folder"] == tools
            await tagged("look", "/tools")
            await page.ok("backlog_reorder", item_id=look["id"], folder=demoapp, status="ready")
            await tagged("look", "/demoapp")
            await page.ok("backlog_update", item_id=look["id"], patch={"folder": tools})
            await tagged("look", "/tools")
            before = double.calls.count(f"POST /tasks/{made['look']}/labels")
            await page.ok("backlog_reorder", item_id=look["id"], folder=tools)  # only its place in the list
            await page.ok("backlog_reorder", item_id=look["id"], folder=None)
            await tagged("look")
            assert double.calls.count(f"POST /tasks/{made['look']}/labels") == before

            chat = (await page.ok("create", folder=demoapp, harness="fake", options={}))["session_id"]
            other = str(tmp_path / "not-pinned")
            linked = (await page.ok("backlog_link_session", item_id=look["id"], session_id=chat, mark_in_progress=True, folder=other))["item"]
            assert (linked["folder"], linked["status"], len(linked["sessions"])) == (other, "in_progress", 1)
            await tagged("look", "/not-pinned")

            contact = await page.item("New contact page")
            assert contact["outside"]["section"] == {"kind": "place", "name": "Website"}
            for op in ("backlog_reorder", "backlog_update"):
                where = {"folder": None} if op == "backlog_reorder" else {"patch": {"folder": None}}
                await page.ok(op, item_id=contact["id"], **where)  # it is in none
            await page.ok("tasks_sort", item_id=contact["id"], name="tools")
            await tagged("contact", "/tools")
            for op in ("backlog_reorder", "backlog_update", "tasks_sort"):  # each takes it out of that folder again
                where = {"backlog_reorder": {"folder": None}, "backlog_update": {"patch": {"folder": None}}, "tasks_sort": {"name": ""}}[op]
                back = (await page.ok(op, item_id=contact["id"], **where))["item"]
                assert back["folder"] is None and back["outside"]["section"] == {"kind": "place", "name": "Website"}
                await tagged("contact")
                await page.ok("tasks_sort", item_id=contact["id"], name="tools")
                await tagged("contact", "/tools")

    asyncio.run(run())


def test_what_cannot_be_changed_here(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, _double, _made):
            item = await page.item("Speed up the export")
            assert item["outside"]["fixed"] == ["title", "body", "priority", "done"] and item["priority"] == "high"
            for patch in ({"title": "x"}, {"body": "x"}, {"priority": None}, {"status": "done"}, {"status": "ready", "title": "x"}):
                assert await page.refused("backlog_update", item_id=item["id"], patch=patch) == "This is changed in Vikunja."
            assert await page.refused("backlog_reorder", item_id=item["id"], status="done") == "This is changed in Vikunja."
            for name in ("external_source", "external_key", "external_url", "external_meta"):
                assert "where a task comes from" in await page.refused("backlog_update", item_id=item["id"], patch={name: None})
                assert "where a task comes from" in await page.refused("backlog_create", title="x", **{name: "x"})
            assert "stays a task" in await page.refused("backlog_update", item_id=item["id"], patch={"kind": "note"})
            now = await page.item("Speed up the export")
            assert (now["body"], now["priority"], now["status"], now["updated_at"]) == (item["body"], "high", "backlog", item["updated_at"])
            for status in ("ready", "in_progress"):
                changed = await page.ok("backlog_update", item_id=item["id"], patch={"status": status, "title": item["title"], "default_model": "fake-1"})
                assert (changed["item"]["status"], changed["item"]["default_model"]) == (status, "fake-1")
            assert await page.ok("backlog_delete", item_id=item["id"]) == {"hidden": True}
            assert (await page.item("Speed up the export"))["status"] == "archived"
            await page.ok("backlog_update", item_id=item["id"], patch={"status": "backlog"})  # shown again

    asyncio.run(run())


def test_done_there_is_not_opened_again_here(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, double, made):
            double.close(made["look"])
            await page.ok("tasks_look")
            listed = await page.until(lambda b: any(i["status"] == "done" for i in b["items"]))
            item = next(i for i in listed["items"] if i["status"] == "done")
            assert item["title"] == "Look into this"
            assert await page.refused("backlog_update", item_id=item["id"], patch={"status": "ready"}) == "This is changed in Vikunja."
            await page.ok("backlog_update", item_id=item["id"], patch={"status": "archived"})

    asyncio.run(run())


def test_after_a_turn_of_a_linked_chat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasksync, "TURN_SECONDS", 0.05)

    async def run() -> None:
        async with _connected(tmp_path) as (room, page, double, made):
            item = await page.item("Look into this")
            chat = await page.ok("create", folder=room.folder("demoapp"), harness="fake", options={})
            await page.ok("backlog_link_session", item_id=item["id"], session_id=chat["session_id"])
            double.close(made["look"])
            double.calls.clear()
            await page.ok("send", session=chat["session_id"], incarnation=chat["incarnation"], blocks=[{"type": "text", "text": "hi"}])
            await page.until(lambda b: any(i["status"] == "done" for i in b["items"]))
            assert double.calls == [f"GET /tasks/{made['look']}"]

    asyncio.run(run())


def test_it_looks_by_itself_while_a_window_is_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, double, _made):
            monkeypatch.setattr(tasksync, "LOOK_SECONDS", 0.05)
            await page.ok("tasks_look")
            double.task(next(iter(double.projects)), title="Typed on the phone")
            await page.item("Typed on the phone")
        async with _vikunja() as double, _bridge(tmp_path / "second") as room:
            (room.data / "sources").mkdir(parents=True)
            (room.data / "sources" / "vikunja.json").write_text(json.dumps({"address": double.url, "key": double.key}))
            async with room.page() as page:
                await page.ok("save_settings", patch={"task_source": {"on": True}})
                await page.until(lambda b: b["source"]["kind"] == "ok")
            await asyncio.sleep(0.2)
            asked = len(double.calls)
            await asyncio.sleep(0.3)
            assert len(double.calls) - asked <= 3  # one look may have been on its way

    asyncio.run(run())


def test_a_click_tries_again_what_was_refused(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (room, page, double, made):
            room.folder("demoapp")
            double.may.remove("labels create")
            item = await page.item("Look into this")
            await page.ok("tasks_sort", item_id=item["id"], name="demoapp")
            listed = await page.until(lambda b: b["source"]["said"] != "")
            assert (listed["source"]["kind"], listed["source"]["said"]) == ("ok", "The key may not make tags.")
            assert next(i for i in listed["items"] if i["id"] == item["id"])["outside"]["said"] == "The key may not make tags."
            double.may.add("labels create")
            await page.ok("tasks_look")
            await asyncio.sleep(0.2)
            assert not double.raw(made["look"])["labels"]
            await page.ok("tasks_look", again=True)
            listed = await page.until(lambda b: not any(i["outside"]["unsent"] for i in b["items"]))
            assert double.raw(made["look"])["labels"][0]["title"] == "/demoapp" and listed["source"]["said"] == ""

    asyncio.run(run())


def test_a_drop_beside_a_task_that_has_gone(tmp_path: Path) -> None:
    """The page's list can be a moment old. The task goes into the folder all the same, and that is what is said."""

    async def run() -> None:
        async with _connected(tmp_path) as (room, page, double, made):
            demoapp, tools = room.folder("demoapp"), room.folder("tools")
            look, pages = await page.item("Look into this"), await page.item("Export forgets the last page")
            own = (await page.ok("backlog_create", title="Made here", folder=demoapp))["item"]
            moved = (await page.ok("backlog_reorder", item_id=look["id"], folder=demoapp, before_id=pages["id"]))["item"]  # that one is not there
            assert moved["folder"] == demoapp
            await page.until(lambda b: [label["title"] for label in double.raw(made["look"])["labels"] or []] == ["/demoapp"])
            moved = (await page.ok("backlog_reorder", item_id=own["id"], folder=tools, after_id="deleted long ago"))["item"]
            assert moved["folder"] == tools
            before = [i["id"] for i in (await page.backlog())["items"]]
            assert "not found" in await page.refused("backlog_reorder", item_id=own["id"], before_id=look["id"])  # in its own section it stays where it is
            assert [i["id"] for i in (await page.backlog())["items"]] == before

    asyncio.run(run())


def test_writing_while_the_source_is_silent_asks_nobody(tmp_path: Path) -> None:
    """Every half a second that the operator writes in an item is a save."""

    async def run() -> None:
        async with _connected(tmp_path) as (room, page, double, _made):
            demoapp = room.folder("demoapp")
            own = (await page.ok("backlog_create", title="Made here"))["item"]
            look = await page.item("Look into this")
            double.fail("*", 500, 10_000)
            await page.ok("tasks_look")
            await page.until(lambda b: b["source"]["kind"] == "silent")
            await asyncio.sleep(0.1)
            double.calls.clear()
            for n in range(5):
                await page.ok("backlog_update", item_id=own["id"], patch={"body": f"word {n}"})
            await page.ok("backlog_update", item_id=look["id"], patch={"status": "ready"})
            await page.ok("backlog_reorder", item_id=own["id"], folder=demoapp)
            chat = (await page.ok("create", folder=demoapp, harness="fake", options={}))["session_id"]
            await page.ok("backlog_link_session", item_id=own["id"], session_id=chat)
            await asyncio.sleep(0.1)
            assert double.calls == []
            await page.ok("backlog_reorder", item_id=look["id"], folder=demoapp)  # this one has something to send
            await page.until(lambda b: double.calls != [])

    asyncio.run(run())


def test_a_folder_that_is_pinned_is_known_at_once(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, _double, _made):
            notes = await page.item("Sort the notes")
            assert notes["outside"]["section"] == {"kind": "elsewhere", "name": "sample-repo"}
            (tmp_path / "work" / "sample-repo" / ".git").mkdir(parents=True)
            await page.ok("save_settings", patch={"saved_folders": [{"path": str(tmp_path / "work" / "demoapp")}]})  # the other lies beside it
            listed = await page.until(lambda b: next(i for i in b["items"] if i["id"] == notes["id"])["folder"] is not None)
            assert next(i for i in listed["items"] if i["id"] == notes["id"])["folder"] == str(tmp_path / "work" / "sample-repo")

    asyncio.run(run())


def test_a_source_that_does_not_answer_holds_up_nobody(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vikunja, "TIMEOUT", 30.0)

    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, double, _made):
            double.fail("GET /projects", "hang", 99)
            before = double.calls.count("GET /projects")
            await page.ok("tasks_look")
            async with asyncio.timeout(15):
                while double.calls.count("GET /projects") == before:
                    await asyncio.sleep(0.01)
            await page._ws.send_json({"id": "slow", "op": "tasks_connect", "kind": "vikunja", "address": double.url, "key": double.key})
            async with asyncio.timeout(15):
                for _ in range(5):
                    await page.backlog()
            double._over.set()  # the hanging request breaks off now, saying nothing
            listed = await page.until(lambda b: b["source"]["kind"] == "silent")
            assert listed["source"]["said"] == "Vikunja does not answer." and listed["source"]["at"] is not None and len(listed["items"]) == 5
            async with asyncio.timeout(15):
                while not any(f.get("id") == "slow" for f in page.frames):
                    await page.backlog()
                    await asyncio.sleep(0.01)
            assert next(f for f in page.frames if f.get("id") == "slow")["error"] == "Vikunja does not answer."

    asyncio.run(run())


def test_bridge_closes_while_the_source_hangs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tasksync, "PATIENCE", 0.3)

    async def run() -> float:
        async with _connected(tmp_path) as (_room, page, double, _made):
            double.fail("GET /projects", "hang", 99)
            await page.ok("tasks_look")
            await asyncio.sleep(0.1)
            began = time.monotonic()
        return time.monotonic() - began

    assert asyncio.run(run()) < 3


def test_the_key_never_leaves(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    async def run() -> tuple[str, list[dict[str, Any]]]:
        async with _connected(tmp_path) as (room, page, double, _made):
            room.folder("demoapp")
            item = await page.item("Look into this")
            await page.ok("tasks_sort", item_id=item["id"], name="demoapp")
            await page.ok("get_settings")
            await page.ok("tasks_known")
            double.fail("GET /tasks", 500)
            await page.ok("tasks_look", again=True)
            await page.until(lambda b: b["source"]["kind"] == "silent")
            right, double.key = double.key, "tk_another"
            await page.ok("tasks_look", again=True)
            await page.until(lambda b: b["source"]["kind"] == "key")
            await page.refused("tasks_connect", kind="vikunja", address=double.url, key=right)
            return right, page.frames

    key, frames = asyncio.run(run())
    assert key not in json.dumps(frames) and key not in caplog.text
    holding = [p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file() and key.encode() in p.read_bytes()]
    assert holding == ["app/sources/vikunja.json"]


def test_turned_off(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, double, _made):
            await page.ok("backlog_create", title="Made here")
            order = [i["title"] for i in (await page.backlog())["items"]]
            await page.ok("save_settings", patch={"task_source": {"on": False}})
            listed = await page.backlog()
            assert listed["source"] is None and [i["title"] for i in listed["items"]] == ["Made here"] and listed["counts"]["open_tasks"] == 1
            await asyncio.sleep(0.1)
            asked = len(double.calls)
            assert "no task source" in await page.refused("tasks_look")
            await asyncio.sleep(0.1)
            assert len(double.calls) == asked
            await page.ok("save_settings", patch={"task_source": {"on": True}})
            assert [i["title"] for i in (await page.backlog())["items"]] == order

    asyncio.run(run())


def test_a_project_is_left_out(tmp_path: Path) -> None:
    """In no list and no count, and it is offered in Settings again (ON-048)."""

    async def run() -> None:
        async with _connected(tmp_path) as (room, page, double, _made):
            dev = (await page.backlog())["source"]["main"]
            archive = double.project("Archive")
            double.task(archive, title="Put aside long ago")
            await page.ok("tasks_look")
            await page.item("Put aside long ago")
            said = await page.until(lambda b: b["source"]["main"] is None)
            assert "leave out the others" in said["source"]["said"] and said["counts"]["open_tasks"] == 6
            await page.ok("save_settings", patch={"task_source": {"left_out": [archive]}})
            listed = await page.backlog()  # at once
            assert "Put aside long ago" not in [i["title"] for i in listed["items"]] and listed["counts"] == {"open_tasks": 5, "total": 5}
            source = (await page.until(lambda b: b["source"]["kind"] == "ok"))["source"]
            assert (source["main"], source["said"]) == (dev, "") and [p["title"] for p in source["places"]] == ["Dev", "Website", "Archive"]
            assert double.key == json.loads((room.data / "sources" / "vikunja.json").read_text())["key"] and archive in double._shared  # nothing changes there
            assert len(source["places"]) == 3 and load_settings(room.data)["task_source"]["left_out"] == [archive]
            await page.ok("tasks_connect", kind="vikunja", address=double.url, key=double.key)
            assert load_settings(room.data)["task_source"]["left_out"] == [archive]
            async with _vikunja() as second:
                second.examples()
                await page.ok("tasks_connect", kind="vikunja", address=second.url, key=second.key)
                assert load_settings(room.data)["task_source"]["left_out"] == []  # that was a project of the other one

    asyncio.run(run())


def test_another_first_line_asks_nobody(tmp_path: Path) -> None:
    async def run() -> None:
        async with _connected(tmp_path) as (_room, page, double, _made):
            await asyncio.sleep(0.1)
            asked = len(double.calls)
            await page.ok("save_settings", patch={"task_source": {"first_line": "Do {key}."}})
            await asyncio.sleep(0.1)
            source = (await page.backlog())["source"]
            assert source["first_line"] == "Do {key}." and source["kind"] == "ok" and len(double.calls) == asked

    asyncio.run(run())
