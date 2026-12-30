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

Not tried yet: the end of the desktop's session and a reboot, Windows, and which tools are signed in before anybody has
logged on.
