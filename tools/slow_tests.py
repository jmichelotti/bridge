"""A pytest plugin that makes the test process behave like a busy machine (ON-066).

Load it by name::

    uv run pytest -q -p tools.slow_tests --slow-seed 1 tests/test_something.py

Without ``--slow-seed`` it changes nothing.
"""

from __future__ import annotations

import asyncio.events
import functools
import hashlib
import random
import shlex
import subprocess
import threading
import time
from typing import Any

import pytest

_real_sleep = time.sleep

SHORT_MIN = 0.001
SHORT_MAX = 0.020
LONG_MIN = 0.300
LONG_MAX = 0.800
SHORT_PROBABILITY = 0.25
LONG_PROBABILITY = 0.06
TOTAL_STALL_LIMIT = 3.0


class StallState:
    """Random stall choices for one test."""

    def __init__(self, seed: int, nodeid: str) -> None:
        self.seed = seed
        self.nodeid = nodeid
        digest = hashlib.sha256(f"{seed}\x00{nodeid}".encode("utf-8")).digest()
        self.rng = random.Random(int.from_bytes(digest[:16], "big"))
        self.total = 0.0

    def next_delay(self) -> float:
        if self.total >= TOTAL_STALL_LIMIT:
            return 0.0
        roll = self.rng.random()
        if roll < LONG_PROBABILITY:
            wanted = self.rng.uniform(LONG_MIN, LONG_MAX)
        elif roll < LONG_PROBABILITY + SHORT_PROBABILITY:
            wanted = self.rng.uniform(SHORT_MIN, SHORT_MAX)
        else:
            return 0.0
        remaining = TOTAL_STALL_LIMIT - self.total
        delay = min(wanted, remaining)
        if delay < SHORT_MIN:
            return 0.0
        self.total += delay
        return delay

    def stall(self) -> float:
        delay = self.next_delay()
        if delay > 0:
            _real_sleep(delay)
        return delay


_state: StallState | None = None
_installed = False
_originals: dict[str, Any] = {}


def current_state() -> StallState | None:
    return _state


def set_state(state: StallState | None) -> None:
    global _state
    _state = state


def _stall() -> None:
    state = _state
    if state is not None:
        state.stall()


def install() -> None:
    """Wrap the event loop, threads and child process starts."""
    global _installed
    if _installed:
        return
    originals = {
        "handle_run": asyncio.events.Handle._run,
        "thread_run": threading.Thread.run,
        "popen_init": subprocess.Popen.__init__,
    }
    _originals.update(originals)

    @functools.wraps(originals["handle_run"])
    def handle_run(handle: Any) -> Any:
        _stall()
        return originals["handle_run"](handle)

    @functools.wraps(originals["thread_run"])
    def thread_run(thread: Any) -> Any:
        _stall()
        return originals["thread_run"](thread)

    @functools.wraps(originals["popen_init"])
    def popen_init(popen: Any, *args: Any, **kwargs: Any) -> Any:
        _stall()
        return originals["popen_init"](popen, *args, **kwargs)

    asyncio.events.Handle._run = handle_run
    threading.Thread.run = thread_run
    subprocess.Popen.__init__ = popen_init
    _installed = True


def uninstall() -> None:
    """Put the original methods back."""
    global _installed
    if not _installed:
        return
    asyncio.events.Handle._run = _originals["handle_run"]
    threading.Thread.run = _originals["thread_run"]
    subprocess.Popen.__init__ = _originals["popen_init"]
    _originals.clear()
    _installed = False


def repeat_command(seed: int, nodeid: str) -> str:
    return f"uv run pytest -q -p tools.slow_tests --slow-seed {seed} {shlex.quote(nodeid)}"


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("slow_tests")
    group.addoption(
        "--slow-seed",
        action="store",
        type=int,
        default=None,
        help="Stall event loop callbacks, threads and child process starts (ON-066).",
    )


def pytest_configure(config: pytest.Config) -> None:
    if config.getoption("slow_seed") is not None:
        install()


def pytest_unconfigure(config: pytest.Config) -> None:
    if config.getoption("slow_seed", None) is not None:
        uninstall()
        set_state(None)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item: pytest.Item, nextitem: pytest.Item | None):
    seed = item.config.getoption("slow_seed", None)
    if seed is None:
        yield
        return
    set_state(StallState(seed, item.nodeid))
    try:
        yield
    finally:
        set_state(None)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]):
    outcome = yield
    report = outcome.get_result()
    if not report.failed:
        return
    seed = item.config.getoption("slow_seed", None)
    if seed is None:
        return
    report.sections.append(
        (
            "slow_tests",
            f"seed={seed}\nrepeat: {repeat_command(seed, item.nodeid)}",
        )
    )
