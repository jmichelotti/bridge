"""Mistral Vibe harness adapter: one ``vibe-app-server`` process per session, in a job object of its own (ON-037).

``AcpClient`` reads Vibe's messages one at a time, and Bridge sends a queued message from inside that loop. So nothing
called from there may wait for Vibe: sending, interrupting and ending a turn are tasks of their own.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from collections.abc import Coroutine, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from bridge.adapter import AdapterError, Capabilities, Emit, SessionInfo
from bridge.adapters.acp import AcpClient, AcpError
from bridge.adapters.vibe_map import (
    VibeMapState,
    callback_event,
    callback_output,
    child_status,
    close_open_tools,
    closed_callback,
    describe_unknown,
    finish_checklists,
    map_notification,
    refuse_output,
)
from bridge.adapters.vibe_options import (
    DEFAULT_MODE,
    NOTHING,
    ToolLimits,
    blocks_to_message,
    choose,
    config_servers,
    default_effort,
    find_model,
    may_trust,
    mcp_conflict,
    model_efforts,
    normalise_mode,
    picker_options,
    read_user_config,
    session_env,
    skill_commands,
    tool_limits,
    vibe_home,
    write_mode_files,
)
from bridge.events import Event
from bridge.procjob import CREATE_SUSPENDED, ProcessJob

logger = logging.getLogger(__name__)

SETUP_TIMEOUT = 30.0
SETTINGS_TIMEOUT = 10.0
SETTLE_TIMEOUT = 10.0
START_TIMEOUT = 60.0
ANSWER_TIMEOUT = 10.0
COMPACT_TIMEOUT = 600.0
FIGURES_TIMEOUT = 5.0
INTERRUPT_TIMEOUT = 10.0
CLOSE_TIMEOUT = 3.0
_CHILD_RETRY = 0.4
_STRAY_SWEEPS = (0.3, 1.2)
_SEEN_LATE = 0.5  # a command can be running a moment before Bridge has read about it

_NOT_FOUND = "not_found"
_TITLE_LIMIT = 60
_OUR_PROVIDER = "mistral"  # the only one the plan pays for
_NOT_ASKING = "Vibe is no longer asking before it acts, so Bridge stopped it."
_EARLY = "Vibe started working before Bridge had set its mode, so Bridge stopped it."


class AllowanceReader(Protocol):
    def note(self, account_reply: dict[str, Any], now: float) -> bool: ...


class _Unconfirmed(AdapterError):
    """Vibe may or may not have applied a change, so the mode in force is unknown."""


# ---- the process ----


class VibeClient(AcpClient):
    """``AcpClient`` whose process, and everything it ever starts, is held in a job."""

    extra_creationflags = CREATE_SUSPENDED

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._job: ProcessJob | None = None
        self._root = 0

    def on_spawned(self, proc: asyncio.subprocess.Process) -> None:
        job = ProcessJob()
        try:
            job.adopt(proc.pid)
        except BaseException:
            job.close()
            raise
        self._job, self._root = job, proc.pid

    def strays(self, since: float | None = None, until: float | None = None) -> set[int]:
        """Processes that a command started and that outlived it."""
        try:
            return self._job.strays(self._root, since, until) if self._job is not None else set()
        except OSError as exc:
            logger.warning("Could not list Vibe's processes: %s", exc)
            return set()

    def end(self, pids: set[int]) -> None:
        if self._job is not None:
            self._job.end(pids)

    def end_all(self) -> None:
        if self._job is not None:
            self._job.close()

    async def close(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None and not self._closing:
            # Vibe saves the chat and leaves on end of input.
            if proc.stdin is not None and not proc.stdin.is_closing():
                proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), CLOSE_TIMEOUT)
            except TimeoutError:
                logger.info("Vibe did not leave by itself")
        self.end_all()
        await super().close()


async def start_server(client: VibeClient) -> None:
    await client.start()
    await client.call(
        "initialize",
        {
            "clientInfo": {"name": "bridge", "title": "Bridge", "version": "0.1.0"},
            "capabilities": {"callbackKinds": ["approval", "user_input"]},
        },
        timeout=SETUP_TIMEOUT,
    )
    await client.notify("initialized", {})


async def ignore(*_args: Any) -> None:
    return None


async def refuse_request(method: str, _params: dict[str, Any]) -> dict[str, Any]:
    raise _unsupported(method)


def _unsupported(method: str) -> AcpError:
    return AcpError(f"Bridge does not support {method}", code="method_not_found")  # type: ignore[arg-type]  # Vibe's codes are words


# ---- helpers ----


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _status(reply: dict[str, Any]) -> dict[str, Any]:
    return _dict(_dict(_dict(reply.get("state")).get("session")).get("status"))


def _session_id(reply: dict[str, Any]) -> str:
    return str(_dict(_dict(reply.get("state")).get("session")).get("id") or "")


def _first_text(blocks: list[dict[str, Any]]) -> str:
    return next((str(b.get("text") or "") for b in blocks if b.get("type") == "text"), "")


def _compact_text(blocks: list[dict[str, Any]]) -> str | None:
    """What follows ``/compact``, or None when the message is something else."""
    head, _, rest = _first_text(blocks).strip().partition(" ")
    return rest.strip() if head == "/compact" else None


def _number(value: Any) -> float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


@dataclass(frozen=True)
class _Tokens:
    prompt: float = 0  # cached ones included
    cached: float = 0
    output: float = 0
    dollars: float | None = 0.0

    def __sub__(self, before: _Tokens) -> _Tokens:
        known = self.dollars is not None and before.dollars is not None
        dollars = max(0.0, self.dollars - before.dollars) if known else None  # type: ignore[operator]
        return _Tokens(max(0, self.prompt - before.prompt), max(0, self.cached - before.cached), max(0, self.output - before.output), dollars)

    def __add__(self, other: _Tokens) -> _Tokens:
        known = self.dollars is not None and other.dollars is not None
        dollars = self.dollars + other.dollars if known else None  # type: ignore[operator]
        return _Tokens(self.prompt + other.prompt, self.cached + other.cached, self.output + other.output, dollars)


def _totals(stats: dict[str, Any]) -> _Tokens | None:
    """The session's running totals, without a price."""
    prompt, output = _number(stats.get("sessionPromptTokens")), _number(stats.get("sessionCompletionTokens"))
    if prompt is None or output is None:
        return None
    return _Tokens(prompt, _number(stats.get("sessionCachedTokens")) or 0, output)


def _priced(used: _Tokens, prices: dict[str, Any]) -> _Tokens:
    fresh, out = _number(prices.get("inputPricePerMillion")), _number(prices.get("outputPricePerMillion"))
    if not fresh and not out:
        return _Tokens(used.prompt, used.cached, used.output, None)  # no price is not a price of zero
    cached_price = _number(prices.get("cachedInputPricePerMillion"))
    cached = min(used.cached, used.prompt)
    dollars = (used.prompt - cached) * (fresh or 0) + cached * (fresh or 0 if cached_price is None else cached_price) + used.output * (out or 0)
    return _Tokens(used.prompt, cached, used.output, dollars / 1_000_000)


def _child_totals(child: dict[str, Any]) -> _Tokens:
    usage = _dict(child.get("usage"))
    cost = None if child.get("pricingFallback") else _number(child.get("costUsd"))
    return _Tokens(*(_number(usage.get(k)) or 0 for k in ("inputTokens", "cachedInputTokens", "outputTokens")), cost)


@dataclass
class _Turn:
    bridge_id: str
    model: str
    prices: dict[str, Any]
    vibe_id: str = ""
    named: asyncio.Event = field(default_factory=asyncio.Event)
    main_done: bool = False
    finishing: bool = False  # its last figures are being read
    compacting: bool = False
    interrupted: bool = False
    unpriced: bool = False  # something in it has a cost Vibe does not report
    messages: list[str] = field(default_factory=list)  # shown when it ends
    failed: bool = False
    children: set[str] = field(default_factory=set)
    sweep_since: float = 0.0  # what was started after this goes with the interrupted work

    def name(self, vibe_id: Any) -> None:
        if vibe_id:
            self.vibe_id = str(vibe_id)
            self.named.set()


@dataclass
class _Figures:
    stats: dict[str, Any]
    children: dict[str, _Tokens]


class VibeAdapterSession:
    def __init__(self, folder: Path, emit: Emit, limits: AllowanceReader | None = None) -> None:
        self.harness_session_id = ""
        self._folder = folder
        self._emit = emit
        self._emit_lock = asyncio.Lock()
        self._allowance = limits
        self._client: VibeClient | None = None
        self._state = VibeMapState(session_id="", folder=str(folder))
        self._tasks: set[asyncio.Task[None]] = set()

        self._models: list[dict[str, Any]] = []
        self._elsewhere: set[str] = set()  # models the operator pays someone else for
        self._mode_names: dict[str, str] = {}
        self._mode = DEFAULT_MODE
        self._model = ""
        self._effort: str | None = None
        self._titled = False
        self._change_lock = asyncio.Lock()  # changes take turns, and no turn starts meanwhile

        self._stats: dict[str, Any] = {}  # the latest totals and prices Vibe reported
        self._counted: _Tokens | None = None  # the totals already in a usage event
        self._child_counted: dict[str, _Tokens] = {}

        self._turn: _Turn | None = None
        self._running: dict[str, str | None] = {}  # working subagent -> the request it waits for
        self._began: dict[str, float] = {}  # command (by tool id) or subagent -> when it was first seen
        self._requests: dict[str, dict[str, Any]] = {}  # open card -> Vibe's callback
        self._closed_callbacks: set[str] = set()
        self._ready = False
        self._early = False
        self._dead = False
        self._closed = False

    # ---- opening ----

    async def open(self, argv: list[str], data_dir: Path, options: dict[str, str], resume_id: str | None) -> None:
        home, agents_dir = vibe_home(), data_dir / "vibe" / "agents"
        tools = [t.strip() for t in (options.get("tools") or "").split(",") if t.strip()]
        try:
            mode = normalise_mode(options.get("mode"))
            config = read_user_config(home)
            limits = tool_limits(tools, config_servers(config)) if tools else None
        except ValueError as exc:
            raise AdapterError(str(exc)) from exc
        self._elsewhere = {
            str(m.get("alias") or m.get("name"))
            for m in (config.get("models") if isinstance(config.get("models"), list) else [])
            if isinstance(m, dict) and m.get("provider") not in (None, _OUR_PROVIDER)
        }
        self._mode_names = write_mode_files(agents_dir, options.get("append_system_prompt"))

        env = session_env(config, os.environ, agents_dir, limits)
        client = VibeClient(argv, self._folder, self._on_notification, self._on_request, self._on_malformed, env=env)
        client.on_exit = self._on_exit
        self._client = client
        await start_server(client)
        folder = {"cwd": str(self._folder)}
        view, trust = await asyncio.gather(
            client.call("config/read", folder, timeout=SETUP_TIMEOUT),
            client.call("workspace/trust/status", folder, timeout=SETUP_TIMEOUT),
        )
        view = _dict(view.get("config"))
        self._models = [m for m in view.get("models") or [] if isinstance(m, dict) and m.get("alias")]
        try:
            model, effort = choose(view, options.get("model"), options.get("effort"))
        except ValueError as exc:
            raise AdapterError(str(exc)) from exc
        trusted, notice = may_trust(trust, self._folder, home)
        notices = [notice] if notice and resume_id is None else []

        # cron would wake the chat up by itself.
        agent: dict[str, Any] = {**folder, "agent": self._mode_names[mode], "disabledTools": ["cron"]}
        if limits is not None:
            agent["enabledTools"] = limits.enabled
        if trusted:
            agent["trustWorkspace"] = True

        resumed = False
        if resume_id is not None:
            bare_env = session_env(config, os.environ, agents_dir, NOTHING)
            resumed = await self._resume(argv, bare_env, resume_id, agent, notices)
        if not resumed:
            await self._start(agent, model, effort)
        else:
            await self._change("session/agent/update", {"agentName": self._mode_names[mode]}, mode, None, None)
            await self._change("config/model/write", self._model_params(model, effort), mode, model, effort)
        self._titled = resumed

        runtime = _dict((await self._call("runtime/read", SETUP_TIMEOUT)).get("runtime"))
        problem = self._mismatch(runtime, mode, model, effort)
        if problem:
            raise AdapterError(f"Vibe did not open the session as asked ({problem}), so Bridge stopped it.")
        self._mode, self._model, self._effort = mode, model, effort
        self._check_servers(tools, runtime)
        self._stats = _dict(runtime.get("stats"))
        self._counted = _totals(self._stats)
        if resumed:
            self._child_counted = await self._read_children()
        if self._early:
            raise AdapterError(_EARLY)
        self._ready = True

        skills = runtime.get("skills") if limits is None or limits.skills else []
        await self._emit_options()
        await self._send_events(Event("commands", {"commands": skill_commands(skills)}))
        await self._send_events(*(Event("error", {"message": text}) for text in notices))

    async def _start(self, agent: dict[str, Any], model: str, effort: str | None) -> None:
        assert self._client is not None
        params: dict[str, Any] = {"agentConfig": agent, "model": model, "sessionOnly": True}
        if effort is not None:
            params["reasoningEffort"] = effort
        await self._client.call("session/start", params, timeout=SETUP_TIMEOUT, on_reply=self._opened)
        if not self.harness_session_id:
            raise AdapterError("Vibe did not say which session it opened.")

    async def _opened(self, reply: dict[str, Any]) -> None:
        self.harness_session_id = self._state.session_id = _session_id(reply)

    async def _resume(self, argv: list[str], bare_env: Mapping[str, str], saved: str, agent: dict[str, Any], notices: list[str]) -> bool:
        """Take up a saved session. False when Vibe has none by that id."""
        assert self._client is not None
        try:
            read = {"sessionId": saved, "history": None, "turns": {"limit": 1}}
            before = await self._client.call("session/read", read, timeout=SETUP_TIMEOUT)
            turns = _dict(before.get("state")).get("turns") or []
            if turns and _dict(turns[-1]).get("status") != "completed":
                # Vibe goes on with a turn it was in the middle of as soon as the session is resumed.
                if await self._settle(argv, bare_env, saved):
                    notices.append("The turn that was unfinished when this session stopped was not continued.")
            reply = await self._client.call(
                "session/resume", {"sessionId": saved, "agentConfig": agent}, timeout=SETUP_TIMEOUT, on_reply=self._opened
            )
        except AcpError as exc:
            if exc.code != _NOT_FOUND:
                raise
            notices.append("This session's earlier Vibe conversation was not found, so a new one was started.")
            return False
        if _status(reply).get("type") != "idle" or not self.harness_session_id:
            raise AdapterError("Vibe was still working on this session when it was opened again, so Bridge stopped it. Try again.")
        return True

    async def _settle(self, argv: list[str], env: Mapping[str, str], saved: str) -> bool:
        """End a turn Vibe would go on with, in a process where nothing is allowed. False when there was none."""
        client = VibeClient(argv, self._folder, ignore, refuse_request, ignore, env=env)
        try:
            await start_server(client)
            agent = {"cwd": str(self._folder), "enabledTools": NOTHING.enabled, "disabledTools": ["cron"]}
            reply = await client.call("session/resume", {"sessionId": saved, "agentConfig": agent}, timeout=SETUP_TIMEOUT)
            status = _status(reply)
            if status.get("type") == "idle":
                return False
            end = time.monotonic() + SETTLE_TIMEOUT
            while time.monotonic() < end:
                if status.get("activeTurnId"):
                    try:
                        stop = {"sessionId": saved, "expectedTurnId": status["activeTurnId"]}
                        await client.call("turn/interrupt", stop, timeout=max(0.1, end - time.monotonic()))
                    except AcpError as exc:
                        logger.info("Vibe did not interrupt the unfinished turn: %s", exc)
                read = {"sessionId": saved, "history": None, "turns": {"limit": 1}}
                status = _status(await client.call("session/read", read, timeout=SETUP_TIMEOUT))
                if status.get("type") == "idle":
                    return True
                await asyncio.sleep(0.2)
            raise AdapterError("Vibe did not stop this session's unfinished turn, so Bridge did not open it. Try again.")
        finally:
            await client.close()

    def _check_servers(self, tools: list[str], runtime: dict[str, Any]) -> None:
        """The blueprint's MCP entries again, now against every server the session really has."""
        sources = _dict(runtime.get("mcp")).get("sources") or []
        names = [str(s["name"]) for s in sources if isinstance(s, dict) and s.get("name") and s.get("kind") != "connector"]
        try:
            conflict = mcp_conflict(tools, names)
        except ValueError as exc:
            conflict = str(exc)
        if conflict:
            raise AdapterError(conflict)

    # ---- settings ----

    def _model_params(self, model: str, effort: str | None) -> dict[str, Any]:
        params: dict[str, Any] = {"modelAlias": model, "sessionOnly": True}
        return params if effort is None else {**params, "reasoningEffort": effort}

    def _mismatch(self, runtime: dict[str, Any], mode: str, model: str | None, effort: str | None) -> str | None:
        """What differs from what was asked for. A model of None is not checked."""
        if runtime.get("bypassToolPermissions") is not False:
            return "it is not asking before it acts"
        if _dict(runtime.get("activeAgent")).get("name") != self._mode_names[mode]:
            return "another mode is in force"
        active = _dict(_dict(runtime.get("config")).get("activeModel"))
        if model is not None and active.get("alias") != model:
            return "another model is in use"
        if effort is not None and active.get("thinking") != effort:
            return "another effort is in use"
        return None

    async def _change(self, method: str, params: dict[str, Any], mode: str, model: str | None, effort: str | None) -> None:
        """Ask for one change and check that exactly it is in force."""
        try:
            reply = await self._call(method, SETTINGS_TIMEOUT, **params)
        except AcpError as exc:
            if exc.code is None:  # no reply at all, so it may have been applied
                raise _Unconfirmed("Vibe did not confirm the change of mode, model or effort.") from exc
            raise AdapterError(f"Vibe refused the change: {exc}") from exc
        problem = self._mismatch(_dict(reply.get("runtime")), mode, model, effort)
        if problem:
            raise _Unconfirmed(f"Vibe did not change the mode, model or effort as asked: {problem}.")
        self._stats = _dict(_dict(reply.get("runtime")).get("stats")) or self._stats

    async def set_option(self, name: str, value: str) -> None:
        self._check_alive()
        async with self._change_lock:
            self._check_alive()
            if self._turn is not None and self._turn.compacting:
                raise AdapterError("Vibe is compacting the conversation. Try again when it has finished.")
            mode, model, effort = self._mode, self._model, self._effort
            try:
                if name == "mode":
                    mode = normalise_mode(value)
                elif name == "model":
                    entry = find_model(self._models, value)
                    model = value
                    effort = effort if effort in model_efforts(entry) else default_effort(entry)
                elif name == "effort":
                    model, effort = choose({"models": self._models}, model, value)
                else:
                    raise AdapterError(f"Unknown Vibe option: {name!r}")
            except ValueError as exc:
                raise AdapterError(str(exc)) from exc
            if self._turn is not None and model != self._model:
                self._turn.unpriced = True  # the totals do not say which model used what
            try:
                if name == "mode":
                    await self._change("session/agent/update", {"agentName": self._mode_names[mode]}, mode, model, effort)
                else:
                    await self._change("config/model/write", self._model_params(model, effort), mode, model, effort)
            except _Unconfirmed as exc:
                await self._fail(f"{exc} The session was stopped because its mode is unknown.")
                raise
            self._mode, self._model, self._effort = mode, model, effort
        await self._emit_options()

    async def _emit_options(self) -> None:
        options = picker_options(self._models, model=self._model, effort=self._effort, mode=self._mode)
        await self._send_events(Event("options", {"options": options}, turn_id=self._turn_id()))

    # ---- turns ----

    async def send(self, blocks: list[dict[str, Any]], turn_id: str) -> None:
        self._check_alive()
        if self._turn is not None:
            raise AdapterError("Vibe is still working.")
        turn = self._new_turn(turn_id)
        compact = _compact_text(blocks)
        if compact is not None:
            turn.compacting = True
            self._spawn(self._compact(turn, compact))
        else:
            self._spawn(self._start_turn(turn, list(blocks)))

    def _new_turn(self, turn_id: str) -> _Turn:
        self._state.compacted = False
        self._turn = _Turn(turn_id, self._model, self._stats)
        return self._turn

    async def _start_turn(self, turn: _Turn, blocks: list[dict[str, Any]]) -> None:
        assert self._client is not None

        async def named(reply: dict[str, Any]) -> None:
            turn.name(_dict(reply.get("turn")).get("id"))

        try:
            async with self._change_lock:
                if self._dead or self._turn is not turn:
                    return  # the change this waited for failed, so the mode in force is unknown
                turn.model, turn.prices = self._model, self._stats
                if any(b.get("type") == "image" for b in blocks) and not self._sees_images():
                    turn.unpriced = True  # another model describes the image, and Vibe does not report that
                params = {"sessionId": self.harness_session_id, "message": blocks_to_message(blocks)}
                await self._client.call("turn/start", params, timeout=START_TIMEOUT, on_reply=named)
        except AcpError as exc:
            if self._turn is not turn or self._dead:
                return
            message = f"Vibe did not start: {exc}"
            if turn.vibe_id:  # it is busy with something of its own, which this turn shows
                await self._send_events(Event("error", {"message": message}, turn_id=turn.bridge_id))
            else:
                turn.messages.append(message)
                await self._finish(turn, "interrupted", None)
            return
        text = _first_text(blocks).strip()
        if not self._titled and text:
            self._titled = True
            line = text.splitlines()[0]
            title = line if len(line) <= _TITLE_LIMIT else line[: _TITLE_LIMIT - 3] + "..."
            await self._send_events(Event("title", {"title": title}, turn_id=turn.bridge_id))

    def _sees_images(self) -> bool:
        return any(m["alias"] == self._model and m.get("supportsImages") for m in self._models)

    async def _compact(self, turn: _Turn, instructions: str) -> None:
        async with self._change_lock:
            if self._dead or self._turn is not turn:
                return
        params = {"extraInstructions": instructions} if instructions else {}
        ended = "normal"
        try:
            await self._call("session/compact", COMPACT_TIMEOUT, **params)
        except AcpError as exc:
            ended = "interrupted"
            turn.messages.append(f"Vibe did not compact the conversation: {exc}")
        if self._turn is not turn:
            return
        if ended == "normal":
            await self._send_events(Event("history_cleared", {"how": "compact"}, turn_id=turn.bridge_id))
        await self._finish(turn, ended, None)

    async def _on_turn(self, method: str, params: dict[str, Any]) -> None:
        if params.get("sessionId") not in (None, self.harness_session_id):
            return
        info, turn = _dict(params.get("turn")), self._turn
        vibe_id = str(info.get("id") or "")
        if turn is not None and turn.compacting:
            return
        if method == "turn/started":
            if turn is None:
                turn = await self._begin_own_turn()
                turn.name(vibe_id)
            elif turn.vibe_id != vibe_id:
                turn.name(vibe_id)
                turn.main_done = False
                if turn.interrupted:
                    self._spawn(self._stop_main(turn))
            return
        if turn is None or turn.vibe_id != vibe_id:
            return
        turn.main_done = True
        status = info.get("status")
        if status == "failed":
            turn.failed = True
            turn.messages.append(str(_dict(info.get("error")).get("message") or "Vibe's turn failed."))
        elif status == "interrupted":
            turn.interrupted = True
        if info.get("stopReason") in ("limit", "length"):
            turn.messages.append("Vibe stopped early: it reached a limit on how long one turn may be. Send a message to go on.")
        self._maybe_end()

    async def _begin_own_turn(self) -> _Turn:
        """Vibe started working without a message from Bridge."""
        turn = self._new_turn(f"turn-{uuid.uuid4().hex[:10]}")
        await self._send_events(Event("state", {"state": "working"}, turn_id=turn.bridge_id))
        return turn

    async def _on_child(self, params: dict[str, Any]) -> None:
        """Keep track of a subagent. It can outlive the turn that started it, so it holds Bridge's turn open."""
        child, status = child_status(params)
        if not child:
            return
        waited_for = self._running.get(child)
        if status in ("running", "blocked"):
            if self._turn is None:
                turn = await self._begin_own_turn()
                turn.main_done = True
            if self._turn is not None:
                self._turn.children.add(child)
            self._began.setdefault(child, time.time())
            blocked_on = _dict(_dict(params.get("childSession")).get("status")).get("callbackId")
            self._running[child] = str(blocked_on) if blocked_on else None
            if waited_for and not blocked_on:
                await self._withdraw(waited_for)
            return
        if child not in self._running:
            return  # it is reported idle before it starts, too
        self._running.pop(child)
        self._began.pop(child, None)
        if status != "idle" and self._turn is not None:
            self._turn.unpriced = True
        still_open = [str(c["callbackId"]) for c in self._requests.values() if c.get("sessionId") == child]
        for callback_id in {*still_open, *([waited_for] if waited_for else [])}:
            await self._withdraw(callback_id)
        self._maybe_end()

    def _maybe_end(self) -> None:
        turn = self._turn
        if turn is not None and turn.main_done and not self._running and not turn.finishing:
            turn.finishing = True
            self._spawn(self._end_turn(turn))

    async def _end_turn(self, turn: _Turn) -> None:
        """Read the last figures, then report the end. The turn stays Bridge's until then."""
        assert self._client is not None
        ended_at = time.time()
        figures: _Figures | None = None
        try:
            figures = await asyncio.wait_for(self._figures(turn), FIGURES_TIMEOUT)
        except (AcpError, TimeoutError) as exc:
            logger.warning("Vibe did not report a turn's figures: %s", exc)
        if self._turn is not turn:
            return
        if not turn.main_done or self._running:
            turn.finishing = False  # it went on after all
            return
        if turn.interrupted:
            self._end_strays(turn, ended_at)
            self._spawn(self._end_late_strays(turn, ended_at))
        await self._finish(turn, "interrupted" if turn.interrupted or turn.failed else "normal", figures)
        if self._allowance is not None and not self._dead:
            await self._read_allowance(self._allowance)

    async def _figures(self, turn: _Turn) -> _Figures:
        runtime = _dict((await self._call("runtime/read", FIGURES_TIMEOUT)).get("runtime"))
        return _Figures(_dict(runtime.get("stats")), await self._read_children() if turn.children else {})

    async def _read_children(self) -> dict[str, _Tokens]:
        reply = await self._call("session/subagents/read", FIGURES_TIMEOUT)
        return {str(c["sessionId"]): _child_totals(c) for c in reply.get("subagents") or [] if isinstance(c, dict) and c.get("sessionId")}

    async def _read_allowance(self, allowance: AllowanceReader) -> None:
        try:
            allowance.note(await self._call("account/read", FIGURES_TIMEOUT), time.time())
        except AcpError as exc:
            logger.info("Could not read Vibe's allowance: %s", exc)

    async def _finish(self, turn: _Turn, ended: str, figures: _Figures | None) -> None:
        # Clear the turn first: reporting its end can send a queued message straight away.
        self._turn = None
        self._running.clear()
        self._began.clear()
        cards = list(self._requests)
        self._requests.clear()
        turn_id = turn.bridge_id
        events: list[Event] = []
        if ended == "normal":  # otherwise the session closes every open card itself
            events += [self._card_closed(request_id, turn_id) for request_id in cards]
            events += finish_checklists(self._state, turn_id)
        events += close_open_tools(self._state, turn_id)
        events.append(Event("usage", self._usage(turn, ended, figures), turn_id=turn_id))
        events += [Event("error", {"message": text}, turn_id=turn_id) for text in turn.messages]
        events.append(Event("turn_done", {"ended": ended}, turn_id=turn_id))
        await self._send_events(*events)

    def _usage(self, turn: _Turn, ended: str, figures: _Figures | None) -> dict[str, Any]:
        """One turn's tokens and list price. A cost that is not certain is None."""
        used: _Tokens | None = None
        totals = _totals(figures.stats if figures is not None else self._stats)
        if totals is not None and self._counted is not None and not turn.compacting:
            used = _priced(totals - self._counted, turn.prices)
        self._counted = totals or self._counted
        if figures is not None:
            for child, now in figures.children.items():
                more = now - self._child_counted.get(child, _Tokens())
                self._child_counted[child] = now
                used = used + more if used is not None else None
        unsure = (
            ended != "normal"
            or figures is None
            or turn.unpriced
            or turn.compacting
            or self._state.compacted
            or turn.model in self._elsewhere
            or not turn.children <= figures.children.keys()
        )
        counted = used is not None and (used.prompt or used.output)
        return {
            "model": turn.model,
            "input": int(used.prompt - used.cached) if counted else None,
            "cache_read": int(used.cached) if counted else None,
            "output": int(used.output) if counted else None,
            "dollars": used.dollars if counted and not unsure else None,
            "dollars_source": "subscription",
        }

    # ---- interrupt ----

    async def interrupt(self) -> None:
        self._check_alive()
        turn = self._turn
        if turn is None or (turn.main_done and not self._running):
            return
        if turn.compacting:
            text = "Vibe cannot stop a compaction, so it will finish."
            await self._send_events(Event("error", {"message": text}, turn_id=turn.bridge_id))
            return
        first, turn.interrupted = not turn.interrupted, True
        self._spawn(self._stop_main(turn))
        if first and self._client is not None:
            now = time.time()
            at_work = [self._began.get(k, now) for k in (*self._state.open_tools, *self._running)]
            turn.sweep_since = min([now, *at_work]) - _SEEN_LATE
            self._spawn(self._stop_children(turn))
            self._spawn(self._expect_end(turn))

    async def _stop_main(self, turn: _Turn) -> None:
        await turn.named.wait()  # it may not have started yet; _expect_end bounds this
        if self._turn is not turn or turn.main_done:
            return
        try:
            await self._call("turn/interrupt", INTERRUPT_TIMEOUT, expectedTurnId=turn.vibe_id)
        except AcpError as exc:
            logger.info("Vibe did not interrupt a turn: %s", exc)

    async def _stop_children(self, turn: _Turn) -> None:
        """A subagent goes on when its parent's turn is stopped, and another may start meanwhile."""
        while self._turn is turn and not self._dead:
            if self._running:
                try:
                    await self._call("session/subagents/interrupt", INTERRUPT_TIMEOUT, reason="Interrupted by the operator.")
                except AcpError as exc:
                    logger.info("Vibe did not interrupt its subagents: %s", exc)
            await asyncio.sleep(_CHILD_RETRY)

    async def _expect_end(self, turn: _Turn) -> None:
        await asyncio.sleep(INTERRUPT_TIMEOUT)
        if self._turn is turn:
            await self._fail("Vibe did not stop when asked, so Bridge ended the session.")

    def _end_strays(self, turn: _Turn, ended_at: float) -> None:
        """End what the interrupted command or subagent left running, and nothing an earlier command started on purpose."""
        assert self._client is not None
        self._client.end(self._client.strays(turn.sweep_since, ended_at))

    async def _end_late_strays(self, turn: _Turn, ended_at: float) -> None:
        for pause in _STRAY_SWEEPS:  # Vibe may still be ending the command itself
            await asyncio.sleep(pause)
            self._end_strays(turn, ended_at)

    # ---- messages from Vibe ----

    async def _on_notification(self, method: str, params: dict[str, Any]) -> None:
        if not self._ready:
            self._early = self._early or method == "turn/started"
            return
        if self._dead:
            return
        if method in ("turn/started", "turn/completed"):
            await self._on_turn(method, params)
            return
        if method == "runtime/updated":
            if _dict(params.get("runtime")).get("bypassToolPermissions") is True:
                await self._fail(_NOT_ASKING)
            return
        if method == "session/statsUpdated" and params.get("sessionId") in (None, self.harness_session_id):
            self._stats = _dict(params.get("stats")) or self._stats
        events = map_notification(method, params, self._state, self._turn_id())
        for event in events:
            if event.kind == "tool_started" and event.data["shape"] == "command":
                self._began[event.data["tool_id"]] = time.time()
        await self._send_events(*events)
        withdrawn = closed_callback(method, params, self._state)
        if withdrawn:
            await self._withdraw(withdrawn)
        if method == "session/childSessionUpdated":
            await self._on_child(params)

    async def _on_malformed(self, line: str) -> None:
        if self._ready:
            await self._send_events(Event("error", {"message": "Vibe sent a message Bridge could not read.", "raw": line[:2000]}))

    # ---- requests ----

    async def _on_request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        callback = _dict(params.get("callback"))
        if method != "callback/call" or not callback.get("callbackId"):
            await self._cannot_show(method, params)
            raise _unsupported(method)
        # This only says that it has arrived. The answer is a call of its own, which goes out after this reply.
        self._spawn(self._on_callback(callback))
        return {"callbackId": callback["callbackId"], "accepted": True}

    async def _on_callback(self, callback: dict[str, Any]) -> None:
        if str(callback["callbackId"]) in self._closed_callbacks:
            return
        turn, session = self._turn, str(callback.get("sessionId") or self.harness_session_id)
        main = session == self.harness_session_id
        working = turn is not None and not turn.compacting and (not turn.main_done if main else session in self._running)
        if self._ready and not self._dead and turn is not None and working:
            if refuse_output(callback) is None:
                await self._cannot_show(describe_unknown(callback), callback)
            else:
                request_id = f"vibe-{uuid.uuid4().hex[:10]}"
                events = [] if main else self._state.adopt_child(session, turn.bridge_id)
                card = callback_event(callback, self._state, request_id=request_id, turn_id=turn.bridge_id)
                assert card is not None
                self._requests[request_id] = callback
                await self._send_events(*events, card)
                return
        output = refuse_output(callback)
        refusal = {"output": output} if output is not None else {"error": {"message": "Bridge cannot show this request."}}
        try:
            await self._reply(callback, refusal)
        except AcpError as exc:
            logger.info("Vibe did not take a refusal: %s", exc)

    async def _reply(self, callback: dict[str, Any], result: dict[str, Any]) -> None:
        assert self._client is not None
        params = {
            "sessionId": callback.get("sessionId") or self.harness_session_id,  # a subagent's request belongs to the subagent
            "result": {"callbackId": callback["callbackId"], **result},
        }
        await self._client.call("callback/result", params, timeout=ANSWER_TIMEOUT)

    async def _cannot_show(self, what: str, raw: Any) -> None:
        if self._ready:
            text = f"Vibe asked for something Bridge cannot show, so it was refused: {what}"
            await self._send_events(Event("error", {"message": text, "raw": raw}, turn_id=self._turn_id()))

    async def _withdraw(self, callback_id: str) -> None:
        """Close the card of a request Vibe took back. The request itself may still be on its way to being shown."""
        self._closed_callbacks.add(callback_id)
        for request_id, callback in list(self._requests.items()):
            if str(callback["callbackId"]) == callback_id:
                self._requests.pop(request_id)
                await self._send_events(self._card_closed(request_id, self._turn_id()))

    def _card_closed(self, request_id: str, turn_id: str | None) -> Event:
        return Event("request_closed", {"request_id": request_id, "outcome": "lost", "by": "auto"}, turn_id=turn_id)

    async def answer(self, request_id: str, answer: dict[str, Any]) -> None:
        self._check_alive()
        callback = self._requests.pop(request_id, None)
        if callback is None:
            raise AdapterError("That request is no longer open.")
        try:
            await self._reply(callback, {"output": callback_output(callback, answer)})
        except AcpError as exc:
            await self._send_events(self._card_closed(request_id, self._turn_id()))
            raise AdapterError(f"That request is no longer open. ({exc})") from exc

    # ---- ending ----

    async def _on_exit(self, returncode: int | None) -> None:
        await self._fail(f"Vibe exited unexpectedly (code {returncode}).")

    async def _fail(self, message: str) -> None:
        """End the session, and everything it runs, with a card saying why."""
        if self._dead:
            return
        self._dead = True
        if self._client is not None:
            self._client.end_all()
        turn = self._turn
        if turn is not None:
            turn.messages.append(message)
            await self._finish(turn, "failed", None)
            return
        self._requests.clear()
        if self._ready:  # before that, open() reports the problem
            await self._send_events(Event("error", {"message": message}), Event("turn_done", {"ended": "failed"}))

    async def close(self) -> None:
        self._dead = True
        self._requests.clear()
        turn, self._turn = self._turn, None
        if turn is not None and self._ready:  # cut off, so its cost is not known, but it did run
            await self._send_events(Event("usage", self._usage(turn, "interrupted", None), turn_id=turn.bridge_id))
        self._closed = True
        current = asyncio.current_task()
        for task in list(self._tasks):
            if task is not current:
                task.cancel()
        if self._client is not None:
            await self._client.close()

    # ---- helpers ----

    async def _call(self, method: str, timeout: float, **params: Any) -> dict[str, Any]:
        assert self._client is not None
        return await self._client.call(method, {"sessionId": self.harness_session_id, **params}, timeout=timeout)

    def _check_alive(self) -> None:
        if self._dead:
            raise AdapterError("This Vibe session is no longer running.")

    def _turn_id(self) -> str | None:
        return self._turn.bridge_id if self._turn is not None else None

    async def _send_events(self, *events: Event) -> None:
        """Emit these together, so nothing else comes between them."""
        async with self._emit_lock:
            for event in events:
                if not self._closed:
                    await self._emit(event)

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)


class VibeAdapter:
    name = "vibe"

    def __init__(self, argv: list[str], data_dir: Path, limits: AllowanceReader | None = None) -> None:
        self._argv = list(argv)
        self._data_dir = Path(data_dir)
        self._limits = limits

    def capabilities(self) -> Capabilities:
        return Capabilities(images=True, deny_note=False, app_rules=False)

    def options_signature(self) -> str | None:
        """Identify the installed Vibe and its settings, so the model list is refreshed when either changes."""
        parts: list[str] = []
        for path in (Path(self._argv[0]), vibe_home() / "config.toml"):
            try:
                st = path.stat()
            except OSError:
                continue
            parts.append(f"{path}|{st.st_size}|{st.st_mtime_ns}")
        return "\n".join(parts) or None

    async def list_sessions(self, folder: Path) -> list[SessionInfo]:
        return []

    async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit: Emit) -> VibeAdapterSession:
        session = VibeAdapterSession(Path(folder), emit, self._limits)
        try:
            await session.open(self._argv, self._data_dir, options, resume_id)
        except Exception as exc:
            await session.close()
            if isinstance(exc, AdapterError):
                raise
            raise AdapterError(str(exc)) from exc
        except BaseException:
            await session.close()
            raise
        return session

    async def probe_options(self, folder: Path) -> list[dict[str, Any]]:
        """Picker options from Vibe's own settings. Opens no session."""
        client: VibeClient | None = None
        try:
            env = session_env(read_user_config(vibe_home()), os.environ, self._data_dir / "vibe" / "agents", None)
            client = VibeClient(self._argv, Path(folder), ignore, refuse_request, ignore, env=env)
            await start_server(client)
            view = _dict((await client.call("config/read", {"cwd": str(folder)}, timeout=SETUP_TIMEOUT)).get("config"))
            model, effort = choose(view, None, None)
            return picker_options(view.get("models"), model=model, effort=effort, mode=DEFAULT_MODE)
        except (AcpError, ValueError) as exc:
            raise AdapterError(str(exc)) from exc
        finally:
            if client is not None:
                await client.close()


def resolve_vibe_argv(path: str) -> list[str]:
    return [path]
