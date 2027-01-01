"""What the page makes of a triage's offers, in `offers.js` (ON-047). The page itself is tried in the real window (tests/e2e/test_triage.py)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

JS = Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js"

# As much of a page as a box needs: elements that know their children, their classes and who listens.
_PAGE = """
import { readFileSync } from "node:fs";
class Node_ {
  parentNode = null;
  remove() { if (this.parentNode) this.parentNode.childNodes = this.parentNode.childNodes.filter((c) => c !== this); this.parentNode = null; }
}
class Text_ extends Node_ { constructor(data) { super(); this.data = String(data); } get textContent() { return this.data; } }
class El extends Node_ {
  constructor(tag) {
    super();
    Object.assign(this, { tagName: tag.toUpperCase(), childNodes: [], dataset: {}, attrs: {}, listeners: {}, hidden: false, disabled: false, title: "", names: new Set() });
    this.style = { setProperty() {} };
    this.classList = { add: (...n) => n.forEach((x) => this.names.add(x)), remove: (...n) => n.forEach((x) => this.names.delete(x)), contains: (n) => this.names.has(n), toggle: (n, on = !this.names.has(n)) => (on ? this.names.add(n) : this.names.delete(n), on) };
  }
  get className() { return [...this.names].join(" "); }
  set className(v) { this.names = new Set(String(v).split(/\\s+/).filter(Boolean)); }
  get children() { return this.childNodes.filter((c) => c instanceof El); }
  get textContent() { return this.childNodes.map((c) => c.textContent).join(""); }
  set textContent(v) { this.childNodes = v === "" ? [] : [new Text_(v)]; }
  appendChild(c) { if (c.tagName === "#FRAGMENT") { [...c.childNodes].forEach((x) => this.appendChild(x)); return c; } c.remove(); c.parentNode = this; this.childNodes.push(c); return c; }
  append(...all) { all.forEach((c) => this.appendChild(c instanceof Node_ ? c : new Text_(c))); }
  replaceChildren(...all) { this.childNodes = []; this.append(...all); }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); }
  click() { return Promise.all((this.listeners.click || []).map((fn) => fn({ preventDefault() {}, stopPropagation() {} }))); }
  all(test) { return this.children.flatMap((c) => [...(test(c) ? [c] : []), ...c.all(test)]); }
  querySelectorAll(sel) { return this.all((c) => (sel.startsWith(".") ? sel.slice(1).split(".").every((n) => c.names.has(n)) : c.tagName === sel.toUpperCase())); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
globalThis.localStorage = { getItem: () => null, setItem: () => {} };
globalThis.document = {
  documentElement: { dataset: { system: "linux" } }, createElement: (t) => new El(t), createElementNS: (_n, t) => new El(t), createTextNode: (t) => new Text_(t),
  createDocumentFragment: () => new El("#fragment"), getElementById: () => null, addEventListener() {},
};
globalThis.window = globalThis;
const copied = [];
Object.defineProperty(globalThis, "navigator", { value: { clipboard: { writeText: async (t) => void copied.push(t) } }, configurable: true });
const m = { ...(await import("%s")), ...(await import("%s")) };
const given = JSON.parse(readFileSync(0, "utf8"));
const calls = [];
const ctx = {
  ws: { call: async (op, args) => (calls.push([op, args]), {}) },
  openHandoffModal: (about) => calls.push(["sheet", about]), focusPane: (n) => calls.push(["focus", n]), openSessionInNewPane: (s) => calls.push(["pane", s]),
};
/** What somebody sees of a box: its lines that show, and its buttons. */
const seen = (el) => ({
  lines: el.all((c) => c.names.has("offer-line-text") && !c.hidden && c.textContent).map((c) => c.textContent),
  buttons: el.querySelectorAll("button").filter((b) => !b.hidden).map((b) => (b.disabled ? `(${b.textContent})` : b.textContent)),
});
const click = (el, label) => el.querySelectorAll("button").find((b) => b.textContent === label && !b.hidden && !b.disabled).click();
console.log(JSON.stringify(await (async () => { %s })()) ?? "null");
"""


def _run(code: str, **given: Any) -> Any:
    """What `code` returns, with the modules in `m` and these values in `given`."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("needs Node")
    script = _PAGE % ((JS / "store.js").as_uri(), (JS / "offers.js").as_uri(), code)
    done = subprocess.run([node, "--input-type=module", "-e", script], input=json.dumps(given), capture_output=True, text=True, encoding="utf-8", timeout=20, env={**os.environ, "TZ": "UTC", "LC_ALL": "en_GB.UTF-8"})
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


NOW = datetime(2026, 12, 26, 16, 0, tzinfo=UTC).timestamp()
FIVE_PAST_TWO = datetime(2026, 12, 26, 14, 5, tzinfo=UTC).timestamp()
OFFER = {
    "offer": "3f2a91c0", "tasks": [{"item_id": "i1", "key": "198", "title": "Speed up the export"}, {"item_id": "i2", "key": "209", "title": "Export forgets the last page"}],
    "folder_name": "demoapp", "folder": "/p/demoapp", "prompt": "# Objective\n\nMake it fast.", "harness": "claude", "harness_label": "Claude Code", "model": "opus", "model_label": "Opus 5.6",
    "effort": "high", "after": "187 (same files)", "why": "Two causes in one place.", "checked": "stands on its own, and the files are there.", "chat": "triage",
}  # fmt: skip


def _choices(*names: str) -> list[dict[str, str]]:
    return [{"value": n, "label": n.capitalize()} for n in names]


HARNESSES = {
    "claude": {
        "options": [
            {"name": "model", "label": "Model", "value": "sonnet", "choices": [{"value": "opus", "label": "Opus 5.6"}, {"value": "sonnet", "label": "Sonnet 5.6"}]},
            {"name": "effort", "label": "Effort", "value": "medium", "choices": _choices("low", "medium", "high"), "choices_by_model": {"opus": _choices("low", "medium", "high"), "sonnet": _choices("low", "medium")}},
            {"name": "mode", "label": "Mode", "value": "auto", "choices": _choices("default", "auto", "plan")},
        ]
    },
    "opencode": {"options": None},
}


def test_offer_line() -> None:
    def _line(**other: Any) -> str:
        return _run("return m.offerLine(given.offer)", offer={**OFFER, **other})

    assert _line() == "demoapp · Opus 5.6, high · tasks 198, 209 · after 187 (same files)"
    assert _line(tasks=OFFER["tasks"][:1], effort=None, after="") == "demoapp · Opus 5.6 · task 198"
    own = {"item_id": "i3", "key": "", "title": "A new icon"}
    assert _line(tasks=[own], after="After 187") == "demoapp · Opus 5.6, high · task “A new icon” · after 187"
    assert _line(tasks=[OFFER["tasks"][0], own], after="", harness="opencode", harness_label="opencode", model_label="GLM-5.3") == "demoapp · GLM-5.3, high, through opencode · tasks 198, “A new icon”"


BOX = """
m.store.harnesses = given.harnesses || {};
const box = m.buildOfferCard({ data: given.offer, _state: given.state || null }, "triage", ctx);
"""


def test_who_has_checked_it() -> None:
    def _box(**other: Any) -> Any:
        return _run(BOX + 'return [seen(box.el).lines, box.el.all((c) => c.tagName === "IMG" || c.tagName === "B").length];', offer={**OFFER, **other})

    assert _box() == [["demoapp · Opus 5.6, high · tasks 198, 209 · after 187 (same files)", "Two causes in one place.", "Checked: stands on its own, and the files are there."], 0]
    assert _box(checked="", why="")[0] == ["demoapp · Opus 5.6, high · tasks 198, 209 · after 187 (same files)", "Nobody else has checked this prompt."]
    signs = '<img src=x onerror="alert(1)"> <b>good</b>'
    assert _box(checked=signs, why=signs, tasks=[{"item_id": "i", "key": "", "title": signs}], after=signs) == [
        [f"demoapp · Opus 5.6, high · task “{signs}” · after {signs}", signs, f"Checked: {signs}"], 0
    ]


def test_what_the_sheet_is_filled_with() -> None:
    def _sheet(**other: Any) -> Any:
        return _run("m.store.harnesses = given.harnesses; return m.sheetFor(given.offer, m.store.harnesses);", offer={**OFFER, **other}, harnesses=HARNESSES)

    filled = {"folder": "/p/demoapp", "harness": "claude", "options": {"model": "opus", "effort": "high", "mode": "auto"}, "text": OFFER["prompt"], "warning": "", "missing": ""}
    assert _sheet() == filled
    assert _sheet(effort=None)["options"] == {"model": "opus", "effort": "medium", "mode": "auto"}  # the harness's own choice, for the operator to see
    unknown = _sheet(harness="opencode", harness_label="opencode", model="opencode-go/glm-5.3", model_label="GLM-5.3")  # its models are not loaded yet
    assert unknown == {**filled, "harness": "opencode", "options": {"model": "opencode-go/glm-5.3", "effort": "high"}}


def test_the_offered_model_is_gone() -> None:
    def _sheet(**other: Any) -> Any:
        return _run("m.store.harnesses = given.harnesses; return m.sheetFor(given.offer, m.store.harnesses);", offer={**OFFER, **other}, harnesses=HARNESSES)

    gone = _sheet(model="opus-4", model_label="Opus 4")
    assert (gone["folder"], gone["text"], gone["harness"]) == ("/p/demoapp", OFFER["prompt"], "claude")
    assert gone["options"] == {"model": "sonnet", "effort": "medium", "mode": "auto"}  # as for any item
    assert gone["warning"] == "Opus 4 is not offered by Claude Code here any more. Choose another one."
    assert _sheet(model="sonnet", model_label="Sonnet 5.6")["warning"] == "Sonnet 5.6 has no effort “high” here any more. Choose another one."
    no_harness = _sheet(harness="vibe", harness_label="Vibe")
    assert (no_harness["harness"], no_harness["warning"]) == ("claude", "Vibe is not on this computer any more. Choose another one.")


def _box(state: dict[str, Any] | None = None, *, sessions: tuple[str, ...] = ("s2",), **other: Any) -> tuple[list[str], list[str]]:
    """What stands below "Checked" in a box, and its buttons."""
    code = BOX.replace("const box", "for (const s of given.sessions) m.store.sessions.set(s, { session_id: s, title: s });\nconst box")
    said = _run(code + "return seen(box.el);", offer={**OFFER, **other}, state=state, sessions=list(sessions), harnesses=HARNESSES)
    return said["lines"][3:], said["buttons"]


def _state(state: str, **other: Any) -> dict[str, Any]:
    return {"offer": "3f2a91c0", "state": state, "session_id": None, "prompt_is": "none", "report_is": "none", "at": FIVE_PAST_TWO, "copied_at": None, "checked_at": None, **other}


def test_the_states_of_a_box(monkeypatch: pytest.MonkeyPatch) -> None:
    def _when(ts: float) -> str:
        return _run("return m.formatWhen(given.ts)", ts=ts)

    at, later = _when(FIVE_PAST_TWO), _when(FIVE_PAST_TWO + 3600)
    launch = ["Copy", "Launch fresh session…"]
    assert _box() == ([], launch)
    assert _box(_state("open")) == ([], launch)
    assert _box(_state("open", copied_at=FIVE_PAST_TWO)) == ([f"Copied {at}"], launch)
    assert _box(_state("starting", session_id="s2")) == (["Launching…"], ["Copy", "(Launch fresh session…)"])

    started = _state("started", session_id="s2", prompt_is="sent")
    assert _box(started) == ([f"Started {at}"], ["Copy", "Open chat"])
    assert _box({**started, "copied_at": FIVE_PAST_TWO + 3600}) == ([f"Started {at} · Copied {later}"], ["Copy", "Open chat"])
    assert _box({**started, "prompt_is": "unknown"}) == ([f"Started {at}", "Bridge ended while it sent the prompt. Look whether it has arrived."], ["Copy", "Open chat"])
    assert _box({**started, "prompt_is": "none"}) == ([f"Started {at}", "Its prompt has not been sent. It waits in the message box of that chat."], ["Copy", "Open chat"])
    assert _box(started, sessions=()) == ([f"Started {at}", "Its chat was deleted."], ["Copy"])

    finished = _state("finished", session_id="s2", prompt_is="sent")
    assert _box(finished) == ([f"Finished {at}"], ["Copy", "Open chat", "Have it checked"])
    assert _box({**finished, "session_id": None, "copied_at": FIVE_PAST_TWO + 3600}) == ([f"Finished {at} · Copied {later}"], ["Copy", "Have it checked"])
    assert _box({**finished, "report_is": "sending"}) == ([f"Finished {at}"], ["Copy", "Open chat", "(Have it checked)"])
    assert _box({**finished, "report_is": "sent", "checked_at": FIVE_PAST_TWO + 3600}) == ([f"Finished {at} · Given to the triage to check {later}"], ["Copy", "Open chat"])
    assert _box({**finished, "checked_at": FIVE_PAST_TWO + 3600}) == ([f"Finished {at} · Looked at by the triage {later}"], ["Copy", "Open chat", "Have it checked"])  # by itself
    assert _box({**finished, "report_is": "unknown"}) == ([f"Finished {at}", "Bridge does not know whether the report has arrived."], ["Copy", "Open chat", "Have it checked"])

    assert _box(_state("replaced")) == (["Replaced by a newer prompt"], ["Copy"])
    assert _box(_state("withdrawn")) == (["Its tasks are closed"], ["Copy"])
    assert _box(folder=None) == (["demoapp is not on this computer."], ["Copy"])
    assert _box(_state("open", copied_at=FIVE_PAST_TWO), folder=None) == ([f"Copied {at}", "demoapp is not on this computer."], ["Copy"])


def test_a_box_changes_in_place_and_its_buttons_work() -> None:
    code = """
    const log = (kind, data, seq) => m.applyRecord("triage", { seq, ts: 1, kind, data });
    log("chat_offer", given.offer, 1);
    const rec = m.store.logs.get("triage").records[0];
    m.store.sessions.set("s2", { session_id: "s2", title: "Faster export" });
    const box = m.buildOfferCard(rec, "triage", ctx), el = box.el;
    const at = [seen(el).buttons];
    await click(el, "Copy");
    await click(el, "Launch fresh session…");
    log("chat_offer_state", { ...given.state, state: "started", session_id: "s2", prompt_is: "sent" }, 2);
    log("chat_offer_state", { ...given.state, offer: "another", state: "replaced" }, 3);
    box.update(rec);
    at.push(seen(el).buttons);
    await click(el, "Open chat");
    log("chat_offer_state", { ...given.state, state: "finished", session_id: "s2", prompt_is: "sent" }, 4);
    box.update(rec);
    at.push(seen(el).buttons);
    await click(el, "Have it checked");
    return { at, calls, copied, records: m.store.logs.get("triage").records.length, updated: rec._updatedSeq };
    """
    said = _run(code, offer=OFFER, state=_state("open"))
    assert said["at"] == [["Copy", "Launch fresh session…"], ["Copied", "Open chat"], ["Copied", "Open chat", "Have it checked"]]  # for a moment after the click
    copy, sheet, pane, check = said["calls"]
    assert said["copied"] == [OFFER["prompt"]] and copy == ["offer_copied", {"offer": "3f2a91c0"}]
    assert sheet[0] == "sheet" and (sheet[1]["offer"], sheet[1]["sourceSessionId"]) == (OFFER, "triage")
    assert pane == ["pane", "s2"] and check == ["offer_check", {"offer": "3f2a91c0", "session": "triage"}]
    assert (said["records"], said["updated"]) == (1, 4)  # one box, whatever becomes of it


def test_the_line_of_a_report() -> None:
    """In the triage chat, where the report of a finished chat has come in. It unfolds to what the chat was told."""

    def _line(text: str, state: Any = None) -> Any:
        code = """
        m.store.sessions.set("s2", { session_id: "s2", title: 'Upgrade @types/node, "now" <b>or</b> never' });
        const offersById = new Map(given.state ? [["3f2a91c0", { data: {}, _state: given.state }]] : []);
        const [line] = h.reportLines({ origin: "report", reports: ["3f2a91c0"], blocks: [{ type: "text", text: given.text }] }, { helpersById: new Map(), offersById });
        return line.children.map((c) => c.textContent);
        """
        return _run(f'const h = await import("{(JS / "helpers.js").as_uri()}");' + code, text=text, state=state)

    # The title comes from the chat itself. In the text it has a backslash, and may have anything.
    told = '[Bridge] The chat "Upgrade \\@types/node, \\"now\\" <b>or</b> never" has finished its tasks: 198 "x". It is done.\nMore.'
    assert _line(told, _state("finished", session_id="s2")) == ['Report from Upgrade @types/node, "now" <b>or</b> never', told]
    assert _line(told, _state("finished", session_id="gone"))[0] == "Report from a chat that was deleted since"
    assert _line(told, _state("finished"))[0] == "Report from a chat that Bridge does not know"  # its prompt was copied
    assert _line("[Bridge] Report from GLM") == ["Report from a helper", "[Bridge] Report from GLM"]


ROWS = [
    {"item_id": "i1", "key": "198", "title": "Speed up the export", "from": "", "to": "demoapp", "here": True},
    {"item_id": "i2", "key": "204", "title": "Tidy the menu", "from": "demoapp", "to": "tools", "here": True},
    {"item_id": "i3", "key": "", "title": "A new <b>icon</b>", "from": "", "to": "demoapp", "here": True},
    {"item_id": "i4", "key": "187", "title": "Print it", "from": "", "to": "sample-repo", "here": False},
    {"item_id": "i5", "key": "210", "title": "Look into this", "from": "tools", "to": "", "here": True},
]


def test_the_box_of_a_sorting() -> None:
    code = """
    const log = (kind, data, seq) => m.applyRecord("triage", { seq, ts: 1, kind, data });
    log("sorting_offer", { sorting: "5c1e", rows: given.rows }, 1);
    const rec = m.store.logs.get("triage").records[0];
    const box = m.buildSortingCard(rec, "triage", ctx), el = box.el;
    const rows = () => el.querySelectorAll(".sorting-row").map((r) => r.children.map((c) => c.textContent));
    const first = { title: el.querySelector(".md-prompt-badge").textContent, rows: rows(), ...seen(el), bold: el.querySelectorAll("b").length };
    await click(el, "Sort them");
    log("sorting_offer_state", { sorting: "5c1e", state: "sorted", left: given.left, at: given.at }, 2);
    box.update(rec);
    return { first, then: seen(el), calls, when: m.formatWhen(given.at) };
    """
    said = _run(code, rows=ROWS, left=["198", "b-i3"], at=FIVE_PAST_TWO)
    assert said["first"] == {
        "title": "Sort 5 tasks into folders", "bold": 0, "lines": [], "buttons": ["Sort them"],
        "rows": [["demoapp", "198 Speed up the export · A new <b>icon</b>"], ["tools", "204 Tidy the menu (now in demoapp)"], ["sample-repo (not on this computer)", "187 Print it"], ["no folder", "210 Look into this (now in tools)"]],
    }  # fmt: skip
    assert said["calls"] == [["sorting_apply", {"session": "triage", "sorting": "5c1e"}]]
    assert said["then"] == {"lines": [f"Sorted {said['when']}", "Left as they are, because somebody else has sorted or closed them since: 198, A new <b>icon</b>"], "buttons": []}
    assert _run(code, rows=ROWS[:1], left=[], at=FIVE_PAST_TWO)["then"]["lines"] == [f"Sorted {said['when']}"]


# ---- the button ----

BUILT_IN = {"id": "builtin:triage", "name": "triage", "source": "builtin", "bridge_tools": ["triage"], "harness": "claude", "effort": "high"}
OWN = {**BUILT_IN, "id": "library:triage", "source": "library", "overrides_builtin": True}
SAVED = {"triage": {"folder": "/p/fleet", "model": "opus", "effort": "high", "mode": ""}}


def _chat(number: str, state: str, made: float, **other: Any) -> dict[str, Any]:
    return {"session_id": number, "state": state, "created_at": made, "helper": None, "blueprint": {"source": "builtin", "bridge_tools": ["triage"]}, **other}


def _action(*chats: dict[str, Any], settings: Any = SAVED, agents: Any = (BUILT_IN,), harnesses: Any = HARNESSES) -> Any:
    code = "m.store.harnesses = given.harnesses; const a = m.triageAction(given.chats, given.settings, given.agents, given.harnesses); return a && { ...a, agent: a.agent?.id };"
    return _run(code, chats=chats, settings=settings, agents=agents, harnesses=harnesses)


def test_what_the_button_does() -> None:
    launch = {"open": "launch", "agent": "builtin:triage", "harness": "claude", "folder": "/p/fleet", "options": {"model": "opus", "effort": "high", "mode": "auto"}}
    assert _action() == launch
    assert _action(harnesses={}) is None and _action(agents=[]) is None
    fallback = _action(harnesses={"opencode": {}})
    assert fallback["open"] == "sheet" and fallback["harness"] == "opencode" and not fallback["options"]["model"]
    saved = {"triage": {"harness": "opencode", "model": "flash", "mode": "build", "folder": "/p"}}
    available = {"opencode": {"options": [{"name": "model", "choices": _choices("flash")}]}, **{"claude": HARNESSES["claude"]}}
    selected = _action(settings=saved, harnesses=available)
    assert selected["open"] == "launch" and selected["harness"] == "opencode" and selected["options"]["mode"] == "build"
    assert _action(settings={"triage": {"folder": ""}})["open"] == "sheet" == _action(settings={})["open"]

    stopped, idle, other = _chat("a", "stopped", 1.0), _chat("b", "working", 2.0), _chat("c", "idle", 3.0, blueprint=None)
    helper, of_a_repo = _chat("d", "idle", 4.0, helper={"lead": "b"}), _chat("e", "idle", 5.0, blueprint={"source": "repo", "bridge_tools": ["triage"]})
    assert _action(stopped, other, idle, helper, of_a_repo) == {"open": "chat", "session": "b"}
    assert _action(stopped, idle, other, settings={}) == {"open": "chat", "session": "b"}
    assert _action(idle, _chat("f", "stopped", 9.0)) == launch == _action(idle, _chat("f", "failed", 9.0))  # the newest one counts

    assert _action(agents=[BUILT_IN, OWN])["agent"] == "library:triage"
    mine = {**OWN, "id": "library:my-triage", "name": "my-triage", "overrides_builtin": False}
    assert _action(agents=[mine, BUILT_IN])["agent"] == "library:my-triage" and _action(agents=[mine, OWN])["agent"] == "library:triage"
    assert _action(agents=[{**BUILT_IN, "id": "repo:triage", "source": "repo"}]) is None
    assert _action(agents=[{**OWN, "id": "library:helmsman", "bridge_tools": []}, BUILT_IN])["agent"] == "builtin:triage"

    # A mode that was chosen for the triage counts, then the one that the operator's own version names.
    chosen = {"triage": {**SAVED["triage"], "mode": "acceptEdits"}}
    modes = [_action(agents=[a], settings=s)["options"]["mode"] for a, s in (({**OWN, "mode": "default"}, SAVED), ({**OWN, "read_only": True}, SAVED), (OWN, SAVED), ({**OWN, "mode": "default"}, chosen))]
    assert modes == ["default", "plan", "auto", "acceptEdits"]

    gone = _action(settings={"triage": {**SAVED["triage"], "model": "opus-4"}})
    assert gone["open"] == "sheet" and (gone["folder"], gone["options"]) == ("/p/fleet", {"model": "opus-4", "effort": "high", "mode": "auto"})  # the sheet shows what there is instead


def test_the_button_and_its_menu() -> None:
    code = """
    m.store.harnesses = given.harnesses;
    m.store.panes = [{ session: "x" }];
    const did = [];
    const actions = {
      openSessionInFocusedPane: (s) => did.push(["open", s]),
      openBlueprintLaunch: (agent, context) => { did.push(["sheet", agent.id, context.folder, context.options]); context.onLaunched({ harness: "claude", folder: "/p/new", options: { model: "sonnet", effort: "low", mode: "plan" } }); },
      launchBlueprint: async (params, place) => did.push(["launch", params, place]),
      saveSettings: async (patch) => did.push(["save", patch]),
    };
    const button = m.initTriageButton(actions);
    button.update();
    const hiddenFirst = button.el.hidden;  // no agent is loaded yet
    Object.assign(m.store, { blueprints: given.agents, settings: {} });
    button.update();
    const labels = () => button.el.querySelectorAll("button").filter((b) => !b.hidden && !b.parentNode.hidden).map((b) => b.textContent);
    const first = labels();
    await click(button.el, "Triage");
    m.store.settings = given.settings;
    await click(button.el, "Triage");
    m.store.sessions.set("t", given.chat);
    await click(button.el, "Triage");
    await click(button.el, "▾");
    const open = labels();
    await click(button.el, "New triage chat");
    const closed = labels();
    await click(button.el, "▾");
    await click(button.el, "Folder, harness, model and effort…");
    return { hiddenFirst, shown: !button.el.hidden, first, open, closed, did };
    """
    said = _run(code, harnesses=HARNESSES, agents=[BUILT_IN], settings=SAVED, chat=_chat("t", "idle", 1.0))
    assert (said["hiddenFirst"], said["shown"], said["first"], said["closed"]) == (True, True, ["Triage", "▾"], ["Triage", "▾"])
    assert said["open"] == ["Triage", "▾", "New triage chat", "Folder, harness, model and effort…"]
    kept = ["save", {"triage": {"harness": "claude", "folder": "/p/new", "model": "sonnet", "effort": "low", "mode": "plan"}}]
    launch = ["launch", {"blueprint_id": "builtin:triage", "folder": "/p/fleet", "harness": "claude", "options": {"model": "opus", "effort": "high", "mode": "auto"}, "auto_send": True}, {"placement": "split"}]
    assert said["did"] == [
        ["sheet", "builtin:triage", "", {"model": "", "effort": "", "mode": "auto"}], kept, launch, ["open", "t"], launch,
        ["sheet", "builtin:triage", "/p/fleet", {"model": "opus", "effort": "high", "mode": "auto"}], kept,
    ]  # fmt: skip


# ---- the Backlog in the order of the last triage ----


def _item(title: str, put: dict[str, Any] | None = None, **other: Any) -> dict[str, Any]:
    at = None if put is None else {"list": "next", "order": 1, "words": "", "at": 1.0, "changed": False, **put}
    return {"id": title, "title": title, "kind": "task", "status": "backlog", "folder": "/p/demoapp", "folder_key": "/p/demoapp", "position": 1, "created_at": 5.0, "triage": at, **other}


def _backlog(code: str, **given: Any) -> Any:
    return _run(f'const b = await import("{(JS / "backlog.js").as_uri()}");' + code, **given)


def test_the_tasks_in_order() -> None:
    def _order(*items: dict[str, Any]) -> Any:
        return _backlog("return b.inOrder(given.items).map((s) => [s.key, s.label, s.items.map((i) => i.title)]);", items=items)

    items = [
        _item("C", {"order": 3}, position=1), _item("A", {"order": 1}, position=3, status="in_progress"), _item("B", {"order": 2}, position=2),
        _item("Later", {"list": "later"}), _item("Which?", {"list": "needs_you", "words": "Which printer?"}), _item("Wait", {"list": "waiting", "words": "198"}),
        _item("Old", created_at=1.0), _item("New", created_at=9.0), _item("Of a source", created_at=99.0, outside={"made": 4.0}),
        _item("Done", {"order": 0}, status="done"), _item("Put away", status="archived"), _item("Ideas", kind="brain_dump"), _item("Remember", kind="note"),
    ]  # fmt: skip
    assert _order(*items) == [
        ["next", "Do next", ["A", "B", "C"]],
        ["waiting", "Waiting", ["Wait"]],
        ["needs_you", "Needs you", ["Which?"]],
        ["later", "Later", ["Later"]],
        ["new", "Not looked at yet", ["New", "Of a source", "Old"]],
    ]
    assert _order(_item("A", {})) == [["next", "Do next", ["A"]], ["new", "Not looked at yet", []]]
    assert _order() == [["new", "Not looked at yet", []]]


def test_what_a_row_says_in_this_order() -> None:
    def _says(item: dict[str, Any]) -> Any:
        return _backlog("return b.putDown(given.item);", item=item)

    assert _says(_item("A", {"list": "waiting", "words": "198, same files", "changed": True})) == {"folder": "demoapp", "words": "198, same files", "changed": True}
    assert _says(_item("A", folder=None, folder_key="")) == {"folder": "General", "words": "", "changed": False}
    there = {"section": {"kind": "elsewhere", "name": "sample-repo"}}
    assert _says(_item("A", {}, folder=None, folder_key="", outside=there)) == {"folder": "sample-repo (not on this computer)", "words": "", "changed": False}
    assert _says(_item("A", folder=None, folder_key="", outside={"section": {"kind": "sort", "name": ""}}))["folder"] == "To sort"


def test_the_button_at_a_task() -> None:
    offers = [
        {**OFFER, "state": _state("open")},
        {**OFFER, "offer": "b", "tasks": [{"item_id": "i3", "key": "210", "title": "x"}], "effort": None, "state": _state("started", session_id="s2")},
        {**OFFER, "offer": "c", "tasks": [{"item_id": "i4", "key": "211", "title": "x"}], "folder": None, "state": _state("open")},
        {**OFFER, "offer": "d", "tasks": [{"item_id": "i5", "key": "212", "title": "x"}], "effort": None, "state": _state("open")},
    ]
    code = """
    const at = m.offersAt(given.offers);
    const seen = ["i1", "i2", "i3", "i4", "i5"].map((i) => { const b = m.offerButton(at.get(i), ctx); return b && [b.textContent, b.title]; });
    await m.offerButton(at.get("i1"), ctx).click();
    return { seen, calls };
    """
    said = _run(code, offers=offers)
    launch = ["▶ Opus 5.6, high", "Launch what the triage offers: Two causes in one place."]
    assert said["seen"] == [launch, launch, None, None, ["▶ Opus 5.6", launch[1]]]  # one that has started shows its chat, as every task does
    [[kind, about]] = said["calls"]
    assert kind == "sheet" and about["offer"]["offer"] == "3f2a91c0" and about["sourceSessionId"] == "triage"


def test_the_next_offer_for_a_task() -> None:
    """The first chat was launched, the task is still open, and the triage offers another prompt for it. The newest comes first in the list."""
    task = [{"item_id": "i1", "key": "198", "title": "x"}]
    offers = [{**OFFER, "offer": "new", "tasks": task, "state": _state("open")}, {**OFFER, "offer": "old", "tasks": task, "state": _state("started", session_id="s2")}]
    assert _run("return given.offers.map((o) => o.map((x) => x.offer)).map((_, n) => m.offersAt(given.offers[n]).get('i1')?.offer ?? null);", offers=[offers, offers[::-1], offers[1:]]) == ["new", "new", None]


def test_where_an_offered_chat_opens() -> None:
    """In a pane that is empty, if there is one, as the button "Triage" does it."""
    code = """
    const launch = async (panes) => { m.store.panes = panes.map((session) => ({ session })); calls.length = 0; await m.offerButton(given.offer, ctx).click(); const { placement, targetPaneIndex } = calls[0][1]; return [placement, targetPaneIndex ?? null]; };
    return [await launch(["a", null]), await launch(["a"]), await launch(["a", "b", "c", "d"])];
    """
    assert _run(code, offer={**OFFER, "state": _state("open")}) == [["current", 1], ["split", None], ["current", None]]


def test_what_has_become_of_its_tasks() -> None:
    def _since(*items: dict[str, Any]) -> list[str]:
        return _run("return m.sinceOffered(given.offer, given.items);", offer=OFFER, items=items)

    one, two = {"id": "i1", "title": "Speed up the export", "status": "backlog"}, {"id": "i2", "title": "Export forgets the last page", "status": "backlog"}
    assert _since(one, two) == []
    assert _since({**one, "status": "done"}, {**two, "outside": {"stage": "Doing"}}) == ["198 is closed by now.", "209 is in the column “Doing”. A chat may be at work on it."]
    assert _since(two) == ["198 is closed by now."]  # it is not in the Backlog any more
