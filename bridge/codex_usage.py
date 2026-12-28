"""Import Codex token use from Codex's own session logs (strictly read-only, ON-032).

Codex keeps one JSON-lines log per session. Each turn becomes one ledger row keyed by session and
turn, so reading a log again updates its rows instead of adding to them.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from bridge.ledger import Ledger

logger = logging.getLogger(__name__)

# USD per 1M tokens: input, cached input, cache write, output.
# https://developers.openai.com/api/docs/pricing, standard tier, read 2026-12-22.
# The second tuple applies to a whole request whose input (cached included) is over LONG_INPUT.
CODEX_PRICES: dict[str, tuple[tuple[float, ...], tuple[float, ...]]] = {
    "gpt-6.3-astra": ((8.0, 0.40, 10.0, 40.0), (16.0, 0.80, 20.0, 60.0)),
    "gpt-6.2-astra": ((8.0, 0.40, 10.0, 40.0), (16.0, 0.80, 20.0, 60.0)),
    "gpt-6.2-sol": ((2.0, 0.10, 2.5, 10.0), (4.0, 0.20, 5.0, 15.0)),
    "gpt-6.1-terra": ((1.0, 0.05, 1.25, 5.0), (2.0, 0.10, 2.5, 7.5)),
    "gpt-6.1-sol": ((2.0, 0.10, 2.5, 10.0), (4.0, 0.20, 5.0, 15.0)),
    "gpt-6-astra": ((10.0, 1.0, 12.5, 50.0), (20.0, 2.0, 25.0, 75.0)),
    "gpt-6-sol": ((2.0, 0.20, 2.5, 10.0), (4.0, 0.40, 5.0, 15.0)),
    "gpt-6-luna": ((0.10, 0.01, 0.125, 0.50), (0.20, 0.02, 0.25, 0.75)),
    "gpt-5.6-luna": ((0.20, 0.02, 0.25, 1.20), (0.40, 0.04, 0.50, 1.80)),
}
LONG_INPUT = 272_000

# Only these records matter; the rest (prompts, tool output) is skipped without parsing.
_WANTED = ('"session_meta"', '"turn_context"', '"token_count"')


@dataclass
class ParsedLog:
    rows: list[dict[str, Any]] = field(default_factory=list)
    limits: dict[str, Any] | None = None
    limits_at: float | None = None


def codex_home() -> Path:
    override = os.environ.get("BRIDGE_CODEX_DIR") or os.environ.get("CODEX_HOME")
    if override:
        return Path(os.path.expanduser(override))
    return Path.home() / ".codex"


def _count(usage: dict[str, Any], key: str) -> int:
    value = usage.get(key, 0)
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"bad token count {key}={value!r}")
    return value


def _split(usage: dict[str, Any]) -> tuple[int, int, int, int, int]:
    """(uncached input, cached, cache write, output without reasoning, reasoning)."""
    total_in = _count(usage, "input_tokens")
    cached = _count(usage, "cached_input_tokens")
    write = _count(usage, "cache_write_input_tokens")
    out = _count(usage, "output_tokens")
    reasoning = _count(usage, "reasoning_output_tokens")
    if cached + write > total_in or reasoning > out:
        raise ValueError("token counts do not add up")
    return total_in - cached - write, cached, write, out - reasoning, reasoning


def request_cost(model: str | None, usage: dict[str, Any]) -> float | None:
    """List-price USD for one request, or None when the price or the counts are unknown."""
    tiers = CODEX_PRICES.get(model or "")
    if tiers is None:
        return None
    try:
        fresh, cached, write, out, reasoning = _split(usage)
    except ValueError:
        return None
    p_in, p_cached, p_write, p_out = tiers[1 if fresh + cached + write > LONG_INPUT else 0]
    return (fresh * p_in + cached * p_cached + write * p_write + (out + reasoning) * p_out) / 1e6


def _timestamp(record: dict[str, Any]) -> float:
    return datetime.fromisoformat(str(record["timestamp"]).replace("Z", "+00:00")).timestamp()


def _lines(path: Path) -> Iterator[str]:
    if path.suffix == ".zst":
        from compression import zstd  # Python 3.14+; only the backfill tool reads these

        with zstd.open(path, "rt", encoding="utf-8", errors="replace") as fh:
            yield from fh
    else:
        with path.open("r", encoding="utf-8", errors="replace") as fh:
            yield from fh


def parse_log(path: Path) -> ParsedLog:
    """Read one log. Raises ValueError, KeyError or OSError when its shape is not understood."""
    parsed = ParsedLog()
    session: str | None = None
    root = ""
    folder = ""
    turn_id: str | None = None
    model = ""
    effort: str | None = None
    previous_total: int | None = None
    turns: dict[str, dict[str, Any]] = {}

    for line in _lines(path):
        if not any(marker in line for marker in _WANTED):
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue  # a line still being written
        payload = record.get("payload") if isinstance(record, dict) else None
        if not isinstance(payload, dict):
            continue

        kind = record.get("type")
        if kind == "session_meta":
            if session is None:  # a subagent's log repeats its parent's after its own
                session = str(payload["id"])
                root = str(payload.get("session_id") or session)  # a subagent's names its first ancestor
                folder = str(payload.get("cwd") or "").removeprefix("\\\\?\\")
        elif kind == "turn_context":
            turn_id = str(payload["turn_id"])
            model = str(payload.get("model") or "")
            effort = payload.get("effort")
        elif kind == "event_msg" and payload.get("type") == "token_count":
            at = _timestamp(record)
            if isinstance(payload.get("rate_limits"), dict):
                parsed.limits, parsed.limits_at = payload["rate_limits"], at
            info = payload.get("info")
            if info is None:
                continue
            if not isinstance(info, dict):
                raise ValueError("unfamiliar token_count record")
            last, running = info.get("last_token_usage"), info.get("total_token_usage")
            if not isinstance(last, dict) or not isinstance(running, dict):
                raise ValueError("unfamiliar token usage")
            total = _count(running, "total_tokens")
            if total == previous_total:
                continue
            previous_total = total
            if session is None or turn_id is None:
                raise ValueError("token use before any session or turn")

            fresh, cached, write, out, reasoning = _split(last)
            row = turns.setdefault(
                turn_id,
                {
                    "import_key": f"codex:{session}:{turn_id}",
                    "ts": at,
                    "session_id": session,
                    "folder": folder,
                    "harness": "codex",
                    "input": 0,
                    "output": 0,
                    "cache_read": 0,
                    "cache_write": 0,
                    "thinking": 0,
                    "dollars": 0.0,
                    "harness_session_id": root,
                },
            )
            row["model"] = model
            row["effort"] = effort if isinstance(effort, str) else None
            row["input"] += fresh
            row["cache_read"] += cached
            row["cache_write"] += write
            row["output"] += out
            row["thinking"] += reasoning
            dollars = request_cost(model, last)
            if dollars is None or row["dollars"] is None:
                row["dollars"] = None
            else:
                row["dollars"] += dollars

    for row in turns.values():
        row["dollars_source"] = "unknown" if row["dollars"] is None else "subscription"
        parsed.rows.append(row)
    return parsed


class CodexImporter:
    """Copies Codex turns into the ledger, re-reading only logs that changed."""

    def __init__(self, ledger: Ledger, home: Path | None = None) -> None:
        self._ledger = ledger
        self._home = Path(home) if home is not None else codex_home()
        self._seen: dict[Path, tuple[int, int]] = {}
        self.latest_limits: dict[str, Any] | None = None
        self.latest_limits_at: float | None = None

    def scan(self, *, since_ts: float = 0.0, include_compressed: bool = False) -> int:
        """Import new and changed logs; returns how many ledger rows were added or changed."""
        root = self._home / "sessions"
        paths = list(root.rglob("rollout-*.jsonl"))
        if include_compressed:
            paths += root.rglob("rollout-*.jsonl.zst")

        changed = 0
        for path in sorted(paths):
            try:
                stat = path.stat()
                stamp = (stat.st_size, stat.st_mtime_ns)
                if self._seen.get(path) == stamp:
                    continue
                parsed = parse_log(path)
                changed += self._ledger.import_turns([r for r in parsed.rows if r["ts"] >= since_ts])
            except FileNotFoundError:
                continue  # codex compressed it meanwhile
            except OSError as exc:
                logger.warning("Could not read Codex log %s: %s", path.name, exc)
                continue
            except (ValueError, KeyError, TypeError, OverflowError) as exc:  # the last: a count too large to store
                logger.warning("Skipped Codex log %s: %s", path.name, exc)
                self._seen[path] = stamp
                continue
            self._seen[path] = stamp
            if parsed.limits_at is not None and parsed.limits_at >= (self.latest_limits_at or 0.0):
                self.latest_limits, self.latest_limits_at = parsed.limits, parsed.limits_at
        return changed
