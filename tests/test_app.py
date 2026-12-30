from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime
from pathlib import Path

import pytest
from aiohttp import test_utils

from bridge import system
from bridge.adapters.agy import AgyAdapter
from bridge.adapters.claude_front import ClaudeFront
from bridge.adapters.fake import FakeAdapter
from bridge.app import (
    _forget_venv,
    _JsApi,
    close_stderr_log,
    resolve_adapters,
    resolve_claude_limits,
    resolve_codex_tracker,
    resolve_opencode_limits,
    resolve_vibe_limits,
    setup_stderr_log,
)
from bridge.ledger import Ledger
from bridge.server import Hooks, build_app, make_manager

PRICES = Path(__file__).resolve().parent.parent / "bridge" / "prices.json"


def test_resolve_adapters_fake_mode():
    adapters, unavailable = resolve_adapters(fake=True, which=lambda _name: None)
    assert list(adapters.keys()) == ["fake"]
    assert isinstance(adapters["fake"], FakeAdapter)
    assert unavailable == {}


def test_resolve_adapters_both_present():
    paths = {"claude": r"C:\bin\claude.exe", "agy": r"C:\bin\agy.exe"}
    adapters, unavailable = resolve_adapters(fake=False, which=paths.get)
    assert set(adapters.keys()) == {"claude", "agy"}
    assert isinstance(adapters["claude"], ClaudeFront)
    assert isinstance(adapters["agy"], AgyAdapter)
    assert unavailable == {}


def test_resolve_adapters_agy_missing_records_unavailable():
    paths = {"claude": r"C:\bin\claude.exe"}
    adapters, unavailable = resolve_adapters(fake=False, which=paths.get)
    assert list(adapters.keys()) == ["claude"]
    assert "agy" in unavailable
    assert "PATH" in unavailable["agy"]


def test_resolve_adapters_both_missing_still_succeeds():
    adapters, unavailable = resolve_adapters(fake=False, which=lambda _name: None)
    assert adapters == {}
    assert set(unavailable.keys()) == {"claude", "agy"}
    assert "PATH" in unavailable["claude"]
    assert "PATH" in unavailable["agy"]


def test_setup_stderr_log_redirects_when_no_console(tmp_path):
    original = sys.stderr
    redirect = setup_stderr_log(tmp_path, has_console=lambda: False)
    try:
        assert redirect is not None
        assert redirect.path.parent == tmp_path / "logs"
        assert redirect.path.name.startswith("bridge_")
        assert redirect.path.suffix == ".log"
        assert sys.stderr is redirect.log_file
        print("windowless error line", file=sys.stderr, flush=True)
    finally:
        close_stderr_log(redirect)

    assert sys.stderr is original
    assert "windowless error line" in redirect.path.read_text(encoding="utf-8")


def test_setup_stderr_log_noop_when_console_present(tmp_path):
    original = sys.stderr
    redirect = setup_stderr_log(tmp_path, has_console=lambda: True)
    assert redirect is None
    assert sys.stderr is original
    assert not (tmp_path / "logs").exists()


def test_has_console_false_when_stderr_is_none(monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    assert system.has_console() is False


def test_harnesses_op_exposes_unavailable_harnesses(tmp_path):
    async def run():
        data_dir = tmp_path / "app"
        gui_dir = tmp_path / "gui"
        gui_dir.mkdir(parents=True)
        (gui_dir / "index.html").write_text("<html></html>", encoding="utf-8")

        adapters, unavailable = resolve_adapters(
            fake=False, which=lambda name: r"C:\bin\claude.exe" if name == "claude" else None
        )
        hooks = Hooks()
        hooks.unavailable_harnesses.update(unavailable)
        ledger = Ledger(data_dir / "ledger.sqlite", PRICES)
        manager = make_manager(data_dir, adapters, ledger, hooks)
        await manager.recover_after_restart()
        app = build_app(manager, ledger, hooks, "tok", gui_dir, data_dir)

        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=tok") as ws:
                await ws.send_json({"id": "1", "op": "harnesses"})
                reply = await asyncio.wait_for(ws.receive_json(), timeout=3.0)
                assert reply["ok"] is True
                res = reply["result"]
                assert "claude" in res["harnesses"]
                assert "agy" not in res["harnesses"]
                assert "agy" in res["unavailable"]
                assert "PATH" in res["unavailable"]["agy"]
        await manager.stop_all()

    asyncio.run(run())


def test_js_api_open_file_uses_settings_and_handles_errors(tmp_path, monkeypatch):
    import bridge.app as app_mod

    api = _JsApi(tmp_path)
    bad = api.open_file("file://server/share/a.txt")
    assert bad["ok"] is False
    assert "UNC" in bad["error"]

    sample = tmp_path / "doc.txt"
    sample.write_text("hi", encoding="utf-8")
    seen: list[tuple[str, dict]] = []

    def fake_open(uri: str, cfg: dict):
        seen.append((uri, cfg))
        return {"opener": "notepad", "path": str(sample)}

    monkeypatch.setattr(app_mod, "open_file_uri", fake_open)
    good = api.open_file(sample.resolve().as_uri())
    assert good == {"ok": True, "opener": "notepad", "path": str(sample)}
    assert seen and seen[0][1]["by_extension"][".txt"] == "notepad"


def test_js_api_save_and_pick_markdown_files(tmp_path):
    class StubWindow:
        def __init__(self, reply):
            self.reply = reply
            self.calls = []

        def create_file_dialog(self, dialog_type, **kwargs):
            self.calls.append((dialog_type, kwargs))
            return self.reply

    api = _JsApi(tmp_path)
    # Without window attached
    assert api.save_markdown_file("a.md", "hi")["ok"] is False
    assert api.pick_markdown_files() == []

    # Save dialog returning a string path
    out_file = tmp_path / "exported.md"
    win_save = StubWindow(str(out_file))
    api.attach(win_save)
    res = api.save_markdown_file("dir/my-agent", "---\nname: my-agent\n---\nBody\n")
    assert res == {"ok": True, "path": str(out_file)}
    assert out_file.read_text(encoding="utf-8") == "---\nname: my-agent\n---\nBody\n"
    assert win_save.calls[0][1]["save_filename"] == "my-agent.md"

    # Cancelled save dialog
    api.attach(StubWindow(None))
    cancelled = api.save_markdown_file("a.md", "hi")
    assert cancelled == {"ok": False, "cancelled": True}

    # Pick markdown files reads UTF-8 content
    src1 = tmp_path / "one.md"
    src1.write_text("---\nname: one\n---\nHi\n", encoding="utf-8")
    src2 = tmp_path / "missing.md"
    win_pick = StubWindow((str(src1), str(src2)))
    api.attach(win_pick)
    picked = api.pick_markdown_files()
    assert len(picked) == 2
    assert picked[0]["filename"] == "one.md"
    assert picked[0]["content"] == "---\nname: one\n---\nHi\n"
    assert picked[1]["filename"] == "missing.md"
    assert "error" in picked[1]


@pytest.mark.skipif(os.name != "nt", reason="Windows: the taskbar")
def test_relaunch_command_and_window_hwnd_helpers(tmp_path):
    from bridge.taskbar import _relaunch_command, _window_hwnd

    repo = tmp_path / "bridge_repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='bridge'\n", encoding="utf-8")

    uv_exe = tmp_path / "uv.exe"
    uvw_exe = tmp_path / "uvw.exe"
    uv_exe.write_bytes(b"")
    uvw_exe.write_bytes(b"")

    cmd_direct = _relaunch_command(
        repo=repo,
        which=lambda name: str(uvw_exe) if name == "uvw" else None,
    )
    assert cmd_direct == f'"{uvw_exe}" run --project "{repo.resolve()}" bridge'

    cmd_sibling = _relaunch_command(
        repo=repo,
        which=lambda name: str(uv_exe) if name == "uv" else None,
    )
    assert cmd_sibling == f'"{uvw_exe}" run --project "{repo.resolve()}" bridge'

    assert _relaunch_command(repo=repo, which=lambda _name: None) is None

    no_proj = tmp_path / "empty_dir"
    no_proj.mkdir()
    assert (
        _relaunch_command(
            repo=no_proj,
            which=lambda name: str(uvw_exe) if name == "uvw" else None,
        )
        is None
    )

    class _FakeIntPtr:
        def ToInt64(self) -> int:
            return 123456

    class _FakeNative:
        Handle = _FakeIntPtr()

    class _FakeWindow:
        native = _FakeNative()

    assert _window_hwnd(_FakeWindow()) == 123456
    assert _window_hwnd(None, finder=lambda _t: 654321) == 654321


@pytest.mark.skipif(os.name != "nt", reason="Windows: the taskbar")
def test_stamp_window_taskbar_properties_roundtrip_and_nonfatal():
    import ctypes
    import os
    from bridge.app import APP_ID
    from bridge.taskbar import _read_window_app_id, _stamp_window_taskbar_props

    # Invalid HWND must fail softly (never raise)
    assert _stamp_window_taskbar_props(0) is False

    if os.name != "nt":
        return

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.CreateWindowExW.argtypes = (
        ctypes.c_uint32,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    )
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.DestroyWindow.argtypes = (ctypes.c_void_p,)
    user32.DestroyWindow.restype = ctypes.c_int

    hwnd = user32.CreateWindowExW(
        0, "STATIC", "BridgeTestWin", 0, 0, 0, 10, 10, None, None, None, None
    )
    assert hwnd
    try:
        ok = _stamp_window_taskbar_props(
            int(hwnd),
            app_id=APP_ID,
            relaunch_command=r'"C:\bin\uvw.exe" run --project "E:\dev\bridge" bridge',
            display_name="Bridge",
            icon_resource=r"E:\dev\bridge\bridge\gui\bridge.ico,0",
        )
        assert ok is True
        assert _read_window_app_id(int(hwnd)) == APP_ID
    finally:
        user32.DestroyWindow(hwnd)


def test_main_sets_app_id_before_gui_initialization(monkeypatch, tmp_path):
    import bridge.app as app_mod

    order: list[str] = []

    monkeypatch.setattr(system, "hold_bridge", lambda: order.append("job"))
    monkeypatch.setattr(system, "name_app", lambda _id: order.append("app_id"))
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(app_mod, "resolve_adapters", lambda **_kw: ({}, {}))

    class _StopEarly(Exception):
        pass

    def _fake_prepare_engine(*_a):
        order.append("webview_env")
        raise _StopEarly()

    monkeypatch.setattr(system, "prepare_engine", _fake_prepare_engine)

    with pytest.raises(_StopEarly):
        app_mod.main(["--data-dir", str(tmp_path)])

    assert "app_id" in order
    assert "webview_env" in order
    assert order.index("app_id") < order.index("webview_env")


def _main_without_a_window(monkeypatch, order: list[str], *, stopping_takes: float = 0.0):
    """Bridge's `main` with everything real but the harnesses and the window, which ends at once."""
    import bridge.app as app_mod
    import bridge.server as server_mod

    class _Manager(server_mod.Manager):
        async def recover_after_restart(self):
            order.append("load the chats")
            await super().recover_after_restart()

        async def stop_all(self):
            await asyncio.sleep(stopping_takes)
            await super().stop_all()
            order.append("chats stopped")

    class _WindowClosed(Exception):
        pass

    def _window(*_a):
        order.append("window")
        raise _WindowClosed

    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(system, "name_app", lambda _id: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(app_mod, "resolve_adapters", lambda **_kw: ({}, {}))
    monkeypatch.setattr(system, "prepare_engine", _window)
    monkeypatch.setattr(server_mod, "Manager", _Manager)

    def run(data_dir: Path) -> int | None:
        try:
            return app_mod.main(["--offscreen", "--data-dir", str(data_dir)])
        except _WindowClosed:
            return None

    return app_mod, run


def test_main_keeps_its_place_until_the_last_chat_is_closed(monkeypatch, tmp_path):
    """Also when that takes longer than closing the window waits for it: letting go then put two
    Bridges into the same chat logs again (found by review, ON-040)."""
    import gc
    import time

    from bridge.one_bridge import Place

    order: list[str] = []
    app_mod, run = _main_without_a_window(monkeypatch, order, stopping_takes=1.0)
    monkeypatch.setattr(app_mod, "CLOSE_PATIENCE_S", 0.1)
    assert run(tmp_path) is None
    gc.collect()  # nothing but the thread that still closes the chats holds on to it
    assert order == ["load the chats", "window"]
    until = time.monotonic() + 10
    while not Place(tmp_path).take():
        assert time.monotonic() < until
        time.sleep(0.02)
    assert order == ["load the chats", "window", "chats stopped"]


def test_main_ends_what_helpers_do_before_it_stops_the_chats(monkeypatch, tmp_path):
    """Else a helper that is at work would say that its chat was stopped, and not that Bridge was closed (ON-039)."""
    from bridge.helpers import HelperDesk

    order: list[str] = []
    _app, run = _main_without_a_window(monkeypatch, order)

    async def close(self):
        order.append("helpers ended")

    monkeypatch.setattr(HelperDesk, "close", close)
    assert run(tmp_path) is None
    assert order[:4] == ["load the chats", "window", "helpers ended", "chats stopped"]


def test_main_writes_down_why_no_chat_can_start(monkeypatch, tmp_path, capsys):
    """Bridge opens all the same, and every chat says it too."""
    _app, run = _main_without_a_window(monkeypatch, [])
    monkeypatch.setattr(system, "cannot_hold", lambda: "no bus")
    run(tmp_path)
    assert "bridge: chats cannot start here: no bus" in capsys.readouterr().err
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    run(tmp_path)
    assert "cannot start" not in capsys.readouterr().err


def test_the_next_bridge_gets_the_same_arguments(monkeypatch, tmp_path):
    """Whatever folder it is started in, and without the variables of this one."""
    from bridge.app import _arguments_again, _parse_args

    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.chdir(tmp_path)
    assert _arguments_again(_parse_args([]), tmp_path / "usual") == []
    assert _arguments_again(_parse_args(["--data-dir", "usual"]), Path("usual")) == []
    assert _arguments_again(_parse_args([]), tmp_path / "from BRIDGE_DATA_DIR") == ["--data-dir", str(tmp_path / "from BRIDGE_DATA_DIR")]
    given = ["--fake", "--offscreen", "--data-dir", "my data", "--enable-webview-accessibility"]
    again = ["--fake", "--offscreen", "--data-dir", str(tmp_path / "my data"), "--enable-webview-accessibility"]
    assert _arguments_again(_parse_args(given), Path("my data")) == again == _arguments_again(_parse_args(again), tmp_path / "my data")
    assert _arguments_again(_parse_args(["--disable-webview-accessibility"]), tmp_path / "usual") == ["--disable-webview-accessibility"]


def test_main_goes_away_when_another_bridge_is_open_on_the_folder(monkeypatch, tmp_path):
    from bridge.one_bridge import Place

    order: list[str] = []
    app_mod, run = _main_without_a_window(monkeypatch, order)
    shown = []
    monkeypatch.setattr(system, "show_window", lambda title, pid, data_dir: shown.append((title, pid, data_dir)) or "coming")
    other = Place(tmp_path, pid=4711)
    assert other.take()
    assert run(tmp_path) == 0
    assert shown == [("Bridge", 4711, tmp_path)] and order == []  # the chats were not touched
    other.leave()
    assert run(tmp_path) is None  # and the next start is an ordinary one
    assert order == ["load the chats", "window", "chats stopped"]


@pytest.mark.skipif(os.name != "nt", reason="Windows: Linux draws on no screen at all then")
def test_window_placement_offscreen_and_normal():
    assert system.window_options(True) == {"x": -32000, "y": -32000, "focus": False}
    assert system.window_options(False) == {}


def _run_main_to_webview_env(monkeypatch, argv):
    import bridge.app as app_mod

    seen: dict = {"app_ids": [], "hooks": []}
    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(system, "name_app", seen["app_ids"].append)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(app_mod, "resolve_adapters", lambda **_kw: ({}, {}))

    class _RecordingHooks(app_mod.Hooks):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            seen["hooks"].append(self)

    monkeypatch.setattr(app_mod, "Hooks", _RecordingHooks)

    class _StopEarly(Exception):
        pass

    def _stop(*_a):
        raise _StopEarly()

    monkeypatch.setattr(system, "prepare_engine", _stop)
    with pytest.raises(_StopEarly):
        app_mod.main(argv)
    return seen


def test_main_offscreen_uses_test_app_id_and_no_flash_hook(monkeypatch, tmp_path):
    seen = _run_main_to_webview_env(monkeypatch, ["--offscreen", "--data-dir", str(tmp_path)])
    assert seen["app_ids"] == ["Bridge.Test"]
    assert seen["hooks"][0].needs_you_hook is None


def test_main_without_offscreen_keeps_desktop_app_id_and_flash_hook(monkeypatch, tmp_path):
    seen = _run_main_to_webview_env(monkeypatch, ["--data-dir", str(tmp_path)])
    assert seen["app_ids"] == ["Bridge.Desktop"]
    assert seen["hooks"][0].needs_you_hook is not None


@pytest.mark.skipif(os.name != "nt", reason="Windows: the taskbar")
def test_apply_tool_window_style_never_raises_on_bad_hwnd():
    from bridge.taskbar import _apply_tool_window_style

    assert _apply_tool_window_style(0) is False


def test_resolve_adapters_opencode_present():
    from bridge.adapters.opencode import OpencodeAdapter

    paths = {
        "claude": r"C:\bin\claude.exe",
        "agy": r"C:\bin\agy.exe",
        "opencode": r"C:\bin\opencode.exe",
    }
    adapters, unavailable = resolve_adapters(fake=False, which=paths.get)
    assert set(adapters.keys()) == {"claude", "agy", "opencode"}
    assert isinstance(adapters["opencode"], OpencodeAdapter)
    assert unavailable == {}


def test_resolve_adapters_opencode_absent_never_unavailable():
    paths = {"claude": r"C:\bin\claude.exe", "agy": r"C:\bin\agy.exe"}
    adapters, unavailable = resolve_adapters(fake=False, which=paths.get)
    assert set(adapters.keys()) == {"claude", "agy"}
    assert "opencode" not in unavailable
    adapters, unavailable = resolve_adapters(fake=False, which=lambda _name: None)
    assert "opencode" not in adapters and "opencode" not in unavailable


def test_resolve_adapters_opencode_shim_argv(tmp_path):
    shim_dir = tmp_path / "npm"
    real = shim_dir / "node_modules" / "opencode-ai" / "bin"
    real.mkdir(parents=True)
    exe = real / "opencode.exe"
    exe.write_bytes(b"")
    shim = shim_dir / "opencode.cmd"
    shim.write_text("@echo off\n", encoding="utf-8")
    paths = {"opencode": str(shim)}
    adapters, _unavailable = resolve_adapters(
        fake=False, which=paths.get, data_dir=tmp_path / "data"
    )
    argv = adapters["opencode"]._argv
    assert argv == [str(exe), "acp"]


def test_resolve_adapters_fake_ignores_opencode():
    adapters, unavailable = resolve_adapters(
        fake=True, which=lambda _n: r"C:\bin\opencode.exe"
    )
    assert list(adapters) == ["fake"] and unavailable == {}


def test_codex_tracker_only_when_on_path(tmp_path):
    ledger = Ledger(tmp_path / "ledger.sqlite", PRICES)
    found = {"codex": r"C:\bin\codex.exe"}.get
    assert resolve_codex_tracker(ledger, fake=True, which=found) is None
    assert resolve_codex_tracker(ledger, fake=False, which=lambda _name: None) is None
    tracker = resolve_codex_tracker(ledger, fake=False, which=found)
    assert tracker is not None
    assert tracker.argv == [r"C:\bin\codex.exe", "app-server"]


def test_vibe_only_when_installed(tmp_path):
    from bridge.adapters.vibe import VibeAdapter

    paths = {"claude": r"C:\bin\claude.exe", "vibe-app-server": r"C:\bin\vibe-app-server.exe"}
    limits = resolve_vibe_limits(tmp_path, fake=False, which=paths.get)
    assert (limits.argv, limits.folder) == ([r"C:\bin\vibe-app-server.exe"], tmp_path)
    adapters, _ = resolve_adapters(fake=False, which=paths.get, data_dir=tmp_path, vibe_limits=limits)
    assert list(adapters) == ["claude", "vibe"] and isinstance(adapters["vibe"], VibeAdapter)
    assert adapters["vibe"]._limits is limits and adapters["vibe"]._data_dir == tmp_path

    without = {"claude": r"C:\bin\claude.exe", "vibe": r"C:\bin\vibe.exe"}.get  # an older Vibe has no app server
    adapters, unavailable = resolve_adapters(fake=False, which=without)
    assert "vibe" not in adapters and "vibe" not in unavailable
    assert resolve_vibe_limits(tmp_path, fake=False, which=without) is None
    assert list(resolve_adapters(fake=True, which=paths.get)[0]) == ["fake"]
    assert resolve_vibe_limits(tmp_path, fake=True, which=paths.get) is None


def test_opencode_limits_only_where_it_is_installed(tmp_path):
    found = {"opencode": r"C:\bin\opencode.exe"}.get
    assert resolve_opencode_limits(fake=True, which=found) is None
    assert resolve_opencode_limits(fake=False, which=lambda _name: None) is None
    tracker = resolve_opencode_limits(fake=False, which=found)
    assert tracker is not None and tracker.home == tmp_path / "_isolated_opencode"


def test_claude_limits_only_with_claude_installed(tmp_path):
    found = {"claude": r"C:\bin\claude.exe"}.get
    assert resolve_claude_limits(tmp_path, fake=True, which=found) is None
    assert resolve_claude_limits(tmp_path, fake=False, which=lambda _name: None) is None
    tracker = resolve_claude_limits(tmp_path, fake=False, which=found)
    assert (tracker.cli_path, tracker.cwd) == (r"C:\bin\claude.exe", tmp_path)


def test_resolve_adapters_codex_only_when_installed():
    from bridge.adapters.codex import CodexAdapter

    paths = {"claude": r"C:\bin\claude.exe", "codex": r"C:\bin\codex.exe"}
    adapters, unavailable = resolve_adapters(fake=False, which=paths.get)
    assert isinstance(adapters["codex"], CodexAdapter)
    assert list(adapters) == ["claude", "codex"]
    adapters, unavailable = resolve_adapters(fake=False, which={"claude": r"C:\bin\claude.exe"}.get)
    assert "codex" not in adapters and "codex" not in unavailable
    adapters, _ = resolve_adapters(fake=True, which=paths.get)
    assert list(adapters) == ["fake"]


def test_another_computer_asks_for_the_usage(monkeypatch, tmp_path, capsys):
    """`bridge --share-usage`, which it runs over ssh: one line of JSON, and no Bridge has to be open (ON-044)."""
    import io
    import json

    import bridge.app as app_mod
    from bridge import share
    from bridge.ledger import Ledger

    monkeypatch.setattr(app_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("claude", "codex") else None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: pytest.fail("it writes no log"))
    monkeypatch.setattr(app_mod, "take_place", lambda *_a, **_k: pytest.fail("it takes nobody's place"))
    imported = []
    monkeypatch.setattr(app_mod.CodexImporter, "scan", lambda self: imported.append(1) or 0)
    desk, tower = tmp_path / "desk", tmp_path / "tower"
    said = {"model": "claude-x", "input": 1, "output": 1, "dollars": 2.0, "dollars_source": "reported"}
    Ledger(tower / "ledger.sqlite", app_mod.PRICES).record("s", "/x", "claude", None, said, datetime.now().timestamp())

    def ask(data_dir: Path, given: str) -> dict:
        monkeypatch.setattr(sys, "stdin", io.StringIO(given))
        assert app_mod.main(["--share-usage", "--data-dir", str(data_dir)]) == 0
        out, err = capsys.readouterr()
        assert out.count("\n") == 1 and err == ""
        return json.loads(out)

    first = ask(tower, "")
    assert first["month_by_harness"]["claude"]["dollars"] == 2.0 and list(first["month_by_harness"]) == ["claude", "codex"]
    assert imported == [1] and "refused" not in first and share.others(tower) == []

    ask(desk, json.dumps(first))
    assert [other["today"]["dollars"] for other in share.others(desk)] == [2.0]

    answer = ask(desk, json.dumps({**first, "version": 99}))
    assert "newer Bridge" in answer["refused"] and answer["month_by_harness"]["claude"]["turns"] == 0
    assert len(share.others(desk)) == 1


def test_the_command_for_another_computer_is_left_for_the_usual_data_only(monkeypatch, tmp_path):
    left: list[tuple[list[str], dict[str, str]]] = []
    app_mod, run = _main_without_a_window(monkeypatch, [])
    monkeypatch.setattr(system, "leave_command", lambda argv, variables: left.append((argv, variables)))
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.delenv("BRIDGE_DATA_DIR", raising=False)
    monkeypatch.setenv("UV", "/home/op/.local/bin/uv")
    monkeypatch.setenv("CODEX_HOME", "/home/op/codex")
    monkeypatch.delenv("VIBE_HOME", raising=False)
    run(tmp_path / "usual")  # off-screen, as a test does it
    assert left == []
    for given in ([], ["--data-dir", str(tmp_path / "another")], ["--fake"]):
        with pytest.raises(Exception):  # the window that ends at once
            app_mod.main(given)
    [(argv, variables)] = left
    assert argv == [str(Path("/home/op/.local/bin/uv")), "run", "--no-sync", "--quiet", "--project", str(app_mod.REPO), "bridge", "--share-usage", "--data-dir", str(tmp_path / "usual")]
    assert variables["CODEX_HOME"] == "/home/op/codex" and "PATH" in variables and "VIBE_HOME" not in variables


def test_a_chat_does_not_get_bridges_own_python(monkeypatch, tmp_path):
    """`uv run` puts it first on the PATH. A chat would miss the operator's packages, and `uv pip install` go into Bridge (ON-046)."""
    own, others = Path(sys.executable).parent, [str(tmp_path / "their own"), str(tmp_path / "bin")]
    monkeypatch.setenv("VIRTUAL_ENV", sys.prefix)
    monkeypatch.setenv("PATH", os.pathsep.join([str(own), *others]))
    _forget_venv()
    assert "VIRTUAL_ENV" not in os.environ and os.environ["PATH"] == os.pathsep.join(others)
    another = tmp_path / "another"  # the operator's own, from the terminal
    before = os.pathsep.join([str(another / own.name), *others])
    monkeypatch.setenv("VIRTUAL_ENV", str(another))
    monkeypatch.setenv("PATH", before)
    _forget_venv()
    assert os.environ["VIRTUAL_ENV"] == str(another) and os.environ["PATH"] == before


def test_no_place_goes_the_way_of_cannot_open(monkeypatch, tmp_path):
    import bridge.app as app_mod
    from bridge.one_bridge import NoPlace

    sentence = "Another Bridge is already open on this folder, but it did not answer. Close it, or end its process, and start Bridge again."

    def no_place(*_args, **_kwargs):
        raise NoPlace(sentence)

    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(system, "name_app", lambda _id: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(app_mod, "take_place", no_place)
    told: list[tuple[BaseException, object]] = []

    def cannot_open(exc, log):
        told.append((exc, log))
        return 1

    monkeypatch.setattr(system, "cannot_open", cannot_open)
    assert app_mod.main(["--offscreen", "--data-dir", str(tmp_path)]) == 1
    assert len(told) == 1 and isinstance(told[0][0], NoPlace) and str(told[0][0]) == sentence and told[0][1] is None


def test_a_second_start_while_the_first_loads_waits_and_then_comes_forward(monkeypatch, tmp_path):
    import threading
    import time
    from types import SimpleNamespace

    import bridge.app as app_mod
    import bridge.server as server_mod
    from bridge import system

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    data_path = tmp_path / "data"
    entered = threading.Event()
    release = threading.Event()
    closed = threading.Event()

    class _SlowManager(server_mod.Manager):
        async def recover_after_restart(self):
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            await super().recover_after_restart()

    class _Handlers(list):
        def __iadd__(self, fn):
            self.append(fn)
            return self

    window = SimpleNamespace(
        events=SimpleNamespace(before_show=_Handlers(), shown=_Handlers(), closed=_Handlers())
    )

    def create_window(*_args, **_kwargs):
        return window

    def start(*_args, **_kwargs):
        for handler in window.events.shown:
            handler()
        closed.wait(15)
        for handler in window.events.closed:
            handler()

    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(system, "name_app", lambda _id: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(app_mod, "resolve_adapters", lambda **_kw: ({}, {}))
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    monkeypatch.setattr(system, "prepare_engine", lambda *_args: "the window is fake")
    monkeypatch.setattr(system, "watch_window", lambda *_args: SimpleNamespace(stop=lambda: None))
    monkeypatch.setattr(system, "show_own_window", lambda: True)
    monkeypatch.setattr(app_mod.webview, "create_window", create_window)
    monkeypatch.setattr(app_mod.webview, "start", start)
    monkeypatch.setattr(server_mod, "Manager", _SlowManager)
    answers: list[str | None] = []
    real_show = system.show_window

    def showing(title, pid, data_dir):
        answer = real_show(title, pid, data_dir)
        answers.append(answer)
        return answer

    monkeypatch.setattr(system, "show_window", showing)
    first_result: list[int] = []
    second_result: list[int] = []

    first = threading.Thread(
        target=lambda: first_result.append(app_mod.main(["--fake", "--offscreen", "--data-dir", str(data_path)])),
        daemon=True,
    )
    first.start()
    try:
        assert entered.wait(5)
        second = threading.Thread(
            target=lambda: second_result.append(app_mod.main(["--fake", "--offscreen", "--data-dir", str(data_path)])),
            daemon=True,
        )
        second.start()
        until = time.monotonic() + 5
        while "wait" not in answers and second.is_alive() and time.monotonic() < until:
            time.sleep(0.02)
        assert "wait" in answers
        release.set()
        second.join(10)
        assert not second.is_alive() and second_result == [0]
        assert "coming" in answers and answers.index("wait") < answers.index("coming")
    finally:
        release.set()
        closed.set()
        first.join(15)
    assert first_result == [0]


def test_the_bell_does_not_answer_an_ask_it_does_not_know(monkeypatch, tmp_path):
    import threading

    import bridge.app as app_mod
    from bridge.doorbell import Doorbell, ring

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    monkeypatch.setattr(system, "show_own_window", lambda: True)
    ready = threading.Event()
    bell = Doorbell(tmp_path / "data", lambda asking: app_mod._bell_answer(asking, ready))
    bell.open()
    try:
        for asking in (
            {"ask": "window", "display": {}},
            {"ask": "start"},
            {"ask": "quit", "agreed": 0},
        ):
            assert ring(tmp_path / "data", asking, timeout=1.0) == {"said": "wait"}
        assert ring(tmp_path / "data", {"ask": "something else"}, timeout=1.0) is None
        ready.set()
        assert ring(tmp_path / "data", {"ask": "window", "display": {}}, timeout=1.0) == {"said": "coming"}
        assert ring(tmp_path / "data", {"ask": "something else"}, timeout=1.0) is None
    finally:
        bell.close()
