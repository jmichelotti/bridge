"""A stand-in for Vikunja, as far as Bridge uses it (ON-047).

It has one owner, whose hands are the methods of `Double`, and one bot with a key. `tests/test_vikunja.py` runs the same
tests against it and against a real Vikunja, so it answers as that one does. As a program, with some invented tasks:

    uv run python -m tests.vikunja_double --port 8700
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import copy
import fnmatch
import itertools
import json
import re
import secrets
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from aiohttp import web

# What the operator is asked to give the key, and no more.
PERMISSIONS = {"projects": ["read_all"], "tasks": ["read_all", "read_one"], "labels": ["read_all", "create"], "tasks_labels": ["create", "delete"]}
_NOT_YOU = {"code": 11, "message": "missing, malformed, expired or otherwise invalid token provided"}
_NEVER = "0001-01-01T00:00:00Z"
_ROUTES = [
    ("GET", r"/projects", "projects read_all", "_list_projects"),
    ("GET", r"/tasks", "tasks read_all", "_list_tasks"),
    ("GET", r"/tasks/(\d+)", "tasks read_one", "_one_task"),
    ("GET", r"/labels", "labels read_all", "_list_labels"),
    ("POST", r"/labels", "labels create", "_make_label"),
    ("POST", r"/tasks/(\d+)/labels", "tasks_labels create", "_put_on"),
    ("DELETE", r"/tasks/(\d+)/labels/(\d+)", "tasks_labels delete", "_take_off"),
]


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _markdown(html: str) -> str:
    """What the real one makes of the few signs that the tests use."""
    parts = re.split(r"(<code>.*?</code>|<[^>]+>)", html)
    text = "".join(part if part.startswith("<") else part.replace("_", "\\_").replace("*", "\\*") for part in parts)
    text = re.sub(r"<code>(.*?)</code>", lambda code: f"`{code[1].replace('&lt;', chr(0)).replace('&amp;', '&')}`", text)
    text = re.sub(r"\s*<br\s*/?>\s*", "  \n", text)
    text = re.sub(r"</p>\s*<p>", "\n\n", text)
    text = re.sub(r"</?strong>", "**", text)
    return re.sub(r"<[^>]+>", "", text).replace(chr(0), "<").strip()


class _No(Exception):
    def __init__(self, status: int, detail: str, code: int | None = None) -> None:
        self.answer = web.json_response({"title": "No", "status": status, "detail": detail, **({"code": code} if code else {})}, status=status)


class Double:
    def __init__(self) -> None:
        self.url = ""
        self.key = "tk_" + secrets.token_hex(20)
        self.may = {f"{group} {right}" for group, rights in PERMISSIONS.items() for right in rights}
        self.projects: dict[str, dict[str, Any]] = {}
        self.tasks: dict[str, dict[str, Any]] = {}  # their "labels" are numbers here
        self.tags: dict[int, str] = {}
        self.filters: list[dict[str, Any]] = []  # with a number below zero, and listed among the projects
        self.calls: list[str] = []  # "GET /tasks", without the query
        self.heard: list[dict[str, str]] = []  # the headers of each
        self._shared: set[str] = set()
        self._ids = itertools.count(1)
        self._failing: list[dict[str, Any]] = []
        self._runner: web.AppRunner | None = None
        self._over = asyncio.Event()

    # ---- the program ----

    async def start(self, port: int = 0) -> None:
        app = web.Application()
        app.router.add_route("*", "/{path:.*}", self._serve)
        self._over.clear()
        self._runner = web.AppRunner(app, shutdown_timeout=0.2)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", port)
        await site.start()
        self.url = f"http://127.0.0.1:{self._runner.addresses[0][1]}"

    async def stop(self) -> None:
        self._over.set()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @contextlib.contextmanager
    def in_thread(self, port: int = 0) -> Iterator[Double]:
        """For a test whose own loop is busy with something else."""
        loop = asyncio.new_event_loop()
        thread = threading.Thread(target=loop.run_forever, daemon=True)
        thread.start()
        asyncio.run_coroutine_threadsafe(self.start(port), loop).result(10)
        try:
            yield self
        finally:
            asyncio.run_coroutine_threadsafe(self.stop(), loop).result(10)
            loop.call_soon_threadsafe(loop.stop)
            thread.join(10)
            loop.close()

    def fail(self, call: str, how: int | str, times: float = 1, *, after: int = 0, said: str = "It went wrong.") -> None:
        """The next `times` calls like this one, such as "POST /tasks/*/labels", get this status, or "hang", "drop", "rubbish" or "another shape"."""
        self._failing.append({"call": call, "how": how, "times": times, "after": after, "said": said})

    # ---- the owner ----

    def project(self, title: str, parent: str | None = None, description: str = "", shared: bool = True) -> str:
        key, view = str(next(self._ids)), next(self._ids)
        columns = {name: next(self._ids) for name in ("To-Do", "Doing", "Done")}
        lists = {"id": next(self._ids), "view_kind": "list", "position": 100, "default_bucket_id": 0, "done_bucket_id": 0}
        board = {"id": view, "view_kind": "kanban", "position": 400, "default_bucket_id": columns["To-Do"], "done_bucket_id": columns["Done"]}
        self.projects[key] = {"id": int(key), "title": title, "description": description, "parent_project_id": int(parent or 0), "is_archived": False, "views": [lists, board], "columns": columns}
        if shared and parent is None:
            self._shared.add(key)
        return key

    def archive(self, project: str, title: str = "") -> None:
        self.projects[project]["is_archived"] = True

    def task(self, project: str, *, title: str, description: str = "", markdown: str | None = None, priority: int = 0, done: bool = False, **rest: Any) -> str:
        """`markdown` is what it gives for the text, whatever the real one would make of it."""
        key = str(next(self._ids))
        self.tasks[key] = {
            "id": int(key), "title": title, "description": description, "markdown": markdown, "project_id": int(project), "done": False, "done_at": _NEVER, "priority": priority,
            "assignees": None, "reminders": None, "due_date": _NEVER, "related_tasks": {}, "labels": [], "bucket": self.projects[project]["columns"]["To-Do"],
            "created": _now(), "updated": _now(), **rest,
        }  # fmt: skip
        if done:
            self.close(key)
        return key

    def full_task(self, project: str) -> str:
        """One with everything a task can have."""
        rest = {"repeat_after": 86400, "hex_color": "ff8800", "due_date": "2027-01-05T08:00:00Z", "reminders": [{"reminder": "2027-01-04T08:00:00Z"}], "assignees": [{"id": 1, "username": "owner"}]}
        key = self.task(project, title="Water the plants", description="<p>All of <em>them</em></p>", priority=3, **rest)
        self.tasks[key]["related_tasks"] = {"related": [{"id": int(self.task(project, title="Buy a can"))}]}
        self.label(key, "home")
        self.label(key, "weekly")
        self.move(key, "Doing")
        return key

    def close(self, task: str) -> None:
        self.tasks[task].update(done=True, done_at=_now(), updated=_now())
        self.move(task, "Done")

    def move(self, task: str, column: str) -> None:
        kept = self.tasks[task]
        kept["bucket"] = self.projects[str(kept["project_id"])]["columns"][column]

    def make_label(self, title: str) -> int:
        number = next(self._ids)
        self.tags[number] = title
        return number

    def labels(self) -> list[str]:
        return list(self.tags.values())

    def label(self, task: str, title: str) -> None:
        number = next((n for n, known in self.tags.items() if known == title), None) or self.make_label(title)
        self.tasks[task]["labels"].append(number)

    def unlabel(self, task: str, title: str) -> None:
        kept = self.tasks[task]
        kept["labels"] = [n for n in kept["labels"] if self.tags[n] != title]

    def raw(self, task: str) -> dict[str, Any]:
        return self._shown(self.tasks[task], {"expand": "buckets"})

    def examples(self) -> dict[str, str]:
        """The invented tasks of the window tests, by a short name."""
        dev = self.project("Dev")
        site = self.project("Website", parent=dev, description="<p>All about it</p>")
        made = {
            "export": self.task(dev, title="Speed up the export", description="<p>It takes <strong>40</strong> seconds, see https://example.org/slow_export</p>", priority=3),
            "pages": self.task(dev, title="Export forgets the last page"),
            "look": self.task(dev, title="Look into this", description="<p>https://example.org/post</p>"),
            "contact": self.task(site, title="New contact page"),
            "notes": self.task(dev, title="Sort the notes"),
        }
        self.label(made["notes"], "/sample-repo")
        self.label(made["export"], "urgent")
        self.move(made["export"], "Doing")
        return made

    # ---- what the bot with the key gets ----

    async def _serve(self, request: web.Request) -> web.StreamResponse:
        path = request.path.removeprefix("/api/v2")
        call = f"{request.method} {path}"
        self.calls.append(call)
        self.heard.append(dict(request.headers))
        failing = self._fails(call)
        if failing is not None:
            return await self._fail(request, **failing)
        if not request.path.startswith("/api/"):  # its page, whatever the path
            return web.Response(text="<!DOCTYPE html><title>Vikunja</title>", content_type="text/html")
        if call == "GET /info":  # needs no key
            return web.json_response({"version": "v2.7.1", "frontend_url": self.url + "/"})
        if request.headers.get("Authorization") != f"Bearer {self.key}":
            return web.json_response(_NOT_YOU, status=401)
        for method, pattern, right, name in _ROUTES:
            found = re.fullmatch(pattern, path) if method == request.method else None
            if found and right in self.may:
                body = json.loads(await request.text() or "{}")
                try:
                    status, answer = getattr(self, name)(*found.groups(), **({"body": body} if method == "POST" else {} if method == "DELETE" else {"query": request.query}))
                except _No as no:
                    return no.answer
                return web.json_response(answer, status=status) if status != 204 else web.Response(status=204)
        return web.json_response(_NOT_YOU, status=401)  # the same for a permission that is missing

    def _fails(self, call: str) -> dict[str, Any] | None:
        for failing in self._failing:
            if fnmatch.fnmatchcase(call, failing["call"]) and failing["times"] > 0:
                if failing["after"] > 0:
                    failing["after"] -= 1
                    continue
                failing["times"] -= 1
                return {"how": failing["how"], "said": failing["said"]}
        return None

    async def _fail(self, request: web.Request, how: int | str, said: str) -> web.StreamResponse:
        if how == "hang":
            await self._over.wait()
        if how in ("hang", "drop"):
            if request.transport is not None:
                request.transport.abort()
            return web.Response()
        if how == "rubbish":
            return web.Response(text="<html>Welcome!</html>", content_type="text/html")
        if how == "another shape":
            return web.json_response({"items": [{"surprise": True}], "total": 1, "total_pages": 1})
        if how == 401:
            return web.json_response(_NOT_YOU, status=401)
        return web.json_response({"title": "No", "status": how, "detail": said}, status=int(how), headers={"Location": f"{self.url}/api/v2/elsewhere"} if how == 302 else None)

    def _above(self, project: str) -> list[str]:
        """A project and those it lies in."""
        above = [project]
        while (parent := str(self.projects[above[-1]]["parent_project_id"])) in self.projects:
            above.append(parent)
        return above

    def _sees(self, project: str) -> bool:
        return any(p in self._shared for p in self._above(project))

    def _shown(self, task: dict[str, Any], query: Any) -> dict[str, Any]:
        shown = {name: copy.deepcopy(value) for name, value in task.items() if name not in ("bucket", "markdown", "labels")}
        shown["labels"] = [{"id": n, "title": self.tags[n]} for n in task["labels"]] or None
        if query.get("format") == "markdown":
            shown["description"] = _markdown(task["description"]) if task["markdown"] is None else task["markdown"]
        if query.get("expand") == "buckets":
            project = self.projects[str(task["project_id"])]
            title = next(name for name, number in project["columns"].items() if number == task["bucket"])
            shown["buckets"] = [{"id": task["bucket"], "title": title, "project_view_id": project["views"][1]["id"]}]
        return shown

    def _page(self, items: list[dict[str, Any]], query: Any) -> tuple[int, dict[str, Any]]:
        size, page = min(50, int(query.get("per_page", 50))), int(query.get("page", 1))
        return 200, {"items": items[size * (page - 1) : size * page], "total": len(items), "page": page, "per_page": size, "total_pages": -(-len(items) // size)}

    def _list_projects(self, query: Any) -> tuple[int, Any]:
        seen = [p for key, p in self.projects.items() if self._sees(key) and (query.get("is_archived") == "true" or not p["is_archived"])]
        words = _markdown if query.get("format") == "markdown" else str
        shown = [{**{n: v for n, v in p.items() if n != "columns"}, "description": words(p["description"])} for p in seen]
        filters = [{"description": "", "parent_project_id": 0, "is_archived": False, "views": None, **f} for f in self.filters]
        return self._page(shown + filters, query)

    def _list_tasks(self, query: Any) -> tuple[int, Any]:
        if query.get("filter") not in (None, "done = false"):
            raise _No(400, "The filter expression is invalid", 4024)
        open_only = query.get("filter") is not None
        archived = {key for key in self.projects if any(self.projects[p]["is_archived"] for p in self._above(key))}
        seen = [t for t in self.tasks.values() if self._sees(str(t["project_id"])) and str(t["project_id"]) not in archived and not (open_only and t["done"])]
        return self._page([self._shown(t, query) for t in seen], query)

    def _visible(self, number: str) -> dict[str, Any]:
        if number not in self.tasks:
            raise _No(404, "This task does not exist", 4002)
        if not self._sees(str(self.tasks[number]["project_id"])):
            raise _No(403, "You don't have the permission to see this")
        return self.tasks[number]

    def _one_task(self, number: str, query: Any) -> tuple[int, Any]:
        return 200, self._shown(self._visible(number), query)

    def _list_labels(self, query: Any) -> tuple[int, Any]:
        return self._page([{"id": n, "title": title} for n, title in self.tags.items()], query)

    def _make_label(self, body: Any) -> tuple[int, Any]:
        if not body.get("title"):
            raise _No(422, "validation failed")
        return 201, {"id": self.make_label(body["title"]), "title": body["title"]}

    def _put_on(self, number: str, body: Any) -> tuple[int, Any]:
        task = self._visible(number)
        if body["label_id"] not in self.tags:
            raise _No(404, "This label does not exist.", 8002)
        if body["label_id"] in task["labels"]:
            raise _No(400, "This label already exists on the task.", 8001)
        task["labels"].append(body["label_id"])
        task["updated"] = _now()
        return 201, {"label_id": body["label_id"]}

    def _take_off(self, number: str, label: str) -> tuple[int, Any]:
        task = self._visible(number)
        if int(label) not in task["labels"]:
            raise _No(403, "Forbidden")
        task["labels"].remove(int(label))
        task["updated"] = _now()
        return 204, None


async def _run(port: int) -> None:
    double = Double()
    double.examples()
    await double.start(port)
    print(json.dumps({"address": double.url, "key": double.key}), flush=True)
    try:
        await asyncio.Event().wait()
    finally:
        await double.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="A stand-in for Vikunja with some invented tasks.")
    parser.add_argument("--port", type=int, default=0)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_run(parser.parse_args().port))
