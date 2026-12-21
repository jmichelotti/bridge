# Bridge Stage 2: Workspace Ergonomics, Agent Blueprints & Promptify

Date: 2026-12-11. Status: approved by the operator 2026-12-11 (follows completed Stage 1 spec
`docs/superpowers/specs/2026-12-11-bridge-design.md` and live `agy` ACP system-prompt spikes
recorded below).

## Intent

Stage 1 proved that Bridge can host Claude Code and Antigravity (`agy`) side by side behind one
interface with structured events, local approval rules, and a SQLite usage ledger. Daily use of
Stage 1 also surfaced five immediate workspace friction points (text selection, `file://` links,
markdown colour contrast, sidebar folder organisation, and a terminal-style bottom statusline).

Stage 2 does two things in order:

1. **Make the daily workspace genuinely pleasant** — fix text selection and `file://` links with
   per-extension opener preferences, raise markdown readability across all six themes, organise
   the sidebar around collapsible/reorderable saved folders with a zero-modal blank draft-pane
   workflow and session renaming, and add a toggleable bottom statusline matching the operator's
   terminal habits.
2. **Deliver Agent Blueprints + "Promptify"** — a plain-`.md` library of reusable agent
   definitions compatible with `.claude/agents/*.md`, shareable as single `.md` files over Slack
   or email, droppable onto any active pane/folder with a sleek active-agent animation, and
   anchored by a flagship **Promptify** workflow that turns raw brain dumps into grounded,
   fresh-session-ready prompts with one-click handoff.

Stage 2 keeps clean seams for Stage 3 (live `agy-workers` / round-table view) and Stage 4
(unified cross-harness subagents, terminal session resume, and rich usage charts).

## Goals (Stage 2)

1. **Workspace ergonomics (Milestone 1):**
   - Drag-select and copy text anywhere in chat output, code blocks, tool outputs, diffs, and cards.
   - Render `[label](file:///...#L10-L20)` links as clickable file chips that open in the user's
     preferred editor per file extension (VS Code by default, configurable e.g. `.txt -> notepad`,
     `.py` / `.md -> vscode`, or custom command).
   - Clear semantic colour differentiation in markdown output (headings, bold, inline code, links,
     blockquotes, list markers) across all six themes (`bridge`, `dark`, `light`, `paper`,
     `hacker`, `colorblind`).
   - Collapsible, drag-to-reorder saved folders in the sidebar, session renaming, and a blank
     draft-chat pane flow: clicking `+` on a folder binds the chat pane to that folder so you pick
     harness, model, effort, and mode and start typing with no modal popup.
   - Optional bottom statusline alongside `/ commands`, `Img`, and `File`:
     `Folder | git branch | model | effort | ctx % | session $ | overall $`, toggleable on/off.
2. **Agent Blueprints engine & library (Milestone 2):**
   - Single-file `.md` blueprint format 100% compatible with `.claude/agents/*.md` (standard
     top-level frontmatter plus optional nested `bridge:` metadata), parsed with Python stdlib
     only (zero new runtime dependencies).
   - Native system-prompt injection on **both** harnesses: Claude Code `system_prompt.append`
     (plus optional `tools` restriction, never `allowed_tools`) and `agy` ACP native
     `_meta.antigravity.systemPrompt.append` on `session/new` only (proven in the spikes below).
   - Three-tier discovery: **Built-in** (`Promptify`, generic `Code Reviewer`, generic
     `Test Reviewer`), **Global Library** (`%LOCALAPPDATA%\Bridge\blueprints\*.md`, full CRUD),
     and **Repo Agents** (`<folder>\.claude\agents\*.md`, auto-discovered read-only with
     "Copy to my library").
   - Clean Library UI usable by developers and non-technical teammates (QA, test managers,
     directors): browse, search, visual form + raw `.md` editor, avatar/personality customisation,
     and single-file `.md` import/export (file picker, drag-drop, copy/paste `.md`).
3. **Drag-onto-pane launch & active-agent animation (Milestone 3):**
   - Compact draggable Blueprints shelf right in the sidebar so blueprints can be dragged directly
     onto any pane while workspaces remain visible (plus a "Run agent…" action in the pane header).
   - Dropping a blueprint onto a pane starts a fresh session in that folder (defaulting to
     side-by-side when `< 4` panes, linked via `parent_session_id`), via a fast Launch sheet for
     harness/model/effort/mode overrides and any declared blueprint inputs.
   - Sleek animated active-agent presentation (orbital/radar ring around the blueprint avatar,
     accent sweep, live step status banner) while the agent works through the folder, built behind
     an extensible avatar renderer ready for future custom images and 3D GIFs.
4. **Promptify workflow & fresh-session handoff (Milestone 4):**
   - Built-in **Promptify** blueprint grounded in real repo exploration: reads relevant files,
     separates next-session scope from long-term moonshot ideas, captures hard stakeholder
     constraints, asks focused clarifying questions, and emits a self-contained prompt inside a
     ```` ```bridge-prompt ```` block.
   - Highlighted **Ready-to-Launch Prompt** card with **Copy** and **Launch fresh session…**
     (plus a universal fallback **Hand off to fresh session…** action on every assistant message),
     opening a handoff sheet pre-filled with the repo folder, editable prompt, harness/model/effort/
     mode pickers, pane placement, and send-now vs pre-fill composer.

## Non-goals (Stage 2)

- Automated multi-agent pipelines or chained blueprint runs (Stage 3/4).
- Live view of `agy-workers` or round-table threads started by Claude (Stage 3).
- Cross-harness subagent dispatch (Stage 4).
- Resuming sessions started in an external terminal (Stage 4).
- Usage charts / time-series graphs or merging external terminal transcripts into `ledger.sqlite`
  (Stage 4).
- Writing or modifying files inside a target repo's `.claude/agents/` directory from Bridge.
- Custom image / 3D GIF upload UI in Stage 2 (the `avatar` schema and renderer leave the
  `kind: "image"` seam ready without adding asset-management complexity yet).

## Anti-goals & Standing Rules (carried from Stage 1)

- No new runtime dependencies without operator approval (`aiohttp`, `pywebview>=5.3`,
  `claude-agent-sdk>=0.2.193` only; frontmatter parsing uses Python stdlib).
- Never use `--dangerously-skip-permissions`, `toolPermission: always-proceed`,
  `bypassPermissions`, or Claude's `allowed_tools` (which auto-approves without prompting).
- Never edit `~/.gemini/antigravity-cli/settings.json` or any Claude Code settings file.
- "Cost unknown" is always stored and shown as unknown, never folded into `$0.00`.
- Default `bridge` theme and built-in SVG avatars are 100% original work (no franchise names,
  logos, fonts, sounds, or artwork).

## Live Spikes (2026-12-11, this laptop)

All checks ran in temporary scratch git repos on `agy` **1.5.29** (`Antigravity ACP Server`),
model `gemini-4-hydrogen` at thinking level `low`, with operator gate approval.

### Spike 1 — `agy acp --agent` and workspace agent discovery (1 call, 11,073 tokens)

- `agy agents` in a scratch repo containing `.agents/agents/ws-agent.md` and
  `.claude/agents/claude-agent.md` exited `0` with empty output.
- `agy acp --agent <external.md>`, `--agent ws-agent`, and `--agent claude-agent` all opened
  without error (`session/new` succeeded), but the live call with `--agent <external.md>`
  silently ignored the external `.md` file (`reply: "I do not have a secret code word."`,
  `11,020` input / `53` output / `43` thinking tokens).
- However, `initialize` returned:
  ```json
  "agentCapabilities": {
    "_meta": {
      "antigravity": {
        "tier": true,
        "systemPrompt": { "append": true },
        "autoReview": true
      }
    }
  }
  ```

### Spike 2 — `agy acp` native `_meta.antigravity.systemPrompt.append` (2 calls, 22,540 tokens)

- **Call 1 (`session/new`, 11,110 tokens):** Sent
  `"_meta": {"antigravity": {"systemPrompt": {"append": "Rule A: Your alpha code is COBALT-77. Rule B: Your beta code is JADE-99."}}}`
  in `session/new` params, then asked only for the alpha code. Reply: **`COBALT-77`** (native
  system-prompt appending works cleanly on `session/new`!).
- **Call 2 (`session/load`, 11,430 tokens):** Closed the `agy acp` process, started a new one,
  and called `session/load` with `"_meta": {"antigravity": {"systemPrompt": {"append": "Rule C: Your gamma code is AMBER-42."}}}`.
  Then asked for both the unmentioned beta code (from `session/new`) and the gamma code (from
  `session/load`). Reply: **`beta=JADE-99 gamma=AMBER-42`**.
- **Consequence for design:**
  1. `agy acp` **persists** `session/new`'s `systemPrompt.append` inside its saved session state.
  2. Sending `_meta.antigravity.systemPrompt.append` again on `session/load` **appends a second
     copy** on top of the persisted prompt.
  3. Therefore, `AgyAdapter.open()` MUST send `_meta.antigravity.systemPrompt.append` **only when
     `resume_id is None` (`session/new`)**, and MUST omit it on `session/load`.
  4. `AgyAdapter.open()` MUST also restrict `session/set_config_option` calls to actual ACP config
     keys (`model`, `effort`, `mode`), never forwarding `append_system_prompt` or `tools`.

### Task 11 Live End-to-End Verification (2026-12-12, scratch git repo)

Run through the full Bridge server & WebSocket API in an isolated temporary scratch git repo
(`BRIDGE_DATA_DIR` temp folder; operator gate approved). Observed versions: **Python 3.13.14**,
**Claude Code 2.1.346**, **claude-agent-sdk 0.2.193**, **agy 1.5.29**, **aiohttp 3.14.5**,
**pywebview 6.2.1**.

- **Opener, settings, rename & delete checks:** `file:///` URI `calc.py#L1-L5` resolved to
  `vscode` (`code.CMD -g "...\calc.py:1"`). `save_settings` persisted `saved_folders`,
  `show_statusline`, `monthly_spend_cap`, and `model_aliases`. `rename` updated title cleanly;
  `delete_session` removed `sessions/<id>` while preserving repo files and `ledger.sqlite` turns.
- **Claude Code Reviewer (`haiku`, `effort: low`, `mode: plan` — 1 call):** Delivered
  `append_system_prompt` and `tools` restriction with zero adapter errors; followed
  `code-reviewer.md`'s `[fix]` methodology verbatim against `calc.py`'s unstaged diff. (As seen
  in Stage 1 Task 9, Claude Code routed `plan` mode on `haiku` to `claude-sonnet-5-5`: `1,237` in
  / `814` out / `37,109` cache read / `37,890` cache write / `345` thinking, `$0.1634` reported.)
- **Claude Promptify + Fresh-Session Handoff (2 calls):** Promptify inspected `calc.py` read-only
  and emitted a self-contained 2,312-character ```` ```bridge-prompt ```` block with zero adapter
  errors (`$0.1787` reported). Handing off via `create(..., parent_session_id=<promptify_sid>)`
  opened a fresh linked session (`parent_session_id` verified in `summaries()`) that replied
  `HANDOFF_OK` cleanly.
- **Deduplicated Claude + `agy` monthly statusline spend:** Before the live check, read-only scan
  of `~/.claude/projects/**/*.jsonl` measured `$1,101.22` across `11,419` turns (`0` unknown).
  After the 3 live Bridge Claude calls (`$0.3489`, `3` turns), `usage_summary` reported
  `bridge_dollars: $0.3489` + `external_dollars: $1,101.22` = `$1,101.57` (`11,422` turns, `0`
  unknown) — zero double-counting of the live Bridge Claude transcripts, alongside `agy: ~$0.0340`
  (`2` turns, `0` unknown).
- **`agy` Code Reviewer & Resume (`gemini-4-hydrogen`, `low`, `plan` — 2 calls):**
  - Call 1 (`session/new` with `_meta.antigravity.systemPrompt.append`): cited `[calc.py](file:///...)`
    with `[fix]` markers and `Verdict: Request changes` matching `code-reviewer.md` (`14,731` in /
    `490` out / `10,120` cache read / `256` thinking).
  - **Observed ACP notification:** Switching `agy` into `plan` mode emitted
    `{"sessionUpdate": "current_mode_update", "currentModeId": "plan"}`. Updated
    `bridge/adapters/agy_map.py` (pinned in `tests/test_agy_map.py`) so `current_mode_update`
    updates the session's `mode` option cleanly without raising an unknown-update error card. Also
    removed premature `GitBranchCache.invalidate()` on `turn_done` in `bridge/manager.py` so
    `git_branch` never blinks to `None` while the background `force=True` refresh runs.
  - Call 2 (`stop` + `resume` via `session/load` omitting `_meta`): bumped `incarnation` to `2`,
    replayed `""` (zero duplicates), replied `RESUMED_OK` with zero errors (`2,759` in / `43` out /
    `11,218` cache read / `37` thinking), and recorded exactly `2` total turns (`$0.0340` estimated)
    in `ledger.sqlite`.

## Design

### 1. Workspace Ergonomics (Milestone 1)

#### 1.1 Text selection & copying
- Pass `text_select=True` to `webview.create_window(...)` in `bridge/app.py` (pywebview defaults
  this to `False`, which disables drag-selection across the WebView2 window).
- Keep `user-select: none` only on interactive chrome (splitters, buttons, sidebar drag handles,
  diff line-number gutters, prompt chevrons); ensure chat prose, code blocks, tool outputs, diffs,
  thinking blocks, request cards, and error payloads allow standard mouse drag-select and `Ctrl+C`.

#### 1.2 Clickable `file://` links & per-extension file openers
- `bridge/openers.py` parses `file:///` URIs (supporting Windows drive paths like
  `file:///E:/dev/bridge/bridge/adapters/agy.py#L10-L20` and URL-encoded spaces) into
  `FileTarget(path: Path, line: int | None, end_line: int | None)`.
- **Fail-closed safety checks:**
  - Only `file:` URIs with a local drive path are accepted; UNC network shares (`\\server\...`)
    and non-existent files or directories are refused with a clear error message.
  - Built-in opener presets:
    - `vscode` (default): invokes `code -g "<path>:<line>"` (or `code "<path>"` without a line)
      using `shutil.which("code") or shutil.which("code.cmd")`, falling back to `system` only if
      VS Code is not installed and the extension is not executable.
    - `notepad`: invokes `notepad.exe "<path>"`.
    - `explorer`: invokes `explorer.exe /select,"<path>"`.
    - `system`: invokes `os.startfile(str(path))` — refuses executable extensions
      (`.exe`, `.bat`, `.cmd`, `.com`, `.ps1`, `.vbs`, `.vbe`, `.js`, `.jse`, `.wsf`, `.msi`,
      `.msp`, `.scr`, `.lnk`, `.reg`, `.hta`, `.pif`) so clicking a link can never run a binary.
    - Custom command list (`list[str]`): substitutes `{path}` and `{line}` into arguments and
      spawns with `subprocess.Popen(argv, shell=False)` (never shell interpolation).
- **Per-extension user preferences** live in `%LOCALAPPDATA%\Bridge\settings.json`:
  ```json
  {
    "file_openers": {
      "default": "vscode",
      "by_extension": {
        ".txt": "notepad",
        ".py": "vscode",
        ".md": "vscode"
      }
    }
  }
  ```
  Extension lookup is case-insensitive (`.TXT` matches `.txt`).
- **UI & API:**
  - `markdown.js` renders `[label](file:///...)` as `<a class="md-file-link">` styled as a subtle
    clickable file chip showing the label (and full path + line range on hover).
  - Clicking routes through `window.pywebview.api.open_file(href)` in desktop mode or WS op
    `open_file` in browser mode; any refusal (missing file, blocked extension) displays a toast.
  - A clean **Settings** modal (gear button in the sidebar footer) lets users choose the default
    opener, add/edit/remove per-extension rules, toggle the bottom statusline, and configure an
    optional monthly spend cap.

#### 1.3 Semantic markdown colour differentiation
- Add dedicated markdown typography variables to all six themes in `bridge/gui/themes.css`:
  `--md-heading`, `--md-strong`, `--md-em`, `--md-code-text`, `--md-code-bg`, `--md-code-border`,
  `--md-link`, `--md-link-hover`, `--md-file-bg`, `--md-file-border`, `--md-quote-border`,
  `--md-quote-bg`, `--md-list-marker`.
- In the default `bridge` theme, preserve the dark deep-space command-deck aesthetic while giving
  clear visual hierarchy: crisp ice-cyan headings & links, pure white bold emphasis, warm amber
  inline code chips, soft silver prose, distinct list markers, and structured code/table surfaces.
- In `colorblind`, every markdown token uses Okabe-Ito-safe high-luminance separation (sky blue,
  gold, lavender, white).

#### 1.4 Saved folders, session rename, and blank draft-chat panes
- **Saved folders** (`settings.json` -> `saved_folders: [{"path": str, "collapsed": bool}, ...]`):
  - Ordered list of pinned project folders in the left sidebar.
  - Each folder group is collapsible, **drag-and-drop reorderable**, and displays:
    - Collapse chevron + folder basename (full path on hover)
    - Rollup state indicator when collapsed (pulsing `!` if any child session is `waiting`, spinner
      dot if any is `working`)
    - `+` button to immediately target a blank chat pane to that folder
    - `⋮` menu (`New chat in folder`, `Run blueprint in folder…`, `Remove folder`)
  - A compact pinned **Needs you** strip appears at the top of the sidebar whenever any session is
    in `waiting`, so collapsing a folder never hides an alert.
  - Any session whose folder is not in `saved_folders` appears under an **"Other sessions"** group
    with a 1-click **Pin folder** action.
  - An **+ Add folder** button in the sidebar header adds a folder via the native folder picker
    (or text input in browser mode).
- **Session renaming:**
  - `Session.rename(title: str)` updates `self.title`, sets `self.title_custom = True`, persists
    both in `session.json`, appends a `title` event to `events.jsonl`, and notifies subscribers.
  - Harness-emitted `title` events (such as `agy`'s `session_info_update`) do not overwrite a
    session once `title_custom` is `True`.
  - WS op `rename` (`{op: "rename", session, title}`).
  - In the sidebar, `"Rename"` in the row `⋮` menu (or double-clicking the session title) opens an
    inline input (`Enter` commits, `Esc` cancels).
- **Blank / Draft chat pane flow:**
  - When a pane has no active session (`pane.session === null`), it displays a live **draft chat
    pane** (`pane.draft = {folder, harness, options, blueprintId}`) rather than a dead empty stub
    and blocking modal.
  - The draft pane header provides live `<select>` controls for **Folder** (display + Browse/edit
    when unset), **Harness**, **Model**, **Effort**, **Mode**, and **Blueprint** (default:
    `Plain session`), plus a `Refresh` probe button when needed. Options are loaded from the
    harness cache (auto-probing once on demand if empty).
  - Clicking `+` on a saved folder in the sidebar:
    - If the focused pane is already a draft pane, binds that pane to the folder and focuses its
      composer.
    - Otherwise, if another pane is an empty draft pane, binds and focuses that pane.
    - Otherwise, if `< 4` panes are open, splits a new draft pane bound to that folder.
    - Otherwise (4 panes full), switches the focused pane to a draft pane for that folder.
  - Typing a message in a draft pane's composer and pressing `Enter` creates the session (via
    `create` or `launch_blueprint`), transitions the pane seamlessly in place, subscribes from
    `seq=1`, and sends the prompt (including any pasted images or attached files — files attached
    in draft mode are uploaded after session creation before sending!).

#### 1.5 Bottom statusline option
- Toggleable via `settings.json` (`show_statusline: true` by default, switchable in Settings and
  via a compact toggle button) plus optional `monthly_spend_cap: float | null` (e.g. `1600`).
- Rendered cleanly as a sleek single-line bar integrated with the composer's bottom toolbar
  (alongside `/ commands`, `Img`, `File`, wrapping cleanly on narrow split panes):
  ```
  Folder | ⎇ branch | model | effort | ctx: 24% | session: $0.14 | month: $42.10
  ```
  (or `month: $42.10/1600 (3%)` when a cap is set; appends `+N?` whenever unknown-cost turns exist
  for the session or month, never folding unknown into zero).
- **Backend data:**
  - `bridge/gitinfo.py`: async `get_git_branch(folder: Path) -> str | None` via
    `git rev-parse --abbrev-ref HEAD` (2 s timeout, short TTL cache, invalidated on `turn_done`).
  - `Ledger.session_totals(session_id: str)` and `Ledger.range_totals(since_ts: float)` (with an
    added SQLite index `idx_turns_session` on `turns(session_id)`).
  - Session summaries include `git_branch`, `effort`, `session_dollars`, and
    `session_unknown_turns`; WS op `usage_summary` returns today + month-to-date totals.
- Context % and cap % use theme status colours (`<70%` ok, `70–89%` warn, `>=90%` crit).

---

### 2. Agent Blueprints Format, Storage & Adapters (Milestone 2)

#### 2.1 Single-file `.md` blueprint format (`.claude/agents/*.md` compatible)
Every blueprint is a UTF-8 Markdown file with YAML-subset frontmatter between `---` lines:

```markdown
---
name: code-reviewer
description: Second-pass read-only review of changed code for duplication, correctness, and readability.
tools: Read, Grep, Glob, Bash
bridge:
  title: Code Reviewer
  tagline: Sharp second pair of eyes on your git diff
  avatar:
    kind: icon
    value: shield
    color: cyan
  harness: claude
  model: ""
  effort: high
  mode: plan
  read_only: true
  output_kind: report
  inputs:
    - name: scope
      label: Files or scope to review
      type: textarea
      required: false
      default: ""
      placeholder: Leave blank to inspect git status & git diff
  starter_prompt: |
    Review the current changes in this repository.
    {{scope}}
---

You review code that someone else just wrote in this repository. You do not edit files...
```

- **Compatibility rules:**
  - Top-level keys (`name`, `description`, `tools`, `model`) follow Claude Code's
    `.claude/agents/*.md` convention verbatim, so existing agents like
    repo `.claude/agents/code-reviewer.md` and `test-reviewer.md` files parse cleanly with zero
    changes, and exported Bridge blueprints work if dropped into a repo's `.claude/agents/`.
  - Bridge-only UI and launch defaults live under `bridge:` so Claude Code ignores them cleanly.
  - Shorthand `avatar: shield` or `avatar: "🧭"` is accepted on read and normalised to
    `{kind, value, color}`.
  - `avatar.kind` supports `"icon"` (12 curated original inline SVGs), `"emoji"` (any Unicode
    emoji/glyph), and reserves `"image"` (path/URL/GIF) for future custom images and 3D GIFs.
  - `inputs` supports `type: "text" | "textarea" | "select"` (with optional `choices` for
    `select`), `label`, `required`, `default`, `placeholder`.
  - `starter_prompt` performs simple `{{name}}` substitution (missing/empty optional inputs expand
    to `""`, trimming excess blank lines). If `starter_prompt` is omitted or empty, launching opens
    the session ready for the operator's first message in the composer.
  - Implemented in `bridge/blueprints.py` with **Python stdlib only** (no PyYAML). Malformed files
    in a folder are skipped with a surfaced warning rather than crashing discovery.

#### 2.2 Three-tier library & Slack/email sharing
1. **Built-in (`bridge/blueprints/*.md`, read-only package files):**
   - `promptify.md` — **Promptify** (brain dump -> grounded, structured prompt)
   - `code-reviewer.md` — **Code Reviewer** (repo-neutral review
     methodology: Duplication, Functional correctness, Readability, Architecture/Placement,
     **fix** vs **decision** findings with `path:line`)
   - `test-reviewer.md` — **Test Reviewer** (repo-neutral test review
     methodology: Obsolete, Outdated, Mis-reporting, Duplicate, Misplaced, Uncovered; runs
     related tests and calls out skipped or tautological tests)
2. **Global library (`%LOCALAPPDATA%\Bridge\blueprints\*.md`, full CRUD):**
   - Creating or customizing a built-in saves `<slug>.md` here (atomic write, strict slug regex
     `^[a-z0-9][a-z0-9_-]{0,63}$`).
   - A library file with the same `name` as a built-in overrides the built-in (shown with a
     `Customized` badge and a **Reset to built-in** action that deletes the user override).
3. **Repo agents (`<folder>\.claude\agents\*.md`, read-only auto-discovery):**
   - Discovered dynamically for the active pane's folder (or selected target folder in the Library).
   - Displayed with a `Repo` badge naming the folder, directly launchable, and offering
     **Copy to my library** (Bridge never writes into a target repo).
- **Sharing flow (Slack / email):**
  - **Export `.md`**: saves the single self-contained `.md` file via native Save dialog (or
    browser download).
  - **Copy `.md`**: copies the raw `.md` file text directly to clipboard.
  - **Import `.md`**: supports native file picker, drag-and-drop `.md` file(s) onto the Library
    view, or **Paste `.md`** in a clean modal (paste straight from Slack/email -> validated
    preview -> save to library, with safe handling if the slug already exists).

#### 2.3 Cross-harness delivery & session metadata
- **System prompt:**
  - Passed via `options["append_system_prompt"]`.
  - `ClaudeAdapter.open`: sets `system_prompt = {"type": "preset", "preset": "claude_code", "append": ...}` on both new and resume (already wired).
  - `AgyAdapter.open`: sets `"_meta": {"antigravity": {"systemPrompt": {"append": ...}}}` on
    `session/new` **only** (`resume_id is None`), never on `session/load` (per Spike 2).
- **Tools & mode:**
  - If the blueprint declares `tools` (e.g. `Read, Grep, Glob, Bash`), Bridge passes
    `options["tools"] = "Read,Grep,Glob,Bash"`:
    - `ClaudeAdapter.open` passes `tools=[...]` to `ClaudeAgentOptions` (restricting available
      tools without auto-approving — **never** `allowed_tools`).
    - `AgyAdapter.open` ignores `options["tools"]` (not forwarded to `session/set_config_option`)
      and relies on `mode` (`plan` for read-only blueprints) + system prompt instructions.
  - Cross-harness mode mapping at open:
    - Claude: maps `accept-edits` -> `acceptEdits`.
    - `agy`: maps `acceptEdits` -> `accept-edits`, `auto` -> `default` (Bridge's `approval="auto"`
      handles routine `agy` approvals).
- **Session persistence (`session.json`):**
  - Persists `parent_session_id`, `started_by_tool_id`, `title_custom`, and `blueprint` summary
    (`{id, name, title, source, avatar, output_kind}`).
  - `options` keeps `append_system_prompt` and `tools` in `session.json` so Claude resume works
    identically, while `manager.summaries()` omits `append_system_prompt` from the lightweight
    sidebar payload and exposes `blueprint` + `parent_session_id`.

---

### 3. Blueprints UI, Drag-onto-Pane & Active Agent Animation (Milestone 3)

#### 3.1 Full Blueprints Library view + Sidebar Agents shelf
- **Blueprints view** (`#blueprints-view`, toggled from sidebar footer alongside `Usage`):
  - Search input, source filter tabs (`All`, `Built-in`, `Library`, `Repo`), and **+ New
    Blueprint** / **Import `.md`** buttons.
  - Card grid designed to feel welcoming for both developers and non-technical teammates (QA,
    directors): avatar emblem with accent colour, title, tagline, description, source badge,
    default harness/model chip, and **Launch**, **Edit / Customize**, **Copy `.md`**, **Export**
    actions.
  - **Blueprint Editor**: clean **Form** tab (identity, avatar icon/emoji/colour picker, harness &
    model defaults, tools/read-only, input parameter builder, starter prompt with `{{var}}` chips,
    output kind, instructions markdown box) + 2-way synced **Raw `.md`** tab.
- **Sidebar Agents shelf** (collapsible tray in the left sidebar):
  - Shows quick draggable avatar chips for your built-ins, library blueprints, and any Repo agents
    belonging to the focused pane's folder, so panes stay visible during drag-and-drop.

#### 3.2 Drag-and-drop onto any pane & Launch sheet
- Dragging a blueprint chip onto any pane activates a sleek accent-tinted drop overlay:
  `"Run <Blueprint Title> in <folder>"`.
- Dropping onto an existing session pane (or clicking **Run agent…** in the pane header) opens a
  compact **Launch Blueprint** sheet pre-filled with:
  - Target folder (the pane's folder)
  - `parent_session_id` (the source session, when dropped onto a live session)
  - Harness, Model, Effort, and Mode pre-populated from the blueprint's defaults (freely
    overridable before launch)
  - Any declared `inputs` rendered as friendly form fields
  - Placement toggle: **Open side-by-side** (default when `< 4` panes and dropped on an active
    session) or **Current pane** (default when dropped on a blank draft pane)
- Clicking **Launch** creates a **fresh session** (keeping reviewer/Promptify context unpolluted),
  mounts it in the chosen pane, and auto-sends the rendered `starter_prompt` if present.

#### 3.3 Extensible avatar renderer & sleek active-agent animation
- `bridge/gui/js/avatar.js` is the single rendering seam for `{kind, value, color}`:
  - `kind: "icon"` renders one of 12 crisp original inline SVGs.
  - `kind: "emoji"` renders the emoji glyph cleanly inside a styled badge.
  - `kind: "image"` renders an `<img>` (ready for future PNG/WebP/3D GIF assets without touching
    callers).
- **Active-agent animation** (pure CSS, driven by theme variables + blueprint accent colour,
  honouring `prefers-reduced-motion`):
  - While a blueprint session is `starting` or `working`:
    - The blueprint avatar in the pane header and sidebar displays a sleek rotating **orbital /
      radar ring** in the blueprint's accent colour.
    - A compact **Active Agent Banner** at the top of the chat stream shows the animated avatar,
      blueprint title + tagline, a subtle horizontal scan shimmer, and live current-tool telemetry
      (e.g., `Inspecting git diff…`, `Reading player.py…`).
  - When `turn_done` transitions the session to `idle`, the orbital ring settles cleanly into a
    calm completed badge while keeping the blueprint identity visible in the header and sidebar.

---

### 4. "Promptify" Flagship Workflow & Fresh-Session Handoff (Milestone 4)

#### 4.1 Tuned Promptify blueprint (`bridge/blueprints/promptify.md`)
Shaped directly from the operator's real brain dumps (large multi-part feature/tool ideas mixing
near-term tasks, moonshot roadmaps, cross-repo references, unverified technical assumptions, and
stakeholder meeting notes):
- **Read-only exploration first:** Before asking questions or writing a prompt, read relevant
  files in the target repo (and inspect referenced sibling paths if accessible) to replace guesses
  with verified file paths, existing patterns, and real constraints.
- **Structure the conversation:**
  1. Summarise verified repo facts vs assumptions that changed after reading the code.
  2. Separate **Next-session deliverable** (tight, executable scope) from **Future / Moonshot
     roadmap** (captured as context so architecture stays compatible without bloating the next
     session).
  3. Preserve **Hard constraints & stakeholder non-negotiables** verbatim.
  4. Ask focused, high-leverage clarifying questions (using `AskUserQuestion` / `ask_question`
     cards when choices are crisp; aim for 1–2 quick rounds).
- **Final output contract:** When the operator is aligned (or asks for the prompt), output one
  complete, self-contained fresh-session prompt wrapped in a fenced block tagged `bridge-prompt`:
  ````markdown
  ```bridge-prompt
  # Goal
  ...
  ```
  ````
  Including: Objective, Verified Repo Context (exact paths), Scope (In / Out / Future Direction),
  Hard Constraints, Concrete Requirements & Edge Cases, and Verification Steps.
- **Tools:** `Read, Grep, Glob, Bash, AskUserQuestion` (read-only by instruction; defaults to
  `mode: plan` on `agy`). No upfront `starter_prompt` — launching Promptify puts you straight in
  the chat composer so you can freely paste a huge brain dump, meeting notes, screenshots, or
  attached files.

#### 4.2 Ready-to-Launch Prompt card & Handoff modal
- **Prompt card (`markdown.js` + `chat.js`):**
  - Any ```` ```bridge-prompt ```` fenced block (or ```` ```prompt ```` inside a session whose
    blueprint has `output_kind: "prompt"`) renders as a highlighted **Ready-to-Launch Prompt**
    card with **Copy** and primary **Launch fresh session…** buttons.
- **Universal fallback:** Every assistant message also displays a subtle footer/hover action
  (`Copy` · `Hand off to fresh session…`) so any response from any session or blueprint can be
  handed off even if the model omits the special fence.
- **Handoff modal (`bridge/gui/js/handoff.js`):**
  - Editable prompt textarea pre-filled with the extracted prompt text.
  - Folder pre-filled from the source session (editable/browsable).
  - Harness, Model, Effort, Mode, and optional Blueprint selectors (default: plain coding session).
  - Placement: **Open side-by-side** (default when `< 4` panes) or **Replace this pane**.
  - Launch action: **Start & send now** (default) or **Start & pre-fill composer** (for attaching
    extra images/files before sending).
  - Sets `parent_session_id` to the Promptify session for traceability.

---

### 5. Operator Feedback & Stage 2 Polish (2026-12-11, post-Milestone 2)

Captured from daily use after Milestone 2; scheduled alongside Milestones 3–4 before final Stage 2 sign-off:

1. **Delete folders & sessions from the left sidebar:**
   - Backend `Manager.delete_session(session_id)` + WS op `delete_session`: stops the session if live, removes it from `Manager._sessions`, deletes `%LOCALAPPDATA%\Bridge\sessions\<id>\` (and `attachments\<id>\`), and **preserves** historical rows in `ledger.sqlite` so usage totals stay intact.
   - Sidebar session `⋮` menu (`sessions.js`) adds **Delete session** (with confirmation when live; clears any pane showing it).
   - Saved-folder and unpinned `"Other sessions"` folder headers offer **Remove folder** and **Delete folder & sessions** (unpins from `saved_folders` and deletes Bridge's session records for that folder with confirmation; never touches files in the user's repo).
2. **Close out a stopped/ended session when it is the only pane:**
   - Allow clearing a mounted session back to a blank draft pane even when `store.panes.length === 1` (`×` button in `header.js` clears to draft when 1 pane, closes pane when `> 1` panes; plus a **Close** button next to **Resume** in `panes.js`'s `.resume-bar`).
3. **Friendly model display names & optional aliases:**
   - Replace raw model IDs in the sidebar (`sessions.js`), bottom statusline (`composer.js`), and draft stage (`panes.js`) — e.g. `opus` -> `Opus 5.5`, `gemini-4-hydrogen` -> `Gemini 4 Hydrogen` (or short alias) — via a shared formatter resolving cached harness option labels plus an optional `model_aliases` map in `settings.json`.
4. **Compact grid layout for multiple-choice Question cards (`cards.js` + `style.css`):**
   - Use responsive 2-column CSS grids (for both option buttons within a question and multi-question blocks when a card has `>= 2` questions in a wide pane, collapsing cleanly to 1 column on narrow split panes) so answering 4 questions does not waste horizontal space or require excessive scrolling.
5. **Claude usage costs in the Bridge statusline:**
   - Clarify with the operator before implementing whether the statusline should (a) split Bridge's `ledger.sqlite` monthly spend into Claude reported vs `agy` estimated totals, and/or (b) read Claude Code's external local usage/transcripts so the Bridge statusline matches the operator's terminal Claude Code statusline monthly cost figure (without violating the rule against editing Claude settings files).

### 6. Seams Left Clean for Stages 3 & 4

- `Session.parent_session_id` and `Session.started_by_tool_id` are persisted in `session.json` and
  surfaced in `manager.summaries()`, ready for Stage 3's live worker/round-table tree view and
  Stage 4's cross-harness subagents.
- `blueprints.py` exposes clean Python loader/renderer APIs (`BlueprintStore.resolve(id_or_name, folder)`) so Stage 3/4 subagent or worker launchers can invoke blueprints programmatically.
- `avatar.js` cleanly separates avatar rendering by `kind`, so local custom images and animated
  3D GIFs plug into `kind: "image"` without changing the blueprint frontmatter format or UI cards.
- `ledger.sqlite` gains `idx_turns_session` and range/session query helpers ready for Stage 4's
  richer usage charts.
- **Future idea (Stage 3/4) — Plan / Spec / Roadmap-to-Session mapping:** Link sessions to a
  plan/spec/roadmap `.md` file or milestone/task label (e.g. `Stage 2 · Milestone 1`, `Stage 2 ·
  Milestone 2`) so related sessions under a folder can be distinguished, grouped, and linked back
  to the overall plan (with clickable plan chip / live `[x]` checkbox progress preview, carried
  automatically across Promptify handoffs). Shape to be refined with the operator in a dedicated
  Stage 3/4 design session.

## Risks & Mitigations

- **Frontmatter edge cases without PyYAML:** Real `.claude/agents/*.md` files from teammates may
  contain quoted colons, multiline folded descriptions, or CRLF line endings. Mitigation: write a
  strict, well-tested stdlib frontmatter parser with fixtures covering real `.claude/agents/*.md` files,
  nested `bridge:` blocks, multiline `|` / `>` scalars, lists of dicts, and graceful error
  reporting on invalid syntax.
- **`file://` opener security:** Model output could emit a `file:///` link to an executable or
  network share. Mitigation: reject UNC paths, verify `Path.is_file()`, never use `shell=True`,
  and refuse executable extensions under the `system` opener.
- **`agy` resume prompt duplication:** Proven in Spike 2 — sending `_meta.antigravity.systemPrompt`
  on `session/load` duplicates the prompt. Mitigation: unit-test `AgyAdapter.open()` explicitly
  for both `resume_id=None` (sends `_meta`) and `resume_id="..."` (omits `_meta`).
- **Draft-pane file attachments before session creation:** Dropped files in a draft pane have no
  `session_id` yet for `/upload?session=...`. Mitigation: hold dropped `File` objects in memory
  while in draft mode; on first send, create the session first, upload any pending dropped files
  to that new session, then call `send`.
