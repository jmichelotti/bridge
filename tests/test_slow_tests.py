"""Tests for the slow-machine pytest plugin (ON-066)."""

from __future__ import annotations

import asyncio
import subprocess
import threading
import time

import pytest

from tools import slow_tests


def test_same_seed_and_node_give_the_same_stalls():
    first = [slow_tests.StallState(7, "tests/test_x.py::test_one").next_delay() for _ in range(1)]
    state_a = slow_tests.StallState(7, "tests/test_x.py::test_one")
    state_b = slow_tests.StallState(7, "tests/test_x.py::test_one")
    delays_a = [state_a.next_delay() for _ in range(40)]
    delays_b = [state_b.next_delay() for _ in range(40)]
    assert delays_a == delays_b
    assert first == delays_a[:1]
    other = slow_tests.StallState(7, "tests/test_x.py::test_two")
    assert [other.next_delay() for _ in range(40)] != delays_a


def test_total_stall_stays_within_the_limit():
    state = slow_tests.StallState(1, "tests/test_x.py::test_many")
    delays = [state.next_delay() for _ in range(5000)]
    assert sum(delays) <= slow_tests.TOTAL_STALL_LIMIT + 1e-9
    assert state.total <= slow_tests.TOTAL_STALL_LIMIT + 1e-9


def test_a_loop_callback_is_really_held_up(monkeypatch):
    monkeypatch.setattr(slow_tests, "LONG_PROBABILITY", 0.0)
    monkeypatch.setattr(slow_tests, "SHORT_PROBABILITY", 1.0)
    monkeypatch.setattr(slow_tests, "SHORT_MIN", 0.05)
    monkeypatch.setattr(slow_tests, "SHORT_MAX", 0.05)
    state = slow_tests.StallState(1, "tests/test_x.py::test_loop")
    was_installed = slow_tests._installed
    before_state = slow_tests.current_state()
    if not was_installed:
        slow_tests.install()
    slow_tests.set_state(state)
    try:
        ran = []

        async def run():
            future = asyncio.get_running_loop().create_future()

            def callback():
                ran.append(time.monotonic())
                future.set_result(None)

            started = time.monotonic()
            asyncio.get_running_loop().call_soon(callback)
            await future
            return started, ran[0]

        started, when = asyncio.run(run())
        assert when - started >= 0.04
    finally:
        slow_tests.set_state(before_state)
        if not was_installed:
            slow_tests.uninstall()
    assert slow_tests._installed is was_installed
    assert slow_tests.current_state() is before_state


def test_everything_is_put_back_afterwards():
    was_installed = slow_tests._installed
    before_state = slow_tests.current_state()
    if was_installed:
        slow_tests.uninstall()
    handle_run = asyncio.events.Handle._run
    thread_run = threading.Thread.run
    popen_init = subprocess.Popen.__init__
    try:
        slow_tests.install()
        try:
            assert asyncio.events.Handle._run is not handle_run
            assert threading.Thread.run is not thread_run
            assert subprocess.Popen.__init__ is not popen_init
        finally:
            slow_tests.uninstall()
        assert asyncio.events.Handle._run is handle_run
        assert threading.Thread.run is thread_run
        assert subprocess.Popen.__init__ is popen_init
    finally:
        if was_installed:
            slow_tests.install()
        slow_tests.set_state(before_state)
    assert slow_tests._installed is was_installed
    assert slow_tests.current_state() is before_state


def test_repeat_command_names_seed_and_test():
    command = slow_tests.repeat_command(3, "tests/test_x.py::test_one[cat sh*/x]")
    assert "-p tools.slow_tests" in command
    assert "--slow-seed 3" in command
    assert "tests/test_x.py::test_one[cat sh*/x]" in command
