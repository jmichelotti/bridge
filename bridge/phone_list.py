"""Folders, chats and tools in the contract's shapes (docs/phone.md, "The shapes"). No path leaves through here.

The list never fails for one chat: what cannot be told of it is null, and the log says why.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bridge.about_tools import about
from bridge.deck import one_line, say_step, wants
from bridge.events import clean
from bridge.manager import Manager
from bridge.paths import load_settings
from bridge.readiness import Readiness
from bridge.session import Session

logger = logging.getLogger(__name__)

_SAYS_CHARS = 200
_TOTALS_S = 60.0  # Codex's costs come from its own logs, which no record here tells of


def folder_id(path: Path | str) -> str:
    normal = os.path.normcase(os.path.abspath(path))
    return hashlib.sha256(normal.encode("utf-8", errors="surrogatepass")).hexdigest()[:16]


def without_path(said: str, folder: Path) -> str:
    """With the folder's name wherever its path stands: what goes to a phone holds no path."""
    path = str(folder)
    if len(path) <= 1:
        return said
    name = folder.name or "the folder"
    spellings = "|".join(re.escape(spelling) for spelling in (path, folder.as_posix()))
    any_case = os.path.normcase("A") != "A"  # as this system compares paths
    return re.sub(spellings, lambda _found: name, said, flags=re.IGNORECASE if any_case else 0)


def ask_more_of(manager: Manager, session: Session) -> bool | None:
    """Whether the chat asks more, or None where its tool has no such pair of settings."""
    pair = about(session.harness, manager.adapters.get(session.harness)).ask_more
    if pair is None:
        return None
    now = {"mode": session.options.get("mode"), "approval": session.approval}
    return all(now.get(name) == value for name, value in pair[1].items())


def _money(amount: float) -> str:
    return f"${amount:.4f}" if 0 < amount < 0.01 else f"${amount:.2f}"


def _tokens(count: int) -> str:
    return f"{round(count / 1000)}k" if count >= 1000 else str(count)


@dataclass(frozen=True)
class Disk:
    """What the list needs of the disk. A saved folder on a drive that is away can take many seconds to look at."""

    preset: str  # the settings' tool for a new chat
    saved: list[tuple[Path, bool]]  # the saved folders, and whether each is there


class PhoneList:
    def __init__(self, manager: Manager, data_dir: Path, readiness: Readiness | None = None) -> None:
        self._manager, self._data_dir, self._readiness = manager, Path(data_dir), readiness
        self._heard: dict[str, dict[str, Any]] = {}  # by chat: what it does, its last error, its context
        self._totals: dict[str, tuple[float, dict[str, Any]]] = {}
        self.disk: Disk | None = None  # the last look

    def look(self, *, folders: bool = True) -> Disk:
        """Look at the settings and the saved folders. It changes nothing here, so a thread can do it. Without `folders`
        none of them counts as there."""
        settings = load_settings(self._data_dir)
        saved = [Path(f["path"]) for f in settings["saved_folders"]]
        return Disk(str(settings.get("default_harness") or ""), [(path, folders and os.path.isdir(path)) for path in saved])

    def _disk(self) -> Disk:
        if self.disk is None:  # the door has looked before it asks
            self.disk = self.look()
        return self.disk

    # ---- what the records say that no session keeps ----

    def on_record(self, session: Session, record: dict[str, Any]) -> None:
        kind, data = record["kind"], record["data"]
        heard = self._heard.setdefault(session.session_id, {})
        if kind == "usage":
            self._totals.pop(session.session_id, None)
        elif kind == "context":
            heard["context"] = (data.get("used"), data.get("size"))
        elif kind == "error":
            heard["error"] = one_line(data.get("message"), _SAYS_CHARS)
        elif record.get("parent_id") is not None:
            return
        elif kind == "user_message":
            heard["doing"] = "Reading your message"
            heard.pop("error", None)
        elif kind == "tool_started":
            heard["doing"] = say_step(data)
        elif kind == "thinking":
            heard["doing"] = "Thinking"
        elif kind == "text":
            heard["doing"] = "Writing"

    # ---- tools ----

    def _ready(self, tool: str) -> tuple[str, str | None]:
        return self._readiness.of(tool) if self._readiness is not None else ("unknown", None)

    def _choice(self, tool: str, name: str, value: Any, model: str | None = None) -> dict[str, str] | None:
        if not value:
            return None
        option = next((o for o in self._manager.cached_options(tool) or [] if o.get("name") == name), {})
        choices = (option.get("choices_by_model") or {}).get(model) or option.get("choices") or []
        label = next((c.get("label") for c in choices if c.get("value") == value), None)
        return {"value": str(value), "label": str(label or value)}

    def _option(self, tool: str, option: dict[str, Any]) -> dict[str, Any]:
        known = about(tool, self._manager.adapters.get(tool))
        name = str(option.get("name"))

        def _choices(given: Any) -> list[dict[str, Any]]:
            return [
                {
                    "value": str(c.get("value")),
                    "label": str(c.get("label") or c.get("value")),
                    "note": (known.mode_notes.get(str(c.get("value"))) if name == "mode" else None) or c.get("note") or c.get("description") or None,
                }
                for c in given or []
            ]

        value = option.get("value")
        if name == "mode" and any(c.get("value") == known.usual_mode for c in option.get("choices") or []):
            value = known.usual_mode  # what a new chat gets
        by_model = option.get("choices_by_model")
        return {
            "name": name,
            "label": str(option.get("label") or name.capitalize()),
            "value": None if value is None else str(value),
            "midchat": option.get("midsession") is not False,
            "choices": _choices(option.get("choices")),
            "by_model": {str(model): _choices(c) for model, c in by_model.items()} if by_model else None,
        }

    def tool(self, name: str) -> dict[str, Any]:
        adapter = self._manager.adapters[name]
        known, caps = about(name, adapter), adapter.capabilities()
        state, says = self._ready(name)
        return {
            "id": name,
            "name": known.name,
            "short": known.short,
            "mark": known.mark,
            "costs": {"kind": known.costs, "words": known.costs_words},
            "ready": {"state": state, "says": says},
            # The contract takes no files yet.
            "can": {"deny_note": caps.deny_note, "pictures": caps.images, "files": False, "queue": known.queue},
            "options": [self._option(name, o) for o in self._manager.cached_options(name) or []],
            "ask_more": None if known.ask_more is None else {"off": dict(known.ask_more[0]), "on": dict(known.ask_more[1])},
        }

    def tools(self) -> dict[str, Any]:
        adapters = self._manager.adapters
        preset, last = self._disk().preset, self._manager.last_chats()
        return {
            "tools": [self.tool(name) for name in adapters],
            "new_chat": {f["id"]: self._manager.new_chat(path, preset=preset, last_chats=last) for f, path in self._folders() if f["saved"]},
            "default_tool": preset if preset in adapters else next(iter(adapters), None),
        }

    # ---- folders ----

    def _folders(self) -> list[tuple[dict[str, Any], Path]]:
        """In the sidebar's order: the saved ones, then those that only have chats, the latest first."""
        saved = self._disk().saved
        there = {folder_id(path): exists for path, exists in saved}
        others = sorted(
            (s for s in self._manager.sessions() if s.helper is None), key=lambda s: -(s.last_active_at or s.created_at or 0.0)
        )
        found: dict[str, tuple[Path, bool]] = {}
        for path in [p for p, _exists in saved] + [s.folder for s in others]:
            found.setdefault(folder_id(path), path)
        paths = {number: Path(os.path.abspath(path)) for number, path in found.items()}
        names = [p.name or str(p) for p in paths.values()]
        out = []
        for number, path in found.items():
            full = paths[number]
            name = full.name or str(full)
            out.append((
                {
                    "id": number,
                    "name": clean(name),
                    "under": clean(full.parent.name) or None if names.count(name) > 1 else None,
                    "saved": there.get(number, False),
                },
                path,
            ))
        return out

    def folders(self) -> list[dict[str, Any]]:
        return [folder for folder, _path in self._folders()]

    # ---- chats ----

    def _says(self, session: Session) -> str | None:
        heard = self._heard.get(session.session_id, {})
        state, said = session.state, None
        if state in ("starting", "working") and self._ready(session.harness)[0] == "loading":
            said = self._ready(session.harness)[1]
        elif state == "starting":
            said = "Starting."
        elif state == "working":
            activity = session.activity or {}
            said = activity.get("description") or ("Compacting context" if activity.get("status") == "compacting" else None)
            said = said or heard.get("doing") or "Working"
        elif state == "waiting":
            cards = session.open_cards()
            said = wants(cards[0]) if cards else "Waiting for your input"
        elif state == "failed":
            said = heard.get("error")
        if not said:
            return None
        return clean(one_line(without_path(str(said), session.folder), _SAYS_CHARS))

    def _cost(self, session: Session) -> str | None:
        known = about(session.harness, self._manager.adapters.get(session.harness))
        if known.costs == "nothing":
            return known.costs_words
        then, totals = self._totals.get(session.session_id, (-_TOTALS_S, {}))
        if time.monotonic() - then >= _TOTALS_S:
            totals = self._manager.totals(session)
            self._totals[session.session_id] = time.monotonic(), totals
        # The same sums as the window: where there is one of plan use, it is that.
        amount = totals["quota_dollars"] if "quota_dollars" in totals else totals.get("dollars")
        unknown = totals.get("unknown_turns") or 0
        if amount is None or not totals.get("turns") or (unknown and not amount):
            return None
        said = _money(amount) + {"plan": " of plan use", "allowance": " of the monthly allowance"}.get(known.costs, "")
        return f"{said}, and {unknown} of unknown cost" if unknown else said

    def _more(self, session: Session) -> list[dict[str, str]]:
        facts = []
        used, size = self._heard.get(session.session_id, {}).get("context") or (None, None)
        if isinstance(used, int) and isinstance(size, int) and size > 0:
            facts.append({"label": "Context", "text": f"{_tokens(used)} of {_tokens(size)}"})
        if session.worker:
            worker = session.worker
            said = ", ".join(str(x) for x in (worker.get("model_label") or worker.get("model"), worker.get("effort")) if x)
            if reviewer := worker.get("reviewer"):
                said += f", reviewed by {reviewer.get('model_label') or reviewer.get('model')}"
            facts.append({"label": "Coding work", "text": clean(said)})
        if session.blueprint:
            facts.append({"label": "Agent", "text": clean(str(session.blueprint.get("title") or session.blueprint.get("id") or ""))})
        return [fact for fact in facts if fact["text"]]

    def _model(self, session: Session) -> dict[str, str] | None:
        return self._choice(session.harness, "model", session.options.get("model"))

    def _helper(self, session: Session) -> dict[str, Any]:
        return {
            "chat": session.session_id,
            "tool": session.harness,
            "model": _safe(session, "model", lambda: self._model(session)),
            "state": session.state,
            "says": _safe(session, "says", lambda: self._says(session)),
        }

    def chat(self, session: Session, helpers: list[Session] | None = None) -> dict[str, Any]:
        def _try(name: str, ask: Callable[[], Any], otherwise: Any = None) -> Any:
            return _safe(session, name, ask, otherwise)

        if helpers is None:
            helpers = self._helpers().get(session.session_id, [])
        model = session.options.get("model")
        since = session.state_since if session.state in ("starting", "working", "waiting", "failed") else None
        last = session.last_active_at or session.created_at
        return {
            "id": session.session_id,
            "folder": _try("folder", lambda: folder_id(session.folder)),
            "title": _try("title", lambda: clean(str(session.title))),
            "tool": session.harness,
            "model": _try("model", lambda: self._model(session)),
            "effort": _try("effort", lambda: self._choice(session.harness, "effort", session.options.get("effort"), model)),
            "mode": _try("mode", lambda: self._choice(session.harness, "mode", session.options.get("mode"))),
            "ask_more": _try("ask_more", lambda: ask_more_of(self._manager, session)),
            "state": session.state,
            "says": _try("says", lambda: self._says(session)),
            "since": _try("since", lambda: None if since is None else int(since)),
            "last": _try("last", lambda: None if last is None else int(last)),
            "unseen": session.last_turn if session.unseen_done else None,
            "incarnation": session.incarnation,
            "cost": _try("cost", lambda: self._cost(session)),
            "branch": _try("branch", lambda: self._manager.branch(session.folder)),
            "cards": _try("cards", lambda: [str(c["request_id"]) for c in session.open_cards()], []),
            "helpers": _try("helpers", lambda: [self._helper(h) for h in helpers], []),
            "notify": {"waiting": session.notify_waiting, "finished": session.notify_finished},
            "more": _try("more", lambda: self._more(session), []),
        }

    def _helpers(self) -> dict[str, list[Session]]:
        found: dict[str, list[Session]] = {}
        for session in self._manager.sessions():
            if session.helper is not None:
                found.setdefault(str(session.helper.get("lead")), []).append(session)
        return found

    def chats(self) -> list[dict[str, Any]]:
        helpers = self._helpers()
        own = [s for s in self._manager.sessions() if s.helper is None]
        own.sort(key=lambda s: -(s.last_active_at or s.created_at or 0.0))
        return [self.chat(s, helpers.get(s.session_id, [])) for s in own]


def _safe(session: Session, name: str, ask: Callable[[], Any], otherwise: Any = None) -> Any:
    try:
        return ask()
    except Exception:
        logger.warning("Bridge cannot tell a phone the %s of chat %s", name, session.session_id, exc_info=True)
        return otherwise
