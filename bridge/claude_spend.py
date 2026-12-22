"""Read-only local Claude Code transcript spend estimator (never modifies ~/.claude)."""
from __future__ import annotations

import json
import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_FIELD_TOKENS = 1_000_000_000

# How Claude Code marks records written by a Bridge session (claude-agent-sdk).
BRIDGE_ENTRYPOINT = "sdk-py"
_BRIDGE_RECORD = f'"entrypoint":"{BRIDGE_ENTRYPOINT}"'

# USD per 1,000,000 tokens. First substring match wins (matches Claude Code statusline rates).
CLAUDE_PRICES: tuple[tuple[str, dict[str, Any]], ...] = (
    ("fable-5-2", {"in": 8.0, "out": 40.0, "read": 0.20}),
    ("mythos-5-2", {"in": 8.0, "out": 40.0, "read": 0.20}),
    ("fable-5-1", {"in": 10.0, "out": 50.0, "read": 0.25}),
    ("mythos-5-1", {"in": 10.0, "out": 50.0, "read": 0.25}),
    ("fable", {"in": 10.0, "out": 50.0, "read": 1.00}),
    ("mythos", {"in": 10.0, "out": 50.0, "read": 1.00}),
    ("opus-5-6", {"in": 4.0, "out": 20.0, "read": 0.20}),
    ("opus-5-5", {"in": 4.0, "out": 20.0, "read": 0.20}),
    ("opus", {"in": 5.0, "out": 25.0, "read": 0.50}),
    ("sonnet-5-6", {"in": 2.0, "out": 10.0, "read": 0.10}),
    ("sonnet-5-5", {"in": 2.0, "out": 10.0, "read": 0.10}),
    ("sonnet-5", {"in": 2.0, "out": 10.0, "read": 0.20}),
    ("sonnet", {"in": 3.0, "out": 15.0, "read": 0.30}),
    (
        "haiku-5-5",
        {
            "in": 0.10,
            "out": 0.50,
            "read": 0.01,
            "long": {"in": 0.50, "out": 2.50, "read": 0.05},
            "long_at": 100_000,
        },
    ),
    ("haiku", {"in": 1.0, "out": 5.0, "read": 0.10}),
)

CACHE_WRITE_5M_MULT = 1.25
CACHE_WRITE_1H_MULT = 2.0
FAST_MODE_MULT = 2.0


def claude_config_dir() -> Path:
    override = os.environ.get("BRIDGE_CLAUDE_CONFIG_DIR") or os.environ.get("CLAUDE_CONFIG_DIR")
    if override:
        return Path(os.path.expanduser(override))
    return Path.home() / ".claude"


def price_for(model_id: str | None) -> dict[str, Any] | None:
    if not model_id or not isinstance(model_id, str):
        return None
    low = model_id.strip().lower()
    if not low or low == "<synthetic>":
        return None
    for key, rates in CLAUDE_PRICES:
        if key in low:
            return rates
    return None


def _parse_token_count(raw: Any) -> int | None:
    """Safely parse a non-negative finite token count, rejecting bools, strings, NaN/Inf, and absurd values."""
    if raw is None:
        return 0
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        if raw < 0 or raw > MAX_FIELD_TOKENS:
            return None
        return raw
    if isinstance(raw, float):
        if not math.isfinite(raw) or raw < 0.0 or raw > float(MAX_FIELD_TOKENS):
            return None
        return int(raw)
    if isinstance(raw, str):
        s = raw.strip()
        if not s or not s.isascii() or not s.isdigit():
            return None
        val = int(s)
        if val < 0 or val > MAX_FIELD_TOKENS:
            return None
        return val
    return None


def _extract_tokens(usage: dict[str, Any]) -> tuple[int, int, int, int, int] | None:
    if not isinstance(usage, dict):
        return None
    inp = _parse_token_count(usage.get("input_tokens"))
    out = _parse_token_count(usage.get("output_tokens"))
    read = _parse_token_count(usage.get("cache_read_input_tokens"))
    cc = usage.get("cache_creation")
    if isinstance(cc, dict):
        w5 = _parse_token_count(cc.get("ephemeral_5m_input_tokens"))
        w1 = _parse_token_count(cc.get("ephemeral_1h_input_tokens"))
    elif cc is None:
        w5 = _parse_token_count(usage.get("cache_creation_input_tokens"))
        w1 = 0
    else:
        return None
    if None in (inp, out, read, w5, w1):
        return None
    assert inp is not None and out is not None and read is not None and w5 is not None and w1 is not None
    return inp, out, read, w5, w1


def _usage_total_tokens(usage: dict[str, Any]) -> int | None:
    extracted = _extract_tokens(usage)
    if extracted is None:
        return None
    inp, out, read, w5, w1 = extracted
    return inp + out + read + w5 + w1


def record_cost(usage: dict[str, Any], model_id: str | None) -> float | None:
    """Estimate USD for one Claude transcript usage record, or None when price/tokens are unknown or corrupt."""
    p = price_for(model_id)
    if p is None:
        return None

    extracted = _extract_tokens(usage)
    if extracted is None:
        return None
    inp, out, read, w5, w1 = extracted

    written = float(w5 + w1)
    write_cost_tokens = float(w5) * CACHE_WRITE_5M_MULT + float(w1) * CACHE_WRITE_1H_MULT

    if "long" in p and (float(inp) + float(read) + written) > float(p["long_at"]):
        p = p["long"]

    mult = FAST_MODE_MULT if usage.get("speed") == "fast" else 1.0
    in_rate = float(p["in"]) / 1_000_000.0 * mult
    out_rate = float(p["out"]) / 1_000_000.0 * mult
    read_rate = float(p["read"]) / 1_000_000.0 * mult
    cost = (
        float(inp) * in_rate
        + float(out) * out_rate
        + write_cost_tokens * in_rate
        + float(read) * read_rate
    )
    if not math.isfinite(cost) or cost < 0.0:
        return None
    return cost


def _parse_ts_month_utc(ts: Any) -> str | None:
    if not ts or not isinstance(ts, str):
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        dt = dt.astimezone(timezone.utc)
        return f"{dt.year:04d}-{dt.month:02d}"
    except Exception:
        return None


def compute_claude_month_spend(
    claude_dir: Path | None = None,
    *,
    now: datetime | None = None,
    exclude_session_ids: set[str] | frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Scan local Claude Code transcripts for the current UTC month (read-only).

    In a session listed in ``exclude_session_ids`` (already recorded in Bridge's
    ledger.sqlite), counts only the records written outside Bridge, such as a terminal
    that continued it. Preserves unknown-model turns in ``unknown_turns`` instead
    of folding them into ``$0.00``.
    """
    root = Path(claude_dir) if claude_dir is not None else claude_config_dir()
    projects_dir = root / "projects"
    if not projects_dir.is_dir():
        return {"dollars": None, "unknown_turns": 0, "turns": 0}

    now_utc = (
        now.astimezone(timezone.utc)
        if now is not None
        else datetime.now(timezone.utc)
    )
    month_str = f"{now_utc.year:04d}-{now_utc.month:02d}"
    month_start_ts = datetime(
        now_utc.year, now_utc.month, 1, tzinfo=timezone.utc
    ).timestamp()

    excluded = {str(s) for s in exclude_session_ids if s}
    seen_keys: set[tuple[Any, Any]] = set()
    dollars_sum = 0.0
    known_turns = 0
    unknown_turns = 0

    for path in projects_dir.rglob("*.jsonl"):
        in_ledger = path.stem in excluded
        try:
            if path.stat().st_mtime < month_start_ts:
                continue
        except OSError:
            continue

        try:
            with path.open("r", encoding="utf-8", errors="ignore") as fh:
                for line in fh:
                    stripped = line.strip()
                    if not stripped:
                        continue
                    # These files can be tens of MB, nearly all of it Bridge's own records.
                    if in_ledger and _BRIDGE_RECORD in stripped:
                        continue
                    try:
                        rec = json.loads(stripped)
                    except Exception:
                        continue
                    if not isinstance(rec, dict) or rec.get("type") != "assistant":
                        continue
                    sid = rec.get("sessionId")
                    if in_ledger or (isinstance(sid, str) and sid in excluded):
                        entrypoint = rec.get("entrypoint")
                        if (
                            not isinstance(entrypoint, str)
                            or not entrypoint
                            or entrypoint == BRIDGE_ENTRYPOINT
                        ):
                            continue
                    if _parse_ts_month_utc(rec.get("timestamp")) != month_str:
                        continue
                    msg = rec.get("message")
                    if not isinstance(msg, dict):
                        continue
                    usage = msg.get("usage")
                    if not isinstance(usage, dict) or not usage:
                        continue

                    key = (msg.get("id"), rec.get("requestId"))
                    if key != (None, None):
                        if key in seen_keys:
                            continue
                        seen_keys.add(key)

                    model_id = msg.get("model")
                    total_tokens = _usage_total_tokens(usage)
                    if total_tokens is None:
                        unknown_turns += 1
                        continue
                    if total_tokens <= 0 and (
                        not model_id or str(model_id).strip().lower() == "<synthetic>"
                    ):
                        continue

                    cost = record_cost(usage, model_id if isinstance(model_id, str) else None)
                    if cost is None or not math.isfinite(cost) or cost < 0.0:
                        if total_tokens > 0:
                            unknown_turns += 1
                    else:
                        dollars_sum += cost
                        known_turns += 1
        except OSError:
            continue

    valid_dollars = (
        dollars_sum if (known_turns > 0 and math.isfinite(dollars_sum) and dollars_sum >= 0.0) else None
    )
    return {
        "dollars": valid_dollars,
        "unknown_turns": unknown_turns,
        "turns": known_turns + unknown_turns,
    }


class ClaudeSpendCache:
    """Thread-safe in-memory TTL cache for local Claude Code transcript scans (strictly read-only)."""

    def __init__(self, ttl_seconds: float = 60.0) -> None:
        self._ttl = float(ttl_seconds)
        self._lock = threading.Lock()
        self._cache_key: tuple[str, str, frozenset[str]] | None = None
        self._cached_at: float = 0.0
        self._cached_val: dict[str, Any] | None = None

    def get(
        self,
        claude_dir: Path | None = None,
        *,
        now: datetime | None = None,
        exclude_session_ids: set[str] | frozenset[str] = frozenset(),
        force: bool = False,
    ) -> dict[str, Any]:
        root = Path(claude_dir) if claude_dir is not None else claude_config_dir()
        now_utc = (
            now.astimezone(timezone.utc)
            if now is not None
            else datetime.now(timezone.utc)
        )
        month_str = f"{now_utc.year:04d}-{now_utc.month:02d}"
        key = (str(root), month_str, frozenset(exclude_session_ids))
        with self._lock:
            monotonic = time.monotonic()
            if (
                not force
                and self._cached_val is not None
                and self._cache_key == key
                and (monotonic - self._cached_at) < self._ttl
            ):
                return dict(self._cached_val)

            value = compute_claude_month_spend(
                root,
                now=now_utc,
                exclude_session_ids=exclude_session_ids,
            )
            self._cache_key = key
            self._cached_at = time.monotonic()
            self._cached_val = dict(value)
            return dict(value)
