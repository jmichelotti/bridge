import asyncio
import json

import pytest

from bridge import agy_limits


def reply(fraction=0.75):
    return json.dumps({"command": {"name": "usage", "data": {"groups": [
        {"name": "Gemini Models", "buckets": [
            {"window": "weekly", "remaining_fraction": fraction, "reset_time": "2027-01-07T13:46:27Z"},
            {"window": "5h", "remaining_fraction": 1},
        ]},
        {"name": "Claude and GPT models", "buckets": [{"window": "5h", "remaining_fraction": 0}]},
    ]}}})


def test_group_limits_and_expiry(monkeypatch):
    answers = iter([(0, reply()), (1, "private error")])

    async def ask(argv, job):
        assert argv == ["agy", "usage", "--json"]
        return next(answers)

    monkeypatch.setattr(agy_limits, "ask_program", ask)
    monkeypatch.setattr(agy_limits.system, "harness_job", object)
    tracker = agy_limits.AgyLimits("agy")
    assert asyncio.run(tracker.refresh_limits())
    windows = tracker.limits(0)["windows"]
    assert [w["used_percent"] for w in windows] == [25, 0, 100]
    assert [w["minutes"] for w in windows] == [10080, 300, 300]
    assert [(w["group"], w["window"]) for w in windows] == [("Gemini Models", "weekly"), ("Gemini Models", "5h"), ("Claude and GPT models", "5h")]
    assert [w["label"] for w in windows] == [f'{w["group"]} · {w["window"]}' for w in windows]
    assert tracker.limits(windows[0]["resets_at"])["windows"][0]["used_percent"] is None
    assert asyncio.run(tracker.refresh_limits())
    assert tracker.limits(0)["source"] == "log"


@pytest.mark.parametrize("bad", [None, True, -1, 2, "0", float("nan")])
def test_invalid_quota_is_not_zero(bad):
    assert agy_limits.windows_from(reply(bad))[0]["used_percent"] is None
