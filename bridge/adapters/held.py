"""``AcpClient`` whose process, and everything it ever starts, is held in a job object and ends with it (ON-037, ON-039)."""
from __future__ import annotations

import asyncio
from typing import Any

from bridge.adapters.acp import AcpClient
from bridge.procjob import CREATE_SUSPENDED, ProcessJob


class HeldClient(AcpClient):
    extra_creationflags = CREATE_SUSPENDED

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._job: ProcessJob | None = None

    def on_spawned(self, proc: asyncio.subprocess.Process) -> None:
        job = ProcessJob()
        try:
            job.adopt(proc.pid)
        except BaseException:
            job.close()
            raise
        self._job = job

    def end_all(self) -> None:
        if self._job is not None:
            self._job.close()

    async def close(self) -> None:
        try:
            await super().close()
        finally:
            self.end_all()
