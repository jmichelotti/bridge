"""The one text of a card (docs/phone.md, "A card"), and answers to it."""

from __future__ import annotations

import hashlib
import json
import random
import time
from pathlib import Path

import pytest

import test_phone_items
from phone_client import example

from bridge.card_text import as_message, as_tool_answer, card_text, fits

TESTS = Path(__file__).parent


def made(**data):
    return card_text({"request_id": "r", "tool_name": "Tool", "deny_note": True, **data})


QUESTIONS = [
    {"question": "Which branch?", "options": [{"label": "main"}, {"label": "new"}]},
    {"question": "Which checks?", "multi": True, "options": [{"label": "unit"}, {"label": "window"}]},
]
PERMISSION = made(kind="permission", tool={"name": "Bash", "shape": "command", "command": "make"})
QUESTION = made(kind="question", questions=QUESTIONS)
PLAN = made(kind="plan", plan="## Plan")


def answers(**given):
    return {"kind": "answers", "answers": given}


def closed_words(card):
    """A card whose questions take none but the offered words; card_text writes none such yet."""
    said = json.loads(card)
    for question in said["questions"]:
        question["own_words"] = False
    return json.dumps(said)


def test_a_reason_changes_the_hash():
    tool = {"name": "Bash", "shape": "command", "command": "make"}
    one = made(kind="permission", tool=tool)
    two = made(kind="permission", tool=tool, reason="Network access to example.org")
    assert hashlib.sha256(one.encode()).hexdigest() != hashlib.sha256(two.encode()).hexdigest()


def test_an_answer_that_fits():
    assert fits(PERMISSION, {"kind": "allow"}) is None
    assert fits(PERMISSION, {"kind": "allow", "note": ""}) is None
    assert fits(PERMISSION, {"kind": "deny", "note": "no", "more": 1}) is None
    assert fits(PERMISSION, {"kind": "deny", "note": None}) is None
    assert fits(PLAN, {"kind": "approve"}) is None
    assert fits(PLAN, {"kind": "send_back", "note": "shorter"}) is None
    assert fits(QUESTION, answers(q1=["my own"], q2=["unit", "window", ""])) is None
    assert fits(closed_words(QUESTION), answers(q1=["main"], q2=["unit"])) is None


def test_an_answer_that_leaves_a_question_open_does_not_fit():
    for given in (answers(q1=["main"]), answers(q1=["main"], q2=[]), answers(q1=["main"], q2=["", "  "])):
        assert "Which checks?" in fits(QUESTION, given), given


def test_a_choice_that_does_not_exist_does_not_fit():
    assert fits(closed_words(QUESTION), answers(q1=["other"], q2=["unit"]))


@pytest.mark.parametrize("card, answer", [
    (PERMISSION, None),
    (PERMISSION, ["allow"]),
    (PERMISSION, {}),
    (PERMISSION, {"kind": 1}),
    (PERMISSION, {"kind": []}),
    (PERMISSION, {"kind": "approve"}),
    (PLAN, {"kind": "allow"}),
    (QUESTION, {"kind": "deny"}),
    (PERMISSION, {"kind": "allow", "note": "but"}),
    (PLAN, {"kind": "approve", "note": "but"}),
    (PERMISSION, {"kind": "deny", "note": 5}),
    (made(kind="permission", tool={"name": "Bash"}, deny_note=False), {"kind": "deny", "note": "no"}),
    (QUESTION, {"kind": "answers"}),
    (QUESTION, {"kind": "answers", "answers": ["main"]}),
    (QUESTION, answers(q1="main", q2=["unit"])),
    (QUESTION, answers(q1=["main"], q2=[1])),
    (QUESTION, answers(q1=["main"], q2=["unit"], q3=["x"])),
    (QUESTION, answers(q1=["main", "new"], q2=["unit"])),
])
def test_an_answer_that_does_not_fit_is_refused_with_a_sentence(card, answer):
    why = fits(card, answer)
    assert isinstance(why, str) and why.endswith(".")


def test_a_message_has_the_pages_words():
    # Each branch of what gui/js/cards.js wrote.
    assert as_message(PLAN, {"kind": "approve"}) == "Approved."
    assert as_message(PLAN, {"kind": "send_back"}) == "Rejected."
    assert as_message(PLAN, {"kind": "send_back", "note": "  "}) == "Rejected."
    assert as_message(PLAN, {"kind": "send_back", "note": " shorter "}) == "Rejected: shorter"
    one = made(kind="question", questions=QUESTIONS[:1])
    assert as_message(one, answers(q1=["main"])) == "main"
    assert as_message(QUESTION, answers(q1=["new"], q2=["unit", "window"])) == "Which branch?: new\nWhich checks?: unit, window"


def test_a_permission_is_never_a_message():
    with pytest.raises(ValueError):
        as_message(PERMISSION, {"kind": "allow"})


def test_an_answer_in_the_form_the_tools_take():
    assert as_tool_answer(PERMISSION, {"kind": "allow"}) == {"allow": True, "note": None}
    assert as_tool_answer(PERMISSION, {"kind": "deny", "note": " no "}) == {"allow": False, "note": "no"}
    assert as_tool_answer(PLAN, {"kind": "approve"}) == {"approve": True, "note": None}
    assert as_tool_answer(PLAN, {"kind": "send_back", "note": ""}) == {"approve": False, "note": None}
    assert as_tool_answer(QUESTION, answers(q1=["new"], q2=["unit", "window"])) == {"answers": {"Which branch?": "new", "Which checks?": "unit, window"}}


# ---- what a card shows ----


def diff_of(old, new):
    card = json.loads(made(kind="permission", tool={"name": "Edit", "raw": {"file_path": "a.py", "old_string": old, "new_string": new}}))
    (field,) = [f for f in card["fields"] if f["style"] == "change"]
    return field["text"]


def both_sides(diff):
    """The old and the new text, put together again from a diff of one hunk."""
    head_old, head_new, hunk, *lines = diff.split("\n")[:-1]
    assert (head_old, head_new) == ("--- a/a.py", "+++ b/a.py") and hunk.startswith("@@ -")
    assert all(line[:1] in (" ", "-", "+") for line in lines)
    old = [line[1:] for line in lines if line[0] != "+"]
    new = [line[1:] for line in lines if line[0] != "-"]
    for side, sign, lines_of in (("-", 0, old), ("+", 1, new)):
        assert hunk.split()[1 + sign] == (f"{side}1" if len(lines_of) == 1 else f"{side}1,{len(lines_of)}")
    return "\n".join(old), "\n".join(new)


def test_a_large_change_is_written_soon_and_leaves_nothing_out():
    old = "".join(f"line {n}\n" for n in range(20_000))
    new = "".join(f"line {n}\n" if n % 2 else f"other {n}\n" for n in range(20_000))
    old, new = f"first\n{old}last", f"first\n{new}last"
    begun = time.perf_counter()
    diff = diff_of(old, new)
    assert time.perf_counter() - begun < 1
    assert both_sides(diff) == (old, new)
    lines = diff.split("\n")
    assert lines[3] == " first" and lines[-3:] == [" line 19999", " last", ""]  # what is common stays context


def test_a_small_change_leaves_nothing_out_either():
    dice = random.Random(8)
    for _ in range(300):
        old, new = ("\n".join(dice.choice(["a", "b", "c", "", "d\r"]) for _ in range(dice.randint(1, 12))) for _ in range(2))
        if old != new:
            assert both_sides(diff_of(old, new)) == (old, new), (old, new)


def recorded_requests():
    for name in test_phone_items.RECORDED:
        for event in test_phone_items.recorded_events(name):
            if event.kind == "request_opened":
                yield event.data
    from bridge.adapters.agy_map import normalise_tool as agy_tool
    from bridge.adapters.claude import _map_ask_user_questions
    from bridge.adapters.claude_map import normalise_tool

    for path in (TESTS / "fixtures" / "claude").glob("*.json"):
        for i, call in enumerate(json.loads(path.read_text(encoding="utf-8")).get("can_use_tool_calls") or []):
            name, given = call.get("tool_name") or call.get("name"), call.get("input") or {}
            if name == "AskUserQuestion":
                yield {"request_id": f"c{i}", "kind": "question", "questions": _map_ask_user_questions(given)}
            elif name == "ExitPlanMode":
                yield {"request_id": f"c{i}", "kind": "plan", "plan": str(given.get("plan") or "")}
            else:
                yield {"request_id": f"c{i}", "kind": "permission", "tool": normalise_tool(name, given)}
    for line in test_phone_items._lines(TESTS / "fixtures" / "agy" / "permission_bypass.jsonl"):
        if line.get("method") == "session/request_permission":
            call = line["params"]["toolCall"]
            tool, outside = agy_tool(call["name"], call["args"])
            yield {"request_id": "p", "kind": "permission", "tool": tool, "outside_sandbox": outside}


def values(given, name=""):
    if isinstance(given, dict):
        for key, value in given.items():
            if key not in ("request_id", "input_hash", "answer_by", "kind", "shape", "outside_sandbox"):
                yield from values(value, key)
    elif isinstance(given, list):
        for value in given:
            yield from values(value, name)
    elif given is not None and given != "":
        yield name, given


def test_every_value_of_every_recorded_card_is_in_its_text():
    requests = list(recorded_requests())
    assert {r["kind"] for r in requests} == {"permission", "question", "plan"}
    for data in requests:
        card = json.loads(card_text({**data, "tool_name": "Tool", "deny_note": True}))
        assert list(card) == ["card", "id", "kind", "tool", "title", "reasons", "fields", "questions", "plan", "answers", "deny_note"]
        shown = [card["title"], *card["reasons"], card["plan"] or ""]
        shown += [f["text"] for f in card["fields"]]
        for q in card["questions"]:
            shown += [q["text"], q["header"] or "", *(c["label"] for c in q["choices"]), *(c["note"] or "" for c in q["choices"])]
        flags = [q["many"] for q in card["questions"]]
        everything = "\n".join(shown)
        for name, value in values(data):
            if name in ("multi",):
                assert value in flags
            elif name == "reason":
                assert all(line in card["reasons"] for line in value.split("\n") if line)
            elif isinstance(value, str) and name in ("old_string", "new_string"):
                assert all(line in everything for line in value.split("\n")), (name, value)
            elif isinstance(value, str):
                assert value in everything or json.dumps(value, ensure_ascii=False)[1:-1] in everything, (name, value, card)
            else:
                assert json.dumps(value) in everything, (name, value, card)


def test_a_card_has_the_contracts_keys_for_what_it_has_no_name_for():
    want = json.loads(example("card_more.json")["card"]["text"])
    card = json.loads(card_text({
        "request_id": "req-4", "kind": "permission", "tool_name": "Claude Code", "deny_note": True, "reason": "Network access to example.org",
        "tool": {"name": "Shell", "shape": "command", "command": "make check", "raw": {"command": "make check", "network": {"allow": True}}},
    }))
    assert card == want


def test_a_card_text_has_the_same_hash_with_emoji_and_lone_surrogates():
    data = {"request_id": "r", "kind": "permission", "tool_name": "X", "tool": {"name": "Bash", "command": "echo \U0001F469‍\U0001F680 ‏ \ud800"}}
    one, two = card_text(data), card_text(json.loads(json.dumps(data)))
    assert one == two and "�" in one and "\U0001F469" in one
    assert hashlib.sha256(one.encode("utf-8")).hexdigest() == hashlib.sha256(two.encode("utf-8")).hexdigest()
