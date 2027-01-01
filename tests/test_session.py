import asyncio
import hashlib
import threading
import json
from dataclasses import replace
from pathlib import Path

import pytest

from bridge import worker_rules
from bridge.adapter import AdapterError
from bridge import system
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.manager import Manager
from bridge.session import Preface, Refused
from tests.places import link_folder


def _tb(text: str) -> list[dict]:
    return [{"type": "text", "text": text}]


async def _wait_for(pred, timeout: float = 15.0) -> None:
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


@pytest.mark.parametrize("text, approval, closed_by", [("sandbox", "auto", "auto"), ("perm", "auto", None), ("sandbox", "ask", None)])
def test_bridges_rules_stand_behind_native_auto(tmp_path, text, approval, closed_by):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=True))
        session = await mgr.create(repo, "fake", {"mode": "native-auto"})
        try:
            await session.set_approval(session.incarnation, approval)
            await session.send(session.incarnation, _tb(text))
            await _wait_for(lambda: session.state == "waiting" or any(r["kind"] == "turn_done" for r in session.log.read()))
            assert [r["data"]["by"] for r in session.log.read() if r["kind"] == "request_closed"] == ([closed_by] if closed_by else [])
        finally:
            await mgr.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize(
    "plain, command, approval, allowed",
    [(True, "git add -A", "auto", True), (True, "git push", "auto", False), (True, "touch x", "auto", False), (True, "git add -A", "ask", False), (False, "git add -A", "auto", False)],
)
def test_where_only_plain_commands_are_judged(tmp_path, plain, command, approval, allowed):
    async def ask(fake_sess, turn_id):
        data = {"request_id": "r1", "kind": "permission", "answer_by": "request", "tool": {"name": "shell", "shape": "command", "command": command, "raw": {}}, "outside_sandbox": True}
        await fake_sess._ask_and_wait(turn_id, data | ({"plain_command": True} if plain else {}))
        return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(script={"go": [ask]}, app_rules=True, plain_only=True))
        session = await mgr.create(repo, "fake", {})
        try:
            await session.set_approval(session.incarnation, approval)
            await session.send(session.incarnation, _tb("go"))
            await _wait_for(lambda: session.state == "waiting" or any(r["kind"] == "turn_done" for r in session.log.read()))
            records = session.log.read()
            assert any(r["kind"] == "request_closed" and r["data"]["by"] == "auto" for r in records) is allowed
            (opened,) = [r["data"] for r in records if r["kind"] == "request_opened"]
            assert "plain_command" not in opened and "plain_command" not in str(opened["card"])
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_an_automatic_answer_does_not_hold_up_the_event_that_asked(tmp_path):
    """Vibe passes on one event at a time, and its answer needs the next one to get through."""

    async def ask(fake_sess, turn_id):
        passing_on, answered = asyncio.Lock(), asyncio.Event()

        async def answer(_request_id, _answer):
            async with passing_on:
                answered.set()

        fake_sess.answer = answer
        data = {"request_id": "r1", "kind": "permission", "answer_by": "request", "tool": {"name": "shell", "shape": "command", "command": "ls", "raw": {}}, "outside_sandbox": False}
        async with passing_on:
            await asyncio.wait_for(fake_sess._emit(Event("request_opened", data, turn_id=turn_id)), 1)
        await answered.wait()
        return [Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(script={"go": [ask]}, app_rules=True))
        session = await mgr.create(repo, "fake", {})
        try:
            await session.send(session.incarnation, _tb("go"))
            await _wait_for(lambda: any(r["kind"] == "turn_done" for r in session.log.read()))
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_permission_passed_on_when_bridge_rules_are_inactive(tmp_path):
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


def test_the_window_is_told_when_nobody_waits_for_a_command_any_more(tmp_path, monkeypatch):
    """A chat waits for a command for an hour at most. In a quiet Bridge nothing else would tell the sidebar."""
    monkeypatch.setattr("bridge.session.WAIT_SECONDS", -0.8)  # Bridge looks a second later

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        notified = asyncio.Event()

        def record():
            pass

        mgr = _make_manager(tmp_path, FakeAdapter(), on_change=record)
        loop = asyncio.get_running_loop()
        real_call_later = loop.call_later

        def call_later(delay, callback, *args, **kwargs):
            if callback is record and delay > 0:
                def later():
                    callback(*args, **kwargs)
                    notified.set()

                return real_call_later(delay, later)
            return real_call_later(delay, callback, *args, **kwargs)

        loop.call_later = call_later
        try:
            session = await mgr.create(repo, "fake", {})
            await session.send(session.incarnation, _tb("background"))
            await _wait_for(lambda: session.state == "idle")
            await asyncio.wait_for(notified.wait(), 15)
        finally:
            loop.call_later = real_call_later
            await mgr.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize("opens_anyway", [False, True])
def test_a_program_that_dies_while_it_starts_says_why(tmp_path, opens_anyway):
    """It was not stopped by anybody, and the operator needs its own reason."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()

        class Dies(FakeAdapter):
            async def open(self, folder, options, resume_id, emit, **kw):
                await emit(Event("error", {"message": "It exited unexpectedly (code 3)."}))
                await emit(Event("turn_done", {"ended": "failed"}))
                if not opens_anyway:
                    raise AdapterError("the process exited (code 3)")
                return await super().open(folder, options, resume_id, emit, **kw)

        mgr = _make_manager(tmp_path, Dies())
        try:
            with pytest.raises(Refused, match="code 3"):
                await mgr.create(repo, "fake", {})
            [summary] = mgr.summaries()
            assert summary["state"] == "failed"
        finally:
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


# ---- helpers (ON-039): who wrote a message, Bridge's own cards, sessions that answer another chat ----

HELPER_CARD = {"name": "Helper", "shape": "helper", "raw": {"model": "GLM 5.3", "task": "Look at x"}}


def _of(session, kind):
    return [r for r in session.log.read() if r["kind"] == kind]


async def _until_released(fake, turn_id):
    """A turn that runs until the test sets `fake.release`, or it is interrupted."""
    fake.release = asyncio.Event()
    waits = [asyncio.create_task(e.wait()) for e in (fake.release, fake._interrupted)]
    await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
    for w in waits:
        w.cancel()
    return [Event("turn_done", {"ended": "interrupted" if fake._interrupted.is_set() else getattr(fake, "ends", "normal")}, turn_id=turn_id)]


async def _with_turn(tmp_path, body, *, on_ended=None, **create):
    """Runs `body(manager, session, fake adapter session)` while a turn is running."""
    repo = tmp_path / "repo"
    repo.mkdir()
    mgr = _make_manager(tmp_path, FakeAdapter(script={"hold": [_until_released]}))
    mgr.on_session_ended = on_ended
    session = await mgr.create(repo, "fake", {}, **create)
    await session.send(session.incarnation, _tb("hold"), origin="lead" if create.get("helper") else "operator")
    fake = session._adapter_session
    await _wait_for(lambda: hasattr(fake, "release"))
    await body(mgr, session, fake)
    await mgr.stop_all()


def test_origin(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            assert _of(session, "user_message")[-1]["data"]["origin"] == "operator"
            await session.send(session.incarnation, _tb("later"), origin="lead")
            assert len(_of(session, "user_message")) == 1  # it is only queued
            fake.release.set()
            await _wait_for(lambda: len(_of(session, "user_message")) == 2 and session.state == "idle")
            assert _of(session, "user_message")[-1]["data"] == {"blocks": _tb("later"), "origin": "lead"}

            await session.send(session.incarnation, _tb("hold"))
            await _wait_for(lambda: session.state == "working")
            await session.send(session.incarnation, _tb("now"))
            await session.send_queued(session.incarnation)
            await _wait_for(lambda: len(_of(session, "user_message")) == 4 and session.state == "idle")
            assert _of(session, "user_message")[-1]["data"] == {"blocks": _tb("now"), "origin": "operator"}

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_the_first_message_of_an_offered_chat_is_not_the_operators(tmp_path):
    """Until the harness has taken a message, what is sent here comes from a triage (ON-047), also after a failed try and a restart."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        fake = FakeAdapter()
        mgr = _make_manager(tmp_path, fake)
        other, chat = await mgr.create(repo, "fake", {}), await mgr.create(repo, "fake", {}, relation="offer")
        meta = tmp_path / "app" / "sessions" / chat.session_id / "session.json"

        def _origins(session):
            return [r["data"]["origin"] for r in _of(session, "user_message")]

        async def _say(session, text, taken=True):
            assert await session.send(session.incarnation, _tb(text)) is taken
            await _wait_for(lambda: session.state == "idle")

        assert (other.prompted, chat.prompted, json.loads(meta.read_text(encoding="utf-8"))["prompted"]) == (False, True, True)
        await _say(other, "Hello")
        works = chat._adapter_session.send

        async def refuses(_blocks, _turn_id):
            raise AdapterError("The harness is busy.")

        chat._adapter_session.send = refuses
        await _say(chat, "Do the task", taken=False)
        chat._adapter_session.send = works
        await _say(chat, "/context")  # a command is not what the triage has written
        assert chat.prompted is True
        await chat.stop()

        again = _make_manager(tmp_path, fake)  # Bridge starts anew
        await again.recover_after_restart()
        chat = await again.resume(chat.session_id)
        assert chat.prompted is True
        await _say(chat, "Do the task, but faster")
        assert chat.prompted is False and json.loads(meta.read_text(encoding="utf-8"))["prompted"] is False
        await _say(chat, "And now something else")
        assert _origins(other) == ["operator"] and _origins(chat) == ["offer", "offer", "offer", "operator"]

        chat.set_prompted(True)  # Bridge does not know whether the prompt has arrived
        await _say(chat, "Do the task")
        assert _origins(chat)[-1] == "offer" and chat.prompted is False
        await again.stop_all()
        await mgr.stop_all()

    asyncio.run(run())


def test_send_says_whether_it_was_taken(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            assert await session.send(session.incarnation, _tb("later")) is False  # it waits for the end of the turn
            fake.release.set()
            await _wait_for(lambda: len(_of(session, "user_message")) == 2 and session.state == "idle")

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_own_card(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            told = []

            async def answer(*args):
                told.append(args)

            fake.answer = answer
            request_id, waiting = session.open_own_card(HELPER_CARD)
            assert session.state == "waiting" and not waiting.done()
            opened = _of(session, "request_opened")[-1]
            assert opened["data"]["answer_by"] == "bridge" and opened["data"]["tool"] == HELPER_CARD
            assert opened["turn_id"] == session._current_turn_id
            with pytest.raises(Refused, match="no longer open"):
                await session.answer(session.incarnation, request_id, "0" * 64, {"allow": True, "note": None})
            await session.answer(session.incarnation, request_id, opened["data"]["input_hash"], {"allow": True, "note": None})
            assert await waiting == {"allow": True, "note": None}
            assert (told, session.state) == ([], "working")
            assert _of(session, "request_closed")[-1]["data"] == {"request_id": request_id, "outcome": "allowed", "by": "operator"}

            other, waiting = session.open_own_card({**HELPER_CARD, "raw": {"model": "GLM 5.3", "task": "Look at y"}})
            other_hash = _of(session, "request_opened")[-1]["data"]["input_hash"]
            assert other_hash != opened["data"]["input_hash"]
            session.close_own_card(other)
            assert await waiting is None and session.state == "working"
            assert _of(session, "request_closed")[-1]["data"]["outcome"] == "lost"
            with pytest.raises(Refused, match="no longer open"):
                await session.answer(session.incarnation, other, other_hash, {"allow": True, "note": None})
            session.close_own_card(other)  # nothing happens
            fake.release.set()

        await _with_turn(tmp_path, body)

    asyncio.run(run())


@pytest.mark.parametrize("how", ["normal", "failed", "interrupted", "stopped"])
def test_own_card_closes_with_the_turn(tmp_path, how):
    async def run():
        async def body(_mgr, session, fake):
            await session.send(session.incarnation, _tb("queued before"))
            request_id, waiting = session.open_own_card(HELPER_CARD)
            for call in (session.send(session.incarnation, _tb("x")), session.send_queued(session.incarnation)):
                with pytest.raises(Refused, match="Answer the request first"):
                    await call
            if how == "interrupted":
                await session.interrupt(session.incarnation)
            elif how == "stopped":
                await session.stop()
            else:
                fake.ends = how
                fake.release.set()
            assert await asyncio.wait_for(waiting, 2) is None
            await _wait_for(lambda: session.state == {"normal": "idle", "interrupted": "idle"}.get(how, how))
            records = session.log.read()
            closed = [r for r in records if r["kind"] == "request_closed"]
            assert [r["data"] for r in closed] == [{"request_id": request_id, "outcome": "lost", "by": "auto"}]
            sent_later = [r["seq"] for r in records if r["kind"] == "user_message"][1:]
            assert len(sent_later) == (1 if how == "normal" else 0)
            assert all(seq > closed[0]["seq"] for seq in sent_later)

        await _with_turn(tmp_path, body)

    asyncio.run(run())


@pytest.mark.parametrize("how", ["normal", "failed", "interrupted", "stopped"])
def test_on_ended(tmp_path, how):
    async def run():
        ended = []

        def on_ended(session, turn_id, word):
            ended.append((turn_id, word, len(_of(session, "user_message"))))

        async def body(_mgr, session, fake):
            turn_id = session._current_turn_id
            await session.send(session.incarnation, _tb("queued"))
            if how == "interrupted":
                await session.interrupt(session.incarnation)
            elif how == "stopped":
                await session.stop()
            else:
                fake.ends = how
                fake.release.set()
            await _wait_for(lambda: ended)
            assert ended.pop(0) == (None if how == "stopped" else turn_id, how, 1)  # the queued message had not gone out yet
            if how == "normal":
                await _wait_for(lambda: ended and session.state == "idle")
                assert ended.pop()[1] == "normal"
            assert ended == []
            if how != "stopped":
                await session.stop()  # a stop without a turn says so too
                assert ended == [(None, "stopped", len(_of(session, "user_message")))]

        await _with_turn(tmp_path, body, on_ended=on_ended)

    asyncio.run(run())


def test_on_ended_when_the_message_could_not_be_sent(tmp_path):
    async def run():
        ended = []

        async def body(_mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            ended.clear()

            async def broken(_blocks, _turn_id):
                raise AdapterError("no")

            fake.send = broken
            await session.send(session.incarnation, _tb("x"))
            assert [word for _turn, word in ended] == ["failed"] and session.state == "idle"

        await _with_turn(tmp_path, body, on_ended=lambda _s, turn, word: ended.append((turn, word)))

    asyncio.run(run())


HELPER = {"question": "h1", "kind": "folder", "lead": "lead1", "open": True}
NO = "A helper cannot get permission for this. Work with the tools you have."


def test_helper_session_rules(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            with pytest.raises(Refused, match="This chat is answering another chat. You can write here when it is done."):
                await session.send(session.incarnation, _tb("hi"))
            for call in (session.set_option(session.incarnation, "model", "fake-2"), session.set_approval(session.incarnation, "ask")):
                with pytest.raises(Refused, match="A helper's model, effort and mode are fixed."):
                    await call
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")

            states = len(_of(session, "state"))
            replies = {}
            for prompt in ("perm", "question", "plan"):
                asked = []
                answer = fake.answer

                async def spy(request_id, given, answer=answer, asked=asked):
                    asked.append(given)
                    await answer(request_id, given)

                fake.answer = spy
                ends = len(_of(session, "turn_done"))
                await session.send(session.incarnation, _tb(prompt), origin="lead")
                await _wait_for(lambda ends=ends: len(_of(session, "turn_done")) > ends and session.state == "idle")
                fake.answer = answer
                [replies[prompt]] = asked
            assert replies == {
                "perm": {"allow": False, "note": NO},
                "question": {"answers": {}},
                "plan": {"approve": False, "note": "Nobody can approve a plan here. Write your report."},
            }
            assert [r["data"]["by"] for r in _of(session, "request_closed")] == ["auto"] * 3
            assert "waiting" not in [r["data"]["state"] for r in _of(session, "state")[states:]]

            session.helper["open"] = False
            await session.send(session.incarnation, _tb("thanks"))  # now the operator may write
            assert _of(session, "user_message")[-1]["data"]["origin"] == "operator"

        await _with_turn(tmp_path, body, helper=dict(HELPER))

    asyncio.run(run())


def test_helper_survives_restart(tmp_path):
    async def run():
        repo, work = tmp_path / "repo", tmp_path / "empty"
        repo.mkdir()
        work.mkdir()
        opened = []

        class Watching(FakeAdapter):
            async def open(self, folder, options, *args, **kw):
                opened.append((folder, dict(options)))
                return await super().open(folder, options, *args, **kw)

        options = {"model": "fake-1", "helper": "web"}
        mgr = _make_manager(tmp_path, Watching())
        session = await mgr.create(
            repo, "fake", options, session_id="chosenbybridge", helper=dict(HELPER, kind="web"), work_dir=work, relation="helper", parent_session_id="lead1"
        )
        assert session.session_id == "chosenbybridge" and session.folder == repo
        await mgr.stop_all()

        again = _make_manager(tmp_path, Watching())
        await again.recover_after_restart()
        [summary] = again.summaries()
        assert (summary["relation"], summary["helper"]["kind"], summary["folder"]) == ("helper", "web", str(repo))
        back = await again.resume("chosenbybridge")
        assert (back.helper, back.relation, back.work_dir) == (dict(HELPER, kind="web"), "helper", work)
        assert [folder for folder, _o in opened] == [work, work]
        assert all(o["helper"] == "web" and o["model"] == "fake-1" for _f, o in opened)
        await again.stop_all()

    asyncio.run(run())


def test_note_takes_only_records_of_bridges_own(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            active = session.last_active_at
            record = session.note("helper_report", {"question": "h1", "outcome": "done"})
            assert (record["kind"], record["turn_id"]) == ("helper_report", session._current_turn_id)
            offers = [  # of a triage (ON-047)
                ("chat_offer_state", {"offer": "3f2a91c0", "state": "started", "session_id": "s2", "prompt_is": "sent", "report_is": "none", "at": 1.5, "copied_at": None, "checked_at": None}),
                ("sorting_offer_state", {"sorting": "5c1e", "state": "sorted", "left": ["198"], "at": 1.5}),
            ]
            for kind, data in offers:
                session.note(kind, data)
            assert session.last_active_at == active  # none of these moves the chat up in the list
            offers += [
                ("chat_offer", {"offer": "3f2a91c0", "tasks": [{"item_id": "i1", "key": "198", "title": "Speed up the export"}], "folder_name": "demoapp", "folder": "/p/demoapp", "prompt": "# Objective"}),
                ("sorting_offer", {"sorting": "5c1e", "rows": [{"item_id": "i1", "key": "198", "title": "Speed up the export", "from": "", "to": "demoapp", "here": True}]}),
            ]
            for kind, data in offers[2:]:
                session.note(kind, data)
            assert [(r["kind"], r["data"]) for r in session.log.read() if r["kind"].endswith(("offer", "offer_state"))] == offers
            session.note("helper_call", {})
            session.note("helper_rule", {})
            with pytest.raises(ValueError):
                session.note("text", {"text": "x"})
            fake.release.set()

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_background_work_shows_in_the_summary(tmp_path):
    async def run():
        async def body(mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")

            def shown():
                return next(s["background"] for s in mgr.summaries() if s["session_id"] == session.session_id)

            assert shown() == ""
            await session.send(session.incarnation, _tb("background"))
            await _wait_for(lambda: session.state == "idle" and session.background)
            assert shown() == "a command"
            assert [r["kind"] for r in session.log.read() if r["kind"].startswith("task_")] == ["task_started"]
            await session.send(session.incarnation, _tb("background done"))
            await _wait_for(lambda: session.state == "idle" and not session.background)
            assert shown() == ""

            await session.send(session.incarnation, _tb("background"))
            await _wait_for(lambda: session.state == "idle" and session.background)
            await session.stop()
            assert shown() == ""  # it went with the harness

        await _with_turn(tmp_path, body)

    asyncio.run(run())


# ---- helpers that work (ON-039): their commands, words in front of a message, turns that reports start ----


def test_a_workers_commands(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            asked = []
            answer = fake.answer

            async def spy(request_id, given):
                asked.append(given)
                await answer(request_id, given)

            fake.answer = spy

            async def request(tool, kind="permission"):
                """What a request of this kind is answered, and how its card closed."""
                number = f"req-{len(asked)}"
                data = {"request_id": number, "kind": kind, "answer_by": "request", "tool": tool, "questions": [], "plan": "x", "outside_sandbox": False}
                waiting = asyncio.create_task(fake._ask_and_wait("turn-x", data))
                await asyncio.wait_for(waiting, 2)
                [closed] = [r["data"] for r in _of(session, "request_closed") if r["data"]["request_id"] == number]
                assert closed["by"] == "auto"
                return asked[-1], closed["outcome"], closed.get("rule")

            def command(text):
                return {"name": "bash", "shape": "command", "command": text, "raw": {"command": text}}

            assert await request(command("pytest -q")) == ({"allow": True, "note": None}, "allowed", None)
            refused = {"allow": False, "note": f"Refused: {worker_rules.REMOTE}."}
            assert await request(command("git push")) == (refused, "denied", worker_rules.REMOTE)
            assert (await request(command("grep -rn KEY .")))[1:] == ("denied", worker_rules.SECRETS)
            assert (await request(command("cat ../x")))[1:] == ("denied", worker_rules.OUTSIDE)
            assert (await request({**command("echo x > post-commit"), "workdir": ".git/hooks"}))[1:] == ("denied", worker_rules.GIT_FOLDER)
            for tool, kind in (({"name": "bash", "shape": "command", "raw": {}}, "permission"), ({"name": "edit", "shape": "other", "path": "a.py", "raw": {"filepath": "a.py"}}, "permission"), ({}, "question"), ({}, "plan")):
                given, outcome, _rule = await request(tool, kind)
                assert not given.get("allow") and not given.get("approve") and outcome != "allowed", (tool, kind)
            session.helper["secrets_near"] = False
            assert (await request(command("grep -rn KEY .")))[1] == "allowed"
            session.helper["kind"] = "folder"
            assert (await request(command("pytest -q")))[0] == {"allow": False, "note": NO}
            assert "waiting" not in [r["data"]["state"] for r in _of(session, "state")]

        await _with_turn(tmp_path, body, helper={**HELPER, "kind": "work", "secrets_near": True})

    asyncio.run(run())


def test_a_worker_in_a_folder_below_the_top(tmp_path):
    """Its commands run there, and that is where their names have to be looked for."""
    web = tmp_path / "repo" / "web"
    (web / "src").mkdir(parents=True)
    (tmp_path / "repo" / ".git").mkdir()
    (tmp_path / "repo" / ".git" / "HEAD").touch()
    link_folder(web / "data", tmp_path)
    link_folder(web / "src" / "deep", tmp_path)

    async def run():
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(web, "fake", {}, helper={**HELPER, "kind": "work"})
        for given, why in (
            ({"command": "cat src/a.py"}, None),
            ({"command": "cat data/x"}, worker_rules.OUTSIDE),
            ({"command": "echo x > data/x"}, worker_rules.OUTSIDE),
            ({"command": "cat deep/x", "workdir": "src"}, worker_rules.OUTSIDE),
            ({"command": "cat a.py", "workdir": "src"}, None),
            ({"command": "cat deep/x", "workdir": str(web / "src")}, worker_rules.OUTSIDE),
            ({"command": "ls", "workdir": str(tmp_path / "repo")}, None),
            ({"command": "ls", "workdir": str(tmp_path)}, worker_rules.OUTSIDE),
        ):
            assert session._why_not(given) == why, given
        await mgr.stop_all()

    asyncio.run(run())


def test_a_rule_that_breaks_refuses(tmp_path, monkeypatch):
    """A request that nobody answers would hold the worker up until its hour is over."""

    def broken(*_args, **_kw):
        raise RuntimeError("a mistake of ours")

    monkeypatch.setattr("bridge.session.may_run", broken)

    async def run():
        async def body(_mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            given = await asyncio.wait_for(fake._ask_and_wait("turn-x", {"request_id": "r", "kind": "permission", "answer_by": "request", "tool": {"command": "ls", "raw": {}}, "outside_sandbox": False}), 2)
            assert given["allow"] is False and _of(session, "request_closed")[-1]["data"]["outcome"] == "denied"

        await _with_turn(tmp_path, body, helper={**HELPER, "kind": "work"})

    asyncio.run(run())


def _spy_on_send(fake):
    """What the harness is really sent."""
    sent, send = [], fake.send

    async def spy(blocks, turn_id):
        sent.append(blocks)
        await send(blocks, turn_id)

    fake.send = spy
    return sent


def test_preface(tmp_path):
    async def run():
        async def body(mgr, session, fake):
            sent, asked, undone = _spy_on_send(fake), [], []

            def preface(chat, origin):
                asked.append((chat, origin))
                return Preface(("one", "two"), ("ab12cd34",), lambda: undone.append(1))

            mgr.preface = preface
            await session.send(session.incarnation, _tb("queued"))
            assert asked == []  # not before it goes out
            fake.release.set()
            await _wait_for(lambda: len(sent) == 1 and session.state == "idle")
            assert asked == [(session, "operator")]
            end = '\n[Bridge] End of report "ab12cd34". From here on the operator writes:\n'  # a number that no helper is told
            assert sent[0] == [*_tb("one"), *_tb("two"), *_tb(end), *_tb("queued")]
            assert _of(session, "user_message")[-1]["data"] == {"blocks": _tb("queued"), "origin": "operator", "preface": ["one", "two"], "reports": ["ab12cd34"]}

            await session.send(session.incarnation, _tb("/clear"))
            await _wait_for(lambda: len(sent) == 2 and session.state == "idle")
            assert sent[1] == _tb("/clear") and asked[1:] == [(session, "command")]
            assert _of(session, "user_message")[-1]["data"] == {"blocks": _tb("/clear"), "origin": "operator"}

            await session.send(session.incarnation, _tb("starter"), origin="blueprint")
            await _wait_for(lambda: len(sent) == 3 and session.state == "idle")
            assert asked[-1] == (session, "blueprint") and undone == []
            mgr.preface = lambda _chat, _origin: Preface(("one", "two"), ("n1", "n2"), lambda: undone.append(1))
            await session.send(session.incarnation, _tb("both"))
            await _wait_for(lambda: len(sent) == 4 and session.state == "idle")
            assert sent[3][2:3] == _tb('\n[Bridge] End of reports "n1" and "n2". From here on the operator writes:\n')

            async def broken(_blocks, _turn_id):
                raise AdapterError("no")

            fake.send = broken
            await session.send(session.incarnation, _tb("x"))
            assert undone == [1] and session.state == "idle"

            mgr.preface = lambda _chat, _origin: Preface()
            fake.send = lambda blocks, turn_id: _keep(sent, blocks)
            await session.send(session.incarnation, _tb("y"))
            assert sent[-1] == _tb("y") and _of(session, "user_message")[-1]["data"] == {"blocks": _tb("y"), "origin": "operator"}

        await _with_turn(tmp_path, body)

    asyncio.run(run())


async def _keep(sent, blocks):
    sent.append(blocks)


@pytest.mark.parametrize("then", ["stopped", "resumed"])
def test_stop_while_the_harness_takes_a_message(tmp_path, then):
    """The harness refuses the message when it is already gone. The chat must not count as idle then: nothing runs behind it."""

    async def run():
        async def body(mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            undone, going = [], asyncio.Event()
            mgr.preface = lambda _chat, _origin: Preface(("a report",), ("n1",), lambda: undone.append(1))

            async def slow(_blocks, _turn_id):
                await going.wait()
                raise AdapterError("the harness has ended")

            fake.send = slow
            sending = asyncio.create_task(session.send(session.incarnation, _tb("hello")))
            await _wait_for(lambda: session.state == "working")
            await session.stop()
            if then == "resumed":
                await mgr.resume(session.session_id)
            states = len(_of(session, "state"))
            going.set()
            await sending
            assert session.state == ("stopped" if then == "stopped" else "idle") and len(_of(session, "state")) == states
            assert _of(session, "error") == [] and undone == [1]

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_a_preface_that_breaks_costs_no_message(tmp_path):
    async def run():
        async def body(mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            sent = _spy_on_send(fake)

            def broken(_chat, _origin):
                raise RuntimeError("a mistake of ours")

            mgr.preface = broken
            await session.send(session.incarnation, _tb("hello"))
            assert sent == [_tb("hello")]
            await _wait_for(lambda: session.state == "idle")

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_deliver(tmp_path):
    async def run():
        async def body(mgr, session, fake):
            sent = _spy_on_send(fake)
            reports = [("n1", "First report"), ("n2", "Second report")]
            mgr.preface = lambda _chat, origin: Preface((f"for {origin}",))

            async def busy(why):
                before = len(session.log.read())
                assert await session.deliver(reports) == "busy", why
                assert len(session.log.read()) == before and sent == [], why

            await busy("working")
            card, _waiting = session.open_own_card(HELPER_CARD)
            await busy("a card is open")
            session.close_own_card(card)
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            session._queued_blocks = _tb("mine")  # as after an interrupted turn
            await busy("a message is queued")
            session._queued_blocks = None
            for state in ("starting", "stopped", "failed"):
                session.state = state
                await busy(state)
            session.state = "idle"

            assert await session.deliver(reports) == "sent"
            await _wait_for(lambda: session.state == "idle")
            assert sent == [[*_tb("for report"), *_tb("First report"), *_tb("Second report")]]
            assert _of(session, "user_message")[-1]["data"] == {"blocks": [*_tb("First report"), *_tb("Second report")], "origin": "report", "preface": ["for report"], "reports": ["n1", "n2"]}

            async def broken(_blocks, _turn_id):
                raise AdapterError("no")

            fake.send = broken
            assert await session.deliver(reports) == "failed"
            assert [r["kind"] for r in session.log.read() if r["kind"] in ("user_message", "error")][-2:] == ["user_message", "error"]
            assert session.state == "idle"

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_deliver_and_a_message_of_the_operator_at_the_same_moment(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            results = await asyncio.gather(session.deliver([("n1", "The report")]), session.send(session.incarnation, _tb("mine")))
            assert results[0] == "sent"  # it was first, and theirs is queued
            await _wait_for(lambda: session.state == "idle" and len(_of(session, "user_message")) == 3)
            assert [r["data"]["origin"] for r in _of(session, "user_message")[1:]] == ["report", "operator"]

            results = await asyncio.gather(session.send(session.incarnation, _tb("mine")), session.deliver([("n1", "The report")]))
            assert results[1] == "busy"
            await _wait_for(lambda: session.state == "idle")
            assert [r["data"]["origin"] for r in _of(session, "user_message")[3:]] == ["operator"]

        await _with_turn(tmp_path, body)

    asyncio.run(run())


def test_not_done_while_work_is_out(tmp_path):
    async def run():
        async def body(mgr, session, fake):
            idle = []
            mgr.on_session_idle = lambda chat: idle.append((chat.state, chat.unseen_done))
            session.work_out = True
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            assert idle == [("idle", False)] and session.unseen_done is False
            session.work_out = False

            await session.send(session.incarnation, _tb("hold"))
            await _wait_for(lambda: session.state == "working" and not fake.release.is_set())
            await session.send(session.incarnation, _tb("queued"))
            fake.release.set()
            await _wait_for(lambda: len(_of(session, "turn_done")) == 3)
            await _wait_for(lambda: session.state == "idle")
            assert idle == [("idle", False), ("idle", True)]  # once: a queued message went out in between
            await session.stop()
            await mgr.resume(session.session_id)
            assert idle[-1][0] == "idle" and len(idle) == 3  # what came while it was starting can go out now

        await _with_turn(tmp_path, body)

    asyncio.run(run())


WORKER = {"harness": "opencode", "harness_label": "opencode", "model": "opencode-go/x", "model_label": "X", "effort": "high", "by": "words"}


def test_worker_survives_a_restart(tmp_path):
    async def run():
        changes = []
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(), on_change=lambda: changes.append(1))
        session = await mgr.create(repo, "fake", {})
        assert session.worker is None and mgr.summaries()[0]["worker"] is None
        changes.clear()
        session.set_worker(WORKER)
        assert changes and session.worker == WORKER and mgr.summaries()[0]["worker"] == WORKER
        session.held_reports.append("n1")
        assert mgr.summaries()[0]["held_reports"] == ["n1"]
        await mgr.stop_all()

        again = _make_manager(tmp_path, FakeAdapter())
        await again.recover_after_restart()
        [summary] = again.summaries()
        assert (summary["worker"], summary["held_reports"]) == (WORKER, [])  # the mailbox says anew what is held
        again.get(session.session_id).set_worker(None)
        third = _make_manager(tmp_path, FakeAdapter())
        await third.recover_after_restart()
        assert third.summaries()[0]["worker"] is None

    asyncio.run(run())


def test_begin_helping(tmp_path):
    async def run():
        async def body(_mgr, session, fake):
            fake.release.set()
            await _wait_for(lambda: session.state == "idle")
            session.end_helping()
            session.begin_helping("h2")
            assert (session.helper["open"], session.helper["question"], session.helper["lead"]) == (True, "h2", "lead1")
            with pytest.raises(Refused, match="answering another chat"):
                await session.send(session.incarnation, _tb("hi"))
            assert '"question": "h2"' in session._meta_path.read_text(encoding="utf-8")

        await _with_turn(tmp_path, body, helper={**HELPER, "kind": "work"})

    asyncio.run(run())


def test_the_desktops_variables_are_renewed_before_a_chat_opens(tmp_path, monkeypatch):
    """Not on the loop's thread: it asks a program, which may take a moment."""
    order: list = []
    monkeypatch.setattr(system, "renew_desktop_variables", lambda: order.append(("renew", threading.current_thread() is threading.main_thread())))

    class Adapter(FakeAdapter):
        async def open(self, *args, **kwargs):
            order.append("open")
            return await super().open(*args, **kwargs)

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, Adapter())
        await mgr.create(repo, "fake", {})
        await mgr.stop_all()

    asyncio.run(run())
    assert order == [("renew", False), "open"]


# ---- cards answered by their id and hash (ON-051) ----


async def _with_card(tmp_path: Path, words: str, adapter: FakeAdapter | None = None):
    """A chat in which `words` has opened what it opens."""
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    mgr = _make_manager(tmp_path, adapter or FakeAdapter(app_rules=False))
    session = await mgr.create(repo, "fake", {})
    await session.send(session.incarnation, _tb(words))
    await _wait_for(lambda: session.cards() and (session.state == "waiting" and (session.turn_id is None or words != "msgplan")))
    return mgr, session


def _records(session, kind: str) -> list[dict]:
    return [r["data"] for r in session.log.read() if r["kind"] == kind]


def _plan_card(session) -> dict:
    return next(c for c in session.cards() if json.loads(c["text"])["kind"] == "plan")


def test_every_request_is_logged_with_its_card(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan")
        records = _records(session, "request_opened")
        assert [c["id"] for c in session.cards()] == [r["request_id"] for r in records]
        for record, card in zip(records, session.cards()):
            assert card["text"] == record["card"] and card["hash"] == record["card_hash"] == hashlib.sha256(card["text"].encode()).hexdigest()
            said = json.loads(card["text"])
            assert said["id"] == record["request_id"] and said["tool"] == "Fake adapter" and card["answer_by"] == "message"
        assert [json.loads(c["text"])["deny_note"] for c in session.cards()] == [True, False]  # a plan, then a question
        await mgr.stop_all()

    asyncio.run(run())


def test_a_refusal_as_a_message_carries_a_note_where_the_tool_takes_none(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan", FakeAdapter(deny_note=False))
        assert json.loads(_plan_card(session)["text"])["deny_note"] is True
        await mgr.stop_all()

    asyncio.run(run())


def test_a_plan_taken_as_a_message_is_answered_with_the_pages_words(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan")
        card = _plan_card(session)
        outcome = await session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "send_back", "note": "shorter"})
        assert outcome == "sent_back"
        (closed,) = _records(session, "request_closed")
        assert closed == {"request_id": card["id"], "outcome": "rejected", "by": "operator", "note": "shorter"}
        sent = _records(session, "user_message")[-1]
        assert sent["blocks"] == _tb("Rejected: shorter") and sent["origin"] == "operator"
        await _wait_for(lambda: session.turn_id is None)
        assert len(session.cards()) == 1 and session.state == "waiting"  # the question stays open

        (question,) = session.cards()
        assert await session.answer_card(session.incarnation, question["id"], question["hash"], {"kind": "answers", "answers": {"q1": ["Yes"]}}) == "answered"
        assert _records(session, "user_message")[-1]["blocks"] == _tb("Yes")
        assert _records(session, "request_closed")[-1]["outcome"] == "answered"
        await _wait_for(lambda: session.state == "idle")
        await mgr.stop_all()

    asyncio.run(run())


def test_a_message_that_waits_does_not_hinder_the_answer_to_a_card(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        gate = asyncio.Event()

        async def asks(fake_sess, turn_id):
            await gate.wait()
            data = {"request_id": "mq-1", "kind": "plan", "answer_by": "message", "plan": "## P", "outside_sandbox": False}
            return [Event("request_opened", data, turn_id=turn_id), Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"mq": [asks]}))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("mq"))
        await session.send(session.incarnation, _tb("queued text"))
        gate.set()
        await _wait_for(lambda: session.state == "waiting")
        (card,) = session.cards()
        assert await session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "approve"}) == "approved"
        await _wait_for(lambda: len(_records(session, "user_message")) == 3 and session.state == "idle")
        assert [m["blocks"] for m in _records(session, "user_message")][1:] == [_tb("Approved."), _tb("queued text")]
        await mgr.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize("desk_first", [True, False])
def test_two_answers_at_once_and_one_wins_a_permission(tmp_path, desk_first):
    async def run():
        mgr, session = await _with_card(tmp_path, "perm")
        (card,) = session.cards()
        (record,) = _records(session, "request_opened")
        desk = session.answer(session.incarnation, card["id"], record["input_hash"], {"allow": True, "note": None})
        phone = session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "deny"})
        results = await asyncio.gather(*((desk, phone) if desk_first else (phone, desk)), return_exceptions=True)
        assert not isinstance(results[0], BaseException)
        assert isinstance(results[1], Refused) and results[1].code == "card_closed"
        assert [r["outcome"] for r in _records(session, "request_closed")] == ["allowed" if desk_first else "denied"]
        await _wait_for(lambda: session.state == "idle")
        await mgr.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize("first", ["approve", "send_back"])
def test_two_answers_at_once_and_one_wins_a_plan_as_a_message(tmp_path, first):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan")
        card = _plan_card(session)
        second = "send_back" if first == "approve" else "approve"
        results = await asyncio.gather(
            *(session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": kind}) for kind in (first, second)),
            return_exceptions=True,
        )
        assert results[0] == {"approve": "approved", "send_back": "sent_back"}[first]
        assert isinstance(results[1], Refused) and results[1].code == "card_closed"
        assert [m["blocks"] for m in _records(session, "user_message")][1:] == [_tb("Approved." if first == "approve" else "Rejected.")]
        assert len(_records(session, "request_closed")) == 1
        await mgr.stop_all()

    asyncio.run(run())


def test_a_hash_of_another_card_is_refused(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan")
        plan, question = session.cards()
        with pytest.raises(Refused) as refused:
            await session.answer_card(session.incarnation, plan["id"], question["hash"], {"kind": "approve"})
        assert refused.value.code == "card_closed" and len(session.cards()) == 2
        await mgr.stop_all()

    asyncio.run(run())


def test_each_refusal_has_its_code_and_leaves_the_card_open(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan")
        card = _plan_card(session)
        good = {"incarnation": session.incarnation, "card": card["id"], "hash": card["hash"], "answer": {"kind": "approve"}}

        async def refused(**changed) -> str:
            with pytest.raises(Refused) as error:
                await session.answer_card(**(good | changed))
            assert len(session.cards()) == 2 and not _records(session, "request_closed") and len(_records(session, "user_message")) == 1
            return error.value.code

        assert await refused(incarnation=session.incarnation + 1) == "stale"
        assert await refused(card="req-none") == "card_closed"
        assert await refused(hash="0" * 64) == "card_closed"
        assert await refused(answer={"kind": "allow"}) == "does_not_fit"
        session.state = "working"
        assert await refused() == "failed"
        session.state = "stopped"
        assert await refused() == "not_running"
        session.state = "waiting"

        _id, waiting = session.open_own_card({"name": "Helper", "shape": "helper", "raw": {}})
        with pytest.raises(Refused, match="Answer the request first") as error:
            await session.answer_card(**good)
        assert error.value.code == "failed" and len(session.cards()) == 3
        session.close_own_card(_id)
        await mgr.stop_all()
        with pytest.raises(Refused) as error:
            await session.answer_card(**(good | {"incarnation": session.incarnation}))
        assert error.value.code == "not_running"

    asyncio.run(run())


def test_the_desks_answer_refuses_with_the_same_codes(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "perm")
        (card,) = session.cards()
        for incarnation, input_hash_, code in ((session.incarnation + 1, "x", "stale"), (session.incarnation, "x", "card_closed")):
            with pytest.raises(Refused) as error:
                await session.answer(incarnation, card["id"], input_hash_, {"allow": True})
            assert error.value.code == code
        await mgr.stop_all()

    asyncio.run(run())


def test_bridges_own_card_has_a_text_and_is_answered_by_it(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(deny_note=False))  # the window offers a note on such a card whatever the tool can
        session = await mgr.create(repo, "fake", {})
        request_id, waiting = session.open_own_card({"name": "Helper", "shape": "helper", "raw": {"task": "look", "look_in": "folder"}})
        (card,) = session.cards()
        (record,) = _records(session, "request_opened")
        assert card["id"] == request_id and card["answer_by"] == "bridge" and record["card"] == card["text"]
        assert json.loads(card["text"])["deny_note"] is True
        assert record["card_hash"] == card["hash"] and json.loads(card["text"])["title"] == "Ask another model?"
        assert await session.answer_card(session.incarnation, request_id, card["hash"], {"kind": "deny", "note": "not now"}) == "denied"
        assert waiting.result() == {"allow": False, "note": "not now"}
        assert _records(session, "request_closed") == [{"request_id": request_id, "outcome": "denied", "by": "operator", "note": "not now"}]
        await mgr.stop_all()

    asyncio.run(run())


def test_a_card_whose_text_cannot_be_made_still_opens_and_is_answered(tmp_path, monkeypatch, caplog):
    def broken(_data):
        raise TypeError("no")

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        monkeypatch.setattr("bridge.session.card_text", broken)
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("perm"))
        await _wait_for(lambda: session.state == "waiting")
        (card,) = session.cards()
        (record,) = _records(session, "request_opened")
        assert (card["text"], card["hash"], record["card"], record["card_hash"]) == (None, None, None, None)
        assert "cannot write a card" in caplog.text
        with pytest.raises(Refused) as error:
            await session.answer_card(session.incarnation, card["id"], "", {"kind": "allow"})
        assert error.value.code == "card_closed"
        await session.answer(session.incarnation, card["id"], record["input_hash"], {"allow": True, "note": None})
        await _wait_for(lambda: session.state == "idle")
        await mgr.stop_all()

    asyncio.run(run())


def test_a_message_the_tool_does_not_take_leaves_the_card_closed_and_says_why(tmp_path):
    async def run():
        mgr, session = await _with_card(tmp_path, "msgplan")
        card = _plan_card(session)

        async def refuse(_blocks, _turn_id):
            raise AdapterError("The tool is busy.")

        session._adapter_session.send = refuse
        with pytest.raises(Refused, match="The tool is busy") as error:
            await session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "approve"})
        assert error.value.code == "failed" and [c["id"] for c in session.cards()] != [] and card["id"] not in [c["id"] for c in session.cards()]
        await mgr.stop_all()

    asyncio.run(run())


def test_a_permission_taken_as_a_message_is_refused_and_stays_open(tmp_path):
    def asks(_fake, turn_id):
        data = {"request_id": "p1", "kind": "permission", "answer_by": "message", "tool": {"name": "Bash"}, "outside_sandbox": False}
        return [Event("request_opened", data, turn_id=turn_id), Event("turn_done", {"ended": "normal"}, turn_id=turn_id)]

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(script={"odd": [asks]}, app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("odd"))
        await _wait_for(lambda: session.state == "waiting" and session.turn_id is None)
        (card,) = session.cards()
        with pytest.raises(Refused, match="cannot be answered") as error:
            await session.answer_card(session.incarnation, card["id"], card["hash"], {"kind": "allow"})
        assert error.value.code == "failed"
        assert [c["id"] for c in session.cards()] == ["p1"] and not _records(session, "request_closed")
        await mgr.stop_all()

    asyncio.run(run())


def test_no_card_is_written_for_a_chat_that_nobody_answers(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(app_rules=False))
        session = await mgr.create(repo, "fake", {})
        session.helper = {"question": "q", "kind": "folder", "lead": "x", "open": True}
        await session.send(session.incarnation, _tb("perm"), origin="lead")
        await _wait_for(lambda: session.state == "idle" and _records(session, "turn_done"))
        (record,) = _records(session, "request_opened")
        assert (record["card"], record["card_hash"]) == (None, None)
        assert [r["outcome"] for r in _records(session, "request_closed")] == ["denied"]
        with pytest.raises(Refused) as error:
            await session.answer_card(session.incarnation, record["request_id"], "", {"kind": "allow"})
        assert error.value.code == "card_closed"
        await mgr.stop_all()

    asyncio.run(run())


def test_remember_is_exact_and_ends_on_mode_change(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        async def requests(fake, turn):
            for i, (command, directory) in enumerate([
                ("cat report", "a"), ("cat report", "a"), ("cat report", "b"),
                ("cat other", "a"), ("cat report", "a"),
            ]):
                if i == 4:
                    await fake.set_option("mode", "plan")
                await fake._ask_and_wait(turn, {
                    "kind": "permission", "request_id": str(i), "answer_by": "request",
                    "remember_exact": True,
                    "tool": {"name": "bash", "command": command, "raw": {"directories": [directory]}},
                })
            return [Event("turn_done", {"ended": "normal"}, turn_id=turn)]
        mgr = _make_manager(tmp_path, FakeAdapter(script={"repeat": [requests]}, app_rules=False))
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("repeat"))
        for expected in ["0", "2", "3", "4"]:
            await _wait_for(lambda: session.state == "waiting")
            req = [r["data"] for r in session.log.read() if r["kind"] == "request_opened"][-1]
            assert req["request_id"] == expected
            await session.answer(session.incarnation, expected, req["input_hash"],
                                 {"allow": True, "remember_exact": expected == "0"})
        await _wait_for(lambda: session.state == "idle")
        assert [r["data"]["by"] for r in session.log.read() if r["kind"] == "request_closed"] == [
            "operator", "auto", "operator", "operator", "operator"]
        await mgr.stop_all()
    asyncio.run(run())
