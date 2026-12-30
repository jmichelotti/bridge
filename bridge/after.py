"""Opens the next Bridge once this one has ended (ON-044).

Bridge leaves a copy of this file in its data folder, writes down beside it what is to be done (`next.json`), and has the
copy started outside itself: by the Python that its own was made from, because on Windows the packages of a running
Bridge cannot be replaced. So nothing here may need more than Python itself.

When the next one does not start, the version before it comes back, if there is one to go back to. The operator is told
in a window of the system's own: there is no Bridge that could show it.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path
from typing import Any

ENDS_WITHIN_S = 90.0  # the last Bridge, which closes its chats first
SETTLES_S = 1.0  # what had started it ends just after it, and has files of the packages open until then
STARTS_WITHIN_S = 90.0  # longer than `bridge` waits for its Bridge (app.py). One that is still there after that is taken to work
BACK_WITHIN_S = 10.0  # the same for the version before, which has worked: the operator is waiting for a word


def main() -> int:
    here = Path(__file__).resolve().parent
    plan = _take(here / "next.json")
    if plan is None:
        return 0
    wait_for_end(int(plan["pid"]))
    time.sleep(SETTLES_S)
    for left in here.glob("next-*"):  # the update's own folder. On Windows it could not go while its libraries were loaded
        shutil.rmtree(left, ignore_errors=True)
    log = Path(plan["log"])
    if _opens(plan, log, STARTS_WITHIN_S):
        return 0
    why = _last_line(log)
    stays = _why_it_stays(plan) if plan["back"] else ""
    if plan["back"] and not stays and _go_back(plan, log) and _opens(plan, log, BACK_WITHIN_S):
        tell(f"The newer Bridge did not start, so the one before is back.\n\n{why}\n\nAll that was said is in {log}")
    else:
        tell("\n\n".join(filter(None, ["Bridge did not start.", why, stays, f"All that was said is in {log}"])))
    return 1


def _take(note: Path) -> dict[str, Any] | None:
    """What is to be done. Bridge closes once the note is gone, so it goes first."""
    mine = note.with_name("taken.json")
    for _ in range(50):
        try:
            os.replace(note, mine)
            break
        except FileNotFoundError:
            return None
        except OSError:  # somebody is looking at it just now
            time.sleep(0.1)
    try:
        return json.loads(mine.read_text(encoding="utf-8"))
    finally:
        mine.unlink(missing_ok=True)


def _opens(plan: dict[str, Any], log: Path, within: float) -> bool:
    """Start Bridge. False when it ends badly within this time; what it says is in the log."""
    how: dict[str, Any] = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("ab", buffering=0) as said:
        said.write(f"\n{datetime.now():%Y-%m-%d %H:%M:%S} {' '.join(plan['command'])}\n".encode())
        try:
            bridge = subprocess.Popen(plan["command"], cwd=plan["folder"], stdin=subprocess.DEVNULL, stdout=said, stderr=said, **how)
        except OSError as exc:
            said.write(f"{plan['command'][0]} could not be started: {exc}\n".encode())
            return False
    try:
        return bridge.wait(within) == 0
    except subprocess.TimeoutExpired:
        return True


def _git(plan: dict[str, Any], said: Any, *args: str) -> subprocess.CompletedProcess[bytes] | None:
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        return subprocess.run([plan["git"], "-C", plan["folder"], *args], stdin=subprocess.DEVNULL, stdout=said, stderr=said, timeout=300, **flags)
    except (OSError, subprocess.TimeoutExpired):
        return None


def _why_it_stays(plan: dict[str, Any]) -> str:
    """Why the checkout does not go back to the version before; empty when it can. Bridge may have gone on for hours after the
    update, and commits that were made since would be on no branch any more."""
    now = []
    for asked in (["rev-parse", "HEAD"], ["symbolic-ref", "HEAD"]):
        done = _git(plan, subprocess.PIPE, *asked)
        now.append(done.stdout.decode().strip() if done is not None and done.returncode == 0 else "")
    if now == [plan["version"], "refs/heads/main"]:
        return ""
    return "The version before is not back: somebody has worked in this copy of Bridge since the update, so it was left as it is."


def _go_back(plan: dict[str, Any], log: Path) -> bool:
    """Put the checkout back to the version before. git refuses where somebody has changed a file meanwhile."""
    with log.open("ab", buffering=0) as said:
        done = _git(plan, said, "reset", "--quiet", "--keep", plan["back"])
    return done is not None and done.returncode == 0


def _last_line(log: Path) -> str:
    lines = [line.strip() for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    return lines[-1][:300] if lines else ""


def wait_for_end(pid: int) -> None:
    """Wait until a process has ended, whoever started it, but not for ever."""
    if os.name != "nt":
        import select

        try:
            process = os.pidfd_open(pid)
        except OSError:
            return  # gone already
        try:
            select.select([process], [], [], ENDS_WITHIN_S)
        finally:
            os.close(process)
        return
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.argtypes, kernel32.OpenProcess.restype = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    process = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if process:
        kernel32.WaitForSingleObject(process, int(ENDS_WITHIN_S * 1000))
        kernel32.CloseHandle(process)


def tell(text: str) -> None:
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "Bridge", 0x10 | 0x10000)  # an error; in front of the other windows
        return
    for argv in (["zenity", "--error", "--no-markup", "--title=Bridge", f"--text={text}"], ["notify-send", "--urgency=critical", "Bridge", text], ["xmessage", text]):
        try:
            if subprocess.run(argv, stdin=subprocess.DEVNULL).returncode in (0, 1):  # 1: it was closed without the button
                return
        except OSError:
            continue


if __name__ == "__main__":
    raise SystemExit(main())
