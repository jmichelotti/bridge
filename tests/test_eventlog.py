import asyncio
import json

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


def _filled(path, count, **extra):
    log = EventLog(path)
    for n in range(1, count + 1):
        log.append(Event("title", {"title": f"t{n}", **extra}))
    return path


def _parsed(monkeypatch):
    """How many lines `bridge.eventlog` has parsed since."""
    seen = []
    loads = json.loads

    def counting(raw, *args, **kwargs):
        seen.append(len(raw))
        return loads(raw, *args, **kwargs)

    monkeypatch.setattr("bridge.eventlog.json.loads", counting)
    return seen


def test_opening_a_long_log_looks_only_at_its_end(tmp_path, monkeypatch):
    path = _filled(tmp_path / "events.jsonl", 3000, text="x" * 500)
    seen = _parsed(monkeypatch)
    log = EventLog(path)
    assert log.last_seq == 3000
    assert len(seen) < 300
    seen.clear()
    ends = log.ends(lambda r: r["seq"] == 2990, lambda r: r["seq"] == 2995)
    assert [r["seq"] for r in ends] == [1, *range(2990, 3001)]
    assert len(seen) < 300


def test_the_first_read_looks_at_each_line_once(tmp_path, monkeypatch):
    path = _filled(tmp_path / "events.jsonl", 2000, text="x" * 500)
    log = EventLog(path)
    seen = _parsed(monkeypatch)
    assert len(log.read()) == 2000
    assert len(seen) == 2000


def test_ends_gives_everything_when_a_record_is_not_there(tmp_path):
    log = EventLog(_filled(tmp_path / "events.jsonl", 5))
    assert [r["seq"] for r in log.ends(lambda _r: False)] == [1, 2, 3, 4, 5]
    assert [r["seq"] for r in log.ends(lambda r: r["seq"] == 1)] == [1, 2, 3, 4, 5]
    assert [r["seq"] for r in log.ends()] == [1, 5]
    assert EventLog(tmp_path / "none.jsonl").ends(lambda _r: True) == []


def test_ends_puts_a_long_last_line_together(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    log.append(Event("title", {"title": "a"}))
    log.append(Event("tool_updated", {"output": "é" * 700_000}))
    log = EventLog(log.path)
    assert log.last_seq == 2
    assert [len(r["data"].get("output", "")) for r in log.ends(lambda r: r["seq"] == 2)] == [0, 700_000]


def _whole_scan(raw):
    """What is left of a file that is read from its start up to the first line that is no record."""
    kept, at = [], 0
    for line in raw.splitlines(keepends=True):
        if line.strip():
            try:
                rec = json.loads(line.decode("utf-8"))
                if not isinstance(rec, dict) or not isinstance(rec.get("seq"), int):
                    break
            except ValueError:
                break
            kept.append(rec)
        at += len(line)
    left = raw[:at]
    return kept, left if not left or left.endswith(b"\n") else left + b"\n"


@pytest.mark.parametrize("first", ["read", "append", "subscribe"])
@pytest.mark.parametrize("size", [3, 900])  # all of it within the end that is looked at, and far more than that
@pytest.mark.parametrize(
    "harm",
    [
        lambda raw, mid: raw,
        lambda raw, mid: raw[:-1],  # whole, only the line's end is missing
        lambda raw, mid: raw[:-30],  # torn
        lambda raw, mid: raw + b"\0" * 5000,  # room made on the disk and never written
        lambda raw, mid: raw + b"\0" * 5000 + b"\n",
        lambda raw, mid: raw + b"[1]\n",
        lambda raw, mid: raw + b"\n\n",
        lambda raw, mid: raw[:mid] + b"broken\n" + raw[mid:],
        lambda raw, mid: raw[:mid] + b"\n" + raw[mid:],
        lambda raw, mid: b"broken\n" + raw,
        lambda raw, mid: b"\0" * len(raw),
        lambda raw, mid: b"",
    ],
)
def test_a_damaged_log_is_mended_as_by_reading_all_of_it(tmp_path, harm, size, first):
    path = _filled(tmp_path / "events.jsonl", size, text="x" * 200)
    raw = path.read_bytes()
    raw = harm(raw, raw.index(b"\n", len(raw) // 2) + 1)
    path.write_bytes(raw)
    kept, left = _whole_scan(raw)

    log = EventLog(path)
    if first == "read":
        assert log.read() == kept
    elif first == "append":
        assert log.append(Event("title", {"title": "new"}))["seq"] == len(kept) + 1
        assert path.read_bytes().startswith(left)
        assert log.read()[:-1] == kept
        return
    else:

        async def run():
            stream = log.subscribe(1)
            return [await anext(stream) for _ in kept]

        assert asyncio.run(run()) == kept
    assert path.read_bytes() == left
    assert log.last_seq == len(kept)
