"""Newline-delimited JSON-RPC 2.0 client for Agent Client Protocol (ACP) over stdio."""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

from bridge import system
from bridge.held_start import start_held

logger = logging.getLogger(__name__)

STREAM_LIMIT = 64 * 1024 * 1024  # 64 MiB per JSON-RPC line
_LEFT_BEHIND_S = 2.0  # that a process may take to go once it says nothing more, before Bridge looks whether something else holds its pipes


class AcpError(Exception):
    """Raised on an ACP JSON-RPC error reply, timeout, or dead child process."""

    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.data = data


class AcpClient:
    def __init__(
        self,
        argv: list[str],
        cwd: Path,
        on_notification: Callable[[str, dict[str, Any]], Awaitable[None]],
        on_request: Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]],
        on_malformed: Callable[[str], Awaitable[None]],
        *,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._argv = list(argv)
        self._cwd = Path(cwd)
        self._on_notification = on_notification
        self._on_request = on_request
        self._on_malformed = on_malformed
        self._env = dict(env) if env is not None else None

        self.on_exit: Callable[[int | None], Awaitable[None]] | None = None

        self._proc: asyncio.subprocess.Process | None = None
        self._job: system.ProcessJob | None = None
        self._queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        self._write_lock = asyncio.Lock()
        self._pending: dict[
            int,
            tuple[
                asyncio.Future[dict[str, Any]],
                Callable[[dict[str, Any]], Awaitable[None]] | None,
            ],
        ] = {}
        self._next_id = 0
        self._reader_task: asyncio.Task[None] | None = None
        self._stderr_task: asyncio.Task[None] | None = None
        self._consumer_task: asyncio.Task[None] | None = None
        self._request_tasks: set[asyncio.Task[None]] = set()
        self._stderr_tail: bytearray = bytearray()
        self._dead = False
        self._closing = False

    def _new_job(self) -> system.ProcessJob | None:
        """What holds the process and everything it ever starts. None: Bridge's own job object is enough."""
        return system.harness_job()

    async def start(self) -> None:
        try:
            self._job = self._new_job()
        except OSError as exc:  # its text says what was not started, and why
            self._dead = True
            raise AcpError(str(exc)) from exc
        try:
            self._proc = await start_held(
                self._job,
                self._argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self._cwd),
                env=self._env,
                limit=STREAM_LIMIT,
            )
            if self._job is not None and self._proc.returncode is not None:
                self._job.close()  # nothing else must keep its stderr open
                said = (await self._proc.stderr.read()).decode("utf-8", errors="replace").strip()
                raise OSError(f"it ended at once with code {self._proc.returncode}: {said[-2000:]}")
        except Exception as exc:
            self._dead = True
            self.end_all()
            raise AcpError(f"Failed to start ACP process {self._argv!r}: {exc}") from exc

        self._reader_task = asyncio.create_task(self._reader_loop())
        self._stderr_task = asyncio.create_task(self._stderr_loop())
        self._consumer_task = asyncio.create_task(self._consumer_loop())

    def end_all(self) -> None:
        """End the process and everything it started, if a job holds them."""
        if self._job is not None:
            self._job.close()

    async def _stderr_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            while True:
                chunk = await proc.stderr.read(8192)
                if not chunk:
                    break
                self._stderr_tail.extend(chunk)
                if len(self._stderr_tail) > 16384:
                    del self._stderr_tail[:-16384]
        except asyncio.CancelledError:
            raise
        except Exception:
            return

    async def _reader_loop(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            while True:
                try:
                    raw = await proc.stdout.readline()
                except ValueError as exc:
                    await self._queue.put(("malformed", f"<line limit error: {exc}>"))
                    continue
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    await self._queue.put(("malformed", line))
                    continue
                if not isinstance(obj, dict):
                    await self._queue.put(("malformed", line))
                    continue

                method = obj.get("method")
                if isinstance(method, str):
                    params = obj.get("params")
                    params_dict = params if isinstance(params, dict) else {}
                    if "id" in obj and obj["id"] is not None:
                        await self._queue.put(("request", (obj["id"], method, params_dict)))
                    else:
                        await self._queue.put(("notification", (method, params_dict)))
                elif "id" in obj and ("result" in obj or "error" in obj):
                    await self._queue.put(("reply", obj))
                else:
                    await self._queue.put(("malformed", line))
        except asyncio.CancelledError:
            raise
        finally:
            if not self._closing:
                await self._queue.put(("eof", await self._exit_code(proc)))

    async def _exit_code(self, proc: asyncio.subprocess.Process) -> int | None:
        """How the process has ended, once it has. `wait` alone also waits for whatever else has its pipes: a server
        that one of its commands left running."""
        try:
            return await asyncio.wait_for(proc.wait(), timeout=_LEFT_BEHIND_S)
        except asyncio.TimeoutError:
            pass
        while proc.returncode is None:
            await asyncio.sleep(0.1)
        self.end_all()
        return proc.returncode

    async def _consumer_loop(self) -> None:
        try:
            while True:
                kind, payload = await self._queue.get()
                if kind == "notification":
                    method, params = payload
                    try:
                        await self._on_notification(method, params)
                    except Exception:
                        logger.exception("Unhandled error in ACP notification %r", method)
                elif kind == "malformed":
                    try:
                        await self._on_malformed(payload)
                    except Exception:
                        logger.exception("Unhandled error in ACP malformed handler")
                elif kind == "reply":
                    call_id = payload.get("id")
                    entry = self._pending.pop(call_id, None)
                    if entry is None:
                        continue
                    fut, on_reply = entry
                    if "error" in payload and payload["error"] is not None:
                        err = payload["error"]
                        if isinstance(err, dict):
                            msg = str(err.get("message") or err)
                            code = err.get("code")
                            data = err.get("data")
                        else:
                            msg = str(err)
                            code = None
                            data = None
                        if not fut.done():
                            fut.set_exception(AcpError(msg, code=code, data=data))
                    else:
                        raw_res = payload.get("result")
                        if isinstance(raw_res, dict):
                            result = raw_res
                        elif raw_res is None:
                            result = {}
                        else:
                            result = {"value": raw_res}
                        if on_reply is not None:
                            try:
                                await on_reply(result)
                            except Exception as exc:
                                if not fut.done():
                                    fut.set_exception(exc)
                                continue
                        if not fut.done():
                            fut.set_result(result)
                elif kind == "request":
                    req_id, method, params = payload
                    task = asyncio.create_task(
                        self._handle_request(req_id, method, params)
                    )
                    self._request_tasks.add(task)
                    task.add_done_callback(self._request_tasks.discard)
                elif kind == "eof":
                    returncode = payload
                    self._dead = True
                    self._fail_all_pending(
                        AcpError(f"ACP process exited (code {returncode})")
                    )
                    for task in list(self._request_tasks):
                        task.cancel()
                    if self.on_exit is not None and not self._closing:
                        await self.on_exit(returncode)
                    break
        except asyncio.CancelledError:
            raise

    async def _handle_request(
        self, req_id: Any, method: str, params: dict[str, Any]
    ) -> None:
        try:
            result = await self._on_request(method, params)
            reply: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": result,
            }
        except asyncio.CancelledError:
            raise
        except AcpError as exc:
            reply = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": exc.code if exc.code is not None else -32601,
                    "message": str(exc),
                },
            }
        except Exception as exc:
            reply = {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }

        try:
            await self._write_json(reply)
        except AcpError:
            return

    async def _write_json(self, obj: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or self._dead or self._closing:
            raise AcpError("ACP process is not running.")
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        async with self._write_lock:
            if self._dead or self._closing or proc.stdin.is_closing():
                raise AcpError("ACP process is not running.")
            try:
                proc.stdin.write(data)
                await proc.stdin.drain()
            except (OSError, ConnectionError) as exc:
                raise AcpError(f"Failed writing to ACP process: {exc}") from exc

    async def _send_call(
        self,
        method: str,
        params: dict[str, Any],
        on_reply: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> tuple[int, asyncio.Future[dict[str, Any]]]:
        if self._proc is None or self._dead or self._closing:
            raise AcpError("ACP process is not running.")
        self._next_id += 1
        call_id = self._next_id
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[call_id] = (fut, on_reply)
        try:
            await self._write_json(
                {
                    "jsonrpc": "2.0",
                    "id": call_id,
                    "method": method,
                    "params": params,
                }
            )
        except Exception:
            self._pending.pop(call_id, None)
            raise
        return call_id, fut

    async def call(
        self,
        method: str,
        params: dict[str, Any],
        timeout: float | None = None,
        on_reply: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        call_id, fut = await self._send_call(method, params, on_reply=on_reply)
        if timeout is None:
            return await fut
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            self._pending.pop(call_id, None)
            raise AcpError(f"ACP call {method!r} timed out after {timeout}s") from exc

    async def notify(self, method: str, params: dict[str, Any]) -> None:
        await self._write_json(
            {
                "jsonrpc": "2.0",
                "method": method,
                "params": params,
            }
        )

    def _fail_all_pending(self, exc: AcpError) -> None:
        pending = list(self._pending.values())
        self._pending.clear()
        for fut, _ in pending:
            if not fut.done():
                fut.set_exception(exc)

    async def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            await self._close()
        finally:
            self.end_all()

    async def _close(self) -> None:
        self._dead = True
        self._fail_all_pending(AcpError("ACP client closed."))

        for task in list(self._request_tasks):
            task.cancel()
        if self._request_tasks:
            await asyncio.gather(*list(self._request_tasks), return_exceptions=True)

        proc = self._proc
        if proc is not None:
            if proc.stdin is not None and not proc.stdin.is_closing():
                try:
                    proc.stdin.close()
                except Exception:
                    pass
            if proc.returncode is None:
                try:
                    await asyncio.wait_for(proc.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    if self._job is not None:
                        self._job.close()  # also what else has its pipes, which would keep wait() waiting
                    else:
                        try:
                            proc.kill()
                        except ProcessLookupError:
                            pass
                    try:
                        await proc.wait()
                    except Exception:
                        pass

        current = asyncio.current_task()
        for bg in (self._reader_task, self._stderr_task, self._consumer_task):
            if bg is not None and bg is not current and not bg.done():
                bg.cancel()
                try:
                    await bg
                except (asyncio.CancelledError, Exception):
                    pass

        if proc is not None:
            transport = getattr(proc, "_transport", None)
            if transport is not None:
                try:
                    transport.close()
                except Exception:
                    pass
            await asyncio.sleep(0)
