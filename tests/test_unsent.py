"""Text typed into a chat and not sent yet outlives the page, the window and Bridge itself (ON-040)."""

from __future__ import annotations

import asyncio
import json

from aiohttp import test_utils

from bridge.unsent import MAX_CHARS, Unsent
from tests.test_server import _setup, _ws_call


def test_it_is_there_again_after_a_restart(tmp_path):
    path = tmp_path / "unsent.json"
    unsent = Unsent(path)
    unsent.keep("chat-1", "half a thought\n  and a second line ü")
    unsent.keep("new:a1b2", "a new one")
    again = Unsent(path)
    assert again.in_chats({"chat-1"}) == {"chat-1": "half a thought\n  and a second line ü"}
    assert again.in_new_chats() == {"new:a1b2": "a new one"}


def test_sent_or_emptied_text_is_gone(tmp_path):
    path = tmp_path / "unsent.json"
    unsent = Unsent(path)
    unsent.keep("chat-1", "text")
    unsent.keep("chat-1", " \n ")
    assert unsent.in_chats({"chat-1"}) == {} and Unsent(path).in_chats({"chat-1"}) == {}


def test_only_chats_that_are_still_there(tmp_path):
    unsent = Unsent(tmp_path / "unsent.json")
    unsent.keep("gone", "text")
    unsent.keep("chat-1", "text")
    assert unsent.in_chats({"chat-1"}) == {"chat-1": "text"}


def test_a_broken_or_odd_file_is_an_empty_one(tmp_path):
    path = tmp_path / "unsent.json"
    for content in ("{", "[1]", '{"a": 1, "b": "text"}'):
        path.write_text(content, encoding="utf-8")
        assert set(Unsent(path).in_chats({"a", "b"})) <= {"b"}
    assert Unsent(tmp_path / "no" / "unsent.json").in_chats({"a"}) == {}


def test_a_very_long_text_is_not_written_at_every_pause(tmp_path):
    unsent = Unsent(tmp_path / "unsent.json")
    unsent.keep("chat-1", "short")
    unsent.keep("chat-1", "x" * (MAX_CHARS + 1))
    assert unsent.in_chats({"chat-1"}) == {}  # better nothing than an old half of it


def test_half_an_emoji_does_not_stop_the_saving(tmp_path):
    """A paste that was cut off can bring one, and UTF-8 has no form for it. All texts share the file."""
    path = tmp_path / "unsent.json"
    unsent = Unsent(path)
    unsent.keep("chat-1", "cut \ud83d")
    unsent.keep("chat-2", "whole \U0001f642")
    assert Unsent(path).in_chats({"chat-1", "chat-2"}) == {"chat-1": "cut \ud83d", "chat-2": "whole \U0001f642"}


def test_a_disk_that_refuses_does_not_stop_the_typing(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    unsent = Unsent(blocked / "unsent.json")
    unsent.keep("chat-1", "text")
    assert unsent.in_chats({"chat-1"}) == {"chat-1": "text"}  # while Bridge runs it is known all the same


def _with_two_pages(tmp_path, scenario):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        app, manager, _ledger, _hooks, data = _setup(tmp_path)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as one:
                made, _ = await _ws_call(one, "create", "c", folder=str(repo), harness="fake", options={})
                await scenario(client, one, made["result"]["session_id"], data)
        await manager.stop_all()

    asyncio.run(run())


async def _texts(ws, n: str, *boxes: str, window: str = "w1") -> dict[str, str]:
    got, _ = await _ws_call(ws, "unsent", n, boxes=list(boxes), window=window)
    return got["result"]["texts"]


def test_the_page_tells_it_and_gets_it_back(tmp_path):
    async def scenario(_client, ws, sid, data):
        for n, (key, text) in enumerate(((sid, "to the chat"), ("new:b0", "to a new one"))):
            ok, _ = await _ws_call(ws, "keep_unsent", f"k{n}", key=key, text=text)
            assert ok["ok"] is True, ok
        for n, (key, text) in enumerate((("no-such-chat", "x"), ("new:", "x"), ("new:../x", "x"), (sid, 5))):
            refused, _ = await _ws_call(ws, "keep_unsent", f"r{n}", key=key, text=text)
            assert refused["ok"] is False, (key, text)
        assert await _texts(ws, "g1", "b0") == {sid: "to the chat", "new:b0": "to a new one"}
        await _ws_call(ws, "delete_session", "d", session=sid)
        assert await _texts(ws, "g2", "b0") == {"new:b0": "to a new one"}
        assert Unsent(data / "unsent.json").in_chats({sid}) == {}

    _with_two_pages(tmp_path, scenario)


def test_two_pages_show_the_same_unsent_text_of_a_chat(tmp_path):
    """The window and an outside browser: what is sent in one must not stay in the other, ready to be sent again."""

    async def scenario(client, one, sid, _data):
        async with client.ws_connect("/ws?token=secret-token") as two:
            await _ws_call(one, "keep_unsent", "k1", key=sid, text="typed in one")
            _, seen = await _ws_call(two, "list", "l1")
            assert {"type": "unsent", "key": sid, "text": "typed in one"} in seen
            await _ws_call(two, "keep_unsent", "k2", key=sid, text="")
            _, seen = await _ws_call(one, "list", "l2")
            assert [f for f in seen if f.get("type") == "unsent"] == [{"type": "unsent", "key": sid, "text": ""}]  # not its own

    _with_two_pages(tmp_path, scenario)


def test_the_text_of_a_new_chat_belongs_to_its_window_until_that_is_gone(tmp_path):
    async def scenario(client, one, _sid, _data):
        assert await _texts(one, "g0", "b0", window="the window") == {}
        await _ws_call(one, "keep_unsent", "k1", key="new:b0", text="in the window")
        async with client.ws_connect("/ws?token=secret-token") as two:
            assert await _texts(two, "g1", "b9", window="a browser") == {}  # a second one does not take it away
            # The same window loaded its page anew, and its old connection is not gone yet.
            async with client.ws_connect("/ws?token=secret-token") as again:
                assert await _texts(again, "t1", "b7", window="the window") == {"new:b0": "in the window"}
                await one.close()
                await asyncio.sleep(0.1)
                assert await _texts(two, "g2", "b9", window="a browser") == {}  # it is still open
            for n in range(50):
                if got := await _texts(two, f"h{n}", "b9", window="a browser"):
                    break
                await asyncio.sleep(0.02)
            assert got == {"new:b0": "in the window"}  # left over: some box has to show it

    _with_two_pages(tmp_path, scenario)


def test_bridge_keeps_for_the_page_what_its_own_storage_loses(tmp_path):
    async def scenario(client, ws, _sid, data):
        async def page(address="/?token=secret-token"):
            return await (await client.get(address)).text()

        (tmp_path / "gui" / "index.html").write_text("<html><head></head><body></body></html>", encoding="utf-8")
        assert "__kept" not in await page()  # nothing yet, so the page is as it is
        history = json.dumps([{"text": "</script><script>alert(1)</script>", "folder": ""}])
        for n, (key, text) in enumerate((("bridge.theme", "paper"), ("bridge.promptHistory", history))):
            ok, _ = await _ws_call(ws, "keep_page", f"k{n}", key=key, text=text)
            assert ok["ok"] is True, ok
        for n, (key, text) in enumerate((("bridge.layout", "{}"), ("other", "x"), ("bridge.theme", 5), ("bridge.promptHistory", "x" * (MAX_CHARS + 1)))):
            refused, _ = await _ws_call(ws, "keep_page", f"r{n}", key=key, text=text)
            assert refused["ok"] is False, (key, text[:20] if isinstance(text, str) else text)

        body = await page()
        assert body.count("<script>") == 1 and body.count("</script>") == 1  # what was typed stays a text
        said = body[body.index("window.__kept = ") + len("window.__kept = ") : body.index(";</script>")]
        assert json.loads(said) == {"bridge.theme": "paper", "bridge.promptHistory": history}
        assert "__kept" not in await page("/") and "__kept" not in await page("/?token=wrong")  # whoever has no key gets the bare page
        assert Unsent(data / "page.json").in_chats({"bridge.theme"}) == {"bridge.theme": "paper"}

    _with_two_pages(tmp_path, scenario)
