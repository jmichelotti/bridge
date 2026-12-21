from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path

import pytest

from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.ledger import Ledger
from bridge.manager import Manager
from bridge.session import Refused

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"


def _tb(text: str) -> list[dict]:
    return [{"type": "text", "text": text}]


async def _wait_for(pred, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > deadline:
            raise TimeoutError("Timed out waiting for condition")
        await asyncio.sleep(0.01)


def _init_git_repo(repo: Path, branch: str = "main") -> None:
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", branch], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@e.com"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=repo, check=True, capture_output=True)
    (repo / "f.txt").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "f.txt"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def test_session_rename_persists_blocks_harness_override_and_survives_restart(tmp_path: Path) -> None:
    async def run() -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        data = tmp_path / "app"

        def emit_title_turn(_fake_sess, turn_id):
            return [
                Event("title", {"title": "Harness Auto Title"}, turn_id=turn_id),
                Event("text", {"text": "done", "message_id": "m1"}, turn_id=turn_id),
                Event("turn_done", {"ended": "normal"}, turn_id=turn_id),
            ]

        adapter = FakeAdapter(script={"retitle": [emit_title_turn]})
        changes = [0]
        mgr = Manager(
            data_dir=data,
            adapters={"fake": adapter},
            rules_path=data / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: changes.__setitem__(0, changes[0] + 1),
            on_needs_you=lambda _s: None,
        )
        session = await mgr.create(repo, "fake", {"effort": "high"})

        # Empty rename is refused
        with pytest.raises(Refused):
            session.rename("   ")

        # Valid rename updates title, sets title_custom, writes meta and logs title event
        new_title = mgr.rename(session.session_id, "  Auth refactor  ")
        assert new_title == "Auth refactor"
        assert session.title == "Auth refactor"
        assert session.title_custom is True

        meta = json.loads((data / "sessions" / session.session_id / "session.json").read_text(encoding="utf-8"))
        assert meta["title"] == "Auth refactor"
        assert meta["title_custom"] is True

        title_events = [r for r in session.log.read() if r["kind"] == "title"]
        assert title_events and title_events[-1]["data"]["title"] == "Auth refactor"

        # Harness-emitted title event MUST NOT overwrite custom title
        await session.send(session.incarnation, _tb("retitle"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))
        assert session.title == "Auth refactor"
        assert session.title_custom is True
        title_events_after = [r for r in session.log.read() if r["kind"] == "title"]
        assert all(r["data"]["title"] != "Harness Auto Title" for r in title_events_after)

        await mgr.stop_all()

        # Restart recovery restores title and title_custom=True
        adapter2 = FakeAdapter(script={"retitle": [emit_title_turn]})
        mgr2 = Manager(
            data_dir=data,
            adapters={"fake": adapter2},
            rules_path=data / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
        )
        await mgr2.recover_after_restart()
        recovered = mgr2.get(session.session_id)
        assert recovered.title == "Auth refactor"
        assert recovered.title_custom is True

        # Even after resume, harness title events stay blocked
        await mgr2.resume(session.session_id)
        await recovered.send(recovered.incarnation, _tb("retitle"))
        await _wait_for(
            lambda: recovered.state == "idle"
            and sum(1 for r in recovered.log.read() if r["kind"] == "turn_done") == 2
        )
        assert recovered.title == "Auth refactor"
        await mgr2.stop_all()

    asyncio.run(run())


def test_manager_summaries_include_stage2_fields(tmp_path: Path) -> None:
    repo = tmp_path / "myrepo"
    _init_git_repo(repo, branch="feat/statusline")

    async def run() -> None:
        data = tmp_path / "app"
        ledger = Ledger(data / "ledger.sqlite", PRICES)

        def on_turn(sess, usage):
            ledger.record(
                sess.session_id,
                str(sess.folder),
                sess.harness,
                sess.options.get("effort"),
                usage,
                1700000000.0,
            )

        mgr = Manager(
            data_dir=data,
            adapters={"fake": FakeAdapter()},
            rules_path=data / "rules.json",
            on_turn=on_turn,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
            ledger=ledger,
        )
        session = await mgr.create(repo, "fake", {"effort": "high"})
        await session.send(session.incarnation, _tb("hello"))
        await _wait_for(lambda: session.state == "idle" and any(r["kind"] == "turn_done" for r in session.log.read()))
        await _wait_for(lambda: mgr.summaries()[0]["git_branch"] == "feat/statusline")

        summary = mgr.summaries()[0]
        assert summary["effort"] == "high"
        assert summary["git_branch"] == "feat/statusline"
        assert summary["session_dollars"] == pytest.approx(0.0005)
        assert summary["session_unknown_turns"] == 0
        assert summary["parent_session_id"] is None
        assert summary["blueprint"] is None
        assert "append_system_prompt" not in summary

        await mgr.stop_all()

    asyncio.run(run())


def test_manager_delete_session_stops_cleans_disk_and_preserves_ledger(tmp_path: Path) -> None:
    async def run() -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        repo_file = repo / "important.txt"
        repo_file.write_text("keep me\n", encoding="utf-8")
        data = tmp_path / "app"
        ledger = Ledger(data / "ledger.sqlite", PRICES)

        def on_turn(sess, usage):
            ledger.record(
                sess.session_id,
                str(sess.folder),
                sess.harness,
                sess.options.get("effort"),
                usage,
                1700000000.0,
            )

        changes = [0]
        mgr = Manager(
            data_dir=data,
            adapters={"fake": FakeAdapter()},
            rules_path=data / "rules.json",
            on_turn=on_turn,
            on_change=lambda: changes.__setitem__(0, changes[0] + 1),
            on_needs_you=lambda _s: None,
            ledger=ledger,
        )
        sess = await mgr.create(repo, "fake", {"model": "fake-1"})
        sid = sess.session_id
        await sess.send(sess.incarnation, _tb("hello"))
        await _wait_for(
            lambda: sess.state == "idle"
            and any(r["kind"] == "turn_done" for r in sess.log.read())
        )

        # Create an attachment under Bridge's attachments/<sid>/
        att_dir = data / "attachments" / sid
        att_dir.mkdir(parents=True)
        (att_dir / "note.txt").write_text("attached\n", encoding="utf-8")
        sess_dir = data / "sessions" / sid
        assert sess_dir.is_dir()
        assert ledger.session_totals(sid)["turns"] == 1

        changes_before = changes[0]
        await mgr.delete_session(sid)

        assert changes[0] > changes_before
        assert mgr.summaries() == []
        with pytest.raises(KeyError):
            mgr.get(sid)
        assert not sess_dir.exists()
        assert not att_dir.exists()
        # Repo files and ledger history MUST remain intact
        assert repo_file.read_text(encoding="utf-8") == "keep me\n"
        assert ledger.session_totals(sid)["turns"] == 1
        assert ledger.session_totals(sid)["dollars"] == pytest.approx(0.0005)

        # Deleting an unknown session raises KeyError
        with pytest.raises(KeyError):
            await mgr.delete_session("does-not-exist")

        # Deleted session does not reappear after restart recovery
        mgr2 = Manager(
            data_dir=data,
            adapters={"fake": FakeAdapter()},
            rules_path=data / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
            ledger=ledger,
        )
        await mgr2.recover_after_restart()
        assert mgr2.summaries() == []
        await mgr2.stop_all()
        await mgr.stop_all()

    asyncio.run(run())
