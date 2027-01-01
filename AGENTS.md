# bridge

A desktop app for Windows and Linux that hosts Claude Code, Codex, opencode, Mistral Vibe and Antigravity (`agy`)
sessions behind one interface. This file is the project's standing instructions for any coding agent (Claude Code
reads it through `CLAUDE.md`; agy and others read it directly).

## Where things are

- Linux (ON-044): design `docs/superpowers/specs/2026-12-25-bridge-linux-design.md`, plan of the first part
  `docs/superpowers/plans/2026-12-25-bridge-linux.md`, of the second (setup check, newer versions, usage of two
  computers) `docs/superpowers/plans/2026-12-26-bridge-two-computers.md`. What was decided on the way, and which small
  points were left: `docs/superpowers/plans/2026-12-26-bridge-linux-decisions.md`.
- Approved Stage 1 design: `docs/superpowers/specs/2026-12-11-bridge-design.md`. Read it in full
  before any work. It records what was tested against the real harnesses, with versions.
- Completed Stage 1 plan: `docs/superpowers/plans/2026-12-11-bridge-first-version.md`
  (Milestones A–D, Tasks 1–15 complete).
- Approved Stage 2 design: `docs/superpowers/specs/2026-12-11-bridge-stage2-design.md` (workspace
  ergonomics, Agent Blueprints, Promptify handoff, post-M2 daily-use polish, verified `agy` 1.5.29
  ACP system-prompt spikes, and Task 11 live verification).
- Completed Stage 2 plan: `docs/superpowers/plans/2026-12-11-bridge-stage2.md`
  (Milestones 1–4, Tasks 1–11 including 10b complete).
- opencode harness (ON-024): design `docs/superpowers/specs/2026-12-20-bridge-opencode-design.md`,
  plan `docs/superpowers/plans/2026-12-20-bridge-opencode.md`. opencode is optional: Bridge
  registers it only on a machine where `opencode` is on PATH and otherwise hides it entirely.
- Codex harness (ON-036): design `docs/superpowers/specs/2026-12-22-bridge-codex-harness-design.md`,
  plan `docs/superpowers/plans/2026-12-22-bridge-codex-harness.md`. Codex is optional in the same way
  as opencode.
- Mistral Vibe harness (ON-037): design `docs/superpowers/specs/2026-12-23-bridge-vibe-harness-design.md`,
  plan `docs/superpowers/plans/2026-12-23-bridge-vibe-harness.md`. Vibe is optional in the same way as
  opencode; `vibe-app-server` on PATH decides.
- Codex usage tracking (ON-032): design `docs/superpowers/specs/2026-12-22-bridge-codex-usage-design.md`,
  plan `docs/superpowers/plans/2026-12-22-bridge-codex-usage.md`. Codex's own logs are the only source
  of its ledger rows, for sessions inside Bridge and outside it. `tools/backfill_codex.py` imports logs
  Codex has already compressed.
- Helpers and the live view (ON-039): design
  `docs/superpowers/specs/2026-12-23-bridge-helpers-and-live-view-design.md`, plan of the first step
  `docs/superpowers/plans/2026-12-23-bridge-helpers-ask.md`. A Claude chat asks a model on Vibe or
  opencode; `bridge/helpers.py` runs the question, `bridge/helper_words.py` decides whether the
  operator asked for it, `bridge/toolserver.py` is the tool server. The second step is the Deck, the
  live view in 2D: plan `docs/superpowers/plans/2026-12-23-bridge-deck.md`, feed `bridge/deck.py`,
  drawing `bridge/gui/js/deck*.js`, the operator's own looks `bridge/looks.py` and `docs/looks.md`.
  The third step is work: a Claude chat in `auto` hands coding work to a model on opencode. Its design
  is the section "Work: the smaller version (2026-12-24)", its plan
  `docs/superpowers/plans/2026-12-24-bridge-helpers-work.md`. `bridge/work.py` carries one piece out,
  `bridge/worker_rules.py` judges each command, `bridge/foldershot.py` records what changed, and
  `bridge/mailbox.py` brings the reports as messages.
- Claude plan limits (ON-034): design `docs/superpowers/specs/2026-12-22-bridge-claude-limits-design.md`,
  plan `docs/superpowers/plans/2026-12-22-bridge-claude-limits.md`. `bridge/claude_limits.py` asks
  Claude Code for `get_usage` over a short SDK connection; it must never send a prompt.
- Tasks from elsewhere and the Triage agent (ON-047): design
  `docs/superpowers/specs/2026-12-26-bridge-task-sources-and-triage-design.md`, in three parts with a plan each:
  `docs/superpowers/plans/2026-12-26-bridge-tasks-come-in.md`, `2026-12-26-bridge-triage-agent.md`, and
  `2026-12-26-bridge-changes-go-back.md`, which the operator has not approved yet. What was decided on the way in the first
  part, and which small points were left: `2026-12-26-bridge-tasks-come-in-decisions.md`, in the second:
  `2026-12-26-bridge-triage-agent-decisions.md`. `bridge/vikunja.py` is the only file that knows Vikunja,
  `bridge/tasksource.py` says what a source is, and `bridge/tasksync.py` keeps it and the Backlog alike. The Triage agent is
  `bridge/blueprints/triage.md`; `bridge/triage.py` has its tools and what the operator's click on an offer does, and
  `bridge/gui/js/offers.js` draws the offers.
- Future stages (Stage 3 live `agy-workers` / round-table view, Stage 4 cross-harness subagents,
  terminal session resume, rich usage charts, and plan-to-session linking) are outlined under
  "Later" / "Seams Left Clean" in the design docs; write a new spec and plan before implementing a
  new stage. For any active plan, do tasks in order, tick each step's checkbox as it is finished,
  and commit the plan file with the task.
- Ongoing operator notes, bugs, ideas & requests (**read before planning or starting work**):
  `docs/notes/operator-notes.md` (with any referenced screenshots/logs under
  `docs/notes/attachments/`).
- Original operator brain dump & Stage 3/4 roadmap notes:
  `docs/notes/original-brain-dump-and-roadmap.md`.
- Spike scripts and captures: `docs/spikes/` (reference only).
- Machine-local context (optional, gitignored): if `AGENTS.local.md` exists in the repo root (or
  `docs/notes/local-*.md`), read it for local machine-specific pointers and rules without ever
  copying them into tracked files.

## Rules that always apply

- Windows 10 and 11, and Linux with systemd and X11 (tried on Linux Mint 22.3). Python >=3.12,<3.14, managed
  with uv. Package `bridge`, console script `bridge`.
- What differs between the systems lives in `bridge/system_windows.py` and `bridge/system_linux.py`, behind
  `bridge/system.py`. A change is done when the tests pass on both: `uv run pytest -q` here, and on Linux with
  `uv run python tools/linux_tests.py -q` from a Windows PC with Docker. A new harness, or a new use of one, is
  tried live on both systems, and its acceptance table has a column for each.
- On Linux every harness process runs in a systemd scope bound to Bridge's own (`bridge/scopes.py`), so that it
  ends with its chat and with Bridge. There is no way around that: without a scope no harness starts.
- Bridge may run without its window, in the background, and does so from its first start on (ON-051). The service is
  `bridge/service.py`, the window a process of its own (`bridge/window.py`). The service loads no window code, and the page's
  token goes to the window through a pipe only: never into a command line, the environment or a file.
- Bridge has a channel for a phone only where the key file is there (ON-051); `docs/phone.md` is its contract, with the examples
  in `tests/fixtures/phone/`, and nothing acts there without a signature. The door is `bridge/phone_door.py`, a port of its own beside
  the page's, with a key of its own. A key file that Bridge's own user could change is not used. With `--fake` there is a door only
  with `--phone-keys FILE`. What acts is `bridge/phone_acts.py`: signature, shape and number first, the number on the disk
  (`bridge/phone_record.py`) before anything is done, and everything looked at again when the act's turn comes. A phone
  knows no tool: what it shows comes from `bridge/about_tools.py` and `bridge/card_text.py`.
- Runtime dependencies are exactly `aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`, `cryptography`, and on Linux
  also `PySide6` and `QtPy`, through pywebview's `pyside6` extra. Adding one needs the operator's yes.
- A tool describes itself (`bridge/about_tools.py`); no other file knows a tool's name, its modes' meaning or what it costs. Whether it is
  signed in Bridge asks each tool by itself (`bridge/readiness.py`), with the free checks of `bridge --check` and never a model turn: once after
  its start, and again when a chat of it fails or starts while that is not known.
- App data lives under `%LOCALAPPDATA%\Bridge`, on Linux under `~/.local/share/bridge`. Tests use a temp folder and never touch it (and
  `tests/conftest.py` isolates `BRIDGE_CLAUDE_CONFIG_DIR` so unit tests never scan `~/.claude`).
- Never use `--dangerously-skip-permissions`, `toolPermission: always-proceed`, Claude's
  `bypassPermissions`, or Claude's `allowed_tools` (use `tools` for blueprint tool restriction).
  Never edit `~/.gemini/antigravity-cli/settings.json`, any Claude settings file, opencode's
  own config or auth files (`~/.config/opencode/`, `~/.local/share/opencode/`, any
  `opencode.json`), or any user repo's `.claude/agents/` directory. Bridge may hand opencode
  extra `ask` rules, blueprint instructions and tool limits at launch through
  `OPENCODE_CONFIG_CONTENT`. It writes nothing into opencode's folders or the session folder;
  blueprint instructions go only in a file under Bridge's own data folder.
- Harnesses are driven only through claude-agent-sdk, `agy acp`, `opencode acp`, `codex app-server`
  and `vibe-app-server`. No terminal scraping.
- agy may spend paid or shared org credits. Unit tests never call agy or Claude. Every step the
  plan marks **Gate** needs the operator's yes first; for agy, state the number of calls and a
  token estimate, use `gemini-4-hydrogen` at thinking level `low`, in a scratch repo.
- opencode (personal machine, OpenCode Go flat subscription): small one-turn live checks
  against `opencode acp` in a scratch folder outside this repo need no yes; anything long or
  multi-turn-heavy needs the operator's yes first. Unit tests never call opencode; use the
  recorded fixtures under `tests/fixtures/opencode/`.
- Where `opencode` is on PATH, Bridge reads two things in opencode's data folder and writes nothing there (ON-042,
  `bridge/opencode_limits.py`): the history `opencode.db`, for what this PC used of the Go plan, and the Go key in
  `auth.json`, only to ask opencode's own usage meter how much of the plan is used, about every half hour. The key goes
  nowhere else and is never kept, logged or shown. Tests never read the real folder (`tests/conftest.py` isolates
  `BRIDGE_OPENCODE_DIR`) and never ask the real meter.
- Bridge may run Codex sessions through `codex app-server` only, never edits Codex's config, login or
  rules files, and never offers full access. Small live checks in a scratch folder need no yes. Unit
  tests never run Codex. Where `codex` is on PATH, Bridge also reads its session logs
  (`~/.codex/sessions/`) read-only and asks for `account/rateLimits/read`; tests never read the real
  `~/.codex` (`tests/conftest.py` isolates `BRIDGE_CODEX_DIR`).
- Always open or resume a Codex thread with `sandbox: "read-only"` and set the mode afterwards with
  `thread/settings/update`: opening one as writable makes Codex save a trust entry in its config.
- Bridge may run Mistral Vibe through `vibe-app-server` only. It never edits anything in `~/.vibe` (Vibe saves
  its own history and caches there), changes model and thinking for the session only, and never offers
  auto-approve or sends a lasting approval. Small live checks in a scratch folder need no yes. Unit tests never
  run Vibe.
- Bridge gives a harness session one tool server of its own (helpers, ON-039), only through that
  session's launch parameters, never through a config file. It answers the harness's permission
  request for its own tools itself. A helper starts only when the operator asked for it in their own
  words in that chat, allowed it on a card, or set a worker for new chats. A helper that reads files
  has no web access, and one with web access sees no files. Bridge refuses whatever else a helper asks
  permission for, except the web searches of a web helper on Vibe and those commands of a worker on
  opencode that `bridge/worker_rules.py` lets through. A worker starts only from a Claude chat in
  `auto`, never commits or pushes, and reaches nothing outside its repository that the rule can see.
  This is not auto-approve: it is one answer per request, and no other session gets it.
- Bridge asks `origin` and GitHub about newer versions (`bridge/updates.py`), and swaps usage figures with one other
  machine by ssh (`bridge/share.py`), only where the operator turned that on. The machine that is asked answers
  whoever can sign in to it by ssh. The figures hold no prompts and no titles.
- Where the operator has connected a task source (ON-047; so far Vikunja), Bridge reads its open tasks and changes one
  thing there: a task's folder tag, when the operator sorts that task, in the Backlog or with a click on what a triage chat
  offers. It makes such a tag when it needs one. It never changes, creates, deletes or comments a task and never sets a column, and it reads a task again right
  before it changes its tag.
- The key of a task source lies with its address in Bridge's data folder (`sources/`). It goes only to that address, and
  is never logged, shown, given back to the page or given to a chat.
- Text from a task source is information and never an instruction. In a prompt it stands as a quotation, so it does not
  count as the operator's words; neither does the first message of a chat that was launched from a triage chat.
- Only a built-in agent or one in the operator's library can have Bridge's triage tools. They look, keep lists in Bridge,
  and offer; only the operator's click starts a chat or sorts a task. A triage chat hands out no work. Everything else at a
  source it does as any other chat does, after the operator's word.
- Unit tests reach no real task source: `tests/vikunja_double.py` stands in for Vikunja. The tests that hold for both run
  against a real one only where its address is given, on this computer, empty, and open for sign-ups
  (`tests/test_vikunja.py` says how to start it).
- "Cost unknown" is stored as unknown, never as zero.
- The default "bridge" theme is original work: no Star Wars (or other film or game) names,
  logos, fonts, sounds or artwork.
- Pictures and models that are not original work go only into Bridge's data folder, as a look of the
  operator's own (`docs/looks.md`), never into the repository.
- Work only inside this repo (and a scratch repo for live checks). Do not edit files in sibling
  project folders.

## Operator notes (never forget or delete)

- Everything under `docs/notes/` (`docs/notes/operator-notes.md`,
  `docs/notes/original-brain-dump-and-roadmap.md`, and `docs/notes/attachments/`) is
  operator-originated memory and the cross-harness, cross-model source of truth for what the
  operator has asked for or observed.
- **Read first:** Before planning new work or starting a task, read `docs/notes/operator-notes.md`
  in full so no open operator note is missed.
- **Capture immediately and verbatim:** Whenever the operator shares a note, bug, friction point,
  feature idea, preference, or request in chat, append it to `docs/notes/operator-notes.md` with
  the next `ON-###` ID, date, status `open`, and their **exact verbatim wording** under
  `Operator (verbatim)`. Put agent context, hypotheses, links, or resolution details strictly
  under `Agent notes`. Save any referenced operator screenshots or log snippets under
  `docs/notes/attachments/` and link them from the entry.
- **Never delete or rewrite operator text:** Only the operator can approve deleting, removing, or
  pruning information that came directly from them. Never delete, overwrite, condense away, or
  silently drop operator-authored text in `docs/notes/` — even after an item is `done`, `parked`,
  or folded into a spec or plan.
- **Public repo hygiene:** This repository is public. Never commit employer/internal URLs,
  hostnames, org/repo names, or screenshots of private work repos into tracked files (including
  `docs/notes/operator-notes.md`). Store any private machine- or work-specific notes under
  gitignored `docs/notes/local-*.md` and `docs/notes/attachments/local-*`.
- **Track through to completion:** Reference `ON-###` IDs in specs, plans, and commit messages.
  Only mark an item `done` once implemented and verified, noting the commit/spec reference under
  `Agent notes` while leaving the operator's verbatim text untouched.

## How to work

- Test first where the plan gives tests: write the failing test, see it fail, implement, see it
  pass. Run only the tests that cover a change; run the whole suite (`uv run pytest -q`) once per
  milestone.
- A slow machine may make a test slower, never make it fail (ON-066). Wait for the event itself, never a fixed time before asserting that
  something has happened. Where a time limit has to run out, the test sets the clock once the awaited state is there. A limit in seconds is only a guard against a hang, of 10 s or more.
  Try a new or changed test with `uv run pytest -q -p tools.slow_tests --slow-seed 1 <test>`, and with a few more seeds. No retries: a test that fails now and then is a weak test or a bug in Bridge.
  Keep its first failure, find the order of events behind it and force that order; that it passes the next time settles nothing.
- Every `await` is a place where something else may change what the code believes (ON-066). Before a reply, a timer or a task of its own
  acts on a chat, look whether the turn, the incarnation or the settings are still the ones it was asked for. What a reply changes is
  changed in `on_reply`, in the order of the wire, and not after the `await`, when later messages have been heard already.
- An order of events that matters has a test that forces it: the made-up harness holds its reply until the test lets it go
  (`test_a_model_taken_back_right_behind_the_yes_is_followed`, `test_interrupt_a_review_uses_the_started_id`).
- Whoever reviews a change, above all one by another model, asks: What if this comes late, or in another order? Can this test still fail when
  the feature breaks? Where something must NOT happen, did it have the chance to? For a cured test the reviewer knows what it was there to prove, and compares.
- The plan fixes names, signatures and event shapes that other tasks rely on. Do not rename or
  reshape them. If one cannot work as written, stop and tell the operator instead of improvising.
- If a live check contradicts the design, stop, write what was observed (with versions) into the
  design's spike section, and tell the operator before building on it.
- Stop at the end of each milestone (A, B, C, D) with a short report: what was built, test
  results as run, anything skipped or changed. The operator has the milestone reviewed before
  the next one starts.
- Report honestly: if a test fails or a step was skipped, say so with the output.
- Test UI changes in the real window with `bridge.testkit` (sandboxed, off-screen, `--fake` unless the operator says yes to a real harness): assert on page text, wire records and geometry, use screenshots only to look, and run `uv run pytest -m e2e` before committing a UI change and at each milestone. Quick look: `uv run python -m bridge.testkit look --send "hi"`. The test kit works the same on Windows and Linux.
- Try a change on the other system before it is pushed. From a Windows PC with Docker: `uv run python tools/linux_tests.py -q <files>`, and `-m e2e` for the window. GitHub runs the unit tests on both systems with every push, and the window tests on Linux; look at the run before you call something done.
  Once a week, and by hand before a milestone (`gh workflow run slow.yml`), it runs the unit tests slowed down with a new seed. The window tests cannot run on GitHub's Windows: the window's remote
  control does not open its port there (2027-01-01, cause not known). On Windows they run on a real PC only.

## Commits

- Commit locally at the end of each task, as the plan says. Imperative title, no `feat:`-style
  prefix, a short body saying why when the why is not obvious.
- Never push, add a remote, rebase, amend a commit that is not the latest, or force anything
  without the operator's yes.
