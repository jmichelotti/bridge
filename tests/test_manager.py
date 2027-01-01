import asyncio
import contextlib
import json
import re
from pathlib import Path

import pytest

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


def test_resume_after_failed_bumps_incarnation_and_reuses_log(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        session = await mgr.create(repo, "fake", {})
        old_inc = session.incarnation
        old_log_path = session.log.path

        await session.send(session.incarnation, _tb("crash"))
        await _wait_for(lambda: session.state == "failed")
        seq_before = session.log.last_seq

        resumed = await mgr.resume(session.session_id)
        assert resumed is session
        assert resumed.incarnation == old_inc + 1
        assert resumed.log.path == old_log_path
        assert resumed.state == "idle"
        assert resumed.log.last_seq > seq_before

        await resumed.send(resumed.incarnation, _tb("after resume"))
        await _wait_for(
            lambda: resumed.state == "idle"
            and any(r["kind"] == "text" and "echo: after resume" in r["data"]["text"] for r in resumed.log.read())
        )
        await mgr.stop_all()

    asyncio.run(run())


def test_a_chat_that_was_never_answered_begins_anew(tmp_path):
    """There is nothing to go on with then, and Claude Code says that it knows no such conversation (tried on 2026-12-26)."""

    async def run():
        repo, adapter = tmp_path / "repo", FakeAdapter()
        repo.mkdir()
        mgr = _make_manager(tmp_path, adapter)
        session = await mgr.create(repo, "fake", {})
        first = session.harness_session_id
        await session.stop()
        await mgr.resume(session.session_id)
        assert adapter.opened[-1].resume_id is None and session.harness_session_id != first

        await session.send(session.incarnation, _tb("hello"))
        await _wait_for(lambda: session.state == "idle")
        known = session.harness_session_id
        await session.stop()
        await mgr.resume(session.session_id)
        assert adapter.opened[-1].resume_id == known == session.harness_session_id
        await mgr.stop_all()

    asyncio.run(run())


def test_stop_all_closes_the_chats_side_by_side_and_one_failure_stops_no_other(tmp_path):
    """Four chats took ten seconds, one after the other (2026-12-23), and a new Bridge was waiting."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        chats = [await mgr.create(repo, "fake", {}) for _ in range(4)]
        at_once = most = 0

        def slow(close, fails: bool):
            async def f():
                nonlocal at_once, most
                at_once += 1
                most = max(most, at_once)
                await asyncio.sleep(0.05)
                at_once -= 1
                await close()
                if fails:
                    raise RuntimeError("this one does not close")

            return f

        for i, chat in enumerate(chats):
            chat.stop = slow(chat.stop, fails=i == 0)
        await mgr.stop_all()
        assert most == 4
        assert [chat.state for chat in chats] == ["stopped"] * 4

    asyncio.run(run())


def test_recover_after_restart_marks_all_stopped(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr1 = _make_manager(tmp_path, FakeAdapter())
        s1 = await mgr1.create(repo, "fake", {"model": "fake-2"})
        await s1.send(s1.incarnation, _tb("hello"))
        await _wait_for(lambda: s1.state == "idle" and any(r["kind"] == "turn_done" for r in s1.log.read()))
        sid = s1.session_id
        # Simulate crash / restart without clean stop
        await mgr1.stop_all()

        mgr2 = _make_manager(tmp_path, FakeAdapter())
        await mgr2.recover_after_restart()
        summaries = mgr2.summaries()
        assert len(summaries) == 1
        assert summaries[0]["session_id"] == sid
        assert summaries[0]["state"] == "stopped"
        assert summaries[0]["model"] == "fake-2"

        # Can resume recovered session
        resumed = await mgr2.resume(sid)
        assert resumed.state == "idle"
        await mgr2.stop_all()

    asyncio.run(run())


def test_probe_caches_options_without_sending_a_prompt(tmp_path):
    async def run():
        send_called = False

        class TrackingFakeAdapter(FakeAdapter):
            async def open(self, folder, options, resume_id, emit):
                sess = await super().open(folder, options, resume_id, emit)
                orig_send = sess.send

                async def wrapped_send(blocks, turn_id):
                    nonlocal send_called
                    send_called = True
                    return await orig_send(blocks, turn_id)

                sess.send = wrapped_send  # type: ignore[method-assign]
                return sess

        mgr = _make_manager(tmp_path, TrackingFakeAdapter())
        assert mgr.cached_options("fake") is None
        opts = await mgr.probe("fake")
        assert isinstance(opts, list) and len(opts) >= 3
        assert {o["name"] for o in opts} >= {"model", "effort", "mode"}
        assert mgr.cached_options("fake") == opts
        assert send_called is False
        assert (tmp_path / "app" / "probe").is_dir()

    asyncio.run(run())


def test_add_unsandboxed_applies_to_a_running_session(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()

        async def worktree_perm(fake_sess, turn_id):
            ans = await fake_sess._ask_and_wait(
                turn_id,
                {
                    "request_id": f"req-{turn_id}",
                    "kind": "permission",
                    "answer_by": "request",
                    "tool": {
                        "name": "run_command",
                        "shape": "command",
                        "command": "git worktree list",
                        "raw": {"CommandLine": "git worktree list", "BypassSandbox": True},
                    },
                    "outside_sandbox": True,
                },
            )
            return [Event("turn_done", {"ended": "normal" if ans else "interrupted"}, turn_id=turn_id)]

        mgr = _make_manager(tmp_path, FakeAdapter(script={"wt": [worktree_perm]}, app_rules=True))
        session = await mgr.create(repo, "fake", {})

        # First attempt asks because "git worktree list" is not in the default unsandboxed list
        await session.send(session.incarnation, _tb("wt"))
        await _wait_for(lambda: session.state == "waiting")
        req_rec = [r for r in session.log.read() if r["kind"] == "request_opened"][-1]

        # Add to unsandboxed list while session is running, then answer the first request
        mgr.add_unsandboxed("git worktree list")
        await session.answer(
            session.incarnation,
            req_rec["data"]["request_id"],
            req_rec["data"]["input_hash"],
            {"allow": True, "note": None},
        )
        await _wait_for(lambda: session.state == "idle")

        # Second attempt in the SAME running session is now auto-allowed
        await session.send(session.incarnation, _tb("wt"))
        await _wait_for(
            lambda: session.state == "idle"
            and sum(1 for r in session.log.read() if r["kind"] == "turn_done") == 2
        )
        closed = [r for r in session.log.read() if r["kind"] == "request_closed"]
        assert closed[-1]["data"]["by"] == "auto"
        assert closed[-1]["data"]["rule"] == "unsandboxed list"
        await mgr.stop_all()

    asyncio.run(run())


def test_session_timestamps_track_activity_and_ignore_stop_rename_and_backfill(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        s_older = await mgr.create(repo, "fake", {}, title="Zeta First")
        await asyncio.sleep(0.02)
        s_newer = await mgr.create(repo, "fake", {}, title="Alpha Second")

        by_id = {s["session_id"]: s for s in mgr.summaries()}
        assert by_id[s_older.session_id]["created_at"] is not None
        assert by_id[s_older.session_id]["last_active_at"] is not None
        assert by_id[s_newer.session_id]["last_active_at"] > by_id[s_older.session_id]["last_active_at"]
        assert [s["session_id"] for s in mgr.summaries()] == [s_newer.session_id, s_older.session_id]

        # Sending a turn in s_older advances s_older.last_active_at past s_newer
        older_created_before = s_older.created_at
        await asyncio.sleep(0.02)
        await s_older.send(s_older.incarnation, _tb("hello again"))
        await _wait_for(
            lambda: s_older.state == "idle"
            and any(r["kind"] == "turn_done" for r in s_older.log.read())
        )
        assert s_older.created_at == older_created_before
        assert s_older.last_active_at > s_newer.last_active_at
        assert [s["session_id"] for s in mgr.summaries()] == [s_older.session_id, s_newer.session_id]

        # Renaming, auto-titling, and stopping s_newer must NOT advance its last_active_at
        newer_active_before = s_newer.last_active_at
        older_active_before = s_older.last_active_at
        await asyncio.sleep(0.02)
        s_newer.apply_auto_title("Auto Title Should Not Bump")
        assert s_newer.last_active_at == newer_active_before
        mgr.rename(s_newer.session_id, "Renamed Should Not Bump")
        assert s_newer.last_active_at == newer_active_before
        await s_newer.stop()
        assert s_newer.last_active_at == newer_active_before
        await s_older.stop()
        assert s_older.last_active_at == older_active_before
        assert [s["session_id"] for s in mgr.summaries()] == [s_older.session_id, s_newer.session_id]

        # Resuming s_newer is real activity and moves it ahead of s_older while preserving created_at
        newer_created_before = s_newer.created_at
        await asyncio.sleep(0.02)
        await mgr.resume(s_newer.session_id)
        assert s_newer.created_at == newer_created_before
        assert s_newer.last_active_at > s_older.last_active_at
        assert [s["session_id"] for s in mgr.summaries()] == [s_newer.session_id, s_older.session_id]

        await mgr.stop_all()

    asyncio.run(run())


def test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title(tmp_path):
    import json

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        sessions_root = tmp_path / "app" / "sessions"

        # 1. Legacy session whose dir sorts first, had real work at ts=1000,
        #    then lost-request cleanup, crash-recovery stop, and ON-016 title backfill much later.
        s1_dir = sessions_root / "aaaa11111111"
        s1_dir.mkdir(parents=True)
        (s1_dir / "session.json").write_text(
            json.dumps(
                {
                    "session_id": "aaaa11111111",
                    "folder": str(repo),
                    "harness": "fake",
                    "options": {},
                    "title": "Alpha Old",
                    "incarnation": 1,
                }
            ),
            encoding="utf-8",
        )
        s1_events = [
            {"seq": 1, "ts": 900.0, "kind": "state", "data": {"state": "starting", "incarnation": 1}},
            {"seq": 2, "ts": 950.0, "kind": "user_message", "data": {"blocks": [{"type": "text", "text": "hi"}]}},
            {"seq": 3, "ts": 1000.0, "kind": "turn_done", "data": {"ended": "normal"}},
            {"seq": 4, "ts": 8999.0, "kind": "request_closed", "data": {"request_id": "r1", "outcome": "lost", "by": "auto"}},
            {"seq": 5, "ts": 9000.0, "kind": "state", "data": {"state": "stopped", "incarnation": 1}},
            {"seq": 6, "ts": 9500.0, "kind": "title", "data": {"title": "Backfilled Title"}},
        ]
        (s1_dir / "events.jsonl").write_text(
            "\n".join(json.dumps(e) for e in s1_events) + "\n", encoding="utf-8"
        )

        # 2. Legacy session whose dir sorts last, was active at ts=5000, never wrote state=stopped
        #    so recover_after_restart() will append state=stopped at wall-clock now.
        s2_dir = sessions_root / "zzzz99999999"
        s2_dir.mkdir(parents=True)
        (s2_dir / "session.json").write_text(
            json.dumps(
                {
                    "session_id": "zzzz99999999",
                    "folder": str(repo),
                    "harness": "fake",
                    "options": {},
                    "title": "Zeta Recent",
                    "incarnation": 1,
                }
            ),
            encoding="utf-8",
        )
        s2_events = [
            {"seq": 1, "ts": 4900.0, "kind": "state", "data": {"state": "starting", "incarnation": 1}},
            {"seq": 2, "ts": 5000.0, "kind": "state", "data": {"state": "idle", "incarnation": 1}},
        ]
        (s2_dir / "events.jsonl").write_text(
            "\n".join(json.dumps(e) for e in s2_events) + "\n", encoding="utf-8"
        )

        # 3. Edge-case session with no events.jsonl but metadata timestamps
        s3_dir = sessions_root / "mmmm55555555"
        s3_dir.mkdir(parents=True)
        (s3_dir / "session.json").write_text(
            json.dumps(
                {
                    "session_id": "mmmm55555555",
                    "folder": str(repo),
                    "harness": "fake",
                    "options": {},
                    "title": "Middle Meta",
                    "incarnation": 1,
                    "created_at": 2400.0,
                    "last_active_at": 2500.0,
                }
            ),
            encoding="utf-8",
        )

        mgr = _make_manager(tmp_path, FakeAdapter())
        await mgr.recover_after_restart()
        summaries = mgr.summaries()
        by_id = {s["session_id"]: s for s in summaries}

        assert by_id["aaaa11111111"]["created_at"] == 900.0
        assert by_id["aaaa11111111"]["last_active_at"] == 1000.0
        assert by_id["zzzz99999999"]["created_at"] == 4900.0
        assert by_id["zzzz99999999"]["last_active_at"] == 5000.0
        assert by_id["mmmm55555555"]["created_at"] == 2400.0
        assert by_id["mmmm55555555"]["last_active_at"] == 2500.0
        assert [s["session_id"] for s in summaries] == [
            "zzzz99999999",
            "mmmm55555555",
            "aaaa11111111",
        ]

    asyncio.run(run())


def test_probe_uses_probe_options_hook(tmp_path):
    async def run():
        opened = False
        seen_dirs = []

        class HookAdapter(FakeAdapter):
            async def open(self, folder, options, resume_id, emit):
                nonlocal opened
                opened = True
                return await super().open(folder, options, resume_id, emit)

            async def probe_options(self, folder):
                seen_dirs.append(folder)
                return [{"name": "model", "choices": [{"value": "m1", "label": "M1"}]}]

        mgr = _make_manager(tmp_path, HookAdapter(name="hooked"))
        opts = await mgr.probe("hooked")
        assert opts == [{"name": "model", "choices": [{"value": "m1", "label": "M1"}]}]
        assert mgr.cached_options("hooked") == opts
        assert opened is False
        assert seen_dirs == [tmp_path / "app" / "probe"]

    asyncio.run(run())


def _effort_options(model: str, by_model: dict[str, list[str]]) -> list[dict]:
    return [
        {"name": "model", "label": "Model", "value": model, "choices": [{"value": m, "label": m} for m in by_model]},
        {
            "name": "effort",
            "label": "Effort",
            "value": "low",
            "choices": [{"value": e, "label": e} for e in by_model.get(model, [])],
            "choices_by_model": {m: [{"value": e, "label": e} for e in efforts] for m, efforts in by_model.items()},
        },
    ]


def _options_cache_run(tmp_path: Path, harness: str) -> list[dict]:
    probe_map = {"m-a": ["low", "medium", "high"], "m-b": ["low", "high"], "m-c": ["minimal"]}
    live = _effort_options("m-b", {"m-b": ["low", "medium", "high", "max"]})

    class OptionsAdapter(FakeAdapter):
        async def probe_options(self, folder):
            return _effort_options("m-a", probe_map)

        async def open(self, folder, options, resume_id, emit):
            sess = await super().open(folder, options, resume_id, emit)
            await emit(Event("options", {"options": live}))
            return sess

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, OptionsAdapter(name=harness))
        await mgr.probe(harness)
        effort = next(o for o in mgr.cached_options(harness) if o["name"] == "effort")
        assert set(effort["choices_by_model"]) == {"m-a", "m-b", "m-c"}
        await mgr.create(repo, harness, {})
        await _wait_for(lambda: mgr.cached_options(harness)[0]["value"] == "m-b")
        cached = mgr.cached_options(harness)
        await mgr.stop_all()
        return cached

    return asyncio.run(run())


def test_opencode_session_options_merge_per_model_efforts_into_cache(tmp_path):
    cached = _options_cache_run(tmp_path, "opencode")
    effort = next(o for o in cached if o["name"] == "effort")
    by_model = {m: [c["value"] for c in cs] for m, cs in effort["choices_by_model"].items()}
    assert by_model == {
        "m-a": ["low", "medium", "high"],
        "m-b": ["low", "medium", "high", "max"],
        "m-c": ["minimal"],
    }
    assert [c["value"] for c in effort["choices"]] == ["low", "medium", "high", "max"]


def test_non_opencode_session_options_replace_cache(tmp_path):
    cached = _options_cache_run(tmp_path, "fake2")
    assert cached == _effort_options("m-b", {"m-b": ["low", "medium", "high", "max"]})


class _VersionedAdapter(FakeAdapter):
    """Reports the model list of whichever CLI version is installed (ON-026)."""

    def __init__(self, models: list[str], version: str) -> None:
        super().__init__(name="versioned")
        self.models = models
        self.version = version
        self.probes = 0
        self.fail = False
        self.emitters: list = []

    def options_signature(self) -> str:
        return self.version

    def model_options(self, value: str) -> list[dict]:
        return _effort_options(value, {m: ["low", "high"] for m in self.models})

    async def probe_options(self, folder):
        self.probes += 1
        if self.fail:
            raise RuntimeError("CLI is being replaced")
        return self.model_options(self.models[0])

    async def open(self, folder, options, resume_id, emit):
        sess = await super().open(folder, options, resume_id, emit)
        opts = self.model_options(options.get("model") or self.models[0])
        await emit(Event("options", {"options": opts}))
        self.emitters.append(lambda: emit(Event("options", {"options": opts})))
        return sess


@contextlib.asynccontextmanager
async def _stopping(mgr: Manager):
    """Stop the manager's sessions even when the test fails, which would hang."""
    try:
        yield mgr
    finally:
        await mgr.stop_all()


def _cached_models(mgr: Manager) -> list[str]:
    return [c["value"] for c in mgr.cached_options("versioned")[0]["choices"]]


def test_stale_options_refresh_once_after_cli_update_and_keep_last_choice(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        adapter = _VersionedAdapter(["old", "old-2"], "v1")
        async with _stopping(_make_manager(tmp_path, adapter)) as mgr:
            await mgr.create(repo, "versioned", {"model": "old-2"})
            await mgr.refresh_stale_options()
            assert adapter.probes == 0

        # The CLI is updated, then Bridge starts again on the same data.
        updated = _VersionedAdapter(["new", "old-2"], "v2")
        mgr2 = _make_manager(tmp_path, updated)
        pushed: list = []
        mgr2.on_harness_options = lambda harness, options: pushed.append((harness, options))
        await mgr2.refresh_stale_options()
        await mgr2.refresh_stale_options()
        assert updated.probes == 1
        assert _cached_models(mgr2) == ["new", "old-2"]
        assert mgr2.cached_options("versioned")[0]["value"] == "old-2"
        assert pushed == [("versioned", mgr2.cached_options("versioned"))]

    asyncio.run(run())


def test_failed_refresh_keeps_cache_and_waits_for_next_cli_change(tmp_path):
    async def run():
        adapter = _VersionedAdapter(["old"], "v1")
        async with _stopping(_make_manager(tmp_path, adapter)) as mgr:
            await mgr.probe("versioned")
            adapter.models, adapter.version, adapter.fail = ["new"], "v2-partial", True
            await mgr.refresh_stale_options()
            await mgr.refresh_stale_options()
            assert adapter.probes == 2
            assert _cached_models(mgr) == ["old"]
            adapter.version, adapter.fail = "v2", False
            await mgr.refresh_stale_options()
            assert _cached_models(mgr) == ["new"]

    asyncio.run(run())


def test_session_on_old_cli_does_not_overwrite_newer_options(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        adapter = _VersionedAdapter(["old"], "v1")
        async with _stopping(_make_manager(tmp_path, adapter)) as mgr:
            await mgr.create(repo, "versioned", {})
            adapter.models, adapter.version = ["new"], "v2"
            await adapter.emitters[0]()
            await mgr.refresh_stale_options()
            assert _cached_models(mgr) == ["new"]
            await adapter.emitters[0]()
            assert _cached_models(mgr) == ["new"]

    asyncio.run(run())


def test_new_session_after_cli_update_pushes_the_new_list(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        adapter = _VersionedAdapter(["old"], "v1")
        async with _stopping(_make_manager(tmp_path, adapter)) as mgr:
            await mgr.probe("versioned")
            pushed: list = []
            mgr.on_harness_options = lambda harness, options: pushed.append(harness)
            await mgr.create(repo, "versioned", {})
            assert pushed == []
            adapter.models, adapter.version = ["new"], "v2"
            await mgr.create(repo, "versioned", {})
            assert pushed == ["versioned"]
            assert _cached_models(mgr) == ["new"]
            await mgr.refresh_stale_options()
            assert adapter.probes == 1

    asyncio.run(run())


def test_harness_never_used_is_not_probed_in_the_background(tmp_path):
    adapter = _VersionedAdapter(["new"], "v1")
    mgr = _make_manager(tmp_path, adapter)
    asyncio.run(mgr.refresh_stale_options())
    assert adapter.probes == 0


def test_a_blueprints_first_message_is_not_the_operators(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        mgr.blueprints.save("---\nname: b1\ndescription: d\nbridge:\n  harness: fake\n  starter_prompt: ask GLM 5.3 about it\n---\nBe brief.\n")
        session, sent = await mgr.launch_blueprint("library:b1", repo, parent_session_id="p1", relation="blueprint")
        assert sent
        [message] = [r for r in session.log.read() if r["kind"] == "user_message"]
        assert message["data"]["origin"] == "blueprint"
        assert mgr.summaries()[0]["relation"] == "blueprint"
        await mgr.stop_all()

    asyncio.run(run())


def test_a_chat_that_is_launched_from_a_triage_chat(tmp_path):
    """The service says so, whatever the page asks for (ON-047)."""

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter(asks_helpers=True))
        for name, tools in (("sorter", "  bridge_tools: triage\n"), ("plain", "")):
            mgr.blueprints.save(f"---\nname: {name}\ndescription: d\nbridge:\n  harness: fake\n{tools}  starter_prompt: Go.\n---\nBe brief.\n")
        triage, _ = await mgr.launch_blueprint("library:sorter", repo, auto_send=False)
        plain, _ = await mgr.launch_blueprint("library:plain", repo, auto_send=False)
        assert (triage.relation, triage.prompted) == (None, False)  # it is no such chat itself

        async def _made(parent, relation, **more):
            chat = await mgr.create(repo, "fake", {}, parent_session_id=parent, relation=relation, **more)
            return chat.relation, chat.prompted

        assert await _made(triage.session_id, "handoff") == ("offer", True) == await _made(triage.session_id, "blueprint") == await _made(triage.session_id, None)
        assert await _made(plain.session_id, "handoff") == ("handoff", False) and await _made("gone", "blueprint") == ("blueprint", False)
        helper = {"question": "x", "kind": "folder", "lead": triage.session_id, "open": True}
        assert await _made(triage.session_id, "helper", helper=helper) == ("helper", False)

        chat, sent = await mgr.launch_blueprint("library:plain", repo, parent_session_id=triage.session_id, relation="blueprint", auto_send=False, session_id="chosenbefore")
        assert (chat.session_id, chat.relation, chat.prompted, sent) == ("chosenbefore", "offer", True, False)
        await mgr.stop_all()

    asyncio.run(run())


def test_an_agent_that_needs_the_tools(tmp_path):
    """Bridge's own tools go only to a harness that takes them, and not beside a limited list of tools (ON-047)."""
    agent = "---\nname: b1\ndescription: d\nbridge:\n  harness: fake\n  bridge_tools: triage\n---\nBe brief.\n"
    refused = pytest.raises(Refused, match=re.escape("This agent needs Bridge's own tools. Choose a supported harness without a limited tool list."))

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        without = _make_manager(tmp_path / "without", FakeAdapter())
        without.blueprints.save(agent)
        with refused:
            await without.launch_blueprint("library:b1", repo)

        mgr = _make_manager(tmp_path / "with", FakeAdapter(asks_helpers=True))
        mgr.blueprints.save(agent)
        mgr.blueprints.save(agent.replace("name: b1", "name: b2").replace("description: d", "description: d\ntools: Read"))
        for name, options in (("b1", {"tools": "Read, Grep"}), ("b2", {})):
            with refused:
                await mgr.launch_blueprint(f"library:{name}", repo, options=options)
        assert without.summaries() == [] == mgr.summaries()

        session, _sent = await mgr.launch_blueprint("library:b2", repo, options={"tools": ""})
        assert session.blueprint["bridge_tools"] == ["triage"] and "tools" not in session.options
        await mgr.stop_all()

    asyncio.run(run())


def test_every_record_is_told_and_a_broken_listener_harms_no_chat(tmp_path):
    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        heard = []

        def listen(session, record):
            heard.append((session.session_id, record["kind"], record["seq"]))
            raise RuntimeError("the picture is broken")

        mgr.on_record = listen
        session = await mgr.create(repo, "fake", {})
        await session.send(session.incarnation, _tb("hello"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))
        assert heard == [(session.session_id, r["kind"], r["seq"]) for r in session.log.read()]
        await mgr.stop_all()

        again = _make_manager(tmp_path, FakeAdapter())  # sessions that are loaded again tell too
        heard.clear()
        again.on_record = listen
        await again.recover_after_restart()
        await again.resume(session.session_id)
        assert heard and heard[-1][1] == "state"
        await again.stop_all()

    asyncio.run(run())


def test_a_chat_is_at_work_beside_its_turn_too(tmp_path):
    """All of that ends with Bridge, so whoever closes it has to know (ON-044)."""

    async def run():
        mgr = _make_manager(tmp_path, FakeAdapter())
        lead, helper = [await mgr.create(tmp_path, "fake", {}) for _ in range(2)]
        helper.helper = {"question": "q1", "kind": "web", "lead": lead.session_id, "open": True}

        def at_work() -> list[str]:
            return [s["session_id"] for s in mgr.summaries() if s["at_work"]]

        assert at_work() == []
        await lead.send(lead.incarnation, _tb("question"))
        await _wait_for(lambda: lead.state == "waiting")
        assert at_work() == [lead.session_id]
        await lead.interrupt(lead.incarnation)
        await _wait_for(lambda: lead.state == "idle")
        assert at_work() == []

        await lead.send(lead.incarnation, _tb("background"))
        await _wait_for(lambda: lead.state == "idle" and lead.background)
        assert at_work() == [lead.session_id]  # its turn is over, and a command goes on
        await lead.send(lead.incarnation, _tb("background done"))
        await _wait_for(lambda: lead.state == "idle" and not lead.background)
        assert at_work() == []

        lead.work_out = True  # handed over, and the report is not there
        assert at_work() == [lead.session_id]
        lead.work_out = False
        await helper.send(helper.incarnation, _tb("long"), origin="lead")
        assert at_work() == [lead.session_id]  # one chat, not two
        await mgr.stop_all()

    asyncio.run(run())


def test_the_deck_of_a_real_session(tmp_path):
    """The feed with a real session, manager and fake harness: a card, its answer, the end."""
    from bridge.deck import DeckFeed

    async def run():
        repo = tmp_path / "repo"
        repo.mkdir()
        mgr = _make_manager(tmp_path, FakeAdapter())
        feed = DeckFeed(mgr.sessions, lambda harness, model: model.upper())
        mgr.on_record = feed.on_record

        def now():
            feed.take_changes()
            return [(a["state"], a["doing"], a["model"]) for a in feed.snapshot()["agents"]]

        try:
            session = await mgr.create(repo, "fake", {})
            assert now() == [("new", "Nothing sent yet", "FAKE-1")]
            await session.send(session.incarnation, _tb("perm"))
            await _wait_for(lambda: session.state == "waiting")
            assert now() == [("needs_you", "Wants to run: git push origin main", "FAKE-1")]
            request = next(r for r in session.log.read() if r["kind"] == "request_opened")["data"]
            await session.answer(session.incarnation, request["request_id"], request["input_hash"], {"allow": True, "note": None})
            await _wait_for(lambda: session.state == "idle")
            assert now() == [("done", "Done. Waiting for your next message", "FAKE-1")]
            assert [(m["kind"], m["text"]) for m in feed.snapshot()["messages"]] == [("ask", "Wants to run: git push origin main"), ("answer", "Allowed")]
            await session.stop()
            assert now() == []
        finally:
            await mgr.stop_all()

    asyncio.run(run())


@pytest.mark.parametrize(
    "offered, last, shown",
    [(["default", "native-auto", "plan"], "default", "native-auto"), (["default", "native-auto", "plan"], "plan", "native-auto"), (["default", "plan"], "default", "default")],
)
def test_a_new_agy_chat_begins_in_native_auto_where_it_is_offered(tmp_path, offered, last, shown):
    manager = _make_manager(tmp_path, FakeAdapter(name="agy"))
    options = [{"name": "mode", "value": last, "choices": [{"value": v, "label": v} for v in offered]}]
    manager._record_options("agy", options)
    assert manager.cached_options("agy")[0]["value"] == shown
    assert options[0]["value"] == last
    # What an older Bridge has kept still names the last mode.
    manager._cache_path.write_text(json.dumps({"agy": options}), encoding="utf-8")
    assert _make_manager(tmp_path, FakeAdapter(name="agy")).cached_options("agy")[0]["value"] == shown

