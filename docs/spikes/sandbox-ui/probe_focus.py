import asyncio, ctypes, json, time
from pathlib import Path
from drv import Win
SP = Path(__file__).parent
u = ctypes.WinDLL("user32")
def fg():
    h = u.GetForegroundWindow(); b = ctypes.create_unicode_buffer(200); u.GetWindowTextW(h, b, 200); return h, b.value
async def main():
    before = fg()
    w = await Win().launch(entry=SP / "offscreen_launch.py")
    await asyncio.sleep(1.0)
    after = fg()
    info = {"fg_before": before[1][:40], "fg_after": after[1][:40], "fg_same": before[0] == after[0],
            "hasFocus": await w.ev("document.hasFocus()")}
    s = time.perf_counter()
    await w.send_first("long")
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='working'})()", 30)
    await w.wait("(()=>{const s=[...window.__bridge.store.sessions.values()][0];return s&&s.state==='idle'})()", 30)
    info["turn_s"] = round(time.perf_counter() - s, 2)
    info["typed_ok"] = await w.ev("document.body.innerText.includes('chunk 40')")
    info["fg_end_same"] = fg()[0] == before[0]
    info["rc"] = await w.close()
    print(json.dumps(info))
asyncio.run(main())
