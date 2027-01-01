from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
from typing import Any

from bridge import system
from bridge.tasksource import SOURCES

VALID_OPENER_PRESETS = frozenset({"vscode", "notepad", "explorer", "system"})
FIRST_LINE = "Take {source} task {key}."  # of a prompt for a task from elsewhere
_ADDRESS = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._@:\[\]-]{0,254}")  # what ssh gets, so it can never be read as an option of ssh's


def _default_settings() -> dict[str, Any]:
    return {
        "hidden_commands": {"claude": [], "agy": []},
        "default_harness": "claude",
        "saved_folders": [],
        "backlog_order": [],  # the sections of the Backlog in the operator's own order, by their keys on the page; "" is General (ON-048)
        "backlog_view": "folders",  # "folders", or "order": as the last triage has put the tasks (ON-047)
        "file_openers": {
            "default": "vscode",
            "by_extension": {
                ".txt": "notepad",
                ".py": "vscode",
                ".md": "vscode",
            },
        },
        "show_statusline": True,
        "monthly_spend_cap": None,
        "model_aliases": {},
        "deck_look": "",  # the folder of a look for the deck (bridge/looks.py); "" is Bridge's own
        "new_chat_worker": None,  # who does the coding work in new Claude chats: {"harness", "model", "effort", "reviewer": {"model", "effort"} | None} (ON-039)
        "look_for_updates": False,  # ask `origin` and GitHub for a newer Bridge (bridge/updates.py)
        "other_computer": "",  # the ssh address of the one that usage is swapped with (bridge/share.py)
        # Where tasks come from besides Bridge (ON-047). `place` is the project new tasks land in, "" for the only one at the
        # top; those in `left_out` do not show (ON-048). The address and the key lie in a file of their own (bridge/tasksource.py).
        "task_source": {"on": False, "kind": "vikunja", "place": "", "left_out": [], "first_line": FIRST_LINE},
        "triage": {"harness": "", "folder": "", "model": "", "effort": "", "mode": ""},  # how the button "Triage" starts a chat; it asks the first time (ON-047)
    }


def data_dir() -> Path:
    override = os.environ.get("BRIDGE_DATA_DIR")
    return Path(override) if override else system.data_dir()


def _normalize_opener(value: Any, *, strict: bool) -> str | list[str] | None:
    if isinstance(value, str):
        v = value.strip().lower()
        if v in VALID_OPENER_PRESETS:
            return v
        if strict:
            raise ValueError(
                f"Invalid file opener preset {value!r}; expected one of {sorted(VALID_OPENER_PRESETS)}."
            )
        return None
    if isinstance(value, list) and len(value) >= 1 and all(isinstance(x, str) for x in value):
        if value[0].strip():
            return list(value)
    if strict:
        raise ValueError("Custom file opener must be a non-empty list of strings.")
    return None


def _normalize_ext(ext: Any, *, strict: bool) -> str | None:
    if not isinstance(ext, str):
        if strict:
            raise ValueError("File extension key must be a string.")
        return None
    cleaned = ext.strip().lower()
    if not cleaned:
        if strict:
            raise ValueError("File extension cannot be empty.")
        return None
    if not cleaned.startswith("."):
        cleaned = "." + cleaned
    if cleaned == "." or any(ch in cleaned for ch in ("/", "\\", "\x00", " ")):
        if strict:
            raise ValueError(f"Invalid file extension: {ext!r}")
        return None
    return cleaned


def _normalize_saved_folders(value: Any, *, strict: bool) -> list[dict[str, Any]] | None:
    if not isinstance(value, list):
        if strict:
            raise ValueError("saved_folders must be a list.")
        return None
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict):
            if strict:
                raise ValueError("Each saved_folders entry must be an object.")
            continue
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path.strip():
            if strict:
                raise ValueError("Each saved_folders entry must have a non-empty 'path'.")
            continue
        cleaned_path = raw_path.strip()
        collapsed = item.get("collapsed", False)
        if not isinstance(collapsed, bool):
            if strict:
                raise ValueError("saved_folders 'collapsed' must be a boolean.")
            collapsed = bool(collapsed)
        key = os.path.normcase(os.path.normpath(cleaned_path))
        if key in seen:
            continue
        seen.add(key)
        result.append({"path": cleaned_path, "collapsed": collapsed})
    return result


def _normalize_file_openers(
    value: Any,
    base: dict[str, Any],
    *,
    strict: bool,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        if strict:
            raise ValueError("file_openers must be an object.")
        return {
            "default": base["default"],
            "by_extension": dict(base["by_extension"]),
        }

    default_opener = base["default"]
    if "default" in value:
        norm = _normalize_opener(value["default"], strict=strict)
        if norm is not None:
            default_opener = norm

    by_ext = dict(base["by_extension"])
    if "by_extension" in value:
        raw_ext = value["by_extension"]
        if not isinstance(raw_ext, dict):
            if strict:
                raise ValueError("file_openers.by_extension must be an object.")
        else:
            new_ext: dict[str, str | list[str]] = {}
            for k, v in raw_ext.items():
                nk = _normalize_ext(k, strict=strict)
                nv = _normalize_opener(v, strict=strict)
                if nk is not None and nv is not None:
                    new_ext[nk] = nv
            by_ext = new_ext

    return {"default": default_opener, "by_extension": by_ext}


def _normalize_cap(value: Any, *, strict: bool) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        if strict:
            raise ValueError("monthly_spend_cap must be a positive number or null.")
        return None
    cap = float(value)
    if not math.isfinite(cap) or cap <= 0:
        if strict:
            raise ValueError("monthly_spend_cap must be a positive finite number.")
        return None
    return cap


def _normalize_model_aliases(value: Any, *, strict: bool) -> dict[str, str] | None:
    if not isinstance(value, dict):
        if strict:
            raise ValueError("model_aliases must be an object mapping model IDs to display names.")
        return None
    cleaned: dict[str, str] = {}
    for k, v in value.items():
        if not isinstance(k, str) or not isinstance(v, str):
            if strict:
                raise ValueError("model_aliases keys and values must be strings.")
            continue
        nk = k.strip()
        nv = v.strip()
        if not nk or not nv:
            if strict:
                raise ValueError("model_aliases keys and values must be non-empty strings.")
            continue
        cleaned[nk] = nv
    return cleaned


def _normalize_address(value: Any, *, strict: bool) -> str | None:
    address = value.strip() if isinstance(value, str) else None
    if address is not None and (not address or _ADDRESS.fullmatch(address)):
        return address
    if strict:
        raise ValueError("other_computer must be an address for ssh, such as name@computer, or empty.")
    return None


def _normalize_task_source(value: Any, base: dict[str, Any], *, strict: bool) -> dict[str, Any]:
    if not isinstance(value, dict):
        if strict:
            raise ValueError("task_source must be an object.")
        return dict(base)
    merged = dict(base)
    for name, wanted in (("on", bool), ("kind", str), ("place", str), ("first_line", str)):
        given = value.get(name, base[name])
        if isinstance(given, wanted):
            merged[name] = given.strip() if isinstance(given, str) else given
        elif strict:
            raise ValueError(f"task_source.{name} must be a {'boolean' if wanted is bool else 'string'}.")
    merged["left_out"] = list(base["left_out"])
    if "left_out" in value:
        given = value["left_out"]
        if strict and not (isinstance(given, list) and all(isinstance(key, str) for key in given)):
            raise ValueError("task_source.left_out must be a list of strings.")
        if isinstance(given, list):
            merged["left_out"] = list(dict.fromkeys(key.strip() for key in given if isinstance(key, str) and key.strip()))
    if merged["kind"] not in SOURCES:
        if strict:
            raise ValueError(f"Bridge knows no task source called {merged['kind']!r}.")
        merged.update(kind=base["kind"], on=False)
    if len(merged["first_line"]) > 500:
        if strict:
            raise ValueError("The first line of a prompt can have 500 characters at most.")
        merged["first_line"] = base["first_line"]
    merged["first_line"] = merged["first_line"] or FIRST_LINE
    return merged


def _normalize_triage(value: Any, base: dict[str, str], *, strict: bool) -> dict[str, str]:
    if not isinstance(value, dict):
        if strict:
            raise ValueError("triage must be an object.")
        return dict(base)
    merged = dict(base)
    for name in base:
        given = value.get(name, base[name])
        if isinstance(given, str):
            merged[name] = given.strip()
        elif strict:
            raise ValueError(f"triage.{name} must be a string.")
    return merged


def _named_model(value: Any, *keys: str) -> dict[str, Any] | None:
    """These names and an effort, or None when one of them is missing or something is no text."""
    given = value if isinstance(value, dict) else {}
    named = {key: given[key].strip() for key in keys if isinstance(given.get(key), str) and given[key].strip()}
    effort = given.get("effort")
    if len(named) < len(keys) or not (effort is None or isinstance(effort, str)):
        return None
    return {**named, "effort": (effort or "").strip() or None}


def _normalize_worker(value: Any, *, strict: bool) -> dict[str, Any] | None:
    if value is None:
        return None
    worker = _named_model(value, "harness", "model")
    if worker is None:
        if strict:
            raise ValueError("new_chat_worker must name a harness and a model, and may name an effort, or be null.")
        return None
    second = value.get("reviewer")
    reviewer = _named_model(second, "model")
    if reviewer is not None and reviewer["model"] == worker["model"]:
        reviewer = None
    if reviewer is None and second is not None and strict:
        raise ValueError("The reviewer of new_chat_worker must name another model, and may name an effort, or be null.")
    return {**worker, "reviewer": reviewer}


def _merge_settings(
    base: dict[str, Any],
    patch: dict[str, Any],
    *,
    strict: bool,
) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    merged["hidden_commands"] = {
        k: list(v) for k, v in base.get("hidden_commands", {}).items()
    }
    merged["saved_folders"] = [dict(f) for f in base.get("saved_folders", [])]
    fo = base.get("file_openers", {})
    merged["file_openers"] = {
        "default": fo.get("default", "vscode"),
        "by_extension": dict(fo.get("by_extension", {})),
    }
    merged["model_aliases"] = dict(base.get("model_aliases", {}))

    for key, value in patch.items():
        if key == "hidden_commands":
            if not isinstance(value, dict):
                if strict:
                    raise ValueError("hidden_commands must be an object.")
                continue
            hc = dict(merged["hidden_commands"])
            for harness, cmds in value.items():
                if not isinstance(cmds, list) or (strict and not all(isinstance(c, str) for c in cmds)):
                    if strict:
                        raise ValueError("hidden_commands entries must be lists of strings.")
                    continue
                hc[str(harness)] = [str(c) for c in cmds]
            merged["hidden_commands"] = hc
        elif key == "default_harness":
            if not isinstance(value, str) or not value.strip():
                if strict:
                    raise ValueError("default_harness must be a non-empty string.")
                continue
            merged["default_harness"] = value.strip()
        elif key == "saved_folders":
            folders = _normalize_saved_folders(value, strict=strict)
            if folders is not None:
                merged["saved_folders"] = folders
        elif key == "backlog_order":
            if strict and not (isinstance(value, list) and all(isinstance(section, str) for section in value)):
                raise ValueError("backlog_order must be a list of strings.")
            if isinstance(value, list):
                merged["backlog_order"] = list(dict.fromkeys(section for section in value if isinstance(section, str)))
        elif key == "backlog_view":
            if value in ("folders", "order"):
                merged["backlog_view"] = value
            elif strict:
                raise ValueError('backlog_view must be "folders" or "order".')
        elif key == "file_openers":
            merged["file_openers"] = _normalize_file_openers(
                value, merged["file_openers"], strict=strict
            )
        elif key == "show_statusline":
            if not isinstance(value, bool):
                if strict:
                    raise ValueError("show_statusline must be a boolean.")
                continue
            merged["show_statusline"] = value
        elif key == "monthly_spend_cap":
            merged["monthly_spend_cap"] = _normalize_cap(value, strict=strict)
        elif key == "model_aliases":
            aliases = _normalize_model_aliases(value, strict=strict)
            if aliases is not None:
                merged["model_aliases"] = aliases
        elif key == "deck_look":
            if not isinstance(value, str) or len(value) > 255:
                if strict:
                    raise ValueError("deck_look must be the name of a look's folder.")
                continue
            merged["deck_look"] = value
        elif key == "new_chat_worker":
            merged["new_chat_worker"] = _normalize_worker(value, strict=strict)
        elif key == "look_for_updates":
            if not isinstance(value, bool):
                if strict:
                    raise ValueError("look_for_updates must be a boolean.")
                continue
            merged["look_for_updates"] = value
        elif key == "other_computer":
            address = _normalize_address(value, strict=strict)
            if address is not None:
                merged["other_computer"] = address
        elif key == "task_source":
            merged["task_source"] = _normalize_task_source(value, merged["task_source"], strict=strict)
        elif key == "triage":
            merged["triage"] = _normalize_triage(value, merged["triage"], strict=strict)
        else:
            merged[key] = value
    return merged


def load_settings(data_dir: Path) -> dict[str, Any]:
    defaults = _default_settings()
    path = Path(data_dir) / "settings.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    return _merge_settings(defaults, raw, strict=False)


def save_settings(data_dir: Path, patch: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(patch, dict):
        raise ValueError("Settings patch must be an object.")
    root = Path(data_dir)
    current = load_settings(root)
    merged = _merge_settings(current, patch, strict=True)
    root.mkdir(parents=True, exist_ok=True)
    target = root / "settings.json"
    tmp = root / "settings.json.tmp"
    tmp.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return merged
