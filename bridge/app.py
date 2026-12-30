from __future__ import annotations

import argparse
import asyncio
import faulthandler
import json
import logging
import os
import secrets
import shutil
import sys
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlparse

import webview

from bridge import system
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
from bridge.names import APP_ID, TEST_APP_ID, WINDOW_TITLE
from bridge.one_bridge import Place, take_place
from bridge.opencode_limits import OpencodeLimits
from bridge.openers import OpenerError, open_file_uri
from bridge.paths import data_dir as default_data_dir, load_settings
from bridge.server import DESK, MAILBOX, TRIAGE, Hooks, build_app, make_manager, serve
from bridge.updates import Updates, find_uv
from bridge.usage import Counter
from bridge.vibe_limits import VibeLimits
from bridge.webview_guard import crash_log_path, webview_storage_dir

# How long closing waits for the chats to stop before it lets the rest of the program end. The
# process stays until they have.
CLOSE_PATIENCE_S = 10.0
REPO = Path(__file__).resolve().parent.parent
PRICES = Path(__file__).with_name("prices.json")
# What decides where the harnesses keep their data. A sign-in over ssh may not have them, and then it would count something else.
_WHERE_THINGS_ARE = ("PATH", "CLAUDE_CONFIG_DIR", "CODEX_HOME", "VIBE_HOME", "XDG_DATA_HOME", "BRIDGE_CLAUDE_CONFIG_DIR", "BRIDGE_CODEX_DIR", "BRIDGE_OPENCODE_DIR")


@dataclass
class StderrRedirect:
    original: TextIO | None
    log_file: TextIO
    path: Path
    faulthandler_enabled: bool = False
    faulthandler_was_enabled: bool = False


def setup_stderr_log(
    data_path: Path,
    *,
    has_console: Callable[[], bool] | None = None,
) -> StderrRedirect | None:
    """When launched without a console, send stderr to `<data_dir>/logs/bridge_<started>.log`."""
    check = system.has_console if has_console is None else has_console
    if check():
        return None
    logs_dir = Path(data_path) / "logs"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = logs_dir / f"bridge_{stamp}.log"
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return None

    original = sys.stderr
    sys.stderr = log_file
    fh_prev = faulthandler.is_enabled()
    fh_ok = False
    try:
        faulthandler.enable(file=log_file, all_threads=True)
        fh_ok = True
    except (OSError, ValueError, RuntimeError):
        fh_ok = False
    return StderrRedirect(
        original=original,
        log_file=log_file,
        path=log_path,
        faulthandler_enabled=fh_ok,
        faulthandler_was_enabled=fh_prev,
    )


def close_stderr_log(redirect: StderrRedirect | None) -> None:
    if redirect is None:
        return
    if redirect.faulthandler_enabled:
        try:
            if redirect.faulthandler_was_enabled and redirect.original is not None:
                faulthandler.enable(file=redirect.original)
            else:
                faulthandler.disable()
        except Exception:
            pass
    sys.stderr = redirect.original
    try:
        redirect.log_file.close()
    except OSError:
        pass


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
        unavailable["claude"] = "Claude Code CLI ('claude') was not found on PATH."

    agy_path = which("agy")
    if agy_path:
        adapters["agy"] = AgyAdapter(argv=[agy_path, "acp"])
    else:
        unavailable["agy"] = "Antigravity CLI ('agy') was not found on PATH."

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


def _bell_answer(asking: dict[str, Any], window_ready: threading.Event) -> dict[str, Any]:
    what = asking.get("ask")
    if what not in ("window", "start", "quit"):
        raise ValueError(f"Bridge does not know the ask {what!r}")
    if not window_ready.is_set():
        return {"said": "wait"}
    if what == "window":
        if system.show_own_window():
            return {"said": "coming"}
        raise RuntimeError("the window did not come forward: it hangs")
    raise ValueError(f"Bridge does not answer the ask {what!r} yet")


class _JsApi:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._window: webview.Window | None = None
        self._guard: Any = None
        self._data_dir: Path = Path(data_dir) if data_dir is not None else default_data_dir()

    def attach(self, window: webview.Window) -> None:
        self._window = window

    def attach_guard(self, guard: Any) -> None:
        self._guard = guard

    def pick_folder(self) -> str | None:
        if self._window is None:
            return None
        dialog_type = getattr(
            getattr(webview, "FileDialog", None), "FOLDER", webview.FOLDER_DIALOG
        )
        picked = self._window.create_file_dialog(dialog_type)
        if not picked:
            return None
        return str(picked[0])

    def pick_files(self) -> list[str]:
        if self._window is None:
            return []
        dialog_type = getattr(
            getattr(webview, "FileDialog", None), "OPEN", webview.OPEN_DIALOG
        )
        picked = self._window.create_file_dialog(dialog_type, allow_multiple=True)
        if not picked:
            return []
        return [str(p) for p in picked]

    def save_markdown_file(self, default_name: str, content: str) -> dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Desktop window is not attached."}
        raw_name = str(default_name or "blueprint.md").replace("\\", "/").rsplit("/", 1)[-1].strip()
        if not raw_name:
            raw_name = "blueprint.md"
        if not raw_name.lower().endswith(".md"):
            raw_name += ".md"
        dialog_type = getattr(
            getattr(webview, "FileDialog", None), "SAVE", webview.SAVE_DIALOG
        )
        picked = self._window.create_file_dialog(
            dialog_type,
            save_filename=raw_name,
            file_types=("Markdown files (*.md)", "All files (*.*)"),
        )
        if not picked:
            return {"ok": False, "cancelled": True}
        dest_str = picked if isinstance(picked, str) else str(picked[0])
        if not dest_str:
            return {"ok": False, "cancelled": True}
        dest = Path(dest_str)
        try:
            dest.write_text(str(content), encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": str(dest)}

    def pick_markdown_files(self) -> list[dict[str, str]]:
        if self._window is None:
            return []
        dialog_type = getattr(
            getattr(webview, "FileDialog", None), "OPEN", webview.OPEN_DIALOG
        )
        picked = self._window.create_file_dialog(
            dialog_type,
            allow_multiple=True,
            file_types=("Markdown files (*.md)", "All files (*.*)"),
        )
        if not picked:
            return []
        paths = [picked] if isinstance(picked, str) else list(picked)
        results: list[dict[str, str]] = []
        max_bytes = 2 * 1024 * 1024
        for raw_path in paths:
            p = Path(str(raw_path))
            try:
                size = p.stat().st_size
                if size > max_bytes:
                    results.append(
                        {"filename": p.name, "error": f"{p.name} exceeds 2 MiB limit."}
                    )
                    continue
                text = p.read_text(encoding="utf-8")
                results.append({"filename": p.name, "content": text, "path": str(p)})
            except (OSError, UnicodeDecodeError) as exc:
                results.append({"filename": p.name, "error": str(exc)})
        return results

    def open_external(self, url: str) -> bool:
        if not isinstance(url, str):
            return False
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"}:
            return False
        return system.open_url(url)

    def open_file(self, uri: str) -> dict[str, Any]:
        settings = load_settings(self._data_dir)
        try:
            res = open_file_uri(uri, settings["file_openers"])
        except OpenerError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, **res}

    def open_crash_log(self) -> dict[str, Any]:
        target = crash_log_path(self._data_dir)
        if not target.exists():
            target = target.parent
            target.mkdir(parents=True, exist_ok=True)
        try:
            system.open_path(target)
        except OSError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": str(target)}

    def restart_webview(self, disable_accessibility: bool = False) -> dict[str, Any]:
        if self._guard is None:
            return {"ok": False, "error": "WebView guard is not attached."}
        return self._guard.restart_engine(disable_accessibility=bool(disable_accessibility))


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bridge desktop application")
    parser.add_argument("--fake", action="store_true", help="Use FakeAdapter only")
    parser.add_argument(
        "--browser", action="store_true", help="Open in default browser instead of pywebview"
    )
    parser.add_argument(
        "--offscreen",
        action="store_true",
        help="Open the window off-screen and unfocused (automated tests only)",
    )
    parser.add_argument("--data-dir", type=Path, default=None, help="Override app data directory")
    parser.add_argument("--check", action="store_true", help="Say what Bridge has on this computer and what it lacks, and open nothing")
    parser.add_argument("--share-usage", action="store_true", help="Print what was used on this computer for another one that asks, and open nothing")
    a11y_group = parser.add_mutually_exclusive_group()
    a11y_group.add_argument(
        "--disable-webview-accessibility",
        dest="disable_webview_accessibility",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Disable WebView2 renderer accessibility (default workaround for Edge AXTree crashes)",
    )
    a11y_group.add_argument(
        "--enable-webview-accessibility",
        dest="disable_webview_accessibility",
        action="store_false",
        default=argparse.SUPPRESS,
        help="Re-enable WebView2 renderer accessibility / Windows UI Automation (opt-in)",
    )
    parser.set_defaults(disable_webview_accessibility=None)
    return parser.parse_args(argv)


def _arguments_again(args: argparse.Namespace, data_path: Path) -> list[str]:
    """The same ones for the next Bridge, which starts in another folder and without the variables of this one."""
    again = [flag for flag, given in (("--fake", args.fake), ("--offscreen", args.offscreen)) if given]
    if data_path.resolve() != system.data_dir().resolve():
        again += ["--data-dir", str(data_path.resolve())]
    if args.disable_webview_accessibility is not None:
        again.append("--disable-webview-accessibility" if args.disable_webview_accessibility else "--enable-webview-accessibility")
    return again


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


def main(argv: list[str] | None = None) -> int:
    system.hold_bridge()
    _forget_venv()
    args = _parse_args(argv)
    if args.check:
        from bridge import check

        return check.main(args.data_dir)
    if args.share_usage:
        return _share_usage(args.data_dir or default_data_dir())
    system.name_app(TEST_APP_ID if args.offscreen else APP_ID)

    data_path = args.data_dir or default_data_dir()
    stderr_redirect = setup_stderr_log(data_path)
    log_handler: logging.Handler | None = None
    root_logger = logging.getLogger()
    if not root_logger.handlers and sys.stderr is not None:
        log_handler = logging.StreamHandler(sys.stderr)
        log_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root_logger.addHandler(log_handler)
        if root_logger.level == logging.NOTSET:
            root_logger.setLevel(logging.WARNING)

    try:
        if stderr_redirect is not None:
            print(f"bridge: started (data_dir={data_path})", file=sys.stderr, flush=True)

        place = take_place(
            data_path,
            ask=lambda: system.show_window(WINDOW_TITLE, Place(data_path).holder(), data_path),
        )
        if place is None:
            print("bridge: another one is open on this folder; its window is in front now", file=sys.stderr, flush=True)
            return 0
        window_ready = threading.Event()
        bell = Doorbell(data_path, lambda asking: _bell_answer(asking, window_ready))
        bell.open()
        if place.waited:
            print(f"bridge: waited {place.waited:.1f} s for the last one to close", file=sys.stderr, flush=True)
        why_not = system.cannot_hold()
        if why_not is not None:
            print(f"bridge: chats cannot start here: {why_not}", file=sys.stderr, flush=True)
        if data_path == system.data_dir() and not args.fake and not args.offscreen:
            _leave_command(data_path)

        vibe_limits = resolve_vibe_limits(data_path, fake=args.fake)
        adapters, unavailable = resolve_adapters(fake=args.fake, data_dir=data_path, vibe_limits=vibe_limits)
        for harness_name, reason in unavailable.items():
            print(
                f"bridge: harness '{harness_name}' unavailable: {reason}",
                file=sys.stderr,
                flush=True,
            )

        gui_dir = Path(__file__).with_name("gui")
        token = secrets.token_urlsafe(32)
        updates = Updates(REPO, data_path / "update")

        hooks = Hooks()
        hooks.unavailable_harnesses.update(unavailable)
        if not args.browser and not args.offscreen:
            hooks.needs_you_hook = lambda _session: system.needs_you(WINDOW_TITLE)

        ready = threading.Event()
        startup_error: list[BaseException] = []
        state: dict[str, Any] = {}

        def _service_thread() -> None:
            try:
                _serve_until_closed()
            finally:
                bell.close()
                place.leave()  # not before the last chat is closed, however long that takes

        def _serve_until_closed() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            state["loop"] = loop

            async def _boot() -> None:
                ledger = Ledger(data_path / "ledger.sqlite", PRICES)
                manager = make_manager(data_path, adapters, ledger, hooks)
                await manager.recover_after_restart()
                app = build_app(
                    manager,
                    ledger,
                    hooks,
                    token,
                    gui_dir,
                    data_path,
                    codex=resolve_codex_tracker(ledger, fake=args.fake),
                    claude_limits=resolve_claude_limits(data_path, fake=args.fake),
                    vibe=vibe_limits,
                    opencode=resolve_opencode_limits(fake=args.fake),
                    updates=updates,
                )
                app[MAILBOX].load()
                app[DESK].recover()
                app[TRIAGE].recover()
                runner, port = await serve(app, hooks, port=0)
                state["manager"] = manager
                state["runner"] = runner
                state["desk"] = app[DESK]
                state["port"] = port

            try:
                loop.run_until_complete(_boot())
            except BaseException as exc:
                startup_error.append(exc)
                ready.set()
                loop.close()
                return

            ready.set()
            try:
                loop.run_forever()
            finally:
                try:
                    loop.run_until_complete(state["desk"].close())  # before its chats, or a helper would say that its chat was stopped
                    loop.run_until_complete(state["manager"].stop_all())
                    loop.run_until_complete(state["runner"].cleanup())
                finally:
                    pending = asyncio.all_tasks(loop)
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(
                            asyncio.gather(*pending, return_exceptions=True)
                        )
                    loop.close()

        thread = threading.Thread(target=_service_thread, name="bridge-service", daemon=False)
        thread.start()
        ready.wait()

        if startup_error:
            raise startup_error[0]

        url = f"http://127.0.0.1:{state['port']}/?token={token}"

        def _shutdown() -> None:
            loop: asyncio.AbstractEventLoop | None = state.get("loop")
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(loop.stop)
            thread.join(timeout=CLOSE_PATIENCE_S)

        if args.browser:
            print(url, flush=True)
            system.open_url(url)
            try:
                while thread.is_alive():
                    thread.join(timeout=0.5)
            except KeyboardInterrupt:
                pass
            finally:
                _shutdown()
            return 0

        try:
            offscreen = bool(args.offscreen)
            said = system.prepare_engine(args.disable_webview_accessibility, data_path, offscreen)
            if stderr_redirect is not None and sys.stderr is not None:
                print(f"bridge: {said}", file=sys.stderr, flush=True)
            storage_dir = webview_storage_dir(data_path)
            storage_dir.mkdir(parents=True, exist_ok=True)

            api = _JsApi(data_path)
            window = webview.create_window(
                WINDOW_TITLE,
                url=url,
                js_api=api,
                width=1360,
                height=860,
                min_size=(900, 560),
                background_color="#020305",
                text_select=True,
                **system.window_options(offscreen),
            )
            api.attach(window)
            guard = system.watch_window(window, url, data_path, storage_dir, offscreen)
            api.attach_guard(guard)
            window.events.shown += window_ready.set
            window.events.closed += window_ready.clear

            def _open_again() -> None:
                """Have the next Bridge started, and close this one once somebody waits for that."""
                updates.hand_over(_arguments_again(args, data_path), data_path / "logs" / "update.log")
                threading.Timer(0.3, window.destroy).start()  # the page gets its answer first

            hooks.restart_hook = _open_again
            try:
                webview.start(private_mode=False, storage_path=str(storage_dir), **system.start_options(gui_dir))
            finally:
                guard.stop()
        finally:
            _shutdown()

        return 0
    except Exception as exc:
        if stderr_redirect is not None and sys.stderr is not None:
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
        code = system.cannot_open(exc, stderr_redirect.path if stderr_redirect is not None else None)
        if code is not None:
            return code
        raise
    finally:
        if log_handler is not None:
            root_logger.removeHandler(log_handler)
            log_handler.close()
        close_stderr_log(stderr_redirect)


if __name__ == "__main__":
    raise SystemExit(main())
