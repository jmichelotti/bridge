# Bridge: agents test UI changes in the real window (ON-025)

Date: 2026-12-21. Status: **approved** by the operator on 2026-12-21; **amended 2026-12-21 after
Task 11: own desktop, operator's ruling** (ON-025: "Own desktop (Recommended)"). Round table
`round-table/2026-12-21-sandbox-ui-testing/` (codex-a, gpt-6-astra, effort medium) closed on
2026-12-21 by operator ruling: the fixes for the sustained objections O1, O2 and the new O9 were
accepted as written here, without a further round. Operator request, follow-ups and choices: `docs/notes/operator-notes.md`
ON-025. Evidence: `docs/spikes/sandbox-ui/`.

## Intent

When a coding agent (Claude Code, opencode, agy or any other) changes Bridge's UI, it should
check the change in the real pywebview window, not only in `--browser` mode and not by asking
the operator to look. It must be fast (seconds, not minutes), cheap (no model calls to check
the screen), and must never touch the operator's real Bridge data or get in the operator's way
on their desktop.

## Goals

1. A tracked helper that launches Bridge in a sandbox and drives it: click, type, press keys,
   read text, wait, screenshot, close. Usable from a Python script and from tests, plus a
   one-shot `look` command for a quick screenshot and text dump.
2. A small opt-in end-to-end test suite that launches the real window with the fake adapter and
   catches bugs the current suite cannot (see "End-to-end tests").
3. A Bridge launch flag that keeps test windows off-screen and unfocused (operator's choice,
   2026-12-21), with the driver starting off-screen sandboxes on a hidden desktop of their own
   (amended after Task 11, operator's ruling).
4. One AGENTS.md line telling agents to test UI changes this way.

## Non-goals

- No vision model (local or frontier) inside the helper or the tests. Measured below: page text
  and element geometry are exact and take milliseconds; screenshots are for the agent's own look.
- No Playwright, no new runtime or dev dependency (operator's choice, 2026-12-21).
- No driving of real harness turns in tests. A real-harness launch through the helper is
  possible but each one needs the operator's yes (AGENTS.md).
- No support for the folder "Browse…" native dialog: the helper avoids it.
- No change to how the operator's everyday Bridge launches.

## Anti-goals (would make this a failure even if it works)

- A debugging port open on the operator's everyday Bridge, or opened by Bridge itself.
- A test run that reads or writes `%LOCALAPPDATA%\Bridge` or shows the operator's real spend.
- A window that pops up, takes keyboard focus or flashes the taskbar while the operator works.
- A window or harness child process left running after a test, including after a crash or a
  hard kill of the test process.
- E2E scenarios that click through flows slowly without asserting anything a static test
  couldn't.

## Constraints

- Windows only; Python >=3.12,<3.14 via uv; runtime dependencies stay exactly `aiohttp`,
  `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`.
- Unit tests and the e2e suite never call Claude, opencode or agy.
- Public repo: nothing machine-specific in tracked files.

## What the spikes showed (2026-12-21)

Windows 10 Pro 19045, WebView2 runtime 159.0.4402.72, pywebview 6.2.1, aiohttp 3.14.5,
Python 3.12, Bridge at `bdc05e6`, `--fake`, scratch data folder. Scripts in
`docs/spikes/sandbox-ui/`.

| Fact | Result |
|---|---|
| `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=0` | WebView2 picks a free port and writes it to `<data-dir>\webview\EBWebView\DevToolsActivePort` (first line). No port race. Bridge's own `configure_webview_env` appends to an existing value, so the two coexist. |
| Bind address | `127.0.0.1` only (netstat). |
| Launch to `window.__bridge` present | 2.6–3.1 s (`.venv\Scripts\python.exe -m bridge.app`). |
| `Runtime.evaluate` | 1.5 ms average over 50; `document.body.innerText` 0.4 ms. |
| `Page.captureScreenshot` | PNG 255–317 ms (~86–155 KB); JPEG q70 107 ms. |
| Fake `long` turn (40 chunks) | 2.5–2.6 s, observed as `working` → `idle` on `window.__bridge.store.sessions`. |
| Real input | `Input.dispatchMouseEvent` at element centre, `Input.insertText`, `Input.dispatchKeyEvent` Enter drove the draft folder box and the composer. |
| Close via CDP `Browser.close` | Does **not** end the app (killed after 15 s). |
| Close via `WM_CLOSE` to the process's top-level window | 2.6 s, exit code 0; Bridge and its six `msedgewebview2.exe` children all gone. |
| Native folder picker | Not needed: the draft pane has a folder path box; pins can be seeded in the sandbox `settings.json`; `window.pywebview.api.pick_folder` is writable from the page, so it can be replaced by a stub that returns a path. |
| Sandbox leak | With only `--data-dir`, the statusline showed the operator's real Claude month-to-date (read from `~/.claude`). Setting `BRIDGE_CLAUDE_CONFIG_DIR` to an empty folder showed `$0.00`. |
| Off-screen (`x=y=-32000`) | Renders normally: `visibilityState` visible, rAF ~30/s, streaming turn 2.5 s, screenshot correct. |
| `focus=False` (pywebview) | The foreground window was the same when sampled before launch, after launch and after a turn (three samples, not continuous); CDP input into the test window still worked. |
| Wire frames and boot errors (`probe_ws.py`, after the review) | With `Network.enable`, every server frame is visible as `Network.webSocketFrameReceived`: `event` records carry `kind` and `turn_id` (`user_message`, `request_opened`, ...). `Runtime.enable` + `Page.reload` after attaching re-ran start-up in 0.24 s and an injected error arrived as `Runtime.exceptionThrown`. |
| Playwright (`playwright-core` 1.66.1 via Node, scratch only) | `connectOverCDP` 55 ms, evaluate 0.93 ms, screenshot 297 ms: same speed as the aiohttp driver. Not adopted (operator, 2026-12-21). |
| **Contradiction found in Task 11 (build, 2026-12-21):** `--offscreen` + `focus=False`, foreground sampled every 50 ms | The off-screen window **takes the foreground** whenever Windows' foreground lock allows a background process to (user idle beyond the lock time-out, default 200 s): 4 of 4 runs, held through a permission request and typing until close, so it would receive the operator's keystrokes. While the operator is typing, the lock protects them (2 of 2 runs passed). The steal happens inside pywebview's `BrowserForm.__init__`, before `Show()`; `SW_SHOWNOACTIVATE`, skipping pywebview's `Focus()` and disabling the window did not stop it. The earlier "unchanged" row sampled only before and after. Windows 10 Pro 19045, pywebview 6.2.1, pythonnet 3.2.1, WebView2 159.0.4402.72. |
| Giving the foreground back on activation (scratch probe) | Still stolen, handed back after 16.8 ms. |
| Own desktop: `CreateDesktopW` + `STARTUPINFO.lpDesktop` (scratch probe, user idle 855–874 s) | Ready 2.3–2.5 s; screenshot correct (0.15 s); CDP click, `insertText`, Enter, a `perm` Allow and a `long` turn (2.4 s) all work; rAF 30–33/s; the input desktop's foreground never changed; no window on the operator's desktop (no taskbar button). Graceful close needs `EnumDesktopWindows(hdesk)` (`EnumWindows` sees nothing there): exit 0 in 2.4–3.1 s, then `TerminateJobObject`; the desktop is gone after `CloseDesktop`. |
| Own desktop, built into the driver (Task 11, after the ruling) | `CreateDesktopW` refuses (error 8, "not enough memory") unless its access mask holds `DESKTOP_CREATEWINDOW`; `DESKTOP_READOBJECTS \| DESKTOP_CREATEWINDOW` is enough. The desktop acceptance test passed in its strict form with the operator idle (2 of 2 runs: every 50 ms sample was the stand-in) and with the operator active (1 of 1), and found no window of an off-screen sandbox on the operator's desktop in any run. With the tree spawned on the operator's own desktop instead, the same test found 30+ such windows and failed. |

Reading the screen, six screenshots (three clean states, three CSS breaks injected over CDP:
composer over the header, invisible text, squashed sidebar), two questions each ("permission
card visible?", "anything broken?"):

| Reader | Correct | Per check | Start-up | Cost per check |
|---|---|---|---|---|
| DOM text and geometry | exact | ~1.5 ms | none | none |
| Opus 5.5, `claude -p`, one call per image | 6/6 | 1.6–3.4 s API; ~28 s wall | ~25 s process start per call | ~$0.053 (~6,200 input tokens) |
| Haiku 5.5, same | 6/6 | 2.3–3.6 s API; ~27 s wall | same | ~$0.0015 |
| Local 35B-A3B vision model, thinking off, via the operator's local-model launcher (dsh ACP) | 11/12 (one false "broken" on a clean screen; some reasons pointed at the wrong area) | 2.3–2.6 s; 4.4–4.7 s when the agent called a tool; 13.7 s first | 12 s when already on fast disk; 206 s when first copied from slow storage | none, but holds a shared GPU |

Conclusion: no reader beats DOM assertions, and the local model is not faster than a frontier
model per check and is less accurate. Screenshots stay as a visual aid for the agent already
working.

## Approaches

- **A. Own CDP driver on aiohttp (chosen by the operator).** Full control of launch, sandbox,
  off-screen and close; no dependency; ~300–400 lines to maintain; waits are hand-written.
- **B. Own launcher plus Playwright for interaction.** Adds auto-waiting locators; same speed;
  adds a ~40 MB dev dependency with a bundled Node; launch and close still ours. Rejected.
- **C. Point an agent's own browser tools (Playwright MCP) at the port.** Claude-only, fixed at
  session start, leaves nothing repeatable. Rejected.
- **Vision model in the loop.** Rejected on the measurements above.

## Design

Revised after the stage-02 review (`round-table/2026-12-21-sandbox-ui-testing/02-review-codex-a.md`,
objections O1–O8; mapped in `03-synthesis-claude-coordinator.md`) and the stage-04 challenge
(`04-review-codex-a.md`: O1 and O2 sustained, O9 new), whose fixes the operator accepted.

### 1. Bridge changes

**`--offscreen` launch flag (O5).** `bridge --offscreen` creates the window at
`x=-32000, y=-32000` with `focus=False`; does not install the needs-you taskbar flash hook; uses
its own AppUserModelID `Bridge.Test` and skips the relaunch-command stamping, so a test window
never groups with the operator's pinned Bridge icon; and hides its taskbar button by giving the
window the `WS_EX_TOOLWINDOW` style once it exists (if that proves unsafe or ineffective, the
taskbar button stays and is listed as a known limitation in the plan's acceptance record).
Because `_set_app_id()` runs before argument parsing today, `main()` parses arguments first. Help
text says the flag is for automated tests. It opens no debugging port, does not imply `--fake`,
and is ignored with `--browser`.

*Amended after Task 11 (operator's ruling).* The flag alone does not keep focus away: pywebview's
form takes the foreground while it is built, whenever Windows' foreground lock allows (the
operator idle past the lock time-out), and keeps it until it closes. What stops that is the
driver starting off-screen sandboxes on a hidden desktop of their own (section 2, Launch). The
flag stays, belt and braces: placement, `Bridge.Test` and the tool-window style still hold, and
they still matter where a window is shown on the operator's desktop.

**Explicit boot result (O9).** `app.js` sets `window.__bridge.boot` to `{ok: true}` once its
initial server calls (sessions list, harnesses, settings) have all succeeded, and to
`{ok: false, error: "<message>"}` in its initialisation `catch`. Until then `boot` is absent. This
is the driver's readiness signal; `window.__bridge` existing is not, because it is set even after
a failed start.

**Debugging switch does not reach harness children (O4).** Every adapter builds its child
environment from `os.environ` (for example `opencode.py:_launch_env`), so a debugging switch in
`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` would reach Claude, opencode and agy children and anything
they start. Once the window has been shown (WebView2 has read its switches by then), Bridge
removes every `--remote-debugging-port`/`--remote-debugging-pipe` switch from that variable in its
own `os.environ`, dropping the variable if nothing is left. This runs on every launch, test or not.

### 2. The driver: `bridge/testkit/`

A package inside `bridge` (tests and scripts import it without path tricks), using only the
standard library, `aiohttp` and `ctypes`. No dependency changes.

**Scope of "sandboxed" (O4).** The sandbox isolates Bridge's own state (data folder, WebView2
profile, ledger, backlog, logs, Claude spend scan) and, with `--fake`, uses no real harness. It
does not isolate desktop effects: by default the driver replaces the page's native-dialog and
external-program bridges (`pywebview.api.pick_folder`, `pick_files`, `pick_markdown_files`,
`save_markdown_file`, `open_external`, `open_file`, `open_crash_log`) with stubs that record the
call and return a scripted value (`allow_desktop=True` opts out). Server-side file opening (the
`open_file` WebSocket op) is not stubbed; tests do not click file links. Folders passed in must
be inside the scratch root unless `allow_outside=True`.

**Launch** (`async with Sandbox.launch(fake=True, offscreen=True, folders=(), keep=False) as app`):

- Creates a scratch root under the system temp folder (`bridge-sandbox-*`) with `data\`,
  `work\` and `claude-empty\`, and writes `data\settings.json` with `saved_folders`. Refuses a
  data folder that resolves to `bridge.paths.data_dir()` as computed with no override.
- **Environment policy (O4):** start from the parent environment; remove every `WEBVIEW2_*`
  variable and `BRIDGE_DATA_DIR`; set `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` to exactly
  `--remote-debugging-port=0` (Bridge may append its accessibility switch); with `fake=True`,
  set `BRIDGE_CLAUDE_CONFIG_DIR` to `claude-empty\`. After start-up, verify that
  `DevToolsActivePort` appeared under this sandbox's `data\webview\` (so the profile is the
  sandbox's) and that the listening port belongs to a process in the child tree; otherwise fail.
- **Containment from creation (O2):** create a Job Object with `KILL_ON_JOB_CLOSE` (handle not
  inheritable, breakaway not allowed), then create the child
  (`sys.executable -m bridge.app --data-dir <data> [--fake] [--offscreen]`) **already inside the
  job** with `CreateProcessW` and a `PROC_THREAD_ATTRIBUTE_JOB_LIST` attribute (Windows 10+,
  `ctypes`), so there is no moment at which the child exists outside the job. If that call fails,
  nothing was created and the launch fails. Driver death closes the job handle, which kills the
  tree.
- **Own desktop when off-screen (amended after Task 11, operator's ruling):** with
  `offscreen=True` (the default) the driver starts Bridge on its own desktop. Before spawning it
  creates a hidden desktop with a unique name (`bridge-sandbox-<hex>`) in the driver's window station
  (`CreateDesktopW`, default security, handle not inheritable, access `DESKTOP_READOBJECTS |
  DESKTOP_CREATEWINDOW` only) and creates the child with `STARTUPINFO.lpDesktop` set to
  `<station>\<name>`; every descendant inherits it. Windows shows only the input desktop and
  the driver never switches to this one, so nothing of the sandbox can take the operator's
  foreground, receive their keystrokes or show a taskbar button, whether they are typing or
  idle. WebView2 renders there, and CDP screenshots and input work (spike row above). Native
  dialogs would open there too, where nobody can answer them, so the page stubs stay. The
  desktop is owned like the other resources: created after the scratch root and before the job,
  reused by `restart()`, and closed once the job is empty, on every exit path. Driver death
  closes its handle with the process; the job kills the tree, and the desktop then disappears.
  `offscreen=False` (`look --on-screen`) stays on the operator's desktop.
- **Cleanup scope (O2):** cleanup is owned from the first resource acquired (the scratch root,
  then the desktop, then the job) and runs on every exit path: failure while creating the
  desktop or the process, a readiness timeout or failed boot, failure inside the block, a failed
  `restart()`, and cancellation at any point, including during launch.
- **Transport (O7):** one receiver task per CDP connection routes responses to their pending
  call by id and every event to subscribers and a bounded buffer; on disconnect all pending calls
  fail at once; every call has a timeout. The driver enables `Runtime`, `Log`, `Network` and
  `Page`, then reloads the page (0.24 s measured) so start-up runs under observation:
  `Runtime.exceptionThrown`, `console` errors and `Log` errors from the boot onward are kept, and
  `app.errors()` returns them.
- **Ready (O9):** `document.readyState` is `complete` after the reload and
  `window.__bridge.boot.ok` is `true`. `boot.ok === false` fails the launch at once with its
  `error`. Start-up timeout 30 s. No unsolicited server broadcast is required.

**Seeing turns (O1).** The driver reads the WebSocket frames between page and server
(`Network.webSocketFrameReceived`; frames are `{"type": "event", "session", "record"}` with
`record.kind`, `record.turn_id` and the session's monotonic `record.seq`, verified). This is
Bridge's wire protocol, not internal GUI state. The driver keeps, per session, every record it
has seen indexed by `seq` and by `turn_id`, from the moment it attaches; the page re-sending old
records after a reconnect or gap only repeats `seq` values already known.

- `send(text, folder=None)`: records the session's highest `seq` seen (the boundary) **before**
  typing, submits, then waits for a `user_message` record of that session with `seq` above the
  boundary and matching text, and returns `(session_id, turn_id)`. A queued send resolves when it
  is actually dispatched. Only one unmatched send per session is allowed at a time; a second
  `send` to that session waits until the first is matched, so identical prompts cannot be
  confused.
- `wait_turn_done(turn_id)` returns the `ended` value (`normal`, `interrupted`, `failed`) of that
  turn's `turn_done`, including one that arrived before the call; a failed or interrupted turn is
  never success. `wait_request(turn_id)` does the same for `request_opened`.
- Records are never evicted for the life of the sandbox. The separate bounded buffer of other
  CDP events reports overflow as an error rather than dropping evidence silently.

**Actions and reads** (async, each with a timeout, default 10 s): `eval(js)`; `text(selector=None)`;
`exists(selector)`; `box(selector)`; `click(selector)` and `click_text(text, within=None)` (scroll
into view, require positive size and that the element is the hit target at its centre, then real
mouse press and release); `fill(selector, text)`; `type(text)`; `press(key, modifiers=())`;
`wait_until(js)`; `wait_text(text)`; `records(session_id)`; `desktop_calls()`; `screenshot(path)`;
`restart()`; `close()`.

**Restart (O8):** `app.restart()` closes Bridge as below, keeps the scratch root, deletes the
stale `DevToolsActivePort`, launches again on the same `data\` and `work\` in a new job,
reconnects, and re-runs readiness. Final cleanup is unchanged.

**Failure artefacts (O2):** an exception inside the `async with` block triggers best-effort
capture (screenshot, page text, errors, frames tail, Bridge stderr log path) under a 5 s total
deadline, then cleanup always runs. Paths go into the re-raised exception's message and the
scratch root is kept.

**Close (O2):** in a `finally` that also runs on cancellation: `WM_CLOSE` to every visible
top-level window of the child tree (on the sandbox's own desktop, found with
`EnumDesktopWindows`, since `EnumWindows` sees only the caller's desktop), wait up to 15 s for
exit, then `TerminateJobObject`, then confirm no process of the job is alive
(`QueryInformationJobObject` process list) and fail loudly if one is, then `CloseDesktop`. The
scratch root is deleted unless `keep=True` or the block failed.

### 3. One-shot command: `python -m bridge.testkit look` (O3)

The step-by-step supervisor CLI of the first draft is **dropped** from this version: it needed
its own IPC, identity checks and an idle lease, and a forgotten sandbox could outlive the
agent's shell. Instead:

- Multi-step checks are short scripts using the library; the whole lifecycle lives in one
  process, so cleanup is the library's. Re-running a script costs one launch (~3 s).
- `python -m bridge.testkit look [--real] [--folder P] [--send TEXT] [--out DIR]` launches, waits
  until ready, optionally sends one message and waits for its turn, writes `screen.png`,
  `text.txt` and `errors.json` to `--out`, closes, and prints their paths as JSON. `--real` drops
  `--fake` and prints that a harness turn needs the operator's yes.

### 4. End-to-end tests: `tests/e2e/`

- Marker `e2e`, registered in `pyproject.toml`, with `addopts = "-m 'not e2e'"` so
  `uv run pytest -q` is unchanged; run with `uv run pytest -m e2e`. Off Windows or without the
  WebView2 runtime they are reported as skipped with a reason, never as passed.
- One module-scoped sandbox (fake, off-screen). Each test starts its own session in a fresh pane
  and closes that pane afterwards; after each test the fixture asserts `app.errors()` gained
  nothing and resets the layout (O6).
- Scenarios and what each asserts (O6):
  1. **Boot:** no errors from the reload onward; sidebar, harness picker and statusline present
     with positive size.
  2. **Streaming:** `long` produces at least two `text` records before `turn_done`, the DOM shows
     partial text (a chunk below 40 without `chunk 40`) before the end, then `chunk 40`,
     `ended == "normal"`, and the statusline session cost appears.
  3. **Fast turn:** a plain message's turn ends `normal` and the reply renders (catches races the
     slow path hides).
  4. **Permission:** `perm` opens a card; Allow yields "Ran `git push origin main` successfully.";
     a second `perm` with Deny yields "Denied `git push origin main`."; both cards close.
  5. **Question:** `question` shows choices; the chosen answer appears in the transcript.
  6. **Interrupt, Stop and failure:** interrupting `long` ends `interrupted`; Stop ends the
     session; `crash` shows the error and the session's failed state.
  7. **Layout geometry at 1, 2 and 3 panes:** every pane and composer has positive size, lies
     inside the viewport, and the composer textarea is the hit target at its centre; sidebar and
     main area rectangles do not intersect.
  8. **Restart:** `app.restart()`; the session is listed and its history shows.
- Sensitivity filter: the plan names, for each scenario, a deliberate break aimed at it and shows
  the scenario failing under that break. A scenario is dropped only if no targeted break makes
  it fail; overlapping coverage between scenarios is kept.
- Time budget: the whole set within 45 s on this machine; any single scenario over 10 s needs a
  reason in the plan.

### 5. AGENTS.md

One line under "How to work": test UI changes in the real window with `bridge.testkit`
(sandboxed, off-screen, `--fake` unless the operator says yes to a real harness), assert on page
text, wire records and geometry, use screenshots only to look, and run `uv run pytest -m e2e`
before committing a UI change and at each milestone.

### 6. Safety and acceptance

- Only the driver sets the debugging switch, only for its own child, and Bridge strips it from
  its environment once shown, so harness children do not inherit it. The port binds `127.0.0.1`
  (verified) and lives only as long as the test window. Residual risk: during that window a local
  process of the same user can drive the sandboxed window; accepted against fake, sandboxed data.
- Acceptance checks recorded in the plan, run on this machine (Windows 10 Pro 19045):
  - containment: a harmless child-and-grandchild tree and the real WebView2 tree are both gone
    after the driver is killed hard mid-session, and after an exception inside the block;
  - not in the way: with a second, on-screen sandbox standing in for the everyday window, the
    foreground window is sampled every 50 ms through launch, a permission request, typing, close
    and a hard kill, and never changes; the test window has no taskbar button (or the limitation
    is recorded) and does not group with the pinned icon. *Amended after Task 11:* whether or
    not Windows lets the stand-in come to the front (the operator may be busy), no sample is an
    off-screen sandbox's window, the operator's desktop holds no window of an off-screen sandbox
    at any point, the test window is on its own desktop, and each sandbox's desktop is gone after
    its close or hard kill; when the stand-in is in front, every sample is the stand-in;
  - the debugging switch is absent from the environment Bridge passes to a child after the window
    is shown.
  - failure injection (O2): each exit path in "Cleanup scope" (process-creation failure, boot
    failure, readiness timeout, failure in the block, failed restart, cancellation during launch)
    leaves no process of the job alive and keeps the scratch root;
  - turn tracking (O1): the same prompt sent twice, a replay after a page reload, an immediate
    turn and a queued turn are each matched to the right `turn_id`;
  - readiness (O9): an empty sandbox becomes ready, and a refused initial server call yields
    `boot.ok === false` and a fast, explained launch failure.
- **Not checked:** Windows 11 behaviour. AGENTS.md targets Windows 11 and this machine is
  Windows 10; the plan gives the operator a one-command acceptance run for the work machine.
  Real-harness cleanup is checked only with harmless stand-in children.

## Left to the builder

- Module layout inside `bridge/testkit/`, internal names, JSON shapes printed by the CLI.
- Whether hiding the off-screen window's taskbar button is a one-line, safe change; if not,
  leave the button.
- Unit tests for the driver against a fake CDP endpoint (aiohttp test server): response/event
  routing and disconnect, waits, turn tracking from frames, failure artefacts with their
  deadline, environment policy, and refusal of the real data folder.
