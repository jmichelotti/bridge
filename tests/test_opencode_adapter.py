"""Tests for bridge.adapters.opencode driven against stub ACP children (no live opencode)."""
from __future__ import annotations

import asyncio
import json
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from bridge.adapter import AdapterError, Capabilities
from bridge.adapters import opencode as opencode_mod
from bridge.adapters.acp import AcpClient
from bridge.adapters.held import HeldClient
from bridge.adapters.opencode import OpencodeAdapter
from bridge.adapters.opencode_config import ASK_PATTERNS, HELPER_ENV, HELPER_RULES, ConfigError, build_launch_config
from bridge.events import Event

FIXTURES = Path(__file__).parent / "fixtures" / "opencode"

RESOLVED: dict[str, Any] = {
    "agent": {
        "build": {"model": "opencode-go/deepseek-v4.1-flash", "permission": {}},
        "plan": {"permission": {}},
    },
    "mcp": {},
}

GO_MODEL = "opencode-go/deepseek-v4.1-flash"


def _stub_argv(code: str) -> list[str]:
    return [sys.executable, "-u", "-B", "-c", textwrap.dedent(code)]


@pytest.fixture(autouse=True)
def _clean_opencode_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENCODE_CONFIG_CONTENT", raising=False)
    monkeypatch.delenv("OPENCODE_PERMISSION", raising=False)


# A hand-written opencode-shaped ACP child. Every message it receives is appended to LOG;
# its first LOG record is the OPENCODE_CONFIG_CONTENT it was launched with.
_OC_PREAMBLE = """
import json, os, sys

CONFIG_OPTS = [
    {"id": "model", "name": "Model", "category": "model", "type": "select",
     "currentValue": "opencode-go/deepseek-v4.1-flash",
     "options": [{"value": "opencode-go/deepseek-v4.1-flash", "name": "OpenCode Go/DeepSeek V4.1 Flash"},
                 {"value": "opencode-go/glm-5.3-flash", "name": "OpenCode Go/GLM 5.3 Flash"},
                 {"value": "zen/other-model", "name": "Zen/Other"}]},
    {"id": "effort", "name": "Effort", "category": "thought_level", "type": "select",
     "currentValue": "default",
     "options": [{"value": "low", "name": "low"}, {"value": "high", "name": "high"},
                 {"value": "default", "name": "default"}]},
    {"id": "mode", "name": "Mode", "category": "mode", "type": "select", "currentValue": "build",
     "options": [{"value": "build", "name": "build"}, {"value": "plan", "name": "plan"}]},
]
SESSIONS = []
RESUME_CAP = True
REJECT = set()
SID = "ses_new"

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

def rec(obj):
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj) + "\\n")

rec({"env": os.environ.get("OPENCODE_CONFIG_CONTENT"),
     "helper_env": {k: v for k, v in os.environ.items() if k.startswith("OPENCODE_") and k != "OPENCODE_CONFIG_CONTENT"},
     "path_set": any(k.upper() == "PATH" for k in os.environ)})

def reply(msg, result):
    send({"jsonrpc": "2.0", "id": msg["id"], "result": result})

def error(msg, code, message):
    send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": code, "message": message}})

def update(upd):
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": SID, "update": upd}})

def text(t, mid="msg_1"):
    update({"sessionUpdate": "agent_message_chunk", "messageId": mid, "content": {"type": "text", "text": t}})

def cost(amount, used=1000):
    update({"sessionUpdate": "usage_update", "used": used, "size": 1000000,
            "cost": {"amount": amount, "currency": "USD"}})

def common(msg):
    m = msg.get("method")
    if m == "initialize":
        caps = {"loadSession": True, "sessionCapabilities": {"list": {}}}
        if RESUME_CAP:
            caps["sessionCapabilities"]["resume"] = {}
        reply(msg, {"protocolVersion": 1, "agentCapabilities": caps,
                    "agentInfo": {"name": "OpenCode", "version": "stub"}})
        return True
    if m == "session/new":
        reply(msg, {"sessionId": SID, "configOptions": CONFIG_OPTS})
        update({"sessionUpdate": "available_commands_update",
                "availableCommands": [{"name": "init", "description": "guided AGENTS.md setup"}]})
        return True
    if m == "session/set_config_option":
        cid, val = msg["params"]["configId"], msg["params"]["value"]
        if val in REJECT:
            error(msg, -32602, "Invalid params")
            return True
        for opt in CONFIG_OPTS:
            if opt["id"] == cid:
                opt["currentValue"] = val
        reply(msg, {"configOptions": CONFIG_OPTS})
        return True
    if m == "session/list":
        reply(msg, {"sessions": SESSIONS})
        return True
    return False

def messages():
    while True:
        line = sys.stdin.readline()
        if not line:
            rec({"eof": True})
            return
        msg = json.loads(line)
        rec(msg)
        yield msg
"""


def _oc_stub(log: Path, body: str, prelude: str = "") -> list[str]:
    code = f"LOG = {str(log)!r}\n" + _OC_PREAMBLE + textwrap.dedent(prelude) + textwrap.dedent(body)
    return [sys.executable, "-u", "-B", "-c", code]


def _log(log: Path) -> list[dict[str, Any]]:
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def _calls(log: Path, method: str) -> list[dict[str, Any]]:
    return [m for m in _log(log) if m.get("method") == method]


def _stub_env(log: Path) -> dict[str, Any] | None:
    first = _log(log)[0]
    return json.loads(first["env"]) if first["env"] is not None else None


async def _reader(folder: Path, env: Any) -> dict[str, Any]:
    return json.loads(json.dumps(RESOLVED))


def _segments(name: str) -> list[list[dict[str, Any]]]:
    """Split a fixture into one segment per agent reply (the reply ends the segment).

    Notifications that directly follow a reply and only update the command list stay with
    that reply, as opencode sends them right after session/new and session/load.
    """
    lines = [json.loads(l) for l in (FIXTURES / name).read_text(encoding="utf-8").splitlines()]
    segs: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for obj in lines:
        is_reply = "method" not in obj and "id" in obj
        is_cmds = (
            obj.get("method") == "session/update"
            and obj["params"]["update"].get("sessionUpdate") == "available_commands_update"
        )
        if is_cmds and not cur and segs:
            segs[-1].append(obj)
            continue
        cur.append(obj)
        if is_reply:
            segs.append(cur)
            cur = []
    return segs


# Replays fixture segments: each client call (except session/list and set_config_option,
# which it answers itself) gets the next segment, whose closing reply is re-addressed to the
# call's id. A request_permission in a segment waits for Bridge's reply before going on.
_REPLAY_STUB = """
import json, os, sys
SEGS = json.load(open(SEG_PATH, encoding="utf-8"))

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

def rec(obj):
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj) + "\\n")

rec({"env": os.environ.get("OPENCODE_CONFIG_CONTENT")})

def read_msg():
    line = sys.stdin.readline()
    if not line:
        sys.exit(0)
    msg = json.loads(line)
    rec(msg)
    return msg

idx = 0
config = []
while True:
    msg = read_msg()
    method = msg.get("method")
    if method is None or "id" not in msg:
        continue
    if method == "session/list":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"sessions": []}})
        continue
    if method == "session/set_config_option":
        send({"jsonrpc": "2.0", "id": msg["id"], "result": {"configOptions": config}})
        continue
    seg = SEGS[idx]
    idx += 1
    for obj in seg:
        if "method" not in obj:
            obj = dict(obj, id=msg["id"])
            res = obj.get("result")
            if isinstance(res, dict) and "configOptions" in res:
                config = res["configOptions"]
            send(obj)
        elif obj["method"] == "session/request_permission":
            send(obj)
            while True:
                ans = read_msg()
                if ans.get("id") == obj["id"] and "method" not in ans:
                    break
        else:
            send(obj)
"""


def _replay_stub(tmp_path: Path, segs: list[list[dict[str, Any]]]) -> tuple[list[str], Path]:
    seg_path = tmp_path / "segments.json"
    seg_path.write_text(json.dumps(segs), encoding="utf-8")
    log = tmp_path / "replay_log.jsonl"
    code = f"SEG_PATH = {str(seg_path)!r}\nLOG = {str(log)!r}\n" + _REPLAY_STUB
    return [sys.executable, "-u", "-B", "-c", code], log


class _Recorder:
    def __init__(self) -> None:
        self.events: list[Event] = []
        self._waiters: list[tuple[Any, asyncio.Event]] = []

    async def emit(self, ev: Event) -> None:
        self.events.append(ev)
        for pred, flag in self._waiters:
            if pred(ev):
                flag.set()

    async def wait_for(self, pred: Any, timeout: float = 10.0) -> Event:
        for ev in self.events:
            if pred(ev):
                return ev
        flag = asyncio.Event()
        self._waiters.append((pred, flag))
        try:
            await asyncio.wait_for(flag.wait(), timeout)
        finally:
            self._waiters.remove((pred, flag))
        return next(ev for ev in self.events if pred(ev))

    def turn(self, turn_id: str) -> list[Event]:
        """Without the list of commands: the stub sends it after it has opened the session, so it may land in the first turn."""
        return [e for e in self.events if e.turn_id == turn_id and e.kind != "commands"]

    def kinds(self, turn_id: str) -> list[str]:
        return [e.kind for e in self.turn(turn_id)]


def _turn_done(turn_id: str) -> Any:
    return lambda e: e.kind == "turn_done" and e.turn_id == turn_id


# ---------------------------------------------------------------------------


def test_capabilities_and_list_sessions(tmp_path: Path) -> None:
    adapter = OpencodeAdapter(["opencode", "acp"], config_reader=_reader)
    assert adapter.name == "opencode"
    assert adapter.capabilities() == Capabilities(images=True, triage=True, deny_note=False, app_rules=False, helper_kinds=frozenset({"folder", "web", "work"}))
    assert asyncio.run(adapter.list_sessions(tmp_path)) == []


def test_open_new_applies_options_in_order(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        common(msg)
    """)
    seen_env: list[dict[str, str]] = []

    async def reader(folder: Path, env: Any) -> dict[str, Any]:
        seen_env.append(dict(env))
        assert folder == tmp_path
        return json.loads(json.dumps(RESOLVED))

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=reader)
        sess = await adapter.open(
            tmp_path,
            {"mode": "plan", "effort": "high", "model": "opencode-go/glm-5.3-flash", "tools": ""},
            None,
            rec.emit,
        )
        try:
            assert sess.harness_session_id == "ses_new"
            opts = [e for e in rec.events if e.kind == "options"][-1].data["options"]
            assert {o["name"]: o["value"] for o in opts} == {
                "model": "opencode-go/glm-5.3-flash", "effort": "high", "mode": "plan",
            }
            cmds = await rec.wait_for(lambda e: e.kind == "commands" and any(
                c["name"] == "init" for c in e.data["commands"]))
            assert any(c["name"] == "compact" for c in cmds.data["commands"])
        finally:
            await sess.close()

        init = _calls(log, "initialize")[0]["params"]
        assert init["clientCapabilities"] == {
            "fs": {"readTextFile": False, "writeTextFile": False},
            "terminal": False,
        }
        new = _calls(log, "session/new")[0]["params"]
        assert new == {"cwd": str(tmp_path), "mcpServers": []}
        sets = [c["params"] for c in _calls(log, "session/set_config_option")]
        assert sets == [
            {"sessionId": "ses_new", "configId": "model", "value": "opencode-go/glm-5.3-flash"},
            {"sessionId": "ses_new", "configId": "effort", "value": "high"},
            {"sessionId": "ses_new", "configId": "mode", "value": "plan"},
        ]
        expected = build_launch_config(
            RESOLVED, mode="plan", instructions_path=None, tools=None,
            inherited=None, opencode_permission_set=False,
        )
        assert _stub_env(log) == expected.content
        assert _stub_env(log) == {"permission": {"bash": ASK_PATTERNS}}
        assert _log(log)[0]["path_set"] is True
        # The resolved config is read with Bridge's own env, before Bridge's overlay.
        assert "OPENCODE_CONFIG_CONTENT" not in seen_env[0]
        assert any(k.upper() == "PATH" for k in seen_env[0])

    asyncio.run(run())


def test_open_refused_when_config_unreadable(tmp_path: Path) -> None:
    marker = tmp_path / "started.txt"
    stub = _stub_argv(f"open({str(marker)!r}, 'w').write('started')\n")

    async def reader(folder: Path, env: Any) -> dict[str, Any]:
        raise ConfigError("x")

    async def run() -> None:
        adapter = OpencodeAdapter(stub, config_reader=reader)
        with pytest.raises(AdapterError) as info:
            await adapter.open(tmp_path, {}, None, _Recorder().emit)
        assert str(info.value) == "x"

    asyncio.run(run())
    assert not marker.exists()


def test_blueprint_instructions_file_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        common(msg)
    """)
    data_dir = tmp_path / "data"
    work = tmp_path / "repo"
    work.mkdir()
    monkeypatch.setenv("OPENCODE_CONFIG_CONTENT", '{"instructions": ["C:/operator/rules.md"]}')
    seen_env: list[dict[str, str]] = []

    async def reader(folder: Path, env: Any) -> dict[str, Any]:
        seen_env.append(dict(env))
        return json.loads(json.dumps(RESOLVED))

    async def run() -> None:
        adapter = OpencodeAdapter(stub, data_dir=data_dir, config_reader=reader)
        sess = await adapter.open(
            work,
            {"append_system_prompt": "Be terse.\nAlways cite files.", "tools": " Read, Grep ,Glob"},
            None,
            _Recorder().emit,
        )
        await sess.close()

    asyncio.run(run())

    files = list((data_dir / "opencode" / "instructions").glob("*.md"))
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8") == "Be terse.\nAlways cite files."
    env = _stub_env(log)
    assert env is not None
    assert env["instructions"] == ["C:/operator/rules.md", str(files[0])]
    expected = build_launch_config(
        RESOLVED, mode=None, instructions_path=files[0], tools=["Read", "Grep", "Glob"],
        inherited='{"instructions": ["C:/operator/rules.md"]}', opencode_permission_set=False,
    )
    assert env == expected.content
    assert env["permission"]["edit"] == "deny"
    assert "read" not in env["permission"]
    # The reader sees the operator's inherited overlay, not Bridge's.
    assert seen_env[0]["OPENCODE_CONFIG_CONTENT"] == '{"instructions": ["C:/operator/rules.md"]}'
    # Nothing written into the session folder; set_config_option never gets blueprint keys.
    assert list(work.iterdir()) == []
    # Only the checked agent is set at open; the prompt and tool list are never forwarded.
    assert [c["params"] for c in _calls(log, "session/set_config_option")] == [
        {"sessionId": "ses_new", "configId": "mode", "value": "build"}
    ]


def test_blueprint_instructions_need_data_dir(tmp_path: Path) -> None:
    marker = tmp_path / "started.txt"
    stub = _stub_argv(f"open({str(marker)!r}, 'w').write('started')\n")

    async def run() -> None:
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        with pytest.raises(AdapterError) as info:
            await adapter.open(tmp_path, {"append_system_prompt": "hi"}, None, _Recorder().emit)
        assert str(info.value) == "blueprint instructions need Bridge's data folder"

    asyncio.run(run())
    assert not marker.exists()


def test_blueprint_tool_list_refused_names_item(tmp_path: Path) -> None:
    marker = tmp_path / "started.txt"
    stub = _stub_argv(f"open({str(marker)!r}, 'w').write('started')\n")

    async def run() -> None:
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        with pytest.raises(AdapterError, match="Edit"):
            await adapter.open(tmp_path, {"tools": "Read,Edit"}, None, _Recorder().emit)

    asyncio.run(run())
    assert not marker.exists()


def test_resume_uses_session_resume_no_replay(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    total = 0.5
    for msg in messages():
        if common(msg):
            continue
        m = msg.get("method")
        if m == "session/resume":
            reply(msg, {"configOptions": CONFIG_OPTS})
        elif m == "session/prompt":
            total += 0.25
            text("ok")
            cost(total)
            reply(msg, {"stopReason": "end_turn", "usage": {"inputTokens": 5, "outputTokens": 1}})
    """, prelude='SID = "ses_old"\n')

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {"effort": "low"}, "ses_old", rec.emit)
        try:
            assert sess.harness_session_id == "ses_old"
            assert not any(e.replayed for e in rec.events)
            await sess.send([{"type": "text", "text": "one"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            await sess.send([{"type": "text", "text": "two"}], "t2")
            await rec.wait_for(_turn_done("t2"))
            u1 = next(e for e in rec.turn("t1") if e.kind == "usage").data
            u2 = next(e for e in rec.turn("t2") if e.kind == "usage").data
            # First turn after a resume has no baseline; the next one is exact.
            assert u1["dollars"] is None and u1["dollars_source"] == "unknown"
            assert u1["model"] == GO_MODEL
            assert u1["input"] is None
            assert u2["dollars"] == pytest.approx(0.25)
            assert u2["dollars_source"] == "subscription"
        finally:
            await sess.close()

        assert _calls(log, "session/resume")[0]["params"] == {
            "sessionId": "ses_old", "cwd": str(tmp_path), "mcpServers": [],
        }
        assert _calls(log, "session/load") == []
        assert _calls(log, "session/new") == []
        sets = [c["params"] for c in _calls(log, "session/set_config_option")]
        assert sets == [{"sessionId": "ses_old", "configId": "effort", "value": "low"}]

    asyncio.run(run())


_LOAD_BODY = """
for msg in messages():
    if common(msg):
        continue
    m = msg.get("method")
    if m == "session/resume":
        error(msg, RESUME_CODE, "resume failed")
    elif m == "session/load":
        update({"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "earlier"}})
        text("earlier answer", "msg_old")
        reply(msg, {"configOptions": CONFIG_OPTS})
        text("live after load", "msg_live")
"""


@pytest.mark.parametrize(
    ("resume_cap", "resume_code", "loads"),
    [(True, -32601, True), (False, -32601, True), (True, -32002, False)],
)
def test_resume_falls_back_to_load_only_on_method_not_found(
    tmp_path: Path, resume_cap: bool, resume_code: int, loads: bool
) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(
        log, _LOAD_BODY,
        prelude=f'SID = "ses_old"\nRESUME_CAP = {resume_cap}\nRESUME_CODE = {resume_code}\n',
    )

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        if not loads:
            with pytest.raises(AdapterError, match="resume failed"):
                await adapter.open(tmp_path, {}, "ses_old", rec.emit)
            assert _calls(log, "session/load") == []
            return
        sess = await adapter.open(tmp_path, {}, "ses_old", rec.emit)
        try:
            await rec.wait_for(lambda e: e.kind == "text" and e.data["text"] == "live after load")
            replayed = [e for e in rec.events if e.replayed]
            assert [e.kind for e in replayed] == ["user_message", "text"]
            assert replayed[1].data["text"] == "earlier answer"
            live = [e for e in rec.events if not e.replayed]
            assert "options" in [e.kind for e in live]
            assert any(e.kind == "text" and e.data["text"] == "live after load" for e in live)
            assert sess.harness_session_id == "ses_old"
        finally:
            await sess.close()
        assert _calls(log, "session/load")[0]["params"] == {
            "sessionId": "ses_old", "cwd": str(tmp_path), "mcpServers": [],
        }
        assert bool(_calls(log, "session/resume")) is resume_cap

    asyncio.run(run())


def test_streaming_tool_permission_allow_and_deny(tmp_path: Path) -> None:
    tools = _segments("tools.jsonl")
    perm = _segments("permission.jsonl")
    # initialize, session/new, the tools turn, then the permission fixture's two turns.
    argv, log = _replay_stub(tmp_path, [tools[0], tools[1], tools[2], perm[2], perm[3]])

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(argv, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "read, edit, git status"}], "t1")
            await rec.wait_for(_turn_done("t1"))

            await sess.send([{"type": "text", "text": "summarise outside1"}], "t2")
            req = await rec.wait_for(lambda e: e.kind == "request_opened" and e.turn_id == "t2")
            assert req.data["tool"]["name"] == "read"
            assert req.data["tool"]["path"].endswith("outside1.txt")
            await sess.answer(req.data["request_id"], {"allow": True})
            await rec.wait_for(_turn_done("t2"))

            await sess.send([{"type": "text", "text": "summarise outside2"}], "t3")
            req3 = await rec.wait_for(lambda e: e.kind == "request_opened" and e.turn_id == "t3")
            await sess.answer(req3.data["request_id"], {"allow": False})
            await rec.wait_for(_turn_done("t3"))
        finally:
            await sess.close()

        t1 = [e for e in rec.turn("t1") if e.kind not in ("text", "thinking")]
        read_id = "call_3ebbf37b29c04ec98ee96ef7"
        edit_id = "call_791e70c54be643ae8cc8a239"
        bash_id = "call_1031b0f18d3e4fb398594222"
        tool_seq = [(e.kind, e.data["tool_id"]) for e in t1 if e.kind.startswith("tool_")]
        starts = [tid for kind, tid in tool_seq if kind == "tool_started"]
        assert starts == [read_id, edit_id, bash_id]
        for tid in (read_id, edit_id, bash_id):
            mine = [k for k, t in tool_seq if t == tid]
            assert mine[0] == "tool_started" and mine[-1] == "tool_updated"
            assert mine.count("tool_started") == 1
        # Each tool's updates come after its own start and before the next tool starts.
        assert tool_seq.index(("tool_started", edit_id)) > max(
            i for i, (_, t) in enumerate(tool_seq) if t == read_id)
        bash_start = next(e for e in t1 if e.kind == "tool_started" and e.data["tool_id"] == bash_id)
        assert bash_start.data["input"]["command"] == "git status --short"
        assert bash_start.data["shape"] == "command"
        assert [e.kind for e in t1][-3:] == ["context", "usage", "turn_done"]
        usage1 = next(e for e in t1 if e.kind == "usage").data
        assert usage1["dollars"] == pytest.approx(0.004043064)
        assert usage1["dollars_source"] == "subscription"
        assert usage1["model"] == GO_MODEL
        assert next(e for e in t1 if e.kind == "turn_done").data == {"ended": "normal"}

        t2 = rec.kinds("t2")
        assert t2.index("request_opened") < t2.index("turn_done")
        t3_status = [e.data["status"] for e in rec.turn("t3") if e.kind == "tool_updated"]
        assert t3_status[-1] == "failed"

        replies = [m for m in _log(log) if "result" in m and "outcome" in (m["result"] or {})]
        assert [r["result"] for r in replies] == [
            {"outcome": {"outcome": "selected", "optionId": "once"}},
            {"outcome": {"outcome": "selected", "optionId": "reject"}},
        ]
        assert [r["id"] for r in replies] == [0, 1]

    asyncio.run(run())


def test_interrupt_cancels_open_permission_then_session_cancel(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    prompt = None
    got_cancel = False
    got_answer = False
    for msg in messages():
        if common(msg):
            continue
        m = msg.get("method")
        if m == "session/prompt":
            prompt = msg
            cost(0.01)
            update({"sessionUpdate": "tool_call", "toolCallId": "call_b", "title": "bash",
                    "kind": "execute", "status": "pending", "rawInput": {"cwd": "C:/x"}})
            send({"jsonrpc": "2.0", "id": 7, "method": "session/request_permission", "params": {
                "sessionId": SID,
                "toolCall": {"toolCallId": "call_b", "title": "git push", "kind": "execute",
                             "status": "pending", "rawInput": {"command": "git push"}},
                "options": [{"optionId": "once", "kind": "allow_once", "name": "Allow once"},
                            {"optionId": "always", "kind": "allow_always", "name": "Always allow"},
                            {"optionId": "reject", "kind": "reject_once", "name": "Reject"}]}})
        elif m == "session/cancel":
            got_cancel = True
        elif msg.get("id") == 7 and "result" in msg:
            got_answer = True
        if got_cancel and got_answer and prompt is not None:
            update({"sessionUpdate": "usage_update", "used": 0, "size": 1000000,
                    "cost": {"amount": 0.01, "currency": "USD"}})
            reply(prompt, {"stopReason": "cancelled", "usage": {"inputTokens": 0, "outputTokens": 0}})
            prompt = None
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "push it"}], "t1")
            req = await rec.wait_for(lambda e: e.kind == "request_opened")
            assert req.data["tool"] == {
                "name": "bash", "shape": "command", "command": "git push",
                "raw": {"command": "git push"},
            }
            await sess.interrupt()
            done = await rec.wait_for(_turn_done("t1"))
            assert done.data == {"ended": "interrupted"}
            usage = next(e for e in rec.turn("t1") if e.kind == "usage").data
            assert usage["dollars"] is None
            assert usage["dollars_source"] == "unknown"
            # The post-cancel usage_update (used: 0) is not a real context reading.
            assert rec.kinds("t1").count("context") == 1
            with pytest.raises(AdapterError):
                await sess.answer(req.data["request_id"], {"allow": True})
        finally:
            await sess.close()

        order = [
            "answer" if m.get("id") == 7 and "result" in m else m.get("method")
            for m in _log(log)
            if m.get("id") == 7 or m.get("method") == "session/cancel"
        ]
        assert order == ["answer", "session/cancel"]
        answer = next(m for m in _log(log) if m.get("id") == 7 and "result" in m)
        assert answer["result"] == {"outcome": {"outcome": "cancelled"}}

    asyncio.run(run())


def test_compact_prompt_emits_history_cleared(tmp_path: Path) -> None:
    tools = _segments("tools.jsonl")
    compact = _segments("compact.jsonl")
    argv, _ = _replay_stub(tmp_path, [tools[0], tools[1], compact[2]])

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(argv, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "/compact"}], "t1")
            await rec.wait_for(_turn_done("t1"))
        finally:
            await sess.close()
        kinds = rec.kinds("t1")
        assert kinds[-3:] == ["usage", "history_cleared", "turn_done"]
        cleared = next(e for e in rec.turn("t1") if e.kind == "history_cleared")
        assert cleared.data == {"how": "compact"}

    asyncio.run(run())


@pytest.mark.parametrize(
    ("title", "expected"),
    [("Fix the flaky test", "Fix the flaky test"), ("New session - 2026-12-20T10:00:00", None)],
)
def test_title_from_session_list_after_first_turn(
    tmp_path: Path, title: str, expected: str | None
) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            text("done")
            reply(msg, {"stopReason": "end_turn"})
    """, prelude=f"""
SESSIONS = [
    {{"sessionId": "ses_other", "cwd": "C:/x", "title": "Someone else"}},
    {{"sessionId": "ses_new", "cwd": "C:/x", "title": {title!r}}},
]
""")

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "hi"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            for _ in range(100):
                if _calls(log, "session/list"):
                    break
                await asyncio.sleep(0.02)
            await sess.send([{"type": "text", "text": "again"}], "t2")
            await rec.wait_for(_turn_done("t2"))
            await asyncio.sleep(0.1)
        finally:
            await sess.close()
        lists = _calls(log, "session/list")
        assert [c["params"] for c in lists] == [{"cwd": str(tmp_path)}]
        titles = [e.data["title"] for e in rec.events if e.kind == "title"]
        assert titles == ([expected] if expected else [])

    asyncio.run(run())


def test_child_exit_mid_turn_emits_error_and_failed(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            update({"sessionUpdate": "tool_call", "toolCallId": "call_r", "title": "read",
                    "kind": "read", "status": "pending", "rawInput": {}})
            sys.exit(3)
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "boom"}], "t1")
            done = await rec.wait_for(_turn_done("t1"))
            assert done.data == {"ended": "failed"}
            kinds = rec.kinds("t1")
            assert kinds == ["tool_started", "usage", "error", "turn_done"]
            usage = rec.turn("t1")[1].data
            assert usage["model"] == GO_MODEL
            assert usage["dollars"] is None
            assert usage["dollars_source"] == "unknown"
            assert usage["input"] is None and usage["output"] is None
            assert "exited" in rec.turn("t1")[2].data["message"]
            with pytest.raises(AdapterError):
                await sess.send([{"type": "text", "text": "again"}], "t2")
            with pytest.raises(AdapterError):
                await sess.interrupt()
            with pytest.raises(AdapterError):
                await sess.set_option("effort", "high")
        finally:
            await sess.close()

    asyncio.run(run())


def test_child_exit_between_turns_emits_no_usage(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            cost(0.1)
            reply(msg, {"stopReason": "end_turn"})
            sys.exit(4)
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "hi"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            await rec.wait_for(lambda e: e.kind == "error" and "exited" in e.data["message"])
            await rec.wait_for(lambda e: e.kind == "turn_done" and e.turn_id is None)
        finally:
            await sess.close()
        usages = [e for e in rec.events if e.kind == "usage"]
        assert len(usages) == 1 and usages[0].turn_id == "t1"
        assert usages[0].data["dollars"] == pytest.approx(0.1)

    asyncio.run(run())


def test_prompt_error_reply_records_unknown_usage(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    n = 0
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            n += 1
            if n == 1:
                cost(0.2)
                error(msg, -32603, "provider exploded")
            else:
                cost(0.35)
                reply(msg, {"stopReason": "end_turn"})
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "one"}], "t1")
            done = await rec.wait_for(_turn_done("t1"))
            assert done.data == {"ended": "failed"}
            assert rec.kinds("t1") == ["context", "usage", "error", "turn_done"]
            u1 = rec.turn("t1")[1].data
            assert u1["model"] == GO_MODEL
            assert u1["dollars"] is None
            assert u1["dollars_source"] == "unknown"
            assert u1["input"] is None
            assert "provider exploded" in rec.turn("t1")[2].data["message"]

            await sess.send([{"type": "text", "text": "two"}], "t2")
            await rec.wait_for(_turn_done("t2"))
            u2 = next(e for e in rec.turn("t2") if e.kind == "usage").data
            # The failed turn's observed total still became the baseline.
            assert u2["dollars"] == pytest.approx(0.15)
            assert u2["dollars_source"] == "subscription"
        finally:
            await sess.close()

    asyncio.run(run())


def test_prompt_error_reply_flushes_held_tool_calls_into_its_own_turn(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    n = 0
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            n += 1
            if n == 1:
                cost(0.2)
                update({"sessionUpdate": "tool_call", "toolCallId": "call_t", "title": "task",
                        "kind": "other", "status": "pending", "rawInput": {}})
                error(msg, -32603, "provider exploded")
            else:
                cost(0.5)
                reply(msg, {"stopReason": "end_turn"})
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "one"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            await sess.send([{"type": "text", "text": "two"}], "t2")
            await rec.wait_for(_turn_done("t2"))
        finally:
            await sess.close()
        assert rec.kinds("t1") == ["context", "tool_started", "usage", "error", "turn_done"]
        started = rec.turn("t1")[1]
        assert started.data["tool_id"] == "call_t" and started.data["name"] == "task"
        assert rec.kinds("t2") == ["context", "usage", "turn_done"]
        # The held task call belonged to the failed turn: turn 2 stays an exact Go turn.
        u2 = next(e for e in rec.turn("t2") if e.kind == "usage").data
        assert u2["dollars"] == pytest.approx(0.3)
        assert u2["dollars_source"] == "subscription"

    asyncio.run(run())


def test_unknown_model_rejected_at_open(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        common(msg)
    """, prelude='REJECT = {"opus"}\n')

    async def run() -> None:
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        with pytest.raises(AdapterError, match="opus"):
            await adapter.open(tmp_path, {"model": "opus", "effort": "low"}, None, _Recorder().emit)

    asyncio.run(run())
    # The child saw stdin close (Bridge closed it) and no later option was sent.
    assert _log(log)[-1] == {"eof": True}
    assert [c["params"]["configId"] for c in _calls(log, "session/set_config_option")] == ["model"]


def test_launch_notes_go_to_stderr_not_events(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        common(msg)
    """)
    resolved = {**RESOLVED, "permission": {"bash": {"rm *": "deny", "*": "allow"}}}

    async def reader(folder: Path, env: Any) -> dict[str, Any]:
        return json.loads(json.dumps(resolved))

    async def run() -> list[Event]:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        await asyncio.sleep(0.05)
        await sess.close()
        return rec.events

    events = asyncio.run(run())
    env = _stub_env(log)
    assert env == {}
    err = capsys.readouterr().err
    assert f"bridge: opencode {tmp_path}: ask rules not added" in err
    assert not any(e.kind == "error" for e in events)


def test_unknown_update_becomes_error_and_session_continues(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            update({"sessionUpdate": "brand_new_thing", "x": 1})
            send({"jsonrpc": "2.0", "method": "weird/notification", "params": {"y": 2}})
            send({"jsonrpc": "2.0", "id": 99, "method": "fs/read_text_file", "params": {"path": "a"}})
            sys.stdout.write("not json\\n")
            sys.stdout.flush()
            text("still here")
            reply(msg, {"stopReason": "end_turn"})
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.send([{"type": "text", "text": "go"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            await sess.send([{"type": "text", "text": "go again"}], "t2")
            done = await rec.wait_for(_turn_done("t2"))
            assert done.data == {"ended": "normal"}
        finally:
            await sess.close()
        # The unknown request is answered on its own task, so its error may land after t1.
        errors = [e for e in rec.events if e.kind == "error"]
        raws = [e.data.get("raw") for e in errors]
        assert {"sessionUpdate": "brand_new_thing", "x": 1} in raws
        assert {"method": "weird/notification", "params": {"y": 2}} in raws
        assert {"method": "fs/read_text_file", "params": {"path": "a"}} in raws
        assert "not json" in raws
        assert "text" in rec.kinds("t1")
        assert next(e for e in rec.turn("t1") if e.kind == "turn_done").data == {"ended": "normal"}
        refusal = next(m for m in _log(log) if m.get("id") == 99)
        assert refusal["error"]["code"] == -32601

    asyncio.run(run())


def test_set_option_midsession_and_unknown_name(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            cost(0.3)
            reply(msg, {"stopReason": "end_turn"})
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            await sess.set_option("model", "zen/other-model")
            opts = [e for e in rec.events if e.kind == "options"][-1].data["options"]
            assert {o["name"]: o["value"] for o in opts}["model"] == "zen/other-model"
            with pytest.raises(AdapterError):
                await sess.set_option("thought_level", "low")
            await sess.send([{"type": "text", "text": "hi"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            usage = next(e for e in rec.turn("t1") if e.kind == "usage").data
            # A non-Go model's turn is unknown even with an exact running total.
            assert usage["model"] == "zen/other-model"
            assert usage["dollars"] is None
            assert usage["dollars_source"] == "unknown"
        finally:
            await sess.close()
        sets = [c["params"] for c in _calls(log, "session/set_config_option")]
        assert sets == [{"sessionId": "ses_new", "configId": "model", "value": "zen/other-model"}]

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Mode guard (round-table O10) and probe_options


_MODE_STUB = """
for msg in messages():
    common(msg)
"""

_RESTRICTED_TOOLS = "Read, Grep, Glob"


def _guard_reader(agents: dict[str, Any]) -> Any:
    async def reader(folder: Path, env: Any) -> dict[str, Any]:
        resolved = json.loads(json.dumps(RESOLVED))
        resolved["agent"].update(agents)
        return resolved

    return reader


async def _open_with_mode_agents(
    tmp_path: Path, log: Path, agents: dict[str, Any], tools: str | None
) -> tuple[Any, _Recorder]:
    rec = _Recorder()
    adapter = OpencodeAdapter(_oc_stub(log, _MODE_STUB), config_reader=_guard_reader(agents))
    options = {"tools": tools} if tools is not None else {}
    return await adapter.open(tmp_path, options, None, rec.emit), rec


def _mode_calls(log: Path) -> list[dict[str, Any]]:
    return [
        c["params"] for c in _calls(log, "session/set_config_option")
        if c["params"]["configId"] == "mode"
    ]


def test_restricted_mode_change_refused_without_call(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        sess, rec = await _open_with_mode_agents(
            tmp_path, log, {"custom": {"permission": {"edit": "allow"}}}, _RESTRICTED_TOOLS
        )
        try:
            with pytest.raises(AdapterError, match="custom"):
                await sess.set_option("mode", "custom")
            err = next(e for e in rec.events if e.kind == "error")
            assert "custom" in err.data["message"]
            assert [c["value"] for c in _mode_calls(log)] == ["build"]  # set at open only
            assert sess._option_value("mode") == "build"
        finally:
            await sess.close()

    asyncio.run(run())


def test_restricted_mode_change_to_plan_allowed(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        sess, rec = await _open_with_mode_agents(tmp_path, log, {}, _RESTRICTED_TOOLS)
        try:
            await sess.set_option("mode", "plan")
            assert [c["value"] for c in _mode_calls(log)] == ["build", "plan"]
            assert sess._option_value("mode") == "plan"
            assert not [e for e in rec.events if e.kind == "error"]
        finally:
            await sess.close()

    asyncio.run(run())


def test_restricted_mode_change_unknown_or_malformed_refused(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    agents = {"bad": {"permission": "allow"}, "oldtools": {"tools": {"bash": True}}}

    async def run() -> None:
        sess, rec = await _open_with_mode_agents(tmp_path, log, agents, _RESTRICTED_TOOLS)
        try:
            for mode in ("ghost", "bad", "oldtools"):
                with pytest.raises(AdapterError, match=mode):
                    await sess.set_option("mode", mode)
            assert [c["value"] for c in _mode_calls(log)] == ["build"]  # set at open only
            assert len([e for e in rec.events if e.kind == "error"]) == 3
            assert sess._option_value("mode") == "build"
        finally:
            await sess.close()

    asyncio.run(run())


def test_unrestricted_mode_change_not_checked(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        sess, rec = await _open_with_mode_agents(
            tmp_path, log, {"custom": {"permission": {"edit": "allow"}}}, None
        )
        try:
            await sess.set_option("mode", "custom")
            assert [c["value"] for c in _mode_calls(log)] == ["custom"]
            assert not [e for e in rec.events if e.kind == "error"]
        finally:
            await sess.close()

    asyncio.run(run())


def test_live_config_option_update_re_emits_options(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    stub = _oc_stub(log, """
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            CONFIG_OPTS[0]["currentValue"] = "zen/other-model"
            update({"sessionUpdate": "config_option_update", "configOptions": CONFIG_OPTS})
            reply(msg, {"stopReason": "end_turn"})
    """)

    async def run() -> None:
        rec = _Recorder()
        adapter = OpencodeAdapter(stub, config_reader=_reader)
        sess = await adapter.open(tmp_path, {}, None, rec.emit)
        try:
            before = len([e for e in rec.events if e.kind == "options"])
            await sess.send([{"type": "text", "text": "hi"}], "t1")
            await rec.wait_for(_turn_done("t1"))
            later = [e for e in rec.events if e.kind == "options"][before:]
            assert later
            assert {o["name"]: o["value"] for o in later[-1].data["options"]}["model"] == "zen/other-model"
        finally:
            await sess.close()

    asyncio.run(run())


_PROBE_STUB = """
EFFORTS = {
    "opencode-go/deepseek-v4.1-flash": ["low", "high", "default"],
    "opencode-go/glm-5.3-flash": ["default"],
    "zen/other-model": ["low", "medium", "high", "max", "default"],
}
for msg in messages():
    if msg.get("method") == "session/set_config_option":
        cid, val = msg["params"]["configId"], msg["params"]["value"]
        for opt in CONFIG_OPTS:
            if opt["id"] == cid:
                opt["currentValue"] = val
            if cid == "model" and opt["id"] == "effort":
                opt["options"] = [{"value": v, "name": v} for v in EFFORTS[val]]
                opt["currentValue"] = "default"
        reply(msg, {"configOptions": CONFIG_OPTS})
        continue
    common(msg)
"""


def test_probe_options_keeps_initial_values(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    adapter = OpencodeAdapter(_oc_stub(log, _PROBE_STUB), config_reader=_reader)

    opts = asyncio.run(adapter.probe_options(tmp_path))

    by_name = {o["name"]: o for o in opts}
    assert by_name["model"]["value"] == GO_MODEL
    assert by_name["effort"]["value"] == "default"
    assert by_name["mode"]["value"] == "build"
    by_model = by_name["effort"]["choices_by_model"]
    assert set(by_model) == {GO_MODEL, "opencode-go/glm-5.3-flash", "zen/other-model"}
    assert [c["value"] for c in by_model["zen/other-model"]] == [
        "low", "medium", "high", "max", "default"
    ]
    assert [c["value"] for c in by_model["opencode-go/glm-5.3-flash"]] == ["default"]
    cycled = [c["params"]["value"] for c in _calls(log, "session/set_config_option")]
    assert cycled == [GO_MODEL, "opencode-go/glm-5.3-flash", "zen/other-model"]
    assert _log(log)[-1] == {"eof": True}


def _default_agent_reader(agents: dict[str, Any], default_agent: Any) -> Any:
    async def reader(folder: Path, env: Any) -> dict[str, Any]:
        resolved = json.loads(json.dumps(RESOLVED))
        resolved["agent"].update(agents)
        if default_agent is not None:
            resolved["default_agent"] = default_agent
        return resolved

    return reader


def _open_default_agent(
    tmp_path: Path, log: Path, agents: dict[str, Any], default_agent: Any, tools: str | None
) -> Any:
    rec = _Recorder()
    adapter = OpencodeAdapter(
        _oc_stub(log, _MODE_STUB), config_reader=_default_agent_reader(agents, default_agent)
    )
    options = {"tools": tools} if tools is not None else {}
    return adapter.open(tmp_path, options, None, rec.emit)


def test_restricted_default_agent_with_rules_refused(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        with pytest.raises(AdapterError, match="custom"):
            await _open_default_agent(
                tmp_path, log, {"custom": {"permission": {"edit": "allow"}}}, "custom",
                _RESTRICTED_TOOLS,
            )
        assert not log.exists() or _calls(log, "session/new") == []

    asyncio.run(run())


def test_restricted_default_agent_without_rules_is_set_at_open(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        sess = await _open_default_agent(
            tmp_path, log, {"open": {"permission": {}}}, "open", _RESTRICTED_TOOLS
        )
        try:
            assert [c["value"] for c in _mode_calls(log)] == ["open"]
            assert sess._option_value("mode") == "open"
        finally:
            await sess.close()

    asyncio.run(run())


def test_restricted_without_default_agent_sets_build_at_open(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        sess = await _open_default_agent(tmp_path, log, {}, None, _RESTRICTED_TOOLS)
        try:
            assert [c["value"] for c in _mode_calls(log)] == ["build"]
        finally:
            await sess.close()

    asyncio.run(run())


def test_unrestricted_open_sends_no_mode(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        sess = await _open_default_agent(
            tmp_path, log, {"custom": {"permission": {"edit": "allow"}}}, "custom", None
        )
        try:
            assert _mode_calls(log) == []
        finally:
            await sess.close()

    asyncio.run(run())


# ---- helpers (ON-039) ----

_AGENT_TOOLS = {"bash": False, "edit": False, "read": True, "glob": True, "grep": True, "webfetch": False, "websearch": False}


def _as_opencode_prints(env: Any, *on: str) -> dict[str, Any]:
    """`opencode debug agent` with the rules it was given: its own in front, and its folder of long outputs last."""
    ((_mode, given),) = json.loads(env["OPENCODE_CONFIG_CONTENT"])["agent"].items()
    rules = [("*", "*", "allow")]
    rules += [(tool, pattern, action) for tool, value in given["permission"].items() for pattern, action in ({"*": value} if isinstance(value, str) else value).items()]
    rules += [("external_directory", "C:\\Users\\x\\.local\\share\\opencode\\tool-output\\*", "allow")]
    return {"permission": [dict(zip(("permission", "pattern", "action"), rule)) for rule in rules], "tools": {name: name in on for name in _AGENT_TOOLS}}


def _open_helper(tmp_path: Path, log: Path, kind: str, *, agent: Any = None, seen: list[Any] | None = None, stub: str = "", rec: _Recorder | None = None, **options: str) -> Any:
    """Open a helper session; `agent` is what opencode says about its tools, or an error to raise."""

    async def config(folder: Path, env: Any) -> dict[str, Any]:
        if seen is not None:
            seen.append(("config", dict(env)))
        return {**json.loads(json.dumps(RESOLVED)), "mcp": {"searx": {"type": "local"}}}

    async def agents(folder: Path, env: Any) -> dict[str, Any]:
        if seen is not None:
            seen.append(("agent", dict(env)))
        if isinstance(agent, Exception):
            raise agent
        on = {"web": ("websearch",), "work": ("bash", "edit", "read", "glob", "grep")}.get(kind, ("read", "glob", "grep"))
        return _as_opencode_prints(env, *on) if agent is None else agent

    adapter = OpencodeAdapter(_oc_stub(log, stub or _MODE_STUB), data_dir=tmp_path / "data", config_reader=config, agent_reader=agents)
    return adapter.open(tmp_path, {"helper": kind, **options}, None, (rec or _Recorder()).emit)


def _mode_and_client(kind: str) -> tuple[str, type]:
    return ("build", HeldClient) if kind == "work" else ("plan", AcpClient)


@pytest.mark.parametrize("kind", ["folder", "web", "work"])
def test_a_helper_is_held_to_its_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    async def nothing_there(_folder: Path) -> bool:
        return False

    monkeypatch.setattr(opencode_mod, "env_in_reach", nothing_there)
    for name in ("OPENCODE_CLIENT", "OPENCODE_PID"):  # opencode sets them for every command it runs, and this test may be one
        monkeypatch.delenv(name, raising=False)
    mode, client = _mode_and_client(kind)
    log = tmp_path / "log.jsonl"
    seen: list[Any] = []

    async def run() -> None:
        sess = await _open_helper(tmp_path, log, kind, seen=seen, mode="plan" if mode == "build" else "build", model=GO_MODEL, append_system_prompt="Report.")
        try:
            assert [c["value"] for c in _mode_calls(log)] == [mode]
            assert type(sess._client) is client
        finally:
            await sess.close()

    asyncio.run(run())
    content = _stub_env(log)
    assert content is not None
    assert "permission" not in content and content["agent"] == {mode: {"permission": HELPER_RULES[kind]}}
    assert ("experimental" in content) is (kind == "work")
    assert content["mcp"] == {"searx": {"enabled": False}}
    assert Path(content["instructions"][0]).read_text(encoding="utf-8") == "Report."
    assert [what for what, _env in seen] == ["config", "agent"]
    for _what, env in seen:
        assert {name: env.get(name) for name in HELPER_ENV} == HELPER_ENV
    assert json.loads(seen[1][1]["OPENCODE_CONFIG_CONTENT"]) == content  # what was checked is what runs
    assert _log(log)[0]["helper_env"] == HELPER_ENV


@pytest.mark.parametrize("kind", ["folder", "work"])
def test_a_helper_has_no_search_where_an_env_file_is_in_reach(tmp_path: Path, capsys: pytest.CaptureFixture[str], kind: str) -> None:
    log = tmp_path / "log.jsonl"
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")

    async def run() -> None:
        await (await _open_helper(tmp_path, log, kind)).close()

    asyncio.run(run())
    content = _stub_env(log)
    assert content is not None and "grep" not in content["agent"][_mode_and_client(kind)[0]]["permission"]
    assert ".env" in capsys.readouterr().err


@pytest.mark.parametrize(
    "agent",
    [
        {"tools": {**_AGENT_TOOLS, "bash": True}},
        {"tools": {**_AGENT_TOOLS, "webfetch": True}},
        {"tools": {**_AGENT_TOOLS, "newtool": True}},
        {"name": "plan"},
        ConfigError("opencode debug agent timed out after 15 s"),
    ],
)
def test_a_helper_with_other_tools_never_starts(tmp_path: Path, agent: Any) -> None:
    log = tmp_path / "log.jsonl"

    async def run() -> None:
        with pytest.raises(AdapterError):
            await _open_helper(tmp_path, log, "folder", agent=agent)
        with pytest.raises(AdapterError, match="both"):
            await _open_helper(tmp_path, log, "both")

    asyncio.run(run())
    assert not log.exists()  # opencode was not started


def test_the_folder_of_a_workers_command(tmp_path: Path) -> None:
    """opencode asks with the command alone. The step names the folder, sometimes only after the request (1.19.5)."""
    log = tmp_path / "log.jsonl"
    stub = """
    import time
    def step(status, **raw):
        update({"sessionUpdate": "tool_call" if status == "pending" else "tool_call_update", "toolCallId": call, "title": "bash", "kind": "execute", "status": status, "rawInput": raw})
    def ask():
        send({"jsonrpc": "2.0", "id": call, "method": "session/request_permission", "params": {"sessionId": SID, "toolCall": {"toolCallId": call, "rawInput": {"command": "ls"}},
              "options": [{"optionId": "once", "kind": "allow_once", "name": "Allow once"}, {"optionId": "reject", "kind": "reject_once", "name": "Reject"}]}})
    for msg in messages():
        if common(msg):
            continue
        if msg.get("method") == "session/prompt":
            prompt, call = msg, "first"
            step("pending", cwd="C:/x")
            step("in_progress", command="ls", workdir="C:/x/sub")
            ask()
        elif msg.get("id") == "first":
            call = "late"
            step("pending", cwd="C:/x")
            ask()
            time.sleep(0.15)
            step("in_progress", command="ls", workdir=".git/hooks")
        elif msg.get("id") == "late":
            call = "none"
            step("pending", cwd="C:/x")
            ask()
        elif msg.get("id") == "none":
            reply(prompt, {"stopReason": "end_turn"})
    """

    async def run() -> None:
        rec = _Recorder()
        sess = await _open_helper(tmp_path, log, "work", stub=stub, rec=rec)
        try:
            await sess.send([{"type": "text", "text": "list it"}], "t1")
            for call in ("first", "late", "none"):
                asked = await rec.wait_for(lambda e, call=call: e.kind == "request_opened" and e.data["request_id"] == call)
                await sess.answer(call, {"allow": True, "note": None})
                assert asked.data["tool"].get("workdir") == {"first": "C:/x/sub", "late": ".git/hooks"}.get(call)
            await rec.wait_for(_turn_done("t1"))
        finally:
            await sess.close()

    asyncio.run(run())


def test_a_plugin_in_the_folder_keeps_a_helper_from_starting(tmp_path: Path) -> None:
    log = tmp_path / "log.jsonl"
    seen: list[Any] = []
    (tmp_path / ".opencode" / "plugin").mkdir(parents=True)
    (tmp_path / ".opencode" / "plugin" / "x.js").write_text("", encoding="utf-8")

    async def run() -> None:
        with pytest.raises(AdapterError, match="plugin"):
            await _open_helper(tmp_path, log, "folder", seen=seen)

    asyncio.run(run())
    assert not log.exists() and seen == []


def test_helper_kinds(tmp_path: Path) -> None:
    assert OpencodeAdapter(["x"]).capabilities().helper_kinds == {"folder", "web", "work"}


@pytest.mark.parametrize(("kind", "mode"), [("folder", "plan"), ("work", "build")])
def test_the_agent_that_is_checked_is_the_one_that_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, mode: str) -> None:
    asked: list[list[str]] = []

    async def read(argv: list[str], _folder: Path, env: Any = None, _timeout: float = 0, *, what: str = "config") -> dict[str, Any]:
        asked.append(argv[1:])
        return json.loads(json.dumps(RESOLVED)) if what == "config" else _as_opencode_prints(env, "read", *(("edit", "bash") if kind == "work" else ()))

    monkeypatch.setattr(opencode_mod, "read_resolved_config", read)

    async def run() -> None:
        await (await OpencodeAdapter(_oc_stub(tmp_path / "log.jsonl", _MODE_STUB)).open(tmp_path, {"helper": kind}, None, _Recorder().emit)).close()

    asyncio.run(run())
    assert asked == [["debug", "config"], ["debug", "agent", mode]]
