// Where everybody sits on the deck (ON-039). Pure: no page and no clock, so that any drawing can use it.
//
// Two columns of sunken areas, one per folder, with the walkway between them. A chat sits nearest the walkway, its
// helpers and reviewers beside it. On a look of one's own (docs/looks.md) the places are the look's. Whoever finds no
// place is in `strip`; nobody is dropped.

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
const PLATE_W = { narrowest: 84, widest: 236, you: 110, edge: 62 }; // on a look's picture; the last keeps them off its sides
const QUIET = new Set(["done", "new", "stopped"]);

/** 0 for whoever needs you, 2 for whoever is quiet: they give up their places first. */
const urgency = (a) => (a.state === "needs_you" || a.state === "failed" ? 0 : QUIET.has(a.state) && !a.fresh ? 2 : 1);
const mostUrgent = (list) => Math.min(...list.map(urgency));
const byUrgency = (list) => list.slice().sort((a, b) => urgency(a) - urgency(b)); // the strip can be longer than the window is wide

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

/** Chat -> how many subagents work for it. */
function countSubagents(agents) {
  const count = new Map();
  for (const a of agents) if (a.kind === "subagent" && a.of) count.set(a.of, (count.get(a.of) || 0) + 1);
  return count;
}

export function layoutDeck({ agents, folders, width, height }) {
  const W = Math.max(200, width);
  const H = Math.max(160, height);
  const mid = W / 2;
  const walk = Math.max(56, Math.min(110, W * 0.082));
  const colW = Math.max(60, Math.min(470, (W - walk) / 2 - 18));
  const top = Math.max(64, Math.min(150, H * 0.165));
  const seated = agents.filter((a) => a.kind !== "subagent");
  const subagents = countSubagents(agents);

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
    for (const g of groups) for (const row of g.rows) if (!worst || mostUrgent(row) >= mostUrgent(worst.row)) worst = { g, row };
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
  return { width: W, height: H, mid, walk, top, bottom, k, compact, plate, pits, seats, tables, subagents, strip: byUrgency(out).map((a) => a.id), you: { x: mid, y: top + (bottom - top) * 0.62 } };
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

/** Places on the picture of a look, a cleaned description from bridge/looks.py. They are fixed, so there may be too few. */
export function layoutLook(look, { agents, folders, width, height }) {
  const W = Math.max(200, width);
  const H = Math.max(160, height);
  const seated = agents.filter((a) => a.kind !== "subagent");
  const all = { look, folders, seated, crowded: seated.length > FULL_SEATS, W };
  let plan = seatOnLook(all, H);
  if (plan.strip.length > 0) plan = seatOnLook(all, H - STRIP);
  return { width: W, height: H, straight: true, subagents: countSubagents(agents), ...plan };
}

function seatOnLook({ look, folders, seated, crowded, W }, bottom) {
  // As large as it can be with every place on the screen. The picture's edges may be cut off.
  const [w, h] = look.size;
  const s = look.crew_size;
  const spots = [look.you, ...(look.table?.seats || []), ...look.areas.flatMap((a) => a.seats)];
  const span = (n) => {
    const at = spots.flatMap((p) => [p.at[n] - s * 0.55, p.at[n] + s * 0.55, p.plate[n] - s * 0.4, p.plate[n] + s * 0.4]); // a little more than the figures, for their rings
    return [Math.min(...at), Math.max(...at)];
  };
  const [[x0, x1], [y0, y1]] = [span(0), span(1)];
  const k = Math.min(Math.max(W / w, bottom / h), W / (x1 - x0), bottom / (y1 - y0));
  const shift = (room, full, from, to) => Math.max(-from * k, Math.min(room - to * k, (room - full * k) / 2));
  const [ox, oy] = [shift(W, w, x0, x1), shift(bottom, h, y0, y1)];
  const on = (p) => ({ x: ox + p[0] * k, y: oy + p[1] * k });
  const r = (s * k) / 2;
  const pitOf = (name, folder, count, x, y, right, low) => {
    const [left, top] = [Math.max(1, x), Math.max(1, y)];
    return { folder, name, count, x: left, y: top, w: Math.max(1, Math.min(W - 1, right) - left), h: Math.max(1, Math.min(bottom - 1, low) - top), side: 0 };
  };

  // A round table sits at the look's own, the first one there is. The others take the areas, a folder each: whoever
  // needs you first, and each folder the smallest area it fits in.
  const reviewer = look.table ? seated.find((a) => a.kind === "reviewer" && seated.some((b) => b.id === a.of)) : null;
  const pair = reviewer ? [seated.find((a) => a.id === reviewer.of), reviewer] : [];
  const pits = [];
  const wanted = [];
  if (reviewer) {
    const [a, b, t] = [...look.table.seats.map((p) => on(p.at)), on(look.table.at)];
    const [xs, ys] = [[a.x, b.x, t.x], [a.y, b.y, t.y]];
    const name = folders.find((f) => f.key === pair[0].folder)?.name || "";
    const pit = pitOf(name, pair[0].folder, 2, Math.min(...xs) - r, Math.min(...ys) - r, Math.max(...xs) + r, Math.max(...ys) + r);
    pit.label = { x: t.x - 60, y: pit.y - 14 };
    pits.push(pit);
    pair.forEach((agent, n) => wanted.push({ agent, place: look.table.seats[n], pit }));
  }
  const free = look.areas.filter((a) => a.seats.length > 0);
  const groups = folders.map((f) => ({ ...f, agents: seated.filter((a) => a.folder === f.key && !pair.includes(a)) })).filter((g) => g.agents.length > 0);
  const chosen = groups.slice().sort((a, b) => mostUrgent(a.agents) - mostUrgent(b.agents)).slice(0, free.length);
  for (const g of groups.filter((one) => chosen.includes(one))) {
    const enough = free.filter((a) => a.seats.length >= g.agents.length);
    const size = enough.length > 0 ? Math.min(...enough.map((a) => a.seats.length)) : Math.max(...free.map((a) => a.seats.length));
    const [area] = free.splice(free.findIndex((a) => a.seats.length === size), 1);
    const [from, to] = [on(area.box), on(area.box.slice(2))];
    const pit = pitOf(g.name, g.key, g.agents.length, from.x, from.y, to.x, to.y);
    pit.label = on(area.name);
    pits.push(pit);
    const inOrder = rowsOf(g.agents, Infinity).flat();
    const first = byUrgency(inOrder).slice(0, area.seats.length);
    inOrder.filter((a) => first.includes(a)).forEach((agent, n) => wanted.push({ agent, place: area.seats[n], pit }));
  }

  // Plates are as large as text has to be, so in a small window not every place can have one.
  const tight = wanted.some(({ place }) => Math.abs(place.plate[1] - place.at[1]) * k < r + PLATE.full / 2 && Math.abs(place.plate[0] - place.at[0]) * k < r + PLATE_W.narrowest / 2);
  const compact = crowded || tight;
  const plate = compact ? PLATE.compact : PLATE.full;
  const you = { ...on(look.you.at), plate: on(look.you.plate), faces: look.you.faces };
  const taken = [];
  const beside = (a, b) => Math.abs(a.y - b.y) < plate + 4;
  const widthOf = (one, others) =>
    Math.min(
      PLATE_W.widest,
      2 * one.plate.x - 4,
      2 * (W - one.plate.x) - 4,
      beside(one.plate, you.plate) ? 2 * (Math.abs(one.plate.x - you.plate.x) - PLATE_W.you / 2 - 4) : Infinity,
      ...others.filter((o) => o !== one && beside(one.plate, o.plate)).map((o) => Math.abs(one.plate.x - o.plate.x) - 6)
    );
  for (const { agent, place, pit } of wanted.slice().sort((a, b) => urgency(a.agent) - urgency(b.agent))) {
    const at = on(place.plate);
    const edge = Math.min(PLATE_W.edge, W / 2);
    const mine = { x: Math.max(edge, Math.min(W - edge, at.x)), y: Math.max(plate / 2 + 1, Math.min(bottom - plate / 2 - 1, at.y)) };
    const seat = { agent, ...on(place.at), plate: mine, works: place.works, pit, side: 0 };
    if (widthOf(seat, taken) >= PLATE_W.narrowest) taken.push(seat);
  }
  for (const seat of taken) seat.w = widthOf(seat, taken);
  const seats = new Map();
  for (const { agent } of wanted) {
    const seat = taken.find((t) => t.agent === agent);
    if (!seat) continue;
    const lead = agent.of && taken.some((t) => t.agent.id === agent.of) ? agent.of : null;
    seats.set(agent.id, { x: seat.x, y: seat.y, w: seat.w, top: seat.plate.y - plate / 2, bottom: seat.plate.y + plate / 2, plate: seat.plate, works: seat.works, pit: seat.pit, side: 0, lead });
  }
  const tables = [];
  for (const a of seated) {
    const [mine, leads] = [seats.get(a.id), seats.get(a.of)];
    if (a.kind !== "reviewer" || !mine || !leads) continue;
    const at = a === reviewer ? on(look.table.at) : { x: (mine.x + leads.x) / 2, y: (mine.y + leads.y) / 2 };
    tables.push({ id: a.id, lead: a.of, ...at });
  }
  const used = pits.filter((p) => Array.from(seats.values()).some((s) => s.pit === p));
  nameTheAreas(used, taken, { r, plate, bottom, W, you });
  return {
    mid: you.x, walk: PLATE_W.you, top: 0, bottom, k: (2 * r) / ART, compact, plate, tall: PLATE.full, seats, tables, you, look: { x: ox, y: oy, k, figure: 2 * r },
    pits: used,
    strip: byUrgency(seated.filter((a) => !seats.has(a.id))).map((a) => a.id),
  };
}

/** Put each folder's name where the look wants it, or beside its area when a plate, a figure or another name is there. */
function nameTheAreas(pits, taken, { r, plate, bottom, W, you }) {
  const full = [
    [you.x - r, you.y - r, you.x + r, you.y + r],
    [you.plate.x - PLATE_W.you / 2, you.plate.y - 18, you.plate.x + PLATE_W.you / 2, you.plate.y + 18],
  ];
  for (const s of taken) {
    // The plate of whoever needs you always has both lines, and it grows upwards.
    const low = s.plate.y + plate / 2;
    full.push([s.x - r, s.y - r, s.x + r, s.y + r], [s.plate.x - s.w / 2, low - (s.agent.state === "needs_you" ? PLATE.full : plate), s.plate.x + s.w / 2, low]);
  }
  for (const p of pits) {
    const wide = Math.min(7 * p.name.length + 76, W - 8); // with the dark ground it stands on
    const [left, right, low] = [p.x + 6, p.x + p.w - wide - 6, p.y + p.h];
    const rows = [p.y - 12, low + 12, p.y + 12, low - 12, p.y - 34, low + 34];
    const tries = [[p.label.x, p.label.y], ...rows.flatMap((y) => [[left, y], [right, y], [(left + right) / 2, y]])];
    const rect = ([x, y]) => [x, y - 9, x + wide, y + 9];
    const inside = ([x, y]) => x >= 2 && x + wide <= W - 2 && y >= 11 && y <= bottom - 11;
    const free = (at) => full.every(([a, b, c, d]) => rect(at)[2] <= a || c <= rect(at)[0] || rect(at)[3] <= b || d <= rect(at)[1]);
    const [x, y] = tries.find((at) => inside(at) && free(at)) || [Math.max(2, Math.min(W - wide - 2, p.label.x)), Math.max(11, Math.min(bottom - 11, p.label.y))];
    p.label = { x, y, w: wide };
    full.push(rect([x, y]));
  }
}
