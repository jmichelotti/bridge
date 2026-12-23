// The Deck (ON-039): everybody who is at work in Bridge, folder by folder, and what they hand each other.
//
// The list comes from bridge/deck.py: all of it when the view opens, then numbered changes. Names, states, counts and
// messages are page elements; the picture behind them says the same once more and nothing else.

import { folderName, normalizeFolderKey, showToast, store } from "./store.js";
import { layoutDeck } from "./decklayout.js";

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
  return new Date(ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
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
  let layout = null;
  const jumped = new Map(); // state -> the agent its count last led to

  el.textContent = "";
  el.classList.add("deck");
  const head = make("header", "deck-head");
  head.appendChild(make("h1", "deck-title", "Deck"));
  const counts = make("div", "deck-counts");
  head.appendChild(counts);
  const body = make("div", "deck-body");
  const stage = make("div", "deck-stage");
  const areas = make("div", "deck-areas");
  const seats = make("div", "deck-seats");
  const strip = make("div", "deck-strip");
  strip.hidden = true;
  const empty = make("p", "deck-empty", "No chat is running. Start one, and it takes a seat here.");
  empty.hidden = true;
  stage.append(areas, seats, strip, empty);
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
    }
    for (const a of msg.agents || []) agents.set(a.id, a);
    for (const id of msg.gone || []) agents.delete(id);
    messages = [...messages, ...(msg.messages || [])].slice(-KEEP_MESSAGES);
    seq = msg.seq;
  }

  async function load() {
    if (asking) return;
    early = [];
    const mine = (asking = ctx.ws.call("deck_open"));
    try {
      const all = await mine;
      if (!open) return;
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

  function frame(msg) {
    if (!open) return;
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
    layout = layoutDeck({ agents: all, folders: foldersOf(agents.values()), width: stage.clientWidth, height: stage.clientHeight });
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
      px(label.style, "left", p.x + 12);
      px(label.style, "top", p.y + 6);
      px(label.style, "width", p.w - 24);
    });

    keep(seats, layout.seats.keys(), "deck-seat", (btn, id) => {
      const s = layout.seats.get(id);
      px(btn.style, "left", s.x - s.w / 2);
      px(btn.style, "top", s.top);
      px(btn.style, "width", s.w);
      px(btn.style, "height", s.bottom - s.top);
    });
    keep(strip, layout.strip, "deck-chip");
    strip.hidden = layout.strip.length === 0;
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
    if (!open || el.hidden) return;
    renderStage();
    renderCounts();
    renderMessages();
  }

  const watch = new ResizeObserver(() => {
    if (open && layout && (layout.width !== Math.max(200, stage.clientWidth) || layout.height !== Math.max(160, stage.clientHeight))) render();
  });
  watch.observe(stage);

  return {
    frame,
    agents: () => Array.from(agents.values()),
    /** Show this list and nothing else, for pictures and measurements (docs/spikes/deck/). */
    demo(all) {
      open = true;
      asking = Promise.resolve();
      apply(all);
      render();
    },
    /** The view is on the screen. Called on every render of the page, so it does something only the first time. */
    show() {
      if (open) return;
      open = true;
      el.dataset.ready = "false";
      load();
    },
    hide() {
      if (!open) return;
      open = false;
      ctx.ws?.call("deck_close").catch(() => {});
    },
    /** The connection is back after it was lost: this window is nobody's any more, and may have missed changes. */
    again() {
      if (open) load();
    },
  };
}
