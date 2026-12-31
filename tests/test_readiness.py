"""Whether a tool can be used now, from the free checks of `bridge --check` (Task 6). No test runs a real tool."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from aiohttp import test_utils

from bridge import check, system
from bridge.adapter import AdapterError, Capabilities
from bridge.adapters.fake import FakeAdapter
from bridge.ledger import Ledger
from bridge.readiness import APART_S, Readiness, ask_program  # the real one: conftest puts a stand-in in its place for each test
from bridge.server import READINESS, Hooks, build_app, make_manager
from bridge.session import Refused
from bridge.vibe_limits import VibeLimitsError

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"
UNKNOWN = ("unknown", "Sign-in not known")


class Plain:
    """An adapter that says nothing about itself, as the real ones do. It does not open."""

    def capabilities(self) -> Capabilities:
        return Capabilities(images=False, deny_note=False, app_rules=False)

    async def open(self, *_args, **_how):
        raise AdapterError("it did not start")


class Computer:
    def __init__(self) -> None:
        self.answers = {"claude auth status": (0, json.dumps({"loggedIn": True})), "codex login status": (0, "Logged in\n")}
        self.asked: list[str] = []
        self.vibe: Exception | None = None
        self.gone: set[str] = set()

    def which(self, name: str) -> str | None:
        return None if name in self.gone else f"/bin/{name}"

    async def ask(self, argv: list[str]) -> tuple[int, str]:
        asked = " ".join([argv[0].removeprefix("/bin/"), *argv[1:]])
        self.asked.append(asked)
        await asyncio.sleep(0.01)
        return self.answers.get(asked, (-1, ""))

    async def ask_vibe(self, _program: str) -> None:
        self.asked.append("vibe account")
        if self.vibe is not None:
            raise self.vibe

    def readiness(self, adapters: dict, told: list[str] | None = None) -> Readiness:
        return Readiness(lambda: adapters, None if told is None else told.append, ask=self.ask, ask_vibe=self.ask_vibe, which=self.which)


def test_nothing_is_known_until_it_was_looked_at() -> None:
    computer, told = Computer(), []
    ready = computer.readiness({"claude": Plain()}, told)
    assert ready.of("claude") == UNKNOWN and computer.asked == []
    asyncio.run(ready.look("claude"))
    assert ready.of("claude") == ("ready", None) and told == ["claude"]
    asyncio.run(ready.look("claude"))
    assert told == ["claude"]  # no change, nothing to tell


def test_who_is_not_signed_in_is_told_what_to_do() -> None:
    computer = Computer()
    computer.answers["codex login status"] = (1, "Not logged in\n")
    computer.vibe = VibeLimitsError("could not ask vibe: Missing MISTRAL_API_KEY")
    ready = computer.readiness({"codex": Plain(), "vibe": Plain()})
    for harness in ("codex", "vibe"):
        asyncio.run(ready.look(harness))
    assert ready.of("codex") == ("signed_out", "Not signed in. Run `codex login` at the computer.")
    assert ready.of("vibe") == ("signed_out", "Not signed in. Run `vibe --setup` at the computer.")


@pytest.mark.parametrize("answer", [(-1, ""), (0, "\x00rubbish {"), (3, "")])
def test_what_cannot_be_told_is_unknown_and_not_ready(answer: tuple[int, str]) -> None:
    computer = Computer()
    # Codex says by its exit code alone that somebody is signed in.
    computer.answers = {"claude auth status": answer, "codex login status": answer if answer[0] else (-1, ""), "opencode auth list": answer}
    computer.vibe = VibeLimitsError("could not ask vibe: it took too long")
    adapters = {h: Plain() for h in ("claude", "codex", "opencode", "vibe", "agy", "acme")}
    ready = computer.readiness(adapters)
    for harness in adapters:
        asyncio.run(ready.look(harness))
        assert ready.of(harness) == UNKNOWN, harness
    assert "agy login --status" in computer.asked


@pytest.mark.parametrize("answer, state", [
    ((0, "signed in"), "ready"),
    ((1, "Error: not signed in"), "signed_out"),
    ((1, "unknown flag"), "unknown"),
])
def test_agy_login_status(answer, state):
    computer = Computer()
    computer.answers["agy login --status"] = answer
    ready = computer.readiness({"agy": Plain()})
    asyncio.run(ready.look("agy"))
    assert ready.of("agy")[0] == state


def test_a_check_that_fails_leaves_unknown() -> None:
    computer = Computer()
    computer.vibe = None

    async def broken(_argv: list[str]) -> tuple[int, str]:
        raise OSError("no scope")

    ready = Readiness(lambda: {"claude": Plain()}, ask=broken, which=computer.which)
    asyncio.run(ready.look("claude"))
    assert ready.of("claude") == UNKNOWN


def test_what_is_not_installed_is_missing() -> None:
    computer = Computer()
    ready = computer.readiness({"codex": Plain()})
    assert ready.of("claude") == ("missing", "Claude Code is not installed.")
    assert ready.of("acme") == ("missing", "acme is not installed.")
    computer.gone = {"codex"}
    asyncio.run(ready.look("codex"))
    assert ready.of("codex") == ("missing", "Codex is not installed.")


def test_an_adapter_that_says_so_itself_wins() -> None:
    class Busy(Plain):
        def ready(self):
            return "busy", "Somebody else holds the GPU"

    computer = Computer()
    ready = computer.readiness({"claude": Busy(), "fake": FakeAdapter()})
    asyncio.run(ready.look("claude"))
    assert ready.of("claude") == ("busy", "Somebody else holds the GPU") and computer.asked == []
    assert ready.of("fake") == ("ready", None)


def test_one_look_at_a_time_for_each_tool() -> None:
    running: list[int] = []
    most = 0

    async def ask(_argv: list[str]) -> tuple[int, str]:
        nonlocal most
        running.append(1)
        most = max(most, len(running))
        await asyncio.sleep(0.02)
        running.pop()
        return 0, ""

    async def run() -> None:
        ready = Readiness(lambda: {"codex": Plain()}, ask=ask, which=Computer().which)
        await asyncio.gather(ready.look("codex"), ready.look("codex"), ready.look("codex"))

    asyncio.run(run())
    assert most == 1


def _app(tmp_path: Path, adapters: dict, computer: Computer):
    data, gui = tmp_path / "app", tmp_path / "gui"
    gui.mkdir(parents=True)
    (gui / "index.html").write_text("<html></html>", encoding="utf-8")
    hooks, ledger = Hooks(), Ledger(data / "ledger.sqlite", PRICES)
    manager = make_manager(data, adapters, ledger, hooks)
    ready = computer.readiness(adapters)
    return build_app(manager, ledger, hooks, "secret-token", gui, data, readiness=ready), manager


async def _until(said) -> None:
    async with asyncio.timeout(3):
        while not said():
            await asyncio.sleep(0.01)


def test_bridge_looks_once_after_its_start_and_tells_the_page(tmp_path: Path) -> None:
    computer = Computer()
    computer.answers["codex login status"] = (1, "Not logged in\n")

    async def run() -> None:
        app, manager = _app(tmp_path, {"codex": Plain()}, computer)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            await _until(lambda: app[READINESS].of("codex")[0] == "signed_out")  # also without a window
            assert computer.asked == ["codex login status"]
            async with client.ws_connect("/ws?token=secret-token") as ws:
                computer.answers["codex login status"] = (0, "Logged in\n")
                await app[READINESS].look("codex")
                while (msg := await ws.receive_json(timeout=3)).get("type") != "harness_ready":
                    pass
                assert msg == {"type": "harness_ready", "harness": "codex", "ready": {"state": "ready", "says": None}}
        await manager.stop_all()

    asyncio.run(run())


class Opens(FakeAdapter):
    """One that opens its chats and, as the real ones, says nothing about itself."""

    ready = None


def test_a_failed_start_makes_bridge_look_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("bridge.readiness.APART_S", 0.0)
    computer = Computer()
    folder = tmp_path / "repo"
    folder.mkdir()

    async def run() -> None:
        app, manager = _app(tmp_path, {"codex": Plain()}, computer)
        async with test_utils.TestClient(test_utils.TestServer(app)):
            await _until(lambda: app[READINESS].of("codex") == ("ready", None))
            computer.answers["codex login status"] = (1, "Not logged in\n")
            with pytest.raises(Refused, match="it did not start"):
                await manager.create(folder, "codex", {})
            await _until(lambda: app[READINESS].of("codex")[0] == "signed_out")
            computer.answers["codex login status"] = (0, "Logged in\n")
            [chat] = manager.sessions()
            with pytest.raises(Refused, match="it did not start"):
                await manager.resume(chat.session_id)
            await _until(lambda: app[READINESS].of("codex") == ("ready", None))
        await manager.stop_all()

    asyncio.run(run())


def test_a_chat_that_starts_while_its_tool_is_not_ready_makes_bridge_look_again(tmp_path: Path) -> None:
    """The operator has signed in at the computer: nothing else would tell."""
    computer = Computer()
    computer.answers["codex login status"] = (1, "Not logged in\n")
    folder = tmp_path / "repo"
    folder.mkdir()

    async def run() -> None:
        app, manager = _app(tmp_path, {"codex": Opens(name="codex")}, computer)
        async with test_utils.TestClient(test_utils.TestServer(app)):
            await _until(lambda: app[READINESS].of("codex")[0] == "signed_out")
            computer.answers["codex login status"] = (0, "Logged in\n")
            chat = await manager.create(folder, "codex", {})
            await _until(lambda: app[READINESS].of("codex") == ("ready", None))
            assert len(computer.asked) == 2

            await chat.stop()  # by the operator: no reason to look
            await manager.resume(chat.session_id)  # and it is ready: none either
            await asyncio.sleep(0.05)
            assert len(computer.asked) == 2

            await chat.stop()
            computer.answers["codex login status"] = (0, "Logged in\n")
            app[READINESS]._known["codex"] = UNKNOWN
            await manager.resume(chat.session_id)  # continued while it is not known to be ready
            await _until(lambda: len(computer.asked) == 3)
        await manager.stop_all()

    asyncio.run(run())


def test_a_chat_that_fails_later_makes_bridge_look_again(tmp_path: Path) -> None:
    """A sign-in that has run out often lets a chat start, and fails its first turn."""
    computer = Computer()
    folder = tmp_path / "repo"
    folder.mkdir()

    async def run() -> None:
        app, manager = _app(tmp_path, {"codex": Opens(name="codex")}, computer)
        async with test_utils.TestClient(test_utils.TestServer(app)):
            await _until(lambda: app[READINESS].of("codex") == ("ready", None))
            chat = await manager.create(folder, "codex", {})
            computer.answers["codex login status"] = (1, "Not logged in\n")
            await chat.send(chat.incarnation, [{"type": "text", "text": "crash"}])
            await _until(lambda: chat.state == "failed")
            await _until(lambda: app[READINESS].of("codex")[0] == "signed_out")
        await manager.stop_all()

    asyncio.run(run())


def test_looks_asked_for_while_one_runs_are_that_one() -> None:
    computer = Computer()
    ready = computer.readiness({"codex": Plain()})

    async def run() -> None:
        await asyncio.gather(ready.look("codex"), ready.look("codex"), ready.look_after_failure("codex"))

    asyncio.run(run())
    assert computer.asked == ["codex login status"] and ready.of("codex") == ("ready", None)


def test_failures_in_a_row_are_one_look_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    assert APART_S == 60.0
    monkeypatch.setattr("bridge.readiness.APART_S", 0.5)
    computer = Computer()
    ready = computer.readiness({"codex": Plain()})

    async def run() -> None:
        loop = asyncio.get_running_loop()
        began = loop.time()
        await asyncio.gather(*(ready.look_after_failure("codex") for _ in range(5)))
        assert len(computer.asked) == 1
        computer.answers["codex login status"] = (1, "Not logged in\n")
        await asyncio.gather(*(ready.look_after_failure("codex") for _ in range(5)))
        # The later ones are not lost: one look, when the time has passed.
        assert len(computer.asked) == 2 and loop.time() - began >= 0.45
        assert ready.of("codex")[0] == "signed_out"

    asyncio.run(run())


class _Job:
    """A stand-in for what holds a tool's process."""

    closed = False

    def wrap(self, argv: list[str]) -> list[str]:
        return argv

    def adopt(self, _pid: int) -> None:
        pass

    def holds(self) -> bool:
        return True

    def close(self) -> None:
        self.closed = True


def test_closing_bridge_in_the_middle_of_a_check_closes_its_job(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    job = _Job()
    monkeypatch.setattr(system, "harness_job", lambda: job)
    monkeypatch.setattr(system, "START_FLAGS", 0, raising=False)  # nothing here would wake a process that starts asleep
    started: list[int] = []

    async def slow(_argv: list[str]) -> tuple[int, str]:
        started.append(1)
        return await ask_program([sys.executable, "-c", "import time; time.sleep(60)"])

    async def run() -> None:
        data, gui = tmp_path / "app", tmp_path / "gui"
        gui.mkdir(parents=True)
        (gui / "index.html").write_text("<html></html>", encoding="utf-8")
        hooks, ledger = Hooks(), Ledger(data / "ledger.sqlite", PRICES)
        adapters = {"codex": Plain()}
        manager = make_manager(data, adapters, ledger, hooks)
        ready = Readiness(lambda: adapters, ask=slow, which=Computer().which)
        app = build_app(manager, ledger, hooks, "secret-token", gui, data, readiness=ready)
        async with asyncio.timeout(10):
            async with test_utils.TestClient(test_utils.TestServer(app)):
                await _until(lambda: started)
                await asyncio.sleep(0.3)
                assert not job.closed
            assert job.closed
        await manager.stop_all()

    asyncio.run(run())


def test_the_check_ends_what_it_started_when_it_is_given_up() -> None:
    """Bridge may close while a check still waits for its program."""

    async def run() -> None:
        task = asyncio.create_task(check.ask_program([sys.executable, "-c", "import time; time.sleep(60)"]))
        await asyncio.sleep(0.3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            async with asyncio.timeout(5):
                await task

    asyncio.run(run())
