"""Tests for bridge.adapters.agy.AgyAdapter driven against stub ACP child processes (no live agy)."""
from __future__ import annotations

import asyncio
import json
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from bridge.adapter import AdapterError, Capabilities
from bridge.adapters.agy import AgyAdapter
from bridge.events import Event
from bridge.manager import Manager


def _stub_argv(code: str) -> list[str]:
    return [sys.executable, "-u", "-B", "-c", textwrap.dedent(code)]


_COMMON_OPEN_STUB = """
import json, sys

CONFIG_OPTS = [
    {
        "id": "model",
        "name": "Model",
        "category": "model",
        "type": "select",
        "currentValue": "gemini-4-carbon",
        "options": [
            {"value": "gemini-4-carbon", "name": "Gemini 4 Carbon"},
            {"value": "gemini-4-hydrogen", "name": "Gemini 4 Hydrogen"},
        ],
    },
    {
        "id": "thought_level",
        "name": "Thinking Level",
        "category": "thought_level",
        "type": "select",
        "currentValue": "medium",
        "options": [
            {"value": "low", "name": "Low"},
            {"value": "medium", "name": "Medium"},
            {"value": "high", "name": "High"},
        ],
    },
    {
        "id": "mode",
        "name": "Mode",
        "category": "mode",
        "type": "select",
        "currentValue": "default",
        "options": [
            {"value": "default", "name": "Default"},
            {"value": "plan", "name": "Plan"},
        ],
    },
]

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

def apply_config(config_id, value):
    for opt in CONFIG_OPTS:
        if opt["id"] == config_id:
            opt["currentValue"] = value
"""


def _make_manager(tmp_path: Path, adapter: AgyAdapter) -> tuple[Manager, list[dict[str, Any]]]:
    turns: list[dict[str, Any]] = []
    mgr = Manager(
        data_dir=tmp_path / "data",
        adapters={"agy": adapter},
        rules_path=tmp_path / "data" / "rules.json",
        on_turn=lambda _s, usage: turns.append(usage),
        on_change=lambda: None,
        on_needs_you=lambda _s: None,
    )
    return mgr, turns


def test_capabilities_and_list_sessions(tmp_path: Path) -> None:
    adapter = AgyAdapter()
    assert adapter.name == "agy"
    assert adapter.capabilities() == Capabilities(images=True, triage=True, deny_note=False, app_rules=True)
    assert asyncio.run(adapter.list_sessions(tmp_path)) == []


def test_open_with_effort_low_sends_thought_level_config_option(tmp_path: Path) -> None:
    record_file = tmp_path / "seen_calls.jsonl"
    stub = _COMMON_OPEN_STUB + f"""
log_path = {str(record_file)!r}
for line in sys.stdin:
    msg = json.loads(line)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(msg) + "\\n")
    method = msg.get("method")
    if method == "initialize":
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"protocolVersion": 1, "agentInfo": {{"name": "stub", "version": "1.0"}}}}}})
    elif method == "session/new":
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"sessionId": "sid-1", "configOptions": CONFIG_OPTS}}}})
        send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": "sid-1", "update": {{"sessionUpdate": "available_commands_update", "availableCommands": [{{"name": "compact", "description": "Compact"}}]}} }}}})
    elif method == "session/set_config_option":
        apply_config(msg["params"]["configId"], msg["params"]["value"])
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"configOptions": CONFIG_OPTS}}}})
"""

    async def run() -> None:
        events: list[Event] = []

        async def emit(ev: Event) -> None:
            events.append(ev)

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(
            tmp_path,
            {"model": "gemini-4-hydrogen", "effort": "low"},
            None,
            emit,
        )
        try:
            assert sess.harness_session_id == "sid-1"
            kinds = [e.kind for e in events]
            assert "options" in kinds
            assert "commands" in kinds
            last_opts = [e for e in events if e.kind == "options"][-1].data["options"]
            by_name = {o["name"]: o["value"] for o in last_opts}
            assert by_name["model"] == "gemini-4-hydrogen"
            assert by_name["effort"] == "low"
            await sess.set_option("mode", "native-auto")
            changed = [e for e in events if e.kind == "options"][-1].data["options"]
            assert next(o["value"] for o in changed if o["name"] == "mode") == "native-auto"
        finally:
            await sess.close()

        calls = [json.loads(l) for l in record_file.read_text(encoding="utf-8").splitlines()]
        init_call = next(c for c in calls if c.get("method") == "initialize")
        assert init_call["params"]["clientCapabilities"] == {
            "fs": {"readTextFile": False, "writeTextFile": False},
            "terminal": False,
        }
        set_calls = [c["params"] for c in calls if c.get("method") == "session/set_config_option"]
        assert {"sessionId": "sid-1", "configId": "thought_level", "value": "low"} in set_calls
        assert {"sessionId": "sid-1", "configId": "mode", "value": "auto"} in set_calls
        assert {"sessionId": "sid-1", "configId": "model", "value": "gemini-4-hydrogen"} in set_calls

    asyncio.run(run())


def test_ask_question_followed_immediately_by_prompt_reply_leaves_session_waiting(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-q", "configOptions": CONFIG_OPTS}})
    elif method == "session/set_config_option":
        apply_config(msg["params"]["configId"], msg["params"]["value"])
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        # Write ask_question update and prompt reply back-to-back in one flush
        u = {
            "jsonrpc": "2.0",
            "method": "session/update",
            "params": {
                "sessionId": "sid-q",
                "update": {
                    "sessionUpdate": "tool_call",
                    "toolCallId": "call_q1",
                    "name": "ask_question",
                    "args": {
                        "questions": [
                            {"question": "Tabs or spaces?", "options": ["Spaces", "Tabs"], "is_multi_select": False}
                        ]
                    },
                    "status": "pending",
                    "kind": "other",
                    "title": "Run ask_question",
                },
            },
        }
        r = {
            "jsonrpc": "2.0",
            "id": msg["id"],
            "result": {
                "stopReason": "end_turn",
                "usage": {"inputTokens": 100, "outputTokens": 20, "cachedReadTokens": 0, "cachedWriteTokens": 0, "thoughtTokens": 0},
            },
        }
        sys.stdout.write(json.dumps(u) + "\\n" + json.dumps(r) + "\\n")
        sys.stdout.flush()
"""

    async def run() -> None:
        adapter = AgyAdapter(argv=_stub_argv(stub))
        mgr, turns = _make_manager(tmp_path, adapter)
        work = tmp_path / "repo"
        work.mkdir()
        session = await mgr.create(work, "agy", {"model": "gemini-4-hydrogen", "effort": "low"})
        try:
            await session.send(session.incarnation, [{"type": "text", "text": "ask me"}])
            # Wait until turn_done lands in the event log
            for _ in range(100):
                recs = session.log.read()
                if any(r["kind"] == "turn_done" for r in recs):
                    break
                await asyncio.sleep(0.02)
            assert session.state == "waiting"
            assert len(turns) == 1
        finally:
            await session.stop()

    asyncio.run(run())


def test_session_load_marks_replayed_updates_true_and_live_updates_false(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/load":
        sid = msg["params"]["sessionId"]
        # Replay two history chunks before the session/load reply, then a live chunk immediately after
        u1 = {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "old-1"}, "messageId": "m1"}}}
        u2 = {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "old-2"}, "messageId": "m1"}}}
        rep = {"jsonrpc": "2.0", "id": msg["id"], "result": {"configOptions": CONFIG_OPTS}}
        u3 = {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": sid, "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "live-after-load"}, "messageId": "m2"}}}
        sys.stdout.write("\\n".join(json.dumps(x) for x in [u1, u2, rep, u3]) + "\\n")
        sys.stdout.flush()
    elif method == "session/set_config_option":
        apply_config(msg["params"]["configId"], msg["params"]["value"])
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"configOptions": CONFIG_OPTS}})
"""

    async def run() -> None:
        events: list[Event] = []
        live_seen = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "text" and ev.data.get("text") == "live-after-load":
                live_seen.set()

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(tmp_path, {}, "existing-sid-99", emit)
        try:
            await asyncio.wait_for(live_seen.wait(), timeout=5.0)
            text_events = [e for e in events if e.kind == "text"]
            assert [(e.data["text"], e.replayed) for e in text_events] == [
                ("old-1", True),
                ("old-2", True),
                ("live-after-load", False),
            ]
        finally:
            await sess.close()

    asyncio.run(run())


def test_compact_turn_emits_history_cleared_before_turn_done(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-c", "configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-c", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Compacted."}, "messageId": "m1"}}})
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn", "usage": {"inputTokens": 50, "outputTokens": 10, "cachedReadTokens": 0, "cachedWriteTokens": 0, "thoughtTokens": 0}}})
"""

    async def run() -> None:
        events: list[Event] = []
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "turn_done":
                done.set()

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(tmp_path, {}, None, emit)
        try:
            await sess.send([{"type": "text", "text": "/compact"}], "turn-1")
            await asyncio.wait_for(done.wait(), timeout=5.0)
            turn_kinds = [e.kind for e in events if e.turn_id == "turn-1"]
            assert "history_cleared" in turn_kinds
            assert "turn_done" in turn_kinds
            assert turn_kinds.index("history_cleared") < turn_kinds.index("turn_done")
            hc = next(e for e in events if e.kind == "history_cleared")
            assert hc.data == {"how": "compact"}
        finally:
            await sess.close()

    asyncio.run(run())


def test_permission_auto_allow_and_deny_and_fallback_cancel(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-p", "configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        text = msg["params"]["prompt"][0]["text"]
        if text == "tag":
            send({
                "jsonrpc": "2.0",
                "id": "perm-1",
                "method": "session/request_permission",
                "params": {
                    "sessionId": "sid-p",
                    "toolCall": {
                        "toolCallId": "call-tag",
                        "name": "run_command",
                        "args": {"CommandLine": "git tag probe1", "BypassSandbox": True},
                    },
                    "options": [
                        {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
                    ],
                },
            })
        else:
            send({
                "jsonrpc": "2.0",
                "id": "perm-2",
                "method": "session/request_permission",
                "params": {
                    "sessionId": "sid-p",
                    "toolCall": {
                        "toolCallId": "call-push",
                        "name": "run_command",
                        "args": {"CommandLine": "git push", "BypassSandbox": True},
                    },
                    "options": [
                        {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                        {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
                    ],
                },
            })
        ans = json.loads(sys.stdin.readline())
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-p", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": json.dumps(ans["result"])}, "messageId": "m-" + text}}})
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn", "usage": {"inputTokens": 10, "outputTokens": 5, "cachedReadTokens": 0, "cachedWriteTokens": 0, "thoughtTokens": 0}}})
"""

    async def run() -> None:
        adapter = AgyAdapter(argv=_stub_argv(stub))
        mgr, _ = _make_manager(tmp_path, adapter)
        work = tmp_path / "repo"
        work.mkdir()
        session = await mgr.create(work, "agy", {})
        try:
            # 1. git tag outside sandbox -> auto-allowed by default unsandboxed list
            await session.send(session.incarnation, [{"type": "text", "text": "tag"}])
            for _ in range(100):
                if session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()):
                    break
                await asyncio.sleep(0.02)
            assert session.state == "idle"
            recs = session.log.read()
            closed = [r for r in recs if r["kind"] == "request_closed"]
            assert len(closed) == 1
            assert closed[0]["data"]["outcome"] == "allowed"
            assert closed[0]["data"]["by"] == "auto"
            txt = next(r["data"]["text"] for r in recs if r["kind"] == "text")
            assert json.loads(txt) == {"outcome": {"outcome": "selected", "optionId": "allow"}}

            # 2. git push -> waits for operator, then deny sends reject_once optionId
            await session.send(session.incarnation, [{"type": "text", "text": "push"}])
            for _ in range(100):
                if session.state == "waiting":
                    break
                await asyncio.sleep(0.02)
            assert session.state == "waiting"
            open_req = [r for r in session.log.read() if r["kind"] == "request_opened"][-1]["data"]
            await session.answer(
                session.incarnation,
                open_req["request_id"],
                open_req["input_hash"],
                {"allow": False, "note": None},
            )
            for _ in range(100):
                if session.state == "idle":
                    break
                await asyncio.sleep(0.02)
            assert session.state == "idle"
            txt2 = [r["data"]["text"] for r in session.log.read() if r["kind"] == "text"][-1]
            assert json.loads(txt2) == {"outcome": {"outcome": "selected", "optionId": "deny"}}
        finally:
            await session.stop()

    asyncio.run(run())


def test_child_exit_mid_turn_emits_error_and_failed_and_later_calls_raise(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-die", "configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        sys.exit(2)
"""

    async def run() -> None:
        events: list[Event] = []
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "turn_done":
                done.set()

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(tmp_path, {}, None, emit)
        try:
            await sess.send([{"type": "text", "text": "boom"}], "t-die")
            await asyncio.wait_for(done.wait(), timeout=5.0)
            turn_evs = [e for e in events if e.turn_id == "t-die"]
            kinds = [e.kind for e in turn_evs]
            assert "error" in kinds
            assert "turn_done" in kinds
            assert kinds.index("error") < kinds.index("turn_done")
            td = next(e for e in turn_evs if e.kind == "turn_done")
            assert td.data == {"ended": "failed"}

            with pytest.raises(AdapterError):
                await sess.send([{"type": "text", "text": "again"}], "t-2")
            with pytest.raises(AdapterError):
                await sess.interrupt()
            with pytest.raises(AdapterError):
                await sess.set_option("effort", "high")
        finally:
            await sess.close()

    asyncio.run(run())


def test_interrupt_sends_session_cancel_and_emits_unknown_usage_and_interrupted(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
pending_prompt_id = None
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-int", "configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        pending_prompt_id = msg["id"]
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-int", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "1\\n2\\n"}, "messageId": "m1"}}})
    elif method == "session/cancel" and pending_prompt_id is not None:
        send({"jsonrpc": "2.0", "id": pending_prompt_id, "result": {"stopReason": "cancelled"}})
        pending_prompt_id = None
"""

    async def run() -> None:
        events: list[Event] = []
        chunk_seen = asyncio.Event()
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "text":
                chunk_seen.set()
            if ev.kind == "turn_done":
                done.set()

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(tmp_path, {}, None, emit)
        try:
            await sess.send([{"type": "text", "text": "count"}], "t-int")
            # send() must return without waiting for turn_done
            assert not done.is_set()
            await asyncio.wait_for(chunk_seen.wait(), timeout=5.0)
            await sess.interrupt()
            await asyncio.wait_for(done.wait(), timeout=5.0)
            usage = next(e for e in events if e.kind == "usage" and e.turn_id == "t-int")
            assert usage.data["input"] is None
            assert usage.data["dollars_source"] == "unknown"
            td = next(e for e in events if e.kind == "turn_done" and e.turn_id == "t-int")
            assert td.data == {"ended": "interrupted"}
        finally:
            await sess.close()

    asyncio.run(run())


def test_permission_without_matching_option_returns_cancelled_outcome(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-noopt", "configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        send({
            "jsonrpc": "2.0",
            "id": "p-empty",
            "method": "session/request_permission",
            "params": {
                "sessionId": "sid-noopt",
                "toolCall": {"toolCallId": "call-x", "name": "run_command", "args": {"CommandLine": "git push", "BypassSandbox": True}},
                "options": [],
            },
        })
        ans = json.loads(sys.stdin.readline())
        send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-noopt", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": json.dumps(ans["result"])}, "messageId": "m1"}}})
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn"}})
"""

    async def run() -> None:
        events: list[Event] = []
        req_id_holder: list[str] = []
        req_opened = asyncio.Event()
        done = asyncio.Event()

        async def emit(ev: Event) -> None:
            events.append(ev)
            if ev.kind == "request_opened":
                req_id_holder.append(ev.data["request_id"])
                req_opened.set()
            if ev.kind == "turn_done":
                done.set()

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(tmp_path, {}, None, emit)
        try:
            await sess.send([{"type": "text", "text": "push"}], "t-noopt")
            await asyncio.wait_for(req_opened.wait(), timeout=5.0)
            await sess.answer(req_id_holder[0], {"allow": False, "note": None})
            await asyncio.wait_for(done.wait(), timeout=5.0)
            txt = next(e.data["text"] for e in events if e.kind == "text")
            assert json.loads(txt) == {"outcome": {"outcome": "cancelled"}}
        finally:
            await sess.close()

    asyncio.run(run())


def test_unknown_method_malformed_line_and_midsession_set_option_and_queued_send(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
import time
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-misc", "configOptions": CONFIG_OPTS}})
    elif method == "session/set_config_option":
        apply_config(msg["params"]["configId"], msg["params"]["value"])
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        text = msg["params"]["prompt"][0]["text"]
        if text == "first":
            sys.stdout.write("garbage non-json line\\n")
            send({"jsonrpc": "2.0", "method": "weird/notification", "params": {"x": 1}})
            sys.stdout.flush()
            time.sleep(0.15)
            send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-misc", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "reply-1"}, "messageId": "m1"}}})
            send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn", "usage": {"inputTokens": 10, "outputTokens": 2, "cachedReadTokens": 0, "cachedWriteTokens": 0, "thoughtTokens": 0}}})
        else:
            send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-misc", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "reply-" + text}, "messageId": "m2"}}})
            send({"jsonrpc": "2.0", "id": msg["id"], "result": {"stopReason": "end_turn", "usage": {"inputTokens": 10, "outputTokens": 2, "cachedReadTokens": 0, "cachedWriteTokens": 0, "thoughtTokens": 0}}})
"""

    async def run() -> None:
        adapter = AgyAdapter(argv=_stub_argv(stub))
        mgr, turns = _make_manager(tmp_path, adapter)
        work = tmp_path / "repo"
        work.mkdir()
        session = await mgr.create(work, "agy", {})
        try:
            await session.set_option(session.incarnation, "effort", "high")
            assert session.options["effort"] == "high"

            await session.send(session.incarnation, [{"type": "text", "text": "first"}])
            # Queue a second message while first turn is running
            await session.send(session.incarnation, [{"type": "text", "text": "second"}])

            for _ in range(150):
                recs = session.log.read()
                if sum(1 for r in recs if r["kind"] == "turn_done") == 2 and session.state == "idle":
                    break
                await asyncio.sleep(0.02)

            assert session.state == "idle"
            recs = session.log.read()
            assert len(turns) == 2
            texts = [r["data"]["text"] for r in recs if r["kind"] == "text"]
            assert texts == ["reply-1", "reply-second"]
            errs = [r["data"] for r in recs if r["kind"] == "error"]
            assert any(e.get("raw") == "garbage non-json line" for e in errs)
            assert any(
                isinstance(e.get("raw"), dict) and e["raw"].get("method") == "weird/notification"
                for e in errs
            )
        finally:
            await session.stop()

    asyncio.run(run())


def test_interrupt_while_permission_open_cancels_permission_request(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
pending_prompt_id = None
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-perm-int", "configOptions": CONFIG_OPTS}})
    elif method == "session/prompt":
        pending_prompt_id = msg["id"]
        send({
            "jsonrpc": "2.0",
            "id": "perm-int-1",
            "method": "session/request_permission",
            "params": {
                "sessionId": "sid-perm-int",
                "toolCall": {
                    "toolCallId": "call-push-int",
                    "name": "run_command",
                    "args": {"CommandLine": "git push", "BypassSandbox": True},
                },
                "options": [
                    {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
                    {"optionId": "deny", "name": "Deny", "kind": "reject_once"},
                ],
            },
        })
    elif "result" in msg and msg.get("id") == "perm-int-1":
        # Only end the prompt after receiving the permission cancellation reply
        if msg["result"] == {"outcome": {"outcome": "cancelled"}} and pending_prompt_id is not None:
            send({"jsonrpc": "2.0", "id": pending_prompt_id, "result": {"stopReason": "cancelled"}})
            pending_prompt_id = None
"""

    async def run() -> None:
        adapter = AgyAdapter(argv=_stub_argv(stub))
        mgr, _ = _make_manager(tmp_path, adapter)
        work = tmp_path / "repo"
        work.mkdir()
        session = await mgr.create(work, "agy", {})
        try:
            await session.send(session.incarnation, [{"type": "text", "text": "push"}])
            for _ in range(100):
                if session.state == "waiting":
                    break
                await asyncio.sleep(0.02)
            assert session.state == "waiting"

            await session.interrupt(session.incarnation)
            for _ in range(100):
                if session.state == "idle":
                    break
                await asyncio.sleep(0.02)
            assert session.state == "idle"
            recs = session.log.read()
            assert any(r["kind"] == "request_closed" and r["data"]["outcome"] == "lost" for r in recs)
            assert any(r["kind"] == "turn_done" and r["data"] == {"ended": "interrupted"} for r in recs)
        finally:
            await session.stop()

    asyncio.run(run())


def test_session_new_immediate_config_update_not_overwritten(tmp_path: Path) -> None:
    stub = _COMMON_OPEN_STUB + """
for line in sys.stdin:
    msg = json.loads(line)
    method = msg.get("method")
    if method == "initialize":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        rep = {"jsonrpc": "2.0", "id": msg["id"], "result": {"sessionId": "sid-upd", "configOptions": CONFIG_OPTS}}
        apply_config("model", "gemini-4-hydrogen")
        upd = {"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "sid-upd", "update": {"sessionUpdate": "config_option_update", "configOptions": CONFIG_OPTS}}}
        sys.stdout.write(json.dumps(rep) + "\\n" + json.dumps(upd) + "\\n")
        sys.stdout.flush()
"""

    async def run() -> None:
        events: list[Event] = []

        async def emit(ev: Event) -> None:
            events.append(ev)

        adapter = AgyAdapter(argv=_stub_argv(stub))
        sess = await adapter.open(tmp_path, {}, None, emit)
        try:
            # Give any trailing notification a tick to arrive
            await asyncio.sleep(0.05)
            last_opts = [e for e in events if e.kind == "options"][-1].data["options"]
            model_opt = next(o for o in last_opts if o["name"] == "model")
            assert model_opt["value"] == "gemini-4-hydrogen"
        finally:
            await sess.close()

    asyncio.run(run())




def test_native_auto_is_distinct_from_legacy_bridge_auto():
    from bridge.adapters.agy import _normalise_agy_mode
    from bridge.adapters.agy_map import options_from_session

    mode, = options_from_session({"configOptions": [
        {"id": "mode", "currentValue": "auto", "options": [{"value": "auto"}]}
    ]})
    assert mode["choices"] == [{"value": "native-auto", "label": "Native Auto"}]
    assert mode["value"] == "native-auto"
    assert _normalise_agy_mode(mode["value"]) == "auto"
    assert _normalise_agy_mode("auto") == "default"


@pytest.mark.parametrize(
    "offered, chosen, resume, told",
    [
        (["default", "auto", "plan"], None, None, ["auto"]),
        (["default", "plan"], None, None, []),
        (["default", "auto", "plan"], None, "sid-1", []),
        (["default", "auto", "plan"], "plan", None, ["plan"]),
        (["default", "auto", "plan"], "default", None, ["default"]),
    ],
)
def test_a_new_chat_without_a_mode_begins_in_native_auto_where_it_is_offered(tmp_path, offered, chosen, resume, told):
    record = tmp_path / "calls.jsonl"
    stub = f"""
import json, sys
options = [{{"id": "mode", "name": "Mode", "currentValue": "default", "options": [{{"value": v, "name": v}} for v in {offered!r}]}}]
for line in sys.stdin:
    msg = json.loads(line)
    with open({str(record)!r}, "a", encoding="utf-8") as f: f.write(line)
    if "id" in msg:
        print(json.dumps({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"sessionId": "sid-1", "configOptions": options}}}}), flush=True)
"""

    async def run() -> None:
        async def emit(_ev: Event) -> None:
            pass

        session = await AgyAdapter(argv=_stub_argv(stub)).open(tmp_path, {"mode": chosen} if chosen else {}, resume, emit)
        await session.close()

    asyncio.run(run())
    calls = [json.loads(line) for line in record.read_text(encoding="utf-8").splitlines()]
    assert [c["params"]["value"] for c in calls if c["method"] == "session/set_config_option"] == told


def test_cli_replacement_refreshes_the_cached_mode_list(tmp_path):
    program = tmp_path / "agy"
    adapter = AgyAdapter(argv=[str(program), "acp"])
    assert adapter.options_signature() is None
    program.write_bytes(b"older")
    old = adapter.options_signature()
    program.write_bytes(b"new with native auto")
    assert old and old != adapter.options_signature()
