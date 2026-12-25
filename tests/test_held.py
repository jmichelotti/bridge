"""What a worker starts, ends with it (ON-039)."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from bridge.adapters.acp import AcpError
from bridge.adapters.held import HeldClient
from bridge.adapters.vibe import VibeClient

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows job objects")

# Answers one call, starts a process that starts another one, and ends when it is told to.
_ROOT = r'''
import json, subprocess, sys
LEAF = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)"
MIDDLE = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', sys.argv[2], sys.argv[1]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)"
for line in sys.stdin:
    msg = json.loads(line)
    if msg["method"] == "start":
        subprocess.run([sys.executable, "-c", MIDDLE, sys.argv[1], LEAF], stdin=subprocess.DEVNULL)
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {}}), flush=True)
    if msg["method"] == "leave":
        break
'''


def _alive(pid: int) -> bool:
    return f'"{pid}"' in subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True).stdout


async def _ignore(*_args: Any) -> None:
    return None


async def _started(client: HeldClient, note: Path) -> int:
    """The process that the client's process started through another one, which has ended by now."""
    await client.start()
    await client.call("start", {}, timeout=20)
    until = time.monotonic() + 20
    while not (note.exists() and note.read_text()):
        assert time.monotonic() < until
        await asyncio.sleep(0.05)
    return int(note.read_text())


@pytest.mark.parametrize("leaves", [False, True])
def test_held(tmp_path: Path, leaves: bool) -> None:
    async def run() -> None:
        note = tmp_path / "pid"
        client = HeldClient([sys.executable, "-c", _ROOT, str(note)], tmp_path, _ignore, _ignore, _ignore)
        leaf = await _started(client, note)
        root = client._proc.pid
        try:
            assert _alive(leaf) and _alive(root)
            if leaves:  # it ends by itself first
                await client.call("leave", {}, timeout=20)
        finally:
            await client.close()
        await asyncio.sleep(0.2)
        assert not _alive(leaf) and not _alive(root)
        await client.close()  # again does no harm

    asyncio.run(run())


def test_a_process_that_cannot_be_held_does_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(_self: Any, _pid: int) -> None:
        raise OSError("no")

    monkeypatch.setattr("bridge.adapters.held.ProcessJob.adopt", fails)

    async def run() -> None:
        client = HeldClient([sys.executable, "-c", _ROOT, "x"], tmp_path, _ignore, _ignore, _ignore)
        with pytest.raises(AcpError):
            await client.start()
        assert client._proc.returncode is not None

    asyncio.run(run())


def test_vibe_is_held_the_same_way() -> None:
    assert issubclass(VibeClient, HeldClient)
    assert {"strays", "end", "close"} <= set(vars(VibeClient)) and "on_spawned" not in vars(VibeClient)
