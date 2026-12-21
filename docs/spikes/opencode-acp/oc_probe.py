"""Throwaway ACP probe for `opencode acp` (opencode 1.19.5): handshake, optional prompts, full wire log.

Usage (from any folder; the scratch repo must be OUTSIDE the Bridge repo):

    python oc_probe.py <scratch_repo> <wire_out.jsonl> [--load SID] [step ...]

Steps, run in order after session/new (or session/load with --load):
  text                 a one-turn prompt; permission requests answered allow_once
  @deny:text           same, but permission requests answered reject_once
  @always:text         same, but permission requests answered allow_always (spike only)
  @cancel:N:text       send session/cancel N seconds after the prompt starts
  @hold:N:text         leave permission requests unanswered, cancel the turn after N seconds,
                       then answer the held requests "cancelled"
  @img:text            prompt with red.png (next to this script) attached
  @call:method=json    a raw call; "$SID" in the json is replaced with the session id
  @wait:N              just read notifications for N seconds

Every JSON-RPC line in and out is appended to <wire_out.jsonl> as {"dir": "in"|"out", "raw": ...}.
Running prompts spends OpenCode Go subscription quota (small one-turn checks are pre-approved).
"""
import base64
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
args = sys.argv[1:]
repo = args.pop(0)
wire_path = args.pop(0)
load_sid = None
if args and args[0] == "--load":
    args.pop(0)
    load_sid = args.pop(0)
steps = args

exe = os.environ.get("OC_EXE") or shutil.which("opencode")
log = open(wire_path, "a", encoding="utf-8")
proc = subprocess.Popen(
    [exe, "acp"],
    stdin=subprocess.PIPE,
    stdout=subprocess.PIPE,
    stderr=open(str(Path(wire_path).with_suffix(".stderr.log")), "ab"),
    cwd=repo,
)
inbox: "queue.Queue[dict | None]" = queue.Queue()


def reader() -> None:
    for line in proc.stdout:
        line = line.decode("utf-8", "replace").strip()
        if not line:
            continue
        log.write(json.dumps({"dir": "in", "raw": line[:200000]}) + "\n")
        log.flush()
        try:
            inbox.put(json.loads(line))
        except Exception:
            print("NONJSON", line[:300])
    inbox.put(None)


threading.Thread(target=reader, daemon=True).start()


def send(obj: dict) -> None:
    data = json.dumps(obj)
    log.write(json.dumps({"dir": "out", "raw": data[:200000]}) + "\n")
    log.flush()
    proc.stdin.write((data + "\n").encode())
    proc.stdin.flush()


nid = [0]


def short(o, n=1500) -> str:
    s = json.dumps(o)
    return s if len(s) <= n else s[:n] + "...(%d)" % len(s)


POLICY = {"kind": "allow_once", "cancel_after": None}
HELD: list = []


def handle(m: dict, sid: str | None) -> None:
    if "method" in m and "id" in m:
        print("AGENT REQUEST", short(m, 6000))
        if m["method"] == "session/request_permission" and POLICY["kind"] == "hold":
            HELD.append(m["id"])
            print("HOLDING permission request", m["id"])
        elif m["method"] == "session/request_permission":
            opts = m["params"].get("options", [])
            pick = next((o for o in opts if o.get("kind") == POLICY["kind"]), None)
            if pick is None:
                send({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": {"outcome": "cancelled"}}})
                print("ANSWERED cancelled (no option of kind", POLICY["kind"], ")")
            else:
                send({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": {"outcome": "selected", "optionId": pick["optionId"]}}})
                print("ANSWERED with", pick)
        else:
            send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not supported by probe"}})
    elif "method" in m:
        u = m.get("params", {}).get("update", {})
        kind = u.get("sessionUpdate")
        if kind in ("agent_message_chunk", "agent_thought_chunk", "user_message_chunk"):
            print(kind, short(u.get("content"), 300))
        else:
            print("NOTIFY", m["method"], short(m.get("params"), 3000))
    else:
        print("OTHER", short(m))


def call(method: str, params: dict, timeout: float = 240, sid: str | None = None):
    nid[0] += 1
    my = nid[0]
    send({"jsonrpc": "2.0", "id": my, "method": method, "params": params})
    end = time.time() + timeout
    cancel_at = (
        time.time() + POLICY["cancel_after"]
        if (POLICY["cancel_after"] and method == "session/prompt")
        else None
    )
    while time.time() < end:
        if cancel_at and time.time() > cancel_at:
            cancel_at = None
            send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": params["sessionId"]}})
            print("CANCEL SENT")
            while HELD:
                held = HELD.pop(0)
                send({"jsonrpc": "2.0", "id": held, "result": {"outcome": {"outcome": "cancelled"}}})
                print("ANSWERED held", held, "cancelled")
        try:
            m = inbox.get(timeout=0.5)
        except queue.Empty:
            continue
        if m is None:
            print("PROCESS ENDED")
            return None
        if m.get("id") == my and "method" not in m:
            print("RESPONSE", method, short(m, 8000))
            return m
        handle(m, sid)
    print("TIMEOUT", method)
    return None


def drain(seconds: float, sid: str | None) -> None:
    end = time.time() + seconds
    while time.time() < end:
        try:
            m = inbox.get(timeout=0.5)
        except queue.Empty:
            continue
        if m is None:
            print("PROCESS ENDED")
            return
        handle(m, sid)


call(
    "initialize",
    {
        "protocolVersion": 1,
        "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
        "clientInfo": {"name": "probe", "version": "0.0.1"},
    },
    60,
)
if load_sid:
    r = call("session/load", {"sessionId": load_sid, "cwd": repo, "mcpServers": []}, 120, load_sid)
    sid = load_sid
else:
    r = call("session/new", {"cwd": repo, "mcpServers": []}, 120)
    sid = (r or {}).get("result", {}).get("sessionId")
print("SESSION", sid)
drain(4, sid)

for p in steps:
    POLICY["kind"] = "allow_once"
    POLICY["cancel_after"] = None
    if p.startswith("@call:"):
        method, _, params = p[6:].partition("=")
        call(method, json.loads(params.replace("$SID", sid)), 120, sid)
        drain(2, sid)
        continue
    if p.startswith("@wait:"):
        drain(float(p[6:]), sid)
        continue
    prompt: list[dict] = []
    if p.startswith("@img:"):
        p = p[5:]
        b = base64.b64encode((HERE / "red.png").read_bytes()).decode()
        prompt = [{"type": "text", "text": p}, {"type": "image", "mimeType": "image/png", "data": b}]
    else:
        if p.startswith("@deny:"):
            POLICY["kind"] = "reject_once"
            p = p[6:]
        elif p.startswith("@always:"):
            POLICY["kind"] = "allow_always"
            p = p[8:]
        if p.startswith("@hold:"):
            POLICY["kind"] = "hold"
            p = "@cancel:" + p[6:]
        if p.startswith("@cancel:"):
            n, _, p = p[8:].partition(":")
            POLICY["cancel_after"] = float(n)
        prompt = [{"type": "text", "text": p}]
    call("session/prompt", {"sessionId": sid, "prompt": prompt}, 300, sid)
    drain(2, sid)

proc.stdin.close()
time.sleep(1.5)
if proc.poll() is None:
    print("still running after stdin close; killing")
    proc.kill()
else:
    print("exited after stdin close, code", proc.returncode)
