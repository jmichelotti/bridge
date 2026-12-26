"""Put Bridge where programs are started from: a shortcut on Windows, a menu entry on Linux.

On Windows this creates Bridge.lnk at the repo root targeting `uvw run --project <repo> bridge`. It uses `uvw.exe` (uv's Windows GUI launcher) so double-clicking Bridge.lnk starts
Bridge with no console window, and stamps `System.AppUserModel.ID`
(`Bridge.Desktop`, matching `bridge.app.APP_ID`) via Windows COM so Windows 11
groups the running window onto the pinned taskbar icon rather than opening a
duplicate taskbar button.

    uv run python tools/make_shortcut.py [--start-menu]

On Linux it writes `bridge.desktop` for the menu, from where Bridge can be pinned to the panel. The entry carries the
PATH of the terminal this runs in, because the menu's own lacks what the shell adds, and Bridge looks for the
harnesses on it. After a change to that PATH, or when the checkout has moved, run it again.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from bridge.names import APP_ID, APP_NAME, WINDOW_TITLE
from bridge.shortcut_windows import write_shortcut

REPO = Path(__file__).resolve().parent.parent
SHORTCUT_NAME = "Bridge.lnk"
DESCRIPTION = "Bridge — desktop app for Claude Code and Antigravity (agy) sessions"


def find_uvw(which: Callable[[str], str | None] = shutil.which) -> Path:
    """Locate `uvw.exe` on PATH or alongside `uv.exe`."""
    found = which("uvw")
    if found:
        return Path(found)
    uv_found = which("uv")
    if uv_found:
        candidate = Path(uv_found).with_name("uvw.exe")
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        "uvw.exe was not found on PATH. Install uv, then run this script again."
    )


def start_menu_path(environ: Mapping[str, str] = os.environ) -> Path:
    """Return the per-user Start Menu Programs path for `Bridge.lnk`."""
    appdata = environ.get("APPDATA", "").strip()
    if not appdata:
        raise RuntimeError(
            "APPDATA is not set, so the Start Menu Programs folder cannot be located."
        )
    return (
        Path(appdata)
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
        / SHORTCUT_NAME
    )


def shortcut_spec(
    repo: Path,
    *,
    uvw: Path,
    output: Path | None = None,
) -> dict[str, str]:
    repo_resolved = repo.resolve()
    out_path = (output or (repo_resolved / SHORTCUT_NAME)).resolve()
    icon = repo_resolved / "bridge" / "gui" / "bridge.ico"
    return {
        "path": str(out_path),
        "target": str(uvw),
        "arguments": f'run --project "{repo_resolved}" bridge',
        "working_directory": str(repo_resolved),
        "description": DESCRIPTION,
        "icon": f"{icon},0" if icon.is_file() else "",
        "app_id": APP_ID,
    }


def _word(text: str) -> str:
    """One argument of a menu entry's command: quoted, and then escaped as every value in such a file is."""
    quoted = re.sub(r'(["`$\\])', r"\\\1", text)
    return '"' + quoted.replace("\\", "\\\\").replace("%", "%%") + '"'


def desktop_entry(repo: Path, uv: Path, path: str) -> str:
    """What the menu needs to know about Bridge. ``path`` is the PATH it is to run with."""
    lines = {
        "Type": "Application",
        "Name": WINDOW_TITLE,
        "Comment": "The sessions of several coding agents in one window",
        "Exec": f"env {_word(f'PATH={path}')} {_word(uv.as_posix())} run --project {_word(repo.as_posix())} bridge",
        "Icon": (repo / "bridge" / "gui" / "bridge.png").as_posix().replace("\\", "\\\\"),
        "Terminal": "false",
        "Categories": "Development;",
        "StartupNotify": "true",
        "StartupWMClass": APP_NAME,  # so that the panel puts the window onto the pinned icon
    }
    return "[Desktop Entry]\n" + "".join(f"{key}={value}\n" for key, value in lines.items())


def entry_file(environ: Mapping[str, str] = os.environ) -> Path:
    share = environ.get("XDG_DATA_HOME", "")
    folder = Path(share) if share.startswith("/") else Path(environ["HOME"]) / ".local" / "share"
    return folder / "applications" / f"{APP_NAME}.desktop"


def make_entry(repo: Path, output: Path | None, environ: Mapping[str, str] = os.environ) -> Path:
    uv = shutil.which("uv")
    if uv is None:
        raise FileNotFoundError("uv was not found on PATH.")
    own = environ.get("VIRTUAL_ENV", "")  # `uv run` has put this in front, for this run only
    path = os.pathsep.join(p for p in environ.get("PATH", "").split(os.pathsep) if not own or Path(p) != Path(own) / "bin")
    entry = output or entry_file(environ)
    entry.parent.mkdir(parents=True, exist_ok=True)
    entry.write_text(desktop_entry(repo.resolve(), Path(uv), path), encoding="utf-8")
    return entry


def make_shortcut(
    repo: Path = REPO,
    *,
    output: Path | None = None,
    which: Callable[[str], str | None] = shutil.which,
) -> Path:
    """Write `Bridge.lnk` with `System.AppUserModel.ID` stamped via Windows COM."""
    uvw = find_uvw(which=which)
    spec = shortcut_spec(repo, uvw=uvw, output=output)
    return write_shortcut(spec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create Bridge.lnk at the repo root (windowless launch via uvw), or the menu entry on Linux."
    )
    parser.add_argument(
        "--repo",
        type=Path,
        default=REPO,
        help="Path to the Bridge checkout (default: repo root)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="File to write (default: <repo>/Bridge.lnk, on Linux bridge.desktop in the menu's folder)",
    )
    parser.add_argument(
        "--start-menu",
        action="store_true",
        help="Also write a shortcut in Start Menu Programs (Windows)",
    )
    args = parser.parse_args(argv)
    try:
        if os.name != "nt":
            print(f"Wrote {make_entry(args.repo, args.output)}. Bridge is in the menu now, and can be pinned from there.")
            return 0
        targets: list[Path | None] = [args.output]
        if args.start_menu:
            targets.append(start_menu_path())
        for target in targets:
            created = make_shortcut(args.repo, output=target)
            print(f"Wrote {created}")
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"make_shortcut: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
