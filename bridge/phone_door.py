"""The door for a phone (docs/phone.md): a second loopback port beside the page's server, for reading and for acting.

There is one only where the key file is. The service in front connects with the key from `phone.json`, one at a time,
and asks in lines of JSON; what acts is signed besides (phone_acts.py). What it reads it then holds: each change is
pushed with a count, and nothing is missed without that showing. An error here is logged and never reaches a chat or a
window.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bridge import phone_usage, system
from bridge.about_tools import about
from bridge.events import clean
from bridge.gitinfo import run_git
from bridge.phone_acts import CAN as ACTS
from bridge.phone_acts import Acts, Bad
from bridge.phone_items import WHOLE_BYTES, Items, cut, cut_parts, gather, of_item, parts_of, place
from bridge.phone_list import PhoneList
from bridge.phone_notices import Notices
from bridge.phone_record import PhoneRecord

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey

    from bridge.ledger import Ledger
    from bridge.manager import Manager
    from bridge.readiness import Readiness
    from bridge.session import Session
    from bridge.usage import Counter

logger = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parent.parent
PHONE_JSON = "phone.json"
KEY_FILE_BYTES = 64 * 1024
FIRST_LINE_BYTES = 1024
FIRST_LINE_S = 5.0
UNPROVEN = 16  # connections that have not given the key, at most
LINE_IN = 1024 * 1024
LINE_OUT = 4 * 1024 * 1024
PUSHES, PUSH_BYTES = 200, 2 * 1024 * 1024  # what may wait for a viewer
WAITING_BYTES = 8 * 1024 * 1024  # of everything that waits: past this no further line is read
ALIVE_S = 15
PACE_S = 0.25
USAGE_ASKED_S = 600.0  # this long after it asked for the usage, a phone counts as a window for reading the limits
PROBE_AGAIN_S = 600  # after a tool did not say what it offers
LOOK_S = 1.0  # for what changes without a word: tools' readiness, a folder that was deleted
_FLUSH_S = 2.0
_FIRST_LOOK_S = 3.0
_OPS = ["hello", "list", "tools", "chat", "older", "leave", "detail", "usage", "outcome", "seen", "act"]
_monotonic = time.monotonic  # a test can move it to end the usage window


def keys_from(path: Path, *, guarded: bool = True) -> list[EllipticCurvePublicKey]:
    """The phones' keys. None, and a line in the log, when the file is not to be used: Bridge's own user could change it."""
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives.serialization import load_ssh_public_key

    try:
        if guarded and (why := system.could_change(path)):
            logger.warning("The key file for a phone is not used: %s", why)
            return []
        if not os.path.isfile(path):
            logger.warning("The key file for a phone is not used: it is no file")
            return []
        with open(path, "rb") as f:
            raw = f.read(KEY_FILE_BYTES + 1)
    except OSError as exc:
        logger.warning("The key file for a phone is not used: %s", exc)
        return []
    if len(raw) > KEY_FILE_BYTES:
        logger.warning("The key file for a phone is not used: it is longer than %d bytes", KEY_FILE_BYTES)
        return []
    keys = []
    for number, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.split()[0] != "ecdsa-sha2-nistp256":
                raise ValueError(line.split()[0])
            keys.append(load_ssh_public_key(line.encode("utf-8")))
        except (ValueError, UnsupportedAlgorithm):
            logger.warning("Line %d of the key file for a phone is no P-256 key and is passed over", number)
    return keys


def _line(frame: dict[str, Any]) -> bytes:
    return (clean(json.dumps(frame, ensure_ascii=False, separators=(",", ":"))) + "\n").encode("utf-8")


class Outbox:
    """What waits to be written to one connection. Answers always go out. Pushes about the list and the chats are
    given up when too many wait, and one `again` for each thing that lost something stands there instead."""

    def __init__(self) -> None:
        self._waiting: deque[tuple[bytes, str | None]] = deque()  # a line, and the list or chat it may be given up for
        self._count = self._bytes = 0  # of the pushes that may be given up
        self._all = 0  # the bytes of everything that waits
        self.room = asyncio.Event()  # there is room for another answer
        self.room.set()
        self.stale: set[str] = set()  # not to be pushed about until it has been read anew
        self.ready = asyncio.Event()
        self.written = asyncio.Event()
        self.written.set()

    def _size(self, more: int) -> None:
        self._all += more
        if self._all > WAITING_BYTES:
            self.room.clear()
        else:
            self.room.set()

    def answer(self, line: bytes) -> None:
        self._size(len(line))
        self._waiting.append((line, None))
        self.written.clear()
        self.ready.set()

    def push(self, line: bytes, thing: str) -> None:
        if thing in self.stale:
            return
        if len(line) > LINE_OUT or self._count + 1 > PUSHES or self._bytes + len(line) > PUSH_BYTES:
            lost = [t for _, t in self._waiting if t is not None] + [thing]
            self._waiting = deque(w for w in self._waiting if w[1] is None)
            self._size(-self._bytes)
            self._count = self._bytes = 0
            for what in dict.fromkeys(lost):
                self.stale.add(what)
                again = {"push": "again", "what": "list"} if what == "list" else {"push": "again", "what": "chat", "chat": what}
                self.answer(_line(again))
            return
        self._count += 1
        self._bytes += len(line)
        self._size(len(line))
        self._waiting.append((line, thing))
        self.written.clear()
        self.ready.set()

    def __len__(self) -> int:
        return len(self._waiting)

    def take(self) -> bytes | None:
        if not self._waiting:
            self.ready.clear()
            self.written.set()
            return None
        line, thing = self._waiting.popleft()
        self._size(-len(line))
        if thing is not None:
            self._count -= 1
            self._bytes -= len(line)
        return line


class _Watch:
    """A chat that the viewer holds."""

    def __init__(self, items: Items) -> None:
        self.items = items
        self.cards: list[dict[str, Any]] = []
        self.queued: dict[str, Any] | None = None


class _Viewer:
    """One connection, and what it has read."""

    def __init__(self, writer: asyncio.StreamWriter) -> None:
        self.writer = writer
        self.outbox = Outbox()
        self.buffer = bytearray()
        self.stopped = False  # nothing more of it is read
        self.writing: asyncio.Task[None] | None = None
        self.listed: dict[str, dict[str, Any]] | None = None  # the chats of the list as last given
        self.folders: list[dict[str, Any]] = []
        self.tools: dict[str, Any] | None = None
        self.chats: dict[str, _Watch] = {}
        self.caught_up = False  # it has had the notices that were there, and gets each new one at once

    async def read(self, reader: asyncio.StreamReader, limit: int) -> bytes | None:
        """The next line. None at the end, and when it is longer than the limit."""
        while True:
            end = self.buffer.find(b"\n")
            if end >= 0:
                if end + 1 > limit:
                    return None
                line = bytes(self.buffer[:end])
                del self.buffer[: end + 1]
                return line
            if len(self.buffer) >= limit:
                return None
            data = await reader.read(65536)
            if not data:
                return None
            self.buffer += data

    async def write(self) -> None:
        try:
            while True:
                await self.outbox.ready.wait()
                line = self.outbox.take()
                if line is None:
                    continue
                self.writer.write(line)
                await self.writer.drain()
        except (ConnectionError, OSError):
            self.stopped = True
            self._let_go()

    async def close(self) -> None:
        self.stopped = True
        if self.writing is not None:
            try:
                await asyncio.wait_for(self.outbox.written.wait(), _FLUSH_S)
            except TimeoutError:
                pass
            self.writing.cancel()
        self._let_go()

    def _let_go(self) -> None:
        self.outbox.written.set()  # nothing more will be, and nobody is to wait for it
        self.outbox.room.set()
        self.writer.close()


class PhoneDoor:
    def __init__(
        self,
        manager: Manager,
        ledger: Ledger,
        counter: Counter | None,
        settings: Path,  # Bridge's data folder, where settings.json is and phone.json goes
        keys: list[EllipticCurvePublicKey],
        run: str,
        *,
        readiness: Readiness | None = None,
        delivering: Callable[[Session], bool],
    ) -> None:
        self._manager, self._data_dir, self.run = manager, Path(settings), run
        self._ledger, self._counter = ledger, counter
        self._usage_asked = -float("inf")
        self._acts = Acts(manager, PhoneRecord(self._data_dir / "phone.sqlite"), keys, run, self._data_dir, self._tell)
        self._list = PhoneList(manager, self._data_dir, readiness)
        self._notices = Notices(run, self._notice, delivering)
        self._key = secrets.token_urlsafe(32)
        self._commit: str | None = None
        self._asked_git = False
        self._first_look: asyncio.Task[None] | None = None
        self._server: asyncio.Server | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._viewer: _Viewer | None = None
        self._unproven: set[asyncio.StreamWriter] = set()
        self._turn = asyncio.Lock()  # one line is answered at a time, over all connections
        self._counts: dict[str, int] = {}  # "list" and each chat: the number of the last push made
        self._pushed: dict[str, float] = {}  # when
        self._due: dict[str, asyncio.TimerHandle] = {}
        self._loading: dict[str, list[list[dict[str, Any]]]] = {}  # records that come while a chat's log is read
        self._tasks: set[asyncio.Task[None]] = set()
        self._probed: dict[str, float] = {}  # when a tool was last asked what it offers
        self._closing = False
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep  # between two signs of life
        self._ops: dict[str, Callable[[_Viewer, dict[str, Any]], Awaitable[dict[str, Any]]]] = {
            name: getattr(self, f"_op_{name}") for name in _OPS
        }

    # ---- opening and closing ----

    async def open(self) -> int:
        self._loop = asyncio.get_running_loop()
        self._acts.record.recover()  # before anybody can ask how an act ended
        # Not waited for: Bridge's window is opened after this. What needs it waits.
        self._first_look = asyncio.create_task(self._look_at_disk())
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = int(self._server.sockets[0].getsockname()[1])
        try:
            self._write_phone_json(port)
        except BaseException:
            self._server.close()
            self._first_look.cancel()
            raise
        for work in (self._alive_loop(), self._look_loop(), self._disk_loop()):
            self._tasks.add(asyncio.create_task(work))
        return port

    def _write_phone_json(self, port: int) -> None:
        said = {"version": 1, "port": port, "key": self._key, "run": self.run, "pid": os.getpid()}
        self._data_dir.mkdir(parents=True, exist_ok=True)
        new = self._data_dir / f"{PHONE_JSON}.new"
        new.unlink(missing_ok=True)
        with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
            f.write(json.dumps(said) + "\n")
        os.replace(new, self._data_dir / PHONE_JSON)

    async def close(self, why: str) -> None:
        """Say that Bridge goes, take `phone.json` away, and then the port."""
        self._closing = True
        for task in (*self._tasks, self._first_look):
            if task is not None:
                task.cancel()
        for timer in self._due.values():
            timer.cancel()
        self._due.clear()
        try:
            await self._acts.close()
        except Exception:
            logger.exception("Bridge could not end what it did for a phone")
        viewer, self._viewer = self._viewer, None
        try:
            if viewer is not None:
                viewer.outbox.answer(_line({"push": "closing", "why": why}))
                await viewer.close()
        except Exception:
            logger.exception("Bridge could not tell the phone's side that it goes")
        finally:
            try:
                (self._data_dir / PHONE_JSON).unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("phone.json could not be taken away: %s", exc)
            if self._server is not None:
                self._server.close()
            for writer in list(self._unproven):
                writer.close()

    def wants_usage(self) -> bool:
        """Whether a phone has asked for the usage of late."""
        return _monotonic() - self._usage_asked < USAGE_ASKED_S

    # ---- connections ----

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self._closing or len(self._unproven) >= UNPROVEN:
            writer.close()
            return
        viewer = _Viewer(writer)
        try:
            self._unproven.add(writer)
            try:
                first = await asyncio.wait_for(viewer.read(reader, FIRST_LINE_BYTES), FIRST_LINE_S)
            finally:
                self._unproven.discard(writer)
            if first is None or not self._has_key(first):
                return  # and nothing is said
            if self._viewer is not None:
                self._viewer.stopped = True
            async with self._turn:  # after the line that is being answered
                if self._closing:
                    return
                old = self._viewer
                if old is not None:
                    self._forget()
                    await old.close()
                self._viewer = viewer
                viewer.writing = asyncio.create_task(viewer.write())
            while not viewer.stopped:
                line = await viewer.read(reader, LINE_IN)
                if line is None:
                    break
                async with self._turn:
                    if viewer.stopped:
                        break
                    await self._answer(viewer, line)
                    if not viewer.caught_up:  # right after its first answer
                        viewer.caught_up = True
                        for notice in self._notices.offered(time.time()):
                            viewer.outbox.answer(_line(notice))
                await viewer.outbox.room.wait()  # a service that does not read its answers is not read either
        except (ConnectionError, OSError, TimeoutError):
            pass
        except Exception:
            logger.exception("The door for a phone lost a connection")
        finally:
            if self._viewer is viewer:
                self._viewer = None
                self._forget()
            if viewer.writing is not None:
                viewer.writing.cancel()
            writer.close()

    def _has_key(self, line: bytes) -> bool:
        try:
            given = json.loads(line.decode("utf-8"))["key"]
            return secrets.compare_digest(given.encode("utf-8"), self._key.encode("utf-8"))
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            return False

    def _forget(self) -> None:
        for timer in self._due.values():
            timer.cancel()
        self._due.clear()

    async def _answer(self, viewer: _Viewer, line: bytes) -> None:
        number: Any = None
        try:
            try:
                asked = json.loads(line.decode("utf-8"))
                number = asked.get("id") if isinstance(asked.get("id"), (int, str)) else None
                op, args = asked["op"], asked.get("args", {})
                if number is None or not isinstance(op, str) or not isinstance(args, dict):
                    raise ValueError
            except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                raise Bad("bad_request", "That is no request.") from None
            run = self._ops.get(op)
            if run is None:
                raise Bad("unknown_op", f"This Bridge does not take {op[:64]}.")
            result = await run(viewer, args)
            said = _line({"id": number, "ok": True, "result": result})
            if len(said) > LINE_OUT:
                raise Bad("too_big", "That is too much to send. Look at the computer.")
        except Bad as exc:
            said = _line({"id": number, "ok": False, "error": {"code": exc.code, "words": exc.words}})
        except Exception:
            logger.exception("The door for a phone could not answer")
            said = _line({"id": number, "ok": False, "error": {"code": "internal", "words": "Bridge could not answer that."}})
        viewer.outbox.answer(said)

    # ---- what is asked ----

    def _session(self, args: dict[str, Any]) -> Session:
        chat = args.get("chat")
        if not isinstance(chat, str):
            raise Bad("bad_request", "Which chat?")
        try:
            return self._manager.get(chat)
        except KeyError:
            raise Bad("not_here", "That chat is not here any more.") from None

    @staticmethod
    def _text(args: dict[str, Any], name: str) -> str:
        value = args.get(name)
        if not isinstance(value, str):
            raise Bad("bad_request", f"{name} is missing.")
        return value

    async def _op_hello(self, _viewer: _Viewer, _args: dict[str, Any]) -> dict[str, Any]:
        if not self._asked_git:
            code, commit = await run_git(REPO, ["rev-parse", "--short", "HEAD"], timeout=2.0)
            self._commit, self._asked_git = commit if code == 0 else None, True
        return {"version": 1, "run": self.run, "bridge": self._commit, "can": [*_OPS, *ACTS], "alive_every": ALIVE_S}

    async def _op_list(self, viewer: _Viewer, _args: dict[str, Any]) -> dict[str, Any]:
        await self._looked()
        self._flush("list")  # what a push still has to say goes before the answer
        viewer.outbox.stale.discard("list")
        viewer.folders = self._list.folders()
        chats = self._list.chats()
        viewer.listed = {chat["id"]: chat for chat in chats}
        return {"count": self._counts.get("list", 0), "folders": viewer.folders, "chats": chats}

    async def _op_tools(self, viewer: _Viewer, _args: dict[str, Any]) -> dict[str, Any]:
        await self._looked()
        viewer.tools = self._list.tools()
        return viewer.tools

    async def _read_log(self, session: Session, read: Callable[[], Any]) -> tuple[Any, list[dict[str, Any]]]:
        """Read in a thread, and give what was logged meanwhile as well."""
        meanwhile: list[dict[str, Any]] = []
        lists = self._loading.setdefault(session.session_id, [])
        lists.append(meanwhile)
        try:
            found = await asyncio.to_thread(read)
        finally:
            del lists[next(i for i, one in enumerate(lists) if one is meanwhile)]
            if not lists:
                self._loading.pop(session.session_id, None)
        return found, meanwhile

    async def _items(self, session: Session, before: str | None) -> Items:
        def _read() -> tuple[Items, int]:
            records, more = gather(session.log.back(), before)
            return Items(records, more=more), records[-1]["seq"] if records else 0

        (items, last), meanwhile = await self._read_log(session, _read)
        for record in meanwhile:
            if record["seq"] > last:
                items.take(record)
        return items

    async def _op_chat(self, viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        chat = session.session_id
        items = await self._items(session, None)
        self._flush(chat)
        viewer.outbox.stale.discard(chat)
        watch = viewer.chats[chat] = _Watch(items)
        page, older = items.page()
        watch.cards, watch.queued = self._cards(session), self._queued(session)
        return {
            "chat": self._list.chat(session),
            "count": self._counts.get(chat, 0),
            "items": page,
            "older": older,
            "cards": watch.cards,
            "queued": watch.queued,
        }

    async def _op_older(self, viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        before = self._text(args, "before")
        try:
            place(before)
        except ValueError:
            raise Bad("bad_request", "That is no place in this chat.") from None
        items = await self._items(session, before)
        page, older = items.page(before)
        watch = viewer.chats.get(session.session_id)
        if watch is not None:  # what the viewer now holds as well changes there as well
            self._flush(session.session_id)
            watch.items.hold(items, before)
        return {"items": page, "older": older}

    async def _op_leave(self, viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        chat = self._text(args, "chat")
        viewer.chats.pop(chat, None)
        if timer := self._due.pop(chat, None):
            timer.cancel()
        return {}

    async def _op_detail(self, _viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        item, which = self._text(args, "item"), self._text(args, "which")
        if which not in ("input", "output", "text"):
            raise Bad("bad_request", "which is input, output or text.")
        try:
            first = place(item.removeprefix("i"))[0]
        except ValueError:
            raise Bad("bad_request", "That is no item.") from None

        def _read() -> str | None:
            return Items(of_item(session.log.back(), first)).whole(item, which)

        found, _meanwhile = await self._read_log(session, _read)
        if found is None:
            raise Bad("not_here", "That is not here.")
        text, was_cut = cut(clean(found), WHOLE_BYTES)
        while len(_line({"text": text})) > LINE_OUT - 1024:  # escapes can make a line much longer than its text
            text, was_cut = text[: len(text) // 2], True
        return {"text": text, "cut": was_cut}

    async def _op_usage(self, _viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        since = args.get("since")
        if since not in ("today", "7d", "30d"):
            raise Bad("bad_request", "since is today, 7d or 30d.")
        self._usage_asked = _monotonic()
        return await phone_usage.usage(self._counter, self._ledger, lambda tool: about(tool, self._manager.adapters.get(tool)), since, time.time())

    async def _op_act(self, _viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        return await self._acts.act(args.get("signed"), args.get("sig"))

    async def _op_outcome(self, _viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        found = await asyncio.to_thread(self._acts.record.of, self._text(args, "action_id"))
        return found or {"state": "not_here"}

    def _tell(self, outcome: dict[str, Any]) -> None:
        """How an act ended, to the viewer there is now. Like an answer it is never given up for being one too many."""
        if self._viewer is not None:
            self._viewer.outbox.answer(_line({"push": "outcome", **outcome}))

    async def _op_seen(self, _viewer: _Viewer, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        return {"cleared": session.seen(self._text(args, "turn"))}

    # ---- the disk ----

    async def _look_at_disk(self) -> None:
        try:
            self._list.disk = await asyncio.to_thread(self._list.look)
        except Exception:
            logger.exception("The door for a phone could not look at the folders")

    async def _looked(self) -> None:
        """Until the first look at the disk is there, but not for long: a drive that is away must not keep the list back."""
        if self._first_look is not None:
            await asyncio.wait({self._first_look}, timeout=_FIRST_LOOK_S)
        if self._list.disk is None:
            self._list.disk = self._list.look(folders=False)

    async def _disk_loop(self) -> None:
        await self._looked()
        while True:
            await asyncio.sleep(LOOK_S)  # one look after another, however long each takes
            await self._look_at_disk()

    # ---- cards and the message that waits ----

    def _cards(self, session: Session) -> list[dict[str, Any]]:
        return [
            {"id": card["id"], "chat": session.session_id, "incarnation": session.incarnation, "text": card["text"], "hash": card["hash"], "answer_by": card["answer_by"]}
            for card in session.cards()
        ]

    def _queued(self, session: Session) -> dict[str, Any] | None:
        blocks = session.queued_blocks
        return None if blocks is None else {"number": session.queue_number, "parts": cut_parts(parts_of(blocks))[0]}

    # ---- what changes ----

    def on_record(self, session: Session, record: dict[str, Any]) -> None:
        try:
            self._notices_on(self._notices.on_record, session, record)
            self._list.on_record(session, record)
            for meanwhile in self._loading.get(session.session_id, ()):
                meanwhile.append(record)
            watch = self._viewer.chats.get(session.session_id) if self._viewer is not None else None
            if watch is not None:
                watch.items.take(record)
                self._soon(session.session_id)
            self._soon("list")
        except Exception:
            logger.exception("The door for a phone could not follow a chat")

    def on_ended(self, session: Session, turn_id: str | None, how: str) -> None:
        self._notices_on(self._notices.on_ended, session, turn_id, how)

    @staticmethod
    def _notices_on(follow: Callable[..., None], *given: Any) -> None:
        try:
            follow(*given)
        except Exception:
            logger.exception("The door for a phone could not tell what became of a chat")

    def _notice(self, notice: dict[str, Any]) -> None:
        """Like an answer it is never given up for being one too many."""
        if self._viewer is not None and self._viewer.caught_up:
            self._viewer.outbox.answer(_line(notice))

    def on_change(self) -> None:
        try:
            if self._loop is None or self._loop.is_closed():
                return
            try:
                here = asyncio.get_running_loop() is self._loop
            except RuntimeError:
                here = False
            if not here:
                self._loop.call_soon_threadsafe(self.on_change)
                return
            if self._viewer is not None:
                for thing in ("list", *self._viewer.chats):
                    self._soon(thing)
        except Exception:
            logger.exception("The door for a phone could not follow a change")

    def _soon(self, thing: str) -> None:
        """Push what is new: at once after a quiet time, and no sooner than a quarter of a second after the last."""
        viewer = self._viewer
        if viewer is None or thing in self._due or thing in viewer.outbox.stale or self._loop is None:
            return
        if thing == "list" and viewer.listed is None or thing != "list" and thing not in viewer.chats:
            return
        wait = max(0.0, self._pushed.get(thing, -PACE_S) + PACE_S - self._loop.time())
        self._due[thing] = self._loop.call_later(wait, self._flush, thing)

    def _flush(self, thing: str) -> None:
        if timer := self._due.pop(thing, None):
            timer.cancel()
        viewer = self._viewer
        if viewer is None or thing in viewer.outbox.stale:
            return
        try:
            push = self._list_push(viewer) if thing == "list" else self._chat_push(viewer, thing)
            if push is None:
                return
            count = self._counts.get(thing, 0)
            self._counts[thing] = count + 1
            self._pushed[thing] = asyncio.get_running_loop().time()
            head = {"push": "list"} if thing == "list" else {"push": "chat", "chat": thing}
            viewer.outbox.push(_line({**head, "after": count, "count": count + 1, **push}), thing)
        except Exception:
            logger.exception("The door for a phone could not push what changed")

    def _list_push(self, viewer: _Viewer) -> dict[str, Any] | None:
        if viewer.listed is None:
            return None
        folders, chats = self._list.folders(), self._list.chats()
        changed = [chat for chat in chats if viewer.listed.get(chat["id"]) != chat]
        listed = {chat["id"]: chat for chat in chats}
        gone = [chat for chat in viewer.listed if chat not in listed]
        if not changed and not gone and folders == viewer.folders:
            return None
        push: dict[str, Any] = {"chats": changed, "gone": gone}
        if folders != viewer.folders:
            push["folders"] = folders
        viewer.listed, viewer.folders = listed, folders
        return push

    def _chat_push(self, viewer: _Viewer, chat: str) -> dict[str, Any] | None:
        watch = viewer.chats.get(chat)
        if watch is None:
            return None
        try:
            session = self._manager.get(chat)
        except KeyError:  # deleted: the list says so
            del viewer.chats[chat]
            return None
        items, grow = watch.items.changes()
        cards, queued = self._cards(session), self._queued(session)
        push: dict[str, Any] = {"items": items, "grow": grow}
        if cards != watch.cards:
            push["cards"] = watch.cards = cards
        if queued != watch.queued:
            push["queued"] = watch.queued = queued
        return push if items or grow or len(push) > 2 else None

    def alive(self) -> None:
        """A sign of life, with what the viewer holds, so that a lost last push shows too."""
        viewer = self._viewer
        if viewer is None:
            return
        push: dict[str, Any] = {"push": "alive", "run": self.run}
        if viewer.listed is not None:
            push["list"] = self._counts.get("list", 0)
        push["chats"] = {chat: self._counts.get(chat, 0) for chat in viewer.chats}
        viewer.outbox.answer(_line(push))

    async def _alive_loop(self) -> None:
        while True:
            await self.sleep(ALIVE_S)
            try:
                viewer = self._viewer
                # Not onto a pile: a viewer that does not take what waits has no use for more of these.
                if viewer is not None and viewer.outbox.written.is_set():
                    self.alive()
            except Exception:
                logger.exception("The door for a phone could not give its sign of life")

    def _ask_what_is_offered(self, tools: dict[str, Any]) -> None:
        """A tool that was never used here has told nothing of its models. Ask it, as the window does; no message is sent."""
        now = asyncio.get_running_loop().time()
        for tool in tools["tools"]:
            name = tool["id"]
            if self._manager.cached_options(name) is not None or tool["ready"]["state"] != "ready" or now - self._probed.get(name, -PROBE_AGAIN_S) < PROBE_AGAIN_S:
                continue
            self._probed[name] = now
            task = asyncio.create_task(self._probe(name))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _probe(self, tool: str) -> None:
        try:
            await self._manager.probe(tool)  # the next look sees what came of it, and pushes
        except Exception as exc:
            logger.warning("Bridge could not learn what %s offers: %s", tool, exc)

    async def _look_loop(self) -> None:
        while True:
            await asyncio.sleep(LOOK_S)
            self._notices_on(self._notices.look)  # also with nobody there: a notice is kept for who comes
            try:
                viewer = self._viewer
                if viewer is None:
                    continue
                if viewer.tools is not None:
                    if (tools := self._list.tools()) != viewer.tools:
                        viewer.tools = tools
                        viewer.outbox.answer(_line({"push": "tools"}))
                    self._ask_what_is_offered(tools)
                self._soon("list")
            except Exception:
                logger.exception("The door for a phone could not look for changes")
