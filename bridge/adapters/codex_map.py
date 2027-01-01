"""Pure mapping between codex app-server messages and Bridge events (ON-036).

Message shapes are codex-cli 0.179.0's; see the harness design for what was observed.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Any

from bridge.events import Event

MAPPED_NOTIFICATIONS: frozenset[str] = frozenset(
    {
        # Handled by the session itself: turns, settings, withdrawn requests, errors.
        "turn/started",
        "turn/completed",
        "thread/settings/updated",
        "serverRequest/resolved",
        "error",
        # Mapped here.
        "item/started",
        "item/completed",
        "item/agentMessage/delta",
        "item/reasoning/summaryTextDelta",
        "item/reasoning/summaryPartAdded",
        "item/reasoning/textDelta",
        "item/fileChange/patchUpdated",
        "item/autoApprovalReview/completed",
        "turn/plan/updated",
        "thread/tokenUsage/updated",
        "thread/name/updated",
        "model/rerouted",
    }
)

IGNORED_NOTIFICATIONS: frozenset[str] = frozenset(
    {
        "account/gatewayOAuth/changed",
        "account/login/completed",
        "account/rateLimits/updated",
        "account/updated",
        "app/list/updated",
        "autoApprovalReview/strictReviewRequired",
        "command/exec/outputDelta",
        "configWarning",
        "deprecationNotice",
        "externalAgentConfig/import/completed",
        "externalAgentConfig/import/progress",
        "fs/changed",
        "fuzzyFileSearch/sessionCompleted",
        "fuzzyFileSearch/sessionUpdated",
        "guardianWarning",
        "hook/completed",
        "hook/started",
        "item/autoApprovalReview/started",
        "item/commandExecution/outputDelta",
        "item/commandExecution/terminalInteraction",
        "item/fileChange/outputDelta",
        "item/mcpToolCall/progress",
        "item/plan/delta",
        "mcpServer/event/stream/notification",
        "mcpServer/oauthLogin/completed",
        "mcpServer/startupStatus/updated",
        "model/safetyBuffering/updated",
        "model/verification",
        "modelProvider/authRecoveryCompleted",
        "modelProvider/authRecoveryStarted",
        "process/exited",
        "process/outputDelta",
        "project/changed",
        "remoteControl/status/changed",
        "skills/changed",
        "thread/archived",
        "thread/attachment/updated",
        "thread/closed",
        "thread/compacted",
        "thread/deleted",
        "thread/environment/connected",
        "thread/environment/disconnected",
        "thread/goal/cleared",
        "thread/goal/updated",
        "thread/prediction/updated",
        "thread/project/updated",
        "thread/queue/changed",
        "thread/readState/changed",
        "thread/realtime/closed",
        "thread/realtime/error",
        "thread/realtime/item/completed",
        "thread/realtime/item/started",
        "thread/realtime/item/transcript/delta",
        "thread/realtime/itemAdded",
        "thread/realtime/outputAudio/delta",
        "thread/realtime/sdp",
        "thread/realtime/started",
        "thread/realtime/transcript/delta",
        "thread/realtime/transcript/done",
        "thread/reverted",
        "thread/sample/textDelta",
        "thread/search/partial",
        "thread/section/changed",
        "thread/started",
        "thread/status/changed",
        "thread/unarchived",
        "turn/diff/updated",
        "turn/moderationMetadata",
        "warning",
        "windows/worldWritableWarning",
        "windowsSandbox/setupCompleted",
    }
)

_QUIET_ITEMS = frozenset(
    {"userMessage", "hookPrompt", "functionCallOutput", "enteredReviewMode", "exitedReviewMode"}
)
_STATUS = {"inProgress": "running", "completed": "done", "failed": "failed", "declined": "failed"}
_CHECK = {"completed": "[x]", "inProgress": "[~]", "pending": "[ ]"}
_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_SHELLS = re.compile(
    r"^[a-z]:\\(windows\\(system32|syswow64)\\windowspowershell\\v1\.0\\powershell"
    r"|program files\\powershell\\\d+\\pwsh)\.exe$",
    re.IGNORECASE,
)
# "<shell>" -Command <one quoted string>, and nothing else. Codex quotes the way sh does.
_WRAPPED = re.compile(
    r"""^"((?:[^"\\]|\\.)*)" -Command (?:'([^']*)'|"((?:[^"\\]|\\.)*)")$""", re.DOTALL
)
_ESCAPED = re.compile(r"""\\([\\"$`])""")
# The same on Linux: a shell of the system's, by its full name, and one argument, which Codex may quote piece by piece.
_WRAPPED_ON_LINUX = re.compile(r"(?:/usr(?:/local)?)?/bin/(?:ba|z|da|k|fi)?sh -lc (\S.*)", re.DOTALL)
_PIECE = re.compile(r"""'([^']*)'|"((?:[^"\\$`]|\\.)*)"|([\w@%+=:,./-]+)""", re.DOTALL)


@dataclass
class CodexMapState:
    thread_id: str
    folder: str = ""
    # item id -> the item as last seen, so a request can say which files it is about
    items: dict[str, dict[str, Any]] = field(default_factory=dict)
    streamed: set[str] = field(default_factory=set)
    # subagent thread id -> the tool its events are nested under
    children: dict[str, str] = field(default_factory=dict)
    # running tool id -> the tool it is nested under
    open_tools: dict[str, str | None] = field(default_factory=dict)
    review_notes: dict[str, str] = field(default_factory=dict)
    shown_checklists: set[str] = field(default_factory=set)
    reported: set[str] = field(default_factory=set)


# ---- commands and diffs ----


def unwrap_command(command: str) -> str:
    """The command inside ``"...powershell.exe" -Command '...'`` or ``/bin/bash -lc '...'``, or the string unchanged.

    Only those exact forms, from a shell of the system's, are shortened. Anything else is
    shown as Codex sent it, so a card never hides part of what will run.
    """
    if on_linux := _WRAPPED_ON_LINUX.fullmatch(command):
        return _one_argument(on_linux[1]) or command
    match = _WRAPPED.match(command)
    if match is None or not _SHELLS.match(_ESCAPED.sub(r"\1", match[1])):
        return command
    return match[2] if match[2] is not None else _ESCAPED.sub(r"\1", match[3])


def _one_argument(text: str) -> str | None:
    """What a shell makes of this, if it is one argument and nothing else."""
    made, at = "", 0
    while at < len(text):
        piece = _PIECE.match(text, at)
        if piece is None:
            return None
        made += _ESCAPED.sub(r"\1", piece[2]) if piece[2] is not None else piece[1] or piece[3] or ""
        at = piece.end()
    return made or None


def _hunks(diff: str) -> list[dict[str, Any]]:
    hunks: list[dict[str, Any]] = []
    for line in diff.split("\n"):
        head = _HUNK.match(line)
        if head:
            old, old_n, new, new_n = head.groups()
            hunks.append(
                {
                    "oldStart": int(old),
                    "oldLines": int(old_n or 1),
                    "newStart": int(new),
                    "newLines": int(new_n or 1),
                    "lines": [],
                }
            )
        elif hunks and line[:1] in ("+", "-", " ", "\\"):
            hunks[-1]["lines"].append(line.rstrip("\r"))
    return hunks


def file_diffs(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One Bridge diff per changed file."""
    diffs: list[dict[str, Any]] = []
    for change in changes:
        kind = change.get("kind") if isinstance(change.get("kind"), dict) else {}
        path, text = str(change.get("path") or ""), str(change.get("diff") or "")
        if kind.get("type") == "delete":
            diffs.append({"path": path, "old_text": text, "new_text": ""})
            continue
        hunks = _hunks(text) if kind.get("type") == "update" else []
        target = str(kind.get("move_path") or path)
        if hunks:
            diffs.append({"path": target, "hunks": hunks})
        else:
            diffs.append({"path": target, "old_text": "", "new_text": text})
    return diffs


# ---- items ----


def _short(text: str, limit: int = 80) -> str:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= limit else line[: limit - 3] + "..."


def _name(path: str) -> str:
    return PureWindowsPath(path).name or path


def _mcp_output(item: dict[str, Any]) -> str | None:
    if isinstance(item.get("error"), dict):
        return str(item["error"].get("message") or "")
    result = item.get("result")
    if not isinstance(result, dict):
        return None
    parts: list[str] = []
    for part in result.get("content") or []:
        if isinstance(part, dict) and part.get("type") == "text":
            parts.append(str(part.get("text") or ""))
        elif isinstance(part, dict):
            parts.append(f"[{part.get('type') or 'content'}]")
    return "\n".join(parts)


@dataclass(frozen=True)
class _Tool:
    name: str
    title: str
    shape: str
    input: dict[str, Any]
    output: str | None = None


def _describe(item: dict[str, Any]) -> _Tool | None:
    """How an item looks as a tool; None for a kind this version does not know."""
    kind = item.get("type")
    if kind == "commandExecution":
        command = unwrap_command(str(item.get("command") or ""))
        output = str(item.get("aggregatedOutput") or "")
        code = item.get("exitCode")
        if item.get("status") == "failed" and isinstance(code, int) and code != 0:
            output = f"{output.rstrip()}\n(exit code {code})".lstrip()
        return _Tool("shell", _short(command), "command", {"command": command}, output)
    if kind == "mcpToolCall":
        server, tool = str(item.get("server") or ""), str(item.get("tool") or "")
        args = item.get("arguments")
        data = dict(args) if isinstance(args, dict) else {"arguments": args}
        return _Tool(f"mcp__{server}__{tool}", f"{server}: {tool}", "other", data, _mcp_output(item))
    if kind == "dynamicToolCall":
        args = item.get("arguments")
        data = dict(args) if isinstance(args, dict) else {"arguments": args}
        return _Tool(str(item.get("tool") or "tool"), str(item.get("tool") or "tool"), "other", data)
    if kind == "webSearch":
        action = item.get("action") if isinstance(item.get("action"), dict) else {}
        query = str(action.get("url") or action.get("query") or item.get("query") or "")
        return _Tool("web_search", _short(query), "other", {"query": query})
    if kind == "imageView":
        path = str(item.get("path") or "")
        return _Tool("view_image", _name(path), "read", {"file_path": path})
    if kind == "imageGeneration":
        failure, saved = item.get("failure"), item.get("savedPath")
        note = f"Saved to {saved}" if saved else None
        if isinstance(failure, dict):
            note = str(failure.get("message") or failure.get("type") or "failed")
        return _Tool("image_generation", "image", "other", {}, note)
    if kind == "sleep":
        seconds = int(item.get("durationMs") or 0) / 1000
        return _Tool("sleep", f"{seconds:g} s", "other", {})
    if kind == "collabAgentToolCall":
        tool = str(item.get("tool") or "")
        data = {"prompt": item["prompt"]} if item.get("prompt") else {}
        return _Tool("agents", tool, "other", data)
    return None


def _start(
    state: CodexMapState, tool_id: str, tool: _Tool, turn_id: str | None, parent: str | None
) -> Event:
    state.open_tools[tool_id] = parent
    data = {
        "tool_id": tool_id,
        "name": tool.name,
        "title": tool.title,
        "shape": tool.shape,
        "input": tool.input,
    }
    return Event("tool_started", data, turn_id=turn_id, parent_id=parent)


def _update(
    state: CodexMapState,
    tool_id: str,
    status: str,
    turn_id: str | None,
    parent: str | None,
    *,
    output: str | None = None,
    diff: dict[str, Any] | None = None,
) -> Event:
    if status != "running":
        state.open_tools.pop(tool_id, None)
    data: dict[str, Any] = {"tool_id": tool_id, "status": status}
    if output is not None:
        data["output"] = output
    if diff is not None:
        data["diff"] = diff
    return Event("tool_updated", data, turn_id=turn_id, parent_id=parent)


def _declined(state: CodexMapState, item_id: str) -> str:
    note = state.review_notes.pop(item_id, None)
    return "Declined." if note is None else f"Declined by Codex's automatic reviewer: {note}"


def _file_events(
    item: dict[str, Any], state: CodexMapState, turn_id: str | None, parent: str | None, *, done: bool
) -> list[Event]:
    """One edit tool per file. The diff shows as soon as it is proposed, above any approval card."""
    item_id = str(item.get("id") or "")
    status = _STATUS.get(str(item.get("status")), "running") if done else "running"
    note = _declined(state, item_id) if done and item.get("status") == "declined" else None
    events: list[Event] = []
    for i, diff in enumerate(file_diffs(item.get("changes") or [])):
        tool_id = item_id if i == 0 else f"{item_id}:{i + 1}"
        started = tool_id in state.open_tools
        if not started:
            tool = _Tool("edit", _name(diff["path"]), "edit", {"file_path": diff["path"]})
            events.append(_start(state, tool_id, tool, turn_id, parent))
        events.append(
            _update(
                state, tool_id, status, turn_id, parent, output=note,
                diff=None if started and done else diff,
            )
        )
    return events


def _message_events(
    item: dict[str, Any], state: CodexMapState, turn_id: str | None, parent: str | None
) -> list[Event]:
    item_id, text = str(item.get("id") or ""), str(item.get("text") or "")
    questions = item.get("questions")
    if item.get("delivery") == "async" and questions:
        # Codex goes on working, or sleeps until it is answered, so the card can be answered at once.
        data = {
            "request_id": item_id,
            "kind": "question",
            "answer_by": "request",
            "questions": [
                {
                    "question": str(q.get("title") or q.get("question") or ""),
                    "options": [{"label": str(o)} for o in q.get("options") or []],
                    "multi": False,
                }
                for q in questions
                if isinstance(q, dict)
            ],
            "outside_sandbox": False,
        }
        return [Event("request_opened", data, turn_id=turn_id, parent_id=parent)]
    if not text or item_id in state.streamed:
        return []
    return [Event("text", {"text": text, "message_id": item_id}, turn_id=turn_id, parent_id=parent)]


def _agent_events(
    item: dict[str, Any], state: CodexMapState, turn_id: str | None, parent: str | None
) -> list[Event]:
    child, kind = str(item.get("agentThreadId") or ""), item.get("kind")
    if kind == "started":
        if child in state.children:
            return []
        tool_id = str(item.get("id") or f"agent-{child}")
        state.children[child] = tool_id
        tool = _Tool("agent", str(item.get("agentPath") or "subagent"), "other", {})
        return [_start(state, tool_id, tool, turn_id, parent)]
    tool_id = state.children.get(child, "")
    if kind in ("completed", "interrupted") and tool_id in state.open_tools:
        status = "done" if kind == "completed" else "failed"
        return [_update(state, tool_id, status, turn_id, state.open_tools[tool_id])]
    return []


def _item_events(
    item: dict[str, Any],
    state: CodexMapState,
    turn_id: str | None,
    parent: str | None,
    *,
    done: bool,
) -> list[Event]:
    kind, item_id = item.get("type"), str(item.get("id") or "")
    if kind in _QUIET_ITEMS:
        return []
    if kind == "agentMessage":
        return _message_events(item, state, turn_id, parent) if done else []
    if kind == "reasoning":
        parts = [str(s) for s in item.get("summary") or item.get("content") or [] if s]
        if not done or not parts or item_id in state.streamed:
            return []
        data = {"text": "\n\n".join(parts), "message_id": item_id}
        return [Event("thinking", data, turn_id=turn_id, parent_id=parent)]
    if kind == "plan":
        if not done or not str(item.get("text") or "").strip():
            return []
        if parent is not None:
            data = {"text": str(item["text"]), "message_id": item_id}
            return [Event("text", data, turn_id=turn_id, parent_id=parent)]
        data = {
            "request_id": item_id,
            "kind": "plan",
            "answer_by": "message",
            "plan": str(item["text"]),
            "outside_sandbox": False,
        }
        return [Event("request_opened", data, turn_id=turn_id)]
    if kind == "contextCompaction":
        return [Event("history_cleared", {"how": "compact"}, turn_id=turn_id)] if done and not parent else []
    if kind == "subAgentActivity":
        return _agent_events(item, state, turn_id, parent) if not done else []
    if kind == "fileChange":
        state.items[item_id] = item
        return _file_events(item, state, turn_id, parent, done=done)

    if kind == "webSearch" and not done:
        return []  # what it searched for may only be known at the end
    tool = _describe(item)
    if tool is None:
        return _unknown(state, f"item type {kind!r}", item, turn_id)
    events = [] if item_id in state.open_tools else [_start(state, item_id, tool, turn_id, parent)]
    if done:
        status = _STATUS.get(str(item.get("status") or "completed"), "done")
        output = _declined(state, item_id) if item.get("status") == "declined" else tool.output
        events.append(_update(state, item_id, status, turn_id, parent, output=output))
    return events


def _unknown(state: CodexMapState, what: str, raw: Any, turn_id: str | None) -> list[Event]:
    """One card per unfamiliar thing, so a Codex update cannot fill a chat with them."""
    if what in state.reported:
        return []
    state.reported.add(what)
    data = {"message": f"Codex sent something Bridge does not know: {what}", "raw": raw}
    return [Event("error", data, turn_id=turn_id)]


def _checklist(params: dict[str, Any], state: CodexMapState, turn_id: str | None, parent: str | None) -> list[Event]:
    steps = [s for s in params.get("plan") or [] if isinstance(s, dict)]
    tool_id = f"checklist-{params.get('turnId') or turn_id}"
    events: list[Event] = []
    if tool_id not in state.shown_checklists:
        state.shown_checklists.add(tool_id)
        events.append(_start(state, tool_id, _Tool("checklist", "Checklist", "other", {}), turn_id, parent))
    lines = [f"{_CHECK.get(str(s.get('status')), '[ ]')} {s.get('step') or ''}" for s in steps]
    done = all(s.get("status") == "completed" for s in steps)
    events.append(
        _update(state, tool_id, "done" if done else "running", turn_id, parent, output="\n".join(lines))
    )
    return events


# ---- notifications ----


def map_notification(
    method: str, params: dict[str, Any], state: CodexMapState, turn_id: str | None
) -> list[Event]:
    """Events for one notification. Turns, settings and withdrawals are the session's own work."""
    if method in IGNORED_NOTIFICATIONS:
        return []
    if method not in MAPPED_NOTIFICATIONS:
        return _unknown(state, f"message {method!r}", params, turn_id)

    thread = params.get("threadId")
    is_main = thread in (None, state.thread_id)
    if method == "thread/tokenUsage/updated":
        usage = params.get("tokenUsage") if isinstance(params.get("tokenUsage"), dict) else {}
        last = usage.get("last") if isinstance(usage.get("last"), dict) else {}
        used, size = last.get("totalTokens"), usage.get("modelContextWindow")
        if is_main and isinstance(used, int) and used > 0 and isinstance(size, int) and size > 0:
            return [Event("context", {"used": used, "size": size}, turn_id=turn_id)]
        return []
    if method == "thread/name/updated":
        name = params.get("threadName")
        return [Event("title", {"title": name}, turn_id=turn_id)] if is_main and name else []
    if method == "model/rerouted":
        text = f"Codex switched the model from {params.get('fromModel')} to {params.get('toModel')}"
        return [Event("error", {"message": f"{text} ({params.get('reason')})."}, turn_id=turn_id)]
    if method == "item/autoApprovalReview/completed":
        review = params.get("review") if isinstance(params.get("review"), dict) else {}
        if params.get("targetItemId") and review.get("status") in ("denied", "timedOut", "aborted"):
            reason = str(review.get("rationale") or review["status"])
            state.review_notes[str(params["targetItemId"])] = reason
        return []

    events: list[Event] = []
    parent: str | None = None
    if not is_main:
        child = str(thread)
        if child not in state.children:
            tool_id = f"agent-{child}"
            state.children[child] = tool_id
            events.append(_start(state, tool_id, _Tool("agent", "subagent", "other", {}), turn_id, None))
        parent = state.children[child]

    if method in ("item/started", "item/completed"):
        item = params.get("item") if isinstance(params.get("item"), dict) else {}
        return events + _item_events(item, state, turn_id, parent, done=method == "item/completed")
    if method == "item/fileChange/patchUpdated":
        item = {**state.items.get(str(params.get("itemId")), {}), "id": params.get("itemId")}
        item["changes"] = params.get("changes") or []
        state.items[str(params.get("itemId"))] = item
        return events + _file_events(item, state, turn_id, parent, done=False)
    if method == "turn/plan/updated":
        return events + _checklist(params, state, turn_id, parent)

    item_id = str(params.get("itemId") or "")
    if method == "item/reasoning/summaryPartAdded":
        delta = "\n\n" if item_id in state.streamed else ""
    else:
        delta = str(params.get("delta") or "")
    if delta and method in (
        "item/agentMessage/delta",
        "item/reasoning/summaryTextDelta",
        "item/reasoning/summaryPartAdded",
        "item/reasoning/textDelta",
    ):
        state.streamed.add(item_id)
        kind = "text" if method == "item/agentMessage/delta" else "thinking"
        data = {"text": delta, "message_id": item_id}
        events.append(Event(kind, data, turn_id=turn_id, parent_id=parent))
    return events


def finish_checklists(state: CodexMapState, turn_id: str | None) -> list[Event]:
    """Codex can end a turn without ticking every step, and the row must not run on."""
    return [
        _update(state, tool_id, "done", turn_id, parent)
        for tool_id, parent in list(state.open_tools.items())
        if tool_id.startswith("checklist-")
    ]


def finish_agent(state: CodexMapState, thread: str, ok: bool, turn_id: str | None) -> list[Event]:
    """A subagent's turn ended. Codex does not always say so on the parent's thread as well."""
    tool_id = state.children.get(thread, "")
    if tool_id not in state.open_tools:
        return []
    return [_update(state, tool_id, "done" if ok else "failed", turn_id, state.open_tools[tool_id])]


def close_open_tools(state: CodexMapState, turn_id: str | None) -> list[Event]:
    """Mark every tool still running as failed: the turn was interrupted or died."""
    return [
        _update(state, tool_id, "failed", turn_id, parent)
        for tool_id, parent in list(state.open_tools.items())
    ]


# ---- requests ----


def _is_mcp_approval(params: dict[str, Any]) -> bool:
    meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
    schema = params.get("requestedSchema") if isinstance(params.get("requestedSchema"), dict) else {}
    return (
        params.get("mode") == "form"
        and meta.get("codex_approval_kind") == "mcp_tool_call"
        and not schema.get("properties")
    )


def request_event(
    method: str,
    params: dict[str, Any],
    state: CodexMapState,
    *,
    request_id: str,
    turn_id: str | None,
    outside: bool,
) -> Event | None:
    """The card for a Codex request, or None for one Bridge does not show."""
    thread = params.get("threadId")
    parent = None if thread in (None, state.thread_id) else state.children.get(str(thread))
    reason = str(params.get("reason") or "")
    data: dict[str, Any] = {"request_id": request_id, "answer_by": "request"}

    if method == "item/tool/requestUserInput":
        data["kind"] = "question"
        data["outside_sandbox"] = False
        data["questions"] = []
        for q in params.get("questions") or []:
            entry: dict[str, Any] = {
                "question": str(q.get("question") or ""),
                "options": [
                    {k: str(o[k]) for k in ("label", "description") if o.get(k)}
                    for o in q.get("options") or []
                    if isinstance(o, dict)
                ],
                "multi": False,
            }
            if q.get("header"):
                entry["header"] = str(q["header"])
            data["questions"].append(entry)
        return Event("request_opened", data, turn_id=turn_id, parent_id=parent)

    notes: list[str] = []
    if method == "item/commandExecution/requestApproval":
        command = params.get("command")
        tool: dict[str, Any] = {"name": "shell", "shape": "other", "raw": {}}
        if isinstance(command, str):
            tool = {
                "name": "shell",
                "shape": "command",
                "command": unwrap_command(command),
                "raw": {"command": command, "cwd": params.get("cwd")},
            }
        # Everything that changes what an Allow means goes on the card, not only into the raw data.
        if params.get("kind") == "writeStdin":
            notes.append("Codex wants to type this into a running command.")
        network = params.get("networkApprovalContext")
        if isinstance(network, dict):
            notes.append(f"Network access to {network.get('host')} ({network.get('protocol')})")
        extra = _compact(params.get("additionalPermissions"))
        if extra:
            notes.append(f"Extra access: {json.dumps(extra, ensure_ascii=False)}")
        cwd = str(params.get("cwd") or "")
        if cwd and os.path.normcase(os.path.normpath(cwd)) != os.path.normcase(os.path.normpath(state.folder)):
            notes.append(f"Runs in {cwd}")
    elif method == "item/fileChange/requestApproval":
        if params.get("grantRoot"):  # would allow a whole folder for the rest of the session
            return None
        item = state.items.get(str(params.get("itemId")), {})
        paths = [d["path"] for d in file_diffs(item.get("changes") or [])]
        tool = {"name": "edit", "shape": "edit", "raw": {"paths": paths}}
        if paths:
            tool["path"] = "\n".join(paths)
    elif method == "item/permissions/requestApproval":
        tool = {"name": "extra permissions", "shape": "other", "raw": _asked(params)}
    elif method == "mcpServer/elicitation/request" and _is_mcp_approval(params):
        meta = params["_meta"]
        args = meta.get("tool_params")
        tool = {
            "name": f"mcp__{params.get('serverName')}__{meta.get('tool_name')}",
            "shape": "other",
            "raw": dict(args) if isinstance(args, dict) else {},
        }
        reason = str(params.get("message") or "")
        outside = False
    else:
        return None

    data |= {"kind": "permission", "tool": tool, "outside_sandbox": outside}
    lines = [line for line in (reason, *notes) if line]
    if lines:
        data["reason"] = "\n".join(lines)
    return Event("request_opened", data, turn_id=turn_id, parent_id=parent)


def is_plain_command(method: str, params: dict[str, Any], folder: str) -> bool:
    """Whether Codex asks to run one command in this folder out of its sandbox, and for nothing else."""
    cwd = params.get("cwd")
    return (
        method == "item/commandExecution/requestApproval"
        and isinstance(params.get("command"), str)
        and params.get("kind") in (None, "command")
        and params.get("environmentId") in (None, "local")
        and not params.get("networkApprovalContext")
        and not params.get("additionalPermissions")
        and isinstance(cwd, str)
        and os.path.normcase(os.path.normpath(cwd)) == os.path.normcase(os.path.normpath(folder))
    )


def _compact(value: Any) -> Any:
    """A copy without the empty parts."""
    if isinstance(value, dict):
        kept = {k: _compact(v) for k, v in value.items()}
        return {k: v for k, v in kept.items() if v not in (None, {}, [])}
    return value


def _asked(params: dict[str, Any]) -> dict[str, Any]:
    asked = params.get("permissions") if isinstance(params.get("permissions"), dict) else {}
    return {k: v for k, v in asked.items() if k in ("fileSystem", "network") and v}


def request_reply(method: str, params: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """Codex's reply for the operator's answer: always a one-time one, never a standing permission."""
    allow = answer.get("allow") is True
    if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        return {"decision": "accept" if allow else "decline"}
    if method == "item/permissions/requestApproval":
        return {"permissions": _asked(params) if allow else {}, "scope": "turn"}
    if method == "mcpServer/elicitation/request":
        return {"action": "accept", "content": {}} if allow else {"action": "decline"}
    if method == "item/tool/requestUserInput":
        given = answer.get("answers") if isinstance(answer.get("answers"), dict) else {}
        return {
            "answers": {
                str(q["id"]): {"answers": [str(given[q["question"]])]}
                for q in params.get("questions") or []
                if q.get("question") in given
            }
        }
    raise ValueError(f"Bridge has no reply for {method!r}")


def refuse_reply(method: str) -> dict[str, Any] | None:
    """The reply that refuses a request; None when only an error reply can."""
    if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        return {"decision": "decline"}
    if method in ("applyPatchApproval", "execCommandApproval"):  # the older protocol's names
        return {"decision": "denied"}
    if method == "item/permissions/requestApproval":
        return {"permissions": {}, "scope": "turn"}
    if method == "mcpServer/elicitation/request":
        return {"action": "decline"}
    if method == "item/tool/requestUserInput":
        return {"answers": {}}
    return None
