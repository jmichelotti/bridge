# Codex as a harness: implementation plan (ON-036)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Codex sessions in Bridge, at parity with Claude Code and opencode, on machines that have `codex`.

**Architecture:** A new adapter drives one `codex app-server` process per session through Bridge's
existing `AcpClient`. A pure mapping module turns Codex items and requests into Bridge events. The
ON-032 log importer stays the only writer of Codex usage.

**Tech Stack:** Python 3.12, asyncio, aiohttp; plain JS modules in the page; pytest.

**Spec:** `docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md`

**Execution:** native, in this session, in the worktree `.claude/worktrees/codex-harness`. The operator
waived the spec, plan and milestone stops for this work (ON-036). A fresh reviewer and a second round
table check the finished branch.

## Global Constraints

- No new dependency. `acp.py`, `agy*.py` and `opencode*.py` are not changed.
- No message to Codex ever carries a `sandbox` other than `read-only`, `permissions` on open or resume, `never`,
  `danger-full-access`, `dangerFullAccess`, `acceptForSession`, `acceptWithExecpolicyAmendment`,
  `applyNetworkPolicyAmendment` or an MCP `persist` choice.
- Bridge writes nothing under Codex's folder.
- Unit tests never run codex and never read the real `~/.codex`.
- Without `codex` on PATH, server replies are unchanged.
- "Cost unknown" is never zero. Codex turns are recorded only by the importer.
- Fixtures under `tests/fixtures/codex/` hold no private path, account data or MCP server name.

## Review Focus

1. A Codex update sends a message Bridge does not know: one card per method, and the session goes on.
2. The operator presses Interrupt or Stop in the first second, while Codex starts its MCP servers:
   the turn ends, nothing hangs (Task 3).
3. The usage limit is reached mid-turn: the error text is shown and the session can be resumed (Task 3).
4. A folder path with spaces or non-ASCII letters: opens, and edits show the right path (Task 3).
5. A session opened, never used, stopped and resumed: it opens, with a card saying nothing was saved
   (Task 3).

---

### Task 1: Mapping (`codex_map.py`)

**Files:** Create `bridge/adapters/codex_map.py`, `tests/test_codex_map.py`; fixtures `tests/fixtures/codex/*.jsonl`.

**Interfaces, produced:**

- `MODES: dict[str, Mode]`, `Mode(label, approval_policy, sandbox, reviewer, collaboration)`;
  `normalise_mode(name: str | None) -> str` (raises `ValueError` on an unknown name)
- `settings_params(thread_id, mode, model, effort) -> dict` and
  `settings_match(settings: dict, mode, model, effort) -> bool`
- `picker_options(models: list[dict], *, model, effort, mode, modes=None) -> list[dict]`
- `unwrap_command(command: str) -> str`
- `file_diffs(changes: list[dict]) -> list[dict]` in Bridge's `diff` shape
- `CodexMapState`, `map_notification(method, params, state, turn_id) -> list[Event]`
- `request_event(method, params, state, *, request_id, turn_id, outside) -> Event | None`,
  `request_reply(method, params, answer) -> dict`, `refuse_reply(method) -> dict | None`
- `blocks_to_input(blocks, skills) -> list[dict]`, `skill_commands(skills) -> list[dict]`
- `IGNORED_NOTIFICATIONS: frozenset[str]`

- [x] Write failing tests: modes and their four settings; Claude's mode names; commands unwrapped
  (`-Command 'x'`, `''` inside, `"x"`), and left alone when anything else follows; diffs for add,
  update, delete, move and several files; each fixture gives the events in the spec's table; every
  method in 0.179.0's schema is mapped or ignored; request replies never hold a standing permission.
- [x] See them fail, implement, see them pass, commit.

### Task 2: Blueprint tool limits (`codex_options.py`, with modes, settings and picker options)

**Interfaces, produced:** `ToolLimits(config: dict, read_only: bool, skills: bool)`;
`tool_limits(tools: list[str], mcp_servers: list[str]) -> ToolLimits` (raises `ValueError` naming the item).

- [x] Failing tests for every rule in the spec's Blueprints list, including the three built-in
  blueprints (`Read, Grep, Glob, Bash`, with and without `AskUserQuestion`).
- [x] Implement, pass, commit.

### Task 3: Adapter (`codex.py`)

**Files:** Create `bridge/adapters/codex.py`, `tests/test_codex_adapter.py`.

**Interfaces, produced:** `resolve_codex_argv(path: str) -> list[str]`;
`CodexAdapter(argv: list[str])` with `name = "codex"`, `capabilities()` → images only,
`open`, `probe_options(folder)`, `options_signature()`, `list_sessions` → `[]`; `CodexAdapterSession`
with the `AdapterSession` methods, `set_activity_callback`, and `harness_session_id` = thread id.

- [x] Write a scripted stand-in app-server (a Python child, as in `test_opencode_adapter.py`) that logs
  every message it receives and enforces the order initialize → initialized → thread → settings.
- [x] Failing tests for the spec's "Adapter tests" list and the Review Focus lines above. One test
  scans every message sent in every scenario for the forbidden values in Global Constraints.
- [x] Implement, pass, commit.

### Task 4: Session states, registration and usage

**Files:** Modify `bridge/session.py`, `bridge/ledger.py`, `bridge/app.py`, `bridge/server.py`, `bridge/manager.py`, `bridge/codex_usage.py`,
`bridge/codex_tracker.py`; tests in `test_session.py`, `test_app.py`, `test_server.py`, `test_manager.py`, `test_ledger.py`, `test_codex_usage.py`.

- `resolve_adapters` registers `codex` only when it is on PATH; never listed as unavailable.
- `on_turn` skips `ledger.record` for `codex` and wakes the import loop; imports never overlap.
- `session.py`: a self-started turn may begin while only message-answered cards are open; `answer`
  refuses a message-answered card.
- `parse_log` sets a row's `harness_session_id` to the log's root thread (`session_id` in its first
  record, else its own id). `Ledger.thread_totals(harness, harness_session_id) -> dict` sums them.
- `Manager.summaries` gives a Codex session `session_quota_dollars` and `session_unknown_turns` from
  `thread_totals`; an import that changed something pushes the session list.
- `CODEX_PRICES` gains the seven missing models.

- [x] Failing tests: registration with and without codex; replies without codex unchanged; one Codex
  turn in Bridge gives exactly one row; the import runs soon after a turn; prices.
- [x] Implement, pass, commit.

### Task 5: Page

**Files:** Modify `header.js`, `sessions.js`, `composer.js`, `store.js`, `cards.js`, `blueprints.js`,
`style.css` if needed; tests in `test_gui_layout.py`.

- Label `codex: "Codex"`; the effort-probe check covers codex; the pane's session figure reads
  `session: ~$0.04 plan`; a permission card shows `reason`; the blueprint editor's hint for Codex.

- [x] Failing tests, implement, pass, `-m e2e`, commit.

### Task 6: Live acceptance through the real window

- [x] The spec's live list, in a scratch repo, through `bridge.testkit` with the real adapter. Record
  versions and results in the spec. Fix what fails, test-first.

### Task 7: Documents and review

- [x] AGENTS.md rule and pointers, the spike notes, ON-036's agent notes, memory.
- [x] Second round table with gpt-6.3-astra (medium) on the finished diff, and a fresh reviewer.
- [x] Whole suite, `-m e2e`, final commit. Nothing is merged or pushed.
