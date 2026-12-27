"""Vikunja as a source of tasks (ON-047). The only file that knows what Vikunja calls things.

Bridge reads projects, tasks and labels there. A label that begins with a slash, `/demoapp`, names the folder of its task;
those are all it writes. Nothing here changes a task itself, and the key that the operator is asked for could not.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from bridge.tasksource import KeyProblem, Keys, NoAnswer, NotAllowed, NotNow, NotTaken, Place, SourceError, Task

# For the section in Settings, in the words of Vikunja's own page.
HELP = (
    "In Vikunja, under Settings → Bot Users, make a bot, and share your project with it (read and write). Then create a token for it that may do this and no more: "
    "projects: read all · tasks: read all, read one · labels: read all, create · tasks labels: create, delete. "
    "A project belongs to a folder when a line of its description says so, such as folder: demoapp."
)
TIMEOUT = 15.0  # seconds for one request
MOST = 1000  # open tasks, projects or labels
_PAGE = 50  # what Vikunja gives at most
_SILENT = "Vikunja does not answer."
_REFUSED = "Vikunja refuses the key. It may have run out: enter a new one in Settings."
_ELSEWHERE = "This address leads to another one. Enter that one in Settings."
_NOT_HERE = "There is no Vikunja at this address. Enter it without what stands behind its name, such as https://tasks.example."
_PRIORITIES = (None, "low", "medium", "high", "urgent", "urgent")  # Vikunja has one more on top, "Do now"
_IS_THERE = 8001  # its number for "This label already exists on the task."
_FOLDER_LINE = re.compile(r"^\s*folder:(.*)$", re.IGNORECASE | re.MULTILINE)
# Code, a web address, and a sign that is written in a longer way in the Markdown of Vikunja.
_AS_WRITTEN = re.compile(r"(?P<code>(?<![\\`])(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`))|(?P<address>https?://[^\s<>]+)|(?P<before>^[ \t]*)?&(?P<sign>[lg])t;", re.DOTALL | re.MULTILINE)


def check_address(address: str) -> str:
    """The address as Bridge keeps it. The key goes there with every request, so it has to be encrypted or stay here."""
    kept = re.sub(r"/api/v\d+$", "", address.strip().rstrip("/")).rstrip("/")
    try:
        parts = urlsplit(kept)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise ValueError("The address cannot be read.") from None
    if parts.scheme != "https" and not (parts.scheme == "http" and host in ("127.0.0.1", "localhost", "::1")):
        raise ValueError("The address has to begin with https://, or be on this computer.")
    if not host or "@" in parts.netloc or parts.query or parts.fragment:
        raise ValueError("The address has to be that of Vikunja alone, such as https://tasks.example.")
    return kept


class Vikunja:
    label = "Vikunja"
    takes = frozenset({"folder"})

    def __init__(self, keys: Keys, address: str | None = None) -> None:
        kept = address or keys.address("vikunja")
        if not kept:
            raise KeyProblem("There is no key for Vikunja. Enter it in Settings.")
        self.address = check_address(kept)
        self.id = f"vikunja {self.address}"
        self._keys = keys
        self._http: aiohttp.ClientSession | None = None
        self._boards: dict[int, tuple[int, set[int]]] = {}  # of each project: its board, and the columns that say nothing

    # ---- what a source offers ----

    async def greet(self) -> None:
        status, said = await self._ask("GET", "/info", headers={})
        if 300 <= status < 400:
            raise SourceError(_ELSEWHERE)
        if status >= 500:
            raise NoAnswer(_SILENT)
        try:
            is_vikunja = "version" in json.loads(said)
        except (TypeError, ValueError):  # a page, such as the one Vikunja shows a browser
            is_vikunja = False
        if status != 200 or not is_vikunja:
            raise SourceError(_NOT_HERE)

    async def places(self) -> list[Place]:
        listed = await self._all("/projects", "projects", is_archived="true", format="markdown")
        with _as_vikunja_says_it():
            found = [p for p in listed if p["id"] > 0]  # the others are saved filters, and "Favorites"
            for project in found:
                board = next((v for v in sorted(project["views"] or [], key=lambda v: v["position"]) if v["view_kind"] == "kanban"), None)
                if board is not None:
                    self._boards[project["id"]] = board["id"], {board["default_bucket_id"], board["done_bucket_id"]}
            return [
                Place(str(p["id"]), p["title"].strip(), str(p["parent_project_id"] or "") or None, _folder_line(p["description"]), p["is_archived"])
                for p in found
            ]

    async def folder_names(self) -> list[str]:
        names: dict[str, str] = {}
        for _, name in await self._folder_tags():
            names.setdefault(name.casefold(), name)
        return list(names.values())

    async def open_tasks(self) -> list[Task]:
        found = await self._all("/tasks", "open tasks", filter="done = false", expand="buckets", format="markdown")
        with _as_vikunja_says_it():
            unknown = any(task["project_id"] not in self._boards for task in found)
        if unknown:
            await self.places()
        with _as_vikunja_says_it():
            return [self._task(task) for task in found]

    async def task(self, key: str) -> Task | None:
        status, said = await self._send("GET", f"/tasks/{quote(key, safe='')}", {"expand": "buckets", "format": "markdown"})
        if status in (403, 404):
            return None
        found = await self._checked(status, said, "GET", "read a single task")
        with _as_vikunja_says_it():
            unknown = found["project_id"] not in self._boards
        if unknown:
            await self.places()
        with _as_vikunja_says_it():
            return self._task(found)

    async def set_folder(self, task: Task, name: str) -> Task:
        on_it = [label for label in _in_order(task.raw["labels"]) if _folder_of(label["title"])]
        keep = None
        if name:
            keep = next((label["id"] for label in on_it if _folder_of(label["title"]).casefold() == name.casefold()), None)
            if keep is None:
                keep = await self._label_for(name)
                status, said = await self._send("POST", f"/tasks/{task.key}/labels", body={"label_id": keep})
                if not (status == 400 and isinstance(said, dict) and said.get("code") == _IS_THERE):
                    await self._checked(status, said, "POST", "set tags")
        left: dict[int, tuple[int, Any]] = {}
        for label in on_it:
            if label["id"] != keep:
                status, said = await self._send("DELETE", f"/tasks/{task.key}/labels/{label['id']}")
                if status in (403, 404):  # also what it says of a label that somebody else has just taken off
                    left[label["id"]] = status, said
                else:
                    await self._checked(status, said, "DELETE", "take off tags")
        now = await self.task(task.key)
        if now is None:
            raise NotTaken("Vikunja no longer has this task.")
        for label in now.raw["labels"] or []:
            if label["id"] in left:
                await self._checked(*left[label["id"]], "DELETE", "take off tags")
        return now

    async def close(self) -> None:
        if self._http is not None:
            await self._http.close()
            self._http = None

    # ---- what Vikunja calls it ----

    def _task(self, raw: dict[str, Any]) -> Task:
        names = [label["title"] for label in _in_order(raw["labels"])]
        tag = next((name for name in names if _folder_of(name)), "")  # of two, the label that is older counts
        if tag:
            names.remove(tag)
        return Task(
            key=str(raw["id"]),
            url=f"{self.address}/tasks/{raw['id']}",
            place=str(raw["project_id"]),
            title=raw["title"].strip(),
            text=_AS_WRITTEN.sub(_to_read, raw["description"]),
            done=raw["done"],
            priority=_PRIORITIES[max(0, min(raw["priority"], 5))],  # its page sets 0 to 5, and it takes any number
            folder=_folder_of(tag),
            tags=tuple(names),
            stage=self._stage(raw),
            made=datetime.fromisoformat(raw["created"]).timestamp(),
            raw=raw,
        )

    def _stage(self, raw: dict[str, Any]) -> str:
        """The column it stands in, but for the first and the last one: those say no more than open and done."""
        board, silent = self._boards.get(raw["project_id"], (0, set()))
        column = next((b for b in raw.get("buckets") or [] if b["project_view_id"] == board), None)
        if column is None or column["id"] in silent or (0 in silent and column["title"].casefold() == "to-do"):
            return ""
        return column["title"]

    async def _folder_tags(self) -> list[tuple[int, str]]:
        """Every label that names a folder, whether a task has it or not, whoever made it: its number, and the name."""
        found = await self._all("/labels", "tags")
        with _as_vikunja_says_it():
            return [(label["id"], name) for label in _in_order(found) if (name := _folder_of(label["title"]))]

    async def _label_for(self, folder: str) -> int:
        """The oldest label of this folder, or a new one."""
        for number, name in await self._folder_tags():
            if name.casefold() == folder.casefold():
                return number
        status, said = await self._send("POST", "/labels", body={"title": f"/{folder}"})
        made = await self._checked(status, said, "POST", "make tags")
        with _as_vikunja_says_it():
            return int(made["id"])

    # ---- asking ----

    async def _all(self, path: str, what: str, **query: str) -> list[dict[str, Any]]:
        """Every page of a list, or an error."""
        found: dict[int, dict[str, Any]] = {}
        page = pages = 1
        while page <= pages:
            status, said = await self._send("GET", path, {**query, "per_page": str(_PAGE), "page": str(page)})
            answer = await self._checked(status, said, "GET", "read " + what.removeprefix("open "))
            with _as_vikunja_says_it():
                total, pages = int(answer["total"]), int(answer["total_pages"])
                found.update((item["id"], item) for item in answer["items"] or [])  # one can come twice when the pages move
            if total > MOST:
                raise SourceError(f"Vikunja has {total:,} {what} for Bridge, and it takes at most {MOST:,}.")
            page += 1
        return list(found.values())

    async def _checked(self, status: int, said: Any, method: str, doing: str) -> Any:
        """The answer, if it is one. `doing` is what the request is for, such as "set tags"."""
        if status < 300:
            return said
        if status < 400:
            raise SourceError(_ELSEWHERE)
        if status == 401:
            # It says so of a key that has run out and of one that lacks this permission. So ask it for something else.
            other = "/tasks" if doing == "read projects" else "/projects"
            works, _ = await self._send("GET", other, {"per_page": "1"})
            raise NotAllowed(f"The key may not {doing}.") if works == 200 else KeyProblem(_REFUSED)
        if status in (400, 403, 404, 422):
            detail = " ".join(str(said.get("detail") or "").split()) if isinstance(said, dict) else ""
            sentence = f"Vikunja says: {detail or 'no'}"
            sentence = sentence if len(sentence) <= 200 else sentence[:200] + "…"
            raise SourceError(sentence) if method == "GET" else NotTaken(sentence)
        raise NotNow(_SILENT) if status >= 500 else NoAnswer(_SILENT)

    async def _send(self, method: str, path: str, query: dict[str, str] | None = None, body: Any = None) -> tuple[int, Any]:
        """A request with the key: the status, and what was said."""
        headers = {"Authorization": f"Bearer {self._keys.key_for('vikunja', self.address)}"}
        status, said = await self._ask(method, path, headers, query, body)
        with _as_vikunja_says_it():
            return status, json.loads(said) if said and not 300 <= status < 400 else None

    async def _ask(self, method: str, path: str, headers: dict[str, str], query: dict[str, str] | None = None, body: Any = None) -> tuple[int, bytes]:
        if self._http is None:
            self._http = aiohttp.ClientSession(headers={"User-Agent": "bridge"})
        begun = True
        try:
            async with self._http.request(
                method, f"{self.address}/api/v2{path}", params=query, json=body, headers=headers, allow_redirects=False, timeout=aiohttp.ClientTimeout(total=TIMEOUT)
            ) as reply:
                return reply.status, await reply.read()
        except aiohttp.ClientConnectorError:
            begun = False
        except (aiohttp.ClientError, TimeoutError, ValueError):  # the last one for an address that is none
            pass
        raise NoAnswer(_SILENT, begun=begun)  # not from where it was caught: an exception of aiohttp's can hold the key


@contextmanager
def _as_vikunja_says_it() -> Iterator[None]:
    """An answer of another shape is none."""
    try:
        yield
    except (KeyError, TypeError, ValueError, AttributeError, IndexError):
        raise NoAnswer(_SILENT) from None


def _in_order(labels: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """The older ones first."""
    return sorted(labels or [], key=lambda label: label["id"])


def _folder_of(label: str) -> str:
    return label[1:].strip() if label.startswith("/") else ""


def _to_read(found: re.Match[str]) -> str:
    """For somebody who reads it, in Bridge or in a prompt: "a < b" instead of "a &lt; b", and an address that can be opened."""
    if found["code"]:
        return found[0]
    if found["address"]:
        return found[0].replace("\\_", "_")
    if found["before"] is not None and found["sign"] == "g":
        return found["before"] + "\\>"  # at the start of a line it would be a quotation
    return (found["before"] or "") + ("<" if found["sign"] == "l" else ">")


def _folder_line(description: str) -> str:
    """What stands behind `folder:` in a project's description. Markdown puts a backslash before some signs."""
    found = _FOLDER_LINE.search(description)
    return re.sub(r"\\(\W|_)", r"\1", found[1]).strip(" \t\r\\`/") if found else ""
