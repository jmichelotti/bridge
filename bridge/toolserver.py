"""A small MCP tool server inside Bridge's own web server (ON-039).

A harness session gets its address and a key at launch. This file speaks the protocol and knows nothing of what the
tools do: a ``ToolBackend`` checks the key, lists the tools and runs a call.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from collections.abc import Callable
from typing import Any, Protocol

from aiohttp import web

logger = logging.getLogger(__name__)

SERVER_NAME = "bridge"
MAX_BODY = 256 * 1024
MAX_CALLS = 8  # open at once in one chat
PROGRESS_SECONDS = 10.0

_METHOD_NOT_FOUND = -32601
_PROTOCOL = "2025-06-18"  # only for a client that names none

Say = Callable[[str], None]  # sets the line the next progress message carries


class ToolBackend(Protocol):
    def check(self, chat_id: str, key: str) -> bool: ...

    def listed(self, chat_id: str) -> None:
        """A tool list was asked for with the right key."""

    def tools(self, chat_id: str) -> list[dict[str, Any]]:
        """Those of this chat: not every chat has the same ones."""

    async def call(self, chat_id: str, name: str, args: dict[str, Any], meta: dict[str, Any], say: Say) -> tuple[str, bool]:
        """The text for the model, and whether it is an error."""


class MoreTools(Protocol):
    """A second desk behind the same server, whose tools only some chats have (ON-047)."""

    def names(self, session: Any) -> tuple[str, ...]:
        """The names of the tools this chat has here; none for most."""

    def tools(self, session: Any) -> list[dict[str, Any]]: ...

    async def call(self, session: Any, name: str, args: dict[str, Any]) -> tuple[str, bool]:
        """The text for the model, and whether it is an error."""


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _result(text: str, is_error: bool) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def _bearer(request: web.Request) -> str:
    scheme, _, key = request.headers.get("Authorization", "").partition(" ")
    return key.strip() if scheme.lower() == "bearer" else ""


async def _read_body(request: web.Request) -> bytes | None:
    """The body, or None when it is over the limit. The app's own limit is far higher, for uploads."""
    if (request.content_length or 0) > MAX_BODY:
        return None
    data = bytearray()
    async for chunk in request.content.iter_any():
        data += chunk
        if len(data) > MAX_BODY:
            return None
    return bytes(data)


def add_tool_routes(app: web.Application, backend: ToolBackend) -> None:
    """Serve ``/tools/{chat}``. Call this before a catch-all route is added."""
    open_calls: Counter[str] = Counter()
    running: set[asyncio.Task[dict[str, Any]]] = set()

    async def _run(chat: str, params: dict[str, Any], say: Say) -> dict[str, Any]:
        name = str(params.get("name") or "")
        try:
            return _result(*await backend.call(chat, name, _dict(params.get("arguments")), _dict(params.get("_meta")), say))
        except Exception as exc:
            logger.exception("The tool %s failed", name)
            return _result(f"Bridge could not do this: {exc}", True)

    def _start(chat: str, params: dict[str, Any], say: Say) -> asyncio.Task[dict[str, Any]]:
        """Run a call in a task of its own, so a dropped connection leaves it alone."""

        def _ended(task: asyncio.Task[dict[str, Any]]) -> None:
            running.discard(task)
            open_calls[chat] -= 1

        open_calls[chat] += 1
        task = asyncio.get_running_loop().create_task(_run(chat, params, say))
        running.add(task)
        task.add_done_callback(_ended)
        return task

    async def _answer_call(request: web.Request, chat: str, message: dict[str, Any]) -> web.StreamResponse:
        params = _dict(message.get("params"))
        token = _dict(params.get("_meta")).get("progressToken")
        now = {"line": ""}
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})

        async def _send(payload: dict[str, Any]) -> None:
            await resp.write(f"event: message\ndata: {json.dumps({'jsonrpc': '2.0'} | payload)}\n\n".encode())

        task: asyncio.Task[dict[str, Any]] | None = None
        if open_calls[chat] < MAX_CALLS:
            task = _start(chat, params, lambda line: now.update(line=line))
        try:
            await resp.prepare(request)
            step = 0
            while task is not None and not (await asyncio.wait({task}, timeout=PROGRESS_SECONDS))[0]:
                step += 1
                if token is None:
                    await resp.write(b": still working\n\n")
                    continue
                said = {"message": now["line"]} if now["line"] else {}
                await _send({"method": "notifications/progress", "params": {"progressToken": token, "progress": step} | said})
            result = task.result() if task is not None else _result("Eight calls are already open in this chat.", True)
            await _send({"id": message["id"], "result": result})
            await resp.write_eof()
        except ConnectionError:
            logger.info("The harness of chat %s left a tool call before its answer", chat)
        return resp

    async def handle(request: web.Request) -> web.StreamResponse:
        chat = request.match_info["chat"]
        if "Origin" in request.headers:  # only a web page sends one
            raise web.HTTPForbidden(text="Not for web pages")
        if not backend.check(chat, _bearer(request)):
            raise web.HTTPUnauthorized(text="Wrong key")
        if request.method != "POST":
            raise web.HTTPMethodNotAllowed(request.method, ["POST"])
        data = await _read_body(request)
        if data is None:
            raise web.HTTPRequestEntityTooLarge(MAX_BODY, request.content_length or MAX_BODY + 1)
        try:
            message = json.loads(data)
        except ValueError:
            message = None
        if not isinstance(message, dict):
            raise web.HTTPBadRequest(text="Not a JSON object")
        if "id" not in message:  # a notification
            return web.Response(status=202)

        method = message.get("method")
        if method == "tools/call":
            return await _answer_call(request, chat, message)
        if method == "initialize":
            result: dict[str, Any] = {
                "protocolVersion": _dict(message.get("params")).get("protocolVersion") or _PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": "1"},
            }
        elif method == "tools/list":
            backend.listed(chat)
            result = {"tools": backend.tools(chat)}
        elif method == "ping":
            result = {}
        else:
            error = {"code": _METHOD_NOT_FOUND, "message": "Method not found"}
            return web.json_response({"jsonrpc": "2.0", "id": message["id"], "error": error})
        return web.json_response({"jsonrpc": "2.0", "id": message["id"], "result": result})

    app.router.add_route("*", "/tools/{chat}", handle)
