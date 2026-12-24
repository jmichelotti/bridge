"""What happens to the window over its life: a second start, and an engine that dies (ON-040)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import sys
import time

import aiohttp
import pytest

from bridge.testkit import Sandbox
from bridge.testkit import sandbox as sb
from bridge.testkit.cdp import CdpConnection, CdpError
from bridge.testkit.winjob import JobProcess

pytestmark = pytest.mark.e2e


async def _crash_the_engine(app: Sandbox) -> None:
    """Not a kill from outside: the engine ends as it does by itself, crash report and all."""
    port = sb._read_port(app.paths.data.joinpath(*sb._PORT_FILE))
    async with aiohttp.ClientSession() as http:
        async with http.get(f"http://127.0.0.1:{port}/json/version") as reply:
            address = (await reply.json(content_type=None))["webSocketDebuggerUrl"]
        engine = await CdpConnection.connect(address, http=http)
        with contextlib.suppress(CdpError, TimeoutError):
            await engine.call("Browser.crash", timeout=3.0)
        await engine.close()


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
            log = app.paths.data / "logs" / "crashes.jsonl"

            def kinds() -> list[str]:
                if not log.exists():
                    return []
                return [json.loads(line)["kind"] for line in log.read_text(encoding="utf-8").splitlines()]

            bridge = app._job.pid
            await _crash_the_engine(app)
            until = time.monotonic() + 15
            while "EngineIsBack" not in kinds() and time.monotonic() < until:
                await asyncio.sleep(0.2)
            assert kinds() == ["BrowserProcessExited", "EngineIsBack"]
            assert bridge in app.pids()  # the process the chats run in noticed nothing of it

    run(scenario())
