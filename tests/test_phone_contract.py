from __future__ import annotations

import base64
import copy
import getpass
import hashlib
import json
import os
import re
import socket
import subprocess
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ROOT = Path(__file__).resolve().parents[1]
PHONE_DIR = ROOT / "tests" / "fixtures" / "phone"
DOC_PATH = ROOT / "docs" / "phone.md"


def _doc_text() -> str:
    return DOC_PATH.read_text(encoding="utf-8").replace("\r\n", "\n")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8").replace("\r\n", "\n"))


def _examples() -> dict[str, dict]:
    return {p.name: _read_json(p) for p in sorted(PHONE_DIR.glob("*.json"))}


def _between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def _top_level_keys(snippet: str) -> set[str]:
    start = snippet.index("{")
    depth = 0
    keys: list[str] = []
    expect_key = False
    i = start
    while i < len(snippet):
        c = snippet[i]
        if c == '"':
            j = i + 1
            chars: list[str] = []
            while snippet[j] != '"':
                if snippet[j] == "\\":
                    chars.append(snippet[j])
                    j += 1
                chars.append(snippet[j])
                j += 1
            token = "".join(chars)
            if depth == 1 and expect_key:
                keys.append(token)
                expect_key = False
            i = j + 1
            continue
        if c == "{":
            depth += 1
            if depth == 1:
                expect_key = True
            i += 1
            continue
        if c == "}":
            depth -= 1
            i += 1
            if depth == 0:
                break
            continue
        if depth == 1:
            if c == ":":
                expect_key = False
            elif c == ",":
                expect_key = True
        i += 1
    return set(keys)


def _pushes(text: str) -> set[str]:
    reading = _between(text, "## Reading", "## Acting")
    push_text = reading.split("**Pushes.**", 1)[1].split("**Items in a push.**", 1)[0]
    pushes = set(re.findall(r"`([a-z_]+)`(?=\s*:)", push_text))
    if "`outcome`" in push_text:
        pushes.add("outcome")
    counting = reading.split("**Counting.**", 1)[1].split("### The shapes", 1)[0]
    if "`alive`" in counting:
        pushes.add("alive")
    return pushes


def _shape_fields(text: str) -> dict[str, set[str]]:
    section = _between(text, "### The shapes", "### A page of a chat")
    shapes: dict[str, set[str]] = {}
    for match in re.finditer(r"^\s*(?:- )?\*\*(\w+)\*\*: (.*)$", section, re.M):
        name, snippet = match.group(1), match.group(2)
        if name == "Item":
            continue
        shapes[name] = _top_level_keys(snippet)
    card_section = _between(text, "## A card", "## Acting")
    wrapper = re.search(r'`(\{"id","chat".*?\})`', card_section)
    assert wrapper is not None
    shapes["Card"] = _top_level_keys(wrapper.group(1))
    return shapes


def _item_fields(text: str) -> tuple[set[str], dict[str, set[str]]]:
    section = _between(text, "### The shapes", "### A page of a chat")
    base_match = re.search(r"^\s*- \*\*Item\*\*: (.*)$", section, re.M)
    assert base_match is not None
    base = _top_level_keys(base_match.group(1))
    kinds: dict[str, set[str]] = {}
    literal_values = {
        "you", "report", "agent", "offer", "read", "edit", "command",
        "search", "other", "running", "failed", "denied", "open", "allowed",
        "answered", "approved", "sent_back", "lost", "auto", "plain", "error",
        "null", "true", "false", "part",
    }
    item_part = section.split("- **Item**:", 1)[1].split("An item of another kind", 1)[0]
    bullets: list[str] = []
    for line in item_part.splitlines()[1:]:
        if re.match(r"^\s+- ", line):
            bullets.append(re.sub(r"^\s+- ", "", line))
        elif bullets and line.strip():
            bullets[-1] += " " + line.strip()
    for body in bullets:
        if ":" not in body:
            continue
        before, rest = body.split(":", 1)
        kind_names = re.findall(r"`([a-z_]+)`", before)
        clean = re.sub(r"\([^)]*\)", "", rest)
        clean = re.sub(r"\{[^}]*\}", "", clean)
        fields: set[str] = set()
        for chunk in re.split(r"[,;]", clean):
            head = chunk.split(":", 1)[0]
            for tok in re.findall(r"`([a-z_]+)`", head):
                if tok not in literal_values:
                    fields.add(tok)
        for kind in kind_names:
            kinds[kind] = fields
    return base, kinds


def _tool_states_from_page(text: str) -> set[str]:
    section = _between(text, "### The shapes", "### A page of a chat")
    match = re.search(r"`state` \(([^)]*)\)", section)
    assert match is not None
    return set(re.findall(r"`([a-z_]+)`", match.group(1)))


def _card_keys(text: str) -> set[str]:
    section = _between(text, "## A card", "## Acting")
    keys: set[str] = set()
    after_sep = False
    for line in section.splitlines():
        if line.strip().startswith("|---"):
            after_sep = True
            continue
        if not after_sep or not line.strip().startswith("|"):
            if after_sep and keys:
                break
            continue
        first = line.split("|")[1]
        keys.update(re.findall(r"`([a-z_]+)`", first))
    return keys


def _outcome_keys(text: str) -> set[str]:
    section = _between(text, "## Acting", "## Notices")
    match = re.search(r'`(\{"push":"outcome".*?\})`', section)
    assert match is not None
    return _top_level_keys(match.group(1))


def _notice_keys(text: str) -> set[str]:
    section = _between(text, "## Notices", "## Not in version 1")
    match = re.search(r'`(\{"push":"notice".*?\})`', section)
    assert match is not None
    return _top_level_keys(match.group(1))


def _parse_reading_args(cell: str) -> set[str]:
    cell = cell.strip()
    if not cell:
        return set()
    head = cell.split(":", 1)[0]
    return set(re.findall(r"`([a-z_]+)`", head))


def _parse_reading_result(cell: str, shapes: dict[str, set[str]], outcome_keys: set[str]) -> set[str]:
    cell = cell.strip()
    if cell.startswith("`{"):
        return _top_level_keys(cell)
    if cell.startswith("Usage"):
        return set(shapes["Usage"])
    if cell.startswith("Outcome"):
        return set(outcome_keys) - {"push"}
    raise AssertionError(cell)


def _table_cells(line: str) -> list[str]:
    placeholder = "\u0000"
    return [cell.replace(placeholder, "|") for cell in line.replace("\\|", placeholder).split("|")]


def _reading_table(text: str, shapes: dict[str, set[str]]) -> dict[str, dict[str, set[str]]]:
    outcome_keys = _outcome_keys(text)
    section = _between(text, "## Reading", "**Pushes.**")
    rows: dict[str, dict[str, set[str]]] = {}
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        cells = _table_cells(line)
        op_match = re.search(r"`([a-z_]+)`", cells[1])
        assert op_match is not None
        op = op_match.group(1)
        if op == "op":
            continue
        rows[op] = {
            "args": _parse_reading_args(cells[2]),
            "result": _parse_reading_result(cells[3], shapes, outcome_keys),
        }
    return rows


def _parse_act_fields(cell: str) -> set[str]:
    if not cell.strip():
        return set()
    clean = re.sub(r"\{[^}]*\}", "", cell)
    clean = re.sub(r"\[[^\]]*\]", "", clean)
    tokens = [(m.group(1), m.start(), m.end()) for m in re.finditer(r"`([A-Za-z0-9_]+)`", clean)]
    fields: set[str] = set()
    in_value = False
    saw_value = False
    value_ends = False
    prev_end = 0
    for i, (tok, start, end) in enumerate(tokens):
        between = clean[prev_end:start]
        if in_value:
            if (saw_value and value_ends and "," in between) or (not saw_value and "," in between):
                in_value = False
            else:
                if " or " in between.lower():
                    value_ends = True
                saw_value = True
                prev_end = end
                continue
        lower_between = between.strip().lower()
        next_text = clean[end:tokens[i + 1][1] if i + 1 < len(tokens) else len(clean)]
        if lower_between.endswith("for") or tok in {"null", "true", "false"}:
            prev_end = end
            continue
        fields.add(tok)
        if ":" in next_text:
            in_value = True
            saw_value = False
            value_ends = False
        prev_end = end
    return fields


def _acting_table(text: str) -> dict[str, dict[str, set[str]]]:
    section = _between(text, "## Acting", "**Taken, then done.**")
    rows: dict[str, dict[str, set[str]]] = {}
    for line in section.splitlines():
        if not line.startswith("| `"):
            continue
        cells = _table_cells(line)
        acts = re.findall(r"`([a-z_]+)`", cells[1])
        if acts == ["act"]:
            continue
        fields = _parse_act_fields(cells[2])
        result_cell = cells[3].strip()
        result = set() if result_cell == "`{}`" else _top_level_keys(result_cell)
        for act in acts:
            rows[act] = {"fields": fields, "result": result}
    return rows


def _outcome_states(text: str) -> set[str]:
    acting = _between(text, "## Acting", "## Notices")
    tail = acting.split("**Taken, then done.**", 1)[1]
    states = set(re.findall(r"^- `([a-z_]+)`", tail, re.M))
    if "`taken` while it is not done yet" in acting:
        states.add("taken")
    if '"state":"not_here"' in text:
        states.add("not_here")
    return states


def _all_pushes(examples: dict[str, dict]) -> list[dict]:
    return [ex["push"] for ex in examples.values() if isinstance(ex.get("push"), dict)]


def _signed_obj(ex: dict) -> tuple[str, dict]:
    signed = ex["request"]["args"]["signed"]
    return signed, json.loads(signed)


def test_every_example_file_has_the_agreed_layout() -> None:
    examples = _examples()
    assert examples
    allowed = {"about", "file", "first_line", "request", "answer", "push", "card"}
    for name, ex in examples.items():
        assert "about" in ex, name
        assert isinstance(ex["about"], str) and ex["about"].strip(), name
        assert "\n" not in ex["about"] and ex["about"].endswith("."), name
        assert set(ex) <= allowed, name
        if "request" in ex:
            is_act = ex["request"].get("op") == "act"
            ans = ex["answer"]
            if is_act:
                expected = {"about", "request", "answer"}
                if ans.get("ok"):
                    expected |= {"push"}
                else:
                    assert ans.get("ok") is False, name
                assert set(ex) == expected, name
            else:
                assert set(ex) == {"about", "request", "answer"}, name
            assert set(ex["request"]) == {"id", "op", "args"}, name
            if ans.get("ok") is True:
                assert set(ans) == {"id", "ok", "result"}, name
            else:
                assert set(ans) == {"id", "ok", "error"}, name
                assert set(ans["error"]) == {"code", "words"}, name
        elif "push" in ex:
            assert set(ex) == {"about", "push"}, name
        elif "card" in ex:
            assert set(ex) == {"about", "card"}, name
        elif "file" in ex:
            assert set(ex) == {"about", "file"} and name == "phone_json.json", name
        elif "first_line" in ex:
            assert set(ex) == {"about", "first_line"} and name == "first_line.json", name
        else:
            pytest.fail(name)
    assert set(examples["phone_json.json"]["file"]) == {"version", "port", "key", "run", "pid"}
    assert set(examples["first_line.json"]["first_line"]) == {"key"}


def test_every_shape_in_the_page_has_an_example() -> None:
    text = _doc_text()
    examples = _examples()
    expected_shapes = _shape_fields(text)
    assert {"Chat", "Tool", "Card"} <= set(expected_shapes)

    folders: list[dict] = []
    chats: list[dict] = []
    tools: list[dict] = []
    options: list[dict] = []
    parts: list[dict] = []
    queued: list[dict] = []
    usages: list[dict] = []
    rows: list[dict] = []
    cards: list[tuple[str, dict]] = []
    items: list[tuple[str, dict]] = []

    for name, ex in examples.items():
        ans = ex.get("answer", {})
        res = ans.get("result", {}) if isinstance(ans, dict) and ans.get("ok") else {}
        push = ex.get("push", {})
        if name.startswith("card_") and "card" in ex:
            cards.append((name, ex["card"]))
        if isinstance(res, dict):
            is_usage = {"at", "totals", "tools", "models", "folders", "plans"} <= set(res)
            if is_usage:
                usages.append(res)
            else:
                if "folders" in res:
                    folders.extend(res["folders"])
                if "chats" in res:
                    chats.extend(res["chats"])
                if isinstance(res.get("chat"), dict):
                    chats.append(res["chat"])
                if "tools" in res:
                    tools.extend(res["tools"])
            cards.extend((name, c) for c in res.get("cards", []))
            if "items" in res:
                items.extend((name, it) for it in res["items"])
            if isinstance(res.get("queued"), dict):
                queued.append(res["queued"])
        if isinstance(push, dict):
            if isinstance(push.get("chat"), dict):
                chats.append(push["chat"])
            if isinstance(push.get("chats"), list):
                for c in push["chats"]:
                    if isinstance(c, dict):
                        chats.append(c)
            if isinstance(push.get("folders"), list):
                folders.extend(push["folders"])
            if isinstance(push.get("items"), list):
                items.extend((name, it) for it in push["items"])
            if isinstance(push.get("cards"), list):
                cards.extend((name, c) for c in push["cards"])
            if isinstance(push.get("queued"), dict):
                queued.append(push["queued"])

    assert folders and chats and tools and cards and items

    for folder in folders:
        assert set(folder) == expected_shapes["Folder"]
    for chat in chats:
        assert set(chat) == expected_shapes["Chat"]
        for field in ("model", "effort", "mode"):
            if chat[field] is not None:
                assert set(chat[field]) == expected_shapes["Choice"]
        for helper in chat["helpers"]:
            assert set(helper) == {"chat", "tool", "model", "state", "says"}
            if helper["model"] is not None:
                assert set(helper["model"]) == expected_shapes["Choice"]
        assert set(chat["notify"]) == {"waiting", "finished"}
        for fact in chat["more"]:
            assert set(fact) == {"label", "text"}
    for tool in tools:
        assert set(tool) == expected_shapes["Tool"]
        assert set(tool["costs"]) == {"kind", "words"}
        assert set(tool["ready"]) == {"state", "says"}
        assert set(tool["can"]) == {"deny_note", "pictures", "files", "queue"}
        options.extend(tool["options"])
        if tool["ask_more"] is not None:
            assert set(tool["ask_more"]) == {"off", "on"}
            assert set(tool["ask_more"]["off"]) == {"mode"}
            assert set(tool["ask_more"]["on"]) == {"mode"}
    assert options
    for option in options:
        assert set(option) == expected_shapes["Option"]
        for choice in option["choices"]:
            assert set(choice) == {"value", "label", "note"}
        if option["by_model"] is not None:
            for choices in option["by_model"].values():
                for choice in choices:
                    assert set(choice) == {"value", "label", "note"}
    for card in [c for _, c in cards]:
        assert set(card) == expected_shapes["Card"]
        if card["text"] is not None:
            card_text = json.loads(card["text"])
            for field in card_text["fields"]:
                assert set(field) == {"label", "text", "style"}
            for question in card_text["questions"]:
                assert set(question) == {"id", "text", "header", "many", "own_words", "choices"}
                for choice in question["choices"]:
                    assert set(choice) == {"label", "note"}
    for queue in queued:
        assert set(queue) == expected_shapes["Queued"]
        parts.extend(queue["parts"])
    for usage in usages:
        assert set(usage) == expected_shapes["Usage"]
        for group in [usage["totals"], usage["tools"], usage["models"], usage["folders"]]:
            if isinstance(group, dict):
                rows.append(group)
            else:
                rows.extend(group)
        for plan in usage["plans"]:
            assert set(plan) == {"tool", "name", "at", "windows"}
            for window in plan["windows"]:
                assert set(window) == {"name", "seconds", "used", "resets"}
    assert usages and rows
    for row in rows:
        assert set(row) == expected_shapes["Row"]

    base_fields, kind_fields = _item_fields(text)
    assert base_fields == {"id", "at", "turn", "kind"}
    assert {"text", "tool", "card"} <= set(kind_fields)
    for _, item in items:
        assert item["kind"] in kind_fields
        assert set(item) == base_fields | kind_fields[item["kind"]]
        if item["kind"] == "mine":
            assert item["cut"] in (True, False)
            parts.extend(item["parts"])
        if item["kind"] == "tool":
            for field in ("input", "output"):
                if item[field] is not None:
                    assert set(item[field]) == {"text", "cut", "lines"}
            if item["changes"] is not None:
                assert set(item["changes"]) == {"added", "removed"}
    for part in parts:
        assert set(part) == expected_shapes["Part"]

    chat_and_older_items: list[dict] = []
    for filename in ("chat.json", "older.json"):
        res = _read_json(PHONE_DIR / filename)["answer"]["result"]
        chat_and_older_items.extend(res["items"])
    assert set(kind_fields) <= {it["kind"] for it in chat_and_older_items}

    tool_states_page = _tool_states_from_page(text)
    assert {"running", "denied"} <= tool_states_page
    tool_items = [it for it in chat_and_older_items if it["kind"] == "tool"]
    assert tool_states_page <= {it["state"] for it in tool_items}
    denied = [it for it in tool_items if it["state"] == "denied"]
    assert denied and all(it["output"] is None for it in denied)
    for it in tool_items:
        if it["output"] is not None and it["output"]["cut"]:
            assert len(it["output"]["text"]) == 4096
            assert it["output"]["lines"] > it["output"]["text"].count("\n")


def test_every_op_args_and_result_match_the_page() -> None:
    text = _doc_text()
    shapes = _shape_fields(text)
    table = _reading_table(text, shapes)
    assert {"hello", "chat"} <= set(table)
    examples = _examples()
    seen_ops: set[str] = set()
    for name, ex in examples.items():
        req = ex.get("request")
        if not isinstance(req, dict) or req.get("op") == "act":
            continue
        if ex.get("answer", {}).get("ok") is False:
            continue
        op = req["op"]
        assert op in table, (name, op)
        assert set(req["args"]) == table[op]["args"], (name, op)
        res = ex["answer"]["result"]
        if op == "outcome" and res == {"state": "not_here"}:
            seen_ops.add(op)
            continue
        assert set(res) == table[op]["result"], (name, op)
        seen_ops.add(op)
    assert set(table) <= seen_ops


def test_every_push_in_the_page_has_an_example() -> None:
    text = _doc_text()
    examples = _examples()
    pushes_page = _pushes(text)
    assert {"list", "chat"} <= pushes_page
    pushes = _all_pushes(examples)
    assert pushes_page <= {p["push"] for p in pushes}
    outcome_keys = _outcome_keys(text)
    notice_keys = _notice_keys(text)
    for push in pushes:
        kind = push["push"]
        if kind == "outcome":
            assert set(push) == outcome_keys
        elif kind == "notice":
            assert set(push) == notice_keys
        elif kind == "chat":
            assert {"push", "chat", "after", "count", "items", "grow"} <= set(push)
            assert set(push) <= {
                "push", "chat", "after", "count", "items", "grow", "cards", "queued",
            }
        elif kind == "list":
            assert {"push", "after", "count", "chats", "gone"} <= set(push)
            assert set(push) <= {"push", "after", "count", "chats", "gone", "folders"}
        elif kind == "tools":
            assert set(push) == {"push"}
        elif kind == "closing":
            assert set(push) == {"push", "why"}
        elif kind == "again":
            assert {"push", "what"} <= set(push)
            assert set(push) <= {"push", "what", "chat"}
        elif kind == "alive":
            assert set(push) == {"push", "run", "list", "chats"}


def test_every_act_and_outcome_matches_the_page() -> None:
    text = _doc_text()
    table = _acting_table(text)
    assert {"start", "send", "answer"} <= set(table)
    examples = _examples()
    found: set[str] = set()
    signed_strings: list[str] = []
    uuid_re = re.compile(
        r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
    )
    for name, ex in examples.items():
        req = ex.get("request", {})
        if req.get("op") != "act":
            continue
        signed, obj = _signed_obj(ex)
        signed_strings.append(signed)
        assert set(obj) == {"op", "action_id", "args", "service"}, name
        assert obj["op"] == "bridge", name
        assert uuid_re.match(obj["action_id"]), name
        act = obj["args"]["act"]
        assert act in table, (name, act)
        found.add(act)
        row_fields = table[act]["fields"]
        expected = {"run", "act"} | row_fields
        if act != "start":
            expected |= {"chat", "incarnation"}
        if act == "queued":
            required = {"run", "act", "chat", "incarnation"} | (row_fields - {"parts", "cards"})
            if obj["args"].get("do") == "replace":
                required |= {"parts", "cards"}
            expected = required
        assert set(obj["args"]) == expected, (name, act)
        if ex["answer"].get("ok") is False:
            assert ex["answer"]["error"]["code"] == "other_run", name
            assert obj["args"]["run"] != examples["phone_json.json"]["file"]["run"], name
            continue
        assert obj["args"]["run"] == examples["phone_json.json"]["file"]["run"], name
        push = ex["push"]
        assert push["push"] == "outcome", name
        assert push["action_id"] == obj["action_id"], name
        if push["state"] == "done":
            assert set(push["result"]) == table[act]["result"], (name, act)
        else:
            assert push["result"] is None, name
    assert found == set(table)
    assert any(" " in s for s in signed_strings)
    canonical = ["op", "action_id", "args", "service"]
    assert any(list(json.loads(s).keys()) != canonical for s in signed_strings)


def test_every_outcome_state_in_the_page_has_an_example() -> None:
    text = _doc_text()
    states_page = _outcome_states(text)
    assert {"done", "refused"} <= states_page
    examples = _examples()
    found: set[str] = set()
    for ex in examples.values():
        push = ex.get("push")
        if isinstance(push, dict) and push.get("push") == "outcome":
            found.add(push["state"])
        req = ex.get("request", {})
        if req.get("op") == "outcome":
            found.add(ex["answer"]["result"]["state"])
    assert states_page <= found


def test_tools_offer_every_value_used_by_chats_and_acts() -> None:
    examples = _examples()
    tools_result = examples["tools.json"]["answer"]["result"]
    tools = {tool["id"]: tool for tool in tools_result["tools"]}
    assert {"claude", "opencode", "acme"} <= set(tools)
    offered: dict[str, dict[str, set[str]]] = {}
    options_by_name: dict[str, dict[str, dict]] = {}
    tool_names = {tid: tool["name"] for tid, tool in tools.items()}
    for tid, tool in tools.items():
        offered[tid] = {
            opt["name"]: {c["value"] for c in opt["choices"]}
            for opt in tool["options"]
        }
        options_by_name[tid] = {opt["name"]: opt for opt in tool["options"]}
        model_values = offered[tid].get("model", set())
        for opt in tool["options"]:
            assert opt["value"] in offered[tid][opt["name"]], (tid, opt["name"])
            if opt["by_model"] is not None:
                assert set(opt["by_model"]) <= model_values, (tid, opt["name"])
                preset = options_by_name[tid]["model"]["value"]
                assert opt["choices"] == opt["by_model"][preset], (tid, opt["name"])
    claude_modes = offered["claude"].get("mode", set())
    assert {"auto", "default", "acceptEdits", "plan"} <= claude_modes
    claude_effort = options_by_name["claude"]["effort"]
    assert claude_effort["by_model"] is not None
    lengths = {len(v) for v in claude_effort["by_model"].values()}
    assert len(lengths) > 1
    model_ids = [values for tid in tools for values in [offered[tid].get("model")] if values]
    for i, first in enumerate(model_ids):
        for second in model_ids[i + 1:]:
            assert not (first & second)

    def effort_offered(tid: str, model_value: str, effort_value: str) -> bool:
        option = options_by_name[tid]["effort"]
        if option["by_model"] is None:
            return effort_value in offered[tid]["effort"]
        choices = option["by_model"].get(model_value, [])
        return effort_value in {c["value"] for c in choices}

    chats = list(examples["list.json"]["answer"]["result"]["chats"])
    chats.extend(examples["list_push.json"]["push"]["chats"])
    for chat in chats:
        tid = chat["tool"]
        assert tid in tools
        for field_name in ("model", "effort", "mode"):
            choice_value = chat[field_name]
            if field_name in offered[tid]:
                if choice_value is not None:
                    assert choice_value["value"] in offered[tid][field_name]
            else:
                assert choice_value is None, (chat["id"], field_name)
        if chat["effort"] is not None:
            assert effort_offered(
                tid, chat["model"]["value"], chat["effort"]["value"]
            ), (chat["id"], chat["model"], chat["effort"])
        for helper in chat["helpers"]:
            assert helper["tool"] in tools
            if helper["model"] is not None:
                assert helper["model"]["value"] in offered[helper["tool"]]["model"]

    folders = examples["list.json"]["answer"]["result"]["folders"]
    saved_folders = {f["id"] for f in folders if f["saved"] is True}
    new_chat = tools_result["new_chat"]
    assert set(new_chat) == saved_folders
    for folder, values in new_chat.items():
        tid = values["tool"]
        assert tid in tools
        assert values["model"] in offered[tid]["model"]
        if "effort" in offered[tid]:
            if values["effort"] is not None:
                assert values["effort"] in offered[tid]["effort"]
                assert effort_offered(tid, values["model"], values["effort"])
        else:
            assert values["effort"] is None

    for name, ex in examples.items():
        req = ex.get("request", {})
        if req.get("op") != "act":
            continue
        _, obj = _signed_obj(ex)
        act = obj["args"]["act"]
        args = obj["args"]
        if act == "start":
            tid = args["tool"]
            assert tid in tools
            assert set(args["options"]) == set(offered[tid])
            for option_name, value in args["options"].items():
                assert value in offered[tid][option_name], (name, option_name)
            if "effort" in args["options"]:
                assert effort_offered(
                    tid, args["options"]["model"], args["options"]["effort"]
                ), name
            if args["ask_more"] is not None:
                ask_more = tools[tid]["ask_more"]
                assert ask_more is not None
                if "mode" in args["options"]:
                    assert args["options"]["mode"] in {
                        ask_more["off"]["mode"], ask_more["on"]["mode"],
                    }
            continue
        assert args["chat"] in [c["id"] for c in chats]
        chat = next(c for c in chats if c["id"] == args["chat"])
        tid = chat["tool"]
        if act == "set":
            field_name = args["name"]
            if field_name in offered[tid]:
                assert args["from"] in offered[tid][field_name]
                assert args["to"] in offered[tid][field_name]
                assert chat[field_name]["value"] == args["from"]
            else:
                assert field_name == "ask_more"
                assert tools[tid]["ask_more"] is not None
                assert chat["ask_more"] == args["from"]
                assert isinstance(args["to"], bool)
        elif act == "notify":
            assert args["from"] == chat["notify"]
        elif act == "answer":
            card = _card_by_id(examples, args["card"])
            card_text = json.loads(card["text"])
            assert card_text["tool"] == tool_names[tid]
            assert card["chat"] == args["chat"]
            assert card["incarnation"] == args["incarnation"]
            assert card["hash"] == args["hash"]
            kind = args["answer"]["kind"]
            if kind == "answers":
                assert "answers" in card_text["answers"]
            else:
                assert kind in card_text["answers"]
        elif act == "send":
            for entry in args["cards"]:
                assert set(entry) == {"id", "hash"}
                card = _card_by_id(examples, entry["id"])
                assert card["hash"] == entry["hash"]
                assert card["answer_by"] == "message"
                assert card["chat"] == args["chat"]
                assert card["incarnation"] == args["incarnation"]


def _card_by_id(examples: dict[str, dict], card_id: str) -> dict:
    for name, ex in examples.items():
        if name.startswith("card_") and ex["card"]["id"] == card_id:
            return ex["card"]
    raise AssertionError(card_id)


def test_cards_and_acts_fit_their_chats() -> None:
    text = _doc_text()
    examples = _examples()
    tools = {t["id"]: t for t in examples["tools.json"]["answer"]["result"]["tools"]}
    chats = {c["id"]: c for c in examples["list.json"]["answer"]["result"]["chats"]}
    cards = _cards_with_source(examples)
    for name, card in cards:
        assert card["chat"] in chats, name
        chat = chats[card["chat"]]
        assert card["incarnation"] == chat["incarnation"], name
        if card["text"] is not None:
            card_text = json.loads(card["text"])
            assert card_text["tool"] == tools[chat["tool"]]["name"], name
    for name, ex in examples.items():
        req = ex.get("request", {})
        if req.get("op") != "act":
            continue
        _, obj = _signed_obj(ex)
        args = obj["args"]
        if args["act"] == "start":
            continue
        assert args["chat"] in chats, name
        chat = chats[args["chat"]]
        assert args["incarnation"] == chat["incarnation"], name
        if args["act"] == "answer":
            card = _card_by_id(examples, args["card"])
            assert card["chat"] == args["chat"], name
            assert card["incarnation"] == args["incarnation"], name
            assert json.loads(card["text"])["tool"] == tools[chat["tool"]]["name"], name

    start_acts = [
        ex for ex in examples.values()
        if ex.get("request", {}).get("op") == "act"
        and _signed_obj(ex)[1]["args"]["act"] == "start"
    ]
    opencode_starts = [
        ex for ex in start_acts if _signed_obj(ex)[1]["args"]["tool"] == "opencode"
    ]
    assert opencode_starts
    new_chat = examples["list_push.json"]["push"]["chats"][0]
    any_start = opencode_starts[0]
    _, start_obj = _signed_obj(any_start)
    assert start_obj["args"]["tool"] == new_chat["tool"]
    assert start_obj["args"]["title"] == new_chat["title"]
    assert any_start["push"]["result"]["chat"] == new_chat["id"]
    assert "effort" not in start_obj["args"]["options"]

    card_question = json.loads(_card_by_id(examples, "req-2")["text"])
    assert len(card_question["questions"]) == 2
    first_q, second_q = card_question["questions"]
    assert first_q["many"] is False
    assert {c["label"] for c in first_q["choices"]} == {"Keep it", "Remove it"}
    assert second_q["many"] is True and second_q["own_words"] is True
    assert second_q["header"] is None
    answers_act = None
    for ex in examples.values():
        req = ex.get("request", {})
        if req.get("op") == "act":
            _, obj = _signed_obj(ex)
            if obj["args"]["act"] == "answer" and obj["args"]["answer"]["kind"] == "answers":
                answers_act = obj["args"]
    assert answers_act is not None
    assert set(answers_act["answer"]["answers"]) == {
        q["id"] for q in card_question["questions"]
    }
    q2_answers = answers_act["answer"]["answers"][second_q["id"]]
    q2_labels = {c["label"] for c in second_q["choices"]}
    assert any(a in q2_labels for a in q2_answers)
    assert any(a not in q2_labels for a in q2_answers)

    card_change = _card_by_id(examples, "req-7")
    change_text = json.loads(card_change["text"])
    change_fields = [f for f in change_text["fields"] if f["style"] == "change"]
    assert change_fields
    assert any(ord(ch) > 127 for ch in change_fields[0]["text"])
    assert not change_fields[0]["text"].isascii()


def test_usage_rows_add_up_and_plans_fit_the_time() -> None:
    examples = _examples()
    about = examples["usage.json"]["about"]
    assert about == (
        "In a row dollars is money really paid, and plan is dollars too: "
        "what the turns covered by a plan would have cost at list price, not tokens."
    )
    usage = examples["usage.json"]["answer"]["result"]
    fields = [
        "turns", "input", "output", "cached", "thinking",
        "dollars", "plan", "unknown",
    ]
    totals = usage["totals"]
    for group_name in ("tools", "models", "folders"):
        group = usage[group_name]
        assert group
        for field_name in fields:
            assert sum(row[field_name] for row in group) == totals[field_name], (group_name, field_name)
    for row in [totals, *usage["tools"], *usage["models"], *usage["folders"]]:
        assert row["unknown"] <= row["turns"]
    by_label = {row["label"]: row for row in usage["tools"]}
    claude = by_label["Claude Code"]
    opencode = by_label["OpenCode"]
    acme = by_label["Acme Coder"]
    assert claude["dollars"] == 0.0 and claude["plan"] > 0
    assert opencode["dollars"] > 0 and opencode["plan"] > 0 and opencode["unknown"] == 1
    assert acme["dollars"] == 0.0 and acme["plan"] == 0.0 and acme["unknown"] == 0
    assert acme["input"] + acme["output"] > 0

    usage_at = usage["at"]
    plans = usage["plans"]
    assert plans
    for plan in plans:
        assert plan["at"] <= usage_at
    two_window = [
        p for p in plans
        if {"5 h", "7 d"} <= {w["name"] for w in p["windows"]}
    ]
    assert two_window
    for window in [w for p in plans for w in p["windows"]]:
        if window["used"] is None:
            assert window["resets"] <= usage_at
        else:
            assert usage_at < window["resets"] <= usage_at + window["seconds"]
    assert any(w["used"] is None for p in plans for w in p["windows"])


def test_list_story_and_folders() -> None:
    text = _doc_text()
    examples = _examples()
    list_ex = examples["list.json"]
    about = list_ex["about"].lower()
    assert "not the number of chats" in about
    result = list_ex["answer"]["result"]
    assert result["count"] == 41
    chats = result["chats"]
    assert len(chats) in (6, 7)
    states = {c["state"] for c in chats}
    assert {"starting", "working", "waiting", "idle", "stopped", "failed"} <= states
    card_ids = {
        ex["card"]["id"] for name, ex in examples.items()
        if name.startswith("card_") and "card" in ex
    }
    for chat in chats:
        if chat["state"] == "waiting":
            assert chat["cards"]
            assert set(chat["cards"]) <= card_ids
        if chat["state"] == "failed":
            assert isinstance(chat["says"], str) and chat["says"].strip()
        if chat["state"] == "stopped":
            assert chat["since"] is None
    folders = result["folders"]
    by_name: dict[str, list[dict]] = {}
    for folder in folders:
        by_name.setdefault(folder["name"], []).append(folder)
    same = [items for items in by_name.values() if len(items) >= 2]
    assert same
    under_values = {f["under"] for items in same for f in items if f["under"] is not None}
    assert {"dev", "old"} <= under_values
    assert any(
        len({f["under"] for f in items}) >= 2 for items in same
    )
    assert any(f["under"] is None for f in folders)
    unsaved = [f for f in folders if f["saved"] is False]
    assert unsaved
    for folder in unsaved:
        assert any(c["folder"] == folder["id"] for c in chats)
    starting_claude = [
        c for c in chats if c["tool"] == "claude" and c["state"] == "starting"
    ]
    assert starting_claude
    assert all(c["ask_more"] is True for c in starting_claude)
    assert all(c["mode"] == {"value": "default", "label": "Default"} for c in starting_claude)
    assert "need not be the last item" in examples["chat.json"]["about"]
    assert {"chat", "list"} <= set(_reading_table(text, _shape_fields(text)))


def test_item_times_rise_and_stay_with_their_ids() -> None:
    examples = _examples()
    older_items = examples["older.json"]["answer"]["result"]["items"]
    chat_items = examples["chat.json"]["answer"]["result"]["items"]
    older_at = {it["id"]: it["at"] for it in older_items}
    chat_at = {it["id"]: it["at"] for it in chat_items}
    assert max(older_at.values()) < min(chat_at.values())
    assert len(set(older_at) & set(chat_at)) == 0
    for push in _all_pushes(examples):
        if push.get("push") != "chat":
            continue
        for item in push.get("items", []):
            item_id = item["id"]
            if item_id in older_at:
                assert item["at"] == older_at[item_id]
            elif item_id in chat_at:
                assert item["at"] == chat_at[item_id]
            else:
                assert item["at"] >= max(chat_at.values())
    tool_items = [it for it in older_items + chat_items if it["kind"] == "tool"]
    for push in _all_pushes(examples):
        if push.get("push") == "chat":
            tool_items.extend(it for it in push.get("items", []) if it["kind"] == "tool")
    names = {it["name"] for it in tool_items}
    assert {"Bash", "Read", "Edit"} <= names
    assert not ({"Claude Code", "OpenCode", "Acme Coder"} & names)
    done_tool = [
        it for it in chat_items if it["kind"] == "tool" and it["state"] == "running"
    ]
    assert done_tool
    running_id = done_tool[0]["id"]
    done_push = examples["chat_push_done.json"]["push"]
    repeated = [it for it in done_push["items"] if it["id"] == running_id]
    assert repeated and repeated[0]["at"] == chat_at[running_id]


def test_what_is_older_than_the_end_that_is_held_is_left_out() -> None:
    page = " ".join(_doc_text().split())
    assert "whose `at` is not after that of the oldest item it holds, is left out while there are older pages" in page
    assert "A `grow` for an item that is not held is passed over while there are older pages" in page
    examples = _examples()
    read = examples["chat_end.json"]["answer"]["result"]
    push = examples["chat_push_old.json"]["push"]
    assert read["older"] is not None and push["chat"] == read["chat"]["id"] and push["after"] == read["count"]
    held = {item["id"]: copy.deepcopy(item) for item in read["items"]}
    oldest = min(item["at"] for item in read["items"])
    left_out = [item for item in push["items"] if item["id"] not in held and item["at"] <= oldest]
    assert left_out == push["items"] and left_out[0]["at"] == oldest  # the same second is what is easily missed
    assert left_out[0]["id"] < read["items"][0]["id"]
    passed_over = [grow["id"] for grow in push["grow"] if grow["id"] not in held]
    assert len(passed_over) == 1
    for grow in push["grow"]:
        if grow["id"] in held:
            assert grow["at"] == len(held[grow["id"]]["text"])
            held[grow["id"]]["text"] += grow["add"]
    assert list(held) == ["it-210", "it-211"] and held["it-211"]["text"] == "I sort the notes by month."


def test_unseen_is_an_older_finished_turn() -> None:
    examples = _examples()
    chat_ex = examples["chat.json"]["answer"]["result"]
    chat_obj = chat_ex["chat"]
    older_turns = {
        it["turn"] for it in examples["older.json"]["answer"]["result"]["items"]
        if it["turn"] is not None
    }
    running_text = [
        it for it in chat_ex["items"]
        if it["kind"] == "text" and it["done"] is False
    ]
    assert running_text
    running_turn = running_text[0]["turn"]
    unseen = chat_obj["unseen"]
    assert unseen is not None and unseen in older_turns and unseen != running_turn
    list_chat = next(
        c for c in examples["list.json"]["answer"]["result"]["chats"]
        if c["id"] == chat_obj["id"]
    )
    assert list_chat["unseen"] == unseen
    seen = examples["seen.json"]
    assert seen["request"]["args"]["chat"] == chat_obj["id"]
    assert seen["request"]["args"]["turn"] == unseen
    assert seen["answer"]["result"] == {"cleared": True}


def test_grow_counts_code_points_and_appends() -> None:
    examples = _examples()
    chat_ex = examples["chat.json"]["answer"]["result"]
    items = chat_ex["items"]
    growing = [it for it in items if it["kind"] == "text" and it["done"] is False]
    assert len(growing) == 1
    text_item = growing[0]
    text = text_item["text"]
    thinking_indexes = [
        i for i, it in enumerate(items)
        if it["kind"] == "thinking" and it["turn"] == text_item["turn"]
    ]
    text_index = items.index(text_item)
    assert thinking_indexes and max(thinking_indexes) < text_index
    later_text = [
        it for it in items[text_index + 1:]
        if it["kind"] == "text" and it["turn"] == text_item["turn"]
    ]
    assert not later_text
    assert "é" in text
    assert any(ord(ch) > 0xFFFF for ch in text)
    assert "\u200d" in text
    grow_push = examples["chat_push_grow.json"]["push"]
    assert grow_push["after"] == chat_ex["count"]
    assert grow_push["count"] > grow_push["after"]
    assert len(grow_push["grow"]) == 1
    grow = grow_push["grow"][0]
    assert grow["id"] == text_item["id"]
    assert grow["at"] == len(text)
    assert grow["at"] != len(text.encode("utf-16-le")) // 2
    joined = text[:grow["at"]] + grow["add"] + text[grow["at"]:]
    assert joined == text + grow["add"]
    assert not (text.endswith(" ") and grow["add"].startswith(" "))


def test_detail_returns_the_whole_cut_output() -> None:
    examples = _examples()
    older_items = examples["older.json"]["answer"]["result"]["items"]
    cut_items = [
        it for it in older_items
        if it["kind"] == "tool" and it["output"] is not None and it["output"]["cut"]
    ]
    assert len(cut_items) == 1
    cut_item = cut_items[0]
    detail_ex = examples["detail.json"]
    assert detail_ex["request"]["args"]["item"] == cut_item["id"]
    assert detail_ex["request"]["args"]["which"] == "output"
    assert detail_ex["request"]["args"]["chat"] == examples["chat.json"]["answer"]["result"]["chat"]["id"]
    result = detail_ex["answer"]["result"]
    assert result["cut"] is False
    assert result["text"].startswith(cut_item["output"]["text"])
    assert len(result["text"].splitlines()) == cut_item["output"]["lines"]


def test_notice_more_and_older_story() -> None:
    examples = _examples()
    card_permission = json.loads(examples["card_permission.json"]["card"]["text"])
    notice = examples["notice.json"]["push"]
    assert notice["text"] == f"{card_permission['title']}: {card_permission['fields'][0]['text']}"

    chats = examples["list.json"]["answer"]["result"]["chats"]
    main = next(
        c for c in chats
        if c["id"] == examples["chat.json"]["answer"]["result"]["chat"]["id"]
    )
    assert {"label": "Context", "text": "43k of 200k"} in main["more"]
    for chat in chats:
        other_strings = {
            value for key, value in chat.items()
            if key != "more" and isinstance(value, str)
        }
        for fact in chat["more"]:
            assert fact["label"] not in chat, (chat["id"], fact)
            assert fact["text"] not in other_strings, (chat["id"], fact)
            assert fact["label"] not in {"Branch", "Folder", "Title", "Tool"}

    notice_items = [
        it for it in examples["chat.json"]["answer"]["result"]["items"]
        if it["kind"] == "notice"
    ]
    assert notice_items
    assert notice_items[0]["text"].strip().endswith(".")
    assert len(notice_items[0]["text"]) > 12

    older_items = examples["older.json"]["answer"]["result"]["items"]
    assert any(it["kind"] == "mine" and it["from"] == "report" for it in older_items)
    assert any(it["kind"] == "card" and it["by"] == "auto" for it in older_items)


def test_only_a_start_may_have_no_parts() -> None:
    page = " ".join(_doc_text().split())
    assert "`start` may have `parts: []`" in page
    assert "`send`, and `queued` with `replace`, refuse an empty message with `does_not_fit`" in page
    examples = _examples()
    without = {name for name, ex in examples.items() if ex.get("request", {}).get("op") == "act" and _signed_obj(ex)[1]["args"].get("parts") == []}
    assert without == {"act_start_empty.json"}
    empty = examples["act_start_empty.json"]
    args = _signed_obj(empty)[1]["args"]
    assert args["title"] and args["options"] and True in args["notify"].values()  # it has all but the message
    assert empty["push"]["state"] == "done" and set(empty["push"]["result"]) == {"chat"}


def test_answers_codes_and_files_agree() -> None:
    text = _doc_text()
    examples = _examples()
    assert examples["act_start_ask_more.json"]["about"] == (
        "With ask_more true the settings under the tool's on are put in place, "
        "so this chat starts in the mode default although its options say auto."
    )
    assert examples["outcome_not_here.json"]["about"] == (
        "Bridge never took this number; numbers are kept when Bridge starts anew, "
        "so another run is no reason for this answer."
    )
    for name, ex in examples.items():
        if "request" in ex:
            assert ex["answer"]["id"] == ex["request"]["id"], name

    error_block = text.split("Codes:", 1)[1].split("\n\n", 1)[0]
    error_codes = set(re.findall(r"`([a-z_]+)`", error_block))
    assert {"bad_request", "other_run"} <= error_codes
    acting = _between(text, "## Acting", "## Notices")
    match = re.search(r"`refused`, with `words` and a `code`: (.*?);", acting, re.S)
    assert match is not None
    refusal_codes = set(re.findall(r"`([a-z_]+)`", match.group(1)))
    assert {"queue_changed", "stale"} <= refusal_codes

    for name, ex in examples.items():
        answer = ex.get("answer")
        if isinstance(answer, dict) and answer.get("ok") is False:
            assert answer["error"]["code"] in error_codes, name
        push = ex.get("push")
        if isinstance(push, dict) and push.get("push") == "outcome":
            if push["state"] == "refused":
                assert push["code"] in refusal_codes, name
        req = ex.get("request", {})
        if req.get("op") == "outcome":
            result = answer["result"]
            if result.get("state") == "refused":
                assert result["code"] in refusal_codes, name

    act_outcomes = {}
    for name, ex in examples.items():
        if ex.get("request", {}).get("op") != "act":
            continue
        push = ex.get("push")
        if isinstance(push, dict) and push.get("push") == "outcome":
            act_outcomes[push["action_id"]] = push
    for filename in ("outcome_done.json", "outcome_refused.json"):
        result = examples[filename]["answer"]["result"]
        push = act_outcomes[result["action_id"]]
        assert {k: v for k, v in push.items() if k != "push"} == result, filename

    chat_obj = examples["chat.json"]["answer"]["result"]["chat"]
    list_chats = {c["id"]: c for c in examples["list.json"]["answer"]["result"]["chats"]}
    assert list_chats[chat_obj["id"]] == chat_obj


def _example_strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out: list[str] = []
        for key, item in value.items():
            if key == "sig":
                continue
            out.extend(_example_strings(item))
        return out
    if isinstance(value, list):
        out = []
        for item in value:
            out.extend(_example_strings(item))
        return out
    return []


def test_no_example_names_a_person_a_computer_or_a_path() -> None:
    assert PHONE_DIR.is_dir()
    files = sorted(p for p in PHONE_DIR.iterdir() if p.is_file())
    assert files
    universe: dict[str, str] = {}
    for path in files:
        if path.suffix == ".json":
            data = _read_json(path)
            universe[path.name] = "\n".join(_example_strings(data))
        else:
            raw = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
            parts = raw.split()
            if len(parts) >= 3:
                universe[path.name] = " ".join([parts[0], "KEY", parts[-1]])
            else:
                universe[path.name] = raw

    absolute_posix = re.compile(r"(?<![\w/:])/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
    home_folder = re.compile(r"(?<![\w])~[\\/]|%USERPROFILE%|%HOMEPATH%|\$HOME", re.I)
    windows_abs = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/][^\s\"']*")
    unc = re.compile(r"\\\\[A-Za-z0-9._-]+\\")
    email = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
    ipv4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
    ipv6 = re.compile(r"(?<![0-9A-Za-z:])(?:[0-9A-Fa-f]{1,4}:){2,}[0-9A-Fa-f:]*")
    dotted = re.compile(
        r"(?<![\w./-])([A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
        r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)*\.[A-Za-z]{2,})(?![\w/-])"
    )
    file_extensions = {
        "py", "json", "md", "txt", "js", "ts", "html", "css", "sqlite",
        "log", "pub", "toml", "lock", "yml", "yaml", "sh", "bat",
    }
    ignored_names = {
        "root", "runner", "runneradmin", "dev", "user", "admin",
        "nobody", "localhost", "example",
    }
    machine_names: list[str] = []
    try:
        machine_names.append(getpass.getuser())
    except Exception:
        for key in ("USER", "USERNAME", "LOGNAME"):
            if key in os.environ:
                machine_names.append(os.environ[key])
                break
    hostname = socket.gethostname()
    machine_names.append(hostname)
    if "." in hostname:
        machine_names.append(hostname.split(".", 1)[0])

    for filename, content in universe.items():
        assert not absolute_posix.search(content), filename
        assert not home_folder.search(content), filename
        assert not windows_abs.search(content), filename
        assert not unc.search(content), filename
        assert not email.search(content), filename
        for addr in ipv4.findall(content):
            assert addr == "127.0.0.1", (filename, addr)
        for addr in ipv6.findall(content):
            assert False, (filename, addr)
        assert not re.search(r"\blocalhost\b", content, re.I), filename
        for host in dotted.findall(content):
            last = host.rsplit(".", 1)[1].lower()
            if last in file_extensions:
                continue
            assert host == "example.org" or host.endswith(".example.org"), (filename, host)
        for name in machine_names:
            check = name.strip()
            if not check or len(check) < 4:
                continue
            if check.lower() in ignored_names:
                continue
            pattern = r"(?<![A-Za-z0-9_])" + re.escape(check) + r"(?![A-Za-z0-9_])"
            assert not re.search(pattern, content, re.I), (filename, check)


def _cards_with_source(examples: dict[str, dict]) -> list[tuple[str, dict]]:
    found: list[tuple[str, dict]] = []
    for name, ex in examples.items():
        if "card" in ex:
            found.append((name, ex["card"]))
        ans = ex.get("answer", {})
        if isinstance(ans, dict) and ans.get("ok"):
            res = ans.get("result")
            if isinstance(res, dict) and isinstance(res.get("cards"), list):
                for card in res["cards"]:
                    found.append((name, card))
        push = ex.get("push")
        if isinstance(push, dict) and isinstance(push.get("cards"), list):
            for card in push["cards"]:
                found.append((name, card))
    return found


def test_every_card_example_has_the_right_hash() -> None:
    examples = _examples()
    cards = _cards_with_source(examples)
    assert cards
    expected_keys = _card_keys(_doc_text())
    assert len(expected_keys) == 11
    assert {"card", "id", "kind"} <= expected_keys
    assert any(name == "card_unknown_key.json" for name, _ in cards)
    assert any(name == "card_too_big.json" for name, _ in cards)
    for name, card in cards:
        if card["text"] is None:
            assert card["hash"] is None
            assert name == "card_too_big.json"
            continue
        digest = hashlib.sha256(card["text"].encode("utf-8")).hexdigest()
        assert card["hash"] == digest, name
        assert re.fullmatch(r"[0-9a-f]{64}", card["hash"]), name
        text_obj = json.loads(card["text"])
        keys = set(text_obj)
        if name == "card_unknown_key.json":
            assert len(keys) == len(expected_keys) + 1
            assert expected_keys < keys
        else:
            assert keys == expected_keys, name


def _public_key():
    raw = (PHONE_DIR / "signing_key.pub").read_text(encoding="utf-8").replace("\r\n", "\n")
    line = raw.strip()
    assert "\n" not in line
    assert line.endswith(" example")
    return serialization.load_ssh_public_key((line + "\n").encode("ascii"))


def test_every_act_example_has_a_good_signature() -> None:
    examples = _examples()
    public_key = _public_key()
    checked = 0
    for name, ex in examples.items():
        req = ex.get("request", {})
        if req.get("op") != "act":
            continue
        signed = req["args"]["signed"]
        sig = base64.b64decode(req["args"]["sig"], validate=True)
        data = signed.encode("utf-8")
        public_key.verify(sig, data, ec.ECDSA(hashes.SHA256()))
        changed = bytearray(data)
        changed[len(changed) // 2] ^= 0x01
        with pytest.raises(InvalidSignature):
            public_key.verify(sig, bytes(changed), ec.ECDSA(hashes.SHA256()))
        checked += 1
    assert checked >= len(_acting_table(_doc_text()))


def test_no_private_key_is_in_the_repository() -> None:
    own = Path(__file__).resolve()
    marker = b"PRIVATE" + b" KEY-----"
    candidates: list[Path] = []
    try:
        result = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
        names = [n for n in result.stdout.decode("utf-8").split("\0") if n]
        candidates = [ROOT / n for n in names]
    except Exception:
        for folder in ("bridge", "docs", "tests", "tools"):
            base = ROOT / folder
            if base.is_dir():
                candidates.extend(p for p in base.rglob("*") if p.is_file())
    assert candidates
    found = []
    for path in candidates:
        if not path.is_file():
            continue
        if path.resolve() == own:
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if marker in data:
            found.append(str(path.relative_to(ROOT)))
    assert not found, found


def test_the_pushes_follow_what_was_read() -> None:
    examples = _examples()
    list_result = examples["list.json"]["answer"]["result"]
    count = list_result["count"]
    assert count == 41
    list_push = examples["list_push.json"]["push"]
    assert list_push["after"] == count
    assert list_push["count"] == 42
    list_count = list_push["count"]

    gone_push = examples["list_push_gone.json"]["push"]
    assert gone_push["push"] == "list"
    assert gone_push["after"] == list_count
    list_count = gone_push["count"]
    assert list_count == 43
    assert gone_push["chats"] == []
    original_chats = {c["id"]: c for c in list_result["chats"]}
    assert len(gone_push["gone"]) == 1
    gone_chat = original_chats[gone_push["gone"][0]]
    gone_folder = next(f for f in list_result["folders"] if f["id"] == gone_chat["folder"])
    assert gone_folder["saved"] is False
    assert sum(1 for c in list_result["chats"] if c["folder"] == gone_folder["id"]) == 1
    left_folders = [
        f for f in list_result["folders"] if f["id"] != gone_folder["id"]
    ]
    assert gone_push["folders"] == left_folders

    chat_result = examples["chat.json"]["answer"]["result"]
    chat_id = chat_result["chat"]["id"]
    chat_count = chat_result["count"]
    items = {item["id"]: copy.deepcopy(item) for item in chat_result["items"]}

    grow_push = examples["chat_push_grow.json"]["push"]
    assert grow_push["push"] == "chat"
    assert grow_push["chat"] == chat_id
    assert grow_push["after"] == chat_count
    chat_count = grow_push["count"]
    for item in grow_push.get("items", []):
        items[item["id"]] = copy.deepcopy(item)
    for grow in grow_push["grow"]:
        item = items[grow["id"]]
        text = item["text"]
        at = grow["at"]
        assert at == len(text)
        item["text"] = text[:at] + grow["add"] + text[at:]

    done_push = examples["chat_push_done.json"]["push"]
    assert done_push["push"] == "chat"
    assert done_push["chat"] == chat_id
    assert done_push["after"] == chat_count
    chat_count = done_push["count"]
    running_ids = {
        item["id"]
        for item in items.values()
        if item.get("kind") == "tool" and item.get("state") == "running"
    }
    for item in done_push.get("items", []):
        assert item["id"] in items
        if item.get("kind") == "tool":
            assert item["id"] in running_ids
            assert item["at"] == items[item["id"]]["at"]
        items[item["id"]] = copy.deepcopy(item)

    cards_push = examples["chat_push_cards.json"]["push"]
    assert cards_push["push"] == "chat"
    assert cards_push["chat"] == chat_id
    assert cards_push["after"] == chat_count
    chat_count = cards_push["count"]
    assert chat_count == 20
    assert cards_push["cards"] == []
    assert cards_push["queued"]["number"] == 2
    send_ex = examples["act_send.json"]
    _, send_obj = _signed_obj(send_ex)
    assert cards_push["queued"]["parts"] == send_obj["args"]["parts"]
    card_id = examples["card_permission.json"]["card"]["id"]
    card_items_after = []
    for item in cards_push.get("items", []):
        assert item["id"] in items
        assert item["at"] == items[item["id"]]["at"]
        items[item["id"]] = copy.deepcopy(item)
        card_items_after.append(item)
    assert any(
        it["kind"] == "card" and it["card"] == card_id
        and it["outcome"] == "allowed" and it["by"] == "you"
        for it in card_items_after
    )

    text_done_push = examples["chat_push_text_done.json"]["push"]
    assert text_done_push["push"] == "chat"
    assert text_done_push["chat"] == chat_id
    assert text_done_push["after"] == chat_count
    chat_count = text_done_push["count"]
    assert chat_count == 21
    grown_text = items["it-002"]["text"]
    text_item_before = copy.deepcopy(items["it-002"])
    for item in text_done_push.get("items", []):
        if item["id"] == "it-002":
            assert item["kind"] == "text"
            assert item["text"] == grown_text
            assert item["done"] is True
            assert item["at"] == text_item_before["at"]
            assert item["turn"] == text_item_before["turn"]
        assert item.get("id") in items or item["id"] == "it-007"
        items[item["id"]] = copy.deepcopy(item)
    assert list(items.keys())[-1] == "it-007"
    new_text = items["it-007"]
    assert new_text["kind"] == "text" and new_text["done"] is False
    assert new_text["turn"] == text_item_before["turn"]

    alive = examples["alive.json"]["push"]
    assert alive["push"] == "alive"
    assert alive["list"] == list_count
    assert alive["chats"][chat_id] == chat_count
    assert alive["run"] == examples["phone_json.json"]["file"]["run"]

    queued_acts = []
    for ex in examples.values():
        req = ex.get("request", {})
        if req.get("op") == "act":
            _, obj = _signed_obj(ex)
            if obj["args"]["act"] == "queued":
                queued_acts.append(obj["args"])
    assert queued_acts
    for args in queued_acts:
        assert args["number"] == cards_push["queued"]["number"]
