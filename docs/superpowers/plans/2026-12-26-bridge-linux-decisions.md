# Decisions taken while Bridge learned Linux (ON-044)

What the two plans ([Bridge on Linux](2026-12-25-bridge-linux.md), [Bridge on two computers](2026-12-26-bridge-two-computers.md)) and their [design](../specs/2026-12-25-bridge-linux-design.md) left open, or had different. The builder decided it on the way, for the operator to check: what, why, and what it costs if it is wrong.

## Part 1: Bridge on Linux

### The seam between the systems

- `system_linux.py` had every name from the start and raised `NotImplementedError` until its task came — the test that compares the two halves needs all of them — costs nothing.
- Constants WINDOW_TITLE, APP_ID, TEST_APP_ID moved to bridge/names.py (app.py hands them on) — taskbar.py needs them and app.py cannot be imported from there — costs nothing.
- .ENV in capitals is denied to helpers on Linux for Vibe and opencode — the plan had it only for workers — stricter, costs a refusal at worst.

### Holding what a chat starts

- AcpClient.start waits until the process is in its scope (`holds()`), about 40 ms, instead of the design's "nothing to wait for" — so that an error of systemd is told in the chat, and "started" means held — costs 40 ms per chat.
- The members' folder is Bridge's own group's sibling (both in app.slice, said explicitly), not read from /proc/<pid>/cgroup — the program for Claude's SDK has no known pid — wrong only if systemd put it elsewhere, which `holds()` would show.
- A shared bridge/held_start.py starts a process in a job (AcpClient, codex_limits, opencode_config) — three copies otherwise — costs nothing.
- AcpClient ends the job, not the process, when it does not leave by itself — a leftover that has the pipes would keep wait() waiting for ever — on Windows only clients with a job of their own change (helpers that work, Vibe), for the better.
- strays() counts a process in the same hundredth of a second as both before and after — the kernel tells no more — may end one started up to 10 ms before the interrupted command.

### The window on Linux

- After four deaths within a minute the reason is told in a box of Qt's own over the window, not in a web page — a page needs the very process that does not stay — costs nothing.
- system.cannot_open(problem, log) is new on both halves — a Bridge started from the menu tells any problem at the start with notify-send, a missing library in words with its command — on Windows it does nothing.
- A scope made inside another bridge-*.scope is bound to that one — Bridge's own tests in a Bridge chat would otherwise outlive the chat — a Bridge that a chat starts on purpose ends with the chat, as on Windows.
- SIGHUP closes Bridge like SIGTERM — a closed terminal — costs nothing.
- Qt's own variables (QT_API, platform, Chromium flags, pywebview's QT_STYLE_OVERRIDE) go back to what they were once the window shows — a chat's own Qt or matplotlib would take them — costs nothing.
- The test kit's halves also offer ENGINE_VARIABLES, debugging(port), debugging_port() — the sandbox asked WebView2 by name — costs nothing.

### Folders, files, links and the start

- Bridge takes its own venv off PATH and VIRTUAL_ENV on Linux (system.forget_venv) — "chats find the same programs as in a terminal" — on Windows chats went on finding Bridge's own python first (seen in this very chat). Changed there too on 2026-12-26, on the operator's word (ON-046).
- `_GUID` in make_shortcut.py uses c_uint32 instead of wintypes.DWORD — on Linux that is 8 bytes and the module did not load — the same on Windows.
- Pywebview's scripts go only into pages that did load (loadFinished(ok)) — a load that another cuts short "finished" too.
- The test driver waits for pywebview before its reload and for `pywebviewready` after it — two races of the driver, one old, one made worse by the first fix — launches take ~0.1 s longer.

### The page's words for each system

- The page's tests are in a new file tests/test_gui_system.py, not in the 7,800 lines of test_gui_layout.py — costs nothing.
- Index.html keeps the words for Windows, and system.js puts the Linux ones in at the start (fitWords) — one file served on both, byte for byte the same on Windows.
- The text about a link that is no local file now says "a file on this computer" on both systems instead of "a local drive path" — one text — costs nothing.
- On Linux a link that pywebview opens itself (target=_blank) goes out only for http and https — webbrowser would hand on anything — costs nothing.

### Codex

- A Codex command on Linux is unwrapped by reading its quotes exactly, not with Python's shlex — shlex keeps `\$` inside double quotes and a shell does not — checked against bash with 1,159 random quotings, all the same.
- A Codex command that a shell would still fill in ("... $HOME" in double quotes) is shown whole — a card shows what runs — costs a longer line.

### Tests on GitHub

- The two tests that used to hang on Windows stay in, on GitHub too — their cause (git asked through asyncio) is gone, they passed 8 of 8 — a hang would end the job after 30 minutes.
- One list of system packages, tools/linux_packages.txt, for the container and for GitHub — two lists drift — costs nothing.
- The window job also runs e2e_acceptance — it costs 10 s there.
- The Windows job opens no window. Tried: on the test kit's hidden desktop WebView2 does not start there ("Invalid window handle"), and on the ordinary one the window opens, but the engine leaves out its debugging port; the user there is an administrator. So the window tests on Windows are run on a person's computer before a change goes out, as `AGENTS.md` says — if wrong: a version whose window does not open on Windows is offered as "passed".

### Drawing

- On Linux Bridge draws in software, on the desktop too (`QT_QUICK_BACKEND=software`, `QT_XCB_GL_INTEGRATION=none`) — on the machine with a real graphics card it crashed at the start: Qt has its graphics thread in Bridge's own process, so a driver that fails would end every chat. Measured 36 instead of 23 % of one core while a chat works, 60 frames a second both ways — if wrong: no WebGL in the page (nothing uses it), somewhat more processor time on very large windows.

### What a worker may run

- A full path inside the repository or opencode's folder in the temp folder is looked at, any other is outside without a look, also when a link leads there — a dead network drive would hold Bridge up — if wrong: a repository reached by a third name is refused, one step for the worker.
- The Python of a virtual environment (a link that leads out) may also be named and looked at (`[ -x .venv/bin/python ]`, `PYTHON=.venv/bin/python make`), not written to — on Windows it is a real file and may be used like that — if wrong: none seen.
- Inside a word, `/x` counts as a path only when there is a folder `/x` — `"/api/users"` in an argument leads nowhere — if wrong: none, a path without its first folder can be neither read nor made.
- More verdicts change on Windows than the design's program names: `kill` fed by another program, `kill -9 -1`, `$PPID`, `os.environ.copy()` and `{**os.environ}` printed, `yarn info` and the like, `openssl s_client`, `fuser -k`, `trash-put` are refused now; `npx tsc -p x`, `cut -d/`, `git log -S/x` may run — the lists are shared, and each is a hole or a false refusal on both systems; the 338 recorded commands keep their verdicts — if wrong: one step for a worker.

### After the reviews

- A chat whose harness has died without a word is now noticed on Windows too, although "nothing changes on Windows" — the code is shared, and a chat that stays on "working" for ever helps nobody — if wrong: none known.
- `grep -R` below a folder with more than 50,000 names (a link counts ten) is refused instead of looked through — the look runs where everything else of Bridge waits — if wrong: a worker uses `grep -r` instead.
- Part 1 changed what a worker may run on Windows as well, and that stays: `ps e`, `nmap`, `mail`, `expect`, `parallel`, `import pyautogui` are refused; `watch`, `script`, `flock`, `strace`, `busybox` are looked through — if wrong: a refused command that a worker says something about.
- What the rule for workers does not see stays so: sed's e, r and w, shell escapes of vim, gdb and sqlite, `echo … | xargs cat`, what a script file does — it stops accidents and is no wall — if wrong: small.
- A real logout and software drawing on a large monitor were not tried — only eyes on that computer can judge them.

## Part 2: Bridge on two computers

### The plan

- The plan is executed without a separate yes for it — the operator approved the design with this part in it, gave one yes for all gates, and was told that this follows directly — if wrong: work on a branch that can be left out; both switches are off.

### The setup check

- Another version than the tried one stays "ok" and only names the tried one — Claude Code renews itself nearly every day, so a note would always be there — if wrong: a word less loud.

### Is there a newer version

- The address in origin's own config decides which GitHub repository is asked, not the one git makes of it — the plan only says slug_of(url) — if wrong: an address written in shorthand (insteadOf) says 'not on GitHub'.
- When the same version was tested more than once, one success for each system is enough — a push to a branch and then to main tests it twice — if wrong: a version that failed once by chance is offered.

### Installing it and opening it again

- `Updates(repo, folder, tests)` has a folder of its own in the data folder, and `hand_over(args, log)` replaces `next_start` — the small program reads what it has to do from a note beside it, so nothing has to be quoted into a shortcut, and the note's going is the sign that Bridge may close — if wrong: none seen.
- `system.start_after(argv, folder)` takes the folder for the shortcut — with `--data-dir` the usual one is the wrong one.
- When the newer Bridge ends badly within a minute, the checkout goes back to the version before and that one is started (`git reset --keep`, which refuses over changed files) — Review Focus 2 asks for "a Bridge that starts" — if wrong: a newer version that failed for another reason has to be installed again.
- The copy of after.py that runs is the old version's, kept in memory from the start — the checkout has moved by then, and the two sides of the note must fit.
- The packages are fetched with the newer version's own files (git archive), Bridge itself included — else the build of it would ask the network at the next start.
- Op `restart` in the service, apart from `install_update` — so that opening again can be tried in a real window without an update.

### The bar in the window

- `install_update` answers at once and works in the background, and the page is told how it goes (kinds installing, installed, failed) — a page's requests wait for each other, and packages can take minutes — if wrong: none seen.
- The page restarts Bridge after the installing, not the service: only the page knows whether something attached would be lost by then.
- An unsent text in a message box does not make it ask — Bridge keeps those and shows them again after the start (ON-045); attached files, open dialogs and half-written answers do.
- After a look that told nothing (no network, tests still running) it looks again after 15 minutes instead of 6 hours — if wrong: four more questions to GitHub an hour, 60 are free.
- `update_state` answers only the state; whether the switch is on is in the settings the page has.

### What two computers swap

- The ledger's column `machine` holds the other computer's number, not its name — the plan wants a computer with a new name to be the same one — if wrong: none.
- "as of" is when the figures came, by this computer's clock — clocks differ, and the operator looks at this one.
- Also `month_total` is swapped, and `share.answer` gives `refused` when the asked computer did not take the asker's figures — so that the asker can say it.
- The command lies at ~/.local/share/bridge/usage-share whatever XDG_DATA_HOME says, carries Bridge's own PATH and the variables that say where harnesses keep their data, and names the data folder — a sign-in over ssh may lack them, and would then count something else.

### Asking the other computer

- `computers` in the answer has this computer's own part first (id None), and is empty when there is no other one — the tooltip needs both parts, and the page need not subtract.
- `usage` takes `computer`: a number, null for this computer, or nothing for all — "*" counts only those that are known now, so one whose address was taken out is not in it.
- `swap_usage` answers at once and the page hears `usage_changed` when it is done; how the last swap went is in `usage_summary` as `swap` — the requests of a page wait for each other.
- An address that is changed or taken out forgets the last figures of the other computer; its turns stay in the ledger, unseen.
- `bridge/programs.py` runs git, uv and ssh the same way (all of what they start ends with them) — the code was in updates.py.

### The page

- The tooltip of "today" is on the Usage button in the sidebar; without another computer it has none — the plan names no place.
- Figures of another month, day or of unknown cost show as a dash with their time, never as zero.

### Tried with both computers

- Another computer that answers under the same name with another number replaces the one before (a new data folder over there) — else its turns count twice — if wrong: two computers that really have the same name cannot both be shown, but there is only one other anyway.
- The folder of an update's packages is deleted by the small starter, or at the next update — on Windows Bridge has the same files loaded and cannot — if wrong: about 150 MB stay until then.
- After going back, the operator hears of it after 10 s instead of a minute — the window is there after seconds — if wrong: a version before that ends badly after 10 s is called "back".
- Before the review the update was tried with clones whose origin (the GitHub address, by insteadOf) held the newer version, and GitHub was really asked about it — the plan wanted a newer commit on main itself, which would have put an unreviewed version there. After the review it was tried with GitHub's own `main` on both systems.

### The Usage page's buttons

- The text under "Usage & Spend" now stands below the row of buttons, also for whoever has only one computer — the plan wants nothing in the page to change without the switches, but the buttons must not move under the mouse, and two layouts for that would be worse — if wrong: a line of text in another place.

### After the review

- When git stops half-way in an update, only the files that already say what the newer version says go back, and not everything (`git reset --hard`, as the reviewer proposed) — what somebody saves in that moment stays — if wrong: a few more lines.
- `passed_on_github` raises when GitHub does not say how the tests went; the plan has None for that — "not passed yet" would be a wrong reason, for ever behind a proxy that only git knows — if wrong: none seen.
- The Linux half, ssh, GitHub, Explorer and the message boxes, which the reviewer only read, were tried live by the builder — if wrong: seen at the first real update.
- That no button of the Usage page moves under the mouse is checked by the window tests — if wrong: cosmetic.
- Logs of Claude Code or Codex that are copied to the other computer count on both. The README says not to copy them — if wrong: figures too high after such a copy.
- With two computers in different time zones the other's part is a dash for the hours between the two midnights — if wrong: nobody sees it as long as both are in the same one.
- A newer version that is started by hand instead of with the button has no way back by itself: nothing is there to watch it, and its tests passed — if wrong: git by hand, or an agent.
- If another program has libraries of the same `.venv` loaded during the restart, on Windows the new packages cannot be put in place. The box names the file — if wrong: Bridge has to be started by hand once more.
- Programs that read `ledger.sqlite` themselves would now count both computers. None of the operator's other projects does (searched) — if wrong: such a program needs `machine IS NULL`.
- An open window on the computer that is asked is not told of new figures; they come with its next turn, with their time — if wrong: ten minutes.
- The limit of 20 MB for an answer is looked at once everything is there: it is the operator's own computer — if wrong: memory for a moment.
- A look for a newer version can collide with the operator's own git command; then git says so, and the next look goes through — if wrong: small.

## Small points that were found and left

Found by the reviewers, and not worth a change by themselves.

- A Bridge started with `nohup` in a terminal closes with that terminal all the same.
- Without cgroup v2 one sentence of the setup check says the same thing twice.
- A path with a double quote in it is no link in the chat.
- After `cd`, `$PWD` still means the top; `$(pwd)/link/..` judged as the kernel reads it; a `cd` after `{`, `if`, `while` is not followed (each needs a link that leads out).
- `npx tsc` looks outside when node_modules is a link that leads out.
- `ls images/*.png` over 100,000 files takes 0.6 s on the event loop; 20,000 `=` in one word 0.5 s.
- `ls .venv/bin/python*` and `ls .venv/bin/*` are refused on Linux.
- The end of the desktop session is written down as a crash of the page ("normal, code 0") — check whether the page shows it.
- "Text editor" for a file that can be run goes to xdg-open when the desktop has no editor.
- `ps aux` shows other chats' command lines, with a blueprint's text and the tool server's key (older on Windows).
- Commands that a worker may run although their likes are refused: `fd … -X rm -rf`, `pm2 restart all`, `import -window root`, `mosh`, `cpan`, `mise install`.
- Refused without a reason on both systems: `git log -S '/api/users'`, `cut --delimiter=/`, `IFS=/ read a b <<< x/y`.
- Software drawing: keep a value the operator has set in the environment, as a way back on a large monitor.
- The version before this part, started again by hand, counts both computers' turns as its own.
- When an installed version is not started at once and the window reloads, the page is the newer one and the service still the older.
- Absurd values from the other computer (numbers beyond 64 bits) end in an error text instead of "not understood"; two such turns break "All computers".
- The command that answers reads all Codex logs each time (0.3 s for what the Linux machine has, 3-4 s for 420 MB; some GB would pass the 30 s).
- The package folder is deleted on the service's own thread: 0.8 s standstill once per update.
- For some seconds after the start Settings says "…, which asks this computer" on the computer that asks.
- The computer that is asked never forgets the other one; ~/.local/share/bridge/computers.json has to be deleted by hand.
