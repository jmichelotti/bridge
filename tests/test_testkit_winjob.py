from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import textwrap
import time
from ctypes import wintypes
from pathlib import Path

import pytest

from bridge.testkit.winjob import JobError, JobProcess

_K32 = ctypes.WinDLL("kernel32", use_last_error=True)
_K32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_K32.OpenProcess.restype = wintypes.HANDLE
_K32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_K32.WaitForSingleObject.restype = wintypes.DWORD
_K32.CloseHandle.argtypes = (wintypes.HANDLE,)
_K32.CloseHandle.restype = wintypes.BOOL
_K32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
_K32.TerminateProcess.restype = wintypes.BOOL

# SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE
_ACCESS = 0x00100000 | 0x1000 | 0x0001
_WAIT_TIMEOUT = 258

# Writes "<child pid>,<grandchild pid>" to the file named in argv[1], then sleeps.
_TREE = (
    "import os, subprocess, sys, time\n"
    "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "open(sys.argv[1] + '.tmp', 'w').write(f'{os.getpid()},{g.pid}')\n"
    "os.replace(sys.argv[1] + '.tmp', sys.argv[1])\n"
    "time.sleep(60)\n"
)


class _Held:
    """Process handles opened as soon as a pid is read (no pid-reuse races)."""

    def __init__(self) -> None:
        self.handles: dict[int, int] = {}

    def hold(self, pid: int) -> None:
        if pid in self.handles:
            return
        h = _K32.OpenProcess(_ACCESS, False, pid)
        assert h, f"cannot open pid {pid}"
        self.handles[pid] = h

    def alive(self, pid: int) -> bool:
        return _K32.WaitForSingleObject(self.handles[pid], 0) == _WAIT_TIMEOUT

    def terminate(self, pid: int) -> None:
        _K32.TerminateProcess(self.handles[pid], 1)

    def close(self) -> None:
        for h in self.handles.values():
            _K32.CloseHandle(h)
        self.handles.clear()


def _wait_until(pred, timeout: float = 5.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


def _root(tmp_path: Path) -> Path:
    root = tmp_path / "a b é"
    root.mkdir()
    return root


def _read_pids(path: Path) -> tuple[int, int]:
    assert _wait_until(path.exists, 10)
    child, grand = (int(x) for x in path.read_text(encoding="utf-8").split(","))
    return child, grand


def test_spawn_runs_inside_job_and_lists_tree(tmp_path):
    root = _root(tmp_path)
    pidfile = root / "pids.txt"
    held = _Held()
    job = JobProcess.spawn(
        [sys.executable, "-c", _TREE, str(pidfile)], env=dict(os.environ), cwd=root
    )
    try:
        assert job.alive()
        child, grand = _read_pids(pidfile)
        # a venv python.exe may be a launcher that adds a process
        assert _wait_until(lambda: {child, grand} <= set(job.pids()))
        assert job.pid in job.pids()
        for p in job.pids():
            held.hold(p)
        held.hold(grand)
        job.terminate()
        assert _wait_until(lambda: job.pids() == [])
        assert _wait_until(lambda: not held.alive(grand))
        assert not job.alive()
    finally:
        for p in list(held.handles):
            held.terminate(p)
        held.close()
        job.close()


def test_driver_hard_kill_kills_tree(tmp_path):
    root = _root(tmp_path)
    pidfile = root / "pids.txt"
    driver = textwrap.dedent(
        f"""
        import os, sys, time
        from pathlib import Path
        from bridge.testkit.winjob import JobProcess
        root = Path({str(root)!r})
        job = JobProcess.spawn([sys.executable, "-c", {_TREE!r}, str(root / "inner.txt")],
                               env=dict(os.environ), cwd=root)
        inner = root / "inner.txt"
        end = time.monotonic() + 10
        while not inner.exists() and time.monotonic() < end:
            time.sleep(0.05)
        child, grand = inner.read_text().split(",")
        while int(grand) not in job.pids() and time.monotonic() < end:
            time.sleep(0.05)
        tmp = root / "pids.tmp"
        tmp.write_text(",".join(str(p) for p in job.pids()) + "|" + grand,
                       encoding="utf-8")
        tmp.replace(root / "pids.txt")
        time.sleep(60)
        """
    )
    repo = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = repo + os.pathsep + env.get("PYTHONPATH", "")
    drv = subprocess.Popen([sys.executable, "-c", driver], env=env, cwd=repo)
    held = _Held()
    try:
        assert _wait_until(pidfile.exists, 15)
        listed, grand_s = pidfile.read_text(encoding="utf-8").split("|")
        pids = [int(x) for x in listed.split(",")]
        grand = int(grand_s)
        assert grand in pids
        for p in pids:
            held.hold(p)
        assert all(held.alive(p) for p in pids)
        drv_h = _K32.OpenProcess(_ACCESS, False, drv.pid)
        assert drv_h
        try:
            _K32.TerminateProcess(drv_h, 1)  # no cleanup runs in the driver
        finally:
            _K32.CloseHandle(drv_h)
        assert _wait_until(lambda: not held.alive(grand))
        assert _wait_until(lambda: not any(held.alive(p) for p in pids))
    finally:
        drv.kill()
        drv.wait(timeout=5)
        for p in list(held.handles):
            held.terminate(p)
        held.close()


def test_spawn_failure_creates_nothing(tmp_path):
    with pytest.raises(JobError):
        JobProcess.spawn(
            [str(tmp_path / "missing.exe")], env=dict(os.environ), cwd=tmp_path
        )


def test_post_close_and_wait_exit_for_windowless_child_returns_zero_windows(tmp_path):
    root = _root(tmp_path)
    held = _Held()
    job = JobProcess.spawn(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        env=dict(os.environ),
        cwd=root,
    )
    try:
        for p in job.pids():
            held.hold(p)
        time.sleep(2)  # a late console window would show up by now
        assert job.post_close() == 0
        assert job.wait_exit(0.2) is None
        job.close()
        assert _wait_until(lambda: not any(held.alive(p) for p in held.handles))
        job.close()  # idempotent
        job.terminate()  # harmless after close
    finally:
        for p in list(held.handles):
            held.terminate(p)
        held.close()
        job.close()


def test_child_has_no_console(tmp_path):
    root = _root(tmp_path)
    out = root / "console.txt"
    code = (
        "import ctypes, sys\n"
        "open(sys.argv[1], 'w').write(str(ctypes.windll.kernel32.GetConsoleWindow()))\n"
        "import time; time.sleep(60)\n"
    )
    job = JobProcess.spawn(
        [sys.executable, "-c", code, str(out)], env=dict(os.environ), cwd=root
    )
    try:
        assert _wait_until(lambda: out.exists() and out.read_text() != "", 10)
        assert out.read_text() == "0"
    finally:
        job.close()


def test_wait_exit_returns_exit_code(tmp_path):
    job = JobProcess.spawn(
        [sys.executable, "-c", "raise SystemExit(7)"], env=dict(os.environ), cwd=tmp_path
    )
    try:
        assert job.wait_exit(5) == 7
        assert not job.alive()
    finally:
        job.close()
