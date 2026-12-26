"""Acceptance checks for the sandbox driver's actions (ON-025).

One sandboxed Bridge window (fake adapter, off-screen) serves the whole
module; each test that needs a session starts its own from a new draft in
the sandbox's work folder, so the tests do not depend on each other's
sessions. The module ends by checking that the page logged no error.
"""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bridge.testkit import Sandbox, SandboxError

pytestmark = pytest.mark.e2e_acceptance

_BOOTED = "window.__bridge && window.__bridge.boot && window.__bridge.boot.ok === true"


def _allow(request: dict) -> str:
    return f'.pane.focused .req-card[data-request-id="{request["request_id"]}"] .btn-needs'


def _state(sid: str) -> str:
    return f"(window.__bridge.store.sessions.get({sid!r}) || {{}}).state"


@pytest.fixture(scope="module")
def sandbox(run):
    launch = Sandbox.launch()
    app = run(launch.__aenter__())
    try:
        yield app
        assert app.errors() == []
    finally:
        run(launch.__aexit__(None, None, None))


def _kinds(records: list[dict], turn_id: str) -> list[tuple[int, str]]:
    return [(r["seq"], r["kind"]) for r in records if r.get("turn_id") == turn_id]


def test_send_same_prompt_twice_gets_distinct_turns(run, sandbox):
    app = sandbox

    async def scenario():
        sid, first = await app.send("perm", folder=app.paths.work)
        request = await app.wait_request(first)
        assert request["kind"] == "permission"
        await app.click(_allow(request))
        assert await app.wait_turn_done(first) == "normal"

        sid2, second = await app.send("perm")
        assert sid2 == sid
        assert second != first
        await app.click(_allow(await app.wait_request(second)))
        assert await app.wait_turn_done(second) == "normal"

        users = [r for r in await app.records(sid) if r["kind"] == "user_message"]
        assert [r["turn_id"] for r in users] == [first, second]

    run(scenario())


def test_send_after_reload_ignores_replayed_history(run, sandbox):
    app = sandbox

    async def scenario():
        sid, first = await app.send("hello", folder=app.paths.work)
        assert await app.wait_turn_done(first) == "normal"

        await app.cdp.call("Page.reload", {"ignoreCache": True})
        await app.wait_until(_BOOTED)
        await app.wait_until(f"{_state(sid)} === 'idle'")

        sid2, second = await app.send("hello")
        assert sid2 == sid
        assert second != first
        assert await app.wait_turn_done(second) == "normal"

    run(scenario())


def test_immediate_turn_and_queued_turn(run, sandbox):
    app = sandbox

    async def scenario():
        sid, hi = await app.send("hi", folder=app.paths.work)
        assert await app.wait_turn_done(hi) == "normal"

        _, long_turn = await app.send("long")
        _, after = await app.send("after")
        # "after" was typed while "long" worked, so it was queued; send()
        # returned only once it was dispatched, after long's turn_done.
        records = await app.records(sid)
        done_seq = [s for s, k in _kinds(records, long_turn) if k == "turn_done"]
        user_seq = [s for s, k in _kinds(records, after) if k == "user_message"]
        assert done_seq and user_seq and done_seq[0] < user_seq[0]
        assert any(r["kind"] == "queued" for r in records)
        assert await app.wait_turn_done(long_turn) == "normal"
        assert await app.wait_turn_done(after) == "normal"

    run(scenario())


def test_click_refuses_covered_element(run, sandbox):
    app = sandbox

    async def scenario():
        await app.wait_until("!!document.querySelector('.pane.focused .composer-textarea')")
        await app.eval(
            """(() => {
              const d = document.createElement('div');
              d.id = 'test-overlay';
              d.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:transparent';
              document.body.appendChild(d);
            })()"""
        )
        try:
            started = time.monotonic()
            with pytest.raises(SandboxError, match="covered or hidden"):
                await app.click(".pane.focused .composer-textarea", timeout=0.5)
            assert time.monotonic() - started >= 0.5  # retried until the deadline
        finally:
            await app.eval("document.getElementById('test-overlay').remove()")
        await app.click(".pane.focused .composer-textarea")

        # Covered only for a moment (a re-render): the click waits it out.
        await app.eval(
            """(() => {
              const d = document.createElement('div');
              d.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:transparent';
              document.body.appendChild(d);
              setTimeout(() => d.remove(), 300);
            })()"""
        )
        await app.click(".pane.focused .composer-textarea", timeout=5.0)

    run(scenario())


def test_stop_on_working_session_does_not_hang_on_confirm(run, sandbox):
    app = sandbox

    async def scenario():
        sid, turn = await app.send("long", folder=app.paths.work)
        await app.wait_until(f"{_state(sid)} === 'working'")
        started = time.monotonic()
        await app.click(".pane.focused .pane-stop-btn")
        assert time.monotonic() - started < 5.0
        calls = await app.desktop_calls()
        assert any(c["name"] == "confirm" for c in calls)
        await app.wait_until(f"{_state(sid)} === 'stopped'")

    run(scenario())


def test_send_refuses_folder_outside_scratch_root(run, sandbox):
    app = sandbox

    async def scenario():
        outside = app.paths.root.parent  # the temp folder holding the root
        with pytest.raises(SandboxError, match="outside the sandbox root"):
            await app.send("hi", folder=outside)

    run(scenario())


def test_pick_folder_stub_returns_work_folder(run, sandbox):
    app = sandbox

    async def scenario():
        picked = await app.eval("window.pywebview.api.pick_folder()")
        assert picked == str(app.paths.work)
        calls = await app.desktop_calls()
        assert calls[-1] == {"name": "pick_folder", "args": []}

    run(scenario())


def test_restart_keeps_history(run, sandbox):
    app = sandbox

    async def scenario():
        sid, turn = await app.send("hello", folder=app.paths.work)
        assert await app.wait_turn_done(turn) == "normal"

        await app.restart()

        assert any(r.get("turn_id") == turn for r in await app.records(sid))
        # Folders start collapsed on every launch with stopped sessions
        # hidden (ON-023); the work folder's toggle shows them.
        await app.click('#session-list .folder-toggle-btn[aria-expanded="false"]')
        row = f'#session-list .session-row[data-session="{sid}"]'
        await app.wait_until(f"!!document.querySelector({row!r})")
        assert await app.exists(row)
        # The pane layout does not survive a launch, so open the session
        # from the sidebar and read its history.
        await app.click(row)
        await app.wait_text("echo: hello")
        # The stubs are back on the new process's page.
        assert await app.eval("window.pywebview.api.pick_folder()") == str(app.paths.work)

    run(scenario())


def _sandbox_pids() -> set[int]:
    """Pids whose command line names a ``bridge-sandbox-`` folder."""
    if os.name != "nt":
        found = set()
        for line in Path("/proc").glob("[0-9]*/cmdline"):
            with contextlib.suppress(OSError):  # it has ended
                if b"bridge-sandbox-" in line.read_bytes():
                    found.add(int(line.parts[2]))
        return found
    script = (
        "$p = 'bridge-sandbox' + '-'; "
        "Get-CimInstance Win32_Process | Where-Object { $_.ProcessId -ne $PID -and "
        "$_.CommandLine -and $_.CommandLine.Contains($p) } | ForEach-Object { $_.ProcessId }"
    )
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, text=True, timeout=60, check=True,
    ).stdout
    return {int(x) for x in out.split()}


def test_pid_detector_sees_a_live_sandbox(sandbox):
    # Guards test_look_command against a vacuous "nothing left" result.
    assert _sandbox_pids() != set()


def test_look_command(tmp_path):
    before = _sandbox_pids()
    out_dir = tmp_path / "look-out"
    done = subprocess.run(
        [sys.executable, "-m", "bridge.testkit", "look", "--send", "hi", "--out", str(out_dir)],
        capture_output=True, text=True, timeout=120,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    for key in ("screen", "text", "errors"):
        assert Path(result[key]).is_file(), key
        assert Path(result[key]).parent == out_dir
    assert result["turn"]["ended"] == "normal"
    assert result["turn"]["session"] and result["turn"]["turn_id"]
    assert "echo: hi" in Path(result["text"]).read_text(encoding="utf-8")
    assert json.loads(Path(result["errors"]).read_text(encoding="utf-8")) == []
    deadline = time.monotonic() + 10
    while _sandbox_pids() - before and time.monotonic() < deadline:
        time.sleep(0.5)
    assert _sandbox_pids() - before == set()
