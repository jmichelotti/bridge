// Newer versions of Bridge, and the usage of another computer (ON-044): the bar above the panes, the section "Computers"
// in Settings, and the words that say what belongs to which computer.

import { formatDollars, formatWhen, store } from "./store.js";

const UPDATE = ["install", "Update and restart"];
const LATER = ["later", "Later"];

function whatARestartCosts({ working = 0, lost = null }) {
  const parts = [];
  if (working === 1) parts.push("1 chat is at work. A restart stops it, and you can go on with it afterwards.");
  if (working > 1) parts.push(`${working} chats are at work. A restart stops them, and you can go on with them afterwards.`);
  if (lost) parts.push(`${working > 0 ? "It would also" : "A restart would"} lose ${lost}.`);
  return parts.join(" ");
}

// What the bar shows, or null when there is nothing to say. `later` is the version that was put off, and `asking` what a
// restart would cost, until that is answered.
export function barOf(state, { later = "", asking = null } = {}) {
  if (asking) return { text: whatARestartCosts(asking), titles: [], buttons: [["anyway", "Restart anyway"], ["not-now", "Not now"]], busy: false };
  const of = (buttons, busy = false) => ({ text: state.said, titles: state.titles || [], buttons, busy });
  if (!state || (later && later === (state.sha || state.kind))) return null;
  if (state.kind === "ready") return of([UPDATE, LATER]);
  if (state.kind === "installing") return of([UPDATE, LATER], true);
  if (state.kind === "failed") return of([["install", "Try again"], LATER]);
  if (state.kind === "installed") return of([["restart", "Restart now"], LATER]);
  return null;
}

// What a restart would cost by now, beyond what the operator has agreed to; null when nothing. `held` is what the window holds
// (losable.js). What is typed into a message box is not lost: Bridge keeps it.
export function restartCosts(chats, held, agreed) {
  const working = chats.filter((chat) => chat.at_work).length;
  const lost = held && !held.passing ? held.what : null;
  const more = working > (agreed?.working || 0) || (lost && lost !== agreed?.lost);
  return more ? { working, lost } : null;
}

// The line below the switch in Settings.
export function lookLine(state, on, now = new Date()) {
  if (!on) return "";
  return state ? `${state.said} (as of ${formatWhen(state.at, now)})` : "Bridge has not looked yet.";
}

// ---- two computers ----

// "this computer $12.40 · tower $3.10 (as of 14:05)". `pick` gives a computer's total, null when it has none of this month
// or day, and `note` more about this computer's part. Empty when there is only one computer.
export function partsOf(computers, pick, { field = "dollars", note = "", now = new Date() } = {}) {
  if (!computers || computers.length < 2) return "";
  return computers
    .map((c) => {
      const total = pick(c);
      const amount = total === null ? null : total[field] ?? (total.unknown_turns > 0 ? null : 0);
      const shown = amount === null ? "—" : formatDollars(amount);
      return c.id === null ? `this computer ${shown}${note}` : `${c.name} ${shown} (as of ${formatWhen(c.at, now)})`;
    })
    .join(" · ");
}

const NOTHING = { unknown_turns: 0 };

export function monthOf(harness) {
  // Another computer without any month has told nothing since the last one.
  return (c) => {
    const month = c.month_by_harness[harness]; // null when that one is not known
    return month !== undefined ? month : c.id === null || Object.keys(c.month_by_harness).length > 0 ? NOTHING : null;
  };
}

export function todayByComputer(summary, now = new Date()) {
  return partsOf(summary?.computers, (c) => c.today, { now });
}

// The line below the address in Settings.
export function swapLine(swap, computers = [], now = new Date()) {
  if (swap?.kind === "ok" || swap?.kind === "failed") return `${swap.said} (as of ${formatWhen(swap.at, now)})`;
  const [asks] = computers.filter((c) => c.id !== null); // this computer has no address, but another one has its
  return asks ? `Counted together with ${asks.name}, which asks this computer. (as of ${formatWhen(asks.at, now)})` : "";
}

export function initComputers(actions) {
  const bar = document.getElementById("update-bar");
  const text = document.getElementById("update-bar-text");
  const news = document.getElementById("btn-update-news");
  const buttons = document.getElementById("update-bar-buttons");
  const titles = document.getElementById("update-bar-titles");
  const look = document.getElementById("set-look-for-updates");
  const said = document.getElementById("set-updates-said");
  const address = document.getElementById("set-other-computer");
  const swapped = document.getElementById("set-swap-said");

  let state = null;
  let later = "";
  let asking = null; // { what: "install" or "restart", working, lost }
  let agreed = null; // what the operator has said yes to, as in `asking`
  let mine = false; // this window has asked for the version, so it restarts Bridge when that is there
  let open = false; // the list of what is new
  let drawn = ""; // what the bar shows: the page is drawn anew all the time, and a button that is replaced under the mouse takes no click

  function render() {
    const shown = barOf(state, { later, asking });
    bar.hidden = shown === null;
    said.textContent = lookLine(state, Boolean(store.settings.look_for_updates));
    said.hidden = said.textContent === "";
    swapped.textContent = swapLine(store.usageSummary.swap, store.usageSummary.computers);
    swapped.hidden = swapped.textContent === "";
    const now = JSON.stringify([shown, open]);
    if (shown === null || now === drawn) return;
    drawn = now;
    text.textContent = shown.text;
    news.hidden = shown.titles.length === 0;
    news.setAttribute("aria-expanded", String(open));
    titles.hidden = !open || shown.titles.length === 0;
    titles.replaceChildren(...shown.titles.map((title) => Object.assign(document.createElement("li"), { textContent: title })));
    buttons.replaceChildren(
      ...shown.buttons.map(([name, label], n) => {
        const button = Object.assign(document.createElement("button"), { type: "button", textContent: label, disabled: shown.busy });
        button.className = n === 0 ? "btn btn-primary" : "btn";
        button.dataset.do = name;
        return button;
      })
    );
  }

  function failed(err) {
    state = { ...state, kind: state?.kind === "installed" ? "installed" : "failed", said: err?.message || String(err) };
    render();
  }

  async function go(what) {
    asking = restartCosts([...store.sessions.values()], actions.wouldLose(), agreed);
    if (asking) {
      asking.what = what;
      return render();
    }
    try {
      if (what === "install") mine = true;
      const op = what === "install" ? "install_update" : "restart";
      const res = await actions.ws.call(op, { ...(what === "install" ? { sha: state.sha } : {}), anyway: agreed?.working || 0 });
      if (res?.working) asking = { what, working: res.working, lost: null }; // one has begun in this moment
      else if (what === "restart") state = { ...state, said: "Bridge opens again in a moment." };
      render();
    } catch (err) {
      failed(err);
    }
  }

  buttons.addEventListener("click", (e) => {
    const what = e.target.closest("button")?.dataset.do;
    if (what === "later") {
      later = state?.sha || state?.kind || "";
      render();
    } else if (what === "not-now") {
      asking = null;
      mine = false;
      render();
    } else if (what === "anyway") {
      agreed = { working: asking.working, lost: asking.lost };
      go(asking.what);
    } else if (what) {
      agreed = null;
      go(what);
    }
  });
  news.addEventListener("click", () => {
    open = !open;
    render();
  });

  render();
  return {
    render,
    // A frame of the service, or its answer to `update_state`.
    frame(msg) {
      const before = state?.kind;
      state = msg?.state || null;
      if (state === null) asking = null;
      if (state?.kind === "installed" && before !== "installed" && mine) go("restart");
      else render();
    },
    // The section in Settings: what it shows when the dialog opens, and what is saved.
    fill(settings) {
      look.checked = Boolean(settings.look_for_updates);
      address.value = settings.other_computer || "";
      render();
    },
    patch: () => ({ look_for_updates: look.checked, other_computer: address.value.trim() }),
  };
}
