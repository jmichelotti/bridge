"""Folders, chats and tools as a phone is told them (Task 7)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest

from bridge import phone_list
from bridge.adapters.fake import FakeAdapter
from bridge.ledger import Ledger
from bridge.paths import save_settings
from bridge.phone_list import PhoneList, folder_id
from bridge.server import Hooks, make_manager

PRICES = Path(__file__).resolve().parents[1] / "bridge" / "prices.json"


def bridge(tmp_path: Path, adapters=None):
    data = tmp_path / "data"
    ledger = Ledger(data / "ledger.sqlite", PRICES)
    manager = make_manager(data, adapters or {"fake": FakeAdapter()}, ledger, Hooks())
    heard = PhoneList(manager, data)

    def _follow(session, record):
        heard.on_record(session, record)

    manager.on_record = _follow
    return data, manager, heard


async def until(check, timeout: float = 5.0):
    end = asyncio.get_running_loop().time() + timeout
    while not check():
        assert asyncio.get_running_loop().time() < end
        await asyncio.sleep(0.01)


def folder(tmp_path: Path, *names: str) -> Path:
    path = tmp_path.joinpath(*names)
    path.mkdir(parents=True, exist_ok=True)
    return path


def saved(data: Path, *folders: Path) -> None:
    save_settings(data, {"saved_folders": [{"path": str(f)} for f in folders]})


def test_two_folders_of_one_name_say_what_they_are_under(tmp_path):
    data, _manager, heard = bridge(tmp_path)
    one, two, three = folder(tmp_path, "dev", "notes"), folder(tmp_path, "old", "notes"), folder(tmp_path, "app")
    saved(data, one, two, three)
    found = heard.folders()
    assert [(f["name"], f["under"], f["saved"]) for f in found] == [("notes", "dev", True), ("notes", "old", True), ("app", None, True)]
    assert found[0]["id"] == folder_id(one) and len(found[0]["id"]) == 16
    assert folder_id(str(one) + "/") == found[0]["id"]


def test_a_chat_whose_folder_or_tool_is_gone_is_listed_and_not_startable(tmp_path):
    async def run():
        data, manager, heard = bridge(tmp_path)
        gone = tmp_path / "gone"
        saved(data, gone)
        chat = data / "sessions" / "abc"
        chat.mkdir(parents=True)
        meta = {"session_id": "abc", "folder": str(gone), "harness": "removed", "options": {"model": "m-1", "mode": "x"}, "title": "Old", "incarnation": 2}
        (chat / "session.json").write_text(json.dumps(meta), encoding="utf-8")
        await manager.recover_after_restart()
        (listed,) = heard.chats()
        assert (listed["tool"], listed["title"], listed["state"], listed["incarnation"]) == ("removed", "Old", "stopped", 2)
        assert listed["model"] == {"value": "m-1", "label": "m-1"} and listed["mode"] == {"value": "x", "label": "x"}
        assert listed["cost"] is None and listed["cards"] == [] and listed["says"] is None
        assert heard.folders() == [{"id": folder_id(gone), "name": "gone", "under": None, "saved": False}]
        tools = heard.tools()
        assert "removed" not in [t["id"] for t in tools["tools"]] and tools["new_chat"] == {}

    asyncio.run(run())


def test_the_list_never_fails_for_one_chat(tmp_path):
    async def run():
        data, manager, heard = bridge(tmp_path)
        where = folder(tmp_path, "w")
        session = await manager.create(where, "fake", {})

        def broken(_session):
            raise OSError("no disk")

        manager.totals = broken
        (listed,) = heard.chats()
        assert listed["cost"] is None and listed["id"] == session.session_id
        await manager.stop_all()

    asyncio.run(run())


def test_a_chat_says_what_it_does_waits_for_and_why_it_failed(tmp_path):
    async def run():
        data, manager, heard = bridge(tmp_path)
        where = folder(tmp_path, "w")
        session = await manager.create(where, "fake", {"mode": "auto"})
        (listed,) = heard.chats()
        assert (listed["state"], listed["says"], listed["since"], listed["ask_more"]) == ("idle", None, None, False)
        assert listed["mode"] == {"value": "auto", "label": "Auto"} and listed["effort"]["label"] == "Medium"

        await session.send(session.incarnation, [{"type": "text", "text": "question"}])
        await until(lambda: session.state == "waiting")
        (listed,) = heard.chats()
        assert listed["says"].startswith("Asks") and listed["since"] and len(listed["cards"]) == 1
        await session.interrupt(session.incarnation)
        await until(lambda: session.state == "idle")

        await session.send(session.incarnation, [{"type": "text", "text": "crash"}])
        await until(lambda: session.state == "failed")
        (listed,) = heard.chats()
        assert "exited unexpectedly" in listed["says"]
        await manager.stop_all()

    asyncio.run(run())


def test_a_helper_is_in_its_chats_helpers_and_not_in_the_list(tmp_path):
    async def run():
        data, manager, heard = bridge(tmp_path)
        where = folder(tmp_path, "w")
        lead = await manager.create(where, "fake", {})
        helper = await manager.create(where, "fake", {"model": "fake-2"}, helper={"lead": lead.session_id, "kind": "folder", "open": True}, parent_session_id=lead.session_id)
        (listed,) = heard.chats()
        assert listed["id"] == lead.session_id
        assert [h["chat"] for h in listed["helpers"]] == [helper.session_id] and set(listed["helpers"][0]) == {"chat", "tool", "model", "state", "says"}
        await manager.stop_all()

    asyncio.run(run())


def test_cost_is_told_in_the_words_of_its_kind_and_unknown_is_never_zero(tmp_path):
    async def run():
        data, manager, heard = bridge(tmp_path)
        session = await manager.create(folder(tmp_path, "w"), "fake", {})

        def cost(**totals):
            manager.totals = lambda _s: {"dollars": None, "unknown_turns": 0, "turns": 1, **totals}
            heard._totals.clear()
            return heard.chats()[0]["cost"]

        assert cost(dollars=4.1) == "$4.10"
        assert cost(dollars=4.1, unknown_turns=2) == "$4.10, and 2 of unknown cost"
        assert cost() is None and cost(dollars=0.0, unknown_turns=1) is None and cost(dollars=0.0, turns=0) is None
        assert cost(dollars=1.0, quota_dollars=2.5) == "$2.50"
        assert cost(dollars=1.0, quota_dollars=None) is None
        await manager.stop_all()

    asyncio.run(run())


def test_a_new_chat_starts_with_what_is_still_offered_and_the_usual_mode(tmp_path):
    async def run():
        data, manager, heard = bridge(tmp_path)
        where = folder(tmp_path, "w")
        saved(data, where)
        session = await manager.create(where, "fake", {"model": "fake-2", "effort": "high", "mode": "plan"})
        assert manager.new_chat(where) == {"tool": "fake", "model": "fake-2", "effort": "high"}
        session.options.update(model="no-more", effort="never")
        preset = manager.new_chat(where)
        offered = {o["name"]: o["value"] for o in manager.cached_options("fake")}
        assert preset == {"tool": "fake", "model": offered["model"], "effort": offered["effort"]}
        told = heard.tools()
        assert told["new_chat"] == {folder_id(where): preset} and told["default_tool"] == "fake"
        (tool,) = told["tools"]
        mode = next(o for o in tool["options"] if o["name"] == "mode")
        assert mode["value"] == "auto" and tool["can"]["files"] is False
        await manager.stop_all()

    asyncio.run(run())


def test_the_disk_is_looked_at_once_and_not_for_each_list(tmp_path, monkeypatch):
    data, _manager, heard = bridge(tmp_path)
    saved(data, folder(tmp_path, "w"))
    heard.disk = heard.look()
    monkeypatch.setattr(phone_list, "load_settings", lambda _data: pytest.fail("settings read again"))
    monkeypatch.setattr(os.path, "isdir", lambda _path: pytest.fail("a folder looked at again"))
    assert heard.folders()[0]["saved"] is True
    assert heard.tools()["new_chat"]


def test_unseen_stands_after_a_restart_with_the_last_turn_that_ended(tmp_path):
    async def test():
        data, manager, _heard = bridge(tmp_path)
        session = await manager.create(folder(tmp_path, "w"), "fake", {})
        await session.send(session.incarnation, [{"type": "text", "text": "hi"}])
        await until(lambda: session.state == "idle" and session.last_turn)
        turn = session.last_turn
        await manager.stop_all()
        _data, again, heard = bridge(tmp_path)
        await again.recover_after_restart()
        again.get(session.session_id).unseen_done = True  # as a report that waits, or a triage, does
        assert heard.chats()[0]["unseen"] == turn

    asyncio.run(test())

