// Multiline composer (live & draft) with slash-command menu, image paste/attach,
// file attach/drop (deferred upload in draft mode), Interrupt, and toggleable bottom statusline.

import {
  store,
  folderName,
  formatDollars,
  formatModelLabel,
  ensurePaneDraft,
  getIncarnation,
  getOpenBlockingRequest,
  getPromptHistory,
  getSessionPromptHistory,
  hasBlockingRequest,
  hasOpenMessageRequest,
  recordPromptHistory,
  showToast,
  toolName,
} from "./store.js";
import { monthOf, partsOf } from "./computers.js";
import { whileSending } from "./losable.js";
import { keepUnsent, newChatKey, takeLeftover, unsentIsKnown, unsentText, watchUnsent } from "./unsent.js";

function isSafeImageMediaType(mt) {
  return typeof mt === "string" && /^image\/[a-z0-9.+-]+$/i.test(mt);
}

function isInternalDrag(dt) {
  if (!dt || !dt.types) return false;
  return (
    dt.types.includes("application/x-bridge-session") ||
    dt.types.includes("application/x-bridge-folder") ||
    dt.types.includes("application/x-bridge-blueprint")
  );
}

function readImageAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const result = String(reader.result || "");
      const comma = result.indexOf(",");
      const data = comma !== -1 ? result.slice(comma + 1) : result;
      const mediaType = isSafeImageMediaType(file.type) ? file.type : "image/png";
      resolve({
        type: "image",
        media_type: mediaType,
        data,
        name: file.name || "pasted-image.png",
      });
    };
    reader.onerror = () => reject(new Error("Could not read image file"));
    reader.readAsDataURL(file);
  });
}

function formatClock(seconds) {
  // A weekday says enough within a week; after that it would name the wrong one.
  const near = Math.abs(seconds * 1000 - Date.now()) < 7 * 86400 * 1000;
  return new Date(seconds * 1000).toLocaleString([], {
    ...(near ? { weekday: "short" } : { month: "short", day: "numeric" }),
    hour: "numeric",
    minute: "2-digit",
  });
}

// Plan limits (Claude, OpenCode Go, Codex, Vibe): percent used of each window, reset times for the tooltip, and a tone.
function describeLimits(limits) {
  const windows = limits?.windows || [];
  const parts = windows.map((w) =>
    w.used_percent == null ? `${w.label} —` : `${w.label} ${w.used_percent}% used`
  );
  const notes = windows
    .filter((w) => w.resets_at != null)
    .map((w) =>
      w.used_percent == null
        ? `${w.label} reset ${formatClock(w.resets_at)}, not read since`
        : `${w.label} resets ${formatClock(w.resets_at)}`
    );
  if (windows.length > 0 && limits.source === "log") {
    notes.push(`Last known limits, as of ${formatClock(limits.as_of)}`);
  }
  const used = windows.map((w) => w.used_percent).filter((p) => p != null);
  const highest = used.length > 0 ? Math.max(...used) : null;
  let tone = "";
  if (highest != null) tone = highest >= 90 ? "crit" : highest >= 70 ? "warn" : "ok";
  return { parts, notes, tone };
}

// agy has windows for each of several groups of models. The line names a group once, by a short name that is no other
// tool's, and gives whole percents; the tooltip also has agy's own names and the exact figures.
function describeAgyLimits(limits) {
  const all = limits?.windows || [];
  // A window reopened before the service has restarted may still be sent labels only.
  if (!all.every((w) => w.group && w.window)) return describeLimits(limits);
  const groups = new Map();
  for (const w of all) {
    if (!groups.has(w.group)) groups.set(w.group, []);
    groups.get(w.group).push({ ...w, label: w.window });
  }
  const parts = [];
  const named = [];
  const exact = [];
  for (const [name, windows] of groups) {
    const short = name.startsWith("Gemini") ? "Gemini" : name.startsWith("Claude") ? "other" : name;
    windows.sort((a, b) => a.minutes - b.minutes);
    const lastRead = windows.findLastIndex((w) => w.used_percent != null);
    const figures = windows.map(
      (w, i) => `${w.label} ${w.used_percent == null ? "—" : `${Math.round(w.used_percent)}%`}${i === lastRead ? " used" : ""}`
    );
    parts.push(`${short} ${figures.join(" · ")}`);
    named.push(...windows.map((w) => ({ ...w, label: `${short} ${w.label}` })));
    exact.push(`${name}: ${describeLimits({ windows }).parts.join(", ")}`);
  }
  const { notes, tone } = describeLimits({ ...limits, windows: named });
  return { parts, notes: [...notes, ...exact], tone };
}

// Claude and agy: the limits go in front of the month's spend; the stronger of the two tones shows.
function withLimits(seg, { parts, notes, tone }) {
  if (parts.length === 0) return seg;
  return {
    ...seg,
    text: seg.text.replace(": ", () => `: ${parts.join(" · ")} · `),
    title: [...notes, seg.title].join(" · "),
    tone: strongerTone(tone, seg.tone),
  };
}

const TONES = ["", "ok", "warn", "crit"];

function strongerTone(a, b) {
  return TONES.indexOf(a) >= TONES.indexOf(b) ? a : b;
}

const PLAN_MONTH_NOTES = {
  opencode: (name) =>
    `Percent: all ${name} Go use on your account. Dollars: Go use on this PC this month at ${name}'s list prices; not billed per turn`,
  codex: (name) => `Dollars: ${name} use on this PC this month at OpenAI's list prices; not billed per turn on a ChatGPT plan`,
  vibe: (name) =>
    `Percent: all ${name} use on your account. Dollars: Bridge's own ${name} turns this month at Mistral's list prices, counted against your plan`,
};
// Two computers are counted together (computers.js): the notes speak of both, and each part is named.
function planNotes(harness, computers) {
  const note = PLAN_MONTH_NOTES[harness](toolName(harness));
  const parts = partsOf(computers, monthOf(harness), { field: "quota_dollars" });
  return parts ? [note.replace("on this PC", "on all your computers"), parts] : [note];
}

const PLAN_SESSION_NOTES = {
  codex: (name) => `This session at OpenAI's list prices, subagents included, counted against your ${name} limits; not billed per turn`,
  vibe: () => "This session at Mistral's list prices, subagents included, counted against your plan's monthly allowance",
};

// OpenCode Go, Codex and Vibe: what is used of each limit window, then this month's list-price estimate.
function planSegment(harness, month, computers) {
  const { parts, notes, tone } = describeLimits(month.limits);
  const unknown = month.unknown_turns;
  const cost =
    month.quota_dollars == null && month.turns > 0 ? "—" : `~${formatDollars(month.quota_dollars ?? 0)}`;
  parts.push(`${cost}${unknown > 0 ? ` +${unknown}?` : ""}`);
  notes.push(...planNotes(harness, computers));
  if (unknown > 0) notes.push(`${unknown} unknown-cost turn${unknown === 1 ? "" : "s"} excluded`);
  return {
    kind: `month-${harness}`,
    text: `${harness}: ${parts.join(" · ")}`,
    title: notes.join(" · "),
    tone: unknown > 0 ? strongerTone(tone, "warn") : tone,
  };
}

export function formatStatuslineSegments({
  folder = "",
  gitBranch = null,
  harness = "",
  model = "",
  effort = "",
  context = null,
  sessionDollars = null,
  sessionUnknownTurns = 0,
  sessionQuotaDollars = null,
  isDraft = false,
  usageSummary = null,
  monthlySpendCap = null,
} = {}) {
  const segs = [];

  segs.push({
    kind: "folder",
    text: folder ? folderName(folder) : "(no folder)",
    title: folder || "No folder selected",
    tone: "",
  });

  if (gitBranch) {
    segs.push({
      kind: "branch",
      text: `⎇ ${gitBranch}`,
      title: `Git branch: ${gitBranch}`,
      tone: "",
    });
  }

  if (model) {
    const displayModel = formatModelLabel(harness, model);
    segs.push({
      kind: "model",
      text: displayModel,
      title: displayModel !== model ? `Model: ${displayModel} (${model})` : `Model: ${displayModel}`,
      tone: "",
    });
  }

  if (effort) {
    segs.push({
      kind: "effort",
      text: effort,
      title: `Effort: ${effort}`,
      tone: "",
    });
  }

  if (!isDraft) {
    if (context && Number(context.size) > 0) {
      const used = Math.max(0, Number(context.used) || 0);
      const size = Number(context.size);
      const pct = Math.min(100, Math.round((used / size) * 100));
      const tone = pct >= 90 ? "crit" : pct >= 70 ? "warn" : "ok";
      segs.push({
        kind: "ctx",
        text: `ctx: ${pct}%`,
        title: `Context window: ${used.toLocaleString()} / ${size.toLocaleString()} (${pct}%)`,
        tone,
      });
    } else {
      segs.push({
        kind: "ctx",
        text: "ctx: —",
        title: "Context usage appears after first turn",
        tone: "",
      });
    }

    const sUnk = Number(sessionUnknownTurns) || 0;
    const sUnkSuffix = sUnk > 0 ? ` +${sUnk}?` : "";
    if (harness === "opencode" && sessionQuotaDollars != null) {
      segs.push({
        kind: "session",
        text: `session: ${formatDollars(sessionQuotaDollars)} Go${sUnkSuffix}`,
        title: `${toolName(harness)} Go usage this session at ${toolName(harness)}'s list prices, counted against your Go limits; not billed per turn`,
        tone: sUnk > 0 ? "warn" : "",
      });
    } else if (harness in PLAN_SESSION_NOTES && (sessionQuotaDollars != null || sUnk === 0)) {
      segs.push({
        kind: "session",
        // A turn has run but its cost has not come in: unknown, not zero.
        text: `session: ${
          sessionQuotaDollars == null && context ? "—" : `~${formatDollars(sessionQuotaDollars ?? 0)}`
        } plan${sUnkSuffix}`,
        title: PLAN_SESSION_NOTES[harness](toolName(harness)),
        tone: sUnk > 0 ? "warn" : "",
      });
    } else if (sessionDollars != null) {
      segs.push({
        kind: "session",
        text: `session: ${formatDollars(sessionDollars)}${sUnkSuffix}`,
        title:
          sUnk > 0
            ? `Session spend (${sUnk} unknown-cost turn${sUnk === 1 ? "" : "s"} excluded)`
            : "Session spend",
        tone: sUnk > 0 ? "warn" : "",
      });
    } else if (sUnk > 0) {
      segs.push({
        kind: "session",
        text: `session: —${sUnkSuffix}`,
        title: `${sUnk} turn${sUnk === 1 ? "" : "s"} with unknown cost`,
        tone: "warn",
      });
    } else {
      segs.push({
        kind: "session",
        text: "session: $0.00",
        title: "Session spend",
        tone: "",
      });
    }
  }

  // Month-to-date spend: separate Claude (with optional cap) & agy estimated when available
  const rawCap =
    monthlySpendCap != null ? monthlySpendCap : usageSummary?.monthly_spend_cap;
  const cap = rawCap != null && Number(rawCap) > 0 ? Number(rawCap) : null;
  const capStr = cap != null ? (Number.isInteger(cap) ? String(cap) : cap.toFixed(0)) : "";
  const byHarness = usageSummary?.month_by_harness;

  if (byHarness && typeof byHarness === "object") {
    const claude = byHarness.claude || { dollars: null, unknown_turns: 0, turns: 0 };
    const cUnk = Number(claude.unknown_turns) || 0;
    const cUnkSuffix = cUnk > 0 ? ` +${cUnk}?` : "";
    const breakdownParts = [];
    if (claude.bridge_dollars != null) {
      breakdownParts.push(`Bridge: ${formatDollars(claude.bridge_dollars)}`);
    }
    if (claude.external_dollars != null) {
      breakdownParts.push(`Local ${toolName("claude")}: ${formatDollars(claude.external_dollars)}`);
    }
    const own = breakdownParts.length > 0 ? ` (${breakdownParts.join(" · ")})` : "";
    const byComputer = partsOf(usageSummary.computers, monthOf("claude"), { note: own });
    const breakdownNote = byComputer ? "" : own;
    const parts = byComputer ? ` · ${byComputer}` : "";
    const cUnkNote = cUnk > 0 ? ` · ${cUnk} unknown-cost turn${cUnk === 1 ? "" : "s"} excluded` : "";

    if (claude.dollars != null) {
      const base = formatDollars(claude.dollars);
      if (cap != null) {
        const pct = Math.round((claude.dollars / cap) * 100);
        const tone = pct >= 90 ? "crit" : pct >= 70 ? "warn" : "ok";
        segs.push({
          kind: "month-claude",
          text: `claude: ${base}/${capStr} (${pct}%)${cUnkSuffix}`,
          title: `Claude month-to-date: ${base}${breakdownNote} against $${capStr} cap${cUnkNote}${parts}`,
          tone,
        });
      } else {
        segs.push({
          kind: "month-claude",
          text: `claude: ${base}${cUnkSuffix}`,
          title: `Claude month-to-date: ${base}${breakdownNote}${cUnkNote}${parts}`,
          tone: cUnk > 0 ? "warn" : "",
        });
      }
    } else if (cUnk > 0) {
      segs.push({
        kind: "month-claude",
        text: cap != null ? `claude: —/${capStr} (?)${cUnkSuffix}` : `claude: —${cUnkSuffix}`,
        title: `Claude month-to-date: ${cUnk} turn${cUnk === 1 ? "" : "s"} with unknown cost${parts}`,
        tone: "warn",
      });
    } else {
      segs.push({
        kind: "month-claude",
        text: cap != null ? `claude: $0.00/${capStr} (0%)` : "claude: $0.00",
        title:
          cap != null
            ? `Claude month-to-date spend against $${capStr} cap`
            : "Claude month-to-date spend",
        tone: "",
      });
    }

    segs.push(withLimits(segs.pop(), describeLimits(claude.limits)));

    // Absent when agy is not on this machine and has no turns this month.
    const agy = byHarness.agy;
    if (agy && typeof agy === "object") {
      const aUnk = Number(agy.unknown_turns) || 0;
      const aUnkSuffix = aUnk > 0 ? ` +${aUnk}?` : "";
      const aParts = partsOf(usageSummary.computers, monthOf("agy"));
      const aUnkNote = (aUnk > 0 ? ` (${aUnk} unknown-cost turn${aUnk === 1 ? "" : "s"} excluded)` : "") + (aParts ? ` · ${aParts}` : "");
      if (agy.dollars != null) {
        const aBase = formatDollars(agy.dollars);
        segs.push({
          kind: "month-agy",
          text: `agy: ~${aBase}${aUnkSuffix}`,
          title: `agy month-to-date (estimated from list prices): ${aBase}${aUnkNote}`,
          tone: aUnk > 0 ? "warn" : "",
        });
      } else if (aUnk > 0) {
        segs.push({
          kind: "month-agy",
          text: `agy: —${aUnkSuffix}`,
          title: `agy month-to-date: ${aUnk} turn${aUnk === 1 ? "" : "s"} with unknown cost`,
          tone: "warn",
        });
      } else {
        segs.push({
          kind: "month-agy",
          text: "agy: ~$0.00",
          title: "agy month-to-date (estimated from list prices)",
          tone: "",
        });
      }
      segs.push(withLimits(segs.pop(), describeAgyLimits(agy.limits)));
    }

    for (const name of Object.keys(PLAN_MONTH_NOTES)) {
      const onPlan = byHarness[name];
      if (onPlan && typeof onPlan === "object") segs.push(planSegment(name, onPlan, usageSummary.computers));
    }
  } else {
    const month = usageSummary?.month || { dollars: null, unknown_turns: 0, turns: 0 };
    const mUnk = Number(month.unknown_turns) || 0;
    const mUnkSuffix = mUnk > 0 ? ` +${mUnk}?` : "";

    if (month.dollars != null) {
      const base = formatDollars(month.dollars);
      if (cap != null) {
        const pct = Math.round((month.dollars / cap) * 100);
        const tone = pct >= 90 ? "crit" : pct >= 70 ? "warn" : "ok";
        segs.push({
          kind: "month",
          text: `month: ${base}/${capStr} (${pct}%)${mUnkSuffix}`,
          title: `Month-to-date spend against $${capStr} cap`,
          tone,
        });
      } else {
        segs.push({
          kind: "month",
          text: `month: ${base}${mUnkSuffix}`,
          title:
            mUnk > 0
              ? `Month-to-date spend (${mUnk} unknown-cost turns excluded)`
              : "Month-to-date spend",
          tone: mUnk > 0 ? "warn" : "",
        });
      }
    } else if (mUnk > 0) {
      segs.push({
        kind: "month",
        text: cap != null ? `month: —/${capStr} (?)${mUnkSuffix}` : `month: —${mUnkSuffix}`,
        title: `${mUnk} turns with unknown cost this month`,
        tone: "warn",
      });
    } else {
      segs.push({
        kind: "month",
        text: cap != null ? `month: $0.00/${capStr} (0%)` : "month: $0.00",
        title: cap != null ? `Month-to-date spend against $${capStr} cap` : "Month-to-date spend",
        tone: "",
      });
    }
  }

  return segs;
}

function renderStatuslineInto(el, segments, visible) {
  el.hidden = !visible;
  if (!visible) return;
  const sig = JSON.stringify(segments);
  if (el.dataset.slSig === sig) return;
  el.dataset.slSig = sig;
  el.textContent = "";

  segments.forEach((seg, idx) => {
    if (idx > 0) {
      const sep = document.createElement("span");
      sep.className = "sl-sep";
      sep.setAttribute("aria-hidden", "true");
      sep.textContent = "|";
      el.appendChild(sep);
    }
    const item = document.createElement("span");
    item.className = `sl-item sl-${seg.kind}` + (seg.tone ? ` sl-${seg.tone}` : "");
    item.textContent = seg.text;
    if (seg.title) item.title = seg.title;
    el.appendChild(item);
  });
}

function buildStatuslineToggleButton(ctx) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "tool-chip-btn sl-toggle-btn";
  btn.textContent = "Status";
  btn.title = "Toggle bottom statusline";
  btn.addEventListener("click", () => {
    const next = store.settings?.show_statusline === false;
    if (ctx && ctx.saveSettings) {
      ctx.saveSettings({ show_statusline: next }).catch((err) => {
        showToast(err?.message || "Could not toggle statusline", "error");
      });
    }
  });
  return btn;
}

function renderAttachmentsStrip(attachStrip, pendingAttachments) {
  attachStrip.textContent = "";
  attachStrip.hidden = pendingAttachments.length === 0;
  pendingAttachments.forEach((att, idx) => {
    const chip = document.createElement("span");
    chip.className = "pending-attach";

    if (att.type === "image" && isSafeImageMediaType(att.media_type) && att.data) {
      const img = document.createElement("img");
      img.className = "pending-img-thumb";
      img.src = `data:${att.media_type};base64,${att.data}`;
      img.alt = att.name || "image";
      chip.appendChild(img);
    }

    const nameEl = document.createElement("span");
    nameEl.className = "pending-attach-name";
    nameEl.textContent = att.name || (att.path ? folderName(att.path) : "attachment");
    nameEl.title = att.path || att.name || "";
    chip.appendChild(nameEl);

    const rmBtn = document.createElement("button");
    rmBtn.type = "button";
    rmBtn.className = "pending-attach-rm";
    rmBtn.setAttribute("aria-label", "Remove attachment");
    rmBtn.textContent = "×";
    rmBtn.addEventListener("click", () => {
      pendingAttachments.splice(idx, 1);
      renderAttachmentsStrip(attachStrip, pendingAttachments);
    });
    chip.appendChild(rmBtn);
    attachStrip.appendChild(chip);
  });
}

function optionValueFromLogOrSummary(log, summary, name, fallback = "") {
  if (Array.isArray(log?.options)) {
    const found = log.options.find((o) => o.name === name);
    if (found && found.value != null && String(found.value) !== "") {
      return String(found.value);
    }
  }
  if (summary && summary[name]) return String(summary[name]);
  return fallback;
}

// A message box and the text Bridge keeps for it. It puts back what was typed here and not sent: once,
// as soon as Bridge has told it, and never over something typed meanwhile. And it follows the same chat
// in another pane or page.
function bindUnsent(textarea, key, autoResize, fetchLeftover = () => {}) {
  let filled = false;
  const show = (text) => {
    if (textarea.value === text) return;
    textarea.value = text;
    autoResize();
  };
  const unwatch = watchUnsent(key, show);
  let over = false;
  const stop = () => {
    over = true;
    unwatch();
  };
  // A box that is gone may still be asked to size itself at the next picture: its text is not to be kept again.
  const remember = () => {
    if (!over) keepUnsent(key, textarea.value, show);
  };
  function refill() {
    if (filled || !unsentIsKnown()) return;
    filled = true;
    if (textarea.value) return;
    if (!unsentText(key)) fetchLeftover();
    textarea.value = unsentText(key);
    if (textarea.value) requestAnimationFrame(autoResize); // it has no size before the page has drawn it
  }
  return { remember, refill, stop };
}

function createPromptHistoryController({
  textarea,
  getHistory,
  autoResize,
  isBlocked,
  onRecall,
}) {
  let historyIdx = -1;
  let savedDraft = "";
  let snapshot = [];

  function setCaret(pos) {
    if (typeof textarea.setSelectionRange === "function") {
      try {
        textarea.setSelectionRange(pos, pos);
        return;
      } catch (_) {}
    }
    if (typeof textarea.selectionStart === "number") {
      textarea.selectionStart = pos;
      textarea.selectionEnd = pos;
    }
  }

  function applyValue(val, { toEnd = false } = {}) {
    const str = String(val ?? "");
    textarea.value = str;
    autoResize();
    if (typeof onRecall === "function") onRecall();
    const firstNl = str.indexOf("\n");
    const pos = toEnd || firstNl === -1 ? str.length : firstNl;
    setCaret(pos);
  }

  function reset() {
    historyIdx = -1;
    savedDraft = "";
    snapshot = [];
  }

  function handleKeyDown(e) {
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return false;
    if (e.isComposing || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return false;
    if (textarea.disabled) return false;
    if (typeof isBlocked === "function" && isBlocked()) return false;

    const val = String(textarea.value || "");
    const hasSel =
      typeof textarea.selectionStart === "number" &&
      typeof textarea.selectionEnd === "number";
    const selStart = hasSel ? textarea.selectionStart : val.length;
    const selEnd = hasSel ? textarea.selectionEnd : val.length;
    if (selStart !== selEnd) return false;

    if (e.key === "ArrowUp") {
      const onFirstLine =
        val.length === 0 ||
        (hasSel
          ? !val.slice(0, selStart).includes("\n")
          : historyIdx !== -1 || !val.includes("\n"));
      if (!onFirstLine) return false;

      if (historyIdx === -1) {
        const items = typeof getHistory === "function" ? getHistory() : [];
        if (!Array.isArray(items) || items.length === 0) return false;
        snapshot = items.slice();
        savedDraft = val;
        historyIdx = snapshot.length - 1;
      } else if (historyIdx > 0) {
        historyIdx -= 1;
      } else {
        e.preventDefault();
        return true;
      }

      e.preventDefault();
      applyValue(snapshot[historyIdx], { toEnd: false });
      return true;
    }

    // ArrowDown
    if (historyIdx === -1) return false;
    const onLastLine =
      val.length === 0 || (hasSel ? !val.slice(selEnd).includes("\n") : true);
    if (!onLastLine) return false;

    e.preventDefault();
    if (historyIdx + 1 < snapshot.length) {
      historyIdx += 1;
      applyValue(snapshot[historyIdx], { toEnd: false });
    } else {
      const restore = savedDraft;
      reset();
      applyValue(restore, { toEnd: true });
    }
    return true;
  }

  return { handleKeyDown, reset };
}

export function mountComposer(composerEl, sessionId, ctx) {
  composerEl.textContent = "";

  const pendingAttachments = []; // { type: "image", media_type, data, name } | { type: "file", path, name }
  let slashOpen = false;
  let slashActiveIdx = 0;
  let filteredCommands = [];
  let lastSlashSig = "";

  // Slash command popup
  const slashMenu = document.createElement("div");
  slashMenu.className = "slash-menu";
  slashMenu.setAttribute("role", "listbox");
  slashMenu.setAttribute("aria-label", "Slash commands");
  slashMenu.hidden = true;

  const slashHead = document.createElement("div");
  slashHead.className = "slash-menu-head";
  const slashHeadTitle = document.createElement("span");
  const slashHeadEsc = document.createElement("span");
  slashHeadEsc.textContent = "Esc to close";
  slashHead.appendChild(slashHeadTitle);
  slashHead.appendChild(slashHeadEsc);

  const slashList = document.createElement("div");
  slashList.className = "slash-menu-list";
  slashMenu.appendChild(slashHead);
  slashMenu.appendChild(slashList);

  // Pending attachments strip
  const attachStrip = document.createElement("div");
  attachStrip.className = "composer-attachments";
  attachStrip.hidden = true;

  // Input row
  const inputRow = document.createElement("div");
  inputRow.className = "composer-input-row";

  const chevron = document.createElement("span");
  chevron.className = "composer-prompt";
  chevron.textContent = ">";

  const textarea = document.createElement("textarea");
  textarea.className = "composer-textarea";
  textarea.rows = 1;

  const actionBtn = document.createElement("button");
  actionBtn.type = "button";
  actionBtn.className = "btn btn-primary";
  actionBtn.textContent = "Send";

  inputRow.appendChild(chevron);
  inputRow.appendChild(textarea);
  inputRow.appendChild(actionBtn);

  // Bottom toolbar: tools left + statusline / hint right
  const toolbar = document.createElement("div");
  toolbar.className = "composer-toolbar composer-bottom-bar";

  const toolsLeft = document.createElement("div");
  toolsLeft.className = "composer-tools-left";

  const btnSlash = document.createElement("button");
  btnSlash.type = "button";
  btnSlash.className = "tool-chip-btn";
  btnSlash.textContent = "/ commands";

  const btnImg = document.createElement("button");
  btnImg.type = "button";
  btnImg.className = "tool-chip-btn";
  btnImg.textContent = "Img";

  const btnFile = document.createElement("button");
  btnFile.type = "button";
  btnFile.className = "tool-chip-btn";
  btnFile.textContent = "File";

  const btnStatusToggle = buildStatuslineToggleButton(ctx);

  toolsLeft.appendChild(btnSlash);
  toolsLeft.appendChild(btnImg);
  toolsLeft.appendChild(btnFile);
  toolsLeft.appendChild(btnStatusToggle);

  const hintEl = document.createElement("span");
  hintEl.className = "composer-hint";
  hintEl.textContent = "Enter sends · Shift+Enter newline";

  const statuslineEl = document.createElement("div");
  statuslineEl.className = "composer-statusline";
  statuslineEl.setAttribute("aria-label", "Session statusline");

  function scrollToOpenRequest() {
    const host = composerEl.closest(".pane") || composerEl;
    const card = host.querySelector(".chat-scroll .req-card:not(.resolved)");
    if (card) {
      card.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }

  hintEl.addEventListener("click", () => {
    if (hintEl.classList.contains("clickable")) {
      scrollToOpenRequest();
    }
  });

  toolbar.appendChild(toolsLeft);
  toolbar.appendChild(statuslineEl);
  toolbar.appendChild(hintEl);

  // Hidden file pickers
  const imgInput = document.createElement("input");
  imgInput.type = "file";
  imgInput.accept = "image/*";
  imgInput.multiple = true;
  imgInput.hidden = true;

  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.multiple = true;
  fileInput.hidden = true;

  composerEl.appendChild(slashMenu);
  composerEl.appendChild(attachStrip);
  composerEl.appendChild(inputRow);
  composerEl.appendChild(toolbar);
  composerEl.appendChild(imgInput);
  composerEl.appendChild(fileInput);

  function autoResize() {
    unsent.remember(); // every change of the text comes through here
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(110, Math.max(28, textarea.scrollHeight))}px`;
  }

  const unsent = bindUnsent(textarea, sessionId, autoResize);

  const historyCtrl = createPromptHistoryController({
    textarea,
    getHistory: () => getSessionPromptHistory(sessionId),
    autoResize,
    isBlocked: () => slashOpen,
    onRecall: () => setSlashOpen(false),
  });

  function renderAttachments() {
    renderAttachmentsStrip(attachStrip, pendingAttachments);
  }

  function getVisibleCommands() {
    const summary = store.sessions.get(sessionId);
    const log = store.logs.get(sessionId);
    const raw = Array.isArray(log?.commands) ? log.commands : [];
    const hiddenList = (summary && store.hiddenCommands[summary.harness]) || [];
    const hidden = new Set(hiddenList.map((n) => String(n).replace(/^\//, "").toLowerCase()));
    return raw.filter((c) => {
      const name = String(c.name || "").replace(/^\//, "").toLowerCase();
      return name && !hidden.has(name);
    });
  }

  function setSlashOpen(open) {
    slashOpen = Boolean(open);
    slashMenu.hidden = !slashOpen;
    btnSlash.classList.toggle("active", slashOpen);
    if (slashOpen) {
      lastSlashSig = "";
      renderSlashMenu();
    }
  }

  function applySlashSelection(cmd) {
    const name = String(cmd.name || "").replace(/^\//, "");
    textarea.value = `/${name}` + (cmd.hint ? " " : "");
    autoResize();
    setSlashOpen(false);
    textarea.focus();
  }

  function renderSlashMenu(scrollActive = false) {
    const summary = store.sessions.get(sessionId);
    const val = textarea.value;
    const query = val.startsWith("/") ? val.slice(1).split(/\s/)[0].toLowerCase() : "";
    const allCmds = getVisibleCommands();
    const sig = JSON.stringify([
      summary?.harness || "",
      query,
      slashActiveIdx,
      allCmds.map((c) => `${c.name}|${c.hint || ""}|${c.description || ""}`),
    ]);
    if (sig === lastSlashSig && !scrollActive) return;
    lastSlashSig = sig;

    slashHeadTitle.textContent = `Slash commands${summary ? ` · ${summary.harness}` : ""}`;

    filteredCommands = allCmds.filter((c) => {
      if (!query) return true;
      const name = String(c.name || "").toLowerCase();
      const desc = String(c.description || "").toLowerCase();
      return name.includes(query) || desc.includes(query);
    });

    if (slashActiveIdx >= filteredCommands.length) slashActiveIdx = 0;

    slashList.textContent = "";
    if (filteredCommands.length === 0) {
      const empty = document.createElement("div");
      empty.className = "slash-empty";
      empty.textContent = allCmds.length === 0 ? "No slash commands reported." : `No commands matching "/${query}".`;
      slashList.appendChild(empty);
      return;
    }

    let activeBtn = null;
    filteredCommands.forEach((cmd, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "slash-item" + (idx === slashActiveIdx ? " active" : "");
      btn.setAttribute("role", "option");
      if (idx === slashActiveIdx) activeBtn = btn;

      const cmdSpan = document.createElement("span");
      cmdSpan.className = "slash-cmd";
      cmdSpan.textContent = `/${String(cmd.name || "").replace(/^\//, "")}`;
      if (cmd.hint) {
        cmdSpan.appendChild(document.createTextNode(" "));
        const hintSpan = document.createElement("span");
        hintSpan.className = "slash-hint";
        hintSpan.textContent = cmd.hint;
        cmdSpan.appendChild(hintSpan);
      }

      const descSpan = document.createElement("span");
      descSpan.className = "slash-desc";
      descSpan.textContent = cmd.description || "";

      btn.appendChild(cmdSpan);
      btn.appendChild(descSpan);
      btn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        applySlashSelection(cmd);
      });
      slashList.appendChild(btn);
    });

    if (scrollActive && activeBtn) {
      activeBtn.scrollIntoView({ block: "nearest" });
    }
  }

  async function addFileObjects(files) {
    const summary = store.sessions.get(sessionId);
    const caps = summary ? store.harnesses[summary.harness]?.capabilities : null;
    const allowImages = caps ? caps.images !== false : true;

    for (const file of files) {
      if (file.type && file.type.startsWith("image/")) {
        if (!allowImages) {
          showToast("This harness does not support image attachments.", "error");
          continue;
        }
        try {
          const block = await readImageAsBase64(file);
          pendingAttachments.push(block);
          renderAttachments();
        } catch (err) {
          showToast(err.message || "Could not read image", "error");
        }
      } else {
        try {
          const res = await ctx.ws.upload(sessionId, file);
          pendingAttachments.push({
            type: "file",
            path: res.path,
            name: file.name || folderName(res.path),
          });
          renderAttachments();
        } catch (err) {
          showToast(`Upload failed: ${err.message}`, "error");
        }
      }
    }
  }

  async function doSend() {
    const summary = store.sessions.get(sessionId);
    if (!summary || summary.state === "stopped" || summary.state === "failed" || summary.state === "starting") {
      return;
    }

    const text = textarea.value.trim();
    if (!text && pendingAttachments.length === 0) return;

    const blocks = [];
    if (text) blocks.push({ type: "text", text });
    for (const att of pendingAttachments) {
      if (att.type === "image") {
        blocks.push({ type: "image", media_type: att.media_type, data: att.data });
      } else if (att.type === "file") {
        blocks.push({ type: "file", path: att.path });
      }
    }

    const savedText = textarea.value;
    const savedAttachments = pendingAttachments.slice();

    textarea.value = "";
    pendingAttachments.length = 0;
    historyCtrl.reset();
    autoResize();
    renderAttachments();
    setSlashOpen(false);

    try {
      await whileSending(() => ctx.ws.call("send", {
        session: sessionId,
        incarnation: getIncarnation(sessionId),
        blocks,
      }));
      if (text) {
        recordPromptHistory(text, summary?.folder || "");
      }
    } catch (err) {
      textarea.value = savedText;
      pendingAttachments.push(...savedAttachments);
      autoResize();
      renderAttachments();
      showToast(err.message || "Send refused", "error");
      if (hasBlockingRequest(sessionId)) {
        scrollToOpenRequest();
      }
    }
  }

  async function doInterrupt() {
    actionBtn.disabled = true;
    try {
      await ctx.ws.call("interrupt", {
        session: sessionId,
        incarnation: getIncarnation(sessionId),
      });
    } catch (err) {
      showToast(err.message || "Interrupt failed", "error");
    } finally {
      update();
    }
  }

  btnSlash.addEventListener("click", () => {
    setSlashOpen(!slashOpen);
    if (slashOpen) textarea.focus();
  });

  btnImg.addEventListener("click", () => {
    imgInput.value = "";
    imgInput.click();
  });

  imgInput.addEventListener("change", () => {
    if (imgInput.files && imgInput.files.length > 0) {
      addFileObjects(Array.from(imgInput.files));
    }
  });

  btnFile.addEventListener("click", async () => {
    if (window.pywebview?.api?.pick_files) {
      try {
        const paths = await window.pywebview.api.pick_files();
        for (const p of paths || []) {
          pendingAttachments.push({ type: "file", path: String(p), name: folderName(String(p)) });
        }
        renderAttachments();
      } catch (err) {
        showToast(`File picker failed: ${err.message}`, "error");
      }
    } else {
      fileInput.value = "";
      fileInput.click();
    }
  });

  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files.length > 0) {
      addFileObjects(Array.from(fileInput.files));
    }
  });

  textarea.addEventListener("input", () => {
    historyCtrl.reset();
    autoResize();
    const val = textarea.value;
    if (val.startsWith("/") && !val.includes("\n") && !val.includes(" ")) {
      slashActiveIdx = 0;
      setSlashOpen(true);
    } else if (slashOpen) {
      setSlashOpen(false);
    }
  });

  textarea.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (slashOpen) {
      if (e.key === "Escape") {
        e.preventDefault();
        setSlashOpen(false);
        return;
      }
      if (e.key === "ArrowDown" && filteredCommands.length > 0) {
        e.preventDefault();
        slashActiveIdx = (slashActiveIdx + 1) % filteredCommands.length;
        renderSlashMenu(true);
        return;
      }
      if (e.key === "ArrowUp" && filteredCommands.length > 0) {
        e.preventDefault();
        slashActiveIdx = (slashActiveIdx - 1 + filteredCommands.length) % filteredCommands.length;
        renderSlashMenu(true);
        return;
      }
      if ((e.key === "Tab" || (e.key === "Enter" && !e.shiftKey)) && filteredCommands.length > 0) {
        const val = textarea.value;
        if (e.key === "Enter" && val.trim() !== "" && !val.startsWith("/")) {
          e.preventDefault();
          setSlashOpen(false);
          doSend();
          return;
        }
        const exact = val.trim().toLowerCase();
        const activeCmd = filteredCommands[slashActiveIdx];
        const activeSlash = `/${String(activeCmd.name || "").replace(/^\//, "").toLowerCase()}`;
        if (e.key === "Enter" && exact === activeSlash) {
          e.preventDefault();
          setSlashOpen(false);
          doSend();
          return;
        }
        e.preventDefault();
        applySlashSelection(activeCmd);
        return;
      }
    }

    if (historyCtrl.handleKeyDown(e)) {
      return;
    }

    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      doSend();
    }
  });

  function onDocMouseDown(e) {
    if (!slashOpen) return;
    if (slashMenu.contains(e.target) || btnSlash.contains(e.target) || e.target === textarea) {
      return;
    }
    setSlashOpen(false);
  }
  document.addEventListener("mousedown", onDocMouseDown);

  textarea.addEventListener("paste", (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const files = [];
    for (const item of items) {
      if (item.kind === "file") {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (files.length > 0) {
      e.preventDefault();
      addFileObjects(files);
    }
  });

  const paneEl = composerEl.closest(".pane") || composerEl;
  function onDragOver(e) {
    if (
      e.dataTransfer &&
      !isInternalDrag(e.dataTransfer) &&
      e.dataTransfer.types.includes("Files")
    ) {
      e.preventDefault();
      if (textarea.disabled) {
        e.dataTransfer.dropEffect = "none";
        return;
      }
      e.dataTransfer.dropEffect = "copy";
      paneEl.classList.add("drag-over");
    }
  }
  function onDrop(e) {
    if (
      e.dataTransfer &&
      !isInternalDrag(e.dataTransfer) &&
      e.dataTransfer.files &&
      e.dataTransfer.files.length > 0
    ) {
      e.preventDefault();
      paneEl.classList.remove("drag-over");
      if (textarea.disabled) return;
      addFileObjects(Array.from(e.dataTransfer.files));
    }
  }
  paneEl.addEventListener("dragover", onDragOver);
  paneEl.addEventListener("drop", onDrop);

  actionBtn.addEventListener("click", () => {
    const summary = store.sessions.get(sessionId);
    if (summary && summary.state === "working") {
      doInterrupt();
    } else {
      doSend();
    }
  });

  function update() {
    unsent.refill();
    const summary = store.sessions.get(sessionId);
    const log = store.logs.get(sessionId);
    const state = summary ? summary.state : "stopped";
    const off = !summary || state === "stopped" || state === "failed" || state === "starting";
    const answering = !off && Boolean(summary?.helper?.open); // it answers another chat and takes no messages meanwhile
    const disabled = off || answering;
    const working = state === "working";
    const openBlocking = getOpenBlockingRequest(sessionId);
    const blocking = openBlocking !== null;
    const msgReq = hasOpenMessageRequest(sessionId);
    const caps = summary ? store.harnesses[summary.harness]?.capabilities : null;
    const showStatusline = store.settings?.show_statusline !== false;

    composerEl.classList.toggle("disabled", disabled);
    textarea.disabled = disabled;
    btnSlash.disabled = disabled;
    btnFile.disabled = disabled;
    btnImg.disabled = disabled || (caps && caps.images === false);
    actionBtn.disabled = off || (answering && !working);
    btnStatusToggle.classList.toggle("active", showStatusline);

    const label = summary ? (summary.title || folderName(summary.folder)) : "session";
    const busyFor = summary?.helper?.kind === "work" ? "working for" : "answering";
    textarea.placeholder = answering
      ? `This chat is ${busyFor} another chat. You can write here when it is done.`
      : disabled
      ? "Session stopped — resume to message…"
      : `Message ${label}…`;

    if (working) {
      actionBtn.className = "btn btn-danger";
      actionBtn.textContent = "Interrupt";
    } else {
      actionBtn.className = "btn btn-primary";
      actionBtn.textContent = "Send";
    }

    // Statusline
    const segments = formatStatuslineSegments({
      folder: summary?.folder || "",
      gitBranch: summary?.git_branch || null,
      harness: summary?.harness || "",
      model: optionValueFromLogOrSummary(log, summary, "model", ""),
      effort: optionValueFromLogOrSummary(log, summary, "effort", ""),
      context: log?.context || null,
      sessionDollars: summary?.session_dollars ?? null,
      sessionUnknownTurns: summary?.session_unknown_turns ?? 0,
      sessionQuotaDollars: summary?.session_quota_dollars ?? null,
      isDraft: false,
      usageSummary: store.usageSummary,
      monthlySpendCap: store.settings?.monthly_spend_cap,
    });
    renderStatuslineInto(statuslineEl, segments, showStatusline);

    // Hint visibility: always show urgent alerts; show default shortcut hint when statusline is hidden
    if (blocking) {
      const kind = openBlocking.data?.kind;
      hintEl.hidden = false;
      hintEl.className = "composer-hint warn clickable";
      if (kind === "permission") {
        hintEl.textContent = "Answer the open permission request ↑";
      } else if (kind === "question") {
        hintEl.textContent = "Answer the open question first ↑";
      } else if (kind === "plan") {
        hintEl.textContent = "Approve or reject the open plan ↑";
      } else {
        hintEl.textContent = "Answer the open request first ↑";
      }
      hintEl.title = "Click to jump to the open request";
    } else if (msgReq) {
      hintEl.hidden = false;
      hintEl.className = "composer-hint clickable";
      hintEl.textContent = "Enter sends answer as message";
      hintEl.title = "Click to jump to the open card";
    } else if (working) {
      hintEl.hidden = showStatusline;
      hintEl.className = "composer-hint";
      hintEl.textContent = "Enter queues while working · Shift+Enter newline";
      hintEl.title = "";
    } else {
      hintEl.hidden = showStatusline;
      hintEl.className = "composer-hint";
      hintEl.textContent = "Enter sends · Shift+Enter newline";
      hintEl.title = "";
    }

    if (slashOpen) {
      renderSlashMenu();
    }
  }

  update();

  return {
    update,
    focus() {
      if (!textarea.disabled) textarea.focus();
    },
    setText(text) {
      historyCtrl.reset();
      textarea.value = String(text || "");
      autoResize();
      if (!textarea.disabled) textarea.focus();
    },
    unmount() {
      unsent.stop();
      paneEl.removeEventListener("dragover", onDragOver);
      paneEl.removeEventListener("drop", onDrop);
      document.removeEventListener("mousedown", onDocMouseDown);
    },
  };
}

export function mountDraftComposer(composerEl, getPaneIndex, ctx, opts = {}) {
  composerEl.textContent = "";

  // In draft mode, dropped/browser-picked non-image files are held as { type: "pending_upload", file, name }
  // and uploaded right after session creation before dispatching send.
  const pendingAttachments = [];
  let creating = false;

  const attachStrip = document.createElement("div");
  attachStrip.className = "composer-attachments";
  attachStrip.hidden = true;

  const inputRow = document.createElement("div");
  inputRow.className = "composer-input-row";

  const chevron = document.createElement("span");
  chevron.className = "composer-prompt";
  chevron.textContent = ">";

  const textarea = document.createElement("textarea");
  textarea.className = "composer-textarea";
  textarea.rows = 1;

  const actionBtn = document.createElement("button");
  actionBtn.type = "button";
  actionBtn.className = "btn btn-primary";
  actionBtn.textContent = "Send";

  inputRow.appendChild(chevron);
  inputRow.appendChild(textarea);
  inputRow.appendChild(actionBtn);

  const toolbar = document.createElement("div");
  toolbar.className = "composer-toolbar composer-bottom-bar";

  const toolsLeft = document.createElement("div");
  toolsLeft.className = "composer-tools-left";

  const btnSlash = document.createElement("button");
  btnSlash.type = "button";
  btnSlash.className = "tool-chip-btn";
  btnSlash.textContent = "/ commands";
  btnSlash.disabled = true;
  btnSlash.title = "Slash commands become available once the session starts";

  const btnImg = document.createElement("button");
  btnImg.type = "button";
  btnImg.className = "tool-chip-btn";
  btnImg.textContent = "Img";

  const btnFile = document.createElement("button");
  btnFile.type = "button";
  btnFile.className = "tool-chip-btn";
  btnFile.textContent = "File";

  const btnStatusToggle = buildStatuslineToggleButton(ctx);

  toolsLeft.appendChild(btnSlash);
  toolsLeft.appendChild(btnImg);
  toolsLeft.appendChild(btnFile);
  toolsLeft.appendChild(btnStatusToggle);

  const statuslineEl = document.createElement("div");
  statuslineEl.className = "composer-statusline";
  statuslineEl.setAttribute("aria-label", "Draft statusline");

  const hintEl = document.createElement("span");
  hintEl.className = "composer-hint";
  hintEl.textContent = "Enter starts session & sends · Shift+Enter newline";

  toolbar.appendChild(toolsLeft);
  toolbar.appendChild(statuslineEl);
  toolbar.appendChild(hintEl);

  const imgInput = document.createElement("input");
  imgInput.type = "file";
  imgInput.accept = "image/*";
  imgInput.multiple = true;
  imgInput.hidden = true;

  const fileInput = document.createElement("input");
  fileInput.type = "file";
  fileInput.multiple = true;
  fileInput.hidden = true;

  composerEl.appendChild(attachStrip);
  composerEl.appendChild(inputRow);
  composerEl.appendChild(toolbar);
  composerEl.appendChild(imgInput);
  composerEl.appendChild(fileInput);

  function resolveIdx() {
    return typeof getPaneIndex === "function" ? getPaneIndex() : 0;
  }

  function autoResize() {
    unsent.remember(); // every change of the text comes through here
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(110, Math.max(28, textarea.scrollHeight))}px`;
  }

  const boxKey = newChatKey(store.panes[resolveIdx()].box);
  // The text of a box whose pane is gone comes up in the next one that is empty.
  const unsent = bindUnsent(textarea, boxKey, autoResize, () =>
    takeLeftover(boxKey, new Set(store.panes.map((p) => newChatKey(p.box))))
  );

  const historyCtrl = createPromptHistoryController({
    textarea,
    getHistory: () => getPromptHistory(ensurePaneDraft(resolveIdx()).folder || ""),
    autoResize,
    isBlocked: () => creating,
  });

  function renderAttachments() {
    renderAttachmentsStrip(attachStrip, pendingAttachments);
  }

  async function addDraftFiles(files) {
    const draft = ensurePaneDraft(resolveIdx());
    const caps = draft.harness ? store.harnesses[draft.harness]?.capabilities : null;
    const allowImages = caps ? caps.images !== false : true;

    for (const file of files) {
      if (file.type && file.type.startsWith("image/")) {
        if (!allowImages) {
          showToast("This harness does not support image attachments.", "error");
          continue;
        }
        try {
          const block = await readImageAsBase64(file);
          pendingAttachments.push(block);
          renderAttachments();
        } catch (err) {
          showToast(err.message || "Could not read image", "error");
        }
      } else {
        pendingAttachments.push({
          type: "pending_upload",
          file,
          name: file.name || "attachment",
        });
        renderAttachments();
      }
    }
  }

  async function doDraftSend() {
    if (creating || !ctx) return;
    const paneIdx = resolveIdx();
    const draft = ensurePaneDraft(paneIdx);
    const folder = (draft.folder || "").trim();
    if (!folder) {
      showToast("Choose a project folder above first.", "error");
      if (typeof opts.onNeedFolder === "function") opts.onNeedFolder();
      return;
    }
    const harness = draft.harness;
    if (!harness || !store.harnesses[harness]) {
      showToast("No available harness selected.", "error");
      return;
    }

    const text = textarea.value.trim();
    if (!text && pendingAttachments.length === 0) return;

    const savedText = textarea.value;
    const savedAttachments = pendingAttachments.slice();
    const draftSnapshot = {
      folder,
      harness,
      options: { ...(draft.options || {}) },
      blueprintId: draft.blueprintId || null,
    };

    creating = true;
    textarea.value = "";
    pendingAttachments.length = 0;
    historyCtrl.reset();
    autoResize();
    renderAttachments();
    update();

    try {
      await whileSending(() => ctx.createAndSendFromDraft(paneIdx, draftSnapshot, text, savedAttachments));
      if (text) {
        recordPromptHistory(text, folder);
      }
    } catch (err) {
      creating = false;
      if (err?.session) {
        // The chat is there and its message is not: the text waits in the box of that chat.
        const typedThere = unsentText(err.session);
        keepUnsent(err.session, typedThere ? `${savedText}\n\n${typedThere}` : savedText);
      } else if (!store.panes[paneIdx]?.session) {
        // Only restore if this pane is still a draft (create failed before switching to session)
        textarea.value = savedText;
        pendingAttachments.push(...savedAttachments);
        autoResize();
        renderAttachments();
        update();
      }
      showToast(err?.message || "Could not start session", "error");
    }
  }

  btnImg.addEventListener("click", () => {
    imgInput.value = "";
    imgInput.click();
  });
  imgInput.addEventListener("change", () => {
    if (imgInput.files && imgInput.files.length > 0) {
      addDraftFiles(Array.from(imgInput.files));
    }
  });

  btnFile.addEventListener("click", async () => {
    if (window.pywebview?.api?.pick_files) {
      try {
        const paths = await window.pywebview.api.pick_files();
        for (const p of paths || []) {
          pendingAttachments.push({ type: "file", path: String(p), name: folderName(String(p)) });
        }
        renderAttachments();
      } catch (err) {
        showToast(`File picker failed: ${err.message}`, "error");
      }
    } else {
      fileInput.value = "";
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files.length > 0) {
      addDraftFiles(Array.from(fileInput.files));
    }
  });

  textarea.addEventListener("input", () => {
    historyCtrl.reset();
    autoResize();
  });
  textarea.addEventListener("keydown", (e) => {
    if (e.isComposing) return;
    if (historyCtrl.handleKeyDown(e)) {
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      doDraftSend();
    }
  });

  textarea.addEventListener("paste", (e) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    const files = [];
    for (const item of items) {
      if (item.kind === "file") {
        const f = item.getAsFile();
        if (f) files.push(f);
      }
    }
    if (files.length > 0) {
      e.preventDefault();
      addDraftFiles(files);
    }
  });

  const paneEl = composerEl.closest(".pane") || composerEl;
  function onDragOver(e) {
    if (
      e.dataTransfer &&
      !isInternalDrag(e.dataTransfer) &&
      e.dataTransfer.types.includes("Files")
    ) {
      e.preventDefault();
      if (creating) {
        e.dataTransfer.dropEffect = "none";
        return;
      }
      e.dataTransfer.dropEffect = "copy";
      paneEl.classList.add("drag-over");
    }
  }
  function onDrop(e) {
    if (
      e.dataTransfer &&
      !isInternalDrag(e.dataTransfer) &&
      e.dataTransfer.files &&
      e.dataTransfer.files.length > 0
    ) {
      e.preventDefault();
      paneEl.classList.remove("drag-over");
      if (creating) return;
      addDraftFiles(Array.from(e.dataTransfer.files));
    }
  }
  paneEl.addEventListener("dragover", onDragOver);
  paneEl.addEventListener("drop", onDrop);

  actionBtn.addEventListener("click", doDraftSend);

  function update() {
    unsent.refill();
    const draft = ensurePaneDraft(resolveIdx());
    const hasHarnesses = Object.keys(store.harnesses || {}).length > 0;
    const caps = draft.harness ? store.harnesses[draft.harness]?.capabilities : null;
    const showStatusline = store.settings?.show_statusline !== false;

    const disabled = creating || !hasHarnesses;
    composerEl.classList.toggle("disabled", disabled);
    textarea.disabled = disabled;
    btnFile.disabled = disabled;
    btnImg.disabled = disabled || (caps && caps.images === false);
    actionBtn.disabled = disabled;
    actionBtn.textContent = creating ? "Starting…" : "Send";
    btnStatusToggle.classList.toggle("active", showStatusline);

    const selectedBp = draft.blueprintId
      ? (store.blueprints || []).find((b) => b.id === draft.blueprintId) || null
      : null;

    if (!hasHarnesses) {
      textarea.placeholder = "Connecting to harnesses…";
    } else if (selectedBp && draft.folder) {
      textarea.placeholder = `Message ${selectedBp.display_title || selectedBp.name} in ${folderName(draft.folder)}…`;
    } else if (selectedBp) {
      textarea.placeholder = `Pick a folder above to launch ${selectedBp.display_title || selectedBp.name}…`;
    } else if (draft.folder) {
      textarea.placeholder = `Start a fresh session in ${folderName(draft.folder)}…`;
    } else {
      textarea.placeholder = "Pick a folder above, then type your first message…";
    }

    const segments = formatStatuslineSegments({
      folder: draft.folder || "",
      gitBranch: null,
      harness: draft.harness || "",
      model: draft.options?.model || "",
      effort: draft.options?.effort || "",
      context: null,
      sessionDollars: null,
      sessionUnknownTurns: 0,
      isDraft: true,
      usageSummary: store.usageSummary,
      monthlySpendCap: store.settings?.monthly_spend_cap,
    });
    renderStatuslineInto(statuslineEl, segments, showStatusline);
    hintEl.hidden = showStatusline;
  }

  update();

  return {
    update,
    focus() {
      if (!textarea.disabled) textarea.focus();
    },
    setText(text) {
      historyCtrl.reset();
      textarea.value = String(text || "");
      autoResize();
      if (!textarea.disabled) textarea.focus();
    },
    unmount({ closed = false } = {}) {
      unsent.stop();
      // Closing the box throws its text away. Another chat opened in its place does not.
      if (closed) keepUnsent(boxKey, "");
      paneEl.removeEventListener("dragover", onDragOver);
      paneEl.removeEventListener("drop", onDrop);
    },
  };
}
