"""CodexTracker joins the log importer and the limits lookup (ON-032). Never runs codex."""
from __future__ import annotations

import asyncio

import pytest

import bridge.codex_tracker as codex_tracker
from bridge.codex_limits import CodexLimitsError
from bridge.codex_tracker import CodexTracker


class StubImporter:
    def __init__(self, changed=0, limits=None, limits_at=None):
        self.changed = changed
        self.latest_limits = limits
        self.latest_limits_at = limits_at

    def scan(self):
        return self.changed


def raw(used):
    return {"primary": {"used_percent": used, "window_minutes": 300, "resets_at": 9_000}}


def live(used, as_of):
    window = {"label": "5h", "minutes": 300, "used_percent": used, "resets_at": 9_000.0}
    return {"source": "live", "as_of": as_of, "windows": [window]}


@pytest.fixture
def lookup(monkeypatch):
    answers = []

    async def fake(argv):
        assert argv == ["codex", "app-server"]
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(codex_tracker, "read_live_limits", fake)
    return answers


def tracker(importer):
    return CodexTracker(importer, ["codex", "app-server"])


def shown(t, now=1_000):
    limits = t.limits(now)
    return limits and (limits["source"], limits["as_of"], limits["windows"][0]["used_percent"])


def test_import_reports_change():
    assert asyncio.run(tracker(StubImporter(changed=2)).import_logs()) is True
    assert asyncio.run(tracker(StubImporter(changed=0)).import_logs()) is False


def test_nothing_known_yet():
    assert tracker(StubImporter()).limits(0) is None


def test_live_reading_wins_and_reports_change_once(lookup):
    t = tracker(StubImporter(limits=raw(50), limits_at=900.0))
    assert shown(t) == ("log", 900.0, 50)
    lookup += [live(89, 500.0), live(89, 800.0), live(88, 900.0)]
    assert asyncio.run(t.refresh_limits()) is True
    assert shown(t) == ("live", 500.0, 89)
    assert asyncio.run(t.refresh_limits()) is False
    assert asyncio.run(t.refresh_limits()) is True


def test_failed_lookup_falls_back_to_the_newest_reading(lookup):
    importer = StubImporter(limits=raw(50), limits_at=100.0)
    t = tracker(importer)
    lookup += [live(89, 500.0), CodexLimitsError("signed out")]
    asyncio.run(t.refresh_limits())
    assert asyncio.run(t.refresh_limits()) is True
    assert shown(t) == ("log", 500.0, 89)
    importer.latest_limits, importer.latest_limits_at = raw(20), 700.0
    assert shown(t) == ("log", 700.0, 20)


def test_expired_window_is_unknown(lookup):
    t = tracker(StubImporter(limits=raw(50), limits_at=100.0))
    assert shown(t, now=9_000) == ("log", 100.0, None)
