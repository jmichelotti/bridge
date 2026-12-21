"""Scratch: does an off-screen window still render, stream, and screenshot?"""
import asyncio, json, sys, time
from pathlib import Path
from drv import Win

SP = Path(__file__).parent
FLAGS = "--disable-features=CalculateNativeWinOcclusion --disable-backgrounding-occluded-windows --disable-renderer-backgrounding"


async def run(label, extra):
    w = await Win().launch(entry=SP / "offscreen_launch.py", extra_args=extra)
    info = {"label": label}
    info["vis"] = await w.ev("document.visibilityState + '/' + document.hasFocus()")
    info["screen"] = await w.ev("[window.screenX, window.screenY, innerWidth, innerHeight].join(',')")
    # does rAF tick?
    info["raf_per_s"] = await w.ev("new Promise(r=>{let n=0;const t0=performance.now();(function f(){n++;if(performance.now()-t0<1000)requestAnimationFrame(f);else r(n)})()})")
    s = time.perf_counter()
    await w.send_first("long")
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='working'})()", 30)
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='idle'})()", 30)
    info["send_to_idle_s"] = round(time.perf_counter() - s, 2)
    info["chunk40"] = await w.ev("document.body.innerText.includes('chunk 40')")
    s = time.perf_counter()
    await w.shot(SP / f"off_{label}.png")
    info["shot_ms"] = round((time.perf_counter() - s) * 1000)
    info["close_rc"] = await w.close()
    print(json.dumps(info), flush=True)


async def main():
    await run("plain", "")
    await run("flags", FLAGS)

asyncio.run(main())
