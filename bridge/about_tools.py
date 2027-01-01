"""What each tool is, as the page and a phone are told it (Task 6). Nothing outside this file asks a tool's id for its name, for
what a mode of it means, for whether its turns count against a plan or for a note on a mode or on a change of one. What a
tool can do technically stays with its adapter.

An adapter may bring its own ``about``. A tool that nobody knows has its id as its name.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from bridge.adapter import Adapter


@dataclass(frozen=True)
class About:
    name: str
    short: str
    mark: str | None
    costs: str  # "plan" | "allowance" | "dollars" | "nothing" | "unknown"
    costs_words: str
    usual_mode: str | None = None
    ask_more: tuple[dict[str, str], dict[str, str]] | None = None  # (off, on), of "mode" and "approval"
    mode_notes: Mapping[str, str] = field(default_factory=dict)
    change_note: str | None = None  # where a running turn keeps its mode, model and effort: said on a change during one
    files: bool = False
    queue: bool = True
    plan_name: str | None = None  # of its limits, where that is not the tool's name


BUILT_IN: dict[str, About] = {
    "claude": About("Claude Code", "CC", "claude", "plan", "Plan use", "auto", ({"mode": "auto"}, {"mode": "default"}), plan_name="Claude plan"),
    "codex": About("Codex", "CX", None, "plan", "Plan use", "default", ({"mode": "default"}, {"mode": "ask"}),
                   change_note="Applies from your next message. The running turn keeps its settings.", plan_name="Codex plan"),
    "opencode": About("OpenCode", "OC", None, "plan", "Plan use", "build", mode_notes={"build": "Runs commands and edits files without asking."}, plan_name="OpenCode Go"),
    "vibe": About("Mistral Vibe", "MV", None, "allowance", "Monthly allowance", "accept-edits", ({"mode": "accept-edits"}, {"mode": "ask"}), plan_name="Mistral Vibe allowance"),
    # Under Bridge's own approval rules: the mode alone would leave Bridge answering for the operator.
    "agy": About("Antigravity", "AG", None, "dollars", "Dollars", "native-auto", ({"mode": "default", "approval": "auto"}, {"mode": "default", "approval": "ask"}),
                 mode_notes={"native-auto": "Antigravity approves actions itself. Bridge's rules answer what it still asks, and the rest is shown."}),
}

# A new chat of these starts in the usual mode where it is offered, whatever the last one used: Auto-review, say, must be chosen each time.
NEW_CHAT_IN_USUAL_MODE = frozenset({"agy", "codex", "vibe"})
# Claude Code says what a turn cost in money, so there is no sum of plan use beside it.
_SAYS_MONEY = frozenset({"claude"})


def about(harness: str, adapter: Adapter | None = None) -> About:
    own = getattr(adapter, "about", None)
    if own is not None:
        return own
    return BUILT_IN.get(harness) or About(harness, harness[:2].upper(), None, "unknown", "Cost unknown")


def counts_plan_use(harness: str, adapter: Adapter | None = None) -> bool:
    """Whether what a turn of it cost is recorded as use of a plan or of an allowance."""
    return harness not in _SAYS_MONEY and about(harness, adapter).costs in ("plan", "allowance")


def names_money_for_plan_use(harness: str, tool: About) -> bool:
    """Whether the money this tool names for a turn is covered by a plan or an allowance all the same."""
    return harness in _SAYS_MONEY and tool.costs in ("plan", "allowance")


def as_page(tool: About) -> dict[str, Any]:
    return {
        "name": tool.name,
        "short": tool.short,
        "mark": tool.mark,
        "costs": {"kind": tool.costs, "words": tool.costs_words},
        "usual_mode": tool.usual_mode,
        "ask_more": None if tool.ask_more is None else {"off": dict(tool.ask_more[0]), "on": dict(tool.ask_more[1])},
        "mode_notes": dict(tool.mode_notes),
        "change_note": tool.change_note,
    }
