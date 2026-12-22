"""Import Codex sessions into Bridge's usage ledger, including logs Codex has compressed (ON-032).

Bridge imports new logs by itself. Run this once for older ones, or after Bridge was closed for a
week or more. It is safe to repeat. Reading compressed logs needs Python 3.14:

    uv run --no-project --python 3.14 python tools/backfill_codex.py --dry-run
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from bridge.codex_usage import CodexImporter  # noqa: E402
from bridge.ledger import Ledger  # noqa: E402
from bridge.paths import data_dir as default_data_dir  # noqa: E402


def copy_ledger(source: Path, target: Path) -> None:
    with (
        contextlib.closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as src,
        contextlib.closing(sqlite3.connect(target)) as dst,
    ):
        src.backup(dst)


def run(ledger_path: Path, since: float) -> None:
    ledger = Ledger(ledger_path, ROOT / "bridge" / "prices.json")
    changed = CodexImporter(ledger).scan(since_ts=since, include_compressed=True)
    print(f"{changed} {'turn' if changed == 1 else 'turns'} added or changed")
    for row in ledger.totals(since, "harness", with_quota=True):
        if row["key"] == "codex":
            tokens = sum(row[k] for k in ("input", "cache_read", "cache_write", "output", "thinking"))
            print(
                f"Codex now: {row['turns']} turns, {tokens:,} tokens, "
                f"${row['quota_dollars'] or 0:.2f} at list price, {row['unknown_turns']} unknown cost"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description="Import Codex sessions into Bridge's usage ledger.")
    parser.add_argument("--since", help="first day to import, YYYY-MM-DD (default: this month)")
    parser.add_argument("--data-dir", type=Path, default=default_data_dir())
    parser.add_argument("--dry-run", action="store_true", help="work on a temporary copy")
    args = parser.parse_args()

    if importlib.util.find_spec("compression") is None:
        print("Reading compressed Codex logs needs Python 3.14 or later.", file=sys.stderr)
        return 2
    if not args.data_dir.is_dir():
        print(f"No Bridge data folder at {args.data_dir}", file=sys.stderr)
        return 2
    now = datetime.now()
    day = datetime.strptime(args.since, "%Y-%m-%d") if args.since else datetime(now.year, now.month, 1)

    ledger_path = (args.data_dir / "ledger.sqlite").resolve()
    if not args.dry_run:
        run(ledger_path, day.timestamp())
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "ledger.sqlite"
        if ledger_path.exists():
            copy_ledger(ledger_path, copy)
        print("Dry run on a copy; nothing is saved.")
        run(copy, day.timestamp())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
