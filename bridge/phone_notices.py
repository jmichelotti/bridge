"""What a phone is told when a chat starts to wait, finishes or ends, and its switch is on (docs/phone.md, "Notices").

It follows the chats by their records and by how their turns end, keeps what it needs itself and asks nothing of the
disk. A chat is finished only when nothing is about to go on in it; else that is looked at again until it is so for a
while (`look`). A notice stands for ten minutes, in memory only.
"""

from __future__ import annotations

import json
import re
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from bridge.background import waits_for
from bridge.card_text import title_of
from bridge.deck import one_line
from bridge.events import clean
from bridge.phone_list import without_path
from bridge.session import Session

KEEP_S = 600
KEEP = 200
QUIET_S = 10.0  # how long a finish that was held back has to be free of what held it
_CHARS = 200
_TITLE = 120  # what a phone shows of a title; its end says what has happened, so the chat's own title is what is cut
_FOLDER = 40
_SAID = _CHARS * 8  # as much of a text as one_line looks at
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


@dataclass
class _Chat:
    state: str | None = None  # as last heard
    normal: str | None = None  # the turn that ended as normal, until the chat stands at idle
    later: tuple[Session, str] | None = None  # a finish that is held back: the chat and the turn
    quiet: float | None = None  # since when nothing has held it back
    failed: bool = False  # a turn ended as failed, and nothing was said of it yet
    error: str = ""
    said: tuple[str | None, str | None, str] | None = None  # the last text: its turn, its message while it may grow, its start

    def begin(self) -> None:
        """A new turn: what was kept of the one before is gone."""
        self.normal, self.later, self.failed, self.error, self.said = None, None, False, "", None


class Notices:
    def __init__(
        self,
        run: str,
        send: Callable[[dict[str, Any]], None],
        delivering: Callable[[Session], bool],  # whether a report is about to start a turn in this chat
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._run, self._send, self._delivering, self.clock = run, send, delivering, clock
        self._number = 0
        self._kept: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self._chats: dict[str, _Chat] = {}

    def offered(self, now: float) -> list[dict[str, Any]]:
        """Those of the last ten minutes, in their order, for a new connection."""
        return [notice for notice in self._kept if now - notice["at"] <= KEEP_S]

    def look(self) -> None:
        """Look again at each finish that is held back. To be called about once a second."""
        now = self.clock()
        for chat in list(self._chats.values()):
            if chat.later is None:
                continue
            session, turn = chat.later
            if self._goes_on(session):
                chat.quiet = None
            elif chat.quiet is None:
                chat.quiet = now
            elif now - chat.quiet >= QUIET_S:
                chat.later = None
                self._finished(session, chat, turn)

    def _goes_on(self, session: Session) -> bool:
        """Whether something is still at work for this chat, so that another turn is to come."""
        return session.work_out or bool(waits_for(session.background.values(), time.time())) or self._delivering(session)

    def _finished(self, session: Session, chat: _Chat, turn: str) -> None:
        if session.notify_finished:
            said = chat.said[2] if chat.said is not None and chat.said[0] == turn else ""
            self._add(session, "finished", said or "The turn is finished.")

    def _chat(self, session: Session) -> _Chat:
        return self._chats.setdefault(session.session_id, _Chat())

    def on_record(self, session: Session, record: dict[str, Any]) -> None:
        kind, data = record["kind"], record["data"]
        if kind == "state":
            self.on_state(session)
            return
        chat = self._chat(session)
        if kind == "user_message":
            chat.begin()
        elif record.get("parent_id") is not None:  # what a subagent says is not the chat's last word, nor why it ended
            return
        elif kind == "error":
            chat.error = str(data.get("message") or "")[:_SAID]
        elif kind == "text":
            turn, message = record.get("turn_id"), data.get("message_id")
            words = str(data.get("text") or "")
            if chat.said is not None and message and chat.said[:2] == (turn, message):
                chat.said = (turn, message, (chat.said[2] + words)[:_SAID])
            elif words.strip():
                chat.said = (turn, message, words[:_SAID])
        elif kind in ("thinking", "tool_started", "request_opened") and chat.said is not None:
            chat.said = (chat.said[0], None, chat.said[2])  # what comes after it is another text

    def on_ended(self, session: Session, turn_id: str | None, how: str) -> None:
        chat = self._chat(session)
        # With a card that takes a message the chat waits from here on, which is said in place of the finish.
        waits = any(card["answer_by"] == "message" for card in session.open_cards())
        chat.normal = turn_id if how == "normal" and not waits else None
        chat.failed = how == "failed"
        chat.later = None  # also at a stop, before the state says so

    def on_state(self, session: Session) -> None:
        chat = self._chat(session)
        state, was = session.state, chat.state
        chat.state = state
        if state != "idle":
            chat.later = None
        if state == "starting" or state == "working" and was == "idle":  # the second: a turn that the tool began itself
            chat.begin()
        elif state == "failed":
            chat.normal, chat.failed = None, False
            if was != "starting":
                self._ended(session, chat)
        elif chat.failed and state in ("idle", "waiting"):
            chat.failed = False
            self._ended(session, chat)
        elif state == "waiting" and was != "waiting":
            chat.normal = None  # that turn's finish is used up
            if session.notify_waiting:
                self._add(session, "waiting", self._card(session))
        elif state == "idle" and chat.normal is not None:
            turn, chat.normal = chat.normal, None
            if self._goes_on(session):
                chat.later, chat.quiet = (session, turn), None
            else:
                self._finished(session, chat, turn)

    def _ended(self, session: Session, chat: _Chat) -> None:
        if session.notify_finished:
            self._add(session, "ended", chat.error or "The chat has ended.")

    @staticmethod
    def _card(session: Session) -> str:
        """What the card says that the chat has come to wait for."""
        cards = list(zip(session.cards(), session.open_cards()))
        # One that holds the turn up goes before one that takes a message.
        card, data = next((pair for pair in cards if pair[0]["answer_by"] != "message"), cards[0])
        if card["text"] is None:
            return title_of(data)
        shown = json.loads(card["text"])
        if shown["fields"]:
            first = shown["fields"][0]["text"]
        elif shown["questions"]:
            first = shown["questions"][0]["text"]
        else:
            lines = str(shown["plan"] or "").splitlines()
            first = next((line for line in lines if line.strip() and not line.lstrip().startswith("#")), "")
        return f"{shown['title']}: {first}" if first else shown["title"]

    def _add(self, session: Session, kind: str, text: str) -> None:
        if session.helper is not None:
            return
        name = session.folder.name or "the folder"

        def _line(words: str, chars: int = _CHARS) -> str:
            words = without_path(clean(str(words)), session.folder)
            return one_line(_CONTROL.sub(" ", words), chars)

        folder, end = _line(name, _FOLDER), f": {kind}"
        title = _line(session.title, _TITLE - len(folder) - len(" · ") - len(end))
        self._number += 1
        notice = {
            "push": "notice",
            "run": self._run,
            "number": self._number,
            "at": int(time.time()),
            "chat": session.session_id,
            "kind": kind,
            "title": f"{folder} · {title}{end}",
            "text": _line(text),
        }
        self._kept.append(notice)
        self._send(notice)
