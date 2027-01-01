import json
import sqlite3
from pathlib import Path

import pytest

from bridge.ledger import Ledger
from bridge.opencode_usage import reconcile


def test_reconcile_existing_turns_only(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", Path("bridge/prices.json"))
    path = tmp_path / "opencode.db"
    for ts in (10, 20, 30, 40, 50, 60, 61):
        ledger.record("chat", "", "opencode", None, {"model": "opencode-go/m"}, ts, harness_session_id="s")
    reconcile(ledger, path)
    assert not path.exists()
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE message(id TEXT, session_id TEXT, time_created INTEGER, data TEXT);
        CREATE TABLE part(message_id TEXT, data TEXT);
    """)

    def step(i, parent, cost, part=None):
        if part:
            db.execute("INSERT INTO message VALUES (?, 's', ?, ?)", (parent, i*1000-500, '{"role":"user"}'))
            db.execute("INSERT INTO part VALUES (?, ?)", (parent, json.dumps(part)))
        data = dict(role="assistant", parentID=parent, modelID="m", providerID="opencode-go",
                    time={"completed": i*1000}, finish="stop", cost=cost,
                    tokens=dict(input=10, output=2, reasoning=3, cache=dict(read=7, write=1)))
        db.execute("INSERT INTO message VALUES (?, 's', ?, ?)", (str(i), i*1000, json.dumps(data)))

    step(6, "a", .01, {"type": "text"})
    step(7, "a", .02)
    step(8, "b", .03, {"type": "compaction", "auto": True})
    step(10, "c", .04, {"type": "text", "synthetic": True})
    step(20, "d", 0, {"type": "text"})
    step(29, "e", .05, {"type": "text"})
    step(30, "f", .05, {"type": "text"})
    step(40, "g", .05, {"type": "text"})
    db.execute("""INSERT INTO part VALUES ('40', '{"type":"tool","tool":"task"}')""")
    step(50, "h", .05, {"type": "text"})
    db.execute("UPDATE message SET data=json_set(data, '$.modelID', 'another') WHERE id='50'")
    step(60, "i", .05, {"type": "text"})
    db.commit()
    db.close()
    for _ in range(2):
        reconcile(ledger, path)
        row, = ledger.totals(0, "harness", with_quota=True)
        assert row["turns"] == 7
        assert row["untokened_turns"] == 5
        assert row["unknown_turns"] == 6
        assert row["quota_dollars"] == pytest.approx(.10)
        assert row["dollars"] is None
        assert [row[k] for k in ("input", "output", "thinking", "cache_read", "cache_write")] == [50, 10, 15, 35, 5]
