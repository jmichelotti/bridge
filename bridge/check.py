"""``uv run bridge --check`` says what Bridge has on this computer and what it lacks (ON-044).

It asks each program for its version and whether it is signed in, and a connected source of tasks whether it answers,
and changes nothing. Of what they say it prints only that: no address, no name, no key. So the text can be shown to
anybody.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from bridge import at_login, system
from bridge.paths import data_dir, load_settings
from bridge.tasksource import SOURCES, Keys, SourceError, make

REPO = Path(__file__).resolve().parent.parent
PATIENCE_S = 15.0  # for one program's answer
_AGAIN = "uv run python tools/make_shortcut.py"
_VERSION = re.compile(r"\d+\.\d+(?:\.\d+)?[\w.+-]*")

# The versions of the last live check, in the acceptance tables of the designs.
TRIED = {"claude": "2.1.358", "codex": "0.179.0", "opencode": "1.19.5", "vibe": "3.1.0", "agy": "1.5.29"}

Ask = Callable[[list[str]], Awaitable[tuple[int, str]]]
Which = Callable[[str], str | None]


@dataclass(frozen=True)
class Line:
    state: str  # "ok", "note": Bridge works without it, "missing": it does not
    what: str
    said: str
    do: str = ""


async def ask_program(argv: list[str]) -> tuple[int, str]:
    """Its exit code and what it wrote; -1 when it could not be started or did not end in time."""
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags, env={**os.environ, "NO_COLOR": "1"}
        )
    except OSError:
        return -1, ""
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), PATIENCE_S)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return -1, ""
    return proc.returncode or 0, out.decode("utf-8", errors="replace").replace("\r\n", "\n")


async def _ask_vibe(program: str) -> None:
    """Vibe has no command that tells. Its server says it when a session asks for the account."""
    from bridge.vibe_limits import read_vibe_limits

    with tempfile.TemporaryDirectory(prefix="bridge-check-", ignore_cleanup_errors=True) as folder:
        await read_vibe_limits([program], Path(folder))


# ---- who is signed in: True, False, or None when nobody can tell ----


async def _claude(program: str, ask: Ask) -> bool | None:
    _code, out = await ask([program, "auth", "status"])
    try:
        said = json.loads(out[out.index("{") : out.rindex("}") + 1])
    except ValueError:
        return None
    return said.get("loggedIn") if isinstance(said.get("loggedIn"), bool) else None


async def _codex(program: str, ask: Ask) -> bool | None:
    code, out = await ask([program, "login", "status"])
    return True if code == 0 else False if "not logged in" in out.lower() else None


async def _opencode(program: str, ask: Ask) -> bool | None:
    code, out = await ask([program, "auth", "list"])
    found = re.search(r"\b(\d+) credentials?\b", out)
    return None if code != 0 or found is None else int(found[1]) > 0


@dataclass(frozen=True)
class _Harness:
    name: str
    label: str
    needs: str  # the program Bridge drives
    version: str  # the one that tells its version
    install: str
    sign_in: str
    signed_in: Callable[[str, Ask], Awaitable[bool | None]] | None = None


def _harnesses() -> list[_Harness]:
    linux = system.NAME == "linux"
    npm = "npm install -g {}" + (" --prefix ~/.local" if linux else "")  # without sudo
    claude = "curl -fsSL https://claude.ai/install.sh | bash" if linux else "irm https://claude.ai/install.ps1 | iex"
    return [
        _Harness("claude", "Claude Code", "claude", "claude", claude, "claude", _claude),
        _Harness("codex", "Codex", "codex", "codex", npm.format("@openai/codex"), "codex login", _codex),
        _Harness("opencode", "opencode", "opencode", "opencode", npm.format("opencode-ai"), "opencode auth login", _opencode),
        _Harness("vibe", "Mistral Vibe", "vibe-app-server", "vibe", "uv tool install mistral-vibe", "vibe --setup"),
        _Harness("agy", "Antigravity", "agy", "agy", "", "agy"),
    ]


async def _look_at(harness: _Harness, ask: Ask, ask_vibe: Callable[[str], Awaitable[None]], which: Which) -> Line:
    program = which(harness.needs)
    if program is None:
        return Line("note", harness.label, "not installed", harness.install)

    async def _signed_in() -> bool | None:
        if harness.signed_in is not None:
            return await harness.signed_in(program, ask)
        if harness.name != "vibe":
            return True  # nobody can ask it
        try:
            await ask_vibe(program)
        except Exception as exc:
            return False if re.search(r"API_KEY|not signed in|unauthori[sz]ed", str(exc), re.I) else None
        return True

    (code, out), signed_in = await asyncio.gather(ask([which(harness.version) or program, "--version"]), _signed_in())
    found = _VERSION.search(out) if code == 0 else None
    if found is None:
        return Line("note", harness.label, "is there, but it could not tell its version")
    version, tried = found[0], TRIED[harness.name]
    if signed_in is None:
        return Line("note", harness.label, f"{version}, could not tell whether it is signed in", harness.sign_in)
    if not signed_in:
        return Line("note", harness.label, f"{version}, not signed in", harness.sign_in)
    said = f"{version}, signed in" if harness.name != "agy" else version
    return Line("ok", harness.label, said if version == tried else f"{said} (Bridge was tried with {tried})")


# ---- Bridge itself ----


def _start_entry(home: Path, environ: Mapping[str, str]) -> Line:
    """Whether Bridge is where programs are started from, and finds the same programs there as in this terminal."""
    if system.NAME == "windows":
        there = (REPO / "Bridge.lnk").exists()
        return Line("ok", "Start", "Bridge.lnk is there") if there else Line("note", "Start", "there is no Bridge.lnk", _AGAIN)
    share = environ.get("XDG_DATA_HOME", "")
    try:
        entry = ((Path(share) if os.path.isabs(share) else home / ".local" / "share") / "applications" / "bridge.desktop").read_text(encoding="utf-8")
    except OSError:
        return Line("note", "Start", "Bridge is not in the menu", _AGAIN)
    found = re.search(r'"PATH=([^"]*)"', entry)
    known = set(found[1].split(":")) if found else set()
    own = environ.get("VIRTUAL_ENV", "")  # `uv run` puts Bridge's own Python there
    lacks = [p for p in dict.fromkeys(environ.get("PATH", "").split(":")) if p and p not in known and not (own and p.startswith(own))]
    if lacks:
        names = ", ".join(re.sub(rf"^{re.escape(str(home))}(?=/|$)", "~", p) for p in lacks)
        return Line("note", "Start", f"the menu entry does not know these folders of this terminal's PATH, so chats may miss programs: {names}", _AGAIN)
    return Line("ok", "Start", "Bridge is in the menu")


def _at_login(data: Path) -> Line:
    if at_login.name_for(data) != at_login.USUAL:
        return Line("note", "At login", "only the usual data folder's Bridge starts at the login")
    if system.at_login_state(data):
        return Line("ok", "At login", "Bridge starts at the login")
    return Line("note", "At login", "Bridge does not start at the login", "uv run bridge --at-login on")


async def _bridge(ask: Ask, which: Which, home: Path, environ: Mapping[str, str], data: Path) -> list[Line]:
    problem, why_not, git = system.window_problem(), system.cannot_hold(), which("git")
    found = _VERSION.search((await ask([git, "--version"]))[1]) if git else None
    return [
        Line("ok", "Window", "can open") if problem is None else Line("missing", "Window", *problem),
        Line("ok", "Chats", "can start, and end with Bridge") if why_not is None else Line("missing", "Chats", f"no chat can start: {why_not}"),
        Line("ok", "git", found[0]) if found else Line("missing", "git", "not installed", "sudo apt install git" if system.NAME == "linux" else "https://git-scm.com/downloads"),
        _start_entry(home, environ),
        _at_login(data),
    ]


async def _tasks(data: Path) -> list[Line]:
    """Whether the source of tasks answers, where one is connected (ON-047)."""
    setting, source = load_settings(data)["task_source"], None
    if not setting["on"]:
        return []
    label = SOURCES[setting["kind"]][0]
    try:
        source = make(setting["kind"], Keys(data / "sources"))
        count = len(await source.open_tasks())
    except (SourceError, ValueError) as problem:
        return [Line("note", label, str(problem).removeprefix(f"{label} ").rstrip("."))]
    finally:
        if source is not None:
            await source.close()
    return [Line("ok", label, f"answers, {count} open task{'' if count == 1 else 's'}")]


async def look(
    *,
    ask: Ask = ask_program,
    ask_vibe: Callable[[str], Awaitable[None]] = _ask_vibe,
    which: Which = shutil.which,
    home: Path | None = None,
    environ: Mapping[str, str] = os.environ,
    data: Path | None = None,
) -> list[Line]:
    own, tasks, *harnesses = await asyncio.gather(
        _bridge(ask, which, home or Path.home(), environ, data or data_dir()),
        _tasks(data) if data is not None else asyncio.sleep(0, []),
        *(_look_at(harness, ask, ask_vibe, which) for harness in _harnesses()),
    )
    if all(line.said == "not installed" for line in harnesses):
        own.append(Line("missing", "Harnesses", "at least one of these programs has to be there"))
    return [*own, *harnesses, *tasks]


def as_text(lines: list[Line]) -> str:
    said = {"ok": "ok", "note": "note", "missing": "MISSING"}
    out = []
    for line in lines:
        out.append(f"{said[line.state]:<8} {line.what:<13} {line.said}")
        if line.do:
            out.append(f"{'':<23}{line.do}")
    return "\n".join(out).encode("ascii", "replace").decode()


def main(data: Path | None = None) -> int:
    lines = asyncio.run(look(data=data or data_dir()))
    print(as_text(lines), flush=True)
    return int(any(line.state == "missing" for line in lines))
