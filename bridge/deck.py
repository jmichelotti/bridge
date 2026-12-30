"""Who is at work in Bridge, and what they hand each other (ON-039).

One list for any picture of it, kept from the records and states Bridge already has. It asks no harness and no model, and
it shows what happened when it happened. What Bridge does not know, it says it does not know.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from typing import Any

from bridge.about_tools import about
from bridge.background import WAIT_SECONDS, reviewer_of, waits_for

YOU = "you"
STAYS_AFTER_REPORT = 60.0  # a helper, so that its report has a sender
STAYS_AFTER_RESULT = 8.0  # a subagent or reviewer
STAYS_AFTER_FAILURE = 1800.0  # a chat whose harness died
KEEP_MESSAGES = 60
MAX_TEXT = 300
MAX_DOING = 120
MAX_OUTPUT = 1_000_000  # characters of a command's output file that are read
_TIDY_SECONDS = 60.0

_SUBAGENT_TOOLS = frozenset({"Agent", "Task", "task", "agent"})
_ANSWERS = {"allowed": "Allowed", "denied": "Denied", "answered": "Answered", "approved": "Approved", "rejected": "Sent back"}
_UNKNOWN = "Ended. What it said is not known."


def one_line(text: Any, limit: int) -> str:
    said = " ".join(str(text or "")[: limit * 8].split())
    return said if len(said) <= limit else f"{said[: limit - 1].rstrip()}…"


def plain(text: str) -> str:
    """What a model wrote, for the list: without its headings and the commonest marks of Markdown."""
    text = str(text or "")[: MAX_TEXT * 8]
    heading = re.compile(r"\s*#{1,6}\s")
    lines = [line for line in text.splitlines() if not heading.match(line)]
    if not any(line.strip() for line in lines):
        lines = [heading.sub("", line, count=1) for line in text.splitlines()]
    return re.sub(r"\*\*|`", "", "\n".join(lines))


def short_label(label: str) -> str:
    """A model's name for a small plate: "OpenCode Go/GLM-5.3", "GLM-5.3 (Mistral Hosted)" -> "GLM-5.3"."""
    return re.sub(r"(?<=\S)\s*\([^)]*\)\s*$", "", label.rsplit("/", 1)[-1])


def _file(given: dict[str, Any]) -> str:
    path = str(given.get("file_path") or given.get("notebook_path") or given.get("path") or given.get("filePath") or "")
    return PurePath(path.replace("\\", "/")).name


def say_step(step: dict[str, Any]) -> str:
    """A few words for what a chat has just begun."""
    given = step.get("input") if isinstance(step.get("input"), dict) else {}
    name, title, shape = str(step.get("name") or ""), str(step.get("title") or ""), step.get("shape")
    if name == "Helper":
        verb, _, rest = title.partition(" ")
        said = {"Ask": f"Waiting for {rest}", "Give": "Handing over work", "Wait": "Waiting for its helper"}.get(verb, title or "Waiting for its helper")
        return one_line(said, MAX_DOING)
    if name in _SUBAGENT_TOOLS:
        what = given.get("description") or given.get("subagent_type") or (title if title != name else "")
        return one_line(f"Waiting for a subagent: {what}" if what else "Waiting for a subagent", MAX_DOING)
    if shape == "read" and _file(given):
        return one_line(f"Reading {_file(given)}", MAX_DOING)
    if shape == "edit" and _file(given):
        return one_line(f"Editing {_file(given)}", MAX_DOING)
    if shape == "command":
        command = str(given.get("command") or "")
        if reviewer_of(command):
            return "Waiting for the reviewer"
        return one_line(f"Running: {given.get('description') or command or title}", MAX_DOING)
    searched = given.get("query") or given.get("pattern")
    if searched:
        return one_line(f"Searching for {searched}", MAX_DOING)
    return one_line(title or name or "Working", MAX_DOING)


def _driver_said(text: str) -> dict[str, Any] | None:
    """The last JSON object with an "ok" in what the round-table driver printed. Anything else may stand around it."""
    decoder, found = json.JSONDecoder(), None
    starts = [m.start() for m in re.finditer(r"\{(?=\s*\")", text)][-500:]
    done = 0
    for start in starts:
        if start < done:
            continue  # inside the one before
        try:
            value, done = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            continue
        if isinstance(value, dict) and "ok" in value:
            found = value
    return found


def turn_result(text: str) -> tuple[bool, str]:
    """What the round-table driver printed: whether a turn was handed in, and how to say it."""
    said = _driver_said(text)
    if said is None:
        return False, "Ended, and did not say that it handed in a turn."
    if said["ok"] is not True:
        why = one_line(said.get("error"), 200)
        return False, f"Ended without a turn: {why}" if why else "Ended without a turn."
    if said.get("state") == "no-op":
        return True, "That turn was already there."
    if not said.get("objections"):
        return True, "Handed in."
    left = said.get("sustained_count")
    if not left:
        return True, "Handed in. No objection left."
    return True, f"Handed in. {left} objection{'' if left == 1 else 's'} still open."


def _wants(data: dict[str, Any]) -> str:
    """What a chat needs from the operator."""
    kind, tool = data.get("kind"), data.get("tool") if isinstance(data.get("tool"), dict) else {}
    if kind == "question":
        asked = next((q.get("question") for q in data.get("questions") or [] if isinstance(q, dict)), "")
        return one_line(f"Asks: {asked}" if asked else "Asks a question", MAX_DOING)
    if kind == "plan":
        return "Has a plan for you to approve"
    if tool.get("shape") == "helper":
        raw = tool.get("raw") or {}
        model = raw.get("model_label") or "another model"
        if raw.get("for_chat"):
            return one_line(f"Wants {model} to do the coding work", MAX_DOING)
        return one_line(f"Wants to {'give work to' if raw.get('look_in') == 'work' else 'ask'} {model}", MAX_DOING)
    if tool.get("command"):
        return one_line(f"Wants to run: {tool['command']}", MAX_DOING)
    if tool.get("path"):
        return one_line(f"Wants to {'read' if tool.get('shape') == 'read' else 'edit'}: {_file(tool)}", MAX_DOING)
    return one_line(f"Wants to use {tool.get('name') or 'a tool'}", MAX_DOING)


def _on_its_piece(session: Any) -> bool:
    """A helper that has not reported yet. Its session may be idle between two rounds, or stopped while Bridge looks at what it changed."""
    return bool(session.helper and session.helper.get("open"))


@dataclass
class _Step:
    """A subagent or a round-table reviewer: a step of a chat that is an agent itself."""

    agent: dict[str, Any]
    begins: str  # what it is doing at first
    in_background: bool = False
    report: str = ""
    until: float | None = None  # it has ended, and leaves the list then


@dataclass
class _Chat:
    session: Any
    sent: bool = False
    at_work: bool = False  # a turn has begun, and nothing says that it ended
    ended: str = "normal"
    doing: str = "Working"
    trouble: str = ""  # an error with nothing after it
    seq: int = 0
    asks: dict[str, str] = field(default_factory=dict)  # its open cards: what they want, the oldest first
    asked: dict[str, int] = field(default_factory=dict)  # and the message about each
    steps: dict[str, _Step] = field(default_factory=dict)  # by tool id
    failed_at: float | None = None

    def follow(self, record: dict[str, Any]) -> None:
        """What a record says about the chat itself."""
        kind, data = record["kind"], record["data"]
        if kind == "user_message":
            self.sent, self.at_work, self.trouble, self.seq = True, True, "", record["seq"]
            self.doing = {"lead": "Reading the brief", "report": "Reading the report"}.get(str(data.get("origin")), "Reading your message")
        elif kind == "turn_done":
            self.sent, self.at_work, self.ended = True, False, str(data.get("ended") or "normal")
        elif kind == "error":
            self.trouble = one_line(data.get("message"), MAX_DOING)
        elif kind in ("text", "thinking", "tool_started") and record.get("parent_id") is None:
            self.trouble = ""  # it went on
        elif kind == "request_opened":
            self.asks[str(data.get("request_id"))], self.seq = _wants(data), record["seq"]
        elif kind == "request_closed":
            self.asks.pop(str(data.get("request_id")), None)
        elif kind == "state" and data.get("state") == "working" and not self.at_work:
            self.at_work, self.trouble = True, ""  # it began a turn by itself
        elif kind == "state" and data.get("state") in ("starting", "stopped", "failed"):
            self.asks.clear()
            if data["state"] == "starting":
                self.trouble = ""


class DeckFeed:
    """The agents and the last messages between them. `take_changes` numbers what is new; `snapshot` is what they add up to."""

    def __init__(self, sessions: Callable[[], Iterable[Any]], model_label: Callable[[str, str], str], clock: Callable[[], float] = time.time) -> None:
        self._sessions = sessions
        self._model_label = model_label
        self._clock = clock
        self._chats: dict[str, _Chat] = {}
        self._seq = 0
        self._sent: dict[str, dict[str, Any]] = {}
        self._messages: list[dict[str, Any]] = []  # that the windows know
        self._new: list[dict[str, Any]] = []
        self._number = 0
        self._since: dict[str, tuple[str, float]] = {}
        self._asked: dict[str, dict[str, Any]] = {}  # questions to helpers without a report, by number
        self._outcomes: dict[str, tuple[str, str, float]] = {}  # of a helper's session: state, words, until when it stays
        self._tidy_at = 0.0

    # ---- what happens in Bridge ----

    def on_change(self) -> None:
        """Sessions came, went or changed state. `_agents` looks at them itself."""
        self._tidy()

    def on_record(self, session: Any, record: dict[str, Any]) -> None:
        chat = self._chat(session, before=record)
        chat.follow(record)
        handle = getattr(self, f"_on_{record['kind']}", None)
        if handle is not None:
            handle(chat, record, record["data"])
        self._tidy()

    def _tidy(self) -> None:
        """Forget who has left. No window may show the deck for days, and nothing may pile up."""
        now = self._clock()
        if now < self._tidy_at:
            return
        self._tidy_at = now + _TIDY_SECONDS
        here = {s.session_id for s in self._sessions()}
        self._chats = {n: chat for n, chat in self._chats.items() if n in here}
        for chat in self._chats.values():
            chat.steps = {n: step for n, step in chat.steps.items() if step.until is None or now <= step.until}
        self._outcomes = {n: o for n, o in self._outcomes.items() if now <= o[2] or n in here}
        self._asked = {n: call for n, call in self._asked.items() if call["lead"] in here}

    def _chat(self, session: Any, before: dict[str, Any] | None = None) -> _Chat:
        chat = self._chats.get(session.session_id)
        if chat is not None and chat.session is session:
            return chat
        chat = self._chats[session.session_id] = _Chat(session)
        records = [old for old in session.log.read() if before is None or old["seq"] < before["seq"]]  # from an earlier run of Bridge
        last_turn = max((n for n, old in enumerate(records) if old["kind"] == "user_message"), default=0)
        for old in records[last_turn:]:
            chat.follow(old)
        return chat

    def _on_state(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        if data.get("state") in ("starting", "stopped", "failed"):
            chat.steps.clear()  # whoever worked for it ended with the harness
        if data.get("state") == "starting":
            self._outcomes.pop(chat.session.session_id, None)  # a helper's chat that you opened again is a chat like any

    def _on_thinking(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._does(chat, record, "Thinking")

    def _on_text(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._does(chat, record, "Writing")

    def _does(self, chat: _Chat, record: dict[str, Any], doing: str) -> None:
        """What a chat, or the subagent the record belongs to, is doing now. Fifty pieces of one answer are one thing."""
        parent = record.get("parent_id")
        if parent is None:
            if chat.doing != doing:
                chat.doing, chat.seq = doing, record["seq"]
        elif parent in chat.steps and chat.steps[parent].until is None:
            chat.steps[parent].agent["doing"] = doing

    def _on_tool_started(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        given = data.get("input") if isinstance(data.get("input"), dict) else {}
        parent, name = record.get("parent_id"), data.get("name")
        if name == "SubagentHandback" and parent in chat.steps:
            chat.steps[parent].report = str(given.get("message") or "")
            return
        self._does(chat, record, say_step(data))
        command = str(given.get("command") or "") if data.get("shape") == "command" else ""
        turn = reviewer_of(command)
        if turn is None and name not in _SUBAGENT_TOOLS:
            return
        lead, session = f"s:{chat.session.session_id}", chat.session
        agent = {
            "id": f"t:{session.session_id}:{data.get('tool_id')}",
            "session": session.session_id,
            "folder": str(session.folder),
            "state": "working",
            "of": lead,
            "seq": record["seq"],
            "fresh": False,
            "round": "",
        }
        if turn is None:
            what = given.get("description") or given.get("subagent_type") or data.get("title")
            agent |= {"kind": "subagent", "harness": session.harness, "model": self._label(session.harness, given.get("model")), "title": one_line(what or "Subagent", MAX_DOING), "doing": "Reading its task"}
            brief, kind = given.get("prompt") or what or "", "task"
        else:
            stage, thread = str(int(turn["stage"])) if turn["stage"].isdigit() else turn["stage"], re.sub(r"^\d{4}-\d\d-\d\d-", "", turn["thread"]).replace("-", " ")
            role = turn.get("role") or "turn"
            agent |= {"kind": "reviewer", "harness": "codex", "model": self._label("codex", turn.get("model")) or about("codex").name, "title": one_line(f"Round table: {thread}", MAX_DOING), "doing": f"Writing its {role}", "round": stage}
            brief, kind = f"Stage {stage}: {role}", "turn"
        chat.steps[str(data.get("tool_id"))] = _Step(agent, agent["doing"])
        self._say(kind, lead, agent["id"], brief, chat, record)

    def _on_task_started(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        step = chat.steps.get(str(data.get("tool_id")))
        if step is not None and data.get("background"):
            step.in_background = True
            if step.until is not None:  # its own result came first, and said only that it goes on
                step.until = None
                step.agent |= {"state": "working", "doing": step.begins}

    def _on_tool_updated(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        step = chat.steps.get(str(data.get("tool_id")))
        if step is not None and not step.in_background and data.get("status") in ("done", "failed"):
            self._end_step(chat, step, record, str(data.get("output") or ""), data["status"])

    def _on_task_ended(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        step = chat.steps.get(str(data.get("tool_id")))
        if step is None:
            return
        output = str(data.get("report") or "")
        if step.agent["kind"] == "reviewer":
            try:
                with Path(str(data.get("output_file") or "")).open(encoding="utf-8", errors="replace") as file:
                    output = file.read(MAX_OUTPUT)
            except OSError:
                self._leave(step, "done", "Ended")
                self._say("turn", step.agent["id"], step.agent["of"], _UNKNOWN, chat, record)
                return
        how = {"completed": "done", "failed": "failed", "unknown": "unknown"}.get(str(data.get("status")), "stopped")
        self._end_step(chat, step, record, output, how)

    def _end_step(self, chat: _Chat, step: _Step, record: dict[str, Any], output: str, how: str) -> None:
        """`how`: "done", "failed", "stopped", or "unknown" when the harness did not say."""
        if step.until is not None:
            return
        if step.agent["kind"] == "reviewer":
            good, words = turn_result(output)
            kind, how = "turn", "done" if good else "failed"
        else:
            kind, words = "result", step.report or output.split("\n\n[Harness note", 1)[0]
            if "report was delivered to you as a message" in words:
                words = ""
            if words.strip():
                how = "failed" if how == "failed" else "done"  # its report is there, whatever else was said
            else:
                words = {"failed": "Failed", "stopped": "Stopped"}.get(how, _UNKNOWN)
        state, doing = {"done": ("done", "Ended" if words == _UNKNOWN else "Report sent"), "failed": ("failed", "Ended without a result"), "stopped": ("stopped", "Stopped")}.get(how, ("done", "Ended"))
        self._leave(step, state, doing)
        self._say(kind, step.agent["id"], step.agent["of"], words, chat, record)

    def _leave(self, step: _Step, state: str, doing: str) -> None:
        step.agent |= {"state": state, "doing": doing}
        step.until = self._clock() + STAYS_AFTER_RESULT

    def _on_request_opened(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        if chat.session.helper and chat.session.helper.get("open"):
            return  # Bridge refuses whatever a helper asks for
        number = str(data.get("request_id"))
        chat.asked[number] = self._say("ask", f"s:{chat.session.session_id}", YOU, chat.asks[number], chat, record)

    def _on_request_closed(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        message = chat.asked.pop(str(data.get("request_id")), None)
        if data.get("by") == "auto" and data.get("outcome") == "allowed":  # by the operator's own rules, at once: nobody was asked
            self._new = [m for m in self._new if m["id"] != message]
        if data.get("by") == "operator":
            words = _ANSWERS.get(str(data.get("outcome")), "Answered")
            self._say("answer", YOU, f"s:{chat.session.session_id}", words, chat, record)

    def _on_helper_call(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        helper = f"s:{data.get('helper_id')}"
        self._say("handover", f"s:{chat.session.session_id}", helper, data.get("task"), chat, record, {helper: data})
        self._asked[str(data.get("question"))] = {"lead": chat.session.session_id, **{k: data.get(k) for k in ("helper_id", "model_label", "harness")}}

    def _on_helper_report(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        call = self._asked.pop(str(data.get("question")), None)
        if call is None:
            return
        helper = f"s:{call.get('helper_id')}"
        self._came_to_an_end(str(call.get("helper_id")), data.get("outcome"), data.get("reason"))
        words = data.get("text") or data.get("reason") or "It wrote no report."
        self._say("report", helper, f"s:{chat.session.session_id}", words, chat, record, {helper: call})

    def _on_helper_review(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        """A second model reads what a helper changed, and its points go to that helper."""
        if not data.get("reviewer_id"):
            return  # it was never asked
        worker, reviewer = f"s:{data.get('helper_id')}", f"s:{data['reviewer_id']}"
        names = {worker: self._asked.get(str(data.get("question"))) or {}, reviewer: data}
        if data.get("state") == "reading":
            self._say("handover", worker, reviewer, "Review these changes", chat, record, names)
            return
        self._came_to_an_end(str(data["reviewer_id"]), data.get("state"), data.get("reason"))
        self._say("report", reviewer, worker, data.get("text") or data.get("reason") or "It wrote nothing.", chat, record, names)

    def _came_to_an_end(self, helper_id: str, how: Any, reason: Any) -> None:
        outcome = {"done": "done", "failed": "failed"}.get(str(how), "stopped")
        self._outcomes[helper_id] = (outcome, "Report sent" if outcome == "done" else one_line(reason or "Stopped", MAX_DOING), self._clock() + STAYS_AFTER_REPORT)

    def _on_turn_done(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        for step in chat.steps.values():
            if step.until is None and not step.in_background:
                self._leave(step, "stopped", "Stopped")

    # ---- the messages ----

    def _say(self, kind: str, from_: str, to: str, text: Any, chat: _Chat, record: dict[str, Any], helpers: dict[str, dict[str, Any]] | None = None) -> int:
        """Add a message to the list. Its number comes back. `helpers`: the helpers among the two, by id, with "model_label" and "harness"."""

        def _who(agent: str) -> tuple[str, str]:
            if agent == YOU:
                return "You", YOU
            session_id = chat.session.session_id
            if agent == f"s:{session_id}":
                name = self._label(chat.session.harness, chat.session.options.get("model")) if chat.session.helper else chat.session.title
                return one_line(name, 80), chat.session.harness
            if helpers is not None:
                helper = helpers.get(agent) or {}
                return one_line(short_label(str(helper.get("model_label") or "")) or "Helper", 80), str(helper.get("harness") or "")
            step = chat.steps.get(agent.rsplit(":", 1)[-1])
            if step is None:
                return "Subagent", chat.session.harness
            return one_line(step.agent["model"] if step.agent["kind"] == "reviewer" else step.agent["title"], 80), step.agent["harness"]

        self._number += 1
        (from_name, from_harness), (to_name, to_harness) = _who(from_), _who(to)
        self._new.append(
            {
                "id": self._number,
                "ts": record["ts"],
                "kind": kind,
                "from": from_,
                "to": to,
                "from_name": from_name,
                "to_name": to_name,
                "from_harness": from_harness,
                "to_harness": to_harness,
                "text": one_line(plain(text), MAX_TEXT),
                "session": chat.session.session_id,
                "seq": record["seq"],
            }
        )
        del self._new[:-KEEP_MESSAGES]
        return self._number

    # ---- the list ----

    def _label(self, harness: str, model: Any) -> str:
        return one_line(short_label(self._model_label(harness, str(model))), 80) if model else ""

    def _state(self, chat: _Chat, helpers: list[str]) -> tuple[str, str]:
        session = chat.session
        if _on_its_piece(session):
            if helpers:
                return "waiting", one_line(f"Waiting for {helpers[0]}", MAX_DOING)
            doing = {"starting": "Starting", "working": chat.doing, "waiting": chat.doing}.get(session.state, "Between two steps")
            return "working", doing
        if session.work_out and not helpers:  # Bridge looks at the folder before the helper starts
            helpers = [short_label(str(call["model_label"] or "")) or "its helper" for call in self._asked.values() if call["lead"] == session.session_id][-1:]
        outcome = self._outcomes.get(session.session_id)
        if outcome is not None and (session.state in ("stopped", "failed") or (session.state == "idle" and self._clock() <= outcome[2])):
            return outcome[0], outcome[1]
        if session.state == "waiting":
            first, more = next(iter(chat.asks.values()), "Needs your answer"), len(chat.asks) - 1
            return "needs_you", f"{first} (and {more} more)" if more > 0 else first
        if session.state == "failed":
            return "failed", chat.trouble or "Its harness has ended"
        if session.state == "starting":
            return "working", "Starting"
        if session.state == "working":
            return "working", chat.doing
        cut_off = chat.at_work or chat.ended != "normal"
        if cut_off and chat.trouble:
            return "failed", chat.trouble
        waits = helpers[0] if len(helpers) == 1 else f"{len(helpers)} helpers" if helpers else waits_for(session.background.values(), self._clock())
        if waits:
            return "waiting", one_line(f"Waiting for {waits}", MAX_DOING)
        if not chat.sent:
            return "new", "Nothing sent yet"
        if cut_off:
            return "stopped", "Stopped early"
        return "done", "Done. Waiting for your next message"

    def _shown(self, chat: _Chat, now: float) -> bool:
        state = chat.session.state
        if _on_its_piece(chat.session):
            return True
        if state == "failed":
            chat.failed_at = chat.failed_at or now
        else:
            chat.failed_at = None
        outcome = self._outcomes.get(chat.session.session_id)
        if outcome is not None and state in ("stopped", "failed"):
            return now <= outcome[2]
        return state != "stopped" and (chat.failed_at is None or now - chat.failed_at <= STAYS_AFTER_FAILURE)

    def _agents(self, sessions: list[Any]) -> dict[str, dict[str, Any]]:
        now = self._clock()
        open_helpers: dict[str, list[str]] = {}  # by who waits for them
        for s in sessions:
            if _on_its_piece(s):
                open_helpers.setdefault(str(s.helper.get("reviews") or s.helper.get("lead")), []).append(short_label(str(s.helper.get("label") or "")) or "its helper")

        agents: dict[str, dict[str, Any]] = {}
        for session in sorted(sessions, key=lambda s: (s.created_at or 0.0, s.session_id)):
            if session.state == "stopped" and session.session_id not in self._chats and not _on_its_piece(session):
                continue  # its log is not read for nothing
            chat = self._chat(session)
            if not self._shown(chat, now):
                continue
            state, doing = self._state(chat, open_helpers.get(session.session_id, []))
            helper = session.helper
            model = short_label((helper or {}).get("label") or "") or self._label(session.harness, session.options.get("model"))
            agents[f"s:{session.session_id}"] = {
                "id": f"s:{session.session_id}",
                "kind": "chat" if helper is None else "helper",
                "session": session.session_id,
                "folder": str(session.folder),
                "harness": session.harness,
                "model": model,
                "title": one_line(session.title, MAX_DOING) if helper is None else model,
                "state": state,
                "doing": doing,
                "of": None if helper is None else f"s:{helper.get('lead')}",
                "seq": chat.seq,
                "fresh": bool(session.unseen_done) and state == "done" and helper is None,
                "round": "",
            }
            for step in chat.steps.values():
                if step.until is None or now <= step.until:
                    agents[step.agent["id"]] = dict(step.agent)

        since = {}
        for number, agent in agents.items():
            was = self._since.get(number)
            since[number] = was if was is not None and was[0] == agent["state"] else (agent["state"], now)
            agent["since"] = since[number][1]
        self._since = since
        return agents

    def next_due(self) -> float | None:
        """When somebody leaves the list or stops waiting by themselves, if nothing happens before."""
        now = self._clock()
        due = [step.until for chat in self._chats.values() for step in chat.steps.values() if step.until is not None]
        due += [until for _state, _words, until in self._outcomes.values()]
        due += [chat.failed_at + STAYS_AFTER_FAILURE for chat in self._chats.values() if chat.failed_at is not None]
        due += [float(task.get("ts") or now) + WAIT_SECONDS for chat in self._chats.values() for task in chat.session.background.values() if task.get("background")]
        return min((d for d in due if d >= now), default=None)

    def take_changes(self) -> dict[str, Any] | None:
        """What is new since the last call, with the next number. None when nothing is."""
        sessions = list(self._sessions())
        here = {s.session_id for s in sessions}
        agents = self._agents(sessions)
        changed = [agent for number, agent in agents.items() if self._sent.get(number) != agent]
        gone = [number for number in self._sent if number not in agents]
        messages, self._new = [m for m in self._new if m["session"] in here], []
        forgotten = sorted({m["session"] for m in self._messages} - here)  # their chats were deleted, so a click would lead nowhere
        if not (changed or gone or messages or forgotten):
            return None
        self._sent, self._seq = agents, self._seq + 1
        self._messages = [m for m in [*self._messages, *messages] if m["session"] in here][-KEEP_MESSAGES:]
        return {"seq": self._seq, "full": False, "agents": changed, "gone": gone, "messages": messages, "forgotten": forgotten}

    def snapshot(self) -> dict[str, Any]:
        """Everything the changes so far add up to."""
        return {"seq": self._seq, "full": True, "agents": list(self._sent.values()), "messages": list(self._messages)}
