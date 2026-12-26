from __future__ import annotations

import os
import subprocess
import time
import webbrowser
from pathlib import Path
from types import SimpleNamespace

import pytest

from bridge import system

from bridge.openers import (
    FileTarget,
    OpenerError,
    build_command,
    open_file_uri,
    parse_file_uri,
    resolve_opener,
)


windows = pytest.mark.skipif(os.name != "nt", reason="Windows: drives and its programs")
linux = pytest.mark.skipif(os.name == "nt", reason="Linux: its paths and its programs")


@windows
def test_parse_file_uri_with_line_range_and_encoded_spaces():
    target = parse_file_uri("file:///E:/dev/my%20repo/bridge/app.py#L12-L20")
    assert target.path == Path("E:/dev/my repo/bridge/app.py")
    assert target.line == 12
    assert target.end_line == 20


@windows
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
@windows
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


@windows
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


@windows
def test_build_command_vscode_falls_back_to_system_only_for_non_executables():
    safe = FileTarget(path=Path("E:/dev/readme.md"))
    name, argv = build_command(safe, "vscode", which=lambda _n: None)
    assert name == "system"
    assert argv is None

    for ext in (".exe", ".bat", ".cmd", ".ps1", ".lnk"):
        exe = FileTarget(path=Path(f"E:/dev/script{ext}"))
        with pytest.raises(OpenerError):
            build_command(exe, "vscode", which=lambda _n: None)


@windows
@pytest.mark.parametrize("ext", [".exe", ".bat", ".cmd", ".ps1", ".lnk", ".vbs", ".msi", ".reg"])
def test_system_opener_refuses_executable_extensions(ext):
    target = FileTarget(path=Path(f"E:/dev/tool{ext}"))
    with pytest.raises(OpenerError):
        build_command(target, "system")


@windows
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


# ---- Linux ----


@linux
def test_an_address_of_a_file_on_linux():
    target = parse_file_uri("file:///home/op/Pr%C3%BCf%20100%25/a.py#L12-L20")
    assert target == FileTarget(Path("/home/op/Prüf 100%/a.py"), 12, 20)
    assert parse_file_uri("file://localhost/etc/hosts").path == Path("/etc/hosts")
    for bad in ("file://server/share/a.txt", "file:////server/share/a.txt", "file:///", "file:///C:/r/a.py", "https://x/a", "/home/op/a.py", "", "file:///a%00b"):
        with pytest.raises(OpenerError):
            parse_file_uri(bad)


THERE = FileTarget(Path("/home/op/Prüf 100%/a.py"), 12)
ADDRESS = "file:///home/op/Pr%C3%BCf%20100%25/a.py"


def _found(name: str) -> str | None:
    return f"/usr/bin/{name}"


@linux
def test_the_programs_on_linux():
    assert build_command(THERE, "vscode", which=_found) == ("vscode", ["/usr/bin/code", "-g", "/home/op/Prüf 100%/a.py:12"])
    assert build_command(FileTarget(THERE.path), "vscode", which=_found) == ("vscode", ["/usr/bin/code", str(THERE.path)])
    assert build_command(THERE, "system", which=_found) == ("system", None)
    assert build_command(THERE, "vscode", which=lambda _n: None) == ("system", None)
    assert build_command(THERE, ["ed", "{path}:{line}"], which=_found) == ("custom", ["/usr/bin/ed", f"{THERE.path}:12"])


@pytest.fixture
def _desktop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Stand-ins for the desktop's programs. Each writes down what it was called with; `says` gives those lines."""
    programs, said = tmp_path / "programs", tmp_path / "said"
    programs.mkdir()

    def put(name: str, more: str = "") -> None:
        (programs / name).write_text(f'#!/bin/sh\n{more}\nprintf "%s\\n" "{name}" "$@" >> "{said}"\n', encoding="utf-8")
        (programs / name).chmod(0o755)

    for name in ("xdg-open", "gtk-launch", "busctl"):
        put(name)
    put("xdg-mime", 'echo org.x.editor.desktop; exit')
    monkeypatch.setenv("PATH", f"{programs}:{os.environ['PATH']}")

    def says(last: str) -> list[str]:
        until = time.monotonic() + 5
        while not (said.exists() and said.read_text(encoding="utf-8").rstrip("\n").endswith(last)):
            assert time.monotonic() < until, said.read_text(encoding="utf-8") if said.exists() else "nothing was started"
            time.sleep(0.01)
        lines = said.read_text(encoding="utf-8").splitlines()
        said.unlink()
        return lines

    says.put = put
    return says


@linux
def test_the_text_editor_is_the_desktops(_desktop):
    name, argv = build_command(THERE, "notepad")
    assert name == "notepad"
    system.start_program(argv)
    assert _desktop(ADDRESS) == ["gtk-launch", "org.x.editor.desktop", ADDRESS]
    _desktop.put("gtk-launch", "exit 2")  # the program that is named there is gone
    system.start_program(argv)
    assert _desktop(ADDRESS) == ["xdg-open", ADDRESS]


@linux
def test_the_file_manager_shows_the_file_or_else_its_folder(_desktop):
    name, argv = build_command(THERE, "explorer")
    assert name == "explorer"
    system.start_program(argv)
    said = _desktop(ADDRESS)
    assert said[:3] == ["busctl", "--user", "call"] and "org.freedesktop.FileManager1" in said and "ShowItems" in said
    assert "xdg-open" not in said
    _desktop.put("busctl", "exit 1")  # no file manager that knows how
    system.start_program(argv)
    assert _desktop("/home/op/Prüf 100%") == ["xdg-open", "/home/op/Prüf 100%"]


@linux
def test_the_systems_own_way_and_links(_desktop, tmp_path):
    system.open_path(tmp_path / "a b.md")
    assert _desktop("a b.md") == ["xdg-open", str(tmp_path / "a b.md")]
    assert system.open_url("https://example.org/?a=1&b=$HOME") is True
    assert _desktop("HOME") == ["xdg-open", "https://example.org/?a=1&b=$HOME"]


@linux
def test_what_pywebview_opens_goes_the_same_way(monkeypatch):
    from bridge import system_linux

    opened = []
    monkeypatch.setattr("bridge.system_linux.open_url", lambda url: opened.append(url) or True)
    monkeypatch.setattr(webbrowser, "_tryorder", None)
    monkeypatch.setattr(webbrowser, "_browsers", {})
    system_linux._links_go_outside()
    webbrowser.register("other", None, SimpleNamespace(open=lambda url, *_: opened.append(f"other: {url}") or True))  # as on a desktop
    assert webbrowser.open("https://example.org/", 2, True) is True and opened == ["https://example.org/"]
    for url in ("file:///etc/passwd", "vscode://file/etc/passwd", "mailto:a@example.org", "x-scheme:y"):
        webbrowser.open(url, 2, True)
    assert len(opened) == 1  # nobody else is asked either


@linux
@pytest.mark.parametrize("name", ["run", "tool.desktop", "tool.sh", "tool.run", "Tool.AppImage", "tool.JAR", "tool.exe", "tool.bat", "tool.ps1", "tool.js"])
def test_the_system_opener_runs_nothing_on_linux(tmp_path, name):
    file = tmp_path / name
    file.write_text("#!/bin/sh\n", encoding="utf-8")
    file.chmod(0o755 if name == "run" else 0o644)
    for preset, which in (("system", _found), ("vscode", lambda _n: None)):
        with pytest.raises(OpenerError, match=name):
            build_command(FileTarget(file), preset, which=which)
    assert build_command(FileTarget(file), "vscode", which=_found)[0] == "vscode"  # an editor only shows it
    notes = tmp_path / "notes.md"
    notes.write_text("x", encoding="utf-8")
    assert build_command(FileTarget(notes), "system") == ("system", None)


@linux
@pytest.mark.scope
def test_an_editor_outlives_bridge(tmp_path):
    """What Bridge starts itself is in its scope, and ends with it. An editor and a browser are not."""
    note = tmp_path / "note"
    system.start_program(["sh", "-c", f'cat /proc/self/cgroup > "{note}"'])
    until = time.monotonic() + 5
    while not (note.exists() and note.read_text()):
        assert time.monotonic() < until
        time.sleep(0.01)
    assert "/bridge-" not in note.read_text()
    assert "/bridge-" in subprocess.run(["cat", "/proc/self/cgroup"], capture_output=True, text=True).stdout


@linux
def test_open_file_uri_on_linux(tmp_path):
    file = tmp_path / "Prüf 100% notes.TXT"
    file.write_text("hello", encoding="utf-8")
    launched: list[list[str]] = []
    cfg = {"default": "system", "by_extension": {".txt": "vscode"}}
    assert open_file_uri(file.as_uri() + "#L3", cfg, runner=launched.append, which=_found) == {"opener": "vscode", "path": str(file)}
    assert launched == [["/usr/bin/code", "-g", f"{file}:3"]]
