"""Where stderr goes when Bridge or its window is launched without a console. Small, so that the window loads nothing else."""

from __future__ import annotations

import faulthandler
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TextIO

from bridge import system


@dataclass
class StderrRedirect:
    original: TextIO | None
    log_file: TextIO
    path: Path
    faulthandler_enabled: bool = False
    faulthandler_was_enabled: bool = False


def setup_stderr_log(
    data_path: Path,
    *,
    has_console: Callable[[], bool] | None = None,
    name: str = "bridge",
) -> StderrRedirect | None:
    """When launched without a console, send stderr to `<data_dir>/logs/<name>_<started>.log`."""
    check = system.has_console if has_console is None else has_console
    if check():
        return None
    logs_dir = Path(data_path) / "logs"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    log_path = logs_dir / f"{name}_{stamp}.log"
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_path.open("a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        return None

    original = sys.stderr
    sys.stderr = log_file
    fh_prev = faulthandler.is_enabled()
    fh_ok = False
    try:
        faulthandler.enable(file=log_file, all_threads=True)
        fh_ok = True
    except (OSError, ValueError, RuntimeError):
        fh_ok = False
    return StderrRedirect(
        original=original,
        log_file=log_file,
        path=log_path,
        faulthandler_enabled=fh_ok,
        faulthandler_was_enabled=fh_prev,
    )


def close_stderr_log(redirect: StderrRedirect | None) -> None:
    if redirect is None:
        return
    if redirect.faulthandler_enabled:
        try:
            if redirect.faulthandler_was_enabled and redirect.original is not None:
                faulthandler.enable(file=redirect.original)
            else:
                faulthandler.disable()
        except Exception:
            pass
    sys.stderr = redirect.original
    try:
        redirect.log_file.close()
    except OSError:
        pass
