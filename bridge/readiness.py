"""Whether each tool can be used now (Task 6). An adapter that has ``ready()`` says so itself. For the others it is the free
sign-in check of ``bridge --check``, never a turn of a model. What cannot be told is "unknown", never "ready".
"""
from __future__ import annotations

import asyncio
import logging
import shutil
from collections.abc import Callable, Mapping

from bridge import check, system
from bridge.about_tools import about
from bridge.adapter import Adapter

logger = logging.getLogger(__name__)

UNKNOWN: tuple[str, str | None] = ("unknown", "Sign-in not known")
APART_S = 60.0  # at least, between two looks at one tool that failures have caused


async def ask_program(argv: list[str]) -> tuple[int, str]:
    """As `bridge --check` asks, held like every other process of a tool."""
    return await check.ask_program(argv, system.harness_job())


ask_vibe = check.ask_vibe


class Readiness:
    def __init__(
        self,
        adapters: Callable[[], Mapping[str, Adapter]],
        on_change: Callable[[str], None] | None = None,
        *,
        ask: check.Ask | None = None,
        ask_vibe: check.AskVibe | None = None,
        which: check.Which = shutil.which,
    ) -> None:
        self._adapters, self.on_change, self._which = adapters, on_change, which
        self._ask, self._ask_vibe = ask, ask_vibe
        self._known: dict[str, tuple[str, str | None]] = {}
        self._running: dict[str, asyncio.Task[None]] = {}
        self._due: set[str] = set()  # a failure's look waits for its time
        self._after_failure: dict[str, float] = {}  # when the last one was

    def of(self, harness: str) -> tuple[str, str | None]:
        """Never waits."""
        adapter = self._adapters().get(harness)
        if adapter is None:
            return "missing", f"{about(harness).name} is not installed."
        own = getattr(adapter, "ready", None)
        return own() if callable(own) else self._known.get(harness, UNKNOWN)

    async def look(self, harness: str) -> None:
        """While one look at a tool runs, it is the look for everybody who asks."""
        adapter = self._adapters().get(harness)
        tool = check.tool_of(harness)
        if adapter is None or callable(getattr(adapter, "ready", None)) or tool is None or not check.can_tell(tool):
            return
        running = self._running.get(harness)
        if running is None:
            running = self._running[harness] = asyncio.create_task(self._look(tool))
            running.add_done_callback(lambda _task: self._running.pop(harness, None))
        await running

    async def look_after_failure(self, harness: str) -> None:
        """A row of failures is not one check after another. One that comes too soon is looked into when its time has come."""
        if harness in self._due:
            return
        self._due.add(harness)
        try:
            loop = asyncio.get_running_loop()
            await asyncio.sleep(max(0.0, self._after_failure.get(harness, -APART_S) + APART_S - loop.time()))
            self._after_failure[harness] = loop.time()
        finally:
            self._due.discard(harness)
        await self.look(harness)

    async def _look(self, tool: check.Tool) -> None:
        before = self.of(tool.name)
        try:
            self._known[tool.name] = await self._find(tool)
        except Exception as exc:
            logger.warning("Could not tell whether %s is signed in: %r", tool.label, exc)
            self._known[tool.name] = UNKNOWN
        if self.of(tool.name) != before and self.on_change is not None:
            self.on_change(tool.name)

    async def _find(self, tool: check.Tool) -> tuple[str, str | None]:
        program = self._which(tool.needs)
        if program is None:
            return "missing", f"{tool.label} is not installed."
        signed_in = await check.who_is_signed_in(tool, program, self._ask or ask_program, self._ask_vibe or ask_vibe)
        if signed_in is None:
            return UNKNOWN
        return ("ready", None) if signed_in else ("signed_out", f"Not signed in. Run `{tool.sign_in}` at the computer.")
