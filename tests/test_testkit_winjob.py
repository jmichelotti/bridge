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

if os.name != "nt":
    pytest.skip("Windows: job objects and desktops", allow_module_level=True)

from bridge.testkit.winjob import Desktop, JobError, JobProcess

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


# --- a hidden desktop of the sandbox's own --------------------------------

_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.OpenDesktopW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_U32.OpenDesktopW.restype = wintypes.HANDLE
_U32.CloseDesktop.argtypes = (wintypes.HANDLE,)
_U32.CloseDesktop.restype = wintypes.BOOL
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_U32.EnumWindows.argtypes = (_ENUM, wintypes.LPARAM)
_U32.EnumWindows.restype = wintypes.BOOL
_U32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_U32.GetWindowThreadProcessId.restype = wintypes.DWORD
_K32.GetHandleInformation.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_K32.GetHandleInformation.restype = wintypes.BOOL
_DESKTOP_READOBJECTS = 0x0001
_HANDLE_FLAG_INHERIT = 0x1

# Writes the name of the desktop its thread runs on to argv[1], then sleeps.
_DESKTOP_NAME = (
    "import ctypes, os, sys, time\n"
    "from ctypes import wintypes\n"
    "u = ctypes.WinDLL('user32', use_last_error=True)\n"
    "k = ctypes.WinDLL('kernel32')\n"
    "u.GetThreadDesktop.argtypes = (wintypes.DWORD,)\n"
    "u.GetThreadDesktop.restype = wintypes.HANDLE\n"
    "u.GetUserObjectInformationW.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,\n"
    "    wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))\n"
    "buf = ctypes.create_unicode_buffer(256)\n"
    "need = wintypes.DWORD()\n"
    "u.GetUserObjectInformationW(u.GetThreadDesktop(k.GetCurrentThreadId()), 2, buf,\n"
    "    ctypes.sizeof(buf), ctypes.byref(need))\n"
    "open(sys.argv[1] + '.tmp', 'w', encoding='utf-8').write(buf.value)\n"
    "os.replace(sys.argv[1] + '.tmp', sys.argv[1])\n"
    "time.sleep(60)\n"
)

# A visible top-level window (placed off-screen, shown without activation)
# that closes on WM_CLOSE and exits 0; writes its hwnd to argv[1] once shown.
_WINDOW = r'''
import ctypes, os, sys
from ctypes import wintypes
u = ctypes.WinDLL("user32", use_last_error=True)
k = ctypes.WinDLL("kernel32", use_last_error=True)
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
u.DefWindowProcW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
u.DefWindowProcW.restype = LRESULT
u.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
u.RegisterClassW.restype = wintypes.ATOM
u.CreateWindowExW.argtypes = (wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
    wintypes.HINSTANCE, wintypes.LPVOID)
u.CreateWindowExW.restype = wintypes.HWND
u.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
u.DestroyWindow.argtypes = (wintypes.HWND,)
u.PostQuitMessage.argtypes = (ctypes.c_int,)
u.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
u.GetMessageW.restype = ctypes.c_int
u.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
u.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
u.DispatchMessageW.restype = LRESULT
k.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
k.GetModuleHandleW.restype = wintypes.HMODULE

def proc(hwnd, msg, wparam, lparam):
    if msg == 0x0010:  # WM_CLOSE
        u.DestroyWindow(hwnd)
        return 0
    if msg == 0x0002:  # WM_DESTROY
        u.PostQuitMessage(0)
        return 0
    return u.DefWindowProcW(hwnd, msg, wparam, lparam)

wndproc = WNDPROC(proc)
wc = WNDCLASSW()
wc.lpfnWndProc = wndproc
wc.hInstance = k.GetModuleHandleW(None)
wc.lpszClassName = "BridgeTestkitProbe"
assert u.RegisterClassW(ctypes.byref(wc)), ctypes.get_last_error()
hwnd = u.CreateWindowExW(0, "BridgeTestkitProbe", "probe", 0x00CF0000,
                         -32000, -32000, 200, 100, None, None, wc.hInstance, None)
assert hwnd, ctypes.get_last_error()
u.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
open(sys.argv[1] + ".tmp", "w").write(str(hwnd))
os.replace(sys.argv[1] + ".tmp", sys.argv[1])
msg = wintypes.MSG()
while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
    u.TranslateMessage(ctypes.byref(msg))
    u.DispatchMessageW(ctypes.byref(msg))
sys.exit(0)
'''


def _desktop_exists(name: str) -> bool:
    h = _U32.OpenDesktopW(name, 0, False, _DESKTOP_READOBJECTS)
    if not h:
        return False
    _U32.CloseDesktop(h)
    return True


def _windows_here(pids: set[int]) -> list[int]:
    """Top-level windows of ``pids`` on the caller's (the operator's) desktop."""
    found: list[int] = []

    def visit(hwnd, _lparam):
        owner = wintypes.DWORD()
        _U32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value in pids:
            found.append(int(hwnd))
        return True

    _U32.EnumWindows(_ENUM(visit), 0)
    return found


def test_desktop_create_is_unique_private_and_close_is_idempotent():
    first, second = Desktop.create(), Desktop.create()
    try:
        assert first.name.startswith("bridge-sandbox-")
        assert first.name != second.name
        station, sep, name = first.path.rpartition("\\")
        assert sep and station and name == first.name
        assert _desktop_exists(first.name)
        flags = wintypes.DWORD()
        assert _K32.GetHandleInformation(first.handle, ctypes.byref(flags))
        assert not flags.value & _HANDLE_FLAG_INHERIT
    finally:
        first.close()
        second.close()
    assert first.closed and second.closed
    assert not _desktop_exists(first.name)
    assert not _desktop_exists(second.name)
    first.close()  # idempotent


def test_spawn_on_desktop_runs_inside_job_on_that_desktop(tmp_path):
    root = _root(tmp_path)
    out = root / "desktop.txt"
    desktop = Desktop.create()
    held = _Held()
    try:
        job = JobProcess.spawn(
            [sys.executable, "-c", _DESKTOP_NAME, str(out)],
            env=dict(os.environ),
            cwd=root,
            desktop=desktop.path,
        )
        try:
            assert _wait_until(out.exists, 10)
            assert out.read_text(encoding="utf-8") == desktop.name
            pids = set(job.pids())
            assert job.pid in pids and len(pids) >= 1
            for p in pids:
                held.hold(p)
            assert _windows_here(pids) == []
        finally:
            job.close()
        assert _wait_until(lambda: not any(held.alive(p) for p in held.handles))
    finally:
        held.close()
        desktop.close()
    assert _wait_until(lambda: not _desktop_exists(desktop.name))


def test_post_close_reaches_a_window_on_the_job_desktop(tmp_path):
    root = _root(tmp_path)
    out = root / "hwnd.txt"
    desktop = Desktop.create()
    held = _Held()
    try:
        job = JobProcess.spawn(
            [sys.executable, "-c", _WINDOW, str(out)],
            env=dict(os.environ),
            cwd=root,
            desktop=desktop.path,
        )
        try:
            assert _wait_until(out.exists, 10)
            pids = set(job.pids())
            for p in pids:
                held.hold(p)
            # Not on the operator's desktop: EnumWindows cannot see it there.
            assert _windows_here(pids) == []
            assert job.post_close() >= 1
            assert job.wait_exit(10) == 0
        finally:
            job.close()
        assert _wait_until(lambda: not any(held.alive(p) for p in held.handles))
        job.close()  # idempotent, the desktop handle included
    finally:
        held.close()
        desktop.close()
    # The job's handle and the sandbox's are both closed: the desktop is gone.
    assert _wait_until(lambda: not _desktop_exists(desktop.name))


def test_spawn_on_missing_desktop_creates_nothing(tmp_path):
    desktop = Desktop.create()
    path = desktop.path
    desktop.close()
    with pytest.raises(JobError, match="OpenDesktopW"):
        JobProcess.spawn(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            env=dict(os.environ),
            cwd=tmp_path,
            desktop=path,
        )
