"""Read-only local Claude Code transcript spend estimator (never modifies ~/.claude).

A month of transcripts can be gigabytes. So what each file adds to the month is kept, here and in a file
of Bridge's own, and only what was written since is read (ON-043).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
import time
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

MAX_FIELD_TOKENS = 1_000_000_000

# How Claude Code marks records written by a Bridge session (claude-agent-sdk).
BRIDGE_ENTRYPOINT = "sdk-py"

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


# One answer of Claude's, as far as it matters here: what tells it from others (None: nothing does), its
# session, whether it was written outside Bridge, and what it adds: dollars, UNKNOWN, or None for nothing.
_Answer = tuple[tuple[Any, Any] | None, str | None, bool, float | str | None]
UNKNOWN = "unknown"
# How much of what was read last is looked at again, to see whether a file was only added to.
_MARK_BYTES = 256
_STORE_VERSION = 1


@dataclass
class _Transcript:
    size: int
    mtime_ns: int
    offset: int = 0  # up to here it was read, always to the end of a line
    mark: bytes = b""  # the last bytes before that
    answers: list[_Answer] = field(default_factory=list)
    unfinished: list[_Answer] = field(default_factory=list)  # from a last line without an end, which is read again


def _answer(raw: bytes, month: str) -> _Answer | None:
    """What a line of a transcript adds to the month; None if it is not an answer of that month."""
    # Nearly all of a transcript is what tools gave back; taking that apart takes most of the time.
    if b'"assistant"' not in raw or b'"usage"' not in raw:
        return None
    try:
        rec = json.loads(raw.decode("utf-8", errors="ignore"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(rec, dict) or rec.get("type") != "assistant":
        return None
    if _parse_ts_month_utc(rec.get("timestamp")) != month:
        return None
    msg = rec.get("message")
    if not isinstance(msg, dict):
        return None
    usage = msg.get("usage")
    if not isinstance(usage, dict) or not usage:
        return None

    ids = (msg.get("id"), rec.get("requestId"))
    key = None if ids == (None, None) else ids
    sid = rec.get("sessionId")
    entrypoint = rec.get("entrypoint")
    outside = isinstance(entrypoint, str) and entrypoint not in ("", BRIDGE_ENTRYPOINT)

    model_id = msg.get("model")
    total_tokens = _usage_total_tokens(usage)
    adds: float | str | None
    if total_tokens is None:
        adds = UNKNOWN
    elif total_tokens <= 0 and (not model_id or str(model_id).strip().lower() == "<synthetic>"):
        adds = None
    else:
        adds = record_cost(usage, model_id if isinstance(model_id, str) else None)
        if adds is None and total_tokens > 0:
            adds = UNKNOWN
    return key, sid if isinstance(sid, str) else None, outside, adds


def _read_on(path: Path, stat: os.stat_result, month: str, known: _Transcript | None) -> _Transcript:
    """The transcript as it is now, of which ``known`` has been read before."""
    with path.open("rb") as fh:
        if known is not None:
            fh.seek(max(0, known.offset - _MARK_BYTES))
            if fh.read(min(known.offset, _MARK_BYTES)) != known.mark:
                known = None  # written anew
                fh.seek(0)
        now = _Transcript(stat.st_size, stat.st_mtime_ns)
        if known is not None:
            now.offset, now.mark, now.answers = known.offset, known.mark, list(known.answers)
        # An answer stands there once for each of its parts. Only the first of them can ever count.
        seen = {answer[:3] for answer in now.answers if answer[0] is not None}
        for raw in fh:
            answer = _answer(raw, month)
            if answer is not None and answer[:3] in seen:
                answer = None
            if not raw.endswith(b"\n"):
                now.unfinished = [answer] if answer is not None else []
                break
            now.offset += len(raw)
            now.mark = (now.mark + raw[-_MARK_BYTES:])[-_MARK_BYTES:]
            if answer is not None:
                now.answers.append(answer)
                if answer[0] is not None:
                    seen.add(answer[:3])
    return now


def _add_up(
    transcripts: Iterable[tuple[str, _Transcript]], excluded: set[str]
) -> dict[str, Any]:
    seen_keys: set[tuple[Any, Any]] = set()
    dollars_sum = 0.0
    known_turns = 0
    unknown_turns = 0
    for stem, transcript in transcripts:
        in_ledger = stem in excluded
        for key, sid, outside, adds in (*transcript.answers, *transcript.unfinished):
            if not outside and (in_ledger or sid in excluded):
                continue
            if key is not None:
                if key in seen_keys:
                    continue
                seen_keys.add(key)
            if adds == UNKNOWN:
                unknown_turns += 1
            elif adds is not None:
                dollars_sum += float(adds)
                known_turns += 1
    valid_dollars = (
        dollars_sum if (known_turns > 0 and math.isfinite(dollars_sum) and dollars_sum >= 0.0) else None
    )
    return {
        "dollars": valid_dollars,
        "unknown_turns": unknown_turns,
        "turns": known_turns + unknown_turns,
    }


class _Store:
    """What was read, in a file of Bridge's own, for the next start. Without it everything is read again."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)

    def _open(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self._path)
        db.execute("CREATE TABLE IF NOT EXISTS about (what TEXT NOT NULL)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS transcripts (path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER,"
            " offset INTEGER, mark BLOB, answers TEXT, unfinished TEXT)"
        )
        return db

    def load(self, about: str) -> dict[str, _Transcript]:
        """What was kept about the same month, folder and prices."""
        try:
            with closing(self._open()) as db:
                if db.execute("SELECT what FROM about").fetchall() != [(about,)]:
                    return {}
                return {
                    path: _Transcript(size, mtime_ns, offset, mark, _from_json(answers), _from_json(unfinished))
                    for path, size, mtime_ns, offset, mark, answers, unfinished in db.execute(
                        "SELECT path, size, mtime_ns, offset, mark, answers, unfinished FROM transcripts"
                    )
                }
        except (sqlite3.Error, OSError, ValueError, TypeError):
            try:
                self._path.unlink(missing_ok=True)  # `save` makes a new one
            except OSError:
                pass
            return {}

    def save(self, about: str, changed: dict[str, _Transcript], gone: Iterable[str]) -> None:
        try:
            with closing(self._open()) as db, db:
                if db.execute("SELECT what FROM about").fetchall() != [(about,)]:
                    db.execute("DELETE FROM about")
                    db.execute("DELETE FROM transcripts")
                    db.execute("INSERT INTO about VALUES (?)", (about,))
                db.executemany("DELETE FROM transcripts WHERE path = ?", [(path,) for path in gone])
                db.executemany(
                    "INSERT OR REPLACE INTO transcripts VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (path, t.size, t.mtime_ns, t.offset, t.mark, json.dumps(t.answers), json.dumps(t.unfinished))
                        for path, t in changed.items()
                    ],
                )
        except (sqlite3.Error, OSError):
            pass


def _from_json(text: str) -> list[_Answer]:
    return [(None if key is None else tuple(key), sid, outside, adds) for key, sid, outside, adds in json.loads(text)]


class Stopped(Exception):
    """Bridge closes, and nobody waits for the rest."""


class _MonthSpend:
    """The transcripts of one month, as far as they were read."""

    def __init__(self, store: _Store | None = None) -> None:
        self.stopped = threading.Event()
        self._store = store
        self._about: str | None = None
        self._files: dict[str, _Transcript] = {}

    def spend(self, root: Path, now_utc: datetime, exclude_session_ids: Iterable[str]) -> dict[str, Any]:
        projects_dir = root / "projects"
        if not projects_dir.is_dir():
            return {"dollars": None, "unknown_turns": 0, "turns": 0}
        month = f"{now_utc.year:04d}-{now_utc.month:02d}"
        month_start_ts = datetime(now_utc.year, now_utc.month, 1, tzinfo=timezone.utc).timestamp()
        prices = repr((CLAUDE_PRICES, CACHE_WRITE_5M_MULT, CACHE_WRITE_1H_MULT, FAST_MODE_MULT, MAX_FIELD_TOKENS))
        about = json.dumps([_STORE_VERSION, month, str(root), hashlib.sha256(prices.encode()).hexdigest()])
        if about != self._about:
            self._about = about
            self._files = self._store.load(about) if self._store is not None else {}

        files: dict[str, _Transcript] = {}
        changed: dict[str, _Transcript] = {}
        stems: list[tuple[str, _Transcript]] = []
        for path in projects_dir.rglob("*.jsonl"):
            if self.stopped.is_set():
                if self._store is not None and changed:
                    self._store.save(about, changed, ())  # the next start goes on from there
                raise Stopped
            name = str(path)
            known = self._files.get(name)
            try:
                stat = path.stat()
                if stat.st_mtime < month_start_ts:
                    continue
                if known is None or (known.size, known.mtime_ns) != (stat.st_size, stat.st_mtime_ns):
                    known = changed[name] = _read_on(path, stat, month, known)
            except OSError:
                continue
            files[name] = known
            stems.append((path.stem, known))
        gone = self._files.keys() - files.keys()
        self._files = files
        if self._store is not None and (changed or gone):
            self._store.save(about, changed, gone)
        return _add_up(stems, {str(s) for s in exclude_session_ids if s})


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
    now_utc = now.astimezone(timezone.utc) if now is not None else datetime.now(timezone.utc)
    return _MonthSpend().spend(root, now_utc, exclude_session_ids)


class ClaudeSpendCache:
    """Thread-safe TTL cache for local Claude Code transcript scans (strictly read-only there).

    ``store``: a file of Bridge's own that keeps what was read for the next start.
    """

    def __init__(self, ttl_seconds: float = 60.0, store: Path | None = None) -> None:
        self._ttl = float(ttl_seconds)
        self._month = _MonthSpend(_Store(store) if store is not None else None)
        self._lock = threading.Lock()
        self._cache_key: tuple[str, str, frozenset[str]] | None = None
        self._cached_at: float = 0.0
        self._cached_val: dict[str, Any] | None = None

    def stop(self) -> None:
        """Bridge closes. A process ends only when its threads have, and reading everything for the first time can take half a minute."""
        self._month.stopped.set()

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

            value = self._month.spend(root, now_utc, exclude_session_ids)
            self._cache_key = key
            self._cached_at = time.monotonic()
            self._cached_val = dict(value)
            return dict(value)
