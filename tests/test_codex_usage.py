"""Codex session logs become ledger rows (ON-032). Never runs codex."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

import bridge.codex_usage as codex_usage
from bridge.codex_usage import CodexImporter, parse_log, request_cost
from bridge.ledger import Ledger

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"
TOOL = PRICES.parent.parent / "tools" / "backfill_codex.py"
SESSION = "00000000-0000-7000-8000-000000000001"
TOKEN_KEYS = ("input", "cache_read", "cache_write", "output", "thinking")


def usage(inp, cached=0, write=0, out=0, reasoning=0):
    return {
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": write,
        "output_tokens": out,
        "reasoning_output_tokens": reasoning,
        "total_tokens": inp + out,
    }


def cost(model, inp, cached, write, out):
    return request_cost(model, usage(inp, cached, write, out))


class Log:
    """Writes one log the way codex does: one JSON record per line."""

    def __init__(self, home: Path, session: str = SESSION, cwd: str = "C:\\dev\\example"):
        self.path = home / "sessions" / "2026" / "12" / "21" / f"rollout-2026-12-21T10-00-00-{session}.jsonl"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.total = usage(0)
        self.second = 0
        self.meta(session, cwd)

    def write(self, kind, payload, *, end="\n"):
        self.second += 1
        stamp = f"2026-12-21T10:{self.second // 60:02d}:{self.second % 60:02d}.000Z"
        line = json.dumps({"timestamp": stamp, "type": kind, "payload": payload})
        with self.path.open("a", encoding="utf-8", newline="") as fh:
            fh.write(line + end)

    def meta(self, session, cwd):
        self.write("session_meta", {"id": session, "cwd": cwd})

    def turn(self, turn_id, model="gpt-6.3-astra", effort="medium"):
        self.write("turn_context", {"turn_id": turn_id, "model": model, "effort": effort})

    def tokens(self, *args, limits=None, **kw):
        last = usage(*args, **kw)
        self.total = {k: self.total[k] + last[k] for k in last}
        self.event(last, limits)

    def event(self, last, limits=None):
        self.write(
            "event_msg",
            {
                "type": "token_count",
                "info": {"total_token_usage": self.total, "last_token_usage": last},
                "rate_limits": limits,
            },
        )


@pytest.fixture
def home(tmp_path):
    return tmp_path / "codex"


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "ledger.sqlite", PRICES)


def codex_row(ledger):
    rows = [r for r in ledger.totals(0, "harness", with_quota=True) if r["key"] == "codex"]
    return rows[0] if rows else None


def test_request_cost():
    assert cost("gpt-6.3-astra", 1_000, 0, 0, 0) == pytest.approx(0.008)
    assert cost("gpt-6.3-astra", 100_000, 90_000, 0, 1_000) == pytest.approx(0.156)
    assert cost("gpt-6.3-astra", 272_000, 0, 0, 0) == pytest.approx(2.176)
    assert cost("gpt-6.3-astra", 272_001, 0, 0, 1_000) == pytest.approx(4.412016)
    assert cost("gpt-6-astra", 10_000, 0, 10_000, 0) == pytest.approx(0.125)
    assert cost("gpt-9-mystery", 1_000, 0, 0, 0) is None
    assert cost("gpt-6.3-astra", 10, 20, 0, 0) is None  # cached above input: corrupt


def test_resumed_session_gives_one_row_per_turn(home):
    log = Log(home)
    log.turn("t1")
    log.tokens(1_000, 0, 0, 100, 10)
    log.tokens(2_000, 900, 0, 50)
    log.turn("t2")
    log.tokens(3_000, 2_000, 100, 70, 7)
    rows = parse_log(log.path).rows
    assert [r["import_key"] for r in rows] == [f"codex:{SESSION}:t1", f"codex:{SESSION}:t2"]
    assert sum(r[k] for r in rows for k in TOKEN_KEYS) == log.total["total_tokens"]
    assert rows[1]["input"] == 900
    assert rows[1]["cache_read"] == 2_000
    assert rows[1]["cache_write"] == 100
    assert rows[1]["dollars"] == pytest.approx((900 * 8 + 2_000 * 0.4 + 100 * 10 + 70 * 40) / 1e6)
    assert {r["dollars_source"] for r in rows} == {"subscription"}
    assert {(r["session_id"], r["harness_session_id"], r["harness"]) for r in rows} == {
        (SESSION, SESSION, "codex")
    }
    assert rows[0]["ts"] < rows[1]["ts"]
    assert rows[0]["effort"] == "medium"


def test_repeated_total_is_counted_once(home):
    log = Log(home)
    log.turn("t1")
    log.tokens(1_000, 0, 0, 100)
    log.event(usage(1_000, 0, 0, 100))
    (row,) = parse_log(log.path).rows
    assert (row["input"], row["output"]) == (1_000, 100)


def test_reasoning_is_split_from_output(home):
    log = Log(home)
    log.turn("t1")
    log.tokens(10, 0, 0, 100, 30)
    (row,) = parse_log(log.path).rows
    assert (row["output"], row["thinking"]) == (70, 30)


def test_one_unpriced_request_makes_the_turn_unknown(home):
    log = Log(home)
    log.turn("t1")
    log.tokens(1_000, 0, 0, 100)
    log.turn("t1", model="gpt-9-mystery")
    log.tokens(500, 0, 0, 10)
    (row,) = parse_log(log.path).rows
    assert row["dollars"] is None
    assert row["dollars_source"] == "unknown"
    assert (row["input"], row["output"]) == (1_500, 110)


def test_subagent_log_uses_its_own_meta(home):
    log = Log(home, cwd="C:\\dev\\child")
    log.meta("parent-session", "C:\\dev\\parent")
    log.turn("t1")
    log.tokens(10)
    (row,) = parse_log(log.path).rows
    assert (row["session_id"], row["folder"]) == (SESSION, "C:\\dev\\child")


def test_folder_prefix_removed(home):
    log = Log(home, cwd="\\\\?\\C:\\dev\\example")
    log.turn("t1")
    log.tokens(10)
    assert parse_log(log.path).rows[0]["folder"] == "C:\\dev\\example"


def test_partial_last_line_then_growth_updates_one_row(home, ledger):
    log = Log(home)
    log.turn("t1")
    log.tokens(1_000, 0, 0, 100)
    whole = log.path.read_bytes()
    log.path.write_bytes(whole + b'{"timestamp": "2026-12-21T10:0')
    importer = CodexImporter(ledger, home)
    assert importer.scan() == 1
    assert codex_row(ledger)["input"] == 1_000

    log.path.write_bytes(whole)
    log.tokens(500, 0, 0, 10)
    assert importer.scan() == 1
    row = codex_row(ledger)
    assert (row["turns"], row["input"], row["output"]) == (1, 1_500, 110)


def test_unchanged_file_is_not_read_again(home, ledger, monkeypatch):
    log = Log(home)
    log.turn("t1")
    log.tokens(10)
    importer = CodexImporter(ledger, home)
    assert importer.scan() == 1

    def refuse(path):
        raise AssertionError(f"read again: {path}")

    monkeypatch.setattr(codex_usage, "parse_log", refuse)
    assert importer.scan() == 0


def test_bad_log_does_not_stop_the_others(home, ledger):
    good = Log(home)
    good.turn("t1")
    good.tokens(10)
    (good.path.parent / "rollout-0-garbage.jsonl").write_bytes(b"not json\n\xff\xfe\x00\n[1]\n")
    odd = Log(home, session="00000000-0000-7000-8000-000000000002")
    odd.turn("t1")
    odd.write("event_msg", {"type": "token_count", "info": ["new shape"]})
    odd.write("event_msg", {"type": "token_count", "info": {"last_token_usage": 7}})
    CodexImporter(ledger, home).scan()
    assert codex_row(ledger)["input"] == 10


def test_a_count_too_large_to_store_does_not_stop_the_others(home, ledger):
    odd = Log(home)
    odd.turn("t1")
    odd.tokens(10**30)
    good = Log(home, session="00000000-0000-7000-8000-000000000002")
    good.turn("t1")
    good.tokens(100)
    importer = CodexImporter(ledger, home)
    assert importer.scan() == 1
    assert codex_row(ledger)["input"] == 100
    assert importer.scan() == 0


def test_missing_home_returns_zero(home, ledger):
    assert CodexImporter(ledger, home).scan() == 0


def test_since_drops_older_turns(home, ledger):
    log = Log(home)
    log.turn("t1")
    log.tokens(10)
    ts = parse_log(log.path).rows[0]["ts"]
    assert CodexImporter(ledger, home).scan(since_ts=ts + 1) == 0
    assert CodexImporter(ledger, home).scan(since_ts=ts) == 1


def test_latest_limits_come_from_the_newest_event(home, ledger):
    newer = Log(home)
    newer.second = 100
    newer.turn("t1")
    newer.tokens(10, limits={"primary": {"used_percent": 1.0}})
    newer.tokens(10, limits={"primary": {"used_percent": 11.0}})
    newer.tokens(10)
    older = Log(home, session="00000000-0000-7000-8000-000000000002")
    older.turn("t1")
    older.tokens(10, limits={"primary": {"used_percent": 99.0}})
    importer = CodexImporter(ledger, home)
    importer.scan()
    assert importer.latest_limits == {"primary": {"used_percent": 11.0}}
    assert importer.latest_limits_at > parse_log(older.path).limits_at


def _python_with_zstd() -> str:
    uv = shutil.which("uv")
    if not uv:
        pytest.skip("uv not found")
    found = subprocess.run(
        [uv, "python", "find", "--no-project", "3.14"], capture_output=True, text=True, timeout=30
    )
    if found.returncode != 0:
        pytest.skip("Python 3.14 not installed")
    return found.stdout.strip()


def test_backfill_reads_compressed_logs(home, tmp_path):
    python = _python_with_zstd()
    log = Log(home)
    log.turn("t1")
    log.tokens(1_000, 0, 0, 100)
    squeeze = (
        "import pathlib, sys; from compression import zstd; p = pathlib.Path(sys.argv[1]); "
        "pathlib.Path(sys.argv[1] + '.zst').write_bytes(zstd.compress(p.read_bytes())); p.unlink()"
    )
    subprocess.run([python, "-c", squeeze, str(log.path)], check=True, timeout=30)
    data = tmp_path / "data"
    data.mkdir()

    def backfill(*extra):
        env = {**os.environ, "BRIDGE_CODEX_DIR": str(home)}
        args = [python, str(TOOL), "--since", "2026-12-01", "--data-dir", str(data), *extra]
        done = subprocess.run(args, capture_output=True, text=True, env=env, timeout=60)
        assert done.returncode == 0, done.stderr
        return done.stdout

    assert "1 turn added or changed" in backfill("--dry-run")
    assert not (data / "ledger.sqlite").exists()
    assert "1 turn added or changed" in backfill()
    assert "0 turns added or changed" in backfill()
    row = codex_row(Ledger(data / "ledger.sqlite", PRICES))
    assert (row["turns"], row["input"], row["output"]) == (1, 1_000, 100)


def test_a_subagents_rows_name_its_root_thread(tmp_path):
    log = Log(tmp_path, session="kid")
    log.path.write_text("", encoding="utf-8")
    log.write("session_meta", {"id": "kid", "session_id": "root", "parent_thread_id": "root", "cwd": "C:\\r"})
    log.write("session_meta", {"id": "root", "session_id": "root", "cwd": "C:\\r"})
    log.turn("t1", model="gpt-6-luna", effort="low")
    log.tokens(1_000, out=100)
    row = parse_log(log.path).rows[0]
    assert (row["session_id"], row["harness_session_id"]) == ("kid", "root")
    assert row["import_key"] == "codex:kid:t1"


def test_every_model_codex_offers_has_a_price():
    # https://developers.openai.com/api/docs/pricing, standard tier, read 2026-12-22
    want = {
        "gpt-6.3-astra": (8.0, 40.0), "gpt-6.2-astra": (8.0, 40.0), "gpt-6-astra": (10.0, 50.0),
        "gpt-6.2-sol": (2.0, 10.0), "gpt-6.1-sol": (2.0, 10.0), "gpt-6-sol": (2.0, 10.0),
        "gpt-6.1-terra": (1.0, 5.0), "gpt-6-luna": (0.10, 0.50), "gpt-5.6-luna": (0.20, 1.20),
    }
    for model, (price_in, price_out) in want.items():
        assert cost(model, 100_000, 0, 0, 0) == pytest.approx(price_in / 10), model
        assert cost(model, 0, 0, 0, 100_000) == pytest.approx(price_out / 10), model
    assert cost("gpt-6-sol", 100_000, 100_000, 0, 0) == pytest.approx(0.02)
    assert cost("gpt-6.2-sol", 100_000, 100_000, 0, 0) == pytest.approx(0.01)
    assert cost("gpt-5.6-luna", 300_000, 0, 0, 1_000_000) == pytest.approx(0.12 + 1.80)
