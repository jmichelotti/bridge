// The deck as a picture (ON-039): a starship's command deck seen from above, with a robot at a console for everybody who
// is at work. An original drawing, all of it made here. It shows only what the feed says, and says nothing of its own.
//
// Three canvases: what never moves is drawn once per layout, the crew at a calm rate, and what is on its way from one
// agent to another more often, alone in its layer. deck.js owns the clock. With a look of the operator's own (decklook.js)
// the ship and the figures are pictures, and the rest stays as it is.

import { createFigures } from "./decklook.js";

export const HARNESS_COLOR = { claude: "#e5905c", codex: "#7fd1ae", opencode: "#7da7ff", vibe: "#f08cb8", agy: "#c9d2df", you: "#ffb04d" };
export const STATE_COLOR = { working: "#8fd8ff", needs_you: "#ff8a1f", done: "#4ade80", waiting: "#b9c4ff", failed: "#ff7b72", stopped: "#7c8592", new: "#7c8592" };
export const PASSED = { handover: "Hand-over", report: "Report", task: "Task", result: "Result", turn: "Round-table turn", ask: "Needs you", answer: "Your answer" };
const OTHER = "#dde3ea";
const NEEDS = STATE_COLOR.needs_you;
const INK = "#0c1622";
const STEEL = "#2c3a49";
const IVORY = "#e6edf2";
const TAU = Math.PI * 2;
const LINES = Array.from({ length: 24 }, (_, i) => 5 + ((i * 37) % 13)); // the text on the screens

const colorOf = (agent) => HARNESS_COLOR[agent?.harness] || OTHER;
const rgba = (hex, a) => `rgba(${parseInt(hex.slice(1, 3), 16)},${parseInt(hex.slice(3, 5), 16)},${parseInt(hex.slice(5, 7), 16)},${a})`;
const ease = (p) => (p < 0.5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2);

function box(c, x, y, w, h, r) {
  c.beginPath();
  c.roundRect(x, y, w, h, r);
}

function oval(c, x, y, rx, ry, fill) {
  c.beginPath();
  c.ellipse(x, y, rx, ry, 0, 0, TAU);
  c.fillStyle = fill;
  c.fill();
}

/** The way between two places: straight inside an area or on a look's picture, otherwise over the walkway. */
export function wayBetween(layout, from, to) {
  const place = (id) => (id === "you" ? { x: layout.you.x, y: layout.you.y, pit: null } : layout.seats.get(id) || null);
  const a = place(from);
  const b = place(to);
  if (!a || !b) return null;
  if (layout.straight || (a.pit && a.pit === b.pit)) return [[a.x, a.y], [b.x, b.y]];
  const rim = (s) => (s.side ? s.pit.x - 6 : s.pit.x + s.pit.w + 6);
  const way = [[a.x, a.y]];
  if (a.pit) way.push([rim(a), a.y]);
  way.push([layout.mid, a.y], [layout.mid, b.y]);
  if (b.pit) way.push([rim(b), b.y]);
  way.push([b.x, b.y]);
  return way;
}

function along(points, p) {
  const parts = points.slice(1).map((b, i) => Math.hypot(b[0] - points[i][0], b[1] - points[i][1]));
  let d = p * parts.reduce((n, x) => n + x, 0);
  for (let i = 0; i < parts.length; i++) {
    if (d <= parts[i] || i === parts.length - 1) {
      const k = parts[i] ? Math.min(1, d / parts[i]) : 0;
      return [points[i][0] + (points[i + 1][0] - points[i][0]) * k, points[i][1] + (points[i + 1][1] - points[i][1]) * k];
    }
    d -= parts[i];
  }
  return points[0];
}

export function createScene(stage, look = null) {
  const still = document.createElement("canvas");
  const live = document.createElement("canvas");
  const air = document.createElement("canvas");
  for (const c of [still, live, air]) {
    c.className = "deck-canvas";
    c.setAttribute("aria-hidden", "true");
  }
  stage.prepend(still, live, air);
  let g = live.getContext("2d"); // what the functions below draw on
  const halos = new Map(); // soft lights and robots, drawn once per colour: far cheaper than shadows on every frame
  const sprites = new Map();
  const figures = look ? createFigures(look) : null;
  let L = null;
  let dpr = 1;
  let last = 0; // when the crew was drawn
  let step = null; // the seconds since then, null when nothing moves by itself
  let turning = false; // a figure of the look is on its way round

  function halo(color, x, y, r, alpha, squash = 1) {
    let c = halos.get(color);
    if (!c) {
      c = document.createElement("canvas");
      c.width = c.height = 96;
      const k = c.getContext("2d");
      const light = k.createRadialGradient(48, 48, 1, 48, 48, 48);
      light.addColorStop(0, color);
      light.addColorStop(1, rgba(color, 0));
      k.fillStyle = light;
      k.fillRect(0, 0, 96, 96);
      halos.set(color, c);
    }
    g.globalAlpha = alpha;
    g.drawImage(c, x - r, y - r * squash, r * 2, r * 2 * squash);
    g.globalAlpha = 1;
  }

  // ---- what never moves ----

  function drawShip() {
    const c = still.getContext("2d");
    const { width: W, height: H, mid, walk, top } = L;
    c.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (figures) {
      figures.ship(c, L);
      c.strokeStyle = "rgba(190,220,245,.5)";
      c.lineWidth = 1.8;
      for (const s of L.seats.values()) if (s.lead) line(c, L.seats.get(s.lead).x, L.seats.get(s.lead).y, s.x, s.y);
      return;
    }
    c.fillStyle = "#020305";
    c.fillRect(0, 0, W, H);
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    for (let i = 0; i < 260; i++) {
      c.fillStyle = `rgba(225,235,250,${0.15 + rnd() * 0.7})`;
      const r = rnd() * 1.1 + 0.2;
      c.fillRect(rnd() * W, rnd() * top * 1.8, r, r);
    }

    const edge = W * 0.012;
    const bow = Math.max(12, top * 0.27);
    const half = W * 0.24;
    const shoulder = top - 9;
    const hull = new Path2D();
    hull.moveTo(edge, H + 4);
    hull.lineTo(edge, shoulder);
    hull.lineTo(mid - half, bow);
    hull.lineTo(mid + half, bow);
    hull.lineTo(W - edge, shoulder);
    hull.lineTo(W - edge, H + 4);
    hull.closePath();
    const metal = c.createLinearGradient(0, bow, 0, H);
    metal.addColorStop(0, "#151a21");
    metal.addColorStop(0.35, "#0d1015");
    metal.addColorStop(1, "#090b0f");
    c.fillStyle = metal;
    c.fill(hull);
    c.save();
    c.clip(hull);
    c.strokeStyle = "rgba(214,220,230,.035)";
    c.lineWidth = 1;
    for (let y = H; y > bow; y -= 46) line(c, 0, y, W, y);
    for (let k = 1; k < 9; k++) for (const s of [-1, 1]) line(c, mid + s * k * 72, bow, mid + s * k * 118, H);
    c.restore();
    c.strokeStyle = "rgba(214,220,230,.34)";
    c.lineWidth = 1.5;
    c.stroke(hull);

    // The forward windows
    const glass = Math.max(10, Math.min(24, (top - bow) * 0.3));
    for (let k = -3; k <= 3; k++) {
      const w = (half * 2) / 7.6;
      const x = mid + k * w * 1.05;
      const y = bow + 8;
      const lean = k * 5;
      c.beginPath();
      c.moveTo(x - w / 2 + 3 - lean * 0.4, y);
      c.lineTo(x + w / 2 - 3 - lean * 0.4, y);
      c.lineTo(x + w / 2 - 6 + lean, y + glass);
      c.lineTo(x - w / 2 + 6 + lean, y + glass);
      c.closePath();
      const shine = c.createLinearGradient(0, y, 0, y + glass);
      shine.addColorStop(0, "rgba(140,190,235,.34)");
      shine.addColorStop(1, "rgba(90,130,180,.07)");
      c.fillStyle = shine;
      c.fill();
      c.strokeStyle = "rgba(190,215,240,.4)";
      c.lineWidth = 1;
      c.stroke();
    }

    // The walkway
    const from = bow + glass + 20;
    const floor = c.createLinearGradient(mid - walk / 2, 0, mid + walk / 2, 0);
    floor.addColorStop(0, "#12161c");
    floor.addColorStop(0.5, "#242a33");
    floor.addColorStop(1, "#12161c");
    c.fillStyle = floor;
    c.fillRect(mid - walk / 2, from, walk, H - from);
    c.strokeStyle = "rgba(0,0,0,.5)";
    for (let y = H; y > from; y -= 38) line(c, mid - walk / 2, y, mid + walk / 2, y);
    c.shadowColor = "#8fd0ff";
    c.shadowBlur = 9;
    c.strokeStyle = "rgba(160,215,255,.62)";
    c.lineWidth = 1.6;
    for (const s of [-1, 1]) line(c, mid + (s * walk) / 2, from, mid + (s * walk) / 2, H);
    c.shadowBlur = 0;

    // The sunken areas, one per folder. An unused one is dark.
    for (const p of L.pits) {
      const lit = p.folder !== null;
      box(c, p.x, p.y, p.w, p.h, 9);
      c.fillStyle = lit ? "#07090d" : "#06080b";
      c.fill();
      c.save();
      c.clip();
      c.strokeStyle = "rgba(214,220,230,.028)";
      c.lineWidth = 1;
      for (let x = p.x - p.h; x < p.x + p.w; x += 13) line(c, x, p.y + p.h, x + p.h, p.y);
      for (const [w, h] of [[p.w, 22], [16, p.h]]) {
        const depth = w === p.w ? c.createLinearGradient(0, p.y, 0, p.y + h) : c.createLinearGradient(p.x, 0, p.x + w, 0);
        depth.addColorStop(0, "rgba(0,0,0,.75)");
        depth.addColorStop(1, "rgba(0,0,0,0)");
        c.fillStyle = depth;
        c.fillRect(p.x, p.y, w, h);
      }
      c.restore();
      box(c, p.x, p.y, p.w, p.h, 9);
      c.strokeStyle = lit ? "rgba(214,220,230,.26)" : "rgba(214,220,230,.09)";
      c.lineWidth = 1.3;
      c.stroke();
    }

    // Light channels from a chat to those that work for it
    c.strokeStyle = "rgba(214,220,230,.18)";
    c.lineWidth = 1;
    for (const s of L.seats.values()) {
      if (!s.lead) continue;
      const lead = L.seats.get(s.lead);
      for (const o of [-7, 1]) line(c, lead.x, lead.y + o * L.k, s.x, s.y + o * L.k);
    }
  }

  function line(c, x0, y0, x1, y1) {
    c.beginPath();
    c.moveTo(x0, y0);
    c.lineTo(x1, y1);
    c.stroke();
  }

  // ---- the crew ----

  /** A robot without its arms, standing on (0, 0), about 58 high. */
  function body(color, face) {
    const key = `${color}${face}`;
    let o = sprites.get(key);
    if (o) return o;
    const scale = dpr * L.k;
    o = document.createElement("canvas");
    o.width = Math.ceil(64 * scale);
    o.height = Math.ceil(72 * scale);
    const c = o.getContext("2d");
    c.scale(scale, scale);
    c.translate(32, 66);
    for (const k of [-1, 1]) {
      box(c, k * 5.5 - 3.2, -10, 6.4, 10, 3);
      c.fillStyle = STEEL;
      c.fill();
      oval(c, k * 5.8, -0.6, 4.6, 2.4, INK);
    }
    const coat = c.createRadialGradient(-4, -25, 1, 0, -20, 15);
    coat.addColorStop(0, color);
    coat.addColorStop(1, rgba(color, 0.62));
    oval(c, 0, -20, 12.4, 12, "#0a0d12");
    oval(c, 0, -20, 12.4, 12, coat);
    if (!face) {
      box(c, -5, -25.5, 10, 9.5, 2);
      c.fillStyle = STEEL;
      c.fill();
      c.fillStyle = "#f4f8fb";
      c.fillRect(-2.8, -23, 5.6, 1.6);
      c.fillRect(-2.8, -19.8, 5.6, 1.6);
    }
    const shell = c.createRadialGradient(-5, -45, 2, 0, -39, 17);
    shell.addColorStop(0, "#ffffff");
    shell.addColorStop(0.55, "#d3dce4");
    shell.addColorStop(1, "#8795a5");
    oval(c, 0, -39, 14.2, 12.4, shell);
    if (face) {
      box(c, -10.4, -43.5, 20.8, 11.4, 5.7);
      c.fillStyle = INK;
      c.fill();
      for (const k of [-1, 1]) oval(c, k * 4.2, -37.8, 1.7, 2.8, "#d9f6ff");
    }
    c.strokeStyle = STEEL;
    c.lineWidth = 2.4;
    c.beginPath();
    c.arc(0, -38.6, 14.6, Math.PI * 1.02, Math.PI * 1.98);
    c.stroke();
    for (const k of [-1, 1]) {
      box(c, k * 14.6 - 2.6, -43, 5.2, 9.4, 2.4);
      c.fillStyle = STEEL;
      c.fill();
      box(c, k * 15.6 - 1.7, -41.4, 3.4, 6.2, 1.6);
      c.fillStyle = color;
      c.fill();
    }
    sprites.set(key, o);
    return o;
  }

  /** A curved console with two empty screens, for a station at (0, 0). */
  function console_(light) {
    const key = `console ${light}`;
    let o = sprites.get(key);
    if (o) return o;
    const scale = dpr * L.k;
    o = document.createElement("canvas");
    o.width = Math.ceil(104 * scale);
    o.height = Math.ceil(72 * scale);
    const c = o.getContext("2d");
    c.scale(scale, scale);
    c.translate(52, 62);
    for (const k of [-1, 1]) {
      c.save();
      c.transform(1, k * 0.2, 0, 1, k * 27, -38);
      box(c, -11.5, -12, 23, 20, 2);
      c.fillStyle = "#07111b";
      c.fill();
      c.strokeStyle = rgba(light, 0.55);
      c.lineWidth = 1;
      c.stroke();
      c.restore();
    }
    c.strokeStyle = "#1d2834";
    c.lineWidth = 13;
    c.beginPath();
    c.ellipse(0, -9, 39, 13, 0, Math.PI, TAU);
    c.stroke();
    c.strokeStyle = light;
    for (const [w, a] of [[5, 0.2], [1.6, 1]]) {
      c.globalAlpha = a;
      c.lineWidth = w;
      c.beginPath();
      c.ellipse(0, -15, 39, 13, 0, Math.PI, TAU);
      c.stroke();
    }
    sprites.set(key, o);
    return o;
  }

  /** The text on the two screens, twice as large as it is shown, and long enough to scroll through. */
  function text(light) {
    let o = halos.get(`text ${light}`);
    if (o) return o;
    o = document.createElement("canvas");
    o.width = 80;
    o.height = 184;
    const c = o.getContext("2d");
    c.fillStyle = rgba(light, 0.85);
    for (let i = 0; i < 31; i++) for (const side of [0, 1]) c.fillRect(side * 40 + 3, i * 6 + 1, LINES[(i + side * 5) % 24] * 2, 2.4);
    halos.set(`text ${light}`, o);
    return o;
  }

  function arm(color, x0, y0, x1, y1) {
    g.lineCap = "round";
    g.strokeStyle = IVORY;
    g.lineWidth = 4.4;
    line(g, x0, y0, x1, y1);
    oval(g, x0, y0, 3.6, 3.6, color);
    oval(g, x1, y1, 2.9, 2.9, STEEL);
  }

  /** `pose`: "type" and "sit" with the back to you, "face" and "ask" turned round. */
  function robot(color, pose, time, phase) {
    const face = pose === "face" || pose === "ask";
    oval(g, 0, 0, 17, 4.6, "rgba(0,0,0,.5)");
    if (pose === "sit") for (const k of [-1, 1]) arm(color, k * 11.5, -25, k * 15.5, -14.5);
    if (pose === "type") for (const k of [-1, 1]) arm(color, k * 11.5, -25, k * 17, -28 - 1.8 * Math.sin(time * 7 + phase + k));
    g.drawImage(body(color, face), -32, -66, 64, 72);
    if (pose === "face") for (const k of [-1, 1]) arm(color, k * 11.5, -25, k * 15.5, -14.5);
    if (pose === "ask") {
      arm(color, -11.5, -25, -15.5, -14.5);
      arm(color, 11.5, -25, 21 + 1.6 * Math.sin(time * 4), -43);
    }
  }

  const POSE = { working: "type", needs_you: "ask", done: "face", failed: "face" };

  function station(agent, seat, time) {
    const light = STATE_COLOR[agent.state] || STATE_COLOR.new;
    const busy = agent.state === "working";
    // A chat you have seen the end of, or that has not begun, is there, but does not call for you.
    const dim = (agent.state === "done" && !agent.fresh) || agent.state === "stopped" || agent.state === "new" ? 0.45 : 1;
    g.save();
    g.translate(seat.x, seat.y);
    g.scale(L.k, L.k);
    if (figures) {
      figure(agent.id, agent, seat, dim);
      const helpers = L.subagents.get(agent.id) || 0;
      if (helpers > 0) instrument(helpers, colorOf(agent), time, 31, -31);
      g.restore();
      return;
    }
    halo(busy ? "#4aa8dc" : light, 0, -2, 62, (busy ? 0.3 : 0.42) * dim, 0.42);
    g.globalAlpha = dim;
    g.drawImage(console_(light), -52, -62, 104, 72);
    const strip = text(light);
    const shift = busy ? (time * 6 + seat.x) % 72 : 0;
    for (const k of [-1, 1]) {
      g.save();
      g.transform(1, k * 0.2, 0, 1, k * 27, -38);
      g.drawImage(strip, k > 0 ? 40 : 0, shift * 2, 40, 38, -10, -11.5, 20, 19); // a window onto the text that scrolls by
      g.restore();
    }
    g.globalAlpha = 1;
    robot(colorOf(agent), POSE[agent.state] || "sit", time, seat.x);
    const crew = L.subagents.get(agent.id) || 0;
    if (crew > 0) instrument(crew, colorOf(agent), time, 43, -52);
    g.restore();
  }

  /** A figure of the look around (0, 0), 74 wide, in its harness's ring and its state's light. Without a picture it is a robot. */
  function figure(who, agent, seat, dim) {
    const light = who === "you" ? (agent.state === "needs_you" ? NEEDS : "#dfe9f2") : STATE_COLOR[agent.state] || STATE_COLOR.new;
    const ring = who === "you" ? (agent.state === "needs_you" ? "#ffa63d" : IVORY) : colorOf(agent);
    halo(light, 0, 0, agent.state === "working" ? 56 : 66, (agent.state === "working" ? 0.45 : 0.75) * dim);
    oval(g, 2.5, 4, 27, 25, "rgba(0,0,0,.45)");
    const angle = seat.face ? figures.towards(seat, seat.face) : figures.way(seat.works);
    g.globalAlpha = 0.4 + 0.6 * dim;
    const how = figures.draw(g, who, agent, angle, 74, step);
    if (how === "none") {
      g.save();
      g.translate(0, 27);
      robot(ring, seat.face ? "face" : "sit", 0, 0);
      g.restore();
    }
    if (how === "turning") turning = true;
    g.globalAlpha = 1;
    g.strokeStyle = rgba(ring, dim < 1 ? 0.6 : 0.95);
    g.lineWidth = who === "you" ? 3 : 2.4;
    g.beginPath();
    g.arc(0, 0, 37, 0, TAU);
    g.stroke();
  }

  /** The subagents of a chat: a small instrument beside it, with their number. */
  function instrument(count, color, time, x, y) {
    g.save();
    g.translate(x, y + 1.4 * Math.sin(time * 1.7));
    halo(color, 0, 0, 15, 0.5);
    oval(g, 0, 0, 8.6, 8.6, "#101821");
    g.strokeStyle = color;
    g.lineWidth = 1.6;
    g.beginPath();
    g.arc(0, 0, 8.6, 0, TAU);
    g.stroke();
    g.fillStyle = "#eaf6ff";
    g.font = '600 9.5px "Segoe UI"';
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(String(count), 0, 0.5);
    g.restore();
  }

  /** The round table between two seats. The side whose turn it is is lit. */
  function table(t, agents, time) {
    const reviewer = agents.get(t.id);
    const lead = agents.get(t.lead);
    const turn = reviewer.state === "working" ? t.id : t.lead;
    const right = L.seats.get(turn).x > t.x;
    if (figures) { // the look has a table of its own, or none
      const light = colorOf(turn === t.id ? reviewer : lead);
      g.save();
      g.translate(t.x, t.y);
      g.scale(L.k, L.k);
      halo(light, 0, 0, 42, 0.5);
      oval(g, 0, 0, 14, 14, "rgba(8,12,17,.92)");
      g.strokeStyle = light;
      g.lineWidth = 2;
      g.beginPath();
      g.arc(0, 0, 14, 0, TAU);
      g.stroke();
      g.fillStyle = "#eaf6ff";
      g.font = '600 14px "Segoe UI"';
      g.textAlign = "center";
      g.textBaseline = "middle";
      g.fillText(String(reviewer.round || "").slice(0, 3), 0, 0.5);
      g.restore();
      return;
    }
    g.save();
    g.translate(t.x, t.y - 4 * L.k);
    g.scale(L.k, L.k);
    oval(g, 0, 4, 25, 7, "rgba(0,0,0,.5)");
    g.fillStyle = "#141c25";
    g.beginPath();
    g.moveTo(-14, -6);
    g.lineTo(14, -6);
    g.lineTo(9, 5);
    g.lineTo(-9, 5);
    g.fill();
    oval(g, 0, -7, 24, 8.6, "#0a1119");
    g.strokeStyle = "rgba(214,232,245,.75)";
    g.lineWidth = 1.8;
    g.beginPath();
    g.ellipse(0, -7, 24, 8.6, 0, 0, TAU);
    g.stroke();
    g.strokeStyle = colorOf(turn === t.id ? reviewer : lead);
    g.lineWidth = 3.4;
    g.beginPath();
    g.ellipse(0, -7, 24, 8.6, 0, right ? -0.9 : Math.PI - 0.9, right ? 0.9 : Math.PI + 0.9);
    g.stroke();
    g.translate(0, -29 + 1.6 * Math.sin(time * 1.4));
    g.rotate(-0.07);
    box(g, -10, -13, 20, 26, 2);
    g.fillStyle = "rgba(143,205,240,.2)";
    g.fill();
    g.strokeStyle = "rgba(170,220,250,.75)";
    g.lineWidth = 1;
    g.stroke();
    g.fillStyle = "#eaf6ff";
    g.font = '600 10.5px "Segoe UI"';
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(String(reviewer.round || "").slice(0, 3), 0, -5);
    g.fillStyle = "rgba(200,232,250,.75)";
    for (const [i, w] of [12, 9, 12].entries()) g.fillRect(-6, 2 + i * 3.4, w, 1.2);
    g.restore();
  }

  /** What was passed last between two that sit side by side stays readable until the next thing. */
  function lastPassed(messages, passing, agents) {
    const seen = new Set(passing.map((f) => [f.from, f.to].sort().join()));
    g.font = `600 ${Math.max(10.5, Math.min(12, 11.5 * L.k))}px "Segoe UI"`;
    g.textAlign = "center";
    g.textBaseline = "middle";
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i];
      const pair = [m.from, m.to].sort().join();
      if (seen.has(pair)) continue;
      seen.add(pair);
      const a = L.seats.get(m.from);
      const b = L.seats.get(m.to);
      if (!a || !b || (a.lead !== m.to && b.lead !== m.from) || L.tables.some((t) => t.id === m.from || t.id === m.to)) continue;
      if (Math.abs(a.y - b.y) > 9) continue; // on a look's picture they may sit anywhere
      const text = b.x > a.x ? `${PASSED[m.kind] || m.kind}  ›` : `‹  ${PASSED[m.kind] || m.kind}`;
      if (Math.abs(a.x - b.x) < 78 * L.k + g.measureText(text).width) continue; // no room between the consoles
      g.fillStyle = rgba(colorOf(agents.get(m.from)), 0.95);
      g.fillText(text, (a.x + b.x) / 2, a.y - 13 * L.k);
    }
  }

  function capsule(f, agents) {
    const way = wayBetween(L, f.from, f.to);
    if (!way) return;
    const p = ease(f.p);
    const color = f.kind === "ask" ? NEEDS : HARNESS_COLOR[f.harness] || colorOf(agents.get(f.from));
    for (let k = 9; k >= 0; k--) {
      const [x, y] = along(way, Math.max(0, p - k * 0.018));
      if (!k) halo(color, x, y, 26, 0.6);
      g.fillStyle = rgba(color, k ? 0.32 - k * 0.03 : 1);
      box(g, x - 8 + k * 0.6, y - 5 + k * 0.35, 16 - k * 1.2, 10 - k * 0.7, 3);
      g.fill();
    }
    const [x, y] = along(way, p);
    const text = PASSED[f.kind] || f.kind;
    g.font = '600 12px "Segoe UI"';
    const w = g.measureText(text).width + 16;
    const left = Math.max(4, Math.min(L.width - w - 4, x - w / 2));
    box(g, left, y - 35, w, 21, 4);
    g.fillStyle = "rgba(9,11,14,.94)";
    g.fill();
    g.strokeStyle = rgba(color, 0.8);
    g.lineWidth = 1;
    g.stroke();
    g.fillStyle = "#eceff4";
    g.textAlign = "center";
    g.textBaseline = "middle";
    g.fillText(text, left + w / 2, y - 24);
  }

  return {
    resize(layout) {
      L = layout;
      dpr = Math.min(2, window.devicePixelRatio || 1);
      sprites.clear();
      figures?.clear();
      for (const c of [still, live, air]) {
        c.width = Math.round(L.width * dpr);
        c.height = Math.round(L.height * dpr);
      }
      drawShip();
    },
    /** The same places as before, but something about them has changed, such as how many subagents a chat has. */
    place(layout) {
      L = layout;
    },
    /** What is on its way. */
    drawPassing(agents, passing) {
      if (!L) return;
      g = air.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, L.width, L.height);
      for (const f of passing) capsule(f, agents);
    },
    /** The crew, you, and the lines to whoever needs you. Says whether a figure is still turning round. */
    draw(agents, messages, passing, time) {
      if (!L) return false;
      step = time > 0 ? Math.min(0.12, time - last) : null;
      last = time;
      turning = false;
      figures?.keep(agents);
      g = live.getContext("2d");
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, L.width, L.height);
      const asking = [];
      for (const [id, seat] of L.seats) if (agents.get(id)?.state === "needs_you") asking.push([id, seat]);
      for (const [id, seat] of asking) {
        const p = seat.pit;
        box(g, p.x, p.y, p.w, p.h, 9);
        g.strokeStyle = rgba(NEEDS, 0.5 + 0.4 * (0.5 + 0.5 * Math.sin(time * 2.6)));
        g.lineWidth = 2.2;
        g.stroke();
        g.strokeStyle = rgba(NEEDS, 0.95);
        g.lineWidth = 3;
        g.setLineDash([9, 13]);
        g.lineDashOffset = -time * 26;
        g.beginPath();
        for (const [i, [x, y]] of wayBetween(L, id, "you").entries()) i ? g.lineTo(x, y) : g.moveTo(x, y);
        g.stroke();
        g.setLineDash([]);
      }
      for (const t of L.tables) if (agents.has(t.id) && agents.has(t.lead)) table(t, agents, time);
      for (const [id, seat] of L.seats) {
        const agent = agents.get(id);
        if (agent) station(agent, figures?.looksAtYou(agent.state) ? { ...seat, face: L.you } : seat, time);
      }
      g.save();
      g.translate(L.you.x, L.you.y);
      g.scale(L.k * 1.06, L.k * 1.06);
      if (figures) {
        const first = asking.length > 0 ? asking[0][1] : null;
        figure("you", { harness: "you", state: first ? "needs_you" : "sit" }, { ...L.you, works: L.you.faces, face: first }, 1);
        g.restore();
        lastPassed(messages, passing, agents);
        return turning;
      }
      if (asking.length > 0) halo(NEEDS, 0, 0, 44, 0.35, 0.42);
      g.strokeStyle = asking.length > 0 ? "#ffa63d" : "rgba(214,232,245,.6)";
      g.lineWidth = 2.6;
      g.beginPath();
      g.ellipse(0, 0, 27, 9.5, 0, 0, TAU);
      g.stroke();
      robot("#edf2f6", "sit", time, 0);
      g.restore();
      lastPassed(messages, passing, agents);
      return false;
    },
    /** Take it off the page, for another look. */
    remove() {
      for (const c of [still, live, air]) c.remove();
    },
  };
}
