from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest

from bridge.app import APP_ID
from tools.make_shortcut import (
    find_uvw,
    main,
    make_shortcut,
    read_app_id,
    shortcut_spec,
    start_menu_path,
)


def test_find_uvw_direct():
    found = find_uvw(which=lambda name: r"C:\tools\uvw.exe" if name == "uvw" else None)
    assert found == Path(r"C:\tools\uvw.exe")


def test_find_uvw_sibling_of_uv(tmp_path):
    uv_exe = tmp_path / "uv.exe"
    uvw_exe = tmp_path / "uvw.exe"
    uv_exe.write_bytes(b"")
    uvw_exe.write_bytes(b"")

    found = find_uvw(which=lambda name: str(uv_exe) if name == "uv" else None)
    assert found == uvw_exe


def test_find_uvw_missing_raises():
    with pytest.raises(FileNotFoundError, match="uvw.exe"):
        find_uvw(which=lambda _name: None)


def test_shortcut_spec_targets_uv_run_project_bridge(tmp_path):
    repo = tmp_path / "my bridge repo"
    repo.mkdir()
    uvw = Path(r"C:\Users\me\.local\bin\uvw.exe")
    spec = shortcut_spec(repo, uvw=uvw)
    assert spec["path"] == str((repo / "Bridge.lnk").resolve())
    assert spec["target"] == str(uvw)
    assert spec["arguments"] == f'run --project "{repo.resolve()}" bridge'
    assert spec["working_directory"] == str(repo.resolve())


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


def test_shortcut_spec_includes_icon_when_present(tmp_path):
    repo = tmp_path / "repo"
    icon = repo / "bridge" / "gui" / "bridge.ico"
    icon.parent.mkdir(parents=True)
    icon.write_bytes(b"ico")
    spec = shortcut_spec(repo, uvw=Path(r"C:\bin\uvw.exe"))
    assert spec["icon"] == f"{icon.resolve()},0"
    assert spec["app_id"] == APP_ID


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
