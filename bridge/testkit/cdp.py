"""One Chrome DevTools Protocol WebSocket connection (ON-025).

A single receiver task routes each reply to its pending call by id and each
event to subscribers and a bounded buffer (methods named in ``buffer_skip``,
which their subscribers keep elsewhere, go to subscribers only). When the
socket ends, every pending call fails at once; every call has a timeout.
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import logging
from collections.abc import Callable, Collection

import aiohttp

log = logging.getLogger(__name__)


class CdpError(RuntimeError):
    """The browser answered a call with an error, or the call failed."""


class CdpDisconnected(CdpError):
    """The connection is closed or went away."""


class CdpConnection:
    def __init__(
        self,
        ws: aiohttp.ClientWebSocketResponse,
        buffer_limit: int,
        buffer_skip: Collection[str] = (),
    ) -> None:
        self._ws = ws
        self._buffer_skip = frozenset(buffer_skip)
        self._next_id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._subs: dict[str, list[Callable[[dict], None]]] = {}
        self._closed = False
        self.events: collections.deque[dict] = collections.deque(maxlen=buffer_limit)
        self.overflowed = False
        self._receiver: asyncio.Task | None = None

    @classmethod
    async def connect(
        cls,
        ws_url: str,
        *,
        http: aiohttp.ClientSession,
        buffer_limit: int = 10_000,
        buffer_skip: Collection[str] = (),
    ) -> "CdpConnection":
        # max_msg_size=0: screenshots come back as one multi-MB message.
        ws = await http.ws_connect(ws_url, max_msg_size=0)
        conn = cls(ws, buffer_limit, buffer_skip)
        conn._receiver = asyncio.ensure_future(conn._receive_loop())
        return conn

    def on(self, method: str, callback: Callable[[dict], None]) -> None:
        self._subs.setdefault(method, []).append(callback)

    async def call(
        self, method: str, params: dict | None = None, *, timeout: float = 10.0
    ) -> dict:
        if self._closed or self._ws.closed:
            raise CdpDisconnected("connection is closed")
        self._next_id += 1
        call_id = self._next_id
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[call_id] = fut
        try:
            await self._ws.send_json(
                {"id": call_id, "method": method, "params": params or {}}
            )
            return await asyncio.wait_for(fut, timeout)
        except (ConnectionError, aiohttp.ClientError) as exc:
            raise CdpDisconnected(str(exc)) from exc
        finally:
            self._pending.pop(call_id, None)

    async def _receive_loop(self) -> None:
        try:
            async for msg in self._ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    if msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED):
                        break
                    continue
                try:
                    data = msg.json()
                except ValueError:
                    continue
                self._dispatch(data)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("cdp receiver failed")
        finally:
            self._fail_pending()

    def _dispatch(self, data: dict) -> None:
        if "id" in data:
            fut = self._pending.get(data["id"])
            if fut is None or fut.done():
                return
            if "error" in data:
                err = data["error"]
                text = err.get("message", err) if isinstance(err, dict) else err
                fut.set_exception(CdpError(f"{text}"))
            else:
                fut.set_result(data.get("result", {}))
            return
        method = data.get("method")
        if not method:
            return
        params = data.get("params", {})
        if method not in self._buffer_skip:
            if len(self.events) == self.events.maxlen:
                self.overflowed = True
            self.events.append({"method": method, "params": params})
        for cb in list(self._subs.get(method, ())):
            try:
                cb(params)
            except Exception:
                log.exception("cdp subscriber for %s raised", method)

    def _fail_pending(self) -> None:
        self._closed = True
        for fut in list(self._pending.values()):
            if not fut.done():
                fut.set_exception(CdpDisconnected("connection closed"))

    async def close(self) -> None:
        self._closed = True
        if not self._ws.closed:
            with contextlib.suppress(Exception):
                await self._ws.close()
        task = self._receiver
        if task is not None and not task.done():
            task.cancel()
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._fail_pending()
