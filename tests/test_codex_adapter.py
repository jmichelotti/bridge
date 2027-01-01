"""Tests for the Codex adapter against a stand-in app-server child (codex itself is never run)."""
from __future__ import annotations

import asyncio
import ctypes
import json
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

import bridge.adapters.codex as codex_mod
from bridge.adapter import AdapterError, Capabilities
from bridge.adapters.codex import CodexAdapter, resolve_codex_argv
from bridge.events import Event
from bridge.eventlog import EventLog
from bridge.rules import Rules
from bridge.session import Session

# A stand-in for `codex app-server`. It logs every message it gets to LOG, keeps thread settings the way
# codex does (no notification for a change that changes nothing), and runs PLAY(text) for each turn.
_SERVER = r'''
import json, os, sys, threading, time

MAIN = "11111111-aaaa"
CONFIG = {"model": "gpt-6.3-astra", "model_reasoning_effort": "medium", "mcp_servers": {"searx": {}}}
def efforts(*names): return [{"reasoningEffort": n, "description": ""} for n in names]
MODELS = [
    {"model": "gpt-6.3-astra", "displayName": "GPT-6.3-Astra", "hidden": False, "isDefault": True,
     "defaultReasoningEffort": "low", "supportedReasoningEfforts": efforts("low", "medium", "persistent")},
    {"model": "gpt-6-luna", "displayName": "GPT-6-Luna", "hidden": False, "isDefault": False,
     "defaultReasoningEffort": "low", "supportedReasoningEfforts": efforts("low", "high")},
]
SKILLS = [{"name": "pdf:pdf", "description": "PDFs", "path": "C:\\s\\SKILL.md", "enabled": True}]
READINESS = "ready"
SANDBOX_RUN = {"exitCode": 0, "stdout": "", "stderr": ""}
SAVED = {MAIN}
OPEN_AS = {}
CONFIRM = True
settings = None
turn_no = 0
ids = iter(range(1000, 2000))
answers = {}
answered = threading.Condition()
lock = threading.Lock()

def send(obj):
    with lock:
        sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
def rec(obj):
    with open(LOG, "a", encoding="utf-8") as fh: fh.write(json.dumps(obj) + "\n")
def note(method, **params): send({"method": method, "params": params})
def reply(msg, result): send({"id": msg["id"], "result": result})
def error(msg, code, text): send({"id": msg["id"], "error": {"code": code, "message": text}})
def item(phase, tid=MAIN, **it): note("item/" + phase, threadId=tid, turnId="ct", item=it)
def say(text, mid="m1", tid=MAIN): item("completed", tid, type="agentMessage", id=mid, text=text)
def turn(kind, turn_id, tid=MAIN, status=None, error=None):
    note("turn/" + kind, threadId=tid, turn={"id": turn_id, "status": status or "inProgress", "error": error, "items": []})
def ask(method, **params):
    """Send a request and wait for its answer."""
    rid = next(ids)
    send({"id": rid, "method": method, "params": {"threadId": MAIN, "turnId": "ct", **params}})
    return rid
def wait_answer(rid, timeout=8):
    with answered:
        answered.wait_for(lambda: rid in answers, timeout)
    note("serverRequest/resolved", threadId=MAIN, requestId=rid)
    return answers.get(rid)
def command(text="git push"):
    return '"C:\\\\Windows\\\\System32\\\\WindowsPowerShell\\\\v1.0\\\\powershell.exe" -Command \'' + text + "'"

def PLAY(text, turn_id):
    say("echo " + text); turn("completed", turn_id, status="completed")
def ON_INTERRUPT(params):
    turn("completed", params["turnId"], params["threadId"], status="interrupted"); return {}
def EXTRA(msg): return False

def handle(msg):
    global settings, turn_no
    m, p = msg.get("method"), msg.get("params") or {}
    if m is None:
        with answered:
            answers[msg["id"]] = msg.get("result", {"error": msg.get("error")}); answered.notify_all()
        return
    if EXTRA(msg): return
    if m == "initialize": reply(msg, {"userAgent": "stub"})
    elif m == "windowsSandbox/readiness": reply(msg, {"status": READINESS})
    elif m == "command/exec":
        if isinstance(SANDBOX_RUN, dict): reply(msg, SANDBOX_RUN)
        elif SANDBOX_RUN: error(msg, -32600, SANDBOX_RUN)
    elif m == "config/read": reply(msg, {"config": CONFIG})
    elif m == "model/list": reply(msg, {"data": MODELS, "nextCursor": None})
    elif m == "skills/list": reply(msg, {"data": [{"cwd": "", "skills": SKILLS, "errors": []}]})
    elif m in ("thread/start", "thread/resume"):
        if m == "thread/resume" and p["threadId"] not in SAVED:
            return error(msg, -32600, "no rollout found for thread id " + p["threadId"])
        settings = {"approvalPolicy": p.get("approvalPolicy", "never"), "approvalsReviewer": p.get("approvalsReviewer", "user"),
                    "sandboxPolicy": {"type": {"read-only": "readOnly"}.get(p.get("sandbox"), "dangerFullAccess")},
                    "model": p.get("model"), "effort": None, "collaborationMode": {"mode": "default"}, **OPEN_AS}
        note("thread/started", thread={"id": MAIN})
        reply(msg, {"thread": {"id": MAIN, "turns": []}, "model": settings["model"], "approvalPolicy": settings["approvalPolicy"],
                    "approvalsReviewer": settings["approvalsReviewer"], "sandbox": settings["sandboxPolicy"]})
        note("mcpServer/startupStatus/updated", threadId=MAIN, name="searx", status="ready")
    elif m == "thread/settings/update":
        new = {**settings, **{k: v for k, v in p.items() if k != "threadId"}}
        changed, settings = new != settings, new
        reply(msg, {})
        if changed and CONFIRM: note("thread/settings/updated", threadId=MAIN, threadSettings=settings)
    elif m == "turn/start":
        turn_no += 1; tid = f"ct{turn_no}"
        reply(msg, {"turn": {"id": tid, "status": "inProgress"}}); turn("started", tid)
        text = next((i["text"] for i in p["input"] if i["type"] == "text"), "")
        threading.Thread(target=PLAY, args=(text, tid), daemon=True).start()
    elif m == "review/start":
        # codex reports a review's start under another id than its reply and completion
        reply(msg, {"turn": {"id": "rv-reply", "status": "inProgress"}}); turn("started", "rv-started")
        threading.Thread(target=PLAY, args=("review", "rv-reply"), daemon=True).start()
    elif m == "thread/compact/start":
        reply(msg, {}); turn("started", "cp"); item("completed", type="contextCompaction", id="c")
        turn("completed", "cp", status="completed")
    elif m == "turn/interrupt":
        got = ON_INTERRUPT(p)
        reply(msg, got) if got is not None else error(msg, -32600, "expected active turn id x")
    elif "id" in msg: error(msg, -32601, "unknown method " + m)

def main():
    for line in sys.stdin:
        msg = json.loads(line); rec(msg); handle(msg)
    rec({"eof": True})
'''

OPEN = {"model": "gpt-6-luna", "effort": "low", "mode": "default"}
# Codex's sandbox does not work: what it says on Windows, and on Linux.
BWRAP = "bwrap: No permissions to create a new namespace"
NO_SANDBOX = f'READINESS = "notConfigured"\nSANDBOX_RUN = {{"exitCode": 1, "stdout": "", "stderr": "{BWRAP}, likely because\\nthe kernel says so"}}'


class Harness:
    """A session on the stand-in server, with its events and the server's log."""

    def __init__(self, tmp_path: Path, script: str = "") -> None:
        self.log = tmp_path / "server.jsonl"
        self.folder = tmp_path / "wörk folder"
        self.folder.mkdir(exist_ok=True)
        code = f"LOG = {str(self.log)!r}\n{_SERVER}\n{script}\nmain()\n"
        path = tmp_path / "server.py"
        path.write_text(code, encoding="utf-8")
        self.adapter = CodexAdapter([sys.executable, "-X", "utf8", "-u", "-B", str(path)])
        self.events: list[Event] = []
        self.session: Any = None

    async def emit(self, event: Event) -> None:
        self.events.append(event)

    async def open(self, resume_id: str | None = None, **options: str) -> Any:
        self.session = await self.adapter.open(self.folder, {**OPEN, **options}, resume_id, self.emit)
        return self.session

    async def until(self, test: Callable[[], Any], timeout: float = 15.0) -> Any:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got = test()
            if got:
                return got
            await asyncio.sleep(0.01)
        raise AssertionError(f"timed out; events: {[(e.kind, e.data) for e in self.events][-8:]}")

    async def event(self, kind: str, n: int = 1) -> Event:
        await self.until(lambda: len(self.of(kind)) >= n)
        return self.of(kind)[n - 1]

    async def turn(self, text: str, turn_id: str = "t1") -> Event:
        n = len(self.of("turn_done"))
        await self.session.send([{"type": "text", "text": text}], turn_id)
        return await self.event("turn_done", n + 1)

    def of(self, kind: str) -> list[Event]:
        return [e for e in self.events if e.kind == kind]

    def sent(self, method: str | None = None) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        lines = [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]
        return lines if method is None else [m for m in lines if m.get("method") == method]

    def option(self, name: str) -> Any:
        return next(o for o in self.of("options")[-1].data["options"] if o["name"] == name)


def _walk(value: Any) -> list[Any]:
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in [(k, v), *_walk(v)]]
    if isinstance(value, list):
        return [x for v in value for x in [v, *_walk(v)]]
    return [value]


def _check_nothing_forbidden_was_sent(messages: list[dict[str, Any]]) -> None:
    """The design's hard limits, on everything a scenario sent to codex."""
    for msg in messages:
        for x in _walk(msg):
            key, value = x if isinstance(x, tuple) else (None, x)
            assert value not in ("never", "danger-full-access", "dangerFullAccess", "acceptForSession"), msg
            assert key not in ("acceptWithExecpolicyAmendment", "applyNetworkPolicyAmendment", "persist"), msg
            if key == "sandbox":
                assert value == "read-only", msg
            if key == "scope":
                assert value == "turn", msg
            if key == "permissions":
                assert "method" not in msg, msg  # only ever in a reply, never on open, resume or a turn


def run(tmp_path: Path, body: Callable[[Harness], Awaitable[None]], script: str = "") -> Harness:
    h = Harness(tmp_path, script)

    async def main() -> None:
        try:
            await asyncio.wait_for(body(h), 40)
        finally:
            if h.session is not None:
                await h.session.close()

    asyncio.run(main())
    _check_nothing_forbidden_was_sent(h.sent())
    return h


# ---- opening ----


def test_open_is_read_only_first_then_sets_the_mode(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        s = await h.open(append_system_prompt="Be brief.")
        assert s.harness_session_id == "11111111-aaaa"
        assert [e.kind for e in h.events] == ["options", "commands"]
        assert (h.option("model")["value"], h.option("effort")["value"], h.option("mode")["value"]) == (
            "gpt-6-luna", "low", "default",
        )
        assert [c["name"] for c in h.of("commands")[0].data["commands"]] == ["compact", "review", "pdf:pdf"]

    h = run(tmp_path, body)
    methods = [m.get("method") for m in h.sent()]
    assert methods[:2] == ["initialize", "initialized"]
    assert methods.index("thread/start") < methods.index("thread/settings/update")
    start = h.sent("thread/start")[0]["params"]
    assert start == {
        "cwd": str(h.folder), "model": "gpt-6-luna", "sandbox": "read-only", "approvalPolicy": "on-request",
        "approvalsReviewer": "user", "developerInstructions": "Be brief.",
    }
    first, last = h.sent("thread/settings/update")
    assert first["params"]["sandboxPolicy"]["type"] == "readOnly"
    assert last["params"]["sandboxPolicy"] == {"type": "workspaceWrite", "networkAccess": False, "writableRoots": []}


@pytest.mark.skipif(os.name != "nt", reason="Windows short names")
def test_codex_gets_the_folders_full_name(tmp_path: Path) -> None:
    """Codex's sandbox refuses every write in a folder named the short way, like C:\\Users\\LONGNA~1."""
    buffer = ctypes.create_unicode_buffer(600)

    async def body(h: Harness) -> None:
        ctypes.windll.kernel32.GetShortPathNameW(str(h.folder), buffer, 600)
        if "~" not in buffer.value:
            pytest.skip("short names are off on this drive")
        full, h.folder = h.folder, Path(buffer.value)
        await h.open()
        assert os.path.normcase(h.sent("thread/start")[0]["params"]["cwd"]) == os.path.normcase(str(full))

    run(tmp_path, body)


@pytest.mark.parametrize("mode", ["default", "ask", "plan", "read-only", "auto-review"])
def test_every_mode_opens_and_resumes(tmp_path: Path, mode: str) -> None:
    async def body(h: Harness) -> None:
        await h.open(mode=mode)
        assert h.option("mode")["value"] == mode
        await h.session.close()
        await h.open("11111111-aaaa", mode=mode)

    h = run(tmp_path, body)
    resume = h.sent("thread/resume")[0]["params"]
    assert resume["excludeTurns"] is True and "developerInstructions" not in resume


def test_defaults_come_from_codex_config(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        h.session = await h.adapter.open(h.folder, {}, None, h.emit)
        assert (h.option("model")["value"], h.option("effort")["value"], h.option("mode")["value"]) == (
            "gpt-6.3-astra", "medium", "default",
        )

    run(tmp_path, body)


@pytest.mark.parametrize(
    ("options", "script", "words"),
    [
        ({"model": "opus"}, "", ["opus", "gpt-6-luna"]),
        ({"effort": "warp"}, "", ["warp", "low, high"]),
        ({"mode": "bypassPermissions"}, "", ["bypassPermissions", "default"]),
        ({}, NO_SANDBOX, ["sandbox", "Codex", "Read-only"]),
        ({}, 'OPEN_AS = {"sandboxPolicy": {"type": "workspaceWrite"}}', ["read-only"]),
        ({}, 'OPEN_AS = {"approvalPolicy": "untrusted"}', ["read-only"]),
        ({}, "CONFIRM = False", ["confirm"]),
        ({"tools": "Read,Grep"}, "", ["Bash"]),
    ],
)
def test_open_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, options: dict[str, str], script: str, words: list[str]
) -> None:
    apply = codex_mod.CodexAdapterSession._apply

    async def soon(self: Any, *settings: Any) -> None:
        monkeypatch.setattr(codex_mod, "SETTINGS_TIMEOUT", 0.4)  # only here may the time run out
        await apply(self, *settings)

    if script == "CONFIRM = False":
        monkeypatch.setattr(codex_mod.CodexAdapterSession, "_apply", soon)

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError) as exc:
            await h.open(**options)
        for word in words:
            assert word in str(exc.value)

    h = run(tmp_path, body, script)
    assert not h.sent("turn/start")
    if h.sent():  # an unknown mode is refused before anything starts
        assert h.sent()[-1] == {"eof": True}  # the child was closed


def test_on_linux_codex_shows_that_its_sandbox_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """It says "not configured" about the Windows one there, which means nothing."""
    monkeypatch.setattr(codex_mod.system, "NAME", "linux")

    async def body(h: Harness) -> None:
        await h.open(mode="default")
        for mode in ("ask", "auto-review", "plan", "read-only", "default"):
            await h.session.set_option("mode", mode)
            assert h.option("mode")["value"] == mode

    h = run(tmp_path, body, 'READINESS = "notConfigured"')
    policy = {"type": "workspaceWrite", "writableRoots": [], "networkAccess": False, "excludeTmpdirEnvVar": True, "excludeSlashTmp": True}
    assert [m["params"] for m in h.sent("command/exec")] == [{"command": ["true"], "cwd": str(h.folder), "sandboxPolicy": policy, "timeoutMs": 10000}]
    assert h.sent("windowsSandbox/readiness") == []


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (NO_SANDBOX, BWRAP),
        ('SANDBOX_RUN = {"exitCode": 1, "stdout": "", "stderr": ""}', "code 1"),
        ('SANDBOX_RUN = "no such method"', "no such method"),
        ("SANDBOX_RUN = None", "timed out"),
    ],
)
def test_on_linux_codex_does_not_write_without_its_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str, says: str) -> None:
    monkeypatch.setattr(codex_mod.system, "NAME", "linux")
    monkeypatch.setattr(codex_mod, "SANDBOX_TIMEOUT", 0.5 if says == "timed out" else 30.0)

    async def body(h: Harness) -> None:
        for mode in ("default", "ask", "auto-review"):
            with pytest.raises(AdapterError) as refused:
                await h.open(mode=mode)
            assert says in str(refused.value) and "the kernel says so" not in str(refused.value)
            assert "Read-only" in str(refused.value) and "Plan" in str(refused.value)
        for mode in ("read-only", "plan"):
            await h.open(mode=mode)
            with pytest.raises(AdapterError, match="sandbox"):
                await h.session.set_option("mode", "default")
            await h.session.close()

    run(tmp_path, body, answer)


def test_on_windows_nothing_is_run_to_see_whether_the_sandbox_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codex_mod.system, "NAME", "windows")

    async def body(h: Harness) -> None:
        await h.open(mode="default")

    h = run(tmp_path, body, 'SANDBOX_RUN = {"exitCode": 1, "stdout": "", "stderr": ""}')
    assert h.sent("command/exec") == [] and len(h.sent("windowsSandbox/readiness")) == 1


def test_read_only_mode_does_not_need_the_sandbox(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open(mode="plan")
        with pytest.raises(AdapterError, match="sandbox"):
            await h.session.set_option("mode", "default")
        assert h.option("mode")["value"] == "plan"

    run(tmp_path, body, NO_SANDBOX)


def test_activity_before_the_mode_is_confirmed_refuses_the_open(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    if msg.get("method") == "thread/settings/update":
        turn("started", "early"); ask("item/commandExecution/requestApproval", itemId="x", command="git push")
    return False
"""

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="before"):
            await h.open("11111111-aaaa")
        assert not h.of("request_opened")

    h = run(tmp_path, body, script)
    assert not [m for m in h.sent() if m.get("result") == {"decision": "accept"}]


def test_resume_with_nothing_saved_starts_again_and_says_so(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open("22222222-gone", append_system_prompt="Be brief.")
        assert h.session.harness_session_id == "11111111-aaaa"
        assert "not found" in h.of("error")[0].data["message"]
        await h.turn("First words")
        assert h.of("title")[0].data["title"] == "First words"

    h = run(tmp_path, body)
    assert h.sent("thread/start")[0]["params"]["developerInstructions"] == "Be brief."


def test_other_resume_errors_refuse_the_open(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    if msg.get("method") == "thread/resume":
        error(msg, -32603, "disk on fire"); return True
    return False
"""

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="disk on fire"):
            await h.open("11111111-aaaa")

    assert not run(tmp_path, body, script).sent("thread/start")


# ---- turns ----


def test_turn_title_and_usage(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        done = await h.turn("Fix the parser\nand add tests")
        assert (done.data, done.turn_id) == ({"ended": "normal"}, "t1")
        assert h.of("text")[0].data["text"].startswith("echo Fix")
        assert h.of("title")[0].data["title"] == "Fix the parser"
        assert h.of("usage")[0].data["model"] == "gpt-6-luna"
        await h.turn("again", "t2")
        assert len(h.of("title")) == 1

    h = run(tmp_path, body)
    assert h.sent("turn/start")[0]["params"] == {
        "threadId": "11111111-aaaa", "input": [{"type": "text", "text": "Fix the parser\nand add tests"}],
    }


def test_long_title_is_cut_and_resume_keeps_the_title(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x" * 200)
        await h.until(lambda: h.of("title"))
        assert h.of("title")[0].data["title"] == "x" * 57 + "..."
        await h.session.close()
        await h.open("11111111-aaaa")
        await h.turn("hello", "t2")
        assert len(h.of("title")) == 1

    run(tmp_path, body)


def test_skill_compact_and_review(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("/pdf:pdf read it")
        await h.turn("/compact", "t2")
        assert h.of("history_cleared")[0].data == {"how": "compact"}
        assert (await h.turn("/review", "t3")).data["ended"] == "normal"
        assert (await h.turn("/review only the parser", "t4")).data["ended"] == "normal"

    h = run(tmp_path, body)
    assert h.sent("turn/start")[0]["params"]["input"][1]["type"] == "skill"
    targets = [m["params"]["target"] for m in h.sent("review/start")]
    assert targets == [{"type": "uncommittedChanges"}, {"type": "custom", "instructions": "only the parser"}]


def test_failed_turn_shows_the_reason(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    note("error", threadId=MAIN, turnId=tid, willRetry=True, error={"message": "retrying"})
    turn("completed", tid, status="failed", error={"message": "You've hit your usage limit.", "additionalDetails": "Resets 9 PM."})
"""

    async def body(h: Harness) -> None:
        await h.open()
        done = await h.turn("go")
        assert done.data["ended"] == "failed"
        assert [e.data["message"] for e in h.of("error")] == ["You've hit your usage limit. Resets 9 PM."]
        assert len(h.of("usage")) == 1

    run(tmp_path, body, script)


def test_start_refused_ends_the_turn_and_keeps_the_session(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    if msg.get("method") == "turn/start" and turn_no == 0:
        globals()["turn_no"] = 1; error(msg, -32600, "input too large"); return True
    return False
"""

    async def body(h: Harness) -> None:
        await h.open()
        done = await h.turn("big")
        assert done.data["ended"] == "interrupted"
        assert "input too large" in h.of("error")[0].data["message"]
        assert (await h.turn("small", "t2")).data["ended"] == "normal"

    run(tmp_path, body, script)


def test_self_started_turn_and_stale_completion(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    turn("completed", tid, status="completed")
    turn("completed", tid, status="failed", error={"message": "stale"})
    turn("started", "auto"); say("on my own", "m9"); turn("completed", "auto", status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("go")
        await h.event("turn_done", 2)
        state = h.of("state")[0]
        assert state.data == {"state": "working"}
        assert state.turn_id == h.of("text")[0].turn_id == h.of("turn_done")[1].turn_id != "t1"
        assert not h.of("error")

    run(tmp_path, body, script)


def test_exit_mid_turn(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    item("started", type="commandExecution", id="x", command="sleep 9", status="inProgress"); os._exit(3)
"""

    async def body(h: Harness) -> None:
        await h.open()
        done = await h.turn("go")
        assert done.data["ended"] == "failed"
        assert "exited" in h.of("error")[0].data["message"]
        assert h.of("tool_updated")[-1].data["status"] == "failed"
        with pytest.raises(AdapterError):
            await h.session.send([{"type": "text", "text": "x"}], "t2")

    run(tmp_path, body, script)


# ---- requests ----

_ASK = """
def PLAY(text, tid):
    item("started", type="commandExecution", id="x", command=command(), status="inProgress")
    got = wait_answer(ask("item/commandExecution/requestApproval", itemId="x", command=command(), reason="Push?"))
    say(json.dumps(got)); turn("completed", tid, status="completed")
"""


@pytest.mark.parametrize(("allow", "decision"), [(True, "accept"), (False, "decline")])
def test_permission(tmp_path: Path, allow: bool, decision: str) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "push"}], "t1")
        req = await h.event("request_opened")
        assert req.turn_id == "t1"
        assert (req.data["tool"]["command"], req.data["reason"]) == ("git push", "Push?")
        assert req.data["outside_sandbox"] is True
        await h.session.answer(req.data["request_id"], {"allow": allow, "note": None})
        await h.event("turn_done")
        assert json.loads(h.of("text")[0].data["text"]) == {"decision": decision}
        with pytest.raises(AdapterError):
            await h.session.answer(req.data["request_id"], {"allow": True})
        assert not h.of("request_closed")  # the session closes an answered card itself

    run(tmp_path, body, _ASK)


def test_ask_mode_card_is_not_marked_outside_the_sandbox(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open(mode="ask")
        await h.session.send([{"type": "text", "text": "push"}], "t1")
        req = await h.event("request_opened")
        assert req.data["outside_sandbox"] is False
        await h.session.answer(req.data["request_id"], {"allow": False})
        await h.event("turn_done")

    run(tmp_path, body, _ASK)


@pytest.mark.parametrize(("mode", "plain"), [("default", True), ("ask", None)])
def test_the_rules_may_judge_a_plain_command_in_the_usual_mode_only(tmp_path: Path, mode: str, plain: bool | None) -> None:
    async def body(h: Harness) -> None:
        await h.open(mode=mode)
        await h.session.send([{"type": "text", "text": "push"}], "t1")
        req = await h.event("request_opened")
        assert req.data.get("plain_command") is plain
        await h.session.answer(req.data["request_id"], {"allow": False})
        await h.event("turn_done")

    run(tmp_path, body, _ASK.replace('reason="Push?"', "cwd=os.getcwd()").replace("def PLAY", "import os\ndef PLAY"))


def test_withdrawn_requests(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    first = ask("item/commandExecution/requestApproval", itemId="x", command="one")
    while not os.path.exists("opened"): time.sleep(0.01)
    note("serverRequest/resolved", threadId=MAIN, requestId=first)
    with lock:  # a request and its withdrawal in one write: the withdrawal is handled first
        a = {"id": 7, "method": "item/commandExecution/requestApproval", "params": {"threadId": MAIN, "itemId": "y", "command": "two"}}
        b = {"method": "serverRequest/resolved", "params": {"threadId": MAIN, "requestId": 7}}
        sys.stdout.write(json.dumps(a) + "\\n" + json.dumps(b) + "\\n"); sys.stdout.flush()
    time.sleep(0.2); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        await h.event("request_opened")
        (h.folder / "opened").write_text("go", encoding="utf-8")
        await h.event("turn_done")
        opened = [e.data["tool"]["command"] for e in h.of("request_opened")]
        closed = [e.data for e in h.of("request_closed")]
        assert "one" in opened and len(closed) == len(opened)
        assert all(c["outcome"] == "lost" for c in closed)
        with pytest.raises(AdapterError):
            await h.session.answer(h.of("request_opened")[0].data["request_id"], {"allow": True})

    h = run(tmp_path, body, script)
    assert not [m for m in h.sent() if "result" in m]  # nothing was answered


def test_requests_bridge_cannot_show_are_refused_with_a_card(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    got = [wait_answer(ask("mcpServer/elicitation/request", mode="url", serverName="s", message="Sign in", url="https://x.invalid")),
           wait_answer(ask("item/tool/call", tool="t", arguments={})),
           wait_answer(ask("account/chatgptAuthTokens/refresh", reason="x"))]
    say(json.dumps(got)); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("go")
        got = json.loads(h.of("text")[0].data["text"])
        assert got[0] == {"action": "decline"}
        assert "error" in got[1] and "error" in got[2]
        assert not h.of("request_opened")
        assert [("refused" in e.data["message"]) for e in h.of("error")] == [True, True, True]

    run(tmp_path, body, script)


def test_question_round_trip(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    got = wait_answer(ask("item/tool/requestUserInput", itemId="q", questions=[
        {"id": "a", "header": "H", "question": "Tabs?", "options": [{"label": "Yes", "description": "d"}]}]))
    say(json.dumps(got)); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "ask"}], "t1")
        req = await h.event("request_opened")
        await h.session.answer(req.data["request_id"], {"answers": {"Tabs?": "Yes"}})
        await h.event("turn_done")
        assert json.loads(h.of("text")[0].data["text"]) == {"answers": {"a": {"answers": ["Yes"]}}}

    run(tmp_path, body, script)


_ASYNC = """
steers = []
answered_steer = threading.Event()
def question(tid=MAIN):
    say_q = {"type": "agentMessage", "id": "call1", "text": "Pick\\n- Tabs", "delivery": "async",
             "questions": [{"title": "Pick", "options": ["Tabs", "Spaces"]}]}
    note("item/completed", threadId=tid, turnId="ct1", item=say_q)
def EXTRA(msg):
    if msg.get("method") != "turn/steer": return False
    answered_steer.set()
    if REFUSE: error(msg, -32600, "no active turn to steer")
    else: steers.append(msg["params"]); reply(msg, {"turnId": msg["params"]["expectedTurnId"]})
    return True
REFUSE = False
"""


def test_a_question_asked_while_working_is_answered_into_the_running_turn(tmp_path: Path) -> None:
    """Codex sleeps for up to 12 hours waiting for this answer, so it cannot wait for the turn to end."""
    script = _ASYNC + """
def PLAY(text, tid):
    question(); item("started", type="sleep", id="z", durationMs=43200000)
    while not steers: time.sleep(0.02)
    say("got " + steers[0]["input"][0]["text"]); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        s = _bridge_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        try:
            await s.send(1, [{"type": "text", "text": "go"}])
            await h.until(lambda: s.state == "waiting")
            card = next(r["data"] for r in s.log.read() if r["kind"] == "request_opened")
            await s.answer(1, card["request_id"], card["input_hash"], {"answers": {"Pick": "Spaces"}})
            await h.until(lambda: s.state == "idle")
            assert any(r["data"].get("text") == "got Spaces" for r in s.log.read() if r["kind"] == "text")
        finally:
            await s.stop()

    h = run(tmp_path, body, script)
    assert h.sent("turn/steer")[0]["params"] == {
        "threadId": "11111111-aaaa", "expectedTurnId": "ct1", "input": [{"type": "text", "text": "Spaces"}],
    }


def test_a_question_left_open_at_the_end_of_the_turn_is_answered_by_message(tmp_path: Path) -> None:
    script = _ASYNC + """
def PLAY(text, tid):
    if text == "go": question()
    turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        s = _bridge_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        try:
            await s.send(1, [{"type": "text", "text": "go"}])
            await h.until(lambda: s._current_turn_id is None and s.state == "waiting")
            cards = [r["data"] for r in s.log.read() if r["kind"] == "request_opened"]
            assert [c["answer_by"] for c in cards] == ["request", "message"]
            assert cards[0]["questions"] == cards[1]["questions"]
            await s.send(1, [{"type": "text", "text": "Spaces"}])
            await h.until(lambda: s.state == "idle")
        finally:
            await s.stop()

    assert len(run(tmp_path, body, script).sent("turn/start")) == 2


def test_an_answer_that_comes_too_late_shows_the_question_again(tmp_path: Path) -> None:
    script = _ASYNC + """
REFUSE = True
def PLAY(text, tid): question(); answered_steer.wait(10); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        req = await h.event("request_opened")
        await h.session.answer(req.data["request_id"], {"answers": {"Pick": "Tabs"}})
        await h.event("turn_done")
        assert "no active turn" in (await h.event("error")).data["message"]
        await h.event("request_opened", 2)
        assert [e.data["answer_by"] for e in h.of("request_opened")] == ["request", "message"]

    run(tmp_path, body, script)


def test_an_answer_refused_after_its_turn_is_told_of_that_turn(tmp_path: Path) -> None:
    """The next message is at work by then, and has nothing to do with it (ON-066)."""
    script = _ASYNC.split("def EXTRA")[0] + """
held = []
def EXTRA(msg):
    if msg.get("method") != "turn/steer": return False
    held.append(msg); answered_steer.set(); return True
def PLAY(text, tid):
    if text == "go": question(); answered_steer.wait(30)
    else: error(held[0], -32600, "no active turn to steer")
    turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        req = await h.event("request_opened")
        await h.session.answer(req.data["request_id"], {"answers": {"Pick": "Tabs"}})
        await h.event("turn_done")
        await h.session.send([{"type": "text", "text": "next"}], "t2")
        assert (await h.event("error")).turn_id == "t1"
        await h.event("turn_done", 2)
        again = await h.event("request_opened", 2)
        assert (again.data["answer_by"], again.turn_id) == ("message", "t1")

    run(tmp_path, body, script)


# ---- interrupt ----

_HANG = """
def PLAY(text, tid): item("started", type="commandExecution", id="x", command="sleep 99", status="inProgress")
"""


def test_interrupt_during_a_command_and_with_an_open_request(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    item("started", type="commandExecution", id="x" + tid, command="git push", status="inProgress")
    if text == "ask": ask("item/commandExecution/requestApproval", itemId="x", command="git push")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.interrupt()  # nothing running: no error
        await h.session.send([{"type": "text", "text": "hang"}], "t1")
        await h.event("tool_started")
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "interrupted"
        assert h.of("tool_updated")[-1].data["status"] == "failed"
        await h.session.send([{"type": "text", "text": "ask"}], "t2")
        req = await h.event("request_opened")
        await h.session.interrupt()
        assert (await h.event("turn_done", 2)).data["ended"] == "interrupted"
        with pytest.raises(AdapterError):
            await h.session.answer(req.data["request_id"], {"allow": True})

    h = run(tmp_path, body, script)
    assert not [m for m in h.sent() if "result" in m]


def test_interrupt_before_codex_has_named_the_turn(tmp_path: Path) -> None:
    script = (
        """
def EXTRA(msg):
    if msg.get("method") == "turn/start": time.sleep(0.5)
    return False
"""
        + _HANG
    )

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "interrupted"

    h = run(tmp_path, body, script)
    assert h.sent("turn/interrupt")[0]["params"]["turnId"] == "ct1"


@pytest.mark.parametrize("between", [False, True])
def test_interrupt_a_review_uses_the_started_id(tmp_path: Path, between: bool) -> None:
    """Also when the operator interrupts between its two ids, and the one that counts comes only then (ON-066)."""
    script = f"""
asked = threading.Event()
def PLAY(text, tid): pass
def EXTRA(msg):
    if {between} and msg.get("method") == "review/start":
        reply(msg, {{"turn": {{"id": "rv-reply", "status": "inProgress"}}}})
        threading.Thread(target=lambda: (asked.wait(30), turn("started", "rv-started")), daemon=True).start()
        return True
    return False
def ON_INTERRUPT(p):
    asked.set()
    if p["turnId"] != "rv-started": return None
    turn("completed", "rv-reply", status="interrupted"); return {{}}
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "/review"}], "t1")
        await h.until(lambda: h.session._turn.ids == (["rv-reply"] if between else ["rv-reply", "rv-started"]))
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "interrupted"

    run(tmp_path, body, script)


def test_interrupt_that_does_nothing_ends_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_mod, "INTERRUPT_TIMEOUT", 0.4)

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        await h.event("tool_started")
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "failed"
        assert "did not stop" in h.of("error")[0].data["message"]

    run(tmp_path, body, _HANG + "\ndef ON_INTERRUPT(p): return {}\n")


# ---- subagents ----

_CHILD = """
KID = "33333333-kid"
def PLAY(text, tid):
    item("started", type="subAgentActivity", id="a1", kind="started", agentThreadId=KID, agentPath="/root/kid")
    turn("started", "kt", KID)
    say("parent is done", "m1"); turn("completed", tid, status="completed")
    time.sleep(0.2)
    rid = next(ids); send({"id": rid, "method": "item/fileChange/requestApproval", "params": {"threadId": KID, "turnId": "kt", "itemId": "f"}})
    got = wait_answer(rid); say(json.dumps(got), "m2", KID)
    turn("completed", "kt", KID, status="completed")
    item("started", type="subAgentActivity", id="a2", kind="completed", agentThreadId=KID, agentPath="/root/kid")
"""


def test_turn_stays_open_while_a_subagent_runs(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        req = await h.event("request_opened")
        assert not h.of("turn_done")
        assert (req.turn_id, req.parent_id) == ("t1", "a1")
        await h.session.answer(req.data["request_id"], {"allow": False})
        assert (await h.event("turn_done")).data["ended"] == "normal"
        assert h.of("text")[1].parent_id == "a1"
        await h.until(lambda: any(e.data["tool_id"] == "a1" for e in h.of("tool_updated")))

    run(tmp_path, body, _CHILD)


def test_a_late_end_of_an_earlier_child_turn_does_not_end_the_newer_one(tmp_path: Path) -> None:
    """GPT's O5."""
    script = """
KID = "33333333-kid"
def PLAY(text, tid):
    item("started", type="subAgentActivity", id="a1", kind="started", agentThreadId=KID, agentPath="/root/kid")
    turn("started", "k1", KID); turn("completed", "k1", KID, status="completed"); turn("started", "k2", KID)
    turn("completed", tid, status="completed"); turn("completed", "k1", KID, status="completed")
    time.sleep(0.4); say("still here", "m2", KID); turn("completed", "k2", KID, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("go")
        assert [e.data["text"] for e in h.of("text")] == ["still here"]
        assert h.of("text")[0].turn_id == "t1"

    run(tmp_path, body, script)


def test_a_childs_question_ends_with_the_turn_that_asked_it(tmp_path: Path) -> None:
    """GPT's O6: the answer must not go into the child's next turn."""
    marker = tmp_path / "closed"
    script = f"""
KID = "33333333-kid"
def PLAY(text, tid):
    turn("started", "k1", KID)
    note("item/completed", threadId=KID, turnId="k1", item={{"type": "agentMessage", "id": "c1", "text": "Pick",
         "delivery": "async", "questions": [{{"title": "Pick", "options": ["A"]}}]}})
    turn("completed", "k1", KID, status="completed"); turn("started", "k2", KID)
    while not os.path.exists({str(marker)!r}): time.sleep(0.01)
    turn("completed", "k2", KID, status="completed"); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        await h.until(lambda: h.of("request_closed"), timeout=15)  # at once, not when everything ends
        closed = h.of("request_closed")[0]
        assert closed.data["request_id"] == h.of("request_opened")[0].data["request_id"]
        with pytest.raises(AdapterError):
            await h.session.answer(closed.data["request_id"], {"answers": {"Pick": "A"}})
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done")

    assert not run(tmp_path, body, script).sent("turn/steer")


def test_a_card_left_open_by_a_finished_turn_is_closed(tmp_path: Path) -> None:
    """GPT's O7: otherwise the session waits for ever on a card nobody can answer."""
    marker = tmp_path / "asked"
    script = f"""
def PLAY(text, tid):
    if text == "go":
        ask("item/commandExecution/requestApproval", itemId="x", command="one")
        while not os.path.exists({str(marker)!r}): time.sleep(0.01)
    turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        s = _bridge_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        try:
            await s.send(1, [{"type": "text", "text": "go"}])
            await h.until(lambda: s.state == "waiting")
            marker.write_text("go", encoding="utf-8")
            await h.until(lambda: s.state == "idle")
            await s.send(1, [{"type": "text", "text": "next"}])
            await h.until(lambda: s.state == "idle")
        finally:
            await s.stop()

    run(tmp_path, body, script)


def _bridge_session(h: Harness, tmp_path: Path) -> Session:
    return Session(
        session_id="s", folder=h.folder, harness="codex", adapter=h.adapter,
        log=EventLog(tmp_path / "events.jsonl"), meta_path=tmp_path / "session.json", app_dir=tmp_path,
        get_rules=lambda: Rules(), on_turn=lambda s, u: None, on_change=lambda: None,
        on_needs_you=lambda s: None, on_options=lambda n, o: None,
    )


def test_send_now_while_a_subagent_waits_for_an_answer(tmp_path: Path) -> None:
    """GPT's O9: parent done, child card open, a message queued, then Interrupt."""

    async def body(h: Harness) -> None:
        s = _bridge_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        try:
            await s.send(1, [{"type": "text", "text": "go"}])
            await s.send(1, [{"type": "text", "text": "next"}])
            await h.until(lambda: s.state == "waiting")
            await s.interrupt(1)
            await h.until(lambda: s.state == "idle")
            kinds = [r["kind"] for r in s.log.read()]
            assert kinds.count("request_closed") == 1
            await s.send_queued(1)
            await h.until(lambda: s.state == "waiting")  # the queued message ran as its own turn
        finally:
            await s.stop()

    h = run(tmp_path, body, _CHILD)
    stops = [m["params"] for m in h.sent("turn/interrupt")]
    assert stops == [{"threadId": "33333333-kid", "turnId": "kt"}]


def test_queued_message_is_sent_as_the_turn_ends(tmp_path: Path) -> None:
    """GPT's O7: the session sends it from inside the message loop, which must not block."""
    marker = tmp_path / "queued"
    script = f"""
def PLAY(text, tid):
    while not os.path.exists({str(marker)!r}): time.sleep(0.01)
    say("echo " + text, "m" + tid); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        s = _bridge_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        try:
            await s.send(1, [{"type": "text", "text": "one"}])
            await s.send(1, [{"type": "text", "text": "two"}])
            marker.write_text("go", encoding="utf-8")
            await h.until(lambda: len(h.sent("turn/start")) == 2 and s.state == "idle")
        finally:
            await s.stop()

    run(tmp_path, body, script)


def test_nothing_is_left_running_after_a_normal_end(tmp_path: Path) -> None:
    """A checklist with a step not ticked off, and a subagent Codex never reports as completed."""
    script = """
KID = "33333333-kid"
def PLAY(text, tid):
    note("turn/plan/updated", threadId=MAIN, turnId=tid, plan=[{"step": "a", "status": "completed"}, {"step": "b", "status": "pending"}])
    item("started", type="subAgentActivity", id="a1", kind="started", agentThreadId=KID, agentPath="/root/kid")
    turn("started", "k1", KID); turn("completed", "k1", KID, status="completed"); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("go")
        last = {e.data["tool_id"]: e.data["status"] for e in h.of("tool_updated")}
        assert last == {"checklist-ct1": "done", "a1": "done"}

    run(tmp_path, body, script)


# ---- options and plans ----


def test_set_option(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.session.set_option("mode", "ask")
        assert h.option("mode")["value"] == "ask"
        await h.session.set_option("effort", "high")
        await h.session.set_option("model", "gpt-6.3-astra")  # has no "high": its default is used
        assert (h.option("model")["value"], h.option("effort")["value"]) == ("gpt-6.3-astra", "low")
        for name, value in (("mode", "full"), ("model", "opus"), ("effort", "warp"), ("colour", "red")):
            with pytest.raises(AdapterError):
                await h.session.set_option(name, value)
        assert h.option("mode")["value"] == "ask"

    h = run(tmp_path, body)
    last = h.sent("thread/settings/update")[-1]["params"]
    assert (last["approvalPolicy"], last["model"], last["effort"]) == ("untrusted", "gpt-6.3-astra", "low")


def test_unconfirmed_change_ends_the_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = """
def EXTRA(msg):
    global CONFIRM
    if (msg.get("params") or {}).get("approvalsReviewer") == "auto_review": CONFIRM = False
    return False
"""

    async def body(h: Harness) -> None:
        await h.open()
        monkeypatch.setattr(codex_mod, "SETTINGS_TIMEOUT", 0.3)
        with pytest.raises(AdapterError, match="confirm"):
            await h.session.set_option("mode", "auto-review")
        assert (await h.event("turn_done")).data["ended"] == "failed"
        assert h.option("mode")["value"] == "default"
        with pytest.raises(AdapterError):
            await h.session.send([{"type": "text", "text": "x"}], "t1")

    run(tmp_path, body, script)


def test_no_turn_starts_while_a_change_is_waiting(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    global settings
    if (msg.get("params") or {}).get("approvalPolicy") == "untrusted":
        settings = {**settings, **msg["params"]}; reply(msg, {})
        def later():  # on its own thread, so an early turn/start would be logged first
            time.sleep(0.5); rec({"confirmed": True}); note("thread/settings/updated", threadId=MAIN, threadSettings=settings)
        threading.Thread(target=later, daemon=True).start(); return True
    return False
"""

    async def body(h: Harness) -> None:
        await h.open()
        change = asyncio.create_task(h.session.set_option("mode", "ask"))
        await asyncio.sleep(0.05)
        await h.turn("go")
        await change

    h = run(tmp_path, body, script)
    log = h.sent()
    assert log.index({"confirmed": True}) < next(i for i, m in enumerate(log) if m.get("method") == "turn/start")


def test_a_message_waiting_behind_a_failed_change_is_never_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """GPT's O1: the mode in force is unknown, so the waiting turn must not start."""
    script = """
def EXTRA(msg):
    global CONFIRM
    if (msg.get("params") or {}).get("approvalPolicy") == "untrusted": CONFIRM = False
    return False
"""

    async def body(h: Harness) -> None:
        await h.open()
        monkeypatch.setattr(codex_mod, "SETTINGS_TIMEOUT", 0.4)
        change = asyncio.create_task(h.session.set_option("mode", "ask"))
        await asyncio.sleep(0.1)
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        with pytest.raises(AdapterError):
            await change
        await asyncio.sleep(0.3)
        assert [e.data["ended"] for e in h.of("turn_done")] == ["failed"]

    assert not run(tmp_path, body, script).sent("turn/start")


_PLAN = """
def PLAY(text, tid):
    if text == "plan it": item("completed", type="plan", id="p" + tid, text="1. Do it")
    turn("completed", tid, status="completed")
"""


def test_plan_approval_switches_mode_then_implements(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open(mode="ask")
        await h.session.set_option("mode", "plan")
        await h.turn("plan it")
        assert h.of("request_opened")[0].data["plan"] == "1. Do it"
        await h.turn("Approved.", "t2")
        assert h.option("mode")["value"] == "ask"
        await h.session.set_option("mode", "plan")
        await h.turn("plan it", "t3")
        await h.turn("Rejected: smaller", "t4")
        assert h.option("mode")["value"] == "plan"
        await h.turn("Approved.", "t5")  # no plan is open any more: an ordinary message

    h = run(tmp_path, body, _PLAN)
    texts = [m["params"]["input"][0]["text"] for m in h.sent("turn/start")]
    assert texts == ["plan it", "Implement the plan.", "plan it", "Rejected: smaller", "Approved."]
    order = [(m["method"], m["params"].get("approvalPolicy")) for m in h.sent() if m.get("method") in
             ("thread/settings/update", "turn/start")]
    assert order[order.index(("turn/start", None)) + 1] == ("thread/settings/update", "untrusted")


def test_plan_approved_after_a_resume_asks_first(tmp_path: Path) -> None:
    """The mode before Plan is not known any more, so the strictest one that can write is used."""

    async def body(h: Harness) -> None:
        await h.open("11111111-aaaa", mode="plan")
        await h.turn("plan it")
        await h.turn("Approved.", "t2")
        assert h.option("mode")["value"] == "ask"

    run(tmp_path, body, _PLAN)


def test_plan_approval_that_cannot_switch_shows_the_plan_again(tmp_path: Path) -> None:
    script = _PLAN + """
def EXTRA(msg):
    if msg.get("method") == "thread/settings/update" and turn_no == 1 and (msg["params"]["collaborationMode"]["mode"] == "default"):
        error(msg, -32603, "not now"); return True
    return False
"""

    async def body(h: Harness) -> None:
        s = _bridge_session(h, tmp_path)
        await s.start({**OPEN, "mode": "plan"}, None)
        try:
            await s.send(1, [{"type": "text", "text": "plan it"}])
            await h.until(lambda: s.state == "waiting")
            await s.send(1, [{"type": "text", "text": "Approved."}])
            await h.until(lambda: [r["kind"] for r in s.log.read()].count("request_opened") == 2)
            await h.until(lambda: s.state != "working")
            assert s.options["mode"] == "plan"
            assert any("not now" in str(r["data"]) for r in s.log.read() if r["kind"] == "error")
        finally:
            await s.stop()

    h = run(tmp_path, body, script)
    assert len(h.sent("turn/start")) == 1


def test_plan_approval_cannot_write_without_the_sandbox(tmp_path: Path) -> None:
    """GPT's O2: a session opened in Plan skipped the check that its next mode may write."""

    async def body(h: Harness) -> None:
        await h.open(mode="plan")
        await h.turn("plan it")
        assert (await h.turn("Approved.", "t2")).data["ended"] == "interrupted"
        await h.event("request_opened", 2)
        assert "sandbox" in h.of("error")[0].data["message"]

    h = run(tmp_path, body, NO_SANDBOX + "\n" + _PLAN)
    assert len(h.sent("turn/start")) == 1
    assert all(m["params"]["sandboxPolicy"]["type"] == "readOnly" for m in h.sent("thread/settings/update"))


def test_an_interrupted_plan_is_no_longer_waiting_for_approval(tmp_path: Path) -> None:
    """GPT's O10: its card is gone, so a later "Approved." is an ordinary message."""
    script = """
def PLAY(text, tid):
    if text == "plan it": item("completed", type="plan", id="p", text="1. Do it")
    else: turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open(mode="plan")
        await h.session.send([{"type": "text", "text": "plan it"}], "t1")
        await h.event("request_opened")
        await h.session.interrupt()
        await h.event("turn_done")
        await h.turn("Approved.", "t2")
        assert h.option("mode")["value"] == "plan"

    h = run(tmp_path, body, script)
    assert h.sent("turn/start")[-1]["params"]["input"][0]["text"] == "Approved."


def test_an_answered_card_is_not_closed_again_as_lost(tmp_path: Path) -> None:
    """GPT's O11: the end of the turn can be handled before the answer's own clean-up."""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "push"}], "t1")
        req = await h.event("request_opened")
        await h.session.answer(req.data["request_id"], {"allow": False})
        end = {"threadId": "11111111-aaaa", "turn": {"id": "ct1", "status": "completed"}}
        await h.session._on_notification("turn/completed", end)
        assert h.of("turn_done") and not h.of("request_closed")

    run(tmp_path, body, _ASK)


# ---- blueprint limits ----


def test_restricted_session_is_pinned_to_read_only(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    got = [wait_answer(ask("item/fileChange/requestApproval", itemId="f")),
           wait_answer(ask("item/permissions/requestApproval", itemId="p", permissions={"fileSystem": {"write": ["C:\\\\"]}}))]
    rid = ask("item/commandExecution/requestApproval", itemId="x", command="git log")
    got.append(wait_answer(rid)); say(json.dumps(got)); turn("completed", tid, status="completed")
"""

    async def body(h: Harness) -> None:
        await h.open(tools="Read,Grep,Glob,Bash")
        assert h.option("mode")["value"] == "read-only"
        # The full list: these choices are also what the next, unrestricted chat is offered.
        assert len(h.option("mode")["choices"]) == 5
        assert [c["name"] for c in h.of("commands")[0].data["commands"]] == ["compact", "review"]
        for mode in ("default", "ask", "auto-review", "acceptEdits"):
            with pytest.raises(AdapterError, match="blueprint"):
                await h.session.set_option("mode", mode)
        await h.session.set_option("mode", "plan")
        await h.session.send([{"type": "text", "text": "go"}], "t1")
        req = await h.event("request_opened")
        assert req.data["tool"]["command"] == "git log"  # the only card
        await h.session.answer(req.data["request_id"], {"allow": True})
        await h.event("turn_done")
        assert json.loads(h.of("text")[0].data["text"]) == [
            {"decision": "decline"}, {"permissions": {}, "scope": "turn"}, {"decision": "accept"},
        ]

    h = run(tmp_path, body, script)
    config = h.sent("thread/start")[0]["params"]["config"]
    assert config["mcp_servers.searx.enabled"] is False and config["web_search"] == "disabled"


def test_limits_are_applied_again_on_resume(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open("11111111-aaaa", tools="Read,Bash", mode="default")
        assert h.option("mode")["value"] == "read-only"

    h = run(tmp_path, body)
    assert h.sent("thread/resume")[0]["params"]["config"]["web_search"] == "disabled"


# ---- picker, process ----


def test_plugin_skills_are_not_offered_when_tools_are_limited(tmp_path: Path) -> None:
    script = """
SKILLS = [{"name": "pdf:pdf", "description": "", "path": "p", "enabled": True, "pluginId": "pdf@x"},
          {"name": "mine", "description": "", "path": "m", "enabled": True, "pluginId": None}]
"""

    async def body(h: Harness) -> None:
        await h.open(tools="Read,Bash,Skill")
        assert [c["name"] for c in h.of("commands")[0].data["commands"]] == ["compact", "review", "mine"]

    run(tmp_path, body, script)


def test_probe_options_opens_no_thread(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        model, effort, mode = await h.adapter.probe_options(h.folder)
        assert (model["value"], effort["value"], mode["value"]) == ("gpt-6.3-astra", "medium", "default")
        assert set(effort["choices_by_model"]) == {"gpt-6.3-astra", "gpt-6-luna"}

    h = run(tmp_path, body)
    assert not h.sent("thread/start")


def test_capabilities_and_sessions(tmp_path: Path) -> None:
    adapter = CodexAdapter(["codex", "app-server"])
    assert adapter.name == "codex"
    assert adapter.capabilities() == Capabilities(images=True, triage=True, deny_note=False, app_rules=True, plain_only=True)
    assert asyncio.run(adapter.list_sessions(tmp_path)) == []


def test_argv_and_signature_follow_the_executable(tmp_path: Path) -> None:
    exe = tmp_path / "codex.exe"
    exe.write_bytes(b"one")
    argv = resolve_codex_argv(str(exe))
    assert argv == [str(exe), "app-server"]
    adapter = CodexAdapter(argv)
    before = adapter.options_signature()
    exe.write_bytes(b"another")
    assert before and adapter.options_signature() != before
    package = tmp_path / "node_modules" / "@openai" / "codex" / "package.json"
    package.parent.mkdir(parents=True)
    now = adapter.options_signature()
    package.write_text("{}", encoding="utf-8")
    assert adapter.options_signature() != now
    assert CodexAdapter([str(tmp_path / "gone" / "codex.exe"), "app-server"]).options_signature() is None


def _alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True).stdout
    return str(pid) in out


@pytest.mark.skipif(os.name != "nt", reason="Windows process tree")
def test_close_ends_the_whole_process_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(codex_mod, "CLOSE_TIMEOUT", 0.5)
    script = """
import subprocess
helper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
rec({"helper": helper.pid})
_main = main
def main(): _main(); time.sleep(60)
"""

    async def body(h: Harness) -> None:
        await h.open()
        pid = h.sent()[0]["helper"]
        assert _alive(pid)
        await h.session.close()
        until = time.monotonic() + 3  # Windows lists a process for a moment after it has ended
        while _alive(pid):
            assert time.monotonic() < until
            await asyncio.sleep(0.05)

    run(tmp_path, body, script)


def test_triage_server(tmp_path: Path) -> None:
    from bridge.adapter import ToolServer

    async def body(h: Harness) -> None:
        server = ToolServer("http://localhost/tools/test", "secret", ("look_at_tasks",), lambda: True)
        h.session = await h.adapter.open(h.folder, OPEN, None, h.emit, tool_server=server)

    h = run(tmp_path, body)
    params = h.sent("thread/start")[0]["params"]
    assert params["config"]["mcp_servers.bridge"]["http_headers"] == {"Authorization": "Bearer secret"}
