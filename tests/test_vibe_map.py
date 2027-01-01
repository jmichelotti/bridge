"""Mapping Vibe's messages to Bridge events, on captures from vibe 3.1.0 (ON-037)."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from bridge.adapters.vibe_map import (
    service_error,
    IGNORED_NOTIFICATIONS,
    MAPPED_NOTIFICATIONS,
    VibeMapState,
    apply_patch,
    callback_event,
    callback_output,
    close_open_tools,
    finish_checklists,
    finish_child,
    helper_may,
    is_plain_command,
    map_notification,
    refuse_output,
)
from bridge.events import KINDS, Event

FIXTURES = Path(__file__).parent / "fixtures" / "vibe"
ROOT = "root-1"


def load(name: str) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (FIXTURES / name).read_text(encoding="utf-8").splitlines()]


def replay(name: str, state: VibeMapState | None = None) -> tuple[list[Event], VibeMapState]:
    messages = load(name)
    if state is None:
        state = VibeMapState(session_id=messages[0]["params"]["sessionId"], folder="C:\\work\\repo")
    events: list[Event] = []
    for m in messages:
        if "id" not in m:
            events += map_notification(m["method"], m["params"], state, "t1")
    assert all(e.kind in KINDS for e in events)
    return events, state


def of(events: list[Event], kind: str) -> list[dict[str, Any]]:
    return [e.data for e in events if e.kind == kind]


def tools(events: list[Event]) -> list[tuple[str, str]]:
    return [(d["name"], d["title"]) for d in of(events, "tool_started")]


def new_state() -> VibeMapState:
    return VibeMapState(session_id=ROOT, folder="C:\\work\\repo")


def added(entry: dict[str, Any], state: VibeMapState, session: str = ROOT) -> list[Event]:
    full = {"id": "e1", "generationStatus": "in_progress", "relatedEntryId": None, **entry}
    return map_notification("history/entryAdded", {"sessionId": session, "turnId": "v1", "entry": full}, state, "t1")


def updated(entry_id: str, state: VibeMapState, *ops: tuple[str, str, Any]) -> list[Event]:
    patch = [{"op": op, "path": path, "value": value} for op, path, value in ops]
    return map_notification("history/entryUpdated", {"sessionId": ROOT, "entryId": entry_id, "patch": patch}, state, "t1")


def effect(kind: str, data: Any, name: str = "x.tool", **detail: Any) -> dict[str, Any]:
    display = {"summary": "Summary", "message": "message", "verb": "Doing"}
    return {
        "type": "effect", "title": name, "state": {"status": "running", "outputText": ""},
        "detail": {"toolName": name, "kind": kind, "input": data, "display": display, **detail},
    }


# ---- patches ----


def test_patches_do_what_json_patch_says_plus_append() -> None:
    doc = {"a": {"b/c": [1, 2]}, "t": "ab", "n": None}
    apply_patch(
        doc,
        [
            {"op": "append", "path": "/t", "value": "cd"},
            {"op": "add", "path": "/a/b~1c/-", "value": 3},
            {"op": "add", "path": "/a/b~1c/0", "value": 0},
            {"op": "replace", "path": "/n", "value": {"x": "~"}},
            {"op": "remove", "path": "/a/b~1c/1", "value": None},
            {"op": "append", "path": "/a/new", "value": "x"},
        ],
    )
    assert doc == {"a": {"b/c": [0, 2, 3], "new": "x"}, "t": "abcd", "n": {"x": "~"}}


def test_a_refusal_of_the_service_is_a_sentence_not_json() -> None:
    # As Mistral refused GLM-5.3 at "medium" on 2026-12-23, although Vibe lists that effort.
    body = {"object": "error", "message": "reasoning_effort 'medium' is not supported for this model; supported values: ['high', 'low', 'max']", "code": "3051"}
    raw = f"API error occurred: Status 400. Body: {json.dumps(body)}"
    assert service_error(raw) == "The service refused (status 400): reasoning_effort 'medium' is not supported for this model; supported values: ['high', 'low', 'max']"
    for other in ("Allowance used up", "API error occurred: Status 500. Body: {broken", 'API error occurred: Status 500. Body: {"code": 1}'):
        assert service_error(other) == other


def test_a_patch_that_does_not_fit_is_skipped_not_fatal() -> None:
    doc = {"a": 1}
    apply_patch(doc, [{"op": "replace", "path": "/x/y", "value": 1}, {"op": "remove", "path": "/zz"}, {"op": "add", "path": "/b", "value": 2}])
    assert doc == {"a": 1, "b": 2}


# ---- text ----


def test_edit_turn_from_the_capture() -> None:
    events, _ = replay("edit.jsonl")
    thinking = [d for d in of(events, "thinking")]
    assert "".join(d["text"] for d in thinking) == "Need path. Repo dir. Read? It's append; edit requires reading first. Let me just read file."
    assert len({d["message_id"] for d in thinking}) == 1 and len(thinking) > 1
    assert [d["text"] for d in of(events, "text")] == ["ok"]
    assert tools(events) == [("read", "notes.txt"), ("edit", "notes.txt"), ("edit", "notes.txt")]
    read, wrong, right = of(events, "tool_started")
    assert (read["shape"], read["input"]) == ("read", {"file_path": "C:\\work\\repo\\notes.txt"})
    updates = {}
    for d in of(events, "tool_updated"):
        updates.setdefault(d["tool_id"], []).append(d)
    # the diff is there before the approval card, while the tool still runs
    assert updates[right["tool_id"]][0]["status"] == "running" and "diff" in updates[right["tool_id"]][0]
    assert updates[wrong["tool_id"]][-1]["status"] == "failed"
    assert "old_string not found" in updates[wrong["tool_id"]][-1]["output"]
    done = updates[right["tool_id"]][-1]
    assert done["status"] == "done"
    assert done["diff"]["hunks"] == [
        {"oldStart": 1, "oldLines": 1, "newStart": 1, "newLines": 2, "lines": ["-hello", "+hello", "+probe"]}
    ]
    assert of(events, "context")[-1] == {"used": 9898, "size": 256000}
    assert not of(events, "error") and not of(events, "request_opened")


def test_text_added_whole_and_patched_later_is_shown_once() -> None:
    state = new_state()
    events = added({"type": "message", "role": "assistant", "content": [{"type": "text", "text": "Hel"}]}, state)
    events += updated("e1", state, ("append", "/content/0/text", "lo"))
    events += updated("e1", state, ("add", "/content/-", {"type": "text", "text": "Second"}))
    events += updated("e1", state, ("replace", "/generationStatus", "completed"))
    assert "".join(d["text"] for d in of(events, "text")) == "Hello\n\nSecond"
    assert {d["message_id"] for d in of(events, "text")} == {"e1"}


def test_text_that_is_rewritten_starts_a_new_message() -> None:
    state = new_state()
    added({"type": "message", "role": "assistant", "content": [{"type": "text", "text": "Draft"}]}, state)
    events = updated("e1", state, ("replace", "/content/0/text", "Final"))
    assert of(events, "text") == [{"text": "Final", "message_id": "e1:2"}]


def test_only_the_assistants_messages_are_text() -> None:
    for role in ("user", "system"):
        assert added({"type": "message", "role": role, "content": [{"type": "text", "text": "x"}]}, new_state()) == []


# ---- tools ----


def test_shell_success_failure_and_cancel() -> None:
    state = new_state()
    events = added(effect("shell", {"command": "npm test\n# more"}, "file_system.bash"), state)
    start = of(events, "tool_started")[0]
    assert (start["name"], start["title"], start["shape"], start["input"]) == ("shell", "npm test", "command", {"command": "npm test\n# more"})
    events = updated("e1", state, ("add", "/state/output", {"stdout": "a\n", "stderr": "b", "output": "", "truncated": False}), ("replace", "/state/status", "completed"))
    assert of(events, "tool_updated") == [{"tool_id": "e1", "status": "done", "output": "a\nb"}]

    denied, _ = replay("shell_denied.jsonl")
    last = of(denied, "tool_updated")[-1]
    assert last["status"] == "failed" and "denied" in last["output"]
    card, _ = replay("interrupt_card.jsonl")
    assert of(card, "tool_updated")[-1]["status"] == "failed"
    assert "interrupt" in of(card, "tool_updated")[-1]["output"]


def test_failed_shell_shows_its_output_and_the_error() -> None:
    state = new_state()
    added(effect("shell", {"command": "x"}), state)
    events = updated(
        "e1", state, ("append", "/state/outputText", "line\n"), ("add", "/state/error", {"message": "Exit code 2"}), ("replace", "/state/status", "failed")
    )
    assert of(events, "tool_updated")[-1] == {"tool_id": "e1", "status": "failed", "output": "line\nExit code 2"}


def test_shell_output_streams_while_it_runs() -> None:
    state = new_state()
    added(effect("shell", {"command": "x"}), state)
    events = updated("e1", state, ("append", "/state/outputText", "one\n"))
    assert of(events, "tool_updated") == [{"tool_id": "e1", "status": "running", "output": "one\n"}]
    assert updated("e1", state, ("replace", "/updatedAt", 5)) == []  # nothing new to show


def test_new_file_and_overwritten_file() -> None:
    events, _ = replay("write.jsonl")
    assert tools(events)[0] == ("write", "made.txt")
    updates = of(events, "tool_updated")
    assert updates[0]["status"] == "running" and updates[0]["diff"] == {"path": "C:\\work\\repo\\made.txt", "old_text": "", "new_text": "x"}
    assert updates[-1]["status"] == "done"

    state = new_state()
    added(effect("file_write", {"filePath": "C:\\a.txt", "content": "new"}), state)
    out = {"filePath": "C:\\a.txt", "content": "new", "fileExisted": True, "previousContent": "old"}
    events = updated("e1", state, ("add", "/state/output", out), ("replace", "/state/status", "completed"))
    assert of(events, "tool_updated")[-1]["diff"] == {"path": "C:\\a.txt", "old_text": "old", "new_text": "new"}


def test_several_edits_to_one_file_show_every_change_before_approval() -> None:
    changes = [{"oldString": "a", "newString": "b"}, {"oldString": "c\nd", "newString": ""}]
    events = added(effect("file_edit", {"filePath": "C:\\a.py", "changes": changes}), new_state())
    lines = [line for h in of(events, "tool_updated")[0]["diff"]["hunks"] for line in h["lines"]]
    assert lines == ["-a", "+b", "-c", "-d"]


def test_input_that_arrives_later_still_reaches_the_tool() -> None:
    state = new_state()
    assert added(effect("shell", None), state) == []  # nothing to show yet
    events = updated("e1", state, ("replace", "/detail/input", {"command": "ls"}))
    assert of(events, "tool_started")[0]["input"] == {"command": "ls"}
    events = added({**effect("shell", None), "id": "e2"}, state) + updated("e2", state, ("replace", "/state/status", "failed"))
    assert [e.kind for e in events] == ["tool_started", "tool_updated"]


@pytest.mark.parametrize(
    ("kind", "data", "name", "title"),
    [
        ("file_search", {"pattern": "foo", "path": "."}, "grep", "foo"),
        ("web_search", {"query": "mistral"}, "web_search", "mistral"),
        ("web_fetch", {"url": "https://x.y"}, "web_fetch", "https://x.y"),
        ("skill", {"name": "pine"}, "skill", "pine"),
        ("tool", {"a": 1}, "mcp_files.peek", "mcp_files.peek"),
        ("something_new", {"a": 1}, "x.tool", "x.tool"),
    ],
)
def test_other_kinds_are_plain_tools(kind: str, data: Any, name: str, title: str) -> None:
    tool_name = name if "." in name else "x.tool"
    start = of(added(effect(kind, data, tool_name), new_state()), "tool_started")[0]
    assert (start["name"], start["title"], start["shape"]) == (name, title, "other")


def test_housekeeping_tools_are_not_shown() -> None:
    for name in ("self.wait", "self.sleep", "search_tool_functions"):
        assert added(effect("tool", {}, name), new_state()) == []
    events, _ = replay("question.jsonl")
    assert not of(events, "tool_started")  # the question card shows it


def test_a_skills_text_is_not_dumped_into_the_chat() -> None:
    events, _ = replay("skill.jsonl")
    assert "output" not in of(events, "tool_updated")[-1]


def test_checklist_is_one_tool_updated_in_place() -> None:
    state = new_state()
    todos = [{"id": "a", "content": "First", "status": "completed"}, {"id": "b", "content": "Second", "status": "in_progress"},
             {"id": "c", "content": "Third", "status": "pending"}, {"id": "d", "content": "Fourth", "status": "cancelled"}]
    events = added(effect("todo", {"action": "write", "todos": todos}, "vibe.todo"), state)
    events += updated("e1", state, ("add", "/state/output", {"todos": todos}), ("replace", "/state/status", "completed"))
    again = [{**t, "status": "completed"} for t in todos]
    events += added({**effect("todo", {"action": "write", "todos": again}, "vibe.todo"), "id": "e2"}, state)
    assert tools(events) == [("checklist", "Checklist")]
    assert of(events, "tool_updated")[0]["output"] == "[x] First\n[~] Second\n[ ] Third\n[-] Fourth"
    assert of(events, "tool_updated")[-1]["status"] == "done"
    assert added({**effect("todo", {"action": "read"}, "vibe.todo"), "id": "e3"}, state) == []

    state = new_state()
    added(effect("todo", {"action": "write", "todos": todos}, "vibe.todo"), state)
    assert [d["status"] for d in of(finish_checklists(state, "t1"), "tool_updated")] == ["done"]


# ---- subagents ----


def test_an_agent_tool_runs_until_its_child_has_finished() -> None:
    messages = load("subagent.jsonl")
    state = VibeMapState(session_id=messages[0]["params"]["sessionId"], folder="C:\\work\\repo")
    events: list[Event] = []
    finished_at = None
    for m in messages:
        if m["method"] == "callback/call":
            card = callback_event(m["params"]["callback"], state, request_id="r1", turn_id="t1")
            assert card is not None and card.parent_id == of(events, "tool_started")[0]["tool_id"]
            continue
        new = map_notification(m["method"], m["params"], state, "t1")
        if any(d["status"] != "running" for d in of(new, "tool_updated")) and finished_at is None:
            finished_at = m
        events += new
    assert tools(events)[0] == ("agent", "writer")
    assert finished_at is not None and finished_at["method"] == "session/childSessionUpdated"
    assert finished_at["params"]["childSession"]["status"] == {"type": "idle"}


def test_a_failed_spawn_ends_its_tool_at_once() -> None:
    state = new_state()
    added(effect("subagent", {"task": "x", "agent": "generic"}, "agents.spawn", childSessionId=None, agentName="w"), state)
    events = updated("e1", state, ("add", "/state/error", {"message": "Too many"}), ("replace", "/state/status", "failed"))
    assert of(events, "tool_updated") == [{"tool_id": "e1", "status": "failed", "output": "Too many"}]


def test_a_child_nobody_announced_gets_a_tool_of_its_own() -> None:
    state = new_state()
    callback = {"callbackId": "c", "sessionId": "child-9", "detail": {"kind": "approval", "effect": effect("shell", {"command": "ls"})["detail"]}}
    assert state.agent_for("child-9") is None
    started = state.adopt_child("child-9", "t1")
    assert tools(started) == [("agent", "subagent")]
    card = callback_event(callback, state, request_id="r", turn_id="t1")
    assert card is not None and card.parent_id == state.agent_for("child-9")
    assert [d["status"] for d in of(finish_child(state, "child-9", False, "t1"), "tool_updated")] == ["failed"]
    assert finish_child(state, "child-9", True, "t1") == []


# ---- the rest ----


def test_compaction_divider_only_for_automatic_ones() -> None:
    events, _ = replay("compacted_and_todo.jsonl")
    assert not of(events, "history_cleared")  # /compact reports its own
    entry = {"type": "checkpoint", "kind": "compaction", "message": "x", "details": {"trigger": "automatic"}}
    state = new_state()
    assert added(entry, state) == []
    events = updated("e1", state, ("replace", "/generationStatus", "completed"))
    assert of(events, "history_cleared") == [{"how": "compact"}]
    assert updated("e1", state, ("replace", "/updatedAt", 3)) == []
    assert state.compacted


def test_error_notices_are_shown_and_others_are_not() -> None:
    entry = {"type": "notice", "level": "error", "message": "Hook failed", "detail": {"kind": "hook_completed"}}
    assert of(added(entry, new_state()), "error")[0]["message"] == "Hook failed"
    assert added({**entry, "level": "info"}, new_state()) == []


@pytest.mark.parametrize(
    ("data", "said"),
    [({"replaceAll": True}, True), ({"replaceAll": False}, False), ({}, False), ({"changes": [{"oldString": "a", "newString": "b", "replaceAll": True}]}, True)],
)
def test_an_edit_of_every_match_says_so_on_the_card(data: dict[str, Any], said: bool) -> None:
    detail = {"kind": "approval", "effect": {"toolName": "edit", "kind": "file_edit", "input": {"filePath": "a.py", "oldString": "a", "newString": "b", **data}}}
    card = callback_event({"callbackId": "c", "detail": detail}, VibeMapState("s"), request_id="r", turn_id="t")
    assert card is not None and ("every match" in card.data.get("reason", "")) is said


def test_a_tool_with_a_changes_argument_of_its_own_still_gets_a_card() -> None:
    for changes in (3, "x", {"a": 1}, [1]):
        detail = {"kind": "approval", "effect": {"toolName": "files_x", "kind": "tool", "input": {"changes": changes, "replaceAll": True}}}
        card = callback_event({"callbackId": "c", "detail": detail}, VibeMapState("s"), request_id="r", turn_id="t")
        assert card is not None and "every match" not in card.data["reason"]


def test_every_notification_of_3_1_0_is_known() -> None:
    known = {
        "session/snapshot", "session/compacted", "session/contextCleared", "session/updated", "history/entryAdded", "history/entryUpdated",
        "turn/started", "turn/completed", "turn/queueUpdated", "session/statsUpdated", "session/childSessionUpdated", "artifacts/created",
        "artifacts/updated", "runtime/updated", "turn/retrying", "warning", "error", "mcp_catalog/authRequired", "connector_catalog/authRequired",
    }
    assert known <= MAPPED_NOTIFICATIONS | IGNORED_NOTIFICATIONS
    assert not MAPPED_NOTIFICATIONS & IGNORED_NOTIFICATIONS


def test_unknown_things_show_one_card_each() -> None:
    state = new_state()
    first = map_notification("session/newThing", {"a": 1}, state, "t1")
    assert "session/newThing" in of(first, "error")[0]["message"]
    assert map_notification("session/newThing", {"a": 2}, state, "t1") == []
    assert len(of(added({"type": "hologram"}, state), "error")) == 1
    assert added({"type": "hologram", "id": "e2"}, state) == []


def test_malformed_messages_do_not_raise() -> None:
    state = new_state()
    for params in ({}, {"entry": None}, {"entry": {"id": "x"}}, {"entry": {"id": "y", "type": "effect"}}, {"entry": {"id": "z", "type": "effect", "detail": {"kind": "shell"}}}):
        map_notification("history/entryAdded", params, state, None)
    map_notification("history/entryUpdated", {"entryId": "nope", "patch": [{}]}, state, None)
    map_notification("history/entryUpdated", {"entryId": "z", "patch": None}, state, None)
    map_notification("session/statsUpdated", {}, state, None)
    map_notification("session/childSessionUpdated", {}, state, None)


def test_open_tools_close_as_failed() -> None:
    state = new_state()
    added(effect("shell", {"command": "x"}), state)
    assert of(close_open_tools(state, "t1"), "tool_updated") == [{"tool_id": "e1", "status": "failed"}]
    assert close_open_tools(state, "t1") == []


# ---- requests ----


def approval(kind: str, data: Any, name: str = "x.tool", **detail: Any) -> dict[str, Any]:
    return {
        "callbackId": "c1", "sessionId": ROOT, "relatedEntryId": "e1",
        "detail": {"kind": "approval", "effect": effect(kind, data, name)["detail"], "requiredPermissions": [], "reason": None, **detail},
    }


def test_command_card() -> None:
    message = next(m for m in load("interrupt_card.jsonl") if m["method"] == "callback/call")
    state = VibeMapState(session_id=message["params"]["callback"]["sessionId"], folder="C:\\work\\repo")
    card = callback_event(message["params"]["callback"], state, request_id="r1", turn_id="t1")
    assert card is not None and (card.kind, card.turn_id, card.parent_id) == ("request_opened", "t1", None)
    assert card.data["kind"] == "permission" and card.data["answer_by"] == "request" and card.data["outside_sandbox"] is False
    assert card.data["tool"]["shape"] == "command" and "git commit --allow-empty" in card.data["tool"]["command"]


def test_a_card_says_what_an_allow_would_mean() -> None:
    outside = {"scope": "outside_directory", "invocationPattern": "C:\\secret\\a.txt", "sessionPattern": "x", "label": "outside"}
    card = callback_event(
        approval("shell", {"command": "cat ../a.txt"}, requiredPermissions=[outside], reason="Risky"), new_state(), request_id="r", turn_id="t"
    )
    assert card is not None and card.data["reason"] == "Risky\nOutside the folder: C:\\secret\\a.txt"
    card = callback_event(approval("file_edit", {"filePath": "C:\\work\\repo\\a.py", "oldString": "a", "newString": "b"}), new_state(), request_id="r", turn_id="t")
    assert card is not None and card.data["tool"] == {"name": "edit", "shape": "edit", "path": "C:\\work\\repo\\a.py", "raw": {"file_path": "C:\\work\\repo\\a.py"}}
    card = callback_event(approval("web_fetch", {"url": "https://x.y"}), new_state(), request_id="r", turn_id="t")
    assert card is not None and card.data["tool"]["raw"] == {"url": "https://x.y"} and card.data["tool"]["shape"] == "other"
    card = callback_event(approval("tool", {"path": "/x"}, "mcp_files.wipe"), new_state(), request_id="r", turn_id="t")
    assert card is not None and card.data["tool"]["name"] == "mcp_files.wipe" and card.data["tool"]["raw"] == {"path": "/x"}
    assert card.data["reason"] == "mcp_files.wipe"  # the arguments alone would not say which tool


def test_a_write_card_shows_when_the_input_is_missing() -> None:
    card = callback_event(approval("file_write", None, "file_system.write_file"), new_state(), request_id="r", turn_id="t")
    assert card is not None and card.data["tool"]["name"] == "write"


def test_question_card_and_answers() -> None:
    message = next(m for m in load("question.jsonl") if m["method"] == "callback/call")
    callback = message["params"]["callback"]
    card = callback_event(callback, new_state(), request_id="r1", turn_id="t1")
    assert card is not None and card.data["kind"] == "question"
    assert card.data["questions"] == [
        {"question": "Which colour do you want, red or blue?", "header": "Colour", "options": [{"label": "Red"}, {"label": "Blue"}], "multi": False}
    ]
    out = callback_output(callback, {"answers": {"Which colour do you want, red or blue?": "purple"}})
    assert out == {"type": "user_input", "result": {"cancelled": False, "answers": [
        {"question": "Which colour do you want, red or blue?", "answer": "purple", "isOther": True}]}}
    out = callback_output(callback, {"answers": {"Which colour do you want, red or blue?": "Red"}})
    assert out["result"]["answers"][0]["isOther"] is False
    assert callback_output(callback, {"answers": {}})["result"] == {"answers": [], "cancelled": True}


def test_several_answers_to_one_question() -> None:
    callback = copy.deepcopy(next(m for m in load("question.jsonl") if m["method"] == "callback/call")["params"]["callback"])
    question = callback["detail"]["request"]["questions"][0]
    question["multiSelect"] = True
    card = callback_event(callback, new_state(), request_id="r1", turn_id="t1")
    assert card is not None and card.data["questions"][0]["multi"] is True
    out = callback_output(callback, {"answers": {question["question"]: "Red, Blue"}})
    assert out["result"]["answers"] == [{"question": question["question"], "answer": "Red, Blue", "isOther": False}]


def test_answers_are_only_ever_one_time() -> None:
    callback = approval("shell", {"command": "x"}, choices=["approve", "approve_for_session", "approve_permanently", "deny"])
    assert callback_output(callback, {"allow": True}) == {"type": "approval", "decision": {"type": "approve"}, "feedback": None}
    for answer in ({"allow": False}, {}, {"allow": "yes"}, {"allow": 1}):
        assert callback_output(callback, answer)["decision"] == {"type": "deny"}
    assert refuse_output(callback)["decision"] == {"type": "deny"}
    question = next(m for m in load("question.jsonl") if m["method"] == "callback/call")["params"]["callback"]
    assert refuse_output(question)["result"] == {"answers": [], "cancelled": True}


def test_a_request_of_an_unknown_kind_has_no_card() -> None:
    callback = {"callbackId": "c", "sessionId": ROOT, "detail": {"kind": "retina_scan"}}
    assert callback_event(callback, new_state(), request_id="r", turn_id="t") is None
    assert refuse_output(callback) is None


def test_fixtures_hold_nothing_private() -> None:
    for path in FIXTURES.glob("*.jsonl"):
        text = path.read_text(encoding="utf-8").lower()
        for word in ("thunderhead", "appdata", "apikey", "customer", "gmail", "atlassian", "@"):
            assert word not in text, (path.name, word)


# ---- helpers (ON-039) ----


def _asked_effect():
    """The effect in the permission request Vibe really sent for a web search."""
    for line in (FIXTURES / "web.jsonl").read_text(encoding="utf-8").splitlines():
        msg = json.loads(line)
        if msg.get("method") == "callback/call":
            return msg["params"]["callback"]["detail"]["effect"]
    raise AssertionError("no request in web.jsonl")


def test_helper_may():
    effect = _asked_effect()
    assert effect["toolName"] == "connector_web_search.web_search"
    assert helper_may(effect, "web") is True
    assert helper_may({**effect, "toolName": "web_search"}, "web") is True
    assert helper_may(effect, "folder") is False
    for name in ("connector_web_search.open_url", "connector_web_search.web_search_x", "web_fetch", "bash", "file_system.bash", "", None):
        assert helper_may({**effect, "toolName": name}, "web") is False  # whatever its display says
    assert helper_may({}, "web") is False


_PATTERN = {"scope": "command_pattern", "invocationPattern": "x"}


@pytest.mark.parametrize(
    ("kind", "given", "more", "plain"),
    [
        ("shell", {"command": "git add -A"}, {"requiredPermissions": [_PATTERN]}, True),
        ("shell", {"command": "git add -A", "timeout": 9}, {"requiredPermissions": [_PATTERN, _PATTERN]}, True),
        ("shell", {"command": "git add -A", "cwd": "/"}, {}, False),
        ("shell", {"command": None}, {}, False),
        ("shell", {"command": "git add ../x"}, {"requiredPermissions": [_PATTERN, {"scope": "outside_directory"}]}, False),
        ("shell", {"command": "git add -A"}, {"requiredPermissions": None}, False),
        ("shell", {"command": "git add -A"}, {"reason": "It is odd."}, False),
        ("file_write", {"filePath": ".env", "content": "x"}, {}, False),
    ],
)
def test_a_plain_command_is_one_in_the_folder_and_nothing_more(kind: str, given: dict[str, Any], more: dict[str, Any], plain: bool) -> None:
    assert is_plain_command(approval(kind, given, **more)) is plain
