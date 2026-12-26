# Bridge on Linux, part 1 Implementation Plan (ON-044)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** approved by the operator on 2026-12-25, together with the design, with one yes for all gates (ON-044).

**Goal:** Bridge starts from the Mint menu in a window of its own and runs Claude Code, Codex, opencode and Mistral Vibe there, with helpers and workers, as safely as on Windows, while nothing changes on Windows.

**Architecture:** The rest of Bridge asks `bridge/system.py`, which takes everything from `bridge/system_windows.py` (today's code) or `bridge/system_linux.py`. On Linux every harness process runs in a systemd scope bound to Bridge's own, and the window is pywebview's Qt side with PySide6. The same tests run on both systems: on Linux in a container on the Windows PC, and on GitHub.

**Tech Stack:** Python 3.12, pywebview 6.2 (WebView2; on Linux Qt WebEngine through PySide6), systemd 255 user scopes on cgroup v2, asyncio, plain JS, pytest, Docker for test runs, GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-25-bridge-linux-design.md`. This plan covers sections 1 to 6, 10, 13, the tests on GitHub from section 8, and all of section 11 but its last rule: steps 1 and 2 of its order of work. **Part 2** (the setup check, newer versions, usage of both machines) gets a plan of its own when this one works.

## Global Constraints

- On Windows nothing changes. `flash.py`, `jobobject.py`, `procjob.py` and `webview_guard.py` are not edited; the taskbar code moves unchanged. `uv sync` installs nothing new there.
- No weaker way: if a scope cannot be made, no harness starts. The chat says `Bridge cannot hold what this chat starts, so it did not start it: <reason>`.
- Exact values: SIGTERM, then SIGKILL after 2 s (`TimeoutStopSec=2`); `OOMPolicy=continue`; `--expand-environment=no`; scopes `bridge-<pid>.scope` and `bridge-<pid>-<n>.scope`; a page that dies is loaded again at most 3 times in 60 s; the running Bridge answers a second start within 2 s.
- Unit tests start no harness. Bridge edits no harness's settings, logins or rules.
- This repository is public: no machine names, addresses or use figures in it. Example names in tests: `/home/op/…`.
- Work in the worktree `.claude/worktrees/linux`, branch `linux`. The operator's Bridge runs from the main folder.
- **Both:** `<files>` in a step means `uv run pytest -q <files>` and `uv run python tools/linux_tests.py -q <files>`, each passing or skipping with a reason that names the other system.
- **Gate** steps need the operator's yes first. Each milestone ends with a short report, and merges into `main` only on the operator's yes.

## Review Focus

1. **Odd names.** A checkout, a chat's folder or a linked file with a space, `ü`, `%`, `$` or a quote in its name: the menu entry starts, the chat opens there, the link opens the file (Tasks 3, 5, 6).
2. **No user session**, as when Bridge is started over plain ssh: the window opens, every chat says why it cannot start, and nothing runs that is not held (Task 3).
3. **A system library is missing** and Bridge is started from the menu: the operator reads which one and the command for it, instead of seeing nothing happen (Task 4).
4. **Two Bridges with different data folders**, such as the operator's and a test's: neither shows, ends or holds anything of the other (Tasks 3, 5).
5. **The session ends** (log out, shut down) or something sends SIGTERM while a chat works: Bridge closes as on a click on the cross, the chat's last record is written, and nothing runs on (Task 4).

## Files

| File | For |
|---|---|
| `bridge/system.py`, `system_windows.py`, `system_linux.py` (new) | what differs between the systems |
| `bridge/taskbar.py` (new) | the taskbar code from `app.py`, unchanged |
| `bridge/scopes.py` (new) | systemd scopes: Bridge's own, and one for each harness process |
| `bridge/qt_window.py` (new) | the Qt application, permissions, "needs you", a page that dies |
| `bridge/doorbell.py` (new) | a second start asks the first to show itself |
| `bridge/testkit/linuxjob.py`, `job.py` (new) | the test kit's process and desktop on Linux, and the choice between the two |
| `bridge/gui/js/system.js` (new) | the page's one place for paths of either system |
| `tools/linux_tests.py`, `linux_tests.Dockerfile` (new) | the tests on Linux, from Windows |
| `.github/workflows/tests.yml` (new) | the tests on both, on every push |
| `app.py`, `one_bridge.py`, `paths.py`, `openers.py`, `server.py`, `codex_limits.py`, `adapters/acp.py`, `held.py`, `claude.py`, `codex.py`, `codex_map.py`, `opencode_config.py`, `claude_limits.py`, `worker_rules.py`, `tools/make_shortcut.py` | ask `system`, or get a Linux case |

---

## Milestone A: Bridge opens on Linux

### Task 1: The tests on Linux, from this PC

**Files:** Create `tools/linux_tests.py`, `tools/linux_tests.Dockerfile`, `tests/test_linux_tests_tool.py`. Modify `pyproject.toml`, `uv.lock`, `AGENTS.md`.

**Interfaces, produced:** `uv run python tools/linux_tests.py [pytest arguments]` copies the tree into a container, runs pytest there and ends with its exit code. `--stop` removes the container, which is otherwise kept for the next run. `files_for_linux(repo: Path) -> list[str]`: what git tracks and new files it does not ignore, as far as they exist. Pytest markers `scope` (needs a systemd user session) and `window` (needs PySide6).

- [x] **Step 1: Failing test** `test_only_what_git_knows_goes_over`: a scratch repository with a tracked file, a new one, an ignored `.env` and a deleted tracked one → `files_for_linux` gives the first two, sorted.
- [x] **Step 2:** `uv run pytest -q tests/test_linux_tests_tool.py` fails: no module.
- [x] **Step 3: Implement.** Image: `ubuntu:24.04` with `systemd systemd-sysv dbus dbus-user-session libpam-systemd git bubblewrap procps`, Node 24, `uv`, and for Qt `libxcb-cursor0 libxkbcommon-x11-0 libegl1 libgl1 libnss3 libasound2t64 libxcomposite1 libxdamage1 libxrandr2 libxtst6 libxfixes3 libxi6 libxrender1 libxext6 libx11-xcb1 libgbm1 libdrm2 libxcb-icccm4 libxcb-image0
  libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 libxcb-xinerama0 libxcb-xkb1 libxcb-util1 libsm6 libice6 libgssapi-krb5-2 fontconfig fonts-dejavu-core`. Run it as `docker run -d --privileged --cgroupns=private --tmpfs /run --tmpfs /run/lock --memory 2g --cpus 4` with systemd as its first process, linger on for its user `ubuntu`, and a volume for uv's cache. Tests run as `ubuntu` with
  `XDG_RUNTIME_DIR=/run/user/1000`, that session's bus and `BRIDGE_TESTS_NEED_SCOPES=1`. (Tried on 2026-12-25: scopes behave there as on the operator's machine.)
- [x] **Step 4:** `pyproject.toml` gets the dependency `"pywebview[pyside6]>=5.3; sys_platform == 'linux'"` and the two markers; `uv lock`. On Windows `uv sync` prints no new package. In `AGENTS.md` the changes of the design's section 11, without the last one.
- [x] **Step 5:** `uv run python tools/linux_tests.py -q tests/test_events.py tests/test_ledger.py` passes. Write the numbers of a whole run into the commit's text as the starting point (at `705048e`: 2,039 passed, 605 failed, 12 files not loading).
- [x] **Step 6:** Commit "Run the tests on Linux from Windows (ON-044)".

### Task 2: One place for what differs

**Files:** Create `bridge/system.py`, `system_windows.py`, `system_linux.py`, `taskbar.py`, `tests/test_system.py`, `tests/places.py`. Modify `app.py`, `one_bridge.py`, `paths.py`, `server.py`, `codex_limits.py`, and the tests with example paths.

**Interfaces, produced** (each name in both halves, with these parameters; `bridge/system.py` hands them on):

```python
NAME: str                                          # "windows" | "linux"
def data_dir() -> Path                             # without the BRIDGE_DATA_DIR override, which stays in paths.py
LOCK_FLAGS: int                                    # for os.open of the lock file
def lock(fd: int) -> bool                          # at once; False when somebody else has it
def unlock(fd: int) -> None
def hold_bridge() -> None                          # never raises
def cannot_hold() -> str | None                    # why no harness can be started, or None
class ProcessJob                                   # Task 3
def harness_job() -> ProcessJob | None             # Task 3; None on Windows, where Bridge's own job is enough
async def kill_tree(pid: int) -> None              # what is called that in codex_limits today
def has_console() -> bool                          # Linux: whether stderr is a terminal
def full_name(folder: Path) -> Path                # Windows: without short names, as codex.py has it today
def name_app(app_id: str) -> None
def show_window(title: str, pid: int, data_dir: Path) -> bool
def needs_you(title: str) -> None                  # unless the window is in front
def prepare_engine(disable_accessibility: bool | None, data_dir: Path, offscreen: bool) -> str      # the line for the log
def window_options(offscreen: bool) -> dict[str, Any]          # for webview.create_window
def start_options(icon_dir: Path) -> dict[str, Any]            # for webview.start
def watch_window(window: Any, url: str, data_dir: Path, storage_dir: Path, offscreen: bool) -> Any   # wires the window's events; what comes back has stop() and restart_engine(*, disable_accessibility=False) -> dict
def open_url(url: str) -> bool
def open_path(path: Path) -> None                  # with whatever the system uses for it
def start_program(argv: list[str]) -> None
```

`tests/places.py`: `REPO: str`, `OTHER: str`, `FILE: str`, an example repository, a second folder and a file in the first, in the form of the system the tests run on.

- [x] **Step 1: Failing tests** in `tests/test_system.py`. The first reads both files with `ast`, so it runs on either system:

```python
def test_both_halves_offer_the_same(): assert public(WINDOWS) == public(LINUX)      # names, and for functions and methods their parameters in order
def test_the_rest_asks_only_the_front():  # by ast: msvcrt, winreg, wintypes, WinDLL, windll and startfile are used only in system_windows, taskbar, flash, jobobject, procjob, webview_guard and testkit/winjob
def test_name(): assert system.NAME == ("windows" if os.name == "nt" else "linux")
def test_data_folder(monkeypatch):        # Linux: XDG_DATA_HOME=/x → /x/bridge; empty or relative → ~/.local/share/bridge
```

  `tests/test_app.py` replaces `app_mod.system.hold_bridge`, `name_app`, `prepare_engine` and `show_window` where it replaced the old names; what it asserts about the order stays. `tests/test_one_bridge.py` runs on both as it is.
- [x] **Step 2:** They fail: no module.
- [x] **Step 3: Implement.** The Windows half calls today's functions. `watch_window` there is the block of `main()` from `guard = WebViewGuard(…)` to `window.events.shown += _strip_debugging_env`; the test kit's `_listeners` goes to `testkit/winjob.py` as `listeners`. Linux: `fcntl.flock(fd, LOCK_EX | LOCK_NB)`, which belongs to the open file as `msvcrt`'s does; `LOCK_FLAGS = os.O_CLOEXEC`. What Tasks 3 to 6 bring raises `NotImplementedError` until then. `APP_ID` stays in `app.py`.
- [x] **Step 4:** Go through what still fails on Linux, file by file. A test of a Windows part gets `pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows: …")`; an example path comes from `tests/places.py`; a junction made with `_winapi` is `os.symlink` there.
- [x] **Step 5:** **Both:** everything. On Linux only `test_worker_rules.py`, `test_work.py` (Task 10), `test_procjob.py`, `test_held.py`, `test_vibe_adapter.py` (Task 3), `test_openers.py`, `test_gui_layout.py` (Task 6), `test_codex_adapter.py` (Task 7) and `test_testkit_*.py` (Task 4) may still fail. On Windows `uv run pytest -q -m e2e` passes.
- [x] **Step 6:** Commit "Put what differs between Windows and Linux in one place (ON-044)".

### Task 3: What a harness starts ends with it

**Files:** Create `bridge/scopes.py`, `tests/test_scopes.py`, `tests/processes.py`. Modify `system_windows.py`, `system_linux.py`, `adapters/acp.py`, `held.py`, `claude.py`, `claude_limits.py`, `codex_limits.py`, `opencode_config.py`, `tests/conftest.py`, `test_procjob.py`, `test_held.py`, `test_acp.py`, `test_claude_limits.py`.

**Interfaces, produced:**

```python
# bridge/scopes.py
SCOPE_ENV = "BRIDGE_SCOPE"                     # names the scope that whoever starts Bridge has already put it into
class CannotHold(OSError): ...                 # its text says why
def hold_bridge() -> None; def cannot_hold() -> str | None
def outside(argv: list[str]) -> list[str]      # started like this, a program outlives Bridge
class ProcessJob:                              # raises CannotHold when Bridge has no scope
    def wrap(self, argv: list[str]) -> list[str]
    def program(self, path: str) -> str        # a program that starts `path` held, for a caller that takes only a path
    def adopt(self, pid: int) -> None
    def pids(self) -> list[int]
    def strays(self, root: int, since: float | None = None, until: float | None = None) -> set[int]
    def end(self, pids: Iterable[int]) -> None
    def close(self) -> None
```

On Windows `system.ProcessJob` is a subclass of `procjob.ProcessJob` whose `wrap` and `program` give back what they get. `AcpClient` gets `_new_job(self) -> ProcessJob | None` (`system.harness_job()`), which `HeldClient` overrides with `system.ProcessJob()`; the hooks `extra_creationflags` and `on_spawned` go.
`tests/processes.py`: `alive(pid: int) -> bool` and `start_held(job, argv, **pipes)`, a coroutine that starts a process the way `AcpClient` does.

- [x] **Step 1: Failing tests.** `test_procjob.py` and `test_held.py` keep every assertion, use `tests/processes.py`, lose their `skipif` and get `pytestmark = pytest.mark.scope`. New, in `test_scopes.py` (Linux, `scope`):
  - `test_what_tries_to_get_away_does_not`: children in a session of their own, with an empty environment, and one that ignores SIGTERM are all in `pids()`; 1 s after `close()` none is alive.
  - `test_when_bridge_is_killed_its_chats_end`: a script calls `hold_bridge()`, starts a held child that ignores SIGTERM and a program through `outside(…)`; after SIGKILL to the script the child is gone within 4 s and the program lives.
  - `test_two_bridges_do_not_touch_each_other`: two such scripts; one is killed; the other and its child live.
  - `test_without_a_user_session_nothing_starts`: with `XDG_RUNTIME_DIR` and `DBUS_SESSION_BUS_ADDRESS` pointing nowhere, `hold_bridge()` returns, `cannot_hold()` names the bus, `AcpClient.start()` raises `AcpError` with the text of the global constraints, and the harness's own marker file is not there.
  - `test_arguments_arrive_as_they_are`: `$HOME`, `${USER}`, `%h`, `$$`, `a b`, `ü`, a quote and one argument of 100,000 characters; the folder `Prüf $ordner 100%` as `cwd`; exit code and stdin too.
  - `test_the_program_for_claude`: runs with arguments, stdin and exit code intact; after the file behind `path`, a link, is changed to another program it starts that one; `close()` ends it and deletes the file.
  - `test_bridge_stays_where_it_was_put`: with `SCOPE_ENV` naming the scope it is in, `hold_bridge()` makes none; naming another, it makes its own.
  - `test_memory`: both kinds of scope show `OOMPolicy=continue`.

  In `test_acp.py`: without a job the process starts as before (`creationflags` as today); with one, `wrap` and `adopt` are called and a failing `adopt` ends the process. For Claude, on both systems with a fake SDK client: `ClaudeAgentOptions.cli_path` is what `program` gives, and the job is closed after `disconnect()` and when `connect()` fails, for chats and for `claude_limits`.
- [x] **Step 2:** They fail. **Step 3: Implement.** `hold_bridge` calls `StartTransientUnit` for its own process id through `busctl --user call` (`CollectMode=inactive-or-failed`, `OOMPolicy=continue`). `wrap`: `systemd-run --user --scope --quiet --collect --expand-environment=no --unit=<name> -p BindsTo=<own> -p After=<own> -p OOMPolicy=continue -p TimeoutStopSec=2 -- argv…`; `outside`: the same without the two bindings.
  `program` writes a `/bin/sh` script (mode 700) into `$XDG_RUNTIME_DIR/bridge/`. The members come from `cgroup.procs`; the folder is read from `/proc/<pid>/cgroup` once that ends in the scope's name, and remembered. `end` opens a `pidfd`, checks the membership, then signals through it. `strays` and `_created` read `/proc/<pid>/stat`.
  `kill_tree` on Linux ends the scope the process is in, if that is one of Bridge's for a harness, else the process.
- [x] **Step 4:** `tests/conftest.py`: on Linux a test without the marker `scope` gets `system.harness_job` and `HeldClient._new_job` that give `None`. With the marker and without a user session it is skipped, or fails if `BRIDGE_TESTS_NEED_SCOPES` is set.
- [x] **Step 5:** `read_live_limits` and `read_resolved_config` start their process through `harness_job()` too and close it at the end.
- [x] **Step 6:** **Both:** `tests/test_scopes.py tests/test_procjob.py tests/test_held.py tests/test_acp.py tests/test_claude_limits.py tests/test_codex_limits.py tests/test_opencode_config.py tests/test_vibe_adapter.py`. Commit "End what a harness starts, on Linux too (ON-044)".

### Task 4: The window, and the test kit that drives it

**Files:** Create `bridge/qt_window.py`, `bridge/testkit/linuxjob.py`, `bridge/testkit/job.py`, `tests/test_qt_window.py`. Modify `system_linux.py`, `app.py`, `testkit/sandbox.py`, `tests/e2e/conftest.py`, `test_window_life.py`, `tests/test_testkit_*.py`.

**Interfaces, produced:**

```python
# bridge/qt_window.py
class MissingLibrary(RuntimeError): ...        # "Bridge needs the system package libxcb-cursor0. Run: sudo apt install libxcb-cursor0"
def prepare(name: str, icon: Path, offscreen: bool) -> None      # before pywebview: QT_API=pyside6, the platform, the QApplication
def on_window_thread(fn: Callable[[], None]) -> None
def mark(window: Any) -> None; def bring_forward(window: Any) -> None
def may_have(permission: Any, origin: str, own: str) -> bool     # the clipboard for Bridge's own page, nothing else
class PageGuard:                               # stop() and restart_engine() as WebViewGuard has them
    def __init__(self, window, url: str, data_dir: Path, *, clock=time.monotonic) -> None
    def attach(self) -> None
# bridge/testkit/job.py hands on, from winjob or linuxjob: JobError, JobProcess, Desktop, listeners(port: int) -> list[tuple[str, int]]
```

- [x] **Step 1: Failing tests** in `test_qt_window.py` (Linux, `window`, with small stand-ins for Qt's objects):
  - `test_only_the_clipboard_and_only_for_bridge`: granted for `ClipboardReadWrite` from Bridge's own address; denied for the same from another one, and for microphone, notifications and location from Bridge's.
  - `test_a_page_that_dies_is_loaded_again_three_times_a_minute`: four deaths within 60 s → three loads, then the page with the reason and a button; one more after 61 quiet s → loaded again. `crashes.jsonl` has a line for each.
  - `test_only_a_window_that_is_not_in_front_is_marked`: `needs_you` calls `mark` when the window is not active, and not when it is.
  - `test_from_the_menu_it_writes_a_log`: with a stderr that is no terminal, `setup_stderr_log` opens `logs/bridge_<started>.log`; with a terminal it does not.
  - `test_a_missing_library_is_said_in_words`: with `ctypes.CDLL` failing for `libxcb-cursor.so.0`, `prepare` raises `MissingLibrary` with that text; `main()` writes it to the log, shows it with `notify-send` if there is one, and ends with 1. With `offscreen` it is not looked for.
- [x] **Step 2: Failing window tests** in `test_window_life.py`, Linux only: `test_a_page_that_dies_comes_back` (SIGKILL to the renderer in the scope → within 5 s `window.__bridge.boot.ok` again, the same Bridge process), `test_it_closes_when_it_is_told_to` (SIGINT and SIGTERM, each while the fake adapter answers → exit code 0 within 10 s, the chat's log ends with its last record, nothing left in the scope), `test_the_clipboard_works`
  (`navigator.clipboard.writeText` returns). The tests that end WebView2 or its graphics process stay on Windows.
- [x] **Step 3: Implement.** The application is named `bridge` (`bridge-test` with `offscreen`) before its window exists, which is what `StartupWMClass` finds. `start_options` gives `{"gui": "qt", "icon": …/bridge.png}`. Disconnect pywebview's `featurePermissionRequested` and answer `permissionRequested`. Whatever comes from another thread goes through `QTimer.singleShot(0, app, fn)`. `mark` is `QApplication.alert(window)`.
  Take `QTWEBENGINE_REMOTE_DEBUGGING` out of the environment once the window shows, as the Windows half does with its switch.
- [x] **Step 4: The test kit.** On Linux `JobProcess.spawn` starts Bridge in a scope of its own with `SCOPE_ENV`, `post_close` sends SIGINT, `terminate` writes to `cgroup.kill`; `Desktop.create()` gives one whose `path` is `None`. The sandbox chooses a free port and passes `QTWEBENGINE_REMOTE_DEBUGGING=127.0.0.1:<port>`; `listeners` reads `/proc/net/tcp` and the scope's open files. `tests/e2e/conftest.py` asks for PySide6 and a user session.
- [x] **Step 5:** **Both:** `tests/test_qt_window.py tests/test_testkit_*.py tests/test_app.py`, then with `-m e2e` `tests/e2e/test_window_life.py`. Commit "Open Bridge's window on Linux, and drive it in tests (ON-044)".

### Task 5: Starting it

**Files:** Create `bridge/doorbell.py`, `tests/test_doorbell.py`. Modify `system_linux.py`, `tools/make_shortcut.py`, `tests/test_make_shortcut.py`, `tests/e2e/test_window_life.py`.

**Interfaces, produced:** `class Doorbell(data_dir: Path, on_ring: Callable[[], None])` with `open()` and `close()`; `ring(data_dir: Path, timeout: float = 2.0) -> bool`, True when a Bridge with a window has answered; the socket is `$XDG_RUNTIME_DIR/bridge/<first 16 digits of the sha256 of the resolved folder>.sock`, mode 600. In `make_shortcut.py`: `desktop_entry(repo: Path, uv: Path, path: str) -> str`, `entry_file(environ) -> Path`.

- [x] **Step 1: Failing tests** (Linux): `test_a_ring_is_answered`, `test_nobody_there` (no socket, and one left behind by a Bridge that was killed → False at once, and the next `open()` works), `test_only_the_same_folder_answers` (two data folders, only the one that was rung), `test_a_ring_that_gets_no_answer_ends_after_two_seconds`. In `test_window_life.py` the existing test of a second start runs on Linux too. And:

```python
def test_the_entry():
    text = desktop_entry(Path('/home/op/My "repo" $1 100%'), Path("/home/op/.local/bin/uv"), "/home/op/.local/bin:/usr/bin")
    assert 'Exec=env "PATH=/home/op/.local/bin:/usr/bin" "/home/op/.local/bin/uv" run --project "/home/op/My \\\\"repo\\\\" \\\\$1 100%%" bridge' in text.splitlines()
    assert {"Name=Bridge", "Terminal=false", "StartupWMClass=bridge", "Type=Application"} <= set(text.splitlines())
```

  and `test_the_entry_starts_what_it_says`: written for a folder with that name, `desktop-file-validate` accepts it, and `gio launch` runs a stand-in for `uv` that writes down the arguments it got.
- [x] **Step 2:** They fail. **Step 3: Implement.** The doorbell is open from `shown` until the window closes, so that a start that finds no window waits as on Windows. `bring_forward` runs on a ring; if the window is not in front 0.5 s later, `mark`. `make_shortcut.py` writes the PATH of the terminal it runs in; its Windows code stays as it is. The image of Task 1 gets `desktop-file-utils libglib2.0-bin`.
- [x] **Step 4:** **Both:** `tests/test_doorbell.py tests/test_make_shortcut.py tests/test_one_bridge.py`, `-m e2e tests/e2e/test_window_life.py`. Commit "Start Bridge from the Linux menu (ON-044)".

### Task 6: Folders, files and links

**Files:** Create `bridge/gui/js/system.js`. Modify `server.py` (`handle_index`), `openers.py`, `system_linux.py`, `system_windows.py`, `backlog.py`, `gui/js/store.js`, `markdown.js`, `backlog.js`, `blueprints.js`, `handoff.js`, `header.js`, `settings.js`, `gui/index.html`, `themes.css`; `tests/test_server.py`, `test_openers.py`, `test_gui_layout.py`, `test_backlog.py`.

**Interfaces, produced:** `system.js`: `onLinux: boolean` (`document.documentElement.dataset.system === "linux"`), `folderKey(path)`, `fileUrl(target)`, `isFileUrl(url)`, `EXAMPLE_FOLDER`, `openerLabels`; `store.normalizeFolderKey` and the two functions in `markdown.js` call them. Both halves of `system`: `def opener(preset: str, target: FileTarget, which) -> list[str] | None` (None: `open_path`), `def is_program(path: Path) -> bool`, `def local_file(url_path: str) -> str | None`.

- [x] **Step 1: Failing tests.**
  - `test_index_names_the_system`: on Linux the page has `<html lang="en" data-theme="bridge" data-system="linux">` and is otherwise the file; on Windows it is the file, byte for byte.
  - In Node, with `data-system` set and not set: `folderKey("/home/op/App") !== folderKey("/home/op/app")`, `folderKey("/home/op/app/") === "/home/op/app"`, and today's Windows cases without it. `fileUrl("/home/op/Prüf ordner/a.py:12")` is `file:///home/op/Pr%C3%BCf%20ordner/a.py#L12`; `fileUrl("/compact")` and `fileUrl("//server/x")` stay as they are; `isFileUrl` refuses `file://server/x` on both.
  - Openers on Linux, for `/home/op/Prüf 100%/a.py:12`: `vscode` → `code -g <path>:12`; `notepad` → `gtk-launch <default for text/plain> <path>`; `explorer` → `busctl … org.freedesktop.FileManager1 … ShowItems` with the file's `file://` address, and `xdg-open <folder>` when that fails; `system` → `xdg-open`. Every one of them, `open_url`, and what pywebview opens through Python's `webbrowser` go through `scopes.outside`. Refused under `system`: a file with the executable bit, and
    `.desktop .sh .run .AppImage .jar` and today's endings without it.
  - A CSS check: every `--font` and `--mono` names a Linux font before its generic family, and every button gets `font-family` from the theme.
- [x] **Step 2:** They fail. **Step 3: Implement.** A target counts as a file on Linux when it is a full path whose first folder is one of `home mnt media opt srv tmp usr var etc root run`, so that slash commands stay text. `backlog.normalize_folder` keeps `/` whole. New names in the font lists: `Ubuntu`, `"Noto Sans"`; `"Ubuntu Mono"`, `"DejaVu Sans Mono"`, before the generic one, so Windows shows what it shows.
- [x] **Step 4:** **Both:** the four test files, then all of `-m e2e`. Commit "Handle folders, files and links the Linux way (ON-044)".

### Task 7: The harnesses

**Files:** Modify `adapters/codex.py`, `codex_map.py`, `opencode_config.py`; `tests/test_codex_adapter.py`, `test_codex_map.py`, `test_opencode_config.py`, `test_claude_titles.py`.

**Interfaces, produced:** in `codex.py` `async def _why_not_write(client: CodexClient, folder: Path) -> str | None`: None when Codex may write, else the text of the card.

- [x] **Step 1: Failing tests.** The fake Codex server answers `command/exec` with `SANDBOX_RUN` (default `{"exitCode": 0, "stdout": "", "stderr": ""}`).
  - With `codex.system.NAME` set to `linux`: Bridge asks for `{"command": ["true"], "cwd": <folder>, "sandboxPolicy": {"type": "workspaceWrite", "writableRoots": [], "networkAccess": false, "excludeTmpdirEnvVar": true, "excludeSlashTmp": true}, "timeoutMs": 10000}` and never for `windowsSandbox/readiness`; exit code 0 → every mode; exit code 1 with `bwrap: No permissions to create a new namespace` →
    a writing mode is refused with a text that has this line and names Read-only and Plan, which open; an error or no answer counts the same. With `windows`: as today, and no `command/exec`.
  - `unwrap_command`: `/bin/bash -lc 'git status'` → `git status`; `/usr/bin/zsh -lc ls` → `ls`; `/bin/bash -lc 'a' b`, `./bash -lc 'ls'`, `bash -lc 'ls'` and an open quote stay whole.
  - opencode's `ask` rules on Linux have `"sudo*": "ask"`; on Windows they are today's.
  - A transcript is found for the folder `/home/op/Prüf ordner/my_repo` (Linux).
- [x] **Step 2:** They fail. **Step 3: Implement**; `codex_map` compares `cwd` in the way of the system. **Step 4:** **Both:** the four files, then everything. Commit "Run Codex, opencode and Claude Code on Linux (ON-044)".

### Task 8: The tests on GitHub

**Files:** Create `.github/workflows/tests.yml`. Modify `README.md`.

- [x] **Step 1:** Two jobs on every push, `permissions: contents: read`, no secrets. `windows` (`windows-latest`): `uv sync`, `uv run pytest -q` without `test_manager.py::test_recover_after_restart_derives_true_last_active_ignoring_stop_lost_and_title` and `test_claude_titles.py::test_recover_after_restart_backfills_existing_claude_titles_idempotently`, which hang there. `linux` (`ubuntu-24.04`): the
  packages of Task 1, `sysctl kernel.apparmor_restrict_unprivileged_userns=0`, `loginctl enable-linger`, `BRIDGE_TESTS_NEED_SCOPES=1`, then `uv run pytest -q` and `uv run pytest -q -m e2e`. A failed window test keeps its pictures as an artifact.
- [x] **Step 2:** README: Linux beside Windows in "Prerequisites", "Setup" and "Running from a terminal", with the table of sign-ins from the design's section 9.
- [x] **Step 3:** Commit "Test every push on Windows and Linux (ON-044)". It runs for the first time in Task 9.

### Task 9 (Gate): Live, with Claude Code and Codex

- [ ] **Step 1: Ask.** Push the branch `linux` to GitHub; on the Linux machine install `uv` in the home folder (`UV_NO_MODIFY_PATH=1`, so that no start file of a shell changes), clone the branch, make the menu entry, and run about ten short turns with Claude Code and Codex in a scratch folder. The operator runs `sudo apt install libxcb-cursor0`.
- [ ] **Step 2:** Both GitHub jobs pass.
- [ ] **Step 3:** Go through the design's acceptance table with these two harnesses: every row but those on helpers, dollars and newer versions. What only eyes can judge, the operator looks at: the icon in the panel, the dialogs, "needs you", coming back over NoMachine. Codex without its sandbox: in the container of Task 1 without user namespaces.
- [ ] **Step 4:** Write what was seen, with versions, into the design's table. What contradicts the design: stop and tell the operator.
- [ ] **Step 5:** On Windows: the whole suite, `-m e2e`, and a start of Bridge from this branch with another data folder.
- [ ] **Step 6:** A fresh reviewer reads the branch against the design. Report, and ask to merge.

---

## Milestone B: Every harness, as safe as on Windows

### Task 10: What a worker may run

**Files:** Modify `bridge/worker_rules.py`. Create `tests/test_worker_rules_linux.py`. Modify `tests/test_worker_rules.py`, `tests/test_work.py`.

**Interfaces:** `may_run(command, root, *, secrets_near=False, workdir=None) -> str | None` and the reasons stay as they are.

- [ ] **Step 1: Failing tests.** In a real folder `Prüf ordner` with `src/a.py`, `.venv/bin/python` → `/usr/bin/python3`, `node_modules/.bin/tsc` → `../typescript/tsc`, `tool` → `/usr/bin/ssh`, `out` → `/etc`, `in` → `src`; `{R}` stands for its path and `{U}` for the same in capitals (put in with `str.replace`):

```python
MAY = ["cat '{R}/src/a.py'", "cd '{R}' && ls", "cat in/a.py", "ls ./src/../src", "ls > /dev/null 2>&1", "echo x > /dev/stderr", "cat /tmp/opencode/x.txt", "echo x > /tmp/opencode/x.txt",
 ".venv/bin/python -m pytest -q", "./.venv/bin/python src/a.py", "node_modules/.bin/tsc --noEmit", "grep -rn '/api/users' src", "rg '/home/\\w+' src", "awk '/^def / {print}' src/a.py", "sed -n '/start/,/end/p' src/a.py",
 "sed 's/a/b/' src/a.py", "python -c \"print('a/b')\"", "date +%d/%m/%Y", "npm test -- --dir=src", "git diff HEAD -- src/a.py", "cat src/A.PY", "PYTHONPATH=src python -m x", "make -C src", "git log --format='%h %s'"]
OUTSIDE_ = ["cat /etc/passwd", "ls /", "ls /home", "cat ../x", "cat '{R}x/a.py'", "cat '{U}/src/a.py'", "cat ~/x", "cat ~root/x", "cat $HOME/x", "cat \"$XDG_CONFIG_HOME/x\"", "cat out/passwd", "ls out/", "cp src/a.py /tmp/x", "cat /tmp/opencode/../x",
 "cat /tmp/Opencode/x", "make -C/opt", "gcc -I/usr/include a.c", "tar -xf a.tar -C /opt", "/opt/tool/run", "/usr/bin/python3 src/a.py", "PYTHONPATH=/opt/x python src/a.py", "python -c \"open('/etc/passwd')\"", "node -e \"require('fs').readFileSync('/etc/passwd')\"",
 "python - <<'PY'\nopen('/home/op/other/x', 'w')\nPY", "cat file:///etc/passwd", "cat <(cat /etc/hosts)", "echo $(cat /etc/hosts)", "source /etc/profile", "cat /proc/self/environ", "cat /dev/sda", "echo x > /dev/tcp/1.2.3.4/80", "cat //etc/passwd", "find / -name x", "cp -t/opt src/a.py", "cat ${HOME}/x", "cat /c/x"]
BEYOND_ = ["systemd-run ls", "systemctl --user stop x", "busctl list", "loginctl", "pkexec ls", "sudo ls", "nsenter -t 1 ls", "unshare -r ls", "chroot . ls", "dbus-send x", "gdbus call", "gio open a.html", "xdg-open a.html", "xdotool key a", "wmctrl -l", "xclip -o", "xsel", "wl-copy", "gsettings get a b",
 "dconf read /x", "screen -d -m ls", "tmux new -d ls", "batch", "xed src/a.py", "gedit src/a.py", "nemo .", "google-chrome x.html", "zenity --info", "./tool box ls", "tool=1 ./tool box"]
PACKAGES_ = ["dpkg -i x.deb", "flatpak install x", "zypper install x", "apt-get install x", "snap install x"]
```

  A file `src/A.PY` that is not there is judged by its name alone, so it may. `SECRETS` in small letters and capitals, as on Windows: `cat '{R}/.env'`, `cat .ENV`. In `test_worker_rules.py` the cases that name no Windows path run on both. A command of 20,000 characters is judged within 0.2 s of processor time.
- [ ] **Step 2:** They fail on Linux, first at `st_file_attributes`. **Step 3: Implement.** The path part of `_Judge` (`_path`, `_candidates`, `_lies_here`, `_look_where`, `_is_out`, `_real`, `_puts_back`) gets a Linux side: names compared as they are written, links by `stat.S_ISLNK`, `/` before a name as the start of a full path, variables whose value starts with `/`. The program word: its folder has to lie inside, and it is judged by its own
  name and by the name of what it leads to. The new names go into the lists of both systems.
- [ ] **Step 4:** **Both:** `tests/test_worker_rules.py tests/test_worker_rules_linux.py tests/test_work.py`; the 338 recorded commands keep their verdicts on Windows.
- [ ] **Step 5:** A second model, GLM 5.3 through opencode, reads the rule and its cases and looks for commands that get out. Each one it finds becomes a case. Commit "Judge a worker's commands on Linux (ON-044)".

### Task 11 (Gate): Live, with opencode and Vibe

- [ ] **Step 1: Ask.** On the Linux machine: `npm install -g --prefix ~/.local opencode-ai@1.19.5`, `uv tool install mistral-vibe==3.1.0`, copy opencode's key, and its settings with the one Windows path in them changed, over ssh and without showing them; about fifteen short turns. The operator signs in to Vibe.
- [ ] **Step 2:** The acceptance rows for both harnesses. A web helper, a folder helper, and a worker that edits, runs a project's own tests through `.venv/bin/python` and is refused `cat /etc/hostname`, `git push` and `sudo ls`.
- [ ] **Step 3:** After Stop, after closing Bridge and after `kill -9` of it, a detached `sleep` started by each of the four harnesses is gone; an editor opened from Bridge is still there.
- [ ] **Step 4:** Results with versions into the design's table.

### Task 12: Finish

- [ ] **Step 1:** Everything on Windows and in the container, `-m e2e` on both, and both GitHub jobs.
- [ ] **Step 2:** README and `AGENTS.md` say what is true now. In `AGENTS.md`: the test kit runs on both systems, and `tools/linux_tests.py` is how a change on Windows is tried on Linux before a push.
- [ ] **Step 3:** A fresh reviewer reads Milestone B against the design; what it finds is fixed, each with a test.
- [ ] **Step 4:** ON-044 in the operator notes: what works, what part 2 brings. Report, and ask to merge and push.
