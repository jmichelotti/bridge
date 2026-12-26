// Newer versions of Bridge (ON-044): the bar above the panes that offers one, and the section "Computers" in Settings.

import { formatWhen, store } from "./store.js";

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

// The line below the switch in Settings.
export function lookLine(state, on, now = new Date()) {
  if (!on) return "";
  return state ? `${state.said} (as of ${formatWhen(state.at, now)})` : "Bridge has not looked yet.";
}

export function initComputers(actions) {
  const bar = document.getElementById("update-bar");
  const text = document.getElementById("update-bar-text");
  const news = document.getElementById("btn-update-news");
  const buttons = document.getElementById("update-bar-buttons");
  const titles = document.getElementById("update-bar-titles");
  const look = document.getElementById("set-look-for-updates");
  const said = document.getElementById("set-updates-said");

  let state = null;
  let later = "";
  let asking = null; // { what: "install" or "restart", working, lost }
  let agreed = null; // what the operator has said yes to, as in `asking`
  let mine = false; // this window has asked for the version, so it restarts Bridge when that is there
  let open = false; // the list of what is new

  function render() {
    const shown = barOf(state, { later, asking });
    bar.hidden = shown === null;
    said.textContent = lookLine(state, Boolean(store.settings.look_for_updates));
    said.hidden = said.textContent === "";
    if (shown === null) return;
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

  // What a restart would cost by now, beyond what the operator has agreed to; null when nothing.
  function cost() {
    const working = [...store.sessions.values()].filter((s) => ["starting", "working", "waiting"].includes(s.state)).length;
    const held = actions.wouldLose();
    const lost = held && !held.passing ? held.what : null; // the rest is over by itself: Bridge keeps what is typed into a message box
    const isNew = (working > 0 && !agreed?.working) || (lost && lost !== agreed?.lost);
    return isNew ? { working, lost } : null;
  }

  async function go(what) {
    asking = cost();
    if (asking) {
      asking.what = what;
      return render();
    }
    try {
      if (what === "install") mine = true;
      const op = what === "install" ? "install_update" : "restart";
      const res = await actions.ws.call(op, { ...(what === "install" ? { sha: state.sha } : {}), anyway: Boolean(agreed?.working) });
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
      render();
    },
    patch: () => ({ look_for_updates: look.checked }),
  };
}
