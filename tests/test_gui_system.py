"""What the page does differently on Linux and on Windows, in `system.js` and the style sheets (ON-044)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

GUI = Path(__file__).resolve().parent.parent / "bridge" / "gui"

_PAGE = """
globalThis.localStorage = { getItem: () => null, setItem: () => {} };
globalThis.document = { documentElement: { dataset: %s } };
globalThis.window = globalThis;
"""


def _in_the_page(tmp_path: Path, module: str, code: str, *, linux: bool) -> list:
    """What `code` gives, a list, with `m` for the module, on a page that Bridge served on that system."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    before = tmp_path / "page.mjs"  # its own module, so that the page is there before anything looks at it
    before.write_text(_PAGE % ('{ system: "linux" }' if linux else "{}"), encoding="utf-8")
    script = f"""import {json.dumps(before.as_uri())};
const m = await import({json.dumps((GUI / "js" / module).as_uri())});
console.log(JSON.stringify({code}));"""
    done = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize("module", ["system.js", "store.js"])
def test_one_folder_has_one_key(tmp_path: Path, module: str) -> None:
    key = "m.folderKey" if module == "system.js" else "m.normalizeFolderKey"

    def keys(*paths: str, linux: bool) -> list[str]:
        return _in_the_page(tmp_path, module, f"{json.dumps(paths)}.map({key})", linux=linux)

    app, small, slash, double, blank, root, empty = keys(
        "/home/op/App", "/home/op/app", "/home/op/app/", "/home/op//app//", "  /home/op/app ", "/", "", linux=True
    )
    assert app == "/home/op/App" != small == slash == double == blank == "/home/op/app"
    assert root == "/" and empty == ""
    assert keys("/home/op/a\\b", linux=True) == ["/home/op/a\\b"]  # a name like any other there
    assert keys("E:/dev/Bridge/", "e:\\dev\\bridge", "E:\\", "", linux=False) == ["e:\\dev\\bridge", "e:\\dev\\bridge", "e:\\", ""]


def test_the_backlog_has_the_folders_of_the_service(tmp_path: Path) -> None:
    items = [{"id": "1", "folder": "/home/op/App", "folder_key": "/home/op/App"}, {"id": "2", "folder": "/home/op/app", "folder_key": "/home/op/app"}]
    saved = [{"path": "/home/op/App/"}, {"path": "/home/op/app"}]
    code = f"m.groupItemsByProject({json.dumps(items)}, {json.dumps(saved)}).filter((s) => s.key).map((s) => [s.key, s.items.map((i) => i.id)])"
    assert _in_the_page(tmp_path, "backlog.js", code, linux=True) == [["/home/op/App", ["1"]], ["/home/op/app", ["2"]]]
    items = [{"id": "1", "folder": "E:\\dev\\App", "folder_key": "e:\\dev\\app"}]
    code = f"m.groupItemsByProject({json.dumps(items)}, [{{ path: 'E:/dev/app' }}]).filter((s) => s.key).map((s) => [s.key, s.items.map((i) => i.id)])"
    assert _in_the_page(tmp_path, "backlog.js", code, linux=False) == [["e:\\dev\\app", ["1"]]]


def test_a_path_in_an_answer_becomes_an_address(tmp_path: Path) -> None:
    linux = {
        "/home/op/Prüf ordner/a.py:12": "file:///home/op/Pr%C3%BCf%20ordner/a.py#L12",
        "/home/op/a.py:12:5": "file:///home/op/a.py#L12",
        "</home/op/my repo/a.py>": "file:///home/op/my%20repo/a.py",
        "/home/op/my%20repo/a#1.py": "file:///home/op/my%20repo/a%231.py",
        "/etc/hosts": "file:///etc/hosts",
        "/home/op/100%.txt": "file:///home/op/100%25.txt",
        "/compact": "/compact",
        "/home": "/home",
        "/model x/y": "/model x/y",
        "/homework/a.py": "/homework/a.py",
        "//server/x": "//server/x",
        "//home/op/a.py": "//home/op/a.py",
        "home/op/a.py": "home/op/a.py",
        "C:/dir/a.py:12": "C:/dir/a.py:12",
        "file:///home/op/a.py#L3": "file:///home/op/a.py#L3",
        "https://example.org/home/op": "https://example.org/home/op",
    }
    assert _in_the_page(tmp_path, "system.js", f"{json.dumps(list(linux))}.map(m.fileUrl)", linux=True) == list(linux.values())
    windows = {
        "C:/r/a.py:2": "file:///C:/r/a.py#L2",
        "/C:/my%20repo/a.py": "file:///C:/my%20repo/a.py",
        "<C:/my repo/a.py:12:5>": "file:///C:/my%20repo/a.py#L12",
        "C:\\r\\a#1.py": "file:///C:/r/a%231.py",
        "/home/op/a.py:12": "/home/op/a.py:12",
        "/compact": "/compact",
    }
    assert _in_the_page(tmp_path, "system.js", f"{json.dumps(list(windows))}.map(m.fileUrl)", linux=False) == list(windows.values())


def test_only_a_local_file_is_a_link(tmp_path: Path) -> None:
    urls = ["file:///home/op/a.py#L3", "file://localhost/home/op/a.py", "file:///C:/r/a.py", "file://server/x", "file:////server/x", "file:///", "https://x/", ""]
    code = f"{json.dumps(urls)}.map(m.isFileUrl)"
    assert _in_the_page(tmp_path, "system.js", code, linux=True) == [True, True, False, False, False, False, False, False]
    assert _in_the_page(tmp_path, "system.js", code, linux=False) == [False, False, True, False, False, False, False, False]


def test_programs_and_examples_have_the_systems_own_names(tmp_path: Path) -> None:
    code = "[m.onLinux, m.EXAMPLE_FOLDER, m.EXAMPLE_COMMAND, m.openerLabels]"
    linux = _in_the_page(tmp_path, "system.js", code, linux=True)
    windows = _in_the_page(tmp_path, "system.js", code, linux=False)
    assert linux[0] is True and linux[1].startswith("/home/") and "\\" not in linux[2]
    assert linux[3] == {"vscode": "VS Code (code -g)", "notepad": "Text editor", "explorer": "File manager", "system": "System default"}
    assert windows == [False, "E:\\dev\\my-repo", '"C:\\Tools\\ed.exe" {path}:{line}', {"vscode": "VS Code (code -g)", "notepad": "Notepad", "explorer": "File Explorer", "system": "System default"}]


def test_only_one_module_knows_paths_of_either_kind() -> None:
    """A drive letter anywhere else would be wrong on one of the two."""
    for path in sorted((GUI / "js").glob("*.js")):
        if path.name == "system.js":
            continue
        code = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("//"))
        assert not re.search(r"[\"'` ][A-Z]:\\\\", code), path.name


def _rules(name: str) -> str:
    return re.sub(r"/\*.*?\*/", "", (GUI / name).read_text(encoding="utf-8"), flags=re.S)


def test_every_font_list_has_a_font_of_linux_before_its_generic_one() -> None:
    lists = re.findall(r"--(font|mono):\s*([^;]+);", _rules("themes.css"))
    assert len(lists) == 12
    for _name, fonts in lists:
        names = [f.strip().strip('"') for f in fonts.split(",")]
        fixed = names[-1] == "monospace"
        assert names[-3:-1] == (["Ubuntu Mono", "DejaVu Sans Mono"] if fixed else ["Ubuntu", "Noto Sans"]), names
        assert names[-1] in ("monospace", "sans-serif")
        assert names[0].startswith("Cascadia" if fixed else "Segoe UI")  # Windows finds its own first, as before


def test_a_button_has_the_themes_font_on_linux() -> None:
    """Qt gives one without a font of its own a serif font. On Windows nothing changes."""
    css = _rules("style.css")
    assert re.search(r':where\(\[data-system="linux"\]\)\s+:is\(button,\s*input,\s*select,\s*textarea\)\s*\{\s*font-family:\s*var\(--font\);\s*\}', css)
