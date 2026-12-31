"""The command line of Bridge.

The service itself is `bridge.service`; the window is `bridge.window`. This file reads the
arguments. `bridge`, `bridge --start` and `bridge --quit` are small programs that ring the Bridge
that runs, and start one where none does; they load neither the service nor any window code. Else
this process becomes the Bridge: it takes the place on the data folder and hands over.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING

from bridge import doorbell, system
from bridge.names import APP_ID, WINDOW_TITLE  # APP_ID: the shortcut's tests read it here
from bridge.one_bridge import LOCK_NAME, NoPlace, Place, take_place
from bridge.paths import data_dir as default_data_dir
from bridge.stderr_log import close_stderr_log, setup_stderr_log

if TYPE_CHECKING:
    from bridge.service import Wanted

# How long a start, a quit or the closing after it may take. `after.py` waits longer than this.
START_WITHIN_S = 60.0
# How long a held folder may give no window before a start asks whether that Bridge has any: longer than it takes to
# replace a window that hangs.
_WINDOWLESS_S = 8.0
_AGAIN_S = 0.1
# How long after a unit or task was asked to start it is asked again, while nobody has the folder.
_ASK_AGAIN_S = 5.0
_KILL_S = 10.0
_PACKAGE_IN = Path(__file__).resolve().parent.parent


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Bridge desktop application")
    parser.add_argument("--fake", action="store_true", help="Use FakeAdapter only")
    parser.add_argument(
        "--browser", action="store_true", help="Open in default browser instead of pywebview"
    )
    parser.add_argument(
        "--offscreen",
        action="store_true",
        help="Open the window off-screen and unfocused (automated tests only)",
    )
    parser.add_argument(
        "--background", action="store_true", help="Run as the background Bridge, without a window at first"
    )
    parser.add_argument(
        "--until-closed", action="store_true", help="End when the window closes (what --fake and --offscreen mean by themselves)"
    )
    parser.add_argument("--start", action="store_true", help="Start the background Bridge and open no window")
    parser.add_argument("--quit", action="store_true", help="Quit the Bridge that runs")
    parser.add_argument("--anyway", action="store_true", help="With --quit: also while chats are at work")
    parser.add_argument("--at-login", choices=("on", "off", "state"), help="Start Bridge at the login, stop doing that, or say which it is")
    parser.add_argument("--phone-keys", type=Path, default=None, help="With --fake: another key file for a phone")
    parser.add_argument("--data-dir", type=Path, default=None, help="Override app data directory")
    parser.add_argument("--check", action="store_true", help="Say what Bridge has on this computer and what it lacks, and open nothing")
    parser.add_argument("--share-usage", action="store_true", help="Print what was used on this computer for another one that asks, and open nothing")
    a11y_group = parser.add_mutually_exclusive_group()
    a11y_group.add_argument(
        "--disable-webview-accessibility",
        dest="disable_webview_accessibility",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Disable WebView2 renderer accessibility (default workaround for Edge AXTree crashes)",
    )
    a11y_group.add_argument(
        "--enable-webview-accessibility",
        dest="disable_webview_accessibility",
        action="store_false",
        default=argparse.SUPPRESS,
        help="Re-enable WebView2 renderer accessibility / Windows UI Automation (opt-in)",
    )
    parser.set_defaults(disable_webview_accessibility=None)
    args = parser.parse_args(argv)
    if args.phone_keys is not None and not args.fake:
        parser.error("--phone-keys goes with --fake")
    if args.anyway and not args.quit:
        parser.error("--anyway goes with --quit")
    given = [flag for flag, on in (("--start", args.start), ("--quit", args.quit), ("--background", args.background)) if on]
    if len(given) > 1:
        parser.error(f"{' and '.join(given)} do not go together")
    if given:
        other = [("--browser", args.browser), ("--until-closed", args.until_closed), ("--check", args.check), ("--share-usage", args.share_usage)]
        if args.quit:
            other += [("--fake", args.fake), ("--offscreen", args.offscreen)]
        if clash := [flag for flag, on in other if on and not (args.background and flag in ("--browser", "--until-closed"))]:
            parser.error(f"{given[0]} does not go with {clash[0]}")
    if args.at_login:
        other = [("--start", args.start), ("--quit", args.quit), ("--background", args.background), ("--browser", args.browser), ("--until-closed", args.until_closed)]
        other += [("--check", args.check), ("--share-usage", args.share_usage), ("--fake", args.fake), ("--offscreen", args.offscreen)]
        other += [(flag, True) for flag in _accessibility(args)]
        if clash := [flag for flag, on in other if on]:
            parser.error(f"--at-login does not go with {clash[0]}")
    if args.fake and (args.background or args.start) and args.data_dir is None:
        parser.error(f"--fake with {given[0]} needs --data-dir")
    if args.background and (args.until_closed or args.browser):
        parser.error("--background goes on without a window: not with --until-closed or --browser")
    return args


def _wanted(args: argparse.Namespace, data_path: Path) -> Wanted:
    """--browser is no window and ends when told to; --fake and --offscreen by themselves end with their window."""
    if args.browser:
        window, until_closed = False, True
    else:
        window = not args.background
        until_closed = args.until_closed or ((args.fake or args.offscreen) and not args.background)
    from bridge.service import Wanted

    keys = None if args.phone_keys is None else args.phone_keys.resolve()
    return Wanted(data_path, args.fake, args.offscreen, window, until_closed, args.disable_webview_accessibility, keys)


def _accessibility(args: argparse.Namespace) -> list[str]:
    if args.disable_webview_accessibility is None:
        return []
    return ["--disable-webview-accessibility" if args.disable_webview_accessibility else "--enable-webview-accessibility"]


def _ask_start(data_path: Path) -> str | None:
    """Whether the Bridge on this folder is there, without asking it for a window: "coming", "wait" or None."""
    reply = doorbell.ring(data_path, {"ask": "start"})
    said = reply.get("said") if reply else None
    return "coming" if said in ("open", "coming") else "wait" if said == "wait" else None


def _say(sentence: str) -> None:
    if sys.stderr is not None:
        print(f"bridge: {sentence}", file=sys.stderr, flush=True)


def _not_started(args: argparse.Namespace, data_path: Path, sentence: str) -> int:
    """From a menu nobody sees stderr, so it is shown there as well. `--start` is for programs: stderr alone."""
    _say(sentence)
    if not args.start and system.unheard():
        system.cannot_open(NoPlace(sentence), data_path / "logs")
    return 1


def _end(process: subprocess.Popen[bytes]) -> None:
    """One that was started here and did not come to answer. Left alone it would hold the folder against the Bridge
    that `after.py` goes back to."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(_KILL_S)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


_SILENT = "Another Bridge is already open on this folder, but it did not answer. Close it, or end its process, and start Bridge again."


def _start(args: argparse.Namespace, data_path: Path) -> int:
    """`bridge` and `bridge --start`: ring until the Bridge on this folder is there, and start it where nobody answers.
    This takes no place on the folder and makes no scope: the one that is started does both."""
    command = [sys.executable, "-m", "bridge.app", "--background"]
    command += [flag for flag, on in (("--fake", args.fake), ("--offscreen", args.offscreen)) if on]
    if args.data_dir is not None or os.environ.get("BRIDGE_DATA_DIR"):
        command += ["--data-dir", str(data_path.resolve())]  # it starts in another folder
    if args.phone_keys is not None:
        command += ["--phone-keys", str(args.phone_keys.resolve())]  # it starts in another folder
    command += _accessibility(args)

    def ask() -> str | None:
        return _ask_start(data_path) if args.start else system.show_window(WINDOW_TITLE, 0, data_path)

    # A unit or task has a command line of its own: with more on this one, Bridge is started without it.
    plain = not (args.fake or args.offscreen or _accessibility(args))
    asked_at: float | None = None  # when the unit or task was last asked to start
    first_asked: float | None = None  # and first, on the clock of process times
    started: subprocess.Popen[bytes] | None = None
    silent_since: float | None = None  # from when the folder has been held with no word of a window
    deadline = time.monotonic() + START_WITHIN_S
    try:
        while True:
            said = ask()
            if said == "coming":
                return 0
            if said is not None:
                silent_since = None
            else:
                code = None if started is None else started.poll()
                held = not _nobody(data_path)
                if code:
                    if held:  # one is there that says nothing: an older one, or one that hangs
                        return _not_started(args, data_path, _SILENT)
                    return _not_started(args, data_path, f"Bridge did not start: it ended with {code}. The logs in {data_path / 'logs'} say why.")
                if not held:  # nothing new is started beside one that has the folder
                    silent_since = None
                    if asked_at is not None and time.monotonic() - asked_at < _ASK_AGAIN_S:
                        pass  # it takes a moment to have the folder
                    elif started is None or code == 0:  # one that found another one has gone, and that one has ended since
                        now = time.time()
                        if plain and system.start_background(data_path):
                            asked_at = time.monotonic()
                            first_asked = first_asked or now
                        else:
                            started = system.start_detached(command, _PACKAGE_IN)
                elif silent_since is None:
                    silent_since = time.monotonic()
                elif time.monotonic() - silent_since >= _WINDOWLESS_S and _ask_start(data_path) == "coming":
                    return _not_started(args, data_path, "A Bridge without a window of its own is open on this folder, for instance one in the browser. `bridge --quit` ends it.")
            if time.monotonic() >= deadline:
                break
            time.sleep(_AGAIN_S)
        if first_asked is not None:
            system.end_background(data_path, first_asked)
            if not _nobody(data_path):  # one that is not to be ended, or would not be
                return _not_started(args, data_path, _SILENT)
        elif started is not None and started.poll() is None:
            _end(started)
        elif not _nobody(data_path):
            return _not_started(args, data_path, _SILENT)
        return _not_started(args, data_path, f"Bridge did not answer within {START_WITHIN_S:.0f} seconds. The logs in {data_path / 'logs'} may say why.")
    except Exception as exc:
        return _not_started(args, data_path, f"Bridge could not be started: {exc}")


def _nobody(data_path: Path) -> bool:
    """Whether no process has the place on this folder."""
    if not (data_path / LOCK_NAME).exists():
        return True
    place = Place(data_path)
    try:
        if not place.take(sign=False):
            return False
    except OSError:
        return False
    place.leave()
    return True


def _quit(data_path: Path, anyway: bool) -> int:
    if sys.stdout is not None:
        sys.stdout.reconfigure(errors="replace")  # a title may have what this terminal cannot show
    if _nobody(data_path):
        print("No Bridge runs on this data folder.")
        return 0
    agreed, told = 0, False
    deadline = time.monotonic() + START_WITHIN_S
    while True:
        reply = doorbell.ring(data_path, {"ask": "quit", "agreed": agreed}) or {}
        said = reply.get("said")
        if said == "quitting":
            break
        if said == "working":
            chats = [str(title) for title in reply.get("chats") or []]
            if anyway and not told:  # as many as it has just named, and not one that begins after
                agreed, told = len(chats), True
                continue
            print("These chats are at work:", *(f"  {title or '(no title)'}" for title in chats), sep="\n")
            print("Nothing was stopped. `bridge --quit --anyway` quits all the same.")
            return 1
        if said == "coming":
            _say("The Bridge that runs is an older one and cannot be told to quit: close its window.")
            return 1
        if said is None and _nobody(data_path):
            print("No Bridge runs on this data folder.")
            return 0
        if time.monotonic() >= deadline:
            _say(f"Bridge did not answer within {START_WITHIN_S:.0f} seconds, so it may still run.")
            return 1
        time.sleep(_AGAIN_S)
    deadline = time.monotonic() + START_WITHIN_S
    while not _nobody(data_path):
        if time.monotonic() >= deadline:
            _say(f"Bridge said that it quits and is still closing after {START_WITHIN_S:.0f} seconds.")
            return 1
        time.sleep(_AGAIN_S)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    one_tree = args.fake or args.offscreen or args.until_closed or args.browser
    if args.quit:
        return _quit(args.data_dir or default_data_dir(), args.anyway)
    if args.at_login:
        from bridge import at_login

        return at_login.main(args.at_login, args.data_dir or default_data_dir())
    if args.start or not (one_tree or args.background or args.check or args.share_usage):
        return _start(args, args.data_dir or default_data_dir())

    system.hold_bridge()
    from bridge import service

    service._forget_venv()
    if args.check:
        from bridge import check

        return check.main(args.data_dir)
    if args.share_usage:
        return service._share_usage(args.data_dir or default_data_dir())

    data_path = args.data_dir or default_data_dir()
    stderr_redirect = setup_stderr_log(data_path)
    log_handler: logging.Handler | None = None
    root_logger = logging.getLogger()
    if not root_logger.handlers and sys.stderr is not None:
        log_handler = logging.StreamHandler(sys.stderr)
        log_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
        )
        root_logger.addHandler(log_handler)
        if root_logger.level == logging.NOTSET:
            root_logger.setLevel(logging.WARNING)

    try:
        if stderr_redirect is not None:
            print(f"bridge: started (data_dir={data_path})", file=sys.stderr, flush=True)

        # A background Bridge that finds another one asks whether it is there: it must never open a window by asking.
        def ask() -> str | None:
            return _ask_start(data_path) if args.background else system.show_window(WINDOW_TITLE, Place(data_path).holder(), data_path)

        place = take_place(data_path, ask=ask)
        if place is None:
            if not args.background:
                print("bridge: another one is open on this folder; its window is in front now", file=sys.stderr, flush=True)
            return 0
        if place.waited:
            print(f"bridge: waited {place.waited:.1f} s for the last one to close", file=sys.stderr, flush=True)
        return service.run(_wanted(args, data_path), place)
    except Exception as exc:
        if stderr_redirect is not None and sys.stderr is not None:
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
        if args.background and isinstance(exc, NoPlace):  # whoever started it is waiting and tells the operator
            _say(str(exc))
            return 1
        code = system.cannot_open(exc, stderr_redirect.path if stderr_redirect is not None else None)
        if code is not None:
            return code
        raise
    finally:
        if log_handler is not None:
            root_logger.removeHandler(log_handler)
            log_handler.close()
        close_stderr_log(stderr_redirect)


if __name__ == "__main__":
    raise SystemExit(main())
