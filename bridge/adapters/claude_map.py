"""Pure mapping between Claude Code SDK / wire messages and Bridge events."""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    AssistantMessage,
    ConversationResetMessage,
    RateLimitEvent,
    ResultMessage,
    ServerToolResultBlock,
    ServerToolUseBlock,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

from bridge.events import Event
from bridge.toolserver import SERVER_NAME

ALLOWED_MODES: tuple[tuple[str, str], ...] = (
    ("default", "Default"),
    ("acceptEdits", "Accept edits"),
    ("auto", "Auto"),
    ("plan", "Plan"),
)
ALLOWED_MODE_VALUES: frozenset[str] = frozenset(v for v, _ in ALLOWED_MODES)

DEFAULT_TERMINAL_ONLY: tuple[str, ...] = (
    "doctor",
    "color",
    "focus",
    "reload-plugins",
)

_EFFORT_ORDER: tuple[tuple[str, str], ...] = (
    ("low", "Low"),
    ("medium", "Medium"),
    ("high", "High"),
    ("xhigh", "XHigh"),
    ("max", "Max"),
)
_EFFORT_LABELS: dict[str, str] = dict(_EFFORT_ORDER)

_COMMAND_TOOLS = frozenset({"Bash", "PowerShell"})
_EDIT_TOOLS = frozenset({"Write", "Edit", "NotebookEdit"})
_READ_TOOLS = frozenset({"Read"})

DEFERRING_TASK_TYPES: frozenset[str] = frozenset(
    {"local_agent", "local_workflow", "remote_agent", "in_process_teammate"}
)
TERMINAL_TASK_STATUSES: frozenset[str] = frozenset(
    {"completed", "failed", "stopped", "killed"}
)

_IGNORED_SYSTEM_SUBTYPES = frozenset(
    {
        "hook_started",
        "hook_response",
        "hook_progress",
        "thinking_tokens",
        "compact_boundary",
        "task_progress",
        "permission_check_status",
        "vcs_state_changed",
        "session_metadata",
        "code_change_published",
        # The denied tool's own failed result already carries the same text.
        "permission_denied",
    }
)

# What a used-up plan limit is called, by Claude Code's `rateLimitType`.
_LIMIT_NAMES = {
    "five_hour": "5-hour limit",
    "seven_day": "weekly limit",
    "seven_day_opus": "weekly Opus limit",
    "seven_day_sonnet": "weekly Sonnet limit",
}

_OWN_TOOLS = f"mcp__{SERVER_NAME}__"

_KNOWN_STREAM_EVENTS = frozenset(
    {
        "message_start",
        "content_block_start",
        "content_block_delta",
        "content_block_stop",
        "message_delta",
        "message_stop",
        "ping",
    }
)


@dataclass
class MapState:
    prev_total_cost: float = 0.0
    prev_model_usage: dict[str, dict[str, Any]] = field(default_factory=dict)
    server_info: dict[str, Any] | None = None
    # Latest `commands_changed` list; None until the CLI sends one.
    live_commands: list[Any] | None = None
    current_options: dict[str, str] = field(default_factory=dict)
    last_model: str = ""
    session_id: str | None = None
    terminal_slash_commands: list[str] = field(default_factory=list)
    stream_msg_id: dict[str | None, str] = field(default_factory=dict)
    streamed_text_ids: set[str] = field(default_factory=set)
    streamed_thinking_ids: set[str] = field(default_factory=set)
    tool_names: dict[str, str] = field(default_factory=dict)
    tool_inputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    saw_interrupt: bool = False
    interrupt_requested: bool = False
    pending_history_clear: str | None = None
    session_state: str | None = None
    inflight_tasks: set[str] = field(default_factory=set)
    open_tasks: dict[str, dict[str, Any]] = field(default_factory=dict)  # task id -> its `task_started`
    task_statuses: dict[str, str] = field(default_factory=dict)
    # A used-up plan limit, this turn: what has been said, whether requests are refused for it, and Claude Code's own words about it.
    limits_said: set[tuple[Any, ...]] = field(default_factory=set)
    limit_refused: bool = False
    limit_words: set[str] = field(default_factory=set)


def normalise_tool(name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    raw = dict(tool_input) if isinstance(tool_input, dict) else {}
    if name in _COMMAND_TOOLS:
        out: dict[str, Any] = {"name": name, "shape": "command", "raw": raw}
        cmd = raw.get("command")
        if isinstance(cmd, str):
            out["command"] = cmd
        return out
    if name in _EDIT_TOOLS:
        out = {"name": name, "shape": "edit", "raw": raw}
        path = raw.get("file_path") or raw.get("notebook_path") or raw.get("path")
        if isinstance(path, str):
            out["path"] = path
        return out
    if name in _READ_TOOLS:
        out = {"name": name, "shape": "read", "raw": raw}
        path = raw.get("file_path") or raw.get("path")
        if isinstance(path, str):
            out["path"] = path
        return out
    return {"name": name, "shape": "other", "raw": raw}


def match_model_choice(info: dict[str, Any] | None, model_name: str) -> str:
    """Resolve a full model ID (e.g. 'claude-haiku-5-5') to its server_info choice value."""
    if not model_name or not isinstance(info, dict):
        return model_name
    models = info.get("models")
    if not isinstance(models, list):
        return model_name
    for entry in models:
        if isinstance(entry, dict) and entry.get("value") == model_name:
            return model_name
    # Prefer a non-"default" alias whose resolvedModel matches
    fallback: str | None = None
    for entry in models:
        if isinstance(entry, dict) and entry.get("resolvedModel") == model_name:
            val = str(entry.get("value") or "")
            if val and val != "default":
                return val
            if val:
                fallback = val
    return fallback or model_name


def options_from_server_info(
    info: dict[str, Any], current: dict[str, str]
) -> list[dict[str, Any]]:
    models_raw = info.get("models") if isinstance(info, dict) else None
    model_entries = [m for m in (models_raw or []) if isinstance(m, dict) and m.get("value")]
    model_choices = [
        {"value": str(m["value"]), "label": str(m.get("displayName") or m["value"])}
        for m in model_entries
    ]

    raw_model = current.get("model") or ""
    model_value = match_model_choice(info, raw_model) if raw_model else ""
    if not model_value and model_choices:
        model_value = model_choices[0]["value"]

    # Effort levels: prefer the selected model's supportedEffortLevels, else union/standard
    effort_levels: list[str] = []
    selected_entry = next(
        (m for m in model_entries if str(m.get("value")) == model_value), None
    )
    if selected_entry and isinstance(selected_entry.get("supportedEffortLevels"), list):
        effort_levels = [str(lv) for lv in selected_entry["supportedEffortLevels"]]
    if not effort_levels:
        seen: set[str] = set()
        for m in model_entries:
            for lv in m.get("supportedEffortLevels") or []:
                s = str(lv)
                if s not in seen:
                    seen.add(s)
                    effort_levels.append(s)
    if not effort_levels:
        effort_levels = [v for v, _ in _EFFORT_ORDER]

    effort_choices = [
        {"value": lv, "label": _EFFORT_LABELS.get(lv, lv.capitalize())}
        for lv in effort_levels
    ]
    effort_by_model: dict[str, list[dict[str, str]]] = {}
    for m in model_entries:
        supported = m.get("supportedEffortLevels")
        if isinstance(supported, list) and supported:
            effort_by_model[str(m["value"])] = [
                {"value": str(lv), "label": _EFFORT_LABELS.get(str(lv), str(lv).capitalize())}
                for lv in supported
            ]
    effort_value = current.get("effort") or ("high" if "high" in effort_levels else effort_levels[0])

    cur_mode = current.get("mode") or "auto"
    mode_value = cur_mode if cur_mode in ALLOWED_MODE_VALUES else "auto"
    mode_choices = [{"value": v, "label": lbl} for v, lbl in ALLOWED_MODES]

    effort_opt: dict[str, Any] = {
        "name": "effort",
        "label": "Effort",
        "value": effort_value,
        "choices": effort_choices,
        "midsession": False,
    }
    if effort_by_model:
        effort_opt["choices_by_model"] = effort_by_model

    return [
        {
            "name": "model",
            "label": "Model",
            "value": model_value,
            "choices": model_choices,
            "midsession": True,
        },
        effort_opt,
        {
            "name": "mode",
            "label": "Mode",
            "value": mode_value,
            "choices": mode_choices,
            "midsession": True,
        },
    ]


def commands_from_server_info(
    info: dict[str, Any], terminal_only: list[str] | tuple[str, ...]
) -> list[dict[str, str]]:
    dropped = {str(name).lstrip("/") for name in terminal_only}
    raw_cmds = info.get("commands") if isinstance(info, dict) else None
    result: list[dict[str, str]] = []
    for item in raw_cmds or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").lstrip("/")
        if not name or name in dropped:
            continue
        desc = str(item.get("menuDescription") or item.get("description") or "")
        hint = str(item.get("argumentHint") or "")
        result.append({"name": name, "description": desc, "hint": hint})
    return result


def blocks_to_claude_content(
    blocks: list[dict[str, Any]],
) -> str | list[dict[str, Any]]:
    """Convert Bridge blocks into a Claude SDK prompt string or content-block list."""
    text_parts: list[str] = []
    file_lines: list[str] = []
    image_blocks: list[dict[str, Any]] = []

    for block in blocks:
        btype = block.get("type")
        if btype == "text":
            txt = str(block.get("text") or "")
            if txt:
                text_parts.append(txt)
        elif btype == "file":
            path = str(block.get("path") or "")
            if path:
                file_lines.append(f"Attached file: {path}")
        elif btype == "image":
            image_blocks.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": str(block.get("media_type") or "image/png"),
                        "data": str(block.get("data") or ""),
                    },
                }
            )

    combined = "\n".join([*text_parts, *file_lines])
    if not image_blocks:
        return combined

    content: list[dict[str, Any]] = []
    if combined:
        content.append({"type": "text", "text": combined})
    content.extend(image_blocks)
    return content


def _tool_title(name: str, norm: dict[str, Any]) -> str:
    shape = norm.get("shape")
    if shape == "command" and norm.get("command"):
        lines = str(norm["command"]).strip().splitlines()
        if lines:
            cmd = lines[0]
            if len(cmd) > 80:
                cmd = cmd[:77] + "..."
            return f"{name}: {cmd}"
    if shape in {"edit", "read"} and norm.get("path"):
        return f"{name} {Path(str(norm['path'])).name}"
    return name


def _triage_step(tool: str, given: dict[str, Any]) -> str | None:
    """The title of a call to one of the triage's tools (ON-047)."""
    if tool == "look_at_tasks":
        tasks, place = given.get("tasks"), given.get("place")
        if isinstance(tasks, list) and tasks:
            return f"Read {'task' if len(tasks) == 1 else 'tasks'} {', '.join(map(str, tasks))}"
        return "Look at the tasks" if not place else "Look at all tasks" if str(place).lower() == "all" else f"Look at the tasks in {place}"
    if tool == "offer_chat":
        return f"Offer a chat with {given['model']}" if given.get("model") else "Offer a chat"
    return {"look_at_computer": "Look at the computer", "note_tasks": "Put the tasks in order", "offer_sorting": "Offer to sort tasks"}.get(tool)


def _own_tool_step(name: str, tool_input: dict[str, Any]) -> tuple[str, str] | None:
    """Name and title of a call to Bridge's own tool server; None for any other tool."""
    if not name.startswith(_OWN_TOOLS):
        return None
    of_triage = _triage_step(name.rsplit("__", 1)[-1], tool_input)
    if of_triage is not None:
        return "Triage", of_triage
    if name.endswith("__helper_result"):
        return "Helper", "Wait for the answer"
    model = tool_input.get("model")
    if name.endswith("__give_work"):
        return "Helper", f"Give work to {model or 'a helper'}"
    if name.endswith("__use_for_this_chat"):
        return "Helper", "End the arrangement" if tool_input.get("off") else f"Let {model or 'a model'} do the coding work"
    return "Helper", f"Ask {model or 'a model'}"


def _format_tool_output(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        if content.startswith("data:image/"):
            return "[image]"
        return content
    if isinstance(content, dict):
        if content.get("type") == "image":
            return "[image]"
        if content.get("type") == "text":
            return str(content.get("text") or "")
        return str(content)
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict):
                itype = item.get("type")
                if itype == "image":
                    parts.append("[image]")
                elif itype == "text":
                    parts.append(str(item.get("text") or ""))
                else:
                    parts.append(str(item))
            elif isinstance(item, str):
                parts.append("[image]" if item.startswith("data:image/") else item)
            else:
                parts.append(str(item))
        return "\n".join(parts)
    return str(content)


def _build_diff(
    tool_id: str, tool_use_result: Any, state: MapState
) -> dict[str, Any] | None:
    if not isinstance(tool_use_result, dict):
        return None
    tool_name = state.tool_names.get(tool_id, "")
    has_patch = "structuredPatch" in tool_use_result
    if tool_name not in _EDIT_TOOLS and not has_patch:
        return None

    path = (
        tool_use_result.get("filePath")
        or state.tool_inputs.get(tool_id, {}).get("file_path")
        or state.tool_inputs.get(tool_id, {}).get("notebook_path")
        or ""
    )
    diff: dict[str, Any] = {"path": str(path)}

    if tool_use_result.get("content") is not None:
        if tool_use_result.get("originalFile") is not None:
            diff["old_text"] = str(tool_use_result["originalFile"])
        elif tool_use_result.get("type") == "create":
            diff["old_text"] = ""
        diff["new_text"] = str(tool_use_result["content"])
    elif (
        tool_use_result.get("oldString") is not None
        or tool_use_result.get("newString") is not None
    ):
        if tool_use_result.get("oldString") is not None:
            diff["old_text"] = str(tool_use_result["oldString"])
        if tool_use_result.get("newString") is not None:
            diff["new_text"] = str(tool_use_result["newString"])
    elif tool_use_result.get("originalFile") is not None:
        diff["old_text"] = str(tool_use_result["originalFile"])
    elif tool_use_result.get("type") == "create":
        diff["old_text"] = ""

    hunks = tool_use_result.get("structuredPatch")
    if isinstance(hunks, list) and hunks:
        diff["hunks"] = hunks

    return diff


def _map_limit(info: Any, turn_id: str | None, state: MapState) -> list[Event]:
    """A `rate_limit_event`: nothing while the limit is only near, and once a turn in plain words when it is used up."""
    if not isinstance(info, dict) or info.get("status") != "rejected":
        return []
    kind = info.get("rateLimitType")
    kind = kind if isinstance(kind, str) else None
    at = info.get("resetsAt")
    resets_at = at if isinstance(at, (int, float)) and not isinstance(at, bool) and 0 < at < 1e11 else None
    on_credits = info.get("isUsingOverage") is True  # the turn goes on, so what Claude says about errors is about something else
    state.limit_refused = state.limit_refused or not on_credits
    if (kind, resets_at, on_credits) in state.limits_said:
        return []
    state.limits_said.add((kind, resets_at, on_credits))
    if kind == "overage":
        message = "Your Claude usage credits are used up."
    else:
        message = f"Your Claude {_LIMIT_NAMES.get(kind, 'plan limit')} is used up."
    if on_credits:
        message += " Claude goes on with your usage credits."
    return [Event("error", {"message": message, "limit": {"type": kind, "resets_at": resets_at}}, turn_id=turn_id)]


def _map_stream_event(
    ev: dict[str, Any],
    api_message_id: str | None,
    parent_id: str | None,
    turn_id: str | None,
    state: MapState,
) -> list[Event]:
    ev_type = ev.get("type")
    if ev_type == "message_start":
        msg_obj = ev.get("message") or {}
        mid = msg_obj.get("id") or api_message_id
        if isinstance(mid, str) and mid:
            state.stream_msg_id[parent_id] = mid
        model = msg_obj.get("model")
        if parent_id is None and isinstance(model, str) and model and model != "<synthetic>":
            state.last_model = model
        return []

    if ev_type == "content_block_delta":
        delta = ev.get("delta") or {}
        dtype = delta.get("type")
        mid = api_message_id or state.stream_msg_id.get(parent_id) or f"m-{turn_id or '0'}"
        if dtype == "text_delta":
            chunk = delta.get("text") or ""
            if chunk:
                state.streamed_text_ids.add(mid)
                return [
                    Event(
                        "text",
                        {"text": chunk, "message_id": mid},
                        turn_id=turn_id,
                        parent_id=parent_id,
                    )
                ]
            return []
        if dtype == "thinking_delta":
            chunk = delta.get("thinking") or ""
            if chunk:
                state.streamed_thinking_ids.add(mid)
                return [
                    Event(
                        "thinking",
                        {"text": chunk, "message_id": mid},
                        turn_id=turn_id,
                        parent_id=parent_id,
                    )
                ]
            return []
        # input_json_delta, signature_delta, etc.
        return []

    if ev_type in _KNOWN_STREAM_EVENTS:
        return []

    return [
        Event(
            "error",
            {"message": f"Unrecognised Claude stream event: {ev_type!r}", "raw": ev},
            turn_id=turn_id,
            parent_id=parent_id,
        )
    ]


def _map_assistant(
    *,
    content_blocks: list[Any],
    model: str | None,
    message_id: str | None,
    parent_id: str | None,
    error: str | None,
    aborted: bool,
    turn_id: str | None,
    state: MapState,
) -> list[Event]:
    events: list[Event] = []
    if parent_id is None and model and model != "<synthetic>":
        state.last_model = model
    if aborted:
        state.saw_interrupt = True

    mid = message_id or f"m-{turn_id or '0'}"

    # After a refusal for a used-up limit Claude Code says so again, as an error and as a reply of its own. Once is enough.
    about_limit = error == "rate_limit" and state.limit_refused
    if error and not about_limit:
        events.append(
            Event(
                "error",
                {"message": f"Claude assistant error: {error}", "raw": {"error": error}},
                turn_id=turn_id,
                parent_id=parent_id,
            )
        )

    had_streamed_text = mid in state.streamed_text_ids
    had_streamed_thinking = mid in state.streamed_thinking_ids

    for block in content_blocks:
        if isinstance(block, TextBlock):
            btype, text = "text", block.text
        elif isinstance(block, ThinkingBlock):
            btype, text = "thinking", block.thinking
        elif isinstance(block, (ToolUseBlock, ServerToolUseBlock)):
            btype = "tool_use"
            tool_id, name, tool_input = block.id, block.name, block.input
        elif isinstance(block, (ToolResultBlock, ServerToolResultBlock)):
            btype = "tool_result"
            tr_id = block.tool_use_id
            tr_content = block.content
            tr_err = bool(getattr(block, "is_error", False))
        elif isinstance(block, dict):
            btype = str(block.get("type") or "")
            if btype == "text":
                text = str(block.get("text") or "")
            elif btype == "thinking":
                text = str(block.get("thinking") or "")
            elif btype in {"tool_use", "server_tool_use"}:
                btype = "tool_use"
                tool_id = str(block.get("id") or "")
                name = str(block.get("name") or "")
                tool_input = block.get("input") if isinstance(block.get("input"), dict) else {}
            elif btype in {"tool_result", "advisor_tool_result"}:
                btype = "tool_result"
                tr_id = str(block.get("tool_use_id") or "")
                tr_content = block.get("content")
                tr_err = bool(block.get("is_error"))
            else:
                continue
        else:
            continue

        if btype == "text":
            if about_limit:
                state.limit_words.add(text)
            elif not had_streamed_text and text:
                events.append(
                    Event(
                        "text",
                        {"text": text, "message_id": mid},
                        turn_id=turn_id,
                        parent_id=parent_id,
                    )
                )
        elif btype == "thinking":
            if not had_streamed_thinking and text:
                events.append(
                    Event(
                        "thinking",
                        {"text": text, "message_id": mid},
                        turn_id=turn_id,
                        parent_id=parent_id,
                    )
                )
        elif btype == "tool_use":
            norm = normalise_tool(name, tool_input)
            shown, title = _own_tool_step(name, tool_input) or (name, _tool_title(name, norm))
            state.tool_names[tool_id] = name
            state.tool_inputs[tool_id] = dict(tool_input)
            events.append(
                Event(
                    "tool_started",
                    {
                        "tool_id": tool_id,
                        "name": shown,
                        "title": title,
                        "shape": norm["shape"],
                        "input": dict(tool_input),
                    },
                    turn_id=turn_id,
                    parent_id=parent_id,
                )
            )
        elif btype == "tool_result":
            events.append(
                Event(
                    "tool_updated",
                    {
                        "tool_id": tr_id,
                        "status": "failed" if tr_err else "done",
                        "output": _format_tool_output(tr_content),
                    },
                    turn_id=turn_id,
                    parent_id=parent_id,
                )
            )

    if had_streamed_text:
        state.streamed_text_ids.discard(mid)
    if had_streamed_thinking:
        state.streamed_thinking_ids.discard(mid)

    return events


def _map_user(
    *,
    content: Any,
    parent_id: str | None,
    tool_use_result: Any,
    is_synthetic: bool,
    is_replay: bool,
    turn_id: str | None,
    state: MapState,
) -> list[Event]:
    if isinstance(content, str):
        if "[Request interrupted by user]" in content:
            state.saw_interrupt = True
        return []

    if not isinstance(content, list):
        return []

    tool_results: list[tuple[str, Any, bool]] = []
    for block in content:
        if isinstance(block, ToolResultBlock):
            tool_results.append((block.tool_use_id, block.content, bool(block.is_error)))
        elif isinstance(block, TextBlock):
            if "[Request interrupted by user]" in block.text:
                state.saw_interrupt = True
        elif isinstance(block, dict):
            btype = block.get("type")
            if btype == "tool_result":
                tool_results.append(
                    (
                        str(block.get("tool_use_id") or ""),
                        block.get("content"),
                        bool(block.get("is_error")),
                    )
                )
            elif btype == "text":
                if "[Request interrupted by user]" in str(block.get("text") or ""):
                    state.saw_interrupt = True

    if not tool_results:
        return []

    events: list[Event] = []
    for tool_id, raw_content, is_error in tool_results:
        data: dict[str, Any] = {
            "tool_id": tool_id,
            "status": "failed" if is_error else "done",
            "output": _format_tool_output(raw_content),
        }
        apply_result = len(tool_results) == 1 or (
            isinstance(tool_use_result, dict)
            and tool_use_result.get("filePath")
            == state.tool_inputs.get(tool_id, {}).get("file_path")
        )
        if apply_result:
            diff = _build_diff(tool_id, tool_use_result, state)
            if diff is not None:
                data["diff"] = diff
        events.append(
            Event("tool_updated", data, turn_id=turn_id, parent_id=parent_id)
        )
    return events


def _map_system(
    subtype: str, data: dict[str, Any], turn_id: str | None, state: MapState
) -> list[Event]:
    if subtype == "init":
        sid = data.get("session_id")
        if isinstance(sid, str) and sid:
            state.session_id = sid
        tsc = data.get("terminal_slash_commands")
        if isinstance(tsc, list):
            state.terminal_slash_commands = [str(c) for c in tsc]
        model = data.get("model")
        if isinstance(model, str) and model:
            state.last_model = model
        mode = data.get("permissionMode")
        if isinstance(mode, str) and mode in ALLOWED_MODE_VALUES:
            state.current_options["mode"] = mode
        return []

    if subtype == "status":
        mode = data.get("permissionMode")
        if isinstance(mode, str) and mode in ALLOWED_MODE_VALUES:
            state.current_options["mode"] = mode
            opts = options_from_server_info(state.server_info or {}, state.current_options)
            return [Event("options", {"options": opts}, turn_id=turn_id)]
        return []

    if subtype == "commands_changed":
        cmds = data.get("commands")
        info = state.server_info or {}
        if not isinstance(cmds, list) or cmds == info.get("commands"):
            return []
        state.live_commands = cmds
        state.server_info = {**info, "commands": cmds}
        listed = commands_from_server_info(state.server_info, state.terminal_slash_commands)
        return [Event("commands", {"commands": listed}, turn_id=turn_id)]

    if subtype == "session_title_changed":
        title = data.get("title")
        sid = data.get("session_id")
        if not isinstance(title, str) or not title.strip():
            return []
        if sid and state.session_id and sid != state.session_id:
            return []  # a late frame for the conversation before /clear
        return [Event("title", {"title": " ".join(title.split())}, turn_id=turn_id)]

    if subtype == "session_state_changed":
        st_val = data.get("state")
        if isinstance(st_val, str) and st_val:
            state.session_state = st_val
        return []

    if subtype == "task_started":
        task_id = data.get("task_id")
        task_type = data.get("task_type")
        if (
            isinstance(task_id, str)
            and task_id
            and task_type in DEFERRING_TASK_TYPES
        ):
            state.inflight_tasks.add(task_id)
        return _task_started(data, turn_id, state)

    if subtype == "task_notification":
        task_id = data.get("task_id")
        if isinstance(task_id, str) and task_id:
            state.inflight_tasks.discard(task_id)
        return _task_ended(str(task_id), data, turn_id, state)

    if subtype == "background_tasks_changed":
        # Not every task that ends says so itself. This list is what still runs.
        running = {str(t.get("task_id")) for t in data.get("tasks") or [] if isinstance(t, dict)}
        gone = [task_id for task_id, task in state.open_tasks.items() if task["background"] and task_id not in running]
        return [event for task_id in gone for event in _task_ended(task_id, {}, turn_id, state)]

    if subtype == "task_updated":
        task_id = data.get("task_id")
        patch = data.get("patch")
        status = patch.get("status") if isinstance(patch, dict) else data.get("status")
        if (
            isinstance(task_id, str)
            and task_id
            and status in TERMINAL_TASK_STATUSES
        ):
            state.inflight_tasks.discard(task_id)
            state.task_statuses[task_id] = status
        task = state.open_tasks.get(str(task_id))
        if task is not None and not task["background"] and isinstance(patch, dict) and patch.get("is_backgrounded"):
            task["background"] = True  # it outlasted its time limit, or the model was told to go on without it
            return [Event("task_started", dict(task), turn_id=turn_id)]
        return []

    if subtype in _IGNORED_SYSTEM_SUBTYPES:
        return []

    if subtype == "mirror_error":
        return [
            Event(
                "error",
                {"message": str(data.get("error") or "Session mirror error"), "raw": data},
                turn_id=turn_id,
            )
        ]

    return [
        Event(
            "error",
            {
                "message": f"Unrecognised Claude system message subtype: {subtype!r}",
                "raw": data,
            },
            turn_id=turn_id,
        )
    ]


def _task_started(data: dict[str, Any], turn_id: str | None, state: MapState) -> list[Event]:
    task_id, tool_id = data.get("task_id"), str(data.get("tool_use_id") or "")
    if not isinstance(task_id, str) or not task_id or task_id in state.open_tasks:
        return []
    command = data.get("task_type") == "local_bash"
    task = {
        "task_id": task_id,
        "tool_id": tool_id,
        "what": "command" if command else "agent",
        "description": str(data.get("description") or "")[:500],
        "background": bool(data.get("is_backgrounded", True)),
    }
    if command:
        task["command"] = str((state.tool_inputs.get(tool_id) or {}).get("command") or "")[:2000]
    state.open_tasks[task_id] = task
    return [Event("task_started", dict(task), turn_id=turn_id)]


def _task_ended(task_id: str, data: dict[str, Any], turn_id: str | None, state: MapState) -> list[Event]:
    """The end of a task, once, with as much as Claude Code said about it."""
    task, last = state.open_tasks.pop(task_id, None), state.task_statuses.pop(task_id, "")
    if task is None:
        return []
    status = str(data.get("status") or last)
    handed = data.get("handback_report")
    ended = {
        "task_id": task_id,
        "tool_id": task["tool_id"],
        "what": task["what"],
        "status": {"killed": "stopped"}.get(status, status) if status in TERMINAL_TASK_STATUSES else "unknown",
        "summary": str(data.get("summary") or "")[:1000],
        "report": str(handed.get("text") or "")[:6000] if isinstance(handed, dict) else "",
        "output_file": str(data.get("output_file") or ""),
    }
    return [Event("task_ended", ended, turn_id=turn_id)]


def _safe_dollars(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val


def _pick_dominant_model(
    per_model: dict[str, dict[str, Any]], fallback: str
) -> str:
    if not per_model:
        return fallback
    best_model = fallback
    best_score = -1.0
    for name, entry in per_model.items():
        if not isinstance(entry, dict):
            continue
        cost = _safe_dollars(entry.get("costUSD")) or 0.0
        toks = (
            int(entry.get("inputTokens") or 0)
            + int(entry.get("outputTokens") or 0)
            + int(entry.get("cacheReadInputTokens") or 0)
            + int(entry.get("cacheCreationInputTokens") or 0)
        )
        score = cost * 1_000_000.0 + toks
        if score > best_score:
            best_score = score
            best_model = name
    return best_model


def _compute_usage_data(
    *,
    total_cost_usd: float | None,
    usage: dict[str, Any] | None,
    model_usage: dict[str, Any] | None,
    since_last: dict[str, Any] | None,
    state: MapState,
) -> dict[str, Any]:
    fallback_model = state.last_model or state.current_options.get("model") or ""
    safe_total_cost = _safe_dollars(total_cost_usd)

    if isinstance(since_last, dict):
        # Claude Code 2.1.346+ per-turn authoritative breakdown
        entries = [v for v in since_last.values() if isinstance(v, dict)]
        inp = sum(int(v.get("inputTokens") or 0) for v in entries)
        out = sum(int(v.get("outputTokens") or 0) for v in entries)
        cache_read = sum(int(v.get("cacheReadInputTokens") or 0) for v in entries)
        cache_write = sum(int(v.get("cacheCreationInputTokens") or 0) for v in entries)
        thinking = sum(int(v.get("thinkingTokens") or 0) for v in entries)
        if entries:
            parsed_costs = [_safe_dollars(v.get("costUSD")) for v in entries]
            if any(c is None for c in parsed_costs):
                dollars: float | None = None
                dollars_source = "unknown"
            else:
                summed = sum(c for c in parsed_costs if c is not None)
                if math.isfinite(summed) and summed >= 0.0:
                    dollars = summed
                    dollars_source = "reported"
                else:
                    dollars = None
                    dollars_source = "unknown"
        elif safe_total_cost is None:
            dollars = None
            dollars_source = "unknown"
        else:
            dollars = 0.0
            dollars_source = "reported"
        model = _pick_dominant_model(since_last, fallback_model)

        # Keep cumulative baselines updated for any subsequent fallback
        if safe_total_cost is not None:
            state.prev_total_cost = safe_total_cost
        if isinstance(model_usage, dict):
            state.prev_model_usage = copy.deepcopy(model_usage)

        return {
            "model": model,
            "input": inp,
            "output": out,
            "cache_read": cache_read,
            "cache_write": cache_write,
            "thinking": thinking,
            "dollars": dollars,
            "dollars_source": dollars_source,
        }

    # Fallback: diff cumulative total_cost_usd and model_usage against MapState
    if safe_total_cost is not None:
        cur_total = safe_total_cost
        if cur_total < state.prev_total_cost:
            state.prev_total_cost = 0.0
            state.prev_model_usage = {}
        delta_total = max(0.0, cur_total - state.prev_total_cost)
        state.prev_total_cost = cur_total
        if math.isfinite(delta_total) and delta_total >= 0.0:
            dollars = delta_total
            dollars_source = "reported"
        else:
            dollars = None
            dollars_source = "unknown"
    else:
        dollars = None
        dollars_source = "unknown"

    if isinstance(model_usage, dict) and model_usage:
        deltas: dict[str, dict[str, Any]] = {}
        for mname, cur in model_usage.items():
            if not isinstance(cur, dict):
                continue
            prev = state.prev_model_usage.get(mname) or {}

            def _diff_int(key: str) -> int:
                c = int(cur.get(key) or 0)
                p = int(prev.get(key) or 0)
                return c - p if c >= p else c

            c_cost = _safe_dollars(cur.get("costUSD")) or 0.0
            p_cost = _safe_dollars(prev.get("costUSD")) or 0.0
            d_cost = c_cost - p_cost if c_cost >= p_cost else c_cost

            deltas[mname] = {
                "inputTokens": _diff_int("inputTokens"),
                "outputTokens": _diff_int("outputTokens"),
                "cacheReadInputTokens": _diff_int("cacheReadInputTokens"),
                "cacheCreationInputTokens": _diff_int("cacheCreationInputTokens"),
                "thinkingTokens": _diff_int("thinkingTokens"),
                "costUSD": d_cost,
            }
        state.prev_model_usage = copy.deepcopy(model_usage)

        inp = sum(v["inputTokens"] for v in deltas.values())
        out = sum(v["outputTokens"] for v in deltas.values())
        cache_read = sum(v["cacheReadInputTokens"] for v in deltas.values())
        cache_write = sum(v["cacheCreationInputTokens"] for v in deltas.values())
        thinking = sum(v["thinkingTokens"] for v in deltas.values())
        active = {
            k: v
            for k, v in deltas.items()
            if (v["inputTokens"] + v["outputTokens"] + v["cacheReadInputTokens"] + v["cacheCreationInputTokens"] > 0)
            or v["costUSD"] > 0
        }
        model = _pick_dominant_model(active or deltas, fallback_model)
        return {
            "model": model,
            "input": inp,
            "output": out,
            "cache_read": cache_read,
            "cache_write": cache_write,
            "thinking": thinking,
            "dollars": dollars,
            "dollars_source": dollars_source,
        }

    if isinstance(usage, dict):
        details = usage.get("output_tokens_details")
        thinking_val = (
            details.get("thinking_tokens") if isinstance(details, dict) else None
        )
        return {
            "model": fallback_model,
            "input": usage.get("input_tokens"),
            "output": usage.get("output_tokens"),
            "cache_read": usage.get("cache_read_input_tokens"),
            "cache_write": usage.get("cache_creation_input_tokens"),
            "thinking": thinking_val,
            "dollars": dollars,
            "dollars_source": dollars_source,
        }

    return {
        "model": fallback_model,
        "input": None,
        "output": None,
        "cache_read": None,
        "cache_write": None,
        "thinking": None,
        "dollars": dollars,
        "dollars_source": dollars_source,
    }


def _map_result(
    *,
    subtype: str,
    is_error: bool,
    session_id: str | None,
    total_cost_usd: float | None,
    usage: dict[str, Any] | None,
    model_usage: dict[str, Any] | None,
    since_last: dict[str, Any] | None,
    terminal_reason: str | None,
    errors: list[str] | None,
    result_text: str | None,
    turn_id: str | None,
    state: MapState,
) -> list[Event]:
    if session_id:
        state.session_id = session_id

    usage_data = _compute_usage_data(
        total_cost_usd=total_cost_usd,
        usage=usage,
        model_usage=model_usage,
        since_last=since_last,
        state=state,
    )

    was_interrupted = terminal_reason in {"aborted_streaming", "aborted_tools"} or (
        subtype == "error_during_execution"
        and (state.saw_interrupt or state.interrupt_requested)
    )
    if was_interrupted:
        ended = "interrupted"
    elif is_error or subtype != "success":
        ended = "failed"
    else:
        ended = "normal"

    events: list[Event] = [Event("usage", usage_data, turn_id=turn_id)]

    if ended == "normal" and state.pending_history_clear:
        events.append(
            Event(
                "history_cleared",
                {"how": state.pending_history_clear},
                turn_id=turn_id,
            )
        )

    done: dict[str, Any] = {"ended": ended}
    if ended == "failed":
        err_msg = (
            "; ".join(str(e) for e in errors if e)
            if errors
            else (result_text or subtype or "Claude turn failed")
        )
        if err_msg in state.limit_words:
            done["limit"] = True  # the limit's own message has said why
        else:
            events.append(Event("error", {"message": err_msg}, turn_id=turn_id))

    events.append(Event("turn_done", done, turn_id=turn_id))

    # Reset per-turn state
    state.saw_interrupt = False
    state.interrupt_requested = False
    state.pending_history_clear = None
    state.stream_msg_id.clear()
    state.streamed_text_ids.clear()
    state.streamed_thinking_ids.clear()
    state.limits_said.clear()
    state.limit_refused = False
    state.limit_words.clear()
    return events


def extract_progress(message: Any) -> dict[str, Any] | None:
    """Extract ephemeral live-progress metadata from a Claude frame (never logged to events.jsonl)."""
    if isinstance(message, dict):
        msg_type = message.get("type")
        if msg_type == "tool_progress":
            out: dict[str, Any] = {"kind": "tool_progress"}
            tool_use_id = message.get("tool_use_id")
            if isinstance(tool_use_id, str) and tool_use_id:
                out["tool_use_id"] = tool_use_id
            tool_name = message.get("tool_name")
            if isinstance(tool_name, str) and tool_name:
                out["tool_name"] = tool_name
            elapsed = message.get("elapsed_time_seconds")
            if (
                isinstance(elapsed, (int, float))
                and not isinstance(elapsed, bool)
                and math.isfinite(elapsed)
                and elapsed >= 0
            ):
                out["elapsed_seconds"] = float(elapsed)
            parent_id = message.get("parent_tool_use_id")
            if isinstance(parent_id, str) and parent_id:
                out["parent_tool_use_id"] = parent_id
            return out

        if msg_type == "system":
            subtype = str(message.get("subtype") or "")
            return _extract_system_progress(subtype, message)
        return None

    if isinstance(message, SystemMessage):
        data = message.data if isinstance(message.data, dict) else {}
        return _extract_system_progress(str(message.subtype or ""), data)

    return None


def _extract_system_progress(subtype: str, data: dict[str, Any]) -> dict[str, Any] | None:
    if subtype == "status":
        if "status" not in data:
            return None
        raw_status = data.get("status")
        if raw_status is None:
            return {"kind": "status", "status": None}
        if isinstance(raw_status, str) and raw_status.strip():
            return {"kind": "status", "status": raw_status.strip()}
        return None

    if subtype == "task_progress":
        out: dict[str, Any] = {"kind": "task_progress"}
        task_id = data.get("task_id")
        if isinstance(task_id, str) and task_id:
            out["task_id"] = task_id
        desc = data.get("description")
        if isinstance(desc, str) and desc.strip():
            out["description"] = desc.strip()
        last_tool = data.get("last_tool_name")
        if isinstance(last_tool, str) and last_tool.strip():
            out["last_tool_name"] = last_tool.strip()
        return out

    return None


def map_message(message: Any, turn_id: str | None, state: MapState) -> list[Event]:
    """Pure mapper from a raw Claude wire dict or SDK Message object to Bridge Events."""
    if isinstance(message, dict):
        msg_type = message.get("type")
        if msg_type == "stream_event":
            ev = message.get("event")
            if not isinstance(ev, dict):
                return [
                    Event(
                        "error",
                        {"message": "Malformed Claude stream_event", "raw": message},
                        turn_id=turn_id,
                    )
                ]
            return _map_stream_event(
                ev,
                message.get("api_message_id"),
                message.get("parent_tool_use_id"),
                turn_id,
                state,
            )

        if msg_type == "assistant":
            inner = message.get("message")
            if not isinstance(inner, dict):
                return [
                    Event(
                        "error",
                        {"message": "Malformed Claude assistant message", "raw": message},
                        turn_id=turn_id,
                    )
                ]
            content = inner.get("content")
            return _map_assistant(
                content_blocks=content if isinstance(content, list) else [],
                model=inner.get("model"),
                message_id=inner.get("id"),
                parent_id=message.get("parent_tool_use_id"),
                error=message.get("error"),
                aborted=bool(message.get("aborted")),
                turn_id=turn_id,
                state=state,
            )

        if msg_type == "user":
            inner = message.get("message")
            content = inner.get("content") if isinstance(inner, dict) else None
            return _map_user(
                content=content,
                parent_id=message.get("parent_tool_use_id"),
                tool_use_result=message.get("tool_use_result"),
                is_synthetic=bool(message.get("isSynthetic")),
                is_replay=bool(message.get("isReplay")),
                turn_id=turn_id,
                state=state,
            )

        if msg_type == "system":
            subtype = str(message.get("subtype") or "")
            return _map_system(subtype, message, turn_id, state)

        if msg_type == "result":
            return _map_result(
                subtype=str(message.get("subtype") or ""),
                is_error=bool(message.get("is_error")),
                session_id=message.get("session_id"),
                total_cost_usd=message.get("total_cost_usd"),
                usage=message.get("usage"),
                model_usage=message.get("modelUsage"),
                since_last=message.get("model_usage_since_last_result"),
                terminal_reason=message.get("terminal_reason"),
                errors=message.get("errors"),
                result_text=message.get("result"),
                turn_id=turn_id,
                state=state,
            )

        if msg_type == "rate_limit_event":
            return _map_limit(message.get("rate_limit_info"), turn_id, state)

        if msg_type == "conversation_reset":
            state.prev_total_cost = 0.0
            state.prev_model_usage.clear()
            state.inflight_tasks.clear()
            return []

        # Where a prompt of Claude Code's queue stands: "queued", "started", "completed" or "cancelled".
        if msg_type in ("tool_progress", "command_lifecycle"):
            return []

        return [
            Event(
                "error",
                {"message": f"Unrecognised Claude message type: {msg_type!r}", "raw": message},
                turn_id=turn_id,
            )
        ]

    # SDK Message dataclasses
    if isinstance(message, StreamEvent):
        return _map_stream_event(
            message.event, None, message.parent_tool_use_id, turn_id, state
        )

    if isinstance(message, AssistantMessage):
        return _map_assistant(
            content_blocks=list(message.content),
            model=message.model,
            message_id=message.message_id,
            parent_id=message.parent_tool_use_id,
            error=message.error,
            aborted=False,
            turn_id=turn_id,
            state=state,
        )

    if isinstance(message, UserMessage):
        return _map_user(
            content=message.content,
            parent_id=message.parent_tool_use_id,
            tool_use_result=message.tool_use_result,
            is_synthetic=False,
            is_replay=False,
            turn_id=turn_id,
            state=state,
        )

    if isinstance(message, SystemMessage):
        return _map_system(message.subtype, dict(message.data), turn_id, state)

    if isinstance(message, ResultMessage):
        return _map_result(
            subtype=message.subtype,
            is_error=message.is_error,
            session_id=message.session_id,
            total_cost_usd=message.total_cost_usd,
            usage=message.usage,
            model_usage=message.model_usage,
            since_last=None,
            terminal_reason=message.terminal_reason,
            errors=message.errors,
            result_text=message.result,
            turn_id=turn_id,
            state=state,
        )

    if isinstance(message, RateLimitEvent):
        info = message.rate_limit_info
        said = {**info.raw, "status": info.status, "resetsAt": info.resets_at, "rateLimitType": info.rate_limit_type}
        return _map_limit(said, turn_id, state)

    if isinstance(message, ConversationResetMessage):
        state.prev_total_cost = 0.0
        state.prev_model_usage.clear()
        state.inflight_tasks.clear()
        return []

    return [
        Event(
            "error",
            {
                "message": f"Unrecognised Claude message object: {type(message).__name__}",
                "raw": repr(message),
            },
            turn_id=turn_id,
        )
    ]
