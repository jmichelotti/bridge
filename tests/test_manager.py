import asyncio
from pathlib import Path

from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.manager import Manager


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
