import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import pytest
from aiohttp import test_utils, web

from bridge import toolserver
from bridge.toolserver import MAX_BODY, MAX_CALLS, add_tool_routes

RECORDED = Path(__file__).resolve().parent.parent / "docs" / "spikes" / "helpers" / "mcp-requests-2026-12-23.jsonl"
KEYS = {"c1": "k1-secret", "c2": "k2-secret", "recorded": "KEY"}
TOOL = {"name": "ask_helper", "description": "Ask", "inputSchema": {"type": "object", "properties": {}}}
OF_ITS_OWN = {"name": "two", "description": "Two", "inputSchema": {"type": "object", "properties": {}}}


class Backend:
    """Two chats with a key each; `call` runs whatever the test gives it."""

    def __init__(self, run: Any = None) -> None:
        self.run = run
        self.seen: list[str] = []
        self.calls: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = []
        self.finished: list[str] = []

    def check(self, chat_id: str, key: str) -> bool:
        return KEYS.get(chat_id) == key

    def listed(self, chat_id: str) -> None:
        self.seen.append(chat_id)

    def tools(self, chat_id: str) -> list[dict[str, Any]]:
        return [TOOL] if chat_id != "c2" else [TOOL, OF_ITS_OWN]

    async def call(self, chat_id: str, name: str, args: dict[str, Any], meta: dict[str, Any], say: Any) -> tuple[str, bool]:
        self.calls.append((chat_id, name, args, meta))
        text = await self.run(say) if self.run else "hi"
        self.finished.append(text)
        return text, False


def _run(body: Any, run: Any = None) -> Backend:
    backend = Backend(run)

    async def main() -> None:
        app = web.Application()
        add_tool_routes(app, backend)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await body(client, backend)

    asyncio.run(main())
    return backend


def _auth(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


def _rpc(method: str, params: dict[str, Any] | None = None, id: Any = 1) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}


def _call(args: dict[str, Any] | None = None, token: Any = None, id: Any = 1) -> dict[str, Any]:
    params: dict[str, Any] = {"name": "ask_helper", "arguments": args or {}}
    if token is not None:
        params["_meta"] = {"progressToken": token}
    return _rpc("tools/call", params, id)


def _messages(text: str) -> list[dict[str, Any]]:
    return [json.loads(line[len("data: "):]) for line in text.splitlines() if line.startswith("data: ")]


async def _post(client: Any, body: Any, chat: str = "c1", key: str = "k1-secret", **headers: str) -> Any:
    return await client.post(f"/tools/{chat}", json=body, headers=_auth(key) | headers)


def test_each_chat_has_a_list_of_its_own():
    async def body(client, backend):
        for chat, key, names in (("c1", "k1-secret", ["ask_helper"]), ("c2", "k2-secret", ["ask_helper", "two"])):
            reply = await (await _post(client, _rpc("tools/list"), chat, key)).json()
            assert [tool["name"] for tool in reply["result"]["tools"]] == names

    _run(body)


def test_initialize_list_call():
    async def body(client, backend):
        resp = await _post(client, _rpc("initialize", {"protocolVersion": "2025-06-18"}, id=0))
        reply = await resp.json()
        assert (resp.status, reply["id"]) == (200, 0)
        assert reply["result"]["protocolVersion"] == "2025-06-18"
        assert reply["result"]["serverInfo"]["name"] == "bridge"
        assert "tools" in reply["result"]["capabilities"]

        assert (await _post(client, {"jsonrpc": "2.0", "method": "notifications/initialized"})).status == 202
        assert backend.seen == []
        reply = await (await _post(client, _rpc("tools/list"))).json()
        assert reply["result"] == {"tools": [TOOL]} and backend.seen == ["c1"]

        assert (await (await _post(client, _rpc("ping"))).json())["result"] == {}
        resp = await _post(client, _call({"task": "x"}, id="abc"))
        [reply] = _messages(await resp.text())
        assert reply == {"jsonrpc": "2.0", "id": "abc", "result": {"content": [{"type": "text", "text": "hi"}], "isError": False}}
        assert backend.calls == [("c1", "ask_helper", {"task": "x"}, {})]

    _run(body)


@pytest.mark.parametrize("line", RECORDED.read_text(encoding="utf-8").splitlines(), ids=lambda l: f"{json.loads(l)['who']}-{(json.loads(l).get('body') or {}).get('method')}")
def test_recorded_requests(line):
    rec = json.loads(line)
    sent = rec.get("body") or {}

    async def body(client, backend):
        resp = await client.request(rec["http"], "/tools/recorded", headers=rec["headers"], data=json.dumps(sent) if sent else None)
        text = await resp.text()
        if rec["http"] == "GET":
            assert resp.status == 405
        elif "id" not in sent:
            assert (resp.status, text) == (202, "")
        else:
            [reply] = _messages(text) if resp.content_type == "text/event-stream" else [json.loads(text)]
            assert (resp.status, reply["id"]) == (200, sent["id"])
            method = sent["method"]
            if method == "initialize":
                assert reply["result"]["protocolVersion"] == sent["params"]["protocolVersion"]
            elif method == "tools/list":
                assert reply["result"]["tools"] == [TOOL]
            elif method == "tools/call":
                assert reply["result"]["content"][0]["text"] == "hi"
                assert backend.calls[0][1:3] == ("ask_helper", sent["params"]["arguments"])
                assert backend.calls[0][3] == sent["params"].get("_meta", {})
            else:
                assert reply["error"]["code"] == -32601

    _run(body)


def test_refusals():
    async def body(client, backend):
        listing = _rpc("tools/list")
        assert (await client.post("/tools/c1", json=listing)).status == 401
        assert (await _post(client, listing, key="wrong")).status == 401
        assert (await _post(client, listing, key="k2-secret")).status == 401
        assert (await _post(client, listing, chat="nobody")).status == 401
        assert (await client.post("/tools/c1", json=listing, headers={"Authorization": "k1-secret"})).status == 401
        assert (await _post(client, listing, Origin="http://127.0.0.1:1234")).status == 403
        assert (await _post(client, listing, Origin="null")).status == 403
        assert (await client.post("/tools/c1", data=b"x" * (MAX_BODY + 1), headers=_auth("k1-secret"))).status == 413
        assert (await client.post("/tools/c1", data=b"{nope", headers=_auth("k1-secret"))).status == 400
        assert (await client.post("/tools/c1", json=[listing], headers=_auth("k1-secret"))).status == 400
        assert (await client.get("/tools/c1", headers=_auth("k1-secret"))).status == 405
        assert (await client.delete("/tools/c1", headers=_auth("k1-secret"))).status == 405
        reply = await (await _post(client, _rpc("resources/list"))).json()
        assert reply["error"]["code"] == -32601
        assert backend.seen == [] and backend.calls == []

    _run(body)


def test_a_large_body_within_the_limit_arrives():
    async def body(client, backend):
        text = "x" * (MAX_BODY - 1000)
        await (await _post(client, _call({"task": text}))).text()
        assert backend.calls[0][2]["task"] == text

    _run(body)


def test_progress_is_streamed(monkeypatch):
    monkeypatch.setattr(toolserver, "PROGRESS_SECONDS", 0.02)

    async def slow(say):
        say("opening")
        await asyncio.sleep(0.05)
        say("reading a.py")
        await asyncio.sleep(0.06)
        return "done"

    async def body(client, backend):
        resp = await _post(client, _call(token=7))
        assert resp.content_type == "text/event-stream"
        *progress, reply = _messages(await resp.text())
        assert len(progress) >= 2 and all(p["method"] == "notifications/progress" for p in progress)
        assert all("id" not in p and p["params"]["progressToken"] == 7 for p in progress)
        steps = [p["params"]["progress"] for p in progress]
        assert steps == sorted(set(steps))
        said = [p["params"]["message"] for p in progress]
        assert said[0] == "opening" and said[-1] == "reading a.py"
        assert reply["result"]["content"][0]["text"] == "done"

        text = await (await _post(client, _call())).text()
        assert len(_messages(text)) == 1 and [l for l in text.splitlines() if l.startswith(":")]

    _run(body, slow)


def test_ninth_call_at_once():
    gate: list[asyncio.Event] = []

    async def held(_say):
        gate.append(asyncio.Event()) if not gate else None
        await gate[0].wait()
        return "late"

    async def body(client, backend):
        waiting = [asyncio.create_task(_post(client, _call(id=n))) for n in range(MAX_CALLS)]
        while len(backend.calls) < MAX_CALLS:
            await asyncio.sleep(0.005)
        [reply] = _messages(await (await _post(client, _call(id=99))).text())
        assert reply["result"] == {"content": [{"type": "text", "text": "Eight calls are already open in this chat."}], "isError": True}
        assert len(backend.calls) == MAX_CALLS

        other = asyncio.create_task(_post(client, _call(), chat="c2", key="k2-secret"))
        while len(backend.calls) == MAX_CALLS:
            await asyncio.sleep(0.005)
        gate[0].set()
        for task in [*waiting, other]:
            assert _messages(await (await task).text())[-1]["result"]["isError"] is False
        [reply] = _messages(await (await _post(client, _call())).text())  # the places are free again
        assert reply["result"]["isError"] is False

    _run(body, held)


def test_lost_connection_does_not_end_the_call():
    started = []

    async def slow(_say):
        started.append(True)
        await asyncio.sleep(0.15)
        return "finished anyway"

    async def body(client, backend):
        task = asyncio.create_task(_post(client, _call(token=1)))
        while not started:
            await asyncio.sleep(0.005)
        resp = await asyncio.wait_for(task, 1)
        resp.close()
        for _ in range(100):
            if backend.finished:
                break
            await asyncio.sleep(0.01)
        assert backend.finished == ["finished anyway"]

    _run(body, slow)


def test_backend_error():
    async def broken(_say):
        raise RuntimeError("boom")

    async def body(client, backend):
        text = await (await _post(client, _call())).text()
        [reply] = _messages(text)
        assert reply["result"] == {"content": [{"type": "text", "text": "Bridge could not do this: boom"}], "isError": True}
        assert "Traceback" not in text

    _run(body, broken)


def test_key_is_never_logged(caplog, monkeypatch):
    monkeypatch.setattr(toolserver, "PROGRESS_SECONDS", 0.02)
    caplog.set_level(logging.DEBUG)
    for test in (test_initialize_list_call, test_refusals, test_backend_error, test_lost_connection_does_not_end_the_call):
        test()
    assert not [r for r in caplog.records if "k1-secret" in r.getMessage() or "k2-secret" in r.getMessage() or "k1-secret" in str(r.exc_info)]
