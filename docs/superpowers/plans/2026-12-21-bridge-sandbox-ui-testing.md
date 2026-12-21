# Bridge Sandbox UI Testing Implementation Plan (ON-025)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Read `AGENTS.md` and the spec below first. Steps use checkbox (`- [ ]`) syntax: tick each one in this file as it is finished and commit this plan file with each task. Stop at the end of each Milestone (1–4) with a short report for operator review before starting the next, unless the operator has waived a stop in chat (see "Operator pre-approvals": waived for this plan).

**Goal:** Let any coding agent launch the real Bridge window in a sandbox, off-screen, drive it over the Chrome DevTools Protocol, check it by page text, wire records and geometry, and always clean up; plus an opt-in end-to-end suite that catches GUI/server regressions the current suite cannot.

**Architecture:** Two small Bridge changes (`--offscreen`, and an explicit `window.__bridge.boot` result plus stripping the debugging switch from Bridge's own environment). A new `bridge/testkit/` package in four layers: `winjob.py` (process tree created inside a kill-on-close Job Object), `cdp.py` (one CDP WebSocket with response/event routing), `wire.py` (Bridge's own WebSocket frames, indexed by session `seq` and `turn_id`), and `sandbox.py` (scratch folders, environment policy, launch, readiness, actions, failure artefacts, restart, close). `__main__.py` adds the one-shot `look` command. `tests/e2e/` holds the scenarios (marker `e2e`) and the lifecycle acceptance checks (marker `e2e_acceptance`).

**Tech Stack:** Python >=3.12,<3.14, uv, aiohttp, pywebview >=5.3 (WebView2), `ctypes` (kernel32/user32), pytest; no-build ES-module GUI.

**Spec:** `docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md` (approved 2026-12-21; round table `round-table/2026-12-21-sandbox-ui-testing/`, closed). Spikes: `docs/spikes/sandbox-ui/` (reference only; `probe2.py`, `probe_ws.py` and `probe_focus.py` show working CDP calls).

## Operator pre-approvals

Given in chat on 2026-12-21 (verbatim in ON-025). They apply to this plan only:
- **Execution:** subagent-driven (superpowers:subagent-driven-development): a fresh implementer
  and a fresh reviewer per task, then a whole-branch review.
- **Milestone stops:** waived for all milestones, overriding AGENTS.md's per-milestone stop for
  this plan only. Keep working unless something truly needs the operator: a test that fails and
  cannot be fixed within the plan, a live check that contradicts the spec, a fixed name or shape
  that cannot work as written, or anything outside these approvals. Still run the full suite at
  each milestone boundary and note the result in the next task's commit body.
- **Live checks:** the Task 11 Step 5 real Claude turn is approved, and so is any other live
  check this plan needs. Read this within AGENTS.md: fake adapter first; real harness turns only
  where a step needs them, small, in a scratch folder outside this repo; agy is not installed on
  this machine and is not used.
- **Push:** only after the operator signs off on the final report.

## Global Constraints

- Windows only. Python >=3.12,<3.14. Runtime dependencies stay exactly `aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`; no new dev dependency (no Playwright, no pytest plugins).
- Unit tests and e2e tests never call Claude, opencode or agy; e2e uses `--fake` only. A real-harness launch needs the operator's yes with the number of turns stated (Task 11 Gate).
- The driver never reads or writes `%LOCALAPPDATA%\Bridge`; tests use temp folders.
- Only the driver sets `--remote-debugging-port=0`, only in its own child's environment. Bridge never opens a debugging port by itself; `--offscreen` does not.
- `--offscreen`: window at `x=-32000, y=-32000`, `focus=False`, no needs-you flash hook, AppUserModelID `Bridge.Test`, no relaunch stamping, `WS_EX_TOOLWINDOW` (or a recorded limitation).
- Assertions use page text, wire records and geometry; screenshots are artefacts only. No vision model anywhere.
- Default `uv run pytest -q` excludes markers `e2e` and `e2e_acceptance`. The `e2e` scenario set runs within 45 s on this machine; a scenario over 10 s needs a reason written beside it.
- Public repo: no machine names, hostnames, user paths or private endpoints in tracked files.
- Test first. Run the tests covering each change; `uv run pytest -q` once per milestone. Commit per task, imperative title, reference ON-025, never push (push only after the operator signs off).
- Known Windows-10 hangs, deselect when running the full suite here: `tests/test_manager.py::test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title` and `tests/test_claude_titles.py::test_recover_after_restart_backfills_existing_claude_titles_idempotently` (ON-024 notes).

## Review Focus

1. **A native JS dialog in the page** (`confirm()` from the in-pane Stop button while a turn is working, ON-004; any `alert`/`prompt`) freezes every CDP call until a human answers. Expected: the driver replaces `window.confirm/alert/prompt` with recording stubs (`confirm` returns `true`); Task 7 tests Stop on a working session returns within 5 s.
2. **An agent shell that already exports `WEBVIEW2_*` or `BRIDGE_DATA_DIR`** (left over from an earlier probe). Expected: the child never sees them; Task 6 `build_env` test.
3. **The operator's everyday Bridge already running** while a sandbox launches and closes. Expected: the sandbox uses its own profile (port file under the sandbox), never groups with the pinned icon, and `close()` touches only the job's processes; Task 11 acceptance with an on-screen stand-in.
4. **A scratch path with spaces or non-ASCII characters** (user profiles often have them). Expected: launch, `settings.json` and the command line all work; Task 3 and Task 6 use a root containing `"a b é"`.
5. **A cold or slow WebView2 start beyond the start-up timeout**, or a crash during launch. Expected: `BootError` naming the stage reached and the artefact paths, and no process left; Task 6 failure-injection tests.

---

## Milestone 1: Bridge changes

### Task 1: `--offscreen` launch flag

**Files:**
- Modify: `bridge/app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Produces: CLI flag `--offscreen`; `TEST_APP_ID = "Bridge.Test"`; `_set_app_id(app_id: str = APP_ID) -> None`; `window_placement(offscreen: bool) -> dict[str, Any]` (extra `create_window` kwargs); `_apply_tool_window_style(hwnd: int) -> bool`.

- [x] **Step 1: Write the failing tests**

```python
def test_window_placement_offscreen_and_normal():
    from bridge.app import window_placement
    assert window_placement(True) == {"x": -32000, "y": -32000, "focus": False}
    assert window_placement(False) == {}

def test_main_offscreen_uses_test_app_id_and_no_flash_hook(monkeypatch, tmp_path):
    # Same harness as test_main_sets_app_id_before_gui_initialization, with
    # _set_app_id recording its argument and configure_webview_env capturing hooks
    # via a patched Hooks; assert:
    #   recorded app id == "Bridge.Test" for ["--offscreen", "--data-dir", ...]
    #   recorded app id == "Bridge.Desktop" without --offscreen
    #   hooks.needs_you_hook is None with --offscreen
```

Update `test_main_sets_app_id_before_gui_initialization` so its `_set_app_id` stub accepts an argument (`lambda *_a: order.append("app_id")`); its meaning is unchanged.

- [x] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_app.py -q -k "offscreen or app_id"`
Expected: FAIL (`window_placement` not defined; `--offscreen` unrecognised).

- [x] **Step 3: Implement in `bridge/app.py`**

`main()` parses arguments before `_set_app_id(TEST_APP_ID if args.offscreen else APP_ID)` (still before any GUI work). With `--offscreen`: no `needs_you_hook`; `create_window(..., **window_placement(True))`; skip `_stamp_window_taskbar` (no AUMID/relaunch properties on the window); on `shown`, call `_apply_tool_window_style(hwnd)` which sets `WS_EX_TOOLWINDOW` and clears `WS_EX_APPWINDOW` via `GetWindowLongPtrW`/`SetWindowLongPtrW` and returns `False` on any failure (never raises). Help text: "Open the window off-screen and unfocused (automated tests only)". `--offscreen` with `--browser` is ignored.

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/test_app.py -q`
Expected: PASS.

- [x] **Step 5: Live look (no harness)**

Launch `uv run bridge --fake --offscreen --data-dir <temp folder>` from a scratch script that also sets `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=0`; confirm no window appears on screen, the foreground window is unchanged, no taskbar button shows, and `Page.captureScreenshot` returns the normal UI (reuse `docs/spikes/sandbox-ui/drv.py` patterns). If `WS_EX_TOOLWINDOW` leaves a taskbar button or breaks rendering, remove the call and write the limitation under Task 11's acceptance record.

- [x] **Step 6: Commit**

`git commit -m "Add --offscreen launch flag for automated tests (ON-025)"` with `bridge/app.py`, `tests/test_app.py` and this plan.

### Task 2: Explicit boot result and debugging-switch stripping

**Files:**
- Modify: `bridge/gui/js/app.js`, `bridge/webview_guard.py`, `bridge/app.py`
- Test: `tests/test_webview_guard.py`, `tests/test_gui_layout.py`

**Interfaces:**
- Produces: `window.__bridge.boot` — absent until initial load settles, then `{ok: true}` or `{ok: false, error: string}`. `strip_debugging_switches(env: MutableMapping[str, str]) -> bool` in `bridge/webview_guard.py` (returns whether anything was removed).

- [x] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("value, expected", [
    ("--remote-debugging-port=0", None),
    ("--remote-debugging-port=9222 --disable-renderer-accessibility", "--disable-renderer-accessibility"),
    ("--remote-debugging-pipe --foo", "--foo"),
    ("--foo", "--foo"),
])
def test_strip_debugging_switches(value, expected):
    env = {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": value}
    strip_debugging_switches(env)
    assert env.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS") == expected

def test_app_js_sets_boot_result_in_both_branches():
    src = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    # window.__bridge is created before the initial-load try, and boot is assigned
    # {ok: true} at the end of the try and {ok: false, error: ...} in its catch
    assert re.search(r"boot\s*=\s*\{\s*ok:\s*true", src)
    assert re.search(r"boot\s*=\s*\{\s*ok:\s*false,\s*error:", src)
```

- [x] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_webview_guard.py tests/test_gui_layout.py -q -k "strip_debugging or boot_result"`
Expected: FAIL.

- [x] **Step 3: Implement**

`app.js`: assign `window.__bridge` (same members as today) before the initial-load `try`, then set `window.__bridge.boot = { ok: true }` after `renderAll()` in the `try` and `{ ok: false, error: String(err && err.message || err) }` in the `catch`. `webview_guard.py`: `strip_debugging_switches` removes every token starting with `--remote-debugging-port` or equal to `--remote-debugging-pipe`, deletes the variable when empty. `app.py`: call `strip_debugging_switches(os.environ)` from the window's `shown` handler (every launch).

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/test_webview_guard.py tests/test_gui_layout.py tests/test_app.py -q`
Expected: PASS.

- [x] **Step 5: Milestone 1 suite and commit**

Run: `uv run pytest -q` (with the two known deselects). Expected: all pass. Commit `"Expose boot result and strip debugging switch after show (ON-025)"`. Stop for the Milestone 1 report.

---

## Milestone 2: The driver

### Task 3: `winjob.py` — process tree created inside a Job Object

**Files:**
- Create: `bridge/testkit/__init__.py`, `bridge/testkit/winjob.py`
- Test: `tests/test_testkit_winjob.py`

**Interfaces:**
- Produces: `class JobError(OSError)`. `class JobProcess` with `spawn(argv: list[str], *, env: Mapping[str, str], cwd: Path) -> JobProcess` (classmethod), `pid: int`, `pids() -> list[int]`, `alive() -> bool`, `post_close() -> int` (posts `WM_CLOSE` to visible top-level windows owned by job processes; returns how many), `wait_exit(timeout: float) -> int | None` (main process exit code or `None`), `terminate() -> None`, `close() -> None` (terminates if alive, closes handles; idempotent).

- [x] **Step 1: Write the failing tests** (harmless Python children only; root folder name contains `"a b é"`)

```python
def test_spawn_runs_inside_job_and_lists_tree(tmp_path): ...
    # child: python -c that starts a grandchild (sleep 60) and sleeps 60
    # assert len(job.pids()) == 2 within 5 s; job.terminate(); assert job.pids() == []

def test_driver_hard_kill_kills_tree(tmp_path): ...
    # run a separate python process that spawns the tree via JobProcess, writes the
    # pids to a file, then sleeps; kill that process with TerminateProcess;
    # assert none of the written pids is alive within 5 s

def test_spawn_failure_creates_nothing(tmp_path):
    with pytest.raises(JobError):
        JobProcess.spawn([str(tmp_path / "missing.exe")], env=dict(os.environ), cwd=tmp_path)

def test_post_close_and_wait_exit_for_windowless_child_returns_zero_windows(tmp_path): ...
    # post_close() == 0 for a windowless child; wait_exit(0.2) is None; close() kills it
```

- [x] **Step 2: Run them to verify they fail**

Run: `uv run pytest tests/test_testkit_winjob.py -q`
Expected: FAIL (module missing).

- [x] **Step 3: Implement `bridge/testkit/winjob.py`**

`CreateJobObjectW` (no inheritable handle) with `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` and no breakaway flags; `InitializeProcThreadAttributeList` + `UpdateProcThreadAttribute(PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x2000D)` + `CreateProcessW` with `EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | DETACHED_PROCESS` (no console, so Bridge writes its own stderr log under `<data>\logs\`), command line from `subprocess.list2cmdline(argv)`, `bInheritHandles=False`. On failure raise `JobError` with the Win32 error; nothing exists then. `pids()` uses `QueryInformationJobObject(JobObjectBasicProcessIdList)`; `post_close()` uses `EnumWindows` + `GetWindowThreadProcessId` + `IsWindowVisible` + `PostMessageW(WM_CLOSE)`.

- [x] **Step 4: Run the tests**

Run: `uv run pytest tests/test_testkit_winjob.py -q`
Expected: PASS.

- [x] **Step 5: Commit** `"Add testkit job-contained process spawning (ON-025)"`.

### Task 4: `cdp.py` — one CDP connection with response/event routing

**Files:**
- Create: `bridge/testkit/cdp.py`
- Test: `tests/test_testkit_cdp.py` (an `aiohttp.web` fake CDP endpoint on port 0, driven with `asyncio.run`)

**Interfaces:**
- Produces: `class CdpError(RuntimeError)`, `class CdpDisconnected(CdpError)`. `class CdpConnection` with `async connect(ws_url: str, *, http: aiohttp.ClientSession, buffer_limit: int = 10_000) -> CdpConnection` (classmethod), `async call(method: str, params: dict | None = None, *, timeout: float = 10.0) -> dict`, `on(method: str, callback: Callable[[dict], None]) -> None` (params of each event), `events: collections.deque[dict]` (method + params, bounded), `overflowed: bool`, `async close() -> None`.

- [x] **Step 1: Write the failing tests**

```python
def test_responses_routed_by_id_out_of_order(): ...      # server answers id 2 before id 1
def test_events_interleaved_with_responses_reach_callbacks_and_buffer(): ...
def test_error_reply_raises_cdp_error(): ...             # {"id": n, "error": {...}}
def test_disconnect_fails_all_pending_calls(): ...       # server closes; both pending raise CdpDisconnected
def test_call_timeout(): ...                             # no reply → asyncio.TimeoutError within timeout
def test_buffer_overflow_sets_flag(): ...                # buffer_limit=3, 5 events → overflowed is True
```

- [x] **Step 2: Run to verify they fail.** `uv run pytest tests/test_testkit_cdp.py -q` → FAIL.
- [x] **Step 3: Implement** a single receiver task that dispatches by `id` to futures and by `method` to callbacks plus the deque; on socket close it sets `CdpDisconnected` on every pending future.
- [x] **Step 4: Run.** Same command → PASS.
- [x] **Step 5: Commit** `"Add testkit CDP connection (ON-025)"`.

### Task 5: `wire.py` — Bridge wire records by session `seq` and `turn_id`

**Files:**
- Create: `bridge/testkit/wire.py`
- Test: `tests/test_testkit_wire.py`

**Interfaces:**
- Consumes: frames as decoded JSON from `Network.webSocketFrameReceived` (`{"type": "event", "session": str, "record": {"seq": int, "kind": str, "turn_id": str | None, "data": dict}}`; other `type` values ignored).
- Produces: `class WireLog` with `feed(frame: dict) -> None`, `snapshot() -> dict[str, int]` (highest `seq` per session), `records(session_id: str) -> list[dict]` (unique by `seq`, ascending), `async wait_user_message(text: str, since: dict[str, int], *, session_id: str | None = None, timeout: float = 10.0) -> tuple[str, str]` (session id, turn id), `async wait_turn_done(turn_id: str, *, timeout: float = 10.0) -> str` (`ended`), `async wait_request(turn_id: str, *, timeout: float = 10.0) -> dict` (`request_opened` data). A user message's text is the concatenated `text` of its `data.blocks`. A match needs `seq > since.get(session, 0)`.

- [x] **Step 1: Write the failing tests**

```python
def test_replayed_records_are_not_new(): ...            # feed seq 1..5, snapshot, re-feed 1..5 → wait_user_message times out
def test_identical_prompts_matched_in_order(): ...      # two "perm" user_messages; each wait with its own snapshot gets its own turn_id
def test_turn_done_before_wait_is_returned(): ...       # feed turn_done first, then wait_turn_done → "normal" immediately
def test_failed_and_interrupted_ended_values(): ...
def test_new_session_matches_with_empty_snapshot(): ... # session absent from since → any seq matches
def test_queued_message_resolves_on_dispatch(): ...     # user_message arrives after another turn's turn_done
def test_non_event_frames_ignored(): ...                # "reply", "sessions", "gap"
```

- [x] **Step 2: Run to verify they fail.** `uv run pytest tests/test_testkit_wire.py -q` → FAIL.
- [x] **Step 3: Implement** with plain dicts and one `asyncio.Condition` (or per-waiter futures) notified on every `feed`.
- [x] **Step 4: Run.** → PASS.
- [x] **Step 5: Commit** `"Add testkit wire record tracking (ON-025)"`.

### Task 6: `sandbox.py` — scratch, environment, launch, readiness, artefacts, restart, close

**Files:**
- Create: `bridge/testkit/sandbox.py`; export `Sandbox`, `SandboxError`, `BootError` from `bridge/testkit/__init__.py`
- Modify: `pyproject.toml` (markers and `addopts`)
- Test: `tests/test_testkit_sandbox.py` (unit), `tests/e2e/__init__.py`, `tests/e2e/conftest.py`, `tests/e2e/test_acceptance_lifecycle.py` (marker `e2e_acceptance`)

**Interfaces:**
- Consumes: `JobProcess` (Task 3), `CdpConnection` (Task 4), `WireLog` (Task 5), `window.__bridge.boot` (Task 2), `--offscreen` (Task 1).
- Produces:
  - `build_env(parent: Mapping[str, str], *, claude_empty: Path | None) -> dict[str, str]` — drops every `WEBVIEW2_*` key and `BRIDGE_DATA_DIR`, sets `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS="--remote-debugging-port=0"`, sets `BRIDGE_CLAUDE_CONFIG_DIR` when `claude_empty` is given.
  - `@dataclass(frozen=True) class ScratchPaths: root: Path; data: Path; work: Path; claude_empty: Path`, and `make_scratch(folders: Sequence[Path] = (), *, allow_outside: bool = False, base: Path | None = None) -> ScratchPaths` — creates `bridge-sandbox-*` under `base` (default system temp), writes `data\settings.json` with `saved_folders` = `work` plus `folders`; raises `SandboxError` for a folder outside `root` unless `allow_outside`.
  - `assert_not_real_data(data: Path) -> None` — raises `SandboxError` if `data` resolves to `bridge.paths.data_dir()` computed without `BRIDGE_DATA_DIR`.
  - `class SandboxError(RuntimeError)`, `class BootError(SandboxError)`.
  - `class Sandbox` with async-context classmethod `launch(*, fake: bool = True, offscreen: bool = True, folders: Sequence[Path] = (), keep: bool = False, allow_desktop: bool = False, allow_outside: bool = False, init_script: str | None = None, startup_timeout: float = 30.0)`; attributes `paths: ScratchPaths`, `wire: WireLog`, `cdp: CdpConnection`; methods `errors() -> list[dict]`, `async restart() -> None`, `async close() -> None`, `async screenshot(path: Path) -> Path`, `async eval(js: str) -> Any`. (Task 7 adds the actions.)
  - `pyproject.toml`: `[tool.pytest.ini_options] markers = ["e2e: real-window scenarios (fake adapter)", "e2e_acceptance: real-window lifecycle and desktop checks"]`, `addopts = "-m 'not e2e and not e2e_acceptance'"`.
  - `tests/e2e/conftest.py`: skip (with reason) unless `sys.platform == "win32"` and the WebView2 runtime is installed (EdgeUpdate client key `{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}` under HKLM WOW6432Node or HKCU); fixture `run` = a module-scoped event loop's `run_until_complete`.

- [x] **Step 1: Write the failing unit tests** (`tests/test_testkit_sandbox.py`)

```python
def test_build_env_strips_inherited_webview2_and_data_dir(tmp_path):
    parent = {"PATH": "x", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--remote-debugging-port=9222",
              "WEBVIEW2_USER_DATA_FOLDER": "C:/elsewhere", "BRIDGE_DATA_DIR": "C:/real"}
    env = build_env(parent, claude_empty=tmp_path)
    assert env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == "--remote-debugging-port=0"
    assert "WEBVIEW2_USER_DATA_FOLDER" not in env and "BRIDGE_DATA_DIR" not in env
    assert env["BRIDGE_CLAUDE_CONFIG_DIR"] == str(tmp_path) and env["PATH"] == "x"

def test_make_scratch_writes_settings_with_spaces_and_unicode(tmp_path): ...  # base = tmp_path / "a b é"
def test_make_scratch_refuses_outside_folder(tmp_path): ...
def test_assert_not_real_data_refuses_default(monkeypatch): ...
def test_launch_spawn_failure_raises_and_keeps_root(tmp_path, monkeypatch): ...
    # monkeypatch JobProcess.spawn to raise JobError → Sandbox.launch raises SandboxError; scratch root kept
```

- [x] **Step 2: Write the failing acceptance tests** (`tests/e2e/test_acceptance_lifecycle.py`, `@pytest.mark.e2e_acceptance`)

```python
def test_launch_ready_on_empty_sandbox_and_close_leaves_nothing(run): ...
    # boot.ok True; port file under paths.data\webview; listener pid in job; after close: job empty, root deleted
def test_refused_initial_call_fails_fast_with_boot_error(run): ...
    # init_script wraps WebSocket.prototype.send to rename op "list" to "list_refused";
    # launch raises BootError whose message contains the boot error text, within 10 s; no process left
def test_readiness_timeout_cleans_up(run): ...            # startup_timeout=0.5 → BootError; no process; root kept
def test_exception_in_block_keeps_root_with_artefacts(run): ...  # screen.png, text.txt, errors.json, frames.json present
def test_cancel_during_launch_cleans_up(run): ...         # cancel the launch task after 1 s → no process left
def test_failed_restart_cleans_up(run, monkeypatch): ...  # make the relaunch's spawn raise → no process left
def test_driver_hard_kill_closes_window_and_children(): ... # separate python process launches a sandbox, is killed; all pids gone in 10 s
def test_restart_reconnects_on_same_data(run): ...       # restart(); boot.ok True again; new port file under the same paths.data; old pids gone
```

- [x] **Step 3: Run to verify they fail**

Run: `uv run pytest tests/test_testkit_sandbox.py -q` and `uv run pytest -m e2e_acceptance tests/e2e/test_acceptance_lifecycle.py -q`
Expected: FAIL (module missing).

- [x] **Step 4: Implement `bridge/testkit/sandbox.py`**

Launch order (cleanup owned from the first line): `make_scratch` → `assert_not_real_data` → `JobProcess.spawn([sys.executable, "-m", "bridge.app", "--data-dir", data, *(["--fake"] if fake), *(["--offscreen"] if offscreen)], env=build_env(...), cwd=root)` → wait for `data\webview\EBWebView\DevToolsActivePort` → check the listener's pid (`GetExtendedTcpTable` via `ctypes`, or `netstat -ano` parsing) is in `job.pids()` → `/json` page target whose URL starts with `http://127.0.0.1:` and contains `/?token=` → `CdpConnection` → `Network.enable`, `Runtime.enable`, `Log.enable`, `Page.enable` → feed `Network.webSocketFrameReceived` payloads into `WireLog`; collect `Runtime.exceptionThrown`, `Runtime.consoleAPICalled` of type `error`, and `Log.entryAdded` of level `error` into `errors()` → `Page.addScriptToEvaluateOnNewDocument(init_script)` when given → `Page.reload` → wait `document.readyState == "complete"` and `window.__bridge?.boot` → `BootError(error)` if `ok` is false → install desktop stubs (Task 7 defines them; until then none). Any exception or cancellation from `make_scratch` on: capture artefacts (`screen.png`, `text.txt`, `errors.json`, `frames.json` tail, Bridge's newest `data\logs\*.log` path) with a 5 s overall deadline, then `close()`, keep the root, and raise with the paths in the message. `close()`: `job.post_close()`, `wait_exit(15)`, `job.terminate()` if needed, assert `job.pids() == []` (raise `SandboxError` naming survivors), delete the root unless `keep` or failed. `restart()`: close the process only, delete the stale port file, spawn again on the same paths, reconnect, re-run readiness; on failure clean up as above.

- [x] **Step 5: Run**

Run: `uv run pytest tests/test_testkit_sandbox.py -q` and `uv run pytest -m e2e_acceptance tests/e2e/test_acceptance_lifecycle.py -q`
Expected: PASS.

- [x] **Step 6: Debugging-switch acceptance (scratch check, not a committed test)**

With `--fake` there is no harness child to inspect, so check the Bridge process itself: after `Sandbox.launch`, a throwaway script reads the Bridge process's environment block (`NtQueryInformationProcess` → PEB → `ReadProcessMemory`) and confirms `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` no longer contains `--remote-debugging-port`, while the port still answers `/json/version`. Record the result in Task 11's acceptance record.

- [x] **Step 7: Commit** `"Add testkit sandbox lifecycle with acceptance checks (ON-025)"`.

### Task 7: Sandbox actions, turns and desktop stubs

**Files:**
- Modify: `bridge/testkit/sandbox.py`
- Test: `tests/e2e/test_acceptance_driver.py` (marker `e2e_acceptance`)

**Interfaces:**
- Consumes: `Sandbox` (Task 6), `WireLog` (Task 5).
- Produces on `Sandbox` (all `async`, default `timeout=10.0`): `text(selector: str | None = None) -> str`, `exists(selector: str) -> bool`, `box(selector: str) -> dict | None` (`x, y, width, height`), `click(selector: str)`, `click_text(text: str, *, within: str | None = None)`, `fill(selector: str, text: str)`, `type(text: str)`, `press(key: str, *, modifiers: Sequence[str] = ())`, `wait_until(js: str) -> Any`, `wait_text(text: str)`, `send(text: str, *, folder: Path | None = None) -> tuple[str, str]`, `wait_turn_done(turn_id: str) -> str`, `wait_request(turn_id: str) -> dict`, `records(session_id: str) -> list[dict]`, `desktop_calls() -> list[dict]`, `stub_desktop(returns: Mapping[str, Any]) -> None`.
- Click rule: scroll into view; element must have positive size and be `document.elementFromPoint` (or contain it) at its centre, else `SandboxError("covered or hidden: <selector>")`; then `Input.dispatchMouseEvent` press/release.
- `send`: per-session `asyncio.Lock` held until the `user_message` match; with `folder`, fills `.draft-folder-input` + Enter first (new draft, `session_id=None`); otherwise types into the focused pane's `.composer-textarea`. Snapshot `wire.snapshot()` **before** typing.
- Desktop stubs (installed after every boot unless `allow_desktop`): `pywebview.api.pick_folder` → `str(paths.work)`, `pick_files`/`pick_markdown_files` → `[]`, `save_markdown_file` → `{"ok": False, "cancelled": True}`, `open_external` → `False`, `open_file`/`open_crash_log` → `{"ok": True}`; `window.confirm` → `true`, `window.alert`/`window.prompt` → `undefined`/`null`. Each records `{name, args}` in `window.__bridgeTestDesktopCalls`.

- [x] **Step 1: Write the failing acceptance tests**

```python
def test_send_same_prompt_twice_gets_distinct_turns(run): ...      # "perm" twice (answer each) → two turn_ids, each matched
def test_send_after_reload_ignores_replayed_history(run): ...       # send "hello"; Page.reload; send "hello" → new turn_id, ended "normal"
def test_immediate_turn_and_queued_turn(run): ...                   # plain "hi" ends normal; send "long" then "after" → "after" resolves after long's turn_done
def test_click_refuses_covered_element(run): ...                    # inject a full-screen overlay div → click(".composer-textarea") raises SandboxError
def test_stop_on_working_session_does_not_hang_on_confirm(run): ... # send "long", click ".pane-stop-btn" → returns < 5 s; desktop_calls has confirm
def test_pick_folder_stub_returns_work_folder(run): ...             # eval pywebview.api.pick_folder() == str(paths.work)
def test_restart_keeps_history(run): ...                            # send "hello" → done; restart(); records(sid) still include it and the sidebar lists the session
```

- [x] **Step 2: Run to verify they fail.** `uv run pytest -m e2e_acceptance tests/e2e/test_acceptance_driver.py -q` → FAIL.
- [x] **Step 3: Implement** the methods above.
- [x] **Step 4: Run.** Same command → PASS; also rerun `tests/e2e/test_acceptance_lifecycle.py`.
- [x] **Step 5: Commit** `"Add testkit actions, turn tracking and desktop stubs (ON-025)"`.

### Task 8: `python -m bridge.testkit look`

**Files:**
- Create: `bridge/testkit/__main__.py`
- Test: `tests/test_testkit_cli.py` (argument parsing, unit), `tests/e2e/test_acceptance_driver.py::test_look_command` (`e2e_acceptance`)

**Interfaces:**
- Produces: `main(argv: list[str] | None = None) -> int`; subcommand `look [--real] [--folder P]... [--send TEXT] [--out DIR] [--on-screen]`. Prints one JSON object: `{"screen": path, "text": path, "errors": path, "turn": {"session": id, "turn_id": id, "ended": str} | null}`. `--real` omits `--fake` and first prints to stderr: `look --real starts a real harness; a harness turn needs the operator's yes (AGENTS.md).` Exit code 0 on success, 1 on `SandboxError` (message on stderr). Default `--out`: a new folder under the system temp.

- [x] **Step 1: Failing tests** — parsing defaults and `--real` warning text (unit); `look --send "hi"` writes the three files, `turn.ended == "normal"`, and no process is left (acceptance).
- [x] **Step 2: Run to verify they fail.**
- [x] **Step 3: Implement** with `Sandbox.launch(fake=not real, offscreen=not on_screen, folders=...)`.
- [x] **Step 4: Run.** → PASS.
- [x] **Step 5: Milestone 2 suite and commit.** `uv run pytest -q` (known deselects) and `uv run pytest -m e2e_acceptance -q`; commit `"Add testkit look command (ON-025)"`. Stop for the Milestone 2 report.

---

## Milestone 3: End-to-end scenarios

### Task 9: Shared fixture and scenarios 1–4

**Files:**
- Create: `tests/e2e/test_scenarios.py` (marker `e2e`)
- Modify: `tests/e2e/conftest.py`

**Interfaces:**
- Consumes: `Sandbox` and its actions (Tasks 6–7).
- Produces: module-scoped fixture `app` (one fake, off-screen `Sandbox`); autouse function fixture `fresh_pane` that, after each test, closes the test's pane, resets the layout to one pane, and asserts `app.errors()` gained no entries during the test.

- [x] **Step 1: Write the failing scenarios**

```python
def test_boot_has_no_errors_and_core_ui(app, run): ...
    # errors() == []; box("#sidebar"), box(".composer-textarea") and the statusline have width > 0 and height > 0
def test_streaming_turn(app, run): ...
    # sid, tid = send("long", folder=app.paths.work); while waiting: a text containing "chunk " and not "chunk 40" is seen in the pane;
    # wire.records(sid) has >= 2 "text" records before turn_done; ended == "normal"; pane text contains "chunk 40";
    # statusline text contains "session: $"
def test_fast_turn(app, run): ...
    # send("hi") → ended "normal"; pane shows "echo: hi"; the session's state badge is not "working" within 2 s
def test_permission_allow_and_deny(app, run): ...
    # send("perm") → wait_request; click_text("Allow") → "Ran `git push origin main` successfully."
    # send("perm") → wait_request; click_text("Deny") → "Denied `git push origin main`."; no open card remains
```

- [x] **Step 2: Run to verify** `uv run pytest -m e2e tests/e2e/test_scenarios.py -q` → each new test fails or errors before implementation of any missing fixture.
- [x] **Step 3: Implement** the fixture and any selector helpers in `tests/e2e/conftest.py` (selectors come from `bridge/gui/js/*.js`; read them, do not guess).
- [x] **Step 4: Run.** → PASS; note the wall time (measured 2026-12-21: 4 passed, 11.2 s and 9.8 s wall in two runs, launch and close included).
- [x] **Step 5: Commit** `"Add e2e scenarios for boot, streaming, fast turn and permissions (ON-025)"`.

### Task 10: Scenarios 5–8 and the sensitivity record

**Files:**
- Modify: `tests/e2e/test_scenarios.py`, this plan (sensitivity table below)

- [x] **Step 1: Write the failing scenarios**

```python
def test_question_answer(app, run): ...
    # send("question") → wait_request; click_text("fix/branch"); submit; pane shows "fix/branch" in the
    # "Received answers:" reply; ended == "normal"
def test_interrupt_stop_and_crash(app, run): ...
    # send("long"); click the Interrupt control → ended == "interrupted";
    # click ".pane-stop-btn" on an idle session → session state "stopped";
    # new session: send("crash") → ended == "failed"; pane shows "Fake harness process exited unexpectedly"
def test_layout_geometry_one_two_three_panes(app, run): ...
    # for 1, 2, 3 panes: each pane and composer box has width > 200 and height > 0, lies inside
    # window.innerWidth/innerHeight, the composer textarea is the hit target at its centre,
    # and the #sidebar rect does not intersect the main area rect
def test_restart_shows_history(app, run): ...
    # send("hi") → done; app.restart(); the session row is listed and opening it shows "echo: hi"
```

- [x] **Step 2: Run, implement, run.** `uv run pytest -m e2e -q` → PASS; whole set ≤ 45 s (write the measured time here: 16.0–17.8 s by pytest, 16.9–18.6 s wall, 8 passed, two runs on 2026-12-21; no scenario over 10 s, the slowest is restart at about 6.2 s, which is a close and a relaunch).

- [x] **Step 3: Sensitivity check** — for each row, apply the break locally (never commit it), run only that scenario, confirm FAIL, revert, and fill in the result. If a break's location does not exist as written, pick the nearest equivalent and write what you used. Drop a scenario only if no targeted break makes it fail.

| Scenario | Deliberate break (local, reverted) | Fails? |
|---|---|---|
| boot | `throw new Error("x")` at the top of `bridge/gui/js/header.js` | yes — the module's launch raises `BootError` at stage `boot` (readiness timed out; the artefacts' errors.json holds `Error: x` at header.js:1), so the scenario errors in its `app` fixture |
| streaming | `store.js`: ignore `text` records in the event reducer | yes — `AssertionError: the streaming reply never showed` (`if (kind === "text") return;` at the top of `applyRecord`) |
| fast turn | `store.js`: ignore `turn_done` (state never leaves working) | as written: **no**, it passes — the badge and working pill read the session summary from the server's session list, not `turn_done`, and for `hi` the store first sees the summary already idle. Nearest equivalent used: `store.js` `setSessions` stores an `idle` summary as `working` (the state never leaves working): yes — timed out after 2 s waiting for the badge to read Done with no working pill |
| permission | `cards.js`: Allow button sends the Deny answer | yes — the turn ends normal but the chat never shows "Ran git push origin main successfully." (timed out after 10 s) |
| question | `cards.js`: always submit the first option | yes — the turn ends normal but the chat never shows the `'fix/branch'` answer ("main" was sent; timed out after 10 s) |
| interrupt/stop/crash | `header.js`: Stop button handler returns early | yes — timed out after 10 s waiting for the pane's Stopped pill and "This session is stopped." |
| layout | `style.css`: `.composer-input-row { position: fixed; top: 0 }` | yes — `pane 0 of 1: textarea size {... 'width': 135.3 ...}`, `assert 135.3 > 200` (the fixed row shrinks to fit) |
| restart | `manager.py`: `recover_after_restart` returns before loading sessions | yes — after the restart nothing is listed: `no element matches: #session-list .folder-toggle-btn[aria-expanded="false"]` (waited 10 s) |

- [x] **Step 4: Milestone 3 suite and commit.** `uv run pytest -q` (known deselects), `uv run pytest -m e2e -q`; commit `"Add remaining e2e scenarios and sensitivity record (ON-025)"`. Stop for the Milestone 3 report.

---

## Milestone 4: Desktop acceptance, docs, proof

### Task 11: Not-in-the-way acceptance, AGENTS.md, notes, end-to-end proof

**Files:**
- Create: `tests/e2e/test_acceptance_desktop.py` (marker `e2e_acceptance`)
- Modify: `AGENTS.md`, `docs/notes/operator-notes.md` (ON-025 agent notes and status only; never the verbatim text), this plan

- [x] **Step 1: Write the desktop acceptance test**

```python
def test_offscreen_sandbox_never_takes_foreground(run): ...
    # launch an on-screen stand-in sandbox (offscreen=False), bring it to the foreground, record its hwnd;
    # sample GetForegroundWindow every 50 ms in a thread while a second, off-screen sandbox launches,
    # opens a permission request ("perm"), types, closes, and a third is hard-killed mid-launch;
    # assert every sample equals the stand-in's hwnd; the off-screen window has WS_EX_TOOLWINDOW
    # (or the recorded limitation) and its AppUserModelID is "Bridge.Test"
```

- [x] **Step 2: Run** `uv run pytest -m e2e_acceptance tests/e2e/test_acceptance_desktop.py -q` → PASS (fix within the plan if not).

- [x] **Step 3: AGENTS.md** — add under "How to work", exactly:

  `- Test UI changes in the real window with `bridge.testkit` (sandboxed, off-screen, `--fake` unless the operator says yes to a real harness): assert on page text, wire records and geometry, use screenshots only to look, and run `uv run pytest -m e2e` before committing a UI change and at each milestone. Quick look: `uv run python -m bridge.testkit look --send "hi"`.`

- [x] **Step 4: End-to-end proof (fake)** — run `uv run python -m bridge.testkit look --send long`, open the screenshot it wrote, and confirm it shows the streamed reply; run `uv run pytest -m "e2e or e2e_acceptance" -q` and record the counts and wall time here.

- [x] **Step 5: Gate — one real harness turn.** Only with the operator's yes: `uv run python -m bridge.testkit look --real --folder <scratch repo outside this repo> --send "Reply with the single word hi."` — 1 Claude turn at the session default model, about 1–3K tokens. Confirm the turn's `ended` is `normal`, the screenshot shows the reply, and no process is left. Skip this step without a yes and say so in the report.

- [x] **Step 6: Acceptance record** — write here: Task 1 Step 5 taskbar result, Task 6 Step 6 environment check, this task's results, and the Windows 11 instruction for the operator's work machine: `uv run pytest -m "e2e or e2e_acceptance" -q` (expected: all pass; report any failure).

- [x] **Step 7: Notes, suite, commit.** ON-025 agent notes: commits, results, `done` only once Steps 1–4 passed (Windows 11 pending is noted, not blocking). `uv run pytest -q` (known deselects). Commit `"Document and verify sandbox UI testing (ON-025)"`. Report to the operator; push only after their sign-off.

#### Task 11 acceptance record (2026-12-21)

Windows 10 Pro 19045, Python 3.12 (uv), pywebview 6.2.1 (WinForms + WebView2), pythonnet 3.2.1,
WebView2 runtime 159.0.4402.72, `--fake` unless stated.

**Task 1 Step 5, taskbar (the `--offscreen` flag, checked before the desktop change).** The
foreground window was the same before and after launch (sampled, not continuously); the
screenshot showed the normal UI; extended style `0x08010180` (`WS_EX_TOOLWINDOW` set,
`WS_EX_APPWINDOW` clear, window unowned), so no taskbar button by style (not seen directly);
window rect at `-21845,-21845`, 1360x860 (pywebview's DPI scaling of the requested `-32000`;
ruling R2: "off-screen" means x and y <= -20000 and off every monitor); `WM_CLOSE` gave exit 0
and left nothing. `WS_EX_TOOLWINDOW` is kept: no limitation to record.

**Task 6 Step 6, environment.** After the window was shown, the Bridge interpreter's own
environment held `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--disable-renderer-accessibility` (the
debugging switch gone) while the port still answered `/json/version` (Edg/159.0.4402.72). A
scratch root containing `a b é` worked, and Bridge wrote its stderr log under `CREATE_NO_WINDOW`.

**The foreground finding and the operator's ruling.** The first version of the desktop test
found that the off-screen window **took the foreground** whenever Windows' foreground lock let
a background process do so (the operator idle beyond the lock time-out, default 200 s): 4 of 4
runs, held through the permission request and the typing until close. While the operator was
typing the lock protected them (2 of 2). The steal happens inside pywebview's
`BrowserForm.__init__`, before `Show()`. A scratch spike showed that giving the foreground back
on activation still left a 16.8 ms steal, and that a desktop of the sandbox's own stops it
completely. The operator ruled on 2026-12-21: "Own desktop (Recommended)". Built in `0f2a5c4`:
an off-screen sandbox starts Bridge on a hidden desktop of its own (`CreateDesktopW` +
`STARTUPINFO.lpDesktop`), `post_close` finds its windows with `EnumDesktopWindows`, and the
desktop is closed once the job is empty, on every exit path (`restart()` reuses it). Found while
building it: `CreateDesktopW` fails with error 8 ("not enough memory") unless its access mask
holds `DESKTOP_CREATEWINDOW`; `DESKTOP_READOBJECTS | DESKTOP_CREATEWINDOW` is enough. The spec
is amended to match.

**Desktop acceptance (`tests/e2e/test_acceptance_desktop.py`, Steps 1-2).** Three standalone
runs, all passed:

| Run | Form | Samples | Foreground windows seen | Looks at the operator's desktop |
|---|---|---|---|---|
| 1 | operator active (`SetForegroundWindow` refused; the operator's console stayed in front) | 147 | the console only | 277 |
| 2 | strict (the stand-in came to the front by itself: operator idle) | 150 | the stand-in only | 267 |
| 3 | strict (same) | 144 | the stand-in only | 259 |

In every run: no sample was a window of an off-screen sandbox process; no window of an
off-screen sandbox process, visible or hidden, was ever on the operator's desktop; the off-screen
form was on its own `bridge-sandbox-*` desktop (with two IME windows of the same process,
`UAC Input Indicator` and `UAC_InputIndicatorOverlayWnd`), extended style `0x8010180`, rect
`(-21845, -21845, -20485, -20985)`, on no monitor; its property-store AppUserModelID read none
(not `Bridge.Desktop`), while the stand-in's read `Bridge.Desktop`, which shows the reader works
(ruling R9; the process-level `Bridge.Test` is covered by
`tests/test_app.py::test_main_offscreen_uses_test_app_id_and_no_flash_hook`); the second
sandbox's desktop was gone after its close and the third's after its driver was hard-killed
mid-launch, with every process of both gone. Sensitivity (breaks not committed): spawning the
off-screen tree on the operator's own desktop failed the test with the operator active (30+
windows of off-screen sandbox processes found on the operator's desktop); not creating the
desktop at all failed it at once.

**End-to-end proof (Step 4).** `look --send long`: exit 0 in 9.2 s, turn `ended == "normal"`,
`errors.json` `[]`; the screenshot (opened) shows the `long` prompt and the streamed reply
"chunk 1 ... chunk 40" with Done · New, rendered on the hidden desktop.
- `uv run pytest -m e2e -q`: **8 passed in 16.00 s** (16.8 s wall; budget 45 s).
- `uv run pytest -m "e2e or e2e_acceptance" -q`: **27 passed in 90.14 s** (90.9 s wall).
- `uv run pytest -q` (the two known Windows 10 hangs deselected): **515 passed, 29 deselected
  in 28.06 s** (the 29 are the 2 hangs and the 27 e2e tests).
- Before the desktop change, for comparison: `-m e2e` 8 passed in 15.60 s; `-m e2e_acceptance`
  19 passed in 78.66 s.

**Real harness turns (Step 5, the operator's yes; a scratch git repo outside this repo).**
- First attempt: failed in the driver, not in Claude. `look` sent with `send`'s default 10 s
  timeout, and a real Claude session takes longer than that to be created; no session was
  created and no prompt reached Claude. Fixed test-first: `look` gives the send the turn's
  timeout (120 s real, 30 s fake).
- Turn 1 (off-screen coordinates, before the desktop change): `ended == "normal"`, reply "hi",
  29.6 s wall, session $0.15, context 43.2k of 400k, title "Single word greeting", no process
  left.
- Turn 2 (the final configuration, Bridge on its own desktop): `ended == "normal"`, reply "hi",
  27.1 s wall, session $0.12, context 43.2k of 400k, title "Single word greeting", page errors
  `[]`, the scratch repo unchanged, no process and no sandbox desktop left.
- Tokens: about **43K of context per real turn, not the 1–3K estimated above**, because a real
  session loads the user's Claude configuration and instructions. Size future gates by that.
- Not sandboxed, as the spec says: a real session uses the user's real Claude account and
  configuration, its transcript lands in the user's Claude projects folder, and the statusline's
  month-to-date Claude figure is the real one.

**Incidents during the build.**
- Task 7: a red test run with the stub not yet written opened a real native folder dialog on
  the operator's desktop (closed with the sandbox). The page stubs now replace every native
  dialog; an off-screen sandbox's dialogs would now open on its hidden desktop, where nobody can
  answer them.
- Task 9: an implementer deleted every `bridge-sandbox-*` folder in the temp folder with a glob,
  meant for its own kept roots. Scratch roots are deleted only by exact path.
- Task 11: the foreground finding above, and the real turn's first attempt above.

**Known limits.** On a hidden desktop Chromium animates at 30–33 frames/s, not 60 (spike;
streaming and screenshots were unaffected). Each sandbox takes some of the session's desktop
heap: a handful in parallel is fine, many dozens might exhaust it (unverified).

**Windows 11 (not checked here).** On the operator's work machine run
`uv run pytest -m "e2e or e2e_acceptance" -q`. Expected: all pass; report any failure.
Heads-up: the desktop acceptance test shows a normal Bridge window (its stand-in for the
operator's) on the visible desktop for about 30 s; leave the mouse and keyboard alone until it ends.
