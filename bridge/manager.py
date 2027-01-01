from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import shutil
import time
import uuid
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Any

from bridge import rules as rules_mod
from bridge.adapter import Adapter, ToolServer
from bridge.background import waits_for
from bridge.blueprints import (
    BlueprintError,
    BlueprintStore,
    has_bridge_tools,
    render_starter_prompt,
    session_blueprint_summary,
)
from bridge.about_tools import NEW_CHAT_IN_USUAL_MODE, about, counts_plan_use
from bridge.claude_titles import read_claude_session_title
from bridge.eventlog import EventLog
from bridge.events import Event
from bridge.gitinfo import GitBranchCache
from bridge.ledger import Ledger
from bridge.paths import load_settings
from bridge.session import Preface, Refused, Session, derive_session_timestamps, is_activity_record

logger = logging.getLogger(__name__)

# Key in options_cache.json beside the per-harness lists: harness -> the CLI
# build (Adapter.options_signature) its cached options came from.
_SIGNATURES_KEY = "_signatures"


# Back to the last turn that ended; or to what a turn that never did said, so that a long log is not read whole.
_END_OF_TURN = frozenset({"turn_done", "user_message", "text", "thinking", "tool_started"})


# Harnesses where tools given at launch cannot go beyond the blueprint's list.
_NARROW_ONLY = frozenset({"codex", "vibe"})


def _merge_effort_choices_by_model(
    cached: list[dict[str, Any]] | None, options: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keep cached per-model effort choices the new options lack (opencode only).

    A live opencode session reports efforts only for the models it has seen, so
    replacing the cache outright would drop the probe's entries for every other
    model. The new map's entries win.
    """
    old_effort = next(
        (o for o in cached or [] if isinstance(o, dict) and o.get("name") == "effort"), None
    )
    old_map = old_effort.get("choices_by_model") if old_effort else None
    if not isinstance(old_map, dict) or not old_map:
        return options
    merged_options: list[dict[str, Any]] = []
    for opt in options:
        if isinstance(opt, dict) and opt.get("name") == "effort":
            new_map = opt.get("choices_by_model")
            merged = copy.deepcopy(old_map)
            if isinstance(new_map, dict):
                merged.update(copy.deepcopy(new_map))
            opt = {**opt, "choices_by_model": merged}
        merged_options.append(opt)
    return merged_options


class Manager:
    def __init__(
        self,
        data_dir: Path,
        adapters: dict[str, Adapter],
        rules_path: Path,
        on_turn: Callable[[Session, dict[str, Any]], None],
        on_change: Callable[[], None],
        on_needs_you: Callable[[Session], None],
        ledger: Ledger | None = None,
        git_cache: GitBranchCache | None = None,
        blueprint_store: BlueprintStore | None = None,
        on_activity: Callable[[Session, dict[str, Any] | None], None] | None = None,
    ) -> None:
        self._data_dir = Path(data_dir)
        self._adapters = dict(adapters)
        self._rules_path = Path(rules_path)
        self._on_turn = on_turn
        self._on_change = on_change
        self._on_needs_you = on_needs_you
        self._on_activity = on_activity
        self._ledger = ledger
        self._git_cache = git_cache or GitBranchCache()
        self.blueprints = blueprint_store or BlueprintStore(self._data_dir / "blueprints")

        self._rules = rules_mod.load_rules(self._rules_path)
        self._sessions: dict[str, Session] = {}
        self._session_signatures: dict[str, str | None] = {}
        self._bg_tasks: set[asyncio.Task[None]] = set()
        self._cache_path = self._data_dir / "options_cache.json"
        self._options_signatures: dict[str, str] = {}
        self._options_cache: dict[str, list[dict[str, Any]]] = self._load_options_cache()
        self._failed_signatures: dict[str, str] = {}
        # Called when a harness's choices changed without the window asking.
        self.on_harness_options: Callable[[str, list[dict[str, Any]]], None] | None = None
        # Told of a harness whose chat has started or been continued, and of one whose chat has failed.
        self.on_chat_started: Callable[[str], None] | None = None
        self.on_chat_failed: Callable[[str], None] | None = None
        # Bridge's own tool server for a session that is about to start, or None for no helpers in it (ON-039).
        self.tool_server_for: Callable[[Session], ToolServer | None] | None = None
        # Told how each turn ended, and of every stop (`Session._on_ended`).
        self.on_session_ended: Callable[[Session, str | None, str], None] | None = None
        # What Bridge puts in front of a message, and word of every session that has nothing to do now (ON-039).
        self.preface: Callable[[Session, str], Preface] | None = None
        self.on_session_idle: Callable[[Session], None] | None = None
        # Told when a harness has taken the first message of a chat that was launched from a triage chat, whoever has sent it.
        self.on_prompt_taken: Callable[[Session], None] | None = None
        # Told every record of every session as it is logged (ON-039).
        self.on_record: Callable[[Session, dict[str, Any]], None] | None = None
        # Who does the coding work in a chat that is just being opened, by the operator's setting (ON-039).
        self.worker_for: Callable[[Session], dict[str, Any] | None] | None = None
        # For a phone's acts: the server puts in their place what the window does around a stop, and what keeps a text
        # in a chat's message box, behind what stands there. The second answers whether it could.
        self.stop_chat: Callable[[str], Awaitable[None]] = self._stop_session
        self.keep_in_box: Callable[[str, str], bool] = lambda _chat, _text: False

    async def _stop_session(self, session_id: str) -> None:
        await self.get(session_id).stop()

    def _load_options_cache(self) -> dict[str, list[dict[str, Any]]]:
        try:
            raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        signatures = raw.get(_SIGNATURES_KEY)
        if isinstance(signatures, dict):
            self._options_signatures = {str(k): str(v) for k, v in signatures.items()}
        return {
            str(k): self._in_usual_mode(str(k), v)
            for k, v in raw.items()
            if isinstance(v, list)
        }

    def _save_options_cache(self) -> None:
        self._cache_path.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = dict(self._options_cache)
        if self._options_signatures:
            payload[_SIGNATURES_KEY] = self._options_signatures
        self._cache_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def _options_signature(self, harness: str) -> str | None:
        hook = getattr(self._adapters.get(harness), "options_signature", None)
        return hook() if callable(hook) else None

    def _record_session_options(
        self, session_id: str, harness: str, options: list[dict[str, Any]]
    ) -> None:
        signature = self._options_signature(harness)
        if signature is None:
            self._record_options(harness, options)
            return
        # A session keeps the CLI build it started with; once the CLI on disk has
        # been replaced, its list is out of date and must not overwrite the cache.
        if self._session_signatures.get(session_id) != signature:
            return
        updated = self._options_signatures.get(harness) != signature
        self._record_options(harness, options, signature)
        if updated:
            self._push_harness_options(harness)

    def _push_harness_options(self, harness: str) -> None:
        if self.on_harness_options is not None:
            self.on_harness_options(harness, list(self._options_cache[harness]))

    async def refresh_stale_options(self) -> None:
        """Probe again each used harness whose CLI was replaced since its list was cached."""
        for harness in list(self._adapters):
            cached = self._options_cache.get(harness)
            signature = self._options_signature(harness)
            if cached is None or signature is None:
                continue
            if signature in (
                self._options_signatures.get(harness),
                self._failed_signatures.get(harness),
            ):
                continue
            try:
                options = await self._probe_options(harness)
            except Exception as exc:
                # Usually an update still being written: wait for the next change.
                self._failed_signatures[harness] = signature
                logger.warning("Could not refresh %s options: %s", harness, exc)
                continue
            if not options:
                self._failed_signatures[harness] = signature
                continue
            # Nobody asked for this probe, so keep the last-used choices as defaults.
            previous = {o.get("name"): o.get("value") for o in cached}
            options = [
                {**o, "value": previous[o.get("name")]}
                if any(
                    c.get("value") == previous.get(o.get("name"))
                    for c in o.get("choices") or []
                )
                else o
                for o in options
            ]
            self._record_options(harness, options, signature)
            self._push_harness_options(harness)

    def _in_usual_mode(self, harness: str, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The options as a new chat begins with them. agy does not offer every account its Native Auto."""
        if harness not in NEW_CHAT_IN_USUAL_MODE:
            return list(options)
        usual = about(harness, self._adapters.get(harness)).usual_mode
        return [
            {**o, "value": usual}
            if o.get("name") == "mode" and any(c.get("value") == usual for c in o.get("choices") or [])
            else o
            for o in options
        ]

    def _record_options(
        self, harness: str, options: list[dict[str, Any]], signature: str | None = None
    ) -> None:
        if harness == "opencode":
            options = _merge_effort_choices_by_model(self._options_cache.get(harness), options)
        self._options_cache[harness] = self._in_usual_mode(harness, options)
        if signature is not None:
            self._options_signatures[harness] = signature
        self._save_options_cache()

    def _get_rules(self) -> rules_mod.Rules:
        return self._rules

    @property
    def adapters(self) -> dict[str, Adapter]:
        return self._adapters

    def add_unsandboxed(self, command_line: str) -> None:
        rules_mod.add_unsandboxed(self._rules_path, command_line)
        self._rules = rules_mod.load_rules(self._rules_path)

    def _schedule_branch_refresh(self, folder: Path, *, force: bool = False) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if loop.is_closed():
            return

        async def _refresh() -> None:
            prev = self._git_cache.peek(folder)
            branch = await self._git_cache.get(folder, force=force)
            if branch != prev:
                self._on_change()

        task = loop.create_task(_refresh())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def refresh_branches(self) -> None:
        """Look up the git branch of every chat's folder, for the windows."""
        for folder in {session.folder for session in self._sessions.values()}:
            self._schedule_branch_refresh(folder)

    def _told(self, session: Session, record: dict[str, Any]) -> None:
        if self.on_record is None:
            return
        try:
            self.on_record(session, record)
        except Exception:  # a picture of a chat must never stop the chat
            logger.exception("Following a chat for the deck failed")

    def branch(self, folder: Path) -> str | None:
        """The git branch of a folder, as far as it has been looked up."""
        return self._git_cache.peek(folder)

    def changed(self) -> None:
        """Something that the windows show of a session is different now."""
        self._on_change()

    def sessions(self) -> list[Session]:
        return list(self._sessions.values())

    def _on_ended(self, session: Session, turn_id: str | None, how: str) -> None:
        if self.on_session_ended is not None:
            self.on_session_ended(session, turn_id, how)

    def _on_failed(self, session: Session) -> None:
        if self.on_chat_failed is not None:
            self.on_chat_failed(session.harness)

    def _tool_server(self, session: Session) -> ToolServer | None:
        return self.tool_server_for(session) if self.tool_server_for is not None else None

    def _preface(self, session: Session, origin: str) -> Preface:
        return self.preface(session, origin) if self.preface is not None else Preface()

    def _on_idle(self, session: Session) -> None:
        if self.on_session_idle is not None:
            self.on_session_idle(session)

    def _on_prompt_taken(self, session: Session) -> None:
        if self.on_prompt_taken is None:
            return
        try:
            self.on_prompt_taken(session)
        except Exception:  # the message is on its way, whatever becomes of the note about it
            logger.exception("Bridge could not note that a prompt was sent")

    def _on_session_turn_done(self, session: Session) -> None:
        self._schedule_branch_refresh(session.folder, force=True)

    async def create(
        self,
        folder: Path,
        harness: str,
        options: dict[str, str],
        *,
        title: str | None = None,
        parent_session_id: str | None = None,
        started_by_tool_id: str | None = None,
        blueprint: dict[str, Any] | None = None,
        relation: str | None = None,
        helper: dict[str, Any] | None = None,
        work_dir: Path | None = None,
        session_id: str | None = None,
    ) -> Session:
        adapter = self._adapters.get(harness)
        if adapter is None:
            raise Refused(f"Unknown harness: {harness}")

        session_id = session_id or uuid.uuid4().hex[:12]
        parent = self._sessions.get(parent_session_id or "")
        if helper is None and parent is not None and has_bridge_tools(parent.blueprint, "triage"):
            relation = "offer"  # whatever the page calls it: what is written there comes from a triage, and is not the operator's word (ON-047)
        sess_dir = self._data_dir / "sessions" / session_id
        log = EventLog(sess_dir / "events.jsonl")
        cleaned_title = title.strip() if isinstance(title, str) and title.strip() else None
        session = Session(
            session_id=session_id,
            folder=Path(folder),
            harness=harness,
            adapter=adapter,
            log=log,
            meta_path=sess_dir / "session.json",
            app_dir=self._data_dir,
            get_rules=self._get_rules,
            on_turn=self._on_turn,
            on_change=self._on_change,
            on_needs_you=self._on_needs_you,
            on_options=partial(self._record_session_options, session_id),
            on_turn_done=self._on_session_turn_done,
            on_activity=self._on_activity,
            on_record=self._told,
            tool_server=self._tool_server,
            on_ended=self._on_ended,
            preface=self._preface,
            on_idle=self._on_idle,
            on_prompt_taken=self._on_prompt_taken,
            on_failed=self._on_failed,
            relation=relation,
            prompted=relation == "offer",
            helper=helper,
            work_dir=work_dir,
            incarnation=1,
            state="starting",
            approval="auto",
            options=dict(options),
            title=cleaned_title,
            title_custom=cleaned_title is not None,
            parent_session_id=parent_session_id,
            started_by_tool_id=started_by_tool_id,
            blueprint=blueprint,
        )
        if self.worker_for is not None:
            session.worker = self.worker_for(session)
        self._sessions[session_id] = session
        self._schedule_branch_refresh(Path(folder), force=True)
        self._session_signatures[session_id] = self._options_signature(harness)
        await self._start(session, dict(options), None)
        return session

    async def _start(self, session: Session, options: dict[str, str], resume_id: str | None) -> None:
        await session.start(options, resume_id=resume_id)
        if self.on_chat_started is not None:
            self.on_chat_started(session.harness)

    async def launch_blueprint(
        self,
        blueprint_id: str,
        folder: Path,
        harness: str | None = None,
        options: dict[str, str] | None = None,
        *,
        inputs: dict[str, str] | None = None,
        parent_session_id: str | None = None,
        started_by_tool_id: str | None = None,
        auto_send: bool = True,
        title: str | None = None,
        relation: str | None = None,
        session_id: str | None = None,
    ) -> tuple[Session, bool]:
        target_folder = Path(folder)
        try:
            bp = self.blueprints.resolve(blueprint_id, folder=target_folder)
        except BlueprintError as exc:
            raise Refused(str(exc)) from exc

        starter_text = ""
        if auto_send and bp.starter_prompt.strip():
            try:
                starter_text = render_starter_prompt(bp, inputs or {})
            except BlueprintError as exc:
                raise Refused(str(exc)) from exc

        chosen_harness = (harness or "").strip() or bp.harness.strip()
        if not chosen_harness:
            settings = load_settings(self._data_dir)
            pref = str(settings.get("default_harness") or "").strip()
            if pref and pref in self._adapters:
                chosen_harness = pref
            elif self._adapters:
                chosen_harness = next(iter(self._adapters))
        if chosen_harness not in self._adapters:
            raise Refused(f"Unknown harness: {chosen_harness}")

        merged_opts: dict[str, str] = {}
        if bp.model:
            merged_opts["model"] = bp.model
        if bp.effort:
            merged_opts["effort"] = bp.effort
        if bp.mode:
            merged_opts["mode"] = bp.mode
        elif bp.read_only:
            merged_opts["mode"] = "plan"

        override_opts = options if isinstance(options, dict) else {}
        for k, v in override_opts.items():
            key = str(k)
            val = "" if v is None else str(v)
            if val:
                merged_opts[key] = val
            elif key in merged_opts:
                del merged_opts[key]

        if chosen_harness in _NARROW_ONLY and bp.tools and "tools" in override_opts:
            asked = {t.strip() for t in str(override_opts["tools"] or "").split(",") if t.strip()}
            if not asked or not asked <= set(bp.tools):
                raise Refused(f"On {about(chosen_harness, self._adapters[chosen_harness]).name}, tools given at launch can only narrow the blueprint's own list.")
        if bp.instructions and "append_system_prompt" not in override_opts:
            merged_opts["append_system_prompt"] = bp.instructions
        if bp.tools and "tools" not in override_opts:
            merged_opts["tools"] = ",".join(bp.tools)
        caps = self._adapters[chosen_harness].capabilities()
        if bp.bridge_tools and (merged_opts.get("tools") or not (caps.asks_helpers or caps.triage)):
            raise Refused("This agent needs Bridge's own tools. Choose a supported harness without a limited tool list.")

        bp_summary = session_blueprint_summary(bp)
        folder_label = target_folder.name or str(target_folder)
        session_title = (
            title.strip()
            if isinstance(title, str) and title.strip()
            else f"{bp.display_title} · {folder_label}"
        )

        session = await self.create(
            target_folder,
            chosen_harness,
            merged_opts,
            title=session_title,
            parent_session_id=parent_session_id,
            started_by_tool_id=started_by_tool_id,
            blueprint=bp_summary,
            relation=relation,
            session_id=session_id,
        )

        sent_starter = False
        if auto_send and starter_text:
            await session.send(session.incarnation, [{"type": "text", "text": starter_text}], origin="blueprint")
            sent_starter = True
        return session, sent_starter

    async def resume(self, session_id: str) -> Session:
        session = self.get(session_id)
        if session.state not in {"stopped", "failed"}:
            raise Refused("This session is already running.")
        adapter = self._adapters.get(session.harness)
        if adapter is None:
            raise Refused(f"Harness '{session.harness}' is not available.")
        session._adapter = adapter
        session.incarnation += 1
        session.unseen_done = False
        self._schedule_branch_refresh(session.folder, force=True)
        self._session_signatures[session_id] = self._options_signature(session.harness)
        # Where nobody has answered yet there is nothing to go on with. Claude Code knows no such conversation then, and does not start.
        await self._start(session, dict(session.options), session.harness_session_id if session.was_answered() else None)
        return session

    def rename(self, session_id: str, title: str) -> str:
        return self.get(session_id).rename(title)

    async def delete_session(self, session_id: str) -> None:
        session = self.get(session_id)
        # Stop live adapter before removing on-disk records
        if session.state != "stopped" or session._adapter_session is not None:
            await session.stop()
        # Bump incarnation so any stray late adapter event is ignored
        session.incarnation += 1
        session.log.close_subscribers()
        self._sessions.pop(session_id, None)
        self._session_signatures.pop(session_id, None)

        sessions_root = (self._data_dir / "sessions").resolve()
        sess_dir = (sessions_root / session_id).resolve()
        if sess_dir.is_relative_to(sessions_root) and sess_dir != sessions_root and sess_dir.exists():
            shutil.rmtree(sess_dir)

        attachments_root = (self._data_dir / "attachments").resolve()
        att_dir = (attachments_root / session_id).resolve()
        if att_dir.is_relative_to(attachments_root) and att_dir != attachments_root and att_dir.exists():
            shutil.rmtree(att_dir)

        # Historical turns in ledger.sqlite are intentionally preserved.
        self._on_change()

    def get(self, session_id: str) -> Session:
        return self._sessions[session_id]

    def totals(self, session: Session) -> dict[str, Any]:
        """The turns of a chat and what they cost. Where it counts against a plan, `quota_dollars` says how much of that."""
        if self._ledger is None:
            return {"dollars": None, "unknown_turns": 0, "turns": 0}
        if session.harness == "codex":
            # Codex's rows come from its own logs, so they carry its session id, not Bridge's.
            return self._ledger.thread_totals("codex", session.harness_session_id or "")
        adapter = self._adapters.get(session.harness)
        # A plan's use shows where its tool is installed (ON-042), a monthly allowance's also where it is not any more.
        on_plan = counts_plan_use(session.harness, adapter) and (adapter is not None or about(session.harness).costs == "allowance")
        return self._ledger.session_totals(session.session_id, with_quota=on_plan)

    def summaries(self) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for s in self._sessions.values():
            adapter = self._adapters.get(s.harness)
            caps = adapter.capabilities() if adapter is not None else None
            totals = self.totals(s)
            item = {
                "session_id": s.session_id,
                "folder": str(s.folder),
                "harness": s.harness,
                "title": s.title,
                "state": s.state,
                "incarnation": s.incarnation,
                "needs_you": s.state == "waiting",
                "unseen_done": s.unseen_done,
                "model": s.options.get("model", ""),
                "effort": s.options.get("effort", ""),
                "git_branch": self._git_cache.peek(s.folder),
                "session_dollars": totals["dollars"],
                "session_unknown_turns": totals["unknown_turns"],
                "parent_session_id": s.parent_session_id,
                "relation": s.relation,
                "helper": copy.deepcopy(s.helper),
                "background": waits_for(s.background.values(), time.time()),
                "worker": copy.deepcopy(s.worker),
                "held_reports": list(s.held_reports),
                "work_out": s.work_out,
                "blueprint": copy.deepcopy(s.blueprint) if isinstance(s.blueprint, dict) else None,
                "approval": s.approval,
                "app_rules": caps.app_rules if caps is not None else False,
                "deny_note": caps.deny_note if caps is not None else False,
                "created_at": s.created_at,
                "last_active_at": s.last_active_at,
            }
            if "quota_dollars" in totals:
                item["session_quota_dollars"] = totals["quota_dollars"]
            result.append(item)
        busy = {
            (item["helper"] or {}).get("lead") or item["session_id"]  # a helper works for the chat that asked, and is not one more
            for item in result
            if item["state"] in ("starting", "working", "waiting") or item["background"] or item["work_out"]
        }
        for item in result:
            item["at_work"] = item["session_id"] in busy  # it does something that would end with Bridge
        result.sort(
            key=lambda item: (
                -(
                    item["last_active_at"]
                    if item["last_active_at"] is not None
                    else (item["created_at"] or 0.0)
                ),
                -(item["created_at"] or 0.0),
                str(item["title"] or "").lower(),
                str(item["session_id"]),
            )
        )
        return result

    def mark_seen(self, session_id: str) -> None:
        session = self.get(session_id)
        if session.unseen_done:
            session.unseen_done = False
            self._on_change()

    def last_chats(self) -> dict[str, Session]:
        """The chat that was started last in each folder, by its normalised path."""
        found: dict[str, Session] = {}
        for session in sorted(self._sessions.values(), key=lambda s: s.created_at or 0.0):
            if session.helper is None:
                found[os.path.normcase(os.path.abspath(session.folder))] = session
        return found

    def new_chat(self, folder: Path, *, preset: str | None = None, last_chats: dict[str, Session] | None = None) -> dict[str, str | None]:
        """What a chat that is started in this folder from elsewhere begins with: tool, model and effort of the last one
        there, as far as they are still offered. The mode is the tool's usual one (`about_tools`). Who asks about many
        folders gives the settings' tool and `last_chats` along."""
        last = (self.last_chats() if last_chats is None else last_chats).get(os.path.normcase(os.path.abspath(folder)))
        if preset is None:
            preset = str(load_settings(self._data_dir).get("default_harness") or "")
        tool = next((t for t in ((last.harness if last else ""), preset) if t in self._adapters), next(iter(self._adapters), ""))
        options = {str(o.get("name")): o for o in self.cached_options(tool) or []}
        had = last.options if last is not None and last.harness == tool else {}

        def _pick(name: str, model: str | None) -> str | None:
            option = options.get(name) or {}
            choices = (option.get("choices_by_model") or {}).get(model) or option.get("choices") or []
            offered = [str(c.get("value")) for c in choices]
            return next((v for v in (had.get(name), option.get("value")) if v is not None and str(v) in offered), None)

        model = _pick("model", None)
        return {"tool": tool, "model": model, "effort": _pick("effort", model)}

    def cached_options(self, harness: str) -> list[dict[str, Any]] | None:
        cached = self._options_cache.get(harness)
        return list(cached) if cached is not None else None

    def model_label(self, harness: str, model: str) -> str:
        options = next((o for o in self.cached_options(harness) or [] if o.get("name") == "model"), {})
        return next((str(c.get("label")) for c in options.get("choices") or [] if c.get("value") == model and c.get("label")), model)

    async def probe(self, harness: str) -> list[dict[str, Any]]:
        signature = self._options_signature(harness)
        options = await self._probe_options(harness)
        self._record_options(harness, options, signature)
        return list(options)

    async def _probe_options(self, harness: str) -> list[dict[str, Any]]:
        adapter = self._adapters.get(harness)
        if adapter is None:
            raise Refused(f"Unknown harness: {harness}")

        probe_dir = self._data_dir / "probe"
        probe_dir.mkdir(parents=True, exist_ok=True)
        captured: list[dict[str, Any]] = []

        async def _capture(event: Event) -> None:
            if event.kind == "options":
                opts = event.data.get("options", [])
                if isinstance(opts, list):
                    captured[:] = list(opts)

        hook = getattr(adapter, "probe_options", None)
        if callable(hook):
            return list(await hook(probe_dir))

        adapter_session = await adapter.open(probe_dir, {}, None, _capture)
        await adapter_session.close()
        return list(captured)

    async def recover_after_restart(self) -> None:
        sessions_root = self._data_dir / "sessions"
        untitled: list[Session] = []  # Claude Code may have named them since
        if sessions_root.is_dir():
            for meta_path in sorted(sessions_root.glob("*/session.json")):
                try:
                    raw = json.loads(meta_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if not isinstance(raw, dict) or not raw.get("session_id"):
                    continue
                sid = str(raw["session_id"])
                if sid in self._sessions:
                    continue
                log = EventLog(meta_path.with_name("events.jsonl"))
                # Not all of it: the chats of some months are a hundred megabytes (ON-043).
                records = log.ends(is_activity_record, lambda rec: rec["kind"] == "state", lambda rec: rec["kind"] in _END_OF_TURN)
                created_at, last_active_at = derive_session_timestamps(
                    records, raw, meta_path
                )
                incarnation = int(raw.get("incarnation", 1))
                harness = str(raw.get("harness", ""))
                session = Session(
                    session_id=sid,
                    folder=Path(str(raw.get("folder", ""))),
                    harness=harness,
                    adapter=self._adapters.get(harness),
                    log=log,
                    meta_path=meta_path,
                    app_dir=self._data_dir,
                    get_rules=self._get_rules,
                    on_turn=self._on_turn,
                    on_change=self._on_change,
                    on_needs_you=self._on_needs_you,
                    on_options=partial(self._record_session_options, sid),
                    on_turn_done=self._on_session_turn_done,
                    on_activity=self._on_activity,
                    on_record=self._told,
                    tool_server=self._tool_server,
                    on_ended=self._on_ended,
                    preface=self._preface,
                    on_idle=self._on_idle,
                    on_prompt_taken=self._on_prompt_taken,
                    on_failed=self._on_failed,
                    relation=raw.get("relation"),
                    prompted=bool(raw.get("prompted", False)),
                    helper=raw.get("helper"),
                    work_dir=Path(raw["work_dir"]) if raw.get("work_dir") else None,
                    worker=raw.get("worker"),
                    incarnation=incarnation,
                    state="stopped",
                    approval=str(raw.get("approval", "auto")),
                    options=dict(raw.get("options") or {}),
                    title=raw.get("title"),
                    title_custom=bool(raw.get("title_custom", False)),
                    harness_session_id=raw.get("harness_session_id"),
                    parent_session_id=raw.get("parent_session_id"),
                    started_by_tool_id=raw.get("started_by_tool_id"),
                    blueprint=raw.get("blueprint") if isinstance(raw.get("blueprint"), dict) else None,
                    created_at=created_at,
                    last_active_at=last_active_at,
                )
                session.notify_waiting, session.notify_finished = raw.get("notify_waiting") is True, raw.get("notify_finished") is True
                session.last_turn = next((rec.get("turn_id") for rec in reversed(records) if rec["kind"] == "turn_done"), None)
                # Record a stopped state if the log ended in a non-stopped state
                last_state = None
                for rec in reversed(records):
                    if rec["kind"] == "state":
                        last_state = rec["data"].get("state")
                        break
                if last_state != "stopped":
                    log.append(
                        Event("state", {"state": "stopped", "incarnation": incarnation})
                    )
                if (
                    session.harness == "claude"
                    and not session.title_custom
                    and session.harness_session_id
                ):
                    untitled.append(session)
                self._sessions[sid] = session

        def _titles() -> list[str | None]:
            return [read_claude_session_title(str(s.harness_session_id), s.folder) for s in untitled]

        if untitled:
            for session, found_title in zip(untitled, await asyncio.to_thread(_titles)):
                if found_title:
                    session.apply_auto_title(found_title, notify=False)

        for session in list(self._sessions.values()):
            if session.state != "stopped":
                await session.stop()
        self._on_change()

    async def stop_all(self) -> None:
        for task in list(self._bg_tasks):
            if not task.done():
                task.cancel()
        if self._bg_tasks:
            await asyncio.gather(*list(self._bg_tasks), return_exceptions=True)
        # Side by side: a harness may need some seconds to end, and nobody waits for them in turn.
        running = [session for session in self._sessions.values() if session.state != "stopped"]
        results = await asyncio.gather(*(session.stop() for session in running), return_exceptions=True)
        for session, result in zip(running, results):
            if isinstance(result, Exception):
                logger.warning("Chat %s did not close cleanly: %s", session.session_id, result)
