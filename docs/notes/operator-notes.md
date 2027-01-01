# Bridge — Operator Notes & Requests

Canonical, harness- and model-agnostic ledger of every note, bug report, UX friction point,
feature request, preference, and question raised by the operator during day-to-day use of Bridge.

See also: [`original-brain-dump-and-roadmap.md`](original-brain-dump-and-roadmap.md) (the
operator's verbatim Stage 1–4+ vision and long-term roadmap).

## Standing rules for all coding agents (Claude Code, `agy`, etc.)

1. **Read before planning or starting work:** Read this file in full so no open operator note is
   missed across sessions, harnesses, or models.
2. **Append immediately and verbatim:** Whenever the operator shares a note, bug, idea,
   preference, or request in chat, append a new entry with the next monotonic `ON-###` ID, date,
   status `open`, and the operator's **exact verbatim text** under `Operator (verbatim)`.
3. **Never delete, overwrite, or condense operator text:** Only the operator may approve deleting,
   removing, or archiving information that came directly from them. Do **not** delete entries when
   marking them `done`, `parked`, or folding them into a spec/plan.
4. **Keep agent text separate:** Put clarifications, code pointers, hypotheses, linked specs/plans,
   or resolution commit SHAs strictly under `Agent notes`, never mixed into the verbatim quote.
5. **Save attachments in the repo:** If an entry references operator screenshots or log snippets,
   save them under `docs/notes/attachments/` (e.g. `ON-006-claude-error-1.png`) and link them here
   so they are never lost in one harness's chat history.
6. **Status values:** `open` · `planned` · `in-progress` · `done` · `parked`.

---

## Quick Index

| ID | Captured | Status | Topic |
| --- | --- | --- | --- |
| [ON-001](#on-001--collapsible-and-resizable-left-sidebar) | 2026-12-14 | `done` | Collapsible and resizable left sidebar |
| [ON-002](#on-002--better-layout-for-3-sessions) | 2026-12-14 | `done` | Better sizing/layout/format for 3+ sessions |
| [ON-003](#on-003--claude-session-showed-done-while-still-workingwaiting) | 2026-12-14 | `done` | Claude session showed "DONE" while still working/waiting |
| [ON-004](#on-004--stop-session-action-inside-the-pane) | 2026-12-14 | `done` | Stop a session from inside a pane (not just sidebar) |
| [ON-005](#on-005--send-now-on-queued-message-should-interrupt-and-send) | 2026-12-14 | `done` | "Send now" on queued message disabled while working |
| [ON-006](#on-006--fix-unrecognized-claude-messages-from-screenshots) | 2026-12-14 | `done` | Fix "unrecognized claude" messages from screenshots |
| [ON-007](#on-007--keyboard-shortcuts-for-permission-approvals) | 2026-12-14 | `done` | Keyboard shortcuts to approve permissions |
| [ON-008](#on-008--ready-to-launch-prompt-card-for-markdown-prompts-in-any-session) | 2026-12-14 | `done` | Ready-to-Launch Prompt card for markdown prompts in any session |
| [ON-009](#on-009--up-arrow-in-composer-recalls-previous-messages) | 2026-12-14 | `done` | Up arrow in composer recalls previous messages |
| [ON-010](#on-010--in-pane-progress-and-activity-indication-for-long-running-work) | 2026-12-14 | `done` | In-pane progress/activity indication for long-running work |
| [ON-011](#on-011--windows-taskbar-pinned-icon-grouping-aumid) | 2026-12-14 | `done` | Launch over pinned Windows taskbar icon instead of opening a duplicate icon |
| [ON-012](#on-012--unrecognised-claude-system-message-subtype-vcs_state_changed) | 2026-12-14 | `done` | Handle Claude system message subtype `vcs_state_changed` |
| [ON-013](#on-013--claude-cost-displayed-weirdly-on-bottom-statusline) | 2026-12-14 | `done` | Fix huge/scientific-notation Claude cost on bottom statusline |
| [ON-014](#on-014--per-project-backlog-and-tasklist) | 2026-12-15 | `done` | Per-project backlog/tasklist (tasks, brain dumps, notes, drag-to-launch) |
| [ON-015](#on-015--bridge-desktop-app-crashed-during-multi-session-work) | 2026-12-15 | `open` | Investigate full Bridge app crash while running multi-session work |
| [ON-016](#on-016--add-claude-session-titles-to-left-sidebar) | 2026-12-16 | `done` | Automatic Claude session titles in the left sidebar |
| [ON-017](#on-017--fix-claude-artifacts-in-bridge) | 2026-12-16 | `in-progress` | Artifact publish tool missing from Claude sessions |
| [ON-018](#on-018--parity-with-terminal-and-desktop-claude-code-sessions) | 2026-12-16 | `parked` | Bring Bridge Claude sessions to parity with terminal / desktop app |
| [ON-019](#on-019--change-sorting-order-in-left-sidebar) | 2026-12-16 | `done` | Sort left sidebar sessions by last-active timeline order |
| [ON-020](#on-020--show-last-active-date-and-time-on-left-sidebar-rows) | 2026-12-16 | `done` | Show last-active date and time indicator on left sidebar session rows |
| [ON-021](#on-021--unrecognised-claude-system-message-subtypes-session_metadata-and-code_change_published) | 2026-12-16 | `done` | Handle Claude system message subtypes `session_metadata` and `code_change_published` |
| [ON-022](#on-022--leave-active-sessions-exposed-when-a-folder-is-collapsed) | 2026-12-17 | `done` | Leave active sessions exposed when a sidebar folder is collapsed |
| [ON-023](#on-023--collapse-folders-by-default-when-first-opening-bridge) | 2026-12-17 | `done` | Collapse folders by default when first opening Bridge |
| [ON-024](#on-024--add-opencode-as-a-harness-without-affecting-the-work-setup) | 2026-12-20 | `done` | Add opencode as a harness on the personal machine without affecting the work setup |
| [ON-025](#on-025--let-agents-launch-and-drive-the-real-bridge-app-in-a-sandbox-for-testing) | 2026-12-21 | `done` | Let agents launch and drive the real Bridge app in a sandbox for testing |
| [ON-026](#on-026--new-claude-models-missing-from-the-model-dropdown) | 2026-12-21 | `done` | New Claude models missing from the model dropdown |
| [ON-027](#on-027--left-sidebar-spinner-races-while-a-session-is-working) | 2026-12-22 | `done` | Left sidebar spinner races while a session is working |
| [ON-028](#on-028--unrecognised-claude-session_title_changed-and-commands_changed-and-webfetch-refused) | 2026-12-22 | `done` | Handle Claude `session_title_changed` / `commands_changed` frames; WebFetch refused |
| [ON-029](#on-029--left-sidebar-spinner-frozen-after-the-on-027-fix) | 2026-12-22 | `done` | Left sidebar spinner frozen after the ON-027 fix |
| [ON-030](#on-030--all-working-spinners-turn-at-the-calm-pace) | 2026-12-22 | `done` | All working spinners turn at the calm pace |
| [ON-031](#on-031--hide-agy-in-the-statusline-when-agy-is-not-installed) | 2026-12-22 | `done` | Hide agy in the statusline when agy is not installed |
| [ON-032](#on-032--track-round-table-claude--codex-usage-and-add-codex-to-the-statusline) | 2026-12-22 | `done` | Track round table (Claude + Codex) usage, and add Codex to the statusline |
| [ON-033](#on-033--label-the-weekly-codex-limit-7d-instead-of-wk) | 2026-12-22 | `done` | Label the weekly Codex limit `7d` instead of `wk` |
| [ON-034](#on-034--show-claudes-5h-and-7d-usage-limits-in-the-statusline) | 2026-12-22 | `done` | Show Claude's 5h and 7d usage limits in the statusline |
| [ON-035](#on-035--bridge-uses-too-much-cpu-and-ram) | 2026-12-22 | `done` | Bridge uses too much CPU and RAM |
| [ON-036](#on-036--add-codex-to-bridge-as-a-harness) | 2026-12-22 | `done` | Add Codex to Bridge as a harness, at parity with Claude Code and opencode |
| [ON-037](#on-037--add-mistral-vibe-to-bridge-as-a-harness) | 2026-12-23 | `done` | Add Mistral Vibe to Bridge as a harness, at parity with the others |
| [ON-038](#on-038--add-local-llm-models-to-bridge-as-a-harness) | 2026-12-23 | `open` | Add local LLM models to Bridge as a harness, at parity with the others |
| [ON-039](#on-039--any-model-can-call-any-other-as-a-helper-with-a-live-view-of-it) | 2026-12-23 | `open` | Any model can call any other as a helper, with a live view of it (2D, and a 3D bridge) |
| [ON-040](#on-040--the-bridge-window-was-dead-after-remote-desktop) | 2026-12-23 | `done` | The Bridge window was dead after Remote Desktop |
| [ON-041](#on-041--a-fresh-engine-for-the-window-when-remote-desktop-reconnects) | 2026-12-24 | `open` | A fresh engine for the window when Remote Desktop reconnects |
| [ON-042](#on-042--opencode-in-the-statusline-shows-no-real-use) | 2026-12-24 | `done` | opencode in the statusline shows no real use |
| [ON-043](#on-043--bridge-takes-more-than-5-seconds-to-start) | 2026-12-25 | `done` | Bridge takes more than 5 seconds to start |
| [ON-044](#on-044--add-linux-support-for-bridge) | 2026-12-25 | `open` | Add Linux support for Bridge, with usage kept in step between two machines |
| [ON-045](#on-045--the-window-is-broken-after-connecting-from-the-phone) | 2026-12-25 | `open` | The window is broken after connecting from the phone |
| [ON-046](#on-046--a-chat-on-windows-gets-bridges-own-python) | 2026-12-26 | `done` | A chat on Windows gets Bridge's own Python |
| [ON-047](#on-047--tasks-from-vikunja-and-other-sources-in-the-backlog) | 2026-12-26 | `open` | Tasks from Vikunja, and later from other sources, in the backlog |
| [ON-048](#on-048--leave-projects-out-of-the-backlog-and-put-its-sections-in-an-order-of-ones-own) | 2026-12-26 | `done` | Leave projects such as Archive out of the Backlog, and put its sections in an order of one's own |
| [ON-049](#on-049--instructions-against-bloated-ai-code-worth-having-and-where) | 2026-12-27 | `done` | Instructions against bloated AI code (Ponytail, pstack, a strict review): worth having, and where |
| [ON-050](#on-050--a-used-up-claude-limit-shows-as-three-errors) | 2026-12-28 | `done` | A used-up Claude plan limit shows as three red errors with raw data |
| [ON-051](#on-051--read-and-use-bridges-chats-from-a-phone) | 2026-12-30 | `in-progress` | Read and use Bridge's chats from a phone, and keep them running without a window |
| [ON-058](#on-058--many-permission-prompts-in-a-codex-chat-several-about-vikunja) | 2026-12-31 | `open` | Many permission prompts in a Codex chat, several about Vikunja |

---

## Entries

### ON-001 — Collapsible and resizable left sidebar
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > need to make left sidebar fully collapsible and draggable to resize
- **Agent notes:**
  - Persist collapsed state and width across restarts (e.g. in `localStorage` or `settings.json`, matching pane split persistence).
  - Implemented in commit `7bc7ef6` (`bridge/gui/index.html`, `bridge/gui/style.css`, `bridge/gui/js/store.js`, `bridge/gui/js/app.js`): added `#sidebar-splitter` (190–480 px, double-click resets to 256 px, keyboard ArrowLeft/ArrowRight/Home support), full collapse button + `Ctrl+B` toggle, alert-aware left-edge reopen tab (`#btn-sidebar-expand` pulsing `!` whenever any session needs you), and pre-paint `localStorage` persistence (`bridge.sidebar`). Verified by `tests/test_gui_layout.py::test_on001_sidebar_collapse_resize_and_persistence` and full suite (`uv run pytest -q`: `262 passed`).

### ON-002 — Better layout for 3+ sessions
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > need to add better sizing/layout/format for 3+ sessions, 2 is good side by side but need to rethink 3+
- **Agent notes:**
  - Operator selected Option A (switchable layout presets + Focus-Zoom toggle).
  - Implemented in commit `485b2a4` (`bridge/gui/js/store.js`, `bridge/gui/js/panes.js`, `bridge/gui/js/header.js`, `bridge/gui/js/app.js`, `bridge/gui/style.css`): kept 1-pane and 2-pane side-by-side untouched; added `.workspace-bar` preset switcher for 3–4 panes (`Main + Stack` default for 3 panes, `Columns`, and `2+1`/`2×2 Grid`, persisted per pane count with resizable multi-splitters), 1-click `↖ Main` promotion on stacked panes, and Focus-Zoom (`⤢`/`⤡` header button + `Ctrl+Shift+M`) with live status tab pills. Verified by `tests/test_gui_layout.py::test_on002_three_plus_pane_layouts_promote_and_focus_zoom` and full suite (`262 passed`).

### ON-003 — Claude session showed "DONE" while still working/waiting
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > had an instance with claude where the session was still working and waiting for something to finish running but it showed "DONE" on the left sidebar
- **Agent notes:**
  - Root cause: `bridge/adapters/claude_map.py` ignored `session_state_changed`, `task_started`, `task_notification`, and `task_updated` (and `ClaudeAdapter.open()` did not opt into `CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS=1`), so a turn `result` flipped `Session` to `idle` ("Done") while background agents/owed follow-up turns were still running — and autonomous background wake-ups never transitioned `Session` back to `working`.
  - Implemented in commit `38f80fe` (`bridge/adapters/claude_map.py`, `bridge/adapters/claude.py`, `bridge/session.py`): opted into `CLAUDE_CODE_EMIT_SESSION_STATE_EVENTS=1`, tracked `session_state_changed` and deferring task lifecycle frames (`task_started`/`task_updated` terminal statuses/`task_notification`) so `turn_done` defers until background work settles, handled interrupt-while-deferred without hanging, and re-entered `working` on autonomous background wake-ups. Verified by 4 new tests in `tests/test_claude_map.py` and full suite (`262 passed`).

### ON-004 — Stop session action inside the pane
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > need to add option in a pane to stop a session, not just from the left sidebar
- **Agent notes:**
  - Implemented in commit `4678c0f` (`bridge/gui/js/header.js`, `bridge/gui/style.css`): added a distinct `■ Stop` button (`.pane-stop-btn`) in live pane headers (hidden once `stopped`/`failed`, confirming only when `working`/`waiting` to protect active turns next to `×` Close pane). Verified by `tests/test_gui_layout.py::test_on004_in_pane_stop_button_visibility_and_confirm_guard` and full suite (`262 passed`).

### ON-005 — "Send now" on queued message should interrupt and send
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > I don't understand why the "Send now" button is disabled when I queue a message, I would think that hitting "Send now" would interrupt and send it without me needing to also click the interrupt button myself too
- **Agent notes:**
  - Implemented in commit `fe2197d` (`bridge/session.py`, `bridge/gui/js/chat.js`): `Session.send_queued` now interrupts the active turn while `working` and dispatches the queued message only once `turn_done` arrives for that exact `turn_id` (preserving late interrupted-turn `turn_done` guards, manual `Interrupt` pause behaviour, Discard cancellation, and blocking-request refusal); `chat.js` enables `Send now` while `working` with an `Interrupting…` in-flight state. Verified by 4 new tests in `tests/test_session.py`, `tests/test_gui_layout.py::test_on005_queued_send_now_enabled_while_working_and_guarded_on_request`, and full suite (`262 passed`).

### ON-006 — Fix "unrecognized claude" messages from screenshots
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > fix "unrecognized claude" stuff from my screenshots
- **Agent notes:**
  - Operator screenshot archived locally (gitignored) during public-repo scrub; observed frames recorded below.
  - Observed frames: system subtype `permission_check_status` (auto-mode permission classifier status) and top-level message type `tool_progress` (periodic elapsed-time heartbeat while a tool runs).
  - Implemented in commit `7111507` (`bridge/adapters/claude_map.py`): added `permission_check_status` to `_IGNORED_SYSTEM_SUBTYPES` and handled top-level `tool_progress` as a no-op while preserving loud `error` cards for genuinely unknown Claude message types/subtypes. Verified with `tests/test_claude_map.py::test_permission_check_status_and_tool_progress_produce_no_error` and full suite (`262 passed`).

### ON-007 — Keyboard shortcuts for permission approvals
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > add shortcuts to approve permissions, maybe on keyboard like 1/2/3/etc or if something better works I'm open to suggestions
- **Agent notes:**
  - Operator selected Option A (`Alt+1`/`Alt+2`/`Alt+3` everywhere + bare `1`/`2`/`3` outside editable inputs + `Ctrl+J` focusing the open request card).
  - Implemented in commit `c0b145e` (`bridge/gui/js/cards.js`, `bridge/gui/js/chat.js`, `bridge/gui/js/panes.js`, `bridge/gui/js/app.js`, `bridge/gui/index.html`, `bridge/gui/style.css`): added `handleRequestCardShortcut` scoped strictly to the focused pane's first unresolved `.is-shortcut-target` card (`[1]`/`[2]`/`[3]` for Permission & Plan cards, `[1]`–`[N]` + `Enter`/`Alt+Enter` for single-question cards), dynamic `.card-kbd` badges shown only on the focused target card, and `Ctrl+J` card focus so `Ctrl+J` → `1` works seamlessly. Verified by `tests/test_gui_layout.py::test_on007_permission_plan_question_keyboard_shortcuts` and full suite (`262 passed`).

### ON-008 — Ready-to-Launch Prompt card for markdown prompts in any session
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > I want to look into a way so that whenever a session gives me a prompt in markdown we get the nice Launch fresh session... button appearing in our Ready-To-Launch Prompt box.
- **Agent notes:**
  - Operator selected Option A (zero-token layered UI-side detection + compact Launch button on remaining markdown/text fences).
  - Implemented in commit `3d9e902` (`bridge/gui/js/markdown.js`, `bridge/gui/style.css`): promoted ```` ```prompt ```` to `.md-prompt-card` in all sessions, added `looksLikeHandoffPrompt` to auto-upgrade ```` ```markdown ````/```` ```md ````/```` ```text ```` blocks matching handoff-prompt intro phrasing or structured prompt headings/openers (with recursion disabled inside `.md-prompt-body`), and added a compact `Launch fresh session…` action in `.md-code-head` for all remaining markdown/text blocks. Verified by `tests/test_gui_layout.py::test_on008_markdown_prompt_detection_and_code_block_launch_button` and full suite (`262 passed`).

### ON-009 — Up arrow in composer recalls previous messages
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > need to add logic so if I hit the up arrow in the text box it puts my previous message there like claude code and the terminal do
- **Agent notes:**
  - Investigate composer keyboard handling (`bridge/gui/js/composer.js`) and session/local history recall (ArrowUp / ArrowDown when cursor is at start/end or empty, preserving current unsent draft).
  - Implemented in commit `74ba9ea` (`bridge/gui/js/store.js`, `bridge/gui/js/composer.js`): added persisted `bridge.promptHistory` (capped at 100 entries, deduplicating consecutive identical prompts, with same-folder preference and global fallback) and ArrowUp/ArrowDown recall in both `mountComposer` (deriving from session `user_message` records first, falling back to `bridge.promptHistory`) and `mountDraftComposer`, preserving and restoring unsent drafts, respecting slash-menu precedence, modifiers, IME composition, and multiline line-1/last-line caret rules. Verified by `tests/test_gui_layout.py::test_on009_composer_prompt_history_recall` and full suite (`uv run pytest -q`: `283 passed`).

### ON-010 — In-pane progress and activity indication for long-running work
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > would be nice to get some kind of indication of current progress, for example I've been sitting and watching this command for 5+ mins with really no indication of if it's actually working or just stuck other than the small loading spinner in the left sidebar
- **Agent notes:**
  - Investigate what Claude Code (`tool_progress` elapsed time heartbeats, `system/status`, `task_progress`, streaming/thinking/running tools) and `agy` ACP emit during long-running turns/tools, plus live in-pane working indicator / elapsed timer / running tool progress in `bridge/gui/js/chat.js`, `panes.js`, `cards.js`, `style.css`.
  - Implemented in commit `d70d8ca` (`bridge/adapters/claude_map.py`, `bridge/adapters/claude.py`, `bridge/session.py`, `bridge/manager.py`, `bridge/server.py`, `bridge/gui/js/ws.js`, `bridge/gui/js/app.js`, `bridge/gui/js/store.js`, `bridge/gui/js/chat.js`, `bridge/gui/js/header.js`, `bridge/gui/style.css`): added `extract_progress()` and ephemeral WS `{"type": "activity"}` broadcasts without touching `events.jsonl` or `bridge/events.py` `KINDS`, fixed `formatToolStepLabel` for `shape === "command"` and `PowerShell`, added pinned `.chat-activity-bar` (`flex-shrink: 0`) with animated spinner/scan shimmer, live step label, 1s ticking elapsed timer, and proof-of-life heartbeat/stream/command-wait metadata, added ticking `running · <elapsed>` to `.tool-row` summaries, upgraded `.pane-working-pill` and blueprint `.agent-banner` with live elapsed timers, and cleaned up intervals strictly on idle/unmount. Verified by `tests/test_claude_map.py::test_extract_progress_recognizes_tool_progress_status_and_task_progress`, `tests/test_claude_map.py::test_claude_adapter_emits_ephemeral_activity_without_writing_to_eventlog`, `tests/test_server.py::test_ws_broadcasts_ephemeral_activity_and_clears_on_turn_done`, `tests/test_gui_layout.py::test_on010_in_pane_progress_activity_bar_timers_and_heartbeats`, and full suite (`uv run pytest -q`: `283 passed`).

### ON-011 — Windows taskbar pinned icon grouping (AUMID)
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > when I launch bridge from the taskbar it opens a window farther left on the taskbar and the Bridge icon I clicked on is still there. Can we make it so the app launches over the icon like the other normal apps on Windows?
- **Agent notes:**
  - Verified live on 2026-12-14: `E:\dev\bridge\Bridge.lnk` and `%APPDATA%\Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar\Bridge.lnk` both have `System.AppUserModel.ID = None`, while `bridge/app.py` sets `APP_ID = "Bridge.Desktop"` via `SetCurrentProcessExplicitAppUserModelID`. A sibling Windows pywebview app stamps `System.AppUserModel.ID` via pure-ctypes COM (`IShellLinkW` + `IPropertyStore` + `IPersistFile`) and groups properly on the taskbar.
  - Fix: port the COM `IPropertyStore` AUMID stamping pattern into `tools/make_shortcut.py` using `bridge.app.APP_ID` (`"Bridge.Desktop"`), add `read_app_id()` + `--start-menu`, call `_set_app_id()` early in `bridge/app.py` (plus optionally set window `Relaunch*` properties via `SHGetPropertyStoreForWindow` so pinning the running window also works), regenerate `Bridge.lnk`, and remind the operator to unpin the old taskbar icon once and re-pin the regenerated `Bridge.lnk`.
  - Implemented in commit `6a1310a` (`tools/make_shortcut.py`, `bridge/app.py`): replaced WScript.Shell PowerShell creation with pure-`ctypes` COM (`IShellLinkW` + `IPropertyStore` + `IPersistFile`) stamping `System.AppUserModel.ID = bridge.app.APP_ID` (`"Bridge.Desktop"`), added `read_app_id()`, `start_menu_path()`, and `--start-menu`, called `_set_app_id()` at startup in `bridge/app.py`, and added best-effort `SHGetPropertyStoreForWindow` stamping for `System.AppUserModel.ID` and `Relaunch*` properties when the Bridge window is shown. Regenerated `E:\dev\bridge\Bridge.lnk` and verified `read_app_id(Path("Bridge.lnk")) == "Bridge.Desktop"`. Verified by `tests/test_make_shortcut.py` (8 passed), `tests/test_app.py` (13 passed), and full suite (`uv run pytest -q`: `283 passed`). Operator note: unpin the old Bridge taskbar icon once and re-pin the regenerated `E:\dev\bridge\Bridge.lnk`.

### ON-012 — Unrecognised Claude system message subtype `vcs_state_changed`
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > fix this: "Error
  > Unrecognised Claude system message subtype: 'vcs_state_changed'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "vcs_state_changed",
  >   "kind": "merge",
  >   "cwd": "E:\\dev\\sample_repo",
  >   "uuid": "b488c472-736a-48df-ba0a-85580b3f023e",
  >   "session_id": "ef2e1a9e-e7df-4ca4-845a-38a0d0fdc08e",
  >   "written_at": "2026-12-14T22:23:38.447Z"
  > }"
- **Agent notes:**
  - Observed in multiple real Bridge sessions (`06076063546f`, `3fee557f869f`, `c638a469c7ed`, `d1e7395e0db1`, `fc9dec10edd8`) with `kind: "merge"` and `kind: "push"` (sometimes including `branch`).
  - Add `"vcs_state_changed"` to `_IGNORED_SYSTEM_SUBTYPES` in `bridge/adapters/claude_map.py` (handling both raw dict and SDK `SystemMessage` while keeping genuinely unknown subtypes loud).
  - Implemented in commit `3fc5a10` (`bridge/adapters/claude_map.py`): added `"vcs_state_changed"` to `_IGNORED_SYSTEM_SUBTYPES` so both raw wire dicts and SDK `SystemMessage` frames return `[]` while genuinely unknown system subtypes still emit `error` events. Verified by `tests/test_claude_map.py::test_vcs_state_changed_system_message_produces_no_error` and full suite (`uv run pytest -q`: `283 passed`).

### ON-013 — Claude cost displayed weirdly on bottom statusline
- **Captured:** 2026-12-14
- **Status:** `done`
- **Operator (verbatim):**
  > claude cost getting displayed weirdly on bottom statusline: "sample_repo
  > ⎇ daily-job-runs
  > Opus 5.5
  > medium
  > ctx: —
  > session: $0.00
  > claude: $4.111111111111111e+28
  > agy: ~$62.12"
- **Agent notes:**
  - Verified live on 2026-12-14 (read-only): `%LOCALAPPDATA%\Bridge\ledger.sqlite` has all 134 turns intact (`id` 1..134, Claude `$37.73`, max single turn `$5.13`; agy `$62.12` -> `$69.80`), and scanning all 902 `~/.claude/projects/**/*.jsonl` files (311,818 lines, 82,428 assistant records) found zero anomalous records (max single record `$6.33`, total `$1,102.14`). Running `server.py`'s `usage_summary` handler against a snapshot copy returned `$1,139.87`. Operator confirmed the open Bridge window subsequently self-healed to the normal amount.
  - Note: Edge WebView2 `158.0.4370.61` also logged renderer `STATUS_ACCESS_VIOLATION` crashes right around the same timestamp (`16:51:18`).
  - Defensive hardening to implement: strict type/finite/non-negative/sanity validation on token counts and per-record costs in `bridge/claude_spend.py` (preventing corrupt/string/NaN/Inf/absurd values from crashing or poisoning totals), thread-safe `threading.Lock` on `ClaudeSpendCache`, finite non-negative dollar validation in `bridge/adapters/claude_map.py` and `bridge/ledger.py`, and `Number.isFinite` + safe handling in `formatDollars` (`bridge/gui/js/store.js`).
  - Implemented in commit `c28d10a` (`bridge/claude_spend.py`, `bridge/adapters/claude_map.py`, `bridge/ledger.py`, `bridge/server.py`, `bridge/gui/js/store.js`): added `_parse_token_count` (rejecting `bool`, non-numeric strings, `NaN`/`Inf`, negatives, and `> 1_000_000_000` tokens so corrupt turns count as unknown rather than `$0` or crashing), protected `ClaudeSpendCache.get()` with `threading.Lock`, rejected non-finite/negative costs as `dollars=None, dollars_source="unknown"` in `claude_map.py`, `ledger.py`, and `server.py`, and hardened `formatDollars()` + `setUsageSummary()` in `store.js` against `NaN`/`Infinity`/negatives/absurd scientific-notation figures. Verified by `tests/test_claude_spend.py::test_record_cost_and_scan_reject_corrupt_nonfinite_and_absurd_tokens`, `tests/test_claude_map.py::test_nonfinite_or_negative_cost_usd_becomes_unknown`, `tests/test_ledger.py::test_ledger_rejects_nonfinite_or_negative_dollars_as_unknown`, `tests/test_gui_layout.py::test_on013_format_dollars_rejects_nonfinite_negative_and_absurd_values`, and full suite (`uv run pytest -q`: `283 passed`).

### ON-014 — Per-project backlog and tasklist
- **Captured:** 2026-12-15
- **Status:** `done`
- **Operator (verbatim):**
  > - I have an idea to add a backlog/tasklist so I can write myself tasks per project, basically replacing what I currently have in notepad. Probably will want to have different "types" for real tasks vs brain dumps vs just basic notes because I like to type up massive brain dumps over the course of hours or days and then convert them into tasks whenever I'm done, but there are some things that I can just type up as tasks from the beginning
  > -- Also would be nice to have some kind of "drag and drop" or assigning functionality so I could have a task and give of drag it to a folder or assign it to a folder with a model and harness and it just starts working on the task immediately
  > -- For now in my head I would be able to link to a folder, because right now what I do in notepad is I just have typed up sections like:
  > sample_repo
  > -------------
  > - task 1
  > - task 2
  > -------------
  >
  > demoapp
  > -------------
  > - task 1
  > - brain dump 1
  > -------------
  >
  > bridge
  > -------------
  > - note 1
  > - task 1
  > -------------
  >
  >
  > and that would allow me to create DemoApp Tasks or Bridge Tasks, etc.
  > -- we can start basic but would be nice to leave room for future expansion and development like having a timeline or Kanban board view or maybe even Jira integrations and stuff like that in the future
- **Agent notes:**
  - Operator aligned on v1 design choices (2026-12-15): dedicated Backlog view + drag-onto-sidebar-folder; compact pre-filled Launch sheet (Enter starts immediately); all three brain-dump-to-task flows (in-place convert, extract/split to linked child tasks, 1-click Send to Promptify); SQLite storage (`%LOCALAPPDATA%\Bridge\backlog.sqlite`) with future-ready Kanban/Timeline/Jira seams + Markdown export/open.
  - Approved design spec at [`docs/superpowers/specs/2026-12-15-bridge-backlog-design.md`](../superpowers/specs/2026-12-15-bridge-backlog-design.md) and implementation plan at [`docs/superpowers/plans/2026-12-15-bridge-backlog.md`](../superpowers/plans/2026-12-15-bridge-backlog.md).
  - Implemented across Milestones 1–3 (Tasks 1–6):
    - Milestone 1: `e09cb8c` (Task 1: SQLite `BacklogStore` in `bridge/backlog.py` + `tests/test_backlog.py`), `26abdea` (Task 2: all 10 `backlog_*` WS ops, live `Manager` session enrichment, and `backlog_changed` broadcast in `bridge/server.py` + `tests/test_server.py`).
    - Milestone 2: `cd0ba24` (Task 3: `ws.js`, `store.js`, `index.html`, `app.js` navigation, store state, `Ctrl+Shift+B`, and WS sync), `5e3680b` (Task 4: `backlog.js` master-detail view & 500 ms debounced autosaving Markdown editor with Edit/Preview, Convert/Extract/Split bullets, Export/Snapshot `.md`, 6-theme `--backlog-*` tokens in `themes.css`, and `flex-shrink: 0` guards in `style.css`).
    - Milestone 3: `84bb7f4` (Task 5: intra-list drag-reorder & cross-project section drops in `backlog.js`, sidebar `.folder-group` & `.other-folder-group` drop targets with Shift-assign-only and saved-folder reorder isolation in `sessions.js` + `style.css`), `658565c` (Task 6: `handoff.js` Backlog Launch sheet mode with sticky defaults precedence, `"Link / move item to this folder"` checkbox, 1-click Promptify preset, Enter fast-launch, and `app.js` live session linking + `FakeAdapter` E2E verification).
  - Verified by `tests/test_backlog.py`, `tests/test_server.py`, `tests/test_gui_layout.py`, and full suite (`uv run pytest -q`: `300 passed`).

### ON-015 — Bridge desktop app crashed during multi-session work
- **Captured:** 2026-12-15
- **Status:** `open`
- **Operator (verbatim):**
  > The Bridge app completely crashed, was it something you did or the other session I had running in another repo? Are you able to continue working here? Can you file a follow up task or something to investigate that crash?
- **Agent notes:**
  - Timeline at crash (~2026-12-15 07:19 PST / 15:19 UTC): this session had **not** edited any Bridge source code yet (only markdown files under `docs/notes/` and `docs/superpowers/`), and had just issued an unsandboxed `git add ...; git commit ...` tool call (`BypassSandbox: true`), which was canceled when the Bridge process / ACP server restarted. Another session in a sibling project was also running concurrently.
  - Follow-up investigation checklist: inspect `%LOCALAPPDATA%\Bridge\logs\crashes.jsonl`, `%LOCALAPPDATA%\Bridge\logs\stderr.log`, `%LOCALAPPDATA%\Bridge\webview\EBWebView\Crashpad\reports\`, and Windows Event Viewer Application logs around 2026-12-15 07:17–07:20 PST; check `bridge/webview_guard.py` and Edge WebView2 `STATUS_ACCESS_VIOLATION` history (previously seen on 2026-12-14 in `ON-013`), and verify whether a WebView2 renderer/browser crash, unhandled Python exception, or multi-session/permission-card interaction killed the host process.

### ON-016 — Add Claude session titles to left sidebar
- **Captured:** 2026-12-16
- **Status:** `done`
- **Operator (verbatim):**
  > # Add Claude Session Titles to Left Sidebar
  >
  > In the left sidebar, AGY sessions get nice automatic titles based on the work that is done in that session. For a claude session it makes the title the name of the folder, but not something that actually identifies the session. I think this is probably just a case of us needing to be able to read the automatic title that claude is setting, because when I use claude code in the terminal it does give an automatic title to each session
- **Agent notes:**
  - Verified live (read-only) on 2026-12-16 across 11 real Bridge Claude sessions and 201 recent `~/.claude/projects/**/*.jsonl` transcripts (Claude Code 2.1.350, `claude-agent-sdk` 0.2.193): Claude Code already generates and writes `{"type": "ai-title", "aiTitle": "...", "sessionId": "..."}` (and `{"type": "custom-title", "customTitle": "...", "sessionId": "..."}` on `/rename`) directly to `~/.claude/projects/<sanitized-cwd>/<harness_session_id>.jsonl` within ~1–3s of the first prompt, rather than emitting them as stream-json stdout frames.
  - Implemented in commit `d1a1d56` (`bridge/claude_titles.py`, `bridge/adapters/claude.py`, `bridge/session.py`, `bridge/manager.py`, `tests/test_claude_titles.py`): added strictly read-only `bridge/claude_titles.py` (head/tail 128 KiB fast path + streaming fallback, top-level JSON type validation to prevent prompt/tool spoofing, `custom-title` > `ai-title` precedence, Windows extended-length path handling, respecting `BRIDGE_CLAUDE_CONFIG_DIR`), added `Session.apply_auto_title()` deduplicating and respecting `title_custom` (manual Bridge renames & blueprint titles), wired live mid-turn/post-turn/resume/`/rename`/`/clear` title syncing into `ClaudeAdapterSession`, and wired idempotent startup backfill for existing stopped Claude sessions in `Manager.recover_after_restart()`.
  - Verified by `tests/test_claude_titles.py` (6 tests), full suite (`uv run pytest -q`: `306 passed`), and read-only check resolving `11/11` existing real Bridge Claude sessions in `24.78 ms`.

### ON-017 — Fix Claude Artifacts in Bridge
- **Captured:** 2026-12-16
- **Status:** `in-progress`
- **Operator (verbatim):**
  > # Fix Claude Artifacts in Bridge
  >
  > Artifact publishing was not available in a Claude Code session on 2026-12-16
  > (Windows, working directory E:\dev\demoapp, non-interactive session).
  >
  > What I was doing: building an HTML slideshow (scratch\deck\index.html) that was
  > meant to be published as a claude.ai artifact, the same way an earlier
  > pitch page was published on 2026-12-11.
  >
  > What went wrong:
  > - The session's tool list had no artifact tool at all. The memory note for the
  >   pitch page says it was republished with "publish_files and the slug"; no tool
  >   of that name, and no Artifact tool, was present or offered as a deferred tool.
  > - A tool search for "artifact publish html slides" returned only unrelated
  >   tools (PublishPlugin, a Miro HTML upload, Claude Docs export/read, Drive search).
  > - The Claude Docs connector was connected, but it creates documents, not
  >   standalone HTML pages, so it could not stand in.
  > - The agent-type descriptions in this session mention Artifact, ArtifactComments,
  >   ArtifactData and ArtifactCheck as tools that exist somewhere, so the capability
  >   appears to exist but was not given to the main session.
  >
  > Separately, the claude.ai Google Slides connector was listed as needing
  > authorization, which a non-interactive session cannot do. Google Drive was
  > connected and worked: uploading the .pptx converted it to Google Slides.
  >
  > What to find out: which session type or setting exposes the artifact publish
  > tool (the 2026-12-11 session had it), and how to get it in this kind of session.
- **Agent notes:**
  - Root cause (verified 2026-12-16, Claude Code 2.1.350, `claude-agent-sdk` 0.2.193): the failing deck session (`~/.claude/projects/E--dev-demoapp/4c175418-...jsonl`) was a Bridge-hosted session (`"entrypoint":"sdk-py"`). Every previous session that published artifacts was a terminal session (`"entrypoint":"cli"`): 2.1.333 ones used the built-in `Artifact` tool, 2.1.346+ ones used `mcp__claude-artifacts__publish_files` (server `artifacts` 0.2.0). Neither is configured in any settings file; the CLI attaches them itself, and leaves the artifact toolset off by default for SDK and `-p` sessions (the binary carries an `sdk_default_off` reason string).
  - Probes from a scratch folder, reading the SDK `init` message's tool list (haiku, one turn each): Bridge-like SDK launch → no artifact tools, no `claude-artifacts` server; plain `claude -p` → none; `CLAUDE_CODE_ARTIFACT_MCP=1` or `CLAUDE_CODE_ARTIFACT_TOOLSET=1` → none; **`CLAUDE_CODE_ARTIFACT=1` passed through `ClaudeAgentOptions.env` → `claude-artifacts` server `connected` with 41 tools, including `publish_files`, `list_files`, `create_from_type`**. `CLAUDE_CODE_ENTRYPOINT=claude-desktop` also turns on the built-in `Artifact`/`ArtifactComments`/`ArtifactData` tools, but Bridge should not pose as the desktop app, so that route was not taken.
  - Fix: `bridge/adapters/claude.py` now adds `CLAUDE_CODE_ARTIFACT=1` to the SDK env for every Claude session (Bridge's own scrub of inherited `CLAUDE*` variables does not touch `options.env`). Publishing still goes through Bridge's permission card like any other tool. Test: `tests/test_blueprint_delivery.py::test_claude_adapter_open_sets_tools_system_prompt_and_normalises_mode`; full suite `306 passed`.
  - Verified through Bridge's real code path (2026-12-16): a probe drove `ClaudeAdapter().open()` + `send()` unmodified and captured the `init` message: `claude-artifacts` `connected`, all 41 artifact tools including `publish_files`, plus the `design` / `slides` / `whiteboard` skills that come with them. Bridge launches through `uvw run --project <repo> bridge` (`Bridge.lnk`), so it runs from source and picks this up on restart.
  - Still to verify: the operator confirming in a real Bridge session (newly started or resumed after a Bridge restart) that `mcp__claude-artifacts__publish_files` is listed. Existing sessions keep their old tool list until they restart.
  - Google Slides `needs-auth`: claude.ai connectors can only be authorized from claude.ai connector settings, not from any Claude Code session. Not a Bridge issue.

### ON-018 — Parity with terminal and desktop Claude Code sessions
- **Captured:** 2026-12-16
- **Status:** `parked`
- **Operator (verbatim):**
  > Is there anything else we can do to bring Bridge to parity with my normal claude code terminal sessions and in the claude desktop app? But you are saying now when I restart Bridge claude sessions will be able to publish artifacts?
  >
  > (2026-12-16, follow-up) I'm good to end this session here, we can leave Claude in Chrome and the claude environment variables out of scope for Bridge unless I change my mind in the future if I ever have a real need for it
- **Agent notes:**
  - Method (2026-12-16, Claude Code 2.1.350): diffed the SDK `init` message (tools, MCP servers, skills, agents, slash commands, plugins) for (a) Bridge's real `ClaudeAdapter`, (b) `claude -p`, (c) `claude -p` with `CLAUDE_CODE_ENTRYPOINT=claude-desktop`, one haiku turn each in a scratch folder; and compared the tools offered/used in the last 400 transcripts by entrypoint (`claude-desktop` 229, `cli` 139, `sdk-py` 30).
  - Already at parity (with artifacts fixed): the same 11 plugins, the same skills and agents as `claude -p`, WebSearch, Skill, ToolSearch, SendMessage/ListAgents, PushNotification, Cron*, Monitor, ScheduleWakeup and worktrees. Bridge also has AskUserQuestion and plan mode, which `-p` lacks. claude.ai Miro shows `pending` at init in Bridge but connects shortly after; that is timing, not a gap.
  - Gap 1, Claude in Chrome: terminal sessions used `mcp__claude-in-chrome__*` (15 calls). `~/.claude.json` has `claudeInChromeDefaultEnabled: true`, but the CLI applies it only to interactive sessions. Probe: SDK launch with `extra_args={"chrome": None}` (`--chrome`) → `claude-in-chrome` `connected`. Not yet wired into Bridge. It needs a live check of how Chrome's own site-permission prompts reach Bridge's permission card.
  - Gap 2, env scrub: `_scrubbed_env_pop()` strips every inherited `CLAUDE*` variable (plus `ANTHROPIC_API_KEY`) from the launched CLI, so `CLAUDE_CODE_*` switches set in the Windows environment for terminal use do not reach Bridge sessions (`settings.json` `env` blocks are unaffected). Could be narrowed to a denylist (e.g. `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, SSE/IPC vars).
  - Desktop-app-only (not reachable without posing as the desktop app, which is not recommended): host-provided `ccd_*` servers (sidebar, session management, PR, view), the built-in `Claude_Browser`, `SendUserFile`, `Task*` tools, built-in `Artifact`/`ArtifactComments`/`ArtifactData`, the `artifact-capabilities` / `artifact-diagramming` skills, and the `claude-code-guide` agent. Most of these call back into the desktop host, which Bridge does not implement; the `claude-artifacts` MCP covers publishing, comments and data.
  - Interactive-only slash commands (`doctor`, `color`, `focus`, `reload-plugins`) are already flagged terminal-only in Bridge.
  - Parked 2026-12-16 at the operator's call: Gap 1 (Claude in Chrome) and Gap 2 (env scrub) are out of scope unless the operator raises a real need. Nothing was implemented for either.

### ON-019 — Change sorting order in left sidebar
- **Captured:** 2026-12-16
- **Status:** `done`
- **Operator (verbatim):**
  > # Change Sorting Order in Left Sidebar
  >
  > I don't know how the left sidebar is currently sorted to show the past sessions in a folder but whatever it is now is hard to use.
  >
  > I want the sessions to just go by timeline order like by datetime when the session was last active so I can easily trace back through a folder and see the work I've done in the different sessions
- **Agent notes:**
  - Root cause: `bridge/gui/js/sessions.js` previously sorted sessions inside each folder by state (`STATE_SORT_ORDER`: waiting → working → starting → idle → failed → stopped) and then alphabetically by `title` (`localeCompare`), while `Session`/`Manager.summaries()` did not expose `last_active_at` or `created_at` timestamps at all (and unpinned "Other sessions" folders rendered in UUID directory order).
  - Implemented in commit `9c951fd` (`bridge/session.py`, `bridge/manager.py`, `bridge/gui/js/sessions.js`):
    - Added `is_activity_record()` and `derive_session_timestamps()` plus `Session.created_at` / `Session.last_active_at` tracked through `Session._append()` and persisted in `session.json`. Excludes shutdown/crash-recovery `state: stopped`, `request_closed` with `outcome: "lost"`, and `title` events (manual renames and ON-016 startup backfills) so housekeeping events never scramble historical timeline order.
    - Updated `Manager.recover_after_restart()` to derive `created_at` and `last_active_at` directly from each existing session's `events.jsonl` (falling back to metadata / `session.json` mtime only if empty), and exposed both fields in `Manager.summaries()` (sorted newest-first).
    - Replaced `STATE_SORT_ORDER`/alphabetical sorting in `bridge/gui/js/sessions.js` with pure last-active timeline order (`compareSessions`: `last_active_at` desc, `created_at` desc, then deterministic title/id tie-break) across saved folders, unpinned "Other sessions" folders (folders themselves also ordered by most recently active session), and the pinned top "Needs you" strip; added `last_active_at`/`created_at` to `renderList()`'s render-cache signature and added formatted `Last active: <local datetime>` to each row's hover tooltip.
  - Verified by `tests/test_manager.py::test_session_timestamps_track_activity_and_ignore_stop_rename_and_backfill`, `tests/test_manager.py::test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title`, `tests/test_gui_layout.py::test_on019_sidebar_sorts_sessions_by_last_active_timeline_order`, and full suite (`uv run pytest -q`: `309 passed`).

### ON-020 — Show last-active date and time on left sidebar rows
- **Captured:** 2026-12-16
- **Status:** `done`
- **Operator (verbatim):**
  > actually I'm thinking it would be nice to add some sort of date indicator to show the last active time. I'm good with just the date like 12/16 for today, but if you can fit the time in there too that would be pretty cool. but date is the only requirement
- **Agent notes:**
  - Implemented in commit `9c951fd` (`bridge/gui/js/sessions.js`, `bridge/gui/style.css`): added `formatSessionLastActive()` formatting timestamps as `M/D h:mm AM/PM` (`M/D/YY h:mm AM/PM` for prior years) and rendered `.session-last-active` in a balanced `.session-row-foot` footer row opposite `.state-badge` (giving model labels full width on `.session-row-meta`, aligning blueprint avatar indentation at `27px`, and using tabular numerals + ellipsis truncation at narrow widths).
  - Verified by `tests/test_gui_layout.py::test_on019_sidebar_sorts_sessions_by_last_active_timeline_order` and full suite (`uv run pytest -q`: `309 passed`).

### ON-021 — Unrecognised Claude system message subtypes `session_metadata` and `code_change_published`
- **Captured:** 2026-12-16
- **Status:** `done`
- **Operator (verbatim):**
  > # Fix Claude Error
  >
  > First One
  > Error
  > Unrecognised Claude system message subtype: 'session_metadata'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "session_metadata",
  >   "metadata": {
  >     "artifacts": [
  >       {
  >         "url": "https://claude.ai/artifact/example-artifact-id",
  >         "title": "DemoApp: Interactive Pitch Deck",
  >         "kind": "frame",
  >         "updated_at": "2026-12-16T21:21:40.081Z"
  >       }
  >     ]
  >   },
  >   "uuid": "310469eb-cefd-4d56-83a5-593ed4ea41ae",
  >   "session_id": "2cc716dd-ecf1-4295-8a22-112fe04c4ec8",
  >   "written_at": "2026-12-16T21:21:40.082Z"
  > }
  >
  >
  >
  > Second One:
  > Error
  > Unrecognised Claude system message subtype: 'code_change_published'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "code_change_published",
  >   "provider": "github",
  >   "url": "https://github.com/example-org/sample_repo/pull/96",
  >   "repo": "example-org/sample_repo",
  >   "identifier": "96",
  >   "action": "pushed",
  >   "uuid": "ee35df4e-68cc-40fe-b52d-520eb7fbc4a7",
  >   "session_id": "447045c8-b9c2-4608-86bc-3c16e064619e",
  >   "written_at": "2026-12-16T23:56:25.493Z"
  > }
- **Agent notes:**
  - Both are informational Claude Code system frames: `session_metadata` reports published session artifacts (e.g. after ON-017 enabled `CLAUDE_CODE_ARTIFACT=1`), and `code_change_published` reports pushed/published VCS PR changes (analogous to `vcs_state_changed` in ON-012).
  - Implemented in commit `63df0ca` (`bridge/adapters/claude_map.py`): added `"session_metadata"` and `"code_change_published"` to `_IGNORED_SYSTEM_SUBTYPES` so both raw wire dicts and SDK `SystemMessage` frames return `[]` while genuinely unknown system subtypes still emit `error` events. Verified by `tests/test_claude_map.py::test_session_metadata_and_code_change_published_produce_no_error` and full suite (`uv run pytest -q`: `310 passed`).

### ON-022 — Leave active sessions exposed when a folder is collapsed
- **Captured:** 2026-12-17
- **Status:** `done`
- **Operator (verbatim):**
  > When a Folder is Collapsed, Leave Active Sessions Exposed, Not Hidden
- **Agent notes:**
  - Operator confirmed active sessions = all live sessions (`starting`, `working`, `waiting`, `idle`), with only `stopped` and `failed` past sessions hidden when a folder is collapsed.
  - Implemented in commit `f9064d6` (`bridge/gui/js/sessions.js`, `bridge/gui/style.css`): exported `isActiveSession()` and updated both saved folders (`.folder-group`) and unpinned "Other sessions" folders (`.other-folder-group`) so collapsing hides only `stopped`/`failed` sessions while leaving all live sessions exposed in last-active timeline order inside `.folder-sessions.folder-sessions--collapsed`, adds `.has-exposed-sessions` (keeping backlog drop badges properly sized), replaces redundant collapsed rollup dots with a clickable `.folder-hidden-count` pill (`+N` when active sessions are exposed, `N` when none are exposed) that expands the folder on click, and updates dynamically as sessions start, stop, or resume. Verified by `tests/test_gui_layout.py::test_on022_collapsed_folder_leaves_active_sessions_exposed` and full suite (`uv run --no-sync pytest -q`: `311 passed`).

### ON-023 — Collapse folders by default when first opening Bridge
- **Captured:** 2026-12-17
- **Status:** `done`
- **Operator (verbatim):**
  > Folders Should be Collapsed by Default when First Opening Bridge App
- **Agent notes:**
  - Operator confirmed: always start collapsed on every app launch (expanding a folder is ephemeral for the current run, and reopening Bridge starts all folders collapsed again with active sessions still exposed per ON-022), scoped to left sidebar folders only (Saved Folders and "Other sessions" folders; Backlog project sections unchanged).
  - Implemented in commit `f147535` (`bridge/gui/js/sessions.js`, `bridge/gui/js/backlog.js`): replaced persisted per-folder collapse lookups (`saved_folders[].collapsed` and `bridge.collapsedOtherFolders` in `localStorage`) with a unified in-memory `expandedFolders` set initialized empty on every `initSessions()` launch so both Saved Folders (`.folder-group`) and unpinned "Other sessions" folders (`.other-folder-group`) start collapsed on launch without writing settings/localStorage on toggle, and defaulted newly pinned folders to `collapsed: true` (keeping `settings.json` schema backwards-compatible). Verified by `tests/test_gui_layout.py::test_on023_sidebar_folders_collapsed_by_default_on_launch` (plus updated preconditions in `test_task10b`, `test_on019`, and `test_on022`) and full suite (`uv run --no-sync pytest -q`: `312 passed`).

### ON-024 — Add opencode as a harness without affecting the work setup
- **Captured:** 2026-12-20
- **Status:** `done`
- **Operator (verbatim):**
  > I'm good to start with adding opencode next but do you think we should stay in this session for that or do you want to wrap up here and ucp or cleanup or do whatever is needed and then put a prompt on my clipboard for me to feed to a fresh session to do the opencode implementation? and then end here? I also want to make sure that if we add opencode for my personal Bridge that it doesn't interfere with the Bridge repo for my Work laptop/account that only has claude and agy. I can answer any further questions needed on the subscriptions between my personal and work if needed
- **Agent notes:**
  - Context: the operator has cloned Bridge to a personal Windows machine (Windows 10 Pro, where Bridge launches and runs Claude sessions fine, including taskbar grouping). The personal and work machines pull the same `origin/main`. The work machine has only `claude` and `agy`; the personal machine has `claude`, `opencode` 1.19.5 (`opencode acp` available, signed in to an OpenCode Go subscription) and `codex`, and no `agy`. Earlier in the same chat the operator said they have other personal subscriptions they eventually want in Bridge.
  - Operator's answers to follow-up questions (2026-12-20, chosen from options the agent offered):
    - Work safety: **same `main` branch; opencode is registered only when `opencode` is on PATH and is hidden entirely otherwise** (not shown as "unavailable"), so the work machine looks and behaves exactly as today.
    - Live calls: OpenCode Go is a flat subscription, so **small one-turn live checks in a scratch folder may run without asking**; anything long still needs the operator's yes.
    - Pushing: **push to `origin/main` once all tests pass and the operator has signed off** (so the work machine gets it on its next pull).
  - Done in a fresh session with a new spec and plan, per AGENTS.md. Start from `bridge/adapters/acp.py` (a generic ACP client); `agy_map.py` has agy-only parts (`_meta.antigravity`, `BypassSandbox`, `ask_question`, the plan file) that should not be assumed for opencode.
  - 2026-12-20 spike done (opencode 1.19.5, about $0.02 of Go usage, scratch repo outside this repo): probe and sanitised captures in `docs/spikes/opencode-acp/`. Key facts:
    - opencode's defaults allow every shell command, `git push` included, with no request; only reads and paths outside the session folder ask. `OPENCODE_CONFIG_CONTENT` can add ask rules at launch without touching any file.
    - ACP `usage` covers only the last model step; `usage_update.cost` is an exact running session total that leaves out subagents.
    - There is no question or plan tool over ACP.
    - `session/load` replays history and keeps model and mode; `session/resume` does not replay.
  - Draft spec for operator review: `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md` (decisions D1–D5 pending).
  - 2026-12-20: the operator accepted D1–D4 and asked that opencode run Agent Blueprints. A spike showed opencode appends files listed in an inline `instructions` config, so D5 was reworked (`3224e8c`).
  - Round table `round-table/2026-12-20-opencode-harness-design/` (codex-a, gpt-6-astra medium; thread files not committed) ran against the design:
    - It raised O1–O8. The design was revised in `7a35484`, with new captures `wire-13` (wrapped PowerShell/cmd deletes outside the folder run unasked) and `wire-14` (tool removal by permission key).
    - The challenge round left O1, O2, O3 (risk_residual), O4 and O7 sustained and O9 open. The thread is at `needs-operator`, awaiting operator rulings.
    - 2026-12-20: the operator accepted the coordinator's recommendations (O3's wrapped-command risk accepted) and asked for one more round. The design was revised in `2dd5cd8` and `b223b36`.
    - The final challenge resolved everything except a new safety objection, O10: mode changes in a restricted blueprint session. The round cap is reached and the thread is at `needs-operator`.
    - 2026-12-20: the operator accepted the O10 fix and approved the spec (`05a83dc`). The thread is closed.
  - Plan: `docs/superpowers/plans/2026-12-20-bridge-opencode.md` (4 milestones, 9 tasks), awaiting operator review.
  - 2026-12-20: the operator approved the plan with pre-approvals (subagent-driven; no stops at the Milestone 1/2 boundaries; one stop before Task 9; push only after final sign-off). Work is on local branch `bridge-opencode` (from `d7b23f2`), not pushed.
  - Milestones 1–3 (Tasks 1–8) implemented, each with a fresh implementer and a task review: `013beec` (AcpClient `env`), `6b27a82` (ledger `subscription` source, opt-in `with_quota`), `b3da243` (`opencode_config.py`), `c0f01b5` (`opencode_map.py` + fixtures), `6666b1e`/`99dcf69`/`9dc3374` (adapter; failed turns recorded as unknown usage; held tool calls flushed on a prompt error), `8b0d590` (O10 mode guard, probe), `f948ae6` (registration only on PATH, server opt-in), `41fa476` (GUI). A whole-branch review then asked for fixes, done in `591152c` (probed per-model efforts kept in the picker cache), `e3c8535` (restricted blueprint sessions check and run opencode's `default_agent`), `d438e11` (whole-reply isolation test), `c5b9853` (no zero shown beside unknown or Go-only usage), `ea7d81f` (unchanged instructions file not rewritten), `88e7c1f` (interleaving test).
  - Test runs (`uv run pytest -q` with two tests deselected, see next note): Milestone 1 → 410 passed; Milestone 2 → 425 passed; Milestone 3 → 426 passed; after the review fixes → 443 passed.
  - Two existing tests hang on this personal machine (Windows 10, Python 3.12.13) regardless of this work and were deselected: `tests/test_manager.py::test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title` and `tests/test_claude_titles.py::test_recover_after_restart_backfills_existing_claude_titles_idempotently`. Cause traced: `summaries()` schedules git branch-refresh tasks, `asyncio.run` cancels them while `create_subprocess_exec` is still connecting pipes, and the Windows subprocess transport never finishes cancelling. The code (`manager._schedule_branch_refresh`, `gitinfo.py`) predates this plan; not fixed here.
  - Milestone 2 smoke run (live, one turn, opencode 1.19.5, scratch repo outside this repo, `opencode-go/deepseek-v4.1-flash` at `low`, Bridge in `--browser` mode with a scratch data dir): the probe filled 32 models with per-model efforts and the build/plan modes; "say hi" streamed thinking and "Hi!"; opencode's title "Greeting request" was applied; the ledger row was `dollars_source = subscription`, $0.001829526, tokens NULL. Milestone 3 GUI check: the picker lists "OpenCode"; the statusline shows `session: $0.0018 Go` and `opencode: $0.0018 Go` (after a cache-bypassing reload: the browser had kept the old ES modules, a pre-existing caching behaviour that any GUI upgrade can hit).
  - Status at the Milestone 3 stop: awaited the operator's response before Task 9; the operator said go ahead with Task 9 on 2026-12-20.
  - 2026-12-20 Task 9 (commit `Document and verify opencode harness (ON-024)`, the latest commit on `bridge-opencode` after `ce46a0b`): AGENTS.md updated with the spec's exact wording. Suite: `443 passed, 2 deselected` (the two known Windows hangs deselected). Live session (opencode 1.19.5, Bridge `--browser` mode, scratch repo outside this repo, `opencode-go/deepseek-v4.1-flash` at `low`, 6 turns plus Stop and Resume): streaming text and thinking, a tool call with a rendered diff, an outside-folder read permission allowed once, `git push` asked and denied once, Interrupt, and Stop then Resume with no duplicated history all passed; every exactly-costed ledger row equals opencode's own total delta from `opencode export` to the 9th decimal (unknown rows stored as unknown). Off-PATH run (opencode shim folder removed from PATH, fresh data dir): no "opencode" text in the window, pickers, statusline, usage page or `logs\`. Details are in the spec's spike section ("Task 9 live verification"). All of Steps 2-4 passed, so ON-024 is marked `done`. The push to `origin/main` still awaits the operator's sign-off on the final report (Step 7).

### ON-025 — Let agents launch and drive the real Bridge app in a sandbox for testing
- **Captured:** 2026-12-21
- **Status:** `done`
- **Operator (verbatim):**
  > signed off, push it and delete the branch and I want to understand why you weren't able to test in the Bridge app itself. In my head it would be super nice if whenever we are working on something and you need to test you would be able to just launch the Bridge app yourself and do whatever actions are needed, even if you need to launch it in some kind of "sandbox" environment or folder where it doesn't interfere with all the folders I have already selected
- **Operator (verbatim, 2026-12-21 follow-up):**
  > yes, run ucp and put the prompt on my clipboard and I can answer any questions now or in the fresh session about exactly how we can make this system work as best as possible because if you are saying it took 5 mins to read the window and take the screenshot that is way too long. I'm wondering if it would be a good idea or even possible to use some specific image model or something like that to read the screenshot of the screen much faster or if the frontier models are just what we should go with. If you look at my llm tool that I believe lives in the thunderhead repo, you'll see that I have a bunch of local models that could be used, not sure how fast or accurate, but we have a possible alternative to only frontier models if we really could just spin up some small image or decision model or something and work that into the automated testing system. That was a little bit of a brain dump so I can clarify anything if needed
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > you can run the measurements you need, on the repeatable E2E test being left behind is that something that would be an automated test added to the Bridge test suite? Would it actually launch the window and take time? If these are good tests that could actually catch errors/bugs if something changes about the Bridge app then I do think they would be good to keep, but if they are just wasting time taking a long time to click through things then I'm not so sure about adding
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > add the off-screen flag so test windows stay out of my way
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > go with our own aiohttp driver, no Playwright
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > I'm thinking it would be good to run a round table with gpt-6-astra medium before committing to one design for this automated testing
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > accept the three fixes and close the thread
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > approved, write the plan
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > subagent-driven, no milestone stops just keep working unless something truly needs me, yes to the one Claude turn and anything else that needs to be tested as well. 
  >
  > Do you want to do the implementation here in this session or wrap up here and put a prompt on my clipboard for me to feed to a fresh Opus session?
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > yes, put the prompt on my clipboard and end here, do we need to ucp before ending this session or just end now?
- **Operator (verbatim, 2026-12-21 ON-025 session):**
  > file a task in the top level Vikunja Dev project to investigate the qwen4 low effort issue you are talking about and then we can end here and I'll paste that prompt to a fresh session
- **Operator (verbatim, 2026-12-21 ON-025 implementation session; answer chosen to "How should I fix it before finishing Task 11 and the final review?" about the off-screen window taking focus when idle):**
  > Own desktop (Recommended)
- **Operator (verbatim, 2026-12-21 ON-025 implementation session):**
  > signed off, push it to origin/main and then are we good to end this session here? Do we need to cleanup anything or ucp or do anything else? What is the state of the Bridge app now on my personal? Do we have clear next steps or is it up to me?
- **Agent notes:**
  - Context: ON-024's Task 9 live checks ran in `bridge --browser` mode (same server and GUI files, driven with a Playwright browser) because the agent's browser tooling cannot attach to the pywebview window.
  - 2026-12-21 feasibility check (Windows 10 Pro, pywebview on WebView2): launching `uv run bridge --data-dir <scratch folder>` with the environment variable `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=<port>` exposes the real window on the Chrome DevTools Protocol at `http://127.0.0.1:<port>/json`. A scratch script using only `aiohttp` (already a runtime dependency) read the harness picker and statusline with `Runtime.evaluate` and took a screenshot with `Page.captureScreenshot`. No Bridge code change was needed.
  - Sandbox: `--data-dir` (or `BRIDGE_DATA_DIR`) gives a separate pins, sessions, ledger, backlog and logs store, so the operator's folders and history are untouched. Not sandboxed: the harnesses themselves (real Claude/opencode/agy accounts, costs and config), and the Claude month-to-date figure, which reads the local Claude transcripts read-only.
  - Caution: the debugging port lets any local process control that window. Use it only for test launches, never for the operator's everyday launch.
  - Possible follow-up (needs the operator's choice): a small tracked helper (launch script plus a CDP driver with click/type/read/screenshot) and an AGENTS.md line telling agents to test in the real window this way.
  - 2026-12-21 ON-025 session: measured the options (`docs/spikes/sandbox-ui/`): port `0` via `DevToolsActivePort`, ready in ~3 s, reads ~1.5 ms, `WM_CLOSE` cleans up the whole tree; Playwright attaches at the same speed (not adopted, operator's choice); screen reading on six ground-truth screenshots: DOM exact, Opus and Haiku 6/6 (~27 s per `claude -p` call, mostly start-up), a local 35B-A3B vision model 11/12 with no speed gain, so no vision model in the loop. Draft spec `docs/superpowers/specs/2026-12-21-bridge-sandbox-ui-testing-design.md`; round table `round-table/2026-12-21-sandbox-ui-testing/` (codex-a, gpt-6-astra medium) closed by operator ruling with the O1/O2/O9 fixes accepted (spec `1222b6f`). Operator approved the spec (`930712f`); plan `docs/superpowers/plans/2026-12-21-bridge-sandbox-ui-testing.md` (4 milestones, 11 tasks) awaiting operator review.
  - On the follow-up: the "five minutes" was the agent's time to work out and write the one-off probe, not the run time. Running it (connect, read the picker and statusline, screenshot) took about a second. The readings came from the page's text (DOM) through `Runtime.evaluate`, which is exact and needs no vision model; the screenshot was only for a visual look. Whether a small local vision or decision model (the operator's llm tool in the sibling thunderhead repo) can speed up or cheapen visual checks is open for the ON-025 session to measure. Keep machine names and private endpoints from that repo out of this public repo (use gitignored `docs/notes/local-*.md`).
  - 2026-12-21 implementation (plan approved with pre-approvals: subagent-driven, no milestone stops, the real Claude turn and other live checks approved; local branch `2026-12-21-bridge-sandbox-ui-testing`, not pushed). Commits: `07f2666` (`--offscreen`), `85e0100` (boot result, debugging switch stripped once shown), `dab3506`/`e8e559f` (`winjob.py`: tree created inside a kill-on-close job), `e72d9a2` (`cdp.py`), `bc7bb12` (`wire.py`), `5b5009c` (`sandbox.py` lifecycle and acceptance checks), `046ba05`/`39c644b` (actions, turn tracking, desktop stubs), `7cb0da1`/`dcbb28f` (`python -m bridge.testkit look`), `a3f1525`/`aab8d66` (the eight e2e scenarios and their sensitivity record), `0f2a5c4` (own desktop, below), then `Document and verify sandbox UI testing (ON-025)` (desktop acceptance test, AGENTS.md line, `look`'s send timeout, the plan's acceptance record).
  - Task 11's desktop test found that the off-screen window took the foreground whenever Windows' foreground lock allowed it (the operator idle past the lock time-out): 4 of 4 runs, held until close. The operator chose "Own desktop" (verbatim above). Off-screen sandboxes now run on a hidden desktop of their own (`CreateDesktopW` + `STARTUPINFO.lpDesktop`, closed via `EnumDesktopWindows` then `CloseDesktop`); `--offscreen` is still passed; `look --on-screen` stays on the operator's desktop. The spec is amended (status line, sections 1, 2 and 6).
  - Results (Windows 10 Pro 19045): the desktop test passed 3 of 3, twice in its strict form with the operator idle (every 50 ms sample was the on-screen stand-in) and once with the operator active; no window of an off-screen sandbox was ever on the operator's desktop, and each sandbox's desktop was gone after close and after a hard kill. `-m e2e`: 8 passed in 16.0 s; `-m "e2e or e2e_acceptance"`: 27 passed in 90.1 s; `uv run pytest -q` with the two known hangs deselected: 515 passed, 29 deselected. `look --send long` showed the streamed reply, rendered on the hidden desktop.
  - Real Claude turns, in a scratch git repo in the session temp folder: the first attempt failed in the driver (the send's 10 s timeout; no prompt reached Claude) and was fixed test-first; then two turns, one before and one after the desktop change, each `ended normal` with the reply "hi" ($0.15 and $0.12; 43.2k context each, not the 1–3K the plan estimated, because a real session loads the user's Claude configuration). No process was left.
  - Full record: the plan's "Task 11 acceptance record". Still pending, not blocking: the Windows 11 run on the operator's work machine (`uv run pytest -m "e2e or e2e_acceptance" -q`). The push to `origin/main` awaits the operator's sign-off.
  - Heads-up for the Windows 11 run: `-m e2e_acceptance` shows a normal Bridge window (the desktop test's stand-in) on the visible desktop for about 30 s; leave the mouse and keyboard alone until it ends.

### ON-026 — New Claude models missing from the model dropdown
- **Captured:** 2026-12-21
- **Status:** `done`
- **Operator (verbatim):**
  > I'm currently in the Bridge app and the new Opus 5.6 and Sonnet 5.6 models just got released but I don't see them as options to select, do we need to update anything in the Bridge app or what is happening here? Where do the models in the dropdown get populated from?
- **Operator (verbatim, 2026-12-21 follow-up):**
  > yes, add the 5.6 prices and automatic refresh with test and if everything looks good commit and push
- **Agent notes:**
  - Claude choices are not hardcoded: they come from the installed `claude` CLI's server info (`options_from_server_info` in `bridge/adapters/claude_map.py`) and are cached in `options_cache.json`. New-session pickers show that cache until a session opens or "Refresh options" probes again, so they can be stale after a CLI update.
  - Implemented in the commit "Refresh Claude models after a CLI update and price 5.6 (ON-026)". `ClaudeAdapter.options_signature()` identifies the installed CLI build by file size and time; the server compares it with the build the cached list came from at start and every 60 s, probes once (no turn is sent) when it changed, keeps the last-used choices as defaults, and pushes the new list to open windows (`harness_options` frame). A session still running on the replaced CLI no longer overwrites the newer list. A failed probe waits for the next CLI change or a Bridge restart; "Refresh options" still works.
  - `CLAUDE_PRICES` had no 5.6 rows, so Opus 5.6 used the older generic Opus rates and Sonnet 5.6 cache reads the Sonnet 5 rate; both now have their own rows.
  - Verified 2026-12-21 (Windows 10): 531 passed with the two known hangs deselected; `-m e2e` 8 passed; in a scratch server with a stand-in CLI, an open page's model picker changed after the simulated update without a click or reload. Not run against a real `claude` update.

### ON-027 — Left sidebar spinner races while a session is working
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > Spinner in the leftsidebar is Crazy Fast When a Session is working
- **Agent notes:**
  - Cause: with Windows animation effects turned off, the page gets `prefers-reduced-motion: reduce`. The global reduced-motion rule in `bridge/gui/style.css` cut every animation to 0.01 ms but left `infinite` loops running, so the sidebar ring (and the pane's working sweep) raced. The chat and pane-header spinners had their own overrides and held still.
  - Fixed in the commit "Stop spinners racing when Windows animations are off (ON-027)": the rule now also runs each animation once, so these indicators hold still. With Windows animation effects on, nothing changes (one turn per 0.9 s).
  - Covered by `test_reduced_motion_leaves_no_racing_animation` in `tests/e2e/test_scenarios.py`, seen failing before the fix.

### ON-028 — Unrecognised Claude `session_title_changed` and `commands_changed`, and WebFetch refused
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim; two private values elided for this public repo, full text in the gitignored `attachments/local-ON-028-verbatim.md`):**
  > # Fix Claude Unrecognized Error
  >
  > First One:
  > Error
  > Unrecognised Claude system message subtype: 'session_title_changed'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "session_title_changed",
  >   "title": "#1 restore-canary",
  >   "uuid": "8d3a73dd-fd02-43f9-b496-85d8f0364ef0",
  >   "session_id": "1d3ac9b6-c0aa-410d-8194-3dda24b230d4",
  >   "written_at": "2026-12-21T20:54:01.947Z"
  > }
  >
  >
  > Second One:
  > Error
  > Unrecognised Claude system message subtype: 'commands_changed'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "commands_changed",
  >   "commands": [ … private list, see the local attachment … ],
  >   "uuid": "7ff1f59a-4c2e-4326-a839-d904527f3dac",
  >   "session_id": "60cbc400-5218-46a0-9832-0a1ad8d74d65",
  >   "written_at": "2026-12-21T23:12:03.124Z"
  > }
  >
  >
  > Third One:
  > Error
  > Unrecognised Claude system message subtype: 'session_title_changed'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "session_title_changed",
  >   "title": "#1 restore-canary",
  >   "uuid": "d75007a5-bdcf-4b47-8726-d74a4bbb9ea4",
  >   "session_id": "1d3ac9b6-c0aa-410d-8194-3dda24b230d4",
  >   "written_at": "2026-12-22T13:52:04.401Z"
  > }
  >
  >
  > Fourth One, Claude can't use WebFetch:
  > <tool_use_error>Error: No such tool available: WebFetch. WebFetch is not available directly in this context — use the Agent tool with subagent_type: "web-fetch" to read web pages instead.</tool_use_error>
  > WebFetch isn't available in this session, so I'll pull the raw docs with curl and read only the parts I need.
  >
  >
  > Fifth One:
  > Error
  > Unrecognised Claude system message subtype: 'session_title_changed'
  > Raw payload
  > {
  >   "type": "system",
  >   "subtype": "session_title_changed",
  >   "title": "#464 … private title, see the local attachment …",
  >   "uuid": "a6fd8d6a-c97a-4601-ab62-8c975a2291a4",
  >   "session_id": "c14eeda7-3b43-4460-a686-3146bae35f65",
  >   "written_at": "2026-12-22T21:03:53.287Z"
  > }
- **Operator (verbatim, 2026-12-22 follow-up):**
  > add the line in the global claude.md to use the web-fetch agent, not curl when WebFetch fails because I'm starting to run more and more of my sessions in my Bridge app. Then do we need to ucp or cleanup or anything or just end this session here?
- **Agent notes:**
  - Cause: newer Claude CLI builds send system frames that `_map_system` in `bridge/adapters/claude_map.py` did not know, and unknown subtypes show an error card on purpose. Sessions themselves were not harmed.
  - `session_title_changed` now updates the session title at once (a manual rename in Bridge still wins; a late frame for the conversation before `/clear` is dropped). `commands_changed` now refreshes the slash-command list, and the list survives a slash turn, where the SDK's `get_server_info()` still answers with its connect-time copy.
  - The session logs also held two cards for `permission_denied` (the CLI's own safety check refusing a command). The tool card already shows the same denial as its failed result, so the extra notice is ignored.
  - WebFetch: not a Bridge fault, no change made. The CLI now keeps WebFetch out of the main conversation and gives it to a built-in `web-fetch` subagent. Local transcripts show the same split in terminal sessions (2.1.347 to 2.1.353) and in Bridge sessions (2.1.354), and the subagent's fetches work in Bridge. In the reported case Claude called the old tool name, was told to use the agent, and chose curl instead.
  - 2026-12-22 follow-up: added a "Reading web pages" rule to the operator's global `CLAUDE.md` (outside this repo): use the `web-fetch` agent, not curl, when WebFetch is refused.
  - Verified by four tests in `tests/test_claude_map.py` (seen failing first) and by replaying the ten such error payloads in the local session logs through the new mapping: none gives an error.

### ON-029 — Left sidebar spinner frozen after the ON-027 fix
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > # Investigate Spinner in Left Sidebar Frozen
  >
  > We recently worked on a task today to stop the spinner in the left sidebar from spinning a million miles a minute like crazy, but now the spinner is just stuck and not moving. I wanted it to be a slower, more normal pace spin, not completely frozen.
  >
  > If you don't understand make some mockups for me to choose between
- **Agent notes:**
  - Cause: the ON-027 fix made every animation run once for 0.01 ms when Windows animation effects are off (they are off on this machine), so the sidebar ring stopped completely.
  - Fixed in the commit "Keep the sidebar spinner turning at a calm pace (ON-029)": in reduced-motion mode the sidebar's working rings (session row, folder, and the button that reopens a hidden sidebar) make one turn per 1.2 s. With Windows animation effects on they still take 0.9 s. The pane-header and chat spinners still hold still in reduced-motion mode.
  - Covered by `test_reduced_motion_keeps_sidebar_spinner_calm` in `tests/e2e/test_scenarios.py`, seen failing before the fix; it also samples the ring's angle while a reply streams.

### ON-030 — All working spinners turn at the calm pace
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > Yes, I want all spinners to have the slower, normal pace when something is actually working so I get at least a little visual indication. Then are we good to end this session or any ucp or cleanup needed?
- **Agent notes:**
  - Follows ON-029, which covered only the sidebar. In the commit "Keep every working spinner turning at a calm pace (ON-030)", the chat spinner, the pane-header spinner and the zoom-tab dot also make one turn per 1.2 s when Windows animation effects are off, and the ring around a running agent's avatar keeps its usual 1.35 s. This replaces the ON-029 note that the chat and pane-header spinners hold still.
  - The sweeping bars and pulsing dots are not spinners and still hold still in that mode.
  - Covered by `test_reduced_motion_keeps_working_spinners_calm` in `tests/e2e/test_scenarios.py` (renamed from the ON-029 test), seen failing before the fix.

### ON-031 — Hide agy in the statusline when agy is not installed
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > # Remove agy from statusline on my personal since I don't have agy
  >
  > Need to make sure that it doesn't mess up my work version of Bridge where all I have is claude code and agy
- **Agent notes:**
  - Fixed in the commit "Hide agy in the statusline when agy is not installed (ON-031)". The server leaves `agy` out of `month_by_harness` when `agy` is not on PATH and has no turns this month, and the statusline shows no agy figure when it is left out. There is no setting to change.
  - With `agy` on PATH (the work machine) the reply and the statusline are unchanged, including `agy: ~$0.00` before the first turn of a month. If `agy` drops off PATH mid-month, its spend stays visible.
  - The harness picker still lists "Antigravity (agy) (unavailable)" on a machine without agy; not part of this request.
  - Covered by `test_usage_summary_hides_agy_only_when_missing_and_unused` in `tests/test_server.py` and `test_on024_opencode_gui_only_when_registered` in `tests/test_gui_layout.py`, both seen failing first. `test_replies_identical_without_opencode` still pins the claude + agy reply.

### ON-032 — Track round table (Claude + Codex) usage, and add Codex to the statusline
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > # Confirm Round Table Usage is Tracked
  >
  > I recently had Opus 5.6 and GPT 6.3 Astra work together in a session in the everything-razor folder. I want to make sure that we are able to accurately track the tokens/cost used in a round table like that so we can keep our usage tab accurate and up to date and the statusline and everything
  >
  > Also I'm thinking we should try to add codex to the statusline with whatever usage stats we can get out like how we have opencode in the statusline for the cost. Not sure if we can get cost from codex or if we can only get info for how much usage % we have left for the week or 5hr period or whatever it gives us access to see
- **Operator (verbatim, 2026-12-22 follow-up):**
  > design sounds right and the live lookup and rule change are fine if needed. You have my approval
- **Agent notes:**
  - Checked on 2026-12-22: for the 2026-12-21 design round table Bridge's Claude figure matched the transcript ($12.48). The Codex half (493,492 tokens, about $1.02 at list price) was not recorded anywhere in Bridge.
  - Codex reports tokens and the percentage used of its 5-hour and weekly limits, but returned no cost for this account.
  - Also found: the terminal part of a Claude session that Bridge also ran is left out of the month figure.
  - Spec: `docs/superpowers/specs/2026-12-22-bridge-codex-usage-design.md`. Plan: `docs/superpowers/plans/2026-12-22-bridge-codex-usage.md`.
  - Implemented on the local branch `2026-12-22-bridge-codex-usage`. Bridge imports Codex's own session logs every 60 s (`codex_usage.py`), asks Codex for its limits every 5 minutes while a window is open (`codex_limits.py`), and shows `codex: 5h 89% left · wk 85% left · ~$38.30` in the statusline. Codex has its own rows in the Usage tab, under the renamed "Plan usage" column, and never counts as Known Spend. None of this appears on a machine without `codex`.
  - The month figure for Claude now includes the terminal part of a session that Bridge also ran.
  - Backfill: `tools/backfill_codex.py` added December's 60 Codex turns (16,581,381 tokens, $38.30 at list price); a second run changed nothing and the other rows were unchanged. The ledger from before is kept as `ledger.sqlite.before-codex` in Bridge's data folder. The design round table shows as 2 turns, 493,492 tokens, $1.02.
  - Known limits: only GPT 6.3 Astra and GPT 6 Astra have prices, other Codex models show as unknown cost; if Bridge stays closed for about a week, rerun the backfill tool, because Codex compresses older logs.
  - Verified 2026-12-22 (Windows 10): 592 passed with the two known hangs deselected; `-m e2e` 10 passed; the live limits lookup answered against the real Codex without a model turn.
  - A fresh review of the branch led to three fixes, each with a test seen failing first: the limits lookup hung behind an npm `codex.cmd`; an open window kept the old percentage after a reset; unpriced Codex turns counted as unknown money.
  - Left for later: the month scan of Claude transcripts takes about 7 s on this machine and can now also run about once a minute while Codex is working (it runs in the background; caching it per file would fix it); an empty limits record in the logs can hide an older usable one while the live lookup is failing; a session copied with `codex fork` has not been checked for double counting; `test_child_exit_mid_turn_emits_error_and_failed` (opencode) failed once under heavy parallel load and passes otherwise.

### ON-033 — Label the weekly Codex limit 7d instead of wk
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > change it to 7d instead of wk and commit and push and are we good to end this session here when you are done?
- **Agent notes:**
  - The operator had asked what `wk` in the Codex statusline segment meant; it was easy to misread.
  - Done in the commit "Label the weekly Codex limit 7d instead of wk (ON-033)": the special case in `bridge/codex_limits.py` is gone, so the weekly window is named like every other one. The ON-032 plan keeps the old label as history.
  - The four affected tests in `tests/test_codex_limits.py` were seen failing first; the Codex limits, GUI layout and `-m e2e` tests pass.

### ON-034 — Show Claude's 5h and 7d usage limits in the statusline
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > # Need to add Claude 5hr and 7day Usage Limit to statusline in Bridge
  >
  > Currently I just see the total claude $ cost for the month based on all the tokens used, I want to add a 5h and 7d limit display so I can see that in Bridge as well
- **Operator (verbatim, 2026-12-22 follow-up):**
  > I would actually rather have it show how much I've currently used instead of how much is left, so instead of showing 66% left we would show 34% used. Can we do that for claude and the codex usage % next?
- **Agent notes:**
  - Checked 2026-12-22 (Claude Code 2.1.356, claude-agent-sdk 0.2.193): a `get_usage` control request, sent on an SDK connection with no prompt and `setting_sources=[]`, answers in about 1 s with `rate_limits.five_hour` and `rate_limits.seven_day` (`utilization` as percent used, `resets_at` as an ISO time). The SDK has no public method for it. The `rate_limit_event` messages in our recorded turns carry no percentages for these windows.
  - Spec: `docs/superpowers/specs/2026-12-22-bridge-claude-limits-design.md`. Plan: `docs/superpowers/plans/2026-12-22-bridge-claude-limits.md`.
  - Implemented on the local branch `2026-12-22-bridge-claude-limits` (`bridge/claude_limits.py`): `claude: 5h 34% used · 7d 43% used · $…`, looked up every 5 minutes while a window is open. Codex now shows percent used too. Amber from 70% used, red from 90%.
  - Verified 2026-12-22 (Windows 10): the whole suite with the two known hangs deselected, `-m e2e`, and live lookups against the real Claude without a model turn. A fresh review led to one fix: a lookup no longer touches Bridge's own environment.
  - Known limit: the request is undocumented; if a Claude update drops it, the last reading is marked old and after a restart only the dollars show.

### ON-035 — Bridge uses too much CPU and RAM
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > # Investigate why Bridge uses so much CPU and RAM on Thunderhead
  >
  > Investigate why Bridge uses so much CPU and RAM on Thunderhead, then recommend fixes. Don't change code until I approve.
  >
  > Where: C:\dev\bridge. Read its instructions first. Bridge is a Python app that shows its UI in an Edge WebView2 window (msedgewebview2.exe child processes).
  >
  > Known from 2026-12-22, on a 4-core/8-thread laptop CPU with 15.5 GB RAM:
  > - Over about 20 seconds, Bridge's WebView2 processes used about 23% of the whole machine, or nearly 2 threads: renderer 12%, GPU process 6%, main WebView process 6%.
  > - They used about 0.75 GB of RAM. In the 5.5 hours since launch they had averaged about 0.6 of a CPU core.
  > - Two Claude sessions were open in Bridge, at least one of them busy, and the machine was overloaded at the time. Idle usage was never measured.
  > - I was connected over Remote Desktop, which may make drawing more expensive.
  >
  > Unproven ideas: re-rendering the whole conversation on each streamed update, long conversations kept fully in the page, constant animations or spinners, frequent polling, or software rendering over Remote Desktop.
  >
  > Find out:
  > 1. CPU and RAM for each Bridge process when idle, with one session streaming, with several sessions, with a very long conversation, and when minimized. Count the claude.exe processes separately.
  > 2. What the renderer spends its time on, using a performance profile and the code.
  > 3. Whether memory grows over time or is released when a session closes.
  >
  > DO NOT close, restart or interrupt the running Bridge or its sessions; you may be running inside it. Use a separate test instance with its own data, keep load tests short, and clean up afterwards.
  >
  > Give me: a before-fix measurements table, the causes ranked by impact with evidence, and recommended fixes with expected gain, effort and risk. Start with the smallest change that helps most.
- **Operator (verbatim, 2026-12-22 follow-up):**
  > yes go ahead and make fixes 1-3
- **Agent notes:**
  - Investigated 2026-12-22 in `bridge.testkit` sandboxes with the fake adapter, WebView2 159.0.4402.72, over RDP. CPU below is percent of one core, all WebView2 processes together.
  - Layout: `mountChat().update()` in `chat.js` reads and sets `scrollHeight`/`scrollTop` on each render, which lays out the whole conversation. Streaming at 20 updates/s cost 73% in a short chat, 142-164% at 144 tool calls and 134% at 1,280 (page thread 94-98% busy in the last two, mostly layout).
  - Blur: `backdrop-filter` on `.pane` and `#sidebar` is redrawn on every spinner frame. Two short working sessions with nothing streaming cost 25%, and 6% without the blur. Live Bridge measured 27-30% in the same state.
  - Before ON-027 the 0.01 ms endless loops cost 73% in that same state.
  - Trial in the test page only: `content-visibility: auto` on `.chat-scroll > *`, no blur, and about 5 renders/s brought the 144-tool case to 16-29%. Reopening the 1,280-tool conversation went from about 12 s to 0.7 s with the first and about 10 renders/s.
  - Memory: closing a pane frees its page elements, but `store.logs` keeps the session's records until the session is deleted.
  - Fixed on the local branch `2026-12-22-bridge-cpu` in the commit "Stop redrawing the whole chat for every streamed update (ON-035)":
    1. A record out of view skips layout (`.is-settled` in `style.css`, `settle()` in `chat.js`). The class is added only after the record has been laid out and has not changed for a second. Applying it from the start, as in the trial, left a long chat thousands of pixels above its bottom.
    2. The always-visible panels and the agent banner have no backdrop blur. Pop-up dialogs and the drop overlay keep theirs.
    3. Streamed records and progress updates share one redraw per 200 ms (`bridge/gui/js/render_scheduler.js`). Everything else draws on the next frame.
  - Old and new page, one run each under the same conditions (RDP, 2496x1664 at 150%): 144 tool calls streaming 146% to 27%; 1,280 tool calls streaming 136% to 56%, opening it 11.5 s to 4.3 s, idle WebView2 memory 1,030 to 852 MB; short chat streaming 59% to 17%; four short chats streaming 145% to 37%; two working and quiet 35% to 9% (144 tool calls) and 17% to 12% (short).
  - Covered by `test_long_chat_skips_offscreen_layout_and_keeps_scroll` and `test_streaming_redraws_are_paced` (e2e), `test_always_visible_panels_have_no_backdrop_blur` and `test_render_scheduler_paces_streamed_updates_only`, each seen failing first. Suite: 619 passed with the two known hangs deselected; `-m e2e` 12 passed.
  - For test authors: `innerText` (so the testkit's `text()` too) leaves out records whose layout is skipped. Selecting, copying and finding text still include them.
  - Not changed: splitting a pane re-wraps a chat and leaves it above its bottom, in the old page too.

### ON-036 — Add Codex to Bridge as a harness
- **Captured:** 2026-12-22
- **Status:** `done`
- **Operator (verbatim):**
  > # Add Codex to Bridge
  >
  > Need to have full codex parity with claude code and opencode where I can select the codex harness and select the model and use it in any folder that I need
  >
  > I'm hoping you can work on this overnight, possibly even in round tables with gpt 6.3 astra medium, to have as much done as possible by the time I wake up tomorrow
  >
  > You can do any investigation to start and I can pre-approve anything that will unblock you from continuing to work overnight on this
- **Operator (verbatim, 2026-12-22 follow-up; answers to the four numbered approvals quoted under Agent notes):**
  > 1. yes, write the design, have gpt 6.3 astra (medium) review it as you said above, and build it overnight without stopping for me to review but make sure to continuously test and fix as you are building
  > 2. Yes, we are adding codex to be at parity with claude code and opencode in Bridge
  > 3. Yes, approved
  > 4. Yes, approved you can run codex tests as much as needed to get it working by the time I wake up tomorrow morning
- **Operator (verbatim, 2026-12-23 follow-up):**
  > ok I'm awake now. So did all your tests pass and now we have codex at parity with claude code and opencode? Are we good to end this session here and you merge and push? I'm also thinking of having you write me a prompt to feed to a fresh session to do the same thing you just did but with MistralVibe to bring it up to parity with now claude code, opencode, and codex.
- **Agent notes:**
  - The four approvals asked for: (1) build the design without stopping for the operator to review the design, plan or milestones; (2) replace the `AGENTS.md` rule "Codex is not a harness" with "Bridge may run Codex sessions through `codex app-server` only, never edits Codex's config, login or rules files, and never offers full access. Small live checks in a scratch folder need no yes. Unit tests never run Codex."; (3) two round tables with GPT-6.3-Astra medium, moving through the turns without a nudge and committing the threads locally; (4) small live Codex turns in scratch folders.
  - Also told to the operator before approval: nothing is merged or pushed; where the agent and GPT still disagree, or a test contradicts the design, take the safer option or leave that part out and list it; stop using Codex at 35% of the weekly limit.
  - Spec: `docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md` (what was observed, the design, the live acceptance table). Plan: `docs/superpowers/plans/2026-12-22-bridge-codex-harness.md`. Round tables: `round-table/2026-12-22-codex-harness-design/` and `round-table/2026-12-22-codex-harness-code/` (gpt-6.3-astra, medium).
  - Built on the local branch `worktree-codex-harness`, merged into `main` and pushed on 2026-12-23 with the operator's go-ahead (above). The operator had not yet said they had tried it.
  - Decided under the "take the safer option and list it" agreement:
    1. A blueprint whose tool list leaves out `Read` or `Bash` is refused on Codex, because Codex cannot switch off its shell or image viewer.
    2. On Codex, `tools` given at launch can only narrow a blueprint's list.
    3. If Codex does not confirm a mode change within 5 s, or does not stop within 10 s of Interrupt, the session ends with a card and can be resumed.
    4. A plan that was interrupted can no longer be approved.
    5. A request to allow a whole folder for the rest of the session is refused with a card. It was never seen live.
  - Live testing found what the protocol did not show. Opening a folder as writable makes Codex save a trust entry in `config.toml`, so Bridge opens read-only and switches. Codex can sleep up to 12 hours waiting for a question's answer, so the answer goes into the running turn. A review starts and ends under different ids. Codex's sandbox refuses a folder given by its Windows short name.
  - Shared code that changed: `bridge/session.py` (a turn a harness starts by itself may begin while a message-answered card waits; such a card is no longer accepted by `answer`), and `bridge/gui/js/markdown.js` (links to `C:/dir/file:12` open the file, in every harness).
  - Reviews: gpt-6.3-astra found 12 design and 11 code problems over two round tables; a fresh Claude reviewer then found 11 more (among them: one tool-limited session cut the modes offered to every later Codex chat, and Auto-review stuck as the default after one use). All were fixed or answered; the last two GPT findings and the fresh reviewer's were fixed without another review.
  - Verified 2026-12-22 (Windows 10): 761 passed with the two known hangs deselected; `-m e2e` 12 passed; live acceptance table in the spec. `~/.codex/config.toml` and `rules/` had the same hashes before and after every live run.

### ON-037 — Add Mistral Vibe to Bridge as a harness
- **Captured:** 2026-12-23
- **Status:** `done`
- **Operator (verbatim):**
  > I'm also thinking of having you write me a prompt to feed to a fresh session to do the same thing you just did but with MistralVibe to bring it up to parity with now claude code, opencode, and codex.
- **Operator (verbatim, 2026-12-23 follow-up, the prompt for this work):**
  > # Add Mistral Vibe to Bridge (ON-037)
  >
  > I want full Mistral Vibe parity with Claude Code, opencode and Codex in Bridge: pick the Vibe harness, pick the model, and use it in any folder I need. Same process as the Codex work (ON-036), which went well.
  >
  > Repo: C:\dev\bridge. Before planning, read:
  > - AGENTS.md and docs/notes/operator-notes.md (ON-024, ON-036 and ON-037)
  > - docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md, including its live acceptance table, which is what "parity" means here
  > - docs/superpowers/specs/2026-12-20-bridge-opencode-design.md, the closest existing design if you use ACP
  > - both round-table/2026-12-22-codex-harness-* threads, for the mistakes reviewers caught
  >
  > Known on this PC (2026-12-23): vibe, vibe-acp and vibe-app-server 3.1.0, installed with uv tool. vibe-acp answers `initialize` in about 5 s and reports loadSession, images, and session list/fork/close, but not resume. vibe-app-server also exists; I haven't looked into it. My default model is glm-5-3, and my account shows an EDU plan.
  >
  > First, investigate and don't build yet:
  > 1. Compare vibe-acp and vibe-app-server, and recommend one.
  > 2. Find out how my plan is billed and limited, before running any model turns.
  > 3. Then send me one message with your findings, the design in plain words, and every approval you need, including a spending cap and the AGENTS.md rule change. After my yes, work without stopping.
  >
  > Then: work in a separate worktree; design; round table with gpt-6.3-astra medium; plan; build test-first; live checks with real Vibe, including through the real window; a second GPT round table on the code; a fresh reviewer; fix what they find. Where you and a reviewer still disagree, take the safer option and list it for me. Don't merge or push until I say so.
  >
  > Rules: hide Vibe completely where it isn't installed. Never edit anything in ~/.vibe, never offer its auto-approve agent, and add no new dependency.
  >
  > Test these live, because they bit us with Codex and its documentation didn't show them:
  > - Does opening a folder or changing mode write to the harness's own config or trusted folders?
  > - Is a mode change confirmed, and do subagents follow it?
  > - Can it ask a question mid-turn and then wait for the answer?
  > - Do interrupt, stop, resume and a Bridge restart work at awkward moments, such as the first second or with a card open?
  > - Is each turn counted once, with unknown cost never shown as zero?
  > - Does one session's mode or limited tool list leak into the next new chat?
  > - Does closing a session leave helper processes running?
  >
  > Known test hangs on this PC, not caused by new work: the two tests the opencode design says to deselect, and now and then tests/test_agy_adapter.py under load. Give every test run a time limit and fix broken tests if you see a way.
- **Operator (verbatim, 2026-12-23 follow-up; answer to the six numbered approvals listed under Agent notes):**
  > I approve all 6, go ahead and get started
- **Operator (verbatim, 2026-12-23 follow-up):**
  > merge and push and then are we good to end this session here and I restart Bridge or anything else left? I'm also thinking that you give me a prompt that I can use as a future task for a session to add my local llm models as another option of something I could select with parity with claude code, codex, opencode, and now mistral too. I can answer any questions if any are needed
- **Agent notes:**
  - Prompt for a fresh session given to the operator on 2026-12-23. Work starts when they start that session.
  - On this PC (2026-12-23): `vibe`, `vibe-acp` and `vibe-app-server` 3.1.0, installed with `uv tool` as `mistral-vibe`.
  - Investigated 2026-12-23 without a model turn, in throwaway Vibe homes (`VIBE_HOME`); every file in the real `~/.vibe` kept its hash through the first probe, and later probes used throwaway homes only.
    - `vibe-acp` saves a model or thinking change into `config.toml`. `vibe-app-server` with `sessionOnly` does not, and confirms each change with `runtime/updated`. It also takes per-session tool limits, which ACP does not.
    - The app server accepts an effort the model does not have, so Bridge must check it.
    - `account/read` gives the plan, the share of the monthly allowance used, its reset time, and whether pay-as-you-go is on, without a model turn.
    - A trusted repo's own `.vibe/config.toml` can turn off every approval.
  - The six approvals asked for and given on 2026-12-23: (1) build without stopping for design, plan or milestone review, with no merge or push; (2) the `AGENTS.md` change: add `vibe-app-server` to the allowed harnesses, plus "Bridge may run Mistral Vibe through `vibe-app-server` only. It never edits anything in `~/.vibe` (Vibe saves its own history and caches there), changes model and thinking for the session only, and never offers auto-approve or sends a lasting approval. Small live checks in a scratch folder need no yes. Unit tests never run Vibe."; (3) Vibe use up to 15% of the monthly allowance, stopping at once if pay-as-you-go turns on; (4) two round tables with gpt-6.3-astra medium, committed locally, stopping at 35% of the weekly limit; (5) make `ssh` ask in Bridge chats only, because the operator's Vibe allowlist lets it run without a card; (6) final checks with the operator's real Vibe setup through the Bridge window, which leaves a few test chats in their Vibe history.
  - Built on 2026-12-23 on the local branch `worktree-vibe-harness`, merged into `main` and pushed on the same day with the operator's go-ahead (above). The operator had not yet said they had tried it. Spec: `docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md` (what was observed, the design, the live acceptance table). Plan: `docs/superpowers/plans/2026-12-23-bridge-vibe-harness.md`. Round tables: `round-table/2026-12-23-vibe-harness-design/` and `round-table/2026-12-23-vibe-harness-code/` (gpt-6.3-astra, medium).
  - Decided under "take the safer option and list it for me":
    1. Work that was unfinished when a session stopped is never continued on resume. Bridge first stops it in a separate Vibe process where nothing is allowed, which makes that open about 5 s slower. It also does so after an interrupted last turn, because Vibe does not tell the two apart.
    2. Vibe's background processes are off in Bridge, because Interrupt could not tell them from the interrupted command.
    3. A blueprint whose tool list names an MCP server that Vibe cannot tell from another one, or from its own tools, is refused.
    4. Shell commands and file edits always ask in Bridge unless Bridge's own mode allows them, even if Vibe's settings say `always`. `ssh` always asks. A `never` in Vibe's settings always holds.
    5. A repo with its own `.vibe` or `.agents` folder is not trusted unless the operator trusted it in Vibe, so its `AGENTS.md` is not read either; a notice says so. Writing into such a folder asks in every mode.
    6. The session ends with a card, and can be resumed, when Vibe does not confirm a change or take an answer, changes its mode by itself, or does not stop within 10 s.
    7. Vibe's scheduled prompts (`cron`) are off. A `.env` in Vibe's folder that sets `VIBE_TOOLS` refuses the open.
  - Correction to what the operator was told before approving: a blueprint's tool limits do not hide Vibe's built-in tools from the model. Vibe refuses the calls, without a card.
  - Shared code that changed: `bridge/adapters/acp.py` has a hook called right after a process is created, which does nothing for the others; `bridge/procjob.py` is new. In the page, a plan limit that resets more than a week away shows a date instead of a weekday, in every harness.
  - Reviews: gpt-6.3-astra found 10 design and 12 code problems over two round tables; a fresh Claude reviewer who read Vibe's own source found 16 more in two passes (among them: a repo's hooks could run without a card, a subagent went on working after a resume in the old mode, and a file tool set to `never` still wrote in Accept edits). All were fixed, each code fix with a test that failed before. The fixes for the last six GPT findings and the reviewer's last seven were not reviewed again.
  - Verified 2026-12-23 (Windows 10, vibe 3.1.0): 989 passed with the two known hangs deselected; `-m e2e` 12 passed; live acceptance table in the spec, its window checks also with the operator's real Vibe setup. `config.toml` and `trusted_folders.toml` in `~/.vibe` had the same hashes before and after.

### ON-038 — Add local LLM models to Bridge as a harness
- **Captured:** 2026-12-23
- **Status:** `open`
- **Operator (verbatim):**
  > I'm also thinking that you give me a prompt that I can use as a future task for a session to add my local llm models as another option of something I could select with parity with claude code, codex, opencode, and now mistral too. I can answer any questions if any are needed
- **Agent notes:**
  - Prompt for a fresh session given to the operator on 2026-12-23. Work starts when they start that session.
  - The operator already has a launcher for their local models that can serve an agent over ACP. Where it is, what was learned about it, and a copy of the prompt are in the gitignored `docs/notes/local-llm.md` on their PC, because this repository is public.

### ON-039 — Any model can call any other as a helper, with a live view of it
- **Captured:** 2026-12-23
- **Status:** `open`
- **Operator (verbatim, the brain dump):**
  > ok, that is definitely something that I would want to have on the Bridge roadmap. The idea of "any model can call any other as a helper" is exactly what I want. But even investigating the possibilities of how I could be in a claude code chat for example and just tell it something like "ask GLM 5.3 medium what it thinks about X through Vibe" or "use DeepSeek V4.1 Flash medium through opencode to do all the work in this session for you, you just do the high level brainstorming and planning". Not sure if this would need to include some kind of custom skill files or folder structure or agent structure or something and tied to Bridge alongside the harness+model configurations or if it exists elsewhere, I guess that can be figured out in the next session that works on the task. Also I would love if we could add our own amazing+sleek+cool+informative+useful visual display in Bridge for this like showing how the models call each other and work together and pass information back and forth. Could even include something like the "message boards" that I've seen agents creating with each other to work together but possibly a better visual. Even if it needs to run in a different window than Bridge for some reason but the moonshot ideas I have would be to get like a 3D world or three.js style browser thing but possibly rendered in Bridge, I know this might basically be impossible on the weaker thunderhead machine but my work machine has a laptop 4090 which is pretty powerful but I could imagine something like actually seeing the agents  working on a Star Wars bridge of like a Star Destroyer where you can have possibly different sections dedicated to the different folders in Bridge and it would essentially just be a different visual layer to present what is happening in Bridge like the different agents that are working in the different folders. We could even possibly have a lower-res 2D top down or something version that runs on the lower spec machines and then a toggle that can be turned on when I'm on my powerful work computer for example. I know I kind of brain dumped here but I really don't want to lose any of it so I'm thinking you can update the ticket with the specific stuff you pull out of here but also maybe include my whole brain dump in a comment so the next session that works on it that I'm planning to be a max effort Opus 5.6 session has all the context possible to work with and doesn't lose anything. How does that sound?
- **Operator (verbatim, 2026-12-23 follow-up, the prompt for this work):**
  > Take Vikunja Dev task 402. Read the whole task with every comment. My full brain dump is there word for word, and it wins over any summary of it. Then read AGENTS.md, docs/notes/operator-notes.md, docs/notes/original-brain-dump-and-roadmap.md, and the design docs the task points to. Also read the results on Dev task 479, whose build-and-critique loop for three.js scenes may help with the 3D view. Save my brain dump in operator-notes.md as a new ON entry, following that file's rules.
  >
  > This session is for investigation and design, not building. Cover all three parts:
  > A. Any model can call any other as a helper, asked for in plain words in a normal chat, for one question or for the rest of the session.
  > B. A display in Bridge that shows the models working together.
  > C. The Star Destroyer bridge as a 3D view, with a lighter 2D version and a toggle.
  >
  > Investigate first: how each harness can start and be called by another, what Bridge already has for this, and whether three.js runs well in Bridge's window. Small throwaway tests are fine. A few short one-turn calls to Vibe and opencode are fine too; ask before anything longer, and before installing anything.
  >
  > Then come back with the realistic options for where this should live, your recommendation, and your questions, one at a time. Push back where you think I'm wrong, and suggest ideas I haven't thought of.
  >
  > Once we agree on the direction, write the draft design for all three parts. Make sure A records what B and C will need.
  >
  > Then I'm opening a round table on that design in this repo, in driven mode, with Codex as the reviewer: model gpt-6.3-astra, effort high. Pass both on every round, because this repo's round-table config defaults to an older model. Follow ~/.claude/skills/round-table/SKILL.md.
  > - First stage: ask Astra for its own proposal for the visual parts (B and C) before it sees yours. Give it my brain dump and the facts about Bridge, not your visual design. It may include small HTML, SVG or three.js mockups as code inside its turn.
  > - Then have it review the full design, including how helpers are called, and challenge it.
  > - At most three review rounds, then stop and bring me the open points. I make the final decisions.
  > If this session was started over SSH, Codex's sandbox fails and can look like a clean review, so check that first and read every turn yourself.
  >
  > Show me the visual ideas side by side as rendered mockups, not only text. After I choose, finish the design and write a detailed plan for only the smallest useful version of A. Don't build until I approve it. Commit only your own files and don't switch branches. Ask me before closing the task.
- **Operator (verbatim, 2026-12-23; answer to "is it OK if the first version only works in chats you run in Bridge?"):**
  > yes, the first version is good to work for chats I run in Bridge. Like if I have 2 sessions running in the katana-fleet repo and one in thunderhead and one in everything-razor for a total of 4 I would expect to see 4 "agents" visualized in our display. Is that what you are asking?
- **Operator (verbatim, 2026-12-23; answer to "when a chat wants to hand work to a helper, how should you allow it?", where option A was one card per chat):**
  > I'm thinking of maybe a slightly different version where we have option A as the thing where when it happens the first time it asks and then after that it is approved for the rest of the session. But I also want to allow the option for the case where I ask for the session to use another harness+model to do something then it doesn't need to pop up the permission card to ask if it's OK because I've already asked the model myself to do it or if I give approval at the start of a session in my initial prompt that should be allowed as well without needing to have an extra permission ask card. Basically how now when I explicitly ask for a round table it then go to ask me if it has permission to kick off the round table
- **Operator (verbatim, 2026-12-23; answer to "when would you look over at the display, and what would you want to know in the first couple of seconds?"):**
  > I would basically want to see what agents are actively working in what folders and possibly have some kind of visual indicator or animation or something that indicates when a session needs me to answer something or is done and waiting for the next message, etc. But I'm also thinking of this as an overall visual display for the Bridge app so when I'm running a round table with claude code and codex for example I can see them working together and passing back and forth the round table might just be a specific version of this happening or if I for example tell claude to have GLM 5.3 do the research on this task through Vibe then I would see how claude is now delegating to GLM. 
  >
  > Basically just a visual overview of what is currently happening in the Bridge app is what I have in my head. Like translating what is happening in Bride to a visual display format. I've seen some "factory" looking 2D/3D "worlds" that gave me inspiration for our Star Wars "Starship Bridge" design inspiration
- **Operator (verbatim, 2026-12-23; answer to the choice of mockups, to "when you ask for a model in your own words, how long does that count?", and to "should the first version include web research?"):**
  > actually it's fine I get the idea without needing the full animation. 
  >
  > I'm good to start with the combined deck of your ship with Astra's robots but I want to make sure that we leave room for customizability in the future if I want a different asset instead of the robots or if I want to get a better Star Wars ship background. I could also potentially provide some pretty high fidelity top down 2d assets, I just downloaded an absolute ton of assets that I had previously bought from an artist for a different project I was working on a year or two ago. You can inspect all of them as necessary for inspiration for a new generation of mockups if needed. I can also try to get assets for the agent avatars too so they aren't the boring generic robots
  >
  > When I ask for a model in my own words it should count for the rest of the chat
  >
  > The first version should include web research
  >
  > plan is approved, you can build it in this session if that's what you think is best, you have my approval to do whatever claude checks are necessary and any checks for any of the other harness+models, you can use tokens there, I'm not concerned about running out on Vibe or OpenCode. You can do any fixes you want you have my approval.
  >
  > I'm about to head out for 3-5 hours, is there anything else you need me to pre-approve so you can get as much done without me and I can come back to some amazing progress and work done?
  >
  > yes, you can plan and build the 2D deck while I'm away
- **Operator (verbatim, 2026-12-24, the prompt for the next step):**
  > Take the next step of ON-039 in Bridge (C:\dev\bridge): helpers that do work, not only answer questions.
  >
  > First file two Vikunja Dev tasks with the vikunja-tasks skill. File "Bridge: helpers that do the work" and claim it. File "Bridge: the deck in 3D" and leave it unclaimed for a later session. Both continue task 402, which is closed but still holds my brain dump word for word.
  >
  > Read AGENTS.md, then ON-039, ON-040 and ON-041 in docs/notes/operator-notes.md, then docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md in full. What it calls "later step" or "Work" is this session's subject. The first step is planned in docs/superpowers/plans/2026-12-23-bridge-helpers-ask.md and built in bridge/helpers.py, bridge/helper_words.py and bridge/toolserver.py.
  >
  > Still missing:
  > - helpers that edit files and run commands, never with more rights than the chat that asked
  > - chats other than Claude's asking for help
  > - long work that comes back as a message, so the chat doesn't have to wait
  > - one helper for the rest of a chat, as in "use DeepSeek V4.1 Flash through opencode to do all the work in this session"
  >
  > How to go about it:
  > 1. Measure first whether helpers save Claude usage. Ask me for three real research tasks, or suggest three from my open Dev tasks. Run each with and without a helper, and compare Claude usage, time and quality. If it isn't worth it, tell me plainly before going on.
  > 2. Settle the questions the design leaves open for this step, with small live tests in a scratch repo.
  > 3. Bring me the realistic options, your recommendation and your questions, one at a time. Push back where you think I'm wrong.
  > 4. Write the detailed plan, and don't build until I approve it.
  > 5. Build in a worktree, tests first, with a fresh reviewer at the end. Ask me before pushing and before closing the task.
  >
  > Use Vibe and opencode freely. Apart from the comparison in step 1, keep Claude checks small and ask before anything bigger. Leave out the window's engine restart (task 496) and 3D.
- **Operator (verbatim, 2026-12-24; answer to the four tasks proposed for the comparison, Vikunja 474, 498, 488 to 490 and a small change from Bridge's history, with GPT 6.3 Astra as the blind grader and a guess of $30 to $50 at list price):**
  > that plan sounds good, you have my approval to proceed with all four with Astra as the grader and you can use $30-$50 that is not an issue at all, you can even go up to $100 if necessary and I could potentially approve more spend than that if you truly need it
- **Operator (verbatim, 2026-12-24; on how to count the usage in the comparison):**
  > ok, we might have to also consider how much these sessions are draining the plan instead of the dollar cost because if a deepseek session uses $2 in theoretical tokens but only $0.07 of the Go plan that is something to consider when comparing the savings against claude for everything
- **Operator (verbatim, 2026-12-24; on the result of the comparison and a smaller version: Claude hands coding work to models through opencode, the cheap way is built into Bridge, other chats than Claude's come later. The "go" is to that and to the plan for the cheap way):**
  > I'm good for you to go on with this smaller version but this also sounds like a success to me because we can now have claude call other models when it isn't a task that requires frontier intelligence. I understand that it can be inefficent token usage to have claude give a task to a different model and then still read all of the output into context so not sure if we can come up with our own way to handle that or if that is what you are talking about with the specific way to build into Bridge for how to do the cheap way to hand over.
  >
  > Read and understand and respond to what I have said here before starting more work
  >
  > go
- **Operator (verbatim, 2026-12-24; answer to "who decides that a task doesn't need a frontier model?", where the recommendation was: Claude, once a setting for new chats is turned on, off until then; the operator's own words always win):**
  > go with your recommendation
- **Operator (verbatim, 2026-12-24; answer to "should Bridge refuse what reaches beyond a worker's folder, or ask you each time?", where the recommendation was to refuse, told that a rule on a command's text stops accidents and is no wall):**
  > go with your recommendation
- **Operator (verbatim, 2026-12-24; on the plan for helpers that do work, which had asked whether to build it as planned in a worktree with small live checks for about $1.50 of Claude, and still to ask before the final $8 measurement, before pushing and before closing task 498):**
  > that all sounds good to me, so you want to build it now in this session or would it be better to have you wrap up here and give me a prompt to feed to a fresh session? And do we have the visualization aspect ready for this as well to get our Deck showing all the agents that are working correctly?
- **Operator (verbatim, 2026-12-24; on adding a review by GLM 5.3 to the plan as an option that stays off until it is turned on):**
  > yes you can add GLM review to the plan as an option. What is this overall plan? Are you prescribing the exact flow of how the offload from claude works or is this just generally related to how I can tell claude to say "use Deepseek for X" or "use GLM for Y"? Do we need to update the prompt that I'm going to paste to the next fresh session before we end this session here?
- **Operator (verbatim, 2026-12-24, the prompt for building the second step, and for ON-042):**
  > Build the next step of ON-039 in Bridge (C:\dev\bridge): helpers that do the work. I approved the plan on 2026-12-24, including the review by a second model as an option. Afterwards, look into ON-042: opencode shows no real use in the statusline.
  >
  > Take Vikunja Dev task 498 with the vikunja-tasks skill.
  >
  > Read AGENTS.md, then ON-039 and ON-042 in docs/notes/operator-notes.md, then the sections "Work: the smaller version (2026-12-24)" and "Measured (2026-12-24)" in docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md, then docs/superpowers/plans/2026-12-24-bridge-helpers-work.md in full.
  >
  > Build all ten tasks in order, in a worktree, tests first, with a local commit after each task. Go through without stopping, unless a live check contradicts the design or something in the plan can't work as written. In that case tell me before you build around it.
  >
  > The Deck has to show the worker, and the reviewer if there is one, correctly the whole time they are on a piece of work. Show me a screenshot of that at the end.
  >
  > When everything is built, have a fresh reviewer read the whole branch, as Task 10 says. Fix what it finds, each with a test that failed first.
  >
  > Then investigate ON-042. The statusline only says "opencode: $0.00 Go", while Claude, Codex and Vibe show how much of their plan is used. I want to see the same for opencode: real use and percentages. Check first whether opencode offers a live meter for the Go plan. If not, work it out from opencode's own history on this PC, which Bridge may only read, and keep it cheap on CPU and RAM. Show me what the line would say and what you recommend, and build it after my yes.
  >
  > Use opencode and Vibe freely, and about $1.50 of Claude for the small live checks in Task 10. Ask me before the $8 measurement in Task 10, before merging into main (my running Bridge serves its page from that folder), before pushing, and before closing the task.
  >
  > Leave out the Deck in 3D (task 497) and the window's engine restart (task 496).
- **Operator (verbatim, 2026-12-25; answer to five questions: 1. may Bridge read the Go key from opencode's login file, and the opencode line be built on this branch; 2. may the measurement run, for about $8 of Claude at list price and a quarter of a 5-hour Codex window; 3. may the branch be merged into main on this PC; 4. may main be pushed to GitHub; 5. may Vikunja task 498 be closed once all of that is done):**
  > 1. yes
  > 2. yes
  > 3. yes
  > 4. yes
  > 5. yes as long as that is truly everything done for that task
- **Operator (verbatim, 2026-12-25; answer to "Do you want me to file 'Chats other than Claude's can ask for help' as its own task in Vikunja Dev and then close task 498?"):**
  > yes, file the new task if we still need that to be built, then you close 498 and we are good to end this session here and I restart Bridge?
- **Operator (verbatim, earlier text of the same request, 2026-12-06; the task's title, its description, then two comments):**
  > Look into getting github repo set up for specific logic to have claude code be main orchestrator for other services like Codex, OpenCode, Mistral, local ai through our llm tool, etc.
  >
  > The main overall goal for this is to start to reduce claude usage on things that don’t fully require claude like the day-to-day programming and research tasks and instead save the claude usage for the stuff that the frontier models like opus 5.5 and fable 5.2 are best at like the high level planning and seeing the big picture and taking my brain dumps and consolidating into actual roadmaps and vision and other docs and doing brainstorming sessions, etc.
  >
  > I’m hoping this will become easier once we have the logic in place from setting up the second tile of the everything-razor app to then have it be much easier to spin up an opencode/mistral session from any machine and any folder just like what would be needed for claude to spin up opencode/mistral sessions to do subagent type work
  >
  > In my head this will probably be some kind of claude skill since in my head at least to start I would always have a high level claude model like opus/fable being the main orchestrator/director session that is the one spinning up the other models to do work for it to spend the bulk of the tokens there and the high level claude models just do the top level stuff like the big picture thinking/planning and verification a stuff that the other models aren’t as good at. But also if this ends up working very well for us I wouldn’t mind us keeping it pretty general to the point where we could port the skill to other models/harnesses other than opus/fable in claude code so hypothetically I could have a GLM 5.3 model running through Mistral being the main orchestrator and calling DeepSeek v4.1 Flash through OpenCode as the worker/subagents, but that is definitely a super stretch goal.
  > If we want to keep it basic to start the design can initially just be:
  > Main Orchestrator: Opus 5.5/Fable 5.2 in Claude Code
  > Worker 1: GLM 5.3 through Mistral
  > Worker 2: DeepSeek v4.1 Flash through OpenCode
  > And i have other ideas in my head like setting up a sort of classification system where when claude/the orchestrator is getting ready to delegate a task it determines the effort/difficulty/token estimate/etc about the task and that could help to inform which model/platform the task gets delegated to.
  >
  > Also not sure if it would be possible to set up some kind of dashboard for token spend/usage across the different platforms like opencode/mistral/codex/local
- **Agent notes:**
  - The brain dump and the earlier text come from the operator's Vikunja Dev task 402. The brain dump wins over any summary of it.
  - Overlaps with roadmap Stage 3 (live view of workers and round tables) and Stage 4 (cross-harness subagents), and with ON-038 (local models as a harness).
  - 2026-12-23: draft design `docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md`, round table `round-table/2026-12-23-helpers-and-live-view-design/` (three review rounds with GPT 6.3 Astra, closed
    with the operator's decisions), mockups `mockups/2026-12-23-deck/`. Plan for the first step, a Claude chat that asks models on Vibe and opencode: `docs/superpowers/plans/2026-12-23-bridge-helpers-ask.md`, approved by
    the operator the same day (above).
  - 2026-12-23: **the first step is built and tried with the real harnesses** (results in the design under "The first step, live"). Not built yet: helpers that edit files, other harnesses as the one that asks, a standing helper for a whole
    chat, 3D. Asked of the operator when they are back: three real research tasks to compare with and without a helper.
  - 2026-12-23: **the 2D deck is built** (plan `docs/superpowers/plans/2026-12-23-bridge-deck.md`; what differs from the design is there under "The deck, as built"). It can wear a look of the operator's own: another ship, other figures (`docs/looks.md`). A first
    one from the pictures they bought lies in Bridge's data folder on their PC and is not chosen. Not seen by the operator yet.
  - 2026-12-24: Vikunja task 402 is closed on the operator's word. What this note asks for and is not built yet stays open here: helpers that edit files, other harnesses as the one that asks, a standing helper for a whole chat, and 3D.
  - 2026-12-24: the next step, helpers that do work, is Vikunja task 498; the deck in 3D is task 497, for a later session. The order the operator set is in their prompt above: measure first, no building before the plan is approved.
  - 2026-12-24: measured, and the smaller version chosen: Claude chats hand coding work to models on opencode. Design "Work: the smaller version (2026-12-24)", plan `docs/superpowers/plans/2026-12-24-bridge-helpers-work.md`, approved with the words above, not built yet. The Deck shows such a worker already, but for a moment between two rounds as "Done"; that is in the plan (Task 9). A review by a second model came into the plan as an option the same evening (Task 8).
  - 2026-12-24: **the second step is built**: a Claude chat in Auto hands coding work to a model on opencode, by your words, on a card, or by a setting for new chats; a second model can review the work first; the Deck shows chat, worker and reviewer. Tried with the real harnesses, read by a fresh reviewer, and everything it found is fixed but for one small thing; results, and the calls made while building, are in the design ("Built, and tried live (2026-12-24)" and "Calls made while building").
  - 2026-12-25: **measured again, as built,** on another change from Bridge's history, twice each way. The saving holds but is smaller (half of Claude's usage; on the larger first task it was two thirds), and the quality holds only in part: all original tests pass, but Claude's own code was graded 17 of 20 against 13. Hand over large pieces with a clear plan. Details in the design under "Measured again, as built (2026-12-25)".
  - 2026-12-25: merged into main on the operator's yes, together with ON-042.
  - 2026-12-25: Vikunja task 498 is closed on the operator's word.
  - Still open here: chats other than Claude's asking for help (task 502), which the operator moved to later on 2026-12-24, and the deck in 3D (task 497).

### ON-040 — The Bridge window was dead after Remote Desktop
- **Captured:** 2026-12-23
- **Status:** `done`
- **Operator (verbatim):**
  > The Bridge app appears to have crashed, maybe from some remote desktop issue, did anything get lost and do you need to investigate that?
- **Agent notes:**
  - Nothing that had been sent or answered was lost. Bridge itself had not crashed: only its window's engine had, 20 seconds after Remote Desktop disconnected, and Bridge tried only once to start another one. The chats ran on behind the dead window.
    What was typed and not sent at that moment would have been lost.
  - The whole story, how to bring it about, and what was changed: `docs/troubleshooting/webview2-crashes.md`, "The window stays dead after Remote Desktop disconnects". In short: Bridge goes on trying and says so in the window, unsent text is
    kept, and there is only one Bridge for one data folder: starting it again shows the window that is open, or waits for one that is still closing.
  - A fresh reviewer read the first version of this and found eleven things, among them a lock that was let go too early and a text that could end up in two boxes. All of them were changed, each with a test.
  - Found on the way: the design of ON-039 said that the window had repaired itself that afternoon. It had not; corrected there.
  - Whether Bridge should give its window a fresh engine by itself when Remote Desktop connects again and the graphics chip was lost: later, see ON-041.

### ON-041 — A fresh engine for the window when Remote Desktop reconnects
- **Captured:** 2026-12-24
- **Status:** `open`
- **Operator (verbatim):**
  > maybe just file a future task to do the automatic restart of the window's engine. So is Task 402 completely closed and ready to go and you merge and push and I restart Bridge?
- **Agent notes:**
  - Filed as Vikunja Dev task 496, for later. Proposed after ON-040: connecting or disconnecting Remote Desktop usually ends the window's graphics process, and after several times the engine gives up. A fresh engine on reconnecting would bring the
    graphics chip back and make a dead window rarer. The page loads anew then; unsent text survives that since ON-040, but not attached files and pictures.
  - To design first: when the chip counts as lost, how long to wait after connecting, and what to do while something would be lost by the reload. What is known so far is in `docs/troubleshooting/webview2-crashes.md` and in the design of ON-039 under
    "Keeping the graphics chip".
  - 2026-12-25: built together with ON-045, which has the cause and what was decided. Open until the operator has seen it work after going from one computer to another; task 496 can be closed then.

### ON-042 — opencode in the statusline shows no real use

- **Captured:** 2026-12-24
- **Status:** `done`
- **Operator (verbatim, 2026-12-24):**
  > Another thing I think we might need to add to the prompt for the next session is to investigate the display for opencode in the statusline of Bridge because it currently just shows 0 dollars and no usage % or anything. I can attach a screenshot for you to see and then when you are ready give me the full updated prompt.
- **Operator (verbatim, 2026-12-24, from the prompt for the next session, in full in ON-039):**
  > Then investigate ON-042. The statusline only says "opencode: $0.00 Go", while Claude, Codex and Vibe show how much of their plan is used. I want to see the same for opencode: real use and percentages. Check first whether opencode offers a live meter for the Go plan. If not, work it out from opencode's own history on this PC, which Bridge may only read, and keep it cheap on CPU and RAM. Show me what the line would say and what you recommend, and build it after my yes.
- **Operator (verbatim, 2026-12-25; answer to "Let Bridge read the Go key from opencode's login file, and build the opencode line on this branch", told that Bridge would only read the key, send it only to opencode and never save or log it):**
  > 1. yes
- **Attachment:** `docs/notes/attachments/local-ON-042-opencode-in-the-statusline.png` (private: it shows the operator's use). The line reads "opencode: $0.00 Go", while Claude and Codex show "5h" and "7d" in percent and Vibe the month.
- **Agent notes:**
  - 2026-12-24, looked at but not worked on: the number is right for what it counts, which is only opencode turns that ran in the operator's own Bridge this month (`ledger.range_totals(..., harness="opencode", with_quota=True)` in `server.py`), and there are none. All opencode use of that day ran in test copies with ledgers of their own.
  - opencode keeps its whole history on this PC in `~/.local/share/opencode/opencode.db` (SQLite, 157 MB; table `message`: `time_created` in ms, `data` as JSON with `role`, `providerID`, `modelID`, `cost`). Read-only, it gave for December: GLM-5.3 $4.38 and DeepSeek V4.1 Flash $1.79, all of it on `opencode-go`. That covers helpers, terminal use and tests on this PC, but no other PC. Codex is counted from its own logs in the same way (ON-032), so that nothing is counted twice.
  - For a percentage: the Go plan gives each model an allowance of its own for the month (on 2026-12-24 $100 for DeepSeek V4.1 Flash, $200 for GLM-5.3, $15 for GLM-5.4, $60 for Kimi K3.1 Pro), of which a fifth may go in five hours and half in a week. They change; check the plan's page again.
  - Not known (answered below): whether opencode offers a live meter for the plan, as Claude, Codex and Vibe do. Its program names a `GoUsageLimitError` with the limit's name and a retry time, which comes only once a limit is reached. Look for a meter first, and mind the cost of reading a large database often (ON-035).
  - 2026-12-24, looked into: **opencode has an official meter for the Go plan.** `GET https://opencode.ai/inference/go/v1/usage` with the Go key as `Authorization: Bearer` (https://opencode.ai/docs/go/, "Usage") answers with `rolling` (5 hours), `weekly` and `monthly`, each with `status`, `percent` (whole, 0 to 100) and `resetsAt`. It counts the whole account, other PCs included. Without a key it answers 401 in 0.3 s (tried). With one it was not tried: the key lies in opencode's login file (`~/.local/share/opencode/auth.json`), which Bridge has never read, so that needs the operator's yes. opencode 1.19.5 has no command and no message of its own for it.
  - Worked out from the history instead: 0.09 s and 0.05 s of processor time for 35 days. It gives the dollars exactly, as opencode wrote them down. The percentages are only as good as a table of allowances kept by hand, and it knows neither other PCs nor the day the plan's month begins.
  - How to read the history without leaving a trace (tried on a database of its own): while opencode is closed, with `mode=ro&immutable=1`, because a plain read-only connection creates `-shm` and `-wal` beside it and leaves them there. While opencode runs, those files exist, and only plain `mode=ro` sees the newest turns.
  - Bridge's own ledger is not enough for the dollars: it knows only turns inside this Bridge, and the first turn after a resume has no cost there (operator ruling of 2026-12-20), which is every new piece of a standing worker.
  - Proposed: percentages from the meter, dollars from the history, in the same form as the others: `opencode: 5h N% used · 7d N% used · month N% used · ~$N`. Not built; waits for the operator's yes.
  - 2026-12-25, **built** after that yes (`bridge/opencode_limits.py`), and seen in the real window with the real meter. The line reads as proposed. Bridge asks the meter about every half hour, within five minutes after a limit has begun anew, and only while a window is open: one request of 0.3 s. The key is read from the login file just before each request, sent only there, and never kept or logged; a redirect is not followed. The history is read when the page asks for its numbers and it can have changed: 0.02 to 0.1 s.
  - What it says when something is missing: without the key only the dollars; while the meter does not answer the last percentages, with their time in the tooltip (three quick tries, then every half hour); with a history it cannot read a dash, never a zero. Requests that were interrupted are not in the dollars, because opencode writes down no use for them; the percentages have them.
  - The first turn of an opencode chat after a resume still has no cost in Bridge's own ledger (ruling of 2026-12-20), so the Usage tab can show less than the statusline. Such a turn on a Go model no longer counts as unknown money in "today" and in the Usage tab's total: it is plan use, as with Codex and Vibe.
  - GLM 5.3 read the change, because it handles the key. It found nothing wrong with that, and three other faults, each fixed with a test that failed first: after a logout the old percentages would have stayed as if they were live, offline Bridge would have asked every five minutes without end, and the Usage tab still counted those turns as unknown money.

### ON-043 — Bridge takes more than 5 seconds to start

- **Captured:** 2026-12-25
- **Status:** `done`
- **Operator (verbatim):**
  > # Investigate Bridge's 5+ second startup time
  >
  > Also possibly tie into Vikunja task 501 to make Bridge as optimized as possible
- **Operator (verbatim, 2026-12-25; answer to "Want me to merge `2026-12-25-bridge-startup` into `main` and push it to GitHub?"):**
  > yes merge and push and then are we good to end this session here and I restart Bridge? Do you have a recommendation for what to do with the task? Should we leave it open for other projects I might have to potentially be optimized or did you already get all of the info out of it and save it to memory or something?
- **Agent notes:**
  - Vikunja Dev task 501 ("Can we run this on Bridge?") is a link to a reel. Its method: profile first, make a ranked list of the bottlenecks from the profile, and measure every change before and after.
  - Merged into main on the operator's yes, 2026-12-25. Measured with a copy of the operator's data (37 chats, 80 MB), the fake adapter and a hidden desktop, main and branch in turn, median of three:
    from the launch to a page that can be used 4.19 s before and 1.89 s after; closing 11.5 s and 1.5 s. A real start adds about 0.3 s for `uvw run`. The operator's own start with the real harnesses was not measured after the change.
  - Where the time went, and what was done:
    1. 1.4 s: every line of every chat was taken apart, twice, for four facts that stand at its ends. Opening a log now looks at its end; all of it is looked at, and mended as before, when it is first read or written.
    2. 1.0 s: the Claude SDK loads an MCP server with it. It is loaded with the first chat or limits lookup, in a thread (`bridge/adapters/claude_front.py`).
    3. 0.4 s: git ran for every folder while .NET was loading. That, the Codex import and the limits lookups wait until the page has been there for 1.5 s (`QUIET_SECONDS`).
    4. After the start, and up to once a minute: the month's dollars came from reading all of the month's Claude transcripts again, 1.8 GB and 11 s of processor time. Closing waited for that, and a new start waits for the closing.
       What each file adds is kept now (`claude_spend.sqlite`), 0.2 s a time; the totals were the same to the last digit. The first start after the update reads the month once, about 7 s in the background.
  - Tried and left out: opening the window before Bridge's service is loaded (the window comes 0.5 s sooner, the page does not), and loading .NET beside Python's imports. The second gains about 0.15 s (1.99 s to 1.83 s, median of five in turn),
    not the 0.6 s that .NET takes, as both need Python's lock. It would need a small module of its own in front of `bridge.app` as the entry point.
  - What is left of the 1.9 s: Python's imports 0.6 s, .NET 0.6 s, WebView2's start 0.3 s, the page 0.2 s.

### ON-044 — Add Linux support for Bridge

- **Captured:** 2026-12-25
- **Status:** `open`
- **Operator (verbatim; the name of the Linux machine elided for this public repo, full text in the gitignored `attachments/local-ON-044-verbatim.md`):**
  > # Add Linux Support for Bridge
  >
  > I have a linux mint machine, … (details can be found in the katana-fleet repo), that I am planning to start to move some of my dev project work to because it is a much more powerful compute machine than this thunderhead machine.
  >
  > I'm wondering what it would take to get the Bridge app to work on the linux mint … machine so I can do Dev work there. In my head this is just a python app and I should have python on … already but not sure if we made any other windows specific stuff that would need to be changed on linux and if this would need to be a bigger change where we have some kind of installer or package or versioning to make sure that any changes that are made to one version either windows or linux also works on the other version and makes it there. Also not sure if we would need to have better setup instructions for each harness+model combo because I'm pretty sure I have codex already on … but I don't think I have any opencode stuff so that would need to get added and then if we add codex or mistralVibe to Bridge in the future we would need to make sure that it works on both this windows thunderhead machine and the linux mint … machine.
  >
  > Also will need to consider how to keep usage synced between my personal accounts that are logged in on both this thunderhead machine and the linux … machine (claude, codex, opencode, mistral). Also it would be great if we can just copy the credential and env files from this machine so I don't have to do a bunch of setup in the admin consoles for each of my subscriptions again.
  >
  > I can answer any questions that come up during your investigation
- **Operator (verbatim, 2026-12-25; the name of the Linux machine elided. Answer to the two ways offered: A, Bridge with its own window on the Linux machine, each machine with its own chats; B, the window here showing both machines. The design sent with A: one codebase tested on both systems on every push, a notice and one click for updates, a setup check, combined dollars, opencode's key and settings copied, and two project rules changed, "Windows only" and the dependency list):**
  > I'm good to start with A and have B be the "second phase" if you will. Like at a basic level I would just want to be able to launch Bridge on my linux computer the same way I currently do from the Windows computer, and it is fine if the chats are not synced across and it's just sessions I start on the linux machine run on folders on the linux machine and vice versa for windows. And then second it would definitely be nice to have it synced between machines so I could theoretically be on this thunderhead windows machine and have Bridge launch the sessions and do the work on the linux machine which has better specs than this Windows machine (… is the intended target)
- **Operator (verbatim, 2026-12-25, in the evening, to the design and the plan):**
  > you have my approval to do everything you need to get this built and tested and deployed, etc. I'm getting ready to go to bed so is there anything you need me to pre-approve now so you can continue to work through the night and get as much done as possible before I wake up tomorrow morning?
- **Operator (verbatim, 2026-12-26, in the morning; the names of the Linux machine and of a private project elided):**
  > Ran vibe setup
  > added … and ran a session there
  > Off the top of my head I plan to work on katana-fleet, bridge, everything-razor, …, and thunderhead and probably more to come. I'm thinking about trying to shift as much of my dev work to … as possible because it is much more powerful than this thunderhead machine
- **Operator (verbatim, 2026-12-26, in the first session on the Linux machine):**
  > Also note under ON-044 that running chats from one computer on another waits until I ask for it.
- **Agent notes:**
  - 2026-12-26: **the second phase (B, chats that one computer runs on the other) waits until the operator asks for it** (above). Nothing is planned or built for it before that.
  - 2026-12-26: the operator said yes to fixing the drawing cost (below) as a change of its own, with this condition (ON-047, point 7): "I definitely want to make sure we can keep the Deck working in low quality and high quality mode on both linux and windows". The Deck has its 2D view today; 3D is Vikunja task 497. So the fix
    touches neither the Deck nor how the window is drawn, only the page's own animations.
  - 2026-12-26: **the drawing cost is fixed** (`ff00ea6`, merged the same evening on the operator's word: "Good work on improving the drawing compute usage on linux"). On Linux what turns or pulses moves in eight steps a turn, and what is as wide as a pane stands still at its brightest: the line on a pane at work, and the glow of one that waits.
    One chat at work: 104 to 20 % of a core; one that waits: 296 to 17 %; five at once: 118 to 50 % and 407 to 42 %. Windows is as it was, and a test keeps both that way. The Deck, looked at and tested on both systems: it works still and moving. On Linux it stands still by itself and costs
    nothing, because the window has no graphics card; moving it there would cost 35 % of a core calm and 80 % while something is passed (57 and 123 % in a maximized window). **For 3D (task 497):** that window has no WebGL at all, neither 1 nor 2, so 3D cannot run in it as it is drawn today. It would
    need a window whose graphics may fail without ending Bridge, in a process of its own for instance. The operator, 2026-12-26: "we can keep Deck as 2D for now" (ON-047).
  - 2026-12-26, seen in the first session on the Linux machine: the window's animations are drawn in software there, 60 times a second, and cost far more than the 36 % of one core measured while it was built. In the operator's own window (maximized,
    1920x1008, the machine busy with other work) 118 % of a core while one chat worked, 80 of them in the engine's compositor thread. In a sandbox of 1360x860: 114 to 123 % while a chat works, 353 to 361 % while one waits for the operator (the glow around the pane and the rows),
    5 % when nothing moves. Tried there with styles only: spinners in 8 steps a turn and the two sweeping lines still, 23 %; the pulses in the sidebar in 4 steps and the pane's border still, 24 %.
  - 2026-12-26, 07:10: the operator has pulled `main` on the Windows PC and runs it. On their word the agent entered the Linux machine's address in Bridge's settings there, so usage is counted together from now on.
  - 2026-12-26: the second part is built too (plan `docs/superpowers/plans/2026-12-26-bridge-two-computers.md`), and all of it is on `main`; what was decided on the way is in `docs/superpowers/plans/2026-12-26-bridge-linux-decisions.md`. `uv run bridge --check` says what a computer has and lacks, with the command for it. In **Settings → Computers**, both off until the operator turns them on:
    "Tell me about newer versions" offers a version of `main` whose tests passed on both systems and installs it with one click; the other computer's ssh address counts the usage of both together. The answers to the operator's other questions are in the README: which sign-ins
    may be copied, and how to set up a second machine. Copied were opencode's key and settings; a project's `.env` goes along when that project moves. Left for the operator: Vibe's sign-in there, the pinned icon, coming back over NoMachine, and the two settings.
    The second phase (B, chats on the Linux machine from the window here) is not begun and needs a design of its own; section 12 of the design says what it can build on. The note stays open for it.
  - 2026-12-26: the first part is built. On the Linux machine Bridge opens from the Mint menu and runs Claude Code, Codex and opencode, with helpers and workers; Vibe is installed and waits for the operator's sign-in (`vibe --setup`). What was
    tried live, with versions, is in the design's acceptance table, and every push is tested on both systems (`.github/workflows/tests.yml`).
  - 2026-12-25: design `docs/superpowers/specs/2026-12-25-bridge-linux-design.md` and plan `docs/superpowers/plans/2026-12-25-bridge-linux.md` written; both wait for the operator's yes. A fresh agent read the design as its builder, and what it found is in both.
  - 2026-12-25, investigated; nothing built. Private details of the two machines (what is installed, sign-ins, month figures) are in the gitignored `attachments/local-ON-044-findings.md`.
  - Bridge does not start on Linux today: `bridge/flash.py`, `bridge/one_bridge.py` and the Windows structures in `bridge/app.py` fail while they are imported. Tried in a throwaway Ubuntu 24.04 container at `705048e` (Python 3.12):
    unchanged, 2,039 unit tests pass, 605 fail and 12 files do not load. With quick stand-ins for the Windows-only parts and Node 24 the real window opens with the fake adapter and the page's tests pass.
  - What needs a Linux side of its own: ending a chat's processes (job objects), one Bridge per data folder, the taskbar flash, the data folder, file links and openers, the shortcut, the WebView2 guard, and the test kit's hidden desktop.
  - `bridge/worker_rules.py` breaks on Linux at one Windows-only file attribute (about 390 of the failures). It also ignores upper and lower case and refuses every absolute Linux path, so it needs Linux rules and tests of its own, not only that line.
  - Codex 0.179.0 and opencode 1.19.5 answer the same protocol on Linux. Codex answers `windowsSandbox/readiness` with `notConfigured` there, so Bridge would refuse every mode in which Codex writes.
  - Window engines, both tried with pywebview 6.2.1: Qt WebEngine (Chromium 140, from PyPI, has the debugging port that the real-window tests need) and GTK WebKit 2.52 (from the system, has none).
  - The plan percentages are for the whole account already. The dollars and the Usage tab are per machine.

### ON-045 — The window is broken after connecting from the phone

- **Captured:** 2026-12-25
- **Status:** `open`
- **Operator (verbatim):**
  > The Bridge display seems to have issues every time i remote in to this machine from my Razor app (everything-razor repo). ive relaunched now so you can continue the linux work here but it would also be nice if you can figure out whatbis going wrong here too or file as a follow up task if you don't want to fix it now
- **Operator (verbatim, 2026-12-26, in the morning):**
  > I just had to restart Bridge when I woke up this morning because we got hit with the visual issue again.
- **Operator (verbatim, 2026-12-26, to the proposal to restart the PC, the first of the three things in task 504):**
  > I'm not restarting this thunderhead machine
- **Agent notes:**
  - 2026-12-26: the window that was broken belonged to a Bridge that had been running since 2026-12-25 12:22, from before the fix (`04b1ae0` at 12:43, `d5ea3a3` at 13:05), so this says nothing about the fix. `dwm.exe` crashed at 21:23:10, three seconds after a disconnect,
    and the window's graphics process again at the next connect, at 07:00:00. The Bridge that was started at 07:00:35 is the operator's first one with the fix.
  - Cause, from Windows' own logs: its window manager (`dwm.exe`) crashes with `0xe0464645` at some Remote Desktop disconnects, and once more at the next connect. All 32 recorded failures of Bridge's window since 2026-12-21 came within 27 seconds after such a crash, none without one.
    The phone is not the cause: all 7 crashes since 2026-12-19 came when the operator's main PC disconnected (29 times), none when the phone (10) or the work laptop (5) did. The phone is only where it is seen.
  - Fixed in Bridge on 2026-12-25 (ON-041): some seconds after somebody connects, a window that lost its graphics gets a fresh engine by itself. The page loads anew, the chats go on, unsent text is kept. If a new page would lose something, such as an attached picture, a bar above the page says so and has a button.
    Story, limits and what was measured: `docs/troubleshooting/webview2-crashes.md`, last section.
  - Not shown yet: that this cures the window after a real crash of `dwm.exe`, which cannot be brought about at will. So this stays open until the operator has seen it work.
  - What is left is Windows' part, `dwm.exe` itself. Filed as Vikunja Dev task 504: restart the PC, a newer graphics driver, or a Windows policy, each only on the operator's word.

### ON-046 — A chat on Windows gets Bridge's own Python

- **Captured:** 2026-12-26
- **Status:** `done`
- **Operator (verbatim, to two offers of the agent: to copy what git does not carry to the Linux machine, and to let chats on the Windows PC use the operator's own Python, as on Linux):**
  > do the first 2
- **Agent notes:**
  - Found by the agent while Bridge learned Linux (ON-044). `uv run` puts Bridge's own `.venv` first on the PATH and names it in `VIRTUAL_ENV`, and Bridge passed both on to its chats. There `import requests` failed although the operator's Python has it, and `uv pip install` would have installed into Bridge.
  - Fixed in `bridge/app.py` (`_forget_venv`), the same code on both systems. Test: `tests/test_app.py::test_a_chat_does_not_get_bridges_own_python`. Tried live on the Windows PC with a chat of DeepSeek V4.1 Flash through opencode: its shell finds Python 3.14 with the operator's packages.
  - The copies were made the same day: the operator's private notes, files of another project, and Claude's own notes about all projects. The operator's further wishes for the move to the Linux machine are in the gitignored `attachments/local-ON-044-verbatim.md`.

### ON-047 — Tasks from Vikunja and other sources in the backlog

- **Captured:** 2026-12-26
- **Status:** `open`
- **Operator (verbatim, the backlog item and the prompt for this work):**
  > # Investigate Potential Ways to Integrate Vikunja Directly into the Bridge Backlog
  >
  > I'm wondering if we could start to add a way to integrate other sources into the backlog. For my personal it would come from Vikunja but I want make sure the design is flexible/general enough that if I want to add direct Jira integration on my work Bridge app that it will be easy to slot Jira in instead of Vikunja or any other task source that may come up in the future.
  >
  > I'm not sure exactly how I'd want it to tie in, but I can imagine something where it either loads new Vikunja tasks into some kind of queue that I then triage myself for what folder/project they should be under or if it's something where we start to split Vikunja up more instead of just the top level Dev project with a small number of sub projects, or maybe even add some tagging system in Vikunja where when I create a task there I can add the tag of what folder it is related to, if any.
  >
  > Jira could be similar where it checks if I have any new tasks/tickets/bugs/etc assigned to me in my specific projects and then I triage them and assign them to the appropriate folder, but we don't have to worry about the specifics of Jira for now since that will be Work only.
  >
  >
  > Also not sure if we could have this be a two way communication so if I create tasks in the Backlog in Bridge that they can uploaded to Vikunja as well. Not sure if we would definitely need to have some sort of tagging or folder or project classification system for that
  >
  >
  > This is also the first real Bridge session on this Linux machine, so tell me about anything in Bridge that looks or works wrong here.
  >
  > Read first:
  > - AGENTS.md, and ON-014 and ON-044 in docs/notes/operator-notes.md
  > - docs/notes/local-vikunja.md: what is already known about Bridge's backlog and my Vikunja. It's private, so keep its details out of tracked files.
  > - docs/superpowers/specs/2026-12-15-bridge-backlog-design.md
  >
  > Check that Vikunja lets you in from here (vk.py doctor). If it doesn't, stop and tell me.
  >
  > First investigate, don't build yet. My Vikunja tasks are real, so only read them. Then send me one message with:
  > 1. how tasks could come into Bridge and how I'd sort them into folders, with your recommendation
  > 2. what should go back to Vikunja, and what happens when both sides changed
  > 3. how Jira or another source could fit in later, without designing Jira now
  > 4. every approval you need from me, including the key Bridge would use and any change to AGENTS.md
  >
  > After my yes: design, plan, then build test-first in a separate worktree and try it on both computers. Don't merge or push until I say so.
  >
  > Also note under ON-044 that running chats from one computer on another waits until I ask for it.
- **Operator (verbatim, 2026-12-26, to the proposal, before any yes to it):**
  > before you continue with this plan I want to consider the flow further. When I was mainly working on the thunderhead machine I would pretty commonly start a session in the katana-fleet repo and have it "triage"/"burn down" the open tasks/Vikunja Backlog and understand what each task was asking and then do some initial investigation to determine what repo would be best to start a session to work on that task in and also sometimes combining tasks or closing tasks an giving me prompts to feed to fresh session to work on the tasks, you should be able to look at the past sessions in the katana-fleet repo to see these "triage"/"burn down" sessions. I'm wondering if it might make sense to create an "agent" or set of skills that lives in Bridge and is specific to this "triage"/"burn down" process so I could start up this agent and it would know about all of my different projects and services and fleet machines, etc. and it would be able to triage the open tasks and suggest where to work on the tasks and even potentially with what model and effort, etc. What do you think about that? Also I definitely want you to run a round table with gpt-6.3 astra medium on the plan and design for a second set of eyes before you bring it to me for approval. How does that sound?
- **Operator (verbatim, 2026-12-26, to the triage agent, a tag for the folder, and the round table before approval):**
  > yes the top level Dev project is the main project I add tasks to and the one that I want to triage/burn down. That design and plan sounds good but in my head this Triage "agent" would be an actual session that I can interact with and talk to about what it determines so that flow of me clicking the "triage" button in the backlog in my head would then spin up a real session in Bridge with the Triage Agent and I can watch it go through the whole triage process and talk to it and go and forth with it if there is anything that I'm unsure about or want to clarify, etc. And it would give me the prompts to launch other sessions in our nice Bridge prompt box. Is that what you were saying? If so you can go ahead and do what you need and run the round table with gpt 6.3 astra medium and once the round table is done and needs me or everything is ready for my final approval then bring it back to me. How does that sound?
- **Operator (verbatim, 2026-12-26, the approval, after the round table; a first copy of the message broke off after its third point):**
  > 1. yes to both except I'm thinking that where triage gives me a model and effort filled in I should be able to go back and forth with the Triage Agent about that and potentially change the model and effort myself if I want to
  > 2. sure, tell me when to make it and ideally just open a file for me to paste the new token into
  > 3. sure
  > 4. sure
  > 5. sure
  > 6. sure
  > 7. sure, I definitely want to make sure we can keep the Deck working in low quality and high quality mode on both linux and windows
  >
  > Also when you say "closing tasks stay as it is" is that about closing Vikunja tasks and that the session should be able to close tasks itself once something is done and I agree that it's done that it can close the task without a permission or question card?
- **Operator (verbatim, 2026-12-26, to the report on part 1 and the question whether to merge and push):**
  > I want bot-bridge to have access to all the projects including Archive in case it ever needs to Archive a task after I tell it to. I'm good to have you add the lines in the project descriptions in Vikunja. Good work on improving the drawing compute usage on linux and the other bug and we can keep Deck as 2D for now. I'm good to have you merge and push and then will I need to restart Bridge to pick up these Vikunja changes you have made? And is there anything left here that you need to give me in a prompt to feed to a fresh session or are we just good to end here now?
- **Operator (verbatim, 2026-12-26, before the start of part 2, with ten pictures):**
  > I'm also thinking about taking some inspiration for this agent from a paste I recently saw about strategies to make a good agent but some of it isn't as applicable like the interview stuff since we already know mostly of what we want this agent to do but I will attach the images here. But there are some things I do like for example because I don't want to agent to close any tasks without asking me why first and I like the idea of the extra verification as well so I'm thinking you could potentially save these images somewhere for the next session to use and maybe update the prompt or whatever you think is best based on these
- **Operator (verbatim, 2026-12-26, the prompt for ON-048 and for part 2):**
  > Two small changes to Bridge's Backlog first (ON-048), then the Triage agent: part 2 of ON-047. Part 1 (tasks from Vikunja in the Backlog) is merged and running. The design and plan of part 2 are approved.
  >
  > Read first:
  > - AGENTS.md, and ON-047 and ON-048 in docs/notes/operator-notes.md
  > - docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md, part 2 (sections 9 to 15)
  > - docs/superpowers/plans/2026-12-26-bridge-triage-agent.md, above all "Learned while part 1 was built"
  > - docs/superpowers/plans/2026-12-26-bridge-tasks-come-in-decisions.md
  > - docs/notes/local-vikunja.md: my projects and how I triage. It's private, so keep its details out of tracked files.
  > - docs/notes/attachments/local-ON-047-agent-slides/: ten slides that gave me ideas for this agent. What we take from them is already in the design (section 10) and the plan. They're somebody else's work, so never commit them.
  >
  > First, on a branch of its own, each as its own commit:
  > 1. I can leave out projects in Settings, and then they don't show in Bridge at all: not in the list, the counts, the search or a triage. I want that for Archive. bot-bridge keeps its access to it. A project that is left out doesn't count as one at the top either, so with Archive left out, Dev is the main project by itself.
  > 2. I can drag and drop the sections of the Backlog (To sort, projects, folders) into my own order, for example with Dev on top. The order is kept on this computer, also after a restart, and leaves the sidebar's order alone.
  > 3. Fix the points under "Left for later" in the decisions file, where a fix is worth it.
  > When these are tested on both computers, stop, show me what changed and ask me whether to merge and push them. Then go on with part 2.
  >
  > Then build part 2 by the plan: test-first, in a worktree of its own, with one fresh reviewer over the whole branch at the end. Fix what it finds, and try everything on both computers.
  >
  > What matters most to me in this agent:
  > - It never closes, merges or archives a task without telling me why first and getting my yes for that very task.
  > - A second agent that only judges checks its prompts and its proposals to close before I see them.
  > - When I correct it, it suggests a rule, writes it down after my yes, and follows it from then on.
  > Try all three with real Claude chats on the invented tasks, as Task 11, step 1 of the plan says.
  >
  > Already approved: the design and the plan of part 2 with the additions from the slides, the rule for AGENTS.md from the design, a throwaway Vikunja in Docker on this computer, a test copy of Bridge on Thunderhead in a folder of its own, and a few Claude chats on invented tasks. Remove both test setups afterwards.
  >
  > Limits:
  > - My Vikunja tasks are real. Only read them, and only through vk.py. Never use bot-bridge's key yourself.
  > - Don't merge or push until I say so.
  > - Part 3 (changes going back to Vikunja) isn't approved.
  >
  > When part 2 is ready, stop and tell me what you built, the test results as they were, what you decided on the way and what is left. After that we do my first real triage together in katana-fleet (Task 11, step 2 of the plan).
- **Operator (verbatim, 2026-12-26, late in the evening, while ON-048 was being built):**
  > I'm getting ready to go to bed but I want to unblock you so you can continue to work overnight and get as much done as possible. Can I pre-approve anything that I'm fine with you doing like running any round tables with gpt-6.3 astra medium whenever you need a second set of eyes on something or committing and merging in git or anything else because I'm fine with all of that
- **Operator (verbatim, 2026-12-27, to the question whether `main` is pushed):**
  > yes push to main and then you are saying I should restart Bridge and I can start to use the triage agent now?
- **Agent notes:**
  - 2026-12-26, after the operator's second message: read ten of their past triage sessions (private, on their PC) before answering. Such a session reads every open task, settles with the operator what to close or merge, hands out prompts for fresh sessions by copy and
    paste, checks what comes back and hands out the next ones. Proposed to the operator: an agent for this in Bridge, whose knowledge of projects and machines stays in their own private repositories. What it proposes for a task (folder, model, effort, prompt, what it
    waits for) stands in the backlog, closing and merging stay a conversation, and only the operator starts a chat. Also a tag with the folder's name on a task, in place of more sub-projects.
  - The operator wants a round table with gpt-6.3-astra at medium on the design and the plan **before** they are asked to approve them (above).
  - 2026-12-26: investigated, nothing built. The proposal went to the operator in the chat and waits for their yes. What is private (addresses, projects, counts) is in the gitignored `docs/notes/local-vikunja.md`.
  - Read in the source of Vikunja 2.7.0, the version in use, and not tried by writing:
    - Its newer interface (`/api/v2`) gives and takes task texts as Markdown (`format=markdown`) and converts them itself. What Markdown cannot hold, such as underlining, is lost when a text is written back that way.
    - A change of named fields (`/tasks/bulk` with `fields`) leaves the other fields alone, **but also deletes the task's assignees and reminders unless they are sent along**. 2.7.1 fixes that. So Bridge has to send them along.
    - There is no "only if nobody changed it meanwhile": Bridge has to read a task again right before it writes.
    - A key is limited by the kind of request, never to some projects. Only an account of its own keeps Bridge out of what is not shared with that account.
  - Found in Bridge: the text of a backlog item goes into the new chat as if the operator had typed it (`buildPromptFromItem`), and `helper_words.py` takes the operator's words as leave to start other models. Text from outside has to stand there as a quotation, which that rule already leaves out.
  - Found in Bridge, on both systems: the preview of a backlog item has none of the chat's styles for Markdown, so links are dark blue on black and the points of a list stand outside the box.
  - 2026-12-26, evening: design, three plans and the round table are on the local branch `task-sources` (worktree `.claude/worktrees/task-sources`), nothing built, nothing pushed. Design `docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md`;
    plans `2026-12-26-bridge-tasks-come-in.md` (part 1), `2026-12-26-bridge-triage-agent.md` (part 2), `2026-12-26-bridge-changes-go-back.md` (part 3); reviews by gpt-6.3-astra at medium in `round-table/2026-12-26-task-sources-and-triage/`, three rounds. It waits for the operator's approval, and
    for their ruling on two things that only they can accept: that closing tasks through their script is held back by an instruction only, and that a title or text changed in Vikunja in the very moment Bridge writes the same one is lost.
  - 2026-12-26, the operator's decisions (their words above): design and plans of **parts 1 and 2 approved**, with the seven points asked for (the `bot-bridge` keys, the rule for `AGENTS.md`, a throwaway Vikunja on the Linux machine, a test copy on the Windows PC, the final checks with one test task in the real Vikunja,
    and the drawing fix as a change of its own). Model and effort of an offer are open to talk: the agent offers anew, or the operator changes them at the launch. For the key a file is to be opened for them to paste it into. **Closing tasks:** the chat closes a task itself once the work is done and the operator agrees, without a
    card (asked by them and confirmed as what "stays as it is" means). Part 3 is not decided yet. Merging and pushing still need their word.
  - What the reviews changed: the triage comes before anything that changes a task; the agent only offers, and a click sorts, launches and has a finished chat checked; Bridge changes tasks only from Vikunja 2.7.1 on, so nothing has to be sent along any more (against the note above).
  - Found in Bridge on the way, and there today: in a quoted text, words behind the end of a code block (`> ``` ask model X`) count as the operator's when Bridge decides whether a chat may ask another model. Part 1 closes it.
  - 2026-12-26, later: **part 1 is built** on `task-sources`, reviewed by a fresh reader, and tried on both computers at once against a throwaway Vikunja 2.7.1 (contract tests on 2.7.0 too). Not merged, not pushed. The operator made the key for `bot-bridge` the same evening, and Bridge showed
    exactly the tasks that `vk.py` lists; one test task went into a folder and back and was finished. What is left is their word. The drawing fix waits on `calmer-drawing`; both branches merge without a conflict and pass all tests together. Part 2 is not begun.
  - 2026-12-26, evening: merged and pushed on the operator's word (above): part 1, and the drawing fix. `bot-bridge` keeps Archive, so two projects are at the top and the main one has to be chosen in Settings; Archive's open tasks stand in a section of their own. Its key of today can only read and set
    tags: archiving stays with the chats and `vk.py` until part 3 brings a key that may change a task. The lines `folder: …` in the project descriptions could not be written from here: `vk.py` cannot change a project, and the skill allows no other way to the API. **Next: part 2, the Triage agent**, by its plan, in a
    fresh session.
  - Found in Bridge on the way: Claude Code reads the file that is named behind an `@` at the beginning of a word in any message, also in a quotation and outside the chat's folder, and asks nobody. Part 1 closes it for the text of a task. The reports of helpers (ON-039) reach a Claude chat the same way
    and are still open; the plan of part 2 has it.
  - 2026-12-26, later: the ten pictures are slides about making an agent, by gregisenberg. They are somebody else's work, so they are only on the operator's computer, in the gitignored `docs/notes/attachments/local-ON-047-agent-slides/` (`1.png` to `10.png`). In short: 1 to 4 have the agent interview you and write down its
    job; 5 a file with a great example, another good one and a bad one with why; 6 and 7 a second agent that only judges, marks 1 to 5, and sends back what is not good enough; 8 a correction as wrong, why and rule, kept in a file that is read before every task; 9 one folder that all agents share; 10 all of it at a glance.
  - 2026-12-26, late: how the agent took the message above, and said so: no stop between ON-048 and part 2, each merged into `main` on this computer once it is tested on both; round tables with gpt-6.3-astra at medium without a nudge. Not taken as covered: pushing (asked), writing to the operator's
    Vikunja, the key of `bot-bridge`, part 3, and their first real triage.
  - Taken into the design and the plan of part 2 (design, section 10): nothing is closed without the reason first and a yes to that very task; a second agent judges prompts and proposals to close before the operator sees them, and the box says what it said; examples and lessons in `TRIAGE.md`. Not taken: the interview, a
    schedule, marks, holding back what the judge does not like. The round table has not seen these additions.
  - 2026-12-26, in the night: **part 2, the Triage agent, is built** on `triage-agent`, test-first and by its plan, and goes into `main` on this computer as the operator allowed (above). Not pushed. Commits `8a0ca6f` to `0a016fc` are the plan's Tasks 1 to 9, the later ones the rule for `AGENTS.md` and what came of the
    review and the trials. A fresh reader went over the whole branch: one grave fault (an `@` in the title of an offered chat cut off the triage chat for good), six that mattered and small ones, fixed but for what stands under "Left for later". gpt-6.3-astra at medium went over the agent's text
    (`round-table/2026-12-26-triage-agent-text/`).
  - Tried with real Claude chats on twelve invented tasks and a throwaway Vikunja, on Linux (Opus 5.6) and on Windows (Sonnet 5.6), and what the operator put first held on both: a reason and a yes before each closing, a second agent that judges before they see a prompt or such a proposal, and a correction that
    becomes a rule after their yes and that the next chat follows. Results and costs: the acceptance table in the design. What was decided on the way, with its cost if it is wrong: `docs/superpowers/plans/2026-12-26-bridge-triage-agent-decisions.md`.
  - Waits for the operator: whether `main` is pushed; two rulings on the agent's text from the round table (O6: may the box name the judge's verdict when a part was changed afterwards, as long as it says so; and whether a rule of their own may allow comments once and for all); their first triage (Task 11, steps 2 to 4). To have
    the agent: restart Bridge, then "Triage" in the Backlog.
  - A side effect of the trial on Windows: Claude Code keeps the last five backups of its `.claude.json`, and the trial's chats pushed four of that day out. The file itself was not touched.
  - 2026-12-27: `main` pushed on the operator's word (above), with ON-048. The two rulings on the agent's text are still open; until then both stay as they are.

### ON-048 — Leave projects out of the Backlog, and put its sections in an order of one's own

- **Captured:** 2026-12-26
- **Status:** `done`
- **Operator (verbatim, after the first start with tasks from Vikunja, ON-047):**
  > ok I restarted Bridge and changed the settings. I don't want to see Archive at all in the Backlog, I don't care that the bot can read it, it shouldn't show in Bridge. Also I want to be able to drag and drop to reorder the projects so I can have Dev on top. Add that to the prompt and give me the fully updated promt so I can use it to start a fresh session and then are we good to end here or anything else needed?
- **Operator (verbatim, 2026-12-26, from the prompt for this work, in full in ON-047):**
  > 1. I can leave out projects in Settings, and then they don't show in Bridge at all: not in the list, the counts, the search or a triage. I want that for Archive. bot-bridge keeps its access to it. A project that is left out doesn't count as one at the top either, so with Archive left out, Dev is the main project by itself.
  > 2. I can drag and drop the sections of the Backlog (To sort, projects, folders) into my own order, for example with Dev on top. The order is kept on this computer, also after a restart, and leaves the sidebar's order alone.
  > 3. Fix the points under "Left for later" in the decisions file, where a fix is worth it.
- **Agent notes:**
  - As it is today: "To sort" on top, then the pinned folders in the order of the sidebar, then other folders and projects by name (`groupItemsByProject` in `bridge/gui/js/backlog.js`). When this was written no main project was chosen, because the source sees two at the top, so "Dev" was a section of its own below the
    pinned folders. Chosen as the main project, its tasks without a folder stand under "To sort" at the top.
  - Goes before part 2 of ON-047, in the same fresh session, as a change of its own. As put into its prompt: a project that is left out in Settings is not in the list, the counts, the search or a triage; it does not count as one at the top either, so the main project is found by itself again; the source goes on
    reading it. The sections are dragged by their heads, "To sort" too; the order is kept on this computer and leaves the sidebar alone.
  - 2026-12-26, late: built on `backlog-order`, one commit for each point: `3895443` (projects that are left out), `8bdaf9a` (the order of the sections), `958f3a2` (the small points left from part 1). Tried on both computers: all unit and window tests, the contract tests against a throwaway Vikunja 2.7.1, and on Linux
    also by hand: leaving a project out in the real window with that Vikunja, and dragging a section with a real mouse on an invisible screen. What was decided on the way stands in `docs/superpowers/plans/2026-12-26-bridge-tasks-come-in-decisions.md` under "Decided with ON-048".
  - To have it: restart Bridge once `main` holds it, then take the tick off Archive in Settings, under Tasks. Dev is the main project by itself from then on.
  - 2026-12-26, in the night: the reviewer of part 2 found two small points here, fixed in `0320e8c`. A task in a project below one that is left out was noted down as if it lay in the upper one, so a finished one could show again when only the lower one was left out afterwards. And after a turn of a chat Bridge asked the source for tasks that are left out.

### ON-049 — Instructions against bloated AI code: worth having, and where

- **Captured:** 2026-12-27
- **Status:** `done`
- **Operator (verbatim; the names of two computers, a private folder and a command elided for this public repo, full text in the gitignored `attachments/local-ON-049-verbatim.md`):**
  > Take Vikunja task 499 with the vikunja-tasks skill: claim it first, and finish it there when I agree that it is done.
  >
  > Find out whether three sets of instructions against bloated AI code are worth having for all my agents, and where they should live: installed for each agent, built into Bridge, or as something separate. Vikunja Dev task 499. This is a big piece of work: research, a design for the test, real tests, and only then a decision. This session does the research and the plan, and stops there for my yes. Install, build or run nothing of it before that.
  >
  > What I want, in my words of 2026-12-27:
  >
  > > I am basically thinking if they should potentially be installed globally for all my ai agents like claude and codex and opencode, and even maybe my local models. But I'm also wondering if that might be a better fit directly in my Bridge app because we already have a tiny version of pstack where models can call other models and route smaller tasks to weaker models and stuff like that. And I'm wondering if the ponytail style stuff could be directly installed or added to Bridge or if that would need to be something separate. I'm definitely good with you doing a Ponytail trial but I was thinking it was probably going to be a pretty big investigation and testing and researching.
  >
  > The three (looked up on 2026-12-27; what they claim about themselves is their makers' word):
  > - Ponytail, github.com/DietrichGebert/ponytail, MIT: "the laziest senior dev in the room". Its core is one prompt, skills/ponytail/SKILL.md, with a short version in AGENTS.md; around it are commands, hooks, a band and a dashboard for Claude Code, and plugins for many agents, among them Codex and OpenCode. Its README has a benchmark of 39 tasks, and the repo a folder benchmarks/. Its Codex plugin needs two lifecycle hooks to be trusted.
  > - pstack, by Lauren Tan (poteto), in the folder pstack/ of github.com/cursor/plugins: about 60 skills, among them poteto-mode, architect, arena, swarm, no-comments, unslop, typescript-best-practices and 24 principles. Its README says it installs in Claude Code too, from that repository as a marketplace. Ports for other agents: backnotprop/pstack (Claude, Codex, OpenCode, pi, Antigravity), PickleBoxer/pstack (Claude Code) and ahmedbenaw/pstack.
  > - thermo-nuclear-code-quality-review, a very strict review skill, in the folder thermos/ of github.com/cursor/plugins. There are shortened versions by others.
  >
  > The task itself is only a reel (https://www.instagram.com/reel/DePGBFXtswr/) in which somebody uses the three together on every pull request. Both folders in cursor/plugins carry an MIT licence of their own; the repository as a whole names none.
  >
  > Ponytail has been judged here once before. On 2026-11-11 I decided against version 5.3.3 for Claude Code (task 209, closed; ~/dev/katana-fleet/EVALUATIONS.md has a line on it), and against a trial in coding sessions too. The reasons then:
  > - its own benchmark ran without Bash and without a CLAUDE.md, the opposite of how I work
  > - its hooks put text into every session, every subagent and the scheduled `claude -p` jobs on …
  > - it overlaps superpowers, my task hooks and my own statusline
  >
  > What I wrote above is newer and allows a trial, so that decision doesn't stop you. But say for each reason whether it still holds for the present version (5.4.0 of 2026-12-12), and how each way of using it, as a plugin, as text only or through Bridge, would avoid it.
  >
  > Read first:
  > - AGENTS.md here, and ON-038 and ON-039 in docs/notes/operator-notes.md
  > - docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md: "Work: the smaller version", "Measured again, as built" and "A review first". This is what I call our tiny pstack, and the way it was measured there (a real piece of coding from Bridge's history done again, blind grades, hidden tests, cost) may serve for these tests too
  > - how my own skills are shared today: … on Thunderhead (…, read-only), whose install.py copies them into ~/.claude on Thunderhead, … and …. So it reaches Claude Code only; how something would get to Codex, opencode, Vibe and local models on each machine is open
  > - README.md, "Agent Blueprints & Promptify", and how each adapter hands a blueprint's instructions to its agent
  > - task 499 (`python3 ~/.claude/skills/vikunja-tasks/vk.py show 499 --full`); claim it with vk.py. Read task 209 with `show` as well; it is closed, so don't claim it
  >
  > Questions the research should answer:
  > 1. What is really in each of the three: which parts are only text, which run code (hooks, scripts, dashboards), what they read and write, and what they add to every prompt. Read the sources; do not run them.
  > 2. What of it do I have already: Claude Code's own /simplify and /code-review, my own instruction files, Bridge's built-in Code Reviewer, workers and reviewers.
  > 3. How would each reach each agent: Claude Code, Codex, opencode, Vibe, and local models through `llm`? For which would it be a plugin, a skill, a line in an instruction file, or something Bridge adds when it starts a chat?
  > 4. What fits Bridge, and what doesn't? For example a switch per chat, a blueprint, an instruction for workers, or a step after the work is done. Bridge's rules hold: it never edits an agent's own settings, its repository is public, it also runs on my work machine, and a new dependency needs my yes. Text taken from others needs its licence with it. Which ideas of pstack would make the handing-over in Bridge better, and which would only make it bigger?
  > 5. What speaks against it: more tokens in every chat, instructions that contradict mine or each other, code from strangers that runs in every session and updates itself, less careful code where care is needed.
  >
  > Then the plan for the tests, Ponytail first, because I have already said yes to a trial of it:
  > - each against the same agent without it, and against /simplify; the short text alone against the full plugin
  > - on real pieces of work from my own repos, of different kinds, with hidden tests; also at least one where being short is dangerous, such as broken input or lost data
  > - more than one agent, and at least one local model
  > - what is measured: size of the change, tests passed, faults, tokens and cost, time, and a blind grade; how often each is repeated; and beforehand, what result would mean "install", "put it into Bridge" or "leave it"
  > - in copies of the repos and with separate settings folders, so that nothing changes for my daily agents while it runs
  > - what it all costs, for each plan and in hours of the graphics card
  >
  > Ask me before: installing or running any of the three anywhere, also in a scratch folder; test runs that use a paid plan or a graphics card; any change to an agent's settings or to a shared instruction file; and every push. Repos under the same names by others exist, so check that a source is the original or a port named above.
  >
  > This stage is done when I have one document in plain words: what the three are, a table of what goes where for each agent, a recommendation for Bridge with its reasons, and the test plan with its cost. Tell me first how long that document will be and where you want to put it: the Bridge repository is public, so nothing private belongs into it. Then ask for my yes to the tests.
- **Operator (verbatim, 2026-12-27, the answer to the document and to its question about the tests):**
  > yes you can run steps 1 and 2 but are you saying you are going to use Ponytail as .md files or skills instead of plugins or something? Also I feel like the cursor thermonuclear review is probably better than claude's simplify, why did you immediately reject it without testing? Also can you explain why you are rejecting pstack? In my mind pstack is one of the most complete skillsets across the whole industry right now so even if it doesn't directly fit everything into Bridge aren't there at least aspects that we can pull from and use?
- **Operator (verbatim, 2026-12-27, the answer to "May I add two things to the tests": pstack's eight principles as another text, and the thermo review against `/simplify`):**
  > you can add do the tests but I'm also thinking of having you run a round table with gpt 6.3 astra medium over all of this to get a second set up eyes. Also isnt' the OMDb key something public and free so it's not really an issue if it's in the CLAUDE.md or anywhere else or am I misremembering?
- **Operator (verbatim, 2026-12-27, the answer to "May GPT 6.3 Astra check my repairs in at most two more rounds, and may I start Claude's 84 test chats once it has no objections left?"):**
  > yes, you can continue working and you can have gpt 6.3 astra check your work but I know we are close to the 5hr limit for codex so if that maxes out maybe try having GLM 5.3/5.4 through Vibe or Deepseek V4.1 Flash through OpenCode check your work as well
- **Operator (verbatim, 2026-12-27, the answer to "Do you accept that the test chats can read the test folder's sign-in, and may I start Claude's 84 test chats now, without GPT looking at that last small repair?"):**
  > I accept both but are you going to be able to use codex for the grading with its usage maxed out in the 5hr period or should you use GLM through Vibe or DeepSeek through OpenCode for that and then maybe have you or another claude check it after or something? Or are you saying that we won't need to use codex for a little bit so the 5hr window will have reset by the time we need it?
- **Operator (verbatim, 2026-12-27, asked whether Codex should be tested too, now that its limit has reset, and told why the test is on Claude):**
  > no we can keep it on claude for now since you are right that 90-95% of my sessions are with claude as the main orchestrator.
- **Operator (verbatim, 2026-12-27, the answer to the results of step 2 and to "May I check the sentence on four other changes from Bridge's history, with 16 Claude chats?"):**
  > You can fix the Bridge bug you found but not the film renaming script because that sounds like it's outside of the Bridge repo. I'm good with you to check the sentence on other changes but first I want to understand this breakdown and comparison you gave me above. What are the different "sentences"/"text"/"principles" you are using? It just seems a little crazy to me that pstack is so popular with ai-native engineers and ponytail as well but you are saying we can pretty much beat both of them with or own method. Is it because we are doing something different here than pstack is designed for? What actually is our own "sentence" you are saying
- **Operator (verbatim, 2026-12-27, after the explanation of the comparison and "may I start the 16 Claude test chats, with Codex grading them afterwards?"):**
  > ok that makes sense so for these more narrow tests/tasks we are giving individual sessions it isn't as much of a benefit but the ponytail and pstack could be more worth it as potentially a more "global" thing in Bridge where maybe we have a "Ponytail Agent" in Bridge that I can spin up as a kind of reviewer agent or something to go over the code at the end, or is Ponytail more for code that is being written in the moment instead of a review at the end?
  >
  > What do we even need the 16 more chats for at this point?
- **Operator (verbatim, 2026-12-27, the answer to "May I do these three things: add the sentence to your Claude rules, create the Ponytail agent in Bridge on this computer, and run it once on the Backlog code?"):**
  > yes you have my approval to do all three
- **Operator (verbatim, 2026-12-27, the answer to "May I fix these six in Bridge? I'd write a failing test for each one first and commit only on this computer, without pushing."):**
  > yes, fix these six and then is there anything left to do before closing this task and ending this session?
- **Operator (verbatim, 2026-12-27, the answer to "May I do the first three now: test in a temporary folder on the Windows PC and then push Bridge to GitHub, sign out of the test folder and delete the test leftovers here, and mark task 499 as done?", and to a list of four things for another time):**
  > are you good to go ahead and do 1-3 in the left before closing list and then add a future task for a session to investigate these "for another time" items and then I'll restart Bridge? Or anthing else left in this session?
- **Agent notes:**
  - 2026-12-27: researched and planned; nothing was installed, built or run. Read at fixed versions: Ponytail 5.4.0 (`4b36f09`), and pstack 0.15.51 and thermos 1.0.0 (cursor/plugins `3f7f415`). The document, with the tests and their cost, is on the operator's
    computer only (gitignored, `docs/notes/local-bloated-code.md`), because it names machines and private projects.
  - What it recommends for Bridge, if the tests say yes: a few lines in the brief that every worker gets (`BRIEFING` in `bridge/work.py`), one more question for the worker's reviewer (what can go without losing anything that was asked for?), and two ideas from pstack for handing over: the brief
    names the smallest change that does the job, and a small correction isn't reviewed again. No plugin, and no switch per chat, because a blueprint of one's own does that already.
  - Seen on the way: a plugin in the operator's own opencode settings stops every helper and worker of Bridge on opencode (`build_helper_config` refuses to start one). A line under `instructions` there, or an `AGENTS.md` in opencode's own folder, would reach them too, beside Bridge's brief (read in 1.19.5, not tried).
  - 2026-12-27, later: the operator said yes to steps 1 and 2 of the tests (above), and step 1 has begun: DeepSeek as a worker, started by a copy of Bridge in a scratch folder. In the tests Ponytail runs both as a text that is always on and as the full plugin.
  - The thermo review had been set aside only from reading it. Proposed instead: run it against `/simplify` on the same finished changes. Of pstack all skills were read this time. Proposed for taking over, each small and on its own: eight principles as one text (as a further way in the tests), a reviewer
    whose findings count only when a run proves them, the two ideas for handing over, `correct` and `no-prose` for long instruction files, `blast-radius`, and `sharpen`, `reframe` and `ketchup` for prompts. Its main mode is left out, because it wants to be the one way of working, as superpowers does.
    The operator said yes to both additions the same day (above). The round table with GPT 6.3 Astra at medium looks at the plan before the costly half of the tests runs. Its thread is private, like the document.
  - 2026-12-27, the round table: GPT 6.3 Astra read the plan and the test programs twice and held back the half with Claude both times. It was right each time. Code that a run had written was executed outside a closed room; it now runs in a throwaway container made from `tools/linux_tests.Dockerfile`, not
    privileged and without network. Tests were counted instead of named, so one that was skipped or crashed could pass. A race could count as passed without having happened. And the rules had no answer to odd results. All of it is repaired, but by the rules of the round table it takes the operator's word for
    another look. Until then the half with Claude has not begun.
  - 2026-12-27, step 1 (DeepSeek V4.1 Flash as a worker, six tasks, four ways, 93 runs, $2.74 at list price): under the rules fixed beforehand (at least 15% less code in the median of the tasks) no text is worth having in the brief of Bridge's workers. Ponytail's short text: 12% less, in all six tasks, with no more
    failures. A sentence of our own: 8%. Eight of pstack's principles: 5%, and out, because one run lost data where today's brief never did. With Ponytail's text DeepSeek still writes 1.3 to 2.0 times the code of the original change in the four tasks from Bridge's own history.
  - What follows for Bridge: nothing goes into `BRIEFING`. A blind reader found something needless in 70 of 72 versions, mostly the same thing checked or written twice, and saw that in most versions of the Backlog's own order (ON-048) the section General could not be dragged, which no test had noticed (8 of 12,
    tried afterwards). So the question to the worker's reviewer, what can go and is everything there, looks more promising than a rule. Step 4 of the tests would try it.
  - Seen on the way: a Claude Code plugin that draws a band, as Ponytail 5.4.0 does, makes Bridge end each turn with the error line "Unrecognised Claude system message subtype: 'ui_status'" (Claude Code 2.1.358). Not changed, because no such plugin is installed.
  - 2026-12-27, the two more rounds: GPT 6.3 Astra found three more points and then one. The test's runner deleted a folder through a path that a chat could have changed; a score with an unexpected failed test was let in; extra runs were not strictly paired. All are repaired, and the verdict on step 1 is the same
    after each repair. What is left for the operator: to accept that the test chats can read the test sign-in in their container, and to let the half with Claude begin. GLM 5.3 was not asked: Codex's window was enough, and Bridge's card for it had timed out.
  - 2026-12-27, step 2 (Claude Opus 5.6, the same six tasks, five ways, twice each, then `/simplify` and the thermo review on the 12 finished changes; 84 chats, $134 at list price, about 6% of a week). Against today's way, under the same rules:

    | Claude with | Code | Grade (of 20) | Cost | Verdict |
    |---|---|---|---|---|
    | one sentence of our own | 18% less | 0.3 lower | 8% lower | worth having, and the smallest |
    | eight of pstack's principles | 20% less | 0.1 lower | 9% higher | worth having |
    | Ponytail's short text | 21% less | 2.8 lower | 9% lower | no |
    | Ponytail's plugin | 18% less | 1.8 lower | 7% lower | no |
    | `/simplify` afterwards | 2% more | 0.2 higher | 184% higher | no |
    | the thermo review afterwards | 11% more | 0.8 lower | 77% higher | no |

    All 60 changes passed every hidden test and awkward case. Two faults that the blind grader had named were run on all versions afterwards and turned up only with Ponytail's text. The thermo review twice moved something that others refer to by name.
  - The sentence: "Write the smallest change that does the whole job: use what the project already has, add no options, layers or extras nobody asked for, and never save on checks of input, on handling errors or on tests." Proposed place: a rule file of the operator's own for Claude Code, not Bridge. Before that a
    small check on fresh tasks, with Claude only (the operator's decision above). It needs their yes.
  - Seen on the way, in Bridge as it is (`CodexImporter.scan` in `bridge/codex_usage.py`): an entry that the ledger cannot store, such as an absurd token count, stops the import of every Codex log that comes after it, and again at each scan, because `import_turns` stands outside the `try`. An entry that
    contradicts itself (more cached than input tokens) costs all other turns of its own log. Both are unlikely. The first is fixed on the operator's word in `0b7cd7d`; the second stays, because a log whose figures aren't understood is skipped on purpose.
  - What the comparison does not say: that a sentence beats pstack. Only eight of its 24 principles were tried, in its author's own words, and they did as well as the sentence (20% against 18% less code, which twelve runs each can't tell apart). The sentence was chosen because it is a thirtieth as long and
    cheaper, and its idea is theirs ("Make the smallest change that solves the problem" is pstack's own wording). pstack as a whole (its main mode, playbooks, several models that check each other) was not tested, and small, clearly described changes would not show what it is for. The operator wants
    to understand this before the check on fresh tasks begins.
  - Looked up for the idea of a "Ponytail Agent": Ponytail 5.4.0 has two reviewers beside the text for writing, `ponytail-review` for a change and `ponytail-audit` for a whole repository. Both only report, and neither was in the tests. What they look for is nearly what Bridge's Code Reviewer looks for. New
    are: every finding needs a concrete case, plain words, how many lines could go, and the look at a whole repository. pstack's `interrogate` goes further: a finding counts only when a run proves it.
  - 2026-12-27, on the operator's yes: the check with 16 more chats is dropped, because it would only have judged one line that can be deleted at any time. The sentence is now a rule of the operator's own for every Claude session on this computer (`~/.claude/rules/code.md`; a new session was asked and quotes it).
    The agent "Ponytail" is a private file in Bridge's library on this computer (`blueprints/ponytail.md` in the data folder), read-only, for a whole project or a part of it: `ponytail-audit` of 5.4.0 word for word, with its licence, and three sentences in front that keep it to reading. A sandboxed window lists it and
    launches it. Nothing of it is in this repository.
  - 2026-12-27, the agent's one trial, over the Backlog's code (Opus 5.6 at high effort, in a clone, launched by Bridge's own code): 4.4 minutes, $3.69, 12 findings and about 370 of 5,700 lines that could go by its own estimate. All 12 were checked against the code, 1 to 5 and 8 also by running them in a
    sandboxed window or on the store. All are true; two matter less than it says. Whether Ponytail's text is the reason is open: Bridge's Code Reviewer did not see the same code. 1 to 5 and 8 are fixed since, on the operator's yes (below):
    1. `backlog.js` `flushPendingSave`, `selectItem`: when saving fails and goes on failing (a full disk), choosing another item drops the unsaved text. A single failure is made good, because leaving the field and choosing the item each save. `wouldLose` (`losable.js`) does not count such a text.
    2. `backlog.js` `openItemRowMenu`: "Delete" in a row's menu deletes at once, also a long note. The button in the editor asks.
    3. Closed sections, the list's width and the last launch choices lie in the page's own storage, and that is empty after each start, because Bridge's address has a new port (known since ON-048). It is not only the Backlog: the theme, the sidebar's width (ON-001) and the earlier messages (ON-009) are
       forgotten as well (tried).
    4. `backlog.js` `submitQuickAdd`: the line is emptied before the service has answered, so a refused title is gone.
    5. `backlog.js`, the count of child tasks: the page counts archived ones, the service does not. One done and one archived: "1/2 tasks".
    6. No test lets a save fail.
    7. Each save has the whole list read about three times. True, but it takes 2 ms with today's 103 items, and about 40 ms with 2,000.
    8. `backlog.py` `write_markdown_snapshot`: "Open snapshot" leaves a file in `backlog_exports/`, and it stays there with its text when the note is deleted or gets another title.
    9. to 12. Tidying: helpers that stand in two to four files of the page, about 45 lines that nobody calls (`backlog_get`, `refresh`, the where-from fields in `update`, the parent in `get_detail`), one INSERT written twice, and four lines per element where `make` would do.
  - 2026-12-27, the six fixes (`4b163a5`), each with a test that failed first (`tests/e2e/test_backlog.py`, `tests/test_kept.py`, `tests/test_unsent.py`, `tests/test_backlog.py`, `tests/test_server.py`):
    - What the window remembers outlives a new start: the theme, the sidebar, the earlier messages, whether the Agents list is folded, and in the Backlog the folded sections, the list's width and the last launch choices. Bridge keeps them in `page.json` (`keep_page`, `gui/js/kept.js`) and puts them into the page
      before it is drawn, only for whoever has the token, because the earlier messages are among them. The panes stay as they were: Bridge opens with one (ON-040). What was set before this is not carried over, so each has to be set once more.
    - "Delete" in a row's menu asks when there is a text or a child task, in the same kind of dialog as the sidebar.
    - What is typed in the Backlog is kept for its item until Bridge has it, whichever item is open. It tries again every ten seconds, says once why it cannot save, and counts as something a reload would lose. On the way another fault went: a save that failed late could bring an older text back.
    - A refused quick title goes back into its line. Archived child tasks do not count. A snapshot goes with its item, and an older one when the title changes; if its file cannot be deleted, the item stays and Bridge says so.
    - A second reader found six rare cases in the first version of these fixes, such as a text that was taken back while its save was on the way. Each was reproduced by a test and is fixed. All tests pass on Linux and on Windows, those in the real window too.
  - 2026-12-27, closed on the operator's word. What came of it: one sentence as a rule for Claude, an agent that looks over a whole project (both on the operator's computer only), and seven faults of Bridge fixed. The operator has a task of their own for what was left for another time: a worker's reviewer that also asks
    what can go, pstack as a whole against superpowers, and the rule and the agent on their other computer.

### ON-050 — A used-up Claude limit shows as three errors

- **Captured:** 2026-12-28
- **Status:** `done`
- **Operator (verbatim, the report "Claude Errors" in Bridge's Backlog; the raw payload that followed is left out, as it holds ids):**
  > First Error seems to be from usage limit reached:
- **Agent notes:**
  - Wanted (from the prompt for this work): one message in plain words that says which limit is used up and when it starts anew, without raw data and nothing twice, and the chat usable as before once the limit starts anew. Other errors stay as visible as they are.
  - Cause: one refusal reached the chat three times through `bridge/adapters/claude_map.py`: the `rate_limit_event`, the error of Claude Code's own reply (whose text was also drawn as a reply) and the failed result.
  - Fixed on the branch `claude-limit-cards`: the event gives one "Plan limit" card, the two repeats and the "Turn failed." line are left out. Without a refusal by the plan, a `rate_limit` error shows as before. The chat still ends as "failed" and is resumed, as after any failed turn.
  - Found in the same records and fixed with it, not reported by the operator: `command_lifecycle`, Claude Code's note on where a prompt of its queue stands, showed as an unrecognised message. It is ignored now, as in ON-006.
  - Tried on Linux with made-up messages of the recorded shape and in the sandboxed window. Not tried with a real used-up limit, and the window not on Windows. Merged and pushed on the operator's word ("yes merge and push main").

### ON-051 — Read and use Bridge's chats from a phone

- **Captured:** 2026-12-30
- **Status:** `in-progress`
- **Operator (retold, not verbatim, on their word: the original names an app, computers and folders, and this repository is public. Full text in the gitignored `attachments/local-ON-051-verbatim.md`):**
  - Build Bridge's half of a channel for a phone, slice by slice, by an approved design, plan and contract. The plan and the design stay out of this repository; the contract is `docs/phone.md`.
  - What it is for: chats that go on when no window is open and after a restart of the computer; the same chats read, answered, started and stopped from a phone; a notice when a chat waits or is finished; usage and plan limits there too.
  - The coding goes to DeepSeek V4.1 Flash through opencode, the review to GLM 5.4 through opencode. Claude leads: it writes the briefs, judges the results, runs what a worker cannot, and commits.
  - After each slice both test suites run, the operator hears what they can try, and the next slice waits for their word.
  - No name of the phone's app, a computer, an address, a person or a folder in anything that is tracked. It says "a phone" and "the service in front".
  - No reboot, no logging off and no restart of a desktop on either computer until the operator says they are home.
  - Asked each time: a check that adds a unit, a task or a start-up entry; taking the new version into daily use; anything on the other computer; a real tool for more than one small turn; every push and every merge.
  - If the plan turns out wrong, stop and say so. A change of the contract is told before it is made, because the other half builds on it.
- **Agent notes:**
  - 2026-12-30: begun on the branch `phone-channel`, with the contract and its examples first.
  - `cryptography` is a direct dependency from now on (the operator's yes is in the approved design). It was installed before, by way of the Claude SDK.
  - 2026-12-30: the contract is in, with two sentences added on the operator's word (what `plan` and `count` are).
  - 2026-12-30: opencode's weekly limit was used up while Task 3 was being built. On the operator's word Claude Sonnet 5.6 writes the code from then on, as a subagent, and GLM 5.3 through Vibe reviews it.
  - 2026-12-30: **the first slice is built**: Bridge runs in the background, its window is a process of its own, "Quit Bridge", `bridge --start`, `--quit` and `--at-login`. Tried live with scratch data on both systems, on the operator's word each time (`docs/superpowers/specs/2026-12-30-background-and-phone-notes.md`). A reboot and a logout wait until the operator is home.
  - Found on the way and fixed: the web engine wrote the page's address with its token, and the page with the operator's earlier messages in it, into its own folder; the text of a closed box could come back (`30fef8f`).
  - 2026-12-30: the operator let the slices 2 to 5 follow each other without waiting, with a report after each, and the branch be pushed as needed. A merge, a change of the contract and daily use are still asked for.
  - 2026-12-30: **the second slice is built**: every tool describes itself and Bridge knows whether it is signed in; the door for a phone, for reading only: the list, the tools, a chat with its pages, cards, the full text of a step, and what changes. Tried with copies of real chats of three tools: everything the log holds comes over once and in order, and is what the window shows. A chat of Codex follows with the third slice. Nothing opens until the key file is put in place, which the operator does.
  - What the key file needs on Windows: the folder it is in must not inherit the right to create files that every user has in the folder above it. Otherwise Bridge does not use the file, and says so in its log.
  - 2026-12-30: **the third slice is built**: a card is one text that is answered by its hash, at the desk too, and a phone can start a chat, send, answer, interrupt, stop, set, rename and handle the message that waits, each signed and done once. Tried with real chats of Claude Code, Codex and Mistral Vibe in a scratch folder, by signed acts alone. OpenCode follows when its weekly limit has begun anew. Codex's chat was compared with the window as well.
  - 2026-12-30: **the fourth slice is built**: each chat has two switches, for "it waits" and "it is finished", and Bridge hands a numbered notice to the service in front. A chat whose helper or background command still works has not finished; an interrupt and a stop are silent. Tried with made-up tools in a running Bridge.
  - 2026-12-30: one rule added to the contract on the operator's word: what a reader does with an older item that it does not hold (`docs/phone.md`, "Items in a push").
  - 2026-12-30: **the fifth slice is built**: a phone reads what was used on this computer, by tool, model and folder, money paid apart from plan use, and how full each plan's windows are. The sums were compared with the page's on a copy of the real ledger. With it everything of Bridge's half that needs no second computer is there. Open: daily use, OpenCode's live run, the second computer, and what needs a reboot or a logout.
  - 2026-12-30: a second model looked over the whole branch and found nothing that stands against a merge. Merged and pushed on the operator's word, after GitHub's tests had passed on both systems. The operator takes it into daily use themself.

### ON-052 — A chat started from a phone without a message

- **Captured:** 2026-12-30
- **Status:** `done`
- **Operator (verbatim):**
  > One change to the contract, from my first try on the phone: `start` may have `parts: []`. Then the chat is made with its settings, switches and title, no message is sent, and the result is {"chat"} as before. `send`, and `queued` with `replace`, still refuse an empty message. Write it into docs/phone.md with a signed example, build it with its tests on a branch, and tell me when it can be merged. The other session builds the phone's side.
- **Agent notes:**
  - Built on the branch `start-without-message`, with the example `act_start_empty.json`. The generator makes a new key each time, so the other signed examples have new signatures; nothing else in them changed.
  - A message of blanks alone is still refused at a start: there a message was meant.
  - Tried with real tools in a scratch folder: Claude Code, Codex, Mistral Vibe and OpenCode start without a message and stop; Claude Code was then continued with a first message, and its notice came.
  - Found on the way by the reviewer and fixed in a commit of its own: where a tool's "ask more" is a setting of Bridge's (Antigravity), a chat that was to ask more and did not start had lost that when it was continued.
  - 2026-12-30: merged and pushed on the operator's word ("yes merge it"), after GitHub's tests had passed on both systems. The other session's tests of the phone's side pass against it.

### ON-057 — agy's account limits in the status line

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):**
  > Add agy's account limits to the bottom status line, in the format the other plan providers have.
  >
  > What is there now, at b95ed23:
  > - bridge/gui/js/composer.js: opencode, codex and vibe go through planSegment() (about line 128) and show
  >   "<harness>: <window> N% used · <window> N% used · ~$X", with reset times in the tooltip from
  >   describeLimits() (about line 68). Claude gets its limits through withLimits() (about line 91).
  > - The agy branch in formatStatuslineSegments() (about lines 326-354) builds only "agy: ~$X" and never
  >   reads the limits.
  > - The limits are already in the data: usageSummary.month_by_harness.agy.limits has the same shape the
  >   others have ({source, as_of, windows: [{label, used_percent, resets_at}]}), built in
  >   bridge/agy_limits.py:14-37. bridge/gui/js/usage.js (about lines 185-205) already shows them in
  >   Usage & Spend.
  >
  > What I want:
  > - The agy segment shows each window's percent used before the dollars, and the reset times and
  >   "last known" note in the tooltip, as describeLimits() gives them for the others. The tone follows
  >   the highest percent, as for the others.
  > - Everything the agy segment does today stays: "~" for the list-price estimate, "+N?" for turns of
  >   unknown cost, "—" when the cost is unknown, and no segment when agy has no entry.
  > - agy has two groups (Gemini; Claude and GPT) with two windows each, so four parts. If that is too
  >   long for the status line, show me a screenshot and propose a shorter label; do not drop a window
  >   or a group silently.
  >
  > Tests: tests/test_gui_layout.py asserts the agy segment's text (about lines 2455-2510 and 7297), and
  > tests/test_gui_computers.py also uses formatStatuslineSegments. Extend them for limits present,
  > limits absent, a window with used_percent null, and source "log". Follow this repo's AGENTS.md for
  > what has to be run before a change to the page counts as done, including the real window.

  Then, on the proposal of a shorter label:

  > Yes to shorter names, with four changes to your proposal:
  >
  > 1. Name each group once, then its windows: "agy: Gemini weekly 6% · 5h 23% used · other
  >    weekly 0% · 5h 0% used · ~$3.00 +1?". Put the windows in the same order the other providers
  >    use.
  > 2. Whole percents in the status line. Keep the exact figure in the tooltip and in Usage & Spend.
  > 3. Wrapping: before you make it an agy special case, check whether the Claude, OpenCode, Codex
  >    and Vibe segments are cut off at 800 px too. If they are, make wrapping the status line's
  >    rule for all of them; if only agy is, wrap only agy. Show me one screenshot at 800 px and one
  >    of a split pane.
  > 4. "Claude/GPT" inside the agy segment reads like my separate claude and codex segments. Label
  >    agy's second group so that it cannot be mistaken for them: "Gemini" and "other" in the status
  >    line, with agy's full group names in the tooltip.
  >
  > Short names in the status line and its tooltip's labels only; Usage & Spend keeps the full ones,
  > as you said. Then commit locally, and note that Windows was not run.

  Then, on the narrow split:

  > Yes, make wrapping the rule for every segment, since the narrow split cuts off Claude, OpenCode
  > and Codex too. Show me the 800 px split again afterwards.
  >
  > One more while you are there: composer.js finds agy's group and window by cutting the label at
  > the last " · ". bridge/agy_limits.py builds that label from the group's name and the window, so
  > have it send both as fields of their own beside the label, and let the status line read those.
  > Usage & Spend can keep using the label.
  >
  > Then commit locally. Windows is still not run, so ON-057 stays open.
- **Agent notes:**
  - Built on Linux and tried in the real window there, with made-up figures. **Windows was not run**, so the entry stays open.
  - The status line reads "agy: Gemini 5h 23% · weekly 6% used · other 5h 0% · weekly 0% used · ~$3.00": the others have the shorter window first. The tooltip's reset times use the short names, and it also gives each group under agy's own name with the exact figures.
  - At 800 px only agy's segment was wider than the line (953 px of 487 px; Claude 335, OpenCode 412, Codex 294, Vibe 212 with every window full). Two panes in an 800 px window leave 234 px, where Claude, OpenCode and Codex were cut off too, so every segment wraps now, and leaves room for the divider behind it.
  - `bridge/agy_limits.py` sends `group` and `window` beside the label. Given labels only (a window reopened before the service restarted), the status line shows the full labels.

### ON-058 — Many permission prompts in a Codex chat, several about Vikunja

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):**
  > I'm working with gpt 6.3 astra in a session in the katana-fleet folder and keep getting a ton of permission prompts and a bunch of them about Vikunja tasks. Do we not have the Vikunja tasks skill unified for each agent to use in Bridge? I thought we had everything worked out with the different Bot Users and API keys and such

  Then, on the key that was missing:

  > I switched to to mode: auto-review. Can you not just copy over the token from thunderhead to wild-karrde? I don't care about the distinction between whether codex comes from wild-karrde or thunderhead, just if it's codex vs claude vs opencode, etc.

  Then:

  > also I'm still getting a bunch of prompts in auto-review mode

  Then, on a line in Bridge that says when a change applies:

  > sure add that for codex chats to make bridge more accurate

  Then:

  > yes fix vikunja-tasks and do we need to make sure all models of claude, codex, opencode, and vibe are able to use vikunja correctly from Bridge before we end this session or did you already copy everythintg over from thunderhead?

  Then:

  > both of those bots should already be created for opencode and vibe/mistral and have the projects shared with them in vikunja, are you sure you checked correctly? And yes I was definitely thinking that we should have one unified vikunja-tasks skill that every model uses whether it is claude/codex/opencode/vibe/etc and not sure if that should just be integrated into Bridge itself or somewhere else

  Then, with a list of the bots and their keys as Vikunja shows them:

  > here is what I see in Vikunja. I want you to be 100% sure that you can't find these anywhere that you can copy them over from because as I just stated, the bot users are created and the tokens are created so I'm really sure that they were saved somewhere and I didn't just create them and then do nothing with them unless you really truly can't find them after searching as hard as you can or maby e I need to ask codex to take a look.

  Then, on Antigravity:

  > let's just set up agy now before we end here. I just created bot-agy and agy-token so open a file for me to paste it into and save and make sure it works in Bridge with agy and then commit and push anything needed and then are we good to end this session here or anything else needed?
- **Agent notes:**
  - 2026-12-31: looked at in that chat's own Codex log. Nothing is changed yet. The Linux machine has no Codex key for Vikunja, no Codex rules and no link to the skill for Codex; the Windows PC has the key and the skill. So the chat went to Vikunja over ssh through the Windows PC.
  - Bridge starts every Codex chat without network access and answers each request for that one time only. So in the mode Default, each command that needs the network asks.
  - Proposed: the key and a Codex rule for `vk.py` on the Linux machine, both outside this repository, and the mode Auto-review for the other prompts. The rule was checked with `codex execpolicy check` only, not in a chat.
  - 2026-12-31, later: the Codex key is copied from the Windows PC to the Linux machine on the operator's word, and `vk.py --family codex doctor` and `list` pass there. One key for each kind of agent is enough; it need not differ by computer. The link to the skill, the rule and the line in the other repository's `AGENTS.md` wait for the operator's yes.
  - 2026-12-31, the prompts in Auto-review: the mode was changed six seconds after a turn had started. Codex 0.179.0 confirmed the change (`thread_settings_applied`, reviewer `auto_review`), but the running turn had begun with the reviewer `user`, and all five requests after the change still came to the operator. So a change of mode seems to hold from the next turn on. Bridge shows the new mode at once and does not say so. Not yet seen: the next turn of that chat.
  - 2026-12-31, tried live in a scratch folder (Codex 0.179.0, four short turns): mode and effort both hold from the next turn on, and a turn that was changed to Read-only while it ran still wrote a file. The chat's own next turn ran with the reviewer `auto_review`. Bridge now says "Applies from your next message. The running turn keeps its settings." when mode, model or effort of a Codex chat is changed during a turn (`change_note` in `bridge/about_tools.py`, shown by `bridge/gui/js/header.js`). A change from the phone does not say so yet. Windows was not run.
  - 2026-12-31, the skill on the Linux machine: `~/.agents/skills/vikunja-tasks` is a link to Claude's copy, which Codex and Vibe both read; OpenCode reads Claude's folder itself. The other repository's `AGENTS.md` says how each tool names its own bot, since `vk.py` signs in as Claude's when none is named. A real Codex chat in Auto-review (scratch folder) found the skill, signed in as its own bot and listed the tasks with no card for the operator. The rule for `vk.py` was left out.
  - Still open: the bots and keys of OpenCode and Vibe exist on neither computer, and only the operator can make them. Codex on the Windows PC has an old copy of the skill.
  - 2026-12-31, later: the operator says the bots of OpenCode and Vibe exist, so "exist on neither computer" above holds for their key files only. Whether the bots exist was never looked up, only read in the skill's own text. The skill is now one copy on each computer, with a link for Codex and Vibe, and says at its top how each tool names its bot. Its source stays in the operator's own skills repository, not in Bridge, because chats outside Bridge use it too.
  - An idea, not built: Bridge could give each chat `VK_FAMILY` and `VK_SESSION`, which `vk.py` already reads, so that no model has to remember its own bot.
  - 2026-12-31, later: the keys of OpenCode and Vibe were on a third computer of the operator, and are now on both that run Bridge. All four tools sign in there as their own bot. Real chats of Codex, OpenCode (DeepSeek V4.1 Flash) and Vibe through Bridge's adapters, on Linux in a scratch folder, found the skill by themselves, named their own bot and read the task list; nothing was claimed or changed. Vibe asked on a card before it ran `vk.py`, OpenCode did not. On Windows only the sign-in and the finding of the skill were tried, no chat.
  - 2026-12-31, later: Antigravity is set up on Linux too, the only one of the two computers that has it. `vk.py` knows the family `agy`. One real prompt through Bridge's adapter (agy 1.6.7, `gemini-4-hydrogen` at low, about 71k tokens in, most of them cached, 1.1k out) found the skill, signed in as `bot-agy` and read the task list. In the mode Default it asked before reading the skill and before running `vk.py`; Bridge's own approval rules were not part of that check.
  - Left, both only ideas so far: Bridge gives each chat `VK_FAMILY` and `VK_SESSION`, and the phone says when a change of a Codex chat's settings applies.

### ON-059 — Missing opencode tokens and cost in Usage & Spend

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):**
  > why is there no data for opencode tokens and cost, etc?
- **Agent notes:**
  - The inline screenshot includes a machine name and was unavailable as a local file. The local ledger confirms 21 turns, all without token counts, seven with $0.09 of Go usage combined. All 14 unknowns coincide with fresh adapter starts in one ongoing chat. None ran the task tool.
  - ON-024 leaves tokens blank because ACP reports only the last step, and uses the first turn after resume to establish a cost baseline. ON-042 reads opencode history separately for the status line. The history contains token counts, but the busiest chat has 21 parent IDs for 19 Bridge turns. Investigate matching before backfilling. The “All turns priced” caption excludes unknown subscription usage.

### ON-060 — Handling the OpenCode usage investigation

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):**
  > do you want to go ahead and handle this yourself now or do you need to do a round table with something like GLM 5.3 through Vibe on the best solution for this first?
- **Agent notes:**
  - Investigated ON-059 directly. Automatic compaction and a synthetic continuation account for the two extra parent IDs.
  - ON-059 / ON-060, 2026-12-31, implemented in “Fill missing OpenCode Go usage from local history (ON-059, ON-060)”. On startup and after each OpenCode turn, match local Go rows to completed messages in the same session within two seconds of receipt. Skip ambiguous matches, incomplete steps, other models and subagent turns. Retain existing plan amounts.
  - A scratch ledger with the 21 timestamps recovered 1,929,249 input, 369,026,048 cache reads, 292,295 output, 552,478 thinking and $1.903329294 of Go usage. No live ledger edits. Linux targeted tests passed after rerunning the 58 server tests with explicit loopback ports because automatic ports were exhausted. Windows remains unverified.

### ON-061 — Repeated Antigravity and OpenCode permission prompts

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):** Kept in gitignored `local-agy.md` because it names local projects.
- **Agent notes:**
  - Default with Bridge auto answered 94 requests. Thirteen multiline commands and one outside read needed review. Native Auto forwarded seven requests, five of which passed a read-only replay through Bridge rules. OpenCode asked twice for external directories. No permission settings changed.

### ON-062 — Reduce repeated permission prompts

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):**
  > can you go ahead and get this fixed now or do you need another session for it?
- **Agent notes:**
  - Follow-up to ON-061.
  - ON-061 / ON-062, local commit “Reduce repeated permission prompts in Antigravity and OpenCode”. In a replay of the original 115 agy requests, seven sandboxed metadata scripts and one installed skill read now pass. Six other commands and seven Native Auto requests still ask. Both OpenCode requests qualify for remembering exact repeats, but the inputs differ and both need review. Grants expire on mode change or restart. No live settings changed.
  - Linux focused tests 219 passed. Fake window suite 108 passed, 8 skipped after correcting first-request handling. The earlier failure in the mid-turn mode change test did not recur. Windows unverified.

### ON-063 — Choose the harness and model for Backlog Triage

- **Captured:** 2026-12-31
- **Status:** `open`
- **Operator (verbatim):**
  > I wan to be able to run the Bridge Backlog Triage agent with any harness+Model combo like I currently can in normal sessions. Does anything specific need to be changed or edited to achieve this or can you go ahead ad handle that now?
- **Agent notes:**
  - Extends ON-047.
  - Implemented in “Let Backlog Triage use any installed harness and model (ON-063)”. See the ON-063 acceptance table in the task sources and triage design. Linux focused tests 664 passed, 4 skipped. Fake window tests 108 passed, 8 skipped. Live tool discovery passed on all four additional harnesses. Windows, live model calls and live resume remain unverified.

### ON-064 — Fewer permission prompts in Antigravity and the other harnesses

- **Captured:** 2027-01-01
- **Status:** `open`
- **Operator (verbatim):** Kept in gitignored `local-agy.md` because it names a local project.
- **Agent notes:**
  - Follows ON-055, ON-061 and ON-062. First investigated, then built on the operator's yes to all three parts.
  - Every switch to Native Auto in two recorded agy chats was made during a turn, and each was undone before that turn ended. The requests after it carried no `BypassSandbox`, so agy probably takes a new mode only with the next turn (not tested). Bridge stops its own allowlist at once, so such a switch brings more cards, not fewer: 10 of those 11 requests pass the current rules.
  - Built on 2027-01-01 in “Ask less in Antigravity, Codex and Vibe (ON-064)”: Bridge's rules stand behind Native Auto, new agy chats begin in it where it is offered, and the strict half of the rules answers plain commands of Codex and Vibe in their usual mode. Also found live: Vibe stopped for good after an automatic yes, as the answer was awaited inside the event that asked. It now goes out on its own.
  - Tried live on Linux. agy 1.6.7: a mode changed during a turn holds from the next turn (design, “A mode changed during a turn”), and a new chat opens in Native Auto. Codex and Vibe: `git add` and `git commit` answered by the rules, `git push` shown as a card. Not tried: Windows, an account without Native Auto, a request of Native Auto that the rules let through.
  - Unit suite passes but for two tests that fail without this change too: `test_no_file_but_about_tools_holds_a_tools_display_name` and `test_only_codex_sends_a_reason_with_a_permission_request`. Window suite 107 passed, 3 skipped; `test_a_change_during_a_turn_says_when_it_applies` failed once under load and then passed 4 of 4. Needs a restart of Bridge.

### ON-065 — Two failing tests, and push

- **Captured:** 2027-01-01
- **Status:** `open`
- **Operator (verbatim):**
  > fix the 2 tests and commit and push and then are we good to end this session here or anything else left to do?
- **Agent notes:**
  - Follows ON-064. A log line names OpenCode through `about_tools` now. The other test was older than ON-061, since which OpenCode gives a reason on its cards; it now holds for Claude and Antigravity only.
  - The first push passed on Windows and failed on Linux in `test_a_change_during_a_turn_says_when_it_applies`, which also took `test_a_newer_bridge_is_offered` with it. The test looked for the change before it was through: in 48 runs under load it came late about 24 times, by 0.3 s at most, and was never lost. The test waits for it now.
  - The second push passed on Linux and failed on Windows in `test_waits_and_goes_on`, whose code had not changed. It gave a call 0.3 s in all, and the runner needed longer than that before the helper started. Reproduced by slowing that step; the test gives 1.5 s now. Bridge itself gives 270 s.

### ON-066 — Tests that do not depend on how fast the machine is

- **Captured:** 2027-01-01
- **Status:** `open`
- **Operator (verbatim):**
  > It seems incorrect to me that we are going to need to add a retry for our tests. You are saying there is not way that we can change our code to completely avoid these timing issues and your suggestion is just to keep retrying the tests and hoping for the timing issue to not happen on one of the runs? That sounds like avoiding the problem instead of fixing it

  > yes go ahead and offload as much work as possible to deepseek through opencode so you don't have to do the basic work and can just review what deepseek does for correctness
- **Agent notes:**
  - Follows ON-065. The rule: a slow machine may make a test slower, never make it fail. No retries. A tool slows the suite down on purpose and so finds the tests that break it; each then waits for the event itself, or sets the clock itself. Done when the suite passes several times under the slowdown, and on both systems on GitHub.
  - `tools/slow_tests.py` (by DeepSeek V4.1 Flash 1214 through opencode, reviewed) makes the test process stall at random. In three runs of the unit suite it broke 31 of some 4,900 tests. The first batch is cured, by DeepSeek but for what follows.
  - It found a real bug: Interrupt in a Vibe chat left a command's process running when Bridge heard only after the click that the command had begun, as the sweep then started at the click. Fixed in `bridge/adapters/vibe.py`, with a test that forces that order.
  - The second batch is cured too, again by DeepSeek and reviewed. It found another real bug: a harness that ended before Bridge had taken hold of it was reported as “No such process”, without its own words. Fixed in `bridge/held_start.py`. The doorbell that does not answer while Bridge is busy is none: `bridge --quit` asks again, and the tests do now.
  - Fresh seeds broke some five more tests a run. The third batch is cured by DeepSeek; on review three checks that nothing happens got their pause back. One test showed a third real bug: when Vibe took a changed model back while Bridge waited for the turn's figures, the older figures brought the rejected model up again, so that the chat showed a model that was not in use. Fixed in `bridge/adapters/vibe.py`, with a test.
  - Window tests: the slowdown broke none. A look's test put a seat so near the edge that the deck moved its plate in, as it should; the test has more room now. Forcing the order behind a failure of `test_nothing_moves_under_the_mouse` showed a fourth real gap: news from a task source built the Backlog's list anew while the mouse button was down, and the click was lost. The list waits for the button now, as it did for a drag.

### ON-067 — Why these bugs were not found, and what changes in how we work

- **Captured:** 2027-01-01
- **Status:** `open`
- **Operator (verbatim):**
  > is there a reason why we didn't find all of these issues/bugs originally? Do we need to change the workflow we use or introduce a reviewer or better notes/instructions for a reviewer?

  > first ask gpt 6.3 astra medium what it thinks about your suggestions and if it would possibly have different/better suggestions of its own

  > yes go ahead with all three when deepseek is done and reviewed
- **Agent notes:**
  - Follows ON-066. GPT-6.3-Astra at medium effort, asked through `codex exec`, read only: the random slowdown finds such bugs, and only a test that forces the order keeps them away; and the code let several tasks change the same state. By reading it named three more, all shown by forcing the order and fixed: an Interrupt between the two ids of a Codex review ended the session; a model that Vibe took back right behind its yes went on being shown; and a late refusal of an answer to Codex was told under the next message.
  - The three parts: those fixes, the rules in `AGENTS.md` under “How to work”, and `.github/workflows/slow.yml`. `AGENTS.md` had said that GitHub runs the window tests on both systems; it was Linux only.
  - GitHub, 2027-01-01, at fe0d305: the ordinary run passed on both systems, and all six parts of the slowed run passed. The window tests did not start on GitHub's Windows (117 times “timed out waiting for: port file”), so that job is out again. On a real Windows PC they ran at 9ee25f4 on the same day: 119 passed, 11 skipped.
