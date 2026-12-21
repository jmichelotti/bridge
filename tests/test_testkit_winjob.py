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
_K32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_K32.GetExitCodeProcess.restype = wintypes.BOOL
_K32.CloseHandle.argtypes = (wintypes.HANDLE,)
_K32.CloseHandle.restype = wintypes.BOOL
_K32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
_K32.TerminateProcess.restype = wintypes.BOOL

_QUERY_LIMITED = 0x1000
_SYNCHRONIZE_TERMINATE = 0x1000 | 0x0001  # QUERY_LIMITED | TERMINATE
_STILL_ACTIVE = 259

_GRANDCHILD = (
    "import subprocess, sys, time\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "time.sleep(60)\n"
)


def _pid_alive(pid: int) -> bool:
    h = _K32.OpenProcess(_QUERY_LIMITED, False, pid)
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        if not _K32.GetExitCodeProcess(h, ctypes.byref(code)):
            return False
        return code.value == _STILL_ACTIVE
    finally:
        _K32.CloseHandle(h)


def _kill_pid(pid: int) -> None:
    h = _K32.OpenProcess(_SYNCHRONIZE_TERMINATE, False, pid)
    if h:
        try:
            _K32.TerminateProcess(h, 1)
        finally:
            _K32.CloseHandle(h)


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


def test_spawn_runs_inside_job_and_lists_tree(tmp_path):
    root = _root(tmp_path)
    job = JobProcess.spawn(
        [sys.executable, "-c", _GRANDCHILD], env=dict(os.environ), cwd=root
    )
    try:
        assert job.alive()
        # a venv python.exe may be a launcher that adds a process
        assert _wait_until(lambda: len(job.pids()) >= 2)
        assert job.pid in job.pids()
        job.terminate()
        assert _wait_until(lambda: job.pids() == [])
        assert not job.alive()
    finally:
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
        job = JobProcess.spawn([sys.executable, "-c", {_GRANDCHILD!r}],
                               env=dict(os.environ), cwd=root)
        end = time.monotonic() + 5
        while len(job.pids()) < 2 and time.monotonic() < end:
            time.sleep(0.05)
        tmp = root / "pids.tmp"
        tmp.write_text(",".join(str(p) for p in job.pids()), encoding="utf-8")
        tmp.replace(root / "pids.txt")
        time.sleep(60)
        """
    )
    repo = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    env["PYTHONPATH"] = repo + os.pathsep + env.get("PYTHONPATH", "")
    drv = subprocess.Popen([sys.executable, "-c", driver], env=env, cwd=repo)
    pids: list[int] = []
    try:
        assert _wait_until(pidfile.exists, 10)
        pids = [int(x) for x in pidfile.read_text(encoding="utf-8").split(",")]
        assert len(pids) >= 2
        assert all(_pid_alive(p) for p in pids)
        _kill_pid(drv.pid)  # TerminateProcess: no cleanup runs in the driver
        assert _wait_until(lambda: not any(_pid_alive(p) for p in pids))
    finally:
        drv.kill()
        drv.wait(timeout=5)
        for p in pids:
            _kill_pid(p)


def test_spawn_failure_creates_nothing(tmp_path):
    with pytest.raises(JobError):
        JobProcess.spawn(
            [str(tmp_path / "missing.exe")], env=dict(os.environ), cwd=tmp_path
        )


def test_post_close_and_wait_exit_for_windowless_child_returns_zero_windows(tmp_path):
    root = _root(tmp_path)
    job = JobProcess.spawn(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        env=dict(os.environ),
        cwd=root,
    )
    try:
        assert job.post_close() == 0
        assert job.wait_exit(0.2) is None
        pid = job.pid
        job.close()
        assert _wait_until(lambda: not _pid_alive(pid))
        job.close()  # idempotent
        job.terminate()  # harmless after close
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
