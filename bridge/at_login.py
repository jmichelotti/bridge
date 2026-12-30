"""``bridge --at-login on|off|state``: Bridge starts at the login, as a systemd user unit or a task of Task Scheduler.

What the two systems write is here as text, so that the tests of either can compare it; who writes and asks is in
`system_linux` and `system_windows`. Every program that could change what starts on the computer is run by `run`.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

USUAL = "bridge"  # the unit or task of the usual data folder
REPO = Path(__file__).resolve().parent.parent
NEXT_START = "A Bridge that runs now goes on as it is; the next start is by the {}."

# What goes into it comes by the environment, so that no folder's name can be taken for PowerShell's own.
REGISTER = (
    "$ErrorActionPreference = 'Stop'\n"
    "$action = New-ScheduledTaskAction -Execute $env:BRIDGE_TASK_PROGRAM -Argument $env:BRIDGE_TASK_ARGUMENTS -WorkingDirectory $env:BRIDGE_TASK_FOLDER\n"
    "$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -Priority 5 -MultipleInstances IgnoreNew\n"
    "$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited\n"
    "Register-ScheduledTask -TaskName $env:BRIDGE_TASK_NAME -Description 'Bridge' -Action $action -Settings $settings -Principal $principal -Force | Out-Null\n"
)
UNREGISTER = "$ErrorActionPreference = 'Stop'\nUnregister-ScheduledTask -TaskName $env:BRIDGE_TASK_NAME -Confirm:$false\n"


def run(argv: list[str], *, env: Mapping[str, str] | None = None, timeout: float = 30.0) -> tuple[int, str]:
    """Its exit code and what it wrote, on stderr where it failed; -1 when it could not be started or did not end in time."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # Windows has it, and without it a console would flash
    try:
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=timeout, creationflags=flags)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, str(exc)
    said = done.stdout if done.returncode == 0 else done.stderr or done.stdout
    return done.returncode, said.decode("utf-8", errors="replace").replace("\r\n", "\n")


def must(argv: list[str], **how: object) -> str:
    """As `run`, for what has to work. OSError says what did not."""
    code, said = run(argv, **how)
    if code != 0:
        lines = said.strip().splitlines()
        raise OSError(f"{argv[0]} failed: {lines[0] if lines else f'it ended with {code}'}")
    return said


def unit_dir() -> Path:
    """Where systemd looks for the user's own units."""
    config = os.environ.get("XDG_CONFIG_HOME", "")
    return (Path(config) if os.path.isabs(config) else Path.home() / ".config") / "systemd" / "user"


def startup_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def folder_key(data_dir: Path) -> str:
    """The 16 digits that name what belongs to one data folder: its socket or pipe, and its unit or task."""
    return hashlib.sha256(os.fsencode(Path(data_dir).resolve())).hexdigest()[:16]


def name_for(data_dir: Path) -> str:
    from bridge import system  # it loads this file

    return USUAL if Path(data_dir).resolve() == system.data_dir().resolve() else f"{USUAL}-{folder_key(data_dir)}"


def is_unit(name: str | None) -> bool:
    """Whether this is one of Bridge's own units, as `unit_text` puts it into BRIDGE_SCOPE."""
    return re.fullmatch(rf"{USUAL}(-[0-9a-f]{{16}})?\.service", name or "") is not None


def arguments(repo: Path, data_dir: Path | None, start: str) -> list[str]:
    """What uv gets: the menu entry's command, so that a changed lock file is followed after a `git pull`."""
    folder = [] if data_dir is None else ["--data-dir", str(Path(data_dir).resolve())]
    return ["run", "--quiet", "--project", str(repo), "bridge", start, *folder]


def _value(text: str) -> str:
    """Inside double quotes in a unit, where `%` begins a specifier."""
    if "\n" in text or "\r" in text:
        raise ValueError(f"a line break cannot go into a unit: {text!r}")
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")


def unit_text(unit: str, command: Sequence[str], path: str) -> str:
    exec_start = " ".join(f'"{_value(word)}"' for word in command)
    return (
        "[Unit]\n"
        "Description=Bridge\n"
        "StartLimitIntervalSec=120\n"
        "StartLimitBurst=5\n"
        "\n"
        "[Service]\n"
        "Type=exec\n"
        f"ExecStart=:{exec_start}\n"  # `:` keeps `$` as it is, also in the program's own path
        f'Environment="PATH={_value(path)}"\n'
        f"Environment=BRIDGE_SCOPE={unit}\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "TimeoutStopSec=30\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def task(name: str, program: str, args: list[str], folder: str) -> tuple[list[str], dict[str, str]]:
    """The command that registers the task, and the variables it takes its settings from."""
    variables = {"BRIDGE_TASK_NAME": name, "BRIDGE_TASK_PROGRAM": program, "BRIDGE_TASK_ARGUMENTS": subprocess.list2cmdline(args), "BRIDGE_TASK_FOLDER": folder}
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", REGISTER], variables


def may_end(created: float | None, asked: float, said: str | None) -> bool:
    """Whether a start that is given up may end the process that has the folder: only one that began after the unit or
    task was asked to, so that it can be what that started, and that does not say that it serves."""
    return created is not None and created > asked and said not in ("open", "coming")


def main(action: str, data_dir: Path) -> int:
    from bridge import system
    from bridge.updates import find_uv

    try:
        if action == "state":
            on = system.at_login_state(data_dir)
            name = name_for(data_dir)
            if name != USUAL:
                print(f"{name} {'is set up' if on else 'is not set up'} for this data folder; it is not started at the login.")
            else:
                print("Bridge starts at the login." if on else "Bridge does not start at the login.")
            return 0 if on else 1
        if action == "off":
            system.at_login_off(data_dir)
            print("Bridge is not set up to start at the login any more. One that runs now goes on.")
            return 0
        uv = find_uv()
        if uv is None:
            raise OSError("uv was not found")
        for sentence in system.at_login_on(data_dir, uv, REPO):
            print(sentence)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"bridge: --at-login {action}: {exc}", file=sys.stderr, flush=True)
        return 1
