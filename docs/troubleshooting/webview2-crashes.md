# WebView2 Crash Investigation & Mitigations

## Incident: `RESULT_CODE_KILLED_BAD_MESSAGE` + Black Screen (2026-12-11)

### Symptoms
- Repeated Edge WebView2 generic error page (**"This page is having a problem"**, including `RESULT_CODE_KILLED_BAD_MESSAGE`) during an active coding session with several file edits; clicking **Retry** reloaded Bridge briefly before crashing again.
- After 5 renderer crashes in ~6 minutes, the Bridge window went **completely black** (`#020305`) and stopped responding to retries, while the Python service and active `agy` session kept running cleanly until the window was closed.

### Forensic Findings (from WebView2 Crashpad minidumps)
- **Runtime:** Microsoft Edge WebView2 Runtime `158.0.4370.61` (Chromium `158.0.8127.108`), Win64, `pywebview` WinForms (`edgechromium`) backend.
- **Trigger:**
  1. Windows UI Automation (`uiautomationcore.dll` / `OLEACC.dll`) activated Chromium's full renderer accessibility sync (`ax_mode = kNativeAPIs | kWebContents`).
  2. When a 488-line file (`bridge/server.py`) was edited to 515 lines, `diff.js` checked `m * n > 250000` (`488 * 515 = 251,320`) *before* trimming unchanged prefix/suffix lines, causing it to emit all 1,003 lines (`~5,000` DOM nodes) inside an auto-expanded `<details open>` block—stacked on top of multiple other auto-expanded diffs and eagerly mounted 40 KB tool outputs inside closed `<details>` elements.
  3. Replaying the 727 KB session log rebuilt that huge DOM on every Retry, triggering three distinct Edge/Chromium 158 accessibility crashes:
     - **Renderer access violations (`0xc0000005`):** NULL+`0x18` and NULL reads in `msedge.dll` (`ptype = renderer`, `ax_mode = kNativeAPIs | kWebContents`).
     - **`RESULT_CODE_KILLED_BAD_MESSAGE` (exit code `3`, `bad_message_reason = 123`):**
       ```
       Validation failed for blink.mojom.RenderAccessibilityHost [VALIDATION_ERROR_UNEXPECTED_ARRAY_HEADER]
       ```
       (Method `0` = `HandleAXEvents`; browser heap adjacent to the message contained UTF-16 lines from Bridge's open diff DOM. When the renderer died abruptly, Python's Windows `ProactorEventLoop` also logged a harmless `ConnectionResetError [WinError 10054]` in `_ProactorBasePipeTransport._call_connection_lost()`.)
     - **Browser process fatal crash (`0x80000003`, `ptype = browser`):**
       ```
       FATAL:raw_hash_set.h:1742] NOTREACHED hit. operator-> called on end() iterator.
       ```
       Because `CoreWebView2` was destroyed (`None`) and `pywebview` had no `BrowserProcessExited` recovery handler, the WinForms host painted only its `#020305` background (black screen) and logged `'NoneType' object has no attribute 'BrowserProcessId'` during `clear_user_data()` on close.

### Fixes Implemented
1. **Compact diff & lazy tool DOM (`bridge/gui/js/diff.js`, `bridge/gui/js/chat.js`):**
   - `diff.js` trims identical prefix/suffix lines before running LCS or the quadratic guard, caches normalized hunks via `WeakMap`, and caps initial diff rendering to `160` lines with an on-demand **Show full diff** button.
   - `chat.js` only auto-expands diffs with `<= 120` changed lines and lazily mounts/unmounts `<details class="tool-row">` bodies only while open, eliminating hundreds of kilobytes of closed tool output from the live DOM and accessibility tree.
2. **Custom Bridge crash screen, automatic black-screen recovery & logging (`bridge/webview_guard.py`, `bridge/app.py`):**
   - Hooks `CoreWebView2.ProcessFailed` on the WinForms UI thread.
   - Records every WebView2 crash (`ProcessFailedKind`, `Reason`, decoded `ExitCode`, module, timestamp) to `%LOCALAPPDATA%\Bridge\logs\crashes.jsonl` and stderr.
   - Replaces Edge's generic error page on `RenderProcessExited` / `FrameRenderProcessExited` with a **Bridge-themed recovery screen** offering **Reload Bridge**, **Open in External Browser**, **Open Crash Log**, and **Copy Details**.
   - On `BrowserProcessExited`, disposes and recreates the WinForms `WebView2` control automatically instead of leaving a black screen (protected by a 3-restarts-per-30s circuit breaker with a native WinForms fallback panel).
   - Configures a dedicated WebView2 user-data folder at `%LOCALAPPDATA%\Bridge\webview` (`private_mode=False`), stopping `%TEMP%\tmp*` folder leaks and keeping Crashpad minidumps in `%LOCALAPPDATA%\Bridge\webview\EBWebView\Crashpad\reports`.
3. **Opt-in WebView2 accessibility workaround (superseded by default-on below):**
   - Initially added `bridge --disable-webview-accessibility` / `BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY=1` as an opt-in switch passing `--disable-renderer-accessibility` to WebView2.

## Incident: Recurring `RenderProcessExited` `0xC0000005` Under Normal Streaming (2026-12-11 22:12 & 22:16)

### Symptoms
- Even with compact diffs (`diff.js`) and lazy `<details class="tool-row">` DOM mounting in place, an active Bridge session (`bridge_20261211-220307.log`) hit `RenderProcessExited` (`Reason: Crashed`, `STATUS_ACCESS_VIOLATION (0xC0000005)`) twice in ~4 minutes (`2026-12-11T22:12:20` and `2026-12-11T22:16:39`).
- `WebViewGuard` caught both crashes cleanly, logged them to `%LOCALAPPDATA%\Bridge\logs\crashes.jsonl`, and displayed Bridge's recovery screen while keeping the Python backend and running agent sessions alive.
- Clicking **Reload Bridge** reconnected inside the same running `msedgewebview2.exe` browser process (`--renderer-client-id=5` -> `17` -> `23`), so renderer accessibility stayed active and crashed again ~4 minutes later.

### Forensic Findings (from Crashpad minidumps & PE RVA resolution)
- **Minidumps inspected:**
  - `b2d6254e-adba-47d4-b0ec-f229b7812bbd.dmp` (`22:12:20`, `pid = 31484`, `--renderer-client-id=5`)
  - `50084e50-ddcc-48d4-a40e-d01c6f53d768.dmp` (`22:16:39`, `pid = 26928`, `--renderer-client-id=17`)
- **Same upstream Edge WebView2 `158.0.4370.61` (Chromium `158.0.8127.108`) accessibility bug:**
  - Both dumps recorded `ptype = renderer`, `ax_mode = kNativeAPIs | kWebContents`, `exception_code = 0xc0000005`, and identical call stacks in `msedge.dll` (`158.0.4370.61`):
    1. `msedge.dll+0xc3a359d` (`Accessibility.Performance.SerializeLifecycleStage`)
    2. `msedge.dll+0xb60fa80` (`RenderAccessibilityImpl::SendPendingAccessibilityEvents`)
    3. `msedge.dll+0xb6038c9` (`blink.mojom.RenderAccessibilityHost`)
    4. `msedge.dll+0x1bf1723..0x1bf262d` / `+0x458bf79` — Mojo serialization loop copying `0x200` 32-bit integers into a Mojo buffer from an invalid pointer (`READ` at `0x0000005800001e7e` at `msedge.dll+0x1bf262d` in dump 1; `READ` at `0x0000000000000000` at `msedge.dll+0x458bf79` in dump 2).
  - Neither crash ran with `--disable-renderer-accessibility` (it was opt-in and not set in `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`).
- **`text_select=True`, `app.py`, and `webview_guard.py` ruled out:**
  - `pywebview`'s `text_select=True` (commit `e306a13`, `22:11:48`) only skips injecting `body { user-select: none; cursor: default; }` in `webview/js/customize.js`; it does not touch WebView2 flags or UI Automation, and the crashed Bridge process launched at `22:03:07` before `e306a13` existed.
- **Empirical WebView2 argument propagation check (`158.0.4370.61`):**
  - Setting `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--disable-renderer-accessibility"` cleanly appends `--disable-renderer-accessibility` onto the `msedgewebview2.exe` browser process alongside `pywebview`'s `--allow-file-access-from-files --disable-features=ElasticOverscroll`.
  - Disposing the WinForms `WebView2` control, waiting for `CoreWebView2.BrowserProcessId` to exit, updating `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`, and creating a fresh `EdgeChrome` control spawns a new `msedgewebview2.exe` browser process with the new flags in-place without interrupting the Python service or active coding sessions.

### Fixes Implemented
1. **Disable WebView2 renderer accessibility by default (`bridge/webview_guard.py`, `bridge/app.py`):**
   - `configure_webview_env()` now applies `--disable-renderer-accessibility` by default to prevent Edge WebView2 `158.0.4370.61` `RenderAccessibilityHost` crashes out of the box.
   - Users who require Windows UI Automation / screen-reader support inside Bridge can opt back in via `bridge --enable-webview-accessibility`, `BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY=1`, or `BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY=0` (or run `bridge --browser` in a standalone browser). The legacy `--disable-webview-accessibility` flag remains accepted for backwards compatibility.
   - Precedence: explicit CLI flags (`--disable-webview-accessibility` / `--enable-webview-accessibility`) > `BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY` > `BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY` > persisted `%LOCALAPPDATA%\Bridge\webview_guard.json` crash fallback > default (`disabled`).
2. **Crash-triggered persistence, richer diagnostics, and live engine restart (`bridge/webview_guard.py`, `bridge/app.py`):**
   - `CrashRecord` and `crashes.jsonl` now also record `runtime_version` (`CoreWebView2.Environment.BrowserVersionString`) and `accessibility_disabled` so future crash reports immediately distinguish accessibility vs. non-accessibility failures.
   - If a user opts into renderer accessibility and still hits an accessibility-signature crash (`0xC0000005`, `RESULT_CODE_KILLED_BAD_MESSAGE`, `STATUS_BREAKPOINT`), `WebViewGuard` automatically persists `{"disable_accessibility": true}` to `%LOCALAPPDATA%\Bridge\webview_guard.json` and promotes **Restart Engine (Safe Mode)** on the recovery screen.
   - Added **Restart Display Engine** / **Restart Engine (Safe Mode)** (`window.pywebview.api.restart_webview`) which disposes the old `WebView2` control, waits cleanly for the old `msedgewebview2.exe` browser process to exit, and instantiates a fresh `EdgeChrome` pointing back to Bridge without killing active `claude` or `agy` sessions.
   - Fixed `WebViewGuard` control/core ID tracking to discard disposed WebView2/CoreWebView2 IDs so Python `id()` reuse cannot skip re-attaching `ProcessFailed` after an engine restart.
