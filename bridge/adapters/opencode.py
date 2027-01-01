"""opencode harness adapter speaking ACP over stdio (ON-024).

The session lifecycle follows AgyAdapterSession's pattern in its own class, so the agy
path stays untouched.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import uuid
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from bridge.adapter import AdapterError, Capabilities, Emit, SessionInfo, ToolServer
from bridge.adapters.acp import AcpClient, AcpError
from bridge.adapters.agy_map import blocks_to_acp_prompt
from bridge.adapters.held import HeldClient
from bridge.adapters.opencode_config import (
    HELPER_ENV,
    HELPER_RULES,
    ConfigError,
    build_helper_config,
    build_launch_config,
    debug_agent_argv,
    debug_config_argv,
    env_in_reach,
    helper_agent_problem,
    helper_mode,
    helper_plugins,
    mode_refusal,
    read_resolved_config,
    write_instructions_file,
)
from bridge.adapters.opencode_map import (
    COMPACT_COMMAND,
    CostTracker,
    OpencodeMapState,
    flush_held,
    map_update,
    options_from_config_options,
    permission_outcome,
    permission_request_event,
)
from bridge.events import Event

ConfigReader = Callable[[Path, Mapping[str, str]], Awaitable[dict[str, Any]]]

_OPTION_APPLY_ORDER = ("model", "effort", "mode")
_METHOD_NOT_FOUND = -32601
_UNNAMED_TITLE_PREFIX = "New session -"
_LIST_TIMEOUT = 10.0
_REPLY_FLUSH_TIMEOUT = 2.0
_STEP_SECONDS = 1.0  # the longest wait for a step that opencode asks about; it came within 0.02 s


def _first_text(blocks: list[dict[str, Any]]) -> str:
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            return str(block.get("text") or "")
    return ""


def _is_compact(text: str) -> bool:
    stripped = text.lstrip()
    return stripped == "/compact" or stripped.startswith(("/compact ", "/compact\n", "/compact\t"))


def _split_tools(raw: str | None) -> list[str] | None:
    if not raw:
        return None
    tools = [t.strip() for t in str(raw).split(",") if t.strip()]
    return tools or None


def _log_note(folder: Path, note: str) -> None:
    if sys.stderr is not None:
        print(f"bridge: opencode {folder}: {note}", file=sys.stderr, flush=True)


class OpencodeAdapterSession:
    def __init__(
        self,
        *,
        client: AcpClient,
        emit: Emit,
        state: OpencodeMapState,
        tracker: CostTracker,
        folder: Path,
        resolved: dict[str, Any] | None = None,
        restricted: bool = False,
        works: bool = False,
    ) -> None:
        self._client = client
        self._emit = emit
        self._state = state
        self._tracker = tracker
        self._folder = folder
        # The resolved config read at open, kept for the mode guard (round-table O10).
        self._resolved: dict[str, Any] = resolved if resolved is not None else {}
        self._restricted = restricted
        self._works = works  # a helper whose commands Bridge judges
        self.harness_session_id: str = ""
        self.agent_info: dict[str, Any] = {}

        self._emit_lock = asyncio.Lock()
        self._pending_permissions: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._permission_tasks: dict[str, asyncio.Task[Any]] = {}
        self._prompt_tasks: set[asyncio.Task[None]] = set()
        self._current_turn_id: str | None = None
        self._replayed = False
        self._emitted_live_commands = False
        self._title_checked = False
        self._dead = False
        self._closed = False

    def _check_alive(self) -> None:
        if self._dead or self._closed:
            raise AdapterError("opencode session is no longer running.")

    async def _emit_locked(self, event: Event) -> None:
        if event.kind == "commands" and not event.replayed:
            self._emitted_live_commands = True
        async with self._emit_lock:
            await self._emit(event)

    def _option_value(self, name: str) -> str:
        for item in self._state.latest_options:
            if item.get("name") == name:
                return str(item.get("value") or "")
        return ""

    def _record_options(self, result: dict[str, Any]) -> list[dict[str, Any]]:
        opts = options_from_config_options(
            result.get("configOptions") or [], self._state.effort_choices_by_model
        )
        if opts:
            self._state.latest_options = opts
            for item in opts:
                if item["name"] == "effort" and isinstance(item.get("choices_by_model"), dict):
                    self._state.effort_choices_by_model = dict(item["choices_by_model"])
        return opts

    def _error(self, message: str, raw: Any, *, replayed: bool = False) -> Event:
        return Event(
            "error",
            {"message": message, "raw": raw},
            turn_id=self._current_turn_id,
            replayed=replayed,
        )

    async def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if method != "session/update":
            await self._emit_locked(
                self._error(
                    f"Unknown ACP notification method: {method!r}",
                    {"method": method, "params": params},
                    replayed=self._replayed,
                )
            )
            return
        update = params.get("update")
        if not isinstance(update, dict):
            await self._emit_locked(
                self._error(
                    "Malformed session/update notification",
                    {"method": method, "params": params},
                    replayed=self._replayed,
                )
            )
            return
        if update.get("sessionUpdate") == "usage_update" and not self._replayed:
            cost = update.get("cost")
            amount = cost.get("amount") if isinstance(cost, dict) else None
            if isinstance(amount, (int, float)) and not isinstance(amount, bool):
                self._tracker.observe(float(amount))
        for ev in map_update(
            update, self._state, turn_id=self._current_turn_id, replayed=self._replayed
        ):
            await self._emit_locked(ev)

    async def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method != "session/request_permission":
            await self._emit_locked(
                self._error(
                    f"Unknown ACP request method: {method!r}",
                    {"method": method, "params": params},
                )
            )
            raise AcpError(f"Unsupported method: {method}", code=_METHOD_NOT_FOUND)

        tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        raw_call_id = str(tool_call.get("toolCallId") or "")
        if raw_call_id and raw_call_id not in self._pending_permissions:
            req_id = raw_call_id
        else:
            req_id = f"perm-{uuid.uuid4().hex[:10]}"
        options = params.get("options") if isinstance(params.get("options"), list) else []

        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending_permissions[req_id] = fut
        task = asyncio.current_task()
        if task is not None:
            # The client writes our reply from this task once we return; interrupt waits on
            # it so every cancelled answer reaches opencode before session/cancel.
            self._permission_tasks[req_id] = task

        try:
            if self._works:
                await self._until_started(raw_call_id, fut)
            if not fut.done():
                await self._emit_locked(
                    permission_request_event(
                        params, self._state, request_id=req_id, turn_id=self._current_turn_id
                    )
                )
            answer = await fut
        finally:
            self._pending_permissions.pop(req_id, None)
            self._permission_tasks.pop(req_id, None)
        return permission_outcome(answer, options)

    async def _until_started(self, call_id: str, answered: asyncio.Future[dict[str, Any]]) -> None:
        """Until the step has said in which folder its command runs. opencode asks with the command alone, and may tell the rest just after it (1.19.5)."""
        until = asyncio.get_running_loop().time() + _STEP_SECONDS
        while call_id not in self._state.started and not answered.done() and asyncio.get_running_loop().time() < until:
            await asyncio.sleep(0.02)

    async def _on_malformed(self, line: str) -> None:
        await self._emit_locked(
            self._error("Malformed ACP message", line, replayed=self._replayed)
        )

    def _cancel_pending_permissions(self, *, reply_cancelled: bool = False) -> None:
        pending = list(self._pending_permissions.values())
        self._pending_permissions.clear()
        for fut in pending:
            if not fut.done():
                if reply_cancelled:
                    fut.set_result({"cancelled": True})
                else:
                    fut.cancel()

    async def _on_exit(self, returncode: int | None) -> None:
        if self._closed or self._dead:
            return
        self._dead = True
        self._cancel_pending_permissions()

        turn_id = self._current_turn_id
        self._current_turn_id = None
        for ev in flush_held(self._state, turn_id=turn_id):
            await self._emit_locked(ev)
        if turn_id is not None:
            # A failed turn is recorded as unknown cost, never dropped from the ledger.
            await self._emit_locked(Event("usage", self._tracker.end_turn(None), turn_id=turn_id))
        await self._emit_locked(
            Event(
                "error",
                {"message": f"opencode process exited unexpectedly (code {returncode})"},
                turn_id=turn_id,
            )
        )
        await self._emit_locked(Event("turn_done", {"ended": "failed"}, turn_id=turn_id))

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        self._check_alive()
        prompt = blocks_to_acp_prompt(blocks)
        compact = _is_compact(_first_text(blocks))
        self._state.task_ran = False
        self._tracker.begin_turn(self._option_value("model"))
        self._current_turn_id = turn_id

        async def _on_prompt_reply(res: dict[str, Any]) -> None:
            stop_reason = res.get("stopReason")
            for ev in flush_held(self._state, turn_id=turn_id):
                await self._emit_locked(ev)
            if self._state.task_ran:
                self._tracker.note_task()
            usage = self._tracker.end_turn(stop_reason if isinstance(stop_reason, str) else None)
            await self._emit_locked(Event("usage", usage, turn_id=turn_id))
            if stop_reason == "end_turn":
                if compact:
                    await self._emit_locked(
                        Event("history_cleared", {"how": "compact"}, turn_id=turn_id)
                    )
                ended = "normal"
            elif stop_reason == "cancelled":
                self._cancel_pending_permissions()
                ended = "interrupted"
            else:
                self._cancel_pending_permissions()
                await self._emit_locked(
                    Event(
                        "error",
                        {"message": f"Unexpected ACP stopReason: {stop_reason!r}", "raw": res},
                        turn_id=turn_id,
                    )
                )
                ended = "failed"
            if self._current_turn_id == turn_id:
                self._current_turn_id = None
            await self._emit_locked(Event("turn_done", {"ended": ended}, turn_id=turn_id))

        try:
            _, fut = await self._client._send_call(
                "session/prompt",
                {"sessionId": self.harness_session_id, "prompt": prompt},
                on_reply=_on_prompt_reply,
            )
        except AcpError as exc:
            self._tracker.end_turn(None)
            if self._current_turn_id == turn_id:
                self._current_turn_id = None
            raise AdapterError(str(exc)) from exc

        task = asyncio.create_task(self._watch_prompt(fut, turn_id))
        self._prompt_tasks.add(task)
        task.add_done_callback(self._prompt_tasks.discard)

    async def _watch_prompt(self, fut: asyncio.Future[dict[str, Any]], turn_id: str) -> None:
        try:
            res = await fut
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if self._dead or self._closed:
                return
            self._cancel_pending_permissions()
            if self._current_turn_id == turn_id:
                self._current_turn_id = None
                # AcpClient skips on_reply for an error reply, so flush this turn's held calls
                # here; otherwise they would start under the next turn's id. A flushed task
                # call sets task_ran, which send() resets before the next turn.
                for ev in flush_held(self._state, turn_id=turn_id):
                    await self._emit_locked(ev)
                usage = self._tracker.end_turn(None)
                await self._emit_locked(Event("usage", usage, turn_id=turn_id))
                await self._emit_locked(Event("error", {"message": str(exc)}, turn_id=turn_id))
                await self._emit_locked(Event("turn_done", {"ended": "failed"}, turn_id=turn_id))
            return
        if res.get("stopReason") == "end_turn" and not self._title_checked:
            self._title_checked = True
            await self._emit_title(turn_id)

    async def _emit_title(self, turn_id: str) -> None:
        try:
            res = await self._client.call(
                "session/list", {"cwd": str(self._folder)}, timeout=_LIST_TIMEOUT
            )
        except Exception:
            return
        sessions = res.get("sessions") if isinstance(res.get("sessions"), list) else []
        for entry in sessions:
            if isinstance(entry, dict) and entry.get("sessionId") == self.harness_session_id:
                title = entry.get("title")
                if (
                    isinstance(title, str)
                    and title.strip()
                    and not title.startswith(_UNNAMED_TITLE_PREFIX)
                    and not (self._dead or self._closed)
                ):
                    await self._emit_locked(Event("title", {"title": title}, turn_id=turn_id))
                return

    async def answer(self, request_id: str, answer: dict[str, Any]) -> None:
        self._check_alive()
        fut = self._pending_permissions.get(request_id)
        if fut is None or fut.done():
            raise AdapterError(f"Permission request {request_id!r} is not open.")
        fut.set_result(dict(answer))

    async def interrupt(self) -> None:
        self._check_alive()
        open_ids = list(self._pending_permissions)
        self._cancel_pending_permissions(reply_cancelled=True)
        tasks = [
            t for rid in open_ids
            if (t := self._permission_tasks.pop(rid, None)) is not None and not t.done()
        ]
        if tasks:
            await asyncio.wait(tasks, timeout=_REPLY_FLUSH_TIMEOUT)
        try:
            await self._client.notify("session/cancel", {"sessionId": self.harness_session_id})
        except AcpError as exc:
            raise AdapterError(str(exc)) from exc

    async def set_option(self, name: str, value: str) -> None:
        self._check_alive()
        if name not in _OPTION_APPLY_ORDER:
            raise AdapterError(f"Unknown opencode option: {name!r}")
        if name == "mode" and self._restricted:
            # opencode applies an agent's rules after the top-level ones, so another agent
            # could restore a tool the blueprint denied. Refuse before anything is sent.
            reason = mode_refusal(self._resolved, value)
            if reason is not None:
                await self._emit_locked(
                    Event("error", {"message": reason}, turn_id=self._current_turn_id)
                )
                raise AdapterError(reason)

        async def _on_set_reply(res: dict[str, Any]) -> None:
            opts = self._record_options(res)
            if opts:
                await self._emit_locked(
                    Event("options", {"options": opts}, turn_id=self._current_turn_id)
                )

        try:
            await self._client.call(
                "session/set_config_option",
                {"sessionId": self.harness_session_id, "configId": name, "value": value},
                on_reply=_on_set_reply,
            )
        except AcpError as exc:
            raise AdapterError(str(exc)) from exc

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._dead = True
        self._cancel_pending_permissions()
        for task in list(self._prompt_tasks):
            task.cancel()
        await self._client.close()


class OpencodeAdapter:
    name: str = "opencode"

    def __init__(
        self,
        argv: list[str],
        *,
        data_dir: Path | None = None,
        config_reader: ConfigReader | None = None,
        agent_reader: ConfigReader | None = None,
    ) -> None:
        self._argv = list(argv)
        self._data_dir = Path(data_dir) if data_dir is not None else None
        self._config_reader = config_reader
        self._agent_reader = agent_reader

    def capabilities(self) -> Capabilities:
        return Capabilities(images=True, triage=True, deny_note=False, app_rules=False, helper_kinds=frozenset(HELPER_RULES))

    async def list_sessions(self, folder: Path) -> list[SessionInfo]:
        return []

    async def _read_config(self, folder: Path, env: Mapping[str, str]) -> dict[str, Any]:
        if self._config_reader is not None:
            return await self._config_reader(folder, env)
        return await read_resolved_config(debug_config_argv(self._argv[0]), folder, env)

    async def _read_agent(self, folder: Path, env: Mapping[str, str], mode: str) -> dict[str, Any]:
        if self._agent_reader is not None:
            return await self._agent_reader(folder, env)
        return await read_resolved_config(debug_agent_argv(self._argv[0], mode), folder, env, what="agent")

    async def _launch_env(
        self, folder: Path, options: dict[str, str]
    ) -> tuple[dict[str, str], dict[str, Any], bool, str | None]:
        env = dict(os.environ)
        helper = options.get("helper")
        if helper:
            if helper not in HELPER_RULES:
                raise AdapterError(f"opencode has no helper of the kind {helper!r}")
            plugins = await asyncio.to_thread(helper_plugins, folder)
            if plugins:
                raise AdapterError(f"opencode would run plugins in a helper too, so Bridge did not start one: {', '.join(map(str, plugins))}")
            env |= HELPER_ENV
        try:
            no_search = asyncio.create_task(env_in_reach(folder)) if helper in ("folder", "work") else None  # beside opencode's own start
            resolved = await self._read_config(folder, dict(env))
            instructions_path: Path | None = None
            append_prompt = options.get("append_system_prompt")
            if append_prompt:
                if self._data_dir is None:
                    raise AdapterError("blueprint instructions need Bridge's data folder")
                try:
                    instructions_path = write_instructions_file(self._data_dir, str(append_prompt))
                except OSError as exc:
                    raise AdapterError(
                        f"could not write blueprint instructions: {exc.strerror or exc}"
                    ) from exc
            inherited = os.environ.get("OPENCODE_CONFIG_CONTENT")
            permission_set = "OPENCODE_PERMISSION" in os.environ
            if helper:
                launch = build_helper_config(
                    resolved,
                    helper,
                    search=no_search is not None and not await no_search,
                    instructions_path=instructions_path,
                    inherited=inherited,
                    opencode_permission_set=permission_set,
                )
            else:
                launch = build_launch_config(
                    resolved,
                    mode=options.get("mode") or None,
                    instructions_path=instructions_path,
                    tools=_split_tools(options.get("tools")),
                    inherited=inherited,
                    opencode_permission_set=permission_set,
                )
            env["OPENCODE_CONFIG_CONTENT"] = json.dumps(launch.content, separators=(",", ":"))
            mode = helper_mode(helper) if helper else ""
            problem = helper_agent_problem(await self._read_agent(folder, dict(env), mode), helper, launch.content["agent"][mode]["permission"]) if helper else None
        except ConfigError as exc:
            raise AdapterError(str(exc)) from exc
        if problem:
            raise AdapterError(f"opencode cannot be held to a helper's limits here: {problem}")
        for note in launch.notes:
            _log_note(folder, note)
        return env, resolved, launch.restricted, launch.open_mode

    async def open(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
        *, tool_server: ToolServer | None = None,
    ) -> OpencodeAdapterSession:
        folder = Path(folder)
        env, resolved, restricted, open_mode = await self._launch_env(folder, options)
        apply = {key: options.get(key) for key in _OPTION_APPLY_ORDER}
        if open_mode:
            # Restricted session with no mode: run the agent the blueprint check passed.
            apply["mode"] = open_mode

        state = OpencodeMapState()
        tracker = CostTracker(baseline=0.0 if resume_id is None else None)
        session_holder: list[OpencodeAdapterSession] = []

        async def _dispatch_notify(method: str, params: dict[str, Any]) -> None:
            if session_holder:
                await session_holder[0]._on_notification(method, params)

        async def _dispatch_request(method: str, params: dict[str, Any]) -> dict[str, Any]:
            if session_holder:
                return await session_holder[0]._on_request(method, params)
            raise AcpError(f"Unsupported method before open: {method}", code=_METHOD_NOT_FOUND)

        async def _dispatch_malformed(line: str) -> None:
            if session_holder:
                await session_holder[0]._on_malformed(line)

        # A command that a worker leaves running in the background would outlive opencode.
        kind = HeldClient if options.get("helper") == "work" else AcpClient
        client = kind(self._argv, folder, _dispatch_notify, _dispatch_request, _dispatch_malformed, env=env)
        session = OpencodeAdapterSession(
            client=client,
            emit=emit,
            state=state,
            tracker=tracker,
            folder=folder,
            resolved=resolved,
            restricted=restricted,
            works=options.get("helper") == "work",
        )
        session_holder.append(session)
        client.on_exit = session._on_exit

        async def _on_session_reply(res: dict[str, Any]) -> None:
            session._replayed = False
            session._record_options(res)

        try:
            await client.start()
            init_res = await client.call(
                "initialize",
                {
                    "protocolVersion": 1,
                    "clientCapabilities": {
                        "fs": {"readTextFile": False, "writeTextFile": False},
                        "terminal": False,
                    },
                    "clientInfo": {"name": "bridge", "version": "0.1.0"},
                },
            )
            if isinstance(init_res.get("agentInfo"), dict):
                session.agent_info = dict(init_res["agentInfo"])

            if resume_id is None:
                res = await client.call(
                    "session/new",
                    {"cwd": str(folder), "mcpServers": [tool_server.acp()] if tool_server else []},
                    on_reply=_on_session_reply,
                )
                sid = res.get("sessionId")
                if not isinstance(sid, str) or not sid:
                    raise AdapterError("opencode session/new did not return a sessionId.")
                session.harness_session_id = sid
            else:
                params = {"sessionId": resume_id, "cwd": str(folder), "mcpServers": [tool_server.acp()] if tool_server else []}
                agent_caps = init_res.get("agentCapabilities")
                session_caps = (
                    agent_caps.get("sessionCapabilities") if isinstance(agent_caps, dict) else None
                )
                can_resume = isinstance(session_caps, dict) and "resume" in session_caps
                use_load = not can_resume
                if can_resume:
                    try:
                        await client.call(
                            "session/resume", params, on_reply=_on_session_reply
                        )
                    except AcpError as exc:
                        if exc.code != _METHOD_NOT_FOUND:
                            raise
                        use_load = True
                if use_load:
                    session._replayed = True
                    await client.call("session/load", params, on_reply=_on_session_reply)
                session.harness_session_id = resume_id

            # Only Bridge's picker options are forwarded; never append_system_prompt or tools.
            for key in _OPTION_APPLY_ORDER:
                value = apply[key]
                if not value:
                    continue

                async def _on_set_reply(res: dict[str, Any]) -> None:
                    session._record_options(res)

                try:
                    await client.call(
                        "session/set_config_option",
                        {
                            "sessionId": session.harness_session_id,
                            "configId": key,
                            "value": str(value),
                        },
                        on_reply=_on_set_reply,
                    )
                except AcpError as exc:
                    raise AdapterError(f"opencode refused {key} {str(value)!r}: {exc}") from exc

            await session._emit_locked(
                Event("options", {"options": list(state.latest_options)})
            )
            if not session._emitted_live_commands:
                commands = list(state.latest_commands) or [dict(COMPACT_COMMAND)]
                await session._emit_locked(Event("commands", {"commands": commands}))
        except Exception as exc:
            await session.close()
            if isinstance(exc, AdapterError):
                raise
            raise AdapterError(str(exc)) from exc

        return session

    async def probe_options(self, folder: Path) -> list[dict[str, Any]]:
        """Picker options for a folder with per-model effort choices (spec: the probe).

        Opens a throwaway session, keeps the values session/new reported, then cycles the
        model locally (no model calls) to learn each model's effort choices.
        """

        async def _discard(event: Event) -> None:
            return None

        session = await self.open(Path(folder), {}, None, _discard)
        try:
            options = [dict(o) for o in session._state.latest_options]
            model_opt = next((o for o in options if o["name"] == "model"), None)
            effort_opt = next((o for o in options if o["name"] == "effort"), None)
            if model_opt is None or effort_opt is None:
                return options
            by_model: dict[str, list[dict[str, str]]] = {}
            for choice in model_opt["choices"]:
                model = choice["value"]
                try:
                    res = await session._client.call(
                        "session/set_config_option",
                        {
                            "sessionId": session.harness_session_id,
                            "configId": "model",
                            "value": model,
                        },
                    )
                except AcpError as exc:
                    raise AdapterError(f"opencode refused model {model!r}: {exc}") from exc
                cycled = next(
                    (
                        o for o in options_from_config_options(res.get("configOptions") or [])
                        if o["name"] == "effort"
                    ),
                    None,
                )
                if cycled is not None:
                    by_model[model] = cycled["choices"]
            effort_opt["choices_by_model"] = by_model
            return options
        finally:
            await session.close()
