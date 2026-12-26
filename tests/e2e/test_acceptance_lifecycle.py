"""Lifecycle acceptance checks for the sandbox driver (ON-025).

Each test launches the real Bridge window (fake adapter, off-screen) and
proves that every exit path leaves no process of the sandbox's job alive.
Process handles are opened as soon as a pid is seen, so pid reuse cannot
fake a pass. Only processes these tests started are ever killed.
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
import time
from ctypes import wintypes
from pathlib import Path

import pytest

if os.name != "nt":
    pytest.skip("Windows: handles and job objects", allow_module_level=True)

from bridge.testkit import BootError, Sandbox, SandboxError
from bridge.testkit import sandbox as sb
from bridge.testkit.job import JobError, JobProcess

pytestmark = pytest.mark.e2e_acceptance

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
_CREATE_NO_WINDOW = 0x08000000

_REFUSE_LIST = """
(() => {
  const send = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) {
    try {
      const msg = JSON.parse(data);
      if (msg && msg.op === "list") { msg.op = "list_refused"; data = JSON.stringify(msg); }
    } catch (_) {}
    return send.call(this, data);
  };
})();
"""


class _Held:
    """Process handles opened as soon as a pid is seen."""

    def __init__(self) -> None:
        self.handles: dict[int, int] = {}

    def hold(self, pid: int) -> None:
        if pid in self.handles:
            return
        h = _K32.OpenProcess(_ACCESS, False, pid)
        if h:  # a pid that cannot be opened has already gone
            self.handles[pid] = h

    def alive(self) -> list[int]:
        return [p for p, h in self.handles.items()
                if _K32.WaitForSingleObject(h, 0) == _WAIT_TIMEOUT]

    async def gone(self, timeout: float = 10.0) -> list[int]:
        deadline = time.monotonic() + timeout
        while (left := self.alive()) and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        return left

    def kill_leftovers(self) -> None:
        for pid in self.alive():
            _K32.TerminateProcess(self.handles[pid], 1)

    def close(self) -> None:
        self.kill_leftovers()
        for h in self.handles.values():
            _K32.CloseHandle(h)
        self.handles.clear()


class _Tracker:
    """Records every job the sandbox spawns and holds each pid it ever has."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.jobs: list[JobProcess] = []
        self.roots: list[Path] = []
        self.held = _Held()
        self.fail_spawn = False
        real_spawn = JobProcess.spawn

        def spawn(argv, *, env, cwd, desktop=None):
            if self.fail_spawn:
                raise JobError(5, "CreateProcessW failed: injected")
            self.roots.append(Path(argv[argv.index("--data-dir") + 1]).parent)
            job = real_spawn(argv, env=env, cwd=cwd, desktop=desktop)
            self.jobs.append(job)
            self.sample()
            return job

        monkeypatch.setattr(JobProcess, "spawn", staticmethod(spawn))

    def sample(self) -> None:
        for job in self.jobs:
            try:
                pids = job.pids()
            except JobError:
                continue
            for pid in pids:
                self.held.hold(pid)

    async def watch(self) -> None:
        while True:
            self.sample()
            await asyncio.sleep(0.05)

    def close(self) -> None:
        self.held.close()
        for root in self.roots:
            shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def tracker(monkeypatch):
    t = _Tracker(monkeypatch)
    try:
        yield t
    finally:
        t.close()


async def _watching(tracker: _Tracker, coro):
    watcher = asyncio.ensure_future(tracker.watch())
    try:
        return await coro
    finally:
        watcher.cancel()
        with pytest.raises(asyncio.CancelledError):
            await watcher


def test_launch_ready_on_empty_sandbox_and_close_leaves_nothing(run, tracker):
    async def scenario():
        async with Sandbox.launch() as app:
            root = app.paths.root
            assert await app.eval("window.__bridge.boot") == {"ok": True}
            port_file = app.paths.data / "webview" / "EBWebView" / "DevToolsActivePort"
            assert port_file.is_file()
            port = int(port_file.read_text().split()[0])
            pids = app.pids()
            listeners = sb.listeners(port)
            assert listeners
            assert all(addr == "127.0.0.1" and pid in pids for addr, pid in listeners)
            assert app.errors() == []
            assert list((app.paths.data / "logs").glob("bridge_*.log"))
        assert await tracker.held.gone() == []
        assert len(tracker.held.handles) >= 3  # launcher, Bridge, WebView2 tree
        assert not root.exists()

    run(_watching(tracker, scenario()))


def test_refused_initial_call_fails_fast_with_boot_error(run, tracker):
    async def scenario():
        started = time.monotonic()
        with pytest.raises(BootError) as ei:
            async with Sandbox.launch(init_script=_REFUSE_LIST):
                pytest.fail("launch should not succeed")
        assert time.monotonic() - started < 10.0
        assert "list_refused" in str(ei.value) and "boot" in str(ei.value)
        assert await tracker.held.gone() == []
        assert tracker.roots[0].exists()

    run(_watching(tracker, scenario()))


def test_readiness_timeout_cleans_up(run, tracker):
    async def scenario():
        with pytest.raises(BootError, match="timed out") as ei:
            async with Sandbox.launch(startup_timeout=0.5):
                pytest.fail("launch should not succeed")
        assert "waiting for" in str(ei.value)
        assert await tracker.held.gone() == []
        assert tracker.held.handles  # the launch got far enough to have processes
        assert tracker.roots[0].exists()
        assert str(tracker.roots[0]) in str(ei.value)

    run(_watching(tracker, scenario()))


def test_exception_in_block_keeps_root_with_artefacts(run, tracker):
    async def scenario():
        with pytest.raises(RuntimeError, match="boom") as ei:
            async with Sandbox.launch() as app:
                root = app.paths.root
                raise RuntimeError("boom")
        notes = "\n".join(getattr(ei.value, "__notes__", []))
        assert str(root) in notes
        art = root / "artefacts"
        for name in ("screen.png", "text.txt", "errors.json", "frames.json"):
            assert (art / name).is_file(), name
            assert str(art / name) in notes
        assert (art / "screen.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        assert json.loads((art / "frames.json").read_text(encoding="utf-8"))
        assert await tracker.held.gone() == []

    run(_watching(tracker, scenario()))


def test_cancel_during_launch_cleans_up(run, tracker):
    entered = False

    async def enter():
        nonlocal entered
        async with Sandbox.launch():
            entered = True
            await asyncio.sleep(60)

    async def scenario():
        task = asyncio.ensure_future(enter())
        await asyncio.sleep(1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not entered, "the launch finished before the cancel; nothing tested"
        assert await tracker.held.gone() == []
        assert tracker.held.handles
        assert tracker.roots[0].exists()

    run(_watching(tracker, scenario()))


def test_failed_restart_cleans_up(run, tracker):
    async def scenario():
        with pytest.raises(SandboxError, match="spawn") as ei:
            async with Sandbox.launch() as app:
                root = app.paths.root
                tracker.fail_spawn = True
                await app.restart()
        assert "injected" in str(ei.value)
        assert await tracker.held.gone() == []
        assert len(tracker.jobs) == 1
        assert root.exists()

    run(_watching(tracker, scenario()))


_DRIVER = textwrap.dedent(
    """
    import asyncio, json, os, sys
    from bridge.testkit import Sandbox

    async def main(out):
        async with Sandbox.launch() as app:
            info = {"driver": os.getpid(), "pids": app.pids(), "root": str(app.paths.root)}
            with open(out + ".tmp", "w", encoding="utf-8") as f:
                json.dump(info, f)
            os.replace(out + ".tmp", out)
            await asyncio.sleep(120)

    asyncio.run(main(sys.argv[1]))
    """
)


def test_driver_hard_kill_closes_window_and_children(tmp_path):
    out = tmp_path / "pids.json"
    err = (tmp_path / "driver.err").open("wb")
    held = _Held()
    root: Path | None = None
    proc = subprocess.Popen(
        [sys.executable, "-c", _DRIVER, str(out)],
        stdout=subprocess.DEVNULL,
        stderr=err,
        creationflags=_CREATE_NO_WINDOW,
    )
    try:
        held.hold(proc.pid)
        deadline = time.monotonic() + 30.0
        while not out.exists():
            assert proc.poll() is None, (tmp_path / "driver.err").read_text(errors="replace")
            assert time.monotonic() < deadline, "the driver did not report its pids"
            time.sleep(0.05)
        info = json.loads(out.read_text(encoding="utf-8"))
        held.hold(info["driver"])
        for pid in info["pids"]:
            held.hold(pid)
        root = Path(info["root"])
        bridge_pids = [p for p in info["pids"] if p in held.handles]
        assert len(bridge_pids) >= 3

        # Kill the interpreter that holds the job handle, then its launcher.
        _K32.TerminateProcess(held.handles[info["driver"]], 1)
        proc.kill()

        assert asyncio.run(held.gone(10.0)) == []
    finally:
        held.close()
        proc.wait(5)
        err.close()
        if root is not None:
            shutil.rmtree(root, ignore_errors=True)


def test_restart_reconnects_on_same_data(run, tracker):
    async def scenario():
        async with Sandbox.launch() as app:
            data = app.paths.data
            port_file = data / "webview" / "EBWebView" / "DevToolsActivePort"
            old_stamp = port_file.stat().st_mtime_ns
            old_pids = set(app.pids())
            await app.restart()
            assert app.paths.data == data
            assert await app.eval("window.__bridge.boot") == {"ok": True}
            assert port_file.is_file() and port_file.stat().st_mtime_ns != old_stamp
            assert old_pids.isdisjoint(app.pids())
            assert [p for p in tracker.held.alive() if p in old_pids] == []
            assert app.errors() == []
        assert len(tracker.jobs) == 2
        assert await tracker.held.gone() == []

    run(_watching(tracker, scenario()))
