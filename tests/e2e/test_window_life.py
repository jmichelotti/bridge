"""What happens to the window over its life: a second start, and an engine that dies (ON-040)."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes

import aiohttp
import pytest

from bridge.testkit import Sandbox
from bridge.testkit import sandbox as sb
from bridge.testkit.cdp import CdpConnection, CdpError
from bridge.testkit.job import JobProcess
from bridge.webview_guard import seconds_connected

pytestmark = pytest.mark.e2e


async def _tell_the_engine(app: Sandbox, method: str, times: int = 1) -> None:
    """`Browser.crash` is not a kill from outside: the engine ends as it does by itself, crash report and all."""
    port = sb._read_port(app.paths.data.joinpath(*sb._PORT_FILE))
    async with aiohttp.ClientSession() as http:
        async with http.get(f"http://127.0.0.1:{port}/json/version") as reply:
            address = (await reply.json(content_type=None))["webSocketDebuggerUrl"]
        engine = await CdpConnection.connect(address, http=http)
        for _ in range(times):
            with contextlib.suppress(CdpError, TimeoutError):
                await engine.call(method, timeout=3.0)
            if times > 1:
                await asyncio.sleep(1.0)
        await engine.close()


def _kinds(app: Sandbox) -> list[str]:
    log = app.paths.data / "logs" / "crashes.jsonl"
    return [json.loads(line)["kind"] for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


async def _wait_for(app: Sandbox, kind: str, seconds: float) -> None:
    until = time.monotonic() + seconds
    while kind not in _kinds(app) and time.monotonic() < until:
        await asyncio.sleep(0.2)


# A Bridge that has been running since before it knew this request: its window loads the page of today.
_AN_OLDER_BRIDGE = """
(() => {
  const send = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) {
    return send.call(this, String(data).replace('"op":"unsent"', '"op":"no-such-op"'));
  };
})();
"""


async def _start_another(app: Sandbox) -> tuple[int | None, float, str]:
    """Bridge again on the same folder and the same desktop: how it ended, after how long, and what it wrote."""
    env = sb.build_env(os.environ, claude_empty=app.paths.claude_empty)
    argv = [sys.executable, "-m", "bridge.app", "--data-dir", str(app.paths.data), "--fake", "--offscreen"]
    before = set((app.paths.data / "logs").glob("bridge_*.log"))
    while time.time() % 1 > 0.5 or any(p.stem.endswith(time.strftime("%H%M%S")) for p in before):
        await asyncio.sleep(0.05)  # a log is named by the second
    started = time.monotonic()
    other = JobProcess.spawn(argv, env=env, cwd=app.paths.root, desktop=app._desktop.path)
    try:
        code = await asyncio.to_thread(other.wait_exit, 20.0)
        took = time.monotonic() - started
        [log] = set((app.paths.data / "logs").glob("bridge_*.log")) - before
        return code, took, log.read_text(encoding="utf-8", errors="replace")
    finally:
        other.close()


def test_the_window_over_its_life(run):
    async def scenario():
        async with Sandbox.launch(init_script=_AN_OLDER_BRIDGE) as app:  # fails unless the page starts
            assert await app.eval("window.__bridge.unsent('new:any')") == ""

            # Clicking the icon again while Bridge is open.
            code, took, said = await _start_another(app)
            assert code == 0 and took < 15, (code, took, said)
            assert "another one is open on this folder" in said
            assert await app.eval("window.__bridge.boot.ok") is True

            # Its engine dies. The sandbox's own connection ends with it, and the next engine opens
            # no debugging port, so the rest is read from Bridge's logs.
            bridge = app._job.pid
            await _tell_the_engine(app, "Browser.crash")
            await _wait_for(app, "EngineIsBack", 15)
            # While nobody is connected Windows takes the graphics away again and again, which is another story.
            assert [k for k in _kinds(app) if k != "GpuProcessExited"] == ["BrowserProcessExited", "EngineIsBack"]
            assert bridge in app.pids()  # the process the chats run in noticed nothing of it

    run(scenario())


def _press_the_bar(app: Sandbox) -> str:
    """Presses the button above the page, which is Windows' own, and gives what the bar says."""
    user32 = ctypes.WinDLL("user32")
    each = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumDesktopWindows.argtypes = (wintypes.HANDLE, each, wintypes.LPARAM)
    user32.EnumChildWindows.argtypes = (wintypes.HWND, each, wintypes.LPARAM)
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    texts: dict[str, int] = {}

    @each
    def look(hwnd, _):
        text = ctypes.create_unicode_buffer(400)
        user32.GetWindowTextW(wintypes.HWND(hwnd), text, 400)
        texts[text.value] = hwnd
        return True

    @each
    def into(hwnd, _):
        user32.EnumChildWindows(hwnd, look, 0)
        return True

    user32.EnumDesktopWindows(app._job._desktop, into, 0)
    assert "Renew the window" in texts, texts
    user32.PostMessageW(texts["Renew the window"], 0x00F5, 0, 0)  # BM_CLICK
    return next(text for text in texts if "Renewing it would lose" in text)


def _talks_to(app: Sandbox, port: int) -> bool:
    """Whether a page of this window is connected to Bridge: after a fresh engine nothing else tells."""
    command = f"(Get-NetTCPConnection -RemotePort {port} -State Established -ErrorAction SilentlyContinue).OwningProcess"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=30).stdout
    return bool({int(pid) for pid in out.split()} & set(app.pids()))


async def _lose_the_graphics(app: Sandbox) -> int:
    """Three times in a row, as when Windows' own window manager crashes at a disconnect of Remote Desktop
    (ON-041, ON-045). Gives Bridge's port."""
    port = int(await app.eval("location.port"))
    await _tell_the_engine(app, "Browser.crashGpuProcess", times=3)
    return port


_NOBODY = "nobody is connected to this session, and until then Bridge waits"
_DROP_A_PICTURE = """
(() => {
  const png = Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="), (c) => c.charCodeAt(0));
  const files = new DataTransfer();
  files.items.add(new File([png], "a.png", { type: "image/png" }));
  document.querySelector(".pane .composer-textarea").dispatchEvent(new DragEvent("drop", { dataTransfer: files, bubbles: true, cancelable: true }));
})()
"""


def test_a_window_that_lost_its_graphics_gets_a_fresh_engine(run):
    if seconds_connected() is None:
        pytest.skip(_NOBODY)

    async def scenario():
        async with Sandbox.launch() as app:
            bridge = app._job.pid
            port = await _lose_the_graphics(app)
            await _wait_for(app, "EngineIsBack", 20)
            assert _kinds(app) == ["GpuProcessExited"] * 3 + ["EngineReplaced", "EngineIsBack"]
            await asyncio.sleep(2)
            assert _talks_to(app, port) and bridge in app.pids()

    run(scenario())


def test_the_operator_is_asked_before_something_is_lost(run):
    if seconds_connected() is None:
        pytest.skip(_NOBODY)

    async def scenario():
        async with Sandbox.launch() as app:
            await app.eval(_DROP_A_PICTURE)
            await app.wait_until("!!document.querySelector('.composer-attachments:not([hidden])')", timeout=5)
            port = await _lose_the_graphics(app)
            await _wait_for(app, "RenewalWaits", 15)
            await asyncio.sleep(3)
            assert _kinds(app) == ["GpuProcessExited"] * 3 + ["RenewalWaits"]
            assert "lose an attached file or picture" in _press_the_bar(app)
            await _wait_for(app, "EngineIsBack", 15)
            assert _kinds(app)[3:] == ["RenewalWaits", "EngineReplaced", "EngineIsBack"]
            await asyncio.sleep(2)
            assert _talks_to(app, port)

    run(scenario())
