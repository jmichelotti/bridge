# The Deck (2D) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A full view "Deck" that shows every running chat, helper, subagent and round-table reviewer in Bridge as a crew on a starship's command deck, grouped by folder, with who needs you, who works, who is done and what they hand each other.

**Architecture:** `bridge/deck.py` keeps one list of agents and recent messages in memory, from the records, activity and state changes Bridge already handles, and pushes numbered changes to the windows that have the view open. The page draws that list and nothing else: `deckscene.js` places and paints the crew on two canvases, `deck.js` owns the names, states, counts and the message list as page elements. A look (`bridge/looks.py`, `decklook.js`) swaps the pictures, never the facts.

**Tech Stack:** Python 3.12, aiohttp, plain JS modules, canvas 2D. No new dependency.

**Spec:** `docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md`, Part B ("The live picture") and the second rule under "Rules that would change". The operator approved planning and building it without seeing this plan first (ON-039, 2026-12-23).

## Global Constraints

- Everything the feed holds comes from events Bridge already handles: no polling of harnesses, no model calls.
- The drawing uses the feed only, and shows what happened when it happened, whatever an animation is doing.
- Text from models goes on the page as text, never as HTML.
- Stopped sessions are not shown. What Bridge does not know is shown as unknown.
- Budget in percent of one core for all WebView2 processes: 10 when calm and 20 while something is passed, 5 without the graphics chip, nothing when nothing moves or the view is not open. Frames: 12 a second when calm, 30 while something is passed, none when nothing moves.
- Without the graphics chip the deck stands still: redrawn only when something changes.
- Windows' "animation effects off" keeps calm motion (ON-030).
- The built-in look is original work: no film or game names, logos, fonts, sounds or artwork. Pictures that are not original work go only into Bridge's data folder.
- A look can never hide who is there, in which state, or that somebody needs you.
- AGENTS.md: runtime dependencies stay as they are; tests never touch `%LOCALAPPDATA%\Bridge` or run a harness; UI changes are tested in the real window with `bridge.testkit`.
- Commits: imperative title, no prefix, `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`.

## Review Focus

1. A dev server left running in the background: the chat is "done", not "waiting" for ever (Task 1).
2. Many agents: 9 folders with 20 agents. Nobody is dropped; whoever has no seat is in the strip, and the counts include everyone (Task 5).
3. A window that was asleep, reloaded or missed a push shows the right list again by itself (Task 3).
4. A chat title, tool title or report with markup in it, or a 5,000-character line, stays text in its place (Tasks 4 and 5).
5. A broken look: a missing picture, a wrong number, a path like `..\..\secret.png` (Task 6).

## Files

| File | For |
|---|---|
| `bridge/adapters/claude_map.py`, `bridge/events.py` | background work of Claude Code as log records |
| `bridge/background.py` (new) | pure: which background work a chat is waiting for |
| `bridge/session.py`, `bridge/manager.py`, `gui/js/sessions.js` | a chat knows its background work; the sidebar says so |
| `bridge/deck.py` (new) | `DeckFeed`: agents, states, messages; pure parts: `say_step`, `reviewer_of`, `turn_result` |
| `bridge/server.py` | ops `deck_open`, `deck_close`; pushes; the look routes |
| `bridge/looks.py` (new) | reads and checks a look; never raises for a bad one |
| `bridge/gui/js/deck.js` (new) | the view: counts, stage, message list, seats as buttons |
| `bridge/gui/js/decklayout.js` (new) | pure: where everybody sits |
| `bridge/gui/js/deckscene.js` (new) | the built-in ship and crew, on canvas |
| `bridge/gui/js/decklook.js` (new) | the same facts with a look's pictures |
| `docs/looks.md` (new) | how to make a look |

---

### Task 1: What still runs in the background

**Files:** Modify `bridge/events.py`, `bridge/adapters/claude_map.py`, `bridge/session.py`, `bridge/manager.py`, `bridge/gui/js/sessions.js`, `bridge/gui/js/store.js` (only if an unknown kind disturbs it). Create `bridge/background.py`, `tests/test_background.py`, `tests/fixtures/claude/background_tasks.jsonl` (from `docs/spikes/deck/claude_background.py`, paths and ids made neutral). Test also `tests/test_claude_map.py`, `tests/test_session.py`.

**Interfaces, produced:**
- Event kinds `task_started` `{task_id, tool_id, what: "command"|"agent", description, background: bool}` and `task_ended` `{task_id, tool_id, what, status: "completed"|"failed"|"stopped"|"unknown", summary, report, output_file}`. One of each per task: `task_ended` comes from `task_notification`, or, when a task vanishes from `background_tasks_changed` without one, with the status of its last `task_updated`, else `unknown`.
- `Session.background: dict[str, dict]` (task id -> the start's data plus `ts` and, for a command, `command`), cleared when the session stops, starts or its harness process ends. `summary["background"]`: `{"count": n, "what": "the reviewer"|"a command"|"2 commands"|…}` or `None`.
- `background.waits_for(tasks: Iterable[dict], now: float) -> str`: "" when there is nothing to wait for. Counts what runs in the background, but not a command that is made to stay (`http.server`, `serve`, `server`, `watch`, `--reload`, `runserver`, `uvicorn`, `vite`, `nodemon`, `tail -f`, `npm start`, `npm run dev`) and none older than 60 minutes. Names: a round-table driver is "the reviewer", an agent "a subagent"; several of one sort "2 commands"; mixed "3 tasks".

- [ ] **Step 1:** `test_background_tasks_from_a_recorded_turn` (map the fixture): starts and ends in order, each once, with the tool ids of the steps, the failing command as `failed`, the subagent's `report` "20". `test_a_task_that_vanishes_ends_as_unknown`, `test_a_task_updated_only_ends_with_its_status`. In `tests/test_background.py` a table for `waits_for`, a dev server and a 61-minute-old command among it.
- [ ] **Step 2:** they fail. **Step 3:** implement the mapping and `waits_for`.
- [ ] **Step 4:** `tests/test_session.py`: `test_background_work_shows_in_the_summary`: a started command after `turn_done` -> state stays `idle`, `background == {"count": 1, "what": "a command"}`, the window is told; ended -> `None`; stop clears it. Fails, then implement.
- [ ] **Step 5:** the sidebar's badge of an idle chat says "Waiting for a command" while `background` is set. e2e `test_background_badge` with a fake message "background" (the fake adapter starts one task and ends it on "background done"). The chat view ignores the two kinds.
- [ ] **Step 6:** run `tests/test_background.py tests/test_claude_map.py tests/test_session.py tests/test_events.py tests/test_server.py`, the e2e test; commit "Show what a chat still runs in the background (ON-039)".

### Task 2: The feed

**Files:** Create `bridge/deck.py`, `tests/test_deck.py`. Modify `bridge/session.py`, `bridge/manager.py` (`on_record`).

**Interfaces:**
- Consumes Task 1's kinds and `waits_for`; `helper_call` and `helper_report` records; `Session.helper`.
- `Manager.on_record: Callable[[Session, dict], None] | None`, called for every appended record.
- `say_step(data: dict) -> str`: "Reading parser.py", "Editing parser.py", "Running pytest -q", "Searching for …", "Waiting for GLM 5.3" (the helper tool), else the step's title. One line, at most 120 characters.
- `reviewer_of(command: str) -> dict | None`: `{thread, stage, role, model, participant}` for a command that really runs `rt-codex.py` (it has `--thread` and `--stage`), else `None`.
- `turn_result(text: str) -> tuple[bool, str]`: the driver's JSON -> `(True, "Handed in. 2 objections still open.")` only when it says `"ok": true`; anything else `(False, "Ended without a turn: …")`.
- `DeckFeed(sessions, model_label, clock=time.time)` with `on_record(session, record)`, `on_change()`, `snapshot() -> dict`, `take_changes() -> dict | None`, `next_due() -> float | None`.
- An agent: `{id, kind: "chat"|"helper"|"subagent"|"reviewer", session, folder, harness, model, title, state, doing, since, of, seq, fresh, round}`; `state` one of `needs_you failed working waiting done stopped new`. A message: `{id, ts, kind: "handover"|"report"|"task"|"result"|"turn"|"ask"|"answer", from, to, from_name, to_name, from_harness, to_harness, text, session, seq}`; "you" is an id too.
- `snapshot()`: `{"seq": n, "full": true, "agents": [...], "messages": [...]}`. `take_changes()`: `{"seq": n + 1, "full": false, "agents": [changed or new], "gone": [ids], "messages": [new]}`.

- [ ] **Step 1: Failing tests** in `tests/test_deck.py`, driven by real `Session` objects with the fake adapter where a session's own state matters, and by records elsewhere:
  - states: new, working with `doing`, needs you with the ask as `doing`, answered, done (`fresh` until seen), stopped early, failed, waiting (helper open, reviewer in the background, command in the background), and the order when several fit
  - a stopped session leaves the list; a helper stays 60 s after its report although its session has stopped
  - a subagent in the foreground (its step), in the background (its task), and one inside another
  - a reviewer in the foreground and in the background, its result from the step's output or the named file; a refused turn; `sed -n 1,5p rt-codex.py` is no reviewer
  - messages: hand-over, report, failed report, task, result, both turns, ask, answer; one per event; 60 kept; text on one line, 300 characters at most
  - `take_changes()`: only what changed, `None` when nothing did, numbers without gaps; streamed text records change nothing after the first
  - a session resumed from an old log starts as done, not as new
- [ ] **Step 2:** they fail. **Step 3:** implement. **Step 4:** run them with `tests/test_manager.py`; commit "Keep a list of who is at work and what they hand each other (ON-039)".

### Task 3: The feed reaches the windows

**Files:** Modify `bridge/server.py`; test `tests/test_server.py`.

**Interfaces, produced:** op `deck_open` -> the snapshot, and this socket gets `{"type": "deck", …changes}` frames until `deck_close` or its end; changes are collected for 150 ms. A window that sees a gap in `seq` calls `deck_open` again.

- [ ] **Step 1:** `test_deck_frames`: open -> snapshot; a turn -> frames whose numbers follow on, only to the socket that opened it; close -> none. `test_a_lingering_helper_goes_by_itself` (a short stay through a constant): `gone` comes without another event.
- [ ] **Step 2:** fail. **Step 3:** implement; nothing runs while no window has the view open, except keeping the list. **Step 4:** pass; commit "Send the deck's changes to the windows that show it (ON-039)".

### Task 4: The view, in words

**Files:** Create `bridge/gui/js/deck.js`, `bridge/gui/js/decklayout.js`; modify `index.html`, `app.js`, `store.js` (`setView("deck")`), `style.css`; tests `tests/test_gui_layout.py` (layout, in Node), `tests/e2e/test_deck.py`.

**Interfaces:**
- `initDeck(el, ctx) -> {frame(msg), show(), hide(), lost()}`; `lost()` when the connection breaks.
- `layoutDeck({agents, folders, width, height}) -> {k, compact, walk, top, bottom, you, pits: [{folder, name, x, y, w, h, side, agents}], seats: Map<id, {x, y, w, pit}>, strip: [id], tables: [{id, x, y}]}`. Pure. Folders take turns left and right in the sidebar's order; a chat sits nearest the walkway, its helpers and reviewers beside it, at most two; subagents have no seat of their own (a count at their lead). From 7 folders or 13 seated agents `compact` is true. Whoever finds no place is in `strip`. An agent whose lead is in another folder or gone gets a seat in its own folder.
- The top line: "Deck", then a button per count (needs you, working, waiting, done) that jumps to the next such chat, then the look. The list on the right, "Passed between agents", newest first; below 900 px of width a strip under the picture.
- Each seat is a `button.deck-seat[data-agent]` with title, model, state word and what it is doing; a click opens the chat (a helper's own chat, a subagent's or reviewer's lead). Its label for screen readers has all of it.
- Sidebar: a button "Deck" above "Backlog" with the number of agents at work.

- [ ] **Step 1:** Node test `test_deck_layout`: 1 chat; 3 folders with the example of the design; 9 folders and 20 agents (nobody missing: seats + strip + counted subagents = all, no two seats overlap, all inside the picture); a lead in another folder; 0 agents.
- [ ] **Step 2:** e2e `tests/e2e/test_deck.py`: `test_deck_shows_a_working_chat_and_its_helper`; `test_deck_needs_you_and_the_count_jumps_there`; `test_deck_click_opens_the_chat`; `test_deck_text_is_text`; `test_deck_after_a_reload_and_a_gap` (drop a frame on purpose); `test_deck_done_stays_bright_while_only_the_deck_is_looked_at`.
- [ ] **Step 3:** they fail. **Step 4:** implement without any canvas drawing. **Step 5:** pass, with `-m e2e` as a whole; commit "Add the Deck, in words (ON-039)".

### Task 5: The picture

**Files:** Create `bridge/gui/js/deckscene.js`; modify `deck.js`, `style.css`; tests in `tests/e2e/test_deck.py`; `docs/spikes/deck/deck_cost.py`.

**Interfaces:** `createScene(stage) -> {resize(layout), draw(layout, agents, passing, seconds), dispose()}`; `deck.js` owns the clock: `motion` is `"full"` or `"still"`, decided once per opening by a WebGL probe (no context, or a renderer named SwiftShader or "Basic Render" -> `"still"`), and shown to tests as `el.dataset.motion`; `el.dataset.frames` counts drawings.

The model is `mockups/2026-12-23-deck/combined-deck-2d.html`: hull, forward windows, walkway, sunken areas, curved consoles with two screens, robots from behind while they work and facing you otherwise, a raised hand and a dashed amber line to you, the round table between two seats with the stage on it, capsules with a name for what is passed, and the last name staying between the two.

- [ ] **Step 1:** e2e `test_deck_stands_still_without_the_chip`: with `motion` still, a working chat draws once per change and never in between. `test_deck_moves_only_while_something_moves`: with `motion` forced to full, frames grow while a chat works, stop within a second when all are done, and stop when the view is left.
- [ ] **Step 2:** fail. **Step 3:** implement. **Step 4:** look at screenshots: the design's example, one chat, a round table, 9 folders, 1000 px and 700 px wide, a light theme.
- [ ] **Step 5:** `deck_cost.py`: percent of a core for calm, passing, still, all done, view left; write the numbers into the design. Over budget: make it cheaper before going on.
- [ ] **Step 6:** commit "Draw the deck and its crew (ON-039)".

### Task 6: Looks of your own

**Files:** Create `bridge/looks.py`, `bridge/gui/js/decklook.js`, `docs/looks.md`, `tests/test_looks.py`; modify `server.py`, `deck.js`.

**Interfaces:**
- `looks.list_looks(data_dir) -> [{name, title, problem}]`; `looks.read_look(data_dir, name) -> dict | str` (a cleaned description with picture names, or one sentence saying what is wrong). Format: `mockups/2026-12-23-deck/look/look.json`, plus `figures_from: "above"|"front"` and, per figure, optional `states` pictures.
- Route `GET /look/<name>/<file>?token=…`: only `.png .jpg .jpeg .webp` directly in that look's folder, at most 20 MB, named in its description. Ops `looks`, `look_get`. Setting `deck_look` ("" is the built-in one).
- With a look the seats are the look's; more folders than areas or more agents than seats go to the strip. Plates, rings in the harness's colour, state lights, the line to you, capsules, counts and the list are Bridge's own.

- [ ] **Step 1:** `tests/test_looks.py`: the mockup's file passes; missing picture, wrong types, numbers out of range, no areas, a path in a picture name, a 30 MB picture, broken JSON: one sentence each, never an exception; the route refuses `..`, other endings, other folders and a wrong token.
- [ ] **Step 2:** e2e `test_deck_with_a_look_of_ones_own`: a small look made of drawn pictures in the sandbox's data folder; choosing it moves the seats and keeps every plate; a broken one falls back and says why.
- [ ] **Step 3:** fail, implement, pass. **Step 4:** put the operator's own look, made of their art, into their data folder only (`%LOCALAPPDATA%\Bridge\looks\`), not chosen. **Step 5:** commit "Let the deck wear a look of your own (ON-039)".

### Task 7: Rules and records

- [ ] **Step 1:** the second rule of "Rules that would change" into `AGENTS.md`, this plan into its list; design (status, results, what changed), ON-039 agent notes, `docs/spikes/README.md`.
- [ ] **Step 2:** the whole suite, `-m e2e` too. **Step 3:** commit "Record the deck (ON-039)".

## Left for later, on purpose

3D and its toggle; the deck in a window of its own; replay; the graphics chip after Remote Desktop.
