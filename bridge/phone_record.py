"""The numbers of the acts a phone has asked for, and how each ended (docs/phone.md, "Acting").

A number is on the disk before anything is done with it, so that no act is ever done twice, also after Bridge was
killed or the computer lost power. Every call opens the file for itself: they come from different threads.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

KEPT_S = 30 * 86400


class PhoneRecord:
    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        # For its user alone, before anything is in it. Windows keeps the data folder to the user anyway.
        os.close(os.open(self._path, os.O_WRONLY | os.O_CREAT, 0o600))
        os.chmod(self._path, 0o600)
        with self._db() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS acts (action_id TEXT PRIMARY KEY, act TEXT NOT NULL, chat TEXT, at INTEGER NOT NULL, "
                "state TEXT NOT NULL, code TEXT, words TEXT, result TEXT)"
            )

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path, timeout=5.0)) as db:
            db.execute("PRAGMA synchronous=FULL")
            with db:  # one transaction, written when the block ends well
                yield db

    def take(self, action_id: str, act: str, chat: str | None) -> bool:
        """Write the number down. False: it was used before. sqlite3.Error: it is not written, and nothing may be done."""
        with self._db() as db:
            added = db.execute(
                "INSERT OR IGNORE INTO acts (action_id, act, chat, at, state) VALUES (?, ?, ?, ?, 'taken')",
                (action_id, act, chat, int(time.time())),
            )
            return added.rowcount == 1

    def end(self, action_id: str, state: str, code: str | None, words: str | None, result: dict | None) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE acts SET state = ?, code = ?, words = ?, result = ? WHERE action_id = ?",
                (state, code, words, None if result is None else json.dumps(result), action_id),
            )

    def of(self, action_id: str) -> dict[str, Any] | None:
        with self._db() as db:
            row = db.execute("SELECT state, code, words, result FROM acts WHERE action_id = ?", (action_id,)).fetchone()
        if row is None:
            return None
        state, code, words, result = row
        return {"action_id": action_id, "state": state, "code": code, "words": words, "result": None if result is None else json.loads(result)}

    def recover(self) -> None:
        """At the start: what was taken and never ended is unknown from now on, and old numbers go."""
        with self._db() as db:
            db.execute("DELETE FROM acts WHERE at < ?", (int(time.time()) - KEPT_S,))
            db.execute("UPDATE acts SET state = 'unknown' WHERE state = 'taken'")
