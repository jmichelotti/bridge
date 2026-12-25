"""Reports that wait for a chat, and when they go out (ON-039). Real sessions, with the fake adapter as the harness."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

from bridge import mailbox as mailbox_mod
from bridge.adapter import AdapterError
from bridge.adapters.fake import FakeAdapter
from bridge.events import Event
from bridge.helpers import Target, newest_rule
from bridge.mailbox import Mailbox
from bridge.manager import Manager
from bridge.session import Preface, Session

HELD = "Bridge holds this report: the chat has worked through 50 in a row without a message from you. Write one to go on."


END = '\n[Bridge] End of report "{}". From here on the operator writes:\n'


def _tb(text: str) -> list[dict[str, Any]]:
    return [{"type": "text", "text": text}]


async def _wait_for(pred: Callable[[], Any], timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not pred():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.005)


async def _hold(fake: Any, turn_id: str) -> list[Event]:
    fake.release = asyncio.Event()
    waits = [asyncio.create_task(e.wait()) for e in (fake.release, fake._interrupted)]
    await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
    for w in waits:
        w.cancel()
    return [Event("turn_done", {"ended": "interrupted" if fake._interrupted.is_set() else getattr(fake, "ends", "normal")})]


class Post:
    """A chat, its mailbox, and what the harness was sent."""

    def __init__(self, tmp_path: Path) -> None:
        self.data = tmp_path / "app"
        self.repo = tmp_path / "repo"
        self.repo.mkdir(exist_ok=True)
        self.manager = Manager(
            self.data, {"fake": FakeAdapter(script={"hold": [_hold]})}, self.data / "rules.json",
            on_turn=lambda _s, _u: None, on_change=lambda: None, on_needs_you=lambda _s: None,
        )
        self.box = Mailbox(self.manager, self.data)
        self.manager.on_session_idle = self.box.on_idle
        self.manager.on_session_ended = self.box.on_ended
        self.manager.on_record = self.box.on_record
        self.manager.preface = self.preface
        self.chat: Session = None  # type: ignore[assignment]
        self.sent: list[list[str]] = []

    def preface(self, session: Session, origin: str) -> Preface:  # as `HelperDesk.preface` does it
        if origin == "command":
            self.box.release(session)
        return self.box.take(session) if origin == "operator" else Preface()

    async def open(self) -> None:
        self.chat = await self.manager.create(self.repo, "fake", {})
        self.spy()

    def spy(self) -> None:
        fake = self.chat._adapter_session
        send = fake.send

        async def spying(blocks: list[dict[str, Any]], turn_id: str) -> None:
            self.sent.append([b["text"] for b in blocks])
            await send(blocks, turn_id)

        fake.send = spying

    @property
    def fake(self) -> Any:
        return self.chat._adapter_session

    async def write(self, text: str) -> None:
        await self.chat.send(self.chat.incarnation, _tb(text))

    async def hold(self) -> None:
        """A turn that runs until `release`."""
        await self.write("hold")
        await _wait_for(lambda: hasattr(self.fake, "release") and not self.fake.release.is_set())

    async def idle(self, turns: int | None = None) -> None:
        await _wait_for(lambda: self.chat.state == "idle" and (turns is None or len(self.sent) == turns))
        await self.nothing_more()

    async def nothing_more(self) -> None:
        for _ in range(10):
            await asyncio.sleep(0)

    def messages(self) -> list[dict[str, Any]]:
        return [r["data"] for r in self.chat.log.read() if r["kind"] == "user_message"]

    def file(self) -> Path:
        return self.data / "sessions" / self.chat.session_id / "reports.json"


def _run(tmp_path: Path, body: Callable[[Post], Awaitable[None]]) -> None:
    async def main() -> None:
        post = Post(tmp_path)
        await post.open()
        await asyncio.wait_for(body(post), 20)
        await post.manager.stop_all()

    asyncio.run(main())


def test_goes_out_when_idle(tmp_path: Path) -> None:
    async def body(post: Post) -> None:
        number = post.chat.session_id
        post.box.put(number, "n1", "First")
        await post.idle(1)
        assert post.messages() == [{"blocks": _tb("First"), "origin": "report", "reports": ["n1"]}]
        assert post.chat.held_reports == [] and not post.file().exists()

        await post.hold()
        post.box.put(number, "n2", "Second")
        post.box.put(number, "n3", "Use GLM 5.3 for this")
        await post.nothing_more()
        assert len(post.sent) == 2 and json.loads(post.file().read_text(encoding="utf-8")) == [["n2", "Second"], ["n3", "Use GLM 5.3 for this"]]
        post.fake.release.set()
        await post.idle(3)
        assert post.sent[-1] == ["Second", "Use GLM 5.3 for this"]
        assert post.messages()[-1]["reports"] == ["n2", "n3"]
        # It is no word of the operator's.
        glm = Target("vibe", "Vibe", "glm-5-3", "GLM 5.3", None)
        assert newest_rule(post.chat.log.read(), glm, "folder") == (None, "", "")

    _run(tmp_path, body)


def test_the_operator_comes_first(tmp_path: Path) -> None:
    async def body(post: Post) -> None:
        number = post.chat.session_id
        await post.hold()
        await post.write("mine")  # it is queued
        post.box.put(number, "n1", "The report")
        post.fake.release.set()
        await post.idle(2)
        assert post.sent[-1] == ["The report", END.format("n1"), "mine"]
        assert post.messages()[-1] == {"blocks": _tb("mine"), "origin": "operator", "preface": ["The report"], "reports": ["n1"]}

        post.box.put(number, "n2", "Another")  # and theirs in the same moment
        await post.write("me too")
        await post.idle()
        assert sorted(text for texts in post.sent[2:] for text in texts if text != END.format("n2")) == ["Another", "me too"]
        assert not post.file().exists()

    _run(tmp_path, body)


@pytest.mark.parametrize("how", ["interrupted", "stopped", "failed", "clear", "asked"])
def test_held(tmp_path: Path, how: str) -> None:
    async def body(post: Post) -> None:
        number = post.chat.session_id
        if how == "clear":
            await post.write("/clear")
        else:
            await post.hold()
        if how == "interrupted":
            await post.chat.interrupt(post.chat.incarnation)
        elif how == "stopped":
            await post.chat.stop()
        elif how in ("failed", "asked"):
            post.fake.ends = {"failed": "failed"}.get(how, "normal")
            post.fake.release.set()
        await _wait_for(lambda: post.chat.state in ("idle", "stopped", "failed"))
        turns = len(post.sent)
        post.manager.mark_seen(number)
        post.box.put(number, "n1", "The report", held=how == "asked")
        await post.nothing_more()
        assert len(post.sent) == turns and post.chat.held_reports == ["n1"]
        assert post.chat.unseen_done  # so that the operator looks
        if how in ("stopped", "failed"):
            await post.manager.resume(number)
            post.spy()
            await post.nothing_more()
            assert len(post.sent) == turns and post.chat.held_reports == ["n1"]

        await post.write("go on")
        await post.idle(turns + 1)
        assert post.sent[-1] == ["The report", END.format("n1"), "go on"] and post.chat.held_reports == []
        post.box.put(number, "n2", "The next")  # and now they go out by themselves again
        await post.idle(turns + 2)
        assert post.sent[-1] == ["The next"]

    _run(tmp_path, body)


def test_what_waits_is_held_when_the_turn_is_interrupted(tmp_path: Path) -> None:
    async def body(post: Post) -> None:
        await post.hold()
        post.box.put(post.chat.session_id, "n1", "The report")
        await post.nothing_more()
        assert post.chat.held_reports == []
        await post.chat.interrupt(post.chat.incarnation)
        await _wait_for(lambda: post.chat.state == "idle")
        await post.nothing_more()
        assert len(post.sent) == 1 and post.chat.held_reports == ["n1"]

    _run(tmp_path, body)


@pytest.mark.parametrize("command", ["/compact", "/commit-commands:commit the parser"])
def test_after_a_command_they_go_out_by_themselves(tmp_path: Path, command: str) -> None:
    """A harness knows a command only at the start of a message, so nothing can go with it."""

    async def body(post: Post) -> None:
        post.box.put(post.chat.session_id, "n1", "The report", held=True)
        await post.write(command)
        assert post.chat.held_reports == []
        await post.idle(2)
        assert post.sent == [[command], ["The report"]] and post.messages()[-1]["origin"] == "report"

    _run(tmp_path, body)


def test_a_command_that_ends_badly_or_begins_anew_leaves_them_held(tmp_path: Path) -> None:
    async def body(post: Post) -> None:
        post.box.put(post.chat.session_id, "n1", "The report", held=True)
        await post.write("/clear")
        await post.idle(1)
        assert post.sent == [["/clear"]] and post.chat.held_reports == ["n1"]
        post.fake._script["/review"] = [_hold]
        await post.write("/review")
        await _wait_for(lambda: hasattr(post.fake, "release"))
        await post.chat.interrupt(post.chat.incarnation)
        await _wait_for(lambda: post.chat.state == "idle")
        await post.nothing_more()
        assert len(post.sent) == 2 and post.chat.held_reports == ["n1"]

    _run(tmp_path, body)


def test_busy_holds_nothing(tmp_path: Path) -> None:
    async def body(post: Post) -> None:
        await post.hold()
        card, _waiting = post.chat.open_own_card({"name": "Helper", "shape": "helper", "raw": {}})
        post.box.put(post.chat.session_id, "n1", "The report")
        await post.nothing_more()
        assert len(post.sent) == 1 and post.chat.held_reports == []
        post.chat.close_own_card(card)
        await post.nothing_more()
        assert len(post.sent) == 1  # its turn is not over yet
        post.fake.release.set()
        await post.idle(2)
        assert post.sent[-1] == ["The report"]

    _run(tmp_path, body)


@pytest.mark.parametrize("whose", ["the report", "the operator's message"])
def test_the_harness_does_not_take_it(tmp_path: Path, whose: str) -> None:
    async def body(post: Post) -> None:
        number, send = post.chat.session_id, post.fake.send
        tried: list[Any] = []

        async def broken(blocks: Any, _turn_id: str) -> None:
            tried.append(blocks)
            raise AdapterError("no")

        post.fake.send = broken
        if whose == "the report":
            post.box.put(number, "n1", "The report")
        else:
            post.box.put(number, "n1", "The report", held=True)
            await post.nothing_more()
            await post.write("mine")
        await post.nothing_more()
        assert len(tried) == 1 and post.chat.held_reports == ["n1"]
        assert json.loads(post.file().read_text(encoding="utf-8")) == [["n1", "The report"]]
        post.fake.send = send
        await post.write("again")
        await post.idle(1)
        assert post.sent == [["The report", END.format("n1"), "again"]]

    _run(tmp_path, body)


def test_chain(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert mailbox_mod.MAX_CHAIN == 50

    async def body(post: Post) -> None:
        number = post.chat.session_id
        for n in range(50):
            post.box.put(number, f"n{n}", f"Report {n}")
            await post.idle(n + 1)
        for n in (50, 51):
            post.box.put(number, f"n{n}", f"Report {n}")
            await post.nothing_more()
        assert len(post.sent) == 50 and post.chat.held_reports == ["n50", "n51"]
        assert [r["data"]["message"] for r in post.chat.log.read() if r["kind"] == "error"] == [HELD]
        await post.write("go on")
        await post.idle(51)
        assert post.sent[-1] == ["Report 50", "Report 51", '\n[Bridge] End of reports "n50" and "n51". From here on the operator writes:\n', "go on"]
        post.box.put(number, "n52", "Report 52")
        await post.idle(52)

    _run(tmp_path, body)


def test_survives_a_restart(tmp_path: Path) -> None:
    async def first() -> str:
        post = Post(tmp_path)
        await post.open()
        await post.hold()
        post.box.put(post.chat.session_id, "n1", "The report")  # just before Bridge closes
        await post.manager.stop_all()
        post.box.put("deleted", "n2", "Nobody reads this")
        assert not (post.data / "sessions" / "deleted").exists()
        return post.chat.session_id

    number = asyncio.run(first())

    async def second() -> None:
        post = Post(tmp_path)
        await post.manager.recover_after_restart()
        post.box.load()
        post.chat = post.manager.get(number)
        assert post.chat.held_reports == ["n1"]
        await post.manager.resume(number)
        post.spy()
        await post.nothing_more()
        assert post.sent == []
        await post.write("hello again")
        await post.idle(1)
        assert post.sent == [["The report", END.format("n1"), "hello again"]]

        post.box.put(number, "n3", "x", held=True)
        await post.manager.delete_session(number)  # its reports go with it
        post.box.put(number, "n4", "y")
        await post.nothing_more()
        assert not (post.data / "sessions" / number).exists()

    asyncio.run(second())


def test_a_damaged_file_is_no_reason_not_to_start(tmp_path: Path) -> None:
    async def main() -> None:
        post = Post(tmp_path)
        await post.open()
        for text in ("{", "[1, [2]]", '{"a": 1}'):
            post.file().write_text(text, encoding="utf-8")
            Mailbox(post.manager, post.data).load()
            assert post.chat.held_reports == []
        await post.manager.stop_all()

    asyncio.run(main())
