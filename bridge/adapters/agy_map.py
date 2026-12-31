"""Pure mapping between agy ACP payloads and Bridge events."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from bridge.events import Event

OPTION_TO_ACP: dict[str, str] = {
    "model": "model",
    "effort": "thought_level",
    "mode": "mode",
}

ACP_TO_OPTION: dict[str, tuple[str, str]] = {
    "model": ("model", "Model"),
    "thought_level": ("effort", "Effort"),
    "mode": ("mode", "Mode"),
}

_EFFORT_ORDER: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
_EFFORT_LABELS: dict[str, str] = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra High",
    "max": "Max",
}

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


def _clean_win_path(path: str) -> str:
    """Normalise ACP Windows paths like '/C:/foo/bar' to 'C:/foo/bar'."""
    if len(path) >= 3 and path[0] == "/" and path[1].isalpha() and path[2] == ":":
        return path[1:]
    return path


def _opt_int(mapping: dict[str, Any], key: str) -> int | None:
    val = mapping.get(key)
    if val is None:
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


@dataclass
class AgyMapState:
    replayed: bool = False
    current_model: str = ""
    latest_options: list[dict[str, Any]] = field(default_factory=list)
    effort_choices_by_model: dict[str, list[dict[str, str]]] = field(default_factory=dict)
    latest_commands: list[dict[str, str]] = field(default_factory=list)
    emitted_requests: set[str] = field(default_factory=set)
    _msg_seq: int = 0
    _anon_text_id: str | None = None
    _anon_thought_id: str | None = None

    def next_anon_id(self, prefix: str) -> str:
        self._msg_seq += 1
        return f"agy-{prefix}-{self._msg_seq}"


def normalise_tool(name: str, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    raw = dict(args) if isinstance(args, dict) else {}
    if name == "run_command":
        tool: dict[str, Any] = {"name": name, "shape": "command", "raw": raw}
        cmd = raw.get("CommandLine")
        if not isinstance(cmd, str):
            cmd = raw.get("command")
        if isinstance(cmd, str):
            tool["command"] = cmd
        outside = bool(raw.get("BypassSandbox", False))
        return tool, outside

    if name in {"write_file", "edit_file"}:
        tool = {"name": name, "shape": "edit", "raw": raw}
        path = raw.get("Path") or raw.get("path")
        if isinstance(path, str):
            tool["path"] = _clean_win_path(path)
        return tool, False

    if name == "read_file":
        tool = {"name": name, "shape": "read", "raw": raw}
        path = raw.get("Path") or raw.get("path")
        if isinstance(path, str):
            tool["path"] = _clean_win_path(path)
        return tool, False

    return {"name": name, "shape": "other", "raw": raw}, False


def _effort_sort_key(item: dict[str, str]) -> tuple[int, str]:
    val = item["value"]
    try:
        idx = _EFFORT_ORDER.index(val)
    except ValueError:
        idx = len(_EFFORT_ORDER)
    return (idx, val)


def _effort_label(value: str, display_name: str = "") -> str:
    if value in _EFFORT_LABELS:
        return _EFFORT_LABELS[value]
    if "(" in display_name and display_name.endswith(")"):
        inner = display_name[display_name.rfind("(") + 1 : -1].strip()
        if inner:
            return inner
    return value.capitalize()


def _effort_choices_from_available_models(
    result: dict[str, Any], model_values: list[str]
) -> dict[str, list[dict[str, str]]]:
    models_block = result.get("models") if isinstance(result, dict) else None
    avail = models_block.get("availableModels") if isinstance(models_block, dict) else None
    if not isinstance(avail, list) or not model_values:
        return {}

    bases = sorted(set(model_values), key=len, reverse=True)
    grouped: dict[str, dict[str, dict[str, str]]] = {}
    for entry in avail:
        if not isinstance(entry, dict):
            continue
        mid = str(entry.get("modelId") or "")
        if not mid:
            continue
        display = str(entry.get("name") or "")
        for base in bases:
            prefix = f"{base}-"
            if mid.startswith(prefix):
                lv = mid[len(prefix) :]
                if lv:
                    grouped.setdefault(base, {})[lv] = {
                        "value": lv,
                        "label": _effort_label(lv, display),
                    }
                break

    return {
        base: sorted(entries.values(), key=_effort_sort_key)
        for base, entries in grouped.items()
        if entries
    }


def _option_value(name: str, value: str) -> str:
    # Old blueprints use "auto" for Bridge's approvals in default mode.
    return "native-auto" if name == "mode" and value == "auto" else value


def options_from_session(
    result: dict[str, Any],
    *,
    effort_choices_by_model: dict[str, list[dict[str, str]]] | None = None,
) -> list[dict[str, Any]]:
    raw_opts = result.get("configOptions") if isinstance(result, dict) else None
    if not isinstance(raw_opts, list):
        return []
    mapped: list[dict[str, Any]] = []
    for item in raw_opts:
        if not isinstance(item, dict):
            continue
        acp_id = str(item.get("id") or "")
        if not acp_id:
            continue
        if acp_id in ACP_TO_OPTION:
            name, label = ACP_TO_OPTION[acp_id]
        else:
            name = acp_id
            label = str(item.get("name") or acp_id)
        choices: list[dict[str, str]] = []
        for raw_choice in item.get("options") or []:
            if not isinstance(raw_choice, dict) or raw_choice.get("value") is None:
                continue
            val = str(raw_choice["value"])
            if name == "effort" and val in _EFFORT_LABELS:
                lbl = _EFFORT_LABELS[val]
            else:
                lbl = str(raw_choice.get("name") or raw_choice.get("label") or val)
            val = _option_value(name, val)
            choices.append({"value": val, "label": "Native Auto" if val == "native-auto" else lbl})
        mapped.append(
            {
                "name": name,
                "label": label,
                "value": _option_value(name, str(item.get("currentValue") or "")),
                "choices": choices,
                "midsession": True,
            }
        )

    model_opt = next((o for o in mapped if o["name"] == "model"), None)
    effort_opt = next((o for o in mapped if o["name"] == "effort"), None)
    if effort_opt is not None:
        model_values = [c["value"] for c in model_opt["choices"]] if model_opt else []
        derived = _effort_choices_from_available_models(result, model_values)
        merged: dict[str, list[dict[str, str]]] = {
            k: list(v) for k, v in (effort_choices_by_model or {}).items()
        }
        merged.update(derived)
        cur_model = model_opt["value"] if model_opt else ""
        if cur_model and effort_opt["choices"] and cur_model not in merged:
            merged[cur_model] = list(effort_opt["choices"])
        if merged:
            effort_opt["choices_by_model"] = merged

    return mapped


def usage_from_prompt_result(result: dict[str, Any], model: str) -> dict[str, Any]:
    raw_usage = result.get("usage") if isinstance(result, dict) else None
    if not isinstance(raw_usage, dict):
        return {
            "model": model,
            "input": None,
            "output": None,
            "cache_read": None,
            "cache_write": None,
            "thinking": None,
            "dollars": None,
            "dollars_source": "unknown",
        }
    return {
        "model": model,
        "input": _opt_int(raw_usage, "inputTokens"),
        "output": _opt_int(raw_usage, "outputTokens"),
        "cache_read": _opt_int(raw_usage, "cachedReadTokens"),
        "cache_write": _opt_int(raw_usage, "cachedWriteTokens"),
        "thinking": _opt_int(raw_usage, "thoughtTokens"),
        "dollars": None,
        "dollars_source": "unknown",
    }


def blocks_to_acp_prompt(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    text_parts: list[str] = []
    file_lines: list[str] = []
    image_blocks: list[dict[str, Any]] = []

    for block in blocks:
        if not isinstance(block, dict):
            continue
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
                    "mimeType": str(block.get("media_type") or "image/png"),
                    "data": str(block.get("data") or ""),
                }
            )

    combined_parts = [*text_parts, *file_lines]
    prompt: list[dict[str, Any]] = []
    if combined_parts:
        prompt.append({"type": "text", "text": "\n".join(combined_parts)})
    prompt.extend(image_blocks)
    if not prompt:
        prompt.append({"type": "text", "text": ""})
    return prompt


def _map_ask_questions(raw_questions: Any) -> list[dict[str, Any]]:
    mapped: list[dict[str, Any]] = []
    if not isinstance(raw_questions, list):
        return mapped
    for q in raw_questions:
        if not isinstance(q, dict):
            continue
        opts: list[dict[str, str]] = []
        for raw_opt in q.get("options") or []:
            if isinstance(raw_opt, str):
                opts.append({"label": raw_opt})
            elif isinstance(raw_opt, dict):
                entry: dict[str, str] = {
                    "label": str(
                        raw_opt.get("label") or raw_opt.get("name") or ""
                    )
                }
                if raw_opt.get("description"):
                    entry["description"] = str(raw_opt["description"])
                opts.append(entry)
        item: dict[str, Any] = {
            "question": str(q.get("question") or ""),
            "options": opts,
            "multi": bool(q.get("is_multi_select", q.get("multi", False))),
        }
        if q.get("header"):
            item["header"] = str(q["header"])
        mapped.append(item)
    return mapped


def _maybe_message_request(
    tool_id: str,
    name: str,
    raw_args: dict[str, Any],
    turn_id: str | None,
    state: AgyMapState,
) -> Event | None:
    dedupe_key = tool_id or f"{name}:{id(raw_args)}"
    if dedupe_key in state.emitted_requests:
        return None

    if name == "ask_question":
        questions = _map_ask_questions(raw_args.get("questions"))
        if not questions:
            return None
        state.emitted_requests.add(dedupe_key)
        req_id = tool_id or f"q-{uuid.uuid4().hex[:8]}"
        return Event(
            "request_opened",
            {
                "request_id": req_id,
                "kind": "question",
                "answer_by": "message",
                "questions": questions,
                "outside_sandbox": False,
            },
            turn_id=turn_id,
            replayed=state.replayed,
        )

    if name == "write_file":
        meta = raw_args.get("ArtifactMetadata")
        if isinstance(meta, dict) and meta.get("RequestFeedback") is True:
            state.emitted_requests.add(dedupe_key)
            req_id = tool_id or f"plan-{uuid.uuid4().hex[:8]}"
            return Event(
                "request_opened",
                {
                    "request_id": req_id,
                    "kind": "plan",
                    "answer_by": "message",
                    "plan": str(raw_args.get("Content") or ""),
                    "outside_sandbox": False,
                },
                turn_id=turn_id,
                replayed=state.replayed,
            )

    return None


def _extract_tool_output_and_diff(
    update: dict[str, Any],
) -> tuple[str | None, dict[str, Any] | None]:
    output_parts: list[str] = []
    diff: dict[str, Any] | None = None

    raw_content = update.get("content")
    if isinstance(raw_content, list):
        for item in raw_content:
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "diff":
                diff_obj: dict[str, Any] = {
                    "path": _clean_win_path(str(item.get("path") or ""))
                }
                if "oldText" in item and item["oldText"] is not None:
                    diff_obj["old_text"] = str(item["oldText"])
                if "newText" in item and item["newText"] is not None:
                    diff_obj["new_text"] = str(item["newText"])
                diff = diff_obj
            elif itype == "content" and isinstance(item.get("content"), dict):
                inner = item["content"]
                if inner.get("type") == "text" and inner.get("text") is not None:
                    output_parts.append(str(inner["text"]))
                elif inner.get("type") == "image":
                    output_parts.append("[image]")
            elif itype == "text" and item.get("text") is not None:
                output_parts.append(str(item["text"]))
            elif itype == "image":
                output_parts.append("[image]")

    if not output_parts:
        raw_out = update.get("rawOutput")
        if isinstance(raw_out, str) and raw_out:
            output_parts.append(raw_out)
        elif isinstance(raw_out, dict):
            out_str = raw_out.get("output")
            if isinstance(out_str, str) and out_str:
                output_parts.append(out_str)

    output = "\n".join(output_parts) if output_parts else None
    return output, diff


def _tool_args(update: dict[str, Any]) -> dict[str, Any]:
    if isinstance(update.get("args"), dict):
        return dict(update["args"])
    if isinstance(update.get("rawInput"), dict):
        return dict(update["rawInput"])
    return {}


def map_update(
    update: dict[str, Any], turn_id: str | None, state: AgyMapState
) -> list[Event]:
    kind = update.get("sessionUpdate")
    if kind != "agent_message_chunk":
        state._anon_text_id = None
    if kind != "agent_thought_chunk":
        state._anon_thought_id = None

    if kind == "agent_message_chunk":
        content = update.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            text = str(content.get("text") or "")
            raw_mid = update.get("messageId")
            if isinstance(raw_mid, str) and raw_mid:
                msg_id = raw_mid
                state._anon_text_id = None
            else:
                if state._anon_text_id is None:
                    state._anon_text_id = state.next_anon_id("text")
                msg_id = state._anon_text_id
            return [
                Event(
                    "text",
                    {"text": text, "message_id": msg_id},
                    turn_id=turn_id,
                    replayed=state.replayed,
                )
            ]
        return [
            Event(
                "error",
                {"message": "Unsupported agent_message_chunk content", "raw": update},
                turn_id=turn_id,
                replayed=state.replayed,
            )
        ]

    if kind == "agent_thought_chunk":
        content = update.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            text = str(content.get("text") or "")
            raw_mid = update.get("messageId")
            if isinstance(raw_mid, str) and raw_mid:
                msg_id = raw_mid
                state._anon_thought_id = None
            else:
                if state._anon_thought_id is None:
                    state._anon_thought_id = state.next_anon_id("thought")
                msg_id = state._anon_thought_id
            return [
                Event(
                    "thinking",
                    {"text": text, "message_id": msg_id},
                    turn_id=turn_id,
                    replayed=state.replayed,
                )
            ]
        return [
            Event(
                "error",
                {"message": "Unsupported agent_thought_chunk content", "raw": update},
                turn_id=turn_id,
                replayed=state.replayed,
            )
        ]

    if kind == "user_message_chunk":
        content = update.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            return [
                Event(
                    "user_message",
                    {"blocks": [{"type": "text", "text": str(content.get("text") or "")}]},
                    turn_id=turn_id,
                    replayed=state.replayed,
                )
            ]
        if isinstance(content, dict) and content.get("type") == "image":
            return [
                Event(
                    "user_message",
                    {
                        "blocks": [
                            {
                                "type": "image",
                                "media_type": str(content.get("mimeType") or "image/png"),
                                "data": str(content.get("data") or ""),
                            }
                        ]
                    },
                    turn_id=turn_id,
                    replayed=state.replayed,
                )
            ]
        return []

    if kind == "tool_call":
        tool_id = str(update.get("toolCallId") or "")
        name = str(update.get("name") or "")
        raw_args = _tool_args(update)
        title = str(update.get("title") or name)
        norm_tool, _ = normalise_tool(name, raw_args)
        events: list[Event] = [
            Event(
                "tool_started",
                {
                    "tool_id": tool_id,
                    "name": name,
                    "title": title,
                    "shape": norm_tool["shape"],
                    "input": raw_args,
                },
                turn_id=turn_id,
                replayed=state.replayed,
            )
        ]
        req_ev = _maybe_message_request(tool_id, name, raw_args, turn_id, state)
        if req_ev is not None:
            events.append(req_ev)
        return events

    if kind == "tool_call_update":
        tool_id = str(update.get("toolCallId") or "")
        name = str(update.get("name") or "")
        raw_args = _tool_args(update)
        raw_status = str(update.get("status") or "running").lower()
        status = _STATUS_MAP.get(raw_status, "running")
        output, diff = _extract_tool_output_and_diff(update)
        data: dict[str, Any] = {"tool_id": tool_id, "status": status}
        if output is not None:
            data["output"] = output
        if diff is not None:
            data["diff"] = diff
        events = [
            Event(
                "tool_updated",
                data,
                turn_id=turn_id,
                replayed=state.replayed,
            )
        ]
        req_ev = _maybe_message_request(tool_id, name, raw_args, turn_id, state)
        if req_ev is not None:
            events.append(req_ev)
        return events

    if kind == "usage_update":
        used = _opt_int(update, "used")
        size = _opt_int(update, "size")
        if used is not None and size is not None:
            return [
                Event(
                    "context",
                    {"used": used, "size": size},
                    turn_id=turn_id,
                    replayed=state.replayed,
                )
            ]
        return []

    if kind == "available_commands_update":
        raw_cmds = update.get("availableCommands") or []
        cmds: list[dict[str, str]] = []
        if isinstance(raw_cmds, list):
            for entry in raw_cmds:
                if not isinstance(entry, dict):
                    continue
                cname = str(entry.get("name") or "").lstrip("/")
                if not cname:
                    continue
                desc = str(entry.get("description") or "")
                hint = ""
                if isinstance(entry.get("input"), dict):
                    hint = str(entry["input"].get("hint") or "")
                elif entry.get("hint"):
                    hint = str(entry["hint"])
                cmds.append({"name": cname, "description": desc, "hint": hint})
        state.latest_commands = cmds
        return [
            Event(
                "commands",
                {"commands": cmds},
                turn_id=turn_id,
                replayed=state.replayed,
            )
        ]

    if kind == "config_option_update":
        opts = options_from_session(
            update, effort_choices_by_model=state.effort_choices_by_model
        )
        state.latest_options = opts
        for item in opts:
            if item["name"] == "model" and item["value"]:
                state.current_model = item["value"]
            elif item["name"] == "effort" and isinstance(
                item.get("choices_by_model"), dict
            ):
                state.effort_choices_by_model = dict(item["choices_by_model"])
        return [
            Event(
                "options",
                {"options": opts},
                turn_id=turn_id,
                replayed=state.replayed,
            )
        ]

    if kind == "current_mode_update":
        mode_id = update.get("currentModeId")
        if isinstance(mode_id, str) and mode_id and state.latest_options:
            mode_id = _option_value("mode", mode_id)
            updated_opts: list[dict[str, Any]] = []
            changed = False
            for item in state.latest_options:
                if item.get("name") == "mode":
                    if item.get("value") != mode_id:
                        changed = True
                    updated_opts.append({**item, "value": mode_id})
                else:
                    updated_opts.append(item)
            state.latest_options = updated_opts
            if changed:
                return [
                    Event(
                        "options",
                        {"options": updated_opts},
                        turn_id=turn_id,
                        replayed=state.replayed,
                    )
                ]
        return []

    if kind == "session_info_update":
        title = update.get("title")
        if isinstance(title, str) and title:
            return [
                Event(
                    "title",
                    {"title": title},
                    turn_id=turn_id,
                    replayed=state.replayed,
                )
            ]
        return []

    return [
        Event(
            "error",
            {"message": f"Unknown ACP sessionUpdate: {kind!r}", "raw": update},
            turn_id=turn_id,
            replayed=state.replayed,
        )
    ]
