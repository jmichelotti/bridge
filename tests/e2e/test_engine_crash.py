"""The window's engine dies in a real window, and Bridge gives it another one (ON-040).

The sandbox's own connection ends with the engine, and the next one opens no debugging port, so the
rest is read from Bridge's logs.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time

import aiohttp
import pytest

from bridge.testkit import Sandbox
from bridge.testkit import sandbox as sb
from bridge.testkit.cdp import CdpConnection, CdpError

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


def test_the_window_gets_a_new_engine_when_its_engine_dies(run):
    async def scenario():
        async with Sandbox.launch(init_script=_AN_OLDER_BRIDGE) as app:  # fails unless the page starts
            assert await app.eval("window.__bridge.unsent('new:0')") == ""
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
