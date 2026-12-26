import ctypes
import os
import subprocess
import sys
import time
from ctypes import wintypes

import pytest

if os.name != "nt":
    pytest.skip("Windows: job objects", allow_module_level=True)

from bridge.jobobject import assign_kill_on_close_job

SYNCHRONIZE = 0x00100000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259


def _pid_alive(pid: int) -> bool:
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    handle = kernel32.OpenProcess(
        SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, pid
    )
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def test_child_dies_with_parent():
    helper_code = (
        "import subprocess, sys, time; "
        "from bridge.jobobject import assign_kill_on_close_job; "
        "assign_kill_on_close_job(); "
        "grand = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
        "print(grand.pid, flush=True); "
        "time.sleep(60)"
    )
    parent = subprocess.Popen(
        [sys.executable, "-c", helper_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    grand_pid = None
    try:
        assert parent.stdout is not None
        line = parent.stdout.readline().strip()
        assert line, f"helper stderr: {parent.stderr.read() if parent.stderr else ''}"
        grand_pid = int(line)
        assert _pid_alive(grand_pid)

        parent.kill()
        parent.wait(timeout=5)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and _pid_alive(grand_pid):
            time.sleep(0.05)
        assert not _pid_alive(grand_pid), f"Grandchild {grand_pid} survived parent kill"
    finally:
        if parent.poll() is None:
            parent.kill()
            parent.wait(timeout=5)
        if grand_pid is not None and _pid_alive(grand_pid):
            subprocess.run(["taskkill", "/F", "/PID", str(grand_pid)], check=False)


def test_assign_kill_on_close_job_is_callable():
    assert callable(assign_kill_on_close_job)
