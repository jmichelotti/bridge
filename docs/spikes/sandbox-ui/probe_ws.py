import asyncio, json, time
from pathlib import Path
from drv import Win
SP = Path(__file__).parent
async def main():
    w = await Win().launch(entry=SP / "offscreen_launch.py")
    frames, errors = [], []
    orig_call = w.call
    async def call(method, **params):
        w.mid += 1; my = w.mid
        await w.ws.send_json({"id": my, "method": method, "params": params})
        while True:
            m = await w.ws.receive_json()
            if m.get("method") == "Network.webSocketFrameReceived":
                try: frames.append(json.loads(m["params"]["response"]["payloadData"]))
                except Exception: pass
            elif m.get("method") in ("Runtime.exceptionThrown",):
                errors.append(m["params"]["exceptionDetails"].get("text"))
            if m.get("id") == my:
                return m.get("result")
    w.call = call
    await w.call("Network.enable"); await w.call("Runtime.enable")
    t = time.perf_counter()
    await w.call("Page.enable"); await w.call("Page.reload", ignoreCache=True)
    await asyncio.sleep(0.2)
    await w.wait("!!window.__bridge")
    t_reload = round(time.perf_counter() - t, 2)
    await w.ev("setTimeout(()=>{throw new Error('probe-boom')},0)")
    await w.send_first("perm")
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='waiting'})()", 30)
    ev = [f["record"] for f in frames if f.get("type") == "event"]
    kinds = [(r.get("kind"), r.get("turn_id")) for r in ev]
    print(json.dumps({"reload_s": t_reload, "frame_types": sorted({f.get('type') for f in frames}), "kinds": kinds[-8:], "errors": errors}, default=str))
    print("rc", await w.close())
asyncio.run(main())
