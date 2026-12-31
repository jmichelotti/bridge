"""The one text of a card (docs/phone.md, "A card"): everything the window's card shows, as JSON in a fixed order.

A phone shows this text as it stands and hashes it, so the same record has to give the same text every time.
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from bridge.events import clean

MAX_BYTES = 256 * 1024
_ANSWERS = {"permission": ["allow", "deny"], "question": ["answers"], "plan": ["approve", "send_back"]}
# Ids that only join records, the hashes, and what Bridge says about the card: no values of the tool. `shape` and
# `outside_sandbox` are Bridge's own reading of the call; the second is one of the reasons.
_NOT_A_VALUE = frozenset({"request_id", "kind", "answer_by", "input_hash", "card", "card_hash", "tool_name", "deny_note", "tool", "questions", "plan", "reason", "outside_sandbox"})
_TEXT_NAMES = frozenset({"description", "task", "prompt"})


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _field(label: str, text: str, style: str) -> dict[str, str]:
    return {"label": label, "text": text, "style": style}


def _more(name: str, value: Any) -> dict[str, str]:
    return _field("more", f"{name}: {_json(value)}", "code")


def title_of(data: dict[str, Any]) -> str:
    """What a card is about, also for its line in a chat."""
    kind, tool = data.get("kind"), _dict(data.get("tool"))
    if kind == "question":
        header = next((str(q["header"]) for q in data.get("questions") or [] if _dict(q).get("header")), "")
        return header or "Question"
    if kind == "plan":
        heading = next((line.lstrip("#").strip() for line in str(data.get("plan") or "").splitlines() if line.startswith("#")), "")
        return heading or "Plan approval"
    if tool.get("shape") == "helper":
        return "Give work to another model?" if _dict(tool.get("raw")).get("look_in") == "work" else "Ask another model?"
    return str(tool.get("name") or "Permission")


def _change(path: str, old: str, new: str) -> str:
    # Split at "\n" alone, so that an end of line that came or went is seen, and with all lines: nothing is left out.
    before, after = old.split("\n"), new.split("\n")
    lines = difflib.unified_diff(before, after, f"a/{path}", f"b/{path}", n=len(before) + len(after), lineterm="")
    return "".join(f"{line}\n" for line in lines)


def _tool_fields(tool: dict[str, Any]) -> list[dict[str, str]]:
    fields: list[dict[str, str]] = []
    raw = dict(_dict(tool.get("raw")))
    shown: dict[str, Any] = {}
    for name, label in (("command", "command"), ("path", "path"), ("workdir", "directory")):
        value = tool.get(name)
        if isinstance(value, str) and value:
            fields.append(_field(label, value, "code"))
            shown[name] = value
    old, new = raw.get("old_string"), raw.get("new_string")
    if isinstance(old, str) and isinstance(new, str) and old != new:
        fields.append(_field("diff", _change(str(raw.get("file_path") or tool.get("path") or "file"), old, new), "change"))
        del raw["old_string"], raw["new_string"]
    for name, value in raw.items():
        if value == shown.get("command") and name == "command" or value == shown.get("path") and name in ("file_path", "path", "filepath"):
            continue
        if name in _TEXT_NAMES and isinstance(value, str):
            fields.append(_field(name, value, "text"))
        elif name == "content" and isinstance(value, str):
            fields.append(_field(name, value, "code"))
        else:
            fields.append(_more(name, value))
    fields += [_more(name, value) for name, value in tool.items() if name not in ("name", "shape", "command", "path", "workdir", "raw")]
    for name in ("command", "path", "workdir", "raw"):  # not the text or object that each usually is
        value = tool.get(name)
        if value is not None and not isinstance(value, dict if name == "raw" else str):
            fields.append(_more(name, value))
    return fields


def _questions(given: Any) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    questions, more = [], []
    for number, raw in enumerate(given or [], 1):
        q = _dict(raw)
        choices = []
        for option in q.get("options") or []:
            o = _dict(option)
            note = o.get("description")
            choices.append({"label": str(o.get("label") or ""), "note": str(note) if note else None})
            more += [_more(f"question {number}, choice {name}", value) for name, value in o.items() if name not in ("label", "description")]
        header = q.get("header")
        questions.append({
            "id": f"q{number}",
            "text": str(q.get("question") or ""),
            "header": str(header) if header else None,
            "many": bool(q.get("multi")),
            "own_words": True,  # the window always has a line to write in
            "choices": choices,
        })
        more += [_more(f"question {number}, {name}", value) for name, value in q.items() if name not in ("question", "header", "multi", "options")]
    return questions, more


def card_text(data: dict[str, Any]) -> str:
    """The contract's JSON from a `request_opened`'s data, with `tool_name` and `deny_note` put in by the caller."""
    kind = str(data.get("kind") or "permission")
    tool = _dict(data.get("tool"))
    reasons = [line for line in str(data.get("reason") or "").split("\n") if line]
    if data.get("outside_sandbox"):
        reasons.append("Shell command requesting execution outside the sandbox." if tool.get("shape") == "command" else "Outside sandbox")
    fields = _tool_fields(tool) if tool else []
    questions, more = _questions(data.get("questions")) if data.get("questions") else ([], [])
    fields += more
    fields += [_more(name, value) for name, value in data.items() if name not in _NOT_A_VALUE]
    plan = data.get("plan")
    card = {
        "card": 1,
        "id": str(data.get("request_id") or ""),
        "kind": kind,
        "tool": str(data.get("tool_name") or ""),
        "title": title_of(data),
        "reasons": reasons,
        "fields": fields,
        "questions": questions,
        "plan": str(plan) if kind == "plan" and plan is not None else None,
        "answers": list(_ANSWERS.get(kind, _ANSWERS["permission"])),
        "deny_note": kind != "question" and bool(data.get("deny_note")),
    }
    return clean(_json(card))
