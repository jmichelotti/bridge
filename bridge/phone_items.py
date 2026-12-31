"""A chat's records folded into the items a phone shows (docs/phone.md, "Item"). Pure: no file, no clock, no server.

An item's place is the number of the record it began with, so it is the same on every page and after a restart. A page
is made from the end of the log backwards: `gather` takes only as much of the log as the page needs, and what changed
that part later on.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from typing import Any

from bridge.card_text import title_of
from bridge.events import clean

PAGE_ITEMS = 80
PAGE_BYTES = 256 * 1024
TEXT_BYTES = 256 * 1024  # any other text than a tool's: then it says `cut` and does not grow any more
TOOL_BYTES = 4096  # a tool's input and output
WHOLE_BYTES = 1024 * 1024  # what `detail` gives

_TEXTS = ("text", "thinking")
# Records that are a line of their own on the page: no text goes on over one of them.
_BARRIERS = frozenset({"user_message", "tool_started", "request_opened", "history_cleared", "error", "helper_call", "chat_offer", "sorting_offer", "turn_done"})
# What can change an item that began further up.
_UPDATES = frozenset({"tool_updated", "request_closed", "chat_offer_state", "sorting_offer_state", "state"})
_SHAPES = ("read", "edit", "command", "search", "other")
_FROM = {"operator": "you", "report": "report", "offer": "offer", "lead": "agent", "blueprint": "agent"}
_OUTCOMES = {"allowed": "allowed", "denied": "denied", "answered": "answered", "approved": "approved", "rejected": "sent_back", "lost": "lost"}


def cut(text: str, limit: int) -> tuple[str, bool]:
    """At most `limit` bytes of UTF-8, cut between two characters."""
    if len(text) * 4 <= limit:
        return text, False
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text, False
    return raw[:limit].decode("utf-8", errors="ignore"), True


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _words(value: Any) -> str:
    if isinstance(value, str):
        return clean(value)
    return "" if value is None else clean(json.dumps(value, ensure_ascii=False))


def _lines(text: str) -> int:
    return text.count("\n") + (0 if text.endswith("\n") or not text else 1)


def _kept(text: str) -> str:
    """What `detail` needs of a text: a little over what it gives, so that the door sees that it has to cut."""
    return cut(text, WHOLE_BYTES + 4)[0]


def _title(name: str, data: dict[str, Any]) -> str:
    """A tool's title as the window words it (gui/js/chat.js): its name is not said twice."""
    title = _words(data.get("title"))
    title = "" if title == name else title
    for start in (f"{name} ", f"{name}: "):
        if title.startswith(start):
            title = title[len(start) :]
            break
    if title:
        return title
    given = _dict(data.get("input"))
    keys = ("command", "CommandLine", "path", "Path", "file_path", "filePath")
    return next((_words(given[key]) for key in keys if given.get(key)), name)


def _part_of(text: str) -> dict[str, Any] | None:
    """A tool's input or output as an item has it."""
    if not text:
        return None
    shown, was_cut = cut(text, TOOL_BYTES)
    return {"text": shown, "cut": was_cut, "lines": _lines(text)}


def _input(shape: str, given: Any) -> str:
    given = _dict(given)
    if shape == "command" and isinstance(given.get("command"), str):
        return clean(given["command"])
    if len(given) == 1 and isinstance(next(iter(given.values())), str):
        return clean(next(iter(given.values())))
    return clean(json.dumps(given, ensure_ascii=False, indent=2)) if given else ""


def _changed_lines(old: list[str], new: list[str]) -> tuple[int, int]:
    """Lines added and removed, counted as the window counts them (gui/js/diff.js)."""
    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    end = 0
    while end < min(len(old), len(new)) - start and old[-1 - end] == new[-1 - end]:
        end += 1
    old, new = old[start : len(old) - end], new[start : len(new) - end]
    if not old or not new or len(old) * len(new) > 250_000:
        return len(new), len(old)
    row = [0] * (len(new) + 1)  # the longest common run of lines
    for line in old:
        before = 0
        for j, other in enumerate(new):
            before, row[j + 1] = row[j + 1], before + 1 if line == other else max(row[j + 1], row[j])
    return len(new) - row[-1], len(old) - row[-1]


def _changes(diff: Any) -> dict[str, int] | None:
    diff = _dict(diff)
    if not diff:
        return None
    hunks = [h for h in diff.get("hunks") or [] if isinstance(h, dict)]
    if hunks:
        marks = [str(line)[:1] for h in hunks for line in h.get("lines") or []]
        return {"added": marks.count("+"), "removed": marks.count("-")}
    old, new = (str(diff.get(name) or "").replace("\r\n", "\n").replace("\r", "\n").split("\n") for name in ("old_text", "new_text"))
    added, removed = _changed_lines(old[:-1] if old[-1] == "" else old, new[:-1] if new[-1] == "" else new)
    return {"added": added, "removed": removed}


def parts_of(blocks: Any) -> list[dict[str, Any]]:
    """A message's blocks as the contract's parts, the texts not yet cut."""
    parts: list[dict[str, Any]] = []
    for block in blocks if isinstance(blocks, list) else []:
        block = _dict(block)
        kind = block.get("type")
        if kind == "text":
            parts.append({"kind": "text", "text": clean(str(block.get("text") or ""))})
        elif kind == "image":
            data, subtype = str(block.get("data") or ""), str(block.get("media_type") or "").rpartition("/")[2]
            size = len(data) * 3 // 4 - data[-2:].count("=") if data else None
            parts.append({"kind": "picture", "name": clean(f"picture.{subtype}" if subtype else "picture"), "bytes": size})
        elif kind == "file":
            name = str(block.get("path") or "").replace("\\", "/").rstrip("/").rpartition("/")[2]
            parts.append({"kind": "file", "name": clean(name), "bytes": None})
    return parts


def cut_parts(parts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """The parts with their texts cut to what one item may hold."""
    left, out, was_cut = TEXT_BYTES, [], False
    for part in parts:
        if part["kind"] == "text":
            text, over = cut(part["text"], left)
            left -= len(text.encode("utf-8"))
            was_cut = was_cut or over
            part = {**part, "text": text}
        out.append(part)
    return out, was_cut


class _Entry:
    def __init__(self, key: tuple[int, int], record: dict[str, Any], kind: str, **shown: Any) -> None:
        self.key = key
        number, sub = key
        ts = record.get("ts")
        self.id = f"i{number}" if not sub else f"i{number}.{sub}"
        self.item: dict[str, Any] = {
            "id": self.id,
            "at": int(ts) if isinstance(ts, (int, float)) else 0,
            "turn": record.get("turn_id"),
            "kind": kind,
            **shown,
        }
        self.whole: dict[str, Any] = {}  # for `detail`
        self.pieces: list[str] = []  # of a text that may still grow
        self.points = 0  # its length in code points
        self.bytes = 0
        self.whole_bytes = 0
        self.sent = 0  # how much of its text a viewer has
        self.new = True  # it has to be sent as a whole
        self.denied = False

    def shown(self) -> dict[str, Any]:
        if self.item["kind"] in _TEXTS:
            if len(self.pieces) > 1:
                self.pieces = ["".join(self.pieces)]
            return {**self.item, "text": self.pieces[0] if self.pieces else ""}
        return dict(self.item)

    def add(self, words: str) -> bool:
        """Grow a text. Whether something came of it that a viewer can be given."""
        if self.whole_bytes <= WHOLE_BYTES:  # one piece over it, so that `detail` can say that it is cut
            kept = cut(words, WHOLE_BYTES + 4 - self.whole_bytes)[0]
            self.whole.setdefault("text", []).append(kept)
            self.whole_bytes += len(kept.encode("utf-8"))
        if self.item["cut"]:
            return False
        size = len(words.encode("utf-8"))
        if self.bytes + size > TEXT_BYTES:
            words, _ = cut(words, TEXT_BYTES - self.bytes)
            self.item["cut"] = self.new = True
            size = len(words.encode("utf-8"))
        self.pieces.append(words)
        self.bytes += size
        self.points += len(words)
        return True


class Items:
    """The items of a chat, from records given in their order. `more`: the log has older ones than these."""

    def __init__(self, records: Iterable[dict[str, Any]] = (), *, more: bool = False) -> None:
        self.more = more
        self._entries: list[_Entry] = []
        self._texts: dict[str, dict[str, _Entry]] = {kind: {} for kind in _TEXTS}  # those that may still grow, by message
        self._open: list[_Entry] = []  # texts that are not done
        self._tools: dict[str, _Entry] = {}
        self._cards: dict[str, _Entry] = {}
        self._offers: dict[str, _Entry] = {}
        self._denied: set[str] = set()
        self._dirty: dict[tuple[int, int], _Entry] = {}
        self._floor: tuple[int, int] | None = None  # the oldest item that was handed out
        for record in records:
            self.take(record)

    def _touch(self, entry: _Entry) -> None:
        self._dirty[entry.key] = entry

    def _put(self, record: dict[str, Any], kind: str, sub: int = 0, **shown: Any) -> _Entry:
        entry = _Entry((int(record["seq"]), sub), record, kind, **shown)
        self._entries.append(entry)
        self._touch(entry)
        return entry

    def _done(self) -> None:
        for entry in self._open:
            entry.item["done"] = True
            entry.new = True
            self._touch(entry)
        self._open.clear()

    def _barrier(self) -> None:
        self._done()
        for texts in self._texts.values():
            texts.clear()

    def _notice(self, record: dict[str, Any], words: str, tone: str = "plain", sub: int = 0) -> _Entry:
        words = clean(words)
        entry = self._put(record, "notice", sub, text=cut(words, TEXT_BYTES)[0], tone=tone)
        entry.whole["text"] = [_kept(words)]
        return entry

    def take(self, record: dict[str, Any]) -> None:
        kind, data = record.get("kind"), _dict(record.get("data"))
        # What a subagent writes and calls is no item of its own; its cards are.
        if record.get("parent_id") is not None and kind not in ("request_opened", "request_closed", "error", "tool_updated"):
            return
        take = getattr(self, f"_on_{kind}", None)
        if take is not None:
            take(record, data)

    def _on_user_message(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        origin = str(data.get("origin") or "operator")
        reports, preface = data.get("reports") or [], data.get("preface") or []
        sub = 0
        if reports and origin != "report":  # reports that came along with a message are lines of their own
            for words in preface[-len(reports):]:
                self._notice(record, f"Report\n{words}", sub=sub)
                sub += 1
        parts = parts_of(data.get("blocks"))
        shown, was_cut = cut_parts(parts)
        entry = self._put(record, "mine", sub, parts=shown, cut=was_cut)
        entry.item["from"] = _FROM.get(origin, "agent")
        entry.whole["text"] = [_kept("\n".join(p["text"] for p in parts if p["kind"] == "text"))]

    def _on_text(self, record: dict[str, Any], data: dict[str, Any], kind: str = "text") -> None:
        for other in _TEXTS:
            if other != kind:
                self._texts[other].clear()
        message = str(data.get("message_id") or "")
        words = clean(str(data.get("text") or ""))
        entry = self._texts[kind].get(message) if message else None
        if entry is None:
            self._done()
            entry = self._put(record, kind, text="", cut=False, done=False)
            self._open.append(entry)
            if message:
                self._texts[kind][message] = entry
        if entry.add(words):
            self._touch(entry)

    def _on_thinking(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._on_text(record, data, "thinking")

    def _on_tool_started(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        shape = str(data.get("shape") or "")
        shape = "command" if shape == "shell" else shape if shape in _SHAPES else "other"
        name = _words(data.get("name")) or "Tool"
        given = _input(shape, data.get("input"))
        entry = self._put(
            record, "tool", name=cut(name, TOOL_BYTES)[0], title=cut(_title(name, data), TOOL_BYTES)[0],
            shape=shape, state="running", input=_part_of(given), output=None, changes=None,
        )
        entry.whole["input"] = _kept(given)
        tool_id = str(data.get("tool_id") or "")
        entry.denied = tool_id in self._denied
        self._tools[tool_id] = entry

    def _on_tool_updated(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        entry = self._tools.get(str(data.get("tool_id") or ""))
        if entry is None:  # it began before what is held here
            return
        status = data.get("status")
        if status in ("running", "done", "failed", "denied"):
            entry.item["state"] = "denied" if status == "failed" and entry.denied else status
        if data.get("output") is not None:
            output = _words(data["output"])
            entry.item["output"] = _part_of(output)
            entry.whole["output"] = _kept(output)
        if data.get("diff"):
            entry.item["changes"] = _changes(data["diff"])
        entry.new = True
        self._touch(entry)

    def _on_request_opened(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        request = str(data.get("request_id") or "")
        self._cards[request] = self._put(record, "card", card=clean(request), title=cut(clean(title_of(data)), TOOL_BYTES)[0], outcome="open", by=None, note=None)

    def _on_request_closed(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        request, outcome = str(data.get("request_id") or ""), str(data.get("outcome") or "")
        if outcome == "denied":  # a tool whose request had the same id did not run
            self._denied.add(request)
            tool = self._tools.get(request)
            if tool is not None:
                tool.denied = True
                if tool.item["state"] == "failed":
                    tool.item["state"], tool.new = "denied", True
                    self._touch(tool)
        entry = self._cards.get(request)
        if entry is None:
            return
        note = data.get("note") or data.get("rule")
        entry.item.update(
            outcome=_OUTCOMES.get(outcome, "lost"),
            by={"operator": "you", "auto": "auto"}.get(str(data.get("by"))),
            note=cut(_words(note), TOOL_BYTES)[0] if note else None,
        )
        entry.new = True
        self._touch(entry)

    def _on_error(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        words = str(data.get("message") or "Unknown error")
        limit = data.get("limit")
        if not limit:
            self._notice(record, words, "error")
            return
        resets = _dict(limit).get("resets_at")  # a plan's limit is something to wait for, nothing that broke
        if isinstance(resets, (int, float)):
            words += f" It starts anew at {time.strftime('%d %b %H:%M', time.localtime(resets))}."
        self._notice(record, f"Plan limit: {words}")

    def _on_history_cleared(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        self._notice(record, "Context compacted" if data.get("how") == "compact" else "History cleared")

    def _on_turn_done(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        ended = data.get("ended")
        if ended in ("interrupted", "failed") and not data.get("limit"):
            self._notice(record, "Turn interrupted." if ended == "interrupted" else "Turn failed.", "plain" if ended == "interrupted" else "error")

    def _on_state(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        if data.get("state") in ("idle", "stopped", "failed"):
            self._done()

    def _on_helper_call(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        model = data.get("model_label") or data.get("model") or "A helper"
        asked = "was given work" if data.get("kind") == "work" else "was asked"
        self._notice(record, f"{model} {asked}, through {data.get('harness_label') or data.get('harness')}.\n{data.get('task') or ''}")

    def _helper_said(self, record: dict[str, Any], what: str, data: dict[str, Any]) -> None:
        words = "\n".join(str(part) for part in (data.get("reason"), data.get("text")) if part)
        self._notice(record, f"{what}: {data.get('outcome') or data.get('state') or 'ended'}\n{words}")

    def _on_helper_report(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._helper_said(record, "Report from a helper", data)

    def _on_helper_review(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._helper_said(record, f"Review by {data.get('model_label') or 'a second model'}", data)

    def _on_chat_offer(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        tasks = ", ".join(str(_dict(t).get("title") or _dict(t).get("key") or "") for t in data.get("tasks") or [])
        words = f"Offered a chat for: {tasks}\n{data.get('prompt') or ''}"
        self._offers[str(data.get("offer") or "")] = self._notice(record, words)

    def _on_chat_offer_state(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        entry = self._offers.get(str(data.get("offer") or data.get("sorting") or ""))
        if entry is None:
            return
        words = entry.whole["text"][0].partition("\nNow: ")[0] + f"\nNow: {data.get('state') or 'changed'}"
        entry.item["text"] = cut(words, TEXT_BYTES)[0]
        entry.whole["text"] = [_kept(words)]
        entry.new = True
        self._touch(entry)

    def _on_sorting_offer(self, record: dict[str, Any], data: dict[str, Any]) -> None:
        self._barrier()
        count = len(data.get("rows") or [])
        self._offers[str(data.get("sorting") or "")] = self._notice(record, f"Offered to sort {count} {'task' if count == 1 else 'tasks'} into folders.")

    _on_sorting_offer_state = _on_chat_offer_state

    def changes(self) -> tuple[list[dict], list[dict]]:
        """What is new or changed since the last call, as `items`, and what only grew, as `grow`."""
        items, grow = [], []
        for key in sorted(self._dirty):
            entry = self._dirty[key]
            if self._floor is not None and key < self._floor:
                continue  # no viewer has it, and an item that is not held would go to the end
            if entry.new or entry.item["kind"] not in _TEXTS:
                items.append(entry.shown())
            elif entry.points > entry.sent:
                grow.append({"id": entry.id, "at": entry.sent, "add": entry.shown()["text"][entry.sent :]})
            entry.new, entry.sent = False, entry.points
        self._dirty.clear()
        return items, grow

    def page(self, before: str | None = None) -> tuple[list[dict], str | None]:
        """The last items before the mark, or of all, and the mark for the ones before them."""
        end = len(self._entries)
        if before is not None:
            mark = place(before)
            while end and self._entries[end - 1].key >= mark:
                end -= 1
        start, size, page = end, 0, []
        while start and len(page) < PAGE_ITEMS:
            entry = self._entries[start - 1]
            item = entry.shown()
            if before is not None and "done" in item:
                item["done"] = True  # what follows it is on the newer page
            size += len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + 1
            if page and size > PAGE_BYTES:
                break
            page.append(item)
            entry.new, entry.sent = False, entry.points
            self._dirty.pop(entry.key, None)
            start -= 1
        if not page:
            return [], None
        oldest = self._entries[start].key
        self._floor = oldest if self._floor is None else min(oldest, self._floor)
        older = f"{oldest[0]}.{oldest[1]}" if start or self.more else None
        return page[::-1], older

    def hold(self, older: Items, before: str) -> None:
        """Take in the items before the mark from a page that was read further back, so that they change here too."""
        mark = place(before)
        read = [e for e in older._entries if e.key < mark]
        first = read[0].key if read else mark
        self._entries = [e for e in self._entries if e.key < first] + read + [e for e in self._entries if e.key >= mark]
        self._dirty = {key: entry for key, entry in self._dirty.items() if not first <= key < mark}  # as the page gave them
        for mine, theirs in ((self._tools, older._tools), (self._cards, older._cards), (self._offers, older._offers)):
            mine.update({name: entry for name, entry in theirs.items() if entry.key < mark})
        if older._floor is not None:
            self._floor = older._floor if self._floor is None else min(self._floor, older._floor)

    def whole(self, item: str, which: str) -> str | None:
        """The text of an item's part as it was before it was cut, up to a little over what `detail` gives."""
        entry = next((e for e in self._entries if e.id == item), None)
        if entry is None or which not in ("input", "output", "text"):
            return None
        found = entry.whole.get(which)
        return "".join(found) if isinstance(found, list) else found


def place(mark: str) -> tuple[int, int]:
    """The place a mark names. ValueError when it is none."""
    number, _, sub = str(mark).partition(".")
    return int(number), int(sub or 0)


def gather(back: Iterable[dict[str, Any]], before: str | None = None) -> tuple[list[dict[str, Any]], bool]:
    """The records a page needs, oldest first, from a log given newest first; and whether there are older ones.

    From the page's own part everything is taken, back to a record that no text goes on over, so that every item found
    begins where it does in the whole log. From what is newer than the mark only what can change an older item.
    """
    mark = None if before is None else place(before)[0] + (1 if place(before)[1] else 0)
    taken: list[dict[str, Any]] = []
    newer_texts: list[dict[str, Any]] = []  # fragments from beyond the mark, of texts that may have begun before it
    count = 0
    texts: set[tuple[str, str]] = set()
    more = False
    for record in back:
        kind, top = record.get("kind"), record.get("parent_id") is None
        barrier = kind in _BARRIERS and (top or kind in ("request_opened", "error"))
        if mark is not None and record["seq"] >= mark:
            if barrier:
                newer_texts.clear()
                if kind == "turn_done":
                    taken.append(record)
            elif kind in _TEXTS and top:
                newer_texts.append(record)
            elif kind in _UPDATES:
                taken.append(record)
            continue
        taken.extend(newer_texts)
        newer_texts.clear()
        taken.append(record)
        if kind in _TEXTS and top:
            key = (str(kind), str(_dict(record.get("data")).get("message_id") or record["seq"]))
            count += key not in texts
            texts.add(key)
        elif barrier or kind in ("helper_report", "helper_review"):
            if barrier:
                texts.clear()
            count += kind != "turn_done"
            if barrier and count > PAGE_ITEMS:
                more = record["seq"] > 1
                break
    taken.reverse()
    return taken, more


def of_item(back: Iterable[dict[str, Any]], number: int) -> list[dict[str, Any]]:
    """The records that the item begun by record `number` is made of, oldest first, from a log given newest first. Folded
    by themselves they give its whole text, so that nothing else of a long log is kept for `detail`."""

    def _until() -> Iterable[dict[str, Any]]:
        for record in back:
            if record["seq"] < number:
                return
            yield record

    # What may belong is noted by its place alone until the item's first record says what it is.
    later: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for record in _until():
        kind, data, top = record.get("kind"), _dict(record.get("data")), record.get("parent_id") is None
        if record["seq"] == number:
            break
        if kind in _BARRIERS and (top or kind in ("request_opened", "error")):
            for key in [k for k in later if k[0] in _TEXTS]:
                del later[key]  # no text goes on over this
            if kind == "tool_started":
                later.pop(("tool_updated", str(data.get("tool_id") or "")), None)  # the same id, used again
        elif kind in _TEXTS and top:
            other = "thinking" if kind == "text" else "text"
            for key in [k for k in later if k[0] == other]:
                del later[key]
            later.setdefault((kind, str(data.get("message_id") or "")), []).append(record)
        elif kind == "tool_updated":
            later.setdefault((kind, str(data.get("tool_id") or "")), []).append(record)
        elif kind in ("chat_offer_state", "sorting_offer_state"):
            later.setdefault(("offer_state", str(data.get("offer") or data.get("sorting") or "")), []).append(record)
    else:
        return []
    data = _dict(record.get("data"))
    if kind in _TEXTS:
        message = str(data.get("message_id") or "")
        key = (kind, message) if message else None
    elif kind == "tool_started":
        key = ("tool_updated", str(data.get("tool_id") or ""))
    elif kind in ("chat_offer", "sorting_offer"):
        key = ("offer_state", str(data.get("offer") or data.get("sorting") or ""))
    else:
        key = None
    return [record, *reversed(later.get(key, []) if key else [])]

