"""Stdlib-only Agent Blueprints parser, serializer, renderer, and three-tier store.

Blueprints are UTF-8 Markdown files with YAML-subset frontmatter compatible with
Claude Code's ``.claude/agents/*.md`` format plus an optional nested ``bridge:`` block.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_INPUT_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
_ICON_VALUE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_-]*)\s*\}\}")
_BLOCK_SCALAR_RE = re.compile(
    r"^([|>])(?:([+-])(\d+)?|(\d+)([+-])?)?\s*(?:#.*)?$"
)
_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".avif")

VALID_SOURCES = frozenset({"builtin", "library", "repo"})
VALID_AVATAR_KINDS = frozenset({"icon", "emoji", "image"})
VALID_INPUT_TYPES = frozenset({"text", "textarea", "select"})
VALID_OUTPUT_KINDS = frozenset({"", "prompt", "report"})
BRIDGE_TOOLS = frozenset({"triage"})  # tools of Bridge's own that an agent can ask for (ON-047)

_YAML_BOOL_KEYWORDS = frozenset({"true", "false", "null", "~", "yes", "no", "on", "off"})


class BlueprintError(Exception):
    """Raised when a blueprint file, slug, or input is invalid."""


class BlueprintNotFoundError(BlueprintError):
    """Raised when a requested blueprint cannot be found."""


class BlueprintConflictError(BlueprintError):
    """Raised when saving/importing would overwrite an existing library blueprint."""


@dataclass(frozen=True)
class BlueprintInput:
    name: str
    label: str
    type: str = "text"  # text | textarea | select
    required: bool = False
    default: str = ""
    placeholder: str = ""
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class BlueprintAvatar:
    kind: str = "icon"  # icon | emoji | image
    value: str = "spark"
    color: str = "cyan"


@dataclass(frozen=True)
class Blueprint:
    id: str  # builtin:<name> | library:<name> | repo:<name>
    name: str  # slug
    source: str  # builtin | library | repo
    path: Path | None
    description: str
    instructions: str  # markdown body
    tools: tuple[str, ...] = ()
    model: str = ""
    title: str = ""
    tagline: str = ""
    avatar: BlueprintAvatar = BlueprintAvatar()
    harness: str = ""
    effort: str = ""
    mode: str = ""
    read_only: bool = False
    output_kind: str = ""  # "" | "prompt" | "report"
    inputs: tuple[BlueprintInput, ...] = ()
    starter_prompt: str = ""
    overrides_builtin: bool = False
    bridge_tools: tuple[str, ...] = ()

    @property
    def display_title(self) -> str:
        return self.title or _humanize_slug(self.name)


def _humanize_slug(slug: str) -> str:
    parts = [p for p in re.split(r"[-_]+", slug.strip()) if p]
    return " ".join(p.capitalize() for p in parts) or slug


def validate_slug(name: str) -> str:
    if not isinstance(name, str) or not SLUG_RE.fullmatch(name):
        raise BlueprintError(
            f"Invalid blueprint name {name!r}: must match ^[a-z0-9][a-z0-9_-]{{0,63}}$."
        )
    return name


def slugify_filename(filename: str) -> str:
    stem = Path(filename).stem.lower()
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", stem)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip("-_")
    if not cleaned:
        raise BlueprintError(f"Could not derive a valid blueprint slug from filename {filename!r}.")
    return validate_slug(cleaned[:64])


# ---------------------------------------------------------------------------
# Stdlib YAML-subset parser
# ---------------------------------------------------------------------------


def _line_indent(line: str, lineno: int) -> int:
    indent = 0
    for ch in line:
        if ch == " ":
            indent += 1
        elif ch == "\t":
            raise BlueprintError(f"Frontmatter line {lineno}: tab indentation is not allowed.")
        else:
            break
    return indent


def _is_blank_or_comment(line: str) -> bool:
    stripped = line.strip()
    return not stripped or stripped.startswith("#")


def _parse_double_quoted(raw: str, lineno: int) -> str:
    if len(raw) < 2 or not raw.endswith('"'):
        raise BlueprintError(f"Frontmatter line {lineno}: unclosed double-quoted string.")
    try:
        return str(json.loads(raw))
    except ValueError as exc:
        raise BlueprintError(f"Frontmatter line {lineno}: invalid double-quoted string.") from exc


def _parse_single_quoted(raw: str, lineno: int) -> str:
    if len(raw) < 2 or not raw.endswith("'"):
        raise BlueprintError(f"Frontmatter line {lineno}: unclosed single-quoted string.")
    inner = raw[1:-1]
    # Validate no unescaped single quote remains
    i = 0
    out: list[str] = []
    while i < len(inner):
        ch = inner[i]
        if ch == "'":
            if i + 1 < len(inner) and inner[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            raise BlueprintError(f"Frontmatter line {lineno}: unescaped single quote.")
        out.append(ch)
        i += 1
    return "".join(out)


def _split_flow_items(inner: str, lineno: int) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    depth = 0
    i = 0
    while i < len(inner):
        ch = inner[i]
        if quote == '"':
            buf.append(ch)
            if ch == "\\" and i + 1 < len(inner):
                buf.append(inner[i + 1])
                i += 2
                continue
            if ch == '"':
                quote = None
            i += 1
            continue
        if quote == "'":
            buf.append(ch)
            if ch == "'" and i + 1 < len(inner) and inner[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            if ch == "'":
                quote = None
            i += 1
            continue

        if ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch in ("[", "{"):
            depth += 1
            buf.append(ch)
        elif ch in ("]", "}"):
            depth -= 1
            if depth < 0:
                raise BlueprintError(f"Frontmatter line {lineno}: mismatched closing bracket.")
            buf.append(ch)
        elif ch == "," and depth == 0:
            items.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1

    if quote is not None or depth != 0:
        raise BlueprintError(f"Frontmatter line {lineno}: unclosed flow collection or quote.")
    tail = "".join(buf).strip()
    if tail or items:
        if tail:
            items.append(tail)
    return items


def _split_key_value(text: str, lineno: int) -> tuple[str, str]:
    """Split a YAML mapping entry ``key: value`` respecting quoted keys."""
    if text.startswith('"'):
        end = 1
        while end < len(text):
            if text[end] == "\\" and end + 1 < len(text):
                end += 2
                continue
            if text[end] == '"':
                break
            end += 1
        if end >= len(text) or text[end] != '"':
            raise BlueprintError(f"Frontmatter line {lineno}: unclosed quoted key.")
        key = _parse_double_quoted(text[: end + 1], lineno)
        rest = text[end + 1 :].lstrip(" ")
        if not rest.startswith(":"):
            raise BlueprintError(f"Frontmatter line {lineno}: expected ':' after key.")
        after = rest[1:]
        if after and after[0] not in (" ", "\t"):
            raise BlueprintError(f"Frontmatter line {lineno}: expected space after ':'.")
        return key, after.strip()

    if text.startswith("'"):
        end = 1
        while end < len(text):
            if text[end] == "'" and end + 1 < len(text) and text[end + 1] == "'":
                end += 2
                continue
            if text[end] == "'":
                break
            end += 1
        if end >= len(text) or text[end] != "'":
            raise BlueprintError(f"Frontmatter line {lineno}: unclosed quoted key.")
        key = _parse_single_quoted(text[: end + 1], lineno)
        rest = text[end + 1 :].lstrip(" ")
        if not rest.startswith(":"):
            raise BlueprintError(f"Frontmatter line {lineno}: expected ':' after key.")
        after = rest[1:]
        if after and after[0] not in (" ", "\t"):
            raise BlueprintError(f"Frontmatter line {lineno}: expected space after ':'.")
        return key, after.strip()

    colon = text.find(":")
    if colon <= 0:
        raise BlueprintError(f"Frontmatter line {lineno}: expected 'key: value', got {text!r}.")
    key = text[:colon].strip()
    if not _KEY_RE.fullmatch(key):
        raise BlueprintError(f"Frontmatter line {lineno}: invalid key {key!r}.")
    after = text[colon + 1 :]
    if after and after[0] not in (" ", "\t"):
        raise BlueprintError(f"Frontmatter line {lineno}: expected space after ':' for key {key!r}.")
    return key, after.strip()


def _strip_inline_comment(raw: str) -> str:
    """Strip an unquoted YAML inline comment (whitespace followed by '#')."""
    quote: str | None = None
    i = 0
    while i < len(raw):
        ch = raw[i]
        if quote == '"':
            if ch == "\\" and i + 1 < len(raw):
                i += 2
                continue
            if ch == '"':
                quote = None
        elif quote == "'":
            if ch == "'" and i + 1 < len(raw) and raw[i + 1] == "'":
                i += 2
                continue
            if ch == "'":
                quote = None
        else:
            if ch in ('"', "'") and (i == 0 or raw[i - 1] in (" ", "\t", "[", "{", ",", ":")):
                quote = ch
            elif ch == "#" and (i == 0 or raw[i - 1] in (" ", "\t")):
                return raw[:i].rstrip()
        i += 1
    return raw.rstrip()


def _parse_scalar(raw: str, lineno: int) -> Any:
    s = _strip_inline_comment(raw.strip())
    if not s:
        return ""
    if s.startswith('"'):
        return _parse_double_quoted(s, lineno)
    if s.startswith("'"):
        return _parse_single_quoted(s, lineno)
    if s.startswith("["):
        if not s.endswith("]"):
            raise BlueprintError(f"Frontmatter line {lineno}: unclosed flow list.")
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(item, lineno) for item in _split_flow_items(inner, lineno)]
    if s.startswith("{"):
        if not s.endswith("}"):
            raise BlueprintError(f"Frontmatter line {lineno}: unclosed flow mapping.")
        inner = s[1:-1].strip()
        if not inner:
            return {}
        out: dict[str, Any] = {}
        for item in _split_flow_items(inner, lineno):
            k, v = _split_key_value(item, lineno)
            out[k] = _parse_scalar(v, lineno)
        return out

    low = s.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    return s


def _parse_block_scalar(
    lines: list[str],
    start_idx: int,
    parent_indent: int,
    header: str,
    lineno: int,
) -> tuple[str, int]:
    m = _BLOCK_SCALAR_RE.fullmatch(header.strip())
    if not m:
        raise BlueprintError(f"Frontmatter line {lineno}: invalid block scalar header {header!r}.")
    style = m.group(1)
    chomp = m.group(2) or m.group(5) or ""
    explicit_indent_str = m.group(3) or m.group(4)
    explicit_indent = int(explicit_indent_str) if explicit_indent_str else None
    if explicit_indent is not None and explicit_indent == 0:
        raise BlueprintError(f"Frontmatter line {lineno}: block scalar indent cannot be 0.")

    block_indent: int | None = (
        parent_indent + explicit_indent if explicit_indent is not None else None
    )
    raw_collected: list[str] = []
    idx = start_idx

    while idx < len(lines):
        line = lines[idx]
        if line.strip() == "":
            raw_collected.append(line)
            idx += 1
            continue
        indent = _line_indent(line, idx + 2)
        if block_indent is None:
            if indent <= parent_indent:
                break
            block_indent = indent
        elif indent < block_indent:
            break
        raw_collected.append(line)
        idx += 1

    # Trim trailing blank lines (tracking count for '+' chomping)
    trailing_blanks = 0
    while raw_collected and raw_collected[-1].strip() == "":
        raw_collected.pop()
        trailing_blanks += 1

    if not raw_collected or block_indent is None:
        return ("\n" * trailing_blanks if chomp == "+" else ""), idx

    dedented: list[str] = []
    for line in raw_collected:
        if line.strip() == "":
            dedented.append("")
        else:
            dedented.append(line[block_indent:])

    if style == "|":
        body = "\n".join(dedented)
    else:
        # Folded scalar ('>'): join adjacent plain lines with spaces, preserve blank & indented lines.
        parts: list[str] = []
        i = 0
        while i < len(dedented):
            cur = dedented[i]
            if cur == "":
                parts.append("\n")
                i += 1
                continue
            if cur.startswith(" "):
                if parts and not parts[-1].endswith("\n"):
                    parts.append("\n")
                parts.append(cur)
                if i + 1 < len(dedented):
                    parts.append("\n")
                i += 1
                continue
            if parts and not parts[-1].endswith("\n"):
                parts.append(" ")
            parts.append(cur)
            if i + 1 < len(dedented) and dedented[i + 1] == "":
                # Blank line separates paragraphs; consume one newline for paragraph break
                pass
            i += 1
        body = "".join(parts)

    if chomp == "-":
        return body, idx
    if chomp == "+":
        return body + "\n" + ("\n" * trailing_blanks), idx
    return body + "\n", idx


def _next_meaningful(lines: list[str], idx: int) -> int | None:
    while idx < len(lines):
        if not _is_blank_or_comment(lines[idx]):
            return idx
        idx += 1
    return None


def _is_seq_line(stripped: str) -> bool:
    return stripped == "-" or stripped.startswith("- ") or stripped.startswith("-\t")


def _parse_block_value(
    lines: list[str],
    idx: int,
    parent_indent: int,
) -> tuple[Any, int]:
    nxt = _next_meaningful(lines, idx)
    if nxt is None:
        return None, len(lines)
    nxt_line = lines[nxt]
    nxt_indent = _line_indent(nxt_line, nxt + 2)
    nxt_stripped = nxt_line.lstrip(" ")

    # In YAML, a block sequence under a mapping key may sit at parent_indent or deeper.
    if _is_seq_line(nxt_stripped) and nxt_indent >= parent_indent:
        return _parse_sequence(lines, nxt, nxt_indent)
    if nxt_indent > parent_indent:
        return _parse_mapping(lines, nxt, nxt_indent)
    return None, idx


def _parse_sequence(lines: list[str], idx: int, seq_indent: int) -> tuple[list[Any], int]:
    items: list[Any] = []
    while True:
        nxt = _next_meaningful(lines, idx)
        if nxt is None:
            return items, len(lines)
        line = lines[nxt]
        indent = _line_indent(line, nxt + 2)
        if indent < seq_indent:
            return items, nxt
        if indent > seq_indent:
            raise BlueprintError(
                f"Frontmatter line {nxt + 2}: unexpected indentation inside list."
            )
        stripped = line[indent:]
        if not _is_seq_line(stripped):
            return items, nxt

        after_dash = stripped[1:]
        if after_dash and after_dash[0] == "\t":
            raise BlueprintError(f"Frontmatter line {nxt + 2}: tab indentation is not allowed.")
        rest_l = after_dash.lstrip(" ")
        rest_col = indent + 1 + (len(after_dash) - len(rest_l))
        rest = rest_l.strip()
        idx = nxt + 1

        if not rest or rest.startswith("#"):
            val, idx = _parse_block_value(lines, idx, indent)
            items.append(val)
            continue

        # Check whether this list item begins a mapping entry (e.g. "- name: scope")
        is_inline_map = (
            not rest.startswith(("[", "{", "|", ">"))
            and _looks_like_mapping_entry(rest)
        )
        if is_inline_map:
            key, val_str = _split_key_value(rest, nxt + 2)
            item_dict: dict[str, Any] = {}
            if not val_str or val_str.startswith("#"):
                val, idx = _parse_block_value(lines, idx, rest_col)
                item_dict[key] = val
            elif val_str[0] in ("|", ">") and _BLOCK_SCALAR_RE.fullmatch(val_str):
                val, idx = _parse_block_scalar(lines, idx, rest_col, val_str, nxt + 2)
                item_dict[key] = val
            else:
                item_dict[key] = _parse_scalar(val_str, nxt + 2)

            # Parse remaining keys of this mapping item indented deeper than the '-'
            sub_nxt = _next_meaningful(lines, idx)
            if sub_nxt is not None:
                sub_indent = _line_indent(lines[sub_nxt], sub_nxt + 2)
                if sub_indent > indent:
                    more, idx = _parse_mapping(lines, sub_nxt, sub_indent)
                    item_dict.update(more)
            items.append(item_dict)
            continue

        if rest[0] in ("|", ">") and _BLOCK_SCALAR_RE.fullmatch(rest):
            val, idx = _parse_block_scalar(lines, idx, indent, rest, nxt + 2)
            items.append(val)
            continue

        items.append(_parse_scalar(rest, nxt + 2))


def _looks_like_mapping_entry(text: str) -> bool:
    if text.startswith('"') or text.startswith("'"):
        q = text[0]
        end = 1
        while end < len(text):
            if q == '"' and text[end] == "\\" and end + 1 < len(text):
                end += 2
                continue
            if q == "'" and text[end] == "'" and end + 1 < len(text) and text[end + 1] == "'":
                end += 2
                continue
            if text[end] == q:
                break
            end += 1
        if end < len(text) and text[end] == q:
            after = text[end + 1 :].lstrip(" ")
            return after.startswith(":") and (len(after) == 1 or after[1] in (" ", "\t"))
        return False

    colon = text.find(":")
    if colon <= 0:
        return False
    candidate_key = text[:colon].strip()
    if not _KEY_RE.fullmatch(candidate_key):
        return False
    return colon + 1 == len(text) or text[colon + 1] in (" ", "\t")


def _parse_mapping(lines: list[str], idx: int, map_indent: int) -> tuple[dict[str, Any], int]:
    result: dict[str, Any] = {}
    while True:
        nxt = _next_meaningful(lines, idx)
        if nxt is None:
            return result, len(lines)
        line = lines[nxt]
        indent = _line_indent(line, nxt + 2)
        if indent < map_indent:
            return result, nxt
        if indent > map_indent:
            raise BlueprintError(
                f"Frontmatter line {nxt + 2}: unexpected indentation (got {indent}, expected {map_indent})."
            )
        stripped = line[indent:].rstrip()
        if _is_seq_line(stripped):
            return result, nxt

        key, val_str = _split_key_value(stripped, nxt + 2)
        idx = nxt + 1

        if not val_str or val_str.startswith("#"):
            val, idx = _parse_block_value(lines, idx, indent)
            result[key] = val
        elif val_str[0] in ("|", ">") and _BLOCK_SCALAR_RE.fullmatch(val_str):
            val, idx = _parse_block_scalar(lines, idx, indent, val_str, nxt + 2)
            result[key] = val
        else:
            result[key] = _parse_scalar(val_str, nxt + 2)


def _parse_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    cleaned = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = cleaned.split("\n")
    if not lines or lines[0].strip() != "---":
        raise BlueprintError("Missing YAML frontmatter opening '---' delimiter.")

    close_idx: int | None = None
    for i in range(1, len(lines)):
        if lines[i].strip() in ("---", "..."):
            close_idx = i
            break
    if close_idx is None:
        raise BlueprintError("Unclosed YAML frontmatter (missing closing '---').")

    fm_lines = lines[1:close_idx]
    body = "\n".join(lines[close_idx + 1 :])

    first = _next_meaningful(fm_lines, 0)
    if first is None:
        return {}, body
    first_indent = _line_indent(fm_lines[first], first + 2)
    if first_indent != 0:
        raise BlueprintError(f"Frontmatter line {first + 2}: top-level keys cannot be indented.")
    data, end_idx = _parse_mapping(fm_lines, first, 0)
    leftover = _next_meaningful(fm_lines, end_idx)
    if leftover is not None:
        raise BlueprintError(
            f"Frontmatter line {leftover + 2}: unexpected content {fm_lines[leftover]!r}."
        )
    return data, body


# ---------------------------------------------------------------------------
# Blueprint model parsing & serialization
# ---------------------------------------------------------------------------


def _as_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def _as_bool(val: Any, field_name: str) -> bool:
    if val is None or val == "":
        return False
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        low = val.strip().lower()
        if low == "true":
            return True
        if low == "false":
            return False
    raise BlueprintError(f"Blueprint field {field_name!r} must be a boolean.")


def _parse_bridge_tools(raw: Any, source: str) -> tuple[str, ...]:
    """Which of Bridge's own tools an agent gets. One that lies in a repository gets none, whatever it asks for."""
    if source == "repo":
        return ()
    names = _parse_tools(raw)
    unknown = [name for name in names if name not in BRIDGE_TOOLS]
    if unknown:
        raise BlueprintError(f"Unknown bridge.bridge_tools {', '.join(unknown)!r}; there is only {', '.join(sorted(BRIDGE_TOOLS))!r}.")
    return names


def _parse_tools(raw: Any) -> tuple[str, ...]:
    if raw is None or raw == "":
        return ()
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        return tuple(parts)
    if isinstance(raw, (list, tuple)):
        parts = [str(p).strip() for p in raw if p is not None and str(p).strip()]
        return tuple(parts)
    raise BlueprintError("Blueprint field 'tools' must be a comma-separated string or list.")


def _parse_avatar(raw: Any) -> BlueprintAvatar:
    if raw is None or raw == "":
        return BlueprintAvatar()
    if isinstance(raw, BlueprintAvatar):
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return BlueprintAvatar()
        low = s.lower()
        if (
            low.startswith(("http://", "https://", "data:image/", "/", "./", "../"))
            or any(low.endswith(ext) for ext in _IMAGE_EXTS)
        ):
            return BlueprintAvatar(kind="image", value=s, color="cyan")
        if _ICON_VALUE_RE.fullmatch(s):
            return BlueprintAvatar(kind="icon", value=s, color="cyan")
        return BlueprintAvatar(kind="emoji", value=s, color="cyan")
    if isinstance(raw, dict):
        kind = _as_str(raw.get("kind") or "icon").strip().lower()
        if kind not in VALID_AVATAR_KINDS:
            raise BlueprintError(
                f"Invalid avatar kind {kind!r}; expected one of {sorted(VALID_AVATAR_KINDS)}."
            )
        value = _as_str(raw.get("value")).strip()
        if not value:
            if kind == "image":
                raise BlueprintError("Avatar with kind 'image' must provide a non-empty 'value'.")
            value = "spark" if kind == "icon" else "✨"
        color = _as_str(raw.get("color") or "cyan").strip() or "cyan"
        return BlueprintAvatar(kind=kind, value=value, color=color)
    raise BlueprintError("Blueprint 'bridge.avatar' must be a string or mapping.")


def _parse_inputs(raw: Any) -> tuple[BlueprintInput, ...]:
    if raw is None or raw == "":
        return ()
    if not isinstance(raw, (list, tuple)):
        raise BlueprintError("Blueprint 'bridge.inputs' must be a list.")
    parsed: list[BlueprintInput] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        if isinstance(item, BlueprintInput):
            inp = item
        elif isinstance(item, dict):
            name = _as_str(item.get("name")).strip()
            if not _INPUT_NAME_RE.fullmatch(name):
                raise BlueprintError(
                    f"Blueprint input #{idx + 1} has invalid name {name!r}."
                )
            label = _as_str(item.get("label")).strip() or _humanize_slug(name)
            inp_type = _as_str(item.get("type") or "text").strip().lower()
            if inp_type not in VALID_INPUT_TYPES:
                raise BlueprintError(
                    f"Blueprint input {name!r} has invalid type {inp_type!r}; "
                    f"expected one of {sorted(VALID_INPUT_TYPES)}."
                )
            required = _as_bool(item.get("required", False), f"inputs[{name}].required")
            default = _as_str(item.get("default"))
            placeholder = _as_str(item.get("placeholder"))
            raw_choices = item.get("choices")
            if raw_choices is None or raw_choices == "":
                choices: tuple[str, ...] = ()
            elif isinstance(raw_choices, str):
                choices = tuple(c.strip() for c in raw_choices.split(",") if c.strip())
            elif isinstance(raw_choices, (list, tuple)):
                choices = tuple(str(c).strip() for c in raw_choices if str(c).strip())
            else:
                raise BlueprintError(
                    f"Blueprint input {name!r} 'choices' must be a list or comma-separated string."
                )
            inp = BlueprintInput(
                name=name,
                label=label,
                type=inp_type,
                required=required,
                default=default,
                placeholder=placeholder,
                choices=choices,
            )
        else:
            raise BlueprintError(f"Blueprint input #{idx + 1} must be a mapping.")

        if inp.name in seen:
            raise BlueprintError(f"Duplicate blueprint input name {inp.name!r}.")
        seen.add(inp.name)
        parsed.append(inp)
    return tuple(parsed)


def parse_blueprint_md(
    text: str,
    *,
    source: str,
    path: Path | None = None,
    fallback_name: str | None = None,
) -> Blueprint:
    if source not in VALID_SOURCES:
        raise BlueprintError(f"Invalid blueprint source {source!r}.")
    if not isinstance(text, str):
        raise BlueprintError("Blueprint text must be a string.")

    fm, raw_body = _parse_frontmatter(text)
    raw_name = fm.get("name")
    if raw_name is None or _as_str(raw_name).strip() == "":
        if fallback_name:
            name = validate_slug(fallback_name)
        else:
            raise BlueprintError("Blueprint frontmatter is missing required 'name' field.")
    else:
        name = validate_slug(_as_str(raw_name).strip())

    description = _as_str(fm.get("description")).rstrip("\n").strip()
    tools = _parse_tools(fm.get("tools"))
    top_model = _as_str(fm.get("model")).strip()

    bridge_raw = fm.get("bridge")
    if bridge_raw is None or bridge_raw == "":
        bridge_cfg: dict[str, Any] = {}
    elif isinstance(bridge_raw, dict):
        bridge_cfg = bridge_raw
    else:
        raise BlueprintError("Blueprint 'bridge' field must be a mapping.")

    title = _as_str(bridge_cfg.get("title")).strip()
    tagline = _as_str(bridge_cfg.get("tagline")).strip()
    avatar = _parse_avatar(bridge_cfg.get("avatar"))
    harness = _as_str(bridge_cfg.get("harness")).strip()
    model = _as_str(bridge_cfg.get("model")).strip() or top_model
    effort = _as_str(bridge_cfg.get("effort")).strip()
    mode = _as_str(bridge_cfg.get("mode")).strip()
    read_only = _as_bool(bridge_cfg.get("read_only", False), "bridge.read_only")
    output_kind = _as_str(bridge_cfg.get("output_kind")).strip().lower()
    if output_kind not in VALID_OUTPUT_KINDS:
        raise BlueprintError(
            f"Invalid bridge.output_kind {output_kind!r}; expected '', 'prompt', or 'report'."
        )
    inputs = _parse_inputs(bridge_cfg.get("inputs"))
    starter_prompt = _as_str(bridge_cfg.get("starter_prompt")).rstrip("\n")
    instructions = raw_body.strip()

    return Blueprint(
        id=f"{source}:{name}",
        name=name,
        source=source,
        path=Path(path) if path is not None else None,
        description=description,
        instructions=instructions,
        tools=tools,
        model=model,
        title=title,
        tagline=tagline,
        avatar=avatar,
        harness=harness,
        effort=effort,
        mode=mode,
        read_only=read_only,
        output_kind=output_kind,
        inputs=inputs,
        starter_prompt=starter_prompt,
        overrides_builtin=False,
        bridge_tools=_parse_bridge_tools(bridge_cfg.get("bridge_tools"), source),
    )


def _needs_yaml_quotes(value: str) -> bool:
    if value == "":
        return True
    if value != value.strip():
        return True
    low = value.lower()
    if low in _YAML_BOOL_KEYWORDS:
        return True
    if value[0] in ("#", "-", "?", "[", "]", "{", "}", ",", "&", "*", "!", "|", ">", "'", '"', "%", "@", "`"):
        return True
    if ": " in value or value.endswith(":") or " #" in value:
        return True
    if any(ch in value for ch in ("\n", "\r", "\t")):
        return True
    return False


def _format_yaml_scalar(value: str) -> str:
    if _needs_yaml_quotes(value):
        return json.dumps(value, ensure_ascii=False)
    return value


def _emit_multiline_field(lines: list[str], indent: str, key: str, value: str) -> None:
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    if "\n" in normalized:
        first_line = normalized.split("\n", 1)[0]
        header = "|2" if first_line.startswith(" ") else "|"
        lines.append(f"{indent}{key}: {header}")
        content_indent = indent + "  "
        for sub in normalized.split("\n"):
            lines.append(f"{content_indent}{sub}" if sub else "")
    else:
        lines.append(f"{indent}{key}: {_format_yaml_scalar(normalized)}")


def serialize_blueprint_md(bp: Blueprint) -> str:
    validate_slug(bp.name)
    lines: list[str] = ["---"]
    lines.append(f"name: {bp.name}")
    if bp.description:
        _emit_multiline_field(lines, "", "description", bp.description)
    else:
        lines.append('description: ""')
    if bp.tools:
        lines.append(f"tools: {', '.join(bp.tools)}")

    default_avatar = BlueprintAvatar()
    has_bridge = any(
        [
            bp.title,
            bp.tagline,
            bp.avatar != default_avatar,
            bp.harness,
            bp.model,
            bp.effort,
            bp.mode,
            bp.read_only,
            bp.output_kind,
            bp.inputs,
            bp.starter_prompt,
            bp.bridge_tools,
        ]
    )

    if has_bridge:
        lines.append("bridge:")
        if bp.title:
            lines.append(f"  title: {_format_yaml_scalar(bp.title)}")
        if bp.tagline:
            lines.append(f"  tagline: {_format_yaml_scalar(bp.tagline)}")
        if bp.avatar != default_avatar:
            lines.append("  avatar:")
            lines.append(f"    kind: {_format_yaml_scalar(bp.avatar.kind)}")
            lines.append(f"    value: {_format_yaml_scalar(bp.avatar.value)}")
            lines.append(f"    color: {_format_yaml_scalar(bp.avatar.color)}")
        if bp.harness:
            lines.append(f"  harness: {_format_yaml_scalar(bp.harness)}")
        if bp.model:
            lines.append(f"  model: {_format_yaml_scalar(bp.model)}")
        if bp.effort:
            lines.append(f"  effort: {_format_yaml_scalar(bp.effort)}")
        if bp.mode:
            lines.append(f"  mode: {_format_yaml_scalar(bp.mode)}")
        if bp.read_only:
            lines.append("  read_only: true")
        if bp.output_kind:
            lines.append(f"  output_kind: {_format_yaml_scalar(bp.output_kind)}")
        if bp.bridge_tools:
            lines.append(f"  bridge_tools: {', '.join(bp.bridge_tools)}")
        if bp.inputs:
            lines.append("  inputs:")
            for inp in bp.inputs:
                lines.append(f"    - name: {_format_yaml_scalar(inp.name)}")
                lines.append(f"      label: {_format_yaml_scalar(inp.label)}")
                if inp.type != "text":
                    lines.append(f"      type: {_format_yaml_scalar(inp.type)}")
                if inp.required:
                    lines.append("      required: true")
                if inp.default != "":
                    lines.append(f"      default: {_format_yaml_scalar(inp.default)}")
                if inp.placeholder != "":
                    lines.append(f"      placeholder: {_format_yaml_scalar(inp.placeholder)}")
                if inp.choices:
                    lines.append("      choices:")
                    for ch in inp.choices:
                        lines.append(f"        - {_format_yaml_scalar(ch)}")
        if bp.starter_prompt:
            _emit_multiline_field(lines, "  ", "starter_prompt", bp.starter_prompt)

    lines.append("---")
    body = bp.instructions.replace("\r\n", "\n").replace("\r", "\n").strip()
    if body:
        return "\n".join(lines) + "\n\n" + body + "\n"
    return "\n".join(lines) + "\n"


def render_starter_prompt(bp: Blueprint, values: dict[str, str]) -> str:
    if not bp.starter_prompt or not bp.starter_prompt.strip():
        return ""

    provided = values if isinstance(values, dict) else {}
    resolved: dict[str, str] = {}
    for inp in bp.inputs:
        raw = provided.get(inp.name)
        val = "" if raw is None else str(raw)
        if not val.strip() and inp.default != "":
            val = inp.default
        if inp.required and not val.strip():
            raise BlueprintError(f"Missing required input: {inp.label or inp.name}.")
        if inp.type == "select" and inp.choices and val and val not in inp.choices:
            raise BlueprintError(
                f"Invalid value {val!r} for input {inp.label or inp.name}; "
                f"expected one of {list(inp.choices)}."
            )
        resolved[inp.name] = val

    for key, raw in provided.items():
        if key not in resolved and raw is not None:
            resolved[str(key)] = str(raw)

    def _sub(match: re.Match[str]) -> str:
        return resolved.get(match.group(1), "")

    rendered = _TEMPLATE_VAR_RE.sub(_sub, bp.starter_prompt)
    # Trim trailing whitespace on each line and collapse excessive blank lines
    rendered_lines = [ln.rstrip() for ln in rendered.replace("\r\n", "\n").split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(rendered_lines))
    return collapsed.strip()


# ---------------------------------------------------------------------------
# Dict / JSON helpers for WebSocket & Session persistence
# ---------------------------------------------------------------------------


def blueprint_to_summary(bp: Blueprint) -> dict[str, Any]:
    return {
        "id": bp.id,
        "name": bp.name,
        "source": bp.source,
        "title": bp.title,
        "display_title": bp.display_title,
        "tagline": bp.tagline,
        "description": bp.description,
        "tools": list(bp.tools),
        "model": bp.model,
        "avatar": {
            "kind": bp.avatar.kind,
            "value": bp.avatar.value,
            "color": bp.avatar.color,
        },
        "harness": bp.harness,
        "effort": bp.effort,
        "mode": bp.mode,
        "read_only": bp.read_only,
        "output_kind": bp.output_kind,
        "inputs": [
            {
                "name": inp.name,
                "label": inp.label,
                "type": inp.type,
                "required": inp.required,
                "default": inp.default,
                "placeholder": inp.placeholder,
                "choices": list(inp.choices),
            }
            for inp in bp.inputs
        ],
        "starter_prompt": bp.starter_prompt,
        "overrides_builtin": bp.overrides_builtin,
        "bridge_tools": list(bp.bridge_tools),
    }


def blueprint_to_dict(bp: Blueprint) -> dict[str, Any]:
    out = blueprint_to_summary(bp)
    out["instructions"] = bp.instructions
    out["path"] = str(bp.path) if bp.path is not None else None
    return out


def session_blueprint_summary(bp: Blueprint) -> dict[str, Any]:
    return {
        "id": bp.id,
        "name": bp.name,
        "title": bp.display_title,
        "tagline": bp.tagline,
        "source": bp.source,
        "avatar": {
            "kind": bp.avatar.kind,
            "value": bp.avatar.value,
            "color": bp.avatar.color,
        },
        "output_kind": bp.output_kind,
        "bridge_tools": list(bp.bridge_tools),
    }


def has_bridge_tools(summary: dict[str, Any] | None, name: str) -> bool:
    """Whether a chat was made from an agent with these tools of Bridge's, by what the chat keeps of it. One that lies in a repository never has them."""
    agent = summary or {}
    return agent.get("source") in ("builtin", "library") and name in (agent.get("bridge_tools") or ())


def blueprint_from_dict(data: dict[str, Any], *, source: str = "library") -> Blueprint:
    if not isinstance(data, dict):
        raise BlueprintError("Blueprint payload must be an object.")
    if source not in VALID_SOURCES:
        raise BlueprintError(f"Invalid blueprint source {source!r}.")
    name = validate_slug(_as_str(data.get("name")).strip())
    output_kind = _as_str(data.get("output_kind")).strip().lower()
    if output_kind not in VALID_OUTPUT_KINDS:
        raise BlueprintError(
            f"Invalid output_kind {output_kind!r}; expected '', 'prompt', or 'report'."
        )
    return Blueprint(
        id=f"{source}:{name}",
        name=name,
        source=source,
        path=None,
        description=_as_str(data.get("description")).strip(),
        instructions=_as_str(data.get("instructions")).replace("\r\n", "\n").strip(),
        tools=_parse_tools(data.get("tools")),
        model=_as_str(data.get("model")).strip(),
        title=_as_str(data.get("title")).strip(),
        tagline=_as_str(data.get("tagline")).strip(),
        avatar=_parse_avatar(data.get("avatar")),
        harness=_as_str(data.get("harness")).strip(),
        effort=_as_str(data.get("effort")).strip(),
        mode=_as_str(data.get("mode")).strip(),
        read_only=_as_bool(data.get("read_only", False), "read_only"),
        output_kind=output_kind,
        inputs=_parse_inputs(data.get("inputs")),
        starter_prompt=_as_str(data.get("starter_prompt")).replace("\r\n", "\n").rstrip("\n"),
        overrides_builtin=bool(data.get("overrides_builtin", False)),
        bridge_tools=_parse_bridge_tools(data.get("bridge_tools"), source),
    )


# ---------------------------------------------------------------------------
# Three-tier BlueprintStore
# ---------------------------------------------------------------------------


def _default_builtin_dir() -> Path:
    return Path(__file__).with_name("blueprints")


class BlueprintStore:
    def __init__(self, library_dir: Path, builtin_dir: Path | None = None) -> None:
        self.library_dir = Path(library_dir)
        self.builtin_dir = Path(builtin_dir) if builtin_dir is not None else _default_builtin_dir()

    def _scan_dir(
        self,
        directory: Path,
        source: str,
        warnings: list[str],
    ) -> dict[str, tuple[Blueprint, str]]:
        found: dict[str, tuple[Blueprint, str]] = {}
        if not directory.is_dir():
            return found
        for md_path in sorted(directory.glob("*.md")):
            try:
                raw = md_path.read_text(encoding="utf-8")
                bp = parse_blueprint_md(raw, source=source, path=md_path)
            except (OSError, UnicodeDecodeError, BlueprintError) as exc:
                warnings.append(f"{md_path.name}: {exc}")
                continue
            found[bp.name] = (bp, raw)
        return found

    def _has_builtin(self, name: str) -> bool:
        if not self.builtin_dir.is_dir():
            return False
        if (self.builtin_dir / f"{name}.md").is_file():
            return True
        warnings: list[str] = []
        return name in self._scan_dir(self.builtin_dir, "builtin", warnings)

    def list_all(self, folder: Path | None = None) -> tuple[list[Blueprint], list[str]]:
        warnings: list[str] = []
        builtins = self._scan_dir(self.builtin_dir, "builtin", warnings)
        library = self._scan_dir(self.library_dir, "library", warnings)

        def _primary_sort_key(bp: Blueprint) -> tuple[int, str]:
            if bp.name == "promptify":
                return (0, bp.name)
            return (1, bp.name)

        merged_primary: list[Blueprint] = []
        handled_library: set[str] = set()

        for name, (bp, _raw) in builtins.items():
            if name in library:
                lib_bp, _ = library[name]
                merged_primary.append(replace(lib_bp, overrides_builtin=True))
                handled_library.add(name)
            else:
                merged_primary.append(bp)

        merged_primary.sort(key=_primary_sort_key)

        extra_library = [
            bp for name, (bp, _raw) in sorted(library.items()) if name not in handled_library
        ]

        repo_items: list[Blueprint] = []
        if folder is not None:
            repo_dir = Path(folder) / ".claude" / "agents"
            repo_map = self._scan_dir(repo_dir, "repo", warnings)
            repo_items = [bp for _name, (bp, _raw) in sorted(repo_map.items())]

        return [*merged_primary, *extra_library, *repo_items], warnings

    def get(self, blueprint_id: str, folder: Path | None = None) -> tuple[Blueprint, str]:
        if not isinstance(blueprint_id, str) or ":" not in blueprint_id:
            raise BlueprintError(
                f"Invalid blueprint id {blueprint_id!r}; expected '<source>:<name>'."
            )
        source, name = blueprint_id.split(":", 1)
        if source not in VALID_SOURCES:
            raise BlueprintError(f"Unknown blueprint source {source!r}.")
        validate_slug(name)

        if source == "builtin":
            target_dir = self.builtin_dir
        elif source == "library":
            target_dir = self.library_dir
        else:
            if folder is None:
                raise BlueprintNotFoundError(
                    f"Cannot resolve repo blueprint {blueprint_id!r} without a target folder."
                )
            target_dir = Path(folder) / ".claude" / "agents"

        if target_dir.is_dir():
            direct = (target_dir / f"{name}.md").resolve()
            if direct.parent == target_dir.resolve() and direct.is_file():
                raw = direct.read_text(encoding="utf-8")
                bp = parse_blueprint_md(raw, source=source, path=direct)
                if bp.name == name:
                    if source == "library" and self._has_builtin(name):
                        bp = replace(bp, overrides_builtin=True)
                    return bp, raw

            # Fallback scan in case filename differs from frontmatter 'name'
            warnings: list[str] = []
            scanned = self._scan_dir(target_dir, source, warnings)
            if name in scanned:
                bp, raw = scanned[name]
                if source == "library" and self._has_builtin(name):
                    bp = replace(bp, overrides_builtin=True)
                return bp, raw

        raise BlueprintNotFoundError(f"Blueprint {blueprint_id!r} was not found.")

    def resolve(self, id_or_name: str, folder: Path | None = None) -> Blueprint:
        if not isinstance(id_or_name, str) or not id_or_name.strip():
            raise BlueprintError("Blueprint id or name cannot be empty.")
        token = id_or_name.strip()
        if ":" in token:
            bp, _ = self.get(token, folder=folder)
            return bp
        validate_slug(token)
        for candidate in (f"library:{token}", f"builtin:{token}"):
            try:
                bp, _ = self.get(candidate, folder=folder)
                return bp
            except BlueprintNotFoundError:
                continue
        if folder is not None:
            bp, _ = self.get(f"repo:{token}", folder=folder)
            return bp
        raise BlueprintNotFoundError(f"Blueprint {id_or_name!r} was not found.")

    def save(
        self, bp_or_raw: Blueprint | str, *, overwrite: bool = True
    ) -> tuple[Blueprint, str]:
        if isinstance(bp_or_raw, str):
            bp = parse_blueprint_md(bp_or_raw, source="library")
            raw_md = bp_or_raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
            if not raw_md.endswith("\n"):
                raw_md += "\n"
        elif isinstance(bp_or_raw, Blueprint):
            validate_slug(bp_or_raw.name)
            bp = replace(
                bp_or_raw,
                id=f"library:{bp_or_raw.name}",
                source="library",
            )
            raw_md = serialize_blueprint_md(bp)
        else:
            raise BlueprintError("Expected a Blueprint instance or markdown string.")

        self.library_dir.mkdir(parents=True, exist_ok=True)
        root = self.library_dir.resolve()
        target = (root / f"{bp.name}.md").resolve()
        if target.parent != root:
            raise BlueprintError(f"Invalid blueprint path for {bp.name!r}.")
        if not overwrite and target.exists():
            raise BlueprintConflictError(
                f"A blueprint named {bp.name!r} already exists in your library."
            )

        tmp = target.with_suffix(".md.tmp")
        tmp.write_text(raw_md, encoding="utf-8")
        os.replace(tmp, target)

        overrides = self._has_builtin(bp.name)
        saved_bp = replace(bp, path=target, overrides_builtin=overrides)
        return saved_bp, raw_md

    def delete(self, name: str) -> None:
        validate_slug(name)
        root = self.library_dir.resolve()
        target = (root / f"{name}.md").resolve()
        if target.parent != root or not target.is_file():
            raise BlueprintNotFoundError(f"Library blueprint {name!r} was not found.")
        target.unlink()

    def import_md(
        self,
        raw_md: str,
        *,
        filename: str | None = None,
        overwrite: bool = False,
    ) -> tuple[Blueprint, str]:
        if not isinstance(raw_md, str) or not raw_md.strip():
            raise BlueprintError("Imported markdown cannot be empty.")

        fm, _body = _parse_frontmatter(raw_md)
        has_name = fm.get("name") is not None and _as_str(fm.get("name")).strip() != ""
        if has_name:
            # Parse first to strictly validate frontmatter & slug before saving
            parse_blueprint_md(raw_md, source="library")
            return self.save(raw_md, overwrite=overwrite)

        if not filename:
            raise BlueprintError("Imported blueprint frontmatter is missing required 'name' field.")
        inferred = slugify_filename(filename)
        bp = parse_blueprint_md(raw_md, source="library", fallback_name=inferred)
        return self.save(bp, overwrite=overwrite)
