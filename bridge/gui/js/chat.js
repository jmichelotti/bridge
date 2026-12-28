// Chat stream renderer: keyed incremental DOM updates preserving scroll, open <details>, and card inputs.

import {
  store,
  folderName,
  formatElapsed,
  formatWhen,
  getIncarnation,
  hasBlockingRequest,
  showToast,
} from "./store.js";
import { renderMarkdown } from "./markdown.js";
import { renderDiff, diffStats } from "./diff.js";
import { renderRequestCard } from "./cards.js";
import { buildHelperCard, helperSignature, leadMessageParts, reportLines, waitingLabel } from "./helpers.js";
import { buildOfferCard, buildSortingCard, offerSignature } from "./offers.js";
import {
  renderAvatar,
  isActiveAgentState,
  setAvatarActive,
  applyBlueprintAccentVars,
} from "./avatar.js";

const OUTPUT_PREVIEW_LIMIT = 40000;
const AUTO_EXPAND_DIFF_MAX_LINES = 120;
const SETTLE_MS = 1000; // how long a record must be unchanged before its layout may be skipped
// Records whose layout may be skipped while out of view. Request cards are left out: they are
// scrolled to and few.
const SETTLING_KINDS = new Set(["user_message", "text", "thinking", "tool_started"]);
const CARDS = { helper_call: buildHelperCard, chat_offer: buildOfferCard, sorting_offer: buildSortingCard }; // each of them brings itself up to date

function truncateTelemetry(str, maxLen = 44) {
  const clean = String(str || "").replace(/\s+/g, " ").trim();
  if (!clean) return "";
  return clean.length > maxLen ? `${clean.slice(0, maxLen - 1)}…` : clean;
}

function formatToolStepLabel(record) {
  const data = record?.data || {};
  const name = String(data.name || "").trim();
  const lowName = name.toLowerCase();
  const shape = String(data.shape || "").toLowerCase();
  const inp = data.input && typeof data.input === "object" ? data.input : {};

  let cleanedTitle = String(data.title || "").trim();
  if (name && cleanedTitle) {
    if (cleanedTitle === name) cleanedTitle = "";
    else if (cleanedTitle.startsWith(`${name} `)) cleanedTitle = cleanedTitle.slice(name.length + 1).trim();
    else if (cleanedTitle.startsWith(`${name}: `)) cleanedTitle = cleanedTitle.slice(name.length + 2).trim();
  }

  const fileTarget =
    inp.file_path || inp.Path || inp.path || inp.TargetFile || inp.AbsolutePath || cleanedTitle;
  const cmdTarget = inp.command || inp.CommandLine || cleanedTitle;
  const searchTarget = inp.pattern || inp.Query || inp.Pattern || inp.glob || cleanedTitle;

  if (shape === "read" || /^(read|read_file|view_file|view_file_outline|cat)$/.test(lowName)) {
    const base = fileTarget ? folderName(String(fileTarget)) : "";
    return base ? `Reading ${truncateTelemetry(base, 36)}…` : "Reading files…";
  }
  if (
    shape === "edit" ||
    /^(edit|write|edit_file|write_file|replace_file_content|multi_replace_file_content|notebookedit)$/.test(
      lowName
    )
  ) {
    const base = fileTarget ? folderName(String(fileTarget)) : "";
    return base ? `Editing ${truncateTelemetry(base, 36)}…` : "Editing files…";
  }
  if (/^(grep|grep_search|glob|find_by_name|list_dir|search)$/.test(lowName)) {
    const q = truncateTelemetry(searchTarget, 34);
    return q ? `Searching ${q}…` : "Searching workspace…";
  }
  if (
    shape === "command" ||
    shape === "shell" ||
    /^(bash|powershell|run_command|shell|terminal)$/.test(lowName)
  ) {
    const firstLine = String(cmdTarget || "").split(/\r?\n/, 1)[0];
    const shortCmd = truncateTelemetry(firstLine, 42);
    return shortCmd ? `Running ${shortCmd}…` : "Running command…";
  }
  if (cleanedTitle) {
    const short = truncateTelemetry(cleanedTitle, 44);
    return short.endsWith("…") ? short : `${short}…`;
  }
  if (name) {
    return `Running ${truncateTelemetry(name, 36)}…`;
  }
  return "Running tool…";
}

function isCommandToolRecord(record) {
  const data = record?.data || {};
  const shape = String(data.shape || "").toLowerCase();
  const lowName = String(data.name || "").trim().toLowerCase();
  return (
    shape === "command" ||
    shape === "shell" ||
    /^(bash|powershell|run_command|shell|terminal)$/.test(lowName)
  );
}

function formatActivityLabel(activity, runningTool) {
  if (!activity || typeof activity !== "object") return "";
  if (activity.kind === "status" && typeof activity.status === "string" && activity.status.trim()) {
    const st = activity.status.trim().toLowerCase();
    if (st === "compacting") return "Compacting context…";
    if (st === "requesting") {
      return runningTool ? formatToolStepLabel(runningTool) : "Waiting for model…";
    }
    const nice = st.charAt(0).toUpperCase() + st.slice(1);
    return `${nice}…`;
  }
  if (activity.kind === "task_progress") {
    const desc = activity.description ? truncateTelemetry(activity.description, 44) : "";
    const tool = activity.last_tool_name ? truncateTelemetry(activity.last_tool_name, 20) : "";
    if (desc && tool) return `${desc} · ${tool}`;
    if (desc) return desc.endsWith("…") ? desc : `${desc}…`;
    if (tool) return `Running ${tool}…`;
  }
  return "";
}

function computeToolElapsedSeconds(record, activity, nowMs) {
  const toolId = record?.data?.tool_id || "";
  if (
    activity &&
    activity.kind === "tool_progress" &&
    typeof activity.elapsed_seconds === "number" &&
    Number.isFinite(activity.elapsed_seconds) &&
    (!activity.tool_use_id || !toolId || activity.tool_use_id === toolId)
  ) {
    const delta = Math.max(0, (nowMs - (activity.receivedAt || nowMs)) / 1000);
    return Math.max(0, Math.floor(activity.elapsed_seconds + delta));
  }
  const startedAt = record?._toolState?.startedAt;
  if (typeof startedAt === "number" && Number.isFinite(startedAt)) {
    return Math.max(0, Math.floor((nowMs - startedAt) / 1000));
  }
  return null;
}

function formatRunningToolStat(record, activity, nowMs) {
  const sec = computeToolElapsedSeconds(record, activity, nowMs);
  if (sec !== null) {
    return `running · ${formatElapsed(sec)}`;
  }
  return "running…";
}

export function deriveLiveProgress(log, summary, activity = null, nowMs = Date.now(), fallbackStartMs = null) {
  const state = summary?.state || "idle";
  const records = Array.isArray(log?.records) ? log.records : [];
  let runningTool = null;
  let toolCount = 0;

  for (let i = 0; i < records.length; i++) {
    const rec = records[i];
    if (rec && rec.kind === "tool_started") {
      toolCount++;
      if (!rec._toolState || rec._toolState.status === "running") {
        runningTool = rec;
      }
    }
  }

  let stepText = state === "starting" ? "Starting session…" : "Working…";
  const actLabel = formatActivityLabel(activity, runningTool);
  const helperLabel = waitingLabel(summary);
  if (helperLabel) {
    stepText = `${helperLabel}…`;
  } else if (actLabel) {
    stepText = actLabel;
  } else if (runningTool) {
    stepText = formatToolStepLabel(runningTool);
  } else if (activity?.kind === "tool_progress" && activity.tool_name) {
    stepText = `Running ${truncateTelemetry(activity.tool_name, 36)}…`;
  } else if (state === "working" && records.length > 0) {
    const latest = records[records.length - 1];
    if (latest.kind === "thinking") stepText = "Thinking…";
    else if (latest.kind === "text") stepText = "Drafting response…";
    else if (toolCount > 0) stepText = "Analyzing results…";
  }

  const startAnchor =
    typeof log?.turnStartedAt === "number" && Number.isFinite(log.turnStartedAt)
      ? log.turnStartedAt
      : typeof runningTool?._toolState?.startedAt === "number"
      ? runningTool._toolState.startedAt
      : typeof fallbackStartMs === "number"
      ? fallbackStartMs
      : nowMs;

  const turnElapsedSec = Math.max(0, Math.floor((nowMs - startAnchor) / 1000));
  const toolElapsedSec = runningTool
    ? computeToolElapsedSeconds(runningTool, activity, nowMs)
    : activity?.kind === "tool_progress" && typeof activity.elapsed_seconds === "number"
    ? Math.max(
        0,
        Math.floor(activity.elapsed_seconds + Math.max(0, (nowMs - (activity.receivedAt || nowMs)) / 1000))
      )
    : null;

  let elapsedText = formatElapsed(toolElapsedSec !== null ? toolElapsedSec : turnElapsedSec);
  if (toolElapsedSec !== null && turnElapsedSec > toolElapsedSec + 2) {
    elapsedText = `${formatElapsed(toolElapsedSec)} · turn ${formatElapsed(turnElapsedSec)}`;
  }

  let proofText = "";
  if (helperLabel) {
    proofText = "helper at work";
  } else if (activity?.kind === "tool_progress") {
    const ageSec = Math.max(0, Math.floor((nowMs - (activity.receivedAt || nowMs)) / 1000));
    proofText =
      ageSec <= 1
        ? "heartbeat just now"
        : ageSec < 60
        ? `heartbeat ${ageSec}s ago`
        : `heartbeat ${formatElapsed(ageSec)} ago`;
  } else if (activity?.kind === "task_progress") {
    const ageSec = Math.max(0, Math.floor((nowMs - (activity.receivedAt || nowMs)) / 1000));
    proofText = ageSec <= 1 ? "task update just now" : `task update ${ageSec}s ago`;
  } else if (activity?.kind === "status" && activity.status === "compacting") {
    proofText = "compacting conversation";
  } else if (runningTool) {
    proofText = isCommandToolRecord(runningTool)
      ? "waiting for command output"
      : "running tool";
  } else if (log?.lastEventKind === "text" || log?.lastEventKind === "thinking") {
    const recAgeMs = log.lastRecordReceivedAt != null ? Math.max(0, nowMs - log.lastRecordReceivedAt) : 0;
    if (recAgeMs <= 4000) {
      proofText = "streaming";
    } else {
      const quietSec = Math.floor(recAgeMs / 1000);
      proofText = `last update ${quietSec < 60 ? `${quietSec}s` : formatElapsed(quietSec)} ago`;
    }
  } else if (state === "starting") {
    proofText = "initializing harness";
  } else {
    proofText = "waiting for response";
  }

  return {
    stepText,
    proofText,
    elapsedText,
    turnElapsedSec,
    toolElapsedSec,
    runningTool,
  };
}

export function deriveAgentTelemetry(log, summary, activity = null) {
  const state = summary?.state || "idle";
  const records = Array.isArray(log?.records) ? log.records : [];
  let toolCount = 0;
  let runningTool = null;

  for (let i = 0; i < records.length; i++) {
    const rec = records[i];
    if (rec && rec.kind === "tool_started") {
      toolCount++;
      if (!rec._toolState || rec._toolState.status === "running") {
        runningTool = rec;
      }
    }
  }

  const running = isActiveAgentState(state);
  if (state === "starting") {
    return {
      mode: "expanded",
      text: runningTool ? formatToolStepLabel(runningTool) : "Starting agent…",
      active: true,
      running: true,
      toolCount,
    };
  }
  if (state === "working") {
    let text = "Working…";
    const actLabel = formatActivityLabel(activity, runningTool);
    if (actLabel) {
      text = actLabel;
    } else if (runningTool) {
      text = formatToolStepLabel(runningTool);
    } else if (records.length > 0) {
      const latest = records[records.length - 1];
      if (latest.kind === "thinking") text = "Thinking…";
      else if (latest.kind === "text") text = "Drafting response…";
      else if (toolCount > 0) text = "Analyzing results…";
    }
    return {
      mode: "expanded",
      text,
      active: true,
      running: true,
      toolCount,
    };
  }
  if (state === "waiting") {
    return {
      mode: "expanded",
      text: "Waiting for your input",
      active: true,
      running: false,
      toolCount,
    };
  }
  if (state === "stopped") {
    return { mode: "collapsed", text: "Stopped", active: false, running: false, toolCount };
  }
  if (state === "failed") {
    return { mode: "collapsed", text: "Failed", active: false, running: false, toolCount };
  }
  const idleText =
    toolCount > 0 ? `Ready · ${toolCount} ${toolCount === 1 ? "step" : "steps"}` : "Ready";
  return { mode: "collapsed", text: idleText, active: false, running, toolCount };
}

function isSafeImageMediaType(mt) {
  return typeof mt === "string" && /^image\/[a-z0-9.+-]+$/i.test(mt);
}

function buildUserMessageEl(record, summary, log) {
  let blocks = Array.isArray(record.data?.blocks) ? record.data.blocks : [];
  const wrap = document.createElement("div");
  wrap.className = "msg-user";
  for (const line of reportLines(record.data, log)) wrap.appendChild(line);
  if (record.data?.origin === "report") {
    wrap.classList.add("from-report");
    return wrap;
  }

  let folded = [];
  if (record.data?.origin === "lead") {
    const parts = leadMessageParts(summary, blocks);
    wrap.classList.add("from-lead");
    wrap.appendChild(parts.from);
    folded = parts.rest;
    blocks = blocks.slice(0, 1);
  }

  const textParts = blocks.filter((b) => b.type === "text" && b.text).map((b) => String(b.text));
  const attachments = blocks.filter((b) => b.type === "image" || b.type === "file");

  if (textParts.length > 0 || attachments.length === 0) {
    const line = document.createElement("div");
    line.className = "msg-user-line";
    const chev = document.createElement("span");
    chev.className = "prompt-chevron";
    chev.textContent = ">";
    const body = document.createElement("span");
    body.textContent = textParts.join("\n");
    line.appendChild(chev);
    line.appendChild(body);
    wrap.appendChild(line);
  }

  if (attachments.length > 0) {
    const row = document.createElement("div");
    row.className = "msg-attachments";
    for (const att of attachments) {
      if (att.type === "image" && isSafeImageMediaType(att.media_type) && att.data) {
        const img = document.createElement("img");
        img.className = "msg-img-thumb";
        img.src = `data:${att.media_type};base64,${att.data}`;
        img.alt = "Attached image";
        row.appendChild(img);
      } else if (att.type === "file" && att.path) {
        const chip = document.createElement("span");
        chip.className = "attach-chip";
        chip.textContent = folderName(att.path);
        chip.title = att.path;
        row.appendChild(chip);
      }
    }
    wrap.appendChild(row);
  }

  for (const part of folded) wrap.appendChild(part);
  return wrap;
}

function buildTextEl(record, mdOpts, onUniversalHandoff) {
  const el = document.createElement("div");
  el.className = "msg-assistant";

  const contentEl = document.createElement("div");
  contentEl.className = "msg-assistant-content";
  const initialText = String(record.data?.text || "");
  contentEl.appendChild(renderMarkdown(initialText, mdOpts));
  el.appendChild(contentEl);

  const stateRef = { text: initialText };

  const actionsBar = document.createElement("div");
  actionsBar.className = "msg-assistant-actions";
  actionsBar.hidden = !initialText.trim();

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "msg-action-btn msg-action-copy";
  copyBtn.textContent = "Copy";
  copyBtn.title = "Copy message text";
  copyBtn.addEventListener("click", () => {
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard
        .writeText(stateRef.text)
        .then(() => {
          copyBtn.textContent = "Copied";
          setTimeout(() => {
            copyBtn.textContent = "Copy";
          }, 1400);
        })
        .catch(() => {
          showToast("Could not copy to clipboard", "error");
        });
    }
  });

  const sep = document.createElement("span");
  sep.className = "msg-action-sep";
  sep.setAttribute("aria-hidden", "true");
  sep.textContent = "·";

  const handoffBtn = document.createElement("button");
  handoffBtn.type = "button";
  handoffBtn.className = "msg-action-btn msg-action-handoff";
  handoffBtn.textContent = "Hand off to fresh session…";
  handoffBtn.title = "Launch a fresh session pre-filled with this message";
  if (typeof onUniversalHandoff === "function") {
    handoffBtn.addEventListener("click", () => {
      onUniversalHandoff(stateRef.text);
    });
  } else {
    handoffBtn.disabled = true;
  }

  actionsBar.appendChild(copyBtn);
  actionsBar.appendChild(sep);
  actionsBar.appendChild(handoffBtn);
  el.appendChild(actionsBar);

  return {
    el,
    updateText(nextText, nextMdOpts) {
      stateRef.text = String(nextText || "");
      contentEl.textContent = "";
      contentEl.appendChild(renderMarkdown(stateRef.text, nextMdOpts));
      actionsBar.hidden = !stateRef.text.trim();
    },
  };
}

function buildThinkingEl(record) {
  const details = document.createElement("details");
  details.className = "thinking-block";
  const summary = document.createElement("summary");
  summary.textContent = "Thinking";
  const body = document.createElement("div");
  body.className = "thinking-body";
  body.textContent = record.data?.text || "";
  details.appendChild(summary);
  details.appendChild(body);
  return details;
}

function updateToolDetails(detailsEl, record, userToggledRef, activity = null) {
  const data = record.data || {};
  const st = record._toolState || { status: "running", output: null, diff: null };

  // Summary
  let summaryEl = detailsEl.querySelector(":scope > summary");
  if (!summaryEl) {
    summaryEl = document.createElement("summary");
    detailsEl.appendChild(summaryEl);
  }
  summaryEl.textContent = "";

  const dot = document.createElement("span");
  dot.className = `tool-dot ${st.status || "running"}`;
  summaryEl.appendChild(dot);

  const nameSpan = document.createElement("span");
  nameSpan.className = "tool-name";
  nameSpan.textContent = data.name || "Tool";
  summaryEl.appendChild(nameSpan);

  const targetSpan = document.createElement("span");
  targetSpan.className = "tool-target";
  const toolName = String(data.name || "");
  let targetText = String(data.title || "");
  if (toolName && targetText) {
    if (targetText === toolName) {
      targetText = "";
    } else if (targetText.startsWith(`${toolName} `)) {
      targetText = targetText.slice(toolName.length + 1);
    } else if (targetText.startsWith(`${toolName}: `)) {
      targetText = targetText.slice(toolName.length + 2);
    }
  }
  targetSpan.textContent =
    targetText ||
    data.input?.command ||
    data.input?.CommandLine ||
    data.input?.path ||
    data.input?.Path ||
    data.input?.file_path ||
    "";
  targetSpan.title = targetSpan.textContent;
  summaryEl.appendChild(targetSpan);

  const statsSpan = document.createElement("span");
  statsSpan.className = "tool-stats";
  let diffChangeLines = 0;
  if (st.diff) {
    const { adds, dels } = diffStats(st.diff);
    diffChangeLines = adds + dels;
    const addEl = document.createElement("span");
    addEl.className = "stat-add";
    addEl.textContent = `+${adds}`;
    const delEl = document.createElement("span");
    delEl.className = "stat-del";
    delEl.textContent = `-${dels}`;
    statsSpan.appendChild(addEl);
    statsSpan.appendChild(delEl);
  } else if (st.status === "running") {
    statsSpan.classList.add("is-running");
    statsSpan.textContent = formatRunningToolStat(record, activity, Date.now());
  } else if (st.status === "failed") {
    statsSpan.textContent = "failed";
  } else if (st.output) {
    const outStr = String(st.output);
    if (outStr.length > OUTPUT_PREVIEW_LIMIT) {
      const kb = outStr.length / 1024;
      statsSpan.textContent = kb >= 1024 ? `${(kb / 1024).toFixed(1)} MB` : `${Math.round(kb)} KB`;
    } else {
      const trimmed = outStr.endsWith("\n") ? outStr.slice(0, -1) : outStr;
      let lineCount = 1;
      for (let i = 0; i < trimmed.length; i++) {
        if (trimmed.charCodeAt(i) === 10) lineCount++;
      }
      statsSpan.textContent = lineCount === 1 ? "1 line" : `${lineCount} lines`;
    }
  }
  summaryEl.appendChild(statsSpan);

  // Body (diff + output) — lazily mounted only while <details> is open to keep
  // DOM & Chromium accessibility tree small across long coding sessions.
  let bodyWrap = detailsEl.querySelector(":scope > .tool-body-wrap");
  if (!bodyWrap) {
    bodyWrap = document.createElement("div");
    bodyWrap.className = "tool-body-wrap";
    detailsEl.appendChild(bodyWrap);
  }

  userToggledRef.record = record;
  userToggledRef.bodyDirty = true;

  if (st.diff && !userToggledRef.toggled && !detailsEl.open && diffChangeLines <= AUTO_EXPAND_DIFF_MAX_LINES) {
    userToggledRef.programmatic = true;
    detailsEl.open = true;
  }

  if (detailsEl.open) {
    populateToolBody(bodyWrap, record);
    userToggledRef.bodyDirty = false;
  } else if (bodyWrap.childNodes.length > 0) {
    bodyWrap.textContent = "";
  }
}

function populateToolBody(bodyWrap, record) {
  const data = record.data || {};
  const st = record._toolState || { status: "running", output: null, diff: null };
  bodyWrap.textContent = "";

  if (st.diff) {
    bodyWrap.appendChild(renderDiff(st.diff));
  }

  if (st.output != null && String(st.output).length > 0) {
    const fullStr = String(st.output);
    const outEl = document.createElement("div");
    outEl.className = "tool-output";
    if (fullStr.length > OUTPUT_PREVIEW_LIMIT) {
      outEl.textContent = fullStr.slice(0, OUTPUT_PREVIEW_LIMIT) + "\n… [truncated]";
      bodyWrap.appendChild(outEl);

      const moreBar = document.createElement("div");
      moreBar.className = "tool-output-more";
      const note = document.createElement("span");
      note.textContent = `Showing first ${OUTPUT_PREVIEW_LIMIT.toLocaleString()} of ${fullStr.length.toLocaleString()} characters`;
      const showBtn = document.createElement("button");
      showBtn.type = "button";
      showBtn.className = "pane-win-btn";
      showBtn.textContent = "Show all";
      showBtn.addEventListener("click", () => {
        outEl.textContent = fullStr;
        moreBar.remove();
      });
      moreBar.appendChild(note);
      moreBar.appendChild(showBtn);
      bodyWrap.appendChild(moreBar);
    } else {
      outEl.textContent = fullStr;
      bodyWrap.appendChild(outEl);
    }
  } else if (!st.diff) {
    const outEl = document.createElement("div");
    outEl.className = "tool-output";
    if (data.input && Object.keys(data.input).length > 0) {
      try {
        outEl.textContent = JSON.stringify(data.input, null, 2);
      } catch (_) {
        outEl.textContent = st.status === "running" ? "Running…" : "(no output)";
      }
    } else {
      outEl.textContent = st.status === "running" ? "Running…" : "(no output)";
    }
    bodyWrap.appendChild(outEl);
  }
}

function buildToolItem(record, activity = null) {
  const wrap = document.createElement("div");
  wrap.className = "tool-item-wrap";
  wrap.dataset.toolId = record.data?.tool_id || "";

  const details = document.createElement("details");
  details.className = "tool-row";
  const userToggledRef = {
    toggled: false,
    programmatic: false,
    record,
    bodyDirty: true,
  };
  details.addEventListener("toggle", () => {
    const bodyWrap = details.querySelector(":scope > .tool-body-wrap");
    if (details.open) {
      if (bodyWrap && userToggledRef.bodyDirty && userToggledRef.record) {
        populateToolBody(bodyWrap, userToggledRef.record);
        userToggledRef.bodyDirty = false;
      }
    } else if (bodyWrap && bodyWrap.childNodes.length > 0) {
      bodyWrap.textContent = "";
      userToggledRef.bodyDirty = true;
    }

    if (userToggledRef.programmatic) {
      userToggledRef.programmatic = false;
      return;
    }
    userToggledRef.toggled = true;
  });

  updateToolDetails(details, record, userToggledRef, activity);

  const childrenWrap = document.createElement("div");
  childrenWrap.className = "nested-children";
  childrenWrap.hidden = true;

  wrap.appendChild(details);
  wrap.appendChild(childrenWrap);
  return { wrap, details, childrenWrap, userToggledRef };
}

function buildErrorEl(record) {
  const limit = record.data?.limit; // a used-up plan limit: something to wait for, nothing that broke
  const card = document.createElement("div");
  card.className = limit ? "error-card limit-card" : "error-card";

  const title = document.createElement("div");
  title.className = "error-title";
  title.textContent = limit ? "Plan limit" : "Error";
  card.appendChild(title);

  const msg = document.createElement("div");
  msg.className = "error-msg";
  msg.textContent = record.data?.message || "Unknown error";
  if (limit?.resets_at) msg.textContent += ` It starts anew at ${formatWhen(limit.resets_at)}.`;
  card.appendChild(msg);

  if (record.data && record.data.raw !== undefined && record.data.raw !== null) {
    const details = document.createElement("details");
    details.className = "error-raw";
    const sum = document.createElement("summary");
    sum.textContent = "Raw payload";
    const pre = document.createElement("pre");
    try {
      pre.textContent =
        typeof record.data.raw === "string"
          ? record.data.raw
          : JSON.stringify(record.data.raw, null, 2);
    } catch (_) {
      pre.textContent = String(record.data.raw);
    }
    details.appendChild(sum);
    details.appendChild(pre);
    card.appendChild(details);
  }

  return card;
}

function buildDividerEl(record) {
  const div = document.createElement("div");
  div.className = "history-divider";
  div.textContent = record.data?.how === "compact" ? "Context compacted" : "History cleared";
  return div;
}

function buildTurnNoteEl(record) {
  const div = document.createElement("div");
  const ended = record.data?.ended || "normal";
  if (record.data?.limit) return null; // the limit's own card has said why the turn ended
  div.className = "turn-note" + (ended === "failed" ? " failed" : "");
  div.textContent = ended === "interrupted" ? "Turn interrupted." : "Turn failed.";
  return div;
}

function summarizeBlocks(blocks) {
  const parts = [];
  for (const b of blocks || []) {
    if (b.type === "text" && b.text) parts.push(String(b.text));
    else if (b.type === "image") parts.push("[image]");
    else if (b.type === "file") parts.push(`[file: ${folderName(b.path)}]`);
  }
  return parts.join(" ") || "(empty message)";
}

export function mountChat(chatEl, sessionId, ctx) {
  chatEl.textContent = "";

  const rendered = new Map(); // key -> { el, updatedSeq, kind, ... }
  const toolContainers = new Map(); // tool_id -> childrenWrap
  const undrawn = new Set(); // the keys of what could not be drawn, so that it is said once
  let bannerEl = null;
  let bannerAvatarEl = null;
  let bannerStepEl = null;
  let bannerElapsedEl = null;
  let bannerBpSig = "";
  let activityEl = null;
  let activityStepEl = null;
  let activityMetaEl = null;
  let activityElapsedEl = null;
  let emptyEl = null;
  let queuedEl = null;
  let interruptingQueuedSeq = null;
  let lastLogVersion = -1;
  let lastSummaryState = null;
  let lastActivitySig = "";
  let lastHelperSig = "";
  let lastPromptOutput = null;
  let lastLogRef = null;
  let stickToBottom = true;
  let pendingScrollToBottom = true;
  let tickTimer = null;
  let workingFallbackStartMs = null;
  const unsettled = new Map(); // new or changed record -> when it last changed
  let settleTimer = null;

  // Lay a record out in full while it changes (see .is-settled).
  function unsettle(el) {
    let top = el;
    while (top && top.parentNode !== chatEl) top = top.parentNode;
    if (!top) return;
    if (top.classList.contains("is-settled")) top.classList.remove("is-settled");
    unsettled.set(top, Date.now());
  }

  function stopSettling() {
    clearTimeout(settleTimer);
    settleTimer = null;
    unsettled.clear();
  }

  // Once a record has been quiet for a while its height is known, so its layout may be skipped.
  // Waiting also keeps a streaming reply from switching back and forth on every update.
  function queueSettle() {
    if (settleTimer !== null || unsettled.size === 0) return;
    settleTimer = setTimeout(settle, SETTLE_MS);
    if (typeof settleTimer?.unref === "function") settleTimer.unref();
  }

  function settle() {
    settleTimer = null;
    const visible = () => chatEl.isConnected && chatEl.clientHeight > 0;
    if (typeof requestAnimationFrame !== "function" || !visible()) return; // next update retries
    const cutoff = Date.now() - SETTLE_MS;
    // The first frame lays out anything still pending; by the second its height is remembered.
    requestAnimationFrame(() => {
      const wasVisible = visible();
      requestAnimationFrame(() => {
        if (wasVisible && visible()) {
          for (const [el, changedAt] of unsettled) {
            if (changedAt > cutoff) continue;
            unsettled.delete(el);
            el.classList.add("is-settled");
          }
        }
        queueSettle();
      });
    });
  }

  function resolvePaneIndexForSession() {
    if (store.panes[store.focusedPane]?.session === sessionId) {
      return store.focusedPane;
    }
    const idx = store.panes.findIndex((p) => p.session === sessionId);
    return idx !== -1 ? idx : store.focusedPane;
  }

  function triggerHandoff(promptText, { fromPromptCard = false } = {}) {
    if (!ctx || typeof ctx.openHandoffModal !== "function") return;
    const summary = store.sessions.get(sessionId);
    ctx.openHandoffModal({
      promptText: String(promptText || ""),
      sourceSessionId: sessionId,
      sourceTitle:
        summary?.title || (summary?.folder ? folderName(summary.folder) : sessionId),
      sourceHarness: summary?.harness || "",
      folder: summary?.folder || store.lastFolder || "",
      targetPaneIndex: resolvePaneIndexForSession(),
      fromPromptCard,
    });
  }

  function getMarkdownOpts(summary) {
    const outputKind = String(summary?.blueprint?.output_kind || "").toLowerCase();
    return {
      promptOutput: outputKind === "prompt",
      onHandoff:
        ctx && typeof ctx.openHandoffModal === "function"
          ? (promptText) => triggerHandoff(promptText, { fromPromptCard: true })
          : null,
    };
  }

  function onScroll() {
    if (chatEl.isConnected && chatEl.clientHeight > 0) {
      stickToBottom = chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 64;
    }
  }
  chatEl.addEventListener("scroll", onScroll, { passive: true });

  function clearAll() {
    chatEl.textContent = "";
    for (const entry of rendered.values()) entry.dispose?.();
    rendered.clear();
    toolContainers.clear();
    stopSettling();
    bannerEl = null;
    bannerAvatarEl = null;
    bannerStepEl = null;
    bannerElapsedEl = null;
    bannerBpSig = "";
    activityEl = null;
    activityStepEl = null;
    activityMetaEl = null;
    activityElapsedEl = null;
    emptyEl = null;
    queuedEl = null;
    interruptingQueuedSeq = null;
  }

  function stopTickTimer() {
    if (tickTimer !== null) {
      clearInterval(tickTimer);
      tickTimer = null;
    }
  }

  function tickRunningDisplays() {
    const log = store.logs.get(sessionId);
    const summary = store.sessions.get(sessionId);
    if (!summary || (summary.state !== "working" && summary.state !== "starting")) {
      stopTickTimer();
      workingFallbackStartMs = null;
      return;
    }
    const nowMs = Date.now();
    const activity = store.activities.get(sessionId) || null;
    const progress = deriveLiveProgress(log, summary, activity, nowMs, workingFallbackStartMs);

    if (activityEl) {
      if (activityStepEl && activityStepEl.textContent !== progress.stepText) {
        activityStepEl.textContent = progress.stepText;
        activityStepEl.title = progress.stepText;
      }
      if (activityMetaEl && activityMetaEl.textContent !== progress.proofText) {
        activityMetaEl.textContent = progress.proofText;
      }
      if (activityElapsedEl && activityElapsedEl.textContent !== progress.elapsedText) {
        activityElapsedEl.textContent = progress.elapsedText;
      }
    }

    if (bannerElapsedEl && bannerEl && bannerEl.classList.contains("is-running")) {
      const turnText = formatElapsed(progress.turnElapsedSec);
      bannerElapsedEl.hidden = false;
      if (bannerElapsedEl.textContent !== turnText) {
        bannerElapsedEl.textContent = turnText;
      }
    }

    // Mutate running tool-row .tool-stats in place
    for (const entry of rendered.values()) {
      if (entry.kind !== "tool_started" || !entry.details || !entry.record) continue;
      const st = entry.record._toolState;
      if (st && st.status === "running") {
        const statsEl = entry.details.querySelector(".tool-stats");
        if (statsEl) {
          const nextStat = formatRunningToolStat(entry.record, activity, nowMs);
          if (statsEl.textContent !== nextStat) {
            statsEl.textContent = nextStat;
          }
        }
      }
    }
  }

  function syncTickTimer(summary) {
    const active = Boolean(
      summary && (summary.state === "working" || summary.state === "starting")
    );
    if (active) {
      if (workingFallbackStartMs === null) {
        workingFallbackStartMs = Date.now();
      }
      if (tickTimer === null) {
        tickTimer = setInterval(tickRunningDisplays, 1000);
        if (tickTimer && typeof tickTimer.unref === "function") {
          tickTimer.unref();
        }
      }
    } else {
      workingFallbackStartMs = null;
      stopTickTimer();
    }
  }

  function updateActivityBar(log, summary) {
    const active = Boolean(
      summary && (summary.state === "working" || summary.state === "starting")
    );
    if (!active) {
      if (activityEl) {
        activityEl.remove();
        activityEl = null;
        activityStepEl = null;
        activityMetaEl = null;
        activityElapsedEl = null;
      }
      return;
    }

    if (workingFallbackStartMs === null) {
      workingFallbackStartMs = Date.now();
    }

    const activity = store.activities.get(sessionId) || null;
    const progress = deriveLiveProgress(log, summary, activity, Date.now(), workingFallbackStartMs);

    if (!activityEl) {
      activityEl = document.createElement("div");
      activityEl.className = "chat-activity-bar";
      activityEl.setAttribute("role", "status");
      activityEl.setAttribute("aria-live", "polite");

      const scan = document.createElement("div");
      scan.className = "chat-activity-scan";
      scan.setAttribute("aria-hidden", "true");

      const spinner = document.createElement("span");
      spinner.className = "chat-activity-spinner";
      spinner.setAttribute("aria-hidden", "true");

      const body = document.createElement("div");
      body.className = "chat-activity-body";

      activityStepEl = document.createElement("span");
      activityStepEl.className = "chat-activity-step";
      activityMetaEl = document.createElement("span");
      activityMetaEl.className = "chat-activity-meta";
      body.appendChild(activityStepEl);
      body.appendChild(activityMetaEl);

      activityElapsedEl = document.createElement("span");
      activityElapsedEl.className = "chat-activity-elapsed";

      activityEl.appendChild(scan);
      activityEl.appendChild(spinner);
      activityEl.appendChild(body);
      activityEl.appendChild(activityElapsedEl);
    }

    activityStepEl.textContent = progress.stepText;
    activityStepEl.title = progress.stepText;
    activityMetaEl.textContent = progress.proofText;
    activityElapsedEl.textContent = progress.elapsedText;

    // Pin immediately before .queued-bubble (if queued), else at the bottom of chatEl
    if (queuedEl && queuedEl.parentNode === chatEl) {
      if (activityEl.parentNode !== chatEl || activityEl.nextSibling !== queuedEl) {
        chatEl.insertBefore(activityEl, queuedEl);
      }
    } else if (chatEl.lastElementChild !== activityEl) {
      chatEl.appendChild(activityEl);
    }
  }

  function updateAgentBanner(log, summary) {
    const bp = summary?.blueprint && typeof summary.blueprint === "object" ? summary.blueprint : null;
    if (!bp) {
      if (bannerEl) {
        bannerEl.remove();
        bannerEl = null;
        bannerAvatarEl = null;
        bannerStepEl = null;
        bannerElapsedEl = null;
        bannerBpSig = "";
      }
      return;
    }

    const activity = store.activities.get(sessionId) || null;
    const telemetry = deriveAgentTelemetry(log, summary, activity);
    const bpSig = JSON.stringify([
      bp.id || "",
      bp.title || bp.name || "",
      bp.tagline || "",
      bp.source || "",
      bp.avatar?.kind || "",
      bp.avatar?.value || "",
      bp.avatar?.color || "",
    ]);

    if (!bannerEl || bpSig !== bannerBpSig) {
      if (bannerEl) bannerEl.remove();
      bannerBpSig = bpSig;

      bannerEl = document.createElement("div");
      bannerEl.className = "agent-banner";
      bannerEl.setAttribute("role", "status");
      bannerEl.setAttribute("aria-live", "polite");
      applyBlueprintAccentVars(bannerEl, bp.avatar);

      const scan = document.createElement("div");
      scan.className = "agent-banner-scan";
      scan.setAttribute("aria-hidden", "true");
      bannerEl.appendChild(scan);

      const mainRow = document.createElement("div");
      mainRow.className = "agent-banner-main";

      bannerAvatarEl = renderAvatar(bp.avatar, {
        size: "sm",
        active: telemetry.running,
        className: "agent-banner-avatar",
      });
      mainRow.appendChild(bannerAvatarEl);

      const info = document.createElement("div");
      info.className = "agent-banner-info";

      const titleRow = document.createElement("div");
      titleRow.className = "agent-banner-title-row";
      const titleEl = document.createElement("span");
      titleEl.className = "agent-banner-title";
      titleEl.textContent = bp.title || bp.name || "Agent";
      titleRow.appendChild(titleEl);

      if (bp.source) {
        const srcTag = document.createElement("span");
        srcTag.className = `agent-banner-source ${bp.source}`;
        srcTag.textContent =
          bp.source === "builtin" ? "Built-in" : bp.source === "repo" ? "Repo" : "Library";
        titleRow.appendChild(srcTag);
      }
      info.appendChild(titleRow);

      if (bp.tagline) {
        const tagEl = document.createElement("div");
        tagEl.className = "agent-banner-tagline";
        tagEl.textContent = bp.tagline;
        info.appendChild(tagEl);
      }
      mainRow.appendChild(info);

      const telWrap = document.createElement("div");
      telWrap.className = "agent-banner-telemetry";
      const dot = document.createElement("span");
      dot.className = "agent-banner-dot";
      dot.setAttribute("aria-hidden", "true");
      bannerStepEl = document.createElement("span");
      bannerStepEl.className = "agent-banner-step";
      bannerElapsedEl = document.createElement("span");
      bannerElapsedEl.className = "agent-banner-elapsed";
      bannerElapsedEl.hidden = true;
      telWrap.appendChild(dot);
      telWrap.appendChild(bannerStepEl);
      telWrap.appendChild(bannerElapsedEl);
      mainRow.appendChild(telWrap);

      bannerEl.appendChild(mainRow);
    }

    // Mutate state classes & telemetry text in place so animations never reset mid-stream
    bannerEl.classList.toggle("is-running", telemetry.running);
    bannerEl.classList.toggle("is-waiting", summary?.state === "waiting");
    bannerEl.classList.toggle("is-collapsed", telemetry.mode === "collapsed");
    setAvatarActive(bannerAvatarEl, telemetry.running);
    if (bannerStepEl && bannerStepEl.textContent !== telemetry.text) {
      bannerStepEl.textContent = telemetry.text;
      bannerStepEl.title = telemetry.text;
    }
    if (bannerElapsedEl) {
      if (telemetry.running) {
        const progress = deriveLiveProgress(log, summary, activity, Date.now(), workingFallbackStartMs);
        bannerElapsedEl.hidden = false;
        bannerElapsedEl.textContent = formatElapsed(progress.turnElapsedSec);
      } else {
        bannerElapsedEl.hidden = true;
        bannerElapsedEl.textContent = "";
      }
    }

    // Keep banner pinned at the top of chatEl
    if (chatEl.firstChild !== bannerEl) {
      if (typeof chatEl.insertBefore === "function" && chatEl.firstChild) {
        chatEl.insertBefore(bannerEl, chatEl.firstChild);
      } else {
        chatEl.appendChild(bannerEl);
      }
    }
  }

  function recordKey(rec, idx) {
    if (rec.kind === "tool_started") return `tool:${rec.seq ?? idx}:${rec.data?.tool_id || ""}`;
    if (rec.kind === "request_opened") return `req:${rec.seq ?? idx}:${rec.data?.request_id || ""}`;
    return `rec:${rec.seq ?? idx}:${rec.kind}`;
  }

  function syncShortcutTarget() {
    const cards = chatEl.querySelectorAll(".req-card");
    let foundFirstOpen = false;
    for (const c of cards) {
      const isOpen = !c.classList.contains("resolved");
      const isTarget = isOpen && !foundFirstOpen;
      if (isTarget) foundFirstOpen = true;
      c.classList.toggle("is-shortcut-target", isTarget);
    }
  }

  function updateQueuedBubble(log, summary) {
    if (!log || !log.queued) {
      interruptingQueuedSeq = null;
      if (queuedEl) {
        queuedEl.remove();
        queuedEl = null;
      }
      return;
    }

    const qSeq = log.queued.seq ?? 0;
    const isWorking = summary?.state === "working";
    if (!isWorking || (interruptingQueuedSeq !== null && interruptingQueuedSeq !== qSeq)) {
      interruptingQueuedSeq = null;
    }

    const blocking = hasBlockingRequest(sessionId);
    const isLive = Boolean(
      summary &&
      summary.state !== "starting" &&
      summary.state !== "stopped" &&
      summary.state !== "failed"
    );
    const isInterrupting = isWorking && interruptingQueuedSeq === qSeq;
    const canSendNow = isLive && !blocking && !isInterrupting;

    if (!queuedEl) {
      queuedEl = document.createElement("div");
      queuedEl.className = "queued-bubble";

      const textWrap = document.createElement("div");
      textWrap.className = "queued-text";
      const lbl = document.createElement("span");
      lbl.className = "queued-label";
      lbl.textContent = "Queued";
      const preview = document.createElement("span");
      preview.className = "queued-preview";
      textWrap.appendChild(lbl);
      textWrap.appendChild(preview);

      const actWrap = document.createElement("div");
      actWrap.className = "queued-actions";

      const sendBtn = document.createElement("button");
      sendBtn.type = "button";
      sendBtn.className = "btn queued-send-btn";
      sendBtn.textContent = "Send now";
      sendBtn.addEventListener("click", async () => {
        const curSummary = store.sessions.get(sessionId);
        const curLog = store.logs.get(sessionId);
        const wasWorking = curSummary?.state === "working";
        if (wasWorking && curLog?.queued) {
          interruptingQueuedSeq = curLog.queued.seq ?? 0;
          sendBtn.textContent = "Interrupting…";
        }
        sendBtn.disabled = true;
        try {
          await ctx.ws.call("send_queued", {
            session: sessionId,
            incarnation: getIncarnation(sessionId),
          });
        } catch (err) {
          interruptingQueuedSeq = null;
          showToast(err.message || "Could not send queued message", "error");
          updateQueuedBubble(store.logs.get(sessionId), store.sessions.get(sessionId));
        }
      });

      const discardBtn = document.createElement("button");
      discardBtn.type = "button";
      discardBtn.className = "btn btn-ghost queued-discard-btn";
      discardBtn.textContent = "Discard";
      discardBtn.addEventListener("click", async () => {
        discardBtn.disabled = true;
        interruptingQueuedSeq = null;
        try {
          await ctx.ws.call("discard_queued", {
            session: sessionId,
            incarnation: getIncarnation(sessionId),
          });
        } catch (err) {
          showToast(err.message || "Could not discard queued message", "error");
        } finally {
          if (discardBtn.isConnected) discardBtn.disabled = false;
        }
      });

      actWrap.appendChild(sendBtn);
      actWrap.appendChild(discardBtn);
      queuedEl.appendChild(textWrap);
      queuedEl.appendChild(actWrap);
    }

    queuedEl.querySelector(".queued-preview").textContent = summarizeBlocks(log.queued.blocks);
    const sendBtn = queuedEl.querySelector(".queued-send-btn");
    sendBtn.disabled = !canSendNow;
    sendBtn.textContent = isInterrupting ? "Interrupting…" : "Send now";
    if (isInterrupting) {
      sendBtn.title = "Interrupting current turn before sending queued message…";
    } else if (canSendNow && isWorking) {
      sendBtn.title = "Interrupt current turn and send this message now";
    } else if (canSendNow) {
      sendBtn.title = "Send queued message now";
    } else if (blocking) {
      sendBtn.title = "Answer the open request first";
    } else {
      sendBtn.title = "Session is not running";
    }

    // Keep queued bubble pinned at the bottom of the chat stream
    if (chatEl.lastElementChild !== queuedEl) {
      chatEl.appendChild(queuedEl);
    }
  }

  function update() {
    const log = store.logs.get(sessionId);
    const summary = store.sessions.get(sessionId);
    const activity = store.activities.get(sessionId) || null;
    const version = log ? log.version : 0;
    const summaryState = summary
      ? `${summary.state}:${summary.app_rules}:${summary.deny_note}:${summary.blueprint?.id || ""}:${summary.blueprint?.title || ""}:${summary.blueprint?.output_kind || ""}`
      : "none";
    const activitySig = activity
      ? `${activity.kind || ""}:${activity.tool_use_id || ""}:${activity.tool_name || ""}:${activity.elapsed_seconds ?? ""}:${activity.status || ""}:${activity.description || ""}:${activity.last_tool_name || ""}:${activity.receivedAt || 0}`
      : "";

    const helperSig = `${helperSignature(sessionId)}/${offerSignature(sessionId)}`;

    const canMeasure = chatEl.isConnected && chatEl.clientHeight > 0;

    // Handle log reset (e.g. after gap)
    if (log !== lastLogRef) {
      clearAll();
      lastLogRef = log;
      lastLogVersion = -1;
      lastActivitySig = "";
      lastPromptOutput = null;
      stickToBottom = true;
      pendingScrollToBottom = true;
    }

    syncTickTimer(summary);

    if (
      version === lastLogVersion &&
      summaryState === lastSummaryState &&
      activitySig === lastActivitySig &&
      helperSig === lastHelperSig
    ) {
      if (pendingScrollToBottom && canMeasure) {
        chatEl.scrollTop = chatEl.scrollHeight;
        pendingScrollToBottom = false;
        stickToBottom = true;
      }
      return;
    }
    lastLogVersion = version;
    lastSummaryState = summaryState;
    lastActivitySig = activitySig;
    lastHelperSig = helperSig;

    const wasNearBottom = canMeasure
      ? (pendingScrollToBottom || chatEl.scrollHeight - chatEl.scrollTop - chatEl.clientHeight < 64)
      : stickToBottom;

    if (!log || (log.records.length === 0 && !log.queued)) {
      const isWorkingOrStarting = Boolean(
        summary && (summary.state === "working" || summary.state === "starting")
      );
      if (!emptyEl) {
        clearAll();
        emptyEl = document.createElement("div");
        emptyEl.className = "chat-empty";
        emptyEl.textContent = summary?.blueprint
          ? `${summary.blueprint.title || summary.blueprint.name} is ready. Send a prompt below.`
          : "Session ready. Send a prompt below.";
        chatEl.appendChild(emptyEl);
      }
      emptyEl.hidden = isWorkingOrStarting;
      updateAgentBanner(log, summary);
      updateActivityBar(log, summary);
      return;
    }

    if (emptyEl) {
      emptyEl.remove();
      emptyEl = null;
    }

    updateAgentBanner(log, summary);

    const mdOpts = getMarkdownOpts(summary);
    const promptOutputChanged =
      lastPromptOutput !== null && lastPromptOutput !== mdOpts.promptOutput;
    lastPromptOutput = mdOpts.promptOutput;
    const onUniversalHandoff =
      ctx && typeof ctx.openHandoffModal === "function"
        ? (msgText) => triggerHandoff(msgText, { fromPromptCard: false })
        : null;

    const draw = (rec, idx) => {
      const key = recordKey(rec, idx);
      const existing = rendered.get(key);
      const updatedSeq = rec._updatedSeq ?? rec.seq ?? idx;

      if (existing && CARDS[rec.kind]) {
        existing.updatedSeq = updatedSeq;
        existing.update(rec);
        return;
      }
      if (existing) {
        if (existing.updatedSeq === updatedSeq) {
          if (rec.kind === "text" && promptOutputChanged && typeof existing.updateText === "function") {
            existing.updateText(rec.data?.text || "", mdOpts);
          } else if (rec.kind === "request_opened" && !rec._closed && existing.el && typeof existing.el._syncSessionState === "function") {
            existing.el._syncSessionState(summary);
          }
          return;
        }
        existing.updatedSeq = updatedSeq;

        if (rec.kind === "text") {
          if (typeof existing.updateText === "function") {
            existing.updateText(rec.data?.text || "", mdOpts);
          } else {
            existing.el.textContent = "";
            existing.el.appendChild(renderMarkdown(rec.data?.text || "", mdOpts));
          }
        } else if (rec.kind === "thinking") {
          const body = existing.el.querySelector(".thinking-body");
          if (body) body.textContent = rec.data?.text || "";
        } else if (rec.kind === "tool_started") {
          existing.record = rec;
          updateToolDetails(existing.details, rec, existing.userToggledRef, activity);
        } else if (rec.kind === "request_opened") {
          const nextCard = renderRequestCard(rec, sessionId, ctx, {
            onReplaced(newEl) {
              existing.el = newEl;
              syncShortcutTarget();
            },
          });
          if (existing.el.parentNode) {
            existing.el.parentNode.replaceChild(nextCard, existing.el);
          }
          existing.el = nextCard;
        }
        if (SETTLING_KINDS.has(rec.kind)) unsettle(existing.el);
        return;
      }

      // Mount new record
      let el = null;
      let extra = {};

      if (rec.kind === "user_message") {
        el = buildUserMessageEl(rec, summary, log);
      } else if (CARDS[rec.kind]) {
        const index = Array.from(log.helpersById.values()).indexOf(rec);
        const card = CARDS[rec.kind](rec, sessionId, ctx, index);
        el = card.el;
        extra = { update: card.update, dispose: card.dispose };
        // The card of a helper says everything the tool step would.
        const step = toolContainers.get(rec.data?.tool_id)?.parentNode;
        if (step) step.hidden = true;
      } else if (rec.kind === "text") {
        const built = buildTextEl(rec, mdOpts, onUniversalHandoff);
        el = built.el;
        extra = { updateText: built.updateText };
      } else if (rec.kind === "thinking") {
        el = buildThinkingEl(rec);
      } else if (rec.kind === "tool_started") {
        const built = buildToolItem(rec, activity);
        el = built.wrap;
        extra = { details: built.details, userToggledRef: built.userToggledRef, record: rec };
        if (rec.data?.tool_id) {
          toolContainers.set(rec.data.tool_id, built.childrenWrap);
        }
      } else if (rec.kind === "request_opened") {
        const entryState = { el: null, updatedSeq, kind: rec.kind };
        el = renderRequestCard(rec, sessionId, ctx, {
          onReplaced(newEl) {
            entryState.el = newEl;
            syncShortcutTarget();
          },
        });
        entryState.el = el;
        rendered.set(key, entryState);
      } else if (rec.kind === "error") {
        el = buildErrorEl(rec);
      } else if (rec.kind === "history_cleared") {
        el = buildDividerEl(rec);
      } else if (rec.kind === "turn_done") {
        el = buildTurnNoteEl(rec);
      }

      if (!el) return;

      if (!rendered.has(key)) {
        rendered.set(key, { el, updatedSeq, kind: rec.kind, ...extra });
      }
      putIn(rec, el);
    };

    const putIn = (rec, el) => {
      const parentId = rec.parent_id;
      if (parentId && toolContainers.has(parentId)) {
        const childWrap = toolContainers.get(parentId);
        childWrap.hidden = false;
        childWrap.appendChild(el);
      } else {
        if (parentId) el.classList.add("nested");
        const tailAnchor =
          activityEl && activityEl.parentNode === chatEl
            ? activityEl
            : queuedEl && queuedEl.parentNode === chatEl
            ? queuedEl
            : null;
        if (tailAnchor) {
          chatEl.insertBefore(el, tailAnchor);
        } else {
          chatEl.appendChild(el);
        }
      }
      if (SETTLING_KINDS.has(rec.kind)) unsettle(el);
    };

    log.records.forEach((rec, idx) => {
      try {
        draw(rec, idx);
      } catch (err) {
        // One part that cannot be drawn must not take away everything after it, and that for good.
        const key = recordKey(rec, idx);
        if (undrawn.has(key)) return;
        undrawn.add(key);
        console.error("Bridge could not draw a part of this chat:", rec.kind, err);
        if (rendered.get(key)?.el.parentNode) return; // what was there stays
        const el = buildErrorEl({ data: { message: "Bridge could not show this part of the chat." } });
        rendered.set(key, { el, updatedSeq: rec._updatedSeq ?? rec.seq ?? idx, kind: rec.kind, update() {} });
        putIn(rec, el);
      }
    });
    queueSettle();

    updateQueuedBubble(log, summary);
    updateActivityBar(log, summary);
    tickRunningDisplays();
    syncShortcutTarget();

    if (wasNearBottom) {
      if (chatEl.isConnected && chatEl.clientHeight > 0) {
        chatEl.scrollTop = chatEl.scrollHeight;
        pendingScrollToBottom = false;
        stickToBottom = true;
      } else {
        pendingScrollToBottom = true;
      }
    }
  }

  function scrollToOpenRequest({ focusCard = false } = {}) {
    const openCard =
      chatEl.querySelector(".req-card.is-shortcut-target") ||
      chatEl.querySelector(".req-card:not(.resolved)");
    if (openCard && !openCard.classList.contains("resolved")) {
      if (typeof openCard.scrollIntoView === "function") {
        openCard.scrollIntoView({ behavior: "smooth", block: "center" });
      }
      if (focusCard && typeof openCard.focus === "function") {
        try {
          openCard.focus({ preventScroll: true });
        } catch (_) {}
      }
      return true;
    }
    return false;
  }

  update();

  return {
    update,
    scrollToOpenRequest,
    unmount() {
      stopTickTimer();
      chatEl.removeEventListener("scroll", onScroll);
      clearAll();
    },
  };
}
