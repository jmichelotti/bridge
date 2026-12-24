// Helpers: another model that answers a question from a chat (ON-039). The hand-over is a card in the chat that asked;
// Bridge's own words and the helper's are never in the same element.

import { store, formatElapsed, formatModelLabel, showToast } from "./store.js";
import { renderMarkdown } from "./markdown.js";

const QUIET_MS = 5 * 60 * 1000;
const STOPPED_BY_OPERATOR = "The operator stopped this helper.";
const LEAD_NAMES = { claude: "Claude", codex: "Codex", opencode: "opencode", vibe: "Vibe", agy: "Antigravity" };

function make(tag, className, text) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text !== undefined) el.textContent = text;
  return el;
}

function count(n, one, many) {
  return `${n} ${n === 1 ? one : many}`;
}

function kilo(chars) {
  return `${Number(chars || 0).toLocaleString("en-US")} characters`;
}

/** The helpers of a chat, newest first. */
export function helpersOf(sessionId) {
  return Array.from(store.sessions.values())
    .filter((s) => s.helper && s.helper.lead === sessionId)
    .sort((a, b) => (b.created_at || 0) - (a.created_at || 0));
}

/** Those that have not answered yet. */
export function openHelpersOf(sessionId) {
  return helpersOf(sessionId).filter((s) => s.helper.open && s.state !== "stopped" && s.state !== "failed");
}

/** A helper's name: the operator's own name for the model, or else the one Bridge gave it when it was asked, without remarks like "(Mistral Hosted)". */
export function helperName(summary) {
  const alias = formatModelLabel(summary.harness, summary.model, { settings: store.settings });
  if (alias && alias !== summary.model) return alias;
  const label = summary.helper?.label || formatModelLabel(summary.harness, summary.model) || summary.title || "";
  return label.replace(/(\S)\s*\([^)]*\)\s*$/, "$1");
}

/** "Waiting for GLM 5.3", for a chat that waits for its helpers; "" for any other. */
export function waitingLabel(summary) {
  if (!summary || summary.state !== "working") return "";
  const open = openHelpersOf(summary.session_id);
  if (open.length === 0) return "";
  if (open.length > 1) return `Waiting for ${open.length} helpers`;
  return `Waiting for ${helperName(open[0])}`;
}

function briefEl(task) {
  const details = make("details", "helper-brief");
  details.appendChild(make("summary", "", "Brief"));
  details.appendChild(make("div", "helper-brief-text", String(task || "")));
  return details;
}

/** What Bridge's own card asks: may this model be asked this? */
export function buildHandOver(raw, leadHarness) {
  const wrap = make("div", "handover");
  const line = make("div", "handover-line", `${LEAD_NAMES[leadHarness] || "This chat"} wants to ask `);
  line.appendChild(make("strong", "", String(raw.model_label || raw.model || "a model")));
  const effort = raw.effort ? ` (${raw.effort})` : "";
  line.appendChild(document.createTextNode(`${effort} through ${raw.harness_label || raw.harness}`));
  wrap.appendChild(line);
  wrap.appendChild(briefEl(raw.task));

  let may =
    raw.look_in === "web"
      ? "It can search the web. It sees only this brief."
      : "It can read the files in this folder. What it reads goes to that service.";
  if (raw.diff) may += ` It also gets your changes (git diff ${raw.diff.range}, ${kilo(raw.diff.chars)}).`;
  wrap.appendChild(make("div", "handover-may", may));
  return wrap;
}

function seenText(report) {
  const seen = report.seen || {};
  const parts = [count(seen.files || 0, "file read", "files read"), count(seen.searches || 0, "search", "searches")];
  if (typeof report.seconds === "number") parts.push(formatElapsed(report.seconds));
  if (typeof seen.dollars === "number") {
    const cost = `$${seen.dollars.toFixed(seen.dollars < 0.01 ? 4 : 2)}`;
    parts.push(seen.dollars_source === "subscription" ? `${cost} of plan use` : cost);
  } else {
    parts.push("cost unknown");
  }
  return parts.join(" · ");
}

function outcomeText(report) {
  if (report.outcome === "done") return "Answered";
  if (report.outcome === "failed") return "Failed";
  if (report.reason === STOPPED_BY_OPERATOR) return "You stopped it";
  return "Stopped";
}

/** The card for one question. `update` redraws what can change; `dispose` ends its clock. */
export function buildHelperCard(rec, sessionId, ctx, index = 0) {
  const call = rec.data || {};
  const el = make("article", "helper-card");
  el.dataset.index = String(index);
  el.dataset.question = String(call.question || "");

  const head = make("div", "helper-head");
  const mark = make("span", `helper-mark ${call.harness || ""}`);
  mark.setAttribute("aria-hidden", "true");
  head.appendChild(mark);
  head.appendChild(make("span", "helper-name", String(call.model_label || call.model || "Helper")));
  const meta = [call.effort, `through ${call.harness_label || call.harness}`, call.look_in === "web" ? "searches the web" : "reads this folder"];
  if (call.diff) meta.push(`gets git diff ${call.diff.range}`);
  head.appendChild(make("span", "helper-meta", meta.filter(Boolean).join(" · ")));
  const stateEl = make("span", "helper-state");
  head.appendChild(stateEl);
  el.appendChild(head);

  const why = call.allowed_by === "words" ? `Allowed because you wrote: “${call.sentence || ""}”` : "You allowed it";
  el.appendChild(make("div", "helper-allowed", why));
  el.appendChild(briefEl(call.task));

  const nowEl = make("div", "helper-now");
  el.appendChild(nowEl);
  const reportEl = make("div", "helper-report");
  reportEl.hidden = true;
  el.appendChild(reportEl);
  const seenEl = make("div", "helper-seen");
  seenEl.hidden = true;
  el.appendChild(seenEl);

  const actions = make("div", "helper-actions");
  function button(label, className, title, onClick) {
    const btn = make("button", `btn btn-small ${className}`, label);
    btn.type = "button";
    btn.title = title;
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
    actions.appendChild(btn);
    return btn;
  }
  const openBtn = button("Open", "helper-open", "Show this helper's chat beside this one", () => {
    const pane = store.panes.findIndex((p) => p.session === call.helper_id);
    if (pane !== -1) ctx.focusPane(pane);
    else ctx.openSessionInNewPane(call.helper_id);
  });
  const stopBtn = button("Stop", "helper-stop", "Stop this helper", () => ctx.ws.call("stop", { session: call.helper_id }));
  const askBtn = button("Ask me first", "helper-ask-first", "Take the permission back: Bridge asks you before this model is asked again", () =>
    ctx.ws.call("helper_ask_first", { session: sessionId, harness: call.harness, model: call.model })
  );
  el.appendChild(actions);

  let drawn = null; // the report that is on the card
  let timer = null;

  function drawClock() {
    const helper = store.sessions.get(call.helper_id);
    const activity = store.activities.get(call.helper_id);
    const since = Date.now() - rec.ts * 1000;
    stateEl.textContent = `Working ${formatElapsed(since / 1000)}`;
    const quiet = Date.now() - Math.max(activity?.receivedAt || 0, rec.ts * 1000);
    if (quiet > QUIET_MS) nowEl.textContent = `quiet for ${Math.floor(quiet / 60000)} min`;
    else if (!helper || helper.state === "starting") nowEl.textContent = "starting";
    else nowEl.textContent = String(activity?.description || "working");
  }

  function dispose() {
    clearInterval(timer);
    timer = null;
  }

  function update(next = rec) {
    const report = next._report || null;
    const helper = store.sessions.get(call.helper_id);
    openBtn.hidden = !helper;
    stopBtn.hidden = Boolean(report);
    const log = store.logs.get(sessionId);
    askBtn.hidden = Boolean(log?.askFirst?.has(`${call.harness}:${call.model}`));
    el.dataset.state = report ? report.outcome : "working";
    if (!report) {
      drawClock();
      if (timer === null) {
        timer = setInterval(drawClock, 1000);
        if (typeof timer?.unref === "function") timer.unref();
      }
      return;
    }
    dispose();
    if (drawn === report) return;
    drawn = report;
    nowEl.hidden = true;
    stateEl.textContent = outcomeText(report);
    reportEl.textContent = "";
    if (report.text) {
      reportEl.appendChild(renderMarkdown(String(report.text), {}));
      if (report.cut) {
        const cut = report.outcome === "done" ? "Bridge cut the report here." : "It took too long. This is what it had written so far.";
        reportEl.appendChild(make("div", "helper-note", cut));
      }
    } else if (report.outcome === "done") {
      reportEl.appendChild(make("div", "helper-note", "The helper wrote no report."));
    } else if (report.reason && report.reason !== STOPPED_BY_OPERATOR) {
      reportEl.appendChild(make("div", "helper-note", String(report.reason)));
    }
    reportEl.hidden = !reportEl.firstChild;
    seenEl.textContent = report.seen ? seenText(report) : "";
    seenEl.hidden = !report.seen;
  }

  update(rec);
  return { el, update, dispose };
}

/** What a chat's helpers are doing, as one string: the chat redraws their cards when it changes. */
export function helperSignature(sessionId) {
  return openHelpersOf(sessionId)
    .map((s) => `${s.session_id}:${s.state}:${store.activities.get(s.session_id)?.description || ""}`)
    .join("|");
}

/** The head of a message another chat wrote, and what comes after its first block, folded. */
export function leadMessageParts(summary, blocks) {
  const lead = store.sessions.get(summary?.helper?.lead);
  const from = make("div", "msg-from", `From ${lead?.title || "another chat"}`);
  const rest = blocks.slice(1).map((b) => {
    const text = String(b.text || "");
    const cut = text.indexOf("\n");
    const details = make("details", "msg-more");
    details.appendChild(make("summary", "", `${cut === -1 ? text : text.slice(0, cut)} ${kilo(text.length - cut - 2)}`));
    details.appendChild(make("pre", "msg-more-text", cut === -1 ? "" : text.slice(cut + 1).trimStart()));
    return details;
  });
  return { from, rest };
}
