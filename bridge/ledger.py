from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

_VALID_GROUPS = frozenset({"harness", "model", "folder", "day"})

# Subscription rows (OpenCode Go) carry a reported amount that is quota use, not money.
_MONEY_SUM = "SUM(CASE WHEN dollars_source != 'subscription' THEN dollars END)"
_QUOTA_SUM = "SUM(CASE WHEN dollars_source = 'subscription' THEN dollars END)"
_UNTOKENED_SUM = "COALESCE(SUM(CASE WHEN input_tokens IS NULL THEN 1 ELSE 0 END), 0)"
# opencode runs models that are paid by the turn too, so only the model tells that an unknown cost is plan use.
_UNKNOWN_GO_SUM = "COALESCE(SUM(CASE WHEN dollars IS NULL AND model LIKE 'opencode-go/%' THEN 1 ELSE 0 END), 0)"
_QUOTA_COLS = f",\n                {_QUOTA_SUM} AS quota_sum,\n                {_UNTOKENED_SUM} AS untokened,\n                {_UNKNOWN_GO_SUM} AS unknown_go"

_IMPORT_COLUMNS = (
    "ts",
    "session_id",
    "folder",
    "harness",
    "model",
    "effort",
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "thinking_tokens",
    "dollars",
    "dollars_source",
    "harness_session_id",
)

# Turns of another computer (ON-044) have its number in `machine`. Whoever does not ask for them means this one.
_HERE = "machine IS NULL"
_TURN_COLUMNS = ("ts", "harness", "model", "effort", "folder", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "thinking_tokens", "dollars", "dollars_source")
_TURN_FIELDS = ("ts", "harness", "model", "effort", "folder", "input", "output", "cache_read", "cache_write", "thinking", "dollars", "dollars_source")


def _safe_dollars(raw: Any) -> float | None:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val


def _safe_nonneg_float(raw: Any, default: float | None = 0.0) -> float | None:
    if raw is None:
        return default
    if isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(val) or val < 0.0:
        return None
    return val


# One row for every question to another model, or later piece of work (ON-039). What nobody counted stays NULL.
_HELPER_COLUMNS: dict[str, str] = {
    "id": "TEXT PRIMARY KEY",
    "kind": "TEXT",
    "look_in": "TEXT",
    "lead_session": "TEXT",
    "lead_turn": "TEXT",
    "lead_harness": "TEXT",
    "lead_model": "TEXT",
    "helper_session": "TEXT",
    "harness": "TEXT",
    "model": "TEXT",
    "effort": "TEXT",
    "allowed_by": "TEXT",
    "asked_at": "REAL NOT NULL",
    "started_at": "REAL",
    "ended_at": "REAL",
    "outcome": "TEXT",
    "report_chars": "INTEGER",
    "files_read": "INTEGER",
    "searches": "INTEGER",
    "files_changed": "INTEGER",
    "lines_added": "INTEGER",
    "lines_removed": "INTEGER",
    "commands": "INTEGER",
    "commands_failed": "INTEGER",
    "dollars": "REAL",
    "dollars_source": "TEXT",
}


def _helper_fields(given: dict[str, Any]) -> tuple[list[str], list[Any]]:
    unknown = [name for name in given if name not in _HELPER_COLUMNS]
    if unknown:
        raise ValueError(f"helper_calls has no column {', '.join(unknown)}")
    return list(given), list(given.values())


class Ledger:
    def __init__(self, path: Path, prices_path: Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._prices_path = Path(prices_path)
        self._families, self._flat_prices = self._load_prices(self._prices_path)
        self._init_db()

    @staticmethod
    def _load_prices(
        prices_path: Path,
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
        try:
            raw = json.loads(prices_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}, {}
        if not isinstance(raw, dict):
            return {}, {}
        if isinstance(raw.get("families"), dict):
            families: dict[str, list[dict[str, Any]]] = {}
            for name, tiers in raw["families"].items():
                if isinstance(tiers, list):
                    valid = [t for t in tiers if isinstance(t, dict)]
                    valid.sort(key=lambda t: str(t.get("from", "")))
                    families[str(name)] = valid
            return families, {}
        flat = {
            str(k): v
            for k, v in raw.items()
            if isinstance(v, dict) and "input" in v and "output" in v
        }
        return {}, flat

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS turns (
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
                    dollars_source TEXT NOT NULL,
                    harness_session_id TEXT,
                    import_key TEXT,
                    machine TEXT
                )
                """
            )
            cols = {
                row[1]
                for row in conn.execute("PRAGMA table_info(turns)").fetchall()
            }
            if "harness_session_id" not in cols:
                conn.execute("ALTER TABLE turns ADD COLUMN harness_session_id TEXT")
            if "import_key" not in cols:
                conn.execute("ALTER TABLE turns ADD COLUMN import_key TEXT")
            if "machine" not in cols:
                conn.execute("ALTER TABLE turns ADD COLUMN machine TEXT")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_turns_import_key ON turns (import_key)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_turns_ts ON turns (ts)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_turns_session ON turns (session_id)")
            columns = ", ".join(f"{name} {kind}" for name, kind in _HELPER_COLUMNS.items())
            conn.execute(f"CREATE TABLE IF NOT EXISTS helper_calls ({columns})")
            conn.commit()
        finally:
            conn.close()

    def helper_opened(self, row: dict[str, Any]) -> None:
        names, values = _helper_fields(row)
        self._write(f"INSERT INTO helper_calls ({', '.join(names)}) VALUES ({', '.join('?' * len(names))})", values)

    def helper_updated(self, call_id: str, **fields: Any) -> None:
        names, values = _helper_fields(fields)
        self._write(f"UPDATE helper_calls SET {', '.join(f'{name} = ?' for name in names)} WHERE id = ?", [*values, call_id])

    def open_helper_calls(self) -> list[dict[str, Any]]:
        """The questions that have no outcome yet."""
        conn = self._connect()
        try:
            conn.row_factory = sqlite3.Row
            return [dict(r) for r in conn.execute("SELECT * FROM helper_calls WHERE outcome IS NULL ORDER BY asked_at")]
        finally:
            conn.close()

    def _write(self, sql: str, values: list[Any]) -> None:
        conn = self._connect()
        try:
            conn.execute(sql, values)
            conn.commit()
        finally:
            conn.close()

    def _lookup_price(self, model: str, ts: float) -> dict[str, Any] | None:
        if not model:
            return None
        if self._families:
            matched_family: str | None = None
            if model in self._families:
                matched_family = model
            else:
                candidates = [
                    fam for fam in self._families if model.startswith(fam + "-")
                ]
                if candidates:
                    matched_family = max(candidates, key=len)
            if matched_family is None:
                return None
            day = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
            tiers = self._families[matched_family]
            chosen: dict[str, Any] | None = None
            for tier in tiers:
                if str(tier.get("from", "")) <= day:
                    chosen = tier
            if chosen is None and tiers:
                chosen = tiers[0]
            return chosen

        return self._flat_prices.get(model)

    def _resolve_cost(
        self, model: str, usage: dict[str, Any], ts: float
    ) -> tuple[float | None, str]:
        source = str(usage.get("dollars_source") or "unknown")
        raw_dollars = usage.get("dollars")
        if source == "subscription":
            safe = _safe_dollars(raw_dollars)
            if safe is None:
                return None, "unknown"
            return safe, source
        if source in {"reported", "estimated"} and raw_dollars is not None:
            safe = _safe_dollars(raw_dollars)
            if safe is None:
                return None, "unknown"
            return safe, source

        inp = _safe_nonneg_float(usage.get("input"), default=None)
        out = _safe_nonneg_float(usage.get("output"), default=None)
        if inp is None or out is None:
            return None, "unknown"

        price = self._lookup_price(model, ts)
        if price is None:
            return None, "unknown"

        p_in = float(price["input"])
        p_out = float(price["output"])
        p_cache = float(price.get("cache_read", price.get("cached", 0.0)))
        cache_read = _safe_nonneg_float(usage.get("cache_read"), default=0.0)
        thinking = _safe_nonneg_float(usage.get("thinking"), default=0.0)
        if cache_read is None or thinking is None:
            return None, "unknown"

        dollars = (
            inp * p_in
            + cache_read * p_cache
            + (out + thinking) * p_out
        ) / 1_000_000.0
        if not math.isfinite(dollars) or dollars < 0.0:
            return None, "unknown"
        return dollars, "estimated"

    def record(
        self,
        session_id: str,
        folder: str,
        harness: str,
        effort: str | None,
        usage: dict[str, Any],
        ts: float,
        *,
        harness_session_id: str | None = None,
    ) -> None:
        model = str(usage.get("model") or "")
        dollars, source = self._resolve_cost(model, usage, ts)
        conn = self._connect()
        try:
            conn.execute(
                """
                INSERT INTO turns (
                    ts, session_id, folder, harness, model, effort,
                    input_tokens, output_tokens, cache_read_tokens,
                    cache_write_tokens, thinking_tokens, dollars, dollars_source,
                    harness_session_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    float(ts),
                    session_id,
                    folder,
                    harness,
                    model,
                    effort,
                    usage.get("input"),
                    usage.get("output"),
                    usage.get("cache_read"),
                    usage.get("cache_write"),
                    usage.get("thinking"),
                    dollars,
                    source,
                    str(harness_session_id) if harness_session_id else None,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def missing_opencode_usage(self) -> list[tuple[int, str, float, str]]:
        conn = self._connect()
        try:
            return conn.execute(f"""
                SELECT id, harness_session_id, ts, model FROM turns
                WHERE {_HERE} AND harness = 'opencode' AND harness_session_id IS NOT NULL
                    AND model LIKE 'opencode-go/%' AND input_tokens IS NULL
            """).fetchall()
        finally:
            conn.close()

    def fill_opencode_usage(self, rows: list[tuple]) -> int:
        conn = self._connect()
        try:
            with conn:
                return conn.executemany(f"""
                    UPDATE turns SET input_tokens=?, output_tokens=?, thinking_tokens=?,
                        cache_read_tokens=?, cache_write_tokens=?,
                        dollars_source=CASE WHEN dollars IS NULL AND ? IS NOT NULL THEN 'subscription' ELSE dollars_source END,
                        dollars=COALESCE(dollars, ?)
                    WHERE id=? AND {_HERE} AND harness='opencode' AND input_tokens IS NULL
                """, rows).rowcount
        finally:
            conn.close()

    def import_turns(self, rows: list[dict[str, Any]]) -> int:
        """Add or update turns read from another tool's logs, keyed by ``import_key``.

        Returns how many rows were added or changed, so a repeat import returns 0.
        """
        if not rows:
            return 0
        updates = ", ".join(f"{col} = excluded.{col}" for col in _IMPORT_COLUMNS)
        differs = " OR ".join(f"turns.{col} IS NOT excluded.{col}" for col in _IMPORT_COLUMNS)
        query = f"""
            INSERT INTO turns (import_key, {", ".join(_IMPORT_COLUMNS)})
            VALUES (?{", ?" * len(_IMPORT_COLUMNS)})
            ON CONFLICT (import_key) DO UPDATE SET {updates} WHERE {differs}
        """
        changed = 0
        conn = self._connect()
        try:
            for row in rows:
                dollars = _safe_dollars(row["dollars"])
                source = "unknown" if dollars is None else str(row["dollars_source"])
                values = (
                    str(row["import_key"]),
                    float(row["ts"]),
                    str(row["session_id"]),
                    str(row["folder"]),
                    str(row["harness"]),
                    str(row["model"]),
                    row["effort"],
                    row["input"],
                    row["output"],
                    row["cache_read"],
                    row["cache_write"],
                    row["thinking"],
                    dollars,
                    source,
                    row["harness_session_id"],
                )
                changed += conn.execute(query, values).rowcount
            conn.commit()
        finally:
            conn.close()
        return changed

    def own_turns(self, since: float) -> list[dict[str, Any]]:
        """This computer's turns, for another one: nothing in them says which chat they were in."""
        conn = self._connect()
        try:
            rows = conn.execute(f"SELECT id, {', '.join(_TURN_COLUMNS)} FROM turns WHERE ts >= ? AND {_HERE} ORDER BY id", (float(since),)).fetchall()
        finally:
            conn.close()
        return [{"number": row[0], **dict(zip(_TURN_FIELDS, row[1:]))} for row in rows]

    def take_turns(self, machine: str, rows: list[dict[str, Any]], since: float) -> int:
        """Make another computer's turns from ``since`` on what these say: `own_turns` of its ledger. How many were added,
        changed or went."""
        wanted = {f"{machine}:{int(row['number'])}": tuple(row[field] for field in _TURN_FIELDS) for row in rows}
        columns = ", ".join(_TURN_COLUMNS)
        conn = self._connect()
        try:
            with conn:
                known = {row[0]: tuple(row[1:]) for row in conn.execute(f"SELECT import_key, {columns} FROM turns WHERE machine = ? AND ts >= ?", (machine, float(since)))}
                gone = [(key,) for key in known if wanted.get(key) != known[key]]
                new = [(key, machine, *turn) for key, turn in wanted.items() if known.get(key) != turn]
                conn.executemany("DELETE FROM turns WHERE import_key = ?", gone)
                conn.executemany(f"INSERT OR REPLACE INTO turns (import_key, machine, session_id, {columns}) VALUES (?, ?, ''{', ?' * len(_TURN_COLUMNS)})", new)
        finally:
            conn.close()
        return len({key for key, *_ in [*gone, *new]})

    def shares(self, since_ts: float) -> list[dict[str, Any]]:
        """This computer's turns from then on, by tool, model and folder together. A number that no turn told is None."""
        query = f"""
            SELECT harness, model, folder, COUNT(*) AS turns,
                SUM(input_tokens) AS input, SUM(output_tokens) AS output, SUM(cache_read_tokens) AS cached,
                SUM(thinking_tokens) AS thinking, {_MONEY_SUM} AS money, {_QUOTA_SUM} AS quota,
                SUM(CASE WHEN dollars IS NULL THEN 1 ELSE 0 END) AS undollared
            FROM turns
            WHERE ts >= ? AND {_HERE}
            GROUP BY harness, model, folder
        """
        conn = self._connect()
        try:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(query, (float(since_ts),))]
        finally:
            conn.close()

    def totals(
        self, since_ts: float, group_by: str, *, with_quota: bool = False, machine: str | list[str] | None = None
    ) -> list[dict[str, Any]]:
        """``machine``: None is this computer, a number another one, a list this one and those, and "*" all there ever were."""
        if group_by not in _VALID_GROUPS:
            raise ValueError(f"Unsupported group_by: {group_by!r}")

        if group_by == "day":
            key_expr = "strftime('%Y-%m-%d', ts, 'unixepoch', 'localtime')"
        else:
            key_expr = group_by

        whose, of = _HERE, ()
        if isinstance(machine, list):
            whose, of = f"({_HERE} OR machine IN ({', '.join('?' * len(machine))}))", tuple(machine)
        elif machine is not None:
            whose, of = ("1", ()) if machine == "*" else ("machine = ?", (machine,))
        quota_cols = _QUOTA_COLS if with_quota else ""
        query = f"""
            SELECT
                {key_expr} AS grp_key,
                COALESCE(SUM(input_tokens), 0) AS input_sum,
                COALESCE(SUM(output_tokens), 0) AS output_sum,
                COALESCE(SUM(cache_read_tokens), 0) AS cache_read_sum,
                COALESCE(SUM(cache_write_tokens), 0) AS cache_write_sum,
                COALESCE(SUM(thinking_tokens), 0) AS thinking_sum,
                {_MONEY_SUM} AS dollars_sum,
                SUM(CASE WHEN dollars IS NULL THEN 1 ELSE 0 END) AS unknown_turns,
                COUNT(*) AS turns{quota_cols}
            FROM turns
            WHERE ts >= ? AND {whose}
            GROUP BY grp_key
            ORDER BY grp_key ASC
        """
        conn = self._connect()
        try:
            rows = conn.execute(query, (float(since_ts), *of)).fetchall()
        finally:
            conn.close()

        out: list[dict[str, Any]] = []
        for row in rows:
            item: dict[str, Any] = {
                "key": row[0],
                "input": int(row[1]),
                "output": int(row[2]),
                "cache_read": int(row[3]),
                "cache_write": int(row[4]),
                "thinking": int(row[5]),
                "dollars": _safe_dollars(row[6]),
                "unknown_turns": int(row[7]),
                "turns": int(row[8]),
            }
            if with_quota:
                item["quota_dollars"] = _safe_dollars(row[9])
                item["untokened_turns"] = int(row[10] or 0)
                item["unknown_go_turns"] = int(row[11] or 0)
            out.append(item)
        return out

    @staticmethod
    def _totals_result(row: Any, with_quota: bool) -> dict[str, Any]:
        if row is None:
            result: dict[str, Any] = {"dollars": None, "unknown_turns": 0, "turns": 0}
            if with_quota:
                result["quota_dollars"] = None
                result["untokened_turns"] = result["unknown_go_turns"] = 0
            return result
        result = {
            "dollars": _safe_dollars(row[0]),
            "unknown_turns": int(row[1] or 0),
            "turns": int(row[2] or 0),
        }
        if with_quota:
            result["quota_dollars"] = _safe_dollars(row[3])
            result["untokened_turns"] = int(row[4] or 0)
            result["unknown_go_turns"] = int(row[5] or 0)
        return result

    def _summary_query(self, where: str, params: tuple[Any, ...], with_quota: bool) -> Any:
        quota_cols = _QUOTA_COLS if with_quota else ""
        query = f"""
            SELECT
                {_MONEY_SUM} AS dollars_sum,
                COALESCE(SUM(CASE WHEN dollars IS NULL THEN 1 ELSE 0 END), 0) AS unknown_turns,
                COUNT(*) AS turns{quota_cols}
            FROM turns
            WHERE {where} AND {_HERE}
        """
        conn = self._connect()
        try:
            return conn.execute(query, params).fetchone()
        finally:
            conn.close()

    def session_totals(
        self, session_id: str, *, with_quota: bool = False
    ) -> dict[str, Any]:
        row = self._summary_query("session_id = ?", (str(session_id),), with_quota)
        return self._totals_result(row, with_quota)

    def thread_totals(self, harness: str, harness_session_id: str) -> dict[str, Any]:
        """Totals for one of the harness's own sessions, its subagents included."""
        where = "harness = ? AND harness_session_id = ?"
        row = self._summary_query(where, (harness, harness_session_id), True)
        return self._totals_result(row, True)

    def range_totals(
        self,
        since_ts: float,
        *,
        harness: str | None = None,
        with_quota: bool = False,
    ) -> dict[str, Any]:
        if harness is not None:
            row = self._summary_query(
                "ts >= ? AND harness = ?", (float(since_ts), str(harness)), with_quota
            )
        else:
            row = self._summary_query("ts >= ?", (float(since_ts),), with_quota)
        return self._totals_result(row, with_quota)

    def harness_session_ids(self, since_ts: float, harness: str) -> set[str]:
        query = f"""
            SELECT DISTINCT harness_session_id
            FROM turns
            WHERE ts >= ? AND harness = ? AND {_HERE} AND harness_session_id IS NOT NULL AND harness_session_id != ''
        """
        conn = self._connect()
        try:
            rows = conn.execute(query, (float(since_ts), str(harness))).fetchall()
        finally:
            conn.close()
        return {str(row[0]) for row in rows if row[0]}

    def session_ids_in_range(self, since_ts: float, harness: str) -> set[str]:
        query = f"""
            SELECT DISTINCT session_id
            FROM turns
            WHERE ts >= ? AND harness = ? AND {_HERE}
        """
        conn = self._connect()
        try:
            rows = conn.execute(query, (float(since_ts), str(harness))).fetchall()
        finally:
            conn.close()
        return {str(row[0]) for row in rows if row[0]}
