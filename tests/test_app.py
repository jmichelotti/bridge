from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest
from aiohttp import test_utils

from bridge import service, system
from bridge.adapters.agy import AgyAdapter
from bridge.adapters.claude_front import ClaudeFront
from bridge.adapters.fake import FakeAdapter
from bridge.service import (
    _forget_venv,
    close_stderr_log,
    resolve_adapters,
    resolve_claude_limits,
    resolve_codex_tracker,
    resolve_opencode_limits,
    resolve_vibe_limits,
    setup_stderr_log,
)
from bridge.window import _JsApi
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
                # `harness_ready` can come before the answer.
                while (reply := await asyncio.wait_for(ws.receive_json(), timeout=3.0)).get("id") != "1":
                    pass
                assert reply["ok"] is True
                res = reply["result"]
                assert "claude" in res["harnesses"]
                assert "agy" not in res["harnesses"]
                assert "agy" in res["unavailable"]
                assert "PATH" in res["unavailable"]["agy"]
        await manager.stop_all()

    asyncio.run(run())


def test_js_api_open_file_uses_settings_and_handles_errors(tmp_path, monkeypatch):
    import bridge.window as window_mod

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

    monkeypatch.setattr(window_mod, "open_file_uri", fake_open)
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


def _main_without_a_window(monkeypatch, order: list[str], *, stopping_takes: float = 0.0):
    """Bridge's `main` with everything real but the harnesses and the window, which ends at once."""
    import threading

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

    class _Host:
        failed = False
        unexplained = None

        def __init__(self, url, wanted, on_gone):
            self.wanted, self.on_gone = wanted, on_gone

        @property
        def is_open(self):
            return False

        def open(self, display):
            order.append("window")
            if self.wanted.until_closed:
                threading.Timer(0.05, self.on_gone).start()

        def needs_you(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(service, "_forget_venv", lambda: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(service, "resolve_adapters", lambda **_kw: ({}, {}))
    monkeypatch.setattr(server_mod, "Manager", _Manager)
    monkeypatch.setattr(service, "WindowHost", _Host)

    def run(data_dir: Path) -> int:
        return app_mod.main(["--offscreen", "--data-dir", str(data_dir)])

    return app_mod, run


def test_main_keeps_its_place_until_the_last_chat_is_closed(monkeypatch, tmp_path):
    """Also when that takes time: letting go before the last chat stops would put two Bridges into one log (ON-040)."""
    from bridge.one_bridge import Place

    order: list[str] = []
    _app, run = _main_without_a_window(monkeypatch, order, stopping_takes=0.2)
    assert run(tmp_path) == 0
    assert order == ["load the chats", "window", "chats stopped"]
    place = Place(tmp_path)
    assert place.take()
    place.leave()


def test_main_ends_what_helpers_do_before_it_stops_the_chats(monkeypatch, tmp_path):
    """Else a helper that is at work would say that its chat was stopped, and not that Bridge was closed (ON-039)."""
    from bridge.helpers import HelperDesk

    order: list[str] = []
    _app, run = _main_without_a_window(monkeypatch, order)

    async def close(self):
        order.append("helpers ended")

    monkeypatch.setattr(HelperDesk, "close", close)
    assert run(tmp_path) == 0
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
    from bridge.app import _parse_args, _wanted

    def again(given: list[str], data_path: Path, window_open: bool = False) -> list[str]:
        return service._arguments_again(_wanted(_parse_args(given), data_path), window_open)

    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.chdir(tmp_path)
    background, usual = ["--background"], tmp_path / "usual"
    assert again(background, usual) == ["--start"]
    assert again(background, usual, window_open=True) == []
    assert again(background + ["--data-dir", "usual"], Path("usual")) == ["--start"]
    assert again(background, tmp_path / "from BRIDGE_DATA_DIR") == ["--start", "--data-dir", str(tmp_path / "from BRIDGE_DATA_DIR")]
    fake = ["--fake", "--background", "--data-dir", "usual"]  # made-up tools keep their folder by name, and get no window
    assert again(fake, usual, window_open=True) == ["--fake", "--start", "--data-dir", str(usual)]
    given = ["--fake", "--offscreen", "--data-dir", "my data", "--enable-webview-accessibility"]
    then = ["--fake", "--offscreen", "--data-dir", str(tmp_path / "my data"), "--enable-webview-accessibility"]
    assert again(given, Path("my data")) == then == again(then, tmp_path / "my data")
    assert again(["--background", "--disable-webview-accessibility"], tmp_path / "usual") == ["--start", "--disable-webview-accessibility"]
    assert again(["--until-closed"], tmp_path / "usual") == ["--until-closed"]
    # Left out where it is the usual folder, the next made-up Bridge would refuse to start.
    assert again(["--fake", "--background", "--data-dir", "usual"], Path("usual")) == ["--fake", "--start", "--data-dir", str(tmp_path / "usual")]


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
    assert run(tmp_path) == 0  # and the next start is an ordinary one
    assert order == ["load the chats", "window", "chats stopped"]


@pytest.mark.skipif(os.name != "nt", reason="Windows: Linux draws on no screen at all then")
def test_window_placement_offscreen_and_normal():
    assert system.window_options(True) == {"x": -32000, "y": -32000, "focus": False}
    assert system.window_options(False) == {}


def test_the_argument_flags_for_the_background_and_until_closed(tmp_path, monkeypatch):
    from bridge.app import _parse_args

    defaults = _parse_args([])
    assert defaults.background is False and defaults.until_closed is False
    assert _parse_args(["--background", "--data-dir", str(tmp_path)]).background is True
    assert _parse_args(["--until-closed"]).until_closed is True
    for contradiction in (["--fake", "--background"], ["--background", "--until-closed"], ["--background", "--browser"]):
        with pytest.raises(SystemExit):
            _parse_args(contradiction)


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
    import bridge.service as service_mod
    from bridge import share
    from bridge.ledger import Ledger

    monkeypatch.setattr(service_mod.shutil, "which", lambda name: f"/usr/bin/{name}" if name in ("claude", "codex") else None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: pytest.fail("it writes no log"))
    monkeypatch.setattr(app_mod, "take_place", lambda *_a, **_k: pytest.fail("it takes nobody's place"))
    imported = []
    monkeypatch.setattr(service_mod.CodexImporter, "scan", lambda self: imported.append(1) or 0)
    desk, tower = tmp_path / "desk", tmp_path / "tower"
    said = {"model": "claude-x", "input": 1, "output": 1, "dollars": 2.0, "dollars_source": "reported"}
    Ledger(tower / "ledger.sqlite", service_mod.PRICES).record("s", "/x", "claude", None, said, datetime.now().timestamp())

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

    class _Fails:
        def __init__(self, url, wanted, on_gone):
            pass

        def open(self, display):
            raise RuntimeError("the window that ends at once")

        def close(self):
            pass

    run(tmp_path / "usual")  # off-screen, as a test does it
    assert left == []
    monkeypatch.setattr(service, "WindowHost", _Fails)
    for given in (["--until-closed"], ["--until-closed", "--data-dir", str(tmp_path / "another")], ["--fake"]):
        with pytest.raises(Exception):
            app_mod.main(given)
    [(argv, variables)] = left
    assert argv == [str(Path("/home/op/.local/bin/uv")), "run", "--no-sync", "--quiet", "--project", str(service.REPO), "bridge", "--share-usage", "--data-dir", str(tmp_path / "usual")]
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

    import bridge.app as app_mod
    import bridge.server as server_mod
    from bridge import system

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    data_path = tmp_path / "data"
    entered = threading.Event()
    release = threading.Event()
    opened = threading.Event()
    hosts: list = []

    class _SlowManager(server_mod.Manager):
        async def recover_after_restart(self):
            entered.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            await super().recover_after_restart()

    class _Host:
        failed = False
        unexplained = None

        def __init__(self, url, wanted, on_gone):
            self.on_gone = on_gone
            hosts.append(self)

        @property
        def is_open(self):
            return opened.is_set() and not getattr(self, "closed", False)

        def open(self, display):
            opened.set()

        def needs_you(self):
            pass

        def close(self):
            self.closed = True

    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(service, "_forget_venv", lambda: None)
    monkeypatch.setattr(service, "_leave_command", lambda _p: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(service, "resolve_adapters", lambda **_kw: ({}, {}))
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    monkeypatch.setattr(server_mod, "Manager", _SlowManager)
    monkeypatch.setattr(service, "WindowHost", _Host)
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
        if hosts:
            hosts[0].on_gone()
        first.join(15)
    assert first_result == [0]


def test_the_bell_does_not_answer_an_ask_it_does_not_know(monkeypatch, tmp_path):
    import threading
    import time

    import bridge.app as app_mod
    from bridge.doorbell import ring

    run_dir = tmp_path / "run"
    run_dir.mkdir()
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(run_dir))
    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(service, "_forget_venv", lambda: None)
    monkeypatch.setattr(service, "_leave_command", lambda _p: None)
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)

    class _Host:
        def __init__(self, url, wanted, on_gone):
            self.opened: list[dict] = []

        @property
        def is_open(self):
            return bool(self.opened)

        def open(self, display):
            self.opened.append(dict(display))

        def needs_you(self):
            pass

        def close(self):
            pass

    hosts: list[_Host] = []

    def make_host(url, wanted, on_gone):
        host = _Host(url, wanted, on_gone)
        hosts.append(host)
        return host

    monkeypatch.setattr(service, "WindowHost", make_host)
    data = tmp_path / "data"
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(app_mod.main(["--fake", "--background", "--data-dir", str(data)])), daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 15
        while ring(data, {"ask": "start"}, timeout=0.5) != {"said": "open"}:
            assert time.monotonic() < until
            time.sleep(0.05)

        def said(ask):  # asked again, as whoever rings does: a Bridge that is busy for a moment does not answer
            until = time.monotonic() + 15
            while (reply := ring(data, ask, timeout=2.0)) is None:
                assert time.monotonic() < until
            return reply

        assert ring(data, {"ask": "something else"}, timeout=1.0) is None
        assert said({"ask": "window", "display": {}}) == {"said": "coming"}
        assert said({"ask": "quit", "agreed": 0}) == {"said": "quitting"}
        thread.join(15)
        assert not thread.is_alive() and result == [0]
    finally:
        if thread.is_alive():
            ring(data, {"ask": "quit", "agreed": 99}, timeout=2.0)
            thread.join(10)


# ---- `bridge` by itself: a small program that asks the Bridge that runs (Task 4) ----


class _Started:
    """Stands in for the process that `system.start_detached` gives."""

    def __init__(self, code: int | None = None) -> None:
        self.code, self.ended = code, []

    def poll(self):
        return self.code

    def terminate(self):
        self.ended.append("terminate")
        self.code = 0

    def kill(self):
        self.ended.append("kill")
        self.code = -9

    def wait(self, timeout=None):
        return self.code


@pytest.fixture
def _starter(monkeypatch, tmp_path):
    """The small program with nothing real around it: what it started, what it asked, and what it showed."""
    import bridge.app as app_mod

    said: dict = {"starts": [], "shown": [], "process": _Started()}

    def start_detached(argv, folder):
        said["starts"].append((argv, folder))
        return said["process"]

    monkeypatch.delenv("BRIDGE_DATA_DIR", raising=False)
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "usual")
    monkeypatch.setattr(system, "start_detached", start_detached)
    monkeypatch.setattr(system, "start_background", lambda _data: False)
    monkeypatch.setattr(system, "hold_bridge", lambda: pytest.fail("it makes no scope"))
    monkeypatch.setattr(app_mod, "take_place", lambda *_a, **_k: pytest.fail("it holds no lock"))
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: pytest.fail("it writes no log"))
    monkeypatch.setattr(system, "cannot_open", lambda problem, log: said["shown"].append((str(problem), log)) or 1)
    monkeypatch.setattr(system, "unheard", lambda: True)
    return said


def test_bridge_asks_the_one_that_runs_for_a_window(monkeypatch, tmp_path, _starter):
    import bridge.app as app_mod

    monkeypatch.setattr(system, "show_window", lambda *_a: "coming")
    assert app_mod.main([]) == 0
    assert _starter["starts"] == [] and _starter["shown"] == []


def test_bridge_starts_the_background_one_where_nobody_answers(monkeypatch, tmp_path, _starter):
    import bridge.app as app_mod

    answers = [None, None, "wait", "coming"]
    monkeypatch.setattr(system, "show_window", lambda *_a: answers.pop(0))
    given = ["--data-dir", str(tmp_path / "other"), "--enable-webview-accessibility"]
    assert app_mod.main(given) == 0
    [(argv, folder)] = _starter["starts"]
    assert argv == [sys.executable, "-m", "bridge.app", "--background", "--data-dir", str(tmp_path / "other"), "--enable-webview-accessibility"]
    assert folder == Path(app_mod.__file__).resolve().parent.parent and answers == []

    _starter["starts"].clear()
    answers += [None, "coming"]
    assert app_mod.main([]) == 0  # the usual folder is not named
    assert _starter["starts"][0][0] == [sys.executable, "-m", "bridge.app", "--background"]


def test_start_asks_start_and_opens_no_window(monkeypatch, tmp_path, _starter):
    import bridge.app as app_mod

    asked: list = []
    replies = [None, {"said": "wait"}, {"said": "open"}]
    monkeypatch.setattr(system, "show_window", lambda *_a: pytest.fail("no window is asked for"))
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda _d, ask, **_k: asked.append(ask) or replies.pop(0))
    assert app_mod.main(["--fake", "--offscreen", "--start", "--data-dir", str(tmp_path / "d")]) == 0
    assert asked == [{"ask": "start"}] * 3
    assert _starter["starts"][0][0][3:] == ["--background", "--fake", "--offscreen", "--data-dir", str(tmp_path / "d")]


def test_start_says_why_when_nothing_answers(monkeypatch, tmp_path, capsys, _starter):
    """And it ends what it has started, or a newer Bridge that does not answer would keep the one before from its place."""
    import bridge.app as app_mod

    monkeypatch.setattr(app_mod, "START_WITHIN_S", 0.3)
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda *_a, **_k: None)
    assert app_mod.main(["--start"]) == 1  # for programs: nothing is shown, also where nobody reads stderr
    assert "did not answer" in capsys.readouterr().err
    assert _starter["process"].ended == ["terminate"] and _starter["shown"] == []


def test_what_ends_as_it_starts_is_told_at_once(monkeypatch, tmp_path, capsys, _starter):
    import bridge.app as app_mod

    _starter["process"] = _Started(code=1)
    monkeypatch.setattr(system, "show_window", lambda *_a: None)
    started = time.monotonic()
    assert app_mod.main([]) == 1
    assert time.monotonic() - started < 5
    assert "did not start" in capsys.readouterr().err
    # From a menu nobody sees stderr, so it is shown as well, with the folder that has the logs.
    [(sentence, log)] = _starter["shown"]
    assert "did not start" in sentence and log == tmp_path / "usual" / "logs"


def test_one_that_says_nothing_and_has_the_folder_is_named(monkeypatch, tmp_path, capsys, _starter):
    """An older one, or one that hangs: nothing is started beside it."""
    import bridge.app as app_mod
    from bridge.one_bridge import Place

    held = Place(tmp_path)
    assert held.take()
    monkeypatch.setattr(app_mod, "START_WITHIN_S", 0.5)
    monkeypatch.setattr(system, "show_window", lambda *_a: None)
    try:
        assert app_mod.main(["--data-dir", str(tmp_path)]) == 1
    finally:
        held.leave()
    assert "Another Bridge is already open" in capsys.readouterr().err and _starter["starts"] == []


def test_the_unit_or_task_is_asked_once_while_it_takes_the_folder(monkeypatch, tmp_path, _starter):
    """Many times round, and well within the five seconds after which it is asked again."""
    import bridge.app as app_mod

    asked: list = []
    answers = [None] * 6 + ["coming"]
    assert app_mod._ASK_AGAIN_S == 5.0
    monkeypatch.setattr(system, "start_background", lambda data: asked.append(data) or True)
    monkeypatch.setattr(system, "show_window", lambda *_a: answers.pop(0))
    monkeypatch.setattr(system, "end_background", lambda *_a: pytest.fail("it came"))
    assert app_mod.main([]) == 0
    assert asked == [tmp_path / "usual"] and _starter["starts"] == [] and answers == []


def test_one_that_was_asked_to_start_and_is_not_there_is_asked_again(monkeypatch, tmp_path, _starter):
    """The unit may still be ending the Bridge before, and then a start does nothing."""
    import bridge.app as app_mod

    asked: list = []
    monkeypatch.setattr(app_mod, "_ASK_AGAIN_S", 0.2)
    monkeypatch.setattr(system, "start_background", lambda data: asked.append(time.monotonic()) or True)
    monkeypatch.setattr(system, "show_window", lambda *_a: "coming" if len(asked) == 2 else None)
    assert app_mod.main([]) == 0
    assert len(asked) == 2 and asked[1] - asked[0] >= 0.2 and _starter["starts"] == []


def test_a_start_of_the_unit_that_is_given_up_ends_it_once(monkeypatch, tmp_path, capsys, _starter):
    """With the time of the first ask, on the clock of process times. No process was started here to be ended."""
    import bridge.app as app_mod

    asked: list = []
    ended: list = []
    monkeypatch.setattr(app_mod, "START_WITHIN_S", 0.5)
    monkeypatch.setattr(app_mod, "_ASK_AGAIN_S", 0.2)
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda *_a, **_k: None)
    monkeypatch.setattr(app_mod, "_end", lambda _process: pytest.fail("no process was started here"))
    monkeypatch.setattr(system, "start_background", lambda _data: asked.append(time.time()) or True)
    monkeypatch.setattr(system, "end_background", lambda data, since: ended.append((data, since)))
    before = time.time()
    assert app_mod.main(["--start"]) == 1
    assert len(asked) >= 2 and _starter["starts"] == []
    [(data, since)] = ended
    assert data == tmp_path / "usual" and before <= since <= asked[0]
    assert "did not answer" in capsys.readouterr().err


def test_a_bridge_that_is_left_with_the_folder_is_told_of(monkeypatch, tmp_path, capsys, _starter):
    import bridge.app as app_mod
    from bridge.one_bridge import Place

    held = Place(tmp_path)
    monkeypatch.setattr(app_mod, "START_WITHIN_S", 0.3)
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda *_a, **_k: None)
    monkeypatch.setattr(system, "start_background", lambda _data: held.take())
    monkeypatch.setattr(system, "end_background", lambda *_a: None)  # it leaves it alone
    try:
        assert app_mod.main(["--start", "--data-dir", str(tmp_path)]) == 1
    finally:
        held.leave()
    assert app_mod._SILENT in capsys.readouterr().err and _starter["starts"] == []


def test_a_unit_that_cannot_be_started_is_told_and_not_gone_around(monkeypatch, capsys, _starter):
    import bridge.app as app_mod

    def fails(_data):
        raise OSError("systemctl failed: it did not work")

    monkeypatch.setattr(system, "start_background", fails)
    monkeypatch.setattr(system, "show_window", lambda *_a: None)
    monkeypatch.setattr(system, "end_background", lambda *_a: pytest.fail("nothing was started"))
    assert app_mod.main([]) == 1
    assert "it did not work" in capsys.readouterr().err
    assert _starter["starts"] == [] and len(_starter["shown"]) == 1


@pytest.mark.parametrize("given", [["--start", "--fake", "--data-dir", "d"], ["--start", "--offscreen"], ["--enable-webview-accessibility"]])
def test_what_the_unit_cannot_carry_is_started_without_it(monkeypatch, _starter, given):
    """Its command line is fixed: a Bridge with made-up tools must not turn into a real one."""
    import bridge.app as app_mod

    answers = [None, "coming"]
    monkeypatch.setattr(system, "start_background", lambda _data: pytest.fail("the unit has none of this"))
    monkeypatch.setattr(system, "show_window", lambda *_a: answers.pop(0))
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda *_a, **_k: {"said": "open"} if answers.pop(0) else None)
    assert app_mod.main(given) == 0 and len(_starter["starts"]) == 1


@pytest.fixture
def _short_runtime(monkeypatch):
    """A socket's path has a length limit."""
    import shutil
    import tempfile

    folder = tempfile.mkdtemp(prefix="br-")
    monkeypatch.setenv("XDG_RUNTIME_DIR", folder)
    yield
    shutil.rmtree(folder, ignore_errors=True)


_NO_WINDOW_HERE = "A Bridge without a window of its own is open on this folder, for instance one in the browser. `bridge --quit` ends it."


def test_beside_a_bridge_in_the_browser_nothing_is_started_and_it_is_said_soon(monkeypatch, tmp_path, capsys, _short_runtime):
    """A real Bridge as `--browser` makes it, rung through its real bell: it has no answer for `window`."""
    import threading

    import bridge.app as app_mod
    from bridge.doorbell import ring
    from bridge.one_bridge import Place
    from bridge.service import Wanted, run

    data = tmp_path / "data"
    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(system, "cannot_hold", lambda: None)
    monkeypatch.setattr(system, "open_url", lambda _url: True)
    monkeypatch.setattr(system, "start_detached", lambda *_a: pytest.fail("the folder is held"))
    monkeypatch.setattr(system, "unheard", lambda: False)
    monkeypatch.setattr(service, "_leave_command", lambda _p: None)
    monkeypatch.setattr(app_mod, "_WINDOWLESS_S", 0.5)
    place = Place(data)
    assert place.take()
    thread = threading.Thread(target=run, args=(Wanted(data, True, False, False, True, None), place), daemon=True)
    thread.start()
    try:
        until = time.monotonic() + 15
        while ring(data, {"ask": "start"}, timeout=0.5) != {"said": "open"}:
            assert time.monotonic() < until
            time.sleep(0.05)
        started = time.monotonic()
        assert app_mod.main(["--data-dir", str(data)]) == 1
        assert time.monotonic() - started < 20 and _NO_WINDOW_HERE in capsys.readouterr().err
        assert app_mod.main(["--start", "--data-dir", str(data)]) == 0  # it is there, and no window was wanted
        assert app_mod.main(["--quit", "--data-dir", str(data)]) == 0
        thread.join(15)
        assert not thread.is_alive()
    finally:
        if thread.is_alive():
            ring(data, {"ask": "quit", "agreed": 99})
            thread.join(10)


def test_one_that_comes_as_bridge_starts_its_own_is_started_beside_only_once(monkeypatch, tmp_path, capsys, _starter, _short_runtime):
    """Both look and find nobody. The one that was started hears `open` and ends well; after that nothing more is started."""
    import bridge.app as app_mod
    from bridge.doorbell import Doorbell
    from bridge.one_bridge import Place

    other = Place(tmp_path)
    bell = Doorbell(tmp_path, lambda asking: {"said": "open"} if asking["ask"] == "start" else None)

    def start_detached(argv, folder):
        _starter["starts"].append((argv, folder))
        assert other.take()
        bell.open()
        return _Started(code=0)

    monkeypatch.setattr(system, "start_detached", start_detached)
    monkeypatch.setattr(app_mod, "_WINDOWLESS_S", 0.5)
    try:
        assert app_mod.main(["--data-dir", str(tmp_path)]) == 1
    finally:
        bell.close()
        other.leave()
    assert len(_starter["starts"]) == 1 and _NO_WINDOW_HERE in capsys.readouterr().err


def test_looking_whether_somebody_has_the_folder_writes_nothing_into_the_lock(tmp_path):
    """Who has the place is read from there, also while somebody else only looks."""
    import bridge.app as app_mod

    (tmp_path / "running.lock").write_text("123\n", encoding="ascii")
    assert app_mod._nobody(tmp_path) is True
    assert (tmp_path / "running.lock").read_text(encoding="ascii") == "123\n"


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not on the PATH")
def test_a_bridge_outlives_the_uv_run_that_started_it(tmp_path, _short_runtime):
    """The shortcut and the menu entry start Bridge this way. Were it in a job or group that ends with uv, it would show."""
    import subprocess

    from bridge.doorbell import ring

    data, root = tmp_path / "data", Path(__file__).resolve().parent.parent
    uv = [shutil.which("uv"), "run", "--no-sync", "--project", str(root), "bridge"]

    def bridge(*args: str) -> tuple[int, str]:
        said = tmp_path / "said"
        with said.open("w", encoding="utf-8") as out:  # not a pipe: what is left running must not hold up the wait
            code = subprocess.run([*uv, *args, "--data-dir", str(data)], cwd=tmp_path, stdin=subprocess.DEVNULL, stdout=out, stderr=out, timeout=90).returncode
        return code, said.read_text(encoding="utf-8", errors="replace")

    try:
        code, said = bridge("--start", "--fake")
        assert code == 0, said
        time.sleep(2.0)  # a job that closes ends its processes a moment later
        assert ring(data, {"ask": "start"}) == {"said": "open"}, "the Bridge ended with what had started it"
        code, said = bridge("--quit")
        assert code == 0, said
    finally:
        ring(data, {"ask": "quit", "agreed": 99})


def test_what_cannot_be_started_at_all_is_told(monkeypatch, capsys, _starter):
    import bridge.app as app_mod

    def fails(*_a):
        raise OSError("no such thing")

    monkeypatch.setattr(system, "start_detached", fails)
    monkeypatch.setattr(system, "show_window", lambda *_a: None)
    assert app_mod.main([]) == 1
    assert "no such thing" in capsys.readouterr().err and len(_starter["shown"]) == 1


@pytest.mark.parametrize(
    "given",
    [
        ["--start", "--quit"],
        ["--start", "--background"],
        ["--quit", "--background"],
        ["--anyway"],
        ["--start", "--anyway"],
        ["--start", "--browser"],
        ["--start", "--until-closed"],
        ["--quit", "--browser"],
        ["--quit", "--until-closed"],
        ["--quit", "--fake", "--data-dir", "d"],
        ["--quit", "--offscreen"],
        ["--quit", "--check"],
        ["--start", "--share-usage"],
        ["--background", "--check"],
        ["--fake", "--start"],
        ["--at-login", "maybe"],
        ["--at-login", "on", "--start"],
        ["--at-login", "on", "--fake", "--data-dir", "d"],
        ["--at-login", "off", "--check"],
        ["--at-login", "on", "--enable-webview-accessibility"],
    ],
)
def test_flags_that_do_not_go_together_are_refused(given, capsys):
    from bridge.app import _parse_args

    with pytest.raises(SystemExit) as refused:
        _parse_args(given)
    assert refused.value.code == 2 and "bridge" not in capsys.readouterr().out


def test_the_small_program_loads_neither_the_service_nor_window_code(tmp_path):
    """Opening a window of a Bridge that runs should feel immediate."""
    import json
    import subprocess

    code = """import json, sys
import bridge.app as app
app.system.show_window = lambda *a: "coming"
assert app.main(["--data-dir", sys.argv[1]]) == 0
app.system.at_login_state = lambda data: False
assert app.main(["--at-login", "state", "--data-dir", sys.argv[1]]) == 1
print(json.dumps(sorted(m for m in sys.modules if m in ("bridge.service", "bridge.server", "bridge.window", "bridge.window_host", "webview") or m.startswith(("webview.", "PySide6", "bridge.adapters")))))
"""
    root = Path(__file__).resolve().parent.parent
    done = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=root, capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.splitlines()[-1]) == (0, "[]"), done.stderr


def test_a_second_background_bridge_asks_start_and_goes_without_a_word(monkeypatch, tmp_path, capsys):
    """Two programs started at once may both find nobody and both start one. The second must not open a window."""
    import bridge.app as app_mod
    from bridge.one_bridge import Place

    first = Place(tmp_path)
    assert first.take()
    asked: list = []
    monkeypatch.setattr(system, "hold_bridge", lambda: None)
    monkeypatch.setattr(service, "_forget_venv", lambda: None)
    monkeypatch.setattr(app_mod, "setup_stderr_log", lambda _d: None)
    monkeypatch.setattr(system, "show_window", lambda *_a: pytest.fail("a background Bridge opens no window by asking"))
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda _d, ask, **_k: asked.append(ask) or {"said": "open"})
    try:
        assert app_mod.main(["--background", "--data-dir", str(tmp_path)]) == 0
    finally:
        first.leave()
    out, err = capsys.readouterr()
    assert asked == [{"ask": "start"}] and out == "" and "another one" not in err


def _asked_to_quit(monkeypatch, tmp_path, replies: list, taken: list[bool]):
    """`--quit` against a Bridge that answers `replies`; `taken` is what the lock says, one look after the other."""
    import bridge.app as app_mod

    asked: list = []
    monkeypatch.setattr(app_mod.doorbell, "ring", lambda _d, ask, **_k: asked.append(ask) or (replies.pop(0) if replies else None))
    monkeypatch.setattr(app_mod, "_nobody", lambda _d: not (taken.pop(0) if len(taken) > 1 else taken[0]))
    monkeypatch.setattr(system, "start_detached", lambda *_a: pytest.fail("quitting starts nothing"))
    return app_mod, asked


def test_quit_names_the_chats_at_work_and_does_nothing_without_a_yes(monkeypatch, tmp_path, capsys):
    working = {"said": "working", "chats": ["the first", "the second"]}
    app_mod, asked = _asked_to_quit(monkeypatch, tmp_path, [working], [True])
    assert app_mod.main(["--quit", "--data-dir", str(tmp_path)]) == 1
    out = capsys.readouterr()
    assert "the first" in out.out and "the second" in out.out and "--anyway" in out.out + out.err
    assert asked == [{"ask": "quit", "agreed": 0}]


def test_quit_anyway_agrees_to_as_many_as_it_was_told_of(monkeypatch, tmp_path, capsys):
    working = {"said": "working", "chats": ["one", "two"]}
    app_mod, asked = _asked_to_quit(monkeypatch, tmp_path, [working, {"said": "quitting"}], [True, True, False])
    assert app_mod.main(["--quit", "--anyway", "--data-dir", str(tmp_path)]) == 0
    assert asked == [{"ask": "quit", "agreed": 0}, {"ask": "quit", "agreed": 2}]
    # One more has begun in the meantime: nobody has agreed to that one.
    more = {"said": "working", "chats": ["one", "two", "three"]}
    app_mod, asked = _asked_to_quit(monkeypatch, tmp_path, [working, more], [True])
    assert app_mod.main(["--quit", "--anyway", "--data-dir", str(tmp_path)]) == 1
    assert "three" in capsys.readouterr().out and len(asked) == 2


def test_quit_where_no_bridge_runs_says_so(monkeypatch, tmp_path, capsys):
    import bridge.app as app_mod

    monkeypatch.setattr(system, "start_detached", lambda *_a: pytest.fail("quitting starts nothing"))
    assert app_mod.main(["--quit", "--data-dir", str(tmp_path / "nothing")]) == 0
    assert "No Bridge runs" in capsys.readouterr().out and not (tmp_path / "nothing").exists()


def test_quit_waits_while_the_other_loads_and_says_so_when_it_stays(monkeypatch, tmp_path, capsys):
    app_mod, asked = _asked_to_quit(monkeypatch, tmp_path, [{"said": "wait"}, {"said": "quitting"}], [True, True, True, False])
    assert app_mod.main(["--quit", "--data-dir", str(tmp_path)]) == 0 and len(asked) == 2

    app_mod, _ = _asked_to_quit(monkeypatch, tmp_path, [{"said": "quitting"}], [True])
    monkeypatch.setattr(app_mod, "START_WITHIN_S", 0.3)
    assert app_mod.main(["--quit", "--data-dir", str(tmp_path)]) == 1
    assert "still closing" in capsys.readouterr().err

    app_mod, _ = _asked_to_quit(monkeypatch, tmp_path, [], [True])
    monkeypatch.setattr(app_mod, "START_WITHIN_S", 0.3)
    assert app_mod.main(["--quit", "--data-dir", str(tmp_path)]) == 1
    assert "did not answer" in capsys.readouterr().err


def test_quit_cannot_be_told_to_a_bridge_of_before(monkeypatch, tmp_path, capsys):
    app_mod, _ = _asked_to_quit(monkeypatch, tmp_path, [{"said": "coming"}], [True])
    assert app_mod.main(["--quit", "--data-dir", str(tmp_path)]) == 1
    assert "close its window" in capsys.readouterr().err


def test_start_and_quit_for_real(tmp_path):
    """A background Bridge with made-up tools, started detached by `--start` and ended by `--quit`."""
    import json
    import os
    import shutil
    import subprocess
    import tempfile

    from bridge.doorbell import ring
    from bridge.one_bridge import Place

    run_dir = Path(tempfile.mkdtemp(prefix="br-"))  # a socket's path has a length limit
    data = tmp_path / "data"
    env = {**os.environ, "XDG_RUNTIME_DIR": str(run_dir)}
    old = os.environ.get("XDG_RUNTIME_DIR")
    os.environ["XDG_RUNTIME_DIR"] = str(run_dir)
    root = Path(__file__).resolve().parent.parent

    def bridge(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-m", "bridge.app", *args, "--data-dir", str(data)], cwd=root, env=env, capture_output=True, text=True, timeout=90)

    try:
        first = bridge("--fake", "--start")
        assert first.returncode == 0, first.stderr
        assert ring(data, {"ask": "start"}) == {"said": "open"}
        assert bridge("--fake", "--start").returncode == 0  # one that runs is left alone
        ended = bridge("--quit")
        assert ended.returncode == 0, ended.stderr
        place = Place(data)
        assert place.take()
        place.leave()
        assert "No Bridge runs" in bridge("--quit").stdout
    finally:
        ring(data, {"ask": "quit", "agreed": 99})
        if old is None:
            os.environ.pop("XDG_RUNTIME_DIR", None)
        else:
            os.environ["XDG_RUNTIME_DIR"] = old
        shutil.rmtree(run_dir, ignore_errors=True)
