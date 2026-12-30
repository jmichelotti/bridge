"""One Bridge for one data folder: two of them write into the same chat logs (ON-040)."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

import pytest

from bridge import one_bridge
from bridge.one_bridge import NoPlace, Place, take_place


def _no_answer() -> None:
    return None


def test_the_first_one_gets_the_place_at_once(tmp_path):
    place = take_place(tmp_path, ask=_no_answer)
    assert place is not None and place.held and place.waited == 0.0
    place.leave()
    place.leave()  # nothing left to do
    again = take_place(tmp_path / "a folder that is not there yet", ask=_no_answer)
    assert again is not None and again.held
    again.leave()


def test_a_second_start_shows_the_window_of_the_first_and_goes_away(tmp_path):
    first = take_place(tmp_path, pid=111, ask=_no_answer)
    asked = []
    started = time.monotonic()
    assert take_place(tmp_path, pid=222, ask=lambda: asked.append(1) or "coming") is None
    assert asked == [1] and time.monotonic() - started < 1.0
    first.leave()


def test_a_bridge_without_a_window_is_asked_and_the_second_start_goes_away(tmp_path):
    first = take_place(tmp_path, pid=111, ask=_no_answer)
    asked = []
    assert take_place(tmp_path, ask=lambda: asked.append(1) or "coming") is None
    assert asked == [1]
    assert Place(tmp_path).take() is False  # the first one still has it
    first.leave()


def test_without_the_lock_no_start_goes_on(tmp_path):
    holder = take_place(tmp_path, ask=_no_answer)
    with pytest.raises(NoPlace, match="already"):
        take_place(tmp_path, ask=lambda: None, timeout=0.3)
    assert Place(tmp_path).take() is False
    holder.leave()


def test_a_start_waits_while_the_other_says_wait(tmp_path):
    old = take_place(tmp_path, pid=1, ask=_no_answer)
    calls: list[float] = []

    def ask() -> str:
        calls.append(time.monotonic())
        if len(calls) == 3:
            old.leave()
        return "wait"

    started = time.monotonic()
    new = take_place(tmp_path, ask=ask, timeout=0.25)
    assert new is not None and new.held and new.waited >= 0.25
    assert len(calls) >= 3 and time.monotonic() - started >= 0.25
    new.leave()


def test_a_bridge_that_says_wait_for_ever_cannot_hold_a_start(tmp_path):
    old = take_place(tmp_path, pid=1, ask=_no_answer)
    started = time.monotonic()
    with pytest.raises(NoPlace, match="already"):
        take_place(tmp_path, ask=lambda: "wait", timeout=0.1)
    assert time.monotonic() - started < 5.0
    assert Place(tmp_path).take() is False
    old.leave()


def test_a_start_waits_for_one_that_is_closing(tmp_path):
    """Its window is gone, and it is still stopping the chats."""
    old = take_place(tmp_path, ask=_no_answer)
    threading.Timer(0.6, old.leave).start()
    new = take_place(tmp_path, ask=lambda: "wait", timeout=10.0)
    assert new is not None and new.held and 0.4 <= new.waited < 5.0
    new.leave()


def test_two_starts_that_wait_for_the_same_one_do_not_both_get_in(tmp_path):
    """Nothing is to be seen while a new one waits, so somebody clicks the icon again."""
    old = take_place(tmp_path, pid=1, ask=_no_answer)
    windows: set[int] = set()
    got: dict[int, Place | None] = {}

    def start(pid: int) -> None:
        place = got[pid] = take_place(
            tmp_path, pid=pid, ask=lambda: "coming" if windows else "wait", timeout=10.0
        )
        if place is not None:
            time.sleep(0.4)  # it loads the chats before its window is there
            windows.add(pid)

    threads = [threading.Thread(target=start, args=(pid,)) for pid in (2, 3)]
    for t in threads:
        t.start()
    time.sleep(0.3)
    old.leave()
    for t in threads:
        t.join(10)
    inside = [place for place in got.values() if place is not None]
    assert len(got) == 2 and len(inside) == 1 and inside[0].held
    inside[0].leave()


def test_the_wait_has_an_end_and_ends_with_no_place(tmp_path):
    stuck = take_place(tmp_path, pid=1, ask=_no_answer)
    started = time.monotonic()
    with pytest.raises(NoPlace, match="already"):
        take_place(tmp_path, pid=2, ask=_no_answer, timeout=0.5)
    assert 0.5 <= time.monotonic() - started < 3.0
    assert Place(tmp_path).take() is False  # and it did not take away what was not its own
    stuck.leave()


def test_a_folder_that_cannot_be_locked_is_no_way_in(tmp_path, monkeypatch):
    holder = take_place(tmp_path, ask=_no_answer)

    def no_lock(_fd: int) -> bool:
        raise OSError("the lock is not usable")

    monkeypatch.setattr(one_bridge.system, "lock", no_lock)
    with pytest.raises(NoPlace, match="lock"):
        take_place(tmp_path, ask=_no_answer)
    holder.leave()


def test_one_that_died_blocks_nobody(tmp_path):
    code = (
        "import os, sys, pathlib; from bridge.one_bridge import take_place; "
        "place = take_place(pathlib.Path(sys.argv[1]), ask=lambda: None); print(place.held, os.getpid(), flush=True); sys.stdin.read()"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    try:
        held, pid = child.stdout.readline().split()
        assert held == "True"
        assert Place(tmp_path).take() is False  # another process holds it
        assert Place(tmp_path).holder() == int(pid)
        child.kill()
        child.wait(10)
        place = take_place(tmp_path, ask=_no_answer, timeout=5.0)
        assert place.held and place.waited < 3.0
        place.leave()
    finally:
        child.kill()
        child.wait(10)
        child.stdin.close()
        child.stdout.close()


def test_a_folder_that_cannot_be_written_is_no_way_in(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    with pytest.raises(NoPlace, match="lock"):
        take_place(blocked, ask=_no_answer)


def test_no_place_says_what_to_do(tmp_path):
    holder = take_place(tmp_path, ask=_no_answer)
    with pytest.raises(NoPlace) as caught:
        take_place(tmp_path, ask=lambda: None, timeout=0.1)
    sentence = str(caught.value)
    assert sentence[:1].isupper() and sentence.endswith(".") and "again" in sentence
    holder.leave()
