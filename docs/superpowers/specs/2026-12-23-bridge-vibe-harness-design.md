# Bridge: Mistral Vibe as a harness (ON-037)

Date: 2026-12-23. Status: **approved in outline** by the operator in chat on 2026-12-23 (six approvals, see
ON-037), reviewed in the round table `round-table/2026-12-23-vibe-harness-design/` (gpt-6.3-astra,
medium) before building. It follows the Codex design (`2026-12-22-bridge-codex-harness-design.md`), whose
live acceptance table is what "parity" means here.

## Intent

The operator has Mistral Vibe on their personal PC, on Mistral's Student plan. They want to pick Vibe in Bridge,
pick a model, and use it in any folder, the way they use Claude Code, opencode and Codex.

**Would make it a failure:** Vibe acting outside the folder, committing, pushing or running `ssh` without
the operator seeing a card; anything of theirs in `~/.vibe` changed by Bridge; turns counted twice, or unknown cost shown
as zero; commands left running after Interrupt or Stop; or any difference on a PC where Vibe is not installed.

## Constraints

- `vibe-app-server` on PATH decides whether Vibe exists in Bridge. When it is missing, Vibe is hidden
  everywhere and server replies are unchanged, as for opencode and Codex.
- No new dependency. Vibe is driven only through `vibe-app-server` over stdio.
- Bridge never edits anything in `~/.vibe`. Vibe itself saves its sessions, logs and caches there, as it does
  for every Vibe session. Bridge may read `config.toml` and `trusted_folders.toml`.
- Auto-approve is never offered, and is switched off for the process.
- Bridge sends only `approve` and `deny`, never an answer Vibe remembers (`approve_for_session`,
  `approve_permanently`, a path scope).
- Model and thinking changes are always `sessionOnly`.
- Unit tests never run Vibe.

## Approaches

1. **`vibe-app-server` (chosen).** The interface Vibe's own terminal app uses. It has per-chat model picks,
   tool limits, confirmations, subagent control and exact usage. Cost: it is little documented and can change
   between versions; unknown fields are refused rather than ignored.
2. **`vibe-acp`.** Would reuse Bridge's ACP code. Rejected: changing the model or thinking level rewrites the operator's `config.toml`,
   it has no per-chat tool limits, and it hides why a request is asked.
3. **`vibe -p` (one-shot).** No cards, no questions, no interrupt.

## What was observed

vibe 3.1.0 (`uv tool`), Windows 10 Pro 19045, Student plan, 2026-12-23. Probes ran in scratch git repos, in
throwaway Vibe homes (`VIBE_HOME`), mostly with `glm-5-3` at `low`. The first round of them used 0.15% of the monthly allowance.
Points marked (RT) were tested because the round table asked.

**Protocol.** Newline-delimited JSON-RPC. `initialize` answers after about 3 s (Python start-up), a session
opens in about 1.5 s more. Errors carry string codes. A request with an unknown field fails with `invalid_params`.

**Writing to disk.**

| Action | `config.toml` | `trusted_folders.toml` |
|---|---|---|
| ACP: change thinking, then model | rewritten both times | unchanged |
| App server: start with a model, change mode, model, effort (`sessionOnly`) | unchanged | unchanged |
| App server: start with `trustWorkspace: true` | unchanged | unchanged |

**Settings changes.** `session/agent/update` and `config/model/write` answer with the whole runtime state
(active mode, model, effort, `bypassToolPermissions`) and a `status`: `applied`, or `pending` during a turn.
After `pending`, a switch from Accept edits to Ask already asked before the very next file write. An unknown model or
mode is refused; **an effort the model does not have is accepted**. A second new chat did not inherit the first
one's mode, model or tool limits.

**What asks.** In Ask: every edit, web access, MCP and connector call, background process, anything outside the
folder, and every command except a list of read-only ones. In Accept edits the same, but edits inside the folder run.
`git commit` and `git push` ask in both. The operator's own allowlist contains `ssh`, so `ssh host rm -rf x`
ran without a card in both modes. Vibe 3.1.0 has no Plan mode, and Smart Approve is not available to this account.

**Environment.** `VIBE_*` variables outrank the user's and a repo's `config.toml`. With
`VIBE_ENABLE_AUTO_APPROVE=false` the auto-approve mode is gone and cannot be switched to. A trusted repo whose
`.vibe/config.toml` sets `bypass_tool_permissions = true` and `bash` to `always` had both undone by
`VIBE_ENABLE_AUTO_APPROVE`, `VIBE_BYPASS_TOOL_PERMISSIONS` and `VIBE_TOOLS`. With `ssh` left out of the
allowlist in `VIBE_TOOLS`, `ssh` asked.

**Trust.** In a folder Vibe does not trust, a repo's `AGENTS.md` and `.vibe` settings are not read.
`trustWorkspace: true` trusts it for that session only. `workspace/trust/status` names what was found
(`AGENTS.md`, `.vibe/`), but does not tell a folder the operator declined from one never decided.

**Extra modes.** `VIBE_AGENT_PATHS` adds a folder of mode files. A mode file's `instructions` are added to
Vibe's own system prompt, together with the repo's `AGENTS.md`, and applied again after a resume.

**Requests.** An approval or question arrives as a `callback/call` request, which is acknowledged at once, and is
answered later with `callback/result`. It also appears as a `callback` history entry, whose state says when it was cancelled. A
question waits for as long as needed and accepts free text. The note sent with a denial does not reach the
model. An answer to a closed request fails with `callback_closed`.

**Interrupt.** `turn/interrupt` worked straight after `turn/start`, with a card open (the card is cancelled), and
during a command. With no turn it fails with `conflict`. **The interrupted command's child processes kept running**: Vibe
ends `bash.exe` but not the `sleep.exe` under it. Closing the server left them running too.

**Subagents** run in the same process with a session id of their own. The parent sees `session/childSessionUpdated` (status
and tokens) and the child's requests, but not its steps. They follow the parent's mode: a child's write asked in Ask, and did
not in Accept edits. A child **goes on working after its parent's turn has ended or been interrupted**, and
its requests still arrive. `session/subagents/interrupt` stops it. Its result does not start a new turn.

**Resume** kept the conversation. Tool limits passed on resume apply. **The mode passed on resume is ignored: the saved one
comes back** (RT), so it must be switched afterwards. `session/read` without resuming gives the status of the last turn. After the process was killed:
- with a card open, the resumed session still had its turn running, and **about a second later Vibe went on with it by
  itself**, with a new model call and a new card. Interrupting it at once stopped it before either. Resumed with a tool list that
  allows nothing, and left alone on purpose, it made neither its commit nor its next file, and asked nothing (RT). `session/read` had shown that
  turn as `interrupted`; a resume after that was idle, with its tools back.
- while text was streaming, the session came back as `failed`, and the next message worked.

**Usage.** `session/statsUpdated` carries running totals of input, cached and output tokens, and the prices of the active
model. The totals leave out subagents, compaction, and describing an image to a model that cannot see. **An interrupted model call is never counted**:
a story cut off after 2.5 s left the totals at 0, also later (RT). After a model switch during a turn, the prices change at once although the
turn stays on the old model (RT). Each
subagent's tokens and cost come from `session/subagents/read`. `account/read` gives the percentage of the monthly allowance
used, when it resets, and whether pay-as-you-go is on, without a model turn; it needs an open session.

**Other.** Images work on both models (Vibe describes them to GLM-5.3 through another model). `/<skill> text`
runs a skill. `session/compact` keeps the session id and runs outside any turn.

**Tool limits** (`enabledTools`). The model still sees every built-in tool, but calls to one not listed are refused by Vibe without
a card, through `run_typescript` too. Commands and files were tried. Subagents, background processes,
connectors and MCP are not covered by the list and have their own switches (`VIBE_ENABLE_SUBAGENTS`,
`VIBE_ENABLE_BACKGROUND_PROCESSES`, `VIBE_ENABLE_CONNECTORS`, `VIBE_ENABLE_MCP`). A subagent is held to its parent's list, also in a
resumed session (RT). An MCP tool is matched as `<server>_<tool>`: listing `files_peek` hid the server's other tool and every other server, but
**`files_*` also let through a server called `files_two`** (RT). Vibe offers no search tool: it searches through its shell.

## Design

### Files

- `bridge/adapters/vibe.py`: `VibeClient` (a small `AcpClient` subclass), `VibeAdapterSession`, `VibeAdapter`.
- `bridge/adapters/vibe_map.py`: pure mapping from Vibe's messages to Bridge events and replies.
- `bridge/adapters/vibe_options.py`: modes, environment, trust, picker options, blueprint tool limits, turn input.
- `bridge/procjob.py`: a Windows job object holding one session's processes.
- `bridge/vibe_limits.py`: the monthly allowance reading.
- `acp.py` gains one optional hook, called with the process right after it is created. Its default does nothing, and a
  test pins that. `agy*.py`, `opencode*.py` and `codex*.py` are not changed.

### One process per session, in a job

Each session runs its own `vibe-app-server` in the session's folder. The process is created suspended, put in a job object of
its own, then resumed, so nothing it starts can be outside the job.

- **Close:** end stdin, wait up to 3 s, then end everything left in the job.
- **Interrupt:** a stray is a process in the job that no longer hangs under `vibe-app-server`, because some process between them has ended; so a
  wrapper's own children count too. After the turn has ended, Bridge ends the strays created since the interrupted command (or subagent) began. A
  server that an earlier command started and detached is therefore left alone by Interrupt, and ended by Stop. (The first version compared with
  the strays there were when Interrupt was pressed. Live, that missed the command itself: Git Bash cuts the link to a program's parent while it runs.)
- If the job cannot be created, the open is refused.

### Environment

Set for every session, on top of Bridge's own environment:

| Variable | Value |
|---|---|
| `VIBE_ENABLE_AUTO_APPROVE`, `VIBE_BYPASS_TOOL_PERMISSIONS` | `false` |
| `VIBE_TOOLS` | for each shell tool (`bash`, `git_bash`, `powershell`): permission `ask` and the operator's own allowlist without `ssh`. For `write_file` and `edit`: permission `ask`, which the Accept edits mode lifts. A tool the operator set to `never` stays `never` |
| `VIBE_AGENT_PATHS` | the operator's own list, if set, plus Bridge's folder of mode files |
| `VIBE_ENABLE_BACKGROUND_PROCESSES` | `false`, always. Interrupt cannot tell a background server's processes from the interrupted command's in every case, so the operator decides whether to have them (round table O7) |
| `VIBE_ENABLE_SUBAGENTS`, `..._CONNECTORS`, `..._MCP` | `false` where a blueprint's tool list requires it |

So a tool set to `always` in the operator's or a repo's Vibe settings still asks in Bridge. The allowlist is read from the operator's `config.toml`. If that file exists but cannot be read, the open is refused. If it sets no
allowlist, `VIBE_TOOLS` carries none, and Vibe's own default applies, which has no `ssh`.

After opening and after every change, Bridge checks the runtime state: `bypassToolPermissions` must be false. Otherwise
the open is refused, or the session ends with a card.

### Modes

| Mode | Label | How |
|---|---|---|
| `accept-edits` | Accept edits | Vibe's own `accept-edits` |
| `ask` | Ask first | Vibe's own `ask` |
| `read-only` | Read-only | Bridge's mode file: `ask` with `write_file` and `edit` switched off |

- A new session starts in `accept-edits`, Vibe's own default, whatever the last session used.
- Other names: `acceptEdits`, `default` and `auto` become `accept-edits`; `plan` becomes `read-only`, so a read-only
  blueprint can move over. Anything else refuses the open. `auto-approve` and `smart-approve` are always refused.
- With blueprint instructions, all three are Bridge mode files carrying the instructions, named
  `bridge-<hash>-<mode>`. They are written to `<Bridge data>/vibe/agents/`, never to `~/.vibe` or the session folder.
- A change must come back with exactly the mode, model and effort asked for. A refusal keeps the old ones. No answer within
  10 s, or a different answer, ends the session with a card, because the mode in force is then unknown.
- Changes are applied one at a time, and no turn starts while one is waiting. A stricter mode applies at once, also during a turn.

### Trust

At open Bridge asks `workspace/trust/status`:
- trusted by the operator in Vibe: nothing to do;
- otherwise, if the only thing found is `AGENTS.md`, and the operator has not declined the folder in Vibe
  (`trusted_folders.toml`, nearest entry), the session opens with `trustWorkspace: true`;
- otherwise it opens untrusted, and if a `.vibe` or `.agents` folder was found, a notice says that the repo's own Vibe settings and
  `AGENTS.md` were not loaded, and that trusting the folder in Vibe changes that.

### Opening

1. `initialize`, `initialized`, `config/read` for the folder, trust status.
2. Check the chosen model and effort. An unknown one refuses the open and names the valid ones. Defaults are the operator's
   configured model and its configured level.
3. New: `session/start` with folder, mode, trust, tool limits, model, effort, `sessionOnly: true`. `cron` is always switched off, so
   a chat never wakes up and spends the allowance by itself.
4. Resume, in this order:
   1. `session/read` of the saved session. If its last turn did not complete, it may still be running as far as Vibe knows, so **settle it first**, in a
      process of its own with subagents, background processes, connectors and MCP all switched off: `session/resume` with a tool list that allows nothing, interrupt the turn at once, wait up to
      10 s for its end, then close that process. A notice says the unfinished turn was not continued. Vibe may make a model call before the interrupt reaches it, so a little of the allowance can go.
   2. `session/resume` with the real tool limits. If it does not come back idle, the open is refused.
   3. `session/agent/update` to the wanted mode, then `config/model/write` for the model and effort. Until then the saved mode is in force, but an idle
      session does nothing.
5. `runtime/read`, and check mode, model, effort and bypass.
6. Emit `options` and `commands`.

A request that arrives before all this is done is denied, and a turn that starts refuses the open. If the session is not found on resume, Bridge starts a new
one with a notice, as for Codex. Any other error is the open's error.

### Turns

- `send` starts a task, as for Codex, because the message loop must never wait for Vibe. `turn/start` carries text and images; "Attached
  file:" lines go in the text.
- `/compact` calls `session/compact`, shown as a turn. Any text after it is passed on. Vibe cannot stop a compaction, so Interrupt during one says so and lets it
  finish. Other `/text` is sent as typed, which runs a skill of that name.
- The turn ends at `turn/completed` for its id: `completed` → normal, `interrupted` → interrupted. `failed` (say, the allowance is used up) → an error
  card, and the turn is reported to Bridge as interrupted: `session.py` then closes its cards, keeps a queued message for the operator to send, and stays usable.
  Only a dead process is reported as failed. `stopReason` `limit` or `length` adds a card saying Vibe stopped early.
- **Ending is its own task.** The last figures need requests to Vibe, and the message loop cannot wait for its own replies. The turn stays Bridge's until they are
  in, for at most 5 s; after that its cost is unknown. Then the turn is cleared, and only then its end reported.
- While a subagent is running, the Bridge turn stays open after the parent's turn, so its cards have a turn to belong to.
- A turn Vibe starts by itself is shown as a new turn, as for Codex.
- Interrupt stops the parent's turn and, with `session/subagents/interrupt`, its subagents. The two are sent independently, so a parent that has just finished
  does not save its children, and the second is repeated while a child still runs. If all of it has not ended within 10 s, the session ends with an error card.
- Process exit during a turn: an error card and a failed turn.

### What the operator sees

Bridge keeps each history entry and applies Vibe's patches to it, then maps the difference.

| Vibe | Bridge |
|---|---|
| assistant message, reasoning | `text`, `thinking`, streamed |
| `shell` | a command tool with its output; `failed` on error |
| `file_edit`, `file_write` | an edit tool with its diff, shown as soon as it is proposed |
| `file_read` | a read tool |
| `todo` | one checklist tool per turn, updated in place |
| `subagent` | an agent tool that runs until the child has finished; the child's cards are nested under it |
| `user_question`, tool search, waiting | nothing (the card already shows it, or it is housekeeping) |
| other tools | a generic tool |
| compaction checkpoint | the "history compacted" divider |
| stats | the context meter |

A tool refused by the blueprint or denied by the operator shows as failed with the reason. The title is the first line of the first message, cut to 60
characters. Every notification of 3.1.0 is mapped or listed as known and ignored; anything else shows one error card per
method per session. `turn/retrying` is not shown.

### Requests

| Vibe asks | Card | Allow | Deny |
|---|---|---|---|
| approval | permission with the command, file or arguments, Vibe's reason, and any path outside the folder | `approve` | `deny` |
| question | question with options, several answers where allowed, and free text | the answers | – |

- `callback/call` opens the card; the history entry (for a child: its status) only closes it. A cancelled or expired one closes as lost, once, and never overwrites the operator's answer.
  The closing can be handled before the request, so closed ids are remembered and such a card is never shown. Neither is one from a child that is no longer running.
- Every card still open is closed before a turn's normal end is reported.
- A child's request is answered with the child's session id.
- Any other request from Vibe is refused, and an error card says what it was.

### Blueprints

- `append_system_prompt` → the mode files' `instructions`, also on resume.
- `tools` → `enabledTools`, plus the switches above. Refused calls never ask.
  - Read → `read_file`; Bash → the shell tools; Edit → `edit`; Write → `write_file`; TodoWrite → `todo`; AskUserQuestion →
    `ask_user_question`; Skill → `skill`; Task or Agent → subagents on, otherwise off.
  - MultiEdit and NotebookEdit need Edit in the list. `Grep`, `Glob` and `LS` need Bash, because Vibe searches through its shell.
  - WebSearch and WebFetch both or neither → Vibe's web tools and its web search connector. Neither → connectors off.
  - `mcp__<server>__<tool>` → exactly that tool. `mcp__<server>` or `mcp__<server>__*` → that server's tools. Vibe only sees `<server>_<tool>`, so a server called `files` with a tool `two_peek` and
    one called `files_two` with `peek` look the same. When the name of another server, not itself fully listed, makes an entry ambiguous in this way, the open is refused. That is checked against the operator's
    config, and again against the servers the open session reports. A server Vibe does not have is refused. No MCP entry → MCP off.
  - The list binds subagents too.
  - Any other name is refused.
- Without `Skill` no skill is offered, and the model cannot read one. A skill the operator types is still run by Vibe.
- A `tools` value given at launch can only narrow a blueprint's list, as on Codex.

### Picker

- `probe_options` runs `config/read` and opens no session. Efforts per model come from it.
- `_record_options` always stores `accept-edits` as the next chat's mode, as for Codex.
- `options_signature` is the size and time of the executable and of `config.toml`, so an update or a model the operator adds shows up.

### Usage

- The adapter's `usage` event is the only source of Vibe rows: one per Bridge turn, recorded by the server like opencode's, with source `subscription`.
- Tokens and cost are the difference of the running totals between the start and end of the turn, times the prices at its start, plus the
  same difference for each subagent. The totals at the end come from `runtime/read`.
- The cost is unknown, and the tokens that were counted are kept, when: the turn or a subagent was interrupted or failed; the model has no price; the model was changed during the
  turn; a subagent's cost cannot be read; the turn compacted; or an image went to a model that cannot see. Without any counted tokens, those are unknown too. So it is for `/compact`, and
  when the process died or the totals at the start are missing.
- On resume the totals start from what Vibe reports, so earlier use is never counted again.
- Statusline: `vibe: month 5% used · ~$0.15`. The percentage covers all Vibe use on the account, inside Bridge or not; the dollars are Bridge's own turns. A pane reads `session: ~$0.04 plan`.
  Vibe counts as plan usage everywhere Codex does, never as money spent.
- The allowance is read from an open session after each turn. Without one it is read when a window opens and then at most every 30 minutes, in a short
  `vibe-app-server` run with a throwaway session, because each run costs about 5 s of CPU.

Past sessions on a PC where Vibe was removed: as for opencode and Codex.

### Rules

AGENTS.md gets the text the operator approved (ON-037).

## Live acceptance (2026-12-23, vibe 3.1.0, Windows 10 Pro 19045)

Real Vibe in scratch git repos, `glm-5-3` at `low` unless said otherwise. "Window" means the real Bridge window through
`bridge.testkit`; the rest drove the adapter directly.

| Check | Result |
|---|---|
| Pickers: both models, efforts per model, three modes, the operator's own default model and effort | pass, window |
| Edit with a diff; commit card denied (no commit), then allowed (one commit) | pass, window |
| Question answered while Vibe waits | pass, window |
| Interrupt: 0.05 s after sending; while text streams; a running command (0.5 s, its `sleep.exe` gone too); with a card open; a subagent whose parent had finished, with its card open | pass, the command also in the window |
| Stop with a card open, then resume: context and mode kept, the unfinished turn not continued. After a Bridge restart: context and cost kept | pass, window |
| Process killed with a card open, then resumed: the command never ran, the conversation was kept | pass |
| Mode: a change is confirmed; Ask reaches a subagent already at work; a resumed session gets the mode asked for | pass |
| The next new chat starts in Accept edits with no tool limit, whatever the last one used | pass, window |
| Model changed between turns, and during one (cost unknown); image; typed skill; `/compact` | pass, the first in the window |
| Blueprint instructions kept on resume. Code Reviewer: Read-only, found the planted bug, changed nothing | pass, window |
| Tool-limited session: an edit is refused without a card | pass |
| Usage: one row per turn, an interrupted or stopped one with an unknown cost | pass, window |
| `config.toml` and `trusted_folders.toml` unchanged by every run; no Vibe or command process left after closing | pass |
| `vibe-app-server` off PATH: no "vibe" in the window, the harness list, the figures or the log | pass, window |

Not tried live: Windows 11, a used-up allowance (only against the stand-in server), pay-as-you-go, and connectors that need a sign-in.

**Known limits.** Opening takes about 5 s, and about 10 s when the last turn did not finish. The dollars miss what Vibe does not report:
an interrupted model call, a compaction, and describing an image to GLM-5.3. The percentage includes them. The steps of a subagent are not shown, only its cards and result.

## Not included

Vibe's background processes, picking up sessions started in a terminal, steering a running turn, forking, rewind, voice, scheduled prompts, Smart Approve,
Vibe's own worktrees and projects, connector sign-in, and importing the cost of Vibe use outside Bridge.

## Testing

- **Fixtures** cut from the probe captures and scrubbed, under `tests/fixtures/vibe/`.
- **Mapping tests:** each row of both tables, patches (append, add, replace, remove), diffs, requests.
- **Options tests:** environment (no config, no allowlist, `ssh` forms, unreadable file), mode names, trust decisions, tool limits.
- **Job tests** with real processes: a grandchild left by its parent is ended by close; Interrupt ends new strays and their children, not older ones.
- **Adapter tests** against a scripted stand-in server: open, resume, resume with nothing saved, an unfinished turn at resume (settled with no tools allowed, before the real resume), a saved mode that differs, a request before opening has finished, refused model, effort or
  mode, a bypassed session, a change not confirmed, that no message carries a lasting approval or lacks `sessionOnly`, approvals, a child's request after the parent's turn, a card closed before it was opened, interrupt at each moment, the parent finishing just before Interrupt, a failed turn with a message queued, a queued message sent as a turn ends, no turn started while a change waits, exit mid-turn, usage with subagents, a switch of model during a turn, compaction, a model without a price.
- **Isolation tests:** replies without Vibe equal today's. **GUI tests and `-m e2e`.**
- **Live**, in scratch repos and through the real window: the Codex design's acceptance table, plus the operator's seven questions in ON-037.

## Risks

- An account without a monthly allowance pays per use, but Bridge would still show its cost as plan usage.
- The app server is Vibe's internal interface. Every fact here is for 3.1.0. Its strict parsing means an update can stop sessions from opening, with the reason shown.
- Allowed commands run with the operator's full rights; Vibe has no sandbox on Windows.
- What the operator allows in Vibe itself (other allowlist entries, MCP permissions, trusted folders and their settings) applies in Bridge too, except auto-approve and `ssh`.
- A command can call `ssh` in a way the allowlist does not see only if another allowed command runs it; none of the allowed ones does.
