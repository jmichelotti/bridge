"""What Bridge must not do before its window is there (ON-043)."""
from __future__ import annotations

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

import bridge.eventlog
from bridge.adapters.claude_front import ClaudeFront
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.ledger import Ledger
from bridge.manager import Manager
from bridge.server import Hooks, make_manager

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "bridge" / "prices.json"


def test_claude_sdk_is_not_loaded_for_the_start(tmp_path):
    """The SDK brings a whole MCP server along, which takes about a second."""
    code = """if True:
        import sys
        from pathlib import Path
        from bridge.service import resolve_adapters, resolve_claude_limits
        found = {"claude": sys.executable}.get
        data = Path(sys.argv[1])
        adapters, _ = resolve_adapters(fake=False, which=found, data_dir=data)
        assert resolve_claude_limits(data, fake=False, which=found) is not None
        claude = adapters["claude"]
        assert claude.capabilities().images and claude.options_signature()
        print(sorted({"claude_agent_sdk", "mcp", "pydantic"} & set(sys.modules)))
    """
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, capture_output=True, text=True, timeout=60
    )
    assert (done.stdout.strip(), done.returncode) == ("[]", 0), done.stderr


def test_claude_front_hands_a_chat_to_the_real_adapter(tmp_path, monkeypatch):
    from bridge.adapters import claude

    calls = []

    async def fake_open(self, folder, options, resume_id, emit, *, on_activity=None, tool_server=None):
        calls.append((type(self), self._cli_path, folder, options, resume_id, emit, on_activity, tool_server))
        return "session"

    monkeypatch.setattr(claude.ClaudeAdapter, "open", fake_open)
    front = ClaudeFront(cli_path="claude.exe")
    opened = asyncio.run(front.open(tmp_path, {"mode": "auto"}, "id", "emit", on_activity="act", tool_server="srv"))
    assert opened == "session"
    assert calls == [(claude.ClaudeAdapter, "claude.exe", tmp_path, {"mode": "auto"}, "id", "emit", "act", "srv")]
    assert front.capabilities() == claude.ClaudeAdapter("claude.exe").capabilities()


def _manager(tmp_path) -> Manager:
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    return make_manager(tmp_path, {"fake": FakeAdapter()}, ledger, Hooks())


def test_recovery_does_not_read_whole_chats(tmp_path, monkeypatch):
    async def before():
        manager = _manager(tmp_path)
        folder = tmp_path / "work"
        folder.mkdir()
        chat = await manager.create(folder, "fake", {})
        await chat.stop()
        for n in range(4000):
            chat.log.append(Event("text", {"text": "x" * 300, "n": n}))
        chat.log.append(Event("state", {"state": "stopped", "incarnation": 1}))
        for n in range(20):
            chat.log.append(Event("title", {"title": f"t{n}"}))
        return chat.session_id, chat.log.read()

    sid, records = asyncio.run(before())
    parsed = []
    loads = bridge.eventlog.json.loads
    monkeypatch.setattr(bridge.eventlog.json, "loads", lambda raw, **kw: parsed.append(1) or loads(raw, **kw))

    async def after():
        manager = _manager(tmp_path)
        await manager.recover_after_restart()
        return manager.get(sid)

    chat = asyncio.run(after())
    assert len(parsed) < 1000
    assert chat.state == "stopped" and chat.log.last_seq == records[-1]["seq"]  # no second "stopped" was written
    assert chat.created_at == records[0]["ts"]
    assert chat.last_active_at == [r["ts"] for r in records if r["kind"] == "text"][-1]


@pytest.mark.parametrize("last", ["working", "stopped"])
def test_recovery_marks_a_chat_stopped_only_once(tmp_path, last):
    async def run():
        manager = _manager(tmp_path)
        folder = tmp_path / "work"
        folder.mkdir()
        chat = await manager.create(folder, "fake", {})
        await chat.stop()
        chat.log.append(Event("state", {"state": last, "incarnation": 1}))
        seq = chat.log.last_seq
        again = _manager(tmp_path)
        await again.recover_after_restart()
        return seq, again.get(chat.session_id).log

    seq, log = asyncio.run(run())
    assert log.last_seq == (seq if last == "stopped" else seq + 1)
    assert log.read()[-1]["data"]["state"] == "stopped"
