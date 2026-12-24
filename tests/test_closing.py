"""A Bridge that is closing and one that is just starting must not be in the same files at once."""

from __future__ import annotations

import subprocess
import sys
import threading
import time

from bridge.closing import Closing, wait_for_the_last_one


def test_nobody_is_closing(tmp_path):
    assert wait_for_the_last_one(tmp_path / "not there yet") == 0.0
    assert wait_for_the_last_one(tmp_path) == 0.0


def test_a_start_waits_until_the_old_bridge_has_closed(tmp_path):
    old = Closing(tmp_path)
    old.begin()
    old.begin()  # the window and the shutdown may both say so
    threading.Timer(0.6, old.end).start()
    waited = wait_for_the_last_one(tmp_path, timeout=10.0)
    assert 0.4 <= waited < 5.0
    assert wait_for_the_last_one(tmp_path) == 0.0
    old.end()  # nothing left to do


def test_the_wait_has_an_end(tmp_path):
    old = Closing(tmp_path)
    old.begin()
    try:
        started = time.monotonic()
        assert wait_for_the_last_one(tmp_path, timeout=0.5) >= 0.5
        assert time.monotonic() - started < 3.0
    finally:
        old.end()


def test_a_bridge_that_dies_while_closing_blocks_nobody(tmp_path):
    code = (
        "import sys, pathlib; from bridge.closing import Closing; "
        "old = Closing(pathlib.Path(sys.argv[1])); old.begin(); print('closing', flush=True); sys.stdin.read()"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    try:
        assert child.stdout.readline().strip() == "closing"
        assert wait_for_the_last_one(tmp_path, timeout=0.3) >= 0.3  # another process holds it
        child.kill()
        child.wait(10)
        assert wait_for_the_last_one(tmp_path, timeout=5.0) < 3.0
    finally:
        child.kill()
        child.wait(10)
        child.stdin.close()
        child.stdout.close()


def test_a_folder_that_cannot_be_written_stops_nothing(tmp_path):
    blocked = tmp_path / "file"
    blocked.write_text("not a folder", encoding="utf-8")
    old = Closing(blocked)
    old.begin()
    assert wait_for_the_last_one(blocked) == 0.0
    old.end()
