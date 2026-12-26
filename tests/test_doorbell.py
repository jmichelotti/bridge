"""A second start asks the Bridge that is open to show its window: the Linux way (ON-044)."""

from __future__ import annotations

import os
import socket
import stat
import threading
import time
from pathlib import Path

import pytest

if os.name == "nt":
    pytest.skip("Linux: Windows finds the window itself", allow_module_level=True)

from bridge import doorbell
from bridge.doorbell import Doorbell, ring


@pytest.fixture(autouse=True)
def _runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "run"
    folder.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(folder))
    return folder


def test_a_ring_is_answered(tmp_path: Path) -> None:
    rung = threading.Event()
    bell = Doorbell(tmp_path / "data", lambda: rung.set() or True)
    bell.open()
    bell.open()  # the window has shown a second time
    try:
        assert ring(tmp_path / "data") and rung.wait(1)
        rung.clear()
        assert ring(tmp_path / "data" / ".." / "data") and rung.wait(1)  # the same folder
        assert stat.S_IMODE(doorbell.address(tmp_path / "data").stat().st_mode) == 0o600
    finally:
        bell.close()
        bell.close()
    assert not ring(tmp_path / "data") and not doorbell.address(tmp_path / "data").exists()


def test_a_window_that_does_not_come_is_not_announced(tmp_path: Path) -> None:
    """Else whoever starts Bridge again waits for a window that hangs. The door stays open for the next one."""
    comes = [False, RuntimeError("no window"), True]

    def on_ring() -> bool:
        if isinstance(now := comes.pop(0), Exception):
            raise now
        return now

    bell = Doorbell(tmp_path / "data", on_ring)
    bell.open()
    try:
        assert [ring(tmp_path / "data") for _ in range(3)] == [False, False, True]
    finally:
        bell.close()


def test_nobody_there(tmp_path: Path) -> None:
    started = time.monotonic()
    assert not ring(tmp_path / "data")
    address = doorbell.address(tmp_path / "data")
    with socket.socket(socket.AF_UNIX) as left_behind:  # by a Bridge that was killed
        left_behind.bind(str(address))
        left_behind.listen()
    assert address.exists() and not ring(tmp_path / "data")
    assert time.monotonic() - started < 0.5
    bell = Doorbell(tmp_path / "data", lambda: True)
    bell.open()
    assert ring(tmp_path / "data")
    bell.close()


def test_only_the_same_folder_answers(tmp_path: Path) -> None:
    said: list[str] = []
    bells = [Doorbell(tmp_path / name, lambda name=name: said.append(name) or True) for name in ("one", "two")]
    for bell in bells:
        bell.open()
    try:
        assert ring(tmp_path / "two") and said == ["two"]
        bells[0].close()
        assert ring(tmp_path / "two") and not ring(tmp_path / "one") and said == ["two", "two"]
    finally:
        for bell in bells:
            bell.close()


def test_a_ring_that_gets_no_answer_ends_after_two_seconds(tmp_path: Path) -> None:
    with socket.socket(socket.AF_UNIX) as silent:
        silent.bind(str(doorbell.address(tmp_path / "data")))
        silent.listen()
        started = time.monotonic()
        assert not ring(tmp_path / "data")
        assert 1.8 < time.monotonic() - started < 3


def test_without_a_user_session_there_is_no_door(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    bell = Doorbell(tmp_path / "data", lambda: None)
    bell.open()
    assert not ring(tmp_path / "data")
    bell.close()
