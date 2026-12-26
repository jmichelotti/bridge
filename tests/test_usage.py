"""What this computer has used (ON-044): the counting that `usage_summary` answers with, taken out of the service."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bridge import usage
from bridge.ledger import Ledger
from bridge.usage import Counter

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"
NOW = datetime(2026, 12, 26, 12, 0, 0)  # by this computer's clock


def at(day: int, hour: int = 9, month: int = 12) -> float:
    return datetime(2026, month, day, hour).timestamp()


def fill(ledger: Ledger) -> None:
    """Turns of every harness: of today, of this month and of the last one, paid, on a plan, and of unknown cost."""
    turns: list[tuple[float, str, str, str, float | None, str]] = [
        (at(26), "c1", "claude", "claude-x", 1.25, "reported"),
        (at(3), "c2", "claude", "claude-x", 2.5, "reported"),
        (at(4), "c2", "claude", "claude-x", None, "unknown"),
        (at(20, month=11), "c0", "claude", "claude-x", 99.0, "reported"),
        (at(26), "a1", "agy", "gemini-4-hydrogen", 0.5, "estimated"),
        (at(5), "a1", "agy", "nobody-knows", None, "unknown"),
        (at(20, month=11), "a0", "agy", "gemini-4-hydrogen", 88.0, "estimated"),
        (at(26), "o1", "opencode", "opencode-go/deepseek", 0.03, "subscription"),
        (at(26), "o1", "opencode", "opencode-go/free", None, "unknown"),
        (at(6), "o2", "opencode", "other/paid", 0.7, "reported"),
        (at(6), "o2", "opencode", "other/new", None, "unknown"),
        (at(26), "v1", "vibe", "mistral-x", 0.2, "subscription"),
        (at(7), "v1", "vibe", "mistral-y", None, "unknown"),
    ]
    for ts, session, harness, model, dollars, source in turns:
        said = {"model": model, "input": 1000, "output": 100, "cache_read": 10, "cache_write": 1, "thinking": 5, "dollars": dollars, "dollars_source": source}
        ledger.record(session, "E:/dev/x", harness, "high", said, ts, harness_session_id=f"h-{session}")
    logs = ((1, at(26), 0.4), (2, at(8), 0.6), (3, at(8), None), (4, at(20, month=11), 77.0))
    same = {"session_id": "x", "folder": "E:/dev/x", "harness": "codex", "model": "gpt-x", "effort": "low", "input": 5, "output": 6, "cache_read": 0, "cache_write": 0, "thinking": 0, "dollars_source": "subscription", "harness_session_id": "thread"}
    ledger.import_turns([{**same, "import_key": f"codex:{n}", "ts": ts, "dollars": dollars} for n, ts, dollars in logs])


class Limits:
    def __init__(self, name: str) -> None:
        self._name = name

    def limits(self, _now: float) -> dict[str, Any]:
        return {"windows": [self._name]}


class Go(Limits):
    async def month(self, since: float) -> Any:
        assert since == at(1, 0)
        return SimpleNamespace(dollars=3.5, unpriced=2, turns=40)


@pytest.fixture()
def transcripts(monkeypatch: pytest.MonkeyPatch) -> list[set[str]]:
    """What Claude Code did outside Bridge. Gives the sessions that were left out, call by call."""
    left_out: list[set[str]] = []

    class Spend:
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def get(self, _folder: Path, *, now: datetime, exclude_session_ids: set[str]) -> dict[str, Any]:
            assert now == NOW.astimezone(timezone.utc)
            left_out.append(set(exclude_session_ids))
            return {"dollars": 10.0, "unknown_turns": 3, "turns": 20}

    monkeypatch.setattr(usage, "ClaudeSpendCache", Spend)
    return left_out


CLAUDE = {"dollars": 13.75, "unknown_turns": 4, "turns": 23, "bridge_dollars": 3.75, "bridge_turns": 3, "external_dollars": 10.0, "external_unknown_turns": 3, "external_turns": 20}
AGY = {"dollars": 0.5, "unknown_turns": 1, "turns": 2}


def test_every_harness(tmp_path: Path, transcripts: list[set[str]]) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    fill(ledger)
    there = {"claude", "agy", "opencode", "codex", "vibe"}
    counter = Counter(
        ledger, tmp_path, harnesses=lambda: there, open_claude_chats=lambda: [("c2", "h-new"), ("c9", "h-elsewhere"), ("c1", None)],
        codex=Limits("codex"), claude_limits=Limits("claude"), vibe=Limits("vibe"), opencode=Go("go"),
    )
    assert counter.has_plan_usage() is True
    # Recorded from the service on the day before the counting moved here (`usage_summary`, 2026-12-26).
    assert asyncio.run(counter.summary(NOW)) == {
        "today": {"dollars": 1.75, "unknown_turns": 0, "turns": 6, "quota_dollars": 0.63, "untokened_turns": 0},
        "month": {"dollars": 4.95, "unknown_turns": 3, "turns": 14, "quota_dollars": 1.23, "untokened_turns": 0},
        "month_by_harness": {
            "claude": {**CLAUDE, "limits": {"windows": ["claude"]}},
            "agy": AGY,
            "opencode": {"quota_dollars": 3.5, "unknown_turns": 2, "turns": 40, "limits": {"windows": ["go"]}},
            "codex": {"quota_dollars": 1.0, "unknown_turns": 1, "turns": 3, "limits": {"windows": ["codex"]}},
            "vibe": {"quota_dollars": 0.2, "unknown_turns": 1, "turns": 2, "limits": {"windows": ["vibe"]}},
        },
    }
    # What Bridge itself has recorded is not counted a second time, nor an open chat whose number changed since.
    assert transcripts == [{"h-c1", "h-c2", "h-new"}]


def test_a_computer_with_claude_only(tmp_path: Path, transcripts: list[set[str]]) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    fill(ledger)
    counter = Counter(ledger, tmp_path, harnesses=lambda: {"claude"})
    assert counter.has_plan_usage() is False
    assert asyncio.run(counter.summary(NOW)) == {
        "today": {"dollars": 1.75, "unknown_turns": 1, "turns": 6},
        "month": {"dollars": 4.95, "unknown_turns": 6, "turns": 14},
        "month_by_harness": {"claude": CLAUDE, "agy": AGY},
    }


def test_agy_is_named_only_where_it_is_or_was(tmp_path: Path, transcripts: list[set[str]]) -> None:
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    names = lambda *there: list(asyncio.run(Counter(ledger, tmp_path, harnesses=lambda: set(there)).summary(NOW))["month_by_harness"])  # noqa: E731
    assert names("claude") == ["claude"] and names("claude", "agy") == ["claude", "agy"]


# ---- together with another computer ----


@pytest.mark.parametrize(
    ("here", "there", "both"),
    [
        ({"dollars": 1.5, "unknown_turns": 1, "turns": 4}, {"dollars": 2.0, "unknown_turns": 0, "turns": 3}, {"dollars": 3.5, "unknown_turns": 1, "turns": 7}),
        ({"dollars": None, "unknown_turns": 3, "turns": 3}, {"dollars": 5.0, "unknown_turns": 0, "turns": 2}, {"dollars": 5.0, "unknown_turns": 3, "turns": 5}),
        ({"dollars": None, "unknown_turns": 3, "turns": 3}, {"dollars": None, "unknown_turns": 1, "turns": 1}, {"dollars": None, "unknown_turns": 4, "turns": 4}),
        ({"dollars": 1.0, "unknown_turns": 0, "turns": 1}, None, {"dollars": 1.0, "unknown_turns": 0, "turns": 1}),
        ({"dollars": 1.0, "unknown_turns": 0, "turns": 1}, {"dollars": 1.0, "quota_dollars": 0.5, "unknown_turns": 0, "turns": 2}, {"dollars": 2.0, "quota_dollars": 0.5, "unknown_turns": 0, "turns": 3}),
        ({"quota_dollars": 1.0, "unknown_turns": 0, "turns": 1, "limits": {"windows": []}}, {"quota_dollars": 0.5, "unknown_turns": 0, "turns": 1}, {"quota_dollars": 1.5, "unknown_turns": 0, "turns": 2, "limits": {"windows": []}}),
    ],
)
def test_adding_up(here: dict[str, Any], there: dict[str, Any] | None, both: dict[str, Any]) -> None:
    before = dict(here)
    assert usage.add(here, there) == both
    assert here == before


def test_the_sum_of_two_computers() -> None:
    one = {"today": {"dollars": 1.0, "unknown_turns": 0, "turns": 1}, "month": {"dollars": 9.0, "unknown_turns": 0, "turns": 9}, "month_by_harness": {"claude": {**CLAUDE, "limits": {"windows": ["claude"]}}, "agy": AGY}}
    other = {
        "id": "x", "name": "tower", "at": 5.0,
        "today": {"dollars": 0.5, "quota_dollars": None, "unknown_turns": 1, "turns": 2}, "month": {"dollars": 1.0, "unknown_turns": 0, "turns": 1},
        "month_by_harness": {"claude": {"dollars": 3.1, "unknown_turns": 0, "turns": 5}, "codex": {"quota_dollars": 2.0, "unknown_turns": 1, "turns": 6}},
    }
    both = usage.together(one, [other])
    assert both["today"] == {"dollars": 1.5, "quota_dollars": None, "unknown_turns": 1, "turns": 3} and both["month"]["dollars"] == 10.0
    assert list(both["month_by_harness"]) == ["claude", "agy", "codex"]
    assert both["month_by_harness"]["claude"] == {**CLAUDE, "dollars": 16.85, "unknown_turns": 4, "turns": 28, "limits": {"windows": ["claude"]}}
    assert both["month_by_harness"]["codex"] == {"quota_dollars": 2.0, "unknown_turns": 1, "turns": 6}
    # Each part by itself, this computer first.
    here, there = both["computers"]
    assert (here["id"], here["today"]["dollars"], here["month_by_harness"]["claude"]) == (None, 1.0, {"dollars": 13.75, "unknown_turns": 4, "turns": 23})
    assert there == {"id": "x", "name": "tower", "at": 5.0, "today": other["today"], "month_by_harness": other["month_by_harness"]}
    assert usage.together(one, []) == {**one, "computers": []}
    # A plan whose use could not be read here is no zero in the sum either.
    unread = {**one, "month_by_harness": {"opencode": {"quota_dollars": None, "unknown_turns": 0, "turns": 1, "limits": None}}}
    known = {**other, "month_by_harness": {"opencode": {"quota_dollars": 3.0, "unknown_turns": 0, "turns": 5}}}
    both = usage.together(unread, [known])
    assert both["month_by_harness"]["opencode"] == {"quota_dollars": 3.0, "unknown_turns": 1, "turns": 6, "limits": None}
    assert both["computers"][0]["month_by_harness"]["opencode"] == {"quota_dollars": None, "unknown_turns": 1, "turns": 1}
    assert usage.together(unread, [])["month_by_harness"] == unread["month_by_harness"]  # alone it shows a dash already
    # Yesterday's figures of the other one are not in the sum, and neither are those of last month.
    old = {**other, "today": None, "month": None, "month_by_harness": {}}
    alone = usage.together(one, [old])
    assert len(alone.pop("computers")) == 2 and alone == one
