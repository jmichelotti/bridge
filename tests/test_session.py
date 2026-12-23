import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from bridge.adapter import AdapterError
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.manager import Manager
from bridge.session import Refused


def _tb(text: str) -> list[dict]:
    return [{"type": "text", "text": text}]


async def _wait_for(pred, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > deadline:
            raise TimeoutError("Timed out waiting for condition")
        await asyncio.sleep(0.01)


def _make_manager(tmp_path: Path, adapter: FakeAdapter, *, on_turn=None, on_change=None, on_needs_you=None) -> Manager:
    data = tmp_path / "app"
    return Manager(
        data_dir=data,
        adapters={adapter.name: adapter},
        rules_path=data / "rules.json",
        on_turn=on_turn or (lambda s, u: None),
        on_change=on_change or (lambda: None),
        on_needs_you=on_needs_you or (lambda s: None),
    )


def test_send_logs_user_message_before_reply_and_ends_idle(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        turns = []
        mgr = _make_manager(tmp_path, FakeAdapter(), on_turn=lambda s, u: turns.append((s.session_id, u)))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("hello"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))

        recs = session.log.read()
        kinds = [r["kind"] for r in recs]
        assert kinds.index("user_message") < kinds.index("text")
        assert kinds[-1] == "state"
        assert recs[-1]["data"]["state"] == "idle"
        assert len(turns) == 1
        await mgr.stop_all()

    asyncio.run(run())


def test_stale_incarnation_is_refused(tmp_path):  # Review Focus 3
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(repo, "fake", {})
        with pytest.raises(Refused, match="restarted"):
            await session.send(session.incarnation + 99, _tb("hello"))
        await mgr.stop_all()

    asyncio.run(run())


def test_permission_shown_when_ask_and_answer_allows(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=True))
        session = await mgr.create(repo, "fake", {})
        await session.set_approval(session.incarnation, "ask")
        await session.send(session.incarnation, _tb("sandbox"))
        await _wait_for(lambda: session.state == "waiting")

        req_rec = [r for r in session.log.read() if r["kind"] == "request_opened"][-1]
        await session.answer(
            session.incarnation,
            req_rec["data"]["request_id"],
            req_rec["data"]["input_hash"],
            {"allow": True, "note": None},
        )
        await _wait_for(lambda: session.state == "idle")

        recs = session.log.read()
        states = [r["data"]["state"] for r in recs if r["kind"] == "state"]
        assert states[-3:] == ["waiting", "working", "idle"]
        closed = [r for r in recs if r["kind"] == "request_closed"][-1]
        assert closed["data"]["by"] == "operator"
        assert closed["data"]["outcome"] == "allowed"
        await mgr.stop_all()

    asyncio.run(run())


def test_permission_auto_allowed_when_rule_allows(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        edit_path = str(repo / "foo.py")

        async def edit_perm_turn(fake_sess, turn_id):
            ans = await fake_sess._ask_and_wait(
                turn_id,
                {
                    "request_id": "req-edit-1",
                    "kind": "permission",
                    "answer_by": "request",
                    "tool": {
                        "name": "edit_file",
                        "shape": "edit",
                        "path": edit_path,
                        "raw": {"Path": edit_path},
                    },
                    "outside_sandbox": False,
                },
            )
            assert ans == {"allow": True, "note": None}
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"auto_edit": [edit_perm_turn]}, app_rules=True))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("auto_edit"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))

        recs = session.log.read()
        states = [r["data"]["state"] for r in recs if r["kind"] == "state"]
        assert "waiting" not in states
        closed = [r for r in recs if r["kind"] == "request_closed"][-1]
        assert closed["data"]["by"] == "auto"
        assert closed["data"]["outcome"] == "allowed"
        assert closed["data"]["rule"] == "edit inside session folder"
        await mgr.stop_all()

    asyncio.run(run())


def test_permission_never_auto_when_app_rules_false(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("sandbox"))
        await _wait_for(lambda: session.state == "waiting")

        recs = session.log.read()
        assert not any(r["kind"] == "request_closed" for r in recs)
        await mgr.stop_all()

    asyncio.run(run())


def test_git_push_still_asks_under_auto(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=True))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("perm"))
        await _wait_for(lambda: session.state == "waiting")
        assert not any(r["kind"] == "request_closed" for r in session.log.read())
        await mgr.stop_all()

    asyncio.run(run())


def test_question_and_plan_never_auto_answered(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=True))
        s1 = await mgr.create(repo, "fake", {})
        await s1.send(s1.incarnation, _tb("question"))
        await _wait_for(lambda: s1.state == "waiting")
        assert not any(r["kind"] == "request_closed" for r in s1.log.read())

        s2 = await mgr.create(repo, "fake", {})
        await s2.send(s2.incarnation, _tb("plan"))
        await _wait_for(lambda: s2.state == "waiting")
        assert not any(r["kind"] == "request_closed" for r in s2.log.read())
        await mgr.stop_all()

    asyncio.run(run())


def test_send_while_working_is_queued_and_sent_after_normal_turn(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        gate = asyncio.Event()

        async def slow_turn(fake_sess, turn_id):
            await gate.wait()
            return [
                Event("text", {"text": "first done", "message_id": "m1"}, turn_id=turn_id),
                Event("turn_done", {"ended": "normal"}, turn_id=turn_id),
            ]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"slow": [slow_turn]}))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("slow"))
        assert session.state == "working"
        await session.send(session.incarnation, _tb("second"))

        kinds_mid = [r["kind"] for r in session.log.read()]
        assert "queued" in kinds_mid

        gate.set()
        await _wait_for(
            lambda: session.state == "idle"
            and sum(1 for r in session.log.read() if r["kind"] == "turn_done") == 2
        )
        recs = session.log.read()
        unqueued = [r for r in recs if r["kind"] == "unqueued"]
        assert len(unqueued) == 1
        assert unqueued[0]["data"]["reason"] == "sent"
        texts = [r["data"]["text"] for r in recs if r["kind"] == "text"]
        assert "echo: second" in texts
        await mgr.stop_all()

    asyncio.run(run())


def test_queue_not_sent_after_interrupt(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("long"))
        await session.send(session.incarnation, _tb("follow up"))
        await session.interrupt(session.incarnation)
        await _wait_for(lambda: session.state == "idle")
        await asyncio.sleep(0.05)

        recs = session.log.read()
        assert not any(r["kind"] == "unqueued" for r in recs)
        assert sum(1 for r in recs if r["kind"] == "user_message") == 1
        await mgr.stop_all()

    asyncio.run(run())


def test_queue_not_sent_when_turn_ended_on_message_question(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        gate = asyncio.Event()

        async def msgq_turn(fake_sess, turn_id):
            await gate.wait()
            return [
                Event(
                    "request_opened",
                    {
                        "request_id": "mq-1",
                        "kind": "question",
                        "answer_by": "message",
                        "questions": [{"question": "Continue?", "options": [{"label": "Yes"}], "multi": False}],
                        "outside_sandbox": False,
                    },
                    turn_id=turn_id,
                ),
                Event("turn_done", {"ended": "normal"}, turn_id=turn_id),
            ]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"mq": [msgq_turn]}))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("mq"))
        await session.send(session.incarnation, _tb("queued text"))
        gate.set()

        await _wait_for(lambda: session.state == "waiting")
        await asyncio.sleep(0.05)
        recs = session.log.read()
        assert session.state == "waiting"
        assert not any(r["kind"] == "unqueued" for r in recs)
        assert sum(1 for r in recs if r["kind"] == "user_message") == 1
        await mgr.stop_all()

    asyncio.run(run())


def test_typing_answers_a_message_question(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("msgq"))
        await _wait_for(lambda: session.state == "waiting")

        await session.send(session.incarnation, _tb("Yes, go ahead"))
        await _wait_for(
            lambda: session.state == "idle"
            and sum(1 for r in session.log.read() if r["kind"] == "turn_done") == 2
        )
        closed = [r for r in session.log.read() if r["kind"] == "request_closed"]
        assert len(closed) == 1
        assert closed[0]["data"]["outcome"] == "answered"
        assert closed[0]["data"]["by"] == "operator"
        await mgr.stop_all()

    asyncio.run(run())


def test_send_refused_while_request_open(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("perm"))
        await _wait_for(lambda: session.state == "waiting")

        with pytest.raises(Refused, match="Answer the request first"):
            await session.send(session.incarnation, _tb("cannot send now"))
        await mgr.stop_all()

    asyncio.run(run())


def test_adapter_crash_marks_failed_and_closes_requests_as_lost(tmp_path):  # Review Focus 1
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()

        async def crash_with_req(fake_sess, turn_id):
            await fake_sess._emit(
                Event(
                    "request_opened",
                    {
                        "request_id": "req-lost",
                        "kind": "permission",
                        "answer_by": "request",
                        "tool": {"name": "Bash", "shape": "command", "command": "git push", "raw": {}},
                        "outside_sandbox": False,
                    },
                    turn_id=turn_id,
                )
            )
            fake_sess._dead = True
            return [
                Event("error", {"message": "child process died"}, turn_id=turn_id),
                Event("turn_done", {"ended": "failed"}, turn_id=turn_id),
            ]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"die": [crash_with_req]}, app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("die"))
        await _wait_for(lambda: session.state == "failed")

        recs = session.log.read()
        closed = [r for r in recs if r["kind"] == "request_closed"]
        assert len(closed) == 1
        assert closed[0]["data"]["request_id"] == "req-lost"
        assert closed[0]["data"]["outcome"] == "lost"
        assert any(r["kind"] == "error" for r in recs)
        await mgr.stop_all()

    asyncio.run(run())


def test_late_turn_done_from_interrupted_turn_does_not_end_next_turn(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        first_turn_id: list[str] = []
        second_gate = asyncio.Event()

        async def turn1(fake_sess, turn_id):
            first_turn_id.append(turn_id)
            return [Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id)]

        async def turn2(fake_sess, turn_id):
            # Emit a stale/late turn_done carrying turn 1's turn_id while turn 2 is running
            await fake_sess._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=first_turn_id[0]))
            await second_gate.wait()
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"t1": [turn1], "t2": [turn2]}))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("t1"))
        await _wait_for(lambda: session.state == "idle" and len(first_turn_id) == 1)

        await session.send(session.incarnation, _tb("t2"))
        await _wait_for(lambda: sum(1 for r in session.log.read() if r["kind"] == "turn_done") == 2)
        # Late turn_done must NOT have ended turn 2
        assert session.state == "working"

        second_gate.set()
        await _wait_for(lambda: session.state == "idle")
        await mgr.stop_all()

    asyncio.run(run())


def test_request_opened_is_logged_with_input_hash_added(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("perm"))
        await _wait_for(lambda: session.state == "waiting")

        req_recs = [r for r in session.log.read() if r["kind"] == "request_opened"]
        assert len(req_recs) == 1
        assert isinstance(req_recs[0]["data"].get("input_hash"), str)
        assert len(req_recs[0]["data"]["input_hash"]) == 64
        await mgr.stop_all()

    asyncio.run(run())


def test_message_question_mid_turn_keeps_working_then_waits_at_turn_done(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        opened = asyncio.Event()
        finish = asyncio.Event()

        async def mid_msgq(fake_sess, turn_id):
            await fake_sess._emit(
                Event(
                    "request_opened",
                    {
                        "request_id": "mid-mq",
                        "kind": "question",
                        "answer_by": "message",
                        "questions": [{"question": "Pick one", "options": [{"label": "A"}], "multi": False}],
                        "outside_sandbox": False,
                    },
                    turn_id=turn_id,
                )
            )
            opened.set()
            await finish.wait()
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"mid": [mid_msgq]}))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("mid"))
        await asyncio.wait_for(opened.wait(), timeout=2.0)

        # Mid-turn: state MUST still be working, so a send is queued (not sent)
        assert session.state == "working"
        await session.send(session.incarnation, _tb("queued mid-turn"))
        assert any(r["kind"] == "queued" for r in session.log.read())

        finish.set()
        await _wait_for(lambda: session.state == "waiting")
        # Queue stays queued because turn ended on a message question
        assert not any(r["kind"] == "unqueued" for r in session.log.read())
        await mgr.stop_all()

    asyncio.run(run())


def test_interrupt_closes_open_requests_as_lost(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("perm"))
        await _wait_for(lambda: session.state == "waiting")

        await session.interrupt(session.incarnation)
        await _wait_for(lambda: session.state == "idle")

        closed = [r for r in session.log.read() if r["kind"] == "request_closed"]
        assert len(closed) == 1
        assert closed[0]["data"]["outcome"] == "lost"
        await mgr.stop_all()

    asyncio.run(run())


def test_harness_withdrawn_request_leaves_waiting(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("withdraw"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))

        recs = session.log.read()
        states = [r["data"]["state"] for r in recs if r["kind"] == "state"]
        assert "waiting" in states
        assert states[-2:] == ["working", "idle"]
        closed = [r for r in recs if r["kind"] == "request_closed"]
        assert len(closed) == 1
        assert closed[0]["data"]["outcome"] == "lost"
        assert closed[0]["data"]["by"] == "auto"
        await mgr.stop_all()

    asyncio.run(run())


def test_send_returns_while_turn_still_running(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("long"))
        assert session.state == "working"
        assert not any(r["kind"] == "turn_done" for r in session.log.read())
        await session.interrupt(session.incarnation)
        await _wait_for(lambda: session.state == "idle")
        await mgr.stop_all()

    asyncio.run(run())


def test_on_needs_you_called_once_per_entry_into_waiting(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        alerts: list[str] = []

        async def two_reqs(fake_sess, turn_id):
            loop = asyncio.get_running_loop()
            f1 = loop.create_future()
            f2 = loop.create_future()
            fake_sess._pending["r1"] = f1
            fake_sess._pending["r2"] = f2
            await fake_sess._emit(
                Event(
                    "request_opened",
                    {
                        "request_id": "r1",
                        "kind": "permission",
                        "answer_by": "request",
                        "tool": {"name": "Bash", "shape": "command", "command": "git push", "raw": {}},
                        "outside_sandbox": False,
                    },
                    turn_id=turn_id,
                )
            )
            await fake_sess._emit(
                Event(
                    "request_opened",
                    {
                        "request_id": "r2",
                        "kind": "permission",
                        "answer_by": "request",
                        "tool": {"name": "Bash", "shape": "command", "command": "git push", "raw": {}},
                        "outside_sandbox": False,
                    },
                    turn_id=turn_id,
                )
            )
            await asyncio.gather(f1, f2)
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(
            tmp_path,
            FakeAdapter(script={"two": [two_reqs]}, app_rules=False),
            on_needs_you=lambda s: alerts.append(s.session_id),
        )
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("two"))
        await _wait_for(lambda: sum(1 for r in session.log.read() if r["kind"] == "request_opened") == 2)
        assert len(alerts) == 1

        reqs = [r for r in session.log.read() if r["kind"] == "request_opened"]
        for r in reqs:
            await session.answer(
                session.incarnation,
                r["data"]["request_id"],
                r["data"]["input_hash"],
                {"allow": True, "note": None},
            )
        await _wait_for(lambda: session.state == "idle")
        assert len(alerts) == 1
        await mgr.stop_all()

    asyncio.run(run())


def test_options_event_updates_session_options_effort(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(repo, "fake", {"effort": "low"})
        assert session.options["effort"] == "low"
        await session.set_option(session.incarnation, "effort", "high")
        assert session.options["effort"] == "high"
        await mgr.stop_all()

    asyncio.run(run())


def test_harness_session_id_synced_after_mid_session_change(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()

        def rotate_id(fake_sess, turn_id):
            fake_sess.harness_session_id = "rotated-session-id"
            return [
                Event("history_cleared", {"how": "clear"}, turn_id=turn_id),
                Event("turn_done", {"ended": "normal"}, turn_id=turn_id),
            ]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"/clear": [rotate_id]}))
        session = await mgr.create(repo, "fake", {})
        original_id = session.harness_session_id
        await session.send(session.incarnation, _tb("/clear"))
        await _wait_for(lambda: session.state == "idle")
        assert session.harness_session_id == "rotated-session-id"
        assert session.harness_session_id != original_id

        await session.stop()
        resumed = await mgr.resume(session.session_id)
        assert resumed.harness_session_id == "rotated-session-id"
        await mgr.stop_all()

    asyncio.run(run())


def test_failed_turn_closes_live_adapter_session(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        closed_adapters = []

        def fail_without_dying(fake_sess, turn_id):
            closed_adapters.append(fake_sess)
            return [
                Event("error", {"message": "max turns"}, turn_id=turn_id),
                Event("turn_done", {"ended": "failed"}, turn_id=turn_id),
            ]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"fail": [fail_without_dying]}))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("fail"))
        await _wait_for(lambda: session.state == "failed")
        await _wait_for(lambda: bool(closed_adapters) and closed_adapters[0]._closed)
        assert closed_adapters[0]._closed is True
        await mgr.stop_all()

    asyncio.run(run())


def test_send_queued_while_working_interrupts_and_sends(tmp_path):
    """ON-005: Send now while working interrupts the active turn and dispatches the queued message."""
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        try:
            session = await mgr.create(repo, "fake", {})

            await session.send(session.incarnation, _tb("long"))
            assert session.state == "working"
            await session.send(session.incarnation, _tb("urgent follow up"))
            assert any(r["kind"] == "queued" for r in session.log.read())

            await session.send_queued(session.incarnation)
            await _wait_for(
                lambda: session.state == "idle"
                and sum(1 for r in session.log.read() if r["kind"] == "turn_done") == 2
            )

            recs = session.log.read()
            tds = [r for r in recs if r["kind"] == "turn_done"]
            assert [td["data"]["ended"] for td in tds] == ["interrupted", "normal"]
            unqueued = [r for r in recs if r["kind"] == "unqueued"]
            assert len(unqueued) == 1
            assert unqueued[0]["data"]["reason"] == "sent"
            texts = [r["data"]["text"] for r in recs if r["kind"] == "text"]
            assert "echo: urgent follow up" in texts
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_send_queued_while_working_ignores_late_interrupted_turn_done(tmp_path):
    """ON-005: late turn_done from the interrupted turn cannot end the newly dispatched queued turn."""
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        t1_ids: list[str] = []
        t2_gate = asyncio.Event()

        async def slow_t1(fake_sess, turn_id):
            t1_ids.append(turn_id)
            await fake_sess._interrupted.wait()
            return [Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id)]

        async def guarded_t2(fake_sess, turn_id):
            # Simulate a stray late turn_done carrying turn 1's id while turn 2 runs
            await fake_sess._emit(Event("turn_done", {"ended": "interrupted"}, turn_id=t1_ids[0]))
            await t2_gate.wait()
            return [
                Event("text", {"text": "t2 ok", "message_id": "m2"}, turn_id=turn_id),
                Event("turn_done", {"ended": "normal"}, turn_id=turn_id),
            ]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"t1": [slow_t1], "t2": [guarded_t2]}))
        try:
            session = await mgr.create(repo, "fake", {})
            await session.send(session.incarnation, _tb("t1"))
            await session.send(session.incarnation, _tb("t2"))
            await session.send_queued(session.incarnation)

            await _wait_for(lambda: sum(1 for r in session.log.read() if r["kind"] == "turn_done") == 2)
            assert session.state == "working"

            t2_gate.set()
            await _wait_for(lambda: session.state == "idle")
            assert any(r["kind"] == "text" and r["data"]["text"] == "t2 ok" for r in session.log.read())
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_send_queued_refused_when_blocking_request_open(tmp_path):
    """ON-005: Send now must never bypass an open blocking permission/question request."""
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        gate = asyncio.Event()

        async def work_then_perm(fake_sess, turn_id):
            await gate.wait()
            await fake_sess._ask_and_wait(
                turn_id,
                {
                    "request_id": "req-block",
                    "kind": "permission",
                    "answer_by": "request",
                    "tool": {"name": "Bash", "shape": "command", "command": "git push", "raw": {}},
                    "outside_sandbox": False,
                },
            )
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"wp": [work_then_perm]}, app_rules=False))
        try:
            session = await mgr.create(repo, "fake", {})
            await session.send(session.incarnation, _tb("wp"))
            await session.send(session.incarnation, _tb("queued msg"))
            gate.set()
            await _wait_for(lambda: session.state == "waiting")

            with pytest.raises(Refused, match="Answer the request first"):
                await session.send_queued(session.incarnation)
            assert session.state == "waiting"
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_discard_queued_during_pending_send_now_cancels_auto_send(tmp_path):
    """ON-005: discarding a queued message before the interrupted turn finishes cancels auto-send."""
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        interrupt_seen = asyncio.Event()
        release_done = asyncio.Event()

        async def slow_interrupt(fake_sess, turn_id):
            await fake_sess._interrupted.wait()
            interrupt_seen.set()
            await release_done.wait()
            return [Event("turn_done", {"ended": "interrupted"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"si": [slow_interrupt]}))
        try:
            session = await mgr.create(repo, "fake", {})
            await session.send(session.incarnation, _tb("si"))
            await session.send(session.incarnation, _tb("never send"))

            await session.send_queued(session.incarnation)
            await asyncio.wait_for(interrupt_seen.wait(), timeout=2.0)
            await session.discard_queued(session.incarnation)
            release_done.set()
            await _wait_for(lambda: session.state == "idle")
            await asyncio.sleep(0.05)

            recs = session.log.read()
            assert sum(1 for r in recs if r["kind"] == "user_message") == 1
            unqueued = [r for r in recs if r["kind"] == "unqueued"]
            assert len(unqueued) == 1
            assert unqueued[0]["data"]["reason"] == "discarded"
        finally:
            await mgr.stop_all()

    asyncio.run(run())



def test_permission_auto_allowed_for_edit_in_rules_write_dir(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        extra = tmp_path / "evidence"
        extra.mkdir()
        (tmp_path / "app").mkdir()
        import json

        (tmp_path / "app" / "rules.json").write_text(
            json.dumps({"ask": [], "unsandboxed": [], "write_dirs": [str(extra)]}), encoding="utf-8"
        )
        edit_path = str(extra / "scripts" / "x.py")

        async def edit_perm_turn(fake_sess, turn_id):
            ans = await fake_sess._ask_and_wait(
                turn_id,
                {
                    "request_id": "req-edit-2",
                    "kind": "permission",
                    "answer_by": "request",
                    "tool": {"name": "write_file", "shape": "edit", "path": edit_path, "raw": {"Path": edit_path}},
                    "outside_sandbox": False,
                },
            )
            assert ans == {"allow": True, "note": None}
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"auto_edit": [edit_perm_turn]}, app_rules=True))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("auto_edit"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))

        closed = [r for r in session.log.read() if r["kind"] == "request_closed"][-1]
        assert closed["data"]["by"] == "auto"
        assert closed["data"]["rule"] == "edit inside session folder"
        await mgr.stop_all()

    asyncio.run(run())


def test_answer_refuses_a_card_answered_by_message(tmp_path):
    """Such a card is answered by sending a message; taking it here would use it up for nothing."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        try:
            session = await mgr.create(repo, "fake", {})
            await session.send(session.incarnation, _tb("msgq"))
            await _wait_for(lambda: session.state == "waiting")
            card = next(r["data"] for r in session.log.read() if r["kind"] == "request_opened")
            with pytest.raises(Refused, match="message"):
                await session.answer(session.incarnation, card["request_id"], card["input_hash"], {"approve": True})
            assert not any(r["kind"] == "request_closed" for r in session.log.read())
            await session.send(session.incarnation, _tb("Yes"))
            await _wait_for(lambda: session.state == "idle")
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_a_self_started_turn_can_begin_while_a_message_card_waits(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        try:
            session = await mgr.create(repo, "fake", {})
            await session.send(session.incarnation, _tb("msgq"))
            await _wait_for(lambda: session.state == "waiting")
            await session._on_adapter_event(Event("state", {"state": "working"}, turn_id="own-1"))
            assert session.state == "working"
            await session._on_adapter_event(Event("turn_done", {"ended": "normal"}, turn_id="own-1"))
            assert session.state == "waiting"  # the question is still open
        finally:
            await mgr.stop_all()

    asyncio.run(run())


class _SlowToOpen(FakeAdapter):
    """Opening waits for `gate`, or fails when `fails` is set."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.gate = asyncio.Event()
        self.fails = False
        self.sessions = []

    async def open(self, *args, **kw):
        await self.gate.wait()
        if self.fails:
            raise AdapterError("late failure")
        self.sessions.append(await super().open(*args, **kw))
        return self.sessions[-1]


@pytest.mark.parametrize("fails", [False, True])
def test_stop_while_opening(tmp_path, fails):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        adapter = _SlowToOpen()
        adapter.fails = fails
        mgr = _make_manager(tmp_path, adapter)
        opening = asyncio.create_task(mgr.create(repo, "fake", {}))
        await _wait_for(lambda: mgr.summaries() and mgr.summaries()[0]["state"] == "starting")
        session = mgr.get(mgr.summaries()[0]["session_id"])
        await session.stop()
        adapter.gate.set()
        with pytest.raises(Refused, match="stopped"):
            await opening
        assert session.state == "stopped" and session._adapter_session is None
        assert all(s._closed for s in adapter.sessions)
        assert [r for r in session.log.read() if r["kind"] == "error"] == []
        await mgr.stop_all()

    asyncio.run(run())


def test_the_tool_server_is_asked_for_at_every_start(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        opened = []

        class Lead(FakeAdapter):
            asks = True

            def capabilities(self):
                return replace(super().capabilities(), asks_helpers=self.asks)

            async def open(self, *args, **kw):
                opened.append(kw)
                return await super().open(*args, **{k: v for k, v in kw.items() if k != "tool_server"})

        adapter = Lead()
        mgr = _make_manager(tmp_path, adapter)
        first = await mgr.create(repo, "fake", {})
        assert opened.pop() == {}  # nobody offers one

        given = []

        def offer(session):
            given.append(session)
            return f"server {len(given)}"

        mgr.tool_server_for = offer
        await first.stop()
        await mgr.resume(first.session_id)
        assert opened.pop() == {"tool_server": "server 1"} and given == [first]
        await first.stop()
        await mgr.resume(first.session_id)
        assert opened.pop() == {"tool_server": "server 2"}

        mgr.tool_server_for = lambda _s: None
        await mgr.create(repo, "fake", {})
        assert opened.pop() == {}
        mgr.tool_server_for = offer
        adapter.asks = False
        await mgr.create(repo, "fake", {})
        assert opened.pop() == {} and len(given) == 2
        await mgr.stop_all()

    asyncio.run(run())
