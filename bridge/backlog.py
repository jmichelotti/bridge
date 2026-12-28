from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import sqlite3
import time
import uuid
from collections.abc import Collection, Mapping
from datetime import datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any

SCHEMA_VERSION = 3  # 2: a task from elsewhere is there only once. 3: the lists and the offers of a triage (ON-047)

VALID_KINDS = frozenset({"task", "brain_dump", "note"})
VALID_STATUSES = frozenset({"backlog", "ready", "in_progress", "done", "archived"})
ACTIVE_STATUSES = frozenset({"backlog", "ready", "in_progress"})
VALID_PRIORITIES = frozenset({"low", "medium", "high", "urgent"})
VALID_SESSION_ROLES = frozenset({"work", "promptify", "review"})

LISTS = ("next", "waiting", "needs_you", "later")  # where a triage puts a task (ON-047)
_ON_THE_WAY = frozenset({"none", "sending", "sent", "unknown"})
_OFFER_VALUES: dict[str, frozenset[str] | None] = {  # what of an offer can change, and the words there are for it
    "state": frozenset({"open", "starting", "started", "finished", "replaced", "withdrawn"}),
    "prompt_is": _ON_THE_WAY,
    "report_is": _ON_THE_WAY,
    **dict.fromkeys(("session_id", "launched", "copied_at", "started_at", "finished_at", "checked_at")),
}
_STAMPED = {"started": "started_at", "finished": "finished_at"}

_DEFAULT_KEYS = frozenset(
    {
        "default_harness",
        "default_model",
        "default_effort",
        "default_mode",
        "default_blueprint_id",
    }
)

_PATCH_KEYS = frozenset(
    {
        "title",
        "body",
        "kind",
        "status",
        "folder",
        "priority",
        "parent_id",
        "default_harness",
        "default_model",
        "default_effort",
        "default_mode",
        "default_blueprint_id",
        "start_at",
        "due_at",
        "external_source",
        "external_key",
        "external_url",
        "external_meta",
    }
)

_POSITION_STEP = 1000.0
_MIN_POSITION_GAP = 1e-6
_SLUG_BAD_RE = re.compile(r"[^a-z0-9]+")
_UNSET: Any = object()
# What came from a source that is not the one in use is out of sight, unless a chat has worked on it here. What lies in a
# project that the operator has left out is so without exception (ON-048).
_IN_SIGHT = (
    "(external_source IS NULL OR external_source IS ? OR EXISTS (SELECT 1 FROM item_sessions WHERE item_id = items.id)) "
    "AND NOT (external_key IS NOT NULL AND external_source IS ? AND EXISTS (SELECT 1 FROM json_each(?) WHERE value IN (json_extract(external_meta_json, '$.there.place'), json_extract(external_meta_json, '$.out_by'))))"
)


class BacklogError(ValueError):
    """Raised on invalid backlog arguments or missing records."""


def normalize_folder(raw: str | Path | None) -> tuple[str | None, str]:
    """Return (display_folder, normalized_folder_key), as the system tells folders apart."""
    if raw is None:
        return None, ""
    if isinstance(raw, Path):
        text = str(raw)
    elif isinstance(raw, str):
        text = raw
    else:
        raise BacklogError("Folder must be a string or null.")

    cleaned = text.strip()
    if not cleaned:
        return None, ""

    norm_key = os.path.normcase(os.path.normpath(cleaned))

    # Strip trailing separators for display except Windows drive roots (e.g. "E:\") and Linux's "/"
    display = cleaned
    root = 3 if os.sep == "\\" else 1
    while len(display) > root and display[-1] in (os.sep, "/"):
        display = display[:-1]
    if len(display) == 3 and display[1] == ":" and display[2] == "/":
        display = display[:2] + "\\"
    return display, norm_key


def safe_slug(text: str, fallback: str = "item") -> str:
    cleaned = _SLUG_BAD_RE.sub("-", str(text or "").lower()).strip("-")
    slug = cleaned[:48].strip("-")
    return slug or fallback


def _folder_basename(folder: str | None) -> str:
    if not folder:
        return "General"
    trimmed = folder.rstrip("\\/")
    if not trimmed:
        return folder
    parts = re.split(r"[\\/]", trimmed)
    return parts[-1] or folder


def _validate_title(raw: Any) -> str:
    if not isinstance(raw, str):
        raise BacklogError("Title must be a string.")
    cleaned = raw.strip()
    if not cleaned:
        raise BacklogError("Title cannot be empty.")
    return cleaned


def _validate_body(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise BacklogError("Body must be a string.")
    return raw


def _validate_enum(value: Any, allowed: frozenset[str], field: str) -> str:
    if not isinstance(value, str):
        raise BacklogError(f"Invalid {field}: expected one of {sorted(allowed)}.")
    cleaned = value.strip().lower()
    if cleaned not in allowed:
        raise BacklogError(f"Invalid {field} {value!r}; expected one of {sorted(allowed)}.")
    return cleaned


def _validate_priority(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BacklogError("Priority must be a string or null.")
    cleaned = value.strip().lower()
    if not cleaned:
        return None
    if cleaned not in VALID_PRIORITIES:
        raise BacklogError(
            f"Invalid priority {value!r}; expected one of {sorted(VALID_PRIORITIES)} or null."
        )
    return cleaned


def _validate_optional_str(value: Any, field: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BacklogError(f"{field} must be a string or null.")
    cleaned = value.strip()
    return cleaned or None


def _validate_timestamp(value: Any, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BacklogError(f"{field} must be a finite number or null.")
    num = float(value)
    if not math.isfinite(num):
        raise BacklogError(f"{field} must be a finite number.")
    return num


def _validate_external_meta(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise BacklogError("external_meta must be a JSON object or null.")
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError) as exc:
        raise BacklogError(f"external_meta is not JSON-serializable: {exc}") from exc


def _parse_external_meta(raw: str | None) -> dict[str, Any] | None:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _fmt_ts(ts: float | None) -> str:
    if ts is None:
        return "—"
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError, OverflowError):
        return "—"


def fingerprint(title: str, body: str) -> str:
    """Tells whether the text of a task is still the one it had."""
    return hashlib.sha256(f"{title}\0{body}".encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _triage(row: sqlite3.Row) -> dict[str, Any] | None:
    """Where the last triage put an item, and whether its text has changed since."""
    put = _parse_external_meta(row["triage_json"])
    if put is None:
        return None
    seen = put.pop("seen", None)
    return {**put, "changed": seen != fingerprint(str(row["title"]), str(row["body"] or ""))}


class BacklogStore:
    """SQLite-backed store for Bridge's per-project Backlog & Tasklist."""

    def __init__(self, path: Path) -> None:
        self.shown_source: str | None = None  # the source whose tasks are listed (bridge/tasksource.py)
        self.left_out: frozenset[str] = frozenset()  # its projects whose tasks are not
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @property
    def path(self) -> Path:
        return self._path

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_db(self) -> None:
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            before = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if 0 < before < SCHEMA_VERSION:
                self._keep_a_copy(conn, before)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY,
                    folder TEXT,
                    folder_key TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL,
                    status TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL DEFAULT '',
                    position REAL NOT NULL,
                    priority TEXT,
                    parent_id TEXT REFERENCES items(id) ON DELETE SET NULL,
                    default_harness TEXT,
                    default_model TEXT,
                    default_effort TEXT,
                    default_mode TEXT,
                    default_blueprint_id TEXT,
                    start_at REAL,
                    due_at REAL,
                    external_source TEXT,
                    external_key TEXT,
                    external_url TEXT,
                    external_meta_json TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    completed_at REAL,
                    triage_json TEXT
                )
                """
            )
            if "triage_json" not in {row["name"] for row in conn.execute("PRAGMA table_info(items)")}:
                conn.execute("ALTER TABLE items ADD COLUMN triage_json TEXT")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS item_sessions (
                    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'work',
                    created_at REAL NOT NULL,
                    PRIMARY KEY (item_id, session_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS offers (
                    id TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    offered_json TEXT NOT NULL,
                    launched_json TEXT,
                    session_id TEXT,
                    state TEXT NOT NULL DEFAULT 'open',
                    prompt_is TEXT NOT NULL DEFAULT 'none',
                    report_is TEXT NOT NULL DEFAULT 'none',
                    created_at REAL NOT NULL,
                    copied_at REAL,
                    started_at REAL,
                    finished_at REAL,
                    checked_at REAL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS offer_items (
                    offer_id TEXT NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
                    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                    place INTEGER NOT NULL,
                    PRIMARY KEY (offer_id, item_id)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_offer_items_item "
                "ON offer_items (item_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_folder_pos "
                "ON items (folder_key, position, created_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_parent ON items (parent_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_items_external "
                "ON items (external_source, external_key)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_item_sessions_session "
                "ON item_sessions (session_id)"
            )
            if before < 2:
                # Nothing in Bridge has written a key twice, but the file has to open whatever is in it.
                conn.execute(
                    "UPDATE items SET external_key = NULL WHERE external_key IS NOT NULL AND rowid NOT IN "
                    "(SELECT MIN(rowid) FROM items WHERE external_key IS NOT NULL GROUP BY external_source, external_key)"
                )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_items_outside "
                "ON items (external_source, external_key) WHERE external_key IS NOT NULL"
            )
            if before < SCHEMA_VERSION:
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()
        finally:
            conn.close()

    def _keep_a_copy(self, conn: sqlite3.Connection, version: int) -> None:
        """The file as it is, once, before it is changed: backlog.v1.sqlite."""
        copy = self._path.with_suffix(f".v{version}{self._path.suffix}")
        if copy.exists():
            return
        new = copy.with_suffix(".new")
        new.unlink(missing_ok=True)
        conn.execute("VACUUM INTO ?", (str(new),))
        os.replace(new, copy)

    def _next_position(self, conn: sqlite3.Connection, folder_key: str, *, on_top: bool = False) -> float:
        first, last = conn.execute(
            "SELECT MIN(position), MAX(position) FROM items WHERE folder_key = ?",
            (folder_key,),
        ).fetchone()
        if last is None:
            return _POSITION_STEP
        return float(first) - _POSITION_STEP if on_top else float(last) + _POSITION_STEP

    def _assert_parent_valid(
        self,
        conn: sqlite3.Connection,
        parent_id: str | None,
        *,
        self_id: str | None = None,
    ) -> str | None:
        if parent_id is None:
            return None
        pid = _validate_optional_str(parent_id, "parent_id")
        if pid is None:
            return None
        if self_id is not None and pid == self_id:
            raise BacklogError("An item cannot be its own parent.")

        cursor_id: str | None = pid
        seen: set[str] = set()
        first = True
        while cursor_id is not None:
            if cursor_id in seen:
                raise BacklogError("Parent relationship would form a cycle.")
            seen.add(cursor_id)
            row = conn.execute(
                "SELECT id, parent_id FROM items WHERE id = ?", (cursor_id,)
            ).fetchone()
            if row is None:
                if first:
                    raise BacklogError(f"Parent item not found: {pid!r}")
                break
            first = False
            next_pid = row["parent_id"]
            if self_id is not None and next_pid == self_id:
                raise BacklogError("Parent relationship would form a cycle.")
            cursor_id = next_pid
        return pid

    def _hydrate_rows(
        self, conn: sqlite3.Connection, rows: list[sqlite3.Row]
    ) -> list[dict[str, Any]]:
        if not rows:
            return []
        ids = [str(r["id"]) for r in rows]
        placeholders = ",".join("?" for _ in ids)

        # Batch sessions
        sessions_by_item: dict[str, list[dict[str, Any]]] = {iid: [] for iid in ids}
        sess_rows = conn.execute(
            f"""
            SELECT item_id, session_id, role, created_at
            FROM item_sessions
            WHERE item_id IN ({placeholders})
            ORDER BY created_at DESC, session_id ASC
            """,
            ids,
        ).fetchall()
        for sr in sess_rows:
            sessions_by_item[str(sr["item_id"])].append(
                {
                    "session_id": str(sr["session_id"]),
                    "role": str(sr["role"]),
                    "created_at": float(sr["created_at"]),
                }
            )

        # Batch child counts (excluding archived children from counts? No, include non-archived)
        child_counts: dict[str, tuple[int, int]] = {}
        cc_rows = conn.execute(
            f"""
            SELECT
                parent_id,
                COUNT(*) AS total_cnt,
                SUM(CASE WHEN status = 'done' THEN 1 ELSE 0 END) AS done_cnt
            FROM items
            WHERE parent_id IN ({placeholders}) AND status != 'archived'
            GROUP BY parent_id
            """,
            ids,
        ).fetchall()
        for cr in cc_rows:
            child_counts[str(cr["parent_id"])] = (
                int(cr["total_cnt"] or 0),
                int(cr["done_cnt"] or 0),
            )

        # Batch parent titles
        parent_ids = sorted({str(r["parent_id"]) for r in rows if r["parent_id"]})
        parent_titles: dict[str, str] = {}
        if parent_ids:
            p_ph = ",".join("?" for _ in parent_ids)
            p_rows = conn.execute(
                f"SELECT id, title FROM items WHERE id IN ({p_ph})",
                parent_ids,
            ).fetchall()
            for pr in p_rows:
                parent_titles[str(pr["id"])] = str(pr["title"])

        out: list[dict[str, Any]] = []
        for r in rows:
            iid = str(r["id"])
            pid = str(r["parent_id"]) if r["parent_id"] else None
            c_total, c_done = child_counts.get(iid, (0, 0))
            out.append(
                {
                    "id": iid,
                    "folder": r["folder"],
                    "folder_key": str(r["folder_key"] or ""),
                    "kind": str(r["kind"]),
                    "status": str(r["status"]),
                    "title": str(r["title"]),
                    "body": str(r["body"] or ""),
                    "position": float(r["position"]),
                    "priority": r["priority"],
                    "parent_id": pid,
                    "parent_title": parent_titles.get(pid) if pid else None,
                    "children_count": c_total,
                    "children_done_count": c_done,
                    "default_harness": r["default_harness"],
                    "default_model": r["default_model"],
                    "default_effort": r["default_effort"],
                    "default_mode": r["default_mode"],
                    "default_blueprint_id": r["default_blueprint_id"],
                    "start_at": float(r["start_at"]) if r["start_at"] is not None else None,
                    "due_at": float(r["due_at"]) if r["due_at"] is not None else None,
                    "external_source": r["external_source"],
                    "external_key": r["external_key"],
                    "external_url": r["external_url"],
                    "external_meta": _parse_external_meta(r["external_meta_json"]),
                    "created_at": float(r["created_at"]),
                    "updated_at": float(r["updated_at"]),
                    "completed_at": (
                        float(r["completed_at"]) if r["completed_at"] is not None else None
                    ),
                    "sessions": sessions_by_item.get(iid, []),
                    "triage": _triage(r),
                }
            )
        return out

    @staticmethod
    def _to_summary(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": str(row["id"]),
            "folder": row["folder"],
            "folder_key": str(row["folder_key"] or ""),
            "kind": str(row["kind"]),
            "status": str(row["status"]),
            "title": str(row["title"]),
            "priority": row["priority"],
            "position": float(row["position"]),
        }

    def _get_in_conn(self, conn: sqlite3.Connection, item_id: str) -> dict[str, Any]:
        row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        if row is None:
            raise BacklogError(f"Backlog item not found: {item_id!r}")
        return self._hydrate_rows(conn, [row])[0]

    def create(
        self,
        *,
        title: str,
        body: str = "",
        kind: str = "task",
        status: str = "backlog",
        folder: str | Path | None = None,
        parent_id: str | None = None,
        priority: str | None = None,
        default_harness: str | None = None,
        default_model: str | None = None,
        default_effort: str | None = None,
        default_mode: str | None = None,
        default_blueprint_id: str | None = None,
        start_at: float | None = None,
        due_at: float | None = None,
        external_source: str | None = None,
        external_key: str | None = None,
        external_url: str | None = None,
        external_meta: dict[str, Any] | None = None,
        on_top: bool = False,
        now: float | None = None,
    ) -> dict[str, Any]:
        v_title = _validate_title(title)
        v_body = _validate_body(body)
        v_kind = _validate_enum(kind, VALID_KINDS, "kind")
        v_status = _validate_enum(status, VALID_STATUSES, "status")
        v_folder, v_folder_key = normalize_folder(folder)
        v_priority = _validate_priority(priority)
        v_harness = _validate_optional_str(default_harness, "default_harness")
        v_model = _validate_optional_str(default_model, "default_model")
        v_effort = _validate_optional_str(default_effort, "default_effort")
        v_mode = _validate_optional_str(default_mode, "default_mode")
        v_bp = _validate_optional_str(default_blueprint_id, "default_blueprint_id")
        v_start = _validate_timestamp(start_at, "start_at")
        v_due = _validate_timestamp(due_at, "due_at")
        v_ext_src = _validate_optional_str(external_source, "external_source")
        v_ext_key = _validate_optional_str(external_key, "external_key")
        v_ext_url = _validate_optional_str(external_url, "external_url")
        v_ext_meta = _validate_external_meta(external_meta)

        ts = float(now) if now is not None else time.time()
        completed_at = ts if v_status == "done" else None
        item_id = uuid.uuid4().hex[:12]

        conn = self._connect()
        try:
            v_parent = self._assert_parent_valid(conn, parent_id)
            pos = self._next_position(conn, v_folder_key, on_top=on_top)
            conn.execute(
                """
                INSERT INTO items (
                    id, folder, folder_key, kind, status, title, body, position,
                    priority, parent_id,
                    default_harness, default_model, default_effort, default_mode,
                    default_blueprint_id,
                    start_at, due_at,
                    external_source, external_key, external_url, external_meta_json,
                    created_at, updated_at, completed_at
                ) VALUES (
                    ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?,
                    ?, ?, ?, ?,
                    ?,
                    ?, ?,
                    ?, ?, ?, ?,
                    ?, ?, ?
                )
                """,
                (
                    item_id,
                    v_folder,
                    v_folder_key,
                    v_kind,
                    v_status,
                    v_title,
                    v_body,
                    pos,
                    v_priority,
                    v_parent,
                    v_harness,
                    v_model,
                    v_effort,
                    v_mode,
                    v_bp,
                    v_start,
                    v_due,
                    v_ext_src,
                    v_ext_key,
                    v_ext_url,
                    v_ext_meta,
                    ts,
                    ts,
                    completed_at,
                ),
            )
            conn.commit()
            return self._get_in_conn(conn, item_id)
        finally:
            conn.close()

    def folders(self) -> list[str]:
        """Every folder that an item stands in, the one that was used last first."""
        conn = self._connect()
        try:
            return [row[0] for row in conn.execute("SELECT folder FROM items WHERE folder_key != '' GROUP BY folder_key ORDER BY MAX(updated_at) DESC")]
        finally:
            conn.close()

    def outside(self, source: str) -> list[dict[str, Any]]:
        """Every task that came from this source, also those that were put away."""
        conn = self._connect()
        try:
            return self._hydrate_rows(conn, conn.execute("SELECT * FROM items WHERE external_source = ?", (source,)).fetchall())
        finally:
            conn.close()

    def add_outside(
        self,
        source: str,
        key: str,
        url: str,
        *,
        title: str,
        body: str,
        priority: str | None,
        folder: str | Path | None,
        meta: dict[str, Any],
        now: float | None = None,
    ) -> dict[str, Any]:
        """A task that came from a source, on top of its section. `meta` is what Bridge remembers of it there."""
        try:
            return self.create(
                title=title, body=body, priority=priority, folder=folder, external_source=source, external_key=key, external_url=url, external_meta=meta, on_top=True, now=now
            )
        except sqlite3.IntegrityError as exc:
            raise BacklogError(f"This task is in the Backlog already: {key!r}") from exc

    def set_outside(self, item_id: str, *, patch: dict[str, Any] | None = None, meta: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        """What the source says now. What Bridge remembers of it (`meta`) is no change of the item, so its time stays."""
        ts = float(now) if now is not None else time.time()
        conn = self._connect()
        try:
            cur = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
            if cur is None:
                raise BacklogError(f"Backlog item not found: {item_id!r}")
            updates = {"updated_at": ts, **self._columns(conn, cur, patch, ts, on_top=True)} if patch else {}
            updates["external_meta_json"] = _validate_external_meta(meta)
            conn.execute(f"UPDATE items SET {', '.join(f'{col} = ?' for col in updates)} WHERE id = ?", [*updates.values(), item_id])
            conn.commit()
            return self._get_in_conn(conn, item_id)
        finally:
            conn.close()

    def get(self, item_id: str) -> dict[str, Any]:
        if not isinstance(item_id, str) or not item_id.strip():
            raise BacklogError("Item id must be a non-empty string.")
        conn = self._connect()
        try:
            return self._get_in_conn(conn, item_id.strip())
        finally:
            conn.close()

    def get_detail(self, item_id: str) -> dict[str, Any]:
        if not isinstance(item_id, str) or not item_id.strip():
            raise BacklogError("Item id must be a non-empty string.")
        iid = item_id.strip()
        conn = self._connect()
        try:
            item = self._get_in_conn(conn, iid)
            child_rows = conn.execute(
                """
                SELECT id, folder, folder_key, kind, status, title, priority, position
                FROM items
                WHERE parent_id = ?
                ORDER BY position ASC, created_at ASC, id ASC
                """,
                (iid,),
            ).fetchall()
            children = [self._to_summary(r) for r in child_rows]

            parent = None
            if item["parent_id"]:
                p_row = conn.execute(
                    """
                    SELECT id, folder, folder_key, kind, status, title, priority, position
                    FROM items
                    WHERE id = ?
                    """,
                    (item["parent_id"],),
                ).fetchone()
                if p_row is not None:
                    parent = self._to_summary(p_row)

            return {"item": item, "children": children, "parent": parent}
        finally:
            conn.close()

    def _sight(self) -> list[Any]:
        """The values for `_IN_SIGHT`."""
        return [self.shown_source, self.shown_source, json.dumps(sorted(self.left_out))]

    def list_items(
        self,
        *,
        folder: str | Path | None = None,
        unassigned_only: bool = False,
        kind: str | None = None,
        status: str | None = None,
        include_archived: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = [_IN_SIGHT]
        params = self._sight()

        if unassigned_only:
            clauses.append("folder_key = ''")
        elif folder is not None:
            _, f_key = normalize_folder(folder)
            clauses.append("folder_key = ?")
            params.append(f_key)

        if kind is not None:
            v_kind = _validate_enum(kind, VALID_KINDS, "kind")
            clauses.append("kind = ?")
            params.append(v_kind)

        if status is not None:
            v_status = _validate_enum(status, VALID_STATUSES, "status")
            clauses.append("status = ?")
            params.append(v_status)
        elif not include_archived:
            clauses.append("status != 'archived'")

        sql = f"""
            SELECT * FROM items
            WHERE {' AND '.join(clauses)}
            ORDER BY folder_key ASC, position ASC, created_at ASC, id ASC
        """
        conn = self._connect()
        try:
            rows = conn.execute(sql, params).fetchall()
            return self._hydrate_rows(conn, rows)
        finally:
            conn.close()

    def counts(self) -> dict[str, int]:
        conn = self._connect()
        try:
            row = conn.execute(
                f"""
                SELECT
                    SUM(CASE WHEN kind = 'task' AND status IN ('backlog', 'ready', 'in_progress') THEN 1 ELSE 0 END) AS open_tasks,
                    SUM(CASE WHEN status != 'archived' THEN 1 ELSE 0 END) AS total
                FROM items
                WHERE {_IN_SIGHT}
                """,
                self._sight(),
            ).fetchone()
            return {
                "open_tasks": int(row["open_tasks"] or 0),
                "total": int(row["total"] or 0),
            }
        finally:
            conn.close()

    def update(
        self,
        item_id: str,
        patch: dict[str, Any],
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(item_id, str) or not item_id.strip():
            raise BacklogError("Item id must be a non-empty string.")
        if not isinstance(patch, dict):
            raise BacklogError("Update patch must be an object.")
        unknown = set(patch.keys()) - _PATCH_KEYS
        if unknown:
            raise BacklogError(f"Unknown backlog field(s): {sorted(unknown)}")

        iid = item_id.strip()
        ts = float(now) if now is not None else time.time()

        conn = self._connect()
        try:
            cur = conn.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
            if cur is None:
                raise BacklogError(f"Backlog item not found: {iid!r}")

            updates = {"updated_at": ts, **self._columns(conn, cur, patch, ts)}
            set_sql = ", ".join(f"{col} = ?" for col in updates)
            conn.execute(
                f"UPDATE items SET {set_sql} WHERE id = ?",
                [*updates.values(), iid],
            )
            conn.commit()
            return self._get_in_conn(conn, iid)
        finally:
            conn.close()

    def _columns(self, conn: sqlite3.Connection, cur: sqlite3.Row, patch: dict[str, Any], ts: float, *, on_top: bool = False) -> dict[str, Any]:
        """The columns of an item that a patch changes. `on_top`: where in another folder the item goes."""
        updates: dict[str, Any] = {}
        if "title" in patch:
            updates["title"] = _validate_title(patch["title"])
        if "body" in patch:
            updates["body"] = _validate_body(patch["body"])
        if "kind" in patch:
            updates["kind"] = _validate_enum(patch["kind"], VALID_KINDS, "kind")
            if cur["external_key"] and updates["kind"] != "task":
                raise BacklogError("A task from elsewhere stays a task.")
        if "status" in patch:
            new_status = _validate_enum(patch["status"], VALID_STATUSES, "status")
            updates["status"] = new_status
            if new_status == "done":
                updates["completed_at"] = (
                    cur["completed_at"] if cur["completed_at"] is not None else ts
                )
            elif new_status in ACTIVE_STATUSES:
                updates["completed_at"] = None
        if "folder" in patch:
            new_folder, new_key = normalize_folder(patch["folder"])
            updates["folder"] = new_folder
            updates["folder_key"] = new_key
            if new_key != str(cur["folder_key"] or ""):
                updates["position"] = self._next_position(conn, new_key, on_top=on_top)
        if "priority" in patch:
            updates["priority"] = _validate_priority(patch["priority"])
        if "parent_id" in patch:
            updates["parent_id"] = self._assert_parent_valid(
                conn, patch["parent_id"], self_id=cur["id"]
            )
        for key in _DEFAULT_KEYS:
            if key in patch:
                updates[key] = _validate_optional_str(patch[key], key)
        if "start_at" in patch:
            updates["start_at"] = _validate_timestamp(patch["start_at"], "start_at")
        if "due_at" in patch:
            updates["due_at"] = _validate_timestamp(patch["due_at"], "due_at")
        if "external_source" in patch:
            updates["external_source"] = _validate_optional_str(
                patch["external_source"], "external_source"
            )
        if "external_key" in patch:
            updates["external_key"] = _validate_optional_str(
                patch["external_key"], "external_key"
            )
        if "external_url" in patch:
            updates["external_url"] = _validate_optional_str(
                patch["external_url"], "external_url"
            )
        if "external_meta" in patch:
            updates["external_meta_json"] = _validate_external_meta(patch["external_meta"])
        return updates

    def delete(self, item_id: str) -> None:
        if not isinstance(item_id, str) or not item_id.strip():
            raise BacklogError("Item id must be a non-empty string.")
        iid = item_id.strip()
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM items WHERE id = ?", (iid,))
            if cur.rowcount == 0:
                raise BacklogError(f"Backlog item not found: {iid!r}")
            conn.commit()
        finally:
            conn.close()

    def reorder(
        self,
        item_id: str,
        *,
        folder: str | Path | None = _UNSET,
        status: str | None = None,
        before_id: str | None = None,
        after_id: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(item_id, str) or not item_id.strip():
            raise BacklogError("Item id must be a non-empty string.")
        iid = item_id.strip()
        b_id = _validate_optional_str(before_id, "before_id")
        a_id = _validate_optional_str(after_id, "after_id")
        if b_id == iid or a_id == iid:
            raise BacklogError("Cannot reorder an item relative to itself.")

        ts = float(now) if now is not None else time.time()

        conn = self._connect()
        try:
            cur = conn.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
            if cur is None:
                raise BacklogError(f"Backlog item not found: {iid!r}")

            if folder is _UNSET:
                target_folder = cur["folder"]
                target_key = str(cur["folder_key"] or "")
            else:
                target_folder, target_key = normalize_folder(folder)

            target_status = str(cur["status"])
            target_completed_at = cur["completed_at"]
            if status is not None:
                target_status = _validate_enum(status, VALID_STATUSES, "status")
                if target_status == "done":
                    if target_completed_at is None:
                        target_completed_at = ts
                elif target_status in ACTIVE_STATUSES:
                    target_completed_at = None

            peers = conn.execute(
                """
                SELECT id, position
                FROM items
                WHERE folder_key = ? AND id != ?
                ORDER BY position ASC, created_at ASC, id ASC
                """,
                (target_key, iid),
            ).fetchall()
            peer_ids = [str(r["id"]) for r in peers]
            peer_pos = [float(r["position"]) for r in peers]

            if b_id is not None and b_id not in peer_ids:
                raise BacklogError(f"Target before_id not found in destination folder: {b_id!r}")
            if a_id is not None and a_id not in peer_ids:
                raise BacklogError(f"Target after_id not found in destination folder: {a_id!r}")

            if b_id is not None and a_id is not None:
                b_idx = peer_ids.index(b_id)
                a_idx = peer_ids.index(a_id)
                if a_idx >= b_idx:
                    raise BacklogError("after_id must precede before_id in destination folder.")
                insert_idx = b_idx
            elif b_id is not None:
                insert_idx = peer_ids.index(b_id)
            elif a_id is not None:
                insert_idx = peer_ids.index(a_id) + 1
            else:
                insert_idx = len(peer_ids)

            left_pos = peer_pos[insert_idx - 1] if insert_idx > 0 else None
            right_pos = peer_pos[insert_idx] if insert_idx < len(peer_pos) else None

            needs_respace = False
            if left_pos is None and right_pos is None:
                new_pos = _POSITION_STEP
            elif left_pos is None:
                assert right_pos is not None
                new_pos = right_pos - _POSITION_STEP
            elif right_pos is None:
                new_pos = left_pos + _POSITION_STEP
            else:
                gap = right_pos - left_pos
                new_pos = (left_pos + right_pos) / 2.0
                if gap < _MIN_POSITION_GAP or new_pos <= left_pos or new_pos >= right_pos:
                    needs_respace = True

            if needs_respace:
                ordered_ids = list(peer_ids)
                ordered_ids.insert(insert_idx, iid)
                conn.execute(
                    """
                    UPDATE items
                    SET folder = ?, folder_key = ?, status = ?, completed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (target_folder, target_key, target_status, target_completed_at, ts, iid),
                )
                for idx, oid in enumerate(ordered_ids, start=1):
                    conn.execute(
                        "UPDATE items SET position = ? WHERE id = ?",
                        (float(idx) * _POSITION_STEP, oid),
                    )
            else:
                conn.execute(
                    """
                    UPDATE items
                    SET folder = ?, folder_key = ?, status = ?, completed_at = ?,
                        position = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        target_folder,
                        target_key,
                        target_status,
                        target_completed_at,
                        new_pos,
                        ts,
                        iid,
                    ),
                )
            conn.commit()
            return self._get_in_conn(conn, iid)
        finally:
            conn.close()

    def extract_tasks(
        self,
        parent_id: str,
        tasks: list[dict[str, Any]],
        *,
        now: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(parent_id, str) or not parent_id.strip():
            raise BacklogError("parent_id must be a non-empty string.")
        if not isinstance(tasks, list) or len(tasks) == 0:
            raise BacklogError("tasks must be a non-empty list.")

        pid = parent_id.strip()
        validated: list[tuple[str, str, str, str]] = []
        for entry in tasks:
            if not isinstance(entry, dict):
                raise BacklogError("Each extracted task must be an object.")
            t_title = _validate_title(entry.get("title"))
            t_body = _validate_body(entry.get("body", ""))
            t_kind = _validate_enum(entry.get("kind", "task"), VALID_KINDS, "kind")
            t_status = _validate_enum(entry.get("status", "backlog"), VALID_STATUSES, "status")
            validated.append((t_title, t_body, t_kind, t_status))

        ts = float(now) if now is not None else time.time()

        conn = self._connect()
        try:
            parent_row = conn.execute(
                "SELECT * FROM items WHERE id = ?", (pid,)
            ).fetchone()
            if parent_row is None:
                raise BacklogError(f"Parent item not found: {pid!r}")

            p_folder = parent_row["folder"]
            p_key = str(parent_row["folder_key"] or "")
            pos = self._next_position(conn, p_key)
            created_ids: list[str] = []

            for idx, (t_title, t_body, t_kind, t_status) in enumerate(validated):
                cid = uuid.uuid4().hex[:12]
                c_pos = pos + idx * _POSITION_STEP
                c_done = ts if t_status == "done" else None
                conn.execute(
                    """
                    INSERT INTO items (
                        id, folder, folder_key, kind, status, title, body, position,
                        priority, parent_id,
                        default_harness, default_model, default_effort, default_mode,
                        default_blueprint_id,
                        start_at, due_at,
                        external_source, external_key, external_url, external_meta_json,
                        created_at, updated_at, completed_at
                    ) VALUES (
                        ?, ?, ?, ?, ?, ?, ?, ?,
                        NULL, ?,
                        NULL, NULL, NULL, NULL,
                        NULL,
                        NULL, NULL,
                        NULL, NULL, NULL, NULL,
                        ?, ?, ?
                    )
                    """,
                    (cid, p_folder, p_key, t_kind, t_status, t_title, t_body, c_pos, pid, ts, ts, c_done),
                )
                created_ids.append(cid)

            conn.execute("UPDATE items SET updated_at = ? WHERE id = ?", (ts, pid))
            conn.commit()

            created_rows = [
                conn.execute("SELECT * FROM items WHERE id = ?", (cid,)).fetchone()
                for cid in created_ids
            ]
            created_items = self._hydrate_rows(conn, [r for r in created_rows if r is not None])
            parent_item = self._get_in_conn(conn, pid)
            return {"items": created_items, "parent": parent_item}
        finally:
            conn.close()

    def link_session(
        self,
        item_id: str,
        session_id: str,
        *,
        role: str = "work",
        mark_in_progress: bool = False,
        folder: str | Path | None = _UNSET,
        defaults: dict[str, Any] | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(item_id, str) or not item_id.strip():
            raise BacklogError("item_id must be a non-empty string.")
        if not isinstance(session_id, str) or not session_id.strip():
            raise BacklogError("session_id must be a non-empty string.")
        v_role = _validate_enum(role, VALID_SESSION_ROLES, "role")

        if defaults is not None:
            if not isinstance(defaults, dict):
                raise BacklogError("defaults must be an object or null.")
            bad_keys = set(defaults.keys()) - _DEFAULT_KEYS
            if bad_keys:
                raise BacklogError(f"Unknown default launch key(s): {sorted(bad_keys)}")

        iid = item_id.strip()
        sid = session_id.strip()
        ts = float(now) if now is not None else time.time()

        conn = self._connect()
        try:
            cur = conn.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
            if cur is None:
                raise BacklogError(f"Backlog item not found: {iid!r}")

            conn.execute(
                """
                INSERT INTO item_sessions (item_id, session_id, role, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(item_id, session_id) DO UPDATE SET role = excluded.role
                """,
                (iid, sid, v_role, ts),
            )

            updates: dict[str, Any] = {"updated_at": ts}
            if folder is not _UNSET:
                new_folder, new_key = normalize_folder(folder)
                updates["folder"] = new_folder
                updates["folder_key"] = new_key
                if new_key != str(cur["folder_key"] or ""):
                    updates["position"] = self._next_position(conn, new_key)

            if defaults:
                for key, val in defaults.items():
                    updates[key] = _validate_optional_str(val, key)

            if (
                mark_in_progress
                and str(cur["kind"]) == "task"
                and str(cur["status"]) in {"backlog", "ready"}
            ):
                updates["status"] = "in_progress"

            set_sql = ", ".join(f"{col} = ?" for col in updates)
            conn.execute(
                f"UPDATE items SET {set_sql} WHERE id = ?",
                [*updates.values(), iid],
            )
            conn.commit()
            return self._get_in_conn(conn, iid)
        finally:
            conn.close()

    def export_item_markdown(self, item_id: str) -> tuple[str, str]:
        detail = self.get_detail(item_id)
        item = detail["item"]
        children = detail["children"]

        kind_label = {
            "task": "Task",
            "brain_dump": "Brain Dump",
            "note": "Note",
        }.get(item["kind"], item["kind"])

        lines = [
            f"# {item['title']}",
            "",
            f"- **Type:** {kind_label}",
            f"- **Status:** {item['status']}",
            f"- **Project:** {item['folder'] or 'General (Unassigned)'}",
        ]
        if item["priority"]:
            lines.append(f"- **Priority:** {item['priority']}")
        if item["parent_title"]:
            lines.append(f"- **Extracted from:** {item['parent_title']}")
        lines.append(f"- **Updated:** {_fmt_ts(item['updated_at'])}")
        lines.append("")

        body = str(item["body"] or "").rstrip()
        if body:
            lines.append(body)
            lines.append("")

        if children:
            lines.append("## Extracted Tasks")
            lines.append("")
            for child in children:
                mark = "x" if child["status"] == "done" else " "
                lines.append(f"- [{mark}] {child['title']} ({child['status']})")
            lines.append("")

        filename = f"{safe_slug(item['title'], fallback=item['id'])}.md"
        return filename, "\n".join(lines).rstrip() + "\n"

    def export_folder_markdown(self, folder: str | Path | None) -> tuple[str, str]:
        disp, _ = normalize_folder(folder)
        if disp is None:
            items = [item for item in self.list_items(unassigned_only=True) if not item["external_key"]]
            proj_name = "General"
            subtitle = "Unassigned items"
        else:
            items = self.list_items(folder=disp, include_archived=False)
            proj_name = _folder_basename(disp)
            subtitle = disp

        lines = [f"# {proj_name} — Backlog", "", f"> {subtitle}", ""]
        sections = [
            ("Tasks", [i for i in items if i["kind"] == "task"]),
            ("Brain Dumps", [i for i in items if i["kind"] == "brain_dump"]),
            ("Notes", [i for i in items if i["kind"] == "note"]),
        ]
        any_section = False
        for sec_title, sec_items in sections:
            if not sec_items:
                continue
            any_section = True
            lines.append(f"## {sec_title}")
            lines.append("")
            for it in sec_items:
                if it["kind"] == "task":
                    mark = "x" if it["status"] == "done" else " "
                    lines.append(f"### [{mark}] {it['title']} ({it['status']})")
                else:
                    lines.append(f"### {it['title']}")
                body = str(it["body"] or "").rstrip()
                if body:
                    lines.append("")
                    lines.append(body)
                lines.append("")

        if not any_section:
            lines.append("_No active items._")
            lines.append("")

        filename = f"{safe_slug(proj_name, fallback='project')}-backlog.md"
        return filename, "\n".join(lines).rstrip() + "\n"

    def write_markdown_snapshot(self, item_id: str, exports_dir: Path) -> Path:
        item = self.get(item_id)
        _, markdown = self.export_item_markdown(item["id"])
        root = Path(exports_dir).resolve()
        root.mkdir(parents=True, exist_ok=True)
        slug = safe_slug(item["title"], fallback="item")
        dest = (root / f"{item['id']}-{slug}.md").resolve()
        if not dest.is_relative_to(root):
            raise BacklogError("Refused unsafe snapshot path.")
        tmp = dest.with_suffix(".md.tmp")
        tmp.write_text(markdown, encoding="utf-8")
        os.replace(tmp, dest)
        for older in root.glob(f"{item['id']}-*"):
            if older != dest:  # it had another title then
                with contextlib.suppress(OSError):  # open in another program; it goes with the next one, or with the item
                    older.unlink()
        return dest

    def drop_snapshots(self, item_id: str, exports_dir: Path) -> None:
        """Take away what `write_markdown_snapshot` has left of an item. `BacklogError` when a file cannot go."""
        for path in Path(exports_dir).glob(f"{self.get(item_id)['id']}-*"):
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                raise BacklogError(f"Its snapshot {path.name} cannot be deleted. Close it where it is open, and try again. ({exc.strerror or exc})") from exc

    # ---- what a triage puts down, and what it offers (ON-047) ----

    def put_on_lists(self, lists: dict[str, list[tuple[str, str]]], *, read: Mapping[str, str] = MappingProxyType({}), now: float | None = None) -> None:
        """Put items on lists, each with its words and in the order given; those that stand on such a list already come behind. All of it or nothing.

        An item is on one list. It is no change of the item, so its time stays. `read` has the `fingerprint` of each item as it was when
        whoever puts it down has read it. Without that it counts as read as it is now.
        """
        ts = float(now) if now is not None else time.time()
        unknown = set(lists) - set(LISTS)
        if unknown:
            raise BacklogError(f"Unknown list(s): {sorted(unknown)}; there are {list(LISTS)}.")
        named = [item_id for entries in lists.values() for item_id, _words in entries]
        if len(set(named)) < len(named):
            raise BacklogError("A task can stand on one list only, and once.")

        def _put(item_id: str, **put: Any) -> None:
            conn.execute("UPDATE items SET triage_json = ? WHERE id = ?", (json.dumps(put, ensure_ascii=False), item_id))

        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            texts = {row["id"]: fingerprint(row["title"], row["body"] or "") for row in conn.execute("SELECT id, title, body FROM items")}
            missing = next((item_id for item_id in named if item_id not in texts), None)
            if missing is not None:
                raise BacklogError(f"Backlog item not found: {missing!r}")
            stood = [(row["id"], _parse_external_meta(row["triage_json"]) or {}) for row in conn.execute("SELECT id, triage_json FROM items WHERE triage_json IS NOT NULL")]
            for name, entries in lists.items():
                for order, (item_id, words) in enumerate(entries, start=1):
                    _put(item_id, list=name, order=order, words=words, at=ts, seen=read.get(item_id, texts[item_id]))
                behind = sorted(((item_id, put) for item_id, put in stood if put.get("list") == name and item_id not in named), key=lambda entry: entry[1]["order"])
                for order, (item_id, put) in enumerate(behind, start=len(entries) + 1):
                    _put(item_id, **{**put, "order": order})
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _hydrate_offers(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
        items: dict[str, list[str]] = {}
        for offer_id, item_id in conn.execute("SELECT offer_id, item_id FROM offer_items ORDER BY offer_id, place"):
            items.setdefault(offer_id, []).append(item_id)
        return [
            {
                "id": row["id"],
                "chat_id": row["chat_id"],
                "items": items.get(row["id"], []),
                **json.loads(row["offered_json"]),
                "state": row["state"],
                "session_id": row["session_id"],
                "launched": _parse_external_meta(row["launched_json"]),
                **{name: row[name] for name in ("prompt_is", "report_is", "created_at", "copied_at", "started_at", "finished_at", "checked_at")},
            }
            for row in rows
        ]

    def add_offer(
        self,
        *,
        chat_id: str,
        item_ids: list[str],
        folder_name: str,
        folder: str | None,
        prompt: str,
        harness: str,
        harness_label: str,
        model: str,
        model_label: str,
        effort: str | None,
        after: str,
        why: str,
        checked: str,
        now: float | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """A chat that a triage offers for these tasks, and the open offers whose place it takes: a task has one open offer at most."""
        ts = float(now) if now is not None else time.time()
        if not item_ids:
            raise BacklogError("An offer needs at least one task.")
        offered = {
            "folder_name": folder_name, "folder": folder, "prompt": prompt, "harness": harness, "harness_label": harness_label,
            "model": model, "model_label": model_label, "effort": effort, "after": after, "why": why, "checked": checked,
        }  # fmt: skip
        offer_id, marks = uuid.uuid4().hex[:8], ",".join("?" for _ in item_ids)
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            there = {row["id"] for row in conn.execute(f"SELECT id FROM items WHERE id IN ({marks})", item_ids)}
            missing = next((item_id for item_id in item_ids if item_id not in there), None)
            if missing is not None:
                raise BacklogError(f"Backlog item not found: {missing!r}")
            replaced = [
                row["id"]
                for row in conn.execute(f"SELECT id FROM offers WHERE state = 'open' AND id IN (SELECT offer_id FROM offer_items WHERE item_id IN ({marks})) ORDER BY created_at", item_ids)
            ]
            conn.executemany("UPDATE offers SET state = 'replaced' WHERE id = ?", [(old,) for old in replaced])
            conn.execute("INSERT INTO offers (id, chat_id, offered_json, created_at) VALUES (?, ?, ?, ?)", (offer_id, chat_id, json.dumps(offered, ensure_ascii=False), ts))
            conn.executemany("INSERT INTO offer_items (offer_id, item_id, place) VALUES (?, ?, ?)", [(offer_id, item_id, place) for place, item_id in enumerate(item_ids)])
            conn.commit()
            return self._offer_in(conn, offer_id), [self._offer_in(conn, old) for old in replaced]
        finally:
            conn.close()

    def _offer_in(self, conn: sqlite3.Connection, offer_id: str) -> dict[str, Any]:
        rows = conn.execute("SELECT * FROM offers WHERE id = ?", (offer_id,)).fetchall()
        if not rows:
            raise BacklogError(f"There is no offer {offer_id!r}.")
        return self._hydrate_offers(conn, rows)[0]

    def offer(self, offer_id: str) -> dict[str, Any]:
        conn = self._connect()
        try:
            return self._offer_in(conn, offer_id)
        finally:
            conn.close()

    def offers(self, *, states: Collection[str] = (), limit: int | None = None) -> list[dict[str, Any]]:
        """The offers, the newest first. `states`: only those that stand so."""
        where = f"WHERE state IN ({','.join('?' for _ in states)})" if states else ""
        conn = self._connect()
        try:
            rows = conn.execute(f"SELECT * FROM offers {where} ORDER BY created_at DESC, rowid DESC LIMIT ?", [*states, -1 if limit is None else limit]).fetchall()
            return self._hydrate_offers(conn, rows)
        finally:
            conn.close()

    def change_offer(self, offer_id: str, values: dict[str, Any], *, only_if: dict[str, Collection[Any]], now: float | None = None) -> dict[str, Any] | None:
        """Change an offer in one step, and only if each field in `only_if` has one of these values. None when not: somebody else was quicker."""
        unknown = {*values, *only_if} - set(_OFFER_VALUES)
        if unknown or not values:
            raise BacklogError(f"An offer has nothing to change in {sorted(unknown)}.")
        for name, words in _OFFER_VALUES.items():
            if words is not None and name in values and values[name] not in words:
                raise BacklogError(f"Invalid {name} {values[name]!r}; expected one of {sorted(words)}.")
        stamp = _STAMPED.get(values.get("state", ""))
        if stamp is not None:
            values = {stamp: float(now) if now is not None else time.time(), **values}
        columns = {("launched_json" if name == "launched" else name): (json.dumps(value, ensure_ascii=False) if name == "launched" and value is not None else value) for name, value in values.items()}
        conditions = [f"({' OR '.join(f'{name} IS ?' for _ in allowed) or '0'})" for name, allowed in only_if.items()]
        conn = self._connect()
        try:
            changed = conn.execute(
                f"UPDATE offers SET {', '.join(f'{column} = ?' for column in columns)} WHERE {' AND '.join(['id = ?', *conditions])}",
                [*columns.values(), offer_id, *(value for allowed in only_if.values() for value in allowed)],
            ).rowcount
            offer = self._offer_in(conn, offer_id) if changed else None
            conn.commit()
            return offer
        finally:
            conn.close()
