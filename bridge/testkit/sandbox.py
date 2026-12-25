"""Launch the real Bridge window in a sandbox, drive it, always clean up (ON-025).

``async with Sandbox.launch() as app:`` makes a scratch root (``data``,
``work``, ``claude-empty``), starts ``python -m bridge.app`` inside a
kill-on-close job with a debugging port only it can see (off-screen: on a
hidden desktop of its own, so its window can never take the operator's
foreground or show on their taskbar), attaches over the
Chrome DevTools Protocol, reloads the page under observation and waits for
``window.__bridge.boot``. Cleanup is owned from the first resource and runs
on every exit path: a failed launch, a failure in the block, a failed
``restart()`` and cancellation. A failure keeps the scratch root and leaves
artefacts there (screenshot, page text, errors, wire frames, Bridge's log).

Actions act as a user does (real mouse and key events over CDP) and check
what a user would see; turns are seen in Bridge's own wire records. Unless
``allow_desktop``, the page's native dialogs and desktop bridges are
replaced by recording stubs on every document, so a ``confirm()`` can never
freeze the driver.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import contextlib
import ctypes
import itertools
import json
import os
import shutil
import socket
import stat
import struct
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

import aiohttp

from bridge.testkit import _page
from bridge.testkit.cdp import CdpConnection, CdpDisconnected, CdpError
from bridge.testkit.winjob import Desktop, JobProcess
from bridge.testkit.wire import WireLog

__all__ = [
    "BootError",
    "Sandbox",
    "SandboxError",
    "ScratchPaths",
    "assert_not_real_data",
    "build_env",
    "make_scratch",
]

T = TypeVar("T")

_DEBUG_SWITCH = "--remote-debugging-port=0"
_GRACE = 15.0  # seconds Bridge gets to close after WM_CLOSE
_REAP = 5.0  # seconds for the job to empty, and for the root to delete
_ARTEFACT_DEADLINE = 5.0  # total time for failure artefacts
_POLL = 0.05
_FRAMES_TAIL = 200
_PORT_FILE = ("webview", "EBWebView", "DevToolsActivePort")
# Events whose content is kept elsewhere (wire frames by WireLog and the
# frames tail, problems by errors()) stay out of CDP's bounded buffer, so
# the buffer cannot fill up during a long run without losing anything.
_BUFFER_SKIP = (
    "Network.webSocketFrameReceived",
    "Network.webSocketFrameSent",
    "Runtime.exceptionThrown",
    "Runtime.consoleAPICalled",
    "Log.entryAdded",
)
_NEVER = 1 << 62  # a seq floor no record reaches

# Readiness is checked against a fresh document: the page that existed
# before the reload carries this marker, the reloaded one does not.
_STALE_MARK = "window.__bridgeTestStale = true"
# WebView2 lists the page target with Bridge's URL while the committed
# document can still be about:blank; reloading that cancels Bridge's own
# navigation (seen live), so the reload waits for Bridge's page first.
_ON_BRIDGE_PAGE = 'location.origin.startsWith("http://127.0.0.1:")'
_BOOT_PROBE = """(() => {
  if (!location.origin.startsWith("http://127.0.0.1:")) return null;
  if (window.__bridgeTestStale || document.readyState !== "complete") return null;
  const b = window.__bridge && window.__bridge.boot;
  if (!b) return null;
  return { ok: b.ok === true, error: b.error === undefined ? null : String(b.error) };
})()"""


class SandboxError(RuntimeError):
    """The sandbox could not be set up, driven or cleaned up."""


class BootError(SandboxError):
    """Bridge did not become ready; the message names the stage reached."""


# --- scratch folders and environment ------------------------------------


def build_env(parent: Mapping[str, str], *, claude_empty: Path | None) -> dict[str, str]:
    """The child's environment: the parent's, minus anything that could point
    Bridge or WebView2 elsewhere, plus the debugging switch."""
    env = {
        k: v
        for k, v in parent.items()
        if not k.upper().startswith("WEBVIEW2_") and k.upper() != "BRIDGE_DATA_DIR"
    }
    env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = _DEBUG_SWITCH
    if claude_empty is not None:
        for key in [k for k in env if k.upper() == "BRIDGE_CLAUDE_CONFIG_DIR"]:
            del env[key]
        env["BRIDGE_CLAUDE_CONFIG_DIR"] = str(claude_empty)
    return env


@dataclass(frozen=True)
class ScratchPaths:
    root: Path
    data: Path
    work: Path
    claude_empty: Path


def _key(path: Path) -> Path:
    return Path(os.path.normcase(os.path.abspath(path)))


def _is_within(path: Path, root: Path) -> bool:
    p, r = _key(path), _key(root)
    return p == r or p.is_relative_to(r)


def check_folder(folder: Path, root: Path, *, allow_outside: bool = False) -> tuple[Path, bool]:
    """The folder as a path (a relative one is taken inside ``root``) and
    whether it lies inside ``root``; ``SandboxError`` if it is outside and
    not ``allow_outside``. Used for pinned folders and for ``send(folder=)``."""
    target = Path(folder)
    if not target.is_absolute():
        target = root / target
    target = Path(os.path.normpath(target))
    inside = _is_within(target.resolve(), root.resolve())
    if not inside and not allow_outside:
        raise SandboxError(
            f"folder {folder} is outside the sandbox root {root}; "
            "pass allow_outside=True to use it anyway"
        )
    return target, inside


def make_scratch(
    folders: Sequence[Path] = (),
    *,
    allow_outside: bool = False,
    base: Path | None = None,
) -> ScratchPaths:
    """Create ``bridge-sandbox-*`` under ``base`` (default: system temp).

    A relative folder is taken inside the root and created; an absolute one
    must lie inside the root unless ``allow_outside``. ``data\\settings.json``
    pins ``work`` and then each folder.
    """
    base_dir = Path(base) if base is not None else Path(tempfile.gettempdir())
    base_dir.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="bridge-sandbox-", dir=base_dir))
    try:
        paths = ScratchPaths(
            root=root,
            data=root / "data",
            work=root / "work",
            claude_empty=root / "claude-empty",
        )
        extra = [check_folder(f, root, allow_outside=allow_outside) for f in folders]
        for d in (paths.data, paths.work, paths.claude_empty):
            d.mkdir()
        for target, inside in extra:
            if inside:
                target.mkdir(parents=True, exist_ok=True)
        saved = [{"path": str(p), "collapsed": False} for p in (paths.work, *(t for t, _ in extra))]
        (paths.data / "settings.json").write_text(
            json.dumps({"saved_folders": saved}, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return paths


def _default_data_dir() -> Path:
    # bridge.paths.data_dir() as it reads with no BRIDGE_DATA_DIR override
    # (kept in step by tests/test_testkit_sandbox.py).
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / "Bridge"
    return Path.home() / "AppData" / "Local" / "Bridge"


def assert_not_real_data(data: Path) -> None:
    """Refuse the operator's real Bridge data folder (or anything inside it)."""
    if _is_within(Path(data).resolve(), _default_data_dir().resolve()):
        raise SandboxError(f"refusing to use Bridge's real data folder: {data}")


# --- who listens on the debugging port ----------------------------------

_AF_INET = 2
_TCP_TABLE_OWNER_PID_LISTENER = 3
_ERROR_INSUFFICIENT_BUFFER = 122


class _TcpRowOwnerPid(ctypes.Structure):
    _fields_ = [
        ("dwState", wintypes.DWORD),
        ("dwLocalAddr", wintypes.DWORD),
        ("dwLocalPort", wintypes.DWORD),
        ("dwRemoteAddr", wintypes.DWORD),
        ("dwRemotePort", wintypes.DWORD),
        ("dwOwningPid", wintypes.DWORD),
    ]


def _listeners(port: int) -> list[tuple[str, int]]:
    """IPv4 listeners on ``port`` as (address, owning pid)."""
    fn = ctypes.WinDLL("iphlpapi").GetExtendedTcpTable
    fn.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
        wintypes.ULONG,
        ctypes.c_int,
        wintypes.ULONG,
    )
    fn.restype = wintypes.DWORD
    size = wintypes.DWORD(0)
    buf = None
    for _ in range(8):
        buf = ctypes.create_string_buffer(max(size.value, 4))
        rc = fn(buf, ctypes.byref(size), False, _AF_INET, _TCP_TABLE_OWNER_PID_LISTENER, 0)
        if rc == 0:
            break
        if rc != _ERROR_INSUFFICIENT_BUFFER:
            raise SandboxError(f"GetExtendedTcpTable failed with {rc}")
    else:
        raise SandboxError("GetExtendedTcpTable kept growing")
    count = wintypes.DWORD.from_buffer(buf).value
    rows = (_TcpRowOwnerPid * count).from_buffer(buf, ctypes.sizeof(wintypes.DWORD))
    found = []
    for row in rows:
        if socket.ntohs(row.dwLocalPort & 0xFFFF) == port:
            addr = socket.inet_ntoa(struct.pack("<I", row.dwLocalAddr))
            found.append((addr, int(row.dwOwningPid)))
    return found


def _read_port(port_file: Path) -> int | None:
    try:
        first = port_file.read_text(encoding="ascii").split()
        return int(first[0]) if first else None
    except (OSError, ValueError):
        return None


def _newest_log(data: Path) -> Path | None:
    try:
        logs = list((data / "logs").glob("bridge_*.log"))
    except OSError:
        return None
    return max(logs, key=lambda p: p.stat().st_mtime_ns, default=None)


def _writable(remove: Callable[[str], Any], path: str, exc: BaseException) -> None:
    if not isinstance(exc, PermissionError):
        raise exc
    os.chmod(path, stat.S_IWRITE)  # git writes its objects read-only
    remove(path)


async def _remove_tree(root: Path) -> None:
    # WebView2 can hold profile files for a moment after it exits.
    deadline = time.monotonic() + _REAP
    while True:
        try:
            shutil.rmtree(root, onexc=_writable)
            return
        except FileNotFoundError:
            return
        except OSError as exc:
            if time.monotonic() >= deadline:
                raise SandboxError(f"could not delete the scratch root {root}: {exc}") from exc
            await asyncio.sleep(0.1)


async def _finish(work: Awaitable[T]) -> T:
    """Run cleanup to its end even if the caller is cancelled meanwhile.

    The work runs as its own task, so a cancel aimed at the caller cannot
    land inside it; the cancel is re-raised once the work is done.
    """
    task = asyncio.ensure_future(work)
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.done():
                raise
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result


def _left(deadline: float) -> float:
    """Time left for one CDP call before ``deadline`` (never less than a beat)."""
    return max(0.5, deadline - time.monotonic())


def _remote_text(obj: dict) -> str:
    if "value" in obj:
        value = obj["value"]
        return value if isinstance(value, str) else json.dumps(value)
    return str(obj.get("description") or obj.get("type") or "")


def _where(entry: dict, url: Any, line: Any) -> dict:
    if url:
        entry["url"] = url
    if isinstance(line, int):
        entry["line"] = line
    return entry


# --- the sandbox --------------------------------------------------------


def check_expected_harness(expected: str | None, pane: object) -> None:
    """Refuse to submit a turn from a draft that is not on the expected harness."""
    if not expected:
        return
    actual = pane.get("harness") if isinstance(pane, dict) else None
    if actual != expected:
        raise SandboxError(
            f"the draft is on harness {actual!r}, not {expected!r}; nothing was sent"
        )


class Sandbox:
    """One sandboxed Bridge window. Make it with ``Sandbox.launch``."""

    def __init__(
        self,
        paths: ScratchPaths,
        *,
        fake: bool = True,
        offscreen: bool = True,
        keep: bool = False,
        allow_desktop: bool = False,
        allow_outside: bool = False,
        init_script: str | None = None,
        startup_timeout: float = 30.0,
    ) -> None:
        self.paths = paths
        self.wire = WireLog()
        self.cdp: CdpConnection | None = None
        self._fake = fake
        # Set by a caller that needs a real turn to run on one harness only.
        self.expect_harness: str | None = None
        self._offscreen = offscreen
        self._keep = keep
        self._allow_desktop = allow_desktop
        self._allow_outside = allow_outside
        self._init_script = init_script
        self._startup_timeout = startup_timeout
        self._job: JobProcess | None = None
        self._desktop: Desktop | None = None
        self._http: aiohttp.ClientSession | None = None
        self._stage = "scratch"
        self._errors: list[dict] = []
        self._collecting = False
        self._overflow = False
        self._frames: collections.deque[dict] = collections.deque(maxlen=_FRAMES_TAIL)
        self._other_sockets: set[str] = set()
        self._failed = False
        self._closed = False
        self._artefacts: dict[str, Path] | None = None
        self._raised: BaseException | None = None  # a start failure already explained
        self._desktop_returns = _page.default_returns(str(paths.work))
        self._stub_script_id: str | None = None
        self._send_locks: dict[str, asyncio.Lock] = {}
        self._draft_lock = asyncio.Lock()
        self._marks = itertools.count(1)

    @classmethod
    @contextlib.asynccontextmanager
    async def launch(
        cls,
        *,
        fake: bool = True,
        offscreen: bool = True,
        folders: Sequence[Path] = (),
        keep: bool = False,
        allow_desktop: bool = False,
        allow_outside: bool = False,
        init_script: str | None = None,
        startup_timeout: float = 30.0,
    ) -> AsyncIterator[Sandbox]:
        paths = make_scratch(folders, allow_outside=allow_outside)
        app = cls(
            paths,
            fake=fake,
            offscreen=offscreen,
            keep=keep,
            allow_desktop=allow_desktop,
            allow_outside=allow_outside,
            init_script=init_script,
            startup_timeout=startup_timeout,
        )
        try:
            assert_not_real_data(paths.data)
            await app._start()
        except BaseException as exc:
            failure = await app._fail_start(exc, "launch")
            if failure is exc:
                raise
            raise failure from exc
        try:
            yield app
        except BaseException as exc:
            await app._fail_block(exc)
            raise
        await app.close()

    # -- reads ------------------------------------------------------------

    def pids(self) -> list[int]:
        """Pids of every live process in the current job (empty when closed)."""
        return self._job.pids() if self._job is not None else []

    def errors(self) -> list[dict]:
        """Page exceptions, console errors and Log errors from the boot onward."""
        found = [dict(e) for e in self._errors]
        if self._overflow or (self.cdp is not None and self.cdp.overflowed):
            found.append({"source": "driver", "text": "CDP event buffer overflowed"})
        return found

    async def eval(self, js: str, *, timeout: float = 10.0) -> Any:
        return await self._eval_raw(js, timeout=timeout)

    async def screenshot(self, path: Path) -> Path:
        cdp = self._require_cdp()
        shot = await cdp.call("Page.captureScreenshot", {"format": "png"}, timeout=10.0)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(shot["data"]))
        return path

    async def text(self, selector: str | None = None, *, timeout: float = 10.0) -> str:
        """The page's visible text, or one element's (``SandboxError`` if none)."""
        found = await self._eval_raw(_page.query_text(selector), timeout=timeout)
        if selector is None:
            return str(found or "")
        if not isinstance(found, dict) or not found.get("found"):
            raise SandboxError(f"no element matches: {selector}")
        return str(found.get("text") or "")

    async def exists(self, selector: str, *, timeout: float = 10.0) -> bool:
        return bool(await self._eval_raw(_page.query_exists(selector), timeout=timeout))

    async def box(self, selector: str, *, timeout: float = 10.0) -> dict | None:
        """``{x, y, width, height}`` in CSS pixels of the viewport, or None."""
        return await self._eval_raw(_page.query_box(selector), timeout=timeout)

    async def desktop_calls(self, *, timeout: float = 10.0) -> list[dict]:
        """``{name, args}`` of every stubbed call made by the current document."""
        return list(await self._eval_raw(_page.DESKTOP_CALLS, timeout=timeout) or [])

    async def records(self, session_id: str) -> list[dict]:
        """Every wire record of the session seen so far, in ``seq`` order."""
        return self.wire.records(session_id)

    # -- actions ----------------------------------------------------------

    async def click(self, selector: str, *, timeout: float = 10.0) -> None:
        """Click the first match like a user: it must be visible and on top.

        Waits up to ``timeout`` for the element to exist, have a size and be
        the hit target at its centre once scrolled into view; then raises
        ``SandboxError("covered or hidden: ...")`` (or "no element matches").
        """
        await self._click(selector, selector, timeout)

    async def click_text(
        self, text: str, *, within: str | None = None, timeout: float = 10.0
    ) -> None:
        """Click the smallest visible element whose trimmed text is ``text``
        (buttons, links and labels first), under ``within`` if given."""
        label = f"text={text!r}" + (f" within {within}" if within else "")
        mark = str(next(self._marks))
        deadline = time.monotonic() + timeout
        try:
            while True:
                found = await self._eval_raw(
                    _page.mark_text(text, within, mark), timeout=_left(deadline)
                )
                if isinstance(found, dict) and found.get("state") == "ok":
                    break
                if time.monotonic() >= deadline:
                    raise SandboxError(f"no visible element matches {label} (waited {timeout:g} s)")
                await asyncio.sleep(_POLL)
            await self._click(
                _page.marked(mark), label, max(0.0, deadline - time.monotonic())
            )
        finally:
            with contextlib.suppress(Exception):
                await self._eval_raw(_page.unmark(mark), timeout=2.0)

    async def fill(self, selector: str, text: str, *, timeout: float = 10.0) -> None:
        """Click a field, select what it holds and type ``text`` over it."""
        deadline = time.monotonic() + timeout
        await self._click(selector, selector, timeout)
        state = await self._eval_raw(_page.prepare_fill(selector), timeout=_left(deadline))
        if state != "ok":
            raise SandboxError(f"cannot fill {selector}: {state}")
        if text:
            await self._input("Input.insertText", {"text": text}, deadline, selector)
        else:
            await self.press("Backspace", timeout=_left(deadline))
        value = await self._eval_raw(_page.field_value(selector), timeout=_left(deadline))
        if value != text:
            raise SandboxError(f"fill {selector}: the field reads {value!r}, not {text!r}")

    async def type(self, text: str, *, timeout: float = 10.0) -> None:
        """Type ``text`` into whatever has focus."""
        deadline = time.monotonic() + timeout
        await self._input("Input.insertText", {"text": text}, deadline, "the focused element")

    async def press(
        self, key: str, *, modifiers: Sequence[str] = (), timeout: float = 10.0
    ) -> None:
        """Press and release one key (``Enter``, ``Escape``, ``Tab``, arrows,
        ``Backspace``, a single character ...) with Alt/Control/Meta/Shift."""
        try:
            down, up = _page.key_events(key, _page.modifier_mask(modifiers))
        except ValueError as exc:
            raise SandboxError(str(exc)) from None
        deadline = time.monotonic() + timeout
        await self._input("Input.dispatchKeyEvent", down, deadline, f"key {key}")
        await self._input("Input.dispatchKeyEvent", up, deadline, f"key {key}")

    async def wait_until(self, js: str, *, timeout: float = 10.0) -> Any:
        """Poll ``js`` until it is truthy and return its value."""
        deadline = time.monotonic() + timeout
        last: BaseException | None = None
        while True:
            try:
                value = await self._eval_raw(js, timeout=_left(deadline))
                if value:
                    return value
                last = None
            except CdpDisconnected:
                raise
            except (CdpError, SandboxError, TimeoutError) as exc:
                last = exc  # e.g. the document is being replaced
            if time.monotonic() >= deadline:
                why = f" (last error: {last})" if last is not None else ""
                raise SandboxError(f"timed out after {timeout:g} s waiting until: {js}{why}")
            await asyncio.sleep(_POLL)

    async def wait_text(self, text: str, *, timeout: float = 10.0) -> None:
        """Wait until the page's visible text contains ``text``."""
        await self.wait_until(
            f"!!document.body && document.body.innerText.includes({_page.js_str(text)})",
            timeout=timeout,
        )

    # -- turns ------------------------------------------------------------

    async def send(
        self, text: str, *, folder: Path | None = None, timeout: float = 10.0
    ) -> tuple[str, str]:
        """Type ``text`` and submit it like a user; return ``(session_id, turn_id)``.

        With ``folder``: a new draft in that folder starts a session. Without:
        the focused pane's session gets the message. Returns once Bridge
        records the ``user_message`` (a message queued behind a working turn
        returns when it is dispatched). One unmatched send per session at a
        time; ``timeout`` applies to the typing and to the wait, each.
        ``text`` is sent as the composer sends it, trimmed; text that is empty
        once trimmed is refused.
        """
        text = text.strip()
        if not text:
            raise SandboxError("nothing to send: the text is empty once trimmed")
        if folder is not None:
            # Never start a session in a real working tree by accident.
            target, _ = check_folder(folder, self.paths.root, allow_outside=self._allow_outside)
            async with self._draft_lock:
                return await self._send_new(text, target, timeout)
        async with self._draft_lock:
            pane = await self._eval_raw(_page.FOCUSED_PANE)
        sid = pane.get("session") if isinstance(pane, dict) else None
        if not sid:
            raise SandboxError("the focused pane has no session; pass folder= to start one")
        async with self._send_locks.setdefault(sid, asyncio.Lock()):
            since = self.wire.snapshot()
            await self._submit(f"{_page.session_pane(sid)} .composer-textarea", text, timeout)
            return await self.wire.wait_user_message(
                text, since, session_id=sid, timeout=timeout
            )

    async def wait_turn_done(self, turn_id: str, *, timeout: float = 10.0) -> str:
        """The turn's ``ended`` value: ``normal``, ``interrupted`` or ``failed``."""
        return await self.wire.wait_turn_done(turn_id, timeout=timeout)

    async def wait_request(self, turn_id: str, *, timeout: float = 10.0) -> dict:
        """The data of the turn's ``request_opened`` record."""
        return await self.wire.wait_request(turn_id, timeout=timeout)

    async def stub_desktop(self, returns: Mapping[str, Any]) -> None:
        """Script what stubbed calls return, now and on every later document."""
        if self._allow_desktop:
            raise SandboxError("the desktop stubs are off (allow_desktop=True)")
        unknown = sorted(set(returns) - _page.STUB_NAMES)
        if unknown:
            raise SandboxError(
                f"no desktop stub named {unknown}; known: {sorted(_page.STUB_NAMES)}"
            )
        try:
            json.dumps(dict(returns))
        except (TypeError, ValueError) as exc:
            raise SandboxError(f"stub return values must be JSON: {exc}") from None
        self._desktop_returns.update(returns)
        if self.cdp is not None:
            await self._register_desktop_stubs(self.cdp)
            await self._eval_raw(_page.stub_script(self._desktop_returns))

    # -- lifecycle --------------------------------------------------------

    async def restart(self) -> None:
        """Close Bridge, keep the scratch root, start again on the same data."""
        if self._closed:
            raise SandboxError("the sandbox is closed")
        try:
            await _finish(self._stop_process(_GRACE))
            self.paths.data.joinpath(*_PORT_FILE).unlink(missing_ok=True)
            await self._start()
        except BaseException as exc:
            failure = await self._fail_start(exc, "restart")
            if failure is exc:
                raise
            raise failure from exc

    async def close(self) -> None:
        """Close Bridge and its whole tree; delete the root unless kept or failed."""
        await _finish(self._close())

    # -- start-up ---------------------------------------------------------

    async def _start(self) -> None:
        self._collecting = False
        self._stage = "spawn"
        argv = [sys.executable, "-m", "bridge.app", "--data-dir", str(self.paths.data)]
        if self._fake:
            argv.append("--fake")
        if self._offscreen:
            argv.append("--offscreen")
        env = build_env(
            os.environ, claude_empty=self.paths.claude_empty if self._fake else None
        )
        if self._offscreen and self._desktop is None:
            # Off-screen coordinates alone do not stop pywebview's window
            # taking the foreground when Windows allows it (operator idle);
            # a desktop nobody looks at does. A restart reuses it.
            self._stage = "desktop"
            self._desktop = Desktop.create()
            self._stage = "spawn"
        # Synchronous on purpose: a spawn in a thread could finish after a
        # cancel and leave a job nobody owns.
        self._job = JobProcess.spawn(
            argv,
            env=env,
            cwd=self.paths.root,
            desktop=self._desktop.path if self._desktop is not None else None,
        )
        if self._http is None:
            self._http = aiohttp.ClientSession()
        deadline = asyncio.timeout(self._startup_timeout)
        try:
            async with deadline:
                await self._ready()
        except TimeoutError:
            if deadline.expired():
                raise BootError(
                    f"readiness timed out after {self._startup_timeout:g} s "
                    f"waiting for: {self._stage}"
                ) from None
            raise

    async def _ready(self) -> None:
        job = self._job
        assert job is not None

        self._stage = "port file"
        port_file = self.paths.data.joinpath(*_PORT_FILE)
        while (port := _read_port(port_file)) is None:
            self._check_alive()
            await asyncio.sleep(_POLL)

        # The port file sits in this sandbox's profile; the listener must
        # belong to this job and bind loopback only.
        self._stage = "listener check"
        while not (rows := _listeners(port)):
            self._check_alive()
            await asyncio.sleep(_POLL)
        ours = set(job.pids())
        strangers = [(a, p) for a, p in rows if a != "127.0.0.1" or p not in ours]
        if strangers:
            raise BootError(
                f"debugging port {port} is not this sandbox's alone on 127.0.0.1: "
                f"{strangers} (job pids {sorted(ours)})"
            )

        self._stage = "target"
        while (target := await self._page_target(port)) is None:
            self._check_alive()
            await asyncio.sleep(_POLL)

        self._stage = "attach"
        cdp = await CdpConnection.connect(
            target["webSocketDebuggerUrl"], http=self._http, buffer_skip=_BUFFER_SKIP
        )
        self.cdp = cdp
        self._subscribe(cdp)
        for domain in ("Network", "Runtime", "Log", "Page"):
            await cdp.call(f"{domain}.enable")

        self._stage = "reload"
        self._stub_script_id = None  # a new connection: nothing registered yet
        await self._register_desktop_stubs(cdp)
        if self._init_script:
            await cdp.call(
                "Page.addScriptToEvaluateOnNewDocument", {"source": self._init_script}
            )
        while not await self._probe(_ON_BRIDGE_PAGE):
            self._check_alive()
            await asyncio.sleep(_POLL)
        await self._eval_raw(_STALE_MARK)
        self._collecting = True
        await cdp.call("Page.reload", {"ignoreCache": True})

        self._stage = "boot"
        while (boot := await self._probe(_BOOT_PROBE)) is None:
            self._check_alive()
            await asyncio.sleep(_POLL)
        if not boot.get("ok"):
            raise BootError(f"Bridge boot failed: {boot.get('error')}")

        await self._install_desktop_stubs()

    async def _register_desktop_stubs(self, cdp: CdpConnection) -> None:
        """(Re)register the stubs for every new document, including a reload
        the driver did not make."""
        if self._allow_desktop:
            return
        if self._stub_script_id is not None:
            with contextlib.suppress(CdpError):
                await cdp.call(
                    "Page.removeScriptToEvaluateOnNewDocument",
                    {"identifier": self._stub_script_id},
                )
            self._stub_script_id = None
        added = await cdp.call(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": _page.stub_script(self._desktop_returns)},
        )
        self._stub_script_id = added.get("identifier")

    async def _install_desktop_stubs(self) -> None:
        """The one place page stubs go in after every boot: run the stub
        script on the booted document (idempotent) and wait until
        pywebview's API members are the stubs."""
        if self._allow_desktop:
            return
        self._stage = "desktop stubs"
        await self._eval_raw(_page.stub_script(self._desktop_returns))
        while not await self._probe(_page.STUBS_PATCHED):
            self._check_alive()
            await asyncio.sleep(_POLL)

    def _check_alive(self) -> None:
        job = self._job
        if job is not None and not job.alive():
            code = job.wait_exit(0)
            raise BootError(
                f"Bridge exited (code {code}) while waiting for: {self._stage}"
                f"{self._log_tail()}"
            )

    def _log_tail(self, lines: int = 15) -> str:
        log = _newest_log(self.paths.data)
        if log is None:
            return ""
        try:
            tail = log.read_text(encoding="utf-8", errors="replace").splitlines()[-lines:]
        except OSError:
            return ""
        return f"\n--- {log} (last {len(tail)} lines) ---\n" + "\n".join(tail)

    async def _page_target(self, port: int) -> dict | None:
        assert self._http is not None
        try:
            async with self._http.get(
                f"http://127.0.0.1:{port}/json", timeout=aiohttp.ClientTimeout(total=2.0)
            ) as resp:
                targets = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None
        for t in targets if isinstance(targets, list) else ():
            url = str(t.get("url", ""))
            if (
                t.get("type") == "page"
                and url.startswith("http://127.0.0.1:")
                and "/?token=" in url
                and t.get("webSocketDebuggerUrl")
            ):
                return t
        return None

    async def _probe(self, js: str) -> Any:
        """Evaluate during start-up; None while a document is being replaced."""
        try:
            return await self._eval_raw(js, timeout=5.0)
        except CdpDisconnected:
            raise
        except (CdpError, SandboxError):
            return None  # the context is being replaced by the reload

    # -- action plumbing --------------------------------------------------

    async def _click(self, selector: str, label: str, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while True:
            aimed = await self._eval_raw(_page.aim(selector), timeout=_left(deadline))
            state = aimed.get("state") if isinstance(aimed, dict) else None
            if state == "ok":
                break
            # A re-render or transition can hide or cover the element for a
            # moment, so every state is retried until the deadline.
            if time.monotonic() >= deadline:
                if state in ("hidden", "covered"):
                    raise SandboxError(f"covered or hidden: {label} (waited {timeout:g} s)")
                raise SandboxError(f"no element matches: {label} (waited {timeout:g} s)")
            await asyncio.sleep(_POLL)
        for kind in ("mousePressed", "mouseReleased"):
            params = {
                "type": kind,
                "x": aimed["x"],
                "y": aimed["y"],
                "button": "left",
                "buttons": 1 if kind == "mousePressed" else 0,
                "clickCount": 1,
            }
            await self._input("Input.dispatchMouseEvent", params, deadline, label)

    async def _input(self, method: str, params: dict, deadline: float, what: str) -> None:
        cdp = self._require_cdp()
        try:
            await cdp.call(method, params, timeout=_left(deadline))
        except TimeoutError:
            raise SandboxError(
                f"the page did not take {method} on {what} in time "
                "(a native dialog or a frozen page?)"
            ) from None

    async def _submit(self, selector: str, text: str, timeout: float) -> None:
        """Type ``text`` into an enabled composer and press Enter, as a user does."""
        deadline = time.monotonic() + timeout
        await self.wait_until(_page.composer_ready(selector), timeout=timeout)
        await self.fill(selector, text, timeout=_left(deadline))
        await self.press("Enter", timeout=_left(deadline))

    async def _send_new(self, text: str, folder: Path, timeout: float) -> tuple[str, str]:
        # Only a session that did not exist before can match.
        known = set(await self._eval_raw(_page.KNOWN_SESSIONS) or [])
        since = self.wire.snapshot()
        since.update({s: _NEVER for s in known | set(since)})

        pane = await self._eval_raw(_page.FOCUSED_PANE)
        if not isinstance(pane, dict) or pane.get("session"):
            await self.click("#btn-new-session", timeout=timeout)
            pane = await self.wait_until(
                f"(() => {{ const p = {_page.FOCUSED_PANE}; return p && !p.session ? p : null; }})()",
                timeout=timeout,
            )
        index = int(pane["index"])
        base = _page.pane(index)
        await self.wait_until(_page.query_exists(base + '[data-state="draft"]'), timeout=timeout)

        want = str(folder)
        folder_input = f"{base} .draft-folder-input"
        if await self.exists(folder_input):
            await self.fill(folder_input, want, timeout=timeout)
            await self.press("Enter", timeout=timeout)
        elif os.path.normcase(pane.get("folder") or "") != os.path.normcase(want):
            await self._browse_folder(base, want, timeout)
        else:
            want = pane.get("folder") or want
        draft_folder = (
            "(() => { const s = window.__bridge.store; "
            f"const p = s.panes[{index}]; return !!p && !p.session && !!p.draft "
            f"&& p.draft.folder === {_page.js_str(want)}; }})()"
        )
        await self.wait_until(draft_folder, timeout=timeout)

        pane = await self._eval_raw(_page.FOCUSED_PANE)
        if self._fake and pane.get("harness") not in ("", "fake"):
            await self._eval_raw(_page.choose_harness(index, "fake"))
            await self.wait_until(
                f"window.__bridge.store.panes[{index}].draft.harness === 'fake'", timeout=timeout
            )

        if self.expect_harness and not self._fake:
            if pane.get("harness") != self.expect_harness:
                await self._eval_raw(_page.choose_harness(index, self.expect_harness))
                await self.wait_until(
                    f"window.__bridge.store.panes[{index}].draft.harness === "
                    f"{_page.js_str(self.expect_harness)}",
                    timeout=timeout,
                )
            # Proof, right before submit, that this draft is on that harness.
            pane = await self._eval_raw(_page.FOCUSED_PANE)
            check_expected_harness(self.expect_harness, pane)

        await self._submit(f"{base} .composer-textarea", text, timeout)
        return await self.wire.wait_user_message(text, since, timeout=timeout)

    async def _browse_folder(self, base: str, folder: str, timeout: float) -> None:
        """The draft already has another folder and no path field: pick
        ``folder`` through its Browse button, the stubbed dialog answering
        it once (the call shows in ``desktop_calls()``)."""
        if self._allow_desktop:
            raise SandboxError(
                f"the draft already has another folder; with allow_desktop=True the "
                f"driver cannot pick {folder} without a native dialog"
            )
        await self._eval_raw(_page.set_return("pick_folder", folder))
        try:
            await self.click(f"{base} .draft-identity .pane-win-btn", timeout=timeout)
        finally:
            await self._eval_raw(
                _page.set_return("pick_folder", self._desktop_returns.get("pick_folder"))
            )

    # -- CDP plumbing -----------------------------------------------------

    def _require_cdp(self) -> CdpConnection:
        if self.cdp is None:
            raise SandboxError("not attached to the Bridge window")
        return self.cdp

    async def _eval_raw(self, js: str, *, timeout: float = 10.0) -> Any:
        cdp = self._require_cdp()
        reply = await cdp.call(
            "Runtime.evaluate",
            {"expression": js, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
        )
        if "exceptionDetails" in reply:
            details = reply["exceptionDetails"]
            text = (details.get("exception") or {}).get("description") or details.get("text")
            raise SandboxError(f"page script failed: {text}")
        return (reply.get("result") or {}).get("value")

    def _subscribe(self, cdp: CdpConnection) -> None:
        cdp.on("Network.webSocketCreated", self._on_socket)
        cdp.on("Network.webSocketFrameReceived", self._on_frame)
        cdp.on("Runtime.exceptionThrown", self._on_exception)
        cdp.on("Runtime.consoleAPICalled", self._on_console)
        cdp.on("Log.entryAdded", self._on_log)

    def _on_socket(self, params: dict) -> None:
        url = str(params.get("url", ""))
        if not (url.startswith("ws://127.0.0.1:") and "/ws?token=" in url):
            self._other_sockets.add(str(params.get("requestId")))

    def _on_frame(self, params: dict) -> None:
        if str(params.get("requestId")) in self._other_sockets:
            return
        payload = (params.get("response") or {}).get("payloadData")
        if not isinstance(payload, str):
            return
        try:
            frame = json.loads(payload)
        except ValueError:
            return
        if not isinstance(frame, dict):
            return
        self._frames.append(frame)
        self.wire.feed(frame)

    def _on_exception(self, params: dict) -> None:
        if not self._collecting:
            return
        details = params.get("exceptionDetails") or {}
        entry = {"source": "exception", "text": str(details.get("text", ""))}
        description = (details.get("exception") or {}).get("description")
        if description:
            entry["description"] = str(description)
        self._errors.append(_where(entry, details.get("url"), details.get("lineNumber")))

    def _on_console(self, params: dict) -> None:
        if not self._collecting or params.get("type") != "error":
            return
        text = " ".join(_remote_text(a) for a in params.get("args") or [])
        frames = (params.get("stackTrace") or {}).get("callFrames") or [{}]
        entry = {"source": "console", "text": text}
        self._errors.append(_where(entry, frames[0].get("url"), frames[0].get("lineNumber")))

    def _on_log(self, params: dict) -> None:
        entry = params.get("entry") or {}
        if not self._collecting or entry.get("level") != "error":
            return
        found = {"source": f"log:{entry.get('source', '')}", "text": str(entry.get("text", ""))}
        self._errors.append(_where(found, entry.get("url"), entry.get("lineNumber")))

    # -- shutdown and failure ---------------------------------------------

    async def _stop_process(self, grace: float) -> None:
        cdp, self.cdp = self.cdp, None
        if cdp is not None:
            self._overflow = self._overflow or cdp.overflowed
            await cdp.close()
        job, self._job = self._job, None
        if job is None:
            return
        try:
            if job.alive():
                posted = job.post_close()
                deadline = time.monotonic() + (grace if posted else 0.0)
                while job.alive() and time.monotonic() < deadline:
                    await asyncio.sleep(_POLL)
            if job.pids():
                job.terminate()
            deadline = time.monotonic() + _REAP
            while (left := job.pids()) and time.monotonic() < deadline:
                await asyncio.sleep(_POLL)
            if left:
                raise SandboxError(f"processes of the sandbox's job still alive: {left}")
        finally:
            job.close()  # kill-on-close: the last word on the tree

    async def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            await self._stop_process(_GRACE)
        finally:
            # After the job is empty (or killed on close): the desktop goes
            # once no process runs on it.
            desktop, self._desktop = self._desktop, None
            if desktop is not None:
                desktop.close()
            http, self._http = self._http, None
            if http is not None:
                await http.close()
        if not (self._keep or self._failed):
            await _remove_tree(self.paths.root)

    async def _capture_artefacts(self) -> dict[str, Path]:
        """Best effort, within ``_ARTEFACT_DEADLINE`` in all."""
        out = self.paths.root / "artefacts"
        found: dict[str, Path] = {}

        async def gather() -> None:
            out.mkdir(parents=True, exist_ok=True)
            errors = out / "errors.json"
            errors.write_text(json.dumps(self.errors(), indent=2, ensure_ascii=False), encoding="utf-8")
            found["errors"] = errors
            frames = out / "frames.json"
            frames.write_text(
                json.dumps(list(self._frames), indent=2, ensure_ascii=False), encoding="utf-8"
            )
            found["frames"] = frames
            log = _newest_log(self.paths.data)
            if log is not None:
                found["log"] = log
            with contextlib.suppress(Exception):
                text = await self._eval_raw(
                    "document.body ? document.body.innerText : ''", timeout=2.0
                )
                page = out / "text.txt"
                page.write_text(str(text or ""), encoding="utf-8")
                found["text"] = page
            with contextlib.suppress(Exception):
                found["screen"] = await self.screenshot(out / "screen.png")

        with contextlib.suppress(TimeoutError, OSError):
            await asyncio.wait_for(gather(), _ARTEFACT_DEADLINE)
        return found

    async def _fail_cleanup(self) -> list[str]:
        problems: list[str] = []
        if self._artefacts is None:
            try:
                self._artefacts = await self._capture_artefacts()
            except Exception as exc:
                self._artefacts = {}
                problems.append(f"artefact capture failed: {exc!r}")
        try:
            await self._close()
        except Exception as exc:
            problems.append(f"cleanup failed: {exc}")
        return problems

    def _describe(self) -> str:
        parts = [f"scratch root kept: {self.paths.root}"]
        if self._artefacts:
            parts.append(
                "artefacts: " + ", ".join(f"{k}={v}" for k, v in self._artefacts.items())
            )
        return "; ".join(parts)

    async def _fail_start(self, exc: BaseException, what: str) -> BaseException:
        """Clean up after a failed launch or restart; return what to raise."""
        self._failed = True
        stage = self._stage
        problems = await _finish(self._fail_cleanup())
        if not isinstance(exc, Exception):  # cancellation and the like pass through
            exc.add_note(self._describe())
            for p in problems:
                exc.add_note(p)
            return exc
        reason = str(exc) or type(exc).__name__
        message = f"Bridge sandbox {what} failed at stage '{stage}': {reason}\n{self._describe()}"
        if problems:
            message += "\n" + "\n".join(problems)
        self._raised = BootError(message)
        return self._raised

    async def _fail_block(self, exc: BaseException) -> None:
        self._failed = True
        problems = await _finish(self._fail_cleanup())
        if exc is not self._raised:
            exc.add_note(self._describe())
        for p in problems:
            exc.add_note(p)
