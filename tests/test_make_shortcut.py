"""The shortcut on Windows, and the menu entry on Linux."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from bridge.app import APP_ID
from bridge.shortcut_windows import read_app_id
from tools.make_shortcut import (
    desktop_entry,
    entry_file,
    find_uvw,
    main,
    make_shortcut,
    shortcut_spec,
    start_menu_path,
)

windows = pytest.mark.skipif(os.name != "nt", reason="Windows: Bridge.lnk")
linux = pytest.mark.skipif(os.name == "nt", reason="Linux: bridge.desktop")


def test_the_entry():
    text = desktop_entry(Path('/home/op/My "repo" $1 100%'), Path("/home/op/.local/bin/uv"), "/home/op/.local/bin:/usr/bin")
    assert 'Exec=env "PATH=/home/op/.local/bin:/usr/bin" "/home/op/.local/bin/uv" run --project "/home/op/My \\\\"repo\\\\" \\\\$1 100%%" bridge' in text.splitlines()
    assert {"Name=Bridge", "Terminal=false", "StartupWMClass=bridge", "Type=Application"} <= set(text.splitlines())


def test_where_the_entry_goes():
    assert entry_file({"HOME": "/home/op"}) == Path("/home/op/.local/share/applications/bridge.desktop")
    assert entry_file({"HOME": "/home/op", "XDG_DATA_HOME": "/data"}) == Path("/data/applications/bridge.desktop")
    assert entry_file({"HOME": "/home/op", "XDG_DATA_HOME": "data"}) == Path("/home/op/.local/share/applications/bridge.desktop")


@linux
def test_the_entry_starts_what_it_says(tmp_path, monkeypatch, capsys):
    """Written by the tool itself, for a checkout with an odd name, and started as the menu does it."""
    repo = tmp_path / 'My "repo" $HOME `x` 100% ü'
    (repo / "bridge" / "gui").mkdir(parents=True)
    (repo / "bridge" / "gui" / "bridge.png").write_bytes(b"png")
    programs, said = tmp_path / "programs", tmp_path / "said"
    programs.mkdir()
    (programs / "uv").write_text(f'#!{sys.executable}\nimport json, os, sys\nopen({str(said)!r}, "w").write(json.dumps([sys.argv, os.environ["PATH"]]))\n', encoding="utf-8")
    (programs / "uv").chmod(0o755)
    own = tmp_path / "venv"  # what `uv run` puts in front for this one run
    path = f"{programs}:{os.environ['PATH']}"
    monkeypatch.setenv("PATH", f"{own}/bin:{path}")
    monkeypatch.setenv("VIRTUAL_ENV", str(own))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))

    assert main(["--repo", str(repo)]) == 0
    entry = tmp_path / "share" / "applications" / "bridge.desktop"
    assert str(entry) in capsys.readouterr().out
    if shutil.which("desktop-file-validate"):
        checked = subprocess.run(["desktop-file-validate", str(entry)], capture_output=True, text=True)
        assert checked.returncode == 0 and checked.stdout == "", checked
    assert f"Icon={repo}/bridge/gui/bridge.png" in entry.read_text(encoding="utf-8").splitlines()
    if shutil.which("gio") is None:
        pytest.skip("Linux: no gio to start it with")
    subprocess.run(["gio", "launch", str(entry)], check=True, env={**os.environ, "PATH": "/usr/bin:/bin"}, timeout=20)
    until = time.monotonic() + 5
    while not (said.exists() and said.read_text()) and time.monotonic() < until:
        time.sleep(0.02)
    argv, its_path = json.loads(said.read_text())
    assert argv == [str(programs / "uv"), "run", "--project", str(repo), "bridge"] and its_path == path


@linux
def test_the_entry_needs_uv(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert main([]) == 1
    assert "uv was not found" in capsys.readouterr().err and not (tmp_path / "share").exists()


@windows
def test_find_uvw_direct():
    found = find_uvw(which=lambda name: r"C:\tools\uvw.exe" if name == "uvw" else None)
    assert found == Path(r"C:\tools\uvw.exe")


@windows
def test_find_uvw_sibling_of_uv(tmp_path):
    uv_exe = tmp_path / "uv.exe"
    uvw_exe = tmp_path / "uvw.exe"
    uv_exe.write_bytes(b"")
    uvw_exe.write_bytes(b"")

    found = find_uvw(which=lambda name: str(uv_exe) if name == "uv" else None)
    assert found == uvw_exe


@windows
def test_find_uvw_missing_raises():
    with pytest.raises(FileNotFoundError, match="uvw.exe"):
        find_uvw(which=lambda _name: None)


@windows
def test_shortcut_spec_targets_uv_run_project_bridge(tmp_path):
    repo = tmp_path / "my bridge repo"
    repo.mkdir()
    uvw = Path(r"C:\Users\me\.local\bin\uvw.exe")
    spec = shortcut_spec(repo, uvw=uvw)
    assert spec["path"] == str((repo / "Bridge.lnk").resolve())
    assert spec["target"] == str(uvw)
    assert spec["arguments"] == f'run --project "{repo.resolve()}" bridge'
    assert spec["working_directory"] == str(repo.resolve())


@windows
def test_make_shortcut_writes_readable_lnk_file(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    fake_uvw = tmp_path / "uvw.exe"
    fake_uvw.write_bytes(b"")
    out_lnk = tmp_path / "Bridge.lnk"

    created = make_shortcut(
        repo,
        output=out_lnk,
        which=lambda name: str(fake_uvw) if name == "uvw" else None,
    )
    assert created == out_lnk.resolve()
    assert created.is_file()

    # Read back via Windows WScript.Shell to verify the shortcut target and arguments
    ps = (
        "$sh = New-Object -ComObject WScript.Shell; "
        "$sc = $sh.CreateShortcut($env:TEST_LNK); "
        "@{TargetPath=$sc.TargetPath; Arguments=$sc.Arguments; WorkingDirectory=$sc.WorkingDirectory} "
        "| ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        env={**os.environ, "TEST_LNK": str(created)},
        capture_output=True,
        text=True,
        check=True,
    )
    props = json.loads(proc.stdout.strip())
    assert Path(props["TargetPath"]).resolve() == fake_uvw.resolve()
    assert props["Arguments"] == f'run --project "{repo.resolve()}" bridge'
    assert Path(props["WorkingDirectory"]).resolve() == repo.resolve()


@windows
def test_shortcut_spec_includes_icon_when_present(tmp_path):
    repo = tmp_path / "repo"
    icon = repo / "bridge" / "gui" / "bridge.ico"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"ico")
    spec = shortcut_spec(repo, uvw=Path(r"C:\bin\uvw.exe"))
    assert spec["icon"] == f"{icon.resolve()},0"
    assert spec["app_id"] == APP_ID


@windows
def test_make_shortcut_stamps_app_user_model_id_matching_bridge_app(tmp_path):
    """ON-011: Bridge.lnk must carry System.AppUserModel.ID == bridge.app.APP_ID."""
    repo = tmp_path / "repo"
    repo.mkdir()
    fake_uvw = tmp_path / "uvw.exe"
    fake_uvw.write_bytes(b"")
    out_lnk = tmp_path / "Bridge.lnk"

    created = make_shortcut(
        repo,
        output=out_lnk,
        which=lambda name: str(fake_uvw) if name == "uvw" else None,
    )
    assert read_app_id(created) == APP_ID == "Bridge.Desktop"


@windows
def test_start_menu_path_and_cli_start_menu_flag(tmp_path, monkeypatch):
    appdata = tmp_path / "Roaming"
    expected_sm = (
        appdata / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Bridge.lnk"
    )
    assert start_menu_path({"APPDATA": str(appdata)}) == expected_sm

    with pytest.raises(RuntimeError, match="APPDATA"):
        start_menu_path({})

    repo = tmp_path / "repo"
    repo.mkdir()
    fake_uvw = tmp_path / "uvw.exe"
    fake_uvw.write_bytes(b"")
    out_lnk = tmp_path / "out" / "Bridge.lnk"

    monkeypatch.setenv("APPDATA", str(appdata))
    monkeypatch.setattr("tools.make_shortcut.shutil.which", lambda n: str(fake_uvw) if n == "uvw" else None)

    rc = main(["--repo", str(repo), "--output", str(out_lnk), "--start-menu"])
    assert rc == 0
    assert out_lnk.is_file()
    assert expected_sm.is_file()
    assert read_app_id(out_lnk) == "Bridge.Desktop"
    assert read_app_id(expected_sm) == "Bridge.Desktop"
