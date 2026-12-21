from __future__ import annotations

import os
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

EXECUTABLE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".exe",
        ".bat",
        ".cmd",
        ".com",
        ".ps1",
        ".vbs",
        ".vbe",
        ".js",
        ".jse",
        ".wsf",
        ".msi",
        ".msp",
        ".scr",
        ".lnk",
        ".reg",
        ".hta",
        ".pif",
    }
)

_DRIVE_LEADING_SLASH_RE = re.compile(r"^/([A-Za-z]:)([/\\]|$)")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[/\\]")
_LINE_FRAGMENT_RE = re.compile(r"^[Ll]?(\d+)(?:-[Ll]?(\d+))?$")


@dataclass(frozen=True)
class FileTarget:
    path: Path
    line: int | None = None
    end_line: int | None = None


class OpenerError(Exception):
    """Raised when a file:// link cannot safely be parsed or opened."""


def parse_file_uri(uri: str) -> FileTarget:
    if not isinstance(uri, str) or not uri.strip():
        raise OpenerError("Empty file URI.")

    parsed = urlparse(uri.strip())
    if parsed.scheme.lower() != "file":
        raise OpenerError(f"Only file:// links are supported (got {parsed.scheme or 'none'}).")

    if parsed.netloc and parsed.netloc.lower() != "localhost":
        raise OpenerError(f"UNC or remote file paths are not allowed: {uri}")

    raw_path = unquote(parsed.path or "")
    if not raw_path or "\x00" in raw_path:
        raise OpenerError("Invalid file path in URI.")

    # Reject UNC forms embedded in path (e.g. file://///server/share/a.txt)
    if raw_path.startswith("//") or raw_path.startswith("\\\\") or raw_path.startswith("/\\"):
        raise OpenerError(f"UNC network paths are not allowed: {uri}")

    m_drive = _DRIVE_LEADING_SLASH_RE.match(raw_path)
    if m_drive:
        local_path = raw_path[1:]
    else:
        local_path = raw_path

    if not _WINDOWS_DRIVE_RE.match(local_path):
        raise OpenerError(f"File link must point to a local drive path: {uri}")

    path = Path(local_path)
    if path.drive.startswith("\\\\") or str(path).startswith("\\\\"):
        raise OpenerError(f"UNC network paths are not allowed: {uri}")

    line: int | None = None
    end_line: int | None = None
    frag = (parsed.fragment or "").strip()
    if frag:
        m_line = _LINE_FRAGMENT_RE.match(frag)
        if m_line:
            start = int(m_line.group(1))
            if start >= 1:
                line = start
                if m_line.group(2) is not None:
                    end = int(m_line.group(2))
                    if end >= start:
                        end_line = end

    return FileTarget(path=path, line=line, end_line=end_line)


def resolve_opener(path: Path, config: dict[str, Any]) -> str | list[str]:
    cfg = config
    if (
        isinstance(config, dict)
        and "file_openers" in config
        and isinstance(config["file_openers"], dict)
        and "default" not in config
        and "by_extension" not in config
    ):
        cfg = config["file_openers"]

    ext = path.suffix.lower()
    by_ext = cfg.get("by_extension") if isinstance(cfg, dict) else None
    if isinstance(by_ext, dict) and ext:
        for k, v in by_ext.items():
            if not isinstance(k, str):
                continue
            nk = k.strip().lower()
            if nk and not nk.startswith("."):
                nk = "." + nk
            if nk == ext:
                return v

    default = cfg.get("default", "vscode") if isinstance(cfg, dict) else "vscode"
    return default


def _is_executable(path: Path) -> bool:
    return path.suffix.lower() in EXECUTABLE_EXTENSIONS


def build_command(
    target: FileTarget,
    opener: str | list[str],
    which: Callable[[str], str | None] = shutil.which,
) -> tuple[str, list[str] | None]:
    if isinstance(opener, list):
        if not opener or not all(isinstance(x, str) for x in opener) or not opener[0].strip():
            raise OpenerError("Custom opener must be a non-empty list of strings.")
        line_str = str(target.line) if target.line is not None else "1"
        path_str = str(target.path)
        has_path_placeholder = any("{path}" in arg for arg in opener)
        argv = [
            arg.replace("{path}", path_str).replace("{line}", line_str)
            for arg in opener
        ]
        exe = argv[0]
        if not Path(exe).is_file():
            resolved_exe = which(exe)
            if resolved_exe:
                argv[0] = resolved_exe
        if not has_path_placeholder:
            argv.append(path_str)
        return "custom", argv

    if not isinstance(opener, str):
        raise OpenerError(f"Unsupported opener configuration: {opener!r}")

    preset = opener.strip().lower()
    if preset == "vscode":
        code_bin = which("code") or which("code.cmd")
        if code_bin:
            if target.line is not None:
                return "vscode", [code_bin, "-g", f"{target.path}:{target.line}"]
            return "vscode", [code_bin, str(target.path)]
        if _is_executable(target.path):
            raise OpenerError(
                f"VS Code was not found on PATH and executable file '{target.path.name}' "
                "cannot fall back to the system opener."
            )
        return "system", None

    if preset == "notepad":
        notepad_bin = which("notepad.exe") or which("notepad") or "notepad.exe"
        return "notepad", [notepad_bin, str(target.path)]

    if preset == "explorer":
        explorer_bin = which("explorer.exe") or which("explorer") or "explorer.exe"
        return "explorer", [explorer_bin, f"/select,{target.path}"]

    if preset == "system":
        if _is_executable(target.path):
            raise OpenerError(
                f"Refusing to open executable file '{target.path.name}' with the system opener."
            )
        return "system", None

    raise OpenerError(f"Unknown file opener preset: {opener!r}")


def _default_runner(argv: list[str]) -> None:
    kwargs: dict[str, Any] = {"shell": False, "close_fds": True}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen(argv, **kwargs)


def open_file_uri(
    uri: str,
    config: dict[str, Any],
    *,
    runner: Callable[[list[str]], Any] | None = None,
    startfile: Callable[[str], Any] | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> dict[str, str]:
    target = parse_file_uri(uri)
    if not target.path.exists():
        raise OpenerError(f"File does not exist: {target.path}")
    if not target.path.is_file():
        raise OpenerError(f"Path is not a file: {target.path}")

    resolved_path = target.path.resolve()
    if resolved_path.drive.startswith("\\\\") or str(resolved_path).startswith("\\\\"):
        raise OpenerError(f"UNC network paths are not allowed: {uri}")
    if not resolved_path.is_file():
        raise OpenerError(f"Path is not a file: {resolved_path}")

    resolved_target = FileTarget(
        path=resolved_path,
        line=target.line,
        end_line=target.end_line,
    )
    opener = resolve_opener(resolved_target.path, config)
    opener_name, argv = build_command(resolved_target, opener, which=which)

    if argv is None:
        sf = startfile or getattr(os, "startfile", None)
        if sf is None:
            raise OpenerError("System file opener is not available on this platform.")
        try:
            sf(str(resolved_target.path))
        except OSError as exc:
            raise OpenerError(f"Failed to open file with system opener: {exc}") from exc
    else:
        launch = runner or _default_runner
        try:
            launch(argv)
        except OSError as exc:
            raise OpenerError(f"Failed to launch opener '{opener_name}': {exc}") from exc

    return {"opener": opener_name, "path": str(resolved_target.path)}
