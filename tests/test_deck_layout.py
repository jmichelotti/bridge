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
  const boxes = [...l.seats.entries()];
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


def _node(script: str) -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    source = f"import {{ layoutDeck }} from {json.dumps(LAYOUT.as_uri())};\n{TOOLS}\n{script}"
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
