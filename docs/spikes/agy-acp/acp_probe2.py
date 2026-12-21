"""Throwaway ACP probe: handshake with `agy acp`, optionally run prompts, log every message."""
import json, subprocess, sys, threading, queue, shutil, time

repo = sys.argv[1]
prompts = sys.argv[2:]          # each: text, or "@model:<id>" to try setting model, or "@img" for an image prompt
log = open("wire.jsonl", "a", encoding="utf-8")
proc = subprocess.Popen([shutil.which("agy"), "acp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=open("stderr.log", "ab"), cwd=repo)
inbox = queue.Queue()
def reader():
    for line in proc.stdout:
        line = line.decode("utf-8", "replace").strip()
        if not line: continue
        log.write(json.dumps({"dir": "in", "raw": line[:20000]}) + "\n"); log.flush()
        try: inbox.put(json.loads(line))
        except Exception: print("NONJSON", line[:300])
    inbox.put(None)
threading.Thread(target=reader, daemon=True).start()
def send(obj):
    data = json.dumps(obj)
    log.write(json.dumps({"dir": "out", "raw": data[:5000]}) + "\n"); log.flush()
    proc.stdin.write((data + "\n").encode()); proc.stdin.flush()
nid = [0]
def short(o, n=1500):
    s = json.dumps(o); return s if len(s) <= n else s[:n] + "...(%d)" % len(s)
POLICY = {"kind": "allow_once", "cancel_after": None}
def call(method, params, timeout=180):
    nid[0] += 1; my = nid[0]
    send({"jsonrpc": "2.0", "id": my, "method": method, "params": params})
    end = time.time() + timeout
    cancel_at = time.time() + POLICY["cancel_after"] if (POLICY["cancel_after"] and method == "session/prompt") else None
    while time.time() < end:
        if cancel_at and time.time() > cancel_at:
            cancel_at = None; send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": params["sessionId"]}}); print("CANCEL SENT")
        try: m = inbox.get(timeout=1)
        except queue.Empty: continue
        if m is None: print("PROCESS ENDED"); return None
        if "method" in m and "id" in m:      # request from agent
            print("AGENT REQUEST", short(m, 4000))
            if m["method"] == "session/request_permission":
                opts = m["params"].get("options", [])
                pick = next((o for o in opts if o.get("kind") == POLICY["kind"]), opts[0] if opts else None)
                send({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": {"outcome": "selected", "optionId": pick["optionId"]}}})
                print("ANSWERED with", pick)
            else:
                send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not supported by probe"}})
        elif "method" in m:
            u = m.get("params", {}).get("update", {})
            kind = u.get("sessionUpdate")
            if kind in ("agent_message_chunk", "agent_thought_chunk"):
                print(kind, short(u.get("content"), 300))
            else:
                print("NOTIFY", m["method"], short(m.get("params"), 2500))
        elif m.get("id") == my:
            print("RESPONSE", method, short(m, 6000)); return m
        else:
            print("OTHER", short(m))
    print("TIMEOUT", method); return None

r = call("initialize", {"protocolVersion": 1, "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                        "clientInfo": {"name": "probe", "version": "0.0.1"}}, 60)
r = call("session/new", {"cwd": repo, "mcpServers": []}, 60)
sid = (r or {}).get("result", {}).get("sessionId")
# drain late notifications
end = time.time() + 4
while time.time() < end:
    try: m = inbox.get(timeout=0.5)
    except queue.Empty: continue
    if m: print("LATE", short(m, 4000))
for p in prompts:
    if p.startswith("@call:"):
        method, _, params = p[6:].partition("=")
        params = json.loads(params.replace("$SID", sid)); call(method, params, 60)
    elif p.startswith("@img:"):
        import base64
        b = base64.b64encode(open("red.png", "rb").read()).decode()
        call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": p[5:]}, {"type": "image", "mimeType": "image/png", "data": b}]}, 240)
    else:
        POLICY["kind"] = "allow_once"; POLICY["cancel_after"] = None
        if p.startswith("@deny:"): POLICY["kind"] = "reject_once"; p = p[6:]
        if p.startswith("@cancel:"): POLICY["cancel_after"] = 5; p = p[8:]
        call("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": p}]}, 240)
proc.stdin.close(); time.sleep(1); proc.kill()
