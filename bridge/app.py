"""The command line of Bridge (Task 3).

The service itself is `bridge.service`; the window is `bridge.window`. This file only reads the
arguments, takes the place on the data folder, and hands over.
"""

from __future__ import annotations

import argparse
import logging
import sys
import traceback
from pathlib import Path

from bridge import service, system
from bridge.names import APP_ID, WINDOW_TITLE  # APP_ID: the shortcut's tests read it here
from bridge.one_bridge import Place, take_place
from bridge.paths import data_dir as default_data_dir
from bridge.service import REPO, Wanted
from bridge.stderr_log import close_stderr_log, setup_stderr_log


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
    if args.fake and args.background and args.data_dir is None:
        parser.error("--fake with --background needs --data-dir")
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
    return Wanted(data_path, args.fake, args.offscreen, window, until_closed, args.disable_webview_accessibility)


def main(argv: list[str] | None = None) -> int:
    system.hold_bridge()
    service._forget_venv()
    args = _parse_args(argv)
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

        place = take_place(
            data_path,
            ask=lambda: system.show_window(WINDOW_TITLE, Place(data_path).holder(), data_path),
        )
        if place is None:
            print("bridge: another one is open on this folder; its window is in front now", file=sys.stderr, flush=True)
            return 0
        if place.waited:
            print(f"bridge: waited {place.waited:.1f} s for the last one to close", file=sys.stderr, flush=True)
        return service.run(_wanted(args, data_path), place)
    except Exception as exc:
        if stderr_redirect is not None and sys.stderr is not None:
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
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
