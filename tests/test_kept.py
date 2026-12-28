"""What the page remembers over a new start of Bridge, on the page's side (ON-049). The service's side is in test_unsent.py."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from bridge.server import _PAGE_KEEPS
from bridge.unsent import MAX_CHARS

JS = Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js"

_PAGE = """
const stored = new Map();
globalThis.localStorage = { getItem: (k) => stored.get(k) ?? null, setItem: (k, v) => { stored.set(k, String(v)); } };
globalThis.document = { documentElement: { dataset: {}, style: { setProperty() {} } } };
const timers = [];
globalThis.setTimeout = (fn, ms) => timers.push({ fn, ms });
const pause = async () => { for (const t of timers.splice(0)) t.fn(); for (let i = 0; i < 5; i++) await null; };
const { remember, startRemembering } = await import("%s");
const store = await import("%s");
"""


def _say(script: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("needs Node")
    head = _PAGE % ((JS / "kept.js").as_uri(), (JS / "store.js").as_uri())
    done = subprocess.run([node, "--input-type=module", "-e", head + script], capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_bridge_is_told_the_last_value_and_what_it_missed():
    got = _say(
        """
        const told = [];
        let refuse = false;
        remember("before", "the page was connected");
        startRemembering(async (key, value) => { told.push([key, value]); if (refuse) throw new Error("gone"); });
        for (const width of ["200", "210", "220"]) remember("width", width);
        await pause();
        refuse = true;
        remember("theme", "paper");
        await pause();
        refuse = false;
        remember("width", "230");
        await pause();
        console.log(JSON.stringify({ told, stored: Object.fromEntries(stored) }));
        """
    )
    assert got["told"] == [["before", "the page was connected"], ["width", "220"], ["theme", "paper"], ["theme", "paper"], ["width", "230"]]
    assert got["stored"] == {"before": "the page was connected", "width": "230", "theme": "paper"}


def test_of_two_values_that_did_not_arrive_the_last_one_counts():
    got = _say(
        """
        const told = [];
        const waiting = [];
        startRemembering((key, value) => { told.push(value); return new Promise((yes, no) => waiting.push({ yes, no })); });
        remember("width", "200");
        await pause();
        remember("width", "300");
        await pause();
        for (const call of waiting) call.no(new Error("the connection is gone"));
        await pause();
        remember("theme", "paper");
        await pause();
        console.log(JSON.stringify(told));
        """
    )
    assert got == ["200", "300", "300", "paper"]


def test_of_the_earlier_messages_the_newest_that_bridge_takes():
    got = _say(
        """
        for (let i = 0; i < 60; i++) store.recordPromptHistory(`${i} ` + "\\u00e4\\"".repeat(2500), "/tmp/p");
        const all = localStorage.getItem("bridge.promptHistory");
        store.recordPromptHistory("x".repeat(400000), "/tmp/p");
        console.log(JSON.stringify({ all, after: localStorage.getItem("bridge.promptHistory"), here: store.getPromptHistory().length }));
        """
    )
    kept = [entry["text"].split()[0] for entry in json.loads(got["all"])]
    assert MAX_CHARS * 0.9 < len(got["all"]) < MAX_CHARS and kept == [str(n) for n in range(60 - len(kept), 60)]
    assert got["after"] == got["all"]  # one that is too long is left out, and takes nothing with it
    assert got["here"] == 61  # while the page is open it is there all the same


def test_bridge_keeps_whatever_the_page_remembers():
    """A name that only one side knows would be forgotten without a word."""
    scripts = "\n".join(path.read_text(encoding="utf-8") for path in JS.glob("*.js") if path.name != "kept.js")
    names = dict(re.findall(r'^const (\w+_KEY) = "([\w.]+)";', scripts, re.M))
    assert {names[key] for key in re.findall(r"\bremember\(\s*(\w+)", scripts)} == set(_PAGE_KEEPS)
