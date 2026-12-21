"""Make ground-truth screenshots: 3 clean states, 3 deliberately broken layouts."""
import asyncio, json, sys, time
from pathlib import Path
from drv import Win

OUT = Path(__file__).parent / "shots"; OUT.mkdir(exist_ok=True)
BREAKS = {
    # composer jumps up over the pane header
    "b1_overlap": ".composer, .composer-input-row{position:fixed!important;top:20px!important;left:420px!important;right:40px!important;z-index:99!important}",
    # chat text same colour as background
    "b2_invisible": "#workspace-view *{color:#0b0c0e!important}",
    # sidebar squashed and overflowing over the main area
    "b3_clipped": "#sidebar{width:120px!important;min-width:120px!important;flex:0 0 120px!important} #sidebar *{white-space:nowrap!important;overflow:visible!important}",
}


async def main():
    w = await Win().launch()
    t = {}
    await w.shot(OUT / "c1_draft.png")
    await w.send_first("long")
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='working'})()", 30)
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='idle'})()", 30)
    await asyncio.sleep(0.3)
    await w.shot(OUT / "c2_turn_done.png")
    for name, css in BREAKS.items():
        await w.ev(f"(()=>{{const s=document.createElement('style');s.id='brk';s.textContent={json.dumps(css)};document.head.appendChild(s)}})()")
        await asyncio.sleep(0.3)
        await w.shot(OUT / f"{name}.png")
        await w.ev("document.getElementById('brk').remove()")
    await w.click(".composer-textarea"); await w.type("perm"); await w.enter()
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='waiting'})()", 30)
    await asyncio.sleep(0.3)
    await w.shot(OUT / "c3_permission.png")
    print("rc", await w.close())

asyncio.run(main())
