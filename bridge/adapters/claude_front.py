"""The side of the Claude Code adapter that Bridge needs before a chat is opened (ON-043).

The rest needs claude-agent-sdk, which loads a whole MCP server with it: about a second, in which there
was no window yet. It is loaded with the first chat, or before that when the plan's limits are looked up.
"""
from __future__ import annotations

import asyncio
import importlib
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bridge.adapter import Capabilities, Emit, SessionInfo, ToolServer

if TYPE_CHECKING:
    from bridge.adapters.claude import ClaudeAdapterSession


async def load(module: str) -> Any:
    """Import a module that is slow to load, while everything else goes on."""
    return await asyncio.to_thread(importlib.import_module, module)


class ClaudeFront:
    name: str = "claude"

    def __init__(self, cli_path: str | None = None) -> None:
        self._cli_path = cli_path

    def capabilities(self) -> Capabilities:
        return Capabilities(images=True, deny_note=True, app_rules=False, asks_helpers=True)

    def options_signature(self) -> str | None:
        """Identify the installed CLI build; its model list only changes with it.

        Reads file size and time instead of running ``claude --version`` so it is
        cheap enough to poll. An npm install leaves the ``claude.cmd`` shim as it
        was on update, so the package behind it counts too.
        """
        cli_path = self._cli_path or shutil.which("claude")
        if not cli_path:
            return None
        cli = Path(cli_path)
        package = cli.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "package.json"
        parts: list[str] = []
        for path in (cli, package):
            try:
                st = path.stat()
            except OSError:
                continue
            parts.append(f"{path}|{st.st_size}|{st.st_mtime_ns}")
        return "\n".join(parts) or None

    async def list_sessions(self, folder: Path) -> list[SessionInfo]:
        return []

    async def open(
        self,
        folder: Path,
        options: dict[str, str],
        resume_id: str | None,
        emit: Emit,
        *,
        on_activity: Callable[[dict[str, Any] | None], None] | None = None,
        tool_server: ToolServer | None = None,
    ) -> ClaudeAdapterSession:
        claude = await load("bridge.adapters.claude")
        adapter = claude.ClaudeAdapter(self._cli_path)
        return await adapter.open(folder, options, resume_id, emit, on_activity=on_activity, tool_server=tool_server)
