"""Who is at work and what they hand each other (ON-039)."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bridge import deck
from bridge.deck import DeckFeed, say_step, turn_result

NAMES = {("claude", "opus"): "Opus 5.6", ("vibe", "glm-5-3"): "GLM 5.3", ("codex", "gpt-6.3-astra"): "GPT-6.3 Astra"}
DRIVER = "python ~/.claude/skills/round-table/rt-codex.py --thread 2026-12-23-backup-design --stage 02 --role review --model gpt-6.3-astra --task-file t.md"


class Chat(SimpleNamespace):
    """As much of a session as the feed looks at."""

    def __init__(self, sid: str, world: World, **given: Any) -> None:
        self._records: list[dict[str, Any]] = list(given.pop("old", []))
        self.world = world
        base = {"session_id": sid, "folder": Path("C:/dev/harbor"), "harness": "claude", "title": f"Chat {sid}", "state": "idle", "options": {"model": "opus"}, "helper": None, "work_out": False, "unseen_done": False, "background": {}, "created_at": 1.0}
        super().__init__(**{**base, **given})
        self.log = SimpleNamespace(read=lambda: list(self._records))

    def rec(self, what: str, parent: str | None = None, /, **data: Any) -> dict[str, Any]:
        record = {"seq": len(self._records) + 1, "ts": self.world.now, "kind": what, "data": data, "turn_id": "t", "parent_id": parent}
        self._records.append(record)
        self.world.feed.on_record(self, record)
        return record

    def turn(self) -> Chat:
        self.rec("user_message", blocks=[{"type": "text", "text": "go"}], origin="operator")
        self.state = "working"
        return self

    def done(self, ended: str = "normal", fresh: bool = True) -> None:
        self.unseen_done = fresh
        self.rec("turn_done", ended=ended)
        self.goes("idle")

    def goes(self, *states: str) -> None:
        """Bridge writes every state into the log."""
        for state in states:
            self.state = state
            self.rec("state", state=state, incarnation=1)

    def step(self, tool_id: str, name: str, parent: str | None = None, **input_: Any) -> None:
        shape = "command" if name == "Bash" else "read" if name == "Read" else "other"
        self.rec("tool_started", parent, tool_id=tool_id, name=name, title=name, shape=shape, input=input_)


class World:
    def __init__(self) -> None:
        self.now = 1000.0
        self.chats: list[Chat] = []
        self.feed = DeckFeed(lambda: list(self.chats), lambda h, m: NAMES.get((h, m), m), clock=lambda: self.now)

    def chat(self, sid: str = "a", **given: Any) -> Chat:
        chat = Chat(sid, self, **given)
        self.chats.append(chat)
        return chat

    def agents(self) -> dict[str, dict[str, Any]]:
        self.feed.take_changes()
        return {a["id"]: a for a in self.feed.snapshot()["agents"]}

    def one(self, agent: str = "s:a") -> tuple[str, str]:
        found = self.agents()[agent]
        return found["state"], found["doing"]

    def messages(self) -> list[tuple[str, str, str, str]]:
        self.feed.take_changes()
        return [(m["kind"], m["from"], m["to"], m["text"]) for m in self.feed.snapshot()["messages"]]


@pytest.fixture
def w() -> World:
    return World()


# ---- states ----


def test_a_chat_from_its_first_message_to_its_end(w):
    a = w.chat()
    assert w.one() == ("new", "Nothing sent yet")
    a.turn()
    assert w.one() == ("working", "Reading your message")
    a.rec("thinking", text="hm")
    assert w.one()[1] == "Thinking"
    a.step("t1", "Read", file_path="C:\\dev\\harbor\\parser.py")
    assert w.one() == ("working", "Reading parser.py")
    a.rec("text", text="So")
    assert w.one()[1] == "Writing"
    a.done()
    agent = w.agents()["s:a"]
    assert (agent["state"], agent["fresh"]) == ("done", True)
    a.unseen_done = False
    w.feed.on_change()
    assert w.agents()["s:a"]["fresh"] is False
    assert {k: agent[k] for k in ("kind", "session", "folder", "harness", "model", "title", "of")} == {
        "kind": "chat", "session": "a", "folder": str(Path("C:/dev/harbor")), "harness": "claude", "model": "Opus 5.6", "title": "Chat a", "of": None,
    }


@pytest.mark.parametrize(("origin", "says"), [("operator", "Reading your message"), ("blueprint", "Reading your message"), ("lead", "Reading the brief"), ("report", "Reading the report")])
def test_whose_message_a_chat_reads(w, origin, says):
    a = w.chat()
    a.rec("user_message", blocks=[{"type": "text", "text": "go"}], origin=origin)
    a.state = "working"
    assert w.one() == ("working", says)


def test_needs_you_and_the_answer(w):
    a = w.chat().turn()
    a.state = "waiting"
    a.rec("request_opened", request_id="r1", kind="permission", tool={"name": "Bash", "shape": "command", "command": "git push origin main"})
    assert w.one() == ("needs_you", "Wants to run: git push origin main")
    a.state = "working"
    a.rec("request_closed", request_id="r1", outcome="allowed", by="operator")
    assert w.one()[0] == "working"
    assert w.messages() == [("ask", "s:a", "you", "Wants to run: git push origin main"), ("answer", "you", "s:a", "Allowed")]


@pytest.mark.parametrize(
    ("request_", "text"),
    [
        ({"kind": "permission", "tool": {"name": "Write", "shape": "edit", "path": "C:\\x\\a.py"}}, "Wants to edit: a.py"),
        ({"kind": "permission", "tool": {"name": "Helper", "shape": "helper", "raw": {"model_label": "GLM 5.3"}}}, "Wants to ask GLM 5.3"),
        ({"kind": "permission", "tool": {"name": "Helper", "shape": "helper", "raw": {"model_label": "GLM 5.3", "look_in": "work"}}}, "Wants to give work to GLM 5.3"),
        ({"kind": "permission", "tool": {"name": "Helper", "shape": "helper", "raw": {"model_label": "GLM 5.3", "look_in": "work", "for_chat": True}}}, "Wants GLM 5.3 to do the coding work"),
        ({"kind": "permission", "tool": {"name": "WebFetch", "shape": "other"}}, "Wants to use WebFetch"),
        ({"kind": "question", "questions": [{"question": "Which one?"}, {"question": "And why?"}]}, "Asks: Which one?"),
        ({"kind": "plan", "plan": "# Do it"}, "Has a plan for you to approve"),
    ],
)
def test_what_a_chat_needs(w, request_, text):
    a = w.chat().turn()
    a.state = "waiting"
    a.rec("request_opened", request_id="r", **request_)
    assert w.one() == ("needs_you", text)


def test_a_card_that_goes_away_by_itself_is_no_answer(w):
    a = w.chat().turn()
    a.rec("request_opened", request_id="r", kind="question", questions=[{"question": "Which?"}])
    a.rec("request_closed", request_id="r", outcome="lost", by="auto")
    assert [m[0] for m in w.messages()] == ["ask"]


def _asks(chat: Chat, number: str, command: str) -> None:
    chat.rec("request_opened", request_id=number, kind="permission", tool={"name": "Bash", "shape": "command", "command": command})


def test_with_two_cards_the_plate_names_one_that_is_open(w):
    a = w.chat().turn()
    a.goes("waiting")
    _asks(a, "1", "git push")
    _asks(a, "2", "rm -r build")
    assert w.one() == ("needs_you", "Wants to run: git push (and 1 more)")
    a.rec("request_closed", request_id="2", outcome="denied", by="operator")
    assert w.one() == ("needs_you", "Wants to run: git push")
    a.rec("request_closed", request_id="1", outcome="rejected", by="operator")
    a.goes("working")
    assert [m[3] for m in w.messages()] == ["Wants to run: git push", "Wants to run: rm -r build", "Denied", "Sent back"]


def test_what_bridge_answers_itself_never_needed_you(w):
    a = w.chat().turn()
    _asks(a, "1", "git status")
    a.rec("request_closed", request_id="1", outcome="allowed", by="auto", rule="git status")  # by the operator's own rules
    h = _helper(w, a)
    _asks(h, "2", "git push")
    h.rec("request_closed", request_id="2", outcome="denied", by="auto")
    assert [m[0] for m in w.messages()] == ["handover"]


def test_ends_that_are_not_done(w):
    a, b = w.chat("a").turn(), w.chat("b").turn()
    a.done("interrupted")
    assert w.one("s:a") == ("stopped", "Stopped early")
    b.rec("error", message="The harness has died.\nTraceback …")
    b.state = "failed"
    b.rec("turn_done", ended="failed")
    assert w.one("s:b") == ("failed", "The harness has died. Traceback …")


def test_a_turn_the_service_refused_has_failed(w):
    """Vibe and Codex end such a turn as interrupted, right after the error."""
    a = w.chat().turn()
    a.rec("error", message="Your plan's limit is used up.")
    a.done("interrupted")
    assert w.one() == ("failed", "Your plan's limit is used up.")
    a.turn()
    a.rec("error", message="A tool could not be loaded.")
    a.rec("text", text="I will go on without it.")
    a.done("interrupted")
    assert w.one() == ("stopped", "Stopped early")  # by you: the error was not what ended it
    a.turn()
    a.rec("error", message="A tool could not be loaded.")
    a.done()
    assert w.one()[0] == "done"


def test_a_message_that_could_not_be_sent(w):
    a = w.chat()
    a.turn()
    a.rec("error", message="The connection is gone.")  # and no end of a turn
    a.goes("idle")
    assert w.one() == ("failed", "The connection is gone.")
    a.turn()
    a.done()
    assert w.one()[0] == "done"


def test_a_turn_that_was_cut_off_is_neither_new_nor_done(w):
    a = w.chat().turn()
    a.goes("stopped", "starting", "idle")  # Stop, then Resume
    assert w.one() == ("stopped", "Stopped early")
    a.turn()
    a.rec("error", message="It exited unexpectedly.")
    a.rec("turn_done", ended="failed")
    a.goes("failed")
    assert w.one() == ("failed", "It exited unexpectedly.")
    a.goes("starting", "idle")
    assert w.one() == ("stopped", "Stopped early")
    said = {"seq": 1, "ts": 1.0, "kind": "user_message", "data": {}, "turn_id": "t", "parent_id": None}
    w.chat("b", old=[said])  # Bridge was closed in the middle of its first turn
    assert w.one("s:b") == ("stopped", "Stopped early")
    w.chat("c", old=[{**said, "kind": "turn_done", "data": {"ended": "normal"}}, {**said, "seq": 2}, {**said, "seq": 3, "kind": "error", "data": {"message": "No room"}}, {**said, "seq": 4, "kind": "turn_done", "data": {"ended": "interrupted"}}])
    assert w.one("s:c") == ("failed", "No room")


def test_a_stopped_chat_is_not_shown(w):
    a = w.chat().turn()
    assert "s:a" in w.agents()
    a.state = "stopped"
    w.feed.on_change()
    assert w.agents() == {}


def test_a_chat_resumed_from_an_old_log_is_not_new(w):
    old = [{"seq": 1, "ts": 1.0, "kind": "user_message", "data": {}, "turn_id": "t", "parent_id": None}, {"seq": 2, "ts": 2.0, "kind": "turn_done", "data": {"ended": "interrupted"}, "turn_id": "t", "parent_id": None}]
    w.chat("a", old=old)
    w.chat("b", old=[*old, {"seq": 3, "ts": 3.0, "kind": "turn_done", "data": {"ended": "normal"}, "turn_id": "t", "parent_id": None}])
    assert (w.one("s:a")[0], w.one("s:b")[0]) == ("stopped", "done")


def test_background_work_makes_a_chat_wait(w):
    a = w.chat().turn()
    a.background = {"b1": {"what": "command", "background": True, "command": "pytest -q", "ts": w.now}}
    a.done()
    assert w.one() == ("waiting", "Waiting for a command")
    a.background = {}
    w.feed.on_change()
    assert w.one()[0] == "done"


def test_the_wait_ends_after_an_hour_by_itself(w):
    a = w.chat().turn()
    a.background = {"b1": {"what": "command", "background": True, "command": "python train.py", "ts": w.now}}
    a.done()
    assert w.one()[0] == "waiting"
    w.now = w.feed.next_due() + 0.05  # when the windows are told again
    assert w.one()[0] == "done" and w.feed.next_due() is None


# ---- helpers ----


def _helper(w: World, a: Chat) -> Chat:
    h = w.chat("h", harness="vibe", options={"model": "glm-5-3"}, title="Look at it", state="working", helper={"question": "q", "lead": "a", "open": True, "kind": "folder", "label": "GLM 5.3"})
    a.rec("helper_call", question="q", helper_id="h", harness="vibe", model_label="GLM 5.3", task="Look at docs/plan.md.\nSay what is missing.")
    return h


def test_a_helper_from_hand_over_to_report(w):
    a = w.chat().turn()
    a.step("t1", "Helper", task="x")
    a._records[-1]["data"]["title"] = "Ask GLM 5.3"
    w.feed.on_record(a, a._records[-1])
    h = _helper(w, a)
    h.rec("user_message", blocks=[], origin="lead")
    assert w.one() == ("working", "Waiting for GLM 5.3")
    helper = w.agents()["s:h"]
    assert (helper["kind"], helper["of"], helper["state"], helper["model"], helper["doing"]) == ("helper", "s:a", "working", "GLM 5.3", "Reading the brief")
    h.step("r", "Read", file_path="docs/plan.md")
    assert w.one("s:h")[1] == "Reading plan.md"

    h.state, h.helper = "stopped", {**h.helper, "open": False}
    a.rec("helper_report", question="q", outcome="done", text="Two things are missing.", reason=None)
    assert w.one("s:h") == ("done", "Report sent")
    assert w.messages() == [("handover", "s:a", "s:h", "Look at docs/plan.md. Say what is missing."), ("report", "s:h", "s:a", "Two things are missing.")]
    w.now += deck.STAYS_AFTER_REPORT - 1
    assert "s:h" in w.agents() and w.feed.next_due() == pytest.approx(w.now + 1)
    w.now += 2
    assert "s:h" not in w.agents() and w.feed.next_due() is None


def test_a_helper_on_its_piece_is_at_work_whatever_its_session_does(w):
    """Before its first message, between two rounds, and while Bridge puts it away and looks at what it changed."""
    a = w.chat().turn()
    a.done()
    assert w.one() == ("done", "Done. Waiting for your next message")
    a.work_out = True  # allowed, and Bridge looks at the folder first: there is no helper yet
    a.rec("helper_call", question="q", helper_id="h", harness="vibe", model_label="Mistral/GLM 5.3", task="Do it.", kind="work")
    assert w.one() == ("waiting", "Waiting for GLM 5.3") and w.agents()["s:a"]["fresh"] is False
    h = w.chat("h", harness="vibe", options={"model": "glm-5-3"}, state="starting", helper={"question": "q", "lead": "a", "open": True, "kind": "work", "label": "GLM 5.3"})
    assert w.one("s:h") == ("working", "Starting")
    for state in ("idle", "stopped", "failed"):
        h.goes(state)
        assert (w.one("s:h"), w.one()) == (("working", "Between two steps"), ("waiting", "Waiting for GLM 5.3")), state
    h.helper = {**h.helper, "open": False}
    a.work_out = False
    a.rec("helper_report", question="q", outcome="done", text="Done.", reason=None)
    assert w.one("s:h") == ("done", "Report sent") and w.one()[0] == "done"

    a.work_out = True  # the same helper gets the next piece, and its last report is a thing of the past
    a.rec("helper_call", question="r", helper_id="h", harness="vibe", model_label="GLM 5.3", task="More.", kind="work")
    h.helper = {**h.helper, "open": True, "question": "r"}
    w.feed.on_change()
    assert w.one("s:h") == ("working", "Between two steps") and w.one() == ("waiting", "Waiting for GLM 5.3")


def test_a_helper_that_failed_or_was_stopped(w):
    a = w.chat().turn()
    h = _helper(w, a)
    h.state, h.helper = "failed", {**h.helper, "open": False}
    a.rec("helper_report", question="q", outcome="failed", text="", reason="Your plan is used up.")
    assert w.one("s:h") == ("failed", "Your plan is used up.")
    assert w.messages()[-1] == ("report", "s:h", "s:a", "Your plan is used up.")


def test_a_helper_opened_again_that_dies_is_shown(w):
    a = w.chat().turn()
    h = _helper(w, a)
    h.helper = {**h.helper, "open": False}
    a.rec("helper_report", question="q", outcome="done", text="x", reason=None)
    h.goes("stopped")
    w.now += deck.STAYS_AFTER_REPORT + 5
    assert "s:h" not in w.agents()
    h.goes("starting", "idle")
    h.turn()
    h.rec("error", message="It has died.")
    h.goes("failed")
    assert w.one("s:h") == ("failed", "It has died.")


def test_a_chat_whose_turn_ended_before_its_helper(w):
    a = w.chat().turn()
    _helper(w, a)
    a.done()
    assert w.one() == ("waiting", "Waiting for GLM 5.3")


# ---- subagents ----


def test_a_subagent_in_the_foreground(w):
    a = w.chat().turn()
    a.step("t1", "Agent", description="Count the files", subagent_type="Explore", model="haiku", prompt="How many?")
    agent = w.agents()["t:a:t1"]
    assert (agent["kind"], agent["of"], agent["state"], agent["title"], agent["session"], agent["harness"]) == ("subagent", "s:a", "working", "Count the files", "a", "claude")
    assert w.one() == ("working", "Waiting for a subagent: Count the files")
    a.step("t2", "Read", parent="t1", file_path="x/a.txt")
    assert w.one("t:a:t1")[1] == "Reading a.txt" and w.one()[1].startswith("Waiting for a subagent")
    a.rec("tool_updated", tool_id="t1", status="done", output="There are 20.")
    assert w.one("t:a:t1")[0] == "done"
    assert w.messages() == [("task", "s:a", "t:a:t1", "How many?"), ("result", "t:a:t1", "s:a", "There are 20.")]
    w.now += deck.STAYS_AFTER_RESULT + 1
    assert "t:a:t1" not in w.agents()


def test_a_subagent_in_the_background_ends_with_its_task(w):
    a = w.chat().turn()
    a.step("t1", "Agent", description="Count the files", prompt="How many?")
    a.rec("task_started", task_id="k", tool_id="t1", what="agent", description="Count the files", background=True)
    a.rec("tool_updated", tool_id="t1", status="done", output="Async agent launched successfully. (This tool result is internal …)")
    assert w.one("t:a:t1")[0] == "working"
    a.step("t2", "SubagentHandback", parent="t1", message="20")
    a.rec("task_ended", task_id="k", tool_id="t1", what="agent", status="completed", summary="delivered", report="", output_file="")
    assert w.one("t:a:t1")[0] == "done" and w.messages()[-1] == ("result", "t:a:t1", "s:a", "20")


@pytest.mark.parametrize(
    ("status", "report", "state", "says"),
    [
        ("completed", "20", "done", "20"),
        ("completed", "", "done", "Ended. What it said is not known."),
        ("unknown", "", "done", "Ended. What it said is not known."),
        ("unknown", "20", "done", "20"),
        ("killed", "", "stopped", "Stopped"),
        ("killed", "20 so far", "done", "20 so far"),
        ("failed", "", "failed", "Failed"),
    ],
)
def test_how_a_subagent_in_the_background_can_end(w, status, report, state, says):
    a = w.chat().turn()
    a.step("t1", "Agent", description="Count the files")
    a.rec("task_started", task_id="k", tool_id="t1", what="agent", background=True)
    a.rec("task_ended", task_id="k", tool_id="t1", what="agent", status=status, summary="", report=report, output_file="")
    assert w.one("t:a:t1")[0] == state and w.messages()[-1][3] == says


@pytest.mark.parametrize("how", [("stopped", "starting", "idle"), ("failed", "starting", "idle"), ("starting", "idle")])
def test_whoever_worked_for_a_chat_ends_with_its_harness(w, how):
    """Also when no window showed the deck meanwhile."""
    a = w.chat().turn()
    a.step("t1", "Agent", description="Count the files")
    a.step("t2", "Bash", command=DRIVER, run_in_background=True)
    a.rec("task_started", task_id="k", tool_id="t2", what="command", background=True, command=DRIVER)
    a.goes(*how)
    assert list(w.agents()) == ["s:a"]


def test_nothing_piles_up_while_nobody_looks(w):
    """Bridge runs for days, and the deck may never be opened."""
    a, b = w.chat("a").turn(), w.chat("b").turn()
    for n in range(300):
        a.step(f"t{n}", "Agent", description="Count", prompt="x" * 5000)
        a.rec("tool_updated", tool_id=f"t{n}", status="done", output="y" * 5000)
        w.now += 30
    b.turn()
    w.chats.remove(b)
    a.rec("helper_call", question="gone", helper_id="h", harness="vibe", model_label="GLM", task="x" * 20_000)
    for _ in range(3):
        w.now += 61
        a.rec("text", text="x")
    assert len(w.feed._chats["a"].steps) < 10 and set(w.feed._chats) == {"a"}
    assert len(str(w.feed._asked)) < 1000


def test_a_subagent_of_a_subagent_belongs_to_the_chat(w):
    a = w.chat().turn()
    a.step("t1", "Agent", description="Outer")
    a.step("t2", "Agent", parent="t1", description="Inner")
    assert w.agents()["t:a:t2"]["of"] == "s:a"


def test_an_interrupted_turn_takes_its_subagents_with_it(w):
    a = w.chat().turn()
    a.step("t1", "Agent", description="Outer")
    a.done("interrupted")
    w.now += deck.STAYS_AFTER_RESULT + 1
    assert list(w.agents()) == ["s:a"]


# ---- round tables ----


def _result(**given: Any) -> str:
    return json.dumps({"ok": True, "state": "staged", "turn_file": "x", "sustained_count": 2, "objections": [{}, {}, {}], **given}, indent=2)


def test_a_round_table_turn_in_the_foreground(w):
    a = w.chat().turn()
    a.step("t1", "Bash", command=DRIVER, description="Run the review")
    agent = w.agents()["t:a:t1"]
    assert (agent["kind"], agent["harness"], agent["model"], agent["title"], agent["round"], agent["of"]) == ("reviewer", "codex", "GPT-6.3 Astra", "Round table: backup design", "2", "s:a")
    assert w.one() == ("working", "Waiting for the reviewer")
    a.rec("tool_updated", tool_id="t1", status="done", output=_result())
    assert w.messages() == [("turn", "s:a", "t:a:t1", "Stage 2: review"), ("turn", "t:a:t1", "s:a", "Handed in. 2 objections still open.")]


def test_a_round_table_turn_in_the_background(w, tmp_path):
    a = w.chat().turn()
    a.step("t1", "Bash", command=DRIVER, run_in_background=True)
    a.rec("task_started", task_id="k", tool_id="t1", what="command", description="", background=True, command=DRIVER)
    a.rec("tool_updated", tool_id="t1", status="done", output="Command running in background with ID: k.")
    a.background = {"k": {"what": "command", "background": True, "command": DRIVER, "ts": w.now}}
    a.done()
    assert w.one() == ("waiting", "Waiting for the reviewer") and w.one("t:a:t1")[0] == "working"
    out = tmp_path / "k.output"
    out.write_text(_result(ok=False, error="codex wrote no final message"), encoding="utf-8")
    a.background = {}
    a.rec("task_ended", task_id="k", tool_id="t1", what="command", status="failed", summary="", report="", output_file=str(out))
    assert w.one("t:a:t1")[0] == "failed"
    assert w.messages()[-1] == ("turn", "t:a:t1", "s:a", "Ended without a turn: codex wrote no final message")
    b = w.chat("b").turn()
    b.step("t1", "Bash", command=DRIVER)
    b.rec("task_started", task_id="k", tool_id="t1", what="command", description="", background=True)
    b.rec("task_ended", task_id="k", tool_id="t1", what="command", status="completed", summary="", report="", output_file=str(tmp_path / "gone"))
    assert w.messages()[-1][3] == "Ended. What it said is not known."


@pytest.mark.parametrize("first", ["the move", "the step's own result"])
def test_a_review_that_outlasts_its_time_limit_goes_on(w, tmp_path, first):
    """Claude Code moves such a command to the background and ends its step (2.1.356: the move comes first)."""
    a = w.chat().turn()
    a.step("t1", "Bash", command=DRIVER, timeout=600000)
    a.rec("task_started", task_id="k", tool_id="t1", what="command", background=False, command=DRIVER)
    said = [("task_started", {"task_id": "k", "what": "command", "background": True, "command": DRIVER}), ("tool_updated", {"status": "done", "output": "Command did not complete within its 600s timeout and was moved to the background (ID: k)."})]
    for kind, data in said if first == "the move" else said[::-1]:
        a.rec(kind, tool_id="t1", **data)
    a.background = {"k": {"what": "command", "background": True, "command": DRIVER, "ts": w.now}}
    a.done()
    assert w.one() == ("waiting", "Waiting for the reviewer") and w.one("t:a:t1") == ("working", "Writing its review")
    out = tmp_path / "k.output"
    out.write_text(_result(), encoding="utf-8")
    a.rec("task_ended", task_id="k", tool_id="t1", what="command", status="completed", summary="", report="", output_file=str(out))
    assert w.messages()[-1][3] == "Handed in. 2 objections still open."


def test_only_a_real_run_is_a_reviewer(w):
    a = w.chat().turn()
    a.step("t1", "Bash", command="sed -n '1,430p' \"/c/x/rt-codex.py\"")
    assert list(w.agents()) == ["s:a"]


@pytest.mark.parametrize(
    ("text", "result"),
    [
        (_result(), (True, "Handed in. 2 objections still open.")),
        (_result(sustained_count=1), (True, "Handed in. 1 objection still open.")),
        (_result(sustained_count=0), (True, "Handed in. No objection left.")),
        (_result(sustained_count=0, objections=[]), (True, "Handed in.")),
        (json.dumps({"ok": True, "state": "no-op", "reason": "turn already exists: x"}), (True, "That turn was already there.")),
        ("some warning\n" + _result(), (True, "Handed in. 2 objections still open.")),
        ("a warning with { a brace\n" + _result() + "\nand {another}", (True, "Handed in. 2 objections still open.")),
        (_result(ok=False, error="too early") + "\n" + _result(sustained_count=1), (True, "Handed in. 1 objection still open.")),  # the second try
        ("{" * 200_000, (False, "Ended, and did not say that it handed in a turn.")),
        (json.dumps({"ok": False, "state": "needs-operator", "error": "no manifest"}), (False, "Ended without a turn: no manifest")),
        ('{"ok": "true"}', (False, "Ended without a turn.")),
        ("Traceback (most recent call last)", (False, "Ended, and did not say that it handed in a turn.")),
        ("", (False, "Ended, and did not say that it handed in a turn.")),
        ("[1, 2]", (False, "Ended, and did not say that it handed in a turn.")),
    ],
)
def test_turn_result(text, result):
    assert turn_result(text) == result


# ---- words ----


@pytest.mark.parametrize(
    ("step", "says"),
    [
        ({"name": "Read", "shape": "read", "input": {"file_path": "C:\\x\\a.py"}}, "Reading a.py"),
        ({"name": "Write", "shape": "edit", "input": {"file_path": "/x/b.py"}}, "Editing b.py"),
        ({"name": "Bash", "shape": "command", "input": {"command": "pytest -q", "description": "Run the tests"}}, "Running: Run the tests"),
        ({"name": "Bash", "shape": "command", "input": {"command": "pytest\n  -q"}}, "Running: pytest -q"),
        ({"name": "Grep", "shape": "other", "input": {"pattern": "def x"}}, "Searching for def x"),
        ({"name": "WebSearch", "shape": "other", "input": {"query": "aiohttp"}}, "Searching for aiohttp"),
        ({"name": "Helper", "shape": "other", "title": "Ask GLM 5.3", "input": {}}, "Waiting for GLM 5.3"),
        ({"name": "Helper", "shape": "other", "title": "Wait for the answer", "input": {}}, "Waiting for its helper"),
        ({"name": "Helper", "shape": "other", "title": "Give work to GLM 5.3", "input": {}}, "Handing over work"),
        ({"name": "Helper", "shape": "other", "title": "Let GLM 5.3 do the coding work", "input": {}}, "Let GLM 5.3 do the coding work"),
        ({"name": "Helper", "shape": "other", "title": "End the arrangement", "input": {}}, "End the arrangement"),
        ({"name": "ToolSearch", "shape": "other", "title": "ToolSearch", "input": {"query": "select:x"}}, "Searching for select:x"),
        ({"name": "X", "shape": "other", "title": "Look <b>here</b>", "input": None}, "Look <b>here</b>"),
        ({}, "Working"),
    ],
)
def test_say_step(step, says):
    assert say_step(step) == says


def test_long_texts_are_cut_to_one_line(w):
    a = w.chat(title="T" * 500).turn()
    a.step("t1", "Bash", command="x " * 900)
    a.step("t2", "Agent", prompt="line\n" * 500)
    assert len(w.one()[1]) <= 120 and len(w.agents()["s:a"]["title"]) <= 120
    text = w.messages()[0][3]
    assert len(text) <= 300 and "\n" not in text and text.endswith("…")


# ---- numbers ----


def test_changes_are_numbered_and_only_what_changed(w):
    a, _b = w.chat("a"), w.chat("b")
    first = w.feed.take_changes()
    assert (first["seq"], first["full"], sorted(x["id"] for x in first["agents"])) == (1, False, ["s:a", "s:b"])
    assert w.feed.take_changes() is None
    a.turn()
    change = w.feed.take_changes()
    assert (change["seq"], [x["id"] for x in change["agents"]], change["gone"], change["messages"]) == (2, ["s:a"], [], [])
    a.rec("text", text="a")
    assert w.feed.take_changes()["seq"] == 3
    for _ in range(50):
        a.rec("text", text="a")
    assert w.feed.take_changes() is None  # fifty pieces of one answer
    snapshot = w.feed.snapshot()
    assert (snapshot["seq"], snapshot["full"], len(snapshot["agents"])) == (3, True, 2)
    a.state = "stopped"
    w.feed.on_change()
    assert w.feed.snapshot()["seq"] == 3 and len(w.feed.snapshot()["agents"]) == 2  # what the other windows know, until the next change
    assert w.feed.take_changes()["gone"] == ["s:a"]


def test_sixty_messages_are_kept(w):
    a = w.chat().turn()
    for n in range(70):
        a.rec("request_opened", request_id=str(n), kind="question", questions=[{"question": str(n)}])
    change = w.feed.take_changes()
    kept = w.feed.snapshot()["messages"]
    assert len(change["messages"]) == 60 and len(kept) == 60 and kept[-1]["text"] == "Asks: 69" and len({m["id"] for m in kept}) == 60


def test_the_messages_of_a_deleted_chat_go_with_it(w):
    a, b = w.chat("a").turn(), w.chat("b").turn()
    _asks(a, "1", "git push")
    _asks(b, "2", "git pull")
    assert w.feed.take_changes()["forgotten"] == []
    w.chats.remove(a)
    assert w.feed.take_changes()["forgotten"] == ["a"]
    assert [m["session"] for m in w.feed.snapshot()["messages"]] == ["b"]
    _asks(a, "3", "a last word")
    assert w.feed.take_changes() is None


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("## Findings\n\nThe folder has only `plan.md`, **nothing** else.\n\n# Assessment\nSound.", "The folder has only plan.md, nothing else. Sound."),
        ("# Yes", "Yes"),
        ("#12 is fixed, see __init__.py and a*b", "#12 is fixed, see __init__.py and a*b"),
        ("", "It wrote no report."),
    ],
)
def test_a_message_in_the_list_is_plain_text(w, text, shown):
    a = w.chat().turn()
    _helper(w, a)
    a.rec("helper_report", question="q", outcome="done", text=text, reason=None)
    assert w.messages()[-1][3] == shown


def test_who_a_message_is_from_stays_known(w):
    a = w.chat().turn()
    h = _helper(w, a)
    w.chats.remove(h)
    w.feed.on_change()
    w.feed.take_changes()
    [m] = w.feed.snapshot()["messages"]
    assert (m["from_name"], m["to_name"], m["from_harness"], m["to_harness"], m["session"], m["seq"]) == ("Chat a", "GLM 5.3", "claude", "vibe", "a", 2)


def test_a_helper_whose_chat_was_opened_again_is_shown_like_any(w):
    a = w.chat().turn()
    h = _helper(w, a)
    h.helper = {**h.helper, "open": False}
    a.rec("helper_report", question="q", outcome="done", text="x", reason=None)
    h.done()
    w.now += deck.STAYS_AFTER_REPORT + 5
    assert w.one("s:h")[0] == "done"  # it runs, so it is there


@pytest.mark.parametrize(
    ("label", "short"),
    [("OpenCode Go/DeepSeek V4.1 Flash 1214", "DeepSeek V4.1 Flash 1214"), ("GLM-5.3 (Mistral Hosted)", "GLM-5.3"), ("Default (recommended)", "Default"), ("Opus 5.6", "Opus 5.6"), ("(x)", "(x)"), ("", "")],
)
def test_short_label(label, short):
    assert deck.short_label(label) == short
