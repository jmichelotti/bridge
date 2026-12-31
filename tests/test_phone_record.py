"""The numbers of the acts a phone has asked for, and how each ended (Task 9)."""

from __future__ import annotations

import os
import sqlite3
import stat

import pytest

from bridge import phone_record
from bridge.phone_record import PhoneRecord

ONE = "8f1c2d3e-4a5b-4c6d-8e7f-000000000001"
TWO = "8f1c2d3e-4a5b-4c6d-8e7f-000000000002"


def record(tmp_path) -> PhoneRecord:
    return PhoneRecord(tmp_path / "phone.sqlite")


def test_a_number_is_taken_once_and_its_end_is_read(tmp_path):
    kept = record(tmp_path)
    assert kept.of(ONE) is None
    assert kept.take(ONE, "send", "a1b2c3d4e5f6") is True
    assert kept.take(ONE, "stop", None) is False
    assert kept.of(ONE) == {"action_id": ONE, "state": "taken", "code": None, "words": None, "result": None}
    kept.end(ONE, "done", None, None, {"queued": True})
    assert kept.of(ONE) == {"action_id": ONE, "state": "done", "code": None, "words": None, "result": {"queued": True}}
    kept.take(TWO, "send", None)
    kept.end(TWO, "refused", "queue_changed", "Another message is waiting.", None)
    assert kept.of(TWO) == {"action_id": TWO, "state": "refused", "code": "queue_changed", "words": "Another message is waiting.", "result": None}


def test_what_was_taken_and_not_ended_is_unknown_after_the_next_start(tmp_path):
    before = record(tmp_path)  # a Bridge that is killed: nothing is closed
    before.take(ONE, "send", "c")
    before.take(TWO, "stop", "c")
    before.end(TWO, "done", None, None, {})
    after = record(tmp_path)
    assert after.of(ONE)["state"] == "taken"
    after.recover()
    assert after.of(ONE) == {"action_id": ONE, "state": "unknown", "code": None, "words": None, "result": None}
    assert after.of(TWO)["state"] == "done"
    assert after.take(ONE, "send", "c") is False  # never done again


def test_a_number_is_kept_for_30_days(tmp_path, monkeypatch):
    kept = record(tmp_path)
    now = 1_800_000_000
    monkeypatch.setattr(phone_record.time, "time", lambda: now - 30 * 86400 - 5)
    kept.take(ONE, "stop", "c")
    monkeypatch.setattr(phone_record.time, "time", lambda: now - 30 * 86400 + 5)
    kept.take(TWO, "stop", "c")
    monkeypatch.setattr(phone_record.time, "time", lambda: now)
    assert kept.of(ONE) is not None  # only a start takes it away
    kept.recover()
    assert kept.of(ONE) is None and kept.of(TWO) is not None


def test_a_row_has_the_act_the_chat_and_the_time(tmp_path, monkeypatch):
    monkeypatch.setattr(phone_record.time, "time", lambda: 1_800_000_000.7)
    record(tmp_path).take(ONE, "rename", "chat-1")
    with sqlite3.connect(tmp_path / "phone.sqlite") as db:
        assert db.execute("SELECT action_id, act, chat, at, state FROM acts").fetchall() == [(ONE, "rename", "chat-1", 1_800_000_000, "taken")]


def test_it_is_written_to_the_disk_before_it_counts(tmp_path, monkeypatch):
    asked = []
    real = sqlite3.connect

    def connect(*args, **how):
        db = real(*args, **how)
        db.set_trace_callback(asked.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", connect)
    record(tmp_path).take(ONE, "stop", None)
    assert any("synchronous=FULL" in s for s in asked)


@pytest.mark.skipif(os.name == "nt", reason="Windows: the data folder is in the user's profile, which others cannot read")
def test_only_its_user_reads_the_file(tmp_path):
    before = os.umask(0o022)
    try:
        record(tmp_path).take(ONE, "stop", None)
    finally:
        os.umask(before)
    assert stat.S_IMODE((tmp_path / "phone.sqlite").stat().st_mode) == 0o600


def test_a_number_that_cannot_be_written_raises(tmp_path, monkeypatch):
    kept = record(tmp_path)

    def full(*_args, **_how):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(sqlite3, "connect", full)
    with pytest.raises(sqlite3.Error):
        kept.take(ONE, "send", None)
