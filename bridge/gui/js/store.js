// Central reactive client store + event log folding + localStorage persistence.

import { remember } from "./kept.js";
import { folderKey as normalizeFolderKey } from "./system.js";

export { normalizeFolderKey };

const THEME_KEY = "bridge.theme";
const LAYOUT_KEY = "bridge.layout";
const LAST_FOLDER_KEY = "bridge.lastFolder";
const SIDEBAR_KEY = "bridge.sidebar";
const PROMPT_HISTORY_KEY = "bridge.promptHistory";
const PROMPT_HISTORY_MAX = 100;
const PROMPT_HISTORY_MAX_CHARS = 190000; // of the newest as many as Bridge takes (MAX_CHARS in bridge/unsent.py)
const BACKLOG_LAST_LAUNCH_KEY = "bridge.backlogLastLaunch";
const VALID_THEMES = new Set(["bridge", "dark", "light", "paper", "hacker", "colorblind"]);

export const SIDEBAR_DEFAULT_WIDTH = 256;
export const SIDEBAR_MIN_WIDTH = 190;
export const SIDEBAR_MAX_WIDTH = 480;

export function clampSidebarWidth(val) {
  const n = Number(val);
  if (!Number.isFinite(n)) return SIDEBAR_DEFAULT_WIDTH;
  return Math.max(SIDEBAR_MIN_WIDTH, Math.min(SIDEBAR_MAX_WIDTH, Math.round(n)));
}

function loadSavedSidebar() {
  try {
    const raw = readStorage(SIDEBAR_KEY);
    if (!raw) return { collapsed: false, width: SIDEBAR_DEFAULT_WIDTH };
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") {
      return { collapsed: false, width: SIDEBAR_DEFAULT_WIDTH };
    }
    return {
      collapsed: Boolean(parsed.collapsed),
      width: clampSidebarWidth(parsed.width ?? SIDEBAR_DEFAULT_WIDTH),
    };
  } catch (_) {
    return { collapsed: false, width: SIDEBAR_DEFAULT_WIDTH };
  }
}

function dedupConsecutiveTexts(texts) {
  const out = [];
  for (const raw of texts) {
    const val = typeof raw === "string" ? raw.trim() : "";
    if (!val) continue;
    if (out.length === 0 || out[out.length - 1] !== val) {
      out.push(val);
    }
  }
  return out;
}

function loadPromptHistory() {
  try {
    const raw = readStorage(PROMPT_HISTORY_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const entries = [];
    for (const item of parsed) {
      let text = "";
      let folder = "";
      if (typeof item === "string") {
        text = item.trim();
      } else if (item && typeof item === "object") {
        text = typeof item.text === "string" ? item.text.trim() : "";
        folder = typeof item.folder === "string" ? normalizeFolderKey(item.folder) : "";
      }
      if (!text) continue;
      if (entries.length > 0 && entries[entries.length - 1].text === text) {
        if (folder) entries[entries.length - 1].folder = folder;
      } else {
        entries.push({ text, folder });
      }
    }
    return entries.slice(-PROMPT_HISTORY_MAX);
  } catch (_) {
    return [];
  }
}

function readStorage(key) {
  try {
    return localStorage.getItem(key);
  } catch (_) {
    return null;
  }
}

function writeStorage(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (_) {}
}

function initialTheme() {
  const saved = readStorage(THEME_KEY);
  return saved && VALID_THEMES.has(saved) ? saved : "bridge";
}

export const VALID_LAYOUT_MODES = new Set(["main-stack", "columns", "grid"]);

function defaultLayoutModes() {
  return { 3: "main-stack", 4: "grid" };
}

function defaultSplits() {
  return {
    rowPct: 50,
    topColPct: 50,
    bottomColPct: 50,
    mainColPct: 58,
    stackRowPct: 50,
    col3Pcts: [33.34, 33.33, 33.33],
    col4Pcts: [25, 25, 25, 25],
    stack4Pcts: [33.34, 33.33, 33.33],
  };
}

function normalizeMultiPcts(arr, count, minPct = 15) {
  const fallback = Array.from({ length: count }, () => 100 / count);
  if (!Array.isArray(arr) || arr.length !== count) return fallback;
  const nums = arr.map((v) => Number(v));
  if (nums.some((n) => !Number.isFinite(n) || n < minPct)) return fallback;
  const sum = nums.reduce((a, b) => a + b, 0);
  if (sum <= 0) return fallback;
  return nums.map((n) => (n / sum) * 100);
}

const MAX_SAFE_DOLLARS = 1e12;

export function formatDollars(val) {
  if (val == null || val === "" || typeof val === "boolean") return "—";
  const n = Number(val);
  if (!Number.isFinite(n) || n < 0 || n >= MAX_SAFE_DOLLARS) return "—";
  if (n === 0) return "$0.00";
  if (Math.abs(n) < 0.01) return `$${n.toFixed(4)}`;
  return `$${n.toFixed(2)}`;
}

export function formatElapsed(totalSeconds) {
  const sec = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  if (sec < 60) {
    return `0:${String(sec).padStart(2, "0")}`;
  }
  const mins = Math.floor(sec / 60);
  const remSec = sec % 60;
  if (mins < 60) {
    return `${mins}m ${String(remSec).padStart(2, "0")}s`;
  }
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hrs}h ${String(remMins).padStart(2, "0")}m`;
}

function resolveDefaultHarnessName() {
  const harnesses = store?.harnesses || {};
  const available = Object.keys(harnesses);
  if (store?.defaultHarness && harnesses[store.defaultHarness]) {
    return store.defaultHarness;
  }
  if (available.length > 0) return available[0];
  return store?.defaultHarness || "claude";
}

export function defaultOptionsForHarness(harness, existing = {}) {
  const info = store?.harnesses?.[harness];
  const opts = Array.isArray(info?.options) ? info.options : [];
  if (opts.length === 0) {
    return existing && typeof existing === "object" ? { ...existing } : {};
  }

  const next = {};
  const modelOpt = opts.find((o) => o.name === "model");
  let chosenModel = "";
  if (modelOpt) {
    const choices = Array.isArray(modelOpt.choices) ? modelOpt.choices : [];
    const values = new Set(choices.map((c) => String(c.value)));
    const prev = existing?.model;
    if (prev != null && values.has(String(prev))) {
      chosenModel = String(prev);
    } else if (modelOpt.value != null && values.has(String(modelOpt.value))) {
      chosenModel = String(modelOpt.value);
    } else if (choices.length > 0) {
      chosenModel = String(choices[0].value);
    }
    if (chosenModel) next.model = chosenModel;
  }

  for (const opt of opts) {
    if (opt.name === "model") continue;
    let choices = Array.isArray(opt.choices) ? opt.choices : [];
    if (chosenModel && opt.choices_by_model && typeof opt.choices_by_model === "object") {
      const perModel = opt.choices_by_model[chosenModel];
      if (Array.isArray(perModel) && perModel.length > 0) {
        choices = perModel;
      }
    }
    const values = new Set(choices.map((c) => String(c.value)));
    const prefs = [existing?.[opt.name], opt.value, "high", "medium"];
    let picked = "";
    for (const pref of prefs) {
      if (pref != null && values.has(String(pref))) {
        picked = String(pref);
        break;
      }
    }
    if (!picked && choices.length > 0) {
      picked = String(choices[0].value);
    }
    if (picked) next[opt.name] = picked;
  }
  return next;
}

export function createDefaultDraft(folder = "") {
  const harness = resolveDefaultHarnessName();
  return {
    folder: typeof folder === "string" ? folder : "",
    harness,
    options: defaultOptionsForHarness(harness),
    blueprintId: null,
  };
}

function normalizeDraft(raw, fallbackFolder = "") {
  if (!raw || typeof raw !== "object") {
    return {
      folder: fallbackFolder,
      harness: "",
      options: {},
      blueprintId: null,
    };
  }
  return {
    folder: typeof raw.folder === "string" ? raw.folder : fallbackFolder,
    harness: typeof raw.harness === "string" ? raw.harness : "",
    options: raw.options && typeof raw.options === "object" ? { ...raw.options } : {},
    blueprintId: typeof raw.blueprintId === "string" ? raw.blueprintId : null,
  };
}

let nextPaneUid = 1;
// `box` names the pane's box for a new chat, for the text that is typed there and not sent yet
// (unsent.js). Unlike `_uid` it is saved with the layout.
function makePaneEntry(session = null, draft = null, box = null) {
  const sid = typeof session === "string" && session ? session : null;
  return {
    _uid: nextPaneUid++,
    box: typeof box === "string" && /^[0-9a-z]{1,32}$/.test(box) ? box : Math.random().toString(36).slice(2, 12) || "0",
    session: sid,
    draft: sid ? null : normalizeDraft(draft),
  };
}

function loadSavedLayout() {
  try {
    const raw = readStorage(LAYOUT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || !Array.isArray(parsed.panes) || parsed.panes.length === 0) return null;
    const panes = parsed.panes.slice(0, 4).map((p) => makePaneEntry(p?.session, p?.draft, p?.box));
    const splits = {
      rowPct: clampPct(parsed.splits?.rowPct ?? 50),
      topColPct: clampPct(parsed.splits?.topColPct ?? 50),
      bottomColPct: clampPct(parsed.splits?.bottomColPct ?? 50),
      mainColPct: clampRange(parsed.splits?.mainColPct ?? 58, 25, 78, 58),
      stackRowPct: clampPct(parsed.splits?.stackRowPct ?? 50),
      col3Pcts: normalizeMultiPcts(parsed.splits?.col3Pcts, 3, 18),
      col4Pcts: normalizeMultiPcts(parsed.splits?.col4Pcts, 4, 15),
      stack4Pcts: normalizeMultiPcts(parsed.splits?.stack4Pcts, 3, 18),
    };
    const rawModes = parsed.layoutModes && typeof parsed.layoutModes === "object" ? parsed.layoutModes : {};
    const layoutModes = {
      3: VALID_LAYOUT_MODES.has(rawModes[3] || rawModes["3"]) ? (rawModes[3] || rawModes["3"]) : "main-stack",
      4: VALID_LAYOUT_MODES.has(rawModes[4] || rawModes["4"]) ? (rawModes[4] || rawModes["4"]) : "grid",
    };
    const focusedPane = Math.max(0, Math.min(panes.length - 1, Number(parsed.focusedPane) || 0));
    const rawZoom = parsed.zoomedPane;
    const zoomedPane =
      panes.length >= 2 && typeof rawZoom === "number" && Number.isInteger(rawZoom) && rawZoom >= 0 && rawZoom < panes.length
        ? rawZoom
        : null;
    return { panes, focusedPane, splits, layoutModes, zoomedPane };
  } catch (_) {
    return null;
  }
}

function clampRange(val, minVal, maxVal, fallback = 50) {
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(minVal, Math.min(maxVal, n));
}

function clampPct(val) {
  return clampRange(val, 20, 80, 50);
}

function defaultSettings() {
  return {
    hidden_commands: { claude: [], agy: [] },
    default_harness: "claude",
    saved_folders: [],
    file_openers: {
      default: "vscode",
      by_extension: {
        ".txt": "notepad",
        ".py": "vscode",
        ".md": "vscode",
      },
    },
    show_statusline: true,
    monthly_spend_cap: null,
    model_aliases: {},
  };
}

function prettifyModelFallback(raw) {
  const claudeM = raw.match(/^claude-(opus|sonnet|haiku)-(\d+)-(\d+)(?:-[a-z0-9-]+)?$/i);
  if (claudeM) {
    const family = claudeM[1].charAt(0).toUpperCase() + claudeM[1].slice(1).toLowerCase();
    return `${family} ${claudeM[2]}.${claudeM[3]}`;
  }
  const gemM = raw.match(/^gemini-(\d+(?:\.\d+)?)-([a-z0-9]+)(?:-([a-z0-9]+))?$/i);
  if (gemM) {
    const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1).toLowerCase();
    const parts = ["Gemini", gemM[1], cap(gemM[2])];
    if (gemM[3]) parts.push(cap(gemM[3]));
    return parts.join(" ");
  }
  return "";
}

export function formatModelLabel(harness, modelId, storeRef = store) {
  if (!modelId) return "";
  const raw = String(modelId).trim();
  if (!raw) return "";
  const rawLow = raw.toLowerCase();
  const h = String(harness || "").trim().toLowerCase();

  // 1. User-configured model_aliases in settings.json (harness-scoped "harness:id" or global "id")
  const aliases = storeRef?.settings?.model_aliases;
  if (aliases && typeof aliases === "object") {
    let globalHit = "";
    for (const [k, v] of Object.entries(aliases)) {
      if (typeof v !== "string" || !v.trim()) continue;
      const kLow = String(k).trim().toLowerCase();
      if (h && kLow === `${h}:${rawLow}`) {
        return v.trim();
      }
      if (kLow === rawLow) {
        globalHit = v.trim();
      }
    }
    if (globalHit) return globalHit;
  }

  // 2. Cached harness choice labels
  const harnesses = storeRef?.harnesses || {};
  const harnessOrder = h && harnesses[h] ? [h] : Object.keys(harnesses);
  let choiceLabel = "";
  for (const hName of harnessOrder) {
    const opts = Array.isArray(harnesses[hName]?.options) ? harnesses[hName].options : [];
    const modelOpt = opts.find((o) => o.name === "model");
    const choices = Array.isArray(modelOpt?.choices) ? modelOpt.choices : [];
    const hit = choices.find((c) => String(c.value || "").toLowerCase() === rawLow);
    if (hit && hit.label && String(hit.label).trim()) {
      choiceLabel = String(hit.label).trim();
      if (choiceLabel.toLowerCase() !== rawLow) {
        return choiceLabel;
      }
      break;
    }
  }

  // 3. Clean fallback formatter for raw Claude / Gemini model IDs
  const pretty = prettifyModelFallback(raw);
  if (pretty) return pretty;

  return choiceLabel || raw;
}

const savedLayout = loadSavedLayout();
const savedSidebar = loadSavedSidebar();

export const store = {
  sessions: new Map(),
  logs: new Map(),
  activities: new Map(),
  panes: savedLayout ? savedLayout.panes : [makePaneEntry(null)],
  focusedPane: savedLayout ? savedLayout.focusedPane : 0,
  splits: savedLayout ? savedLayout.splits : defaultSplits(),
  layoutModes: savedLayout ? savedLayout.layoutModes : defaultLayoutModes(),
  zoomedPane: savedLayout ? savedLayout.zoomedPane : null,
  sidebar: savedSidebar,
  theme: initialTheme(),
  view: "workspace",
  harnesses: {},
  absent: {}, // what the tools that are not here are, by id
  unavailable: {},
  hiddenCommands: {},
  defaultHarness: "claude",
  settings: defaultSettings(),
  blueprints: [],
  blueprintWarnings: [],
  blueprintFolder: "",
  draggingBlueprint: null,
  backlogItems: [],
  backlogCounts: { open_tasks: 0, total: 0 },
  taskSource: null, // where tasks come from besides Bridge, as the service says it, or null (tasks.js)
  backlogOffers: [], // what the triages offer and nobody has looked at yet (offers.js)
  selectedBacklogId: null,
  draggingBacklogItemId: null,
  usageSummary: {
    today: { dollars: null, unknown_turns: 0, turns: 0 },
    month: { dollars: null, unknown_turns: 0, turns: 0 },
    month_by_harness: null,
    monthly_spend_cap: null,
    computers: [],
    swap: null,
  },
  connected: false,
  lastFolder: readStorage(LAST_FOLDER_KEY) || "",
  promptHistory: loadPromptHistory(),
  todaySpendLabel: "—",
};

const listeners = new Set();

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function notify() {
  for (const fn of listeners) {
    try {
      fn();
    } catch (err) {
      console.error("Store subscriber error:", err);
    }
  }
}

export function saveLayout() {
  writeStorage(
    LAYOUT_KEY,
    JSON.stringify({
      panes: store.panes.map((p) => ({
        session: p.session || null,
        draft: p.session ? null : p.draft || null,
        box: p.box,
      })),
      focusedPane: store.focusedPane,
      splits: store.splits,
      layoutModes: store.layoutModes,
      zoomedPane: store.zoomedPane,
    })
  );
}

export function saveLastFolder(folder) {
  store.lastFolder = folder || "";
  writeStorage(LAST_FOLDER_KEY, store.lastFolder);
}

export function recordPromptHistory(text, folder = "") {
  const val = typeof text === "string" ? text.trim() : "";
  if (!val) return;
  const folderKey = normalizeFolderKey(folder);
  const list = Array.isArray(store.promptHistory) ? store.promptHistory : [];
  if (list.length > 0 && list[list.length - 1].text === val) {
    if (folderKey) list[list.length - 1].folder = folderKey;
  } else {
    list.push({ text: val, folder: folderKey });
  }
  if (list.length > PROMPT_HISTORY_MAX) {
    list.splice(0, list.length - PROMPT_HISTORY_MAX);
  }
  store.promptHistory = list;
  let room = PROMPT_HISTORY_MAX_CHARS;
  const kept = [...list].reverse().filter((entry) => {
    const size = JSON.stringify(entry).length + 1;
    if (size > room) return false;
    room -= size;
    return true;
  });
  remember(PROMPT_HISTORY_KEY, JSON.stringify(kept.reverse()));
}

export function getPromptHistory(folder = "") {
  const list = Array.isArray(store.promptHistory) ? store.promptHistory : [];
  if (folder) {
    const fk = normalizeFolderKey(folder);
    const matching = list
      .filter((e) => e && e.folder === fk && typeof e.text === "string" && e.text.trim())
      .map((e) => e.text);
    if (matching.length > 0) {
      return dedupConsecutiveTexts(matching);
    }
  }
  return dedupConsecutiveTexts(
    list
      .filter((e) => e && typeof e.text === "string" && e.text.trim())
      .map((e) => e.text)
  );
}

export function getSessionPromptHistory(sessionId) {
  const log = store.logs.get(sessionId);
  const records = Array.isArray(log?.records) ? log.records : [];
  const sessionTexts = [];
  for (const rec of records) {
    if (!rec || rec.kind !== "user_message") continue;
    if (rec.data?.origin === "report" || rec.data?.origin === "lead") continue; // Bridge or another chat wrote it
    const blocks = Array.isArray(rec.data?.blocks) ? rec.data.blocks : [];
    const txt = blocks
      .filter((b) => b && b.type === "text" && b.text)
      .map((b) => String(b.text))
      .join("\n")
      .trim();
    if (txt) sessionTexts.push(txt);
  }
  const deduped = dedupConsecutiveTexts(sessionTexts);
  if (deduped.length > 0) return deduped;
  const folder = store.sessions.get(sessionId)?.folder || "";
  return getPromptHistory(folder);
}

export function applySidebarDomState() {
  if (typeof document === "undefined" || !document.documentElement) return;
  const width = clampSidebarWidth(store.sidebar?.width);
  if (document.documentElement.style && typeof document.documentElement.style.setProperty === "function") {
    document.documentElement.style.setProperty("--sidebar-w", `${width}px`);
  }
  if (document.documentElement.dataset) {
    if (store.sidebar?.collapsed) {
      document.documentElement.dataset.sidebarCollapsed = "true";
    } else {
      delete document.documentElement.dataset.sidebarCollapsed;
    }
  }
}

export function saveSidebar() {
  remember(
    SIDEBAR_KEY,
    JSON.stringify({
      collapsed: Boolean(store.sidebar?.collapsed),
      width: clampSidebarWidth(store.sidebar?.width),
    })
  );
}

export function setSidebarWidth(width, { silent = false } = {}) {
  const next = clampSidebarWidth(width);
  if (store.sidebar.width === next) {
    applySidebarDomState();
    return next;
  }
  store.sidebar = { ...store.sidebar, width: next };
  applySidebarDomState();
  saveSidebar();
  if (!silent) notify();
  return next;
}

export function resetSidebarWidth() {
  return setSidebarWidth(SIDEBAR_DEFAULT_WIDTH);
}

export function setSidebarCollapsed(collapsed) {
  const next = Boolean(collapsed);
  if (store.sidebar.collapsed === next) {
    applySidebarDomState();
    return next;
  }
  store.sidebar = { ...store.sidebar, collapsed: next };
  applySidebarDomState();
  saveSidebar();
  notify();
  return next;
}

export function toggleSidebarCollapsed() {
  return setSidebarCollapsed(!store.sidebar?.collapsed);
}

export function createEmptyLog() {
  return {
    records: [],
    lastSeq: 0,
    version: 0,
    toolsById: new Map(),
    requestsById: new Map(),
    helpersById: new Map(),
    offersById: new Map(), // the boxes of a triage: offered chats and offered sortings
    askFirst: new Set(), // "harness:model" the operator took the permission back for, with ":work" behind it for work alone
    queued: null,
    options: [],
    commands: [],
    context: null,
    state: null,
    incarnation: null,
    title: null,
    lastUsage: null,
    lastTurnEnded: null,
    turnStartedAt: null,
    lastEventAt: null,
    lastEventKind: null,
    lastRecordReceivedAt: null,
  };
}

export function setActivity(sessionId, activity) {
  if (!sessionId) return;
  if (!activity || typeof activity !== "object") {
    if (store.activities.delete(sessionId)) {
      notify();
    }
    return;
  }
  store.activities.set(sessionId, {
    ...activity,
    receivedAt: Date.now(),
  });
  notify();
}

function recordTimestampMs(record) {
  if (typeof record?.ts === "number" && Number.isFinite(record.ts) && record.ts > 0) {
    return Math.round(record.ts * 1000);
  }
  return Date.now();
}

export function ensureLog(sessionId) {
  let log = store.logs.get(sessionId);
  if (!log) {
    log = createEmptyLog();
    store.logs.set(sessionId, log);
  }
  return log;
}

export function resetLog(sessionId) {
  const fresh = createEmptyLog();
  store.logs.set(sessionId, fresh);
  notify();
  return fresh;
}

const MERGE_BARRIERS = new Set([
  "helper_call",
  "user_message",
  "tool_started",
  "request_opened",
  "history_cleared",
  "error",
  "turn_done",
]);

export function applyRecord(session, record) {
  if (!session || !record || typeof record !== "object") return;
  const log = ensureLog(session);

  if (typeof record.seq === "number") {
    if (record.seq <= log.lastSeq) return;
    log.lastSeq = record.seq;
  }
  // Work in the background shows in the sidebar and on the deck, not in the chat.
  if (record.kind === "task_started" || record.kind === "task_ended") return;

  const kind = record.kind;
  const data = record.data || {};
  const parentId = record.parent_id ?? null;
  const tsMs = recordTimestampMs(record);
  log.lastEventAt = tsMs;
  log.lastEventKind = kind;
  log.lastRecordReceivedAt = Date.now();

  if (kind === "text" || kind === "thinking") {
    const msgId = data.message_id;
    let merged = false;
    if (msgId) {
      for (let i = log.records.length - 1; i >= 0; i--) {
        const prev = log.records[i];
        if ((prev.parent_id ?? null) !== parentId) continue;
        if (prev.kind === kind && prev.data?.message_id === msgId) {
          prev.data.text = (prev.data.text || "") + (data.text || "");
          prev._updatedSeq = record.seq ?? (prev._updatedSeq || 0) + 1;
          merged = true;
          break;
        }
        // Any intervening record in the same parent scope (including text <-> thinking) is a merge barrier
        if (prev.kind !== kind || MERGE_BARRIERS.has(prev.kind)) {
          break;
        }
      }
    }
    if (!merged) {
      log.records.push({
        ...record,
        data: { ...data },
        _updatedSeq: record.seq ?? 0,
      });
    }
  } else if (kind === "user_message" || kind === "history_cleared" || kind === "error") {
    if (kind === "user_message") {
      log.turnStartedAt = tsMs;
    }
    log.records.push({
      ...record,
      data: { ...data },
      _updatedSeq: record.seq ?? 0,
    });
  } else if (kind === "tool_started") {
    const toolId = String(data.tool_id || `tool-${record.seq ?? log.records.length}`);
    const entry = {
      ...record,
      data: { ...data, tool_id: toolId },
      _toolState: { status: "running", output: null, diff: null, startedAt: tsMs, finishedAt: null },
      _updatedSeq: record.seq ?? 0,
    };
    log.toolsById.set(toolId, entry);
    log.records.push(entry);
  } else if (kind === "tool_updated") {
    const toolId = String(data.tool_id || "");
    let entry = log.toolsById.get(toolId);
    if (!entry) {
      entry = {
        ...record,
        kind: "tool_started",
        data: {
          tool_id: toolId || `tool-${record.seq ?? log.records.length}`,
          name: "Tool",
          title: toolId || "Tool",
          shape: "other",
          input: {},
        },
        _toolState: { status: "running", output: null, diff: null, startedAt: tsMs, finishedAt: null },
        _updatedSeq: record.seq ?? 0,
      };
      log.toolsById.set(entry.data.tool_id, entry);
      log.records.push(entry);
    }
    if (data.status) {
      entry._toolState.status = data.status;
      if (data.status !== "running") {
        entry._toolState.finishedAt = tsMs;
        const curAct = store.activities.get(session);
        if (curAct && curAct.tool_use_id && curAct.tool_use_id === toolId) {
          store.activities.delete(session);
        }
      }
    }
    if (data.output !== undefined && data.output !== null) {
      entry._toolState.output = data.output;
    }
    if (data.diff) {
      entry._toolState.diff = data.diff;
    }
    entry._updatedSeq = record.seq ?? (entry._updatedSeq || 0) + 1;
  } else if (kind === "request_opened") {
    const reqId = String(data.request_id || `req-${record.seq ?? log.records.length}`);
    const entry = {
      ...record,
      data: { ...data, request_id: reqId },
      _closed: null,
      _updatedSeq: record.seq ?? 0,
    };
    log.requestsById.set(reqId, entry);
    log.records.push(entry);
  } else if (kind === "request_closed") {
    const reqId = String(data.request_id || "");
    const entry = log.requestsById.get(reqId);
    if (entry) {
      entry._closed = record;
      entry._updatedSeq = record.seq ?? (entry._updatedSeq || 0) + 1;
    }
  } else if (kind === "helper_call") {
    const entry = { ...record, data: { ...data }, _report: null, _review: null, _updatedSeq: record.seq ?? 0 };
    log.helpersById.set(String(data.question || ""), entry);
    log.askFirst.delete(`${data.harness}:${data.model}`);
    if (data.kind === "work") log.askFirst.delete(`${data.harness}:${data.model}:work`);
    log.records.push(entry);
  } else if (kind === "helper_report" || kind === "helper_review") {
    const entry = log.helpersById.get(String(data.question || ""));
    if (entry) {
      entry[kind === "helper_report" ? "_report" : "_review"] = data;
      entry._updatedSeq = record.seq ?? entry._updatedSeq + 1;
    }
  } else if (kind === "chat_offer" || kind === "sorting_offer") {
    const entry = { ...record, data: { ...data }, _state: null, _updatedSeq: record.seq ?? 0 };
    log.offersById.set(String(data.offer || data.sorting || ""), entry);
    log.records.push(entry);
  } else if (kind === "chat_offer_state" || kind === "sorting_offer_state") {
    const entry = log.offersById.get(String(data.offer || data.sorting || ""));
    if (entry) {
      entry._state = data;
      entry._updatedSeq = record.seq ?? entry._updatedSeq + 1;
    }
  } else if (kind === "helper_rule") {
    const model = `${data.harness}:${data.model}`;
    if (data.by === "ask_first") {
      log.askFirst.add(data.look_in === "work" ? `${model}:work` : model);
    } else {
      log.askFirst.delete(model);
      log.askFirst.delete(`${model}:work`);
    }
  } else if (kind === "queued") {
    log.queued = { blocks: Array.isArray(data.blocks) ? data.blocks : [], seq: record.seq ?? 0 };
  } else if (kind === "unqueued") {
    log.queued = null;
  } else if (kind === "options") {
    if (Array.isArray(data.options)) {
      log.options = data.options;
    }
  } else if (kind === "commands") {
    if (Array.isArray(data.commands)) {
      log.commands = data.commands;
    }
  } else if (kind === "context") {
    log.context = { used: Number(data.used) || 0, size: Number(data.size) || 0 };
  } else if (kind === "title") {
    log.title = String(data.title || "");
  } else if (kind === "state") {
    const nextState = data.state || log.state;
    if (nextState === "working" || nextState === "starting") {
      if (log.turnStartedAt == null) {
        log.turnStartedAt = tsMs;
      }
    } else if (nextState === "idle" || nextState === "stopped" || nextState === "failed") {
      log.turnStartedAt = null;
      store.activities.delete(session);
    }
    log.state = nextState;
    if (typeof data.incarnation === "number") {
      log.incarnation = data.incarnation;
    }
  } else if (kind === "usage") {
    log.lastUsage = data;
  } else if (kind === "turn_done") {
    log.lastTurnEnded = data.ended || "normal";
    log.turnStartedAt = null;
    store.activities.delete(session);
    if (data.ended === "interrupted" || data.ended === "failed") {
      log.records.push({
        ...record,
        data: { ...data },
        _updatedSeq: record.seq ?? 0,
      });
    }
  }

  log.version += 1;
  notify();
}

export function setSessions(list) {
  const next = new Map();
  for (const item of list || []) {
    if (item && item.session_id) {
      next.set(item.session_id, { ...item });
    }
  }
  store.sessions = next;

  // Drop cached event logs & transient activity for sessions removed or no longer active
  for (const sid of Array.from(store.logs.keys())) {
    if (!next.has(sid)) {
      store.logs.delete(sid);
    }
  }
  for (const sid of Array.from(store.activities.keys())) {
    const sess = next.get(sid);
    if (!sess || (sess.state !== "working" && sess.state !== "starting")) {
      store.activities.delete(sid);
    }
  }

  // Clear pane references to deleted/unknown sessions (keep pane count intact).
  let layoutChanged = false;
  for (const pane of store.panes) {
    if (pane.session && !store.sessions.has(pane.session)) {
      pane.session = null;
      pane.draft = createDefaultDraft(store.lastFolder || "");
      layoutChanged = true;
    }
  }
  if (layoutChanged) saveLayout();
  notify();
}

function hydrateDraftPanes() {
  for (const pane of store.panes) {
    if (pane.session) continue;
    if (!pane.draft) {
      pane.draft = createDefaultDraft(store.lastFolder || "");
      continue;
    }
    const selectedBp = pane.draft.blueprintId
      ? (store.blueprints || []).find((b) => b.id === pane.draft.blueprintId)
      : null;
    const bpOverrides = (hName) => {
      if (!selectedBp) return {};
      const rawMode = selectedBp.mode ? selectedBp.mode : selectedBp.read_only ? "plan" : "";
      const normMode = normalizeModeForHarness(hName, rawMode);
      return {
        ...(selectedBp.model ? { model: selectedBp.model } : {}),
        ...(selectedBp.effort ? { effort: selectedBp.effort } : {}),
        ...(normMode ? { mode: normMode } : {}),
      };
    };
    if (!pane.draft.harness || !store.harnesses[pane.draft.harness]) {
      const nextHarness = resolveDefaultHarnessName();
      if (store.harnesses[nextHarness]) {
        pane.draft.harness = nextHarness;
        pane.draft.options = defaultOptionsForHarness(nextHarness, {
          ...bpOverrides(nextHarness),
          ...pane.draft.options,
        });
      }
    } else if (store.harnesses[pane.draft.harness]?.options) {
      pane.draft.options = defaultOptionsForHarness(pane.draft.harness, {
        ...bpOverrides(pane.draft.harness),
        ...pane.draft.options,
      });
    }
  }
}

export function setHarnesses(payload) {
  if (!payload || typeof payload !== "object") return;
  store.harnesses = payload.harnesses || {};
  store.unavailable = payload.unavailable || {};
  store.absent = payload.absent || {};
  store.hiddenCommands = payload.hidden_commands || {};
  if (payload.default_harness) {
    store.defaultHarness = payload.default_harness;
  }
  hydrateDraftPanes();
  notify();
}

// A tool's name, as Bridge's `harnesses` answer has it. Until that has come it is the id, which is never a wrong name.
export function toolName(harness, storeRef = store) {
  return storeRef?.harnesses?.[harness]?.about?.name || storeRef?.absent?.[harness]?.name || String(harness || "");
}

export function setHarnessReady(harness, ready) {
  if (!store.harnesses[harness]) return;
  store.harnesses[harness] = { ...store.harnesses[harness], ready };
  notify();
}

export function setHarnessOptions(harness, options) {
  if (!store.harnesses[harness]) {
    store.harnesses[harness] = { capabilities: {}, options };
  } else {
    store.harnesses[harness] = { ...store.harnesses[harness], options };
  }
  hydrateDraftPanes();
  notify();
}

export function setSettings(next) {
  if (!next || typeof next !== "object") return;
  const base = defaultSettings();
  const fo = next.file_openers && typeof next.file_openers === "object" ? next.file_openers : {};
  store.settings = {
    ...base,
    ...next,
    hidden_commands:
      next.hidden_commands && typeof next.hidden_commands === "object"
        ? { ...base.hidden_commands, ...next.hidden_commands }
        : base.hidden_commands,
    saved_folders: Array.isArray(next.saved_folders)
      ? next.saved_folders.map((f) => ({ path: String(f.path || ""), collapsed: Boolean(f.collapsed) }))
      : base.saved_folders,
    file_openers: {
      default: fo.default ?? base.file_openers.default,
      by_extension:
        fo.by_extension && typeof fo.by_extension === "object"
          ? { ...fo.by_extension }
          : { ...base.file_openers.by_extension },
    },
    show_statusline:
      typeof next.show_statusline === "boolean" ? next.show_statusline : base.show_statusline,
    monthly_spend_cap:
      next.monthly_spend_cap === null || next.monthly_spend_cap === undefined
        ? null
        : Number(next.monthly_spend_cap),
    model_aliases:
      next.model_aliases && typeof next.model_aliases === "object"
        ? Object.fromEntries(
            Object.entries(next.model_aliases)
              .filter(([k, v]) => typeof k === "string" && typeof v === "string" && k.trim() && v.trim())
              .map(([k, v]) => [k.trim(), v.trim()])
          )
        : {},
  };
  if (store.settings.hidden_commands) {
    store.hiddenCommands = store.settings.hidden_commands;
  }
  if (store.settings.default_harness) {
    store.defaultHarness = store.settings.default_harness;
  }
  notify();
}

export function setBlueprints(payload) {
  if (!payload || typeof payload !== "object") return;
  store.blueprints = Array.isArray(payload.blueprints) ? payload.blueprints.slice() : [];
  store.blueprintWarnings = Array.isArray(payload.warnings) ? payload.warnings.slice() : [];
  if (typeof payload.folder === "string") {
    store.blueprintFolder = payload.folder;
  }
  notify();
}

export function setDraggingBlueprint(bp) {
  // Deliberately does not call notify() so dragstart never mutates the DOM and cancels HTML5 D&D.
  store.draggingBlueprint = bp && typeof bp === "object" ? bp : null;
}

export function setDraggingBacklogItem(itemId) {
  // Deliberately does not call notify() so dragstart never mutates the DOM and cancels HTML5 D&D.
  store.draggingBacklogItemId = itemId ? String(itemId) : null;
}

const BACKLOG_ACTIVE_STATUSES = new Set(["backlog", "ready", "in_progress"]);

function computeBacklogCounts(items) {
  let openTasks = 0;
  let total = 0;
  for (const it of items) {
    if (!it || typeof it !== "object") continue;
    if (it.status !== "archived") total++;
    if (it.kind === "task" && BACKLOG_ACTIVE_STATUSES.has(it.status)) {
      openTasks++;
    }
  }
  return { open_tasks: openTasks, total };
}

export function setBacklog(payload) {
  if (!payload || typeof payload !== "object") return;
  const items = Array.isArray(payload.items) ? payload.items.slice() : [];
  store.backlogItems = items;
  if ("source" in payload) store.taskSource = payload.source || null;
  if ("offers" in payload) store.backlogOffers = payload.offers || [];
  if (payload.counts && typeof payload.counts === "object") {
    store.backlogCounts = {
      open_tasks: Math.max(0, Number(payload.counts.open_tasks) || 0),
      total: Math.max(0, Number(payload.counts.total) || 0),
    };
  } else {
    store.backlogCounts = computeBacklogCounts(items);
  }
  if (store.selectedBacklogId && !items.some((it) => it && it.id === store.selectedBacklogId)) {
    store.selectedBacklogId = null;
  }
  notify();
}

export function selectBacklogItem(itemId) {
  const next = itemId ? String(itemId) : null;
  if (store.selectedBacklogId === next) return;
  store.selectedBacklogId = next;
  notify();
}

export function getBacklogLastLaunch() {
  try {
    const raw = readStorage(BACKLOG_LAST_LAUNCH_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object") return {};
    const out = {};
    for (const key of ["harness", "model", "effort", "mode", "blueprintId"]) {
      if (typeof parsed[key] === "string" && parsed[key].trim()) {
        out[key] = parsed[key].trim();
      }
    }
    return out;
  } catch (_) {
    return {};
  }
}

export function saveBacklogLastLaunch(prefs) {
  if (!prefs || typeof prefs !== "object") return getBacklogLastLaunch();
  const next = {};
  for (const key of ["harness", "model", "effort", "mode", "blueprintId"]) {
    const val = prefs[key];
    if (typeof val === "string" && val.trim()) {
      next[key] = val.trim();
    }
  }
  remember(BACKLOG_LAST_LAUNCH_KEY, JSON.stringify(next));
  return next;
}

export function normalizeModeForHarness(harness, mode) {
  const h = String(harness || "").trim().toLowerCase();
  const m = String(mode || "").trim();
  if (!m) return "";
  if (m === "native-auto" && h !== "agy") return normalizeModeForHarness(h, "ask");
  if (h === "vibe") {
    if (m === "plan") return "read-only"; // it has no plan mode
    return m === "ask" || m === "read-only" ? m : "accept-edits";
  }
  // Codex's and Vibe's own modes elsewhere: the nearest one that is no looser.
  if (h !== "codex" && m === "read-only") return "plan";
  if ((h === "claude" || h === "agy") && (m === "ask" || m === "auto-review")) return "default";
  if (h === "claude") {
    if (m === "accept-edits") return "acceptEdits";
    return m;
  }
  if (h === "agy") {
    if (m === "acceptEdits") return "accept-edits";
    if (m === "auto") return "default";
    return m;
  }
  if (h === "opencode") return m;
  if (h === "codex") return m === "auto" || m === "acceptEdits" || m === "accept-edits" ? "default" : m;
  return m;
}

export function getFocusedPaneFolder() {
  const pane = store.panes[store.focusedPane];
  if (!pane) return "";
  if (pane.session) {
    return store.sessions.get(pane.session)?.folder || "";
  }
  return pane.draft?.folder || "";
}

export function setTheme(name) {
  const next = VALID_THEMES.has(name) ? name : "bridge";
  store.theme = next;
  document.documentElement.dataset.theme = next;
  remember(THEME_KEY, next);
  notify();
}

export function setView(view) {
  const next =
    view === "usage" || view === "blueprints" || view === "backlog" || view === "deck" ? view : "workspace";
  if (store.view === next) return;
  store.view = next;
  notify();
}

export function setConnected(connected) {
  if (store.connected === Boolean(connected)) return;
  store.connected = Boolean(connected);
  notify();
}

export function setTodaySpendLabel(label) {
  if (store.todaySpendLabel === label) return;
  store.todaySpendLabel = label;
  notify();
}

let limitsExpiryTimer = null;

// Blank a plan limit once it has reset (its new value is not known until the next reading),
// and wake up at the next reset so an idle window does not keep showing the old figure.
function expireLimits() {
  clearTimeout(limitsExpiryTimer);
  const now = Date.now() / 1000;
  let next = Infinity;
  for (const harness of ["claude", "opencode", "codex", "vibe", "agy"]) {
    const month = store.usageSummary.month_by_harness?.[harness];
    if (!month?.limits) continue;
    const windows = month.limits.windows.map((w) =>
      w.resets_at != null && w.resets_at <= now ? { ...w, used_percent: null } : w
    );
    month.limits = { ...month.limits, windows };
    next = Math.min(next, ...windows.map((w) => w.resets_at).filter((t) => t != null && t > now));
  }
  if (!Number.isFinite(next)) return;
  const delay = Math.min((next - now) * 1000 + 50, 2 ** 31 - 1);
  limitsExpiryTimer = setTimeout(() => {
    expireLimits();
    notify();
  }, delay);
  limitsExpiryTimer.unref?.(); // Node only (tests): do not keep the process alive
}

export function setUsageSummary(summary) {
  if (!summary || typeof summary !== "object") return;
  const safeDollar = (v) => {
    if (v == null || v === "" || typeof v === "boolean") return null;
    const n = Number(v);
    return Number.isFinite(n) && n >= 0 && n < MAX_SAFE_DOLLARS ? n : null;
  };
  const norm = (bucket) => ({
    dollars: bucket ? safeDollar(bucket.dollars) : null,
    unknown_turns: Number(bucket?.unknown_turns) || 0,
    turns: Number(bucket?.turns) || 0,
  });
  const today = norm(summary.today);
  const month = norm(summary.month);
  let monthByHarness = null;
  if (summary.month_by_harness && typeof summary.month_by_harness === "object") {
    const rawClaude = summary.month_by_harness.claude;
    const rawAgy = summary.month_by_harness.agy;
    monthByHarness = {
      claude: {
        ...norm(rawClaude),
        bridge_dollars: rawClaude ? safeDollar(rawClaude.bridge_dollars) : null,
        bridge_turns: Number(rawClaude?.bridge_turns) || 0,
        external_dollars: rawClaude ? safeDollar(rawClaude.external_dollars) : null,
        external_unknown_turns: Number(rawClaude?.external_unknown_turns) || 0,
        external_turns: Number(rawClaude?.external_turns) || 0,
        limits: Array.isArray(rawClaude?.limits?.windows) ? rawClaude.limits : null,
      },
    };
    if (rawAgy && typeof rawAgy === "object") {
      monthByHarness.agy = norm(rawAgy);
      if (Array.isArray(rawAgy.limits?.windows)) monthByHarness.agy.limits = rawAgy.limits;
    }
    for (const harness of ["opencode", "codex", "vibe"]) {
      const raw = summary.month_by_harness[harness];
      if (!raw || typeof raw !== "object") continue;
      monthByHarness[harness] = {
        quota_dollars: safeDollar(raw.quota_dollars),
        unknown_turns: Number(raw.unknown_turns) || 0,
        turns: Number(raw.turns) || 0,
        limits: Array.isArray(raw.limits?.windows) ? raw.limits : null,
      };
    }
  }
  const cap =
    summary.monthly_spend_cap === null || summary.monthly_spend_cap === undefined
      ? null
      : Number(summary.monthly_spend_cap);
  store.usageSummary = {
    today,
    month,
    month_by_harness: monthByHarness,
    monthly_spend_cap: cap,
    // The parts of these sums, this computer (whose id is null) first; empty when there is no other one.
    computers: (Array.isArray(summary.computers) ? summary.computers : []).map((c) => ({
      id: c.id ?? null,
      name: String(c.name || ""),
      at: Number(c.at) || 0,
      today: c.today ? norm(c.today) : null,
      month_by_harness: Object.fromEntries(
        // null: it has not told of this month yet
        Object.entries(c.month_by_harness || {}).map(([harness, m]) => [harness, m && { ...norm(m), quota_dollars: safeDollar(m.quota_dollars) }])
      ),
    })),
    swap: summary.swap || null,
  };
  expireLimits();

  if (today.turns === 0 || (today.dollars == null && today.unknown_turns === 0)) {
    // No turns, or only subscription (Go) turns: no money was spent today.
    store.todaySpendLabel = "$0.00 · today";
  } else if (today.dollars != null) {
    const suffix = today.unknown_turns > 0 ? ` (+${today.unknown_turns}?)` : "";
    store.todaySpendLabel = `${formatDollars(today.dollars)}${suffix} · today`;
  } else {
    store.todaySpendLabel = `${today.unknown_turns} unknown · today`;
  }
  notify();
}

export function ensurePaneDraft(paneIndex) {
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(paneIndex) || 0));
  const pane = store.panes[idx];
  if (!pane.draft) {
    pane.draft = createDefaultDraft(store.lastFolder || "");
  } else if (!pane.draft.harness && Object.keys(store.harnesses).length > 0) {
    pane.draft.harness = resolveDefaultHarnessName();
    pane.draft.options = defaultOptionsForHarness(pane.draft.harness, pane.draft.options);
  }
  return pane.draft;
}

export function updatePaneDraft(paneIndex, partial) {
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(paneIndex) || 0));
  const pane = store.panes[idx];
  if (!pane || pane.session) return null;
  const cur = ensurePaneDraft(idx);
  const next = { ...cur };
  if (partial && typeof partial === "object") {
    if ("folder" in partial) next.folder = String(partial.folder || "");
    if ("blueprintId" in partial) next.blueprintId = partial.blueprintId || null;
    if ("harness" in partial && partial.harness !== cur.harness) {
      next.harness = String(partial.harness || "");
      next.options = defaultOptionsForHarness(next.harness, partial.options || {});
    } else if ("options" in partial && partial.options && typeof partial.options === "object") {
      const merged = { ...cur.options, ...partial.options };
      next.options = defaultOptionsForHarness(next.harness, merged);
    }
  }
  pane.draft = next;
  saveLayout();
  notify();
  return next;
}

export function applyBlueprintToDraft(paneIndex, blueprintId) {
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(paneIndex) || 0));
  const pane = store.panes[idx];
  if (!pane || pane.session) return null;
  const cur = ensurePaneDraft(idx);

  if (!blueprintId) {
    pane.draft = { ...cur, blueprintId: null };
    saveLayout();
    notify();
    return pane.draft;
  }

  const bp =
    typeof blueprintId === "object"
      ? blueprintId
      : (store.blueprints || []).find((b) => b.id === blueprintId) || null;
  if (!bp) {
    pane.draft = { ...cur, blueprintId: String(blueprintId) };
    saveLayout();
    notify();
    return pane.draft;
  }

  const targetHarness =
    bp.harness && store.harnesses[bp.harness]
      ? bp.harness
      : cur.harness && store.harnesses[cur.harness]
      ? cur.harness
      : resolveDefaultHarnessName();
  const rawMode = bp.mode ? bp.mode : bp.read_only ? "plan" : "";
  const normMode = normalizeModeForHarness(targetHarness, rawMode);
  const baseOpts = targetHarness === cur.harness ? { ...(cur.options || {}) } : {};
  const overrides = {
    ...baseOpts,
    ...(bp.model ? { model: bp.model } : {}),
    ...(bp.effort ? { effort: bp.effort } : {}),
    ...(normMode ? { mode: normMode } : {}),
  };

  pane.draft = {
    ...cur,
    blueprintId: bp.id,
    harness: targetHarness,
    options: defaultOptionsForHarness(targetHarness, overrides),
  };
  saveLayout();
  notify();
  return pane.draft;
}

export function openDraftInFolder(folder) {
  const targetFolder = typeof folder === "string" ? folder.trim() : "";
  if (targetFolder) {
    saveLastFolder(targetFolder);
  }
  let targetIdx = -1;
  if (store.panes[store.focusedPane] && !store.panes[store.focusedPane].session) {
    targetIdx = store.focusedPane;
  } else {
    const emptyIdx = store.panes.findIndex((p) => !p.session);
    if (emptyIdx !== -1) {
      targetIdx = emptyIdx;
    } else if (store.panes.length < 4) {
      store.panes.push(makePaneEntry(null, createDefaultDraft(targetFolder)));
      targetIdx = store.panes.length - 1;
    } else {
      targetIdx = store.focusedPane;
      store.panes[targetIdx].session = null;
      store.panes[targetIdx].draft = createDefaultDraft(targetFolder);
    }
  }

  const pane = store.panes[targetIdx];
  if (!pane.draft) {
    pane.draft = createDefaultDraft(targetFolder);
  } else {
    pane.draft = {
      ...pane.draft,
      folder: targetFolder,
      harness:
        pane.draft.harness && store.harnesses[pane.draft.harness]
          ? pane.draft.harness
          : resolveDefaultHarnessName(),
    };
    pane.draft.options = defaultOptionsForHarness(pane.draft.harness, pane.draft.options);
  }

  store.focusedPane = targetIdx;
  if (store.zoomedPane !== null && store.panes.length >= 2) {
    store.zoomedPane = targetIdx;
  }
  store.view = "workspace";
  saveLayout();
  notify();
  return targetIdx;
}

export function setFocusedPane(index) {
  const clamped = Math.max(0, Math.min(store.panes.length - 1, Number(index) || 0));
  const nextZoom = store.zoomedPane !== null && store.panes.length >= 2 ? clamped : store.zoomedPane;
  if (store.focusedPane === clamped && store.zoomedPane === nextZoom && store.view === "workspace") return;
  store.focusedPane = clamped;
  store.zoomedPane = nextZoom;
  store.view = "workspace";
  saveLayout();
  notify();
}

export function setPaneSession(index, sessionId) {
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(index) || 0));
  store.panes[idx].session = sessionId || null;
  if (sessionId) {
    store.panes[idx].draft = null;
  } else {
    store.panes[idx].draft = createDefaultDraft(store.lastFolder || "");
  }
  store.focusedPane = idx;
  if (store.zoomedPane !== null && store.panes.length >= 2) {
    store.zoomedPane = idx;
  }
  store.view = "workspace";
  saveLayout();
  notify();
}

export function splitPane(initialSessionId = null, initialDraft = null) {
  if (store.panes.length >= 4) return false;
  const draft = initialSessionId ? null : initialDraft || createDefaultDraft(store.lastFolder || "");
  store.panes.push(makePaneEntry(initialSessionId, draft));
  store.focusedPane = store.panes.length - 1;
  store.zoomedPane = null;
  store.view = "workspace";
  saveLayout();
  notify();
  return true;
}

export function closePane(index) {
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(index) || 0));
  if (store.panes.length <= 1) {
    const pane = store.panes[idx];
    if (!pane || !pane.session) return false;
    const prevSummary = store.sessions.get(pane.session);
    const draftFolder = prevSummary?.folder || store.lastFolder || "";
    pane.session = null;
    pane.draft = createDefaultDraft(draftFolder);
    store.focusedPane = idx;
    store.zoomedPane = null;
    store.view = "workspace";
    saveLayout();
    notify();
    return true;
  }
  store.panes.splice(idx, 1);
  if (store.focusedPane >= store.panes.length) {
    store.focusedPane = store.panes.length - 1;
  }
  if (store.panes.length <= 1) {
    store.zoomedPane = null;
  } else if (store.zoomedPane !== null) {
    if (store.zoomedPane === idx) {
      store.zoomedPane = null;
    } else if (store.zoomedPane > idx) {
      store.zoomedPane -= 1;
    }
  }
  saveLayout();
  notify();
  return true;
}

export function getLayoutModeForCount(count = store.panes.length) {
  if (count === 3) {
    const m = store.layoutModes?.[3];
    return VALID_LAYOUT_MODES.has(m) ? m : "main-stack";
  }
  if (count >= 4) {
    const m = store.layoutModes?.[4];
    return VALID_LAYOUT_MODES.has(m) ? m : "grid";
  }
  return null;
}

export function setLayoutMode(mode, count = store.panes.length) {
  if (!VALID_LAYOUT_MODES.has(mode)) return false;
  const bucket = count >= 4 ? 4 : 3;
  const changed = store.layoutModes[bucket] !== mode || store.zoomedPane !== null;
  store.layoutModes = { ...store.layoutModes, [bucket]: mode };
  store.zoomedPane = null;
  if (changed) {
    saveLayout();
    notify();
  }
  return true;
}

export function setZoomedPane(paneIndex) {
  if (paneIndex == null || store.panes.length <= 1) {
    if (store.zoomedPane === null) return null;
    store.zoomedPane = null;
    saveLayout();
    notify();
    return null;
  }
  const clamped = Math.max(0, Math.min(store.panes.length - 1, Number(paneIndex) || 0));
  if (store.zoomedPane === clamped && store.focusedPane === clamped && store.view === "workspace") {
    return clamped;
  }
  store.zoomedPane = clamped;
  store.focusedPane = clamped;
  store.view = "workspace";
  saveLayout();
  notify();
  return clamped;
}

export function toggleZoomPane(paneIndex = store.focusedPane) {
  if (store.panes.length <= 1) {
    return setZoomedPane(null);
  }
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(paneIndex) || 0));
  if (store.zoomedPane === idx) {
    return setZoomedPane(null);
  }
  return setZoomedPane(idx);
}

export function promotePaneToMain(paneIndex) {
  const idx = Math.max(0, Math.min(store.panes.length - 1, Number(paneIndex) || 0));
  if (idx <= 0 || store.panes.length < 2) return false;
  const tmp = store.panes[0];
  store.panes[0] = store.panes[idx];
  store.panes[idx] = tmp;
  store.focusedPane = 0;
  if (store.zoomedPane === idx) store.zoomedPane = 0;
  else if (store.zoomedPane === 0) store.zoomedPane = idx;
  saveLayout();
  notify();
  return true;
}

export function setSplits(partial) {
  store.splits = {
    rowPct: clampPct(partial.rowPct ?? store.splits.rowPct),
    topColPct: clampPct(partial.topColPct ?? store.splits.topColPct),
    bottomColPct: clampPct(partial.bottomColPct ?? store.splits.bottomColPct),
    mainColPct: clampRange(partial.mainColPct ?? store.splits.mainColPct, 25, 78, 58),
    stackRowPct: clampPct(partial.stackRowPct ?? store.splits.stackRowPct),
    col3Pcts: partial.col3Pcts
      ? normalizeMultiPcts(partial.col3Pcts, 3, 18)
      : store.splits.col3Pcts,
    col4Pcts: partial.col4Pcts
      ? normalizeMultiPcts(partial.col4Pcts, 4, 15)
      : store.splits.col4Pcts,
    stack4Pcts: partial.stack4Pcts
      ? normalizeMultiPcts(partial.stack4Pcts, 3, 18)
      : store.splits.stack4Pcts,
  };
  saveLayout();
}

export function getIncarnation(sessionId) {
  const log = store.logs.get(sessionId);
  const summary = store.sessions.get(sessionId);
  const fromLog = log && typeof log.incarnation === "number" ? log.incarnation : 0;
  const fromSummary = summary && typeof summary.incarnation === "number" ? summary.incarnation : 0;
  return Math.max(fromLog, fromSummary) || 1;
}

export function getOpenBlockingRequest(sessionId) {
  const log = store.logs.get(sessionId);
  if (!log) return null;
  for (const entry of log.requestsById.values()) {
    if (!entry._closed && (entry.data.answer_by === "request" || entry.data.answer_by === "bridge")) {
      return entry;
    }
  }
  return null;
}

export function hasBlockingRequest(sessionId) {
  return getOpenBlockingRequest(sessionId) !== null;
}

export function hasOpenMessageRequest(sessionId) {
  const log = store.logs.get(sessionId);
  if (!log) return false;
  for (const entry of log.requestsById.values()) {
    if (!entry._closed && entry.data.answer_by === "message") {
      return true;
    }
  }
  return false;
}

export function folderName(pathStr) {
  if (!pathStr) return "(unknown)";
  const cleaned = String(pathStr).replace(/[\\/]+$/, "");
  if (!cleaned) return pathStr;
  const parts = cleaned.split(/[\\/]/);
  return parts[parts.length - 1] || cleaned;
}

/** A time of today, and any other with its day. */
export function formatWhen(ts, now = new Date()) {
  const at = new Date(ts * 1000);
  const time = at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return at.toDateString() === now.toDateString() ? time : `${at.toLocaleDateString([], { month: "short", day: "numeric" })}, ${time}`;
}

export function showToast(text, kind = "info") {
  const stack = document.getElementById("toast-stack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = kind === "error" ? "toast error" : "toast";
  el.textContent = String(text);
  stack.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 4200);
}
