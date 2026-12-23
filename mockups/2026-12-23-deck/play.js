// Plays SCENARIO in a loop. Shared by the coordinator's mockups.
export const HARNESS = {
  claude: { name: "Claude", color: "#E5905C" },
  codex: { name: "Codex", color: "#7FD1AE" },
  opencode: { name: "opencode", color: "#7DA7FF" },
  vibe: { name: "Vibe", color: "#F08CB8" },
  agy: { name: "agy", color: "#C9D2DF" },
};
export const STATE = {
  working: { label: "Working", color: "#CFD7E2" },
  needs_you: { label: "Needs you", color: "#FF8A1F" },
  done: { label: "Done", color: "#4ADE80" },
  idle: { label: "Idle", color: "#7C8592" },
};
export const KIND = {
  handover: "Hand-over", report: "Report", turn: "Round-table turn", ask: "Needs you", answer: "Your answer",
};

export function createPlayer(S, flightSeconds = 3.2) {
  const agents = new Map();
  const flights = [];
  const feed = [];
  let t = 0, i = 0, stamp = 0;
  const reset = () => {
    for (const a of S.agents) agents.set(a.id, Object.assign(agents.get(a.id) ?? {}, a));
  };
  const nameOf = (id) => (id === "you" ? "You" : agents.get(id).model);
  const land = (f) => {
    feed.unshift({ ...f, key: ++stamp, age: 0, fromName: nameOf(f.from), toName: nameOf(f.to) });
    feed.length = Math.min(feed.length, 7);
  };
  const tick = (dt) => {
    t += dt;
    if (t >= S.loopSeconds) { t -= S.loopSeconds; i = 0; reset(); }
    while (i < S.events.length && S.events[i].t <= t) {
      const e = S.events[i++];
      if (e.kind === "state") Object.assign(agents.get(e.agent), { state: e.state, doing: e.doing });
      else flights.push({ ...e, p: 0 });
    }
    for (let k = flights.length - 1; k >= 0; k--) {
      flights[k].p += dt / flightSeconds;
      if (flights[k].p >= 1) land(flights.splice(k, 1)[0]);
    }
    for (const f of feed) f.age += dt;
  };
  const seek = (to) => {
    flights.length = 0; feed.length = 0; t = 0; i = 0; reset();
    for (let s = 0; s < S.loopSeconds; s += 0.1) tick(0.1); // one full loop first, so the log is not empty
    flights.length = 0; t = 0; i = 0; reset();
    for (let s = 0; s < to; s += 0.05) tick(0.05);
  };
  reset();
  seek(0);
  return { agents, flights, feed, tick, seek, get t() { return t; } };
}

// Ease in and out, so nothing jerks.
export const ease = (p) => (p < 0.5 ? 2 * p * p : 1 - (2 - 2 * p) ** 2 / 2);

// Runs at full speed only while something is being passed; otherwise a calm, cheap rate. Nothing while the page is hidden.
// ?t=12 holds the picture at that second. ?fps=30 forces one rate.
export function runLoop(player, draw, busy = 30, calm = 12) {
  const forced = +(new URLSearchParams(location.search).get("fps") ?? 0);
  const hold = new URLSearchParams(location.search).get("t");
  if (hold !== null) player.seek(+hold);
  const from = new URLSearchParams(location.search).get("from"); // ?from=9 starts the loop there
  if (from !== null) player.seek(+from);
  window.MOCK_SEEK = (s) => { player.seek(s); draw(0, performance.now() / 1000); };
  let last = performance.now(), frozen = hold !== null;
  window.MOCK_FREEZE = (v) => { frozen = v; };
  const step = (now) => {
    requestAnimationFrame(step);
    const fps = forced || (player.flights.length ? busy : calm);
    if (document.hidden || now - last < 1000 / fps - 4) return;
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    if (!frozen) player.tick(dt);
    draw(dt, now / 1000);
    window.MOCK_READY = true;
  };
  requestAnimationFrame(step);
}

// A soft light, drawn once per colour and reused. Far cheaper than canvas shadows or a new gradient every frame.
const halos = new Map();
export function halo(g, color, x, y, r, alpha = 1, squash = 1) {
  let c = halos.get(color);
  if (!c) {
    c = document.createElement("canvas"); c.width = c.height = 96; const k = c.getContext("2d"), q = k.createRadialGradient(48, 48, 1, 48, 48, 48);
    q.addColorStop(0, color); q.addColorStop(1, "transparent"); k.fillStyle = q; k.fillRect(0, 0, 96, 96); halos.set(color, c);
  }
  g.globalAlpha = alpha; g.drawImage(c, x - r, y - r * squash, r * 2, r * 2 * squash); g.globalAlpha = 1;
}
