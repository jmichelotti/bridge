"""This computer's own share, as a phone reads it (docs/phone.md, "Usage" and "Row"). No path leaves through here.

The ledger is asked once, and every group is folded from that answer, so that each adds up to the same totals. The sums
are the page's for "This computer": `dollars` and `plan` together are its dollars and its plan column.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from bridge.about_tools import About, names_money_for_plan_use
from bridge.events import clean
from bridge.ledger import Ledger
from bridge.phone_list import folder_id
from bridge.usage import Counter

_TOKENS = ("input", "output", "cached", "thinking")


def _since(since: str, now: float) -> float:
    """Where the page's ranges begin (gui/js/usage.js), by this computer's clock."""
    if since == "today":
        return datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return now - {"7d": 7, "30d": 30}[since] * 86400


def _row(key: str | None, label: str) -> dict[str, Any]:
    return {"key": key, "label": label, "turns": 0, **dict.fromkeys(_TOKENS), "dollars": 0.0, "plan": 0.0, "unknown": 0}


def _add(row: dict[str, Any], part: dict[str, Any]) -> None:
    for name in ("turns", "dollars", "plan", "unknown"):
        row[name] += part[name]
    for name in _TOKENS:
        if part[name] is not None:
            row[name] = (row[name] or 0) + part[name]


def _done(row: dict[str, Any]) -> dict[str, Any]:
    if not row["turns"]:  # nothing was used, and that is known
        row.update(dict.fromkeys(_TOKENS, 0))
    elif row["unknown"] == row["turns"]:  # cost unknown is never zero
        row["dollars"] = row["plan"] = None
    return row


def _sorted(rows: dict[Any, dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted((_done(row) for row in rows.values()), key=lambda r: (-r["turns"], r["label"], r["key"] or ""))


async def usage(counter: Counter, ledger: Ledger, about: Callable[[str], About], since: str, now: float) -> dict[str, Any]:
    """``about``: what a tool is, by its id. ``since``: today, 7d or 30d."""
    found = await asyncio.to_thread(ledger.shares, _since(since, now))
    totals = _row("all", "This computer")
    tools: dict[str, dict[str, Any]] = {}
    models: dict[str, dict[str, Any]] = {}
    folders: dict[str | None, dict[str, Any]] = {}
    for group in found:
        harness, model = group["harness"], group["model"]
        tool = about(harness)
        money, quota = group["money"] or 0.0, group["quota"] or 0.0
        if names_money_for_plan_use(harness, tool):
            money, quota = 0.0, money + quota
        part = {name: group[name] for name in ("turns", *_TOKENS)}
        # A tool that costs nothing has no turn of unknown cost, also where none was written down.
        part.update(dollars=money, plan=quota, unknown=0 if tool.costs == "nothing" else group["undollared"])

        label = counter.model_label(harness, model) if model else "Unknown model"
        of_model = models.setdefault(model, _row(model or None, clean(label)))
        if of_model["label"] == model:  # another tool may have a name for it
            of_model["label"] = clean(label)
        folder = Path(os.path.abspath(group["folder"])) if group["folder"] else None  # an imported turn may have none
        number = folder_id(folder) if folder else None
        of_folder = folders.setdefault(number, _row(number, clean(folder.name or str(folder)) if folder else "Unknown folder"))
        for row in (totals, tools.setdefault(harness, _row(harness, tool.name)), of_model, of_folder):
            _add(row, part)
    return {
        "at": int(now),
        "totals": _done(totals),
        "tools": _sorted(tools),
        "models": _sorted(models),
        "folders": _sorted(folders),
        "plans": [{"tool": p["tool"], "name": about(p["tool"]).plan_name or about(p["tool"]).name, **p} for p in counter.plans(now)],
    }
