from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


@dataclass(frozen=True)
class Event:
    kind: str
    data: dict[str, Any]
    turn_id: str | None = None
    parent_id: str | None = None
    replayed: bool = False


KINDS: frozenset[str] = frozenset(
    {
        "user_message",
        "text",
        "thinking",
        "tool_started",
        "tool_updated",
        "request_opened",
        "request_closed",
        "queued",
        "unqueued",
        "turn_done",
        "usage",
        "context",
        "commands",
        "options",
        "title",
        "history_cleared",
        "state",
        "error",
        # Work that goes on beside the turn: a command or subagent in the background (ON-039).
        "task_started",
        "task_ended",
        # A question to another model, in the log of the chat that asked (ON-039).
        "helper_call",
        "helper_report",
        "helper_review",
        "helper_rule",
        # What a triage offers, in its own log, and what became of it (ON-047).
        "chat_offer",
        "chat_offer_state",
        "sorting_offer",
        "sorting_offer_state",
    }
)


def clean(text: str) -> str:
    """Replace lone UTF-16 surrogates with U+FFFD so text is always valid UTF-8."""
    return _SURROGATE_RE.sub("\ufffd", text)


def _clean_value(value: Any) -> Any:
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {
            (clean(k) if isinstance(k, str) else k): _clean_value(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_clean_value(item) for item in value]
    if isinstance(value, tuple):
        return [_clean_value(item) for item in value]
    return value


def to_record(event: Event, seq: int, ts: float) -> dict[str, Any]:
    if event.kind not in KINDS:
        raise ValueError(f"Unknown event kind: {event.kind!r}")
    return {
        "seq": seq,
        "ts": ts,
        "kind": event.kind,
        "data": _clean_value(event.data),
        "turn_id": clean(event.turn_id) if isinstance(event.turn_id, str) else event.turn_id,
        "parent_id": clean(event.parent_id) if isinstance(event.parent_id, str) else event.parent_id,
    }
