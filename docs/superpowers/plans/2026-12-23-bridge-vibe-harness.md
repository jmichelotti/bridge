# Mistral Vibe as a harness: implementation plan (ON-037)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Mistral Vibe sessions in Bridge, at parity with Claude Code, opencode and Codex, on machines that have `vibe-app-server`.

**Architecture:** A new adapter drives one `vibe-app-server` process per session through Bridge's existing `AcpClient`, inside a
Windows job object of its own. A pure mapping module turns Vibe's history entries and patches into Bridge events. The adapter's
`usage` event is the only source of Vibe rows in the ledger.

**Tech Stack:** Python 3.12, asyncio, aiohttp, ctypes; plain JS modules in the page; pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md`

**Execution:** native, in this session, in the worktree `.claude/worktrees/vibe-harness`. The operator waived the spec, plan and
milestone stops for this work (ON-037). A second round table and a fresh reviewer check the finished branch.

## Global Constraints

- No new dependency. `agy*.py`, `opencode*.py` and `codex*.py` are not changed; `acp.py` gains one hook whose default does nothing.
- No message to Vibe ever carries `approve_for_session`, `approve_permanently`, a `pathScope`, `autoApprove: true`, the agent
  `auto-approve` or `smart-approve`, or a model or effort without `sessionOnly: true`.
- Bridge writes nothing under `~/.vibe` (or `VIBE_HOME`) and nothing in the session folder.
- Unit tests never run Vibe and never read the real `~/.vibe`.
- Without `vibe-app-server` on PATH, server replies are unchanged.
- "Cost unknown" is never zero. One Bridge turn makes one ledger row.
- Fixtures under `tests/fixtures/vibe/` hold no private path, account data, API key preview or connector list.

## Review Focus

1. A Vibe update sends a message, tool kind or field Bridge does not know: one card per thing, and the session goes on (Tasks 2 and 4).
2. The monthly allowance runs out mid-turn: the error text is shown, a queued message is kept, and the session is usable (Task 4).
3. The operator presses Interrupt in the first second, or twice, or just as the turn ends (Task 4).
4. The operator's `config.toml` is missing, has no allowlist, or is broken (Task 3).
5. A folder path with spaces or non-ASCII letters opens, and edits show the right path (Task 4).

---

### Task 1: A job object per session (`procjob.py`)

**Files:** Create `bridge/procjob.py`, `tests/test_procjob.py`. Modify `bridge/adapters/acp.py`, `tests/test_acp.py`.

**Interfaces, produced:** `CREATE_SUSPENDED: int`; `ProcessJob()` with `adopt(pid)` (raises `OSError`), `pids() -> list[int]`,
`strays(root: int, since: float | None = None) -> set[int]` (`since`: only processes created at or after this `time.time()`),
`end(pids)`, `close()`. `AcpClient`: class attribute `extra_creationflags = 0` and method `on_spawned(self, proc) -> None`, called right after the
process is created; an exception from it ends the process and fails `start()`.

- [x] Failing tests with real processes: closing the job ends a grandchild whose parent is gone; `strays` finds a wrapper and its worker once the shell above them is
  killed, and not one created before `since`; `end` never touches a process outside the job; a closed job is harmless; `AcpClient`'s defaults change nothing.
- [x] Implement, pass, commit.

### Task 2: Mapping (`vibe_map.py`)

**Files:** Create `bridge/adapters/vibe_map.py`, `tests/test_vibe_map.py`; fixtures `tests/fixtures/vibe/*.jsonl` cut from the probe captures.

**Interfaces, produced:**

- `apply_patch(entry: dict, ops: list[dict]) -> None`
- `VibeMapState(session_id: str, folder: str)` with `children: dict[str, str]` (child session id → agent tool id)
- `map_notification(method, params, state, turn_id) -> list[Event]`; `MAPPED_NOTIFICATIONS`, `IGNORED_NOTIFICATIONS: frozenset[str]`
- `finish_child(state, child_id, ok, turn_id) -> list[Event]`, `finish_checklists(state, turn_id)`, `close_open_tools(state, turn_id)`
- `callback_event(callback, state, *, request_id, turn_id) -> Event | None`
- `callback_output(callback, answer) -> dict`, `refuse_output(callback) -> dict`

- [x] Failing tests: text and reasoning stream as deltas, and an entry that arrives whole is shown once; every tool kind of 3.1.0; the diff of an edit and of a new file is shown before
  the approval card; failed, cancelled and refused tools; the checklist updates in place; an agent tool runs until its child has finished; a compaction checkpoint; the
  context meter; every notification of 3.1.0 is mapped or ignored; unknown ones and unknown kinds show one card each; approval and question cards (several answers, free text, a path outside the folder); outputs are only
  `approve`, `deny` or answers.
- [x] Implement, pass, commit.

### Task 3: Options, environment, trust and tool limits (`vibe_options.py`)

**Files:** Create `bridge/adapters/vibe_options.py`, `tests/test_vibe_options.py`. Modify `tests/conftest.py` (point `VIBE_HOME` at a temp folder).

**Interfaces, produced:**

- `MODES: dict[str, str]` (value → label); `normalise_mode(name: str | None) -> str` (raises `ValueError`)
- `vibe_home() -> Path`; `read_user_config(home: Path) -> dict` (missing file → `{}`; raises `ValueError` when broken)
- `session_env(config: dict, base: Mapping[str, str], agents_dir: Path, limits: ToolLimits | None) -> dict[str, str]`
- `write_mode_files(agents_dir: Path, instructions: str | None) -> dict[str, str]` (mode → Vibe agent name)
- `may_trust(status_reply: dict, folder: Path, home: Path) -> tuple[bool, str | None]` (trust it for this session; notice to show)
- `ToolLimits(enabled: list[str], subagents: bool, connectors: bool, mcp: bool, skills: bool)`, `mcp_conflict(entries: list[str], servers: list[str]) -> str | None`;
  `tool_limits(tools: list[str], mcp_servers: list[str]) -> ToolLimits` (raises `ValueError` naming the item)
- `picker_options(models: list[dict], *, model, effort, mode) -> list[dict]`; `choose(config_view: dict, model, effort) -> tuple[str, str | None]` (raises `ValueError`)
- `skill_commands(skills: list[dict]) -> list[dict]`; `blocks_to_message(blocks) -> list[dict]`

- [x] Failing tests: `ssh`, `ssh host` and `SSH.exe` leave the allowlist, `sshpass-notes.txt` style entries stay; shells and the two file tools always `ask`, `never` is kept; no allowlist → none sent;
  an existing `VIBE_TOOLS` or `VIBE_AGENT_PATHS` in Bridge's own environment is kept and tightened; TOML files with quotes, newlines, emoji and control characters in the instructions read back exactly;
  every trust case in the spec, a declined parent included; every rule in the spec's Blueprints list, the three built-in blueprints, and MCP names that cannot be told apart, in both directions.
- [x] Implement, pass, commit.

### Task 4: Adapter (`vibe.py`)

**Files:** Create `bridge/adapters/vibe.py`, `tests/test_vibe_adapter.py`.

**Interfaces, produced:** `resolve_vibe_argv(path: str) -> list[str]`; `VibeAdapter(argv: list[str], data_dir: Path, limits: VibeLimits | None = None)` with
`name = "vibe"`, `capabilities()` → images only, `open`, `probe_options(folder)`, `options_signature()`, `list_sessions` → `[]`; `VibeAdapterSession` with the
`AdapterSession` methods.

- [x] A scripted stand-in server (a Python child, as in `test_codex_adapter.py`) that logs every message, refuses unknown fields the way Vibe does, and ignores the mode on resume.
- [x] Failing tests for the spec's "Adapter tests" list and the Review Focus lines. One check scans every message of every scenario for the forbidden values in Global Constraints.
- [x] Implement, pass, commit.

### Task 5: Allowance, registration and usage

**Files:** Create `bridge/vibe_limits.py`, `tests/test_vibe_limits.py`. Modify `bridge/app.py`, `bridge/server.py`, `bridge/manager.py`; tests in `test_app.py`,
`test_server.py`, `test_manager.py`.

**Interfaces, produced:** `VibeLimits(argv, folder)` with `note(account_reply: dict, now: float) -> bool`, `async refresh_limits() -> bool` (its own short run, at most every 30 minutes),
`limits(now) -> dict | None` in the shape of `CodexTracker.limits`, window label `month`; `resolve_vibe_limits(data_dir, *, fake, which) -> VibeLimits | None`.

- `resolve_adapters` registers `vibe` only when `vibe-app-server` is on PATH; never listed as unavailable.
- Vibe is plan usage everywhere Codex is: quota sums, unknown turns left out of the spend totals, the pane's session figure.
- `_record_options` stores `accept-edits` as the next chat's mode; `tools` at launch only narrows a blueprint's list on Vibe too.

- [ ] Failing tests: registration with and without Vibe; replies without Vibe unchanged; one turn gives one row, an unknown one stays unknown; the two manager rules.
- [ ] Implement, pass, commit.

### Task 6: Page

**Files:** Modify `header.js`, `sessions.js`, `composer.js`, `store.js`, `usage.js`, `blueprints.js`, `style.css`, `themes.css`; tests in `test_gui_layout.py`.

- Label `vibe: "Mistral Vibe"`; the effort-probe check covers it; `normalizeModeForHarness`; `vibe: month 5% used · ~$0.15`; `session: ~$0.04 plan`; usage table; blueprint hint; a colour per theme.

- [ ] Failing tests, implement, pass, `-m e2e`, commit.

### Task 7: Live acceptance through the real window

- [ ] The Codex design's acceptance table and the operator's seven questions, first in throwaway homes, then through `bridge.testkit` with the real `~/.vibe`. Record versions and results in the
  spec. Fix what fails, test-first. Hash `config.toml` and `trusted_folders.toml` before and after.

### Task 8: Documents and review

- [ ] AGENTS.md rule and pointers, spike notes, ON-037's agent notes, memory.
- [ ] Second round table with gpt-6.3-astra (medium) on the finished diff, and a fresh reviewer.
- [ ] Whole suite, `-m e2e`, final commit. Nothing is merged or pushed.
