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

from bridge.background import reviewer_of, waits_for

YOU = "you"
STAYS_AFTER_REPORT = 60.0  # a helper, so that its report has a sender
STAYS_AFTER_RESULT = 8.0  # a subagent or reviewer
STAYS_AFTER_FAILURE = 1800.0  # a chat whose harness died
KEEP_MESSAGES = 60
MAX_TEXT = 300
MAX_DOING = 120
MAX_OUTPUT = 1_000_000  # characters of a command's output file that are read

_SUBAGENT_TOOLS = frozenset({"Agent", "Task", "task", "agent"})
_ANSWERS = {"allowed": "Allowed", "denied": "Denied", "answered": "Answered", "approved": "Approved"}


def one_line(text: Any, limit: int) -> str:
    said = " ".join(str(text or "")[: limit * 8].split())
    return said if len(said) <= limit else f"{said[: limit - 1].rstrip()}…"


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
        return one_line(f"Waiting for {title[4:]}" if title.startswith("Ask ") else "Waiting for its helper", MAX_DOING)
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


def turn_result(text: str) -> tuple[bool, str]:
    """What the round-table driver printed: whether a turn was handed in, and how to say it."""
    said: Any = None
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            said = json.loads(text[start : end + 1])
        except ValueError:
            said = None
    if not isinstance(said, dict) or said.get("ok") is not True:
        why = one_line(said.get("error"), 200) if isinstance(said, dict) else ""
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
        return one_line(f"Wants to ask {(tool.get('raw') or {}).get('model_label') or 'another model'}", MAX_DOING)
    if tool.get("command"):
        return one_line(f"Wants to run: {tool['command']}", MAX_DOING)
    if tool.get("path"):
        return one_line(f"Wants to {'read' if tool.get('shape') == 'read' else 'edit'}: {_file(tool)}", MAX_DOING)
    return one_line(f"Wants to use {tool.get('name') or 'a tool'}", MAX_DOING)


@dataclass
class _Step:
    """A subagent or a round-table reviewer: a step of a chat that is an agent itself."""

    agent: dict[str, Any]
    command: str = ""
    in_background: bool = False
    report: str = ""
    until: float | None = None  # it has ended, and leaves the list then


@dataclass
class _Chat:
    session: Any
    sent: bool = False
    ended: str = "normal"
    doing: str = "Working"
    wants: str = ""
    trouble: str = ""
    seq: int = 0
    steps: dict[str, _Step] = field(default_factory=dict)  # by tool id
    failed_at: float | None = None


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

    # ---- what happens in Bridge ----

    def on_change(self) -> None:
        """Sessions came, went or changed state. Nothing to keep: `_agents` looks at them itself."""

    def on_record(self, session: Any, record: dict[str, Any]) -> None:
        chat = self._chat(session, before=record)
        handle = getattr(self, f"_on_{record['kind']}", None)
        if handle is not None:
            handle(chat, record, record["data"])

    def _chat(self, session: Any, before: dict[str, Any] | None = None) -> _Chat:
        chat = self._chats.get(session.session_id)
        if chat is not None and chat.session is session:
            return chat
        chat = self._chats[session.session_id] = _Chat(session)
        for old in reversed(session.log.read()):  # a chat from an earlier run of Bridge
            if before is not None and old["seq"] >= before["seq"]:
                continue
            if old["kind"] == "turn_done":
                chat.sent, chat.ended, chat.seq = True, str(old["data"].get("ended") or "normal"), old["seq"]
                break
        return chat

    def _on_user_message(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        chat.sent, chat.seq = True, record["seq"]
        chat.doing = "Reading the brief" if data.get("origin") == "lead" else "Reading your message"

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
            agent |= {"kind": "reviewer", "harness": "codex", "model": self._label("codex", turn.get("model")) or "Codex", "title": one_line(f"Round table: {thread}", MAX_DOING), "doing": f"Writing its {role}", "round": stage}
            brief, kind = f"Stage {stage}: {role}", "turn"
        chat.steps[str(data.get("tool_id"))] = _Step(agent, command)
        self._say(kind, lead, agent["id"], brief, chat, record)

    def _on_task_started(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        step = chat.steps.get(str(data.get("tool_id")))
        if step is not None and data.get("background"):
            step.in_background = True

    def _on_tool_updated(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        step = chat.steps.get(str(data.get("tool_id")))
        if step is not None and not step.in_background and data.get("status") in ("done", "failed"):
            self._end_step(chat, step, record, str(data.get("output") or ""), data["status"] == "done")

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
                self._say("turn", step.agent["id"], step.agent["of"], "Ended. What it said is not known.", chat, record)
                return
        self._end_step(chat, step, record, output, data.get("status") == "completed")

    def _end_step(self, chat: _Chat, step: _Step, record: dict[str, Any], output: str, good: bool) -> None:
        if step.until is not None:
            return
        if step.agent["kind"] == "reviewer":
            good, words = turn_result(output)
            kind = "turn"
        else:
            kind, words = "result", step.report or output.split("\n\n[Harness note", 1)[0]
            if not words.strip() or "report was delivered to you as a message" in words:
                words = "Ended. What it said is not known." if good else "Failed"
        self._leave(step, "done" if good else "failed", "Report sent" if good else "Ended without a result")
        self._say(kind, step.agent["id"], step.agent["of"], words, chat, record)

    def _leave(self, step: _Step, state: str, doing: str) -> None:
        step.agent |= {"state": state, "doing": doing}
        step.until = self._clock() + STAYS_AFTER_RESULT

    def _on_request_opened(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        chat.wants, chat.seq = _wants(data), record["seq"]
        self._say("ask", f"s:{chat.session.session_id}", YOU, chat.wants, chat, record)

    def _on_request_closed(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        if data.get("by") == "operator":
            words = _ANSWERS.get(str(data.get("outcome")), "Answered")
            self._say("answer", YOU, f"s:{chat.session.session_id}", words, chat, record)

    def _on_helper_call(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._say("handover", f"s:{chat.session.session_id}", f"s:{data.get('helper_id')}", data.get("task"), chat, record, {"name": data.get("model_label"), "harness": data.get("harness")})
        self._asked[str(data.get("question"))] = data

    def _on_helper_report(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        call = self._asked.pop(str(data.get("question")), None)
        if call is None:
            return
        helper_id = str(call.get("helper_id"))
        outcome = {"done": "done", "failed": "failed"}.get(str(data.get("outcome")), "stopped")
        reason = one_line(data.get("reason") or "Stopped", MAX_DOING)
        self._outcomes[helper_id] = (outcome, "Report sent" if outcome == "done" else reason, self._clock() + STAYS_AFTER_REPORT)
        words = data.get("text") or data.get("reason") or "It wrote no report."
        self._say("report", f"s:{helper_id}", f"s:{chat.session.session_id}", words, chat, record, {"name": call.get("model_label"), "harness": call.get("harness")})

    def _on_error(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        chat.trouble = one_line(data.get("message"), MAX_DOING)

    def _on_turn_done(self, chat: _Chat, record: dict[str, Any], data: dict[str, Any]) -> None:
        chat.sent, chat.ended = True, str(data.get("ended") or "normal")
        for step in chat.steps.values():
            if step.until is None and not step.in_background:
                self._leave(step, "stopped", "Stopped")

    # ---- the messages ----

    def _say(self, kind: str, from_: str, to: str, text: Any, chat: _Chat, record: dict[str, Any], helper: dict[str, Any] | None = None) -> None:
        def _who(agent: str) -> tuple[str, str]:
            if agent == YOU:
                return "You", YOU
            session_id = chat.session.session_id
            if agent == f"s:{session_id}":
                name = self._label(chat.session.harness, chat.session.options.get("model")) if chat.session.helper else chat.session.title
                return one_line(name, 80), chat.session.harness
            if helper is not None:
                return one_line(short_label(str(helper.get("name") or "")) or "Helper", 80), str(helper.get("harness") or "")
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
                "text": one_line(text, MAX_TEXT),
                "session": chat.session.session_id,
                "seq": record["seq"],
            }
        )
        del self._new[:-KEEP_MESSAGES]

    # ---- the list ----

    def _label(self, harness: str, model: Any) -> str:
        return one_line(short_label(self._model_label(harness, str(model))), 80) if model else ""

    def _state(self, chat: _Chat, helpers: list[str]) -> tuple[str, str]:
        session = chat.session
        outcome = self._outcomes.get(session.session_id)
        if outcome is not None and (session.state in ("stopped", "failed") or (session.state == "idle" and self._clock() <= outcome[2])):
            return outcome[0], outcome[1]
        if session.state == "waiting":
            return "needs_you", chat.wants or "Needs your answer"
        if session.state == "failed":
            return "failed", chat.trouble or "Its harness has ended"
        if session.state == "starting":
            return "working", "Starting"
        if session.state == "working":
            return "working", chat.doing
        waits = helpers[0] if len(helpers) == 1 else f"{len(helpers)} helpers" if helpers else waits_for(session.background.values(), self._clock())
        if waits:
            return "waiting", one_line(f"Waiting for {waits}", MAX_DOING)
        if not chat.sent:
            return "new", "Nothing sent yet"
        if chat.ended == "interrupted":
            return "stopped", "Stopped early"
        return "done", "Done. Waiting for your next message"

    def _shown(self, chat: _Chat, now: float) -> bool:
        state = chat.session.state
        if state == "failed":
            chat.failed_at = chat.failed_at or now
        else:
            chat.failed_at = None
        outcome = self._outcomes.get(chat.session.session_id)
        if outcome is not None and state in ("stopped", "failed"):
            return now <= outcome[2]
        return state != "stopped" and (chat.failed_at is None or now - chat.failed_at <= STAYS_AFTER_FAILURE)

    def _agents(self) -> dict[str, dict[str, Any]]:
        now, sessions = self._clock(), list(self._sessions())
        for gone in self._chats.keys() - {s.session_id for s in sessions}:
            del self._chats[gone]
        self._outcomes = {n: o for n, o in self._outcomes.items() if now <= o[2] or n in self._chats}
        open_helpers: dict[str, list[str]] = {}
        for s in sessions:
            if s.helper and s.helper.get("open") and s.state not in ("stopped", "failed"):
                open_helpers.setdefault(str(s.helper.get("lead")), []).append(short_label(str(s.helper.get("label") or "")) or "its helper")

        agents: dict[str, dict[str, Any]] = {}
        for session in sorted(sessions, key=lambda s: (s.created_at or 0.0, s.session_id)):
            if session.state == "stopped" and session.session_id not in self._chats:
                continue  # its log is not read for nothing
            chat = self._chat(session)
            if session.state in ("stopped", "failed", "starting"):
                chat.steps.clear()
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
            for tool_id, step in list(chat.steps.items()):
                if step.until is not None and now > step.until:
                    del chat.steps[tool_id]
                else:
                    agents[step.agent["id"]] = dict(step.agent)

        since = {}
        for number, agent in agents.items():
            was = self._since.get(number)
            since[number] = was if was is not None and was[0] == agent["state"] else (agent["state"], now)
            agent["since"] = since[number][1]
        self._since = since
        return agents

    def next_due(self) -> float | None:
        """When somebody leaves the list by themselves, if nothing happens before."""
        now = self._clock()
        due = [step.until for chat in self._chats.values() for step in chat.steps.values() if step.until is not None]
        due += [until for _state, _words, until in self._outcomes.values()]
        due += [chat.failed_at + STAYS_AFTER_FAILURE for chat in self._chats.values() if chat.failed_at is not None]
        return min((d for d in due if d >= now), default=None)

    def take_changes(self) -> dict[str, Any] | None:
        """What is new since the last call, with the next number. None when nothing is."""
        agents = self._agents()
        changed = [agent for number, agent in agents.items() if self._sent.get(number) != agent]
        gone = [number for number in self._sent if number not in agents]
        messages, self._new = self._new, []
        if not (changed or gone or messages):
            return None
        self._sent, self._seq = agents, self._seq + 1
        self._messages = [*self._messages, *messages][-KEEP_MESSAGES:]
        return {"seq": self._seq, "full": False, "agents": changed, "gone": gone, "messages": messages}

    def snapshot(self) -> dict[str, Any]:
        """Everything the changes so far add up to."""
        return {"seq": self._seq, "full": True, "agents": list(self._sent.values()), "messages": list(self._messages)}
