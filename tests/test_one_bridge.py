"""One Bridge for one data folder: two of them write into the same chat logs (ON-040)."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

from bridge.one_bridge import Place, take_place


def _nothing_to_show(_pid: int) -> bool:
    return False


def test_the_first_one_gets_the_place_at_once(tmp_path):
    place = take_place(tmp_path, show=_nothing_to_show)
    assert place is not None and place.held and place.waited == 0.0
    place.leave()
    place.leave()  # nothing left to do
    again = take_place(tmp_path / "a folder that is not there yet", show=_nothing_to_show)
    assert again is not None and again.held
    again.leave()


def test_a_second_start_shows_the_window_of_the_first_and_goes_away(tmp_path):
    first = take_place(tmp_path, pid=111, show=_nothing_to_show)
    shown = []
    started = time.monotonic()
    assert take_place(tmp_path, pid=222, show=lambda pid: shown.append(pid) or True) is None
    assert shown == [111] and time.monotonic() - started < 1.0
    first.leave()


def test_a_start_waits_for_one_that_is_closing(tmp_path):
    """Its window is gone, and it is still stopping the chats."""
    old = take_place(tmp_path, show=_nothing_to_show)
    threading.Timer(0.6, old.leave).start()
    new = take_place(tmp_path, show=_nothing_to_show, timeout=10.0)
    assert new is not None and new.held and 0.4 <= new.waited < 5.0
    new.leave()


def test_two_starts_that_wait_for_the_same_one_do_not_both_get_in(tmp_path):
    """Nothing is to be seen while a new one waits, so somebody clicks the icon again."""
    old = take_place(tmp_path, pid=1, show=_nothing_to_show)
    windows: set[int] = set()
    got: dict[int, Place | None] = {}

    def start(pid: int) -> None:
        place = got[pid] = take_place(tmp_path, pid=pid, show=lambda holder: holder in windows, timeout=10.0)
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


def test_the_wait_has_an_end_and_starts_anew_with_another_holder(tmp_path):
    stuck = take_place(tmp_path, pid=1, show=_nothing_to_show)
    started = time.monotonic()
    place = take_place(tmp_path, pid=2, show=_nothing_to_show, timeout=0.5)
    assert place is not None and not place.held  # better two than none at all
    assert 0.5 <= time.monotonic() - started < 3.0
    place.leave()
    assert Place(tmp_path).take() is False  # and it did not take away what was not its own
    stuck.leave()


def test_one_that_died_blocks_nobody(tmp_path):
    code = (
        "import os, sys, pathlib; from bridge.one_bridge import take_place; "
        "place = take_place(pathlib.Path(sys.argv[1]), show=lambda pid: False); print(place.held, os.getpid(), flush=True); sys.stdin.read()"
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
        place = take_place(tmp_path, show=_nothing_to_show, timeout=5.0)
        assert place.held and place.waited < 3.0
        place.leave()
    finally:
        child.kill()
        child.wait(10)
        child.stdin.close()
        child.stdout.close()


def test_a_folder_that_cannot_be_written_stops_nothing(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    place = take_place(blocked, show=_nothing_to_show)
    assert place is not None and not place.held and place.waited == 0.0
    place.leave()
