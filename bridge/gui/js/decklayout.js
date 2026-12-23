// Where everybody sits on the deck (ON-039). Pure: no page and no clock, so that any drawing can use it.
//
// Two columns of sunken areas, one per folder, with the walkway between them. A chat sits nearest the walkway, its
// helpers and reviewers beside it. Whoever finds no place is in `strip`; nobody is dropped.

const FULL_FOLDERS = 6;
const FULL_SEATS = 12;
const HEAD = 32; // the folder's name on an area
const GAP = 14;
const ART = 74; // height of a station, and of what is above it, at scale 1
const ART_W = 84;
const PLATE = { full: 44, compact: 24 };
const SMALLEST = { full: 0.85, compact: 0.6 };
const LARGEST = 1.42;
const SLOT = 138; // the narrowest seat a plate can be read in
const TALLEST_ROW = 236;
const STRIP = 40;
const QUIET = new Set(["done", "new", "stopped"]);

/** Rows of seats: a chat with those that work for it, as many as fit side by side. */
function rowsOf(agents, perRow) {
  const here = new Map(agents.map((a) => [a.id, a]));
  const leads = agents.filter((a) => !a.of || !here.has(a.of) || here.get(a.of).of);
  const rows = [];
  for (const lead of leads) {
    const crew = agents.filter((a) => a.of === lead.id && !leads.includes(a));
    let row = [lead];
    rows.push(row);
    for (const a of crew) {
      if (row.length >= perRow) rows.push((row = []));
      row.push(a);
    }
  }
  return rows;
}

function weight(row) {
  if (row.some((a) => a.state === "needs_you" || a.state === "failed")) return 0;
  return row.every((a) => QUIET.has(a.state) && !a.fresh) ? 2 : 1;
}

export function layoutDeck({ agents, folders, width, height }) {
  const W = Math.max(200, width);
  const H = Math.max(160, height);
  const mid = W / 2;
  const walk = Math.max(56, Math.min(110, W * 0.082));
  const colW = Math.max(60, Math.min(470, (W - walk) / 2 - 18));
  const top = Math.max(64, Math.min(150, H * 0.165));
  const seated = agents.filter((a) => a.kind !== "subagent");
  const subagents = new Map();
  for (const a of agents) if (a.kind === "subagent" && a.of) subagents.set(a.of, (subagents.get(a.of) || 0) + 1);

  const perRow = Math.max(1, Math.min(3, Math.floor(colW / SLOT)));
  const groups = folders
    .map((f) => ({ ...f, agents: seated.filter((a) => a.folder === f.key) }))
    .filter((f) => f.agents.length > 0)
    .map((f) => ({ ...f, rows: rowsOf(f.agents, perRow) }));

  const crowded = groups.length > FULL_FOLDERS || seated.length > FULL_SEATS;
  const out = [];
  let plan = null;
  for (;;) {
    const bottom = H - 16 - (out.length > 0 ? STRIP : 0);
    plan = fit(groups, bottom - top, colW, crowded);
    if (plan) {
      plan.bottom = bottom;
      break;
    }
    // Take away one row and try again: the last of the quiet ones first, whoever needs you last.
    let worst = null;
    for (const g of groups) for (const row of g.rows) if (!worst || weight(row) >= weight(worst.row)) worst = { g, row };
    if (!worst) {
      plan = { sides: [[], []], k: SMALLEST.compact, rowH: 0, compact: true, bottom };
      break;
    }
    worst.g.rows.splice(worst.g.rows.lastIndexOf(worst.row), 1);
    out.push(...worst.row);
    if (worst.g.rows.length === 0) groups.splice(groups.indexOf(worst.g), 1);
  }

  const { sides, k, rowH, compact, bottom } = plan;
  const plate = compact ? PLATE.compact : PLATE.full;
  const pits = [];
  const seats = new Map();
  const tables = [];
  sides.forEach((list, side) => {
    const x = side ? mid + walk / 2 + 12 : mid - walk / 2 - 12 - colW;
    let y = top;
    for (const g of list) {
      const pit = { folder: g.key, name: g.name, count: g.agents.length, x, y, w: colW, h: HEAD + rowH * g.rows.length + 4, side };
      pits.push(pit);
      g.rows.forEach((row, r) => {
        const slot = colW / row.length;
        const rowTop = y + HEAD + rowH * r;
        const cy = rowTop + (rowH - ART * k - plate) / 2 + (ART - 8) * k;
        row.forEach((a, n) => {
          const cx = side ? x + slot * (n + 0.5) : x + colW - slot * (n + 0.5);
          const lead = n > 0 && a.of === row[0].id ? row[0].id : null;
          seats.set(a.id, { x: cx, y: cy, w: slot - 8, top: cy - (ART - 8) * k, bottom: cy + 8 * k + plate, pit, side, lead });
          if (lead && a.kind === "reviewer") tables.push({ id: a.id, lead, x: (cx + seats.get(lead).x) / 2, y: cy });
        });
      });
      y += pit.h + GAP;
    }
    if (bottom - y > 70) pits.push({ folder: null, name: "", count: 0, x, y, w: colW, h: bottom - y, side }); // unused
  });
  return { width: W, height: H, mid, walk, top, bottom, k, compact, plate, pits, seats, tables, subagents, strip: out.map((a) => a.id), you: { x: mid, y: top + (bottom - top) * 0.62 } };
}

/** The largest scale at which all rows fit, or null. Folders go to the side with less on it, the left one first. */
function fit(groups, height, colW, crowded) {
  const sides = [[], []];
  const size = (list) => list.reduce((n, g) => n + g.rows.length, 0);
  for (const g of groups) sides[size(sides[0]) <= size(sides[1]) ? 0 : 1].push(g);
  const widest = Math.max(1, ...groups.flatMap((g) => g.rows.map((r) => r.length)));
  const room = Math.min(
    ...sides.map((list) => (list.length === 0 ? Infinity : (height - list.length * (HEAD + 4) - (list.length - 1) * GAP) / size(list)))
  );
  for (const compact of crowded ? [true] : [false, true]) {
    const mode = compact ? "compact" : "full";
    const rowH = Math.min(TALLEST_ROW, room);
    const k = Math.min(LARGEST, (rowH - PLATE[mode] - 8) / ART, (colW / widest - 6) / ART_W);
    if (k >= SMALLEST[mode] || groups.length === 0) return { sides, k: Math.max(k, SMALLEST[mode]), rowH, compact };
  }
  return null;
}
