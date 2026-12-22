# Codex Usage Tracking Implementation Plan (ON-032)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Read `AGENTS.md` and the spec first. Steps use checkbox (`- [ ]`) syntax: tick each one as it is finished and commit this file with each task.

**Goal:** Count every Codex turn on this PC in Bridge's Usage tab, show Codex's remaining limits in the statusline, and count the terminal part of Claude sessions that Bridge also ran.

**Architecture:** `bridge/codex_usage.py` turns Codex logs into ledger rows and prices them. `bridge/codex_limits.py` reads the account limits. `build_app` runs both in the background when given a `CodexTracker`, which `app.py` creates only when `codex` is on PATH. The GUI draws what `usage_summary` returns.

**Tech Stack:** Python >=3.12,<3.14 standard library, aiohttp, SQLite, no-build ES modules, pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-bridge-codex-usage-design.md`

## Global Constraints

- No new dependency. The compressed-log reader uses `compression.zstd` only where it can be imported (Python 3.14).
- Codex's folder is read-only to Bridge. The only Codex command is `codex app-server`, the only account method `account/rateLimits/read`. Never start a thread or turn.
- Unit and e2e tests never run `codex` and never read the real `~/.codex`.
- Harness key `codex`; `dollars_source` is `subscription`, or `unknown` with `dollars` null. Unknown cost is never zero.
- Without a tracker, `usage_summary` and `usage` replies are identical to today's.
- Public repo: fixtures use invented ids and `C:\\dev\\example`; no account ids, user names or real prompts.
- Reference ON-032 in commits. Never push without the operator's yes.
- Full-suite runs on this machine deselect the two known hangs: `tests/test_manager.py::test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title` and `tests/test_claude_titles.py::test_recover_after_restart_backfills_existing_claude_titles_idempotently`.

## Review Focus

1. **A log read while Codex is writing it** (cut-off last line, turn unfinished): complete lines count now, and the row grows on the next read. Task 1, `test_partial_last_line_then_growth_updates_one_row`.
2. **A resumed session** (a round table's second turn continues the first): two rows, neither including the other's tokens. Task 1, `test_resumed_session_gives_one_row_per_turn`.
3. **`codex app-server` hangs, or Codex is signed out:** the statusline still answers at once, the process is killed, and limits come from the logs or show `—`. Task 2, `test_hung_lookup_is_killed`; Task 3, `test_usage_summary_does_not_wait_for_limits`.
4. **A limit window that reset since the last reading:** `—`, never the old figure. Task 2, `test_passed_reset_has_no_percent`.
5. **A malformed or unfamiliar log** (a new Codex version): skipped without stopping other imports or Bridge. Task 1, `test_bad_log_does_not_stop_the_others`.

---

### Task 1: Codex logs into the ledger

**Files:**
- Create: `bridge/codex_usage.py`, `tests/test_codex_usage.py`
- Modify: `bridge/ledger.py`, `tests/test_ledger.py`, `tests/conftest.py`

**Interfaces:**
- Produces, in `bridge/ledger.py`: `Ledger.import_turns(rows: list[dict[str, Any]]) -> int`, the number of rows added or changed. Row keys: `import_key, ts, session_id, folder, harness, model, effort, input, output, cache_read, cache_write, thinking, dollars, dollars_source, harness_session_id`.
- Produces, in `bridge/codex_usage.py`:
  - `codex_home() -> Path`: `BRIDGE_CODEX_DIR`, then `CODEX_HOME`, then `~/.codex`
  - `request_cost(model: str | None, usage: dict[str, Any]) -> float | None`
  - `@dataclass ParsedLog: rows: list[dict[str, Any]]; limits: dict[str, Any] | None; limits_at: float | None`
  - `parse_log(path: Path) -> ParsedLog`
  - `class CodexImporter(ledger: Ledger, home: Path | None = None)` with `scan(*, since_ts: float = 0.0, include_compressed: bool = False) -> int` and attributes `latest_limits: dict | None`, `latest_limits_at: float | None` (raw `rate_limits` from the newest event seen)

- [x] **Step 1: Isolate tests.** In the autouse fixture in `tests/conftest.py`, also set `BRIDGE_CODEX_DIR` to `tmp_path / "_isolated_codex"`.
- [x] **Step 2: Write failing ledger tests** in `tests/test_ledger.py`:
  - `test_import_turns_is_idempotent_and_updates`: importing a row returns 1, the same row again returns 0, the row with `output` changed returns 1; the table holds one row with the new value.
  - `test_import_key_added_to_an_existing_ledger`: open a database made with the current `turns` table and one row; the old row survives and `import_turns` works.
  - `test_imported_subscription_is_not_money`: a `subscription` row of 1.02 gives `range_totals(0, with_quota=True)` with `dollars is None` and `quota_dollars == 1.02`.
- [x] **Step 3: Write failing parser tests** in `tests/test_codex_usage.py`. A helper writes logs line by line in the real shape: `session_meta` (`payload.id`, `payload.cwd`), `turn_context` (`payload.turn_id`, `model`, `effort`), and `event_msg` with `payload.type == "token_count"`, `info.total_token_usage`, `info.last_token_usage`, `rate_limits`.
  - `test_request_cost`, for `(input, cached, cache_write, output)`:

```python
assert cost("gpt-6.3-astra", 1_000, 0, 0, 0) == pytest.approx(0.008)
assert cost("gpt-6.3-astra", 100_000, 90_000, 0, 1_000) == pytest.approx(0.156)
assert cost("gpt-6.3-astra", 272_000, 0, 0, 0) == pytest.approx(2.176)
assert cost("gpt-6.3-astra", 272_001, 0, 0, 1_000) == pytest.approx(4.412016)
assert cost("gpt-6-astra", 10_000, 0, 10_000, 0) == pytest.approx(0.125)
assert cost("gpt-9-mystery", 1_000, 0, 0, 0) is None
assert cost("gpt-6.3-astra", 10, 20, 0, 0) is None  # cached above input: corrupt
```

  - `test_resumed_session_gives_one_row_per_turn`: two turn ids with running totals; two rows with keys `codex:<session>:<turn>`; the sum of input, cache_read, cache_write, output and thinking equals the final `total_tokens`.
  - `test_repeated_total_is_counted_once`: a second event with the same `total_tokens` adds nothing.
  - `test_reasoning_is_split_from_output`: output 100 with reasoning 30 is stored as output 70, thinking 30.
  - `test_one_unpriced_request_makes_the_turn_unknown`: `dollars is None`, `dollars_source == "unknown"`, tokens kept.
  - `test_subagent_log_uses_its_own_meta`: with two `session_meta` records, id and folder come from the first.
  - `test_folder_prefix_removed`: `\\?\C:\dev\example` becomes `C:\dev\example`.
  - `test_partial_last_line_then_growth_updates_one_row`
  - `test_unchanged_file_is_not_read_again`: a second `scan()` returns 0 and does not call `parse_log` (monkeypatch).
  - `test_bad_log_does_not_stop_the_others`: a file of non-JSON, one whose `info` is a list, and one good file; the good one is imported.
  - `test_missing_home_returns_zero`
  - `test_latest_limits_come_from_the_newest_event`
- [x] **Step 4: Run** `uv run pytest tests/test_ledger.py tests/test_codex_usage.py -q`. Expected: the new tests fail, the existing ledger tests pass.
- [x] **Step 5: Implement the ledger part.** Nullable column `import_key TEXT`, added the way `harness_session_id` is, with a unique index. `import_turns` upserts on `import_key` in one transaction and counts only rows whose values changed. Pass dollars through `_safe_dollars`. `record` is unchanged.
- [x] **Step 6: Implement `bridge/codex_usage.py`** with the spec's price table, matching model names exactly. A row's `ts` is its turn's first counted event; `session_id` and `harness_session_id` are both the Codex session id. `scan` globs `sessions/**/rollout-*.jsonl`, adds `.jsonl.zst` only when `include_compressed`, remembers `(size, mtime_ns)` per file, and drops rows older than `since_ts`. A failed file is logged once per change.
- [x] **Step 7: Run** the Step 4 command. Expected: all pass.
- [x] **Step 8: Commit** "Read Codex session logs into the ledger (ON-032)".

### Task 2: Codex limits

**Files:**
- Create: `bridge/codex_limits.py`, `tests/test_codex_limits.py`

**Interfaces:**
- Produces:
  - `normalize_limits(raw: dict[str, Any], *, source: str, as_of: float) -> dict[str, Any] | None`: accepts the app-server's camelCase snapshot or the log's snake_case one. Returns `{"source": "live" | "log", "as_of": float, "windows": [{"label": str, "minutes": int, "left_percent": int | None, "resets_at": float | None}]}`, shortest window first; `None` when there are no windows.
  - `expire_windows(limits: dict[str, Any], now: float) -> dict[str, Any]`: a copy in which a window with `resets_at <= now` has `left_percent` None.
  - `async read_live_limits(argv: list[str], *, timeout: float = 20.0) -> dict[str, Any]`: raises `CodexLimitsError` on any failure.

- [x] **Step 1: Write failing tests.** Live tests use a small Python script as the stand-in server, passed as `argv`.
  - `test_both_shapes_normalize_alike`: 11% used of 300 minutes and 15% of 10080 give labels `5h`, `wk` and 89, 85 left.
  - `test_window_labels`: 300 `5h`, 10080 `wk`, 1440 `1d`, 90 `90m`; a weekly window in the `primary` slot is still `wk`.
  - `test_left_percent_is_clamped`: 104 used gives 0.
  - `test_passed_reset_has_no_percent`
  - `test_live_lookup_sends_only_the_allowed_methods`: the stand-in records what it receives: `initialize`, `initialized`, `account/rateLimits/read`, nothing else.
  - `test_live_lookup_skips_notifications`: an unrelated line before the reply is ignored.
  - `test_hung_lookup_is_killed`: with `timeout=0.5` it raises `CodexLimitsError` and the stand-in process is gone.
  - `test_error_reply_raises`
  - `test_result_holds_no_account_details`: a reply with `accountId` and credits; neither value appears in the result.
- [x] **Step 2: Run** `uv run pytest tests/test_codex_limits.py -q`. Expected: fails on import.
- [x] **Step 3: Implement** with `asyncio.create_subprocess_exec`, `CREATE_NO_WINDOW` as in `bridge/adapters/acp.py`, stderr discarded, a stream limit of at least 1 MiB, and `clientInfo` `{"name": "bridge", "version": "0.1.0"}`. Always end the process and wait for it. Read `result["rateLimits"]`.
- [x] **Step 4: Run** the Step 2 command. Expected: all pass.
- [x] **Step 5: Commit** "Read Codex's remaining limits from its app server (ON-032)".

### Task 3: Serve Codex usage

**Files:**
- Create: `bridge/codex_tracker.py`
- Modify: `bridge/server.py`, `bridge/app.py`, `AGENTS.md`, `tests/test_server.py`, `tests/test_app.py`

**Interfaces:**
- Consumes: `CodexImporter`; `normalize_limits`, `expire_windows`, `read_live_limits`.
- Produces:
  - `class CodexTracker(importer: CodexImporter, argv: list[str])` with `async import_logs() -> bool` (true when the ledger changed; the scan runs in a thread), `async refresh_limits() -> bool` (true when the limits changed; falls back to the importer's) and `limits(now: float) -> dict[str, Any] | None`
  - `build_app(..., codex: CodexTracker | None = None)`
  - `usage_summary` adds `month_by_harness["codex"] = {"quota_dollars", "unknown_turns", "turns", "limits"}`
  - Frame `{"type": "usage_changed"}`, sent when either method returns true
  - Constants in `server.py`: `CODEX_IMPORT_SECONDS = 60.0`, `CODEX_LIMITS_SECONDS = 300.0`

- [ ] **Step 1: Write failing tests:**
  - `test_usage_summary_includes_codex`: an imported 1.02 row gives `quota_dollars` 1.02; `month.dollars` and `today.dollars` stay what they were without it.
  - `test_usage_summary_does_not_wait_for_limits`: `refresh_limits` never finishes; the reply arrives within 2 s.
  - `test_usage_changed_pushed_after_import`
  - `test_limits_lookup_only_with_a_window_connected`: no lookup before a WebSocket connects, one soon after.
  - `test_tracker_failure_keeps_the_loop_running`: `import_logs` raises once and is called again.
  - In `tests/test_app.py`, `test_codex_tracker_only_when_on_path`: none with `fake=True`, none when `which("codex")` is None, one otherwise.
  - Keep `test_replies_identical_without_opencode` unchanged.
- [ ] **Step 2: Run** `uv run pytest tests/test_server.py tests/test_app.py -q`. Expected: the new tests fail.
- [ ] **Step 3: Implement.** Follow `_watch_options` for start-up and clean shutdown, with separate loops so a slow lookup never delays imports. Quota columns are on when opencode or a tracker is present. `app.py` gets `resolve_codex_tracker(ledger, *, fake, which=shutil.which) -> CodexTracker | None`, called in `_boot`. Codex is not a harness and never appears in the `harnesses` reply.
- [ ] **Step 4: Add to AGENTS.md** under "Rules that always apply":

```markdown
- Codex is not a harness. Where `codex` is on PATH, Bridge may read its session logs
  (`~/.codex/sessions/`) read-only and run `codex app-server` for `account/rateLimits/read` only.
  It never starts a Codex thread or turn and never writes to Codex's folder. Unit tests never run
  codex or read the real `~/.codex` (`tests/conftest.py` isolates `BRIDGE_CODEX_DIR`).
```

- [ ] **Step 5: Run** the Step 2 command. Expected: all pass.
- [ ] **Step 6: Commit** "Serve Codex usage and limits (ON-032)".

### Task 4: Statusline and Usage tab

**Files:**
- Modify: `bridge/gui/js/store.js`, `composer.js`, `usage.js`, `app.js`, `bridge/gui/style.css`, `themes.css`
- Test: `tests/test_gui_layout.py`, `tests/e2e/test_scenarios.py`

**Interfaces:**
- Consumes: the `codex` bucket and the `usage_changed` frame from Task 3.
- Produces: statusline segment of kind `month-codex`, placed after opencode.

- [ ] **Step 1: Write failing node tests,** `test_on032_codex_gui`, in the style of `test_on024_opencode_gui_only_when_registered`:

| Case | Text | Tone |
|---|---|---|
| 89 and 85 left, 38.3 | `codex: 5h 89% left · wk 85% left · ~$38.30` | `ok` |
| 30 left in either window | | `warn` |
| 10 left in either window | | `crit` |
| 5h window expired | `codex: 5h — · wk 85% left · ~$38.30` | `ok` |
| no limits | `codex: ~$38.30` | empty |
| turns but no known cost, 2 unknown | `codex: 5h 89% left · wk 85% left · — +2?` | `warn` |
| no `codex` bucket | no segment; the store invents no key | |

  The title gives each reset in local time, says "at OpenAI's list prices; not billed per turn", and for `source: "log"` says "Limits from Codex's last run" with the time. In the Usage tab: the header is `Plan usage`, Go cells still read `$0.0040 Go`, Codex cells read `~$1.02`, and the subtitle mentions Codex only when a `codex` row is present. Model and folder rows carry no harness, so their cells show the plain amount. Update the existing `Go usage` assertions to `Plan usage`.
- [ ] **Step 2: Run** `uv run pytest tests/test_gui_layout.py -q -k "on032 or on024"`. Expected: fails.
- [ ] **Step 3: Implement.** `usage_changed` calls the existing `scheduleUsageSummaryRefresh()`. Add `--harness-codex` and `--harness-codex-soft` to all six themes, next to the agy pair, and a `.harness-pill.codex` rule.
- [ ] **Step 4: Add an e2e scenario,** `test_codex_statusline_segment`: feed a summary with a codex bucket to the page's own `setUsageSummary`, assert the segment text in the focused pane, and assert the statusline stays inside the pane at the sandbox's default size.
- [ ] **Step 5: Run** the Step 2 command, then `uv run pytest -m e2e -q`. Expected: all pass.
- [ ] **Step 6: Commit** "Show Codex limits and usage in the GUI (ON-032)".

### Task 5: Count the terminal part of Claude sessions

**Files:**
- Modify: `bridge/claude_spend.py`, `tests/test_claude_spend.py`

**Interfaces:** no signature changes.

- [ ] **Step 1: Write failing tests:**
  - `test_terminal_part_of_a_bridge_session_counts`: an excluded session with one `sdk-py` and one `cli` record; only the `cli` record is counted.
  - `test_excluded_record_without_entrypoint_stays_excluded`
  - `test_terminal_part_in_subagent_file_counts`: the same rule for `<session>/subagents/agent-x.jsonl`.
- [ ] **Step 2: Run** `uv run pytest tests/test_claude_spend.py -q`. Expected: the first and third fail.
- [ ] **Step 3: Implement.** Stop skipping excluded files by name. For an excluded session, count a record only when `entrypoint` is a non-empty string other than `sdk-py`. Skip lines containing `"entrypoint":"sdk-py"` before parsing them in files named after an excluded session, because these files can be tens of MB.
- [ ] **Step 4: Run** the Step 2 command and `uv run pytest tests/test_server.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** "Count terminal turns of sessions Bridge also ran (ON-032)".

### Task 6: Backfill, live check and close-out

**Files:**
- Create: `tools/backfill_codex.py`
- Modify: `tests/test_codex_usage.py`, `docs/notes/operator-notes.md`, `AGENTS.md`

**Interfaces:**
- Consumes: `CodexImporter.scan(since_ts=..., include_compressed=True)`.
- Produces: `python tools/backfill_codex.py [--since YYYY-MM-DD] [--data-dir PATH] [--dry-run]`. `--since` defaults to the first of this month, local time. It prints rows, tokens and dollars. `--dry-run` works on a temporary copy of the ledger.

- [ ] **Step 1: Write a failing test,** `test_backfill_reads_compressed_logs`: run the tool in a subprocess under Python 3.14 against a temp Codex home and data folder with one `.zst` log, twice; one row both times. Skip when no Python 3.14 is found.
- [ ] **Step 2: Implement.** The tool adds the repo root to `sys.path` and exits with a clear message when `compression.zstd` is missing.
- [ ] **Step 3: Run the test.** Expected: pass.
- [ ] **Step 4: Dry run on the real logs:** `uv run --no-project --python 3.14 python tools/backfill_codex.py --dry-run`. Expected: about $38 plus any use since 2026-12-22 13:30, and the round table's two turns totalling 493,492 tokens and about $1.02. If not, stop and find out why.
- [ ] **Step 5: Copy `ledger.sqlite`** to `ledger.sqlite.before-codex` beside it using SQLite's backup API, then run without `--dry-run`. Run it a second time. Expected: 0 rows changed.
- [ ] **Step 6: Live check:** `read_live_limits` once against the real Codex (no model turn), compared with the newest log's figures.
- [ ] **Step 7: Run everything:** `uv run pytest -q` with the two deselects, then `uv run pytest -m e2e -q`. Expected: all pass.
- [ ] **Step 8: Close out.** Record results under ON-032's Agent notes and mark it `done`. Add this spec and plan to "Where things are" in AGENTS.md. Commit "Backfill Codex usage and close ON-032".
- [ ] **Step 9: Report** to the operator: results as run, anything skipped, and that Bridge needs a restart to pick up the change. Do not push.
