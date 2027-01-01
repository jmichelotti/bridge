"""Starts a harness's process so that whatever it starts itself is held with it (ON-044)."""

from __future__ import annotations

import asyncio
import os
import subprocess
from typing import Any

from bridge import system

_PATIENCE_S = 10.0


async def start_held(job: system.ProcessJob | None, argv: list[str], **options: Any) -> asyncio.subprocess.Process:
    """The process, once it is held in the job or has ended already. Without a job it is started as it is.

    An error means that nothing of it runs, and that the job is closed.
    """
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    if os.name != "nt":
        options["start_new_session"] = True  # Ctrl+C in a terminal is for Bridge, which closes its chats itself
    if job is None:
        return await asyncio.create_subprocess_exec(*argv, creationflags=flags, **options)
    proc, taken = None, False
    try:
        proc = await asyncio.create_subprocess_exec(*job.wrap(argv), creationflags=flags | system.START_FLAGS, **options)
        try:
            job.adopt(proc.pid)
        except ProcessLookupError:
            await proc.wait()  # it has ended already, and is gone; what it said is what the caller wants
        taken = True
        async with asyncio.timeout(_PATIENCE_S):
            while proc.returncode is None and not job.holds():
                await asyncio.sleep(0.005)
        return proc
    except BaseException as exc:
        job.close()  # ends the process, if the job has it
        if proc is not None:
            if not taken:
                proc.kill()
            await proc.wait()
        if isinstance(exc, TimeoutError):
            raise OSError(f"it was not held within {_PATIENCE_S:g} s") from exc
        raise
