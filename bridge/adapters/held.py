"""``AcpClient`` whose process, and everything it ever starts, is held in a job of its own and ends with it, on Windows
too (ON-037, ON-039)."""
from __future__ import annotations

from bridge import system
from bridge.adapters.acp import AcpClient


class HeldClient(AcpClient):
    def _new_job(self) -> system.ProcessJob:
        return system.ProcessJob()
