"""The one text of a card (docs/phone.md, "A card"): everything the window's card shows, as JSON in a fixed order.

A phone shows this text as it stands and hashes it, so the same record has to give the same text every time. An
answer is judged by the text too: what was shown is what is answered.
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
# Old lines times new lines up to which two texts are compared. A card is written on Bridge's loop, and more would hold up every chat.
_MAX_PAIRS = 1_000_000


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
    most = min(len(before), len(after))
    head = next((i for i in range(most) if before[i] != after[i]), most)
    tail = next((i for i in range(most - head) if before[-1 - i] != after[-1 - i]), most - head)
    gone, come = before[head : len(before) - tail], after[head : len(after) - tail]
    if len(gone) * len(come) > _MAX_PAIRS:
        changed = [*(f"-{line}" for line in gone), *(f"+{line}" for line in come)]
    else:  # without its three lines of heading, which are written here for the whole text
        changed = list(difflib.unified_diff(gone, come, n=len(gone) + len(come), lineterm=""))[3:]
    old_range, new_range = ("1" if len(lines) == 1 else f"1,{len(lines)}" for lines in (before, after))
    lines = [f"--- a/{path}", f"+++ b/{path}", f"@@ -{old_range} +{new_range} @@"]
    lines += [*(f" {line}" for line in before[:head]), *changed, *(f" {line}" for line in before[len(before) - tail :])]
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
            "id": f"q{number}",  # the page numbers them the same way (gui/js/cards.js)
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


def whole(text: str | None) -> str | None:
    """The text if it is small enough to be sent anywhere; a bigger one is answered at the computer."""
    return text if text is not None and len(text.encode("utf-8")) <= MAX_BYTES else None


# ---- answers ----

# The contract's kinds of answer; those that may carry a note.
_TAKES_NOTE = frozenset({"deny", "send_back"})


def fits(card: str, answer: dict[str, Any]) -> str | None:
    """Why this answer does not fit the card, in a sentence for whoever gave it. None when it fits."""
    said = json.loads(card)
    if not isinstance(answer, dict) or not isinstance(answer.get("kind"), str) or answer["kind"] not in said["answers"]:
        return "This card does not take that kind of answer."
    note = answer.get("note")
    if note is not None and not isinstance(note, str):
        return "A note has to be text."
    if note and not (answer["kind"] in _TAKES_NOTE and said["deny_note"]):
        return "This answer takes no note."
    if answer["kind"] != "answers":
        return None
    given = answer.get("answers")
    if not isinstance(given, dict):
        return "The answers are missing."
    if set(given) - {question["id"] for question in said["questions"]}:
        return "There is an answer for a question that this card does not have."
    for question in said["questions"]:
        each, asked = given.get(question["id"], []), question["text"]
        if not isinstance(each, list) or not all(isinstance(one, str) for one in each):
            return f"The answer to “{asked}” has to be a list of texts."
        each = _said(each)
        if not each:
            return f"“{asked}” has no answer."
        if len(each) > 1 and not question["many"]:
            return f"“{asked}” takes one answer."
        if not question["own_words"] and set(each) - {choice["label"] for choice in question["choices"]}:
            return f"“{asked}” takes only the choices that are offered."
    return None


def _said(each: list[str]) -> list[str]:
    return [one for one in each if one.strip()]


def _answered(said: dict[str, Any], answer: dict[str, Any]) -> list[tuple[str, str]]:
    return [(question["text"], ", ".join(_said(answer["answers"][question["id"]]))) for question in said["questions"]]


def as_message(card: str, answer: dict[str, Any]) -> str:
    """An answer that fits, as the message a tool takes for one."""
    said = json.loads(card)
    if said["kind"] == "question":
        answered = _answered(said, answer)
        return answered[0][1] if len(answered) == 1 else "\n".join(f"{question}: {words}" for question, words in answered)
    if said["kind"] != "plan":
        raise ValueError("A permission is never answered by a message.")
    if answer["kind"] == "approve":
        return "Approved."
    note = (answer.get("note") or "").strip()
    return f"Rejected: {note}" if note else "Rejected."


def as_tool_answer(card: str, answer: dict[str, Any]) -> dict[str, Any]:
    """An answer that fits, in the form an adapter takes and the window sends."""
    said = json.loads(card)
    if said["kind"] == "question":
        return {"answers": dict(_answered(said, answer))}
    name = "approve" if said["kind"] == "plan" else "allow"
    return {name: answer["kind"] == name, "note": (answer.get("note") or "").strip() or None}
