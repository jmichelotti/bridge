"""Claude Code harness adapter backed by claude-agent-sdk."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
import uuid
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    PermissionResult,
    PermissionResultAllow,
    PermissionResultDeny,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    ToolPermissionContext,
)

from bridge.adapter import AdapterError, Capabilities, Emit, SessionInfo, ToolServer
from bridge.adapters.claude_map import (
    ALLOWED_MODE_VALUES,
    DEFERRING_TASK_TYPES,
    DEFAULT_TERMINAL_ONLY,
    MapState,
    blocks_to_claude_content,
    commands_from_server_info,
    extract_progress,
    map_message,
    match_model_choice,
    normalise_tool,
    options_from_server_info,
)
from bridge.claude_titles import (
    find_claude_transcript,
    read_transcript_title,
    transcript_signature,
)
from bridge.events import Event
from bridge.toolserver import SERVER_NAME

_ENV_LOCK = asyncio.Lock()
_FORBIDDEN_MODES = frozenset({"bypassPermissions", "dontAsk"})
_TITLE_POLL_DELAYS: tuple[float, ...] = (1.0, 2.0, 3.0, 5.0, 8.0, 12.0)
# How often and how long to ask Claude Code whether it reached Bridge's tool server.
TOOL_SERVER_POLL = 0.5
TOOL_SERVER_WAIT = 15.0


def _read_title_if_changed(
    session_id: str,
    folder: Path | None,
    claude_dir: Path | None,
    cached_path: Path | None,
    last_sig: tuple[int, int] | None,
) -> tuple[Path | None, tuple[int, int] | None, str | None, bool]:
    path = cached_path
    sig = transcript_signature(path) if path is not None else None
    if sig is None:
        path = find_claude_transcript(session_id, folder=folder, claude_dir=claude_dir)
        if path is None:
            return None, None, None, False
        sig = transcript_signature(path)
        if sig is None:
            return None, None, None, False
    if sig == last_sig:
        return path, sig, None, False
    return path, sig, read_transcript_title(path), True


def _normalise_claude_mode(mode: str) -> str:
    if mode == "accept-edits":
        return "acceptEdits"
    return mode


def _parse_tools_option(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    items = [part.strip() for part in str(raw).split(",") if part.strip()]
    return items or None


async def _noop_hook(_inp: Any, _tool_use_id: Any, _ctx: Any) -> dict[str, Any]:
    return {}


def _scrubbed_env_pop() -> dict[str, str]:
    removed: dict[str, str] = {}
    for key in list(os.environ):
        upper = key.upper()
        if upper.startswith("CLAUDE") or upper == "ANTHROPIC_API_KEY":
            removed[key] = os.environ.pop(key)
    return removed


def _restore_env(saved: dict[str, str]) -> None:
    for key, val in saved.items():
        os.environ[key] = val


def _first_text(blocks: list[dict[str, Any]]) -> str:
    for block in blocks:
        if block.get("type") == "text":
            return str(block.get("text") or "")
    return ""


def _map_ask_user_questions(tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    questions: list[dict[str, Any]] = []
    for raw_q in tool_input.get("questions") or []:
        if not isinstance(raw_q, dict):
            continue
        opts: list[dict[str, Any]] = []
        for raw_opt in raw_q.get("options") or []:
            if not isinstance(raw_opt, dict):
                continue
            opt: dict[str, Any] = {"label": str(raw_opt.get("label") or "")}
            if raw_opt.get("description"):
                opt["description"] = str(raw_opt["description"])
            opts.append(opt)
        q_item: dict[str, Any] = {
            "question": str(raw_q.get("question") or ""),
            "options": opts,
            "multi": bool(raw_q.get("multiSelect", raw_q.get("multi", False))),
        }
        if raw_q.get("header"):
            q_item["header"] = str(raw_q["header"])
        questions.append(q_item)
    return questions


class ClaudeAdapterSession:
    def __init__(
        self,
        *,
        client: ClaudeSDKClient,
        harness_session_id: str,
        emit: Emit,
        state: MapState,
        on_activity: Callable[[dict[str, Any] | None], None] | None = None,
        folder: Path | None = None,
        claude_dir: Path | None = None,
        title_poll_delays: tuple[float, ...] = _TITLE_POLL_DELAYS,
        tool_server: ToolServer | None = None,
    ) -> None:
        self._client = client
        self._tool_server = tool_server
        self._own_tools = frozenset(f"mcp__{SERVER_NAME}__{t}" for t in tool_server.tools) if tool_server else frozenset()
        self._tools_are_ours: asyncio.Task[bool] | None = None
        self.harness_session_id = harness_session_id
        self._emit = emit
        self._state = state
        self._on_activity = on_activity
        self._folder: Path | None = Path(folder) if folder is not None else None
        self._claude_dir: Path | None = Path(claude_dir) if claude_dir is not None else None
        self._title_poll_delays: tuple[float, ...] = tuple(title_poll_delays)
        self._emit_lock = asyncio.Lock()
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._current_turn_id: str | None = None
        self._turn_was_slash: bool = False
        self._last_turn_failed: bool = False
        self._deferred_turn_done: Event | None = None
        self._autonomous_turn_active: bool = False
        self._dead = False
        self._closed = False
        self._read_task: asyncio.Task[None] | None = None
        self._last_emitted_title: str | None = None
        self._title_found_for_session_id: str | None = None
        self._transcript_path: Path | None = None
        self._transcript_session_id: str | None = harness_session_id
        self._last_transcript_sig: tuple[int, int] | None = None
        self._title_watch_task: asyncio.Task[None] | None = None

    def set_activity_callback(
        self, cb: Callable[[dict[str, Any] | None], None] | None
    ) -> None:
        self._on_activity = cb

    def _report_activity(self, payload: dict[str, Any] | None) -> None:
        cb = self._on_activity
        if cb is None:
            return
        try:
            cb(payload)
        except Exception:
            pass

    def _has_active_background_work(self) -> bool:
        return self._state.session_state in ("running", "requires_action") or bool(
            self._state.inflight_tasks
        )

    @staticmethod
    def _is_main_turn_activity(msg: Any) -> bool:
        if isinstance(msg, dict):
            return (
                msg.get("type") in ("stream_event", "assistant")
                and msg.get("parent_tool_use_id") is None
            )
        if isinstance(msg, (StreamEvent, AssistantMessage)):
            return msg.parent_tool_use_id is None
        return False

    @classmethod
    def _is_autonomous_wakeup(cls, msg: Any) -> bool:
        if cls._is_main_turn_activity(msg):
            return True
        if isinstance(msg, dict) and msg.get("type") == "system":
            sub = msg.get("subtype")
            if sub == "session_state_changed" and msg.get("state") == "running":
                return True
            if sub == "task_started" and msg.get("task_type") in DEFERRING_TASK_TYPES:
                return True
        elif isinstance(msg, SystemMessage):
            sub = msg.subtype
            data = msg.data if isinstance(msg.data, dict) else {}
            if sub == "session_state_changed" and data.get("state") == "running":
                return True
            if sub == "task_started" and data.get("task_type") in DEFERRING_TASK_TYPES:
                return True
        return False

    def _check_alive(self) -> None:
        if self._dead or self._closed:
            raise AdapterError("Claude session is no longer running.")

    async def _emit_locked(self, event: Event) -> None:
        async with self._emit_lock:
            await self._emit(event)

    def _start_reader(self) -> None:
        self._read_task = asyncio.create_task(self._read_loop())

    def _start_tool_check(self) -> None:
        if self._tool_server is not None:
            self._tools_are_ours = asyncio.create_task(self._check_tool_server(self._tool_server))

    async def _check_tool_server(self, server: ToolServer) -> bool:
        problem = await self._tool_server_problem(server)
        if problem is None:
            return True
        await self._emit_locked(Event("error", {"message": f"Helpers are off in this chat: {problem}"}))
        return False

    async def _tool_server_problem(self, server: ToolServer) -> str | None:
        """None once Claude Code's only server with Bridge's name is this one. Until then its tools are like any other's."""
        deadline = time.monotonic() + TOOL_SERVER_WAIT
        while True:
            try:
                servers = (await self._client.get_mcp_status()).get("mcpServers") or []
            except Exception as exc:
                return f"Claude Code did not say which tool servers it has ({exc})."
            named = [s for s in servers if s.get("name") == SERVER_NAME]
            if len(named) > 1:
                return f"Claude Code has more than one tool server called {SERVER_NAME!r}."
            if named:
                url = (named[0].get("config") or {}).get("url")
                if url is not None and url != server.url:
                    return f"another tool server is called {SERVER_NAME!r}."
                status = named[0].get("status")
                if status == "connected" and server.seen():
                    return None
                if status not in ("connected", "pending"):
                    return f"Claude Code did not connect to Bridge's tool server ({status})."
            if time.monotonic() >= deadline:
                return "Claude Code did not connect to Bridge's tool server in time."
            await asyncio.sleep(TOOL_SERVER_POLL)

    def _reset_transcript_cache(self, session_id: str | None) -> None:
        self._transcript_path = None
        self._last_transcript_sig = None
        self._transcript_session_id = session_id
        self._title_found_for_session_id = None

    def _cancel_title_watch(self) -> None:
        task = self._title_watch_task
        self._title_watch_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _sync_title(self, turn_id: str | None = None) -> bool:
        if self._closed or self._dead:
            return False
        if self._folder is None and self._claude_dir is None:
            return False
        sid = self.harness_session_id
        if not sid:
            return False
        if sid != self._transcript_session_id:
            self._reset_transcript_cache(sid)
        try:
            path, sig, title, changed = await asyncio.to_thread(
                _read_title_if_changed,
                sid,
                self._folder,
                self._claude_dir,
                self._transcript_path,
                self._last_transcript_sig,
            )
        except Exception:
            return False
        if self._closed or self._dead or self.harness_session_id != sid:
            return False
        self._transcript_path = path
        self._last_transcript_sig = sig
        if changed and title:
            self._title_found_for_session_id = sid
            if title != self._last_emitted_title:
                self._last_emitted_title = title
                await self._emit_locked(Event("title", {"title": title}, turn_id=turn_id))
                return True
        return False

    def _start_title_watch(
        self, turn_id: str | None, *, expect_change: bool = False
    ) -> None:
        if self._closed or self._dead:
            return
        if self._folder is None and self._claude_dir is None:
            return
        self._cancel_title_watch()
        baseline_title = self._last_emitted_title
        delays = self._title_poll_delays

        async def _watch() -> None:
            try:
                for delay in delays:
                    if delay > 0:
                        await asyncio.sleep(delay)
                    if self._closed or self._dead:
                        return
                    emitted = await self._sync_title(turn_id=turn_id)
                    if expect_change:
                        if emitted or (
                            self._last_emitted_title is not None
                            and self._last_emitted_title != baseline_title
                        ):
                            return
                    elif self._title_found_for_session_id == self.harness_session_id:
                        return
            except asyncio.CancelledError:
                return
            finally:
                if self._title_watch_task is asyncio.current_task():
                    self._title_watch_task = None

        self._title_watch_task = asyncio.create_task(_watch())

    async def _can_use_tool(
        self,
        tool_name: str,
        tool_input: dict[str, Any],
        ctx: ToolPermissionContext,
    ) -> PermissionResult:
        if tool_name in self._own_tools and self._tools_are_ours is not None and await asyncio.shield(self._tools_are_ours):
            return PermissionResultAllow(updated_input=tool_input)  # Bridge asks the operator itself where it has to

        req_id = getattr(ctx, "tool_use_id", None) or f"req-{uuid.uuid4().hex[:8]}"
        turn_id = self._current_turn_id

        if tool_name == "AskUserQuestion":
            data: dict[str, Any] = {
                "request_id": req_id,
                "kind": "question",
                "answer_by": "request",
                "questions": _map_ask_user_questions(tool_input),
                "outside_sandbox": False,
            }
        elif tool_name == "ExitPlanMode":
            data = {
                "request_id": req_id,
                "kind": "plan",
                "answer_by": "request",
                "plan": str(tool_input.get("plan") or ""),
                "outside_sandbox": False,
            }
        else:
            data = {
                "request_id": req_id,
                "kind": "permission",
                "answer_by": "request",
                "tool": normalise_tool(tool_name, tool_input),
                "outside_sandbox": False,
            }

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[req_id] = fut
        await self._emit_locked(Event("request_opened", data, turn_id=turn_id))

        try:
            ans = await fut
        except asyncio.CancelledError:
            self._pending.pop(req_id, None)
            if not self._closed and not self._dead:
                await self._emit_locked(
                    Event(
                        "request_closed",
                        {"request_id": req_id, "outcome": "lost", "by": "auto"},
                        turn_id=turn_id,
                    )
                )
            raise
        finally:
            self._pending.pop(req_id, None)

        if tool_name == "AskUserQuestion":
            answers = ans.get("answers") if isinstance(ans.get("answers"), dict) else {}
            return PermissionResultAllow(updated_input={**tool_input, "answers": answers})

        if tool_name == "ExitPlanMode":
            if ans.get("approve"):
                return PermissionResultAllow(updated_input=tool_input)
            note = str(ans.get("note") or "").strip()
            msg = f"Denied: {note}" if note else "Denied: by the operator"
            return PermissionResultDeny(message=msg)

        if ans.get("allow"):
            return PermissionResultAllow(updated_input=tool_input)
        note = str(ans.get("note") or "").strip()
        return PermissionResultDeny(message=f"Denied: {note or 'by the operator'}")

    async def _raw_message_stream(self) -> AsyncIterator[Any]:
        query_obj = getattr(self._client, "_query", None)
        if query_obj is not None and hasattr(query_obj, "receive_messages"):
            async for raw in query_obj.receive_messages():
                yield raw
        else:
            async for msg in self._client.receive_messages():
                yield msg

    async def _emit_post_turn_metadata(
        self, turn_id: str | None, was_slash: bool
    ) -> None:
        ctx_model: str | None = None
        try:
            ctx = await self._client.get_context_usage()
            if isinstance(ctx, dict):
                used = ctx.get("totalTokens")
                size = ctx.get("maxTokens") or ctx.get("rawMaxTokens")
                if used is not None and size is not None:
                    await self._emit_locked(
                        Event(
                            "context",
                            {"used": int(used), "size": int(size)},
                            turn_id=turn_id,
                        )
                    )
                if isinstance(ctx.get("model"), str) and ctx["model"]:
                    ctx_model = ctx["model"]
        except Exception:
            pass

        if was_slash:
            try:
                info = await self._client.get_server_info()
                if isinstance(info, dict):
                    # The SDK answers with its connect-time copy, so keep any newer commands.
                    if self._state.live_commands is not None:
                        info = {**info, "commands": self._state.live_commands}
                    self._state.server_info = info
            except Exception:
                pass
            active_model = ctx_model or self._state.last_model
            if active_model:
                self._state.current_options["model"] = match_model_choice(
                    self._state.server_info, active_model
                )
            info_dict = self._state.server_info or {}
            await self._emit_locked(
                Event(
                    "options",
                    {
                        "options": options_from_server_info(
                            info_dict, self._state.current_options
                        )
                    },
                    turn_id=turn_id,
                )
            )
            await self._emit_locked(
                Event(
                    "commands",
                    {
                        "commands": commands_from_server_info(
                            info_dict, self._state.terminal_slash_commands
                        )
                    },
                    turn_id=turn_id,
                )
            )

        try:
            await self._sync_title(turn_id=turn_id)
        except Exception:
            pass

    async def _read_loop(self) -> None:
        err_msg: str | None = None
        try:
            async for msg in self._raw_message_stream():
                if self._closed:
                    return

                prev_tsc = list(self._state.terminal_slash_commands)
                is_result = (
                    isinstance(msg, dict) and msg.get("type") == "result"
                ) or isinstance(msg, ResultMessage)

                if self._current_turn_id is None and self._is_autonomous_wakeup(msg):
                    auto_tid = f"auto-{uuid.uuid4().hex[:10]}"
                    self._current_turn_id = auto_tid
                    self._turn_was_slash = False
                    self._last_turn_failed = False
                    self._deferred_turn_done = None
                    self._autonomous_turn_active = True
                    await self._emit_locked(
                        Event("state", {"state": "working"}, turn_id=auto_tid)
                    )
                elif self._deferred_turn_done is not None and self._is_main_turn_activity(msg):
                    # A follow-up turn started after a deferred result; wait for its own result.
                    self._deferred_turn_done = None

                tid = self._current_turn_id
                was_slash = self._turn_was_slash

                if is_result:
                    res_sid = (
                        msg.get("session_id")
                        if isinstance(msg, dict)
                        else getattr(msg, "session_id", None)
                    )
                    if isinstance(res_sid, str) and res_sid and res_sid != self.harness_session_id:
                        self.harness_session_id = res_sid
                        self._reset_transcript_cache(res_sid)
                    # Emit context (and slash-refreshed options/commands) BEFORE usage & turn_done
                    # so the turn always finishes cleanly on usage -> turn_done -> state idle.
                    await self._emit_post_turn_metadata(tid, was_slash)

                progress = extract_progress(msg)
                if progress is not None:
                    if progress.get("kind") == "status" and progress.get("status") is None:
                        self._report_activity(None)
                    else:
                        enriched = dict(progress)
                        enriched["ts"] = time.time()
                        if tid:
                            enriched["turn_id"] = tid
                        self._report_activity(enriched)

                events = map_message(msg, tid, self._state)

                if (
                    self._state.session_id
                    and self._state.session_id != self.harness_session_id
                ):
                    self.harness_session_id = self._state.session_id
                    self._reset_transcript_cache(self.harness_session_id)

                if (
                    self._state.terminal_slash_commands != prev_tsc
                    and self._state.server_info is not None
                ):
                    await self._emit_locked(
                        Event(
                            "commands",
                            {
                                "commands": commands_from_server_info(
                                    self._state.server_info,
                                    self._state.terminal_slash_commands,
                                )
                            },
                            turn_id=tid,
                        )
                    )

                if is_result:
                    turn_done_evs = [ev for ev in events if ev.kind == "turn_done"]
                    other_evs = [ev for ev in events if ev.kind != "turn_done"]
                    ended = (
                        str(turn_done_evs[-1].data.get("ended", "normal"))
                        if turn_done_evs
                        else "normal"
                    )
                    defer_done = (
                        ended == "normal"
                        and bool(turn_done_evs)
                        and self._has_active_background_work()
                    )
                    if defer_done:
                        for ev in other_evs:
                            await self._emit_locked(ev)
                        self._deferred_turn_done = turn_done_evs[-1]
                        self._turn_was_slash = False
                        self._last_turn_failed = False
                    else:
                        # Clear turn tracking BEFORE emitting turn_done so a queued turn
                        # dispatched from inside Session's turn_done handler keeps its new turn_id.
                        self._deferred_turn_done = None
                        self._autonomous_turn_active = False
                        if ended in ("interrupted", "failed"):
                            self._state.inflight_tasks.clear()
                        self._current_turn_id = None
                        self._turn_was_slash = False
                        self._last_turn_failed = ended == "failed"
                        for ev in events:
                            await self._emit_locked(ev)
                else:
                    for ev in events:
                        if ev.kind == "title":
                            self._last_emitted_title = ev.data["title"]
                        await self._emit_locked(ev)

                    if not self._has_active_background_work():
                        if self._deferred_turn_done is not None:
                            td = self._deferred_turn_done
                            self._deferred_turn_done = None
                            if self._state.interrupt_requested:
                                td = Event(
                                    "turn_done",
                                    {"ended": "interrupted"},
                                    turn_id=td.turn_id,
                                )
                                self._state.interrupt_requested = False
                                self._state.saw_interrupt = False
                            self._current_turn_id = None
                            self._turn_was_slash = False
                            self._autonomous_turn_active = False
                            await self._emit_locked(td)
                        elif (
                            self._autonomous_turn_active
                            and self._current_turn_id is not None
                            and self._state.session_state == "idle"
                        ):
                            auto_tid = self._current_turn_id
                            self._current_turn_id = None
                            self._turn_was_slash = False
                            self._autonomous_turn_active = False
                            await self._emit_locked(
                                Event("turn_done", {"ended": "normal"}, turn_id=auto_tid)
                            )

        except asyncio.CancelledError:
            return
        except Exception as exc:
            err_msg = str(exc) or repr(exc)

        if self._closed:
            return

        self._dead = True
        self._cancel_title_watch()
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.cancel()
        self._pending.clear()

        tid = self._current_turn_id
        self._current_turn_id = None
        self._turn_was_slash = False
        if tid is not None or not self._last_turn_failed:
            await self._emit_locked(
                Event(
                    "error",
                    {"message": err_msg or "Claude Code process exited unexpectedly."},
                    turn_id=tid,
                )
            )
            await self._emit_locked(
                Event("turn_done", {"ended": "failed"}, turn_id=tid)
            )

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        self._check_alive()
        first_txt = _first_text(blocks).lstrip()
        self._turn_was_slash = first_txt.startswith("/")
        self._last_turn_failed = False
        self._deferred_turn_done = None
        self._autonomous_turn_active = False
        self._state.interrupt_requested = False
        self._state.saw_interrupt = False
        first_cmd = first_txt.split()[0].lower() if first_txt else ""
        if first_cmd == "/clear":
            self._state.pending_history_clear = "clear"
        elif first_cmd == "/compact":
            self._state.pending_history_clear = "compact"
        else:
            self._state.pending_history_clear = None

        content = blocks_to_claude_content(blocks)
        self._current_turn_id = turn_id
        try:
            if isinstance(content, str):
                await self._client.query(content, session_id=self.harness_session_id)
            else:
                payload = {
                    "type": "user",
                    "message": {"role": "user", "content": content},
                    "parent_tool_use_id": None,
                    "session_id": self.harness_session_id,
                }

                async def _single() -> AsyncIterator[dict[str, Any]]:
                    yield payload

                await self._client.query(_single(), session_id=self.harness_session_id)
        except Exception as exc:
            self._current_turn_id = None
            self._turn_was_slash = False
            self._state.pending_history_clear = None
            raise AdapterError(str(exc)) from exc

        if first_cmd in {"/rename", "/name"}:
            self._start_title_watch(turn_id, expect_change=True)
        elif (
            first_cmd != "/clear"
            and self._title_found_for_session_id != self.harness_session_id
        ):
            self._start_title_watch(turn_id, expect_change=False)

    async def answer(self, request_id: str, answer: dict[str, Any]) -> None:
        self._check_alive()
        fut = self._pending.pop(request_id, None)
        if fut is not None and not fut.done():
            fut.set_result(answer)

    async def interrupt(self) -> None:
        self._check_alive()
        prev_flag = self._state.interrupt_requested
        if self._current_turn_id is not None:
            self._state.interrupt_requested = True
        try:
            await self._client.interrupt()
        except Exception as exc:
            self._state.interrupt_requested = prev_flag
            raise AdapterError(str(exc)) from exc

        if self._deferred_turn_done is not None:
            td = self._deferred_turn_done
            self._deferred_turn_done = None
            self._current_turn_id = None
            self._turn_was_slash = False
            self._autonomous_turn_active = False
            self._state.inflight_tasks.clear()
            self._state.interrupt_requested = False
            self._state.saw_interrupt = False
            await self._emit_locked(
                Event("turn_done", {"ended": "interrupted"}, turn_id=td.turn_id)
            )

    async def set_option(self, name: str, value: str) -> None:
        self._check_alive()
        if name == "model":
            target = None if value in ("", "default") else value
            try:
                await self._client.set_model(target)
            except Exception as exc:
                raise AdapterError(str(exc)) from exc
            self._state.current_options["model"] = value
        elif name == "mode":
            norm_mode = _normalise_claude_mode(value)
            if norm_mode not in ALLOWED_MODE_VALUES:
                raise AdapterError(f"Permission mode {value!r} is not allowed.")
            try:
                await self._client.set_permission_mode(norm_mode)  # type: ignore[arg-type]
            except Exception as exc:
                raise AdapterError(str(exc)) from exc
            self._state.current_options["mode"] = norm_mode
        elif name == "effort":
            raise AdapterError("Claude effort can only be set when opening a session.")
        else:
            raise AdapterError(f"Unknown Claude option: {name!r}")

        opts = options_from_server_info(
            self._state.server_info or {}, self._state.current_options
        )
        await self._emit_locked(Event("options", {"options": opts}))

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.cancel()
        self._pending.clear()
        if self._tools_are_ours is not None:
            self._tools_are_ours.cancel()
        current = asyncio.current_task()
        watch_task = self._title_watch_task
        self._title_watch_task = None
        if (
            watch_task is not None
            and watch_task is not current
            and not watch_task.done()
        ):
            watch_task.cancel()
            try:
                await watch_task
            except asyncio.CancelledError:
                pass
        if (
            self._read_task is not None
            and self._read_task is not current
            and not self._read_task.done()
        ):
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass
        try:
            await self._client.disconnect()
        except Exception:
            pass


class ClaudeAdapter:
    name: str = "claude"

    def __init__(self, cli_path: str | None = None) -> None:
        self._cli_path = cli_path

    def capabilities(self) -> Capabilities:
        return Capabilities(images=True, deny_note=True, app_rules=False, asks_helpers=True)

    def options_signature(self) -> str | None:
        """Identify the installed CLI build; its model list only changes with it.

        Reads file size and time instead of running ``claude --version`` so it is
        cheap enough to poll. An npm install leaves the ``claude.cmd`` shim as it
        was on update, so the package behind it counts too.
        """
        cli_path = self._cli_path or shutil.which("claude")
        if not cli_path:
            return None
        cli = Path(cli_path)
        package = cli.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "package.json"
        parts: list[str] = []
        for path in (cli, package):
            try:
                st = path.stat()
            except OSError:
                continue
            parts.append(f"{path}|{st.st_size}|{st.st_mtime_ns}")
        return "\n".join(parts) or None

    async def list_sessions(self, folder: Path) -> list[SessionInfo]:
        return []

    async def open(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
        *,
        on_activity: Callable[[dict[str, Any] | None], None] | None = None,
        tool_server: ToolServer | None = None,
    ) -> ClaudeAdapterSession:
        cli_path = self._cli_path or shutil.which("claude")
        if not cli_path:
            raise AdapterError("Claude Code CLI ('claude') was not found on PATH.")

        raw_mode = options.get("mode") or "auto"
        mode = _normalise_claude_mode(raw_mode)
        if mode in _FORBIDDEN_MODES or mode not in ALLOWED_MODE_VALUES:
            raise AdapterError(f"Permission mode {raw_mode!r} is not allowed.")

        model = options.get("model") or ""
        effort = options.get("effort") or ""
        tools = _parse_tools_option(options.get("tools"))

        system_prompt: dict[str, Any] = {"type": "preset", "preset": "claude_code"}
        if options.get("append_system_prompt"):
            system_prompt["append"] = options["append_system_prompt"]

        harness_session_id = resume_id if resume_id else str(uuid.uuid4())
        current_options: dict[str, str] = {"mode": mode}
        if model:
            current_options["model"] = model
        if effort:
            current_options["effort"] = effort

        state = MapState(
            current_options=current_options,
            session_id=harness_session_id,
            terminal_slash_commands=list(DEFAULT_TERMINAL_ONLY),
        )

        # Placeholder callback bound once session object exists
        session_holder: list[ClaudeAdapterSession] = []

        async def _can_use_wrapper(
            tool_name: str, tool_input: dict[str, Any], ctx: ToolPermissionContext
        ) -> PermissionResult:
            return await session_holder[0]._can_use_tool(tool_name, tool_input, ctx)

        mcp_servers: dict[str, Any] = {}
        if tool_server is not None:
            mcp_servers[SERVER_NAME] = {
                "type": "http",
                "url": tool_server.url,
                "headers": {"Authorization": f"Bearer {tool_server.key}"},
                "alwaysLoad": True,  # the tools stay in view instead of behind Claude Code's tool search
            }

        agent_opts = ClaudeAgentOptions(
            cwd=str(Path(folder)),
            mcp_servers=mcp_servers,
            cli_path=cli_path,
            model=None if model in ("", "default") else model,
            effort=effort or None,  # type: ignore[arg-type]
            permission_mode=mode,  # type: ignore[arg-type]
            tools=tools,
            resume=resume_id if resume_id else None,
            session_id=None if resume_id else harness_session_id,
            setting_sources=["user", "project", "local"],
            system_prompt=system_prompt,  # type: ignore[arg-type]
            env={
                "CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS": "1",
                # ON-017: the CLI leaves the claude.ai artifact tools (claude-artifacts
                # MCP server, publish_files) off for SDK entrypoints by default.
                "CLAUDE_CODE_ARTIFACT": "1",
            },
            max_buffer_size=64 * 1024 * 1024,
            include_partial_messages=True,
            hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[_noop_hook])]},
            can_use_tool=_can_use_wrapper,
        )

        client = ClaudeSDKClient(options=agent_opts)
        session = ClaudeAdapterSession(
            client=client,
            harness_session_id=harness_session_id,
            emit=emit,
            state=state,
            on_activity=on_activity,
            folder=Path(folder),
            tool_server=tool_server,
        )
        session_holder.append(session)

        async with _ENV_LOCK:
            saved_env = _scrubbed_env_pop()
            try:
                await client.connect()
            except Exception as exc:
                raise AdapterError(f"Failed to start Claude Code: {exc}") from exc
            finally:
                _restore_env(saved_env)

        try:
            info = await client.get_server_info() or {}
            state.server_info = info
            opts_list = options_from_server_info(info, state.current_options)
            for item in opts_list:
                state.current_options[item["name"]] = item["value"]
            await session._emit_locked(Event("options", {"options": opts_list}))
            await session._emit_locked(
                Event(
                    "commands",
                    {
                        "commands": commands_from_server_info(
                            info, state.terminal_slash_commands
                        )
                    },
                )
            )
            if resume_id:
                await session._sync_title()
        except Exception as exc:
            await session.close()
            raise AdapterError(f"Failed to initialise Claude Code session: {exc}") from exc

        session._start_reader()
        session._start_tool_check()
        return session


async def _run_smoke(repo: Path) -> int:
    from bridge.manager import Manager

    with tempfile.TemporaryDirectory(prefix="bridge-claude-smoke-") as tmp:
        data_dir = Path(tmp)
        turns_recorded: list[dict[str, Any]] = []

        manager = Manager(
            data_dir=data_dir,
            adapters={"claude": ClaudeAdapter()},
            rules_path=data_dir / "rules.json",
            on_turn=lambda _s, u: turns_recorded.append(u),
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
        )

        async def _wait_idle(sess: Any, timeout: float = 90.0) -> None:
            loop = asyncio.get_running_loop()
            deadline = loop.time() + timeout
            while loop.time() < deadline:
                if sess.state in {"idle", "failed", "stopped"}:
                    return
                await asyncio.sleep(0.05)
            raise TimeoutError(f"Session stayed in state {sess.state!r}")

        try:
            session = await manager.create(
                repo, "claude", {"model": "haiku", "effort": "low", "mode": "auto"}
            )
            await session.send(
                session.incarnation,
                [{"type": "text", "text": "Reply with the single word ok"}],
            )
            await _wait_idle(session)

            records1 = session.log.read()
            print("=== Turn 1 logged records ===", flush=True)
            for rec in records1:
                summary = (
                    {k: v for k, v in rec["data"].items() if k != "commands"}
                    if rec["kind"] == "commands"
                    else rec["data"]
                )
                print(f"  seq={rec['seq']} kind={rec['kind']} data={json.dumps(summary, default=str)[:200]}", flush=True)

            tail1 = [r["kind"] for r in records1[-3:]]
            ok1 = (
                tail1 == ["usage", "turn_done", "state"]
                and records1[-2]["data"].get("ended") == "normal"
                and records1[-1]["data"].get("state") == "idle"
            )
            if not ok1:
                print(f"FAIL turn 1 tail={tail1}", file=sys.stderr)
                return 1

            await session.stop()
            seq_before_resume = session.log.last_seq

            resumed = await manager.resume(session.session_id)
            await resumed.send(
                resumed.incarnation,
                [{"type": "text", "text": "Reply with the single word again"}],
            )
            await _wait_idle(resumed)

            records2 = resumed.log.read(seq_before_resume + 1)
            print("=== Resume + Turn 2 logged records ===", flush=True)
            for rec in records2:
                summary = (
                    {k: v for k, v in rec["data"].items() if k != "commands"}
                    if rec["kind"] == "commands"
                    else rec["data"]
                )
                print(f"  seq={rec['seq']} kind={rec['kind']} data={json.dumps(summary, default=str)[:200]}", flush=True)

            tail2 = [r["kind"] for r in records2[-3:]]
            # Check no replayed user_message or prior turn text leaked before our new user_message
            user_msgs_after = [r for r in records2 if r["kind"] == "user_message"]
            usage_after = [r for r in records2 if r["kind"] == "usage"]
            ok2 = (
                tail2 == ["usage", "turn_done", "state"]
                and records2[-2]["data"].get("ended") == "normal"
                and records2[-1]["data"].get("state") == "idle"
                and len(user_msgs_after) == 1
                and len(usage_after) == 1
            )
            if not ok2:
                print(f"FAIL turn 2 tail={tail2} user_msgs={len(user_msgs_after)} usage={len(usage_after)}", file=sys.stderr)
                return 1

            print(f"PASS smoke check! turns_recorded={len(turns_recorded)}", flush=True)
            for idx, u in enumerate(turns_recorded, 1):
                print(f"  turn {idx} usage: model={u.get('model')} dollars={u.get('dollars')} source={u.get('dollars_source')}", flush=True)
            return 0
        finally:
            await manager.stop_all()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 2 and args[0] == "--smoke":
        return asyncio.run(_run_smoke(Path(args[1]).resolve()))
    print("Usage: uv run python -m bridge.adapters.claude --smoke <scratch_repo>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
