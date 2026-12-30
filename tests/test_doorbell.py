"""A second start asks the Bridge that is open: the doorbell (ON-044)."""

from __future__ import annotations

import tempfile
import shutil
import logging
import os
import socket
import stat
import threading
import time
from pathlib import Path

import pytest

from bridge import doorbell, system
from bridge.doorbell import Doorbell, ring


@pytest.fixture(autouse=True)
def _runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "run"
    folder.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(folder))
    return folder


def test_a_ring_is_answered(tmp_path: Path) -> None:
    rung = threading.Event()
    asked: list[tuple[dict, threading.Thread]] = []

    def answer(asking: dict) -> dict:
        rung.set()
        asked.append((asking, threading.current_thread()))
        return {"said": "coming"}

    bell = Doorbell(tmp_path / "data", answer)
    bell.open()
    bell.open()  # the window has shown a second time
    try:
        assert ring(tmp_path / "data", {"ask": "window", "display": {"size": [1, 2]}}) == {"said": "coming"} and rung.wait(1)
        assert asked[0][0] == {"ask": "window", "display": {"size": [1, 2]}}
        assert asked[0][1] is not threading.main_thread()
        rung.clear()
        assert ring(tmp_path / "data" / ".." / "data", {"ask": "window", "display": {}}) == {"said": "coming"} and rung.wait(1)  # the same folder
        if os.name != "nt":
            assert stat.S_IMODE(doorbell.address(tmp_path / "data").stat().st_mode) == 0o600
    finally:
        bell.close()
        bell.close()
    assert ring(tmp_path / "data", {"ask": "window", "display": {}}) is None
    if os.name != "nt":
        assert not doorbell.address(tmp_path / "data").exists()


def test_a_window_that_does_not_come_is_not_announced(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Else whoever starts Bridge again waits for a window that hangs. The door stays open for the next one."""
    comes = [RuntimeError("no window"), {"said": "coming"}]

    def answer(_asking: dict) -> dict:
        now = comes.pop(0)
        if isinstance(now, Exception):
            raise now
        return now

    bell = Doorbell(tmp_path / "data", answer)
    bell.open()
    try:
        with caplog.at_level(logging.ERROR, logger="bridge.doorbell"):
            assert ring(tmp_path / "data", {"ask": "window", "display": {}}) is None
        assert "no window" in caplog.text
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}) == {"said": "coming"}
    finally:
        bell.close()


def test_nobody_there(tmp_path: Path) -> None:
    started = time.monotonic()
    assert ring(tmp_path / "data", {"ask": "start"}) is None
    assert time.monotonic() - started < 0.5
    if os.name != "nt":
        address = doorbell.address(tmp_path / "data")
        with socket.socket(socket.AF_UNIX) as left_behind:  # by a Bridge that was killed
            left_behind.bind(str(address))
            left_behind.listen()
        assert address.exists() and ring(tmp_path / "data", {"ask": "start"}) is None
    bell = Doorbell(tmp_path / "data", lambda _asking: {"said": "open"})
    bell.open()
    try:
        assert ring(tmp_path / "data", {"ask": "start"}) == {"said": "open"}
    finally:
        bell.close()


def test_only_the_same_folder_answers(tmp_path: Path) -> None:
    said: list[str] = []
    bells = [Doorbell(tmp_path / name, lambda _asking, name=name: said.append(name) or {"said": "coming"}) for name in ("one", "two")]
    for bell in bells:
        bell.open()
    try:
        assert ring(tmp_path / "two", {"ask": "window", "display": {}}) == {"said": "coming"} and said == ["two"]
        bells[0].close()
        assert ring(tmp_path / "two", {"ask": "window", "display": {}}) == {"said": "coming"}
        assert ring(tmp_path / "one", {"ask": "window", "display": {}}) is None and said == ["two", "two"]
    finally:
        for bell in bells:
            bell.close()


def test_a_ring_that_gets_no_answer_ends_after_two_seconds(tmp_path: Path) -> None:
    release = threading.Event()

    def answer(_asking: dict) -> dict:
        release.wait(5)
        return {"said": "coming"}

    bell = Doorbell(tmp_path / "data", answer)
    bell.open()
    try:
        started = time.monotonic()
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}) is None
        assert 1.8 < time.monotonic() - started < 3
    finally:
        release.set()
        bell.close()


def test_a_ring_that_nobody_hears_is_none(tmp_path: Path) -> None:
    started = time.monotonic()
    assert ring(tmp_path / "data", {"ask": "quit", "agreed": 0}, timeout=0.2) is None
    assert time.monotonic() - started < 1.0


def test_without_a_user_session_there_is_no_door(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_RUNTIME_DIR")
    bell = Doorbell(tmp_path / "data", lambda _asking: {"said": "coming"})
    bell.open()
    try:
        if os.name == "nt":
            assert ring(tmp_path / "data", {"ask": "window", "display": {}}) == {"said": "coming"}
        else:
            assert ring(tmp_path / "data", {"ask": "window", "display": {}}) is None
    finally:
        bell.close()


def test_the_bell_answers_from_before_the_chats_are_loaded(tmp_path: Path) -> None:
    state = {"loaded": False}

    def answer(asking: dict) -> dict:
        if not state["loaded"]:
            return {"said": "wait"}
        if asking.get("ask") == "window":
            return {"said": "coming"}
        return {"said": "wait"}

    bell = Doorbell(tmp_path / "data", answer)
    bell.open()
    try:
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}) == {"said": "wait"}
        state["loaded"] = True
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}) == {"said": "coming"}
    finally:
        bell.close()


def test_a_frame_that_is_no_json_or_too_long_is_ignored(tmp_path: Path) -> None:
    bell = Doorbell(tmp_path / "data", lambda _asking: {"said": "coming"})
    bell.open()
    try:
        for bad in (b"this is no json", b"x" * (doorbell.MAX_FRAME + 1), b"[1, 2, 3]"):
            visitor = _connect_without_sending(tmp_path / "data")
            try:
                system.bell_write(visitor, bad, 1.0)
            except OSError:
                pass  # the bell may have closed on it already
            finally:
                system.bell_close(visitor)
        assert ring(tmp_path / "data", {"ask": "x" * doorbell.MAX_FRAME}, timeout=1.0) is None
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}, timeout=1.0) == {"said": "coming"}
    finally:
        bell.close()


def _connect_without_sending(data_dir: Path):
    if os.name == "nt":
        from multiprocessing import connection

        return connection.Client(str(system.bell_address(data_dir)), family="AF_PIPE")
    visitor = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    visitor.settimeout(2.0)
    visitor.connect(str(system.bell_address(data_dir)))
    return visitor


def test_a_caller_that_says_nothing_does_not_keep_others_waiting(tmp_path: Path) -> None:
    bell = Doorbell(tmp_path / "data", lambda _asking: {"said": "coming"})
    bell.open()
    silent = _connect_without_sending(tmp_path / "data")
    try:
        started = time.monotonic()
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}, timeout=2.0) == {"said": "coming"}
        assert time.monotonic() - started < 0.8
    finally:
        silent.close()
        bell.close()


def test_a_bell_can_be_closed_and_opened_again(tmp_path: Path) -> None:
    data = tmp_path / "data"
    for _ in range(10):
        bell = Doorbell(data, lambda _asking: {"said": "coming"})
        bell.open()
        try:
            assert ring(data, {"ask": "window", "display": {}}, timeout=1.0) == {"said": "coming"}
        finally:
            bell.close()
        assert ring(data, {"ask": "window", "display": {}}, timeout=0.5) is None


def test_an_accept_that_fails_once_does_not_end_the_bell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    real = system.bell_accept
    calls: list[int] = []

    def flaky(listener):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("the listener failed once")
        return real(listener)

    monkeypatch.setattr(system, "bell_accept", flaky)
    bell = Doorbell(tmp_path / "data", lambda _asking: {"said": "coming"})
    bell.open()
    try:
        with caplog.at_level(logging.WARNING, logger="bridge.doorbell"):
            assert ring(tmp_path / "data", {"ask": "window", "display": {}}, timeout=2.0) == {"said": "coming"}
        assert len(calls) >= 2 and "failed once" in caplog.text
    finally:
        bell.close()


@pytest.mark.skipif(os.name != "nt", reason="Windows: the process just started may take the foreground")
def test_a_second_start_passes_on_the_foreground_and_asks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from bridge import system_windows

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    calls: list[object] = []
    monkeypatch.setattr(system_windows, "_allow_set_foreground_window", lambda: calls.append("allow"))
    bell = Doorbell(tmp_path / "data", lambda asking: calls.append(asking) or {"said": "coming"})
    bell.open()
    try:
        assert system.show_window("Bridge", 4711, tmp_path / "data") == "coming"
        assert calls == ["allow", {"ask": "window", "display": {}}]
    finally:
        bell.close()


@pytest.mark.skipif(os.name == "nt", reason="only a Linux Bridge of before had a bell, and it spoke a word of its own")
def test_a_bridge_of_before_is_heard(monkeypatch, tmp_path: Path) -> None:
    """It answers every caller with `coming` and reads nothing. Somebody who updates under a running Bridge meets it."""
    run_dir = Path(tempfile.mkdtemp(prefix="br-"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    door = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        door.bind(str(doorbell.address(tmp_path / "data")))
        door.listen()

        def old_bell() -> None:
            visitor, _ = door.accept()
            with visitor:
                visitor.sendall(b"coming\n")

        threading.Thread(target=old_bell, daemon=True).start()
        assert ring(tmp_path / "data", {"ask": "window"}) == {"said": "coming"}
    finally:
        door.close()
        shutil.rmtree(run_dir, ignore_errors=True)
