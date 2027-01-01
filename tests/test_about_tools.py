"""Every tool describes itself: page and phone read one description and know no tool by its id (Task 6)."""

from __future__ import annotations

import ast
import asyncio
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from aiohttp import test_utils

from bridge.about_tools import BUILT_IN, About, about, as_page
from bridge.adapters import claude_map, codex_options, vibe_options
from bridge.adapters.fake import FakeAdapter
from bridge.helper_words import Wanted, asked_for
from bridge.ledger import Ledger
from bridge.server import Hooks, build_app, make_manager

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "bridge"
GUI = BRIDGE / "gui"
PRICES = BRIDGE / "prices.json"

NAMES = {"claude": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "vibe": "Mistral Vibe", "agy": "Antigravity"}


def test_each_built_in_tool_says_what_it_is() -> None:
    def seen(harness: str) -> tuple:
        a = about(harness)
        more = None if a.ask_more is None else [dict(side) for side in a.ask_more]
        return a.name, a.short, a.mark, a.costs, a.costs_words, a.usual_mode, more

    assert set(BUILT_IN) == set(NAMES)
    assert seen("claude") == ("Claude Code", "CC", "claude", "plan", "Plan use", "auto", [{"mode": "auto"}, {"mode": "default"}])
    assert seen("codex") == ("Codex", "CX", None, "plan", "Plan use", "default", [{"mode": "default"}, {"mode": "ask"}])
    assert seen("opencode") == ("OpenCode", "OC", None, "plan", "Plan use", "build", None)
    assert seen("vibe") == ("Mistral Vibe", "MV", None, "allowance", "Monthly allowance", "accept-edits", [{"mode": "accept-edits"}, {"mode": "ask"}])
    assert seen("agy") == ("Antigravity", "AG", None, "dollars", "Dollars", "native-auto", [{"mode": "default", "approval": "auto"}, {"mode": "default", "approval": "ask"}])
    assert dict(about("opencode").mode_notes) == {"build": "Runs commands and edits files without asking."}
    assert set(about("agy").mode_notes) == {"native-auto"}
    assert all(not about(h).mode_notes for h in NAMES if h not in {"opencode", "agy"})
    assert all((about(h).files, about(h).queue) == (False, True) for h in NAMES)
    assert {h for h in NAMES if about(h).change_note} == {"codex"}  # a running turn keeps its settings (ON-058)


def _offered_modes() -> dict[str, set[str]]:
    """The modes each tool's own options offer: from its adapter, or from what it said when it was recorded."""

    def recorded(name: str) -> set[str]:
        for line in (ROOT / "tests" / "fixtures" / name).read_text(encoding="utf-8").splitlines():
            found = re.search(r'"id": ?"mode".*?"options": ?(\[.*?\])', line)
            if found:
                return {o["value"] for o in json.loads(found[1])}
        raise AssertionError(f"no modes in {name}")

    from bridge.adapters.agy_map import options_from_session

    # 1.6.7 adds native Auto to the 1.5.29 recording.
    modes = recorded("agy/session_open.jsonl") | {"auto"}
    mode, = options_from_session({"configOptions": [
        {"id": "mode", "options": [{"value": value} for value in modes]}
    ]})
    return {
        "claude": {v for v, _ in claude_map.ALLOWED_MODES},
        "codex": set(codex_options.MODES),
        "vibe": set(vibe_options.MODES),
        "opencode": recorded("opencode/handshake.jsonl"),
        "agy": {choice["value"] for choice in mode["choices"]},
    }


def test_every_mode_that_is_named_is_one_the_tool_offers() -> None:
    offered = _offered_modes()
    for harness in NAMES:
        a = about(harness)
        named = {a.usual_mode, *a.mode_notes, *(side["mode"] for side in a.ask_more or ())}
        assert named <= offered[harness], harness
        for side in a.ask_more or ():
            assert set(side) <= {"mode", "approval"} and side.get("approval", "auto") in ("auto", "ask"), harness


def test_a_tool_that_nobody_knows_has_its_id_as_its_name() -> None:
    a = about("acme")
    assert (a.name, a.short, a.mark, a.costs, a.costs_words, a.usual_mode, a.ask_more) == ("acme", "AC", None, "unknown", "Cost unknown", None, None)


def test_an_adapters_own_description_comes_first() -> None:
    class Acme:
        about = About("Acme Coder", "AC", None, "nothing", "Costs nothing")

    assert about("acme", Acme()) is Acme.about
    assert about("claude", Acme()) is Acme.about
    assert about("claude", object()).name == "Claude Code"


def test_the_fake_tool_brings_its_own_only_under_its_own_name() -> None:
    assert about("fake", FakeAdapter()).name == "Fake adapter"
    assert about("vibe", FakeAdapter(name="vibe")).name == "Mistral Vibe"


def _app(tmp_path: Path, adapters: dict):
    data, gui = tmp_path / "app", tmp_path / "gui"
    gui.mkdir(parents=True)
    (gui / "index.html").write_text("<html></html>", encoding="utf-8")
    hooks, ledger = Hooks(), Ledger(data / "ledger.sqlite", PRICES)
    hooks.unavailable_harnesses["agy"] = "not found"
    manager = make_manager(data, adapters, ledger, hooks)
    return build_app(manager, ledger, hooks, "secret-token", gui, data), manager


def _harnesses(tmp_path: Path, adapters: dict) -> dict:
    async def run() -> dict:
        app, manager = _app(tmp_path, adapters)
        async with test_utils.TestClient(test_utils.TestServer(app)) as client:
            async with client.ws_connect("/ws?token=secret-token") as ws:
                await ws.send_json({"id": "1", "op": "harnesses"})
                while (msg := await ws.receive_json(timeout=3)).get("id") != "1":
                    pass
        await manager.stop_all()
        return msg["result"]

    return asyncio.run(run())


def test_a_made_up_tool_needs_nothing_but_its_adapter(tmp_path: Path) -> None:
    class Acme(FakeAdapter):
        about = About("Acme Coder", "AC", None, "nothing", "Costs nothing", mode_notes={"go": "Goes."})

        def ready(self):
            return "loading", "Loading its model"

    answer = _harnesses(tmp_path, {"acme": Acme(name="acme")})
    assert answer["harnesses"]["acme"]["about"] == {
        "name": "Acme Coder", "short": "AC", "mark": None, "costs": {"kind": "nothing", "words": "Costs nothing"},
        "usual_mode": None, "ask_more": None, "mode_notes": {"go": "Goes."}, "change_note": None,
    }
    assert answer["harnesses"]["acme"]["ready"] == {"state": "loading", "says": "Loading its model"}


def test_the_page_and_python_name_a_tool_alike(tmp_path: Path) -> None:
    answer = _harnesses(tmp_path, {"codex": FakeAdapter(name="codex"), "opencode": FakeAdapter(name="opencode")})
    told = {h: info["about"] for h, info in answer["harnesses"].items()}
    assert told == {h: as_page(about(h)) for h in ("codex", "opencode")}
    assert answer["absent"] == {"agy": as_page(about("agy"))}  # said to be unavailable; the others are optional and nowhere

    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = f"""
const {{ store, setHarnesses, toolName }} = await import("{(GUI / 'js' / 'store.js').as_uri()}");
const before = ["claude", "vibe", "acme"].map((h) => toolName(h));
setHarnesses({json.dumps(answer)});
console.log(JSON.stringify([before, ["codex", "opencode", "agy"].map((h) => toolName(h))]));
"""
    out = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert out.returncode == 0, out.stderr
    before, after = json.loads(out.stdout.strip().splitlines()[-1])
    assert before == ["claude", "vibe", "acme"]  # before the answer: the id, never a wrong name
    assert after == [NAMES[h] for h in ("codex", "opencode", "agy")]


# What may hold a tool's display name all the same, and why. A file, or one string of a file by how it begins.
_OWN_MODULES = "sentences and log lines of a tool's adapter about its own program"
_READ_BY_A_MODEL = "a model reads it, and it stays word for word (tests/fixtures/helpers/tools.json)"
EXCEPTIONS: dict[str, str | dict[str, str]] = {
    "about_tools.py": "the descriptions themselves",
    "adapters/*": _OWN_MODULES,
    "claude_*.py": _OWN_MODULES,
    "codex_*.py": _OWN_MODULES,
    "vibe_*.py": _OWN_MODULES,
    "opencode_limits.py": _OWN_MODULES,
    "helpers.py": {
        "Sets the model that does the coding work": _READ_BY_A_MODEL,
        "Ask another AI model a question": _READ_BY_A_MODEL,
        "What it runs through, such as": _READ_BY_A_MODEL,
    },
    "work.py": {"Hand a piece of coding work": _READ_BY_A_MODEL, "A second model, through": _READ_BY_A_MODEL},
    "triage.py": {"What it runs through, such as": _READ_BY_A_MODEL},
    "gui/index.html": {'<span class="settings-help">Applies to Claude month-to-date': "about Claude Code's own transcripts, in a page that is fixed text"},
}
_A_NAME = re.compile(r"Claude Code|Codex|OpenCode|\bVibe\b|Antigravity")


def _python_strings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and node.body and isinstance(node.body[0], ast.Expr) and isinstance(node.body[0].value, ast.Constant)
    }
    joined = {id(part) for node in ast.walk(tree) if isinstance(node, ast.JoinedStr) for part in node.values}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):  # an f-string as a whole, so that its beginning can be told
            found.append("".join(part.value for part in node.values if isinstance(part, ast.Constant)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings | joined:
            found.append(node.value)
    return found


def _page_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"(?m)^\s*/\*.*?\*/", "", text, flags=re.S)
    return [re.sub(r"(^|\s)//\s.*$", "", line) for line in text.splitlines()]


def test_no_file_but_about_tools_holds_a_tools_display_name() -> None:
    files = [(p, _python_strings(p)) for p in sorted(BRIDGE.rglob("*.py"))]
    files += [(p, _page_lines(p)) for p in (*sorted((GUI / "js").glob("*.js")), GUI / "index.html")]
    wrong = []
    for path, texts in files:
        name = path.relative_to(BRIDGE).as_posix()
        allowed = [why for pattern, why in EXCEPTIONS.items() if Path(name).match(pattern)]
        for text in texts:
            if not _A_NAME.search(text) or any(isinstance(why, str) or text.strip().startswith(tuple(why)) for why in allowed):
                continue
            wrong.append(f"{name}: {text.strip()[:100]!r}")
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("harness", sorted(NAMES))
def test_an_operator_may_ask_for_a_helper_by_the_new_name(harness: str) -> None:
    from bridge.helper_words import HARNESS_WORDS

    assert asked_for(f"Ask GLM 5.3 through {NAMES[harness]} what it thinks.", Wanted(HARNESS_WORDS[harness], "GLM 5.3"))
