# Bridge opencode Harness Implementation Plan (ON-024)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Read `AGENTS.md` and the spec below first. Steps use checkbox (`- [ ]`) syntax: tick each one in this file as it is finished and commit this plan file with each task. Stop at the end of each Milestone (1–4) with a short report for operator review before starting the next.

**Goal:** Add opencode as a third Bridge harness driven through `opencode acp`, registered only where `opencode` is on PATH, so a claude + agy machine sees and behaves exactly as today.

**Architecture:** Three new modules beside the agy adapter, which stays untouched. `opencode_config.py` is pure launch logic: argv, the resolved config, the `OPENCODE_CONFIG_CONTENT` overlay, blueprint tool mapping and the mode check. `opencode_map.py` is pure ACP→event mapping and the cost tracker. `opencode.py` holds the adapter and session lifecycle on the shared `AcpClient`. The changes to shared code are small and opt-in: an `env` keyword on `AcpClient`, a `subscription` cost source plus a `with_quota` keyword on the ledger, a `probe_options` hook in `Manager.probe`, a `data_dir` keyword on `resolve_adapters`, and GUI branches keyed on `store.harnesses.opencode`.

**Tech Stack:** Python >=3.12,<3.14, uv, aiohttp, pywebview >=5.3, claude-agent-sdk >=0.2.193, sqlite3, pytest; no-build ES-module GUI tested through node in `tests/test_gui_layout.py`.

**Spec:** `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md` (approved 2026-12-20; round table `round-table/2026-12-20-opencode-harness-design/`). Wire captures: `docs/spikes/opencode-acp/wire-*.jsonl` (opencode 1.19.5).

## Operator pre-approvals (2026-12-20)

Given in chat before execution started. They apply to this plan only:
- **Execution:** subagent-driven (superpowers:subagent-driven-development), with a fresh
  implementer and a fresh reviewer per task, and a whole-branch review at the end.
- **Milestone stops:** waived for Milestones 1–3, overriding AGENTS.md's per-milestone stop
  for this plan only. Run the full suite at each milestone boundary anyway and note the result
  in the next task's commit body. **Stop once, before Task 9**, with a report covering
  Milestones 1–3. Stop earlier if a test fails that you cannot fix within the plan, a live
  check contradicts the spec, or a fixed name or shape cannot work as written (AGENTS.md "How
  to work").
- **Live checks:** Task 9 Step 3's Bridge-window session (about 6 turns, scratch repo outside
  this repo, `opencode-go/deepseek-v4.1-flash`, effort `low`) is pre-approved. Stop and ask if
  it would need more than about 10 turns. One-turn checks (the Milestone 2 smoke run) need no
  yes, per AGENTS.md.
- **Push:** approved only after the operator signs off on the final report (Task 9 Step 7).

## Global Constraints

- Windows only. Python >=3.12,<3.14. Runtime dependencies stay exactly `aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`.
- **Isolation:** opencode is registered only when `which("opencode")` returns a path; otherwise it appears nowhere — not in `adapters`, not in `unavailable`, not in any server reply, picker, statusline or usage page. Existing tests pass unchanged in meaning.
- `bridge/adapters/agy.py` and `bridge/adapters/agy_map.py` are not edited. `rules.py` is not used for opencode (`app_rules=False`).
- Never edit opencode's config or auth files (`~/.config/opencode/`, `~/.local/share/opencode/`, any `opencode.json`). Bridge writes nothing into opencode's folders or the session folder; blueprint instructions go only in `<data_dir>\opencode\instructions\<sha256>.md`.
- Never choose opencode's `always` permission option. No forbidden permission flags or modes (AGENTS.md).
- "Cost unknown" is stored as unknown (NULL), never zero. Go usage is `dollars_source = "subscription"` and never enters money totals or the Claude cap.
- Unit tests never call opencode or Claude; they use stub ACP children (`_stub_argv` pattern of `tests/test_agy_adapter.py`) and fixtures under `tests/fixtures/opencode/`. Small one-turn live checks in a scratch folder outside the repo need no yes; anything long or multi-turn-heavy needs the operator's yes.
- Test first. Run the tests that cover a change per task; `uv run pytest -q` once per milestone. Commit per task, imperative title, reference ON-024, no push.

## Review Focus

1. **opencode on PATH but broken** (`debug config` exits non-zero, hangs, or prints a banner before the JSON): the open is refused with a short reason and no config/env text, and the child is killed and reaped. Pinned in Task 3 (`test_read_resolved_config_*`).
2. **Two tool calls interleaved in one turn** (read and bash pending together, updates arriving out of order): each id gets exactly one `tool_started` with its own input, and nothing crosses ids. Pinned in Task 4 (`test_interleaved_tool_calls_keep_inputs_apart`).
3. **Session resumed after opencode was taken off PATH:** the session is still listed, and resume is refused with the existing "not available" message, with no crash in `summaries()` or `usage_summary`. Pinned in Task 7 (`test_retained_opencode_session_without_adapter`).
4. **A user `OPENCODE_CONFIG_CONTENT` already in Bridge's environment** (valid with its own `instructions`, or invalid JSON): its instructions are kept and Bridge's appended; invalid input refuses the open instead of being dropped. Pinned in Task 3 (`test_launch_config_inherited_*`).
5. **Model switched mid-session to a non-Go model**, then a turn: that turn is `unknown`, and the baseline still advances, so a later Go turn is exact. Pinned in Task 4 (`test_cost_non_go_model_unknown_then_exact`).

---

## File Map

```
bridge/adapters/acp.py              + env: Mapping[str, str] | None = None on AcpClient (Task 1)
bridge/ledger.py                    + "subscription" source; with_quota on totals/range_totals/session_totals (Task 2)
bridge/adapters/opencode_config.py  NEW pure launch logic + read_resolved_config (Task 3)
bridge/adapters/opencode_map.py     NEW pure mapping + CostTracker (Task 4)
bridge/adapters/opencode.py         NEW OpencodeAdapter / OpencodeAdapterSession (Tasks 5–6)
bridge/app.py                       resolve_adapters(..., data_dir=None) registers opencode (Task 7)
bridge/manager.py                   probe_options hook; session_quota_dollars (Task 7)
bridge/server.py                    with_quota opt-in; month_by_harness["opencode"] (Task 7)
bridge/gui/js/{header,sessions,store,composer,usage,blueprints}.js   opencode branches (Task 8)
tests/fixtures/opencode/*.jsonl     agent→client messages extracted from the spike (Task 4)
tests/test_acp.py, test_ledger.py, test_opencode_config.py, test_opencode_map.py,
tests/test_opencode_adapter.py, test_app.py, test_manager.py, test_server.py, test_gui_layout.py
AGENTS.md, docs/notes/operator-notes.md, spec spike section (Task 9)
```

## Shared Definitions (fixed contracts across tasks)

```python
# bridge/adapters/opencode_config.py
ASK_PATTERNS: dict[str, str]          # exactly the spec's 13 entries, in the spec's order, all "ask"
TOOL_KEYS: tuple[str, ...] = ("read", "edit", "bash", "glob", "grep", "list",
                              "webfetch", "websearch", "task", "todowrite", "skill")
CLAUDE_TOOL_TO_KEY: dict[str, str]    # Read→read; Edit/Write/MultiEdit/NotebookEdit→edit; Bash→bash;
                                      # Glob→glob; Grep→grep; LS→list; WebFetch→webfetch;
                                      # WebSearch→websearch; Task/Agent→task; TodoWrite→todowrite; Skill→skill
EDIT_GROUP: frozenset[str] = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
DEBUG_CONFIG_TIMEOUT: float = 15.0

class ConfigError(Exception): ...            # open refused; message is user-facing, never config/env text
class BlueprintRefused(ConfigError): ...     # names the offending item and what to list instead

@dataclass(frozen=True)
class LaunchConfig:
    content: dict[str, Any]      # becomes OPENCODE_CONFIG_CONTENT (json.dumps, compact)
    notes: list[str]             # session-log notes ("ask rules not added: ...")
    restricted: bool             # True iff a blueprint tool list was applied

def opencode_exe(found: str) -> str
def resolve_opencode_argv(found: str) -> list[str]            # [opencode_exe(found), "acp"]
def debug_config_argv(exe: str) -> list[str]                  # [exe, "debug", "config"]
async def read_resolved_config(argv: list[str], folder: Path, env: Mapping[str, str] | None = None,
                               timeout: float = DEBUG_CONFIG_TIMEOUT) -> dict[str, Any]
def ask_overlay(resolved: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]
def map_blueprint_tools(tools: list[str], resolved: dict[str, Any]) -> dict[str, str]
def mode_refusal(resolved: dict[str, Any], mode: str) -> str | None
def write_instructions_file(data_dir: Path, text: str) -> Path
def build_launch_config(resolved: dict[str, Any], *, mode: str | None,
                        instructions_path: Path | None, tools: list[str] | None,
                        inherited: str | None, opencode_permission_set: bool) -> LaunchConfig

# bridge/adapters/opencode_map.py
@dataclass
class OpencodeMapState: ...                  # held tool calls, started ids, tool names, task_ran
def options_from_config_options(config_options: list[dict[str, Any]],
                                effort_choices_by_model: dict[str, list[dict[str, str]]] | None = None
                                ) -> list[dict[str, Any]]   # same shape as agy_map.options_from_session
def map_update(update: dict[str, Any], state: OpencodeMapState, *, turn_id: str | None,
               replayed: bool) -> list[Event]
def flush_held(state: OpencodeMapState, *, turn_id: str | None) -> list[Event]
def permission_request_event(params: dict[str, Any], state: OpencodeMapState, *,
                             request_id: str, turn_id: str | None) -> Event
def permission_outcome(answer: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any]
COMPACT_COMMAND: dict[str, str] = {"name": "compact",
                                   "description": "Compact the conversation (summarise history)"}
class CostTracker:
    def __init__(self, baseline: float | None = 0.0) -> None
    def begin_turn(self, model: str) -> None
    def observe(self, amount: float) -> None   # inside a turn sets observed; between turns re-baselines
    def note_task(self) -> None
    def end_turn(self, stop_reason: str | None) -> dict[str, Any]   # Bridge usage dict + "cost_total"
```

Usage dict from `end_turn` (keys as `agy_map.usage_from_prompt_result`, plus `cost_total`): `model`, `input`/`output`/`cache_read`/`cache_write`/`thinking` all `None` (D2), `dollars` (float or `None`), `dollars_source` (`"subscription"` or `"unknown"`), `cost_total` (baseline after the turn, or `None`).

---

## Milestone 1: Invisible foundations

### Task 1: `AcpClient` `env` keyword

**Files:** Modify `bridge/adapters/acp.py`; Test `tests/test_acp.py`

**Interfaces:** Produces `AcpClient(argv, cwd, on_notification, on_request, on_malformed, *, env: Mapping[str, str] | None = None)`. `None` means inherit (today's behaviour); a mapping is passed whole to `create_subprocess_exec(env=...)`.

- [x] **Step 1: Write failing tests** `test_acp_client_env_default_inherits` (a stub child prints `os.environ.get("BRIDGE_ACP_ENV_PROBE")` as a notification; with the test process's `os.environ["BRIDGE_ACP_ENV_PROBE"]="inherit"` set by monkeypatch and no `env` given, the notification carries `"inherit"`) and `test_acp_client_env_mapping_replaces` (`env={**os.environ, "BRIDGE_ACP_ENV_PROBE": "given"}` → `"given"`).
- [x] **Step 2:** `uv run pytest tests/test_acp.py -q -k env` → FAIL (unexpected keyword `env`).
- [x] **Step 3:** Add the keyword; store `dict(env) if env is not None else None`; pass `env=` to `create_subprocess_exec`.
- [x] **Step 4:** `uv run pytest tests/test_acp.py tests/test_agy_adapter.py -q` → all pass.
- [x] **Step 5: Commit** `Add optional env to AcpClient for opencode launches (ON-024)`.

### Task 2: Ledger `subscription` source and opt-in quota fields

**Files:** Modify `bridge/ledger.py`; Test `tests/test_ledger.py`

**Interfaces:** Produces:
- `_resolve_cost` accepts `dollars_source == "subscription"` with a finite non-negative `dollars` and stores it as is; with `dollars` missing or invalid it stores `None, "unknown"`. A subscription row is never price-estimated.
- `totals(since_ts, group_by, *, with_quota=False)`, `range_totals(since_ts, *, harness=None, with_quota=False)` and `session_totals(session_id, *, with_quota=False)`.
- In every mode, `dollars` sums only rows whose `dollars_source != 'subscription'`. `unknown_turns` keeps its meaning (`dollars IS NULL`), and `turns` counts all rows.
- With `with_quota=True` each result also has `quota_dollars` (the sum over subscription rows, or `None` when there are none) and `untokened_turns` (rows with `input_tokens IS NULL`).

- [x] **Step 1: Write failing tests:**
  - `test_subscription_row_stored_as_reported_amount`: recording `{"model": "opencode-go/x", "dollars": 0.004, "dollars_source": "subscription", "input": None, ...}` stores `dollars == 0.004` and source `subscription`.
  - `test_money_totals_exclude_subscription`: one claude row at $1.00 estimated and one opencode subscription row at $0.50 → `range_totals(0)["dollars"] == 1.0`, `turns == 2`, `unknown_turns == 0`.
  - `test_with_quota_adds_fields`: the same rows with `with_quota=True` → `quota_dollars == 0.5` and `untokened_turns == 1`. Covers `totals` rows and `session_totals`.
  - `test_without_quota_keys_unchanged`: the key sets equal today's exactly (`{"dollars", "unknown_turns", "turns"}` for range/session; the nine keys for `totals` rows).
  - `test_subscription_invalid_dollars_unknown`: `dollars: "x"` → stored `None`, `unknown`.
- [x] **Step 2:** `uv run pytest tests/test_ledger.py -q` → new tests FAIL.
- [x] **Step 3:** Implement with `SUM(CASE WHEN dollars_source != 'subscription' THEN dollars END)`, plus the quota expressions only when `with_quota`.
- [x] **Step 4:** `uv run pytest tests/test_ledger.py tests/test_server.py tests/test_manager.py -q` → pass.
- [x] **Step 5: Commit** `Record OpenCode Go usage as a subscription source in the ledger (ON-024)`.

### Task 3: `opencode_config.py` — argv, resolved config, overlay, tool lists, mode check

**Files:** Create `bridge/adapters/opencode_config.py`; Test `tests/test_opencode_config.py`

**Interfaces:** Produces everything listed under `opencode_config.py` in Shared Definitions. The rules are the spec's ("Launching opencode", "Approvals", "The adapter → Blueprint instructions and tools"). The algorithms tests don't fully determine:

- `opencode_exe(found)`: if `found` ends with `.cmd` or `.bat` (case-insensitive) and `Path(found).parent / "node_modules/opencode-ai/bin/opencode.exe"` exists, return that path; otherwise return `found`.
- `read_resolved_config`: runs `argv` (in production `debug_config_argv(exe)`; tests pass a
  `[sys.executable, "-c", ...]` stub) with `cwd=folder`, `env=env`, stdin DEVNULL, `CREATE_NO_WINDOW` on Windows. Waits with `asyncio.wait_for(timeout)`. On timeout it kills the child, awaits `wait()`, and raises `ConfigError("opencode debug config timed out after 15 s")`.
  - Parsing: decode stdout as UTF-8 and parse from the first `{` with `json.JSONDecoder().raw_decode` (tolerates a banner). A non-dict result raises `ConfigError("opencode debug config did not print a JSON object")`. A non-zero exit raises `ConfigError(f"opencode debug config failed (exit {code})")`.
  - Messages never include stdout, stderr or env.
- `ask_overlay(resolved)`: returns `(None, note)` or `(bash_object, None)`, where `p = resolved.get("permission")`:
  - `p is None` → `(dict(ASK_PATTERNS), None)`;
  - `p == "allow"` → `({"*": "allow", **ASK_PATTERNS}, None)`. The caller puts it under `permission.bash`; other keys fall to opencode's defaults;
  - `p` is a dict with no key containing `*` or `?`: if `bash` is absent → `ASK_PATTERNS`; if `bash == "allow"` → `{"*": "allow", **ASK_PATTERNS}`;
  - anything else → `(None, "ask rules not added: your opencode permission rules govern shell commands")`.
- `map_blueprint_tools(tools, resolved)`: returns a deny map over `TOOL_KEYS` plus `f"{server}_*"` for each key of `resolved.get("mcp") or {}`. Every key the list does not reach maps to `"deny"`.
  - Mapping: `mcp__<server>` and `mcp__<server>__*` reach `<server>_*`.
  - Raises `BlueprintRefused` for a partial `EDIT_GROUP` ("list all of Edit, Write, MultiEdit, NotebookEdit, or none"), for `mcp__<server>__<tool>` ("list mcp__<server> to allow the whole server"), for an unknown server, and for any unmapped name.
- `mode_refusal(resolved, mode)`: `agent = (resolved.get("agent") or {}).get(mode)`.
  - No such agent → `f"mode '{mode}' has no agent in your opencode config"`.
  - For each of `permission` and `tools`: present and not a dict, or a non-empty dict → `f"mode '{mode}' has its own permission or tool rules"`.
  - Otherwise `None`.
- `write_instructions_file(data_dir, text)`: `data_dir/"opencode"/"instructions"/f"{sha256(text.encode()).hexdigest()}.md"`, written atomically (temp file + `os.replace`), UTF-8; returns the path.
- `build_launch_config(...)`:
  - Parse `inherited` (if not None) with `json.loads`; a non-dict raises `ConfigError("OPENCODE_CONFIG_CONTENT in Bridge's environment is not a JSON object")`. Start `content` from it.
  - Instructions: when `instructions_path` is given, `content["instructions"] = [*inherited_list, str(instructions_path)]`.
  - Tools: when `tools` is given (non-empty), first refuse if `opencode_permission_set` ("OPENCODE_PERMISSION is set"), if `resolved.get("plugin")` is non-empty ("opencode plugins are configured"), or if `mode_refusal(resolved, mode or "build")` returns a reason. Then merge the deny map into `content["permission"]`; a key already there raises `BlueprintRefused(f"OPENCODE_CONFIG_CONTENT already sets permission '{key}'")`.
  - Ask rules: unless the deny map set `bash`, call `ask_overlay`. If it returns an object and `content["permission"]` has no `bash`, set it; a returned note goes to `notes`. If the inherited content already sets `permission.bash`, add nothing and note that.
  - `restricted = bool(tools)`.

- [x] **Step 1: Write failing tests**, using fixture dicts written inline (shaped like `opencode debug config` output: `{"agent": {"build": {"model": "...", "permission": {}}, "plan": {...}}, "mcp": {"searx": {...}}, "plugin": []}`):
  - `test_opencode_exe_resolves_npm_shim` (tmp dir with `opencode.cmd` and `node_modules/opencode-ai/bin/opencode.exe`) and `test_opencode_exe_plain_path_unchanged`.
  - `test_read_resolved_config_ok_with_banner`, `test_read_resolved_config_nonzero_exit`, `test_read_resolved_config_not_object` and `test_read_resolved_config_timeout_kills_child` (stub argv `[sys.executable, "-c", ...]`; the stub prints a secret-looking marker and reads an env marker; the timeout test uses `timeout=0.5`, has the stub write its pid to a temp file, and asserts that pid is no longer running). Each failure test asserts the error text contains neither marker.
  - `test_ask_overlay_cases`, parametrised: `None` → ASK; `"allow"` → `"*": "allow"` first; `{"edit": "deny"}` → ASK; `{"bash": "allow"}` → `"*"` first; `{"*": "deny"}`, `{"bash": "ask"}`, `{"bash": {"git *": "deny"}}`, `"ask"`, `"deny"`, `{"searx_*": "deny"}` → `None` plus a note.
  - `test_map_tools_read_grep_glob` → `read`/`grep`/`glob` absent from the denies; every other key, including `searx_*`, is `"deny"`.
  - `test_map_tools_refusals`, parametrised: `["Edit"]`, `["mcp__searx__search"]`, `["mcp__nope"]`, `["Frobnicate"]` → `BlueprintRefused` whose message names the item.
  - `test_map_tools_whole_mcp_server`: `["Read", "mcp__searx"]` → `searx_*` not denied.
  - `test_mode_refusal_cases`: `build` with `permission: {}` → None; an agent with `permission: {"edit": "allow"}`, one with `tools: {"edit": True}`, one with `permission: "allow"` (malformed), and a missing mode → reason.
  - `test_write_instructions_file_idempotent` (same text → same path, contents equal; a different text → a different path).
  - `test_launch_config_plain`: resolved without permission → `content == {"permission": {"bash": ASK_PATTERNS}}`, `restricted False`.
  - `test_launch_config_bash_denied_omits_asks`: tools `["Read"]` → `content["permission"]["bash"] == "deny"`.
  - `test_launch_config_refuses_restricted_with_plugins_or_env_permission`.
  - `test_launch_config_inherited_instructions_appended`: inherited `{"instructions": ["a.md"]}` → `["a.md", <ours>]`.
  - `test_launch_config_inherited_permission_key_conflict_refused`.
  - `test_launch_config_inherited_invalid_refused`: `"not json"` and `"[1]"` → `ConfigError`.
- [x] **Step 2:** `uv run pytest tests/test_opencode_config.py -q` → FAIL (module missing).
- [x] **Step 3:** Implement `bridge/adapters/opencode_config.py`.
- [x] **Step 4:** `uv run pytest tests/test_opencode_config.py -q` → pass.
- [x] **Step 5: Commit** `Add opencode launch config: resolved config, ask rules, blueprint tools (ON-024)`.

### Task 4: `opencode_map.py` — fixtures, options, tool calls, permissions, cost

**Files:** Create `bridge/adapters/opencode_map.py`, `tests/fixtures/opencode/*.jsonl`; Test `tests/test_opencode_map.py`

**Interfaces:** Consumes `Event` (`bridge/events.py`) and `blocks_to_acp_prompt` (not here; Task 5). Produces the `opencode_map.py` definitions in Shared Definitions. Event payloads match agy's for the same kinds (see `agy_map.map_update`): `text`/`thinking` keyed by `messageId`, `tool_started {id, name, title, input, shape, ...}`, `tool_updated {id, status, output, diff}`, `context {used, size}`, `commands {commands}`, `user_message` on replay.

- [x] **Step 1: Extract fixtures.** Write a one-off scratchpad script (not committed) that reads `docs/spikes/opencode-acp/wire-NN-*.jsonl` and writes, for each `"dir": "in"` line, its `raw` JSON as one line. Outputs go to `tests/fixtures/opencode/`:
  - `handshake.jsonl` (wire-01)
  - `tools.jsonl` (wire-02)
  - `permission.jsonl` (wire-03)
  - `load_replay.jsonl` (wire-04)
  - `compact.jsonl` (wire-06)
  - `todo_task.jsonl` (wire-08)
  - `bash_perm_hold.jsonl` (wire-09)

  Check that `grep -ri "thunderhead" tests/fixtures/opencode` finds nothing.
- [x] **Step 2: Write failing tests** (loading fixtures with a `_load_jsonl` helper like `test_agy_map.py`):
  - `test_options_from_handshake`: the `session/new` result gives `model` (32 choices, value `opencode-go/deepseek-v4.1-flash`), `effort` (choices `low, high, max, default`) and `mode` (`build`, `plan`), each `midsession: True`.
  - `test_tool_started_held_until_first_update` (tools.jsonl): no `tool_started` for a pending `tool_call`. At its first update, exactly one `tool_started` with `name == "read"` (the held title), the non-empty `rawInput` as `input`, and `shape == "read"`. The `completed` update yields `tool_updated` with output, and the edit call carries a `diff`.
  - `test_bash_cwd_only_input_is_still_held` (bash_perm_hold.jsonl): the initial `{cwd}` input does not start the tool; the start carries `command`.
  - `test_terminal_first_update_emits_start_then_update` (synthetic: `tool_call` pending, then `tool_call_update` `failed` with no input) → `[tool_started, tool_updated(status="failed")]`.
  - `test_flush_held_at_turn_end`: a held call with no updates → `flush_held` returns one `tool_started`; a second flush returns `[]`.
  - `test_interleaved_tool_calls_keep_inputs_apart` (Review Focus 2): two pending calls, updates in the order B then A → each start carries its own input, one per id.
  - `test_replayed_tool_call_with_input_starts_at_once` (load_replay.jsonl, `replayed=True`) → every event has `replayed=True`, and user turns come through as `user_message`.
  - `test_permission_request_event` (permission.jsonl): `kind == "permission"`, `answer_by == "request"`, `outside_sandbox is False`, `tool.shape == "other"`, `tool.path` = `rawInput.filepath`, `raw` = the whole `rawInput`. For bash_perm_hold, `shape == "command"` with `command` set.
  - `test_permission_outcome_never_always`: allow → the `optionId` of the `allow_once` option; deny → `reject_once`; with no matching option → `{"outcome": "cancelled"}`. `always` is never returned.
  - `test_commands_include_compact`: an `available_commands_update` gives the reported commands plus `COMPACT_COMMAND`, which appears only once even when repeated.
  - `test_context_ignores_used_zero`: a `usage_update` with `used: 0` gives no `context` event; `used > 0` gives `context {used, size}`.
  - `test_task_tool_marks_state` (todo_task.jsonl) → `state.task_ran is True` after its `task` tool call.
  - Cost (Review Focus 5 included):
    - `test_cost_first_turn_exact`: new tracker, observe 0.004 → `dollars == 0.004`, `subscription`, `cost_total == 0.004`.
    - `test_cost_last_update_wins`.
    - `test_cost_no_update_invalidates_then_recovers`: turn 2 with no update → unknown, `cost_total None`; turn 3 → unknown, while its observed total becomes the baseline; turn 4 → exact.
    - `test_cost_between_turns_rebaselines`.
    - `test_cost_decrease_unknown`.
    - `test_cost_cancelled_unknown` (`stop_reason "cancelled"`).
    - `test_cost_task_turn_unknown`.
    - `test_cost_non_go_model_unknown_then_exact`.
    - `test_cost_resume_tracker_starts_without_baseline` (`CostTracker(baseline=None)`: first turn unknown, second exact).
- [x] **Step 3:** `uv run pytest tests/test_opencode_map.py -q` → FAIL.
- [x] **Step 4:** Implement `bridge/adapters/opencode_map.py`. Shapes from `kind`: `read` → read, `edit` → edit, `execute` → command, anything else → other. A `tool_call` for an id already started becomes a `tool_updated`. An unknown `sessionUpdate` becomes an `error` event holding the raw update.
- [x] **Step 5:** `uv run pytest tests/test_opencode_map.py -q` → pass.
- [x] **Step 6: Commit** `Map opencode ACP updates, permissions and Go cost to Bridge events (ON-024)`.

**Milestone 1 boundary:** `uv run pytest -q`; record the result (no stop, see pre-approvals).

---

## Milestone 2: Adapter, registration and isolation

### Task 5: `OpencodeAdapter` open, resume, send, permissions, interrupt

**Files:** Create `bridge/adapters/opencode.py`; Test `tests/test_opencode_adapter.py`

**Interfaces:**
- Consumes Tasks 1, 3 and 4, plus `blocks_to_acp_prompt` from `bridge.adapters.agy_map` (import only).
- Produces `class OpencodeAdapter` with `name = "opencode"`:
  - `__init__(self, argv: list[str], *, data_dir: Path | None = None, config_reader: Callable[[Path, Mapping[str, str]], Awaitable[dict[str, Any]]] | None = None)`. The default reader calls `read_resolved_config(debug_config_argv(argv[0]), folder, env)`; tests inject a fake.
  - `capabilities() -> Capabilities(images=True, deny_note=False, app_rules=False)`.
  - `list_sessions(folder) -> []`.
  - `open(folder, options, resume_id, emit) -> OpencodeAdapterSession`.
- `OpencodeAdapterSession` satisfies `AdapterSession` (`send`, `answer`, `interrupt`, `set_option`, `close`, `harness_session_id`).

Open sequence (spec "The adapter"):
1. Build the env: `dict(os.environ)` → read the resolved config (a `ConfigError` becomes `AdapterError` with the same message).
2. If `options` has `append_system_prompt`, write the instructions file. With `data_dir` None this raises `AdapterError("blueprint instructions need Bridge's data folder")`.
3. Call `build_launch_config(..., mode=options.get("mode"), tools=<split "tools" on commas, stripped>, inherited=os.environ.get("OPENCODE_CONFIG_CONTENT"), opencode_permission_set="OPENCODE_PERMISSION" in os.environ)` → set `env["OPENCODE_CONFIG_CONTENT"] = json.dumps(content)`.
4. `AcpClient(argv, folder, ..., env=env)` → `initialize` (same client capabilities as agy: no fs, no terminal).
5. `session/new {cwd, mcpServers: []}`, or for resume `session/resume {sessionId, cwd, mcpServers: []}`. Fall back to `session/load` only when `agentCapabilities.sessionCapabilities.resume` is absent or the error code is `-32601`; events before the load reply are marked `replayed=True`.
6. `session/set_config_option` for `model`, then `effort`, then `mode`, each only if present in `options` (`append_system_prompt` and `tools` are never forwarded).
7. Emit `options` and the cost tracker starts: `CostTracker(baseline=0.0)` for a new session, `CostTracker(baseline=None)` for a resumed one.
8. `LaunchConfig.notes` (for example, "ask rules not added") go to Bridge's log file (stderr, captured under `logs\`) as `bridge: opencode <folder>: <note>`. They are not chat events: the fixed event kinds have no notice kind, and an `error` event would read as a failure. This is how the plan carries out the spec's "record that in the session log".

Send / turn end: as `AgyAdapterSession.send` / `_watch_prompt` (same `turn_done` statuses, the same `error` on child exit).
- On the prompt reply: `flush_held` → `usage` (`tracker.end_turn(stopReason)`, model from the session's current `model` option at send time) → `history_cleared {how: "compact"}` if the prompt text started with `/compact` and `stopReason == "end_turn"` → `turn_done`.
- After the first turn that ends `end_turn`: `session/list {cwd}` and emit `title` with this session's title unless it starts with `"New session -"`. A failing list is ignored.
- `usage_update` notifications call `tracker.observe(cost.amount)` and map context via `map_update`.

Permissions:
- `session/request_permission` → `permission_request_event` → hold a future keyed by request id.
- `answer` → `permission_outcome`.
- `interrupt` → answer every open request `{"outcome": "cancelled"}`, then notify `session/cancel`.

- [x] **Step 1: Write failing tests** with stub children built by `_stub_argv` and a fake `config_reader` returning a fixture dict:
  - `test_open_new_applies_options_in_order`: the stub records calls; `set_config_option` order is model, effort, mode, and the stub's env `OPENCODE_CONFIG_CONTENT` equals the expected launch config.
  - `test_open_refused_when_config_unreadable`: the reader raises `ConfigError("x")` → `AdapterError("x")`, and the stub is never started.
  - `test_blueprint_instructions_file_and_env` (tmp `data_dir`): the file exists under `opencode/instructions`, holds the instructions text, and its path is in the env's `instructions`.
  - `test_resume_uses_session_resume_no_replay`.
  - `test_resume_falls_back_to_load_only_on_method_not_found`: `-32601` → load, with replayed events; a different error code → `AdapterError`, no load.
  - `test_streaming_tool_permission_allow_and_deny`: replays `tools.jsonl` and `permission.jsonl` turns. Asserts the event order, and that the reply option ids are `once` / `reject`.
  - `test_interrupt_cancels_open_permission_then_session_cancel`: the turn ends `interrupted`, with usage unknown.
  - `test_compact_prompt_emits_history_cleared`.
  - `test_title_from_session_list_after_first_turn`, and the `"New session -"` title is skipped.
  - `test_child_exit_mid_turn_emits_error_and_failed`.
  - `test_unknown_model_rejected_at_open`: the stub answers `set_config_option model=opus` with a JSON-RPC error → `AdapterError` naming the model; the child is closed.
  - `test_launch_notes_go_to_stderr_not_events`: an operator bash object in the resolved config → the stub env has no `permission.bash`, stderr gets the note, and no `error` event is emitted.
  - `test_unknown_update_becomes_error_and_session_continues`.
- [x] **Step 2:** `uv run pytest tests/test_opencode_adapter.py -q` → FAIL.
- [x] **Step 3:** Implement `bridge/adapters/opencode.py`. Follow the `AgyAdapterSession` structure (emit lock, `_check_alive`, `_on_exit`, prompt watcher) in its own class, without importing agy's session.
- [x] **Step 4:** `uv run pytest tests/test_opencode_adapter.py tests/test_agy_adapter.py -q` → pass.
- [x] **Step 5: Commit** `Add opencode ACP adapter (ON-024)`.

### Task 6: Mode guard (O10), `set_option`, and `probe_options`

**Files:** Modify `bridge/adapters/opencode.py`; Test `tests/test_opencode_adapter.py`

**Interfaces:**
- `OpencodeAdapterSession.set_option(name, value)`: names `model`, `effort` and `mode` map to the same config ids; any other name raises `AdapterError`.
  - When the session's `LaunchConfig.restricted` is True and `name == "mode"`, `mode_refusal(resolved, value)` is checked first. A reason raises `AdapterError(reason)` and emits `error {"message": reason}`, with **no** `session/set_config_option` sent.
  - A `config_option_update` re-emits `options`.
- `OpencodeAdapter.probe_options(folder: Path) -> list[dict[str, Any]]`:
  - opens a throwaway session (no options), records the `session/new` option values, then calls `set_config_option model=<m>` for each model choice and collects that reply's effort choices;
  - returns the options with the **pre-cycling** `value`s and `effort.choices_by_model = {model: choices}`, then closes.

- [ ] **Step 1: Write failing tests:**
  - `test_restricted_mode_change_refused_without_call`: launch config restricted; resolved has agent `custom` with `permission: {"edit": "allow"}`. `set_option("mode", "custom")` raises, the stub saw no `set_config_option`, and the session mode is unchanged.
  - `test_restricted_mode_change_to_plan_allowed`: `plan` has `permission: {}`.
  - `test_restricted_mode_change_unknown_or_malformed_refused`.
  - `test_unrestricted_mode_change_not_checked`.
  - `test_probe_options_keeps_initial_values`: the stub has three models with different effort lists. The result's `model.value` is the `session/new` value, `effort.value` is unchanged, and `choices_by_model` has all three.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** `uv run pytest tests/test_opencode_adapter.py -q` → pass.
- [ ] **Step 5: Commit** `Guard opencode mode changes in restricted blueprint sessions; add probe (ON-024)`.

### Task 7: Registration, probe hook, server opt-in, isolation tests

**Files:** Modify `bridge/app.py`, `bridge/manager.py`, `bridge/server.py`; Test `tests/test_app.py`, `tests/test_manager.py`, `tests/test_server.py`

**Interfaces:**
- `resolve_adapters(*, fake, which=shutil.which, data_dir: Path | None = None)`: when `which("opencode")` is truthy, `adapters["opencode"] = OpencodeAdapter(resolve_opencode_argv(path), data_dir=data_dir)`; otherwise nothing is added anywhere. `main` passes `data_dir=data_path`.
- `Manager.probe(harness)`: `hook = getattr(adapter, "probe_options", None)`; if callable, `captured = await hook(probe_dir)`, otherwise today's open/close path. It records options the same way.
- `Manager.summaries()`: for sessions whose harness is `"opencode"`, call `session_totals(..., with_quota=True)` and add `session_quota_dollars`. Other sessions are unchanged.
- `server.py`: `quota = "opencode" in manager.adapters`.
  - `usage` passes `with_quota=quota` to `totals`.
  - `usage_summary` passes `with_quota=quota` to its `today` and `month` `range_totals` calls, and adds `month_by_harness["opencode"] = ledger.range_totals(month_ts, harness="opencode", with_quota=True)` only when `quota`.

- [ ] **Step 1: Write failing tests:**
  - `test_resolve_adapters_opencode_present`: `paths` with all three → `"opencode"` registered and `unavailable == {}`.
  - `test_resolve_adapters_opencode_absent_never_unavailable`: claude + agy only → keys `{"claude", "agy"}`; `"opencode"` is not in `unavailable`.
  - `test_resolve_adapters_opencode_shim_argv`.
  - `test_probe_uses_probe_options_hook` (a fake adapter with the hook; `open` is never called).
  - `test_replies_identical_without_opencode` (`test_server.py`): seed a ledger with claude/agy rows; adapters claude + agy (fakes). Assert:
    - `harnesses` keys are `{"claude", "agy"}`, and `unavailable` is `{}`;
    - each `list` session's key set equals the 20 keys `Manager.summaries` builds today (no `session_quota_dollars`);
    - each `usage` row's key set is today's nine;
    - in `usage_summary`, `today`/`month` key sets are `{"dollars", "unknown_turns", "turns"}` and `month_by_harness` keys are `{"claude", "agy"}`;
    - the dollar values equal the seeded sums;
    - `"opencode"` occurs nowhere in `json.dumps` of any reply.
  - `test_usage_summary_with_opencode_has_quota`: an opencode subscription row → `month_by_harness.opencode.quota_dollars`, while `month.dollars` excludes it.
  - `test_retained_opencode_session_without_adapter` (Review Focus 3): a stored session with harness `opencode`, adapter absent → listed by `summaries()` (no `session_quota_dollars`); resuming it raises the existing "not available" `Refused`; `usage_summary` still succeeds.
- [ ] **Step 2:** run → FAIL. **Step 3:** implement. **Step 4:** `uv run pytest tests/test_app.py tests/test_manager.py tests/test_server.py -q` → pass, existing tests untouched.
- [ ] **Step 5: Commit** `Register opencode only when on PATH; opt-in quota fields (ON-024)`.

**Milestone 2 boundary:** `uv run pytest -q`; one small live smoke run (`uv run bridge` → New session → opencode → "say hi"), with its result recorded (no stop).

---

## Milestone 3: GUI

### Task 8: GUI support keyed on `store.harnesses.opencode`

**Files:** Modify `bridge/gui/js/header.js`, `sessions.js`, `store.js`, `composer.js`, `usage.js`, `blueprints.js`; Test `tests/test_gui_layout.py`

**Interfaces:**
- Consumes the server fields from Task 7 (`month_by_harness.opencode {dollars, quota_dollars, unknown_turns, turns, untokened_turns}`, rows' `quota_dollars` / `untokened_turns`, `session_quota_dollars`).
- Produces these changes:
  - `HARNESS_LABELS.opencode = "OpenCode"` in `header.js` and `sessions.js`.
  - `needsDraftProbe` (both files) also covers `"opencode"`.
  - `normalizeModeForHarness("opencode", m) === m`.
  - The `store.js` summary normaliser keeps `month_by_harness.opencode` only when present: `{quota_dollars, unknown_turns, turns}`.
  - `composer.js` adds the segment `{kind: "month-opencode", text: "opencode: $0.42 Go" (+N? when unknown_turns > 0), title: "OpenCode Go usage this month at opencode's list prices, counted against your Go limits; not billed per turn"}` only when `byHarness.opencode` exists.
  - `usage.js` adds a "Go usage" column only when some row has a non-null `quota_dollars`, and shows "not reported" for tokens where `untokened_turns === turns`.
  - The pane/session spend reads `$0.004 Go` from `session_quota_dollars`.
  - In `blueprints.js`, when opencode is the chosen harness, the tool-list hint reads: "opencode removes tools by group. List all of Edit, Write, MultiEdit and NotebookEdit or none, and whole MCP servers as mcp__<server>. Read also allows MCP resource reads."

- [ ] **Step 1: Write failing node-run test** `test_on024_opencode_gui_only_when_registered`, in the style of the existing node tests:
  - a statusline built from a summary without `opencode` has no segment containing "opencode", and the same summary with `opencode: {quota_dollars: 0.42, unknown_turns: 1, turns: 3}` gives `"opencode: $0.42 Go +1?"`;
  - `normalizeModeForHarness("opencode", "plan") === "plan"`;
  - the store normaliser drops nothing for claude/agy and adds no `opencode` key when it is absent;
  - the header/sessions labels map `opencode` to `"OpenCode"`;
  - the usage table renders no "Go usage" header when no row has `quota_dollars`.
- [ ] **Step 2:** `uv run pytest tests/test_gui_layout.py -q -k on024` → FAIL. **Step 3:** implement. **Step 4:** `uv run pytest tests/test_gui_layout.py -q` → pass.
- [ ] **Step 5: Commit** `Show opencode in the GUI where it is registered (ON-024)`.

**Milestone 3 boundary — stop here:** `uv run pytest -q`; whole-branch review; report on Milestones 1–3, with a screenshot of the draft pane harness picker showing OpenCode. Wait for the operator before Task 9.

---

## Milestone 4: Docs, live verification, push

### Task 9: AGENTS.md, live verification, off-PATH run, notes

**Files:** Modify `AGENTS.md`, `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md` (spike section: live results), `docs/notes/operator-notes.md` (ON-024 agent notes only)

- [ ] **Step 1:** Apply the spec's "AGENTS.md changes (exact wording)" verbatim: the "Where things are" bullet, the harness rule, the never-edit rule, and the opencode live-call bullet after the agy gate bullet. Leave every other line as it is (`git diff AGENTS.md` shows only those hunks).
- [ ] **Step 2:** `uv run pytest -q` → all pass; paste the summary line into the report.
- [ ] **Step 3: Live verification** in the Bridge window, in a scratch git repo outside this repo with no remote, using `opencode-go/deepseek-v4.1-flash` and effort `low`. This is one short session of about 6 turns, so it needs the operator's yes first, with the turn count stated. Check:
  - streaming text and thinking;
  - a tool call with a diff;
  - a permission card for an outside-folder read, allowed once;
  - `git push` asking, denied once;
  - Interrupt;
  - Stop, then Resume, with no duplicated history;
  - the usage row equals the turn's delta of opencode's total, compared with `opencode export <sid>` (read-only).
- [ ] **Step 4: Off-PATH run.** Launch Bridge with a PATH that excludes the opencode shim folder and `BRIDGE_DATA_DIR` set to a fresh temp folder. Confirm that no "opencode" text appears in the window, the harness pickers, the statusline, the usage page or `logs\` in that data dir.
- [ ] **Step 5:** Record the results, with versions, in the spec's spike section and in ON-024's agent notes. Mark ON-024 `done` only if Steps 2–4 all passed.
- [ ] **Step 6: Commit** `Document and verify opencode harness (ON-024)`.
- [ ] **Step 7: Push** after the operator signs off: `git push origin main` (no force, no rebase).

**Milestone 4 stop:** final report with test output, live results and the off-PATH check.
