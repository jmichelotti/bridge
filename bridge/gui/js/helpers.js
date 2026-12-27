// Helpers: another model that answers a question from a chat, or does a piece of its work (ON-039). The hand-over is a card
// in the chat that asked; Bridge's own words and the helper's are never in the same element.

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

/** Those that have not reported yet. One that works may be idle between two rounds, or stopped while Bridge looks at what it changed. */
export function openHelpersOf(sessionId) {
  return helpersOf(sessionId).filter((s) => s.helper.open);
}

/** A helper's name: the operator's own name for the model, or else the one Bridge gave it when it was asked, without remarks like "(Mistral Hosted)". */
export function helperName(summary) {
  const alias = formatModelLabel(summary.harness, summary.model, { settings: store.settings });
  if (alias && alias !== summary.model) return alias;
  const label = summary.helper?.label || formatModelLabel(summary.harness, summary.model) || summary.title || "";
  return label.replace(/(\S)\s*\([^)]*\)\s*$/, "$1");
}

/** "Waiting for GLM 5.3": in the middle of a turn a chat waits for its questions, and with nothing to do for the work it has handed over. "" when it waits for nobody. */
export function waitingLabel(summary) {
  const idle = summary?.state === "idle";
  if (!idle && summary?.state !== "working") return "";
  const open = openHelpersOf(summary.session_id).filter((s) => !s.helper.reviews && (s.helper.kind === "work") === idle);
  if (open.length > 1) return `Waiting for ${open.length} helpers`;
  if (open.length === 1) return `Waiting for ${helperName(open[0])}`;
  return idle && summary.work_out ? "Waiting for its helper" : "";
}

/** Something folded, with its text as it is. */
function foldedText(className, title, text) {
  const details = make("details", className);
  details.appendChild(make("summary", "", title));
  details.appendChild(make("div", "helper-brief-text", String(text || "")));
  return details;
}

/** "Done when this passes: pytest -q", or nothing. */
function checkEl(check) {
  if (!check) return null;
  const line = make("div", "helper-check", "Done when this passes: ");
  line.appendChild(make("code", "", String(check)));
  return line;
}

const MAY = {
  web: "It can search the web. It sees only this brief.",
  folder: "It can read the files in this folder. What it reads goes to that service.",
  work: "It can edit files and run commands in this folder, but not commit, push, install packages or use the web. What it reads goes to that service.",
};

/** What Bridge's own card asks: may this model be asked this, or do this? */
export function buildHandOver(raw, leadHarness) {
  const wrap = make("div", "handover");
  const wants = raw.for_chat ? "wants" : raw.look_in === "work" ? "wants to give work to" : "wants to ask";
  const line = make("div", "handover-line", `${LEAD_NAMES[leadHarness] || "This chat"} ${wants} `);
  line.appendChild(make("strong", "", String(raw.model_label || raw.model || "a model")));
  const effort = raw.effort ? ` (${raw.effort})` : "";
  const what = raw.for_chat ? " to do the coding work in this chat" : "";
  line.appendChild(document.createTextNode(`${effort} through ${raw.harness_label || raw.harness}${what}`));
  wrap.appendChild(line);
  if (!raw.for_chat) wrap.appendChild(foldedText("helper-brief", "Brief", raw.task));

  let may = MAY[raw.look_in] || MAY.folder;
  if (raw.diff) may += ` It also gets your changes (git diff ${raw.diff.range}, ${kilo(raw.diff.chars)}).`;
  wrap.appendChild(make("div", "handover-may", may));
  const check = checkEl(raw.check);
  if (check) wrap.appendChild(check);
  if (raw.reviewer) {
    const second = make("div", "handover-may");
    second.appendChild(make("strong", "", String(raw.reviewer.model_label || raw.reviewer.model)));
    const how = raw.reviewer.effort ? ` (${raw.reviewer.effort})` : "";
    second.appendChild(document.createTextNode(`${how} reads the changes first and sends its points back.`));
    wrap.appendChild(second);
  }
  return wrap;
}

/** "6 files changed (+210 -8)", and whether the command that proves the work passed. */
function workParts(call, report) {
  const parts = [];
  if (Array.isArray(report.files)) {
    const sum = (at) => report.files.reduce((n, file) => n + (Number(file[at]) || 0), 0);
    parts.push(report.files.length ? `${count(report.files.length, "file", "files")} changed (+${sum(1)} -${sum(2)})` : "no file changed");
  }
  const check = !call.check ? "no check" : { passed: "check passed", failed: "check failed" }[report.check] || "check not reached";
  parts.push(check);
  if (report.review?.state === "done") parts.push(`reviewed by ${report.review.model_label}`);
  parts.push(count(report.seen?.commands || 0, "command", "commands"));
  return parts;
}

function seenText(call, report) {
  const seen = report.seen || {};
  const parts = call.kind === "work" ? workParts(call, report) : [count(seen.files || 0, "file read", "files read"), count(seen.searches || 0, "search", "searches")];
  if (typeof report.seconds === "number") parts.push(formatElapsed(report.seconds));
  if (typeof seen.dollars === "number") {
    const cost = `$${seen.dollars.toFixed(seen.dollars < 0.01 ? 4 : 2)}`;
    parts.push(seen.dollars_source === "subscription" ? `${cost} of plan use` : cost);
  } else {
    parts.push("cost unknown");
  }
  return parts.join(" · ");
}

/** The files a helper changed, folded, and what else there is to know about its work. */
function workDetails(report) {
  const parts = [];
  const quoted = (names) => names.map((name) => `“${name}”`).join(", ");
  if (report.files?.length) {
    const details = make("details", "helper-files");
    details.appendChild(make("summary", "", "Files"));
    const list = make("div", "helper-brief-text");
    for (const [path, added, removed] of report.files) {
      const row = make("div", "helper-file");
      row.appendChild(make("span", "helper-file-name", String(path)));
      row.appendChild(make("span", "helper-file-added", `+${added}`));
      row.appendChild(make("span", "helper-file-removed", `-${removed}`));
      list.appendChild(row);
    }
    details.appendChild(list);
    parts.push(details);
  }
  const review = report.review;
  if (review && review.state !== "done") parts.push(make("div", "helper-note", `${review.model_label} did not review the changes: ${review.reason || "it ended without saying why."}`));
  if (report.not_recorded) parts.push(make("div", "helper-note", `Bridge could not record what changed: ${report.not_recorded}`));
  if (report.left_out?.length) parts.push(make("div", "helper-note", `Not recorded: ${report.left_out.join(", ")}`));
  if (report.meanwhile?.length) parts.push(make("div", "helper-note", `Also at work here meanwhile: ${quoted(report.meanwhile)}`));
  if (report.seen?.refused?.length) {
    const line = make("div", "helper-note", "Refused: ");
    report.seen.refused.forEach(([command, why], n) => {
      if (n > 0) line.appendChild(document.createTextNode(", "));
      line.appendChild(make("code", "", String(command)));
      line.appendChild(document.createTextNode(` (${why})`));
    });
    parts.push(line);
  }
  return parts;
}

function outcomeText(call, report) {
  if (report.outcome === "done" && call.kind === "work") return report.check === "failed" ? "Check failed" : "Done";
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
  const isWork = call.kind === "work";
  const where = isWork ? "works in this folder" : call.look_in === "web" ? "searches the web" : "reads this folder";
  const meta = [call.effort, `through ${call.harness_label || call.harness}`, where];
  if (call.diff) meta.push(`gets git diff ${call.diff.range}`);
  head.appendChild(make("span", "helper-meta", meta.filter(Boolean).join(" · ")));
  const stateEl = make("span", "helper-state");
  head.appendChild(stateEl);
  el.appendChild(head);

  const why = {
    words: `Allowed because you wrote: “${call.sentence || ""}”`,
    setting: "Allowed by your setting for new chats",
  }[call.allowed_by];
  el.appendChild(make("div", "helper-allowed", why || "You allowed it"));
  const brief = foldedText("helper-brief", "Brief", call.task);
  const check = checkEl(call.check);
  if (check) brief.appendChild(check);
  el.appendChild(brief);

  const nowEl = make("div", "helper-now");
  el.appendChild(nowEl);
  const reportEl = make("div", "helper-report");
  reportEl.hidden = true;
  el.appendChild(reportEl);
  const seenEl = make("div", "helper-seen");
  seenEl.hidden = true;
  el.appendChild(seenEl);
  const detailsEl = make("div", "helper-details");
  detailsEl.hidden = true;
  el.appendChild(detailsEl);
  const heldEl = make("div", "helper-note helper-held", `${LEAD_NAMES[store.sessions.get(sessionId)?.harness] || "This chat"} gets this with your next message, or after it when that is a command.`);
  heldEl.hidden = true;
  el.appendChild(heldEl);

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
  const again = isWork ? "this model gets work again" : "this model is asked again";
  const askBtn = button("Ask me first", "helper-ask-first", `Take the permission back: Bridge asks you before ${again}`, () =>
    ctx.ws.call("helper_ask_first", { session: sessionId, harness: call.harness, model: call.model })
  );
  el.appendChild(actions);

  let drawn = null; // the report that is on the card
  let reviewing = null; // the second model that reads the changes just now
  let timer = null;

  function drawClock() {
    const helper = store.sessions.get(call.helper_id);
    const activity = store.activities.get(call.helper_id);
    const since = Date.now() - rec.ts * 1000;
    stateEl.textContent = `Working ${formatElapsed(since / 1000)}`;
    const quiet = Date.now() - Math.max(activity?.receivedAt || 0, rec.ts * 1000);
    if (reviewing) nowEl.textContent = `${reviewing} reviews the changes`;
    else if (quiet > QUIET_MS) nowEl.textContent = `quiet for ${Math.floor(quiet / 60000)} min`;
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
    const model = `${call.harness}:${call.model}`;
    askBtn.hidden = Boolean(log?.askFirst?.has(model) || (isWork && log?.askFirst?.has(`${model}:work`)));
    el.dataset.state = !report ? "working" : isWork && report.check === "failed" ? "failed" : report.outcome;
    heldEl.hidden = !report || !store.sessions.get(sessionId)?.held_reports?.includes(call.question);
    reviewing = next._review?.state === "reading" ? next._review.model_label : null;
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
    stateEl.textContent = outcomeText(call, report);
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
    seenEl.textContent = report.seen ? seenText(call, report) : "";
    seenEl.hidden = !report.seen;
    detailsEl.textContent = "";
    if (!isWork) return;
    for (const part of workDetails(report)) detailsEl.appendChild(part);
    if (next._review?.text) {
      const points = make("details", "helper-files");
      points.appendChild(make("summary", "", `What ${next._review.model_label} found`));
      const text = make("div", "helper-report");
      text.appendChild(renderMarkdown(String(next._review.text), {}));
      points.appendChild(text);
      detailsEl.appendChild(points);
    }
    detailsEl.hidden = !detailsEl.firstChild;
  }

  update(rec);
  return { el, update, dispose };
}

/** What a chat's helpers are doing and which reports wait, as one string: the chat redraws their cards when it changes. */
export function helperSignature(sessionId) {
  const open = openHelpersOf(sessionId).map((s) => `${s.session_id}:${s.state}:${store.activities.get(s.session_id)?.description || ""}`);
  return [...open, ...(store.sessions.get(sessionId)?.held_reports || [])].join("|");
}

/** Whose report it is when it is one about an offered chat that has finished (bridge/triage.py). Its first line has the title in quotation marks. */
function finishedChat(text) {
  const named = String(text || "").match(/^\[Bridge\] The chat ("(?:[^"\\]|\\.)*") has finished /);
  if (named) return JSON.parse(named[1]);
  if (/^\[Bridge\] A chat that was deleted since /.test(text)) return "a chat that was deleted since";
  return /^\[Bridge\] The tasks? of an offered prompt /.test(text) ? "a chat that Bridge does not know" : "";
}

/** One line for each report that came with a message, "Report from GLM 5.3 · 9 min", which unfolds to what the chat was told. */
export function reportLines(data, log) {
  const numbers = Array.isArray(data?.reports) ? data.reports : [];
  if (numbers.length === 0) return [];
  const texts = data.origin === "report" ? (data.blocks || []).map((b) => b.text) : (data.preface || []).slice(-numbers.length);
  return numbers.map((number, n) => {
    const entry = log?.helpersById?.get(String(number));
    const seconds = entry?._report?.seconds;
    const took = typeof seconds === "number" ? ` · ${formatElapsed(seconds)}` : "";
    const details = make("details", "msg-more msg-report");
    details.appendChild(make("summary", "", `Report from ${entry?.data?.model_label || finishedChat(texts[n]) || "a helper"}${took}`));
    details.appendChild(make("pre", "msg-more-text", String(texts[n] || "")));
    return details;
  });
}

/** Who does a chat's coding work, for its header: "Coding work goes to DeepSeek V4.1 Flash, high, reviewed by GLM-5.3". */
export function workerLine(worker, inAuto) {
  const line = make("span", "pane-worker-text", "Coding work goes to ");
  line.appendChild(make("strong", "", String(worker.model_label || worker.model)));
  if (worker.effort) line.appendChild(document.createTextNode(`, ${worker.effort}`));
  if (worker.reviewer) {
    line.appendChild(document.createTextNode(", reviewed by "));
    line.appendChild(make("strong", "", String(worker.reviewer.model_label || worker.reviewer.model)));
  }
  if (!inAuto) line.appendChild(document.createTextNode(" once this chat is in Auto"));
  return line;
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
