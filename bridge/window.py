"""Bridge's window process (Task 3).

It gets the address and token on its first line on stdin, nothing on its command line, in its
environment or in a file. Then commands on stdin: front, needs_you or close. It ends when stdin
ends, also when the service was killed.
"""

from __future__ import annotations

import faulthandler
import json
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import webview

from bridge import system
from bridge.names import APP_ID, TEST_APP_ID, WINDOW_TITLE
from bridge.openers import OpenerError, open_file_uri
from bridge.paths import data_dir as default_data_dir, load_settings
from bridge.stderr_log import close_stderr_log, setup_stderr_log
from bridge.webview_guard import crash_log_path, webview_storage_dir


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


def _first_line() -> dict[str, Any] | None:
    line = sys.stdin.readline() if sys.stdin is not None else ""
    if not line:
        return None
    try:
        given = json.loads(line)
    except ValueError:
        return None
    if not isinstance(given, dict):
        return None
    url, data_dir = given.get("url"), given.get("data_dir")
    offscreen = given.get("offscreen")
    accessibility = given.get("accessibility")
    if not isinstance(url, str) or not isinstance(data_dir, str):
        return None
    if not isinstance(offscreen, bool):
        return None
    if accessibility is not None and not isinstance(accessibility, bool):
        return None
    return {
        "url": url,
        "data_dir": data_dir,
        "offscreen": offscreen,
        "accessibility": accessibility,
    }


# How long a window may take to close before its process ends itself.
GIVE_UP_S = 10.0


def _tell(message: dict[str, Any]) -> None:
    try:
        print(json.dumps(message), flush=True)
    except OSError:
        pass


def main() -> int:
    first = _first_line()
    if first is None:
        return 1
    # Whoever clicked the icon sees nothing of a window that does not open, so this process says why, as Bridge did.
    # A name of its own, and its own file for each window: on Windows two processes that append to one file write over each other.
    log = setup_stderr_log(first["data_dir"], name=f"window_{os.getpid()}")
    try:
        if sys.stderr is not None and not faulthandler.is_enabled():
            faulthandler.enable()
        _show(first)
        return 0
    except Exception as exc:
        if sys.stderr is not None:
            traceback.print_exc(file=sys.stderr)
        system.cannot_open(exc, log.path if log is not None else None)
        _tell({"bridge": "said"})  # the service need not say it again
        return 1
    finally:
        close_stderr_log(log)


def _show(first: dict[str, Any]) -> None:
    url, data_dir, offscreen, accessibility = (
        first["url"],
        Path(first["data_dir"]),
        first["offscreen"],
        first["accessibility"],
    )
    system.join_bridge()
    system.name_app(TEST_APP_ID if offscreen else APP_ID)
    said = system.prepare_engine(accessibility, data_dir, offscreen)
    if sys.stderr is not None:
        print(f"bridge: {said}", file=sys.stderr, flush=True)
    storage_dir = webview_storage_dir(data_dir)
    storage_dir.mkdir(parents=True, exist_ok=True)

    api = _JsApi(data_dir)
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
    guard = system.watch_window(window, url, data_dir, storage_dir, offscreen)
    api.attach_guard(guard)
    started = threading.Event()
    ending = threading.Event()

    window.events.shown += lambda: _tell({"bridge": "shown"})
    window.events.closed += lambda: _tell({"bridge": "closed"})

    def _close() -> None:
        if ending.is_set():
            return
        ending.set()
        started.wait(5.0)
        try:
            window.destroy()
        except Exception:
            pass

    def _stdin_is_over() -> None:
        """The service said close, or is gone. A window that hangs must not outlive that."""
        last = threading.Timer(GIVE_UP_S, os._exit, (0,))
        last.daemon = True
        last.start()
        _close()

    def _commands() -> None:
        for raw in sys.stdin:
            try:
                command = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(command, dict):
                continue
            what = command.get("do")
            if what == "front":
                _tell({"bridge": "fronted", "ok": bool(system.show_own_window())})
            elif what == "needs_you":
                system.needs_you(WINDOW_TITLE)
            elif what == "close":
                break
        _stdin_is_over()

    threading.Thread(target=_commands, name="bridge-window-stdin", daemon=True).start()
    try:
        started.set()
        # Private: the engine keeps the page, its address with the token and its icon in memory only. What the page remembers is
        # kept by Bridge (gui/js/kept.js). The folder stays: Windows' engine has its debugging port and crash reports there.
        webview.start(private_mode=True, storage_path=str(storage_dir), **system.start_options(Path(__file__).with_name("gui")))
    finally:
        ending.set()
        guard.stop()


if __name__ == "__main__":
    raise SystemExit(main())
