"""Pure mapping between opencode ACP payloads and Bridge events, plus the Go cost tracker."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bridge.events import Event

COMPACT_COMMAND: dict[str, str] = {
    "name": "compact",
    "description": "Compact the conversation (summarise history)",
}

GO_MODEL_PREFIX = "opencode-go/"

_OPTION_LABELS: dict[str, str] = {"model": "Model", "effort": "Effort", "mode": "Mode"}
_EFFORT_LABELS: dict[str, str] = {"xhigh": "Extra High"}

_STATUS_MAP: dict[str, str] = {
    "pending": "running",
    "in_progress": "running",
    "running": "running",
    "completed": "done",
    "done": "done",
    "failed": "failed",
    "error": "failed",
    "cancelled": "failed",
    "canceled": "failed",
}
_TERMINAL = frozenset({"completed", "done", "failed", "error", "cancelled", "canceled"})

_KIND_TO_SHAPE: dict[str, str] = {"read": "read", "edit": "edit", "execute": "command"}


@dataclass
class _Held:
    title: str
    kind: str
    input: dict[str, Any]
    replayed: bool


@dataclass
class OpencodeMapState:
    held: dict[str, _Held] = field(default_factory=dict)
    started: set[str] = field(default_factory=set)
    tool_names: dict[str, str] = field(default_factory=dict)
    workdirs: dict[str, str] = field(default_factory=dict)  # the folder that a step's command runs in, where it names one
    task_ran: bool = False
    latest_commands: list[dict[str, str]] = field(default_factory=list)
    latest_options: list[dict[str, Any]] = field(default_factory=list)
    effort_choices_by_model: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    _msg_seq: int = 0
    _anon_text_id: str | None = None
    _anon_thought_id: str | None = None

    def next_anon_id(self, prefix: str) -> str:
        self._msg_seq += 1
        return f"opencode-{prefix}-{self._msg_seq}"


def _opt_int(mapping: dict[str, Any], key: str) -> int | None:
    val = mapping.get(key)
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def options_from_config_options(
    config_options: list[dict[str, Any]],
    effort_choices_by_model: dict[str, list[dict[str, str]]] | None = None,
) -> list[dict[str, Any]]:
    """Map ACP configOptions to Bridge picker options (same shape as agy's)."""
    mapped: list[dict[str, Any]] = []
    for item in config_options if isinstance(config_options, list) else []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("id") or "")
        if not name:
            continue
        choices: list[dict[str, str]] = []
        for raw in item.get("options") or []:
            if not isinstance(raw, dict) or raw.get("value") is None:
                continue
            val = str(raw["value"])
            if name == "effort":
                lbl = _EFFORT_LABELS.get(val, val.capitalize())
            else:
                lbl = str(raw.get("name") or raw.get("label") or val)
            choices.append({"value": val, "label": lbl})
        mapped.append(
            {
                "name": name,
                "label": _OPTION_LABELS.get(name) or str(item.get("name") or name),
                "value": str(item.get("currentValue") or ""),
                "choices": choices,
                "midsession": True,
            }
        )

    model_opt = next((o for o in mapped if o["name"] == "model"), None)
    effort_opt = next((o for o in mapped if o["name"] == "effort"), None)
    if effort_opt is not None:
        merged = {k: list(v) for k, v in (effort_choices_by_model or {}).items()}
        cur_model = model_opt["value"] if model_opt else ""
        if cur_model and effort_opt["choices"]:
            merged[cur_model] = list(effort_opt["choices"])
        if merged:
            effort_opt["choices_by_model"] = merged
    return mapped


def _meaningful_input(raw_input: Any) -> bool:
    """True when rawInput carries more than opencode's placeholder (empty or cwd only)."""
    return isinstance(raw_input, dict) and bool(set(raw_input) - {"cwd"})


def _shape(kind: str) -> str:
    return _KIND_TO_SHAPE.get(kind, "other")


def _extract_output_and_diff(
    update: dict[str, Any],
) -> tuple[str | None, dict[str, Any] | None]:
    parts: list[str] = []
    diff: dict[str, Any] | None = None
    content = update.get("content")
    if isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "diff":
                diff = {"path": str(item.get("path") or "")}
                if item.get("oldText") is not None:
                    diff["old_text"] = str(item["oldText"])
                if item.get("newText") is not None:
                    diff["new_text"] = str(item["newText"])
            elif itype == "content" and isinstance(item.get("content"), dict):
                inner = item["content"]
                if inner.get("type") == "text" and inner.get("text") is not None:
                    parts.append(str(inner["text"]))
                elif inner.get("type") == "image":
                    parts.append("[image]")
    if not parts:
        raw_out = update.get("rawOutput")
        if isinstance(raw_out, str) and raw_out:
            parts.append(raw_out)
        elif isinstance(raw_out, dict):
            out = raw_out.get("output")
            if isinstance(out, str) and out:
                parts.append(out)
    return ("\n".join(parts) if parts else None), diff


def _start_event(
    state: OpencodeMapState,
    tool_id: str,
    *,
    name: str,
    title: str,
    kind: str,
    raw_input: dict[str, Any],
    turn_id: str | None,
    replayed: bool,
) -> Event:
    state.started.add(tool_id)
    state.held.pop(tool_id, None)
    if name == "task":
        state.task_ran = True
    if isinstance(raw_input.get("workdir"), str):
        state.workdirs[tool_id] = raw_input["workdir"]
    return Event(
        "tool_started",
        {
            "tool_id": tool_id,
            "name": name,
            "title": title,
            "shape": _shape(kind),
            "input": dict(raw_input),
        },
        turn_id=turn_id,
        replayed=replayed,
    )


def _update_event(
    update: dict[str, Any], tool_id: str, turn_id: str | None, replayed: bool
) -> Event | None:
    raw_status = str(update.get("status") or "in_progress").lower()
    output, diff = _extract_output_and_diff(update)
    data: dict[str, Any] = {
        "tool_id": tool_id,
        "status": _STATUS_MAP.get(raw_status, "running"),
    }
    if output is not None:
        data["output"] = output
    if diff is not None:
        data["diff"] = diff
    exit_code = _exit_code(update.get("rawOutput")) if raw_status in _TERMINAL else None
    if exit_code is not None:
        data["exit"] = exit_code
    return Event("tool_updated", data, turn_id=turn_id, replayed=replayed)


def _exit_code(raw_output: Any) -> int | None:
    """How a command ended. opencode calls each one "completed" that came to its end, whatever its exit code."""
    metadata = raw_output.get("metadata") if isinstance(raw_output, dict) else None
    code = metadata.get("exit") if isinstance(metadata, dict) else None
    return code if isinstance(code, int) and not isinstance(code, bool) else None


def _handle_tool_call(
    update: dict[str, Any], state: OpencodeMapState, turn_id: str | None, replayed: bool
) -> list[Event]:
    tool_id = str(update.get("toolCallId") or "")
    if tool_id in state.started:
        ev = _update_event(update, tool_id, turn_id, replayed)
        return [ev] if ev else []
    title = str(update.get("title") or "")
    kind = str(update.get("kind") or "")
    raw_input = update.get("rawInput") if isinstance(update.get("rawInput"), dict) else {}
    prior = state.held.get(tool_id)
    name = prior.title if prior else title
    state.tool_names.setdefault(tool_id, name)
    if replayed and _meaningful_input(raw_input):
        return [
            _start_event(
                state, tool_id, name=name, title=title or name, kind=kind,
                raw_input=raw_input, turn_id=turn_id, replayed=replayed,
            )
        ]
    held_input = raw_input if raw_input or prior is None else prior.input
    state.held[tool_id] = _Held(name, kind or (prior.kind if prior else ""), held_input, replayed)
    return []


def _handle_tool_call_update(
    update: dict[str, Any], state: OpencodeMapState, turn_id: str | None, replayed: bool
) -> list[Event]:
    tool_id = str(update.get("toolCallId") or "")
    held = state.held.get(tool_id)
    events: list[Event] = []
    if held is not None and tool_id not in state.started:
        raw_input = update.get("rawInput")
        use_input = raw_input if isinstance(raw_input, dict) and raw_input else held.input
        raw_status = str(update.get("status") or "").lower()
        title = str(update.get("title") or "") if raw_status == "in_progress" else ""
        events.append(
            _start_event(
                state, tool_id, name=held.title, title=title or held.title,
                kind=str(update.get("kind") or held.kind), raw_input=use_input,
                turn_id=turn_id, replayed=held.replayed or replayed,
            )
        )
        output, diff = _extract_output_and_diff(update)
        if raw_status in _TERMINAL or output is not None or diff is not None:
            ev = _update_event(update, tool_id, turn_id, replayed)
            if ev:
                events.append(ev)
        return events
    ev = _update_event(update, tool_id, turn_id, replayed)
    return [ev] if ev else []


def flush_held(state: OpencodeMapState, *, turn_id: str | None) -> list[Event]:
    """Emit tool_started for every held tool call (turn end or process exit)."""
    events: list[Event] = []
    for tool_id, held in list(state.held.items()):
        events.append(
            _start_event(
                state, tool_id, name=held.title, title=held.title, kind=held.kind,
                raw_input=held.input, turn_id=turn_id, replayed=held.replayed,
            )
        )
    return events


def _text_event(
    kind: str, update: dict[str, Any], state: OpencodeMapState, turn_id: str | None,
    replayed: bool,
) -> Event:
    content = update.get("content")
    if not (isinstance(content, dict) and content.get("type") == "text"):
        return Event(
            "error",
            {"message": f"Unsupported {update.get('sessionUpdate')} content", "raw": update},
            turn_id=turn_id,
            replayed=replayed,
        )
    text = str(content.get("text") or "")
    raw_mid = update.get("messageId")
    attr = "_anon_text_id" if kind == "text" else "_anon_thought_id"
    if isinstance(raw_mid, str) and raw_mid:
        msg_id = raw_mid
        setattr(state, attr, None)
    else:
        if getattr(state, attr) is None:
            setattr(state, attr, state.next_anon_id(kind))
        msg_id = getattr(state, attr)
    return Event(kind, {"text": text, "message_id": msg_id}, turn_id=turn_id, replayed=replayed)


def map_update(
    update: dict[str, Any], state: OpencodeMapState, *, turn_id: str | None, replayed: bool
) -> list[Event]:
    kind = update.get("sessionUpdate")
    if kind != "agent_message_chunk":
        state._anon_text_id = None
    if kind != "agent_thought_chunk":
        state._anon_thought_id = None

    if kind == "agent_message_chunk":
        return [_text_event("text", update, state, turn_id, replayed)]
    if kind == "agent_thought_chunk":
        return [_text_event("thinking", update, state, turn_id, replayed)]

    if kind == "user_message_chunk":
        content = update.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            block: dict[str, Any] = {"type": "text", "text": str(content.get("text") or "")}
        elif isinstance(content, dict) and content.get("type") == "image":
            block = {
                "type": "image",
                "media_type": str(content.get("mimeType") or "image/png"),
                "data": str(content.get("data") or ""),
            }
        else:
            return []
        return [Event("user_message", {"blocks": [block]}, turn_id=turn_id, replayed=replayed)]

    if kind == "tool_call":
        return _handle_tool_call(update, state, turn_id, replayed)
    if kind == "tool_call_update":
        return _handle_tool_call_update(update, state, turn_id, replayed)

    if kind == "usage_update":
        used = _opt_int(update, "used")
        size = _opt_int(update, "size")
        if used is not None and used > 0 and size is not None:
            return [Event("context", {"used": used, "size": size}, turn_id=turn_id, replayed=replayed)]
        return []

    if kind == "available_commands_update":
        cmds: list[dict[str, str]] = []
        for entry in update.get("availableCommands") or []:
            if not isinstance(entry, dict):
                continue
            cname = str(entry.get("name") or "").lstrip("/")
            if not cname:
                continue
            hint = ""
            if isinstance(entry.get("input"), dict):
                hint = str(entry["input"].get("hint") or "")
            cmds.append(
                {"name": cname, "description": str(entry.get("description") or ""), "hint": hint}
            )
        if not any(c["name"] == COMPACT_COMMAND["name"] for c in cmds):
            cmds.append(dict(COMPACT_COMMAND))
        state.latest_commands = cmds
        return [Event("commands", {"commands": cmds}, turn_id=turn_id, replayed=replayed)]

    if kind == "config_option_update":
        opts = options_from_config_options(
            update.get("configOptions") or [], state.effort_choices_by_model
        )
        state.latest_options = opts
        for item in opts:
            if item["name"] == "effort" and isinstance(item.get("choices_by_model"), dict):
                state.effort_choices_by_model = dict(item["choices_by_model"])
        return [Event("options", {"options": opts}, turn_id=turn_id, replayed=replayed)]

    if kind == "current_mode_update":
        mode_id = update.get("currentModeId")
        if isinstance(mode_id, str) and mode_id and state.latest_options:
            changed = any(
                o["name"] == "mode" and o["value"] != mode_id for o in state.latest_options
            )
            state.latest_options = [
                {**o, "value": mode_id} if o["name"] == "mode" else o
                for o in state.latest_options
            ]
            if changed:
                return [
                    Event("options", {"options": state.latest_options}, turn_id=turn_id,
                          replayed=replayed)
                ]
        return []

    if kind == "session_info_update":
        title = update.get("title")
        if isinstance(title, str) and title:
            return [Event("title", {"title": title}, turn_id=turn_id, replayed=replayed)]
        return []

    return [
        Event(
            "error",
            {"message": f"Unknown ACP sessionUpdate: {kind!r}", "raw": update},
            turn_id=turn_id,
            replayed=replayed,
        )
    ]


def permission_request_event(
    params: dict[str, Any], state: OpencodeMapState, *, request_id: str, turn_id: str | None
) -> Event:
    tool_call = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    raw = tool_call.get("rawInput") if isinstance(tool_call.get("rawInput"), dict) else {}
    call_id = str(tool_call.get("toolCallId") or "")
    tool: dict[str, Any] = {
        "name": state.tool_names.get(call_id) or "opencode",
        "shape": "other",
        "raw": dict(raw),
    }
    command = raw.get("command")
    if isinstance(command, str):
        tool["shape"] = "command"
        tool["command"] = command
        if state.workdirs.get(call_id):
            tool["workdir"] = state.workdirs[call_id]
    elif isinstance(raw.get("filepath"), str):
        tool["path"] = raw["filepath"]
    details: dict[str, Any] = {}
    directories = raw.get("directories")
    if isinstance(directories, list) and directories and all(isinstance(d, str) and d for d in directories):
        details["reason"] = "Access outside the project folder: " + ", ".join(directories)
        patterns = raw.get("patterns")
        if (tool["name"] == "bash" and isinstance(command, str) and command.strip()
                and isinstance(patterns, list) and patterns and all(isinstance(p, str) and p for p in patterns)):
            details["remember_exact"] = True
    elif tool["name"] == "read" and tool.get("path") and raw.get("parentDir"):
        details["reason"] = "Read outside the project folder."
        details["remember_exact"] = True
    return Event(
        "request_opened",
        {
            "request_id": request_id,
            "kind": "permission",
            "answer_by": "request",
            "tool": tool,
            **details,
            "outside_sandbox": False,
        },
        turn_id=turn_id,
    )


def permission_outcome(answer: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]:
    """ACP result for session/request_permission. Never picks an "always" option."""
    cancelled = {"outcome": {"outcome": "cancelled"}}
    if answer.get("cancelled"):
        return cancelled
    wanted = "allow_once" if answer.get("allow") else "reject_once"
    for opt in options if isinstance(options, list) else []:
        if (
            isinstance(opt, dict)
            and opt.get("kind") == wanted
            and opt.get("optionId") is not None
        ):
            return {"outcome": {"outcome": "selected", "optionId": opt["optionId"]}}
    return cancelled


class CostTracker:
    """Per-turn Go cost from opencode's running session total (spec: baseline rules)."""

    def __init__(self, baseline: float | None = 0.0) -> None:
        self.baseline = baseline
        self.observed: float | None = None
        self._in_turn = False
        self._model = ""
        self._task = False

    def begin_turn(self, model: str) -> None:
        self._in_turn = True
        self._model = model
        self._task = False
        self.observed = None

    def observe(self, amount: float) -> None:
        if self._in_turn:
            self.observed = amount
        else:
            self.baseline = amount

    def note_task(self) -> None:
        self._task = True

    def end_turn(self, stop_reason: str | None) -> dict[str, Any]:
        dollars: float | None = None
        if (
            stop_reason == "end_turn"
            and self._model.startswith(GO_MODEL_PREFIX)
            and not self._task
            and self.baseline is not None
            and self.observed is not None
            and self.observed >= self.baseline
        ):
            dollars = self.observed - self.baseline
        self.baseline = self.observed  # None when nothing was measured this turn
        self._in_turn = False
        return {
            "model": self._model,
            "input": None,
            "output": None,
            "cache_read": None,
            "cache_write": None,
            "thinking": None,
            "dollars": dollars,
            "dollars_source": "unknown" if dollars is None else "subscription",
            "cost_total": self.baseline,
        }
