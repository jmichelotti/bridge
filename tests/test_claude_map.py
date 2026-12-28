from __future__ import annotations

import asyncio
import copy
import json
from pathlib import Path
from typing import Any

import pytest
from claude_agent_sdk import ResultMessage

from bridge.adapters.claude_map import (
    MapState,
    blocks_to_claude_content,
    commands_from_server_info,
    map_message,
    normalise_tool,
    options_from_server_info,
)

FIXTURES = Path(__file__).parent / "fixtures" / "claude"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _map_all(
    messages: list[Any], turn_id: str, state: MapState | None = None
) -> tuple[list[Any], MapState]:
    st = state if state is not None else MapState()
    out = []
    for msg in messages:
        out.extend(map_message(msg, turn_id, st))
    return out, st


def test_text_chunks_map_to_text_events_without_duplicating_assistant_message():
    fx = _load("ask_question.json")
    events, _ = _map_all(fx["messages"], "t1")
    text_events = [e for e in events if e.kind == "text"]
    assert len(text_events) > 1
    combined = "".join(e.data["text"] for e in text_events)
    assert combined == "Tabs, you prefer tabs."
    assert len({e.data["message_id"] for e in text_events}) == 1
    assert all(e.turn_id == "t1" for e in text_events)


def test_plain_reply_maps_cleanly_with_no_errors():
    fx = _load("plain_reply.json")
    events, _ = _map_all(fx["messages"], "t1")
    assert [e for e in events if e.kind == "error"] == []
    text_events = [e for e in events if e.kind == "text"]
    assert "".join(e.data["text"] for e in text_events) == "ok"
    assert events[-2].kind == "usage"
    assert events[-1].kind == "turn_done"
    assert events[-1].data == {"ended": "normal"}


def test_edit_result_yields_diff_with_hunks():
    fx = _load("write_edit.json")
    events, _ = _map_all(fx["messages"], "t2")
    started = [e for e in events if e.kind == "tool_started"]
    assert [e.data["name"] for e in started] == ["Write", "Edit"]
    assert [e.data["shape"] for e in started] == ["edit", "edit"]

    updated = [e for e in events if e.kind == "tool_updated"]
    assert len(updated) == 2

    write_update, edit_update = updated
    assert write_update.data["status"] == "done"
    assert write_update.data["diff"]["path"].endswith("a.txt")
    assert write_update.data["diff"]["new_text"] == "one"

    assert edit_update.data["status"] == "done"
    diff = edit_update.data["diff"]
    assert diff["path"].endswith("a.txt")
    assert diff["old_text"] == "one"
    assert diff["hunks"]
    assert any("-one" in line for line in diff["hunks"][0]["lines"])
    assert any("+two" in line for line in diff["hunks"][0]["lines"])


def test_consecutive_results_yield_per_turn_dollars_not_cumulative():
    fx1 = _load("plain_reply.json")
    fx2 = _load("write_edit.json")

    state = MapState()
    ev1, state = _map_all(fx1["messages"], "t1", state)
    ev2, state = _map_all(fx2["messages"], "t2", state)

    u1 = [e for e in ev1 if e.kind == "usage"][-1]
    u2 = [e for e in ev2 if e.kind == "usage"][-1]

    r1 = next(m for m in reversed(fx1["messages"]) if m.get("type") == "result")
    r2 = next(m for m in reversed(fx2["messages"]) if m.get("type") == "result")

    assert u1.data["dollars_source"] == "reported"
    assert u2.data["dollars_source"] == "reported"
    assert u1.data["dollars"] == pytest.approx(r1["total_cost_usd"])
    assert u2.data["dollars"] == pytest.approx(r2["total_cost_usd"] - r1["total_cost_usd"])


def test_consecutive_sdk_result_messages_diff_cumulative_cost_and_reset_on_drop():
    fx1 = _load("plain_reply.json")
    fx2 = _load("write_edit.json")
    r1 = copy.deepcopy(next(m for m in reversed(fx1["messages"]) if m.get("type") == "result"))
    r2 = copy.deepcopy(next(m for m in reversed(fx2["messages"]) if m.get("type") == "result"))

    # Simulate SDK ResultMessage objects (no model_usage_since_last_result)
    sdk1 = ResultMessage(
        subtype=r1["subtype"],
        duration_ms=r1["duration_ms"],
        duration_api_ms=r1["duration_api_ms"],
        is_error=r1["is_error"],
        num_turns=r1["num_turns"],
        session_id=r1["session_id"],
        total_cost_usd=r1["total_cost_usd"],
        usage=r1["usage"],
        model_usage=r1["modelUsage"],
    )
    sdk2 = ResultMessage(
        subtype=r2["subtype"],
        duration_ms=r2["duration_ms"],
        duration_api_ms=r2["duration_api_ms"],
        is_error=r2["is_error"],
        num_turns=r2["num_turns"],
        session_id=r2["session_id"],
        total_cost_usd=r2["total_cost_usd"],
        usage=r2["usage"],
        model_usage=r2["modelUsage"],
    )
    sdk_reset = ResultMessage(
        subtype="success",
        duration_ms=100,
        duration_api_ms=100,
        is_error=False,
        num_turns=1,
        session_id="new-session",
        total_cost_usd=0.002,
        usage={"input_tokens": 10, "output_tokens": 5},
        model_usage={
            "claude-haiku-5-5": {
                "inputTokens": 10,
                "outputTokens": 5,
                "cacheReadInputTokens": 0,
                "cacheCreationInputTokens": 0,
                "webSearchRequests": 0,
                "costUSD": 0.002,
                "contextWindow": 1000000,
                "maxOutputTokens": 128000,
            }
        },
    )

    state = MapState()
    e1 = map_message(sdk1, "t1", state)
    e2 = map_message(sdk2, "t2", state)
    e3 = map_message(sdk_reset, "t3", state)

    u1 = next(e for e in e1 if e.kind == "usage")
    u2 = next(e for e in e2 if e.kind == "usage")
    u3 = next(e for e in e3 if e.kind == "usage")

    assert u1.data["dollars"] == pytest.approx(r1["total_cost_usd"])
    assert u2.data["dollars"] == pytest.approx(r2["total_cost_usd"] - r1["total_cost_usd"])
    assert u3.data["dollars"] == pytest.approx(0.002)


def test_resume_fixture_first_result_yields_turn_dollars_only():
    fx = _load("resume.json")
    # Fresh MapState simulates a stop/restart before resume
    events, _ = _map_all(fx["messages"], "t-resume", MapState())
    usage = next(e for e in events if e.kind == "usage")
    expected_turn_cost = fx["resume_first_cost_usd"] - fx["session_1_last_cost_usd"]
    assert usage.data["dollars_source"] == "reported"
    assert usage.data["dollars"] == pytest.approx(expected_turn_cost, rel=1e-6)
    assert usage.data["dollars"] < 0.01  # must not report the ~$0.187 cumulative history


def test_interrupt_yields_turn_done_interrupted():
    fx = _load("interrupt.json")
    events, _ = _map_all(fx["messages"], "t-int")
    done = [e for e in events if e.kind == "turn_done"]
    assert len(done) == 1
    assert done[0].data == {"ended": "interrupted"}
    assert [e for e in events if e.kind == "error"] == []


def test_normalise_tool_shapes():
    bash = normalise_tool("Bash", {"command": "git status"})
    assert bash["name"] == "Bash"
    assert bash["shape"] == "command"
    assert bash["command"] == "git status"
    assert bash["raw"] == {"command": "git status"}

    ps = normalise_tool("PowerShell", {"command": "Get-Location"})
    assert ps["shape"] == "command"
    assert ps["command"] == "Get-Location"

    for tool_name in ("Write", "Edit", "NotebookEdit"):
        inp = {"file_path": "a.py"} if tool_name != "NotebookEdit" else {"notebook_path": "n.ipynb"}
        norm = normalise_tool(tool_name, inp)
        assert norm["shape"] == "edit"
        assert norm["path"] == next(iter(inp.values()))

    rd = normalise_tool("Read", {"file_path": "README.md"})
    assert rd["shape"] == "read"
    assert rd["path"] == "README.md"

    mcp = normalise_tool("mcp__x__y", {})
    assert mcp["name"] == "mcp__x__y"
    assert mcp["shape"] == "other"
    assert mcp["raw"] == {}


def test_unknown_message_and_unknown_system_subtype_yield_error():  # Review Focus 2
    state = MapState()
    events = map_message({"type": "weird"}, "t1", state)
    assert len(events) == 1
    assert events[0].kind == "error"
    assert events[0].data["raw"] == {"type": "weird"}

    sys_events = map_message({"type": "system", "subtype": "brand_new_subtype", "x": 1}, "t1", state)
    assert len(sys_events) == 1
    assert sys_events[0].kind == "error"
    assert sys_events[0].data["raw"]["subtype"] == "brand_new_subtype"


def test_large_base64_image_tool_result_maps_to_image_placeholder():  # Review Focus 5
    big_b64 = "A" * (20 * 1024 * 1024)
    msg = {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_img1",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": big_b64,
                            },
                        }
                    ],
                }
            ],
        },
        "parent_tool_use_id": None,
    }
    events = map_message(msg, "t1", MapState())
    assert len(events) == 1
    assert events[0].kind == "tool_updated"
    assert events[0].data["tool_id"] == "toolu_img1"
    assert events[0].data["status"] == "done"
    assert events[0].data["output"] == "[image]"


def test_commands_from_server_info_drops_terminal_only_names():
    info = _load("server_info.json")
    plain = _load("plain_reply.json")
    init = next(m for m in plain["messages"] if m.get("type") == "system" and m.get("subtype") == "init")
    terminal_only = init["terminal_slash_commands"]
    assert "doctor" in terminal_only

    cmds = commands_from_server_info(info, terminal_only)
    names = {c["name"] for c in cmds}
    for dropped in terminal_only:
        assert dropped not in names
    assert "compact" in names
    assert "clear" in names
    assert "agy-workers:status" in names
    for item in cmds:
        assert set(item.keys()) == {"name", "description", "hint"}


def test_options_from_server_info_shape_and_safety():
    info = _load("server_info.json")
    opts = options_from_server_info(info, {"model": "haiku", "effort": "low"})
    by_name = {o["name"]: o for o in opts}
    assert set(by_name.keys()) == {"model", "effort", "mode"}

    assert by_name["model"]["midsession"] is True
    assert by_name["model"]["value"] == "haiku"
    assert any(c["value"] == "haiku" for c in by_name["model"]["choices"])

    assert by_name["effort"]["midsession"] is False
    assert by_name["effort"]["value"] == "low"
    assert any(c["value"] == "low" for c in by_name["effort"]["choices"])
    by_model = by_name["effort"].get("choices_by_model")
    assert isinstance(by_model, dict)
    assert "opus" in by_model
    assert any(c["value"] == "xhigh" for c in by_model["opus"])

    assert by_name["mode"]["midsession"] is True
    assert by_name["mode"]["value"] == "auto"  # default for new sessions
    mode_values = [c["value"] for c in by_name["mode"]["choices"]]
    assert mode_values == ["default", "acceptEdits", "auto", "plan"]
    assert "bypassPermissions" not in mode_values
    assert "dontAsk" not in mode_values


def test_parent_tool_use_id_sets_parent_id_on_events():
    msg = {
        "type": "assistant",
        "message": {
            "id": "msg_sub_1",
            "model": "claude-haiku-5-5",
            "role": "assistant",
            "content": [{"type": "text", "text": "subagent reply"}],
        },
        "parent_tool_use_id": "toolu_parent_99",
    }
    events = map_message(msg, "t1", MapState())
    assert len(events) == 1
    assert events[0].kind == "text"
    assert events[0].parent_id == "toolu_parent_99"


def test_file_block_becomes_attached_file_line():
    plain = blocks_to_claude_content(
        [
            {"type": "text", "text": "Check this file"},
            {"type": "file", "path": r"C:\tmp\spec.md"},
        ]
    )
    assert isinstance(plain, str)
    assert plain == "Check this file\nAttached file: C:\\tmp\\spec.md"

    with_img = blocks_to_claude_content(
        [
            {"type": "text", "text": "Look"},
            {"type": "file", "path": r"C:\tmp\a.txt"},
            {"type": "image", "media_type": "image/png", "data": "AAAA"},
        ]
    )
    assert isinstance(with_img, list)
    assert with_img[0] == {"type": "text", "text": "Look\nAttached file: C:\\tmp\\a.txt"}
    assert with_img[1] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": "AAAA"},
    }


def test_system_status_updates_mode_option():
    info = _load("server_info.json")
    fx = _load("plan_mode.json")
    state = MapState(server_info=info, current_options={"model": "haiku", "effort": "low", "mode": "default"})
    events, state = _map_all(fx["messages"], "t-plan", state)
    opt_events = [e for e in events if e.kind == "options"]
    modes_seen = [
        next(o["value"] for o in e.data["options"] if o["name"] == "mode")
        for e in opt_events
    ]
    assert modes_seen == ["plan", "default"]
    assert state.current_options["mode"] == "default"


def test_slash_clear_resets_cost_baseline_and_updates_session_id():
    fx = _load("slash_clear.json")
    state = MapState(prev_total_cost=0.1935, pending_history_clear="clear")
    events, state = _map_all(fx["messages"], "t-clear", state)
    assert [e for e in events if e.kind == "error"] == []
    kinds = [e.kind for e in events]
    assert "history_cleared" in kinds
    assert kinds.index("history_cleared") < kinds.index("turn_done")
    hc = next(e for e in events if e.kind == "history_cleared")
    assert hc.data == {"how": "clear"}
    assert state.prev_total_cost == 0.0
    assert state.session_id == "5f800ab3-cd1d-4210-a4bf-2d53a907beaf"


def test_slash_compact_emits_history_cleared_and_real_usage():
    fx = _load("slash_compact.json")
    state = MapState(pending_history_clear="compact")
    events, _ = _map_all(fx["messages"], "t-compact", state)
    assert [e for e in events if e.kind == "error"] == []
    hc = next(e for e in events if e.kind == "history_cleared")
    assert hc.data == {"how": "compact"}
    usage = next(e for e in events if e.kind == "usage")
    assert usage.data["dollars"] == pytest.approx(0.001580065, rel=1e-5)
    assert usage.data["input"] == 1895


def test_can_use_tool_question_plan_permission_and_cancel():
    import asyncio
    from claude_agent_sdk import PermissionResultAllow, PermissionResultDeny, ToolPermissionContext
    from bridge.adapters.claude import ClaudeAdapter, ClaudeAdapterSession
    from bridge.adapter import AdapterError

    assert ClaudeAdapter().name == "claude"
    caps = ClaudeAdapter().capabilities()
    assert caps.images is True
    assert caps.deny_note is True
    assert caps.app_rules is False

    async def run():
        emitted = []

        async def emit(ev):
            emitted.append(ev)

        sess = ClaudeAdapterSession(
            client=None,  # type: ignore[arg-type]
            harness_session_id="sid-1",
            emit=emit,
            state=MapState(),
        )
        sess._current_turn_id = "t1"

        # 1. AskUserQuestion
        q_input = _load("ask_question.json")["can_use_tool_calls"][0]["input"]
        t = asyncio.create_task(
            sess._can_use_tool("AskUserQuestion", q_input, ToolPermissionContext(tool_use_id="tu-q"))
        )
        await asyncio.sleep(0)
        assert emitted[-1].kind == "request_opened"
        assert emitted[-1].data["kind"] == "question"
        assert emitted[-1].data["questions"][0]["multi"] is False
        await sess.answer("tu-q", {"answers": {"Do you prefer tabs or spaces?": "Tabs"}})
        res = await t
        assert isinstance(res, PermissionResultAllow)
        assert res.updated_input["answers"] == {"Do you prefer tabs or spaces?": "Tabs"}

        # 2. ExitPlanMode reject with note
        p_input = _load("plan_mode.json")["can_use_tool_calls"][0]["input"]
        t = asyncio.create_task(
            sess._can_use_tool("ExitPlanMode", p_input, ToolPermissionContext(tool_use_id="tu-p"))
        )
        await asyncio.sleep(0)
        assert emitted[-1].data["kind"] == "plan"
        assert "a.txt" in emitted[-1].data["plan"]
        await sess.answer("tu-p", {"approve": False, "note": "Keep it shorter"})
        res = await t
        assert isinstance(res, PermissionResultDeny)
        assert res.message == "Denied: Keep it shorter"

        # 3. Permission deny with default note
        t = asyncio.create_task(
            sess._can_use_tool("Bash", {"command": "git push"}, ToolPermissionContext(tool_use_id="tu-b"))
        )
        await asyncio.sleep(0)
        assert emitted[-1].data["kind"] == "permission"
        assert emitted[-1].data["tool"]["shape"] == "command"
        await sess.answer("tu-b", {"allow": False, "note": None})
        res = await t
        assert isinstance(res, PermissionResultDeny)
        assert res.message == "Denied: by the operator"

        # 4. Cancelled callback emits request_closed lost
        t = asyncio.create_task(
            sess._can_use_tool("Bash", {"command": "rm x"}, ToolPermissionContext(tool_use_id="tu-c"))
        )
        await asyncio.sleep(0)
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert emitted[-1].kind == "request_closed"
        assert emitted[-1].data == {"request_id": "tu-c", "outcome": "lost", "by": "auto"}

        # 5. Forbidden modes rejected
        with pytest.raises(AdapterError):
            await sess.set_option("mode", "bypassPermissions")
        with pytest.raises(AdapterError):
            await sess.set_option("effort", "low")

    asyncio.run(run())


def test_whitespace_only_command_does_not_crash_tool_title():
    msg = {
        "type": "assistant",
        "message": {
            "id": "msg_ws",
            "model": "claude-haiku-5-5",
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "tu_ws", "name": "Bash", "input": {"command": "   \n  "}}],
        },
        "parent_tool_use_id": None,
    }
    events = map_message(msg, "t1", MapState())
    assert len(events) == 1
    assert events[0].kind == "tool_started"
    assert events[0].data["title"] == "Bash"


def test_since_last_missing_cost_usd_stays_unknown_not_zero():
    msg = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "session_id": "sid-1",
        "total_cost_usd": None,
        "model_usage_since_last_result": {
            "claude-haiku-5-5": {
                "inputTokens": 100,
                "outputTokens": 20,
                "cacheReadInputTokens": 0,
                "cacheCreationInputTokens": 0,
                "costUSD": None,
            }
        },
    }
    events = map_message(msg, "t1", MapState())
    usage = next(e for e in events if e.kind == "usage")
    assert usage.data["dollars"] is None
    assert usage.data["dollars_source"] == "unknown"


def test_edit_diff_pairs_old_string_with_new_string_on_multiline_file():
    state = MapState()
    state.tool_names["tu_edit"] = "Edit"
    state.tool_inputs["tu_edit"] = {"file_path": "big.py"}
    msg = {
        "type": "user",
        "message": {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "tu_edit", "content": "ok"}],
        },
        "tool_use_result": {
            "filePath": "big.py",
            "originalFile": "line1\nline2\nline3\nline4\n",
            "oldString": "line2",
            "newString": "line2_updated",
            "structuredPatch": [],
        },
    }
    events = map_message(msg, "t1", state)
    diff = events[0].data["diff"]
    assert diff["old_text"] == "line2"
    assert diff["new_text"] == "line2_updated"


def test_multi_block_assistant_does_not_duplicate_streamed_text():
    state = MapState()
    e1 = map_message(
        {
            "type": "stream_event",
            "api_message_id": "msg_multi",
            "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "part1part2"}},
        },
        "t1",
        state,
    )
    e2 = map_message(
        {
            "type": "assistant",
            "message": {
                "id": "msg_multi",
                "model": "claude-haiku-5-5",
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "part1"},
                    {"type": "text", "text": "part2"},
                ],
            },
        },
        "t1",
        state,
    )
    assert "".join(e.data["text"] for e in e1 + e2 if e.kind == "text") == "part1part2"


class _StubClaudeClient:
    def __init__(self, messages: list[Any], *, end_exc: Exception | None = None) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        for m in messages:
            self._queue.put_nowait(m)
        self._end_exc = end_exc
        self.queries: list[tuple[Any, str]] = []
        self.interrupt_calls = 0
        self.disconnected = False
        self._query = self

    def push(self, msg: Any) -> None:
        self._queue.put_nowait(msg)

    def finish(self, exc: Exception | None = None) -> None:
        self._end_exc = exc
        self._queue.put_nowait(None)

    async def receive_messages(self):
        while True:
            item = await self._queue.get()
            if item is None:
                if self._end_exc is not None:
                    raise self._end_exc
                return
            yield item

    async def query(self, prompt: Any, session_id: str = "default") -> None:
        self.queries.append((prompt, session_id))

    async def interrupt(self) -> None:
        self.interrupt_calls += 1

    async def get_context_usage(self) -> dict[str, Any]:
        return {"totalTokens": 100, "maxTokens": 400000, "model": "claude-haiku-5-5"}

    async def get_server_info(self) -> dict[str, Any]:
        return {"models": [], "commands": []}

    async def disconnect(self) -> None:
        self.disconnected = True


def test_claude_adapter_session_idle_exit_transitions_session_to_failed(tmp_path: Path):
    import asyncio
    from bridge.adapter import AdapterError, Capabilities
    from bridge.adapters.claude import ClaudeAdapterSession
    from bridge.events import Event
    from bridge.manager import Manager

    async def run():
        client = _StubClaudeClient([])
        sessions_created: list[ClaudeAdapterSession] = []

        class _StubAdapter:
            name = "claude"

            def capabilities(self) -> Capabilities:
                return Capabilities(images=True, deny_note=True, app_rules=False)

            async def list_sessions(self, folder: Path):
                return []

            async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit):
                sess = ClaudeAdapterSession(
                    client=client,  # type: ignore[arg-type]
                    harness_session_id=resume_id or "sid-idle",
                    emit=emit,
                    state=MapState(session_id=resume_id or "sid-idle"),
                )
                await sess._emit_locked(Event("options", {"options": []}))
                await sess._emit_locked(Event("commands", {"commands": []}))
                sess._start_reader()
                sessions_created.append(sess)
                return sess

        mgr = Manager(
            data_dir=tmp_path / "data",
            adapters={"claude": _StubAdapter()},  # type: ignore[dict-item]
            rules_path=tmp_path / "data" / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
        )
        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})
        assert session.state == "idle"

        # Child dies unexpectedly while session is idle
        client.finish()
        for _ in range(50):
            if session.state == "failed":
                break
            await asyncio.sleep(0.01)

        assert session.state == "failed"
        recs = session.log.read()
        assert any(r["kind"] == "error" for r in recs)
        assert any(r["kind"] == "turn_done" and r["data"] == {"ended": "failed"} for r in recs)
        with pytest.raises(AdapterError):
            await sessions_created[0].send([{"type": "text", "text": "hi"}], "t2")
        await mgr.stop_all()

    asyncio.run(run())


def test_claude_adapter_session_failed_result_then_exit_does_not_duplicate_turn_done():
    import asyncio
    from bridge.adapters.claude import ClaudeAdapterSession
    from bridge.events import Event

    async def run():
        client = _StubClaudeClient([])
        emitted: list[Event] = []

        async def emit(ev: Event) -> None:
            emitted.append(ev)

        sess = ClaudeAdapterSession(
            client=client,  # type: ignore[arg-type]
            harness_session_id="sid-err",
            emit=emit,
            state=MapState(session_id="sid-err"),
        )
        sess._start_reader()
        try:
            await sess.send([{"type": "text", "text": "hi"}], "t1")
            client.push(
                {
                    "type": "result",
                    "subtype": "error_during_execution",
                    "is_error": True,
                    "session_id": "sid-err",
                    "errors": ["API failed"],
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            client.finish(RuntimeError("Claude Code returned an error result: API failed"))
            assert sess._read_task is not None
            await asyncio.wait_for(sess._read_task, timeout=2.0)

            tds = [e for e in emitted if e.kind == "turn_done"]
            errs = [e for e in emitted if e.kind == "error"]
            assert len(tds) == 1
            assert tds[0].data == {"ended": "failed"}
            assert len(errs) == 1
            assert "API failed" in errs[0].data["message"]
        finally:
            await sess.close()

    asyncio.run(run())


def test_claude_adapter_session_queued_send_and_stale_interrupt_reset():
    import asyncio
    from bridge.adapters.claude import ClaudeAdapterSession
    from bridge.events import Event

    async def run():
        client = _StubClaudeClient([])
        emitted: list[Event] = []

        async def emit(ev: Event) -> None:
            emitted.append(ev)
            if ev.kind == "turn_done" and ev.turn_id == "t1":
                await sess.send([{"type": "text", "text": "queued-turn"}], "t2")

        sess = ClaudeAdapterSession(
            client=client,  # type: ignore[arg-type]
            harness_session_id="sid-q",
            emit=emit,
            state=MapState(session_id="sid-q"),
        )
        sess._start_reader()
        try:
            # Stale interrupt while idle right before a failing turn must not misclassify it as interrupted
            await sess.interrupt()
            await sess.send([{"type": "text", "text": "fail-first"}], "t0")
            client.push(
                {
                    "type": "result",
                    "subtype": "error_during_execution",
                    "is_error": True,
                    "session_id": "sid-q",
                    "errors": ["boom"],
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            for _ in range(50):
                if any(e.kind == "turn_done" and e.turn_id == "t0" for e in emitted):
                    break
                await asyncio.sleep(0.01)
            td0 = next(e for e in emitted if e.kind == "turn_done" and e.turn_id == "t0")
            assert td0.data == {"ended": "failed"}

            # Queued send dispatched from inside turn_done keeps its new turn_id
            await sess.send([{"type": "text", "text": "first"}], "t1")
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": "sid-q",
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            for _ in range(50):
                if len(client.queries) == 3:
                    break
                await asyncio.sleep(0.01)
            assert client.queries == [
                ("fail-first", "sid-q"),
                ("first", "sid-q"),
                ("queued-turn", "sid-q"),
            ]
        finally:
            await sess.close()

    asyncio.run(run())


def test_claude_adapter_session_mid_turn_exit_emits_error_and_failed():
    from bridge.adapter import AdapterError
    from bridge.adapters.claude import ClaudeAdapterSession
    from bridge.events import Event

    async def run():
        client = _StubClaudeClient([])
        emitted: list[Event] = []

        async def emit(ev: Event) -> None:
            emitted.append(ev)

        sess = ClaudeAdapterSession(
            client=client,  # type: ignore[arg-type]
            harness_session_id="sid-crash",
            emit=emit,
            state=MapState(session_id="sid-crash"),
        )
        sess._start_reader()
        try:
            await sess.send([{"type": "text", "text": "boom"}], "t-mid")
            client.finish(RuntimeError("process killed"))
            assert sess._read_task is not None
            await asyncio.wait_for(sess._read_task, timeout=2.0)

            kinds = [e.kind for e in emitted]
            assert kinds == ["error", "turn_done"]
            assert emitted[0].turn_id == "t-mid"
            assert "process killed" in emitted[0].data["message"]
            assert emitted[1].turn_id == "t-mid"
            assert emitted[1].data == {"ended": "failed"}
            with pytest.raises(AdapterError):
                await sess.send([{"type": "text", "text": "again"}], "t-next")
        finally:
            await sess.close()

    asyncio.run(run())


def test_permission_check_status_and_tool_progress_produce_no_error():
    """ON-006: observed Claude auto-mode permission_check_status and tool_progress frames."""
    from claude_agent_sdk import SystemMessage

    state = MapState()
    perm_events = map_message(
        {
            "type": "system",
            "subtype": "permission_check_status",
            "status": "checking",
            "tool_use_id": "tu-1",
            "session_id": "sid-1",
        },
        "t1",
        state,
    )
    assert perm_events == []

    sdk_perm_events = map_message(
        SystemMessage(
            subtype="permission_check_status",
            data={"type": "system", "subtype": "permission_check_status"},
        ),
        "t1",
        state,
    )
    assert sdk_perm_events == []

    prog_events = map_message(
        {
            "type": "tool_progress",
            "tool_use_id": "tu-1",
            "tool_name": "Bash",
            "parent_tool_use_id": None,
            "elapsed_time_seconds": 4.5,
            "session_id": "sid-1",
        },
        "t1",
        state,
    )
    assert prog_events == []


def test_vcs_state_changed_system_message_produces_no_error():
    """ON-012: Claude vcs_state_changed system messages (merge/push) must be ignored cleanly."""
    from claude_agent_sdk import SystemMessage

    state = MapState()
    merge_events = map_message(
        {
            "type": "system",
            "subtype": "vcs_state_changed",
            "kind": "merge",
            "cwd": r"E:\dev\sample_repo",
            "uuid": "b488c472-736a-48df-ba0a-85580b3f023e",
            "session_id": "ef2e1a9e-e7df-4ca4-845a-38a0d0fdc08e",
            "written_at": "2026-12-14T22:23:38.447Z",
        },
        "t1",
        state,
    )
    assert merge_events == []

    push_events = map_message(
        {
            "type": "system",
            "subtype": "vcs_state_changed",
            "kind": "push",
            "branch": "main",
            "cwd": r"E:\dev\sample_repo",
            "session_id": "ef2e1a9e-e7df-4ca4-845a-38a0d0fdc08e",
        },
        "t1",
        state,
    )
    assert push_events == []

    sdk_events = map_message(
        SystemMessage(
            subtype="vcs_state_changed",
            data={"type": "system", "subtype": "vcs_state_changed", "kind": "merge"},
        ),
        "t1",
        state,
    )
    assert sdk_events == []

    # Genuinely unknown system subtypes must remain loud error cards
    unknown_events = map_message(
        {"type": "system", "subtype": "totally_unknown_subtype"},
        "t1",
        state,
    )
    assert len(unknown_events) == 1
    assert unknown_events[0].kind == "error"


def test_session_metadata_and_code_change_published_produce_no_error():
    """ON-021: Claude session_metadata and code_change_published system frames must be ignored cleanly."""
    from claude_agent_sdk import SystemMessage

    state = MapState()
    metadata_payload = {
        "type": "system",
        "subtype": "session_metadata",
        "metadata": {
            "artifacts": [
                {
                    "url": "https://claude.ai/artifact/example-artifact-id",
                    "title": "DemoApp: Interactive Pitch Deck",
                    "kind": "frame",
                    "updated_at": "2026-12-16T21:21:40.081Z",
                }
            ]
        },
        "uuid": "310469eb-cefd-4d56-83a5-593ed4ea41ae",
        "session_id": "2cc716dd-ecf1-4295-8a22-112fe04c4ec8",
        "written_at": "2026-12-16T21:21:40.082Z",
    }
    assert map_message(metadata_payload, "t1", state) == []
    assert (
        map_message(
            SystemMessage(subtype="session_metadata", data=metadata_payload),
            "t1",
            state,
        )
        == []
    )

    published_payload = {
        "type": "system",
        "subtype": "code_change_published",
        "provider": "github",
        "url": "https://github.com/example-org/sample_repo/pull/96",
        "repo": "example-org/sample_repo",
        "identifier": "96",
        "action": "pushed",
        "uuid": "ee35df4e-68cc-40fe-b52d-520eb7fbc4a7",
        "session_id": "447045c8-b9c2-4608-86bc-3c16e064619e",
        "written_at": "2026-12-16T23:56:25.493Z",
    }
    assert map_message(published_payload, "t1", state) == []
    assert (
        map_message(
            SystemMessage(subtype="code_change_published", data=published_payload),
            "t1",
            state,
        )
        == []
    )

    # Genuinely unknown system subtypes must remain loud error cards
    unknown_events = map_message(
        {"type": "system", "subtype": "totally_unknown_subtype"},
        "t1",
        state,
    )
    assert len(unknown_events) == 1
    assert unknown_events[0].kind == "error"


def test_session_title_changed_becomes_a_title_event():
    """ON-028: a session_title_changed frame renames the session instead of showing an error."""
    from claude_agent_sdk import SystemMessage

    payload = {
        "type": "system",
        "subtype": "session_title_changed",
        "title": "#1 restore-canary",
        "uuid": "8d3a73dd-fd02-43f9-b496-85d8f0364ef0",
        "session_id": "sid-1",
        "written_at": "2026-12-21T20:54:01.947Z",
    }
    for msg in (payload, SystemMessage(subtype="session_title_changed", data=payload)):
        events = map_message(msg, "t1", MapState(session_id="sid-1"))
        assert [(e.kind, e.data) for e in events] == [("title", {"title": "#1 restore-canary"})]

    # A late frame for the conversation before /clear, and a blank title, change nothing
    assert map_message(payload, "t1", MapState(session_id="sid-2")) == []
    assert map_message({**payload, "title": "  "}, "t1", MapState(session_id="sid-1")) == []


def test_commands_changed_refreshes_the_command_list():
    """ON-028: a commands_changed frame replaces the slash-command list."""
    original = {"models": [{"value": "opus"}], "commands": [{"name": "old", "description": "Old"}]}
    state = MapState(server_info=original, terminal_slash_commands=["doctor"])
    payload = {
        "type": "system",
        "subtype": "commands_changed",
        "commands": [
            {"name": "fleet", "description": "Fleet skill", "argumentHint": "[x]", "source": "user"},
            {"name": "doctor", "description": "Terminal only", "argumentHint": ""},
        ],
    }
    events = map_message(payload, None, state)
    assert [(e.kind, e.data) for e in events] == [
        ("commands", {"commands": [{"name": "fleet", "description": "Fleet skill", "hint": "[x]"}]})
    ]
    assert state.server_info["models"] == original["models"]
    assert original["commands"] == [{"name": "old", "description": "Old"}]  # the SDK's own dict

    # The same list again, or a malformed one, adds nothing to the log
    assert map_message(payload, None, state) == []
    assert map_message({**payload, "commands": None}, None, state) == []


def test_permission_denied_system_message_produces_no_error():
    """ON-028: the failed tool result already shows the denial, so its notice is ignored."""
    payload = {
        "type": "system",
        "subtype": "permission_denied",
        "tool_name": "Bash",
        "tool_use_id": "toolu_1",
        "decision_reason_type": "safetyCheck",
        "message": "Permission for this command was denied.",
    }
    assert map_message(payload, "t1", MapState()) == []


def test_live_session_keeps_changed_commands_and_title_after_slash_turn(tmp_path: Path):
    """ON-028: get_server_info() is frozen at connect, so a slash turn must not restore its list."""
    async def run():
        client = _StubClaudeClient([])
        mgr, created, _turns = _make_stub_claude_manager(tmp_path, client)
        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})
        try:
            client.push(
                {
                    "type": "system",
                    "subtype": "commands_changed",
                    "commands": [{"name": "fresh", "description": "New", "argumentHint": ""}],
                }
            )
            client.push(
                {
                    "type": "system",
                    "subtype": "session_title_changed",
                    "title": "Named by Claude",
                    "session_id": "sid-bg",
                }
            )
            for _ in range(50):
                if session.title == "Named by Claude":
                    break
                await asyncio.sleep(0.01)
            assert session.title == "Named by Claude"
            assert session.title_custom is False
            assert created[0]._last_emitted_title == "Named by Claude"

            await session.send(session.incarnation, [{"type": "text", "text": "/context"}])
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": "sid-bg",
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            for _ in range(50):
                if session.state == "idle":
                    break
                await asyncio.sleep(0.01)
            assert session.state == "idle"

            recs = session.log.read()
            assert [r for r in recs if r["kind"] == "error"] == []
            names = [
                [c["name"] for c in r["data"]["commands"]] for r in recs if r["kind"] == "commands"
            ]
            assert names[-1] == ["fresh"]
            assert len(names) >= 3  # opening list, the change, the slash-turn refresh
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def _make_stub_claude_manager(tmp_path: Path, client: _StubClaudeClient):
    from bridge.adapter import Capabilities
    from bridge.adapters.claude import ClaudeAdapterSession
    from bridge.events import Event
    from bridge.manager import Manager

    sessions_created: list[ClaudeAdapterSession] = []

    class _StubAdapter:
        name = "claude"

        def capabilities(self) -> Capabilities:
            return Capabilities(images=True, deny_note=True, app_rules=False)

        async def list_sessions(self, folder: Path):
            return []

        async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit):
            sess = ClaudeAdapterSession(
                client=client,  # type: ignore[arg-type]
                harness_session_id=resume_id or "sid-bg",
                emit=emit,
                state=MapState(session_id=resume_id or "sid-bg"),
            )
            await sess._emit_locked(Event("options", {"options": []}))
            await sess._emit_locked(Event("commands", {"commands": []}))
            sess._start_reader()
            sessions_created.append(sess)
            return sess

    turns: list[dict[str, Any]] = []
    mgr = Manager(
        data_dir=tmp_path / "data",
        adapters={"claude": _StubAdapter()},  # type: ignore[dict-item]
        rules_path=tmp_path / "data" / "rules.json",
        on_turn=lambda _s, u: turns.append(u),
        on_change=lambda: None,
        on_needs_you=lambda _s: None,
    )
    return mgr, sessions_created, turns


def test_claude_stays_working_while_background_agent_or_session_state_running(tmp_path: Path):
    """ON-003: result with background agent / session_state=running must not flip to DONE prematurely."""
    async def run():
        client = _StubClaudeClient([])
        mgr, _created, turns = _make_stub_claude_manager(tmp_path, client)
        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})

        await session.send(session.incarnation, [{"type": "text", "text": "run bg agent"}])
        assert session.state == "working"

        # Turn 1 spawns a background agent and emits result while still running
        client.push({"type": "system", "subtype": "session_state_changed", "state": "running"})
        client.push(
            {
                "type": "system",
                "subtype": "task_started",
                "task_id": "bg-1",
                "task_type": "local_agent",
                "description": "background reviewer",
                "uuid": "u1",
                "session_id": "sid-bg",
            }
        )
        client.push(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": "sid-bg",
                "model_usage_since_last_result": {"claude-opus-5-5": {"inputTokens": 10, "outputTokens": 5, "costUSD": 0.01}},
                "total_cost_usd": 0.01,
            }
        )
        for _ in range(50):
            if len(turns) == 1:
                break
            await asyncio.sleep(0.01)

        assert len(turns) == 1
        assert session.state == "working"
        assert session.unseen_done is False

        # Task finishes, CLI stays running for follow-up turn
        client.push(
            {
                "type": "system",
                "subtype": "task_notification",
                "task_id": "bg-1",
                "status": "completed",
                "output_file": "",
                "summary": "done",
                "uuid": "u2",
                "session_id": "sid-bg",
            }
        )
        await asyncio.sleep(0.03)
        assert session.state == "working"

        # Follow-up autonomous turn streams text, emits result, then session_state idle
        client.push(
            {
                "type": "stream_event",
                "api_message_id": "m-followup",
                "parent_tool_use_id": None,
                "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Background complete."}},
            }
        )
        client.push(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": "sid-bg",
                "model_usage_since_last_result": {"claude-opus-5-5": {"inputTokens": 20, "outputTokens": 10, "costUSD": 0.02}},
                "total_cost_usd": 0.03,
            }
        )
        for _ in range(50):
            if len(turns) == 2:
                break
            await asyncio.sleep(0.01)
        assert session.state == "working"

        client.push({"type": "system", "subtype": "session_state_changed", "state": "idle"})
        for _ in range(50):
            if session.state == "idle":
                break
            await asyncio.sleep(0.01)

        assert session.state == "idle"
        assert session.unseen_done is True
        recs = session.log.read()
        texts = [r["data"]["text"] for r in recs if r["kind"] == "text"]
        assert "Background complete." in texts
        tds = [r for r in recs if r["kind"] == "turn_done"]
        assert len(tds) == 1
        assert tds[0]["data"] == {"ended": "normal"}
        await mgr.stop_all()

    asyncio.run(run())


def test_claude_task_updated_terminal_status_releases_deferred_done(tmp_path: Path):
    """ON-003: task_updated with terminal patch.status clears inflight task even without session_state_changed."""
    async def run():
        client = _StubClaudeClient([])
        mgr, _created, turns = _make_stub_claude_manager(tmp_path, client)
        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})

        await session.send(session.incarnation, [{"type": "text", "text": "start"}])
        client.push(
            {
                "type": "system",
                "subtype": "task_started",
                "task_id": "bg-2",
                "task_type": "local_agent",
                "description": "worker",
                "uuid": "u1",
                "session_id": "sid-bg",
            }
        )
        client.push(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": "sid-bg",
                "model_usage_since_last_result": {},
                "total_cost_usd": 0.0,
            }
        )
        for _ in range(50):
            if len(turns) == 1:
                break
            await asyncio.sleep(0.01)
        assert session.state == "working"

        client.push(
            {
                "type": "system",
                "subtype": "task_updated",
                "task_id": "bg-2",
                "patch": {"status": "killed"},
            }
        )
        for _ in range(50):
            if session.state == "idle":
                break
            await asyncio.sleep(0.01)
        assert session.state == "idle"
        await mgr.stop_all()

    asyncio.run(run())


def test_claude_autonomous_wakeup_from_idle_transitions_working_then_idle(tmp_path: Path):
    """ON-003: background task wakeup after idle must flip sidebar state back to working."""
    async def run():
        client = _StubClaudeClient([])
        mgr, _created, turns = _make_stub_claude_manager(tmp_path, client)
        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})
        assert session.state == "idle"

        # Autonomous wakeup (e.g. finished background bash command) while Bridge is idle
        client.push({"type": "system", "subtype": "session_state_changed", "state": "running"})
        client.push(
            {
                "type": "stream_event",
                "api_message_id": "m-wake",
                "parent_tool_use_id": None,
                "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Build finished."}},
            }
        )
        for _ in range(50):
            if session.state == "working":
                break
            await asyncio.sleep(0.01)
        assert session.state == "working"

        client.push(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": "sid-bg",
                "model_usage_since_last_result": {"claude-opus-5-5": {"inputTokens": 5, "outputTokens": 5, "costUSD": 0.005}},
                "total_cost_usd": 0.005,
            }
        )
        client.push({"type": "system", "subtype": "session_state_changed", "state": "idle"})
        for _ in range(50):
            if session.state == "idle" and len(turns) == 1:
                break
            await asyncio.sleep(0.01)

        assert session.state == "idle"
        assert session.unseen_done is True
        recs = session.log.read()
        assert any(r["kind"] == "text" and r["data"]["text"] == "Build finished." for r in recs)
        await mgr.stop_all()

    asyncio.run(run())


def test_claude_interrupt_while_deferred_ends_turn_as_interrupted(tmp_path: Path):
    """ON-003: interrupting while waiting on background work does not hang."""
    async def run():
        client = _StubClaudeClient([])
        mgr, _created, turns = _make_stub_claude_manager(tmp_path, client)
        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})

        await session.send(session.incarnation, [{"type": "text", "text": "wait"}])
        client.push({"type": "system", "subtype": "session_state_changed", "state": "running"})
        client.push(
            {
                "type": "system",
                "subtype": "task_started",
                "task_id": "bg-3",
                "task_type": "local_agent",
                "description": "slow agent",
                "uuid": "u1",
                "session_id": "sid-bg",
            }
        )
        client.push(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": "sid-bg",
                "model_usage_since_last_result": {},
                "total_cost_usd": 0.0,
            }
        )
        for _ in range(50):
            if len(turns) == 1:
                break
            await asyncio.sleep(0.01)
        assert session.state == "working"

        await session.interrupt(session.incarnation)
        for _ in range(50):
            if session.state == "idle":
                break
            await asyncio.sleep(0.01)
        assert session.state == "idle"
        tds = [r for r in session.log.read() if r["kind"] == "turn_done"]
        assert len(tds) == 1
        assert tds[0]["data"] == {"ended": "interrupted"}
        await mgr.stop_all()

    asyncio.run(run())


def test_extract_progress_recognizes_tool_progress_status_and_task_progress():
    """ON-010: extract_progress returns ephemeral metadata while map_message stays empty."""
    from claude_agent_sdk import SystemMessage
    from bridge.adapters.claude_map import extract_progress

    state = MapState()

    tp_msg = {
        "type": "tool_progress",
        "tool_use_id": "tu-bash-1",
        "tool_name": "Bash",
        "parent_tool_use_id": "tu-parent",
        "elapsed_time_seconds": 42.5,
        "session_id": "sid-1",
    }
    assert map_message(tp_msg, "t1", state) == []
    tp = extract_progress(tp_msg)
    assert tp == {
        "kind": "tool_progress",
        "tool_use_id": "tu-bash-1",
        "tool_name": "Bash",
        "elapsed_seconds": 42.5,
        "parent_tool_use_id": "tu-parent",
    }

    st_msg = {"type": "system", "subtype": "status", "status": "compacting"}
    assert map_message(st_msg, "t1", state) == []
    assert extract_progress(st_msg) == {"kind": "status", "status": "compacting"}

    st_clear = SystemMessage(subtype="status", data={"type": "system", "subtype": "status", "status": None})
    assert extract_progress(st_clear) == {"kind": "status", "status": None}

    mode_only = {"type": "system", "subtype": "status", "permissionMode": "plan"}
    assert extract_progress(mode_only) is None

    task_msg = {
        "type": "system",
        "subtype": "task_progress",
        "task_id": "task-9",
        "description": "Reviewing git diff",
        "last_tool_name": "Read",
    }
    assert map_message(task_msg, "t1", state) == []
    assert extract_progress(task_msg) == {
        "kind": "task_progress",
        "task_id": "task-9",
        "description": "Reviewing git diff",
        "last_tool_name": "Read",
    }

    assert extract_progress({"type": "rate_limit_event"}) is None


def test_claude_adapter_emits_ephemeral_activity_without_writing_to_eventlog(tmp_path: Path):
    """ON-010: tool_progress reaches Session on_activity callback but never bloats events.jsonl."""
    async def run():
        client = _StubClaudeClient([])
        mgr, _created, _turns = _make_stub_claude_manager(tmp_path, client)
        seen_activity: list[tuple[str, dict[str, Any] | None]] = []
        mgr._on_activity = lambda sess, act: seen_activity.append((sess.session_id, act))

        repo = tmp_path / "repo"
        repo.mkdir()
        session = await mgr.create(repo, "claude", {})

        await session.send(session.incarnation, [{"type": "text", "text": "run slow cmd"}])
        client.push(
            {
                "type": "tool_progress",
                "tool_use_id": "tu-1",
                "tool_name": "Bash",
                "elapsed_time_seconds": 12.0,
            }
        )
        for _ in range(50):
            if any(act and act.get("kind") == "tool_progress" for _sid, act in seen_activity):
                break
            await asyncio.sleep(0.01)

        assert any(
            sid == session.session_id
            and act is not None
            and act.get("kind") == "tool_progress"
            and act.get("tool_name") == "Bash"
            and act.get("elapsed_seconds") == 12.0
            for sid, act in seen_activity
        )

        # Turn completes -> activity automatically cleared
        client.push(
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "session_id": "sid-bg",
                "model_usage_since_last_result": {},
                "total_cost_usd": 0.0,
            }
        )
        for _ in range(50):
            if session.state == "idle":
                break
            await asyncio.sleep(0.01)

        assert seen_activity[-1] == (session.session_id, None)
        # Zero tool_progress entries in events.jsonl
        kinds = {r["kind"] for r in session.log.read()}
        assert "tool_progress" not in kinds
        assert "activity" not in kinds
        await mgr.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize("bad_cost", [float("nan"), float("inf"), float("-inf"), -1.25])
def test_nonfinite_or_negative_cost_usd_becomes_unknown(bad_cost: float):
    """ON-013: non-finite or negative costUSD / total_cost_usd must map to unknown, never poison totals."""
    # 1. model_usage_since_last_result path
    msg_since = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "session_id": "sid-bad",
        "total_cost_usd": bad_cost,
        "model_usage_since_last_result": {
            "claude-opus-5-5": {
                "inputTokens": 100,
                "outputTokens": 20,
                "cacheReadInputTokens": 0,
                "cacheCreationInputTokens": 0,
                "costUSD": bad_cost,
            }
        },
    }
    state1 = MapState(prev_total_cost=0.50)
    ev1 = map_message(msg_since, "t1", state1)
    u1 = next(e for e in ev1 if e.kind == "usage")
    assert u1.data["dollars"] is None
    assert u1.data["dollars_source"] == "unknown"
    assert state1.prev_total_cost == 0.50

    # 2. Cumulative fallback path (SDK ResultMessage without since_last)
    sdk_bad = ResultMessage(
        subtype="success",
        duration_ms=100,
        duration_api_ms=100,
        is_error=False,
        num_turns=1,
        session_id="sid-bad",
        total_cost_usd=bad_cost,
        usage={"input_tokens": 100, "output_tokens": 20},
        model_usage={
            "claude-opus-5-5": {
                "inputTokens": 100,
                "outputTokens": 20,
                "costUSD": bad_cost,
            }
        },
    )
    state2 = MapState(prev_total_cost=0.50)
    ev2 = map_message(sdk_bad, "t2", state2)
    u2 = next(e for e in ev2 if e.kind == "usage")
    assert u2.data["dollars"] is None
    assert u2.data["dollars_source"] == "unknown"
    assert state2.prev_total_cost == 0.50




def test_claude_options_signature_changes_when_the_cli_is_replaced(tmp_path: Path) -> None:
    from bridge.adapters.claude import ClaudeAdapter

    exe = tmp_path / "claude.exe"
    adapter = ClaudeAdapter(cli_path=str(exe))
    assert adapter.options_signature() is None
    exe.write_bytes(b"one")
    first = adapter.options_signature()
    assert first and adapter.options_signature() == first
    exe.write_bytes(b"three")
    assert adapter.options_signature() != first


def test_claude_options_signature_follows_the_npm_package_behind_a_shim(tmp_path: Path) -> None:
    from bridge.adapters.claude import ClaudeAdapter

    shim = tmp_path / "claude.cmd"
    shim.write_text("shim", encoding="utf-8")
    pkg = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "package.json"
    pkg.parent.mkdir(parents=True)
    pkg.write_text('{"version": "2.1.9"}', encoding="utf-8")
    adapter = ClaudeAdapter(cli_path=str(shim))
    first = adapter.options_signature()
    pkg.write_text('{"version": "2.1.10"}', encoding="utf-8")
    assert adapter.options_signature() != first


# ---- background work (ON-039) ----


def _mapped(messages, state=None):
    state = state or MapState()
    return [e for m in messages for e in map_message({"type": "system", **m}, "turn-1", state) if e.kind.startswith("task_")]


def test_background_tasks_from_a_recorded_turn():
    """Claude Code 2.1.356: a command that ends well, one that fails, and a subagent, all three in the background."""
    path = Path(__file__).parent / "fixtures" / "claude" / "background_tasks.jsonl"
    raw = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    state = MapState()
    state.tool_inputs["toolu_01SemMcUoUhHwFtoabATneqx"] = {"command": "sleep 5; echo all good"}
    events = _mapped(raw, state)
    assert [(e.kind, e.data["what"], e.data.get("status")) for e in events] == [
        ("task_started", "command", None), ("task_started", "command", None), ("task_started", "agent", None),
        ("task_ended", "agent", "completed"), ("task_ended", "command", "completed"), ("task_ended", "command", "failed"),
    ]
    first, _, agent, agent_end, good, bad = [e.data for e in events]
    assert first == {
        "task_id": "bsfodfisx", "tool_id": "toolu_01SemMcUoUhHwFtoabATneqx", "what": "command",
        "description": "Sleep 5 seconds then print success message", "background": True, "command": "sleep 5; echo all good",
    }
    assert (agent["tool_id"], agent["description"]) == ("toolu_01VeXSE3C4h7tKVc2UBZayHu", "Count the files")
    assert (agent_end["tool_id"], agent_end["report"]) == (agent["tool_id"], "20")
    assert good["tool_id"] == first["tool_id"] and good["output_file"].endswith("bsfodfisx.output") and good["report"] == ""
    assert bad["summary"].endswith("failed with exit code 3")


def test_a_command_that_outlasts_its_limit_goes_on_in_the_background():
    """Claude Code 2.1.356, recorded: the step's own result comes right after the message that says so."""
    path = Path(__file__).parent / "fixtures" / "claude" / "moved_to_background.jsonl"
    state = MapState()
    state.tool_inputs["toolu_01RHTgfs78dGqkgpPAThUe1X"] = {"command": "ping -n 14 127.0.0.1"}
    events = _mapped([json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()], state)
    assert [(e.kind, e.data.get("background"), e.data.get("status")) for e in events] == [("task_started", False, None), ("task_started", True, None), ("task_ended", None, "completed")]
    assert {e.data["task_id"] for e in events} == {"bxwnzcpa0"} and events[1].data["command"] == "ping -n 14 127.0.0.1"
    assert state.open_tasks == {}


def test_a_moved_command_that_vanishes_ends_too():
    begun = {**_start("a"), "is_backgrounded": False}
    moved = {"subtype": "task_updated", "task_id": "a", "patch": {"is_backgrounded": True}}
    events = _mapped([begun, moved, moved, {"subtype": "background_tasks_changed", "tasks": []}])
    assert [(e.kind, e.data.get("status")) for e in events] == [("task_started", None), ("task_started", None), ("task_ended", "unknown")]


def _start(task_id="a", task_type="local_bash"):
    return {"subtype": "task_started", "task_id": task_id, "tool_use_id": f"tool-{task_id}", "description": "d", "is_backgrounded": True, "task_type": task_type}


def test_a_task_that_vanishes_ends_as_unknown():
    events = _mapped([_start("a"), _start("b"), {"subtype": "background_tasks_changed", "tasks": [{"task_id": "b"}]}, {"subtype": "background_tasks_changed", "tasks": []}])
    assert [(e.data["task_id"], e.data.get("status")) for e in events] == [("a", None), ("b", None), ("a", "unknown"), ("b", "unknown")]


def test_a_task_updated_only_ends_with_its_status():
    events = _mapped([
        _start("a"), {"subtype": "task_updated", "task_id": "a", "patch": {"status": "killed"}}, {"subtype": "background_tasks_changed", "tasks": []},
        {"subtype": "background_tasks_changed", "tasks": []}, {"subtype": "task_notification", "task_id": "a", "status": "stopped"},
    ])
    assert [(e.kind, e.data.get("status")) for e in events] == [("task_started", None), ("task_ended", "stopped")]  # once


# A used-up plan limit, as Claude Code tells it: the event, then a made-up reply of its own, then the failed result.
_LIMIT_SENTENCE = "You've hit your 5-hour limit · resets 3:00pm (Etc/UTC) · out of usage credits"


def _limit_wire(status: str = "rejected", **info: Any) -> dict[str, Any]:
    given = {"status": status, "resetsAt": 1900000000, "rateLimitType": "five_hour", "isUsingOverage": False} | info
    given = {key: value for key, value in given.items() if value is not None}
    return {"type": "rate_limit_event", "rate_limit_info": given, "uuid": "u-1", "session_id": "s-1"}


def _refusal_wire(text: str = _LIMIT_SENTENCE, error: str = "rate_limit", parent: str | None = None) -> dict[str, Any]:
    message = {"id": "m-limit", "role": "assistant", "model": "<synthetic>", "content": [{"type": "text", "text": text}]}
    return {"type": "assistant", "message": message, "parent_tool_use_id": parent, "error": error}


def _failed_wire(text: str = _LIMIT_SENTENCE) -> dict[str, Any]:
    return {"type": "result", "subtype": "success", "is_error": True, "result": text, "session_id": "s-1"}


def _limit_objects() -> list[Any]:
    from claude_agent_sdk import AssistantMessage, RateLimitEvent, RateLimitInfo, TextBlock

    wire = _limit_wire()["rate_limit_info"]
    return [
        RateLimitEvent(RateLimitInfo(status="rejected", resets_at=wire["resetsAt"], rate_limit_type="five_hour", raw=wire), uuid="u-1", session_id="s-1"),
        AssistantMessage(content=[TextBlock(_LIMIT_SENTENCE)], model="<synthetic>", error="rate_limit", message_id="m-limit"),
        ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=True, num_turns=1, session_id="s-1", result=_LIMIT_SENTENCE),
    ]


@pytest.mark.parametrize("messages", [[_limit_wire(), _refusal_wire(), _failed_wire()], _limit_objects()], ids=["dicts", "objects"])
def test_a_used_up_plan_limit_is_said_once_and_without_raw_data(messages):
    events, _ = _map_all(messages, "t1")

    assert [e.kind for e in events] == ["error", "usage", "turn_done"]
    assert events[0].data == {"message": "Your Claude 5-hour limit is used up.", "limit": {"type": "five_hour", "resets_at": 1900000000}}
    assert events[-1].data == {"ended": "failed", "limit": True}


@pytest.mark.parametrize(
    ("info", "message", "limit"),
    [
        ({"rateLimitType": "seven_day"}, "Your Claude weekly limit is used up.", {"type": "seven_day", "resets_at": 1900000000}),
        ({"rateLimitType": "seven_day_opus"}, "Your Claude weekly Opus limit is used up.", {"type": "seven_day_opus", "resets_at": 1900000000}),
        ({"rateLimitType": "overage"}, "Your Claude usage credits are used up.", {"type": "overage", "resets_at": 1900000000}),
        ({"rateLimitType": None}, "Your Claude plan limit is used up.", {"type": None, "resets_at": 1900000000}),
        ({"rateLimitType": ["odd"]}, "Your Claude plan limit is used up.", {"type": None, "resets_at": 1900000000}),
        ({"resetsAt": None}, "Your Claude 5-hour limit is used up.", {"type": "five_hour", "resets_at": None}),
        ({"resetsAt": "soon"}, "Your Claude 5-hour limit is used up.", {"type": "five_hour", "resets_at": None}),
        ({"resetsAt": float("inf")}, "Your Claude 5-hour limit is used up.", {"type": "five_hour", "resets_at": None}),
        ({"isUsingOverage": True}, "Your Claude 5-hour limit is used up. Claude goes on with your usage credits.", {"type": "five_hour", "resets_at": 1900000000}),
    ],
)
def test_the_limit_is_named_and_what_is_missing_is_left_out(info, message, limit):
    events, _ = _map_all([_limit_wire(**info)], "t1")

    assert [(e.kind, e.data) for e in events] == [("error", {"message": message, "limit": limit})]


@pytest.mark.parametrize("status", ["allowed", "allowed_warning"])
def test_a_limit_that_is_only_near_says_nothing(status):
    events, _ = _map_all([_limit_wire(status)], "t1")

    assert events == []


def test_one_limit_is_said_once_a_turn_and_again_in_the_next_turn():
    state = MapState()
    turn = [_limit_wire(), _limit_wire(), _refusal_wire(parent="tool-1"), _refusal_wire(), _failed_wire()]

    for turn_id in ("t1", "t2"):
        events, _ = _map_all(turn, turn_id, state)
        assert [e.kind for e in events] == ["error", "usage", "turn_done"]


@pytest.mark.parametrize(
    ("before", "error"),
    [
        ([], "rate_limit"),  # no plan limit was named: the service holds requests back for another reason
        ([_limit_wire("allowed_warning")], "rate_limit"),
        ([_limit_wire()], "server_error"),
        ([_limit_wire(isUsingOverage=True)], "rate_limit"),
    ],
    ids=["no-limit", "near-limit", "other-error", "on-credits"],
)
def test_other_errors_of_claude_stay(before, error):
    events, _ = _map_all([*before, _refusal_wire("Something else", error), _failed_wire("Something else")], "t1")

    said = [e.data["message"] for e in events if e.kind == "error" and "limit" not in e.data]
    assert said == [f"Claude assistant error: {error}", "Something else"]
    assert [e.data["text"] for e in events if e.kind == "text"] == ["Something else"]
    assert events[-1].data == {"ended": "failed"}


def test_a_turn_that_fails_for_another_reason_after_the_limit_still_says_why():
    events, _ = _map_all([_limit_wire(), _refusal_wire(), _failed_wire("Reached the maximum number of turns")], "t1")

    assert [e.data["message"] for e in events if e.kind == "error"] == ["Your Claude 5-hour limit is used up.", "Reached the maximum number of turns"]
    assert events[-1].data == {"ended": "failed"}


@pytest.mark.parametrize("phase", ["queued", "started", "completed", "cancelled"])
def test_command_lifecycle_says_nothing(phase):
    """Claude Code's note on where a prompt of its queue stands; the SDK's own parser drops it, so there is no object of it."""
    from claude_agent_sdk._internal.message_parser import parse_message

    wire = {"type": "command_lifecycle", "command_uuid": "c-1", "state": phase, "uuid": "u-1", "session_id": "s-1"}

    assert map_message(wire, "t1", MapState()) == []
    assert map_message(wire, None, MapState()) == []
    assert parse_message(wire) is None
