"""Keeps the Backlog and a task source alike (ON-047). It knows neither what the source calls things nor the page.

Beside each task that came from a source lies what both sides last agreed on (`external_meta`). A change is whatever
differs from that. So there is no list of changes to send, and none is lost when Bridge is closed before it was sent.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from bridge.backlog import ACTIVE_STATUSES, BacklogError, BacklogStore
from bridge.foldernames import FolderNames, name_of
from bridge.tasksource import NoAnswer, NotAllowed, NotNow, NotTaken, Place, SourceError, Task, TaskSource

logger = logging.getLogger(__name__)

LOOK_SECONDS = 300.0  # between two looks while a window is open
STALE_SECONDS = 30.0  # so old may the last look be when the Backlog is opened
TURN_SECONDS = 5.0  # after a turn in a chat that is linked to a task
PATIENCE = 2.0  # for a request that is on its way when Bridge closes
_SEVERAL = "There are several projects at the top. Choose the main one in Settings, or leave out the others."
_FIELDS = {"title": "title", "body": "text", "priority": "priority", "done": "done"}  # the Backlog's word for a field, and the sources'


def judge(here: str, there: str, agreed: tuple[str, str], *, goes_back: bool) -> str:
    """What to do about one field that was `agreed` (here, there). "same": nothing. "take": it has changed there, or on
    both sides, and then the source wins. "send": it has changed here. "keep": so it has, and the source takes none."""
    if here == there != agreed[1]:
        return "same"  # both have changed it to the same
    if here == agreed[0]:
        return "same" if there == agreed[1] else "take"
    if not goes_back:
        return "keep"
    return "send" if there == agreed[1] else "take"


@dataclass(frozen=True)
class State:
    kind: str  # "off", "asking", "ok", "silent", "key" (the operator has to do something), "lost" (a project is) or "failed" (Bridge has)
    said: str = ""  # a sentence for the operator
    at: float | None = None  # when the last good look was


class TaskSync:
    def __init__(self, store: BacklogStore, names: FolderNames, changed: Callable[[], None]) -> None:
        self.state = State("off")
        self.places: tuple[Place, ...] = ()  # but for those that are left out
        self.all_places: tuple[Place, ...] = ()
        self.main: str | None = None  # the key of the project where new tasks land
        self._store, self._names, self._changed = store, names, changed
        self._source: TaskSource | None = None
        self._chosen = ""
        self._left_out: frozenset[str] = frozenset()  # the projects that the operator does not want to see (ON-048)
        self._out: dict[str, str] = {}  # those and the ones below them, each with the one that was left out
        self._tags: list[str] = []  # the folders that have a tag there
        self._lost: set[str] = set()  # projects that Bridge knew and does not see any more
        self._forbidden = ""  # the permission that the key lacks, in words
        self._written = False
        self._lock = asyncio.Lock()
        self._asked, self._all, self._keys = asyncio.Event(), False, set[str]()  # what `poke` has asked for

    @property
    def source(self) -> TaskSource | None:
        return self._source

    def use(self, source: TaskSource | None, setting: dict[str, Any] | None) -> None:
        """From now on this source, or none. What waits to be sent to another one stays with its tasks."""
        if source is None or self._source is None or source.id != self._source.id:
            self.all_places = ()
        self._source = source
        self._chosen = (setting or {}).get("place") or ""
        self._left_out = frozenset((setting or {}).get("left_out") or ())
        self.places, self.main, self._tags, self._lost, self._forbidden = (), None, [], set(), ""
        self._store.shown_source = source.id if source else None
        self._leave_out({place.key: place for place in self.all_places}, {})
        self.state = State("asking" if source else "off")
        self._forget_refusals()

    # ---- when ----

    async def run(self, window: Callable[[], Awaitable[None]]) -> None:
        """Until it is cancelled: a look every five minutes while there is a window, and at once what `poke` asks for."""
        while True:
            await window()
            await self._quietly(self.look())
            until = time.monotonic() + LOOK_SECONDS
            while (left := until - time.monotonic()) > 0:
                try:
                    await asyncio.wait_for(self._asked.wait(), left)
                except TimeoutError:
                    break
                everything, keys = self._all, self._keys
                self._all, self._keys = False, set()
                self._asked.clear()
                if everything:
                    break
                if keys:
                    await self._quietly(self.look(keys))
                await self._quietly(self.send())

    def poke(self, what: str | set[str]) -> None:
        """Have it look at everything ("look"), send what was sorted ("send"), or look at these tasks in a moment."""
        if isinstance(what, set):
            asyncio.get_running_loop().call_later(TURN_SECONDS, self._ask_for, what)
        else:
            self._ask_for(set(), everything=what == "look")

    def _ask_for(self, keys: set[str], everything: bool = False) -> None:
        self._keys |= keys
        self._all = self._all or everything
        self._asked.set()

    async def look_beside(self) -> None:
        """See which repositories lie beside the pinned folders. Each look at a source does that too."""
        await asyncio.to_thread(self._names.scan)

    async def _quietly(self, what: Awaitable[None]) -> None:
        try:
            await what
        except Exception:
            logger.exception("Keeping the Backlog and the task source alike failed")
            self.state = State("failed", "Bridge has not been able to take over the tasks.", self.state.at)
            self._changed()

    async def settle(self) -> None:
        """Bridge closes. A request that is on its way may still end, but not for long."""
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(PATIENCE), self._lock:
                pass

    # ---- asking and sending ----

    async def look(self, keys: Collection[str] | None = None) -> None:
        """Ask for everything, or only for these tasks, and take what has changed. Then send what waits."""
        async with self._lock:
            await self._try(self._look_at_all if keys is None else lambda source: self._look_at(source, keys))

    async def send(self) -> None:
        """Send the folders that were chosen here."""
        async with self._lock:
            await self._try(self._send)

    async def _try(self, what: Callable[[TaskSource], Any]) -> None:
        source, before = self._source, self.state
        if source is None:
            return
        self._written = False
        if before.kind not in ("ok", "lost"):
            what = self._look_at_all  # after a silence everything can have changed, and a look sends as well
        try:
            await what(source)
        except SourceError as problem:
            if self._source is source:
                self.state = State("silent" if isinstance(problem, NoAnswer) else "key", str(problem), self.state.at)
        if self._source is source:
            if self.state.kind == "ok":
                self.state = replace(self.state, said=self._forbidden or (_SEVERAL if self._undecided() else ""))
            if self._written or self.state != before or what == self._look_at_all:
                self._changed()  # after a look also when nothing is new: the page waits for an answer

    async def _look_at_all(self, source: TaskSource) -> None:
        await asyncio.to_thread(self._names.scan)
        places = {place.key: place for place in await source.places()}
        out = _with_those_below(self._left_out, places)
        found: dict[str, Task | None] = {task.key: task for task in await source.open_tasks()}
        tags = await source.folder_names()
        for item in self._store.outside(source.id):
            # Not among the open ones: ask what became of it. When its whole project is gone, that says nothing of the task.
            place = item["external_meta"]["there"]["place"]
            if item["external_key"] not in found and item["status"] in ACTIVE_STATUSES and place in places and place not in out:
                with contextlib.suppress(NotNow):  # then nothing is known of this one, and it stays as it is
                    found[item["external_key"]] = await source.task(item["external_key"])
        if self._source is not source:
            return
        self._leave_out(places, self._out)
        self.all_places, self._tags = tuple(places.values()), tags
        self.places = tuple(place for place in self.all_places if place.key not in self._out)
        self.main = self._find_main()
        items = {item["external_key"]: item for item in self._store.outside(source.id)}
        with self._names.held():
            for key, task in found.items():
                item = items.get(key)
                if self._written:  # each one that is written waits for the disk, so the others get their turn
                    await asyncio.sleep(0)
                    if self._source is not source:
                        return
                    item = self._again(item) if item is not None else None
                if task is not None and (task.place in self._out or not _archived(task.place, places)):
                    self._take(task, item)
                elif item is not None:
                    self._put_away(item)
        others = [item for item in items.values() if item["external_key"] not in found]
        for item in others:
            self._note_where(item, item["external_meta"]["there"]["place"])
        lost = [item for item in others if item["external_meta"]["there"]["place"] not in places and not self._is_out(item) and item["status"] in ACTIVE_STATUSES]
        self._lost = {item["external_meta"]["there"]["place"] for item in lost}
        self.state = State("lost", _lost(lost), time.time()) if lost else State("ok", "", time.time())
        await self._send(source)

    async def _look_at(self, source: TaskSource, keys: Collection[str]) -> None:
        for known in self._store.outside(source.id):
            if known["external_key"] in keys and known["status"] != "archived" and not self._is_out(known):
                with contextlib.suppress(NotNow):
                    task = await source.task(known["external_key"])
                    item = self._again(known)
                    if self._source is source and task is not None and item is not None:  # whether it is gone, a full look tells
                        self._take(task, item)

    async def _send(self, source: TaskSource) -> None:
        failed: NotNow | None = None
        for known in self._store.outside(source.id):
            if not self._unsent(known) or "refused" in known["external_meta"]:
                continue
            try:
                await self._send_one(source, known)
            except NotNow as problem:  # with this one; the others need not wait for it
                failed = problem
            if self._source is not source:
                return
        if failed is not None:
            raise failed

    async def _send_one(self, source: TaskSource, known: dict[str, Any]) -> None:
        task = await source.task(known["external_key"])
        item = self._again(known)
        if self._source is not source or task is None or item is None:
            return
        self._take(task, item)  # if it was sorted there meanwhile, that counts
        item = self._store.get(item["id"])
        if not self._unsent(item):
            return
        name = stands_in(item)
        try:
            task = await source.set_folder(task, name)
        except NotTaken as no:
            if self._source is not source:  # said by one that is not asked any more
                return
            item = self._again(known)
            if item is not None and stands_in(item) == name:
                self._write(item, {**item["external_meta"], "refused": {"folder": str(no)}})
            if isinstance(no, NotAllowed):
                self._forbidden = str(no)
            return
        item = self._again(known)
        if self._source is source and item is not None:
            self._take(task, item, sent=name)

    # ---- one task ----

    def _take(self, task: Task, item: dict[str, Any] | None, *, sent: str | None = None) -> None:
        """Put into the Backlog what the source says of a task, but for a folder that was chosen here since. `sent` is the
        one that it has just been told."""
        if task.place in self._out:
            if item is not None:
                self._note_where(item, task.place)
            return
        meta = dict(item["external_meta"]) if item else {}
        folder = self._settle_folder(self._folder_there(task), item, meta, sent)
        status = "backlog" if item is None or meta.pop("gone", False) else item["status"]
        if status != "archived":  # one that the operator has hidden stays hidden
            status = "done" if task.done else "backlog" if status == "done" else status
        meta["there"] = {"place": task.place, "tags": list(task.tags), "stage": task.stage, "made": task.made}
        meta["place"] = next((p.title for p in self.places if p.key == task.place), "")
        meta["main"] = task.place == self.main
        meta.pop("out_by", None)
        now = {
            "title": " ".join(task.title.split()) or "(untitled)",
            "body": task.text.replace("\r\n", "\n").replace("\r", "\n"),
            "priority": task.priority,
            "folder": folder,
        }
        if item is not None:
            self._write(item, meta, {name: value for name, value in {**now, "status": status}.items() if value != item[name]})
        elif not task.done and self._source is not None:
            self._store.add_outside(self._source.id, task.key, task.url, **now, meta=meta)
            self._written = True

    def _settle_folder(self, there: str, item: dict[str, Any] | None, meta: dict[str, Any], sent: str | None) -> str | None:
        """The folder on this computer that the task belongs into now, None for none here. What both sides agree on, or
        that it lies on another computer, goes into `meta`."""
        stands, folder = (stands_in(item), item["folder"]) if item else ("", None)
        if sent is not None:
            meta["agreed"] = {"folder": [sent, there]}
            meta.pop("refused", None)
        h, t = meta["agreed"]["folder"] if item else ("", "")
        said = judge(stands.casefold(), there.casefold(), (h.casefold(), t.casefold()), goes_back=self._goes_back)
        if said not in ("same", "take"):
            return folder
        if stands.casefold() != there.casefold() or folder is None:  # moved there, or its folder may be here by now
            found = self._names.find(there)
            folder = str(found) if found else None
        for word in ("refused", "elsewhere"):
            meta.pop(word, None)
        if there and folder is None:
            meta["elsewhere"] = there
        meta["agreed"] = {"folder": [name_of(folder) or there, there]}
        return folder

    def _note_where(self, item: dict[str, Any], place: str) -> None:
        """A task that lies in this project, which is left out, stays as it is until that shows again. Only where it lies is noted, and
        which project was left out for it, so that it is out of sight also when Bridge starts and nobody answers."""
        if place in self._out:
            meta = item["external_meta"]
            self._write(item, {**meta, "there": {**meta["there"], "place": place}, "out_by": self._out[place]})

    def _is_out(self, item: dict[str, Any]) -> bool:
        meta = item["external_meta"]
        return meta["there"]["place"] in self._out or meta.get("out_by") in self._out

    def _put_away(self, item: dict[str, Any]) -> None:
        """It cannot be seen there any more. It comes back by itself when it can."""
        if item["status"] in ACTIVE_STATUSES:
            self._write(item, {**item["external_meta"], "gone": True}, {"status": "archived"})

    def _write(self, item: dict[str, Any], meta: dict[str, Any], patch: dict[str, Any] | None = None) -> None:
        if patch or meta != item["external_meta"]:
            self._store.set_outside(item["id"], patch=patch, meta=meta)
            self._written = True

    def _again(self, item: dict[str, Any]) -> dict[str, Any] | None:
        """An item as it is after something else could have changed it."""
        try:
            return self._store.get(item["id"])
        except BacklogError:
            return None

    @property
    def _goes_back(self) -> bool:
        return self._source is not None and "folder" in self._source.takes

    def _unsent(self, item: dict[str, Any]) -> bool:
        meta = item["external_meta"]
        return self._goes_back and not self._is_out(item) and stands_in(item).casefold() != meta["agreed"]["folder"][0].casefold()

    # ---- folders and projects ----

    def _folder_there(self, task: Task) -> str:
        """The folder that its tag names, or else the one of its project: by the line in its description, or by its name."""
        return task.folder or self._folder_of(task.place)

    def _folder_of(self, key: str) -> str:
        """Where a project puts its tasks: "" for the main one, and for one that belongs to no folder."""
        place = next((p for p in self.places if p.key == key), None)
        if place is None or place.key == self.main:
            return ""
        if self._undecided() and place in self._top():  # it may be the main one, whatever a folder here is called
            return place.folder
        return place.folder or name_of(self._names.find_loose(place.title))

    def _leave_out(self, places: dict[str, Place], before: dict[str, str]) -> None:
        """The tasks of the projects that are left out are out of sight from now on. `before` still holds for those that cannot be seen now."""
        self._out = {**{key: by for key, by in before.items() if key not in places}, **_with_those_below(self._left_out, places)}
        self._store.left_out = frozenset(self._out)

    def _top(self) -> list[Place]:
        """The projects that lie in no other one that can be seen."""
        seen = {place.key for place in self.places}
        return [place for place in self.places if place.parent not in seen and not place.archived]

    def _undecided(self) -> bool:
        """Whether the operator has to say which project is the main one."""
        return self.main is None and len(self._top()) > 1

    def _find_main(self) -> str | None:
        top = self._top()
        return self._chosen if any(p.key == self._chosen for p in self.places) else top[0].key if len(top) == 1 else None

    def folder_names(self) -> tuple[dict[str, Path], list[str]]:
        """The folders of this computer, and the names of those that only another one has."""
        here = self._names.here()
        known = {name.casefold() for name in here}
        items = self._store.outside(self._source.id) if self._source else []
        lines = (place.folder for place in self.places if place.key != self.main)
        others: dict[str, str] = {}
        for name in (*self._tags, *lines, *(item["external_meta"].get("elsewhere", "") for item in items)):
            if name and name.casefold() not in known:
                others.setdefault(name.casefold(), name)
        return here, [others[key] for key in sorted(others)]

    # ---- what the operator does ----

    def sort(self, item_id: str, name: str, folder: str | None = None) -> dict[str, Any]:
        """Into the folder of this name, here or on another computer; "" is none, and then a task of a sub-project goes back
        to where that puts it. `folder` says which one it is, where that is known. It is sent by the next `send`."""
        item = self._store.get(item_id)
        here, elsewhere = self.goes_to(item, name, folder)
        meta = {key: value for key, value in item["external_meta"].items() if key not in ("refused", "elsewhere")}
        if elsewhere:
            meta["elsewhere"] = elsewhere
        return self._store.set_outside(item["id"], patch={"folder": str(here) if here else None}, meta=meta)

    def goes_to(self, item: dict[str, Any], name: str, folder: str | None = None) -> tuple[Path | None, str]:
        """Where `sort` would put a task: into this folder here, or else the name of one that only another computer has. A
        ValueError says why it cannot go there."""
        meta = item["external_meta"] or {}
        if not item["external_key"]:
            raise ValueError("This task is not from elsewhere.")
        if not self.knows(item):
            raise ValueError("This task is from another address.")
        stands = stands_in(item)
        if not name and not meta["main"] and stands.casefold() == self._folder_of(meta["there"]["place"]).casefold():
            raise ValueError(f"Its project {meta['place']} belongs to this folder." if stands else f"This task lies in the project {meta['place']}.")
        here = Path(folder) if folder else self._names.find(name)
        if here is not None or not name:
            return here, ""
        known = next((n for n in self.folder_names()[1] if n.casefold() == name.casefold()), None)
        if known is None:
            raise ValueError(f"Bridge knows no folder called {name!r}.")
        return None, known

    def knows(self, item: dict[str, Any]) -> bool:
        """Whether an item is a task of the source that is in use."""
        return self._source is not None and bool(item["external_key"]) and item["external_source"] == self._source.id

    def linked_to(self, chat: str) -> set[str]:
        """The tasks of this source that a chat is linked to."""
        items = self._store.outside(self._source.id) if self._source else []
        return {item["external_key"] for item in items if any(linked["session_id"] == chat for linked in item["sessions"])}

    def retry(self) -> None:
        """The operator has clicked: try again what was refused, and put away the tasks of projects that are gone."""
        self._forbidden = ""
        self._forget_refusals()
        if self.state.kind == "lost" and self._source is not None:
            for item in self._store.outside(self._source.id):
                if item["external_meta"]["there"]["place"] in self._lost:
                    self._put_away(item)
            self.state = replace(self.state, kind="ok", said="")
        self._lost = set()

    def _forget_refusals(self) -> None:
        for item in self._store.outside(self._source.id) if self._source else []:
            if "refused" in item["external_meta"]:
                self._write(item, {key: value for key, value in item["external_meta"].items() if key != "refused"})

    # ---- for the page ----

    def outside(self, item: dict[str, Any]) -> dict[str, Any] | None:
        """What the page is told of a task that came from a source, None for one that was made here."""
        meta = item["external_meta"]
        if not item["external_key"] or not meta:
            return None
        source = self._source if self.knows(item) else None
        section = {"kind": "folder", "name": name_of(item["folder"])}
        if source is not None and item["folder"] is None:
            if "elsewhere" in meta:
                section = {"kind": "elsewhere", "name": meta["elsewhere"]}
            else:
                section = {"kind": "sort", "name": ""} if meta["main"] else {"kind": "place", "name": meta["place"]}
        unsent = source is not None and self._unsent(item)
        waits_for = self.state.said if self.state.kind in ("silent", "key", "failed") else ""
        return {
            "label": source.label if source else item["external_source"].split(" ")[0].capitalize(),
            "key": item["external_key"],
            "url": item["external_url"],
            "stage": meta["there"]["stage"],
            "tags": meta["there"]["tags"],
            "made": meta["there"]["made"],
            "place": meta["place"],
            "main": meta["main"],
            "section": section,
            "fixed": [name for name, there in _FIELDS.items() if source is None or there not in source.takes],
            "unsent": unsent,
            "said": meta.get("refused", {}).get("folder", waits_for) if unsent else "",
            "gone": meta.get("gone", False),
        }


def stands_in(item: dict[str, Any]) -> str:
    """The name of the folder that a task is sorted into here, also when that folder is on another computer."""
    return name_of(item["folder"]) or (item["external_meta"] or {}).get("elsewhere", "")


def _with_those_above(place: str | None, places: dict[str, Place]) -> list[str]:
    """A project and those that it lies in, the nearest first."""
    found: list[str] = []
    while place in places and place not in found:
        found.append(place)
        place = places[place].parent
    return found


def _archived(place: str, places: dict[str, Place]) -> bool:
    """Whether a project is archived there, or one that it lies in."""
    return any(places[key].archived for key in _with_those_above(place, places))


def _with_those_below(left_out: Collection[str], places: dict[str, Place]) -> dict[str, str]:
    """The projects that are left out and those that lie in one, each with the one that was left out."""
    by = {key: next((above for above in _with_those_above(key, places) if above in left_out), None) for key in places}
    return {**{key: key for key in left_out}, **{key: above for key, above in by.items() if above is not None}}


def _lost(items: Iterable[dict[str, Any]]) -> str:
    items = list(items)
    names = sorted({item["external_meta"]["place"] for item in items})
    projects = f"project {names[0]}" if len(names) == 1 else f"projects {', '.join(names[:-1])} and {names[-1]}"
    whose = "Its" if len(names) == 1 else "Their"
    if len(items) == 1:
        return f"Bridge can no longer see the {projects}. {whose} task stays as it is here. Click to put it away."
    return f"Bridge can no longer see the {projects}. {whose} {len(items)} tasks stay as they are here. Click to put them away."
