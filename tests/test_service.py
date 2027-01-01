"""The background Bridge: no window code, and its window is a process of its own (Task 3)."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import aiohttp
import pytest

from bridge import service, system
from bridge.doorbell import ring
from bridge.one_bridge import Place
from bridge.service import Wanted, run

ROOT = Path(__file__).resolve().parent.parent


def test_the_service_imports_no_window_code():
    code = """import json, sys
from bridge import service
bad = sorted(m for m in sys.modules if m == "webview" or m.startswith(("webview.", "PySide6", "PySide2", "PyQt5", "PyQt6", "shiboken")))
print(json.dumps(bad))
"""
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert (done.stdout.strip(), done.returncode) == ("[]", 0), done.stderr


def _quiet(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    run_dir = tmp_path / "run"
    run_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    monkeypatch.setattr(service, "_forget_venv", lambda: None)
    monkeypatch.setattr(service, "_leave_command", lambda _p: None)


def _wait_serving(data: Path, timeout: float = 15.0) -> None:
    until = time.monotonic() + timeout
    while ring(data, {"ask": "start"}, timeout=0.5) != {"said": "open"}:
        assert time.monotonic() < until
        time.sleep(0.05)


def test_until_closed_ends_with_the_window(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    opened = threading.Event()
    hosts: list[object] = []

    class FakeHost:
        def __init__(self, url, wanted, on_gone):
            self.url, self.wanted, self.on_gone = url, wanted, on_gone
            self.closed = False
            self.failed = False
            self.unexplained = None
            hosts.append(self)

        @property
        def is_open(self):
            return not self.closed

        def open(self, display):
            opened.set()

        def needs_you(self):
            pass

        def close(self):
            self.closed = True

    monkeypatch.setattr(service, "WindowHost", FakeHost)
    place = Place(data)
    assert place.take()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(run(Wanted(data, True, True, True, True, None), place)), daemon=True)
    thread.start()
    try:
        assert opened.wait(15)
        _wait_serving(data)
        hosts[0].on_gone()
        thread.join(15)
        assert not thread.is_alive() and result == [0] and hosts[0].closed
    finally:
        if thread.is_alive():
            hosts[0].on_gone()
            thread.join(10)
    taken = Place(data)
    assert taken.take()
    taken.leave()


def test_the_serving_bell_answers_quit_and_ends_the_service(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    place = Place(data)
    assert place.take()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(run(Wanted(data, True, False, False, False, None), place)), daemon=True)
    thread.start()
    try:
        _wait_serving(data)
        assert ring(data, {"ask": "quit", "agreed": 0}, timeout=2.0) == {"said": "quitting"}
        thread.join(15)
        assert not thread.is_alive() and result == [0]
    finally:
        if thread.is_alive():
            ring(data, {"ask": "quit", "agreed": 99}, timeout=2.0)
            thread.join(10)
    taken = Place(data)
    assert taken.take()
    taken.leave()


def test_what_an_earlier_service_left_is_ended_before_the_chats_are_loaded(monkeypatch, tmp_path):
    import bridge.server as server_mod

    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    order: list[str] = []

    class _Manager(server_mod.Manager):
        async def recover_after_restart(self):
            order.append("chats loaded")
            await super().recover_after_restart()

    monkeypatch.setattr(server_mod, "Manager", _Manager)
    monkeypatch.setattr(system, "end_what_was_left", lambda: order.append("ended what was left"))
    place = Place(data)
    assert place.take()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(run(Wanted(data, True, False, False, False, None), place)), daemon=True)
    thread.start()
    try:
        _wait_serving(data)
    finally:
        _quit(data, thread)
    assert order == ["ended what was left", "chats loaded"] and result == [0]


@pytest.mark.skipif(os.name == "nt", reason="Windows has no signal to send: os.kill ends the process there")
def test_a_signal_while_loading_and_a_second_while_closing_still_end_cleanly(monkeypatch, tmp_path):
    import signal

    import bridge.server as server_mod

    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    entered = threading.Event()
    release = threading.Event()
    closing = threading.Event()
    order: list[str] = []

    class _Manager(server_mod.Manager):
        async def recover_after_restart(self):
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            await super().recover_after_restart()

        async def stop_all(self):
            order.append("chats closing")
            closing.set()
            await asyncio.sleep(0.3)
            await super().stop_all()
            order.append("chats stopped")

    class _Place:
        def leave(self):
            order.append("place left")

    monkeypatch.setattr(server_mod, "Manager", _Manager)

    def signals():
        assert entered.wait(5)
        os.kill(os.getpid(), signal.SIGTERM)
        release.set()
        assert closing.wait(5)
        os.kill(os.getpid(), signal.SIGINT)

    sender = threading.Thread(target=signals, daemon=True)
    sender.start()
    try:
        assert run(Wanted(data, True, True, False, False, None), _Place()) == 0
        sender.join(5)
    finally:
        release.set()
    assert order == ["chats closing", "chats stopped", "place left"]


def test_a_window_that_dies_as_it_opens_ends_when_until_closed(monkeypatch, tmp_path):
    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    hosts: list[object] = []

    class _Host:
        def __init__(self, url, wanted, on_gone):
            self.on_gone = on_gone
            self.closed = False
            self.failed = False
            self.unexplained = None
            hosts.append(self)

        @property
        def is_open(self):
            return False

        def open(self, display):
            self.on_gone()

        def needs_you(self):
            pass

        def close(self):
            self.closed = True

    monkeypatch.setattr(service, "WindowHost", _Host)
    place = Place(data)
    assert place.take()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(run(Wanted(data, True, True, True, True, None), place)), daemon=True)
    thread.start()
    try:
        thread.join(10)
        assert not thread.is_alive() and result == [0] and hosts[0].closed
    finally:
        if thread.is_alive():
            ring(data, {"ask": "quit", "agreed": 99}, timeout=2.0)
            thread.join(10)
    taken = Place(data)
    assert taken.take()
    taken.leave()


class _Window:
    """Stands in for WindowHost. `opens` is what `open` does, given the host."""

    opens = staticmethod(lambda _host: None)

    def __init__(self, url, wanted, on_gone):
        self.on_gone = on_gone
        self.failed = False
        self.unexplained = None
        self.calls: list[str] = []
        self.is_open = False

    def open(self, display):
        self.calls.append("open")
        self.opens(self)
        self.calls.append("opened")

    def needs_you(self):
        self.calls.append("needs you")

    def close(self):
        self.calls.append("close")


def _serve(monkeypatch, tmp_path, wanted: dict, opens=lambda _host: None):
    """A Bridge in a thread: the folder, its hosts, its exit code once it has one, and the thread."""
    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    hosts: list[_Window] = []

    def make(url, asked, on_gone):
        host = _Window(url, asked, on_gone)
        host.opens = opens
        hosts.append(host)
        return host

    monkeypatch.setattr(service, "WindowHost", make)
    place = Place(data)
    assert place.take()
    result: list[int] = []
    given = {"data_path": data, "fake": True, "offscreen": True, "window": False, "until_closed": False, "accessibility": None, **wanted}
    thread = threading.Thread(target=lambda: result.append(run(Wanted(**given), place)), daemon=True)
    thread.start()
    return data, hosts, result, thread


def _asked(data: Path, ask: dict) -> dict:
    """What Bridge answers. Asked again like `bridge --quit`: one that is busy for a moment does not answer."""
    until = time.monotonic() + 15
    while (reply := ring(data, ask, timeout=2.0)) is None:
        assert time.monotonic() < until
    return reply


def _quit(data: Path, thread: threading.Thread) -> None:
    if thread.is_alive():
        until = time.monotonic() + 15
        # Asked again like `bridge --quit`: a Bridge that is busy for a moment does not answer.
        while thread.is_alive() and (ring(data, {"ask": "quit", "agreed": 99}, timeout=2.0) or {}).get("said") != "quitting":
            assert time.monotonic() < until
            time.sleep(0.05)
        thread.join(15)
    assert not thread.is_alive()


@pytest.mark.parametrize("until_closed", [True, False])
def test_a_first_window_that_cannot_open_ends_bridge_with_an_error(monkeypatch, tmp_path, until_closed):
    def fails(host):
        host.failed = True
        threading.Timer(0.1, host.on_gone).start()

    data, _hosts, result, thread = _serve(monkeypatch, tmp_path, {"window": True, "until_closed": until_closed}, fails)
    try:
        thread.join(15)
        assert not thread.is_alive() and result == [1]
    finally:
        _quit(data, thread)


def test_a_later_window_that_cannot_open_leaves_bridge_running(monkeypatch, tmp_path):
    def fails(host):
        host.failed = True
        host.on_gone()

    data, _hosts, _result, thread = _serve(monkeypatch, tmp_path, {}, fails)
    try:
        _wait_serving(data)
        assert ring(data, {"ask": "window", "display": {}}, timeout=2.0) == {"said": "coming"}
        time.sleep(0.2)
        assert thread.is_alive()
    finally:
        _quit(data, thread)


def test_the_window_is_not_closed_under_an_ask_that_is_opening_it(monkeypatch, tmp_path):
    entered, release = threading.Event(), threading.Event()

    def slow(_host):
        entered.set()
        release.wait(10)

    data, hosts, _result, thread = _serve(monkeypatch, tmp_path, {}, slow)
    try:
        _wait_serving(data)
        threading.Thread(target=ring, args=(data, {"ask": "window", "display": {}}), daemon=True).start()
        assert entered.wait(15)
        assert _asked(data, {"ask": "quit", "agreed": 0}) == {"said": "quitting"}
        time.sleep(0.5)  # a window closed wrongly would be by then
        assert hosts[0].calls == ["open"]
        release.set()
        thread.join(15)
        assert hosts[0].calls == ["open", "opened", "close"]
    finally:
        release.set()
        _quit(data, thread)


def test_quit_names_the_chats_at_work_and_reads_them_where_they_live(monkeypatch, tmp_path):
    import bridge.server as server_mod

    asked_from: list[str] = []

    class _Manager(server_mod.Manager):
        def summaries(self):
            asked_from.append(threading.current_thread().name)
            return [{"title": "one", "at_work": True}, {"title": "two", "at_work": False}]

    monkeypatch.setattr(server_mod, "Manager", _Manager)
    data, _hosts, result, thread = _serve(monkeypatch, tmp_path, {})
    try:
        _wait_serving(data)
        asked_from.clear()
        assert _asked(data, {"ask": "quit", "agreed": 0}) == {"said": "working", "chats": ["one"]}
        assert set(asked_from) == {thread.name} and thread.is_alive()
        assert _asked(data, {"ask": "quit", "agreed": 1}) == {"said": "quitting"}
        thread.join(15)
        assert result == [0]
    finally:
        _quit(data, thread)


@pytest.mark.parametrize("wanted, offscreen_or_browser", [({"offscreen": False}, False), ({"offscreen": True}, True), ({"offscreen": False, "until_closed": True}, True)])
def test_who_is_marked_and_who_can_restart(monkeypatch, tmp_path, wanted, offscreen_or_browser):
    """The last is --browser: no window, so nothing to mark, nothing to answer and no restart."""
    seen: list = []
    browser = wanted.get("until_closed", False)

    class _Hooks(service.Hooks):
        def __init__(self):
            super().__init__()
            seen.append(self)

    monkeypatch.setattr(service, "Hooks", _Hooks)
    monkeypatch.setattr(system, "open_url", lambda _url: True)
    data, hosts, _result, thread = _serve(monkeypatch, tmp_path, wanted)
    try:
        _wait_serving(data)
        assert (seen[0].needs_you_hook is None) == offscreen_or_browser
        assert (seen[0].restart_hook is None) == browser
        if not offscreen_or_browser:
            seen[0].needs_you_hook(None)
            assert hosts[0].calls == ["needs you"]
        if browser:
            assert hosts == [] and ring(data, {"ask": "window", "display": {}}, timeout=1.0) is None
    finally:
        _quit(data, thread)


def test_chats_and_helpers_are_closed_when_serving_fails(monkeypatch, tmp_path):
    import bridge.server as server_mod

    _quiet(monkeypatch, tmp_path)
    order: list[str] = []

    class _Manager(server_mod.Manager):
        async def stop_all(self):
            order.append("chats")
            await super().stop_all()

    async def close(_self):
        order.append("helpers")

    async def serve(*_a, **_k):
        raise OSError("no port")

    class _Place:
        def leave(self):
            order.append("place")

    monkeypatch.setattr(server_mod, "Manager", _Manager)
    monkeypatch.setattr(server_mod.HelperDesk, "close", close)
    monkeypatch.setattr(service, "serve", serve)
    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(OSError, match="no port"):
        run(Wanted(data, True, True, True, False, None), _Place())
    assert order == ["helpers", "chats", "place"]


@pytest.mark.parametrize("console", [True, False])
def test_the_operator_is_told_of_a_window_that_died_without_a_word(monkeypatch, tmp_path, capfd, console):
    told: list = []
    monkeypatch.setattr(system, "cannot_open", lambda problem, log: told.append((type(problem).__name__, str(problem), log)))
    monkeypatch.setattr(system, "has_console", lambda: console)

    def dies(host):
        host.failed, host.unexplained = True, -6
        threading.Timer(0.1, host.on_gone).start()

    data, _hosts, result, thread = _serve(monkeypatch, tmp_path, {"window": True}, dies)
    try:
        thread.join(15)
        assert result == [1]
        [(kind, said, log)] = told
        assert kind == "WindowDied" and "-6" in said and log == (None if console else data / "logs")
        assert said in capfd.readouterr().err
    finally:
        _quit(data, thread)


# Window processes made up for the real host: what each does after its first line.
_SHOWS_AND_CLOSES = 'print(\'{"bridge": "shown"}\', flush=True)\nprint(\'{"bridge": "closed"}\', flush=True)'
_DIES_AT_ONCE = "raise SystemExit(3)"


def test_a_bridge_whose_window_was_closed_goes_on_when_a_later_one_fails(monkeypatch, tmp_path):
    from bridge import window_host

    codes = [_SHOWS_AND_CLOSES, _DIES_AT_ONCE]
    started: list = []
    real = subprocess.Popen

    def popen(argv, **kwargs):
        if argv[-1:] != ["bridge.window"]:
            return real(argv, **kwargs)
        started.append(real([sys.executable, "-c", "import sys\nsys.stdin.readline()\n" + codes.pop(0)], **kwargs))
        return started[-1]

    told: list = []
    monkeypatch.setattr(window_host.subprocess, "Popen", popen)
    monkeypatch.setattr(system, "cannot_open", lambda *a: told.append(a))
    _quiet(monkeypatch, tmp_path)
    data = tmp_path / "data"
    place = Place(data)
    assert place.take()
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(run(Wanted(data, True, True, True, False, None), place)), daemon=True)
    thread.start()
    try:
        _wait_serving(data)

        def window(number: int) -> None:  # the bell answers before the window's process is started
            until = time.monotonic() + 10
            while len(started) <= number:
                assert time.monotonic() < until
                time.sleep(0.02)
            started[number].wait(10)

        window(0)
        assert ring(data, {"ask": "window", "display": {}}, timeout=5.0) == {"said": "coming"}
        window(1)
        until = time.monotonic() + 5
        while not told:
            assert time.monotonic() < until
            time.sleep(0.02)
        time.sleep(0.2)
        assert thread.is_alive() and result == []
    finally:
        _quit(data, thread)


def _a_page(data: Path, hosts: list, acts):
    """A page connected to the served Bridge: `acts(ws, next_frame)` with what the server sends it."""
    until = time.monotonic() + 5
    while not hosts:
        assert time.monotonic() < until
        time.sleep(0.02)

    async def run_page():
        async with aiohttp.ClientSession() as http, http.ws_connect(hosts[0].url.replace("/?", "/ws?")) as ws:

            async def next_of(kind: str, timeout: float = 5.0) -> dict | None:
                try:
                    async with asyncio.timeout(timeout):
                        async for message in ws:
                            frame = json.loads(message.data)
                            if frame["type"] == kind:
                                return frame
                except TimeoutError:
                    pass
                return None

            async def call(op: str, **more) -> dict:
                await ws.send_json({"id": op, "op": op, **more})
                reply = await next_of("reply")
                assert reply is not None and reply["ok"], reply
                return reply["result"]

            return await acts(ws, next_of, call)

    return asyncio.run(run_page())


class _Addressed(_Window):
    def __init__(self, url, wanted, on_gone):
        super().__init__(url, wanted, on_gone)
        self.url = url


@pytest.fixture
def _served(monkeypatch, tmp_path):
    """A background Bridge in a thread with a made-up window, whose address a test can use."""
    monkeypatch.setattr(sys.modules[__name__], "_Window", _Addressed)
    started: list = []

    def serve(**wanted):
        started.append(_serve(monkeypatch, tmp_path, wanted))
        data = started[-1][0]
        _wait_serving(data)
        assert ring(data, {"ask": "window", "display": {}}, timeout=5.0) == {"said": "coming"}
        return started[-1]

    yield serve
    for data, _hosts, _result, thread in started:
        _quit(data, thread)


@pytest.mark.parametrize("how", ["the bell", "the page"])
def test_every_page_hears_that_bridge_quits(_served, how):
    data, hosts, result, thread = _served()

    async def acts(ws, next_of, call):
        if how == "the bell":
            assert await asyncio.to_thread(ring, data, {"ask": "quit", "agreed": 0}) == {"said": "quitting"}
        else:
            assert await call("quit") == {}
        return await next_of("closing")

    assert _a_page(data, hosts, acts) == {"type": "closing", "why": "quit"}
    thread.join(15)
    assert result == [0]


@pytest.mark.parametrize("window_open", [False, True])
def test_a_restart_tells_the_pages_and_knows_whether_a_window_is_open(_served, monkeypatch, window_open):
    handed: list = []
    renewed: list = []
    monkeypatch.setattr(system, "renew_desktop_variables", lambda: renewed.append(len(handed)))
    monkeypatch.setattr(service.Updates, "hand_over", lambda _self, args, _log: handed.append(args))
    data, hosts, result, thread = _served()
    hosts[0].is_open = window_open

    async def acts(ws, next_of, call):
        assert await call("restart") == {}
        return await next_of("closing")

    assert _a_page(data, hosts, acts) == {"type": "closing", "why": "restart"}
    thread.join(15)
    [args] = handed
    assert renewed[-1] == 0  # once more before the handing over, so that the next window finds the desktop
    # made-up tools keep their flag and their folder, and come back without a window
    assert args[:2] == ["--fake", "--offscreen"] and args[2:] == ["--start", "--data-dir", str(data.resolve())]
    assert result == [0]


def test_the_note_about_chats_that_went_on_is_sent_once(_served, tmp_path):
    data, hosts, _result, _thread = _served()

    async def nothing_alive(ws, next_of, call):
        return await next_of("went_on", 0.5)

    hosts[0].on_gone()  # a window closed over no chat at all
    assert _a_page(data, hosts, nothing_alive) is None

    async def a_chat(ws, next_of, call):
        sid = (await call("create", folder=str(tmp_path), harness="fake", options={}))["session_id"]
        return sid

    _a_page(data, hosts, a_chat)
    assert _a_page(data, hosts, nothing_alive) is None  # no window has been closed since

    hosts[0].on_gone()
    time.sleep(0.2)

    async def hears(ws, next_of, call):
        frame = await next_of("went_on")
        await call("keep_page", key="bridge.wentOnTold", text="1")
        return frame

    assert _a_page(data, hosts, hears) == {"type": "went_on"}
    hosts[0].on_gone()
    time.sleep(0.2)
    assert _a_page(data, hosts, nothing_alive) is None


def test_a_window_that_never_showed_is_not_one_that_was_closed(_served, tmp_path):
    data, hosts, _result, _thread = _served()

    async def acts(ws, next_of, call):
        await call("create", folder=str(tmp_path), harness="fake", options={})
        hosts[0].failed = True
        hosts[0].on_gone()
        hosts[0].failed = False
        await asyncio.sleep(0.2)

    _a_page(data, hosts, acts)

    async def hears(ws, next_of, call):
        return await next_of("went_on", 0.5)

    assert _a_page(data, hosts, hears) is None
