# Bridge

A desktop app for Windows and Linux that runs Claude Code, Codex, opencode, Mistral Vibe and
Antigravity (`agy`) sessions behind one interface. Start sessions in any folder, view up to four
sessions side by side in resizable panes, get an in-app pulse and a mark on the taskbar when a
session needs you, cut down routine `agy` permission prompts with local approval rules, and track
per-turn token usage.

## Install

### Prerequisites

- **Windows 10 or 11**, or **Linux** with systemd and X11 (tried on Linux Mint 22.3, Cinnamon)
- **[uv](https://docs.astral.sh/uv/)** on `PATH`. It brings Python 3.12 or 3.13.
- On Linux one system package that Qt needs and Mint does not have: `sudo apt install libxcb-cursor0`
- The command-line programs you want to use, on `PATH` and signed in. Bridge needs one of them and
  shows only what is there.

| | Program | Sign in with | The sign-in is kept in | On a second machine |
|---|---|---|---|---|
| Claude Code | `claude` | `claude` | a file, which it renews by itself | sign in again: a shared copy can sign the other machine out |
| Codex | `codex` | `codex login` | a file, which it renews by itself | sign in again, for the same reason |
| OpenCode Go | `opencode` | `opencode auth login` | a key in `auth.json` | the key may be copied |
| Mistral Vibe | `vibe-app-server` | `vibe --setup` | the system's keyring | sign in again |
| Antigravity | `agy` | `agy login` | system keyring | sign in again |

### Setup

```
git clone <repo-url> bridge
cd bridge
uv sync
uv run python tools/make_shortcut.py
uv run bridge --check
```

The last line opens nothing. It says what Bridge has on this computer and what it lacks: the window, git, which programs are
there, which of them are signed in, and the command for whatever is missing. It prints no account name and no key.

- **Windows:** `make_shortcut.py` creates `Bridge.lnk` at the repo root targeting
  `uvw.exe run --project "<repo>" bridge` with Bridge's icon (`bridge/gui/bridge.ico`) so it
  launches with no console window and groups under its own taskbar icon. Double-click `Bridge.lnk`,
  or right-click it → **Show more options** → **Pin to taskbar**.
- **Linux:** it puts Bridge into the menu, under Programming. From there it can be pinned to the
  panel (right-click). The entry carries the `PATH` of the terminal you ran this in, so that chats
  find the same programs as you do there.

Run it again if you move the checkout, and on Linux also after a change to your `PATH`.
`uv run python tools/make_icon.py` regenerates `bridge.ico` and `bridge.png` (stdlib only).

### Newer versions

`git pull` in the checkout and a new start of Bridge is all it takes. Bridge can also do it by itself: turn on
**Settings → Computers → Tell me about newer versions** on each computer where you want that. Bridge then asks the checkout's
`origin` after each start and every six hours, and asks GitHub whether that version's tests passed on Windows and on Linux. If
they did, a bar offers **Update and restart**. If chats are at work, or wait for something that still runs, it asks first; you can
go on with them afterwards.

- The packages are fetched before anything is changed, and an update that fails half-way, at a file in use say, is taken back.
- A newer version that does not start gives way to the one before, and a box says why. If somebody has worked in the checkout
  since the update, it is left as it is.
- Bridge leaves a checkout alone that is on another branch than `main`, or has changed files or commits of its own. Settings
  says so.

### Running from a terminal

```
uv run bridge                   # start Bridge in the background if none runs, and open its window
uv run bridge --start           # the same without a window
uv run bridge --quit            # quit it; with --anyway also while chats are at work
uv run bridge --at-login on     # start Bridge at every login; off, or state to ask
uv run bridge --browser         # serve locally and open in the default browser
uv run bridge --fake            # desktop window against the scripted fake adapter (no tokens)
uv run bridge --data-dir PATH   # override the app data folder
uv run bridge --check           # say what is here and what is missing, and open nothing
uv run bridge --share-usage     # print what was used on this computer, for another one that asks
```

### Bridge runs in the background

Closing the window does not end Bridge: your chats go on, and the next start opens a window again. **Quit Bridge**, at the
bottom of the sidebar, or `uv run bridge --quit` ends it and every chat. If chats are at work, it asks first.

`uv run bridge --at-login on` sets Bridge up to start by itself, without a window. It needs no administrator and starts
nothing right away: a Bridge that runs goes on as it is. `off` takes that back and never stops one that runs.

- On Linux it is a systemd user unit, `bridge.service`. It starts with the computer if your user lingers
  (`loginctl enable-linger`), else when you log in. On Windows it is a task in Task Scheduler and an entry in the Startup
  folder, so Bridge starts when you log on. To end it there, quit Bridge: "End" in Task Scheduler does not.
- After a restart of the computer your chats are in the list as stopped. The next message continues one.
- Run `on` again after you have moved the checkout, or on Linux after a change of your `PATH`.
- A chat that is started before you have logged on has neither your desktop nor your SSH agent.

### From a phone

Bridge can be read and used from a phone: the chats and what changes in them, cards, new chats, messages, settings, notices
and usage. The phone does not reach Bridge itself. A service in front does that runs on the same computer; neither it nor the
app is part of this repository. [docs/phone.md](docs/phone.md) says how they talk to Bridge.

- There is no way in until you put a file with the phone's public key in place: `/etc/bridge/phone-keys` on Linux,
  `C:\ProgramData\Bridge\phone-keys` on Windows. That takes an administrator, on purpose: Bridge does not use a file that its
  own user could change, and says so in its log. On Windows the folder must not inherit the right of every user to create
  files in `C:\ProgramData`. Bridge looks for the file when it starts.
- Whatever acts has to be signed by a phone whose key is in the file. Without a signature the service in front can read, and
  clear a "not seen" mark, and nothing more.
- Without the file, the way in is closed again after the next restart of Bridge, for reading too. If only one of several lines
  goes, that phone can no longer act; whether it can still read is up to the service in front.

### On Linux some things are different

- Whatever a chat starts ends when the chat is closed, also a server it left running. Bridge holds
  every chat in a systemd scope of its own. Where that is not possible, as over plain ssh without a
  user session, Bridge opens, but no chat starts, and it says why.
- Codex may write only if its sandbox works. Bridge tries that when a chat opens. If it fails, the
  chat says why, and Read-only and Plan still work.
- The button in the panel is marked when a chat needs you, instead of flashing.
- Bridge draws its window without the graphics driver, so that one that fails cannot end your chats.
- What you open from Bridge, such as VS Code or the browser, stays open when Bridge quits.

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
  default, `.txt` → Notepad or the desktop's text editor, configurable in **Settings** via the sidebar gear button; UNC paths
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

## Tasks from Vikunja

If you keep your tasks in [Vikunja](https://vikunja.io) (tried with 2.7.0 and 2.7.1), Bridge can show the open ones in its **Backlog**, sorted
by project folder, and start a chat from each. On two computers both show the same.

1. In Vikunja, under **Settings → Bot Users**, make a bot, and share the project with your tasks with it (read and write). Projects
   below that one come along.
2. Create a token for the bot that may do this and no more: *projects*: read all; *tasks*: read all, read one; *labels*: read
   all, create; *tasks labels*: create, delete. Such a token cannot change a task. Make one for each computer.
3. In Bridge, under **Settings → Tasks from elsewhere**, enter the address and the token, and press **Connect**.

- **To sort** has the tasks that no folder was chosen for yet. Drag one into a folder's section, or choose the folder in the
  editor. In Vikunja it then has the tag `/demoapp`, and that is all Bridge writes there. Dragged back, it loses the tag. You
  can also type `*/demoapp` into the title of a new task, on the phone too.
- **A project can belong to a folder** as a whole: write the line `folder: demoapp` into its description in Vikunja. Without
  it, a project goes with a folder that has its name.
- Folders that only your other computer has get a section of their own. Their tasks can be sorted here and started there.
- **A project that you do not want to see**, such as an archive, can be left out: take away its tick in Settings. It is then
  nowhere in Bridge on this computer, and what lies in it neither. In Vikunja nothing changes.
- **The sections of the Backlog** can stand in any order, with or without tasks from Vikunja: drag one by its head. Each
  computer keeps its own order, and that of the folders in the sidebar stays as it is.
- Title, text, priority and "done" are changed in Vikunja. The number of a task opens it there. **Hide in Bridge** takes a
  task out of the list here and leaves it alone there.
- Bridge looks every five minutes while its window is open, when you open the Backlog, and after a turn in a chat that was
  started from a task. The line in the Backlog's head says when it last looked, or what is wrong. A click looks again.
- A prompt for a task begins with a line that you set in Settings, for instance how your chats take and finish a task. The
  task itself follows as a quotation, so nothing in it counts as your own words.

## Triage

The button **Triage** in the Backlog starts a chat that goes through your open tasks with you: what each one asks, what could
be closed, where it belongs, and what comes next. It works with tasks from Vikunja and with those you wrote in Bridge. Choose any installed
harness and a model that can call tools.

1. The first click remembers your folder, harness, model, effort and mode. Take the folder from which you look after your
   projects: the chat reads the instructions that lie there. From then on a click opens the triage chat that is there, or starts
   a new one when that has ended. To change your choices, use **Triage ▾ → Folder, harness, model and effort…**.
2. The chat brings up one matter at a time. It is told to close, merge, archive or change **no task without your yes to that very
   task**, and to say first why, how it knows, and what would be lost. The same holds for comments, unless you allow them once and
   for all. For that it uses what your other chats use too, such as a script of yours. Bridge itself closes nothing, and a task
   that you wrote in Bridge you tick off yourself.
3. It puts the tasks into an order. The Backlog shows it under **In order**: Do next, Waiting, Needs you, Later, and what it has
   not looked at yet. The next triage goes on from there.
4. It shows two kinds of boxes, and nothing happens before you click. **Sort them** puts tasks into folders. **Launch fresh
   session…** opens the launch sheet with the prompt, the folder, the model and the effort filled in, and you can change all of
   it. A task with such an offer has the button in the Backlog too.
5. When all tasks of a launched chat are closed, its box says **Finished**. With **Have it checked** the triage looks at the work
   itself and goes on with the order.

- **A second pair of eyes:** the agent has a fresh subagent judge its prompts, and what it wants to close, before you see them.
  Each box says what came of that, or that nobody else has checked it.
- **It learns:** when you correct it, it suggests a rule and writes it into the page `TRIAGE.md` in its folder after your yes.
  Every triage reads that page first. Your projects, your standing rules and examples of good work belong there too.
- These are instructions to a model, and Bridge cannot see what a command does. What Bridge makes sure of: it begins no turn of a
  triage chat by itself, the chat cannot hand out work to other models, and its boxes do nothing before you click.
- A chat that you launch from a triage does not begin with your own words. If it wants to ask another model, you get a card.
- To change the agent, press **Customize** at it under **Blueprints**. The button then takes your version.

## Where app data lives

All Bridge data is stored under `%LOCALAPPDATA%\Bridge`, on Linux under `~/.local/share/bridge` (overridable via `--data-dir` or the
`BRIDGE_DATA_DIR` environment variable):

- `settings.json` — preferences including `default_harness`, `hidden_commands`, `saved_folders`, `backlog_order`,
  `backlog_view`, `file_openers` (`default` + `by_extension`), `show_statusline`, `monthly_spend_cap`, optional
  friendly `model_aliases`, `deck_look`, `look_for_updates`, `other_computer`, `task_source` and `triage`.
- `page.json` — how the window looks and what it remembers: the theme, widths, what is folded, and your last messages for the up arrow.
- `backlog.sqlite` — the Backlog, with what a triage has put down and offered. `backlog.v1.sqlite` and `backlog.v2.sqlite` are
  copies from before a newer Bridge changed how it is kept.
- `sources\vikunja.json` — the address of your Vikunja and Bridge's key for it, readable by you only.
- `blueprints\*.md` — your personal Global Library of reusable Agent Blueprints (and overrides of
  built-in blueprints).
- `looks\<name>\` — looks of your own for the Deck: `look.json` and its pictures.
- `rules.json` — `agy` approval rules, created on first run from `bridge/rules_default.json`.
- `ledger.sqlite` — SQLite usage ledger recording tokens and cost per turn, also those of another computer that
  counts together with this one.
- `computer.json` — a random number that tells this computer from the other one, and `computers.json` the other one's
  last figures.
- `usage-share` — on Linux the command that another computer runs here by ssh. It is always in `~/.local/share/bridge`.
- `update\` — used when a newer version is installed.
- `claude_spend.sqlite` — what each Claude Code transcript of the month adds to the statusline's dollars,
  so that only new lines are read. It can be deleted; Bridge then reads the month once more.
- `options_cache.json` — cached models, effort levels, and modes reported by each harness.
- `probe\` — empty folder used when probing a harness for its options so project hooks do not run.
- `phone.json` — there while a Bridge with a phone's key file runs: where the service in front finds it, and the key for reading,
  readable by you only. `phone.sqlite` — the numbers of what a phone had Bridge do, and how each ended, for 30 days. No messages, but a
  chat's new title and the reason of a refusal.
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
- **OpenCode** asks for access to paths outside the project. On eligible file reads and shell
  requests, **Allow exact repeats this chat** remembers the displayed request in memory. The
  command, directories and other tool inputs must match. Files and command effects may change
  between runs. Use **Allow** for a single approval. A mode change or stopping and resuming the
  chat clears remembered approvals. Bridge still answers each request with OpenCode's one-time
  option. The phone only offers one-time decisions.
- **Antigravity Native Auto** appears in the Mode menu when `agy` offers it. The CLI decides which
  actions to run, including some outside its sandbox. What the CLI still asks goes through the same
  Bridge approval rules as in Default mode, and you are shown the rest. Bridge’s rules cannot veto
  commands that run without a request. A new chat begins in Native Auto wherever `agy` offers it,
  whatever mode the last one used; choose Default for a chat in which Bridge should see every request.
  A mode changed during a turn holds from your next message on.
- **Codex and Mistral Vibe** have the approval menu too. Under **`auto`**, in the mode their chats
  begin with (Default, Accept edits), Bridge answers **Allow** for a plain command: one that runs in the
  session folder, asks for nothing more (network, extra rights, another folder) and passes checks 3 and 4
  below as an outside-sandbox command. File edits and everything else are shown.
- **Antigravity with Bridge approvals** uses the Default mode and the approval menu in the pane header:
  **`auto`** (default) or **`ask everything`**. Under `auto`, Bridge answers **Allow** on your
  behalf only when **all** of these fail-closed checks pass (otherwise the card is shown to you):
  1. **Known tool shape**: the tool is recognised as a shell command, file edit, or file read with
     cleanly parsed input. MCP tools, other tools, and unparseable commands are always shown.
  2. **Inside the session folder**: file edits and reads resolve inside the session folder (never
     inside Bridge's data folder). Bridge also allows reads of installed instructions at
     `~/.agents/skills/<name>/SKILL.md` and `~/.claude/skills/<name>/SKILL.md` after resolving
     links. This exception grants no edits.
  3. **No `ask` match or external delete**: shell commands must not match any `ask` regex in
     `rules.json` (`git push`, `git merge`, `git rebase`, `git pull`, `git reset --hard`,
     `--amend` other than `--amend --no-edit`, `--force`, `--no-verify`) and must not delete paths
     outside the session folder (including wildcards or variable expansions).
     On Linux, Bridge also recognises a limited form of sandboxed `python3 -` scripts in
     single-quoted EOF here-documents. It checks the syntax for JSON processing and metadata
     requests to GitHub's API or Hugging Face's models API. This check relies on the sandbox.
     It cannot verify local Python imports or where an HTTP redirect leads.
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
- **Antigravity** shows account-wide five-hour and weekly usage by model group in Usage & Spend.
  Bridge asks `agy usage --json` about every five minutes while the window or phone is using Bridge.
  A dash means the percentage is unknown. The date and computer filters apply to the token tables,
  which count Bridge turns only. Dollar figures use [list prices](bridge/prices.json) and may differ
  from what you pay on a subscription.
- **Codex, Mistral Vibe and OpenCode Go** are plans. The statusline shows how much of each limit is used, for the whole account, and
  what this month's use comes to at list prices (`~`), which nobody bills. For OpenCode Go the percentages come from
  [opencode's usage meter](https://opencode.ai/docs/go/), which Bridge asks about every half hour with the Go key from opencode's
  login file, and the dollars from opencode's own history on this PC. Bridge only reads both, and the key goes nowhere else.
  On startup and after each OpenCode turn, Bridge checks that history for missing Go token counts and plan usage in
  **Usage & Spend**. It matches existing local turns by session, model and completion time, including steps across
  automatic context compaction. Ambiguous matches and turns that used subagents keep their original figures.
- Any turn whose model has no price entry or that reports no token counts (such as a cancelled `agy`
  turn) is stored and displayed as **unknown** (shown as `+N?` beside the dollar total), never as
  `$0.00`.

## The usage of two computers

The percentages of a plan are the whole account's, on every computer. Dollars, turns and tokens are what was used on one
computer. If you use Bridge on two, they can count together: enter the address of one under **Settings → Computers** on the
other. From then on, both show the sum. The tooltips name each computer's part, and the **Usage** page can show one alone.

- The computer whose address you enter has to run Linux, take your ssh key, and have opened Bridge once.
- Only the other one asks, every ten minutes while it is open. It gives its own figures along, so nothing has to be entered on the first.
- When the other computer cannot be reached, its last figures stay, with their time.
- Do not copy the logs of Claude Code or Codex from one computer to the other: they would be counted on both.
- What is swapped: the computer's name and a random number for it, the sums of today and of this month, and of each turn of the
  last 31 days its time, harness, model, effort, folder, tokens, and dollars with where they come from. No prompts and no titles.
  Whoever can sign in to a computer by ssh can read this there.
