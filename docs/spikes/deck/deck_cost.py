"""What the deck costs, in percent of one core for all processes of the window (ON-039).

    uv run python docs/spikes/deck/deck_cost.py [seconds per case] [the folder of a look (docs/looks.md)]

A sandboxed window of Bridge's own, off the screen, with a made-up list: the design's example. Prints one line of JSON per
case: Bridge without the deck, calm, passing something, needing nobody, the same without the graphics chip, and the view
left again. No harness, no model.
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import shutil
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from bridge.testkit import Sandbox  # noqa: E402

SECONDS = float(sys.argv[1]) if len(sys.argv) > 1 else 6.0
LOOK = Path(sys.argv[2]) if len(sys.argv) > 2 else None
KERNEL = ctypes.windll.kernel32
KERNEL.OpenProcess.restype = wintypes.HANDLE
KERNEL.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(wintypes.FILETIME)] * 4]
KERNEL.CloseHandle.argtypes = [wintypes.HANDLE]


def cpu(pid: int) -> float:
    handle = KERNEL.OpenProcess(0x1000, False, pid)
    if not handle:
        return 0.0
    times = [wintypes.FILETIME() for _ in range(4)]
    KERNEL.GetProcessTimes(handle, *[ctypes.byref(t) for t in times])
    KERNEL.CloseHandle(handle)
    return sum((t.dwHighDateTime << 32 | t.dwLowDateTime) / 1e7 for t in times[2:])


def window_pids(pids: list[int]) -> dict[int, str]:
    """The window's own processes (WebView2) and what each is for. Bridge's Python is not among them."""
    where = " OR ".join(f"ProcessId={p}" for p in pids)
    script = f"Get-CimInstance Win32_Process -Filter \"({where}) AND Name='msedgewebview2.exe'\" | ForEach-Object {{ $_.ProcessId.ToString() + '|' + $_.CommandLine }}"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True).stdout
    rows = [line.split("|", 1) for line in out.splitlines() if "|" in line]
    return {int(pid): line.split("--type=")[1].split()[0] if "--type=" in line else "browser" for pid, line in rows}


def agent(number: str, kind: str, folder: str, harness: str, model: str, title: str, state: str, doing: str, of: str | None = None, **more: object) -> dict:
    base = {"id": number, "kind": kind, "session": number, "folder": f"C:/dev/{folder}", "harness": harness, "model": model, "title": title, "state": state, "doing": doing, "of": of}
    return {**base, "fresh": False, "round": "", "seq": 1, "since": 0, **more}


AGENTS = [
    agent("c1", "chat", "harbor", "claude", "Opus 5.6", "Backup design", "working", "Waiting for the reviewer"),
    agent("r1", "reviewer", "harbor", "codex", "GPT-6.3 Astra", "Round table", "working", "Writing its review", "c1", round="2"),
    agent("c2", "chat", "harbor", "claude", "Sonnet 5.6", "Fix the tests", "done", "Done", fresh=True),
    agent("c3", "chat", "film-lab", "claude", "Opus 5.6", "Pick a PDF library", "working", "Waiting for GLM 5.3"),
    agent("h1", "helper", "film-lab", "vibe", "GLM 5.3", "GLM 5.3", "working", "Reading api.md", "c3"),
    agent("c4", "chat", "tile-app", "opencode", "DeepSeek V4.1 Flash", "Release notes", "needs_you", "Wants to run: git push"),
]
QUIET = [{**a, "state": "done", "fresh": False, "doing": "Done"} for a in AGENTS if a["kind"] == "chat"]


async def main() -> None:
    async with Sandbox.launch() as app:
        await app.cdp.call("Emulation.setDeviceMetricsOverride", {"width": 1344, "height": 821, "deviceScaleFactor": 1, "mobile": False})
        pids = await asyncio.to_thread(window_pids, app.pids())

        async def case(name: str, during: str = "") -> None:
            await asyncio.sleep(1.0)
            before, frames, began = {p: cpu(p) for p in pids}, await app.eval("window.__bridge.deckCtrl.frames()"), time.perf_counter()
            until = began + SECONDS
            while time.perf_counter() < until:
                if during:
                    await app.eval(during)
                await asyncio.sleep(min(2.4, max(0.0, until - time.perf_counter())))
            took = time.perf_counter() - began
            use: dict[str, float] = {}
            for pid, kind in pids.items():
                use[kind] = use.get(kind, 0.0) + (cpu(pid) - before[pid]) / took * 100
            drawn = (await app.eval("window.__bridge.deckCtrl.frames()") - frames) / took
            print(json.dumps({"case": name, "percent_of_a_core": round(sum(use.values()), 1), "frames_a_second": round(drawn, 1), **{k: round(v, 1) for k, v in use.items() if v >= 0.5}}), flush=True)

        def show(motion: str, agents: list[dict]) -> str:
            return f"(() => {{ const d = window.__bridge.deckCtrl; d.setMotion({json.dumps(motion)}); d.demo({json.dumps({'seq': 1, 'full': True, 'agents': agents, 'messages': []})}); }})()"

        message = {"id": 1, "ts": 1, "kind": "report", "from": "h1", "to": "c3", "from_name": "GLM 5.3", "to_name": "Pick", "from_harness": "vibe", "to_harness": "claude", "text": "x", "session": "c3", "seq": 1}
        passing = f"window.__bridge.deckCtrl.demo({json.dumps({'seq': 2, 'full': False, 'agents': [], 'gone': [], 'messages': [message]})})"
        if LOOK is not None:
            shutil.copytree(LOOK, app.paths.data / "looks" / LOOK.name)
            await app.eval(f"window.__bridge.actions.saveSettings({{ deck_look: {json.dumps(LOOK.name)} }}).then(() => true)")
        await case("Bridge, no deck")
        await app.click("#btn-nav-deck")
        await app.wait_until(f"document.querySelector('#deck-view').dataset.ready === 'true' && document.querySelector('.deck-stage').dataset.look === {json.dumps(LOOK.name if LOOK else '')}")
        chip = await app.eval("(() => { const g = document.createElement('canvas').getContext('webgl'); const i = g && g.getExtension('WEBGL_debug_renderer_info'); return i ? g.getParameter(i.UNMASKED_RENDERER_WEBGL) : null; })()")
        print(json.dumps({"drawn_by": chip, "motion_chosen": await app.eval("window.__bridge.deckCtrl.motion()")}), flush=True)
        await app.eval(show("full", AGENTS))
        await case("calm: four at work, one needs you")
        await case("passing something all the time", passing)
        await app.eval(show("full", QUIET))
        await case("nobody at work")
        await app.eval(show("still", AGENTS))
        await case("standing still")
        await app.eval("window.__bridge.actions.showWorkspace()")
        await case("view left")


asyncio.run(main())
