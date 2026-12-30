from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge import system
from bridge.app import _parse_args
from bridge.window import _JsApi
from bridge.webview_guard import (
    DISABLE_RENDERER_ACCESSIBILITY_FLAG,
    CrashRecord,
    WebViewGuard,
    _connected_for,
    _in_words,
    _WTSINFOW,
    configure_webview_env,
    crash_log_path,
    crashpad_reports_dir,
    decode_exit_code,
    is_renderer_accessibility_disabled,
    load_guard_state,
    persist_accessibility_fallback,
    record_crash,
    render_error_html,
    seconds_connected,
    strip_debugging_switches,
    webview_guard_state_path,
    webview_storage_dir,
)


def _sample_record(**overrides) -> CrashRecord:
    base = dict(
        timestamp="2026-12-11T21:38:02",
        kind="RenderProcessExited",
        reason="Crashed",
        exit_code=3,
        exit_label=decode_exit_code(3),
        process_description="Renderer",
        source_module="msedge.dll",
        crash_count=1,
        log_path=r"C:\tmp\Bridge\logs\crashes.jsonl",
        crashpad_dir=r"C:\tmp\Bridge\webview\EBWebView\Crashpad\reports",
    )
    base.update(overrides)
    return CrashRecord(**base)


def test_decode_exit_code_known_chromium_and_windows_codes():
    assert "RESULT_CODE_KILLED_BAD_MESSAGE" in decode_exit_code(3)
    assert "STATUS_ACCESS_VIOLATION" in decode_exit_code(-1073741819)
    assert "STATUS_ACCESS_VIOLATION" in decode_exit_code(0xC0000005)
    assert "STATUS_BREAKPOINT" in decode_exit_code(-2147483645)
    assert "RESULT_CODE_OOM" in decode_exit_code(0xE0000008)
    assert decode_exit_code(None) == "unknown"
    assert decode_exit_code(42) == "42"


def test_record_crash_appends_jsonl_and_logs_stderr(tmp_path, capsys):
    rec = _sample_record(
        log_path=str(crash_log_path(tmp_path)),
        crashpad_dir=str(crashpad_reports_dir(tmp_path)),
    )
    out_path = record_crash(tmp_path, rec)
    assert out_path == tmp_path / "logs" / "crashes.jsonl"
    lines = out_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["kind"] == "RenderProcessExited"
    assert parsed["exit_code"] == 3
    assert "RESULT_CODE_KILLED_BAD_MESSAGE" in parsed["exit_label"]

    err = capsys.readouterr().err
    assert "webview crash #1" in err
    assert "RESULT_CODE_KILLED_BAD_MESSAGE" in err


def test_render_error_html_escapes_fields_and_shows_recovery_actions():
    rec = _sample_record(
        process_description='<script>alert("xss")</script>',
        source_module="msedge.dll",
    )
    app_url = "http://127.0.0.1:54034/?token=abc&x=1"
    page = render_error_html(rec, app_url)

    assert "DISPLAY ENGINE CRASHED" in page
    assert "Reload Bridge" in page
    assert "Restart Engine (Safe Mode)" in page
    assert "Open in External Browser" in page
    assert "Open Crash Log" in page
    assert "RESULT_CODE_KILLED_BAD_MESSAGE" in page
    assert "--disable-renderer-accessibility" in page
    assert "<script>alert" not in page
    assert "&lt;script&gt;alert" in page
    assert "http://127.0.0.1:54034/?token=abc&amp;x=1" in page

    # When renderer accessibility was already disabled, do not show the safe-mode prompt
    already_disabled_rec = _sample_record(
        exit_code=-1073741819,
        exit_label=decode_exit_code(-1073741819),
        runtime_version="158.0.4370.61",
        accessibility_disabled=True,
    )
    disabled_page = render_error_html(already_disabled_rec, app_url)
    assert "Restart Display Engine" in disabled_page
    assert "Restart Engine (Safe Mode)" not in disabled_page
    assert "already disabled" in disabled_page
    assert "158.0.4370.61" in disabled_page

    browser_rec = _sample_record(
        kind="BrowserProcessExited",
        exit_code=-2147483645,
        exit_label=decode_exit_code(-2147483645),
    )
    browser_page = render_error_html(browser_rec, app_url, safe_mode_applied=True)
    assert "WEBVIEW ENGINE RESTARTED" in browser_page
    assert "black screen" in browser_page
    assert "Safe mode activated" in browser_page
    assert "Restart Display Engine" in browser_page


def test_configure_webview_env_defaults_precedence_and_no_duplication(monkeypatch, tmp_path):
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    monkeypatch.delenv("BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY", raising=False)
    monkeypatch.delenv("BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY", raising=False)

    # Default disables renderer accessibility
    assert configure_webview_env() is True
    assert os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == (
        DISABLE_RENDERER_ACCESSIBILITY_FLAG
    )
    assert is_renderer_accessibility_disabled() is True

    # Explicit disable_accessibility=False strips only our flag and leaves env unset when empty
    assert configure_webview_env(disable_accessibility=False) is False
    assert "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS" not in os.environ

    # Preserves unrelated existing flags and does not duplicate
    monkeypatch.setenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", "--foo=bar")
    assert configure_webview_env(disable_accessibility=True) is True
    assert os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == (
        "--foo=bar --disable-renderer-accessibility"
    )
    assert configure_webview_env(disable_accessibility=True) is True
    assert os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == (
        "--foo=bar --disable-renderer-accessibility"
    )

    # Stripping removes only --disable-renderer-accessibility, keeping --foo=bar
    assert configure_webview_env(disable_accessibility=False) is False
    assert os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == "--foo=bar"

    # Environment variable opt-in overrides default
    monkeypatch.setenv("BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY", "1")
    assert configure_webview_env(disable_accessibility=None, data_dir=tmp_path) is False
    assert os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == "--foo=bar"
    monkeypatch.delenv("BRIDGE_ENABLE_WEBVIEW_ACCESSIBILITY", raising=False)

    monkeypatch.setenv("BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY", "0")
    assert configure_webview_env(disable_accessibility=None, data_dir=tmp_path) is False
    monkeypatch.setenv("BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY", "1")
    assert configure_webview_env(disable_accessibility=None, data_dir=tmp_path) is True
    monkeypatch.delenv("BRIDGE_DISABLE_WEBVIEW_ACCESSIBILITY", raising=False)

    # Persisted crash fallback activates when default_disable=False, unless explicitly overridden
    assert configure_webview_env(disable_accessibility=False) is False
    persist_accessibility_fallback(
        tmp_path,
        reason="RenderProcessExited: STATUS_ACCESS_VIOLATION (0xC0000005)",
        runtime_version="158.0.4370.61",
    )
    assert webview_guard_state_path(tmp_path).is_file()
    assert load_guard_state(tmp_path)["disable_accessibility"] is True
    assert (
        configure_webview_env(
            disable_accessibility=None, data_dir=tmp_path, default_disable=False
        )
        is True
    )
    assert configure_webview_env(disable_accessibility=False, data_dir=tmp_path) is False


def test_parse_args_webview_accessibility_flags():
    assert _parse_args([]).disable_webview_accessibility is None
    assert _parse_args(["--disable-webview-accessibility"]).disable_webview_accessibility is True
    assert _parse_args(["--enable-webview-accessibility"]).disable_webview_accessibility is False
    with pytest.raises(SystemExit):
        _parse_args(["--disable-webview-accessibility", "--enable-webview-accessibility"])


class _EventSlot:
    def __init__(self) -> None:
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self

    def fire(self, sender, args) -> None:
        for fn in list(self.handlers):
            fn(sender, args)


class _FakeCore:
    def __init__(self, *, version: str = "158.0.4370.61", browser_pid: int | None = None) -> None:
        self.ProcessFailed = _EventSlot()
        self.navigated_html: list[str] = []
        self.Environment = SimpleNamespace(BrowserVersionString=version)
        self.BrowserProcessId = browser_pid

    def NavigateToString(self, html_str: str) -> None:
        self.navigated_html.append(html_str)


class _FakeControls:
    def __init__(self) -> None:
        self.items = []

    def Add(self, item) -> None:
        self.items.append(item)

    def Remove(self, item) -> None:
        if item in self.items:
            self.items.remove(item)


class _FakeWebView:
    def __init__(self, core: _FakeCore | None = None) -> None:
        self.CoreWebView2 = core
        self.CoreWebView2InitializationCompleted = _EventSlot()
        self.disposed = False

    def Dispose(self) -> None:
        self.disposed = True


def test_webview_guard_handles_renderer_crash_and_ignores_gpu_crash(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    core = _FakeCore(version="158.0.4370.61")
    wv = _FakeWebView(core=None)
    form = SimpleNamespace(
        webview=wv,
        browser=None,
        Controls=_FakeControls(),
        IsDisposed=False,
        InvokeRequired=False,
    )
    window = SimpleNamespace(native=form, real_url="http://127.0.0.1:9999/?token=t", html=None)
    guard = WebViewGuard(window, window.real_url, tmp_path, webview_storage_dir(tmp_path))

    # Attach twice to verify idempotency
    guard.attach()
    guard.attach()
    assert len(wv.CoreWebView2InitializationCompleted.handlers) == 1

    # Simulate CoreWebView2 init completing
    wv.CoreWebView2 = core
    wv.CoreWebView2InitializationCompleted.fire(wv, SimpleNamespace(IsSuccess=True))
    assert len(core.ProcessFailed.handlers) == 1

    # GPU process exit should log without navigating away or persisting accessibility fallback
    core.ProcessFailed.fire(
        core,
        SimpleNamespace(
            ProcessFailedKind="GpuProcessExited",
            Reason="Crashed",
            ExitCode=1,
            ProcessDescription="GPU",
            FailureSourceModulePath="",
        ),
    )
    assert core.navigated_html == []
    assert not webview_guard_state_path(tmp_path).exists()

    # Renderer crash should log, persist accessibility fallback, and show recovery screen
    core.ProcessFailed.fire(
        core,
        SimpleNamespace(
            ProcessFailedKind="RenderProcessExited",
            Reason="Crashed",
            ExitCode=-1073741819,
            ProcessDescription="Renderer",
            FailureSourceModulePath="msedge.dll",
        ),
    )
    assert len(core.navigated_html) == 1
    assert "STATUS_ACCESS_VIOLATION" in core.navigated_html[0]
    assert "Restart Engine (Safe Mode)" in core.navigated_html[0]
    assert "158.0.4370.61" in core.navigated_html[0]

    state = load_guard_state(tmp_path)
    assert state["disable_accessibility"] is True
    assert state["runtime_version"] == "158.0.4370.61"
    assert "STATUS_ACCESS_VIOLATION" in state["reason"]

    lines = crash_log_path(tmp_path).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["kind"] == "GpuProcessExited"
    second = json.loads(lines[1])
    assert second["kind"] == "RenderProcessExited"
    assert second["runtime_version"] == "158.0.4370.61"
    assert second["accessibility_disabled"] is False


def test_webview_guard_browser_exit_activates_safe_mode_on_recovery(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    old_core = _FakeCore(version="158.0.4370.61")
    old_wv = _FakeWebView(core=old_core)
    controls = _FakeControls()
    controls.Add(old_wv)
    form = SimpleNamespace(
        webview=old_wv,
        browser=None,
        Controls=controls,
        IsDisposed=False,
        InvokeRequired=False,
    )
    window = SimpleNamespace(native=form, real_url="http://127.0.0.1:9999/?token=t", html=None)
    guard = WebViewGuard(window, window.real_url, tmp_path, webview_storage_dir(tmp_path))

    new_core = _FakeCore(version="158.0.4370.61")
    new_wv = _FakeWebView(core=None)
    created_html: list[str | None] = []

    def fake_create(_form):
        created_html.append(window.html)
        return SimpleNamespace(webview=new_wv)

    guard._create_edge_chrome = fake_create
    guard.attach()

    old_core.ProcessFailed.fire(
        old_core,
        SimpleNamespace(
            ProcessFailedKind="BrowserProcessExited",
            Reason="Unexpected",
            ExitCode=-2147483645,
            ProcessDescription="Browser",
            FailureSourceModulePath="msedge.dll",
        ),
    )

    assert old_wv.disposed is True
    assert is_renderer_accessibility_disabled() is True
    assert load_guard_state(tmp_path)["disable_accessibility"] is True
    assert form.webview is new_wv
    assert created_html and "Safe mode activated" in (created_html[0] or "")

    # Completing init on the replacement control restores window URL and hooks ProcessFailed
    new_wv.CoreWebView2 = new_core
    new_wv.CoreWebView2InitializationCompleted.fire(new_wv, SimpleNamespace(IsSuccess=True))
    assert window.real_url == "http://127.0.0.1:9999/?token=t"
    assert window.html is None
    assert len(new_core.ProcessFailed.handlers) == 1


def test_webview_guard_restart_engine_recycles_webview_and_waits_for_old_pid(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    old_core = _FakeCore(version="158.0.4370.61", browser_pid=4242)
    old_wv = _FakeWebView(core=old_core)
    controls = _FakeControls()
    controls.Add(old_wv)
    form = SimpleNamespace(
        webview=old_wv,
        browser=None,
        Controls=controls,
        IsDisposed=False,
        InvokeRequired=False,
    )
    window = SimpleNamespace(native=form, real_url="http://127.0.0.1:9999/?token=t", html=None)
    guard = WebViewGuard(window, window.real_url, tmp_path, webview_storage_dir(tmp_path))
    guard.attach()

    waited_pids: list[int] = []
    recreated = []
    done_ev = threading.Event()

    def fake_wait(pid: int, *, timeout_ms: int = 3000) -> None:
        waited_pids.append(pid)

    new_core = _FakeCore(version="158.0.4370.61", browser_pid=5353)
    new_wv = _FakeWebView(core=new_core)

    def fake_create(_form):
        recreated.append((window.real_url, window.html, is_renderer_accessibility_disabled()))
        return SimpleNamespace(webview=new_wv)

    orig_recreate = guard._recreate_webview_for_app

    def wrapped_recreate(f):
        try:
            orig_recreate(f)
        finally:
            done_ev.set()

    guard._wait_for_process_exit = fake_wait
    guard._create_edge_chrome = fake_create
    guard._recreate_webview_for_app = wrapped_recreate

    api = _JsApi(tmp_path)
    assert api.restart_webview(True)["ok"] is False

    api.attach_guard(guard)
    res = api.restart_webview(True)
    assert res == {"ok": True, "accessibility_disabled": True}
    assert done_ev.wait(timeout=3.0)

    assert old_wv.disposed is True
    assert old_wv not in controls.items
    assert waited_pids == [4242]
    assert recreated == [("http://127.0.0.1:9999/?token=t", None, True)]
    assert form.webview is new_wv
    assert len(new_core.ProcessFailed.handlers) == 1
    assert guard._recovering is False
    assert load_guard_state(tmp_path)["disable_accessibility"] is True


class _Later:
    """Stands in for the guard's background threads: a test runs them itself, on a clock of its own."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.jobs: list[tuple[str, object]] = []
        self.connected_at: float | None = float("-inf")  # None: nobody is connected
        self.on_second = lambda now: None

    @property
    def screen(self) -> bool:
        return self.connected_at is not None

    @screen.setter
    def screen(self, there: bool) -> None:
        if not there:
            self.connected_at = None
        elif self.connected_at is None:
            self.connected_at = self.now

    def seconds_connected(self) -> float | None:
        return None if self.connected_at is None else self.now - self.connected_at

    def background(self, fn, name: str) -> None:
        self.jobs.append((name, fn))

    def pause(self, stop, seconds: float) -> bool:
        self.now += seconds
        self.on_second(self.now)
        return stop.is_set()

    def run(self, name: str) -> float:
        """Run the oldest job of that name to its end; the seconds it took."""
        [job, *_] = [j for j in self.jobs if j[0] == name]
        self.jobs.remove(job)
        before = self.now
        job[1]()
        return self.now - before


class _Rig:
    """A window whose engine can crash, and whose new engines start only when the test says so."""

    def __init__(self, tmp_path, *, pid: int | None = None) -> None:
        self.later = _Later()
        self.core = _FakeCore(browser_pid=pid)
        self.first = _FakeWebView(core=self.core)
        self.controls = _FakeControls()
        self.controls.Add(self.first)
        self.form = SimpleNamespace(
            webview=self.first, browser=None, Controls=self.controls, IsDisposed=False, InvokeRequired=False
        )
        self.url = "http://127.0.0.1:9999/?token=t"
        self.window = SimpleNamespace(native=self.form, real_url=self.url, html=None)
        self.guard = WebViewGuard(
            self.window,
            self.url,
            tmp_path,
            webview_storage_dir(tmp_path),
            clock=lambda: self.later.now,
            seconds_connected=self.later.seconds_connected,
        )
        self.guard._in_background = self.later.background
        self.guard._pause = self.later.pause
        self.started: list[_FakeWebView] = []  # every new engine Bridge asked for
        self.pages: list[str | None] = []  # what each of them was to show: a page of its own, or None for Bridge
        self.panels: list[CrashRecord] = []
        self.guard._create_edge_chrome = self._create
        self.guard._show_native_fallback = self._panel
        self.guard._remove_fallback_panel = lambda _form: setattr(self, "panel", None)
        self.panel: CrashRecord | None = None
        self.order: list[str] = []
        self.guard._wait_for_process_exit = lambda pid, *, timeout_ms=3000: self.order.append(f"gone {pid}")
        self.would_lose: tuple[str, bool] | None = None
        self.guard._would_lose = lambda: self.would_lose
        self.dialog = False
        self.guard._dialog_is_open = lambda _form: self.dialog
        self.bar: tuple[str, object] | None = None  # what it says would be lost, and its button
        self.bars: list[str] = []
        self.guard._show_bar = self._show_bar
        self.guard._hide_bar = lambda _form: setattr(self, "bar", None)

    def _show_bar(self, _form, what: str, renew) -> None:
        self.bar = (what, renew)
        self.bars.append(what)

    def _create(self, form):
        self.order.append("new engine")
        self.pages.append(self.window.html)
        assert (self.window.real_url is None) == (self.window.html is not None)
        wv = _FakeWebView(core=None)
        self.controls.Add(wv)
        self.started.append(wv)
        return SimpleNamespace(webview=wv)

    def _panel(self, _form, record: CrashRecord) -> None:
        self.panel = record
        self.panels.append(record)

    def crash(self, core: _FakeCore | None = None) -> None:
        core = core or self.core
        core.ProcessFailed.fire(
            core,
            SimpleNamespace(
                ProcessFailedKind="BrowserProcessExited",
                Reason="Unexpected",
                ExitCode=-2147483645,
                ProcessDescription="",
                FailureSourceModulePath="",
            ),
        )

    def loses_graphics(self, times: int = 1, core: _FakeCore | None = None) -> None:
        core = core or self.core
        for _ in range(times):
            core.ProcessFailed.fire(
                core,
                SimpleNamespace(
                    ProcessFailedKind="GpuProcessExited",
                    Reason="Crashed",
                    ExitCode=34,
                    ProcessDescription="",
                    FailureSourceModulePath="",
                ),
            )

    def fails(self) -> None:
        """The newest engine does not start, with the error of 2026-12-23."""
        wv = self.started[-1]
        wv.CoreWebView2InitializationCompleted.fire(
            wv,
            SimpleNamespace(
                IsSuccess=False,
                InitializationException="(0x8007139F): The group or resource is not in the correct state\r\n   at X",
            ),
        )

    def starts(self) -> _FakeCore:
        wv = self.started[-1]
        wv.CoreWebView2 = _FakeCore()
        wv.CoreWebView2InitializationCompleted.fire(wv, SimpleNamespace(IsSuccess=True))
        return wv.CoreWebView2


RETRY = "bridge-webview-retry"


def _log(tmp_path) -> list[dict]:
    return [json.loads(line) for line in crash_log_path(tmp_path).read_text(encoding="utf-8").splitlines()]


def test_an_engine_that_does_not_start_is_tried_again_until_it_does(tmp_path):
    """2026-12-23, 14:32: the engine died when Remote Desktop disconnected, the new one did not start,
    and the window stayed dead for four hours."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.later.now += 500  # it had been running for a while
    rig.crash()
    assert len(rig.started) == 1 and rig.panel is None

    waits = []
    for _ in range(7):
        dead = rig.started[-1]
        rig.fails()
        assert dead.disposed and dead not in rig.controls.items  # nothing of it stays in the window
        assert rig.panel is not None  # the window says what is going on
        assert rig.guard._recovering is True  # and nobody else starts one meanwhile
        waits.append(rig.later.run(RETRY))
    assert waits == [2, 5, 10, 30, 60, 300, 300]  # not every minute: each can leave a report of 9 MB
    assert len(rig.started) == 8

    core = rig.starts()
    assert rig.panel is None
    assert rig.window.real_url == rig.url and rig.window.html is None
    assert rig.guard._recovering is False
    assert len(core.ProcessFailed.handlers) == 1  # the next crash is noticed too


def test_without_a_screen_it_stops_trying_and_goes_on_as_soon_as_somebody_is_back(tmp_path):
    """Every try costs a crash report of some 9 MB, and nobody is looking."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.later.now += 500
    rig.later.screen = False  # Remote Desktop is disconnected
    rig.crash()
    for expected in (2, 5, 10, 30, 60, 300):  # it may work without a screen, so it is tried for a while
        rig.fails()
        assert rig.later.run(RETRY) == expected
    rig.fails()

    back_at = rig.later.now + 4 * 3600

    def second(now: float) -> None:
        rig.later.screen = now >= back_at

    rig.later.on_second = second
    assert 4 * 3600 <= rig.later.run(RETRY) <= 4 * 3600 + 1
    rig.later.on_second = lambda now: None
    rig.fails()
    assert rig.later.run(RETRY) == 2  # somebody is there again: the short waits start again


def _keeps_dying(rig: _Rig, lives: float, seconds: float) -> list[float]:
    """An engine that comes up every time and dies after `lives` seconds; the waits Bridge took."""
    began, waits, core = rig.later.now, [], rig.core
    rig.crash(core)
    while rig.later.now - began < seconds:
        if any(name == RETRY for name, _ in rig.later.jobs):
            waits.append(rig.later.run(RETRY))
        core = rig.starts()
        rig.later.now += lives
        rig.crash(core)
    return waits


@pytest.mark.parametrize("lives", [1, 12, 45, 300])
def test_an_engine_that_keeps_dying_is_given_longer_and_longer_pauses(tmp_path, lives):
    """However long it lasts each time, as long as that is not long: each can leave a report of 9 MB."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    waits = _keeps_dying(rig, lives, 3600)
    assert waits[:6] == [2, 5, 10, 30, 60, 300][: len(waits)]
    assert len(rig.started) <= 20
    assert [p.kind for p in rig.panels[:1]] == ["BrowserProcessExited"]
    assert "STATUS_BREAKPOINT" in rig.panels[0].exit_label


def test_the_first_crashes_are_answered_at_once_and_a_long_healthy_run_counts_as_a_new_start(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    assert _keeps_dying(rig, 5, 14) == []  # three times without any wait
    assert len(rig.started) == 3
    assert rig.later.run(RETRY) == 2
    core = rig.starts()
    rig.later.now += 601
    rig.crash(core)
    assert len(rig.started) == 5  # at once again


def test_an_engine_that_keeps_dying_while_nobody_is_there_is_left_alone_in_the_end(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.later.screen = False
    started_at = rig.later.now

    class _Morning(Exception):
        pass

    def second(now: float) -> None:
        if now > started_at + 8 * 3600:
            raise _Morning

    rig.later.on_second = second
    with pytest.raises(_Morning):
        _keeps_dying(rig, 20, 9 * 3600)
    assert len(rig.started) == 3 + 6  # three at once and six waits, not one every twenty seconds all night


def test_a_first_engine_that_failed_before_the_guard_was_there(tmp_path):
    """pywebview asks for the first engine in the window's constructor, and a failure can be told right there."""
    rig = _Rig(tmp_path)
    rig.first.CoreWebView2 = None
    asked = []

    def ensure(environment) -> None:  # what WebView2 does: an earlier failure makes it try, and tell, again
        asked.append(environment)
        rig.first.CoreWebView2InitializationCompleted.fire(
            rig.first, SimpleNamespace(IsSuccess=False, InitializationException="Couldn't find a compatible Webview2 Runtime")
        )

    rig.first.EnsureCoreWebView2Async = ensure
    rig.guard.attach()
    assert asked == [None]
    assert rig.panel is not None and "compatible Webview2 Runtime" in rig.panel.reason
    assert rig.later.run(RETRY) == 2 and len(rig.started) == 1


def test_a_first_engine_that_never_answers(tmp_path):
    rig = _Rig(tmp_path)
    rig.first.CoreWebView2 = None
    rig.guard.attach()
    rig.guard.attach()  # the window tells it twice
    assert [name for name, _ in rig.later.jobs] == ["bridge-webview-watch"]
    assert rig.later.run("bridge-webview-watch") == 60
    assert rig.first.disposed and rig.panel is not None
    rig.later.run(RETRY)
    rig.starts()
    assert rig.panel is None


def test_a_panel_that_cannot_be_drawn_does_not_end_the_trying(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard._show_native_fallback = lambda _f, _r: (_ for _ in ()).throw(RuntimeError("no font"))
    rig.guard.attach()
    rig.crash()
    rig.fails()
    rig.later.run(RETRY)
    assert len(rig.started) == 2
    rig.starts()
    assert rig.guard._recovering is False


def test_the_first_engine_of_the_window_is_tried_again_too(tmp_path):
    rig = _Rig(tmp_path)
    rig.first.CoreWebView2 = None
    rig.guard.attach()
    rig.first.CoreWebView2InitializationCompleted.fire(
        rig.first, SimpleNamespace(IsSuccess=False, InitializationException="(0x80004005): Unspecified error")
    )
    assert rig.panel is not None and "Unspecified error" in rig.panel.reason
    assert rig.later.run(RETRY) == 2
    assert rig.pages == [None]  # Bridge itself, not a page about a crash that did not happen
    rig.starts()
    assert rig.panel is None and rig.guard._recovering is False


def test_a_new_engine_waits_for_the_old_one_to_be_gone(tmp_path):
    """The old one may still be writing its crash report, and both would use the same folder."""
    rig = _Rig(tmp_path, pid=4242)
    rig.guard.attach()
    rig.core.BrowserProcessId = None  # a dead engine no longer tells its number
    rig.crash()
    assert rig.started == []
    rig.later.run("bridge-webview-restart")
    assert rig.order == ["gone 4242", "new engine"]


def test_an_engine_that_never_answers_counts_as_not_started(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.crash()
    silent = rig.started[-1]
    assert [name for name, _ in rig.later.jobs] == ["bridge-webview-watch"]
    assert rig.later.run("bridge-webview-watch") == 30
    assert silent.disposed and rig.panel is not None
    rig.later.run(RETRY)
    rig.starts()
    rig.later.run("bridge-webview-watch")  # the one that did start is left alone
    assert rig.panel is None and not rig.started[-1].disposed


def test_what_a_replaced_engine_still_reports_changes_nothing(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.crash()
    rig.starts()
    rig.first.CoreWebView2InitializationCompleted.fire(rig.first, SimpleNamespace(IsSuccess=False))
    assert rig.panel is None and not rig.started[-1].disposed
    assert [name for name, _ in rig.later.jobs if name == RETRY] == []


def test_try_now_does_not_wait_and_starts_only_one(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.crash()
    rig.fails()
    [(_, waiting)] = [j for j in rig.later.jobs if j[0] == RETRY]
    rig.guard._try_now(rig.form)
    assert len(rig.started) == 2
    waiting()  # the wait that the click overtook
    assert len(rig.started) == 2
    rig.guard._try_now(rig.form)  # a second click while it starts
    assert len(rig.started) == 2


def test_closing_the_window_ends_the_waiting(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.crash()
    rig.fails()
    rig.guard.stop()
    rig.later.run(RETRY)
    assert len(rig.started) == 1


def test_the_log_tells_whether_the_window_came_back(tmp_path):
    """On 2026-12-23 it said only `recovered_browser: true`, written before anything had been recovered."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.crash()
    rig.fails()
    rig.later.run(RETRY)
    rig.starts()
    lines = _log(tmp_path)
    assert [line["kind"] for line in lines] == ["BrowserProcessExited", "EngineDidNotStart", "EngineIsBack"]
    assert not any("recovered_browser" in line for line in lines)
    assert "0x8007139F" in lines[1]["reason"] and "\n" not in lines[1]["reason"]
    assert lines[2]["tries"] == 2


GRAPHICS = "bridge-webview-graphics"
PICTURE = ("an attached file or picture", False)
TYPING = ("what you are typing", True)


def _kinds(tmp_path) -> list[str]:
    return [line["kind"] for line in _log(tmp_path)]


def test_when_somebody_is_back_a_window_that_lost_its_graphics_gets_a_fresh_engine(tmp_path):
    """2026-12-25: Windows' window manager crashed when Remote Desktop disconnected at 11:59, and again at
    the next connect at 12:22. The window lost its graphics five times and once more, and stayed broken
    until Bridge was started again, which stopped the chats."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.later.screen = False
    rig.loses_graphics(5)
    back_at = rig.later.now + 22 * 60

    def second(now: float) -> None:
        rig.later.screen = now >= back_at
        if now == back_at + 3:
            rig.loses_graphics()

    rig.later.on_second = second
    assert [name for name, _ in rig.later.jobs] == [GRAPHICS]
    assert rig.later.run(GRAPHICS) == 22 * 60 + 3 + 5  # not into the middle of it: five quiet seconds first
    assert rig.first.disposed and rig.pages == [None]  # Bridge itself, not a page about a crash
    core = rig.starts()
    assert _kinds(tmp_path) == ["GpuProcessExited"] * 6 + ["EngineReplaced", "EngineIsBack"]
    assert rig.bars == []

    rig.loses_graphics(1, core)  # one for one connect; what the old engine lost does not count for this one
    rig.later.run(GRAPHICS)
    assert len(rig.started) == 1


@pytest.mark.parametrize("before", [3, 50, 4000])
def test_one_loss_is_enough_after_a_connect(tmp_path, before):
    """Also when another computer took over so fast that nobody saw the session without a screen, and when a
    window that was minimised notices late."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.later.connected_at = rig.later.now - before
    rig.loses_graphics()
    assert rig.later.run(GRAPHICS) == 5
    core = rig.starts()
    rig.loses_graphics(2, core)
    rig.later.run(GRAPHICS)
    assert len(rig.started) == 1  # one for one connect


def test_with_the_same_screen_all_along_only_the_third_loss_counts(tmp_path):
    """Chromium starts its graphics process again by itself, and gives up the chip after the third time."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.loses_graphics(2)
    assert rig.later.run(GRAPHICS) == 5
    assert rig.started == []
    rig.loses_graphics()
    rig.later.run(GRAPHICS)
    assert len(rig.started) == 1


def test_losses_of_long_ago_do_not_add_up(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    for _ in range(5):
        rig.loses_graphics()
        rig.later.run(GRAPHICS)
        rig.later.now += 3600
    assert rig.started == []


def test_a_fresh_engine_that_loses_its_graphics_too_gets_another_one_after_ten_minutes(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.loses_graphics(3)
    rig.later.run(GRAPHICS)
    core = rig.starts()
    rig.loses_graphics(3, core)
    assert rig.later.run(GRAPHICS) == 600  # each one loads the page anew, so not one after the other
    assert len(rig.started) == 2


def test_what_a_new_page_would_lose_is_asked_about(tmp_path):
    """The window may be too broken to see what is open in it, so the question is no part of the page."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.would_lose = PICTURE
    rig.loses_graphics(3)
    sent_at = rig.later.now + 7200

    def second(now: float) -> None:
        if now == sent_at - 1:
            assert rig.bar is not None and rig.bar[0] == PICTURE[0] and rig.started == []
        if now >= sent_at:
            rig.would_lose = None

    rig.later.on_second = second
    assert rig.later.run(GRAPHICS) == 7200  # however long it takes
    assert rig.bars == [PICTURE[0]] and rig.bar is None and len(rig.started) == 1
    waits = [line for line in _log(tmp_path) if line["kind"] == "RenewalWaits"]
    assert [line["would_lose"] for line in waits] == [PICTURE[0]]


def test_the_button_renews_the_window_at_once(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.would_lose = PICTURE
    rig.loses_graphics(3)

    def second(now: float) -> None:
        if rig.bar is not None:
            rig.bar[1]()

    rig.later.on_second = second
    assert rig.later.run(GRAPHICS) == 6
    assert len(rig.started) == 1 and rig.bar is None
    rig.starts()
    assert _kinds(tmp_path)[-2:] == ["EngineReplaced", "EngineIsBack"]


def test_what_is_soon_over_is_waited_for_without_a_question(tmp_path):
    """Typing, or a message on its way. If it is not over after half a minute, the question comes."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.would_lose = TYPING
    rig.loses_graphics(3)
    began = rig.later.now
    seen: list[float] = []

    def second(now: float) -> None:
        if rig.bar is not None and not seen:
            seen.append(now - began)
        if now >= began + 60:
            rig.would_lose = None

    rig.later.on_second = second
    assert rig.later.run(GRAPHICS) == 60
    assert seen == [5 + 31 + 1] and len(rig.started) == 1  # it came a second before it was seen here


def test_an_open_dialog_of_windows_is_not_cut_off(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.dialog = True
    rig.loses_graphics(3)
    closed_at = rig.later.now + 40
    rig.later.on_second = lambda now: setattr(rig, "dialog", now < closed_at)
    assert rig.later.run(GRAPHICS) == 40
    assert len(rig.started) == 1


def test_an_engine_that_came_up_meanwhile_is_left_alone(tmp_path):
    """The question to the page can take three seconds, and the old engine can die during them."""
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.loses_graphics(3)

    def asked():
        rig.crash()
        rig.starts()
        return None

    rig.guard._would_lose = asked
    rig.later.run(GRAPHICS)
    assert len(rig.started) == 1 and not rig.started[0].disposed
    assert "EngineReplaced" not in _kinds(tmp_path)


def test_the_watch_over_the_graphics_ends_with_its_engine_and_with_the_window(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.loses_graphics(3)
    rig.crash()
    rig.starts()
    rig.later.run(GRAPHICS)
    assert len(rig.started) == 1  # the one after the crash, and no other

    closing = _Rig(tmp_path)
    closing.guard.attach()
    closing.loses_graphics(3)
    closing.guard.stop()
    closing.later.run(GRAPHICS)
    assert closing.started == []


def test_another_loss_while_the_page_is_waited_for_changes_nothing(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.would_lose = PICTURE
    rig.loses_graphics(3)
    began = rig.later.now

    def second(now: float) -> None:
        if now == began + 7200:
            rig.loses_graphics()
        if now >= began + 7300:
            rig.would_lose = None

    rig.later.on_second = second
    assert rig.later.run(GRAPHICS) == 7300
    assert len(rig.started) == 1 and rig.bars == [PICTURE[0]] and rig.bar is None


@pytest.mark.parametrize(
    "answer, would_lose",
    [
        ({"what": "an attached file or picture", "passing": False}, PICTURE),
        ({"what": "what you are typing", "passing": True}, TYPING),
        (None, None),
        ("a page of another version", None),
        ({"what": ""}, None),
    ],
)
def test_the_page_is_asked_what_it_would_lose(tmp_path, answer, would_lose):
    asked = []
    window = SimpleNamespace(evaluate_js=lambda js: asked.append(js) or answer)
    guard = WebViewGuard(window, "http://127.0.0.1:9999/", tmp_path, webview_storage_dir(tmp_path))
    assert guard._would_lose() == would_lose
    assert "wouldLose" in asked[0]


def test_a_page_that_does_not_answer_holds_nothing_up(tmp_path, monkeypatch):
    monkeypatch.setattr("bridge.webview_guard.ASK_TIMEOUT_S", 0.05)
    never = threading.Event()
    window = SimpleNamespace(evaluate_js=lambda js: never.wait(20))
    guard = WebViewGuard(window, "http://127.0.0.1:9999/", tmp_path, webview_storage_dir(tmp_path))
    try:
        assert guard._would_lose() is None
    finally:
        never.set()


def test_after_a_quiet_time_the_page_about_the_crash_leads_back_by_itself(tmp_path):
    rig = _Rig(tmp_path)
    rig.guard.attach()
    rig.later.now += 500
    rig.crash()
    core = rig.starts()
    rig.later.now += 5
    rig.crash(core)  # again right away: going back by itself might be what makes it crash
    first, second = rig.pages
    assert "goes back to Bridge by itself" in first and "goes back to Bridge by itself" not in second
    assert "GO_BACK_MS = 4000" in first and "GO_BACK_MS = 0" in second


def test_the_panel_says_when_the_next_try_comes():
    assert [_in_words(s) for s in (2.0, 60.0, 300.0)] == ["2 seconds", "60 seconds", "5 minutes"]


@pytest.mark.parametrize(
    "state, station, connected, seconds",
    [(0, "RDP-Tcp#117", 100, 20.0), (4, "", 100, None), (0, "Console", 100, float("inf")), (0, "RDP-Tcp#3", 0, float("inf"))],
)
def test_how_long_somebody_is_connected(state, station, connected, seconds):
    info = _WTSINFOW(State=state, WinStationName=station, ConnectTime=connected * 10**7, CurrentTime=120 * 10**7)
    assert _connected_for(info) == seconds


@pytest.mark.skipif(os.name != "nt", reason="Windows: Remote Desktop")
def test_seconds_connected_answers_and_never_raises(monkeypatch):
    seconds = seconds_connected()
    assert seconds is None or seconds >= 0
    monkeypatch.setattr("bridge.webview_guard.ctypes.WinDLL", lambda *a, **k: (_ for _ in ()).throw(OSError("no")))
    assert seconds_connected() == float("inf")

def test_js_api_open_crash_log_creates_logs_dir_and_opens(tmp_path, monkeypatch):
    api = _JsApi(tmp_path)
    opened: list[str] = []
    monkeypatch.setattr(system, "open_path", lambda p: opened.append(str(p)))

    # When crashes.jsonl does not exist yet, opens the logs directory
    res1 = api.open_crash_log()
    assert res1["ok"] is True
    assert Path(res1["path"]) == tmp_path / "logs"
    assert (tmp_path / "logs").is_dir()

    # When crashes.jsonl exists, opens the file directly
    log = crash_log_path(tmp_path)
    log.write_text("{}\n", encoding="utf-8")
    res2 = api.open_crash_log()
    assert res2["ok"] is True
    assert Path(res2["path"]) == log
    assert opened == [str(tmp_path / "logs"), str(log)]


def test_diff_js_trims_prefix_suffix_and_caps_preview_lines():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    diff_js = (
        Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js" / "diff.js"
    ).as_uri()
    script = f"""
import {{ diffStats, renderDiff, DIFF_PREVIEW_LINES }} from {json.dumps(diff_js)};

// Minimal DOM shim for renderDiff
class El {{
  constructor(tag) {{
    this.tagName = tag;
    this.className = "";
    this.children = [];
    this.listeners = {{}};
    this._text = "";
  }}
  set textContent(v) {{
    this._text = String(v);
    if (v === "") this.children = [];
  }}
  get textContent() {{ return this._text; }}
  appendChild(c) {{
    if (c.isFrag) this.children.push(...c.children);
    else this.children.push(c);
    return c;
  }}
  addEventListener(ev, fn) {{ this.listeners[ev] = fn; }}
}}
globalThis.document = {{
  createElement: (tag) => new El(tag),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
}};

// 1. Small edit in a 520-line file (520*522 > 250000) must produce minimal hunk, not full-file dump
const oldLines = Array.from({{ length: 520 }}, (_, i) => `line ${{i + 1}}`);
const newLines = [...oldLines.slice(0, 300), "inserted 1", "inserted 2", "inserted 3", ...oldLines.slice(301)];
const smallEdit = {{ old_text: oldLines.join("\\n"), new_text: newLines.join("\\n") }};
const stats = diffStats(smallEdit);
if (stats.adds !== 3 || stats.dels !== 1) {{
  throw new Error("Expected +3 -1, got " + JSON.stringify(stats));
}}
const block = renderDiff(smallEdit);
const diffRows = block.children.filter((c) => c.className.startsWith("diff-line "));
if (diffRows.length > 15) {{
  throw new Error("Expected compact hunk, got " + diffRows.length + " rows");
}}

// 2. Large brand-new file (400 lines) is capped to DIFF_PREVIEW_LINES with Show full diff button
const bigAdd = {{ old_text: "", new_text: Array.from({{ length: 400 }}, (_, i) => `new ${{i + 1}}`).join("\\n") }};
const bigBlock = renderDiff(bigAdd);
const shownRows = bigBlock.children.filter((c) => c.className.startsWith("diff-line "));
const moreBar = bigBlock.children.find((c) => c.className === "tool-output-more");
if (shownRows.length !== DIFF_PREVIEW_LINES) {{
  throw new Error("Expected " + DIFF_PREVIEW_LINES + " preview rows, got " + shownRows.length);
}}
if (!moreBar) {{
  throw new Error("Expected truncation bar for large diff");
}}
// Clicking Show full diff expands all 400 rows
const btn = moreBar.children.find((c) => c.tagName === "button");
btn.listeners.click();
const expandedRows = bigBlock.children.filter((c) => c.className.startsWith("diff-line "));
if (expandedRows.length !== 400) {{
  throw new Error("Expected 400 rows after Show full diff, got " + expandedRows.length);
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node diff.js check failed:\n{proc.stdout}\n{proc.stderr}"


@pytest.mark.parametrize("value, expected", [
    ("--remote-debugging-port=0", None),
    ("--remote-debugging-port=9222 --disable-renderer-accessibility", "--disable-renderer-accessibility"),
    ("--remote-debugging-pipe --foo", "--foo"),
    ("--remote-debugging-pipe=cbor --foo", "--foo"),
    ("--remote-debugging-portal --foo", "--remote-debugging-portal --foo"),
    ("--foo", "--foo"),
])
def test_strip_debugging_switches(value, expected):
    env = {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": value}
    strip_debugging_switches(env)
    assert env.get("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS") == expected


def test_strip_debugging_switches_returns_whether_removed():
    env = {"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--remote-debugging-port=0"}
    assert strip_debugging_switches(env) is True
    assert strip_debugging_switches(env) is False
    assert strip_debugging_switches({"WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--foo"}) is False
