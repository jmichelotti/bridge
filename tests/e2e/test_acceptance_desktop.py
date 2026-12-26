"""Not-in-the-way desktop acceptance check for the sandbox driver (ON-025).

An off-screen sandbox runs on a hidden desktop of its own (the operator's
ruling of 2026-12-21, after this check found that off-screen coordinates
alone let the window take the foreground once the operator had been idle
past Windows' foreground lock time-out). So, whether the operator is typing
or idle, an off-screen sandbox must never own the foreground window, must
have no window at all on the operator's desktop (so no taskbar button), and
must not group with the everyday Bridge's pinned icon.

An on-screen stand-in sandbox plays the operator's window: it is brought to
the foreground if Windows allows, and the foreground is sampled every 50 ms
(and at every step) while a second, off-screen sandbox launches, opens a
permission request, types and closes, and a third off-screen sandbox is
hard-killed mid-launch in a separate driver process. Checked throughout:

(a) no sample's foreground window belongs to an off-screen sandbox process;
(b) the operator's desktop holds no window of an off-screen sandbox process;
(c) the off-screen window is on its own desktop, has ``WS_EX_TOOLWINDOW``,
    and its property store does not carry ``Bridge.Desktop`` (ruling R9);
    each sandbox's desktop is gone after its close or hard kill;
(d) when the stand-in is the foreground window at the start ("strict"),
    every sample is the stand-in. When Windows' foreground lock keeps
    another window in front (the operator is busy), (a) to (c) still hold
    ("operator active"). Which form ran, and why, is printed (``-s``).

Nothing here changes a system parameter or injects input.

Heads-up for whoever runs it (``-m e2e_acceptance``): the stand-in is a normal
on-screen Bridge window, so one appears on the visible desktop for about 30 s.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import os
import shutil
import subprocess
import sys
import textwrap
import threading
import time
from ctypes import wintypes
from pathlib import Path

import pytest

if os.name != "nt":
    pytest.skip("Windows: its desktops, focus and taskbar", allow_module_level=True)

from bridge.app import APP_ID
from bridge.taskbar import _read_window_app_id
from bridge.testkit import Sandbox
from bridge.testkit import _page
from bridge.testkit.job import JobError, JobProcess

pytestmark = pytest.mark.e2e_acceptance

_U32 = ctypes.WinDLL("user32", use_last_error=True)
_U32.GetForegroundWindow.argtypes = ()
_U32.GetForegroundWindow.restype = wintypes.HWND
_U32.SetForegroundWindow.argtypes = (wintypes.HWND,)
_U32.SetForegroundWindow.restype = wintypes.BOOL
_U32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
_U32.GetWindowThreadProcessId.restype = wintypes.DWORD
_U32.IsWindowVisible.argtypes = (wintypes.HWND,)
_U32.IsWindowVisible.restype = wintypes.BOOL
_U32.GetWindow.argtypes = (wintypes.HWND, ctypes.c_uint)
_U32.GetWindow.restype = wintypes.HWND
_U32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_U32.GetWindowRect.restype = wintypes.BOOL
_U32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
_U32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_U32.MonitorFromRect.argtypes = (ctypes.POINTER(wintypes.RECT), wintypes.DWORD)
_U32.MonitorFromRect.restype = wintypes.HANDLE
_U32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_U32.GetClassNameW.restype = ctypes.c_int
_ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
_U32.EnumWindows.argtypes = (_ENUM_PROC, wintypes.LPARAM)
_U32.EnumWindows.restype = wintypes.BOOL
_U32.EnumDesktopWindows.argtypes = (wintypes.HANDLE, _ENUM_PROC, wintypes.LPARAM)
_U32.EnumDesktopWindows.restype = wintypes.BOOL
_U32.OpenDesktopW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_U32.OpenDesktopW.restype = wintypes.HANDLE
_U32.OpenInputDesktop.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_U32.OpenInputDesktop.restype = wintypes.HANDLE
_U32.GetThreadDesktop.argtypes = (wintypes.DWORD,)
_U32.GetThreadDesktop.restype = wintypes.HANDLE
_U32.CloseDesktop.argtypes = (wintypes.HANDLE,)
_U32.CloseDesktop.restype = wintypes.BOOL
_U32.GetUserObjectInformationW.argtypes = (
    wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)
)
_U32.GetUserObjectInformationW.restype = wintypes.BOOL

_K32 = ctypes.WinDLL("kernel32", use_last_error=True)
_K32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_K32.OpenProcess.restype = wintypes.HANDLE
_K32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
_K32.WaitForSingleObject.restype = wintypes.DWORD
_K32.CloseHandle.argtypes = (wintypes.HANDLE,)
_K32.CloseHandle.restype = wintypes.BOOL
_K32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
_K32.TerminateProcess.restype = wintypes.BOOL
_K32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
)
_K32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_K32.GetCurrentThreadId.argtypes = ()
_K32.GetCurrentThreadId.restype = wintypes.DWORD

_GW_OWNER = 4
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_MONITOR_DEFAULTTONULL = 0
_UOI_NAME = 2
_DESKTOP_READOBJECTS = 0x0001
# SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_TERMINATE
_ACCESS = 0x00100000 | 0x1000 | 0x0001
_QUERY_LIMITED = 0x1000
_WAIT_TIMEOUT = 258
_CREATE_NO_WINDOW = 0x08000000
_SAMPLE = 0.05
_FORM_CLASS = "WindowsForms10.Window"


def _pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD(0)
    if hwnd:
        _U32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _foreground() -> int:
    return _U32.GetForegroundWindow() or 0


def _class(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    if hwnd:
        _U32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _object_name(handle) -> str:
    buf = ctypes.create_unicode_buffer(256)
    if not handle or not _U32.GetUserObjectInformationW(
        handle, _UOI_NAME, buf, ctypes.sizeof(buf), None
    ):
        return "?"
    return buf.value


def _desktops() -> tuple[str, str]:
    """(this thread's desktop, the input desktop): the operator's, normally both
    ``Default``."""
    mine = _object_name(_U32.GetThreadDesktop(_K32.GetCurrentThreadId()))
    handle = _U32.OpenInputDesktop(0, False, _DESKTOP_READOBJECTS)
    try:
        current = _object_name(handle)
    finally:
        if handle:
            _U32.CloseDesktop(handle)
    return mine, current


def _windows_here(pids: set[int], *, visible_only: bool) -> list[int]:
    """Top-level windows of ``pids`` on the operator's desktop (this thread's)."""
    found: list[int] = []

    def visit(hwnd, _lparam):
        if _pid_of(hwnd) in pids and (
            not visible_only
            or (_U32.IsWindowVisible(hwnd) and not _U32.GetWindow(hwnd, _GW_OWNER))
        ):
            found.append(int(hwnd))
        return True

    _U32.EnumWindows(_ENUM_PROC(visit), 0)
    return found


def _open_desktop(path: str):
    return _U32.OpenDesktopW(path.rpartition("\\")[2], 0, False, _DESKTOP_READOBJECTS)


def _desktop_exists(path: str) -> bool:
    handle = _open_desktop(path)
    if not handle:
        return False
    _U32.CloseDesktop(handle)
    return True


def _windows_there(path: str, pids: set[int]) -> list[tuple[int, str]]:
    """Visible, unowned top-level windows of ``pids`` on the desktop ``path``."""
    handle = _open_desktop(path)
    assert handle, f"cannot open desktop {path}: error {ctypes.get_last_error()}"
    found: list[tuple[int, str]] = []

    def visit(hwnd, _lparam):
        if (
            _pid_of(hwnd) in pids
            and _U32.IsWindowVisible(hwnd)
            and not _U32.GetWindow(hwnd, _GW_OWNER)
        ):
            found.append((int(hwnd), _class(hwnd)))
        return True

    try:
        _U32.EnumDesktopWindows(handle, _ENUM_PROC(visit), 0)
    finally:
        _U32.CloseDesktop(handle)
    return found


def _kind(hwnd: int, pid: int) -> str:
    """``<window class> in <program>``: enough to tell whose window it is."""
    exe = "?"
    h = _K32.OpenProcess(_QUERY_LIMITED, False, pid) if pid else None
    if h:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if _K32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            exe = Path(buf.value).name
        _K32.CloseHandle(h)
    return f"{_class(hwnd) or '?'} in {exe}"


def _rect(hwnd: int) -> wintypes.RECT:
    rect = wintypes.RECT()
    assert _U32.GetWindowRect(hwnd, ctypes.byref(rect)), ctypes.get_last_error()
    return rect


async def _until(pred, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while not pred() and time.monotonic() < deadline:
        await asyncio.sleep(_SAMPLE)
    return pred()


class _Held:
    """Process handles opened as soon as a pid is seen, so pid reuse cannot
    fake a pass. Only processes this test started are ever held."""

    def __init__(self) -> None:
        self.handles: dict[int, int] = {}

    def hold(self, pid: int) -> None:
        if pid in self.handles:
            return
        h = _K32.OpenProcess(_ACCESS, False, pid)
        if h:  # a pid that cannot be opened has already gone
            self.handles[pid] = h

    def alive(self, pids=None) -> list[int]:
        return [
            p for p, h in self.handles.items()
            if (pids is None or p in pids) and _K32.WaitForSingleObject(h, 0) == _WAIT_TIMEOUT
        ]

    async def gone(self, pids=None, timeout: float = 10.0) -> list[int]:
        deadline = time.monotonic() + timeout
        while (left := self.alive(pids)) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        return left

    def kill(self, pid: int) -> None:
        _K32.TerminateProcess(self.handles[pid], 1)

    def close(self) -> None:
        for pid in self.alive():
            _K32.TerminateProcess(self.handles[pid], 1)
        for h in self.handles.values():
            _K32.CloseHandle(h)
        self.handles.clear()


class _Sampler(threading.Thread):
    """``GetForegroundWindow`` every 50 ms, with the window's process, and
    once more at every step change (a step can be shorter than 50 ms)."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.samples: list[tuple[str, int, int]] = []  # (step, hwnd, pid)
        self.kinds: dict[int, str] = {}  # hwnd -> window class and program, for messages
        self.step = "start"
        self._halt = threading.Event()

    def sample(self) -> None:
        hwnd = _foreground()
        pid = _pid_of(hwnd)
        if hwnd not in self.kinds:
            self.kinds[hwnd] = _kind(hwnd, pid)
        self.samples.append((self.step, hwnd, pid))

    def mark(self, step: str) -> None:
        self.step = step
        self.sample()

    def run(self) -> None:
        while True:
            self.sample()
            if self._halt.wait(_SAMPLE):
                return

    def stop(self) -> None:
        self._halt.set()
        self.join(5)


class _Offscreen:
    """Pids of every off-screen sandbox job, gathered while it lives, and any
    window of theirs ever found on the operator's desktop."""

    def __init__(self, held: _Held) -> None:
        self.held = held
        self.jobs: list[JobProcess] = []
        self.desktops: list[str | None] = []
        self.pids: set[int] = set()
        self.here: dict[int, str] = {}  # hwnd -> kind, on the operator's desktop
        self.looks = 0

    def add(self, pids) -> None:
        for pid in pids:
            self.pids.add(pid)
            self.held.hold(pid)
        self.look()

    def look(self) -> None:
        self.looks += 1
        for hwnd in _windows_here(self.pids, visible_only=False):
            self.here.setdefault(hwnd, _kind(hwnd, _pid_of(hwnd)))

    async def watch(self) -> None:
        while True:
            for job in self.jobs:
                try:
                    self.add(job.pids())
                except JobError:
                    pass
            self.look()
            await asyncio.sleep(_SAMPLE)


_STALLED_DRIVER = textwrap.dedent(
    """
    import asyncio, json, os, sys
    from bridge.testkit import Sandbox
    from bridge.testkit import sandbox as sb
    from bridge.testkit.job import JobProcess

    jobs = []
    real_spawn = JobProcess.spawn

    def spawn(argv, *, env, cwd, desktop=None):
        job = real_spawn(argv, env=env, cwd=cwd, desktop=desktop)
        jobs.append((job, argv[argv.index("--data-dir") + 1], desktop))
        return job

    JobProcess.spawn = staticmethod(spawn)

    async def stall(url, **_kw):
        # The debugging port is up, so the window exists: report and stall
        # here, mid-launch, until this process is killed.
        job, data, desktop = jobs[0]
        info = {"driver": os.getpid(), "pids": job.pids(), "data": data, "desktop": desktop}
        with open(OUT + ".tmp", "w", encoding="utf-8") as f:
            json.dump(info, f)
        os.replace(OUT + ".tmp", OUT)
        await asyncio.sleep(120)

    sb.CdpConnection.connect = stall
    OUT = sys.argv[1]

    async def main():
        async with Sandbox.launch():
            raise SystemExit("the launch should never finish")

    asyncio.run(main())
    """
)


async def _hard_kill_mid_launch(
    tmp: Path, held: _Held, off: _Offscreen, sampler, checked: dict
) -> None:
    """A third off-screen sandbox, its driver killed while the launch stalls."""
    sampler.mark("third: launch")
    out = tmp / "stalled.json"
    err_path = tmp / "stalled.err"
    root: Path | None = None
    with err_path.open("wb") as err:
        proc = subprocess.Popen(
            [sys.executable, "-c", _STALLED_DRIVER, str(out)],
            stdout=subprocess.DEVNULL,
            stderr=err,
            creationflags=_CREATE_NO_WINDOW,
        )
        try:
            held.hold(proc.pid)
            deadline = time.monotonic() + 30.0
            while not out.exists():
                assert proc.poll() is None, err_path.read_text(errors="replace")
                assert time.monotonic() < deadline, "the stalled driver did not report"
                await asyncio.sleep(_SAMPLE)
            info = json.loads(out.read_text(encoding="utf-8"))
            root = Path(info["data"]).parent
            held.hold(info["driver"])
            off.add(info["pids"])
            third = set(info["pids"])
            desktop = info["desktop"]
            assert desktop, "the third sandbox was not given a desktop of its own"
            off.desktops.append(desktop)
            # Its window is there, on its own desktop, before the kill.
            assert await _until(lambda: _windows_there(desktop, third), 10.0), (
                "the third sandbox showed no window to kill"
            )
            checked["third"] = _windows_there(desktop, third)
            off.add(info["pids"])
            sampler.mark("third: hard kill")
            held.kill(info["driver"])
            proc.kill()
            assert await held.gone(third | {info["driver"], proc.pid}) == []
            # Driver death took the desktop with it.
            assert await _until(lambda: not _desktop_exists(desktop), 10.0), (
                f"the third sandbox's desktop {desktop} outlived its driver"
            )
        finally:
            proc.kill()
            proc.wait(5)
            if root is not None:
                shutil.rmtree(root, ignore_errors=True)


def _make_foreground(hwnd: int) -> tuple[bool, str]:
    """Whether ``hwnd`` is the foreground window and stays so for 0.5 s, and why.

    One ``SetForegroundWindow`` from this process is tried if the window did
    not come up in front by itself; no input is injected."""
    deadline = time.monotonic() + 3.0
    while _foreground() != hwnd and time.monotonic() < deadline:
        time.sleep(_SAMPLE)
    how = "came to the front by itself"
    if _foreground() != hwnd:
        granted = bool(_U32.SetForegroundWindow(hwnd))
        time.sleep(0.5)
        how = f"SetForegroundWindow returned {granted}"
    end = time.monotonic() + 0.5
    while time.monotonic() < end:
        if _foreground() != hwnd:
            return False, f"{how}; the foreground lock kept another window in front"
        time.sleep(_SAMPLE)
    return True, how


def _describe(sampler: _Sampler, off: _Offscreen, bad) -> str:
    """Which samples broke the rule, and whose windows they were."""
    found = [(s, h, p) for s, h, p in sampler.samples if bad(h, p)]
    whose = {
        hex(h): f"{sampler.kinds.get(h)}, pid {p}"
        + (" (an off-screen sandbox's)" if p in off.pids else "")
        for _, h, p in found
    }
    steps = sorted({s for s, _, _ in found})
    return f"{len(found)} of {len(sampler.samples)} samples, in steps {steps}: {whose}"


def test_offscreen_sandbox_never_takes_foreground(run, monkeypatch, tmp_path):
    held = _Held()
    off = _Offscreen(held)
    real_spawn = JobProcess.spawn

    def spawn(argv, *, env, cwd, desktop=None):
        job = real_spawn(argv, env=env, cwd=cwd, desktop=desktop)
        if "--offscreen" in argv:
            off.jobs.append(job)
            off.desktops.append(desktop)
        return job

    monkeypatch.setattr(JobProcess, "spawn", staticmethod(spawn))
    sampler = _Sampler()
    checked: dict = {"desktops": _desktops()}

    async def scenario():
        async with Sandbox.launch(offscreen=False) as stand_in:
            standin_pids = set(stand_in.pids())
            mine = _windows_here(standin_pids, visible_only=True)
            assert len(mine) == 1, f"stand-in windows: {mine}"
            standin = mine[0]
            # The reader works: the on-screen window is stamped with the
            # everyday id.
            checked["standin_app_id"] = _read_window_app_id(standin)
            strict, why = await asyncio.to_thread(_make_foreground, standin)
            checked["form"] = ("strict" if strict else "operator active") + f" ({why})"
            checked["before"] = (hex(_foreground()), _pid_of(_foreground()))

            watcher = asyncio.ensure_future(off.watch())
            sampler.start()
            try:
                sampler.mark("second: launch")
                async with Sandbox.launch() as app:
                    off.add(app.pids())
                    (desktop,) = off.desktops
                    assert desktop, "the off-screen sandbox was not given a desktop of its own"
                    pids = set(app.pids())
                    there = _windows_there(desktop, pids)
                    forms = [h for h, cls in there if cls.startswith(_FORM_CLASS)]
                    assert len(forms) == 1, f"windows on {desktop}: {there}"
                    hwnd = forms[0]
                    style = _U32.GetWindowLongPtrW(hwnd, _GWL_EXSTYLE)
                    rect = _rect(hwnd)
                    checked["window"] = {
                        "desktop": desktop.rpartition("\\")[2],
                        "windows there": [cls for _, cls in there],
                        "exstyle": hex(style & 0xFFFFFFFF),
                        "rect": (rect.left, rect.top, rect.right, rect.bottom),
                        "monitor": _U32.MonitorFromRect(
                            ctypes.byref(rect), _MONITOR_DEFAULTTONULL
                        ),
                        "app_id": _read_window_app_id(hwnd),
                    }

                    sampler.mark("second: perm")
                    sid, tid = await app.send("perm", folder=app.paths.work)
                    await app.wait_request(tid)
                    off.look()
                    sampler.mark("second: type")
                    await app.fill(
                        f"{_page.session_pane(sid)} .composer-textarea", "typed off-screen"
                    )
                    off.look()
                    sampler.mark("second: close")
                second = set(off.pids)
                assert await held.gone(second) == [], "the second sandbox left processes"
                assert await _until(lambda: not _desktop_exists(desktop), 10.0), (
                    f"the second sandbox's desktop {desktop} outlived its close"
                )

                await _hard_kill_mid_launch(tmp_path, held, off, sampler, checked)
                sampler.mark("end")
                await asyncio.sleep(0.2)
            finally:
                sampler.stop()
                watcher.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await watcher
            checked["standin"] = standin
            checked["after"] = (hex(_foreground()), _pid_of(_foreground()))

    try:
        run(scenario())
    finally:
        held.close()

    samples = sampler.samples
    print(
        f"\nforeground check form: {checked.get('form')}; "
        f"desktops (this thread, input): {checked['desktops']}; "
        f"{len(samples)} samples; foreground windows seen: "
        f"{ {hex(h): sampler.kinds.get(h) for h in sampler.kinds} }; "
        f"steps: {sorted({s for s, _, _ in samples})}; "
        f"off-screen window: {checked.get('window')}; third: {checked.get('third')}; "
        f"looks on the operator's desktop: {off.looks}; "
        f"stand-in app id: {checked.get('standin_app_id')}; "
        f"foreground before {checked.get('before')}, after {checked.get('after')}"
    )
    assert len(samples) >= 20, "too few foreground samples to mean anything"
    steps = {"second: launch", "second: perm", "second: type", "second: close",
             "third: launch", "third: hard kill"}
    assert steps <= {s for s, _, _ in samples}

    # (a) Never the foreground, whatever the operator is doing.
    assert not any(p in off.pids for _, _, p in samples), _describe(
        sampler, off, lambda _h, p: p in off.pids
    )
    # (b) Nothing of theirs on the operator's desktop: no taskbar button,
    # nothing to click or type into.
    assert off.looks >= 20
    assert off.here == {}, f"off-screen windows on the operator's desktop: {off.here}"

    # (c) On its own desktop, still a tool window off every monitor, never
    # grouped with the pinned icon.
    window = checked["window"]
    assert window["desktop"].startswith("bridge-sandbox-"), window
    style = int(window["exstyle"], 16)
    assert style & _WS_EX_TOOLWINDOW, window
    assert not style & _WS_EX_APPWINDOW, window
    left, top, _right, _bottom = window["rect"]
    assert left <= -20000 and top <= -20000, window
    assert not window["monitor"], window
    assert checked["standin_app_id"] == APP_ID
    assert window["app_id"] != APP_ID, window
    assert len(off.desktops) == 2 and len(set(off.desktops)) == 2, off.desktops

    # (d) With the stand-in in front, the foreground never moved at all.
    standin = checked["standin"]
    if checked["form"].startswith("strict"):
        assert all(h == standin for _, h, _ in samples), _describe(
            sampler, off, lambda h, _p: h != standin
        )
