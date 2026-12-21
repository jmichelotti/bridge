# Bridge Backlog & Tasklist Implementation Plan (`ON-014`)

> **For agentic workers:** Read `AGENTS.md`, `docs/notes/operator-notes.md`, and `docs/superpowers/specs/2026-12-15-bridge-backlog-design.md` first. Implement this plan task by task, in order. Steps use checkbox (`- [ ]`) syntax: tick each one in this file as it is finished and commit this plan file with each task. Stop at the end of each Milestone (1–3) with a short report for operator review before starting the next milestone.

**Goal:** Deliver Bridge's per-project Backlog & Tasklist (`ON-014`) backed by `%LOCALAPPDATA%\Bridge\backlog.sqlite` (with future-ready Kanban, Timeline, and Jira seams), featuring project sections synced with `saved_folders`, three item types (`task`, `brain_dump`, `note`), a full-height autosaving Markdown editor, brain-dump-to-task conversion/extraction/Promptify handoff, Markdown export/snapshot open, drag-onto-sidebar-folder launching via a fast Launch sheet, and live linked-session badges.

**Architecture:** Adds a pure Python SQLite store (`bridge/backlog.py`) wired into `bridge/server.py`'s WebSocket router with live `Manager` session enrichment and `backlog_changed` broadcasts, paired with a modular vanilla JS `#backlog-view` (`bridge/gui/js/backlog.js`), sidebar folder drop targets (`sessions.js`), and Launch sheet reuse (`handoff.js`). Zero new runtime dependencies.

**Tech Stack:** Python >=3.12,<3.14, uv, aiohttp, pywebview >=5.3, claude-agent-sdk >=0.2.193, sqlite3 (stdlib), pytest. Front end: plain HTML, CSS custom properties, ES modules, no build step.

**Spec:** `docs/superpowers/specs/2026-12-15-bridge-backlog-design.md` (approved 2026-12-15).

## Global Constraints

- Windows 11 only. Python >=3.12,<3.14. Runtime dependencies stay strictly `aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`.
- App data lives under `%LOCALAPPDATA%\Bridge` (`backlog.sqlite`, `backlog_exports\`). Tests use a temp folder and never touch `%LOCALAPPDATA%\Bridge`.
- Never write into any user repository or edit harness settings files.
- Never use `--dangerously-skip-permissions`, `toolPermission: always-proceed`, `bypassPermissions`, or Claude's `allowed_tools`.
- Unit tests never call live Claude Code or `agy` (use `FakeAdapter`).
- All colours and icons come from theme variables across all 6 themes (`bridge`, `dark`, `light`, `paper`, `hacker`, `colorblind`), original work only.
- Test first: write failing tests, observe failure, implement, observe pass. Run targeted tests per task; run `uv run pytest -q` once per milestone.
- Commit locally at the end of each task with an imperative title (no `feat:` prefix) referencing `ON-014` and committing this plan file with ticked checkboxes. Never push without operator yes.

## File Map (new and updated)

```
bridge/
  backlog.py             NEW: SQLite BacklogStore (schema v1, CRUD, reorder, extract, link_session, Markdown export & snapshot)
  server.py              + BacklogStore wiring, 10 backlog_* WS ops, live Manager session enrichment, backlog_changed broadcast
  gui/
    index.html           + Backlog sidebar nav button + #backlog-view section
    themes.css           + Backlog kind/status/drop accent tokens across all 6 themes
    style.css            + #backlog-view master-detail split, project sections, autosaving editor, extract bar, sidebar folder drop highlight, flex-shrink: 0 safeguards
    js/
      ws.js              + onBacklogChanged callback for {"type": "backlog_changed"}
      store.js           + backlogItems, backlogCounts, selectedBacklogId, setBacklog(), last launch defaults helper
      backlog.js         NEW: Backlog master-detail view, project grouping, quick-add, autosaving MD editor, Edit/Preview, Convert/Extract/Promptify, Copy/Export/Open .md, intra-list drag/reorder, linked sessions
      sessions.js        + Sidebar .folder-group drop target for application/x-bridge-backlog-item (isolated from folder reorder)
      handoff.js         + Backlog Launch sheet mode (folder link checkbox, sticky defaults, Promptify preset, Enter fast-launch)
      app.js             + Boot/wire Backlog view, Ctrl+Shift+B shortcut, launchFromBacklog, live backlog refresh on backlog_changed
tests/
  test_backlog.py        NEW: comprehensive unit tests for BacklogStore
  test_server.py         + WS tests for all backlog_* ops, live session enrichment, backlog_changed broadcast, and end-to-end launch+link flow
  test_gui_layout.py     + CSS flex-shrink/theme checks + Node.js tests for backlog.js, sessions.js folder drop isolation, and handoff.js backlog launch mode
```

---

## Shared Contracts (fixed across tasks)

### `ItemDict` shape (returned by `BacklogStore` and enriched by `server.py`)
```json
{
  "id": "a1b2c3d4e5f6",
  "folder": "E:\\dev\\demoapp",
  "folder_key": "e:\\dev\\demoapp",
  "kind": "task",
  "status": "backlog",
  "title": "Fix DVR seek bar",
  "body": "Detailed markdown...",
  "position": 1000.0,
  "priority": null,
  "parent_id": null,
  "parent_title": null,
  "children_count": 0,
  "children_done_count": 0,
  "default_harness": null,
  "default_model": null,
  "default_effort": null,
  "default_mode": null,
  "default_blueprint_id": null,
  "start_at": null,
  "due_at": null,
  "external_source": null,
  "external_key": null,
  "external_url": null,
  "external_meta": null,
  "created_at": 1765800000.0,
  "updated_at": 1765800000.0,
  "completed_at": null,
  "sessions": [
    {
      "session_id": "s1",
      "role": "work",
      "created_at": 1765800100.0,
      "exists": true,
      "title": "Fix DVR seek bar",
      "state": "working",
      "harness": "claude",
      "model": "claude-opus-5-5",
      "unseen_done": false
    }
  ]
}
```
- `BacklogStore` populates `sessions` with `{session_id, role, created_at}` and `server.py` enriches each entry with live `Manager` fields (`exists`, `title`, `state`, `harness`, `model`, `unseen_done`).
- Valid enums:
  - `kind`: `"task" | "brain_dump" | "note"`
  - `status`: `"backlog" | "ready" | "in_progress" | "done" | "archived"`
  - `priority`: `None | "low" | "medium" | "high" | "urgent"`
  - `role`: `"work" | "promptify" | "review"`

### WebSocket ops
| `op` | Request fields | Reply `result` |
|---|---|---|
| `backlog_list` | `{folder?, kind?, status?, include_archived?}` | `{items: [ItemDict...], counts: {open_tasks, total}}` |
| `backlog_get` | `{item_id}` | `{item: ItemDict, children: [ItemSummary...], parent: ItemSummary \| null}` |
| `backlog_create` | `{title, body?, kind?, status?, folder?, parent_id?, priority?, default_harness?, default_model?, default_effort?, default_mode?, default_blueprint_id?, start_at?, due_at?, external_source?, external_key?, external_url?, external_meta?}` | `{item: ItemDict}` |
| `backlog_update` | `{item_id, patch: dict}` | `{item: ItemDict}` |
| `backlog_delete` | `{item_id}` | `{deleted: true}` |
| `backlog_reorder` | `{item_id, folder?, status?, before_id?, after_id?}` | `{item: ItemDict}` |
| `backlog_extract_tasks` | `{parent_id, tasks: [{title, body?}, ...]}` | `{items: [ItemDict...], parent: ItemDict}` |
| `backlog_link_session` | `{item_id, session_id, role?, mark_in_progress?, folder?, defaults?}` | `{item: ItemDict}` |
| `backlog_export_md` | `{item_id}` **or** `{folder}` | `{filename: str, markdown: str}` |
| `backlog_open_md` | `{item_id}` | `{opener: str, path: str}` |

---

## Milestone 1 — Backend `BacklogStore` & WebSocket API

### Task 1: SQLite `BacklogStore` (`bridge/backlog.py` + `tests/test_backlog.py`)

- [x] Write failing unit tests in `tests/test_backlog.py` covering:
  - Schema v1 initialization (`PRAGMA user_version == 1`, WAL mode, foreign keys, indexes, idempotent reopen).
  - CRUD lifecycle (`create`, `get`, `list_items`, `update`, `delete`), folder path normalization (`E:\dev\bridge` vs `e:/dev/bridge/`), General/unassigned (`folder=None`) filtering, archived exclusion/inclusion, and `counts()`.
  - Validation failures raising `BacklogError` (invalid `kind`, `status`, `priority`, `role`, blank title, self-parent, cycle in `parent_id`, non-finite timestamps, missing IDs).
  - `completed_at` auto-set on transition to `done` and cleared on reopen; `ON DELETE SET NULL` preserving extracted child tasks when parent brain dump is deleted; `ON DELETE CASCADE` cleaning `item_sessions`.
  - Float `reorder()` within a project, cross-project move, cross-status move (Kanban seam), and automatic re-spacing when float gaps shrink below `1e-6`.
  - `extract_tasks()` creating linked child tasks inheriting parent folder inside one transaction and updating `children_count` / `children_done_count`.
  - `link_session()` storing/updating `(item_id, session_id, role)`, auto-promoting `task` (`backlog`/`ready` → `in_progress`) when `mark_in_progress=True` without overwriting `done`/`archived` or non-task items, updating optional `folder` and `defaults`.
  - `export_item_markdown()`, `export_folder_markdown()`, and path-confined `write_markdown_snapshot()` (sanitizing unsafe titles, never escaping `backlog_exports/`).
- [x] Run `uv run pytest tests/test_backlog.py -q` and confirm tests fail (module missing).
- [x] Implement `bridge/backlog.py` (`BacklogError`, `normalize_folder`, `BacklogStore`).
- [x] Run `uv run pytest tests/test_backlog.py -q` and confirm all tests pass.
- [x] Tick Task 1 checkboxes and commit locally (`Add SQLite BacklogStore for per-project backlog (ON-014)`).

### Task 2: WebSocket Backlog API & Live Session Enrichment (`bridge/server.py` + `tests/test_server.py`)

- [x] Write failing WebSocket tests in `tests/test_server.py` covering:
  - All 10 `backlog_*` ops (`backlog_create`, `backlog_list`, `backlog_get`, `backlog_update`, `backlog_delete`, `backlog_reorder`, `backlog_extract_tasks`, `backlog_link_session`, `backlog_export_md` for item and folder, `backlog_open_md` with mocked `open_file_uri`).
  - `BacklogError` surfaced cleanly as WS refusal (`ok: False`).
  - Live `Manager` session enrichment (`exists: True`, `state`, `title`, `harness`, `model`) and graceful fallback (`exists: False`) after `delete_session`.
  - Second connected WebSocket client receiving `{"type": "backlog_changed"}` broadcast on backlog mutations.
- [x] Run `uv run pytest tests/test_server.py -k backlog -q` and confirm tests fail.
- [x] Wire `BacklogStore` into `bridge/server.py` (`build_app` optional `backlog` arg defaulting to `BacklogStore(data_root / "backlog.sqlite")`), add the 10 ops, live enrichment helper, and `backlog_changed` broadcast.
- [x] Run `uv run pytest tests/test_server.py -q` and confirm all pass.
- [x] Run full suite `uv run pytest -q` (Milestone 1 gate).
- [x] Tick Task 2 checkboxes and commit locally (`Add backlog WebSocket API and session enrichment (ON-014)`).
- [x] **Stop and report Milestone 1 results to the operator for review.**

---

## Milestone 2 — Backlog View UI & Full-Height Autosaving Markdown Editor

### Task 3: Store, WebSocket Wiring & Sidebar Navigation (`ws.js`, `store.js`, `index.html`, `app.js`)

- [x] Add `onBacklogChanged` callback in `bridge/gui/js/ws.js` for `{"type": "backlog_changed"}`.
- [x] Extend `bridge/gui/js/store.js` with `backlogItems`, `backlogCounts`, `selectedBacklogId`, `setBacklog`, `selectBacklogItem`, `getBacklogLastLaunch`, `saveBacklogLastLaunch`.
- [x] Add `#btn-nav-backlog` + `#sidebar-backlog-meta` and `#backlog-view` in `bridge/gui/index.html`.
- [x] Wire Backlog view toggle, initial `backlog_list` load, live `backlog_changed` refresh, and `Ctrl+Shift+B` shortcut in `bridge/gui/js/app.js`.
- [x] Run targeted tests and commit locally (`Wire Backlog navigation, store state, and WS sync (ON-014)`).

### Task 4: Backlog Master-Detail View & Autosaving Markdown Editor (`backlog.js`, `themes.css`, `style.css`, `tests/test_gui_layout.py`)

- [x] Write failing tests in `tests/test_gui_layout.py` for:
  - All 6 themes defining backlog kind tokens (`--backlog-task`, `--backlog-dump`, `--backlog-note` + soft variants).
  - Flex-collapse `flex-shrink: 0` rules for `#backlog-view > *`, `.backlog-list-scroll > *`, `.backlog-project-items > *`, `.backlog-editor-scroll > *`.
  - Node.js unit tests for `backlog.js` pure helpers (`groupItemsByProject`, `buildPromptFromItem`, `parseBulletLinesForExtract`, `filterBacklogItems`) and autosave flush / extract / convert behaviour.
- [x] Implement `bridge/gui/js/backlog.js`, theme tokens in `bridge/gui/themes.css`, and styles in `bridge/gui/style.css`:
  - Master-detail split with draggable resizer.
  - Project sections synced with `saved_folders` + unpinned folders with items + General (Unassigned), collapse persistence, inline quick-add (`Task` / `Dump` / `Note`), `+ Link folder`, search + type/status filters.
  - Full-height Markdown editor with 500 ms debounced autosave + immediate flush on item/view switch, blur, and `beforeunload`; Edit/Preview toggle via `renderMarkdown`; Type switch & Convert to Task; Extract selection / Split bullets into linked child tasks; Parent link chip + Extracted Tasks checklist; sticky Launch Defaults strip; Copy `.md`, Export `.md`, Open `.md` snapshot.
- [x] Run `uv run pytest tests/test_gui_layout.py -q` and confirm all pass.
- [x] Run full suite `uv run pytest -q` (Milestone 2 gate).
- [x] Tick Task 4 checkboxes and commit locally (`Build Backlog master-detail view and autosaving Markdown editor (ON-014)`).
- [x] **Stop and report Milestone 2 results to the operator for review.**

---

## Milestone 3 — Drag-to-Sidebar-Folder Launch, Promptify Flow & Live Session Linking

### Task 5: Drag-and-Drop Reorder, Project Move & Sidebar Folder Drop Targets (`backlog.js`, `sessions.js`, `style.css`, `tests/test_gui_layout.py`)

- [x] Write failing Node.js tests in `tests/test_gui_layout.py` verifying:
  - Sidebar `.folder-group` accepts `application/x-bridge-backlog-item` without interfering with `application/x-bridge-folder` reordering.
  - Normal drop triggers `actions.openBacklogLaunch(itemId, { folder })`; `Shift+drop` triggers `actions.assignBacklogItemFolder(itemId, folder)` without opening the launch sheet.
- [x] Implement intra-list drag-reorder & cross-project section drop in `bridge/gui/js/backlog.js`.
- [x] Implement `.folder-group` drop target + themed drop highlight (`Drop to run in <folder>…` / `Shift: assign only`) in `bridge/gui/js/sessions.js` and `bridge/gui/style.css`.
- [x] Run `uv run pytest tests/test_gui_layout.py -q` and confirm pass.
- [x] Tick Task 5 checkboxes and commit locally (`Add backlog drag-reorder and sidebar folder drop targets (ON-014)`).

### Task 6: Launch Backlog Item Sheet, Promptify 1-Click Flow & Live Session Linking (`handoff.js`, `backlog.js`, `app.js`, tests)

- [x] Write failing tests in `tests/test_gui_layout.py` and `tests/test_server.py` covering:
  - `handoff.js` backlog launch mode: pre-filled folder, prompt from item title+body, sticky item defaults → last launch → harness default precedence, Promptify preset selecting `builtin:promptify`, `"Link / move item to this folder"` checkbox when folder differs, `Enter` fast-launch on Start button.
  - End-to-end FakeAdapter flow: launching a backlog task creates a session, sends prompt, calls `backlog_link_session`, transitions task `backlog` → `in_progress`, and surfaces live session state in `backlog_list`.
- [x] Extend `bridge/gui/js/handoff.js` for `backlogItem` launch mode.
- [x] Wire `openBacklogLaunch`, `assignBacklogItemFolder`, `launchFromBacklog` (auto-switching to `#workspace-view` + linking session + updating defaults/folder/status), and clickable live linked-session chips in `bridge/gui/js/app.js` and `bridge/gui/js/backlog.js`.
- [x] Run `uv run pytest tests/test_server.py tests/test_gui_layout.py -q` and confirm pass.
- [x] Run full suite `uv run pytest -q` (Milestone 3 gate).
- [x] Mark `ON-014` `done` in `docs/notes/operator-notes.md` (preserving verbatim text) with commit SHAs.
- [x] Tick Task 6 checkboxes and commit locally (`Wire backlog launch sheet, Promptify handoff, and session linking (ON-014)`).
- [x] **Stop and report Milestone 3 results to the operator.**
