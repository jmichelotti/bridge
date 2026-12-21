"""Local vision measurement: llm <alias> -e <effort> -h dsh -- acp, one fresh ACP session per screenshot."""
import asyncio, base64, json, os, shutil, sys, tempfile, time
from pathlib import Path
from frontier import TRUTH, QUESTION, parse

SP = Path(__file__).parent
SHOTS = SP / "shots"


async def main(alias, effort, repeats):
    home = Path(tempfile.mkdtemp(prefix="dsh-eval-home-"))
    work = Path(tempfile.mkdtemp(prefix="dsh-eval-work-"))
    env = dict(os.environ, DSH_EVAL_HOME=str(home), DSH_EVAL_WORKDIR=str(work))
    llm = shutil.which("llm") or shutil.which("llm.cmd")
    errlog = open(SP / f"local-{alias}-stderr.log", "w", encoding="utf-8")
    t0 = time.perf_counter()
    proc = await asyncio.create_subprocess_exec(llm, alias, "-e", effort, "-h", "dsh", "--", "acp",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=errlog, env=env,
        limit=64 * 1024 * 1024)
    mid = 0
    pending = {}
    updates = []

    async def reader():
        while True:
            line = await proc.stdout.readline()
            if not line: break
            try: m = json.loads(line)
            except ValueError: continue
            if "id" in m and ("result" in m or "error" in m) and m["id"] in pending:
                pending.pop(m["id"]).set_result(m)
            elif m.get("method") == "session/update":
                updates.append(m["params"])
            elif m.get("method") == "session/request_permission":
                await send({"jsonrpc": "2.0", "id": m["id"], "result": {"outcome": {"outcome": "cancelled"}}})
            elif "id" in m and "method" in m:
                await send({"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "not supported"}})

    async def send(obj):
        proc.stdin.write((json.dumps(obj) + "\n").encode()); await proc.stdin.drain()

    async def call(method, params, timeout=900):
        nonlocal mid
        mid += 1; fut = asyncio.get_running_loop().create_future(); pending[mid] = fut
        await send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})
        m = await asyncio.wait_for(fut, timeout)
        if "error" in m: raise RuntimeError(m["error"])
        return m["result"]

    rt = asyncio.create_task(reader())
    rows = []
    try:
        init = await call("initialize", {"protocolVersion": 1, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}})
        t_init = time.perf_counter() - t0
        print("init", round(t_init, 1), "s caps", json.dumps(init.get("agentCapabilities", {}))[:400], flush=True)
        for rep in range(repeats):
            for name in TRUTH:
                s = time.perf_counter()
                sess = await call("session/new", {"cwd": str(work), "mcpServers": []})
                sid = sess["sessionId"]
                t_new = time.perf_counter() - s
                img = base64.b64encode((SHOTS / f"{name}.png").read_bytes()).decode()
                updates.clear()
                s = time.perf_counter()
                res = await call("session/prompt", {"sessionId": sid, "prompt": [
                    {"type": "image", "mimeType": "image/png", "data": img},
                    {"type": "text", "text": QUESTION}]})
                t_prompt = time.perf_counter() - s
                text = "".join(u["update"]["content"].get("text", "") for u in updates
                               if u.get("update", {}).get("sessionUpdate") == "agent_message_chunk")
                kinds = sorted({u.get("update", {}).get("sessionUpdate") for u in updates})
                usage = [u["update"] for u in updates if u.get("update", {}).get("sessionUpdate") == "usage_update"]
                row = {"model": f"{alias}@{effort}", "rep": rep, "name": name, "new_s": round(t_new, 2),
                       "prompt_s": round(t_prompt, 2), "stop": res.get("stopReason"), "answer": text.strip(),
                       "parsed": parse(text), "truth": TRUTH[name], "ok": parse(text) == TRUTH[name],
                       "kinds": kinds, "usage": usage[-1:] }
                rows.append(row); print(json.dumps(row), flush=True)
    finally:
        print("total s", round(time.perf_counter() - t0, 1), flush=True)
        (SP / f"local-{alias}.json").write_text(json.dumps(rows, indent=1))
        proc.stdin.close()
        try: await asyncio.wait_for(proc.wait(), 60)
        except asyncio.TimeoutError:
            proc.terminate(); await proc.wait()
        rt.cancel()
        print("llm exit", proc.returncode, flush=True)

asyncio.run(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1))
