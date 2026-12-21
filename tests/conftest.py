from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_claude_config_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure unit tests never read the operator's real ~/.claude transcripts."""
    monkeypatch.setenv("BRIDGE_CLAUDE_CONFIG_DIR", str(tmp_path / "_isolated_claude"))
