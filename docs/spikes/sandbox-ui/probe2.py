"""Throwaway probe 2: drive a full fake turn with real input events, wait on store state,
then close gracefully with WM_CLOSE and check every process is gone."""
import asyncio, base64, ctypes, json, os, subprocess, sys, tempfile, time
from ctypes import wintypes
from pathlib import Path
import aiohttp

REPO = Path(r"C:\dev\bridge")
PY = REPO / ".venv" / "Scripts" / "python.exe"
user32 = ctypes.WinDLL("user32")


def tree_pids(root_pid):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
        "Get-CimInstance Win32_Process | % { \"$($_.ProcessId) $($_.ParentProcessId) $($_.Name)\" }"],
        capture_output=True, text=True).stdout.split("\n")
    rows = [l.split(" ", 2) for l in out if l.strip()]
    kids = {}
    for pid, ppid, name in rows:
        kids.setdefault(int(ppid), []).append((int(pid), name.strip()))
    res, todo = [], [root_pid]
    while todo:
        p = todo.pop()
        for c in kids.get(p, []):
            res.append(c); todo.append(c[0])
    return res


def close_windows(pids):
    pids = set(pids); hits = []
    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def cb(hwnd, _):
        pid = wintypes.DWORD(); user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(256); user32.GetWindowTextW(hwnd, buf, 256)
            if buf.value: hits.append((hwnd, buf.value))
        return True
    user32.EnumWindows(cb, 0)
    for hwnd, _ in hits:
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
    return [t for _, t in hits]


async def main():
    root = Path(tempfile.mkdtemp(prefix="bridge-probe-"))
    data = root / "data"; work = root / "work"; data.mkdir(); work.mkdir()
    env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=0")
    t0 = time.perf_counter()
    proc = subprocess.Popen([str(PY), "-m", "bridge.app", "--fake", "--data-dir", str(data)], env=env)
    pf = data / "webview" / "EBWebView" / "DevToolsActivePort"
    while not (pf.exists() and pf.read_text().strip()):
        await asyncio.sleep(0.05)
    port = int(pf.read_text().split()[0])
    timings = {}
    async with aiohttp.ClientSession() as http:
        while True:
            try:
                ts = await (await http.get(f"http://127.0.0.1:{port}/json")).json()
                page = [t for t in ts if t.get("type") == "page" and "127.0.0.1" in t.get("url", "")]
                if page: break
            except aiohttp.ClientError: pass
            await asyncio.sleep(0.05)
        ws = await http.ws_connect(page[0]["webSocketDebuggerUrl"], max_msg_size=0)
        mid = 0
        async def call(method, **params):
            nonlocal mid
            mid += 1; my = mid
            await ws.send_json({"id": my, "method": method, "params": params})
            while True:
                m = await ws.receive_json()
                if m.get("id") == my:
                    if "error" in m: raise RuntimeError(m["error"])
                    return m["result"]
        async def ev(expr):
            r = await call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
            if "exceptionDetails" in r: raise RuntimeError(r["exceptionDetails"])
            return r["result"].get("value")
        async def wait(expr, timeout=20):
            s = time.perf_counter()
            while time.perf_counter() - s < timeout:
                v = await ev(expr)
                if v: return v
                await asyncio.sleep(0.05)
            raise TimeoutError(expr)
        async def click(sel):
            box = await wait(f"""(()=>{{const e=document.querySelector({json.dumps(sel)});if(!e)return null;
              e.scrollIntoView({{block:'center'}});const r=e.getBoundingClientRect();
              return r.width&&r.height?[r.x+r.width/2,r.y+r.height/2]:null}})()""")
            for t in ("mousePressed", "mouseReleased"):
                await call("Input.dispatchMouseEvent", type=t, x=box[0], y=box[1], button="left", clickCount=1)
        async def key(k, code, vk):
            for t in ("keyDown", "keyUp"):
                await call("Input.dispatchKeyEvent", type=t, key=k, code=code, windowsVirtualKeyCode=vk,
                           **({"text": "\r"} if (k == "Enter" and t == "keyDown") else {}))
        await wait("!!window.__bridge")
        timings["ready_s"] = round(time.perf_counter() - t0, 2)
        s = time.perf_counter()
        await click(".draft-folder-input")
        await call("Input.insertText", text=str(work))
        await key("Enter", "Enter", 13)
        await click(".composer-textarea")
        await call("Input.insertText", text="long")
        await key("Enter", "Enter", 13)
        sid = await wait("(()=>{const s=[...window.__bridge.store.sessions.values()];return s.length?s[0].id||s[0].session_id:null})()")
        timings["send_s"] = round(time.perf_counter() - s, 2)
        states = []
        s = time.perf_counter()
        while time.perf_counter() - s < 20:
            st = await ev("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state})()")
            if not states or states[-1] != st: states.append(st)
            if st == "idle" and "working" in states: break
            await asyncio.sleep(0.03)
        timings["turn_s"] = round(time.perf_counter() - s, 2)
        txt = await ev("document.querySelector('.chat-log, .chat, main')?.innerText || document.body.innerText")
        shot = await call("Page.captureScreenshot", format="png")
        Path(sys.argv[1]).write_bytes(base64.b64decode(shot["data"]))
        sess_keys = await ev("Object.keys([...window.__bridge.store.sessions.values()][0]).join(',')")
        await ws.close()
    pids = [proc.pid] + [p for p, _ in tree_pids(proc.pid)]
    names = [n for _, n in tree_pids(proc.pid)]
    s = time.perf_counter()
    closed = close_windows(pids)
    try:
        rc = proc.wait(timeout=15); how = "WM_CLOSE"
    except subprocess.TimeoutExpired:
        proc.kill(); rc = proc.wait(); how = "killed"
    timings["close_s"] = round(time.perf_counter() - s, 2)
    await asyncio.sleep(1)
    alive = subprocess.run(["powershell", "-NoProfile", "-Command",
        f"Get-Process -Id {','.join(map(str, pids))} -ErrorAction SilentlyContinue | % {{ $_.Id }}"],
        capture_output=True, text=True).stdout.split()
    print(json.dumps(dict(timings=timings, states=states, sid=sid, sess_keys=sess_keys, tree=names,
        closed_titles=closed, close=how, rc=rc, still_alive=alive,
        chunk40=("chunk 40" in (txt or "")), text_tail=(txt or "")[-300:].encode("ascii", "replace").decode()), indent=1))

if __name__ == "__main__":
    asyncio.run(main())
