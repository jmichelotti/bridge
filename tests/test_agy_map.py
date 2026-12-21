"""Tests for bridge.adapters.agy_map using real agy 1.5.29 ACP wire fixtures."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bridge.adapters.agy_map import (
    AgyMapState,
    blocks_to_acp_prompt,
    map_update,
    normalise_tool,
    options_from_session,
    usage_from_prompt_result,
)

FIXTURES = Path(__file__).parent / "fixtures" / "agy"


def _load_jsonl(name: str) -> list[dict[str, Any]]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_normalise_tool_shapes_and_outside_sandbox() -> None:
    lines = _load_jsonl("permission_bypass.jsonl")
    perm_req = next(m for m in lines if m.get("method") == "session/request_permission")
    tool_call = perm_req["params"]["toolCall"]

    tool, outside = normalise_tool(tool_call["name"], tool_call["args"])
    assert outside is True
    assert tool["name"] == "run_command"
    assert tool["shape"] == "command"
    assert tool["command"] == "git tag acp-spike; git tag"
    assert tool["raw"]["BypassSandbox"] is True

    cmd_tool, cmd_outside = normalise_tool("run_command", {"CommandLine": "git status"})
    assert cmd_outside is False
    assert cmd_tool["shape"] == "command"
    assert cmd_tool["command"] == "git status"

    edit_tool, edit_outside = normalise_tool("edit_file", {"Path": "C:/repo/notes.txt"})
    assert edit_outside is False
    assert edit_tool["shape"] == "edit"
    assert edit_tool["path"] == "C:/repo/notes.txt"

    write_tool, write_outside = normalise_tool("write_file", {"Path": "C:/repo/new.txt"})
    assert write_outside is False
    assert write_tool["shape"] == "edit"
    assert write_tool["path"] == "C:/repo/new.txt"

    read_tool, read_outside = normalise_tool("read_file", {"Path": "C:/repo/notes.txt"})
    assert read_outside is False
    assert read_tool["shape"] == "read"
    assert read_tool["path"] == "C:/repo/notes.txt"

    other_tool, other_outside = normalise_tool("mcp__x__y", {"k": 1})
    assert other_outside is False
    assert other_tool["shape"] == "other"
    assert other_tool["name"] == "mcp__x__y"


def test_edit_diff_fixture_yields_diff_with_old_and_new_text() -> None:
    lines = _load_jsonl("edit_diff.jsonl")
    state = AgyMapState()
    events = []
    for msg in lines:
        if msg.get("method") == "session/update":
            events.extend(map_update(msg["params"]["update"], "t1", state))

    diffs = [
        ev.data["diff"]
        for ev in events
        if ev.kind == "tool_updated" and "diff" in ev.data
    ]
    assert len(diffs) == 1
    assert diffs[0]["old_text"] == "hello"
    assert diffs[0]["new_text"] == "hello\ntwo"
    assert diffs[0]["path"].endswith("notes.txt")
    assert not diffs[0]["path"].startswith("/C:")

    # Also verify agent_message_chunk and usage_update mapped cleanly
    texts = [ev for ev in events if ev.kind == "text"]
    assert "".join(ev.data["text"] for ev in texts).startswith("Added a second line")
    assert all(ev.data["message_id"] == "step-5" for ev in texts)

    contexts = [ev for ev in events if ev.kind == "context"]
    assert contexts == [contexts[0]]
    assert contexts[0].data == {"used": 11595, "size": 1048576}


def test_ask_question_fixture_yields_message_answered_question_request() -> None:
    lines = _load_jsonl("ask_question.jsonl")
    state = AgyMapState()
    events = []
    for msg in lines:
        if msg.get("method") == "session/update":
            events.extend(map_update(msg["params"]["update"], "t2", state))

    reqs = [ev for ev in events if ev.kind == "request_opened"]
    assert len(reqs) == 1
    req = reqs[0]
    assert req.data["kind"] == "question"
    assert req.data["answer_by"] == "message"
    assert req.data["outside_sandbox"] is False
    assert req.data["questions"] == [
        {
            "question": "Do you prefer tabs or spaces?",
            "options": [{"label": "Spaces"}, {"label": "Tabs"}],
            "multi": False,
        }
    ]
    # Anonymous agent_message_chunk (no messageId in fixture) still gets a non-empty message_id
    text_evs = [ev for ev in events if ev.kind == "text"]
    assert len(text_evs) == 1
    assert text_evs[0].data["message_id"]


def test_plan_artifact_fixture_yields_single_plan_request_and_metadata() -> None:
    lines = _load_jsonl("plan_artifact.jsonl")
    state = AgyMapState()
    events = []
    for msg in lines:
        if msg.get("method") == "session/update":
            events.extend(map_update(msg["params"]["update"], "t3", state))

    reqs = [ev for ev in events if ev.kind == "request_opened"]
    # Both tool_call and tool_call_update carry ArtifactMetadata.RequestFeedback=True; must emit ONCE
    assert len(reqs) == 1
    req = reqs[0]
    assert req.data["kind"] == "plan"
    assert req.data["answer_by"] == "message"
    assert req.data["outside_sandbox"] is False
    assert "## Goal Description" in req.data["plan"]
    assert "+three" in req.data["plan"]

    titles = [ev for ev in events if ev.kind == "title"]
    assert len(titles) == 1
    assert titles[0].data == {"title": "Add Line To Notes"}

    thinking = [ev for ev in events if ev.kind == "thinking"]
    assert len(thinking) == 2
    assert thinking[0].data["message_id"] == "step-1"
    assert thinking[1].data["message_id"] == "step-3"


def test_usage_from_prompt_result_with_and_without_usage() -> None:
    perm_lines = _load_jsonl("permission_bypass.jsonl")
    prompt_res = next(m["result"] for m in perm_lines if "result" in m)
    usage = usage_from_prompt_result(prompt_res, "gemini-4-hydrogen")
    assert usage == {
        "model": "gemini-4-hydrogen",
        "input": 6577,
        "output": 539,
        "cache_read": 27690,
        "cache_write": 0,
        "thinking": 292,
        "dollars": None,
        "dollars_source": "unknown",
    }

    cancel_lines = _load_jsonl("cancelled_turn.jsonl")
    cancel_res = next(m["result"] for m in cancel_lines if "result" in m)
    cancel_usage = usage_from_prompt_result(cancel_res, "gemini-4-hydrogen")
    assert cancel_usage == {
        "model": "gemini-4-hydrogen",
        "input": None,
        "output": None,
        "cache_read": None,
        "cache_write": None,
        "thinking": None,
        "dollars": None,
        "dollars_source": "unknown",
    }


def test_options_from_session_maps_thought_level_to_effort_and_all_midsession() -> None:
    open_lines = _load_jsonl("session_open.jsonl")
    session_new_res = open_lines[1]["result"]
    opts = options_from_session(session_new_res)

    by_name = {o["name"]: o for o in opts}
    assert set(by_name) == {"model", "effort", "mode"}
    assert by_name["effort"]["label"] == "Effort"
    assert by_name["effort"]["value"] == "medium"
    assert [c["value"] for c in by_name["effort"]["choices"]] == ["low", "medium", "high"]
    assert by_name["model"]["value"] == "gemini-4-carbon"
    assert by_name["mode"]["value"] == "default"
    assert all(o["midsession"] is True for o in opts)

    # Also test config_option_update and available_commands_update through map_update
    cfg_lines = _load_jsonl("config_update.jsonl")
    state = AgyMapState()
    cfg_events = map_update(cfg_lines[0]["params"]["update"], None, state)
    assert len(cfg_events) == 1
    assert cfg_events[0].kind == "options"
    cfg_by_name = {o["name"]: o for o in cfg_events[0].data["options"]}
    assert cfg_by_name["model"]["value"] == "gemini-4-hydrogen"
    assert cfg_by_name["effort"]["label"] == "Effort"

    cmd_update = open_lines[2]["params"]["update"]
    cmd_events = map_update(cmd_update, None, state)
    assert len(cmd_events) == 1
    assert cmd_events[0].kind == "commands"
    cmd_names = [c["name"] for c in cmd_events[0].data["commands"]]
    assert "compact" in cmd_names
    assert "plan" in cmd_names


def test_file_block_becomes_attached_file_line_and_image_maps_to_acp() -> None:
    prompt = blocks_to_acp_prompt(
        [
            {"type": "text", "text": "Review this."},
            {"type": "file", "path": "E:/dev/bridge/README.md"},
            {"type": "image", "media_type": "image/png", "data": "AAAA"},
        ]
    )
    assert prompt == [
        {"type": "text", "text": "Review this.\nAttached file: E:/dev/bridge/README.md"},
        {"type": "image", "mimeType": "image/png", "data": "AAAA"},
    ]

    file_only = blocks_to_acp_prompt([{"type": "file", "path": "notes.txt"}])
    assert file_only == [{"type": "text", "text": "Attached file: notes.txt"}]


def test_unknown_session_update_yields_single_error_with_raw() -> None:
    state = AgyMapState()
    raw_update = {"sessionUpdate": "mystery_future_event", "payload": 123}
    events = map_update(raw_update, "t9", state)
    assert len(events) == 1
    assert events[0].kind == "error"
    assert events[0].turn_id == "t9"
    assert events[0].data["raw"] == raw_update


def test_ask_question_empty_args_in_tool_call_then_populated_in_update() -> None:
    state = AgyMapState()
    e1 = map_update(
        {
            "sessionUpdate": "tool_call",
            "toolCallId": "call_q_stream",
            "name": "ask_question",
            "args": {},
            "status": "pending",
        },
        "t1",
        state,
    )
    assert [e for e in e1 if e.kind == "request_opened"] == []

    e2 = map_update(
        {
            "sessionUpdate": "tool_call_update",
            "toolCallId": "call_q_stream",
            "name": "ask_question",
            "args": {
                "questions": [
                    {"question": "Pick one?", "options": ["A", "B"], "is_multi_select": False}
                ]
            },
            "status": "in_progress",
        },
        "t1",
        state,
    )
    reqs = [e for e in e2 if e.kind == "request_opened"]
    assert len(reqs) == 1
    assert reqs[0].data["kind"] == "question"
    assert reqs[0].data["questions"][0]["question"] == "Pick one?"


def test_options_from_session_exposes_per_model_effort_choices_including_neon_xhigh() -> None:
    open_lines = _load_jsonl("session_open.jsonl")
    session_new_res = open_lines[1]["result"]
    opts = options_from_session(session_new_res)
    by_name = {o["name"]: o for o in opts}
    effort = by_name["effort"]

    by_model = effort.get("choices_by_model")
    assert isinstance(by_model, dict)
    assert [c["value"] for c in by_model["gemini-4-neon"]] == ["low", "medium", "high", "xhigh"]
    assert by_model["gemini-4-neon"][-1]["label"] == "Extra High"
    assert [c["value"] for c in by_model["gemini-4-carbon"]] == ["low", "medium", "high"]
    assert [c["value"] for c in by_model["gemini-3.1-pro"]] == ["low", "high"]

    # Subsequent config_option_update (no models.availableModels) preserves choices_by_model via state
    cfg_lines = _load_jsonl("config_update.jsonl")
    state = AgyMapState(effort_choices_by_model=dict(by_model))
    cfg_events = map_update(cfg_lines[0]["params"]["update"], None, state)
    assert len(cfg_events) == 1
    cfg_effort = next(o for o in cfg_events[0].data["options"] if o["name"] == "effort")
    assert [c["value"] for c in cfg_effort["choices_by_model"]["gemini-4-neon"]] == [
        "low",
        "medium",
        "high",
        "xhigh",
    ]


def test_current_mode_update_updates_mode_option_without_error() -> None:
    state = AgyMapState(
        latest_options=[
            {
                "name": "mode",
                "label": "Mode",
                "value": "default",
                "choices": [
                    {"value": "default", "label": "Default"},
                    {"value": "plan", "label": "Plan"},
                ],
                "midsession": True,
            }
        ]
    )
    evs = map_update(
        {"sessionUpdate": "current_mode_update", "currentModeId": "plan"},
        "t1",
        state,
    )
    assert len(evs) == 1
    assert evs[0].kind == "options"
    assert evs[0].data["options"][0]["value"] == "plan"
    assert state.latest_options[0]["value"] == "plan"

    # Repeating the same mode emits no duplicate error or redundant options event
    evs_same = map_update(
        {"sessionUpdate": "current_mode_update", "currentModeId": "plan"},
        "t1",
        state,
    )
    assert evs_same == []
