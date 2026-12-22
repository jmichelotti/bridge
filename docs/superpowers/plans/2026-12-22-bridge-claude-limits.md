# Claude Usage Limits Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Show percent used of Claude's 5-hour and 7-day limits in the statusline, and switch Codex to percent used.

**Architecture:** A new `bridge/claude_limits.py` asks Claude Code for its limits over a short SDK connection and keeps the last reading. The server's existing limits loop runs for both trackers. The GUI shares one limits formatter between the two segments.

**Tech Stack:** Python 3.12, claude-agent-sdk, aiohttp, plain ES modules.

**Spec:** `docs/superpowers/specs/2026-12-22-bridge-claude-limits-design.md`

## Global Constraints

- No new dependencies. Unit tests never call Claude or Codex.
- No prompt is ever sent by the lookup; `setting_sources=[]`, `tools=[]`, `strict_mcp_config=True`.
- Amber at 70% used or more, red at 90% or more. Unknown is `—`, never 0%.
- Only percentages, labels and reset times leave the reply: no account details reach logs or the GUI.

## Review Focus

- A hung Claude start must not block opening sessions for long: the whole lookup is capped at 20 s (Task 2).
- The reply has no windows although limits are available: a failed lookup, keep the last reading (Task 2).
- Only one of the two windows is present: show that one (Task 2).
- A Claude window resets while the GUI is idle: its figure goes without a new summary (Task 3).
- Spend cap in amber while limits are fine: stays amber (Task 3).

---

### Task 1: Percent used for Codex

**Files:** Modify `bridge/codex_limits.py`, `bridge/gui/js/composer.js`, `bridge/gui/js/store.js`; tests `tests/test_codex_limits.py`, `tests/test_codex_tracker.py`, `tests/test_gui_layout.py`, `tests/e2e/test_scenarios.py`.

**Interfaces:** Produces the window shape `{label: str, minutes: int, used_percent: int | None, resets_at: float | None}`.

- [x] **Step 1:** Change the existing tests to `used_percent` and `codex: 5h 11% used · 7d 15% used · ~$38.30`; tones: 69 used ok, 70 warn, 90 crit; 104 clamps to 100.
- [x] **Step 2:** Run them; they fail on the missing key and old text.
- [x] **Step 3:** Rename the field, storing `max(0, min(100, round(used)))`; the tone uses the highest `used_percent`.
- [x] **Step 4:** Run them; they pass. Commit.

### Task 2: Look up Claude's limits

**Files:** Create `bridge/claude_limits.py`, `tests/test_claude_limits.py`; modify `bridge/server.py`, `bridge/app.py`, `tests/test_server.py`, `tests/test_app.py`.

**Interfaces:**
- Consumes: `expire_windows(limits, now)` from `bridge/codex_limits.py`.
- Produces: `ClaudeLimitsError`; `normalize_claude_limits(reply: dict, *, as_of: float) -> dict | None` (None when `rate_limits_available` is false, raises `ClaudeLimitsError` when no window is usable); `async read_claude_limits(cli_path: str, cwd: Path, *, timeout: float = 20.0) -> dict | None`; `ClaudeLimitsTracker(cli_path, cwd)` with `async refresh_limits() -> bool` and `limits(now) -> dict | None`; `build_app(..., claude_limits=None)`; `resolve_claude_limits(data_dir, *, fake, which)`. `CODEX_LIMITS_SECONDS` becomes `LIMITS_SECONDS`. The summary gains `month_by_harness.claude.limits`.

- [x] **Step 1:** Write failing tests: both windows normalized with epoch reset times; one window only; bad values; not available gives None; the lookup (stand-in client) sends only `get_usage`, uses the constrained options and always disconnects, also on error and timeout; a failed lookup keeps the reading marked `log`; change is reported once; the server puts limits in the summary, asks only with a window connected, and answers the summary while a lookup hangs.
- [x] **Step 2:** Run them; they fail on the missing module.
- [x] **Step 3:** Implement. API key and `CLAUDE*` variables are blanked through the SDK's `env` option (changed after review: the adapter's `_ENV_LOCK` scrub touched Bridge's own environment).
- [x] **Step 4:** Run them; they pass. Commit.

### Task 3: Show them in the statusline

**Files:** Modify `bridge/gui/js/composer.js`, `bridge/gui/js/store.js`, `tests/test_gui_layout.py`, `tests/e2e/test_scenarios.py`, `AGENTS.md`, `docs/notes/operator-notes.md`.

- [x] **Step 1:** Write failing tests: `claude: 5h 34% used · 7d 43% used · $1.00`; with a cap, `claude: 5h 34% used · 7d 43% used · $80.00/100 (80%)` in amber; red at 90 used beats an amber cap; no limits leaves today's text; hover has reset times; an expired window turns to `—` on its own.
- [x] **Step 2:** Run them; they fail on the text.
- [x] **Step 3:** Implement one shared limits formatter and expire both harnesses' windows in the store.
- [x] **Step 4:** Run unit tests, the whole suite, and `-m e2e`. One live lookup against the real Claude (no model turn).
- [x] **Step 5:** Point AGENTS.md at the spec, mark ON-034 done, commit.
