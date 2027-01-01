"""The door for a phone, for reading (Task 7): the key file, the port, what is asked and what is pushed."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import test_phone_items
from phone_client import EXAMPLES, Closed, Phone, example, new_key, signature, unlike, write_key_file

from bridge import app as bridge_app
from bridge import phone_door, service, system
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.ledger import Ledger
from bridge.paths import save_settings
from bridge.phone_list import folder_id
from bridge.server import Hooks, build_app, make_manager, serve

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "bridge" / "prices.json"
TESTS = Path(__file__).parent


class Bridge:
    """Bridge in this process, with its door opened as the service opens it."""

    def __init__(self, tmp_path: Path, adapters=None) -> None:
        self.tmp = tmp_path
        self.data = tmp_path / "data"
        self.data.mkdir(exist_ok=True)
        self.adapters = adapters or {"fake": FakeAdapter()}
        self.key = new_key()
        self.keys = write_key_file(tmp_path / "keys", self.key)

    async def __aenter__(self) -> Bridge:
        self.hooks = Hooks()
        ledger = Ledger(self.data / "ledger.sqlite", PRICES)
        self.manager = make_manager(self.data, self.adapters, ledger, self.hooks)
        await self.manager.recover_after_restart()
        self.app = build_app(self.manager, ledger, self.hooks, "page-token", ROOT / "bridge" / "gui", self.data)
        wanted = service.Wanted(self.data, True, False, False, False, None, self.keys)
        self.door = await service._open_door(wanted, self.manager, ledger, self.app, self.hooks)
        assert self.door is not None
        return self

    async def __aexit__(self, *_exc) -> None:
        await self.door.close("quit")
        await self.manager.stop_all()

    async def chat(self, folder: str = "work", **options):
        where = self.tmp / folder
        where.mkdir(exist_ok=True)
        return await self.manager.create(where, next(iter(self.adapters)), options)

    async def save(self, *folders: Path) -> None:
        """Save folders in Bridge's settings, and have the door look at them now rather than in a second."""
        save_settings(self.data, {"saved_folders": [{"path": str(f)} for f in folders]})
        await self.door._look_at_disk()

    async def phone(self, **how) -> Phone:
        return await Phone.connect(self.data, **how)


async def say(session, words: str) -> None:
    await session.send(session.incarnation, [{"type": "text", "text": words}])


async def until(check, timeout: float = 5.0):
    end = asyncio.get_running_loop().time() + timeout
    while not check():
        assert asyncio.get_running_loop().time() < end
        await asyncio.sleep(0.01)


def run(test):
    asyncio.run(asyncio.wait_for(test(), 60))


# ---- the key file and the port ----


def quiet_service(monkeypatch, tmp_path: Path):
    """The service with its chats and its page, and its door opened by the real `_open_door`."""
    data = tmp_path / "data"
    data.mkdir()

    async def opened(keys_path):
        hooks = Hooks()
        ledger = Ledger(data / "ledger.sqlite", PRICES)
        manager = make_manager(data, {"fake": FakeAdapter()}, ledger, hooks)
        web = build_app(manager, ledger, hooks, "t", ROOT / "bridge" / "gui", data)
        return await service._open_door(service.Wanted(data, False, False, False, False, None, keys_path), manager, ledger, web, hooks), manager

    return data, opened


def test_no_key_file_no_port_and_no_phone_json(monkeypatch, tmp_path, caplog):
    data, opened = quiet_service(monkeypatch, tmp_path)
    (data / "phone.json").write_text("{}", encoding="utf-8")  # one that a killed Bridge left

    async def test():
        servers = []
        monkeypatch.setattr(asyncio, "start_server", lambda *a, **k: servers.append(a))
        door, _manager = await opened(None)
        assert door is None and not servers and not (data / "phone.json").exists() and not caplog.records

    run(test)


def test_a_key_file_its_own_user_could_write_is_not_used(monkeypatch, tmp_path, caplog):
    path = write_key_file(tmp_path / "phone-keys")
    assert phone_door.keys_from(path) == []
    assert "not used" in caplog.text
    data, opened = quiet_service(monkeypatch, tmp_path)
    monkeypatch.setattr(system, "phone_keys_path", lambda: path)

    async def test():
        door, _manager = await opened(None)
        assert door is None and not (data / "phone.json").exists()

    run(test)


def test_a_fake_bridge_without_the_flag_has_no_door_and_looks_at_no_file(monkeypatch, tmp_path):
    monkeypatch.setattr(system, "phone_keys_path", lambda: pytest.fail("this computer's file was looked at"))
    monkeypatch.setenv("BRIDGE_PHONE_KEYS", str(write_key_file(tmp_path / "keys")))

    async def test():
        assert await service._open_door(service.Wanted(tmp_path, True, False, False, False, None), None, None, None, None) is None

    run(test)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs a file of the system's that this user cannot write")
def test_a_file_of_the_system_that_nobody_else_writes_may_be_used():
    assert system.could_change(Path("/etc/hosts")) is None


@pytest.mark.parametrize("what", ["the file", "a folder on the way"])
def test_a_file_reached_through_a_link_is_not_used(tmp_path, what):
    system_file = Path(sys.executable).resolve() if os.name == "nt" else Path("/etc/hosts").resolve()
    try:
        if what == "the file":
            path = tmp_path / "keys"
            path.symlink_to(system_file)
        else:
            (tmp_path / "there").symlink_to(system_file.parent, target_is_directory=True)
            path = tmp_path / "there" / system_file.name
    except OSError:
        pytest.skip("Windows: making a link needs a right that this user may not have")
    assert "link" in system.could_change(path)


def windows_table(monkeypatch, allowed):
    """Stands in for what Windows refuses: everything but `allowed`, pairs of a folder and a right."""
    from bridge import system_windows

    monkeypatch.setattr(system_windows, "_denied", lambda path, right: (Path(path), right) not in allowed)


@pytest.mark.skipif(os.name != "nt", reason="Windows' rights")
@pytest.mark.parametrize(
    ("up", "right", "used"),
    [
        (1, 0x2, False),  # the folder of the file takes a new file
        (1, 0x10000, False),  # and may be deleted or renamed
        (2, 0x40, False),  # a higher folder lets what is in it be deleted
        (2, 0x2, True),  # it only takes new files and folders, as C:\\ProgramData does
        (2, 0x4, True),
        (0, 0x2, False),  # the file may be written
        (0, 0x4, False),
    ],
)
def test_on_windows_the_rights_that_would_replace_the_file_count(tmp_path, monkeypatch, up, right, used):
    path = write_key_file(tmp_path / "keys")
    windows_table(monkeypatch, {((path, path.parent, path.parent.parent)[up], right)})
    assert (system.could_change(path) is None) is used


@pytest.mark.skipif(os.name != "nt", reason="Windows' rights")
def test_on_windows_a_file_of_the_system_may_be_used():
    import ctypes

    if ctypes.windll.shell32.IsUserAnAdmin():
        pytest.skip("an administrator can write it")
    assert system.could_change(Path(r"C:\Windows\System32\drivers\etc\hosts")) is None


def test_a_key_file_gives_its_p256_keys_and_names_bad_lines_by_number_only(tmp_path, caplog):
    path = write_key_file(tmp_path / "k")
    path.write_text(path.read_text(encoding="utf-8") + "ssh-ed25519 AAAAC3secretish x\necdsa-sha2-nistp256 notbase64!\n", encoding="utf-8")
    assert len(phone_door.keys_from(path, guarded=False)) == 1
    assert "Line 4" in caplog.text and "Line 5" in caplog.text and "secretish" not in caplog.text
    path.write_bytes(b"#" * (65 * 1024))
    assert phone_door.keys_from(path, guarded=False) == []


def test_another_file_only_with_fake(tmp_path):
    with pytest.raises(SystemExit):
        bridge_app._parse_args(["--phone-keys", "k"])
    args = bridge_app._parse_args(["--fake", "--phone-keys", "k"])
    assert bridge_app._wanted(args, tmp_path).phone_keys == Path("k").resolve()
    again = service._arguments_again(bridge_app._wanted(args, tmp_path))
    assert again[again.index("--phone-keys") + 1] == str(Path("k").resolve())


def test_phone_json_is_written_for_its_user_alone_and_goes_before_the_port(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            path = bridge.data / "phone.json"
            said = json.loads(path.read_text(encoding="utf-8"))
            assert unlike(said, example("phone_json.json")["file"]) is None and len(said["key"]) == 43 and len(said["run"]) == 32
            if os.name != "nt":
                assert path.stat().st_mode & 0o777 == 0o600
            phone = await bridge.phone()
            await phone.ask("hello")
            server = bridge.door._server
            gone_first = []
            closing = server.close
            server.close = lambda: (gone_first.append(not path.exists()), closing())
            await bridge.door.close("restart")
            assert gone_first == [True]
            assert await phone.read() == {"push": "closing", "why": "restart"}
            await phone.closed()

    run(test)


def test_the_wrong_key_no_key_and_the_pages_token_do_not_open_the_door(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_door, "FIRST_LINE_S", 0.3)

    async def test():
        async with Bridge(tmp_path) as bridge:
            port = json.loads((bridge.data / "phone.json").read_text(encoding="utf-8"))["port"]
            hello = b'{"id":1,"op":"hello","args":{}}\n'
            for first in (b'{"key":"wrong"}\n', b'{"key":"page-token"}\n', b'{"key":5}\n', b"[]\n", b"\xff\n", b"", b"x" * 2000 + b"\n", b'{"key":"' + b"a" * 1100):
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.write(first + hello)
                try:
                    assert await asyncio.wait_for(reader.read(), 3) == b"", first
                except ConnectionError:
                    pass
                writer.close()

    run(test)


def test_no_more_than_16_connections_wait_to_give_the_key(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            port = json.loads((bridge.data / "phone.json").read_text(encoding="utf-8"))["port"]
            waiting = [await asyncio.open_connection("127.0.0.1", port) for _ in range(16)]
            await until(lambda: len(bridge.door._unproven) == 16)
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            assert await asyncio.wait_for(reader.read(), 2) == b""
            for _reader, each in [*waiting, (reader, writer)]:
                each.close()

    run(test)


def test_a_web_page_that_speaks_http_to_the_port_gets_nothing(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            port = json.loads((bridge.data / "phone.json").read_text(encoding="utf-8"))["port"]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(b"POST / HTTP/1.1\r\nHost: localhost\r\nContent-Length: 0\r\n\r\n")
            try:
                assert await asyncio.wait_for(reader.read(), 3) == b""
            except ConnectionError:
                pass
            writer.close()
            assert bridge.door._viewer is None

    run(test)


def test_a_new_connection_takes_the_place_of_the_one_before(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            old = await bridge.phone()
            await old.ask("list")
            new = await bridge.phone()
            assert (await new.ask("hello"))["run"] == bridge.door.run
            assert await old.closed() == b""
            await bridge.chat()
            await new.ask("list")
            with pytest.raises(Closed):
                await old.read()

    run(test)


def test_a_connection_that_gave_the_key_while_the_door_closes_is_no_viewer(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            await bridge.door._turn.acquire()  # a line is being answered
            phone = await bridge.phone()
            await until(lambda: bridge.door._turn._waiters)
            await bridge.door.close("quit")
            bridge.door._turn.release()
            assert await phone.closed() == b""
            assert bridge.door._viewer is None

    run(test)


def test_a_port_is_closed_again_when_phone_json_cannot_be_written(monkeypatch, tmp_path):
    data, opened = quiet_service(monkeypatch, tmp_path)
    keys = write_key_file(tmp_path / "keys")
    monkeypatch.setattr(system, "phone_keys_path", lambda: keys)
    monkeypatch.setattr(system, "could_change", lambda _path: None)
    servers = []
    start = asyncio.start_server

    async def started(*a, **k):
        servers.append(await start(*a, **k))
        return servers[-1]

    def full(*_a):
        raise OSError("disk full")

    monkeypatch.setattr(asyncio, "start_server", started)
    monkeypatch.setattr(phone_door.PhoneDoor, "_write_phone_json", full)

    async def test():
        door, _manager = await opened(None)
        assert door is None and len(servers) == 1 and not servers[0].is_serving()

    run(test)


def test_the_commit_is_looked_up_at_the_first_hello_and_kept(tmp_path, monkeypatch):
    asked = []

    async def git(folder, args, **_how):
        asked.append(args)
        return 0, "abc1234"

    monkeypatch.setattr(phone_door, "run_git", git)

    async def test():
        async with Bridge(tmp_path) as bridge:
            phone = await bridge.phone()
            await phone.ask("list")
            assert asked == []
            assert [(await phone.ask("hello"))["bridge"] for _ in range(2)] == ["abc1234", "abc1234"] and len(asked) == 1

    run(test)


def test_the_disk_is_looked_at_in_a_thread_and_the_door_does_not_wait_for_it(tmp_path, monkeypatch):
    import threading

    from bridge import phone_list

    release, where = threading.Event(), []
    read = phone_list.load_settings

    def slow(data):  # as a saved folder on a drive that is away
        where.append(threading.current_thread() is threading.main_thread())
        release.wait(10)
        return read(data)

    async def test():
        monkeypatch.setattr(phone_list, "load_settings", slow)
        began = time.monotonic()
        async with Bridge(tmp_path) as bridge:
            assert time.monotonic() - began < 5
            phone = await bridge.phone()
            await phone.send({"id": 1, "op": "list", "args": {}})
            await asyncio.sleep(0.1)  # Bridge's loop goes on meanwhile
            release.set()
            said = await phone.read()
            assert said["ok"] and said["result"]["folders"] == []
            await phone.ask("tools")
        assert where and not any(where)

    run(test)


def test_a_folder_on_a_drive_that_is_away_does_not_keep_the_list_back(tmp_path, monkeypatch):
    import threading

    from bridge import phone_list

    release, isdir = threading.Event(), os.path.isdir

    def slow(path):
        if Path(path) == away:
            release.wait(10)
        return isdir(path)

    away, data = tmp_path / "away", tmp_path / "data"
    away.mkdir()
    data.mkdir()
    save_settings(data, {"saved_folders": [{"path": str(away)}]})
    monkeypatch.setattr(phone_list.os.path, "isdir", slow)
    monkeypatch.setattr(phone_door, "_FIRST_LOOK_S", 0.05)

    async def test():
        async with Bridge(tmp_path) as bridge:
            phone = await bridge.phone()
            began = time.monotonic()
            assert [f["saved"] for f in (await phone.ask("list"))["folders"]] == [False]
            assert time.monotonic() - began < 3
            release.set()
            assert [f["saved"] for f in (await phone.push("list"))["folders"]] == [True]

    try:
        run(test)
    finally:
        release.set()


def test_no_further_line_is_read_while_too_much_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_door, "WAITING_BYTES", 10)

    async def test():
        async with Bridge(tmp_path) as bridge:
            phone = await bridge.phone()
            await phone.ask("leave", chat="x")
            viewer = bridge.door._viewer
            viewer.writing.cancel()  # as if the connection took nothing
            await asyncio.sleep(0.01)
            await phone.send(*({"id": i, "op": "hello", "args": {}} for i in (1, 2, 3)))
            async with asyncio.timeout(15):
                while len(viewer.outbox) < 1:
                    await asyncio.sleep(0.01)
            await asyncio.sleep(0.3)  # a line read wrongly would be answered by then
            assert len(viewer.outbox) == 1
            viewer.writing = asyncio.create_task(viewer.write())
            assert [(await phone.read())["id"] for _ in range(3)] == [1, 2, 3]

    run(test)


# ---- lines and answers ----


def test_a_line_that_is_no_request_is_answered_and_one_too_long_closes(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            phone = await bridge.phone()
            for line in (b"nonsense\n", b"[1]\n", b'{"id":1}\n', b'{"op":"hello"}\n', b'{"id":1,"op":"chat","args":[]}\n', b'{"id":1,"op":"chat","args":{}}\n'):
                await phone.send(line)
                said = await phone.read()
                assert said["ok"] is False and said["error"]["code"] == "bad_request", line
            for op in ("triage", "backlog"):
                assert (await phone.answer(op))["error"] == {"code": "unknown_op", "words": f"This Bridge does not take {op}."}
            assert (await phone.answer("chat", chat="nobody"))["error"]["code"] == "not_here"
            assert (await phone.ask("hello"))["can"] == [
                "hello", "list", "tools", "chat", "older", "leave", "detail", "usage", "outcome", "seen",
                "act", "start", "send", "answer", "interrupt", "stop", "set", "notify", "queued", "rename",
            ]
            assert await phone.ask("outcome", action_id="x") == {"state": "not_here"}
            await phone.send(b"x" * (1024 * 1024 + 10) + b"\n")
            await phone.closed()

    run(test)


def test_what_goes_wrong_is_internal_and_says_nothing_of_it(tmp_path, caplog):
    async def test():
        async with Bridge(tmp_path) as bridge:

            def broken():
                raise OSError(f"cannot read {tmp_path}")

            bridge.door._list.folders = broken
            phone = await bridge.phone()
            said = await phone.answer("list")
            assert said["error"] == {"code": "internal", "words": "Bridge could not answer that."}
            assert (await phone.ask("hello"))["version"] == 1
            assert "cannot read" in caplog.text

    run(test)


def test_an_error_in_the_door_does_not_reach_the_chat(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:

            def broken(*_a):
                raise RuntimeError("door")

            bridge.door._list.on_record = broken
            session = await bridge.chat()
            await say(session, "hi")
            await until(lambda: session.state == "idle" and session.unseen_done)

    run(test)


# ---- the list and a chat ----


def test_a_missed_push_shows_in_the_counts(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            phone = await bridge.phone()
            read = await phone.ask("list")
            first = read["count"]
            session = await bridge.chat()
            one = await phone.push("list")
            assert (one["after"], one["count"]) == (first, first + 1)
            session.rename("Another name")
            count = one["count"]
            while True:
                nxt = await phone.push("list", after=count)
                assert nxt["after"] == count and nxt["count"] == count + 1
                count = nxt["count"]
                if nxt["chats"][0]["title"] == "Another name":
                    assert "folders" not in nxt
                    break
            await bridge.manager.delete_session(session.session_id)
            while (gone := await phone.push("list"))["gone"] != [session.session_id]:
                pass
            assert gone["folders"] == []
            assert (await phone.ask("list"))["count"] == gone["count"]

    run(test)


def test_pushes_of_one_thing_come_no_sooner_than_a_quarter_of_a_second_apart(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await phone.ask("chat", chat=session.session_id)
            began = time.monotonic()
            await say(session, "long")  # forty pieces, one each 0.05 s
            came = []
            while not came or session.state == "working":
                came.append(time.monotonic() - began)
                await phone.push("chat")
            assert 1 < len(came) <= (time.monotonic() - began) / 0.25 + 2

    run(test)


def test_a_viewer_that_joins_while_a_text_grows_misses_and_doubles_nothing(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            await say(session, "long")
            await asyncio.sleep(0.5)
            phone = await bridge.phone()
            read = await phone.ask("chat", chat=session.session_id)
            held = {item["id"]: item for item in read["items"]}
            count = read["count"]
            want = "".join(f"chunk {i + 1} " for i in range(40))
            while True:
                push = await phone.push("chat")
                assert push["after"] == count
                count = push["count"]
                for item in push["items"]:
                    held[item["id"]] = item
                for grow in push["grow"]:
                    assert len(held[grow["id"]]["text"]) == grow["at"]
                    held[grow["id"]] = {**held[grow["id"]], "text": held[grow["id"]]["text"] + grow["add"]}
                texts = [i for i in held.values() if i["kind"] == "text"]
                if texts and texts[0]["done"]:
                    break
            assert [t["text"] for t in texts] == [want]

    run(test)


def test_a_chat_is_read_with_its_cards_and_what_waits(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            read = await phone.ask("chat", chat=session.session_id)
            assert read["cards"] == [] and read["queued"] is None and read["chat"]["id"] == session.session_id

            await say(session, "perm")
            push = await phone.push("chat")
            while "cards" not in push:
                push = await phone.push("chat")
            (card,) = push["cards"]
            assert card["hash"] == hashlib.sha256(card["text"].encode("utf-8")).hexdigest()
            said = json.loads(card["text"])
            assert said["kind"] == "permission" and said["tool"] == "Fake adapter" and said["deny_note"] is True
            assert {"label": "command", "text": "git push origin main", "style": "code"} in said["fields"]
            assert card["answer_by"] == "request" and card["chat"] == session.session_id
            again = await phone.ask("chat", chat=session.session_id)
            assert again["cards"] == [card] and again["chat"]["cards"] == [card["id"]]

            await session.interrupt(session.incarnation)
            await until(lambda: session.state == "idle")
            await say(session, "long")
            await say(session, "next one")
            push = await phone.push("chat")
            while not push.get("queued"):
                push = await phone.push("chat")
            assert push["queued"]["parts"] == [{"kind": "text", "text": "next one"}]
            number = push["queued"]["number"]
            await session.discard_queued(session.incarnation)
            while "queued" not in (push := await phone.push("chat")):
                pass
            assert push["queued"] is None
            await say(session, "another")
            while not (push := await phone.push("chat")).get("queued"):
                pass
            assert push["queued"]["number"] > number
            assert await phone.ask("leave", chat=session.session_id) == {}
            assert bridge.door._viewer.chats == {}

    run(test)


def test_a_card_that_is_too_big_has_no_text_and_no_hash(tmp_path):
    async def test():
        def huge(_fake, turn_id):
            tool = {"name": "Write", "raw": {"content": "é" * 140_000}}
            return Event("request_opened", {"request_id": "r1", "kind": "permission", "answer_by": "request", "tool": tool, "outside_sandbox": False}, turn_id=turn_id)

        async with Bridge(tmp_path, {"fake": FakeAdapter(script={"huge": [huge]}, app_rules=False)}) as bridge:
            session = await bridge.chat()
            await say(session, "huge")
            await until(lambda: session.state == "waiting")
            phone = await bridge.phone()
            (card,) = (await phone.ask("chat", chat=session.session_id))["cards"]
            assert (card["text"], card["hash"]) == (None, None) and card["id"] == "r1"
            assert unlike(card, example("card_too_big.json")["card"]) is None
            # The window still answers it.
            (record,) = [r["data"] for r in session.log.read() if r["kind"] == "request_opened"]
            assert record["card"] is None
            await session.answer(session.incarnation, "r1", record["input_hash"], {"allow": True, "note": None})
            assert [r["data"]["outcome"] for r in session.log.read() if r["kind"] == "request_closed"] == ["allowed"]

    run(test)


def test_a_cards_text_is_the_same_bytes_at_every_push(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter(app_rules=False)}) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await say(session, "perm")
            await until(lambda: session.state == "waiting")
            (card,) = (await phone.ask("chat", chat=session.session_id))["cards"]
            (record,) = [r["data"] for r in session.log.read() if r["kind"] == "request_opened"]
            assert (card["text"], card["hash"]) == (record["card"], record["card_hash"])
            session.title = "another title"  # a change of the chat is not a change of the card
            session.note("helper_rule", {"request_id": "x"})
            (again,) = (await phone.ask("chat", chat=session.session_id))["cards"]
            assert again == card

    run(test)


def test_older_pages_change_too_once_the_viewer_holds_them(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            session._append(Event("tool_started", {"tool_id": "long", "name": "Bash", "title": "Bash", "shape": "command", "input": {"command": "sleep"}}))
            for i in range(120):
                session._append(Event("user_message", {"blocks": [{"type": "text", "text": str(i)}]}))
            phone = await bridge.phone()
            read = await phone.ask("chat", chat=session.session_id)
            assert len(read["items"]) == 80 and read["older"]
            older = await phone.ask("older", chat=session.session_id, before=read["older"])
            assert older["older"] is None and older["items"][0]["state"] == "running"
            session._append(Event("tool_updated", {"tool_id": "long", "status": "done", "output": "slept"}))
            push = await phone.push("chat")
            assert [(i["id"], i["state"]) for i in push["items"]] == [(older["items"][0]["id"], "done")]
            detail = await phone.ask("detail", chat=session.session_id, item=older["items"][0]["id"], which="output")
            assert detail == {"text": "slept", "cut": False}
            for item, which in (("i99999", "text"), (older["items"][0]["id"], "text")):
                assert (await phone.answer("detail", chat=session.session_id, item=item, which=which))["error"]["code"] == "not_here"
            assert (await phone.answer("older", chat=session.session_id, before="x"))["error"]["code"] == "bad_request"

    run(test)


def test_detail_is_cut_at_a_megabyte_and_says_so(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            record = session._append(Event("text", {"text": "é" * (1024 * 1024), "message_id": "m"}))
            session._append(Event("text", {"text": "tail", "message_id": "m"}))
            phone = await bridge.phone()
            said = await phone.ask("detail", chat=session.session_id, item=f"i{record['seq']}", which="text")
            assert said["cut"] is True and len(said["text"].encode()) == 1024 * 1024
            session._append(Event("tool_started", {"tool_id": "c", "name": "x", "shape": "other", "input": {"a": "\x01" * 900_000}}))
            item = (await phone.ask("chat", chat=session.session_id))["items"][-1]["id"]
            said = await phone.ask("detail", chat=session.session_id, item=item, which="input")
            assert said["cut"] is True and max(phone.sizes) <= 4 * 1024 * 1024

    run(test)


def test_a_slow_viewer_is_told_to_read_again():
    def lines(box):
        out = []
        while (line := box.take()) is not None:
            out.append(json.loads(line))
        return out

    box = phone_door.Outbox()
    box.answer(b'{"id":1}\n')
    for i in range(200):
        box.push(b'{"push":"list"}\n', "list")
    box.push(b'{"push":"chat"}\n', "abc")
    box.push(b'{"push":"list"}\n', "list")  # nothing about what was lost until it is read anew
    box.answer(b'{"id":2}\n')
    assert lines(box) == [{"id": 1}, {"push": "again", "what": "list"}, {"push": "again", "what": "chat", "chat": "abc"}, {"id": 2}]
    box.stale.discard("abc")
    box.push(b'{"push":"chat"}\n', "abc")
    assert lines(box) == [{"push": "chat"}]
    big = b'"' + b"x" * (1024 * 1024) + b'"\n'
    box.push(big, "abc")
    box.push(big, "abc")
    assert lines(box) == [{"push": "again", "what": "chat", "chat": "abc"}]


def test_a_viewer_that_does_not_read_is_told_to_read_again(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_door, "PACE_S", 0.0)
    monkeypatch.setattr(phone_door, "PUSHES", 3)

    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()
            await phone.ask("chat", chat=session.session_id)
            viewer = bridge.door._viewer
            viewer.writing.cancel()  # as if the connection took nothing
            for i in range(10):
                session._append(Event("user_message", {"blocks": [{"type": "text", "text": str(i)}]}))
                await asyncio.sleep(0.01)
            assert viewer.outbox.stale == {session.session_id}
            viewer.writing = asyncio.create_task(viewer.write())
            assert await phone.push("again") == {"push": "again", "what": "chat", "chat": session.session_id}
            read = await phone.ask("chat", chat=session.session_id)
            assert len(read["items"]) == 10 and viewer.outbox.stale == set()
            session._append(Event("user_message", {"blocks": [{"type": "text", "text": "more"}]}))
            assert (await phone.push("chat"))["after"] == read["count"]

    run(test)


def test_alive_carries_run_and_counts(tmp_path):
    async def test():
        tick = asyncio.Event()

        async def clock(seconds):
            assert seconds == 15
            await tick.wait()
            tick.clear()

        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            bridge.door.sleep = clock
            for task in list(bridge.door._tasks):
                task.cancel()
            bridge.door._tasks = {asyncio.create_task(bridge.door._alive_loop())}
            phone = await bridge.phone()
            await phone.ask("hello")
            tick.set()
            assert await phone.push("alive") == {"push": "alive", "run": bridge.door.run, "chats": {}}
            listed = await phone.ask("list")
            read = await phone.ask("chat", chat=session.session_id)
            tick.set()
            push = await phone.push("alive")
            assert push == {"push": "alive", "run": bridge.door.run, "list": listed["count"], "chats": {session.session_id: read["count"]}}
            assert unlike(push, example("alive.json")["push"]) is None

    run(test)


def test_seen_clears_that_turn_and_no_newer_one(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            await say(session, "hi")
            await until(lambda: session.state == "idle")
            phone = await bridge.phone()
            (listed,) = (await phone.ask("list"))["chats"]
            first = listed["unseen"]
            assert first
            await say(session, "again")
            await until(lambda: session.state == "idle")
            assert await phone.ask("seen", chat=session.session_id, turn=first) == {"cleared": False}
            assert session.unseen_done
            (listed,) = (await phone.ask("list"))["chats"]
            assert await phone.ask("seen", chat=session.session_id, turn=listed["unseen"]) == {"cleared": True}
            assert not session.unseen_done and bridge.manager.summaries()[0]["unseen_done"] is False
            while (await phone.push("list"))["chats"][0]["unseen"] is not None:
                pass
            assert await phone.ask("seen", chat=session.session_id, turn=listed["unseen"]) == {"cleared": False}

    run(test)


def test_tools_are_asked_again_when_they_change(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_door, "LOOK_S", 0.05)
    loading = ["loading"]

    class Loading(FakeAdapter):
        def ready(self):
            return (loading[0], "Loading its model" if loading[0] == "loading" else None)

    async def test():
        async with Bridge(tmp_path, {"fake": Loading()}) as bridge:
            phone = await bridge.phone()
            assert (await phone.ask("tools"))["tools"][0]["ready"] == {"state": "loading", "says": "Loading its model"}
            loading[0] = "ready"
            assert await phone.push("tools") == example("tools_push.json")["push"]

    run(test)


# ---- all of it ----

_READS = ("hello", "list", "tools", "chat", "older", "leave", "detail", "usage", "outcome", "seen", "act", "start", "send", "answer", "interrupt", "stop", "set", "notify", "queued", "rename")


def contents(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_the_reading_key_changes_nothing_else(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            await say(session, "hi")
            await until(lambda: session.state == "idle")
            await say(session, "perm")
            await until(lambda: session.state == "waiting")
            phone = await bridge.phone()
            before, standing = contents(bridge.data), (session.state, session.incarnation, session.unseen_done, dict(session.options), session.title)
            args = {"chat": session.session_id, "before": "99.0", "item": "i1", "which": "text", "action_id": "a", "turn": "x", "since": "7d", "signed": "{}", "sig": "", "title": "no"}
            for op in _READS:
                await phone.answer(op, **args)
            assert contents(bridge.data) == before
            assert standing == (session.state, session.incarnation, session.unseen_done, dict(session.options), session.title)

    run(test)


def test_no_path_leaves_the_door(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = tmp_path / "work"
            where.mkdir()
            await bridge.save(where, tmp_path / "gone" / "work")
            session = await bridge.chat()
            phone = await bridge.phone()
            frames = [await phone.answer("list"), await phone.answer("tools")]
            session._append(Event("error", {"message": f"cannot open {where}/x"}))
            session._set_state("failed")
            frames += [await phone.push("list"), await phone.answer("list")]
            text = json.dumps(frames)
            assert str(tmp_path) not in text and json.dumps(str(tmp_path))[1:-1] not in text

    run(test)


def test_every_answer_fits_the_contracts_example(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            where = tmp_path / "work"
            where.mkdir()
            await bridge.save(where)
            session = await bridge.chat(mode="auto")
            await say(session, "edit")
            await until(lambda: session.state in ("idle", "waiting"))
            if session.state == "waiting":
                await session.interrupt(session.incarnation)
                await until(lambda: session.state == "idle")
            await say(session, "hi")
            await until(lambda: session.state == "idle")
            await say(session, "question")
            await until(lambda: session.state == "waiting")
            phone = await bridge.phone()

            def fits(said, name):
                want = example(name)["answer"]["result"]
                if "items" in want:  # one example has not every kind of item
                    every = [i for n in ("chat.json", "older.json") for i in example(n)["answer"]["result"]["items"]]
                    want = {**want, "items": every}
                assert unlike(said, want) is None, name

            fits(await phone.ask("hello"), "hello.json")
            listed = await phone.ask("list")
            fits(listed, "list.json")
            tools = await phone.ask("tools")
            fits(tools, "tools.json")
            read = await phone.ask("chat", chat=session.session_id)
            fits(read, "chat.json")
            fits(await phone.ask("older", chat=session.session_id, before=f"{session.log.last_seq}.0"), "older.json")
            fits(await phone.ask("detail", chat=session.session_id, item=read["items"][0]["id"], which="text"), "detail.json")
            fits(await phone.ask("seen", chat=session.session_id, turn="x"), "seen.json")
            fits(await phone.ask("leave", chat=session.session_id), "leave.json")
            error = await phone.answer("backlog")
            assert unlike(error, example("error.json")["answer"]) is None

    run(test)


def test_every_act_and_outcome_fits_the_contracts_example(tmp_path):
    async def test():
        async with Bridge(tmp_path) as bridge:
            session = await bridge.chat()
            phone = await bridge.phone()

            async def act(name, n, **fields):
                asked = json.loads(example(name)["request"]["args"]["signed"])
                asked["action_id"] = f"8f1c2d3e-4a5b-4c6d-8e7f-{n:012d}"
                asked["args"] |= {"run": bridge.door.run, "chat": session.session_id, "incarnation": session.incarnation} | fields
                text = json.dumps(asked)
                said = await phone.answer("act", signed=text, sig=signature(bridge.key, text))
                assert unlike(said, example(name)["answer"]) is None, name
                return asked["action_id"]

            async def fits_the_push(name, number, state="done"):
                push = await phone.push("outcome", action_id=number)
                assert unlike(push, example(name)["push"]) is None, (name, push)
                assert push["state"] == state, push
                return push

            await fits_the_push("act_rename.json", await act("act_rename.json", 1))
            done = await act("act_send.json", 2)
            await fits_the_push("act_send.json", done)
            await until(lambda: session.state == "idle")
            await say(session, "long")
            await say(session, "waits")
            refused = await act("act_send_queue_taken.json", 3)
            await fits_the_push("act_send_queue_taken.json", refused, "refused")
            number = session.queue_number
            await fits_the_push("act_queued_discard.json", await act("act_queued_discard.json", 4, number=number))
            await fits_the_push("act_interrupt.json", await act("act_interrupt.json", 5))
            await until(lambda: session.state == "idle")
            await fits_the_push("act_stop.json", await act("act_stop.json", 6))

            for name, number in (("outcome_done.json", done), ("outcome_refused.json", refused), ("outcome_not_here.json", "8f1c2d3e-4a5b-4c6d-8e7f-00000000005b")):
                assert unlike(await phone.ask("outcome", action_id=number), example(name)["answer"]["result"]) is None, name

    run(test)


def test_the_other_acts_and_outcomes_fit_their_examples(tmp_path):
    async def test():
        async with Bridge(tmp_path, {"fake": FakeAdapter(app_rules=False)}) as bridge:
            where = tmp_path / "work"
            where.mkdir()
            await bridge.save(where)
            session = await bridge.chat()
            phone = await bridge.phone()
            seen = set()

            async def act(name, chat=session, state="done", **fields):
                """The example's own act, with this Bridge's run, chat and whatever else is only known now."""
                asked = json.loads(example(name)["request"]["args"]["signed"])
                asked["action_id"] = str(uuid.uuid4())
                here = {"run": bridge.door.run}
                if "chat" in asked["args"]:
                    here |= {"chat": chat.session_id, "incarnation": chat.incarnation}
                asked["args"] |= here | fields
                text = json.dumps(asked)
                said = await phone.answer("act", signed=text, sig=signature(bridge.key, text))
                assert unlike(said, example(name)["answer"]) is None, name
                push = await phone.push("outcome", action_id=asked["action_id"])
                assert unlike(push, example(name)["push"]) is None and push["state"] == state, (name, push)
                seen.add(name)

            async def card(words):
                await until(lambda: session.state == "idle")
                await say(session, words)
                await until(lambda: session.cards())
                (one,) = session.cards()
                return {"card": one["id"], "hash": one["hash"]}

            await act("act_answer_allow.json", **await card("perm"))
            await act("act_answer_deny.json", **await card("perm"))
            await act("act_answer_answers.json", **await card("question"), answer={"kind": "answers", "answers": {"q1": ["main"]}})
            await act("act_answer_approve.json", **await card("plan"))
            await act("act_answer_send_back.json", **await card("plan"))
            await until(lambda: session.state == "idle")
            await act("act_set.json")
            await act("act_set_ask_more.json")
            session.set_notify(True, False)  # what the example says stood there
            await act("act_notify.json")
            session.set_notify(False, False)

            for name in ("act_queued_send.json", "act_queued_replace.json"):
                await until(lambda: session.state == "idle")
                await say(session, "long")
                await say(session, "waits")
                await act(name, number=session.queue_number)
                await session.interrupt(session.incarnation)
                await until(lambda: session.state == "idle")
                await session.discard_queued(session.incarnation)

            await say(session, "msgplan")
            await until(lambda: session.state == "waiting")
            await act("act_send_past_a_card.json", cards=[{"id": c["id"], "hash": c["hash"]} for c in session.cards()])

            new = {"folder": folder_id(where), "tool": "fake", "options": {}}
            await act("act_start.json", **new)
            await act("act_start_ask_more.json", **new)
            await act("act_start_empty.json", **new)

            other = json.loads(example("act_other_run.json")["request"]["args"]["signed"])
            text = json.dumps(other)
            said = await phone.answer("act", signed=text, sig=signature(bridge.key, text))
            assert said["error"] == example("act_other_run.json")["answer"]["error"]

            every = {p.name for p in EXAMPLES.glob("act_*.json")}
            elsewhere = {"act_rename.json", "act_send.json", "act_send_queue_taken.json", "act_queued_discard.json", "act_interrupt.json", "act_stop.json"}
            assert every - seen - elsewhere == {"act_other_run.json"}

            # One that is taken and not done, and one that a Bridge never ended.
            record = bridge.door._acts.record
            record.take("8f1c2d3e-4a5b-4c6d-8e7f-00000000005c", "stop", None)
            record.recover()
            record.take("8f1c2d3e-4a5b-4c6d-8e7f-00000000005a", "stop", None)
            for name, number in (("outcome_unknown.json", "c"), ("outcome_taken.json", "a")):
                got = await phone.ask("outcome", action_id=f"8f1c2d3e-4a5b-4c6d-8e7f-00000000005{number}")
                assert unlike(got, example(name)["answer"]["result"]) is None, name
                assert got["state"] == example(name)["answer"]["result"]["state"]

    run(test)


def test_a_tool_that_does_not_say_what_it_offers_is_not_asked_again_and_again(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(phone_door, "LOOK_S", 0.02)
    asked = []

    async def probe(tool):
        asked.append(tool)
        raise RuntimeError("no answer")

    async def test():
        async with Bridge(tmp_path) as bridge:
            monkeypatch.setattr(bridge.manager, "probe", probe)
            monkeypatch.setattr(bridge.door._list, "_ready", lambda _tool: ("ready", None))
            phone = await bridge.phone()
            await phone.ask("list")
            await asyncio.sleep(0.2)
            assert asked == []  # only for a phone that has asked for the tools
            await phone.ask("tools")
            await asyncio.sleep(0.3)
            assert asked == ["fake"]

    run(test)
    assert "could not learn what fake offers" in caplog.text


# ---- the made-up tool ----


def test_acme_is_listed_and_loads_with_its_words(tmp_path):
    data, keys = tmp_path / "data", write_key_file(tmp_path / "keys")
    command = [sys.executable, str(TESTS / "acme_tool.py"), "--background", "--data-dir", str(data), "--phone-keys", str(keys)]
    with (tmp_path / "out.txt").open("wb") as out:
        process = subprocess.Popen(command, cwd=ROOT, stdout=out, stderr=out)
    try:
        end = time.monotonic() + 30
        while not (data / "phone.json").exists():
            assert process.poll() is None and time.monotonic() < end, (tmp_path / "out.txt").read_text(errors="replace")
            time.sleep(0.05)

        async def test():
            phone = await Phone.connect(data)
            tools = (await phone.ask("tools"))["tools"]
            acme = next(t for t in tools if t["id"] == "acme")
            assert (acme["name"], acme["short"], acme["costs"]) == ("Acme Coder", "AC", {"kind": "nothing", "words": "Costs nothing"})
            assert acme["ready"] == {"state": "loading", "says": "Loading its model"} and acme["ask_more"] is None
            assert acme["options"] == []  # it was never used here, and is not asked before it is ready
            while not acme["options"]:  # then Bridge asks it by itself, and there is no chat for that
                assert await phone.push("tools", timeout=15) == {"push": "tools"}
                acme = next(t for t in (await phone.ask("tools"))["tools"] if t["id"] == "acme")
            assert acme["ready"]["state"] == "ready"
            assert [(o["name"], [c["label"] for c in o["choices"]]) for o in acme["options"]] == [("model", ["Acme One"])]
            assert (await phone.ask("list"))["chats"] == []
            phone.close()

        asyncio.run(test())
    finally:
        subprocess.run([sys.executable, "-m", "bridge.app", "--quit", "--anyway", "--data-dir", str(data)], cwd=ROOT, capture_output=True, timeout=60)
        try:
            process.wait(20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    assert not (data / "phone.json").exists()
