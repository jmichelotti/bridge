# Bridge: opencode as a third harness (ON-024)

Date: 2026-12-20. Status: **approved** by the operator on 2026-12-20, after the round table
`round-table/2026-12-20-opencode-harness-design/` (O10 fix accepted). History: the operator accepted the recommendations for D1–D4 on
2026-12-20 and asked that opencode run Agent Blueprints (D5, reworked below after a second
spike). A round table (gpt-6-astra, medium) reviews this design before final approval; on
2026-12-20 the operator accepted the coordinator's recommendations on its stage-04 objections
(O1–O4, O7, O9) and directed one more round. It follows the Stage 1 design
(`2026-12-11-bridge-design.md`), whose adapter boundary "must make a third one cheap", and the
Stage 2 design. Operator request and constraints: `docs/notes/operator-notes.md` ON-024.

## Intent

The operator's personal Windows machine has `opencode` (signed in to an OpenCode Go
subscription) and `claude`, and no `agy`. Their work machine has `claude` and `agy`, and no
`opencode`. Both pull the same `origin/main`. On the personal machine, Bridge should offer
opencode as a harness next to Claude Code, driven through `opencode acp`. On the work machine,
Bridge must look and behave exactly as it does today.

## Constraints (decided by the operator, 2026-12-20)

- Same `main` branch. opencode is registered **only when `opencode` is on PATH**, and is
  otherwise **hidden entirely**: not listed as unavailable, and absent from pickers, the
  statusline and the usage page.
- No new runtime dependencies.
- agy-only behaviour stays agy-only. Nothing from `agy_map.py` or the approval-rules engine is
  assumed for opencode.
- No forbidden permission flags or modes. Never edit opencode's own config or auth files
  (`~/.config/opencode/`, `~/.local/share/opencode/`, any `opencode.json`).
- "Cost unknown" is stored as unknown, never as zero. How OpenCode Go turns show up in the
  ledger is the operator's call (see "Decisions for the operator").
- Small one-turn live checks in a scratch folder need no yes. Anything long or multi-turn-heavy
  does. Unit tests never call opencode.

## What the spike showed (2026-12-20, this machine)

opencode 1.19.5 (`agentInfo: {"name": "OpenCode", "version": "1.19.5"}`), Windows 10 Pro,
OpenCode Go, mostly `opencode-go/deepseek-v4.1-flash` at effort `low`, in a scratch git repo
outside this repo, driven by `docs/spikes/opencode-acp/oc_probe.py`. Captures are in
`docs/spikes/opencode-acp/wire-01` to `wire-10b`. The spike used about $0.02 of Go usage.

**Process.** `shutil.which("opencode")` returns the npm shim `...\npm\opencode.CMD`, which runs
`...\npm\node_modules\opencode-ai\bin\opencode.exe`. The probe ran the real `.exe`. Closing
stdin ends the process cleanly (exit code 0, every run).

**`initialize`** (`wire-01`): `loadSession: true`; `promptCapabilities: {image: true,
embeddedContext: true}` (no audio); `sessionCapabilities: {close, fork, list, resume}`;
`mcpCapabilities: {http, sse}`; one auth method (`opencode auth login`). It has no
system-prompt `_meta` of any kind. A search of the binary's embedded source for `_meta` near
"system"/"prompt" found nothing either.

**`session/new`** returns `sessionId` (`ses_...`) and `configOptions` only, with no `models`
or `modes` blocks:
- `model` (category `model`): the 32 Go models as `opencode-go/<id>`, current value taken
  from the operator's `opencode.jsonc` (`opencode-go/deepseek-v4.1-flash`). The list changed
  between runs (opencode refreshes it).
- `effort` (category `thought_level`; **id `effort`**, where agy's is `thought_level`). Its
  choices depend on the model: deepseek and glm offer `low, high, max, default`, Claude Haiku
  5.5 adds `medium` and `xhigh`, and gpt-6-luna adds `none` (its default). A model's choices
  only appear after switching to it, in the `set_config_option` reply and in a
  `config_option_update`.
- `mode` ("Session Mode", category `mode`): `build` (default; "Executes tools based on
  configured permissions") and `plan` ("Disallows all edit tools"). These are opencode agents.
- `session/set_config_option` works for all three. A model change also sends
  `config_option_update`. Setting a model in one session did not change the default for the
  next new session.

**`available_commands_update`** arrives right after `session/new` and `session/load`: 27
commands with no `input` hints, being `init`, `review`, `customize-opencode` and the user's
skills (`~/.claude/skills` included). `/compact` is **not** listed, but typed as a prompt it
**works** (`wire-06`): the agent writes a summary, the result has `stopReason: end_turn` and no
`usage`, and the next `usage_update` shows context falling from about 14k to 668. `/clear`
was not tried.

**Streaming** (`wire-02`): `agent_thought_chunk` and `agent_message_chunk`, each with a
`messageId` (`prt_...` / `msg_...`).

**Tool calls** (`wire-02`, `-08`, `-09`):
- The first `tool_call` has **no `name`**, a `title` that is the tool's name (`read`, `edit`,
  `bash`, `todowrite`, `task`), a `kind` (`read`, `edit`, `execute`, `other`, `think`),
  `status: pending` and an **empty `rawInput`**.
- The next `tool_call_update` (`in_progress`) carries the real `rawInput`
  (`{filePath}`, `{filePath, oldString, newString}`, `{command, workdir}`, `{todos}`,
  `{description, prompt, subagent_type}`) and often a new title (the command line).
- `completed` updates carry `content` (text) and `rawOutput`. Edits also carry an ACP `diff`
  item (`path`, `oldText`, `newText`).
- `todowrite` is an ordinary tool call; no ACP `plan` update was ever sent.
- A `task` (subagent) call shows only as one tool call whose output names the child session.
  The child's own steps are not streamed.
- Tools the model reported having: bash, edit, glob, grep, list_mcp_resource_templates,
  list_mcp_resources, read, read_mcp_resource, searx_search (the operator's MCP server),
  skill, task, todowrite, webfetch, websearch, write.

**Permissions** (`wire-03`, `-09`, `-10a`, `-10b`):
- With the operator's config (which has no `permission` block), reads, edits, writes and shell
  commands inside the session folder ran **with no request**. **`git push` also ran with no
  request** (`wire-10a`: 0 requests).
- Reading a file outside the session folder, with the read tool or with `cat ../x` in bash,
  sends `session/request_permission` (opencode's `external_directory` rule). The `toolCall`
  has the same `toolCallId` as the tool call, `kind: "other"`, a title that is the directory or
  command, and a `rawInput` of `{filepath, parentDir}` (read) or `{command, directories,
  patterns}` (bash).
- Options: `once` (allow_once), `always` (allow_always), `reject` (reject_once).
- Allow once let the tool run. Reject failed the tool with "The user rejected permission to use
  this specific tool call." and the turn ended normally.
- Interrupting while a request was open (`wire-09`): `session/cancel` followed by the answer
  `{outcome: cancelled}` failed the tool, ended the turn with `stopReason: cancelled`, and the
  next prompt worked normally.
- One request used JSON-RPC id `0`, which `AcpClient` already handles.
- **`OPENCODE_CONFIG_CONTENT`** (an inline config opencode merges at launch, confirmed in the
  binary) with `{"permission":{"bash":{"git push*":"ask"}}}` made `git push` send a request
  (`wire-10b`: `kind: "execute"`, `rawInput: {command}`), and reject was honoured. The
  operator's own config (model, MCP server) still applied, so the inline config merges on top
  of it. No file was written.

**Questions and plans** (`wire-07`): there is no question tool and no plan-exit tool over ACP.
Asked to use a question tool, the model said it had none and asked in plain text. Plan mode is
just the `plan` agent, read-only, and there is no approval step.

**Usage and cost** (`wire-02`, `-03`, `-05`, `-06`, `-08`), checked against `opencode export`:
- `session/prompt`'s result carries `usage` (`inputTokens`, `outputTokens`, `totalTokens`,
  `thoughtTokens`, `cachedReadTokens`; there is no `cachedWriteTokens`), but **only for the
  turn's last model step**. opencode stores one assistant message per step. In `wire-02` the
  four steps used 25,072 input and 304 output tokens, and the result reported 244 and 23.
- One `usage_update` arrives per turn, before the result, with `used`, `size` (1,000,000) and
  `cost: {amount, currency: "USD"}`. `cost.amount` is the **session's running total** and
  matches the exact sum of opencode's per-step costs ($0.004043064 for `wire-02`'s four steps).
- The running total carries on across `session/load` (0.0031 → 0.0034 → 0.0039, `wire-05` to
  `-06`). Neither load nor resume reports it before the next turn.
- A cancelled turn returns zero `usage`, and its `usage_update` has `used: 0` with the cost
  **unchanged**. The partial step's tokens are never counted.
- A `task` subagent's cost is **not** included: the child cost $0.0017 on its own, and the
  parent's total for the whole turn was $0.00044.
- OpenCode Go's limits are set in dollars of usage (base plan: $12 per 5 hours, $30 a week,
  $60 a month, per opencode's docs). So `cost.amount` reads as Go quota used at opencode's
  price table, not money billed.

**Resume** (`wire-04`, `-06`, `-07`):
- `session/load` replays the history as notifications (`user_message_chunk`, thoughts, tool
  calls with their final input and output, text), all before its reply. It replays no
  `usage_update`.
- The load reply returns `configOptions` with the **session's model and mode kept**
  (glm-5.3-flash / plan), unlike agy, which resets them.
- `session/resume` returns the same `configOptions` with **no replay**.
- `session/list` returns each session's `title` (generated by opencode, such as "Append 'probe'
  to notes.txt; git status --short"). No `session_info_update` was ever sent.

**Images** (`wire-05`): an ACP image block was read correctly ("Red").

**Blueprints** (`wire-11a`, `-11b`, `-12`, plus `opencode debug agent` / `debug config`,
which are read-only):
- An agent defined inline in `OPENCODE_CONFIG_CONTENT` (`agent.<name>` with `mode: primary`,
  `prompt`, `tools`) **appears in ACP's `mode` choices** (`build`, `bridge-bp-test`, `plan`),
  and selecting it applies its prompt.
- But an agent `prompt` **replaces** opencode's base prompt. Asked the same three questions,
  the control (`build`) said it is opencode and has the `file_path:line_number` convention.
  The inline agent quoted its marker and said "no" to both.
- **`instructions`** (a list of files opencode appends to the system prompt) **appends**. With
  a file containing a marker line, the agent quoted the marker **and** kept the base prompt
  (`file_path:line_number` yes, named opencode yes).
- Inline `instructions` are **concatenated** with a project `opencode.json`'s list, and inline
  `permission.bash` objects are **merged key by key** with the project's (checked with
  `opencode debug config` in a scratch folder).
- Top-level `permission: {"edit": "deny"}` **removes** the edit tool: asked to edit, the model
  said no edit tool was available, and made no tool call. An agent's `tools: {"edit": false}`
  resolves to the same deny.
- opencode's resolved defaults deny `question`, `plan_enter` and `plan_exit`, and ask before
  reading `*.env` / `*.env.*`. That explains why no question or plan tool appeared over ACP.

**Follow-up checks during the round table** (`wire-13`, `-14`, `-14b`; opencode's embedded
source; all read-only or in the scratch repo):
- **Outside-folder deletes** (`wire-13`, all answered Reject): `rm ../x` sent a request (opencode
  parses the bash command's paths). **`powershell -NoProfile -Command "Remove-Item ../x"` and
  `cmd /c del ..\x` ran with no request.** Neither deleted its target, but only because the
  probe prompts carried a stray trailing `.`, which made `Remove-Item` fail and made `del` ask
  "Are you sure (Y/N)?" about the scratch repo itself. opencode does not see paths inside
  wrapped interpreters.
- **Removing tools** (`wire-14` against the control `wire-14b`): a top-level `permission`
  with `"searx_*": "deny"` removed the MCP tool `searx_search`. `edit` removed `edit` and
  `write`; `webfetch`, `websearch` and `task` removed those tools. Denying
  `list_mcp_resources`, `list_mcp_resource_templates` and `read_mcp_resource` by name did
  **not** remove them. opencode's source shows why: it checks `edit`, `write` and
  `apply_patch` against the `edit` key, and the three MCP resource tools against the `read`
  key. A tool is removed only when the **last** matching rule for its key is a `*`-pattern
  deny. Rules are evaluated **last-match-wins** (`findLast`).
- `opencode debug config` (read-only) prints the fully resolved config for a folder in about
  0.9 s. On this machine it shows no `permission` block, one MCP server (`searx`), and a
  `plugin` list.

### Task 9 live verification (2026-12-20)

Versions: opencode 1.19.5 (npm `.cmd` shim, signed in to OpenCode Go); Bridge branch
`bridge-opencode` at `ce46a0b`; Windows 10 Pro 10.0.19045; Python 3.12.13; model
`opencode-go/deepseek-v4.1-flash`, effort `low`, mode `build`.

How run: `uv run bridge --browser --data-dir <scratch>`, driven with Playwright. Browser mode
serves the same server and GUI files as the pywebview window; the window itself cannot be driven
by the automation tooling. Scratch git repo outside this repo, no remote, one file `notes.txt`,
with `outside.txt` one folder up. One opencode session, 6 turns, then Stop and Resume.

| Check | Outcome |
|---|---|
| Draft picker | OpenCode offered; 32 Go models; defaults deepseek-v4.1-flash / low / build. Pass |
| Streaming text, thinking, tool call with diff | Turn 1 edit tool: `read` and `edit +1 -0` cards with a rendered diff; reply streamed; opencode's title applied; context 14.2k/1.0M. Pass |
| Outside-folder read | Permission card (READ, full outside path) with Allow / Deny only; Allow once ran the read. Pass |
| `git push` | Permission card (BASH, `git push origin main`); Deny once, tool shown failed, turn ended. Pass |
| Interrupt | Pressed during streamed thinking: "Turn interrupted.", composer back to Send. Pass |
| Stop, Resume | No opencode process left after Stop; after Resume every earlier message, tool result and reply appears exactly once; context survived (turn 5 recalled the appended line). Pass |
| Usage row vs opencode | See table below. Pass |
| Probe cache after the session | Draft picker still offers per-model efforts (for example deepseek-v4.1-flash low/high/max/default). Pass |
| Logs | No warnings, errors or tracebacks in the data dir's logs; Bridge stderr empty; no opencode process left after Bridge exit. Pass |

Ledger versus `opencode export <sid>` (read-only), summed per user turn over assistant step costs:

| Turn | Ledger dollars (source) | opencode export |
|---|---|---|
| 1 | 0.002100804 (subscription) | 0.002100804 |
| 2 | 0.000224964 (subscription) | 0.000224964 |
| 3 | 0.000129258 (subscription) | 0.000129258 |
| 4 | unknown (interrupted) | 0.0 |
| 5 | unknown (first turn after resume) | 0.000080826 |
| 6 | 0.000063426 (subscription) | 0.000063426 |

Every exact row equals opencode's delta to the 9th decimal. Unknown rows are stored as unknown, not
zero (the statusline shows `+1?` and `+2?`), and tokens are stored NULL on every row. The usage page
shows OPENCODE with 6 turns, token cells "not reported", dollars "unknown" and Go usage about $0.0025.

**Off-PATH run:** opencode's shim folder removed from PATH (`opencode` not found) and a fresh empty
data dir. Zero visible "opencode" text in the main window, the harness picker (Claude Code,
Antigravity (unavailable)), the statusline or the usage page; the server's harness list was
`["claude"]`; zero lines containing "opencode" in the data dir's `logs\`. The static `index.html`
holds three "Go usage" header cells with the `hidden` attribute (display none), never shown. Pass.

**Review items recorded without code change:**
- M9: opencode 1.19.5 normalises a one-word `permission` value (for example `"allow"`) into
  `{"*": "allow"}` in the config from `opencode debug config`, so the branch that handles a bare
  string `permission` probably never fires. Fail-safe: a non-dict inherited permission adds no ask
  rules and a blueprint tool list is refused.
- M10: a restricted blueprint session needs an `agent` entry for its mode in opencode's resolved
  config; without one the open is refused (fails closed).
- M7 (deferred risk): if `opencode debug config` ever printed a JSON log line before the config
  object, Bridge would read that line as the config. Not seen in 1.19.5.
- Pre-existing hangs on this machine (not opencode, not fixed):
  `tests/test_manager.py::test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title`
  and `tests/test_claude_titles.py::test_recover_after_restart_backfills_existing_claude_titles_idempotently`
  hang under `uv run pytest -q`: `asyncio.run` cancels git branch-refresh tasks mid
  `create_subprocess_exec` and the Windows subprocess transport never finishes cancelling. Full-suite
  runs deselect both; the suite result is `443 passed, 2 deselected`.

## Design

### Isolation: what a claude + agy machine sees

- `resolve_adapters(fake, which, data_dir=None)` registers `"opencode"` only when
  `which("opencode")` returns a path. When it does not, nothing is added to `adapters` **or**
  to `unavailable`. Claude and agy keep today's "unavailable" behaviour. The new keyword
  `data_dir` (passed by `main`, and needed only for blueprint instructions) defaults to `None`,
  so existing callers and the existing `resolve_adapters` tests are unchanged
  (`paths.get("opencode")` is `None`).
- Everything above the adapters already works from `manager.adapters` and the `harnesses` op.
  Where opencode needs special handling, it is keyed on `"opencode"` being registered (server)
  or on `store.harnesses.opencode` existing (GUI). No new code path runs for a harness that is
  not registered.
- `usage_summary.month_by_harness` gains an `"opencode"` key only when the opencode adapter is
  registered. On the work machine the reply is identical to today's.
- `--fake` mode is unchanged.
- **Server replies stay byte-identical without opencode.** The new ledger fields are opt-in
  (see "Usage ledger"), so the `harnesses`, `list`, `usage`, `usage_summary` and session
  summary replies on a machine without opencode match today's exactly. Tests compare **whole
  replies** against today's code path, not just the absence of the word "opencode".
- **Retained data.** "Hidden entirely" describes a machine where opencode has never run (the
  work machine). On a machine where opencode was used and then taken off PATH, its past
  sessions stay listed, and resuming one is refused with the existing "Harness 'opencode' is
  not available" message. Its ledger rows stay in the usage tables as history.
- One manual check (plan, final milestone): launch Bridge with `opencode` off PATH and a fresh
  `BRIDGE_DATA_DIR`, as on the work machine, and confirm that no "opencode" text appears in the
  window, the harness pickers, the statusline, the usage page or the startup log.

### Launching opencode

- `resolve_opencode_argv(which)`: if `which("opencode")` ends in `.cmd` or `.bat` and the
  shim's folder has `node_modules\opencode-ai\bin\opencode.exe`, run that `.exe`. Otherwise run
  the path as found. The argument list is `[exe, "acp"]`. Running the `.exe` directly means
  `proc.kill()` reaches opencode itself, not a `cmd.exe` in front of it. The job object still
  catches everything when Bridge exits.
- The working directory is the session folder (as for agy). `--cwd` is not passed.
- **Resolved config first.** Before launching, the adapter runs `opencode debug config`
  (read-only, about 0.9 s) with the session folder as its working directory and Bridge's
  environment. This reads the config opencode will actually use: global, `OPENCODE_CONFIG`,
  project, `.opencode/` folders, any inherited `OPENCODE_CONFIG_CONTENT`, and
  `OPENCODE_PERMISSION`. Bridge never re-implements opencode's config search. The command has
  a 15-second limit. **If it fails, times out, or prints something that is not a JSON object,
  the session does not open** and shows that reason (operator ruling, 2026-12-20). Without the
  resolved config Bridge cannot add the ask rules safely, and opening anyway would let
  `git push` run unasked. On timeout Bridge kills the child and waits for it to exit. Error
  messages and the session log name the failure (exit code, timeout, "not a JSON object") but
  never include the resolved config's contents or any environment value.
- The environment is Bridge's own, plus `OPENCODE_CONFIG_CONTENT`: one JSON object holding
  whatever the rules below allow, namely the D4 ask rules and, for a blueprint session,
  `instructions` and the tool denies. If Bridge's environment already has an
  `OPENCODE_CONFIG_CONTENT`, Bridge merges into it:
  - its `instructions` list is kept, and Bridge's file is appended after it, the same
    concatenation opencode applies between config files;
  - any `permission` key it already sets is never replaced. If a blueprint's tool deny would
    have to replace one, the open is refused, naming the key;
  - a value that is not a JSON object refuses the open with that reason, rather than being
    dropped. That needs **one change to `bridge/adapters/acp.py`**: an optional `env` keyword
  on `AcpClient`, defaulting to `None` ("inherit", exactly today's behaviour). agy passes
  nothing. This is the only edit to shared ACP code, and a test pins the default.

### The adapter

These are new modules, `bridge/adapters/opencode.py` (adapter and session) and
`bridge/adapters/opencode_map.py` (pure mapping). They import `AcpClient` / `AcpError` and
agy's harness-neutral `blocks_to_acp_prompt` (text plus "Attached file:" lines plus image
blocks). **`agy.py` and `agy_map.py` are not changed.** The session lifecycle (prompt
watching, permission futures, interrupt, exit handling) follows the agy session's tested
pattern, but in its own class. That duplicates roughly 300 lines, and is the price of leaving
the work machine's agy path byte-for-byte as it is. A shared ACP session base can be pulled
out later, once a fourth ACP harness exists.

- `capabilities()`: `images=True, deny_note=False, app_rules=False`. With `app_rules` false,
  the approval setting is hidden and every request is shown, as for Claude.
- `list_sessions()`: `[]`, as for agy. Terminal-session resume stays a later stage.
- **Open (new):** `initialize` (no fs, no terminal, as agy), then `session/new {cwd,
  mcpServers: []}`, then `session/set_config_option` for `model`, `effort` and `mode` when
  `options` holds them (in that order: model first, because the effort choices depend on it).
  Then emit `options` and `commands`. Option names are Bridge's own (`model`, `effort`,
  `mode`), and the opencode ids are the same words.
- **Open (resume):** `session/resume` (no replay). Bridge falls back to `session/load` **only**
  when `initialize` does not list `sessionCapabilities.resume`, or `session/resume` fails with
  JSON-RPC `-32601` (method not found). Any other error (a missing session, auth, transport)
  is shown as the open's error. The fallback is `session/load`, with `replayed: true` on everything that arrives before the reply, which the
  Session drops as it does for agy. Then re-apply `model`, `effort` and `mode` as above. They
  survived in the spike anyway, but re-applying makes Bridge's recorded choice the truth.
- **Blueprint instructions and tools** (`append_system_prompt`, `tools`), delivered at
  launch with the same append behaviour as Claude and agy:
  - Instructions are written to a file in **Bridge's own data folder**, at
    `%LOCALAPPDATA%\Bridge\opencode\instructions\<sha256 of the text>.md` (written
    atomically; the same text always gives the same file). The file's absolute path goes into
    `OPENCODE_CONFIG_CONTENT.instructions`. opencode appends it to its own prompt, and to any
    `instructions` the operator's or the repo's config already lists. Nothing is written into
    the session folder or opencode's folders. The adapter takes the data folder as a
    constructor argument, and tests use a temp folder.
  - On resume the file is written again and passed again: opencode does not keep inline config
    between processes, so instructions are never duplicated (unlike agy's `_meta`).
  - **Tools.** opencode removes tools per permission **key**, which is coarser than Claude's
    per-tool lists. A blueprint's list (Claude tool names) is therefore treated as an allowlist
    over opencode's keys, and is **refused at open when it cannot be represented exactly**.
    It is never silently broadened.
    - The keys are: `read` (opencode's `read` plus its three MCP resource tools), `edit`
      (`edit`, `write`, `apply_patch`), `bash`, `glob`, `grep`, `list`, `webfetch`,
      `websearch`, `task`, `todowrite`, `skill`, and one `<server>_*` key for each MCP server
      in the resolved config.
    - Mapping: Read→`read`; Edit, Write, MultiEdit, NotebookEdit→`edit`; Bash→`bash`;
      Glob→`glob`; Grep→`grep`; LS→`list`; WebFetch→`webfetch`; WebSearch→`websearch`; Task,
      Agent→`task`; TodoWrite→`todowrite`; Skill→`skill`; `mcp__<server>__*`→`<server>_*`.
    - Every key the list does not reach is set to `"deny"`, which removes those tools (verified
      in `wire-14`). A deny can only tighten the operator's own rules.
    - Refused, because each would broaden the list: part of the edit group without all of it
      (Edit without Write, say); a single `mcp__<server>__<tool>` without the rest of that
      server; a name Bridge cannot map. The error names the item and what to list instead.
      The blueprint editor shows the same rule as a hint when opencode is the chosen harness.
    - Also refused, because opencode could re-allow what Bridge denies:
      - the resolved config's `plugin` list is non-empty (plugin tools cannot be listed, so
        they cannot be denied; this machine has none);
      - `OPENCODE_PERMISSION` is set in Bridge's environment (it merges after the inline
        config);
      - the agent behind the chosen mode (`build`, `plan` or another) has a **non-empty**
        `permission` or `tools` entry in the resolved config (agent rules are evaluated after
        top-level ones). An empty `{}` does not count: opencode resolves the operator's
        `build` and `plan` agents, which set only a model and variant, with
        `permission: {}`.
    - **Documented limit (accepted by the operator, 2026-12-20):** listing Read also leaves
      opencode's three MCP resource-reading tools available, because opencode checks them
      against the `read` key. The blueprint editor's opencode hint says so.
    - An agent entry whose `permission` or `tools` is present but not an object (malformed, or
      a shape Bridge does not recognise) counts as non-empty, so the launch is refused.
    - **Mode changes (round-table O10, accepted 2026-12-20).** opencode applies an agent's
      rules after the top-level ones, so switching mode mid-session could select an agent
      that restores a denied tool. In a session launched with a blueprint tool list, the
      adapter's `set_option("mode", value)` checks the target against the resolved config read
      at open. It refuses, **before** sending `session/set_config_option`, a mode whose agent
      has a non-empty `permission` or `tools`, a malformed one, or a mode with no agent entry
      in that config. The refusal is an `error` event naming the mode. The session keeps its
      current mode and its restrictions. Sessions without a tool list are not checked.
    - When `bash` is denied, no D4 ask object is added.
  - The alternative of a native inline agent (`agent.bridge-<slug>`, selected as the mode) was
    rejected for now, because its prompt **replaces** opencode's base prompt. That changes
    what a blueprint means, compared with Claude and agy.
  - A blueprint's model, effort and mode are passed as usual. A model name opencode does not
    know (such as `opus`) is rejected at open and shown as an error (Stage 1 rule).
- **Tool calls.** A live opencode `tool_call` arrives `pending` with an empty or partial
  input (`{}` for read/edit; `{cwd}` only for bash, as in `wire-02` and `wire-09`). The GUI
  draws a tool row from `tool_started` only and does not merge input from `tool_updated`. So
  the mapper **holds** each `tool_call` and emits exactly **one** `tool_started` per
  `toolCallId`:
  - At the first `tool_call_update` for that id. `input` is the update's `rawInput` if it is
    non-empty, otherwise the held one. `title` is the update's title if it is `in_progress`,
    otherwise the held title. `name` is the held first `title`, the tool's name. `shape` comes
    from `kind` (`read` → read, `edit` → edit, `execute` → command, anything else → other).
  - If that first update is already terminal (`completed` / `failed`, as in replayed history
    or a failure before any input), the mapper emits `tool_started` and then that update's
    `tool_updated`, so status, output and diff survive.
  - Any `tool_call` still held when the turn ends (prompt reply) or when the process exits is
    flushed as `tool_started` from its held data.
  - A second `tool_call` for an id already started becomes a `tool_updated`. A
    `tool_call_update` for an unknown id is mapped as for agy.
  - Event shapes are unchanged. Tests cover exactly one start per id, failure before input,
    terminal-first, and flushing at turn end.
- **Permissions:** each `session/request_permission` becomes `request_opened {kind:
  permission, answer_by: request, tool, outside_sandbox: false}`.
  - `tool.name` is the name remembered for that `toolCallId` (such as `bash`), or `"opencode"`
    if the call was never seen.
  - `shape` is `command` when `rawInput.command` is present (with `command` set), and `other`
    otherwise. An outside-folder read becomes `other` with `path` set to `rawInput.filepath`.
  - `raw` is the whole `rawInput`, so the card shows `directories` / `patterns`.
  - Answers: Allow picks the `allow_once` option and Deny picks `reject_once`. **`always` is
    never chosen**, consistent with Stage 1's "no persistent always-allow in this version".
  - Interrupt answers every open request `cancelled`, then sends `session/cancel`.
- **Questions and plans:** nothing to map. opencode asks in plain text and its turn ends
  `end_turn`, so the session goes idle ("done") like any finished turn. No message-answered
  cards.
- **Text, thinking, user replay:** as agy, keyed by `messageId`.
- **Context:** `usage_update` → `context {used, size}`, except that `used: 0` is ignored (it
  comes after a cancel and is not real).
- **Commands:** the reported list, plus one entry Bridge adds, `compact` ("Compact the
  conversation (summarise history)"), because it works but is not listed. A prompt starting
  `/compact` that ends `end_turn` emits `history_cleared {how: "compact"}` before
  `turn_done`. `/clear` is not added (not verified).
- **Title:** after the session's first turn that ends normally, the adapter calls
  `session/list {cwd}` and emits `title` with this session's title, unless it starts with
  "New session -". The call is local; it makes no model call. Bridge's existing
  manual-rename rules apply to it.
- **Unknown messages:** an unrecognised `sessionUpdate`, notification or request becomes an
  `error` event with the raw message, and the session carries on (Stage 1 rule).

### Picker options and the probe

- The picker cache works as for the other harnesses: options from the last session opened, or
  from a probe session opened in Bridge's own probe folder on first use or Refresh.
- Effort choices depend on the model. `Manager.probe` gains an optional hook: if the adapter
  has `probe_options(folder) -> list[dict]`, Manager calls that instead of `open(...)` +
  `close()`, and records the result the same way. Other adapters lack the hook, so their probe
  is unchanged.
  - `OpencodeAdapter.probe_options` opens a throwaway session in the probe folder, calls
    `set_config_option` for each model in turn (32 local calls, no model calls), records each
    model's effort choices as `choices_by_model` on the `effort` option (the field agy's
    effort option uses), and closes it.
  - The options it returns carry the **values reported by `session/new` before cycling**, so the
    picker's default model and effort stay opencode's real defaults. Only `choices_by_model`
    comes from the cycling. The opencode session itself needs no restoring: it is discarded,
    and choosing a model in one session did not change opencode's default for the next one
    (`wire-05` then `wire-07`).
  - Cycling never runs in a real session. The draft pane and new-session dialog then show the
    right efforts for whichever model is picked.
- In a live session, a model change brings the new choices in `config_option_update`.
- A probe session shows up in opencode's own session list (one per Refresh, under Bridge's
  probe folder). There is no ACP call that deletes one, and Bridge never touches opencode's
  database.

### Approvals: opencode's own rules, plus Bridge's ask list at launch

opencode sessions use **opencode's own permission rules**, the way Claude sessions use Claude
Code's modes. Every request opencode sends is shown, and the app never answers one itself.
The rules engine (`rules.py`) is not used.

The spike showed a problem. opencode's defaults allow every shell command, `git push`
included, and Stage 1's anti-goals say the operator approves pushes and merges themselves.
**Decision D4** proposes a fix that needs no file edit: Bridge launches `opencode acp` with
`OPENCODE_CONFIG_CONTENT` carrying `ask` rules for opencode's `bash` permission, taken from
Stage 1's `ask` list:

```json
{"permission": {"bash": {
  "git push*": "ask", "git merge*": "ask", "git rebase*": "ask", "git pull*": "ask",
  "git reset --hard*": "ask", "*--force*": "ask", "*--no-verify*": "ask",
  "git commit*--amend*": "ask",
  "powershell*": "ask", "pwsh*": "ask", "cmd *": "ask", "cmd.exe *": "ask",
  "*Remove-Item*": "ask"
}}}
```

- **Outside-folder deletes.** opencode's `external_directory` rule asked for `rm ../x`, but
  **not** for `powershell -Command "Remove-Item ../x"` or `cmd /c del ..\x` (`wire-13`). So the
  list asks for every `powershell` / `pwsh` / `cmd` wrapper and every `Remove-Item`. Commands
  wrapped any other way (`python -c`, `node -e`, a script) are still not seen. That is Stage
  1's accepted wrapped-command risk, carried into this design, and it is listed under Risks
  for the operator to rule on.
- Unlike Stage 1's list, `--amend --no-edit` also asks (a glob has no "except").
- The list lives in Bridge's code. A later version can move it into Bridge's settings if the
  operator wants to edit it.
- **Never weaken the operator's rules.** opencode merges the inline config over the
  operator's, key by key, and evaluates rules last-match-wins. So an added `"git push*":
  "ask"` could override the operator's own `"git *": "deny"`, a broad `"*": "deny"`, or a
  one-word `"bash": "ask"`. Bridge therefore adds the list **only** in these cases, where no
  rule of the operator's can cover shell commands:
  - `permission` absent: add the object above.
  - `permission` is the single word `"allow"`: add `{"bash": {...}}`. The other keys then fall
    back to opencode's defaults, which are stricter than "allow", never looser.
  - `permission` is an object with **no key containing a wildcard** (`*` or `?`) and no `bash`
    key: add the object above.
  - The same, but `bash` is the single word `"allow"`: add the object with `"*": "allow"` as
    its first entry, which keeps the operator's meaning.
  - In every other case (`permission` is `"ask"` or `"deny"`, any wildcard key, or `bash` as
    `"ask"`, `"deny"` or an object), add **nothing** and record that in the session log. The
    operator's rules govern. Treating any wildcard key as able to cover bash is deliberately
    conservative: Bridge does not try to reproduce opencode's matcher.
  - Resolved config unreadable: the session does not open (see "Launching").
- `OPENCODE_PERMISSION` (an environment variable) merges after the inline config, so it can
  override Bridge's additions, but never the operator's own rules. The operator's environment
  wins, as it should.

### Usage ledger and statusline

What opencode gives over ACP:
- an exact running cost total for the session, which is opencode's own price for the Go usage,
  excluding subagents;
- per-turn token counts that cover only the last model step.

The proposal (decisions D1–D3):

- **Per-turn cost: the baseline rules.** The adapter keeps `baseline` (the last trusted
  running total, or none) and `observed` (the latest `cost.amount` seen in the current turn,
  reset at each send).
  - A new session starts with `baseline = 0`. The spike's first `usage_update` equalled the
    first turn's exact cost.
  - A `usage_update` during a turn sets `observed`; the last one wins. One arriving between
    turns (never seen in the spike) sets `baseline` to its amount: it is the authoritative
    total, and any cost in between is left unattributed rather than misattributed. Nothing
    about the baseline is persisted, because resume never uses it (below).
  - At the turn's end (the prompt reply), the turn gets a figure **only** when all of these
    hold: it ended `end_turn`; the model at send time starts with `opencode-go/`; no `task`
    tool ran; there is a baseline; `observed` exists and is not below it. The figure is
    `observed − baseline`, with a **new `dollars_source = "subscription"`**. Anything else is
    `unknown`.
  - After every turn: if `observed` exists, `baseline = observed`. If it does not (a failed
    turn, or a turn with no update), `baseline` becomes **none**, because cost may have been
    spent unmeasured. The next turn is then `unknown`, and the turn after it is exact again.
    A total that went down is `unknown`, and `observed` becomes the new baseline.
- **Resume (operator ruling, 2026-12-20).** A resumed session starts with **no baseline**.
  opencode's total carries on across processes, but Bridge cannot see what happened between
  its last record and now (a between-turn update, a crash mid-turn). So the first turn after a
  resume is `unknown`; its `observed` total becomes the baseline, and later turns are exact.
  There is no seeding hook, and `session.py` is not changed for cost.
- **Late updates.** If opencode ever sent a turn's `usage_update` after that turn's reply and
  after Bridge had already sent the next queued prompt, it would count toward the next turn.
  Every capture has the update before the reply, so this is recorded as a risk, not handled.
- **Other providers.** opencode can be set up with other providers (pay-as-you-go Zen, API
  keys). Only models whose id starts with `opencode-go/` are recorded as `subscription`. Any
  other model's turns are `unknown`, since Bridge cannot tell over ACP what they bill.
- **Unknown, summarised:** cancelled, failed, no update, a turn after an unmeasured interval,
  the first turn after a resume, a non-Go model, and (D3) any turn that ran `task`, because the subagent cost is missing and
  the figure would be a lower bound shown as fact. The running total still moves on, so later
  turns stay exact.
- **Tokens (D2):** stored as unknown (NULL), not as the last-step figures, which undercount.
  The usage page shows "not reported" where every turn in a row has NULL tokens.
- **Money totals exclude subscription rows; the new fields are opt-in.**
  - `Ledger.totals`, `range_totals` and `session_totals` take a new keyword
    `with_quota=False`.
  - Without it they return exactly today's keys. `dollars` is money only: `SUM` over rows
    whose source is not `subscription`, which is a no-op where no such rows exist.
  - With it they add `quota_dollars` (the sum of `subscription` rows, null when there are
    none) and `untokened_turns` (rows with NULL `input_tokens`), so "not reported" can be told
    apart from zero.
  - The server passes `with_quota=True` only when the opencode adapter is registered, so a
    machine without opencode gets byte-identical replies.
  - Session summaries gain `session_quota_dollars` only for opencode sessions.
  - The usage summary's `today` / `month` totals and the Claude spend cap never mix in Go
    usage. `unknown_turns` keeps its meaning.
- **Statusline:** when opencode is registered, one more segment, `opencode: $0.42 Go`, with
  the tooltip "OpenCode Go usage this month at opencode's list prices, counted against your Go
  limits; not billed per turn". Unknown turns are flagged as for agy (`+N?`). There is no cap.
- **Usage page and panes:** the by-harness / by-model / by-folder tables show a "Go usage"
  column only when some row has `quota_dollars`. An opencode session's spend reads `$0.004
  Go`.

### GUI changes (small, keyed on opencode being present)

- `HARNESS_LABELS` in `header.js` and `sessions.js`: `opencode: "OpenCode"`.
- The draft-probe check that today names `agy`/`claude` (an effort option without
  `choices_by_model` triggers a probe) also covers `opencode`.
- `normalizeModeForHarness`: opencode modes pass through unchanged (`build`, `plan`).
- The statusline segment, usage column and pane label described above.
- The blueprint editor's harness list is already built from `store.harnesses`, so opencode
  appears there only where it is registered.

### AGENTS.md changes (exact wording)

In "Where things are", after the Stage 2 plan bullet, add:

> - opencode harness (ON-024): design `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md`,
>   plan `docs/superpowers/plans/2026-12-20-bridge-opencode.md`. opencode is optional: Bridge
>   registers it only on a machine where `opencode` is on PATH and otherwise hides it entirely.

In "Rules that always apply", change

> - Harnesses are driven only through claude-agent-sdk and `agy acp`. No terminal scraping.

to

> - Harnesses are driven only through claude-agent-sdk, `agy acp` and `opencode acp`. No
>   terminal scraping.

change

> - Never use `--dangerously-skip-permissions`, ... Never edit `~/.gemini/antigravity-cli/settings.json`,
>   any Claude settings file, or any user repo's `.claude/agents/` directory.

to (only the second sentence changes; it gains opencode's files, and a sentence is added)

> - Never use `--dangerously-skip-permissions`, `toolPermission: always-proceed`, Claude's
>   `bypassPermissions`, or Claude's `allowed_tools` (use `tools` for blueprint tool restriction).
>   Never edit `~/.gemini/antigravity-cli/settings.json`, any Claude settings file, opencode's
>   own config or auth files (`~/.config/opencode/`, `~/.local/share/opencode/`, any
>   `opencode.json`), or any user repo's `.claude/agents/` directory. Bridge may hand opencode
>   extra `ask` rules, blueprint instructions and tool limits at launch through
>   `OPENCODE_CONFIG_CONTENT`. It writes nothing into opencode's folders or the session folder;
>   blueprint instructions go only in a file under Bridge's own data folder.

After the agy gate bullet, add:

> - opencode (personal machine, OpenCode Go flat subscription): small one-turn live checks
>   against `opencode acp` in a scratch folder outside this repo need no yes; anything long or
>   multi-turn-heavy needs the operator's yes first. Unit tests never call opencode; use the
>   recorded fixtures under `tests/fixtures/opencode/`.

Every other rule stays as it is.

### Testing

- **Fixtures:** `tests/fixtures/opencode/*.jsonl`, cut from the sanitised spike captures (the
  agy fixture format: one received JSON-RPC message per line). They cover session open
  (`configOptions`, commands), a read/edit/bash turn with a diff, an outside-folder permission
  (allow and reject), a bash permission from the inline ask list, a cancel with a held request,
  a `task` turn, `/compact`, load replay, and per-model effort changes.
- **`opencode_map` unit tests** against those fixtures: the deferred `tool_started`, names,
  shapes, the permission tool, the cost delta and unknown cases, ignoring `used: 0`, commands
  plus `compact`.
- **Adapter tests** with stub ACP child processes, as `test_agy_adapter.py` does: open (new /
  resume / resume falling back to load), the `OPENCODE_CONFIG_CONTENT` the stub receives (the
  ask rules; the instructions path and file contents; the tool denies; bash deny replacing the
  ask object; refused tool lists), the `debug config` call (timeout, failure, non-JSON all
  refuse the open), permission allow, deny and cancel, interrupt, the cost baseline (including
  no baseline after resume), the title after the first turn, and the probe's model cycling.
- **Isolation tests:**
  - `resolve_adapters` with and without opencode: no `unavailable` entry, the existing tests
    unchanged, and the argv resolution for the shim.
  - The `harnesses` and `usage_summary` replies with no opencode contain no "opencode" string
    anywhere.
  - A node-run GUI test: no opencode statusline segment without `month_by_harness.opencode`.
- **Ledger tests:** the subscription source, money totals excluding it, opt-in
  `quota_dollars` / `untokened_turns`, and today's exact keys when `with_quota` is off.
- **Cost baseline tests:** a failed turn with no update invalidates the baseline (the next turn
  is unknown, the one after is exact); the last of several updates wins; an update between
  turns re-baselines; a decreasing total; `/compact` (an update but no `usage`); cancel; a
  `task` turn; a non-Go model; the first turn after a resume is unknown, and the next exact.
- **Config overlay tests** against fixture `debug config` outputs: absent `permission`;
  `bash: "allow"`; `bash: "ask"`; `bash: "deny"`; an operator bash object (nothing added);
  `permission: "allow"`; `permission: {"*": "deny"}` and other wildcard keys (nothing added);
  unreadable, timed-out or non-object config (open refused); an inherited
  `OPENCODE_CONFIG_CONTENT` whose `instructions` are kept with Bridge's file appended, whose
  permission keys are never replaced (a blueprint deny that would replace one is refused), and
  one that is invalid (open refused).
- **Probe tests:** the returned `model` / `effort` values are the pre-cycling ones, and
  `choices_by_model` covers every model.
- **Blueprint tool tests:** an exact list such as Read/Grep/Glob gives the expected denies,
  including `read`-key and MCP-server denies; partial edit group, partial MCP server and
  unmappable names are refused with the named item; also refused when plugins are configured,
  when `OPENCODE_PERMISSION` is set, or when the mode's agent has non-empty or malformed
  permission or tools (an empty `{}` is allowed).
- **Mode-change tests (O10):** in a restricted session, switching to a mode whose agent has its
  own rules, a malformed entry, or no entry is refused with no `session/set_config_option`
  sent, and the mode stays as it was; switching to `plan` with `permission: {}` goes through;
  an unrestricted session switches freely.
- **`debug config` hardening tests:** a timeout kills and reaps the child; error text never
  contains config or environment values.
- **The `AcpClient` `env` default** keeps inheriting the environment.
- `uv run pytest -q` in full at each milestone.

### Live verification (done means)

On this machine, through the Bridge window, one short opencode session in a scratch folder
should show:
- streaming text and thinking;
- a tool call with a diff;
- a permission card (an outside-folder read, plus `git push` in a repo with no remote if D4 is
  approved), allowed once and denied once;
- an Interrupt;
- Stop, then Resume, with no duplicated history;
- a usage row that matches opencode's own total (checked with `opencode export`, read-only).

Then one launch with `opencode` off PATH, as described above. Results, with versions, go into
this document's spike section and ON-024's agent notes.

## Decisions for the operator

- **D1, how opencode cost is shown.** Recommended: record opencode's own per-turn figure (the
  delta of its running total) as a new `subscription` source, shown as "Go usage" and kept out
  of spend totals and the Claude cap.
  - Alternative (b): every opencode turn's dollars unknown.
  - Alternative (c): treat it as ordinary reported dollars, mixed into spend.
- **D2, tokens.** Recommended: store them as unknown, because ACP only gives the last step's
  tokens.
  - Alternative (b): store the last-step figures labelled as partial.
  - Alternative (c): get exact per-turn tokens by running `opencode export <session>`
    (read-only) after each turn. It is exact, but adds an extra opencode process and a second
    or two per turn, and depends on export's format.
- **D3, turns that used a subagent (`task`).** Recommended: dollars unknown.
  - Alternative: record the parent-only figure, which undercounts.
- **D4, ask list.** Recommended: inject Stage 1's `ask` patterns through
  `OPENCODE_CONFIG_CONTENT` at launch (no file edits; skipped when the operator's
  `permission.bash` is a plain string), which needs the optional `env` on `AcpClient`.
  - Alternative: rely only on opencode's own config. Then `git push` runs unasked unless the
    operator adds rules to their own `opencode.jsonc`.
- **D5, blueprints (reworked at the operator's request, 2026-12-20).** opencode runs
  blueprints: instructions are appended through an `instructions` file in Bridge's data
  folder, and tool lists become permission denies (see "The adapter").
  - The rejected alternative was a native inline opencode agent, whose prompt replaces
    opencode's base prompt.

D1–D4 were accepted as recommended on 2026-12-20.

## Risks

- **opencode moves fast.** These facts hold for 1.19.5. Tool titles, the empty first
  `rawInput`, the cost semantics, or `OPENCODE_CONFIG_CONTENT` could change, so the mapper
  fails loudly on what it does not recognise.
- **The Go "$" figure is opencode's price table, not the Go meter itself.** They should agree,
  since Go's limits are set in usage dollars, but Bridge cannot check that over ACP.
- **The ask list is leaky** (as in Stage 1), and the operator's own opencode config can still
  allow more than Bridge would.
- **Probe sessions pile up** in opencode's own session list.
- **Duplicated ACP session code** in `opencode.py` and `agy.py` can drift. This is accepted to
  keep agy untouched.
- **Wrapped commands** (`python -c`, `node -e`, scripts) bypass both opencode's
  outside-folder check and the ask list (`wire-13` shows the gap for PowerShell and cmd, now
  covered by the list). **Accepted by the operator on 2026-12-20**, as for agy in Stage 1.
- **Read includes MCP resource reads** on opencode; accepted by the operator as a documented
  limit, 2026-12-20.
- **Cost between turns** (never observed) is left unattributed rather than charged to a turn.
  **A late update** after a queued send (never observed) would be charged to the next turn.
- **`opencode debug config`** is a second, read-only opencode invocation per session open
  (about 0.9 s, 15-second limit). If its output format changes, opencode sessions stop
  opening, with the reason shown, until Bridge is updated. That fails closed, by the
  operator's ruling.
