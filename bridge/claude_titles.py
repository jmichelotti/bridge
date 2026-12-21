"""Read-only local Claude Code session title reader (never modifies ~/.claude)."""
from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from bridge.claude_spend import claude_config_dir

MAX_SANITIZED_LENGTH = 200
WINDOW_BYTES = 131_072  # 128 KiB head/tail fast path

_SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_SANITIZE_RE = re.compile(r"[^a-zA-Z0-9]")


def _simple_hash(text: str) -> str:
    """32-bit signed JS hash encoded in base36, matching Claude Code's project dir naming."""
    h = 0
    for ch in text:
        h = (h << 5) - h + ord(ch)
        h &= 0xFFFFFFFF
        if h >= 0x80000000:
            h -= 0x100000000
    h = abs(h)
    if h == 0:
        return "0"
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    out: list[str] = []
    n = h
    while n > 0:
        out.append(digits[n % 36])
        n //= 36
    return "".join(reversed(out))


def sanitize_project_path(path: str | Path) -> str:
    """Sanitize a folder path to Claude Code's `~/.claude/projects/<dir>` folder name."""
    norm = unicodedata.normalize("NFC", str(path))
    sanitized = _SANITIZE_RE.sub("-", norm)
    if len(sanitized) <= MAX_SANITIZED_LENGTH:
        return sanitized
    return f"{sanitized[:MAX_SANITIZED_LENGTH]}-{_simple_hash(norm)}"


def _is_safe_session_id(session_id: str | None) -> bool:
    if not isinstance(session_id, str) or not session_id:
        return False
    if ".." in session_id or "/" in session_id or "\\" in session_id or "\x00" in session_id:
        return False
    return bool(_SAFE_SESSION_ID_RE.match(session_id))


def _folder_candidates(folder: Path | str) -> list[str]:
    raw = str(Path(folder))
    candidates: list[str] = []
    for cand in (raw,):
        if cand and cand not in candidates:
            candidates.append(cand)
    try:
        real = os.path.realpath(raw)
        if real and real not in candidates:
            candidates.append(real)
    except OSError:
        pass
    stripped = raw.rstrip("\\/")
    if stripped and not stripped.endswith(":") and stripped not in candidates:
        candidates.append(stripped)
    return candidates


def _fs_path(path: Path) -> Path:
    """Return an extended-length Windows path when approaching MAX_PATH."""
    if os.name == "nt":
        raw = os.path.abspath(str(path))
        if len(raw) >= 240 and not raw.startswith("\\\\?\\"):
            if raw.startswith("\\\\"):
                return Path("\\\\?\\UNC\\" + raw[2:])
            return Path("\\\\?\\" + raw)
    return path


def transcript_signature(path: Path) -> tuple[int, int] | None:
    """Return ``(st_mtime_ns, st_size)`` for a non-empty transcript file, or ``None``."""
    try:
        fs = _fs_path(path)
        st = fs.stat()
        if st.st_size > 0 and fs.is_file():
            return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None
    return None


def find_claude_transcript(
    session_id: str,
    folder: Path | str | None = None,
    *,
    claude_dir: Path | None = None,
) -> Path | None:
    """Locate a Claude Code session JSONL transcript on disk (strictly read-only)."""
    if not _is_safe_session_id(session_id):
        return None

    root = Path(claude_dir) if claude_dir is not None else claude_config_dir()
    projects_dir = _fs_path(root / "projects")
    if not projects_dir.is_dir():
        return None

    filename = f"{session_id}.jsonl"

    if folder is not None:
        tried_dirs: set[str] = set()
        for cand_folder in _folder_candidates(folder):
            dir_name = sanitize_project_path(cand_folder)
            if dir_name in tried_dirs:
                continue
            tried_dirs.add(dir_name)
            candidate = root / "projects" / dir_name / filename
            if transcript_signature(candidate) is not None:
                return candidate

    # Fallback: scan immediate project directories (handles long-path hash drift, /cd, worktrees).
    # Never recurses into subagent folders.
    try:
        entries = list(projects_dir.iterdir())
    except OSError:
        return None

    for entry in entries:
        candidate = root / "projects" / entry.name / filename
        if transcript_signature(candidate) is not None:
            return candidate

    return None


def _clean_title(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cleaned = " ".join(raw.split())
    return cleaned or None


def _scan_lines_for_titles(lines: list[bytes]) -> tuple[str | None, str | None]:
    """Return ``(last_custom_title, last_ai_title)`` from top-level JSONL records."""
    custom_title: str | None = None
    ai_title: str | None = None
    for raw in lines:
        if b"custom-title" not in raw and b"ai-title" not in raw:
            continue
        try:
            obj = json.loads(raw)
        except (ValueError, TypeError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        rec_type = obj.get("type")
        if rec_type == "custom-title":
            val = _clean_title(obj.get("customTitle"))
            if val:
                custom_title = val
        elif rec_type == "ai-title":
            val = _clean_title(obj.get("aiTitle"))
            if val:
                ai_title = val
    return custom_title, ai_title


def read_transcript_title(path: Path) -> str | None:
    """Read the effective Claude session title from a transcript JSONL file (read-only).

    Precedence matches Claude Code / claude-agent-sdk: the latest ``custom-title``
    (e.g. from ``/rename``) wins over the latest ``ai-title`` (Claude's automatic
    session title). Only top-level ``type=="custom-title"`` / ``type=="ai-title"``
    records are honoured so user prompts or tool outputs discussing title fields
    cannot spoof a session title.
    """
    try:
        with _fs_path(path).open("rb") as fh:
            size = os.fstat(fh.fileno()).st_size
            if size <= 0:
                return None

            if size <= WINDOW_BYTES * 2:
                custom_title, ai_title = _scan_lines_for_titles(fh.read().splitlines())
                return custom_title or ai_title

            head = fh.read(WINDOW_BYTES)
            last_nl = head.rfind(b"\n")
            head_lines = head[:last_nl].splitlines() if last_nl >= 0 else []

            fh.seek(max(0, size - WINDOW_BYTES))
            tail = fh.read(WINDOW_BYTES)
            first_nl = tail.find(b"\n")
            tail_lines = tail[first_nl + 1 :].splitlines() if first_nl >= 0 else []

            head_custom, head_ai = _scan_lines_for_titles(head_lines)
            tail_custom, tail_ai = _scan_lines_for_titles(tail_lines)
            best = tail_custom or head_custom or tail_ai or head_ai
            if best:
                return best

            # Rare fallback: title entry fell strictly between head and tail windows.
            fh.seek(0)
            stream_custom: str | None = None
            stream_ai: str | None = None
            for raw in fh:
                if b"custom-title" not in raw and b"ai-title" not in raw:
                    continue
                try:
                    obj = json.loads(raw)
                except (ValueError, TypeError, RecursionError):
                    continue
                if not isinstance(obj, dict):
                    continue
                rec_type = obj.get("type")
                if rec_type == "custom-title":
                    val = _clean_title(obj.get("customTitle"))
                    if val:
                        stream_custom = val
                elif rec_type == "ai-title":
                    val = _clean_title(obj.get("aiTitle"))
                    if val:
                        stream_ai = val
            return stream_custom or stream_ai
    except OSError:
        return None


def read_claude_session_title(
    session_id: str,
    folder: Path | str | None = None,
    *,
    claude_dir: Path | None = None,
) -> str | None:
    """Locate a Claude session's local JSONL transcript and return its title, if any."""
    path = find_claude_transcript(session_id, folder=folder, claude_dir=claude_dir)
    if path is None:
        return None
    return read_transcript_title(path)
