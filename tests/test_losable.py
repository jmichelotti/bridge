"""What the page says it would lose if it were loaded anew (ON-045): the window asks before it gets a fresh engine."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

MODULE = (Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js" / "losable.js").as_uri()

# A page that has exactly the elements of `shown`: {selector's class: text in the field, or true}.
_PAGE = """
const { wouldLose, whileSending, watchTyping } = await import("%s");
const page = (shown) => {
  const all = (selector) => selector.split(",").map((s) => s.trim()).flatMap((s) => {
    const value = shown[s.replace(":not([hidden])", "")];
    return value === undefined ? [] : [{ value: value === true ? undefined : value }];
  });
  return { querySelectorAll: all };
};
"""


def _say(script: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("needs Node")
    done = subprocess.run(
        [node, "--input-type=module", "-e", _PAGE % MODULE + script], capture_output=True, text=True, encoding="utf-8", timeout=20
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.mark.parametrize(
    "shown, what",
    [
        ({}, None),
        ({".composer-textarea": "kept by Bridge"}, None),
        ({".card-input": "  "}, None),
        ({".composer-attachments": True}, "an attached file or picture"),
        ({".modal-backdrop": True}, "what is in the open dialog"),
        ({"[data-unsaved]": True}, "a text in the Backlog that could not be saved"),
        ({".card-input": "because"}, "an answer or a text that is not sent"),
        ({".question-options .selected": True}, "an answer or a text that is not sent"),
        ({".backlog-extract-panel .backlog-extract-textarea": "- one"}, "an answer or a text that is not sent"),
        ({".backlog-quick-add-input": "Buy milk"}, "an answer or a text that is not sent"),
    ],
)
def test_what_stays_until_somebody_ends_it(shown, what):
    wanted = None if what is None else {"what": what, "passing": False}
    assert _say(f"console.log(JSON.stringify(wouldLose([page({json.dumps(shown)})])));") == wanted
    # A pane that is not in the page at the moment, because another one is zoomed.
    assert _say(f"console.log(JSON.stringify(wouldLose([page({{}}), page({json.dumps(shown)})])));") == wanted


def test_what_is_soon_over():
    got = _say(
        """
        const seen = [];
        const look = () => seen.push(wouldLose([page({})]));
        await whileSending(async () => look());
        await whileSending(async () => { throw new Error("refused"); }).catch(() => {});
        look();
        let typed;
        let now = 1000;
        watchTyping({ addEventListener: (kind, fn) => { if (kind === "input") typed = fn; } }, () => now);
        look();
        typed();
        now += 9000; look();
        now += 2000; look();
        console.log(JSON.stringify(seen));
        """
    )
    assert got == [
        {"what": "a message that is being sent", "passing": True},
        None,
        None,
        {"what": "what you are typing", "passing": True},
        None,
    ]


def test_the_page_uses_the_names_that_are_asked_for():
    """A class renamed elsewhere would make the question blind."""
    gui = Path(__file__).resolve().parent.parent / "bridge" / "gui"
    script = "\n".join(f.read_text(encoding="utf-8") for f in (gui / "js").glob("*.js") if f.name != "losable.js")
    script += (gui / "index.html").read_text(encoding="utf-8")
    for name in ("composer-attachments", "modal-backdrop", "card-input", "question-options", "backlog-extract-panel", "backlog-extract-input", "backlog-extract-textarea", "backlog-quick-add-input"):
        assert f'"{name}' in script or f" {name}" in script, name
    assert script.count("whileSending(") >= 2  # a first message, and every other one
    assert "dataset.unsaved = " in script
