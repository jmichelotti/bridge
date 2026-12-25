from __future__ import annotations

import argparse
import asyncio
import ctypes
import faulthandler
import logging
import os
import secrets
import shutil
import sys
import threading
import traceback
import uuid
import webbrowser
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, TextIO
from urllib.parse import urlparse

import webview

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
from bridge.flash import find_window, flash_window, is_foreground, show_window
from bridge.jobobject import assign_kill_on_close_job
from bridge.ledger import Ledger
from bridge.one_bridge import take_place
from bridge.opencode_limits import OpencodeLimits
from bridge.openers import OpenerError, open_file_uri
from bridge.paths import data_dir as default_data_dir, load_settings
from bridge.server import DESK, MAILBOX, Hooks, build_app, make_manager, serve
from bridge.vibe_limits import VibeLimits
from bridge.webview_guard import (
    WebViewGuard,
    configure_webview_env,
    crash_log_path,
    strip_debugging_switches,
    webview_storage_dir,
)

WINDOW_TITLE = "Bridge"
# How long closing waits for the chats to stop before it lets the rest of the program end. The
# process stays until they have.
CLOSE_PATIENCE_S = 10.0
APP_ID = "Bridge.Desktop"
TEST_APP_ID = "Bridge.Test"
REPO_ROOT = Path(__file__).resolve().parent.parent
ICON_PATH = Path(__file__).with_name("gui") / "bridge.ico"

_COINIT_APARTMENTTHREADED = 0x2
_RPC_E_CHANGED_MODE = -2147417850
_VT_LPWSTR = 31


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_text(cls, text: str) -> _GUID:
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]


class _PropVariant(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("val", ctypes.c_void_p),
        ("_pad", ctypes.c_void_p),
    ]


_IID_IPROPERTY_STORE = _GUID.from_text("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")
_FMTID_APP_USER_MODEL = _GUID.from_text("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3")
_PKEY_APP_USER_MODEL_RELAUNCH_COMMAND = _PropertyKey(_FMTID_APP_USER_MODEL, 2)
_PKEY_APP_USER_MODEL_RELAUNCH_ICON = _PropertyKey(_FMTID_APP_USER_MODEL, 3)
_PKEY_APP_USER_MODEL_RELAUNCH_DISPLAY_NAME = _PropertyKey(_FMTID_APP_USER_MODEL, 4)
_PKEY_APP_USER_MODEL_ID = _PropertyKey(_FMTID_APP_USER_MODEL, 5)


def _com_vcall(obj: ctypes.c_void_p, index: int, restype: Any, *argtypes: Any) -> Any:
    vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])


def _set_app_id(app_id: str = APP_ID) -> None:
    """Group Bridge under its own Windows taskbar icon rather than Python's."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except (AttributeError, OSError):
        pass


def _relaunch_command(
    *,
    repo: Path = REPO_ROOT,
    which: Callable[[str], str | None] = shutil.which,
) -> str | None:
    """Build the Windows taskbar RelaunchCommand for pinning the running window."""
    repo_resolved = Path(repo).resolve()
    if not (repo_resolved / "pyproject.toml").is_file():
        return None
    uvw_path = which("uvw")
    if not uvw_path:
        uv_path = which("uv")
        if uv_path:
            candidate = Path(uv_path).with_name("uvw.exe")
            if candidate.is_file():
                uvw_path = str(candidate)
    if not uvw_path:
        return None
    return f'"{uvw_path}" run --project "{repo_resolved}" bridge'


def _window_hwnd(
    window: Any,
    *,
    finder: Callable[[str], int] = find_window,
) -> int:
    """Extract the native Win32 HWND for the Bridge window, or fall back to title lookup."""
    native = getattr(window, "native", None) if window is not None else None
    handle = getattr(native, "Handle", None) if native is not None else None
    if handle is not None:
        try:
            to_int64 = getattr(handle, "ToInt64", None)
            val = int(to_int64()) if callable(to_int64) else int(handle)
            if val:
                return val
        except (TypeError, ValueError, OSError):
            pass
    try:
        return int(finder(WINDOW_TITLE))
    except Exception:
        return 0


def window_placement(offscreen: bool) -> dict[str, Any]:
    """Extra `create_window` keyword arguments for the requested placement."""
    if offscreen:
        return {"x": -32000, "y": -32000, "focus": False}
    return {}


_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000


def _apply_tool_window_style(hwnd: int) -> bool:
    """Make the window a tool window (no taskbar button). False on any failure."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get_long = user32.GetWindowLongPtrW
        get_long.argtypes = (wintypes.HWND, ctypes.c_int)
        get_long.restype = ctypes.c_ssize_t
        set_long = user32.SetWindowLongPtrW
        set_long.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)
        set_long.restype = ctypes.c_ssize_t
        handle = wintypes.HWND(hwnd)
        style = get_long(handle, _GWL_EXSTYLE)
        new_style = (style | _WS_EX_TOOLWINDOW) & ~_WS_EX_APPWINDOW
        ctypes.set_last_error(0)
        set_long(handle, _GWL_EXSTYLE, new_style)
        if ctypes.get_last_error() != 0:
            return False
        return bool(get_long(handle, _GWL_EXSTYLE) & _WS_EX_TOOLWINDOW)
    except Exception:
        return False


def _stamp_window_taskbar_props(
    hwnd: int,
    *,
    app_id: str = APP_ID,
    relaunch_command: str | None = None,
    display_name: str = WINDOW_TITLE,
    icon_resource: str | None = None,
) -> bool:
    """Best-effort stamp window-level taskbar AppUserModel properties via COM."""
    if os.name != "nt" or not hwnd:
        return False
    ole32 = None
    should_uninit = False
    props = ctypes.c_void_p()
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = ()
        ole32.CoUninitialize.restype = None

        hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        if hr < 0 and hr != _RPC_E_CHANGED_MODE:
            return False
        should_uninit = hr >= 0

        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetPropertyStoreForWindow.argtypes = (
            wintypes.HWND,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT
        shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd),
            ctypes.byref(_IID_IPROPERTY_STORE),
            ctypes.byref(props),
        )
        if not props.value:
            return False

        entries: list[tuple[_PropertyKey, str]] = []
        if app_id:
            entries.append((_PKEY_APP_USER_MODEL_ID, app_id))
        if relaunch_command:
            entries.append((_PKEY_APP_USER_MODEL_RELAUNCH_COMMAND, relaunch_command))
        if display_name:
            entries.append((_PKEY_APP_USER_MODEL_RELAUNCH_DISPLAY_NAME, display_name))
        if icon_resource:
            entries.append((_PKEY_APP_USER_MODEL_RELAUNCH_ICON, icon_resource))

        set_val = _com_vcall(
            props,
            6,
            ctypes.HRESULT,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )
        buffers = []
        for pkey, text in entries:
            buf = ctypes.create_unicode_buffer(text)
            buffers.append(buf)
            pv = _PropVariant(vt=_VT_LPWSTR, val=ctypes.addressof(buf))
            set_val(props, ctypes.byref(pkey), ctypes.byref(pv))
        _com_vcall(props, 7, ctypes.HRESULT)(props)
        return True
    except Exception:
        return False
    finally:
        if props.value:
            try:
                _com_vcall(props, 2, wintypes.ULONG)(props)
            except Exception:
                pass
        if should_uninit and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def _read_window_app_id(hwnd: int) -> str | None:
    """Read back `System.AppUserModel.ID` from a window's COM property store."""
    if os.name != "nt" or not hwnd:
        return None
    ole32 = None
    should_uninit = False
    props = ctypes.c_void_p()
    pv = _PropVariant()
    try:
        ole32 = ctypes.WinDLL("ole32")
        ole32.CoInitializeEx.argtypes = (ctypes.c_void_p, wintypes.DWORD)
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = ()
        ole32.CoUninitialize.restype = None
        ole32.PropVariantClear.argtypes = (ctypes.POINTER(_PropVariant),)
        ole32.PropVariantClear.restype = ctypes.HRESULT

        hr = ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        if hr < 0 and hr != _RPC_E_CHANGED_MODE:
            return None
        should_uninit = hr >= 0

        shell32 = ctypes.WinDLL("shell32")
        shell32.SHGetPropertyStoreForWindow.argtypes = (
            wintypes.HWND,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        )
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.HRESULT
        shell32.SHGetPropertyStoreForWindow(
            wintypes.HWND(hwnd),
            ctypes.byref(_IID_IPROPERTY_STORE),
            ctypes.byref(props),
        )
        if not props.value:
            return None

        _com_vcall(
            props,
            5,
            ctypes.HRESULT,
            ctypes.POINTER(_PropertyKey),
            ctypes.POINTER(_PropVariant),
        )(props, ctypes.byref(_PKEY_APP_USER_MODEL_ID), ctypes.byref(pv))
        if pv.vt != _VT_LPWSTR or not pv.val:
            return None
        return ctypes.wstring_at(pv.val)
    except Exception:
        return None
    finally:
        if ole32 is not None:
            try:
                ole32.PropVariantClear(ctypes.byref(pv))
            except Exception:
                pass
        if props.value:
            try:
                _com_vcall(props, 2, wintypes.ULONG)(props)
            except Exception:
                pass
        if should_uninit and ole32 is not None:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


@dataclass
class StderrRedirect:
    original: TextIO | None
    log_file: TextIO
    path: Path
    faulthandler_enabled: bool = False
    faulthandler_was_enabled: bool = False


def _has_console() -> bool:
    if sys.stderr is None:
        return False
    if os.name == "nt":
        try:
            return bool(ctypes.windll.kernel32.GetConsoleWindow())
        except (AttributeError, OSError):
            return True
    return True


def setup_stderr_log(
    data_path: Path,
    *,
    has_console: Callable[[], bool] | None = None,
) -> StderrRedirect | None:
    """When launched without a console, send stderr to `<data_dir>/logs/bridge_<started>.log`."""
    check = _has_console if has_console is None else has_console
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


class _JsApi:
    def __init__(self, data_dir: Path | None = None) -> None:
        self._window: webview.Window | None = None
        self._guard: WebViewGuard | None = None
        self._data_dir: Path = Path(data_dir) if data_dir is not None else default_data_dir()

    def attach(self, window: webview.Window) -> None:
        self._window = window

    def attach_guard(self, guard: WebViewGuard) -> None:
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
        return bool(webbrowser.open(url))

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
            if os.name == "nt":
                os.startfile(str(target))
            else:
                webbrowser.open(target.resolve().as_uri())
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


def main(argv: list[str] | None = None) -> int:
    assign_kill_on_close_job()
    args = _parse_args(argv)
    _set_app_id(TEST_APP_ID if args.offscreen else APP_ID)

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

        place = take_place(data_path, show=lambda pid: show_window(WINDOW_TITLE, pid))
        if place is None:
            print("bridge: another one is open on this folder; its window is in front now", file=sys.stderr, flush=True)
            return 0
        if place.waited:
            print(f"bridge: waited {place.waited:.1f} s for the last one to close", file=sys.stderr, flush=True)

        vibe_limits = resolve_vibe_limits(data_path, fake=args.fake)
        adapters, unavailable = resolve_adapters(fake=args.fake, data_dir=data_path, vibe_limits=vibe_limits)
        for harness_name, reason in unavailable.items():
            print(
                f"bridge: harness '{harness_name}' unavailable: {reason}",
                file=sys.stderr,
                flush=True,
            )

        gui_dir = Path(__file__).with_name("gui")
        prices_path = Path(__file__).with_name("prices.json")
        token = secrets.token_urlsafe(32)

        hooks = Hooks()
        hooks.unavailable_harnesses.update(unavailable)
        if not args.browser and not args.offscreen:
            def _on_needs_you(_session: Any) -> None:
                hwnd = find_window(WINDOW_TITLE)
                if not is_foreground(hwnd):
                    flash_window(hwnd)

            hooks.needs_you_hook = _on_needs_you

        ready = threading.Event()
        startup_error: list[BaseException] = []
        state: dict[str, Any] = {}

        def _service_thread() -> None:
            try:
                _serve_until_closed()
            finally:
                place.leave()  # not before the last chat is closed, however long that takes

        def _serve_until_closed() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            state["loop"] = loop

            async def _boot() -> None:
                ledger = Ledger(data_path / "ledger.sqlite", prices_path)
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
                )
                app[MAILBOX].load()
                app[DESK].recover()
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
            webbrowser.open(url)
            try:
                while thread.is_alive():
                    thread.join(timeout=0.5)
            except KeyboardInterrupt:
                pass
            finally:
                _shutdown()
            return 0

        try:
            a11y_disabled = configure_webview_env(
                disable_accessibility=args.disable_webview_accessibility,
                data_dir=data_path,
            )
            if stderr_redirect is not None and sys.stderr is not None:
                print(
                    f"bridge: webview renderer accessibility "
                    f"{'disabled' if a11y_disabled else 'enabled'}",
                    file=sys.stderr,
                    flush=True,
                )
            storage_dir = webview_storage_dir(data_path)
            storage_dir.mkdir(parents=True, exist_ok=True)

            offscreen = bool(args.offscreen) and not args.browser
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
                **window_placement(offscreen),
            )
            api.attach(window)
            guard = WebViewGuard(window, url, data_path, storage_dir)
            api.attach_guard(guard)

            taskbar_stamped = False
            relaunch_cmd = _relaunch_command()
            icon_res = f"{ICON_PATH.resolve()},0" if ICON_PATH.is_file() else None

            def _stamp_window_taskbar() -> None:
                nonlocal taskbar_stamped
                if taskbar_stamped:
                    return
                hwnd = _window_hwnd(window)
                if hwnd and _stamp_window_taskbar_props(
                    hwnd,
                    app_id=APP_ID,
                    relaunch_command=relaunch_cmd,
                    display_name=WINDOW_TITLE,
                    icon_resource=icon_res,
                ):
                    taskbar_stamped = True

            def _tool_window_style() -> None:
                hwnd = _window_hwnd(window)
                if hwnd:
                    _apply_tool_window_style(hwnd)

            if not offscreen:
                window.events.before_show += _stamp_window_taskbar
            window.events.before_show += guard.attach
            if offscreen:
                window.events.shown += _tool_window_style
            else:
                window.events.shown += _stamp_window_taskbar
            window.events.shown += guard.attach

            def _strip_debugging_env() -> None:
                try:
                    strip_debugging_switches(os.environ)
                except Exception:
                    pass

            window.events.shown += _strip_debugging_env

            start_kwargs: dict[str, Any] = {
                "private_mode": False,
                "storage_path": str(storage_dir),
            }
            if ICON_PATH.is_file():
                start_kwargs["icon"] = str(ICON_PATH)
            try:
                webview.start(**start_kwargs)
            finally:
                guard.stop()
        finally:
            _shutdown()

        return 0
    except Exception:
        if stderr_redirect is not None and sys.stderr is not None:
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
        raise
    finally:
        if log_handler is not None:
            root_logger.removeHandler(log_handler)
            log_handler.close()
        close_stderr_log(stderr_redirect)


if __name__ == "__main__":
    raise SystemExit(main())
