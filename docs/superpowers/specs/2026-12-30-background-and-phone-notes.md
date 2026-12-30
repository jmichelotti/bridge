# The background Bridge and the channel for a phone: what was tried

Findings for ON-051, tried before anything was built on them. Each says on what system, with which versions, and what
follows from it. The contract of the channel is `docs/phone.md`.

## A service in place of a window (Linux, 2026-12-30)

Linux Mint 22.3, systemd 255, Python 3.12, Claude Code 2.1.358, claude-haiku-5-5. A throwaway program called
`make_manager`, `build_app` and `serve` on scratch data, as a user unit that was not enabled, with `BRIDGE_SCOPE` naming
the unit. One made-up chat with processes that detach themselves, and one real Claude chat of one turn ($0.008).

| Tried | Seen |
|---|---|
| Start | Answers 0.3 to 0.4 s after `systemctl --user start`. `scopes.hold_bridge` takes a `.service` for its own group as it stands |
| Chats | Each in a scope of its own in the same slice, `BindsTo` and `Before` the unit. Claude's own children (`npm`, `node`) are in it too |
| `systemctl --user stop` | Ends everything, also what had detached itself with `setsid` and `nohup` |
| The service killed with SIGKILL, `Restart=on-failure` | All of the old chats' processes are gone within 0.01 s; the next Bridge is there after the restart delay |

Three things have to change for a service:

1. **A chat's scope must not be named after the unit.** `ProcessJob` makes `bridge.service-1.scope` of it, and a service
   keeps its name when it starts anew, where a scope of Bridge's own has the process number in it. After a restart the
   first chat could not start: "Unit … was already loaded". Named after the process (`bridge-<pid>-1.scope`) it works.
   `kill_tree` looks for the same beginning of the name.
2. **A Bridge that is started inside a chat was not bound to that chat,** because `_ask_for_a_scope` knows a chat's scope
   by `bridge-[\d-]+\.scope`. It would have outlived the chat. The name with the process number cures this too.
3. **`systemctl --user restart` leaves alone what a chat's scope still holds.** Stop and start do not, and neither does a
   crash. It matters only where Bridge could not close its chats itself, for instance because systemd ended it for
   taking too long. The unit's `BoundBy` names such scopes, so a Bridge that starts as a service can end them before
   it loads its chats.

Closing took 0.05 s with the made-up chat and 10 s with the real one. The Claude SDK waits 5 s for its program to end by
itself and 5 s more after a SIGTERM, and up to 20 s in the worst case. Chats close side by side, so this does not add up.
The unit must give Bridge more time than that.

**Two starts at once (B4).** Ten rounds, each with two `systemctl --user start` and two direct starts within 30 ms, in
changing order: one owner each time, and the direct starts were answered and gone after 0.05 s. The answer has to be
there from the moment the lock is held, before the chats are loaded. systemd makes one of two starts of a unit.

**The desktop's variables** (names only): `systemctl --user show-environment` has `DISPLAY`, `XAUTHORITY`,
`DBUS_SESSION_BUS_ADDRESS`, `SSH_AUTH_SOCK`, `XDG_CURRENT_DESKTOP` and `XDG_SESSION_TYPE` while somebody is logged on; no
`WAYLAND_DISPLAY`, since it is X11.

Not tried yet: the end of the desktop's session, a reboot, and which tools are signed in before anybody has logged on.

## A task without a trigger (Windows, 2026-12-30)

Windows 10 (19045), Python 3.12.13, Claude Code 2.1.358, claude-haiku-5-5. The same throwaway program, started with `uvw`
by a task of the user's own (`Register-ScheduledTask`, logon type Interactive, run level Limited, no trigger).

| Tried | Seen |
|---|---|
| Making and removing the task | Works without administrator rights |
| `schtasks /run` from an ssh prompt that ends then | Bridge goes on. It answers after 0.7 to 3 s and runs in the session of whoever is logged on, also while that is disconnected |
| `schtasks /run` from a process inside a kill-on-close job, which is closed then | Bridge is not in that job and goes on |
| Bridge ends by itself | Everything its chats had started is gone within 0.1 s, also a process that detached itself |
| One real Claude chat of one turn ($0.009) | Runs and ends with Bridge; closing took 5 s |
| Two starts at once (B4) | Ten rounds, each with two `schtasks /run` and two direct starts within 65 ms: one owner each time, the others gone after 0.1 s. The named pipe answers from the moment the lock is held |

What the task must say, because the defaults would be wrong:

1. **No time limit** (`-ExecutionTimeLimit ([TimeSpan]::Zero)`, written as `PT0S`). A task ends after 72 hours by default.
2. **Batteries:** `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`. By default a laptop that is unplugged ends it.
3. **`-Priority 5`.** The default, 7, starts Bridge below normal priority, and every chat inherits that. With 5 it is normal (tried).
4. `-MultipleInstances IgnoreNew`.

**Ending the task does not end Bridge.** `schtasks /end` ends `uvw` only; Bridge goes on, and the task counts as ready
again. So quitting always goes through Bridge itself, and whether Bridge runs is never read from the task's state.

For whoever writes tests: two processes that append to one file on Windows overwrite each other's lines.

Not tried yet: logging off and on, and a window as a child of a Bridge that a task started.

## Slice 1 as built, tried live (2026-12-30)

`bridge --at-login on` for a scratch data folder, so with a unit and a task of their own names that are not started at the
login. Same systems and versions as above.

| Tried | Linux | Windows |
|---|---|---|
| `on`, `on` again, `state`, `off` | Unit written once, not enabled; the second `on` changes nothing | Task with `PT0S`, priority 5, batteries, `IgnoreNew`, no trigger; no Startup entry |
| `--start`, and again | 0.5 s; the second finds the first | 1.0 s; the same Bridge |
| A window of the Bridge that runs | Opens after 0.1 s of `bridge` | Not tried live; the window tests cover it |
| `on` and `off` while Bridge runs | It goes on, and quits when told to | The same, also while the task is registered anew over itself |
| A real Claude chat (two turns, $0.01) | In a scope bound to the unit; stopped after `systemctl restart`, continued by the next message | None |
| What the chat gets from the desktop | All six variables as they are now; the SSH agent answers; a commit signed with an SSH key is good | The session's own |
| `systemctl restart` with a chat open | 10 s, the time the Claude SDK takes to close; nothing left | |
| Bridge killed | Its chats are gone after 2 s, it is there again after 5 s | |
| `--quit` | 0.2 s with no chat open | 0.3 s |

What the first start costs since the window is a process of its own: 1.13 s in place of 1.02 s, from the launch to a page that
can be used (Linux, made-up tools, median of five).

Not tried: a start at the login itself, a reboot, a logout of the desktop, the Startup entry, and an update from the
version before this one.
