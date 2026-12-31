"""The background Bridge: what runs without its window and owns the chats (Task 3).

The window is a child process of its own (`bridge.window`). The bell answers from the moment the
place is held: "wait" while the chats load or close, and once they are served what this Bridge can
answer. The token goes to the window on its first line on stdin, nowhere else.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import signal
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bridge import system
from bridge.about_tools import about
from bridge.adapter import Adapter
from bridge.adapters.agy import AgyAdapter
from bridge.adapters.claude_front import ClaudeFront
from bridge.adapters.codex import CodexAdapter, resolve_codex_argv
from bridge.adapters.fake import FakeAdapter
from bridge.adapters.opencode import OpencodeAdapter
from bridge.adapters.opencode_config import resolve_opencode_argv
from bridge.adapters.vibe import VibeAdapter, resolve_vibe_argv
from bridge.claude_limits import ClaudeLimitsTracker
from bridge.codex_tracker import CodexTracker
from bridge.codex_usage import CodexImporter
from bridge.doorbell import Doorbell
from bridge.ledger import Ledger
from bridge.one_bridge import Place
from bridge.opencode_limits import OpencodeLimits
from bridge.paths import data_dir as default_data_dir
from bridge.phone_door import PHONE_JSON, PhoneDoor, keys_from
from bridge.server import COUNTER, DESK, MAILBOX, READINESS, TRIAGE, Hooks, build_app, make_manager, say_closing, serve
from bridge.stderr_log import close_stderr_log, setup_stderr_log  # noqa: F401  (tests read them here too)
from bridge.updates import Updates, find_uv
from bridge.usage import Counter
from bridge.agy_limits import AgyLimits
from bridge.vibe_limits import VibeLimits
from bridge.window_host import WindowDied, WindowHost

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
PRICES = Path(__file__).with_name("prices.json")
# What decides where the harnesses keep their data. A sign-in over ssh may not have them, and then it would count something else.
_WHERE_THINGS_ARE = ("PATH", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "VIBE_HOME", "XDG_DATA_HOME", "BRIDGE_CLAUDE_CONFIG_DIR", "BRIDGE_CODEX_DIR", "BRIDGE_OPENCODE_DIR")
_KNOWN_ASKS = ("window", "start", "quit")
_ALIVE = ("starting", "working", "waiting", "idle")  # a chat whose tool runs


@dataclass(frozen=True)
class Wanted:
    data_path: Path
    fake: bool
    offscreen: bool
    window: bool
    until_closed: bool
    accessibility: bool | None
    phone_keys: Path | None = None  # another key file for a phone, with made-up tools only


def resolve_adapters(
    *,
    fake: bool,
    which: Callable[[str], str | None] = shutil.which,
    data_dir: Path | None = None,
    vibe_limits: VibeLimits | None = None,
) -> tuple[dict[str, Adapter], dict[str, str]]:
    """Build registered adapters and map any missing harnesses to their reason."""
    if fake:
        # It asks and it helps, so the window can be tried without a real harness.
        return {"fake": FakeAdapter(helper_kinds=frozenset({"folder", "web", "work"}), asks_helpers=True)}, {}

    adapters: dict[str, Adapter] = {}
    unavailable: dict[str, str] = {}

    claude_path = which("claude")
    if claude_path:
        adapters["claude"] = ClaudeFront(cli_path=claude_path)
    else:
        unavailable["claude"] = f"{about('claude').name} CLI ('claude') was not found on PATH."

    agy_path = which("agy")
    if agy_path:
        adapters["agy"] = AgyAdapter(argv=[agy_path, "acp"])
    else:
        unavailable["agy"] = f"{about('agy').name} CLI ('agy') was not found on PATH."

    # opencode is optional: absent means absent everywhere (never listed as unavailable).
    opencode_path = which("opencode")
    if opencode_path:
        adapters["opencode"] = OpencodeAdapter(
            resolve_opencode_argv(opencode_path), data_dir=data_dir
        )

    codex_path = which("codex")  # optional in the same way
    if codex_path:
        adapters["codex"] = CodexAdapter(resolve_codex_argv(codex_path))

    vibe_path = which("vibe-app-server")  # and so is Mistral Vibe
    if vibe_path:
        adapters["vibe"] = VibeAdapter(resolve_vibe_argv(vibe_path), data_dir or default_data_dir(), vibe_limits)

    return adapters, unavailable


def resolve_claude_limits(
    data_dir: Path,
    *,
    fake: bool,
    which: Callable[[str], str | None] = shutil.which,
) -> ClaudeLimitsTracker | None:
    """Show Claude's plan limits only where Claude Code is installed."""
    claude_path = None if fake else which("claude")
    return ClaudeLimitsTracker(claude_path, data_dir) if claude_path else None


def resolve_codex_tracker(
    ledger: Ledger,
    *,
    fake: bool,
    which: Callable[[str], str | None] = shutil.which,
) -> CodexTracker | None:
    """Track Codex usage, in Bridge or outside it, only where codex is installed."""
    codex_path = None if fake else which("codex")
    if not codex_path:
        return None
    return CodexTracker(CodexImporter(ledger), [codex_path, "app-server"])


def resolve_vibe_limits(
    data_dir: Path,
    *,
    fake: bool,
    which: Callable[[str], str | None] = shutil.which,
) -> VibeLimits | None:
    """Show the Mistral Vibe allowance only where it is installed."""
    vibe_path = None if fake else which("vibe-app-server")
    return VibeLimits(resolve_vibe_argv(vibe_path), data_dir) if vibe_path else None


def resolve_opencode_limits(
    *,
    fake: bool,
    which: Callable[[str], str | None] = shutil.which,
) -> OpencodeLimits | None:
    """Show the use of the OpenCode Go plan only where opencode is installed."""
    return OpencodeLimits() if not fake and which("opencode") else None


def _share_usage(data_path: Path) -> int:
    """What another computer runs here over ssh (bridge/share.py): it writes one line of JSON. No Bridge has to be open."""
    from bridge import share

    ledger = Ledger(data_path / "ledger.sqlite", PRICES)
    codex = resolve_codex_tracker(ledger, fake=False, which=shutil.which)
    programs = {"claude": "claude", "agy": "agy", "opencode": "opencode", "codex": "codex", "vibe": "vibe-app-server"}
    there = {name for name, program in programs.items() if shutil.which(program)}
    counter = Counter(ledger, data_path, harnesses=lambda: there, codex=codex, opencode=resolve_opencode_limits(fake=False, which=shutil.which))
    given = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read(share.MOST + 1)

    async def _answer() -> dict[str, Any]:
        if codex is not None:
            await codex.import_logs()  # Codex may have run since the last Bridge was open
        return await share.answer(counter, ledger, data_path, given)

    print(json.dumps(asyncio.run(_answer())), flush=True)
    return 0


def _leave_command(data_path: Path) -> None:
    """So that another computer finds what to run. Only for the usual data: a test's Bridge is nobody's."""
    uv = find_uv()
    if uv is None:
        return
    argv = [str(uv), "run", "--no-sync", "--quiet", "--project", str(REPO), "bridge", "--share-usage", "--data-dir", str(data_path)]
    try:
        system.leave_command(argv, {name: os.environ[name] for name in _WHERE_THINGS_ARE if os.environ.get(name)})
    except OSError as exc:
        print(f"bridge: the command for another computer could not be written: {exc}", file=sys.stderr, flush=True)


def _forget_venv() -> None:
    """`uv run` puts Bridge's own Python first on the PATH. A chat would take it for the computer's: the operator's packages are
    not in it, and what `uv pip install` brings would go into Bridge."""
    own = os.environ.get("VIRTUAL_ENV", "")
    if own and Path(own) == Path(sys.prefix):
        del os.environ["VIRTUAL_ENV"]
        os.environ["PATH"] = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if Path(p) != Path(sys.executable).parent)


def _arguments_again(wanted: Wanted, window_open: bool = False) -> list[str]:
    """The command line for the next Bridge, without the variables of this one. A background Bridge comes back with a
    window only where one was open; with made-up tools never, for `--fake` alone is another kind of Bridge."""
    again = [flag for flag, given in (("--fake", wanted.fake), ("--offscreen", wanted.offscreen)) if given]
    if not wanted.window and wanted.until_closed:
        again.append("--browser")
    elif not wanted.until_closed:
        if not window_open or wanted.fake or wanted.offscreen:
            again.append("--start")
    elif not (wanted.fake or wanted.offscreen):
        again.append("--until-closed")
    # --fake --start asks for its folder by name, the usual one too.
    if wanted.data_path.resolve() != system.data_dir().resolve() or "--start" in again and wanted.fake:
        again += ["--data-dir", str(wanted.data_path.resolve())]
    if wanted.phone_keys is not None:
        again += ["--phone-keys", str(wanted.phone_keys.resolve())]
    if wanted.accessibility is not None:
        again.append("--disable-webview-accessibility" if wanted.accessibility else "--enable-webview-accessibility")
    return again


def _tell_of_a_dead_window(data_path: Path, returncode: int) -> None:
    """Its process ended without a word, as Qt ends one that finds no display. Whoever asked for it sees nothing."""
    said = f"Bridge's window did not open: its process ended with {returncode}."
    print(f"bridge: {said}", file=sys.stderr, flush=True)
    try:
        system.cannot_open(WindowDied(said), None if system.has_console() else data_path / "logs")
    except Exception as exc:  # the telling must not keep Bridge from going on, or from ending
        print(f"bridge: that could not be shown: {exc}", file=sys.stderr, flush=True)


async def _open_door(wanted: Wanted, manager: Any, ledger: Ledger, app: Any, hooks: Hooks) -> PhoneDoor | None:
    """The door for a phone, where the key file is (docs/phone.md). Looked at once, here. Whatever goes wrong, Bridge
    goes on without it."""
    data_path = Path(wanted.data_path)
    try:
        (data_path / PHONE_JSON).unlink(missing_ok=True)  # one that a killed Bridge left
        # A Bridge with made-up tools has a door only where it is given a file, and looks at no other.
        path = wanted.phone_keys if wanted.fake else system.phone_keys_path()
        if path is None or not os.path.exists(path):
            return None
        keys = keys_from(path, guarded=not wanted.fake)
        if not keys:
            return None
        door = PhoneDoor(manager, ledger, app[COUNTER], data_path, keys, secrets.token_hex(16), readiness=app[READINESS], delivering=app[MAILBOX].about_to_deliver)
        await door.open()
    except Exception:
        logger.exception("Bridge could not open its door for a phone")
        return None
    before = manager.on_record

    def _on_record(session: Any, record: dict[str, Any]) -> None:
        door.on_record(session, record)  # it keeps its own errors
        if before is not None:
            before(session, record)

    manager.on_record = _on_record
    before_ended = manager.on_session_ended

    def _on_session_ended(session: Any, turn_id: str | None, how: str) -> None:
        door.on_ended(session, turn_id, how)  # it keeps its own errors
        if before_ended is not None:
            before_ended(session, turn_id, how)

    manager.on_session_ended = _on_session_ended
    hooks.phone = door
    return door


def run(wanted: Wanted, place: Place) -> int:
    """Serve until quit, the window closes (when until_closed) or a signal. Chats close first, the place last."""
    data_path = Path(wanted.data_path)
    browser = not wanted.window and wanted.until_closed
    can_window = not browser

    phase = {"name": "loading"}
    state: dict[str, Any] = {}
    opening = threading.Lock()  # an ask opens a window, or Bridge closes it: not both at once
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    stopped = asyncio.Event()
    previous_signals: dict[int, Any] = {}
    code = 0
    why = "quit"  # what the pages are told before they lose Bridge

    def request_stop() -> None:
        phase["name"] = "closing"
        try:
            loop.call_soon_threadsafe(stopped.set)  # stays said, also when the loop does not wait for it yet
        except RuntimeError:
            pass  # it is closed: there is nothing left to stop

    def stop_after_the_answer() -> None:
        phase["name"] = "closing"
        threading.Timer(0.3, request_stop).start()  # who asked gets the answer first

    async def _titles_at_work() -> list[str]:
        return [str(s.get("title") or "") for s in state["manager"].summaries() if s.get("at_work")]

    def answer(asking: dict[str, Any]) -> dict[str, Any] | None:
        what = asking.get("ask")
        if what not in _KNOWN_ASKS:
            raise ValueError(f"Bridge does not know the ask {what!r}")
        if phase["name"] != "serving":
            return {"said": "wait"}
        if what == "window":
            if not can_window:
                return None
            raw = asking.get("display", {})
            if not isinstance(raw, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in raw.items()):
                raise ValueError("display must be an object of strings")
            with opening:
                if phase["name"] != "serving":
                    return {"said": "wait"}
                state["host"].open(raw)
            return {"said": "coming"}
        if what == "start":
            return {"said": "open"}
        agreed = asking.get("agreed", 0)
        if not isinstance(agreed, int) or isinstance(agreed, bool) or agreed < 0:
            raise ValueError("agreed must be a whole number that is not negative")
        # The chats belong to the loop's thread, and this is the bell's.
        working = asyncio.run_coroutine_threadsafe(_titles_at_work(), loop).result(timeout=1.0)
        if len(working) > agreed:
            return {"said": "working", "chats": working}
        phase["name"] = "closing"
        threading.Timer(0.05, request_stop).start()  # the answer goes out first
        return {"said": "quitting"}

    bell = Doorbell(data_path, answer)
    bell.open()
    try:
        why_not = system.cannot_hold()
        if why_not is not None:
            print(f"bridge: chats cannot start here: {why_not}", file=sys.stderr, flush=True)
        system.end_what_was_left()  # the place is ours, and no chat is loaded yet
        if data_path == system.data_dir() and not wanted.fake and not wanted.offscreen:
            _leave_command(data_path)

        vibe_limits = resolve_vibe_limits(data_path, fake=wanted.fake)
        adapters, unavailable = resolve_adapters(fake=wanted.fake, data_dir=data_path, vibe_limits=vibe_limits)
        for harness_name, reason in unavailable.items():
            print(f"bridge: harness '{harness_name}' unavailable: {reason}", file=sys.stderr, flush=True)

        gui_dir = Path(__file__).with_name("gui")
        token = secrets.token_urlsafe(32)
        updates = Updates(REPO, data_path / "update")

        hooks = Hooks()
        hooks.unavailable_harnesses.update(unavailable)
        if can_window and not wanted.offscreen:
            hooks.needs_you_hook = lambda _session: state.get("host") and state["host"].needs_you()

        def restart_hook() -> None:
            nonlocal why
            host = state.get("host")
            system.renew_desktop_variables()  # so that the next window finds the desktop
            updates.hand_over(_arguments_again(wanted, host is not None and host.is_open), data_path / "logs" / "update.log")
            why = "restart"
            stop_after_the_answer()

        if can_window:
            hooks.restart_hook = restart_hook
        hooks.quit_hook = stop_after_the_answer

        def note_a_closed_window() -> None:
            """The next window says once that the chats went on, which is only true where one was alive."""
            if any(chat["state"] in _ALIVE for chat in state["manager"].summaries()):
                hooks.went_on = True

        def on_window_gone() -> None:
            nonlocal code
            host = state["host"]
            if host.unexplained is not None:
                _tell_of_a_dead_window(data_path, host.unexplained)
            # The window Bridge was started with did not open: Bridge did not open, as far as anybody can see.
            if host.failed and (wanted.window or wanted.until_closed):
                code = 1
                request_stop()
            elif wanted.until_closed:
                request_stop()
            elif not host.failed and host.unexplained is None:
                try:
                    loop.call_soon_threadsafe(note_a_closed_window)  # the chats belong to the loop's thread
                except RuntimeError:
                    pass  # Bridge is closing

        async def boot() -> None:
            ledger = Ledger(data_path / "ledger.sqlite", PRICES)
            manager = make_manager(data_path, adapters, ledger, hooks)
            state["manager"] = manager
            await manager.recover_after_restart()
            agy_path = None if wanted.fake else shutil.which("agy")
            app = build_app(
                manager,
                ledger,
                hooks,
                token,
                gui_dir,
                data_path,
                codex=resolve_codex_tracker(ledger, fake=wanted.fake),
                claude_limits=resolve_claude_limits(data_path, fake=wanted.fake),
                vibe=vibe_limits,
                agy=AgyLimits(agy_path) if agy_path else None,
                opencode=resolve_opencode_limits(fake=wanted.fake),
                updates=updates,
            )
            state["desk"] = app[DESK]
            app[MAILBOX].load()
            app[DESK].recover()
            app[TRIAGE].recover()
            runner, port = await serve(app, hooks, port=0)
            url = f"http://127.0.0.1:{port}/?token={token}"
            host = WindowHost(url, wanted, on_window_gone) if can_window else None
            state.update(runner=runner, host=host, url=url)
            state["door"] = await _open_door(wanted, manager, ledger, app, hooks)

        def by_signal(_signum: int, _frame: Any) -> None:
            request_stop()

        def close_service() -> None:
            with opening:
                phase["name"] = "closing"
            try:
                if state.get("door") is not None:
                    hooks.phone = None
                    loop.run_until_complete(state["door"].close(why))  # first, with the word that the pages get
                loop.run_until_complete(say_closing(hooks, why))  # while their windows are still there
                if state.get("host") is not None:
                    state["host"].close()
                if state.get("desk") is not None:
                    loop.run_until_complete(state["desk"].close())  # before its chats, or a helper would say that its chat was stopped
                if state.get("manager") is not None:
                    loop.run_until_complete(state["manager"].stop_all())
                if state.get("runner") is not None:
                    loop.run_until_complete(state["runner"].cleanup())
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()

        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGTERM, signal.SIGINT):
                previous_signals[sig] = signal.signal(sig, by_signal)

        try:
            loop.run_until_complete(boot())  # what it had made is closed below, also when it fails
            if not stopped.is_set() and phase["name"] == "loading":
                if browser:
                    print(state["url"], flush=True)
                    system.open_url(state["url"])
                phase["name"] = "serving"
                if wanted.window:
                    with opening:
                        state["host"].open(system.own_display())
                loop.run_until_complete(stopped.wait())
        finally:
            close_service()
        return code
    finally:
        for sig, previous in previous_signals.items():
            try:
                signal.signal(sig, previous)
            except (OSError, ValueError, TypeError):
                pass
        if not loop.is_closed():
            loop.close()
        bell.close()
        place.leave()  # not before the last chat is closed, however long that takes
