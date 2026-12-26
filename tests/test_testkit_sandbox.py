"""Unit tests for the sandbox driver's pure parts (ON-025): no window starts."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from pathlib import Path

import pytest

from bridge import paths as bridge_paths
from bridge.testkit import sandbox as sb
from bridge.testkit.sandbox import (
    BootError,
    Sandbox,
    SandboxError,
    assert_not_real_data,
    build_env,
    make_scratch,
)
from bridge.testkit.job import JobError, JobProcess


@pytest.mark.skipif(os.name == "nt", reason="Linux: Qt's variables")
def test_build_env_strips_what_could_point_the_window_elsewhere(tmp_path):
    parent = {"PATH": "x", "QTWEBENGINE_REMOTE_DEBUGGING": "9222", "QTWEBENGINE_CHROMIUM_FLAGS": "--proxy-server=x",
              "BRIDGE_DATA_DIR": "/real", "BRIDGE_SCOPE": "another.scope"}
    env = build_env(parent, claude_empty=tmp_path, port=4711)
    assert env == {"PATH": "x", "QTWEBENGINE_REMOTE_DEBUGGING": "127.0.0.1:4711", "BRIDGE_CLAUDE_CONFIG_DIR": str(tmp_path)}


@pytest.mark.skipif(os.name != "nt", reason="Windows: WebView2's variables")
def test_build_env_strips_inherited_webview2_and_data_dir(tmp_path):
    parent = {"PATH": "x", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS": "--remote-debugging-port=9222",
              "WEBVIEW2_USER_DATA_FOLDER": "C:/elsewhere", "BRIDGE_DATA_DIR": "C:/real"}
    env = build_env(parent, claude_empty=tmp_path)
    assert env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] == "--remote-debugging-port=0"
    assert "WEBVIEW2_USER_DATA_FOLDER" not in env and "BRIDGE_DATA_DIR" not in env
    assert env["BRIDGE_CLAUDE_CONFIG_DIR"] == str(tmp_path) and env["PATH"] == "x"


@pytest.mark.skipif(os.name != "nt", reason="Windows: names of variables have no case")
def test_build_env_ignores_key_case_and_leaves_parent_alone(tmp_path):
    parent = {"Path": "x", "webview2_browser_executable_folder": "C:/x",
              "Bridge_Data_Dir": "C:/real", "BRIDGE_CLAUDE_CONFIG_DIR": "C:/mine"}
    before = dict(parent)
    env = build_env(parent, claude_empty=None)
    assert parent == before
    assert {k.upper() for k in env} == {
        "PATH", "BRIDGE_CLAUDE_CONFIG_DIR", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
    }
    assert env["BRIDGE_CLAUDE_CONFIG_DIR"] == "C:/mine"


def test_make_scratch_writes_settings_with_spaces_and_unicode(tmp_path):
    base = tmp_path / "a b é"
    p = make_scratch([Path("work") / "sub", Path("extra")], base=base)
    assert p.root.parent == base and p.root.name.startswith("bridge-sandbox-")
    for d in (p.data, p.work, p.claude_empty):
        assert d.is_dir() and d.parent == p.root
    assert (p.root / "work" / "sub").is_dir() and (p.root / "extra").is_dir()
    raw = json.loads((p.data / "settings.json").read_text(encoding="utf-8"))
    wanted = [str(p.work), str(p.root / "work" / "sub"), str(p.root / "extra")]
    assert [f["path"] for f in raw["saved_folders"]] == wanted
    # Bridge itself reads the file back the same way.
    loaded = bridge_paths.load_settings(p.data)
    assert [f["path"] for f in loaded["saved_folders"]] == wanted


def test_make_scratch_refuses_outside_folder(tmp_path):
    base = tmp_path / "b"
    outside = tmp_path / "elsewhere"
    with pytest.raises(SandboxError, match="outside"):
        make_scratch([outside], base=base)
    with pytest.raises(SandboxError, match="outside"):
        make_scratch([Path("..") / "escape"], base=base)
    assert not list(base.glob("bridge-sandbox-*"))
    p = make_scratch([outside], allow_outside=True, base=base)
    raw = json.loads((p.data / "settings.json").read_text(encoding="utf-8"))
    assert [f["path"] for f in raw["saved_folders"]] == [str(p.work), str(outside)]


def test_check_folder_inside_outside_and_allowed(tmp_path):
    root = tmp_path / "root"
    (root / "work").mkdir(parents=True)
    assert sb.check_folder(root / "work", root) == (root / "work", True)
    assert sb.check_folder(Path("proj"), root) == (root / "proj", True)
    for outside in (tmp_path / "elsewhere", Path("..") / "escape", Path(__file__).parent):
        with pytest.raises(SandboxError, match="outside the sandbox root"):
            sb.check_folder(outside, root)
    assert sb.check_folder(tmp_path / "elsewhere", root, allow_outside=True) == (
        tmp_path / "elsewhere", False)


def test_send_refuses_folder_outside_root_unless_allowed(tmp_path):
    paths = make_scratch(base=tmp_path)
    repo = Path(__file__).resolve().parent.parent  # a real working tree

    async def attempt(app):
        with pytest.raises(SandboxError) as ei:
            await app.send("hi", folder=repo)
        return str(ei.value)

    refused = asyncio.run(attempt(Sandbox(paths)))
    assert "outside the sandbox root" in refused
    # Allowed: it gets past the guard and fails only for want of a window.
    allowed = asyncio.run(attempt(Sandbox(paths, allow_outside=True)))
    assert "not attached" in allowed


def test_assert_not_real_data_refuses_default(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCALAPPDATA" if os.name == "nt" else "XDG_DATA_HOME", str(tmp_path / "local"))
    monkeypatch.setenv("BRIDGE_DATA_DIR", str(tmp_path / "override"))
    name = "Bridge" if os.name == "nt" else "bridge"
    real = tmp_path / "local" / name
    in_capitals = [Path(str(real).upper())] if os.name == "nt" else []  # the same folder there
    for candidate in (real, tmp_path / "local" / "x" / ".." / name, real / "sub", *in_capitals):
        with pytest.raises(SandboxError, match="real"):
            assert_not_real_data(candidate)
    assert_not_real_data(tmp_path / "override")
    assert_not_real_data(tmp_path / "local" / "Bridge2")
    monkeypatch.delenv("BRIDGE_DATA_DIR")
    with pytest.raises(SandboxError):
        assert_not_real_data(bridge_paths.data_dir())


def test_launch_spawn_failure_raises_and_keeps_root(tmp_path, monkeypatch):
    def boom(*_a, **_k):
        raise JobError(5, "CreateProcessW failed: denied")

    monkeypatch.setattr(JobProcess, "spawn", staticmethod(boom))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    async def scenario():
        async with Sandbox.launch():
            pytest.fail("launch should not succeed")

    with pytest.raises(SandboxError) as ei:
        asyncio.run(scenario())
    assert isinstance(ei.value, BootError)
    assert "spawn" in str(ei.value) and "denied" in str(ei.value)
    roots = list(tmp_path.glob("bridge-sandbox-*"))
    assert len(roots) == 1 and (roots[0] / "data" / "settings.json").is_file()
    assert str(roots[0]) in str(ei.value)


class _HangingCdp:
    overflowed = False

    async def call(self, method, params=None, *, timeout=10.0):
        await asyncio.sleep(3600)


def test_artefact_capture_has_a_deadline(tmp_path, monkeypatch):
    monkeypatch.setattr(sb, "_ARTEFACT_DEADLINE", 0.3)
    paths = make_scratch(base=tmp_path)
    app = Sandbox(paths)
    app.cdp = _HangingCdp()

    started = time.monotonic()
    found = asyncio.run(app._capture_artefacts())
    assert time.monotonic() - started < 2.0
    assert found["errors"].is_file() and found["frames"].is_file()
    assert json.loads(found["frames"].read_text(encoding="utf-8")) == []
    assert "screen" not in found


# --- on Windows off-screen sandboxes run on a hidden desktop of their own ------------

_desktops = pytest.mark.skipif(os.name != "nt", reason="Windows: desktops")

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    from bridge.testkit.winjob import Desktop

    _U32 = ctypes.WinDLL("user32", use_last_error=True)
    _U32.OpenDesktopW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _U32.OpenDesktopW.restype = wintypes.HANDLE
    _U32.CloseDesktop.argtypes = (wintypes.HANDLE,)
    _U32.CloseDesktop.restype = wintypes.BOOL


def _desktop_exists(path: str) -> bool:
    h = _U32.OpenDesktopW(path.rpartition("\\")[2], 0, False, 0x0001)
    if not h:
        return False
    _U32.CloseDesktop(h)
    return True


class _FakeJob:
    """A job whose tree has already gone: no window, nothing to stop."""

    pid = 1

    def alive(self):
        return False

    def pids(self):
        return []

    def post_close(self):
        return 0

    def wait_exit(self, timeout):
        return 0

    def terminate(self):
        pass

    def close(self):
        pass


def _recording_spawn(monkeypatch, calls, *, fail=False):
    def spawn(argv, *, env, cwd, desktop=None):
        calls.append({"argv": argv, "desktop": desktop, "open": desktop and _desktop_exists(desktop)})
        if fail:
            raise JobError(5, "CreateProcessW failed: denied")
        return _FakeJob()

    monkeypatch.setattr(JobProcess, "spawn", staticmethod(spawn))


@_desktops
@pytest.mark.parametrize("offscreen", [True, False])
def test_launch_puts_only_offscreen_on_its_own_desktop(tmp_path, monkeypatch, offscreen):
    calls: list[dict] = []
    _recording_spawn(monkeypatch, calls, fail=True)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    async def scenario():
        async with Sandbox.launch(offscreen=offscreen):
            pytest.fail("launch should not succeed")

    with pytest.raises(BootError):
        asyncio.run(scenario())
    (call,) = calls
    assert ("--offscreen" in call["argv"]) is offscreen  # the flag stays: belt and braces
    if offscreen:
        station, _, name = call["desktop"].rpartition("\\")
        assert station and name.startswith("bridge-sandbox-")
        assert call["open"], "the desktop did not exist when the tree was spawned"
        assert not _desktop_exists(call["desktop"]), "a failed launch left its desktop"
    else:
        assert call["desktop"] is None


@_desktops
def test_restart_reuses_the_desktop_and_close_closes_it(tmp_path, monkeypatch):
    calls: list[dict] = []
    _recording_spawn(monkeypatch, calls)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    async def ready(self):
        return None

    monkeypatch.setattr(Sandbox, "_ready", ready)

    async def scenario():
        async with Sandbox.launch() as app:
            await app.restart()
            assert _desktop_exists(calls[0]["desktop"])

    asyncio.run(scenario())
    assert len(calls) == 2
    assert calls[0]["desktop"] == calls[1]["desktop"]
    assert not _desktop_exists(calls[0]["desktop"])
    assert not list(tmp_path.glob("bridge-sandbox-*"))


@_desktops
def test_desktop_failure_fails_launch_before_any_process(tmp_path, monkeypatch):
    calls: list[dict] = []
    _recording_spawn(monkeypatch, calls)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def refuse(*_a, **_k):
        raise JobError(8, "CreateDesktopW failed: refused")

    monkeypatch.setattr(Desktop, "create", staticmethod(refuse))

    async def scenario():
        async with Sandbox.launch():
            pytest.fail("launch should not succeed")

    with pytest.raises(BootError) as ei:
        asyncio.run(scenario())
    assert "stage 'desktop'" in str(ei.value) and "refused" in str(ei.value)
    assert calls == []
    assert len(list(tmp_path.glob("bridge-sandbox-*"))) == 1  # kept, as for any failure


def test_send_trims_like_the_composer_and_refuses_empty(tmp_path):
    paths = make_scratch(base=tmp_path)
    app = Sandbox(paths)
    seen = []

    async def fake_send_new(text, folder, timeout):
        seen.append(text)
        return "s", "t"

    app._send_new = fake_send_new

    async def go():
        assert await app.send("hi \n", folder=paths.work) == ("s", "t")
        for blank in ("", "  \n\t"):
            with pytest.raises(SandboxError, match="empty once trimmed"):
                await app.send(blank, folder=paths.work)

    asyncio.run(go())
    assert seen == ["hi"]


def test_check_expected_harness():
    from bridge.testkit.sandbox import check_expected_harness

    check_expected_harness(None, {"harness": "codex"})
    check_expected_harness("claude", {"harness": "claude"})
    for pane in ({"harness": "codex"}, {}, None):
        with pytest.raises(SandboxError, match="not 'claude'"):
            check_expected_harness("claude", pane)


def test_a_scratch_folder_with_read_only_files_goes_away(tmp_path):
    """Git writes its objects read-only, so a scratch repository with a commit could not be deleted."""
    root = tmp_path / "bridge-sandbox-x"
    (root / "repo").mkdir(parents=True)
    file = root / "repo" / "object"
    file.write_text("x", encoding="utf-8")
    file.chmod(0o444)
    asyncio.run(sb._remove_tree(root))
    assert not root.exists()
