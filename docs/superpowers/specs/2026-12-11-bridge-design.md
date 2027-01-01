# Bridge: one desktop app for every agent session (first version)

Date: 2026-12-11. Status: approved by the operator 2026-12-11, after a neon-xhigh round table
(thread `2026-12-11-switchboard-design`, opened under the earlier working name "Switchboard") and
two rounds of spikes. "Bridge" is the operator's name for now.

## Intent

The operator runs Claude Code and Antigravity (`agy`) in terminals at work. They want one desktop
app that replaces the Claude and Antigravity desktop apps: start a session in any folder with any
harness, see all sessions together in one Claude Code-like interface, and be told clearly when one
needs them. They built the same thing for personal use (a phone app over a Python host service)
and want it at work, where agy must be included.

Why now: they dislike agy's terminal look and feel, they juggle several sessions at once, and
enterprise agy has no auto mode, so it prompts far more than Claude Code does.

This is the first of four projects. The later ones are listed under "Later" and are not designed
here, but this design must not block them.

## Goals (first version)

1. Start a session: pick a folder, a harness (Claude Code or agy), a model, an effort level and a
   mode.
2. One chat interface, drawn by us, styled after Claude Code: streaming text, thinking, tool calls,
   diffs, permission cards, multiple-choice question cards, a slash-command menu, image paste and
   file attach.
3. A session list where each session shows working, needs you, or done, with an in-app animation
   and a taskbar flash when one starts needing the operator.
4. Several sessions on screen at once in resizable panes.
5. Resume a session that was started in the app. Resuming a session started in a terminal is
   moved out of the first version until a liveness check has been spiked (see "Second round of spikes").
6. Record every turn's tokens by session, harness and model, with a dollar figure, and show a
   simple usage page.
7. Far fewer agy permission prompts than agy in a terminal: an approval rule list in the app
   answers agy's routine requests itself and shows the operator the rest. Claude sessions use
   Claude Code's own modes, auto by default (see "Approval rules").
8. The daily controls a Claude Code user expects: a context-window meter, an Interrupt button,
   and model, effort, mode and approval setting changeable mid-session.
9. Runs for the operator first, and can be installed cleanly as a standalone `uv` project plus a
   Windows shortcut.

## Non-goals (first version)

- Agent blueprints, the worker and round-table view, harnesses as each other's subagents, sharing,
  rich usage charts. See "Later".
- Harnesses other than Claude Code and agy. The adapter boundary must make a third one cheap.
- Phone or remote access. The local-server shape keeps it possible.
- macOS and Linux. Windows 11 only.
- Non-technical users.

## Anti-goals

- Scraping terminal text. Both harnesses are driven through their structured interfaces only.
- `--dangerously-skip-permissions`, `toolPermission: always-proceed`, or any equivalent. The
  operator wants to approve things like `git push` and `git merge` themselves.
- A second driver on a session that is live elsewhere. Claude Code does not stop two drivers
  writing one session file.
- Counting "cost unknown" as zero.
- Presenting the approval rule list as a security boundary. It decides who clicks Allow, nothing
  more (see Risks).

## Constraints

- Windows 11 Enterprise, enterprise Claude Code and enterprise agy accounts.
- agy may draw on a pooled org credit. Any test call during the build needs the operator's yes with a
  token estimate, on `gemini-4-hydrogen-low`, in a scratch repo.
- agy's own permission settings (`~/.gemini/antigravity-cli/settings.json`) stay the operator's.
  The app never edits them.
- Python packaging index at work can be awkward (an internal mirror); keep dependencies few.

## Approaches considered

| | What | Trade-off |
|---|---|---|
| A. Python uv + pywebview (chosen by the operator) | Python backend runs the sessions; a web interface shows in a native window | Known stack, easy standalone install, Python tooling is reusable. The native window is basic: tray, OS notifications and multi-window take extra work |
| B. Electron + TypeScript | What the vendor desktop apps use | Richest desktop features. New stack, heavy install, no reuse of Python tooling |
| C. Local server + browser tab | Backend as in A, opened in Chrome | Simplest, reachable remotely later. Does not feel like an app |

A is built as a local server with the pywebview window as one client, so C stays available.

Also decided by the operator: our own interface from structured output, not embedded terminals.
Embedded terminals keep every terminal feature for free but keep each harness's own look, which is
the thing the operator wants to get away from.

## Linux follow-up spike (2026-12-31, ON-053 / ON-054)

With agy 1.6.7, Bridge opened a scratch ACP session in a systemd scope without a prompt.
The mode list now includes native `auto` alongside `default`, `accept-edits` and `plan`.
The initial mode was `default`. Bridge currently translates an agy mode of `auto` to
`default` and handles automatic approvals separately. Whether native auto sends the
same permission requests is unverified. The model list included `gemini-4-neon`
(low through xhigh) and `gemini-4-hydrogen`. This release also supports
`agy login --status` and `agy usage --json`. No model turn was sent during discovery.

### Four-turn check (ON-055)

| Check | Linux agy 1.6.7 | Windows |
| --- | --- | --- |
| Native Auto with Hydrogen low | File edit and local tag succeeded without a Bridge card, including an outside-sandbox retry | Not tried on 1.6.7 |
| Default after switching from native Auto | The model reported that the sandbox parameter on a push was invalid. No permission request arrived. The scratch repo had no remote. | 1.5.29 presented a card and accepted denial |
| Compact and resume | Native Auto and Hydrogen low restored, four usage records and none duplicated on load | Not tried on 1.6.7 |
| Quotas | `agy usage --json` returned weekly and five-hour buckets per group | Not tried on 1.6.7 |

A request that never reaches Bridge cannot be approved or denied by its rules.

### A mode changed during a turn (2027-01-01, ON-064)

Linux, agy 1.6.7, `gemini-4-hydrogen` low, two turns. `default` was changed to native `auto` while the
first command waited for its answer. agy confirmed the change at once, yet asked about both later
commands of that turn, without `BypassSandbox`. In the next turn it asked about neither of two like them.
So a new mode holds from the next turn on, and until then agy asks as before. Bridge's rules therefore stand behind
native auto too. Not tried on Windows.

## What the spikes proved (2026-12-11, this laptop)

agy 1.5.29, `agy acp` (Agent Client Protocol over stdio, newline-delimited JSON-RPC), model
`gemini-4-hydrogen`, thinking level low, scratch repo:

- `initialize` reports image, audio and embedded-context prompts, and session resume, load, list,
  close and fork.
- `session/new` returns the model list, modes (`default`, `accept-edits`, `plan`) and config
  options (`model`, `thought_level`, `mode`). `session/set_config_option` changed model and
  thinking level.
- `available_commands_update` arrives right after the session opens with 12 slash commands and
  descriptions. No slash command was executed in the spike.
- A sandboxed `git tag` failed on `.git` (expected), the agent retried with `BypassSandbox`, and a
  `session/request_permission` request arrived with two options: `allow` (allow_once) and `deny`
  (reject_once). Answering `allow` let the turn continue. There was no "always allow" option.
- The operator's agy settings were honoured: a file write and a sandboxed command ran with no
  request.
- `session/prompt`'s result carries `usage` with inputTokens, outputTokens, cachedReadTokens,
  cachedWriteTokens, thoughtTokens, totalTokens. `usage_update` notifications carry context used
  and window size. No dollar figure.
- An image content block (`type: image`, base64) was read correctly.
- Tool calls arrive as `tool_call` / `tool_call_update` with kind, title, raw input, raw output,
  and a `diff` content item for file edits.

Claude Code 2.1.346, claude-agent-sdk 0.2.193 (Python), `ClaudeSDKClient` streaming, model haiku:

- `get_server_info()` before the first prompt returns 108 commands with descriptions and argument
  hints, the model list with supported effort levels, and account details.
- Typed `/context` through `query()` ran and returned its output as an assistant text block.
- The init message has a separate `terminal_slash_commands` key. Some commands exist only in the
  terminal; which ones matter was not checked.
- An image block in a streaming-input user message was read correctly.
- `AskUserQuestion` arrived through `can_use_tool` with the questions as its input (a do-nothing
  PreToolUse hook was registered, as the personal project found necessary).
- `ResultMessage` carries `usage`, `total_cost_usd` and per-model `model_usage` with `costUSD`.
  `/context` reported cost 0.
- User-level plugins, skills and SessionStart hooks loaded with
  `setting_sources=["user","project","local"]`.

Lessons taken from the operator's personal project (its own write-up, Claude Code 2.1.334,
claude-agent-sdk 0.2.189): use the installed `claude` via `cli_path`; raise `max_buffer_size`
(a 1 MiB default killed sessions on image reads); the SDK passes the host's environment to the
child; system/init arrives only after the first model request; an interrupted turn's late result
must not be read as the next turn's end; ACP agents replay history, cost reports included, on
resume.

## Design

### Shape

One Python process, `bridge`, started by a shortcut:

- **Service**: an asyncio local web server bound to 127.0.0.1 on a random port with a per-launch
  token. It owns every harness child process, the event logs, the request book, the approval rules
  and the usage ledger.
- **Window**: a pywebview window that loads the service's page. The page talks to the service over
  one WebSocket plus plain HTTP for uploads.
- The service puts itself in a Windows job object with kill-on-close, so no harness child outlives
  a crash.

The interface is static HTML, CSS and JavaScript modules with no build step
(Claude's call).

### Harness adapters

Every harness sits behind one small interface. Nothing above it sees an SDK or ACP type.

- Harness-level calls, no session needed: `list_sessions(folder)` and `capabilities()` (static
  facts: image support, whether deny notes and "always allow" exist).
- Session calls: `open(folder, options, resume_id?)`, `send(blocks)`, `answer(request_id,
  answer)`, `interrupt()`, `set_option(name, value)`, `close()`.
  - `options` is a generic name-to-value map, not fixed arguments. Model, effort and mode are
    entries in it; so are an appended system prompt and an agent definition, which is what a
    blueprint will need later.
  - Options are passed at `open` wherever the harness takes them there (Claude: model, effort,
    permission mode, appended system prompt, agent definitions; agy: agent). agy's model,
    thinking level and mode are set with `session/set_config_option` right after `session/new`
    and before the first prompt (seen in the spike).
  - Both harnesses only report their models, modes and commands once a session exists. Opening
    a session just to fill the picker would run the folder's SessionStart hooks and fix
    open-only options too early, so the picker is drawn from the options each harness reported
    the last time a session was opened, kept in a cache per harness. On first run, and from a
    Refresh button, the service opens and closes a probe session in an empty folder of its own
    (no model call on either harness, per the spikes). A value the harness then rejects at open
    is shown as an error on the new session, not silently replaced.
  - Mid-session changes: agy takes model, thinking level and mode; Claude takes model and mode.
    Claude's effort is fixed at open, so that control is disabled once a Claude session exists.
- Events out: `user_message`, `text`, `thinking`, `tool_started`, `tool_updated` (output, diff,
  status), `request_opened` (permission, question or plan approval), `request_closed`,
  `queued`, `unqueued`, `turn_done` (with how it ended: normal, interrupted, failed), `usage`, `context` (used and window size), `commands`, `options` (the reported
  options and their current values), `title`, `history_cleared` (after `/clear` or `/compact`),
  `state`, `error`.
- Every event carries: a `turn_id`, so a late result from an interrupted turn cannot be read as
  the next turn's end; an optional `parent_id` naming the tool call it happened under, so a
  subagent's activity nests under the call that started it; and `replayed: true` when the harness
  is re-sending history on resume. For a session the app started, the event log already holds
  that history, so replayed events are dropped by the service: not logged, not drawn, not
  counted. The flag is kept in the model because a later terminal-session resume will need to
  log replayed events once, as the only copy.
- An adapter that receives a message it does not recognise emits `error` with the raw message
  and keeps going; it never guesses a meaning.
- **Claude adapter**: claude-agent-sdk `ClaudeSDKClient`, with `cli_path` set to the installed
  `claude`, `setting_sources` user/project/local, the `claude_code` system prompt preset, a
  do-nothing PreToolUse hook, a large `max_buffer_size`, and `can_use_tool` as the single door for
  permissions and questions.
- **agy adapter**: one `agy acp` child per session, speaking ACP directly. The client declares no
  file-system or terminal capabilities, so agy uses its own tools and its own sandbox.
- **Fake adapter**: scripted events for tests and for developing the interface without spending
  tokens.

### Sessions

- A session is a folder, a harness, an adapter instance, an event log and a state: starting,
  working, waiting, idle, stopped, failed. It also has an optional parent session and a "started
  by" tool call, unused in this version, so a later project can show a worker or subagent as a
  child of the session that started it. Waiting means live with at least one open request, or
  an unanswered agy question or plan. Idle
  is set by `turn_done`. Working is set by a send. No output parsing and no timers.
- Every event is appended to `events.jsonl` for its session with a sequence number, before it is
  shown. The interface takes a snapshot plus a sequence number and subscribes from there, so a
  reload or a second window loses nothing.
- Each open of a session gets an incarnation number, and every action names session and
  incarnation, so a stale card cannot act on a resumed session.
- After a service restart every session is marked stopped and is resumed on demand.
- A message sent while the session is working is queued in the service, one per session, as
  `queued` / `unqueued` events in the log, so a reload or a second window shows the same thing.
  It is sent only when the turn ends normally with nothing for the operator to answer. After an
  Interrupt, a failure or a stop, or when the turn ended on an agy question or plan, it stays
  queued and visible, and the operator sends or discards it, so a queued message can never
  answer a question or approve a plan unseen. A send while a request is open is
  refused ("answer the question first"). (Claude's call; steering mid-turn is not in this
  version.)
- Only sessions the app started are resumed in this version, because the app knows it is their
  only driver. Listing and resuming terminal sessions needs a reliable "is this live elsewhere"
  check on Windows for each harness, which has not been spiked.

### Requests (permission prompts and questions)

- One request book for both harnesses. A request has an id, a kind (permission or question), the
  tool input, and a hash of that input; an answer must name the id and hash.
- Permission answers: allow once, or deny with an optional note where the harness takes one.
  A persistent "always allow" is not offered in this version: it would be saved in the harness's
  own settings, and the harness would then stop sending those requests to the app at all.
- Question answers (Claude's `AskUserQuestion`): the chosen labels or typed text, returned as the
  tool's updated input.
- Plan approval (Claude's `ExitPlanMode`) is its own card with the plan shown. It is a decision,
  not a permission, and is never answered automatically.
- agy asks questions and offers plans by ending its turn, not by a request. The agy adapter
  turns an `ask_question` tool call, and a plan file written with `RequestFeedback`, into the
  same question and plan cards, marked "answered by message": choosing an option or Approve
  sends the answer as the next prompt. Such a session counts as waiting ("needs you"), not done,
  until it is answered or the operator types something else.
- A deny note is offered for Claude only; ACP has no place for one.

### Approval rules

Decided by the operator (2026-12-11): the app's automatic answering is for agy only, and its
purpose is to remove as many needless agy prompts as possible.

**Claude sessions** use Claude Code's own permission modes (default, accept edits, auto, plan),
chosen in the pane header. New Claude sessions start in Claude's auto mode, which is what the
operator uses in the terminal. Every request Claude still sends is shown; the app never answers
one itself. First build task for the Claude adapter: confirm that auto mode can be set through
the SDK on this account and what, if anything, still arrives through `can_use_tool` under it.

**agy sessions** have an approval setting: "ask everything" (every request is shown) or "auto"
(the default). The app can only rule on requests agy sends it. Whatever agy allows by its own
settings, mode or sandbox never reaches the app, so the app's list can make a session ask less
than the terminal would, never more. Under "auto" the service answers Allow itself only when all
of these hold, and shows the request otherwise (it fails closed):

1. The adapter recognised the tool and parsed its input into one of three known shapes: run a
   shell command, edit a file, read a file. Any other tool (MCP tools included) and any input
   the adapter could not parse is shown.
2. For a file edit or a file read: the path, made absolute and normalised, is inside the session
   folder or a folder added to the session. The app's own settings folder never counts as
   inside.
3. For a shell command: no `ask` pattern matches anywhere in the command line. Starting list:
   `git push`, `git merge`, `git rebase`, `git pull`, `git reset --hard`, `--amend` (except
   `--amend --no-edit`), `--force`, `--no-verify`, `rm`/`del`/`Remove-Item` with a path outside
   the session folder.
4. For a request to run a command outside agy's sandbox (`BypassSandbox`): rule 3 holds, and
   the command line also matches the `unsandboxed` allow list. The line is split on `;`, `&&`
   and `||`, and every part must match one pattern from start to end. Pipes, redirection and
   subshells never match, and for `git` neither do `-c`, `-C`, `--exec-path` or `--git-dir`.
   The list is pre-populated (the operator asked for a broad one, and approves it by approving
   this document):
   - `git` writes to the repo's own `.git`: `add`, `commit`, `tag <name>`, `switch`,
     `checkout <branch>`, `checkout -b <branch>`, `stash`, `restore --staged`, `fetch`,
     `branch <name>`.
   - Read-only `git`: `status`, `diff`, `log`, `show`, `branch` (listing), `rev-parse`,
     `remote -v`.
   - Tests and environment: `uv run pytest ...`, `uv sync`, `uv run python -m pytest ...`.
   - Read-only PowerShell: `Get-ChildItem`, `Get-Content`, `Get-Location`, `Test-Path`,
     `Select-String`.
   - Added 2026-12-12 (operator): `uv run` flags `--no-sync/--frozen/--locked/--offline` before
     `pytest` / `python tools/<name>.py`, and agy brain scratch scripts.
   A second list, `unsandboxed_line`, holds whole-line patterns checked before everything else
   (ask patterns included), for closed forms whose pipes, line breaks or quoted text are data:
   a clipboard here-string or one-file `Get-Content | Set-Clipboard`, and a read-only
   `Get-CimInstance`/`Get-Process` query piped only into simple Where/Select/Sort/Format stages.
   Added 2026-12-12; patterns and their tests live in `tests/test_rules.py`.
   Everything else that wants out of the sandbox is shown, marked "outside sandbox" on the card,
   with an "add to my list" button that appends a whole-line pattern for that command to the
   app's list (the app's file, not agy's settings).

Every automatic answer is written to the event log with the rule that allowed it and is drawn in
the chat as "auto-allowed". The settings file is read by the service only.

### Interface

```
+------------------+---------------------------+---------------------------+
| SESSIONS      +  | demoapp · claude · opus   | sample_repo · agy · neon  |
|                  |---------------------------|---------------------------|
| * demoapp        | > fix the seek bar bug    | > review the diff         |
|   claude working |                           |                           |
| ! sample_repo    | Reading player.py ...     | [ Permission needed ]     |
|   agy NEEDS YOU  | Edit player.py  +12 -3    | git push origin fix/seek  |
| - beta-app       |                           | [Allow] [Deny]            |
|   claude done    |---------------------------|---------------------------|
|                  | / commands  [img] [file]  | / commands  [img] [file]  |
| Usage            | > _                       | > _                       |
+------------------+---------------------------+---------------------------+
```

- Left: session list grouped by state, a new-session button, a link to the usage page.
- Right: one to four panes, split and resized by dragging; a pane shows one session.
- "Needs you" pulses in the list and on the pane border, and the taskbar button flashes when the
  window is not focused. "Done" gets a quieter one-time highlight until the session is looked at.
- Keyboard: jump to the next session that needs you; cycle panes.
- Each pane header shows harness, model, effort, mode and approval setting, each changeable
  there mid-session, and a context-window meter. The composer has an Interrupt button while the
  session is working.
- The composer offers a slash-command menu, image paste, and file attach. (The rest of this
  item is Claude's call.)
  - Images go as image blocks.
  - Other files: the attach button opens the native file picker and the file is referenced by
    its real path. A file dropped or pasted into the page has no path, so the service saves a
    copy under `%LOCALAPPDATA%\Bridge\attachments\<session>` and references that. If the
    harness then needs permission to read outside the session folder, that request is shown
    like any other. Nothing is copied into the repo.
  - Slash commands: the menu shows what the harness reports, minus Claude's terminal-only ones
    and minus a small "hidden" list in the app's settings for any that turn out not to work
    without a terminal dialog. A command is sent as typed. After any slash command the adapter
    re-reads the harness's options and context figure, so the pane header and meter stay right
    after `/model`, `/clear` or `/compact`. The event log keeps the full history and shows a
    divider where the harness's own history was cleared or compacted. Only `/context` and agy's
    `/plan` have actually been run; the first build task for each adapter is to try the daily
    ones (`/clear`, `/compact`, `/model`, and one plugin command such as `/agy-workers:status`)
    and hide what fails.

**Look and themes** (operator, 2026-12-11). The layout and behaviour follow Claude Code. The
default theme is the operator's idea: the command bridge of a starship, dark, space, sci-fi
command centre. The app ships several themes chosen from a menu
(`data-theme` on the page and CSS variables in `pla_app/gui/style.css`; its themes include dark,
light, paper, hacker, jungle, ocean and colorblind). Every colour, including the "needs you"
pulse, comes from theme variables, and the pulse must stay obvious in every theme, the
colourblind one included. The bridge theme is original work in that spirit: no names, logos,
fonts, sounds or artwork from Star Wars or any other film or game.

The exact look is the operator's to decide and is shown as mockups before any interface code is
written.

### Usage ledger

- One row per turn in a local SQLite file: time, session, folder, harness, model, effort, token
  counts by kind, dollars, and where the dollar figure came from (`reported`, `estimated`,
  `unknown`).
- Claude: tokens and dollars from `ResultMessage`. Its cost and `model_usage` figures are
  running totals for the session, so the ledger stores the difference from the previous turn.
- A cancelled agy turn reports no usage; its row is `unknown`.
- agy: tokens as reported per turn; dollars estimated from a price file, starting from the
  agy-workers plugin's `prices.json`. A model with no price is `unknown`, never zero.
- Replayed history on resume is not counted again.
- Usage page: today, this week, this month; by harness, by model, by folder.
- Only sessions run through the app are counted. Terminal sessions and agy-workers runs are not
  merged in this version.

### Install

A uv project with a console script and a shortcut. Settings, event logs and the
ledger live under `%LOCALAPPDATA%\Bridge`. A teammate needs uv, their own `claude` and `agy`
logins, and the repo.

## Risks

- **The `ask` list is leaky.** A command wrapped in another (a script, an interpreter one-liner)
  does not match a pattern. Already accepted by the operator for agy's own rules in an earlier
  round table; restated here because auto-allow makes it matter more. A sandboxed command is
  still held by agy's sandbox; an auto-allowed bypass is not (next item).
- **Auto-allowing a sandbox bypass removes the sandbox for that command and whatever it starts.**
  `git commit` and `git checkout` run the repo's git hooks, and `uv run pytest` runs the repo's
  own code, all outside the sandbox, and a session can write a hook or a test from inside the
  sandbox first. The whole-part patterns close chaining and flag tricks, not this. Accepted by
  the operator on 2026-12-11 in exchange for fewer prompts.
- **The harness can pre-empt the app.** A harness-level allow rule, accept-edits mode or an
  earlier persisted approval means the app never sees the request, so an `ask` pattern is not a
  guarantee that the operator is asked. Accepted by the operator on 2026-12-11.
- **An agy session can edit the app's rules through the shell** if a command that does so is
  auto-allowed. The rules file lives outside every session folder, so a file-edit request for it
  is always shown; a shell command writing to it is covered only by the leaky patterns.
- **Both interfaces move fast.** The spike facts hold for the versions named above; an update can
  break an adapter. The adapters should fail loudly on an unknown message, not guess.
- **agy dollar figures are estimates** from list prices, not what the pool is actually charged.

## Second round of spikes (2026-12-11, same versions)

Run after the round table, to cover what the design leaned on untested.

agy over ACP:

- A typed slash command runs: `/plan add a third line...` produced a plan, not an edit. (Passed
  as a prompt whose text starts with `/`.)
- **Plan approval is not a request.** agy writes the plan as a file under its own `brain` folder
  (`write_file` with `ArtifactMetadata.RequestFeedback: true`), says so in text, and ends the
  turn. Approval is the operator's next message.
- **Questions are not requests either.** `ask_question` arrives as a tool call (input
  `{questions: [{question, options, is_multi_select}]}`), the question is also written as text,
  and the turn ends. The answer is the operator's next message.
- `session/cancel` ends the turn with `stopReason: cancelled` and **no usage figures**. The next
  prompt works normally.
- A file edit inside the workspace ran with no request under the operator's settings.
- Not shown: a deny answered live (the model did not retry outside the sandbox when told not to,
  so no request arose). ACP's permission answer is only the chosen option id; there is no field
  for a note.

Claude through the SDK:

- `terminal_slash_commands` is `doctor`, `color`, `focus`, `reload-plugins`. Everything else in
  the 108, `/clear`, `/compact` and `/model` included, is not marked terminal-only.
- `Write` and `Edit` come through `can_use_tool` with their inputs; the result carries
  `structuredPatch` (hunks with line numbers) and `originalFile`, enough to draw a diff. The
  callback's suggestions offered "accept edits for this session".
- `get_context_usage()` returns context use by category.
- `set_permission_mode("plan")` works mid-session and a `system/status` message reports each
  mode change. `ExitPlanMode` arrives through `can_use_tool` with the plan text; allowing it
  returns the session to default mode and the work continues.
- `set_model()` works mid-session. There is no call to change effort mid-session; effort is set
  at open.
- `interrupt()` ends the turn with a result of subtype `error_during_execution` after a
  "[Request interrupted by user]" message. The next prompt works normally.
- **`total_cost_usd` is cumulative for the session**, not per turn.

Task 9 probe (2026-12-11, Claude Code 2.1.346, claude-agent-sdk 0.2.193, model `haiku`, effort
`low`, `include_partial_messages=True`, scratch repo; fixtures in `tests/fixtures/claude/`):

- **`permission_mode="auto"` works on this account.** `system/init` reported
  `permissionMode: "auto"`. A `Bash` call (`echo hello_from_auto`) was evaluated by the API's
  `dangerous_tool_use` safeguard (`outcome: "not_flagged"`) and ran without calling
  `can_use_tool`.
- **Slash commands `/compact`, `/model haiku`, `/agy-workers:status`, `/clear` all ran without a
  terminal** (none needed adding to `hidden_commands`).
  - `/compact` emitted `system/status` (`"compacting"`, then `null` with `compact_result:
    "success"`), `SessionStart:compact` hooks, `system/init`, `system/compact_boundary`, a
    synthetic summary `user` message (`isSynthetic: true`), `<local-command-stdout>Compacted
    </local-command-stdout>` (`isReplay: true`), and a `result` (`local_command: "compact"`,
    `num_turns: 0`, `usage` all zeros, but `model_usage_since_last_result` carried the real
    compaction tokens and `$0.00158`).
  - `/model haiku` emitted `system/init`, a synthetic `assistant` message (`"Set model to
    \`Haiku 5.5\` for this session only"`), and a `result` (`local_command: "model"`, delta cost
    `$0`, empty `model_usage_since_last_result`).
  - `/agy-workers:status` ran its `Bash` command (prompting `can_use_tool` in `default` mode)
    and returned the status text.
  - `/clear` emitted `conversation_reset` (`trigger: "clear"`), `system/background_tasks_changed`,
    `SessionStart:clear` hooks and `system/init` under a **new `session_id`**, and a `result`
    with `local_command: "clear"`, `total_cost_usd: 0` and empty `modelUsage`.
- **Resume (`resume=<session_id>`):** No prior conversation messages or results were replayed
  (only `SessionStart:resume` `hook_started` / `hook_progress` arrived before the prompt).
  **Contradiction with the plan's baseline assumption:** `total_cost_usd` and `modelUsage`
  **continued cumulatively** from before the stop (`$0.1868768 -> $0.18733783`, turn cost
  `$0.00046103`) rather than restarting at zero. However, every raw wire `result` frame carries
  a per-turn `model_usage_since_last_result` dict whose tokens and `costUSD` equal that turn's
  exact delta (including on resume, `/compact`, and `interrupt` where `usage` is all zeros).
  **SDK gap:** `claude-agent-sdk` 0.2.193's `parse_message()` (used by
  `ClaudeSDKClient.receive_messages()`) drops `model_usage_since_last_result` from
  `ResultMessage` and returns `None` for unrecognized top-level message `type` values.
- **Session ID availability:** `get_server_info()` does not include `session_id`; `system/init`
  only arrives after the first prompt. New sessions can pass a generated UUID via
  `ClaudeAgentOptions.session_id` so `harness_session_id` is known at `open()`, while `/clear`
  replaces `session_id` mid-session.
- **Additional message types observed in normal turns:** `rate_limit_event`,
  `conversation_reset`, `system/compact_boundary`, `system/background_tasks_changed`, and
  `system/status` (`"requesting"`, `"compacting"`, `permissionMode` updates). Entering `plan`
  mode on a `haiku` session also invoked `claude-sonnet-5-5` for planning before returning to
  `claude-haiku-5-5` after `ExitPlanMode`, producing two models in one turn's `result`.
- **Interrupt:** `interrupt()` mid-stream produced `assistant` (`aborted: true`), `user`
  `"[Request interrupted by user]"`, and `result` with `subtype: "error_during_execution"`,
  `is_error: true`, `terminal_reason: "aborted_streaming"`, `usage` all zeros, and non-zero
  `model_usage_since_last_result`.

Task 10 probe (2026-12-11, agy 1.5.29 `Antigravity ACP Server`, `gemini-4-hydrogen` at thinking
level `low`, approval `auto`, scratch repo; run through `Manager` via `tools/agy_probe.py`):

- **In-workspace edits vs outside-sandbox commands:** `write_file` on `notes.txt` ran as a tool
  call (`tool_started` + `tool_updated` with `diff`) with **no** `session/request_permission`
  request under the operator's settings. `git tag probe1` failed inside the sandbox on `.git`,
  retried with `BypassSandbox: true`, triggered `session/request_permission`, and was
  auto-allowed by Bridge's `unsandboxed` rule list (`by: "auto"`, `rule: "unsandboxed list"`).
- **Live deny (`git push` with `BypassSandbox: true`):** Bridge opened a `permission` request
  and paused in `waiting` (matched `ask` list). After replying `reject_once` (`deny`), `agy`
  emitted `tool_updated` (`status: "failed"`, output: `"permission check failed for unsandboxed
  \"git push\": user denied permission to run command: ... Do not attempt to circumvent this
  denial..."`) and immediately ended the turn (`stopReason: "end_turn"`) with **no** assistant
  text reply; `usage` was reported normally and the session returned to `idle`.
- **`/compact` works over ACP** with no errors (none of the tested slash commands needed adding
  to `hidden_commands`). It emitted `usage_update` (`used: 14446`), no assistant text, and
  `stopReason: "end_turn"` with `usage` (`2703` input, `913` output, `10830` cache read);
  Bridge emitted `history_cleared` (`how: "compact"`) before `turn_done`, and context on the
  next turn dropped from `14446` to `12200`.
- **Resume (`session/load`):** `session/load` returned `_meta`, `configOptions`, `models`,
  `modes`, and `sessionId`, and **reset** `configOptions` to agy's defaults (`gemini-4-carbon`,
  `thought_level: "medium"`, `mode: "default"`) instead of keeping the pre-stop choices.
  Re-applying `options` via `session/set_config_option` right after `session/load` restored
  `gemini-4-hydrogen` / `low` / `default` before the next prompt. Zero replayed conversation
  records or usage rows were added to the log during resume; the follow-up turn replied `"ok"`
  and total ledger usage across the 4 turns was counted once (`23367` input, `1587` output,
  `48203` cache read, `438` thinking, estimated `$0.0539`).

Task 15 end-to-end check (2026-12-11, Claude Code 2.1.346 on `claude-opus-5-5` / `auto` mode,
claude-agent-sdk 0.2.193, agy 1.5.29 on `gemini-4-hydrogen` / `low` / approval `auto`, scratch
git repos through the full Bridge WebView2 app):

- **Side-by-side GUI flow passed with zero adapter errors:** two panes live concurrently; pasted
  32×32 PNG images rendered thumbnails and were read accurately by both harnesses; slash menus
  and commands (`/context` on Claude, `/plan` on agy) worked and refreshed context meters; agy's
  `/plan` and `ask_question` rendered `answer_by: "message"` cards, waited at `turn_done`, and
  resolved on **Approve** / option selection; Claude's composer **Interrupt** button ended a
  streaming turn cleanly (`ended: "interrupted"`); closing the window mid-turn with both panes
  streaming left zero `python`/`claude`/`agy`/`uv`/`uvw` processes behind; reopening restored
  both as `stopped`, **Resume** bumped incarnation to `2` with zero replayed duplicates, and
  Usage page totals matched `events.jsonl` and `ledger.sqlite` exactly.
- **Windows PowerShell 5.1 chaining in agy:** when prompted with `&&`, agy rewrote
  `git add note.txt && git commit -m "add note"` into
  `git add note.txt; if ($LASTEXITCODE -eq 0) { git commit -m "add note" }`. Bridge's rule engine
  failed closed on the `if (...) { ... }` block as specified and showed a Permission card.
  Separate `git add note.txt`, `git commit -m "add note"`, and `git tag e2e1` calls (all
  `BypassSandbox: true`) each reached Bridge via `session/request_permission` (not pre-empted by
  `~/.gemini/antigravity-cli/settings.json`), were auto-allowed by Bridge's `unsandboxed` list,
  and rendered as `auto-allowed: unsandboxed list` in the chat; `git push` opened a Permission
  card (`Outside sandbox`) and was denied cleanly by the operator.

Still owed, for the later terminal-session resume only: how to tell on Windows that a Claude or
agy session is live in another process.

## Later (not designed here)

0. Resuming sessions started in a terminal (after spike 3 above).
1. **Agent blueprints + "Promptify"**: a library of agent definitions (`.md` with a small header,
   like `.claude/agents/code-reviewer.md` and `test-reviewer.md`) that can be dropped into a
   folder/session with a chosen harness and model, edited in a clean UI usable by both developers
   and non-technical teammates (optional avatars/personality), and shared as plain `.md` files over
   Slack or email. Includes a built-in **"Promptify"** workflow: feed a raw brain dump into a repo,
   have the agent read relevant files and iterate interactively to narrow down what you want, and
   hand off the resulting structured prompt into a fresh coding session.
2. **Live view of agy workers and round tables** started by Claude (replacing the black-box feel
   of the `agy-workers` plugin).
3. **Unified cross-harness subagents**: any supported harness/model callable as a subagent of any
   other (e.g. telling a main session to delegate subagents to `agy` on a specific model).
4. **Richer usage analytics, more harnesses & team rollout**: daily/per-model usage graphs and
   comparisons over `ledger.sqlite`, per-user rollups, additional harness adapters beyond Claude
   and agy, and team distribution.

## Left to the builder

Web server library, WebSocket message framing, file layout, the markdown and diff renderers, the
exact SQLite schema, test layout, and how the taskbar flash is done on Windows.
