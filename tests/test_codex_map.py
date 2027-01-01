"""Tests for the pure mapping between codex app-server messages and Bridge events (ON-036)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

from bridge.adapters.codex_map import (
    IGNORED_NOTIFICATIONS,
    MAPPED_NOTIFICATIONS,
    CodexMapState,
    file_diffs,
    is_plain_command,
    map_notification,
    refuse_reply,
    request_event,
    request_reply,
    unwrap_command,
)
from bridge.adapters.codex_options import (
    MODES,
    blocks_to_input,
    normalise_mode,
    picker_options,
    settings_match,
    settings_params,
    skill_commands,
    tool_limits,
)
from bridge.events import KINDS, Event

FIXTURES = Path(__file__).parent / "fixtures" / "codex"
PS = '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe"'


def _messages(name: str) -> list[dict[str, Any]]:
    text = (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def _replay(name: str) -> tuple[list[Event], CodexMapState]:
    """Map a fixture's notifications and requests in order, as the session would."""
    state = CodexMapState(thread_id="main", folder="C:\\scratch\\repo")
    events: list[Event] = []
    for msg in _messages(name):
        if "id" in msg:
            ev = request_event(
                msg["method"], msg["params"], state, request_id="r1", turn_id="t1", outside=True
            )
            events.extend([ev] if ev else [])
        else:
            events.extend(map_notification(msg["method"], msg["params"], state, "t1"))
    assert all(ev.kind in KINDS for ev in events)
    return events, state


def _of(events: list[Event], kind: str) -> list[Event]:
    return [ev for ev in events if ev.kind == kind]


def _text(events: list[Event], kind: str = "text") -> str:
    return "".join(ev.data["text"] for ev in _of(events, kind))


# ---- modes and settings ----


def test_modes_never_grant_full_access() -> None:
    assert list(MODES) == ["default", "ask", "plan", "read-only", "auto-review"]
    got = {k: (m.approval_policy, m.sandbox, m.reviewer, m.collaboration) for k, m in MODES.items()}
    assert got == {
        "default": ("on-request", "workspaceWrite", "user", "default"),
        "ask": ("untrusted", "workspaceWrite", "user", "default"),
        "plan": ("on-request", "readOnly", "user", "plan"),
        "read-only": ("on-request", "readOnly", "user", "default"),
        "auto-review": ("on-request", "workspaceWrite", "auto_review", "default"),
    }


@pytest.mark.parametrize(
    ("given", "want"),
    [(None, "default"), ("", "default"), ("plan", "plan"), ("auto", "default"),
     ("acceptEdits", "default"), ("accept-edits", "default"), ("auto-review", "auto-review")],
)
def test_normalise_mode(given: str | None, want: str) -> None:
    assert normalise_mode(given) == want


@pytest.mark.parametrize("bad", ["bypassPermissions", "full-access", "danger-full-access", "never", "build"])
def test_normalise_mode_refuses_unknown(bad: str) -> None:
    with pytest.raises(ValueError, match="mode"):
        normalise_mode(bad)


def test_settings_params_and_match() -> None:
    params = settings_params("T", "default", "gpt-6-luna", "low")
    assert params == {
        "threadId": "T",
        "approvalPolicy": "on-request",
        "approvalsReviewer": "user",
        "sandboxPolicy": {"type": "workspaceWrite", "writableRoots": [], "networkAccess": False},
        "model": "gpt-6-luna",
        "effort": "low",
        "collaborationMode": {
            "mode": "default",
            "settings": {"model": "gpt-6-luna", "reasoning_effort": "low", "developer_instructions": None},
        },
    }
    live = next(m for m in _messages("subagent") if m["method"] == "thread/settings/updated")
    settings = live["params"]["threadSettings"]
    assert settings_match(settings, "default", "gpt-6.3-astra", "low")
    assert not settings_match(settings, "ask", "gpt-6.3-astra", "low")
    assert not settings_match(settings, "auto-review", "gpt-6.3-astra", "low")
    assert not settings_match(settings, "plan", "gpt-6.3-astra", "low")
    assert not settings_match(settings, "default", "gpt-6-luna", "low")
    assert not settings_match(settings, "default", "gpt-6.3-astra", "high")
    for change in ({"writableRoots": ["C:\\"]}, {"networkAccess": True}, {"type": "dangerFullAccess"}):
        wider = {**settings, "sandboxPolicy": {**settings["sandboxPolicy"], **change}}
        assert not settings_match(wider, "default", "gpt-6.3-astra", "low")
    assert not settings_match({}, "default", "gpt-6.3-astra", "low")


# ---- picker ----

MODELS = [
    {"model": "gpt-6.3-astra", "displayName": "GPT-6.3-Astra", "hidden": False, "isDefault": True,
     "defaultReasoningEffort": "low",
     "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "medium", "xhigh")]},
    {"model": "gpt-6-luna", "displayName": "GPT-6-Luna", "hidden": False, "isDefault": False,
     "defaultReasoningEffort": "medium",
     "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "medium")]},
    {"model": "secret", "displayName": "Secret", "hidden": True, "isDefault": False,
     "defaultReasoningEffort": "low", "supportedReasoningEfforts": []},
]


def test_picker_options() -> None:
    model, effort, mode = picker_options(MODELS, model="gpt-6-luna", effort="low", mode="ask")
    assert (model["name"], model["value"], model["midsession"]) == ("model", "gpt-6-luna", True)
    assert model["choices"] == [
        {"value": "gpt-6.3-astra", "label": "GPT-6.3-Astra"},
        {"value": "gpt-6-luna", "label": "GPT-6-Luna"},
    ]
    assert effort["value"] == "low"
    assert effort["choices"] == [{"value": "low", "label": "Low"}, {"value": "medium", "label": "Medium"}]
    assert effort["choices_by_model"]["gpt-6.3-astra"][-1] == {"value": "xhigh", "label": "Extra High"}
    assert (mode["name"], mode["value"]) == ("mode", "ask")
    assert [c["value"] for c in mode["choices"]] == list(MODES)


# ---- commands and diffs ----


@pytest.mark.parametrize(
    ("raw", "want"),
    [
        (f"{PS} -Command 'git status --short'", "git status --short"),
        (f"{PS} -Command \"Get-Content 'C:\\\\a b\\\\n.txt'\"", "Get-Content 'C:\\a b\\n.txt'"),
        (f"{PS} -Command 'line one\nline two'", "line one\nline two"),
        ("/bin/bash -lc 'git status'", "git status"),
        ("/usr/bin/zsh -lc ls", "ls"),
        ("/usr/bin/fish -lc 'line one\nline two'", "line one\nline two"),
        ("""/bin/bash -lc "echo 'a b' \\$HOME" """.strip(), "echo 'a b' $HOME"),
        ("""/bin/sh -lc 'it'"'"'s'""", "it's"),
        ("""/bin/bash -lc "it's "'$HOME `x` \\ "q"'""", """it's $HOME `x` \\ "q\""""),
    ],
)
def test_unwrap_command(raw: str, want: str) -> None:
    assert unwrap_command(raw) == want


@pytest.mark.parametrize(
    "raw",
    [
        f"{PS} -Command 'git status' ; Remove-Item x",
        f"{PS} -NoProfile -Command 'git status'",
        f"{PS} -Command 'unclosed",
        '"C:\\\\evil\\\\powershell.exe" -Command \'git status\'',
        f"{PS} -Command C:\\work\\run.ps1",  # not quoted: undoing it would eat the backslashes
        f"{PS} -Command 'git status' 'x'",
        f"{PS} -Command 'a'\\''b'",
        "git status",
        "",
        "/bin/bash -lc 'a' b",
        "/bin/bash -lc a b",
        "/bin/bash -lc 'a'; rm -rf x",
        "/bin/bash -lc 'a' # b",
        "./bash -lc 'ls'",
        "bash -lc 'ls'",
        "/tmp/bin/bash -lc 'ls'",
        "/bin/bash -c 'ls'",
        "/bin/bash --rcfile x -lc 'ls'",
        "/bin/bash -lc 'open",
        '/bin/bash -lc "echo $HOME"',  # a shell would fill that in
        "/bin/bash -lc ls;x",
        "/bin/bash -lc",
        "/bin/bash -lc ''",
        "/bin/bash  -lc 'two blanks'",
        "/bin/python3 -lc 'ls'",
    ],
)
def test_unwrap_command_leaves_anything_else_alone(raw: str) -> None:
    assert unwrap_command(raw) == raw


def test_file_diffs() -> None:
    changes = [
        {"path": "C:\\r\\a.txt", "kind": {"type": "update", "move_path": None},
         "diff": "@@ -2 +2,2 @@\n beta\r\n+gamma\r\n@@ -9,2 +10 @@\n-x\n y\n"},
        {"path": "C:\\r\\new.txt", "kind": {"type": "add"}, "diff": "one\ntwo\n"},
        {"path": "C:\\r\\old.txt", "kind": {"type": "delete"}, "diff": "gone\n"},
        {"path": "C:\\r\\from.txt", "kind": {"type": "update", "move_path": "C:\\r\\to.txt"},
         "diff": "@@ -1 +1 @@\n-a\n+b\n\nMoved to: C:\\r\\to.txt"},
        {"path": "C:\\r\\bin", "kind": {"type": "update", "move_path": None}, "diff": "odd text"},
    ]
    update, add, delete, move, odd = file_diffs(changes)
    assert update == {
        "path": "C:\\r\\a.txt",
        "hunks": [
            {"oldStart": 2, "oldLines": 1, "newStart": 2, "newLines": 2, "lines": [" beta", "+gamma"]},
            {"oldStart": 9, "oldLines": 2, "newStart": 10, "newLines": 1, "lines": ["-x", " y"]},
        ],
    }
    assert add == {"path": "C:\\r\\new.txt", "old_text": "", "new_text": "one\ntwo\n"}
    assert delete == {"path": "C:\\r\\old.txt", "old_text": "gone\n", "new_text": ""}
    assert move["path"] == "C:\\r\\to.txt"
    assert move["hunks"][0]["lines"] == ["-a", "+b"]
    assert odd == {"path": "C:\\r\\bin", "old_text": "", "new_text": "odd text"}


# ---- fixtures: one per scenario ----


def test_edit_turn() -> None:
    events, state = _replay("edit_turn")
    starts = _of(events, "tool_started")
    assert [(s.data["name"], s.data["shape"]) for s in starts] == [
        ("shell", "command"), ("edit", "edit"), ("shell", "command"),
    ]
    assert starts[2].data["input"]["command"] == "git status --short"
    assert starts[2].data["title"] == "git status --short"
    assert starts[1].data["input"]["file_path"] == "C:\\scratch\\repo\\notes.txt"
    ups = [u.data for u in _of(events, "tool_updated") if u.data["tool_id"] == starts[1].data["tool_id"]]
    assert [u["status"] for u in ups] == ["running", "done"]  # the diff shows as soon as it is proposed
    assert ups[0]["diff"]["hunks"][0]["lines"] == [" beta", "+gamma"]
    read = [u.data for u in _of(events, "tool_updated") if u.data["tool_id"] == starts[0].data["tool_id"]]
    assert read[-1]["status"] == "done" and "alpha" in read[-1]["output"]
    assert _text(events).startswith("Appended `gamma`")
    assert _text(events).count("BRIDGE-MARKER-7") == 1  # deltas and the full item are not both shown
    ctx = _of(events, "context")[-1].data
    assert ctx == {"used": 17163, "size": 258400}
    assert not _of(events, "error")
    assert not state.open_tools


def test_command_declined_and_allowed() -> None:
    events, _ = _replay("command_declined")
    req = _of(events, "request_opened")[0].data
    assert req["kind"] == "permission" and req["answer_by"] == "request"
    assert req["tool"]["command"] == "git push origin main"
    assert "powershell.exe" in req["tool"]["raw"]["command"]
    done = _of(events, "tool_updated")[-1].data
    assert (done["status"], done["output"]) == ("failed", "Declined.")

    events, _ = _replay("command_allowed")
    req = _of(events, "request_opened")[0].data
    assert req["reason"].startswith("The sandbox blocked")
    assert req["outside_sandbox"] is True
    assert [u.data["status"] for u in _of(events, "tool_updated")] == ["failed", "done"]


def test_patch_declined_names_the_file() -> None:
    events, _ = _replay("patch_declined")
    req = _of(events, "request_opened")[0].data
    assert req["tool"]["shape"] == "edit"
    assert req["tool"]["path"] == "C:/scratch\\probe-outside.txt" or req["tool"]["path"].endswith("probe-outside.txt")
    assert "reason" not in req
    assert _of(events, "tool_updated")[-1].data["output"] == "Declined."


def test_question() -> None:
    events, _ = _replay("question")
    req = _of(events, "request_opened")[0].data
    assert (req["kind"], req["answer_by"]) == ("question", "request")
    q = req["questions"][0]
    assert q["header"] == "Indentation" and q["multi"] is False
    assert [o["label"] for o in q["options"]] == ["Tabs", "Spaces"]
    params = next(m["params"] for m in _messages("question") if "id" in m)
    answer = {"answers": {q["question"]: "Tabs"}}
    assert request_reply("item/tool/requestUserInput", params, answer) == {
        "answers": {"indentation": {"answers": ["Tabs"]}}
    }


def test_async_question_is_a_card_without_the_repeated_text() -> None:
    events, _ = _replay("async_question")
    req = _of(events, "request_opened")
    assert len(req) == 1
    # Codex may sleep until it is answered, so the card must not wait for the turn to end.
    assert (req[0].data["kind"], req[0].data["answer_by"]) == ("question", "request")
    assert req[0].data["questions"] == [
        {"question": "Indentation", "options": [{"label": "Tabs"}, {"label": "Spaces"}], "multi": False}
    ]
    assert "- Tabs" not in _text(events)


def test_plan_is_a_message_card() -> None:
    events, _ = _replay("plan_mode")
    req = _of(events, "request_opened")
    assert len(req) == 1
    assert (req[0].data["kind"], req[0].data["answer_by"]) == ("plan", "message")
    assert req[0].data["plan"].startswith("Add a root `.editorconfig`")
    assert _text(events) == ""


def test_mcp_approval() -> None:
    events, _ = _replay("mcp_approval")
    req = _of(events, "request_opened")[0].data
    assert req["tool"]["name"] == "mcp__probe__stamp"
    assert req["tool"]["raw"] == {"word": "kiwi"}
    assert req["reason"] == 'Allow the probe MCP server to run tool "stamp"?'
    params = next(m["params"] for m in _messages("mcp_approval") if "id" in m)
    method = "mcpServer/elicitation/request"
    assert request_reply(method, params, {"allow": True}) == {"action": "accept", "content": {}}
    assert request_reply(method, params, {"allow": False}) == {"action": "decline"}
    start = _of(events, "tool_started")[0].data
    assert (start["name"], start["shape"]) == ("mcp__probe__stamp", "other")
    assert _of(events, "tool_updated")[-1].data["output"] == "stamped kiwi"


def test_other_elicitations_are_not_shown() -> None:
    state = CodexMapState(thread_id="main")
    form = {"threadId": "main", "mode": "form", "serverName": "s", "message": "Your name?",
            "requestedSchema": {"type": "object", "properties": {"name": {"type": "string"}}}}
    url = {"threadId": "main", "mode": "url", "serverName": "s", "message": "Sign in", "url": "https://x.invalid"}
    lookalike = {**form, "_meta": {"codex_approval_kind": "mcp_tool_call", "tool_name": "t"}}
    for params in (form, url, lookalike):
        got = request_event(
            "mcpServer/elicitation/request", params, state, request_id="r", turn_id="t", outside=False
        )
        assert got is None


def test_auto_review_shows_no_card() -> None:
    events, _ = _replay("auto_review")
    assert not _of(events, "request_opened")
    assert _of(events, "tool_updated")[-1].data["status"] == "done"


def test_auto_review_denial_shows_its_reason() -> None:
    state = CodexMapState(thread_id="main")
    item = {"type": "commandExecution", "id": "x1", "command": "git push", "status": "inProgress"}
    map_notification("item/started", {"threadId": "main", "item": item}, state, "t")
    map_notification(
        "item/autoApprovalReview/completed",
        {"threadId": "main", "targetItemId": "x1", "review": {"status": "denied", "rationale": "Not asked for."}},
        state, "t",
    )
    done = map_notification(
        "item/completed", {"threadId": "main", "item": {**item, "status": "declined"}}, state, "t"
    )
    assert done[0].data["status"] == "failed"
    assert done[0].data["output"] == "Declined by Codex's automatic reviewer: Not asked for."


def test_subagent_is_nested_under_its_tool() -> None:
    events, state = _replay("subagent")
    agent = next(e for e in _of(events, "tool_started") if e.data["name"] == "agent")
    assert agent.parent_id is None
    assert agent.data["title"] == "/root/probe_child"
    tid = agent.data["tool_id"]
    nested = [e for e in events if e.parent_id == tid]
    assert {"text", "tool_started", "tool_updated", "request_opened"} <= {e.kind for e in nested}
    assert [e.data["status"] for e in _of(events, "tool_updated") if e.data["tool_id"] == tid] == ["done"]
    assert _text([e for e in events if e.parent_id is None]).endswith("Refused.")
    # only the main thread's use fills the context meter
    main_usage = [m for m in _messages("subagent")
                  if m["method"] == "thread/tokenUsage/updated" and m["params"]["threadId"] == "main"]
    assert len(_of(events, "context")) == len(main_usage)
    assert not state.open_tools


def test_child_events_before_the_parent_names_it_are_still_nested() -> None:
    state = CodexMapState(thread_id="main")
    item = {"type": "agentMessage", "id": "m1", "text": "hello"}
    events = map_notification("item/completed", {"threadId": "kid", "item": item}, state, "t")
    assert [e.kind for e in events] == ["tool_started", "text"]
    assert events[1].parent_id == events[0].data["tool_id"]
    named = {"type": "subAgentActivity", "id": "c9", "kind": "started", "agentThreadId": "kid", "agentPath": "/root/k"}
    assert map_notification("item/started", {"threadId": "main", "item": named}, state, "t") == []


def test_review_text_appears_once() -> None:
    events, _ = _replay("review")
    assert _text(events) == (
        "The only change appends `gamma` to `notes.txt`; there are no apparent correctness issues."
    )


def test_compact() -> None:
    events, _ = _replay("compact")
    assert _of(events, "history_cleared")[0].data == {"how": "compact"}


def test_thinking() -> None:
    events, _ = _replay("thinking")
    assert not _of(events, "thinking")  # Codex sent an empty reasoning item: nothing to show
    state = CodexMapState(thread_id="main")
    base = {"threadId": "main", "itemId": "rs", "summaryIndex": 0}
    got = map_notification("item/reasoning/summaryTextDelta", {**base, "delta": "First"}, state, "t")
    got += map_notification("item/reasoning/summaryPartAdded", {**base, "summaryIndex": 1}, state, "t")
    got += map_notification("item/reasoning/summaryTextDelta", {**base, "delta": "Second"}, state, "t")
    got += map_notification(
        "item/completed",
        {"threadId": "main", "item": {"type": "reasoning", "id": "rs", "summary": ["First", "Second"]}}, state, "t",
    )
    assert _text(got, "thinking") == "First\n\nSecond"


def test_checklist_updates_in_place() -> None:
    state = CodexMapState(thread_id="main")
    p = {"threadId": "main", "turnId": "ct", "explanation": None}
    one = map_notification("turn/plan/updated", {**p, "plan": [
        {"step": "Read", "status": "completed"}, {"step": "Write", "status": "inProgress"},
        {"step": "Test", "status": "pending"}]}, state, "t")
    two = map_notification("turn/plan/updated", {**p, "plan": [
        {"step": "Read", "status": "completed"}, {"step": "Write", "status": "completed"}]}, state, "t")
    assert [e.kind for e in one + two] == ["tool_started", "tool_updated", "tool_updated"]
    assert one[1].data["output"] == "[x] Read\n[~] Write\n[ ] Test"
    assert (one[1].data["status"], two[0].data["status"]) == ("running", "done")
    assert one[0].data["tool_id"] == two[0].data["tool_id"]


def test_other_items_are_generic_tools() -> None:
    state = CodexMapState(thread_id="main")

    def item(**kw: Any) -> list[Event]:
        got = map_notification("item/started", {"threadId": "main", "item": kw}, state, "t")
        return got + map_notification("item/completed", {"threadId": "main", "item": kw}, state, "t")

    blank = {"threadId": "main", "item": {"type": "webSearch", "id": "w", "query": "", "action": None}}
    assert map_notification("item/started", blank, state, "t") == []  # its query is only known at the end
    web = item(type="webSearch", id="w", query="bridge", action={"type": "openPage", "url": "https://x.invalid"})
    assert (web[0].data["name"], web[0].data["title"]) == ("web_search", "https://x.invalid")
    img = item(type="imageView", id="i", path="C:\\r\\a.png")
    assert (img[0].data["shape"], img[0].data["input"]) == ("read", {"file_path": "C:\\r\\a.png"})
    gen = item(type="imageGeneration", id="g", result="QUJD" * 1000, status="completed")
    assert "QUJDQUJD" not in json.dumps([e.data for e in gen])  # never the image bytes
    map_notification("item/started", {"threadId": "main", "item": {"type": "imageGeneration", "id": "g2"}}, state, "t")
    done = {"type": "imageGeneration", "id": "g2", "savedPath": "C:\\r\\cat.png", "status": "completed"}
    saved = map_notification("item/completed", {"threadId": "main", "item": done}, state, "t")
    assert saved[0].data["output"] == "Saved to C:\\r\\cat.png"
    failed = item(type="mcpToolCall", id="m", server="s", tool="t", status="failed", arguments={},
                  error={"message": "boom"})
    assert (failed[-1].data["status"], failed[-1].data["output"]) == ("failed", "boom")
    assert all(e.kind != "error" for e in web + img + gen + failed)


def test_unknown_messages_show_one_card_each() -> None:
    state = CodexMapState(thread_id="main")
    first = map_notification("thread/sparkle", {"threadId": "main"}, state, "t")
    assert [e.kind for e in first] == ["error"] and "thread/sparkle" in first[0].data["message"]
    assert map_notification("thread/sparkle", {"threadId": "main"}, state, "t") == []
    odd = {"threadId": "main", "item": {"type": "hologram", "id": "h"}}
    assert [e.kind for e in map_notification("item/started", odd, state, "t")] == ["error"]
    assert map_notification("item/completed", odd, state, "t") == []


def test_every_known_notification_is_mapped_or_ignored() -> None:
    known = set((FIXTURES / "notifications-0.179.0.txt").read_text(encoding="utf-8").split())
    assert len(known) == 88
    assert known == MAPPED_NOTIFICATIONS | IGNORED_NOTIFICATIONS
    assert not MAPPED_NOTIFICATIONS & IGNORED_NOTIFICATIONS


def test_reroute_is_shown() -> None:
    state = CodexMapState(thread_id="main")
    got = map_notification(
        "model/rerouted", {"threadId": "main", "fromModel": "a", "toModel": "b", "reason": "r"}, state, "t"
    )
    assert got[0].kind == "error" and "from a to b" in got[0].data["message"]


# ---- requests and replies ----


def test_permissions_request_grants_exactly_what_was_asked_for_one_turn() -> None:
    method = "item/permissions/requestApproval"
    asked = {"fileSystem": {"write": ["C:\\x"], "read": None}, "network": None}
    params = {"threadId": "main", "itemId": "i", "cwd": "C:\\r", "permissions": asked, "reason": "to build"}
    state = CodexMapState(thread_id="main")
    ev = request_event(method, params, state, request_id="r", turn_id="t", outside=True)
    assert ev is not None and ev.data["reason"] == "to build"
    assert ev.data["tool"]["raw"] == {"fileSystem": {"write": ["C:\\x"], "read": None}}
    assert request_reply(method, params, {"allow": True}) == {
        "permissions": {"fileSystem": {"write": ["C:\\x"], "read": None}}, "scope": "turn"
    }
    assert request_reply(method, params, {"allow": False}) == {"permissions": {}, "scope": "turn"}


def test_stdin_and_network_requests_say_what_they_are() -> None:
    method = "item/commandExecution/requestApproval"
    state = CodexMapState(thread_id="main")
    net = {"threadId": "main", "itemId": "i", "command": None,
           "networkApprovalContext": {"host": "x.invalid", "protocol": "https"}}
    ev = request_event(method, net, state, request_id="r", turn_id="t", outside=True)
    assert ev is not None and "x.invalid" in ev.data["reason"]
    stdin = {"threadId": "main", "itemId": "i", "kind": "writeStdin", "command": "y"}
    ev = request_event(method, stdin, state, request_id="r", turn_id="t", outside=True)
    assert ev is not None and "running command" in ev.data["reason"]


def test_a_card_never_hides_where_or_with_what_a_command_runs() -> None:
    """GPT's O4: two requests that differ only in folder or extra access must not look the same."""
    method = "item/commandExecution/requestApproval"
    here, the_same = ("C:\\r", "c:\\R") if os.name == "nt" else ("/home/op/r", "/home/op/./r/")
    other = "C:\\other" if os.name == "nt" else "/home/op/R"  # another folder there
    state = CodexMapState(thread_id="main", folder=here)

    def reason(**extra: Any) -> str:
        params = {"threadId": "main", "itemId": "i", "command": "x", "cwd": the_same, "reason": "Why", **extra}
        ev = request_event(method, params, state, request_id="r", turn_id="t", outside=True)
        assert ev is not None
        return ev.data["reason"]

    assert reason() == "Why"
    assert reason(cwd=other) == f"Why\nRuns in {other}"
    asked = {"fileSystem": {"write": ["C:\\Windows"], "read": None}, "network": {"enabled": True}}
    got = reason(additionalPermissions=asked)
    assert "Extra access:" in got and "C:\\\\Windows" in got and "network" in got
    host = reason(networkApprovalContext={"host": "x.invalid", "protocol": "https"})
    assert host == "Why\nNetwork access to x.invalid (https)"


def test_a_file_change_that_asks_for_a_whole_folder_for_the_session_is_not_offered() -> None:
    params = {"threadId": "main", "itemId": "i", "grantRoot": "C:\\"}
    state = CodexMapState(thread_id="main")
    ev = request_event("item/fileChange/requestApproval", params, state, request_id="r", turn_id="t", outside=True)
    assert ev is None


REQUESTS = {
    "item/commandExecution/requestApproval": {},
    "item/fileChange/requestApproval": {},
    "item/permissions/requestApproval": {"permissions": {"network": {"enabled": True}}},
    "item/tool/requestUserInput": {"questions": [{"id": "q", "question": "Q?"}]},
    "mcpServer/elicitation/request": {},
}


def test_replies_never_hold_a_standing_permission() -> None:
    answers = [{"allow": True}, {"allow": False}, {"answers": {"Q?": "acceptForSession"}}, {}]
    for method, params in REQUESTS.items():
        replies = [request_reply(method, params, a) for a in answers[:2]] + [refuse_reply(method)]
        text = json.dumps(replies)
        for bad in ("ForSession", "Amendment", "persist", "always", '"session"'):
            assert bad not in text, (method, text)
    assert request_reply("item/commandExecution/requestApproval", {}, {"allow": True}) == {"decision": "accept"}
    assert request_reply("item/fileChange/requestApproval", {}, {"allow": False}) == {"decision": "decline"}
    assert refuse_reply("item/tool/call") is None
    with pytest.raises(ValueError):
        request_reply("item/tool/call", {}, {"allow": True})


# ---- input and commands ----


def test_blocks_to_input() -> None:
    skills = {"pdf:pdf": "C:\\skills\\pdf\\SKILL.md"}
    blocks = [{"type": "text", "text": "look"}, {"type": "file", "path": "C:\\a b.txt"},
              {"type": "image", "media_type": "image/png", "data": "QUJD"}]
    assert blocks_to_input(blocks, skills) == [
        {"type": "text", "text": "look\nAttached file: C:\\a b.txt"},
        {"type": "image", "url": "data:image/png;base64,QUJD"},
    ]
    assert blocks_to_input([{"type": "text", "text": "/pdf:pdf read this"}], skills) == [
        {"type": "text", "text": "$pdf:pdf read this"},
        {"type": "skill", "name": "pdf:pdf", "path": "C:\\skills\\pdf\\SKILL.md"},
    ]
    assert blocks_to_input([{"type": "text", "text": "/tmp is full"}], skills) == [
        {"type": "text", "text": "/tmp is full"}
    ]


def test_skill_commands() -> None:
    skills = [{"name": "pdf:pdf", "description": "PDFs", "path": "p", "enabled": True},
              {"name": "off", "description": "", "path": "p", "enabled": False}]
    got = skill_commands(skills)
    assert [c["name"] for c in got] == ["compact", "review", "pdf:pdf"]
    assert got[2]["description"] == "PDFs"


# ---- blueprint tool limits ----

SERVERS = ["playwright", "searx"]


def test_tool_limits_for_the_built_in_reviewers() -> None:
    for tools in (["Read", "Grep", "Glob", "Bash"], ["Read", "Grep", "Glob", "Bash", "AskUserQuestion"]):
        limits = tool_limits(tools, SERVERS)
        assert limits.read_only and not limits.skills
        assert limits.config == {
            "web_search": "disabled",
            "agents.enabled": False,
            "features.multi_agent": False,
            "features.multi_agent_v2": False,
            "features.plugins": False,
            "features.apps": False,
            "features.image_generation": False,
            "mcp_servers.playwright.enabled": False,
            "mcp_servers.searx.enabled": False,
        }


def test_tool_limits_full_list_keeps_what_it_names() -> None:
    tools = ["Read", "Bash", "Edit", "Write", "MultiEdit", "NotebookEdit", "WebSearch", "WebFetch",
             "Task", "Skill", "TodoWrite", "LS", "mcp__searx__*"]
    limits = tool_limits(tools, SERVERS)
    assert not limits.read_only and limits.skills
    # Skill means the operator's own skills. Plugins and apps bring tools of their own, so they stay off.
    assert limits.config == {
        "features.plugins": False, "features.apps": False, "features.image_generation": False,
        "mcp_servers.playwright.enabled": False,
    }
    assert "mcp_servers.searx.enabled" not in tool_limits(["Read", "Bash", "mcp__searx"], SERVERS).config


@pytest.mark.parametrize(
    ("tools", "names"),
    [
        (["Read", "Grep"], "Bash"),
        (["Bash"], "Read"),
        ([], "Bash"),
        (["Read", "Bash", "Edit"], "Write"),
        (["Read", "Bash", "WebSearch"], "WebFetch"),
        (["Read", "Bash", "mcp__searx__search"], "mcp__searx__search"),
        (["Read", "Bash", "mcp__nothere"], "mcp__nothere"),
        (["Read", "Bash", "Teleport"], "Teleport"),
    ],
)
def test_tool_limits_refuses_what_codex_cannot_enforce(tools: list[str], names: str) -> None:
    with pytest.raises(ValueError, match=names.replace("*", r"\*")):
        tool_limits(tools, SERVERS)


@pytest.mark.parametrize(
    ("more", "plain"),
    [
        ({}, True),
        ({"kind": "command", "environmentId": "local", "reason": "May I?"}, True),
        ({"cwd": "/w/"}, True),
        ({"cwd": "/"}, False),
        ({"cwd": None}, False),
        ({"command": None}, False),
        ({"kind": "writeStdin"}, False),
        ({"environmentId": "elsewhere"}, False),
        ({"networkApprovalContext": {"host": "x", "protocol": "https"}}, False),
        ({"additionalPermissions": {"network": {"enabled": True}}}, False),
    ],
)
def test_a_plain_command_is_one_in_the_folder_and_nothing_more(more: dict[str, Any], plain: bool) -> None:
    params = {"command": "git add -A", "cwd": "/w", **more}
    assert is_plain_command("item/commandExecution/requestApproval", params, "/w") is plain
    assert is_plain_command("item/permissions/requestApproval", params, "/w") is False
