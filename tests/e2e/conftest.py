"""Shared setup for the real-window tests (ON-025, ON-044).

On Windows they need the WebView2 runtime, on Linux PySide6 and a systemd user
session. Without those each test is reported as skipped with the reason, never
as passed.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os

import pytest

from bridge import system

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
    if system.NAME == "windows":
        return "real-window tests need the WebView2 runtime" if _webview2_version() is None else None
    if importlib.util.find_spec("PySide6") is None:
        return "real-window tests need PySide6"
    system.hold_bridge()
    why = system.cannot_hold()
    return f"real-window tests need a systemd user session: {why}" if why else None


@pytest.fixture(scope="session", autouse=True)
def _require_a_window() -> None:
    reason = _skip_reason()
    if reason:
        (pytest.fail if os.environ.get("BRIDGE_TESTS_NEED_SCOPES") else pytest.skip)(reason)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    # Kept on the item so ``fresh_pane`` can tell whether the test failed.
    report = yield
    if report.when == "call":
        item.bridge_call_failed = report.failed
    return report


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


@pytest.fixture(scope="module")
def app(run):
    """One fake, off-screen Bridge window for the whole module."""
    from bridge.testkit import Sandbox

    launch = Sandbox.launch(fake=True, offscreen=True)
    sandbox = run(launch.__aenter__())
    try:
        yield sandbox
    finally:
        run(launch.__aexit__(None, None, None))


# Selectors read from bridge/gui/js: store.js keeps the panes, panes.js
# marks each ``.pane`` with ``data-pane-index``, header.js gives a session
# pane ``.pane-close-btn`` ("Close pane", or "Close session view" when it is
# the only pane) and a draft pane a "Close pane" button when there are two
# or more.
_PANES = (
    "(() => { const s = window.__bridge.store; "
    "return { count: s.panes.length, "
    "session: s.panes.length ? s.panes[0].session || null : null }; })()"
)


# The store changes at once but the panes render on the next animation
# frame (app.js scheduleRender), and a pane's header rebuilds its buttons
# when the pane count changes. A click aimed before that render can be
# pressed on the old button and released on its replacement, which is no
# click at all, so each step waits until the DOM shows the store's panes.
_RENDERED = (
    "(() => { const s = window.__bridge.store; "
    "if (document.querySelectorAll('#main-area .pane').length !== s.panes.length) return false; "
    "return s.panes.every((p, i) => { "
    "const el = document.querySelector('.pane[data-pane-index=\"' + i + '\"]'); "
    "return !!el && (el.dataset.session || null) === (p.session || null); }); })()"
)


def _close_control(index: int) -> str:
    pane = f'.pane[data-pane-index="{int(index)}"]'
    return f'{pane} .pane-close-btn, {pane} .pane-win-btns button[title="Close pane"]'


async def _reset_layout(app) -> None:
    """Close every pane through its close control until one draft pane is left."""
    from bridge.testkit import SandboxError

    for _ in range(8):
        await app.wait_until(_RENDERED, timeout=5.0)
        state = await app.eval(_PANES)
        if state["count"] == 1 and not state["session"]:
            return
        if state["count"] > 1:
            await app.click(_close_control(state["count"] - 1), timeout=5.0)
        else:
            await app.click(_close_control(0), timeout=5.0)
        try:
            await app.wait_until(
                "(() => { const s = window.__bridge.store; "
                f"return s.panes.length !== {state['count']} || !s.panes[0].session; }})()",
                timeout=2.0,
            )
        except SandboxError:
            pass  # the header was drawn anew under the click, as at the end of a turn: once more
    raise AssertionError(f"the layout did not reset to one draft pane: {await app.eval(_PANES)}")


@pytest.fixture(autouse=True)
def fresh_pane(request, run):
    """Around each test that uses ``app``: close its panes, reset the layout
    to one draft pane, and check the page logged no new error (spec O6)."""
    if "app" not in request.fixturenames:
        yield
        return
    app = request.getfixturevalue("app")
    before = len(app.errors())
    yield
    failed = getattr(request.node, "bridge_call_failed", False)
    try:
        run(_reset_layout(app))
    except Exception:
        if not failed:
            raise
    new = app.errors()[before:]
    if failed:
        if new:
            print(f"page errors during the failed test: {new}")
        return
    assert new == [], f"the page logged errors during the test: {new}"
