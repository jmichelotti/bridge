"""Throwaway spike driver (not the product helper)."""
import asyncio, base64, json, os, subprocess, tempfile, time
from pathlib import Path
import aiohttp
from probe2 import tree_pids, close_windows, PY


class Win:
    async def launch(self, fake=True, entry=None, extra_args=""):
        self.root = Path(tempfile.mkdtemp(prefix="bridge-probe-"))
        self.data = self.root / "data"; self.work = self.root / "work"
        self.data.mkdir(); self.work.mkdir()
        env = dict(os.environ, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=("--remote-debugging-port=0 " + extra_args).strip(),
                   BRIDGE_CLAUDE_CONFIG_DIR=str(self.root / "claude-empty"))
        self.proc = subprocess.Popen([str(PY)] + ([str(entry)] if entry else ["-m", "bridge.app"]) + (["--fake"] if fake else []) +
                                     ["--data-dir", str(self.data)], env=env)
        pf = self.data / "webview" / "EBWebView" / "DevToolsActivePort"
        while not (pf.exists() and pf.read_text().strip()):
            await asyncio.sleep(0.05)
        port = int(pf.read_text().split()[0])
        self.http = aiohttp.ClientSession()
        while True:
            try:
                ts = await (await self.http.get(f"http://127.0.0.1:{port}/json")).json()
                page = [t for t in ts if t.get("type") == "page" and "127.0.0.1" in t.get("url", "")]
                if page: break
            except aiohttp.ClientError: pass
            await asyncio.sleep(0.05)
        self.ws = await self.http.ws_connect(page[0]["webSocketDebuggerUrl"], max_msg_size=0)
        self.mid = 0
        await self.wait("!!window.__bridge")
        return self

    async def call(self, method, **params):
        self.mid += 1; my = self.mid
        await self.ws.send_json({"id": my, "method": method, "params": params})
        while True:
            m = await self.ws.receive_json()
            if m.get("id") == my:
                if "error" in m: raise RuntimeError(m["error"])
                return m["result"]

    async def ev(self, expr):
        r = await self.call("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r: raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")

    async def wait(self, expr, timeout=20):
        s = time.perf_counter()
        while time.perf_counter() - s < timeout:
            v = await self.ev(expr)
            if v: return v
            await asyncio.sleep(0.05)
        raise TimeoutError(expr)

    async def click(self, sel):
        box = await self.wait(f"""(()=>{{const e=document.querySelector({json.dumps(sel)});if(!e)return null;
          e.scrollIntoView({{block:'center'}});const r=e.getBoundingClientRect();
          return r.width&&r.height?[r.x+r.width/2,r.y+r.height/2]:null}})()""")
        for t in ("mousePressed", "mouseReleased"):
            await self.call("Input.dispatchMouseEvent", type=t, x=box[0], y=box[1], button="left", clickCount=1)

    async def type(self, text):
        await self.call("Input.insertText", text=text)

    async def enter(self):
        for t in ("keyDown", "keyUp"):
            await self.call("Input.dispatchKeyEvent", type=t, key="Enter", code="Enter",
                            windowsVirtualKeyCode=13, **({"text": "\r"} if t == "keyDown" else {}))

    async def state(self):
        return await self.ev("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state})()")

    async def send_first(self, msg):
        await self.click(".draft-folder-input"); await self.type(str(self.work)); await self.enter()
        await self.click(".composer-textarea"); await self.type(msg); await self.enter()

    async def shot(self, path):
        r = await self.call("Page.captureScreenshot", format="png")
        Path(path).write_bytes(base64.b64decode(r["data"]))

    async def close(self):
        await self.ws.close(); await self.http.close()
        pids = [self.proc.pid] + [p for p, _ in tree_pids(self.proc.pid)]
        close_windows(pids)
        try: return self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            self.proc.kill(); return "killed"
