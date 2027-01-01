from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Callable, Coroutine
from dataclasses import asdict
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from aiohttp import WSMsgType, web

from bridge import looks, share, system, usage
from bridge.adapter import Adapter
from bridge.backlog import BacklogError, BacklogStore, normalize_folder
from bridge.blueprints import (
    BlueprintError,
    blueprint_from_dict,
    blueprint_to_dict,
    blueprint_to_summary,
)
from bridge.about_tools import about, as_page
from bridge.claude_limits import ClaudeLimitsTracker
from bridge.codex_tracker import CodexTracker
from bridge.deck import DeckFeed
from bridge.eventlog import GapError
from bridge.foldernames import FolderNames, name_of
from bridge.helpers import HelperDesk
from bridge.ledger import Ledger
from bridge.mailbox import Mailbox
from bridge.manager import Manager
from bridge.opencode_limits import OpencodeLimits
from bridge.opencode_usage import reconcile as reconcile_opencode
from bridge.phone_door import PhoneDoor
from bridge.openers import OpenerError, open_file_uri
from bridge.paths import data_dir as default_data_dir, load_settings, save_settings
from bridge.readiness import Readiness
from bridge.session import Refused, Session
from bridge.tasksource import SOURCES, Entered, KeyProblem, Keys, SourceError, TaskSource, help_for, make
from bridge.tasksync import TaskSync
from bridge.toolserver import add_tool_routes
from bridge.triage import TriageDesk
from bridge.unsent import MAX_CHARS, Unsent, is_new_chat
from bridge.updates import Offer, UpdateError, Updates
from bridge.usage import Counter
from bridge.agy_limits import AgyLimits
from bridge.vibe_limits import VibeLimits

logger = logging.getLogger(__name__)

# The quiet start's two waits, behind names so a test can decide when its time is up.
_quiet_wait_for = asyncio.wait_for
_quiet_sleep = asyncio.sleep

DESK: web.AppKey[HelperDesk] = web.AppKey("desk", HelperDesk)
MAILBOX: web.AppKey[Mailbox] = web.AppKey("mailbox", Mailbox)
TRIAGE: web.AppKey[TriageDesk] = web.AppKey("triage", TriageDesk)
READINESS: web.AppKey[Readiness] = web.AppKey("readiness", Readiness)
COUNTER: web.AppKey[Counter] = web.AppKey("counter", Counter)

DECK_SECONDS = 0.15  # changes on the deck are collected for this long

# How often to look for a replaced harness CLI (a file stat, not a CLI call).
OPTIONS_CHECK_SECONDS = 60.0
# Whatever Bridge begins by itself after a start waits until its page has been there for a moment: the
# programs it runs for that would hold the window up, half a second for git alone (ON-043).
QUIET_SECONDS = 1.5
QUIET_WITHOUT_PAGE = 15.0  # when no page comes
# How often to look for new Codex logs, and to ask Claude and Codex for their limits.
CODEX_IMPORT_SECONDS = 60.0
# After a Codex turn ends in Bridge: look soon, and once more if codex had not written it yet.
CODEX_TURN_DELAYS = (1.0, 4.0)
LIMITS_SECONDS = 300.0
PHONE_LOOK_SECONDS = 5.0
SWAP_SECONDS = 600.0  # usage, with the other computer
# These wait for another computer, so they are answered whenever that is done. All others are answered one after another.
_SLOW_OPS = frozenset({"tasks_connect"})
_WHERE_FROM = ("external_source", "external_key", "external_url", "external_meta")
# What the page keeps in its own storage and Bridge keeps for it, because that is a new one at every start (gui/js/kept.js).
_PAGE_KEEPS = frozenset(
    f"bridge.{name}" for name in ("theme", "sidebar", "promptHistory", "agentsShelfCollapsed", "backlogSplit", "backlogCollapsed", "backlogLastLaunch", "wentOnTold")
)

_SAFE_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class Hooks:
    def __init__(self) -> None:
        self.sockets: set[web.WebSocketResponse] = set()
        self.needs_you_hook: Callable[[Session], None] | None = None
        self.restart_hook: Callable[[], None] | None = None  # closes Bridge and has it opened again; an UpdateError says why it cannot
        self.quit_hook: Callable[[], None] | None = None  # closes Bridge and every chat
        self.went_on = False  # a window was closed over a chat; the next ones say so until the operator has read it
        self.loop: asyncio.AbstractEventLoop | None = None
        self.unavailable_harnesses: dict[str, str] = {}
        self._locks: dict[web.WebSocketResponse, asyncio.Lock] = {}
        self._push_scheduled: bool = False
        self.codex_turn_done = asyncio.Event()
        self.opencode_turn_done = asyncio.Event()
        self.deck: DeckWindows | None = None
        self.phone: PhoneDoor | None = None  # the door for a phone, where there is one


class DeckWindows:
    """The windows that show the deck. They get its list once, then what changes. Without any, the list is only kept (ON-039)."""

    def __init__(self, hooks: Hooks, feed: DeckFeed) -> None:
        self.feed = feed
        self._hooks = hooks
        self._windows: set[web.WebSocketResponse] = set()
        self._soon: asyncio.TimerHandle | None = None
        self._later: asyncio.TimerHandle | None = None  # for who leaves the list by themselves
        self._sending: set[asyncio.Task[None]] = set()

    def touch(self) -> None:
        """Something happened that the deck may show."""
        if not self._windows or self._soon is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # another thread; the loop looks for itself
            if self._hooks.loop is not None and not self._hooks.loop.is_closed():
                self._hooks.loop.call_soon_threadsafe(self.touch)
            return
        self._soon = loop.call_later(DECK_SECONDS, self._send)

    def open(self, ws: web.WebSocketResponse) -> dict[str, Any]:
        self._send()  # the others get what is new first, so that the numbers go on from this list for everybody
        self._windows.add(ws)
        self._look_again()
        return self.feed.snapshot()

    def close(self, ws: web.WebSocketResponse) -> None:
        self._windows.discard(ws)

    def _send(self) -> None:
        if self._soon is not None:
            self._soon.cancel()
            self._soon = None
        changes = self.feed.take_changes()
        if changes is not None:
            for ws in self._windows:
                task = asyncio.get_running_loop().create_task(self._send_to(ws, {"type": "deck", **changes}))
                self._sending.add(task)
                task.add_done_callback(self._sending.discard)
        self._look_again()

    async def _send_to(self, ws: web.WebSocketResponse, frame: dict[str, Any]) -> None:
        try:
            await _send_json_locked(self._hooks, ws, frame)
        except Exception:
            self.close(ws)

    def _look_again(self) -> None:
        if self._later is not None:
            self._later.cancel()
            self._later = None
        due = self.feed.next_due() if self._windows else None
        if due is not None:
            self._later = asyncio.get_running_loop().call_later(max(0.0, due - time.time()) + 0.05, self._send)


async def _send_json_locked(
    hooks: Hooks, ws: web.WebSocketResponse, payload: dict[str, Any]
) -> None:
    if ws.closed:
        return
    lock = hooks._locks.get(ws)
    if lock is None:
        lock = asyncio.Lock()
        hooks._locks[ws] = lock
    async with lock:
        if not ws.closed:
            await ws.send_json(payload)


async def say_closing(hooks: Hooks, why: str) -> None:
    """Tell every page that Bridge is going, so that none takes it for something that broke. `why`: "quit" or "restart"."""

    async def _tell(ws: web.WebSocketResponse) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(_send_json_locked(hooks, ws, {"type": "closing", "why": why}), 2.0)

    await asyncio.gather(*(_tell(ws) for ws in list(hooks.sockets)))


def make_manager(
    data_dir: Path,
    adapters: dict[str, Adapter],
    ledger: Ledger,
    hooks: Hooks,
) -> Manager:
    manager_box: list[Manager] = []

    def on_turn(session: Session, usage: dict[str, Any]) -> None:
        if session.harness == "codex":
            # Codex's own log is the only source of its rows; recording here too would count twice.
            hooks.codex_turn_done.set()
            on_change()
            return
        ledger.record(
            session.session_id,
            str(session.folder),
            session.harness,
            session.options.get("effort"),
            usage,
            time.time(),
            harness_session_id=session.harness_session_id,
        )
        if session.harness == "opencode":
            hooks.opencode_turn_done.set()
        on_change()

    async def _push_sessions() -> None:
        hooks._push_scheduled = False
        if not manager_box or not hooks.sockets:
            return
        frame = {"type": "sessions", "sessions": manager_box[0].summaries()}
        for ws in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, ws, frame)
            except Exception:
                pass

    def on_change() -> None:
        if hooks.deck is not None:
            hooks.deck.touch()
        if hooks.phone is not None:
            hooks.phone.on_change()
        if hooks._push_scheduled:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = hooks.loop
        if loop is None or loop.is_closed():
            return
        hooks._push_scheduled = True
        loop.call_soon_threadsafe(lambda: loop.create_task(_push_sessions()))

    def on_needs_you(session: Session) -> None:
        if hooks.needs_you_hook is not None:
            hooks.needs_you_hook(session)

    async def _push_activity(session_id: str, activity: dict[str, Any] | None) -> None:
        if not hooks.sockets:
            return
        frame = {"type": "activity", "session": session_id, "activity": activity}
        for ws in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, ws, frame)
            except Exception:
                pass

    def on_activity(session: Session, activity: dict[str, Any] | None) -> None:
        if hooks.phone is not None:
            hooks.phone.on_change()
        if not hooks.sockets:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = hooks.loop
        if loop is None or loop.is_closed():
            return
        payload = dict(activity) if isinstance(activity, dict) else None
        sid = session.session_id
        loop.call_soon_threadsafe(lambda: loop.create_task(_push_activity(sid, payload)))

    mgr = Manager(
        data_dir=Path(data_dir),
        adapters=adapters,
        rules_path=Path(data_dir) / "rules.json",
        on_turn=on_turn,
        on_change=on_change,
        on_needs_you=on_needs_you,
        ledger=ledger,
        on_activity=on_activity,
    )
    manager_box.append(mgr)

    async def _push_harness_options(harness: str, options: list[dict[str, Any]]) -> None:
        frame = {"type": "harness_options", "harness": harness, "options": options}
        for ws in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, ws, frame)
            except Exception:
                pass

    push_tasks: set[asyncio.Task[None]] = set()

    def on_harness_options(harness: str, options: list[dict[str, Any]]) -> None:
        task = asyncio.get_running_loop().create_task(_push_harness_options(harness, options))
        push_tasks.add(task)
        task.add_done_callback(push_tasks.discard)

    mgr.on_harness_options = on_harness_options

    hooks.deck = deck = DeckWindows(hooks, DeckFeed(mgr.sessions, mgr.model_label))

    def on_record(session: Session, record: dict[str, Any]) -> None:
        deck.feed.on_record(session, record)
        deck.touch()

    mgr.on_record = on_record
    return mgr


def _has_token(request: web.Request, token: str) -> bool:
    given = request.query.get("token", "")
    return bool(given) and secrets.compare_digest(given, token)


def _check_token(request: web.Request, token: str) -> None:
    if not _has_token(request, token):
        raise web.HTTPForbidden(text="Invalid token")


def _relation(msg: dict[str, Any]) -> str | None:
    """What the window says a new chat is to its parent. Helpers are made by Bridge only."""
    given = msg.get("relation")
    return given if given in ("handoff", "blueprint") else None


def _safe_filename(raw: str | None) -> str:
    decoded = unquote(raw or "file")
    base = decoded.replace("\\", "/").rsplit("/", 1)[-1]
    cleaned = _SAFE_NAME_RE.sub("_", base).replace("..", "_").lstrip(".")
    return cleaned or "file"


def build_app(
    manager: Manager,
    ledger: Ledger,
    hooks: Hooks,
    token: str,
    gui_dir: Path,
    data_dir: Path,
    *,
    claude_dir: Path | None = None,
    backlog: BacklogStore | None = None,
    codex: CodexTracker | None = None,
    claude_limits: ClaudeLimitsTracker | None = None,
    vibe: VibeLimits | None = None,
    agy: AgyLimits | None = None,
    opencode: OpencodeLimits | None = None,
    updates: Updates | None = None,
    readiness: Readiness | None = None,
) -> web.Application:
    app = web.Application(client_max_size=64 * 1024 * 1024)
    gui_root = Path(gui_dir).resolve()
    data_root = Path(data_dir).resolve()
    counter = Counter(
        ledger,
        data_root,
        harnesses=lambda: manager.adapters,
        open_claude_chats=lambda: [(s.session_id, s.harness_session_id) for s in manager.sessions() if s.harness == "claude"],
        claude_dir=claude_dir,
        codex=codex,
        claude_limits=claude_limits,
        vibe=vibe,
        agy=agy,
        opencode=opencode,
        model_label=manager.model_label,
    )
    app[COUNTER] = counter
    backlog_store = backlog if backlog is not None else BacklogStore(data_root / "backlog.sqlite")
    exports_dir = data_root / "backlog_exports"
    unsent = Unsent(data_root / "unsent.json")
    page_keeps = Unsent(data_root / "page.json")  # kept in the same way, by the name each has in the page's storage

    async def _push_backlog_changed() -> None:
        if not hooks.sockets:
            return
        frame = {"type": "backlog_changed"}
        for sock in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, sock, frame)
            except Exception:
                pass

    def _schedule_backlog_changed() -> None:
        _settle()
        asyncio.create_task(_push_backlog_changed())

    def _settle() -> None:
        """See whether an offered chat has finished. It costs little when nothing is offered, so it is asked after everything that can matter."""
        try:
            triage.settle()
        except Exception:
            logger.exception("Bridge could not see which offered chats have finished")

    # Tasks from elsewhere (ON-047).
    task_keys = Keys(data_root / "sources")
    task_sync = TaskSync(
        backlog_store, FolderNames(lambda: [f["path"] for f in load_settings(data_root)["saved_folders"]], backlog_store.folders), _schedule_backlog_changed
    )

    async def _send_unsent(sock: web.WebSocketResponse, key: str, text: str) -> None:
        try:
            await _send_json_locked(hooks, sock, {"type": "unsent", "key": key, "text": text})
        except Exception:
            pass

    def _put_in_the_box(chat: str, text: str) -> None:
        """Bridge itself puts a text into the message box of a chat, in every window."""
        unsent.keep(chat, text)
        for sock in list(hooks.sockets):
            asyncio.create_task(_send_unsent(sock, chat, text))

    def _keep_in_box(chat: str, text: str) -> bool:
        """Behind what stands there, never in its place. False when the box would be too long to be kept at all."""
        before = unsent.in_chats({chat}).get(chat, "")
        both = f"{before}\n\n{text}" if before else text
        if len(both) > MAX_CHARS:
            return False
        _put_in_the_box(chat, both)
        return True

    manager.keep_in_box = _keep_in_box

    # What a triage chat can do beyond any other chat (ON-047).
    triage = app[TRIAGE] = TriageDesk(
        manager,
        backlog_store,
        task_sync,
        ledger,
        usage=counter.summary,
        keep_unsent=_put_in_the_box,
        changed=_schedule_backlog_changed,
        first_line=lambda: load_settings(data_root)["task_source"]["first_line"],
    )
    # Chats asking other models (ON-039). `serve` tells it the server's address; until then no chat gets its tools.
    mailbox = app[MAILBOX] = Mailbox(manager, data_root)
    desk = app[DESK] = HelperDesk(manager, ledger, data_root, mailbox, more=triage)
    triage.load_models = desk.load_models
    manager.tool_server_for = desk.server_for

    async def _stop_chat(chat: str) -> None:
        if not desk.stop(chat):  # a helper that is on its way has no chat yet
            await manager.get(chat).stop()
        _settle()

    manager.stop_chat = _stop_chat

    def _on_session_idle(session: Session) -> None:
        mailbox.on_idle(session)
        _settle()

    manager.on_session_idle = _on_session_idle
    manager.on_prompt_taken = triage.prompt_taken
    manager.preface = desk.preface
    manager.worker_for = desk.worker_for_new

    def _on_session_ended(session: Session, turn_id: str | None, how: str) -> None:
        desk.on_session_ended(session, turn_id, how)
        mailbox.on_ended(session, turn_id, how)

    manager.on_session_ended = _on_session_ended
    to_the_deck = manager.on_record

    def _on_record(session: Session, record: dict[str, Any]) -> None:
        mailbox.on_record(session, record)
        desk.on_record(session, record)
        if record["kind"] == "turn_done" and (keys := task_sync.linked_to(session.session_id)):
            task_sync.poke(keys)
        if to_the_deck is not None:
            to_the_deck(session, record)

    manager.on_record = _on_record
    # Which window has which box for a new chat, so that a second one does not take its text away; and
    # the window behind each open page. A page that is loaded anew is the same window.
    box_window: dict[str, str] = {}
    windows: dict[web.WebSocketResponse, str] = {}

    swap = share.Swap(counter, ledger, data_root, lambda: str(load_settings(data_root)["other_computer"]))
    swaps: set[asyncio.Task[None]] = set()

    async def _swap_usage() -> None:
        await swap.now()
        await _push_usage_changed()

    def _swap_soon() -> None:
        """In the background: the other computer may take half a minute, and a page's requests wait for each other."""
        task = asyncio.create_task(_swap_usage())
        swaps.add(task)
        task.add_done_callback(swaps.discard)

    def _session_summary_map() -> dict[str, dict[str, Any]]:
        return {str(s["session_id"]): s for s in manager.summaries()}

    def _enrich_backlog_item(
        item: dict[str, Any], summaries_by_id: dict[str, dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        smap = summaries_by_id if summaries_by_id is not None else _session_summary_map()
        enriched_sessions: list[dict[str, Any]] = []
        for entry in item.get("sessions") or []:
            sid = str(entry["session_id"])
            live = smap.get(sid)
            if live is not None:
                enriched_sessions.append(
                    {
                        "session_id": sid,
                        "role": str(entry["role"]),
                        "created_at": float(entry["created_at"]),
                        "exists": True,
                        "title": live.get("title"),
                        "state": live.get("state"),
                        "harness": live.get("harness"),
                        "model": live.get("model"),
                        "unseen_done": bool(live.get("unseen_done", False)),
                    }
                )
            else:
                enriched_sessions.append(
                    {
                        "session_id": sid,
                        "role": str(entry["role"]),
                        "created_at": float(entry["created_at"]),
                        "exists": False,
                    }
                )
        out = {name: value for name, value in item.items() if name != "external_meta"}
        out["sessions"] = enriched_sessions
        out["outside"] = task_sync.outside(item)
        return out

    # Tasks from elsewhere (ON-047): the source that the settings name.
    tasks_problem = ""  # why the source that the settings name cannot even be asked
    leaving: set[asyncio.Task[None]] = set()

    def _use_task_source() -> None:
        """The source that the settings name from now on, or none."""
        nonlocal tasks_problem
        setting, before, source = load_settings(data_root)["task_source"], task_sync.source, None
        tasks_problem = ""
        if setting["on"]:
            try:
                source = make(setting["kind"], task_keys)
            except (SourceError, ValueError) as exc:
                tasks_problem = str(exc)
        task_sync.use(source, setting)
        if before is not None:
            closing = asyncio.create_task(before.close())
            leaving.add(closing)
            closing.add_done_callback(leaving.discard)

    _use_task_source()

    def _task_source() -> dict[str, Any] | None:
        """What the page is told of the source, None when none is connected."""
        setting, source, state = load_settings(data_root)["task_source"], task_sync.source, task_sync.state
        if not setting["on"]:
            return None
        here, elsewhere = task_sync.folder_names()
        return {
            "kind": state.kind if source else "key",
            "said": state.said if source else tasks_problem,
            "at": state.at,
            "label": SOURCES[setting["kind"]][0],
            "address": source.address if source else task_keys.address(setting["kind"]),
            "takes": sorted(source.takes) if source else [],
            "first_line": setting["first_line"],
            "places": [{"key": p.key, "title": p.title, "parent": p.parent} for p in task_sync.all_places if not p.archived],
            "main": task_sync.main,
            "folders": list(here),
            "elsewhere": elsewhere,
        }

    async def _connect_tasks(kind: str, address: str, key: str) -> dict[str, Any]:
        """Try everything Bridge will read, and only then keep address and key and turn the source on."""
        if not key.strip():
            raise Refused("Enter the key too.")
        trial: TaskSource | None = None
        try:
            trial = make(kind, Entered(address, key))
            await trial.greet()
            await trial.places()
            await trial.folder_names()
            for task in (await trial.open_tasks())[:1]:
                await trial.task(task.key)
        except (SourceError, ValueError) as exc:
            raise Refused(str(exc)) from None
        finally:
            if trial is not None:
                await trial.close()
        same = trial.address == task_keys.address(kind)
        task_keys.save(kind, trial.address, key.strip())
        save_settings(data_root, {"task_source": {"on": True, "kind": kind, **({} if same else {"place": "", "left_out": []})}})
        _use_task_source()
        await task_sync.look()  # so the answer has the projects, and says how it stands
        return {"source": _task_source()}

    def _refuse_what_is_fixed(item: dict[str, Any], patch: dict[str, Any]) -> None:
        """What a source does not take back is changed there, or the next look would undo it."""
        if any(name in patch for name in _WHERE_FROM):
            raise Refused("Only Bridge says where a task comes from.")
        said = task_sync.outside(item)
        changed = {name for name in ("title", "body", "priority") if name in patch and patch[name] != item[name]}
        status = patch.get("status")
        if status not in (None, "archived") and (status == "done") != (item["status"] == "done"):
            changed.add("done")
        if said is not None and changed & set(said["fixed"]):
            raise Refused(f"This is changed in {said['label']}.")

    def _sort_there_too(item: dict[str, Any], folder: str | None) -> None:
        """A task from elsewhere that goes into another folder here gets its tag there."""
        stands = task_sync.outside(item)
        if stands is None or not task_sync.knows(item):
            return
        if normalize_folder(folder)[1] != item["folder_key"] or (not folder and stands["section"]["kind"] == "elsewhere"):
            task_sync.sort(item["id"], name_of(folder), folder or None)

    def _still_in(item_id: str, folder_key: str) -> bool:
        """Whether an item stands in this folder now. What a page shows can be a moment old."""
        try:
            return backlog_store.get(str(item_id))["folder_key"] == folder_key
        except BacklogError:
            return False

    def _send_soon(item: dict[str, Any]) -> None:
        """If something of it is not sent yet. Every other save asks nobody: there is one for each word that the operator writes."""
        stands = task_sync.outside(item)
        if stands is not None and stands["unsent"]:
            task_sync.poke("send")

    def _update_state() -> dict[str, Any]:
        state = offer.state if offer is not None else None
        return {"state": asdict(state) if state is not None else None}

    async def _push_update_state() -> None:
        for sock in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, sock, {"type": "update_state", **_update_state()})
            except Exception:
                pass

    offer = Offer(updates, lambda: bool(load_settings(data_root)["look_for_updates"]), _push_update_state) if updates is not None else None

    def _at_work() -> int:
        return sum(s["at_work"] for s in manager.summaries())

    async def _open_again(agreed: int) -> dict[str, Any]:
        """Close Bridge and open it again. Chats that are at work are stopped by that, so the page asks first; ``agreed`` is how
        many of them the operator has said yes to."""
        working = _at_work()
        if working > agreed:
            return {"working": working}
        if hooks.restart_hook is None:
            raise Refused("Quit Bridge and start it again. It cannot do that by itself here.")
        try:
            await asyncio.to_thread(hooks.restart_hook)
        except UpdateError as exc:
            raise Refused(str(exc)) from exc
        return {}

    async def _quit(agreed: int) -> dict[str, Any]:
        """Close Bridge and every chat, asked for in the same way."""
        working = _at_work()
        if working > agreed:
            return {"working": working}
        if hooks.quit_hook is None:
            raise Refused("Bridge cannot quit by itself here.")
        hooks.quit_hook()
        return {}

    window_connected = asyncio.Event()
    quiet_over = asyncio.Event()

    async def _a_window() -> None:
        """When Bridge's start is over and a window is open."""
        await quiet_over.wait()
        while not hooks.sockets:
            window_connected.clear()
            await window_connected.wait()

    async def handle_ws(request: web.Request) -> web.WebSocketResponse:
        _check_token(request, token)
        ws = web.WebSocketResponse(max_msg_size=64 * 1024 * 1024)
        await ws.prepare(request)
        hooks.sockets.add(ws)
        window_connected.set()
        hooks._locks[ws] = asyncio.Lock()
        if hooks.went_on and "bridge.wentOnTold" not in page_keeps.in_chats(_PAGE_KEEPS):
            with contextlib.suppress(Exception):  # a page that has gone already: the next one is told
                await _send_json_locked(hooks, ws, {"type": "went_on"})
        subs: dict[str, asyncio.Task[None]] = {}

        async def _cancel_sub(session_id: str) -> None:
            task = subs.pop(session_id, None)
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        async def _pump(session_id: str, stream: Any) -> None:
            try:
                async for record in stream:
                    await _send_json_locked(
                        hooks,
                        ws,
                        {"type": "event", "session": session_id, "record": record},
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Subscription pump failed for session %s", session_id)

        async def _dispatch(msg: dict[str, Any]) -> tuple[dict[str, Any], Callable[[], None] | None]:
            op = msg.get("op")
            if op == "list":
                return {"sessions": manager.summaries()}, None

            if op == "harnesses":
                settings = load_settings(data_root)
                harnesses: dict[str, Any] = {}
                for name, adapter in manager.adapters.items():
                    caps = adapter.capabilities()
                    state, says = readiness.of(name)
                    harnesses[name] = {
                        "about": as_page(about(name, adapter)),
                        "ready": {"state": state, "says": says},
                        "capabilities": {
                            "images": caps.images,
                            "deny_note": caps.deny_note,
                            "app_rules": caps.app_rules,
                        },
                        "options": manager.cached_options(name),
                        "works": "work" in caps.helper_kinds,
                    }
                return {
                    "harnesses": harnesses,
                    # Those that are not here and still have to be named: the ones said to be unavailable, and those of the chats there are.
                    # One that is optional and nowhere stays nowhere.
                    "absent": {
                        name: as_page(about(name))
                        for name in sorted({*hooks.unavailable_harnesses, *(s.harness for s in manager.sessions())} - set(harnesses))
                    },
                    "unavailable": dict(hooks.unavailable_harnesses),
                    "hidden_commands": settings.get("hidden_commands", {}),
                    "default_harness": settings.get("default_harness", "claude"),
                }, None

            if op == "probe":
                harness = str(msg["harness"])
                opts = await manager.probe(harness)
                return {"options": opts}, None

            if op == "create":
                folder = Path(str(msg["folder"]))
                harness = str(msg["harness"])
                options = dict(msg.get("options") or {})
                title = msg.get("title")
                parent_sid = msg.get("parent_session_id")
                blueprint = msg.get("blueprint") if isinstance(msg.get("blueprint"), dict) else None
                sess = await manager.create(
                    folder,
                    harness,
                    options,
                    title=str(title) if title is not None else None,
                    parent_session_id=str(parent_sid) if parent_sid else None,
                    blueprint=blueprint,
                    relation=_relation(msg),
                )
                return {"session_id": sess.session_id, "incarnation": sess.incarnation}, None

            if op == "resume":
                sid = str(msg["session"])
                sess = await manager.resume(sid)
                return {"session_id": sess.session_id, "incarnation": sess.incarnation}, None

            if op == "subscribe":
                sid = str(msg["session"])
                from_seq = int(msg.get("from_seq", 1))
                await _cancel_sub(sid)
                sess = manager.get(sid)
                try:
                    stream = sess.log.subscribe(from_seq)
                except GapError:
                    await _send_json_locked(hooks, ws, {"type": "gap", "session": sid})
                    return {"subscribed": False, "gap": True}, None

                def _start_pump() -> None:
                    subs[sid] = asyncio.create_task(_pump(sid, stream))
                    cur_act = sess.activity
                    if cur_act is not None and sess.state in {"working", "starting"}:
                        asyncio.create_task(
                            _send_json_locked(
                                hooks,
                                ws,
                                {"type": "activity", "session": sid, "activity": cur_act},
                            )
                        )

                return {"subscribed": True}, _start_pump

            if op == "unsubscribe":
                sid = str(msg["session"])
                await _cancel_sub(sid)
                return {"unsubscribed": True}, None

            if op == "send":
                sess = manager.get(str(msg["session"]))
                await sess.send(int(msg["incarnation"]), list(msg["blocks"]))
                return {}, None

            if op == "answer":
                sess = manager.get(str(msg["session"]))
                await sess.answer(
                    int(msg["incarnation"]),
                    str(msg["request_id"]),
                    str(msg["input_hash"]),
                    dict(msg["answer"]),
                )
                return {}, None

            if op == "answer_card":
                sess = manager.get(str(msg["session"]))
                outcome = await sess.answer_card(int(msg["incarnation"]), str(msg["card"]), str(msg["hash"]), msg["answer"])
                return {"outcome": outcome}, None

            if op == "interrupt":
                sess = manager.get(str(msg["session"]))
                await sess.interrupt(int(msg["incarnation"]))
                return {}, None

            if op == "deck_open":
                return (hooks.deck.open(ws) if hooks.deck is not None else {"seq": 0, "full": True, "agents": [], "messages": []}), None

            if op == "deck_close":
                if hooks.deck is not None:
                    hooks.deck.close(ws)
                return {}, None

            if op == "looks":
                return {"looks": await asyncio.to_thread(looks.list_looks, data_root)}, None

            if op == "look_get":
                look = await asyncio.to_thread(looks.read_look, data_root, str(msg["name"]))
                return ({"problem": look} if isinstance(look, str) else {"look": look}), None

            if op == "helper_ask_first":
                desk.ask_first(str(msg["session"]), str(msg["harness"]), str(msg["model"]))
                return {}, None

            if op == "end_worker":
                desk.end_worker(str(msg["session"]))
                return {}, None

            if op == "send_queued":
                sess = manager.get(str(msg["session"]))
                await sess.send_queued(int(msg["incarnation"]))
                return {}, None

            if op == "discard_queued":
                sess = manager.get(str(msg["session"]))
                await sess.discard_queued(int(msg["incarnation"]))
                return {}, None

            if op == "set_option":
                sess = manager.get(str(msg["session"]))
                await sess.set_option(
                    int(msg["incarnation"]), str(msg["name"]), str(msg["value"])
                )
                return {}, None

            if op == "set_approval":
                sess = manager.get(str(msg["session"]))
                await sess.set_approval(int(msg["incarnation"]), str(msg["approval"]))
                return {}, None

            if op == "add_unsandboxed":
                manager.add_unsandboxed(str(msg["command"]))
                return {}, None

            if op == "seen":
                manager.mark_seen(str(msg["session"]))
                return {}, None

            if op == "usage":
                since = float(msg.get("since", 0.0))
                group_by = str(msg["group_by"])
                others = [other["id"] for other in share.others(data_root)]
                whose = msg.get("computer", "*")  # the number of another one, None for this one, or all of them
                machine = whose if whose is None or whose in others else others or None
                return {"rows": ledger.totals(since, group_by, with_quota=counter.has_plan_usage() or machine is not None, machine=machine)}, None

            if op == "usage_summary":
                both = usage.together(await counter.summary(), share.others(data_root))
                return {**both, "swap": asdict(swap.state), "monthly_spend_cap": load_settings(data_root).get("monthly_spend_cap")}, None

            if op == "swap_usage":
                _swap_soon()
                return {}, None

            if op == "rename":
                sid = str(msg["session"])
                new_title = manager.rename(sid, str(msg["title"]))
                return {"title": new_title}, None

            if op == "stop":
                await _stop_chat(str(msg["session"]))
                return {}, None

            if op == "delete_session":
                sid = str(msg["session"])
                await _cancel_sub(sid)
                await manager.delete_session(sid)
                unsent.keep(sid, "")
                return {"deleted": True}, None

            if op == "unsent":
                texts = unsent.in_chats({str(s["session_id"]) for s in manager.summaries()})
                own = {f"new:{box}" for box in msg.get("boxes") or ()}
                window = windows[ws] = str(msg.get("window") or id(ws))
                others = set(windows.values()) - {window}
                for key, text in unsent.in_new_chats().items():
                    # Its own boxes, and those whose window is gone: some box has to show them.
                    if key in own or box_window.get(key) not in others:
                        texts[key] = text
                        box_window[key] = window
                return {"texts": texts}, None

            if op == "keep_unsent":
                key, text = str(msg["key"]), msg["text"]
                if not isinstance(text, str):
                    raise Refused("Unsent text must be text.")
                if is_new_chat(key):
                    box_window[key] = windows.setdefault(ws, str(id(ws)))
                else:
                    manager.get(key)  # refused unless there is such a chat
                    for other in list(hooks.sockets):
                        if other is not ws:
                            asyncio.create_task(_send_unsent(other, key, text))
                unsent.keep(key, text)
                return {}, None

            if op == "keep_page":
                name, text = str(msg["key"]), msg["text"]
                if name not in _PAGE_KEEPS or not isinstance(text, str) or len(text) > MAX_CHARS:
                    raise Refused("Bridge does not keep that for the page.")
                page_keeps.keep(name, text)
                return {}, None

            if op == "get_settings":
                return {"settings": load_settings(data_root)}, None

            if op == "restart":
                return await _open_again(int(msg.get("anyway") or 0)), None

            if op == "quit":
                return await _quit(int(msg.get("anyway") or 0)), None

            if op == "save_settings":
                patch = msg.get("patch")
                if not isinstance(patch, dict):
                    raise Refused("Settings patch must be an object.")
                before = load_settings(data_root)
                try:
                    updated = save_settings(data_root, patch)
                except ValueError as exc:
                    raise Refused(str(exc)) from exc
                if offer is not None and updated["look_for_updates"] != before["look_for_updates"]:
                    offer.look_now()
                if updated["other_computer"] != before["other_computer"]:
                    if before["other_computer"]:
                        share.forget(data_root)
                    _swap_soon()
                if any(updated["task_source"][name] != before["task_source"][name] for name in ("on", "kind", "place", "left_out")):
                    _use_task_source()
                    task_sync.poke("look")
                elif updated["saved_folders"] != before["saved_folders"]:
                    task_sync.poke("look")  # a task's folder may be here now
                changed = updated["task_source"] != before["task_source"]
                return {"settings": updated}, _schedule_backlog_changed if changed else None

            if op == "update_state":
                return _update_state(), None

            if op == "install_update":
                if offer is None:
                    raise Refused("Bridge cannot do that here.")
                working = _at_work()
                if working > int(msg.get("anyway") or 0):
                    return {"working": working}, None
                try:
                    offer.take(str(msg["sha"]))
                except UpdateError as exc:
                    raise Refused(str(exc)) from exc
                return {}, None

            if op == "open_file":
                uri = str(msg["uri"])
                settings = load_settings(data_root)
                try:
                    res = await asyncio.to_thread(
                        open_file_uri, uri, settings["file_openers"]
                    )
                except OpenerError as exc:
                    raise Refused(str(exc)) from exc
                return res, None

            if op == "blueprints_list":
                raw_folder = msg.get("folder")
                folder_path = Path(str(raw_folder)) if raw_folder else None
                bps, warnings = manager.blueprints.list_all(folder=folder_path)
                return {
                    "blueprints": [blueprint_to_summary(bp) for bp in bps],
                    "warnings": warnings,
                }, None

            if op == "blueprint_get":
                bp_id = str(msg["blueprint_id"])
                raw_folder = msg.get("folder")
                folder_path = Path(str(raw_folder)) if raw_folder else None
                try:
                    bp, raw_md = manager.blueprints.get(bp_id, folder=folder_path)
                except BlueprintError as exc:
                    raise Refused(str(exc)) from exc
                return {"blueprint": blueprint_to_dict(bp), "raw_md": raw_md}, None

            if op == "blueprint_save":
                overwrite = bool(msg.get("overwrite", True))
                raw_md_in = msg.get("raw_md")
                bp_dict_in = msg.get("blueprint")
                try:
                    if isinstance(raw_md_in, str):
                        saved_bp, saved_raw = manager.blueprints.save(
                            raw_md_in, overwrite=overwrite
                        )
                    elif isinstance(bp_dict_in, dict):
                        bp_obj = blueprint_from_dict(bp_dict_in, source="library")
                        saved_bp, saved_raw = manager.blueprints.save(
                            bp_obj, overwrite=overwrite
                        )
                    else:
                        raise Refused("blueprint_save requires either 'blueprint' or 'raw_md'.")
                except BlueprintError as exc:
                    raise Refused(str(exc)) from exc
                return {"blueprint": blueprint_to_dict(saved_bp), "raw_md": saved_raw}, None

            if op == "blueprint_delete":
                name = str(msg["name"])
                try:
                    manager.blueprints.delete(name)
                except BlueprintError as exc:
                    raise Refused(str(exc)) from exc
                return {"deleted": True}, None

            if op == "blueprint_import":
                raw_md_in = str(msg["raw_md"])
                filename = msg.get("filename")
                overwrite = bool(msg.get("overwrite", False))
                try:
                    imp_bp, imp_raw = manager.blueprints.import_md(
                        raw_md_in,
                        filename=str(filename) if filename is not None else None,
                        overwrite=overwrite,
                    )
                except BlueprintError as exc:
                    raise Refused(str(exc)) from exc
                return {"blueprint": blueprint_to_dict(imp_bp), "raw_md": imp_raw}, None

            if op == "launch_blueprint":
                bp_id = str(msg["blueprint_id"])
                folder_path = Path(str(msg["folder"]))
                harness = str(msg.get("harness") or "")
                options = dict(msg.get("options") or {})
                inputs = msg.get("inputs") if isinstance(msg.get("inputs"), dict) else None
                parent_sid = msg.get("parent_session_id")
                auto_send = bool(msg.get("auto_send", True))
                title = msg.get("title")
                sess, sent_starter = await manager.launch_blueprint(
                    bp_id,
                    folder_path,
                    harness=harness or None,
                    options=options,
                    inputs=inputs,
                    parent_session_id=str(parent_sid) if parent_sid else None,
                    auto_send=auto_send,
                    title=str(title) if title is not None else None,
                    relation=_relation(msg),
                )
                return {
                    "session_id": sess.session_id,
                    "incarnation": sess.incarnation,
                    "sent_starter": sent_starter,
                }, None

            if op == "backlog_list":
                raw_folder = msg.get("folder")
                unassigned_only = False
                folder_arg: str | None = None
                if "folder" in msg and raw_folder is not None:
                    if isinstance(raw_folder, str) and not raw_folder.strip():
                        unassigned_only = True
                    else:
                        folder_arg = str(raw_folder)
                kind_arg = str(msg["kind"]) if msg.get("kind") else None
                status_arg = str(msg["status"]) if msg.get("status") else None
                include_archived = bool(msg.get("include_archived", False))
                try:
                    items = backlog_store.list_items(
                        folder=folder_arg,
                        unassigned_only=unassigned_only,
                        kind=kind_arg,
                        status=status_arg,
                        include_archived=include_archived,
                    )
                    counts = backlog_store.counts()
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                smap = _session_summary_map()
                return {
                    "items": [_enrich_backlog_item(it, smap) for it in items],
                    "counts": counts,
                    "source": _task_source(),
                    "offers": triage.shown_offers(),
                }, None

            if op == "offer_launch":  # of a triage; it writes each stage down by itself
                try:
                    launched = await triage.launch(
                        str(msg["offer"]),
                        folder=str(msg.get("folder") or ""),
                        harness=str(msg["harness"]),
                        options=dict(msg.get("options") or {}),
                        blueprint_id=str(msg["blueprint_id"]) if msg.get("blueprint_id") else None,
                        text=str(msg["text"]),
                        send=bool(msg.get("send", True)),
                    )
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                await asyncio.sleep(0)  # what lies in the message box of the new chat reaches the windows before this answer does
                return launched, None

            if op == "offer_copied":
                try:
                    triage.copied(str(msg["offer"]))
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                return {}, None

            if op == "offer_check":
                try:
                    await triage.check(str(msg["offer"]), str(msg["session"]))
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                return {}, None

            if op == "sorting_apply":
                return triage.sort(str(msg["session"]), str(msg["sorting"])), None

            if op == "tasks_known":
                kind = load_settings(data_root)["task_source"]["kind"]
                address = task_keys.address(kind)
                try:
                    key = bool(address and task_keys.key_for(kind, address))
                except KeyProblem:
                    key = False
                return {"kind": kind, "label": SOURCES[kind][0], "help": help_for(kind), "address": address, "key": key}, None

            if op == "tasks_connect":
                return await _connect_tasks(str(msg["kind"]), str(msg["address"]), str(msg["key"])), _schedule_backlog_changed

            if op == "tasks_look":
                if task_sync.source is None:
                    raise Refused(tasks_problem or "There is no task source here. Connect one in Settings.")
                if msg.get("again"):
                    task_sync.retry()
                task_sync.poke("look")
                return {"source": _task_source()}, _schedule_backlog_changed if msg.get("again") else None

            if op == "tasks_sort":
                try:
                    item = task_sync.sort(str(msg["item_id"]), str(msg["name"]).strip())
                except ValueError as exc:
                    raise Refused(str(exc)) from exc
                task_sync.poke("send")
                return {"item": _enrich_backlog_item(item)}, _schedule_backlog_changed

            if op == "backlog_get":
                item_id = str(msg["item_id"])
                try:
                    detail = backlog_store.get_detail(item_id)
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                detail["item"] = _enrich_backlog_item(detail["item"])
                return detail, None

            if op == "backlog_create":
                if any(name in msg for name in _WHERE_FROM):
                    raise Refused("Only Bridge says where a task comes from.")
                try:
                    created = backlog_store.create(
                        title=msg["title"],
                        body=msg.get("body", ""),
                        kind=msg.get("kind", "task"),
                        status=msg.get("status", "backlog"),
                        folder=msg.get("folder"),
                        parent_id=msg.get("parent_id"),
                        priority=msg.get("priority"),
                        default_harness=msg.get("default_harness"),
                        default_model=msg.get("default_model"),
                        default_effort=msg.get("default_effort"),
                        default_mode=msg.get("default_mode"),
                        default_blueprint_id=msg.get("default_blueprint_id"),
                        start_at=msg.get("start_at"),
                        due_at=msg.get("due_at"),
                    )
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                return {"item": _enrich_backlog_item(created)}, _schedule_backlog_changed

            if op == "backlog_update":
                item_id = str(msg["item_id"])
                patch = msg.get("patch")
                try:
                    item = backlog_store.get(item_id)
                    if isinstance(patch, dict):
                        _refuse_what_is_fixed(item, patch)
                        if "folder" in patch:
                            _sort_there_too(item, patch["folder"])
                    updated = backlog_store.update(item_id, patch)
                except ValueError as exc:
                    raise Refused(str(exc)) from exc
                _send_soon(updated)
                return {"item": _enrich_backlog_item(updated)}, _schedule_backlog_changed

            if op == "backlog_delete":
                item_id = str(msg["item_id"])
                try:
                    if backlog_store.get(item_id)["external_key"]:  # it stays where it comes from, so here it is only hidden
                        backlog_store.update(item_id, {"status": "archived"})
                        return {"hidden": True}, _schedule_backlog_changed
                    backlog_store.drop_snapshots(item_id, exports_dir)  # first, so that nothing of it is left when it is gone
                    backlog_store.delete(item_id)
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                return {"deleted": True}, _schedule_backlog_changed

            if op == "backlog_reorder":
                item_id = str(msg["item_id"])
                kwargs: dict[str, Any] = {
                    "status": msg.get("status"),
                    "before_id": msg.get("before_id"),
                    "after_id": msg.get("after_id"),
                }
                if "folder" in msg:
                    kwargs["folder"] = msg["folder"]
                try:
                    item = backlog_store.get(item_id)
                    _refuse_what_is_fixed(item, {"status": kwargs["status"]})
                    if "folder" in kwargs:
                        _, there = normalize_folder(kwargs["folder"])
                        if there != item["folder_key"]:  # it goes there also when the one that it was dropped beside is gone
                            kwargs |= {name: None for name in ("before_id", "after_id") if kwargs[name] and not _still_in(kwargs[name], there)}
                        _sort_there_too(item, kwargs["folder"])
                    reordered = backlog_store.reorder(item_id, **kwargs)
                except ValueError as exc:
                    raise Refused(str(exc)) from exc
                _send_soon(reordered)
                return {"item": _enrich_backlog_item(reordered)}, _schedule_backlog_changed

            if op == "backlog_extract_tasks":
                parent_id = str(msg["parent_id"])
                tasks = msg.get("tasks")
                try:
                    extracted = backlog_store.extract_tasks(parent_id, tasks)
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                smap = _session_summary_map()
                return {
                    "items": [_enrich_backlog_item(it, smap) for it in extracted["items"]],
                    "parent": _enrich_backlog_item(extracted["parent"], smap),
                }, _schedule_backlog_changed

            if op == "backlog_link_session":
                item_id = str(msg["item_id"])
                session_id = str(msg["session_id"])
                kwargs = {
                    "role": msg.get("role", "work"),
                    "mark_in_progress": bool(msg.get("mark_in_progress", False)),
                    "defaults": msg.get("defaults"),
                }
                if "folder" in msg:
                    kwargs["folder"] = msg["folder"]
                try:
                    if kwargs.get("folder"):
                        _sort_there_too(backlog_store.get(item_id), kwargs["folder"])
                    linked = backlog_store.link_session(item_id, session_id, **kwargs)
                except ValueError as exc:
                    raise Refused(str(exc)) from exc
                _send_soon(linked)
                return {"item": _enrich_backlog_item(linked)}, _schedule_backlog_changed

            if op == "backlog_export_md":
                try:
                    if msg.get("item_id"):
                        filename, markdown = backlog_store.export_item_markdown(str(msg["item_id"]))
                    elif "folder" in msg:
                        filename, markdown = backlog_store.export_folder_markdown(msg["folder"])
                    else:
                        raise Refused("backlog_export_md requires 'item_id' or 'folder'.")
                except BacklogError as exc:
                    raise Refused(str(exc)) from exc
                return {"filename": filename, "markdown": markdown}, None

            if op == "backlog_open_md":
                item_id = str(msg["item_id"])
                settings = load_settings(data_root)
                try:
                    snap_path = backlog_store.write_markdown_snapshot(item_id, exports_dir)
                    res = await asyncio.to_thread(
                        open_file_uri, snap_path.as_uri(), settings["file_openers"]
                    )
                except (BacklogError, OpenerError) as exc:
                    raise Refused(str(exc)) from exc
                return res, None

            raise Refused(f"Unknown op: {op!r}")

        async def _answer(req_id: Any, **said: Any) -> bool:
            """False when the page has gone meanwhile: it was loaded again, or its window is closed."""
            try:
                await _send_json_locked(hooks, ws, {"type": "reply", "id": req_id, **said})
            except ConnectionResetError:
                return False
            return True

        async def _take_up(frame: Any) -> None:
            req_id = None
            try:
                msg = frame.json()
                if not isinstance(msg, dict):
                    raise Refused("Request frame must be a JSON object.")
                req_id = msg.get("id")
                if msg.get("op") in _SLOW_OPS:
                    later = asyncio.create_task(_carry_out(msg))
                    slow.add(later)
                    later.add_done_callback(slow.discard)
                else:
                    await _carry_out(msg)
            except Refused as exc:
                await _answer(req_id, ok=False, error=str(exc))
            except Exception:
                logger.exception("Unhandled error while reading a WS message")
                await _answer(req_id, ok=False, error="Internal error")

        async def _carry_out(msg: dict[str, Any]) -> None:
            req_id = msg.get("id")
            try:
                result, after_reply = await _dispatch(msg)
                if await _answer(req_id, ok=True, result=result) and after_reply is not None:
                    after_reply()
            except Refused as exc:
                await _answer(req_id, ok=False, error=str(exc))
            except KeyError as exc:
                await _answer(req_id, ok=False, error=f"Unknown or missing field: {exc}")
            except Exception:
                logger.exception("Unhandled error while processing WS message")
                await _answer(req_id, ok=False, error="Internal error")

        slow: set[asyncio.Task[None]] = set()
        try:
            async for frame in ws:
                if frame.type == WSMsgType.TEXT:
                    await _take_up(frame)
        finally:
            for later in list(slow):
                later.cancel()
            for sid in list(subs):
                await _cancel_sub(sid)
            hooks.sockets.discard(ws)
            windows.pop(ws, None)
            if hooks.deck is not None:
                hooks.deck.close(ws)
            hooks._locks.pop(ws, None)

        return ws

    async def handle_upload(request: web.Request) -> web.Response:
        _check_token(request, token)
        session_id = request.query.get("session", "")
        if not _SAFE_SESSION_RE.fullmatch(session_id):
            raise web.HTTPBadRequest(text="Invalid session id")

        reader = await request.multipart()
        part = await reader.next()
        if part is None:
            raise web.HTTPBadRequest(text="No file uploaded")

        safe = _safe_filename(part.filename)
        dest_dir = (data_root / "attachments" / session_id).resolve()
        attachments_root = (data_root / "attachments").resolve()
        if not dest_dir.is_relative_to(attachments_root):
            raise web.HTTPBadRequest(text="Invalid session path")
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = (dest_dir / f"{uuid.uuid4().hex[:12]}-{safe}").resolve()
        if dest.parent != dest_dir:
            raise web.HTTPBadRequest(text="Invalid filename")

        with dest.open("wb") as f:
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                f.write(chunk)

        return web.json_response({"path": str(dest)})

    async def handle_index(request: web.Request) -> web.StreamResponse:
        index_path = gui_root / "index.html"
        if not index_path.is_file():
            raise web.HTTPNotFound()
        page = index_path.read_bytes()
        if system.NAME != "windows":
            # The page must not ask the browser which system it is: in time the two can be on different machines.
            page = page.replace(b'data-theme="bridge">', f'data-theme="bridge" data-system="{system.NAME}">'.encode(), 1)
        kept = page_keeps.in_chats(_PAGE_KEEPS)
        if kept and _has_token(request, token):  # the page itself is no secret, but the operator's messages are
            said = json.dumps(kept).replace("<", "\\u003c")  # or a message could end the script
            page = page.replace(b"<head>", f"<head>\n  <script>window.__kept = {said};</script>".encode(), 1)
        return web.Response(body=page, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-cache"})

    async def handle_look(request: web.Request) -> web.StreamResponse:
        """A picture of one of the operator's own looks for the deck."""
        _check_token(request, token)
        path = await asyncio.to_thread(looks.picture, data_root, request.match_info["name"], request.match_info["file"])
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Content-Type": looks.PICTURES[path.suffix.lower()], "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache"})

    async def handle_static(request: web.Request) -> web.StreamResponse:
        rel = request.match_info.get("tail", "")
        candidate = (gui_root / rel).resolve()
        if not candidate.is_relative_to(gui_root) or not candidate.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(candidate)

    async def _stop_counting(_app: web.Application) -> None:
        counter.close()

    async def _close_desk(_app: web.Application) -> None:
        await desk.close()

    async def _close_sockets(_app: web.Application) -> None:
        for ws in list(hooks.sockets):
            try:
                await ws.close()
            except Exception:
                pass

    async def _quiet_start(_app: web.Application) -> AsyncIterator[None]:
        async def _wait() -> None:
            try:
                await _quiet_wait_for(window_connected.wait(), QUIET_WITHOUT_PAGE)
                await _quiet_sleep(QUIET_SECONDS)
            except TimeoutError:
                pass
            quiet_over.set()
            manager.refresh_branches()

        task = asyncio.create_task(_wait())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _watch_options(_app: web.Application) -> AsyncIterator[None]:
        async def _loop() -> None:
            await quiet_over.wait()
            while True:
                try:
                    await manager.refresh_stale_options()
                except Exception:
                    logger.exception("Refreshing harness options failed")
                await asyncio.sleep(OPTIONS_CHECK_SECONDS)

        task = asyncio.create_task(_loop())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _watch_updates(_app: web.Application) -> AsyncIterator[None]:
        assert offer is not None

        async def _loop() -> None:
            await quiet_over.wait()
            await offer.run()

        task = asyncio.create_task(_loop())
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _push_usage_changed() -> None:
        for sock in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, sock, {"type": "usage_changed"})
            except Exception:
                pass

    async def _watch_other_computer(_app: web.Application) -> AsyncIterator[None]:
        async def _loop() -> None:
            await quiet_over.wait()
            while True:
                await window_connected.wait()
                if not hooks.sockets:
                    window_connected.clear()
                    continue
                if load_settings(data_root)["other_computer"]:
                    await _swap_usage()
                await asyncio.sleep(SWAP_SECONDS)

        task = asyncio.create_task(_loop())
        yield
        task.cancel()
        await swap.close()
        await asyncio.gather(task, *swaps, return_exceptions=True)

    async def _watch_tasks(_app: web.Application) -> AsyncIterator[None]:
        task = asyncio.create_task(task_sync.run(_a_window))
        yield
        await task_sync.settle()
        task.cancel()
        await asyncio.gather(task, *leaving, return_exceptions=True)
        if task_sync.source is not None:
            await task_sync.source.close()

    if readiness is None:
        readiness = Readiness(lambda: manager.adapters)
    app[READINESS] = readiness
    looks_again: set[asyncio.Task[None]] = set()
    ready_pushes: set[asyncio.Task[None]] = set()

    async def _push_ready(harness: str) -> None:
        state, says = readiness.of(harness)
        frame = {"type": "harness_ready", "harness": harness, "ready": {"state": state, "says": says}}
        for sock in list(hooks.sockets):
            try:
                await _send_json_locked(hooks, sock, frame)
            except Exception:
                pass

    def _ready_changed(harness: str) -> None:
        task = asyncio.create_task(_push_ready(harness))
        ready_pushes.add(task)
        task.add_done_callback(ready_pushes.discard)

    def _look_again(look: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(look)
        looks_again.add(task)
        task.add_done_callback(looks_again.discard)

    def _chat_started(harness: str) -> None:
        # It may have been signed in at the computer since Bridge last looked.
        if readiness.of(harness)[0] != "ready":
            _look_again(readiness.look(harness))

    readiness.on_change = _ready_changed
    manager.on_chat_started = _chat_started
    manager.on_chat_failed = lambda harness: _look_again(readiness.look_after_failure(harness))

    async def _watch_readiness(_app: web.Application) -> AsyncIterator[None]:
        async def _look() -> None:
            await quiet_over.wait()
            await asyncio.gather(*(readiness.look(name) for name in manager.adapters))

        task = asyncio.create_task(_look())
        yield
        for each in (task, *looks_again, *ready_pushes):
            each.cancel()
        await asyncio.gather(task, *looks_again, *ready_pushes, return_exceptions=True)

    async def _limits_loop(name: str, tracker: AgyLimits | ClaudeLimitsTracker | CodexTracker | VibeLimits | OpencodeLimits) -> None:
        await quiet_over.wait()
        while True:
            # A phone that reads the usage counts as an open window here. It has no event to wake this, so look again soon.
            if not hooks.sockets and not (hooks.phone is not None and hooks.phone.wants_usage()):
                window_connected.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(window_connected.wait(), PHONE_LOOK_SECONDS)
                continue
            try:
                if await tracker.refresh_limits():
                    await _push_usage_changed()
            except Exception:
                logger.exception("Reading %s limits failed", name)
            await asyncio.sleep(LIMITS_SECONDS)

    async def _watch_agy_limits(_app: web.Application) -> AsyncIterator[None]:
        assert agy is not None
        task = asyncio.create_task(_limits_loop(about("agy").name, agy))
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _watch_claude_limits(_app: web.Application) -> AsyncIterator[None]:
        assert claude_limits is not None
        task = asyncio.create_task(_limits_loop(about("claude").name, claude_limits))
        yield
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def _watch_opencode_limits(_app: web.Application) -> AsyncIterator[None]:
        assert opencode is not None

        async def _fill_usage() -> None:
            await quiet_over.wait()
            while True:
                hooks.opencode_turn_done.clear()
                try:
                    if await asyncio.to_thread(reconcile_opencode, ledger, opencode.home / "opencode.db"):
                        await _push_usage_changed()
                except Exception:
                    logger.exception("Reading %s turn usage failed", about("opencode").name)
                await hooks.opencode_turn_done.wait()

        tasks = [
            asyncio.create_task(_limits_loop(f"{about('opencode').name} Go", opencode)),
            asyncio.create_task(_fill_usage()),
        ]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _watch_codex(_app: web.Application) -> AsyncIterator[None]:
        assert codex is not None

        async def _import() -> bool:
            try:
                if not await codex.import_logs():
                    return False
            except Exception:
                logger.exception("Importing %s logs failed", about("codex").name)
                return False
            await _push_usage_changed()
            manager._on_change()  # a pane's cost comes from these rows
            return True

        async def _import_loop() -> None:
            await quiet_over.wait()
            while True:
                await _import()
                try:
                    await asyncio.wait_for(hooks.codex_turn_done.wait(), CODEX_IMPORT_SECONDS)
                except TimeoutError:
                    continue
                hooks.codex_turn_done.clear()
                await asyncio.sleep(CODEX_TURN_DELAYS[0])
                if not await _import():
                    await asyncio.sleep(CODEX_TURN_DELAYS[1])

        tasks = [
            asyncio.create_task(_import_loop()),
            asyncio.create_task(_limits_loop(about("codex").name, codex)),
        ]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _watch_vibe(_app: web.Application) -> AsyncIterator[None]:
        assert vibe is not None

        async def _push_readings() -> None:
            """A session reads the allowance after each turn, between this loop's own looks."""
            while True:
                await vibe.changed.wait()
                vibe.changed.clear()
                await _push_usage_changed()

        tasks = [asyncio.create_task(_push_readings()), asyncio.create_task(_limits_loop(about("vibe").name, vibe))]
        yield
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    app.cleanup_ctx.append(_quiet_start)
    app.cleanup_ctx.append(_watch_options)
    app.cleanup_ctx.append(_watch_other_computer)
    app.cleanup_ctx.append(_watch_tasks)
    app.cleanup_ctx.append(_watch_readiness)
    if agy is not None:
        app.cleanup_ctx.append(_watch_agy_limits)
    if claude_limits is not None:
        app.cleanup_ctx.append(_watch_claude_limits)
    if codex is not None:
        app.cleanup_ctx.append(_watch_codex)
    if vibe is not None:
        app.cleanup_ctx.append(_watch_vibe)
    if opencode is not None:
        app.cleanup_ctx.append(_watch_opencode_limits)
    if offer is not None:
        app.cleanup_ctx.append(_watch_updates)
    app.on_shutdown.append(_stop_counting)
    app.on_shutdown.append(_close_desk)
    app.on_shutdown.append(_close_sockets)
    add_tool_routes(app, desk)
    app.router.add_get("/ws", handle_ws)
    app.router.add_post("/upload", handle_upload)
    app.router.add_get("/look/{name}/{file}", handle_look)
    app.router.add_get("/", handle_index)
    app.router.add_get("/index.html", handle_index)
    app.router.add_get("/{tail:.*}", handle_static)
    return app


async def serve(
    app: web.Application, hooks: Hooks, port: int = 0
) -> tuple[web.AppRunner, int]:
    hooks.loop = asyncio.get_running_loop()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    assert site._server is not None and site._server.sockets
    actual_port = int(site._server.sockets[0].getsockname()[1])
    app[DESK].base_url = f"http://127.0.0.1:{actual_port}"
    return runner, actual_port


def _cli_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bridge local web service")
    parser.add_argument("--fake", action="store_true", help="Use FakeAdapter only")
    parser.add_argument("--open", action="store_true", help="Open URL in default browser")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override app data dir")
    args = parser.parse_args(argv)

    if not args.fake:
        parser.error(
            "bridge.server is a development entry point and requires --fake "
            "(use 'bridge --browser' to run real harnesses in a browser)."
        )

    from bridge.adapters.fake import FakeAdapter

    data_path = args.data_dir or default_data_dir()
    gui_dir = Path(__file__).with_name("gui")
    prices_path = Path(__file__).with_name("prices.json")
    token = secrets.token_urlsafe(32)

    async def run() -> None:
        hooks = Hooks()
        ledger = Ledger(data_path / "ledger.sqlite", prices_path)
        manager = make_manager(data_path, {"fake": FakeAdapter()}, ledger, hooks)
        await manager.recover_after_restart()
        app = build_app(manager, ledger, hooks, token, gui_dir, data_path)
        runner, port = await serve(app, hooks, port=0)
        url = f"http://127.0.0.1:{port}/?token={token}"
        print(url, flush=True)
        if args.open:
            system.open_url(url)
        try:
            await asyncio.Event().wait()
        finally:
            await manager.stop_all()
            await runner.cleanup()

    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli_main())
