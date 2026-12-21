from __future__ import annotations

from pathlib import Path

import pytest

from bridge.openers import (
    FileTarget,
    OpenerError,
    build_command,
    open_file_uri,
    parse_file_uri,
    resolve_opener,
)


def test_parse_file_uri_with_line_range_and_encoded_spaces():
    target = parse_file_uri("file:///E:/dev/my%20repo/bridge/app.py#L12-L20")
    assert target.path == Path("E:/dev/my repo/bridge/app.py")
    assert target.line == 12
    assert target.end_line == 20


def test_parse_file_uri_single_line_and_no_fragment():
    t1 = parse_file_uri("file:///C:/Users/me/notes.txt#L7")
    assert t1.path == Path("C:/Users/me/notes.txt")
    assert t1.line == 7
    assert t1.end_line is None

    t2 = parse_file_uri("file:///C:/Users/me/notes.txt")
    assert t2.path == Path("C:/Users/me/notes.txt")
    assert t2.line is None
    assert t2.end_line is None

    t3 = parse_file_uri(r"file:///E:\dev\bridge\README.md#L4")
    assert t3.path == Path("E:/dev/bridge/README.md")
    assert t3.line == 4
    assert t3.end_line is None


@pytest.mark.parametrize(
    "bad_uri",
    [
        "https://example.com/file.py",
        "javascript:alert(1)",
        "file://server/share/a.txt",
        "file://///server/share/a.txt",
        "file:///relative/no/drive.txt",
        "not-a-uri",
        "",
    ],
)
def test_parse_file_uri_rejects_non_file_unc_and_non_drive_paths(bad_uri):
    with pytest.raises(OpenerError):
        parse_file_uri(bad_uri)


def test_resolve_opener_is_case_insensitive_and_falls_back_to_default():
    cfg = {
        "default": "vscode",
        "by_extension": {".txt": "notepad", ".PY": "vscode", ".custom": ["ed.exe", "{path}"]},
    }
    assert resolve_opener(Path("E:/a/README.TXT"), cfg) == "notepad"
    assert resolve_opener(Path("E:/a/mod.py"), cfg) == "vscode"
    assert resolve_opener(Path("E:/a/data.CUSTOM"), cfg) == ["ed.exe", "{path}"]
    assert resolve_opener(Path("E:/a/other.rs"), cfg) == "vscode"


def test_build_command_presets_and_custom_templates():
    target = FileTarget(path=Path("E:/dev/a.py"), line=15, end_line=22)

    # vscode with line
    name, argv = build_command(target, "vscode", which=lambda n: r"C:\VSCode\code.cmd" if n == "code" else None)
    assert name == "vscode"
    assert argv == [r"C:\VSCode\code.cmd", "-g", f"{target.path}:15"]

    # vscode without line
    target_no_line = FileTarget(path=Path("E:/dev/a.py"))
    name2, argv2 = build_command(
        target_no_line, "vscode", which=lambda n: r"C:\VSCode\code.cmd" if n == "code.cmd" else None
    )
    assert name2 == "vscode"
    assert argv2 == [r"C:\VSCode\code.cmd", str(target_no_line.path)]

    # notepad
    n_name, n_argv = build_command(target, "notepad", which=lambda _n: None)
    assert n_name == "notepad"
    assert n_argv == ["notepad.exe", str(target.path)]

    # explorer
    e_name, e_argv = build_command(target, "explorer", which=lambda _n: None)
    assert e_name == "explorer"
    assert e_argv == ["explorer.exe", f"/select,{target.path}"]

    # custom list with {path} and {line}
    c_name, c_argv = build_command(
        target,
        ["C:\\Tools\\subl.exe", "{path}:{line}"],
        which=lambda _n: None,
    )
    assert c_name == "custom"
    assert c_argv == ["C:\\Tools\\subl.exe", f"{target.path}:15"]

    # custom list without {path} appends target path
    c2_name, c2_argv = build_command(
        target_no_line,
        ["C:\\Tools\\viewer.exe", "--readonly"],
        which=lambda _n: None,
    )
    assert c2_name == "custom"
    assert c2_argv == ["C:\\Tools\\viewer.exe", "--readonly", str(target_no_line.path)]


def test_build_command_vscode_falls_back_to_system_only_for_non_executables():
    safe = FileTarget(path=Path("E:/dev/readme.md"))
    name, argv = build_command(safe, "vscode", which=lambda _n: None)
    assert name == "system"
    assert argv is None

    for ext in (".exe", ".bat", ".cmd", ".ps1", ".lnk"):
        exe = FileTarget(path=Path(f"E:/dev/script{ext}"))
        with pytest.raises(OpenerError):
            build_command(exe, "vscode", which=lambda _n: None)


@pytest.mark.parametrize("ext", [".exe", ".bat", ".cmd", ".ps1", ".lnk", ".vbs", ".msi", ".reg"])
def test_system_opener_refuses_executable_extensions(ext):
    target = FileTarget(path=Path(f"E:/dev/tool{ext}"))
    with pytest.raises(OpenerError):
        build_command(target, "system")


def test_open_file_uri_launches_matching_opener_for_existing_file(tmp_path):
    note = tmp_path / "my notes.TXT"
    note.write_text("hello", encoding="utf-8")
    uri = note.resolve().as_uri() + "#L3-L5"

    launched: list[list[str]] = []
    cfg = {"default": "vscode", "by_extension": {".txt": "notepad"}}

    res = open_file_uri(
        uri,
        cfg,
        runner=lambda argv: launched.append(argv),
        which=lambda _n: None,
    )
    assert res == {"opener": "notepad", "path": str(note.resolve())}
    assert launched == [["notepad.exe", str(note.resolve())]]


def test_open_file_uri_system_opener_uses_startfile_for_safe_file(tmp_path):
    doc = tmp_path / "guide.md"
    doc.write_text("# hi", encoding="utf-8")

    started: list[str] = []
    res = open_file_uri(
        doc.resolve().as_uri(),
        {"default": "system", "by_extension": {}},
        startfile=lambda p: started.append(p),
    )
    assert res == {"opener": "system", "path": str(doc.resolve())}
    assert started == [str(doc.resolve())]


def test_open_file_uri_refuses_missing_file_directory_and_executable_system(tmp_path):
    missing = tmp_path / "does_not_exist.py"
    with pytest.raises(OpenerError, match="does not exist"):
        open_file_uri(missing.resolve().as_uri(), {"default": "vscode", "by_extension": {}})

    folder = tmp_path / "sub"
    folder.mkdir()
    with pytest.raises(OpenerError, match="not a file"):
        open_file_uri(folder.resolve().as_uri(), {"default": "vscode", "by_extension": {}})

    script = tmp_path / "run.ps1"
    script.write_text("Write-Host hi", encoding="utf-8")
    with pytest.raises(OpenerError):
        open_file_uri(
            script.resolve().as_uri(),
            {"default": "system", "by_extension": {}},
            startfile=lambda _p: pytest.fail("startfile must never be called for executables"),
        )
