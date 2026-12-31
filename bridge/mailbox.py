"""Reports that wait for a chat, and when they go out (ON-039).

A report starts a turn of its own as soon as the chat has nothing else to do. A message of the operator's always goes first and
takes along what waits; behind a command such as `/commit`, with which nothing can go, it follows by itself. After Interrupt,
Stop, a failed turn or `/clear`, reports are held until the operator writes: the chat should not start by itself then.

What waits lies in `reports.json` beside the chat's log. A report is taken out of it before it is sent, so a crash in between
loses a message and never sends one twice. `helper_result` still has it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bridge.manager import Manager
from bridge.session import Preface, Session

logger = logging.getLogger(__name__)

MAX_CHAIN = 50  # turns in a row that reports may start without a message from the operator
_TOO_MANY = f"Bridge holds this report: the chat has worked through {MAX_CHAIN} in a row without a message from you. Write one to go on."


@dataclass
class _Box:
    waiting: list[tuple[str, str]] = field(default_factory=list)  # number, text
    held: bool = False  # until the operator writes
    chain: int = 0


class Mailbox:
    def __init__(self, manager: Manager, data_dir: Path) -> None:
        self._manager = manager
        self._sessions = Path(data_dir) / "sessions"
        self._boxes: dict[str, _Box] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def load(self) -> None:
        """After a start of Bridge: whatever waits is held. Call it once the saved sessions are back."""
        for session in self._manager.sessions():
            waiting = self._read(session.session_id)
            if waiting:
                self._boxes[session.session_id] = _Box(waiting, held=True)
                self._show(session)

    def put(self, lead_id: str, number: str, text: str, *, held: bool = False) -> None:
        """A report for this chat. ``held``: the operator has just taken over, so it waits for their next message."""
        session = self._chat(lead_id)
        if session is None:
            return  # the chat was deleted meanwhile
        box = self._box(session)
        box.waiting.append((number, text))
        box.held = box.held or held
        self._save(session, box)
        self._go(session)

    def on_idle(self, session: Session) -> None:
        if self._box(session).waiting:
            self._go(session)

    def on_ended(self, session: Session, turn_id: str | None, how: str) -> None:
        if how != "normal":
            self._hold(session)

    def on_record(self, session: Session, record: dict[str, Any]) -> None:
        if record["kind"] == "history_cleared" and record["data"].get("how") == "clear":
            self._hold(session)

    def take(self, session: Session) -> Preface:
        """What goes with the operator's next message: everything that waits. From here on reports go out by themselves again."""
        box = self._box(session)
        waiting, box.waiting = box.waiting, []
        box.held, box.chain = False, 0
        if not waiting:
            return Preface()
        self._save(session, box)
        self._show(session)

        def _undo() -> None:
            self._put_back(session, box, waiting)
            self._hold(session)

        return Preface(tuple(text for _number, text in waiting), tuple(number for number, _text in waiting), _undo)

    def release(self, session: Session) -> None:
        """The operator wrote a command. What waits goes out once its turn is over."""
        box = self._box(session)
        box.held, box.chain = False, 0
        self._show(session)

    def about_to_deliver(self, session: Session) -> bool:
        """Whether a report is about to start a turn here: some wait, and they are not held."""
        box = self._boxes.get(session.session_id)
        return box is not None and bool(box.waiting) and not box.held

    # ---- one chat ----

    def _chat(self, session_id: str) -> Session | None:
        try:
            return self._manager.get(session_id)
        except KeyError:
            self._boxes.pop(session_id, None)
            return None

    def _box(self, session: Session) -> _Box:
        return self._boxes.setdefault(session.session_id, _Box())

    def _go(self, session: Session) -> None:
        task = asyncio.get_running_loop().create_task(self._send(session))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, session: Session) -> None:
        if self._chat(session.session_id) is not session:
            return
        box = self._box(session)
        if box.waiting and not box.held and box.chain >= MAX_CHAIN:
            self._hold(session)
            session.report_error(_TOO_MANY)
        if not box.waiting or box.held:
            self._show(session)
            return
        if session.state != "idle":
            return  # `on_idle` comes
        # Nothing is awaited from here until the chat is at work, so a message of the operator's is either first or queued.
        waiting, box.waiting = box.waiting, []
        self._save(session, box)
        how = await session.deliver(waiting)
        if how == "sent":
            box.chain += 1
            return
        self._put_back(session, box, waiting)
        if how == "failed":
            self._hold(session)

    def _put_back(self, session: Session, box: _Box, waiting: list[tuple[str, str]]) -> None:
        box.waiting[:0] = waiting
        self._save(session, box)

    def _hold(self, session: Session) -> None:
        self._box(session).held = True
        self._show(session)

    def _show(self, session: Session) -> None:
        """Say in the chat's summary which reports are held. The chat counts as done then, so that the operator looks."""
        box = self._box(session)
        held = [number for number, _text in box.waiting] if box.held else []
        if held == session.held_reports:
            return
        session.held_reports[:] = held
        if held and session.state not in ("working", "waiting"):
            session.unseen_done = True
        self._manager.changed()

    # ---- on disk ----

    def _file(self, session_id: str) -> Path:
        return self._sessions / session_id / "reports.json"

    def _read(self, session_id: str) -> list[tuple[str, str]]:
        try:
            raw = json.loads(self._file(session_id).read_text(encoding="utf-8"))
            return [(str(number), str(text)) for number, text in raw]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("The reports of chat %s cannot be read: %s", session_id, exc)
            return []

    def _save(self, session: Session, box: _Box) -> None:
        file = self._file(session.session_id)
        try:
            if not box.waiting:
                file.unlink(missing_ok=True)
                return
            new = file.with_suffix(".tmp")
            new.write_text(json.dumps(box.waiting, ensure_ascii=False), encoding="utf-8")
            os.replace(new, file)
        except OSError as exc:  # it still goes out, as long as Bridge runs
            logger.warning("The reports of chat %s cannot be saved: %s", session.session_id, exc)
