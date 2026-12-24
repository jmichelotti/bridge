"""Text typed into a chat and not sent yet outlives the page, the window and Bridge itself (ON-040)."""

from __future__ import annotations

import asyncio

from aiohttp import test_utils

from bridge.unsent import MAX_CHARS, Unsent
from tests.test_server import _setup, _ws_call


def test_it_is_there_again_after_a_restart(tmp_path):
    path = tmp_path / "unsent.json"
    unsent = Unsent(path)
    unsent.keep("chat-1", "half a thought\n  and a second line ü")
    unsent.keep("new:0", "a new one")
    again = Unsent(path)
    assert again.texts({"chat-1"}) == {"chat-1": "half a thought\n  and a second line ü", "new:0": "a new one"}


def test_sent_or_emptied_text_is_gone(tmp_path):
    path = tmp_path / "unsent.json"
    unsent = Unsent(path)
    unsent.keep("chat-1", "text")
    unsent.keep("chat-1", " \n ")
    assert unsent.texts({"chat-1"}) == {} and Unsent(path).texts({"chat-1"}) == {}


def test_only_chats_that_are_still_there(tmp_path):
    unsent = Unsent(tmp_path / "unsent.json")
    unsent.keep("gone", "text")
    unsent.keep("chat-1", "text")
    assert unsent.texts({"chat-1"}) == {"chat-1": "text"}


def test_a_broken_or_odd_file_is_an_empty_one(tmp_path):
    path = tmp_path / "unsent.json"
    for content in ("{", "[1]", '{"a": 1, "b": "text"}'):
        path.write_text(content, encoding="utf-8")
        assert set(Unsent(path).texts({"a", "b"})) <= {"b"}
    assert Unsent(tmp_path / "no" / "unsent.json").texts({"a"}) == {}


def test_a_very_long_text_is_not_written_at_every_pause(tmp_path):
    unsent = Unsent(tmp_path / "unsent.json")
    unsent.keep("chat-1", "short")
    unsent.keep("chat-1", "x" * (MAX_CHARS + 1))
    assert unsent.texts({"chat-1"}) == {}  # better nothing than an old half of it


def test_a_disk_that_refuses_does_not_stop_the_typing(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    unsent = Unsent(blocked / "unsent.json")
    unsent.keep("chat-1", "text")
    assert unsent.texts({"chat-1"}) == {"chat-1": "text"}  # while Bridge runs it is known all the same


def test_the_page_tells_it_and_gets_it_back(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                made, _ = await _ws_call(ws, "create", "1", folder=str(repo), harness="fake", options={})
                sid = made["result"]["session_id"]
                for n, (key, text) in enumerate(((sid, "to the chat"), ("new:0", "to a new one"))):
                    ok, _ = await _ws_call(ws, "keep_unsent", f"k{n}", key=key, text=text)
                    assert ok["ok"] is True, ok
                for n, (key, text) in enumerate((("no-such-chat", "x"), ("new:zero", "x"), (sid, 5), ("../x", "x"))):
                    refused, _ = await _ws_call(ws, "keep_unsent", f"r{n}", key=key, text=text)
                    assert refused["ok"] is False, (key, text)
                got, _ = await _ws_call(ws, "unsent", "g1")
                assert got["result"] == {"texts": {sid: "to the chat", "new:0": "to a new one"}}
                await _ws_call(ws, "delete_session", "d", session=sid)
                got, _ = await _ws_call(ws, "unsent", "g2")
                assert got["result"] == {"texts": {"new:0": "to a new one"}}
        assert Unsent(data / "unsent.json").texts({sid}) == {"new:0": "to a new one"}
        await manager.stop_all()

    asyncio.run(run())
