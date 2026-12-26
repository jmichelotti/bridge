"""Other programs that Bridge runs to their end: git over the network, uv, ssh (ON-044).

They ask the network through programs of their own. So when it takes too long, or Bridge closes, all of them are ended together: one
that still waits would keep Bridge from ending.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from bridge import system


@dataclass(frozen=True)
class Done:
    code: int
    said: str
    complained: str


async def run(argv: list[str], patience: float, *, env: Mapping[str, str] | None = None, given: str = "") -> Done:
    """Run it with this as its input. A TimeoutError when it has not ended after ``patience`` seconds, and an OSError when it
    cannot be started. It runs in a thread, as `gitinfo.run_git` does and for the same reason."""
    given_up = threading.Event()
    started: list[subprocess.Popen[bytes]] = []

    def _run() -> Done:
        if given_up.is_set():
            return Done(-1, "", "")
        how: dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}  # to be ended together
        pipe = subprocess.PIPE
        with subprocess.Popen(argv, stdin=pipe, stdout=pipe, stderr=pipe, env=env, **how) as proc:
            started.append(proc)
            said, complained = proc.communicate(given.encode("utf-8"))
        return Done(proc.returncode, said.decode("utf-8", errors="replace"), complained.decode("utf-8", errors="replace").strip())

    running = asyncio.ensure_future(asyncio.to_thread(_run))
    try:
        return await asyncio.wait_for(asyncio.shield(running), patience)
    finally:
        given_up.set()
        while not running.done():
            for proc in started:
                await system.kill_tree(proc.pid)
            await asyncio.wait([running], timeout=0.5)  # or it was just about to start
