"""Tests for the Mistral Vibe adapter against a stand-in app server (vibe itself is never run)."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

import bridge.adapters.vibe as vibe_mod
from bridge.adapter import AdapterError, Capabilities
from bridge.adapters.vibe import VibeAdapter, resolve_vibe_argv
from bridge.adapters.vibe_options import NOTHING
from bridge.eventlog import EventLog
from bridge.events import Event
from bridge.manager import Manager
from bridge.rules import Rules
from bridge.session import Session
from tests import processes

# A stand-in for `vibe-app-server`. It logs every message to LOG, keeps saved sessions in STORE so that a second process
# finds them, refuses unknown fields, ignores the mode on resume, and goes on with a stale turn by itself, all as Vibe does.
_SERVER = r'''
import json, os, sys, threading, time

SID = "11111111-aaaa"
def model(alias, levels, thinking, images=False):
    return {"alias": alias, "displayName": alias.upper(), "thinking": thinking, "thinkingLevels": levels, "supportsImages": images}
MODELS = [model("glm", ["low", "medium", "high"], "high"), model("medium", ["off", "high"], "off", True)]
PRICES = {"glm": (1.0, 2.0, 0.5), "medium": (3.0, 4.0, None)}
SKILLS = [{"name": "pine", "description": "P", "userInvocable": True, "enabled": True}]
SOURCES = []
TRUST = {"status": "untrusted", "details": None}
BYPASS = False
GOES_ON_AFTER = 30  # by then Bridge has long stopped it, on any machine
TELLS = True
totals = {"p": 0, "c": 0, "o": 0}
now = {"agent": None, "model": "glm", "effort": "high", "turn": None, "limits": None}
children = {}
turn_no = 0
cards = iter(range(1, 1000))
answers = {}
answered = threading.Condition()
lock = threading.Lock()
store_lock = threading.Lock()  # a turn's thread and the message loop both save

ALLOWED = {
    "initialize": {"clientInfo", "capabilities"}, "initialized": set(), "config/read": {"sessionId", "cwd"}, "workspace/trust/status": {"cwd"},
    "session/start": {"agentConfig", "model", "reasoningEffort", "sessionOnly", "kind", "title"}, "session/resume": {"agentConfig", "sessionId", "historyLimit"},
    "session/read": {"sessionId", "history", "turns"}, "session/stop": {"sessionId", "reason"}, "runtime/read": {"sessionId"}, "account/read": {"sessionId"},
    "session/agent/update": {"sessionId", "agentName"}, "config/model/write": {"sessionId", "modelAlias", "reasoningEffort", "sessionOnly"},
    "turn/start": {"sessionId", "message"}, "turn/interrupt": {"sessionId", "expectedTurnId"}, "callback/result": {"sessionId", "result"},
    "session/subagents/interrupt": {"sessionId", "reason"}, "session/subagents/read": {"sessionId"}, "session/compact": {"sessionId", "extraInstructions"},
}
AGENT_CONFIG = {"mcpServers", "cwd", "agent", "trustWorkspace", "enabledTools", "disabledTools"}

def send(obj):
    with lock:
        sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
def rec(obj):
    with lock, open(LOG, "a", encoding="utf-8") as fh: fh.write(json.dumps({"pid": os.getpid(), **obj}) + "\n")
def store(**changes):
    with store_lock:
        try:
            with open(STORE, encoding="utf-8") as fh: data = json.load(fh)
        except OSError: data = {}
        if changes:
            data.update(changes)
            with open(STORE, "w", encoding="utf-8") as fh: json.dump(data, fh)
        return data
def note(method, **params): send({"jsonrpc": "2.0", "method": method, "params": {"sessionId": SID, **params}})
def reply(msg, result): send({"jsonrpc": "2.0", "id": msg["id"], "result": result})
def error(msg, code, text): send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": code, "message": text, "data": None}})
def entry(eid, etype, sid=SID, **fields):
    stamp = int(time.time() * 1000)
    note("history/entryAdded", turnId=now["turn"], sessionId=sid, entry={"id": eid, "type": etype, "createdAt": stamp, "updatedAt": stamp, "generationStatus": "in_progress", "relatedEntryId": None, **fields})
def patch(eid, *ops): note("history/entryUpdated", entryId=eid, patch=[{"op": o, "path": p, "value": v} for o, p, v in ops])
def say(text, eid="m1"): entry(eid, "message", role="assistant", content=[{"type": "text", "text": text}])
def stats():
    i, o, c = PRICES.get(now["model"], (0.0, 0.0, None))
    return {"sessionPromptTokens": totals["p"], "sessionCachedTokens": totals["c"], "sessionCompletionTokens": totals["o"],
            "inputPricePerMillion": i, "outputPricePerMillion": o, "cachedInputPricePerMillion": c, "contextTokens": totals["p"]}
def spend(p, c, o):
    totals["p"] += p; totals["c"] += c; totals["o"] += o
    note("session/statsUpdated", stats=stats(), contextWindow=1000)
def runtime():
    active = next((m for m in MODELS if m["alias"] == now["model"]), MODELS[0])
    return {"config": {"models": MODELS, "activeModel": {**active, "thinking": now["effort"]}}, "activeAgent": {"name": now["agent"]},
            "bypassToolPermissions": BYPASS, "skills": SKILLS, "tools": [], "stats": stats(), "contextWindow": 1000, "mcp": {"sources": SOURCES}}
def begin():
    global turn_no
    turn_no += 1; now["turn"] = f"vt{turn_no}"; store(last="in_progress", stale=now["turn"]); return now["turn"]
def started(tid): note("turn/started", turn={"id": tid, "sessionId": SID, "status": "in_progress"})
def done(status="completed", tid=None, err=None, stop=None):
    tid = tid or now["turn"]
    if now["turn"] == tid: now["turn"] = None
    store(last=status, stale=None)
    note("turn/completed", turn={"id": tid, "sessionId": SID, "status": status, "error": err, "stopReason": stop})
def child(cid, status, name="worker", **extra):
    children[cid] = status; store(kids=[c for c, s in children.items() if s in ("running", "blocked")])
    note("session/childSessionUpdated", childSession={"id": cid, "name": name, "status": {"type": status, **extra}, "tokenUsage": {}, "createdAt": born.setdefault(cid, int(time.time() * 1000)), "updatedAt": int(time.time() * 1000)})
born = {}
def kids(): return [{"id": c, "status": {"type": s}} for c, s in children.items()]
def spawn(cid="kid", eid="sp"):
    entry(eid, "effect", state={"status": "running", "outputText": ""}, detail={"toolName": "agents.spawn", "kind": "subagent", "agentName": "worker", "childSessionId": None, "input": {"task": "t", "agent": "generic"}})
    child(cid, "idle"); child(cid, "running")
    patch(eid, ("replace", "/detail/childSessionId", cid), ("replace", "/state/status", "completed"), ("replace", "/generationStatus", "completed"))
def ask(kind="shell", data=None, sid=SID, cid=None, question=None):
    """Open a request; returns its id. Its answer arrives in ANSWERS."""
    cid = cid or f"cb{next(cards)}"
    if question: detail = {"kind": "user_input", "request": {"questions": question}}
    else: detail = {"kind": "approval", "requiredPermissions": [], "reason": None, "choices": ["approve", "approve_for_session", "approve_permanently", "deny"],
                    "effect": {"toolName": "file_system.bash", "kind": kind, "input": data or {"command": "git push"}, "display": {}}}
    cb = {"id": cid, "callbackId": cid, "sessionId": sid, "turnId": now["turn"], "type": "callback", "title": "Approve", "detail": detail, "state": {"status": "open"}}
    if sid == SID: entry(cid, "callback", callbackId=cid, state={"status": "open"}, detail=detail)
    send({"jsonrpc": "2.0", "id": f"r-{cid}", "method": "callback/call", "params": {"callback": cb}})
    if sid != SID: child(sid, "blocked", callbackId=cid)
    return cid
def wait_answer(cid, timeout=8):
    with answered: answered.wait_for(lambda: cid in answers, timeout)
    return answers.get(cid)
def withdraw(cid, status="cancelled"): patch(cid, ("replace", "/state", {"status": status, "reason": "x"}), ("replace", "/generationStatus", "completed"))

def PLAY(text, tid): say("echo " + text); spend(100, 40, 10); done()
def ON_INTERRUPT(): done("interrupted")
def ON_CHILD_INTERRUPT():
    for cid, status in list(children.items()):
        if status in ("running", "blocked"): child(cid, "idle")
def COMPACT(msg): reply(msg, {"summary": "s", "state": {"session": {"id": SID}}})
def SUBAGENTS(): return []
def EXTRA(msg): return False
closed_cards = set()

def handle(msg):
    m, p = msg.get("method"), msg.get("params") or {}
    if m is None: return
    if EXTRA(msg): return
    extra = set(p) - ALLOWED.get(m, set())
    if m not in ALLOWED: return error(msg, "method_not_found", "Method not found: " + m)
    if extra or set(p.get("agentConfig") or {}) - AGENT_CONFIG: return error(msg, "invalid_params", f"Invalid request parameters {extra}")
    if m == "initialized": return
    if m == "initialize": reply(msg, {"serverInfo": {"name": "vibe-app-server", "version": "3.1.0"}, "processId": os.getpid()})
    elif m == "config/read": reply(msg, {"config": runtime()["config"]})
    elif m == "workspace/trust/status": reply(msg, TRUST)
    elif m == "account/read": reply(msg, {"account": {"status": "ready", "budget": {"usagePercentage": 4.4, "resetAt": "2027-01-01T00:00:00Z", "paygEnabled": False}}})
    elif m == "session/read":
        s = store()
        if p["sessionId"] != s.get("id"): return error(msg, "not_found", "Session not found")
        busy = now["turn"] is not None
        last = "interrupted" if s.get("last") == "in_progress" and not busy else s.get("last")
        reply(msg, {"state": {"session": {"id": SID, "status": {"type": "running" if busy else "idle"}}, "turns": [{"id": "x", "status": last}] if last else [], "childSessions": kids()}})
    elif m == "session/start":
        c = p["agentConfig"]; now["agent"] = c["agent"]; now["model"] = p.get("model") or now["model"]; now["effort"] = p.get("reasoningEffort") or now["effort"]
        store(id=SID, agent=now["agent"], model=now["model"], effort=now["effort"], last=None, stale=None)
        reply(msg, {"state": {"session": {"id": SID, "status": {"type": "idle"}}, "turns": []}})
    elif m == "session/resume":
        s = store()
        if p["sessionId"] != s.get("id"): return error(msg, "not_found", "Session not found")
        now.update(agent=s["agent"], model=s["model"], effort=s["effort"], limits=p["agentConfig"].get("enabledTools"))
        status = {"type": "idle"}
        if s.get("stale"):
            now["turn"] = s["stale"]; status = {"type": "running", "activeTurnId": s["stale"]}
            def go_on(tid=s["stale"]):
                time.sleep(GOES_ON_AFTER)
                if now["turn"] == tid: rec({"acted": now["limits"]}); started(tid); done()
            threading.Thread(target=go_on, daemon=True).start()
        for kid in s.get("kids") or []:  # a subagent that was at work goes on, too, in the saved mode
            children[kid] = "running"
            def kid_goes_on(kid=kid, agent=now["agent"]):
                time.sleep(GOES_ON_AFTER)
                if children[kid] == "running": rec({"acted": now["limits"], "kid": agent}); child(kid, "idle")
            threading.Thread(target=kid_goes_on, daemon=True).start()
        reply(msg, {"state": {"session": {"id": SID, "status": status}, "turns": [], "childSessions": kids() if TELLS else []}})
    elif m == "session/stop": reply(msg, {"closed": True})
    elif m == "runtime/read": reply(msg, {"runtime": runtime(), "ready": True})
    elif m == "session/agent/update":
        if p["agentName"] in ("auto-approve", "nope"): return error(msg, "invalid_params", "not available")
        now["agent"] = p["agentName"]; store(agent=now["agent"]); note("runtime/updated", runtime=runtime())
        reply(msg, {"runtime": runtime(), "status": "pending" if now["turn"] else "applied"})
    elif m == "config/model/write":
        now["model"] = p.get("modelAlias") or now["model"]; now["effort"] = p.get("reasoningEffort") or now["effort"]
        store(model=now["model"], effort=now["effort"]); note("runtime/updated", runtime=runtime())
        reply(msg, {"runtime": runtime(), "status": "applied", "rejected": False, "failures": []})
    elif m == "turn/start":
        if now["turn"]: return error(msg, "conflict", "A turn is already running")
        tid = begin(); reply(msg, {"turn": {"id": tid, "status": "in_progress"}}); started(tid)
        text = next((b["text"] for b in p["message"] if b["type"] == "text"), "")
        threading.Thread(target=PLAY, args=(text, tid), daemon=True).start()
    elif m == "turn/interrupt":
        if not now["turn"]: return error(msg, "conflict", "No active turn")
        if p["expectedTurnId"] != now["turn"]: return error(msg, "stale_turn", "stale")
        reply(msg, {"accepted": True}); ON_INTERRUPT()
    elif m == "callback/result":
        cid = p["result"]["callbackId"]
        if cid in closed_cards: return error(msg, "callback_closed", "Callback is closed")
        reply(msg, {"accepted": True})
        with answered: answers[cid] = p["result"].get("output"); answered.notify_all()
    elif m == "session/subagents/interrupt": reply(msg, {"results": []}); ON_CHILD_INTERRUPT()
    elif m == "session/subagents/read": reply(msg, {"subagents": SUBAGENTS()})
    elif m == "session/compact": threading.Thread(target=COMPACT, args=(msg,), daemon=True).start()

def main():
    rec({"env": {k: v for k, v in os.environ.items() if k.startswith("VIBE_")}, "cwd": os.getcwd()})
    for line in sys.stdin:
        msg = json.loads(line); rec(msg); handle(msg)
    rec({"eof": True})
'''

SID = "11111111-aaaa"
OPEN = {"model": "glm", "effort": "low", "mode": "ask"}
STALE = {"id": SID, "agent": "accept-edits", "model": "glm", "effort": "low", "last": "in_progress", "stale": "old"}


class Harness:
    """A session on the stand-in server, with its events and the server's log."""

    def __init__(self, tmp_path: Path, script: str = "", limits: Any = None) -> None:
        self.log, self.store = tmp_path / "server.jsonl", tmp_path / "store.json"
        self.folder = tmp_path / "wörk folder"
        self.folder.mkdir(exist_ok=True)
        self.data = tmp_path / "data"
        code = f"LOG = {str(self.log)!r}\nSTORE = {str(self.store)!r}\n{_SERVER}\n{script}\nmain()\n"
        path = tmp_path / "server.py"
        path.write_text(code, encoding="utf-8")
        self.adapter = VibeAdapter([sys.executable, "-X", "utf8", "-u", "-B", str(path)], self.data, limits)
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

    def logged(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text(encoding="utf-8").splitlines()]

    def sent(self, method: str | None = None) -> list[dict[str, Any]]:
        lines = [m for m in self.logged() if "method" in m or "result" in m or "error" in m]
        return lines if method is None else [m for m in lines if m.get("method") == method]

    def option(self, name: str) -> Any:
        return next(o for o in self.of("options")[-1].data["options"] if o["name"] == name)

    def usage(self, n: int = -1) -> dict[str, Any]:
        return self.of("usage")[n].data


def _walk(value: Any) -> list[Any]:
    if isinstance(value, dict):
        return [x for k, v in value.items() for x in [(k, v), *_walk(v)]]
    if isinstance(value, list):
        return [x for v in value for x in [v, *_walk(v)]]
    return [value]


def _check_nothing_forbidden_was_sent(h: Harness) -> None:
    """The design's hard limits, on everything a scenario sent to Vibe."""
    for msg in h.sent():
        for x in _walk(msg):
            key, value = x if isinstance(x, tuple) else (None, x)
            assert value not in ("approve_for_session", "approve_permanently", "auto-approve", "smart-approve"), msg
            assert key not in ("autoApprove", "pathScope", "path_scope", "targetLayer"), msg
        params = msg.get("params") or {}
        if msg.get("method") == "config/model/write" or (msg.get("method") == "session/start" and ("model" in params or "reasoningEffort" in params)):
            assert params.get("sessionOnly") is True, msg
        assert msg.get("method") not in ("config/write", "config/reload", "workspace/trust/decision"), msg
    for start in (m for m in h.logged() if "env" in m):
        assert start["env"]["VIBE_ENABLE_AUTO_APPROVE"] == start["env"]["VIBE_BYPASS_TOOL_PERMISSIONS"] == "false"


def run(tmp_path: Path, body: Callable[[Harness], Awaitable[None]], script: str = "", saved: dict[str, Any] | None = None, limits: Any = None) -> Harness:
    h = Harness(tmp_path, script, limits)
    if saved is not None:
        h.store.write_text(json.dumps(saved), encoding="utf-8")

    async def main() -> None:
        try:
            await asyncio.wait_for(body(h), 40)
        finally:
            if h.session is not None:
                await h.session.close()

    asyncio.run(main())
    _check_nothing_forbidden_was_sent(h)
    return h


# ---- opening ----


def mode_name(h: Harness, mode: str) -> str:
    return next(p.stem for p in (h.data / "vibe" / "agents").glob(f"*-{mode}.toml"))


def test_open_new(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        s = await h.open()
        assert s.harness_session_id == SID
        assert [e.kind for e in h.events] == ["options", "commands"]
        assert [h.option(n)["value"] for n in ("model", "effort", "mode")] == ["glm", "low", "ask"]
        assert [c["name"] for c in h.of("commands")[0].data["commands"]] == ["compact", "pine"]

    h = run(tmp_path, body)
    assert [m.get("method") for m in h.sent()][:2] == ["initialize", "initialized"]
    assert h.sent("session/start")[0]["params"] == {
        "agentConfig": {"cwd": str(h.folder), "agent": mode_name(h, "ask"), "disabledTools": ["cron"]}, "model": "glm", "reasoningEffort": "low", "sessionOnly": True,
    }
    start = h.logged()[0]
    assert os.path.normcase(start["cwd"]) == os.path.normcase(str(h.folder))
    assert json.loads(start["env"]["VIBE_AGENT_PATHS"]) == [str(h.data / "vibe" / "agents")]
    assert start["env"]["VIBE_ENABLE_BACKGROUND_PROCESSES"] == "false"


def test_defaults_are_the_operators_model_and_accept_edits(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        h.session = await h.adapter.open(h.folder, {}, None, h.emit)
        assert [h.option(n)["value"] for n in ("model", "effort", "mode")] == ["glm", "high", "accept-edits"]

    run(tmp_path, body)


@pytest.mark.parametrize(
    ("options", "script", "words"),
    [
        ({"model": "opus"}, "", ["opus", "glm, medium"]),
        ({"effort": "xhigh"}, "", ["xhigh", "low, medium, high"]),
        ({"mode": "auto-approve"}, "", ["auto-approve", "accept-edits"]),
        ({"tools": "Read,Grep"}, "", ["Grep", "Bash"]),
        ({"tools": "Read,mcp__nope"}, "", ["nope"]),
        ({}, "BYPASS = True", ["asking"]),
        ({}, "def EXTRA(msg):\n    if msg.get('method') == 'session/start': msg['params']['agentConfig']['agent'] = 'other'\n    return False", ["mode"]),
        ({}, "MODELS = []\ndef runtime(): return {'config': {'models': [], 'activeModel': None}}", ["no models"]),
        ({}, "def EXTRA(msg):\n    if msg.get('method') == 'session/start': return error(msg, 'unauthorized', 'Sign in first') or True\n    return False", ["Sign in first"]),
        (
            {},
            "def EXTRA(msg):\n    if msg.get('method') == 'session/start': return error(msg, 'internal', 'Missing MISTRAL_API_KEY environment variable for mistral provider') or True\n    return False",
            ["not signed in", "vibe --setup"],
        ),
        ({"tools": "Read,mcp__files"}, "SOURCES = [{'name': 'files', 'kind': 'server'}, {'name': 'files_two', 'kind': 'server'}]", ["apart"]),
    ],
)
def test_open_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, options: dict[str, str], script: str, words: list[str]) -> None:
    home = tmp_path / "vh"
    home.mkdir()
    (home / "config.toml").write_text('[[mcp_servers]]\nname = "files"\n', encoding="utf-8")
    monkeypatch.setenv("VIBE_HOME", str(home))

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError) as exc:
            await h.open(**options)
        for word in words:
            assert word in str(exc.value)

    h = run(tmp_path, body, script)
    assert not h.sent("turn/start")
    if h.logged():
        assert h.logged()[-1].get("eof")  # the child was closed


def test_a_broken_config_refuses_the_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config.toml").write_text("oops [", encoding="utf-8")
    monkeypatch.setenv("VIBE_HOME", str(tmp_path))

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="config.toml"):
            await h.open()

    assert not run(tmp_path, body).logged()


def test_blueprint_instructions_and_limits(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open(append_system_prompt="Be brief.", tools="Read,Grep,Glob,Bash", mode="plan")
        assert h.option("mode")["value"] == "read-only"
        assert [c["name"] for c in h.of("commands")[0].data["commands"]] == ["compact"]  # no Skill in the list
        await h.session.close()
        await h.open(SID, append_system_prompt="Be brief.", tools="Read,Grep,Glob,Bash", mode="plan")

    h = run(tmp_path, body)
    config = h.sent("session/start")[0]["params"]["agentConfig"]
    assert config["enabledTools"] == ["read_file", "bash", "git_bash", "powershell"]
    assert "Be brief." in (h.data / "vibe" / "agents" / f"{config['agent']}.toml").read_text(encoding="utf-8")
    assert h.sent("session/resume")[0]["params"]["agentConfig"]["enabledTools"] == config["enabledTools"]
    for start in (m for m in h.logged() if "env" in m):
        assert {start["env"][f"VIBE_ENABLE_{n}"] for n in ("SUBAGENTS", "CONNECTORS", "MCP")} == {"false"}


def test_nothing_is_written_into_the_folder_or_vibes_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "vh"
    home.mkdir()
    monkeypatch.setenv("VIBE_HOME", str(home))

    async def body(h: Harness) -> None:
        await h.open(append_system_prompt="Be brief.")
        await h.turn("hi")

    h = run(tmp_path, body)
    assert not list(home.iterdir()) and not list(h.folder.iterdir())


@pytest.mark.parametrize(("found", "trusted", "notice"), [(["AGENTS.md"], True, False), (["AGENTS.md", ".vibe/"], False, True)])
def test_trust_is_for_the_session_only(tmp_path: Path, found: list[str], trusted: bool, notice: bool) -> None:
    script = f'TRUST = {{"status": "untrusted", "details": {{"detectedFiles": {found!r}, "repoDetectedFiles": []}}}}'

    async def body(h: Harness) -> None:
        await h.open()
        assert bool(h.of("error")) is notice
        await h.session.close()
        await h.open(SID)
        assert len(h.of("error")) == int(notice)  # said once, not on every resume

    h = run(tmp_path, body, script)
    for method in ("session/start", "session/resume"):
        assert h.sent(method)[0]["params"]["agentConfig"].get("trustWorkspace", False) is trusted


# ---- resuming ----


def test_resume_switches_the_saved_mode_and_checks_it(tmp_path: Path) -> None:
    """Vibe ignores the mode it is given on resume."""

    async def body(h: Harness) -> None:
        await h.open(SID, mode="ask", effort="medium")
        assert [h.option(n)["value"] for n in ("model", "effort", "mode")] == ["glm", "medium", "ask"]

    h = run(tmp_path, body, saved={**STALE, "last": "completed", "stale": None})
    methods = [m["method"] for m in h.sent()]
    assert methods.index("session/resume") < methods.index("session/agent/update") < methods.index("config/model/write")
    assert len([m for m in h.logged() if "env" in m]) == 1  # no second process for a finished session


def test_an_unfinished_turn_is_settled_with_nothing_allowed_before_the_real_resume(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open(SID, append_system_prompt="Be brief.")
        assert "not continued" in h.of("error")[0].data["message"]
        assert (await h.turn("go on", "t9")).data["ended"] == "normal"

    h = run(tmp_path, body, saved=STALE)
    assert not [m for m in h.logged() if "acted" in m]
    first, second = h.sent("session/resume")
    assert first["pid"] != second["pid"]
    assert first["params"]["agentConfig"]["enabledTools"] == NOTHING.enabled
    assert "enabledTools" not in second["params"]["agentConfig"]
    env = next(m["env"] for m in h.logged() if "env" in m and m["pid"] == first["pid"])
    assert {env[f"VIBE_ENABLE_{n}"] for n in ("BACKGROUND_PROCESSES", "CONNECTORS", "MCP")} == {"false"}
    interrupt = h.sent("turn/interrupt")[0]
    assert interrupt["pid"] == first["pid"] and interrupt["params"]["expectedTurnId"] == "old"
    order = [(m["pid"], m.get("method") or "eof") for m in h.logged() if m.get("eof") or "method" in m]
    assert order.index((first["pid"], "eof")) < order.index((second["pid"], "session/resume"))


def unfinished(h: Harness) -> list[str]:
    return [p.name for p in (h.data / "vibe" / "unfinished").glob("*")]


@pytest.mark.scope
def test_a_subagent_that_was_still_working_is_settled_too(tmp_path: Path) -> None:
    """Its parent's turn had ended, so nothing Vibe saved says that anything was unfinished."""

    async def body(h: Harness) -> None:
        await h.open(mode="accept-edits")
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("tool_started")
        await h.until(lambda: not h.session._turn or h.session._turn.main_done)
        assert unfinished(h) == [SID]
        h.session._client.end_all()  # Vibe dies
        assert (await h.event("turn_done")).data["ended"] == "failed"
        await h.session.close()
        await h.open(SID, mode="read-only")
        assert "not continued" in h.of("error")[-1].data["message"] and unfinished(h) == []

    h = run(tmp_path, body, "def PLAY(text, tid): spawn(); done()")
    assert not [m for m in h.logged() if "acted" in m]
    settle, real = h.sent("session/resume")
    assert settle["params"]["agentConfig"]["enabledTools"] == NOTHING.enabled
    assert {m["pid"] for m in h.sent("session/subagents/interrupt")} == {settle["pid"]} != {real["pid"]}


@pytest.mark.scope
@pytest.mark.parametrize("tells", [True, False])
def test_a_subagent_nobody_knew_of_stops_the_open_at_once_and_the_next_one_settles_it(tmp_path: Path, tells: bool) -> None:
    """Say, the session was used in a terminal in between."""

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="again"):
            await h.open(SID)
        assert not [m for m in h.logged() if "acted" in m]
        if tells:
            await h.open(SID)
            assert (await h.turn("go on")).data["ended"] == "normal"

    script = "" if tells else "TELLS = False\ndef EXTRA(msg):\n    if msg.get('method') == 'session/agent/update': child('kid', 'running')\n    return False"
    h = run(tmp_path, body, script, saved={**STALE, "last": "completed", "stale": None, "kids": ["kid"]})
    assert not [m for m in h.logged() if "acted" in m]


def test_the_note_that_work_is_unfinished_goes_when_the_turn_ends(tmp_path: Path) -> None:
    script = "def PLAY(text, tid):\n    if text == 'wait': ask()\n    else: time.sleep(0.2); done()"

    async def body(h: Harness) -> None:
        await h.open()
        assert unfinished(h) == []
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        assert unfinished(h) == [SID]
        await h.event("turn_done")
        assert unfinished(h) == []
        await h.session.send([{"type": "text", "text": "wait"}], "t2")
        await h.event("request_opened")
        await h.session.interrupt()
        await h.event("turn_done", 2)
        assert unfinished(h) == []
        await h.session.send([{"type": "text", "text": "wait"}], "t3")
        await h.event("request_opened", 2)
        await h.session.close()
        assert unfinished(h) == [SID]

    run(tmp_path, body, script)


def test_an_unfinished_turn_that_will_not_stop_refuses_the_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vibe_mod, "SETTLE_TIMEOUT", 0.5)

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="unfinished"):
            await h.open(SID)

    h = run(tmp_path, body, "def ON_INTERRUPT(): pass", saved=STALE)
    assert len(h.sent("session/resume")) == 1


def test_a_session_that_comes_back_busy_is_refused(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    if msg.get("method") == "session/read": reply(msg, {"state": {"session": {"status": {"type": "idle"}}, "turns": [{"id": "x", "status": "completed"}]}}); return True
    return False
"""

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="working"):
            await h.open(SID)

    run(tmp_path, body, script, saved=STALE)


@pytest.mark.parametrize("early", ["started('early')", "child('kid', 'running')"])
def test_a_request_or_work_before_opening_has_finished(tmp_path: Path, early: str) -> None:
    script = f"""
def EXTRA(msg):
    if msg.get("method") == "session/agent/update": {early}; ask()
    return False
"""

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="before"):
            await h.open(SID)
        assert not h.of("request_opened")

    h = run(tmp_path, body, script, saved={**STALE, "last": "completed", "stale": None})
    assert all(m["params"]["result"]["output"]["decision"] == {"type": "deny"} for m in h.sent("callback/result"))


def test_resume_with_nothing_saved_starts_again_and_says_so(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open("gone")
        assert h.session.harness_session_id == SID
        assert "not found" in h.of("error")[0].data["message"]
        await h.turn("First words")
        assert h.of("title")[0].data["title"] == "First words"

    run(tmp_path, body)


def test_other_resume_errors_refuse_the_open(tmp_path: Path) -> None:
    script = "def EXTRA(msg):\n    if msg.get('method') == 'session/resume': return error(msg, 'internal_error', 'disk on fire') or True\n    return False"

    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="disk on fire"):
            await h.open(SID)

    assert not run(tmp_path, body, script, saved={**STALE, "last": "completed", "stale": None}).sent("session/start")


# ---- turns ----


def test_turn_title_usage_and_input(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        done = await h.turn("Fix the parser\nand add tests")
        assert (done.data, done.turn_id) == ({"ended": "normal"}, "t1")
        assert h.of("text")[0].data["text"].startswith("echo Fix")
        assert h.of("title")[0].data["title"] == "Fix the parser"
        await h.turn("again", "t2")
        assert len(h.of("title")) == 1 and [e.turn_id for e in h.of("usage")] == ["t1", "t2"]
        for n in (0, 1):  # 60 fresh at 1.0, 40 cached at 0.5, 10 out at 2.0
            assert h.usage(n) == {"model": "glm", "input": 60, "cache_read": 40, "output": 10, "dollars": pytest.approx(100e-6), "dollars_source": "subscription"}

    h = run(tmp_path, body)
    assert h.sent("turn/start")[0]["params"] == {"sessionId": SID, "message": [{"type": "text", "text": "Fix the parser\nand add tests"}]}


def test_long_title_is_cut_and_resume_keeps_the_title(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x" * 200)
        assert h.of("title")[0].data["title"] == "x" * 57 + "..."
        await h.session.close()
        await h.open(SID)
        await h.turn("hello", "t2")
        assert len(h.of("title")) == 1

    run(tmp_path, body)


def test_a_failed_turn_leaves_the_session_usable(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    if text == "bad": spend(100, 0, 5); ask(); time.sleep(0.1); done("failed", err={"message": "Allowance used up", "code": "rate_limit"})
    else: say("fine"); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("bad")).data["ended"] == "interrupted"
        assert "Allowance used up" in h.of("error")[0].data["message"]
        assert (h.usage()["dollars"], h.usage()["input"]) == (None, 100)
        assert (await h.turn("good", "t2")).data["ended"] == "normal"

    run(tmp_path, body, script)


@pytest.mark.parametrize("stop", ["limit", "length"])
def test_a_turn_vibe_cut_short_says_so(tmp_path: Path, stop: str) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "normal"
        assert "stopped early" in h.of("error")[0].data["message"]

    run(tmp_path, body, f"def PLAY(text, tid): done(stop={stop!r})")


def test_a_turn_that_does_not_start(tmp_path: Path) -> None:
    script = "def EXTRA(msg):\n    if msg.get('method') == 'turn/start': return error(msg, 'conflict', 'no') or True\n    return False"

    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "interrupted"
        assert "did not start" in h.of("error")[0].data["message"]
        assert h.usage()["dollars"] is None

    run(tmp_path, body, script)


def test_compact(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("/compact keep the names")).data["ended"] == "normal"
        assert h.of("history_cleared")[0].data == {"how": "compact"}
        assert h.usage() == {"model": "glm", "input": None, "cache_read": None, "output": None, "dollars": None, "dollars_source": "subscription"}
        assert not h.of("title")

    h = run(tmp_path, body)
    assert h.sent("session/compact")[0]["params"] == {"sessionId": SID, "extraInstructions": "keep the names"} and not h.sent("turn/start")


def test_interrupt_during_compaction_lets_it_finish_and_a_failed_one_is_shown(tmp_path: Path) -> None:
    marker = tmp_path / "interrupted"
    script = f"""
n = 0
def COMPACT(msg):
    global n; n += 1
    if n == 1:
        while not os.path.exists({str(marker)!r}): time.sleep(0.01)
        reply(msg, {{"summary": "s", "state": {{"session": {{"id": SID}}}}}})
    else: error(msg, "compaction_failed", "nothing to compact")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "/compact"}], "t1")
        await h.until(lambda: h.sent("session/compact"))
        await h.session.interrupt()
        marker.write_text("go", encoding="utf-8")
        assert "compaction" in (await h.event("error")).data["message"]
        assert (await h.event("turn_done")).data["ended"] == "normal"
        assert (await h.turn("/compact", "t2")).data["ended"] == "interrupted"
        assert "nothing to compact" in h.of("error")[-1].data["message"]

    run(tmp_path, body, script)


def test_a_turn_vibe_starts_by_itself(tmp_path: Path) -> None:
    marker = tmp_path / "start"

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("go")
        marker.write_text("go", encoding="utf-8")
        state = await h.event("state")
        assert state.data["state"] == "working"
        done = await h.event("turn_done", 2)
        assert done.turn_id == state.turn_id != "t1"

    script = (
        "def PLAY(text, tid):\n    done()\n"
        f"    while not os.path.exists({str(marker)!r}): time.sleep(0.01)\n"
        "    t = begin(); started(t); say('by myself', 'm2'); spend(10, 0, 1); done()"
    )
    run(tmp_path, body, script)


def test_describing_an_image_may_take_longer_than_starting_a_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vibe_mod, "START_TIMEOUT", 0.3)
    script = "def EXTRA(msg):\n    if msg.get('method') == 'turn/start': time.sleep(0.8)\n    return False"
    image = {"type": "image", "media_type": "image/png", "data": "QUJD"}

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "look"}, image], "t1")
        assert (await h.event("turn_done")).data["ended"] == "normal"
        assert (await h.turn("no image", "t2")).data["ended"] == "failed"

    run(tmp_path, body, script)


def test_send_while_working_is_refused(tmp_path: Path) -> None:
    marker = tmp_path / "sent"

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "a"}], "t1")
        with pytest.raises(AdapterError):
            await h.session.send([{"type": "text", "text": "b"}], "t2")
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done")

    run(tmp_path, body, f"def PLAY(text, tid):\n    while not os.path.exists({str(marker)!r}): time.sleep(0.01)\n    done()")


# ---- requests ----


def test_allow_deny_and_a_question(tmp_path: Path) -> None:
    script = """
def PLAY(text, tid):
    a = wait_answer(ask()); b = wait_answer(ask("file_write", {"filePath": "C:\\\\x", "content": "y"}))
    q = wait_answer(ask(question=[{"question": "Red?", "options": [{"label": "Yes"}, {"label": "No"}]}]))
    say(json.dumps([a, b, q])); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        first = await h.event("request_opened")
        assert (first.data["tool"]["command"], first.turn_id) == ("git push", "t1")
        await h.session.answer(first.data["request_id"], {"allow": True})
        second = await h.event("request_opened", 2)
        await h.session.answer(second.data["request_id"], {"allow": False, "note": "no"})
        third = await h.event("request_opened", 3)
        await h.session.answer(third.data["request_id"], {"answers": {"Red?": "Maybe"}})
        await h.event("turn_done")
        a, b, q = json.loads(h.of("text")[0].data["text"])
        assert (a["decision"], b["decision"]) == ({"type": "approve"}, {"type": "deny"})
        assert q["result"]["answers"] == [{"question": "Red?", "answer": "Maybe", "isOther": True}]
        assert not h.of("request_closed")  # the session records the operator's own answers
        with pytest.raises(AdapterError):
            await h.session.answer(first.data["request_id"], {"allow": True})

    h = run(tmp_path, body, script)
    acks = [m for m in h.sent() if "result" in m and str(m.get("id")).startswith("r-")]
    assert len(acks) == 3 and all(m["result"]["accepted"] is True for m in acks)


@pytest.mark.parametrize(("mode", "plain"), [("accept-edits", True), ("ask", False)])
def test_the_rules_may_judge_a_plain_command_in_the_usual_mode_only(tmp_path: Path, mode: str, plain: bool) -> None:
    async def body(h: Harness) -> None:
        await h.open(mode=mode)
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        card = await h.event("request_opened")
        # Vibe has no sandbox, so only the strict half of the rules may let it through.
        assert (card.data.get("plain_command", False), card.data["outside_sandbox"]) == (plain, plain)
        await h.session.answer(card.data["request_id"], {"allow": False})
        await h.event("turn_done")

    run(tmp_path, body, "def PLAY(text, tid): wait_answer(ask()); done()")


@pytest.mark.parametrize("status", ["cancelled", "expired"])
def test_a_withdrawn_card_closes_once(tmp_path: Path, status: str) -> None:
    marker = tmp_path / "opened"

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("request_opened")
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done")
        closed = h.of("request_closed")
        assert [e.data["outcome"] for e in closed] == ["lost"]
        assert closed[0].data["request_id"] == h.of("request_opened")[0].data["request_id"]

    script = (
        "def PLAY(text, tid):\n    c = ask()\n"
        f"    while not os.path.exists({str(marker)!r}): time.sleep(0.01)\n"
        f"    withdraw(c, {status!r}); time.sleep(0.1); done()"
    )
    run(tmp_path, body, script)


def test_a_card_withdrawn_before_it_was_handled_is_never_shown(tmp_path: Path) -> None:
    marker = tmp_path / "closed"
    script = f"""
def PLAY(text, tid):
    with lock:  # both in one write, so Bridge reads them together
        real = sys.stdout; import io; sys.stdout = buf = io.StringIO()
    withdrawn = ask(); withdraw(withdrawn)
    spawn(); c = ask(sid="kid", cid="kidcard"); child("kid", "running"); child("kid", "idle")
    sys.stdout = real; real.write(buf.getvalue()); real.flush()
    while not os.path.exists({str(marker)!r}): time.sleep(0.01)
    done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        async with asyncio.timeout(15):
            while True:
                replies = {m.get("id") for m in h.logged()}
                if (
                    {"r-cb1", "r-kidcard"} <= replies
                    and not h.session._tasks
                    and not h.session._client._request_tasks
                    and h.session._client._queue.empty()
                ):
                    break
                await asyncio.sleep(0.01)
        marker.write_text("go", encoding="utf-8")
        assert (await h.event("turn_done")).data["ended"] == "normal"
        opened, closed = h.of("request_opened"), h.of("request_closed")
        assert len(opened) == len(closed)  # none left hanging
        assert (await h.turn("y", "t2")).data["ended"] == "normal"

    run(tmp_path, body, script)


def test_an_answer_vibe_does_not_take_ends_the_session(tmp_path: Path) -> None:
    """The request may still be open in Vibe, and its card is gone, so the turn could wait for ever."""
    script = "def PLAY(text, tid): ask()\ndef EXTRA(msg):\n    if msg.get('method') == 'callback/result': return error(msg, 'invalid_params', 'odd') or True\n    return False"

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        card = await h.event("request_opened")
        with pytest.raises(AdapterError):
            await h.session.answer(card.data["request_id"], {"allow": False})
        assert (await h.event("turn_done")).data["ended"] == "failed"
        assert len(h.of("request_closed")) == 1 and "did not take" in h.of("error")[0].data["message"]

    run(tmp_path, body, script)


@pytest.mark.parametrize("code", ["callback_closed", "not_found"])
def test_an_answer_that_comes_too_late_closes_the_card(tmp_path: Path, code: str) -> None:
    script = f"""
answered = threading.Event()
_handle = handle
def handle(msg):
    if msg.get("method") == "callback/result":
        error(msg, {code!r}, 'gone')
        answered.set()
        return
    _handle(msg)
def PLAY(text, tid):
    ask()
    answered.wait(10)
    done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        card = await h.event("request_opened")
        with pytest.raises(AdapterError, match="no longer open"):
            await h.session.answer(card.data["request_id"], {"allow": True})
        assert h.of("request_closed")[0].data["outcome"] == "lost"
        await h.event("turn_done")
        assert len(h.of("request_closed")) == 1

    run(tmp_path, body, script)


def test_a_card_still_open_when_the_turn_ends_is_closed_first(tmp_path: Path) -> None:
    marker = tmp_path / "opened"

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("request_opened")
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done")
        kinds = [e.kind for e in h.events]
        assert kinds.index("request_closed") < kinds.index("turn_done")

    run(tmp_path, body, f"def PLAY(text, tid):\n    ask()\n    while not os.path.exists({str(marker)!r}): time.sleep(0.01)\n    done()")


def test_requests_bridge_does_not_know_are_refused(tmp_path: Path) -> None:
    script = """
got_callback = threading.Event()
def EXTRA(msg):
    if msg.get("method") == "callback/result":
        got_callback.set()
    return False
def PLAY(text, tid):
    send({"jsonrpc": "2.0", "id": "odd", "method": "clientTool/writeTextFile", "params": {"path": "x"}})
    cb = {"callbackId": "eye", "sessionId": SID, "title": "Retina", "detail": {"kind": "retina_scan"}}
    send({"jsonrpc": "2.0", "id": "r-eye", "method": "callback/call", "params": {"callback": cb}})
    with answered:
        answered.wait_for(lambda: "odd" in answers, 10)
    got_callback.wait(10)
    done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x")
        messages = " ".join(e.data["message"] for e in h.of("error"))
        assert "clientTool/writeTextFile" in messages and "Retina" in messages
        assert not h.of("request_opened")

    h = run(tmp_path, body, script)
    assert "error" in next(m for m in h.sent() if m.get("id") == "odd")
    assert "error" in h.sent("callback/result")[0]["params"]["result"]


# ---- settings ----


def test_every_option_changes_mid_session(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.session.set_option("mode", "acceptEdits")
        assert h.option("mode")["value"] == "accept-edits"
        await h.session.set_option("model", "medium")
        assert (h.option("model")["value"], h.option("effort")["value"]) == ("medium", "off")  # low is not one of its efforts
        await h.session.set_option("effort", "high")
        assert h.option("effort")["value"] == "high"
        for name, value in (("mode", "auto-approve"), ("model", "opus"), ("effort", "low"), ("colour", "red")):
            with pytest.raises(AdapterError):
                await h.session.set_option(name, value)
        assert [h.option(n)["value"] for n in ("model", "effort", "mode")] == ["medium", "high", "accept-edits"]

    h = run(tmp_path, body)
    assert [m["params"]["agentName"] for m in h.sent("session/agent/update")] == [mode_name(h, "accept-edits")]


def test_a_refused_change_keeps_the_old_mode(tmp_path: Path) -> None:
    script = "def EXTRA(msg):\n    if msg.get('method') == 'session/agent/update': return error(msg, 'invalid_params', 'excluded') or True\n    return False"

    async def body(h: Harness) -> None:
        await h.open()
        with pytest.raises(AdapterError, match="excluded"):
            await h.session.set_option("mode", "accept-edits")
        assert (await h.turn("still works")).data["ended"] == "normal"

    run(tmp_path, body, script)


@pytest.mark.parametrize(
    "script",
    [
        "def EXTRA(msg): return msg.get('method') == 'session/agent/update'",  # never answered
        "def EXTRA(msg):\n    if msg.get('method') == 'session/agent/update': msg['params']['agentName'] = 'other'\n    return False",
        "def EXTRA(msg):\n    global BYPASS\n    if msg.get('method') == 'session/agent/update': BYPASS = True\n    return False",
    ],
)
def test_an_unconfirmed_change_ends_the_session_and_nothing_waiting_is_sent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, script: str) -> None:
    monkeypatch.setattr(vibe_mod, "SETTINGS_TIMEOUT", 0.4)

    async def body(h: Harness) -> None:
        await h.open()
        change = asyncio.create_task(h.session.set_option("mode", "accept-edits"))
        await asyncio.sleep(0)  # it holds the lock now
        await h.session.send([{"type": "text", "text": "now?"}], "t1")
        with pytest.raises(AdapterError):
            await change
        assert (await h.event("turn_done")).data["ended"] == "failed"
        assert "mode" in h.of("error")[0].data["message"] or "asking" in h.of("error")[0].data["message"]
        await asyncio.sleep(0.2)

    assert not run(tmp_path, body, script).sent("turn/start")


def test_a_turn_waits_for_a_change_that_is_being_confirmed(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    if msg.get("method") == "session/agent/update" and "held" not in msg:
        msg["held"] = True
        def later(): time.sleep(0.3); rec({"confirmed": 1}); handle(msg)
        threading.Thread(target=later, daemon=True).start(); return True
    return False
"""

    async def body(h: Harness) -> None:
        await h.open()
        change = asyncio.create_task(h.session.set_option("mode", "accept-edits"))
        await asyncio.sleep(0.05)
        await h.turn("x")
        await change

    log = run(tmp_path, body, script).logged()
    confirmed = next(i for i, m in enumerate(log) if "confirmed" in m)
    assert confirmed < next(i for i, m in enumerate(log) if m.get("method") == "turn/start")


def test_a_model_change_vibe_takes_back_is_followed(tmp_path: Path) -> None:
    """Changed during a turn, it is only a promise, and Vibe may find that the conversation does not fit the new model."""
    marker = tmp_path / "changed"
    script = f"""
def PLAY(text, tid):
    if text == "slow":
        while not os.path.exists({str(marker)!r}): time.sleep(0.01)
        done(); time.sleep(0.1); now.update(model="glm", effort="low"); note("runtime/updated", runtime=runtime())
    else: spend(100, 40, 10); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "slow"}], "t1")
        await h.until(lambda: h.sent("turn/start"))
        await h.session.set_option("model", "medium")
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done")
        await h.until(lambda: h.option("model")["value"] == "glm" and h.option("effort")["value"] == "low")
        await h.turn("next", "t2")
        assert (h.usage()["model"], h.usage()["dollars"]) == ("glm", pytest.approx(100e-6))

    run(tmp_path, body, script)


def test_figures_older_than_what_vibe_took_back_do_not_bring_it_again(tmp_path: Path) -> None:
    """Vibe says what it takes back while Bridge still waits for the figures it asked for before (ON-066)."""
    marker = tmp_path / "changed"
    script = f"""
late = False
def EXTRA(msg):
    global late
    if msg.get("method") != "runtime/read" or not late: return False
    late, old = False, json.loads(json.dumps(runtime()))
    now.update(model="glm", effort="low"); note("runtime/updated", runtime=runtime()); reply(msg, {{"runtime": old, "ready": True}})
    return True
def PLAY(text, tid):
    global late
    while not os.path.exists({str(marker)!r}): time.sleep(0.01)
    late = True; done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.until(lambda: h.sent("turn/start"))
        await h.session.set_option("model", "medium")
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done")
        assert (h.option("model")["value"], h.option("effort")["value"]) == ("glm", "low")

    run(tmp_path, body, script)


def test_a_model_taken_back_right_behind_the_yes_is_followed(tmp_path: Path) -> None:
    """Both are there before Bridge has gone on with the change, and there is no turn whose figures would put it right (ON-066)."""
    armed = tmp_path / "armed"
    script = f"""
import io
_handle = handle
def handle(msg):
    if msg.get("method") != "config/model/write" or not os.path.exists({str(armed)!r}): return _handle(msg)
    with lock: real = sys.stdout; sys.stdout = buf = io.StringIO()
    _handle(msg); now.update(model="glm", effort="low"); note("runtime/updated", runtime=runtime())
    sys.stdout = real; real.write(buf.getvalue()); real.flush()
"""

    async def body(h: Harness) -> None:
        await h.open()
        armed.write_text("go", encoding="utf-8")
        await h.session.set_option("model", "medium")
        await h.until(lambda: (h.option("model")["value"], h.option("effort")["value"]) == ("glm", "low"), timeout=10)

    run(tmp_path, body, script)


def test_a_mode_vibe_changes_by_itself_ends_the_session(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "failed"
        assert "mode" in h.of("error")[0].data["message"]

    run(tmp_path, body, "def PLAY(text, tid): now['agent'] = 'other'; note('runtime/updated', runtime=runtime()); time.sleep(0.5); done()")


@pytest.mark.parametrize(("name", "value"), [("mode", "read-only"), ("model", "medium")])
def test_a_change_made_while_the_last_figures_are_read(tmp_path: Path, name: str, value: str) -> None:
    """Those figures are older than the change, so they must not undo it, or look like Vibe's own doing."""
    marker = tmp_path / "changed"
    script = f"""
def wait_marker():
    while not os.path.exists({str(marker)!r}): time.sleep(0.01)
def EXTRA(msg):
    if msg.get("method") == "session/subagents/read" and "held" not in msg:
        msg["held"] = True
        threading.Thread(target=lambda: (wait_marker(), handle(msg)), daemon=True).start(); return True
    return False
def PLAY(text, tid): spawn(); child("kid", "idle"); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.until(lambda: h.sent("session/subagents/read"))
        await h.session.set_option(name, value)
        marker.write_text("go", encoding="utf-8")
        assert (await h.event("turn_done")).data["ended"] == "normal"
        assert h.option(name)["value"] == value and not h.of("error")

    run(tmp_path, body, script)


def test_a_mode_vibe_changes_while_a_turn_is_starting(tmp_path: Path) -> None:
    script = """
def EXTRA(msg):
    if msg.get("method") == "turn/start" and "held" not in msg:
        msg["held"] = True; now["agent"] = "other"; note("runtime/updated", runtime=runtime())
        threading.Thread(target=lambda: (time.sleep(0.5), handle(msg)), daemon=True).start(); return True
    return False
"""

    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "failed"
        assert "mode" in h.of("error")[0].data["message"] and not h.of("text")

    run(tmp_path, body, script)


def test_vibe_no_longer_asking_ends_the_session(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "failed"
        assert "asking" in h.of("error")[0].data["message"]

    run(tmp_path, body, "def PLAY(text, tid):\n    global BYPASS\n    BYPASS = True; note('runtime/updated', runtime=runtime()); time.sleep(0.5); done()")


# ---- interrupt ----


def test_interrupt_in_the_first_moment(tmp_path: Path) -> None:
    marker = tmp_path / "interrupted"
    script = f"""
def wait_marker():
    while not os.path.exists({str(marker)!r}): time.sleep(0.01)
def EXTRA(msg):
    if msg.get("method") == "turn/start" and "held" not in msg:
        msg["held"] = True
        threading.Thread(target=lambda: (wait_marker(), handle(msg)), daemon=True).start(); return True
    return False
def PLAY(text, tid): pass
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await asyncio.gather(h.session.interrupt(), h.session.interrupt())
        marker.write_text("go", encoding="utf-8")
        assert (await h.event("turn_done")).data["ended"] == "interrupted"
        assert h.usage()["dollars"] is None and h.usage()["dollars_source"] == "subscription"
        await h.session.interrupt()  # nothing to interrupt
        assert len(h.of("turn_done")) == 1

    run(tmp_path, body, script)


def test_interrupt_with_a_card_open_and_a_message_right_after(tmp_path: Path) -> None:
    script = "def PLAY(text, tid):\n    if text == 'x': c = ask(); wait_answer(c, 5)\n    else: say('ok'); done()\ndef ON_INTERRUPT(): withdraw('cb1'); done('interrupted')"

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("request_opened")
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "interrupted"
        assert (await h.turn("next", "t2")).data["ended"] == "normal"

    run(tmp_path, body, script)


def test_a_turn_that_will_not_stop_ends_the_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vibe_mod, "INTERRUPT_TIMEOUT", 0.4)

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("context")
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "failed"
        assert "did not stop" in h.of("error")[0].data["message"]

    run(tmp_path, body, "def PLAY(text, tid): spend(5, 0, 1)\ndef ON_INTERRUPT(): pass")


@pytest.mark.scope
@pytest.mark.parametrize("told_late", [False, True])
def test_interrupt_and_close_leave_no_process_behind(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, told_late: bool) -> None:
    """Git Bash cuts the link to a command's parent while it runs, so every process here is cut off from the start.
    Bridge may hear that the command began only after the operator's Interrupt (ON-066)."""
    told, interrupted = asyncio.Event(), asyncio.Event()
    hear = vibe_mod.VibeAdapterSession._on_notification

    async def heard(self: Any, method: str, params: dict[str, Any]) -> None:
        about_command = '"sh"' in json.dumps(params)
        if about_command and told_late:
            await interrupted.wait()
        await hear(self, method, params)
        if about_command:
            told.set()

    monkeypatch.setattr(vibe_mod.VibeAdapterSession, "_on_notification", heard)
    script = """
import subprocess
def run_command(name):
    middle = "import subprocess, sys; from pathlib import Path; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], stdin=subprocess.DEVNULL); Path(sys.argv[1]).write_text(str(p.pid))"
    subprocess.run([sys.executable, "-c", middle, name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
def PLAY(text, tid):
    folder = os.path.dirname(text)
    if text.endswith("first"): run_command(text); done("interrupted"); return  # Vibe's own doing, not the operator's
    run_command(os.path.join(folder, "server"))
    time.sleep(0.1)  # the clock the command's start is read from moves in steps of 16 ms
    entry("sh", "effect", state={"status": "running"}, detail={"toolName": "file_system.bash", "kind": "shell", "input": {"command": "x"}})
    run_command(text)
"""

    def alive(path: Path) -> bool:
        return processes.alive(int(path.read_text()))

    async def body(h: Harness) -> None:
        first, server, command = tmp_path / "first", tmp_path / "server", tmp_path / "command"
        await h.open()
        assert (await h.turn(str(first))).data["ended"] == "interrupted"
        await h.session.send([{"type": "text", "text": str(command)}], "t2")
        await h.until(lambda: command.exists() and command.read_text())
        if not told_late:
            await asyncio.wait_for(told.wait(), 15)
        await asyncio.sleep(0.2)  # so that the command is older than the Interrupt, by more than a step of that clock
        await h.session.interrupt()
        interrupted.set()
        await h.event("turn_done", 2)
        await h.until(lambda: not alive(command))
        assert alive(first) and alive(server)  # started before the interrupted command, on purpose
        await h.session.close()
        await h.until(lambda: not alive(first) and not alive(server))

    run(tmp_path, body, script)


def test_a_subagent_used_again_does_not_reach_back_to_its_first_turn(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("one")
        between = time.time()
        await asyncio.sleep(0.05)
        await h.session.send([{"type": "text", "text": "two"}], "t2")
        await h.until(lambda: h.session._running)
        assert h.session._began["kid"] > between
        await h.session.interrupt()
        await h.event("turn_done", 2)

    run(tmp_path, body, "def PLAY(text, tid):\n    if text == 'one': spawn(); child('kid', 'idle'); done()\n    else: child('kid', 'running')")


# ---- subagents ----


def test_the_turn_stays_open_while_a_subagent_works(tmp_path: Path) -> None:
    script = """
def SUBAGENTS(): return [{"sessionId": "kid", "status": "idle", "usage": {"inputTokens": 50, "cachedInputTokens": 10, "outputTokens": 5}, "costUsd": 0.25, "pricingFallback": False}]
def PLAY(text, tid):
    spawn(); spend(100, 40, 10); say("started"); done()
    time.sleep(0.3); a = wait_answer(ask(sid="kid")); rec({"kid": a}); child("kid", "running"); child("kid", "idle")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        card = await h.event("request_opened")
        agent = next(e for e in h.of("tool_started") if e.data["name"] == "agent")
        assert (card.turn_id, card.parent_id) == ("t1", agent.data["tool_id"]) and not h.of("turn_done")
        await h.session.answer(card.data["request_id"], {"allow": True})
        assert (await h.event("turn_done")).data["ended"] == "normal"
        assert h.usage() == {"model": "glm", "input": 100, "cache_read": 50, "output": 15, "dollars": pytest.approx(0.25 + 100e-6), "dollars_source": "subscription"}

    h = run(tmp_path, body, script)
    assert h.sent("callback/result")[0]["params"]["sessionId"] == "kid"


def test_interrupt_reaches_a_subagent_whose_parent_has_just_finished(tmp_path: Path) -> None:
    script = """
calls = 0
def PLAY(text, tid): spawn(); done(); ask(sid="kid")
def ON_CHILD_INTERRUPT():
    global calls; calls += 1
    if calls == 1: child("kid2", "running")  # one more starts while the first is being stopped
    child("kid", "idle")
    if calls > 1: child("kid2", "idle")
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("request_opened")
        await h.session.interrupt()
        assert (await h.event("turn_done")).data["ended"] == "interrupted"
        assert h.usage()["dollars"] is None

    h = run(tmp_path, body, script)
    assert len(h.sent("session/subagents/interrupt")) >= 2


# ---- usage ----


def test_costs_that_cannot_be_known(tmp_path: Path) -> None:
    marker = tmp_path / "changed"
    script = f"""
PRICES["medium"] = (0.0, 0.0, None)
def PLAY(text, tid):
    if text == "auto": entry("ck", "checkpoint", kind="compaction", details={{"trigger": "automatic"}}); patch("ck", ("replace", "/generationStatus", "completed"))
    if text == "slow":
        while not os.path.exists({str(marker)!r}): time.sleep(0.01)
    if text == "agent": spawn(); child("kid", "idle")
    spend(100, 40, 10); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("auto")
        assert (h.usage()["dollars"], h.usage()["input"]) == (None, 60) and h.of("history_cleared")
        await h.turn("plain", "t2")
        assert h.usage()["dollars"] is not None  # one unknown turn does not spoil the next
        await h.session.send([{"type": "text", "text": "slow"}], "t3")
        await h.session.set_option("model", "medium")
        marker.write_text("go", encoding="utf-8")
        await h.event("turn_done", 3)
        assert h.usage()["dollars"] is None  # the model changed on the way
        await h.turn("free?", "t4")
        assert (h.usage()["dollars"], h.usage()["model"]) == (None, "medium")  # no price is not a price of zero
        await h.session.set_option("model", "glm")
        await h.turn("agent", "t5")
        assert h.usage()["dollars"] is None  # Vibe did not report the subagent's cost
        await h.session.send([{"type": "text", "text": "look"}, {"type": "image", "media_type": "image/png", "data": "QUJD"}], "t6")
        await h.event("turn_done", 6)
        assert h.usage()["dollars"] is None  # another model described the image
        assert all(e.data["dollars_source"] == "subscription" for e in h.of("usage"))

    run(tmp_path, body, script)


@pytest.mark.parametrize(
    ("price", "known"),
    [((None, 2.0, None), False), ((1.0, None, None), False), ((0.0, 2.0, 0.5), False), ((1.0, 2.0, None), True), ((1.0, 2.0, 0.0), True)],
)
def test_every_kind_of_token_used_needs_a_price(tmp_path: Path, price: tuple[float | None, ...], known: bool) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x")
        assert (h.usage()["dollars"] is not None) is known and h.usage()["input"] == 60

    run(tmp_path, body, f'PRICES["glm"] = {price!r}')


@pytest.mark.parametrize("figures", [{"costUsd": 0.0}, {"costUsd": 0.1, "status": "interrupted"}, {"costUsd": 0.1, "status": "failed"}, {"costUsd": None}])
def test_a_subagents_cost_that_is_not_certain(tmp_path: Path, figures: dict[str, Any]) -> None:
    kid = {"sessionId": "kid", "status": "idle", "usage": {"inputTokens": 50, "cachedInputTokens": 10, "outputTokens": 5}, "pricingFallback": False, **figures}

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x")
        assert (h.usage()["dollars"], h.usage()["output"]) == (None, 15)

    run(tmp_path, body, f"def SUBAGENTS(): return [{kid!r}]\ndef PLAY(text, tid): spawn(); child('kid', 'idle'); spend(100, 40, 10); done()")


def test_figures_missed_once_are_not_charged_to_a_later_turn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vibe_mod, "FIGURES_TIMEOUT", 0.4)
    script = """
def EXTRA(msg): return msg.get("method") == "session/subagents/read" and turn_no == 1
def SUBAGENTS(): return [{"sessionId": c, "status": "idle", "usage": {"inputTokens": 10, "cachedInputTokens": 0, "outputTokens": 1}, "costUsd": 0.5, "pricingFallback": False} for c in children]
def PLAY(text, tid):
    if text != "plain": spawn(text, "sp-" + text); child(text, "idle")
    spend(100, 40, 10); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("kid1", "t1")  # this turn's figures are missed: its timeout may run out on purpose
        monkeypatch.setattr(vibe_mod, "FIGURES_TIMEOUT", 30.0)
        await h.turn("plain", "t2")
        await h.turn("kid2", "t3")
        assert [u.data["dollars"] for u in h.of("usage")] == [None, None, pytest.approx(0.5 + 100e-6)]
        assert h.usage()["output"] == 11  # kid2's and its parent's, not kid1's as well

    run(tmp_path, body, script)


def test_a_subagent_missing_from_a_reply_is_not_charged_later(tmp_path: Path) -> None:
    script = """
def SUBAGENTS(): return [] if turn_no == 1 else [{"sessionId": "kid", "status": "idle", "usage": {"inputTokens": 10, "outputTokens": 7}, "costUsd": 0.7, "pricingFallback": False}]
def PLAY(text, tid): child("kid", "running"); child("kid", "idle"); spend(100, 40, 10); done()
"""

    async def body(h: Harness) -> None:
        await h.open()
        for n in (1, 2, 3):
            await h.turn("x", f"t{n}")
        assert [u.data["dollars"] for u in h.of("usage")] == [None, None, pytest.approx(100e-6)]
        assert [u.data["output"] for u in h.of("usage")] == [10, 10, 10]  # what kid used before cannot be told apart

    run(tmp_path, body, script)


def test_usage_after_a_resume_starts_from_vibes_totals(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open(SID)
        await h.turn("x")
        assert (h.usage()["input"], h.usage()["output"]) == (60, 10)

    run(tmp_path, body, 'totals.update(p=9000, c=100, o=700)', saved={**STALE, "last": "completed", "stale": None})


def test_figures_that_do_not_come_leave_the_cost_unknown_and_the_turn_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vibe_mod, "FIGURES_TIMEOUT", 0.3)
    script = "def EXTRA(msg): return msg.get('method') == 'runtime/read' and turn_no > 0"

    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "normal"
        assert h.usage()["dollars"] is None

    run(tmp_path, body, script)


@pytest.mark.parametrize("head", ['[[models]]\nalias = "glm"', "[models.glm]"])
def test_a_model_paid_for_elsewhere_is_not_plan_usage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, head: str) -> None:
    (tmp_path / "config.toml").write_text(f'{head}\nname = "g"\nprovider = "openrouter"\n', encoding="utf-8")
    monkeypatch.setenv("VIBE_HOME", str(tmp_path))

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x")
        assert h.usage()["dollars"] is None

    run(tmp_path, body)


def test_the_allowance_is_read_after_a_turn(tmp_path: Path) -> None:
    class Limits:
        replies: list[Any] = []

        def note(self, reply: dict[str, Any], now: float) -> bool:
            self.replies.append(reply)
            return True

    limits = Limits()

    async def body(h: Harness) -> None:
        await h.open()
        await h.turn("x")
        await h.until(lambda: limits.replies)

    run(tmp_path, body, limits=limits)
    assert limits.replies[0]["account"]["budget"]["usagePercentage"] == 4.4


# ---- ending ----


def test_exit_in_the_middle_of_a_turn(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "failed"
        assert "exited" in h.of("error")[0].data["message"]
        assert h.usage()["dollars"] is None
        with pytest.raises(AdapterError):
            await h.session.send([{"type": "text", "text": "y"}], "t2")

    run(tmp_path, body, "def PLAY(text, tid): spend(1, 0, 0); os._exit(3)")


def test_unknown_and_unreadable_messages_do_not_stop_the_session(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        await h.open()
        assert (await h.turn("x")).data["ended"] == "normal"
        assert len(h.of("error")) == 2

    run(tmp_path, body, "def PLAY(text, tid):\n    note('session/odd'); note('session/odd'); sys.stdout.write('not json\\n'); sys.stdout.flush(); say('ok'); done()")


# ---- together with Bridge's own session ----


def make_session(h: Harness, tmp_path: Path, on_turn: Callable[..., None] = lambda *_: None) -> Session:
    return Session(
        session_id="s1", folder=h.folder, harness="vibe", adapter=h.adapter, log=EventLog(tmp_path / "events.jsonl"),
        meta_path=tmp_path / "session.json", app_dir=tmp_path, get_rules=lambda: Rules(), on_turn=on_turn,
        on_change=lambda: None, on_needs_you=lambda _s: None, on_options=lambda *_: None,
    )


def test_a_queued_message_is_sent_once_when_the_turn_has_ended(tmp_path: Path) -> None:
    marker = tmp_path / "queued"

    async def body(h: Harness) -> None:
        s = make_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        h.session = s._adapter_session
        await s.send(1, [{"type": "text", "text": "one"}])
        await s.send(1, [{"type": "text", "text": "two"}])
        marker.write_text("go", encoding="utf-8")
        await h.until(lambda: len(h.sent("turn/start")) == 2 and s.state == "idle")
        await s.stop()

    script = (
        "def PLAY(text, tid):\n"
        f"    while not os.path.exists({str(marker)!r}): time.sleep(0.01)\n"
        "    say(text, 'm-' + text); spend(1, 0, 1); done()"
    )
    h = run(tmp_path, body, script)
    assert [m["params"]["message"][0]["text"] for m in h.sent("turn/start")] == ["one", "two"]


def test_a_failed_turn_keeps_the_queued_message_for_the_operator(tmp_path: Path) -> None:
    marker = tmp_path / "queued"

    async def body(h: Harness) -> None:
        s = make_session(h, tmp_path)
        await s.start(dict(OPEN), None)
        h.session = s._adapter_session
        await s.send(1, [{"type": "text", "text": "one"}])
        await s.send(1, [{"type": "text", "text": "two"}])
        marker.write_text("go", encoding="utf-8")
        await h.until(lambda: s.state == "idle")
        await asyncio.sleep(0.2)  # a message sent wrongly would be out by then
        assert len(h.sent("turn/start")) == 1 and s._queued_blocks is not None
        await s.send_queued(1)
        await h.until(lambda: len(h.sent("turn/start")) == 2)
        await s.stop()

    script = (
        "def PLAY(text, tid):\n"
        f"    while not os.path.exists({str(marker)!r}): time.sleep(0.01)\n"
        "    done('failed', err={'message': 'no'})"
    )
    run(tmp_path, body, script)


def test_stop_with_a_card_open_then_resume(tmp_path: Path) -> None:
    turns: list[dict[str, Any]] = []

    async def body(h: Harness) -> None:
        s = make_session(h, tmp_path, lambda _s, usage: turns.append(usage))
        await s.start(dict(OPEN), None)
        await s.send(1, [{"type": "text", "text": "x"}])
        await h.until(lambda: s.state == "waiting")
        await s.stop()
        assert s.state == "stopped"
        assert [(u["input"], u["dollars"]) for u in turns] == [(60, None)]  # counted once, at an unknown cost
        s.incarnation += 1
        await s.start(dict(s.options), s.harness_session_id)
        assert s.state == "idle" and s.options["mode"] == "ask"
        await s.stop()

    h = run(tmp_path, body, "def PLAY(text, tid): spend(100, 40, 10); ask()")
    assert not [m for m in h.logged() if "acted" in m]


# ---- the adapter ----


def test_probe_opens_no_session(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        options = await h.adapter.probe_options(h.folder)
        assert [o["value"] for o in options] == ["glm", "high", "accept-edits"]
        assert set(options[1]["choices_by_model"]) == {"glm", "medium"}

    h = run(tmp_path, body)
    assert not h.sent("session/start") and h.logged()[-1].get("eof")


def test_adapter_basics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "vibe-app-server.exe"
    exe.write_text("one")
    monkeypatch.setenv("VIBE_HOME", str(tmp_path / "vh"))
    adapter = VibeAdapter(resolve_vibe_argv(str(exe)), tmp_path)
    assert adapter.name == "vibe"
    assert adapter.capabilities() == Capabilities(images=True, triage=True, deny_note=False, app_rules=True, plain_only=True, helper_kinds=frozenset({"folder", "web"}))
    assert asyncio.run(adapter.list_sessions(tmp_path)) == []
    first = adapter.options_signature()
    exe.write_text("another build")
    second = adapter.options_signature()
    (tmp_path / "vh").mkdir()
    (tmp_path / "vh" / "config.toml").write_text("x = 1")
    third = adapter.options_signature()
    assert first and len({first, second, third}) == 3
    assert VibeAdapter([str(tmp_path / "gone.exe")], tmp_path).options_signature() is not None


# ---- helpers (ON-039) ----

_TOOLS = """
_plain = runtime
TOOLS, HOOKS = {tools!r}, {hooks!r}
def runtime(): return {{**_plain(), "tools": [{{"name": t}} for t in TOOLS], "hooksCount": HOOKS}}
"""


def _tools(*names: str, hooks: Any = 0) -> str:
    return _TOOLS.format(tools=list(names), hooks=hooks)


@pytest.mark.parametrize(
    ("kind", "tool", "enabled"),
    [("folder", "read_file", ["read_file"]), ("web", "web_search", ["web_search", "connector_web_search_web_search"])],
)
def test_a_helper_is_held_to_its_list(tmp_path: Path, kind: str, tool: str, enabled: list[str]) -> None:
    async def body(h: Harness) -> None:
        await h.open(helper=kind, mode="accept-edits", append_system_prompt="Report.")
        assert h.option("mode")["value"] == "read-only"
        await h.turn("hello")
        await h.session.close()
        await h.open(SID, helper=kind, mode="accept-edits", append_system_prompt="Report.")

    h = run(tmp_path, body, _tools(tool))
    for method in ("session/start", "session/resume"):
        [sent] = h.sent(method)
        config = sent["params"]["agentConfig"]
        assert config["enabledTools"] == enabled
        assert "Report." in (h.data / "vibe" / "agents" / f"{config['agent']}.toml").read_text(encoding="utf-8")
        assert config["agent"].endswith("-read-only")
    for start in (m for m in h.logged() if "env" in m):
        assert {start["env"][f"VIBE_ENABLE_{n}"] for n in ("SUBAGENTS", "MCP")} == {"false"}
        assert (start["env"].get("VIBE_ENABLE_CONNECTORS") == "false") is (kind == "folder")
    assert ("*.env" in json.dumps(json.loads(h.logged()[0]["env"]["VIBE_TOOLS"]).get("read_file"))) is (kind == "folder")


@pytest.mark.parametrize(
    "script",
    [_tools("read_file", "web_fetch"), _tools("read_file", "bash"), _tools(), _tools("read_file", hooks=1), _tools("read_file", hooks=None)],
    ids=["web_fetch", "bash", "no-list", "a-hook", "hooks-unknown"],
)
def test_a_helper_with_other_tools_gets_no_brief(tmp_path: Path, script: str) -> None:
    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="helper"):
            await h.open(helper="folder")

    h = run(tmp_path, body, script)
    assert h.sent("turn/start") == [] and h.logged()[-1].get("eof") is True


def test_a_resumed_helper_is_checked_again(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        with pytest.raises(AdapterError, match="bash"):
            await h.open(SID, helper="folder")

    run(tmp_path, body, _tools("read_file", "bash"), saved={"id": SID, "agent": "x", "model": "glm", "effort": "low", "last": "completed", "stale": None})


def test_hooks_keep_a_helper_from_starting(tmp_path: Path) -> None:
    async def body(h: Harness) -> None:
        (h.folder / ".vibe").mkdir()
        (h.folder / ".vibe" / "hooks.toml").write_text("", encoding="utf-8")
        with pytest.raises(AdapterError, match="hooks.toml"):
            await h.open(helper="folder")
        assert h.logged() == []  # Vibe was not started
        with pytest.raises(AdapterError, match="both"):
            await h.open(helper="both")
        assert h.logged() == []

    run(tmp_path, body, _tools("read_file"))


_ASKS = """
def request(name, kind, data):
    cid = f"cb{next(cards)}"
    detail = {"kind": "approval", "requiredPermissions": [], "reason": None, "choices": ["approve", "approve_for_session", "deny"],
              "effect": {"toolName": name, "kind": kind, "input": data, "display": {"summary": "Searching the web: 'x'", "verb": "Searching"}}}
    send({"jsonrpc": "2.0", "id": f"r-{cid}", "method": "callback/call", "params": {"callback": {"id": cid, "callbackId": cid, "sessionId": SID,
          "turnId": now["turn"], "type": "callback", "title": "Approve", "detail": detail, "state": {"status": "open"}}}})
    return wait_answer(cid, 1.5)
def PLAY(text, tid):
    got = [request("connector_web_search.web_search", "web_search", {"query": "x"}), request("connector_web_search.open_url", "web_fetch", {"url": "http://x"})]
    say(json.dumps(got)); done()
"""


@pytest.mark.parametrize(("kind", "tool", "approved", "cards"), [("web", "web_search", 1, ["web_fetch"]), ("folder", "read_file", 0, ["web_search", "web_fetch"])])
def test_only_a_web_helpers_searches_are_approved(tmp_path: Path, kind: str, tool: str, approved: int, cards: list[str]) -> None:
    async def body(h: Harness) -> None:
        await h.open(helper=kind)
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("turn_done")
        # What is not approved goes to the session like any request, and that refuses it (test_session.py).
        assert [e.data["tool"]["name"] for e in h.of("request_opened")] == cards
        answers = json.loads(h.of("text")[0].data["text"])
        assert [a and a["decision"]["type"] for a in answers] == ["approve" if n < approved else None for n in range(2)]

    run(tmp_path, body, _tools(tool) + _ASKS)


# ---- a helper's session and this adapter together (ON-039) ----

_ASKS_FOR_ENV = """
def PLAY(text, tid):
    entry("e1", "effect", state={"status": "running"}, detail={"toolName": "read_file", "kind": "file_read", "input": {"file_path": ".env"}, "display": {}})
    got = wait_answer(ask(kind="file_read", data={"file_path": ".env"}), 5)
    patch("e1", ("replace", "/state/status", "failed"), ("replace", "/generationStatus", "completed"))
    say("answered " + str(got and got["decision"]["type"])); done()
"""
_TALKS_FIRST = """
def EXTRA(msg):
    if msg.get("method") != "callback/result": return False
    note("session/updated", session={"id": SID})
    reply(msg, {"accepted": True})
    with answered: answers[msg["params"]["result"]["callbackId"]] = msg["params"]["result"].get("output"); answered.notify_all()
    return True
"""
_NEVER_REPLIES = """
def EXTRA(msg):
    if msg.get("method") == "callback/result": note("session/updated", session={"id": SID}); return True
    return False
"""


async def _helper_session(tmp_path: Path, script: str) -> tuple[Any, Any]:
    h = Harness(tmp_path, _tools("read_file") + _ASKS_FOR_ENV + script)
    manager = Manager(tmp_path / "app", {"vibe": h.adapter}, tmp_path / "rules.json", on_turn=lambda s, u: None, on_change=lambda: None, on_needs_you=lambda s: None)
    helper = {"question": "q", "kind": "folder", "lead": "x", "open": True}
    session = await manager.create(h.folder, "vibe", {"model": "glm", "effort": "low", "helper": "folder"}, relation="helper", helper=helper)
    await session.send(session.incarnation, [{"type": "text", "text": "Read .env"}], origin="lead")
    return manager, session


@pytest.mark.parametrize("script", ["", _TALKS_FIRST])
def test_a_refusal_does_not_wait_for_what_vibe_says_first(tmp_path: Path, script: str) -> None:
    """Bridge refuses a helper's request from inside the event that brought it. Vibe tells what follows from the answer before it confirms the answer."""

    async def run() -> None:
        manager, session = await _helper_session(tmp_path, script)
        try:
            async with asyncio.timeout(10):
                while session.state != "idle":
                    await asyncio.sleep(0.02)
            assert "answered deny" in "".join(r["data"]["text"] for r in session.log.read() if r["kind"] == "text")
        finally:
            await asyncio.wait_for(manager.stop_all(), 10)

    asyncio.run(run())


def test_closing_does_not_wait_for_an_event_that_is_stuck(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(vibe_mod, "CLOSE_TIMEOUT", 0.5)

    async def run() -> None:
        h = Harness(tmp_path, 'def PLAY(text, tid): say("hi"); time.sleep(6); done()')

        async def stuck(event: Event) -> None:
            h.events.append(event)
            if event.kind == "text":
                await asyncio.Event().wait()

        h.emit = stuck  # type: ignore[method-assign]
        await h.open()
        await h.session.send([{"type": "text", "text": "x"}], "t1")
        await h.event("text")
        await asyncio.wait_for(h.session.close(), 5)

    asyncio.run(run())


def test_stopping_does_not_wait_for_a_stuck_answer(tmp_path: Path) -> None:
    async def run() -> None:
        manager, session = await _helper_session(tmp_path, _NEVER_REPLIES)
        async with asyncio.timeout(10):
            while not any(r["kind"] == "request_closed" for r in session.log.read()):
                await asyncio.sleep(0.02)
        await asyncio.sleep(0.1)
        await asyncio.wait_for(manager.stop_all(), 8)
        assert session.state == "stopped"

    asyncio.run(run())


def test_triage_server(tmp_path: Path) -> None:
    from bridge.adapter import ToolServer

    async def body(h: Harness) -> None:
        server = ToolServer("http://localhost/tools/test", "secret", ("look_at_tasks",), lambda: True)
        h.session = await h.adapter.open(h.folder, OPEN, None, h.emit, tool_server=server)

    h = run(tmp_path, body)
    params = h.sent("session/start")[0]["params"]
    assert params["agentConfig"]["mcpServers"][0]["headers"] == {"Authorization": "Bearer secret"}
