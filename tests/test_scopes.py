"""On Linux what a chat starts ends with it, and all of it with Bridge, in systemd scopes (ON-044)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

if os.name == "nt":
    pytest.skip("Linux: systemd scopes", allow_module_level=True)

from bridge import held_start, scopes, system
from bridge.adapters.acp import AcpClient, AcpError
from bridge.adapters.claude import ClaudeAdapter
from tests.processes import alive, gone, start_held

pytestmark = pytest.mark.scope

PIPES = {"stdin": asyncio.subprocess.PIPE, "stdout": asyncio.subprocess.PIPE}


def _show(unit: str, what: str) -> str:
    return subprocess.run(["systemctl", "--user", "show", "-p", what, "--value", unit], capture_output=True, text=True).stdout.strip()


# Starts three that try to get away, and says who they are: one in a session of its own, one with an empty
# environment, and one that ignores SIGTERM and whose parent ends at once.
_ESCAPES = r"""
import json, os, subprocess, sys, time
sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
own_session = subprocess.Popen(sleep, start_new_session=True)
bare = subprocess.Popen(sleep, env={})
stubborn = "import os, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(os.getpid(), flush=True); time.sleep(60)"
orphan = f"import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', {stubborn!r}], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True); print(p.stdout.readline())"
third = int(subprocess.run([sys.executable, "-c", orphan], capture_output=True, text=True).stdout)
print(json.dumps([own_session.pid, bare.pid, third]), flush=True)
time.sleep(60)
"""


def test_what_tries_to_get_away_does_not() -> None:
    async def run() -> None:
        job = system.ProcessJob()
        proc = await start_held(job, [sys.executable, "-c", _ESCAPES], **PIPES)
        away = json.loads(await proc.stdout.readline())
        assert all(map(alive, away)) and {proc.pid, *away} <= set(job.pids())
        job.close()
        assert await asyncio.to_thread(gone, proc.pid, *away, within=1)
        await proc.wait()

    asyncio.run(run())


# A Bridge in small: it holds itself, starts a stubborn child that is held and a program that is not, and says who they are.
_BRIDGE = r"""
import json, signal, subprocess, sys, time
from bridge import scopes
scopes.hold_bridge()
job = scopes.ProcessJob()
stubborn = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); time.sleep(60)"
child = subprocess.Popen(job.wrap([sys.executable, "-c", stubborn]), stdout=subprocess.PIPE)
job.adopt(child.pid)
child.stdout.readline()
free = subprocess.Popen(scopes.outside(["sleep", "60"]), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
while "/bridge-" in open(f"/proc/{free.pid}/cgroup").read():
    time.sleep(0.01)
print(json.dumps([child.pid, free.pid, job.name]), flush=True)
time.sleep(60)
"""


def _a_bridge() -> tuple[subprocess.Popen, int, int, str]:
    env = {k: v for k, v in os.environ.items() if k != scopes.SCOPE_ENV}
    bridge = subprocess.Popen([sys.executable, "-c", _BRIDGE], stdout=subprocess.PIPE, text=True, env=env)
    held, free, unit = json.loads(bridge.stdout.readline())
    return bridge, held, free, unit


def test_when_bridge_is_killed_its_chats_end() -> None:
    bridge, held, free, _unit = _a_bridge()
    try:
        assert alive(held) and alive(free)
        bridge.kill()  # nothing of Bridge's own gets to run any more
        bridge.wait()
        assert gone(held, within=4)
        assert alive(free)  # an editor stays
    finally:
        bridge.kill()
        os.kill(free, signal.SIGKILL)


# A Bridge in small that takes a moment to close, and a chat in it. Both write down when they are told to end.
_TOLD = r"""
import signal, subprocess, sys, time
from bridge import scopes
note = "import sys; open(sys.argv[1], 'a').write(sys.argv[2] + chr(10))"
def write(what): subprocess.run([sys.executable, "-c", note, sys.argv[1], what])
def told(*_):
    write("Bridge is told")
    time.sleep(0.5)
    write("Bridge has closed")
    sys.exit()
signal.signal(signal.SIGTERM, told)
scopes.hold_bridge()
job = scopes.ProcessJob()
chat = "import signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: (open(sys.argv[1], 'a').write('the chat is told' + chr(10)), sys.exit())); print(1, flush=True); time.sleep(60)"
child = subprocess.Popen(job.wrap([sys.executable, "-c", chat, sys.argv[1]]), stdout=subprocess.PIPE)
job.adopt(child.pid)
child.stdout.readline()
print(scopes._own, flush=True)
time.sleep(60)
"""


def test_at_the_end_of_the_session_bridge_is_told_first(tmp_path: Path) -> None:
    """systemd ends what depends on another one before that. A chat would lose its harness while Bridge still works with it."""
    env = {k: v for k, v in os.environ.items() if k != scopes.SCOPE_ENV}
    bridge = subprocess.Popen([sys.executable, "-c", _TOLD, str(tmp_path / "said")], stdout=subprocess.PIPE, text=True, env=env)
    try:
        own = bridge.stdout.readline().strip()
        assert _show(own, "TimeoutStopUSec") == "20s"  # a Bridge that hangs does not hold up the end of the session for longer
        subprocess.run(["systemctl", "--user", "stop", own], check=True, timeout=20)
        bridge.wait(5)
        assert (tmp_path / "said").read_text().splitlines() == ["Bridge is told", "Bridge has closed", "the chat is told"]
    finally:
        bridge.kill()


def test_a_terminal_reaches_bridge_and_not_its_chats(tmp_path: Path) -> None:
    """Ctrl+C goes to every process of the group that Bridge was started in. Bridge closes its chats itself."""

    async def run() -> None:
        job = system.ProcessJob()
        proc = await held_start.start_held(job, ["sleep", "60"])
        assert os.getsid(proc.pid) == os.getpgid(proc.pid) == proc.pid != os.getsid(0)
        job.close()
        await proc.wait()

    asyncio.run(run())


def test_the_journal_does_not_learn_what_a_chat_was_given() -> None:
    """systemd writes the description of each scope into the journal, and takes the whole command line for it if there is none."""

    async def run() -> None:
        job = system.ProcessJob()
        proc = await start_held(job, ["sleep", "60", "0"])
        assert _show(job.name, "Description") == "A chat of Bridge's"
        job.close()
        await proc.wait()

    asyncio.run(run())
    free = subprocess.Popen(scopes.outside(["sleep", "60"]))
    try:
        until = time.monotonic() + 5
        while "/run-" not in (group := Path(f"/proc/{free.pid}/cgroup").read_text()):
            assert time.monotonic() < until, group
            time.sleep(0.01)
        assert _show(group.strip().rsplit("/", 1)[1], "Description") == "Opened from Bridge"
    finally:
        free.kill()
        free.wait()


def test_two_bridges_do_not_touch_each_other() -> None:
    one, two = _a_bridge(), _a_bridge()
    try:
        assert one[3] != two[3]
        one[0].kill()
        one[0].wait()
        assert gone(one[1], within=4)
        time.sleep(0.5)
        assert two[0].poll() is None and alive(two[1])
    finally:
        for bridge, _held, free, _unit in (one, two):
            bridge.kill()
            os.kill(free, signal.SIGKILL)


async def _nothing(*_args: Any) -> dict[str, Any]:
    return {}


# In a process of its own, because the answer is found once, when Bridge starts.
_NO_SESSION = r"""
import asyncio, sys
from pathlib import Path
from bridge import system
from bridge.adapters.acp import AcpClient, AcpError
system.hold_bridge()
print(system.cannot_hold())
async def nothing(*_): return {}
async def main():
    client = AcpClient([sys.executable, "-c", f"open({sys.argv[1]!r}, 'w')"], Path("."), nothing, nothing, nothing)
    try:
        await client.start()
        print("it started")
    except AcpError as exc:
        print(exc)
asyncio.run(main())
"""


@pytest.mark.parametrize("bus", ["nowhere", "not set"])
def test_without_a_user_session_nothing_starts(tmp_path: Path, bus: str) -> None:
    """As when Bridge is started over plain ssh. Bridge itself goes on, and every chat says why it does not."""
    env = {k: v for k, v in os.environ.items() if k not in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
    if bus == "nowhere":
        env |= {"XDG_RUNTIME_DIR": str(tmp_path / "none"), "DBUS_SESSION_BUS_ADDRESS": f"unix:path={tmp_path}/none/bus"}
    done = subprocess.run([sys.executable, "-c", _NO_SESSION, str(tmp_path / "ran")], capture_output=True, text=True, env=env, timeout=30)
    why, said = done.stdout.strip().split("\n")
    assert why != "None" and "bus" in why.lower(), done
    assert f"Bridge cannot hold what this chat starts, so it did not start it: {why}" in said
    assert not (tmp_path / "ran").exists()


def test_arguments_arrive_as_they_are(tmp_path: Path) -> None:
    """systemd would fill in `$HOME`, `${USER}` and `%h` if it were let."""
    folder = tmp_path / "Prüf $ordner 100%"
    folder.mkdir()
    words = ["$HOME", "${USER}", "%h", "%%", "$$", "a b", "ü", "'\"\\", "two\nlines", "", "x" * 100_000]
    code = "import json, os, sys; print(json.dumps([sys.argv[1:], os.getcwd(), sys.stdin.readline(), os.environ['LEFT_ALONE']]), flush=True); sys.exit(7)"

    async def run() -> None:
        job = system.ProcessJob()
        proc = await start_held(job, [sys.executable, "-c", code, *words], cwd=str(folder), env={**os.environ, "LEFT_ALONE": "$HOME"}, limit=1 << 20, **PIPES)
        proc.stdin.write(b"said\n")
        assert json.loads(await proc.stdout.readline()) == [words, str(folder), "said\n", "$HOME"]
        assert await proc.wait() == 7
        job.close()

    asyncio.run(run())


def test_the_program_for_a_caller_that_takes_only_a_path(tmp_path: Path) -> None:
    """Claude Code is started by its SDK. Its command is a link, which an update moves to the next version."""
    for version in ("one", "two"):
        program = tmp_path / version
        program.write_text(f"#!/bin/sh\nsleep 60 > /dev/null 2>&1 &\necho {version} \"$@\" $! $(cat)\nexit 5\n", encoding="utf-8")
        program.chmod(0o755)
    link = tmp_path / "claude code"
    link.symlink_to(tmp_path / "one")
    job = system.ProcessJob()
    held = job.program(str(link))
    link.unlink()
    link.symlink_to(tmp_path / "two")
    done = subprocess.run([held, "--a", "b c"], input="in", capture_output=True, text=True, timeout=20)
    said = done.stdout.split()
    assert said[:4] == ["two", "--a", "b", "c"] and said[5:] == ["in"] and done.returncode == 5
    left_behind = int(said[4])
    assert alive(left_behind) and left_behind in job.pids()
    job.close()
    assert gone(left_behind, within=1)
    assert not Path(held).exists()


# Says in which scope it is before and after it has held itself.
_WHERE = "from bridge import scopes; import os; w = lambda: open('/proc/self/cgroup').read().strip().rsplit('/', 1)[1]; a = w(); scopes.hold_bridge(); print(a, w(), os.getpid(), scopes.SCOPE_ENV in os.environ)"


def test_bridge_stays_in_the_scope_that_was_made_for_it() -> None:
    """The test kit makes one, because a process can be in one only."""
    unit = f"bridge-test-{os.getpid()}.scope"
    argv = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}", sys.executable, "-c", _WHERE]
    said = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, scopes.SCOPE_ENV: unit}, timeout=20).stdout.split()
    assert said[:2] == [unit, unit] and said[3] == "False"  # what Bridge starts must not take it for its own

    said = subprocess.run([sys.executable, "-c", _WHERE], capture_output=True, text=True, env={**os.environ, scopes.SCOPE_ENV: unit}, timeout=20).stdout.split()
    assert said[1] == f"bridge-{said[2]}.scope"  # it was not in it, so it made its own


def test_a_bridge_that_a_chat_starts_ends_with_the_chat() -> None:
    """Say, in its tests. It moves into a scope of its own, and would be out of the chat's reach there."""

    async def run() -> None:
        job = system.ProcessJob()
        env = {k: v for k, v in os.environ.items() if k != scopes.SCOPE_ENV}
        chat = await start_held(job, ["sh", "-c", '"$@"; true', "sh", sys.executable, "-c", _BRIDGE], env=env, **PIPES)
        held, free, unit = json.loads(await chat.stdout.readline())
        inner = int(unit.split("-")[1])
        try:
            assert chat.pid in job.pids() and inner not in job.pids()
            job.close()
            assert await asyncio.to_thread(gone, chat.pid, inner, held, within=5)
            assert alive(free)
            await chat.wait()
        finally:
            os.kill(free, signal.SIGKILL)

    asyncio.run(run())


def test_a_chats_scope_is_named_by_the_process_and_not_by_the_unit(monkeypatch: pytest.MonkeyPatch) -> None:
    """A service keeps its name when it starts anew, so a scope named after it could still be there."""
    for held_in in ("bridge.service", f"bridge-{os.getpid()}.scope", "bridge-1-2.scope"):
        monkeypatch.setattr(scopes, "_own", held_in)
        name = system.ProcessJob().name
        assert re.fullmatch(rf"bridge-{os.getpid()}-\d+\.scope", name), name


def test_a_service_is_a_scope_of_bridges_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scopes, "_own", None)
    monkeypatch.setenv(scopes.SCOPE_ENV, "x.service")
    monkeypatch.setattr(scopes, "group_of", lambda _pid: Path("/sys/fs/cgroup/app.slice/x.service"))
    scopes.hold_bridge()
    assert scopes.own() == "x.service" and scopes.cannot_hold() is None
    assert "BindsTo=x.service" in system.ProcessJob().wrap(["true"])


def test_a_bridge_inside_a_chat_of_a_service_is_bound_to_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scopes, "_own", "bridge.service")
    chat = system.ProcessJob().name
    own = f"bridge-{os.getpid()}.scope"
    group = {"now": chat}
    asked: list[list[str]] = []

    def busctl(argv: list[str], **_how: Any) -> subprocess.CompletedProcess:
        asked.append(argv)
        group["now"] = own
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(scopes, "group_of", lambda _pid: Path("/sys/fs/cgroup/app.slice") / group["now"])
    monkeypatch.setattr(scopes.subprocess, "run", busctl)
    monkeypatch.setattr(Path, "exists", lambda _self: True)
    assert scopes._ask_for_a_scope(own) is None
    [argv] = asked
    assert argv[argv.index("BindsTo") : argv.index("BindsTo") + 4] == ["BindsTo", "as", "1", chat]


def test_a_service_ends_what_an_earlier_one_left(monkeypatch: pytest.MonkeyPatch) -> None:
    """`systemctl restart` leaves alone what the scope of a chat still holds."""
    from bridge import at_login

    mine = f"bridge-{os.getpid()}-1.scope"
    left = ["bridge-41-1.scope", "bridge-41-12.scope"]
    others = [mine, "bridge-41.scope", "app-editor.scope", "bridge-x-1.scope", "other.service"]
    asked: list[list[str]] = []
    ended: list[Path] = []
    monkeypatch.setattr(at_login, "run", lambda argv, **_how: asked.append(argv) or (0, " ".join([*left, *others]) + "\n"))
    monkeypatch.setattr(scopes, "group_of", lambda _pid: Path("/sys/fs/cgroup/app.slice/bridge.service"))
    monkeypatch.setattr(scopes, "end_all", ended.append)

    for held_in in (None, "bridge-7.scope"):  # only in a service
        monkeypatch.setattr(scopes, "_own", held_in)
        system.end_what_was_left()
    assert asked == [] and ended == []

    monkeypatch.setattr(scopes, "_own", "bridge.service")
    system.end_what_was_left()
    assert asked == [["systemctl", "--user", "show", "--property=BoundBy", "--value", "bridge.service"]]
    assert ended == [Path("/sys/fs/cgroup/app.slice") / name for name in left]


def test_holding_a_bridge_ends_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The window's process holds itself too, inside the service, while its chats run."""
    monkeypatch.setattr(scopes, "_own", None)
    monkeypatch.setenv(scopes.SCOPE_ENV, "bridge.service")
    monkeypatch.setattr(scopes, "group_of", lambda _pid: Path("/sys/fs/cgroup/app.slice/bridge.service"))
    monkeypatch.setattr(scopes, "end_all", lambda _group: pytest.fail("it would end the chats that run"))
    system.join_bridge()  # `at_login.run` fails the test by itself
    assert scopes.own() == "bridge.service"


def test_a_lack_of_memory_ends_one_process_and_not_the_rest() -> None:
    async def run() -> None:
        job = system.ProcessJob()
        proc = await start_held(job, ["sleep", "60"])
        own = Path("/proc/self/cgroup").read_text().strip().rsplit("/", 1)[1]
        assert _show(job.name, "OOMPolicy") == _show(own, "OOMPolicy") == "continue"
        assert own in _show(job.name, "BindsTo") and _show(job.name, "TimeoutStopUSec") == "2s"
        job.close()
        await proc.wait()

    asyncio.run(run())


def test_nothing_is_left_of_a_scope_whose_processes_have_ended() -> None:
    async def run() -> str:
        job = system.ProcessJob()
        proc = await start_held(job, [sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=asyncio.subprocess.PIPE)
        assert proc.stdin is not None
        proc.stdin.close()  # held by now, so it can end
        await proc.wait()
        assert job.pids() == [] and job.strays(proc.pid) == set()
        job.close()
        return job.name

    name = asyncio.run(run())
    until = time.monotonic() + 15
    while _show(name, "LoadState") != "not-found":
        assert time.monotonic() < until
        time.sleep(0.05)


def test_kill_tree_ends_the_whole_scope_or_the_group_or_the_process_alone() -> None:
    async def run() -> None:
        job = system.ProcessJob()
        proc = await start_held(job, [sys.executable, "-c", _ESCAPES], **PIPES)
        away = json.loads(await proc.stdout.readline())
        await system.kill_tree(proc.pid)
        assert await asyncio.to_thread(gone, proc.pid, *away, within=1)
        await proc.wait()
        job.close()

        own = await asyncio.create_subprocess_exec("sleep", "60")  # in Bridge's own scope, which must not go
        await system.kill_tree(own.pid)
        assert await asyncio.wait_for(own.wait(), 2) == -signal.SIGKILL
        await system.kill_tree(own.pid)  # not there any more

        both = "import subprocess, sys, time; print(subprocess.Popen(['sleep', '60']).pid, flush=True); time.sleep(60)"
        first = await asyncio.create_subprocess_exec(sys.executable, "-c", both, stdout=subprocess.PIPE, start_new_session=True)
        second = int(await first.stdout.readline())
        await system.kill_tree(first.pid)  # it leads a group of its own
        assert await asyncio.to_thread(gone, first.pid, second, within=2)
        await first.wait()

    asyncio.run(run())


# Claude Code as far as opening a chat needs it. It notes each start, and what it leaves running.
_CLAUDE = r"""
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
server = subprocess.Popen(["sleep", "60"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
with open(here / "starts", "a") as starts:
    print(server.pid, file=starts)
(here / "session").write_text(str(os.getsid(0) == os.getpid()))  # a terminal's Ctrl+C does not reach it
for line in sys.stdin:
    asked = json.loads(line)
    if asked["type"] == "control_request":
        answer = {"subtype": "success", "request_id": asked["request_id"], "response": {"models": [], "commands": []}}
        print(json.dumps({"type": "control_response", "response": answer}), flush=True)
(here / "saved").touch()  # it was let go, not killed
"""


def test_a_claude_chat_takes_what_it_started_along(tmp_path: Path) -> None:
    """Its SDK starts it, under the name that `program` gives."""
    cli = tmp_path / "claude"
    cli.write_text(f"#!{sys.executable}\n{_CLAUDE}", encoding="utf-8")
    cli.chmod(0o755)

    async def emit(_event: Any) -> None: ...

    async def run() -> None:
        session = await ClaudeAdapter(cli_path=str(cli)).open(tmp_path, {}, None, emit)
        server = int((tmp_path / "starts").read_text())  # started once
        assert alive(server) and (tmp_path / "session").read_text() == "True"
        await session.close()
        assert (tmp_path / "saved").exists() and await asyncio.to_thread(gone, server, within=1)

    asyncio.run(run())
    assert list(scopes.runtime_dir().glob(f"bridge-{os.getpid()}-*.sh")) == []


def test_a_client_that_leaves_a_server_running_takes_it_along(tmp_path: Path) -> None:
    """The harness has ended by itself, and what its chat started has not."""
    note = tmp_path / "pid"
    code = f"import subprocess, sys; p = subprocess.Popen(['sleep', '60'], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); open({str(note)!r}, 'w').write(str(p.pid)); sys.stdin.read()"

    async def run() -> None:
        client = AcpClient([sys.executable, "-c", code], tmp_path, _nothing, _nothing, _nothing)
        await client.start()
        while not (note.exists() and note.read_text()):
            await asyncio.sleep(0.02)
        server = int(note.read_text())
        assert alive(server)
        await client.close()
        assert await asyncio.to_thread(gone, server, within=1)

    asyncio.run(run())


@pytest.mark.parametrize("ended_already", [False, True])
def test_a_harness_that_ends_at_once_is_not_taken_for_one_that_cannot_be_held(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ended_already: bool) -> None:
    """Also where it is over before Bridge has had a look at it (ON-066)."""
    start = asyncio.create_subprocess_exec

    async def start_and_wait(*argv: str, **options: object) -> asyncio.subprocess.Process:
        proc = await start(*argv, **options)
        await proc.wait()
        return proc

    if ended_already:
        monkeypatch.setattr(asyncio, "create_subprocess_exec", start_and_wait)

    async def run() -> None:
        client = AcpClient([sys.executable, "-c", "import sys; sys.exit('no licence')"], tmp_path, _nothing, _nothing, _nothing)
        try:
            await client.start()
            await client.call("initialize", {}, timeout=5)
        except AcpError as exc:
            assert "code 1" in str(exc) and "bus" not in str(exc) and "hold" not in str(exc)
        else:
            raise AssertionError("it cannot have answered")
        finally:
            await client.close()

    asyncio.run(run())
