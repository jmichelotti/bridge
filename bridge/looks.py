"""Looks for the deck (ON-039): a folder with a description and pictures, in Bridge's own data folder.

A look holds no code. Bridge reads its description here and passes on only what it knows, with every number and every
picture checked. Nothing raises for a bad look: one sentence says what is wrong with it, and the deck keeps its own.
What a look can say is explained in ``docs/looks.md``.
"""
from __future__ import annotations

import json
import logging
import zlib
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DESCRIPTION = "look.json"
PICTURES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
MAX_PICTURE = 20 * 1024 * 1024
MAX_DESCRIPTION = 256 * 1024
MOST = 40  # areas, seats in one of them, and figures
WAYS = ("up", "down", "left", "right")
STATES = ("working", "needs_you", "done", "waiting", "failed", "stopped", "new")


class _Wrong(Exception):
    """What is wrong with a look, as a sentence for the operator."""


def list_looks(data_dir: Path) -> list[dict[str, str]]:
    """Every look there is: its folder's name, its title, and what is wrong with it, or ""."""
    found = []
    for folder in _folders(data_dir):
        look = read_look(data_dir, folder.name)
        bad = isinstance(look, str)
        found.append({"name": folder.name, "title": folder.name if bad else look["title"], "problem": look if bad else ""})
    return found


def read_look(data_dir: Path, name: str) -> dict[str, Any] | str:
    """The checked description of a look, or one sentence saying what is wrong."""
    folder = next((f for f in _folders(data_dir) if f.name == name), None)
    if folder is None:
        return f"There is no look in the folder {_short(name)}."
    try:
        return _clean(folder, _load(folder))
    except _Wrong as exc:
        return str(exc)
    except Exception:
        logger.exception("Reading the look %r failed", name)
        return "Bridge could not read its look.json."


def picture(data_dir: Path, name: str, file: str) -> Path | None:
    """The path of a picture a good look names. None for everything else."""
    look = read_look(data_dir, name)
    if isinstance(look, str):
        return None
    return Path(data_dir) / "looks" / name / file if file in _pictures(look) else None


def _pictures(look: dict[str, Any]) -> set[str]:
    return {look["picture"], *(f for figure in look["crew"].values() for f in (figure["picture"], figure["back"], *figure["states"].values()) if f)}


def _folders(data_dir: Path) -> list[Path]:
    try:
        return sorted((f for f in (Path(data_dir) / "looks").iterdir() if f.is_dir()), key=lambda f: f.name.lower())
    except OSError:
        return []


def _short(value: Any) -> str:
    text = " ".join(repr(value).split())
    return text if len(text) <= 60 else f"{text[:57]}…"


def _load(folder: Path) -> dict[str, Any]:
    path = folder / DESCRIPTION
    try:
        if path.stat().st_size > MAX_DESCRIPTION:
            raise _Wrong(f"Its {DESCRIPTION} is larger than {MAX_DESCRIPTION // 1024} KB.")
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise _Wrong(f"It has no {DESCRIPTION}.") from None
    except json.JSONDecodeError as exc:
        raise _Wrong(f"Its {DESCRIPTION} is not valid JSON: {exc.msg}, line {exc.lineno}.") from None
    except (OSError, ValueError, RecursionError):
        raise _Wrong(f"Its {DESCRIPTION} could not be read.") from None
    if not isinstance(raw, dict):
        raise _Wrong(f"Its {DESCRIPTION} must hold one object: {{ … }}.")
    return raw


def _clean(folder: Path, raw: dict[str, Any]) -> dict[str, Any]:
    title = raw.get("name")
    size = _pair(raw.get("size"), "`size`", (20_000, 20_000), low=50)
    crew_size = _number(raw.get("crew_size", min(size) / 10), "`crew_size`", 4, min(size))
    way = raw.get("figures_from", "above")
    if way not in ("above", "front"):
        raise _Wrong('`figures_from` must be "above" or "front".')
    areas = _list(raw.get("areas"), "`areas`")
    if not any(isinstance(a, dict) and a.get("seats") for a in areas) and all(isinstance(a, dict) for a in areas):
        raise _Wrong("`areas` must have at least one area with a seat.")
    look = {
        "name": folder.name,
        "title": title.strip()[:80] if isinstance(title, str) and title.strip() else folder.name,
        "picture": _picture(folder, raw.get("picture"), "`picture`"),
        "size": size,
        "dim": _number(raw.get("dim", 0), "`dim`", 0, 0.95),
        "crew_size": crew_size,
        "figures_from": way,
        "crew": _crew(folder, raw.get("crew", {})),
        "areas": [_area(a, f"area {n}", size, crew_size) for n, a in enumerate(areas, 1)],
        "table": _table(raw["table"], size, crew_size) if raw.get("table") is not None else None,
        "you": _you(raw.get("you", {"at": [size[0] / 2, size[1] * 0.86]}), size, crew_size),
    }
    files = [(f, (folder / f).stat()) for f in sorted({DESCRIPTION, *_pictures(look)})]
    look["version"] = f"{zlib.crc32(repr([(f, s.st_mtime_ns, s.st_size) for f, s in files]).encode()):08x}"  # another one when a file changed
    return look


def _number(value: Any, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise _Wrong(f"{what} must be a number from {low:g} to {high:g}.")
    return value


def _pair(value: Any, what: str, most: tuple[float, float] | list[float], low: float = 0) -> list[float]:
    if not isinstance(value, list) or len(value) != 2:
        raise _Wrong(f"{what} must be two numbers, such as [640, 480].")
    return [_number(v, what, low, high) for v, high in zip(value, most)]


def _list(value: Any, what: str) -> list[Any]:
    if not isinstance(value, list) or len(value) > MOST:
        raise _Wrong(f"{what} must be a list with at most {MOST} entries.")
    return value


def _within(value: float, high: float) -> float:
    return round(max(0, min(high, value)), 1)


def _picture(folder: Path, name: Any, what: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise _Wrong(f"{what} must be the name of a picture.")
    if any(c in name for c in '/\\:*?"<>|') or name.startswith("."):
        raise _Wrong(f"{what} must be the name of a picture in the look's own folder, not {_short(name)}.")
    if Path(name).suffix.lower() not in PICTURES:
        raise _Wrong(f"{_short(name)} is no picture Bridge can show. Use {', '.join(PICTURES)}.")
    path = folder / name
    try:
        if not path.is_file():
            raise _Wrong(f"The picture {_short(name)} is missing.")
        if path.resolve().parent != folder.resolve():
            raise _Wrong(f"The picture {_short(name)} is a link out of the look's folder.")
        if path.stat().st_size > MAX_PICTURE:
            raise _Wrong(f"The picture {_short(name)} is larger than 20 MB.")
    except (OSError, ValueError):
        raise _Wrong(f"The picture {_short(name)} could not be read.") from None
    return name


def _crew(folder: Path, raw: Any) -> dict[str, dict[str, Any]]:
    """The figures, by harness ("claude"), by the model's name on its plate ("GLM 5.3"), and "you"."""
    if not isinstance(raw, dict) or len(raw) > MOST:
        raise _Wrong(f"`crew` must be an object with at most {MOST} figures.")
    crew = {}
    for who, given in raw.items():
        what = f"The figure of {_short(who)} in `crew`"
        figure = {"picture": given} if isinstance(given, str) else given
        if not isinstance(figure, dict) or not isinstance(figure.get("states", {}), dict):
            raise _Wrong(f"{what} must be a picture's name, or an object with `picture`.")
        states = figure.get("states", {})
        unknown = next((s for s in states if s not in STATES), None)
        if unknown is not None:
            raise _Wrong(f"{what} has a picture for {_short(unknown)}, but the states are {', '.join(STATES)}.")
        crew[who.strip().lower()] = {
            "picture": _picture(folder, figure.get("picture"), what),
            "back": _picture(folder, figure["back"], what) if figure.get("back") is not None else None,
            "states": {state: _picture(folder, name, what) for state, name in states.items()},
        }
    return crew


def _seat(raw: Any, what: str, size: list[float], crew_size: float) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _Wrong(f"{what} must be an object with `at`.")
    at = _pair(raw.get("at"), f"`at` of {what}", size)
    works = raw.get("works", "up")
    if works not in WAYS:
        raise _Wrong(f"`works` of {what} must be one of {', '.join(WAYS)}.")
    below = [at[0], _within(at[1] + crew_size * 0.85, size[1])]
    return {"at": at, "works": works, "plate": _pair(raw.get("plate", below), f"`plate` of {what}", size)}


def _area(raw: Any, what: str, size: list[float], crew_size: float) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise _Wrong(f"In `areas`, {what} must be an object with `seats`.")
    seats = [_seat(s, f"seat {n} of {what}", size, crew_size) for n, s in enumerate(_list(raw.get("seats"), f"`seats` of {what}"), 1)]
    xs, ys = [s["at"][0] for s in seats] or [0], [s["at"][1] for s in seats] or [0]
    around = [min(xs) - crew_size, min(ys) - crew_size, max(xs) + crew_size, max(ys) + crew_size]
    box = raw.get("box", [_within(v, size[n % 2]) for n, v in enumerate(around)])
    if isinstance(box, list) and len(box) == 4:
        box = [_number(v, f"`box` of {what}", 0, size[n % 2]) for n, v in enumerate(box)]
    if not isinstance(box, list) or len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
        raise _Wrong(f"`box` of {what} must be four numbers: left, top, right, bottom.")
    corner = [_within(box[0] + crew_size / 8, size[0]), _within(box[1] + crew_size / 6, size[1])]
    return {"name": _pair(raw.get("name", corner), f"`name` of {what}", size), "box": box, "seats": seats}


def _table(raw: Any, size: list[float], crew_size: float) -> dict[str, Any]:
    seats = raw.get("seats") if isinstance(raw, dict) else None
    if not isinstance(seats, list) or len(seats) != 2:
        raise _Wrong("`table` must be an object with `at` and two `seats`: the chat's and its reviewer's.")
    return {"at": _pair(raw.get("at"), "`at` of the table", size), "seats": [_seat(s, f"seat {n} of the table", size, crew_size) for n, s in enumerate(seats, 1)]}


def _you(raw: Any, size: list[float], crew_size: float) -> dict[str, Any]:
    if not isinstance(raw, dict) or raw.get("faces", "up") not in WAYS:
        raise _Wrong(f"`you` must be an object with `at`, and `faces` one of {', '.join(WAYS)}.")
    seat = _seat({"at": raw.get("at"), **({"plate": raw["plate"]} if "plate" in raw else {})}, "you", size, crew_size)
    return {"at": seat["at"], "faces": raw.get("faces", "up"), "plate": seat["plate"]}
