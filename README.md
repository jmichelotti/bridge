# Bridge

A Windows 11 desktop app that runs Claude Code and Antigravity (`agy`) sessions behind one
interface. Start sessions in any folder, view up to four sessions side by side in resizable panes,
get an in-app pulse and taskbar flash when a session needs you, cut down routine `agy` permission
prompts with local approval rules, and track per-turn token usage.

## Install (for teammates)

### Prerequisites

- **Windows 11**
- **[uv](https://docs.astral.sh/uv/)** on `PATH` (provides Python 3.12/3.13 and `uvw.exe` for
  launching without a console window)
- Your own signed-in CLI installations on `PATH`:
  - **Claude Code**: native `claude.exe` on `PATH`, signed in (`claude` works in a terminal).
  - **Antigravity (`agy`)**: `agy` on `PATH`, signed in (`agy` works in a terminal).

If only one of `claude` or `agy` is installed on `PATH`, Bridge still starts and shows the missing
harness as unavailable in the **New Session** dialog with the reason.

### Setup

```powershell
git clone <repo-url> bridge
cd bridge
uv sync
uv run python tools/make_shortcut.py
```

`tools/make_shortcut.py` creates `Bridge.lnk` at the repo root targeting
`uvw.exe run --project "<repo>" bridge` with Bridge's icon (`bridge/gui/bridge.ico`) so it
launches with no console window and groups under its own taskbar icon. Double-click `Bridge.lnk`,
or right-click it → **Show more options** → **Pin to taskbar**. Run
`uv run python tools/make_icon.py` to regenerate `bridge.ico` and `bridge.png` (stdlib only).

`Bridge.lnk` holds this machine's paths and is ignored by git — run `tools/make_shortcut.py` again
if you move the checkout.

### Running from a terminal

```powershell
uv run bridge                      # desktop window with real Claude and agy adapters
uv run bridge --browser            # serve locally and open in the default browser
uv run bridge --fake               # desktop window against the scripted fake adapter (no tokens)
uv run bridge --data-dir C:\tmp\b  # override the app data folder
```

### Daily controls

- **Saved folders & blank draft panes**: pin project folders in the left sidebar with **+ Folder**,
  collapse or drag-reorder them, and click **`+`** on any folder to open a live blank draft pane
  bound to that folder — choose harness, model, effort, mode, and optional blueprint right in the
  header and start typing with no popup modal. Double-click a session title (or open its `⋮` menu)
  to rename it, or delete finished sessions and unpin/clean up folders from Bridge (your repo files
  and historical ledger rows are never touched).
- **Panes**: split up to four resizable panes; click a session row to show it in the focused pane,
  drag a row onto a pane, or close any session pane (even when only one pane is open, `×` or the
  stopped bar's **Close** button clears back to a blank draft pane). Layout and theme persist
  across restarts.
- **Attention**: sessions that need you appear in a pinned **Needs you** strip at the top of the
  sidebar (even when their folder is collapsed), pulse on the pane border, and flash the taskbar
  button when Bridge is not in the foreground. Press `Ctrl+J` to jump to the next session needing
  you, and `Ctrl+1`–`Ctrl+4` to focus a pane. Multiple-choice Question cards arrange options and
  multi-question prompts into responsive 2-column grids that collapse cleanly on narrow split panes.
- **Text selection, markdown contrast & clickable `file://` links**: drag-select and copy output
  anywhere in chat, code blocks, diffs, tool outputs, and cards. `[label](file:///...#L10-L20)`
  links render as clickable file chips that open in your preferred editor per extension (VS Code by
  default, `.txt` → Notepad, configurable in **Settings** via the sidebar gear button; UNC paths
  and executables under `system` opener are refused).
- **Composer & bottom statusline**: `Enter` sends, `Shift+Enter` adds a newline, `/` opens the
  harness's slash-command menu, paste images directly, or attach/drop files (including before first
  send in draft panes). While a turn is running, **Interrupt** stops it and a new message is queued
  (one per session) until the turn ends cleanly. Toggle the integrated bottom statusline with
  **Status** (or in **Settings**) to display
  `Folder | ⎇ branch | model | effort | ctx % | session $ | claude: $X/cap (%) | agy: ~$Y`.
- **Asking another model** (needs Mistral Vibe or opencode on `PATH`): in a Claude chat, write "ask
  GLM 5.3 through Vibe what it thinks about X" or "have DeepSeek V4.1 Flash research Y". Claude waits
  for the report and goes on with it. If you did not ask in your own words, a card asks you first. A
  helper either reads the folder or searches the web, and cannot change anything.
- **Handing over coding work** (needs opencode on `PATH`): in a Claude chat in Auto, write "use
  DeepSeek V4.1 Flash through opencode to do the coding work in this chat". Claude hands pieces of
  work over and ends its turn, so you can go on talking to it. The other model edits files and runs
  commands in the same folder, and its report comes back as a message with the changes in it. It
  cannot commit, push, install packages, use the web, or reach outside the repository. Bridge judges
  its commands by their text, which stops accidents but is no wall. Add "and have GLM 5.3 review it",
  and a second model reads the changes before Claude does. **Settings** has the same for every new
  Claude chat.
- **Deck**: a live picture of everybody at work, folder by folder, as the crew of a ship: who is
  working, who is done, who needs you, and what they hand each other. Click somebody to open their
  chat. You can give it a ship and figures of your own: see [docs/looks.md](docs/looks.md).
- **Themes**: switch between `bridge` (default), `dark`, `light`, `paper`, `hacker`, and
  `colorblind` in the sidebar footer, with semantic markdown colours and accessible contrasts in
  every theme.

## Agent Blueprints & Promptify

Bridge ships a single-file `.md` **Agent Blueprints** system 100% compatible with Claude Code's
`.claude/agents/*.md` format (parsed with Python stdlib only, zero new dependencies) and delivers
instructions natively on **both** harnesses (`system_prompt.append` + optional `tools` restriction
on Claude Code; `_meta.antigravity.systemPrompt.append` on `agy acp` `session/new` only):

- **Three-tier discovery**:
  - **Built-in**: `Promptify`, `Code Reviewer`, and `Test Reviewer` (read-only package defaults,
    customisable via user overrides with 1-click **Reset to built-in**).
  - **Global Library** (`%LOCALAPPDATA%\Bridge\blueprints\*.md`): create, edit (synced **Visual**
    form + **Raw `.md`** editor with avatar icon/emoji/colour picker and input fields), copy/export
    `.md` files for Slack or email sharing, and import via file picker, drag-and-drop, or paste.
  - **Repo Agents** (`<folder>\.claude\agents\*.md`): auto-discovered read-only for the active
    folder with **Copy to my library** (Bridge never writes into your repo's `.claude/agents/`).
- **Drag-onto-pane launch & active-agent animation**: drag any agent chip from the collapsible
  sidebar **Agents** shelf directly onto a pane (or click **Run agent…** in the pane header, or pick
  a blueprint in a draft pane) to open the **Launch Blueprint** sheet and run a fresh side-by-side
  session linked via `parent_session_id`, complete with an orbital avatar ring and sticky live step
  telemetry banner while working.
- **Promptify & fresh-session handoff**: launch **Promptify** in a repo, paste a raw brain dump or
  meeting notes, iterate read-only as it verifies real files, and get a highlighted **Ready-to-Launch
  Prompt** card for ```` ```bridge-prompt ```` (and ```` ```prompt ````) blocks with **Copy** and
  **Launch fresh session…**. Every assistant message also includes a subtle `Copy · Hand off to
  fresh session…` footer. The **Handoff** modal lets you edit the prompt, choose folder/harness/
  model/effort/mode/optional blueprint (defaulting to a plain coding session), open side-by-side or
  replace the pane, and either **Start & send now** or **Start & open in composer** to attach files
  or screenshots first.

## Where app data lives

All Bridge data is stored under `%LOCALAPPDATA%\Bridge` (overridable via `--data-dir` or the
`BRIDGE_DATA_DIR` environment variable):

- `settings.json` — preferences including `default_harness`, `hidden_commands`, `saved_folders`,
  `file_openers` (`default` + `by_extension`), `show_statusline`, `monthly_spend_cap`, optional
  friendly `model_aliases`, and `deck_look`.
- `blueprints\*.md` — your personal Global Library of reusable Agent Blueprints (and overrides of
  built-in blueprints).
- `looks\<name>\` — looks of your own for the Deck: `look.json` and its pictures.
- `rules.json` — `agy` approval rules, created on first run from `bridge/rules_default.json`.
- `ledger.sqlite` — SQLite usage ledger recording tokens and cost per turn.
- `claude_spend.sqlite` — what each Claude Code transcript of the month adds to the statusline's dollars,
  so that only new lines are read. It can be deleted; Bridge then reads the month once more.
- `options_cache.json` — cached models, effort levels, and modes reported by each harness.
- `probe\` — empty folder used when probing a harness for its options so project hooks do not run.
- `sessions\<session_id>\events.jsonl` & `session.json` — append-only event log and session state.
- `attachments\<session_id>\` — copies of non-image files dropped or pasted into the composer
  (files picked via the native file dialog are referenced by their original path; nothing is ever
  copied into your repo).
- `logs\bridge_<started>.log` — stderr log written automatically when Bridge starts without a
  console window (such as from `Bridge.lnk`).

Bridge never edits `~/.gemini/antigravity-cli/settings.json` or any Claude Code settings file, and
never runs either harness with `--dangerously-skip-permissions`, `toolPermission: always-proceed`,
or `bypassPermissions`.

## Approval rules and their limits

### How approval works

- **Claude Code sessions** use Claude Code's own permission modes (`auto` by default, plus `default`,
  `acceptEdits`, and `plan`), changeable in the pane header. Bridge never auto-answers a Claude
  request — every permission prompt, question, or plan approval Claude sends is shown to you.
- **Antigravity (`agy`) sessions** have a per-session approval setting in the pane header:
  **`auto`** (default) or **`ask everything`**. Under `auto`, Bridge answers **Allow** on your
  behalf only when **all** of these fail-closed checks pass (otherwise the card is shown to you):
  1. **Known tool shape**: the tool is recognised as a shell command, file edit, or file read with
     cleanly parsed input. MCP tools, other tools, and unparseable commands are always shown.
  2. **Inside the session folder**: file edits and reads resolve inside the session folder (never
     inside `%LOCALAPPDATA%\Bridge`).
  3. **No `ask` match or external delete**: shell commands must not match any `ask` regex in
     `rules.json` (`git push`, `git merge`, `git rebase`, `git pull`, `git reset --hard`,
     `--amend` other than `--amend --no-edit`, `--force`, `--no-verify`) and must not delete paths
     outside the session folder (including wildcards or variable expansions).
  4. **Outside-sandbox allow list (`BypassSandbox`)**: commands asking to leave `agy`'s sandbox
     must pass check 3 **and** every `;` / `&&` / `||` segment must match a full-line pattern in
     `rules.json`'s `unsandboxed` list (routine local `git` writes/reads, `uv run pytest`,
     `uv sync`, read-only PowerShell) with no pipes, redirects, subshells, or `git` global flags
     (`-c`, `-C`, `--exec-path`, `--git-dir`). Any other outside-sandbox request is shown marked
     **outside sandbox**, with **Allow and add to my list** to append that exact command line to
     Bridge's `rules.json`.

Every automatic approval is logged in `events.jsonl` and shown in the chat as `auto-allowed` with
the rule that matched. Questions and plans are never auto-answered.

### Limits (not a security boundary)

Bridge's `agy` approval rules decide who clicks **Allow** for convenience; they are **not** a
security boundary:

- **The `ask` list is leaky.** Wrapping a command in a script or interpreter one-liner (for
  example a `.ps1` file or `python -c ...`) will not match a command-line pattern. Sandboxed
  commands are still constrained by `agy`'s sandbox; auto-allowed sandbox bypasses are not.
- **Auto-allowing a sandbox bypass removes the sandbox for that command and anything it starts.**
  `git commit` and `git checkout` run the repo's git hooks, and `uv run pytest` executes the
  repo's code — all outside the sandbox — and an agent could write a hook or test from inside the
  sandbox first. The rule engine blocks command chaining and `git` flag tricks, not code executed
  by an allowed command.
- **The harness can pre-empt Bridge.** Bridge can only decide on permission requests that `agy`
  actually sends it. Anything already permitted by your own `~/.gemini/antigravity-cli/settings.json`,
  mode, or sandbox runs without reaching Bridge, so Bridge's rules can only make `agy` ask *less*
  than the terminal, never *more*.
- **Shell commands could edit `rules.json`.** Because `%LOCALAPPDATA%\Bridge` sits outside every
  session folder, a direct file-edit request for `rules.json` always prompts; a shell command
  modifying it is only guarded by the leaky command patterns above.
- **Harness CLIs move fast.** Updates to Claude Code or `agy acp` can change wire messages. When
  an adapter receives a message it does not recognise, Bridge logs an error event with the raw
  payload instead of guessing.

## Usage ledger and pricing note

The **Usage** page totals Bridge-managed tokens and dollars by harness, model, and folder for today,
the last 7 days, and the last 30 days. In the **bottom statusline**, monthly spend is split between
**Claude** (combining Bridge's `ledger.sqlite` Claude totals with a strictly read-only,
session-deduplicated scan of local Claude Code transcripts under `~/.claude/projects/**/*.jsonl`,
against your optional `monthly_spend_cap`) and **`agy`** (estimated monthly spend from Bridge's
`ledger.sqlite`, prefixed with `~`). The `agy` figure is left out on a machine where `agy` is not on
PATH and has no turns this month.

- **Claude Code** turns in Bridge store exact per-turn token counts and dollar deltas reported by
  Claude Code; external local Claude transcripts are estimated read-only from token counts.
- **Antigravity (`agy`)** dollar figures are **list-price estimates** computed from
  [`bridge/prices.json`](bridge/prices.json), **not** what the shared org credit pool is actually
  charged.
- **Codex, Mistral Vibe and OpenCode Go** are plans. The statusline shows how much of each limit is used, for the whole account, and
  what this month's use comes to at list prices (`~`), which nobody bills. For OpenCode Go the percentages come from
  [opencode's usage meter](https://opencode.ai/docs/go/), which Bridge asks about every half hour with the Go key from opencode's
  login file, and the dollars from opencode's own history on this PC. Bridge only reads both, and the key goes nowhere else.
- Any turn whose model has no price entry or that reports no token counts (such as a cancelled `agy`
  turn) is stored and displayed as **unknown** (shown as `+N?` beside the dollar total), never as
  `$0.00`.
