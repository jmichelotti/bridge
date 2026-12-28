from __future__ import annotations

import math
import os
import sqlite3
import threading
from pathlib import Path

import pytest

from bridge.backlog import (
    SCHEMA_VERSION,
    BacklogError,
    BacklogStore,
    normalize_folder,
)


def test_schema_wal_foreign_keys_and_idempotent_reopen(tmp_path: Path):
    db_path = tmp_path / "data" / "backlog.sqlite"
    store = BacklogStore(db_path)
    assert db_path.is_file()

    conn = sqlite3.connect(db_path)
    try:
        user_version = conn.execute("PRAGMA user_version").fetchone()[0]
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        indexes = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='index'"
            ).fetchall()
        }
    finally:
        conn.close()

    assert user_version == SCHEMA_VERSION == 3
    assert journal_mode == "wal"
    assert {"items", "item_sessions"}.issubset(tables)
    assert {
        "idx_items_folder_pos",
        "idx_items_parent",
        "idx_items_external",
        "idx_items_outside",
        "idx_item_sessions_session",
    }.issubset(indexes)

    # Reopening existing database preserves rows cleanly
    created = store.create(title="Persisted task", folder=r"E:\dev\bridge")
    reopened = BacklogStore(db_path)
    fetched = reopened.get(created["id"])
    assert fetched["title"] == "Persisted task"
    assert fetched["folder"] == r"E:\dev\bridge"


@pytest.mark.skipif(os.name == "nt", reason="Linux: upper and lower case are different folders")
def test_normalize_folder_on_linux():
    assert normalize_folder(None) == (None, "") == normalize_folder("  ")
    assert normalize_folder("/home/op/App/") == ("/home/op/App", "/home/op/App")
    assert normalize_folder("/home/op/app//x/../") == ("/home/op/app//x/..", "/home/op/app")
    assert normalize_folder("/") == ("/", "/")
    assert normalize_folder("/a/") == ("/a", "/a") and normalize_folder("/ab") == ("/ab", "/ab")


@pytest.mark.skipif(os.name != "nt", reason="Windows: drives, and names without case")
def test_normalize_folder_windows_semantics():
    assert normalize_folder(None) == (None, "")
    assert normalize_folder("   ") == (None, "")

    disp_a, key_a = normalize_folder(r"E:\dev\Bridge\\")
    disp_b, key_b = normalize_folder("e:/dev/bridge/")
    assert disp_a == r"E:\dev\Bridge"
    assert key_a == key_b

    disp_root, key_root = normalize_folder("E:\\")
    assert disp_root == "E:\\"
    assert key_root == "e:\\"


def test_crud_folder_grouping_filtering_and_counts(tmp_path: Path):
    demo, the_same = (r"E:\dev\demoapp", "e:/dev/demoapp/") if os.name == "nt" else ("/home/op/demoapp", "/home/op//demoapp/")
    store = BacklogStore(tmp_path / "backlog.sqlite")
    store.shown_source = "jira"

    t1 = store.create(
        title="Fix seek bar",
        body="Investigate timeline scrubber drift.",
        kind="task",
        folder=demo,
        priority="high",
        default_harness="claude",
        default_model="claude-opus-5-5",
        default_effort="high",
        default_mode="auto",
        start_at=1765800000.0,
        due_at=1765886400.0,
        external_source="jira",
        external_key="CV-42",
        external_url="https://jira.example.com/browse/CV-42",
        external_meta={"sprint": "S12"},
        now=100.0,
    )
    d1 = store.create(
        title="DemoApp v2 brain dump",
        body="Huge multi-day notes...",
        kind="brain_dump",
        folder=the_same,
        now=110.0,
    )
    n1 = store.create(
        title="Release checklist",
        body="- tag\n- publish",
        kind="note",
        folder=None,
        now=120.0,
    )
    t_archived = store.create(
        title="Old archived task",
        kind="task",
        status="archived",
        folder=demo,
        now=130.0,
    )

    assert t1["position"] == 1000.0
    assert d1["position"] == 2000.0
    assert t1["folder_key"] == d1["folder_key"]
    assert t1["external_meta"] == {"sprint": "S12"}
    assert t1["start_at"] == 1765800000.0
    assert t1["due_at"] == 1765886400.0
    assert n1["folder"] is None
    assert n1["folder_key"] == ""

    # Default list excludes archived
    active = store.list_items()
    assert [i["id"] for i in active] == [n1["id"], t1["id"], d1["id"]]

    # Include archived
    all_items = store.list_items(include_archived=True)
    assert t_archived["id"] in {i["id"] for i in all_items}

    # Filter by folder (case/slash insensitive)
    demoapp_items = store.list_items(folder="E:/DEV/DEMOAPP" if os.name == "nt" else the_same)
    assert [i["id"] for i in demoapp_items] == [t1["id"], d1["id"]]

    # Filter unassigned only
    general = store.list_items(unassigned_only=True)
    assert [i["id"] for i in general] == [n1["id"]]

    # Filter by kind and explicit status='archived'
    dumps = store.list_items(kind="brain_dump")
    assert [i["id"] for i in dumps] == [d1["id"]]
    archived_only = store.list_items(status="archived")
    assert [i["id"] for i in archived_only] == [t_archived["id"]]

    # Counts: open_tasks counts only active tasks, total excludes archived
    assert store.counts() == {"open_tasks": 1, "total": 3}

    # Update + completed_at transitions
    done_t1 = store.update(t1["id"], {"status": "done", "title": "Fix seek bar v2"}, now=200.0)
    assert done_t1["title"] == "Fix seek bar v2"
    assert done_t1["completed_at"] == 200.0
    assert done_t1["updated_at"] == 200.0
    assert store.counts() == {"open_tasks": 0, "total": 3}

    # Archiving a done task preserves completed_at
    arch_t1 = store.update(t1["id"], {"status": "archived"}, now=210.0)
    assert arch_t1["completed_at"] == 200.0

    # Reopening clears completed_at
    reopened_t1 = store.update(t1["id"], {"status": "ready"}, now=220.0)
    assert reopened_t1["completed_at"] is None
    assert store.counts() == {"open_tasks": 1, "total": 3}

    # Moving to a new folder appends to target folder positions
    moved = store.update(n1["id"], {"folder": demo}, now=230.0)
    assert moved["folder_key"] == t1["folder_key"]
    assert moved["position"] > d1["position"]

    # Delete removes row
    store.delete(t_archived["id"])
    with pytest.raises(BacklogError):
        store.get(t_archived["id"])


def test_validation_rejects_bad_inputs_and_parent_cycles(tmp_path: Path):
    store = BacklogStore(tmp_path / "backlog.sqlite")

    with pytest.raises(BacklogError):
        store.create(title="   ")
    with pytest.raises(BacklogError):
        store.create(title="Bad kind", kind="epic")
    with pytest.raises(BacklogError):
        store.create(title="Bad status", status="blocked")
    with pytest.raises(BacklogError):
        store.create(title="Bad priority", priority="p0")
    with pytest.raises(BacklogError):
        store.create(title="Missing parent", parent_id="does-not-exist")
    with pytest.raises(BacklogError):
        store.create(title="NaN due", due_at=math.nan)
    with pytest.raises(BacklogError):
        store.create(title="Inf start", start_at=math.inf)

    a = store.create(title="A", kind="brain_dump")
    b = store.create(title="B", kind="task", parent_id=a["id"])
    c = store.create(title="C", kind="task", parent_id=b["id"])

    # Self-parent refused
    with pytest.raises(BacklogError):
        store.update(a["id"], {"parent_id": a["id"]})
    # Cycle A -> C -> B -> A refused
    with pytest.raises(BacklogError):
        store.update(a["id"], {"parent_id": c["id"]})
    # Unknown patch key refused
    with pytest.raises(BacklogError):
        store.update(a["id"], {"nonexistent_field": 123})
    # Invalid role refused
    with pytest.raises(BacklogError):
        store.link_session(a["id"], "sess-1", role="invalid")
    # Deleting missing item refused
    with pytest.raises(BacklogError):
        store.delete("missing")


def test_extract_tasks_parent_deletion_and_cascade(tmp_path: Path):
    store = BacklogStore(tmp_path / "backlog.sqlite")
    dump = store.create(
        title="Big Backlog Brain Dump",
        body="- First thing\n- Second thing",
        kind="brain_dump",
        folder=r"E:\dev\bridge",
        now=10.0,
    )

    extracted = store.extract_tasks(
        dump["id"],
        [
            {"title": "First thing", "body": "Details for first"},
            {"title": "Second thing"},
        ],
        now=20.0,
    )
    children = extracted["items"]
    assert len(children) == 2
    assert all(c["parent_id"] == dump["id"] for c in children)
    assert all(c["folder"] == r"E:\dev\bridge" for c in children)
    assert all(c["kind"] == "task" for c in children)
    assert children[0]["parent_title"] == "Big Backlog Brain Dump"
    assert extracted["parent"]["children_count"] == 2
    assert extracted["parent"]["children_done_count"] == 0

    # Complete one child -> parent done count updates
    store.update(children[0]["id"], {"status": "done"}, now=30.0)
    detail = store.get_detail(dump["id"])
    assert detail["item"]["children_count"] == 2
    assert detail["item"]["children_done_count"] == 1
    assert len(detail["children"]) == 2
    assert detail["parent"] is None

    child_detail = store.get_detail(children[1]["id"])
    assert child_detail["parent"] is not None
    assert child_detail["parent"]["id"] == dump["id"]

    # Link a session to parent, then delete parent -> child survives with parent_id=None, parent's session link cascades
    store.link_session(dump["id"], "sess-promptify", role="promptify", now=40.0)
    store.delete(dump["id"])

    surviving = store.get(children[1]["id"])
    assert surviving["parent_id"] is None
    assert surviving["parent_title"] is None

    conn = sqlite3.connect(tmp_path / "backlog.sqlite")
    try:
        remaining_links = conn.execute(
            "SELECT COUNT(*) FROM item_sessions WHERE item_id = ?", (dump["id"],)
        ).fetchone()[0]
    finally:
        conn.close()
    assert remaining_links == 0


def test_reorder_within_folder_cross_folder_status_and_respace(tmp_path: Path):
    store = BacklogStore(tmp_path / "backlog.sqlite")
    a = store.create(title="A", folder=r"E:\dev\bridge", now=1.0)
    b = store.create(title="B", folder=r"E:\dev\bridge", now=2.0)
    c = store.create(title="C", folder=r"E:\dev\bridge", now=3.0)

    # Move C before A -> [C, A, B]
    store.reorder(c["id"], before_id=a["id"], now=4.0)
    ordered = [i["id"] for i in store.list_items(folder=r"E:\dev\bridge")]
    assert ordered == [c["id"], a["id"], b["id"]]

    # Move B between C and A -> [C, B, A]
    store.reorder(b["id"], after_id=c["id"], before_id=a["id"], now=5.0)
    ordered = [i["id"] for i in store.list_items(folder=r"E:\dev\bridge")]
    assert ordered == [c["id"], b["id"], a["id"]]

    # Force 60 alternating midpoint insertions between two items so float gap collapses & triggers automatic re-spacing
    for i in range(60):
        target = a if i % 2 == 0 else b
        other = b if i % 2 == 0 else a
        store.reorder(target["id"], after_id=c["id"], before_id=other["id"], now=10.0 + i)
    items_after = store.list_items(folder=r"E:\dev\bridge")
    positions = [x["position"] for x in items_after]
    assert len(set(positions)) == 3
    assert positions == sorted(positions)

    # Cross-folder & cross-status move (Kanban seam)
    moved = store.reorder(
        a["id"], folder=r"E:\dev\demoapp", status="in_progress", now=200.0
    )
    assert moved["folder"] == r"E:\dev\demoapp"
    assert moved["status"] == "in_progress"
    assert [i["id"] for i in store.list_items(folder=r"E:\dev\demoapp")] == [a["id"]]


def test_link_session_promotions_defaults_and_idempotency(tmp_path: Path):
    store = BacklogStore(tmp_path / "backlog.sqlite")
    task = store.create(title="Implement feature", kind="task", status="backlog", now=1.0)
    dump = store.create(title="Raw dump", kind="brain_dump", status="backlog", now=2.0)
    done_task = store.create(title="Already done", kind="task", status="done", now=3.0)

    # Task promoted backlog -> in_progress, folder assigned, launch defaults saved
    linked = store.link_session(
        task["id"],
        "s-work-1",
        role="work",
        mark_in_progress=True,
        folder=r"E:\dev\bridge",
        defaults={
            "default_harness": "claude",
            "default_model": "claude-opus-5-5",
            "default_effort": "high",
            "default_mode": "auto",
            "default_blueprint_id": None,
        },
        now=10.0,
    )
    assert linked["status"] == "in_progress"
    assert linked["folder"] == r"E:\dev\bridge"
    assert linked["default_harness"] == "claude"
    assert linked["default_model"] == "claude-opus-5-5"
    assert len(linked["sessions"]) == 1
    assert linked["sessions"][0]["session_id"] == "s-work-1"
    assert linked["sessions"][0]["role"] == "work"

    # Re-linking same session updates role without duplicating
    relinked = store.link_session(task["id"], "s-work-1", role="review", now=11.0)
    assert len(relinked["sessions"]) == 1
    assert relinked["sessions"][0]["role"] == "review"

    # Brain dump & done task stay in their own status even if mark_in_progress=True
    linked_dump = store.link_session(
        dump["id"], "s-prompt-1", role="promptify", mark_in_progress=True, now=12.0
    )
    assert linked_dump["status"] == "backlog"
    linked_done = store.link_session(
        done_task["id"], "s-work-2", role="work", mark_in_progress=True, now=13.0
    )
    assert linked_done["status"] == "done"


def test_markdown_export_and_safe_snapshot(tmp_path: Path):
    store = BacklogStore(tmp_path / "backlog.sqlite")
    dump = store.create(
        title="../../Weird: Name / Brain Dump!",
        body="Line 1\n\n- bullet A\n- bullet B",
        kind="brain_dump",
        folder=r"E:\dev\demoapp",
        now=100.0,
    )
    store.extract_tasks(dump["id"], [{"title": "Follow-up task"}], now=110.0)
    store.create(title="Quick note", body="Remember X", kind="note", folder=r"E:\dev\demoapp", now=120.0)

    fname, md = store.export_item_markdown(dump["id"])
    assert fname.endswith(".md")
    assert ".." not in fname and "/" not in fname and "\\" not in fname
    assert "Weird: Name / Brain Dump!" in md
    assert "Line 1" in md
    assert "Follow-up task" in md

    proj_fname, proj_md = store.export_folder_markdown(r"E:\dev\demoapp")
    assert proj_fname == "demoapp-backlog.md"
    assert "Follow-up task" in proj_md
    assert "Quick note" in proj_md

    gen_fname, _ = store.export_folder_markdown(None)
    assert gen_fname == "general-backlog.md"

    exports_dir = tmp_path / "backlog_exports"
    snap = store.write_markdown_snapshot(dump["id"], exports_dir)
    assert snap.is_file()
    assert snap.resolve().is_relative_to(exports_dir.resolve())
    assert snap.read_text(encoding="utf-8") == md


def test_a_snapshot_goes_with_its_item(tmp_path):
    store, exports = BacklogStore(tmp_path / "backlog.sqlite"), tmp_path / "backlog_exports"
    note, other = store.create(title="Bank", body="a secret", kind="note"), store.create(title="Bank", kind="note")
    store.drop_snapshots(note["id"], exports)  # there are none yet, not even the folder
    old = store.write_markdown_snapshot(note["id"], exports)
    kept = store.write_markdown_snapshot(other["id"], exports)
    store.update(note["id"], {"title": "Bank account"})
    new = store.write_markdown_snapshot(note["id"], exports)
    assert new != old and sorted(exports.iterdir()) == sorted([new, kept])  # one each, under its title of now
    store.drop_snapshots(note["id"], exports)
    assert list(exports.iterdir()) == [kept]


# ---- tasks from elsewhere (ON-047) ----

# Word for word what Bridge made until 2026-12-26.
_VERSION_1 = """
CREATE TABLE items (
    id TEXT PRIMARY KEY, folder TEXT, folder_key TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL, status TEXT NOT NULL, title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '', position REAL NOT NULL, priority TEXT, parent_id TEXT REFERENCES items(id) ON DELETE SET NULL,
    default_harness TEXT, default_model TEXT, default_effort TEXT, default_mode TEXT, default_blueprint_id TEXT, start_at REAL, due_at REAL,
    external_source TEXT, external_key TEXT, external_url TEXT, external_meta_json TEXT,
    created_at REAL NOT NULL, updated_at REAL NOT NULL, completed_at REAL
);
CREATE TABLE item_sessions (
    item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE, session_id TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'work',
    created_at REAL NOT NULL, PRIMARY KEY (item_id, session_id)
);
CREATE INDEX idx_items_folder_pos ON items (folder_key, position, created_at);
CREATE INDEX idx_items_parent ON items (parent_id);
CREATE INDEX idx_items_external ON items (external_source, external_key);
CREATE INDEX idx_item_sessions_session ON item_sessions (session_id);
INSERT INTO items (id, kind, status, title, body, position, created_at, updated_at) VALUES ('dump1', 'brain_dump', 'backlog', 'Ideas', 'Many of them', 1000, 1, 2);
INSERT INTO items (id, kind, status, title, position, priority, parent_id, default_model, created_at, updated_at, completed_at)
    VALUES ('task1', 'task', 'done', 'The first', 2000, 'high', 'dump1', 'claude-opus-5-6', 3, 4, 5);
INSERT INTO item_sessions VALUES ('task1', 'chat1', 'work', 6);
PRAGMA user_version = 1;
"""
_VERSION_2 = _VERSION_1.replace(
    "PRAGMA user_version = 1;",
    "CREATE UNIQUE INDEX idx_items_outside ON items (external_source, external_key) WHERE external_key IS NOT NULL;\nPRAGMA user_version = 2;",
)


@pytest.fixture
def store(tmp_path: Path) -> BacklogStore:
    return BacklogStore(tmp_path / "backlog.sqlite")


def _from_elsewhere(store: BacklogStore, key: str, title: str = "From there", *, source: str = "s 1", folder: str | None = None) -> dict:
    return store.add_outside(source, key, f"https://tasks.example/tasks/{key}", title=title, body="", priority=None, folder=folder, meta={"there": key})


def _rows(path: Path) -> tuple[int, list[tuple]]:
    with sqlite3.connect(path) as conn:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        rows = conn.execute("SELECT id, title, body, position, parent_id, completed_at FROM items ORDER BY id").fetchall()
    conn.close()
    return version, rows


@pytest.mark.parametrize(("before", "made"), [(1, _VERSION_1), (2, _VERSION_2)])
def test_an_old_file_goes_to_version_3(tmp_path: Path, before: int, made: str) -> None:
    path, copy = tmp_path / "backlog.sqlite", tmp_path / f"backlog.v{before}.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(made)
    conn.close()
    store = BacklogStore(path)
    task = store.get("task1")
    assert (task["title"], task["priority"], task["parent_title"], task["default_model"], task["completed_at"]) == ("The first", "high", "Ideas", "claude-opus-5-6", 5.0)
    assert [s["session_id"] for s in task["sessions"]] == ["chat1"] and [i["id"] for i in store.list_items()] == ["dump1", "task1"]
    assert task["triage"] is None and store.offers() == []
    rows = [("dump1", "Ideas", "Many of them", 1000.0, None, None), ("task1", "The first", "", 2000.0, "dump1", 5.0)]
    assert _rows(path) == (3, rows) and _rows(copy) == (before, rows)
    copy.unlink()
    BacklogStore(path)
    assert not copy.exists() and sorted(p.name for p in tmp_path.iterdir() if ".v" in p.name) == []


def test_a_new_file_needs_no_copy(tmp_path: Path) -> None:
    BacklogStore(tmp_path / "backlog.sqlite")
    assert not (tmp_path / "backlog.v1.sqlite").exists()


def test_a_copy_that_is_there_is_the_older_one(tmp_path: Path) -> None:
    """Bridge ended between the copy and the change. The first copy counts."""
    (tmp_path / "backlog.v1.sqlite").write_bytes(b"the first copy")
    with sqlite3.connect(tmp_path / "backlog.sqlite") as conn:
        conn.executescript(_VERSION_1)
    conn.close()
    BacklogStore(tmp_path / "backlog.sqlite")
    assert (tmp_path / "backlog.v1.sqlite").read_bytes() == b"the first copy" and _rows(tmp_path / "backlog.sqlite")[0] == SCHEMA_VERSION


def test_an_old_file_in_which_a_key_stands_twice(tmp_path: Path) -> None:
    """Nothing in Bridge ever wrote one, but the file must open all the same."""
    twice = "INSERT INTO items (id, kind, status, title, position, external_source, external_key, created_at, updated_at) VALUES ('%s', 'task', 'backlog', 'x', 1, 'jira', 'A-1', 1, 1);"
    with sqlite3.connect(tmp_path / "backlog.sqlite") as conn:
        conn.executescript(_VERSION_1 + twice % "one" + twice % "two")
    conn.close()
    store = BacklogStore(tmp_path / "backlog.sqlite")
    assert [store.get(i)["external_key"] for i in ("one", "two")] == ["A-1", None]


def test_a_task_is_in_the_backlog_once(store: BacklogStore) -> None:
    item = _from_elsewhere(store, "7")
    assert (item["kind"], item["status"], item["external_source"], item["external_key"], item["external_meta"]) == ("task", "backlog", "s 1", "7", {"there": "7"})
    assert item["external_url"] == "https://tasks.example/tasks/7"
    with pytest.raises(BacklogError):
        _from_elsewhere(store, "7")
    other = _from_elsewhere(store, "7", source="s 2")
    assert [i["id"] for i in store.outside("s 1")] == [item["id"]] and [i["id"] for i in store.outside("s 2")] == [other["id"]]
    store.create(title="Made here")
    store.create(title="Made here too")
    store.update(item["id"], {"status": "archived"})
    assert [i["id"] for i in store.outside("s 1")] == [item["id"]]  # what was put away is known as well


def test_on_top_of_its_section(store: BacklogStore) -> None:
    folder = "/dev/demoapp"
    first = store.create(title="Was there", folder=folder)
    for key in ("1", "2", "3"):
        _from_elsewhere(store, key, f"Task {key}", folder=folder)
    store.shown_source = "s 1"
    assert [i["title"] for i in store.list_items(folder=folder)] == ["Task 3", "Task 2", "Task 1", "Was there"]
    moved = store.set_outside(first["id"], patch={"folder": None}, meta={})
    back = store.set_outside(moved["id"], patch={"folder": folder}, meta={})
    assert [i["id"] for i in store.list_items(folder=folder)][0] == back["id"]


def test_a_note_in_the_margin_is_no_change(store: BacklogStore) -> None:
    item = store.add_outside("s 1", "7", "u", title="x", body="", priority=None, folder=None, meta={}, now=100.0)
    noted = store.set_outside(item["id"], meta={"agreed": {"folder": ["", ""]}}, now=200.0)
    assert (noted["updated_at"], noted["completed_at"], noted["external_meta"]) == (100.0, None, {"agreed": {"folder": ["", ""]}})
    done = store.set_outside(item["id"], patch={"status": "done", "title": "y", "priority": "low"}, meta={}, now=300.0)
    assert (done["updated_at"], done["completed_at"], done["title"], done["priority"], done["external_meta"]) == (300.0, 300.0, "y", "low", {})
    assert done["position"] == item["position"]
    with pytest.raises(BacklogError):
        store.set_outside("nobody", meta={})


def test_a_source_that_is_off_is_out_of_sight(store: BacklogStore) -> None:
    here, there = store.create(title="Made here"), _from_elsewhere(store, "7")
    assert [i["title"] for i in store.list_items()] == ["Made here"] and store.counts() == {"open_tasks": 1, "total": 1}
    store.shown_source = "s 1"
    assert {i["title"] for i in store.list_items()} == {"Made here", "From there"} and store.counts() == {"open_tasks": 2, "total": 2}
    store.shown_source = "s 2"
    assert [i["id"] for i in store.list_items()] == [here["id"]]
    store.shown_source = None
    store.link_session(there["id"], "chat")
    assert len(store.list_items()) == 2 and store.counts()["open_tasks"] == 2  # a chat worked on it here


def test_a_project_that_is_left_out_is_out_of_sight(store: BacklogStore) -> None:
    """Also when a chat has worked on one of its tasks here (ON-048)."""
    store.create(title="Made here", folder="/home/op/demoapp")
    for source, key, place in (("s 1", "7", "3"), ("s 1", "8", "4"), ("s 2", "8", "4")):
        item = store.add_outside(source, key, "u", title=f"{key} of {source}", body="", priority=None, folder="/home/op/demoapp", meta={"there": {"place": place}})
        store.link_session(item["id"], "chat")
    store.shown_source, store.left_out = "s 1", frozenset({"4", "5"})
    assert {i["title"] for i in store.list_items()} == {"Made here", "7 of s 1", "8 of s 2"}  # the 4 of another source is another project
    assert store.counts() == {"open_tasks": 3, "total": 3}
    assert "8 of s 1" not in store.export_folder_markdown("/home/op/demoapp")[1]
    assert {i["title"] for i in store.list_items(status="backlog", include_archived=True)} == {"Made here", "7 of s 1", "8 of s 2"}
    assert len(store.outside("s 1")) == 2  # it is kept
    store.shown_source = None
    assert len(store.list_items()) == 4 and store.counts()["total"] == 4
    store.shown_source, store.left_out = "s 1", frozenset()
    assert len(store.list_items()) == 4


def test_what_is_written_out_as_general(store: BacklogStore) -> None:
    """A task that no folder was chosen for yet stands in a section of its own, so it is not among the unassigned."""
    store.create(title="Made here")
    _from_elsewhere(store, "7")
    store.shown_source = "s 1"
    _, text = store.export_folder_markdown(None)
    assert "Made here" in text and "From there" not in text


def test_a_task_from_elsewhere_stays_a_task(store: BacklogStore) -> None:
    item = _from_elsewhere(store, "7")
    with pytest.raises(BacklogError, match="stays a task"):
        store.update(item["id"], {"kind": "note"})
    assert store.update(item["id"], {"kind": "task", "status": "ready"})["status"] == "ready"


# ---- the lists and the offers of a triage (ON-047) ----


def _tasks(store: BacklogStore, *names: str) -> list[str]:
    return [store.create(title=name, now=1.0)["id"] for name in names]


def _lists(store: BacklogStore) -> dict[str, list[tuple[str, str]]]:
    """Each list with its titles and words, in order."""
    found: dict[str, list[tuple[int, str, str]]] = {}
    for item in store.list_items():
        if item["triage"]:
            found.setdefault(item["triage"]["list"], []).append((item["triage"]["order"], item["title"], item["triage"]["words"]))
    return {name: [(title, words) for _order, title, words in sorted(entries)] for name, entries in found.items()}


def test_the_lists_of_a_triage(store: BacklogStore) -> None:
    a, b, c, d = _tasks(store, "A", "B", "C", "D")
    store.put_on_lists({"next": [(c, ""), (a, "small")], "waiting": [(b, "for A")]}, now=100.0)
    assert _lists(store) == {"next": [("C", ""), ("A", "small")], "waiting": [("B", "for A")]}
    assert store.get(b)["triage"] == {"list": "waiting", "order": 1, "words": "for A", "at": 100.0, "changed": False} and store.get(d)["triage"] is None
    assert store.get(b)["updated_at"] == 1.0  # it is no change of the task

    store.put_on_lists({"next": [(b, "")]}, now=200.0)  # on one list only, and those that are not named stand behind
    assert _lists(store) == {"next": [("B", ""), ("C", ""), ("A", "small")]}
    assert (store.get(c)["triage"]["at"], store.get(b)["triage"]["at"]) == (100.0, 200.0)
    store.put_on_lists({"next": [(a, "")], "later": [(c, "")], "needs_you": [(d, "Which printer?")]}, now=300.0)
    assert _lists(store) == {"next": [("A", ""), ("B", "")], "later": [("C", "")], "needs_you": [("D", "Which printer?")]}


def test_a_task_that_has_changed_since(store: BacklogStore) -> None:
    [a, b] = _tasks(store, "A", "B")
    store.put_on_lists({"next": [(a, ""), (b, "")]})
    store.update(a, {"status": "ready", "folder": "/p/demo", "priority": "high"})
    assert store.get(a)["triage"]["changed"] is False  # what was put down is about its text
    store.update(a, {"body": "Now with a reason."})
    store.update(b, {"title": "B, but faster"})
    assert [store.get(i)["triage"]["changed"] for i in (a, b)] == [True, True]
    store.put_on_lists({"next": [(a, "")]})
    assert [store.get(i)["triage"]["changed"] for i in (a, b)] == [False, True]


def test_lists_take_all_or_nothing(store: BacklogStore) -> None:
    [a, b] = _tasks(store, "A", "B")
    for lists in ({"next": [(a, "")], "soon": [(b, "")]}, {"next": [(a, ""), ("nobody", "")]}, {"next": [(a, "")], "later": [(a, "")]}):
        with pytest.raises(BacklogError):
            store.put_on_lists(lists)
        assert _lists(store) == {}


def _offer(store: BacklogStore, *items: str, **other: object) -> tuple[dict, list[dict]]:
    given = {
        "chat_id": "chat1", "item_ids": list(items), "folder_name": "demoapp", "folder": "/p/demoapp", "prompt": "# Objective", "harness": "claude", "harness_label": "Claude Code",
        "model": "claude-opus-5-6", "model_label": "Opus 5.6", "effort": "high", "after": "", "why": "Two causes in one place.", "checked": "Stands on its own.",
    }
    return store.add_offer(**{**given, **other})  # type: ignore[arg-type]


def test_an_offer(store: BacklogStore) -> None:
    [a, b] = _tasks(store, "A", "B")
    offer, replaced = _offer(store, b, a, now=100.0)
    assert replaced == [] and len(offer["id"]) == 8 and int(offer["id"], 16) >= 0
    assert offer == store.offer(offer["id"]) == {
        "id": offer["id"], "chat_id": "chat1", "items": [b, a], "folder_name": "demoapp", "folder": "/p/demoapp", "prompt": "# Objective", "harness": "claude",
        "harness_label": "Claude Code", "model": "claude-opus-5-6", "model_label": "Opus 5.6", "effort": "high", "after": "", "why": "Two causes in one place.",
        "checked": "Stands on its own.", "state": "open", "session_id": None, "launched": None, "prompt_is": "none", "report_is": "none",
        "created_at": 100.0, "copied_at": None, "started_at": None, "finished_at": None, "checked_at": None,
    }
    elsewhere, _ = _offer(store, a, folder=None, effort=None, now=200.0)
    assert (elsewhere["folder"], elsewhere["effort"]) == (None, None)
    with pytest.raises(BacklogError, match="nobody"):
        store.offer("nobody")
    for wrong in ([], ["nobody"], [a, "nobody"]):
        with pytest.raises(BacklogError):
            _offer(store, *wrong)
    assert [o["id"] for o in store.offers()] == [elsewhere["id"], offer["id"]]  # the newest first


def test_a_task_has_one_open_offer(store: BacklogStore) -> None:
    a, b, c = _tasks(store, "A", "B", "C")
    first, _ = _offer(store, a, b, now=1.0)
    other, _ = _offer(store, c, now=2.0)
    second, replaced = _offer(store, b, now=3.0)
    assert [(o["id"], o["state"]) for o in replaced] == [(first["id"], "replaced")]
    assert [(o["id"], o["state"]) for o in store.offers()] == [(second["id"], "open"), (other["id"], "open"), (first["id"], "replaced")]
    assert [o["id"] for o in store.offers(states=("open",))] == [second["id"], other["id"]] == [o["id"] for o in store.offers(limit=2)]

    for state in ("starting", "started"):  # a chat is on it, and a new offer changes nothing about that
        store.change_offer(second["id"], {"state": state}, only_if={})
        newer, replaced = _offer(store, b, now=4.0)
        assert replaced == [] and store.offer(second["id"])["state"] == state
        store.change_offer(newer["id"], {"state": "withdrawn"}, only_if={})


def test_an_offer_changes_only_from_where_it_was(store: BacklogStore) -> None:
    [a] = _tasks(store, "A")
    offer, _ = _offer(store, a)
    launched = {"harness": "claude", "model": "claude-sonnet-5-6", "effort": "low", "mode": "auto", "folder": "/p/demoapp", "blueprint": None, "text": "# Mine"}
    taken = store.change_offer(offer["id"], {"state": "starting", "session_id": "chat2", "launched": launched}, only_if={"state": ("open",)})
    assert taken is not None and (taken["state"], taken["session_id"], taken["launched"], taken["started_at"]) == ("starting", "chat2", launched, None)
    assert store.change_offer(offer["id"], {"state": "starting", "session_id": "chat3"}, only_if={"state": ("open",)}) is None
    assert store.offer(offer["id"])["session_id"] == "chat2"

    started = store.change_offer(offer["id"], {"state": "started"}, only_if={"state": ("starting",), "session_id": ("chat2",)}, now=50.0)
    assert started is not None and started["started_at"] == 50.0
    assert store.change_offer(offer["id"], {"prompt_is": "sending"}, only_if={"state": ("started",), "prompt_is": ("sent", "unknown")}) is None
    assert store.change_offer(offer["id"], {"copied_at": 60.0}, only_if={"copied_at": (None,)}) is not None
    assert store.change_offer(offer["id"], {"copied_at": 70.0}, only_if={"copied_at": (None,)}) is None
    done = store.change_offer(offer["id"], {"state": "finished"}, only_if={}, now=80.0)
    assert done is not None and (done["finished_at"], done["copied_at"], done["started_at"]) == (80.0, 60.0, 50.0)
    assert store.change_offer("nobody", {"state": "open"}, only_if={}) is None
    for wrong in ({"state": "gone"}, {"prompt_is": "maybe"}, {"prompt": "another"}, {"id": "x"}, {}):
        with pytest.raises(BacklogError):
            store.change_offer(offer["id"], wrong, only_if={})
    with pytest.raises(BacklogError):
        store.change_offer(offer["id"], {"state": "open"}, only_if={"prompt; DROP TABLE items": ("x",)})


def test_two_who_take_one_offer(tmp_path: Path) -> None:
    """Two connections with the same condition at the same moment: one of them gets it."""
    path = tmp_path / "backlog.sqlite"
    store = BacklogStore(path)
    [a] = _tasks(store, "A")
    for n in range(20):
        offer, _ = _offer(store, a)
        others, ready, got = [BacklogStore(path) for _ in range(4)], threading.Barrier(4), []

        def _take(one: BacklogStore, chat: str, number: str = offer["id"], ready: threading.Barrier = ready, got: list = got) -> None:
            ready.wait()
            got.append((chat, one.change_offer(number, {"state": "starting", "session_id": chat}, only_if={"state": ("open",)})))

        threads = [threading.Thread(target=_take, args=(one, f"chat{i}")) for i, one in enumerate(others)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        [winner] = [(chat, taken) for chat, taken in got if taken is not None]
        assert len(got) == 4 and winner[0] == winner[1]["session_id"] == store.offer(offer["id"])["session_id"], n


def test_a_task_that_is_deleted_leaves_its_offers(store: BacklogStore) -> None:
    [a, b] = _tasks(store, "A", "B")
    offer, _ = _offer(store, a, b)
    store.delete(a)
    assert store.offer(offer["id"])["items"] == [b]
    store.delete(b)
    assert store.offer(offer["id"])["items"] == []
