from __future__ import annotations

import json
import os
import re
import shutil
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bridge import system
from bridge.metadata_query import is_metadata_query

_DEFAULT_RULES_FILE = Path(__file__).with_name("rules_default.json")

_DELETE_CMDS = frozenset({"rm", "del", "erase", "rmdir", "rd", "remove-item", "ri"})
_SLASH_FLAG_CMDS = frozenset({"del", "erase", "rmdir", "rd"})
_PLAIN_DASH_FLAG = re.compile(r"^-[A-Za-z]+$")
_PLAIN_SLASH_FLAG = re.compile(r"^/[A-Za-z]$")
_NAMED_ARG = re.compile(r"^-[A-Za-z]+[:=](.*)$")
_SUSPECT_DELETE_TOKENS = ("$", "%", "~", "..", "*", "?")
_FORBIDDEN_UNSANDBOXED = ("|", ">", "<", "`", "$(")

_LOOKALIKE_SEPARATORS = frozenset(
    {
        "\u037e",  # Greek question mark (looks like ;)
        "\uff1b",  # Fullwidth semicolon
        "\uff06",  # Fullwidth ampersand
        "\uff5c",  # Fullwidth vertical line
        "\ufe14",  # Presentation form for vertical semicolon
        "\ufe54",  # Small semicolon
        "\ufe60",  # Small ampersand
        "\u00a6",  # Broken bar
        "\u01c0",  # Latin letter dental click
        "\u2223",  # Divides
        "\u2016",  # Double vertical line
        "\u2758",  # Light vertical bar
        "\u2502",  # Box drawings light vertical
        "\u2503",  # Box drawings heavy vertical
        "\u2551",  # Box drawings double vertical
        "\u0085",  # Next line
        "\u2028",  # Line separator
        "\u2029",  # Paragraph separator
    }
)


@dataclass(frozen=True)
class Rules:
    ask: tuple[str, ...]
    unsandboxed: tuple[str, ...]
    # Whole-line patterns, matched against the entire command line before any other check.
    # For closed forms whose line breaks, pipes or quoted text are data, not commands (a
    # clipboard here-string, a read-only WMI query); a pattern must refuse anything after them.
    unsandboxed_line: tuple[str, ...] = ()
    # Extra folders where edits are allowed from any session (besides the session folder).
    write_dirs: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    allow: bool
    rule: str


def _ensure_rules_file(path: Path) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_DEFAULT_RULES_FILE, path)


def load_rules(path: Path) -> Rules:
    _ensure_rules_file(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    ask = tuple(str(p) for p in raw.get("ask", []))
    unsandboxed = tuple(str(p) for p in raw.get("unsandboxed", []))
    unsandboxed_line = tuple(str(p) for p in raw.get("unsandboxed_line", []))
    write_dirs = tuple(str(p) for p in raw.get("write_dirs", []))
    return Rules(ask=ask, unsandboxed=unsandboxed, unsandboxed_line=unsandboxed_line, write_dirs=write_dirs)


def add_unsandboxed(path: Path, command_line: str) -> None:
    _ensure_rules_file(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    pattern = f"^{re.escape(command_line.strip())}$"
    existing = list(raw.get("unsandboxed", []))
    if pattern not in existing:
        existing.append(pattern)
    raw["unsandboxed"] = existing
    path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")


def _has_unsafe_char(text: str) -> bool:
    for ch in text:
        if ch in ("\n", "\r", "\x0b", "\x0c", "\x00", "`"):
            return True
        if ch in _LOOKALIKE_SEPARATORS:
            return True
        if ord(ch) > 127:
            norm = unicodedata.normalize("NFKC", ch)
            if any(sep in norm for sep in (";", "&", "|", "`", "\n", "\r")):
                return True
    return False


def split_parts(command_line: str) -> list[str] | None:
    if not isinstance(command_line, str) or not command_line.strip():
        return None
    if _has_unsafe_char(command_line):
        return None

    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    i = 0
    n = len(command_line)

    while i < n:
        ch = command_line[i]
        if quote is not None:
            if quote == '"' and ch == "\\" and i + 1 < n and command_line[i + 1] == '"':
                buf.append(ch)
                buf.append('"')
                i += 2
                continue
            buf.append(ch)
            if ch == quote:
                quote = None
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
            i += 1
            continue

        if ch == ";":
            seg = "".join(buf).strip()
            if not seg:
                return None
            parts.append(seg)
            buf = []
            i += 1
            continue

        if ch in ("&", "|") and i + 1 < n and command_line[i + 1] == ch:
            seg = "".join(buf).strip()
            if not seg:
                return None
            parts.append(seg)
            buf = []
            i += 2
            continue

        buf.append(ch)
        i += 1

    if quote is not None:
        return None

    tail = "".join(buf).strip()
    if not tail:
        return None
    parts.append(tail)
    return parts


def tokens(part: str) -> list[str] | None:
    if not isinstance(part, str):
        return None
    result: list[str] = []
    buf: list[str] = []
    in_token = False
    quote: str | None = None
    i = 0
    n = len(part)

    while i < n:
        ch = part[i]
        if quote is not None:
            if quote == '"' and ch == "\\" and i + 1 < n and part[i + 1] == '"':
                buf.append('"')
                i += 2
                continue
            if ch == quote:
                quote = None
            else:
                buf.append(ch)
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            in_token = True
            i += 1
            continue

        if ch.isspace():
            if in_token:
                result.append("".join(buf))
                buf = []
                in_token = False
            i += 1
            continue

        buf.append(ch)
        in_token = True
        i += 1

    if quote is not None:
        return None
    if in_token:
        result.append("".join(buf))
    return result


def _is_within(child: Path, parent: Path) -> bool:
    child_norm = Path(os.path.normcase(str(child)))
    parent_norm = Path(os.path.normcase(str(parent)))
    return child_norm.is_relative_to(parent_norm)


def _is_unc(raw: str) -> bool:
    return raw.startswith("\\\\") or raw.startswith("//")


def _resolve_relative_to(raw_path: str | Path, base_resolved: Path) -> Path | None:
    raw_str = str(raw_path)
    # Never trigger a slow SMB lookup on UNC paths unless the session itself is on UNC.
    if _is_unc(raw_str) and not str(base_resolved).startswith("\\\\"):
        return None
    try:
        return (base_resolved / Path(raw_str)).resolve()
    except OSError:
        return None


def _check_delete_part(
    part: str, session_resolved: Path, app_resolved: Path
) -> bool:
    """Return True if this part is safe with respect to the delete rule, False if it must ask."""
    toks = tokens(part)
    if not toks:
        return False
    cmd = toks[0].lower().removesuffix(".exe")
    if cmd not in _DELETE_CMDS:
        return True

    paths: list[str] = []
    for tok in toks[1:]:
        if any(bad in tok for bad in _SUSPECT_DELETE_TOKENS):
            return False
        named = _NAMED_ARG.match(tok)
        if named is not None:
            val = named.group(1)
            if not val:
                return False
            paths.append(val)
            continue
        if _PLAIN_DASH_FLAG.fullmatch(tok):
            continue
        if cmd in _SLASH_FLAG_CMDS and _PLAIN_SLASH_FLAG.fullmatch(tok):
            continue
        paths.append(tok)

    if not paths:
        return False

    for p in paths:
        if any(bad in p for bad in _SUSPECT_DELETE_TOKENS):
            return False
        resolved = _resolve_relative_to(p, session_resolved)
        if resolved is None:
            return False
        if _is_within(resolved, app_resolved):
            return False
        if not _is_within(resolved, session_resolved):
            return False

    return True


def decide(
    tool: dict[str, Any],
    outside_sandbox: bool,
    session_folder: Path,
    extra_dirs: Sequence[Path],
    rules: Rules,
    app_dir: Path,
) -> Decision:
    shape = tool.get("shape")
    if shape not in {"command", "edit", "read"}:
        return Decision(False, "unknown tool")

    session_resolved = Path(session_folder).resolve()
    app_resolved = Path(app_dir).resolve()

    if shape in {"edit", "read"}:
        raw_path = tool.get("path")
        if not isinstance(raw_path, (str, Path)) or not str(raw_path).strip():
            return Decision(False, "unknown tool")
        resolved = _resolve_relative_to(raw_path, session_resolved)
        if resolved is None:
            return Decision(False, f"{shape} outside session folder")
        if _is_within(resolved, app_resolved):
            return Decision(False, f"{shape} outside session folder")
        if shape == "read" and resolved.name == "SKILL.md":
            roots = (Path.home() / base / "skills" for base in (".agents", ".claude"))
            if resolved.parent.parent in roots:
                return Decision(True, "installed skill instructions")
        allowed_roots = [session_resolved, *(Path(d).resolve() for d in extra_dirs)]
        if any(_is_within(resolved, root) for root in allowed_roots):
            return Decision(True, f"{shape} inside session folder")
        return Decision(False, f"{shape} outside session folder")

    # shape == "command"
    command_line = tool.get("command")
    if not isinstance(command_line, str) or not command_line.strip():
        return Decision(False, "unknown tool")

    # 0. whole-line allow patterns: the full line is one known-safe closed form, so text inside
    #    it (a here-string mentioning "git push") is data and the ask patterns do not apply
    if any(re.fullmatch(pat, command_line, re.IGNORECASE) for pat in rules.unsandboxed_line):
        return Decision(True, "unsandboxed line list")

    # 1. ask patterns searched anywhere in the command line
    for pattern in rules.ask:
        if re.search(pattern, command_line, re.IGNORECASE):
            return Decision(False, f"ask: {pattern}")

    if not outside_sandbox and system.NAME == "linux" and is_metadata_query(command_line):
        return Decision(True, "sandboxed metadata query")

    # 2. safe splitting
    parts = split_parts(command_line)
    if parts is None:
        return Decision(False, "cannot parse")

    # 3. delete check on every part, sandboxed or not
    for part in parts:
        if not _check_delete_part(part, session_resolved, app_resolved):
            return Decision(False, "ask: delete outside session folder")

    # 4. sandboxed command
    if not outside_sandbox:
        return Decision(True, "sandboxed command")

    # 5. outside_sandbox: every part must pass metachar, git global-flag, and unsandboxed regex checks
    for part in parts:
        if any(bad in part for bad in _FORBIDDEN_UNSANDBOXED):
            return Decision(False, "outside sandbox")
        toks = tokens(part)
        if not toks:
            return Decision(False, "outside sandbox")
        if toks[0].lower().removesuffix(".exe") == "git":
            if len(toks) < 2 or toks[1].startswith("-"):
                return Decision(False, "outside sandbox")
        if not any(re.fullmatch(pat, part.strip(), re.IGNORECASE) for pat in rules.unsandboxed):
            return Decision(False, "outside sandbox")

    return Decision(True, "unsandboxed list")
