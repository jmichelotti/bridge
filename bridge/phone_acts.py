"""What a phone may have Bridge do (docs/phone.md, "Acting"): signed acts, each taken once and then done.

This is the one place where something from outside makes Bridge act. An act is taken only when its signature, its
shape and its number are right, and the number is on the disk. When its turn comes, everything is looked at again,
and between that last look and the act itself nothing is awaited. In doubt it is refused and all stays as it was.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import traceback
import uuid
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bridge.about_tools import about
from bridge.adapter import AdapterError
from bridge.events import clean
from bridge.paths import load_settings
from bridge.phone_list import ask_more_of, folder_id, without_path
from bridge.session import _HELPER_BUSY, _HELPER_FIXED, Refused, Session

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ec import EllipticCurvePublicKey

    from bridge.manager import Manager
    from bridge.phone_record import PhoneRecord

logger = logging.getLogger(__name__)

# What `hello` names.
CAN = ["start", "send", "answer", "interrupt", "stop", "set", "notify", "queued", "rename"]
SETTLE_S = 3.0  # how long a tool has to say that a setting has changed
_WORDS_CHARS = 1000
_SIG_CHARS = 200  # a P-256 signature is under 100
_CLOSE_S = 5.0
_NUMBER = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


class Bad(Exception):
    def __init__(self, code: str, words: str) -> None:
        super().__init__(words)
        self.code, self.words = code, words


# ---- the fields of each act ----


def _text(value: Any) -> bool:
    return isinstance(value, str)


def _whole(value: Any) -> bool:
    return type(value) is int


def _object(value: Any) -> bool:
    return isinstance(value, dict)


def _texts_by_name(value: Any) -> bool:
    return isinstance(value, dict) and all(isinstance(v, str) for v in value.values())


def _flags(value: Any) -> bool:
    return isinstance(value, dict) and type(value.get("waiting")) is bool and type(value.get("finished")) is bool


def _parts(value: Any) -> bool:
    return isinstance(value, list) and all(
        isinstance(p, dict) and isinstance(p.get("kind"), str) and (p["kind"] != "text" or isinstance(p.get("text"), str)) for p in value
    )


def _cards(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(c, dict) and isinstance(c.get("id"), str) and isinstance(c.get("hash"), str) for c in value)


_CHAT = {"chat": _text, "incarnation": _whole}
_FIELDS: dict[str, dict[str, Callable[[Any], bool]]] = {
    "start": {
        "folder": _text,
        "tool": _text,
        "options": _texts_by_name,
        "ask_more": lambda v: v is None or type(v) is bool,
        "notify": _flags,
        "title": lambda v: v is None or isinstance(v, str),
        "parts": _parts,
    },
    "send": {**_CHAT, "parts": _parts, "cards": _cards},
    "answer": {**_CHAT, "card": _text, "hash": _text, "answer": _object},
    "interrupt": _CHAT,
    "stop": _CHAT,
    "set": {**_CHAT, "name": lambda v: v in ("model", "effort", "mode", "ask_more"), "from": lambda v: True, "to": lambda v: True},
    "notify": {**_CHAT, "from": _flags, "to": _flags},
    "queued": {**_CHAT, "number": _whole, "do": lambda v: v in ("send", "discard", "replace")},
    "rename": {**_CHAT, "title": _text},
}


def _has(args: dict[str, Any], fields: dict[str, Callable[[Any], bool]]) -> bool:
    return all(name in args and fits(args[name]) for name, fits in fields.items())


def _well_formed(act: str, args: dict[str, Any]) -> bool:
    if not _has(args, _FIELDS[act]):
        return False
    if act == "set":  # what `from` and `to` are depends on the setting
        if args["name"] == "ask_more":
            return (args["from"] is None or type(args["from"]) is bool) and type(args["to"]) is bool
        return (args["from"] is None or isinstance(args["from"], str)) and isinstance(args["to"], str)
    if act == "queued" and args["do"] == "replace":
        return _has(args, {"parts": _parts, "cards": _cards})
    return True


def _blocks(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if any(part["kind"] != "text" for part in parts):
        raise Refused("This Bridge takes text only from a phone.", "part_unknown")
    blocks = [{"type": "text", "text": part["text"]} for part in parts if part["text"].strip()]
    if not blocks:
        raise Refused("The message is empty.", "does_not_fit")
    return blocks


def _log(what: str, exc: BaseException) -> None:
    """Where it went wrong, without the error's words: they may repeat what the phone sent."""
    logger.error("%s went wrong: %s\n%s", what, type(exc).__name__, "".join(traceback.format_tb(exc.__traceback__)))


class Acts:
    def __init__(
        self,
        manager: Manager,
        record: PhoneRecord,
        keys: list[EllipticCurvePublicKey],
        run: str,
        settings: Path,  # Bridge's data folder, where settings.json is
        tell: Callable[[dict], None],
    ) -> None:
        self._manager, self.record, self._keys, self._run_id = manager, record, keys, run
        self._data_dir, self._tell = Path(settings), tell
        self._queues: defaultdict[str | None, asyncio.Lock] = defaultdict(asyncio.Lock)  # one a chat, and None for `start`
        self._tasks: set[asyncio.Task[None]] = set()
        self._closed = False

    # ---- taking ----

    async def act(self, signed: str, sig: str) -> dict[str, Any]:
        """Take an act: check it and write its number down. It is done afterwards. Raises Bad, and then nothing is."""
        if self._closed:
            raise Bad("internal", "Bridge is closing.")
        number, act, args = self._read(signed, sig)
        try:
            new = await asyncio.to_thread(self.record.take, number, act, None if act == "start" else args["chat"])
        except Exception as exc:
            _log(f"Writing down the act {act}, number {number},", exc)
            raise Bad("internal", "Bridge could not write that down, so it did nothing.") from None
        if not new:
            raise Bad("used_before", "This act has been taken before.")
        if not self._closed:
            task = asyncio.create_task(self._carry_out(number, act, args))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
        return {"taken": True}

    def _read(self, signed: Any, sig: Any) -> tuple[str, str, dict[str, Any]]:
        unsigned = Bad("bad_signature", "The signature does not fit.")
        if not isinstance(signed, str) or not isinstance(sig, str) or len(sig) > _SIG_CHARS:
            raise unsigned
        try:
            signature, data = base64.b64decode(sig, validate=True), signed.encode("utf-8")
        except ValueError:
            raise unsigned from None
        if base64.b64encode(signature).decode("ascii") != sig or not any(_signed_by(key, signature, data) for key in self._keys):
            raise unsigned
        no_act = Bad("bad_request", "That is no act.")
        try:
            # Half a surrogate pair can be written as an escape, so it shows only once the text is read.
            asked = json.loads(clean(json.dumps(json.loads(signed), ensure_ascii=False)))
        except (ValueError, RecursionError):
            raise no_act from None
        if not isinstance(asked, dict) or asked.get("op") != "bridge":
            raise no_act
        number, args = asked.get("action_id"), asked.get("args")
        if not isinstance(number, str) or not _NUMBER.fullmatch(number) or not isinstance(args, dict) or not isinstance(args.get("run"), str):
            raise no_act
        if args["run"] != self._run_id:
            raise Bad("other_run", "This act was signed for another run.")
        act = args.get("act")
        if not isinstance(act, str):
            raise no_act
        if act not in _FIELDS:
            raise Bad("unknown_op", "This Bridge does not take that act.")
        if not _well_formed(act, args):
            raise no_act
        return number, act, args

    # ---- doing ----

    async def close(self) -> None:
        """Nothing that waits is begun and what runs is given up. Both stay "taken", so they are unknown after the next start."""
        self._closed = True
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=_CLOSE_S)

    async def _carry_out(self, number: str, act: str, args: dict[str, Any]) -> None:
        async with self._queues[None if act == "start" else args["chat"]]:  # in the order they were taken
            if self._closed:
                return
            state, code, words, result = "done", None, None, None
            try:
                result = await getattr(self, f"_do_{act}")(args)
            except (Refused, AdapterError) as exc:
                state, code, words = "refused", getattr(exc, "code", "failed"), self._words(str(exc))
            except Exception as exc:
                _log(f"The act {act}, number {number},", exc)
                state, code, words = "refused", "failed", "Bridge could not do that. Look at the computer."
            if self._closed:
                return
            try:
                await asyncio.to_thread(self.record.end, number, state, code, words, result)
            except Exception as exc:
                _log(f"The end of the act {act}, number {number}, could not be written: writing it", exc)
            self._tell({"action_id": number, "state": state, "code": code, "words": words, "result": result})

    def _words(self, said: str) -> str:
        for session in self._manager.sessions():  # never a path
            said = without_path(said, session.folder)
        return clean(said)[:_WORDS_CHARS] or "That did not work."

    def _session(self, args: dict[str, Any]) -> Session:
        try:
            session = self._manager.get(args["chat"])
        except KeyError:
            raise Refused("That chat is not here any more.", "not_here") from None
        if args["incarnation"] != session.incarnation:
            raise Refused("This chat has been started anew since.", "stale")
        if session.helper is not None:
            if args["act"] == "set":
                raise Refused(_HELPER_FIXED)
            raise Refused(_HELPER_BUSY if session.helper.get("open") else "A phone does not act on a helper's chat.")
        return session

    async def _do_send(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        cards = args["cards"]
        session.check_cards(cards)  # before anything else happens
        blocks = _blocks(args["parts"])
        if session.state not in ("stopped", "failed"):
            return {"queued": not await session.send_from_phone(blocks, cards)}
        if session.queued_blocks is not None:
            raise Refused("Another message is waiting.", "queue_changed")
        try:
            await self._manager.resume(session.session_id)
            return {"queued": not await session.send_from_phone(blocks, cards)}
        except Exception as exc:
            raise self._kept(session.session_id, blocks, exc) from None

    def _kept(self, chat: str, blocks: list[dict[str, Any]], exc: Exception) -> Refused:
        """A chat did not start: its text, if there is one, goes into its message box, and this is the refusal to raise."""
        if isinstance(exc, (Refused, AdapterError)):
            why = str(exc)
        else:
            _log("Starting a chat for a phone", exc)
            why = "The chat did not start."
        if blocks and not self._manager.keep_in_box(chat, "\n".join(block["text"] for block in blocks)):
            why = f"{why[: _WORDS_CHARS - 100]} The message is still on your phone."
        return Refused(why)

    async def _do_answer(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        return {"outcome": await session.answer_card(args["incarnation"], args["card"], args["hash"], args["answer"])}

    async def _do_interrupt(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        if session.turn_id is None or session.state in ("stopped", "failed", "starting"):
            raise Refused("No turn is running.", "not_running")
        await session.interrupt(args["incarnation"])
        return {}

    async def _do_stop(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        if session.state == "stopped":
            raise Refused("This chat is not running.", "not_running")
        await self._manager.stop_chat(session.session_id)
        return {}

    async def _do_rename(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        if not args["title"].strip():
            raise Refused("A title cannot be empty.", "does_not_fit")
        return {"title": self._manager.rename(session.session_id, args["title"])}

    async def _do_notify(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        was, to = args["from"], args["to"]
        if (was["waiting"], was["finished"]) != (session.notify_waiting, session.notify_finished):
            raise Refused("The switches have changed since.", "value_changed")
        session.set_notify(to["waiting"], to["finished"])
        return {}

    async def _do_queued(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        if args["number"] != session.queue_number or session.queued_blocks is None:
            raise Refused("What is waiting has changed.", "queue_changed")
        if args["do"] == "send":
            await session.send_queued(args["incarnation"], cards_must_fit=True)
        elif args["do"] == "discard":
            await session.discard_queued(args["incarnation"])
        else:
            session.check_cards(args["cards"])
            await session.replace_queued(_blocks(args["parts"]), args["cards"])
        return {}

    # ---- settings ----

    def _option(self, tool: str, name: str) -> dict[str, Any] | None:
        return next((o for o in self._manager.cached_options(tool) or [] if o.get("name") == name), None)

    @staticmethod
    def _offered(option: dict[str, Any] | None, model: str | None) -> list[str]:
        if option is None:
            return []
        by_model = option.get("choices_by_model") or {}
        choices = by_model[model] if model in by_model else option.get("choices") or []
        return [str(c.get("value")) for c in choices]

    def _check_midchat(self, session: Session, name: str, value: str) -> None:
        option = self._option(session.harness, name)
        if value not in self._offered(option, session.options.get("model")) or option.get("midsession") is False:
            raise Refused("That is not offered for this chat.", "not_offered")

    async def _change(self, session: Session, incarnation: int, name: str, value: str) -> str | None:
        """Ask the tool for it, and give what it says then: it has a moment to say so."""
        await session.set_option(incarnation, name, value)
        loop = asyncio.get_running_loop()
        end = loop.time() + SETTLE_S
        while session.options.get(name) != value and loop.time() < end:
            await asyncio.sleep(0.05)
        return session.options.get(name)

    async def _do_set(self, args: dict[str, Any]) -> dict[str, Any]:
        session = self._session(args)
        name, was, to = args["name"], args["from"], args["to"]
        now = ask_more_of(self._manager, session) if name == "ask_more" else session.options.get(name) or None
        if was != now:
            raise Refused("The setting has changed since.", "value_changed")
        if name == "ask_more":
            return {"value": await self._set_ask_more(session, args["incarnation"], to)}
        self._check_midchat(session, name, to)
        value = await self._change(session, args["incarnation"], name, to)
        if value != to:
            raise Refused(f"The tool says it is {value}.")
        return {"value": value}

    async def _set_ask_more(self, session: Session, incarnation: int, to: bool) -> bool:
        """The tool's whole pair, or nothing of it."""
        pair = about(session.harness, self._manager.adapters.get(session.harness)).ask_more
        if pair is None:
            raise Refused("This tool has no such setting.", "not_offered")
        half = pair[1 if to else 0]
        mode, approval = half.get("mode"), half.get("approval")
        if mode is not None:
            self._check_midchat(session, "mode", mode)
        if session.state in ("stopped", "failed", "starting"):  # the approval alone would not notice
            raise Refused("This chat is not running.", "not_running")
        before = session.options.get("mode")
        try:
            if mode is not None and await self._change(session, incarnation, "mode", mode) != mode:
                raise Refused("The tool did not take the setting.")
            if approval is not None:
                await session.set_approval(incarnation, approval)
        except Exception:
            if before is not None and session.options.get("mode") != before:
                try:
                    await session.set_option(session.incarnation, "mode", before)
                except Exception as exc:
                    _log("Putting a chat's mode back", exc)
            raise
        return to

    # ---- start ----

    def _saved_folder(self, number: str) -> Path | None:
        """The saved folder with this id, if it is there."""
        for entry in load_settings(self._data_dir)["saved_folders"]:
            path = Path(entry["path"])
            if folder_id(path) == number and os.path.isdir(path):
                return path
        return None

    def _settings_for(self, tool: str, folder: Path, given: dict[str, str], ask_more: bool | None) -> tuple[dict[str, str], str | None]:
        """The options a new chat opens with, and the approval to set before its first message."""
        options = {name: option for name in ("model", "effort", "mode") if (option := self._option(tool, name)) is not None}
        refused = Refused("That is not offered for a new chat of this tool.", "not_offered")
        if set(given) - set(options):
            raise refused
        known = about(tool, self._manager.adapters[tool])
        new = self._manager.new_chat(folder)
        chosen: dict[str, str] = {}
        for name, option in options.items():  # the model first: what else is offered depends on it
            offered = self._offered(option, chosen.get("model"))
            if name in given:
                if given[name] not in offered:
                    raise refused
                chosen[name] = given[name]
                continue
            # What `tools` shows for a new chat.
            shown = known.usual_mode if name == "mode" and known.usual_mode in offered else option.get("value")
            last = new.get(name) if new["tool"] == tool else None
            value = next((v for v in (last, shown) if v is not None and str(v) in offered), None)
            if value is not None:
                chosen[name] = str(value)
        if ask_more is None:
            return chosen, None
        pair = known.ask_more
        if pair is None:
            raise Refused("This tool has no such setting.", "not_offered")
        if ask_more and "mode" in given and given["mode"] not in (pair[0].get("mode"), pair[1].get("mode")):
            raise Refused("This mode and asking more do not go together.", "does_not_fit")
        half = pair[1 if ask_more else 0]
        if (mode := half.get("mode")) is not None:
            if "mode" in options and mode not in self._offered(options["mode"], chosen.get("model")):
                raise refused
            chosen["mode"] = mode
        return chosen, half.get("approval")

    async def _do_start(self, args: dict[str, Any]) -> dict[str, Any]:
        folder = await asyncio.to_thread(self._saved_folder, args["folder"])  # a drive that is away takes its time
        if folder is None:
            raise Refused("That folder is not here.", "not_here")
        tool = args["tool"]
        if tool not in self._manager.adapters:
            raise Refused("That tool is not here.", "not_offered")
        options, approval = self._settings_for(tool, folder, args["options"], args["ask_more"])
        notify = args["notify"]["waiting"], args["notify"]["finished"]
        blocks = _blocks(args["parts"]) if args["parts"] else []  # without any the chat is made and nothing is sent
        chat = uuid.uuid4().hex[:12]  # made here, so that the text has a box even when the chat does not start
        try:
            session = await self._manager.create(folder, tool, options, title=args["title"], session_id=chat)
            session.set_notify(*notify)
            if approval is not None:
                await session.set_approval(session.incarnation, approval)
            if blocks:
                await session.send_from_phone(blocks, [])
        except Exception as exc:
            if not any(s.session_id == chat for s in self._manager.sessions()):
                raise
            failed = self._manager.get(chat)  # a chat that did not start has its settings too, for when it goes on
            failed.set_notify(*notify)
            if approval is not None:
                await failed.set_approval(failed.incarnation, approval)
            raise self._kept(chat, blocks, exc) from None
        return {"chat": chat}


def _signed_by(key: EllipticCurvePublicKey, signature: bytes, data: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    try:
        key.verify(signature, data, ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        return False
    return True
