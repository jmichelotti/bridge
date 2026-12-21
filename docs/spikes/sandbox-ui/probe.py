"""Throwaway ON-025 timing probe. Launch Bridge --fake in a scratch data dir with CDP on port 0,
measure launch/ready/eval/screenshot/close, check child cleanup."""
import asyncio, base64, json, os, subprocess, sys, tempfile, time
from pathlib import Path
import aiohttp

REPO = Path(r"C:\dev\bridge")
PY = REPO / ".venv" / "Scripts" / "python.exe"


async def main(mode: str):
    root = Path(tempfile.mkdtemp(prefix="bridge-probe-"))
    data = root / "data"; work = root / "work"; data.mkdir(); work.mkdir()
    (data / "settings.json").write_text(json.dumps({"saved_folders": [{"path": str(work)}]}))
    env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=0")
    argv = (["uv", "run", "--project", str(REPO), "--no-sync", "bridge"] if mode == "uv"
            else [str(PY), "-m", "bridge.app"]) + ["--fake", "--data-dir", str(data)]
    t0 = time.perf_counter()
    proc = subprocess.Popen(argv, env=env, cwd=str(root))
    port_file = data / "webview" / "EBWebView" / "DevToolsActivePort"
    while not port_file.exists():
        await asyncio.sleep(0.05)
        if time.perf_counter() - t0 > 60: raise SystemExit("no port file")
    while True:
        txt = port_file.read_text().strip()
        if txt: break
        await asyncio.sleep(0.02)
    port = int(txt.splitlines()[0])
    t_port = time.perf_counter() - t0
    async with aiohttp.ClientSession() as http:
        while True:
            try:
                targets = await (await http.get(f"http://127.0.0.1:{port}/json")).json()
                page = [t for t in targets if t.get("type") == "page" and "127.0.0.1" in t.get("url", "")]
                if page: break
            except aiohttp.ClientError:
                pass
            await asyncio.sleep(0.05)
        t_target = time.perf_counter() - t0
        ws = await http.ws_connect(page[0]["webSocketDebuggerUrl"], max_msg_size=0)
        mid = 0
        async def call(method, **params):
            nonlocal mid
            mid += 1; my = mid
            await ws.send_json({"id": my, "method": method, "params": params})
            while True:
                msg = await ws.receive_json()
                if msg.get("id") == my:
                    if "error" in msg: raise RuntimeError(msg["error"])
                    return msg["result"]
        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
            return r["result"].get("value")
        while not await ev("!!(window.__bridge && document.readyState==='complete')"):
            await asyncio.sleep(0.05)
        t_ready = time.perf_counter() - t0
        # eval latency
        n = 50; s = time.perf_counter()
        for _ in range(n): await ev("document.body.innerText.length")
        t_eval = (time.perf_counter() - s) / n * 1000
        s = time.perf_counter()
        text = await ev("document.body.innerText")
        t_text = (time.perf_counter() - s) * 1000
        s = time.perf_counter()
        shot = await call("Page.captureScreenshot", format="png")
        t_shot = (time.perf_counter() - s) * 1000
        png = base64.b64decode(shot["data"])
        out = Path(sys.argv[2]) if len(sys.argv) > 2 else root / "shot.png"
        out.write_bytes(png)
        s = time.perf_counter()
        shotj = await call("Page.captureScreenshot", format="jpeg", quality=70)
        t_shotj = (time.perf_counter() - s) * 1000
        keys = await ev("Object.keys(window.__bridge.store||{}).join(',')")
        pyapi = await ev("typeof (window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder)")
        await ws.close()
    # children before close
    kids = subprocess.run(["powershell", "-NoProfile", "-Command",
        f"Get-CimInstance Win32_Process | ? {{$_.ParentProcessId -eq {proc.pid}}} | % {{ $_.Name + ':' + $_.ProcessId }}"],
        capture_output=True, text=True).stdout.split()
    s = time.perf_counter()
    # graceful: close window via Browser.close on browser endpoint
    async with aiohttp.ClientSession() as http:
        ver = await (await http.get(f"http://127.0.0.1:{port}/json/version")).json()
        bws = await http.ws_connect(ver["webSocketDebuggerUrl"])
        await bws.send_json({"id": 1, "method": "Browser.close"})
        try: await asyncio.wait_for(bws.receive(), 2)
        except Exception: pass
    try:
        rc = proc.wait(timeout=15); how = "Browser.close"
    except subprocess.TimeoutExpired:
        proc.kill(); rc = proc.wait(); how = "killed"
    t_close = time.perf_counter() - s
    print(json.dumps(dict(mode=mode, port=port, t_port_file=round(t_port, 2), t_target=round(t_target, 2),
        t_app_ready=round(t_ready, 2), eval_ms=round(t_eval, 2), innerText_ms=round(t_text, 1),
        innerText_chars=len(text), png_ms=round(t_shot, 1), png_kb=len(png)//1024,
        jpeg_ms=round(t_shotj, 1), jpeg_kb=len(base64.b64decode(shotj["data"]))//1024,
        store_keys=keys[:200], pick_folder=pyapi, children=kids, close=how, rc=rc,
        t_close=round(t_close, 2), shot=str(out)), indent=1))
    print("TEXT:", text[:600].replace("\n", " | "))

asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "py"))
