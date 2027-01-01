"""Tests for bridge.adapters.opencode_map using real opencode 1.19.5 ACP wire fixtures."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bridge.adapters.opencode_map import (
    COMPACT_COMMAND,
    CostTracker,
    OpencodeMapState,
    flush_held,
    map_update,
    options_from_config_options,
    permission_outcome,
    permission_request_event,
)
from bridge.events import Event

FIXTURES = Path(__file__).parent / "fixtures" / "opencode"


def _load_jsonl(name: str) -> list[dict[str, Any]]:
    lines = (FIXTURES / name).read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _updates(name: str) -> list[dict[str, Any]]:
    return [
        m["params"]["update"]
        for m in _load_jsonl(name)
        if m.get("method") == "session/update"
    ]


def _run(updates: list[dict[str, Any]], state: OpencodeMapState | None = None,
         replayed: bool = False) -> tuple[list[Event], OpencodeMapState]:
    st = state or OpencodeMapState()
    out: list[Event] = []
    for u in updates:
        out.extend(map_update(u, st, turn_id="t1", replayed=replayed))
    return out, st


def _tc(tool_id: str, title: str = "read", kind: str = "read", raw: dict | None = None) -> dict:
    return {"sessionUpdate": "tool_call", "toolCallId": tool_id, "title": title,
            "kind": kind, "status": "pending", "locations": [], "rawInput": raw or {}}


def _tu(tool_id: str, status: str, title: str = "read", kind: str = "read",
        raw: dict | None = None, **extra: Any) -> dict:
    return {"sessionUpdate": "tool_call_update", "toolCallId": tool_id, "status": status,
            "title": title, "kind": kind, "rawInput": raw or {}, **extra}


def test_options_from_handshake() -> None:
    result = next(m["result"] for m in _load_jsonl("handshake.jsonl") if "configOptions" in m.get("result", {}))
    opts = {o["name"]: o for o in options_from_config_options(result["configOptions"])}
    assert set(opts) == {"model", "effort", "mode"}
    assert len(opts["model"]["choices"]) == 32
    assert opts["model"]["value"] == "opencode-go/deepseek-v4.1-flash"
    assert [c["value"] for c in opts["effort"]["choices"]] == ["low", "high", "max", "default"]
    assert opts["effort"]["value"] == "low"
    assert [c["value"] for c in opts["mode"]["choices"]] == ["build", "plan"]
    assert opts["mode"]["value"] == "build"
    assert all(o["midsession"] is True for o in opts.values())
    assert opts["effort"]["choices_by_model"]["opencode-go/deepseek-v4.1-flash"] == opts["effort"]["choices"]


def test_config_option_update_emits_options() -> None:
    updates = _updates("load_replay.jsonl")
    cfg = next(u for u in updates if u["sessionUpdate"] == "config_option_update")
    events, state = _run([cfg])
    assert [e.kind for e in events] == ["options"]
    model = next(o for o in events[0].data["options"] if o["name"] == "model")
    assert model["value"] == "opencode-go/glm-5.3-flash"
    assert state.latest_options == events[0].data["options"]


def test_tool_started_held_until_first_update() -> None:
    updates = _updates("tools.jsonl")
    state = OpencodeMapState()
    first_call = next(u for u in updates if u["sessionUpdate"] == "tool_call")
    assert map_update(first_call, state, turn_id="t1", replayed=False) == []
    events, _ = _run(updates)
    starts = [e for e in events if e.kind == "tool_started"]
    assert len(starts) == 3
    assert len({e.data["tool_id"] for e in starts}) == 3
    read = starts[0].data
    assert read["name"] == "read"
    assert read["shape"] == "read"
    assert read["input"]["filePath"].endswith("notes.txt")
    assert starts[1].data["shape"] == "edit"
    done = [e for e in events if e.kind == "tool_updated" and e.data["status"] == "done"]
    assert any(e.data.get("output") == "hello\nworld" for e in done)
    assert any("diff" in e.data and e.data["diff"]["new_text"].endswith("probe") for e in done)


def test_bash_cwd_only_input_is_still_held() -> None:
    updates = _updates("bash_perm_hold.jsonl")
    call = next(u for u in updates if u["sessionUpdate"] == "tool_call")
    state = OpencodeMapState()
    assert map_update(call, state, turn_id="t1", replayed=False) == []
    events, _ = _run(updates[: updates.index(call) + 2])
    start = next(e for e in events if e.kind == "tool_started")
    assert start.data["name"] == "bash"
    assert start.data["shape"] == "command"
    assert start.data["input"]["command"] == "cat ../outside1.txt"
    assert start.data["title"] == "cat ../outside1.txt"


def test_terminal_first_update_emits_start_then_update() -> None:
    events, _ = _run([_tc("a"), _tu("a", "failed", content=[
        {"type": "content", "content": {"type": "text", "text": "boom"}}])])
    assert [e.kind for e in events] == ["tool_started", "tool_updated"]
    assert events[1].data["status"] == "failed"
    assert events[1].data["output"] == "boom"


def test_flush_held_at_turn_end() -> None:
    state = OpencodeMapState()
    map_update(_tc("a", title="bash", kind="execute", raw={"cwd": "x"}), state, turn_id="t1", replayed=False)
    events = flush_held(state, turn_id="t1")
    assert [e.kind for e in events] == ["tool_started"]
    assert events[0].data["name"] == "bash"
    assert events[0].data["shape"] == "command"
    assert flush_held(state, turn_id="t1") == []


def test_interleaved_tool_calls_keep_inputs_apart() -> None:
    # A holds a real input and its first update carries none, so its start must fall back
    # to A's own held input while B (held empty) starts with its update's input.
    events, _ = _run([
        _tc("A", raw={"filePath": "held-a.txt"}), _tc("B", title="grep", kind="search"),
        _tu("B", "in_progress", title="grep", kind="search", raw={"pattern": "b"}),
        _tu("A", "in_progress"),
        _tu("A", "completed"), _tu("B", "completed", title="grep", kind="search"),
    ])
    starts = {e.data["tool_id"]: e.data for e in events if e.kind == "tool_started"}
    assert set(starts) == {"A", "B"}
    assert starts["A"]["input"] == {"filePath": "held-a.txt"}
    assert starts["A"]["name"] == "read"
    assert starts["B"]["input"] == {"pattern": "b"}
    assert starts["B"]["name"] == "grep"
    assert starts["B"]["shape"] == "other"
    assert len([e for e in events if e.kind == "tool_started"]) == 2


def test_second_tool_call_for_started_id_is_update() -> None:
    events, _ = _run([_tc("a"), _tu("a", "in_progress", raw={"filePath": "x"}), _tc("a")])
    assert [e.kind for e in events] == ["tool_started", "tool_updated"]


def test_replayed_tool_call_with_input_starts_at_once() -> None:
    events, state = _run(_updates("load_replay.jsonl"), replayed=True)
    assert events and all(e.replayed for e in events)
    users = [e for e in events if e.kind == "user_message"]
    assert len(users) == 1 and users[0].data["blocks"][0]["type"] == "text"
    starts = [e for e in events if e.kind == "tool_started"]
    assert len(starts) == 3
    assert [s.data["shape"] for s in starts] == ["read", "edit", "command"]
    assert flush_held(state, turn_id=None) == []


def _perm(name: str) -> tuple[dict[str, Any], OpencodeMapState]:
    msgs = _load_jsonl(name)
    params = next(m["params"] for m in msgs if m.get("method") == "session/request_permission")
    updates = _updates(name)
    cid = params["toolCall"]["toolCallId"]
    state = OpencodeMapState()
    seen = [u for u in updates if u.get("toolCallId") == cid]
    _run(seen[:2], state)
    return params, state


def test_permission_request_event() -> None:
    params, state = _perm("permission.jsonl")
    ev = permission_request_event(params, state, request_id="r1", turn_id="t1")
    d = ev.data
    assert ev.kind == "request_opened"
    assert d["kind"] == "permission" and d["answer_by"] == "request"
    assert d["outside_sandbox"] is False and d["request_id"] == "r1"
    assert d["tool"]["shape"] == "other"
    assert d["tool"]["name"] == "read"
    assert d["remember_exact"] and "outside" in d["reason"]
    assert d["tool"]["path"] == params["toolCall"]["rawInput"]["filepath"]
    assert d["tool"]["raw"] == params["toolCall"]["rawInput"]

    params, state = _perm("bash_perm_hold.jsonl")
    d = permission_request_event(params, state, request_id="r2", turn_id="t1").data
    assert d["tool"]["shape"] == "command"
    assert d["tool"]["command"] == "cat ../outside1.txt"
    assert d["remember_exact"] and "outside" in d["reason"]
    assert d["tool"]["name"] == "bash"
    assert "directories" in d["tool"]["raw"]


def test_permission_request_unseen_call_is_named_opencode() -> None:
    params = {"toolCall": {"toolCallId": "zz", "rawInput": {}}, "options": []}
    ev = permission_request_event(params, OpencodeMapState(), request_id="r", turn_id=None)
    assert ev.data["tool"]["name"] == "opencode"


def test_permission_outcome_never_always() -> None:
    params, _ = _perm("permission.jsonl")
    options = params["options"]
    assert permission_outcome({"allow": True}, options) == {
        "outcome": {"outcome": "selected", "optionId": "once"}}
    assert permission_outcome({"allow": False}, options) == {
        "outcome": {"outcome": "selected", "optionId": "reject"}}
    only_always = [o for o in options if o["kind"] == "allow_always"]
    assert permission_outcome({"allow": True}, only_always) == {"outcome": {"outcome": "cancelled"}}
    assert permission_outcome({"allow": True}, []) == {"outcome": {"outcome": "cancelled"}}
    assert permission_outcome({"cancelled": True}, options) == {"outcome": {"outcome": "cancelled"}}


def test_commands_include_compact() -> None:
    cmd_update = next(u for u in _updates("handshake.jsonl")
                      if u["sessionUpdate"] == "available_commands_update")
    events, state = _run([cmd_update, cmd_update])
    for ev in events:
        cmds = ev.data["commands"]
        assert [c["name"] for c in cmds].count("compact") == 1
        assert COMPACT_COMMAND in cmds
        assert {"init", "review"} <= {c["name"] for c in cmds}
    assert state.latest_commands == events[-1].data["commands"]


def test_context_ignores_used_zero() -> None:
    zero = {"sessionUpdate": "usage_update", "used": 0, "size": 1000000}
    assert _run([zero])[0] == []
    ev = _run([{"sessionUpdate": "usage_update", "used": 14324, "size": 1000000,
                "cost": {"amount": 0.004, "currency": "USD"}}])[0]
    assert [(e.kind, e.data) for e in ev] == [("context", {"used": 14324, "size": 1000000})]


def test_task_tool_marks_state() -> None:
    events, state = _run(_updates("todo_task.jsonl"))
    assert state.task_ran is True
    names = [e.data["name"] for e in events if e.kind == "tool_started"]
    assert names == ["todowrite", "todowrite", "task"]
    fresh = _run(_updates("tools.jsonl"))[1]
    assert fresh.task_ran is False


def test_text_and_thinking_keyed_by_message_id() -> None:
    events, _ = _run(_updates("tools.jsonl"))
    thinking = [e for e in events if e.kind == "thinking"]
    assert thinking and {e.data["message_id"] for e in thinking} == {"prt_2968df117001199URgFEVnSUYA"}
    text = "".join(e.data["text"] for e in events if e.kind == "text")
    assert text.startswith("Appended `probe`")


def test_unknown_session_update_is_error_with_raw() -> None:
    raw = {"sessionUpdate": "brand_new_thing", "x": 1}
    events, _ = _run([raw])
    assert [e.kind for e in events] == ["error"]
    assert events[0].data["raw"] == raw


# --- cost ---

def _turn(t: CostTracker, model: str = "opencode-go/m", observed: float | None = None,
          stop: str = "end_turn", task: bool = False) -> dict[str, Any]:
    t.begin_turn(model)
    if task:
        t.note_task()
    if observed is not None:
        t.observe(observed)
    return t.end_turn(stop)


def test_cost_first_turn_exact() -> None:
    u = _turn(CostTracker(), observed=0.004)
    assert u["dollars"] == 0.004
    assert u["dollars_source"] == "subscription"
    assert u["cost_total"] == 0.004
    assert u["model"] == "opencode-go/m"
    assert all(u[k] is None for k in ("input", "output", "cache_read", "cache_write", "thinking"))


def test_cost_last_update_wins() -> None:
    t = CostTracker()
    t.begin_turn("opencode-go/m")
    t.observe(0.001)
    t.observe(0.003)
    assert t.end_turn("end_turn")["dollars"] == 0.003


def test_cost_no_update_invalidates_then_recovers() -> None:
    t = CostTracker()
    assert _turn(t, observed=0.01)["dollars"] == 0.01
    u2 = _turn(t)
    assert (u2["dollars"], u2["dollars_source"], u2["cost_total"]) == (None, "unknown", None)
    u3 = _turn(t, observed=0.05)
    assert (u3["dollars"], u3["dollars_source"], u3["cost_total"]) == (None, "unknown", 0.05)
    u4 = _turn(t, observed=0.06)
    assert u4["dollars"] == 0.06 - 0.05 and u4["dollars_source"] == "subscription"


def test_cost_between_turns_rebaselines() -> None:
    t = CostTracker()
    _turn(t, observed=0.01)
    t.observe(0.05)  # between turns
    u = _turn(t, observed=0.06)
    assert u["dollars"] == 0.06 - 0.05


def test_cost_decrease_unknown() -> None:
    t = CostTracker()
    _turn(t, observed=0.05)
    u = _turn(t, observed=0.02)
    assert (u["dollars"], u["dollars_source"], u["cost_total"]) == (None, "unknown", 0.02)
    assert _turn(t, observed=0.03)["dollars"] == 0.03 - 0.02


def test_cost_cancelled_unknown() -> None:
    t = CostTracker()
    u = _turn(t, observed=0.01, stop="cancelled")
    assert (u["dollars"], u["dollars_source"], u["cost_total"]) == (None, "unknown", 0.01)
    assert _turn(t, observed=0.02)["dollars"] == 0.02 - 0.01


def test_cost_task_turn_unknown() -> None:
    t = CostTracker()
    u = _turn(t, observed=0.01, task=True)
    assert (u["dollars"], u["dollars_source"], u["cost_total"]) == (None, "unknown", 0.01)
    assert _turn(t, observed=0.02)["dollars"] == 0.02 - 0.01


def test_cost_non_go_model_unknown_then_exact() -> None:
    t = CostTracker()
    _turn(t, observed=0.01)
    u = _turn(t, model="anthropic/claude", observed=0.04)
    assert (u["dollars"], u["dollars_source"], u["cost_total"]) == (None, "unknown", 0.04)
    u = _turn(t, model="opencode-go/m", observed=0.05)
    assert u["dollars"] == 0.05 - 0.04 and u["dollars_source"] == "subscription"


def test_cost_resume_tracker_starts_without_baseline() -> None:
    t = CostTracker(baseline=None)
    u = _turn(t, observed=0.30)
    assert (u["dollars"], u["dollars_source"], u["cost_total"]) == (None, "unknown", 0.30)
    assert _turn(t, observed=0.31)["dollars"] == 0.31 - 0.30


# ---- how a command ended (ON-039) ----


def _ended(status: str, raw_output: Any) -> dict[str, Any]:
    state = OpencodeMapState(started={"t1"})
    [event] = map_update({"sessionUpdate": "tool_call_update", "toolCallId": "t1", "status": status, "rawOutput": raw_output}, state, turn_id="turn-1", replayed=False)
    return event.data


def test_exit():
    assert _ended("completed", {"output": "x", "metadata": {"exit": 3}}) == {"tool_id": "t1", "status": "done", "output": "x", "exit": 3}
    assert _ended("completed", {"output": "x", "metadata": {"exit": 0}})["exit"] == 0
    # It ran out of time, as opencode 1.19.5 says it.
    assert "exit" not in _ended("failed", {"error": "Unknown: ChildProcess.kill (…)", "metadata": {"output": ""}})
    assert "exit" not in _ended("in_progress", {"output": "x", "metadata": {"exit": 0}})
    for odd in ({"metadata": {"exit": True}}, {"metadata": {"exit": None}}, {"metadata": {"exit": "0"}}, {"metadata": "x"}, "text", None):
        assert "exit" not in _ended("completed", odd)
