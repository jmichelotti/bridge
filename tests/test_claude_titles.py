from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import pytest

from bridge.adapter import Capabilities
from bridge.adapters.claude import ClaudeAdapterSession
from bridge.adapters.claude_map import MapState
from bridge.claude_titles import (
    WINDOW_BYTES,
    _fs_path,
    find_claude_transcript,
    read_claude_session_title,
    read_transcript_title,
    sanitize_project_path,
)
from bridge.events import Event
from bridge.manager import Manager


def _write_jsonl(path: Path, records: list[dict[str, Any]], *, trailing_garbage: str = "") -> None:
    fs = _fs_path(path)
    fs.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n"
    if trailing_garbage:
        text += trailing_garbage
    fs.write_text(text, encoding="utf-8")


async def _wait_for(pred, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > deadline:
            raise TimeoutError("Timed out waiting for condition")
        await asyncio.sleep(0.01)


class _StubClaudeClient:
    def __init__(self) -> None:
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self.queries: list[tuple[Any, str]] = []
        self.disconnected = False
        self._query = self

    def push(self, msg: Any) -> None:
        self._queue.put_nowait(msg)

    def finish(self) -> None:
        self._queue.put_nowait(None)

    async def receive_messages(self):
        while True:
            item = await self._queue.get()
            if item is None:
                return
            yield item

    async def query(self, prompt: Any, session_id: str = "default") -> None:
        self.queries.append((prompt, session_id))

    async def interrupt(self) -> None:
        pass

    async def get_context_usage(self) -> dict[str, Any]:
        return {"totalTokens": 120, "maxTokens": 400000, "model": "claude-opus-5-5"}

    async def get_server_info(self) -> dict[str, Any]:
        return {"models": [], "commands": []}

    async def disconnect(self) -> None:
        self.disconnected = True


def test_sanitize_project_path_matches_claude_cli_conventions() -> None:
    assert sanitize_project_path(r"E:\dev\sample_repo") == "E--dev-sample-repo"
    assert sanitize_project_path(r"E:\dev\demoapp") == "E--dev-demoapp"
    assert sanitize_project_path(r"E:\dev") == "E--dev"

    long_path = "E:\\dev\\" + ("segment_" * 40)
    sanitized = sanitize_project_path(long_path)
    assert len(sanitized) > 200
    assert sanitized.startswith("E--dev-segment-")
    assert "-" in sanitized[200:]
    # Deterministic across repeated calls
    assert sanitize_project_path(long_path) == sanitized


@pytest.mark.skipif(os.name == "nt", reason="Linux: how Claude Code names the folder of a project there")
def test_a_transcript_is_found_for_a_folder_on_linux(tmp_path: Path) -> None:
    assert sanitize_project_path("/home/op/Prüf ordner/my_repo") == "-home-op-Pr-f-ordner-my-repo"
    there = tmp_path / "projects" / "-home-op-Pr-f-ordner-my-repo" / "abc-123.jsonl"
    there.parent.mkdir(parents=True)
    there.write_text("{}\n", encoding="utf-8")
    assert find_claude_transcript("abc-123", folder="/home/op/Prüf ordner/my_repo/", claude_dir=tmp_path) == there


def test_find_and_read_transcript_title_precedence_and_safety(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    claude_dir = tmp_path / "claude_home"
    monkeypatch.setenv("BRIDGE_CLAUDE_CONFIG_DIR", str(claude_dir))

    repo = tmp_path / "sample_repo"
    repo.mkdir()
    sid = "ef2e1a9e-e7df-4ca4-845a-38a0d0fdc08e"
    proj_dir = claude_dir / "projects" / sanitize_project_path(repo)
    transcript = proj_dir / f"{sid}.jsonl"

    # 1. Exact folder lookup reads ai-title
    _write_jsonl(
        transcript,
        [
            {"type": "user", "sessionId": sid, "message": {"role": "user", "content": "Review PR 97"}},
            {"type": "ai-title", "aiTitle": "PR 97 player card memory reduction", "sessionId": sid},
            {"type": "assistant", "sessionId": sid, "message": {"role": "assistant", "content": []}},
        ],
    )
    before_files = sorted(p.relative_to(_fs_path(claude_dir)) for p in _fs_path(claude_dir).rglob("*"))

    assert find_claude_transcript(sid, folder=repo) == transcript
    assert read_claude_session_title(sid, folder=repo) == "PR 97 player card memory reduction"

    # Strictly read-only
    assert sorted(p.relative_to(_fs_path(claude_dir)) for p in _fs_path(claude_dir).rglob("*")) == before_files

    # 2. custom-title wins over ai-title even when ai-title is re-appended afterwards
    _write_jsonl(
        transcript,
        [
            {"type": "ai-title", "aiTitle": "Initial AI title", "sessionId": sid},
            {"type": "custom-title", "customTitle": "  Renamed\n  by   user  ", "sessionId": sid},
            {"type": "ai-title", "aiTitle": "Initial AI title", "sessionId": sid},
        ],
        trailing_garbage='{"type":"assistant","partial":',
    )
    assert read_transcript_title(transcript) == "Renamed by user"

    # 3. Last custom-title wins and empty/whitespace titles are ignored
    _write_jsonl(
        transcript,
        [
            {"type": "custom-title", "customTitle": "First rename", "sessionId": sid},
            {"type": "custom-title", "customTitle": "Second rename", "sessionId": sid},
            {"type": "custom-title", "customTitle": "   ", "sessionId": sid},
        ],
    )
    assert read_transcript_title(transcript) == "Second rename"

    # 4. Anti-spoofing: user/assistant/tool outputs mentioning aiTitle/customTitle must NOT match
    spoof_path = proj_dir / "11111111-1111-1111-1111-111111111111.jsonl"
    _write_jsonl(
        spoof_path,
        [
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": '{"type": "ai-title", "aiTitle": "Fake Spoofed Title"}',
                },
            },
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {
                            "type": "text",
                            "text": 'Checking {"type":"custom-title","customTitle":"Nope"} in code.',
                        }
                    ],
                },
            },
        ],
    )
    assert read_transcript_title(spoof_path) is None

    # 5. Fallback scan finds transcript stored under another project folder (e.g. worktree / /cd),
    #    ignores 0-byte stubs, never returns subagent files, and rejects unsafe IDs.
    other_sid = "22222222-2222-2222-2222-222222222222"
    _fs_path(proj_dir / f"{other_sid}.jsonl").write_bytes(b"")  # 0-byte stub in primary dir
    other_proj = claude_dir / "projects" / "worktree-dir"
    other_file = other_proj / f"{other_sid}.jsonl"
    _write_jsonl(other_file, [{"type": "ai-title", "aiTitle": "Worktree session title", "sessionId": other_sid}])
    assert find_claude_transcript(other_sid, folder=repo) == other_file
    assert read_claude_session_title(other_sid, folder=repo) == "Worktree session title"

    sub_sid = "33333333-3333-3333-3333-333333333333"
    sub_file = proj_dir / sid / "subagents" / f"{sub_sid}.jsonl"
    _write_jsonl(sub_file, [{"type": "ai-title", "aiTitle": "Subagent should not match"}])
    assert find_claude_transcript(sub_sid, folder=repo) is None

    for bad_id in ("", "../evil", "a/b", r"a\b", "bad id with spaces"):
        assert find_claude_transcript(bad_id, folder=repo) is None


def test_read_transcript_title_large_files_head_tail_and_middle(tmp_path: Path) -> None:
    filler_payload = "x" * 4096
    filler = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": filler_payload}]}}
    chunk_count = (WINDOW_BYTES // len(json.dumps(filler))) + 8

    # 1. Title only in tail
    tail_file = tmp_path / "tail.jsonl"
    _write_jsonl(
        tail_file,
        [filler] * (chunk_count * 2) + [{"type": "ai-title", "aiTitle": "Tail Title"}],
    )
    assert tail_file.stat().st_size > WINDOW_BYTES * 2
    assert read_transcript_title(tail_file) == "Tail Title"

    # 2. Title only in head
    head_file = tmp_path / "head.jsonl"
    _write_jsonl(
        head_file,
        [{"type": "ai-title", "aiTitle": "Head Title"}] + [filler] * (chunk_count * 2),
    )
    assert head_file.stat().st_size > WINDOW_BYTES * 2
    assert read_transcript_title(head_file) == "Head Title"

    # 3. Title sandwiched strictly in middle (past head window and before tail window)
    mid_file = tmp_path / "middle.jsonl"
    _write_jsonl(
        mid_file,
        [filler] * chunk_count + [{"type": "ai-title", "aiTitle": "Middle Title"}] + [filler] * chunk_count,
    )
    assert mid_file.stat().st_size > WINDOW_BYTES * 2
    assert read_transcript_title(mid_file) == "Middle Title"


def _make_stub_claude_manager(
    tmp_path: Path,
    client: _StubClaudeClient,
    *,
    claude_dir: Path,
    initial_sid: str = "4c175418-0062-4571-acce-cb451832ebff",
):
    created: list[ClaudeAdapterSession] = []
    changes = [0]

    class _StubAdapter:
        name = "claude"

        def capabilities(self) -> Capabilities:
            return Capabilities(images=True, deny_note=True, app_rules=False)

        async def list_sessions(self, folder: Path):
            return []

        async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit):
            sid = resume_id or initial_sid
            sess = ClaudeAdapterSession(
                client=client,  # type: ignore[arg-type]
                harness_session_id=sid,
                emit=emit,
                state=MapState(session_id=sid),
                folder=Path(folder),
                claude_dir=claude_dir,
                title_poll_delays=(0.01, 0.01, 0.02, 0.02, 0.05),
            )
            await sess._emit_locked(Event("options", {"options": []}))
            await sess._emit_locked(Event("commands", {"commands": []}))
            if resume_id:
                await sess._sync_title()
            sess._start_reader()
            created.append(sess)
            return sess

    mgr = Manager(
        data_dir=tmp_path / "data",
        adapters={"claude": _StubAdapter()},  # type: ignore[dict-item]
        rules_path=tmp_path / "data" / "rules.json",
        on_turn=lambda _s, _u: None,
        on_change=lambda: changes.__setitem__(0, changes[0] + 1),
        on_needs_you=lambda _s: None,
    )
    return mgr, created, changes


def test_live_claude_session_picks_up_ai_title_mid_turn_rename_and_clear(tmp_path: Path) -> None:
    """ON-016: live Claude session updates sidebar title mid-turn, on /rename, and after /clear."""

    async def run() -> None:
        claude_dir = tmp_path / "claude_home"
        repo = tmp_path / "demoapp"
        repo.mkdir()
        sid1 = "4c175418-0062-4571-acce-cb451832ebff"
        sid2 = "99999999-8888-7777-6666-555555555555"
        proj_dir = claude_dir / "projects" / sanitize_project_path(repo)
        transcript1 = proj_dir / f"{sid1}.jsonl"
        transcript2 = proj_dir / f"{sid2}.jsonl"

        client = _StubClaudeClient()
        mgr, _created, changes = _make_stub_claude_manager(
            tmp_path, client, claude_dir=claude_dir, initial_sid=sid1
        )
        try:
            session = await mgr.create(repo, "claude", {})
            assert session.title == "demoapp"
            assert session.title_custom is False

            # Send prompt 1 -> session is working; Claude writes ai-title BEFORE turn finishes
            await session.send(session.incarnation, [{"type": "text", "text": "Build slideshow"}])
            assert session.state == "working"

            changes_before = changes[0]
            _write_jsonl(
                transcript1,
                [
                    {"type": "user", "sessionId": sid1, "message": {"role": "user", "content": "Build slideshow"}},
                    {"type": "ai-title", "aiTitle": "DemoApp presentation for QA", "sessionId": sid1},
                ],
            )
            await _wait_for(lambda: session.title == "DemoApp presentation for QA")
            assert session.state == "working"
            assert changes[0] > changes_before
            assert mgr.summaries()[0]["title"] == "DemoApp presentation for QA"

            meta = json.loads((tmp_path / "data" / "sessions" / session.session_id / "session.json").read_text(encoding="utf-8"))
            assert meta["title"] == "DemoApp presentation for QA"
            assert meta["title_custom"] is False

            # Finish turn 1 -> must NOT emit duplicate title events
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": sid1,
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            await _wait_for(lambda: session.state == "idle")
            title_recs = [r for r in session.log.read() if r["kind"] == "title"]
            assert [r["data"]["title"] for r in title_recs] == ["DemoApp presentation for QA"]

            # User runs /rename in Claude -> custom-title updates sidebar title
            await session.send(session.incarnation, [{"type": "text", "text": "/rename QA Slideshow Deck"}])
            _write_jsonl(
                transcript1,
                [
                    {"type": "ai-title", "aiTitle": "DemoApp presentation for QA", "sessionId": sid1},
                    {"type": "custom-title", "customTitle": "QA Slideshow Deck", "sessionId": sid1},
                ],
            )
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": sid1,
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            await _wait_for(lambda: session.state == "idle" and session.title == "QA Slideshow Deck")

            # User runs /clear -> harness_session_id rotates to sid2; next prompt picks up sid2's ai-title
            await session.send(session.incarnation, [{"type": "text", "text": "/clear"}])
            client.push({"type": "conversation_reset", "new_conversation_id": sid2, "session_id": sid2})
            client.push({"type": "system", "subtype": "init", "session_id": sid2})
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": sid2,
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            await _wait_for(lambda: session.state == "idle" and session.harness_session_id == sid2)

            await session.send(session.incarnation, [{"type": "text", "text": "Fix DVR seek"}])
            _write_jsonl(
                transcript2,
                [{"type": "ai-title", "aiTitle": "Fix DVR seek scrubber", "sessionId": sid2}],
            )
            await _wait_for(lambda: session.title == "Fix DVR seek scrubber")
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": sid2,
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            await _wait_for(lambda: session.state == "idle")
        finally:
            await mgr.stop_all()

    asyncio.run(run())


def test_live_claude_session_catches_title_arriving_after_fast_turn_and_respects_manual_rename(
    tmp_path: Path,
) -> None:
    """ON-016: delayed post-turn ai-title is captured, and Bridge manual rename stays protected."""

    async def run() -> None:
        claude_dir = tmp_path / "claude_home"
        repo = tmp_path / "bridge"
        repo.mkdir()
        sid = "55555555-4444-3333-2222-111111111111"
        proj_dir = claude_dir / "projects" / sanitize_project_path(repo)
        transcript = proj_dir / f"{sid}.jsonl"

        client = _StubClaudeClient()
        mgr, created, _changes = _make_stub_claude_manager(
            tmp_path, client, claude_dir=claude_dir, initial_sid=sid
        )
        try:
            session = await mgr.create(repo, "claude", {})
            await session.send(session.incarnation, [{"type": "text", "text": "ok"}])
            # Fast turn finishes BEFORE ai-title exists on disk
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": sid,
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            await _wait_for(lambda: session.state == "idle")
            assert session.title == "bridge"

            # Claude finishes async title generation shortly after turn_done
            _write_jsonl(
                transcript,
                [{"type": "ai-title", "aiTitle": "Quick status check", "sessionId": sid}],
            )
            await _wait_for(lambda: session.title == "Quick status check")

            # Operator renames manually in Bridge -> subsequent Claude custom-title must NOT overwrite it
            mgr.rename(session.session_id, "My Pinned Name")
            assert session.title == "My Pinned Name"
            assert session.title_custom is True

            await session.send(session.incarnation, [{"type": "text", "text": "/rename Override attempt"}])
            _write_jsonl(
                transcript,
                [
                    {"type": "ai-title", "aiTitle": "Quick status check", "sessionId": sid},
                    {"type": "custom-title", "customTitle": "Override attempt", "sessionId": sid},
                ],
            )
            client.push(
                {
                    "type": "result",
                    "subtype": "success",
                    "is_error": False,
                    "session_id": sid,
                    "model_usage_since_last_result": {},
                    "total_cost_usd": 0.0,
                }
            )
            await _wait_for(lambda: session.state == "idle")
            await asyncio.sleep(0.05)
            assert session.title == "My Pinned Name"
            assert session.title_custom is True
        finally:
            await mgr.stop_all()
            assert created[0]._title_watch_task is None

    asyncio.run(run())


def test_recover_after_restart_backfills_existing_claude_titles_idempotently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ON-016: restart recovery backfills existing stopped Claude sessions without touching custom/blueprint titles."""

    async def run() -> None:
        claude_dir = tmp_path / "claude_home"
        monkeypatch.setenv("BRIDGE_CLAUDE_CONFIG_DIR", str(claude_dir))

        data_dir = tmp_path / "data"
        repo = tmp_path / "sample_repo"
        repo.mkdir()
        proj_dir = claude_dir / "projects" / sanitize_project_path(repo)

        # 1. Existing Claude session with default folder title -> should backfill from ai-title
        sid_auto = "a5a04621-59a5-49bc-8102-822c524ad35c"
        _write_jsonl(
            proj_dir / f"{sid_auto}.jsonl",
            [{"type": "ai-title", "aiTitle": "Controller band bake for Jenkins tee runs", "sessionId": sid_auto}],
        )
        s1_dir = data_dir / "sessions" / "sess_auto"
        s1_dir.mkdir(parents=True)
        (s1_dir / "session.json").write_text(
            json.dumps(
                {
                    "session_id": "sess_auto",
                    "folder": str(repo),
                    "harness": "claude",
                    "harness_session_id": sid_auto,
                    "options": {"model": "opus"},
                    "approval": "auto",
                    "title": "sample_repo",
                    "title_custom": False,
                    "incarnation": 1,
                }
            ),
            encoding="utf-8",
        )

        # 2. Existing Claude session with manual rename -> must NOT be overwritten
        sid_custom = "b6940fc0-5ea2-4a55-a8e1-b132914c1f00"
        _write_jsonl(
            proj_dir / f"{sid_custom}.jsonl",
            [{"type": "ai-title", "aiTitle": "Should not overwrite manual name", "sessionId": sid_custom}],
        )
        s2_dir = data_dir / "sessions" / "sess_custom"
        s2_dir.mkdir(parents=True)
        (s2_dir / "session.json").write_text(
            json.dumps(
                {
                    "session_id": "sess_custom",
                    "folder": str(repo),
                    "harness": "claude",
                    "harness_session_id": sid_custom,
                    "options": {"model": "opus"},
                    "approval": "auto",
                    "title": "Pinned Sprint Task",
                    "title_custom": True,
                    "incarnation": 1,
                }
            ),
            encoding="utf-8",
        )

        # 3. Existing Claude session without transcript -> keeps folder title cleanly
        s3_dir = data_dir / "sessions" / "sess_missing"
        s3_dir.mkdir(parents=True)
        (s3_dir / "session.json").write_text(
            json.dumps(
                {
                    "session_id": "sess_missing",
                    "folder": str(repo),
                    "harness": "claude",
                    "harness_session_id": "00000000-0000-0000-0000-000000000000",
                    "options": {"model": "opus"},
                    "approval": "auto",
                    "title": "sample_repo",
                    "title_custom": False,
                    "incarnation": 1,
                }
            ),
            encoding="utf-8",
        )

        mgr1 = Manager(
            data_dir=data_dir,
            adapters={},
            rules_path=data_dir / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
        )
        await mgr1.recover_after_restart()

        by_id = {s["session_id"]: s for s in mgr1.summaries()}
        assert by_id["sess_auto"]["title"] == "Controller band bake for Jenkins tee runs"
        assert by_id["sess_custom"]["title"] == "Pinned Sprint Task"
        assert by_id["sess_missing"]["title"] == "sample_repo"

        meta_auto = json.loads((s1_dir / "session.json").read_text(encoding="utf-8"))
        assert meta_auto["title"] == "Controller band bake for Jenkins tee runs"
        assert meta_auto["title_custom"] is False

        titles_after_first = [r for r in mgr1.get("sess_auto").log.read() if r["kind"] == "title"]
        assert len(titles_after_first) == 1
        assert titles_after_first[0]["data"]["title"] == "Controller band bake for Jenkins tee runs"

        # Second restart must be idempotent (no duplicate title event logged)
        mgr2 = Manager(
            data_dir=data_dir,
            adapters={},
            rules_path=data_dir / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
        )
        await mgr2.recover_after_restart()
        titles_after_second = [r for r in mgr2.get("sess_auto").log.read() if r["kind"] == "title"]
        assert len(titles_after_second) == 1

        # Resuming the backfilled session with matching transcript also emits zero duplicate title events
        client = _StubClaudeClient()

        class _ResumeAdapter:
            name = "claude"

            def capabilities(self) -> Capabilities:
                return Capabilities(images=True, deny_note=True, app_rules=False)

            async def list_sessions(self, folder: Path):
                return []

            async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit):
                sess = ClaudeAdapterSession(
                    client=client,  # type: ignore[arg-type]
                    harness_session_id=resume_id or "",
                    emit=emit,
                    state=MapState(session_id=resume_id or ""),
                    folder=Path(folder),
                    claude_dir=claude_dir,
                )
                await sess._emit_locked(Event("options", {"options": []}))
                await sess._emit_locked(Event("commands", {"commands": []}))
                if resume_id:
                    await sess._sync_title()
                sess._start_reader()
                return sess

        mgr2._adapters["claude"] = _ResumeAdapter()  # type: ignore[assignment]
        await mgr2.resume("sess_auto")
        titles_after_resume = [r for r in mgr2.get("sess_auto").log.read() if r["kind"] == "title"]
        assert len(titles_after_resume) == 1
        await mgr2.stop_all()

    asyncio.run(run())
