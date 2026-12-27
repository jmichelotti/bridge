"""What a helper wrote, and small phrases about what it did (ON-039)."""
from __future__ import annotations

import re
import secrets
from typing import Any

REPORT_CHARS = 6000


def _joined(pieces: list[tuple[str, str]]) -> str:
    text = ""
    last: str | None = None
    for message_id, piece in pieces:
        text += ("\n\n" if last is not None and message_id != last else "") + piece
        last = message_id
    return text.strip()


def _pieces(records: list[dict[str, Any]], notes: frozenset[str] = frozenset()) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """All that the helper itself wrote, and what of it came after its last step. A step of the kind ``notes`` counts for none."""
    everything: list[tuple[str, str]] = []
    after: list[tuple[str, str]] = []
    for record in records:
        if record.get("parent_id") is not None:
            continue  # a subagent's
        if record["kind"] == "tool_started" and record["data"].get("name") not in notes:
            after = []
        elif record["kind"] == "text":
            piece = (str(record["data"].get("message_id") or ""), str(record["data"].get("text") or ""))
            everything.append(piece)
            after.append(piece)
    return everything, after


def read_report(records: list[dict[str, Any]], limit: int = REPORT_CHARS) -> tuple[str, bool]:
    """What the helper itself wrote after its last step, or all it wrote if nothing came after that; and whether it was cut."""
    everything, after = _pieces(records)
    text = _joined(after if any(p.strip() for _m, p in after) else everything)
    return text[:limit], len(text) > limit


def last_words(records: list[dict[str, Any]]) -> str:
    """What it wrote after its last step. "" when it stopped in the middle. Ticking off its own list is no step."""
    return _joined(_pieces(records, frozenset({"todowrite"}))[1])


_LIKE_OURS = re.compile(r"(?mi)^([\s>*#`_~-]*)\[\s*bridge\s*\]")


def theirs(text: str) -> str:
    """What a helper, another chat or a program wrote. No line of it may look like one of Bridge's: the operator's message may follow, set apart by such a line."""
    return _LIKE_OURS.sub(r"\1(Bridge)", text)


def without_files(text: str) -> str:
    """What somebody else wrote, as part of a message to a chat: an @ at the beginning of a word gets a backslash. Claude Code reads the
    file that is named behind one, wherever it lies, and asks nobody. The signs around a hunk of a diff (@@) name none."""
    return re.sub(r"(?<!\S)@(?!@?(?:\s|\Z))", r"\\@", text)


def mark(*texts: str) -> str:
    """A number for the marks around texts from elsewhere. It is drawn anew until it stands in none of them, so no text can end its own quotation."""
    while True:
        number = secrets.token_hex(3)
        if not any(number in text.casefold() for text in texts):
            return number


def span(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole} s" if whole < 60 else f"{whole // 60} min {whole % 60} s" if whole % 60 else f"{whole // 60} min"


def count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def with_full_stop(text: str) -> str:
    text = " ".join(text.split())
    return text if text.endswith((".", "!", "?")) else f"{text}."


def cost(seen: dict[str, Any]) -> str:
    dollars = seen.get("dollars")
    if dollars is None:
        return "cost unknown"
    return (f"${dollars:.4f}" if dollars < 0.01 else f"${dollars:.2f}") + (" of plan use" if seen.get("dollars_source") == "subscription" else "")
