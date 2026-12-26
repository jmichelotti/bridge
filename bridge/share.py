"""The usage of two computers, counted together (ON-044).

Each computer counts for itself and tells the other: this month's and today's sums, and the turns of its ledger of the last 31 days.
No prompts, titles or numbers of chats, no accounts and no keys. One of them asks, over ssh, sends its own figures along and gets the
others back, so one connection serves both. The figures of the other one lie beside Bridge's own data, its turns in the ledger with
the number of that computer, so a new name or a second answer counts nothing twice.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import secrets
import shutil
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from bridge import programs
from bridge.ledger import Ledger
from bridge.usage import SUMS, Counter, sums

logger = logging.getLogger(__name__)

VERSION = 1  # of what is swapped
DAYS = 31
MOST = 20_000_000  # characters that one computer may send
PATIENCE_S = 30.0  # for the other computer
COMMAND = "~/.local/share/bridge/usage-share"  # `system_linux.leave_command` writes it
_ABOUT_ITSELF, _OTHERS = "computer.json", "computers.json"
_TURN = ("number", "ts", "harness", "model", "effort", "folder", "input", "output", "cache_read", "cache_write", "thinking", "dollars", "dollars_source")
_COUNTS = _TURN[6:11]
_SOURCES = frozenset({"reported", "estimated", "subscription", "unknown"})


class NotUnderstood(Exception):
    """Why the figures of another computer were left alone, in words for the operator."""


class NotReached(Exception):
    """Why the other computer gave no answer, in the same way."""


def _month(now: datetime) -> str:
    return f"{now:%Y-%m}"


def _today(now: datetime) -> str:
    return f"{now:%Y-%m-%d}"


# ---- what this computer says ----


def _number_of_this_computer(data_dir: Path) -> str:
    """A number by chance, made once: names of computers change, and two can have the same."""
    path = Path(data_dir) / _ABOUT_ITSELF
    for _ in range(2):
        try:
            number = json.loads(path.read_text(encoding="utf-8"))["id"]
            if isinstance(number, str) and re.fullmatch(r"[0-9a-f]{32}", number):
                return number
            path.unlink()
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError):
            path.unlink(missing_ok=True)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("x", encoding="utf-8") as file:
                json.dump({"id": secrets.token_hex(16)}, file)
        except FileExistsError:
            pass  # another Bridge has just done it
    return json.loads(path.read_text(encoding="utf-8"))["id"]


async def own(counter: Counter, ledger: Ledger, data_dir: Path, now: datetime | None = None) -> dict[str, Any]:
    """This computer's figures. ``now`` is a moment by its clock and in its time zone."""
    now = datetime.now() if now is None else now
    counted = await counter.summary(now)
    turns = []
    for row in ledger.own_turns((now - timedelta(days=DAYS)).timestamp()):
        row = {**row, **{name: row[name] if _is_amount(row[name]) else None for name in _COUNTS}}
        turns.append([row[name] for name in _TURN])
    return {
        "version": VERSION,
        "computer": _number_of_this_computer(data_dir),
        "name": (socket.gethostname().split(".")[0] or "another computer")[:60],
        "at": now.timestamp(),
        "month": _month(now),
        "today": _today(now),
        "month_by_harness": {name: sums(total) for name, total in counted["month_by_harness"].items()},
        "month_total": sums(counted["month"]),
        "today_total": sums(counted["today"]),
        "turns": turns,
    }


async def answer(counter: Counter, ledger: Ledger, data_dir: Path, given: str) -> dict[str, Any]:
    """What the computer that asks gets: this one's figures. It may have sent its own along, and why they were not taken is
    in ``refused``."""
    refused = {}
    if given.strip():
        try:
            take(ledger, data_dir, read(given))
        except NotUnderstood as exc:
            refused = {"refused": str(exc)}
    return {**await own(counter, ledger, data_dir), **refused}


# ---- what the other one says ----


def read(text: str) -> dict[str, Any]:
    """The figures in what came over the line: its last line. What a login shell says before that is passed over."""
    if len(text) > MOST:
        raise NotUnderstood("The other computer sent too much.")
    for line in reversed(text.splitlines()):
        if line.startswith("{"):
            try:
                figures = json.loads(line)
            except ValueError:
                break
            if isinstance(figures, dict):
                return figures
    raise NotUnderstood("The other computer sent something that this Bridge does not understand.")


def _is_amount(value: Any) -> bool:
    return value is None or isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _is_text(value: Any, most: int) -> bool:
    return isinstance(value, str) and len(value) <= most


def _is_total(total: Any) -> bool:
    return isinstance(total, dict) and set(total) <= set(SUMS) and all(map(_is_amount, total.values())) and {"unknown_turns", "turns"} <= {name for name, n in total.items() if n is not None}


def _is_harness(name: Any) -> bool:
    return isinstance(name, str) and re.fullmatch(r"[a-z0-9_-]{1,40}", name) is not None


def _is_turn(turn: Any) -> bool:
    if not isinstance(turn, list) or len(turn) != len(_TURN):
        return False
    row = dict(zip(_TURN, turn))
    return (
        all(isinstance(row[name], (int, float)) and _is_amount(row[name]) for name in ("number", "ts"))
        and isinstance(row["number"], int)
        and _is_harness(row["harness"])
        and _is_text(row["model"], 500)
        and (row["effort"] is None or _is_text(row["effort"], 100))
        and _is_text(row["folder"], 5000)
        and all(_is_amount(row[name]) for name in (*_COUNTS, "dollars"))
        and row["dollars_source"] in _SOURCES
    )


def _are_figures(figures: dict[str, Any]) -> bool:
    turns, by_harness = figures.get("turns"), figures.get("month_by_harness")
    return (
        isinstance(figures.get("computer"), str)
        and re.fullmatch(r"[0-9a-f]{32}", figures["computer"]) is not None
        and _is_text(figures.get("name"), 100)
        and figures.get("at") is not None
        and _is_amount(figures["at"])
        and isinstance(figures.get("month"), str)
        and re.fullmatch(r"\d{4}-\d\d", figures["month"]) is not None
        and isinstance(figures.get("today"), str)
        and re.fullmatch(r"\d{4}-\d\d-\d\d", figures["today"]) is not None
        and isinstance(by_harness, dict)
        and all(_is_harness(name) and _is_total(total) for name, total in by_harness.items())
        and _is_total(figures.get("month_total"))
        and _is_total(figures.get("today_total"))
        and isinstance(turns, list)
        and all(map(_is_turn, turns))
        and len({turn[0] for turn in turns}) == len(turns)
    )


def take(ledger: Ledger, data_dir: Path, figures: dict[str, Any], now: datetime | None = None) -> bool:
    """Keep the other computer's figures in the place of its last ones. True when they say something else than those. Raises
    `NotUnderstood`, and then nothing is kept."""
    now = datetime.now() if now is None else now
    version, name = figures.get("version"), figures.get("name")
    who = name if _is_text(name, 100) and name else "The other computer"
    if isinstance(version, int) and version > VERSION:
        raise NotUnderstood(f"{who} has a newer Bridge. Update the one on this computer.")
    if isinstance(version, int) and version < VERSION:
        raise NotUnderstood(f"{who} has an older Bridge. Update that one.")
    if version != VERSION or not _are_figures(figures):
        raise NotUnderstood("The other computer sent something that this Bridge does not understand.")
    if figures["computer"] == _number_of_this_computer(data_dir):
        raise NotUnderstood("That is the address of this computer itself.")
    since = figures["at"] - DAYS * 86400
    changed = ledger.take_turns(figures["computer"], [dict(zip(_TURN, turn)) for turn in figures["turns"] if turn[1] >= since], since)
    # One of the same name with another number is the same computer, whose data folder was made anew.
    known = {number: entry for number, entry in _kept(data_dir).items() if number == figures["computer"] or entry["name"] != figures["name"]}
    before = known.get(figures["computer"], {})
    entry = {key: figures[key] for key in ("name", "month", "today", "month_by_harness", "month_total", "today_total")}
    known[figures["computer"]] = {**entry, "at": now.timestamp()}  # when it came, by the clock that the operator looks at
    _keep(data_dir, known)
    return changed > 0 or any(before.get(key) != value for key, value in entry.items())


def _kept(data_dir: Path) -> dict[str, dict[str, Any]]:
    try:
        known = json.loads((Path(data_dir) / _OTHERS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(known, dict):
        return {}
    return {number: entry for number, entry in known.items() if isinstance(entry, dict) and _are_figures({**entry, "computer": number, "turns": []})}


def _keep(data_dir: Path, known: dict[str, dict[str, Any]]) -> None:
    path = Path(data_dir) / _OTHERS
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(f"{_OTHERS}.{os.getpid()}.tmp")
    new.write_text(json.dumps(known, indent=1), encoding="utf-8")
    os.replace(new, path)


def others(data_dir: Path, now: datetime | None = None) -> list[dict[str, Any]]:
    """The other computers, each with its last figures. What is not of this day or month by now is left out."""
    now = datetime.now() if now is None else now
    return [
        {
            "id": number,
            "name": entry["name"],
            "at": entry["at"],
            "today": entry["today_total"] if entry["today"] == _today(now) else None,
            "month": entry["month_total"] if entry["month"] == _month(now) else None,
            "month_by_harness": _months(entry, now) if entry["month"] == _month(now) else {},
        }
        for number, entry in _kept(data_dir).items()
    ]


def _months(entry: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Claude's month is one of UTC (`usage.Counter`): it begins hours before the others' or after them. Until the other computer
    has told of the new one, nobody knows it, which is None and not nothing."""
    then, by_now = (f"{datetime.fromtimestamp(at, timezone.utc):%Y-%m}" for at in (entry["at"], now.timestamp()))
    return entry["month_by_harness"] if then == by_now else {**entry["month_by_harness"], "claude": None}


def forget(data_dir: Path) -> None:
    """The operator has taken the address out: from now on this computer counts alone. The turns stay in the ledger, unseen."""
    (Path(data_dir) / _OTHERS).unlink(missing_ok=True)


# ---- the swap ----


@dataclass(frozen=True)
class State:
    kind: str  # "off": there is no address; "ok"; or "failed"
    said: str = ""
    at: float = 0.0


async def run_ssh(address: str, text: str) -> str:
    """Send this to the other computer and get its answer. It signs in with the operator's own key and never asks for anything."""
    options = ["-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ClearAllForwardings=yes"]
    try:
        done = await programs.run([shutil.which("ssh") or "ssh", *options, "--", address, COMMAND], PATIENCE_S, given=text)
    except TimeoutError:
        raise NotReached(f"{address} gave no answer within {PATIENCE_S:.0f} seconds.") from None
    except OSError:
        raise NotReached("ssh was not found on this computer.") from None
    if done.code == 0:
        return done.said
    if done.code in (126, 127):
        raise NotReached(f"There is no Bridge on {address} that could answer. Open it there once, and it leaves what is needed.")
    lines = [line.strip() for line in done.complained.splitlines() if line.strip()]
    if done.code == 255:  # ssh itself
        why = lines[-1].removeprefix("ssh: ").rstrip(".") if lines else "no reason was given"
        raise NotReached(f"{address} could not be reached: {why}. Try it in a terminal: ssh {address}")
    raise NotReached(f"Bridge on {address} gave no figures: {lines[-1] if lines else f'exit code {done.code}'}")


class Swap:
    """Asks the other computer for its figures and gives it this one's. ``address`` tells where it is, "" when there is none."""

    def __init__(self, counter: Counter, ledger: Ledger, data_dir: Path, address: Callable[[], str], run: Callable[[str, str], Awaitable[str]] | None = None) -> None:
        self._counter, self._ledger, self._data_dir, self._address, self._run = counter, ledger, Path(data_dir), address, run
        self._going: asyncio.Task[State] | None = None
        self.state = State("off")

    async def now(self) -> State:
        """Whoever asks while a swap is going on gets the outcome of that one."""
        if self._going is None or self._going.done():
            self._going = asyncio.create_task(self._swap())
        return await asyncio.shield(self._going)

    async def close(self) -> None:
        if self._going is not None:
            self._going.cancel()
            await asyncio.gather(self._going, return_exceptions=True)

    async def _swap(self) -> State:
        """A wrong address can take half a minute to fail. If it was corrected or taken out by then, what came of it is of no
        interest, and the one that is there now is asked."""
        while True:
            address = self._address()
            state = await self._ask(address) if address else State("off")
            if self._address() == address:
                self.state = state
                return state

    async def _ask(self, address: str) -> State:
        try:
            figures = json.dumps(await own(self._counter, self._ledger, self._data_dir))
            theirs = read(await (self._run or run_ssh)(address, figures))
            if self._address() != address:
                return State("off")
            await asyncio.to_thread(take, self._ledger, self._data_dir, theirs)
            refused = theirs.get("refused")
            if refused:
                raise NotUnderstood(f"{theirs['name']} did not take this computer's figures: {str(refused)[:300]}")
            return State("ok", f"Counted together with {theirs['name']}.", time.time())
        except (NotReached, NotUnderstood) as exc:
            return State("failed", str(exc), time.time())
        except Exception as exc:
            logger.exception("Swapping usage with another computer failed")
            return State("failed", f"The usage of the other computer could not be read: {exc}", time.time())
