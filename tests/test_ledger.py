import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from bridge.ledger import Ledger

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"


def test_reported_dollars_rows_sum(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 11, 10, 0, 0).timestamp()
    ledger.record(
        "s1",
        r"E:\dev\demoapp",
        "claude",
        "high",
        {
            "model": "claude-opus-4-6",
            "input": 1000,
            "output": 500,
            "cache_read": 2000,
            "cache_write": 100,
            "thinking": 50,
            "dollars": 0.12,
            "dollars_source": "reported",
        },
        ts,
    )
    ledger.record(
        "s1",
        r"E:\dev\demoapp",
        "claude",
        "high",
        {
            "model": "claude-opus-4-6",
            "input": 2000,
            "output": 300,
            "cache_read": 0,
            "cache_write": 0,
            "thinking": 0,
            "dollars": 0.08,
            "dollars_source": "reported",
        },
        ts + 60,
    )
    rows = ledger.totals(ts - 1, "harness")
    assert len(rows) == 1
    row = rows[0]
    assert row["key"] == "claude"
    assert row["turns"] == 2
    assert row["input"] == 3000
    assert row["output"] == 800
    assert row["cache_read"] == 2000
    assert row["cache_write"] == 100
    assert row["thinking"] == 50
    assert row["dollars"] == pytest.approx(0.20)
    assert row["unknown_turns"] == 0


def test_agy_priced_model_estimated_from_prices_json(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    # gemini-4-neon (from 2026-01-01): input=$3/1M, cache_read=$0.15/1M, output=$15/1M
    ts = datetime(2026, 12, 11, 12, 0, 0).timestamp()
    ledger.record(
        "s2",
        r"E:\dev\sample_repo",
        "agy",
        "low",
        {
            "model": "gemini-4-neon",
            "input": 1_000_000,
            "output": 100_000,
            "cache_read": 2_000_000,
            "cache_write": 0,
            "thinking": 100_000,
            "dollars": None,
            "dollars_source": "unknown",
        },
        ts,
    )
    # Expected: 1M * $3 + 2M * $0.15 + (0.1M + 0.1M) * $15 = 3.0 + 0.3 + 3.0 = $6.30
    rows = ledger.totals(ts - 1, "model")
    assert len(rows) == 1
    assert rows[0]["key"] == "gemini-4-neon"
    assert rows[0]["dollars"] == pytest.approx(6.30)
    assert rows[0]["unknown_turns"] == 0


def test_unpriced_model_gives_none_dollars_and_unknown_turn(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 11, 12, 0, 0).timestamp()
    ledger.record(
        "s3",
        r"E:\dev\bridge",
        "agy",
        "low",
        {
            "model": "gemini-pro-orchestrator",
            "input": 5000,
            "output": 1000,
            "cache_read": 0,
            "cache_write": 0,
            "thinking": 0,
            "dollars": None,
            "dollars_source": "unknown",
        },
        ts,
    )
    rows = ledger.totals(ts - 1, "model")
    assert len(rows) == 1
    assert rows[0]["dollars"] is None
    assert rows[0]["unknown_turns"] == 1
    assert rows[0]["turns"] == 1


def test_cancelled_turn_with_none_input_is_unknown(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 11, 12, 0, 0).timestamp()
    ledger.record(
        "s4",
        r"E:\dev\bridge",
        "agy",
        "low",
        {
            "model": "gemini-4-neon",
            "input": None,
            "output": None,
            "cache_read": None,
            "cache_write": None,
            "thinking": None,
            "dollars": None,
            "dollars_source": "unknown",
        },
        ts,
    )
    rows = ledger.totals(ts - 1, "folder")
    assert len(rows) == 1
    assert rows[0]["dollars"] is None
    assert rows[0]["unknown_turns"] == 1
    assert rows[0]["turns"] == 1


def test_totals_group_by_day_buckets_by_local_date(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts_day1 = datetime(2026, 12, 10, 23, 30, 0).timestamp()
    ts_day2 = datetime(2026, 12, 11, 0, 30, 0).timestamp()
    usage = {
        "model": "claude-haiku-4-5",
        "input": 100,
        "output": 50,
        "cache_read": 0,
        "cache_write": 0,
        "thinking": 0,
        "dollars": 0.01,
        "dollars_source": "reported",
    }
    ledger.record("s1", r"E:\dev\a", "claude", "low", usage, ts_day1)
    ledger.record("s1", r"E:\dev\a", "claude", "low", usage, ts_day2)

    rows = ledger.totals(ts_day1 - 1, "day")
    keys = {r["key"]: r for r in rows}
    assert set(keys.keys()) == {"2026-12-10", "2026-12-11"}
    assert keys["2026-12-10"]["turns"] == 1
    assert keys["2026-12-11"]["turns"] == 1


def test_session_totals_and_range_totals_handle_mixed_unknown_and_empty(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)

    # Verify idx_turns_session index exists
    conn = ledger._connect()
    try:
        idx_names = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='turns'"
            ).fetchall()
        }
    finally:
        conn.close()
    assert "idx_turns_session" in idx_names

    # Zero turns
    assert ledger.session_totals("missing-session") == {
        "dollars": None,
        "unknown_turns": 0,
        "turns": 0,
    }
    assert ledger.range_totals(0.0) == {
        "dollars": None,
        "unknown_turns": 0,
        "turns": 0,
    }

    ts1 = datetime(2026, 12, 1, 9, 0, 0).timestamp()
    ts2 = datetime(2026, 12, 11, 10, 0, 0).timestamp()

    # Session A: 1 known turn + 1 unknown turn
    ledger.record(
        "sess-a",
        r"E:\dev\bridge",
        "claude",
        "high",
        {
            "model": "claude-sonnet-4-6",
            "input": 1000,
            "output": 200,
            "cache_read": 0,
            "cache_write": 0,
            "thinking": 0,
            "dollars": 0.25,
            "dollars_source": "reported",
        },
        ts1,
    )
    ledger.record(
        "sess-a",
        r"E:\dev\bridge",
        "agy",
        "low",
        {
            "model": "unpriced-model-x",
            "input": 500,
            "output": 100,
            "cache_read": 0,
            "cache_write": 0,
            "thinking": 0,
            "dollars": None,
            "dollars_source": "unknown",
        },
        ts2,
    )

    # Session B: all unknown turns (dollars MUST remain None, never 0.0)
    ledger.record(
        "sess-b",
        r"E:\dev\bridge",
        "agy",
        "low",
        {
            "model": "unpriced-model-x",
            "input": None,
            "output": None,
            "cache_read": None,
            "cache_write": None,
            "thinking": None,
            "dollars": None,
            "dollars_source": "unknown",
        },
        ts2 + 10,
    )

    tot_a = ledger.session_totals("sess-a")
    assert tot_a["dollars"] == pytest.approx(0.25)
    assert tot_a["unknown_turns"] == 1
    assert tot_a["turns"] == 2

    tot_b = ledger.session_totals("sess-b")
    assert tot_b["dollars"] is None
    assert tot_b["unknown_turns"] == 1
    assert tot_b["turns"] == 1

    # Range covering both timestamps
    all_range = ledger.range_totals(ts1 - 1)
    assert all_range["dollars"] == pytest.approx(0.25)
    assert all_range["unknown_turns"] == 2
    assert all_range["turns"] == 3

    # Range covering only ts2 (only unknown turns in window -> dollars must be None)
    recent_range = ledger.range_totals(ts2 - 1)
    assert recent_range["dollars"] is None
    assert recent_range["unknown_turns"] == 2
    assert recent_range["turns"] == 2

    # Per-harness filtering on range_totals
    claude_range = ledger.range_totals(ts1 - 1, harness="claude")
    assert claude_range == {"dollars": pytest.approx(0.25), "unknown_turns": 0, "turns": 1}
    agy_range = ledger.range_totals(ts1 - 1, harness="agy")
    assert agy_range == {"dollars": None, "unknown_turns": 2, "turns": 2}


def test_ledger_migrates_and_tracks_harness_session_ids(tmp_path):
    import sqlite3

    db_path = tmp_path / "legacy.sqlite"
    # Create legacy table without harness_session_id column
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts REAL NOT NULL,
            session_id TEXT NOT NULL,
            folder TEXT NOT NULL,
            harness TEXT NOT NULL,
            model TEXT NOT NULL,
            effort TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cache_read_tokens INTEGER,
            cache_write_tokens INTEGER,
            thinking_tokens INTEGER,
            dollars REAL,
            dollars_source TEXT NOT NULL
        )
        """
    )
    conn.commit()
    conn.close()

    ledger = Ledger(db_path, PRICES)
    ts = datetime(2026, 12, 11, 12, 0, 0).timestamp()
    ledger.record(
        "s1",
        r"E:\dev\bridge",
        "claude",
        "high",
        {
            "model": "claude-opus-5-5",
            "input": 1000,
            "output": 200,
            "dollars": 0.15,
            "dollars_source": "reported",
        },
        ts,
        harness_session_id="claude-uuid-abc",
    )
    ledger.record(
        "s2",
        r"E:\dev\bridge",
        "agy",
        "low",
        {
            "model": "gemini-4-hydrogen",
            "input": 1000,
            "output": 200,
            "dollars": None,
            "dollars_source": "unknown",
        },
        ts,
        harness_session_id="agy-uuid-xyz",
    )

    assert ledger.harness_session_ids(ts - 1, harness="claude") == {"claude-uuid-abc"}
    assert ledger.harness_session_ids(ts - 1, harness="agy") == {"agy-uuid-xyz"}


@pytest.mark.parametrize("bad_dollars", [float("nan"), float("inf"), float("-inf"), -0.5])
def test_ledger_rejects_nonfinite_or_negative_dollars_as_unknown(tmp_path, bad_dollars: float):
    """ON-013: Ledger must never store NaN, Inf, or negative dollars; mark as unknown instead."""
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 14, 12, 0, 0).timestamp()

    ledger.record(
        "s1",
        r"E:\dev\bridge",
        "claude",
        "high",
        {
            "model": "claude-opus-5-5",
            "input": 1000,
            "output": 200,
            "dollars": 0.42,
            "dollars_source": "reported",
        },
        ts,
    )
    ledger.record(
        "s1",
        r"E:\dev\bridge",
        "claude",
        "high",
        {
            "model": "claude-opus-5-5",
            "input": 1000,
            "output": 200,
            "dollars": bad_dollars,
            "dollars_source": "reported",
        },
        ts + 10,
    )

    sess_tot = ledger.session_totals("s1")
    assert sess_tot["dollars"] == pytest.approx(0.42)
    assert sess_tot["unknown_turns"] == 1
    assert sess_tot["turns"] == 2

    range_tot = ledger.range_totals(ts - 1, harness="claude")
    assert range_tot["dollars"] == pytest.approx(0.42)
    assert range_tot["unknown_turns"] == 1

    grouped = ledger.totals(ts - 1, "harness")
    assert grouped[0]["dollars"] == pytest.approx(0.42)
    assert grouped[0]["unknown_turns"] == 1


def _sub_usage(dollars):
    return {
        "model": "opencode-go/x",
        "input": None,
        "output": None,
        "cache_read": None,
        "cache_write": None,
        "thinking": None,
        "dollars": dollars,
        "dollars_source": "subscription",
    }


def _mixed_ledger(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 11, 10, 0, 0).timestamp()
    ledger.record(
        "s1", r"E:\dev\demoapp", "claude", "high",
        {
            "model": "claude-opus-4-6", "input": 10, "output": 5,
            "cache_read": 0, "cache_write": 0, "thinking": 0,
            "dollars": 1.0, "dollars_source": "estimated",
        },
        ts,
    )
    ledger.record("s2", r"E:\dev\demoapp", "opencode", "low", _sub_usage(0.5), ts + 1)
    return ledger, ts


def test_subscription_row_stored_as_reported_amount(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 11, 10, 0, 0).timestamp()
    ledger.record("s1", r"E:\dev\demoapp", "opencode", "low", _sub_usage(0.004), ts)
    conn = ledger._connect()
    try:
        row = conn.execute("SELECT dollars, dollars_source FROM turns").fetchone()
    finally:
        conn.close()
    assert row == (0.004, "subscription")


def test_subscription_invalid_dollars_unknown(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ts = datetime(2026, 12, 11, 10, 0, 0).timestamp()
    ledger.record("s1", r"E:\dev\demoapp", "opencode", "low", _sub_usage("x"), ts)
    conn = ledger._connect()
    try:
        row = conn.execute("SELECT dollars, dollars_source FROM turns").fetchone()
    finally:
        conn.close()
    assert row == (None, "unknown")


def test_money_totals_exclude_subscription(tmp_path):
    ledger, ts = _mixed_ledger(tmp_path)
    rt = ledger.range_totals(0)
    assert rt["dollars"] == 1.0
    assert rt["turns"] == 2
    assert rt["unknown_turns"] == 0
    assert ledger.session_totals("s2")["dollars"] is None
    by_harness = {r["key"]: r for r in ledger.totals(0, "harness")}
    assert by_harness["claude"]["dollars"] == 1.0
    assert by_harness["opencode"]["dollars"] is None
    assert by_harness["opencode"]["unknown_turns"] == 0


def test_with_quota_adds_fields(tmp_path):
    ledger, ts = _mixed_ledger(tmp_path)
    rt = ledger.range_totals(0, with_quota=True)
    assert rt["quota_dollars"] == 0.5
    assert rt["untokened_turns"] == 1
    assert rt["dollars"] == 1.0
    assert ledger.range_totals(0, harness="claude", with_quota=True)["quota_dollars"] is None
    st = ledger.session_totals("s2", with_quota=True)
    assert st["quota_dollars"] == 0.5
    assert st["untokened_turns"] == 1
    assert st["dollars"] is None
    by_harness = {r["key"]: r for r in ledger.totals(0, "harness", with_quota=True)}
    assert by_harness["opencode"]["quota_dollars"] == 0.5
    assert by_harness["opencode"]["untokened_turns"] == 1
    assert by_harness["claude"]["quota_dollars"] is None
    assert by_harness["claude"]["untokened_turns"] == 0


def test_unpriced_turns_on_a_go_model_are_told_apart(tmp_path):
    """opencode also runs models that are paid by the turn. Only with those is an unknown cost unknown money (ON-042)."""
    ledger, ts = _mixed_ledger(tmp_path)
    for model in ("opencode-go/glm-5.3", "opencode-go/glm-5.3", "anthropic/claude-haiku-5-5", "opencode-gopher/x"):
        ledger.record("s3", "f", "opencode", None, {"model": model, "dollars": None, "dollars_source": "unknown"}, ts)
    total = ledger.range_totals(0, with_quota=True)
    assert (total["unknown_turns"], total["unknown_go_turns"]) == (4, 2)
    rows = {r["key"]: r for r in ledger.totals(0, "harness", with_quota=True)}
    assert (rows["opencode"]["unknown_turns"], rows["opencode"]["unknown_go_turns"], rows["claude"]["unknown_go_turns"]) == (4, 2, 0)


def test_without_quota_keys_unchanged(tmp_path):
    ledger, ts = _mixed_ledger(tmp_path)
    assert set(ledger.range_totals(0)) == {"dollars", "unknown_turns", "turns"}
    assert set(ledger.range_totals(0, harness="claude")) == {"dollars", "unknown_turns", "turns"}
    assert set(ledger.session_totals("s1")) == {"dollars", "unknown_turns", "turns"}
    for row in ledger.totals(0, "harness"):
        assert set(row) == {
            "key", "input", "output", "cache_read", "cache_write",
            "thinking", "dollars", "unknown_turns", "turns",
        }


def _imported_row(**over):
    row = {
        "import_key": "codex:s:t1",
        "ts": 1000.0,
        "session_id": "s",
        "folder": r"C:\dev\example",
        "harness": "codex",
        "model": "gpt-6.3-astra",
        "effort": "medium",
        "input": 100,
        "output": 20,
        "cache_read": 300,
        "cache_write": 0,
        "thinking": 5,
        "dollars": 1.02,
        "dollars_source": "subscription",
        "harness_session_id": "s",
    }
    row.update(over)
    return row


def test_import_turns_is_idempotent_and_updates(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    assert ledger.import_turns([_imported_row()]) == 1
    assert ledger.import_turns([_imported_row()]) == 0
    assert ledger.import_turns([_imported_row(output=50)]) == 1
    rows = ledger.totals(0, "harness")
    assert len(rows) == 1
    assert rows[0]["turns"] == 1
    assert rows[0]["output"] == 50


def test_import_key_added_to_an_existing_ledger(tmp_path):
    path = tmp_path / "ledger.sqlite"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, session_id TEXT NOT NULL,
            folder TEXT NOT NULL, harness TEXT NOT NULL, model TEXT NOT NULL, effort TEXT,
            input_tokens INTEGER, output_tokens INTEGER, cache_read_tokens INTEGER,
            cache_write_tokens INTEGER, thinking_tokens INTEGER, dollars REAL,
            dollars_source TEXT NOT NULL, harness_session_id TEXT
        )
        """
    )
    conn.execute(
        "INSERT INTO turns (ts, session_id, folder, harness, model, dollars, dollars_source)"
        " VALUES (1.0, 'old', 'f', 'claude', 'm', 0.5, 'reported')"
    )
    conn.commit()
    conn.close()

    ledger = Ledger(path, PRICES)
    assert ledger.import_turns([_imported_row()]) == 1
    rows = {r["key"]: r for r in ledger.totals(0, "harness")}
    assert rows["claude"]["dollars"] == pytest.approx(0.5)
    assert rows["codex"]["turns"] == 1


def test_imported_subscription_is_not_money(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ledger.import_turns([_imported_row()])
    totals = ledger.range_totals(0, with_quota=True)
    assert totals["dollars"] is None
    assert totals["quota_dollars"] == pytest.approx(1.02)
    assert totals["unknown_turns"] == 0


def test_thread_totals_include_subagent_rows(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    base = {
        "ts": 1.0, "folder": "f", "harness": "codex", "model": "gpt-6-luna", "effort": "low", "input": 1,
        "output": 1, "cache_read": 0, "cache_write": 0, "thinking": 0, "dollars_source": "subscription",
    }
    ledger.import_turns(
        [
            {**base, "import_key": "a", "session_id": "main", "harness_session_id": "main", "dollars": 0.5},
            {**base, "import_key": "b", "session_id": "kid", "harness_session_id": "main", "dollars": 0.25},
            {**base, "import_key": "c", "session_id": "main", "harness_session_id": "main", "dollars": None},
            {**base, "import_key": "d", "session_id": "x", "harness_session_id": "x", "dollars": 9.0},
        ]
    )
    totals = ledger.thread_totals("codex", "main")
    assert totals["quota_dollars"] == pytest.approx(0.75)
    assert (totals["dollars"], totals["turns"], totals["unknown_turns"]) == (None, 3, 1)
    assert ledger.thread_totals("claude", "main")["turns"] == 0


# ---- helper calls (ON-039) ----

CALL = {
    "id": "h1", "kind": "question", "look_in": "folder", "lead_session": "s1", "lead_turn": "t1", "lead_harness": "claude", "lead_model": "opus",
    "helper_session": "s2", "harness": "vibe", "model": "glm-5-3", "effort": None, "asked_at": 100.0,
}


def test_an_older_ledger_gets_the_helper_table(tmp_path):
    path = tmp_path / "ledger.sqlite"
    Ledger(path, PRICES)
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE helper_calls")
        conn.execute("INSERT INTO turns (ts, session_id, folder, harness, model, dollars_source) VALUES (1, 's', 'f', 'claude', 'm', 'unknown')")
    ledger = Ledger(path, PRICES)
    assert ledger.open_helper_calls() == []
    assert ledger.session_totals("s")["turns"] == 1


def test_helper_calls(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    ledger.helper_opened(CALL)
    [row] = ledger.open_helper_calls()
    assert {k: row[k] for k in CALL} == CALL
    assert all(row[k] is None for k in ("started_at", "ended_at", "outcome", "dollars", "files_changed", "commands"))  # unknown is not zero
    ledger.helper_updated("h1", started_at=101.0, allowed_by="words")
    assert ledger.open_helper_calls()[0]["allowed_by"] == "words"
    ledger.helper_updated("h1", ended_at=140.0, outcome="done", report_chars=12, files_read=3, searches=0, dollars=0.25, dollars_source="subscription")
    assert ledger.open_helper_calls() == []
    with pytest.raises(ValueError, match="colour"):
        ledger.helper_updated("h1", colour="red")
    with pytest.raises(ValueError, match="colour"):
        ledger.helper_opened({**CALL, "id": "h2", "colour": "red"})
    with pytest.raises(sqlite3.IntegrityError):
        ledger.helper_opened(CALL)  # one row per question


# ---- another computer's turns (ON-044) ----

THEIRS = "0123456789abcdef0123456789abcdef"


def _here(tmp_path) -> Ledger:
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    said = {"model": "claude-x", "input": 10, "output": 2, "cache_read": 3, "cache_write": 1, "thinking": 0, "dollars": 1.5, "dollars_source": "reported"}
    ledger.record("s1", "E:/dev/x", "claude", "high", said, 1000.0, harness_session_id="h1")
    ledger.record("s1", "E:/dev/x", "claude", None, {"model": "claude-x", "dollars": None}, 2000.0, harness_session_id="h1")
    return ledger


def _theirs(number: int, ts: float, **more) -> dict:
    row = {"number": number, "ts": ts, "harness": "claude", "model": "claude-x", "effort": "low", "folder": "/home/op/x", "input": 100, "output": 20, "cache_read": 30, "cache_write": 4, "thinking": 5, "dollars": 7.0, "dollars_source": "reported"}
    return {**row, **more}


def _answers(ledger: Ledger) -> list:
    """Everything that is asked of a ledger about this computer."""
    return [
        *(ledger.totals(0, group, with_quota=True) for group in ("harness", "model", "folder", "day")),
        ledger.session_totals("s1", with_quota=True), ledger.session_totals("", with_quota=True), ledger.thread_totals("claude", "h1"),
        ledger.range_totals(0, with_quota=True), ledger.range_totals(0, harness="claude"), ledger.harness_session_ids(0, "claude"), ledger.session_ids_in_range(0, "claude"), ledger.own_turns(0),
    ]


def test_own_turns_name_no_chat(tmp_path) -> None:
    ledger = _here(tmp_path)
    [first, second] = ledger.own_turns(500.0)
    assert first == {"number": 1, "ts": 1000.0, "harness": "claude", "model": "claude-x", "effort": "high", "folder": "E:/dev/x", "input": 10, "output": 2, "cache_read": 3, "cache_write": 1, "thinking": 0, "dollars": 1.5, "dollars_source": "reported"}
    assert (second["dollars"], second["dollars_source"], second["effort"], second["input"]) == (None, "unknown", None, None)
    assert [row["number"] for row in ledger.own_turns(1500.0)] == [2]


def test_another_computers_turns_change_no_answer_about_this_one(tmp_path) -> None:
    ledger = _here(tmp_path)
    before = _answers(ledger)
    assert ledger.take_turns(THEIRS, [_theirs(1, 1000.0), _theirs(2, 1500.0, dollars=None, dollars_source="unknown", harness="codex", effort=None)], 0.0) == 2
    assert _answers(ledger) == before
    assert ledger.import_turns([]) == 0

    both = {row["key"]: (row["turns"], row["dollars"], row["unknown_turns"], row["input"]) for row in ledger.totals(0, "harness", machine="*")}
    assert both == {"claude": (3, 8.5, 1, 110), "codex": (1, None, 1, 100)}
    theirs = {row["key"]: (row["turns"], row["dollars"]) for row in ledger.totals(0, "folder", machine=THEIRS)}
    assert theirs == {"/home/op/x": (2, 7.0)}
    assert ledger.totals(0, "harness", machine="somebody else") == []
    # This computer and these, which may be fewer than the ledger has.
    ledger.take_turns("one that was taken out", [_theirs(1, 1000.0)], 0.0)
    assert [row["turns"] for row in ledger.totals(0, "harness", machine=[THEIRS])] == [3, 1]
    assert ledger.totals(0, "harness", machine=[]) == ledger.totals(0, "harness")


def test_taking_the_same_turns_again(tmp_path) -> None:
    ledger = _here(tmp_path)
    rows = [_theirs(1, 1000.0), _theirs(2, 1500.0), _theirs(3, 3000.0)]
    assert ledger.take_turns(THEIRS, rows, 0.0) == 3
    everything = ledger.totals(0, "harness", with_quota=True, machine="*")
    assert ledger.take_turns(THEIRS, rows, 0.0) == 0
    assert ledger.totals(0, "harness", with_quota=True, machine="*") == everything
    # A cost that came in later, a turn that is gone over there, and a new one.
    assert ledger.take_turns(THEIRS, [_theirs(1, 1000.0), _theirs(3, 3000.0, dollars=1.0), _theirs(4, 4000.0)], 0.0) == 3
    [row] = ledger.totals(0, "harness", machine=THEIRS)
    assert (row["turns"], row["dollars"]) == (3, 15.0)
    # What is older than what they send stays: that was theirs too.
    assert ledger.take_turns(THEIRS, [_theirs(4, 4000.0)], 3500.0) == 0
    assert ledger.totals(0, "harness", machine=THEIRS)[0]["turns"] == 3
    # Two others have the same numbers, and are not each other.
    assert ledger.take_turns("another", [_theirs(1, 1000.0)], 0.0) == 1
    assert ledger.totals(0, "harness", machine="*")[0]["turns"] == 6


def test_a_ledger_from_before_there_were_other_computers(tmp_path) -> None:
    ledger = _here(tmp_path)
    before = _answers(ledger)
    db = sqlite3.connect(tmp_path / "ledger.sqlite")
    db.execute("ALTER TABLE turns DROP COLUMN machine")
    db.commit()
    db.close()
    again = Ledger(tmp_path / "ledger.sqlite", PRICES)
    assert _answers(again) == before
    assert again.take_turns(THEIRS, [_theirs(1, 1000.0)], 0.0) == 1
