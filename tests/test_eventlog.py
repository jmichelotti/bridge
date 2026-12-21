import asyncio

import pytest

from bridge.eventlog import EventLog, GapError
from bridge.events import Event


def test_append_numbers_from_one_and_survives_reopen(tmp_path):
    log = EventLog(tmp_path / "s" / "events.jsonl")
    assert log.last_seq == 0
    assert log.append(Event("title", {"title": "a"}))["seq"] == 1
    assert log.last_seq == 1
    reopened = EventLog(tmp_path / "s" / "events.jsonl")
    assert reopened.last_seq == 1
    assert reopened.append(Event("title", {"title": "b"}))["seq"] == 2
    assert [r["data"]["title"] for r in reopened.read()] == ["a", "b"]


def test_large_record_round_trips(tmp_path):  # Review Focus 5
    log = EventLog(tmp_path / "events.jsonl")
    payload = "x" * (20 * 1024 * 1024)
    log.append(
        Event("tool_updated", {"tool_id": "t", "status": "done", "output": payload})
    )
    records = log.read()
    assert len(records) == 1
    assert len(records[0]["data"]["output"]) == 20 * 1024 * 1024


def test_subscribe_replays_then_follows(tmp_path):
    async def run():
        log = EventLog(tmp_path / "events.jsonl")
        log.append(Event("title", {"title": "one"}))
        log.append(Event("title", {"title": "two"}))

        seen = []

        async def consume():
            async for rec in log.subscribe(2):
                seen.append(rec)
                if len(seen) == 2:
                    break

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.02)
        log.append(Event("title", {"title": "three"}))
        await asyncio.wait_for(task, timeout=2.0)
        assert [r["seq"] for r in seen] == [2, 3]
        assert [r["data"]["title"] for r in seen] == ["two", "three"]

    asyncio.run(run())


def test_subscribe_past_end_is_a_gap(tmp_path):
    async def run():
        log = EventLog(tmp_path / "events.jsonl")
        log.append(Event("title", {"title": "one"}))
        log.append(Event("title", {"title": "two"}))
        with pytest.raises(GapError):
            async for _ in log.subscribe(5):
                pass

    asyncio.run(run())


def test_truncated_last_line_is_ignored_on_reopen(tmp_path):
    path = tmp_path / "events.jsonl"
    log = EventLog(path)
    log.append(Event("title", {"title": "one"}))
    log.append(Event("title", {"title": "two"}))

    # Simulate a crash mid-write on line 3
    with path.open("a", encoding="utf-8") as f:
        f.write('{"seq": 3, "ts": 123.0, "kind": "title", "data": {"title": "half')

    reopened = EventLog(path)
    assert reopened.last_seq == 2
    assert [r["seq"] for r in reopened.read()] == [1, 2]
    rec3 = reopened.append(Event("title", {"title": "three"}))
    assert rec3["seq"] == 3
    assert [r["data"]["title"] for r in reopened.read()] == ["one", "two", "three"]
