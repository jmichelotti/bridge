"""What this computer has used, today and this month: its ledger, what Claude Code did outside Bridge, and opencode's own history.

The statusline shows it (`usage_summary`), and another computer gets it (`bridge/share.py`, ON-044).
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from collections.abc import Callable, Container, Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from bridge.about_tools import counts_plan_use
from bridge.claude_limits import ClaudeLimitsTracker
from bridge.claude_spend import ClaudeSpendCache, claude_config_dir
from bridge.codex_tracker import CodexTracker
from bridge.ledger import Ledger
from bridge.opencode_limits import OpencodeLimits
from bridge.agy_limits import AgyLimits
from bridge.vibe_limits import VibeLimits


def _known(dollars: Any) -> float | None:
    return float(dollars) if isinstance(dollars, (int, float)) and math.isfinite(dollars) and dollars >= 0.0 else None


class Counter:
    """``harnesses``: those that Bridge knows here. ``open_claude_chats``: the numbers of the open ones, Bridge's own and
    Claude Code's. What has no tracker has no limits to show."""

    def __init__(
        self,
        ledger: Ledger,
        data_dir: Path,
        *,
        harnesses: Callable[[], Container[str]],
        open_claude_chats: Callable[[], Iterable[tuple[str, str | None]]] = tuple,
        claude_dir: Path | None = None,
        codex: CodexTracker | None = None,
        claude_limits: ClaudeLimitsTracker | None = None,
        vibe: VibeLimits | None = None,
        agy: AgyLimits | None = None,
        opencode: OpencodeLimits | None = None,
        model_label: Callable[[str, str], str] = lambda _harness, model: model,
    ) -> None:
        self._ledger, self._harnesses, self._open_claude_chats, self._claude_dir = ledger, harnesses, open_claude_chats, claude_dir
        self._codex, self._claude_limits, self._vibe, self._opencode = codex, claude_limits, vibe, opencode
        self._agy = agy
        self.model_label = model_label  # as the tool's options name it, else the value itself
        self._spend = ClaudeSpendCache(ttl_seconds=60.0, store=Path(data_dir) / "claude_spend.sqlite")

    def close(self) -> None:
        self._spend.stop()

    def has_plan_usage(self) -> bool:
        """Whether a harness here counts against a plan rather than costing money per turn."""
        return self._codex is not None or any(counts_plan_use(name) for name in self._harnesses())

    def plans(self, now: float) -> list[dict[str, Any]]:
        """Each tool's limits as they were last read; nothing is asked. A tool without a reading is not among them."""
        trackers = (("claude", self._claude_limits), ("codex", self._codex), ("vibe", self._vibe), ("agy", self._agy), ("opencode", self._opencode))
        plans = []
        for harness, tracker in trackers:
            reading = tracker.limits(now) if tracker is not None else None
            if reading is None:
                continue
            windows = [
                {
                    "name": re.sub(r"(?<=\d)(?=[a-z])", " ", w["label"]),  # "5h" is "5 h"
                    "seconds": w["minutes"] * 60,
                    "used": None if w["used_percent"] is None else float(w["used_percent"]),
                    "resets": None if w["resets_at"] is None else int(w["resets_at"]),
                }
                for w in reading["windows"]
            ]
            plans.append({"tool": harness, "at": int(reading["as_of"]), "windows": windows})
        return plans

    async def summary(self, now: datetime | None = None) -> dict[str, Any]:
        """``now`` is a moment by this computer's clock and in its time zone."""
        now = datetime.now() if now is None else now
        today_ts = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        month_ts = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        ledger, there, quota = self._ledger, self._harnesses(), self.has_plan_usage()

        by_harness: dict[str, Any] = {"claude": await self._claude(now.astimezone(timezone.utc))}
        agy = ledger.range_totals(month_ts, harness="agy")
        # Without agy on this machine, leave it out unless it has spend to show.
        if "agy" in there or agy["turns"]:
            if self._agy is not None:
                agy["limits"] = self._agy.limits(time.time())
            by_harness["agy"] = agy
        today = ledger.range_totals(today_ts, with_quota=quota)
        month = ledger.range_totals(month_ts, with_quota=quota)
        if "opencode" in there:
            by_harness["opencode"] = ledger.range_totals(month_ts, harness="opencode", with_quota=True)
            if self._opencode is not None:
                used = await self._opencode.month(month_ts)
                by_harness["opencode"] = {
                    "quota_dollars": used.dollars,
                    "unknown_turns": used.unpriced,
                    "turns": used.turns,
                    "limits": self._opencode.limits(time.time()),
                }
        on_plan: dict[str, CodexTracker | VibeLimits | None] = {}
        if self._codex is not None:
            on_plan["codex"] = self._codex
        if "vibe" in there:
            on_plan["vibe"] = self._vibe
        for name, tracker in on_plan.items():
            of_month = ledger.range_totals(month_ts, harness=name, with_quota=True)
            by_harness[name] = {
                "quota_dollars": of_month["quota_dollars"],
                "unknown_turns": of_month["unknown_turns"],
                "turns": of_month["turns"],
                "limits": tracker.limits(time.time()) if tracker is not None else None,
            }
            # Plan usage: an unpriced turn is not unknown money.
            today["unknown_turns"] -= ledger.range_totals(today_ts, harness=name)["unknown_turns"]
            month["unknown_turns"] -= of_month["unknown_turns"]
        for total in (today, month):
            total["unknown_turns"] -= total.pop("unknown_go_turns", 0)  # the same, for opencode
        return {"today": today, "month": month, "month_by_harness": by_harness}

    async def _claude(self, now_utc: datetime) -> dict[str, Any]:
        """Claude's month, which is one of UTC: Bridge's own turns, and what Claude Code did outside it."""
        since = datetime(now_utc.year, now_utc.month, 1, tzinfo=timezone.utc).timestamp()
        own = self._ledger.range_totals(since, harness="claude")
        recorded = self._ledger.harness_session_ids(since, "claude")
        chats = self._ledger.session_ids_in_range(since, "claude")
        recorded |= {number for chat, number in self._open_claude_chats() if number and chat in chats}
        folder = self._claude_dir if self._claude_dir is not None else claude_config_dir()
        outside = await asyncio.to_thread(self._spend.get, folder, now=now_utc, exclude_session_ids=recorded)

        known = [dollars for dollars in (_known(own["dollars"]), _known(outside["dollars"])) if dollars is not None]
        month = {
            "dollars": _known(sum(known)) if known else None,
            "unknown_turns": int(own["unknown_turns"]) + int(outside["unknown_turns"]),
            "turns": int(own["turns"]) + int(outside["turns"]),
            "bridge_dollars": own["dollars"],
            "bridge_turns": int(own["turns"]),
            "external_dollars": outside["dollars"],
            "external_unknown_turns": int(outside["unknown_turns"]),
            "external_turns": int(outside["turns"]),
        }
        if self._claude_limits is not None:
            month["limits"] = self._claude_limits.limits(time.time())
        return month


# ---- together with another computer (bridge/share.py) ----

SUMS = ("dollars", "quota_dollars", "unknown_turns", "turns")


def sums(total: dict[str, Any]) -> dict[str, Any]:
    """The part of a total that can be added to another computer's. The month of a plan whose use could not be read has turns and
    no dollars. By itself that shows as a dash; in a sum it would pass for zero, so there its turns are of unknown cost."""
    part = {name: total[name] for name in SUMS if name in total}
    if "dollars" not in part and part.get("quota_dollars", 0) is None and not part["unknown_turns"]:
        part["unknown_turns"] = part["turns"]
    return part


def add(here: dict[str, Any], there: dict[str, Any] | None) -> dict[str, Any]:
    """Two totals as one. Dollars that one of them does not know are not zero: its turns are among the unknown ones."""
    total = dict(here)
    for name in SUMS:
        if there is None or name not in there:
            continue
        known = [n for n in (here.get(name), there[name]) if n is not None]
        total[name] = sum(known) if known else None
    return total


def together(counted: dict[str, Any], others: list[dict[str, Any]]) -> dict[str, Any]:
    """The summary of this computer with the figures of the others (`share.others`) added, and the parts under ``computers``: this
    one first, whose ``id`` is None. Without another one there are no parts."""
    if not others:
        return {**counted, "computers": []}
    total = dict(counted)
    by_harness = total["month_by_harness"] = {harness: {**month, **sums(month)} for harness, month in counted["month_by_harness"].items()}
    for other in others:
        total["today"], total["month"] = add(total["today"], other["today"]), add(total["month"], other["month"])
        for harness, month in other["month_by_harness"].items():
            by_harness[harness] = add(by_harness.get(harness, {}), month)
    here = {
        "id": None,
        "name": "",
        "at": time.time(),
        "today": sums(counted["today"]),
        "month_by_harness": {harness: sums(month) for harness, month in counted["month_by_harness"].items()},
    }
    parts = [{key: other[key] for key in ("id", "name", "at", "today", "month_by_harness")} for other in others]
    return {**total, "computers": [here, *parts]}
