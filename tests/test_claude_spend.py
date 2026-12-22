from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from bridge.claude_spend import (
    ClaudeSpendCache,
    compute_claude_month_spend,
    record_cost,
)


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(r) for r in records) + "\n",
        encoding="utf-8",
    )


def test_record_cost_matches_claude_pricing_and_unknown_models() -> None:
    # opus-5-5: in=$4/1M, out=$20/1M, read=$0.20/1M, 5m write=1.25x in ($5/1M), 1h write=2x in ($8/1M)
    c1 = record_cost(
        {
            "input_tokens": 1_000_000,
            "output_tokens": 100_000,
            "cache_read_input_tokens": 500_000,
            "cache_creation": {
                "ephemeral_5m_input_tokens": 200_000,
                "ephemeral_1h_input_tokens": 100_000,
            },
        },
        "claude-opus-5-5",
    )
    # 4.0 + 2.0 + 0.1 + 1.0 + 0.8 = 7.90
    assert c1 == pytest.approx(7.90)

    # fast mode 2x multiplier
    c_fast = record_cost(
        {"input_tokens": 1_000_000, "output_tokens": 0, "speed": "fast"},
        "claude-opus-5-5",
    )
    assert c_fast == pytest.approx(8.0)

    # haiku-5-5 short prompt (<=100k) vs long prompt (>100k)
    c_short = record_cost(
        {"input_tokens": 50_000, "output_tokens": 10_000},
        "claude-haiku-5-5",
    )
    # 0.05 * 0.10 + 0.01 * 0.50 = 0.005 + 0.005 = 0.01
    assert c_short == pytest.approx(0.01)

    c_long = record_cost(
        {"input_tokens": 120_000, "output_tokens": 10_000},
        "claude-haiku-5-5",
    )
    # 0.12 * 0.50 + 0.01 * 2.50 = 0.06 + 0.025 = 0.085
    assert c_long == pytest.approx(0.085)

    # Unknown model returns None (never 0.0!)
    assert record_cost({"input_tokens": 1000, "output_tokens": 500}, "claude-mystery-99") is None


def test_compute_claude_month_spend_scans_dedups_and_stays_readonly(tmp_path: Path) -> None:
    claude_dir = tmp_path / "claude"
    now = datetime(2026, 12, 12, 18, 0, 0, tzinfo=timezone.utc)

    # 1. External terminal session (current month + prior month + duplicate requestId + subagent)
    ext_file = claude_dir / "projects" / "repo-a" / "ext-uuid-1.jsonl"
    _write_jsonl(
        ext_file,
        [
            # Current month known model: opus-5-5 -> 1M in ($4) + 100k out ($2) = $6.00
            {
                "type": "assistant",
                "sessionId": "ext-uuid-1",
                "timestamp": "2026-12-05T10:00:00Z",
                "requestId": "req-1",
                "message": {
                    "id": "msg-1",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000},
                },
            },
            # Exact duplicate (msg-1, req-1) -> must be ignored
            {
                "type": "assistant",
                "sessionId": "ext-uuid-1",
                "timestamp": "2026-12-05T10:00:01Z",
                "requestId": "req-1",
                "message": {
                    "id": "msg-1",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 1_000_000, "output_tokens": 100_000},
                },
            },
            # Prior month -> must be ignored
            {
                "type": "assistant",
                "sessionId": "ext-uuid-1",
                "timestamp": "2026-11-30T23:59:59Z",
                "requestId": "req-old",
                "message": {
                    "id": "msg-old",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 5_000_000, "output_tokens": 0},
                },
            },
            # Synthetic zero-token local command -> ignored (not unknown turn)
            {
                "type": "assistant",
                "sessionId": "ext-uuid-1",
                "timestamp": "2026-12-06T09:00:00Z",
                "requestId": "req-syn",
                "message": {
                    "id": "msg-syn",
                    "model": "<synthetic>",
                    "usage": {"input_tokens": 0, "output_tokens": 0},
                },
            },
            # Real unknown model with non-zero tokens -> counted as unknown_turns=1, never $0
            {
                "type": "assistant",
                "sessionId": "ext-uuid-1",
                "timestamp": "2026-12-07T09:00:00Z",
                "requestId": "req-unk",
                "message": {
                    "id": "msg-unk",
                    "model": "claude-unpriced-9-9",
                    "usage": {"input_tokens": 2000, "output_tokens": 500},
                },
            },
        ],
    )

    # 2. Bridge-managed session transcript + its subagent -> excluded via exclude_session_ids
    bridge_main = claude_dir / "projects" / "repo-a" / "bridge-uuid-1.jsonl"
    _write_jsonl(
        bridge_main,
        [
            {
                "type": "assistant",
                "sessionId": "bridge-uuid-1",
                "timestamp": "2026-12-10T12:00:00Z",
                "requestId": "req-b1",
                "message": {
                    "id": "msg-b1",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 2_000_000, "output_tokens": 0},
                },
            }
        ],
    )
    bridge_sub = claude_dir / "projects" / "repo-a" / "bridge-uuid-1" / "subagents" / "agent-x.jsonl"
    _write_jsonl(
        bridge_sub,
        [
            {
                "type": "assistant",
                "sessionId": "bridge-uuid-1",
                "timestamp": "2026-12-10T12:01:00Z",
                "requestId": "req-bsub",
                "message": {
                    "id": "msg-bsub",
                    "model": "claude-sonnet-5-5",
                    "usage": {"input_tokens": 1_000_000, "output_tokens": 0},
                },
            }
        ],
    )

    # 3. Stale file with mtime before month start -> skipped quickly
    stale_file = claude_dir / "projects" / "repo-old" / "stale.jsonl"
    _write_jsonl(
        stale_file,
        [
            {
                "type": "assistant",
                "sessionId": "stale-1",
                "timestamp": "2026-12-02T10:00:00Z",
                "requestId": "req-stale",
                "message": {
                    "id": "msg-stale",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 1_000_000, "output_tokens": 0},
                },
            }
        ],
    )
    old_epoch = datetime(2026, 11, 20, 0, 0, 0, tzinfo=timezone.utc).timestamp()
    os.utime(stale_file, (old_epoch, old_epoch))

    files_before = sorted(p.relative_to(claude_dir) for p in claude_dir.rglob("*"))

    res = compute_claude_month_spend(
        claude_dir,
        now=now,
        exclude_session_ids={"bridge-uuid-1"},
    )
    assert res["dollars"] == pytest.approx(6.00)
    assert res["unknown_turns"] == 1
    assert res["turns"] == 2

    # Strictly read-only: no cache files written inside claude_dir
    files_after = sorted(p.relative_to(claude_dir) for p in claude_dir.rglob("*"))
    assert files_after == files_before


def test_compute_claude_month_spend_all_unknown_returns_none_dollars(tmp_path: Path) -> None:
    claude_dir = tmp_path / "claude"
    now = datetime(2026, 12, 12, 18, 0, 0, tzinfo=timezone.utc)
    _write_jsonl(
        claude_dir / "projects" / "repo" / "unk.jsonl",
        [
            {
                "type": "assistant",
                "sessionId": "unk-1",
                "timestamp": "2026-12-11T10:00:00Z",
                "requestId": "r1",
                "message": {
                    "id": "m1",
                    "model": "claude-future-99",
                    "usage": {"input_tokens": 500, "output_tokens": 100},
                },
            }
        ],
    )
    res = compute_claude_month_spend(claude_dir, now=now)
    assert res["dollars"] is None
    assert res["unknown_turns"] == 1
    assert res["turns"] == 1

    # Cache hit & invalidation check
    cache = ClaudeSpendCache(ttl_seconds=60.0)
    r1 = cache.get(claude_dir, now=now)
    r2 = cache.get(claude_dir, now=now)
    assert r1 == r2
    assert r1["dollars"] is None


def test_record_cost_and_scan_reject_corrupt_nonfinite_and_absurd_tokens(tmp_path: Path) -> None:
    """ON-013: corrupt/bool/NaN/Inf/negative/absurd token counts must become None (unknown), never crash or poison totals."""
    import concurrent.futures

    assert record_cost({"input_tokens": True, "output_tokens": 10}, "claude-opus-5-5") is None
    assert record_cost({"input_tokens": "not-a-number", "output_tokens": 10}, "claude-opus-5-5") is None
    assert record_cost({"input_tokens": float("nan"), "output_tokens": 10}, "claude-opus-5-5") is None
    assert record_cost({"input_tokens": float("inf"), "output_tokens": 10}, "claude-opus-5-5") is None
    assert record_cost({"input_tokens": -50, "output_tokens": 10}, "claude-opus-5-5") is None
    assert record_cost({"input_tokens": 10**30, "output_tokens": 10}, "claude-opus-5-5") is None
    assert record_cost({"input_tokens": 1_000_000_001, "output_tokens": 0}, "claude-opus-5-5") is None
    assert (
        record_cost(
            {"input_tokens": 100, "cache_creation": {"ephemeral_5m_input_tokens": 10**25}},
            "claude-opus-5-5",
        )
        is None
    )

    claude_dir = tmp_path / "claude"
    now = datetime(2026, 12, 14, 18, 0, 0, tzinfo=timezone.utc)
    _write_jsonl(
        claude_dir / "projects" / "repo" / "mixed.jsonl",
        [
            # Good turn: opus-5-5 1M input -> $4.00
            {
                "type": "assistant",
                "sessionId": "s-good",
                "timestamp": "2026-12-14T10:00:00Z",
                "requestId": "r-good",
                "message": {
                    "id": "m-good",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 1_000_000, "output_tokens": 0},
                },
            },
            # Absurd 1e33 token count -> treated as unknown_turns += 1, NOT poisoning $4.00
            {
                "type": "assistant",
                "sessionId": "s-bad1",
                "timestamp": "2026-12-14T10:01:00Z",
                "requestId": "r-bad1",
                "message": {
                    "id": "m-bad1",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": 10**33, "output_tokens": 0},
                },
            },
            # Non-numeric string & negative tokens -> treated as unknown_turns += 1, no crash
            {
                "type": "assistant",
                "sessionId": "s-bad2",
                "timestamp": "2026-12-14T10:02:00Z",
                "requestId": "r-bad2",
                "message": {
                    "id": "m-bad2",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": "corrupt", "output_tokens": -5},
                },
            },
            # Boolean tokens -> treated as unknown_turns += 1
            {
                "type": "assistant",
                "sessionId": "s-bad3",
                "timestamp": "2026-12-14T10:03:00Z",
                "requestId": "r-bad3",
                "message": {
                    "id": "m-bad3",
                    "model": "claude-opus-5-5",
                    "usage": {"input_tokens": True, "output_tokens": 50},
                },
            },
        ],
    )

    res = compute_claude_month_spend(claude_dir, now=now)
    assert res["dollars"] == pytest.approx(4.00)
    assert res["unknown_turns"] == 3
    assert res["turns"] == 4

    # Thread-safe cache access under concurrent calls
    cache = ClaudeSpendCache(ttl_seconds=60.0)
    assert hasattr(cache, "_lock")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(cache.get, claude_dir, now=now) for _ in range(16)]
        results = [f.result() for f in futs]
    for r in results:
        assert r["dollars"] == pytest.approx(4.00)
        assert r["unknown_turns"] == 3


@pytest.mark.parametrize(
    ("model", "dollars"),
    [
        # 1M in + 100k out + 1M cache read
        ("claude-opus-5-6", 4.0 + 2.0 + 0.20),
        ("claude-sonnet-5-6", 2.0 + 1.0 + 0.10),
    ],
)
def test_record_cost_prices_the_5_6_models(model: str, dollars: float) -> None:
    usage = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_input_tokens": 1_000_000}
    assert record_cost(usage, model) == pytest.approx(dollars)


def _entry(session: str, mid: str, entrypoint: str | None, tokens: int = 1_000_000) -> dict:
    rec = {
        "type": "assistant",
        "sessionId": session,
        "timestamp": "2026-12-10T12:00:00Z",
        "requestId": f"r-{mid}",
        "message": {
            "id": mid,
            "model": "claude-opus-5-6",
            "usage": {"input_tokens": tokens, "output_tokens": 0},
        },
    }
    if entrypoint is not None:
        rec["entrypoint"] = entrypoint
    return rec


def _spend(root: Path) -> dict:
    return compute_claude_month_spend(
        root,
        now=datetime(2026, 12, 15, tzinfo=timezone.utc),
        exclude_session_ids={"shared"},
    )


def test_terminal_part_of_a_bridge_session_counts(tmp_path: Path) -> None:
    _write_jsonl(
        tmp_path / "projects" / "p" / "shared.jsonl",
        [_entry("shared", "m1", "sdk-py", 5_000_000), _entry("shared", "m2", "cli")],
    )
    result = _spend(tmp_path)
    assert result["dollars"] == pytest.approx(4.0)  # 1M input at $4; Bridge's $20 stays out
    assert result["turns"] == 1


def test_excluded_record_without_entrypoint_stays_excluded(tmp_path: Path) -> None:
    _write_jsonl(
        tmp_path / "projects" / "p" / "shared.jsonl",
        [_entry("shared", "m1", None), _entry("shared", "m2", "")],
    )
    assert _spend(tmp_path) == {"dollars": None, "unknown_turns": 0, "turns": 0}


def test_terminal_part_in_subagent_file_counts(tmp_path: Path) -> None:
    _write_jsonl(
        tmp_path / "projects" / "p" / "shared" / "subagents" / "agent-x.jsonl",
        [_entry("shared", "m1", "sdk-py", 5_000_000), _entry("shared", "m2", "cli")],
    )
    result = _spend(tmp_path)
    assert result["dollars"] == pytest.approx(4.0)
    assert result["turns"] == 1
