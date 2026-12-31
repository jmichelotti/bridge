# Bridge: Codex as a harness (ON-036)

Date: 2026-12-22. Status: **built** and merged on 2026-12-23. **Approved** by the operator in chat on 2026-12-22 (design outline, rule
change, round tables and live checks; see ON-036), reviewed in the round table
`round-table/2026-12-22-codex-harness-design/` (gpt-6.3-astra, medium) before building. It follows the Stage 1 design's adapter boundary and the
opencode design (`2026-12-20-bridge-opencode-design.md`), and replaces "Codex is not a harness" in
the Codex usage design (`2026-12-22-bridge-codex-usage-design.md`).

## Intent

The operator has a ChatGPT Plus plan with Codex on their personal PC. They want to pick Codex in
Bridge, pick a model, and use it in any folder, the way they use Claude Code and opencode.

**Would make it a failure:** Codex acting outside the folder, or committing, without the operator
seeing a card (unless they chose Auto-review, or already allowed that action in Codex itself, through
its rules files or an MCP server's approval setting, as Claude's own settings apply to Claude); a
change to the operator's Codex config, login or rules files; turns counted twice; or any difference on the work PC, where `codex` is not installed.

## Constraints

- `codex` on PATH decides whether Codex exists in Bridge. When it is missing, Codex is hidden
  everywhere and server replies are unchanged, as for opencode.
- No new dependency. Codex is driven only through `codex app-server` over stdio.
- Bridge never edits anything in Codex's folder. Codex itself writes its own session history
  there, as it does for every Codex session.
- Full access (`danger-full-access`) and approval policy `never` are never offered or sent.
- Bridge never sends an answer that Codex would save as a standing permission
  (`acceptForSession`, `acceptWithExecpolicyAmendment`, `applyNetworkPolicyAmendment`, MCP
  `persist`).
- Every reply to a Codex request is built from a short list of known one-time answers.
- Unit tests never run codex.

## Approaches

1. **`codex app-server` (chosen).** Codex's own interface for apps (its VS Code extension uses
   it). It has everything a session needs: streaming, approvals, questions, plan mode, resume,
   models. Cost: it is marked experimental and changes between versions.
2. **`codex exec --json`.** Simple and stable, but one-shot: no approval cards, no questions, no
   interrupt. It cannot reach parity.
3. **A third-party ACP adapter for Codex.** Would reuse Bridge's ACP code, but adds a dependency
   that must keep up with Codex, and hides features ACP has no words for.

## What was observed

codex-cli 0.179.0 (standalone install), Windows 10 Pro 19045, ChatGPT Plus, 2026-12-22. Probes ran in
a scratch git repo outside this repo, mostly with `gpt-6-luna` at effort `low`, on Bridge's own
`AcpClient` (app-server speaks newline-delimited JSON-RPC without the `jsonrpc` field, which
`AcpClient` accepts). `~/.codex/config.toml` had the same hash before and after all of it.

**Opening.** `initialize` (with `capabilities.experimentalApi: true`), then `initialized`, then
`thread/start` in about 0.2 s. `model/list` gives 9 models, each with its own effort list and
default. `config/read` gives the configured model and effort. In a folder Codex does not trust, a
thread opens read-only.

**Trust.** Passing `sandbox: "workspace-write"` or `permissions: ":workspace"` to `thread/start`
**wrote `[projects.'<folder>'] trust_level = "trusted"` into `config.toml`** (seen in a throwaway
Codex home). Opening without either and then calling `thread/settings/update` with a
`workspaceWrite` policy wrote nothing. Codex answers with `thread/settings/updated`, which carries
the settings now in force; it arrives within a few milliseconds of the reply, on either side of it.

Passing `sandbox: "read-only"`, `approvalPolicy: "on-request"` and `approvalsReviewer: "user"` to both
`thread/start` and `thread/resume` opened read-only in four throwaway homes (folder unknown, trusted,
marked untrusted, and a config that sets full access with policy `never`) and changed no config or
rules file. Leaving them out took the config's values, full access included.

**The sandbox needs setting up.** In a Codex home without a configured Windows sandbox,
`workspace-write` came back from `thread/start` as read-only, but `thread/settings/update` still
echoed `workspaceWrite`. `windowsSandbox/readiness` answers `ready` on this PC.

**Short names.** Codex's sandbox refused every write in a folder given by its Windows short name
(`C:\Users\LONGNA~1\...`) and allowed the same folder by its full name, so Bridge always passes the full name.

**Asking.** With `workspaceWrite`, no network, and approval policy `on-request`:

| Action | What happened |
|---|---|
| Edit or run a command inside the folder | ran, no request |
| `git commit` | blocked (`.git` is protected), then Codex asked to run it outside the sandbox |
| Network (`curl`) | blocked, then asked |
| Write a file outside the folder | asked |
| `git push`, no remote configured | ran inside the sandbox and failed; a network push would be blocked, then asked |

With policy `untrusted`, file edits and `git push` both asked first. With `approvalsReviewer:
"auto_review"`, Codex's own reviewer decided and no request reached the client.

**Requests seen:** `item/commandExecution/requestApproval` (with an optional `reason`),
`item/fileChange/requestApproval` (names the item; the files are on the item),
`item/tool/requestUserInput` (questions with options), `mcpServer/elicitation/request` with
`_meta.codex_approval_kind: "mcp_tool_call"` and an empty form (an MCP tool asking to run).
`decline` is accepted although `availableDecisions` lists only `accept`, an amendment and `cancel`.
`serverRequest/resolved` follows every request, carrying its JSON-RPC id.

**Interrupt.** `turn/interrupt` during an open request ended the turn as `interrupted` and withdrew
the request. A review is reported as started under one turn id and completed under another (the one in
the `review/start` reply); `turn/interrupt` accepts only the started id.

**Settings.** A settings change that changes nothing is not confirmed by a notification.

**Plans and questions.** In collaboration mode `plan`, the plan is an item of type `plan`. A model
can also ask in passing: an `agentMessage` with `delivery: "async"` and
`questions: [{title, options: [text]}]`. Codex then goes on working and ends its turn, or calls a sleep
tool (43,200 s in one case) until it is answered. `turn/steer` with the answer woke it at once.

**Subagents** run on their own thread in the same process. The parent gets `subAgentActivity`
items (`started`, `completed`) naming the child's thread id. The child's items and its approval
requests arrive with the child's thread id. After `thread/settings/update` on the parent, a child
followed the parent's mode in all three cases tried: `read-only` and `ask` children asked before a
patch in the folder, a `default` child did not.

**Resume** in a new process kept the conversation and the blueprint instructions
(`developerInstructions`) without passing them again. The thread came back read-only, so settings
must be applied again. With `excludeTurns: true` no history is replayed. A thread that never had a
turn cannot be resumed (`-32600`, "no rollout found").

**Images** as data URLs, **skills** (`{"type": "skill", name, path}` plus `$name` in the text),
**`thread/compact/start`** and **`review/start`** work. Codex does not name threads itself.

**Usage.** Every saved thread writes the log that the ON-032 importer already reads, with matching
thread id, folder, tokens and model. A subagent's log names its root thread in `session_id`. For three
parent and child pairs, each log's token sum equalled the total Codex reported live, so a child's log
does not repeat its parent's use. OpenAI's pricing page (read 2026-12-22) lists all 9 models.

**Closing.** With the operator's MCP servers running, 28 child processes were up. After stdin
closed, codex exited by itself in 0.8 s and left none behind.

**Tools a thread has** besides its shell: `apply_patch`, web search, image generation, plugins and
apps, subagents, view image, MCP servers. Thread-level `config` values (not saved anywhere) turned off
all of these except `apply_patch` and view image.

## Design

### Files

- `bridge/adapters/codex.py`: `CodexClient` (a small `AcpClient` subclass), `CodexAdapterSession`,
  `CodexAdapter`.
- `bridge/adapters/codex_map.py`: pure mapping from items and requests to Bridge events and replies.
- `bridge/adapters/codex_options.py`: modes, settings, picker options, blueprint tool limits, turn input.
- `acp.py`, `agy*.py`, `opencode*.py` are not changed.

`CodexClient` overrides two things. It passes a request's JSON-RPC id to the session, which needs it for
`serverRequest/resolved`. On close it closes stdin and waits up to 3 s before ending the whole
process tree, so MCP servers are never orphaned.

`AcpClient` handles notifications and replies one at a time, and Bridge sends a queued message from
inside that loop. So `send` never waits for Codex: it starts a task that sends `turn/start` and
watches the reply.

### One process per session

Each session runs its own `codex app-server` in the session's folder, like the other harnesses. One
crash then costs one session.

### Modes

Bridge's `mode` option sets four Codex settings together, always all four:

| Mode | Label | Approval policy | Sandbox | Reviewer | Collaboration |
|---|---|---|---|---|---|
| `default` | Default | on-request | workspaceWrite, no network | user | default |
| `ask` | Ask first | untrusted | workspaceWrite, no network | user | default |
| `plan` | Plan | on-request | readOnly | user | plan |
| `read-only` | Read-only | on-request | readOnly | user | default |
| `auto-review` | Auto-review | on-request | workspaceWrite, no network | auto_review | default |

- A new session starts in `default`, whatever the operator's Codex config or the last session used.
- Claude's names are accepted so a blueprint can move over: `acceptEdits`, `accept-edits` and `auto`
  become `default` (never `auto-review`, which must be chosen on purpose). Any other unknown mode
  refuses the open.
- A thread is always started and resumed with `sandbox: "read-only"`, `on-request` and reviewer `user`,
  and the reply must say so, or the open is refused. The mode then goes in through
  `thread/settings/update`, never through `thread/start` or `thread/resume`, because of the trust entry.
- Bridge waits up to 5 s for a `thread/settings/updated` for this thread whose approval policy, reviewer,
  whole sandbox policy (no extra writable folders, no network), collaboration mode, model and effort are
  what it asked for. At open, a missing confirmation refuses the open. Later, it ends the session with an
  error card, because the mode in force is then unknown; the operator can resume it.
- Changes are applied one at a time, and no turn starts while one is waiting. A change made during a
  turn applies from the next message.
- Until the first confirmation, Bridge refuses every request, and a turn that starts refuses the open.
- Modes that can write need `windowsSandbox/readiness` to be `ready`. Otherwise the open is refused
  with a message to run `codex` once and set up its sandbox.

### Opening

1. `initialize`, `initialized`, then `windowsSandbox/readiness`, `config/read`, `model/list` and
   `skills/list`.
2. Check the chosen model and effort against `model/list`. An unknown model, or an effort the model
   lacks, refuses the open and names the valid ones.
3. `thread/start {cwd, model, sandbox: "read-only", approvalPolicy: "on-request",
   approvalsReviewer: "user", developerInstructions?, config?}`, or `thread/resume` with the same
   safety fields plus `{threadId, excludeTurns: true, config?}`. Instructions are not passed on
   resume. `config` carries only a blueprint's tool limits.
4. `thread/settings/update` twice: first another read-only mode, then the wanted mode, model and effort.
   The second is then always a change, so its confirmation always comes.
5. Emit `options` and `commands`.

If resume fails with "no rollout found", Codex has nothing saved. Bridge starts a new thread, with
the instructions, and shows a card saying the earlier conversation was not found. Any other error is
the open's error.

### Turns

- `send` calls `turn/start`. Text and "Attached file:" lines go in one text item; images go as data
  URLs. The turn ends at `turn/completed` for the thread's own id: `completed` → normal,
  `interrupted` → interrupted, `failed` → an error card and failed.
- `/compact` calls `thread/compact/start`, `/review` calls `review/start` on uncommitted changes
  (with text after it, that text is the review instruction). `/<skill> text` sends `$<skill> text`
  plus the skill item. Any other `/text` is sent as typed.
- Bridge keeps its own turn id and Codex's side by side, ignores a completion for any other Codex turn,
  and clears its turn before it reports the end, because that report can send a queued message at once.
- A turn Codex starts by itself (`turn/started` with no Bridge turn open) puts the session back to
  working under a new turn id, as for Claude. This needs one change in `session.py`: a session waiting
  only on a message-answered card can also go back to working.
- While a subagent is still running, the Bridge turn stays open after `turn/completed`, so its cards
  always have a turn to belong to. It ends when the last one finishes.
- Interrupt also stops every running subagent, by its own thread and turn id, because the parent may have
  no turn left to interrupt. If one does not stop within 10 s, the session ends with an error card.
- `interrupt` calls `turn/interrupt`. If Codex's turn id is not known yet, it waits up to 10 s for it.
- Process exit during a turn gives an error card and a failed turn, as for opencode.

### What the operator sees

| Codex | Bridge |
|---|---|
| `agentMessage` deltas | `text`. If an item completes with no deltas seen, its full text |
| reasoning summary or text deltas | `thinking` |
| `commandExecution` | a command tool, output on completion, `failed` on a non-zero exit or decline |
| `fileChange` | one edit tool per file, with its diff shown as soon as it is proposed |
| `mcpToolCall`, `webSearch`, `imageView`, image generation, other known items | a generic tool |
| `turn/plan/updated` | one checklist tool per turn, updated in place |
| `subAgentActivity` | an agent tool; the child's items and requests are nested under it |
| `contextCompaction` | the "history compacted" divider |
| `thread/tokenUsage/updated` | the context meter (last request's total over the window) |
| `plan` item | a plan card answered by message |
| async `questions` | a question card, instead of the repeated text |

- **The shell wrapper.** Codex runs every command as `"…\powershell.exe" -Command '…'`. The card
  shows the inner command only when the whole string has exactly that form and the quoting undoes
  cleanly. Otherwise it shows the string as Codex sent it. `raw` always keeps the original.
- **Plan approval.** Approve switches the session to the mode it had before Plan (`default` if none, `ask`
  after a resume, when it is not known any more)
  and sends "Implement the plan." Reject, or any other message, stays in Plan. If the switch is refused,
  nothing is sent, the reason is shown, and the plan card appears again.
- **Questions asked in passing** can be answered while Codex works. The answer goes into the running turn
  with `turn/steer`. If the turn ends first, the card closes and the same question appears again as one
  answered by message.
- **Declined by the automatic reviewer:** the tool shows failed, with the reviewer's reason as its
  output.
- **Titles:** the first line of the first message, cut to 60 characters. A blueprint or manual title
  wins, as today.
- **`error` notifications** with `willRetry: true` are not shown. `model/rerouted` is shown,
  because the operator chose the model.
- **Unknown messages:** every notification in 0.179.0's schema is either mapped or listed as known
  and ignored. Anything else shows one error card per method per session, so an update cannot fill a
  chat with cards.

### Requests

| Codex asks | Card | Allow | Deny |
|---|---|---|---|
| command approval | permission, with Codex's reason; marked "Outside sandbox" when the policy is on-request | `accept` | `decline` |
| file change approval | permission naming every file | `accept` | `decline` |
| `item/permissions/requestApproval` | permission listing what is asked | exactly what was asked, `scope: "turn"` | nothing granted |
| MCP tool approval (empty form) | permission with server, tool and arguments | `accept` | `decline` |
| `requestUserInput` | question | answers by question id | – |

- Requests from subagents are shown like any other, nested under the agent tool.
- Other elicitations (forms with fields, URLs, identity checks), dynamic tool calls, token refresh and
  attestation are refused to Codex, and an error card says what it asked for.
- If Codex withdraws a request (`serverRequest/resolved` before an answer), the card closes. A withdrawal
  can be handled before its request, so withdrawn ids are remembered and such a card is never shown.
- A plan or question answered by message is answered by sending a message. `Session.answer` refuses
  those cards, so none can be used up without anything being sent.
- A permission card shows `reason` when the event has one. Only the Codex adapter sends it.

### Blueprints

- `append_system_prompt` → `developerInstructions` on `thread/start`. It adds to Codex's own prompt.
- `tools` is an allowlist in Claude's names. Codex cannot switch off its shell or patch tool, so:
  - no `Bash` → refused: Codex reads and searches through its shell, so it cannot run without it;
  - no `Read` → refused: Codex's image viewer cannot be switched off;
  - none of Edit, Write, MultiEdit, NotebookEdit → the session is pinned to `readOnly`, and Bridge
    declines every file change request itself. Choosing a mode that writes is refused. An operator
    can still allow a single command that writes, as with Claude's Bash. Requests for extra
    permissions are refused, because a granted write would last for the rest of the turn;
  - some but not all of those four → refused, as for opencode;
  - `WebSearch` and `WebFetch` both or neither (Codex has one web tool); neither → web search off;
  - no `Task`/`Agent` → subagents off; no `Skill` → no skill commands. `Skill` allows the operator's own
    skills only: plugins and apps bring tools of their own, so they are off whenever there is a list;
  - MCP servers from `config/read` that are not listed as `mcp__<server>` are off; a single tool of a
    server is refused;
  - image generation off, always, because Claude has no name for it;
  - `Read` (which covers viewing an image), `Grep`, `Glob`, `LS`, `TodoWrite` and `AskUserQuestion` need
    nothing; any other name is refused.
- A `tools` value given at launch can only narrow a blueprint's list on Codex. An empty or wider one is
  refused.
- A refusal names the item and what to list instead. The blueprint editor shows a hint when Codex is
  the chosen harness.

### Picker

- `probe_options` runs `config/read` and `model/list` and opens no thread. Defaults are the
  configured model and effort. `choices_by_model` comes straight from `model/list`.
- All three options can change mid-session through `thread/settings/update`. When a new model lacks
  the current effort, its default effort is used.
- A turn that is running keeps the settings it started with, and the next one has the new ones (ON-058, tried live on 2026-12-31 with
  Codex 0.179.0 on Linux). After a change to Auto-review during a turn Codex still asked the operator, and after a change to Read-only it
  still wrote a file. Codex confirms the change at once all the same, so the window says "Applies from your next message."
- `options_signature` is the size and time of the codex executable, so a CLI update refreshes the
  model list as for Claude (ON-026).

### Usage

The log importer stays the only writer of Codex rows. The adapter still emits a `usage` event for the
chat's own log, but the server does not record it in the ledger. Instead a finished Codex turn wakes
the one import loop, which scans after 1 s and, if nothing changed, again after 5 s. The scan every 60 s
stays. After an import that changed something, the server pushes the usage figures and the session list.

The importer stores a log's root thread (`session_id` in its first record) as the row's
`harness_session_id`. A pane's session figure is the sum of Codex rows with that root thread, so it
includes subagents. It reads `session: ~$0.04 plan`. The seven missing prices are added.

**Sessions left from before.** As for opencode: on a PC where Codex was used and then removed, its past
sessions and usage stay listed, and resuming one says Codex is not available. A PC that never had Codex
shows nothing.

### Rules

AGENTS.md: the harness line gains `codex app-server`; the Codex bullet becomes: "Bridge may run Codex
sessions through `codex app-server` only, never edits Codex's config, login or rules files, and never
offers full access. Small live checks in a scratch folder need no yes. Unit tests never run Codex."
The log and limits wording stays.

## Live acceptance (2026-12-22, codex-cli 0.179.0, Windows 10 Pro 19045)

Real Codex in scratch git repos, mostly `gpt-6-luna` at `low`, some `gpt-6.3-astra` and `gpt-6.2-sol`. "Window"
means the real Bridge window through `bridge.testkit`; the rest drove the adapter directly.

| Check | Result |
|---|---|
| Pickers: 9 models, efforts per model, 5 modes, defaults from Codex's config | pass, window |
| Edit with a diff; commit card denied (no commit), then allowed (one commit) | pass, both |
| Question answered while Codex waits; plan approved, then carried out in Default | pass, question also in the window |
| Interrupt a running command (0.2 s), and a subagent whose parent had finished, with its card open | pass |
| Stop and resume: context kept, nothing shown twice. After a Bridge restart: context and cost kept | pass, window |
| Model changed mid-session; image; skill; `/review`; `/compact`; blueprint instructions kept on resume | pass, model change in the window |
| Code Reviewer blueprint: pinned to Read-only, found a planted bug, changed nothing | pass, window |
| Tool-limited session: a patch is refused without a card; no web, subagent or MCP server tools listed | pass |
| Ask first asks before an edit; Auto-review shows no card, for a subagent either | pass |
| Usage: two turns gave exactly two ledger rows; the pane showed the cost about a second after the turn | pass, window |
| `config.toml` and `rules/` unchanged by every run | pass |
| `codex` off PATH: no "codex" text in the window, the usage figures or the logs | pass, window |

Not tried live: an npm install of Codex (only a standalone one is on this PC),
Windows 11, and a session that reaches the usage limit (tested against the stand-in server only).

**Known limits.** Codex's automatic reviewer runs its own model (`codex-auto-review`), which OpenAI lists no
price for, so each review counts as one unknown turn. These models send no readable thinking text, so
none is shown.

## Not included

Picking up sessions started in a terminal, steering a running turn, forking, voice, service tiers
("fast mode"), goals, and answering form or URL elicitations.

## Testing

- **Fixtures** cut from the probe captures and scrubbed (paths, ids, account data), under
  `tests/fixtures/codex/`.
- **Mapping tests** on them: every row of the two tables above, command unwrapping (including forms
  that must not be unwrapped), diffs for add, update, delete and move, and tool limits.
- **Adapter tests** against a scripted stand-in server process: open, resume, resume with nothing
  saved, refused model/effort/mode, sandbox not ready, settings that are not confirmed, that no
  message ever carries a `sandbox` other than `read-only`, `permissions`, `never`, full access or a
  standing permission, activity before the mode is confirmed, approvals, a withdrawal handled before its
  request, interrupt before and during a turn, a queued message sent as a turn ends, subagent requests
  after the parent's turn completes, interrupting one with a message queued and its card open, plan approval and its failure, exit mid-turn, and close ending the
  process tree.
- **Isolation tests:** replies without `codex` equal today's.
- **Usage tests:** a Codex turn in Bridge makes exactly one ledger row.
- **GUI tests and `-m e2e`** for the picker, the statusline and the card reason.
- **Live, in a scratch repo through the real window:** a turn with an edit, a commit card allowed and
  one denied, a question, a plan approved, interrupt, stop and resume, an image, a skill, a subagent,
  the usage row against Codex's log, and `config.toml` and `rules/` unchanged.

## Risks

- app-server is experimental. Every fact here is for 0.179.0; unknown messages show a card.
- `git push` to a remote that is a folder inside the session folder would run unasked in `default`.
- A command the operator allows runs outside the sandbox with their full rights, as in Codex itself.
- The operator's own Codex rules (`~/.codex/rules`) and trusted folders apply in Bridge too.
- Auto-review can approve a commit or a push without a card. That is what it is for, so it is never
  the default.
- MCP servers start per session: about 28 processes for this operator's setup.
