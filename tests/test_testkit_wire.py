import asyncio

import pytest

from bridge.testkit.wire import WireLog


def ev(session, seq, kind, data=None, turn_id=None):
    return {
        "type": "event",
        "session": session,
        "record": {"seq": seq, "kind": kind, "data": data or {}, "turn_id": turn_id},
    }


def um(session, seq, text, turn_id):
    return ev(session, seq, "user_message", {"blocks": [{"type": "text", "text": text}]}, turn_id)


def run(coro):
    return asyncio.run(coro)


def test_replayed_records_are_not_new():
    async def go():
        log = WireLog()
        for i in range(1, 6):
            log.feed(um("s", i, "hi", f"t{i}"))
        since = log.snapshot()
        assert since == {"s": 5}
        for i in range(1, 6):
            log.feed(um("s", i, "hi", f"t{i}"))
        with pytest.raises(asyncio.TimeoutError):
            await log.wait_user_message("hi", since, timeout=0.2)
        assert [r["seq"] for r in log.records("s")] == [1, 2, 3, 4, 5]

    run(go())


def test_identical_prompts_matched_in_order():
    async def go():
        log = WireLog()
        log.feed(um("s", 1, "perm", "t1"))
        since1 = {}
        first = await log.wait_user_message("perm", since1, timeout=0.2)
        assert first == ("s", "t1")
        since2 = log.snapshot()
        log.feed(um("s", 2, "perm", "t2"))
        assert await log.wait_user_message("perm", since2, timeout=0.2) == ("s", "t2")
        # a late-arriving match wakes a pending waiter
        since3 = log.snapshot()
        waiter = asyncio.ensure_future(log.wait_user_message("perm", since3, timeout=2))
        await asyncio.sleep(0.01)
        log.feed(um("s", 3, "perm", "t3"))
        assert await waiter == ("s", "t3")

    run(go())


def test_turn_done_before_wait_is_returned():
    async def go():
        log = WireLog()
        log.feed(ev("s", 1, "turn_done", {"ended": "normal"}, "t1"))
        assert await log.wait_turn_done("t1", timeout=0.2) == "normal"

    run(go())


def test_failed_and_interrupted_ended_values():
    async def go():
        log = WireLog()
        log.feed(ev("s", 1, "turn_done", {"ended": "failed"}, "t1"))
        log.feed(ev("s", 2, "turn_done", {"ended": "interrupted"}, "t2"))
        assert await log.wait_turn_done("t1", timeout=0.2) == "failed"
        assert await log.wait_turn_done("t2", timeout=0.2) == "interrupted"
        with pytest.raises(asyncio.TimeoutError):
            await log.wait_turn_done("t3", timeout=0.2)

    run(go())


def test_request_wait_returns_data():
    async def go():
        log = WireLog()
        waiter = asyncio.ensure_future(log.wait_request("t1", timeout=2))
        await asyncio.sleep(0.01)
        log.feed(ev("s", 1, "request_opened", {"request_id": "r1"}, "t1"))
        assert await waiter == {"request_id": "r1"}

    run(go())


def test_new_session_matches_with_empty_snapshot():
    async def go():
        log = WireLog()
        log.feed(um("old", 3, "x", "t0"))
        since = log.snapshot()
        log.feed(um("new", 1, "go", "t1"))
        assert await log.wait_user_message("go", since, timeout=0.2) == ("new", "t1")
        with pytest.raises(asyncio.TimeoutError):
            await log.wait_user_message("go", since, session_id="old", timeout=0.2)

    run(go())


def test_queued_message_resolves_on_dispatch():
    async def go():
        log = WireLog()
        log.feed(um("s", 1, "first", "t1"))
        since = log.snapshot()
        waiter = asyncio.ensure_future(log.wait_user_message("second", since, timeout=2))
        await asyncio.sleep(0.01)
        log.feed(ev("s", 2, "turn_done", {"ended": "normal"}, "t1"))
        assert not waiter.done()
        log.feed(um("s", 3, "second", "t2"))
        assert await waiter == ("s", "t2")

    run(go())


def test_non_event_frames_ignored():
    async def go():
        log = WireLog()
        log.feed({"type": "reply", "id": 1, "ok": True})
        log.feed({"type": "sessions", "sessions": []})
        log.feed({"type": "gap", "session": "s"})
        log.feed({"type": "event", "session": "s"})
        assert log.snapshot() == {}
        assert log.records("s") == []

    run(go())


def test_multi_block_text_concatenated_and_non_text_skipped():
    async def go():
        log = WireLog()
        log.feed(ev("s", 1, "user_message", {"blocks": [
            {"type": "text", "text": "ab"}, {"type": "image", "data": "x"}, {"type": "text", "text": "cd"}]}, "t1"))
        assert await log.wait_user_message("abcd", {}, timeout=0.2) == ("s", "t1")

    run(go())
