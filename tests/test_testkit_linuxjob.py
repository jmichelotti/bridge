"""The test kit's process on Linux: Bridge in a scope of its own, with the scopes of its chats (ON-044)."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path

import pytest

if os.name == "nt":
    pytest.skip("Linux: systemd scopes", allow_module_level=True)

from bridge.testkit.job import Desktop, JobError, JobProcess, debugging_port, listeners
from tests.processes import alive, gone

pytestmark = pytest.mark.scope

# Starts one that gets away from its parent, says who they are, and waits.
_TREE = (
    "import os, subprocess, sys, time\n"
    "g = subprocess.Popen(['sleep', '60'], start_new_session=True)\n"
    "print(os.getpid(), g.pid, flush=True)\n"
    "time.sleep(60)\n"
)
# Bridge in small: it holds itself, starts a chat's process, says who they are, and waits.
_BRIDGE = textwrap.dedent(
    """
    import os, subprocess, time
    from bridge import scopes
    scopes.hold_bridge()
    job = scopes.ProcessJob()
    p = subprocess.Popen(job.wrap(["sleep", "60"]))
    job.adopt(p.pid)
    while not job.holds(): time.sleep(0.01)
    print(os.getpid(), p.pid, flush=True)
    time.sleep(60)
    """
)


def _until(test: Callable[[], object], timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while not test():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


def _said(folder: Path) -> list[int]:
    """The process ids it has written."""
    assert _until(lambda: "\n" in (folder / "output.txt").read_text(), 10)
    return [int(word) for word in (folder / "output.txt").read_text().split()]


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    odd = tmp_path / "a b é $HOME %h"
    odd.mkdir()
    return odd


@pytest.mark.parametrize("code", [_TREE, _BRIDGE])
def test_spawn_lists_and_ends_the_tree(folder: Path, code: str) -> None:
    job = JobProcess.spawn([sys.executable, "-c", code], env=dict(os.environ), cwd=folder, desktop=Desktop.create().path)
    try:
        main, other = _said(folder)
        assert job.pid == main and job.alive() and job.wait_exit(0) is None
        assert {main, other} <= set(job.pids())
        job.terminate()
        assert _until(lambda: job.pids() == [] and not job.alive()) and gone(other)  # it leaves the scope a moment before it counts as ended
        assert job.wait_exit(1) == -signal.SIGKILL
    finally:
        job.close()
        job.close()


def test_it_goes_when_whoever_drives_it_is_killed(folder: Path) -> None:
    driver = f"""
        import os, time
        from pathlib import Path
        from bridge.testkit.job import JobProcess
        job = JobProcess.spawn([{sys.executable!r}, "-c", {_BRIDGE!r}], env=dict(os.environ), cwd=Path({str(folder)!r}))
        print("spawned", flush=True)
        time.sleep(60)
    """
    proc = subprocess.Popen([sys.executable, "-c", textwrap.dedent(driver)], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "spawned"
        main, other = _said(folder)
        assert alive(main) and alive(other)
    finally:
        proc.kill()
        proc.wait()
    assert _until(lambda: not alive(main) and not alive(other), 6)


def test_it_is_told_to_close_as_ctrl_c_does(folder: Path) -> None:
    # Set by hand, because Python leaves the signal alone where whoever started it had it ignored.
    code = "import signal, sys, time; signal.signal(signal.SIGINT, lambda *_: sys.exit(7)); print(1, flush=True); time.sleep(60)"
    job = JobProcess.spawn([sys.executable, "-c", code], env=dict(os.environ), cwd=folder)
    try:
        _said(folder)
        assert job.post_close() == 1
        assert job.wait_exit(5) == 7 and job.post_close() == 0
    finally:
        job.close()


def test_a_program_that_is_not_there(folder: Path) -> None:
    with pytest.raises(JobError, match="nowhere"):
        JobProcess.spawn(["/nowhere/at-all"], env=dict(os.environ), cwd=folder)


def test_who_listens() -> None:
    port = debugging_port()
    assert port > 0 and listeners(port) == []
    with socket.create_server(("127.0.0.1", port)):
        assert listeners(port) == [("127.0.0.1", os.getpid())]
    with socket.create_server(("0.0.0.0", port)):
        assert listeners(port) == [("0.0.0.0", os.getpid())]
