from __future__ import annotations

import ctypes
import html
import json
import math
import os
import sys
import threading
import time
import webbrowser
from collections.abc import Callable, MutableMapping
from ctypes import wintypes
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# Default safe workaround for Edge WebView2 158.0.4370.61 (Chromium 158.0.8127.108)
# renderer accessibility serialization crashes (RenderAccessibilityHost 0xC0000005 /
# RESULT_CODE_KILLED_BAD_MESSAGE). Users who need Windows UI Automation / screen-reader
# access inside the WebView2 window can opt back in via --enable-webview-accessibility
# or BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY=1.
DISABLE_RENDERER_ACCESSIBILITY_FLAG = "--disable-renderer-accessibility"
DEFAULT_DISABLE_WEBVIEW_ACCESSIBILITY = True

# The waits before the next try when an engine does not start, or starts and dies at once.
# The last one repeats while somebody could see the window; each try can leave a crash report of 9 MB.
RETRY_DELAYS_S = (2.0, 5.0, 10.0, 30.0, 60.0, 300.0)
# This many engines in a row are replaced at once; after that the waits begin.
QUICK_RESTARTS = 3
# An engine that ran this long was a healthy one, and what comes after it is new trouble.
STEADY_AFTER_S = 600.0
# An engine that has not answered after this time counts as not started. The first one of the
# window gets longer: it may have to come from a cold disk.
START_TIMEOUT_S = 30.0
FIRST_START_TIMEOUT_S = 60.0
# How long the page about a crash stays before it goes back to Bridge, which it does by itself
# only if the engine had been running for a while: an engine that dies again right after its
# start may do so because of what Bridge shows, and then somebody has to decide.
GO_BACK_MS = 4000
GO_BACK_AFTER_S = 60.0
# Chromium starts its graphics process again by itself, but after the third loss within an hour it
# gives up the graphics chip for as long as the engine runs.
CHIP_GIVEN_UP_AFTER = 3
LOSSES_COUNT_FOR_S = 3600.0
# The graphics have to be quiet for this long before the window gets a fresh engine, counted from the
# connect too: what Windows does then costs the graphics once more, up to 3 s after it (2026-12-22 to 25).
QUIET_BEFORE_FRESH_S = 5.0
# The page says what a new page would lose (gui/js/losable.js). It may take this long to answer, and
# what is soon over by itself is waited for this long before the operator is asked.
ASK_TIMEOUT_S = 3.0
SOON_OVER_S = 30.0
_WOULD_LOSE_JS = "window.__bridge && window.__bridge.wouldLose ? window.__bridge.wouldLose() : null"

_TRUTHY_ENV = frozenset({"1", "true", "yes", "on"})
_FALSY_ENV = frozenset({"0", "false", "no", "off"})

# Known Chromium / Windows process exit codes seen in WebView2 ProcessFailed events.
_EXIT_CODE_NAMES: dict[int, str] = {
    1: "RESULT_CODE_KILLED",
    2: "RESULT_CODE_HUNG",
    3: "RESULT_CODE_KILLED_BAD_MESSAGE",
    4: "RESULT_CODE_GPU_DEAD_ON_ARRIVAL",
    5: "RESULT_CODE_INVALID_CMDLINE_URL",
    6: "RESULT_CODE_BAD_PROCESS_TYPE",
    7: "RESULT_CODE_MISSING_DATA",
    0x40010004: "DBG_TERMINATE_PROCESS",
    0x80000003: "STATUS_BREAKPOINT (FATAL/CHECK)",
    0xC0000005: "STATUS_ACCESS_VIOLATION",
    0xC000001D: "STATUS_ILLEGAL_INSTRUCTION",
    0xC00000FD: "STATUS_STACK_OVERFLOW",
    0xC0000409: "STATUS_STACK_BUFFER_OVERRUN",
    0xE0000008: "RESULT_CODE_OOM",
}


def decode_exit_code(exit_code: int | None) -> str:
    """Return a human-readable Chromium/Windows exit code label."""
    if exit_code is None:
        return "unknown"
    try:
        raw = int(exit_code)
    except (TypeError, ValueError):
        return str(exit_code)
    u32 = raw & 0xFFFFFFFF
    name = _EXIT_CODE_NAMES.get(raw) or _EXIT_CODE_NAMES.get(u32)
    if name:
        if u32 >= 0x10000:
            return f"{name} (0x{u32:08X})"
        return f"{name} ({raw})"
    if u32 >= 0x10000:
        return f"0x{u32:08X} ({raw})"
    return str(raw)


@dataclass(frozen=True)
class CrashRecord:
    timestamp: str
    kind: str
    reason: str
    exit_code: int | None
    exit_label: str
    process_description: str
    source_module: str
    crash_count: int
    log_path: str
    crashpad_dir: str
    runtime_version: str = ""
    accessibility_disabled: bool = False


def crash_log_path(data_dir: Path) -> Path:
    return Path(data_dir) / "logs" / "crashes.jsonl"


def webview_storage_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "webview"


def crashpad_reports_dir(data_dir: Path) -> Path:
    return webview_storage_dir(data_dir) / "EBWebView" / "Crashpad" / "reports"


def webview_guard_state_path(data_dir: Path) -> Path:
    return Path(data_dir) / "webview_guard.json"


def load_guard_state(data_dir: Path) -> dict[str, Any]:
    """Load persisted WebView2 guard preferences/fallback state."""
    path = webview_guard_state_path(data_dir)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save_guard_state(data_dir: Path, state: dict[str, Any]) -> Path:
    """Atomically persist WebView2 guard state under `<data_dir>/webview_guard.json`."""
    path = webview_guard_state_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def persist_accessibility_fallback(
    data_dir: Path,
    *,
    reason: str,
    runtime_version: str = "",
) -> Path | None:
    """Persist `--disable-renderer-accessibility` fallback after an accessibility crash."""
    state = load_guard_state(data_dir)
    state.update(
        {
            "disable_accessibility": True,
            "reason": reason,
            "runtime_version": runtime_version,
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
    )
    try:
        return save_guard_state(data_dir, state)
    except OSError:
        return None


def _parse_env_bool(name: str) -> bool | None:
    raw = os.environ.get(name, "").strip().lower()
    if raw in _TRUTHY_ENV:
        return True
    if raw in _FALSY_ENV:
        return False
    return None


def is_renderer_accessibility_disabled() -> bool:
    """Return True if `--disable-renderer-accessibility` is configured for WebView2."""
    existing = os.environ.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "").strip()
    if not existing:
        return False
    return DISABLE_RENDERER_ACCESSIBILITY_FLAG in existing.split()


def configure_webview_env(
    *,
    disable_accessibility: bool | None = None,
    data_dir: Path | None = None,
    default_disable: bool = DEFAULT_DISABLE_WEBVIEW_ACCESSIBILITY,
) -> bool:
    """Apply WebView2 command-line switches via process environment.

    Precedence (highest to lowest):
      1. Explicit `disable_accessibility` argument (`True` or `False`).
      2. `BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY` env var (`1`/`true`/`yes`/`on` vs `0`/`false`/`no`/`off`).
      3. `BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY` env var (`1`/`true`/`yes`/`on` enables; falsy disables).
      4. Persisted crash fallback in `<data_dir>/webview_guard.json`.
      5. `default_disable` (defaults to `True` as a safe workaround for Edge WebView2 AX crashes).

    Returns True if `--disable-renderer-accessibility` is active after configuration.
    """
    want_disable: bool | None = disable_accessibility
    if want_disable is None:
        env_disable = _parse_env_bool("BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY")
        if env_disable is not None:
            want_disable = env_disable
    if want_disable is None:
        env_enable = _parse_env_bool("BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY")
        if env_enable is not None:
            want_disable = not env_enable
    if want_disable is None and data_dir is not None:
        if load_guard_state(data_dir).get("disable_accessibility") is True:
            want_disable = True
    if want_disable is None:
        want_disable = default_disable

    env_key = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    existing = os.environ.get(env_key, "").strip()
    parts = existing.split() if existing else []

    if want_disable:
        if DISABLE_RENDERER_ACCESSIBILITY_FLAG not in parts:
            os.environ[env_key] = (
                f"{existing} {DISABLE_RENDERER_ACCESSIBILITY_FLAG}"
                if existing
                else DISABLE_RENDERER_ACCESSIBILITY_FLAG
            )
    elif DISABLE_RENDERER_ACCESSIBILITY_FLAG in parts:
        remaining = [p for p in parts if p != DISABLE_RENDERER_ACCESSIBILITY_FLAG]
        if remaining:
            os.environ[env_key] = " ".join(remaining)
        else:
            os.environ.pop(env_key, None)

    return is_renderer_accessibility_disabled()


def strip_debugging_switches(env: MutableMapping[str, str]) -> bool:
    """Remove Chromium remote-debugging switches from WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS.

    Run after the window has shown so a debugging port passed by a test driver
    does not leak into processes Bridge's own agents start. Deletes the variable
    when nothing is left. Returns True if any token was removed.
    """
    key = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    existing = env.get(key)
    if not existing:
        return False
    parts = existing.split()
    kept = [
        p
        for p in parts
        if p.split("=", 1)[0] not in ("--remote-debugging-port", "--remote-debugging-pipe")
    ]
    if len(kept) == len(parts):
        return False
    if kept:
        env[key] = " ".join(kept)
    else:
        del env[key]
    return True


def keep_user_data_folder() -> None:
    """pywebview deletes the whole user data folder when a private window closes, after a wait of up to 3 s. The next window
    may be opening in it by then, and the crash reports are in it. In private mode the page leaves nothing there."""
    from webview.platforms import edgechromium

    edgechromium.EdgeChrome.clear_user_data = lambda _self: None


def record_crash(data_dir: Path, record: CrashRecord) -> Path:
    """Append crash telemetry to `<data_dir>/logs/crashes.jsonl` and stderr."""
    path = crash_log_path(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
            f.flush()
    except OSError:
        pass

    if sys.stderr is not None:
        try:
            extra = f" a11y_disabled={record.accessibility_disabled}"
            if record.runtime_version:
                extra += f" runtime={record.runtime_version}"
            print(
                f"bridge: webview crash #{record.crash_count} "
                f"kind={record.kind} reason={record.reason} exit={record.exit_label}"
                f"{extra} (log={path})",
                file=sys.stderr,
                flush=True,
            )
        except Exception:
            pass
    return path


def _note(data_dir: Path, kind: str, said: str, **facts: Any) -> None:
    """One more line in the same log: what became of the window after a crash."""
    line = {"timestamp": datetime.now().isoformat(timespec="seconds"), "kind": kind, **facts}
    path = crash_log_path(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(line) + "\n")
    except OSError:
        pass
    if sys.stderr is not None:
        try:
            print(f"bridge: {said}", file=sys.stderr, flush=True)
        except Exception:
            pass


def note_engine_is_back(data_dir: Path, tries: int) -> None:
    """Say that the window works again: a crash record alone cannot know."""
    _note(data_dir, "EngineIsBack", f"webview engine is back (tries: {tries})", tries=tries)


class _WTSINFOW(ctypes.Structure):
    _fields_ = [
        ("State", ctypes.c_int),
        ("SessionId", wintypes.DWORD),
        ("Traffic", wintypes.DWORD * 6),
        ("WinStationName", ctypes.c_wchar * 32),
        ("Domain", ctypes.c_wchar * 17),
        ("UserName", ctypes.c_wchar * 21),
        ("ConnectTime", ctypes.c_longlong),
        ("DisconnectTime", ctypes.c_longlong),
        ("LastInputTime", ctypes.c_longlong),
        ("LogonTime", ctypes.c_longlong),
        ("CurrentTime", ctypes.c_longlong),
    ]


def _connected_for(info: _WTSINFOW) -> float | None:
    if info.State == 4:  # WTSDisconnected
        return None
    if not info.WinStationName.upper().startswith("RDP") or not info.ConnectTime:
        return math.inf
    return max(0.0, (info.CurrentTime - info.ConnectTime) / 1e7)  # both in 100 ns


def seconds_connected() -> float | None:
    """How long somebody has been connected to this Windows session over Remote Desktop. None while the
    session has no screen, because they disconnected; endless at the PC itself, and when it cannot be told."""
    try:
        wts = ctypes.WinDLL("wtsapi32")
        query = wts.WTSQuerySessionInformationW
        query.argtypes = (
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.DWORD),
        )
        query.restype = wintypes.BOOL
        wts.WTSFreeMemory.argtypes = (ctypes.c_void_p,)
        wts.WTSFreeMemory.restype = None
        buf, size = ctypes.c_void_p(), wintypes.DWORD()
        this_session, session_info = 0xFFFFFFFF, 24
        if not query(None, this_session, session_info, ctypes.byref(buf), ctypes.byref(size)):
            return math.inf
        try:
            if size.value < ctypes.sizeof(_WTSINFOW):
                return math.inf
            return _connected_for(ctypes.cast(buf, ctypes.POINTER(_WTSINFOW)).contents)
        finally:
            wts.WTSFreeMemory(buf)
    except Exception:
        return math.inf


def _should_show_accessibility_tip(record: CrashRecord) -> bool:
    if record.exit_code in (3, 0xC0000005, -1073741819, 0x80000003, -2147483645):
        return True
    return "BAD_MESSAGE" in record.exit_label or "ACCESS_VIOLATION" in record.exit_label


def _safe_js_json(value: Any) -> str:
    return (
        json.dumps(value)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def render_error_html(
    record: CrashRecord,
    app_url: str,
    *,
    safe_mode_applied: bool = False,
    goes_back: bool = False,
) -> str:
    """Build Bridge's self-contained, themed HTML recovery screen for WebView2 crashes.

    With `goes_back` it returns to Bridge after a few seconds, unless somebody clicks or types."""
    esc = lambda s: html.escape(str(s), quote=True)
    is_browser = record.kind == "BrowserProcessExited"

    badge = "WEBVIEW ENGINE RESTARTED" if is_browser else "DISPLAY ENGINE CRASHED"
    headline = (
        "The WebView2 browser engine crashed and was restarted"
        if is_browser
        else "The Bridge display engine hit a snag"
    )
    lead = (
        "Bridge automatically replaced the crashed WebView2 process instead of leaving a black screen. "
        "Your active sessions and agent processes are still running in the background service."
        if is_browser
        else "The WebView2 page renderer exited unexpectedly. Your active sessions and agent processes "
        "are still running safely in the Bridge background service—reloading reconnects immediately."
    )

    diag_rows = [
        ("Failure kind", record.kind),
        ("Reason", record.reason),
        ("Exit code", record.exit_label),
    ]
    if record.runtime_version:
        diag_rows.append(("WebView2 runtime", record.runtime_version))
    diag_rows.append(
        (
            "Renderer a11y",
            "disabled (--disable-renderer-accessibility)"
            if record.accessibility_disabled
            else "enabled",
        )
    )
    if record.process_description:
        diag_rows.append(("Process", record.process_description))
    if record.source_module:
        diag_rows.append(("Module", record.source_module))
    diag_rows.extend(
        [
            ("Timestamp", record.timestamp),
            ("Crashes this run", str(record.crash_count)),
            ("Crash log", record.log_path),
            ("Crashpad dumps", record.crashpad_dir),
        ]
    )

    rows_html = "\n".join(
        f'<div class="diag-row"><dt>{esc(label)}</dt><dd>{esc(val)}</dd></div>'
        for label, val in diag_rows
    )

    show_a11y_tip = _should_show_accessibility_tip(record)
    offer_safe_mode_restart = (
        show_a11y_tip and not record.accessibility_disabled and not safe_mode_applied
    )
    restart_label = (
        "Restart Engine (Safe Mode)" if offer_safe_mode_restart else "Restart Display Engine"
    )
    reload_btn_class = "btn" if offer_safe_mode_restart else "btn btn-primary"
    restart_btn_class = "btn btn-primary" if offer_safe_mode_restart else "btn"

    tip_html = ""
    if safe_mode_applied:
        tip_html = (
            '<div class="tip-box">'
            "<strong>Safe mode activated:</strong> Bridge automatically restarted the WebView2 "
            "engine with <code>--disable-renderer-accessibility</code> enabled and saved this "
            "setting for future launches to avoid Edge <code>RenderAccessibilityHost</code> crashes. "
            "Click <strong>Reload Bridge</strong> above to reconnect immediately."
            "</div>"
        )
    elif offer_safe_mode_restart:
        tip_html = (
            '<div class="tip-box">'
            "<strong>Known Edge WebView2 tip:</strong> Repeated "
            "<code>RESULT_CODE_KILLED_BAD_MESSAGE</code>, access-violation, or breakpoint crashes "
            "in Edge WebView2 can be triggered by Windows UI Automation / Chromium accessibility sync "
            "(<code>RenderAccessibilityHost</code>). Bridge has saved "
            "<code>--disable-renderer-accessibility</code> for future launches. Click "
            "<strong>Restart Engine (Safe Mode)</strong> above to apply it immediately without "
            "stopping active sessions, or click <strong>Open in External Browser</strong>."
            "</div>"
        )
    elif show_a11y_tip and record.accessibility_disabled:
        tip_html = (
            '<div class="tip-box">'
            "<strong>Note:</strong> Renderer accessibility was already disabled "
            "(<code>--disable-renderer-accessibility</code>) during this crash. Try "
            "<strong>Reload Bridge</strong> or <strong>Restart Display Engine</strong> above, "
            "or click <strong>Open in External Browser</strong> and inspect the crash log and "
            "Crashpad dumps below."
            "</div>"
        )

    back_html = (
        '<p class="lead" id="going-back">This page goes back to Bridge by itself in a few seconds. '
        "Click anywhere to stay here.</p>"
        if goes_back
        else ""
    )

    app_url_json = _safe_js_json(app_url)
    diag_json = _safe_js_json(asdict(record))
    restart_disable_a11y_json = _safe_js_json(bool(offer_safe_mode_restart))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Bridge — Display Engine Recovery</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      height: 100%;
      background-color: #020305;
      color: #ECEFF4;
      font-family: "Segoe UI Variable Text", "Segoe UI", system-ui, sans-serif;
      font-size: 14px;
      line-height: 1.5;
      overflow: auto;
    }}
    body {{
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 28px;
      background-image:
        radial-gradient(840px 440px at 78% -10%, rgba(255, 138, 31, 0.08), transparent 62%),
        radial-gradient(700px 420px at 14% 110%, rgba(180, 190, 204, 0.05), transparent 62%);
    }}
    .card {{
      width: 100%;
      max-width: 680px;
      background: #13161B;
      border: 1px solid rgba(255, 138, 31, 0.45);
      border-radius: 8px;
      box-shadow: 0 20px 56px rgba(0, 0, 0, 0.72);
      overflow: hidden;
    }}
    .card-head {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 16px 22px;
      background: rgba(255, 138, 31, 0.09);
      border-bottom: 1px solid rgba(214, 220, 230, 0.13);
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      font-family: "Cascadia Mono", Consolas, monospace;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.2em;
      color: #ECEFF4;
    }}
    .badge {{
      font-family: "Cascadia Mono", Consolas, monospace;
      font-size: 10.5px;
      font-weight: 700;
      letter-spacing: 0.09em;
      padding: 3px 8px;
      border-radius: 4px;
      background: #FF8A1F;
      color: #140800;
    }}
    .card-body {{
      padding: 22px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    h1 {{
      font-size: 19px;
      font-weight: 650;
      color: #FFFFFF;
      letter-spacing: -0.01em;
    }}
    .lead {{
      color: #C5CCD6;
      font-size: 13.5px;
    }}
    .actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      padding-top: 2px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 6px;
      height: 34px;
      padding: 0 15px;
      border-radius: 5px;
      border: 1px solid rgba(214, 220, 230, 0.25);
      background: #1A1E24;
      color: #ECEFF4;
      font-family: inherit;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
      text-decoration: none;
    }}
    .btn:hover {{
      background: #242A33;
      border-color: rgba(214, 220, 230, 0.45);
    }}
    .btn-primary {{
      background: #FF8A1F;
      border-color: #FF8A1F;
      color: #140800;
    }}
    .btn-primary:hover {{
      background: #FFA142;
      border-color: #FFA142;
    }}
    .diag {{
      background: #090B0E;
      border: 1px solid rgba(214, 220, 230, 0.13);
      border-radius: 6px;
      padding: 12px 14px;
      font-family: "Cascadia Mono", Consolas, monospace;
      font-size: 11.5px;
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .diag-row {{
      display: grid;
      grid-template-columns: 140px 1fr;
      gap: 10px;
      align-items: baseline;
    }}
    .diag-row dt {{
      color: #88919E;
      text-transform: uppercase;
      font-size: 10px;
      letter-spacing: 0.08em;
    }}
    .diag-row dd {{
      color: #ECEFF4;
      word-break: break-all;
    }}
    .tip-box {{
      background: rgba(220, 227, 236, 0.06);
      border: 1px solid rgba(214, 220, 230, 0.16);
      border-radius: 6px;
      padding: 10px 13px;
      font-size: 12.5px;
      color: #C5CCD6;
    }}
    .tip-box code {{
      font-family: "Cascadia Mono", Consolas, monospace;
      font-size: 11.5px;
      background: rgba(0, 0, 0, 0.35);
      padding: 1px 5px;
      border-radius: 3px;
      color: #ECEFF4;
    }}
  </style>
</head>
<body>
  <main class="card" role="alert">
    <header class="card-head">
      <div class="brand">
        <svg width="20" height="20" viewBox="0 0 28 28" aria-hidden="true" style="color:#DCE3EC">
          <path d="M4 17.5C6.8 11.2 10.2 8 14 8C17.8 8 21.2 11.2 24 17.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"></path>
          <path d="M2.5 20.5H25.5" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" opacity="0.65"></path>
          <circle cx="14" cy="14" r="2.6" fill="currentColor"></circle>
        </svg>
        <span>BRIDGE</span>
      </div>
      <span class="badge">{esc(badge)}</span>
    </header>
    <div class="card-body">
      <h1>{esc(headline)}</h1>
      <p class="lead">{esc(lead)}</p>
      {back_html}
      <div class="actions">
        <button id="btn-reload" class="{reload_btn_class}" type="button">Reload Bridge</button>
        <button id="btn-restart" class="{restart_btn_class}" type="button">{esc(restart_label)}</button>
        <a id="btn-browser" class="btn" href="{esc(app_url)}" target="_blank" rel="noopener noreferrer">Open in External Browser</a>
        <button id="btn-log" class="btn" type="button">Open Crash Log</button>
        <button id="btn-copy" class="btn" type="button">Copy Details</button>
      </div>
      {tip_html}
      <dl class="diag">
        {rows_html}
      </dl>
    </div>
  </main>
  <script>
    const APP_URL = {app_url_json};
    const DIAG_DATA = {diag_json};
    const RESTART_DISABLE_A11Y = {restart_disable_a11y_json};

    const GO_BACK_MS = {GO_BACK_MS if goes_back else 0};
    if (GO_BACK_MS) {{
      const going = setTimeout(() => window.location.replace(APP_URL), GO_BACK_MS);
      const stay = () => {{
        clearTimeout(going);
        document.getElementById("going-back").hidden = true;
      }};
      document.addEventListener("pointerdown", stay);
      document.addEventListener("keydown", stay);
    }}

    document.getElementById("btn-reload").addEventListener("click", () => {{
      window.location.replace(APP_URL);
    }});

    const restartBtn = document.getElementById("btn-restart");
    restartBtn.addEventListener("click", () => {{
      if (window.pywebview && window.pywebview.api && window.pywebview.api.restart_webview) {{
        restartBtn.disabled = true;
        restartBtn.textContent = "Restarting WebView2...";
        Promise.resolve(window.pywebview.api.restart_webview(RESTART_DISABLE_A11Y)).catch(() => {{
          restartBtn.disabled = false;
          window.location.replace(APP_URL);
        }});
      }} else {{
        window.location.replace(APP_URL);
      }}
    }});

    document.getElementById("btn-browser").addEventListener("click", (e) => {{
      if (window.pywebview && window.pywebview.api && window.pywebview.api.open_external) {{
        e.preventDefault();
        Promise.resolve(window.pywebview.api.open_external(APP_URL)).catch(() => {{
          window.open(APP_URL, "_blank", "noopener");
        }});
      }}
    }});

    document.getElementById("btn-log").addEventListener("click", () => {{
      if (window.pywebview && window.pywebview.api && window.pywebview.api.open_crash_log) {{
        Promise.resolve(window.pywebview.api.open_crash_log()).catch(() => {{}});
      }}
    }});

    const copyBtn = document.getElementById("btn-copy");
    copyBtn.addEventListener("click", () => {{
      if (navigator.clipboard && navigator.clipboard.writeText) {{
        navigator.clipboard.writeText(JSON.stringify(DIAG_DATA, null, 2)).then(() => {{
          copyBtn.textContent = "Copied";
          setTimeout(() => {{ copyBtn.textContent = "Copy Details"; }}, 1500);
        }}).catch(() => {{}});
      }}
    }});
  </script>
</body>
</html>
"""


def _in_words(seconds: float) -> str:
    return f"{seconds:g} seconds" if seconds < 120 else f"{seconds / 60:g} minutes"


def _first_line(problem: Any) -> str:
    lines = [line.strip() for line in str(problem or "").splitlines() if line.strip()]
    return lines[0][:300] if lines else "Unknown"


class WebViewGuard:
    """Watches WebView2 ProcessFailed events, logs diagnostics, and recovers cleanly.

    The window outlives its engine: whatever happens to that, Bridge goes on trying to start
    another one, says so in the window meanwhile, and writes into the log how it ended. The
    chats run in the Python process and notice nothing of it.
    """

    def __init__(
        self,
        window: Any,
        app_url: str,
        data_dir: Path,
        storage_dir: Path,
        *,
        quick_restarts: int = QUICK_RESTARTS,
        clock: Callable[[], float] = time.monotonic,
        seconds_connected: Callable[[], float | None] = seconds_connected,
    ) -> None:
        self._window = window
        self._app_url = app_url
        self._data_dir = Path(data_dir)
        self._storage_dir = Path(storage_dir)
        self._quick_restarts = quick_restarts
        self._clock = clock
        self._seconds_connected = seconds_connected
        self._crash_count = 0
        self._recovering = False
        self._wired_webview: Any = None
        self._wired_core: Any = None
        self._engine_pid: int | None = None
        self._started_at: float | None = None  # when the engine that runs now came up
        self._starts = 0  # engines asked for since the last one that came up
        self._quick = 0  # engines replaced at once since the last healthy one
        self._tries = 0  # waits in a row; they grow with it
        self._next_try_in = RETRY_DELAYS_S[0]
        self._waiting: threading.Event | None = None  # set to end the wait for the next try
        self._page: str | None = None  # what the next engine shows first; None is Bridge itself
        self._fallback_panel: Any = None
        self._say_on_panel: Callable[[str], None] | None = None
        self._pending_recovery_restore: bool = False
        self._last_record: CrashRecord | None = None
        self._lost_at: list[float] = []  # when the engine that runs now lost its graphics process
        self._watched_core: Any = None  # the engine whose graphics are being watched
        self._fresh_at = -math.inf  # when the window last got a fresh engine because of that
        self._bar: Any = None  # asks the operator before something would be lost
        self._closed = threading.Event()

    def attach(self) -> None:
        """Hook the native WinForms WebView2 control once BrowserForm exists."""
        form = getattr(self._window, "native", None)
        if form is None:
            return
        if getattr(form, "InvokeRequired", False):
            self._begin_invoke(form, self._attach_on_ui_thread)
        else:
            self._attach_on_ui_thread()

    def _attach_on_ui_thread(self) -> None:
        form = getattr(self._window, "native", None)
        if form is None or getattr(form, "IsDisposed", False):
            return
        wv = getattr(form, "webview", None)
        if wv is None or not hasattr(wv, "CoreWebView2InitializationCompleted"):
            return
        if self._wired_webview is None or self._wired_webview != wv:
            self._wire_webview(wv)
            if self._wired_core is None and self._waiting is None:
                self._watch(form, wv, FIRST_START_TIMEOUT_S)

    def _wire_webview(self, wv: Any) -> None:
        # Compared as objects, not by id(): pythonnet makes a new wrapper each time, and the id
        # of one that is gone can come back for the next engine, which would then go unwatched.
        if self._wired_webview is None or self._wired_webview != wv:
            self._wired_webview = wv
            try:
                wv.CoreWebView2InitializationCompleted += self._on_init_completed
            except Exception:
                pass
        core = getattr(wv, "CoreWebView2", None)
        if core is not None:
            self._engine_is_up(core)
            return
        # pywebview asks for the engine while it makes the control, and a failure can be told right
        # there, before anybody listens. Asking again is free while the engine is on its way; after
        # a failure WebView2 tries once more and tells us how that went.
        try:
            wv.EnsureCoreWebView2Async(None)
        except Exception:
            pass

    def _on_init_completed(self, sender: Any, args: Any) -> None:
        if self._wired_webview is None or self._wired_webview != sender:
            return  # an engine that has been replaced meanwhile
        try:
            is_success = bool(getattr(args, "IsSuccess", False))
        except Exception:
            is_success = False
        if is_success:
            core = getattr(sender, "CoreWebView2", None)
            if core is not None:
                self._engine_is_up(core)
            return
        try:
            why = _first_line(getattr(args, "InitializationException", None))
        except Exception:
            why = "Unknown"
        form = getattr(self._window, "native", None)
        if form is not None:
            self._begin_invoke(form, lambda: self._engine_did_not_start(form, sender, why))

    def _engine_is_up(self, core: Any) -> None:
        if self._wired_core is None or self._wired_core != core:
            self._wired_core = core
            self._engine_pid = self._extract_browser_pid(core)
            self._started_at = self._clock()
            self._lost_at = []
            try:
                core.ProcessFailed += self._on_process_failed
            except Exception:
                pass
        if not self._pending_recovery_restore:
            return
        self._pending_recovery_restore = False
        self._window.real_url = self._app_url
        self._window.html = None
        self._page = None
        self._recovering = False
        # The new engine does not get the keyboard: until a click, a digit meant for a message box could
        # answer a card in the page that has just loaded.
        self._remove_fallback_panel(getattr(self._window, "native", None))
        starts, self._starts = self._starts, 0
        note_engine_is_back(self._data_dir, starts)

    def _engine_did_not_start(self, form: Any, wv: Any, why: str) -> None:
        if wv is not None and (self._wired_webview is None or self._wired_webview != wv):
            return
        self._pending_recovery_restore = False
        self._window.real_url = self._app_url
        self._window.html = None
        record = CrashRecord(
            timestamp=datetime.now().isoformat(timespec="seconds"),
            kind="EngineDidNotStart",
            reason=why,
            exit_code=None,
            exit_label="unknown",
            process_description="",
            source_module="",
            crash_count=self._crash_count,
            log_path=str(crash_log_path(self._data_dir)),
            crashpad_dir=str(crashpad_reports_dir(self._data_dir)),
            runtime_version=self._last_record.runtime_version if self._last_record else "",
            accessibility_disabled=is_renderer_accessibility_disabled(),
        )
        record_crash(self._data_dir, record)
        self._try_again_later(form, record)

    # -- waiting for the next try ------------------------------------------

    def _in_background(self, fn: Callable[[], None], name: str) -> None:
        threading.Thread(target=fn, name=name, daemon=True).start()

    def _pause(self, stop: threading.Event, seconds: float) -> bool:
        return stop.wait(seconds)

    def _try_again_later(self, form: Any, record: CrashRecord) -> None:
        self._recovering = True  # nobody else starts one meanwhile
        self._dispose_current_webview(form)
        delay = RETRY_DELAYS_S[min(self._tries, len(RETRY_DELAYS_S) - 1)]
        self._tries += 1
        self._next_try_in = delay
        stop = self._waiting = threading.Event()

        def _wait() -> None:
            if self._wait_for_next_try(stop, delay):
                self._begin_invoke(form, lambda: self._next_try(form, stop))

        self._in_background(_wait, "bridge-webview-retry")
        try:  # last: a panel that cannot be drawn must not end the trying
            self._show_native_fallback(form, record)
        except Exception as exc:
            print(f"bridge: the panel could not be drawn: {exc}", file=sys.stderr, flush=True)

    def _wait_for_next_try(self, stop: threading.Event, delay: float) -> bool:
        """True when it is time for the next try, False when the wait was ended."""
        until = self._clock() + delay
        without_screen = False
        while True:
            screen = self._seconds_connected() is not None
            if screen and without_screen:
                self._tries = 0  # somebody is back: at once, and with the short waits again
                return True
            without_screen = without_screen or not screen
            # Without a screen it is worth some tries, but not all night: nobody sees the window.
            if self._clock() >= until and (screen or self._tries <= len(RETRY_DELAYS_S)):
                return True
            if self._pause(stop, 1.0):
                return False

    def _next_try(self, form: Any, stop: threading.Event) -> None:
        if self._waiting is not stop:
            return  # a click was faster
        self._waiting = None
        self._start_engine(form)

    def _try_now(self, form: Any) -> None:
        stop, self._waiting = self._waiting, None
        if stop is not None:
            stop.set()
            self._start_engine(form)

    def stop(self) -> None:
        """The window is closing: no more tries."""
        self._closed.set()
        if self._waiting is not None:
            self._waiting.set()

    # -- a window that lost its graphics -----------------------------------

    def _graphics_lost(self, core: Any) -> None:
        if self._wired_core is None or self._wired_core != core:
            return  # an engine that has been replaced meanwhile
        self._lost_at.append(self._clock())
        if self._watched_core is None or self._watched_core != core:
            self._watched_core, lost_at = core, self._lost_at
            self._in_background(lambda: self._watch_graphics(core, lost_at), "bridge-webview-graphics")

    def _watch_graphics(self, core: Any, lost_at: list[float]) -> None:
        """Give the window a fresh engine once somebody can see it and the graphics are quiet.

        At some disconnects of Remote Desktop Windows' own window manager crashes, and again at the
        next connect. Each time the engine loses its graphics process, and what the window shows
        after that can be broken until Bridge is started again. The chats notice nothing of it.
        """
        needed = False
        waiting_since: float | None = None  # for the page to have nothing to lose
        asked = ""
        while not self._pause(self._closed, 1.0):
            if self._wired_core is None or self._wired_core != core:
                return  # replaced meanwhile, and the new one is watched for itself
            connected = self._seconds_connected()
            if connected is None:
                continue  # nobody sees the window
            now, lost = self._clock(), lost_at[-1]
            if min(connected, now - lost) < QUIET_BEFORE_FRESH_S:
                continue
            fresh = now - self._fresh_at
            if not needed and (connected == math.inf or fresh < connected):
                # Nobody came over Remote Desktop, or the window had a fresh engine for that already.
                if sum(lost - at < LOSSES_COUNT_FOR_S for at in lost_at) < CHIP_GIVEN_UP_AFTER:
                    break  # Chromium helps itself
                if fresh < STEADY_AFTER_S:
                    continue  # the last fresh engine did not help
            needed = True  # and stays so, whatever is lost while the page is waited for
            would_lose = self._would_lose()
            if would_lose is None:
                if self._renew(core, len(lost_at)):
                    return
                continue
            what, passing = would_lose
            waiting_since = now if waiting_since is None else waiting_since
            if what != asked and not (passing and now - waiting_since <= SOON_OVER_S):
                asked = what
                self._ask_the_operator(core, len(lost_at), what)
        self._watched_core = None

    def _would_lose(self) -> tuple[str, bool] | None:
        """What a new page would not have any more, and whether that is soon over by itself. A page
        that does not answer is broken, and has nothing to lose."""
        answer: list[Any] = []
        answered = threading.Event()

        def _ask() -> None:
            try:
                answer.append(self._window.evaluate_js(_WOULD_LOSE_JS))
            except Exception:
                pass
            answered.set()

        threading.Thread(target=_ask, name="bridge-webview-ask", daemon=True).start()
        answered.wait(ASK_TIMEOUT_S)
        said = answer[0] if answer else None
        if not isinstance(said, dict) or not said.get("what"):
            return None
        return str(said["what"]), bool(said.get("passing"))

    def _on_window_thread(self, fn: Callable[[Any], bool]) -> bool:
        """What `fn(form)` says there; False when the window's thread does not get to it in time."""
        form = getattr(self._window, "native", None)
        if form is None:
            return False
        said: list[bool] = []
        done = threading.Event()

        def _run() -> None:
            try:
                said.append(fn(form))
            finally:
                done.set()

        self._begin_invoke(form, _run)
        return done.wait(5.0) and said == [True]

    def _renew(self, core: Any, losses: int) -> bool:
        return self._on_window_thread(lambda form: self._renew_now(form, core, losses))

    def _renew_now(self, form: Any, core: Any, losses: int) -> bool:
        """On the window's thread. False if something else was faster, or while Windows shows a dialog."""
        if self._dialog_is_open(form) or not self._replace_engine(form, core):
            return False
        self._fresh_at = self._clock()
        _note(self._data_dir, "EngineReplaced", f"the window gets a fresh engine (graphics lost: {losses})", losses=losses)
        return True

    def _ask_the_operator(self, core: Any, losses: int, what: str) -> None:
        def _show(form: Any) -> bool:
            if self._wired_core is not None and self._wired_core == core:
                self._show_bar(form, what, lambda: self._renew_now(form, core, losses))
            return True

        _note(self._data_dir, "RenewalWaits", f"the window would get a fresh engine, but that would lose {what}", would_lose=what)
        self._on_window_thread(_show)

    def _dialog_is_open(self, form: Any) -> bool:
        """Whether Windows shows one for this window, such as the one to pick a file."""
        try:
            return not ctypes.windll.user32.IsWindowEnabled(wintypes.HWND(int(form.Handle.ToInt64())))
        except Exception:
            return False

    def _show_bar(self, form: Any, what: str, renew: Callable[[], Any]) -> None:
        """A bar of Windows' own above the page: the page may not be drawn any more."""
        try:
            import System.Windows.Forms as WinForms  # type: ignore[import-not-found]
            from System.Drawing import Color, ContentAlignment, Font  # type: ignore[import-not-found]
        except Exception:
            return
        self._hide_bar(form)
        scale = float(getattr(form, "DeviceDpi", 96) or 96) / 96
        bar = WinForms.Panel()
        bar.Dock = WinForms.DockStyle.Top
        bar.Height = int(44 * scale)
        bar.BackColor = Color.FromArgb(38, 30, 18)
        text = WinForms.Label()
        text.Text = f"  Remote Desktop changed, and this window may not draw properly now. Renewing it would lose {what}."
        text.ForeColor = Color.FromArgb(255, 190, 120)
        text.Font = Font("Segoe UI", 10.0)
        text.Dock = WinForms.DockStyle.Fill
        text.TextAlign = ContentAlignment.MiddleLeft
        button = WinForms.Button()
        button.Text = "Renew the window"
        button.Dock = WinForms.DockStyle.Right
        button.Width = int(170 * scale)
        button.FlatStyle = WinForms.FlatStyle.Flat
        button.BackColor = Color.FromArgb(26, 30, 36)
        button.ForeColor = Color.FromArgb(236, 239, 244)
        button.Click += lambda _s, _e: renew()
        bar.Controls.Add(text)
        bar.Controls.Add(button)
        form.Controls.Add(bar)
        bar.SendToBack()  # docked first, so that the page takes what is left
        self._bar = bar

    def _hide_bar(self, form: Any) -> None:
        bar, self._bar = self._bar, None
        if bar is not None:
            try:
                form.Controls.Remove(bar)
                bar.Dispose()
            except Exception:
                pass

    def _extract_record(
        self,
        args: Any,
        *,
        core: Any = None,
    ) -> CrashRecord:
        self._crash_count += 1

        def _safe_str(attr: str, default: str = "") -> str:
            try:
                val = getattr(args, attr, None)
                return "" if val is None else str(val)
            except Exception:
                return default

        exit_code: int | None = None
        try:
            raw_code = getattr(args, "ExitCode", None)
            if raw_code is not None:
                exit_code = int(raw_code)
        except Exception:
            exit_code = None

        runtime_version = ""
        try:
            env = getattr(core, "Environment", None) if core is not None else None
            ver = getattr(env, "BrowserVersionString", None)
            if ver:
                runtime_version = str(ver)
        except Exception:
            runtime_version = ""

        return CrashRecord(
            timestamp=datetime.now().isoformat(timespec="seconds"),
            kind=_safe_str("ProcessFailedKind", "UnknownProcessExited"),
            reason=_safe_str("Reason", "Unknown"),
            exit_code=exit_code,
            exit_label=decode_exit_code(exit_code),
            process_description=_safe_str("ProcessDescription"),
            source_module=_safe_str("FailureSourceModulePath"),
            crash_count=self._crash_count,
            log_path=str(crash_log_path(self._data_dir)),
            crashpad_dir=str(crashpad_reports_dir(self._data_dir)),
            runtime_version=runtime_version,
            accessibility_disabled=is_renderer_accessibility_disabled(),
        )

    def _on_process_failed(self, sender: Any, args: Any) -> None:
        kind = ""
        try:
            kind = str(getattr(args, "ProcessFailedKind", ""))
        except Exception:
            kind = ""

        is_browser = kind == "BrowserProcessExited"
        record = self._extract_record(args, core=sender)
        self._last_record = record
        record_crash(self._data_dir, record)

        if (
            not record.accessibility_disabled
            and _should_show_accessibility_tip(record)
            and kind in {"RenderProcessExited", "FrameRenderProcessExited", "BrowserProcessExited"}
        ):
            persist_accessibility_fallback(
                self._data_dir,
                reason=f"{record.kind}: {record.exit_label}",
                runtime_version=record.runtime_version,
            )

        form = getattr(self._window, "native", None)
        if form is None:
            return

        if is_browser:
            if self._recovering:
                return
            self._recovering = True
            self._begin_invoke(form, lambda: self._recover_browser_process(form, record))
        elif kind == "GpuProcessExited":
            self._graphics_lost(sender)
        elif kind in {"RenderProcessExited", "FrameRenderProcessExited"}:
            err_html = render_error_html(record, self._app_url)
            self._begin_invoke(form, lambda: self._navigate_error_html(sender, err_html))

    def _begin_invoke(self, form: Any, fn: Callable[[], None]) -> None:
        try:
            from System import Action  # type: ignore[import-not-found]

            if getattr(form, "IsDisposed", False):
                return
            form.BeginInvoke(Action(fn))
        except Exception:
            try:
                fn()
            except Exception:
                pass

    def _navigate_error_html(self, core: Any, err_html: str) -> None:
        try:
            if core is not None:
                core.NavigateToString(err_html)
        except Exception:
            pass

    def _remove_fallback_panel(self, form: Any) -> None:
        panel = self._fallback_panel
        self._fallback_panel = self._say_on_panel = None
        if panel is not None:
            try:
                form.Controls.Remove(panel)
                panel.Dispose()
            except Exception:
                pass

    def _extract_browser_pid(self, core: Any) -> int | None:
        try:
            pid = int(getattr(core, "BrowserProcessId", None) or 0)
            return pid if pid > 0 else None
        except Exception:
            return None

    def _wait_for_process_exit(self, pid: int, *, timeout_ms: int = 3000) -> None:
        try:
            from System.Diagnostics import Process  # type: ignore[import-not-found]

            proc = Process.GetProcessById(int(pid))
            proc.WaitForExit(int(timeout_ms))
        except Exception:
            pass

    def _when_gone(self, form: Any, pid: int | None, fn: Callable[[], None]) -> None:
        """Run `fn` in the window's thread once the old engine has ended: two of them on one
        folder get in each other's way, and a crashed one may still be writing its report."""
        if pid is None:
            fn()
            return

        def _wait() -> None:
            self._wait_for_process_exit(pid, timeout_ms=3000)
            self._begin_invoke(form, fn)

        self._in_background(_wait, "bridge-webview-restart")

    def _dispose_current_webview(self, form: Any) -> int | None:
        """Take the engine's control out of the window; the number of its process, if known."""
        pid, self._engine_pid = self._engine_pid, None
        self._wired_webview = self._wired_core = None
        self._hide_bar(form)
        old_wv = getattr(form, "webview", None)
        if old_wv is None:
            return pid
        try:
            form.Controls.Remove(old_wv)
        except Exception:
            pass
        try:
            old_wv.Dispose()
        except Exception:
            pass
        return pid

    def _create_edge_chrome(self, form: Any) -> Any:
        from webview.platforms import edgechromium as Chromium

        return Chromium.EdgeChrome(form, self._window, str(self._storage_dir))

    def restart_engine(self, *, disable_accessibility: bool = False) -> dict[str, Any]:
        """Recycle the WebView2 browser engine in-place without stopping the Python service."""
        form = getattr(self._window, "native", None)
        if form is None or getattr(form, "IsDisposed", False):
            return {"ok": False, "error": "WebView2 window is not available."}
        if self._recovering:
            return {"ok": False, "error": "WebView2 restart already in progress."}

        if disable_accessibility:
            configure_webview_env(disable_accessibility=True)
            persist_accessibility_fallback(
                self._data_dir,
                reason="operator requested safe-mode engine restart",
                runtime_version=self._last_record.runtime_version if self._last_record else "",
            )

        self._begin_invoke(form, lambda: self._replace_engine(form))
        return {
            "ok": True,
            "accessibility_disabled": is_renderer_accessibility_disabled(),
        }

    def _replace_engine(self, form: Any, only: Any = None) -> bool:
        """On the window's thread, like everything else that replaces an engine, so that only one does.
        With `only`, no other engine than that one."""
        if getattr(form, "IsDisposed", False) or self._recovering:
            return False
        if only is not None and (self._wired_core is None or self._wired_core != only):
            return False
        self._tries = self._quick = 0
        self._recovering = True
        old_pid = self._dispose_current_webview(form)
        self._when_gone(form, old_pid, lambda: self._recreate_webview_for_app(form))
        return True

    def _recreate_webview_for_app(self, form: Any) -> None:
        self._page = None
        self._start_engine(form)

    def _start_engine(self, form: Any) -> None:
        """Ask for a new engine. Whether it comes up is told later, by its own event."""
        if getattr(form, "IsDisposed", False):
            self._recovering = False
            return

        self._starts += 1
        self._window.real_url = None if self._page else self._app_url
        self._window.html = self._page
        self._pending_recovery_restore = True
        try:
            new_browser = self._create_edge_chrome(form)
            form.browser = new_browser
            form.webview = new_browser.webview
            self._wire_webview(new_browser.webview)
        except Exception as exc:
            self._engine_did_not_start(form, None, _first_line(exc))
            return
        if not self._pending_recovery_restore:
            return  # it is up already

        if self._fallback_panel is not None:
            try:
                self._fallback_panel.BringToFront()  # until the new engine has something to show
                if self._say_on_panel is not None:
                    self._say_on_panel("Bridge is trying it now.")
            except Exception:
                pass
        self._watch(form, new_browser.webview, START_TIMEOUT_S)

    def _watch(self, form: Any, wv: Any, seconds: float) -> None:
        """An engine that says nothing at all within this time counts as one that did not start."""

        def _still_silent() -> None:
            if self._wired_core is None:
                self._engine_did_not_start(form, wv, f"No answer within {seconds:g} s")

        def _wait() -> None:
            if not self._pause(threading.Event(), seconds):
                self._begin_invoke(form, _still_silent)

        self._in_background(_wait, "bridge-webview-watch")

    def _recover_browser_process(self, form: Any, record: CrashRecord) -> None:
        if getattr(form, "IsDisposed", False):
            self._recovering = False
            return

        ran = float("inf") if self._started_at is None else self._clock() - self._started_at
        if ran >= STEADY_AFTER_S:
            self._tries = self._quick = 0
        old_pid = self._dispose_current_webview(form)

        safe_mode_applied = False
        if _should_show_accessibility_tip(record) and not is_renderer_accessibility_disabled():
            safe_mode_applied = configure_webview_env(disable_accessibility=True)
        self._page = render_error_html(
            record,
            self._app_url,
            safe_mode_applied=safe_mode_applied,
            goes_back=ran >= GO_BACK_AFTER_S,
        )

        if self._quick >= self._quick_restarts:
            self._try_again_later(form, record)
            return
        self._quick += 1
        self._when_gone(form, old_pid, lambda: self._start_engine(form))

    def _show_native_fallback(self, form: Any, record: CrashRecord) -> None:
        """What the window shows while it has no engine: a plain Windows panel."""
        try:
            import System.Windows.Forms as WinForms  # type: ignore[import-not-found]
            from System.Drawing import Color, Font, FontStyle, Point, Size  # type: ignore[import-not-found]
        except Exception:
            return

        self._remove_fallback_panel(form)

        panel = WinForms.Panel()
        panel.Dock = WinForms.DockStyle.Fill
        panel.BackColor = Color.FromArgb(19, 22, 27)
        panel.Padding = WinForms.Padding(36)

        title = WinForms.Label()
        title.Text = "Bridge is getting its window back"
        title.ForeColor = Color.FromArgb(255, 138, 31)
        title.Font = Font("Segoe UI", 16.0, FontStyle.Bold)
        title.AutoSize = True
        title.Location = Point(36, 36)

        problem = f"{record.kind}: {record.reason}"
        if record.exit_code is not None:
            problem += f" ({record.exit_label})"
        body = WinForms.Label()

        def _say(what_now: str) -> None:
            body.Text = (
                "The part that draws this window (Edge WebView2) stopped, and Windows did not start "
                f"it again yet. {what_now}\n"
                "Your chats keep running in the background.\n\n"
                f"Last problem: {problem}\n"
                f"Log: {record.log_path}"
            )

        _say(f"Bridge tries again in {_in_words(self._next_try_in)}, and goes on trying.")
        body.ForeColor = Color.FromArgb(236, 239, 244)
        body.Font = Font("Segoe UI", 10.5)
        body.MaximumSize = Size(760, 0)
        body.AutoSize = True
        body.Location = Point(36, 82)
        below_body = 82 + body.GetPreferredSize(Size(760, 0)).Height + 24

        def _make_btn(text: str, x: int, on_click: Callable[[Any, Any], None]) -> Any:
            btn = WinForms.Button()
            btn.Text = text
            btn.Location = Point(x, below_body)
            btn.Size = Size(190, 36)
            btn.FlatStyle = WinForms.FlatStyle.Flat
            btn.BackColor = Color.FromArgb(26, 30, 36)
            btn.ForeColor = Color.FromArgb(236, 239, 244)
            btn.Click += on_click
            return btn

        def _on_retry(_s: Any, _e: Any) -> None:
            self._tries = 0  # somebody is here: the short waits again
            self._try_now(form)

        def _on_browser(_s: Any, _e: Any) -> None:
            webbrowser.open(self._app_url)

        def _on_logs(_s: Any, _e: Any) -> None:
            logs_dir = crash_log_path(self._data_dir).parent
            logs_dir.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                try:
                    os.startfile(str(logs_dir))
                except OSError:
                    pass

        panel.Controls.Add(title)
        panel.Controls.Add(body)
        panel.Controls.Add(_make_btn("Try now", 36, _on_retry))
        panel.Controls.Add(_make_btn("Open in External Browser", 240, _on_browser))
        panel.Controls.Add(_make_btn("Open Crash Logs", 444, _on_logs))

        form.Controls.Add(panel)
        panel.BringToFront()
        self._fallback_panel = panel
        self._say_on_panel = _say
