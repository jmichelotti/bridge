"""Antigravity (agy) harness adapter speaking ACP over stdio."""
from __future__ import annotations

import asyncio
import shutil
import uuid
from pathlib import Path
from typing import Any

from bridge.adapter import AdapterError, Capabilities, Emit, SessionInfo, ToolServer
from bridge.adapters.acp import AcpClient, AcpError
from bridge.adapters.agy_map import (
    OPTION_TO_ACP,
    AgyMapState,
    blocks_to_acp_prompt,
    map_update,
    normalise_tool,
    options_from_session,
    usage_from_prompt_result,
)
from bridge.events import Event

_OPTION_APPLY_ORDER = ("model", "effort", "mode")


def _normalise_agy_mode(mode: str) -> str:
    if mode == "acceptEdits":
        return "accept-edits"
    if mode == "native-auto":
        return "auto"
    if mode == "auto":
        return "default"
    return mode


def _first_text(blocks: list[dict[str, Any]]) -> str:
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            return str(block.get("text") or "")
    return ""


def _clear_kind_for_prompt(text: str) -> str | None:
    stripped = text.lstrip()
    if stripped == "/compact" or stripped.startswith(("/compact ", "/compact\n", "/compact\t")):
        return "compact"
    if stripped == "/clear" or stripped.startswith(("/clear ", "/clear\n", "/clear\t")):
        return "clear"
    return None


class AgyAdapterSession:
    def __init__(
        self,
        *,
        client: AcpClient,
        emit: Emit,
        state: AgyMapState,
    ) -> None:
        self._client = client
        self._emit = emit
        self._state = state
        self.harness_session_id: str = ""
        self.agent_info: dict[str, Any] = {}
        self.loaded_options: dict[str, str] | None = None
        self.load_result: dict[str, Any] | None = None

        self._emit_lock = asyncio.Lock()
        self._pending_permissions: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._prompt_tasks: set[asyncio.Task[None]] = set()
        self._current_turn_id: str | None = None
        self._emitted_live_commands = False
        self._dead = False
        self._closed = False

    def _check_alive(self) -> None:
        if self._dead or self._closed:
            raise AdapterError("agy session is no longer running.")

    async def _emit_locked(self, event: Event) -> None:
        if event.kind == "commands" and not event.replayed:
            self._emitted_live_commands = True
        async with self._emit_lock:
            await self._emit(event)

    def _record_options_from_result(self, result: dict[str, Any]) -> list[dict[str, Any]]:
        opts = options_from_session(
            result, effort_choices_by_model=self._state.effort_choices_by_model
        )
        if opts:
            self._state.latest_options = opts
            for item in opts:
                if item["name"] == "model" and item["value"]:
                    self._state.current_model = item["value"]
                elif item["name"] == "effort" and isinstance(
                    item.get("choices_by_model"), dict
                ):
                    self._state.effort_choices_by_model = dict(
                        item["choices_by_model"]
                    )
        return opts

    async def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if method == "session/update":
            update = params.get("update")
            if isinstance(update, dict):
                events = map_update(update, self._current_turn_id, self._state)
                for ev in events:
                    await self._emit_locked(ev)
                return
            await self._emit_locked(
                Event(
                    "error",
                    {
                        "message": "Malformed session/update notification",
                        "raw": {"method": method, "params": params},
                    },
                    turn_id=self._current_turn_id,
                    replayed=self._state.replayed,
                )
            )
            return

        await self._emit_locked(
            Event(
                "error",
                {
                    "message": f"Unknown ACP notification method: {method!r}",
                    "raw": {"method": method, "params": params},
                },
                turn_id=self._current_turn_id,
                replayed=self._state.replayed,
            )
        )

    async def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method != "session/request_permission":
            await self._emit_locked(
                Event(
                    "error",
                    {
                        "message": f"Unknown ACP request method: {method!r}",
                        "raw": {"method": method, "params": params},
                    },
                    turn_id=self._current_turn_id,
                )
            )
            raise AcpError(f"Unsupported method: {method}", code=-32601)

        tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
        name = str(tool_call.get("name") or "")
        raw_args = (
            tool_call.get("args")
            if isinstance(tool_call.get("args"), dict)
            else (
                tool_call.get("rawInput")
                if isinstance(tool_call.get("rawInput"), dict)
                else {}
            )
        )
        tool, outside_sandbox = normalise_tool(name, raw_args)
        options = params.get("options") if isinstance(params.get("options"), list) else []

        raw_call_id = str(tool_call.get("toolCallId") or "")
        if raw_call_id and raw_call_id not in self._pending_permissions:
            req_id = raw_call_id
        else:
            req_id = f"perm-{uuid.uuid4().hex[:10]}"

        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending_permissions[req_id] = fut

        await self._emit_locked(
            Event(
                "request_opened",
                {
                    "request_id": req_id,
                    "kind": "permission",
                    "answer_by": "request",
                    "tool": tool,
                    "outside_sandbox": outside_sandbox,
                },
                turn_id=self._current_turn_id,
            )
        )

        try:
            ans = await fut
        finally:
            self._pending_permissions.pop(req_id, None)

        if ans.get("cancelled"):
            return {"outcome": {"outcome": "cancelled"}}

        allow = bool(ans.get("allow"))
        wanted_kind = "allow_once" if allow else "reject_once"
        picked = next(
            (
                opt
                for opt in options
                if isinstance(opt, dict)
                and opt.get("kind") == wanted_kind
                and opt.get("optionId") is not None
            ),
            None,
        )
        if picked is not None:
            return {
                "outcome": {
                    "outcome": "selected",
                    "optionId": picked["optionId"],
                }
            }
        return {"outcome": {"outcome": "cancelled"}}

    async def _on_malformed(self, line: str) -> None:
        await self._emit_locked(
            Event(
                "error",
                {"message": "Malformed ACP message", "raw": line},
                turn_id=self._current_turn_id,
                replayed=self._state.replayed,
            )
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
        await self._emit_locked(
            Event(
                "error",
                {"message": f"agy process exited unexpectedly (code {returncode})"},
                turn_id=turn_id,
            )
        )
        await self._emit_locked(
            Event("turn_done", {"ended": "failed"}, turn_id=turn_id)
        )

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        self._check_alive()
        prompt = blocks_to_acp_prompt(blocks)
        clear_how = _clear_kind_for_prompt(_first_text(blocks))
        self._current_turn_id = turn_id

        async def _on_prompt_reply(res: dict[str, Any]) -> None:
            model = self._state.current_model
            await self._emit_locked(
                Event(
                    "usage",
                    usage_from_prompt_result(res, model),
                    turn_id=turn_id,
                )
            )
            stop_reason = res.get("stopReason")
            if stop_reason == "end_turn":
                if clear_how is not None:
                    await self._emit_locked(
                        Event(
                            "history_cleared",
                            {"how": clear_how},
                            turn_id=turn_id,
                        )
                    )
                if self._current_turn_id == turn_id:
                    self._current_turn_id = None
                await self._emit_locked(
                    Event("turn_done", {"ended": "normal"}, turn_id=turn_id)
                )
            elif stop_reason == "cancelled":
                self._cancel_pending_permissions()
                if self._current_turn_id == turn_id:
                    self._current_turn_id = None
                await self._emit_locked(
                    Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id)
                )
            else:
                self._cancel_pending_permissions()
                await self._emit_locked(
                    Event(
                        "error",
                        {
                            "message": f"Unexpected ACP stopReason: {stop_reason!r}",
                            "raw": res,
                        },
                        turn_id=turn_id,
                    )
                )
                if self._current_turn_id == turn_id:
                    self._current_turn_id = None
                await self._emit_locked(
                    Event("turn_done", {"ended": "failed"}, turn_id=turn_id)
                )

        try:
            _, fut = await self._client._send_call(
                "session/prompt",
                {"sessionId": self.harness_session_id, "prompt": prompt},
                on_reply=_on_prompt_reply,
            )
        except AcpError as exc:
            if self._current_turn_id == turn_id:
                self._current_turn_id = None
            raise AdapterError(str(exc)) from exc

        task = asyncio.create_task(self._watch_prompt(fut, turn_id))
        self._prompt_tasks.add(task)
        task.add_done_callback(self._prompt_tasks.discard)

    async def _watch_prompt(
        self, fut: asyncio.Future[dict[str, Any]], turn_id: str
    ) -> None:
        try:
            await fut
        except asyncio.CancelledError:
            return
        except AcpError as exc:
            if self._dead or self._closed:
                return
            self._cancel_pending_permissions()
            if self._current_turn_id == turn_id:
                self._current_turn_id = None
                await self._emit_locked(
                    Event("error", {"message": str(exc)}, turn_id=turn_id)
                )
                await self._emit_locked(
                    Event("turn_done", {"ended": "failed"}, turn_id=turn_id)
                )
        except Exception as exc:
            if self._dead or self._closed:
                return
            self._cancel_pending_permissions()
            if self._current_turn_id == turn_id:
                self._current_turn_id = None
                await self._emit_locked(
                    Event("error", {"message": str(exc)}, turn_id=turn_id)
                )
                await self._emit_locked(
                    Event("turn_done", {"ended": "failed"}, turn_id=turn_id)
                )

    async def answer(self, request_id: str, answer: dict[str, Any]) -> None:
        self._check_alive()
        fut = self._pending_permissions.get(request_id)
        if fut is None or fut.done():
            raise AdapterError(f"Permission request {request_id!r} is not open.")
        fut.set_result(dict(answer))

    async def interrupt(self) -> None:
        self._check_alive()
        self._cancel_pending_permissions(reply_cancelled=True)
        try:
            await self._client.notify(
                "session/cancel", {"sessionId": self.harness_session_id}
            )
        except AcpError as exc:
            raise AdapterError(str(exc)) from exc

    async def set_option(self, name: str, value: str) -> None:
        self._check_alive()
        acp_id = OPTION_TO_ACP.get(name)
        if acp_id is None:
            raise AdapterError(f"Unknown agy option: {name!r}")
        send_value = _normalise_agy_mode(value) if name == "mode" else value

        async def _on_set_reply(res: dict[str, Any]) -> None:
            opts = self._record_options_from_result(res)
            if opts:
                await self._emit_locked(
                    Event("options", {"options": opts}, turn_id=self._current_turn_id)
                )

        try:
            await self._client.call(
                "session/set_config_option",
                {
                    "sessionId": self.harness_session_id,
                    "configId": acp_id,
                    "value": send_value,
                },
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


class AgyAdapter:
    name: str = "agy"

    def __init__(self, argv: list[str] | None = None) -> None:
        self._argv = list(argv) if argv is not None else None

    def capabilities(self) -> Capabilities:
        return Capabilities(images=True, triage=True, deny_note=False, app_rules=True)

    async def list_sessions(self, folder: Path) -> list[SessionInfo]:
        return []

    def options_signature(self) -> str | None:
        """Refresh cached models and modes after the CLI is replaced."""
        try:
            path = Path(self._resolve_argv()[0])
            stat = path.stat()
        except (AdapterError, OSError):
            return None
        return f"{path}|{stat.st_size}|{stat.st_mtime_ns}"

    def _resolve_argv(self) -> list[str]:
        if self._argv is not None:
            return list(self._argv)
        exe = shutil.which("agy")
        if not exe:
            raise AdapterError("agy executable not found on PATH.")
        return [exe, "acp"]

    async def open(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
        *, tool_server: ToolServer | None = None,
    ) -> AgyAdapterSession:
        argv = self._resolve_argv()
        state = AgyMapState()
        session_holder: list[AgyAdapterSession] = []

        async def _dispatch_notify(method: str, params: dict[str, Any]) -> None:
            if session_holder:
                await session_holder[0]._on_notification(method, params)

        async def _dispatch_request(
            method: str, params: dict[str, Any]
        ) -> dict[str, Any]:
            if session_holder:
                return await session_holder[0]._on_request(method, params)
            raise AcpError(f"Unsupported method before open: {method}", code=-32601)

        async def _dispatch_malformed(line: str) -> None:
            if session_holder:
                await session_holder[0]._on_malformed(line)

        client = AcpClient(
            argv,
            Path(folder),
            _dispatch_notify,
            _dispatch_request,
            _dispatch_malformed,
        )
        session = AgyAdapterSession(client=client, emit=emit, state=state)
        session_holder.append(session)
        client.on_exit = session._on_exit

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
                async def _on_new_reply(res: dict[str, Any]) -> None:
                    session._record_options_from_result(res)

                new_params: dict[str, Any] = {"cwd": str(folder), "mcpServers": [tool_server.acp()] if tool_server else []}
                append_prompt = options.get("append_system_prompt")
                if append_prompt:
                    new_params["_meta"] = {
                        "antigravity": {
                            "systemPrompt": {"append": str(append_prompt)}
                        }
                    }

                res = await client.call(
                    "session/new",
                    new_params,
                    on_reply=_on_new_reply,
                )
                sid = res.get("sessionId")
                if not isinstance(sid, str) or not sid:
                    raise AdapterError("agy session/new did not return a sessionId.")
                session.harness_session_id = sid
            else:
                state.replayed = True

                async def _on_load_reply(res: dict[str, Any]) -> None:
                    state.replayed = False
                    session._record_options_from_result(res)

                # Spike 2 verified: agy persists session/new's systemPrompt.append and
                # appends a duplicate copy if _meta is sent again on session/load.
                res = await client.call(
                    "session/load",
                    {
                        "sessionId": resume_id,
                        "cwd": str(folder),
                        "mcpServers": [tool_server.acp()] if tool_server else [],
                    },
                    on_reply=_on_load_reply,
                )
                session.harness_session_id = str(res.get("sessionId") or resume_id)
                session.load_result = dict(res)
                session.loaded_options = {
                    o["name"]: o["value"] for o in state.latest_options
                }

            # A new chat for which no mode was chosen begins in agy's own auto mode, where this account has it (ON-064).
            offered = [c["value"] for o in state.latest_options if o["name"] == "mode" for c in o["choices"]]
            if resume_id is None and not options.get("mode") and "native-auto" in offered:
                options = {**options, "mode": "native-auto"}

            # Strictly filter to ACP config keys; never forward append_system_prompt or tools.
            ordered_keys = [
                k for k in _OPTION_APPLY_ORDER if k in options and options[k]
            ]
            for key in ordered_keys:
                acp_id = OPTION_TO_ACP[key]
                raw_val = str(options[key])
                send_val = _normalise_agy_mode(raw_val) if key == "mode" else raw_val

                async def _on_set_reply(res: dict[str, Any]) -> None:
                    session._record_options_from_result(res)

                await client.call(
                    "session/set_config_option",
                    {
                        "sessionId": session.harness_session_id,
                        "configId": acp_id,
                        "value": send_val,
                    },
                    on_reply=_on_set_reply,
                )

            await session._emit_locked(
                Event("options", {"options": list(state.latest_options)})
            )
            if not session._emitted_live_commands:
                await session._emit_locked(
                    Event("commands", {"commands": list(state.latest_commands)})
                )
        except Exception as exc:
            await session.close()
            if isinstance(exc, AdapterError):
                raise
            raise AdapterError(str(exc)) from exc

        return session
