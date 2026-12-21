from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge.app import _JsApi, _parse_args
from bridge.webview_guard import (
    DISABLE_RENDERER_ACCESSIBILITY_FLAG,
    CrashBudget,
    CrashRecord,
    WebViewGuard,
    configure_webview_env,
    crash_log_path,
    crashpad_reports_dir,
    decode_exit_code,
    is_renderer_accessibility_disabled,
    load_guard_state,
    persist_accessibility_fallback,
    record_crash,
    render_error_html,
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
        recovered_browser=False,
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


def test_crash_budget_sliding_window_and_reset():
    now = [100.0]
    budget = CrashBudget(max_restarts=2, window_seconds=30.0, clock=lambda: now[0])
    assert budget.allow() is True
    now[0] = 110.0
    assert budget.allow() is True
    now[0] = 120.0
    assert budget.allow() is False
    # After window elapses, restarts are permitted again
    now[0] = 135.0
    assert budget.allow() is True
    budget.reset()
    assert budget.allow() is True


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
        recovered_browser=True,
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


def test_webview_guard_browser_exit_triggers_fallback_when_budget_exhausted(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", raising=False)
    core = _FakeCore()
    wv = _FakeWebView(core=core)
    controls = _FakeControls()
    controls.Add(wv)
    form = SimpleNamespace(
        webview=wv,
        browser=None,
        Controls=controls,
        IsDisposed=False,
        InvokeRequired=False,
    )
    window = SimpleNamespace(native=form, real_url="http://127.0.0.1:9999/?token=t", html=None)
    budget = CrashBudget(max_restarts=0, window_seconds=30.0)
    guard = WebViewGuard(
        window, window.real_url, tmp_path, webview_storage_dir(tmp_path), budget=budget
    )
    fallback_calls: list[CrashRecord] = []
    guard._show_native_fallback = lambda _f, rec: fallback_calls.append(rec)

    guard.attach()
    core.ProcessFailed.fire(
        core,
        SimpleNamespace(
            ProcessFailedKind="BrowserProcessExited",
            Reason="Unexpected",
            ExitCode=-2147483645,
            ProcessDescription="Browser",
            FailureSourceModulePath="msedge.dll",
        ),
    )
    assert wv.disposed is True
    assert wv not in controls.items
    assert len(fallback_calls) == 1
    assert fallback_calls[0].kind == "BrowserProcessExited"
    assert "STATUS_BREAKPOINT" in fallback_calls[0].exit_label


def test_js_api_open_crash_log_creates_logs_dir_and_opens(tmp_path, monkeypatch):
    api = _JsApi(tmp_path)
    opened: list[str] = []
    monkeypatch.setattr(os, "startfile", lambda p: opened.append(p), raising=False)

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
    if os.name == "nt":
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
