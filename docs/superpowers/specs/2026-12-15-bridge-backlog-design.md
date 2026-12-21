# Bridge: Per-Project Backlog & Tasklist (`ON-014`)

Date: 2026-12-15. Status: approved by the operator 2026-12-15 (addresses [`ON-014`](../../notes/operator-notes.md#on-014--per-project-backlog-and-tasklist)).

## Intent

The operator currently tracks per-project tasks, multi-day brain dumps, and quick notes in plain Notepad files grouped by repo (`sample_repo`, `demoapp`, `bridge`). Moving that workflow directly into Bridge eliminates copy-pasting between Notepad and coding sessions:

1. Write tasks, massive multi-hour/multi-day brain dumps, and basic notes grouped by the same project folders already pinned in Bridge's sidebar (plus a **General / Unassigned** bucket).
2. Refine brain dumps smoothly into concrete work: convert in place to a task, extract/split parts into linked child tasks, or hand the whole brain dump straight into Bridge's built-in **Promptify** blueprint.
3. Drag any task straight onto a saved folder in the always-visible left sidebar (or click **Run…**) to open a fast, pre-filled Launch sheet where pressing `Enter` immediately starts a Claude Code or `agy` session working on it—automatically linking the session back to the task.
4. Keep v1 focused and fast while backing it with a clean SQLite schema that leaves zero-migration seams for future **Kanban board**, **Timeline**, and **Jira** integrations.

## Goals (v1)

1. **Per-project grouping linked to folders:**
   - Automatically groups items by Bridge's existing `saved_folders` (in the same drag-reordered sidebar order), any other folder that already has backlog items, and a **General (Unassigned)** section.
   - Adding/linking a folder from the Backlog view pins it to `saved_folders` so the Backlog and sidebar stay unified with one source of truth.
2. **Three item types (`task`, `brain_dump`, `note`) with long-form ergonomics:**
   - Instant inline quick-add per project section for one-line tasks, brain dumps, or notes.
   - Full-height, debounced-autosaving Markdown editor on the right (with immediate flush on blur/switch/unload) built for multi-day brain dumps, plus an **Edit / Preview** toggle using Bridge's semantic Markdown renderer (with clickable `file://` chips).
3. **Brain dump → Task conversion workflows:**
   - **In-place convert:** switch any item between `Note`, `Brain dump`, and `Task` in one click.
   - **Extract / Split to linked child task(s):** extract highlighted editor text into a new child `task`, or split `- ` bullet lines into multiple child tasks in one action—all linked back to the source brain dump via `parent_id`, with live progress (`2/4 done`) on the brain dump.
   - **1-click "Send to Promptify…":** launches Bridge's built-in `Promptify` blueprint in the item's folder pre-populated with the brain dump, linking the resulting session (`role: "promptify"`).
4. **Drag-onto-sidebar-folder & fast Launch sheet:**
   - Dragging a backlog item onto any project folder in the always-visible left sidebar highlights that folder (`Drop to run in <folder>…`) and opens a compact, pre-filled **Launch Backlog Item** sheet.
   - Pre-fills target folder, editable prompt (`Title + Body`), harness, model, effort, mode, optional blueprint, and pane placement—press `Enter` (or `Ctrl+Enter` in the prompt box) to start working immediately, or choose **Start & open in composer** to attach files/images first.
   - Automatically links the created Bridge session to the backlog item, remembers the chosen launch defaults on the item, optionally moves/links the item to the dropped folder, and transitions `backlog`/`ready` tasks to `in_progress`.
   - Live linked-session chips on each item show the session's live state (`Working`, `Needs you`, `Done`, `Stopped`) and jump straight into that chat pane on click.
5. **SQLite storage + Markdown portability:**
   - Stored in `%LOCALAPPDATA%\Bridge\backlog.sqlite` (Python stdlib `sqlite3`, zero new runtime dependencies).
   - **Copy `.md`**, **Export `.md`** (single item or whole project via native Save dialog / browser download), and **Open `.md` snapshot** (writes a read-only export under `%LOCALAPPDATA%\Bridge\backlog_exports\` and opens it with Bridge's per-extension `file_openers`).

## Non-goals (v1)

- Kanban board UI view (schema & reorder API seams ready; UI view is future).
- Timeline / Gantt / calendar UI view (`start_at` / `due_at` columns ready; UI view is future).
- Live Jira / GitHub / Linear sync (`external_*` columns and index ready; integration module is future).
- Two-way sync with externally edited `.md` files (exports are explicit snapshots).
- Writing backlog files inside user repositories (all data stays in `%LOCALAPPDATA%\Bridge`).
- Compact sidebar Backlog shelf / drag-onto-live-chat-pane (MIME payload `application/x-bridge-backlog-item` keeps this seam open for later).

## Anti-goals & Standing Rules (carried from Stages 1–2)

- Zero new runtime dependencies (`aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193` only; `sqlite3` is Python stdlib).
- Tests use an isolated temporary `BRIDGE_DATA_DIR` and never touch `%LOCALAPPDATA%\Bridge`.
- Unit tests never call live Claude Code or `agy` (use `FakeAdapter`).
- Never write into user repos or edit harness settings files.
- Never use forbidden permission flags (`--dangerously-skip-permissions`, `always-proceed`, `bypassPermissions`, Claude's `allowed_tools`).
- All colours and icons come from theme CSS variables across all six themes (`bridge`, `dark`, `light`, `paper`, `hacker`, `colorblind`), original work only.

---

## Design

### 1. Data Model & Storage (`bridge/backlog.py`)

Stored in `%LOCALAPPDATA%\Bridge\backlog.sqlite`, managed by `BacklogStore(path: Path)`. Each connection enables `PRAGMA foreign_keys = ON` and uses `PRAGMA journal_mode = WAL` + `PRAGMA user_version = 1` on initialization so future schema migrations are explicit and safe.

#### Table: `items`

```sql
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    folder TEXT,                        -- original display path (NULL = General / Unassigned)
    folder_key TEXT NOT NULL DEFAULT '',-- normalized lowercase Windows key for grouping/queries
    kind TEXT NOT NULL,                 -- 'task' | 'brain_dump' | 'note'
    status TEXT NOT NULL,               -- 'backlog' | 'ready' | 'in_progress' | 'done' | 'archived'
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    position REAL NOT NULL,             -- float sort key within folder_key
    priority TEXT,                      -- NULL | 'low' | 'medium' | 'high' | 'urgent'
    parent_id TEXT REFERENCES items(id) ON DELETE SET NULL,

    -- Sticky per-item launch defaults (all nullable)
    default_harness TEXT,
    default_model TEXT,
    default_effort TEXT,
    default_mode TEXT,
    default_blueprint_id TEXT,

    -- Future Timeline seams (nullable)
    start_at REAL,
    due_at REAL,

    -- Future External Tracker / Jira seams (nullable)
    external_source TEXT,               -- e.g. 'jira'
    external_key TEXT,                  -- e.g. 'PROJ-1234'
    external_url TEXT,
    external_meta_json TEXT,            -- JSON string for sync metadata

    -- Timestamps (Unix seconds)
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    completed_at REAL
);

CREATE INDEX IF NOT EXISTS idx_items_folder_pos ON items (folder_key, position, created_at);
CREATE INDEX IF NOT EXISTS idx_items_parent ON items (parent_id);
CREATE INDEX IF NOT EXISTS idx_items_external ON items (external_source, external_key);
```

#### Table: `item_sessions`

```sql
CREATE TABLE IF NOT EXISTS item_sessions (
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'work',  -- 'work' | 'promptify' | 'review'
    created_at REAL NOT NULL,
    PRIMARY KEY (item_id, session_id)
);

CREATE INDEX IF NOT EXISTS idx_item_sessions_session ON item_sessions (session_id);
```

#### Normalization & Validation Rules

- **Folder normalization:** Matches `paths.py` / `store.js` Windows semantics (`os.path.normcase(os.path.normpath(cleaned))` with trailing slashes trimmed except drive roots like `E:\`), stored in `folder_key` while keeping the operator's cleaned path string in `folder`. Blank / `None` maps to `folder = None, folder_key = ""`.
- **Enum validation (fail closed with `BacklogError` → WS `Refused`):**
  - `kind`: `{"task", "brain_dump", "note"}` (default `"task"`).
  - `status`: `{"backlog", "ready", "in_progress", "done", "archived"}` (default `"backlog"`).
  - `priority`: `{None, "low", "medium", "high", "urgent"}`.
  - `role`: `{"work", "promptify", "review"}`.
- **Parent integrity:** `parent_id` cannot reference the item itself (and rejects cycles); deleting a parent sets children's `parent_id = NULL` (`ON DELETE SET NULL`) so extracted tasks are never lost if a brain dump is deleted.
- **`completed_at` maintenance:** Automatically set to `now` when `status` transitions to `"done"`, and cleared to `None` if moved back to an active status.
- **Float `position` ordering:**
  - New items append at `max(position) + 1000.0` within their `folder_key` (or `1000.0` if first).
  - Reordering between neighbours sets `position = (prev_pos + next_pos) / 2.0`; before first sets `first_pos - 1000.0`; after last sets `last_pos + 1000.0`. If the gap falls below `1e-6`, `BacklogStore` re-spaces the group cleanly at `1000.0, 2000.0, ...` in the same transaction.
- **Session enrichment:** When `server.py` returns item payloads (`backlog_list`, `backlog_get`, etc.), each `sessions` entry from `item_sessions` is enriched with live `Manager` summary fields if the session still exists (`exists: True`, `title`, `state`, `harness`, `model`, `unseen_done`), or `{session_id, role, created_at, exists: False}` if the session was later deleted.

---

### 2. WebSocket API (`bridge/server.py`)

Follows Bridge's existing request/reply WebSocket protocol. Mutations return the updated item(s) directly and broadcast a lightweight `{"type": "backlog_changed"}` frame to all connected sockets so multiple windows/tabs stay in sync.

| `op` | Request fields | Reply `result` |
|---|---|---|
| `backlog_list` | `{folder?, kind?, status?, include_archived?}` | `{items: [ItemDict...], counts: {open_tasks: int, total: int}}` |
| `backlog_get` | `{item_id: str}` | `{item: ItemDict, children: [ItemSummary...], parent: ItemSummary \| null}` |
| `backlog_create` | `{title: str, body?, kind?, status?, folder?, parent_id?, priority?, default_harness?, default_model?, default_effort?, default_mode?, default_blueprint_id?}` | `{item: ItemDict}` |
| `backlog_update` | `{item_id: str, patch: dict}` | `{item: ItemDict}` |
| `backlog_delete` | `{item_id: str}` | `{deleted: true}` |
| `backlog_reorder` | `{item_id: str, folder?, status?, before_id?, after_id?}` | `{item: ItemDict}` |
| `backlog_extract_tasks` | `{parent_id: str, tasks: [{title: str, body?: str}, ...]}` | `{items: [ItemDict...], parent: ItemDict}` |
| `backlog_link_session` | `{item_id: str, session_id: str, role?: str, mark_in_progress?: bool, folder?: str, defaults?: dict}` | `{item: ItemDict}` |
| `backlog_export_md` | `{item_id: str}` **or** `{folder: str \| null}` | `{filename: str, markdown: str}` |
| `backlog_open_md` | `{item_id: str}` | `{opener: str, path: str}` |

#### Markdown Export & Open Snapshot Details

- **Single-item Markdown format (`backlog_export_md` with `id`):**
  Clean UTF-8 Markdown with concise frontmatter/header metadata (title, type, status, folder, created/updated dates, plus extracted child checklist if any) followed by the full `body`.
- **Project Markdown format (`backlog_export_md` with `folder`):**
  Matches the operator's familiar Notepad section layout (Tasks, Brain Dumps, Notes grouped cleanly under the project heading).
- **`backlog_open_md`:** Writes `<data_root>/backlog_exports/<id>-<safe-slug>.md` (path-confined inside `backlog_exports/`, atomic write) and opens it via `open_file_uri(dest.as_uri(), settings["file_openers"])` so `.md` respects the operator's VS Code / Notepad opener preference. Never writes into any user repository.

---

### 3. UI & Workflows (`bridge/gui/js/backlog.js` + `sessions.js` + `handoff.js`)

#### 3.1 Navigation & Layout
- **Sidebar footer (`index.html`):** Add a **Backlog** nav button above **Blueprints** and **Usage** showing a live count badge of active tasks (`status in {"backlog", "ready", "in_progress"}` and `kind == "task"`). Clicking toggles `#backlog-view` in `#main-area` while keeping `#sidebar` (and all saved project folders!) visible on the left.
- **Keyboard shortcut:** `Ctrl+Shift+B` toggles the Backlog view cleanly without colliding with `Ctrl+B` (sidebar collapse), `Ctrl+J` (next alert), `Ctrl+Shift+M` (focus-zoom), or `Ctrl+1–4` (panes).
- **Master-detail split inside `#backlog-view`:**
  - **Left column (Project Sections & Items, resizable splitter):**
    - Top bar: live text search (matches title + body), type filter pills (`All`, `Tasks`, `Brain dumps`, `Notes`), status filter (`Active`, `Done`, `Archived`, `All`), `+ New` button, and `+ Link folder` button (pins to `saved_folders`).
    - Collapsible **Project Sections** mirroring Notepad:
      1. Every folder in `saved_folders` (in sidebar order, even if it has 0 items yet so you can immediately add a DemoApp Task or Bridge Brain Dump).
      2. Any unpinned folder that currently has items (with a subtle `Pin` button).
      3. **General (Unassigned)** for items without a folder.
    - Each project section has an inline **quick-add bar** (`+ Add to <folder>…`, Enter creates immediately, compact type selector `Task` / `Dump` / `Note` defaulting to `Task`).
    - Each **item row** (`draggable="true"`, MIME `application/x-bridge-backlog-item`) displays:
      - Drag handle, kind pill (`Task` / `Dump` / `Note`), completion checkbox (for `task`s), title, status chip (`Ready` / `In progress` / `Done`), child-task progress chip on brain dumps (`2/4 tasks`), live linked-session status dot/chip (clickable to jump to the session), and hover actions (`▶ Run…`, `Promptify…` on brain dumps, `⋮` menu).
    - **Intra-backlog drag-and-drop:** drag rows to reorder within a section (`drop-before` / `drop-after`) or drop onto another project section to move/assign the item to that folder.
  - **Right column (Full-Height Autosaving Markdown Editor):**
    - Empty state when nothing is selected (quick buttons to create a Task, Brain Dump, or Note).
    - **Editor header:** borderless-until-focus Title input, Type segmented switch (`Task` · `Brain dump` · `Note`), Status `<select>`, Project Folder `<select>` (saved folders + General + Browse…), Priority `<select>` (optional), and live save-status label (`Saved` / `Saving…` / `Unsaved`).
    - **Editor action toolbar:**
      - Primary **`▶ Run in session…`** button.
      - On `brain_dump` (and `note`): **`Convert to Task`**, **`Extract to Task…`** (uses selected editor text if non-empty, otherwise opens a lightweight inline extractor supporting either a single task or splitting `- ` bullet lines into multiple linked child tasks), and **`✨ Send to Promptify…`**.
      - **`Edit` / `Preview`** toggle (Preview renders Markdown with Bridge's `renderMarkdown`, including clickable `file://` chips).
      - **`Copy .md`**, **`Export .md`**, **`Open snapshot`**, and **`Delete`** (with confirmation if body is non-empty or has children).
    - **Autosave guarantees:** 500 ms debounced `backlog_update` while typing, plus immediate flush before switching items, switching views, launching a session, or `beforeunload`. Never drops multi-hour brain dumps.
    - **Sticky Launch Defaults bar (compact collapsible strip):** optional pre-selected Harness / Model / Effort / Mode / Blueprint for this item.
    - **Context strips (shown only when populated):**
      - **Parent chip:** `Extracted from: <Brain Dump Title>` (click jumps to parent).
      - **Extracted Tasks panel** (on brain dumps with children): interactive checklist of child tasks with completion toggles, jump-to-task, and 1-click `▶ Run…`.
      - **Linked Sessions panel:** live chips for every Bridge session launched from this item (`claude · Opus 5.5 · Working`, `Promptify · Done`), clicking opens/focuses that session in `#workspace-view`.

#### 3.2 Drag-onto-Sidebar-Folder & Launch Sheet
- **Sidebar drop targets (`sessions.js`):**
  - Both saved folder sections (`.folder-group`) and unpinned folder groups accept `application/x-bridge-backlog-item` drops (strictly distinguished from `application/x-bridge-folder` reordering so existing folder drag-reorder is unaffected).
  - Hovering a dragged backlog item over a sidebar folder displays a clear themed drop highlight (`Drop to run in <folder>…`, or `Drop to assign to <folder>` if holding `Shift`).
  - Dropping opens the **Launch Backlog Item** sheet (or, if `Shift` is held, assigns/moves the item to that folder with a confirmation toast and zero modal).
- **Compact Launch Backlog Item sheet (reusing `handoff.js`):**
  - Extends `handoff.js` cleanly with optional `backlogItem` context (reusing its harness/model/effort/mode dynamic pickers, on-demand harness probing, blueprint selector, and pane placement toggle rather than duplicating them):
    - **Title:** `Run task in <folder>` (or `Promptify brain dump in <folder>` when launched via Promptify).
    - **Target Folder:** pre-filled from dropped folder (or item's folder); if it differs from the item's current folder, shows a checked-by-default `"Link / move item to this folder"` checkbox.
    - **Editable Prompt:** pre-filled cleanly from item title + body (if body is empty, uses title; if body already starts with `# <title>`, uses body directly; otherwise `# <title>\n\n<body>`).
    - **Harness / Blueprint / Model / Effort / Mode:** pre-populated from item's `default_*` → last-used backlog launch choices (persisted in `localStorage`) → Bridge's default harness/options. When invoked via **Send to Promptify…**, pre-selects `builtin:promptify`.
    - **Fast keyboard launch:** when the sheet opens with a valid folder and prompt, focus lands on **Start & send now** so pressing `Enter` immediately launches the session (and `Ctrl+Enter` works from inside the prompt textarea too). **Start & open in composer** remains one click away for attaching images/files first.
  - **On submit:**
    1. Creates the session (via `handoffToFreshSession`, automatically switching `#main-area` to `#workspace-view` and mounting the new pane).
    2. Calls `backlog_link_session` to record `(item_id, session_id, role)`, persist chosen launch defaults onto the item, update `folder` if requested, and automatically transition a `task` from `backlog`/`ready` → `in_progress`.

---

## Seams Left Clean for Future Stages

1. **Kanban Board View:** `items.status` already uses the five canonical board columns (`backlog`, `ready`, `in_progress`, `done`, `archived`) and `backlog_reorder` already supports cross-status moves with float `position`. Adding a `List | Board` switcher in `#backlog-view` later requires zero backend/schema changes.
2. **Timeline / Roadmap View:** `start_at` and `due_at` timestamps are first-class validated columns in `items` ready for date pickers and a horizontal timeline renderer.
3. **Jira (and GitHub / Linear) Integrations:** `external_source`, `external_key`, `external_url`, and `external_meta_json` plus `idx_items_external` allow a future integration adapter to pull/link/sync Jira tickets without migrating existing tasks.
4. **In-Pane Task Header Chip & Plan Linking:** `item_sessions` indexes `session_id` so live chat panes can later show a clickable chip linking back to the backlog task or plan milestone.
5. **Sidebar Backlog Shelf / Drag-onto-Chat-Pane:** `application/x-bridge-backlog-item` is already a standalone drag payload reusable by pane drop targets later.

## Risks & Mitigations

- **Losing long brain dumps on rapid switching or crash:** Debounced autosave (500 ms) + synchronous flush on item switch, view toggle, blur, and `beforeunload` + SQLite WAL mode protect multi-day writing.
- **Flexbox height collapse in WebView2:** All new scrollable flex-column containers (`#backlog-view > *`, `.backlog-list-scroll > *`, `.backlog-editor-scroll > *`, `.backlog-project-items > *`) will set `flex-shrink: 0` and be pinned by `tests/test_gui_layout.py`.
- **Drag-and-drop conflict in left sidebar:** Saved folders already drag-reorder using `application/x-bridge-folder`. Checking `dataTransfer.types` explicitly (`application/x-bridge-backlog-item` vs `application/x-bridge-folder`) keeps both interactions crisp and mutually exclusive.
- **Exported `.md` path safety:** `backlog_open_md` strictly confines filenames to `<data_root>/backlog_exports/` with sanitized slugs and opens through the existing fail-closed `open_file_uri` helper.
