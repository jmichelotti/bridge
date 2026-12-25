from __future__ import annotations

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
