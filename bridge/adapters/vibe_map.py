"""Pure mapping between vibe-app-server messages and Bridge events (ON-037).

Vibe reports a chat as history entries that are added once and then patched. This keeps each entry, applies its patches
and reports what changed. Message shapes are vibe 3.1.0's; see the harness design for what was observed.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Any

from bridge.events import Event

_API_ERROR = re.compile(r"API error occurred: Status (\d+)\. Body: (\{.*\})\s*", re.DOTALL)

MAPPED_NOTIFICATIONS: frozenset[str] = frozenset(
    {
        # Handled by the session itself.
        "turn/started",
        "turn/completed",
        "runtime/updated",
        # Mapped here.
        "history/entryAdded",
        "history/entryUpdated",
        "session/statsUpdated",
        "session/childSessionUpdated",
        "warning",
        "error",
    }
)

IGNORED_NOTIFICATIONS: frozenset[str] = frozenset(
    {
        "artifacts/created",
        "artifacts/updated",
        "connector_catalog/authRequired",
        "mcp_catalog/authRequired",
        "session/compacted",
        "session/contextCleared",
        "session/snapshot",
        "session/updated",
        "turn/queueUpdated",
        "turn/retrying",
    }
)

_HOUSEKEEPING = frozenset({"self.wait", "self.sleep", "search_tool_functions"})
_TERMINAL = {"completed": "done", "failed": "failed", "cancelled": "failed", "skipped": "failed"}
_CHECK = {"completed": "[x]", "in_progress": "[~]", "pending": "[ ]", "cancelled": "[-]"}


@dataclass
class VibeMapState:
    session_id: str
    folder: str = ""
    entries: dict[str, dict[str, Any]] = field(default_factory=dict)
    # entry id -> (message id, the text shown under it so far)
    shown: dict[str, tuple[str, str]] = field(default_factory=dict)
    # running tool id -> the tool it is nested under
    open_tools: dict[str, str | None] = field(default_factory=dict)
    started: set[str] = field(default_factory=set)
    last_update: dict[str, dict[str, Any]] = field(default_factory=dict)
    # subagent session id -> the tool its cards are nested under
    children: dict[str, str] = field(default_factory=dict)
    ran: set[str] = field(default_factory=set)  # subagents that have been seen working
    compacted: bool = False  # since the session last cleared it
    reported: set[str] = field(default_factory=set)

    def agent_for(self, child: str) -> str | None:
        return self.children.get(child)

    def adopt_child(self, child: str, turn_id: str | None) -> list[Event]:
        """Give a subagent whose start was not seen a tool of its own."""
        if child in self.children:
            return []
        self.children[child] = f"agent-{child}"
        return [_start(self, f"agent-{child}", _Tool("agent", "subagent", "other", {}), turn_id, None)]


# ---- patches ----


def apply_patch(doc: dict[str, Any], ops: Any) -> None:
    """Apply Vibe's patch: JSON Patch plus ``append``. An operation that does not fit is skipped."""
    for op in ops if isinstance(ops, list) else []:
        if not isinstance(op, dict) or not isinstance(op.get("path"), str):
            continue
        parts = [p.replace("~1", "/").replace("~0", "~") for p in op["path"].split("/")[1:]]
        if not parts:
            continue
        try:
            at: Any = doc
            for part in parts[:-1]:
                at = at[int(part)] if isinstance(at, list) else at[part]
            _apply(at, parts[-1], str(op.get("op")), op.get("value"))
        except (KeyError, IndexError, TypeError, ValueError):
            continue


def _apply(at: Any, key: str, op: str, value: Any) -> None:
    if isinstance(at, list):
        if op == "add":
            at.insert(len(at) if key == "-" else int(key), value)
        elif op == "replace":
            at[int(key)] = value
        elif op == "remove":
            at.pop(int(key))
        elif op == "append":
            at[int(key)] += value
    elif isinstance(at, dict):
        if op in ("add", "replace"):
            at[key] = value
        elif op == "remove":
            at.pop(key)
        elif op == "append":
            before = at.get(key)
            at[key] = value if before is None else before + value


# ---- helpers ----


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _short(text: str, limit: int = 80) -> str:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= limit else line[: limit - 3] + "..."


def _name(path: str) -> str:
    return PureWindowsPath(path).name or path


def _lines(text: str) -> list[str]:
    return text.splitlines()


@dataclass(frozen=True)
class _Tool:
    name: str
    title: str
    shape: str
    input: dict[str, Any]


def _start(state: VibeMapState, tool_id: str, tool: _Tool, turn_id: str | None, parent: str | None) -> Event:
    state.started.add(tool_id)
    state.open_tools[tool_id] = parent
    data = {"tool_id": tool_id, "name": tool.name, "title": tool.title, "shape": tool.shape, "input": tool.input}
    return Event("tool_started", data, turn_id=turn_id, parent_id=parent)


def _update(
    state: VibeMapState,
    tool_id: str,
    status: str,
    turn_id: str | None,
    *,
    output: str | None = None,
    diff: dict[str, Any] | None = None,
) -> list[Event]:
    """One update, or none when it would say nothing new."""
    if tool_id not in state.open_tools:
        return []
    data: dict[str, Any] = {"tool_id": tool_id, "status": status}
    if output is not None:
        data["output"] = output
    if diff is not None:
        data["diff"] = diff
    if data == state.last_update.get(tool_id) or (status == "running" and len(data) == 2):
        return []
    parent = state.open_tools[tool_id]
    state.last_update[tool_id] = data
    if status != "running":
        state.open_tools.pop(tool_id)
        state.last_update.pop(tool_id)
    return [Event("tool_updated", data, turn_id=turn_id, parent_id=parent)]


def _unknown(state: VibeMapState, what: str, raw: Any, turn_id: str | None) -> list[Event]:
    """One card per unfamiliar thing, so a Vibe update cannot fill a chat with them."""
    if what in state.reported:
        return []
    state.reported.add(what)
    data = {"message": f"Mistral Vibe sent something Bridge does not know: {what}", "raw": raw}
    return [Event("error", data, turn_id=turn_id)]


def _notice(state: VibeMapState, message: Any, turn_id: str | None) -> list[Event]:
    text = str(message or "")
    if not text or text in state.reported:
        return []
    state.reported.add(text)
    return [Event("error", {"message": text}, turn_id=turn_id)]


# ---- diffs ----


def _hunk(old: str, new: str, old_start: int, new_start: int) -> dict[str, Any]:
    before, after = _lines(old), _lines(new)
    return {
        "oldStart": old_start,
        "oldLines": len(before),
        "newStart": new_start,
        "newLines": len(after),
        "lines": [f"-{line}" for line in before] + [f"+{line}" for line in after],
    }


def _edit_diff(data: dict[str, Any], output: dict[str, Any]) -> dict[str, Any] | None:
    path = str(output.get("file") or data.get("filePath") or "")
    made = [o for o in output.get("occurrences") or [] if isinstance(o, dict)]
    if made:
        hunks = []
        for o in made:
            start = o.get("startLine") or 1
            hunks.append(_hunk(str(o.get("oldText") or ""), str(o.get("newText") or ""), start, o.get("newStartLine") or start))
        return {"path": path, "hunks": hunks}
    changes = data.get("changes")
    if isinstance(changes, list):
        hunks, old_at, new_at = [], 1, 1
        for c in changes:
            if isinstance(c, dict):
                hunks.append(_hunk(str(c.get("oldString") or ""), str(c.get("newString") or ""), old_at, new_at))
                old_at += hunks[-1]["oldLines"] + 1
                new_at += hunks[-1]["newLines"] + 1
        return {"path": path, "hunks": hunks} if hunks else None
    if "newString" in data:
        return {"path": path, "old_text": str(data.get("oldString") or ""), "new_text": str(data.get("newString") or "")}
    return None


def _write_diff(data: dict[str, Any], output: dict[str, Any]) -> dict[str, Any] | None:
    if "content" not in data and "content" not in output:
        return None
    before = output.get("previousContent") if output.get("fileExisted") else None
    return {
        "path": str(output.get("filePath") or data.get("filePath") or ""),
        "old_text": str(before or ""),
        "new_text": str(output.get("content", data.get("content")) or ""),
    }


# ---- tools ----


def _describe(detail: dict[str, Any]) -> _Tool:
    kind, data = detail.get("kind"), _dict(detail.get("input"))
    path = str(data.get("filePath") or "")
    if kind == "shell":
        command = str(data.get("command") or "")
        return _Tool("shell", _short(command), "command", {"command": command})
    if kind == "file_read":
        return _Tool("read", _name(path), "read", {"file_path": path})
    if kind == "file_edit":
        return _Tool("edit", _name(path), "edit", {"file_path": path})
    if kind == "file_write":
        return _Tool("write", _name(path), "edit", {"file_path": path})
    if kind == "file_search":
        return _Tool("grep", _short(str(data.get("pattern") or "")), "other", data)
    if kind == "web_search":
        return _Tool("web_search", _short(str(data.get("query") or "")), "other", data)
    if kind == "web_fetch":
        return _Tool("web_fetch", _short(str(data.get("url") or "")), "other", data)
    if kind == "skill":
        return _Tool("skill", str(data.get("name") or "skill"), "other", data)
    if kind == "subagent":
        title = str(detail.get("agentName") or data.get("agent") or "subagent")
        return _Tool("agent", title, "other", {"prompt": str(data.get("task") or "")})
    name = str(detail.get("toolName") or "tool")
    raw = detail.get("input")
    return _Tool(name, name, "other", raw if isinstance(raw, dict) else {} if raw is None else {"input": raw})


def _output(kind: Any, entry_state: dict[str, Any]) -> str | None:
    """What a tool row shows as its output; None when there is nothing worth showing."""
    output, text = _dict(entry_state.get("output")), str(entry_state.get("outputText") or "")
    status = entry_state.get("status")
    if kind == "shell" and "stdout" in output:
        text = str(output.get("output") or "")
        if not text:
            text = str(output.get("stdout") or "")
            errors = str(output.get("stderr") or "")
            text += ("\n" if text and errors and not text.endswith("\n") else "") + errors
    elif kind == "file_read":
        text = str(output.get("content") or "")
    elif kind == "file_search":
        text = str(output.get("matches") or text)
    elif kind == "web_search" and output.get("answer"):
        text = str(output["answer"])
    elif kind == "web_fetch" and output.get("content"):
        text = str(output["content"])
    elif kind == "skill" and status == "completed":
        text = ""  # the skill's own instructions
    if status in ("failed", "cancelled", "skipped"):
        why = str(_dict(entry_state.get("error")).get("message") or entry_state.get("reason") or "")
        if why and why not in text:
            text = f"{text.rstrip()}\n{why}".lstrip() if text.strip() else why
    return text or None


def _effect_events(entry: dict[str, Any], state: VibeMapState, turn_id: str | None, parent: str | None) -> list[Event]:
    detail, entry_state, tool_id = _dict(entry.get("detail")), _dict(entry.get("state")), str(entry["id"])
    kind = detail.get("kind")
    if kind == "user_question" or detail.get("toolName") in _HOUSEKEEPING:
        return []
    status = _TERMINAL.get(str(entry_state.get("status")), "running")
    if kind == "todo":
        return _checklist(_dict(detail.get("input")), state, turn_id, parent)

    events: list[Event] = []
    if tool_id not in state.started:
        if detail.get("input") is None and status == "running":
            return []  # its arguments are still being written
        events.append(_start(state, tool_id, _describe(detail), turn_id, parent))
    if kind == "subagent":
        child = detail.get("childSessionId")
        if child and child not in state.children:
            state.children[str(child)] = tool_id
        if status == "done" and child and state.children.get(str(child)) == tool_id:
            return events  # started; the tool runs until the subagent has finished
        return events + _update(state, tool_id, status, turn_id, output=_output(kind, entry_state) if status == "failed" else None)

    data, output = _dict(detail.get("input")), _dict(entry_state.get("output"))
    diff = _edit_diff(data, output) if kind == "file_edit" else _write_diff(data, output) if kind == "file_write" else None
    text = _output(kind, entry_state)
    if diff is not None:
        text = text if status == "failed" else None
    return events + _update(state, tool_id, status, turn_id, output=text, diff=diff)


def _checklist(data: dict[str, Any], state: VibeMapState, turn_id: str | None, parent: str | None) -> list[Event]:
    todos = [t for t in data.get("todos") or [] if isinstance(t, dict)]
    if not todos:
        return []
    tool_id = f"checklist-{turn_id}"
    events: list[Event] = []
    if tool_id not in state.started:
        events.append(_start(state, tool_id, _Tool("checklist", "Checklist", "other", {}), turn_id, parent))
    state.open_tools.setdefault(tool_id, parent)  # it can be ticked off and then added to again
    lines = [f"{_CHECK.get(str(t.get('status')), '[ ]')} {t.get('content') or ''}" for t in todos]
    done = all(t.get("status") in ("completed", "cancelled") for t in todos)
    return events + _update(state, tool_id, "done" if done else "running", turn_id, output="\n".join(lines))


# ---- entries ----


def _text_events(entry: dict[str, Any], kind: str, text: str, state: VibeMapState, turn_id: str | None, parent: str | None) -> list[Event]:
    entry_id = str(entry["id"])
    message_id, before = state.shown.get(entry_id, (entry_id, ""))
    if not text.startswith(before):  # rewritten, not continued
        n = int(message_id.rpartition(":")[2]) + 1 if message_id != entry_id else 2
        message_id, before = f"{entry_id}:{n}", ""
    state.shown[entry_id] = (message_id, text)
    new = text[len(before):]
    return [Event(kind, {"text": new, "message_id": message_id}, turn_id=turn_id, parent_id=parent)] if new else []


def _entry_events(entry: dict[str, Any], state: VibeMapState, turn_id: str | None, parent: str | None) -> list[Event]:
    kind = entry.get("type")
    if kind == "message":
        if entry.get("role") != "assistant":
            return []
        blocks = [b for b in entry.get("content") or [] if isinstance(b, dict) and b.get("type") == "text"]
        return _text_events(entry, "text", "\n\n".join(str(b.get("text") or "") for b in blocks), state, turn_id, parent)
    if kind == "reasoning":
        return _text_events(entry, "thinking", str(entry.get("text") or ""), state, turn_id, parent)
    if kind == "effect":
        return _effect_events(entry, state, turn_id, parent)
    if kind == "callback":
        return []  # callback/call opens the card
    if kind == "checkpoint":
        if entry.get("kind") != "compaction" or _dict(entry.get("details")).get("trigger") == "manual":
            return []  # /compact reports its own end
        if entry.get("generationStatus") != "completed":
            return []
        state.compacted = True
        return [Event("history_cleared", {"how": "compact"}, turn_id=turn_id)]
    if kind == "notice":
        return _notice(state, entry.get("message"), turn_id) if entry.get("level") == "error" else []
    return _unknown(state, f"entry type {kind!r}", entry, turn_id)


def _history(method: str, params: dict[str, Any], state: VibeMapState, turn_id: str | None) -> list[Event]:
    if method == "history/entryAdded":
        entry = _dict(params.get("entry"))
        if not entry.get("id"):
            return []
        state.entries[str(entry["id"])] = entry
    else:
        found = state.entries.get(str(params.get("entryId")))
        if found is None:
            return []
        entry = found
        apply_patch(entry, params.get("patch"))
    session = params.get("sessionId")
    parent = None if session in (None, state.session_id) else state.children.get(str(session))
    events = _entry_events(entry, state, turn_id, parent)
    if entry.get("generationStatus") == "completed" and entry.get("type") != "callback":
        # Nothing follows a finished entry, and a long chat should not be kept in memory twice.
        state.entries.pop(str(entry["id"]), None)
        state.shown.pop(str(entry["id"]), None)
    return events


def closed_callback(method: str, params: dict[str, Any], state: VibeMapState) -> str | None:
    """The id of a request that this message says was withdrawn."""
    if method not in ("history/entryAdded", "history/entryUpdated"):
        return None
    entry_id = str(_dict(params.get("entry")).get("id") or params.get("entryId") or "")
    entry = state.entries.get(entry_id)
    if entry is None or entry.get("type") != "callback":
        return None
    status = _dict(entry.get("state")).get("status")
    if status == "open":
        return None
    state.entries.pop(entry_id)
    return str(entry.get("callbackId") or "") if status in ("cancelled", "expired") else None


# ---- subagents ----


def service_error(message: str) -> str:
    """Vibe passes on what its service refused as raw JSON. Keep the sentence in it."""
    found = _API_ERROR.fullmatch(message)
    if found:
        try:
            said = _dict(json.loads(found[2])).get("message")
        except ValueError:
            said = None
        if isinstance(said, str) and said.strip():
            return f"The service refused (status {found[1]}): {said.strip()}"
    return message


def child_status(params: dict[str, Any]) -> tuple[str, str]:
    """A subagent's session id and what it is doing."""
    child = _dict(params.get("childSession"))
    return str(child.get("id") or ""), str(_dict(child.get("status")).get("type") or "")


def finish_child(state: VibeMapState, child: str, ok: bool, turn_id: str | None) -> list[Event]:
    return _update(state, state.children.get(child, ""), "done" if ok else "failed", turn_id)


def _child_events(params: dict[str, Any], state: VibeMapState, turn_id: str | None) -> list[Event]:
    child, status = child_status(params)
    if not child:
        return []
    if status in ("running", "blocked"):
        state.ran.add(child)
        return []
    if child not in state.ran:
        return []  # it is reported idle before it starts, too
    state.ran.discard(child)
    return finish_child(state, child, status == "idle", turn_id)


# ---- notifications ----


def map_notification(method: str, params: dict[str, Any], state: VibeMapState, turn_id: str | None) -> list[Event]:
    """Events for one notification. Turns and the runtime state are the session's own work."""
    if method in ("history/entryAdded", "history/entryUpdated"):
        return _history(method, params, state, turn_id)
    if method == "session/statsUpdated":
        used, size = _dict(params.get("stats")).get("contextTokens"), params.get("contextWindow")
        if params.get("sessionId") in (None, state.session_id) and isinstance(used, int) and used > 0 and isinstance(size, int) and size > 0:
            return [Event("context", {"used": used, "size": size}, turn_id=turn_id)]
        return []
    if method == "session/childSessionUpdated":
        return _child_events(params, state, turn_id)
    if method in ("warning", "error"):
        return _notice(state, _dict(params.get(method)).get("message"), turn_id)
    if method in IGNORED_NOTIFICATIONS or method in MAPPED_NOTIFICATIONS:
        return []
    return _unknown(state, f"message {method!r}", params, turn_id)


def finish_checklists(state: VibeMapState, turn_id: str | None) -> list[Event]:
    """Vibe can end a turn without ticking every step, and the row must not run on."""
    open_lists = [t for t in state.open_tools if t.startswith("checklist-")]
    return [event for tool_id in open_lists for event in _update(state, tool_id, "done", turn_id)]


def close_open_tools(state: VibeMapState, turn_id: str | None) -> list[Event]:
    """Mark every tool still running as failed: the turn was interrupted or died."""
    return [event for tool_id in list(state.open_tools) for event in _update(state, tool_id, "failed", turn_id)]


# ---- requests ----


def callback_event(callback: dict[str, Any], state: VibeMapState, *, request_id: str, turn_id: str | None) -> Event | None:
    """The card for an approval or a question, or None for a kind Bridge does not know."""
    detail = _dict(callback.get("detail"))
    session = str(callback.get("sessionId") or state.session_id)
    parent = None if session == state.session_id else state.children.get(session)
    data: dict[str, Any] = {"request_id": request_id, "answer_by": "request", "outside_sandbox": False}

    if detail.get("kind") == "user_input":
        data |= {"kind": "question", "questions": [_question(q) for q in _questions(detail)]}
        return Event("request_opened", data, turn_id=turn_id, parent_id=parent)
    if detail.get("kind") != "approval":
        return None

    effect = _dict(detail.get("effect"))
    shown = _describe(effect)
    tool: dict[str, Any] = {"name": shown.name, "shape": shown.shape, "raw": shown.input}
    # Everything that changes what an Allow means goes on the card, not only into the raw data.
    lines = [str(detail.get("reason") or "")]
    if shown.shape == "command":
        tool["command"] = shown.input["command"]
    elif shown.shape in ("edit", "read"):
        path = shown.input["file_path"]
        if path:
            tool["path"] = path
        else:
            tool["raw"] = {}
    else:
        lines.append(str(effect.get("toolName") or ""))
    if effect.get("kind") == "file_edit":
        asked = _dict(effect.get("input"))
        changes = asked.get("changes")
        if any(_dict(c).get("replaceAll") is True for c in (asked, *(changes if isinstance(changes, list) else []))):
            lines.append("Replaces every match in the file, not only one.")
    outside = [
        str(p.get("invocationPattern") or "")
        for p in detail.get("requiredPermissions") or []
        if isinstance(p, dict) and p.get("scope") == "outside_directory"
    ]
    if outside:
        lines.append(f"Outside the folder: {', '.join(dict.fromkeys(outside))}")
    data |= {"kind": "permission", "tool": tool}
    if any(lines):
        data["reason"] = "\n".join(line for line in lines if line)
    return Event("request_opened", data, turn_id=turn_id, parent_id=parent)


def is_plain_command(callback: dict[str, Any]) -> bool:
    """Whether Vibe asks to run one command in the chat's folder, and for nothing else."""
    detail = _dict(callback.get("detail"))
    effect, needs = _dict(detail.get("effect")), detail.get("requiredPermissions")
    given = _dict(effect.get("input"))
    return (
        detail.get("kind") == "approval"
        and effect.get("kind") == "shell"
        and not detail.get("reason")
        and isinstance(given.get("command"), str)
        and given.keys() <= {"command", "timeout"}
        and isinstance(needs, list)
        and all(_dict(p).get("scope") == "command_pattern" for p in needs)
    )


def _questions(detail: dict[str, Any]) -> list[dict[str, Any]]:
    return [q for q in _dict(detail.get("request")).get("questions") or [] if isinstance(q, dict)]


def _question(q: dict[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "question": str(q.get("question") or ""),
        "options": [
            {k: str(o[k]) for k in ("label", "description") if o.get(k)}
            for o in q.get("options") or []
            if isinstance(o, dict)
        ],
        "multi": q.get("multiSelect") is True,
    }
    if q.get("header"):
        entry["header"] = str(q["header"])
    return entry


def _approval(allow: bool) -> dict[str, Any]:
    # Never one of the answers Vibe would remember: approve_for_session, approve_permanently or a path scope.
    return {"type": "approval", "decision": {"type": "approve" if allow else "deny"}, "feedback": None}


def callback_output(callback: dict[str, Any], answer: dict[str, Any]) -> dict[str, Any]:
    """Vibe's form of the operator's answer."""
    detail = _dict(callback.get("detail"))
    if detail.get("kind") != "user_input":
        return _approval(answer.get("allow") is True)
    given = _dict(answer.get("answers"))
    answers = []
    for q in _questions(detail):
        text = str(given.get(q.get("question")) or "")
        if text:
            labels = {str(_dict(o).get("label")) for o in q.get("options") or []}
            parts = [text] if text in labels or q.get("multiSelect") is not True else text.split(", ")
            answers.append({"question": str(q["question"]), "answer": text, "isOther": any(p not in labels for p in parts)})
    return {"type": "user_input", "result": {"answers": answers, "cancelled": not answers}}


def refuse_output(callback: dict[str, Any]) -> dict[str, Any] | None:
    """The answer that refuses a request; None for a kind Bridge does not know."""
    kind = _dict(callback.get("detail")).get("kind")
    if kind == "approval":
        return _approval(False)
    if kind == "user_input":
        return {"type": "user_input", "result": {"answers": [], "cancelled": True}}
    return None


def helper_may(effect: dict[str, Any], kind: str) -> bool:
    """Whether Bridge says yes to a helper's request by itself: only to a web helper's searches, by the tool's own name."""
    return kind == "web" and effect.get("toolName") in ("web_search", "connector_web_search.web_search")


def describe_unknown(callback: dict[str, Any]) -> str:
    return _short(str(callback.get("title") or json.dumps(callback.get("detail"), ensure_ascii=False)), 200)
