from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import math
import os
import time
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bridge import system
from bridge.about_tools import about
from bridge.adapter import Adapter, AdapterError, AdapterSession, ToolServer
from bridge.background import WAIT_SECONDS
from bridge.card_text import as_message, as_tool_answer, card_text, fits, whole
from bridge.eventlog import EventLog
from bridge.blueprints import has_bridge_tools
from bridge.events import Event
from bridge.foldershot import from_the_top
from bridge.requests import Request, RequestBook, StaleAnswer, input_hash, request_payload
from bridge.rules import Decision, Rules, decide
from bridge.worker_rules import may_run

logger = logging.getLogger(__name__)


class Refused(Exception):
    """Operator-visible refusal message."""

    def __init__(self, message: str, code: str = "failed") -> None:
        super().__init__(message)
        self.code = code  # one of the codes of docs/phone.md, "Acting"


_STOPPED_WHILE_STARTING = "This session was stopped while it was starting."

# A session that answers another chat (ON-039) gets no permission it was not started with.
_HELPER_FIXED = "A helper's model, effort and mode are fixed."
_HELPER_BUSY = "This chat is answering another chat. You can write here when it is done."
_HELPER_ANSWERS: dict[str, tuple[dict[str, Any], str]] = {  # request kind -> Bridge's answer, and how the card closes
    "permission": ({"allow": False, "note": "A helper cannot get permission for this. Work with the tools you have."}, "denied"),
    "question": ({"answers": {}}, "lost"),
    "plan": ({"approve": False, "note": "Nobody can approve a plan here. Write your report."}, "rejected"),
}
_NOTES = ("helper_call", "helper_report", "helper_review", "helper_rule", "chat_offer", "chat_offer_state", "sorting_offer", "sorting_offer_state")
_NO_COMMAND = "Bridge could not see what it would run"
_ANSWERS = frozenset({"text", "thinking", "tool_started", "usage", "history_cleared"})  # what only a harness says that has taken a message


def _end_of(reports: tuple[str, ...]) -> list[str]:
    """The line between reports and the message of the operator they go along with. No helper is told its number, so none can write this line."""
    numbers = " and ".join(f'"{number}"' for number in reports)
    return [f"\n[Bridge] End of report{'s' if len(reports) > 1 else ''} {numbers}. From here on the operator writes:\n"] if reports else []


def _is_command(blocks: list[dict[str, Any]]) -> bool:
    """Whether a message is a slash command."""
    first = next((str(b.get("text") or "") for b in blocks if b.get("type") == "text"), "")
    return first.lstrip().startswith("/")


@dataclass(frozen=True)
class Preface:
    """What Bridge puts in front of a message (ON-039). The log keeps it apart from what the operator wrote."""

    texts: tuple[str, ...] = ()
    reports: tuple[str, ...] = ()  # the numbers of the reports among them
    undo: Callable[[], None] | None = None  # called when the harness did not take the message


def _valid_ts(val: Any) -> float | None:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    f = float(val)
    return f if (math.isfinite(f) and f > 0.0) else None


def is_activity_record(record: dict[str, Any]) -> bool:
    """Return True when a log record represents real session activity.

    Excludes shutdown/crash-recovery stop markers, lost-request cleanup, and
    title updates (manual renames or restart backfills) so housekeeping events
    never scramble chronological timeline order.
    """
    kind = record.get("kind")
    data = record.get("data") if isinstance(record.get("data"), dict) else {}
    if kind in ("title", "helper_report", "helper_review", "helper_rule", "chat_offer_state", "sorting_offer_state"):
        return False
    if kind == "state" and data.get("state") == "stopped":
        return False
    if kind == "request_closed" and data.get("outcome") == "lost":
        return False
    return True


def derive_session_timestamps(
    records: list[dict[str, Any]],
    raw_meta: dict[str, Any] | None = None,
    meta_path: Path | None = None,
) -> tuple[float | None, float | None]:
    first_ts: float | None = None
    last_activity_ts: float | None = None
    last_any_ts: float | None = None

    for rec in records:
        ts = _valid_ts(rec.get("ts"))
        if ts is None:
            continue
        if first_ts is None:
            first_ts = ts
        last_any_ts = ts
        if is_activity_record(rec):
            if last_activity_ts is None or ts > last_activity_ts:
                last_activity_ts = ts

    raw_created = _valid_ts(raw_meta.get("created_at") if isinstance(raw_meta, dict) else None)
    raw_last = _valid_ts(raw_meta.get("last_active_at") if isinstance(raw_meta, dict) else None)

    created_at = first_ts if first_ts is not None else raw_created
    last_active_at = last_activity_ts if last_activity_ts is not None else raw_last
    if last_active_at is None:
        last_active_at = last_any_ts if last_any_ts is not None else created_at

    if (created_at is None or last_active_at is None) and meta_path is not None:
        try:
            mtime = _valid_ts(meta_path.stat().st_mtime)
        except OSError:
            mtime = None
        if mtime is not None:
            if created_at is None:
                created_at = mtime
            if last_active_at is None:
                last_active_at = mtime

    return created_at, last_active_at


class Session:
    def __init__(
        self,
        *,
        session_id: str,
        folder: Path,
        harness: str,
        adapter: Adapter | None,
        log: EventLog,
        meta_path: Path,
        app_dir: Path,
        get_rules: Callable[[], Rules],
        on_turn: Callable[[Session, dict[str, Any]], None],
        on_change: Callable[[], None],
        on_needs_you: Callable[[Session], None],
        on_options: Callable[[str, list[dict[str, Any]]], None],
        incarnation: int = 1,
        state: str = "starting",
        approval: str = "auto",
        options: dict[str, str] | None = None,
        title: str | None = None,
        title_custom: bool = False,
        harness_session_id: str | None = None,
        parent_session_id: str | None = None,
        started_by_tool_id: str | None = None,
        blueprint: dict[str, Any] | None = None,
        created_at: float | None = None,
        last_active_at: float | None = None,
        on_turn_done: Callable[[Session], None] | None = None,
        on_activity: Callable[[Session, dict[str, Any] | None], None] | None = None,
        tool_server: Callable[[Session], ToolServer | None] | None = None,
        on_ended: Callable[[Session, str | None, str], None] | None = None,
        relation: str | None = None,
        prompted: bool = False,
        helper: dict[str, Any] | None = None,
        work_dir: Path | None = None,
        on_record: Callable[[Session, dict[str, Any]], None] | None = None,
        worker: dict[str, Any] | None = None,
        preface: Callable[[Session, str], Preface] | None = None,
        on_idle: Callable[[Session], None] | None = None,
        on_prompt_taken: Callable[[Session], None] | None = None,
        on_failed: Callable[[Session], None] | None = None,
    ) -> None:
        self.session_id = session_id
        self.folder = Path(folder)
        self.harness = harness
        self._adapter = adapter
        self.log = log
        self._meta_path = Path(meta_path)
        self._app_dir = Path(app_dir)
        self._get_rules = get_rules
        self._on_turn = on_turn
        self._on_change = on_change
        self._on_needs_you = on_needs_you
        self._on_options = on_options
        self._on_turn_done = on_turn_done
        self._on_activity = on_activity
        self._on_record = on_record
        self._tool_server = tool_server
        # Told when a turn ends (session, turn id, "normal" | "interrupted" | "failed"), before a queued message goes
        # out, and at every stop (session, None, "stopped").
        self._on_ended = on_ended
        self._on_failed = on_failed  # told when the chat is "failed", whether it did not start or failed later

        self.incarnation = incarnation
        self.state = state
        self.approval = approval
        self.options: dict[str, str] = dict(options or {})
        self.title = title if title is not None else (self.folder.name or str(self.folder))
        self.title_custom = bool(title_custom)
        self.harness_session_id = harness_session_id
        self.parent_session_id = parent_session_id
        self.relation = relation  # what it is to its parent: "helper", "handoff", "blueprint", or "offer" when it was launched from a triage chat
        # A triage wrote what lies in its message box. Until the harness has taken a message, none that is sent here counts as the operator's word (ON-047).
        self.prompted = bool(prompted)
        # For a session that answers another chat: {"question", "kind": "folder" | "web" | "work", "lead", "open"}, and "reviews", the
        # session whose changes it reads, for a second model.
        self.helper: dict[str, Any] | None = copy.deepcopy(helper) if isinstance(helper, dict) else None
        self.work_dir: Path | None = Path(work_dir) if work_dir else None  # where it runs, when that is not `folder`
        self.started_by_tool_id = started_by_tool_id
        self.blueprint: dict[str, Any] | None = (
            copy.deepcopy(blueprint) if isinstance(blueprint, dict) else None
        )
        self.created_at: float | None = _valid_ts(created_at)
        self.last_active_at: float | None = _valid_ts(last_active_at)
        self.notify_waiting = self.notify_finished = False  # whether a phone is told (bridge/phone_notices.py)
        self.unseen_done = False
        self.last_turn: str | None = None  # the last one that ended
        self.queue_number = 0  # rises whenever what waits is another message, or none
        self._remembered: set[str] = set()
        self._card_data: dict[str, dict[str, Any]] = {}  # what was logged of each request, for its card on a phone
        self.state_since: float | None = None  # when it came to stand as it does, since this start of Bridge
        # The model that gets this chat's coding work: {"harness", "harness_label", "model", "model_label", "effort", "by": "words" | "card" | "setting",
        # "reviewer": {"model", "model_label", "effort"} | None}.
        self.worker: dict[str, Any] | None = copy.deepcopy(worker) if isinstance(worker, dict) else None
        self.work_out = False  # work handed over here is not finished, so an idle chat is not "done"
        self.held_reports: list[str] = []  # numbers of the reports that wait for the operator's next message
        self._preface = preface  # asked for each message as it goes out, with who wrote it
        self._on_idle = on_idle
        self._on_prompt_taken = on_prompt_taken  # told when `prompted` ends

        self._adapter_session: AdapterSession | None = None
        self._side_tasks: set[asyncio.Task[None]] = set()
        self._requests = RequestBook()
        self._own_cards: dict[str, asyncio.Future[dict[str, Any] | None]] = {}  # Bridge's own open cards
        self._not_sent = ""
        self._queued_blocks: list[dict[str, Any]] | None = None
        self._queued_origin = "operator"
        self._queued_cards: list[tuple[str, str]] | None = None  # of a phone's message: the cards it was written past
        self._current_turn_id: str | None = None
        self._send_queued_after_interrupt_turn_id: str | None = None
        self._send_queued_by_desk = False  # whether it was the desk that said so
        self._activity: dict[str, Any] | None = None
        self._last_activity_push: float = 0.0
        self.background: dict[str, dict[str, Any]] = {}  # commands and subagents that go on beside the turn, by task id

    @property
    def turn_id(self) -> str | None:
        """The turn it is in, or None."""
        return self._current_turn_id

    def end_helping(self) -> None:
        """This helper has given its answer. From now on the operator may write here."""
        if self.helper is not None:
            self.helper["open"] = False
            self._save_meta()
            self._on_change()

    def begin_helping(self, question: str) -> None:
        """This helper has answered before, and takes on the next piece. The operator cannot write here again until it is done."""
        if self.helper is not None:
            self.helper |= {"open": True, "question": question}
            self._save_meta()
            self._on_change()

    def was_answered(self) -> bool:
        """Whether the harness has ever said or done something here."""
        return any(record["kind"] in _ANSWERS for record in self.log.ends(lambda record: record["kind"] in _ANSWERS))

    def set_prompted(self, prompted: bool) -> None:
        self.prompted = prompted
        self._save_meta()

    def set_notify(self, waiting: bool, finished: bool) -> None:
        if (waiting, finished) == (self.notify_waiting, self.notify_finished):
            return
        self.notify_waiting, self.notify_finished = waiting, finished
        self._save_meta()
        self._on_change()

    def set_worker(self, worker: dict[str, Any] | None) -> None:
        self.worker = copy.deepcopy(worker)
        self._save_meta()
        self._on_change()

    @property
    def activity(self) -> dict[str, Any] | None:
        return dict(self._activity) if isinstance(self._activity, dict) else None

    @property
    def queued_blocks(self) -> list[dict[str, Any]] | None:
        return self._queued_blocks

    def open_cards(self) -> list[dict[str, Any]]:
        """What was logged of each request that is open, with how it is answered, the oldest first."""
        return [self._card_data[r.request_id] | {"answer_by": r.answer_by} for r in self._requests.open_requests()]

    def cards(self) -> list[dict[str, Any]]:
        """The open cards as a phone gets them, the oldest first. A text that is too big, or could not be made, is null."""
        cards = []
        for req in self._requests.open_requests():
            text = whole(req.card)
            cards.append({"id": req.request_id, "text": text, "hash": None if text is None else req.card_hash, "answer_by": req.answer_by})
        return cards

    def _open_message_cards(self) -> list[tuple[str, str | None]]:
        """The open cards that take a message for an answer, as a phone knows them."""
        return sorted((card["id"], card["hash"]) for card in self.cards() if card["answer_by"] == "message")

    def check_cards(self, cards: list[dict[str, str]]) -> None:
        """A message from a phone names exactly the message cards that were open when it was written."""
        if any(card_hash is None for _card, card_hash in self._open_message_cards()):  # a message would answer it unseen
            raise Refused("A card is open that can only be answered at the computer.", "cards_changed")
        if sorted((card["id"], card["hash"]) for card in cards) != self._open_message_cards():
            raise Refused("A card has opened or closed since this was written.", "cards_changed")

    def _card_of(self, data: dict[str, Any]) -> tuple[str | None, str | None]:
        """The text of a request that is being opened, and its hash. Made once: it is never written anew."""
        try:
            can = self._adapter is not None and self._adapter.capabilities().deny_note
            # A message can always say why, and on a card of Bridge's own the window always offers to.
            deny_note = data.get("answer_by") in ("message", "bridge") or can
            text = card_text({**data, "tool_name": about(self.harness, self._adapter).name, "deny_note": deny_note})
            return text, hashlib.sha256(text.encode("utf-8")).hexdigest()
        except Exception:
            logger.warning("Bridge cannot write a card of chat %s", self.session_id, exc_info=True)
            return None, None

    def seen(self, turn: str) -> bool:
        """Clear "not seen", if that turn is still the last one that ended. Whether it did."""
        if not self.unseen_done or turn != self.last_turn:
            return False
        self.unseen_done = False
        self._on_change()
        return True

    def report_activity(self, activity: dict[str, Any]) -> None:
        """Say what this session is doing, for the windows. It is not logged."""
        self._emit_activity(activity)

    def _emit_activity(self, activity: dict[str, Any] | None) -> None:
        if activity is None:
            if self._activity is None:
                return
            self._activity = None
            self._last_activity_push = 0.0
            if self._on_activity is not None:
                self._on_activity(self, None)
            return

        if self.state not in {"working", "starting"}:
            return

        now_mono = time.monotonic()
        prev = self._activity
        if (
            prev is not None
            and prev.get("kind") == activity.get("kind")
            and prev.get("tool_use_id") == activity.get("tool_use_id")
            and prev.get("status") == activity.get("status")
            and prev.get("description") == activity.get("description")
            and (now_mono - self._last_activity_push) < 0.4
        ):
            return

        payload = dict(activity)
        self._activity = payload
        self._last_activity_push = now_mono
        if self._on_activity is not None:
            self._on_activity(self, dict(payload))

    def _append(self, event: Event) -> dict[str, Any]:
        record = self.log.append(event)
        if event.kind in ("queued", "unqueued"):
            self.queue_number += 1
        ts = _valid_ts(record.get("ts"))
        if ts is not None:
            if self.created_at is None:
                self.created_at = ts
            if is_activity_record(record):
                if self.last_active_at is None or ts > self.last_active_at:
                    self.last_active_at = ts
        if self._on_record is not None:
            self._on_record(self, record)
        return record

    def _save_meta(self) -> None:
        self._meta_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "session_id": self.session_id,
            "folder": str(self.folder),
            "harness": self.harness,
            "harness_session_id": self.harness_session_id,
            "options": self.options,
            "approval": self.approval,
            "title": self.title,
            "title_custom": self.title_custom,
            "incarnation": self.incarnation,
            "parent_session_id": self.parent_session_id,
            "relation": self.relation,
            "prompted": self.prompted,
            "notify_waiting": self.notify_waiting,
            "notify_finished": self.notify_finished,
            "helper": self.helper,
            "work_dir": str(self.work_dir) if self.work_dir else None,
            "worker": self.worker,
            "started_by_tool_id": self.started_by_tool_id,
            "blueprint": self.blueprint,
            "created_at": self.created_at,
            "last_active_at": self.last_active_at,
        }
        self._meta_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def rename(self, title: str) -> str:
        cleaned = str(title).strip() if title is not None else ""
        if not cleaned:
            raise Refused("Session title cannot be empty.")
        self.title = cleaned
        self.title_custom = True
        self._save_meta()
        self._append(Event("title", {"title": cleaned}))
        self._on_change()
        return cleaned

    def apply_auto_title(
        self, title: str, *, turn_id: str | None = None, notify: bool = True
    ) -> bool:
        if self.title_custom:
            return False
        cleaned = " ".join(str(title or "").split())
        if not cleaned or cleaned == self.title:
            return False
        self.title = cleaned
        self._save_meta()
        self._append(Event("title", {"title": cleaned}, turn_id=turn_id))
        if notify:
            self._on_change()
        return True

    def _check_incarnation(self, incarnation: int) -> None:
        if incarnation != self.incarnation:
            raise Refused("This session was restarted. Refreshing.", "stale")

    def _check_live(self) -> AdapterSession:
        if self._adapter_session is None or self.state in {"stopped", "failed", "starting"}:
            raise Refused("This session is not running.", "not_running")
        return self._adapter_session

    def _has_blocking_request(self) -> bool:
        return any(r.answer_by in ("request", "bridge") for r in self._requests.open_requests())

    def _has_message_request(self) -> bool:
        return any(r.answer_by == "message" for r in self._requests.open_requests())

    def _set_state(self, new_state: str, *, force_log: bool = False) -> None:
        prev = self.state
        if new_state == prev and not force_log:
            return
        self.state = new_state
        record = self._append(
            Event("state", {"state": new_state, "incarnation": self.incarnation})
        )
        self.state_since = _valid_ts(record.get("ts"))
        if new_state not in {"working", "starting"}:
            self._emit_activity(None)
        if new_state in {"starting", "stopped", "failed"}:
            self.background.clear()  # it ends with the harness
        if new_state == "idle" and prev in {"working", "waiting"}:
            self.unseen_done = not self.work_out
        if new_state == "waiting" and prev != "waiting":
            self._on_needs_you(self)
        if new_state == "failed" and prev != "failed" and self._on_failed is not None:
            self._on_failed(self)
        self._on_change()
        if new_state == "idle" and self._on_idle is not None:
            self._on_idle(self)

    async def start(
        self, options: dict[str, str], resume_id: str | None
    ) -> None:
        if self._adapter is None:
            raise Refused(f"Harness '{self.harness}' is not available.")
        self._requests = RequestBook()
        self._remembered.clear()
        self._card_data = {}
        self._current_turn_id = None
        self._send_queued_after_interrupt_turn_id = None
        self.options.update(options)
        self._set_state("starting", force_log=True)
        self._save_meta()
        inc = self.incarnation
        problem = "The program ended while it was starting."

        async def _emit_for_incarnation(event: Event) -> None:
            nonlocal problem
            if self.incarnation != inc:
                return
            if event.kind == "error" and self.state == "starting":
                problem = str(event.data.get("message") or problem)
            await self._on_adapter_event(event)

        def _activity_for_incarnation(payload: dict[str, Any] | None) -> None:
            if self.incarnation != inc:
                return
            self._emit_activity(payload)

        extra: dict[str, Any] = {}
        caps = self._adapter.capabilities()
        triage = caps.triage and has_bridge_tools(self.blueprint, "triage")
        if self._tool_server is not None and (caps.asks_helpers or triage):
            server = self._tool_server(self)
            if server is not None:
                extra["tool_server"] = server

        await asyncio.to_thread(system.renew_desktop_variables)
        try:
            adapter_session = await self._adapter.open(
                self.work_dir or self.folder, dict(self.options), resume_id, _emit_for_incarnation, **extra
            )
        except Exception as exc:
            if self.state == "stopped" or self.incarnation != inc:
                raise Refused(_STOPPED_WHILE_STARTING) from exc
            self._append(Event("error", {"message": str(exc)}))
            self._set_state("failed")
            self._save_meta()
            raise Refused(str(exc)) from exc

        if self.state != "starting" or self.incarnation != inc:
            died = self.state == "failed" and self.incarnation == inc
            await self._close_adapter_quietly(adapter_session)
            raise Refused(problem if died else _STOPPED_WHILE_STARTING)

        set_activity = getattr(adapter_session, "set_activity_callback", None)
        if callable(set_activity):
            set_activity(_activity_for_incarnation)

        self._adapter_session = adapter_session
        self.harness_session_id = adapter_session.harness_session_id
        self._save_meta()
        self._set_state("idle")

    async def _on_adapter_event(self, event: Event) -> None:
        if event.replayed:
            return

        if event.kind == "request_opened":
            await self._handle_request_opened(event)
            return

        if event.kind == "state":
            requested = str(event.data.get("state") or "")
            if (
                requested == "working"
                # "waiting" on a card answered by message holds up nothing: the turn that asked is over.
                and (self.state == "idle" or (self.state == "waiting" and not self._has_blocking_request()))
                and self._current_turn_id is None
                and event.turn_id
            ):
                self._current_turn_id = event.turn_id
                self.unseen_done = False
                self._set_state("working")
            return

        if event.kind == "title":
            self.apply_auto_title(
                str(event.data.get("title") or ""), turn_id=event.turn_id
            )
            return

        record = self._append(event)

        if event.kind == "request_closed":
            req_id = str(event.data.get("request_id", ""))
            self._requests.close(req_id)
            if self.state == "waiting" and not self._has_blocking_request():
                self._set_state("working" if self._current_turn_id is not None else "idle")
            return

        if event.kind == "options":
            opts_list = event.data.get("options", [])
            if isinstance(opts_list, list):
                for item in opts_list:
                    if isinstance(item, dict) and "name" in item and "value" in item:
                        if item["name"] == "mode" and item["value"] != self.options.get("mode"):
                            self._remembered.clear()
                        self.options[str(item["name"])] = str(item["value"])
                self._save_meta()
                self._on_options(self.harness, opts_list)
                self._on_change()
            return

        if event.kind == "usage":
            self._on_turn(self, record["data"])
            return

        if event.kind == "task_started":
            self.background[str(event.data["task_id"])] = {**event.data, "ts": record["ts"]}
            if event.data.get("background"):
                asyncio.get_running_loop().call_later(WAIT_SECONDS + 1, self._on_change)  # nobody waits for it then, and the sidebar has to say so
            self._on_change()
            return

        if event.kind == "task_ended":
            self.background.pop(str(event.data["task_id"]), None)
            self._on_change()
            return

        if event.kind == "turn_done":
            await self._handle_turn_done(event)
            return

    def _permission_decision(self, data: dict[str, Any], plain: bool) -> Decision | None:
        if self.helper is not None or data["kind"] != "permission" or self._adapter is None:
            return None
        if data.get("remember_exact"):
            if data["input_hash"] in self._remembered:
                return Decision(True, "same request approved for this chat")
            return None
        can = self._adapter.capabilities()
        if not can.app_rules or (can.plain_only and not plain):
            return None
        if self.approval != "auto":
            return Decision(False, "Ask everything is on.")
        rules = self._get_rules()
        return decide(data.get("tool") or {}, bool(data.get("outside_sandbox")), self.folder,
                      [Path(d) for d in rules.write_dirs], rules, self._app_dir)

    async def _handle_request_opened(self, event: Event) -> None:
        payload = request_payload(event.data)
        h = input_hash(payload)
        completed = dict(event.data)
        plain = completed.pop("plain_command", False)  # the adapter's word for the rules only: not kept and not on the card
        completed["input_hash"] = h
        decision = self._permission_decision(completed, plain)
        if decision and not decision.allow and not completed.get("reason"):
            completed["reason"] = {
                "cannot parse": "Bridge could not safely parse this command.",
                "read outside session folder": "Read outside the session folder.",
                "edit outside session folder": "Edit outside the session folder.",
            }.get(decision.rule, decision.rule)
        # Nobody answers for a helper, and it asks often: no card to write.
        card, card_hash = (None, None) if self.helper is not None else self._card_of(completed)
        self._append(
            Event(
                "request_opened",
                {**completed, "card": whole(card), "card_hash": card_hash},
                turn_id=event.turn_id,
                parent_id=event.parent_id,
            )
        )

        req_id = str(completed["request_id"])
        kind = str(completed["kind"])
        answer_by = str(completed.get("answer_by", "request"))

        if self.helper is not None:
            answer, outcome = _HELPER_ANSWERS.get(kind, _HELPER_ANSWERS["permission"])
            rule = None
            if self.helper.get("kind") == "work" and kind == "permission":
                rule = self._why_not(completed.get("tool") or {})
                answer, outcome = ({"allow": False, "note": f"Refused: {rule}."}, "denied") if rule else ({"allow": True, "note": None}, "allowed")
            self._lose(req_id, event.turn_id, outcome, rule)
            if answer_by == "request" and self._adapter_session is not None:
                # On its own: an adapter passes on one event at a time, so whatever the answer sets off could not get past this one.
                self._on_the_side(self._answer_quietly(self._adapter_session, req_id, dict(answer)))
            return

        if decision and decision.allow:
            self._append(Event(
                "request_closed",
                {"request_id": req_id, "outcome": "allowed", "by": "auto", "rule": decision.rule},
                turn_id=event.turn_id, parent_id=event.parent_id,
            ))
            if answer_by == "request" and self._adapter_session is not None:
                # On its own, as for a helper: Vibe would wait for this event to be through.
                self._on_the_side(self._answer_quietly(self._adapter_session, req_id, {"allow": True, "note": None}))
            return

        self._card_data[req_id] = completed
        self._requests.open(req_id, kind, answer_by, payload, card, card_hash)
        if answer_by == "request":
            self._set_state("waiting")

    def _why_not(self, tool: dict[str, Any]) -> str | None:
        """Why this helper, which works, may not run a command. None when it may."""
        command = tool.get("command")
        if not isinstance(command, str):
            return _NO_COMMAND
        assert self.helper is not None
        try:
            top, here = from_the_top(self.folder)
            return may_run(command, top, secrets_near=bool(self.helper.get("secrets_near")), workdir=os.path.join(here, tool.get("workdir") or ""))
        except Exception:  # without an answer the helper would wait until its time is over
            logger.exception("Judging a helper's command failed")
            return _NO_COMMAND

    def _sync_harness_session_id(self) -> None:
        if (
            self._adapter_session is not None
            and self._adapter_session.harness_session_id
            and self._adapter_session.harness_session_id != self.harness_session_id
        ):
            self.harness_session_id = self._adapter_session.harness_session_id
            self._save_meta()

    # ---- Bridge's own cards (ON-039) ----

    def open_own_card(self, tool: dict[str, Any]) -> tuple[str, asyncio.Future[dict[str, Any] | None]]:
        """Ask the operator something for Bridge itself. The harness knows nothing of this card.

        The future gets the answer, or None when the card closed without one: its turn ended, or `close_own_card`.
        """
        request_id = f"bridge-{uuid.uuid4().hex[:10]}"
        data = {"request_id": request_id, "kind": "permission", "answer_by": "bridge", "tool": tool, "outside_sandbox": False}
        payload = request_payload(data)
        card, card_hash = self._card_of(data)
        logged = {**data, "input_hash": input_hash(payload), "card": whole(card), "card_hash": card_hash}
        self._append(Event("request_opened", logged, turn_id=self._current_turn_id))
        self._card_data[request_id] = data
        self._requests.open(request_id, "permission", "bridge", payload, card, card_hash)
        waiting: asyncio.Future[dict[str, Any] | None] = asyncio.get_running_loop().create_future()
        self._own_cards[request_id] = waiting
        self._set_state("waiting")
        return request_id, waiting

    def close_own_card(self, request_id: str) -> None:
        if self._requests.close(request_id) is None:
            return
        self._lose(request_id, self._current_turn_id)
        if self.state == "waiting" and not self._has_blocking_request():
            self._set_state("working" if self._current_turn_id is not None else "idle")

    def _lose(self, request_id: str, turn_id: str | None, outcome: str = "lost", rule: str | None = None) -> None:
        """Log that a request closed without the operator, and tell whoever waits for a card of Bridge's own."""
        data = {"request_id": request_id, "outcome": outcome, "by": "auto"} | ({"rule": rule} if rule else {})
        self._append(Event("request_closed", data, turn_id=turn_id))
        waiting = self._own_cards.pop(request_id, None)
        if waiting is not None and not waiting.done():
            waiting.set_result(None)

    def note(self, kind: str, data: dict[str, Any]) -> dict[str, Any]:
        """Add one of Bridge's own records to the log: about a helper, or about an offer of a triage."""
        if kind not in _NOTES:
            raise ValueError(f"Not a record of Bridge's own: {kind!r}")
        record = self._append(Event(kind, data, turn_id=self._current_turn_id))
        self._on_change()
        return record

    def report_error(self, message: str) -> None:
        """Say in the chat that Bridge itself could not go on."""
        self._append(Event("error", {"message": message}, turn_id=self._current_turn_id))
        self._on_change()

    def _ended(self, turn_id: str | None, how: str) -> None:
        self.last_turn = turn_id or self.last_turn
        if self._on_ended is not None:
            self._on_ended(self, turn_id, how)

    async def _handle_turn_done(self, event: Event) -> None:
        self._sync_harness_session_id()
        if event.turn_id != self._current_turn_id:
            return
        self._current_turn_id = None
        self._emit_activity(None)
        auto_send_after_interrupt = (
            self._send_queued_after_interrupt_turn_id is not None
            and self._send_queued_after_interrupt_turn_id == event.turn_id
        )
        by_desk = auto_send_after_interrupt and self._send_queued_by_desk
        self._send_queued_after_interrupt_turn_id = None
        open_cards = self._open_message_cards()  # before any of them is lost
        if self._on_turn_done is not None:
            self._on_turn_done(self)
        ended = str(event.data.get("ended", "normal"))

        if ended == "normal":
            for req in [r for r in self._requests.open_requests() if r.answer_by == "bridge"]:
                self._requests.close(req.request_id)
                self._lose(req.request_id, event.turn_id)
            self._ended(event.turn_id, "normal")
            if self._queued_blocks is not None:
                # A phone's message goes out past the cards it was written past, and past no others.
                if by_desk or self._queued_cards is None:
                    goes = not self._has_message_request()
                else:
                    goes = self._queued_cards == open_cards
                if goes:
                    self._answer_message_cards()
                    await self._send_the_queued()
                    return
            if self._has_message_request():
                self._set_state("waiting")
            else:
                self._set_state("idle")
            return

        # interrupted or failed: close every remaining request as lost
        for req in self._requests.close_all():
            self._lose(req.request_id, event.turn_id)
        self._ended(event.turn_id, "interrupted" if ended == "interrupted" else "failed")
        if ended == "interrupted":
            if (
                auto_send_after_interrupt
                and self._queued_blocks is not None
                and not self._has_blocking_request()
                and (by_desk or self._queued_cards in (None, open_cards))
            ):
                await self._send_the_queued()
                return
            self._set_state("idle")
        else:
            old_adapter = self._adapter_session
            self._adapter_session = None
            self._set_state("failed")
            if old_adapter is not None:
                self._on_the_side(self._close_adapter_quietly(old_adapter))

    def _on_the_side(self, work: Coroutine[Any, Any, None]) -> None:
        """Do this in a task of its own. stop() waits for it."""
        task = asyncio.create_task(work)
        self._side_tasks.add(task)
        task.add_done_callback(self._side_tasks.discard)

    async def _answer_quietly(self, adapter_session: AdapterSession, request_id: str, answer: dict[str, Any]) -> None:
        try:
            await adapter_session.answer(request_id, answer)
        except Exception as exc:  # the harness took the request back, or is gone, which its own events tell
            logger.info("An automatic answer was not taken: %s", exc)

    async def _close_adapter_quietly(self, adapter_session: AdapterSession) -> None:
        try:
            await adapter_session.close()
        except Exception:
            pass

    async def _send_the_queued(self) -> None:
        blocks, self._queued_blocks = self._queued_blocks, None
        assert blocks is not None
        self._append(Event("unqueued", {"reason": "sent"}))
        await self._dispatch_send(blocks, self._queued_origin)

    def _in_front_of(self, blocks: list[dict[str, Any]], origin: str) -> Preface:
        """What Bridge says before this message. Nothing before a slash command, which a harness knows only at the start; the origin is "command" then."""
        command = _is_command(blocks)
        if self._preface is None:
            return Preface()
        try:
            front = self._preface(self, "command" if command else origin)
            return Preface() if command else front
        except Exception:
            logger.exception("Bridge could not add its words to a message")
            return Preface()

    async def _dispatch_send(self, blocks: list[dict[str, Any]], origin: str, reports: tuple[str, ...] = ()) -> bool:
        """Start a turn with a message. Whether the harness took it. Nothing is awaited before the state says "working"."""
        adapter_session = self._adapter_session
        self._not_sent = "This session was stopped."  # why it was not taken, for whoever has to say so
        if adapter_session is None:
            self._not_sent = "Session is not running."
            self._append(Event("error", {"message": self._not_sent}))
            self._set_state("failed")
            return False

        prev_state = self.state
        self._emit_activity(None)
        turn_id = f"turn-{uuid.uuid4().hex[:10]}"
        self._current_turn_id = turn_id
        by_the_desk = origin == "offer"
        if self.prompted and origin == "operator":
            origin = "offer"
        front = self._in_front_of(blocks, origin)
        data: dict[str, Any] = {"blocks": blocks, "origin": origin}
        if front.texts:
            data["preface"] = list(front.texts)
        if front.reports or reports:
            data["reports"] = [*front.reports, *reports]
        self._append(Event("user_message", data, turn_id=turn_id))
        self._set_state("working")
        try:
            await adapter_session.send([*({"type": "text", "text": text} for text in (*front.texts, *_end_of(front.reports))), *blocks], turn_id)
        except Exception as exc:
            if front.undo is not None:
                front.undo()
            if self._adapter_session is not adapter_session:
                return False  # it was stopped meanwhile, which has ended the turn
            self._current_turn_id = None
            self._not_sent = str(exc)
            self._append(Event("error", {"message": self._not_sent}, turn_id=turn_id))
            self._ended(turn_id, "failed")
            self._set_state(prev_state if prev_state != "working" else "idle")
            return False
        if self.prompted and (by_the_desk or not _is_command(blocks)):  # with a command of the operator's, what the triage has written may still wait in the box
            self.set_prompted(False)
            if self._on_prompt_taken is not None:
                self._on_prompt_taken(self)
        return True

    async def deliver(self, reports: list[tuple[str, str]]) -> str:
        """Start a turn with reports (number, text), if nothing else is going on here: "sent", "busy" or "failed"."""
        if self._adapter_session is None or self.state != "idle" or self._queued_blocks is not None or self._requests.open_requests():
            return "busy"
        blocks = [{"type": "text", "text": text} for _number, text in reports]
        sent = await self._dispatch_send(blocks, "report", tuple(number for number, _text in reports))
        return "sent" if sent else "failed"

    async def send(self, incarnation: int, blocks: list[dict[str, Any]], *, origin: str = "operator") -> bool:
        """Whether the harness has taken it; a message that waits for the end of a turn it has not. ``origin`` is who wrote it: "operator", "blueprint"
        (a starter text), "lead" (another chat's brief) or "offer" (a triage, see `prompted`). `deliver` has "report"."""
        self._check_incarnation(incarnation)
        self._check_live()
        if origin == "operator" and self.helper is not None and self.helper.get("open"):
            raise Refused(_HELPER_BUSY)

        if self._has_blocking_request():
            raise Refused("Answer the request first.")

        if self.state == "working":
            self._queue(blocks, origin, None)
            return False

        self._answer_message_cards()
        return await self._dispatch_send(blocks, origin)

    def _queue(self, blocks: list[dict[str, Any]], origin: str, cards: list[tuple[str, str]] | None) -> None:
        """Have this wait for the end of the turn, in place of what waits."""
        if self._queued_blocks is not None:
            self._append(Event("unqueued", {"reason": "discarded"}))
        self._queued_blocks = blocks
        self._queued_origin = origin
        self._queued_cards = cards
        self._append(Event("queued", {"blocks": blocks}))
        self._on_change()

    def _answer_message_cards(self) -> None:
        """Close any open message-answered requests before sending."""
        for req in list(self._requests.open_requests()):
            if req.answer_by == "message":
                self._requests.close(req.request_id)
                self._append(
                    Event(
                        "request_closed",
                        {
                            "request_id": req.request_id,
                            "outcome": "answered",
                            "by": "operator",
                        },
                    )
                )

    def _check_phone_may_write(self, cards: list[dict[str, str]]) -> None:
        self._check_live()
        if self.helper is not None and self.helper.get("open"):
            raise Refused(_HELPER_BUSY)
        self.check_cards(cards)

    async def send_from_phone(self, blocks: list[dict[str, Any]], cards: list[dict[str, str]]) -> bool:
        """A message from a phone. It never takes the place of one that waits. Whether the harness has taken it: False,
        it waits for the end of the turn. Nothing is awaited before it is queued or on its way."""
        self._check_phone_may_write(cards)
        if self._has_blocking_request():
            raise Refused("Answer the request first.")
        if self._queued_blocks is not None:
            raise Refused("Another message is waiting.", "queue_changed")
        if self.state == "working":
            self._queue(blocks, "operator", self._open_message_cards())
            return False
        self._answer_message_cards()
        if not await self._dispatch_send(blocks, "operator"):
            raise Refused(self._not_sent)
        return True

    async def replace_queued(self, blocks: list[dict[str, Any]], cards: list[dict[str, str]]) -> None:
        """A phone's message in place of the one that waits. With no turn running and nothing in the way it goes out."""
        self._check_phone_may_write(cards)
        if self._queued_blocks is None:
            raise Refused("No message is waiting.", "queue_changed")
        self._send_queued_by_desk = False  # a "send now" at the desk was for the message the desk saw
        if self.state == "working" or self._current_turn_id is not None or self._has_blocking_request():
            self._queue(blocks, "operator", self._open_message_cards())
            return
        self._queued_blocks = None
        self._append(Event("unqueued", {"reason": "discarded"}))
        self._answer_message_cards()
        if not await self._dispatch_send(blocks, "operator"):
            raise Refused(self._not_sent)

    async def answer(
        self,
        incarnation: int,
        request_id: str,
        input_hash: str,
        answer: dict[str, Any],
    ) -> None:
        self._check_incarnation(incarnation)
        adapter_session = self._check_live()
        if any(r.request_id == request_id and r.answer_by == "message" for r in self._requests.open_requests()):
            raise Refused("Answer this card by sending a message.")

        try:
            req = self._requests.take(request_id, input_hash)
        except StaleAnswer as exc:
            raise Refused("That request is no longer open.", "card_closed") from exc

        remember = answer.get("remember_exact") is True and answer.get("allow") is True
        eligible = self._card_data.get(request_id, {}).get("remember_exact") is True
        await self._carry_out(adapter_session, req, answer)
        if remember and eligible and self._adapter_session is adapter_session:
            self._remembered.add(req.input_hash)

    async def answer_card(self, incarnation: int, card: str, hash: str, answer: dict[str, Any]) -> str:
        """Answer the card with this id and text, in the contract's form. What became of it, in the contract's word."""
        # Nothing is awaited before the claim, so that of two answers one wins.
        self._check_incarnation(incarnation)
        adapter_session = self._check_live()
        req = next((r for r in self._requests.open_requests() if r.request_id == card), None)
        if req is None or req.card is None or req.card_hash != hash:
            raise Refused("That request is no longer open.", "card_closed")
        why = fits(req.card, answer)
        if why is not None:
            raise Refused(why, "does_not_fit")
        if req.answer_by == "message":
            if self.state == "working" or self._current_turn_id is not None:
                raise Refused("Wait for the turn to finish.")
            if self._has_blocking_request():
                raise Refused("Answer the request first.")
        try:  # made before the claim, so that whatever is wrong leaves the card open
            message = as_message(req.card, answer) if req.answer_by == "message" else None
        except ValueError:
            raise Refused("This card cannot be answered by a message.") from None
        tool_answer = as_tool_answer(req.card, answer)
        self._requests.close(card)
        if message is not None:
            self._log_answered(req, tool_answer)
            if not await self._dispatch_send([{"type": "text", "text": message}], "operator"):
                raise Refused(self._not_sent)
        else:
            await self._carry_out(adapter_session, req, tool_answer)
        if req.kind == "permission":
            return "allowed" if tool_answer["allow"] else "denied"
        if req.kind == "plan":
            return "approved" if tool_answer["approve"] else "sent_back"
        return "answered"

    async def _carry_out(self, adapter_session: AdapterSession, req: Request, answer: dict[str, Any]) -> None:
        """What follows the claim of a card that the tool, or Bridge, waits on."""
        request_id = req.request_id
        if req.answer_by == "request":
            await adapter_session.answer(request_id, answer)

        self._log_answered(req, answer)
        if (
            self.state == "waiting"
            and self._current_turn_id is not None
            and not self._has_blocking_request()
        ):
            self._set_state("working")
        waiting = self._own_cards.pop(request_id, None)
        if waiting is not None and not waiting.done():
            waiting.set_result(answer)

    def _log_answered(self, req: Request, answer: dict[str, Any]) -> None:
        if req.kind == "permission":
            outcome = "allowed" if answer.get("allow") else "denied"
            note = answer.get("note")
        elif req.kind == "plan":
            outcome = "approved" if answer.get("approve") else "rejected"
            note = answer.get("note")
        else:
            outcome = "answered"
            note = None

        closed_data: dict[str, Any] = {
            "request_id": req.request_id,
            "outcome": outcome,
            "by": "operator",
        }
        if note:
            closed_data["note"] = note
        self._append(
            Event("request_closed", closed_data, turn_id=self._current_turn_id)
        )

    async def interrupt(self, incarnation: int) -> None:
        self._check_incarnation(incarnation)
        adapter_session = self._check_live()
        await adapter_session.interrupt()

    async def set_option(self, incarnation: int, name: str, value: str) -> None:
        self._check_incarnation(incarnation)
        if self.helper is not None:
            raise Refused(_HELPER_FIXED)
        adapter_session = self._check_live()
        await adapter_session.set_option(name, value)

    async def set_approval(self, incarnation: int, approval: str) -> None:
        self._check_incarnation(incarnation)
        if self.helper is not None:
            raise Refused(_HELPER_FIXED)
        if approval not in {"auto", "ask"}:
            raise Refused(f"Invalid approval setting: {approval!r}")
        self.approval = approval
        self._save_meta()
        self._on_change()

    async def send_queued(self, incarnation: int, *, cards_must_fit: bool = False) -> None:
        """Send what waits now. The desk's click stands; a phone's (`cards_must_fit`) does not send past a card that
        its message was not written past."""
        self._check_incarnation(incarnation)
        adapter_session = self._check_live()
        if self._queued_blocks is None:
            raise Refused("No message is queued.", "queue_changed")
        if self._has_blocking_request():
            raise Refused("Answer the request first.")
        if cards_must_fit and self._queued_cards not in (None, self._open_message_cards()):
            raise Refused("A card has opened or closed since this was written.", "cards_changed")
        if self.state == "working":
            target_turn = self._current_turn_id
            if target_turn is not None:
                if self._send_queued_after_interrupt_turn_id == target_turn:
                    self._send_queued_by_desk = self._send_queued_by_desk or not cards_must_fit
                    return
                self._send_queued_after_interrupt_turn_id = target_turn
                self._send_queued_by_desk = not cards_must_fit
                try:
                    await adapter_session.interrupt()
                except Exception:
                    if self._send_queued_after_interrupt_turn_id == target_turn:
                        self._send_queued_after_interrupt_turn_id = None
                    raise
                return

        blocks = self._queued_blocks
        self._queued_blocks = None
        self._send_queued_after_interrupt_turn_id = None
        self._append(Event("unqueued", {"reason": "sent"}))
        origin = self._queued_origin

        self._answer_message_cards()

        if not await self._dispatch_send(blocks, origin) and cards_must_fit:
            raise Refused(self._not_sent)

    async def discard_queued(self, incarnation: int) -> None:
        self._check_incarnation(incarnation)
        self._send_queued_after_interrupt_turn_id = None
        if self._queued_blocks is None:
            return
        self._queued_blocks = None
        self._append(Event("unqueued", {"reason": "discarded"}))

    async def stop(self) -> None:
        self._sync_harness_session_id()
        self._send_queued_after_interrupt_turn_id = None
        self._emit_activity(None)
        for req in self._requests.close_all():
            self._lose(req.request_id, self._current_turn_id)
        self._ended(None, "stopped")
        adapter_session = self._adapter_session
        self._adapter_session = None
        self._current_turn_id = None
        if adapter_session is not None:
            await self._close_adapter_quietly(adapter_session)
        if self._side_tasks:
            await asyncio.gather(*list(self._side_tasks), return_exceptions=True)
        self._set_state("stopped")
        self._save_meta()
