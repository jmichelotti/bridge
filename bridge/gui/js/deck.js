// The Deck (ON-039): everybody who is at work in Bridge, folder by folder, and what they hand each other.
//
// The list comes from bridge/deck.py: all of it when the view opens, then numbered changes. Names, states, counts and
// messages are page elements; the picture behind them says the same once more and nothing else.

import { folderName, normalizeFolderKey, showToast, store } from "./store.js";
import { layoutDeck, layoutLook } from "./decklayout.js";
import { loadLook } from "./decklook.js";
import { createScene, wayBetween } from "./deckscene.js";

const WORDS = { needs_you: "Needs you", failed: "Failed", working: "Working", waiting: "Waiting", done: "Done", stopped: "Stopped early", new: "New" };
const KINDS = { handover: "Hand-over", report: "Report", task: "Task", result: "Result", turn: "Round-table turn", ask: "Needs you", answer: "Your answer" };
const COUNTS = [
  ["needs_you", (n) => (n === 1 ? "needs you" : "need you")],
  ["failed", () => "failed"],
  ["working", () => "working"],
  ["waiting", () => "waiting"],
  ["done", () => "done"],
];
const KEEP_MESSAGES = 60;
const PASS_SECONDS = 3.2; // for a capsule from one agent to another
const CALM = 1000 / 10; // milliseconds between two frames while somebody works
const BUSY = 1000 / 25; // and while something is passed; thirty cost more than the budget
const LOOK_WAIT = 1500; // milliseconds the deck waits for the pictures of a chosen look before it shows its own
const MOVES = new Set(["working", "needs_you"]);
const HARNESS_CLASSES = new Set(["claude", "codex", "opencode", "vibe", "agy", "you"]);

function make(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function setText(el, text) {
  if (el.textContent !== text) el.textContent = text;
}

function harnessClass(harness) {
  return HARNESS_CLASSES.has(harness) ? `by-${harness}` : "by-other";
}

function clock(ts) {
  const at = new Date(ts * 1000);
  const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return at.toDateString() === new Date().toDateString() ? time : `${at.toLocaleDateString([], { month: "short", day: "numeric" })}, ${time}`;
}

/** Whether the window draws with a graphics chip. After a few changes of Remote Desktop it does not, until it is closed. */
function hasGraphicsChip() {
  try {
    const gl = document.createElement("canvas").getContext("webgl");
    if (!gl) return false;
    const info = gl.getExtension("WEBGL_debug_renderer_info");
    const name = info ? String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL)) : "";
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return !/swiftshader|basic render|llvmpipe|software/i.test(name);
  } catch (_) {
    return false;
  }
}

/** Folders in the sidebar's order: the saved ones first, then the others as their chats came. */
function foldersOf(agents) {
  const found = new Map();
  for (const f of store.settings?.saved_folders || []) found.set(normalizeFolderKey(f.path), folderName(f.path));
  for (const a of agents) {
    const key = normalizeFolderKey(a.folder);
    if (!found.has(key)) found.set(key, folderName(a.folder));
  }
  return Array.from(found, ([key, name]) => ({ key, name }));
}

export function initDeck(el, ctx) {
  const agents = new Map();
  let messages = [];
  let seq = -1;
  let open = false;
  let asking = null; // the request for the whole list, while it is on its way
  let early = []; // changes that came before the list they belong to
  let madeUp = false; // `demo` shows a list of its own
  let layout = null;
  let drawn = ""; // the layout the ship was drawn for
  const jumped = new Map(); // state -> the agent its count last led to

  let motion = "still"; // "full" with a graphics chip; "still" draws once for each change
  let passing = []; // what is on its way from one agent to another
  let timer = null;
  let before = 0;
  let crewDrawn = 0;
  let airDrawn = false; // something is on the layer of what is passed
  let turning = false; // a figure of a look is on its way round
  let frames = 0;

  let look = null; // one of the operator's own, with its pictures; null is Bridge's own ship and crew
  let wearing = 0; // counts the choices, so that a slow one does not undo a later one
  let dressing = false; // the deck has just opened, and its look is still on its way

  el.textContent = "";
  el.classList.add("deck");
  const head = make("header", "deck-head");
  head.appendChild(make("h1", "deck-title", "Deck"));
  const counts = make("div", "deck-counts");
  head.appendChild(counts);
  const wardrobe = make("div", "deck-wardrobe");
  wardrobe.hidden = true;
  const problem = make("span", "deck-look-problem");
  problem.setAttribute("role", "status");
  const label = make("label", "deck-look", "Look");
  const pick = make("select");
  label.appendChild(pick);
  wardrobe.append(problem, label);
  head.appendChild(wardrobe);
  const body = make("div", "deck-body");
  const stage = make("div", "deck-stage");
  const areas = make("div", "deck-areas");
  const you = make("div", "deck-you");
  you.append(make("strong", "", "You"), make("span"));
  const seats = make("div", "deck-seats");
  const strip = make("div", "deck-strip");
  strip.hidden = true;
  const empty = make("p", "deck-empty", "No chat is running. Start one, and it takes a seat here.");
  empty.hidden = true;
  stage.append(areas, you, seats, strip, empty);
  let scene = createScene(stage);
  const aside = make("aside", "deck-side");
  aside.appendChild(make("h2", "", "Passed between agents"));
  const list = make("div", "deck-messages");
  aside.appendChild(list);
  body.append(stage, aside);
  el.append(head, body);

  // ---- the list, and staying in step with it ----

  function apply(msg) {
    if (msg.full) {
      agents.clear();
      messages = [];
      passing = [];
    } else if (motion === "full" && !document.hidden) {
      passing.push(...(msg.messages || []).slice(-6).map((m) => ({ from: m.from, to: m.to, kind: m.kind, harness: m.from_harness, p: 0 })));
    }
    for (const a of msg.agents || []) agents.set(a.id, a);
    for (const id of msg.gone || []) agents.delete(id);
    const forgotten = new Set(msg.forgotten || []); // chats that were deleted
    messages = [...messages, ...(msg.messages || [])].filter((m) => !forgotten.has(m.session)).slice(-KEEP_MESSAGES);
    seq = msg.seq;
  }

  async function load() {
    if (asking) return;
    early = [];
    const mine = (asking = ctx.ws.call("deck_open"));
    try {
      const all = await mine;
      if (!open || madeUp) return;
      apply({ ...all, full: true });
      for (const msg of early) if (msg.seq === seq + 1) apply(msg);
      el.dataset.ready = "true";
    } catch (err) {
      if (open) showToast(err?.message || "The deck could not be loaded", "error");
    } finally {
      asking = null;
      early = [];
    }
    if (open) render();
  }

  // ---- looks ----

  /** The looks in Bridge's data folder, and the chosen one. Asked for each time the deck opens, so that a changed file shows. */
  async function loadLooks() {
    let found;
    try {
      found = (await ctx.ws.call("looks")).looks;
    } catch (_) {
      return; // the deck has its own
    }
    const chosen = store.settings?.deck_look || "";
    const names = [["", "Bridge's own"], ...found.map((l) => [l.name, l.title])];
    if (chosen && !found.some((l) => l.name === chosen)) names.push([chosen, chosen]);
    pick.replaceChildren(
      ...names.map(([value, text]) => {
        const option = make("option", "", text);
        option.value = value;
        return option;
      })
    );
    pick.value = chosen;
    wardrobe.hidden = names.length === 1;
    await wear(chosen);
  }

  /** Show the deck in this look. When it cannot be shown, Bridge's own stays, and the top line says why. */
  async function wear(name) {
    const mine = ++wearing;
    let next = null;
    let wrong = "";
    if (name) {
      try {
        const got = await ctx.ws.call("look_get", { name });
        if (got.problem) wrong = got.problem;
        else next = look && look.name === name && look.version === got.look.version ? look : await loadLook(got.look, ctx.ws.getToken());
      } catch (err) {
        wrong = err?.message || "It could not be loaded.";
      }
    }
    if (mine !== wearing) return;
    setText(problem, wrong ? `This look cannot be shown. ${wrong}` : "");
    problem.title = problem.textContent;
    if (next === look) return;
    look = next;
    scene.remove();
    scene = createScene(stage, look);
    drawn = "";
    render();
  }

  pick.addEventListener("change", () => {
    wear(pick.value);
    ctx.saveSettings({ deck_look: pick.value }).catch((err) => showToast(err?.message || "The look could not be saved", "error"));
  });

  function frame(msg) {
    if (!open || madeUp) return;
    if (asking) {
      early.push(msg);
      return;
    }
    if (msg.seq !== seq + 1) {
      load(); // one was lost
      return;
    }
    apply(msg);
    render();
  }

  // ---- the picture, and when it moves ----

  /** Draw it as it is now, and go on for as long as something moves. `tick`: only time has passed. */
  function paint(tick = false) {
    if (!open || el.hidden || document.hidden || !layout) return;
    const now = performance.now() / 1000;
    const step = Math.min(0.1, now - before);
    before = now;
    for (const f of passing) f.p += step / PASS_SECONDS;
    passing = passing.filter((f) => f.p < 1 && wayBetween(layout, f.from, f.to)); // a subagent has no seat, and neither has who is in the strip
    if (!tick || (now - crewDrawn) * 1000 >= CALM - 5) {
      crewDrawn = now;
      turning = scene.draw(agents, messages, passing, motion === "full" ? now : 0);
    }
    if (passing.length > 0 || airDrawn) scene.drawPassing(agents, passing);
    airDrawn = passing.length > 0;
    frames += 1;
    clearTimeout(timer);
    timer = null;
    const moves = motion === "full" && (passing.length > 0 || turning || Array.from(layout.seats.keys()).some((id) => MOVES.has(agents.get(id)?.state)));
    if (moves) timer = setTimeout(paint, passing.length > 0 ? BUSY : CALM, true);
  }

  document.addEventListener("visibilitychange", () => paint());

  // ---- the page ----

  function openAgent(agent) {
    ctx.openSessionInFocusedPane(agent.session);
  }

  function seated() {
    return Array.from(agents.values()).filter((a) => a.kind !== "subagent");
  }

  function renderCounts() {
    for (const [state, words] of COUNTS) {
      let btn = counts.querySelector(`[data-count=${state}]`);
      if (!btn) {
        btn = make("button", "deck-count");
        btn.type = "button";
        btn.dataset.count = state;
        const label = make("span");
        label.append(make("strong"), make("span"));
        btn.append(make("span", "deck-dot"), label);
        btn.addEventListener("click", () => {
          const all = seated().filter((a) => a.state === state);
          if (all.length === 0) return;
          const next = all[(all.findIndex((a) => a.id === jumped.get(state)) + 1) % all.length];
          jumped.set(state, next.id);
          openAgent(next);
        });
        counts.appendChild(btn);
      }
      const n = seated().filter((a) => a.state === state).length;
      setText(btn.lastChild.children[0], String(n));
      setText(btn.lastChild.children[1], ` ${words(n)}`);
      btn.hidden = n === 0 && state !== "working";
      btn.disabled = n === 0;
    }
  }

  function plateOf(agent) {
    const own = agent.kind === "chat";
    const crew = layout?.subagents.get(agent.id) || 0;
    return {
      title: own ? agent.title || "Chat" : agent.model || "Helper",
      word: WORDS[agent.state] || agent.state,
      model: own ? agent.model : agent.kind === "reviewer" ? `Stage ${agent.round}` : "",
      doing: agent.doing || "",
      crew: crew === 0 ? "" : crew === 1 ? "1 subagent" : `${crew} subagents`,
    };
  }

  function fill(btn, agent) {
    const p = plateOf(agent);
    if (!btn.firstChild) {
      const plate = make("span", "deck-plate");
      const top = make("span", "deck-plate-top");
      top.append(make("span", "deck-name"), make("span", "deck-word"));
      const line = make("span", "deck-line");
      line.append(make("span", "deck-model"), make("span", "deck-crew"), make("span", "deck-doing"));
      plate.append(top, line);
      btn.appendChild(plate);
    }
    const [top, line] = btn.firstChild.children;
    setText(top.children[0], p.title);
    setText(top.children[1], p.word);
    setText(line.children[0], p.model);
    setText(line.children[1], p.crew);
    setText(line.children[2], p.doing);
    btn.dataset.kind = agent.kind;
    btn.dataset.state = agent.state;
    btn.dataset.fresh = String(Boolean(agent.fresh));
    const wear = `${btn.dataset.base} ${harnessClass(agent.harness)}`;
    if (btn.className !== wear) btn.className = wear;
    const said = [p.title, p.model, p.word, p.crew, p.doing].filter(Boolean).join(", ");
    if (btn.title !== said) {
      btn.title = said;
      btn.setAttribute("aria-label", said);
    }
  }

  /** Buttons for these agents, the ones that are there already kept, so that focus and clicks survive a change. */
  function keep(parent, ids, base, place) {
    const old = new Map(Array.from(parent.children, (b) => [b.dataset.agent, b]));
    for (const id of ids) {
      let btn = old.get(id);
      old.delete(id);
      if (!btn) {
        btn = make("button");
        btn.type = "button";
        btn.dataset.agent = id;
        btn.dataset.base = base;
        btn.addEventListener("click", () => {
          const agent = agents.get(id);
          if (agent) openAgent(agent);
        });
        parent.appendChild(btn);
      }
      fill(btn, agents.get(id));
      if (place) place(btn, id);
    }
    for (const gone of old.values()) gone.remove();
  }

  function px(style, name, value) {
    const next = `${Math.round(value * 10) / 10}px`;
    if (style[name] !== next) style[name] = next;
  }

  function renderStage() {
    const all = Array.from(agents.values(), (a) => ({ ...a, folder: normalizeFolderKey(a.folder) }));
    empty.hidden = agents.size > 0;
    const given = { agents: all, folders: foldersOf(agents.values()), width: stage.clientWidth, height: stage.clientHeight };
    layout = look ? layoutLook(look, given) : layoutDeck(given);
    stage.dataset.look = look ? look.name : "";
    stage.dataset.compact = String(layout.compact);
    stage.style.setProperty("--deck-k", String(Math.round(layout.k * 100) / 100));

    const names = layout.pits.filter((p) => p.folder !== null);
    while (areas.children.length > names.length) areas.lastChild.remove();
    names.forEach((p, i) => {
      let label = areas.children[i];
      if (!label) {
        label = make("div", "deck-area");
        label.append(make("span", "deck-area-name"), make("small"));
        areas.appendChild(label);
      }
      setText(label.children[0], p.name);
      setText(label.children[1], p.count === 1 ? "1 agent" : `${p.count} agents`);
      px(label.style, "left", p.label ? p.label.x : p.x + 12);
      px(label.style, "top", p.label ? p.label.y - 10 : p.y + 6);
      px(label.style, "width", p.label ? p.label.w : p.w - 24);
    });

    keep(seats, layout.seats.keys(), "deck-seat", (btn, id) => {
      const s = layout.seats.get(id);
      const left = (s.plate ? s.plate.x : s.x) - s.w / 2;
      px(btn.style, "left", left);
      px(btn.style, "top", s.top);
      px(btn.style, "width", s.w);
      px(btn.style, "height", s.bottom - s.top);
      let spot = btn.children[1]; // on a look the figure is not where its plate is, but a click on it counts as well
      if (!s.plate) return spot?.remove();
      if (!spot) btn.appendChild((spot = make("span", "deck-spot")));
      const size = layout.look.figure;
      px(spot.style, "left", s.x - size / 2 - left);
      px(spot.style, "top", s.y - size / 2 - s.top);
      px(spot.style, "width", size);
      px(spot.style, "height", size);
    });
    keep(strip, layout.strip, "deck-chip");
    strip.hidden = layout.strip.length === 0;

    const asking = Array.from(agents.values()).filter((a) => a.state === "needs_you").length;
    you.dataset.asked = String(asking > 0);
    setText(you.lastChild, asking > 0 ? `${asking} ${asking === 1 ? "needs" : "need"} you` : "");
    px(you.style, "left", (layout.you.plate || layout.you).x - layout.walk / 2);
    px(you.style, "top", layout.you.plate ? layout.you.plate.y - 16 : layout.you.y + 12 * layout.k);
    px(you.style, "width", layout.walk);
    const shape = JSON.stringify([layout.width, layout.height, layout.k, layout.look, layout.pits, Array.from(layout.seats, ([id, s]) => [id, s.x, s.y, s.lead])]);
    if (shape !== drawn) {
      drawn = shape;
      scene.resize(layout); // the ship is drawn anew only when somebody comes, goes or moves
    } else {
      scene.place(layout);
    }
  }

  function renderMessages() {
    const known = new Map(Array.from(list.children, (m) => [m.dataset.message, m]));
    let before = list.firstChild;
    for (const m of messages.slice().reverse()) {
      let item = known.get(String(m.id));
      known.delete(String(m.id));
      if (!item) {
        item = make("button", "deck-msg");
        item.type = "button";
        item.dataset.message = String(m.id);
        item.dataset.kind = m.kind;
        const who = make("span", "deck-msg-who");
        who.append(make("span", harnessClass(m.from_harness), m.from_name), make("em", "", "to"), make("span", harnessClass(m.to_harness), m.to_name));
        item.append(who, make("span", "deck-msg-text", m.text), make("span", "deck-msg-foot", `${KINDS[m.kind] || m.kind} · ${clock(m.ts)}`));
        item.addEventListener("click", () => ctx.openSessionInFocusedPane(m.session));
      }
      if (item !== before) list.insertBefore(item, before);
      else before = before.nextSibling;
    }
    for (const gone of known.values()) gone.remove();
    list.dataset.empty = String(messages.length === 0);
  }

  function render() {
    if (!open || el.hidden || dressing) return;
    renderStage();
    renderCounts();
    renderMessages();
    paint();
  }

  const watch = new ResizeObserver(() => {
    if (open && layout && (layout.width !== Math.max(200, stage.clientWidth) || layout.height !== Math.max(160, stage.clientHeight))) render();
  });
  watch.observe(stage);

  return {
    frame,
    agents: () => Array.from(agents.values()),
    frames: () => frames,
    onTheWay: () => passing.length,
    motion: () => motion,
    setMotion(next) {
      motion = next === "full" ? "full" : "still";
      stage.dataset.motion = motion;
      if (motion === "still") passing = [];
      paint();
    },
    /** Show this list and nothing else, for pictures and measurements (docs/spikes/deck/). */
    demo(all) {
      open = madeUp = true;
      apply(all);
      render();
    },
    /** The view is on the screen. Called on every render of the page, so it does something only the first time. */
    show() {
      if (open) return;
      open = true;
      el.dataset.ready = "false";
      motion = hasGraphicsChip() ? "full" : "still"; // asked once each time the view opens
      stage.dataset.motion = motion;
      dressing = Boolean(store.settings?.deck_look) && !look;
      const ready = () => {
        if (!dressing) return;
        dressing = false;
        render();
      };
      loadLooks().then(ready, ready);
      if (dressing) setTimeout(ready, LOOK_WAIT);
      load();
    },
    hide() {
      if (!open) return;
      open = madeUp = false;
      clearTimeout(timer);
      timer = null;
      passing = [];
      ctx.ws?.call("deck_close").catch(() => {});
    },
    /** The connection is back after it was lost: this window is nobody's any more, and may have missed changes. */
    again() {
      if (open) load();
    },
  };
}
