from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_claude_config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure unit tests never read the operator's real ~/.claude transcripts."""
    monkeypatch.setenv("BRIDGE_CLAUDE_CONFIG_DIR", str(tmp_path / "_isolated_claude"))


@pytest.fixture(autouse=True)
def _isolate_codex_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure unit tests never read the operator's real ~/.codex logs."""
    monkeypatch.setenv("BRIDGE_CODEX_DIR", str(tmp_path / "_isolated_codex"))


@pytest.fixture(autouse=True)
def _isolate_vibe_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure unit tests never read the operator's real ~/.vibe."""
    monkeypatch.setenv("VIBE_HOME", str(tmp_path / "_isolated_vibe"))


@pytest.fixture(autouse=True)
def _isolate_opencode_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure unit tests never read the operator's real opencode login or history."""
    monkeypatch.setenv("BRIDGE_OPENCODE_DIR", str(tmp_path / "_isolated_opencode"))


@pytest.fixture(autouse=True)
def _no_quiet_start(monkeypatch: pytest.MonkeyPatch) -> None:
    """Unit tests do not wait for a page to load before Bridge's own loops begin."""
    monkeypatch.setattr("bridge.server.QUIET_SECONDS", 0.0)
    monkeypatch.setattr("bridge.server.QUIET_WITHOUT_PAGE", 0.0)


@pytest.fixture(autouse=True)
def _scopes_only_where_they_are_tested(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """On Linux every harness process gets a systemd scope, which needs a user session. Only the tests marked
    `scope` are about that. The others start their little servers without, so that they run anywhere."""
    if os.name == "nt":
        return
    from bridge import system

    if request.node.get_closest_marker("scope") is None:
        monkeypatch.setattr(system, "harness_job", lambda: None)
        monkeypatch.setattr("bridge.adapters.held.HeldClient._new_job", lambda _self: None)
        return
    system.hold_bridge()
    why = system.cannot_hold()
    if why is not None:
        (pytest.fail if os.environ.get("BRIDGE_TESTS_NEED_SCOPES") else pytest.skip)(f"Linux: no systemd user session here: {why}")



@pytest.fixture(autouse=True)
def _nothing_that_starts_at_login(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test sees the operator's unit, task or Startup folder, and none runs a program that could change what starts
    on this computer. A test that is about that puts a stand-in in the place of `at_login.run`."""

    def real(argv: list[str], **_how: object) -> None:
        pytest.fail(f"a real program would have been run: {argv}")

    monkeypatch.setattr("bridge.at_login.run", real)
    monkeypatch.setattr("bridge.at_login.unit_dir", lambda: tmp_path / "_units")
    monkeypatch.setattr("bridge.at_login.startup_dir", lambda: tmp_path / "_startup")


@pytest.fixture(autouse=True)
def _no_sign_in_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks a real tool whether it is signed in. A test that is about that gives its own stand-in."""

    async def nothing(_argv: list[str]) -> tuple[int, str]:
        return -1, ""

    async def no_vibe(_program: str) -> None:
        raise OSError("no tool is asked in tests")

    monkeypatch.setattr("bridge.readiness.ask_program", nothing)
    monkeypatch.setattr("bridge.readiness.ask_vibe", no_vibe)


@pytest.fixture(autouse=True)
def _no_real_key_file_for_a_phone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No test looks at this computer's key file. A Bridge with made-up tools looks at none by itself."""
    monkeypatch.setattr("bridge.system.phone_keys_path", lambda: tmp_path / "_no_phone_keys")
