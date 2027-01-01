"""Codex harness adapter: one ``codex app-server`` process per session (ON-036).

Codex reports back on one ordered stream that ``AcpClient`` reads one message at a time, and Bridge
sends a queued message from inside that loop. So nothing called from there may wait for Codex:
``send`` only starts a task.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bridge import system
from bridge.adapter import AdapterError, Capabilities, Emit, SessionInfo, ToolServer
from bridge.adapters.acp import AcpClient, AcpError
from bridge.adapters.codex_map import (
    CodexMapState,
    close_open_tools,
    finish_agent,
    finish_checklists,
    is_plain_command,
    map_notification,
    refuse_reply,
    request_event,
    request_reply,
)
from bridge.adapters.codex_options import (
    MODES,
    ToolLimits,
    blocks_to_input,
    model_efforts,
    normalise_mode,
    picker_options,
    settings_match,
    settings_params,
    skill_commands,
    tool_limits,
    visible_models,
    writes,
)
from bridge.events import Event

logger = logging.getLogger(__name__)

SETUP_TIMEOUT = 30.0
SANDBOX_TIMEOUT = 15.0
SETTINGS_TIMEOUT = 5.0
START_TIMEOUT = 60.0
INTERRUPT_TIMEOUT = 10.0
CLOSE_TIMEOUT = 3.0

_RPC_ID = "_bridge_rpc_id"
_METHOD_NOT_FOUND = -32601
_NOTHING_SAVED = "no rollout found"
_APPROVED = "Approved."  # what the page sends for the plan card's Approve button
_TITLE_LIMIT = 60
_NO_SANDBOX = (
    "Codex's Windows sandbox is not set up, so Bridge will not let Codex write. Run codex once in a "
    "terminal and set the sandbox up, or choose the Read-only or Plan mode."
)
# What a sandbox that lets Codex write must be able to do, asked for without a model turn.
_TRY_IT = {
    "command": ["true"],
    "sandboxPolicy": {"type": "workspaceWrite", "writableRoots": [], "networkAccess": False, "excludeTmpdirEnvVar": True, "excludeSlashTmp": True},
    "timeoutMs": 10000,
}


class _Unconfirmed(AdapterError):
    """Codex may or may not have applied a settings change, so the mode in force is unknown."""


class CodexClient(AcpClient):
    """``AcpClient`` that also tells the session a request's id and ends codex's whole process tree."""

    async def _handle_request(self, req_id: Any, method: str, params: dict[str, Any]) -> None:
        await super()._handle_request(req_id, method, {**params, _RPC_ID: req_id})

    async def close(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None and not self._closing:
            # codex stops its MCP servers and leaves on end of input; killing it would orphan them.
            if proc.stdin is not None and not proc.stdin.is_closing():
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), CLOSE_TIMEOUT)
            except TimeoutError:
                await system.kill_tree(proc.pid)
        await super().close()


@dataclass
class _Turn:
    bridge_id: str
    # Codex's ids for it. A review starts under one id and completes under another.
    ids: list[str] = field(default_factory=list)
    named: asyncio.Event = field(default_factory=asyncio.Event)
    main_done: bool = False
    interrupted: bool = False

    def add_id(self, codex_id: Any) -> None:
        if codex_id and str(codex_id) not in self.ids:
            self.ids.append(str(codex_id))
        if self.ids:
            self.named.set()


@dataclass
class _Question:
    """A question Codex asked in passing, answered by steering the turn that asked it."""

    thread: str
    codex_turn: str
    event: Event


@dataclass
class _Request:
    rpc_id: Any
    answer: asyncio.Future[dict[str, Any]]


async def _start_server(client: CodexClient) -> None:
    await client.start()
    await client.call(
        "initialize",
        {
            "clientInfo": {"name": "bridge", "title": "Bridge", "version": "0.1.0"},
            "capabilities": {"experimentalApi": True},
        },
        timeout=SETUP_TIMEOUT,
    )
    await client.notify("initialized", {})


async def _why_not_write(client: CodexClient, folder: Path) -> str | None:
    """None when Codex's sandbox works here, so that Codex may write; else what the operator reads."""
    if system.NAME == "windows":
        readiness = await client.call("windowsSandbox/readiness", {}, timeout=SETUP_TIMEOUT)
        return None if readiness.get("status") == "ready" else _NO_SANDBOX
    # On Linux Codex does not say whether its sandbox works. It shows, when a command runs in one.
    try:
        done = await client.call("command/exec", {**_TRY_IT, "cwd": str(folder)}, timeout=SANDBOX_TIMEOUT)
    except AcpError as exc:
        said = str(exc)
    else:
        if done.get("exitCode") == 0:
            return None
        lines = f"{done.get('stderr') or ''}\n{done.get('stdout') or ''}".strip().splitlines()
        said = lines[0].strip() if lines else f"it ended with code {done.get('exitCode')}"
    return f"Codex's sandbox does not work here, so Bridge will not let Codex write: {said}. Choose the Read-only or Plan mode."


async def _read_config(client: CodexClient, folder: Path) -> dict[str, Any]:
    reply = await client.call("config/read", {"cwd": str(folder)}, timeout=SETUP_TIMEOUT)
    config = reply.get("config")
    return config if isinstance(config, dict) else {}


async def _read_models(client: CodexClient) -> list[dict[str, Any]]:
    models: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        params = {"cursor": cursor} if cursor else {}
        reply = await client.call("model/list", params, timeout=SETUP_TIMEOUT)
        models.extend(m for m in reply.get("data") or [] if isinstance(m, dict))
        cursor = reply.get("nextCursor")
        if not cursor:
            break
    models = visible_models(models)
    if not models:
        raise AdapterError("Codex listed no models. Check that codex is signed in.")
    return models


def _find_model(models: list[dict[str, Any]], name: str) -> dict[str, Any]:
    entry = next((m for m in models if m["model"] == name), None)
    if entry is None:
        names = ", ".join(str(m["model"]) for m in models)
        raise AdapterError(f"Codex has no model {name!r}. Choose one of: {names}.")
    return entry


def _choose(
    models: list[dict[str, Any]], config: dict[str, Any], model: str | None, effort: str | None
) -> tuple[str, str | None]:
    """The model and effort to use: what was asked for, else Codex's own configured defaults."""
    if model:
        entry = _find_model(models, model)
    else:
        configured = next((m for m in models if m["model"] == config.get("model")), None)
        entry = configured or next((m for m in models if m.get("isDefault")), models[0])
    efforts = model_efforts(entry)
    if effort and effort not in efforts:
        raise AdapterError(
            f"{entry['model']} has no effort {effort!r}. Choose one of: {', '.join(efforts)}."
        )
    if not effort:
        configured_effort = config.get("model_reasoning_effort")
        effort = configured_effort if configured_effort in efforts else entry.get("defaultReasoningEffort")
    return str(entry["model"]), effort or None


def _first_text(blocks: list[dict[str, Any]]) -> str:
    return next((str(b.get("text") or "") for b in blocks if b.get("type") == "text"), "")


def _command(text: str, name: str) -> str | None:
    """What follows ``/name``, or None when the text is not that command."""
    head, _, rest = text.strip().partition(" ")
    return rest.strip() if head == f"/{name}" else None


class CodexAdapterSession:
    def __init__(self, folder: Path, emit: Emit) -> None:
        self.harness_session_id = ""
        self._folder = folder
        self._emit = emit
        self._emit_lock = asyncio.Lock()
        self._client: CodexClient | None = None
        self._state = CodexMapState(thread_id="", folder=str(folder))
        self._tasks: set[asyncio.Task[None]] = set()

        self._models: list[dict[str, Any]] = []
        self._skills: dict[str, str] = {}
        self._limits: ToolLimits | None = None
        self._why_not_write: str | None = _NO_SANDBOX  # until it is known
        self._mode = "default"
        self._before_plan = "default"
        self._model = ""
        self._effort: str | None = None
        self._plan: dict[str, Any] | None = None
        self._titled = False

        # The settings codex last reported in force. Changes take turns, and no turn starts meanwhile.
        self._settings: dict[str, Any] = {}
        self._settings_changed = asyncio.Event()
        self._change_lock = asyncio.Lock()

        self._turn: _Turn | None = None
        self._children: dict[str, str] = {}  # running subagent thread -> its turn
        self._requests: dict[str, _Request] = {}
        self._questions: dict[str, _Question] = {}
        self._withdrawn: set[Any] = set()
        self._ready = False
        self._early = False
        self._dead = False
        self._closed = False

    # ---- opening ----

    async def open(self, argv: list[str], options: dict[str, str], resume_id: str | None, tool_server: ToolServer | None = None) -> None:
        mode = self._parse_mode(options.get("mode"))
        client = CodexClient(
            argv, self._folder, self._on_notification, self._on_request, self._on_malformed
        )
        client.on_exit = self._on_exit
        self._client = client
        await _start_server(client)
        config, self._models, self._why_not_write = await asyncio.gather(
            _read_config(client, self._folder),
            _read_models(client),
            _why_not_write(client, self._folder),
        )

        tools = [t.strip() for t in (options.get("tools") or "").split(",") if t.strip()]
        if tools:
            servers = config.get("mcp_servers")
            try:
                self._limits = tool_limits(tools, list(servers) if isinstance(servers, dict) else [])
            except ValueError as exc:
                raise AdapterError(str(exc)) from exc
            if self._limits.read_only:
                self._before_plan = "read-only"
                if writes(mode):
                    mode = "read-only"
        if writes(mode) and self._why_not_write:
            raise AdapterError(self._why_not_write)
        self._model, self._effort = _choose(
            self._models, config, options.get("model"), options.get("effort")
        )

        found = await self._open_thread(options.get("append_system_prompt"), resume_id, tool_server)
        self._titled = resume_id is not None and found
        if resume_id is not None and self._before_plan == "default":
            self._before_plan = "ask"  # it may have been stricter than Default, and is not known any more
        # Codex reports only settings that change. Going through another read-only mode first means the
        # wanted one is always a change, so its confirmation always comes.
        other = "read-only" if mode == "plan" else "plan"
        await client.call(
            "thread/settings/update",
            settings_params(self.harness_session_id, other, self._model, self._effort),
            timeout=SETTINGS_TIMEOUT,
        )
        await self._apply(mode, self._model, self._effort)
        if self._early:
            raise AdapterError("Codex started working before Bridge had set its mode, so Bridge stopped it.")
        self._ready = True

        commands = await self._read_commands()
        await self._emit_options()
        await self._send_event(Event("commands", {"commands": commands}))
        if not found:
            text = "This session's earlier Codex conversation was not found, so a new one was started."
            await self._send_event(Event("error", {"message": text}))

    async def _open_thread(self, instructions: str | None, resume_id: str | None, tool_server: ToolServer | None) -> bool:
        """Start or resume, always read-only. False when there was nothing saved to resume."""
        assert self._client is not None
        params: dict[str, Any] = {
            "cwd": str(self._folder),
            "model": self._model,
            "sandbox": "read-only",
            "approvalPolicy": "on-request",
            "approvalsReviewer": "user",
        }
        if self._limits is not None:
            params["config"] = self._limits.config
        elif tool_server:
            params["config"] = {"mcp_servers.bridge": {"url": tool_server.url, "http_headers": tool_server.headers()}}

        async def opened(reply: dict[str, Any]) -> None:
            thread = reply.get("thread")
            self.harness_session_id = str(thread.get("id") or "") if isinstance(thread, dict) else ""
            self._state.thread_id = self.harness_session_id

        found = True
        reply: dict[str, Any] | None = None
        if resume_id is not None:
            try:
                reply = await self._client.call(
                    "thread/resume",
                    {**params, "threadId": resume_id, "excludeTurns": True},
                    timeout=SETUP_TIMEOUT,
                    on_reply=opened,
                )
            except AcpError as exc:
                if _NOTHING_SAVED not in str(exc):
                    raise
                found = False
        if reply is None:
            if instructions:
                params["developerInstructions"] = instructions
            reply = await self._client.call(
                "thread/start", params, timeout=SETUP_TIMEOUT, on_reply=opened
            )
        if not self.harness_session_id:
            raise AdapterError("Codex did not say which session it opened.")
        sandbox = reply.get("sandbox") if isinstance(reply.get("sandbox"), dict) else {}
        got = (sandbox.get("type"), reply.get("approvalPolicy"), reply.get("approvalsReviewer"))
        if got != ("readOnly", "on-request", "user"):
            raise AdapterError(f"Codex did not open the session read-only as asked ({got}), so Bridge stopped it.")
        return found

    async def _read_commands(self) -> list[dict[str, str]]:
        assert self._client is not None
        if self._limits is not None and not self._limits.skills:
            return skill_commands([])
        try:
            reply = await self._client.call(
                "skills/list", {"cwds": [str(self._folder)]}, timeout=SETUP_TIMEOUT
            )
        except AcpError as exc:  # a session without its skill list still works
            logger.warning("Could not list Codex skills: %s", exc)
            return skill_commands([])
        skills = [
            s
            for entry in reply.get("data") or []
            for s in entry.get("skills") or []
            if isinstance(s, dict) and s.get("name") and s.get("path") and s.get("enabled") is not False
            and (self._limits is None or not s.get("pluginId"))  # plugins are off when tools are limited
        ]
        self._skills = {str(s["name"]): str(s["path"]) for s in skills}
        return skill_commands(skills)

    # ---- settings ----

    def _parse_mode(self, name: str | None) -> str:
        try:
            return normalise_mode(name)
        except ValueError as exc:
            raise AdapterError(str(exc)) from exc

    async def _apply(self, mode: str, model: str, effort: str | None) -> None:
        """Change the settings and wait until codex reports exactly them. Hold ``_change_lock``."""
        assert self._client is not None
        if writes(mode) and self._why_not_write:
            raise AdapterError(self._why_not_write)
        self._settings_changed.clear()
        problem = "Codex did not confirm the change of mode, model or effort."
        try:
            await self._client.call(
                "thread/settings/update",
                settings_params(self.harness_session_id, mode, model, effort),
                timeout=SETTINGS_TIMEOUT,
            )
        except AcpError as exc:
            if exc.code is None:  # no reply at all, so it may have been applied
                raise _Unconfirmed(problem) from exc
            raise AdapterError(f"Codex refused the change: {exc}") from exc
        end = time.monotonic() + SETTINGS_TIMEOUT
        while not settings_match(self._settings, mode, model, effort):
            try:
                await asyncio.wait_for(self._settings_changed.wait(), end - time.monotonic())
            except TimeoutError as exc:
                raise _Unconfirmed(problem) from exc
            self._settings_changed.clear()
        if mode == "plan" and self._mode != "plan" and self._ready:
            self._before_plan = self._mode
        self._mode, self._model, self._effort = mode, model, effort

    async def _emit_options(self) -> None:
        options = picker_options(
            self._models,
            model=self._model,
            effort=self._effort,
            mode=self._mode,
        )
        await self._send_event(Event("options", {"options": options}, turn_id=self._turn_id()))

    async def set_option(self, name: str, value: str) -> None:
        self._check_alive()
        async with self._change_lock:
            mode, model, effort = self._mode, self._model, self._effort
            if name == "mode":
                mode = self._parse_mode(value)
                if writes(mode) and self._limits is not None and self._limits.read_only:
                    raise AdapterError(
                        "This session's blueprint does not list the edit tools, so it stays read-only."
                    )
            elif name == "model":
                entry = _find_model(self._models, value)
                model = value
                if effort not in model_efforts(entry):
                    effort = entry.get("defaultReasoningEffort") or None
            elif name == "effort":
                model, effort = _choose(self._models, {}, model, value)
            else:
                raise AdapterError(f"Unknown Codex option: {name!r}")
            try:
                await self._apply(mode, model, effort)
            except _Unconfirmed as exc:
                await self._fail(f"{exc} The session was stopped because its mode is unknown.")
                raise
        await self._emit_options()

    # ---- turns ----

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        self._check_alive()
        if self._turn is not None:
            raise AdapterError("Codex is still working.")
        turn = _Turn(turn_id)
        self._turn = turn
        self._spawn(self._start_turn(turn, list(blocks)))

    async def _start_turn(self, turn: _Turn, blocks: list[dict[str, Any]]) -> None:
        assert self._client is not None
        plan, self._plan = self._plan, None
        text = _first_text(blocks)

        async def named(reply: dict[str, Any]) -> None:
            started = reply.get("turn")
            turn.add_id(started.get("id") if isinstance(started, dict) else None)

        try:
            async with self._change_lock:
                if self._dead or self._turn is not turn:
                    return  # the change this waited for failed, so the mode in force is unknown
                if plan is not None and text.strip() == _APPROVED:
                    if self._mode == "plan":
                        await self._apply(self._before_plan, self._model, self._effort)
                        await self._emit_options()
                    blocks = [{"type": "text", "text": "Implement the plan."}]
                method, params = self._turn_call(blocks)
                await self._client.call(method, params, timeout=START_TIMEOUT, on_reply=named)
        except _Unconfirmed as exc:
            await self._fail(f"{exc} The session was stopped because its mode is unknown.")
            return
        except (AcpError, AdapterError) as exc:
            if self._turn is not turn or self._dead:
                return
            await self._finish(turn, "interrupted", f"Codex did not start: {exc}")
            if plan is not None:
                self._plan = {**plan, "request_id": f"plan-{uuid.uuid4().hex[:10]}"}
                await self._send_event(Event("request_opened", dict(self._plan)))
            return
        if not self._titled and text.strip() and _command(text, "compact") is None and _command(text, "review") is None:
            self._titled = True
            line = text.strip().splitlines()[0]
            title = line if len(line) <= _TITLE_LIMIT else line[: _TITLE_LIMIT - 3] + "..."
            await self._send_event(Event("title", {"title": title}, turn_id=turn.bridge_id))

    def _turn_call(self, blocks: list[dict[str, Any]]) -> tuple[str, dict[str, Any]]:
        thread = {"threadId": self.harness_session_id}
        text = _first_text(blocks)
        if _command(text, "compact") is not None:
            return "thread/compact/start", thread
        review = _command(text, "review")
        if review is not None:
            target = {"type": "custom", "instructions": review} if review else {"type": "uncommittedChanges"}
            return "review/start", {**thread, "target": target, "delivery": "inline"}
        return "turn/start", {**thread, "input": blocks_to_input(blocks, self._skills)}

    async def _on_turn(self, method: str, params: dict[str, Any]) -> None:
        thread = str(params.get("threadId") or "")
        info = params.get("turn") if isinstance(params.get("turn"), dict) else {}
        codex_id = str(info.get("id") or "")
        started = method == "turn/started"
        turn = self._turn

        if thread != self.harness_session_id:
            if started:
                self._children[thread] = codex_id
                if turn is None:
                    await self._begin_own_turn("")
                    assert self._turn is not None
                    self._turn.main_done = True
                    self._turn.named.set()
            elif self._children.get(thread) == codex_id:
                self._children.pop(thread)
                for request_id, question in list(self._questions.items()):
                    if question.thread == thread:
                        self._questions.pop(request_id)
                        await self._close_card(request_id)
                for event in finish_agent(self._state, thread, info.get("status") == "completed", self._turn_id()):
                    await self._send_event(event)
                if turn is not None and turn.main_done and not self._children:
                    await self._finish(turn, "interrupted" if turn.interrupted else "normal")
            return

        if started:
            if turn is None:
                await self._begin_own_turn(codex_id)
            else:
                turn.main_done = False
                another = bool(turn.ids) and codex_id not in turn.ids
                turn.add_id(codex_id)
                if turn.interrupted and another:  # the operator's Interrupt went out with the first id, which Codex does not take
                    self._spawn(self._stop(self.harness_session_id, [codex_id]))
            return

        if turn is None or codex_id not in turn.ids:
            return  # an end already reported, or another turn's
        turn.main_done = True
        status = info.get("status")
        if status == "failed":
            error = info.get("error") if isinstance(info.get("error"), dict) else {}
            parts = [str(error.get(k)) for k in ("message", "additionalDetails") if error.get(k)]
            await self._finish(turn, "failed", " ".join(parts) or "Codex's turn failed.")
        elif self._children:
            turn.interrupted = turn.interrupted or status == "interrupted"
        else:
            stopped = turn.interrupted or status == "interrupted"
            await self._finish(turn, "interrupted" if stopped else "normal")

    async def _begin_own_turn(self, codex_id: str) -> None:
        """Codex started working without a message from Bridge."""
        turn = _Turn(f"turn-{uuid.uuid4().hex[:10]}")
        turn.add_id(codex_id)
        self._turn = turn
        await self._send_event(Event("state", {"state": "working"}, turn_id=turn.bridge_id))

    async def _finish(self, turn: _Turn, ended: str, message: str | None = None) -> None:
        # Clear the turn first: reporting its end can send a queued message straight away.
        self._turn = None
        self._children.clear()
        unanswered = list(self._questions.values())
        cards = [k for k, r in self._requests.items() if not r.answer.done()] + list(self._questions)
        self._drop_requests()
        turn_id = turn.bridge_id
        if ended == "normal":  # otherwise the session closes every open card itself
            for request_id in cards:
                await self._close_card(request_id, turn_id)
            for question in unanswered:
                await self._ask_by_message(question)
            for event in finish_checklists(self._state, turn_id):
                await self._send_event(event)
        else:
            self._plan = None
            for event in close_open_tools(self._state, turn_id):
                await self._send_event(event)
        # Tokens and cost come from Codex's own log (codex_usage.py); this only marks the turn.
        usage = {"model": self._model, "dollars": None, "dollars_source": "unknown"}
        await self._send_event(Event("usage", usage, turn_id=turn_id))
        if message:
            await self._send_event(Event("error", {"message": message}, turn_id=turn_id))
        await self._send_event(Event("turn_done", {"ended": ended}, turn_id=turn_id))

    async def interrupt(self) -> None:
        self._check_alive()
        turn = self._turn
        if turn is None:
            return
        turn.interrupted = True
        self._spawn(self._expect_end(turn))
        if not turn.named.is_set():
            try:
                await asyncio.wait_for(turn.named.wait(), INTERRUPT_TIMEOUT)
            except TimeoutError:
                return  # _expect_end reports it
        if self._turn is not turn:
            return
        targets = [(thread, [codex_id]) for thread, codex_id in self._children.items()]
        if not turn.main_done:
            targets.insert(0, (self.harness_session_id, turn.ids[::-1]))
        await asyncio.gather(*(self._stop(thread, ids) for thread, ids in targets))

    async def _stop(self, thread: str, codex_ids: list[str]) -> None:
        """Interrupt a thread's turn. Codex knows a review by its started id, so try the newest first."""
        assert self._client is not None
        for codex_id in codex_ids:
            try:
                await self._client.call(
                    "turn/interrupt", {"threadId": thread, "turnId": codex_id}, timeout=INTERRUPT_TIMEOUT
                )
                return
            except AcpError as exc:
                logger.info("Codex did not interrupt a turn: %s", exc)

    async def _expect_end(self, turn: _Turn) -> None:
        await asyncio.sleep(INTERRUPT_TIMEOUT)
        if self._turn is turn:
            await self._fail("Codex did not stop when asked, so Bridge ended the session.")

    # ---- messages from codex ----

    async def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if method == "thread/settings/updated":
            settings = params.get("threadSettings")
            if params.get("threadId") == self.harness_session_id and isinstance(settings, dict):
                self._settings = settings
                self._settings_changed.set()
            return
        if not self._ready:
            self._early = self._early or method == "turn/started"
            return
        if method in ("turn/started", "turn/completed"):
            await self._on_turn(method, params)
            return
        if method == "serverRequest/resolved":
            await self._on_withdrawn(params.get("requestId"))
            return
        if method == "error":  # a failed turn says why when it completes; retries are not shown
            return
        for event in map_notification(method, params, self._state, self._turn_id()):
            if event.kind == "request_opened" and event.data["kind"] == "plan":
                self._plan = dict(event.data)
            elif event.kind == "request_opened":
                thread = str(params.get("threadId") or self.harness_session_id)
                asked_in = str(params.get("turnId") or "")
                self._questions[event.data["request_id"]] = _Question(thread, asked_in, event)
            await self._send_event(event)

    async def _on_malformed(self, line: str) -> None:
        await self._send_event(
            Event("error", {"message": "Codex sent a message Bridge could not read.", "raw": line[:2000]})
        )

    async def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        rpc_id = params.pop(_RPC_ID, None)
        if rpc_id in self._withdrawn:  # its withdrawal was handled first
            raise asyncio.CancelledError
        if not self._ready or self._blueprint_forbids(method):
            return self._refuse(method)
        request_id = f"codex-{uuid.uuid4().hex[:10]}"
        outside = MODES[self._mode].approval_policy == "on-request"
        event = None
        if self._turn is not None:
            event = request_event(
                method, params, self._state, request_id=request_id, turn_id=self._turn_id(), outside=outside
            )
        if event is None:
            what = str(params.get("message") or params.get("tool") or method)
            text = f"Codex asked for something Bridge cannot show, so it was refused: {what}"
            await self._send_event(Event("error", {"message": text, "raw": params}, turn_id=self._turn_id()))
            return self._refuse(method)
        if self._mode == "default" and is_plain_command(method, params, self._state.folder):
            event.data["plain_command"] = True

        request = _Request(rpc_id, asyncio.get_running_loop().create_future())
        self._requests[request_id] = request
        try:
            await self._send_event(event)
            answer = await request.answer
        finally:
            self._requests.pop(request_id, None)
        return request_reply(method, params, answer)

    def _blueprint_forbids(self, method: str) -> bool:
        if self._limits is None:
            return False
        if method == "item/permissions/requestApproval":  # would last for the rest of the turn
            return True
        return method == "item/fileChange/requestApproval" and self._limits.read_only

    def _refuse(self, method: str) -> dict[str, Any]:
        reply = refuse_reply(method)
        if reply is None:
            raise AcpError(f"Bridge does not support {method}", code=_METHOD_NOT_FOUND)
        return reply

    async def _on_withdrawn(self, rpc_id: Any) -> None:
        for request_id, request in list(self._requests.items()):
            if request.rpc_id != rpc_id:
                continue
            if not request.answer.done():
                self._requests.pop(request_id, None)
                request.answer.cancel()
                await self._close_card(request_id, self._turn_id())
            return
        self._withdrawn.add(rpc_id)

    async def _close_card(self, request_id: str, turn_id: str | None = None) -> None:
        closed = {"request_id": request_id, "outcome": "lost", "by": "auto"}
        await self._send_event(Event("request_closed", closed, turn_id=turn_id or self._turn_id()))

    async def answer(self, request_id: str, answer: dict[str, Any]) -> None:
        self._check_alive()
        question = self._questions.pop(request_id, None)
        if question is not None:
            self._spawn(self._steer(question, dict(answer.get("answers") or {})))
            return
        request = self._requests.get(request_id)
        if request is None or request.answer.done():
            raise AdapterError("That request is no longer open.")
        request.answer.set_result(dict(answer))

    async def _steer(self, question: _Question, answers: dict[str, Any]) -> None:
        """Put the operator's answer into the turn that is running."""
        assert self._client is not None
        lines = [str(a) if len(answers) == 1 else f"{q}: {a}" for q, a in answers.items()]
        params = {
            "threadId": question.thread,
            "expectedTurnId": question.codex_turn,  # codex refuses it in any later turn
            "input": [{"type": "text", "text": "\n".join(lines)}],
        }
        try:
            await self._client.call("turn/steer", params, timeout=START_TIMEOUT)
        except AcpError as exc:
            if self._dead:
                return
            text = f"Codex did not take the answer, so the question is shown again: {exc}"
            await self._send_event(Event("error", {"message": text}, turn_id=question.event.turn_id))  # another turn may be at work by now
            if self._turn is not None:
                self._questions[question.event.data["request_id"]] = question  # shown when the turn ends
            else:
                await self._ask_by_message(question)

    async def _ask_by_message(self, question: _Question) -> None:
        """Show a question again after its turn ended: the answer is now an ordinary message."""
        if question.thread != self.harness_session_id:
            return  # the subagent that asked is gone
        data = {**question.event.data, "answer_by": "message", "request_id": f"question-{uuid.uuid4().hex[:10]}"}
        await self._send_event(Event("request_opened", data, turn_id=question.event.turn_id))

    def _drop_requests(self) -> None:
        self._questions.clear()
        requests = list(self._requests.values())
        self._requests.clear()
        for request in requests:
            request.answer.cancel()

    # ---- ending ----

    async def _on_exit(self, returncode: int | None) -> None:
        await self._fail(f"Codex exited unexpectedly (code {returncode}).")

    async def _fail(self, message: str) -> None:
        """End the session with a card saying why."""
        if self._dead:
            return
        self._dead = True
        turn = self._turn
        if turn is not None:
            await self._finish(turn, "failed", message)
            return
        self._drop_requests()
        if self._ready:  # before that, open() reports the problem
            await self._send_event(Event("error", {"message": message}))
            await self._send_event(Event("turn_done", {"ended": "failed"}))

    async def close(self) -> None:
        self._dead = self._closed = True
        self._drop_requests()
        current = asyncio.current_task()
        for task in list(self._tasks):
            if task is not current:
                task.cancel()
        if self._client is not None:
            await self._client.close()

    # ---- helpers ----

    def _check_alive(self) -> None:
        if self._dead:
            raise AdapterError("This Codex session is no longer running.")

    def _turn_id(self) -> str | None:
        return self._turn.bridge_id if self._turn is not None else None

    async def _send_event(self, event: Event) -> None:
        async with self._emit_lock:
            if not self._closed:
                await self._emit(event)

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


class CodexAdapter:
    name = "codex"

    def __init__(self, argv: list[str]) -> None:
        self._argv = list(argv)

    def capabilities(self) -> Capabilities:
        return Capabilities(images=True, triage=True, deny_note=False, app_rules=True, plain_only=True)

    def options_signature(self) -> str | None:
        """Identify the installed codex build, so its model list is refreshed after an update."""
        cli = Path(self._argv[0])
        # An npm install leaves the codex.cmd shim as it was, so the package behind it counts too.
        package = cli.parent / "node_modules" / "@openai" / "codex" / "package.json"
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
        self, folder: Path, options: dict[str, str], resume_id: str | None, emit: Emit, *, tool_server: ToolServer | None = None
    ) -> CodexAdapterSession:
        session = CodexAdapterSession(system.full_name(Path(folder)), emit)
        try:
            await session.open(self._argv, options, resume_id, tool_server)
        except Exception as exc:
            await session.close()
            if isinstance(exc, AdapterError):
                raise
            raise AdapterError(str(exc)) from exc
        return session

    async def probe_options(self, folder: Path) -> list[dict[str, Any]]:
        """Picker options from codex's own lists. Opens no thread."""

        async def ignore(*_args: Any) -> None:
            return None

        async def refuse(method: str, _params: dict[str, Any]) -> dict[str, Any]:
            raise AcpError(f"Bridge does not support {method}", code=_METHOD_NOT_FOUND)

        client = CodexClient(self._argv, Path(folder), ignore, refuse, ignore)
        try:
            await _start_server(client)
            config, models = await asyncio.gather(_read_config(client, Path(folder)), _read_models(client))
        except AcpError as exc:
            raise AdapterError(str(exc)) from exc
        finally:
            await client.close()
        model, effort = _choose(models, config, None, None)
        return picker_options(models, model=model, effort=effort, mode="default")


def resolve_codex_argv(path: str) -> list[str]:
    return [path, "app-server"]
