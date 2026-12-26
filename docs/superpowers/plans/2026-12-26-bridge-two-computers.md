# Bridge on two computers, part 2 Implementation Plan (ON-044)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** the design is approved (ON-044, 2026-12-25); the operator gave one yes for all gates of both parts on that evening. Built inline, with one fresh reviewer at the end.

**Goal:** Bridge says what is missing on a computer, offers a newer version that passed its tests and installs it with one click, and counts the usage of two computers together.

**Architecture:** `bridge/check.py` looks at the computer and prints lines. `bridge/updates.py` asks git and GitHub and moves the checkout; `bridge/after.py`, a small program outside Bridge, starts the next Bridge once the old one is gone. `bridge/share.py` builds this computer's figures, takes the other's, and swaps them over one ssh call; the ledger keeps the other's turns apart by a new column.

**Tech Stack:** Python 3.12, git, ssh, sqlite, aiohttp, plain JS, pytest with real git repositories in temp folders.

**Spec:** `docs/superpowers/specs/2026-12-25-bridge-linux-design.md`, sections 7, 8 and 9, and the last rule of section 11.

## Global Constraints

- Both new switches are off until the operator turns them on: `look_for_updates` false, `other_computer` empty. Without them Bridge makes no new connection, and nothing in the page changes but the section "Computers" in Settings.
- No new dependency. On Windows `flash.py`, `jobobject.py`, `procjob.py`, `webview_guard.py` stay as they are.
- Nothing of a chat leaves the computer: no prompts, titles, chat ids, addresses, account names or keys. What is swapped is listed in Task 5.
- Unknown costs stay unknown, never zero. Figures of an earlier month are not added to this one.
- An update never touches a checkout that is on another branch than `main`, has changed files, or has commits of its own.
- Unit tests start no harness, no ssh, and make no connection. Git is real, in temp folders.
- This repository is public: no machine names, addresses or use figures.
- Exact values: look for a newer version after the start and every 6 hours; swap usage after the start, every 10 minutes while a window is open, and when the Usage tab opens; ssh gives up after 30 s; the last 31 days of turns; GitHub's two jobs are named `windows` and `linux`.
- **Both:** as in part 1, `uv run pytest -q <files>` and `uv run python tools/linux_tests.py -q <files>`.

## Review Focus

1. **The network is gone or slow** while Bridge looks for a version or swaps usage: nothing in the page waits, nothing is logged as a crash, the last figures stay with their time.
2. **The update fails half-way** (no network for the packages, a file in use, the new version does not start): the operator still has a Bridge that starts, and reads what happened.
3. **Chats are at work** when the operator clicks "Update and restart", or a message is half typed: Bridge asks first.
4. **The two computers have different versions** of Bridge, or clocks and time zones that differ, or it is the first of the month on one of them.
5. **Both computers ask each other**, the same turns come twice, or a computer changes its name: nothing is counted twice.

## Files

| File | For |
|---|---|
| `bridge/check.py` (new) | the setup check |
| `bridge/updates.py` (new) | is there a newer Bridge, may it be installed, install it |
| `bridge/after.py` (new) | waits for the old Bridge to end, starts the new one, says it if that fails |
| `bridge/share.py` (new) | this computer's figures, the other's, and the swap |
| `bridge/usage.py` (new) | what `usage_summary` counts today, taken out of `server.py`, and the sum of both |
| `bridge/gui/js/computers.js` (new) | the bar for a newer version, the section in Settings, the words about the other computer |
| `ledger.py`, `paths.py`, `app.py`, `server.py`, `system_windows.py`, `system_linux.py`, `usage.js`, `composer.js`, `settings.js`, `app.js`, `index.html`, `style.css` | what the tasks name |

---

### Task 1: The setup check

**Files:** Create `bridge/check.py`, `tests/test_check.py`. Modify `bridge/app.py`, `README.md`.

**Interfaces:** Produces `Line(state: "ok" | "note" | "missing", what: str, said: str, do: str = "")`; `async look(ask: Ask, which: Callable[[str], str | None], home: Path, environ: Mapping[str, str]) -> list[Line]` with `Ask = Callable[[list[str]], Awaitable[tuple[int, str]]]` (exit code and output; -1 when it did not end within 15 s); `as_text(lines) -> str`; `TRIED: dict[str, str]`; `main() -> int` (1 when a line is `missing`, else 0).

- [x] **Step 1: Failing tests** with a fake `ask` and `which`: every harness there, signed in and of the tried version gives `ok` lines such as `Claude Code 2.1.358, signed in`; another version stays `ok` and names the tried one; not on PATH gives a `note` with the install command of this system; not signed in gives a `note` with `claude`, `codex login`, `opencode auth login` or `vibe --setup`. No harness at all that can be used is `missing`. A program that hangs or answers rubbish says so and stops nothing. An address, an account name or a key in an answer (`{"loggedIn": true, "email": "a@b.c"}`) is in no line. On Linux: no user session is `missing` with the reason of `system.cannot_hold()`; a missing library is `missing` with its command; a menu entry whose PATH lacks a folder of this terminal's is a `note` with `uv run python tools/make_shortcut.py`; no menu entry is a `note` with the same command. `uv run bridge --check` opens no window, takes no place on the data folder and writes nothing there.
- [x] **Step 2:** They fail. **Step 3: Implement.** Sign-ins: `claude auth status` (JSON `loggedIn`), `codex login status` (exit code), `opencode auth list` (a line with a provider), Vibe over `read_vibe_limits` (its error names the missing key). `agy` is only named with its version. All of them side by side.
- [x] **Step 4: Both:** `tests/test_check.py`. Then the real one on both computers.
- [x] **Step 5:** README: `uv run bridge --check` in "Setup". Commit "Say what Bridge lacks on a computer (ON-044)".

### Task 2: Is there a newer Bridge?

**Files:** Create `bridge/updates.py`, `tests/test_updates.py`. Modify `bridge/paths.py` (`look_for_updates`, a bool; `other_computer`, a text that is empty or fits `[A-Za-z0-9_][A-Za-z0-9._@:\[\]-]*`, refused otherwise), `tests/test_paths.py`.

**Interfaces:** Produces `State(kind: "none" | "ready" | "testing" | "failed_tests" | "blocked" | "unknown", said: str, sha: str = "", titles: tuple[str, ...] = (), at: float = 0.0)`; `class Updates(repo: Path, tests: Callable[[str, str], Awaitable[bool | None]] = passed_on_github)` with `async look() -> State`; `async passed_on_github(slug: str, sha: str) -> bool | None` (None: not finished, or nobody knows); `slug_of(url: str) -> str | None` for `https://github.com/a/b(.git)` and `git@github.com:a/b(.git)`.

- [ ] **Step 1: Failing tests** with a bare `origin` and a clone: the same version is `none`; a newer one that passed is `ready` with its commit titles, newest first, at most 20; one whose tests run is `testing`, one that failed `failed_tests`, both without an offer; the clone on another branch, with a changed tracked file, or with a commit of its own while `origin` has another, is `blocked` and says which of the three; untracked files block nothing; a clone that is only ahead is `none`; no network, no `origin`, no git, no checkout is `unknown` with the reason, and never an exception. `look` changes nothing but `refs/remotes/origin/main` and objects: `HEAD`, the index and the files are as before. `passed_on_github` against a local aiohttp server: both jobs `success` is True, one `failure` or `cancelled` False, one missing or running None, an error None.
- [ ] **Step 2:** They fail. **Step 3: Implement.** Git runs in a thread with `GIT_TERMINAL_PROMPT=0` and a limit of 60 s. The answer of GitHub is asked without a key, with the user agent `bridge`.
- [ ] **Step 4: Both:** `tests/test_updates.py tests/test_paths.py`. **Step 5:** Commit "Know when there is a newer Bridge (ON-044)".

### Task 3: Update and restart

**Files:** Modify `bridge/updates.py`, `bridge/system_windows.py`, `bridge/system_linux.py`, `bridge/app.py`. Create `bridge/after.py`, `tests/test_after.py`; extend `tests/test_updates.py`, `tests/test_system.py`.

**Interfaces:** Consumes `Updates.look`. Produces `async Updates.install(sha: str) -> None` (raises `UpdateError(str)`; afterwards the checkout is at `sha`); `system.start_after(argv: list[str]) -> None`, which starts a program that outlives Bridge; `next_start(repo: Path, args: list[str]) -> list[str]`: the argv of `after.py`; in `app.py` `Hooks.restart_hook: Callable[[], None] | None`, which starts it and closes the window.

- [ ] **Step 1: Failing tests.** `install` moves `main` to exactly `sha` with `--ff-only`, and refuses with words when `look` would not say `ready` for it any more. When `uv.lock` or `pyproject.toml` differ, the packages are fetched first, in a folder of their own that is deleted afterwards; if that fails the checkout has not moved. `after.py`, run as a program by the Python that `.venv` was made from: it waits until the given process has ended, at most 90 s, then runs the command in the given folder; when that ends within 60 s with another code than 0, it writes its output to the log it was given and tells the operator (a stand-in for the message in the test). Bridge started with `--fake --offscreen --data-dir X` and told to restart ends, and a second one with the same arguments opens on `X` (in `tests/e2e/test_window_life.py`, on both systems).
- [ ] **Step 2:** They fail. **Step 3: Implement.** `after.py` uses the standard library only and imports nothing of Bridge. Windows: a shortcut in the data folder, written with the code of `tools/make_shortcut.py` (moved to `bridge/shortcut_windows.py`), handed to `explorer.exe`; Linux: `scopes.outside`. The command is `uv run --project <repo> bridge <the same arguments>`, with `uvw` on Windows; `uv` comes from the variable `UV` or the PATH.
- [ ] **Step 4: Both:** the named files, and `-m e2e tests/e2e/test_window_life.py`. **Step 5:** Commit "Install a newer Bridge and start it (ON-044)".

### Task 4: The page: a newer version

**Files:** Create `bridge/gui/js/computers.js`, `tests/test_gui_computers.py`. Modify `server.py`, `index.html`, `style.css`, `settings.js`, `app.js`, `tests/test_server.py`, `tests/e2e/test_scenarios.py`.

**Interfaces:** Ops `update_state` → `{"state": {...}, "on": bool}` and `install_update` `{sha}` → `{}` or an error; the push `{"type": "update_state", "state": {...}}`.

- [ ] **Step 1: Failing tests.** The service looks after its quiet start and every 6 hours, only while `look_for_updates` is on, and at once when it is turned on. A bar above the panes says `A newer Bridge is ready` with `What is new` (the titles), `Update and restart` and `Later` (hides it until the next version or start). With a chat at work or an unsent text the click asks first and names how many chats work. While it installs, the buttons are off and the bar says so; an `UpdateError` shows its words there and leaves everything usable. Settings has the section "Computers": the check box `Tell me about newer versions`, and below it in one line what the last look said. With the switch off there is no bar and no connection.
- [ ] **Step 2:** They fail. **Step 3: Implement.** **Step 4: Both:** the named files and `-m e2e tests/e2e/test_scenarios.py`. **Step 5:** Commit "Offer a newer Bridge in the window (ON-044)".

### Task 5: The figures of a computer

**Files:** Create `bridge/usage.py`, `bridge/share.py`, `tests/test_usage.py`, `tests/test_share.py`. Modify `bridge/ledger.py`, `server.py`, `app.py`, `system_linux.py`, `tests/test_ledger.py`.

**Interfaces:** `usage.Counter(...)` with `async summary(now) -> {"today", "month", "month_by_harness"}`, which `server.py` uses for `usage_summary` with the same answer as today. Ledger: a column `machine TEXT` (NULL is this computer); every method of today means this computer; `totals(..., machine: str | None = None)` with `"*"` for all; `own_turns(since: float) -> list[dict]`; `take_turns(name: str, rows: list[dict], since: float) -> int` replaces that computer's rows from `since` on. `share.VERSION = 1`; `async share.own(counter, ledger, now) -> dict`; `share.take(ledger, data_dir, figures: dict, now) -> None` (raises `NotUnderstood(str)`); `share.others(data_dir, now) -> list[dict]`.

What is swapped: `{"version": 1, "computer": <a random id made once>, "name": <host name>, "at": <seconds>, "month": "2026-12", "today": "2026-12-26", "month_by_harness": {harness: {"dollars" | "quota_dollars", "unknown_turns", "turns"}}, "today_total": {...}, "turns": [[number, ts, harness, model, effort, folder, input, output, cache read, cache write, thinking, dollars, source], …]}`.

- [ ] **Step 1: Failing tests.** `usage_summary` answers byte for byte what it did for a ledger with every harness in it. An old ledger file gets the column. Rows of another computer change no answer of today's methods, and appear with `machine="*"` or its name. Taking the same figures twice changes nothing; a turn that is gone over there is gone here too; a computer with a new name is still the same one, by its id. Figures of last month add nothing to this month, and those of yesterday nothing to today. An unknown cost arrives as unknown. In the text of what is sent there is no chat id, title or harness session id. A higher version raises `NotUnderstood` that names which computer needs the newer Bridge; rubbish, too much of it (over 20 MB), or its own figures raise it too, and nothing is stored.
- [ ] **Step 2:** They fail. **Step 3: Implement.** `uv run bridge --share-usage` reads the other's figures from its input if there are any, prints its own as one line of JSON and nothing else, and needs no running Bridge; it reads Codex's logs first, as a running Bridge does. A start of Bridge on Linux with its usual data folder writes `<data folder>/usage-share` (0700): `exec <uv> run --no-sync --quiet --project <repo> bridge --share-usage`.
- [ ] **Step 4: Both:** the named files, `tests/test_server.py`. **Step 5:** Commit "Count for another computer too (ON-044)".

### Task 6: Swap them

**Files:** Modify `bridge/share.py`, `server.py`, `tests/test_share.py`, `tests/test_server.py`.

**Interfaces:** `class share.Swap(counter, ledger, data_dir, address: Callable[[], str], run=run_ssh)` with `async now() -> State(kind: "off" | "ok" | "failed", said: str, at: float)`; `run_ssh(address, text) -> str`. `usage_summary` gains `"computers": [{"name", "at", "today", "month_by_harness"}]` and its own numbers become the sum; `usage` takes `computer` (`"*"` when left out and there is another one).

- [ ] **Step 1: Failing tests** with a fake `ssh` program on PATH that records its arguments and its input: it is called as `ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o ClearAllForwardings=yes -- <address> '~/.local/share/bridge/usage-share'` and killed after 30 s; its own figures go in, the other's come back and are taken; a greeting of the login shell before the line of JSON does no harm; "connection refused", a wrong answer, a missing command (exit 127) and a time-out each say something a person can use, keep the last figures and never raise. Two swaps at once are one. Without an address nothing is started. The sum: dollars that are unknown on one side and known on the other are the known ones with that many unknown turns; a harness that only one computer has is there.
- [ ] **Step 2:** They fail. **Step 3: Implement** with the loop of `server.py` for limits as the pattern: after the quiet start, every 10 minutes while a window is open, and with op `swap_usage`. **Step 4: Both.** **Step 5:** Commit "Swap usage with one other computer (ON-044)".

### Task 7: The page: usage of both

**Files:** Modify `usage.js`, `composer.js`, `store.js`, `computers.js`, `settings.js`, `index.html`, `style.css`, `tests/test_gui_*.py`, `tests/e2e/test_scenarios.py`.

- [ ] **Step 1: Failing tests.** The status line's dollars and "today" are the sum; the tooltip names the parts: `this computer $12.40 · <name> $3.10 (as of 14:05)`, with the day when it is not today. The Usage tab has a choice `All computers`, `This computer`, `<name>` as soon as there is another one, and not before. The cap counts the sum. Settings, under "Computers": the address with its help text, and what the last swap said. With one computer the page is as before.
- [ ] **Step 2:** They fail. **Step 3: Implement. Step 4: Both**, with `-m e2e`. **Step 5:** Commit "Show the usage of both computers (ON-044)".

### Task 8 (Gate): Live, with both computers

- [ ] **Step 1:** `uv run bridge --check` on both.
- [ ] **Step 2:** The address set on the Windows PC, in a Bridge from this branch with a copy of the ledger: the sums match what each computer counts for itself; the second swap changes nothing; with the other computer unreachable the figures stay.
- [ ] **Step 3:** An update from `main`: a newer commit there is offered on the Linux machine only after its tests passed, installs with one click, and Bridge opens again. The same on Windows with a scratch clone.
- [ ] **Step 4:** The last rows of the design's acceptance table.

### Task 9: Finish

- [ ] **Step 1:** Every suite on both systems, `-m e2e` on both, both GitHub jobs. **Step 2:** README, and the last rule of section 11 in `AGENTS.md`. **Step 3:** A fresh reviewer; what it finds is fixed, each with a test. **Step 4:** ON-044 in the operator notes, and the report.
