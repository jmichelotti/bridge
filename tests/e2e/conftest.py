"""Shared setup for the real-window tests (ON-025).

They run only on Windows with the WebView2 runtime installed; anywhere else
each test is reported as skipped with the reason, never as passed.
"""

from __future__ import annotations

import asyncio
import sys

import pytest

_WEBVIEW2_CLIENT = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _webview2_version() -> str | None:
    import winreg

    places = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients"),
    )
    for hive, parent in places:
        try:
            with winreg.OpenKey(hive, f"{parent}\\{_WEBVIEW2_CLIENT}") as key:
                version, _kind = winreg.QueryValueEx(key, "pv")
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return str(version)
    return None


def _skip_reason() -> str | None:
    if sys.platform != "win32":
        return "real-window tests need Windows"
    if _webview2_version() is None:
        return "real-window tests need the WebView2 runtime"
    return None


@pytest.fixture(scope="session", autouse=True)
def _require_webview2() -> None:
    reason = _skip_reason()
    if reason:
        pytest.skip(reason)


@pytest.fixture(scope="module")
def run():
    """Run a coroutine on this module's own event loop."""
    loop = asyncio.new_event_loop()
    try:
        yield loop.run_until_complete
    finally:
        pending = asyncio.all_tasks(loop)
        for task in pending:
            task.cancel()
        if pending:
            loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.run_until_complete(loop.shutdown_default_executor())
        loop.close()
