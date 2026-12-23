"""Tests for bridge.adapters.acp.AcpClient using a local Python stdio stub."""
from __future__ import annotations

import asyncio
import os
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from bridge.adapters.acp import AcpClient, AcpError


def _stub_argv(code: str) -> list[str]:
    return [sys.executable, "-u", "-B", "-c", textwrap.dedent(code)]


async def _noop_notify(_method: str, _params: dict[str, Any]) -> None:
    return None


async def _noop_request(_method: str, _params: dict[str, Any]) -> dict[str, Any]:
    return {}


async def _noop_malformed(_line: str) -> None:
    return None


def test_call_gets_reply(tmp_path: Path) -> None:
    stub = """
    import json, sys
    for line in sys.stdin:
        msg = json.loads(line)
        if msg.get("method") == "ping":
            out = {"jsonrpc": "2.0", "id": msg["id"], "result": {"echo": msg["params"]}}
            sys.stdout.write(json.dumps(out) + "\\n")
            sys.stdout.flush()
            break
    """

    async def run() -> None:
        client = AcpClient(_stub_argv(stub), tmp_path, _noop_notify, _noop_request, _noop_malformed)
        await client.start()
        try:
            res = await client.call("ping", {"value": 42}, timeout=5.0)
            assert res == {"echo": {"value": 42}}
        finally:
            await client.close()

    asyncio.run(run())


def test_agent_request_reaches_on_request_and_sends_reply(tmp_path: Path) -> None:
    stub = """
    import json, sys
    # Send an agent request with a string id (matching agy's real wire format)
    req = {"jsonrpc": "2.0", "id": "1", "method": "session/request_permission", "params": {"tool": "run_command"}}
    sys.stdout.write(json.dumps(req) + "\\n")
    sys.stdout.flush()
    reply = None
    verify_id = None
    for line in sys.stdin:
        msg = json.loads(line)
        if "method" in msg and msg["method"] == "verify":
            verify_id = msg["id"]
        elif "result" in msg:
            reply = msg
        if reply is not None and verify_id is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": verify_id, "result": {"seen_reply": reply}}) + "\\n")
            sys.stdout.flush()
            break
    """

    async def run() -> None:
        seen_requests: list[tuple[str, dict[str, Any]]] = []

        async def on_request(method: str, params: dict[str, Any]) -> dict[str, Any]:
            seen_requests.append((method, params))
            return {"outcome": {"outcome": "selected", "optionId": "allow"}}

        client = AcpClient(_stub_argv(stub), tmp_path, _noop_notify, on_request, _noop_malformed)
        await client.start()
        try:
            res = await client.call("verify", {}, timeout=5.0)
            assert seen_requests == [("session/request_permission", {"tool": "run_command"})]
            assert res["seen_reply"] == {
                "jsonrpc": "2.0",
                "id": "1",
                "result": {"outcome": {"outcome": "selected", "optionId": "allow"}},
            }
        finally:
            await client.close()

    asyncio.run(run())


def test_notification_reaches_on_notification(tmp_path: Path) -> None:
    stub = """
    import json, sys
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "session/update", "params": {"n": 1}}) + "\\n")
    sys.stdout.flush()
    call_msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": call_msg["id"], "result": {"ok": True}}) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        notes: list[tuple[str, dict[str, Any]]] = []

        async def on_notification(method: str, params: dict[str, Any]) -> None:
            notes.append((method, params))

        client = AcpClient(_stub_argv(stub), tmp_path, on_notification, _noop_request, _noop_malformed)
        await client.start()
        try:
            res = await client.call("done", {}, timeout=5.0)
            assert res == {"ok": True}
            assert notes == [("session/update", {"n": 1})]
        finally:
            await client.close()

    asyncio.run(run())


def test_error_reply_raises_acp_error(tmp_path: Path) -> None:
    stub = """
    import json, sys
    msg = json.loads(sys.stdin.readline())
    err = {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32602, "message": "bad option"}}
    sys.stdout.write(json.dumps(err) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        client = AcpClient(_stub_argv(stub), tmp_path, _noop_notify, _noop_request, _noop_malformed)
        await client.start()
        try:
            with pytest.raises(AcpError, match="bad option"):
                await client.call("session/set_config_option", {"configId": "model"}, timeout=5.0)
        finally:
            await client.close()

    asyncio.run(run())


def test_killing_stub_fails_pending_calls_and_fires_on_exit(tmp_path: Path) -> None:
    stub = """
    import sys, time
    sys.stdin.readline()
    time.sleep(30)
    """

    async def run() -> None:
        exit_codes: list[int | None] = []
        exit_seen = asyncio.Event()

        async def on_exit(code: int | None) -> None:
            exit_codes.append(code)
            exit_seen.set()

        client = AcpClient(_stub_argv(stub), tmp_path, _noop_notify, _noop_request, _noop_malformed)
        client.on_exit = on_exit
        await client.start()
        try:
            call_task = asyncio.create_task(client.call("hang", {}, timeout=10.0))
            await asyncio.sleep(0.05)
            # Kill the child process externally (not via client.close())
            assert client._proc is not None
            client._proc.kill()

            with pytest.raises(AcpError):
                await call_task
            await asyncio.wait_for(exit_seen.wait(), timeout=5.0)
            assert len(exit_codes) == 1
        finally:
            await client.close()

    asyncio.run(run())


def test_malformed_line_reaches_on_malformed_and_client_keeps_working(tmp_path: Path) -> None:
    stub = """
    import json, sys
    sys.stdout.write("not valid json at all\\n")
    sys.stdout.write('{"neither": "call_reply_nor_notification"}\\n')
    sys.stdout.flush()
    msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"alive": True}}) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        bad_lines: list[str] = []

        async def on_malformed(line: str) -> None:
            bad_lines.append(line)

        client = AcpClient(_stub_argv(stub), tmp_path, _noop_notify, _noop_request, on_malformed)
        await client.start()
        try:
            res = await client.call("ping", {}, timeout=5.0)
            assert res == {"alive": True}
            assert bad_lines == [
                "not valid json at all",
                '{"neither": "call_reply_nor_notification"}',
            ]
        finally:
            await client.close()

    asyncio.run(run())


def test_one_mib_notification_line_arrives_whole(tmp_path: Path) -> None:
    stub = """
    import json, sys
    payload = "x" * (1024 * 1024)
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "big", "params": {"blob": payload}}) + "\\n")
    sys.stdout.flush()
    msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"ok": True}}) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        received: list[int] = []

        async def on_notification(method: str, params: dict[str, Any]) -> None:
            if method == "big":
                received.append(len(params["blob"]))

        client = AcpClient(_stub_argv(stub), tmp_path, on_notification, _noop_request, _noop_malformed)
        await client.start()
        try:
            res = await client.call("check", {}, timeout=10.0)
            assert res == {"ok": True}
            assert received == [1024 * 1024]
        finally:
            await client.close()

    asyncio.run(run())


def test_waiting_on_request_does_not_block_later_notification_or_reply(tmp_path: Path) -> None:
    stub = """
    import json, sys
    # Send an agent request that will stay pending
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": "req-1", "method": "perm", "params": {}}) + "\\n")
    # Immediately send a notification after it
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "after_req", "params": {"seq": 1}}) + "\\n")
    sys.stdout.flush()
    # Answer a client call while req-1 is still unanswered
    msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"got": msg["method"]}}) + "\\n")
    sys.stdout.flush()
    # Then wait for both the reply to req-1 and the confirm_reply call (in either order)
    req_reply = None
    confirm_id = None
    for line in sys.stdin:
        m = json.loads(line)
        if "method" in m and m["method"] == "confirm_reply":
            confirm_id = m["id"]
        elif "result" in m:
            req_reply = m
        if req_reply is not None and confirm_id is not None:
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": confirm_id, "result": {"req_reply": req_reply}}) + "\\n")
            sys.stdout.flush()
            break
    """

    async def run() -> None:
        release_req = asyncio.Event()
        req_started = asyncio.Event()
        notes: list[tuple[str, dict[str, Any]]] = []

        async def on_notification(method: str, params: dict[str, Any]) -> None:
            notes.append((method, params))

        async def on_request(method: str, params: dict[str, Any]) -> dict[str, Any]:
            req_started.set()
            await release_req.wait()
            return {"approved": True}

        client = AcpClient(_stub_argv(stub), tmp_path, on_notification, on_request, _noop_malformed)
        await client.start()
        try:
            await asyncio.wait_for(req_started.wait(), timeout=5.0)
            # While on_request is still blocked, both the later notification and the call reply must arrive
            res = await client.call("ping_while_blocked", {}, timeout=5.0)
            assert res == {"got": "ping_while_blocked"}
            assert notes == [("after_req", {"seq": 1})]

            release_req.set()
            res2 = await client.call("confirm_reply", {}, timeout=5.0)
            assert res2["req_reply"]["id"] == "req-1"
            assert res2["req_reply"]["result"] == {"approved": True}
        finally:
            await client.close()

    asyncio.run(run())


def test_twenty_notifications_arrive_in_exact_order(tmp_path: Path) -> None:
    stub = """
    import json, sys
    for i in range(20):
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "tick", "params": {"i": i}}) + "\\n")
    sys.stdout.flush()
    msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"ok": True}}) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        seen: list[int] = []

        async def on_notification(method: str, params: dict[str, Any]) -> None:
            if method == "tick":
                seen.append(params["i"])

        client = AcpClient(_stub_argv(stub), tmp_path, on_notification, _noop_request, _noop_malformed)
        await client.start()
        try:
            await client.call("barrier", {}, timeout=5.0)
            assert seen == list(range(20))
        finally:
            await client.close()

    asyncio.run(run())


def test_notification_reply_notification_ordering_with_slow_first_handler(tmp_path: Path) -> None:
    stub = """
    import json, sys
    msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "n", "params": {"label": "A"}}) + "\\n")
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"label": "R"}}) + "\\n")
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "n", "params": {"label": "B"}}) + "\\n")
    sys.stdout.flush()
    # Keep stdin open until second barrier call so B is guaranteed flushed and processed
    msg2 = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg2["id"], "result": {"done": True}}) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        order: list[str] = []

        async def on_notification(method: str, params: dict[str, Any]) -> None:
            label = params["label"]
            if label == "A":
                await asyncio.sleep(0.05)
            order.append(label)

        async def on_reply(result: dict[str, Any]) -> None:
            order.append(f"on_reply:{result['label']}")

        client = AcpClient(_stub_argv(stub), tmp_path, on_notification, _noop_request, _noop_malformed)
        await client.start()
        try:
            res = await client.call("first", {}, timeout=5.0, on_reply=on_reply)
            assert res == {"label": "R"}
            await client.call("barrier", {}, timeout=5.0)
            assert order == ["A", "on_reply:R", "B"]
        finally:
            await client.close()

    asyncio.run(run())


def test_consumer_survives_exception_in_on_notification(tmp_path: Path) -> None:
    stub = """
    import json, sys
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "boom", "params": {}}) + "\\n")
    sys.stdout.flush()
    msg = json.loads(sys.stdin.readline())
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": {"still_alive": True}}) + "\\n")
    sys.stdout.flush()
    """

    async def run() -> None:
        async def bad_notify(method: str, params: dict[str, Any]) -> None:
            if method == "boom":
                raise RuntimeError("handler failed")

        client = AcpClient(_stub_argv(stub), tmp_path, bad_notify, _noop_request, _noop_malformed)
        await client.start()
        try:
            res = await client.call("ping", {}, timeout=5.0)
            assert res == {"still_alive": True}
        finally:
            await client.close()

    asyncio.run(run())


_ENV_PROBE_STUB = """
import json, os, sys
sys.stdout.write(json.dumps({"jsonrpc": "2.0", "method": "probe",
                             "params": {"v": os.environ.get("BRIDGE_ACP_ENV_PROBE")}}) + "\\n")
sys.stdout.flush()
call_msg = json.loads(sys.stdin.readline())
sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": call_msg["id"], "result": {}}) + "\\n")
sys.stdout.flush()
"""


def _probe_env_value(tmp_path: Path, **kwargs: Any) -> Any:
    async def run() -> Any:
        notes: list[tuple[str, dict[str, Any]]] = []

        async def on_notification(method: str, params: dict[str, Any]) -> None:
            notes.append((method, params))

        client = AcpClient(
            _stub_argv(_ENV_PROBE_STUB), tmp_path, on_notification, _noop_request, _noop_malformed, **kwargs
        )
        await client.start()
        try:
            await client.call("done", {}, timeout=5.0)
        finally:
            await client.close()
        assert len(notes) == 1 and notes[0][0] == "probe"
        return notes[0][1]["v"]

    return asyncio.run(run())


def test_acp_client_env_default_inherits(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRIDGE_ACP_ENV_PROBE", "inherit")
    assert _probe_env_value(tmp_path) == "inherit"


def test_acp_client_env_mapping_replaces(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRIDGE_ACP_ENV_PROBE", "inherit")
    env = {**os.environ, "BRIDGE_ACP_ENV_PROBE": "given"}
    assert _probe_env_value(tmp_path, env=env) == "given"




def test_acp_client_process_hook_defaults_change_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_exec(*_argv: str, **kwargs: Any) -> Any:
        seen.update(kwargs)
        raise OSError("stop here")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)
    client = AcpClient(["x"], tmp_path, _noop_notify, _noop_request, _noop_malformed)
    with pytest.raises(AcpError):
        asyncio.run(client.start())
    assert seen["creationflags"] == (0x08000000 if os.name == "nt" else 0)
    assert AcpClient.extra_creationflags == 0
    assert client.on_spawned(object()) is None  # type: ignore[arg-type]


def test_acp_client_process_hook_failure_ends_the_process(tmp_path: Path) -> None:
    spawned: list[Any] = []

    class Client(AcpClient):
        def on_spawned(self, proc: asyncio.subprocess.Process) -> None:
            spawned.append(proc)
            raise OSError("no job")

    async def run() -> None:
        client = Client(_stub_argv("import time; time.sleep(30)"), tmp_path, _noop_notify, _noop_request, _noop_malformed)
        with pytest.raises(AcpError, match="no job"):
            await client.start()
        assert spawned[0].returncode is not None
        with pytest.raises(AcpError):
            await client.call("ping", {}, timeout=1)
        await client.close()

    asyncio.run(run())
