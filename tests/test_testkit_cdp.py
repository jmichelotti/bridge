"""CdpConnection against a fake CDP endpoint (aiohttp.web on port 0)."""

from __future__ import annotations

import asyncio

import aiohttp
import pytest
from aiohttp import web

from bridge.testkit.cdp import CdpConnection, CdpDisconnected, CdpError


def run_with_server(handler, scenario, **connect_kw):
    """Serve `handler(ws)` on port 0 and run `scenario(conn)` against it."""

    async def main():
        async def ws_handler(request):
            ws = web.WebSocketResponse()
            await ws.prepare(request)
            await handler(ws)
            return ws

        app = web.Application()
        app.router.add_get("/cdp", ws_handler)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        async with aiohttp.ClientSession() as http:
            conn = await CdpConnection.connect(
                f"ws://127.0.0.1:{port}/cdp", http=http, **connect_kw
            )
            try:
                return await scenario(conn)
            finally:
                await conn.close()
                await runner.cleanup()

    return asyncio.run(asyncio.wait_for(main(), 5))


def test_responses_routed_by_id_out_of_order():
    async def handler(ws):
        first = await ws.receive_json()
        second = await ws.receive_json()
        await ws.send_json({"id": second["id"], "result": {"v": "second"}})
        await ws.send_json({"id": first["id"], "result": {"v": "first"}})
        await ws.receive()

    async def scenario(conn):
        a = asyncio.ensure_future(conn.call("A.one"))
        await asyncio.sleep(0)
        b = asyncio.ensure_future(conn.call("B.two"))
        return await a, await b

    a, b = run_with_server(handler, scenario)
    assert a == {"v": "first"}
    assert b == {"v": "second"}


def test_events_interleaved_with_responses_reach_callbacks_and_buffer():
    async def handler(ws):
        req = await ws.receive_json()
        await ws.send_json({"method": "Foo.happened", "params": {"n": 1}})
        await ws.send_json({"id": req["id"], "result": {}})
        await ws.send_json({"method": "Foo.happened", "params": {"n": 2}})
        await ws.send_json({"method": "Bar.other", "params": {"n": 3}})
        await ws.receive()

    async def scenario(conn):
        seen = []
        conn.on("Foo.happened", lambda p: seen.append(p))
        await conn.call("Foo.enable")
        for _ in range(50):
            if len(conn.events) == 3:
                break
            await asyncio.sleep(0.01)
        return seen, list(conn.events)

    seen, events = run_with_server(handler, scenario)
    assert seen == [{"n": 1}, {"n": 2}]
    assert events == [
        {"method": "Foo.happened", "params": {"n": 1}},
        {"method": "Foo.happened", "params": {"n": 2}},
        {"method": "Bar.other", "params": {"n": 3}},
    ]


def test_error_reply_raises_cdp_error():
    async def handler(ws):
        req = await ws.receive_json()
        await ws.send_json({"id": req["id"], "error": {"code": -32000, "message": "nope"}})
        await ws.receive()

    async def scenario(conn):
        with pytest.raises(CdpError, match="nope"):
            await conn.call("X.y")

    run_with_server(handler, scenario)


def test_disconnect_fails_all_pending_calls():
    async def handler(ws):
        await ws.receive_json()
        await ws.receive_json()
        await ws.close()

    async def scenario(conn):
        a = asyncio.ensure_future(conn.call("A.one"))
        b = asyncio.ensure_future(conn.call("B.two"))
        results = await asyncio.gather(a, b, return_exceptions=True)
        with pytest.raises(CdpDisconnected):
            await conn.call("C.three")
        return results

    results = run_with_server(handler, scenario)
    assert all(isinstance(r, CdpDisconnected) for r in results)


def test_call_timeout():
    async def handler(ws):
        async for _ in ws:  # read, never answer
            pass

    async def scenario(conn):
        with pytest.raises(asyncio.TimeoutError):
            await conn.call("Slow.call", timeout=0.1)
        assert not conn._pending

    run_with_server(handler, scenario)


def test_buffer_overflow_sets_flag():
    async def handler(ws):
        for n in range(5):
            await ws.send_json({"method": "E.e", "params": {"n": n}})
        await ws.receive()

    async def scenario(conn):
        for _ in range(100):
            if conn.overflowed:
                break
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)
        return conn.overflowed, [e["params"]["n"] for e in conn.events]

    overflowed, kept = run_with_server(handler, scenario, buffer_limit=3)
    assert overflowed is True
    assert kept == [2, 3, 4]


def test_skipped_methods_reach_callbacks_but_not_the_buffer():
    async def handler(ws):
        for n in range(5):
            await ws.send_json({"method": "Kept.elsewhere", "params": {"n": n}})
        await ws.send_json({"method": "Other.e", "params": {"n": 9}})
        await ws.receive()

    async def scenario(conn):
        seen = []
        conn.on("Kept.elsewhere", lambda p: seen.append(p["n"]))
        for _ in range(100):
            if conn.events:
                break
            await asyncio.sleep(0.01)
        return seen, [e["method"] for e in conn.events], conn.overflowed

    seen, buffered, overflowed = run_with_server(
        handler, scenario, buffer_limit=3, buffer_skip={"Kept.elsewhere"}
    )
    assert seen == [0, 1, 2, 3, 4]
    assert buffered == ["Other.e"]
    assert overflowed is False


def test_raising_callback_does_not_stop_routing():
    async def handler(ws):
        await ws.send_json({"method": "E.e", "params": {"n": 1}})
        await ws.send_json({"method": "E.e", "params": {"n": 2}})
        await ws.receive()

    async def scenario(conn):
        got = []

        def bad(params):
            got.append(params["n"])
            raise ValueError("boom")

        conn.on("E.e", bad)
        for _ in range(100):
            if len(got) == 2:
                break
            await asyncio.sleep(0.01)
        return got

    assert run_with_server(handler, scenario) == [1, 2]
