import asyncio
import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import test_utils

from bridge import claude_spend, helpers, paths
from bridge.about_tools import about, as_page
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.gitinfo import GitBranchCache
from bridge.ledger import Ledger
from bridge.server import DESK, MAILBOX, Hooks, build_app, make_manager, serve
from bridge.session import Refused
from bridge.updates import State, UpdateError

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"


def _setup(tmp_path: Path, *, app_rules: bool = True):
    data_dir = tmp_path / "app"
    gui_dir = tmp_path / "gui"
    gui_dir.mkdir(parents=True)
    (gui_dir / "index.html").write_text("<html><body>Bridge</body></html>", encoding="utf-8")

    hooks = Hooks()
    ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
    adapters = {"fake": FakeAdapter(app_rules=app_rules)}
    manager = make_manager(data_dir, adapters, ledger, hooks)
    app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir)
    return app, manager, ledger, hooks, data_dir


async def _ws_call(ws, op: str, req_id: str, **params) -> tuple[dict, list[dict]]:
    await ws.send_json({"id": req_id, "op": op, **params})
    buffered: list[dict] = []
    while True:
        msg = await asyncio.wait_for(ws.receive_json(), timeout=3.0)
        if msg.get("type") == "reply" and msg.get("id") == req_id:
            return msg, buffered
        buffered.append(msg)


async def _recv_until(ws, pred, buffered: list[dict] | None = None, timeout: float = 15.0) -> list[dict]:
    seen = list(buffered or [])
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred(seen):
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError(f"Condition not met; frames seen: {seen}")
        msg = await asyncio.wait_for(ws.receive_json(), timeout=remaining)
        seen.append(msg)
    return seen


@pytest.mark.parametrize("name", ["windows", "linux"])
def test_index_names_the_system(tmp_path, monkeypatch, name):
    """The page must not ask the browser: in time the two can be on different machines."""
    from bridge import system

    real = Path(__file__).resolve().parent.parent / "bridge" / "gui" / "index.html"

    async def run():
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        monkeypatch.setattr(system, "NAME", name)
        (tmp_path / "gui" / "index.html").write_bytes(real.read_bytes())
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            for address in ("/", "/index.html"):
                got = await client.get(address)
                assert got.status == 200 and got.content_type == "text/html"
                body = await got.read()
                if name == "windows":
                    assert body == real.read_bytes()
                else:
                    assert b'<html lang="en" data-theme="bridge" data-system="linux">' in body
                    assert body.replace(b' data-system="linux"', b"", 1) == real.read_bytes()
        await manager.stop_all()

    asyncio.run(run())


def test_a_page_that_goes_while_it_is_answered_is_no_error(tmp_path, monkeypatch, caplog):
    """It was loaded again, say. The next one has a connection of its own."""

    async def run():
        app, manager, _ledger, hooks, _data = _setup(tmp_path)
        asked, gone = asyncio.Event(), asyncio.Event()

        async def probe(harness):
            asked.set()
            await gone.wait()
            if harness == "refused":
                raise Refused("no")
            return []

        monkeypatch.setattr(manager, "probe", probe)
        runner, port = await serve(app, hooks)
        address = f"http://127.0.0.1:{port}/ws?token=secret-token"
        try:
            async with aiohttp.ClientSession() as http:
                for harness in ("fake", "refused"):
                    asked.clear()
                    gone.clear()
                    ws = await http.ws_connect(address)
                    [there] = hooks.sockets
                    await ws.send_json({"id": "1", "op": "probe", "harness": harness})
                    await asyncio.wait_for(asked.wait(), 3)
                    ws._response.connection.transport.abort()
                    await asyncio.sleep(0.1)
                    gone.set()
                    async with asyncio.timeout(3):
                        while there in hooks.sockets:
                            await asyncio.sleep(0.01)
                async with http.ws_connect(address) as another:
                    reply, _ = await _ws_call(another, "probe", "2", harness="fake")
                    assert reply["ok"] is True
        finally:
            await manager.stop_all()
            await runner.cleanup()

    asyncio.run(run())
    assert [r.getMessage() for r in caplog.records if r.levelname == "ERROR"] == []


def test_bridge_is_opened_again_when_the_page_asks(tmp_path):
    async def run():
        app, manager, _ledger, hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client, client.ws_connect("/ws?token=secret-token") as ws:
            try:
                reply, _ = await _ws_call(ws, "restart", "1")  # without a window of its own
                assert not reply["ok"] and "Quit Bridge and start it again" in reply["error"]

                asked = []
                hooks.restart_hook = lambda: asked.append(threading.current_thread())
                reply, _ = await _ws_call(ws, "restart", "2")
                assert reply["ok"] and reply["result"] == {}
                assert len(asked) == 1 and asked[0] is not threading.current_thread()  # it takes a moment, and the page goes on

                session = await manager.create(tmp_path, "fake", {})
                await session.send(session.incarnation, [{"type": "text", "text": "perm"}])
                async with asyncio.timeout(3):
                    while session.state != "waiting":
                        await asyncio.sleep(0.01)
                reply, _ = await _ws_call(ws, "restart", "3")
                assert reply["ok"] and reply["result"] == {"working": 1} and len(asked) == 1
                another = await manager.create(tmp_path, "fake", {})
                await another.send(another.incarnation, [{"type": "text", "text": "background"}])
                async with asyncio.timeout(3):
                    while not (another.state == "idle" and another.background):
                        await asyncio.sleep(0.01)
                reply, _ = await _ws_call(ws, "restart", "3b", anyway=1)
                assert reply["ok"] and reply["result"] == {"working": 2} and len(asked) == 1  # one more than the operator has agreed to
                reply, _ = await _ws_call(ws, "restart", "4", anyway=2)
                assert reply["ok"] and reply["result"] == {} and len(asked) == 2

                def cannot():
                    raise UpdateError("Nobody there.")

                hooks.restart_hook = cannot
                reply, _ = await _ws_call(ws, "restart", "5", anyway=2)
                assert not reply["ok"] and reply["error"] == "Nobody there."
            finally:
                await manager.stop_all()

    asyncio.run(run())


def test_bridge_quits_when_the_page_asks_and_asks_first_when_a_chat_works(tmp_path):
    async def run():
        app, manager, _ledger, hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client, client.ws_connect("/ws?token=secret-token") as ws:
            try:
                reply, _ = await _ws_call(ws, "quit", "1")  # no service around it
                assert not reply["ok"] and "cannot quit" in reply["error"]
                asked: list = []
                hooks.quit_hook = lambda: asked.append(True)
                session = await manager.create(tmp_path, "fake", {})
                await session.send(session.incarnation, [{"type": "text", "text": "perm"}])
                async with asyncio.timeout(3):
                    while session.state != "waiting":
                        await asyncio.sleep(0.01)
                reply, _ = await _ws_call(ws, "quit", "2")
                assert reply["ok"] and reply["result"] == {"working": 1} and asked == []
                another = await manager.create(tmp_path, "fake", {})
                await another.send(another.incarnation, [{"type": "text", "text": "perm"}])
                async with asyncio.timeout(3):
                    while another.state != "waiting":
                        await asyncio.sleep(0.01)
                reply, _ = await _ws_call(ws, "quit", "2b", anyway=1)  # one more than the operator has agreed to
                assert reply["ok"] and reply["result"] == {"working": 2} and asked == []
                await another.stop()
                reply, _ = await _ws_call(ws, "quit", "3", anyway=1)
                assert reply["ok"] and reply["result"] == {} and asked == [True]
            finally:
                await manager.stop_all()

    asyncio.run(run())


class _Updates:
    """Stands in for `bridge.updates.Updates`. Nobody is asked and nothing moves."""

    def __init__(self):
        self.looks, self.installed = 0, []

    async def look(self):
        self.looks += 1
        return State("ready", "A newer Bridge is ready.", "abc", ("Say hello",), 5.0)

    async def install(self, sha):
        self.installed.append(sha)


def test_a_newer_bridge_is_offered_when_the_operator_wants_to_know(tmp_path):
    async def run():
        app, manager, ledger, hooks, data = _setup(tmp_path)
        own = _Updates()
        app = build_app(manager, ledger, hooks, "secret-token", tmp_path / "gui", data, updates=own)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client, client.ws_connect("/ws?token=secret-token") as ws:
            try:
                await asyncio.sleep(0.1)
                reply, _ = await _ws_call(ws, "update_state", "1")
                assert reply["result"] == {"state": None} and own.looks == 0

                ready = {"kind": "ready", "said": "A newer Bridge is ready.", "sha": "abc", "titles": ["Say hello"], "at": 5.0}
                _, frames = await _ws_call(ws, "save_settings", "2", patch={"look_for_updates": True})
                frames = await _recv_until(ws, lambda seen: any(f["type"] == "update_state" for f in seen), frames)
                assert [f for f in frames if f["type"] == "update_state"] == [{"type": "update_state", "state": ready}]
                reply, _ = await _ws_call(ws, "update_state", "3")
                assert reply["result"] == {"state": ready}
                await _ws_call(ws, "save_settings", "4", patch={"monthly_spend_cap": 5, "look_for_updates": True})  # as it was
                await asyncio.sleep(0.05)
                assert own.looks == 1

                session = await manager.create(tmp_path, "fake", {})
                await session.send(session.incarnation, [{"type": "text", "text": "perm"}])
                async with asyncio.timeout(3):
                    while session.state != "waiting":
                        await asyncio.sleep(0.01)
                reply, _ = await _ws_call(ws, "install_update", "5", sha="abc")
                assert reply["result"] == {"working": 1} and own.installed == []
                reply, frames = await _ws_call(ws, "install_update", "6", sha="abc", anyway=1)
                assert reply["ok"] and reply["result"] == {}
                frames = await _recv_until(ws, lambda seen: any((f.get("state") or {}).get("kind") == "installed" for f in seen if f["type"] == "update_state"), frames)
                assert own.installed == ["abc"]  # the page restarts it: only that knows what would be lost

                _, frames = await _ws_call(ws, "save_settings", "7", patch={"look_for_updates": False})
                await asyncio.sleep(0.05)
                reply, _ = await _ws_call(ws, "update_state", "8")
                assert reply["result"]["state"]["kind"] == "installed"  # that is still so
            finally:
                await manager.stop_all()

    asyncio.run(run())


def test_a_bridge_that_cannot_look_for_itself_says_so(tmp_path):
    async def run():
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)  # without `updates`, as the development server
        async with test_utils.TestClient(test_utils.TestServer(app)) as client, client.ws_connect("/ws?token=secret-token") as ws:
            reply, _ = await _ws_call(ws, "update_state", "1")
            assert reply["result"] == {"state": None}
            reply, _ = await _ws_call(ws, "install_update", "2", sha="abc")
            assert not reply["ok"]
        await manager.stop_all()

    asyncio.run(run())


def test_the_usage_of_two_computers(tmp_path, monkeypatch):
    """This one asks the other when it has an address, and shows the sum of both (ON-044)."""
    from bridge import share
    from bridge.usage import Counter

    tower = Ledger(tmp_path / "tower" / "ledger.sqlite", PRICES)
    said = {"model": "claude-x", "input": 5, "output": 5, "dollars": 3.0, "dollars_source": "reported"}
    tower.record("s", "/home/op/x", "claude", None, said, time.time())
    tower.record("s", "/home/op/x", "codex", None, {**said, "model": "gpt-x", "dollars": 0.5, "dollars_source": "subscription"}, time.time())
    asked: list[str] = []

    async def ssh(address: str, text: str) -> str:
        asked.append(address)
        if address == "gone":
            raise share.NotReached("gone could not be reached.")
        counter = Counter(tower, tmp_path / "tower", harnesses=lambda: {"claude", "vibe"}, claude_dir=tmp_path / "nothing")
        return json.dumps(await share.answer(counter, tower, tmp_path / "tower", text))

    monkeypatch.setattr(share, "run_ssh", ssh)
    monkeypatch.setattr(share.socket, "gethostname", lambda: "tower")

    async def run():
        app, manager, ledger, _hooks, _data = _setup(tmp_path)
        ledger.record("a", str(tmp_path), "claude", None, {**said, "dollars": 1.0}, time.time())
        async with test_utils.TestClient(test_utils.TestServer(app)) as client, client.ws_connect("/ws?token=secret-token") as ws:
            alone, _ = await _ws_call(ws, "usage_summary", "1")
            assert (alone["result"]["computers"], alone["result"]["swap"]) == ([], {"kind": "off", "said": "", "at": 0.0})
            assert alone["result"]["today"] == {"dollars": 1.0, "unknown_turns": 0, "turns": 1}
            rows, _ = await _ws_call(ws, "usage", "2", since=0, group_by="harness")
            assert [(row["key"], row["turns"]) for row in rows["result"]["rows"]] == [("claude", 1)] and "quota_dollars" not in rows["result"]["rows"][0]
            assert asked == []

            _, frames = await _ws_call(ws, "save_settings", "3", patch={"other_computer": "me@tower"})
            await _recv_until(ws, lambda seen: any(f["type"] == "usage_changed" for f in seen), frames)
            assert asked == ["me@tower"]
            both = (await _ws_call(ws, "usage_summary", "4"))[0]["result"]
            assert both["today"]["dollars"] == 4.0 and both["today"]["turns"] == 3
            assert both["month_by_harness"]["claude"]["dollars"] == 4.0 and both["month_by_harness"]["claude"]["bridge_dollars"] == 1.0
            assert [(c["name"], c["today"]["dollars"]) for c in both["computers"]] == [("", 1.0), ("tower", 3.0)]
            assert both["swap"]["kind"] == "ok"
            number = both["computers"][1]["id"]

            async def turns(**more):
                rows, _ = await _ws_call(ws, "usage", "5", since=0, group_by="harness", **more)
                return {row["key"]: (row["turns"], row.get("quota_dollars")) for row in rows["result"]["rows"]}

            assert await turns() == await turns(computer="*") == {"claude": (2, None), "codex": (1, 0.5)}
            assert await turns(computer=None) == {"claude": (1, None)}
            assert await turns(computer=number) == {"claude": (1, None), "codex": (1, 0.5)}
            assert [other["name"] for other in share.others(tmp_path / "tower")] == ["tower"]  # it has this one's figures now

            # Again when the page asks. It answers at once, whatever the other computer does.
            reply, frames = await _ws_call(ws, "swap_usage", "6")
            assert reply["result"] == {}
            await _recv_until(ws, lambda seen: any(f["type"] == "usage_changed" for f in seen), frames)
            assert asked == ["me@tower"] * 2

            # Another address: the figures of the one before are not counted any more, and why there are none is said.
            _, frames = await _ws_call(ws, "save_settings", "7", patch={"other_computer": "gone"})
            await _recv_until(ws, lambda seen: any(f["type"] == "usage_changed" for f in seen), frames)
            both = (await _ws_call(ws, "usage_summary", "8"))[0]["result"]
            assert both["computers"] == [] and both["today"] == alone["result"]["today"] and both["swap"]["said"] == "gone could not be reached."
            assert await turns() == {"claude": (1, None)}

            _, frames = await _ws_call(ws, "save_settings", "9", patch={"other_computer": ""})
            await _recv_until(ws, lambda seen: any(f["type"] == "usage_changed" for f in seen), frames)
            assert (await _ws_call(ws, "usage_summary", "10"))[0]["result"]["swap"]["kind"] == "off" and asked[-1] == "gone"
        await manager.stop_all()

    asyncio.run(run())


def test_usage_is_swapped_while_a_window_is_open(tmp_path, monkeypatch):
    from bridge import share

    monkeypatch.setattr("bridge.server.SWAP_SECONDS", 0.05)
    asked: list[str] = []

    async def ssh(address: str, _text: str) -> str:
        asked.append(address)
        raise share.NotReached("no")

    monkeypatch.setattr(share, "run_ssh", ssh)

    async def run():
        (tmp_path / "app").mkdir()
        (tmp_path / "app" / "settings.json").write_text('{"other_computer": "tower"}', encoding="utf-8")
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await asyncio.sleep(0.2)
            assert asked == []
            async with client.ws_connect("/ws?token=secret-token"):
                async with asyncio.timeout(3):
                    while len(asked) < 3:
                        await asyncio.sleep(0.01)
            await asyncio.sleep(0.15)
            before = len(asked)
            await asyncio.sleep(0.25)
            assert len(asked) == before
        await manager.stop_all()

    asyncio.run(run())


def test_wrong_token_gets_403(tmp_path):
    async def run():
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            resp = await client.get("/ws?token=wrong")
            assert resp.status == 403
            resp2 = await client.post("/upload?token=wrong&session=abc")
            assert resp2.status == 403
        await manager.stop_all()

    asyncio.run(run())


def test_create_subscribe_send_and_second_client_sees_same_records_and_sessions(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws1:
                reply, _ = await _ws_call(
                    ws1, "create", "1", folder=str(repo), harness="fake", options={}
                )
                assert reply["ok"] is True
                sid = reply["result"]["session_id"]
                inc = reply["result"]["incarnation"]

                sub_reply, buf1 = await _ws_call(ws1, "subscribe", "2", session=sid, from_seq=1)
                assert sub_reply["ok"] is True

                send_reply, buf2 = await _ws_call(
                    ws1,
                    "send",
                    "3",
                    session=sid,
                    incarnation=inc,
                    blocks=[{"type": "text", "text": "ping"}],
                )
                assert send_reply["ok"] is True

                def _turn_finished_idle(fs: list[dict]) -> bool:
                    evs = [f["record"] for f in fs if f.get("type") == "event" and f.get("session") == sid]
                    return (
                        any(r["kind"] == "turn_done" for r in evs)
                        and evs[-1]["kind"] == "state"
                        and evs[-1]["data"]["state"] == "idle"
                    )

                frames1 = await _recv_until(
                    ws1,
                    _turn_finished_idle,
                    buffered=buf1 + buf2,
                )
                events1 = [f["record"] for f in frames1 if f.get("type") == "event" and f.get("session") == sid]
                seqs1 = [r["seq"] for r in events1]
                assert seqs1 == list(range(1, len(seqs1) + 1))
                assert events1[-1]["kind"] == "state"
                assert events1[-1]["data"]["state"] == "idle"

                # Second client connects later and subscribes from 1: gets identical records
                async with client.ws_connect("/ws?token=secret-token") as ws2:
                    sub2, buf_ws2 = await _ws_call(ws2, "subscribe", "s1", session=sid, from_seq=1)
                    assert sub2["ok"] is True
                    frames2 = await _recv_until(
                        ws2,
                        lambda fs: sum(1 for f in fs if f.get("type") == "event") >= len(events1),
                        buffered=buf_ws2,
                    )
                    events2 = [f["record"] for f in frames2 if f.get("type") == "event" and f.get("session") == sid]
                    assert [r["seq"] for r in events2[: len(events1)]] == seqs1
                    assert [r["kind"] for r in events2[: len(events1)]] == [r["kind"] for r in events1]

                    # Trigger a state change on ws1 and verify BOTH ws1 and ws2 receive a `sessions` frame
                    await _ws_call(
                        ws1,
                        "send",
                        "4",
                        session=sid,
                        incarnation=inc,
                        blocks=[{"type": "text", "text": "second"}],
                    )
                    f1_after = await _recv_until(
                        ws1,
                        lambda fs: any(f.get("type") == "sessions" for f in fs),
                    )
                    f2_after = await _recv_until(
                        ws2,
                        lambda fs: any(f.get("type") == "sessions" for f in fs),
                    )
                    assert any(f.get("type") == "sessions" for f in f1_after)
                    assert any(f.get("type") == "sessions" for f in f2_after)
        await manager.stop_all()

    asyncio.run(run())


def test_stale_input_hash_answer_returns_refusal(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, _data = _setup(tmp_path, app_rules=False)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                reply, _ = await _ws_call(
                    ws, "create", "1", folder=str(repo), harness="fake", options={}
                )
                sid = reply["result"]["session_id"]
                inc = reply["result"]["incarnation"]
                await _ws_call(ws, "subscribe", "2", session=sid, from_seq=1)
                await _ws_call(
                    ws,
                    "send",
                    "3",
                    session=sid,
                    incarnation=inc,
                    blocks=[{"type": "text", "text": "perm"}],
                )
                frames = await _recv_until(
                    ws,
                    lambda fs: any(
                        f.get("type") == "event" and f["record"]["kind"] == "request_opened"
                        for f in fs
                    ),
                )
                req_rec = [
                    f["record"]
                    for f in frames
                    if f.get("type") == "event" and f["record"]["kind"] == "request_opened"
                ][0]
                ans_reply, _ = await _ws_call(
                    ws,
                    "answer",
                    "4",
                    session=sid,
                    incarnation=inc,
                    request_id=req_rec["data"]["request_id"],
                    input_hash="bad-hash",
                    answer={"allow": True, "note": None},
                )
                assert ans_reply["ok"] is False
                assert "no longer open" in ans_reply["error"]
        await manager.stop_all()

    asyncio.run(run())


def test_a_message_card_is_answered_by_its_id_and_hash(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                reply, _ = await _ws_call(ws, "create", "1", folder=str(repo), harness="fake", options={})
                sid, inc = reply["result"]["session_id"], reply["result"]["incarnation"]
                await _ws_call(ws, "send", "2", session=sid, incarnation=inc, blocks=[{"type": "text", "text": "msgq"}])
                session = manager.get(sid)
                for _ in range(200):
                    if session.state == "waiting" and session.turn_id is None:
                        break
                    await asyncio.sleep(0.01)
                (card,) = session.cards()
                wanted = {"session": sid, "incarnation": inc, "card": card["id"], "hash": card["hash"]}
                reply, _ = await _ws_call(ws, "answer_card", "3", **wanted, answer="Yes")
                assert reply["ok"] is False and reply["error"] != "Internal error"
                reply, _ = await _ws_call(ws, "answer_card", "4", **wanted, answer={"kind": "answers", "answers": {"q1": ["Yes"]}})
                assert reply["ok"] is True and reply["result"] == {"outcome": "answered"}
        await manager.stop_all()

    asyncio.run(run())


def test_upload_traversal_name_is_sanitized_inside_attachments(tmp_path):
    async def run():
        app, manager, _ledger, _hooks, data_dir = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            form = aiohttp.FormData()
            form.add_field("file", b"hello bytes", filename=r"..\..\evil.exe")
            resp = await client.post("/upload?token=secret-token&session=sess123", data=form)
            assert resp.status == 200
            body = await resp.json()
            saved = Path(body["path"]).resolve()
            expected_dir = (data_dir / "attachments" / "sess123").resolve()
            assert saved.is_relative_to(expected_dir)
            assert saved.parent == expected_dir
            assert ".." not in saved.name
            assert saved.name.endswith("evil.exe")
            assert saved.read_bytes() == b"hello bytes"
        await manager.stop_all()

    asyncio.run(run())


def test_unknown_op_returns_error_and_keeps_socket_open(tmp_path):
    async def run():
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                bad_reply, _ = await _ws_call(ws, "no_such_op", "1")
                assert bad_reply["ok"] is False
                assert bad_reply["error"]

                # Socket must stay open and serve subsequent requests
                h_reply, _ = await _ws_call(ws, "harnesses", "2")
                assert h_reply["ok"] is True
                assert "hidden_commands" in h_reply["result"]
                assert "fake" in h_reply["result"]["harnesses"]
        await manager.stop_all()

    asyncio.run(run())


def test_settings_and_open_file_ws_ops(tmp_path, monkeypatch):
    async def run():
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        sample = tmp_path / "notes.txt"
        sample.write_text("hello", encoding="utf-8")

        launched: list[tuple[str, dict]] = []

        def fake_open_file_uri(uri: str, cfg: dict):
            launched.append((uri, cfg))
            return {"opener": "notepad", "path": str(sample.resolve())}

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                # get_settings returns defaults
                r1, _ = await _ws_call(ws, "get_settings", "1")
                assert r1["ok"] is True
                assert r1["result"]["settings"]["show_statusline"] is True
                assert r1["result"]["settings"]["file_openers"]["default"] == "vscode"

                # save_settings persists partial patch
                r2, _ = await _ws_call(
                    ws,
                    "save_settings",
                    "2",
                    patch={"show_statusline": False, "monthly_spend_cap": 1200},
                )
                assert r2["ok"] is True
                assert r2["result"]["settings"]["show_statusline"] is False
                assert r2["result"]["settings"]["monthly_spend_cap"] == 1200.0

                # invalid save_settings is refused
                r3, _ = await _ws_call(
                    ws,
                    "save_settings",
                    "3",
                    patch={"monthly_spend_cap": -5},
                )
                assert r3["ok"] is False

                # open_file refuses UNC / missing paths cleanly via real opener
                r4, _ = await _ws_call(ws, "open_file", "4", uri="file://server/share/a.txt")
                assert r4["ok"] is False
                assert "UNC" in r4["error"]

                # open_file delegates to open_file_uri with current file_openers settings
                import bridge.server as server_mod

                monkeypatch.setattr(server_mod, "open_file_uri", fake_open_file_uri)
                uri = sample.resolve().as_uri()
                r5, _ = await _ws_call(ws, "open_file", "5", uri=uri)
                assert r5["ok"] is True
                assert r5["result"] == {"opener": "notepad", "path": str(sample.resolve())}
                assert launched and launched[0][0] == uri
                assert launched[0][1]["by_extension"][".txt"] == "notepad"
        await manager.stop_all()

    asyncio.run(run())


def test_rename_and_usage_summary_ws_ops(tmp_path):
    async def run():
        app, manager, ledger, _hooks, _data = _setup(tmp_path)
        repo = tmp_path / "repo"
        repo.mkdir()

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                # Set monthly spend cap in settings
                r_cap, _ = await _ws_call(ws, "save_settings", "0", patch={"monthly_spend_cap": 1600})
                assert r_cap["ok"] is True

                # Create session and run one turn so ledger records spend
                r_create, _ = await _ws_call(
                    ws, "create", "1", folder=str(repo), harness="fake", options={"effort": "high"}
                )
                assert r_create["ok"] is True
                sid = r_create["result"]["session_id"]
                inc = r_create["result"]["incarnation"]

                r_send, _ = await _ws_call(
                    ws,
                    "send",
                    "2",
                    session=sid,
                    incarnation=inc,
                    blocks=[{"type": "text", "text": "hello"}],
                )
                assert r_send["ok"] is True

                # Wait briefly for fake turn usage to land in ledger
                for _ in range(50):
                    if ledger.session_totals(sid)["turns"] >= 1:
                        break
                    await asyncio.sleep(0.02)

                # Rename session
                r_ren, _ = await _ws_call(ws, "rename", "3", session=sid, title="Sprint Cleanup")
                assert r_ren["ok"] is True
                assert r_ren["result"] == {"title": "Sprint Cleanup"}

                # Blank rename refused
                r_bad, _ = await _ws_call(ws, "rename", "4", session=sid, title="   ")
                assert r_bad["ok"] is False

                # List reflects renamed title + effort + session_dollars
                r_list, _ = await _ws_call(ws, "list", "5")
                assert r_list["ok"] is True
                sess_item = [s for s in r_list["result"]["sessions"] if s["session_id"] == sid][0]
                assert sess_item["title"] == "Sprint Cleanup"
                assert sess_item["effort"] == "high"
                assert sess_item["session_dollars"] == pytest.approx(0.0005)
                assert sess_item["session_unknown_turns"] == 0

                # usage_summary returns today + month + monthly_spend_cap
                r_sum, _ = await _ws_call(ws, "usage_summary", "6")
                assert r_sum["ok"] is True
                res = r_sum["result"]
                assert res["monthly_spend_cap"] == 1600.0
                assert res["today"]["turns"] >= 1
                assert res["today"]["dollars"] == pytest.approx(0.0005)
                assert res["month"]["turns"] >= 1
                assert res["month"]["dollars"] == pytest.approx(0.0005)
        await manager.stop_all()

    asyncio.run(run())


def test_ws_delete_session_removes_session_and_keeps_ledger(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, ledger, _hooks, data_dir = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_create, _ = await _ws_call(
                    ws, "create", "1", folder=str(repo), harness="fake", options={}
                )
                assert r_create["ok"] is True
                sid = r_create["result"]["session_id"]
                inc = r_create["result"]["incarnation"]

                r_sub, _ = await _ws_call(ws, "subscribe", "2", session=sid, from_seq=1)
                assert r_sub["ok"] is True

                r_send, _ = await _ws_call(
                    ws,
                    "send",
                    "3",
                    session=sid,
                    incarnation=inc,
                    blocks=[{"type": "text", "text": "hello"}],
                )
                assert r_send["ok"] is True

                for _ in range(50):
                    if ledger.session_totals(sid)["turns"] >= 1:
                        break
                    await asyncio.sleep(0.02)

                att_dir = data_dir / "attachments" / sid
                att_dir.mkdir(parents=True)
                (att_dir / "file.txt").write_text("hi", encoding="utf-8")

                r_del, _ = await _ws_call(ws, "delete_session", "4", session=sid)
                assert r_del["ok"] is True
                assert r_del["result"] == {"deleted": True}

                r_list, _ = await _ws_call(ws, "list", "5")
                assert r_list["ok"] is True
                assert r_list["result"]["sessions"] == []
                assert not (data_dir / "sessions" / sid).exists()
                assert not att_dir.exists()

                # Usage summary retains ledger rows
                r_sum, _ = await _ws_call(ws, "usage_summary", "6")
                assert r_sum["ok"] is True
                assert r_sum["result"]["today"]["turns"] >= 1
                assert r_sum["result"]["today"]["dollars"] == pytest.approx(0.0005)

                # Deleting unknown session fails cleanly
                r_missing, _ = await _ws_call(ws, "delete_session", "7", session="missing")
                assert r_missing["ok"] is False
        await manager.stop_all()

    asyncio.run(run())


def test_ws_usage_summary_splits_claude_external_dedup_and_agy(tmp_path):
    from datetime import datetime, timezone
    import json

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        gui_dir = tmp_path / "gui"
        gui_dir.mkdir(parents=True)
        (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")
        claude_dir = tmp_path / "claude_home"

        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        now_ts = now_utc.timestamp()

        # External Claude transcript ($4.00 from opus-5-5 1M input) + Bridge duplicate ($20.00, must be excluded)
        proj_dir = claude_dir / "projects" / "proj-a"
        proj_dir.mkdir(parents=True)
        (proj_dir / "ext-term-1.jsonl").write_text(
            json.dumps(
                {
                    "type": "assistant",
                    "sessionId": "ext-term-1",
                    "timestamp": now_iso,
                    "requestId": "r-ext",
                    "message": {
                        "id": "m-ext",
                        "model": "claude-opus-5-5",
                        "usage": {"input_tokens": 1_000_000, "output_tokens": 0},
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )
        (proj_dir / "bridge-claude-uuid.jsonl").write_text(
            json.dumps(
                {
                    "type": "assistant",
                    "sessionId": "bridge-claude-uuid",
                    "timestamp": now_iso,
                    "requestId": "r-dup",
                    "message": {
                        "id": "m-dup",
                        "model": "claude-opus-5-5",
                        "usage": {"input_tokens": 5_000_000, "output_tokens": 0},
                    },
                }
            )
            + "\n",
            encoding="utf-8",
        )

        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        # Bridge Claude turn ($1.25 reported, matching bridge-claude-uuid)
        ledger.record(
            "s-claude-1",
            str(repo),
            "claude",
            "high",
            {"model": "claude-opus-5-5", "input": 1000, "output": 200, "dollars": 1.25, "dollars_source": "reported"},
            now_ts,
            harness_session_id="bridge-claude-uuid",
        )
        # Bridge agy turn (known estimated + unknown model)
        ledger.record(
            "s-agy-1",
            str(repo),
            "agy",
            "low",
            {"model": "gemini-4-neon", "input": 1_000_000, "output": 0, "dollars": None, "dollars_source": "unknown"},
            now_ts,
        )
        ledger.record(
            "s-agy-1",
            str(repo),
            "agy",
            "low",
            {"model": "mystery-agy", "input": 1000, "output": 100, "dollars": None, "dollars_source": "unknown"},
            now_ts,
        )

        manager = make_manager(data_dir, {"fake": FakeAdapter()}, ledger, hooks)
        app = build_app(
            manager, ledger, hooks, "secret-token", gui_dir, data_dir, claude_dir=claude_dir
        )

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_sum, _ = await _ws_call(ws, "usage_summary", "1")
                assert r_sum["ok"] is True
                res = r_sum["result"]
                by_h = res["month_by_harness"]
                # Claude combines Bridge ($1.25) + external ($4.00) = $5.25 (NOT $25.25!)
                assert by_h["claude"]["dollars"] == pytest.approx(5.25)
                assert by_h["claude"]["bridge_dollars"] == pytest.approx(1.25)
                assert by_h["claude"]["external_dollars"] == pytest.approx(4.00)
                assert by_h["claude"]["unknown_turns"] == 0
                # agy shows estimated $3.00 + 1 unknown turn
                assert by_h["agy"]["dollars"] == pytest.approx(3.00)
                assert by_h["agy"]["unknown_turns"] == 1
                assert by_h["agy"]["turns"] == 2
        await manager.stop_all()

    asyncio.run(run())


def test_ws_broadcasts_ephemeral_activity_and_clears_on_turn_done(tmp_path):
    """ON-010: ephemeral activity frames broadcast over WS without bloating events.jsonl."""
    from bridge.adapter import Capabilities
    from bridge.adapters.claude import ClaudeAdapterSession
    from bridge.adapters.claude_map import MapState
    from bridge.events import Event

    class _StreamClient:
        def __init__(self) -> None:
            self._q: asyncio.Queue = asyncio.Queue()
            self._query = self

        def push(self, msg) -> None:
            self._q.put_nowait(msg)

        async def receive_messages(self):
            while True:
                item = await self._q.get()
                if item is None:
                    return
                yield item

        async def query(self, prompt, session_id: str = "default") -> None:
            return None

        async def interrupt(self) -> None:
            return None

        async def get_context_usage(self):
            return {"totalTokens": 100, "maxTokens": 400000, "model": "claude-opus-5-5"}

        async def get_server_info(self):
            return {"models": [], "commands": []}

        async def disconnect(self) -> None:
            self._q.put_nowait(None)

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        gui_dir = tmp_path / "gui"
        gui_dir.mkdir(parents=True)
        (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")

        stream_client = _StreamClient()

        class _LiveClaudeStub:
            name = "claude"

            def capabilities(self) -> Capabilities:
                return Capabilities(images=True, deny_note=True, app_rules=False)

            async def list_sessions(self, folder: Path):
                return []

            async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit):
                sess = ClaudeAdapterSession(
                    client=stream_client,  # type: ignore[arg-type]
                    harness_session_id=resume_id or "sid-act",
                    emit=emit,
                    state=MapState(session_id=resume_id or "sid-act"),
                )
                await sess._emit_locked(Event("options", {"options": []}))
                await sess._emit_locked(Event("commands", {"commands": []}))
                sess._start_reader()
                return sess

        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        manager = make_manager(data_dir, {"claude": _LiveClaudeStub()}, ledger, hooks)  # type: ignore[dict-item]
        app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir)

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_create, _ = await _ws_call(
                    ws, "create", "1", folder=str(repo), harness="claude", options={}
                )
                sid = r_create["result"]["session_id"]
                inc = r_create["result"]["incarnation"]
                await _ws_call(ws, "subscribe", "2", session=sid, from_seq=1)
                await _ws_call(
                    ws,
                    "send",
                    "3",
                    session=sid,
                    incarnation=inc,
                    blocks=[{"type": "text", "text": "run tests"}],
                )

                stream_client.push(
                    {
                        "type": "tool_progress",
                        "tool_use_id": "tu-bash",
                        "tool_name": "Bash",
                        "elapsed_time_seconds": 18.0,
                    }
                )
                frames = await _recv_until(
                    ws,
                    lambda fs: any(
                        f.get("type") == "activity"
                        and f.get("session") == sid
                        and isinstance(f.get("activity"), dict)
                        and f["activity"].get("kind") == "tool_progress"
                        for f in fs
                    ),
                )
                act_frame = next(
                    f for f in frames if f.get("type") == "activity" and isinstance(f.get("activity"), dict)
                )
                assert act_frame["activity"]["tool_name"] == "Bash"
                assert act_frame["activity"]["elapsed_seconds"] == 18.0

                stream_client.push(
                    {
                        "type": "result",
                        "subtype": "success",
                        "is_error": False,
                        "session_id": "sid-act",
                        "model_usage_since_last_result": {},
                        "total_cost_usd": 0.0,
                    }
                )
                frames_after = await _recv_until(
                    ws,
                    lambda fs: any(
                        f.get("type") == "activity" and f.get("session") == sid and f.get("activity") is None
                        for f in fs
                    ),
                )
                assert any(
                    f.get("type") == "activity" and f.get("activity") is None for f in frames_after
                )
                # Ensure events.jsonl never stored activity frames
                sess_obj = manager.get(sid)
                assert all(r["kind"] != "activity" for r in sess_obj.log.read())
        await manager.stop_all()

    asyncio.run(run())


def test_backlog_ws_ops_enrichment_broadcast_and_open_md(tmp_path, monkeypatch):
    import bridge.server as server_mod

    opened_calls: list[tuple[str, dict]] = []

    def _fake_open_file_uri(uri: str, openers_cfg: dict) -> dict[str, str]:
        opened_calls.append((uri, openers_cfg))
        return {"opener": "vscode", "path": uri}

    monkeypatch.setattr(server_mod, "open_file_uri", _fake_open_file_uri)

    async def run():
        repo = tmp_path / "demoapp"
        repo.mkdir()
        app, manager, _ledger, _hooks, data_dir = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws1:
                async with client.ws_connect("/ws?token=secret-token") as ws2:
                    # 1. Create a brain dump and verify ws2 receives backlog_changed
                    r_create, _ = await _ws_call(
                        ws1,
                        "backlog_create",
                        "b1",
                        title="DemoApp DVR overhaul",
                        body="- Fix scrubber\n- Add keyboard seek",
                        kind="brain_dump",
                        folder=str(repo),
                    )
                    assert r_create["ok"] is True
                    dump_id = r_create["result"]["item"]["id"]
                    assert r_create["result"]["item"]["kind"] == "brain_dump"

                    ws2_frames = await _recv_until(
                        ws2,
                        lambda fs: any(f.get("type") == "backlog_changed" for f in fs),
                    )
                    assert any(f.get("type") == "backlog_changed" for f in ws2_frames)

                    # 2. Extract two tasks from the brain dump
                    r_ext, _ = await _ws_call(
                        ws1,
                        "backlog_extract_tasks",
                        "b2",
                        parent_id=dump_id,
                        tasks=[
                            {"title": "Fix scrubber", "body": "Details"},
                            {"title": "Add keyboard seek"},
                        ],
                    )
                    assert r_ext["ok"] is True
                    t1_id = r_ext["result"]["items"][0]["id"]
                    t2_id = r_ext["result"]["items"][1]["id"]
                    assert r_ext["result"]["parent"]["children_count"] == 2

                    # 3. Reorder t2 before t1
                    r_reord, _ = await _ws_call(
                        ws1, "backlog_reorder", "b3", item_id=t2_id, before_id=t1_id
                    )
                    assert r_reord["ok"] is True

                    # 4. List & counts
                    r_list, _ = await _ws_call(ws1, "backlog_list", "b4", folder=str(repo))
                    assert r_list["ok"] is True
                    assert r_list["result"]["counts"] == {"open_tasks": 2, "total": 3}
                    listed_ids = [i["id"] for i in r_list["result"]["items"]]
                    assert listed_ids.index(t2_id) < listed_ids.index(t1_id)

                    # 5. Update + detail fetch
                    r_upd, _ = await _ws_call(
                        ws1, "backlog_update", "b5", item_id=t1_id, patch={"priority": "high"}
                    )
                    assert r_upd["ok"] is True
                    assert r_upd["result"]["item"]["priority"] == "high"

                    r_get, _ = await _ws_call(ws1, "backlog_get", "b6", item_id=dump_id)
                    assert r_get["ok"] is True
                    assert len(r_get["result"]["children"]) == 2
                    assert r_get["result"]["parent"] is None

                    # 6. Create a live session, link it to t1, verify enrichment + auto in_progress
                    r_sess, _ = await _ws_call(
                        ws1, "create", "s1", folder=str(repo), harness="fake", options={}
                    )
                    assert r_sess["ok"] is True
                    sid = r_sess["result"]["session_id"]

                    r_link, _ = await _ws_call(
                        ws1,
                        "backlog_link_session",
                        "b7",
                        item_id=t1_id,
                        session_id=sid,
                        role="work",
                        mark_in_progress=True,
                        defaults={"default_harness": "fake"},
                    )
                    assert r_link["ok"] is True
                    linked_item = r_link["result"]["item"]
                    assert linked_item["status"] == "in_progress"
                    assert linked_item["default_harness"] == "fake"
                    assert len(linked_item["sessions"]) == 1
                    assert linked_item["sessions"][0]["exists"] is True
                    assert linked_item["sessions"][0]["harness"] == "fake"
                    assert linked_item["sessions"][0]["state"] == "idle"

                    # Delete session -> linked session gracefully degrades to exists=False
                    r_del_sess, _ = await _ws_call(ws1, "delete_session", "s2", session=sid)
                    assert r_del_sess["ok"] is True
                    r_get_t1, _ = await _ws_call(ws1, "backlog_get", "b8", item_id=t1_id)
                    assert r_get_t1["ok"] is True
                    assert r_get_t1["result"]["item"]["sessions"][0]["exists"] is False

                    # 7. Export markdown (item & folder) and open snapshot
                    r_exp_item, _ = await _ws_call(ws1, "backlog_export_md", "b9", item_id=dump_id)
                    assert r_exp_item["ok"] is True
                    assert r_exp_item["result"]["filename"].endswith(".md")
                    assert "DemoApp DVR overhaul" in r_exp_item["result"]["markdown"]

                    r_exp_proj, _ = await _ws_call(
                        ws1, "backlog_export_md", "b10", folder=str(repo)
                    )
                    assert r_exp_proj["ok"] is True
                    assert r_exp_proj["result"]["filename"] == "demoapp-backlog.md"

                    r_open, _ = await _ws_call(ws1, "backlog_open_md", "b11", item_id=dump_id)
                    assert r_open["ok"] is True
                    assert r_open["result"]["opener"] == "vscode"
                    assert len(opened_calls) == 1
                    assert (data_dir / "backlog_exports").is_dir()

                    # A note's snapshot goes with it, or the note stays: nothing of it is left behind unsaid (ON-049)
                    r_note, _ = await _ws_call(ws1, "backlog_create", "b11a", title="Bank", kind="note", body="a secret")
                    note_id = r_note["result"]["item"]["id"]
                    await _ws_call(ws1, "backlog_open_md", "b11b", item_id=note_id)
                    assert [p.name for p in (data_dir / "backlog_exports").glob(f"{note_id}-*")] == [f"{note_id}-bank.md"]
                    with pytest.MonkeyPatch.context() as held:
                        held.setattr(Path, "unlink", lambda *_a, **_k: (_ for _ in ()).throw(PermissionError("in use")))
                        r_held, _ = await _ws_call(ws1, "backlog_delete", "b11c", item_id=note_id)
                    assert r_held["ok"] is False and "bank.md" in r_held["error"]
                    r_gone, _ = await _ws_call(ws1, "backlog_delete", "b11d", item_id=note_id)
                    assert r_gone["ok"] is True
                    assert list((data_dir / "backlog_exports").glob(f"{note_id}-*")) == []

                    # 8. Validation error surfaces as clean WS refusal
                    r_bad, _ = await _ws_call(
                        ws1, "backlog_create", "b12", title="Bad", kind="invalid"
                    )
                    assert r_bad["ok"] is False
                    assert "Invalid kind" in r_bad["error"]

                    # 9. Delete item
                    r_del, _ = await _ws_call(ws1, "backlog_delete", "b13", item_id=t2_id)
                    assert r_del["ok"] is True
                    assert r_del["result"]["deleted"] is True
        await manager.stop_all()

    asyncio.run(run())


def test_backlog_launch_link_session_end_to_end_with_fake_adapter(tmp_path):
    """ON-014 Task 6: launch task + Promptify brain dump via FakeAdapter and verify live linking."""

    async def run():
        repo_a = tmp_path / "demoapp"
        repo_a.mkdir()
        repo_b = tmp_path / "bridge"
        repo_b.mkdir()
        app, manager, _ledger, _hooks, _data_dir = _setup(tmp_path)

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                # 1. Create a task in backlog, a ready task, and an unassigned brain dump
                r_t1, _ = await _ws_call(
                    ws,
                    "backlog_create",
                    "c1",
                    title="Fix DVR seek bar",
                    body="Check live edge scrubbing.",
                    kind="task",
                    status="backlog",
                    folder=str(repo_a),
                )
                assert r_t1["ok"] is True
                t1_id = r_t1["result"]["item"]["id"]

                r_t2, _ = await _ws_call(
                    ws,
                    "backlog_create",
                    "c2",
                    title="Cross-folder ready task",
                    body="Move to bridge when launched.",
                    kind="task",
                    status="ready",
                    folder=str(repo_a),
                )
                assert r_t2["ok"] is True
                t2_id = r_t2["result"]["item"]["id"]

                r_dump, _ = await _ws_call(
                    ws,
                    "backlog_create",
                    "c3",
                    title="Multi-day architecture dump",
                    body="- Explore caching\n- Profile startup",
                    kind="brain_dump",
                    status="backlog",
                    folder=None,
                )
                assert r_dump["ok"] is True
                dump_id = r_dump["result"]["item"]["id"]

                # 2. Launch task 1: create FakeAdapter session -> subscribe -> send prompt -> link
                r_sess, _ = await _ws_call(
                    ws, "create", "s1", folder=str(repo_a), harness="fake", options={"effort": "high"}
                )
                assert r_sess["ok"] is True
                sid1 = r_sess["result"]["session_id"]
                inc1 = r_sess["result"]["incarnation"]
                await _ws_call(ws, "subscribe", "sub1", session=sid1, from_seq=1)
                r_send, _ = await _ws_call(
                    ws,
                    "send",
                    "send1",
                    session=sid1,
                    incarnation=inc1,
                    blocks=[{"type": "text", "text": "# Fix DVR seek bar\n\nCheck live edge scrubbing."}],
                )
                assert r_send["ok"] is True
                await _recv_until(
                    ws,
                    lambda fs: any(
                        f.get("type") == "event"
                        and f.get("session") == sid1
                        and f.get("record", {}).get("kind") == "turn_done"
                        for f in fs
                    ),
                )

                r_link1, _ = await _ws_call(
                    ws,
                    "backlog_link_session",
                    "l1",
                    item_id=t1_id,
                    session_id=sid1,
                    role="work",
                    mark_in_progress=True,
                    defaults={
                        "default_harness": "fake",
                        "default_model": "fake-1",
                        "default_effort": "high",
                        "default_mode": "default",
                        "default_blueprint_id": None,
                    },
                )
                assert r_link1["ok"] is True
                linked1 = r_link1["result"]["item"]
                assert linked1["status"] == "in_progress"
                assert linked1["default_harness"] == "fake"
                assert linked1["default_model"] == "fake-1"
                assert linked1["default_effort"] == "high"
                assert linked1["default_mode"] == "default"

                # 3. Launch ready task 2 into repo_b with folder move/link
                r_sess2, _ = await _ws_call(
                    ws, "create", "s2", folder=str(repo_b), harness="fake", options={}
                )
                assert r_sess2["ok"] is True
                sid2 = r_sess2["result"]["session_id"]
                r_link2, _ = await _ws_call(
                    ws,
                    "backlog_link_session",
                    "l2",
                    item_id=t2_id,
                    session_id=sid2,
                    role="work",
                    mark_in_progress=True,
                    folder=str(repo_b),
                    defaults={"default_harness": "fake"},
                )
                assert r_link2["ok"] is True
                assert r_link2["result"]["item"]["status"] == "in_progress"
                assert r_link2["result"]["item"]["folder"] == str(repo_b)

                # 4. 1-click Promptify flow on brain dump via launch_blueprint + send + link
                r_pf, _ = await _ws_call(
                    ws,
                    "launch_blueprint",
                    "s3",
                    blueprint_id="builtin:promptify",
                    folder=str(repo_b),
                    harness="fake",
                    options={},
                    auto_send=False,
                )
                assert r_pf["ok"] is True
                sid_pf = r_pf["result"]["session_id"]
                inc_pf = r_pf["result"]["incarnation"]
                await _ws_call(ws, "subscribe", "sub3", session=sid_pf, from_seq=1)
                r_pf_send, _ = await _ws_call(
                    ws,
                    "send",
                    "send3",
                    session=sid_pf,
                    incarnation=inc_pf,
                    blocks=[
                        {
                            "type": "text",
                            "text": "# Multi-day architecture dump\n\n- Explore caching\n- Profile startup",
                        }
                    ],
                )
                assert r_pf_send["ok"] is True
                await _recv_until(
                    ws,
                    lambda fs: any(
                        f.get("type") == "event"
                        and f.get("session") == sid_pf
                        and f.get("record", {}).get("kind") == "turn_done"
                        for f in fs
                    ),
                )

                r_link_pf, _ = await _ws_call(
                    ws,
                    "backlog_link_session",
                    "l3",
                    item_id=dump_id,
                    session_id=sid_pf,
                    role="promptify",
                    mark_in_progress=False,
                    folder=str(repo_b),
                )
                assert r_link_pf["ok"] is True
                assert r_link_pf["result"]["item"]["status"] == "backlog"
                assert r_link_pf["result"]["item"]["folder"] == str(repo_b)

                # 5. Verify backlog_list surfaces live session state for all linked items
                r_list, _ = await _ws_call(ws, "backlog_list", "list1")
                assert r_list["ok"] is True
                by_id = {it["id"]: it for it in r_list["result"]["items"]}
                assert by_id[t1_id]["status"] == "in_progress"
                assert by_id[t1_id]["sessions"][0]["exists"] is True
                assert by_id[t1_id]["sessions"][0]["session_id"] == sid1
                assert by_id[t1_id]["sessions"][0]["role"] == "work"
                assert by_id[t1_id]["sessions"][0]["state"] == "idle"
                assert by_id[t1_id]["sessions"][0]["harness"] == "fake"

                assert by_id[dump_id]["sessions"][0]["exists"] is True
                assert by_id[dump_id]["sessions"][0]["session_id"] == sid_pf
                assert by_id[dump_id]["sessions"][0]["role"] == "promptify"
                assert by_id[dump_id]["sessions"][0]["state"] == "idle"

                # Stopping session 1 immediately updates live enriched state in backlog_list
                r_stop, _ = await _ws_call(ws, "stop", "stop1", session=sid1)
                assert r_stop["ok"] is True
                r_list2, _ = await _ws_call(ws, "backlog_list", "list2")
                by_id2 = {it["id"]: it for it in r_list2["result"]["items"]}
                assert by_id2[t1_id]["sessions"][0]["exists"] is True
                assert by_id2[t1_id]["sessions"][0]["state"] == "stopped"
        await manager.stop_all()

    asyncio.run(run())


SUMMARY_KEYS_TODAY = {
    "session_id", "folder", "harness", "title", "state", "incarnation", "needs_you",
    "unseen_done", "model", "effort", "git_branch", "session_dollars",
    "session_unknown_turns", "parent_session_id", "blueprint", "approval", "app_rules",
    "deny_note", "created_at", "last_active_at", "relation", "helper", "background", "worker", "held_reports", "work_out", "at_work",
}
USAGE_ROW_KEYS_TODAY = {
    "key", "input", "output", "cache_read", "cache_write", "thinking",
    "dollars", "unknown_turns", "turns",
}


def _opencode_gui(tmp_path: Path) -> Path:
    gui_dir = tmp_path / "gui"
    gui_dir.mkdir(parents=True, exist_ok=True)
    (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    return gui_dir


def test_replies_identical_without_opencode(tmp_path):
    import json
    import time
    from datetime import datetime

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        gui_dir = _opencode_gui(tmp_path)
        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        now = time.time()
        ledger.record(
            "s-claude", str(repo), "claude", "high",
            {"model": "claude-opus-5-5", "input": 10, "output": 5, "dollars": 1.25,
             "dollars_source": "reported"},
            now,
        )
        ledger.record(
            "s-agy", str(repo), "agy", "low",
            {"model": "gemini-4-neon", "input": 1_000_000, "output": 0, "dollars": None,
             "dollars_source": "unknown"},
            now,
        )
        adapters = {"claude": FakeAdapter(name="claude"), "agy": FakeAdapter(name="agy")}
        manager = make_manager(data_dir, adapters, ledger, hooks)
        sess = await manager.create(repo, "claude", {})
        ledger.record(
            sess.session_id, str(repo), "claude", "high",
            {"model": "claude-opus-5-5", "input": 1, "output": 1, "dollars": 0.5,
             "dollars_source": "reported"},
            now,
        )
        app = build_app(
            manager, ledger, hooks, "secret-token", gui_dir, data_dir,
            claude_dir=tmp_path / "claude_home",
        )
        replies = []
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_h, _ = await _ws_call(ws, "harnesses", "1")
                r_l, _ = await _ws_call(ws, "list", "2")
                r_u, _ = await _ws_call(ws, "usage", "3", since=0.0, group_by="harness")
                r_s, _ = await _ws_call(ws, "usage_summary", "4")
                replies = [r_h, r_l, r_u, r_s]
                for r in replies:
                    assert r["ok"] is True
                assert set(r_h["result"]["harnesses"]) == {"claude", "agy"}
                assert r_h["result"]["unavailable"] == {}
                assert r_l["result"]["sessions"]
                for item in r_l["result"]["sessions"]:
                    assert set(item) == SUMMARY_KEYS_TODAY
                rows = {row["key"]: row for row in r_u["result"]["rows"]}
                assert set(rows) == {"claude", "agy"}
                for row in rows.values():
                    assert set(row) == USAGE_ROW_KEYS_TODAY
                assert rows["claude"]["dollars"] == pytest.approx(1.75)
                assert rows["agy"]["dollars"] == pytest.approx(3.0)
                summary = r_s["result"]
                for part in ("today", "month"):
                    assert set(summary[part]) == {"dollars", "unknown_turns", "turns"}
                    assert summary[part]["dollars"] == pytest.approx(4.75)
                assert set(summary["month_by_harness"]) == {"claude", "agy"}

                # Whole replies equal today's code path (default with_quota=False ledger calls).
                fake_caps = {"images": True, "deny_note": True, "app_rules": True}
                assert r_h["result"] == {
                    "harnesses": {
                        name: {
                            "about": as_page(about(name)), "ready": {"state": "ready", "says": None},
                            "capabilities": fake_caps, "options": manager.cached_options(name), "works": False,
                        }
                        for name in ("claude", "agy")
                    },
                    "absent": {},
                    "unavailable": {},
                    "hidden_commands": {"claude": [], "agy": []},
                    "default_harness": "claude",
                }
                assert r_l["result"] == {
                    "sessions": [
                        {
                            "session_id": sess.session_id,
                            "folder": str(repo),
                            "harness": "claude",
                            "title": sess.title,
                            "state": sess.state,
                            "incarnation": sess.incarnation,
                            "needs_you": False,
                            "unseen_done": sess.unseen_done,
                            "model": sess.options.get("model", ""),
                            "effort": sess.options.get("effort", ""),
                            "git_branch": manager._git_cache.peek(repo),
                            "session_dollars": 0.5,
                            "session_unknown_turns": 0,
                            "parent_session_id": None,
                            "blueprint": None,
                            "approval": sess.approval,
                            "app_rules": True,
                            "deny_note": True,
                            "created_at": sess.created_at,
                            "last_active_at": sess.last_active_at,
                            "relation": None,
                            "helper": None,
                            "background": "",
                            "worker": None,
                            "held_reports": [],
                            "work_out": False,
                            "at_work": False,
                        }
                    ]
                }
                assert r_u["result"] == {"rows": ledger.totals(0.0, "harness")}
                assert r_u["result"]["rows"] == [
                    {"key": "agy", "input": 1_000_000, "output": 0, "cache_read": 0,
                     "cache_write": 0, "thinking": 0, "dollars": rows["agy"]["dollars"],
                     "unknown_turns": 0, "turns": 1},
                    {"key": "claude", "input": 11, "output": 6, "cache_read": 0,
                     "cache_write": 0, "thinking": 0, "dollars": 1.75,
                     "unknown_turns": 0, "turns": 2},
                ]
                today_ts = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
                month_ts = datetime.now().replace(
                    day=1, hour=0, minute=0, second=0, microsecond=0
                ).timestamp()
                assert summary == {
                    "today": ledger.range_totals(today_ts),
                    "month": ledger.range_totals(month_ts),
                    "month_by_harness": {
                        "claude": {
                            "dollars": 1.75,
                            "unknown_turns": 0,
                            "turns": 2,
                            "bridge_dollars": 1.75,
                            "bridge_turns": 2,
                            "external_dollars": None,
                            "external_unknown_turns": 0,
                            "external_turns": 0,
                        },
                        "agy": ledger.range_totals(month_ts, harness="agy"),
                    },
                    "monthly_spend_cap": None,
                    "computers": [],
                    "swap": {"kind": "off", "said": "", "at": 0.0},
                }
                assert summary["today"] == {"dollars": 4.75, "unknown_turns": 0, "turns": 3}
        for r in replies:
            assert "opencode" not in json.dumps(r)
        await manager.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("harnesses", "agy_turns", "expect_agy"),
    [
        (("claude", "opencode"), 0, False),  # agy not installed, never used: hidden
        (("claude", "opencode"), 1, True),  # agy gone from PATH mid-month: spend stays visible
        (("claude", "agy"), 0, True),  # agy installed, no turns yet this month
    ],
)
def test_usage_summary_hides_agy_only_when_missing_and_unused(
    tmp_path, harnesses, agy_turns, expect_agy
):
    """ON-031: no agy bucket on a machine without agy, unless agy has turns this month."""
    import time

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        gui_dir = _opencode_gui(tmp_path)
        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        for _ in range(agy_turns):
            ledger.record(
                "s-agy", str(repo), "agy", "low",
                {"model": "mystery-agy", "input": 1, "output": 1, "dollars": None,
                 "dollars_source": "unknown"},
                time.time(),
            )
        manager = make_manager(
            data_dir, {name: FakeAdapter(name=name) for name in harnesses}, ledger, hooks
        )
        app = build_app(
            manager, ledger, hooks, "secret-token", gui_dir, data_dir,
            claude_dir=tmp_path / "claude_home",
        )
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_s, _ = await _ws_call(ws, "usage_summary", "1")
                by_harness = r_s["result"]["month_by_harness"]
                assert "claude" in by_harness
                assert ("agy" in by_harness) is expect_agy
                if expect_agy:
                    assert by_harness["agy"]["turns"] == agy_turns
        await manager.stop_all()

    asyncio.run(run())


def test_usage_summary_with_opencode_has_quota(tmp_path):
    import time

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        gui_dir = _opencode_gui(tmp_path)
        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        now = time.time()
        ledger.record(
            "s-claude", str(repo), "claude", "high",
            {"model": "claude-opus-5-5", "input": 10, "output": 5, "dollars": 1.25,
             "dollars_source": "reported"},
            now,
        )
        ledger.record(
            "s-oc", str(repo), "opencode", "low",
            {"model": "opencode-go/deepseek-v4.1-flash", "dollars": 0.07,
             "dollars_source": "subscription"},
            now,
        )
        adapters = {"claude": FakeAdapter(name="claude"), "opencode": FakeAdapter(name="opencode")}
        manager = make_manager(data_dir, adapters, ledger, hooks)
        app = build_app(
            manager, ledger, hooks, "secret-token", gui_dir, data_dir,
            claude_dir=tmp_path / "claude_home",
        )
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_s, _ = await _ws_call(ws, "usage_summary", "1")
                res = r_s["result"]
                oc = res["month_by_harness"]["opencode"]
                assert oc["quota_dollars"] == pytest.approx(0.07)
                assert oc["dollars"] is None
                assert res["month"]["dollars"] == pytest.approx(1.25)
                assert res["month"]["quota_dollars"] == pytest.approx(0.07)
                r_u, _ = await _ws_call(ws, "usage", "2", since=0.0, group_by="harness")
                oc_row = {r["key"]: r for r in r_u["result"]["rows"]}["opencode"]
                assert oc_row["quota_dollars"] == pytest.approx(0.07)
        await manager.stop_all()

    asyncio.run(run())


class _StubOpencodeLimits:
    """What the meter says and what opencode's history says, without either."""

    def __init__(self, limits, month):
        self._limits, self._month = limits, month
        self.looks, self.asked = 0, []

    async def refresh_limits(self) -> bool:
        self.looks += 1
        return False

    def limits(self, _now):
        return self._limits

    async def month(self, since):
        self.asked.append(since)
        return self._month


def test_opencode_shows_the_use_of_its_plan(tmp_path, monkeypatch):
    """ON-042: percentages from the meter, dollars from opencode's own history, which knows its turns outside Bridge too."""
    import time
    from datetime import datetime

    from bridge.opencode_limits import GoMonth

    async def run():
        gui_dir, data_dir = _opencode_gui(tmp_path), tmp_path / "app"
        hooks, ledger = Hooks(), Ledger(data_dir / "ledger.sqlite", PRICES)
        now = time.time()
        for model, dollars, source in (
            ("opencode-go/deepseek-v4.1-flash", 0.07, "subscription"),
            ("opencode-go/deepseek-v4.1-flash", None, "unknown"),  # the first turn after a resume: plan use, not unknown money
            ("anthropic/claude-haiku-5-5", None, "unknown"),  # paid by the turn, so this one is
        ):
            ledger.record("s-oc", "f", "opencode", "low", {"model": model, "dollars": dollars, "dollars_source": source}, now)
        limits = {"source": "live", "as_of": 1.0, "windows": [{"label": "month", "minutes": 43200, "used_percent": 4, "resets_at": None}]}
        tracker = _StubOpencodeLimits(limits, GoMonth(6.42, 80, 2))
        tracker.home = tmp_path
        imports = []
        monkeypatch.setattr("bridge.server.reconcile_opencode", lambda book, path: imports.append((book, path)))
        adapters = {"claude": FakeAdapter(name="claude"), "opencode": FakeAdapter(name="opencode")}
        manager = make_manager(data_dir, adapters, ledger, hooks)
        app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir, claude_dir=tmp_path / "claude_home", opencode=tracker)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await asyncio.sleep(0.1)
            assert tracker.looks == 0  # no window connected yet
            async with client.ws_connect("/ws?token=secret-token") as ws:
                await _wait_for(lambda: tracker.looks == 1)
                reply, _ = await _ws_call(ws, "usage_summary", "1")
                res = reply["result"]
                assert res["month_by_harness"]["opencode"] == {"quota_dollars": 6.42, "unknown_turns": 2, "turns": 80, "limits": limits}
                assert tracker.asked == [datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()]
                await _wait_for(lambda: len(imports) == 1)
                hooks.opencode_turn_done.set()
                await _wait_for(lambda: len(imports) == 2)
                assert imports == [(ledger, tmp_path / "opencode.db")] * 2
                assert (res["today"]["unknown_turns"], res["month"]["unknown_turns"]) == (1, 1)
                assert res["month"]["dollars"] is None
                reply, _ = await _ws_call(ws, "usage", "2", since=0.0, group_by="harness")
                assert [(r["unknown_turns"], r["unknown_go_turns"]) for r in reply["result"]["rows"]] == [(2, 1)]
        await manager.stop_all()

    asyncio.run(run())


def test_retained_opencode_session_without_adapter(tmp_path):
    import time

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        gui_dir = _opencode_gui(tmp_path)
        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        first = make_manager(data_dir, {"opencode": FakeAdapter(name="opencode")}, ledger, hooks)
        sess = await first.create(repo, "opencode", {})
        sid = sess.session_id
        ledger.record(
            sid, str(repo), "opencode", "low",
            {"model": "opencode-go/x", "dollars": 0.07, "dollars_source": "subscription"},
            time.time(),
        )
        await first.stop_all()

        manager = make_manager(data_dir, {"claude": FakeAdapter(name="claude")}, ledger, hooks)
        await manager.recover_after_restart()
        listed = manager.summaries()
        assert [s["session_id"] for s in listed] == [sid]
        assert listed[0]["harness"] == "opencode"
        assert "session_quota_dollars" not in listed[0]
        with pytest.raises(Refused, match=r"Harness 'opencode' is not available"):
            await manager.resume(sid)

        app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir,
                        claude_dir=tmp_path / "claude_home")
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                r_s, _ = await _ws_call(ws, "usage_summary", "1")
                assert r_s["ok"] is True
                assert "opencode" not in r_s["result"]["month_by_harness"]
        await manager.stop_all()

    asyncio.run(run())


def test_opencode_session_summary_has_quota(tmp_path):
    import time

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        manager = make_manager(data_dir, {"opencode": FakeAdapter(name="opencode")}, ledger, hooks)
        sess = await manager.create(repo, "opencode", {})
        ledger.record(
            sess.session_id, str(repo), "opencode", "low",
            {"model": "opencode-go/x", "dollars": 0.07, "dollars_source": "subscription"},
            time.time(),
        )
        item = manager.summaries()[0]
        assert item["session_quota_dollars"] == pytest.approx(0.07)
        assert item["session_dollars"] is None
        await manager.stop_all()

    asyncio.run(run())


def test_cli_update_pushes_new_harness_options_to_an_open_window(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.server.OPTIONS_CHECK_SECONDS", 0.02)

    class VersionedFake(FakeAdapter):
        version = "v1"

        def options_signature(self):
            return self.version

        async def probe_options(self, folder):
            return [{"name": "model", "value": self.version, "choices": [{"value": self.version, "label": self.version}]}]

    async def run():
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        adapter = VersionedFake()
        manager.adapters["fake"] = adapter
        await manager.probe("fake")
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                adapter.version = "v2"
                frames = await _recv_until(
                    ws, lambda fs: any(f.get("type") == "harness_options" for f in fs)
                )
                frame = next(f for f in frames if f["type"] == "harness_options")
                assert frame["harness"] == "fake"
                assert frame["options"][0]["choices"] == [{"value": "v2", "label": "v2"}]
        await manager.stop_all()

    asyncio.run(run())


class _StubCodexTracker:
    """Plays CodexTracker for the server; codex itself is never run."""

    def __init__(self, *, limits=None, imports=(), hang_limits=False):
        self._limits = limits
        self._imports = list(imports)
        self._hang = hang_limits
        self.import_calls = 0
        self.limit_calls = 0

    async def import_logs(self) -> bool:
        self.import_calls += 1
        result = self._imports.pop(0) if self._imports else False
        if isinstance(result, Exception):
            raise result
        return result

    async def refresh_limits(self) -> bool:
        self.limit_calls += 1
        if self._hang:
            await asyncio.Event().wait()
        return False

    def limits(self, now):
        return self._limits


def _codex_app(tmp_path, tracker, claude_limits=None):
    from datetime import datetime

    data_dir = tmp_path / "app"
    gui_dir = tmp_path / "gui"
    gui_dir.mkdir(parents=True)
    (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    hooks = Hooks()
    ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
    now = datetime.now().timestamp()
    ledger.record(
        "s-claude", str(tmp_path), "claude", "high",
        {"model": "claude-opus-5-6", "input": 10, "output": 5, "dollars": 1.25, "dollars_source": "reported"},
        now,
    )
    ledger.import_turns(
        [
            {
                "import_key": "codex:s:t1", "ts": now, "session_id": "s", "folder": str(tmp_path),
                "harness": "codex", "model": "gpt-6.3-astra", "effort": "medium", "input": 100,
                "output": 20, "cache_read": 300, "cache_write": 0, "thinking": 5, "dollars": 1.02,
                "dollars_source": "subscription", "harness_session_id": "s",
            }
        ]
    )
    manager = make_manager(data_dir, {"claude": FakeAdapter(name="claude")}, ledger, hooks)
    app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir, codex=tracker, claude_limits=claude_limits)
    return app, manager


def test_usage_summary_includes_codex(tmp_path):
    limits = {"source": "live", "as_of": 1.0, "windows": []}

    async def run():
        app, manager = _codex_app(tmp_path, _StubCodexTracker(limits=limits))
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                reply, _ = await _ws_call(ws, "usage_summary", "1")
                res = reply["result"]
                codex = res["month_by_harness"]["codex"]
                assert codex["quota_dollars"] == pytest.approx(1.02)
                assert (codex["turns"], codex["unknown_turns"]) == (1, 0)
                assert codex["limits"] == limits
                assert res["month"]["dollars"] == pytest.approx(1.25)
                assert res["today"]["dollars"] == pytest.approx(1.25)
                reply, _ = await _ws_call(ws, "usage", "2", since=0.0, group_by="harness")
                rows = {r["key"]: r for r in reply["result"]["rows"]}
                assert rows["codex"]["quota_dollars"] == pytest.approx(1.02)
                assert rows["codex"]["dollars"] is None
                reply, _ = await _ws_call(ws, "harnesses", "3")
                assert "codex" not in reply["result"]["harnesses"]
                assert "codex" not in reply["result"]["unavailable"]
        await manager.stop_all()

    asyncio.run(run())


def test_usage_summary_does_not_wait_for_limits(tmp_path):
    async def run():
        tracker = _StubCodexTracker(hang_limits=True)
        app, manager = _codex_app(tmp_path, tracker)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                await _wait_for(lambda: tracker.limit_calls == 1)
                reply, _ = await asyncio.wait_for(_ws_call(ws, "usage_summary", "1"), 2)
                assert reply["result"]["month_by_harness"]["codex"]["limits"] is None
        await manager.stop_all()

    asyncio.run(asyncio.wait_for(run(), 15))


def test_usage_summary_includes_claude_limits(tmp_path):
    limits = {"source": "live", "as_of": 1.0, "windows": []}

    async def run():
        # No Codex on this machine: Claude's limits do not depend on it.
        claude = _StubCodexTracker(limits=limits)
        app, manager = _codex_app(tmp_path, None, claude)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await asyncio.sleep(0.1)
            assert claude.limit_calls == 0  # no window connected yet
            async with client.ws_connect("/ws?token=secret-token") as ws:
                await _wait_for(lambda: claude.limit_calls == 1)
                reply, _ = await _ws_call(ws, "usage_summary", "1")
                months = reply["result"]["month_by_harness"]
                assert months["claude"]["limits"] == limits
                assert months["claude"]["dollars"] == pytest.approx(1.25)
                assert "codex" not in months
        await manager.stop_all()

    asyncio.run(run())


def test_hung_claude_limits_delay_nothing(tmp_path):
    async def run():
        claude, codex = _StubCodexTracker(hang_limits=True), _StubCodexTracker()
        app, manager = _codex_app(tmp_path, codex, claude)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                await _wait_for(lambda: claude.limit_calls == 1 and codex.limit_calls == 1)
                reply, _ = await asyncio.wait_for(_ws_call(ws, "usage_summary", "1"), 2)
                assert reply["result"]["month_by_harness"]["claude"]["limits"] is None
        await manager.stop_all()

    asyncio.run(asyncio.wait_for(run(), 15))


def test_unpriced_codex_turn_is_not_unknown_money(tmp_path):
    from datetime import datetime

    async def run():
        app, manager = _codex_app(tmp_path, _StubCodexTracker())
        Ledger(tmp_path / "app" / "ledger.sqlite", PRICES).import_turns(
            [
                {
                    "import_key": "codex:s:t2", "ts": datetime.now().timestamp(), "session_id": "s",
                    "folder": "f", "harness": "codex", "model": "gpt-9-mystery", "effort": None,
                    "input": 1, "output": 1, "cache_read": 0, "cache_write": 0, "thinking": 0,
                    "dollars": None, "dollars_source": "unknown", "harness_session_id": "s",
                }
            ]
        )
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                reply, _ = await _ws_call(ws, "usage_summary", "1")
                res = reply["result"]
                assert res["today"]["unknown_turns"] == 0
                assert res["month"]["unknown_turns"] == 0
                assert res["month_by_harness"]["codex"]["unknown_turns"] == 1
        await manager.stop_all()

    asyncio.run(run())


class _StubVibeLimits:
    def __init__(self, limits):
        self.changed = asyncio.Event()
        self._limits = limits

    async def refresh_limits(self) -> bool:
        return False

    def limits(self, _now):
        return self._limits


def _vibe_app(tmp_path, *, installed=True, limits=None):
    from datetime import datetime

    data_dir, gui_dir = tmp_path / "app", tmp_path / "gui"
    gui_dir.mkdir(parents=True, exist_ok=True)
    (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    hooks, ledger = Hooks(), Ledger(data_dir / "ledger.sqlite", PRICES)
    now = datetime.now().timestamp()
    ledger.record("s-claude", "f", "claude", None, {"model": "claude-opus-5-6", "dollars": 1.25, "dollars_source": "reported"}, now)
    adapters = {"claude": FakeAdapter(name="claude")} | ({"vibe": FakeAdapter(name="vibe")} if installed else {})
    manager = make_manager(data_dir, adapters, ledger, hooks)
    return build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir, vibe=limits), manager, ledger


def test_vibe_is_plan_usage_and_one_turn_makes_one_row(tmp_path):
    from bridge.events import Event

    async def run():
        limits = {"source": "live", "as_of": 1.0, "windows": [{"label": "month", "minutes": 43200, "used_percent": 5, "resets_at": None}]}
        tracker = _StubVibeLimits(limits)
        app, manager, ledger = _vibe_app(tmp_path, limits=tracker)
        repo = tmp_path / "repo"
        repo.mkdir()
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                sess = await manager.create(repo, "vibe", {})
                usage = {"model": "glm-5-3", "input": 60, "cache_read": 40, "output": 10, "dollars": 0.02, "dollars_source": "subscription"}
                await sess._on_adapter_event(Event("usage", usage, turn_id="t1"))
                nothing = {**usage, "input": None, "cache_read": None, "output": None, "dollars": None}
                await sess._on_adapter_event(Event("usage", nothing, turn_id="t2"))
                await sess._on_adapter_event(Event("usage", {**usage, "dollars": None}, turn_id="t3"))

                reply, _ = await _ws_call(ws, "usage_summary", "1")
                res = reply["result"]
                assert res["month_by_harness"]["vibe"] == {
                    "quota_dollars": pytest.approx(0.02), "unknown_turns": 2, "turns": 3, "limits": limits,
                }
                assert (res["month"]["dollars"], res["month"]["unknown_turns"]) == (pytest.approx(1.25), 0)
                assert res["today"]["unknown_turns"] == 0
                reply, _ = await _ws_call(ws, "usage", "2", since=0, group_by="harness")
                rows = {r["key"]: r for r in reply["result"]["rows"]}
                assert (rows["vibe"]["turns"], rows["vibe"]["dollars"]) == (3, None)
                assert rows["vibe"]["quota_dollars"] == pytest.approx(0.02)
                item = next(s for s in manager.summaries() if s["session_id"] == sess.session_id)
                assert item["session_quota_dollars"] == pytest.approx(0.02) and item["session_unknown_turns"] == 2

                tracker.changed.set()  # a turn's reading: the page is told at once
                while (await ws.receive_json(timeout=3)).get("type") != "usage_changed":
                    pass
                assert not tracker.changed.is_set()
        await manager.stop_all()

    asyncio.run(asyncio.wait_for(run(), 15))


def test_without_vibe_nothing_mentions_it(tmp_path):
    async def run():
        app, manager, _ = _vibe_app(tmp_path, installed=False)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                for op, args in (("usage_summary", {}), ("harnesses", {}), ("usage", {"since": 0, "group_by": "harness"})):
                    reply, _ = await _ws_call(ws, op, op, **args)
                    assert "vibe" not in json.dumps(reply)
                    assert "quota" not in json.dumps(reply)
        await manager.stop_all()

    asyncio.run(run())


async def _wait_for(pred, timeout: float = 15.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        assert asyncio.get_running_loop().time() < deadline, "condition not met"
        await asyncio.sleep(0.01)


def test_usage_changed_pushed_after_import(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.server.CODEX_IMPORT_SECONDS", 0.2)

    async def run():
        app, manager = _codex_app(tmp_path, _StubCodexTracker(imports=[False, False, True]))
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                frames = await _recv_until(
                    ws, lambda fs: any(f.get("type") == "usage_changed" for f in fs)
                )
                assert {"type": "usage_changed"} in frames
        await manager.stop_all()

    asyncio.run(run())


def test_limits_lookup_only_with_a_window_connected(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.server.LIMITS_SECONDS", 0.05)

    async def run():
        tracker = _StubCodexTracker()
        app, manager = _codex_app(tmp_path, tracker)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await asyncio.sleep(0.2)
            assert tracker.limit_calls == 0
            async with client.ws_connect("/ws?token=secret-token"):
                await _wait_for(lambda: tracker.limit_calls >= 2)
            await asyncio.sleep(0.2)
            settled = tracker.limit_calls
            await asyncio.sleep(0.2)
            assert tracker.limit_calls == settled
        await manager.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize("page", [True, False])
def test_nothing_else_begins_before_the_page_is_there(tmp_path, monkeypatch, page):
    """What Bridge starts by itself takes its time from the window that is just opening (ON-043)."""
    import bridge.server as server_mod

    monkeypatch.setattr(server_mod, "QUIET_SECONDS", 0.3)
    monkeypatch.setattr(server_mod, "QUIET_WITHOUT_PAGE", 30.0)
    entered, sleep_entered, quiet_over = asyncio.Event(), asyncio.Event(), asyncio.Event()
    real_wait_for = server_mod._quiet_wait_for

    if page:
        async def wait_for(awaitable, timeout):
            entered.set()
            return await real_wait_for(awaitable, timeout)

        async def quiet_sleep(_seconds):
            sleep_entered.set()
            await quiet_over.wait()
    else:
        async def wait_for(awaitable, timeout):
            entered.set()
            await quiet_over.wait()
            awaitable.close()
            raise TimeoutError

        async def quiet_sleep(_seconds):
            pytest.fail("there is no quiet wait after nobody came")

    monkeypatch.setattr(server_mod, "_quiet_wait_for", wait_for)
    monkeypatch.setattr(server_mod, "_quiet_sleep", quiet_sleep)
    asked = []

    async def branch(folder):
        asked.append(folder)
        return "main"

    async def run():
        tracker = _StubCodexTracker()
        app, manager = _codex_app(tmp_path, tracker)
        (tmp_path / "repo").mkdir(exist_ok=True)
        chat = await manager.create(tmp_path / "repo", next(iter(manager.adapters)), {})
        await chat.stop()
        await asyncio.sleep(0.05)
        manager._sessions.clear()
        manager._git_cache = GitBranchCache(lookup=branch)
        options = []
        monkeypatch.setattr(manager, "refresh_stale_options", lambda: options.append(1) or asyncio.sleep(0))
        await manager.recover_after_restart()

        def begun():
            return [bool(asked), bool(options), tracker.import_calls > 0, tracker.limit_calls > 0]

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await asyncio.wait_for(entered.wait(), 15)
            assert not any(begun())
            if page:
                async with client.ws_connect("/ws?token=secret-token"):
                    await asyncio.wait_for(sleep_entered.wait(), 15)
                    assert not any(begun())
                    quiet_over.set()
                    await _wait_for(lambda: all(begun()))
                    assert manager.summaries()[0]["git_branch"] == "main"
            else:  # nobody looks: the rest begins all the same, except what is only for a window
                assert not any(begun())
                quiet_over.set()
                await _wait_for(lambda: begun() == [True, True, True, False])
        await manager.stop_all()

    asyncio.run(run())


def test_tracker_failure_keeps_the_loop_running(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.server.CODEX_IMPORT_SECONDS", 0.02)

    async def run():
        tracker = _StubCodexTracker(imports=[RuntimeError("bad log folder")])
        app, manager = _codex_app(tmp_path, tracker)
        async with test_utils.TestClient(test_utils.TestServer(app)):
            await _wait_for(lambda: tracker.import_calls >= 3)
        await manager.stop_all()

    asyncio.run(run())


def test_a_codex_turn_in_bridge_makes_exactly_one_ledger_row(tmp_path, monkeypatch):
    """Codex's own log is the only source of its rows (ON-036); a finished turn only wakes the import."""
    import time

    monkeypatch.setattr("bridge.server.CODEX_TURN_DELAYS", (0.01, 0.05))
    data_dir, gui_dir, repo = tmp_path / "app", tmp_path / "gui", tmp_path / "repo"
    gui_dir.mkdir()
    repo.mkdir()
    (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")
    ledger = Ledger(data_dir / "ledger.sqlite", PRICES)

    class Tracker(_StubCodexTracker):
        """Finds the turn's log only on the third look: codex can write it a little late."""

        thread = ""

        async def import_logs(self) -> bool:
            self.import_calls += 1
            if not self.thread or self.import_calls < 3:
                return False
            return ledger.import_turns(
                [
                    {
                        "import_key": "codex:k:t1", "ts": time.time(), "session_id": self.thread,
                        "folder": str(repo), "harness": "codex", "model": "gpt-6-luna", "effort": "low",
                        "input": 10, "output": 2, "cache_read": 0, "cache_write": 0, "thinking": 0,
                        "dollars": 0.04, "dollars_source": "subscription", "harness_session_id": self.thread,
                    }
                ]
            ) > 0

    async def run():
        hooks, tracker = Hooks(), Tracker()
        manager = make_manager(data_dir, {"codex": FakeAdapter(name="codex")}, ledger, hooks)
        try:
            app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir, codex=tracker)
            async with test_utils.TestClient(test_utils.TestServer(app)) as client:
                async with client.ws_connect("/ws?token=secret-token") as ws:
                    sess = await manager.create(repo, "codex", {})
                    await _wait_for(lambda: tracker.import_calls == 1)
                    tracker.thread = sess.harness_session_id
                    await sess.send(1, [{"type": "text", "text": "hi"}])

                    def shown(frames):
                        return any(
                            s.get("session_quota_dollars") == pytest.approx(0.04)
                            for f in frames if f.get("type") == "sessions" for s in f["sessions"]
                        )

                    frames = await _recv_until(ws, shown)
                    assert shown(frames)
            item = manager.summaries()[0]
            assert (item["session_dollars"], item["session_unknown_turns"]) == (None, 0)
            rows = ledger.totals(0.0, "harness", with_quota=True)
            assert [(r["key"], r["turns"]) for r in rows] == [("codex", 1)]
        finally:
            await manager.stop_all()

    asyncio.run(asyncio.wait_for(run(), 15))


def test_retained_codex_session_without_codex(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir = tmp_path / "app"
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        first = make_manager(data_dir, {"codex": FakeAdapter(name="codex")}, ledger, Hooks())
        sess = await first.create(repo, "codex", {})
        ledger.import_turns(
            [
                {
                    "import_key": "codex:k:t1", "ts": 1.0, "session_id": "k", "folder": str(repo), "harness": "codex",
                    "model": "gpt-6-luna", "effort": "low", "input": 1, "output": 1, "cache_read": 0, "cache_write": 0,
                    "thinking": 0, "dollars": 0.04, "dollars_source": "subscription",
                    "harness_session_id": sess.harness_session_id,
                }
            ]
        )
        await first.stop_all()
        later = make_manager(data_dir, {"claude": FakeAdapter(name="claude")}, ledger, Hooks())
        try:
            await later.recover_after_restart()
            item = later.summaries()[0]
            assert item["harness"] == "codex" and item["session_quota_dollars"] == pytest.approx(0.04)
            with pytest.raises(Refused, match=r"Harness 'codex' is not available"):
                await later.resume(sess.session_id)
        finally:
            await later.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize("harness", ["codex", "vibe"])
def test_blueprint_tools_can_only_be_narrowed(tmp_path, harness):
    """GPT's O4 (ON-036): a tools value at launch must not widen or erase a blueprint's list."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        manager = make_manager(
            tmp_path / "app", {harness: FakeAdapter(name=harness), "claude": FakeAdapter(name="claude")},
            Ledger(tmp_path / "app" / "ledger.sqlite", PRICES), Hooks(),
        )
        try:
            bp_id = next(b.id for b in manager.blueprints.list_all()[0] if "code-reviewer" in b.id)
            for tools in ("", "Read,Bash,Edit,Write,MultiEdit,NotebookEdit"):
                with pytest.raises(Refused, match="tools"):
                    await manager.launch_blueprint(bp_id, repo, harness, {"tools": tools}, auto_send=False)
            assert not manager.summaries()
            sess, _ = await manager.launch_blueprint(bp_id, repo, harness, {"tools": "Read,Bash"}, auto_send=False)
            assert sess.options["tools"] == "Read,Bash"
            sess, _ = await manager.launch_blueprint(bp_id, repo, harness, {}, auto_send=False)
            assert sess.options["tools"] == "Read,Grep,Glob,Bash"
            sess, _ = await manager.launch_blueprint(bp_id, repo, "claude", {"tools": "Edit"}, auto_send=False)
            assert sess.options["tools"] == "Edit"  # unchanged for the others
        finally:
            await manager.stop_all()

    asyncio.run(run())


def test_one_codex_sessions_mode_is_not_the_next_ones_default(tmp_path):
    """Auto-review lets commits through without a card, so it is only ever chosen on purpose."""
    options = [
        {"name": "model", "value": "gpt-6-luna", "choices": []},
        {"name": "mode", "value": "auto-review", "choices": [{"value": "default"}, {"value": "accept-edits"}, {"value": "auto-review"}]},
    ]
    manager = make_manager(
        tmp_path / "app", {"codex": FakeAdapter(name="codex"), "claude": FakeAdapter(name="claude")},
        Ledger(tmp_path / "app" / "ledger.sqlite", PRICES), Hooks(),
    )
    for harness, mode in (("codex", "default"), ("vibe", "accept-edits"), ("claude", "auto-review")):  # the others keep the last one
        manager._record_options(harness, options)
        got = {o["name"]: o["value"] for o in manager.cached_options(harness)}
        assert got == {"model": "gpt-6-luna", "mode": mode}
    assert options[1]["value"] == "auto-review"  # the session's own list is not touched


def test_a_chat_asks_another_model_over_http(tmp_path):
    """The whole way: a chat calls Bridge's tool server, which opens a helper and hands back its answer (ON-039)."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        data_dir, gui_dir = tmp_path / "app", tmp_path / "gui"
        gui_dir.mkdir()
        (gui_dir / "index.html").write_text("x", encoding="utf-8")
        hooks, ledger = Hooks(), Ledger(data_dir / "ledger.sqlite", PRICES)
        adapter = FakeAdapter(helper_kinds=frozenset({"folder", "web"}), asks_helpers=True)
        manager = make_manager(data_dir, {"fake": adapter}, ledger, hooks)
        app = build_app(manager, ledger, hooks, "secret-token", gui_dir, data_dir)
        runner, port = await serve(app, hooks)
        try:
            async with aiohttp.ClientSession() as http, http.ws_connect(f"http://127.0.0.1:{port}/ws?token=secret-token") as ws:
                reply, _ = await _ws_call(ws, "create", "1", folder=str(repo), harness="fake", options={})
                lead = manager.get(reply["result"]["session_id"])
                sent = {"session": lead.session_id, "incarnation": lead.incarnation}
                await _ws_call(ws, "subscribe", "2", session=lead.session_id, from_seq=1)
                await _ws_call(ws, "send", "3", **sent, blocks=[{"type": "text", "text": "ask fake-1 about the parser"}])

                def _idle(frames):
                    kinds = [f["record"]["kind"] for f in frames if f.get("type") == "event"]
                    return "turn_done" in kinds

                frames = await _recv_until(ws, _idle)
                data = {f["record"]["kind"]: f["record"]["data"] for f in frames if f.get("type") == "event"}
                assert data["helper_call"]["sentence"] == "ask fake-1 about the parser"
                assert data["helper_call"]["tool_id"] == data["tool_started"]["tool_id"]
                assert data["helper_report"]["text"] == "echo: about the parser"
                assert data["tool_updated"]["output"].endswith("\n\necho: about the parser")

                reply, _ = await _ws_call(ws, "helper_ask_first", "4", session=lead.session_id, harness="fake", model="fake-1")
                assert reply["ok"] and lead.log.read()[-1]["data"]["by"] == "ask_first"
                assert (await http.post(f"http://127.0.0.1:{port}/tools/{lead.session_id}", json={})).status == 401
                assert (await http.get(f"http://127.0.0.1:{port}/index.html")).status == 200  # the page is still served
        finally:
            await manager.stop_all()
            await runner.cleanup()

    asyncio.run(run())


def test_a_triage_chat_has_its_tools_over_http(tmp_path):
    """An agent that asks for them gets Bridge's tools for a triage, and no other chat does (ON-047)."""

    async def run():
        repo, data_dir = tmp_path / "repo", tmp_path / "app"
        repo.mkdir()
        hooks, ledger = Hooks(), Ledger(data_dir / "ledger.sqlite", PRICES)
        manager = make_manager(data_dir, {"fake": FakeAdapter(asks_helpers=True)}, ledger, hooks)
        app = build_app(manager, ledger, hooks, "secret-token", tmp_path, data_dir)
        runner, port = await serve(app, hooks)
        manager.blueprints.save("---\nname: sorter\ndescription: d\nbridge:\n  harness: fake\n  bridge_tools: triage\n---\nSort.\n")

        async def said(chat, text):
            await chat.send(chat.incarnation, [{"type": "text", "text": text}])
            while chat.state != "idle":
                await asyncio.sleep(0.005)
            return [r["data"]["text"] for r in chat.log.read() if r["kind"] == "text"][-1]

        try:
            async with aiohttp.ClientSession() as http, http.ws_connect(f"http://127.0.0.1:{port}/ws?token=secret-token") as ws:
                chat, _sent = await manager.launch_blueprint("library:sorter", repo)
                reply, _ = await _ws_call(ws, "backlog_create", "1", title="A new icon", folder=str(repo))
                number = f"b-{reply['result']['item']['id']}"
                assert f'* {number}  "A new icon" | repo | today' in await said(chat, "tool look_at_tasks")
                told = asyncio.create_task(_recv_until(ws, lambda frames: any(f.get("type") == "backlog_changed" for f in frames)))
                assert await said(chat, f'tool note_tasks {{"next": ["{number}"]}}') == f"Do next: {number}"
                await asyncio.wait_for(told, 5)  # the page hears of it
                reply, _ = await _ws_call(ws, "backlog_list", "2")
                assert reply["result"]["items"][0]["triage"]["list"] == "next"
                computer = await said(chat, "tool look_at_computer")
                assert "Fake adapter: fake-1 (low, medium, high), fake-2 (low, medium, high)" in computer and "Claude Code: not known" in computer

                other = await manager.create(repo, "fake", {})
                assert await said(other, "tool look_at_tasks") == "echo: tool look_at_tasks"  # it has no server at all

                # It offers, and only the operator's clicks sort a task and start a chat.
                (tmp_path / "tools").mkdir()
                paths.save_settings(data_dir, {"saved_folders": [{"path": str(repo)}, {"path": str(tmp_path / "tools")}]})
                sorting = (await said(chat, f'tool offer_sorting {{"folders": [{{"folder": "tools", "tasks": ["{number}"]}}]}}')).split("(")[1].split(")")[0]
                told = f'{{"tasks": ["{number}"], "folder": "tools", "prompt": "Draw it.", "model": "fake-2", "effort": "low"}}'
                offers = [(await said(chat, f"tool offer_chat {told}")).split("(")[1].split(")")[0] for _ in range(2)]
                listed = (await _ws_call(ws, "backlog_list", "3"))[0]["result"]
                [shown] = listed["offers"]
                assert (shown["offer"], shown["state"]["state"], shown["model"], shown["tasks"][0]["title"]) == (offers[1], "open", "fake-2", "A new icon") and listed["items"][0]["folder"] == str(repo)
                reply, _ = await _ws_call(ws, "sorting_apply", "4", session=chat.session_id, sorting=sorting)
                assert reply["result"] == {"sorted": [number], "left": []}
                assert (await _ws_call(ws, "backlog_list", "5"))[0]["result"]["items"][0]["folder"] == str(tmp_path / "tools")
                assert (await _ws_call(ws, "offer_copied", "6", offer=offers[1]))[0]["result"] == {}

                sheet = {"folder": str(tmp_path / "tools"), "harness": "fake", "options": {"model": "fake-2", "effort": "low"}, "blueprint_id": None}
                reply, _ = await _ws_call(ws, "offer_launch", "7", offer=offers[0], **sheet, text="Draw it.", send=True)
                assert (reply["ok"], reply["error"]) == (False, "This prompt was replaced by a newer one.")
                reply, frames = await _ws_call(ws, "offer_launch", "8", offer=offers[1], **sheet, text="Draw it.", send=False)
                new = manager.get(reply["result"]["session_id"])
                assert reply["result"] == {"session_id": new.session_id, "incarnation": 1, "sent": False} and (new.relation, new.parent_session_id) == ("offer", chat.session_id)
                box = {"type": "unsent", "key": new.session_id, "text": "Draw it."}
                await _recv_until(ws, lambda seen: box in seen, frames)  # every window hears what lies in its message box
                assert (await _ws_call(ws, "unsent", "9"))[0]["result"]["texts"] == {new.session_id: "Draw it."}
                stands = (await _ws_call(ws, "backlog_list", "10"))[0]["result"]["offers"][0]["state"]
                assert (stands["state"], stands["session_id"], stands["copied_at"] is not None) == ("started", new.session_id, True)

                # Its task is closed, so it has finished, and the triage chat hears of it after a click.
                await _ws_call(ws, "backlog_update", "12", item_id=number[2:], patch={"status": "done"})
                states = [r["data"]["state"] for r in chat.log.read() if r["kind"] == "chat_offer_state" and r["data"]["offer"] == offers[1]]
                assert states[-1] == "finished"
                reply, _ = await _ws_call(ws, "offer_check", "13", offer=offers[1], session=new.session_id)
                assert reply["error"] == "This is no triage chat."
                reply, _ = await _ws_call(ws, "offer_check", "14", offer=offers[1], session=chat.session_id)
                assert reply["ok"], reply
                told = [r["data"] for r in chat.log.read() if r["kind"] == "user_message"][-1]
                assert told["origin"] == "report" and told["blocks"][0]["text"].startswith('[Bridge] The chat "tools" has finished its task: ')
                assert (await _ws_call(ws, "backlog_list", "15"))[0]["result"]["offers"] == []

                reply, _ = await _ws_call(ws, "offer_launch", "11", offer="gone", **sheet, text="x", send=True)
                assert reply["error"] == "There is no offer 'gone'."
        finally:
            await manager.stop_all()
            await runner.cleanup()

    asyncio.run(run())


def test_work_goes_out_and_comes_back_over_http(tmp_path):
    """A chat hands work over through Bridge's tool server, ends its turn, and hears of it by a message. Leaving Auto ends the work (ON-039)."""

    async def run():
        repo = tmp_path / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        data_dir = tmp_path / "app"
        hooks, ledger = Hooks(), Ledger(data_dir / "ledger.sqlite", PRICES)
        manager = make_manager(data_dir, {"fake": FakeAdapter(helper_kinds=frozenset({"folder", "web", "work"}), asks_helpers=True)}, ledger, hooks)
        app = build_app(manager, ledger, hooks, "secret-token", tmp_path, data_dir)
        runner, port = await serve(app, hooks)

        def of(kind):
            return [r["data"] for r in lead.log.read() if r["kind"] == kind]

        async def until(test):
            end = time.monotonic() + 10
            while not test():
                assert time.monotonic() < end, [(r["kind"], r["data"]) for r in lead.log.read()][-6:]
                await asyncio.sleep(0.01)

        try:
            async with aiohttp.ClientSession() as http, http.ws_connect(f"http://127.0.0.1:{port}/ws?token=secret-token") as ws:
                lead = await manager.create(repo, "fake", {})
                for n, text in enumerate(("Use fake-1 for this.", "work fake-1: Add a line.\npytest -q"), 1):
                    await lead.send(lead.incarnation, [{"type": "text", "text": text}])
                    await until(lambda n=n: len(of("turn_done")) == n)
                [call] = of("helper_call")
                assert (call["kind"], call["check"], call["sentence"], call["tool_id"]) == ("work", "pytest -q", "Use fake-1 for this.", of("tool_started")[0]["tool_id"])
                assert of("tool_updated")[-1]["output"] == f'fake-1 is at work (helper "{call["question"]}"). Its report comes as a message. End your turn now.'
                await until(lambda: len(of("turn_done")) == 3)
                message = of("user_message")[-1]
                assert (message["origin"], message["reports"]) == ("report", [call["question"]]) and "+Add a line." in message["blocks"][0]["text"]

                await lead.send(lead.incarnation, [{"type": "text", "text": "work fake-1: Another, slowly."}])
                await until(lambda: lead.work_out and lead.state == "idle")
                reply, _ = await _ws_call(ws, "set_option", "1", session=lead.session_id, incarnation=lead.incarnation, name="mode", value="default")
                assert reply["ok"], reply
                await until(lambda: len(of("helper_report")) == 2)
                assert of("helper_report")[1]["reason"] == "The chat that asked is no longer in Auto."
        finally:
            await app[DESK].close()
            await manager.stop_all()
            await runner.cleanup()

    asyncio.run(run())


def test_stop_on_the_card_before_the_helper_is_up(tmp_path, monkeypatch):
    """The card is there at once, the helper's chat only after Bridge has looked at the folder."""

    async def run():
        repo = tmp_path / "repo"
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        data = tmp_path / "app"
        hooks, ledger = Hooks(), Ledger(data / "ledger.sqlite", PRICES)
        manager = make_manager(data, {"fake": FakeAdapter(helper_kinds=frozenset({"folder", "work"}), asks_helpers=True)}, ledger, hooks)
        app = build_app(manager, ledger, hooks, "secret-token", tmp_path, data)
        runner, port = await serve(app, hooks)
        go, take = asyncio.Event(), helpers.FolderShots.take

        async def slow(self):
            await go.wait()
            return await take(self)

        monkeypatch.setattr(helpers.FolderShots, "take", slow)

        def of(kind):
            return [r["data"] for r in lead.log.read() if r["kind"] == kind]

        async def until(test):
            end = time.monotonic() + 10
            while not test():
                assert time.monotonic() < end, [(r["kind"], r["data"]) for r in lead.log.read()][-6:]
                await asyncio.sleep(0.01)

        try:
            async with aiohttp.ClientSession() as http, http.ws_connect(f"http://127.0.0.1:{port}/ws?token=secret-token") as ws:
                lead = await manager.create(repo, "fake", {})
                await lead.send(lead.incarnation, [{"type": "text", "text": "Use fake-1 for this."}])
                await until(lambda: of("turn_done"))
                await lead.send(lead.incarnation, [{"type": "text", "text": "work fake-1: Add a line."}])
                await until(lambda: of("helper_call"))
                reply, _ = await _ws_call(ws, "stop", "1", session=of("helper_call")[0]["helper_id"])
                assert reply["ok"], reply
                await until(lambda: of("helper_report"))
                assert of("helper_report")[0]["reason"] == helpers.STOPPED
                go.set()
                await asyncio.sleep(0.1)
                assert [s for s in manager.summaries() if s["helper"]] == []
        finally:
            go.set()
            await app[DESK].close()
            await manager.stop_all()
            await runner.cleanup()

    asyncio.run(run())


def test_the_worker_of_a_chat_in_the_window(tmp_path):
    """The setting reaches a new chat, its worker is in the chat's summary and in front of its messages, and the window ends it."""

    async def run():
        data = tmp_path / "app"
        hooks, ledger = Hooks(), Ledger(data / "ledger.sqlite", PRICES)
        adapters = {"claude": FakeAdapter(name="claude", asks_helpers=True), "opencode": FakeAdapter(name="opencode", helper_kinds=frozenset({"folder", "work"}))}
        manager = make_manager(data, adapters, ledger, hooks)
        app = build_app(manager, ledger, hooks, "secret-token", tmp_path, data)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                await _ws_call(ws, "probe", "1", harness="opencode")
                reply, _ = await _ws_call(ws, "harnesses", "2")
                assert {name: h["works"] for name, h in reply["result"]["harnesses"].items()} == {"claude": False, "opencode": True}
                wanted = {"harness": "opencode", "model": "fake-1", "effort": "high", "reviewer": {"model": "fake-2", "effort": None}}
                reply, _ = await _ws_call(ws, "save_settings", "3", patch={"new_chat_worker": wanted})
                assert reply["result"]["settings"]["new_chat_worker"] == wanted
                reply, _ = await _ws_call(ws, "create", "4", folder=str(tmp_path), harness="claude", options={})
                chat = manager.get(reply["result"]["session_id"])
                [summary] = (await _ws_call(ws, "list", "5"))[0]["result"]["sessions"]
                reviewer = {"model": "fake-2", "model_label": "fake-2", "effort": None}
                assert summary["worker"] == {**wanted, "harness_label": "OpenCode", "model_label": "fake-1", "by": "setting", "reviewer": reviewer}
                assert summary["work_out"] is False
                chat.work_out = True
                assert manager.summaries()[0]["work_out"] is True
                chat.work_out = False
                await _ws_call(ws, "send", "6", session=chat.session_id, incarnation=chat.incarnation, blocks=[{"type": "text", "text": "hello"}])
                said = next(r["data"] for r in chat.log.read() if r["kind"] == "user_message")
                assert said["preface"][0].startswith("[Bridge] The operator has set fake-1 (high, through OpenCode)")
                reply, _ = await _ws_call(ws, "end_worker", "7", session=chat.session_id)
                assert reply["ok"] and chat.worker is None
        await manager.stop_all()

    asyncio.run(run())


def test_the_window_says_what_a_chat_is_to_its_parent(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                made = {}
                for given in ("handoff", "blueprint", "helper", None):
                    extra = {} if given is None else {"relation": given}
                    reply, _ = await _ws_call(ws, "create", f"c{given}", folder=str(repo), harness="fake", options={}, parent_session_id="p1", **extra)
                    made[given] = manager.get(reply["result"]["session_id"]).relation
                assert made == {"handoff": "handoff", "blueprint": "blueprint", "helper": None, None: None}  # only Bridge makes helpers
        await manager.stop_all()

    asyncio.run(run())


# ---- the deck (ON-039) ----


def test_deck_frames(tmp_path, monkeypatch):
    """Only a window that shows the deck gets its changes, numbered on from the list it got first."""
    monkeypatch.setattr("bridge.server.DECK_SECONDS", 0.02)

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, _data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as shows, client.ws_connect("/ws?token=secret-token") as other:
                session = await manager.create(repo, "fake", {})
                first, _ = await _ws_call(shows, "deck_open", "1")
                deck = first["result"]
                assert deck["full"] is True and [a["state"] for a in deck["agents"]] == ["new"]

                await session.send(session.incarnation, [{"type": "text", "text": "hello"}])
                got = await _recv_until(shows, lambda fs: any(a["state"] == "done" for m in fs if m.get("type") == "deck" for a in m["agents"]))
                frames = [m for m in got if m.get("type") == "deck"]
                assert [m["seq"] for m in frames] == list(range(deck["seq"] + 1, deck["seq"] + 1 + len(frames)))
                assert all(m["full"] is False for m in frames)

                again, _ = await _ws_call(shows, "deck_open", "2")  # as after a gap
                assert again["result"]["seq"] == frames[-1]["seq"] and again["result"]["agents"][0]["state"] == "done"

                await _ws_call(shows, "deck_close", "3")
                await session.send(session.incarnation, [{"type": "text", "text": "hello"}])
                await _wait_for(lambda: session.state == "idle")
                await asyncio.sleep(0.1)
                _, seen = await _ws_call(shows, "list", "4")
                _, others = await _ws_call(other, "list", "5")
                assert not [m for m in seen + others if m.get("type") == "deck"]
        await manager.stop_all()

    asyncio.run(run())


def test_who_leaves_the_deck_by_themselves(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.server.DECK_SECONDS", 0.02)
    monkeypatch.setattr("bridge.deck.STAYS_AFTER_RESULT", 0.3)
    clock = [time.time()]

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, hooks, _data = _setup(tmp_path)
        monkeypatch.setattr(hooks.deck.feed, "_clock", lambda: clock[0])
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                session = await manager.create(repo, "fake", {})
                await _ws_call(ws, "deck_open", "1")
                session._append(Event("tool_started", {"tool_id": "t1", "name": "Agent", "title": "Agent", "shape": "other", "input": {"description": "Look"}}))
                session._append(Event("tool_updated", {"tool_id": "t1", "status": "done", "output": "ok"}))
                await _recv_until(ws, lambda fs: any(a["id"].endswith(":t1") for m in fs if m.get("type") == "deck" for a in m["agents"]))
                clock[0] += 1.0
                await _recv_until(ws, lambda fs: any(g.endswith(":t1") for m in fs if m.get("type") == "deck" for g in m["gone"]))
        await manager.stop_all()

    asyncio.run(run())


def test_a_report_reaches_its_chat_through_the_server(tmp_path):
    """The server connects the mailbox: a report starts a turn, and one that is held goes with the operator's next message."""

    async def run():
        data = tmp_path / "app"
        hooks = Hooks()
        ledger = Ledger(data / "ledger.sqlite", PRICES)
        manager = make_manager(data, {"fake": FakeAdapter()}, ledger, hooks)
        app = build_app(manager, ledger, hooks, "tok", tmp_path, data)
        box = app[MAILBOX]
        chat = await manager.create(tmp_path, "fake", {})

        def said():
            return [r["data"] for r in chat.log.read() if r["kind"] == "user_message"]

        async def idle(turns):
            until = time.monotonic() + 5
            while chat.state != "idle" or len(said()) != turns:
                assert time.monotonic() < until
                await asyncio.sleep(0.01)

        box.put(chat.session_id, "n1", "The report")
        await idle(1)
        assert (said()[0]["origin"], said()[0]["reports"]) == ("report", ["n1"])
        await chat.send(chat.incarnation, [{"type": "text", "text": "/clear"}])  # the mailbox sees each record, and holds from here on
        await idle(2)
        box.put(chat.session_id, "n2", "Another")
        await asyncio.sleep(0.05)
        assert chat.held_reports == ["n2"]
        await chat.send(chat.incarnation, [{"type": "text", "text": "hello"}])
        await idle(3)
        assert said()[2]["preface"] == ["Another"]
        await manager.stop_all()

    asyncio.run(run())


def test_closing_does_not_wait_until_claudes_logs_are_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The thread that reads them would hold the process, which has no window any more."""
    logs = tmp_path / "claude" / "projects" / "p"
    logs.mkdir(parents=True)
    for n in range(60):
        (logs / f"{n}.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setenv("BRIDGE_CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    read, read_on = [], claude_spend._read_on

    def slowly(path: Path, *more: Any) -> Any:
        read.append(path)
        time.sleep(0.05)
        return read_on(path, *more)

    monkeypatch.setattr(claude_spend, "_read_on", slowly)

    async def run() -> int:
        app, manager, *_ = _setup(tmp_path)
        client = test_utils.TestClient(test_utils.TestServer(app))
        await client.start_server()
        ws = await client.ws_connect("/ws?token=secret-token")
        await ws.send_json({"id": "u", "op": "usage_summary"})
        while not read:
            await asyncio.sleep(0.01)
        ws._response.connection.transport.abort()  # the window goes first
        await client.close()
        await manager.stop_all()
        so_far = len(read)
        await asyncio.sleep(0.3)
        assert len(read) <= so_far + 1
        return so_far

    assert asyncio.run(run()) < 30
