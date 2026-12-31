from __future__ import annotations

import base64
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "fixtures" / "phone"


def write_json(name: str, obj: dict) -> None:
    path = OUT / name
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(obj, ensure_ascii=False, indent=2))
        handle.write("\n")


def ts(step: int) -> int:
    base = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp())
    return base + step * 60


def folder_id(rel: str) -> str:
    norm = "/".join(part for part in rel.replace("\\", "/").split("/") if part not in ("", "."))
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def short_hash(seed: str, length: int) -> str:
    return hashlib.sha256(seed.encode("utf-8")).hexdigest()[:length]


def chat_id(seed: str) -> str:
    return short_hash(seed, 12)


def turn_id(seed: str) -> str:
    return "turn-" + short_hash(seed, 10)


def uuid_text(n: int) -> str:
    return f"8f1c2d3e-4a5b-4c6d-8e7f-{n:012x}"


def action_id(n: int) -> str:
    return uuid_text(n)


def choice(value: str, label: str) -> dict:
    return {"value": value, "label": label}


def _full_choices(choices):
    if choices and isinstance(choices[0], tuple):
        return [{"value": v, "label": l, "note": n} for v, l, n in choices]
    return choices


def option(
    name: str,
    label: str,
    value: str,
    midchat: bool,
    choices: list[tuple[str, str, str | None]],
    by_model=None,
) -> dict:
    converted = None
    if by_model is not None:
        converted = {
            model: _full_choices(items) for model, items in by_model.items()
        }
    return {
        "name": name,
        "label": label,
        "value": value,
        "midchat": midchat,
        "choices": _full_choices(choices),
        "by_model": converted,
    }


def card_body(
    cid: str,
    kind: str,
    tool: str,
    title: str,
    reasons: list[str],
    fields: list[dict],
    questions: list[dict],
    plan: str | None,
    answers: list[str],
    deny_note: bool,
) -> dict:
    return {
        "card": 1,
        "id": cid,
        "kind": kind,
        "tool": tool,
        "title": title,
        "reasons": reasons,
        "fields": fields,
        "questions": questions,
        "plan": plan,
        "answers": answers,
        "deny_note": deny_note,
    }


def make_card(body: dict, chat: str, incarnation: int, answer_by: str) -> dict:
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return {
        "id": body["id"],
        "chat": chat,
        "incarnation": incarnation,
        "text": text,
        "hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "answer_by": answer_by,
    }


def ssh_string(data: bytes) -> bytes:
    return len(data).to_bytes(4, "big") + data


def openssh_public_line(public_key: ec.EllipticCurvePublicKey) -> str:
    numbers = public_key.public_numbers()
    point = b"\x04" + numbers.x.to_bytes(32, "big") + numbers.y.to_bytes(32, "big")
    blob = (
        ssh_string(b"ecdsa-sha2-nistp256")
        + ssh_string(b"nistp256")
        + ssh_string(point)
    )
    return "ecdsa-sha2-nistp256 " + base64.b64encode(blob).decode("ascii") + " example\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()

    run = "0123456789abcdef0123456789abcdef"
    phone_key = base64.urlsafe_b64encode(os.urandom(32)).rstrip(b"=").decode("ascii")

    f_notes_dev = folder_id("example/dev/notes")
    f_notes_old = folder_id("example/old/notes")
    f_app = folder_id("example/app")
    f_archive = folder_id("example/archive")
    folders = [
        {"id": f_notes_dev, "name": "notes", "under": "dev", "saved": True},
        {"id": f_notes_old, "name": "notes", "under": "old", "saved": True},
        {"id": f_app, "name": "app", "under": None, "saved": True},
        {"id": f_archive, "name": "archive", "under": None, "saved": False},
    ]

    c_a = "a1b2c3d4e5f6"
    c_b = "b2c3d4e5f6a7"
    c_new = "c3d4e5f6a7b8"
    c_start2 = "e5f6a7b8c9d0"
    helper_chat = "d4e5f6a7b8c9"

    t_old = turn_id("older turn")
    t_run = turn_id("running turn")

    card_permission_body = card_body(
        "req-1",
        "permission",
        "Claude Code",
        "Shell",
        ["Network access to example.org"],
        [{"label": "command", "text": "make check", "style": "code"}],
        [],
        None,
        ["allow", "deny"],
        True,
    )
    card_question_body = card_body(
        "req-2",
        "question",
        "Claude Code",
        "A few choices",
        ["The tool needs a decision before it goes on."],
        [],
        [
            {
                "id": "q1",
                "text": "Should the old parser stay?",
                "header": "Parser",
                "many": False,
                "own_words": False,
                "choices": [
                    {
                        "label": "Keep it",
                        "note": "It is still used by an older script.",
                    },
                    {"label": "Remove it", "note": None},
                ],
            },
            {
                "id": "q2",
                "text": "What should the new guide cover?",
                "header": None,
                "many": True,
                "own_words": True,
                "choices": [
                    {"label": "Examples", "note": None},
                    {"label": "Short notes", "note": None},
                ],
            },
        ],
        None,
        ["answers"],
        False,
    )
    card_plan_body = card_body(
        "req-3",
        "plan",
        "Acme Coder",
        "Sort the photo archive",
        ["A plan needs your approval."],
        [
            {
                "label": "files",
                "text": "notes/index.md\nnotes/test_index.py",
                "style": "text",
            }
        ],
        [],
        "# Sort the photo archive\n\n1. List the folders.\n2. Group the photos.\n3. Check the names.\n",
        ["approve", "send_back"],
        False,
    )
    card_more_body = card_body(
        "req-4",
        "permission",
        "Claude Code",
        "Shell",
        ["Network access to example.org"],
        [
            {"label": "command", "text": "make check", "style": "code"},
            {
                "label": "more",
                "text": 'network: {"allow":true}',
                "style": "code",
            },
        ],
        [],
        None,
        ["allow", "deny"],
        True,
    )
    card_change_body = card_body(
        "req-7",
        "permission",
        "Claude Code",
        "Edit",
        ["The edit changes a tracked file."],
        [
            {
                "label": "diff",
                "text": (
                    "--- a/notes/caf\u00e9.md\n"
                    "+++ b/notes/caf\u00e9.md\n"
                    "@@ -1 +1 @@\n"
                    "-Old line \U0001f680\n"
                    "+New line \U0001f680\n"
                ),
                "style": "change",
            }
        ],
        [],
        None,
        ["allow", "deny"],
        True,
    )
    card_unknown_key_body = card_body(
        "req-6",
        "permission",
        "Claude Code",
        "Shell",
        ["Network access to example.org"],
        [{"label": "command", "text": "make check", "style": "code"}],
        [],
        None,
        ["allow", "deny"],
        True,
    )
    card_unknown_key_body["future"] = "a value this version does not know"

    card_permission = make_card(card_permission_body, c_a, 3, "request")
    card_question = make_card(card_question_body, c_a, 3, "request")
    card_plan = make_card(card_plan_body, c_b, 2, "message")
    card_more = make_card(card_more_body, c_a, 3, "request")
    card_change = make_card(card_change_body, c_a, 3, "request")
    card_unknown_key = make_card(card_unknown_key_body, c_a, 3, "request")

    tools = [
        {
            "id": "claude",
            "name": "Claude Code",
            "short": "CC",
            "mark": "claude",
            "costs": {"kind": "plan", "words": "Plan use"},
            "ready": {"state": "ready", "says": None},
            "can": {"deny_note": True, "pictures": True, "files": True, "queue": True},
            "options": [
                option(
                    "model",
                    "Model",
                    "claude-sonnet",
                    True,
                    [
                        ("claude-sonnet", "Claude Sonnet", None),
                        ("claude-opus", "Claude Opus", None),
                    ],
                ),
                option(
                    "effort",
                    "Effort",
                    "medium",
                    True,
                    [
                        ("low", "Low", None),
                        ("medium", "Medium", None),
                        ("high", "High", None),
                    ],
                    by_model={
                        "claude-sonnet": [
                            ("low", "Low", None),
                            ("medium", "Medium", None),
                            ("high", "High", None),
                        ],
                        "claude-opus": [
                            ("low", "Low", None),
                            ("medium", "Medium", None),
                            ("high", "High", None),
                            ("max", "Max", "Takes the longest."),
                        ],
                    },
                ),
                option(
                    "mode",
                    "Mode",
                    "auto",
                    True,
                    [
                        ("auto", "Auto", None),
                        ("default", "Default", None),
                        ("acceptEdits", "Accept edits", None),
                        ("plan", "Plan", None),
                    ],
                ),
            ],
            "ask_more": {"off": {"mode": "auto"}, "on": {"mode": "default"}},
        },
        {
            "id": "opencode",
            "name": "OpenCode",
            "short": "OC",
            "mark": None,
            "costs": {"kind": "plan", "words": "Plan use"},
            "ready": {"state": "ready", "says": None},
            "can": {"deny_note": True, "pictures": True, "files": True, "queue": True},
            "options": [
                option(
                    "model",
                    "Model",
                    "opencode-standard",
                    True,
                    [
                        ("opencode-standard", "Standard", None),
                        ("opencode-fast", "Fast", None),
                    ],
                ),
                option(
                    "mode",
                    "Mode",
                    "build",
                    True,
                    [
                        (
                            "build",
                            "Build",
                            "Runs commands and edits files without asking.",
                        ),
                        ("plan", "Plan", "Reads and plans without changing files."),
                    ],
                ),
            ],
            "ask_more": None,
        },
        {
            "id": "acme",
            "name": "Acme Coder",
            "short": "AC",
            "mark": None,
            "costs": {"kind": "nothing", "words": "Costs nothing"},
            "ready": {"state": "loading", "says": "Loading its model"},
            "can": {"deny_note": True, "pictures": False, "files": False, "queue": True},
            "options": [
                option(
                    "model",
                    "Model",
                    "acme-1",
                    False,
                    [("acme-1", "Acme One", None)],
                ),
            ],
            "ask_more": None,
        },
    ]

    def make_chat(
        cid: str,
        folder: str,
        title: str,
        tool: str,
        state: str,
        *,
        incarnation: int = 1,
        says: str | None = None,
        since: int | None = None,
        last: int = 0,
        unseen: str | None = None,
        cost: str | None = None,
        branch: str | None = "main",
        cards: list[str] | None = None,
        helpers: list[dict] | None = None,
        notify_waiting: bool = False,
        notify_finished: bool = False,
        more: list[dict] | None = None,
        model: tuple[str, str] | None = ("claude-sonnet", "Claude Sonnet"),
        effort: tuple[str, str] | None = ("medium", "Medium"),
        mode: tuple[str, str] | None = ("auto", "Auto"),
        ask_more: bool | None = False,
    ) -> dict:
        return {
            "id": cid,
            "folder": folder,
            "title": title,
            "tool": tool,
            "model": choice(*model) if model is not None else None,
            "effort": choice(*effort) if effort is not None else None,
            "mode": choice(*mode) if mode is not None else None,
            "ask_more": ask_more,
            "state": state,
            "says": says,
            "since": since,
            "last": last,
            "unseen": unseen,
            "incarnation": incarnation,
            "cost": cost,
            "branch": branch,
            "cards": cards or [],
            "helpers": helpers or [],
            "notify": {"waiting": notify_waiting, "finished": notify_finished},
            "more": more or [],
        }

    chat_a = make_chat(
        c_a,
        f_notes_dev,
        "Fix the parser tests",
        "claude",
        "waiting",
        incarnation=3,
        says="Waiting for your answer.",
        since=ts(10),
        last=ts(15),
        unseen=t_old,
        cost="$4.10 of plan use",
        branch="main",
        cards=["req-1"],
        helpers=[
            {
                "chat": helper_chat,
                "tool": "claude",
                "model": choice("claude-sonnet", "Claude Sonnet"),
                "state": "working",
                "says": "Reading the parser.",
            }
        ],
        notify_waiting=True,
        notify_finished=False,
        more=[
            {"label": "Context", "text": "43k of 200k"},
            {"label": "Turns", "text": "12 today"},
        ],
        model=("claude-sonnet", "Claude Sonnet"),
        effort=("medium", "Medium"),
        mode=("auto", "Auto"),
        ask_more=False,
    )
    chat_b = make_chat(
        c_b,
        f_app,
        "Plan the photo index",
        "acme",
        "waiting",
        incarnation=2,
        says="Waiting for your answer.",
        since=ts(20),
        last=ts(25),
        unseen=None,
        cost="Costs nothing",
        branch="main",
        cards=["req-3"],
        helpers=[],
        notify_waiting=True,
        notify_finished=False,
        more=[{"label": "Context", "text": "6k of 100k"}],
        model=("acme-1", "Acme One"),
        effort=None,
        mode=None,
        ask_more=None,
    )
    chat_working = make_chat(
        chat_id("chat-working"),
        f_notes_old,
        "Tidy the release notes",
        "opencode",
        "working",
        incarnation=1,
        says="Reading the files.",
        since=ts(30),
        last=ts(32),
        cost="$1.20 of plan use",
        branch="main",
        notify_finished=True,
        model=("opencode-standard", "Standard"),
        effort=None,
        mode=("build", "Build"),
        ask_more=None,
    )
    chat_starting = make_chat(
        chat_id("chat-starting"),
        f_notes_dev,
        "Check the weather chart",
        "claude",
        "starting",
        incarnation=1,
        says="Starting.",
        since=ts(33),
        last=ts(33),
        cost=None,
        branch=None,
        model=("claude-sonnet", "Claude Sonnet"),
        effort=("medium", "Medium"),
        mode=("default", "Default"),
        ask_more=True,
    )
    chat_idle = make_chat(
        chat_id("chat-idle"),
        f_app,
        "Sort the photo archive",
        "opencode",
        "idle",
        incarnation=1,
        says=None,
        since=None,
        last=ts(34),
        cost=None,
        branch="main",
        model=("opencode-fast", "Fast"),
        effort=None,
        mode=("plan", "Plan"),
        ask_more=None,
    )
    chat_stopped = make_chat(
        chat_id("chat-stopped"),
        f_archive,
        "List the open items",
        "claude",
        "stopped",
        incarnation=1,
        says=None,
        since=None,
        last=ts(35),
        cost=None,
        branch=None,
        model=("claude-opus", "Claude Opus"),
        effort=("low", "Low"),
        mode=("acceptEdits", "Accept edits"),
        ask_more=False,
    )
    chat_failed = make_chat(
        chat_id("chat-failed"),
        f_notes_old,
        "Update the style guide",
        "acme",
        "failed",
        incarnation=1,
        says="The tool could not start.",
        since=ts(36),
        last=ts(36),
        cost=None,
        branch=None,
        model=("acme-1", "Acme One"),
        effort=None,
        mode=None,
        ask_more=None,
    )
    chats = [
        chat_a,
        chat_b,
        chat_working,
        chat_starting,
        chat_idle,
        chat_stopped,
        chat_failed,
    ]
    assert len(chats) == 7

    chat_new = make_chat(
        c_new,
        f_notes_dev,
        "Draft the release notes",
        "opencode",
        "starting",
        incarnation=1,
        says="Starting.",
        since=ts(40),
        last=ts(40),
        unseen=None,
        cost=None,
        branch=None,
        cards=[],
        helpers=[],
        notify_waiting=False,
        notify_finished=False,
        more=[],
        model=("opencode-standard", "Standard"),
        effort=None,
        mode=("build", "Build"),
        ask_more=None,
    )

    hello_ops = [
        "hello", "list", "tools", "chat", "older", "leave", "detail",
        "usage", "outcome", "seen", "act", "start", "send", "answer",
        "interrupt", "stop", "set", "notify", "queued", "rename",
    ]

    write_json(
        "phone_json.json",
        {
            "about": "This is the phone.json file Bridge writes when its door opens.",
            "file": {
                "version": 1,
                "port": 40123,
                "key": phone_key,
                "run": run,
                "pid": 4711,
            },
        },
    )
    write_json(
        "first_line.json",
        {
            "about": "The service opens a connection by sending the key from phone.json.",
            "first_line": {"key": phone_key},
        },
    )
    write_json(
        "error.json",
        {
            "about": "A request for an operation this Bridge does not have is answered with an error.",
            "request": {"id": 4, "op": "backlog", "args": {}},
            "answer": {
                "id": 4,
                "ok": False,
                "error": {
                    "code": "unknown_op",
                    "words": "This Bridge does not take backlog.",
                },
            },
        },
    )
    write_json(
        "hello.json",
        {
            "about": "The first reading request tells the service what this Bridge takes and how often it sends alive.",
            "request": {"id": 1, "op": "hello", "args": {}},
            "answer": {
                "id": 1,
                "ok": True,
                "result": {
                    "version": 1,
                    "run": run,
                    "bridge": "a1b2c3d",
                    "can": hello_ops,
                    "alive_every": 15,
                },
            },
        },
    )
    write_json(
        "list.json",
        {
            "about": "The count is the last change number of the list, not the number of chats.",
            "request": {"id": 2, "op": "list", "args": {}},
            "answer": {
                "id": 2,
                "ok": True,
                "result": {
                    "count": 41,
                    "folders": folders,
                    "chats": chats,
                },
            },
        },
    )
    write_json(
        "list_push.json",
        {
            "about": "A list push after count 41 adds one new chat and reaches count 42.",
            "push": {
                "push": "list",
                "after": 41,
                "count": 42,
                "chats": [chat_new],
                "gone": [],
            },
        },
    )
    write_json(
        "list_push_gone.json",
        {
            "about": "A list push after count 42 removes one chat and its unsaved folder and reaches count 43.",
            "push": {
                "push": "list",
                "after": 42,
                "count": 43,
                "chats": [],
                "gone": [chat_stopped["id"]],
                "folders": [f for f in folders if f["id"] != f_archive],
            },
        },
    )
    write_json(
        "tools.json",
        {
            "about": "A tools read returns each tool with its costs, readiness, options and ask more pair.",
            "request": {"id": 3, "op": "tools", "args": {}},
            "answer": {
                "id": 3,
                "ok": True,
                "result": {
                    "tools": tools,
                    "new_chat": {
                        f_notes_dev: {
                            "tool": "opencode",
                            "model": "opencode-standard",
                            "effort": None,
                        },
                        f_notes_old: {
                            "tool": "opencode",
                            "model": "opencode-standard",
                            "effort": None,
                        },
                        f_app: {
                            "tool": "claude",
                            "model": "claude-sonnet",
                            "effort": "medium",
                        },
                    },
                    "default_tool": "claude",
                },
            },
        },
    )
    write_json(
        "tools_push.json",
        {
            "about": "A tools push tells the service to ask for the tools again.",
            "push": {"push": "tools"},
        },
    )

    grow_base = (
        "I checked the parser and found two failing cases. "
        "\U0001f469\u200d\U0001f680 They both come from the caf\u00e9 example."
    )
    grow_add = " I am updating the handler now. \U0001f680"

    full_output_lines = []
    for i in range(1, 101):
        line = f"test case {i:03d} passed " + "x" * 76
        full_output_lines.append(line[:100])
    full_output = "\n".join(full_output_lines)
    shown_output = full_output[:4096]

    older_items = [
        {
            "id": "it-090",
            "at": ts(1),
            "turn": t_old,
            "kind": "mine",
            "parts": [
                {
                    "kind": "text",
                    "text": "The helper finished the review and left a short report.",
                }
            ],
            "cut": False,
            "from": "report",
        },
        {
            "id": "it-091",
            "at": ts(2),
            "turn": t_old,
            "kind": "card",
            "card": "req-9",
            "title": "Read",
            "outcome": "allowed",
            "by": "auto",
            "note": "Matched a saved rule.",
        },
        {
            "id": "it-101",
            "at": ts(3),
            "turn": t_old,
            "kind": "tool",
            "name": "Bash",
            "title": "Run the full test suite",
            "shape": "command",
            "state": "done",
            "input": {"text": "pytest -q", "cut": False, "lines": 1},
            "output": {
                "text": shown_output,
                "cut": True,
                "lines": len(full_output_lines),
            },
            "changes": None,
        },
        {
            "id": "it-102",
            "at": ts(4),
            "turn": t_old,
            "kind": "tool",
            "name": "Read",
            "title": "Read the parser",
            "shape": "read",
            "state": "failed",
            "input": {"text": "notes/parser.py", "cut": False, "lines": 1},
            "output": {"text": "Could not read the file.", "cut": False, "lines": 1},
            "changes": None,
        },
        {
            "id": "it-103",
            "at": ts(5),
            "turn": t_old,
            "kind": "tool",
            "name": "Edit",
            "title": "Edit the changelog",
            "shape": "edit",
            "state": "denied",
            "input": {"text": "notes/changelog.md", "cut": False, "lines": 1},
            "output": None,
            "changes": None,
        },
        {
            "id": "it-104",
            "at": ts(6),
            "turn": t_old,
            "kind": "tool",
            "name": "Edit",
            "title": "Edit the parser",
            "shape": "edit",
            "state": "done",
            "input": {"text": "notes/parser.py", "cut": False, "lines": 1},
            "output": {"text": "Updated one line.", "cut": False, "lines": 1},
            "changes": {"added": 4, "removed": 2},
        },
    ]
    write_json(
        "older.json",
        {
            "about": "An older read returns earlier items from an earlier turn and the next older mark or null.",
            "request": {
                "id": 6,
                "op": "older",
                "args": {"chat": c_a, "before": "m-17"},
            },
            "answer": {
                "id": 6,
                "ok": True,
                "result": {"items": older_items, "older": None},
            },
        },
    )

    chat_items = [
        {
            "id": "it-001",
            "at": ts(10),
            "turn": t_run,
            "kind": "mine",
            "parts": [
                {
                    "kind": "text",
                    "text": "Please fix the failing parser tests and run the suite.",
                }
            ],
            "cut": False,
            "from": "you",
        },
        {
            "id": "it-003",
            "at": ts(11),
            "turn": t_run,
            "kind": "thinking",
            "text": "I will inspect the parser first.",
            "cut": False,
            "done": True,
        },
        {
            "id": "it-002",
            "at": ts(12),
            "turn": t_run,
            "kind": "text",
            "text": grow_base,
            "cut": False,
            "done": False,
        },
        {
            "id": "it-004",
            "at": ts(13),
            "turn": t_run,
            "kind": "tool",
            "name": "Bash",
            "title": "Run the test suite",
            "shape": "command",
            "state": "running",
            "input": {"text": "pytest -q", "cut": False, "lines": 1},
            "output": None,
            "changes": None,
        },
        {
            "id": "it-005",
            "at": ts(14),
            "turn": t_run,
            "kind": "card",
            "card": "req-1",
            "title": "Shell",
            "outcome": "open",
            "by": None,
            "note": None,
        },
        {
            "id": "it-006",
            "at": ts(15),
            "turn": None,
            "kind": "notice",
            "text": "A permission request is waiting for your answer.",
            "tone": "plain",
        },
    ]
    write_json(
        "chat.json",
        {
            "about": "A chat read returns the chat, its current items, its open cards and the counts later pushes follow; the text that still grows need not be the last item.",
            "request": {"id": 5, "op": "chat", "args": {"chat": c_a}},
            "answer": {
                "id": 5,
                "ok": True,
                "result": {
                    "chat": chat_a,
                    "count": 17,
                    "items": chat_items,
                    "older": "m-17",
                    "cards": [card_permission],
                    "queued": None,
                },
            },
        },
    )
    write_json(
        "leave.json",
        {
            "about": "A leave request ends reading this chat and has an empty result.",
            "request": {"id": 7, "op": "leave", "args": {"chat": c_a}},
            "answer": {"id": 7, "ok": True, "result": {}},
        },
    )
    write_json(
        "detail.json",
        {
            "about": "A detail read returns the full text of one cut item part and says whether it is cut.",
            "request": {
                "id": 8,
                "op": "detail",
                "args": {"chat": c_a, "item": "it-101", "which": "output"},
            },
            "answer": {
                "id": 8,
                "ok": True,
                "result": {"text": full_output, "cut": False},
            },
        },
    )

    turns = [
        {
            "tool": "claude",
            "model": "claude-sonnet",
            "folder": f_notes_dev,
            "input": 1000,
            "output": 200,
            "cached": 300,
            "thinking": 50,
            "dollars": 0.0,
            "plan": 1.25,
            "unknown": False,
        },
        {
            "tool": "claude",
            "model": "claude-opus",
            "folder": f_notes_dev,
            "input": 800,
            "output": 150,
            "cached": 100,
            "thinking": 40,
            "dollars": 0.0,
            "plan": 2.5,
            "unknown": False,
        },
        {
            "tool": "opencode",
            "model": "opencode-standard",
            "folder": f_notes_old,
            "input": 1200,
            "output": 300,
            "cached": 200,
            "thinking": 80,
            "dollars": 0.5,
            "plan": 1.0,
            "unknown": False,
        },
        {
            "tool": "opencode",
            "model": "opencode-fast",
            "folder": f_app,
            "input": 600,
            "output": 100,
            "cached": 50,
            "thinking": 20,
            "dollars": 0.25,
            "plan": 0.5,
            "unknown": False,
        },
        {
            "tool": "opencode",
            "model": "opencode-standard",
            "folder": f_app,
            "input": 400,
            "output": 80,
            "cached": 0,
            "thinking": 10,
            "dollars": 0.0,
            "plan": 0.0,
            "unknown": True,
        },
        {
            "tool": "acme",
            "model": "acme-1",
            "folder": f_archive,
            "input": 900,
            "output": 250,
            "cached": 100,
            "thinking": 60,
            "dollars": 0.0,
            "plan": 0.0,
            "unknown": False,
        },
    ]
    tool_labels = {"claude": "Claude Code", "opencode": "OpenCode", "acme": "Acme Coder"}
    model_labels = {
        "claude-sonnet": "Claude Sonnet",
        "claude-opus": "Claude Opus",
        "opencode-standard": "Standard",
        "opencode-fast": "Fast",
        "acme-1": "Acme One",
    }
    folder_labels = {
        f_notes_dev: "notes",
        f_notes_old: "notes",
        f_app: "app",
        f_archive: "archive",
    }

    def make_row(key: str, label: str, items: list[dict]) -> dict:
        return {
            "key": key,
            "label": label,
            "turns": len(items),
            "input": sum(t["input"] for t in items),
            "output": sum(t["output"] for t in items),
            "cached": sum(t["cached"] for t in items),
            "thinking": sum(t["thinking"] for t in items),
            "dollars": sum(t["dollars"] for t in items),
            "plan": sum(t["plan"] for t in items),
            "unknown": sum(1 for t in items if t["unknown"]),
        }

    def group_rows(field: str, labels: dict[str, str]) -> list[dict]:
        keys = []
        for t in turns:
            if t[field] not in keys:
                keys.append(t[field])
        return [
            make_row(key, labels[key], [t for t in turns if t[field] == key])
            for key in keys
        ]

    usage_at = ts(50)
    write_json(
        "usage.json",
        {
            "about": "In a row dollars is money really paid, and plan is dollars too: what the turns covered by a plan would have cost at list price, not tokens.",
            "request": {
                "id": 9,
                "op": "usage",
                "args": {"since": "today"},
            },
            "answer": {
                "id": 9,
                "ok": True,
                "result": {
                    "at": usage_at,
                    "totals": make_row("all", "This computer", turns),
                    "tools": group_rows("tool", tool_labels),
                    "models": group_rows("model", model_labels),
                    "folders": group_rows("folder", folder_labels),
                    "plans": [
                        {
                            "tool": "opencode",
                            "name": "OpenCode Go",
                            "at": ts(45),
                            "windows": [
                                {
                                    "name": "5 h",
                                    "seconds": 18000,
                                    "used": 41.0,
                                    "resets": usage_at + 3600,
                                },
                                {
                                    "name": "7 d",
                                    "seconds": 604800,
                                    "used": 23.0,
                                    "resets": usage_at + 2 * 86400,
                                },
                            ],
                        },
                        {
                            "tool": "claude",
                            "name": "Claude plan",
                            "at": ts(46),
                            "windows": [
                                {
                                    "name": "5 h",
                                    "seconds": 18000,
                                    "used": None,
                                    "resets": usage_at - 600,
                                }
                            ],
                        },
                    ],
                },
            },
        },
    )

    write_json(
        "seen.json",
        {
            "about": "A seen request clears the unseen mark when that turn is still the last finished one.",
            "request": {
                "id": 10,
                "op": "seen",
                "args": {"chat": c_a, "turn": t_old},
            },
            "answer": {"id": 10, "ok": True, "result": {"cleared": True}},
        },
    )

    write_json(
        "card_permission.json",
        {
            "about": "A permission card lists allow and deny answers and a command field.",
            "card": card_permission,
        },
    )
    write_json(
        "card_question.json",
        {
            "about": "A question card holds two questions, one single choice and one with many and own words.",
            "card": card_question,
        },
    )
    write_json(
        "card_plan.json",
        {
            "about": "A plan card belongs to the Acme Coder chat and takes a message or an answer.",
            "card": card_plan,
        },
    )
    write_json(
        "card_more.json",
        {
            "about": "A value Bridge has no name for is a field labelled more with code style.",
            "card": card_more,
        },
    )
    write_json(
        "card_too_big.json",
        {
            "about": "A card over 256 KB has null for its text and its hash and is answered at the computer.",
            "card": {
                "id": "req-5",
                "chat": c_a,
                "incarnation": 3,
                "text": None,
                "hash": None,
                "answer_by": "request",
            },
        },
    )
    write_json(
        "card_unknown_key.json",
        {
            "about": "A card with a twelfth key still has a matching hash and may not be answered.",
            "card": card_unknown_key,
        },
    )
    write_json(
        "card_change.json",
        {
            "about": "A permission card for an edit shows a small unified diff with real characters in change style.",
            "card": card_change,
        },
    )

    def build_signed(
        req_id: int,
        action: str,
        args: dict,
        *,
        style: str = "compact",
        order: tuple[str, ...] = ("op", "action_id", "args", "service"),
    ) -> dict:
        fields = {
            "op": "bridge",
            "action_id": action,
            "args": args,
            "service": "front",
        }
        obj = {key: fields[key] for key in order}
        if style == "spaced":
            signed = json.dumps(obj, ensure_ascii=False, separators=(", ", ": "))
        else:
            signed = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        signature = private_key.sign(signed.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return {
            "id": req_id,
            "op": "act",
            "args": {
                "signed": signed,
                "sig": base64.b64encode(signature).decode("ascii"),
            },
        }

    def write_act(
        filename: str,
        about: str,
        req_id: int,
        action_number: int,
        args: dict,
        result: dict | None,
        *,
        push_state: str = "done",
        push_code: str | None = None,
        push_words: str | None = None,
        style: str = "compact",
        order: tuple[str, ...] = ("op", "action_id", "args", "service"),
    ) -> str:
        action = action_id(action_number)
        request = build_signed(req_id, action, args, style=style, order=order)
        write_json(
            filename,
            {
                "about": about,
                "request": request,
                "answer": {
                    "id": req_id,
                    "ok": True,
                    "result": {"taken": True},
                },
                "push": {
                    "push": "outcome",
                    "action_id": action,
                    "state": push_state,
                    "code": push_code,
                    "words": push_words,
                    "result": result if push_state == "done" else None,
                },
            },
        )
        return action

    a_start = write_act(
        "act_start.json",
        "A start act names a folder id, an OpenCode tool, its offered options and the first parts.",
        20,
        1,
        {
            "run": run,
            "act": "start",
            "folder": f_notes_dev,
            "tool": "opencode",
            "options": {"model": "opencode-standard", "mode": "build"},
            "ask_more": None,
            "notify": {"waiting": False, "finished": False},
            "title": "Draft the release notes",
            "parts": [
                {
                    "kind": "text",
                    "text": "Draft the release notes and run the checks.",
                }
            ],
        },
        {"chat": c_new},
    )
    write_act(
        "act_start_ask_more.json",
        "With ask_more true the settings under the tool's on are put in place, so this chat starts in the mode default although its options say auto.",
        21,
        2,
        {
            "run": run,
            "act": "start",
            "folder": f_app,
            "tool": "claude",
            "options": {
                "model": "claude-sonnet",
                "effort": "medium",
                "mode": "auto",
            },
            "ask_more": True,
            "notify": {"waiting": True, "finished": False},
            "title": None,
            "parts": [{"kind": "text", "text": "Check the folder and tell me what changed."}],
        },
        {"chat": c_start2},
    )
    write_act(
        "act_start_empty.json",
        "A start without parts makes the chat with its settings, switches and title, and sends no message.",
        45,
        21,
        {
            "run": run,
            "act": "start",
            "folder": f_app,
            "tool": "claude",
            "options": {"model": "claude-sonnet", "effort": "medium", "mode": "auto"},
            "ask_more": False,
            "notify": {"waiting": True, "finished": True},
            "title": "Plan the summer photos",
            "parts": [],
        },
        {"chat": chat_id("chat-empty")},
    )
    a_send = write_act(
        "act_send.json",
        "A send act adds a message to a chat and says whether it waits behind the current turn.",
        22,
        3,
        {
            "run": run,
            "act": "send",
            "chat": c_a,
            "incarnation": 3,
            "parts": [{"kind": "text", "text": "Please also check the changelog."}],
            "cards": [],
        },
        {"queued": True},
    )
    a_send_refused = write_act(
        "act_send_queue_taken.json",
        "A send act is refused with queue_changed when another message already waits.",
        23,
        4,
        {
            "run": run,
            "act": "send",
            "chat": c_a,
            "incarnation": 3,
            "parts": [{"kind": "text", "text": "One more change, please."}],
            "cards": [],
        },
        None,
        push_state="refused",
        push_code="queue_changed",
        push_words="Another message is waiting.",
    )
    write_act(
        "act_answer_allow.json",
        "An answer act with kind allow allows the permission card by its id and hash.",
        24,
        5,
        {
            "run": run,
            "act": "answer",
            "chat": c_a,
            "incarnation": 3,
            "card": "req-1",
            "hash": card_permission["hash"],
            "answer": {"kind": "allow"},
        },
        {"outcome": "allowed"},
    )
    write_act(
        "act_answer_deny.json",
        "An answer act with kind deny refuses the permission card and may carry a note.",
        25,
        6,
        {
            "run": run,
            "act": "answer",
            "chat": c_a,
            "incarnation": 3,
            "card": "req-1",
            "hash": card_permission["hash"],
            "answer": {"kind": "deny", "note": "Do not touch the network."},
        },
        {"outcome": "denied"},
    )
    write_act(
        "act_answer_answers.json",
        "An answer act with kind answers answers both questions with labels or own words.",
        26,
        7,
        {
            "run": run,
            "act": "answer",
            "chat": c_a,
            "incarnation": 3,
            "card": "req-2",
            "hash": card_question["hash"],
            "answer": {
                "kind": "answers",
                "answers": {
                    "q1": ["Keep it"],
                    "q2": ["Examples", "A short tour of the parser"],
                },
            },
        },
        {"outcome": "answered"},
    )
    write_act(
        "act_answer_approve.json",
        "An answer act with kind approve approves the plan card in the Acme Coder chat.",
        27,
        8,
        {
            "run": run,
            "act": "answer",
            "chat": c_b,
            "incarnation": 2,
            "card": "req-3",
            "hash": card_plan["hash"],
            "answer": {"kind": "approve"},
        },
        {"outcome": "approved"},
    )
    write_act(
        "act_answer_send_back.json",
        "An answer act with kind send_back sends the plan card back with a note.",
        28,
        9,
        {
            "run": run,
            "act": "answer",
            "chat": c_b,
            "incarnation": 2,
            "card": "req-3",
            "hash": card_plan["hash"],
            "answer": {
                "kind": "send_back",
                "note": "Add a check for the file names first.",
            },
        },
        {"outcome": "sent_back"},
    )
    write_act(
        "act_interrupt.json",
        "An interrupt act stops the current turn of the named chat incarnation.",
        29,
        10,
        {
            "run": run,
            "act": "interrupt",
            "chat": c_a,
            "incarnation": 3,
        },
        {},
    )
    write_act(
        "act_stop.json",
        "A stop act stops the named chat incarnation and has an empty result.",
        30,
        11,
        {
            "run": run,
            "act": "stop",
            "chat": c_a,
            "incarnation": 3,
        },
        {},
    )
    write_act(
        "act_set.json",
        "A set act changes the main chat mode from auto to plan and returns the value read back.",
        31,
        12,
        {
            "run": run,
            "act": "set",
            "chat": c_a,
            "incarnation": 3,
            "name": "mode",
            "from": "auto",
            "to": "plan",
        },
        {"value": "plan"},
    )
    write_act(
        "act_set_ask_more.json",
        "A set act changes the main chat ask more switch from false to true and returns true.",
        32,
        13,
        {
            "run": run,
            "act": "set",
            "chat": c_a,
            "incarnation": 3,
            "name": "ask_more",
            "from": False,
            "to": True,
        },
        {"value": True},
    )
    write_act(
        "act_notify.json",
        "A notify act changes the waiting and finished switches from what the list shows.",
        33,
        14,
        {
            "run": run,
            "act": "notify",
            "chat": c_a,
            "incarnation": 3,
            "from": {"waiting": True, "finished": False},
            "to": {"waiting": False, "finished": True},
        },
        {},
        order=("args", "service", "action_id", "op"),
    )
    write_act(
        "act_queued_send.json",
        "A queued act with do send ends the current turn and lets the waiting message go out.",
        34,
        15,
        {
            "run": run,
            "act": "queued",
            "chat": c_a,
            "incarnation": 3,
            "number": 2,
            "do": "send",
        },
        {},
    )
    write_act(
        "act_queued_discard.json",
        "A queued act with do discard throws the waiting message away.",
        35,
        16,
        {
            "run": run,
            "act": "queued",
            "chat": c_a,
            "incarnation": 3,
            "number": 2,
            "do": "discard",
        },
        {},
    )
    write_act(
        "act_queued_replace.json",
        "A queued act with do replace puts new parts and cards in place of the waiting message.",
        36,
        17,
        {
            "run": run,
            "act": "queued",
            "chat": c_a,
            "incarnation": 3,
            "number": 2,
            "do": "replace",
            "parts": [{"kind": "text", "text": "Replace the waiting message."}],
            "cards": [],
        },
        {},
    )
    write_act(
        "act_rename.json",
        "A rename act changes a chat title and returns the title read back.",
        37,
        18,
        {
            "run": run,
            "act": "rename",
            "chat": c_a,
            "incarnation": 3,
            "title": "Parser tests fixed",
        },
        {"title": "Parser tests fixed"},
        style="spaced",
        order=("service", "op", "args", "action_id"),
    )
    write_act(
        "act_send_past_a_card.json",
        "A send act to the Acme Coder chat names the open plan card it was written past.",
        38,
        19,
        {
            "run": run,
            "act": "send",
            "chat": c_b,
            "incarnation": 2,
            "parts": [{"kind": "text", "text": "Please add the photo titles too."}],
            "cards": [{"id": "req-3", "hash": card_plan["hash"]}],
        },
        {"queued": False},
    )
    other_action = action_id(20)
    other_run = "fedcba9876543210fedcba9876543210"
    other_request = build_signed(
        39,
        other_action,
        {
            "run": other_run,
            "act": "stop",
            "chat": c_a,
            "incarnation": 3,
        },
    )
    write_json(
        "act_other_run.json",
        {
            "about": "An act signed for another run is refused before it is taken with the code other_run.",
            "request": other_request,
            "answer": {
                "id": 39,
                "ok": False,
                "error": {
                    "code": "other_run",
                    "words": "This act was signed for another run.",
                },
            },
        },
    )

    write_json(
        "chat_push_grow.json",
        {
            "about": "A chat push grows one text item at the end of its held text and raises the count from 17 to 18.",
            "push": {
                "push": "chat",
                "chat": c_a,
                "after": 17,
                "count": 18,
                "items": [],
                "grow": [
                    {
                        "id": "it-002",
                        "at": len(grow_base),
                        "add": grow_add,
                    }
                ],
            },
        },
    )
    finished_tool = {
        "id": "it-004",
        "at": ts(13),
        "turn": t_run,
        "kind": "tool",
        "name": "Bash",
        "title": "Run the test suite",
        "shape": "command",
        "state": "done",
        "input": {"text": "pytest -q", "cut": False, "lines": 1},
        "output": {"text": "All tests passed.", "cut": False, "lines": 1},
        "changes": None,
    }
    write_json(
        "chat_push_done.json",
        {
            "about": "A running tool that finishes comes as a whole item with the same id and start time after count 18.",
            "push": {
                "push": "chat",
                "chat": c_a,
                "after": 18,
                "count": 19,
                "items": [finished_tool],
                "grow": [],
            },
        },
    )
    allowed_card_item = {
        "id": "it-005",
        "at": ts(14),
        "turn": t_run,
        "kind": "card",
        "card": "req-1",
        "title": "Shell",
        "outcome": "allowed",
        "by": "you",
        "note": None,
    }
    write_json(
        "chat_push_cards.json",
        {
            "about": "A chat push after count 19 closes the card by the operator and carries the queued message numbered 2.",
            "push": {
                "push": "chat",
                "chat": c_a,
                "after": 19,
                "count": 20,
                "items": [allowed_card_item],
                "grow": [],
                "cards": [],
                "queued": {
                    "number": 2,
                    "parts": [
                        {
                            "kind": "text",
                            "text": "Please also check the changelog.",
                        }
                    ],
                },
            },
        },
    )
    text_done_item = {
        "id": "it-002",
        "at": ts(12),
        "turn": t_run,
        "kind": "text",
        "text": grow_base + grow_add,
        "cut": False,
        "done": True,
    }
    new_text_item = {
        "id": "it-007",
        "at": ts(16),
        "turn": t_run,
        "kind": "text",
        "text": "I will check the second file next.",
        "cut": False,
        "done": False,
    }
    write_json(
        "chat_push_text_done.json",
        {
            "about": "A chat push after count 20 finishes the growing text as one whole item and adds a new text item at the end.",
            "push": {
                "push": "chat",
                "chat": c_a,
                "after": 20,
                "count": 21,
                "items": [text_done_item, new_text_item],
                "grow": [],
            },
        },
    )
    # A longer chat, of which a reader holds only the end.
    c_long = chat_working["id"]
    long_turn = turn_id("chat-working-turn")
    write_json(
        "chat_end.json",
        {
            "about": "A chat read gives only the end of a longer chat, and the mark for the older pages.",
            "request": {"id": 41, "op": "chat", "args": {"chat": c_long}},
            "answer": {
                "id": 41,
                "ok": True,
                "result": {
                    "chat": chat_working,
                    "count": 8,
                    "items": [
                        {
                            "id": "it-210",
                            "at": ts(31),
                            "turn": long_turn,
                            "kind": "tool",
                            "name": "Read",
                            "title": "Read the release notes",
                            "shape": "read",
                            "state": "done",
                            "input": {"text": "notes.md", "cut": False, "lines": 1},
                            "output": {"text": "March\nApril", "cut": False, "lines": 2},
                            "changes": None,
                        },
                        {
                            "id": "it-211",
                            "at": ts(32),
                            "turn": long_turn,
                            "kind": "text",
                            "text": "I sort the notes",
                            "cut": False,
                            "done": False,
                        },
                    ],
                    "older": "m-210",
                    "cards": [],
                    "queued": None,
                },
            },
        },
    )
    write_json(
        "chat_push_old.json",
        {
            "about": "After chat_end.json, an older tool that began in the same second as the oldest item held ends late, and a text further up grows: a reader that holds neither leaves both out while there are older pages, and takes the rest.",
            "push": {
                "push": "chat",
                "chat": c_long,
                "after": 8,
                "count": 9,
                "items": [
                    {
                        "id": "it-209",
                        "at": ts(31),
                        "turn": long_turn,
                        "kind": "tool",
                        "name": "Bash",
                        "title": "Build the pages",
                        "shape": "command",
                        "state": "done",
                        "input": {"text": "make pages", "cut": False, "lines": 1},
                        "output": {"text": "Built.", "cut": False, "lines": 1},
                        "changes": None,
                    }
                ],
                "grow": [
                    {"id": "it-150", "at": 12, "add": " and more"},
                    {"id": "it-211", "at": 16, "add": " by month."},
                ],
            },
        },
    )
    write_json(
        "outcome_done.json",
        {
            "about": "An outcome read returns done with the result of an act that finished.",
            "request": {
                "id": 40,
                "op": "outcome",
                "args": {"action_id": a_send},
            },
            "answer": {
                "id": 40,
                "ok": True,
                "result": {
                    "action_id": a_send,
                    "state": "done",
                    "code": None,
                    "words": None,
                    "result": {"queued": True},
                },
            },
        },
    )
    taken_action = action_id(90)
    write_json(
        "outcome_taken.json",
        {
            "about": "An outcome read returns taken while the act has not finished yet.",
            "request": {
                "id": 41,
                "op": "outcome",
                "args": {"action_id": taken_action},
            },
            "answer": {
                "id": 41,
                "ok": True,
                "result": {
                    "action_id": taken_action,
                    "state": "taken",
                    "code": None,
                    "words": None,
                    "result": None,
                },
            },
        },
    )
    write_json(
        "outcome_not_here.json",
        {
            "about": "Bridge never took this number; numbers are kept when Bridge starts anew, so another run is no reason for this answer.",
            "request": {
                "id": 42,
                "op": "outcome",
                "args": {"action_id": action_id(91)},
            },
            "answer": {
                "id": 42,
                "ok": True,
                "result": {"state": "not_here"},
            },
        },
    )
    write_json(
        "outcome_refused.json",
        {
            "about": "An outcome read returns refused with the code and words of the refusal.",
            "request": {
                "id": 43,
                "op": "outcome",
                "args": {"action_id": a_send_refused},
            },
            "answer": {
                "id": 43,
                "ok": True,
                "result": {
                    "action_id": a_send_refused,
                    "state": "refused",
                    "code": "queue_changed",
                    "words": "Another message is waiting.",
                    "result": None,
                },
            },
        },
    )
    unknown_action = action_id(92)
    write_json(
        "outcome_unknown.json",
        {
            "about": "An outcome read returns unknown when Bridge ended after taking the act and before writing its end.",
            "request": {
                "id": 44,
                "op": "outcome",
                "args": {"action_id": unknown_action},
            },
            "answer": {
                "id": 44,
                "ok": True,
                "result": {
                    "action_id": unknown_action,
                    "state": "unknown",
                    "code": None,
                    "words": None,
                    "result": None,
                },
            },
        },
    )
    write_json(
        "closing.json",
        {
            "about": "A closing push tells the service why the connection is about to end.",
            "push": {"push": "closing", "why": "quit"},
        },
    )
    write_json(
        "again_list.json",
        {
            "about": "An again push for list tells a slow viewer to read the list anew.",
            "push": {"push": "again", "what": "list"},
        },
    )
    write_json(
        "again_chat.json",
        {
            "about": "An again push for chat names the chat that a slow viewer must read anew.",
            "push": {"push": "again", "what": "chat", "chat": c_a},
        },
    )
    write_json(
        "alive.json",
        {
            "about": "An alive push carries the run and the counts a reader holds after the pushes.",
            "push": {
                "push": "alive",
                "run": run,
                "list": 43,
                "chats": {c_a: 21},
            },
        },
    )
    write_json(
        "notice.json",
        {
            "about": "A notice push tells the service about a waiting chat and is numbered within the run.",
            "push": {
                "push": "notice",
                "run": run,
                "number": 5,
                "at": ts(55),
                "chat": c_a,
                "kind": "waiting",
                "title": "notes \u00b7 Fix the parser tests: waiting",
                "text": "Shell: make check",
            },
        },
    )

    pub_path = OUT / "signing_key.pub"
    with open(pub_path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(openssh_public_line(public_key))
    del private_key


if __name__ == "__main__":
    main()
