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

## Incident: the window stays dead after Remote Desktop disconnects (2026-12-23, ON-040)

### Symptoms
- The operator came back over Remote Desktop at 18:43 and found a dead Bridge window. The Python service and all chats had kept running behind it; a turn went on until 17:27.
- Remote Desktop had disconnected at 14:32.

### What happened
- `crashes.jsonl`: `GpuProcessExited` (34) at 14:32:11 and 14:32:14, then `BrowserProcessExited` `STATUS_BREAKPOINT` at 14:32:31. The one minidump says `GPU process isn't usable. Goodbye.` (`gpu_data_manager_impl_private.cc`): Chromium had
  used up every way of drawing, because each connecting and disconnecting of Remote Desktop costs the graphics process, and then ends itself on purpose.
- Bridge asked for a new engine in the same second. `CoreWebView2InitializationCompleted` came back with `0x8007139F` (`ERROR_INVALID_STATE`), and nothing in `WebViewGuard` reacted to that: no second try, no panel, no log line. Why that one did not
  start is not known. There is no second minidump. In a test window the same crash, brought about in the same way, was healed within half a second.
- `crashes.jsonl` said `recovered_browser: true`, which meant only "it was the browser process" and was written before anything had been tried. It misled the first reading of this incident.
- Closing took ten seconds, because the chats were stopped one after the other. The operator started Bridge again after one. For nine seconds two Bridges had the same chat logs open, and one chat got two records with the same number.

### Reproduced
- The crash itself: `CoreWebView2.Navigate("edge://inducebrowsercrashforrealz")` from the UI thread, or `Browser.crash` over the browser's debugging address. The way there: `edge://gpucrash` five or six times.
- The start that fails: a second WebView2 control on the same user-data folder with other `AdditionalBrowserArguments`, opened first. The next one gets `0x8007139F` until the first is gone. With the code of that day the window then stayed dead for good.
- The overlap: close a Bridge with three idle Claude chats and start another one at the same moment. Before: the old one was gone after 18 s, the new one read the chats after 3.5 s, and each chat got a record number twice. After: it waits, and none.

### Fixes Implemented
1. **Bridge goes on trying (`bridge/webview_guard.py`).** An engine that dies is replaced at once, three times in a row. After that, and whenever one does not start or does not answer within 30 s (the window's first one: 60 s), Bridge waits 2, 5,
   10, 30 and 60 seconds and then 5 minutes between the tries, until one has run for ten minutes. Meanwhile the window shows a plain Windows panel that says so, with **Try now**. While the session has no screen (Remote Desktop disconnected) it
   stops after the sixth try, because each can leave a minidump of 9 MB, and tries at once when somebody is back. This replaces "the automatic restarts were paused" after three crashes in 30 s, which an engine that lives 12 s each time never
   reached: it would have been started 300 times an hour.
2. **The window's first engine is covered too.** pywebview asks for it while it makes the window, and a failure can be told right there, before anybody listens. So Bridge asks once more after it has begun to listen; WebView2 then says it again.
3. **A new engine waits until the old process has ended**, up to 3 s, as **Restart Display Engine** already did.
4. **The page about the crash goes back to Bridge by itself** after 4 s if the engine had been running for a minute or more. Any click or key keeps it.
5. **The log tells the end of the story:** `EngineDidNotStart` with the reason, and `EngineIsBack` with the number of tries. `recovered_browser` is gone.
6. **What is typed and not sent is kept** by the Python process and in `unsent.json` (`bridge/unsent.py`, `gui/js/unsent.js`), so a new engine, another chat in the pane, and a restart of Bridge do not lose it. A chat that is open in two panes or
   pages has one text. The box for a new chat has an id of its own that goes with its pane; after a restart every such text gets a box again. A first message that could not go out waits in the box of its chat. Attached files and pictures are not kept.
7. **One Bridge for one data folder (`bridge/one_bridge.py`).** It holds a lock from before it reads the chats until the last one is closed. Whoever starts another one gets the window of the first; if that has none, because it is closing or not there
   yet, the new one waits. The chats are stopped side by side, which takes half the time.

### Not covered
- A Bridge that was started with `--browser` has no window to show, and one whose window hangs is not counted as open. A second start waits 30 s for it and then goes on beside it, as before there was a lock.
- The graphics chip after Remote Desktop reconnects: done two days later, see the next incident.

## Incident: the window is broken after going from one computer to another over Remote Desktop (2026-12-25, ON-045, ON-041)

### Symptoms
- The operator disconnected on one computer at 11:59 and connected with their phone at 12:22. Bridge's window was broken, and they started Bridge again 33 s later, which stopped the chats that were running. On 2026-12-24 they had done the same after 56 s.

### What happened
- **Windows' own window manager crashes.** Its application log has `dwm.exe` with `0xe0464645` ("Application Error" 1000) some seconds after a disconnect, and once more ("Dwminit", restart count 1) 1 to 2 s after the next connect. From 2026-12-19 to 25 that
  happened at 7 of 44 disconnects, all of them from the same computer; where the next connect came from made no difference.
- **Bridge's window loses its graphics each time.** All 32 failures in `crashes.jsonl` from these days came 1 to 27 s after such a crash, and none without one: three to five `GpuProcessExited` (34) after a disconnect and one more after the connect.
- **After the third in a row Chromium gives up the graphics chip** (`--use-gl=disabled`) for as long as the engine runs. The page is drawn the same way then, as pictures of it show. What exactly was broken on the screen was not recorded. Starting Bridge again cured it.

### Reproduced
- Only the losses: `Browser.crashGpuProcess` over the browser's debugging address, three times. The crash of `dwm.exe` cannot be brought about at will, so **that a fresh engine alone cures the window is not shown yet**. If it does not, the next step is to renew the whole window.

### Fix Implemented
- **The window gets a fresh engine by itself (`WebViewGuard._watch_graphics`).** After a loss Bridge waits until somebody is connected and nothing more was lost for 5 s, counted from the connect too, because Windows' second crash comes up to 3 s after it. Then it
  does what **Restart Display Engine** does: the page loads anew and the chats go on. The chip is in use again (seen in the graphics process's own start and libraries).
- **When.** After a connect over Remote Desktop one loss is enough, once for each connect. Windows itself says when that was, so another computer that takes over within a second counts too. At the PC itself, and for a second time after the same connect, only the third loss within an hour counts, and
  then one fresh engine is given in ten minutes.
- **Nothing is thrown away without a question.** The page says what it would lose (`gui/js/losable.js`): an attached file or picture, an open dialog, an answer or note typed into a card, a line typed in the backlog, also in a pane or view that is not shown at the moment. Then a bar of Windows' own above the page says so and has a
  button, **Renew the window**; it is no part of the page, which may not be drawn any more. As soon as nothing would be lost, the window is renewed without the button. Typing and a message on its way are waited for up to 30 s before the bar comes. An open dialog of Windows, such as the one
  to pick a file, is waited for. Texts in the message boxes are kept by Bridge anyway (ON-040); what was typed in the last half second may be missing.
- After a renewal the keyboard belongs to nothing until a click. Otherwise a digit meant for a message box could answer a card in the page that has just loaded.
- `crashes.jsonl` says `RenewalWaits` with what would be lost, `EngineReplaced` with the number of losses, and `EngineIsBack`.
- A fresh reviewer read it twice and found nine things, among them that it waited without end behind an open dialog that nobody could see. All of them were changed, and all but the one on the keyboard have a test.

### Not covered
- Why `dwm.exe` crashes. This kind began on 2026-12-19, after the PC had been running for eight weeks. Worth trying, in this order: restart the PC; a newer driver for the graphics chip; the Windows policy "Use WDDM graphics display driver for Remote Desktop
  Connections" set to Disabled, which helped others with trouble after a disconnect but makes remote sessions less smooth. The policy needs an administrator.
- Lost at a renewal and not asked about: the place a chat was scrolled to, open menus, and a folder typed into a new chat's header.
