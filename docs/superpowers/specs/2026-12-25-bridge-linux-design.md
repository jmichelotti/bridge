# Bridge on Linux (ON-044)

Date: 2026-12-25. Status: **approach and outline approved** by the operator in chat on that day (see ON-044); this text and its plan (`docs/superpowers/plans/2026-12-25-bridge-linux.md`) in the evening. Being built on the branch `linux`.

This is the first of two phases: Bridge on the Linux machine, by itself. The second is the window on one machine with chats that run on the other. It gets a design of its own; section 12 says what it needs from this one.
Private details of the two machines are in the gitignored `docs/notes/attachments/local-ON-044-findings.md`.

## Intent

The operator is moving development work to a stronger machine that runs Linux Mint. They want to start Bridge there the way they do on Windows: click an icon, get the window, pick a folder, a harness and a model. A chat runs on the
machine where it was started, on that machine's folders. Chats are not shared.

**Would make it a failure:**

- a Linux version of Bridge that drifts away from the Windows one
- less safety than on Windows: a process that outlives its chat, a worker that reaches outside its repository, Codex writing without its sandbox
- a difference in how Bridge looks or behaves on the operator's work laptop, which pulls the same code
- dollars counted twice, or left out without a word

## Goals

1. Bridge starts from the Mint menu or panel, in its own window, with its own icon.
2. Claude Code, Codex, opencode and Mistral Vibe work there, with helpers and workers, as on Windows.
3. One code base. Every push is tested on both systems, and a version that passed reaches the other machine with one click.
4. A setup check says what is installed and signed in, and gives the command for what is missing.
5. The dollars and the Usage tab cover both machines.

## Not part of this

- Chats, backlog, blueprints, looks and settings stay on the machine they were made on.
- The window on one machine for chats on the other (phase 2).
- macOS, a `.deb` or Flatpak, Wayland sessions (X11 is what the machine runs), `agy` on Linux (it is registered if it is on PATH, as today, but not tried).
- Moving existing chats, or a project's `.env` files, by Bridge.

## Constraints

- The work laptop has only `claude` and `agy`. For it nothing changes but a section in Settings, whose switches are off (section 8).
- No password-free `sudo` on the Linux machine. The one system package that is missing there is installed by the operator.
- Unit tests never run a harness. Harness settings, logins and rules files are never edited, on Linux as on Windows.
- This repository is public: no machine names or addresses in it.

## Approaches

**Where the window is.** A: a window on the Linux machine's own desktop, each machine with its own chats. B: the window the operator already has, showing chats of both. **The operator chose A, with B as the second phase.** B needs nearly
all of A's groundwork, and picking and opening files across machines on top.

**One code for two systems.**

1. **One place for what differs (chosen).** A module that the rest asks, with a Windows and a Linux half. Costs moving some start-up code once.
2. `if os.name` where needed. Quick, but nobody can see what Linux lacks, and half of each function goes untested on either system.
3. A Linux branch or fork. It drifts, which is what the operator asked to avoid.

**The window's engine on Linux.** Both were tried (below).

1. **Qt WebEngine through pywebview's Qt side, with PySide6 (chosen, named in the approved outline).** Chromium, as on Windows, so the page behaves alike and the same window tests can drive it. Comes with `uv sync`, about 350 MB; needs one system package.
2. GTK WebKit. Already on the machine, but another engine than on Windows, without the debugging port that the window tests need, and only usable from the system's own Python.
3. Chrome in app mode. Current Chromium, no download. But Bridge would not own the window: no file dialogs, no taskbar signal, no say in when it closes.

PyQt6 would do the same as PySide6. Its browser part is GPL only; PySide6 is LGPL, which fits a public repository better.

**Holding what a chat starts.**

1. **A systemd scope for each chat (chosen).** The kernel keeps the list, nothing gets out by detaching, and one write ends all of it. It is what a job object is on Windows. Needs a systemd user session, which every Mint desktop has.
2. Process groups. Not enough: harnesses start commands in sessions of their own.
3. A mark in the environment, found through `/proc`. Works without systemd, but a command that clears its environment gets away.

**Usage of two machines.** 1. **Swap the numbers over the ssh connection that exists (chosen, in the approved outline).** 2. A shared folder or a small server: something new to run and protect. 3. Leave them apart.

## What was observed (2026-12-25)

Bridge at `705048e`. "Container" is Ubuntu 24.04, the base of Mint 22.3, on the Windows PC; "machine" is the operator's Linux machine, where only short-lived `sleep` processes were started and nothing was installed or written.

- **Start.** Bridge does not start on Linux: `flash.py`, `one_bridge.py` and the Windows structures in `app.py` fail while they are imported. Unchanged, 2,039 unit tests pass in the container, 605 fail and 12 files do not load. About 390 of the
  failures come from one line in `worker_rules.py`, about 50 from a Node older than 22 in the container.
- **Window** (pywebview 6.2.1, PySide6 6.12.1 with Chromium 140, throwaway stand-ins for the Windows parts, fake adapter): the page is up after 1.2 s, a message gets its answer, Qt's `offscreen` platform needs no screen, and
  `QTWEBENGINE_REMOTE_DEBUGGING` opens the port that `bridge.testkit` drives. `content-visibility`, `backdrop-filter`, `:has` and `color-mix` work.
  - pywebview's answer to a permission request fails with PySide6 (`setFeaturePermission called with wrong argument types`), and then `navigator.clipboard.writeText` never comes back. With Bridge answering `permissionRequested` itself, it works; the page asks for the clipboard only.
  - When the page's process is killed, its WebSocket drops and Qt reports it (`renderProcessTerminated`) at once. Loading the page again connects within 0.1 s.
  - `QApplication.alert` and raising the window work when they are handed to the window's thread with `QTimer.singleShot(0, app, …)`.
  - Killed hard, Bridge left none of Qt's helper processes behind. SIGINT closes it properly, in 0.7 s.
  - Buttons without a generic font in their CSS fall back to a serif one.
  - Of the libraries that Qt needs, the machine lacks one: `libxcb-cursor0`.
- **Scopes** (machine, systemd 255, cgroup v2). `systemd-run --user --scope` adds 0.04 s and keeps the process id. A process in a session of its own, one with an empty environment and one that ignores SIGTERM were all in the scope; writing to `cgroup.kill`
  ended all of them in 0.01 s. Bridge can put itself into a scope while it runs (`busctl … StartTransientUnit` with its own process id, 0.03 s). When it was killed, a chat's scope bound to it (`BindsTo`) was gone at once, and after 2.2 s when something in it
  ignored SIGTERM (`TimeoutStopSec=2`). A program in an unbound scope went on. Without a user session `systemd-run` fails with "Failed to connect to bus".
- **The same in a container.** Ubuntu 24.04 with systemd as its first process, in Docker on the Windows PC, holds and ends processes in the same way. So all of it can be tested there, without the Linux machine.
- **Memory.** systemd's own setting for a scope is `OOMPolicy=stop`: if the kernel ends one process in it for lack of memory, systemd ends the rest. Both ways of making a scope take `continue` instead.
- **PATH.** What is started from the menu gets the desktop session's PATH. The harnesses are on it there, two folders that the login shell adds are not.
- **Codex 0.179.0** speaks the same protocol. `initialize` answers with `platformOs: "linux"`. `windowsSandbox/readiness` answers `notConfigured`, so Bridge would refuse every mode in which Codex writes. `command/exec` runs a command in a sandbox of the caller's choice
  without a model turn: with user namespaces `true` ends with 0, a write outside the folder and the network fail; without them everything fails with bubblewrap's message, and nothing runs.
- **opencode 1.19.5** answers `initialize` as on Windows. **Vibe 3.1.0** runs under Bridge's own adapter up to the missing sign-in. Codex and opencode leave by themselves at the end of input.
- **Sign-ins.** `claude auth status` answers JSON with `loggedIn`; `codex login status` tells by its exit code; `opencode auth list` lists the providers; Vibe has no such command, but its app server's `account/read` says it.
- **Restart on Windows.** What Bridge starts ends with it, a new Bridge too. A shortcut handed to `explorer.exe` starts outside Bridge's job and lives on.

### Seen while it was built (2026-12-25 and 26)

- **The graphics driver.** Off-screen, Qt's graphics thread crashed on the machine at every start and took the whole process along; the container has no graphics card and never showed it. Drawn in software (`QT_QUICK_BACKEND=software`, `QT_XCB_GL_INTEGRATION=none`)
  it started 10 times out of 10, and no driver is loaded any more. On the machine's screen a chat at work costs 36 instead of 23 % of one processor core, the deck 4 instead of 3 %, both at 60 frames a second.
- **systemd stops in the opposite order of starting.** With `After=` on a chat's scope, every open chat lost its harness before Bridge heard anything. With `Before=` Bridge closes them itself, Claude at work within 6 s.
- **pywebview's threads.** In one of some fifty live closings the window went and the process stayed. A thread that answers the page waits for ever if the page goes at that moment; with a page that called all the time that was one closing in six, and none in forty since.
- **A process counts as ended a moment after it has left its scope**, and the kernel gives the time of its start in steps of a hundredth of a second. Tests that compared the two failed now and then.
- **Codex** ends a detached command itself, when the command that started it ends in its sandbox. In a folder with a `'` in its name it tells its model `&apos;`, and the model may write into a folder of that name beside it.
- **Vibe** without its sign-in answers `Missing MISTRAL_API_KEY environment variable for mistral provider`, which is what the chat shows until the setup check says it better.
- **uv links the files of packages** instead of copying them. So on Windows the folder that a newer version's packages are fetched into cannot be deleted while Bridge has the same libraries loaded. The program that starts the next Bridge deletes it.
- **A program that Explorer starts from a shortcut** is outside Bridge's job object, and stays when the Explorer process that started it ends after a minute.
- **On GitHub's Windows** the Python that is there has a Tcl that does not start, so the workflow uses the one that uv brings. Even that now and then cannot read its own start file there; the tests that need a window of Tk's try again.

## Design

### 1. Where the differences live

`bridge/system.py` is the only thing the rest of Bridge asks. It takes everything from `bridge/system_windows.py` or `bridge/system_linux.py`. Both define the same names with the same parameters; a test compares the two by their source, so it runs on either
system.

| Asked for | Windows | Linux |
|---|---|---|
| `NAME` | `"windows"` | `"linux"` |
| data folder | `%LOCALAPPDATA%\Bridge` | `$XDG_DATA_HOME/bridge`, else `~/.local/share/bridge` |
| hold everything Bridge starts | job object | a scope of Bridge's own |
| start a harness | in that job object; Vibe chats and workers also in one of their own | always in a scope of its own, bound to Bridge's |
| lock a file | `msvcrt` | `fcntl.flock` |
| another Bridge's window to the front | by its window handle | through a socket |
| the window: before it exists, once it shows, "needs you", its engine dying | taskbar id and properties, flash, `WebViewGuard` | Qt application, alert, section 2 |
| open a file, show it in its folder, is it a program | as today; what it opens ends with Bridge | section 5; what it opens stays, in an unbound scope |
| start the next Bridge after an update (section 8) | new: a shortcut handed to `explorer.exe` | an unbound scope |
| the shortcut | `Bridge.lnk` | a menu entry |

The Windows code itself does not change: `flash.py`, `jobobject.py`, `procjob.py`, `webview_guard.py` stay as they are, the taskbar code moves out of `app.py` into `bridge/taskbar.py` unchanged, and the Windows half calls them. `app.py` keeps the order of its steps. Only the restart after an update is new there.

### 2. Starting, the icon and the window

- `uv run python tools/make_shortcut.py` writes `~/.local/share/applications/bridge.desktop` on Linux: name, Bridge's icon, `uv run --project <repo> bridge` with full paths, no terminal, and `StartupWMClass=bridge`, so that the panel puts the running window onto the pinned
  icon. From then on Bridge is in the Mint menu and can be pinned to the panel.
- The entry carries the PATH of the terminal in which it was made, because the menu's own lacks what the shell adds. Chats find the same programs as in a terminal then.
- Bridge makes the Qt application itself before pywebview does, with the name `bridge`, and asks pywebview for `qt` by name. An installed GTK is never picked.
- Bridge draws its window in software. Qt has its graphics thread in Bridge's own process, where Windows has a process for that, so a graphics driver that fails would end every chat. It costs little (see "Seen while it was built").
- The page's cache lies in the data folder. Qt's own place for it is one for all Bridges of a user.
- Bridge answers the page's permission requests: the clipboard yes, for its own page; everything else no.
- When a chat needs the operator and the window is not in front, `QApplication.alert` marks the button in the panel until they come.
- Starting Bridge a second time brings the open window to the front. The running Bridge listens on a socket in `$XDG_RUNTIME_DIR`, named after its data folder and readable by the user only. It answers once its window's thread has seen to it; without an answer, because it has no window or hangs, the new start waits, as on
  Windows. If the desktop does not let the window come forward, it is marked in the panel instead.
- When the page's process dies, Bridge writes it into `logs/crashes.jsonl` and loads the page again. After three times within a minute it stops and shows a box with the reason and two buttons, "Load it again" and "Close Bridge". Qt draws the box itself, because a page would need the very process that does not stay. The chats notice nothing, as on Windows.
- pywebview answers a call of the page in a thread that waits for the page. Such a thread does not keep Bridge's process running once the window has closed.
- Started without a terminal, Bridge writes `logs/bridge_<started>.log`, as on Windows.
- `--offscreen` uses Qt's `offscreen` platform: no window on anybody's desktop.
- File dialogs are the desktop's own where Qt can reach them (`xdg-desktop-portal`), else Qt's.
- The font lists in the page get Linux names and a generic one at the end. What Windows shows stays the same.

### 3. What a chat starts ends with it

- When it starts, Bridge puts itself into a scope of its own. **Every harness process is started in another one that is bound to it:** those of chats, helpers and workers, and those that only list models or read a plan's limits, because they use the same code. So when
  Bridge ends, in whatever way, systemd ends what its chats started: with SIGTERM, and after 2 s with SIGKILL.
- At the end of the session systemd tells Bridge first (`Before=` in each chat's scope) and gives it 20 s, so that it closes its chats as on a click on the cross. A harness runs in a session of its own, so Ctrl+C in a terminal reaches Bridge alone.
- systemd writes a scope's description into its journal, and takes the whole command line for it if there is none. Bridge gives each one a fixed text, so that no blueprint and no key gets there.
- Bridge's own scope ends when the last process in it does. So nothing that may stay is started in it: only Qt's helpers, which leave with the window, and git.
- Both kinds of scope have `OOMPolicy=continue`. Otherwise a lack of memory that costs one process would end Bridge and every chat.
- `ProcessJob` keeps its methods and gets two more, on both systems. `wrap(argv)` says what to start so that it is held. On Windows that is `argv` itself, and `adopt` lets the suspended process run, as today. On Linux `systemd-run --user --scope --expand-environment=no` comes in front.
  It becomes the harness under the same process id once it is in the scope, so the harness never runs outside. Bridge waits for that before it talks to it, which takes some milliseconds.
- On Linux the members come from the scope's `cgroup.procs`, `close` writes to `cgroup.kill`, and `strays` and `end` do what they do on Windows. `end` holds on to a process (`pidfd`) before it checks that it belongs to the scope, so that a process id used again is never hit.
- `program(path)` is for Claude Code, whose SDK takes only the path of a program. On Linux that is a small script in the session's runtime folder that starts the real `claude` in a scope.
- What the operator opens from Bridge (editor, file manager, browser) starts in an unbound scope, so that closing Bridge does not close it.
- One difference stays. Closing a chat ends its scope, so a server that the harness left running ends with the chat. The same goes for a harness that has ended by itself. On Windows it goes on until Bridge closes, except for Vibe chats and workers.
- **There is no way around it.** If the scope cannot be made, the chat does not open, and says why. Bridge itself starts, and the setup check explains.

### 4. The harnesses

- **Codex.** On Windows as today. Elsewhere Bridge asks Codex to run `true` in its workspace-write sandbox when a chat opens (`command/exec`). Only if that ends with 0 are the writing modes there; otherwise the same card as on Windows, with Linux' words and the reason Codex gave.
  Commands shown as `/bin/bash -lc '…'` are shortened to what is inside, as the PowerShell ones are.
- **Claude Code, opencode, Vibe:** no change but section 3. opencode's `ask` rules get `sudo*`.
- **Helpers and workers** work as on Windows, with section 6.

### 5. Folders, files and links

- The service tells the page which system it runs on: on Linux it serves `index.html` with `data-system="linux"` on `<html>`, on Windows the file as it is. The page never looks at the browser for that: in phase 2 they differ.
- On Linux folders are told apart by upper and lower case, and written with `/`. On Windows as today. The example paths in empty fields fit the system.
- Links to files: on Linux `file:///home/…` and full paths such as `/home/…/a.py:12`, if they begin with one of the system's own folders, so that `/compact` stays text. On Windows as today. Network paths stay refused on both.
- Opening a file. The names in `settings.json` stay (`vscode`, `notepad`, `explorer`, `system`), so a setting means the same on both:

| Setting | Shown on Linux as | Does on Linux |
|---|---|---|
| `vscode` | VS Code | `code -g file:line` |
| `notepad` | Text editor | the desktop's editor for plain text |
| `explorer` | File manager | shows the file in its folder (`org.freedesktop.FileManager1`), else opens the folder |
| `system` | System default | `xdg-open`; refused for files that can be run: with the executable bit, `.desktop`, `.sh`, `.run`, `.AppImage`, `.jar`, and the endings refused on Windows |

### 6. What a worker may run, on Linux

`worker_rules.py` judges a command by its text and its paths. The lists of programs and the taking apart of a command line are the same on both systems; the paths need a Linux way:

- Upper and lower case count. Links are followed by what they are on Linux.
- A full path is judged by where it leads: inside the repository, or in opencode's folder in the temp folder, is fine. Anything else is outside, but for `/dev/null` and its like. A single letter after the slash is no drive.
- **The program itself may be a link that leads out**, because `.venv/bin/python` always is one there; on Windows it is a real file, and workers use it a lot. The folder it lies in has to be inside, and it is judged by its own name and by the name of what it leads to: a link to `ssh`
  is `ssh`. A link among the arguments is still followed.
- That Python may also be named and looked at (`[ -x .venv/bin/python ]`, `PYTHON=.venv/bin/python make`), but nothing is written to it.
- Nothing outside the repository is ever looked at, not even to see where a link there leads: a network drive that does not answer would hold Bridge up. A repository that is reached by a third name is therefore refused.
- Patterns and braces are spelled out as a shell does it, so that `cat */x` and `{src,out}/x` do not go through a link unseen.
- Inside a word, `/x` counts as a path only if there is a folder `/x`: `{"url": "/api/users"}` leads nowhere.
- `$NAME` is looked up the same way, for values that begin with `/`.
- More programs that reach beyond the folder, on both lists because the names do no harm on Windows: `systemd-run busctl loginctl pkexec nsenter unshare chroot dbus-send gdbus gio xdotool wmctrl xclip xsel wl-copy wl-paste zenity gsettings dconf screen tmux batch` and the
  desktop's editors, file managers and browsers; `dpkg`, `flatpak`, `zypper` count as packages. Programs that start another one (`flock`, `strace`, `xvfb-run`, `watch`, `script`, `busybox` and others) are judged by what they start.
- Some holes that were found on the way were on both systems, and are closed on both: `kill` fed by another program, `kill -9 -1`, `$PPID`, the environment printed through `.copy()` or a spread, `yarn info`. `npx tsc -p x` is no longer taken for npx's own option. The 338 recorded commands keep their verdicts.
- Its own table of cases on Linux, at least as long as the one about paths on Windows, written before the code. The cases that name no path run on both systems.
- As on Windows: it stops accidents and is no wall.

A second model reads this part before it is used, because it decides without the operator. GLM 5.3 did (2026-12-25), and found seven commands; six became cases. `mktemp -d` stays allowed: an empty folder in the temp folder harms nobody.

### 7. Usage of both machines

- The percentages are already the whole account's, from each harness's own meter. Only dollars, turns and tokens are per machine.
- **What is swapped:** this month's figures for each harness, and the ledger's turns of the last 31 days: time, harness, model, effort, folder, tokens, dollars, and whether the dollars are real money or list prices (`dollars_source`). No prompts, no titles, no ids of chats, nothing from the harnesses' folders.
- **How.** One machine is given the other's ssh address in Settings. It can be only one of them: on the operator's machines ssh goes one way, on purpose, and that stays so. That Bridge runs a small command over there, sends its own figures along and gets the
  others back. So one connection serves both. It uses the operator's existing key, never asks for anything, and gives up after 30 s.
- **The command** is written by every start of Bridge on Linux, always to `~/.local/share/bridge/usage-share`, so that the address is all that Settings needs. It brings Bridge's own PATH, its data folder and the variables that say where harnesses keep their data, because a sign-in by ssh may not have them. The machine that is asked has to be a Linux one for now.
- The machine that is asked has nothing to turn on: whoever can sign in to it by ssh could read these figures anyway.
- It happens after the start, every 10 minutes while a window is open, and when the Usage tab is opened. The other Bridge need not be open: the command counts for itself, from its ledger and the harnesses' logs.
- **How it is kept.** The other machine's turns go into the ledger with that machine's own number in a new column, under a key of their own, so that a repeat changes nothing and a new name makes no second machine. Every question the ledger answers today goes on meaning "this machine"; only the Usage tab and the sums below ask for all.
- **What is shown.** The statusline's dollars and the "today" figure are the sum. The tooltip names the parts: "this computer $12.40 · <name> $3.10 (as of 14:05)". The Usage tab gets a choice, all or one of them, once there is another machine. The monthly cap counts the sum.
- When the other machine cannot be reached, its last figures stay, with their time. Figures of an earlier month are not added to this one; Claude's month is one of UTC and ends hours before or after the others'. An unknown cost stays unknown.
- A version that the other side does not understand is left alone, and Settings says which side needs the newer Bridge.

### 8. Newer versions

- **Tests on GitHub** (`.github/workflows/tests.yml`) run on every push: the unit tests on Windows and on Ubuntu 24.04, and the window tests on Ubuntu. The workflow starts a systemd user session, and a test that would be skipped for want of one counts as failed there. No secrets, no harnesses.
- Settings gets a section "Computers", with "Tell me about newer versions" and the other machine's address. **Both are off until the operator turns them on**, so the work laptop makes no new connection.
- When it is on, Bridge asks `origin` for its newest `main` after the start and every 6 hours, and GitHub whether that version's tests passed. Only one that passed on both systems is offered: "A newer Bridge is ready", with **Update and restart**. While the tests still run, or without network, it looks again after 15 minutes.
- The button first fetches the packages that the newer version needs, then moves `main` forward (`--ff-only`), closes Bridge and starts it again. So without network nothing has changed yet. Before it moves anything it looks once more whether somebody has begun to work in the checkout. If git stops half-way, at a file in use, what it has replaced goes back. If chats are working, or wait for something that still runs, it asks first. They can be resumed afterwards.
- It is not offered when the checkout is on another branch, has changed files or commits of its own. Then the text says so, and nothing is touched.
- The new Bridge is started by a small waiting program that lets the old one finish first: through a shortcut and `explorer.exe` on Windows, in an unbound scope on Linux. Python's packages cannot be replaced on Windows while they are in use.
- When the newer one ends with an error within its first minute, that program puts the checkout back, starts the version before and shows a box with the reason. A checkout that somebody has worked in since the update is left as it is, and the box says so.

### 9. The setup check and the sign-ins

`uv run bridge --check` prints one line for each thing Bridge needs here (window, holding processes, git) and for each harness: installed or not, its version and whether that is the one Bridge was tried with, signed in or not, and the command for whatever is missing, for this system. It also says when the PATH in the menu entry is not the terminal's any more.
It changes nothing, and never prints an address, a name or a key. The README's setup part gets the same table, with where each sign-in is kept and whether it may be copied:

| | Kept | From one machine to another |
|---|---|---|
| Claude Code | a file, renewed by itself | sign in on each; a shared copy can sign the other machine out |
| Codex | a file, renewed by itself | sign in on each, for the same reason |
| opencode Go | a key in `auth.json` | may be copied |
| Mistral Vibe | the system's keyring | sign in on each |

### 10. Tests

- The unit tests run on both systems. A test of a Windows part says so and is skipped on Linux, and the other way round. Tests with example paths take them from the system they run on.
- The tests of `ProcessJob` and `HeldClient` are the same for both: what holds on Windows has to hold on Linux.
- `bridge.testkit` starts its window on Linux with `--offscreen` and closes it with SIGINT. The scenarios stay the same files. A process is in one scope only, so the test kit makes it and tells Bridge its name, and Bridge stays in it.
- On the Windows PC `tools/linux_tests.py` runs the tests on Linux in a container, so that a change can be tried on both systems before it is pushed.
- Where there is no systemd user session, tests that need a scope are skipped and say so, but not on GitHub (section 8). The product has no switch for that.
- Before each merge the whole suite and `-m e2e` run on Windows too, because the start-up code moves.

### 11. Rules that change (`AGENTS.md`)

- "Windows 11 only" becomes "Windows 10 and 11, and Linux with systemd and X11 (tried on Linux Mint 22.3)".
- The dependencies stay the three, "and on Linux also `PySide6` and `QtPy`, through pywebview's `pyside6` extra".
- "App data lives under `%LOCALAPPDATA%\Bridge`, on Linux under `~/.local/share/bridge`."
- New: "What differs between the systems lives in `bridge/system_windows.py` and `bridge/system_linux.py`, behind `bridge/system.py`. A change is done when the tests pass on both. A new harness, or a new use of one, is tried live on both systems, and its acceptance table has a column for each."
- New: "On Linux every harness process runs in a systemd scope bound to Bridge's own."
- New: "Bridge asks `origin` and GitHub about newer versions, and swaps usage figures with one other machine by ssh, only where the operator turned that on; the machine that is asked answers whoever can sign in to it by ssh. The figures hold no prompts and no titles."

### 12. What the second phase needs from this one

- The system is the service's, not the browser's (section 5).
- Folders and files are picked with the window's own dialog today. Phase 2 needs a picker that asks the service instead. Nothing is prepared for it here.
- The service runs without a window, as `--browser` shows. On Linux it can become a service of the user's.
- The ssh address in Settings names the machine that phase 2 would open chats on.

### 13. Who does what on the Linux machine

- **The agent, over ssh, after one yes from the operator for each milestone:** installing `uv`, opencode and Vibe in the home folder, the checkout, the menu entry, live chats in a scratch folder, and ending its own Bridge hard to see what is left.
- **Once, because the operator asked for it (ON-044):** copying opencode's key, and its settings with the one Windows path in them changed. A project's `.env` files are copied when that project moves. This sets up a new machine. It is not something Bridge does, and the rule
  that harness settings are never edited stays.
- **The operator:** the one system package, Vibe's sign-in in the browser, and what only eyes can judge: the icon in the panel, the dialogs, coming back over NoMachine.
- Codex without its sandbox is tried in a container, because switching it off needs root.

## Order of work

1. **Bridge opens on Linux:** sections 1 to 5 and 10, the rules (11), and the tests on GitHub (8). At its end the operator can use it there with Claude Code and Codex.
2. **Every harness, as safe as on Windows:** section 6, opencode and Vibe installed and tried, helpers and workers.
3. **Both stay in step:** the rest of section 8, and section 9.
4. **Usage of both machines:** section 7.

## Acceptance, live on the Linux machine

Tried on 2026-12-25 and 26 with Claude Code 2.1.358, Codex 0.179.0, opencode 1.19.5 and Vibe 3.1.0, on Linux Mint 22.3 with kernel 6.17 and systemd 255. "For the operator" is what only eyes at that screen can judge.

| Check | Seen |
|---|---|
| Bridge starts from the menu and from a pinned icon; the window sits on that icon | From the menu entry the window is there after 1.0 s, with the name that the entry gives it. The pinned icon: for the operator |
| A second click brings the window to the front | After 0.3 s, also when it was minimized; a maximized one comes back maximized |
| A chat with each harness: a message, a file edit with its diff, a permission card allowed and one denied, Interrupt, Stop, Resume | Claude Code (Haiku 5.5), Codex (GPT-6 Luna) and opencode (DeepSeek V4.1 Flash): all of it. opencode asks for no card inside the folder and gives no diff for a new file, as on Windows. Vibe: up to its sign-in, which is for the operator |
| Codex: a write outside the folder and `git push` show a card; with its sandbox off the writing modes are refused | The write shows a card. The push was refused by Codex's sandbox and nothing arrived; the model did not ask to go further, so there was no card. Without user namespaces the writing modes are refused with bubblewrap's message, and nothing is written |
| After Stop, after closing Bridge and after killing it, nothing of any chat is left, also not a detached command | Nothing: after Stop (0.1 to 0.5 s), closing (0.3 to 6 s, the longest with Claude at work), `kill -9`, `systemctl --user stop` of its scope, and Ctrl+C. The last record of the chat is "stopped" |
| An editor opened from Bridge stays open when Bridge closes | Yes: the desktop's editor, by a click on a link to a file with a blank and an ü in its name |
| Copy, paste an image, drop a file, the folder and file dialogs, a file link with a line number | All of it on an X server in the container. VS Code's line only in the tests |
| "Needs you" marks the panel | Yes, while a card waits and another window is in front |
| A web helper, a folder helper, a worker that edits and runs tests; the worker is refused a path outside, `git push` and `sudo` | Claude (Sonnet 5.6) with DeepSeek V4.1 Flash on opencode: folder 5 s, web 10 s, a repair whose check passed 12 s. Refused: `git push` and `sudo` by Bridge, `cat /etc/hostname` already by opencode's own rule. `.venv/bin/python` may run |
| Closing and opening NoMachine leaves the window alive | For the operator |
| The month's dollars on both machines are the sum, and match what each counts for itself | Yes, with both computers and a copy of the ledger, for all four harnesses; a second swap changes nothing. The first one is done 8 s after the window opens, and the other computer answers in 0.7 s. When it cannot be reached, that is said after 10 s, and its last figures stay with their time |
| A new version pushed from one machine is offered on the other, only after its tests passed, and installs with one click | Yes. While GitHub's tests ran, only Settings said so. After one click the window was gone and back within 3 s on Linux and 8 s on Windows. A version with another package starts without network. One that does not start gives way to the version before by itself, and a box names the reason. Tried on both systems, with clones whose `origin` held these versions, and at the end with GitHub's own `main` |
| On Windows: the whole suite, `-m e2e`, and the operator's own start, unchanged; `uv sync` installs nothing new | The suites pass. A start from this branch with another data folder shows the same as `main`, at the same speed. `uv sync` would change nothing but Bridge itself |

## Left to the builder

The names inside the two halves beyond what other modules use, the wording of cards and tooltips, how the page keeps the system, the layout of the "Computers" section, and how the tests are grouped.

## Calls made here

Made by the agent, for the operator to check:

1. The data folder on Linux is `~/.local/share/bridge`, in lower case, as is usual there.
2. A chat that cannot be held does not open. There is no weaker way to run it.
3. Only versions whose tests passed are offered.
4. "Tell me about newer versions" is off until turned on, on every machine.
5. The sums (statusline, today, the monthly cap) cover both machines; the split is in the tooltip and the Usage tab.
6. PySide6 and not PyQt6, because of the licence.
7. A worker may start a program in the repository that is a link leading out, as `.venv/bin/python` is on Linux (section 6). This is looser than following every link, and what makes the project's own Python usable.
8. Whoever can sign in to the Linux machine by ssh gets its usage figures, without a switch there (section 7).
