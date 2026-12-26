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
const m = { ...(await import("%s")), ...(await import("%s")) };
console.log(JSON.stringify(%s));
"""


def _say(code: str) -> Any:
    node = shutil.which("node")
    if node is None:
        pytest.skip("needs Node")
    done = subprocess.run([node, "--input-type=module", "-e", _PAGE % ((JS / "store.js").as_uri(), (JS / "computers.js").as_uri(), code)], capture_output=True, text=True, encoding="utf-8", timeout=20, env={**os.environ, "TZ": "UTC"})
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


def test_what_the_last_look_said() -> None:
    now = 1798300000  # 2026-12-26 15:46:40 UTC
    look = lambda state, on=True: _say(f"m.lookLine({json.dumps(state)}, {json.dumps(on)}, new Date({now * 1000}))")  # noqa: E731
    today, yesterday = _say(f"[{now - 3600}, {now - 86400}].map((t) => m.formatWhen(t, new Date({now * 1000})))")
    assert "46" in today and "25" not in today and "46" in yesterday and "25" in yesterday  # written as the computer writes times
    assert look({**READY, "at": now - 3600}) == f"A newer Bridge is ready. (as of {today})"
    assert look({**READY, "at": now - 86400}) == f"A newer Bridge is ready. (as of {yesterday})"
    assert look(None) == "Bridge has not looked yet."
    assert look(READY, False) == ""
