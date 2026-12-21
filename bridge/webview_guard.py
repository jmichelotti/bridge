from __future__ import annotations

import html
import json
import os
import sys
import threading
import time
import webbrowser
from collections import deque
from collections.abc import Callable, MutableMapping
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
    recovered_browser: bool
    log_path: str
    crashpad_dir: str
    runtime_version: str = ""
    accessibility_disabled: bool = False


class CrashBudget:
    """Sliding-window circuit breaker to prevent infinite WebView2 restart loops."""

    def __init__(
        self,
        *,
        max_restarts: int = 3,
        window_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max_restarts = max_restarts
        self._window_seconds = window_seconds
        self._clock = clock
        self._timestamps: deque[float] = deque()

    def allow(self) -> bool:
        now = self._clock()
        cutoff = now - self._window_seconds
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()
        if len(self._timestamps) >= self._max_restarts:
            return False
        self._timestamps.append(now)
        return True

    def reset(self) -> None:
        self._timestamps.clear()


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
) -> str:
    """Build Bridge's self-contained, themed HTML recovery screen for WebView2 crashes."""
    esc = lambda s: html.escape(str(s), quote=True)
    is_browser = record.kind == "BrowserProcessExited" or record.recovered_browser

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


class WebViewGuard:
    """Watches WebView2 ProcessFailed events, logs diagnostics, and recovers cleanly."""

    def __init__(
        self,
        window: Any,
        app_url: str,
        data_dir: Path,
        storage_dir: Path,
        *,
        budget: CrashBudget | None = None,
    ) -> None:
        self._window = window
        self._app_url = app_url
        self._data_dir = Path(data_dir)
        self._storage_dir = Path(storage_dir)
        self._budget = budget or CrashBudget(max_restarts=3, window_seconds=30.0)
        self._crash_count = 0
        self._recovering = False
        self._attached_webviews: set[int] = set()
        self._attached_cores: set[int] = set()
        self._fallback_panel: Any = None
        self._pending_recovery_restore: bool = False
        self._last_record: CrashRecord | None = None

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
        self._wire_webview(wv)

    def _wire_webview(self, wv: Any) -> None:
        wv_id = id(wv)
        if wv_id not in self._attached_webviews:
            self._attached_webviews.add(wv_id)
            try:
                wv.CoreWebView2InitializationCompleted += self._on_init_completed
            except Exception:
                pass
        core = getattr(wv, "CoreWebView2", None)
        if core is not None:
            if self._pending_recovery_restore:
                self._pending_recovery_restore = False
                self._window.real_url = self._app_url
                self._window.html = None
                self._recovering = False
            self._attach_core(core)

    def _attach_core(self, core: Any) -> None:
        core_id = id(core)
        if core_id in self._attached_cores:
            return
        self._attached_cores.add(core_id)
        try:
            core.ProcessFailed += self._on_process_failed
        except Exception:
            pass

    def _on_init_completed(self, sender: Any, args: Any) -> None:
        try:
            is_success = bool(getattr(args, "IsSuccess", False))
        except Exception:
            is_success = False

        if self._pending_recovery_restore:
            self._pending_recovery_restore = False
            self._window.real_url = self._app_url
            self._window.html = None
            self._recovering = False

        if not is_success:
            return

        core = getattr(sender, "CoreWebView2", None)
        if core is not None:
            self._attach_core(core)

    def _extract_record(
        self,
        args: Any,
        *,
        core: Any = None,
        recovered_browser: bool = False,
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
            recovered_browser=recovered_browser,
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
        record = self._extract_record(args, core=sender, recovered_browser=is_browser)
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
        self._fallback_panel = None
        if panel is not None:
            try:
                form.Controls.Remove(panel)
                panel.Dispose()
            except Exception:
                pass

    def _extract_browser_pid(self, wv: Any) -> int | None:
        try:
            core = getattr(wv, "CoreWebView2", None)
            if core is None:
                return None
            raw_pid = getattr(core, "BrowserProcessId", None)
            if raw_pid is None:
                return None
            pid = int(raw_pid)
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

    def _dispose_current_webview(self, form: Any) -> int | None:
        old_wv = getattr(form, "webview", None)
        if old_wv is None:
            return None
        old_pid = self._extract_browser_pid(old_wv)
        old_core = getattr(old_wv, "CoreWebView2", None)
        self._attached_webviews.discard(id(old_wv))
        if old_core is not None:
            self._attached_cores.discard(id(old_core))
        try:
            form.Controls.Remove(old_wv)
        except Exception:
            pass
        try:
            old_wv.Dispose()
        except Exception:
            pass
        return old_pid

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

        self._budget.reset()
        self._recovering = True

        def _teardown() -> None:
            if getattr(form, "IsDisposed", False):
                self._recovering = False
                return
            old_pid = self._dispose_current_webview(form)
            if old_pid is not None:
                def _wait_and_recreate() -> None:
                    self._wait_for_process_exit(old_pid, timeout_ms=3000)
                    self._begin_invoke(form, lambda: self._recreate_webview_for_app(form))

                threading.Thread(
                    target=_wait_and_recreate,
                    name="bridge-webview-restart",
                    daemon=True,
                ).start()
            else:
                self._recreate_webview_for_app(form)

        self._begin_invoke(form, _teardown)
        return {
            "ok": True,
            "accessibility_disabled": is_renderer_accessibility_disabled(),
        }

    def _recreate_webview_for_app(self, form: Any) -> None:
        if getattr(form, "IsDisposed", False):
            self._recovering = False
            return

        self._remove_fallback_panel(form)
        try:
            self._window.real_url = self._app_url
            self._window.html = None
            self._pending_recovery_restore = True

            new_browser = self._create_edge_chrome(form)
            form.browser = new_browser
            form.webview = new_browser.webview
            self._wire_webview(new_browser.webview)
        except Exception:
            self._pending_recovery_restore = False
            self._window.real_url = self._app_url
            self._window.html = None
            self._recovering = False
            fallback_rec = self._last_record or CrashRecord(
                timestamp=datetime.now().isoformat(timespec="seconds"),
                kind="ManualRestartFailed",
                reason="InitializationFailed",
                exit_code=None,
                exit_label="unknown",
                process_description="WebView2",
                source_module="",
                crash_count=self._crash_count,
                recovered_browser=False,
                log_path=str(crash_log_path(self._data_dir)),
                crashpad_dir=str(crashpad_reports_dir(self._data_dir)),
                accessibility_disabled=is_renderer_accessibility_disabled(),
            )
            self._show_native_fallback(form, fallback_rec)

    def _recover_browser_process(self, form: Any, record: CrashRecord) -> None:
        if getattr(form, "IsDisposed", False):
            self._recovering = False
            return

        self._dispose_current_webview(form)

        if not self._budget.allow():
            self._recovering = False
            self._show_native_fallback(form, record)
            return

        safe_mode_applied = False
        if _should_show_accessibility_tip(record) and not is_renderer_accessibility_disabled():
            safe_mode_applied = configure_webview_env(disable_accessibility=True)

        self._remove_fallback_panel(form)

        try:
            err_html = render_error_html(
                record, self._app_url, safe_mode_applied=safe_mode_applied
            )
            self._window.real_url = None
            self._window.html = err_html
            self._pending_recovery_restore = True

            new_browser = self._create_edge_chrome(form)
            form.browser = new_browser
            form.webview = new_browser.webview
            self._wire_webview(new_browser.webview)
        except Exception:
            self._pending_recovery_restore = False
            self._window.real_url = self._app_url
            self._window.html = None
            self._recovering = False
            self._show_native_fallback(form, record)

    def _show_native_fallback(self, form: Any, record: CrashRecord) -> None:
        """Last-resort WinForms panel if WebView2 crashes repeatedly in a tight loop."""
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
        title.Text = "Bridge — WebView2 crashed repeatedly"
        title.ForeColor = Color.FromArgb(255, 138, 31)
        title.Font = Font("Segoe UI", 16.0, FontStyle.Bold)
        title.AutoSize = True
        title.Location = Point(36, 36)

        body = WinForms.Label()
        body.Text = (
            "The Edge WebView2 engine exited multiple times in a row, so automatic restarts "
            "were paused to prevent a loop.\n"
            "Your sessions are still running in the Bridge background service.\n\n"
            f"Last failure: {record.kind} / {record.reason} ({record.exit_label})\n"
            f"Crash log: {record.log_path}"
        )
        body.ForeColor = Color.FromArgb(236, 239, 244)
        body.Font = Font("Segoe UI", 10.5)
        body.MaximumSize = Size(760, 0)
        body.AutoSize = True
        body.Location = Point(36, 82)

        def _make_btn(text: str, x: int, on_click: Callable[[Any, Any], None]) -> Any:
            btn = WinForms.Button()
            btn.Text = text
            btn.Location = Point(x, 220)
            btn.Size = Size(190, 36)
            btn.FlatStyle = WinForms.FlatStyle.Flat
            btn.BackColor = Color.FromArgb(26, 30, 36)
            btn.ForeColor = Color.FromArgb(236, 239, 244)
            btn.Click += on_click
            return btn

        def _on_retry(_s: Any, _e: Any) -> None:
            self._budget.reset()
            self._recovering = True
            self._recover_browser_process(form, record)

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
        panel.Controls.Add(_make_btn("Retry WebView2", 36, _on_retry))
        panel.Controls.Add(_make_btn("Open in External Browser", 240, _on_browser))
        panel.Controls.Add(_make_btn("Open Crash Logs", 444, _on_logs))

        form.Controls.Add(panel)
        panel.BringToFront()
        self._fallback_panel = panel
