"""Processes in tests, on either system (ON-044)."""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from bridge import system


def alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True).stdout
        return f'"{pid}"' in out
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"  # ended, and nobody has asked how
    except OSError:
        return False


def gone(*pids: int, within: float = 3.0) -> bool:
    """Whether they have all ended. A busy machine lists a process for a moment after it was killed."""
    until = time.monotonic() + within
    while any(map(alive, pids)):
        if time.monotonic() > until:
            return False
        time.sleep(0.02)
    return True


async def start_held(job: system.ProcessJob, argv: list[str], **pipes: Any) -> asyncio.subprocess.Process:
    """A process whose whole offspring is held in the job, started as `AcpClient` does it."""
    flags = (subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) | system.START_FLAGS
    proc = await asyncio.create_subprocess_exec(*job.wrap(argv), creationflags=flags, **pipes)
    job.adopt(proc.pid)
    while not job.holds():
        assert proc.returncode is None
        await asyncio.sleep(0.005)
    return proc
