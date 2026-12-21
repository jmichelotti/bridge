# Bridge Stage 2 Implementation Plan

> **For agentic workers:** Read `AGENTS.md` and `docs/superpowers/specs/2026-12-11-bridge-stage2-design.md` first. Implement this plan task by task, in order. Steps use checkbox (`- [ ]`) syntax: tick each one in this file as it is finished and commit this plan file with each task. Stop at the end of each Milestone (1–4) with a short report for operator review before starting the next milestone.

**Goal:** Fix daily workspace ergonomics (copyable text, clickable `file://` links with per-extension openers, semantic markdown colour contrast, collapsible/reorderable saved folders with blank draft-chat panes and session rename, and a toggleable bottom statusline), then deliver plain-`.md` Agent Blueprints (compatible with `.claude/agents/*.md`, native system-prompt injection on both Claude and `agy`, Slack/email import/export, drag-onto-pane launch with active-agent animation) and the flagship **Promptify** workflow with one-click fresh-session handoff.

**Architecture:** Extends Stage 1's single-process asyncio service + pywebview no-build web UI with four pure/focused Python modules (`openers.py`, `gitinfo.py`, `blueprints.py`, extended `paths.py`/`ledger.py`/`session.py`) and modular vanilla JS (`settings.js`, `avatar.js`, `blueprints.js`, `handoff.js`, plus enhancements to `markdown.js`, `sessions.js`, `panes.js`, `header.js`, `composer.js`, `chat.js`). Zero new runtime dependencies.

**Tech Stack:** Python >=3.12,<3.14, uv, aiohttp, pywebview >=5.3, claude-agent-sdk >=0.2.193, sqlite3 (stdlib), pytest. Front end: plain HTML, CSS custom properties, ES modules, no build step.

**Spec:** `docs/superpowers/specs/2026-12-11-bridge-stage2-design.md`.

## Global Constraints

- Windows 11 only. Python >=3.12,<3.14. Runtime dependencies stay strictly `aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`.
- App data lives under `%LOCALAPPDATA%\Bridge` (`settings.json`, `rules.json`, `ledger.sqlite`, `blueprints\*.md`, `sessions\<id>\`, `attachments\<id>\`). Tests use a temp folder and never touch `%LOCALAPPDATA%\Bridge`.
- Never use `--dangerously-skip-permissions`, `toolPermission: always-proceed`, `bypassPermissions`, or Claude's `allowed_tools`. Never edit `~/.gemini/antigravity-cli/settings.json` or any Claude settings file.
- Never write into any user repo's `.claude/agents/` directory from Bridge.
- **agy spends a shared org credit.** Unit tests never call Claude or `agy`. Live checks in Task 11 are marked **Gate** and require operator yes with call count and token estimate (`gemini-4-hydrogen` at thinking level `low` for `agy`, `haiku` for Claude, scratch repo only).
- "Cost unknown" is stored and shown as unknown, never as `$0.00`.
- Default `bridge` theme and built-in SVG avatars are original work (no film/game names, logos, fonts, sounds, or artwork).
- Test first for backend modules: write failing tests, verify failure, implement, verify pass. Run targeted tests per task; run `uv run pytest -q` at the end of every milestone.
- Commit locally at the end of each task with an imperative title (no `feat:` prefix). Never push without operator yes.

## Review Focus

1. **`file://` opener safety:** UNC paths (`\\server\share\a.txt`), missing paths, directories, and executable extensions (`.exe`, `.bat`, `.ps1`, `.cmd`, `.lnk`) under `system` opener are refused; custom openers never invoke `shell=True`. Pinned in Task 1.
2. **`agy` resume system-prompt duplication:** `AgyAdapter.open()` sends `_meta.antigravity.systemPrompt.append` on `session/new` (`resume_id=None`) and **omits** it on `session/load` (`resume_id` set); non-ACP keys (`append_system_prompt`, `tools`) are never sent to `session/set_config_option`. Pinned in Task 6.
3. **Claude tool restriction safety:** Blueprint `tools` maps to `ClaudeAgentOptions.tools`, never `allowed_tools` (which would auto-approve). Pinned in Task 6.
4. **Frontmatter fidelity without PyYAML:** Real `.claude/agents/*.md` files (including repos with long descriptions and comma-separated `tools`) plus nested `bridge:` blocks, `inputs` lists, and multiline `starter_prompt` round-trip cleanly; malformed `.md` files yield a warning without breaking library listing. Pinned in Task 5.
5. **No hidden alerts or lost drafts:** Collapsing a sidebar folder never hides a `waiting` session (top **Needs you** strip + pulsing badge on the collapsed folder), and files/images attached in a blank draft pane upload cleanly on first send after session creation. Pinned in Task 4.

---

## File Map (new and updated)

```
bridge/
  paths.py               + save_settings, Stage 2 settings defaults (saved_folders, file_openers, show_statusline, monthly_spend_cap)
  openers.py             NEW: safe file:// URI parser + per-extension file opener launcher
  gitinfo.py             NEW: async git branch lookup with TTL cache
  blueprints.py          NEW: stdlib YAML-subset frontmatter parser/serializer, 3-tier BlueprintStore, input rendering
  blueprints/            NEW: bundled read-only built-in .md blueprints
    promptify.md
    code-reviewer.md
    test-reviewer.md
  ledger.py              + idx_turns_session, session_totals(), range_totals()
  session.py             + rename(), title_custom, parent_session_id/started_by_tool_id/blueprint persistence
  manager.py             + rename(), enriched summaries (effort, git_branch, session_dollars/unknown, blueprint, parent_session_id), launch_blueprint()
  server.py              + WS ops: get_settings, save_settings, open_file, rename, usage_summary, blueprints_list/get/save/delete/import, launch_blueprint
  app.py                 + text_select=True, _JsApi.open_file, save_markdown_file, pick_markdown_files
  adapters/
    claude.py            + tools option -> ClaudeAgentOptions.tools, mode normalisation
    agy.py               + _meta.antigravity.systemPrompt.append on session/new ONLY, ACP config key filter, mode normalisation
    fake.py              + record opened options (append_system_prompt, tools) for assertions
  gui/
    index.html           + Blueprints nav & view, Settings modal, Launch Blueprint / Handoff modals
    themes.css           + semantic markdown tokens across all 6 themes
    style.css            + markdown hierarchy, file chips, folder tree, draft panes, bottom statusline, blueprint cards/editor, drag overlay, active-agent orbital animation, prompt handoff card
    js/
      store.js           + settings, blueprints, usageSummary, draft pane state
      settings.js        NEW: Settings modal (file openers per extension, statusline toggle, monthly cap)
      avatar.js          NEW: extensible avatar renderer (icon / emoji / image seam) + 12 original SVGs
      blueprints.js      NEW: Blueprints library view, Visual + Raw .md editor, import/export, Launch Blueprint sheet
      handoff.js         NEW: Promptify / universal "Hand off to fresh session" modal
      markdown.js        + file:// links + bridge-prompt / prompt Ready-to-Launch cards
      sessions.js        + saved folders (collapsible, drag-reorder, +), pinned Needs-you strip, inline rename, draggable Agents shelf
      panes.js           + blank draft-chat pane host + blueprint drag-and-drop overlay
      header.js          + draft-pane controls, blueprint avatar & active orbital ring, "Run agent…" button
      composer.js        + draft-pane first-send creation & deferred upload, toggleable bottom statusline
      chat.js            + Active Agent banner, Ready-to-Launch prompt handoff callback, universal message handoff bar
      app.js             + wire settings, blueprints view, launch_blueprint, handoff, usage_summary
tests/
  test_openers.py        NEW
  test_gitinfo.py        NEW
  test_blueprints.py     NEW
  test_blueprint_delivery.py  NEW
  test_session_stage2.py NEW
  (updates to test_paths.py, test_ledger.py, test_server.py where appropriate)
```

---

## Shared Definitions (fixed contracts across tasks)

### Settings schema (`%LOCALAPPDATA%\Bridge\settings.json`)
```json
{
  "hidden_commands": {"claude": [], "agy": []},
  "default_harness": "claude",
  "saved_folders": [
    {"path": "E:\\dev\\bridge", "collapsed": false}
  ],
  "file_openers": {
    "default": "vscode",
    "by_extension": {
      ".txt": "notepad",
      ".py": "vscode",
      ".md": "vscode"
    }
  },
  "show_statusline": true,
  "monthly_spend_cap": null
}
```
- `save_settings(data_dir, patch)` merges a validated partial dict over current settings and writes atomically (`settings.json.tmp` -> replace).

### WebSocket ops (new / extended)
| op | request fields | reply `result` |
|---|---|---|
| `get_settings` | — | `{settings}` |
| `save_settings` | `{patch: dict}` | `{settings}` |
| `open_file` | `{uri: str}` | `{opener: str, path: str}` (or `Refused`) |
| `rename` | `{session: str, title: str}` | `{title: str}` |
| `usage_summary` | — | `{today: {dollars, unknown_turns, turns}, month: {dollars, unknown_turns, turns}, monthly_spend_cap}` |
| `blueprints_list` | `{folder?: str}` | `{blueprints: [BlueprintSummary...], warnings: [str...]}` |
| `blueprint_get` | `{blueprint_id: str, folder?: str}` | `{blueprint: BlueprintDict, raw_md: str}` |
| `blueprint_save` | `{blueprint?: dict, raw_md?: str, overwrite?: bool}` | `{blueprint: BlueprintDict, raw_md: str}` |
| `blueprint_delete` | `{name: str}` | `{deleted: true}` |
| `blueprint_import` | `{raw_md: str, filename?: str, overwrite?: bool}` | `{blueprint: BlueprintDict, raw_md: str}` |
| `launch_blueprint` | `{blueprint_id: str, folder: str, harness: str, options: dict, inputs?: dict, parent_session_id?: str, auto_send?: bool}` | `{session_id, incarnation, sent_starter: bool}` |
| `create` (extended) | `{folder, harness, options, title?, parent_session_id?, blueprint?}` | `{session_id, incarnation}` |

### Blueprint ID convention
- Built-in: `builtin:<name>`
- Global library: `library:<name>` (when overriding a built-in, `overrides_builtin: true`)
- Repo agent: `repo:<name>` (resolved against `folder`)

### Session summary additions (`manager.summaries()`)
Additive keys on each item:
- `effort: str`
- `git_branch: str | None`
- `session_dollars: float | None`
- `session_unknown_turns: int`
- `parent_session_id: str | None`
- `blueprint: dict | None` (`{id, name, title, source, avatar, output_kind}`)

---

## Milestone 1: Workspace Ergonomics, Sidebar Folders & Bottom Statusline

### Task 1: Text selection, per-extension `file://` openers & settings persistence

**Files:**
- Create: `bridge/openers.py`, `tests/test_openers.py`, `tests/test_paths.py`
- Modify: `bridge/paths.py`, `bridge/app.py`, `bridge/server.py`

**Interfaces — Produces:**
```python
# bridge/paths.py
def load_settings(data_dir: Path) -> dict[str, Any]
def save_settings(data_dir: Path, patch: dict[str, Any]) -> dict[str, Any]

# bridge/openers.py
@dataclass(frozen=True)
class FileTarget:
    path: Path
    line: int | None = None
    end_line: int | None = None

class OpenerError(Exception): ...

def parse_file_uri(uri: str) -> FileTarget
def resolve_opener(path: Path, config: dict[str, Any]) -> str | list[str]
def build_command(target: FileTarget, opener: str | list[str], which=shutil.which) -> tuple[str, list[str] | None]
def open_file_uri(uri: str, config: dict[str, Any], *, runner=None, startfile=None, which=shutil.which) -> dict[str, str]
```

- [x] **Step 1:** Write failing unit tests in `tests/test_paths.py` covering Stage 2 defaults (`saved_folders`, `file_openers`, `show_statusline`, `monthly_spend_cap`) and atomic `save_settings()` merging + validation.
- [x] **Step 2:** Write failing unit tests in `tests/test_openers.py` covering `file:///E:/dev/a.py#L12-L20`, URL-encoded spaces, case-insensitive extension lookup (`.TXT` -> `notepad`, `.py` -> `vscode`, fallback to `default`), custom command list substitution (`{path}`, `{line}`), and fail-closed refusals (non-`file:` scheme, UNC paths `file://server/share/a.txt`, missing files, directories, and executable extensions under `system`).
- [x] **Step 3:** Run `uv run pytest tests/test_paths.py tests/test_openers.py -q` and confirm failures.
- [x] **Step 4:** Implement `save_settings` and Stage 2 defaults in `bridge/paths.py`, and implement `bridge/openers.py` (strict `shell=False` process spawning, VS Code `-g path:line` support, Notepad, Explorer `/select,`, safe `system` startfile, custom arg-list templates).
- [x] **Step 5:** Update `bridge/app.py`: pass `text_select=True` to `webview.create_window(...)` and expose `_JsApi.open_file(uri)` delegating to `openers.open_file_uri` with current settings.
- [x] **Step 6:** Add `get_settings`, `save_settings`, and `open_file` WebSocket ops in `bridge/server.py` (with unit tests in `tests/test_server.py`).
- [x] **Step 7:** Run `uv run pytest tests/test_paths.py tests/test_openers.py tests/test_server.py -q` and confirm all pass.
- [x] **Step 8:** Commit: "Enable text selection, settings persistence and safe file link openers" (include this plan file).

---

### Task 2: Clickable `file://` links, semantic markdown contrast & Settings modal

**Files:**
- Create: `bridge/gui/js/settings.js`
- Modify: `bridge/gui/js/markdown.js`, `bridge/gui/themes.css`, `bridge/gui/style.css`, `bridge/gui/index.html`, `bridge/gui/js/store.js`, `bridge/gui/js/app.js`

- [x] **Step 1:** Update `bridge/gui/js/markdown.js` to recognise `[label](file:///...)` links (including `#L10` / `#L10-L20`), rendering `<a class="md-file-link">` with full path tooltip and click handler calling `window.pywebview.api.open_file(href)` or WS `open_file` (showing a toast on error).
- [x] **Step 2:** Add semantic markdown colour tokens (`--md-heading`, `--md-strong`, `--md-em`, `--md-code-text`, `--md-code-bg`, `--md-code-border`, `--md-link`, `--md-link-hover`, `--md-file-bg`, `--md-file-border`, `--md-quote-border`, `--md-quote-bg`, `--md-list-marker`) to all six themes in `bridge/gui/themes.css` (`bridge`, `dark`, `light`, `paper`, `hacker`, `colorblind`).
- [x] **Step 3:** Update `bridge/gui/style.css` so `.msg-assistant` and `.plan-preview` apply those tokens cleanly, style `.md-file-link` chips, and ensure chat/code/tool/diff text is freely selectable while chrome (buttons, splitters, gutters) stays `user-select: none`.
- [x] **Step 4:** Add `settings` state to `bridge/gui/js/store.js` (loaded via `get_settings` on boot) and build `bridge/gui/js/settings.js` + modal markup in `bridge/gui/index.html` (gear button in sidebar footer): default opener picker, per-extension rule table (add/edit/delete e.g. `.txt -> notepad`), bottom statusline toggle, and optional monthly spend cap input.
- [x] **Step 5:** Wire `initSettings` in `bridge/gui/js/app.js` and verify in browser (`uv run python -m bridge.server --fake --open` or unit/smoke checks).
- [x] **Step 6:** Commit: "Add clickable file links, semantic markdown colours and Settings modal" (include this plan file).

---

### Task 3: Session rename, git branch helper & per-session/monthly ledger totals

**Files:**
- Create: `bridge/gitinfo.py`, `tests/test_gitinfo.py`, `tests/test_session_stage2.py`
- Modify: `bridge/ledger.py`, `bridge/session.py`, `bridge/manager.py`, `bridge/server.py`, `tests/test_ledger.py`

**Interfaces — Produces:**
```python
# bridge/gitinfo.py
class GitBranchCache:
    async def get(self, folder: Path, *, force: bool = False) -> str | None
    def invalidate(self, folder: Path) -> None

# bridge/ledger.py
def Ledger.session_totals(self, session_id: str) -> dict[str, Any]   # {dollars: float|None, unknown_turns: int, turns: int}
def Ledger.range_totals(self, since_ts: float) -> dict[str, Any]     # {dollars: float|None, unknown_turns: int, turns: int}

# bridge/session.py
def Session.rename(self, title: str) -> str
```

- [x] **Step 1:** Write failing tests in `tests/test_gitinfo.py` (real temp git repo returns branch name, non-git temp dir returns `None`, cache hit & invalidation).
- [x] **Step 2:** Add failing tests in `tests/test_ledger.py` for `session_totals()` and `range_totals()` (including sessions with mixed known + unknown turns, all-unknown turns returning `dollars=None` and `unknown_turns>0`, and zero turns).
- [x] **Step 3:** Write failing tests in `tests/test_session_stage2.py` for `Session.rename()` persisting `title` + `title_custom=True` in `session.json`, logging a `title` event, ignoring subsequent harness `title` events once `title_custom=True`, and surviving `recover_after_restart()`.
- [x] **Step 4:** Run `uv run pytest tests/test_gitinfo.py tests/test_ledger.py tests/test_session_stage2.py -q` and confirm failures.
- [x] **Step 5:** Implement `bridge/gitinfo.py`, extend `bridge/ledger.py` (add `CREATE INDEX IF NOT EXISTS idx_turns_session ON turns (session_id)` + `session_totals()` + `range_totals()`), and update `bridge/session.py` + `bridge/manager.py` (`rename()`, enriched `summaries()` with `effort`, `git_branch`, `session_dollars`, `session_unknown_turns`, `parent_session_id`, `blueprint`, refreshing git branch asynchronously on create/resume/turn_done).
- [x] **Step 6:** Add WS ops `rename` and `usage_summary` in `bridge/server.py` and test them.
- [x] **Step 7:** Run `uv run pytest tests/test_gitinfo.py tests/test_ledger.py tests/test_session_stage2.py tests/test_server.py -q` and confirm all pass.
- [x] **Step 8:** Commit: "Add session renaming, git branch cache and session/monthly spend totals" (include this plan file).

---

### Task 4: Sidebar saved folders, inline rename, blank draft-chat panes & bottom statusline

**Files:**
- Modify: `bridge/gui/index.html`, `bridge/gui/style.css`, `bridge/gui/js/store.js`, `bridge/gui/js/sessions.js`, `bridge/gui/js/panes.js`, `bridge/gui/js/header.js`, `bridge/gui/js/composer.js`, `bridge/gui/js/usage.js`, `bridge/gui/js/app.js`

- [x] **Step 1:** Extend `bridge/gui/js/store.js`:
  - Each pane holds `{_uid, session: string|null, draft: {folder, harness, options, blueprintId} | null}`.
  - Store `settings`, `usageSummary` (today + month totals), and helpers `openDraftInFolder(folder)` (targets focused draft pane -> existing empty draft pane -> split if `< 4` -> focused pane) and `updatePaneDraft(paneIndex, partial)`.
- [x] **Step 2:** Rebuild sidebar session list in `bridge/gui/js/sessions.js`:
  - Pinned top **Needs you** strip whenever any session is `waiting`.
  - Ordered **Saved Folders** list from `store.settings.saved_folders` with collapse/expand chevron (persisted), collapsed state rollup (`!` pulse if waiting, working dot if working), **drag-and-drop folder reordering** (`application/x-bridge-folder`), `+` button per folder calling `openDraftInFolder(path)`, `⋮` folder menu, and `+ Add folder` button in the brand bar.
  - **"Other sessions"** group for sessions whose folder is not yet saved (with 1-click Pin folder).
  - **Inline session rename** via row `⋮` menu (`Rename`) or double-clicking the session title (`Enter` calls WS `rename`, `Esc` cancels).
- [x] **Step 3:** Implement **blank draft-chat panes** in `bridge/gui/js/panes.js`, `bridge/gui/js/header.js`, and `bridge/gui/js/composer.js`:
  - Empty panes render a live draft chat pane (clean header with folder label/Browse + live Harness, Model, Effort, Mode selects + Refresh probe; clean empty chat area; live focused composer).
  - Sending a message from a draft pane (including pasted images and attached/dropped files, with dropped `File` objects uploaded right after session creation) calls `create`, replaces the draft pane with the new session in place, subscribes, and dispatches `send`.
- [x] **Step 4:** Add the toggleable **bottom statusline** in `bridge/gui/js/composer.js` (and styling in `style.css`):
  - Controlled by `store.settings.show_statusline`, placed alongside `/ commands`, `Img`, `File`.
  - Displays `Folder | ⎇ branch | model | effort | ctx: pct% | session: $X | month: $Y` (with `/cap (pct%)` when `monthly_spend_cap` is set, colour-coded context/cap thresholds, and `+N?` badge for unknown-cost turns).
  - Works in both live panes and draft panes (showing selected folder, model, effort, and monthly spend in draft mode).
- [x] **Step 5:** Update `bridge/gui/js/app.js` and `bridge/gui/js/usage.js` to load `usage_summary` on boot and after every `usage` event / turn end.
- [x] **Step 6:** Run full test suite `uv run pytest -q` and inspect the UI with `uv run bridge --fake` (verifying text selection, `file://` link rendering, folder drag-reorder, collapse, `+` draft pane, session rename, and bottom statusline).
- [x] **Step 7:** Commit: "Add sidebar saved folders, blank draft panes, inline rename and bottom statusline" (include this plan file).

> **Milestone 1 Stop:** Report what was built, full `uv run pytest -q` results, and wait for operator review before starting Milestone 2.

---

## Milestone 2: Agent Blueprints Engine, Adapters & Library UI

### Task 5: Stdlib `.md` blueprint parser, serializer, three-tier store & built-in blueprints

**Files:**
- Create: `bridge/blueprints.py`, `bridge/blueprints/promptify.md`, `bridge/blueprints/code-reviewer.md`, `bridge/blueprints/test-reviewer.md`, `tests/test_blueprints.py`

**Interfaces — Produces:**
```python
# bridge/blueprints.py
@dataclass(frozen=True)
class BlueprintInput:
    name: str
    label: str
    type: str = "text"          # text | textarea | select
    required: bool = False
    default: str = ""
    placeholder: str = ""
    choices: tuple[str, ...] = ()

@dataclass(frozen=True)
class BlueprintAvatar:
    kind: str = "icon"          # icon | emoji | image
    value: str = "spark"
    color: str = "cyan"

@dataclass(frozen=True)
class Blueprint:
    id: str                     # builtin:<name> | library:<name> | repo:<name>
    name: str                   # slug
    source: str                 # builtin | library | repo
    path: Path | None
    description: str
    instructions: str           # markdown body
    tools: tuple[str, ...] = ()
    model: str = ""
    title: str = ""
    tagline: str = ""
    avatar: BlueprintAvatar = BlueprintAvatar()
    harness: str = ""
    effort: str = ""
    mode: str = ""
    read_only: bool = False
    output_kind: str = ""       # "" | "prompt" | "report"
    inputs: tuple[BlueprintInput, ...] = ()
    starter_prompt: str = ""
    overrides_builtin: bool = False

def parse_blueprint_md(text: str, *, source: str, path: Path | None = None) -> Blueprint
def serialize_blueprint_md(bp: Blueprint) -> str
def render_starter_prompt(bp: Blueprint, values: dict[str, str]) -> str

class BlueprintStore:
    def __init__(self, library_dir: Path, builtin_dir: Path | None = None) -> None
    def list_all(self, folder: Path | None = None) -> tuple[list[Blueprint], list[str]]
    def get(self, blueprint_id: str, folder: Path | None = None) -> tuple[Blueprint, str]
    def save(self, bp_or_raw: Blueprint | str, *, overwrite: bool = True) -> tuple[Blueprint, str]
    def delete(self, name: str) -> None
    def import_md(self, raw_md: str, *, filename: str | None = None, overwrite: bool = False) -> tuple[Blueprint, str]
```

- [x] **Step 1:** Write failing unit tests in `tests/test_blueprints.py` covering:
  - Parsing standard `.claude/agents/*.md` files (with `name`, long single-line `description`, comma-separated `tools: Read, Grep, Glob, Bash`, CRLF line endings, and markdown body).
  - Parsing and round-tripping full Bridge blueprints with nested `bridge:` metadata, `avatar` (shorthand and object forms, including `kind: "image"`), `inputs` list of dicts, and multiline `|` `starter_prompt`.
  - `render_starter_prompt()` substituting `{{var}}`, applying defaults, rejecting missing required inputs, and returning `""` when no `starter_prompt` exists.
  - `BlueprintStore` three-tier discovery (Built-in + Library override with `overrides_builtin=True` + Repo `<folder>/.claude/agents/*.md` read-only), slug validation (rejecting path traversal), malformed `.md` graceful warning, delete resetting an overridden built-in, and import conflict handling.
- [x] **Step 2:** Run `uv run pytest tests/test_blueprints.py -q` and confirm failures.
- [x] **Step 3:** Implement stdlib-only `bridge/blueprints.py`.
- [x] **Step 4:** Author the three bundled built-in blueprints under `bridge/blueprints/`:
  - `promptify.md` (tuned from the operator's real project brain dumps: read-only repo verification, next-session vs moonshot split, hard stakeholder constraints, 1–2 focused clarifying rounds, final ```` ```bridge-prompt ```` output contract).
  - `code-reviewer.md` (repo-neutral read-only second-pass code review: Duplication, Functional correctness, Readability, Architecture/Placement, Boundaries; `path:line` **fix** vs **decision** report).
  - `test-reviewer.md` (repo-neutral read-only test review: Obsolete, Outdated, Mis-reporting, Duplicate, Misplaced, Uncovered; runs related tests and flags skipped/tautological tests).
- [x] **Step 5:** Add a test verifying all bundled built-in blueprints parse cleanly and round-trip without loss.
- [x] **Step 6:** Run `uv run pytest tests/test_blueprints.py -q` and confirm all pass.
- [x] **Step 7:** Commit: "Add stdlib blueprint store and built-in Promptify and reviewer blueprints" (include this plan file).

---

### Task 6: Cross-harness blueprint delivery & session persistence

**Files:**
- Create: `tests/test_blueprint_delivery.py`
- Modify: `bridge/adapters/claude.py`, `bridge/adapters/agy.py`, `bridge/adapters/fake.py`, `bridge/session.py`, `bridge/manager.py`, `bridge/server.py`

- [x] **Step 1:** Write failing unit tests in `tests/test_blueprint_delivery.py` covering:
  - `ClaudeAdapter.open()` passes `system_prompt["append"]`, maps `options["tools"]` -> `ClaudeAgentOptions.tools` (and **never** sets `allowed_tools`), and normalises `accept-edits` -> `acceptEdits`.
  - `AgyAdapter.open()` sends `"_meta": {"antigravity": {"systemPrompt": {"append": ...}}}` in `session/new` when `resume_id is None`, **omits** `_meta` in `session/load` when `resume_id` is set, never forwards `append_system_prompt` or `tools` to `session/set_config_option`, and normalises `acceptEdits` -> `accept-edits` and `auto` -> `default`.
  - `Session` persists `parent_session_id`, `started_by_tool_id`, and `blueprint` summary in `session.json` and restores them across `recover_after_restart()`; `manager.summaries()` exposes `blueprint` and `parent_session_id` without leaking `append_system_prompt`.
  - `Manager.launch_blueprint()` resolves blueprint instructions/tools/defaults, respects operator overrides, links `parent_session_id`, and auto-sends rendered `starter_prompt` when non-empty and `auto_send=True`.
  - Server WS ops `blueprints_list`, `blueprint_get`, `blueprint_save`, `blueprint_delete`, `blueprint_import`, and `launch_blueprint`.
- [x] **Step 2:** Run `uv run pytest tests/test_blueprint_delivery.py -q` and confirm failures.
- [x] **Step 3:** Update `bridge/adapters/claude.py`, `bridge/adapters/agy.py`, and `bridge/adapters/fake.py`.
- [x] **Step 4:** Update `bridge/session.py`, `bridge/manager.py`, and `bridge/server.py` to wire `BlueprintStore` and the new WS ops.
- [x] **Step 5:** Run `uv run pytest tests/test_blueprint_delivery.py tests/test_claude_adapter.py tests/test_agy_adapter.py tests/test_server.py -q` and confirm all pass.
- [x] **Step 6:** Commit: "Wire cross-harness blueprint delivery and blueprint WebSocket ops" (include this plan file).

---

### Task 7: Avatar renderer, Blueprints Library view, Visual + Raw `.md` editor & Import/Export

**Files:**
- Create: `bridge/gui/js/avatar.js`, `bridge/gui/js/blueprints.js`
- Modify: `bridge/app.py`, `bridge/gui/index.html`, `bridge/gui/style.css`, `bridge/gui/js/store.js`, `bridge/gui/js/app.js`

- [x] **Step 1:** Add native pywebview JS APIs `save_markdown_file(default_name, content)` and `pick_markdown_files()` to `_JsApi` in `bridge/app.py` (with clean browser download / `<input type="file" accept=".md">` fallback in JS).
- [x] **Step 2:** Create `bridge/gui/js/avatar.js` with 12 original inline SVG icons (`spark`, `shield`, `flask`, `compass`, `radar`, `wrench`, `scroll`, `prism`, `beacon`, `orbit`, `terminal`, `checklist`), accent colour palette tokens, emoji rendering, and the `kind: "image"` rendering seam for future custom images / 3D GIFs.
- [x] **Step 3:** Build `bridge/gui/js/blueprints.js` + view container in `bridge/gui/index.html`:
  - **Blueprints** sidebar footer nav button (with count badge) switching `#main-area` cleanly between `workspace`, `blueprints`, and `usage`.
  - Search bar, source filter pills (`All`, `Built-in`, `Library`, `Repo`), active-folder context indicator for Repo agents, and welcoming card grid with avatar emblem, tagline, description, source/default pills, and **Launch**, **Edit / Customize**, **Copy `.md`**, **Export** buttons.
  - **Blueprint Editor modal** with synced **Visual** tab (identity, avatar icon/emoji/colour picker, harness/model/effort/mode defaults, read-only & tools, input parameter builder, starter prompt with `{{var}}` insert chips, output kind, instructions editor) and **Raw `.md`** tab, plus **Delete** / **Reset to built-in** / **Copy to my library** for repo agents.
  - **Import `.md`** flow: file picker, drag-and-drop `.md` onto Library view, and **Paste `.md`** tab (for Slack/email snippets) with slug-conflict choice (overwrite vs save as copy).
- [x] **Step 4:** Wire `blueprints` store state & `initBlueprints` in `bridge/gui/js/store.js` and `bridge/gui/js/app.js`.
- [x] **Step 5:** Run full test suite `uv run pytest -q` and inspect Library view, editing, and `.md` import/export via `uv run bridge --fake`.
- [x] **Step 6:** Commit: "Add Blueprints library view, visual/raw editor and markdown import/export" (include this plan file).

> **Milestone 2 Stop:** Report what was built, full `uv run pytest -q` results, and wait for operator review before starting Milestone 3.

---

## Milestone 3: Drag-onto-Pane Launch & Active Agent Animation

### Task 8: Sidebar Agents shelf, drag-onto-pane drop overlay & Launch Blueprint sheet

**Files:**
- Modify: `bridge/gui/js/sessions.js`, `bridge/gui/js/panes.js`, `bridge/gui/js/header.js`, `bridge/gui/js/blueprints.js`, `bridge/gui/js/app.js`, `bridge/gui/style.css`, `bridge/gui/index.html`

- [x] **Step 1:** Add a compact collapsible **Agents** shelf in the left sidebar (`sessions.js`) displaying draggable avatar chips (`application/x-bridge-blueprint`) for built-in, library, and focused-folder Repo agents (plus a quick `+` link to the full Library).
- [x] **Step 2:** Extend pane drag-and-drop in `bridge/gui/js/panes.js` to accept `application/x-bridge-blueprint` (distinct from session drag and OS file drag):
  - Display a sleek themed **Blueprint Drop Overlay** showing the blueprint's avatar, accent border glow, and `"Drop to run <Title> in <folder>"`.
  - Dropping opens the compact **Launch Blueprint** sheet bound to that pane's folder and `parent_session_id` (when dropped on a live session).
- [x] **Step 3:** Add a **Run agent…** button in the live pane header (`header.js`) opening a quick blueprint picker / Launch sheet for that pane's folder.
- [x] **Step 4:** Implement the **Launch Blueprint** sheet (`blueprints.js` + `index.html`): pre-filled folder, harness/model/effort/mode pickers (defaulting to blueprint values, freely overridable), dynamic form fields for declared `inputs`, placement selector (**Open side-by-side** vs **Current pane**), and **Launch** calling `launch_blueprint` and focusing the new pane.
- [x] **Step 5:** Verify drag-onto-pane launch with `uv run bridge --fake` (side-by-side split, draft-pane replacement, input rendering, and starter prompt dispatch).
- [x] **Step 6:** Commit: "Add sidebar Agents shelf, drag-onto-pane drop overlay and Launch Blueprint sheet" (include this plan file).

---

### Task 9: Active-agent orbital animation, Active Agent banner & draft-pane Blueprint picker

**Files:**
- Modify: `bridge/gui/js/avatar.js`, `bridge/gui/js/header.js`, `bridge/gui/js/chat.js`, `bridge/gui/js/sessions.js`, `bridge/gui/js/panes.js`, `bridge/gui/style.css`

- [x] **Step 1:** Add sleek pure-CSS active-agent animations in `bridge/gui/style.css` and `bridge/gui/js/avatar.js`:
  - Rotating orbital / radar ring in the blueprint's accent colour around the avatar when `state` is `starting` or `working`, settling smoothly when `idle` (respecting `prefers-reduced-motion` and all 6 themes including `colorblind`).
- [x] **Step 2:** Render the blueprint avatar badge (with active orbital state) in both the sidebar session row (`sessions.js`) and the pane header (`header.js`).
- [x] **Step 3:** Add a compact, sleek **Active Agent Banner** at the top of `chat.js` for blueprint sessions: displays the animated avatar, blueprint title + tagline, subtle horizontal scan shimmer while running, and live step telemetry (derived from the latest running `tool_started` event, e.g. `Running git diff…`, `Reading player.py…`), collapsing gracefully to a subtle header pill once idle.
- [x] **Step 4:** Add a **Blueprint** `<select>` (and quick-launch avatar chips in the blank chat area) inside draft panes (`panes.js` / `header.js`), so selecting a blueprint in a draft pane pre-applies its default harness/model/effort/mode and launches via `launch_blueprint` on first message.
- [x] **Step 5:** Run full test suite `uv run pytest -q` and visually verify animations across themes (including `bridge`, `light`, and `colorblind`) using `uv run bridge --fake`.
- [x] **Step 6:** Commit: "Add active-agent orbital animations, telemetry banner and draft-pane blueprint picker" (include this plan file).

> **Milestone 3 Stop:** Report what was built, full `uv run pytest -q` results, and wait for operator review before starting Milestone 4.

---

## Milestone 4: Promptify Flagship Workflow, Fresh-Session Handoff & Live Verification

### Task 10: Ready-to-Launch Prompt card, universal handoff & Handoff modal

**Files:**
- Create: `bridge/gui/js/handoff.js`
- Modify: `bridge/gui/js/markdown.js`, `bridge/gui/js/chat.js`, `bridge/gui/js/composer.js`, `bridge/gui/js/app.js`, `bridge/gui/index.html`, `bridge/gui/style.css`

- [x] **Step 1:** Extend `renderMarkdown(source, opts)` in `bridge/gui/js/markdown.js` to recognise ```` ```bridge-prompt ```` fenced blocks (and ```` ```prompt ```` when `opts.promptOutput === true`): render them as a styled **Ready-to-Launch Prompt** card with badge, readable prompt body, **Copy**, and primary **Launch fresh session…** button invoking `opts.onHandoff(promptText)`.
- [x] **Step 2:** Add a subtle footer/hover action bar (`Copy` · `Hand off to fresh session…`) to every assistant message in `bridge/gui/js/chat.js` as a universal fallback across all sessions and blueprints.
- [x] **Step 3:** Implement `bridge/gui/js/handoff.js` + modal markup in `bridge/gui/index.html`:
  - Editable prompt textarea pre-filled with the extracted text.
  - Pre-filled folder (editable / Browse) and `parent_session_id` linked to the source session.
  - Harness, Model, Effort, Mode, and optional Blueprint selectors (default: plain session).
  - Placement toggle (**Open side-by-side** default when `< 4` panes, or **Replace this pane**).
  - Launch buttons: **Start & send now** (creates session and sends immediately) and **Start & open in composer** (creates session and pre-fills the composer textarea so images/files can be attached before sending).
- [x] **Step 4:** Add `setText(text)` method on `composer.js`'s controller so **Start & open in composer** cleanly populates and focuses the new pane's composer.
- [x] **Step 5:** Wire `initHandoff` in `bridge/gui/js/app.js` and verify the full Promptify -> Ready-to-Launch card -> Handoff modal -> side-by-side fresh session flow using `uv run bridge --fake`.
- [x] **Step 6:** Commit: "Add Ready-to-Launch Prompt cards and fresh-session handoff modal" (include this plan file).

---

### Task 10b: Workspace polish from daily-use feedback (sidebar delete, single-pane close, model aliases, compact question cards & Claude statusline spend)

**Files:**
- Modify: `bridge/manager.py`, `bridge/server.py`, `bridge/paths.py`, `bridge/ledger.py`, `bridge/gui/js/store.js`, `bridge/gui/js/sessions.js`, `bridge/gui/js/header.js`, `bridge/gui/js/panes.js`, `bridge/gui/js/cards.js`, `bridge/gui/js/composer.js`, `bridge/gui/js/app.js`, `bridge/gui/style.css`, `tests/test_session_stage2.py`, `tests/test_server.py`, `tests/test_gui_layout.py`

- [x] **Step 1 (Delete sessions & folders from sidebar):** Add `Manager.delete_session(session_id)` + WS op `delete_session` (stops live session if needed, removes `%LOCALAPPDATA%\Bridge\sessions\<id>\` and `attachments\<id>\`, keeps `ledger.sqlite` rows intact; unit-tested in `tests/test_session_stage2.py` and `tests/test_server.py`). Add **Delete session** to session `⋮` menu and folder cleanup options on both saved folders and unpinned `"Other sessions"` folders in `sessions.js` (never touching files in the target repo).
- [x] **Step 2 (Close stopped session in single pane):** Allow `×` in `header.js` when `store.panes.length === 1` and a session is mounted (clears pane to blank draft & unsubscribes), and add a **Close** button beside **Resume** in `panes.js`'s `.resume-bar`.
- [x] **Step 3 (Friendly model names & aliases):** Add shared `formatModelLabel(harness, modelId)` using cached harness choice labels plus optional `model_aliases` in `settings.json` (e.g. `opus` → `Opus 5.5`, `gemini-4-hydrogen` / `gemini-4-neon` clean names) and apply in `sessions.js`, `composer.js`, and `panes.js`.
- [x] **Step 4 (Compact multiple-choice Question cards):** Convert `.question-options` and multi-question `.req-card.kind-question` bodies in `cards.js` / `style.css` to responsive 2-column CSS grids (collapsing to 1 column on narrow split panes) so 4-question cards fit with minimal scrolling.
- [x] **Step 5 (Claude usage costs in statusline):** Confirm with operator whether statusline Claude cost should read Claude Code's external local usage/transcripts in addition to Bridge's `ledger.sqlite` and/or show Claude vs `agy` spend separately, then implement & pin with unit tests (preserving "unknown cost != $0.00").
- [x] **Step 6:** Run targeted tests (`tests/test_session_stage2.py`, `tests/test_server.py`, `tests/test_gui_layout.py`) and commit: "Add sidebar delete, single-pane close, model labels, compact questions and statusline spend" (include this plan file).

> **Deferred to Stage 3/4 planning:** Plan / spec / roadmap-to-session mapping (linking sessions like "Stage 2 Milestone 1/2" to plan `.md` files with progress badges/grouping) is recorded under Section 6 of `docs/superpowers/specs/2026-12-11-bridge-stage2-design.md`.

---

### Task 11: Full verification, gated live check & docs update

**Files:**
- Modify: `README.md`, `AGENTS.md`, `docs/superpowers/specs/2026-12-11-bridge-stage2-design.md`

- [x] **Step 1:** Run the full unit test suite (`uv run pytest -q`) and confirm every test passes with zero warnings or skipped tests.
- [x] **Step 2: Gate (operator yes required).** Live end-to-end verification in a temporary scratch git repo through the real Bridge WebView2 desktop window:
  - **Estimated spend:** 1–2 Claude `haiku` calls (low cost) + 1–2 `agy` `gemini-4-hydrogen` (`low`) calls (~11–22k tokens per call, ~22–44k tokens max).
  - Verify:
    1. Drag-select & copy output text; click a `file://` link and confirm opener respects extension preference; toggle bottom statusline and verify git branch + session/month spend; create/reorder/collapse saved folders, rename a session, and start a chat via folder `+` blank draft pane.
    2. Drag **Code Reviewer** onto a live session pane -> launches fresh side-by-side session with active orbital animation and delivers native system prompt on both Claude (`haiku`) and `agy` (`gemini-4-hydrogen-low`), including `agy` resume with zero duplicate prompt injection.
    3. Run **Promptify** on a short test brain dump -> verify **Ready-to-Launch Prompt** card -> click **Launch fresh session…** -> verify side-by-side handoff session opens cleanly with `parent_session_id` recorded.
  - Record exact observed versions and results in `docs/superpowers/specs/2026-12-11-bridge-stage2-design.md`.
- [x] **Step 3:** Update `README.md` (document saved folders, blank draft panes, `file://` opener settings, bottom statusline, Agent Blueprints library/import/export, and Promptify handoff) and `AGENTS.md` (reference completed Stage 2 spec & plan).
- [x] **Step 4:** Run `uv run pytest -q` one final time.
- [x] **Step 5:** Commit: "Document Stage 2 workspace upgrades, blueprints and Promptify" (include this plan file).

> **Milestone 4 Stop (Stage 2 Complete):** Deliver final report with what was built, full test results, live check observations, and ready seams for Stage 3.
