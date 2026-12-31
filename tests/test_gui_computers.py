"""What the page says about a newer Bridge and about the other computer, in `computers.js` (ON-044). The bar itself is
tried in the real window (tests/e2e/test_scenarios.py)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

JS = Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js"
_PAGE = """
globalThis.localStorage = { getItem: () => null, setItem: () => {} };
globalThis.document = { documentElement: { dataset: {} } };
globalThis.window = globalThis;
const m = { ...(await import("%s")), ...(await import("%s")), ...(await import("%s")) };
console.log(JSON.stringify(%s));
"""


def _say(code: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("needs Node")
    done = subprocess.run([node, "--input-type=module", "-e", _PAGE % ((JS / "store.js").as_uri(), (JS / "computers.js").as_uri(), (JS / "composer.js").as_uri(), code)], capture_output=True, text=True, encoding="utf-8", timeout=20, env={**os.environ, "TZ": "UTC"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


READY = {"kind": "ready", "said": "A newer Bridge is ready.", "sha": "abc", "titles": ["Say hello"], "at": 5.0}


def _bar(state: dict[str, Any] | None, **more: Any) -> Any:
    return _say(f"m.barOf({json.dumps(state)}, {json.dumps(more)})")


def test_the_bar_offers_a_newer_version() -> None:
    assert _bar(READY) == {
        "text": "A newer Bridge is ready.",
        "titles": ["Say hello"],
        "buttons": [["install", "Update and restart"], ["later", "Later"]],
        "busy": False,
    }
    assert _bar(READY, later="abc") is None
    assert _bar({**READY, "sha": "def"}, later="abc")["text"] == "A newer Bridge is ready."  # the next one


@pytest.mark.parametrize("kind", ["none", "testing", "failed_tests", "blocked", "unknown", "what a later Bridge says"])
def test_nothing_else_is_worth_a_bar(kind: str) -> None:
    assert _bar({**READY, "kind": kind}) is None
    assert _bar(None) is None


def test_the_bar_while_and_after_it_installs() -> None:
    bar = _bar({**READY, "kind": "installing", "said": "Getting the newer Bridge."})
    assert (bar["text"], bar["busy"], bar["buttons"][0]) == ("Getting the newer Bridge.", True, ["install", "Update and restart"])
    bar = _bar({**READY, "kind": "failed", "said": "Its packages are not to be had."})
    assert (bar["text"], bar["busy"], bar["buttons"]) == ("Its packages are not to be had.", False, [["install", "Try again"], ["later", "Later"]])
    bar = _bar({**READY, "kind": "installed", "said": "It is in place.", "sha": "", "titles": []})
    assert (bar["text"], bar["buttons"]) == ("It is in place.", [["restart", "Restart now"], ["later", "Later"]])


def test_it_asks_before_something_is_stopped_or_lost() -> None:
    one = _bar(READY, asking={"working": 1, "lost": None})
    assert one["text"] == "1 chat is at work. A restart stops it, and you can go on with it afterwards."
    assert one["buttons"] == [["anyway", "Restart anyway"], ["not-now", "Not now"]] and one["titles"] == []
    many = _bar(READY, asking={"working": 3, "lost": "an attached file or picture"})
    assert many["text"] == "3 chats are at work. A restart stops them, and you can go on with them afterwards. It would also lose an attached file or picture."
    assert _bar(READY, asking={"working": 0, "lost": "what is in the open dialog"})["text"] == "A restart would lose what is in the open dialog."


def test_it_asks_before_quitting_in_the_same_bar() -> None:
    def quit_bar(working: int, lost: str | None = None) -> Any:
        return _bar(None, asking={"what": "quit", "working": working, "lost": lost})

    one = quit_bar(1)
    assert one["text"] == "1 chat is at work. Quitting stops it, and you can go on with it afterwards."
    assert one["buttons"] == [["anyway", "Quit anyway"], ["not-now", "Not now"]] and one["titles"] == []
    assert quit_bar(2, "an attached file or picture")["text"] == "2 chats are at work. Quitting stops them, and you can go on with them afterwards. It would also lose an attached file or picture."
    assert quit_bar(0, "what is in the open dialog")["text"] == "Quitting would lose what is in the open dialog."


def test_what_a_restart_would_cost_beyond_what_was_agreed_to() -> None:
    def costs(at_work: list[bool], held: dict[str, Any] | None = None, agreed: dict[str, Any] | None = None) -> Any:
        return _say(f"m.restartCosts({json.dumps([{'at_work': one, 'state': 'idle'} for one in at_work])}, {json.dumps(held)}, {json.dumps(agreed)})")

    picture = {"what": "an attached file or picture", "passing": False}
    assert costs([]) is None and costs([False, False]) is None
    assert costs([True, False, True]) == {"working": 2, "lost": None}
    assert costs([True], agreed={"working": 1, "lost": None}) is None
    assert costs([True, True], agreed={"working": 1, "lost": None}) == {"working": 2, "lost": None}
    assert costs([True], agreed={"working": 2, "lost": None}) is None
    assert costs([], picture) == {"working": 0, "lost": "an attached file or picture"}
    assert costs([True], picture, {"working": 1, "lost": None}) == {"working": 1, "lost": "an attached file or picture"}
    assert costs([True], picture, {"working": 1, "lost": "an attached file or picture"}) is None
    assert costs([], {"what": "what you are typing", "passing": True}) is None  # Bridge keeps that


def test_what_the_last_look_said() -> None:
    now = 1798300000  # 2026-12-26 15:46:40 UTC
    look = lambda state, on=True: _say(f"m.lookLine({json.dumps(state)}, {json.dumps(on)}, new Date({now * 1000}))")  # noqa: E731
    today, yesterday = _say(f"[{now - 3600}, {now - 86400}].map((t) => m.formatWhen(t, new Date({now * 1000})))")
    assert "46" in today and "25" not in today and "46" in yesterday and "25" in yesterday  # written as the computer writes times
    assert look({**READY, "at": now - 3600}) == f"A newer Bridge is ready. (as of {today})"
    assert look({**READY, "at": now - 86400}) == f"A newer Bridge is ready. (as of {yesterday})"
    assert look(None) == "Bridge has not looked yet."
    assert look(READY, False) == ""


# ---- the usage of two computers ----

NOW = 1798300000  # 2026-12-26 15:46:40 UTC
HERE = {"id": None, "name": "", "at": NOW, "today": {"dollars": 1.0, "unknown_turns": 0, "turns": 1}, "month_by_harness": {"claude": {"dollars": 12.4, "unknown_turns": 0, "turns": 9}, "codex": {"quota_dollars": 1.0, "unknown_turns": 0, "turns": 3}}}
TOWER = {"id": "f" * 32, "name": "tower", "at": NOW - 3600, "today": {"dollars": 0.5, "unknown_turns": 1, "turns": 2}, "month_by_harness": {"claude": {"dollars": 3.1, "unknown_turns": 1, "turns": 4}, "opencode": {"quota_dollars": 0.7, "unknown_turns": 0, "turns": 5}}}
SUMMARY = {
    "today": {"dollars": 1.5, "unknown_turns": 1, "turns": 3},
    "month": {"dollars": 15.5, "unknown_turns": 1, "turns": 13},
    "month_by_harness": {
        "claude": {"dollars": 15.5, "unknown_turns": 1, "turns": 13, "bridge_dollars": 2.4, "external_dollars": 10.0},
        "opencode": {"quota_dollars": 0.7, "unknown_turns": 0, "turns": 5},
        "codex": {"quota_dollars": 1.0, "unknown_turns": 0, "turns": 3},
    },
    "monthly_spend_cap": 100,
    "computers": [HERE, TOWER],
    "swap": {"kind": "ok", "said": "Counted together with tower.", "at": NOW - 3600},
}


def _status(summary: dict[str, Any]) -> dict[str, dict[str, str]]:
    """The segments of the statusline, by their kind, and the label in the sidebar."""
    code = f"(() => {{ m.store.absent = {{ claude: {{ name: 'Claude Code' }} }}; m.setUsageSummary({json.dumps(summary)}); const segs = m.formatStatuslineSegments({{ folder: '/x', harness: 'claude', usageSummary: m.store.usageSummary }}); return {{ segs, label: m.store.todaySpendLabel, title: m.todayByComputer(m.store.usageSummary, new Date({NOW * 1000})) }}; }})()"
    said = _say(code)
    return {**{s["kind"]: s for s in said["segs"]}, "today": {"text": said["label"], "title": said["title"]}}


def test_the_statusline_shows_the_sum_and_names_the_parts() -> None:
    at = _say(f"m.formatWhen({NOW - 3600})")
    said = _status(SUMMARY)
    assert said["month-claude"]["text"] == "claude: $15.50/100 (16%) +1?"  # the cap counts the sum
    assert f"this computer $12.40 (Bridge: $2.40 · Local Claude Code: $10.00) · tower $3.10 (as of {at})" in said["month-claude"]["title"]
    assert said["month-opencode"]["text"] == "opencode: ~$0.70" and f"this computer $0.00 · tower $0.70 (as of {at})" in said["month-opencode"]["title"]
    assert f"this computer $1.00 · tower $0.00 (as of {at})" in said["month-codex"]["title"]
    for kind in ("month-opencode", "month-codex"):
        assert "on this PC" not in said[kind]["title"] and "on all your computers" in said[kind]["title"]
    assert said["today"]["text"] == "$1.50 (+1?) · today"
    assert said["today"]["title"].startswith("this computer $1.00 · tower $0.50 (as of ")


def test_agys_limits_stand_beside_the_sum_of_two_computers() -> None:
    limits = {"source": "log", "as_of": NOW - 60, "windows": [{"label": "Gemini Models · 5h", "group": "Gemini Models", "window": "5h", "minutes": 300, "used_percent": 22.94, "resets_at": 4_000_000_000}]}
    agy = {"dollars": 0.9, "unknown_turns": 0, "turns": 2, "limits": limits}
    here = {**HERE, "month_by_harness": {**HERE["month_by_harness"], "agy": {"dollars": 0.9, "unknown_turns": 0, "turns": 2}}}
    said = _status({**SUMMARY, "month_by_harness": {**SUMMARY["month_by_harness"], "agy": agy}, "computers": [here, TOWER]})["month-agy"]
    assert said["text"] == "agy: Gemini 5h 23% used · ~$0.90"
    assert said["title"].startswith("Gemini 5h resets ") and "Gemini Models: 5h 22.94% used" in said["title"] and "Last known limits, as of " in said["title"]
    assert f"this computer $0.90 · tower $0.00 (as of {_say(f'm.formatWhen({NOW - 3600})')})" in said["title"]


def test_with_one_computer_the_statusline_is_as_before() -> None:
    alone = {key: value for key, value in SUMMARY.items() if key not in ("computers", "swap")}
    said, also = _status(alone), _status({**alone, "computers": [], "swap": {"kind": "off", "said": "", "at": 0}})
    assert said == also
    assert said["month-claude"]["title"].startswith("Claude month-to-date: $15.50 (Bridge: $2.40 · Local Claude Code: $10.00) against $100 cap")
    assert "computer" not in json.dumps(said) and "on this PC" in said["month-codex"]["title"] and said["today"]["title"] == ""


def test_figures_that_are_old_or_unknown_are_no_zero() -> None:
    old = {**TOWER, "at": NOW - 40 * 86400, "today": None, "month_by_harness": {}}
    when = _say(f"m.formatWhen({old['at']})")
    said = _status({**SUMMARY, "computers": [HERE, old]})
    assert f"tower — (as of {when})" in said["month-claude"]["title"] and f"tower — (as of {when})" in said["today"]["title"]
    unknown = {**TOWER, "today": {"dollars": None, "unknown_turns": 2, "turns": 2}, "month_by_harness": {"claude": {"dollars": None, "unknown_turns": 2, "turns": 2}}}
    said = _status({**SUMMARY, "computers": [HERE, unknown]})
    assert "tower — (as of" in said["month-claude"]["title"] and "tower — (as of" in said["today"]["title"]


def test_a_month_that_the_other_one_has_not_told_of_yet() -> None:
    """Claude's month began anew by UTC, and what the other one said is of the last one. The rest of it still holds."""
    when = _say(f"m.formatWhen({NOW - 3600})")
    said = _status({**SUMMARY, "computers": [HERE, {**TOWER, "month_by_harness": {**TOWER["month_by_harness"], "claude": None}}]})
    assert f"tower — (as of {when})" in said["month-claude"]["title"]
    assert f"tower $0.70 (as of {when})" in said["month-opencode"]["title"] and f"tower $0.00 (as of {when})" in said["month-codex"]["title"]


def test_what_the_last_swap_said() -> None:
    line = lambda swap, computers=(): _say(f"m.swapLine({json.dumps(swap)}, {json.dumps(list(computers))}, new Date({NOW * 1000}))")  # noqa: E731
    at = _say(f"m.formatWhen({NOW - 60}, new Date({NOW * 1000}))")
    assert line({"kind": "ok", "said": "Counted together with tower.", "at": NOW - 60}, [HERE, TOWER]) == f"Counted together with tower. (as of {at})"
    assert line({"kind": "failed", "said": "tower could not be reached.", "at": NOW - 60}) == f"tower could not be reached. (as of {at})"
    assert line({"kind": "off", "said": "", "at": 0}) == "" == line(None)
    asked = _say(f"m.formatWhen({NOW - 3600}, new Date({NOW * 1000}))")
    assert line({"kind": "off", "said": "", "at": 0}, [HERE, TOWER]) == f"Counted together with tower, which asks this computer. (as of {asked})"
