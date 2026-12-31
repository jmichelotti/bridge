"""Records folded into the items a phone shows (Task 7)."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from bridge import phone_items
from bridge.eventlog import EventLog
from bridge.events import Event, to_record
from bridge.phone_items import Items, gather, of_item

FIXTURES = Path(__file__).parent / "fixtures"


def records(*events, start=1):
    """Events as a chat's log would hold them: (kind, data[, turn_id[, parent_id]])."""
    out = []
    for i, given in enumerate(events):
        kind, data, turn, parent = (tuple(given) + (None, None))[:4]
        out.append(to_record(Event(kind, data, turn_id=turn or "t1", parent_id=parent), start + i, 1000.5 + start + i))
    return out


def said(text, origin="operator"):
    return ("user_message", {"blocks": [{"type": "text", "text": text}], "origin": origin})


def tool(tool_id, name="Bash", shape="command", parent=None, **given):
    return ("tool_started", {"tool_id": tool_id, "name": name, "title": name, "shape": shape, "input": given}, "t1", parent)


def done(tool_id, output=None, status="done", **more):
    data = {"tool_id": tool_id, "status": status, **more}
    if output is not None:
        data["output"] = output
    return ("tool_updated", data)


def text(words, message="m1", kind="text", parent=None):
    return (kind, {"text": words, "message_id": message}, "t1", parent)


def size(item):
    return len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode())


def test_five_hundred_fragments_are_one_item_that_grows():
    items = Items(records(said("go")))
    items.page()
    items.changes()
    log = records(*[text(f"w{i} ") for i in range(500)], start=2)
    items.take(log[0])
    full, grow = items.changes()
    assert [i["kind"] for i in full] == ["text"] and not grow
    held = full[0]["text"]
    for record in log[1:]:
        items.take(record)
        full, grow = items.changes()
        assert not full and len(grow) == 1
        assert grow[0]["at"] == len(held)
        held += grow[0]["add"]
    assert held == "".join(f"w{i} " for i in range(500))
    page, _ = items.page()
    assert [i["kind"] for i in page] == ["mine", "text"] and page[-1]["text"] == held and page[-1]["done"] is False


def test_grow_counts_code_points():
    items = Items(records(said("go")))
    items.page()
    first, second = records(text("\U0001F469‍\U0001F680é"), text("a\ud800b‏"), start=2)
    items.take(first)
    full, _ = items.changes()
    assert len(full[0]["text"]) == 4
    items.take(second)
    _, grow = items.changes()
    assert grow[0]["at"] == 4 and grow[0]["add"] == "a�b‏"


def test_a_lone_surrogate_in_a_record_that_was_not_cleaned_arrives_as_u_fffd():
    raw = records(said("x"))[0]
    raw["data"]["blocks"][0]["text"] = "a\ud800"
    page, _ = Items([raw]).page()
    assert page[0]["parts"][0]["text"] == "a�"


def test_ids_and_times_are_the_same_on_every_page_and_after_a_restart():
    log = records(said("one"), text("answer"), said("two"), text("again", "m2"))
    first, _ = Items(log).page()
    second, _ = Items(log).page()
    assert [i["id"] for i in first] == [i["id"] for i in second] == ["i1", "i2", "i3", "i4"]
    assert [i["at"] for i in first] == [1001, 1002, 1003, 1004]


def test_a_tool_that_finishes_takes_the_place_of_its_item():
    log = records(said("go"), tool("a", command="pytest -q"), done("a", "ok\nfine\n"))
    items = Items(log[:2])
    page, _ = items.page()
    running = page[-1]
    assert (running["state"], running["output"], running["input"]) == ("running", None, {"text": "pytest -q", "cut": False, "lines": 1})
    items.take(log[2])
    full, grow = items.changes()
    assert not grow and full[0]["id"] == running["id"] and full[0]["at"] == running["at"]
    assert full[0]["state"] == "done" and full[0]["output"] == {"text": "ok\nfine\n", "cut": False, "lines": 2}


def test_a_tool_shows_what_changed_and_a_denied_one_says_so():
    log = records(
        tool("e", "Edit", "edit", file_path="a.py", old_string="x", new_string="y"),
        done("e", "ok", diff={"path": "a.py", "old_text": "a\nb\n", "new_text": "a\nc\nd\n"}),
        tool("p", "Edit", "edit", file_path="b.py"),
        done("p", None, diff={"path": "b.py", "hunks": [{"lines": [" a", "-b", "+c", "+d"]}]}),
        ("request_opened", {"request_id": "r", "kind": "permission", "answer_by": "request", "tool": {"name": "Bash", "shape": "command"}}),
        ("request_closed", {"request_id": "r", "outcome": "denied", "by": "operator", "note": "no"}),
        tool("r", command="rm x"),
        done("r", "no", status="failed"),
    )
    page, _ = Items(log).page()
    edit, patched, card, refused = page
    assert edit["changes"] == {"added": 2, "removed": 1} and patched["changes"] == {"added": 2, "removed": 1}
    assert edit["input"]["text"].startswith("{") and "a.py" in edit["input"]["text"]
    assert (card["kind"], card["card"], card["outcome"], card["by"], card["note"]) == ("card", "r", "denied", "you", "no")
    assert refused["state"] == "denied"


def test_what_a_subagent_writes_and_calls_is_no_item_but_its_cards_are():
    log = records(
        tool("agent", "Task", "other", prompt="look"),
        text("inside", "s1", parent="agent"),
        tool("child", parent="agent", command="ls"),
        ("request_opened", {"request_id": "c", "kind": "permission", "answer_by": "request", "tool": {"name": "Bash"}}, "t1", "agent"),
        done("child"),
        done("agent", "found"),
    )
    page, _ = Items(log).page()
    assert [i["kind"] for i in page] == ["tool", "card"] and page[0]["state"] == "done"


def test_what_the_page_shows_as_a_line_is_a_notice():
    log = records(
        ("history_cleared", {"how": "compact"}),
        ("history_cleared", {"how": "clear"}),
        ("error", {"message": "It broke"}),
        ("error", {"message": "Limit", "limit": {"kind": "5h", "resets_at": 1700000000}}),
        ("helper_call", {"question": "q1", "model_label": "Model X", "harness_label": "Tool Y", "task": "Read it", "kind": "question"}),
        ("helper_report", {"question": "q1", "outcome": "done", "text": "All well"}),
        ("helper_review", {"question": "q1", "model_label": "Model Z", "state": "answered", "text": "Fine"}),
        ("chat_offer", {"offer": "o1", "tasks": [{"title": "Fix it"}], "prompt": "Do it"}),
        ("chat_offer_state", {"offer": "o1", "state": "started"}),
        ("sorting_offer", {"sorting": "s1", "rows": [{}, {}]}),
        ("turn_done", {"ended": "interrupted"}),
        ("turn_done", {"ended": "failed"}),
        ("turn_done", {"ended": "failed", "limit": True}),
        ("turn_done", {"ended": "normal"}),
    )
    page, _ = Items(log).page()
    assert {i["kind"] for i in page} == {"notice"}
    texts = [i["text"] for i in page]
    assert texts[:3] == ["Context compacted", "History cleared", "It broke"] and page[2]["tone"] == "error"
    assert page[3]["tone"] == "plain" and "Limit" in texts[3]
    assert "Model X" in texts[4] and "All well" in texts[5] and "Model Z" in texts[6]
    assert "Fix it" in texts[7] and "started" in texts[7] and "2 tasks" in texts[8]
    assert texts[9:] == ["Turn interrupted.", "Turn failed."]


def test_bookkeeping_is_no_item():
    log = records(
        ("usage", {}), ("context", {"used": 1, "size": 2}), ("options", {"options": []}), ("commands", {"commands": []}),
        ("state", {"state": "idle"}), ("title", {"title": "x"}), ("queued", {"blocks": []}), ("unqueued", {}),
        ("task_started", {"task_id": "1"}), ("task_ended", {"task_id": "1"}), ("helper_rule", {}),
    )
    assert Items(log).page() == ([], None)


def test_a_message_says_who_sent_it_and_shows_its_parts():
    log = records(
        said("a"), said("b", "lead"), said("c", "blueprint"), said("d", "offer"),
        ("user_message", {"blocks": [{"type": "text", "text": "R"}], "origin": "report", "reports": ["1"]}),
        ("user_message", {"blocks": [
            {"type": "image", "media_type": "image/png", "data": "aGVsbG8="},
            {"type": "file", "path": "C:\\x\\notes.txt"},
        ], "origin": "operator", "reports": ["2"], "preface": ["[Bridge] the report"]}),
    )
    page, _ = Items(log).page()
    assert [i.get("from") for i in page if i["kind"] == "mine"] == ["you", "agent", "agent", "offer", "report", "you"]
    assert page[5]["kind"] == "notice" and "the report" in page[5]["text"]
    assert page[6]["parts"] == [{"kind": "picture", "name": "picture.png", "bytes": 5}, {"kind": "file", "name": "notes.txt", "bytes": None}]
    assert len({i["id"] for i in page}) == len(page)


def test_a_text_is_done_when_something_follows_it():
    log = records(text("a"), tool("x", command="ls"), text("b", "m2"), ("turn_done", {"ended": "normal"}))
    page, _ = Items(log).page()
    assert [i.get("done") for i in page] == [True, None, True]
    items = Items(log[:1])
    items.page()
    items.take(log[1])
    full, _ = items.changes()
    assert [i["kind"] for i in full] == ["text", "tool"] and full[0]["done"] is True


def test_texts_of_one_message_join_over_another_message_and_not_over_another_kind():
    page, _ = Items(records(text("a"), text("b", "m2"), text("c"))).page()
    assert [i["text"] for i in page] == ["ac", "b"]
    page, _ = Items(records(text("a"), text("t", "m1", "thinking"), text("c"))).page()
    assert [i["text"] for i in page] == ["a", "t", "c"]


def test_a_text_of_five_megabytes_is_cut_and_says_so():
    half = "é" * (1024 * 1024)  # two bytes each
    log = records(said("go"), text("a"), text(half), text(half), text("tail"), start=1)
    items = Items(log[:2])
    items.page()
    items.changes()
    items.take(log[2])
    full, grow = items.changes()
    assert not grow and full[0]["cut"] is True
    assert len(full[0]["text"].encode()) <= phone_items.TEXT_BYTES
    items.take(log[3])
    items.take(log[4])
    assert items.changes() == ([], [])  # it does not grow any more
    page, _ = items.page()
    assert page[-1]["cut"] is True and size(page[-1]) < phone_items.PAGE_BYTES + 1024
    whole = items.whole(page[-1]["id"], "text")
    # a little over, so that the door sees that it has to cut and say so
    assert phone_items.WHOLE_BYTES < len(whole.encode()) <= phone_items.WHOLE_BYTES + 4


def test_a_tool_is_cut_at_4_kb_and_counts_all_its_lines():
    output = "éééééé\n" * 2000
    items = Items(records(tool("a", command="x" * 10000), done("a", output)))
    page, _ = items.page()
    shown = page[0]["output"]
    assert shown["cut"] and shown["lines"] == 2000 and len(shown["text"].encode()) <= 4096
    assert page[0]["input"]["cut"] and len(page[0]["input"]["text"]) == 4096
    assert items.whole(page[0]["id"], "output") == output
    assert items.whole(page[0]["id"], "input") == "x" * 10000
    assert items.whole(page[0]["id"], "text") is None and items.whole("i99", "output") is None


def test_an_item_larger_than_a_page_does_not_stop_paging():
    log = records(said("a"), text("x" * phone_items.TEXT_BYTES), said("b"))
    items = Items(log)
    page, older = items.page()
    assert [i["id"] for i in page] == ["i3"] and older
    page, older = items.page(older)
    assert [i["id"] for i in page] == ["i2"] and older
    page, older = items.page(older)
    assert [i["id"] for i in page] == ["i1"] and older is None


def test_a_page_is_the_last_eighty_items():
    log = records(*[said(str(i)) for i in range(200)])
    items = Items(log)
    page, older = items.page()
    assert [i["parts"][0]["text"] for i in page] == [str(i) for i in range(120, 200)]
    page, older = items.page(older)
    assert page[0]["parts"][0]["text"] == "40" and older
    page, older = items.page(older)
    assert len(page) == 40 and older is None


def test_an_older_page_that_is_held_changes_and_keeps_what_was_further_back(tmp_path):
    events = [tool("first", command="a")] + [said(str(i)) for i in range(100)] + [tool("later", command="b")] + [said(str(i)) for i in range(100)]
    log = write(tmp_path / "e.jsonl", records(*events))

    def read(before=None):
        window, more = gather(log.back(), before)
        items = Items(window, more=more)
        return items, *items.page(before)

    live, _page, older = read()
    first_older, _page, older_still = read(older)
    live.hold(first_older, older)
    second, _page, _ = read(older_still)
    live.hold(second, older_still)
    again, _page, _ = read(older)  # asked once more: what is further back stays
    live.hold(again, older)
    for n, tool_id in enumerate(("first", "later")):
        live.take(to_record(Event("tool_updated", {"tool_id": tool_id, "status": "done"}), 300 + n, 3000.0))
    changed, _grow = live.changes()
    assert [i["id"] for i in changed] == ["i1", "i102"]


def test_a_tools_title_is_worded_as_the_window_words_it():
    def titled(name, title, **given):
        data = {"tool_id": "t", "name": name, "title": title, "shape": "other", "input": given}
        return Items(records(("tool_started", data))).page()[0][0]["title"]

    assert titled("Bash", "Bash: cd x") == "cd x" and titled("Bash", "Bash cd x") == "cd x"
    assert titled("Bash", "Run the tests", command="pytest") == "Run the tests"
    assert titled("Bash", "Bash", command="pytest -q") == "pytest -q"
    for key in ("CommandLine", "path", "Path", "file_path", "filePath"):
        assert titled("read", "", **{key: "a.py"}) == "a.py", key
    assert titled("Bash", "Bash", description="x") == "Bash" and titled("Bash", "Bash") == "Bash"


def test_what_detail_keeps_has_an_end_in_bytes():
    long = "é" * phone_items.WHOLE_BYTES
    items = Items(records(
        said(long),
        ("error", {"message": long}),
        tool("t", "Write", "other", a=long),
        done("t", long),
        ("chat_offer", {"offer": "o", "prompt": long}),
    ))
    mine, error, used, offer = (e.id for e in items._entries)
    for item, which in ((mine, "text"), (error, "text"), (used, "input"), (used, "output"), (offer, "text")):
        assert phone_items.WHOLE_BYTES < len(items.whole(item, which).encode()) <= phone_items.WHOLE_BYTES + 4, (item, which)


def test_detail_takes_only_what_belongs_to_the_item(tmp_path):
    log = records(
        tool("a", command="one"),
        done("other", "x" * 100),
        done("a", "first", status="running"),
        said("between"),
        done("a", "last"),
        tool("a", command="an id used again"),
        done("a", "not the first one's"),
        text("x", "m1"),
        text("other", "m2"),
        text("y", "m1"),
        tool("b", command="two"),
        text("z", "m1"),
        ("chat_offer", {"offer": "o", "prompt": "p"}),
        ("chat_offer_state", {"offer": "p", "state": "other"}),
        ("chat_offer_state", {"offer": "o", "state": "started"}),
    )
    stored = write(tmp_path / "e.jsonl", log)
    assert [r["seq"] for r in of_item(stored.back(), 1)] == [1, 3, 5]
    assert [r["seq"] for r in of_item(stored.back(), 8)] == [8, 10]
    assert [r["seq"] for r in of_item(stored.back(), 4)] == [4]
    assert [r["seq"] for r in of_item(stored.back(), 13)] == [13, 15]
    assert of_item(stored.back(), 99) == []


def write(path: Path, log) -> EventLog:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in log), encoding="utf-8", newline="\n")
    return EventLog(path)


def read_pages(log: EventLog) -> list[list[dict]]:
    """Every page from the end backwards, each read from the log as the door reads it."""
    pages, before = [], None
    while True:
        window, more = gather(log.back(), before)
        page, older = Items(window, more=more).page(before)
        pages.append(page)
        if older is None:
            return pages
        assert older != before
        before = older


def test_pages_read_from_the_end_are_the_pages_of_the_whole(tmp_path):
    events = []
    for i in range(300):
        events += [said(str(i)), text("a ", f"m{i}"), text("b", f"m{i}"), tool(f"t{i}", command="ls"), done(f"t{i}", "out")]
    log = records(*events)
    pages = read_pages(write(tmp_path / "e.jsonl", log))
    got = [item for page in reversed(pages) for item in page]
    whole, older = Items(log), None
    want = []
    while True:
        page, older = whole.page(older)
        want = page + want
        if older is None:
            break
    assert got == want


def test_a_command_that_runs_from_the_first_page_to_the_last(tmp_path):
    events = [said("go"), tool("long", command="sleep")]
    for i in range(400):
        events += [said(str(i))]
    events += [done("long", "slept")]
    for i in range(3):
        events += [tool(f"late{i}", command="ls"), done(f"late{i}", "x")]
    log = write(tmp_path / "e.jsonl", records(*events))
    pages = read_pages(log)
    assert all(item.get("name") != "Bash" or item["id"] != "i2" for item in pages[0])
    first = next(item for item in pages[-1] if item["id"] == "i2")
    assert first["state"] == "done" and first["output"]["text"] == "slept"
    assert [item["kind"] for item in pages[0]].count("tool") == 3  # the end of the old one is passed over


def test_the_last_page_passes_over_the_end_of_what_began_before_it(tmp_path):
    events = [tool("long", command="sleep")] + [said(str(i)) for i in range(120)] + [done("long", "slept")]
    window, more = gather(write(tmp_path / "e.jsonl", records(*events)).back(), None)
    assert more
    page, older = Items(window, more=more).page()
    assert len(page) == 80 and older and all(i["kind"] == "mine" for i in page)


def test_what_changes_below_the_oldest_page_is_not_pushed():
    events = [tool("long", command="sleep")] + [said(str(i)) for i in range(120)]
    log = records(*events)
    items = Items(log)
    items.page()
    items.take(to_record(Event("tool_updated", {"tool_id": "long", "status": "done"}), 122, 2000.0))
    assert items.changes() == ([], [])


def test_the_last_page_of_a_30_mb_log_takes_less_than_a_second(tmp_path):
    events = []
    filler = "z" * 3000
    for i in range(3000):
        events += [said(str(i)), tool(f"t{i}", command="ls"), done(f"t{i}", filler), text(filler, f"m{i}")]
    log = write(tmp_path / "e.jsonl", records(*events))
    assert log.path.stat().st_size > 18 * 1024 * 1024
    with log.path.open("a", encoding="utf-8") as f:
        for i in range(3000, 5000):
            f.write(json.dumps(records(text(filler, f"m{i}"), start=12001 + i)[0]) + "\n")
    log = EventLog(log.path)
    assert log.path.stat().st_size > 24 * 1024 * 1024
    started = time.monotonic()
    window, more = gather(log.back(), None)
    page, older = Items(window, more=more).page()
    assert time.monotonic() - started < 1.0
    assert page and older


# ---- the recorded logs of all five tools ----


def _lines(path: Path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _claude(path: Path):
    from bridge.adapters.claude_map import MapState, map_message

    state = MapState()
    if path.suffix == ".json":
        messages = json.loads(path.read_text(encoding="utf-8")).get("messages") or []
    else:
        messages = _lines(path)
    return [event for message in messages for event in map_message(message, "t1", state)]


def _codex(path: Path):
    from bridge.adapters.codex_map import CodexMapState, map_notification, request_event

    state = CodexMapState(thread_id="main", folder="C:\\scratch\\repo")
    events = []
    for n, m in enumerate(_lines(path)):
        if "method" not in m:
            continue
        if "id" in m:
            event = request_event(m["method"], m["params"], state, request_id=f"r{n}", turn_id="t1", outside=True)
            events += [event] if event else []
        else:
            events += map_notification(m["method"], m["params"], state, "t1")
    return events


def _opencode(path: Path):
    from bridge.adapters.opencode_map import OpencodeMapState, map_update, permission_request_event

    state, events = OpencodeMapState(), []
    for n, m in enumerate(_lines(path)):
        if m.get("method") == "session/update":
            events += map_update(m["params"]["update"], state, turn_id="t1", replayed=False)
        elif m.get("method") == "session/request_permission":
            events.append(permission_request_event(m["params"], state, request_id=f"r{n}", turn_id="t1"))
    return events


def _agy(path: Path):
    from bridge.adapters.agy_map import AgyMapState, map_update

    state, events = AgyMapState(), []
    for m in _lines(path):
        if m.get("method") == "session/update":
            events += map_update(m["params"]["update"], "t1", state)
    return events


def _vibe(path: Path):
    from bridge.adapters.vibe_map import VibeMapState, callback_event, map_notification

    messages = _lines(path)
    state = VibeMapState(session_id=messages[0]["params"]["sessionId"], folder="C:\\work\\repo")
    events = []
    for n, m in enumerate(messages):
        if "id" not in m:
            events += map_notification(m["method"], m["params"], state, "t1")
        elif m.get("method") == "callback/call":
            event = callback_event(m["params"]["callback"], state, request_id=f"r{n}", turn_id="t1")
            events += [event] if event else []
    return events


MAPPERS = {"claude": _claude, "codex": _codex, "opencode": _opencode, "agy": _agy, "vibe": _vibe}
RECORDED = sorted(
    f"{tool}/{path.name}"
    for tool in MAPPERS
    for path in (FIXTURES / tool).glob("*.json*")
    if path.name not in ("meta.json", "context_usage.json", "server_info.json")
)


def recorded_events(name: str):
    tool_id, file = name.split("/")
    return MAPPERS[tool_id](FIXTURES / tool_id / file)


@pytest.mark.parametrize("name", RECORDED)
def test_every_recorded_log_folds_and_pages_back_to_its_first_message(tmp_path, name):
    events = [("user_message", {"blocks": [{"type": "text", "text": "first"}], "origin": "operator"})]
    events += [(e.kind, e.data, e.turn_id or "t1", e.parent_id) for e in recorded_events(name)] * 4
    pages = read_pages(write(tmp_path / "e.jsonl", records(*events)))
    everything = [item for page in reversed(pages) for item in page]
    assert everything[0]["parts"][0]["text"] == "first"
    assert len({item["id"] for item in everything}) == len(everything)
    for item in everything:
        assert size(item) < 4 * 1024 * 1024


def test_every_fixture_tool_has_recorded_logs():
    assert {name.split("/")[0] for name in RECORDED} == set(MAPPERS)


@pytest.mark.parametrize("name", RECORDED)
def test_detail_of_every_item_is_as_if_the_whole_log_had_been_folded(tmp_path, name):
    events = [(e.kind, e.data, e.turn_id or "t1", e.parent_id) for e in recorded_events(name)]
    stored = write(tmp_path / "e.jsonl", records(*events))
    whole = Items(records(*events))
    for entry in whole._entries:
        only = Items(of_item(stored.back(), entry.key[0]))
        for which in ("input", "output", "text"):
            assert only.whole(entry.id, which) == whole.whole(entry.id, which), (entry.id, which)
