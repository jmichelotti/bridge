// Per-project Backlog & Tasklist master-detail view and full-height autosaving Markdown editor (ON-014).
// Uses safe DOM creation only (textContent + renderMarkdown; never innerHTML).

import {
  store,
  setBacklog,
  selectBacklogItem,
  setDraggingBacklogItem,
  setHarnessOptions,
  setSettings,
  folderName,
  formatModelLabel,
  normalizeFolderKey,
  showToast,
} from "./store.js";
import { remember } from "./kept.js";
import { renderMarkdown } from "./markdown.js";
import { EXAMPLE_FOLDER } from "./system.js";
import { initTriageButton, offerButton, offersAt, openOffers } from "./offers.js";
import {
  ELSEWHERE,
  SECTION_HINTS,
  chipsOf,
  fillStrip,
  firstLineOf,
  headLine,
  numberButton,
  openThere,
  outsideSections,
  promptFromTask,
  searchedToo,
  secondLine,
  sectionKey,
  standsIn,
  takesDrop,
} from "./tasks.js";

export const BACKLOG_ITEM_MIME = "application/x-bridge-backlog-item";
const SECTION_MIME = "application/x-bridge-backlog-section";
export const BACKLOG_AUTOSAVE_MS = 500;
const BACKLOG_TRY_AGAIN_MS = 10000; // after a save that failed
const DRAG_PATIENCE_MS = 20000;
const SLIP_PX = 8; // a section that was moved less than this is let go where it was
const STALE_SECONDS = 30; // so old may the last look at a source be when the Backlog is opened
export const BACKLOG_LIST_DEFAULT_WIDTH = 360;
export const BACKLOG_LIST_MIN_WIDTH = 240;
export const BACKLOG_LIST_MAX_WIDTH = 620;

const BACKLOG_SPLIT_KEY = "bridge.backlogSplit";
const BACKLOG_COLLAPSED_KEY = "bridge.backlogCollapsed";
const GENERAL_COLLAPSE_TOKEN = "__general__";

const ACTIVE_STATUSES = new Set(["backlog", "ready", "in_progress"]);

const KIND_LABELS = {
  task: "Task",
  brain_dump: "Brain dump",
  note: "Note",
};

const KIND_SHORT_LABELS = {
  task: "Task",
  brain_dump: "Dump",
  note: "Note",
};

const STATUS_LABELS = {
  backlog: "Backlog",
  ready: "Ready",
  in_progress: "In progress",
  done: "Done",
  archived: "Archived",
};

const PRIORITY_LABELS = {
  "": "No priority",
  low: "Low",
  medium: "Medium",
  high: "High",
  urgent: "Urgent",
};

const SESSION_STATE_LABELS = {
  waiting: "Needs you",
  working: "Working",
  starting: "Starting",
  idle: "Done",
  failed: "Failed",
  stopped: "Stopped",
};

const SESSION_ROLE_LABELS = {
  work: "Work",
  promptify: "Promptify",
  review: "Review",
};

// ---------------------------------------------------------------------------
// Pure helpers (exported for unit tests & Milestone 3 reuse)
// ---------------------------------------------------------------------------

function compareBacklogItems(a, b) {
  const pa = Number.isFinite(Number(a?.position)) ? Number(a.position) : 0;
  const pb = Number.isFinite(Number(b?.position)) ? Number(b.position) : 0;
  if (pa !== pb) return pa - pb;
  const ca = Number.isFinite(Number(a?.created_at)) ? Number(a.created_at) : 0;
  const cb = Number.isFinite(Number(b?.created_at)) ? Number(b.created_at) : 0;
  if (ca !== cb) return ca - cb;
  return String(a?.id || "").localeCompare(String(b?.id || ""));
}

/** The sections in the operator's own order (ON-048). One that is not in it yet stands behind the one that it would follow
 * without an order. What the order remembers and is not there now keeps its place in it. */
function inOwnOrder(keys, order) {
  const all = [...order];
  keys.forEach((key, i) => {
    if (!all.includes(key)) all.splice(i > 0 ? all.indexOf(keys[i - 1]) + 1 : 0, 0, key);
  });
  return all;
}

/** That order when one section has been put right before another one, or right after it. */
export function movedSection(keys, order, dragged, target, after) {
  const all = inOwnOrder(keys, order);
  if (dragged === target || !all.includes(dragged) || !all.includes(target)) return all;
  all.splice(all.indexOf(dragged), 1);
  all.splice(all.indexOf(target) + (after ? 1 : 0), 0, dragged);
  return all;
}

export function groupItemsByProject(items, savedFolders = [], source = null, order = []) {
  const byKey = new Map();
  const displayByKey = new Map();

  for (const item of Array.isArray(items) ? items : []) {
    if (!item || typeof item !== "object") continue;
    const key = sectionKey(item);
    if (!byKey.has(key)) byKey.set(key, []);
    byKey.get(key).push(item);
    if (key && !displayByKey.has(key) && item.folder) {
      displayByKey.set(key, String(item.folder));
    }
  }

  for (const list of byKey.values()) {
    list.sort(compareBacklogItems);
  }

  const outside = outsideSections(byKey, source);
  const sections = [...outside.sort];
  const seenKeys = new Set();

  // 1. Saved folders in exact sidebar order (even when empty)
  for (const entry of Array.isArray(savedFolders) ? savedFolders : []) {
    const rawPath = typeof entry === "string" ? entry : entry?.path;
    const cleaned = String(rawPath || "").trim();
    if (!cleaned) continue;
    const key = normalizeFolderKey(cleaned);
    if (!key || seenKeys.has(key)) continue;
    seenKeys.add(key);
    sections.push({
      key,
      folder: cleaned,
      label: folderName(cleaned),
      isPinned: true,
      isGeneral: false,
      items: byKey.get(key) || [],
    });
  }

  // 2. Unpinned folders that currently have items (alphabetical by label/key)
  const unpinned = [];
  for (const [key, list] of byKey.entries()) {
    if (!key || seenKeys.has(key) || key.startsWith("outside:")) continue;
    seenKeys.add(key);
    const displayFolder = displayByKey.get(key) || key;
    unpinned.push({
      key,
      folder: displayFolder,
      label: folderName(displayFolder),
      isPinned: false,
      isGeneral: false,
      items: list,
    });
  }
  unpinned.sort(
    (a, b) => a.label.localeCompare(b.label) || a.key.localeCompare(b.key)
  );
  sections.push(...unpinned, ...outside.elsewhere, ...outside.place);

  // 3. General (Unassigned)
  sections.push({
    key: "",
    folder: null,
    label: "General (Unassigned)",
    isPinned: false,
    isGeneral: true,
    items: byKey.get("") || [],
  });

  if (order.length === 0) return sections;
  const place = new Map(inOwnOrder(sections.map((section) => section.key), order).map((key, i) => [key, i]));
  return sections.sort((a, b) => place.get(a.key) - place.get(b.key));
}

const TRIAGE_LISTS = [
  ["next", "Do next"],
  ["waiting", "Waiting"],
  ["needs_you", "Needs you"],
  ["later", "Later"],
  ["new", "Not looked at yet"],
];

/** The open tasks as the last triage has put them (ON-047), and those that no triage has looked at, the newest first. */
export function inOrder(items) {
  const lists = new Map(TRIAGE_LISTS.map(([key]) => [key, []]));
  for (const item of items) {
    if (item.kind === "task" && ACTIVE_STATUSES.has(item.status)) lists.get(item.triage?.list || "new").push(item);
  }
  const made = (item) => item.outside?.made || item.created_at || 0;
  for (const [key, list] of lists) list.sort(key === "new" ? (a, b) => made(b) - made(a) : (a, b) => a.triage.order - b.triage.order);
  return TRIAGE_LISTS.map(([key, label]) => ({ key, label, items: lists.get(key) })).filter((list) => list.key === "new" || list.items.length > 0);
}

/** What a row says there: its folder, what the triage has written beside it, and whether the task says something else since. */
export function putDown(item) {
  const section = item.outside?.section;
  const folder = section && section.kind !== "folder" ? standsIn(item) : item.folder ? folderName(item.folder) : "General";
  return { folder, words: item.triage?.words || "", changed: Boolean(item.triage?.changed) };
}

export function buildPromptFromItem(item, source = null) {
  if (!item || typeof item !== "object") return "";
  if (item.outside) return promptFromTask(item, source);
  const title = String(item.title || "").trim();
  const body = String(item.body || "").replace(/\r\n?/g, "\n").trim();
  if (!body) return title;
  if (!title) return body;

  const firstLine = body.split("\n", 1)[0].trim();
  const headingMatch = firstLine.match(/^#\s+(.+?)(?:\s+#+)?$/);
  if (headingMatch && headingMatch[1].trim().toLowerCase() === title.toLowerCase()) {
    return body;
  }
  return `# ${title}\n\n${body}`;
}

const BULLET_LINE_RE = /^(\s*)(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*)$/;
const HR_LINE_RE = /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/;

export function parseBulletLinesForExtract(text) {
  const raw = String(text || "").replace(/\r\n?/g, "\n");
  if (!raw.trim()) return [];
  const lines = raw.split("\n");
  const tasks = [];
  let current = null;
  let currentIndent = 0;

  for (const line of lines) {
    if (HR_LINE_RE.test(line)) {
      current = null;
      continue;
    }
    if (line.trim() === "") {
      if (current && current.bodyLines.length > 0) {
        current.bodyLines.push("");
      }
      continue;
    }

    const indent = (line.match(/^(\s*)/)?.[1] || "").length;
    const bulletMatch = line.match(BULLET_LINE_RE);

    if (bulletMatch && (!current || indent <= currentIndent)) {
      const title = bulletMatch[2].trim();
      if (!title) {
        current = null;
        continue;
      }
      current = { title, bodyLines: [] };
      currentIndent = indent;
      tasks.push(current);
      continue;
    }

    if (current && indent > currentIndent) {
      const stripLen = Math.min(indent, currentIndent + 2);
      current.bodyLines.push(line.slice(stripLen).trimEnd());
      continue;
    }

    // Non-indented prose breaks continuation of the previous bullet
    current = null;
  }

  return tasks.map((t) => ({
    title: t.title,
    body: t.bodyLines.join("\n").trim(),
  }));
}

export function filterBacklogItems(items, filters = {}) {
  const list = Array.isArray(items) ? items : [];
  const query = String(filters?.query || "").trim().toLowerCase();
  const kind = String(filters?.kind || "all").trim().toLowerCase();
  const status = String(filters?.status || "active").trim().toLowerCase();

  return list.filter((item) => {
    if (!item || typeof item !== "object") return false;
    if (kind && kind !== "all" && item.kind !== kind) return false;

    if (status === "active") {
      if (!ACTIVE_STATUSES.has(item.status)) return false;
    } else if (status === "done") {
      if (item.status !== "done") return false;
    } else if (status === "archived") {
      if (item.status !== "archived") return false;
    } else if (status && status !== "all") {
      if (item.status !== status) return false;
    }

    if (query) {
      const hay = `${item.title || ""}\n${item.body || ""}\n${searchedToo(item)}`.toLowerCase();
      if (!hay.includes(query)) return false;
    }
    return true;
  });
}

// ---------------------------------------------------------------------------
// Internal utilities
// ---------------------------------------------------------------------------

function clampSplitWidth(val) {
  const n = Number(val);
  if (!Number.isFinite(n)) return BACKLOG_LIST_DEFAULT_WIDTH;
  return Math.max(BACKLOG_LIST_MIN_WIDTH, Math.min(BACKLOG_LIST_MAX_WIDTH, Math.round(n)));
}

function loadSplitWidth() {
  try {
    const raw = localStorage.getItem(BACKLOG_SPLIT_KEY);
    if (!raw) return BACKLOG_LIST_DEFAULT_WIDTH;
    return clampSplitWidth(raw);
  } catch (_) {
    return BACKLOG_LIST_DEFAULT_WIDTH;
  }
}

function saveSplitWidth(w) {
  remember(BACKLOG_SPLIT_KEY, String(clampSplitWidth(w)));
}

function loadCollapsedSections() {
  const set = new Set();
  try {
    const raw = JSON.parse(localStorage.getItem(BACKLOG_COLLAPSED_KEY) || "[]");
    if (Array.isArray(raw)) {
      for (const k of raw) {
        if (typeof k === "string" && k) set.add(k);
      }
    }
  } catch (_) {}
  return set;
}

function saveCollapsedSections(set) {
  remember(BACKLOG_COLLAPSED_KEY, JSON.stringify(Array.from(set)));
}

function collapseToken(folderKey) {
  return folderKey || GENERAL_COLLAPSE_TOKEN;
}

function addSelectOpt(selectEl, value, label, selected = false) {
  const opt = document.createElement("option");
  opt.value = value;
  opt.textContent = label;
  if (selected) opt.selected = true;
  selectEl.appendChild(opt);
  return opt;
}

async function copyTextToClipboard(text) {
  if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  if (typeof document.execCommand === "function") {
    document.execCommand("copy");
  }
  ta.remove();
}

async function exportMarkdownFile(filename, content) {
  const api = typeof window !== "undefined" ? window.pywebview?.api : null;
  if (api && typeof api.save_markdown_file === "function") {
    const res = await api.save_markdown_file(filename, content);
    if (res && res.ok) {
      showToast(`Exported to ${res.path}`);
      return true;
    }
    if (res && res.cancelled) return false;
    throw new Error(res?.error || "Could not export markdown file.");
  }

  // Browser fallback: download Blob as .md
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.endsWith(".md") ? filename : `${filename}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`Downloaded ${a.download}`);
  return true;
}

async function pickFolderNative() {
  const api = typeof window !== "undefined" ? window.pywebview?.api : null;
  if (api && typeof api.pick_folder === "function") {
    try {
      const picked = await api.pick_folder();
      return picked ? String(picked) : null;
    } catch (_) {
      return null;
    }
  }
  return null;
}

function hasTransferType(dt, mime) {
  if (!dt || !dt.types) return false;
  if (typeof dt.types.includes === "function") return dt.types.includes(mime);
  if (typeof dt.types.contains === "function") return dt.types.contains(mime);
  return Array.from(dt.types).includes(mime);
}

function isBacklogItemDrag(dt) {
  if (
    hasTransferType(dt, "application/x-bridge-folder") ||
    hasTransferType(dt, "application/x-bridge-session") ||
    hasTransferType(dt, "application/x-bridge-blueprint")
  ) {
    return false;
  }
  return hasTransferType(dt, BACKLOG_ITEM_MIME) || Boolean(store.draggingBacklogItemId);
}

/** While something is dragged over an element. When the mouse comes to rest right after it came in, the page on Linux hears
 * no more than that, and what is let go then is taken only if that was. */
function whileOver(el, fn) {
  el.addEventListener("dragenter", fn);
  el.addEventListener("dragover", fn);
}

function enrichSessionEntry(entry) {
  const live = entry?.session_id ? store.sessions.get(entry.session_id) : null;
  if (live) {
    return {
      ...entry,
      exists: true,
      title: live.title || entry.title || "",
      state: live.state || entry.state || "stopped",
      harness: live.harness || entry.harness || "",
      model: live.model || entry.model || "",
      unseen_done: Boolean(live.unseen_done),
    };
  }
  return { ...entry };
}

function primarySessionBadge(item) {
  const sessions = Array.isArray(item?.sessions) ? item.sessions.map(enrichSessionEntry) : [];
  const live = sessions.filter((s) => s && s.exists);
  if (live.length === 0) return null;
  const priority = { waiting: 0, working: 1, starting: 2, idle: 3, failed: 4, stopped: 5 };
  live.sort((a, b) => (priority[a.state] ?? 9) - (priority[b.state] ?? 9));
  return live[0];
}

function stripLeadingListOrHeading(line) {
  return String(line || "")
    .trim()
    .replace(/^#{1,6}\s+/, "")
    .replace(/^(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?/, "")
    .trim();
}

function mergeItemsIntoStore(updatedItems) {
  const incoming = Array.isArray(updatedItems) ? updatedItems.filter((x) => x && x.id) : [];
  if (incoming.length === 0) return;
  const byId = new Map(incoming.map((it) => [it.id, it]));
  const next = [];
  const seen = new Set();
  for (const cur of store.backlogItems || []) {
    if (!cur || !cur.id) continue;
    if (byId.has(cur.id)) {
      next.push(byId.get(cur.id));
    } else {
      next.push(cur);
    }
    seen.add(cur.id);
  }
  for (const it of incoming) {
    if (!seen.has(it.id)) next.push(it);
  }
  setBacklog({ items: next });
}

function removeItemFromStore(itemId) {
  const next = (store.backlogItems || [])
    .filter((it) => it && it.id !== itemId)
    .map((it) =>
      it.parent_id === itemId ? { ...it, parent_id: null, parent_title: null } : it
    );
  setBacklog({ items: next });
}

// ---------------------------------------------------------------------------
// Main controller: initBacklog(rootEl, actions)
// ---------------------------------------------------------------------------

export function initBacklog(rootEl, actions) {
  if (!rootEl) {
    return {
      render() {},
      refresh() {},
      flushPendingSave() {
        return Promise.resolve(null);
      },
      hasOpenModal() {
        return false;
      },
    };
  }

  let splitWidth = loadSplitWidth();
  const collapsedSections = loadCollapsedSections();
  const filters = {
    query: "",
    kind: "all",
    status: "active",
  };
  const quickAddDrafts = new Map(); // folderKey -> { kind, text }

  // Active editor & autosave state
  let activeItemId = null;
  // What is typed and not saved yet: item id -> { field: value }, a new object with every key. It stays until Bridge has that very
  // object, so a save that fails loses nothing, whichever item is open by then.
  const unsaved = new Map();
  const onTheWay = new Map(); // item id -> { typed, done }: its last save, while that is not answered
  const failed = new Set(); // the items whose last save failed
  let tryAgainTimer = null;
  let autosaveTimer = null;
  let editorMode = "edit"; // "edit" | "preview"
  let defaultsOpen = false;
  let extractOpen = false;
  let extractMode = "single"; // "single" | "bullets"
  let deleteArmedForId = null;
  let deleteArmTimer = null;
  let activeRowMenu = null;
  let linkFolderTargetItemId = null;
  let wasVisible = false;
  let dragBegan = 0;
  let pressedAt = 0; // when the mouse button went down on the list, 0 once it is up
  let draggedSection = null; // { key, x, y }: the section that is dragged, and where it was taken up
  let lastListRenderSig = "";
  const probingHarnesses = new Set();

  function getSavedFolders() {
    return Array.isArray(store.settings?.saved_folders) ? store.settings.saved_folders : [];
  }

  function getOwnOrder() {
    return Array.isArray(store.settings?.backlog_order) ? store.settings.backlog_order : [];
  }

  function findItemById(id) {
    if (!id) return null;
    return (store.backlogItems || []).find((it) => it && it.id === id) || null;
  }

  function applySplitWidth(width) {
    splitWidth = clampSplitWidth(width);
    if (listPaneEl.style && typeof listPaneEl.style.setProperty === "function") {
      listPaneEl.style.setProperty("--backlog-list-w", `${splitWidth}px`);
    }
    listPaneEl.style.flexBasis = `${splitWidth}px`;
    listPaneEl.style.width = `${splitWidth}px`;
  }

  function closeRowMenu() {
    if (activeRowMenu) {
      activeRowMenu.remove();
      activeRowMenu = null;
    }
  }

  function resetDeleteArm() {
    deleteArmedForId = null;
    clearTimeout(deleteArmTimer);
    deleteArmTimer = null;
    syncDeleteButton();
  }

  // -------------------------------------------------------------------------
  // Build static shell once (preserves editor focus across live updates)
  // -------------------------------------------------------------------------

  rootEl.textContent = "";

  // Top bar
  const topbar = document.createElement("div");
  topbar.className = "backlog-topbar";

  const topLeft = document.createElement("div");
  topLeft.className = "backlog-topbar-left";
  const heading = document.createElement("h1");
  heading.textContent = "Backlog";
  const topSummary = document.createElement("span");
  topSummary.className = "backlog-topbar-summary";
  topSummary.textContent = "0 open tasks";
  const sourceLine = document.createElement("button");
  sourceLine.type = "button";
  sourceLine.className = "backlog-source-line";
  sourceLine.hidden = true;
  sourceLine.title = "Look again, and try again what could not be sent";
  sourceLine.addEventListener("click", () => {
    if (!store.taskSource) return;
    askSource({ again: true });
    store.taskSource = { ...store.taskSource, kind: "asking" };
    syncSourceLine();
  });
  topLeft.appendChild(heading);
  topLeft.appendChild(topSummary);
  topLeft.appendChild(sourceLine);

  const topRight = document.createElement("div");
  topRight.className = "backlog-topbar-right";

  const btnNewTask = document.createElement("button");
  btnNewTask.type = "button";
  btnNewTask.className = "btn btn-primary";
  btnNewTask.dataset.action = "new-task";
  btnNewTask.textContent = "+ New Task";

  const btnNewDump = document.createElement("button");
  btnNewDump.type = "button";
  btnNewDump.className = "btn";
  btnNewDump.dataset.action = "new-dump";
  btnNewDump.textContent = "+ Brain Dump";

  const btnNewNote = document.createElement("button");
  btnNewNote.type = "button";
  btnNewNote.className = "btn";
  btnNewNote.dataset.action = "new-note";
  btnNewNote.textContent = "+ Note";

  const btnLinkFolder = document.createElement("button");
  btnLinkFolder.type = "button";
  btnLinkFolder.className = "btn";
  btnLinkFolder.dataset.action = "link-folder";
  btnLinkFolder.textContent = "+ Link folder";
  btnLinkFolder.title = "Pin a project folder to both Backlog and the left sidebar";

  const btnBackPanes = document.createElement("button");
  btnBackPanes.type = "button";
  btnBackPanes.className = "btn btn-ghost";
  btnBackPanes.dataset.action = "back-to-panes";
  btnBackPanes.textContent = "Back to Panes";

  const triageButton = initTriageButton(actions);
  topRight.appendChild(triageButton.el);
  topRight.appendChild(btnNewTask);
  topRight.appendChild(btnNewDump);
  topRight.appendChild(btnNewNote);
  topRight.appendChild(btnLinkFolder);
  topRight.appendChild(btnBackPanes);
  topbar.appendChild(topLeft);
  topbar.appendChild(topRight);
  rootEl.appendChild(topbar);

  // Inline "+ Link folder" fallback bar (when native pywebview folder picker is unavailable)
  const linkFolderBar = document.createElement("div");
  linkFolderBar.className = "backlog-link-folder-bar";
  linkFolderBar.hidden = true;
  const linkFolderLabel = document.createElement("span");
  linkFolderLabel.className = "backlog-link-folder-label";
  linkFolderLabel.textContent = "Pin project folder:";
  const linkFolderInput = document.createElement("input");
  linkFolderInput.type = "text";
  linkFolderInput.className = "backlog-link-folder-input";
  linkFolderInput.placeholder = EXAMPLE_FOLDER;
  linkFolderInput.setAttribute("aria-label", "Project folder path");
  const btnLinkFolderOk = document.createElement("button");
  btnLinkFolderOk.type = "button";
  btnLinkFolderOk.className = "btn btn-primary";
  btnLinkFolderOk.textContent = "Link";
  const btnLinkFolderCancel = document.createElement("button");
  btnLinkFolderCancel.type = "button";
  btnLinkFolderCancel.className = "btn btn-ghost";
  btnLinkFolderCancel.textContent = "×";
  btnLinkFolderCancel.setAttribute("aria-label", "Cancel");
  linkFolderBar.appendChild(linkFolderLabel);
  linkFolderBar.appendChild(linkFolderInput);
  linkFolderBar.appendChild(btnLinkFolderOk);
  linkFolderBar.appendChild(btnLinkFolderCancel);
  rootEl.appendChild(linkFolderBar);

  // Master-detail split
  const splitEl = document.createElement("div");
  splitEl.className = "backlog-split";

  // Left column: Filters + Project sections
  const listPaneEl = document.createElement("aside");
  listPaneEl.className = "backlog-list-pane";
  listPaneEl.setAttribute("aria-label", "Backlog projects and items");

  const filtersEl = document.createElement("div");
  filtersEl.className = "backlog-filters";

  const searchRow = document.createElement("div");
  searchRow.className = "backlog-search-row";
  const searchInput = document.createElement("input");
  searchInput.type = "text";
  searchInput.className = "backlog-search-input";
  searchInput.placeholder = "Search title & body…";
  searchInput.setAttribute("aria-label", "Search backlog items");
  const searchClearBtn = document.createElement("button");
  searchClearBtn.type = "button";
  searchClearBtn.className = "backlog-search-clear";
  searchClearBtn.textContent = "×";
  searchClearBtn.title = "Clear search";
  searchClearBtn.hidden = true;
  searchRow.appendChild(searchInput);
  searchRow.appendChild(searchClearBtn);

  const filterBar = document.createElement("div");
  filterBar.className = "backlog-filter-bar";

  const kindSeg = document.createElement("div");
  kindSeg.className = "backlog-kind-pills";
  kindSeg.setAttribute("role", "group");
  kindSeg.setAttribute("aria-label", "Filter by type");

  const kindButtons = [
    { key: "all", label: "All" },
    { key: "task", label: "Tasks" },
    { key: "brain_dump", label: "Dumps" },
    { key: "note", label: "Notes" },
  ].map((opt) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "backlog-filter-pill";
    btn.dataset.kindFilter = opt.key;
    btn.textContent = opt.label;
    if (opt.key === filters.kind) btn.classList.add("active");
    btn.addEventListener("click", () => {
      filters.kind = opt.key;
      kindButtons.forEach((b) => b.classList.toggle("active", b.dataset.kindFilter === filters.kind));
      lastListRenderSig = "";
      renderList();
    });
    kindSeg.appendChild(btn);
    return btn;
  });

  const statusSelect = document.createElement("select");
  statusSelect.className = "backlog-status-filter";
  statusSelect.setAttribute("aria-label", "Filter by status");
  addSelectOpt(statusSelect, "active", "Active", true);
  addSelectOpt(statusSelect, "done", "Done", false);
  addSelectOpt(statusSelect, "archived", "Archived", false);
  addSelectOpt(statusSelect, "all", "All statuses", false);
  statusSelect.addEventListener("change", () => {
    filters.status = statusSelect.value || "active";
    lastListRenderSig = "";
    renderList();
  });

  filterBar.appendChild(kindSeg);
  filterBar.appendChild(statusSelect);

  // By folder, or as the last triage has put the tasks (ON-047)
  const viewSeg = document.createElement("div");
  viewSeg.className = "backlog-kind-pills backlog-view-switch";
  viewSeg.setAttribute("role", "group");
  viewSeg.setAttribute("aria-label", "How the tasks are arranged");
  const viewButtons = [
    { key: "folders", label: "By folder" },
    { key: "order", label: "In order" },
  ].map((opt) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "backlog-filter-pill";
    btn.dataset.view = opt.key;
    btn.textContent = opt.label;
    btn.addEventListener("click", () => {
      setSettings({ ...store.settings, backlog_view: opt.key });
      renderList();
      actions.saveSettings({ backlog_view: opt.key }).catch((err) => showToast(err?.message || "Could not keep this", "error"));
    });
    viewSeg.appendChild(btn);
    return btn;
  });

  /** Whether the list shows the order of the last triage. As long as no triage has put anything down, there is none. */
  function isInOrder() {
    return store.settings?.backlog_view === "order" && store.backlogItems.some((item) => item.triage);
  }

  function syncViewSwitch() {
    const on = isInOrder();
    viewSeg.hidden = !store.backlogItems.some((item) => item.triage);
    filterBar.hidden = on; // there all of them are open tasks
    for (const btn of viewButtons) {
      const isIt = (btn.dataset.view === "order") === on;
      btn.classList.toggle("active", isIt);
      btn.setAttribute("aria-pressed", String(isIt));
    }
  }

  filtersEl.appendChild(searchRow);
  filtersEl.appendChild(filterBar);
  filtersEl.appendChild(viewSeg);

  const listScrollEl = document.createElement("div");
  listScrollEl.className = "backlog-list-scroll";
  listScrollEl.addEventListener("pointerdown", () => (pressedAt = Date.now()));
  for (const end of ["pointerup", "pointercancel"]) {
    window.addEventListener(end, () => {
      if (!pressedAt) return;
      pressedAt = 0;
      setTimeout(renderList); // the click comes right behind this
    });
  }

  listPaneEl.appendChild(filtersEl);
  listPaneEl.appendChild(listScrollEl);

  // Draggable splitter between list & editor
  const splitterEl = document.createElement("div");
  splitterEl.className = "backlog-splitter";
  splitterEl.setAttribute("role", "separator");
  splitterEl.setAttribute("aria-orientation", "vertical");
  splitterEl.setAttribute("aria-label", "Resize backlog list");
  splitterEl.title = "Drag to resize (double-click to reset)";
  splitterEl.setAttribute("tabindex", "0");

  // Right column: Full-height Markdown Editor
  const editorPaneEl = document.createElement("div");
  editorPaneEl.className = "backlog-editor-pane";

  // Empty state
  const emptyStateEl = document.createElement("div");
  emptyStateEl.className = "backlog-editor-empty";
  const emptyTitle = document.createElement("h2");
  emptyTitle.textContent = "Capture tasks, brain dumps & notes per project";
  const emptyDesc = document.createElement("p");
  emptyDesc.textContent =
    "Select an item on the left or start writing below. Everything autosaves cleanly to Bridge so multi-day brain dumps are never lost.";
  const emptyActions = document.createElement("div");
  emptyActions.className = "backlog-empty-actions";

  const emptyBtnTask = document.createElement("button");
  emptyBtnTask.type = "button";
  emptyBtnTask.className = "btn btn-primary";
  emptyBtnTask.textContent = "+ New Task";

  const emptyBtnDump = document.createElement("button");
  emptyBtnDump.type = "button";
  emptyBtnDump.className = "btn";
  emptyBtnDump.textContent = "+ New Brain Dump";

  const emptyBtnNote = document.createElement("button");
  emptyBtnNote.type = "button";
  emptyBtnNote.className = "btn";
  emptyBtnNote.textContent = "+ New Note";

  emptyActions.appendChild(emptyBtnTask);
  emptyActions.appendChild(emptyBtnDump);
  emptyActions.appendChild(emptyBtnNote);
  emptyStateEl.appendChild(emptyTitle);
  emptyStateEl.appendChild(emptyDesc);
  emptyStateEl.appendChild(emptyActions);

  // Editor shell (persistent DOM for active item)
  const editorShellEl = document.createElement("div");
  editorShellEl.className = "backlog-editor-shell";
  editorShellEl.hidden = true;

  // Editor Header (Title + Save status + Meta controls)
  const editorHeadEl = document.createElement("div");
  editorHeadEl.className = "backlog-editor-head";

  const titleRow = document.createElement("div");
  titleRow.className = "backlog-title-row";
  const titleInput = document.createElement("input");
  titleInput.type = "text";
  titleInput.className = "backlog-title-input";
  titleInput.placeholder = "Item title…";
  titleInput.setAttribute("aria-label", "Item title");

  const saveStatusEl = document.createElement("span");
  saveStatusEl.className = "backlog-save-status is-saved";
  saveStatusEl.textContent = "Saved";

  titleRow.appendChild(titleInput);
  titleRow.appendChild(saveStatusEl);

  const metaRow = document.createElement("div");
  metaRow.className = "backlog-meta-row";

  // Type segmented switch
  const typeSeg = document.createElement("div");
  typeSeg.className = "seg backlog-type-seg";
  typeSeg.setAttribute("role", "group");
  typeSeg.setAttribute("aria-label", "Item type");

  const typeButtons = [
    { key: "task", label: "Task" },
    { key: "brain_dump", label: "Brain dump" },
    { key: "note", label: "Note" },
  ].map((opt) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.dataset.kind = opt.key;
    btn.textContent = opt.label;
    btn.addEventListener("click", () => {
      const item = findItemById(activeItemId);
      if (!item || item.kind === opt.key) return;
      patchItemImmediate(item.id, { kind: opt.key });
    });
    typeSeg.appendChild(btn);
    return btn;
  });

  const editorStatusSelect = document.createElement("select");
  editorStatusSelect.className = "backlog-meta-select";
  editorStatusSelect.dataset.control = "status";
  editorStatusSelect.setAttribute("aria-label", "Item status");

  const editorFolderSelect = document.createElement("select");
  editorFolderSelect.className = "backlog-meta-select backlog-folder-select";
  editorFolderSelect.dataset.control = "folder";
  editorFolderSelect.setAttribute("aria-label", "Project folder");

  const editorPrioritySelect = document.createElement("select");
  editorPrioritySelect.className = "backlog-meta-select";
  editorPrioritySelect.dataset.control = "priority";
  editorPrioritySelect.setAttribute("aria-label", "Priority");
  for (const [k, label] of Object.entries(PRIORITY_LABELS)) {
    addSelectOpt(editorPrioritySelect, k, label, false);
  }

  const outsideStrip = document.createElement("div");
  outsideStrip.className = "backlog-outside-strip";
  outsideStrip.hidden = true;

  metaRow.appendChild(typeSeg);
  metaRow.appendChild(editorStatusSelect);
  metaRow.appendChild(editorFolderSelect);
  metaRow.appendChild(editorPrioritySelect);

  editorHeadEl.appendChild(titleRow);
  editorHeadEl.appendChild(outsideStrip);
  editorHeadEl.appendChild(metaRow);

  // Editor Action Toolbar
  const toolbarEl = document.createElement("div");
  toolbarEl.className = "backlog-editor-toolbar";

  const toolbarPrimary = document.createElement("div");
  toolbarPrimary.className = "backlog-toolbar-group";

  const btnRunItem = document.createElement("button");
  btnRunItem.type = "button";
  btnRunItem.className = "btn btn-primary";
  btnRunItem.dataset.action = "run-item";
  btnRunItem.textContent = "▶ Run in session…";

  const btnConvertTask = document.createElement("button");
  btnConvertTask.type = "button";
  btnConvertTask.className = "btn";
  btnConvertTask.dataset.action = "convert-task";
  btnConvertTask.textContent = "Convert to Task";

  const btnExtract = document.createElement("button");
  btnExtract.type = "button";
  btnExtract.className = "btn";
  btnExtract.dataset.action = "extract";
  btnExtract.textContent = "Extract to Task…";

  const btnPromptify = document.createElement("button");
  btnPromptify.type = "button";
  btnPromptify.className = "btn backlog-btn-promptify";
  btnPromptify.dataset.action = "promptify";
  btnPromptify.textContent = "✨ Send to Promptify…";

  toolbarPrimary.appendChild(btnRunItem);
  toolbarPrimary.appendChild(btnConvertTask);
  toolbarPrimary.appendChild(btnExtract);
  toolbarPrimary.appendChild(btnPromptify);

  const toolbarRight = document.createElement("div");
  toolbarRight.className = "backlog-toolbar-group backlog-toolbar-right";

  const modeSeg = document.createElement("div");
  modeSeg.className = "seg backlog-mode-seg";
  const btnModeEdit = document.createElement("button");
  btnModeEdit.type = "button";
  btnModeEdit.dataset.action = "edit";
  btnModeEdit.textContent = "Edit";
  btnModeEdit.classList.add("active");
  const btnModePreview = document.createElement("button");
  btnModePreview.type = "button";
  btnModePreview.dataset.action = "preview";
  btnModePreview.textContent = "Preview";
  modeSeg.appendChild(btnModeEdit);
  modeSeg.appendChild(btnModePreview);

  const btnCopyMd = document.createElement("button");
  btnCopyMd.type = "button";
  btnCopyMd.className = "btn btn-ghost";
  btnCopyMd.dataset.action = "copy-md";
  btnCopyMd.textContent = "Copy .md";

  const btnExportMd = document.createElement("button");
  btnExportMd.type = "button";
  btnExportMd.className = "btn btn-ghost";
  btnExportMd.dataset.action = "export-md";
  btnExportMd.textContent = "Export .md";

  const btnOpenMd = document.createElement("button");
  btnOpenMd.type = "button";
  btnOpenMd.className = "btn btn-ghost";
  btnOpenMd.dataset.action = "open-md";
  btnOpenMd.textContent = "Open snapshot";
  btnOpenMd.title = "Write a read-only .md snapshot under Bridge app data and open it in your configured editor";

  const btnDeleteItem = document.createElement("button");
  btnDeleteItem.type = "button";
  btnDeleteItem.className = "btn btn-ghost backlog-btn-delete";
  btnDeleteItem.dataset.action = "delete-item";
  btnDeleteItem.textContent = "Delete";

  toolbarRight.appendChild(modeSeg);
  toolbarRight.appendChild(btnCopyMd);
  toolbarRight.appendChild(btnExportMd);
  toolbarRight.appendChild(btnOpenMd);
  toolbarRight.appendChild(btnDeleteItem);

  toolbarEl.appendChild(toolbarPrimary);
  toolbarEl.appendChild(toolbarRight);

  // Inline Extractor Panel
  const extractPanelEl = document.createElement("div");
  extractPanelEl.className = "backlog-extract-panel";
  extractPanelEl.hidden = true;

  const extractHead = document.createElement("div");
  extractHead.className = "backlog-extract-head";
  const extractHeading = document.createElement("span");
  extractHeading.className = "backlog-extract-title";
  extractHeading.textContent = "Extract linked child task(s)";
  const extractModeSeg = document.createElement("div");
  extractModeSeg.className = "seg backlog-extract-seg";
  const btnExtractSingle = document.createElement("button");
  btnExtractSingle.type = "button";
  btnExtractSingle.dataset.extractMode = "single";
  btnExtractSingle.textContent = "Single task";
  const btnExtractBullets = document.createElement("button");
  btnExtractBullets.type = "button";
  btnExtractBullets.dataset.extractMode = "bullets";
  btnExtractBullets.textContent = "Split bullets";
  extractModeSeg.appendChild(btnExtractSingle);
  extractModeSeg.appendChild(btnExtractBullets);
  extractHead.appendChild(extractHeading);
  extractHead.appendChild(extractModeSeg);

  const extractSingleWrap = document.createElement("div");
  extractSingleWrap.className = "backlog-extract-single";
  const extractSingleTitle = document.createElement("input");
  extractSingleTitle.type = "text";
  extractSingleTitle.className = "backlog-extract-input";
  extractSingleTitle.placeholder = "Child task title…";
  const extractSingleBody = document.createElement("textarea");
  extractSingleBody.className = "backlog-extract-textarea";
  extractSingleBody.rows = 3;
  extractSingleBody.placeholder = "Optional task details (Markdown)…";
  extractSingleWrap.appendChild(extractSingleTitle);
  extractSingleWrap.appendChild(extractSingleBody);

  const extractBulletsWrap = document.createElement("div");
  extractBulletsWrap.className = "backlog-extract-bullets";
  extractBulletsWrap.hidden = true;
  const extractBulletsTa = document.createElement("textarea");
  extractBulletsTa.className = "backlog-extract-textarea";
  extractBulletsTa.rows = 5;
  extractBulletsTa.placeholder = "- First task\n- Second task\n  Optional indented details";
  const extractBulletsPreview = document.createElement("div");
  extractBulletsPreview.className = "backlog-extract-preview";
  extractBulletsWrap.appendChild(extractBulletsTa);
  extractBulletsWrap.appendChild(extractBulletsPreview);

  const extractFoot = document.createElement("div");
  extractFoot.className = "backlog-extract-foot";
  const btnExtractCancel = document.createElement("button");
  btnExtractCancel.type = "button";
  btnExtractCancel.className = "btn btn-ghost";
  btnExtractCancel.dataset.action = "extract-cancel";
  btnExtractCancel.textContent = "Cancel";
  const btnExtractConfirm = document.createElement("button");
  btnExtractConfirm.type = "button";
  btnExtractConfirm.className = "btn btn-primary";
  btnExtractConfirm.dataset.action = "extract-confirm";
  btnExtractConfirm.textContent = "Create child task";
  extractFoot.appendChild(btnExtractCancel);
  extractFoot.appendChild(btnExtractConfirm);

  extractPanelEl.appendChild(extractHead);
  extractPanelEl.appendChild(extractSingleWrap);
  extractPanelEl.appendChild(extractBulletsWrap);
  extractPanelEl.appendChild(extractFoot);

  // Sticky Launch Defaults Bar (collapsible)
  const defaultsBarEl = document.createElement("div");
  defaultsBarEl.className = "backlog-defaults-bar";

  const defaultsToggleBtn = document.createElement("button");
  defaultsToggleBtn.type = "button";
  defaultsToggleBtn.className = "backlog-defaults-toggle";
  defaultsToggleBtn.dataset.action = "toggle-defaults";
  const defaultsChev = document.createElement("span");
  defaultsChev.className = "backlog-defaults-chev";
  defaultsChev.textContent = "▸";
  const defaultsLbl = document.createElement("span");
  defaultsLbl.className = "backlog-defaults-label";
  defaultsLbl.textContent = "Launch defaults";
  const defaultsSummaryEl = document.createElement("span");
  defaultsSummaryEl.className = "backlog-defaults-summary";
  defaultsSummaryEl.textContent = "Inherit";
  defaultsToggleBtn.appendChild(defaultsChev);
  defaultsToggleBtn.appendChild(defaultsLbl);
  defaultsToggleBtn.appendChild(defaultsSummaryEl);

  const defaultsBodyEl = document.createElement("div");
  defaultsBodyEl.className = "backlog-defaults-body";
  defaultsBodyEl.hidden = true;

  function makeDefaultField(labelText, controlKey) {
    const wrap = document.createElement("label");
    wrap.className = "backlog-default-field";
    const span = document.createElement("span");
    span.textContent = labelText;
    const sel = document.createElement("select");
    sel.dataset.defaultField = controlKey;
    wrap.appendChild(span);
    wrap.appendChild(sel);
    return { wrap, sel };
  }

  const defHarness = makeDefaultField("Harness", "default_harness");
  const defModel = makeDefaultField("Model", "default_model");
  const defEffort = makeDefaultField("Effort", "default_effort");
  const defMode = makeDefaultField("Mode", "default_mode");
  const defBlueprint = makeDefaultField("Blueprint", "default_blueprint_id");

  const btnClearDefaults = document.createElement("button");
  btnClearDefaults.type = "button";
  btnClearDefaults.className = "btn btn-ghost backlog-defaults-clear";
  btnClearDefaults.dataset.action = "clear-defaults";
  btnClearDefaults.textContent = "Clear";

  defaultsBodyEl.appendChild(defHarness.wrap);
  defaultsBodyEl.appendChild(defModel.wrap);
  defaultsBodyEl.appendChild(defEffort.wrap);
  defaultsBodyEl.appendChild(defMode.wrap);
  defaultsBodyEl.appendChild(defBlueprint.wrap);
  defaultsBodyEl.appendChild(btnClearDefaults);

  defaultsBarEl.appendChild(defaultsToggleBtn);
  defaultsBarEl.appendChild(defaultsBodyEl);

  // Scrollable Editor Body + Context Panels
  const editorScrollEl = document.createElement("div");
  editorScrollEl.className = "backlog-editor-scroll";

  // Parent link strip
  const parentStripEl = document.createElement("div");
  parentStripEl.className = "backlog-parent-strip";
  parentStripEl.hidden = true;

  // Body editor + Preview wrap
  const bodyWrapEl = document.createElement("div");
  bodyWrapEl.className = "backlog-body-wrap";

  const bodyTextarea = document.createElement("textarea");
  bodyTextarea.className = "backlog-body-textarea";
  bodyTextarea.placeholder =
    "Write task notes, acceptance criteria, or a multi-day brain dump in Markdown…\n\nTip: Highlight text or write `- ` bullet lines, then click Extract to Task…";
  bodyTextarea.setAttribute("aria-label", "Item Markdown body");

  const bodyPreviewEl = document.createElement("div");
  bodyPreviewEl.className = "backlog-body-preview md-body plan-preview";
  bodyPreviewEl.hidden = true;

  bodyWrapEl.appendChild(bodyTextarea);
  bodyWrapEl.appendChild(bodyPreviewEl);

  // Extracted child tasks panel
  const childrenPanelEl = document.createElement("section");
  childrenPanelEl.className = "backlog-children-panel";
  childrenPanelEl.hidden = true;

  // Linked sessions panel
  const sessionsPanelEl = document.createElement("section");
  sessionsPanelEl.className = "backlog-sessions-panel";
  sessionsPanelEl.hidden = true;

  editorScrollEl.appendChild(parentStripEl);
  editorScrollEl.appendChild(bodyWrapEl);
  editorScrollEl.appendChild(childrenPanelEl);
  editorScrollEl.appendChild(sessionsPanelEl);

  editorShellEl.appendChild(editorHeadEl);
  editorShellEl.appendChild(toolbarEl);
  editorShellEl.appendChild(extractPanelEl);
  editorShellEl.appendChild(defaultsBarEl);
  editorShellEl.appendChild(editorScrollEl);

  editorPaneEl.appendChild(emptyStateEl);
  editorPaneEl.appendChild(editorShellEl);

  splitEl.appendChild(listPaneEl);
  splitEl.appendChild(splitterEl);
  splitEl.appendChild(editorPaneEl);
  rootEl.appendChild(splitEl);

  applySplitWidth(splitWidth);

  // -------------------------------------------------------------------------
  // Save status & autosave engine
  // -------------------------------------------------------------------------

  /** "saved" | "unsaved" | "saving" | "error" */
  function setSaveStatus(nextState, labelOverride = null) {
    saveStatusEl.classList.remove("is-saved", "is-unsaved", "is-saving", "is-error");
    if (nextState === "unsaved") {
      saveStatusEl.classList.add("is-unsaved");
      saveStatusEl.textContent = labelOverride || "Unsaved";
    } else if (nextState === "saving") {
      saveStatusEl.classList.add("is-saving");
      saveStatusEl.textContent = labelOverride || "Saving…";
    } else if (nextState === "error") {
      saveStatusEl.classList.add("is-error");
      saveStatusEl.textContent = labelOverride || "Save failed";
    } else {
      saveStatusEl.classList.add("is-saved");
      saveStatusEl.textContent = labelOverride || "Saved";
    }
  }

  function queueAutosave(field, value) {
    if (!activeItemId) return;
    unsaved.set(activeItemId, { ...unsaved.get(activeItemId), [field]: value });
    setSaveStatus("unsaved");
    clearTimeout(autosaveTimer);
    autosaveTimer = setTimeout(() => {
      autosaveTimer = null;
      flushPendingSave();
    }, BACKLOG_AUTOSAVE_MS);
  }

  function flushPendingSave() {
    clearTimeout(autosaveTimer);
    autosaveTimer = null;
    return saveItem(activeItemId);
  }

  function saveItem(itemId) {
    const typed = unsaved.get(itemId);
    const going = onTheWay.get(itemId);
    if (going && going.typed === typed) return going.done; // this very text is on its way

    const patch = { ...typed };
    if ("title" in patch) {
      patch.title = String(patch.title || "").trim();
      if (!patch.title) delete patch.title; // BacklogStore rejects an empty title
    }
    if (Object.keys(patch).length === 0) {
      forgetTyped(itemId);
      if (itemId === activeItemId) setSaveStatus("saved");
      return Promise.resolve(null);
    }
    if (!actions?.ws?.call) return Promise.resolve(null);

    if (itemId === activeItemId) setSaveStatus("saving");
    const done = actions.ws
      .call("backlog_update", { item_id: itemId, patch })
      .then((res) => {
        if (unsaved.get(itemId) === typed) forgetTyped(itemId); // else more was typed since, and goes with the next save
        if (res && res.item) {
          mergeItemsIntoStore([res.item]);
          if (store.view === "backlog") {
            lastListRenderSig = "";
            renderList();
          }
        }
        if (itemId === activeItemId && !unsaved.has(itemId)) setSaveStatus("saved");
        return res?.item || null;
      })
      .catch((err) => {
        if (!unsaved.has(itemId)) return null; // a later save has brought it, or it was given up meanwhile
        const why = err?.message || "Bridge did not take it";
        const item = findItemById(itemId);
        if (!item) {
          forgetTyped(itemId); // it was deleted meanwhile, so there is no place for it
          showToast(why, "error");
          return null;
        }
        if (!failed.has(itemId)) showToast(`"${item.title}" is not saved yet: ${why}`, "error");
        setFailed(itemId, true);
        if (itemId === activeItemId) setSaveStatus("error");
        tryAgainTimer ??= setTimeout(() => {
          tryAgainTimer = null;
          saveAll();
        }, BACKLOG_TRY_AGAIN_MS);
        return null;
      })
      .finally(() => {
        if (onTheWay.get(itemId)?.typed === typed) onTheWay.delete(itemId);
      });
    onTheWay.set(itemId, { typed, done });
    return done;
  }

  function saveAll() {
    for (const itemId of Array.from(unsaved.keys())) saveItem(itemId);
  }

  function setFailed(itemId, has) {
    if (has) failed.add(itemId);
    else failed.delete(itemId);
    if (failed.size > 0) {
      rootEl.dataset.unsaved = "true"; // losable.js asks for it
      return;
    }
    delete rootEl.dataset.unsaved;
    clearTimeout(tryAgainTimer);
    tryAgainTimer = null;
  }

  function forgetTyped(itemId) {
    unsaved.delete(itemId);
    setFailed(itemId, false);
  }

  /** Have the service change an item, and show it as it is then, also when it refuses. */
  async function changeItem(op, params, toastMsg, failMsg) {
    if (!params.item_id || !actions?.ws?.call) return null;
    if (params.item_id === activeItemId) {
      await flushPendingSave();
    }
    let changed = null;
    try {
      const res = await actions.ws.call(op, params);
      changed = res?.item || null;
      if (changed) mergeItemsIntoStore([changed]);
      if (toastMsg) showToast(typeof toastMsg === "function" ? toastMsg(changed) : toastMsg);
    } catch (err) {
      showToast(err?.message || failMsg, "error");
    }
    if (store.view === "backlog") {
      lastListRenderSig = "";
      renderList();
      const active = findItemById(activeItemId);
      if (active) syncEditorFromItem(active, { force: false });
    }
    return changed;
  }

  function patchItemImmediate(itemId, patch, toastMsg = "") {
    return changeItem("backlog_update", { item_id: itemId, patch }, toastMsg, "Could not update backlog item");
  }

  /** Into the folder of this name, here or on another computer; "" is none. Only for a task from elsewhere. */
  function sortItem(itemId, name, toastMsg = "") {
    return changeItem("tasks_sort", { item_id: itemId, name }, toastMsg, "Could not sort this task");
  }

  function hideOrShow(item) {
    const hidden = item.status === "archived";
    return patchItemImmediate(item.id, { status: hidden ? "backlog" : "archived" }, hidden ? "" : `Hidden here. It stays in ${item.outside.label}.`);
  }

  // -------------------------------------------------------------------------
  // Item CRUD, folder pinning, export, launch hooks
  // -------------------------------------------------------------------------

  async function pinFolder(folderPath) {
    const cleaned = String(folderPath || "").trim();
    if (!cleaned) return false;
    const key = normalizeFolderKey(cleaned);
    const current = getSavedFolders();
    if (current.some((f) => normalizeFolderKey(f.path) === key)) {
      return true;
    }
    const next = [...current, { path: cleaned, collapsed: true }];
    try {
      await actions.saveSettings({ saved_folders: next });
      showToast(`Pinned "${folderName(cleaned)}"`);
      return true;
    } catch (err) {
      showToast(err?.message || "Could not pin folder", "error");
      return false;
    }
  }

  function closeLinkFolderBar() {
    linkFolderBar.hidden = true;
    linkFolderInput.value = "";
    linkFolderTargetItemId = null;
  }

  async function openLinkFolderFlow(assignItemId = null) {
    const picked = await pickFolderNative();
    if (picked) {
      await pinFolder(picked);
      if (assignItemId) {
        await patchItemImmediate(assignItemId, { folder: picked });
      }
      return;
    }
    linkFolderTargetItemId = assignItemId;
    linkFolderBar.hidden = false;
    linkFolderInput.value = store.lastFolder || "";
    linkFolderInput.focus();
    linkFolderInput.select();
  }

  async function createItem({ title, kind = "task", folder = null, focusBody = false } = {}) {
    const cleanTitle = String(title || "").trim();
    if (!cleanTitle || !actions?.ws?.call) return null;
    await flushPendingSave();
    try {
      const res = await actions.ws.call("backlog_create", {
        title: cleanTitle,
        kind,
        folder: folder || null,
      });
      if (res && res.item) {
        mergeItemsIntoStore([res.item]);
        // Make sure the newly created item is visible under active filters
        if (filters.kind !== "all" && filters.kind !== res.item.kind) {
          filters.kind = "all";
          kindButtons.forEach((b) => b.classList.toggle("active", b.dataset.kindFilter === "all"));
        }
        if (filters.status === "done" || filters.status === "archived") {
          filters.status = "active";
          statusSelect.value = "active";
        }
        selectItem(res.item.id, { focusTitle: !focusBody, focusBody });
        return res.item;
      }
    } catch (err) {
      showToast(err?.message || "Could not create backlog item", "error");
    }
    return null;
  }

  function defaultNewItemFolder() {
    const cur = findItemById(activeItemId);
    if (cur && cur.folder) return cur.folder;
    const saved = getSavedFolders();
    if (saved.length > 0 && saved[0].path) return saved[0].path;
    return store.lastFolder || null;
  }

  async function createBlankItem(kind) {
    const defaultTitle =
      kind === "brain_dump"
        ? "Untitled brain dump"
        : kind === "note"
        ? "Untitled note"
        : "Untitled task";
    const item = await createItem({
      title: defaultTitle,
      kind,
      folder: defaultNewItemFolder(),
      focusBody: false,
    });
    if (item) {
      titleInput.focus();
      titleInput.select();
    }
  }

  function worthAsking(item) {
    const body = unsaved.get(item.id)?.body ?? item.body;
    return Boolean(String(body || "").trim()) || Number(item.children_count || 0) > 0;
  }

  /** `asked`: the operator has said yes already. */
  async function deleteItemWithConfirm(item, { asked = false } = {}) {
    if (!item || !actions?.ws?.call) return;
    if (!asked && worthAsking(item) && deleteArmedForId !== item.id) {
      deleteArmedForId = item.id;
      clearTimeout(deleteArmTimer);
      deleteArmTimer = setTimeout(() => {
        resetDeleteArm();
      }, 4000);
      syncDeleteButton();
      return;
    }

    resetDeleteArm();
    if (item.id === activeItemId) {
      clearTimeout(autosaveTimer);
      autosaveTimer = null;
    }
    try {
      await actions.ws.call("backlog_delete", { item_id: item.id });
      forgetTyped(item.id);
      removeItemFromStore(item.id);
      if (activeItemId === item.id) {
        activeItemId = null;
        selectBacklogItem(null);
      }
      showToast(`Deleted "${item.title}"`);
      render();
    } catch (err) {
      showToast(err?.message || "Could not delete item", "error");
    }
  }

  async function handleCopyItemMd(item) {
    if (!item || !actions?.ws?.call) return;
    if (item.id === activeItemId) await flushPendingSave();
    try {
      const res = await actions.ws.call("backlog_export_md", { item_id: item.id });
      await copyTextToClipboard(res?.markdown || "");
      showToast("Copied Markdown to clipboard");
    } catch (err) {
      showToast(err?.message || "Could not copy Markdown", "error");
    }
  }

  async function handleExportItemMd(item) {
    if (!item || !actions?.ws?.call) return;
    if (item.id === activeItemId) await flushPendingSave();
    try {
      const res = await actions.ws.call("backlog_export_md", { item_id: item.id });
      if (res && typeof res.markdown === "string") {
        await exportMarkdownFile(res.filename || "backlog-item.md", res.markdown);
      }
    } catch (err) {
      showToast(err?.message || "Could not export Markdown", "error");
    }
  }

  async function handleExportProjectMd(section) {
    if (!section || !actions?.ws?.call) return;
    await flushPendingSave();
    try {
      const res = await actions.ws.call("backlog_export_md", {
        folder: section.isGeneral ? null : section.folder,
      });
      if (res && typeof res.markdown === "string") {
        await exportMarkdownFile(res.filename || "backlog-project.md", res.markdown);
      }
    } catch (err) {
      showToast(err?.message || "Could not export project Markdown", "error");
    }
  }

  async function handleOpenItemSnapshot(item) {
    if (!item || !actions?.ws?.call) return;
    if (item.id === activeItemId) await flushPendingSave();
    try {
      const res = await actions.ws.call("backlog_open_md", { item_id: item.id });
      showToast(`Opened snapshot${res?.opener ? ` in ${res.opener}` : ""}`);
    } catch (err) {
      showToast(err?.message || "Could not open snapshot", "error");
    }
  }

  async function handleRunItem(item, opts = {}) {
    if (!item) return;
    if (item.id === activeItemId) await flushPendingSave();
    const fresh = findItemById(item.id) || item;
    if (typeof actions?.openBacklogLaunch === "function") {
      actions.openBacklogLaunch(fresh.id, {
        folder: opts.folder !== undefined ? opts.folder : fresh.folder || "",
        preset: opts.preset || null,
      });
      return;
    }
    if (typeof actions?.openHandoffModal === "function") {
      actions.openHandoffModal({
        folder: opts.folder !== undefined ? opts.folder : fresh.folder || "",
        promptText: buildPromptFromItem(fresh, store.taskSource),
      });
      return;
    }
    showToast("Session launch is not connected yet.");
  }

  async function handlePromptifyItem(item) {
    return handleRunItem(item, { preset: "promptify" });
  }

  function handleOpenLinkedSession(sessionId) {
    if (!sessionId) return;
    flushPendingSave();
    if (typeof actions?.openSessionInFocusedPane === "function") {
      actions.openSessionInFocusedPane(sessionId);
    }
  }

  // -------------------------------------------------------------------------
  // Inline Extract to Task(s) workflow
  // -------------------------------------------------------------------------

  function updateExtractPreview() {
    if (extractMode === "bullets") {
      const parsed = parseBulletLinesForExtract(extractBulletsTa.value);
      extractBulletsPreview.textContent = "";
      if (parsed.length === 0) {
        extractBulletsPreview.textContent = "No bullet lines detected (start lines with `- `, `* `, or `1. `).";
        btnExtractConfirm.disabled = true;
        btnExtractConfirm.textContent = "Create child tasks";
      } else {
        const previewTitles = parsed
          .slice(0, 4)
          .map((t) => `"${t.title}"`)
          .join(", ");
        const extra = parsed.length > 4 ? ` +${parsed.length - 4} more` : "";
        extractBulletsPreview.textContent = `${parsed.length} task${parsed.length === 1 ? "" : "s"} ready: ${previewTitles}${extra}`;
        btnExtractConfirm.disabled = false;
        btnExtractConfirm.textContent = `Create ${parsed.length} child task${parsed.length === 1 ? "" : "s"}`;
      }
    } else {
      const hasTitle = Boolean(extractSingleTitle.value.trim());
      btnExtractConfirm.disabled = !hasTitle;
      btnExtractConfirm.textContent = "Create child task";
    }
  }

  function setExtractMode(mode) {
    extractMode = mode === "bullets" ? "bullets" : "single";
    btnExtractSingle.classList.toggle("active", extractMode === "single");
    btnExtractBullets.classList.toggle("active", extractMode === "bullets");
    extractSingleWrap.hidden = extractMode !== "single";
    extractBulletsWrap.hidden = extractMode !== "bullets";
    updateExtractPreview();
  }

  function openExtractPanel() {
    const item = findItemById(activeItemId);
    if (!item) return;

    const fullBody = bodyTextarea.value || "";
    const selStart = Number(bodyTextarea.selectionStart) || 0;
    const selEnd = Number(bodyTextarea.selectionEnd) || 0;
    const selectedText = selEnd > selStart ? fullBody.slice(selStart, selEnd).trim() : "";

    extractOpen = true;
    extractPanelEl.hidden = false;

    if (selectedText) {
      const selBullets = parseBulletLinesForExtract(selectedText);
      if (selBullets.length >= 2) {
        extractBulletsTa.value = selectedText;
        extractSingleTitle.value = selBullets[0].title;
        extractSingleBody.value = selectedText;
        setExtractMode("bullets");
        extractBulletsTa.focus();
      } else {
        const lines = selectedText.split(/\r?\n/);
        const firstNonEmptyIdx = lines.findIndex((l) => l.trim().length > 0);
        const firstLine = firstNonEmptyIdx >= 0 ? lines[firstNonEmptyIdx] : selectedText;
        const rest = firstNonEmptyIdx >= 0 ? lines.slice(firstNonEmptyIdx + 1).join("\n").trim() : "";
        extractSingleTitle.value = stripLeadingListOrHeading(firstLine);
        extractSingleBody.value = rest;
        extractBulletsTa.value = selectedText;
        setExtractMode("single");
        extractSingleTitle.focus();
        extractSingleTitle.select();
      }
    } else {
      const bodyBullets = parseBulletLinesForExtract(fullBody);
      extractBulletsTa.value = fullBody;
      extractSingleTitle.value = "";
      extractSingleBody.value = "";
      if (bodyBullets.length > 0) {
        setExtractMode("bullets");
        extractBulletsTa.focus();
      } else {
        setExtractMode("single");
        extractSingleTitle.focus();
      }
    }
  }

  function closeExtractPanel() {
    extractOpen = false;
    extractPanelEl.hidden = true;
  }

  async function submitExtract() {
    const item = findItemById(activeItemId);
    if (!item || !actions?.ws?.call) return;

    let tasks = [];
    if (extractMode === "bullets") {
      tasks = parseBulletLinesForExtract(extractBulletsTa.value);
    } else {
      const t = extractSingleTitle.value.trim();
      if (t) {
        tasks = [{ title: t, body: extractSingleBody.value.trim() }];
      }
    }

    if (tasks.length === 0) {
      showToast("Add at least one task to extract.", "error");
      return;
    }

    btnExtractConfirm.disabled = true;
    try {
      await flushPendingSave();
      const res = await actions.ws.call("backlog_extract_tasks", {
        parent_id: item.id,
        tasks,
      });
      const toMerge = [];
      if (res?.parent) toMerge.push(res.parent);
      if (Array.isArray(res?.items)) toMerge.push(...res.items);
      if (toMerge.length > 0) {
        mergeItemsIntoStore(toMerge);
      }
      closeExtractPanel();
      showToast(`Extracted ${tasks.length} child task${tasks.length === 1 ? "" : "s"}`);
      render();
    } catch (err) {
      showToast(err?.message || "Could not extract tasks", "error");
      updateExtractPreview();
    }
  }

  // -------------------------------------------------------------------------
  // Sticky Launch Defaults strip
  // -------------------------------------------------------------------------

  function maybeProbeHarnessOptions(harnessName) {
    if (!harnessName || store.harnesses?.[harnessName]?.options || probingHarnesses.has(harnessName)) {
      return;
    }
    if (typeof actions?.probeHarness !== "function") return;
    probingHarnesses.add(harnessName);
    actions
      .probeHarness(harnessName)
      .then((res) => {
        if (res?.options) {
          setHarnessOptions(harnessName, res.options);
          const cur = findItemById(activeItemId);
          if (cur) syncDefaultsBar(cur);
        }
      })
      .catch(() => {})
      .finally(() => {
        probingHarnesses.delete(harnessName);
      });
  }

  function syncDefaultsBar(item) {
    defaultsChev.textContent = defaultsOpen ? "▾" : "▸";
    defaultsBodyEl.hidden = !defaultsOpen;

    const parts = [];
    if (item.default_harness) parts.push(item.default_harness);
    if (item.default_model) {
      parts.push(formatModelLabel(item.default_harness || store.defaultHarness, item.default_model));
    }
    if (item.default_effort) parts.push(item.default_effort);
    if (item.default_mode) parts.push(item.default_mode);
    if (item.default_blueprint_id) {
      const bp = (store.blueprints || []).find((b) => b.id === item.default_blueprint_id);
      parts.push(bp?.display_title || bp?.name || item.default_blueprint_id);
    }
    defaultsSummaryEl.textContent = parts.length > 0 ? parts.join(" · ") : "Inherit";
    btnClearDefaults.disabled = parts.length === 0;

    // Populate Harness options
    const availableHarnesses = Object.keys(store.harnesses || {});
    defHarness.sel.textContent = "";
    addSelectOpt(defHarness.sel, "", "(inherit)", !item.default_harness);
    const seenH = new Set();
    for (const h of availableHarnesses) {
      seenH.add(h);
      addSelectOpt(defHarness.sel, h, h, item.default_harness === h);
    }
    if (item.default_harness && !seenH.has(item.default_harness)) {
      addSelectOpt(defHarness.sel, item.default_harness, item.default_harness, true);
    }
    defHarness.sel.value = item.default_harness || "";

    const effectiveHarness = item.default_harness || store.defaultHarness || availableHarnesses[0] || "";
    const hOpts = Array.isArray(store.harnesses?.[effectiveHarness]?.options)
      ? store.harnesses[effectiveHarness].options
      : [];

    const fillOptSelect = (sel, optName, currentVal, fallbackVals = []) => {
      sel.textContent = "";
      addSelectOpt(sel, "", "(inherit)", !currentVal);
      const optDef = hOpts.find((o) => o.name === optName);
      let choices = Array.isArray(optDef?.choices) ? optDef.choices : [];
      if (
        optName !== "model" &&
        item.default_model &&
        optDef?.choices_by_model &&
        Array.isArray(optDef.choices_by_model[item.default_model])
      ) {
        choices = optDef.choices_by_model[item.default_model];
      }
      const seen = new Set();
      if (choices.length > 0) {
        for (const c of choices) {
          const val = String(c.value);
          seen.add(val);
          addSelectOpt(sel, val, c.label || val, currentVal === val);
        }
      } else {
        for (const val of fallbackVals) {
          seen.add(val);
          addSelectOpt(sel, val, val, currentVal === val);
        }
      }
      if (currentVal && !seen.has(currentVal)) {
        addSelectOpt(sel, currentVal, currentVal, true);
      }
      sel.value = currentVal || "";
    };

    fillOptSelect(defModel.sel, "model", item.default_model || "");
    fillOptSelect(defEffort.sel, "effort", item.default_effort || "", ["low", "medium", "high"]);
    fillOptSelect(defMode.sel, "mode", item.default_mode || "", [
      "default",
      "acceptEdits",
      "auto",
      "plan",
    ]);

    defBlueprint.sel.textContent = "";
    addSelectOpt(defBlueprint.sel, "", "(inherit)", !item.default_blueprint_id);
    const seenBp = new Set();
    for (const bp of store.blueprints || []) {
      seenBp.add(bp.id);
      addSelectOpt(
        defBlueprint.sel,
        bp.id,
        bp.display_title || bp.name,
        item.default_blueprint_id === bp.id
      );
    }
    if (item.default_blueprint_id && !seenBp.has(item.default_blueprint_id)) {
      addSelectOpt(defBlueprint.sel, item.default_blueprint_id, item.default_blueprint_id, true);
    }
    defBlueprint.sel.value = item.default_blueprint_id || "";
  }

  // -------------------------------------------------------------------------
  // Editor rendering & synchronization
  // -------------------------------------------------------------------------

  function syncDeleteButton() {
    const item = findItemById(activeItemId);
    const armed = Boolean(item && deleteArmedForId === item.id);
    btnDeleteItem.hidden = Boolean(item?.outside?.gone);
    btnDeleteItem.classList.toggle("btn-danger", armed);
    btnDeleteItem.classList.toggle("btn-ghost", !armed);
    btnDeleteItem.textContent = armed ? "Confirm delete?" : "Delete";
    if (item?.outside) btnDeleteItem.textContent = item.status === "archived" ? "Show again" : "Hide in Bridge";
  }

  let previewed = null; // the item and the text that the preview shows

  function renderPreviewContent() {
    const src = bodyTextarea.value || "";
    const label = findItemById(activeItemId)?.outside?.label || "";
    const now = `${activeItemId}\n${label}\n${src}`;
    if (now === previewed) return;
    previewed = now;
    bodyPreviewEl.textContent = "";
    if (!src.trim()) {
      const empty = document.createElement("p");
      empty.className = "backlog-preview-empty";
      empty.textContent = label ? `It has no text in ${label}.` : "Nothing written yet. Switch to Edit to start writing Markdown.";
      bodyPreviewEl.appendChild(empty);
      return;
    }
    bodyPreviewEl.appendChild(renderMarkdown(src, { allowPromptCard: false }));
  }

  function setEditorMode(nextMode) {
    editorMode = nextMode === "preview" ? "preview" : "edit";
    btnModeEdit.classList.toggle("active", editorMode === "edit");
    btnModePreview.classList.toggle("active", editorMode === "preview");
    bodyTextarea.hidden = editorMode !== "edit";
    bodyPreviewEl.hidden = editorMode !== "preview";
    if (editorMode === "preview") {
      renderPreviewContent();
    }
  }

  /** Give a select these choices, unless it has them: one that is open must not change under the operator's hand. */
  function fillSelect(select, choices, value) {
    const now = JSON.stringify(choices);
    if (select.dataset.choices !== now) {
      select.dataset.choices = now;
      select.textContent = "";
      for (const [v, label] of choices) addSelectOpt(select, v, label);
    }
    select.value = value;
  }

  function populateEditorStatusSelect(item, doneIsFixed) {
    const status = item.status || "backlog";
    // Whether it is done is said where it comes from. Here such a task stays done or open, or is hidden.
    const choices = Object.entries(STATUS_LABELS).filter(([k]) => !doneIsFixed || k === "archived" || (k === "done") === (status === "done"));
    fillSelect(editorStatusSelect, choices.map(([k, label]) => [k, item.outside && k === "archived" ? "Hidden" : label]), status);
  }

  function populateEditorFolderSelect(item) {
    const curKey = item.folder_key || normalizeFolderKey(item.folder || "");
    const outside = item.outside;
    const choices = [["", !outside ? "General (Unassigned)" : outside.main ? "To sort" : outside.place]];

    const seen = new Set([""]);
    let matchedValue = "";
    for (const f of getSavedFolders()) {
      const p = String(f?.path || "").trim();
      const k = normalizeFolderKey(p);
      if (!k || seen.has(k)) continue;
      seen.add(k);
      if (k === curKey) matchedValue = p;
      choices.push([p, folderName(p)]);
    }

    if (curKey && !seen.has(curKey) && item.folder) {
      matchedValue = item.folder;
      choices.push([item.folder, `${folderName(item.folder)} (unpinned)`]);
    }

    if (outside) {
      const { kind, name } = outside.section;
      const others = new Map((store.taskSource?.elsewhere || []).map((other) => [other.toLowerCase(), other]));
      if (kind === "elsewhere") others.set(name.toLowerCase(), name);
      for (const other of others.values()) choices.push([ELSEWHERE + other, `${other} (not on this computer)`]);
      if (kind === "elsewhere") matchedValue = ELSEWHERE + name;
    }

    choices.push(["__browse__", "Browse / Link folder…"]);
    fillSelect(editorFolderSelect, choices, matchedValue);
  }

  function renderParentStrip(item) {
    parentStripEl.textContent = "";
    if (!item.parent_id) {
      parentStripEl.hidden = true;
      return;
    }
    parentStripEl.hidden = false;
    const parentObj = findItemById(item.parent_id);
    const parentTitle = parentObj?.title || item.parent_title || item.parent_id;

    const lbl = document.createElement("span");
    lbl.className = "backlog-parent-label";
    lbl.textContent = "Extracted from:";

    const chip = document.createElement("button");
    chip.type = "button";
    chip.className = "backlog-parent-chip";
    chip.dataset.parentId = item.parent_id;
    chip.textContent = parentTitle;
    chip.title = `Jump to "${parentTitle}"`;
    chip.addEventListener("click", () => {
      selectItem(item.parent_id);
    });

    parentStripEl.appendChild(lbl);
    parentStripEl.appendChild(chip);
  }

  function renderChildrenPanel(item) {
    childrenPanelEl.textContent = "";
    const children = (store.backlogItems || [])
      .filter((it) => it && it.parent_id === item.id)
      .sort(compareBacklogItems);

    if (children.length === 0) {
      childrenPanelEl.hidden = true;
      return;
    }
    childrenPanelEl.hidden = false;

    const counted = children.filter((c) => c.status !== "archived"); // as the service does it
    const doneCount = counted.filter((c) => c.status === "done").length;
    const pct = counted.length > 0 ? Math.round((doneCount / counted.length) * 100) : 0;

    const head = document.createElement("div");
    head.className = "backlog-context-head";
    const hTitle = document.createElement("span");
    hTitle.className = "backlog-context-title";
    hTitle.textContent = "Extracted Tasks";
    const prog = document.createElement("span");
    prog.className = "backlog-children-progress";
    prog.textContent = `${doneCount}/${counted.length} done`;
    head.appendChild(hTitle);
    head.appendChild(prog);

    const barTrack = document.createElement("div");
    barTrack.className = "backlog-progress-track";
    const barFill = document.createElement("div");
    barFill.className = "backlog-progress-fill";
    barFill.style.width = `${pct}%`;
    barTrack.appendChild(barFill);

    const list = document.createElement("div");
    list.className = "backlog-children-list";

    for (const child of children) {
      const row = document.createElement("div");
      row.className = "backlog-child-row";
      row.dataset.childId = child.id;
      if (child.status === "done") row.classList.add("is-done");

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "backlog-check";
      cb.checked = child.status === "done";
      cb.setAttribute("aria-label", `Mark "${child.title}" done`);
      cb.addEventListener("change", () => {
        patchItemImmediate(child.id, { status: cb.checked ? "done" : "backlog" });
      });

      const titleBtn = document.createElement("button");
      titleBtn.type = "button";
      titleBtn.className = "backlog-child-title";
      titleBtn.textContent = child.title;
      titleBtn.addEventListener("click", () => {
        selectItem(child.id);
      });

      const statusChip = document.createElement("span");
      statusChip.className = `backlog-status-chip is-${child.status}`;
      statusChip.textContent = STATUS_LABELS[child.status] || child.status;

      const runBtn = document.createElement("button");
      runBtn.type = "button";
      runBtn.className = "btn btn-ghost backlog-mini-btn";
      runBtn.textContent = "▶ Run…";
      runBtn.addEventListener("click", () => {
        handleRunItem(child);
      });

      row.appendChild(cb);
      row.appendChild(titleBtn);
      row.appendChild(statusChip);
      row.appendChild(runBtn);
      list.appendChild(row);
    }

    childrenPanelEl.appendChild(head);
    childrenPanelEl.appendChild(barTrack);
    childrenPanelEl.appendChild(list);
  }

  function renderSessionsPanel(item) {
    sessionsPanelEl.textContent = "";
    const sessions = Array.isArray(item.sessions) ? item.sessions.map(enrichSessionEntry) : [];
    if (sessions.length === 0) {
      sessionsPanelEl.hidden = true;
      return;
    }
    sessionsPanelEl.hidden = false;

    const head = document.createElement("div");
    head.className = "backlog-context-head";
    const hTitle = document.createElement("span");
    hTitle.className = "backlog-context-title";
    hTitle.textContent = "Linked Sessions";
    const count = document.createElement("span");
    count.className = "backlog-children-progress";
    count.textContent = String(sessions.length);
    head.appendChild(hTitle);
    head.appendChild(count);

    const chipsWrap = document.createElement("div");
    chipsWrap.className = "backlog-session-chips";

    for (const s of sessions) {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "backlog-session-chip";
      chip.dataset.sessionId = s.session_id;
      chip.dataset.state = s.exists ? s.state || "stopped" : "deleted";

      const dot = document.createElement("span");
      dot.className = "backlog-session-dot";
      dot.setAttribute("aria-hidden", "true");

      const parts = [];
      if (s.role && s.role !== "work") {
        parts.push(SESSION_ROLE_LABELS[s.role] || s.role);
      }
      if (s.exists) {
        if (s.harness) parts.push(s.harness);
        if (s.model) parts.push(formatModelLabel(s.harness, s.model));
        if (s.title) parts.push(s.title);
      } else {
        parts.push("Deleted session");
      }

      const txt = document.createElement("span");
      txt.className = "backlog-session-chip-text";
      txt.textContent = parts.join(" · ");

      const st = document.createElement("span");
      st.className = "backlog-session-chip-state";
      st.textContent = s.exists
        ? s.state === "idle" && s.unseen_done
          ? "Done · New"
          : SESSION_STATE_LABELS[s.state] || s.state || "Stopped"
        : "Removed";

      chip.appendChild(dot);
      chip.appendChild(txt);
      chip.appendChild(st);

      if (s.exists) {
        chip.title = `Open session "${s.title || s.session_id}" in workspace`;
        chip.addEventListener("click", () => {
          handleOpenLinkedSession(s.session_id);
        });
      } else {
        chip.disabled = true;
        chip.title = "This linked session was deleted";
      }
      chipsWrap.appendChild(chip);
    }

    sessionsPanelEl.appendChild(head);
    sessionsPanelEl.appendChild(chipsWrap);
  }

  function syncEditorFromItem(item, { force = false } = {}) {
    if (!item) {
      emptyStateEl.hidden = false;
      editorShellEl.hidden = true;
      closeExtractPanel();
      return;
    }

    emptyStateEl.hidden = true;
    editorShellEl.hidden = false;

    const titleFocused = document.activeElement === titleInput;
    const bodyFocused = document.activeElement === bodyTextarea;
    const typed = unsaved.get(item.id) || {};
    const title = typed.title ?? (item.title || "");
    const body = typed.body ?? (item.body || "");

    if (force || (!titleFocused && !("title" in typed))) {
      if (titleInput.value !== title) titleInput.value = title;
    }
    if (force || (!bodyFocused && !("body" in typed))) {
      if (bodyTextarea.value !== body) bodyTextarea.value = body;
    }

    typeButtons.forEach((b) => b.classList.toggle("active", b.dataset.kind === item.kind));
    const fixed = new Set(item.outside?.fixed || []);
    populateEditorStatusSelect(item, fixed.has("done"));
    populateEditorFolderSelect(item);
    editorPrioritySelect.value = item.priority || "";
    typeSeg.hidden = Boolean(item.outside);
    titleInput.readOnly = fixed.has("title");
    titleInput.title = fixed.has("title") ? item.title : ""; // a long one is cut off
    bodyTextarea.readOnly = fixed.has("body");
    editorPrioritySelect.disabled = fixed.has("priority");
    saveStatusEl.hidden = fixed.has("title") && fixed.has("body");
    modeSeg.hidden = fixed.has("body"); // nothing to edit, so it is shown as it is meant to look
    if (fixed.has("body") && editorMode !== "preview") setEditorMode("preview");
    btnRunItem.hidden = item.outside?.section.kind === "elsewhere";
    fillStrip(outsideStrip, item);

    const isTask = item.kind === "task";
    const isDump = item.kind === "brain_dump";
    btnConvertTask.hidden = isTask;
    btnExtract.hidden = isTask;
    btnPromptify.hidden = !isDump;
    if (isTask && extractOpen) {
      closeExtractPanel();
    }

    syncDefaultsBar(item);
    syncDeleteButton();
    renderParentStrip(item);
    renderChildrenPanel(item);
    renderSessionsPanel(item);
    if (editorMode === "preview") {
      renderPreviewContent();
    }
  }

  function openInEditor(itemId) {
    activeItemId = itemId;
    setSaveStatus(failed.has(itemId) ? "error" : unsaved.has(itemId) ? "saving" : "saved");
    setEditorMode("edit");
  }

  function selectItem(itemId, { focusTitle = false, focusBody = false } = {}) {
    const nextId = itemId ? String(itemId) : null;
    const switched = activeItemId !== nextId;
    if (switched) {
      if (activeItemId) {
        flushPendingSave();
        resetDeleteArm();
        closeExtractPanel();
      }
      openInEditor(nextId);
    }

    selectBacklogItem(nextId);

    const item = findItemById(nextId);
    syncEditorFromItem(item, { force: switched });

    lastListRenderSig = "";
    renderList();

    if (item && focusTitle) {
      titleInput.focus();
      titleInput.select();
    } else if (item && focusBody) {
      bodyTextarea.focus();
    }
  }

  // -------------------------------------------------------------------------
  // Left-column Project Sections & Item Rows
  // -------------------------------------------------------------------------

  function openItemRowMenu(anchorBtn, drawn) {
    closeRowMenu();
    const item = findItemById(drawn.id) || drawn; // its row may be older than its text
    const pop = document.createElement("div");
    pop.className = "row-menu-pop backlog-row-menu";

    const addAction = (label, fn, { danger = false } = {}) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = danger ? "row-menu-item danger" : "row-menu-item";
      btn.textContent = label;
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        closeRowMenu();
        fn();
      });
      pop.appendChild(btn);
    };

    const outside = item.outside;
    if (outside?.section.kind !== "elsewhere") addAction("▶ Run in session…", () => handleRunItem(item));
    if (outside) addAction(`Open in ${outside.label}`, () => openThere(outside));
    if (item.kind === "brain_dump") {
      addAction("✨ Send to Promptify…", () => handlePromptifyItem(item));
    }
    if (item.kind !== "task") {
      addAction("Convert to Task", () =>
        patchItemImmediate(item.id, { kind: "task" }, "Converted to Task")
      );
    }
    if (outside?.fixed.includes("done")) {
      // said where it comes from
    } else if (item.status === "done") {
      addAction("Reopen", () => patchItemImmediate(item.id, { status: "backlog" }));
    } else {
      addAction("Mark Done", () => patchItemImmediate(item.id, { status: "done" }));
    }
    if (outside) {
      if (!outside.gone) addAction(item.status === "archived" ? "Show again" : "Hide in Bridge", () => hideOrShow(item));
    } else if (item.status === "archived") {
      addAction("Unarchive", () => patchItemImmediate(item.id, { status: "backlog" }));
    } else {
      addAction("Archive", () => patchItemImmediate(item.id, { status: "archived" }));
    }
    addAction("Copy .md", () => handleCopyItemMd(item));
    addAction("Export .md", () => handleExportItemMd(item));
    addAction("Open snapshot", () => handleOpenItemSnapshot(item));
    if (!outside) {
      const ask = () => !worthAsking(item) || window.confirm(`Delete "${item.title}" from the Backlog?\n\nThere is no way to get it back.`);
      addAction("Delete", () => ask() && deleteItemWithConfirm(item, { asked: true }), { danger: true });
    }

    const rect = anchorBtn.getBoundingClientRect();
    pop.style.left = `${Math.max(8, Math.min((window.innerWidth || 1200) - 180, rect.right - 160))}px`;
    pop.style.top = `${Math.min((window.innerHeight || 800) - 240, rect.bottom + 4)}px`;
    document.body.appendChild(pop);
    activeRowMenu = pop;
  }

  function clearAllDropIndicators() {
    listScrollEl
      .querySelectorAll(".drop-before, .drop-after")
      .forEach((el) => el.classList.remove("drop-before", "drop-after"));
    listScrollEl
      .querySelectorAll(".backlog-project-section.is-drop-target")
      .forEach((el) => el.classList.remove("is-drop-target"));
  }

  function reorderItem(payload, toastMsg = "") {
    return changeItem("backlog_reorder", payload, toastMsg, "Could not reorder backlog item");
  }

  /** Put an item into a section, there beside another one if `beside` names it (`before_id` or `after_id`). */
  async function dropItem(draggedId, section, beside = {}) {
    const dragged = findItemById(draggedId);
    const moves = !dragged || sectionKey(dragged) !== section.key;
    const moved = (to) => `Moved ${dragged ? `"${dragged.title}"` : "item"} to ${to}`;
    const toastMsg = moves ? moved(section.label) : "";
    const placed = Object.keys(beside).length > 0;
    if (section.kind) {
      const name = section.kind === "elsewhere" ? section.name : "";
      if (moves && !(await sortItem(draggedId, name, (item) => moved(standsIn(item))))) return; // a sub-project takes its tasks back
      if (placed || !moves) await reorderItem({ item_id: draggedId, ...beside });
      return;
    }
    const folder = section.isGeneral ? null : section.folder;
    await reorderItem({ item_id: draggedId, ...beside, ...(moves || !placed ? { folder } : {}) }, toastMsg);
  }

  // ---- a section is dragged by its head (ON-048) ----

  function beginSectionDrag(e, section, secEl) {
    e.dataTransfer?.setData(SECTION_MIME, section.key);
    if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
    draggedSection = { key: section.key, x: e.clientX, y: e.clientY };
    dragBegan = Date.now();
    secEl.classList.add("is-dragging");
    // Meanwhile only the heads show, so that all of them are in reach. Not at once: a drag ends when the page changes while it begins.
    setTimeout(() => {
      if (draggedSection) listScrollEl.classList.add("is-arranging");
    }, 0);
  }

  function endSectionDrag() {
    draggedSection = null;
    listScrollEl.classList.remove("is-arranging");
    listScrollEl.querySelectorAll(".backlog-project-section.is-dragging").forEach((el) => el.classList.remove("is-dragging"));
    clearAllDropIndicators();
  }

  /** Whether the section that is dragged would go "before" or "after" this one if it were let go here, "" for neither. */
  function whereItGoes(e, section, secEl) {
    const { key, x, y } = draggedSection;
    if (section.key === key || (Math.abs(e.clientX - x) < SLIP_PX && Math.abs(e.clientY - y) < SLIP_PX)) return "";
    const rect = secEl.getBoundingClientRect();
    return e.clientY >= rect.top + rect.height / 2 ? "after" : "before";
  }

  async function putSection(dragged, target, where) {
    const before = getOwnOrder();
    // Out of all items, not only those that the filter lets through: the others have their places too.
    const keys = groupItemsByProject(store.backlogItems, getSavedFolders(), store.taskSource).map((section) => section.key);
    const order = movedSection(keys, before, dragged, target, where === "after");
    setSettings({ ...store.settings, backlog_order: order });
    renderList();
    try {
      await actions.saveSettings({ backlog_order: order });
    } catch (err) {
      setSettings({ ...store.settings, backlog_order: before });
      renderList();
      showToast(err?.message || "Could not keep this order", "error");
    }
  }

  /** Drag and drop of a row: another place in the list, another project, and a folder in the sidebar. */
  function makeDraggable(row, item, section) {
    row.draggable = true;
    row.addEventListener("dragstart", (e) => {
      if (e.dataTransfer) {
        try {
          e.dataTransfer.setData(BACKLOG_ITEM_MIME, item.id);
          e.dataTransfer.setData("text/plain", item.title || item.id);
          e.dataTransfer.effectAllowed = "copyMove";
        } catch (_) {}
      }
      setDraggingBacklogItem(item.id);
      dragBegan = Date.now();
      row.classList.add("is-dragging");
    });
    row.addEventListener("dragend", () => {
      setDraggingBacklogItem(null);
      row.classList.remove("is-dragging");
      clearAllDropIndicators();
      renderList();
    });

    whileOver(row, (e) => {
      if (!isBacklogItemDrag(e.dataTransfer)) return;
      if (store.draggingBacklogItemId && store.draggingBacklogItemId === item.id) return;
      const draggedItem = findItemById(store.draggingBacklogItemId);
      if (!takesDrop(section, draggedItem)) return;
      e.preventDefault();
      e.stopPropagation();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
      const rect = row.getBoundingClientRect();
      const after =
        typeof e.clientY === "number" && rect && rect.height > 0
          ? e.clientY >= rect.top + rect.height / 2
          : false;
      clearAllDropIndicators();
      row.classList.toggle("drop-before", !after);
      row.classList.toggle("drop-after", after);
      const secEl = row.closest(".backlog-project-section");
      if (secEl && draggedItem && sectionKey(draggedItem) !== section.key) {
        secEl.classList.add("is-drop-target");
      }
    });

    row.addEventListener("dragleave", (e) => {
      if (!row.contains(e.relatedTarget)) {
        row.classList.remove("drop-before", "drop-after");
      }
    });

    row.addEventListener("drop", (e) => {
      if (!isBacklogItemDrag(e.dataTransfer)) return;
      e.preventDefault();
      e.stopPropagation();
      const rect = row.getBoundingClientRect();
      const after = row.classList.contains("drop-after")
        ? true
        : row.classList.contains("drop-before")
        ? false
        : typeof e.clientY === "number" && rect && rect.height > 0
        ? e.clientY >= rect.top + rect.height / 2
        : false;
      const draggedId =
        e.dataTransfer?.getData(BACKLOG_ITEM_MIME) || store.draggingBacklogItemId || "";
      setDraggingBacklogItem(null);
      clearAllDropIndicators();
      if (!draggedId || draggedId === item.id) return;
      dropItem(draggedId, section, after ? { after_id: item.id } : { before_id: item.id });
    });
  }

  /** `section`: the section of a folder that the row stands in, null in the order of the last triage. That order is the
   * triage's, so there no row can be dragged. */
  function buildItemRow(item, section, offers) {
    const row = document.createElement("div");
    row.className = "backlog-item-row";
    row.dataset.itemId = item.id;
    row.dataset.kind = item.kind;
    row.dataset.status = item.status;
    if (item.id === store.selectedBacklogId) row.classList.add("is-selected");
    if (item.status === "done") row.classList.add("is-done");
    if (item.status === "archived") row.classList.add("is-archived");
    if (section) makeDraggable(row, item, section);

    row.addEventListener("click", () => {
      selectItem(item.id);
    });

    const mainLine = document.createElement("div");
    mainLine.className = "backlog-item-main";

    if (section) {
      const grip = document.createElement("span");
      grip.className = "backlog-drag-grip";
      grip.textContent = "⋮⋮";
      grip.title = "Drag to reorder or drop onto a sidebar folder to run";
      grip.setAttribute("aria-hidden", "true");
      mainLine.appendChild(grip);
    }

    if (item.kind === "task") {
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "backlog-check";
      cb.checked = item.status === "done";
      cb.setAttribute("aria-label", `Complete "${item.title}"`);
      if (item.outside?.fixed.includes("done")) {
        cb.disabled = true;
        cb.title = `Finish it in ${item.outside.label}, or have a chat do it`;
      }
      cb.addEventListener("click", (e) => e.stopPropagation());
      cb.addEventListener("change", (e) => {
        e.stopPropagation();
        patchItemImmediate(item.id, { status: cb.checked ? "done" : "backlog" });
      });
      mainLine.appendChild(cb);
    }

    if (item.outside) {
      mainLine.appendChild(numberButton(item.outside)); // it is always a task
    } else {
      const kindPill = document.createElement("span");
      kindPill.className = `backlog-kind-pill is-${item.kind}`;
      kindPill.textContent = KIND_SHORT_LABELS[item.kind] || item.kind;
      mainLine.appendChild(kindPill);
    }

    const titleSpan = document.createElement("span");
    titleSpan.className = "backlog-item-title";
    titleSpan.textContent = item.title || "(untitled)";
    if (item.outside) titleSpan.title = item.title;
    mainLine.appendChild(titleSpan);

    // Hover actions
    const actionsWrap = document.createElement("div");
    actionsWrap.className = "backlog-row-actions";

    const runBtn = document.createElement("button");
    runBtn.type = "button";
    runBtn.className = "backlog-row-action-btn";
    runBtn.dataset.action = "row-run";
    runBtn.textContent = "▶";
    runBtn.title = "Run in session…";
    runBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      handleRunItem(item);
    });
    if (item.outside?.section.kind !== "elsewhere") actionsWrap.appendChild(runBtn);

    if (item.kind === "brain_dump") {
      const pBtn = document.createElement("button");
      pBtn.type = "button";
      pBtn.className = "backlog-row-action-btn";
      pBtn.dataset.action = "row-promptify";
      pBtn.textContent = "✨";
      pBtn.title = "Send to Promptify…";
      pBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        handlePromptifyItem(item);
      });
      actionsWrap.appendChild(pBtn);
    }

    const menuBtn = document.createElement("button");
    menuBtn.type = "button";
    menuBtn.className = "row-menu-btn backlog-row-menu-btn";
    menuBtn.textContent = "⋮";
    menuBtn.title = "Item actions";
    menuBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      openItemRowMenu(menuBtn, item);
    });
    actionsWrap.appendChild(menuBtn);

    mainLine.appendChild(actionsWrap);
    row.appendChild(mainLine);
    if (!section) {
      const said = putDown(item);
      const line = document.createElement("div");
      line.className = "backlog-item-put";
      const folder = document.createElement("span");
      folder.className = "backlog-item-put-folder";
      folder.textContent = said.folder;
      const words = document.createElement("span");
      words.textContent = said.words;
      line.append(folder, words);
      row.appendChild(line);
    }
    if (item.outside) row.appendChild(secondLine(item));

    // Secondary metadata badges (status, priority, child task progress, live session)
    const metaBadges = item.outside ? chipsOf(item.outside) : [];
    if (!section && putDown(item).changed) {
      const changed = document.createElement("span");
      changed.className = "backlog-stage-chip";
      changed.textContent = "changed";
      changed.title = "Its title or text is another one since the triage has looked at it";
      metaBadges.push(changed);
    }
    if (item.status && item.status !== "backlog") {
      const st = document.createElement("span");
      st.className = `backlog-status-chip is-${item.status}`;
      st.textContent = STATUS_LABELS[item.status] || item.status;
      metaBadges.push(st);
    }
    if (item.priority) {
      const pr = document.createElement("span");
      pr.className = `backlog-priority-chip is-${item.priority}`;
      pr.textContent = PRIORITY_LABELS[item.priority] || item.priority;
      metaBadges.push(pr);
    }
    if (item.children_count > 0) {
      const ch = document.createElement("span");
      ch.className = "backlog-child-count-chip";
      ch.textContent = `${item.children_done_count}/${item.children_count} tasks`;
      metaBadges.push(ch);
    }

    const liveSess = primarySessionBadge(item);
    if (liveSess) {
      const sc = document.createElement("button");
      sc.type = "button";
      sc.className = "backlog-row-session-chip";
      sc.dataset.state = liveSess.state || "stopped";
      sc.title = `Open linked session: ${liveSess.title || liveSess.session_id}`;
      const dot = document.createElement("span");
      dot.className = "backlog-session-dot";
      const lbl = document.createElement("span");
      lbl.textContent =
        liveSess.state === "idle" && liveSess.unseen_done
          ? "Done · New"
          : SESSION_STATE_LABELS[liveSess.state] || liveSess.state;
      sc.appendChild(dot);
      sc.appendChild(lbl);
      sc.addEventListener("click", (e) => {
        e.stopPropagation();
        handleOpenLinkedSession(liveSess.session_id);
      });
      metaBadges.push(sc);
    }

    const offered = offerButton(offers.get(item.id), actions);
    if (offered) metaBadges.unshift(offered);

    if (metaBadges.length > 0) {
      const metaLine = document.createElement("div");
      metaLine.className = "backlog-item-meta";
      for (const b of metaBadges) metaLine.appendChild(b);
      row.appendChild(metaLine);
    }

    return row;
  }

  /** A list of the last triage. */
  function buildTriageSection(list, offers) {
    const secEl = document.createElement("section");
    secEl.className = "backlog-project-section backlog-triage-section";
    secEl.dataset.list = list.key;
    const head = document.createElement("div");
    head.className = "backlog-triage-head";
    const name = document.createElement("h2");
    name.textContent = list.label;
    const count = document.createElement("span");
    count.className = "backlog-project-count";
    count.textContent = String(list.items.length);
    head.append(name, count);
    const itemsWrap = document.createElement("div");
    itemsWrap.className = "backlog-project-items";
    for (const item of list.items) itemsWrap.appendChild(buildItemRow(item, null, offers));
    if (list.items.length === 0) {
      const none = document.createElement("div");
      none.className = "backlog-section-empty";
      none.textContent = "None. The triage has been through all open tasks.";
      itemsWrap.appendChild(none);
    }
    secEl.append(head, itemsWrap);
    return secEl;
  }

  function buildProjectSection(section, offers) {
    const token = collapseToken(section.key);
    const isCollapsed = collapsedSections.has(token);

    const secEl = document.createElement("section");
    secEl.className = "backlog-project-section";
    secEl.dataset.folderKey = section.key;
    if (section.isGeneral) secEl.classList.add("is-general");
    if (section.kind) secEl.dataset.kind = section.kind;
    if (isCollapsed) secEl.classList.add("is-collapsed");

    whileOver(secEl, (e) => {
      if (draggedSection) {
        const where = whereItGoes(e, section, secEl);
        clearAllDropIndicators();
        if (!where) return;
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
        secEl.classList.add(`drop-${where}`);
        return;
      }
      if (!isBacklogItemDrag(e.dataTransfer)) return;
      if (!takesDrop(section, findItemById(store.draggingBacklogItemId))) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
      clearAllDropIndicators();
      secEl.classList.add("is-drop-target");
    });

    secEl.addEventListener("dragleave", (e) => {
      if (!secEl.contains(e.relatedTarget)) {
        secEl.classList.remove("is-drop-target");
        if (draggedSection) secEl.classList.remove("drop-before", "drop-after");
      }
    });

    secEl.addEventListener("drop", (e) => {
      if (draggedSection) {
        const { key } = draggedSection;
        const where = whereItGoes(e, section, secEl);
        endSectionDrag();
        if (!where) return;
        e.preventDefault();
        putSection(key, section.key, where);
        return;
      }
      if (!isBacklogItemDrag(e.dataTransfer)) return;
      e.preventDefault();
      const draggedId =
        e.dataTransfer?.getData(BACKLOG_ITEM_MIME) || store.draggingBacklogItemId || "";
      setDraggingBacklogItem(null);
      clearAllDropIndicators();
      if (!draggedId) return;

      const draggedItem = findItemById(draggedId);
      if (draggedItem && sectionKey(draggedItem) === section.key) {
        // Dropping onto own section moves item to end unless already last/only item
        if (section.items.length <= 1 || section.items[section.items.length - 1]?.id === draggedId) {
          return;
        }
      } else if (collapsedSections.has(token)) {
        collapsedSections.delete(token);
        saveCollapsedSections(collapsedSections);
      }
      dropItem(draggedId, section);
    });

    const head = document.createElement("div");
    head.className = "backlog-project-header";
    head.draggable = true;
    head.addEventListener("dragstart", (e) => beginSectionDrag(e, section, secEl));
    head.addEventListener("dragend", () => {
      endSectionDrag();
      renderList();
    });

    const grip = document.createElement("span");
    grip.className = "backlog-drag-grip";
    grip.textContent = "⋮⋮";
    grip.title = "Drag to put the sections in your own order";
    grip.setAttribute("aria-hidden", "true");

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "backlog-project-toggle";
    toggleBtn.title = SECTION_HINTS[section.kind] || section.folder || "Items not linked to a project folder";

    const chev = document.createElement("span");
    chev.className = "backlog-project-chev";
    chev.textContent = isCollapsed ? "▸" : "▾";

    const nameSpan = document.createElement("span");
    nameSpan.className = "backlog-project-name";
    nameSpan.textContent = section.label;

    const countSpan = document.createElement("span");
    countSpan.className = "backlog-project-count";
    countSpan.textContent = String(section.items.length);

    toggleBtn.appendChild(chev);
    toggleBtn.appendChild(nameSpan);
    toggleBtn.appendChild(countSpan);
    toggleBtn.addEventListener("click", () => {
      if (collapsedSections.has(token)) collapsedSections.delete(token);
      else collapsedSections.add(token);
      saveCollapsedSections(collapsedSections);
      lastListRenderSig = "";
      renderList();
    });

    const headActions = document.createElement("div");
    headActions.className = "backlog-project-actions";

    if (!section.isPinned && !section.isGeneral && section.folder) {
      const pinBtn = document.createElement("button");
      pinBtn.type = "button";
      pinBtn.className = "btn-pin-folder";
      pinBtn.textContent = "Pin";
      pinBtn.title = `Pin ${section.folder} to sidebar & Backlog`;
      pinBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        pinFolder(section.folder);
      });
      headActions.appendChild(pinBtn);
    }

    if (section.items.length > 0 && !section.kind) {
      const expBtn = document.createElement("button");
      expBtn.type = "button";
      expBtn.className = "backlog-project-icon-btn";
      expBtn.textContent = ".md";
      expBtn.title = `Export ${section.label} backlog as Markdown`;
      expBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        handleExportProjectMd(section);
      });
      headActions.appendChild(expBtn);
    }

    head.appendChild(grip);
    head.appendChild(toggleBtn);
    head.appendChild(headActions);
    secEl.appendChild(head);

    const bodyEl = document.createElement("div");
    bodyEl.className = "backlog-project-body";
    bodyEl.hidden = isCollapsed;

    // Inline quick-add bar
    const draft = quickAddDrafts.get(section.key) || { kind: "task", text: "" };
    const quickAdd = document.createElement("div");
    quickAdd.className = "backlog-quick-add";

    const qaKind = document.createElement("select");
    qaKind.className = "backlog-quick-add-kind";
    qaKind.setAttribute("aria-label", `New item type for ${section.label}`);
    addSelectOpt(qaKind, "task", "Task", draft.kind === "task");
    addSelectOpt(qaKind, "brain_dump", "Dump", draft.kind === "brain_dump");
    addSelectOpt(qaKind, "note", "Note", draft.kind === "note");
    qaKind.value = draft.kind;
    qaKind.addEventListener("change", () => {
      quickAddDrafts.set(section.key, { kind: qaKind.value, text: qaInput.value });
    });

    const qaInput = document.createElement("input");
    qaInput.type = "text";
    qaInput.className = "backlog-quick-add-input";
    qaInput.placeholder = section.isGeneral
      ? "+ Add unassigned item…"
      : `+ Add to ${section.label}…`;
    qaInput.value = draft.text;
    qaInput.setAttribute("aria-label", `Quick add to ${section.label}`);
    qaInput.addEventListener("input", () => {
      quickAddDrafts.set(section.key, { kind: qaKind.value, text: qaInput.value });
    });

    const submitQuickAdd = async () => {
      const title = qaInput.value.trim();
      if (!title) {
        qaInput.focus();
        return;
      }
      const chosenKind = qaKind.value || "task";
      quickAddDrafts.set(section.key, { kind: chosenKind, text: "" });
      qaInput.value = "";
      const made = await createItem({
        title,
        kind: chosenKind,
        folder: section.isGeneral ? null : section.folder,
        focusBody: chosenKind !== "task",
      });
      if (!made) {
        const since = quickAddDrafts.get(section.key).text; // typed meanwhile, or another one that was refused
        quickAddDrafts.set(section.key, { kind: chosenKind, text: since ? `${since}; ${title}` : title });
        lastListRenderSig = "";
        renderList();
      }
    };

    qaInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submitQuickAdd();
      }
    });

    const qaBtn = document.createElement("button");
    qaBtn.type = "button";
    qaBtn.className = "backlog-quick-add-btn";
    qaBtn.textContent = "+";
    qaBtn.title = `Add to ${section.label}`;
    qaBtn.addEventListener("click", submitQuickAdd);

    quickAdd.appendChild(qaKind);
    quickAdd.appendChild(qaInput);
    quickAdd.appendChild(qaBtn);
    if (!section.kind) bodyEl.appendChild(quickAdd); // what is made here belongs to Bridge

    const itemsWrap = document.createElement("div");
    itemsWrap.className = "backlog-project-items";
    if (section.items.length === 0) {
      const emptyHint = document.createElement("div");
      emptyHint.className = "backlog-section-empty";
      emptyHint.textContent = filters.query
        ? "No matching items."
        : section.kind
        ? "Nothing to sort."
        : "No items here yet — type above and press Enter.";
      itemsWrap.appendChild(emptyHint);
    } else {
      for (const item of section.items) {
        itemsWrap.appendChild(buildItemRow(item, section, offers));
      }
    }
    bodyEl.appendChild(itemsWrap);
    secEl.appendChild(bodyEl);
    return secEl;
  }

  function computeListSignature(filteredItems, savedFolders) {
    const sfSig = savedFolders.map((f) => `${f.path}`).join("|");
    const colSig = Array.from(collapsedSections).sort().join(",");
    const linked = new Set(filteredItems.flatMap((it) => (it.sessions || []).map((s) => s.session_id)));
    const sessSig = Array.from(store.sessions.values())
      .filter((s) => linked.has(s.session_id))
      .map((s) => `${s.session_id}:${s.state}:${s.unseen_done ? 1 : 0}`)
      .join(",");
    const itSig = filteredItems
      .map(
        (it) =>
          `${it.id}:${JSON.stringify(it.triage)}:${it.folder_key}:${it.kind}:${it.status}:${it.priority || ""}:${it.position}:${it.title}:${it.children_count}:${it.children_done_count}:${(it.sessions || []).map((s) => `${s.session_id}:${s.role}:${s.exists ? 1 : 0}`).join(",")}${it.outside ? JSON.stringify(it.outside) + firstLineOf(it) : ""}`
      )
      .join(";");
    return `${store.selectedBacklogId || ""}||${filters.query}||${filters.kind}||${filters.status}||${sfSig}||${colSig}||${sessSig}||${itSig}||${store.taskSource?.main || ""}||${getOwnOrder().join("|")}||${isInOrder()}||${openOffers(store.backlogOffers)}`;
  }

  function renderList() {
    // What comes in while a row is dragged would move the sections under the mouse. Not for ever: a drag can end unheard.
    if ((store.draggingBacklogItemId || draggedSection) && Date.now() - dragBegan < DRAG_PATIENCE_MS) return;
    // And while the button is down the click would be lost with the row it began on.
    if (pressedAt && Date.now() - pressedAt < DRAG_PATIENCE_MS) return;
    if (draggedSection) endSectionDrag();
    const savedFolders = getSavedFolders();
    syncViewSwitch();
    const ordered = isInOrder();
    const filtered = filterBacklogItems(store.backlogItems || [], ordered ? { query: filters.query } : filters);
    const sig = computeListSignature(filtered, savedFolders);
    if (sig === lastListRenderSig && listScrollEl.children.length > 0) {
      return;
    }
    lastListRenderSig = sig;

    const offers = offersAt(store.backlogOffers);
    const sections = ordered ? inOrder(filtered) : groupItemsByProject(filtered, savedFolders, store.taskSource, getOwnOrder());
    const line = document.activeElement;
    const typing = line?.classList.contains("backlog-quick-add-input") && listScrollEl.contains(line)
      ? { section: line.closest(".backlog-project-section").dataset.folderKey, from: line.selectionStart, to: line.selectionEnd }
      : null;
    listScrollEl.textContent = "";

    // When a search query is active, hide empty sections so hits stand out cleanly
    const activeSearch = Boolean(filters.query.trim());
    let renderedCount = 0;
    for (const sec of sections) {
      if (activeSearch && sec.items.length === 0) continue;
      listScrollEl.appendChild(ordered ? buildTriageSection(sec, offers) : buildProjectSection(sec, offers));
      renderedCount++;
    }
    if (typing) {
      const same = [...listScrollEl.children].find((el) => el.dataset.folderKey === typing.section)?.querySelector(".backlog-quick-add-input");
      same?.focus({ preventScroll: true });
      same?.setSelectionRange(typing.from, typing.to);
    }

    if (renderedCount === 0) {
      const empty = document.createElement("div");
      empty.className = "backlog-list-empty";
      empty.textContent = `No items match "${filters.query.trim()}".`;
      listScrollEl.appendChild(empty);
    }
  }

  // -------------------------------------------------------------------------
  // Event bindings
  // -------------------------------------------------------------------------

  btnNewTask.addEventListener("click", () => createBlankItem("task"));
  btnNewDump.addEventListener("click", () => createBlankItem("brain_dump"));
  btnNewNote.addEventListener("click", () => createBlankItem("note"));
  emptyBtnTask.addEventListener("click", () => createBlankItem("task"));
  emptyBtnDump.addEventListener("click", () => createBlankItem("brain_dump"));
  emptyBtnNote.addEventListener("click", () => createBlankItem("note"));

  btnLinkFolder.addEventListener("click", () => openLinkFolderFlow(null));
  btnLinkFolderCancel.addEventListener("click", closeLinkFolderBar);

  const commitLinkFolder = async () => {
    const val = linkFolderInput.value.trim();
    if (!val) {
      linkFolderInput.focus();
      return;
    }
    const targetItem = linkFolderTargetItemId;
    closeLinkFolderBar();
    await pinFolder(val);
    if (targetItem) {
      await patchItemImmediate(targetItem, { folder: val });
    }
  };
  btnLinkFolderOk.addEventListener("click", commitLinkFolder);
  linkFolderInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      commitLinkFolder();
    } else if (e.key === "Escape") {
      e.preventDefault();
      closeLinkFolderBar();
    }
  });

  btnBackPanes.addEventListener("click", () => {
    flushPendingSave();
    if (typeof actions?.showWorkspace === "function") {
      actions.showWorkspace();
    }
  });

  // Search
  searchInput.addEventListener("input", () => {
    filters.query = searchInput.value;
    searchClearBtn.hidden = !filters.query;
    lastListRenderSig = "";
    renderList();
  });
  searchClearBtn.addEventListener("click", () => {
    searchInput.value = "";
    filters.query = "";
    searchClearBtn.hidden = true;
    lastListRenderSig = "";
    renderList();
    searchInput.focus();
  });

  // Splitter drag / dblclick / keyboard
  splitterEl.addEventListener("mousedown", (e) => {
    e.preventDefault();
    splitterEl.classList.add("dragging");
    document.body.classList.add("sidebar-resizing");
    const splitRect = splitEl.getBoundingClientRect();

    const onMove = (ev) => {
      const raw = ev.clientX - splitRect.left;
      const maxAllowed = Math.min(
        BACKLOG_LIST_MAX_WIDTH,
        Math.max(BACKLOG_LIST_MIN_WIDTH, Math.floor((splitRect.width || 1000) * 0.6))
      );
      applySplitWidth(Math.max(BACKLOG_LIST_MIN_WIDTH, Math.min(maxAllowed, raw)));
    };
    const onUp = () => {
      splitterEl.classList.remove("dragging");
      document.body.classList.remove("sidebar-resizing");
      saveSplitWidth(splitWidth);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
      window.removeEventListener("blur", onUp);
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    window.addEventListener("blur", onUp);
  });

  splitterEl.addEventListener("dblclick", (e) => {
    e.preventDefault();
    applySplitWidth(BACKLOG_LIST_DEFAULT_WIDTH);
    saveSplitWidth(splitWidth);
  });

  splitterEl.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") {
      e.preventDefault();
      applySplitWidth(splitWidth - 16);
      saveSplitWidth(splitWidth);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      applySplitWidth(splitWidth + 16);
      saveSplitWidth(splitWidth);
    } else if (e.key === "Home") {
      e.preventDefault();
      applySplitWidth(BACKLOG_LIST_DEFAULT_WIDTH);
      saveSplitWidth(splitWidth);
    }
  });

  // Title & Body autosave
  titleInput.addEventListener("input", () => {
    queueAutosave("title", titleInput.value);
  });
  titleInput.addEventListener("blur", () => {
    const item = findItemById(activeItemId);
    if (item && !titleInput.value.trim()) {
      titleInput.value = item.title || "";
      const typed = { ...unsaved.get(item.id) };
      delete typed.title;
      unsaved.set(item.id, typed);
    }
    flushPendingSave();
  });
  titleInput.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      flushPendingSave();
      bodyTextarea.focus();
    } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      flushPendingSave();
    }
  });

  bodyTextarea.addEventListener("input", () => {
    queueAutosave("body", bodyTextarea.value);
  });
  bodyTextarea.addEventListener("blur", () => {
    flushPendingSave();
  });
  bodyTextarea.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      flushPendingSave();
      return;
    }
    if (e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      const start = Number(bodyTextarea.selectionStart) || 0;
      const end = Number(bodyTextarea.selectionEnd) || 0;
      const val = bodyTextarea.value || "";
      bodyTextarea.value = `${val.slice(0, start)}  ${val.slice(end)}`;
      bodyTextarea.selectionStart = start + 2;
      bodyTextarea.selectionEnd = start + 2;
      queueAutosave("body", bodyTextarea.value);
    }
  });

  // Meta select changes
  editorStatusSelect.addEventListener("change", () => {
    if (!activeItemId) return;
    patchItemImmediate(activeItemId, { status: editorStatusSelect.value });
  });

  editorFolderSelect.addEventListener("change", () => {
    if (!activeItemId) return;
    if (editorFolderSelect.value === "__browse__") {
      const cur = findItemById(activeItemId);
      if (cur) populateEditorFolderSelect(cur);
      openLinkFolderFlow(activeItemId);
      return;
    }
    const chosen = editorFolderSelect.value;
    if (findItemById(activeItemId)?.outside && (!chosen || chosen.startsWith(ELSEWHERE))) {
      sortItem(activeItemId, chosen.slice(ELSEWHERE.length));
      return;
    }
    patchItemImmediate(activeItemId, { folder: chosen || null });
  });

  editorPrioritySelect.addEventListener("change", () => {
    if (!activeItemId) return;
    patchItemImmediate(activeItemId, { priority: editorPrioritySelect.value || null });
  });

  // Toolbar actions
  btnRunItem.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item) handleRunItem(item);
  });

  btnConvertTask.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item) patchItemImmediate(item.id, { kind: "task" }, "Converted to Task");
  });

  btnExtract.addEventListener("click", () => {
    if (extractOpen) closeExtractPanel();
    else openExtractPanel();
  });

  btnPromptify.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item) handlePromptifyItem(item);
  });

  btnModeEdit.addEventListener("click", () => setEditorMode("edit"));
  btnModePreview.addEventListener("click", () => setEditorMode("preview"));

  btnCopyMd.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item) handleCopyItemMd(item);
  });

  btnExportMd.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item) handleExportItemMd(item);
  });

  btnOpenMd.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item) handleOpenItemSnapshot(item);
  });

  btnDeleteItem.addEventListener("click", () => {
    const item = findItemById(activeItemId);
    if (item?.outside) hideOrShow(item);
    else if (item) deleteItemWithConfirm(item);
  });

  // Extract panel controls
  btnExtractSingle.addEventListener("click", () => setExtractMode("single"));
  btnExtractBullets.addEventListener("click", () => setExtractMode("bullets"));
  extractSingleTitle.addEventListener("input", updateExtractPreview);
  extractBulletsTa.addEventListener("input", updateExtractPreview);
  btnExtractCancel.addEventListener("click", closeExtractPanel);
  btnExtractConfirm.addEventListener("click", submitExtract);

  // Sticky launch defaults controls
  defaultsToggleBtn.addEventListener("click", () => {
    defaultsOpen = !defaultsOpen;
    const item = findItemById(activeItemId);
    if (item) {
      syncDefaultsBar(item);
      const eff = item.default_harness || store.defaultHarness;
      if (defaultsOpen && eff) maybeProbeHarnessOptions(eff);
    }
  });

  for (const field of [defHarness, defModel, defEffort, defMode, defBlueprint]) {
    field.sel.addEventListener("change", () => {
      if (!activeItemId) return;
      const key = field.sel.dataset.defaultField;
      const val = field.sel.value || null;
      if (key === "default_harness" && val) {
        maybeProbeHarnessOptions(val);
      }
      patchItemImmediate(activeItemId, { [key]: val });
    });
  }

  btnClearDefaults.addEventListener("click", () => {
    if (!activeItemId) return;
    patchItemImmediate(
      activeItemId,
      {
        default_harness: null,
        default_model: null,
        default_effort: null,
        default_mode: null,
        default_blueprint_id: null,
      },
      "Cleared launch defaults"
    );
  });

  // Global dismiss & unload flush
  document.addEventListener("click", (e) => {
    if (
      activeRowMenu &&
      !activeRowMenu.contains(e.target) &&
      !e.target.closest(".backlog-row-menu-btn")
    ) {
      closeRowMenu();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (activeRowMenu) {
        closeRowMenu();
      } else if (!linkFolderBar.hidden) {
        closeLinkFolderBar();
      } else if (extractOpen) {
        closeExtractPanel();
      }
    }
  });

  window.addEventListener("beforeunload", saveAll);

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("dragend", clearAllDropIndicators);
  }

  // -------------------------------------------------------------------------
  // Render lifecycle
  // -------------------------------------------------------------------------

  /** Ask the source again. What it says comes as a change of the Backlog. */
  function askSource(params = {}) {
    if (actions?.ws?.call) actions.ws.call("tasks_look", params).catch((err) => showToast(err?.message || "Could not look", "error"));
  }

  function syncSourceLine() {
    const said = headLine(store.taskSource);
    sourceLine.hidden = !said;
    if (!said) return;
    sourceLine.textContent = said.text;
    sourceLine.classList.toggle("is-warn", said.warn);
  }

  function render() {
    const isVisible = store.view === "backlog";
    const at = store.taskSource?.at;
    if (isVisible && !wasVisible && store.taskSource && !(at && Date.now() / 1000 - at < STALE_SECONDS)) askSource();
    if (wasVisible && !isVisible) {
      flushPendingSave();
      closeRowMenu();
    }
    wasVisible = isVisible;

    if (!isVisible) return;

    const openTasks = Number(store.backlogCounts?.open_tasks || 0);
    const total = Number(store.backlogCounts?.total || 0);
    topSummary.textContent = `${openTasks} open ${openTasks === 1 ? "task" : "tasks"} · ${total} ${total === 1 ? "item" : "items"}`;
    triageButton.update();
    syncSourceLine();

    renderList();

    const storeSel = store.selectedBacklogId;
    if (storeSel !== activeItemId) {
      if (activeItemId) {
        flushPendingSave();
        resetDeleteArm();
        closeExtractPanel();
      }
      openInEditor(storeSel);
      syncEditorFromItem(findItemById(activeItemId), { force: true });
    } else {
      syncEditorFromItem(findItemById(activeItemId), { force: false });
    }
  }

  async function refresh() {
    if (typeof actions?.loadBacklog === "function") {
      await actions.loadBacklog();
    }
    render();
  }

  return {
    render,
    refresh,
    flushPendingSave,
    hasOpenModal() {
      return Boolean(!linkFolderBar.hidden);
    },
  };
}
