# Bridge: agents test UI changes in the real window (ON-025)

Date: 2026-12-21. Status: **draft**, under round table
`round-table/2026-12-21-sandbox-ui-testing/` (codex-a, gpt-6-astra, effort medium) before the
operator approves it. Operator request, follow-ups and choices: `docs/notes/operator-notes.md`
ON-025. Evidence: `docs/spikes/sandbox-ui/`.

## Intent

When a coding agent (Claude Code, opencode, agy or any other) changes Bridge's UI, it should
check the change in the real pywebview window, not only in `--browser` mode and not by asking
the operator to look. It must be fast (seconds, not minutes), cheap (no model calls to check
the screen), and must never touch the operator's real Bridge data or get in the operator's way
on their desktop.

## Goals

1. A tracked helper that launches Bridge in a sandbox and drives it: click, type, press keys,
   read text, wait, screenshot, close. Usable from a Python script, from tests, and from the
   shell one command at a time.
2. A small opt-in end-to-end test suite that launches the real window with the fake adapter and
   catches bugs the current suite cannot (see "End-to-end tests").
3. A Bridge launch flag that keeps test windows off-screen and unfocused (operator's choice,
   2026-12-21).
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
- A window or harness child process left running after a test, including after a crash.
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
| `focus=False` (pywebview) | The operator's foreground window stayed in front for the whole run; CDP input into the test window still worked. |
| Playwright (`playwright-core` 1.66.1 via Node, scratch only) | `connectOverCDP` 55 ms, evaluate 0.93 ms, screenshot 297 ms: same speed as the aiohttp driver. Not adopted (operator, 2026-12-21). |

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

### 1. `--offscreen` launch flag (Bridge)

`bridge --offscreen` creates the window at `x=-32000, y=-32000` with `focus=False`, and does
not install the needs-you taskbar flash hook. Help text says it is for automated tests.
Nothing else changes: it does not open a debugging port, does not imply `--fake`, and is
ignored with `--browser`.

### 2. The driver: `bridge/testkit/`

A package inside `bridge` (so tests and scripts import it without path tricks), using only
the standard library, `aiohttp` and `ctypes`.

**Launch** (`async with Sandbox.launch(fake=True, offscreen=True, folders=(), keep=False) as app`):

- Creates a scratch root under the system temp folder (`bridge-sandbox-*`) with `data\`,
  `work\` and `claude-empty\`. Writes `data\settings.json` with `saved_folders` for
  `work\` plus any `folders` given. Refuses to run if the data folder resolves to
  `bridge.paths.data_dir()` with no override (the operator's real data).
- Child environment: the parent's, plus `--remote-debugging-port=0` appended to
  `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`, `BRIDGE_DATA_DIR` removed, and
  `BRIDGE_CLAUDE_CONFIG_DIR` set to `claude-empty\` when `fake=True`.
- Command: `sys.executable -m bridge.app --data-dir <data> [--fake] [--offscreen]`, started
  inside a Job Object owned by the driver with `KILL_ON_JOB_CLOSE`, so the whole tree dies if
  the driver process dies.
- Waits for `DevToolsActivePort`, picks the `page` target whose URL is Bridge's
  `http://127.0.0.1:<port>/?token=…`, connects, and waits until `window.__bridge` exists and
  the harness list has loaded. Start-up timeout 30 s.
- Subscribes to `Runtime.exceptionThrown` and `console` errors from the start; `app.errors()`
  returns them.

**Actions and reads** (all async, all with a timeout, default 10 s):

`eval(js)`; `text(selector=None)`; `exists(selector)`; `box(selector)` (bounding rect);
`click(selector)` and `click_text(text, within=None)` (scroll into view, check the element is
visible and is the hit target at its centre, then real mouse press and release);
`fill(selector, text)` (click, select all, insert text); `type(text)`; `press(key, modifiers=())`;
`wait_until(js)`; `wait_text(text)`; `sessions()`; `wait_state(session_id, state)`;
`send(text, folder=None)` (types into the focused pane's composer, or starts a draft in
`folder`, and returns the session id); `wait_turn_done(session_id)`; `stub_picker(paths)`;
`screenshot(path)`; `close()`.

`wait_turn_done` must not miss a turn that finishes before the first poll: it records a
per-session turn marker before sending (for example the count of completed turns in
`window.__bridge.store.logs`, or `last_active_at`) and waits for it to advance with the
session no longer `working`.

**Failure artefacts:** any timeout or exception inside the `async with` block saves a
screenshot, the page text, the collected JS errors and the path of Bridge's stderr log into
the scratch root, keeps the scratch root, and puts those paths in the exception message.

**Close:** `WM_CLOSE` to every visible top-level window of the Bridge process tree, wait up to
15 s for exit, then terminate the job. Then confirm no process of the tree is alive. The
scratch root is deleted unless `keep=True` or the block failed.

### 3. One-off checks from the shell: `python -m bridge.testkit`

For agents that want to poke step by step:

- `launch [--real] [--folder P]... [--on-screen]` starts a small supervisor process that owns
  the job and the window, writes a handle file (`<scratch>\handle.json`: port, pids, paths), and
  prints the handle path as JSON. The supervisor closes the window on `close`, or by itself
  after 15 minutes without a command, so a forgotten sandbox does not linger.
- `click`, `click-text`, `fill`, `type`, `press`, `text`, `eval`, `wait-text`, `wait-idle`,
  `shot`, `errors`, each with `--handle <path>`: connect, act, print JSON, disconnect.
- `close --handle <path>`, `list`, `close --all` (only sandboxes started by this tool, found by
  their handle files).
- `--real` (no `--fake`) prints a reminder that a harness turn needs the operator's yes.

For anything longer than a few steps, agents write a scratch script with the library (one
command, guaranteed close).

### 4. End-to-end tests: `tests/e2e/`

- Marker `e2e`, registered in `pyproject.toml`, with `addopts = "-m 'not e2e'"` so
  `uv run pytest -q` is unchanged; run with `uv run pytest -m e2e`. Skipped with a reason off
  Windows or without the WebView2 runtime.
- One module-scoped sandbox (fake, off-screen); each test starts its own session.
- Candidate scenarios; each is kept only if the plan's deliberate break makes it fail while the
  existing suite still passes:
  1. Boot: no JS errors; sidebar, harness picker and statusline present.
  2. Streaming turn: `long` streams to `chunk 40`, the session returns to idle, the statusline
     session cost appears.
  3. Permission card: `perm` shows the card; Allow and Deny each resolve it and the turn ends.
  4. Question card: `question` shows choices; answering ends the turn.
  5. Interrupt and Stop: interrupting `long` ends the turn as interrupted; Stop ends the session.
  6. Layout geometry at 1, 2 and 3 panes: every pane wider than a minimum, the composer inside
     the viewport, sidebar and main area not overlapping.
  7. Restart: close and relaunch on the same data folder; the session is listed and its history
     shows.
- Time budget for the whole set: 45 s on this machine; any single scenario over 10 s needs a
  reason in the plan.

### 5. AGENTS.md

One line under "How to work": test UI changes in the real window with `bridge.testkit`
(sandboxed, off-screen, `--fake` unless the operator says yes to a real harness), assert on
page text and geometry, use screenshots only to look, and run `uv run pytest -m e2e` before
committing a UI change and at each milestone.

### 6. Safety

- Only the driver sets the debugging-port variable, and only for its own child. Bridge never
  opens the port, and `--offscreen` does not either.
- The port binds `127.0.0.1` and lives only as long as the test window. Residual risk: during
  that window any local process of the same user can drive it, which against sandboxed fake
  data is accepted (local same-user processes can already do more).
- The driver refuses the operator's real data folder and isolates the Claude data folder in
  fake mode.

## Left to the builder

- Module layout inside `bridge/testkit/`, internal names, JSON shapes printed by the CLI.
- The exact turn marker used by `wait_turn_done`, provided it cannot miss a fast turn.
- Whether hiding the off-screen window's taskbar button is a one-line, safe change; if not,
  leave the button.
- Unit tests for the driver against a fake CDP endpoint (aiohttp test server) for launch
  parsing, waits, failure artefacts and refusal of the real data folder.
