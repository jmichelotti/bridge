"""Where everybody sits on the deck (ON-039): bridge/gui/js/decklayout.js, run in Node."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

LAYOUT = Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js" / "decklayout.js"

TOOLS = """
const same = (got, want, what) => { if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`); };
const ok = (yes, what) => { if (!yes) throw new Error(what); };
const chat = (id, folder, more = {}) => ({ id, kind: "chat", folder, state: "working", of: null, fresh: false, ...more });
const kid = (id, folder, of, kind = "helper") => ({ id, kind, folder, state: "working", of, fresh: false });
const folders = (...names) => names.map((n) => ({ key: n, name: n }));
/** Nobody is lost, nobody sits on somebody else, and everything is inside the picture. */
function check(agents, l, w, h, what) {
  const seated = [...l.seats.keys()], everyone = agents.filter((a) => a.kind !== "subagent").map((a) => a.id);
  same([...seated, ...l.strip].sort(), everyone.sort(), `${what}: everybody once`);
  const boxes = [...l.seats.entries()].map(([id, s]) => [id, { ...s, x: s.plate?.x ?? s.x }]); // on a look the plate has a place of its own
  for (const [id, s] of boxes) {
    ok(s.x - s.w / 2 >= -0.5 && s.x + s.w / 2 <= w + 0.5 && s.top >= 0 && s.bottom <= h + 0.5, `${what}: ${id} is outside: ${JSON.stringify(s)}`);
    for (const [other, o] of boxes) {
      if (other <= id) continue;
      const apart = s.x + s.w / 2 <= o.x - o.w / 2 + 0.5 || o.x + o.w / 2 <= s.x - s.w / 2 + 0.5 || s.bottom <= o.top + 0.5 || o.bottom <= s.top + 0.5;
      ok(apart, `${what}: ${id} and ${other} overlap: ${JSON.stringify(s)} ${JSON.stringify(o)}`);
    }
  }
  for (const p of l.pits) ok(p.x >= 0 && p.x + p.w <= w + 0.5 && p.y >= 0 && p.y + p.h <= h + 0.5, `${what}: an area is outside: ${JSON.stringify(p)}`);
}
"""


def _look() -> dict:
    """The mockups' look, as bridge/looks.py hands it to the page."""
    look = json.loads((LAYOUT.parents[3] / "mockups" / "2026-12-23-deck" / "look" / "look.json").read_text(encoding="utf-8"))
    return look | {"figures_from": "above"}


def _node(script: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    source = f"import {{ layoutDeck, layoutLook }} from {json.dumps(LAYOUT.as_uri())};\nconst LOOK = {json.dumps(_look())};\n{TOOLS}\n{script}"
    proc = subprocess.run([node, "--input-type=module", "-e", source], capture_output=True, text=True, encoding="utf-8", timeout=20)
    assert proc.returncode == 0, proc.stderr[-1500:]


def test_the_example_of_the_design():
    _node("""
const agents = [chat("c1", "harbor"), kid("r1", "harbor", "c1", "reviewer"), chat("c2", "harbor"), chat("c3", "film-lab"), kid("h1", "film-lab", "c3"), chat("c4", "tile-app"),
  { id: "t1", kind: "subagent", folder: "harbor", state: "working", of: "c2" }, { id: "t2", kind: "subagent", folder: "harbor", state: "working", of: "c2" }];
const l = layoutDeck({ agents, folders: folders("harbor", "film-lab", "tile-app"), width: 1050, height: 760 });
check(agents, l, 1050, 760, "example");
same(l.strip, [], "strip"); same(l.compact, false, "compact"); same(l.subagents.get("c2"), 2, "subagents");
same(l.pits.filter((p) => p.name).map((p) => [p.name, p.side]), [["harbor", 0], ["film-lab", 1], ["tile-app", 1]], "sides");
const [c1, r1, c2] = ["c1", "r1", "c2"].map((id) => l.seats.get(id));
ok(Math.abs(c1.y - r1.y) < 1 && c1.x > r1.x && c2.y > c1.y, "the lead sits nearest the walkway, its reviewer beside it, the next chat below");
const [c3, h1] = ["c3", "h1"].map((id) => l.seats.get(id));
ok(c3.x < h1.x, "on the other side the walkway is on the left");
same(l.tables.map((t) => [t.id, t.lead]), [["r1", "c1"]], "tables"); ok(l.tables[0].x > r1.x && l.tables[0].x < c1.x, "the table stands between the two");
ok(l.you.x === l.mid && l.k >= 0.85, "you, and a scale that can be read");
""")


@pytest.mark.parametrize("size", [(1050, 760), (1600, 1000), (820, 600), (560, 420), (340, 300)])
def test_any_crowd_in_any_window(size):
    width, height = size
    _node(f"""
const w = {width}, h = {height};
let seed = 11; const rnd = (n) => (seed = (seed * 16807) % 2147483647) % n;
for (let round = 0; round < 60; round++) {{
  const names = Array.from({{ length: 1 + rnd(11) }}, (_, i) => `f${{i}}`), agents = [];
  names.forEach((f, i) => {{
    for (let c = 0; c <= rnd(4); c++) {{
      const id = `c${{i}}-${{c}}`; agents.push(chat(id, f, {{ state: ["working", "done", "needs_you", "new"][rnd(4)] }}));
      for (let k = 0; k < rnd(5); k++) agents.push(kid(`h${{i}}-${{c}}-${{k}}`, f, id, ["helper", "reviewer", "subagent"][rnd(3)]));
    }}
  }});
  const l = layoutDeck({{ agents, folders: folders(...names), width: w, height: h }});
  check(agents, l, w, h, `round ${{round}}, ${{names.length}} folders, ${{agents.length}} agents`);
  for (const id of l.strip) ok(true, id);
  const quiet = (a) => a.state === "done" || a.state === "new";
  const waiting = agents.filter((a) => a.state === "needs_you" && l.strip.includes(a.id)), seatedQuiet = agents.filter((a) => a.kind === "chat" && quiet(a) && l.seats.has(a.id));
  if (waiting.length && w >= 820) ok(l.seats.size === 0 || seatedQuiet.length === 0 || agents.filter((a) => a.state === "needs_you" && l.seats.has(a.id)).length > 0, "somebody who needs you gets a seat before the quiet ones");
}}
""")


def test_one_chat_nobody_and_nine_folders():
    _node("""
const one = [chat("c", "only")];
let l = layoutDeck({ agents: one, folders: folders("only"), width: 1050, height: 760 });
check(one, l, 1050, 760, "one"); same(l.pits.filter((p) => p.name).length, 1, "one lit area"); ok(l.pits.some((p) => !p.name), "the others are dark");
ok(l.pits.find((p) => p.name).h < 420, "one chat does not get half the ship");
l = layoutDeck({ agents: [], folders: [], width: 1050, height: 760 });
same([l.seats.size, l.strip.length, l.pits.filter((p) => p.name).length], [0, 0, 0], "nobody");
const many = []; const names = Array.from({ length: 9 }, (_, i) => `f${i}`);
names.forEach((f, i) => { many.push(chat(`c${i}`, f)); if (i % 2) many.push(kid(`h${i}`, f, `c${i}`)); if (i < 7) many.push(chat(`d${i}`, f)); });
l = layoutDeck({ agents: many, folders: folders(...names), width: 1050, height: 760 });
check(many, l, 1050, 760, "nine folders"); same(l.compact, true, "compact"); same(many.length, 20, "twenty agents"); ok(l.seats.size >= 10, `most have a seat: ${l.seats.size}`);
""")


def test_a_helper_whose_lead_is_elsewhere_or_gone():
    _node("""
const agents = [chat("c", "one"), kid("h", "two", "c"), kid("g", "one", "nobody")];
const l = layoutDeck({ agents, folders: folders("one", "two"), width: 1050, height: 760 });
check(agents, l, 1050, 760, "elsewhere");
same([l.seats.get("h").lead, l.seats.get("g").lead, l.seats.get("c").lead], [null, null, null], "no light channel to a seat that is not beside it");
""")


# ---- a look of one's own: its places are fixed ----


def test_a_look_seats_the_example_of_the_design():
    _node("""
const agents = [chat("c1", "harbor"), kid("r1", "harbor", "c1", "reviewer"), chat("c2", "harbor"), chat("c3", "film-lab"), kid("h1", "film-lab", "c3"), chat("c4", "tile-app"),
  { id: "t1", kind: "subagent", folder: "harbor", state: "working", of: "c2" }];
const l = layoutLook(LOOK, { agents, folders: folders("harbor", "film-lab", "tile-app"), width: 1050, height: 760 });
check(agents, l, 1050, 760, "look");
same(l.strip, [], "strip"); same(l.subagents.get("c2"), 1, "subagents");
const on = (p) => [l.look.x + p[0] * l.look.k, l.look.y + p[1] * l.look.k].map((v) => Math.round(v * 10) / 10);
const at = (id) => [l.seats.get(id).x, l.seats.get(id).y].map((v) => Math.round(v * 10) / 10);
same([at("c1"), at("r1")], LOOK.table.seats.map((s) => on(s.at)), "the round table is the look's own");
same(l.tables.map((t) => [t.id, t.lead, Math.round(t.x), Math.round(t.y)]), [["r1", "c1", ...on(LOOK.table.at).map(Math.round)]], "tables");
const places = LOOK.areas.flatMap((a) => a.seats.map((s) => String(on(s.at))));
for (const id of ["c2", "c3", "h1", "c4"]) ok(places.includes(String(at(id))), `${id} sits on one of the look's places`);
ok(l.seats.get("c3").pit === l.seats.get("h1").pit && l.seats.get("h1").lead === "c3", "a helper sits in its chat's area");
same(l.pits.map((p) => [p.name, p.count]).sort(), [["film-lab", 2], ["harbor", 1], ["harbor", 2], ["tile-app", 1]], "every area says whose it is");
same([l.you.x, l.you.y].map(Math.round), on(LOOK.you.at).map(Math.round), "you");
ok(l.straight === true, "things are passed straight from one to the other");
""")


def test_a_folders_name_on_a_look_is_covered_by_nothing():
    """The plates are as large as their text, so at another size of the window they reach the names. The names give way."""
    _node("""
const agents = [chat("c1", "harbor"), kid("r1", "harbor", "c1", "reviewer"), chat("c2", "harbor", { state: "done", fresh: true }), chat("c3", "film-lab"), kid("h1", "film-lab", "c3"), chat("c4", "tile-app", { state: "needs_you" })];
for (const [w, h] of [[1050, 760], [778, 755], [720, 590], [1500, 1000], [900, 500], [2000, 900]]) {
  const l = layoutLook(LOOK, { agents, folders: folders("harbor", "film-lab", "tile-app"), width: w, height: h });
  check(agents, l, w, h, `${w}x${h}`);
  same(l.strip, [], `${w}x${h}: strip`);
  ok(l.look.k >= Math.min(Math.max(w / LOOK.size[0], h / LOOK.size[1]), w / 1362, h / 1175) - 0.001, `${w}x${h}: the ship is as large as its seats allow: ${l.look.k}`);
  const r = l.look.figure / 2, rects = [];
  for (const [id, s] of l.seats) rects.push([id, s.plate.x - s.w / 2, l.compact && id === "c4" ? s.bottom - l.tall : s.top, s.plate.x + s.w / 2, s.bottom], [`figure ${id}`, s.x - r, s.y - r, s.x + r, s.y + r]);
  for (const p of l.pits) {
    const [x0, y0, x1, y1] = [p.label.x, p.label.y - 9, p.label.x + Math.min(p.label.w, 7 * p.name.length + 76), p.label.y + 9];
    ok(x0 >= 0 && y0 >= 0 && x1 <= w && y1 <= h, `${w}x${h}: the name ${p.name} is outside`);
    for (const [id, s] of l.seats) ok(s.x - r * 1.08 >= 0 && s.x + r * 1.08 <= w && s.y - r * 1.08 >= 0 && s.y + r * 1.08 <= h, `${w}x${h}: the ring of ${id} is cut off`);
    for (const [id, a, b, c, d] of rects) ok(x1 <= a || c <= x0 || y1 <= b || d <= y0, `${w}x${h}: ${id} covers the name ${p.name}`);
    rects.push([`name ${p.name}`, x0, y0, x1, y1]);
  }
}
""")


@pytest.mark.parametrize("how", ["layoutDeck({", "layoutLook(LOOK, {"])
def test_whoever_needs_you_comes_first_in_the_strip(how):
    """It can be longer than the window is wide, and what is scrolled out of sight is not seen."""
    _node("""
const agents = [];
for (let f = 0; f < 9; f++) for (let n = 0; n < 6; n++) agents.push(chat(`f${f}n${n}`, `folder${f}`, { state: ["done", "working", "needs_you", "new", "failed", "waiting"][(f + n) % 6] }));
const l = HOW agents, folders: folders(...Array.from({ length: 9 }, (_, i) => `folder${i}`)), width: 1000, height: 700 });
check(agents, l, 1000, 700, "crowd");
const ranks = l.strip.map((id) => ({ needs_you: 0, failed: 0, working: 1, waiting: 1, done: 2, new: 2 })[agents.find((a) => a.id === id).state]);
ok(ranks.length > 10 && ranks.includes(0), `a long strip with somebody who needs you: ${ranks}`);
same(ranks, ranks.slice().sort(), "in the order of who needs you");
""".replace("HOW", how))


def test_a_look_never_loses_anybody():
    """More folders than areas, more agents than seats, and windows of every size: the strip takes the rest, and whoever needs you comes first."""
    _node("""
const crowd = [];
for (let f = 0; f < 9; f++) for (let n = 0; n < 1 + (f * 7) % 5; n++) crowd.push(n && n % 2 ? kid(`f${f}n${n}`, `folder${f}`, `f${f}n0`, n === 1 && f % 3 === 0 ? "reviewer" : "helper") : chat(`f${f}n${n}`, `folder${f}`, { state: "done" }));
crowd.find((a) => a.id === "f8n0").state = "needs_you";
const names = folders(...Array.from({ length: 9 }, (_, i) => `folder${i}`));
for (const [w, h] of [[1050, 760], [1500, 1000], [700, 500], [420, 640], [320, 240], [200, 160], [2400, 700]]) {
  const l = layoutLook(LOOK, { agents: crowd, folders: names, width: w, height: h });
  check(crowd, l, w, h, `${w}x${h}`);
  ok(l.seats.size === 0 || l.seats.has("f8n0"), `${w}x${h}: whoever needs you has a seat`);
  ok(w < 700 || l.seats.size >= 5, `${w}x${h}: the seats are used: ${l.seats.size}`);
  const inside = (x, y) => x >= 0 && x <= w && y >= 0 && y <= h;
  ok(inside(l.you.x, l.you.y), `${w}x${h}: you are in the picture`);
}
const none = layoutLook(LOOK, { agents: [], folders: names, width: 1050, height: 760 });
same([none.seats.size, none.strip, none.pits.length], [0, [], 0], "nobody there");
""")


def test_a_look_without_a_table_keeps_the_reviewer_beside_the_chat():
    _node("""
const agents = [chat("c1", "harbor"), kid("r1", "harbor", "c1", "reviewer"), chat("c9", "other")];
const l = layoutLook({ ...LOOK, table: null }, { agents, folders: folders("harbor", "other"), width: 1050, height: 760 });
check(agents, l, 1050, 760, "no table");
ok(l.seats.get("c1").pit === l.seats.get("r1").pit, "both in the folder's area");
const [a, b] = [l.seats.get("c1"), l.seats.get("r1")];
same(l.tables.map((t) => [t.id, t.lead, t.x, t.y]), [["r1", "c1", (a.x + b.x) / 2, (a.y + b.y) / 2]], "the round is shown between them");
const one = { ...LOOK, table: null, areas: [{ ...LOOK.areas[0], seats: LOOK.areas[0].seats.slice(0, 1) }] };
const few = layoutLook(one, { agents, folders: folders("harbor", "other"), width: 1050, height: 760 });
check(agents, few, 1050, 760, "one seat");
same([few.seats.size, few.strip.length, few.tables], [1, 2, []], "one seat, and no table with nobody at it");
""")


def test_a_look_gives_a_large_folder_the_area_it_fits_in():
    _node("""
const agents = [chat("a1", "a"), chat("b1", "b"), chat("b2", "b"), chat("b3", "b")];
const l = layoutLook(LOOK, { agents, folders: folders("a", "b"), width: 1500, height: 1000 });
check(agents, l, 1500, 1000, "sizes");
same(l.strip, [], "the folder with three gets the area with three seats");
""")
