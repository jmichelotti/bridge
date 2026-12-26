"""A session's processes stay together, so none can be left behind (ON-037): in a job object on Windows, in a scope on Linux."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from bridge.system import ProcessJob
from tests.processes import alive, start_held

pytestmark = pytest.mark.scope

# Starts a process that starts another one and writes its pid down, then does what it is told on stdin:
# "drop" ends the middle process only, the way Vibe ends an interrupted command.
# The leaf starts one of its own, which writes "<leaf>.whole" when it runs. Until then processes are still being added:
# on Windows a venv's python.exe starts the real one.
_ROOT = r'''
import subprocess, sys
from pathlib import Path
out = Path(sys.argv[1])
LAST = "import sys, time; from pathlib import Path; Path(sys.argv[1]).touch(); time.sleep(60)"
LEAF = "import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', sys.argv[2], sys.argv[1]]); time.sleep(60)"
MIDDLE = "import subprocess, sys, time; from pathlib import Path; leaf = sys.argv[1]; p = subprocess.Popen([sys.executable, '-c', sys.argv[2], leaf + '.whole', sys.argv[3]], stdin=subprocess.DEVNULL); Path(leaf).write_text(str(p.pid)); time.sleep(60)"
n = 0
middles = []
def start():
    global n
    n += 1
    middles.append(subprocess.Popen([sys.executable, "-c", MIDDLE, str(out / f"leaf{n}"), LEAF, LAST], stdin=subprocess.DEVNULL))
    print("started", flush=True)
start()
for line in sys.stdin:
    if line.strip() == "drop":
        middles[-1].kill(); middles[-1].wait(); print("dropped", flush=True)
    elif line.strip() == "start":
        start()
'''


async def _until(test: Callable[[], bool], timeout: float = 8.0) -> None:
    end = time.monotonic() + timeout
    while not test():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.05)


def _pid(path: Path) -> int:
    return int(path.read_text()) if path.exists() and path.read_text() else 0


def _whole(leaf: Path) -> bool:
    return leaf.with_name(f"{leaf.name}.whole").exists()


def _run(tmp_path: Path, body: Callable[[ProcessJob, asyncio.subprocess.Process], Awaitable[None]]) -> None:
    async def main() -> None:
        job = ProcessJob()
        proc = await start_held(
            job, [sys.executable, "-c", _ROOT, str(tmp_path)], stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
        )
        try:
            await asyncio.wait_for(body(job, proc), 30)
        finally:
            job.close()
            await proc.wait()

    asyncio.run(main())


async def _say(proc: asyncio.subprocess.Process, word: str) -> None:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(f"{word}\n".encode())
    await proc.stdin.drain()
    answer = {"drop": b"dropped", "start": b"started"}[word]
    while (line := (await proc.stdout.readline()).strip()) != answer:
        assert line, "it has ended"


def test_closing_the_job_ends_everything_even_a_grandchild_without_a_parent(tmp_path: Path) -> None:
    leaf = tmp_path / "leaf1"

    async def body(job: ProcessJob, proc: asyncio.subprocess.Process) -> None:
        await _until(lambda: _pid(leaf) > 0)
        await _say(proc, "drop")  # its parent is gone now
        assert alive(_pid(leaf))
        assert {proc.pid, _pid(leaf)} <= set(job.pids())
        job.close()
        await _until(lambda: not alive(_pid(leaf)))
        await asyncio.wait_for(proc.wait(), 5)

    _run(tmp_path, body)


def test_strays_are_only_those_no_longer_under_the_main_process(tmp_path: Path) -> None:
    first, second = tmp_path / "leaf1", tmp_path / "leaf2"

    async def body(job: ProcessJob, proc: asyncio.subprocess.Process) -> None:
        await _until(lambda: _whole(first))
        assert job.strays(proc.pid) == set()
        await _say(proc, "drop")
        before = job.strays(proc.pid)
        assert _pid(first) in before

        await _say(proc, "start")
        await _until(lambda: _pid(second) > 0)
        assert _pid(second) not in job.strays(proc.pid)
        await _say(proc, "drop")
        job.end(job.strays(proc.pid) - before)
        await _until(lambda: not alive(_pid(second)))
        assert alive(_pid(first))  # detached earlier, so left alone
        assert proc.returncode is None

    _run(tmp_path, body)


def test_strays_can_be_limited_to_those_created_in_a_period(tmp_path: Path) -> None:
    first, second = tmp_path / "leaf1", tmp_path / "leaf2"

    async def body(job: ProcessJob, proc: asyncio.subprocess.Process) -> None:
        await _until(lambda: _pid(first) > 0)
        await _say(proc, "drop")
        await asyncio.sleep(0.1)
        now = time.time()
        await _say(proc, "start")
        await _until(lambda: _pid(second) > 0)
        await _say(proc, "drop")
        assert _pid(first) in job.strays(proc.pid)
        recent = job.strays(proc.pid, since=now)
        assert _pid(second) in recent and _pid(first) not in recent
        assert not job.strays(proc.pid, since=now, until=now)

    _run(tmp_path, body)


def test_a_strays_own_children_are_strays_too(tmp_path: Path) -> None:
    """Killing a shell leaves a wrapper, and the worker under it: both have to go."""

    async def body(job: ProcessJob, proc: asyncio.subprocess.Process) -> None:
        await _until(lambda: _whole(tmp_path / "leaf1"))
        await _say(proc, "drop")
        strays = job.strays(proc.pid)
        assert _pid(tmp_path / "leaf1") in strays and len(strays) >= 2  # the leaf, and what that has started
        job.end(strays)
        await _until(lambda: not job.strays(proc.pid))
        assert proc.returncode is None

    _run(tmp_path, body)


def test_end_never_touches_a_process_outside_the_job(tmp_path: Path) -> None:
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:

        async def body(job: ProcessJob, proc: asyncio.subprocess.Process) -> None:
            job.end({other.pid})
            await asyncio.sleep(0.2)
            assert other.poll() is None

        _run(tmp_path, body)
    finally:
        other.kill()


def test_a_closed_job_is_harmless(tmp_path: Path) -> None:
    job = ProcessJob()
    job.close()
    job.close()
    assert job.pids() == [] and job.strays(1) == set()
    job.end({4})
    with pytest.raises(OSError):
        job.adopt(os.getpid())


def test_adopting_a_process_that_is_gone_says_so(tmp_path: Path) -> None:
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    job = ProcessJob()
    try:
        with pytest.raises(OSError):
            job.adopt(gone.pid if not alive(gone.pid) else 0)
    finally:
        job.close()
