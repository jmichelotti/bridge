// What a triage offers (ON-047): a chat, in the prompt box with its folder, model and effort, and a sorting. The agent only
// offers; what happens next is a click here. How an offer stands comes from the service, as records in the triage chat's log.
//
// What stands in these boxes was written by an agent that has read texts of strangers, so all of it is put in as text.

import { store, defaultOptionsForHarness, formatWhen, showToast } from "./store.js";
import { buildReadyPromptCard } from "./markdown.js";

function make(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

/** One line of a box, hidden as long as it has nothing to say. */
function line(className, text = "") {
  const el = make("div", `offer-line-text ${className}`);
  say(el, text);
  return el;
}

function say(el, text) {
  if (el.textContent !== text) el.textContent = text;
  el.hidden = !text;
}

/** A button that waits for what it has begun. What goes wrong is said at the bottom of the window. */
function button(className, label, onClick) {
  const btn = make("button", className, label);
  btn.type = "button";
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      await onClick();
    } catch (err) {
      showToast(err?.message || "That did not work", "error");
    } finally {
      btn.disabled = false;
    }
  });
  return btn;
}

const nameOf = (task) => (task.key ? String(task.key) : `“${task.title}”`);

/** "demoapp · Opus 5.6, high · tasks 198, 209 · after 187 (same files)" */
export function offerLine(offer) {
  const model = [offer.model_label, offer.effort, offer.harness !== "claude" && `through ${offer.harness_label}`].filter(Boolean).join(", ");
  const tasks = (offer.tasks || []).map(nameOf);
  const after = String(offer.after || "").replace(/^after\s+/i, "");
  return [offer.folder_name, model, tasks.length > 0 && `${tasks.length === 1 ? "task" : "tasks"} ${tasks.join(", ")}`, after && `after ${after}`].filter(Boolean).join(" · ");
}

/** What the launch sheet is filled with. When what was offered is not there any more, the choice falls back as for any
 * other prompt, and `warning` says so: nothing starts with another model without the operator having seen it. `missing` is
 * what has to be chosen anew: "harness", "model" or "effort". */
export function sheetFor(offer, harnesses) {
  const sheet = { folder: offer.folder || "", harness: offer.harness, options: {}, text: offer.prompt, warning: "", missing: "" };
  if (!harnesses?.[offer.harness]) {
    sheet.harness = harnesses?.[store.defaultHarness] ? store.defaultHarness : Object.keys(harnesses || {})[0] || "";
    sheet.options = defaultOptionsForHarness(sheet.harness);
    sheet.warning = `${offer.harness_label} is not on this computer any more. Choose another one.`;
    sheet.missing = "harness";
    return sheet;
  }
  const wanted = { model: offer.model, ...(offer.effort ? { effort: offer.effort } : {}) };
  sheet.options = defaultOptionsForHarness(offer.harness, wanted);
  if (sheet.options.model !== offer.model) {
    sheet.options = defaultOptionsForHarness(offer.harness);
    sheet.warning = `${offer.model_label} is not offered by ${offer.harness_label} here any more. Choose another one.`;
    sheet.missing = "model";
  } else if (offer.effort && sheet.options.effort !== offer.effort) {
    sheet.warning = `${offer.model_label} has no effort “${offer.effort}” here any more. Choose another one.`;
    sheet.missing = "effort";
  }
  return sheet;
}

/** What has become of an offer's tasks since, a line each: one that is closed, and one that somebody may be at work on. */
export function sinceOffered(offer, items) {
  const known = new Map(items.map((item) => [item.id, item]));
  const lines = [];
  for (const task of offer.tasks) {
    const item = known.get(task.item_id);
    const stage = item?.outside?.stage;
    if (!item || ["done", "archived"].includes(item.status)) lines.push(`${nameOf(task)} is closed by now.`);
    else if (stage) lines.push(`${nameOf(task)} is in the column “${stage}”. A chat may be at work on it.`);
  }
  return lines;
}

/** Where a chat that is launched opens: in a pane that is empty, beside the others, or in the one in use when there are four. */
function whereToOpen() {
  const empty = store.panes.findIndex((p) => !p.session);
  return empty === -1 ? { placement: store.panes.length < 4 ? "split" : "current" } : { placement: "current", targetPaneIndex: empty };
}

/** How a box looks: what it says, and which buttons it has. `state` is the newest record about the offer, null for none. */
function boxState(offer, state) {
  const copied = state?.copied_at ? `Copied ${formatWhen(state.copied_at)}` : "";
  const box = { said: copied, note: "", launch: false, busy: false, open: null, check: false };
  const opens = () => {
    if (state.session_id && store.sessions.has(state.session_id)) box.open = state.session_id;
    else if (state.session_id) box.note = "Its chat was deleted.";
  };
  switch (state?.state || "open") {
    case "open":
      box.launch = Boolean(offer.folder);
      if (!offer.folder) box.note = `${offer.folder_name} is not on this computer.`;
      break;
    case "starting":
      Object.assign(box, { said: "Launching…", launch: true, busy: true });
      break;
    case "started":
      box.said = [`Started ${formatWhen(state.at)}`, copied].filter(Boolean).join(" · ");
      if (state.prompt_is === "unknown") box.note = "Bridge ended while it sent the prompt. Look whether it has arrived.";
      if (state.prompt_is === "none") box.note = "Its prompt has not been sent. It waits in the message box of that chat.";
      opens();
      break;
    case "finished": {
      const given = state.report_is === "sent"; // by the operator's click; a triage can also have looked at it by itself
      const seen = state.checked_at && `${given ? "Given to the triage to check" : "Looked at by the triage"} ${formatWhen(state.checked_at)}`;
      box.said = [`Finished ${formatWhen(state.at)}`, seen || copied].filter(Boolean).join(" · ");
      box.check = !given;
      box.busy = state.report_is === "sending";
      if (state.report_is === "unknown") box.note = "Bridge does not know whether the report has arrived.";
      opens();
      break;
    }
    case "replaced":
      box.said = "Replaced by a newer prompt";
      break;
    default:
      box.said = "Its tasks are closed";
  }
  return box;
}

/** The box of an offered chat, in the triage chat at the place where it was offered. */
export function buildOfferCard(rec, sessionId, ctx) {
  const offer = rec.data;
  const about = make("div", "offer-about");
  const said = line("offer-state");
  const note = line("offer-note");
  about.append(
    line("offer-facts", offerLine(offer)),
    line("offer-why", offer.why || ""),
    line("offer-checked", offer.checked ? `Checked: ${offer.checked}` : "Nobody else has checked this prompt."),
    said,
    note
  );

  let now = null;
  const el = buildReadyPromptCard(offer.prompt, "bridge-prompt", {
    about,
    onCopied: () => ctx.ws.call("offer_copied", { offer: offer.offer }).catch(() => {}),
    launch: { label: "Launch fresh session…", title: "Open the launch sheet with folder, model and effort filled in", onClick: () => ctx.openHandoffModal({ offer, sourceSessionId: sessionId, ...whereToOpen() }) },
  });
  el.classList.add("offer-card");
  el.querySelector(".md-prompt-body").classList.add("msg-assistant"); // a prompt box in an answer has the styles for Markdown from there
  const launch = el.querySelector(".md-prompt-launch-btn");
  const open = button("btn md-prompt-launch-btn", "Open chat", () => {
    const pane = store.panes.findIndex((p) => p.session === now.open);
    if (pane !== -1) ctx.focusPane(pane);
    else ctx.openSessionInNewPane(now.open);
  });
  const check = button("btn btn-primary md-prompt-launch-btn", "Have it checked", () => ctx.ws.call("offer_check", { offer: offer.offer, session: sessionId }));
  check.title = "Have this chat look at the result, and go on with the order";
  el.querySelector(".md-prompt-actions").append(open, check);

  function update(next = rec) {
    now = boxState(offer, next._state);
    el.dataset.state = next._state?.state || "open";
    say(said, now.said);
    say(note, now.note);
    launch.hidden = !now.launch;
    launch.disabled = now.busy;
    open.hidden = !now.open;
    check.hidden = !now.check;
    check.disabled = now.busy;
  }

  update();
  return { el, update };
}

/** Which of the chats that were launched from here are there, as one string: the chat draws its boxes again when it changes. */
export function offerSignature(sessionId) {
  const offers = store.logs.get(sessionId)?.offersById;
  return offers ? Array.from(offers.values(), (rec) => (store.sessions.has(rec._state?.session_id) ? 1 : 0)).join("") : "";
}

/** The box of an offered sorting: every folder with the tasks that would go there, and one button for all of it. */
export function buildSortingCard(rec, sessionId, ctx) {
  const { sorting, rows } = rec.data;
  const el = make("div", "md-prompt-card sorting-card");
  const head = make("div", "md-prompt-head");
  const badge = make("div", "md-prompt-badge-wrap");
  const dot = make("span", "md-prompt-dot");
  dot.setAttribute("aria-hidden", "true");
  badge.append(dot, make("span", "md-prompt-badge", `Sort ${rows.length} ${rows.length === 1 ? "task" : "tasks"} into folders`));
  const actions = make("div", "md-prompt-actions");
  const sort = button("btn btn-primary md-prompt-launch-btn", "Sort them", () => ctx.ws.call("sorting_apply", { session: sessionId, sorting }));
  actions.append(sort);
  head.append(badge, actions);
  el.append(head);

  const body = make("div", "sorting-rows");
  const folders = new Map();
  for (const row of rows) folders.set(row.to, [...(folders.get(row.to) || []), row]);
  for (const [folder, tasks] of folders) {
    const row = make("div", "sorting-row");
    row.append(make("span", "sorting-folder", folder ? `${folder}${tasks[0].here ? "" : " (not on this computer)"}` : "no folder"));
    row.append(make("span", "sorting-tasks", tasks.map((t) => `${t.key ? `${t.key} ` : ""}${t.title}${t.from ? ` (now in ${t.from})` : ""}`).join(" · ")));
    body.append(row);
  }
  el.append(body);
  const about = make("div", "offer-about");
  const said = line("offer-state");
  const note = line("offer-note");
  about.append(said, note);
  el.append(about);

  function update(next = rec) {
    const state = next._state;
    const left = (state?.left || []).map((key) => {
      const row = rows.find((r) => (r.key || `b-${r.item_id}`) === key);
      return row ? nameOf(row).replace(/^“|”$/g, "") : key;
    });
    say(said, state ? `Sorted ${formatWhen(state.at)}` : "");
    say(note, left.length > 0 ? `Left as they are, because somebody else has sorted or closed them since: ${left.join(", ")}` : "");
    about.hidden = !state;
    sort.hidden = Boolean(state);
  }

  update();
  return { el, update };
}

// ---- at a task in the Backlog ----

/** Whether it can be launched from here. */
const isOpen = (offer) => offer?.state.state === "open" && Boolean(offer.folder);

/** Which offers have a button at their tasks. What an offer says never changes, so their numbers are enough. */
export const openOffers = (offers) => offers.filter(isOpen).map((offer) => offer.offer).join();

/** The offers that can be launched, by the task that they are for. The list has the newest first, and that one counts. */
export const offersAt = (offers) => new Map(offers.filter(isOpen).reverse().flatMap((offer) => offer.tasks.map((task) => [task.item_id, offer])));

/** "▶ Opus 5.6, high", which opens the same sheet as the box in the triage chat. null when there is nothing to launch: a chat
 * that was launched already shows at its task as every chat does. */
export function offerButton(offer, ctx) {
  if (!isOpen(offer)) return null;
  const el = button("backlog-offer-btn", `▶ ${[offer.model_label, offer.effort].filter(Boolean).join(", ")}`, () => ctx.openHandoffModal({ offer, sourceSessionId: offer.chat, ...whereToOpen() }));
  el.title = ["Launch what the triage offers", offer.why].filter(Boolean).join(": ");
  el.addEventListener("click", (e) => e.stopPropagation()); // the row behind it opens the task
  return el;
}

// ---- the button in the head of the Backlog ----

const isTriage = (agent) => ["builtin", "library"].includes(agent?.source) && (agent.bridge_tools || []).includes("triage");

/** What a click on "Triage" does: open the newest triage chat, start one as the operator has chosen, or ask for folder, model
 * and effort first ("sheet"). null when no agent or harness is available. */
export function triageAction(sessions, settings, blueprints, harnesses) {
  const agents = (blueprints || []).filter(isTriage);
  // The operator's own version comes before the built-in one.
  const agent = agents.find((a) => a.id === "library:triage") || agents.find((a) => a.source === "library") || agents[0];
  if (!agent || !Object.keys(harnesses || {}).length) return null;
  const saved = settings?.triage || {};
  const preferred = saved.harness || agent.harness || "claude";
  const harness = [preferred, agent.harness, store.defaultHarness].find((h) => harnesses[h]) || Object.keys(harnesses)[0];
  const newest = sessions.filter((s) => !s.helper && isTriage(s.blueprint)).sort((a, b) => (b.created_at || 0) - (a.created_at || 0))[0];
  if (newest && !["stopped", "failed"].includes(newest.state)) return { open: "chat", session: newest.session_id };
  const folder = saved.folder || "";
  const { model = "", effort = "", mode = "" } = harness === preferred ? saved : {};
  const defaultMode = agent.read_only ? "plan" : harness === "claude" ? "auto" : "";
  const start = { agent, harness, folder, options: { model, effort, mode: mode || agent.mode || defaultMode } };
  const isThere = !model || defaultOptionsForHarness(harness, { model }).model === model;
  return { open: folder && harness === preferred && isThere ? "launch" : "sheet", ...start };
}

/** "Triage", and beside it a small menu: a new chat although one is open, and another folder, model or effort. */
export function initTriageButton(actions) {
  const el = make("div", "triage-button");
  const action = () => triageAction(Array.from(store.sessions.values()), store.settings, store.blueprints, store.harnesses);

  function openSheet({ agent, harness, folder, options }) {
    const onLaunched = (chosen) => {
      const { model = "", effort = "", mode = "" } = chosen.options;
      return actions.saveSettings({ triage: { harness: chosen.harness, folder: chosen.folder, model, effort, mode } });
    };
    actions.openBlueprintLaunch(agent, { harness, folder, options, onLaunched, ...whereToOpen() });
  }

  async function launch({ agent, harness, folder, options }) {
    const given = Object.fromEntries(Object.entries(options).filter(([, value]) => value));
    await actions.launchBlueprint({ blueprint_id: agent.id, folder, harness, options: given, auto_send: true }, whereToOpen());
  }

  async function run(what) {
    if (what?.open === "chat") actions.openSessionInFocusedPane(what.session);
    else if (what?.open === "launch") await launch(what);
    else if (what) openSheet(what);
  }

  /** What there would be to do if no triage chat were open. */
  const anew = () => triageAction([], store.settings, store.blueprints, store.harnesses);
  const main = button("btn triage-main", "Triage", () => run(action()));
  const arrow = button("btn triage-arrow", "▾", () => show(menu.hidden));
  arrow.setAttribute("aria-label", "More ways to start a triage");
  arrow.setAttribute("aria-haspopup", "menu");
  const menu = make("div", "triage-menu");
  menu.setAttribute("role", "menu");
  menu.append(
    button("row-menu-item", "New triage chat", () => (show(false), run(anew()))),
    button("row-menu-item", "Folder, harness, model and effort…", () => (show(false), openSheet(anew())))
  );
  el.append(main, arrow, menu);

  function show(on) {
    menu.hidden = !on;
    arrow.setAttribute("aria-expanded", String(on));
  }

  document.addEventListener("click", (e) => {
    if (!menu.hidden && !el.contains(e.target)) show(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") show(false);
  });

  function update() {
    const what = action();
    el.hidden = !what;
    main.title = what?.open === "chat" ? "Open the triage chat" : "Start a chat that goes through your open tasks with you";
  }

  show(false);
  update();
  return { el, update };
}
