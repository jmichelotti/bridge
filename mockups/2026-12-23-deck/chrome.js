// Header, message log and name plates shared by the coordinator's mockups.
import { HARNESS, KIND } from "./play.js";

const CSS = `
  :root { --bg:#020305; --text:#ECEFF4; --soft:#C5CCD6; --muted:#88919E; --line:rgba(214,220,230,.13); --needs:#FF8A1F; }
  * { box-sizing:border-box; margin:0; }
  body { background:var(--bg); color:var(--text); font:13px/1.35 "Segoe UI Variable Text","Segoe UI",system-ui,sans-serif; height:100vh; overflow:hidden; display:grid; grid-template:52px 1fr / 1fr 292px; }
  header { grid-column:1 / -1; display:flex; align-items:center; gap:18px; padding:0 20px; border-bottom:1px solid var(--line); background:#090B0E; z-index:3; }
  h1 { font-size:14px; font-weight:600; }
  #counts { display:flex; gap:18px; align-items:center; }
  .chip { display:flex; align-items:center; gap:7px; color:var(--soft); }
  .chip b { font-weight:600; color:var(--text); }
  .chip i { width:9px; height:9px; border-radius:50%; }
  .chip.needs { color:#140800; background:var(--needs); padding:4px 11px; border-radius:4px; font-weight:600; }
  .chip.needs b { color:#140800; }
  .seg { margin-left:auto; display:flex; border:1px solid var(--line); border-radius:5px; overflow:hidden; }
  .seg span { padding:5px 13px; color:var(--muted); }
  .seg .on { background:#222730; color:var(--text); }
  main { position:relative; overflow:hidden; }
  main > canvas { position:absolute; inset:0; width:100%; height:100%; display:block; }
  .plate { position:absolute; left:0; top:0; text-align:center; white-space:nowrap; pointer-events:none; text-shadow:0 1px 3px #000, 0 0 9px #000; will-change:transform; }
  .plate div { overflow:hidden; text-overflow:ellipsis; }
  .plate .ti { font-weight:600; font-size:13.5px; }
  .plate .mo { font-size:12px; color:var(--muted); }
  .plate .do { font-size:12.5px; color:var(--soft); }
  .plate.boxed { background:rgba(8,10,13,.8); border:1px solid rgba(214,220,230,.2); border-radius:5px; padding:3px 10px 4px; text-shadow:none; }
  .plate.boxed .ti { font-size:13px; }
  .plate.boxed.needs_you { border-color:#FF8A1F; }
  .plate.boxed.done { border-color:rgba(74,222,128,.55); }
  .plate.needs_you .do { color:#FFB04D; font-weight:600; }
  .plate.done .do { color:#86EFAC; }
  .tag { position:absolute; left:0; top:0; font-weight:600; font-size:12px; padding:3px 9px; border-radius:4px; background:rgba(9,11,14,.94); border:1px solid; white-space:nowrap; pointer-events:none; }
  aside { border-left:1px solid var(--line); background:#0B0D11; padding:16px; overflow:hidden; z-index:2; }
  aside h2 { font-size:12.5px; font-weight:600; color:var(--muted); margin-bottom:10px; }
  .msg { padding:10px 0; border-bottom:1px solid var(--line); }
  .msg .who { display:flex; gap:6px; align-items:baseline; font-weight:600; font-size:12.5px; }
  .msg .who em { font-style:normal; color:var(--muted); font-weight:400; }
  .msg p { color:var(--soft); margin-top:3px; font-size:12.5px; }
  .msg .k { color:var(--muted); font-size:12px; margin-top:3px; }
  .msg.new { background:linear-gradient(90deg, rgba(125,211,252,.10), transparent 70%); }
  @media (max-width:1100px) { body { grid-template:52px 1fr / 1fr; } aside { display:none; } }`;

export function mountChrome(mode) {
  const st = document.createElement("style"); st.textContent = CSS; document.head.append(st);
  document.body.innerHTML = `<header><h1>Deck</h1><span id="counts"></span><div class="seg">${["2D", "3D", "3D full"].map((m) => `<span class="${m === mode ? "on" : ""}">${m}</span>`).join("")}</div></header><main></main><aside><h2>Passed between agents</h2><div id="feed"></div></aside>`;
  const counts = document.getElementById("counts"), feedEl = document.getElementById("feed"); let ck = "", fk = -1;
  const col = (P, id) => (id === "you" ? "#FFB04D" : HARNESS[P.agents.get(id).harness].color);
  return {
    main: document.querySelector("main"),
    update(P) {
      const n = { working: 0, needs_you: 0, done: 0 }; for (const a of P.agents.values()) n[a.state]++;
      const sig = JSON.stringify(n), top = P.feed[0]?.key ?? 0;
      if (sig !== ck) { ck = sig; counts.innerHTML = `${n.needs_you ? `<span class="chip needs"><b>${n.needs_you}</b> needs you</span>` : ""}<span class="chip"><i style="background:#CFD7E2"></i><b>${n.working}</b> working</span><span class="chip"><i style="background:#4ADE80"></i><b>${n.done}</b> done</span>`; }
      if (top !== fk) { fk = top; feedEl.innerHTML = P.feed.map((f, i) => `<div class="msg ${i ? "" : "new"}"><div class="who"><span style="color:${col(P, f.from)}">${f.fromName}</span><em>to</em><span style="color:${col(P, f.to)}">${f.toName}</span></div><p>${f.text}</p><div class="k">${KIND[f.kind]}</div></div>`).join(""); }
    },
  };
}

export function makePlate(a, boxed = false) {
  const d = document.createElement("div"), hc = HARNESS[a.harness].color;
  // In the 3D view: two lines. A chat leads with its title, a helper with its model.
  if (boxed) d.innerHTML = a.kind === "chat" ? `<div class="ti">${a.title}</div><div class="do"><span style="color:${hc};font-weight:600">${a.model}</span> &nbsp;<span></span></div>` : `<div class="ti" style="color:${hc}">${a.model}</div><div class="do"><span></span><span></span></div>`;
  else d.innerHTML = `<div class="ti">${a.title}</div><div class="mo" style="color:${HARNESS[a.harness].color}">${a.model} <span style="color:#88919E">in ${HARNESS[a.harness].name}</span></div><div class="do"></div>`;
  let sig = "";
  return { el: d, set(x) { const s = x.state + x.doing; if (s === sig) return; sig = s; d.className = `plate ${boxed ? "boxed" : ""} ${x.state}`; if (boxed) d.children[1].children[1].textContent = x.doing; else d.children[2].textContent = x.doing; } };
}
