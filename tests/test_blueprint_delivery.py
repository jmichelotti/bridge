"""Tests for cross-harness blueprint delivery, session persistence, and blueprint WS ops."""
from __future__ import annotations

import asyncio
import json
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from aiohttp import test_utils

from bridge.adapters import claude as claude_mod
from bridge.adapters.agy import AgyAdapter
from bridge.adapters.claude import ClaudeAdapter
from bridge.adapters.fake import FakeAdapter
from bridge.blueprints import BlueprintStore
from bridge.events import Event
from bridge.ledger import Ledger
from bridge.manager import Manager
from bridge.server import Hooks, build_app, make_manager
from bridge.session import Refused

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"
BUNDLED_BLUEPRINTS = Path(__file__).resolve().parent.parent / "bridge" / "blueprints"


def _stub_argv(code: str) -> list[str]:
    return [sys.executable, "-u", "-B", "-c", textwrap.dedent(code)]


async def _ws_call(ws, op: str, req_id: str, **params) -> tuple[dict, list[dict]]:
    await ws.send_json({"id": req_id, "op": op, **params})
    buffered: list[dict] = []
    while True:
        msg = await asyncio.wait_for(ws.receive_json(), timeout=3.0)
        if msg.get("type") == "reply" and msg.get("id") == req_id:
            return msg, buffered
        buffered.append(msg)


async def _wait_for(pred, timeout: float = 2.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        if asyncio.get_running_loop().time() > deadline:
            raise TimeoutError("Timed out waiting for condition")
        await asyncio.sleep(0.01)


def test_claude_adapter_open_sets_tools_system_prompt_and_normalises_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    captured_options: list[Any] = []

    class StubClient:
        def __init__(self, options: Any) -> None:
            captured_options.append(options)

        async def connect(self) -> None:
            return None

        async def get_server_info(self) -> dict[str, Any]:
            return {
                "models": [
                    {
                        "value": "haiku",
                        "displayName": "Haiku",
                        "supportedEffortLevels": ["low", "medium", "high"],
                    }
                ],
                "commands": [],
            }

        async def receive_messages(self):
            await asyncio.sleep(60)
            if False:
                yield None

        async def set_permission_mode(self, mode: str) -> None:
            self.last_mode = mode

        async def disconnect(self) -> None:
            return None

    monkeypatch.setattr(claude_mod, "ClaudeSDKClient", StubClient)

    async def run() -> None:
        events: list[Event] = []

        async def emit(ev: Event) -> None:
            events.append(ev)

        adapter = ClaudeAdapter(cli_path="C:/fake/claude.exe")
        sess = await adapter.open(
            tmp_path,
            {
                "model": "haiku",
                "effort": "low",
                "mode": "accept-edits",
                "tools": "Read, Grep, Glob, Bash",
                "append_system_prompt": "You are a strict reviewer.",
            },
            None,
            emit,
        )
        try:
            assert len(captured_options) == 1
            opts = captured_options[0]
            assert opts.system_prompt == {
                "type": "preset",
                "preset": "claude_code",
                "append": "You are a strict reviewer.",
            }
            assert opts.tools == ["Read", "Grep", "Glob", "Bash"]
            # CRITICAL SAFETY INVARIANT: allowed_tools must remain empty (never auto-approve)
            assert opts.allowed_tools == []
            assert opts.permission_mode == "acceptEdits"
            # ON-017: SDK sessions get claude.ai artifact tools (claude-artifacts MCP,
            # publish_files) only when CLAUDE_CODE_ARTIFACT=1 is set; the CLI defaults
            # them off for SDK entrypoints.
            assert opts.env.get("CLAUDE_CODE_ARTIFACT") == "1"
            assert opts.env.get("CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS") == "1"

            # Mid-session set_option also normalises accept-edits -> acceptEdits
            await sess.set_option("mode", "accept-edits")
            assert sess._client.last_mode == "acceptEdits"
        finally:
            await sess.close()

        # Forbidden permission modes remain strictly blocked
        for forbidden in ("bypassPermissions", "dontAsk"):
            with pytest.raises(claude_mod.AdapterError):
                await adapter.open(tmp_path, {"mode": forbidden}, None, emit)

        # Omitting tools leaves ClaudeAgentOptions.tools=None and allowed_tools=[]
        sess2 = await adapter.open(tmp_path, {"mode": "auto"}, None, emit)
        try:
            assert captured_options[-1].tools is None
            assert captured_options[-1].allowed_tools == []
        finally:
            await sess2.close()

    asyncio.run(run())


def test_agy_adapter_system_prompt_only_on_new_filters_config_and_normalises_modes(
    tmp_path: Path,
) -> None:
    record_file = tmp_path / "agy_calls.jsonl"
    stub = f"""
import json, sys

CONFIG_OPTS = [
    {{
        "id": "model",
        "name": "Model",
        "category": "model",
        "type": "select",
        "currentValue": "gemini-4-hydrogen",
        "options": [
            {{"value": "gemini-4-hydrogen", "name": "Gemini 4 Hydrogen"}},
        ],
    }},
    {{
        "id": "thought_level",
        "name": "Thinking Level",
        "category": "thought_level",
        "type": "select",
        "currentValue": "low",
        "options": [
            {{"value": "low", "name": "Low"}},
            {{"value": "high", "name": "High"}},
        ],
    }},
    {{
        "id": "mode",
        "name": "Mode",
        "category": "mode",
        "type": "select",
        "currentValue": "default",
        "options": [
            {{"value": "default", "name": "Default"}},
            {{"value": "accept-edits", "name": "Accept Edits"}},
            {{"value": "plan", "name": "Plan"}},
        ],
    }},
]

def send(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

def apply_config(config_id, value):
    for opt in CONFIG_OPTS:
        if opt["id"] == config_id:
            opt["currentValue"] = value

log_path = {str(record_file)!r}
for line in sys.stdin:
    msg = json.loads(line)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(msg) + "\\n")
    method = msg.get("method")
    if method == "initialize":
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"protocolVersion": 1}}}})
    elif method == "session/new":
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"sessionId": "sid-bp-1", "configOptions": CONFIG_OPTS}}}})
    elif method == "session/load":
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"sessionId": msg["params"]["sessionId"], "configOptions": CONFIG_OPTS}}}})
    elif method == "session/set_config_option":
        apply_config(msg["params"]["configId"], msg["params"]["value"])
        send({{"jsonrpc": "2.0", "id": msg["id"], "result": {{"configOptions": CONFIG_OPTS}}}})
"""

    async def run() -> None:
        async def noop_emit(_ev: Event) -> None:
            return None

        adapter = AgyAdapter(argv=_stub_argv(stub))

        # 1. Fresh session (resume_id=None): MUST include _meta.antigravity.systemPrompt.append
        sess_new = await adapter.open(
            tmp_path,
            {
                "model": "gemini-4-hydrogen",
                "effort": "high",
                "mode": "acceptEdits",
                "tools": "Read,Grep,Glob,Bash",
                "append_system_prompt": "Rule A: Be concise.",
            },
            None,
            noop_emit,
        )
        try:
            # Also verify mid-session mode normalisation auto -> default
            await sess_new.set_option("mode", "auto")
            # Non-ACP keys must never be accepted mid-session either
            with pytest.raises(claude_mod.AdapterError):
                await sess_new.set_option("append_system_prompt", "nope")
            with pytest.raises(claude_mod.AdapterError):
                await sess_new.set_option("tools", "Read")
        finally:
            await sess_new.close()

        # 2. Resumed session (resume_id set): MUST OMIT _meta completely
        sess_load = await adapter.open(
            tmp_path,
            {
                "model": "gemini-4-hydrogen",
                "effort": "low",
                "mode": "auto",
                "tools": "Read,Grep",
                "append_system_prompt": "Rule A: Be concise.",
            },
            "sid-bp-1",
            noop_emit,
        )
        try:
            pass
        finally:
            await sess_load.close()

        calls = [
            json.loads(line)
            for line in record_file.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

        new_call = next(c for c in calls if c.get("method") == "session/new")
        assert new_call["params"]["_meta"] == {
            "antigravity": {"systemPrompt": {"append": "Rule A: Be concise."}}
        }

        load_call = next(c for c in calls if c.get("method") == "session/load")
        assert "_meta" not in load_call["params"]

        set_calls = [c["params"] for c in calls if c.get("method") == "session/set_config_option"]
        sent_config_ids = {p["configId"] for p in set_calls}
        assert sent_config_ids <= {"model", "thought_level", "mode"}
        assert "append_system_prompt" not in sent_config_ids
        assert "tools" not in sent_config_ids

        mode_values = [p["value"] for p in set_calls if p["configId"] == "mode"]
        assert "accept-edits" in mode_values
        assert "default" in mode_values
        assert "acceptEdits" not in mode_values
        assert "auto" not in mode_values

    asyncio.run(run())


def test_manager_launch_blueprint_and_restart_persistence(tmp_path: Path) -> None:
    async def run() -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        data = tmp_path / "app"

        fake = FakeAdapter()
        bp_store = BlueprintStore(data / "blueprints", builtin_dir=BUNDLED_BLUEPRINTS)
        mgr = Manager(
            data_dir=data,
            adapters={"fake": fake},
            rules_path=data / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
            blueprint_store=bp_store,
        )

        # Launch code-reviewer with operator overrides + parent_session_id + input
        parent = await mgr.create(repo, "fake", {})
        sess, sent = await mgr.launch_blueprint(
            "builtin:code-reviewer",
            repo,
            "fake",
            {"effort": "low"},
            inputs={"scope": "Focus on bridge/blueprints.py"},
            parent_session_id=parent.session_id,
            started_by_tool_id="tool-launch-1",
            auto_send=True,
        )
        assert sent is True
        assert sess.parent_session_id == parent.session_id
        assert sess.started_by_tool_id == "tool-launch-1"
        assert sess.blueprint is not None
        assert sess.blueprint["id"] == "builtin:code-reviewer"
        assert sess.blueprint["output_kind"] == "report"
        assert sess.blueprint["avatar"]["value"] == "shield"

        # FakeAdapter recorded opened options including instructions & tools & merged defaults
        opened_opts = fake.opened[-1].opened_options
        assert "second-pass code review" in opened_opts["append_system_prompt"].lower()
        assert opened_opts["tools"] == "Read,Grep,Glob,Bash"
        assert opened_opts["mode"] == "plan"  # from blueprint default
        assert opened_opts["effort"] == "low"  # operator override beat blueprint's 'high'

        # Starter prompt was auto-sent with substituted scope
        await _wait_for(lambda: any(r["kind"] == "turn_done" for r in sess.log.read()))
        user_msgs = [r for r in sess.log.read() if r["kind"] == "user_message"]
        assert len(user_msgs) == 1
        sent_text = user_msgs[0]["data"]["blocks"][0]["text"]
        assert "Focus on bridge/blueprints.py" in sent_text

        # Summaries expose blueprint & parent_session_id without leaking append_system_prompt
        summary = next(s for s in mgr.summaries() if s["session_id"] == sess.session_id)
        assert summary["parent_session_id"] == parent.session_id
        assert summary["blueprint"]["id"] == "builtin:code-reviewer"
        assert "append_system_prompt" not in summary
        assert "options" not in summary

        # Launching promptify (empty starter_prompt) does NOT auto-send
        promptify_sess, promptify_sent = await mgr.launch_blueprint(
            "builtin:promptify",
            repo,
            "fake",
            {},
            auto_send=True,
        )
        assert promptify_sent is False
        assert not any(r["kind"] == "user_message" for r in promptify_sess.log.read())

        # Launching with auto_send=False skips starter prompt even when present
        no_send_sess, no_send_flag = await mgr.launch_blueprint(
            "builtin:code-reviewer",
            repo,
            "fake",
            {},
            auto_send=False,
        )
        assert no_send_flag is False
        assert not any(r["kind"] == "user_message" for r in no_send_sess.log.read())

        # Missing required input is refused before creating a session
        bp_store.save(
            "---\nname: req-in\ndescription: Needs target\nbridge:\n  inputs:\n    - name: target\n      label: Target File\n      required: true\n  starter_prompt: Check {{target}}\n---\nBody\n"
        )
        count_before = len(mgr.summaries())
        with pytest.raises(Refused, match="Target File"):
            await mgr.launch_blueprint("library:req-in", repo, "fake", {}, inputs={})
        assert len(mgr.summaries()) == count_before

        await mgr.stop_all()

        # Restart recovery restores parent_session_id, started_by_tool_id, blueprint & options
        mgr2 = Manager(
            data_dir=data,
            adapters={"fake": FakeAdapter()},
            rules_path=data / "rules.json",
            on_turn=lambda _s, _u: None,
            on_change=lambda: None,
            on_needs_you=lambda _s: None,
            blueprint_store=bp_store,
        )
        await mgr2.recover_after_restart()
        restored = mgr2.get(sess.session_id)
        assert restored.parent_session_id == parent.session_id
        assert restored.started_by_tool_id == "tool-launch-1"
        assert restored.blueprint == sess.blueprint
        assert "append_system_prompt" in restored.options
        assert restored.options["tools"] == "Read,Grep,Glob,Bash"
        await mgr2.stop_all()

    asyncio.run(run())


def test_server_blueprint_ws_ops_end_to_end(tmp_path: Path) -> None:
    async def run() -> None:
        data_dir = tmp_path / "app"
        gui_dir = tmp_path / "gui"
        repo = tmp_path / "repo"
        (repo / ".claude" / "agents").mkdir(parents=True)
        (repo / ".claude" / "agents" / "repo-qa.md").write_text(
            "---\nname: repo-qa\ndescription: Repo QA specialist\ntools: Read, Grep\n---\nCheck QA checklist.\n",
            encoding="utf-8",
        )
        gui_dir.mkdir(parents=True)
        (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")

        hooks = Hooks()
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        fake = FakeAdapter()
        manager = make_manager(data_dir, {"fake": fake}, ledger, hooks)
        app = build_app(manager, ledger, hooks, "tok", gui_dir, data_dir)

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=tok") as ws:
                # 1. blueprints_list includes built-ins + repo agent
                r_list, _ = await _ws_call(ws, "blueprints_list", "1", folder=str(repo))
                assert r_list["ok"] is True
                ids = [b["id"] for b in r_list["result"]["blueprints"]]
                assert "builtin:promptify" in ids
                assert "builtin:code-reviewer" in ids
                assert "builtin:test-reviewer" in ids
                assert "repo:repo-qa" in ids
                assert r_list["result"]["warnings"] == []

                # 2. blueprint_get returns full dict + raw_md
                r_get, _ = await _ws_call(
                    ws, "blueprint_get", "2", blueprint_id="repo:repo-qa", folder=str(repo)
                )
                assert r_get["ok"] is True
                assert r_get["result"]["blueprint"]["name"] == "repo-qa"
                assert "Check QA checklist." in r_get["result"]["raw_md"]

                # 3. blueprint_save from structured dict
                r_save, _ = await _ws_call(
                    ws,
                    "blueprint_save",
                    "3",
                    blueprint={
                        "name": "doc-writer",
                        "title": "Doc Writer",
                        "tagline": "Clear docs fast",
                        "description": "Writes clear README sections",
                        "tools": ["Read", "Grep"],
                        "avatar": {"kind": "icon", "value": "scroll", "color": "violet"},
                        "effort": "medium",
                        "starter_prompt": "Document {{topic}}",
                        "inputs": [{"name": "topic", "label": "Topic", "required": True}],
                        "instructions": "Write crisp documentation.",
                    },
                )
                assert r_save["ok"] is True
                assert r_save["result"]["blueprint"]["id"] == "library:doc-writer"
                assert "name: doc-writer" in r_save["result"]["raw_md"]

                # 3b. blueprint_save with raw_md + overwrite=False refuses existing slug
                r_raw_conflict, _ = await _ws_call(
                    ws,
                    "blueprint_save",
                    "3b",
                    raw_md="---\nname: doc-writer\ndescription: Dup\n---\nBody\n",
                    overwrite=False,
                )
                assert r_raw_conflict["ok"] is False
                assert "already exists" in r_raw_conflict["error"]

                # 4. blueprint_import conflict with overwrite=False, then succeeds with overwrite=True
                imp_md = "---\nname: doc-writer\ndescription: Imported v2\n---\nUpdated instructions.\n"
                r_conflict, _ = await _ws_call(
                    ws, "blueprint_import", "4", raw_md=imp_md, filename="doc-writer.md", overwrite=False
                )
                assert r_conflict["ok"] is False
                assert "already exists" in r_conflict["error"]

                r_imp, _ = await _ws_call(
                    ws, "blueprint_import", "5", raw_md=imp_md, filename="doc-writer.md", overwrite=True
                )
                assert r_imp["ok"] is True
                assert r_imp["result"]["blueprint"]["description"] == "Imported v2"

                # 5. launch_blueprint starts session and sends starter prompt
                r_launch, _ = await _ws_call(
                    ws,
                    "launch_blueprint",
                    "6",
                    blueprint_id="builtin:code-reviewer",
                    folder=str(repo),
                    harness="fake",
                    options={"effort": "low"},
                    inputs={"scope": "Check server.py"},
                    auto_send=True,
                )
                assert r_launch["ok"] is True
                assert r_launch["result"]["sent_starter"] is True
                sid = r_launch["result"]["session_id"]
                assert manager.get(sid).blueprint["id"] == "builtin:code-reviewer"

                # 6. blueprint_delete removes from library
                r_del, _ = await _ws_call(ws, "blueprint_delete", "7", name="doc-writer")
                assert r_del["ok"] is True
                assert r_del["result"] == {"deleted": True}

                r_gone, _ = await _ws_call(
                    ws, "blueprint_get", "8", blueprint_id="library:doc-writer"
                )
                assert r_gone["ok"] is False

        await manager.stop_all()

    asyncio.run(run())
