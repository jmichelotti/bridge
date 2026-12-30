"""What happens to the window over its life: a second start, and an engine that dies (ON-040)."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import os
import signal
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path

import aiohttp
import pytest

from bridge.testkit import Sandbox, SandboxError
from bridge.testkit import sandbox as sb
from bridge.doorbell import ring
from bridge.testkit.cdp import CdpConnection, CdpError
from bridge.testkit.job import JobProcess
from bridge.webview_guard import seconds_connected
from tests.processes import gone, running

pytestmark = pytest.mark.e2e
# A test computer can be busy. These only bound what would else hang, so they are generous.
_PATIENCE = 30.0
windows = pytest.mark.skipif(os.name != "nt", reason="Windows: WebView2 and its graphics process")
linux = pytest.mark.skipif(os.name == "nt", reason="Linux: the window that Qt draws")


async def _tell_the_engine(app: Sandbox, method: str, times: int = 1) -> None:
    """`Browser.crash` is not a kill from outside: the engine ends as it does by itself, crash report and all."""
    async with aiohttp.ClientSession() as http:
        async with http.get(f"http://127.0.0.1:{app._port}/json/version") as reply:
            address = (await reply.json(content_type=None))["webSocketDebuggerUrl"]
        engine = await CdpConnection.connect(address, http=http)
        for _ in range(times):
            with contextlib.suppress(CdpError, TimeoutError):
                await engine.call(method, timeout=3.0)
            if times > 1:
                await asyncio.sleep(1.0)
        await engine.close()


def _kinds(app: Sandbox) -> list[str]:
    log = app.paths.data / "logs" / "crashes.jsonl"
    return [json.loads(line)["kind"] for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


async def _wait_for(app: Sandbox, kind: str, seconds: float) -> None:
    until = time.monotonic() + seconds
    while kind not in _kinds(app) and time.monotonic() < until:
        await asyncio.sleep(0.2)


# A Bridge that has been running since before it knew this request: its window loads the page of today.
_AN_OLDER_BRIDGE = """
(() => {
  const send = WebSocket.prototype.send;
  WebSocket.prototype.send = function (data) {
    return send.call(this, String(data).replace('"op":"unsent"', '"op":"no-such-op"'));
  };
})();
"""


async def _start_another(app: Sandbox) -> tuple[int | None, float, str]:
    """Bridge again on the same folder and the same desktop: how it ended, after how long, and what it wrote."""
    env = sb.build_env(os.environ, claude_empty=app.paths.claude_empty)
    argv = [sys.executable, "-m", "bridge.app", "--data-dir", str(app.paths.data), "--fake", "--offscreen"]
    before = set((app.paths.data / "logs").glob("bridge_*.log"))
    while time.time() % 1 > 0.5 or any(p.stem.endswith(time.strftime("%H%M%S")) for p in before):
        await asyncio.sleep(0.05)  # a log is named by the second
    started = time.monotonic()
    other = JobProcess.spawn(argv, env=env, cwd=app.paths.root, desktop=app._desktop.path)
    try:
        code = await asyncio.to_thread(other.wait_exit, 20.0)
        took = time.monotonic() - started
        [log] = set((app.paths.data / "logs").glob("bridge_*.log")) - before
        return code, took, log.read_text(encoding="utf-8", errors="replace")
    finally:
        other.close()


@windows
def test_the_window_over_its_life(run):
    async def scenario():
        async with Sandbox.launch(init_script=_AN_OLDER_BRIDGE) as app:  # fails unless the page starts
            assert await app.eval("window.__bridge.unsent('new:any')") == ""

            # Clicking the icon again while Bridge is open.
            code, took, said = await _start_another(app)
            assert code == 0 and took < 15, (code, took, said)
            assert "another one is open on this folder" in said
            assert await app.eval("window.__bridge.boot.ok") is True

            # Its engine dies. The sandbox's own connection ends with it, and the next engine opens
            # no debugging port, so the rest is read from Bridge's logs.
            bridge = app._job.pid
            await _tell_the_engine(app, "Browser.crash")
            await _wait_for(app, "EngineIsBack", _PATIENCE)
            # While nobody is connected Windows takes the graphics away again and again, which is another story.
            assert [k for k in _kinds(app) if k != "GpuProcessExited"] == ["BrowserProcessExited", "EngineIsBack"]
            assert bridge in app.pids()  # the process the chats run in noticed nothing of it

    run(scenario())


_ASK = """
new Promise((done, failed) => {
  const ws = new WebSocket(`ws://${location.host}/ws${location.search}`);
  ws.onopen = () => ws.send(JSON.stringify({ id: "test", ...%s }));
  ws.onmessage = (m) => { const said = JSON.parse(m.data); if (said.id === "test") { ws.close(); done(said); } };
  ws.onerror = () => failed(new Error("no connection"));
})
"""


def _holder(app: Sandbox) -> int:
    """The Bridge that has the place on the folder, or had it last."""
    try:
        return int((app.paths.data / "running.lock").read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 0


def _has_a_page(bridge: int) -> bool:
    """Whether a window's engine runs below this process, with a page in it."""
    parents = {pid: parent for pid, parent, _line in running()}
    for pid in (pid for pid, _parent, line in running() if "--type=renderer" in line):
        while pid in parents:
            pid = parents[pid]
            if pid == bridge:
                return True
    return False


def _close(app: Sandbox, bridge: int) -> None:
    """End a Bridge that no sandbox holds, as a click on the cross would. What has opened it goes first: it would tell the
    operator that Bridge did not start."""
    for pid, _parent, line in running():
        if "after.py" in line and app.paths.root.name in line:
            os.kill(pid, signal.SIGTERM)
    if os.name == "nt":
        # The window's process is below Bridge, and on Windows below its own launcher too.
        table, ours = running(), {bridge}
        while more := {pid for pid, parent, _line in table if parent in ours} - ours:
            ours |= more
        user32 = ctypes.WinDLL("user32")
        each = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumDesktopWindows.argtypes = (wintypes.HANDLE, each, wintypes.LPARAM)
        user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        @each
        def look(hwnd, _):
            owner, title = wintypes.DWORD(), ctypes.create_unicode_buffer(20)
            user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
            user32.GetWindowTextW(wintypes.HWND(hwnd), title, 20)
            if owner.value in ours and title.value == "Bridge":
                user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
            return True

        user32.EnumDesktopWindows(app._job._desktop, look, 0)
    else:
        os.kill(bridge, signal.SIGTERM)
    if not gone(bridge, within=20):
        os.kill(bridge, signal.SIGTERM if os.name == "nt" else signal.SIGKILL)
        raise AssertionError("the second Bridge did not close")


def test_it_opens_again_when_it_is_told_to(run):
    """As after an update: the next Bridge is started from outside, with the same arguments, once this one has ended."""

    async def scenario():
        async with Sandbox.launch() as app:
            first, second = _holder(app), 0
            log = app.paths.data / "logs" / "update.log"
            _, turn = await app.send("perm", folder=app.paths.work)
            await app.wait_request(turn)
            assert (await app.eval(_ASK % '{"op": "restart"}'))["result"] == {"working": 1}
            assert (await app.eval(_ASK % '{"op": "restart", "anyway": 1}', timeout=40)) == {"type": "reply", "id": "test", "ok": True, "result": {}}
            try:
                assert await asyncio.to_thread(app._job.wait_exit, 20) == 0
                until = time.monotonic() + 90
                while (second := _holder(app)) in (0, first) or not await asyncio.to_thread(_has_a_page, second):
                    assert time.monotonic() < until, log.read_text(encoding="utf-8", errors="replace") if log.exists() else "nobody has started it"
                    await asyncio.sleep(0.5)
                [line] = [line for pid, _parent, line in running() if pid == second]
                assert "--fake" in line and "--offscreen" in line and app.paths.root.name in line
                assert "did not" not in log.read_text(encoding="utf-8", errors="replace")
                assert sorted(p.name for p in (app.paths.data / "update").iterdir()) in (["after.py"], ["after.py", "start.lnk"])
            finally:
                if second not in (0, first):
                    await asyncio.to_thread(_close, app, second)

    run(scenario())


def _press_the_bar(app: Sandbox) -> str:
    """Presses the button above the page, which is Windows' own, and gives what the bar says."""
    user32 = ctypes.WinDLL("user32")
    each = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumDesktopWindows.argtypes = (wintypes.HANDLE, each, wintypes.LPARAM)
    user32.EnumChildWindows.argtypes = (wintypes.HWND, each, wintypes.LPARAM)
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    texts: dict[str, int] = {}

    @each
    def look(hwnd, _):
        text = ctypes.create_unicode_buffer(400)
        user32.GetWindowTextW(wintypes.HWND(hwnd), text, 400)
        texts[text.value] = hwnd
        return True

    @each
    def into(hwnd, _):
        user32.EnumChildWindows(hwnd, look, 0)
        return True

    user32.EnumDesktopWindows(app._job._desktop, into, 0)
    assert "Renew the window" in texts, texts
    user32.PostMessageW(texts["Renew the window"], 0x00F5, 0, 0)  # BM_CLICK
    return next(text for text in texts if "Renewing it would lose" in text)


def _talks_to(app: Sandbox, port: int) -> bool:
    """Whether a page of this window is connected to Bridge: after a fresh engine nothing else tells."""
    command = f"(Get-NetTCPConnection -RemotePort {port} -State Established -ErrorAction SilentlyContinue).OwningProcess"
    out = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True, timeout=30).stdout
    return bool({int(pid) for pid in out.split()} & set(app.pids()))


async def _lose_the_graphics(app: Sandbox) -> int:
    """Three times in a row, as when Windows' own window manager crashes at a disconnect of Remote Desktop
    (ON-041, ON-045). Gives Bridge's port."""
    port = int(await app.eval("location.port"))
    await _tell_the_engine(app, "Browser.crashGpuProcess", times=3)
    return port


_NOBODY = "nobody is connected to this session, and until then Bridge waits"
_DROP_A_PICTURE = """
(() => {
  const png = Uint8Array.from(atob("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="), (c) => c.charCodeAt(0));
  const files = new DataTransfer();
  files.items.add(new File([png], "a.png", { type: "image/png" }));
  document.querySelector(".pane .composer-textarea").dispatchEvent(new DragEvent("drop", { dataTransfer: files, bubbles: true, cancelable: true }));
})()
"""


@windows
def test_a_window_that_lost_its_graphics_gets_a_fresh_engine(run):
    if seconds_connected() is None:
        pytest.skip(_NOBODY)

    async def scenario():
        async with Sandbox.launch() as app:
            bridge = app._job.pid
            port = await _lose_the_graphics(app)
            await _wait_for(app, "EngineIsBack", _PATIENCE)
            assert _kinds(app) == ["GpuProcessExited"] * 3 + ["EngineReplaced", "EngineIsBack"]
            await asyncio.sleep(2)
            assert _talks_to(app, port) and bridge in app.pids()

    run(scenario())


@windows
def test_the_operator_is_asked_before_something_is_lost(run):
    if seconds_connected() is None:
        pytest.skip(_NOBODY)

    async def scenario():
        async with Sandbox.launch() as app:
            await app.eval(_DROP_A_PICTURE)
            await app.wait_until("!!document.querySelector('.composer-attachments:not([hidden])')", timeout=_PATIENCE)
            port = await _lose_the_graphics(app)
            await _wait_for(app, "RenewalWaits", _PATIENCE)
            await asyncio.sleep(3)
            assert _kinds(app) == ["GpuProcessExited"] * 3 + ["RenewalWaits"]
            assert "lose an attached file or picture" in _press_the_bar(app)
            await _wait_for(app, "EngineIsBack", _PATIENCE)
            assert _kinds(app)[3:] == ["RenewalWaits", "EngineReplaced", "EngineIsBack"]
            await asyncio.sleep(2)
            assert _talks_to(app, port)

    run(scenario())


@linux
def test_a_second_start_goes_to_the_open_window(run):
    async def scenario():
        async with Sandbox.launch() as app:
            code, took, said = await _start_another(app)
            assert code == 0 and took < 15, (code, took, said)
            assert "another one is open on this folder" in said
            assert await app.eval("window.__bridge.boot.ok") is True

    run(scenario())


async def _comes_back(app: Sandbox, seconds: float) -> float:
    """How long until the page is there again, with nothing of the one before."""
    started = time.monotonic()
    while time.monotonic() - started < seconds:
        with contextlib.suppress(CdpError, SandboxError, TimeoutError):
            if await app.eval("!window.before && !!window.__bridge?.boot?.ok", timeout=1.0):
                return time.monotonic() - started
        await asyncio.sleep(0.05)
    raise AssertionError(f"the page did not come back within {seconds} s: {_kinds(app)}")


@linux
def test_a_page_that_dies_comes_back(run):
    async def scenario():
        async with Sandbox.launch() as app:
            _, turn = await app.send("hi", folder=app.paths.work)
            await app.wait_turn_done(turn)
            bridge = app._job.pid
            for _ in range(2):
                await app.eval("window.before = true")
                pages = [pid for pid in app.pids() if b"--type=renderer" in Path(f"/proc/{pid}/cmdline").read_bytes()]
                assert pages
                for pid in pages:
                    os.kill(pid, signal.SIGKILL)
                await _comes_back(app, _PATIENCE)
            assert _kinds(app) == ["RenderProcessExited"] * 2 and bridge in app.pids()
            await app.wait_text("hi")  # the chat is there as before
            _, turn = await app.send("again")
            assert await app.wait_turn_done(turn) == "normal"

    run(scenario())


@linux
@pytest.mark.parametrize("told", ["Ctrl+C", "SIGTERM", "systemd"])
@pytest.mark.parametrize("busy_with", ["long", "perm"])
def test_it_closes_when_it_is_told_to(run, told, busy_with):
    """As on a click on the cross: Ctrl+C in a terminal, which goes to the whole group, and what systemd does at the end of the session."""

    async def scenario():
        async with Sandbox.launch() as app:
            chat, turn = await app.send(busy_with, folder=app.paths.work)
            job = app._job
            if told == "Ctrl+C":
                os.killpg(os.getpgid(job.pid), signal.SIGINT)
            elif told == "SIGTERM":
                os.kill(job.pid, signal.SIGTERM)
            else:
                await asyncio.to_thread(subprocess.run, ["systemctl", "--user", "stop", job._job.name], check=True, timeout=25)
            assert await asyncio.to_thread(job.wait_exit, _PATIENCE) == 0
            until = time.monotonic() + _PATIENCE
            while job.pids():  # the engine's processes notice the end of Bridge by themselves
                assert time.monotonic() < until, job.pids()
                await asyncio.sleep(0.02)
            [log] = app.paths.data.rglob(f"{chat}/events.jsonl")
            records = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            assert records[-1]["kind"] == "state" and records[-1]["data"]["state"] == "stopped", records[-3:]

    run(scenario())


@linux
def test_the_clipboard_works(run):
    """pywebview's own answer to the page's question fails, and then the page waits for ever."""

    async def scenario():
        async with Sandbox.launch() as app:
            say = "navigator.clipboard.writeText('from Bridge').then(() => 'written', (e) => String(e))"
            assert await app.eval(say, timeout=_PATIENCE) == "written"
            assert await app.eval("navigator.clipboard.readText().then((t) => t, (e) => String(e))", timeout=_PATIENCE) == "from Bridge"
            refused = "new Promise((done) => navigator.geolocation.getCurrentPosition(() => done('told'), (e) => done(e.code)))"
            assert await app.eval(refused, timeout=_PATIENCE) == 1  # PERMISSION_DENIED

    run(scenario())


@contextlib.asynccontextmanager
async def _background(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A background Bridge with made-up tools, in a tree of its own, with no window yet."""
    paths = sb.make_scratch(base=tmp_path)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    port = sb.debugging_port()
    env = sb.build_env(os.environ, claude_empty=paths.claude_empty, port=port)
    desktop = sb.Desktop.create() if os.name == "nt" else None
    argv = [sys.executable, "-m", "bridge.app", "--data-dir", str(paths.data), "--fake", "--background", "--offscreen"]
    job = JobProcess.spawn(argv, env=env, cwd=paths.root, desktop=desktop.path if desktop else None)
    app = Sandbox(paths, fake=True, offscreen=True)
    app._job, app._port, app._desktop = job, port, desktop
    app._given_port = port
    app._http = aiohttp.ClientSession()
    try:
        until = time.monotonic() + 60
        while ring(paths.data, {"ask": "start"}, timeout=0.5) != {"said": "open"}:
            assert time.monotonic() < until and job.alive()
            await asyncio.sleep(0.05)
        yield app
    finally:
        app.cdp = None
        await app.close()


async def _ready(app: Sandbox) -> None:
    """The sandbox's own has no limit, its usual caller sets one. Without, a mistake here would hang for ever."""
    try:
        await asyncio.wait_for(app._ready(), 60.0)
    except TimeoutError:
        raise AssertionError(f"no page within 60 s, waiting for: {app._stage}") from None


def _forgotten(port_file: Path) -> bool:
    try:
        port_file.unlink(missing_ok=True)
    except OSError:  # the engine of the window before has it still
        return False
    return True


async def _window_again(app: Sandbox) -> None:
    """Back to how it was before there was a window: on Windows each engine takes a port of its own and writes it down."""
    app.cdp = None
    app._port = app._given_port
    await _until(lambda: _forgotten(app.paths.data.joinpath(*sb._PORT_FILE)), _PATIENCE)
    _ask_for_a_window(app)
    await _ready(app)


def _windows_of(app: Sandbox) -> list[tuple[int, ...]]:
    """One entry for each window: its processes, the one that has the window last. On Windows the python of a virtual
    environment is a launcher whose child runs the module, both with the same command line."""
    ours = set(app.pids())
    found = {pid: parent for pid, parent, line in running() if "bridge.window" in line and pid in ours}
    windows = []
    for first in (pid for pid, parent in found.items() if parent not in found):
        chain = [first]
        while below := [pid for pid, parent in found.items() if parent == chain[-1]]:
            chain.append(below[0])
        windows.append(tuple(chain))
    return windows


def _ask_for_a_window(app: Sandbox) -> None:
    assert ring(app.paths.data, {"ask": "window", "display": {}}, timeout=_PATIENCE) == {"said": "coming"}


async def _until(what, seconds: float) -> None:
    until = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < until
        await asyncio.sleep(0.05)


def test_closing_the_window_leaves_the_chat_at_work(run, tmp_path, monkeypatch):
    """A background Bridge's window is only a window: its chat goes on when that process ends."""

    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            _ask_for_a_window(app)
            await _ready(app)
            sid, tid = await app.send("long", folder=app.paths.work)
            log = app.paths.data / "sessions" / sid / "events.jsonl"

            def states() -> list[str]:
                said = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
                return [json.loads(line)["data"]["state"] for line in said if json.loads(line).get("kind") == "state"]

            await _until(lambda: "working" in states(), _PATIENCE)
            [window] = _windows_of(app)
            if os.name == "nt":
                app._job.post_close()
            else:
                os.kill(window[-1], signal.SIGTERM)
            await _until(lambda: gone(*window, within=0.01), _PATIENCE)
            assert app._job.alive()
            # On a busy computer the made-up turn, two seconds long, can be over before the window has gone.
            assert states()[-1] in ("working", "idle")
            await _until(lambda: states()[-1] == "idle", _PATIENCE)
            said = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
            assert [r["data"]["ended"] for r in said if r.get("kind") == "turn_done"] == ["normal"]
            assert "stopped" not in states()

    run(scenario())


def test_two_asks_make_one_window_and_the_next_ask_after_it_died_another(run, tmp_path, monkeypatch):
    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            assert _windows_of(app) == []
            await asyncio.gather(*(asyncio.to_thread(_ask_for_a_window, app) for _ in range(2)))
            await _ready(app)
            _ask_for_a_window(app)  # to the front
            [first] = _windows_of(app)
            os.kill(first[-1], signal.SIGTERM)
            await _until(lambda: gone(*first, within=0.01), _PATIENCE)
            _ask_for_a_window(app)
            await _until(lambda: len(_windows_of(app)) == 1, _PATIENCE)
            assert app._job.alive() and _windows_of(app) != [first]

    run(scenario())


def test_the_window_of_a_bridge_that_was_killed_ends_too(run, tmp_path, monkeypatch):
    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            _ask_for_a_window(app)
            await _ready(app)
            [window] = _windows_of(app)
            app.cdp = None
            os.kill(_holder(app), signal.SIGTERM if os.name == "nt" else signal.SIGKILL)  # on Windows either one is a kill
            await _until(lambda: gone(*window, within=0.01), _PATIENCE)
            await _until(lambda: not app.pids(), _PATIENCE)

    run(scenario())


_KEEPS = "import('/js/store.js').then((store) => { store.setTheme('paper'); store.setSidebarWidth(333); return true; })"
_KEPT = "[document.documentElement.dataset.theme, document.documentElement.style.getPropertyValue('--sidebar-w'), window.__bridge.store.promptHistory.map((e) => e.text)]"
_WRITTEN = "a sentence that only its writer knows"


def _holding(app: Sandbox, under: Path, what: bytes, all_readable: bool = False) -> list[str]:
    """The files that have `what` in them. An engine that runs holds some and refuses to have them read."""
    found = []
    for path in under.rglob("*"):
        try:
            if path.is_file() and what in path.read_bytes():
                found.append(str(path.relative_to(app.paths.root)))
        except OSError:
            if all_readable:
                raise
    return found


def test_the_token_is_nowhere_but_in_the_window(run, tmp_path, monkeypatch):
    """Not where another program of the operator's could read it: command lines, environments, files. Windows gives no
    environment of another process to read, so that one is looked at on Linux only. Nor does the engine keep what the
    operator wrote in the page, and what the page remembers is there in the next window all the same."""

    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            _ask_for_a_window(app)
            await _ready(app)
            sid, tid = await app.send(_WRITTEN, folder=app.paths.work)
            await app.wait_turn_done(tid)
            assert await app.eval(_KEEPS) is True
            await asyncio.sleep(1.0)  # the page tells Bridge in short pauses
            token = (await app.eval("new URLSearchParams(location.search).get('token')")).encode()
            assert len(token) > 20

            def found(*, all_readable: bool = False) -> list[str]:
                ours = set(app.pids())
                places = [f"the command line of {pid}" for pid, _parent, line in running() if pid in ours and token.decode() in line]
                for pid in ours if os.name != "nt" else ():
                    with contextlib.suppress(OSError):
                        if token in Path(f"/proc/{pid}/environ").read_bytes():
                            places.append(f"/proc/{pid}/environ")
                engine = app.paths.data / "webview"
                return places + _holding(app, app.paths.root, token, all_readable) + _holding(app, engine, _WRITTEN.encode(), all_readable)

            assert found() == []
            # A second window loads the page with the earlier message in it.
            [first] = _windows_of(app)
            os.kill(first[-1], signal.SIGTERM)
            await _until(lambda: gone(*first, within=0.01), _PATIENCE)
            await _window_again(app)
            assert await app.eval(_KEPT) == ["paper", "333px", [_WRITTEN]]
            await asyncio.sleep(1.0)
            assert found() == []
            assert ring(app.paths.data, {"ask": "quit", "agreed": 0}, timeout=_PATIENCE) == {"said": "quitting"}
            assert await asyncio.to_thread(app._job.wait_exit, 20) == 0
            await _until(lambda: not app.pids(), _PATIENCE)
            # Also what the engine writes when it closes, and now the files that it held open are read too.
            assert found(all_readable=True) == []

    run(scenario())


async def _close_the_window(app: Sandbox) -> None:
    [window] = _windows_of(app)
    if os.name == "nt":
        app._job.post_close()
    else:
        os.kill(window[-1], signal.SIGTERM)
    await _until(lambda: gone(*window, within=0.01), _PATIENCE)


_NOTE_SHOWN = "!document.getElementById('went-on-note').hidden"


def test_the_note_about_chats_that_went_on_comes_once(run, tmp_path, monkeypatch):
    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            _ask_for_a_window(app)
            await _ready(app)
            await _close_the_window(app)  # over no chat: nothing went on
            await _window_again(app)
            await asyncio.sleep(1.0)
            assert await app.eval(_NOTE_SHOWN) is False
            _, turn = await app.send("hi", folder=app.paths.work)
            await app.wait_turn_done(turn)
            await _close_the_window(app)
            await _window_again(app)
            await app.wait_until(_NOTE_SHOWN, timeout=_PATIENCE)
            said = await app.text("#went-on-note .update-bar-text")
            assert said == "Your chats went on while the window was closed. Quit Bridge, at the bottom of the sidebar, stops them."
            await app.click("#btn-went-on-ok")
            assert await app.eval(_NOTE_SHOWN) is False
            await asyncio.sleep(1.0)  # the page tells Bridge in short pauses
            await _close_the_window(app)
            await _window_again(app)
            await asyncio.sleep(1.0)
            assert await app.eval(_NOTE_SHOWN) is False
            assert "bridge.wentOnTold" in (app.paths.data / "page.json").read_text(encoding="utf-8")

    run(scenario())


def test_quit_in_the_sidebar_asks_when_a_chat_works(run, tmp_path, monkeypatch):
    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            _ask_for_a_window(app)
            await _ready(app)
            _, turn = await app.send("perm", folder=app.paths.work)  # waits for an answer, so it stays at work
            await app.wait_request(turn)
            bar = "document.getElementById('update-bar')"
            await app.click("#btn-quit")
            await app.wait_text("1 chat is at work. Quitting stops it, and you can go on with it afterwards.")
            await app.click('#update-bar-buttons [data-do="not-now"]')
            await app.wait_until(f"{bar}.hidden")
            assert app._job.alive()
            await app.click("#btn-quit")
            await app.wait_until(f"!{bar}.hidden")
            [window] = _windows_of(app)
            await app.click('#update-bar-buttons [data-do="anyway"]')
            assert await asyncio.to_thread(app._job.wait_exit, 30) == 0
            await _until(lambda: gone(*window, within=0.01), _PATIENCE)

    run(scenario())


_HOLD_THE_SOCKETS = """
(() => {
  const Real = window.WebSocket;
  window.__sockets = [];
  window.WebSocket = class extends Real { constructor(...args) { super(...args); window.__sockets.push(this); } };
})();
"""


@pytest.mark.parametrize(("why", "said"), [("quit", "Bridge has quit."), ("restart", "Bridge is restarting.")])
def test_a_page_that_hears_that_bridge_goes_does_not_try_again(run, why, said):
    """In a real run its window goes with Bridge, so the frame is made up here, and the line cut."""

    async def scenario():
        async with Sandbox.launch(init_script=_HOLD_THE_SOCKETS) as app:
            frame = json.dumps(json.dumps({"type": "closing", "why": why}))
            await app.eval(f"window.__sockets[0].dispatchEvent(new MessageEvent('message', {{ data: {frame} }})); window.__sockets[0].close(); true")
            await app.wait_until("!window.__bridge.store.connected")
            await asyncio.sleep(1.5)  # it would have tried after a third of a second
            assert await app.eval("window.__sockets.length") == 1
            banner = "document.getElementById('conn-banner')"
            assert await app.eval(f"[{banner}.hidden, {banner}.textContent, {banner}.classList.contains('calm')]") == [False, said, True]

    run(scenario())


def test_a_background_bridge_comes_back_after_a_restart_without_a_window(run, tmp_path, monkeypatch):
    """The whole way: `after.py` runs `bridge --start` through uv, which starts the next one detached. With made-up tools no
    window comes back, also where one was open."""

    async def scenario():
        async with _background(tmp_path, monkeypatch) as app:
            first, second = _holder(app), 0
            log = app.paths.data / "logs" / "update.log"
            _ask_for_a_window(app)
            await _ready(app)
            assert (await app.eval(_ASK % '{"op": "restart"}', timeout=40))["ok"] is True
            try:
                assert await asyncio.to_thread(app._job.wait_exit, 30) == 0
                until = time.monotonic() + 90
                while (second := _holder(app)) in (0, first) or ring(app.paths.data, {"ask": "start"}, timeout=0.5) != {"said": "open"}:
                    assert time.monotonic() < until, log.read_text(encoding="utf-8", errors="replace") if log.exists() else "nobody has started it"
                    await asyncio.sleep(0.5)
                [line] = [line for pid, _parent, line in running() if pid == second]
                assert "--background" in line and "--fake" in line and app.paths.root.name in line
                assert "did not" not in log.read_text(encoding="utf-8", errors="replace")
                assert "bridge --fake --offscreen --start" in log.read_text(encoding="utf-8", errors="replace")
            finally:
                if second not in (0, first):
                    ring(app.paths.data, {"ask": "quit", "agreed": 99}, timeout=_PATIENCE)
                    assert await asyncio.to_thread(gone, second, within=20)

    run(scenario())
