// Session sidebar: pinned Needs-you strip, collapsible & drag-reorderable Saved Folders,
// Other sessions with 1-click Pin, inline session rename, collapsible draggable Agents shelf,
// and fallback New Session modal.

import {
  store,
  folderName,
  formatModelLabel,
  normalizeFolderKey,
  saveLastFolder,
  setDraggingBacklogItem,
  setDraggingBlueprint,
  setHarnessOptions,
  showToast,
} from "./store.js";
import { renderAvatar, isActiveAgentState } from "./avatar.js";
import { helperName, helpersOf, openHelpersOf, waitingLabel } from "./helpers.js";

const AGENTS_SHELF_COLLAPSED_KEY = "bridge.agentsShelfCollapsed";
const FOLDER_MIME = "application/x-bridge-folder";
const BACKLOG_ITEM_MIME = "application/x-bridge-backlog-item";

function hasTransferType(dt, mime) {
  if (!dt || !dt.types) return false;
  if (typeof dt.types.includes === "function") return dt.types.includes(mime);
  if (typeof dt.types.contains === "function") return dt.types.contains(mime);
  return Array.from(dt.types).includes(mime);
}

function isFolderDrag(dt) {
  return hasTransferType(dt, FOLDER_MIME);
}

function isBacklogItemDrag(dt) {
  if (isFolderDrag(dt)) return false;
  if (hasTransferType(dt, BACKLOG_ITEM_MIME)) return true;
  return Boolean(
    store.draggingBacklogItemId &&
      !hasTransferType(dt, "application/x-bridge-session") &&
      !hasTransferType(dt, "application/x-bridge-blueprint")
  );
}

const HARNESS_LABELS = {
  claude: "Claude Code",
  agy: "Antigravity (agy)",
  opencode: "OpenCode",
  codex: "Codex",
  vibe: "Mistral Vibe",
  fake: "Fake adapter",
};

const ACTIVE_SESSION_STATES = new Set(["starting", "working", "waiting", "idle"]);

export function isActiveSession(summary) {
  return Boolean(summary && ACTIVE_SESSION_STATES.has(summary.state));
}

function formatFolderToggleTitle(folderPath, collapsed, visibleCount, hiddenCount) {
  if (!collapsed) return `Collapse ${folderPath}`;
  if (hiddenCount > 0) {
    const noun = hiddenCount === 1 ? "past session" : "past sessions";
    return `Expand ${folderPath} (${hiddenCount} ${noun} hidden)`;
  }
  if (visibleCount > 0) {
    return `Expand ${folderPath} (showing active sessions only)`;
  }
  return `Expand ${folderPath}`;
}

function buildHiddenCountButton(hiddenCount, hasExposed, onExpand) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "group-count folder-hidden-count";
  btn.dataset.hiddenCount = String(hiddenCount);
  btn.textContent = hasExposed ? `+${hiddenCount}` : String(hiddenCount);
  const noun = hiddenCount === 1 ? "past session" : "past sessions";
  btn.title = `${hiddenCount} ${noun} hidden — click to expand`;
  btn.setAttribute("aria-label", `Expand folder to show ${hiddenCount} hidden ${noun}`);
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    onExpand();
  });
  return btn;
}

function sessionActivityTs(summary) {
  const last = Number(summary?.last_active_at);
  if (Number.isFinite(last) && last > 0) return last;
  const created = Number(summary?.created_at);
  if (Number.isFinite(created) && created > 0) return created;
  return 0;
}

export function compareSessions(a, b) {
  const ta = sessionActivityTs(a);
  const tb = sessionActivityTs(b);
  if (ta !== tb) return tb - ta;
  const ca = Number(a?.created_at);
  const cb = Number(b?.created_at);
  const createdA = Number.isFinite(ca) && ca > 0 ? ca : 0;
  const createdB = Number.isFinite(cb) && cb > 0 ? cb : 0;
  if (createdA !== createdB) return createdB - createdA;
  const titleCmp = String(a?.title || "").localeCompare(String(b?.title || ""));
  if (titleCmp !== 0) return titleCmp;
  return String(a?.session_id || "").localeCompare(String(b?.session_id || ""));
}

export function formatSessionLastActive(ts, now = new Date()) {
  const n = Number(ts);
  if (!Number.isFinite(n) || n <= 0) return "";
  const d = new Date(n * 1000);
  if (Number.isNaN(d.getTime())) return "";
  const month = d.getMonth() + 1;
  const day = d.getDate();
  const year = d.getFullYear();
  const nowYear = now instanceof Date && !Number.isNaN(now.getTime()) ? now.getFullYear() : year;
  const datePart =
    year === nowYear ? `${month}/${day}` : `${month}/${day}/${String(year).slice(-2)}`;
  const rawHours = d.getHours();
  const ampm = rawHours >= 12 ? "PM" : "AM";
  const hours12 = rawHours % 12 || 12;
  const mins = String(d.getMinutes()).padStart(2, "0");
  return `${datePart} ${hours12}:${mins} ${ampm}`;
}

function formatSessionTooltip(summary) {
  const base = summary.folder || summary.session_id || "";
  const ts = sessionActivityTs(summary);
  if (ts > 0) {
    try {
      const formatted = new Date(ts * 1000).toLocaleString();
      return base ? `${base}\nLast active: ${formatted}` : `Last active: ${formatted}`;
    } catch (_) {}
  }
  return base;
}

function stateBadgeText(summary) {
  switch (summary.state) {
    case "waiting":
      return "Needs you";
    case "working":
      return waitingLabel(summary) || "Working";
    case "starting":
      return "Starting";
    case "idle":
      if (waitingLabel(summary)) return waitingLabel(summary);
      if (summary.background) return `Waiting for ${summary.background}`;
      return summary.unseen_done ? "Done · New" : "Done";
    case "failed":
      return "Failed";
    case "stopped":
    default:
      return "Stopped";
  }
}

export function initSessions(actions) {
  const listEl = document.getElementById("session-list");
  const agentsShelfEl = document.getElementById("agents-shelf");
  const btnNew = document.getElementById("btn-new-session");
  const btnAddFolder = document.getElementById("btn-add-folder");
  const addFolderBar = document.getElementById("add-folder-bar");
  const addFolderInput = document.getElementById("add-folder-input");
  const btnAddFolderOk = document.getElementById("btn-add-folder-ok");
  const btnAddFolderCancel = document.getElementById("btn-add-folder-cancel");

  const modal = document.getElementById("new-session-modal");
  const btnClose = document.getElementById("btn-modal-close");
  const btnCancel = document.getElementById("btn-modal-cancel");
  const btnCreate = document.getElementById("btn-modal-create");
  const btnRefresh = document.getElementById("btn-refresh-options");
  const btnBrowse = document.getElementById("btn-browse-folder");
  const folderInput = document.getElementById("ns-folder");
  const harnessSelect = document.getElementById("ns-harness");
  const optionsWrap = document.getElementById("ns-options");
  const unavailEl = document.getElementById("ns-unavailable");
  const errorEl = document.getElementById("ns-error");

  let activeMenu = null;
  let renamingSessionId = null;
  let draggingFolderKey = null;
  const probingHarnesses = new Set();
  let lastListSig = "";
  let lastShelfSig = "";
  let agentsShelfCollapsed = false;
  try {
    agentsShelfCollapsed = localStorage.getItem(AGENTS_SHELF_COLLAPSED_KEY) === "1";
  } catch (_) {}
  // Sidebar folders always start collapsed on every app launch (ON-023);
  // expand/collapse state is intentionally ephemeral for the current run.
  const expandedFolders = new Set();

  function isFolderCollapsed(folderKey) {
    return !expandedFolders.has(folderKey);
  }

  function toggleFolderCollapsed(folderKey) {
    if (!folderKey) return;
    if (expandedFolders.has(folderKey)) {
      expandedFolders.delete(folderKey);
    } else {
      expandedFolders.add(folderKey);
    }
    lastListSig = "";
    renderList();
  }

  function closeRowMenu() {
    if (activeMenu) {
      activeMenu.remove();
      activeMenu = null;
    }
  }

  document.addEventListener("click", (e) => {
    if (
      activeMenu &&
      !activeMenu.contains(e.target) &&
      !e.target.closest(".row-menu-btn") &&
      !e.target.closest(".folder-menu-btn")
    ) {
      closeRowMenu();
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (activeMenu) {
        closeRowMenu();
        return;
      }
      if (addFolderBar && !addFolderBar.hidden) {
        closeAddFolderBar();
        return;
      }
      if (modal && !modal.hidden) {
        closeModal();
      }
    }
  });

  /* ---- Saved folder persistence helpers ---- */
  function getSavedFolders() {
    return Array.isArray(store.settings?.saved_folders) ? store.settings.saved_folders : [];
  }

  async function persistSavedFolders(nextList) {
    try {
      await actions.saveSettings({ saved_folders: nextList });
    } catch (err) {
      showToast(err?.message || "Could not update saved folders", "error");
    }
  }

  async function addSavedFolder(folderPath) {
    const cleaned = String(folderPath || "").trim();
    if (!cleaned) return;
    const key = normalizeFolderKey(cleaned);
    const current = getSavedFolders();
    if (current.some((f) => normalizeFolderKey(f.path) === key)) {
      showToast(`"${folderName(cleaned)}" is already pinned.`);
      return;
    }
    const next = [...current, { path: cleaned, collapsed: true }];
    await persistSavedFolders(next);
  }

  async function removeSavedFolder(folderKey) {
    const next = getSavedFolders().filter((f) => normalizeFolderKey(f.path) !== folderKey);
    await persistSavedFolders(next);
  }

  async function reorderSavedFolders(sourceKey, targetKey, insertAfter) {
    if (!sourceKey || !targetKey || sourceKey === targetKey) return;
    const list = getSavedFolders().map((f) => ({ ...f }));
    const fromIdx = list.findIndex((f) => normalizeFolderKey(f.path) === sourceKey);
    if (fromIdx === -1) return;
    const [moved] = list.splice(fromIdx, 1);
    let toIdx = list.findIndex((f) => normalizeFolderKey(f.path) === targetKey);
    if (toIdx === -1) return;
    if (insertAfter) toIdx += 1;
    list.splice(toIdx, 0, moved);
    await persistSavedFolders(list);
  }

  function closeAddFolderBar() {
    if (!addFolderBar) return;
    addFolderBar.hidden = true;
    if (addFolderInput) addFolderInput.value = "";
  }

  async function handleAddFolderClick() {
    if (window.pywebview?.api?.pick_folder) {
      try {
        const picked = await window.pywebview.api.pick_folder();
        if (picked) {
          await addSavedFolder(picked);
        }
      } catch (err) {
        showToast(`Folder dialog failed: ${err.message}`, "error");
      }
      return;
    }
    if (addFolderBar && addFolderInput) {
      addFolderBar.hidden = false;
      addFolderInput.value = store.lastFolder || "";
      addFolderInput.focus();
      addFolderInput.select();
    }
  }

  if (btnAddFolder) {
    btnAddFolder.addEventListener("click", handleAddFolderClick);
  }
  if (btnAddFolderCancel) {
    btnAddFolderCancel.addEventListener("click", closeAddFolderBar);
  }
  if (btnAddFolderOk && addFolderInput) {
    const commitAdd = async () => {
      const val = addFolderInput.value.trim();
      if (!val) {
        addFolderInput.focus();
        return;
      }
      closeAddFolderBar();
      await addSavedFolder(val);
    };
    btnAddFolderOk.addEventListener("click", commitAdd);
    addFolderInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        commitAdd();
      } else if (e.key === "Escape") {
        e.preventDefault();
        closeAddFolderBar();
      }
    });
  }

  /* ---- Popup menus ---- */
  function positionMenu(pop, anchorX, anchorY) {
    document.body.appendChild(pop);
    const rect = pop.getBoundingClientRect();
    const left = Math.min(window.innerWidth - rect.width - 8, Math.max(8, anchorX));
    const top = Math.min(window.innerHeight - rect.height - 8, Math.max(8, anchorY));
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
    activeMenu = pop;
  }

  function startRename(sessionId) {
    closeRowMenu();
    renamingSessionId = sessionId;
    lastListSig = "";
    renderList();
  }

  function openRowMenu(summary, anchorX, anchorY) {
    closeRowMenu();
    const pop = document.createElement("div");
    pop.className = "row-menu-pop";
    pop.setAttribute("role", "menu");

    const isLive = isActiveSession(summary);

    const btnRename = document.createElement("button");
    btnRename.type = "button";
    btnRename.className = "row-menu-item";
    btnRename.textContent = "Rename";
    btnRename.addEventListener("click", () => startRename(summary.session_id));
    pop.appendChild(btnRename);

    if (store.panes.length < 4) {
      const btnSplit = document.createElement("button");
      btnSplit.type = "button";
      btnSplit.className = "row-menu-item";
      btnSplit.textContent = "Open in new pane";
      btnSplit.addEventListener("click", () => {
        closeRowMenu();
        actions.openSessionInNewPane(summary.session_id);
      });
      pop.appendChild(btnSplit);
    }

    if (!isLive) {
      const btnResume = document.createElement("button");
      btnResume.type = "button";
      btnResume.className = "row-menu-item";
      btnResume.textContent = "Resume session";
      btnResume.addEventListener("click", () => {
        closeRowMenu();
        actions.resumeSession(summary.session_id);
      });
      pop.appendChild(btnResume);
    }

    const btnStop = document.createElement("button");
    btnStop.type = "button";
    btnStop.className = "row-menu-item danger";
    btnStop.textContent = "Stop session";
    btnStop.disabled = !isLive;
    btnStop.addEventListener("click", () => {
      closeRowMenu();
      actions.stopSession(summary.session_id);
    });
    pop.appendChild(btnStop);

    if (typeof actions.deleteSession === "function") {
      const btnDelete = document.createElement("button");
      btnDelete.type = "button";
      btnDelete.className = "row-menu-item danger";
      btnDelete.textContent = "Delete session";
      btnDelete.addEventListener("click", () => {
        closeRowMenu();
        if (isLive && typeof window.confirm === "function") {
          const label = summary.title || folderName(summary.folder);
          const ok = window.confirm(
            `Stop and delete live session "${label}" from Bridge?\n\nUsage history and files in your repository will NOT be touched.`
          );
          if (!ok) return;
        }
        actions.deleteSession(summary.session_id);
      });
      pop.appendChild(btnDelete);
    }

    positionMenu(pop, anchorX, anchorY);
  }

  function openFolderMenu(folderEntry, anchorX, anchorY, { isSaved = true, sessions = [] } = {}) {
    closeRowMenu();
    const pop = document.createElement("div");
    pop.className = "row-menu-pop";
    pop.setAttribute("role", "menu");

    const btnNewChat = document.createElement("button");
    btnNewChat.type = "button";
    btnNewChat.className = "row-menu-item";
    btnNewChat.textContent = "New chat in folder";
    btnNewChat.addEventListener("click", () => {
      closeRowMenu();
      actions.openDraftInFolder(folderEntry.path);
    });
    pop.appendChild(btnNewChat);

    if (typeof actions.openBlueprintPickerForFolder === "function") {
      const btnBp = document.createElement("button");
      btnBp.type = "button";
      btnBp.className = "row-menu-item";
      btnBp.textContent = "Run blueprint in folder…";
      btnBp.addEventListener("click", () => {
        closeRowMenu();
        actions.openBlueprintPickerForFolder(folderEntry.path);
      });
      pop.appendChild(btnBp);
    }

    if (isSaved) {
      const btnRemove = document.createElement("button");
      btnRemove.type = "button";
      btnRemove.className = "row-menu-item danger";
      btnRemove.textContent = "Remove folder";
      btnRemove.addEventListener("click", () => {
        closeRowMenu();
        removeSavedFolder(normalizeFolderKey(folderEntry.path));
      });
      pop.appendChild(btnRemove);
    } else {
      const btnPin = document.createElement("button");
      btnPin.type = "button";
      btnPin.className = "row-menu-item";
      btnPin.textContent = "Pin folder";
      btnPin.addEventListener("click", () => {
        closeRowMenu();
        addSavedFolder(folderEntry.path);
      });
      pop.appendChild(btnPin);
    }

    if (typeof actions.deleteSessionsForFolder === "function") {
      const btnDeleteAll = document.createElement("button");
      btnDeleteAll.type = "button";
      btnDeleteAll.className = "row-menu-item danger";
      btnDeleteAll.textContent = "Delete folder & sessions";
      btnDeleteAll.addEventListener("click", () => {
        closeRowMenu();
        const name = folderName(folderEntry.path);
        const count = sessions.length;
        const sessPhrase =
          count > 0
            ? `delete ${count} Bridge session record${count === 1 ? "" : "s"}`
            : "remove this folder";
        const promptMsg = isSaved
          ? `Unpin "${name}" and ${sessPhrase}?\n\nFiles in your repository and usage history will NOT be touched.`
          : `Delete "${name}" and ${count} Bridge session record${count === 1 ? "" : "s"} from Bridge?\n\nFiles in your repository and usage history will NOT be touched.`;
        if (typeof window.confirm === "function" && !window.confirm(promptMsg)) {
          return;
        }
        actions.deleteSessionsForFolder(folderEntry.path, { removeSaved: isSaved });
      });
      pop.appendChild(btnDeleteAll);
    }

    positionMenu(pop, anchorX, anchorY);
  }

  function paneLabelsFor(sessionId) {
    const tags = [];
    store.panes.forEach((p, idx) => {
      if (p.session === sessionId) tags.push(`P${idx + 1}`);
    });
    return tags;
  }

  const expandedHelpers = new Set(); // chats whose finished helpers are shown

  function isNestedHelper(summary) {
    return Boolean(summary?.helper && store.sessions.has(summary.helper.lead));
  }

  function buildHelperRow(summary) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "helper-row" + (paneLabelsFor(summary.session_id).length > 0 ? " in-pane" : "");
    row.dataset.session = summary.session_id;
    row.dataset.state = summary.state;
    row.title = summary.title || "";
    row.addEventListener("click", () => actions.openSessionInFocusedPane(summary.session_id));
    row.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      openRowMenu(summary, e.clientX, e.clientY);
    });
    const dot = document.createElement("span");
    dot.className = `helper-row-dot ${summary.harness}`;
    dot.setAttribute("aria-hidden", "true");
    const name = document.createElement("span");
    name.className = "helper-row-name";
    name.textContent = helperName(summary);
    const state = document.createElement("span");
    state.className = "helper-row-state";
    const reviewed = openHelpersOf(summary.helper.lead).some((s) => s.helper.reviews === summary.session_id); // a second model reads its changes
    state.textContent = summary.helper.open ? (reviewed ? "Waiting" : "Working") : summary.state === "failed" ? "Failed" : "Done";
    row.append(dot, name, state);
    return row;
  }

  /** A chat's row, and under it its helpers: those at work, and the finished ones behind one line. */
  function appendSession(body, summary) {
    body.appendChild(buildSessionRow(summary));
    const helpers = helpersOf(summary.session_id);
    if (helpers.length === 0) return;
    const wrap = document.createElement("div");
    wrap.className = "helper-rows";
    wrap.dataset.lead = summary.session_id;
    const atWork = openHelpersOf(summary.session_id);
    for (const h of atWork) wrap.appendChild(buildHelperRow(h));
    const finished = helpers.filter((h) => !atWork.includes(h));
    if (finished.length > 0) {
      const open = expandedHelpers.has(summary.session_id);
      const toggle = document.createElement("button");
      toggle.type = "button";
      toggle.className = "helper-rows-toggle";
      toggle.setAttribute("aria-expanded", String(open));
      toggle.textContent = `${open ? "▾" : "▸"} ${finished.length} ${finished.length === 1 ? "helper" : "helpers"}`;
      toggle.addEventListener("click", () => {
        if (open) expandedHelpers.delete(summary.session_id);
        else expandedHelpers.add(summary.session_id);
        lastListSig = "";
        renderList();
      });
      wrap.appendChild(toggle);
      if (open) for (const h of finished) wrap.appendChild(buildHelperRow(h));
    }
    body.appendChild(wrap);
  }

  function buildSessionRow(summary, { compactNeeds = false } = {}) {
    const sid = summary.session_id;
    const isStoppedOrFailed = summary.state === "stopped" || summary.state === "failed";
    const isRenaming = !compactNeeds && renamingSessionId === sid;
    const paneTags = paneLabelsFor(sid);
    const bp = summary.blueprint && typeof summary.blueprint === "object" ? summary.blueprint : null;
    const bpActive = Boolean(bp && isActiveAgentState(summary.state));

    const row = document.createElement("div");
    row.className =
      "session-row" +
      (paneTags.length > 0 ? " in-pane" : "") +
      (bp ? " has-blueprint" : "") +
      (waitingLabel(summary) || (summary.state === "idle" && summary.background) ? " waits-for-others" : "") +
      (compactNeeds ? " needs-strip-row" : "");
    row.dataset.session = sid;
    row.dataset.state = summary.state;
    row.dataset.unseen = summary.unseen_done ? "true" : "false";
    row.tabIndex = 0;
    row.draggable = !isRenaming;
    row.title = formatSessionTooltip(summary);

    row.addEventListener("click", (e) => {
      if (isRenaming || e.target.closest("button") || e.target.closest("input")) return;
      actions.openSessionInFocusedPane(sid);
    });

    row.addEventListener("keydown", (e) => {
      if (isRenaming) return;
      if (e.key === "Enter" || e.key === " ") {
        if (e.target !== row) return;
        e.preventDefault();
        actions.openSessionInFocusedPane(sid);
      }
    });

    row.addEventListener("contextmenu", (e) => {
      if (isRenaming) return;
      e.preventDefault();
      openRowMenu(summary, e.clientX, e.clientY);
    });

    row.addEventListener("dragstart", (e) => {
      if (isRenaming) {
        e.preventDefault();
        return;
      }
      row.classList.add("dragging");
      e.dataTransfer.effectAllowed = "copyMove";
      e.dataTransfer.setData("application/x-bridge-session", sid);
      e.dataTransfer.setData("text/plain", sid);
    });

    row.addEventListener("dragend", () => {
      row.classList.remove("dragging");
    });

    // Top row: icon + title (or inline rename input) + pane tags / resume / menu
    const top = document.createElement("div");
    top.className = "session-row-top";

    const titleWrap = document.createElement("div");
    titleWrap.className = "session-title-wrap";

    if (!bp || summary.state === "waiting") {
      const icon = document.createElement("span");
      icon.className = "state-icon";
      icon.setAttribute("aria-hidden", "true");
      if (summary.state === "waiting") icon.textContent = "!";
      titleWrap.appendChild(icon);
    }

    if (bp) {
      const av = renderAvatar(bp.avatar, {
        size: "xs",
        active: bpActive,
        className: "session-bp-avatar",
      });
      av.title = bp.title ? `Agent: ${bp.title}` : "Agent blueprint";
      titleWrap.appendChild(av);
    }

    if (isRenaming) {
      const input = document.createElement("input");
      input.type = "text";
      input.className = "session-rename-input";
      input.value = summary.title || folderName(summary.folder);
      input.setAttribute("aria-label", "Rename session");

      let finished = false;
      const cancel = () => {
        if (finished) return;
        finished = true;
        renamingSessionId = null;
        lastListSig = "";
        renderList();
      };
      const commit = async () => {
        if (finished) return;
        finished = true;
        const nextTitle = input.value.trim();
        const prevTitle = summary.title || folderName(summary.folder);
        renamingSessionId = null;
        if (nextTitle && nextTitle !== prevTitle) {
          try {
            await actions.renameSession(sid, nextTitle);
          } catch (err) {
            showToast(err?.message || "Could not rename session", "error");
          }
        }
        lastListSig = "";
        renderList();
      };

      input.addEventListener("click", (e) => e.stopPropagation());
      input.addEventListener("mousedown", (e) => e.stopPropagation());
      input.addEventListener("keydown", (e) => {
        e.stopPropagation();
        if (e.key === "Enter") {
          e.preventDefault();
          commit();
        } else if (e.key === "Escape") {
          e.preventDefault();
          cancel();
        }
      });
      input.addEventListener("blur", () => {
        commit();
      });

      titleWrap.appendChild(input);
      requestAnimationFrame(() => {
        if (input.isConnected) {
          input.focus();
          input.select();
        }
      });
    } else {
      const folderSpan = document.createElement("span");
      folderSpan.className = "session-folder";
      folderSpan.textContent = summary.title || folderName(summary.folder);
      if (!compactNeeds) {
        folderSpan.title = `${summary.title || folderName(summary.folder)} (double-click to rename)`;
        folderSpan.addEventListener("dblclick", (e) => {
          e.stopPropagation();
          startRename(sid);
        });
      }
      titleWrap.appendChild(folderSpan);
    }

    top.appendChild(titleWrap);

    const rightWrap = document.createElement("div");
    rightWrap.className = "session-row-right";

    if (isStoppedOrFailed && !compactNeeds) {
      const resumeBtn = document.createElement("button");
      resumeBtn.type = "button";
      resumeBtn.className = "btn-resume-inline";
      resumeBtn.textContent = "Resume";
      resumeBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        resumeBtn.disabled = true;
        resumeBtn.textContent = "…";
        try {
          await actions.resumeSession(sid);
        } finally {
          resumeBtn.disabled = false;
          resumeBtn.textContent = "Resume";
        }
      });
      rightWrap.appendChild(resumeBtn);
    }

    for (const tag of paneTags) {
      const tagEl = document.createElement("span");
      tagEl.className = "pane-tag";
      tagEl.textContent = tag;
      rightWrap.appendChild(tagEl);
    }

    if (!compactNeeds) {
      const menuBtn = document.createElement("button");
      menuBtn.type = "button";
      menuBtn.className = "row-menu-btn";
      menuBtn.setAttribute("aria-label", "Session menu");
      menuBtn.title = "Session menu";
      menuBtn.textContent = "⋮";
      menuBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const rect = menuBtn.getBoundingClientRect();
        openRowMenu(summary, rect.right + 4, rect.top);
      });
      rightWrap.appendChild(menuBtn);
    }

    top.appendChild(rightWrap);
    row.appendChild(top);

    // Middle meta row: harness pill + model (or folder name in compact strip)
    const meta = document.createElement("div");
    meta.className = "session-row-meta";

    const metaLeft = document.createElement("span");
    metaLeft.className = "session-meta-left";

    const pill = document.createElement("span");
    pill.className = `harness-pill ${summary.harness}`;
    pill.textContent = summary.harness;
    metaLeft.appendChild(pill);

    const subSpan = document.createElement("span");
    subSpan.className = "session-model-label";
    if (compactNeeds) {
      subSpan.textContent = folderName(summary.folder);
    } else {
      const modelLabel = formatModelLabel(summary.harness, summary.model);
      subSpan.textContent = modelLabel || "—";
      if (summary.model && modelLabel !== summary.model) {
        subSpan.title = `${modelLabel} (${summary.model})`;
      } else if (summary.model) {
        subSpan.title = summary.model;
      }
    }
    metaLeft.appendChild(subSpan);

    meta.appendChild(metaLeft);
    row.appendChild(meta);

    // Bottom footer row: last-active date/time + state badge
    const foot = document.createElement("div");
    foot.className = "session-row-foot";

    const timeSpan = document.createElement("span");
    timeSpan.className = "session-last-active";
    const activityTs = sessionActivityTs(summary);
    const timeText = formatSessionLastActive(activityTs);
    timeSpan.textContent = timeText;
    if (activityTs > 0) {
      try {
        timeSpan.title = `Last active: ${new Date(activityTs * 1000).toLocaleString()}`;
      } catch (_) {}
    }
    foot.appendChild(timeSpan);

    const badge = document.createElement("span");
    badge.className = "state-badge";
    badge.textContent = stateBadgeText(summary);
    foot.appendChild(badge);

    row.appendChild(foot);
    return row;
  }

  function clearBacklogDropHighlight(el) {
    if (!el) return;
    el.classList.remove("backlog-drop-over", "backlog-drop-assign");
    const badge = el.querySelector(":scope > .folder-backlog-drop-badge");
    if (badge) badge.remove();
  }

  function clearAllBacklogDropHighlights() {
    if (!listEl) return;
    listEl
      .querySelectorAll(".folder-group.backlog-drop-over, .other-folder-group.backlog-drop-over")
      .forEach((el) => clearBacklogDropHighlight(el));
  }

  function showBacklogDropHighlight(containerEl, folderPath, shiftKey) {
    if (!containerEl) return;
    if (listEl) {
      listEl
        .querySelectorAll(".folder-group.backlog-drop-over, .other-folder-group.backlog-drop-over")
        .forEach((el) => {
          if (el !== containerEl) clearBacklogDropHighlight(el);
        });
    }
    const label = folderName(folderPath);
    const assignOnly = Boolean(shiftKey);
    const sig = `${label}|${assignOnly ? "assign" : "run"}`;

    containerEl.classList.add("backlog-drop-over");
    containerEl.classList.toggle("backlog-drop-assign", assignOnly);

    let badge = containerEl.querySelector(":scope > .folder-backlog-drop-badge");
    if (badge && badge.dataset.sig === sig) return;
    if (!badge) {
      badge = document.createElement("div");
      badge.className = "folder-backlog-drop-badge";
      badge.setAttribute("aria-hidden", "true");
      containerEl.appendChild(badge);
    }
    badge.dataset.sig = sig;
    badge.textContent = "";

    const mainSpan = document.createElement("span");
    mainSpan.className = "folder-drop-main";
    mainSpan.textContent = assignOnly
      ? `Drop to assign to ${label}`
      : `Drop to run in ${label}…`;

    const hintSpan = document.createElement("span");
    hintSpan.className = "folder-drop-hint";
    hintSpan.textContent = assignOnly ? "Shift held · assign only" : "Shift: assign only";

    badge.appendChild(mainSpan);
    badge.appendChild(hintSpan);
  }

  function handleBacklogDropOnFolder(e, folderPath) {
    e.preventDefault();
    clearAllBacklogDropHighlights();
    const itemId =
      e.dataTransfer?.getData(BACKLOG_ITEM_MIME) || store.draggingBacklogItemId || "";
    setDraggingBacklogItem(null);
    if (!itemId) return;
    if (e.shiftKey) {
      if (typeof actions?.assignBacklogItemFolder === "function") {
        actions.assignBacklogItemFolder(itemId, folderPath);
      }
    } else if (typeof actions?.openBacklogLaunch === "function") {
      actions.openBacklogLaunch(itemId, { folder: folderPath });
    }
  }

  if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
    window.addEventListener("dragend", clearAllBacklogDropHighlights);
  }

  function buildSavedFolderGroup(folderEntry, sessions) {
    const fKey = normalizeFolderKey(folderEntry.path);
    const collapsed = isFolderCollapsed(fKey);
    const visibleSessions = collapsed ? sessions.filter(isActiveSession) : sessions;
    const hiddenSessions = collapsed ? sessions.filter((s) => !isActiveSession(s)) : [];
    const hiddenCount = hiddenSessions.length;
    const hasExposedCollapsed = collapsed && visibleSessions.length > 0;

    const section = document.createElement("section");
    section.className =
      "folder-group" +
      (collapsed ? " collapsed" : "") +
      (hasExposedCollapsed ? " has-exposed-sessions" : "");
    section.dataset.folderKey = fKey;

    const head = document.createElement("div");
    head.className = "folder-header";
    head.draggable = true;
    head.title = folderEntry.path;

    // Drag-and-drop reordering for saved folders
    head.addEventListener("dragstart", (e) => {
      draggingFolderKey = fKey;
      section.classList.add("folder-dragging");
      e.dataTransfer.effectAllowed = "move";
      e.dataTransfer.setData(FOLDER_MIME, fKey);
      e.dataTransfer.setData("text/plain", folderEntry.path);
    });

    head.addEventListener("dragend", () => {
      draggingFolderKey = null;
      section.classList.remove("folder-dragging", "drop-before", "drop-after");
      listEl
        .querySelectorAll(".folder-group.drop-before, .folder-group.drop-after")
        .forEach((el) => el.classList.remove("drop-before", "drop-after"));
    });

    section.addEventListener("dragenter", (e) => {
      if (isBacklogItemDrag(e.dataTransfer)) {
        e.preventDefault();
        section.classList.remove("drop-before", "drop-after");
        showBacklogDropHighlight(section, folderEntry.path, e.shiftKey);
      }
    });

    section.addEventListener("dragover", (e) => {
      if (isFolderDrag(e.dataTransfer)) {
        clearBacklogDropHighlight(section);
        if (draggingFolderKey === fKey) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        const rect = section.getBoundingClientRect();
        const after = e.clientY > rect.top + rect.height / 2;
        section.classList.toggle("drop-before", !after);
        section.classList.toggle("drop-after", after);
        return;
      }
      if (isBacklogItemDrag(e.dataTransfer)) {
        e.preventDefault();
        if (e.dataTransfer) e.dataTransfer.dropEffect = e.shiftKey ? "move" : "copy";
        section.classList.remove("drop-before", "drop-after");
        showBacklogDropHighlight(section, folderEntry.path, e.shiftKey);
      }
    });

    section.addEventListener("dragleave", (e) => {
      if (!section.contains(e.relatedTarget)) {
        section.classList.remove("drop-before", "drop-after");
        clearBacklogDropHighlight(section);
      }
    });

    section.addEventListener("drop", (e) => {
      if (isFolderDrag(e.dataTransfer)) {
        clearBacklogDropHighlight(section);
        const srcKey = e.dataTransfer?.getData(FOLDER_MIME);
        const insertAfter = section.classList.contains("drop-after");
        section.classList.remove("drop-before", "drop-after");
        if (srcKey && srcKey !== fKey) {
          e.preventDefault();
          reorderSavedFolders(srcKey, fKey, insertAfter);
        }
        return;
      }
      if (isBacklogItemDrag(e.dataTransfer)) {
        section.classList.remove("drop-before", "drop-after");
        handleBacklogDropOnFolder(e, folderEntry.path);
      }
    });

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "folder-toggle-btn";
    toggleBtn.setAttribute("aria-expanded", String(!collapsed));
    toggleBtn.title = formatFolderToggleTitle(
      folderEntry.path,
      collapsed,
      visibleSessions.length,
      hiddenCount
    );
    toggleBtn.addEventListener("click", () => toggleFolderCollapsed(fKey));

    const chev = document.createElement("span");
    chev.className = "folder-chevron";
    chev.setAttribute("aria-hidden", "true");
    chev.textContent = collapsed ? "▸" : "▾";
    toggleBtn.appendChild(chev);

    const nameSpan = document.createElement("span");
    nameSpan.className = "folder-name";
    nameSpan.textContent = folderName(folderEntry.path);
    toggleBtn.appendChild(nameSpan);

    head.appendChild(toggleBtn);

    // Collapsed rollup indicators only for hidden sessions (active sessions stay exposed below)
    const waitingCount = hiddenSessions.filter((s) => s.state === "waiting").length;
    const workingCount = hiddenSessions.filter(
      (s) => s.state === "working" || s.state === "starting"
    ).length;

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "folder-header-actions";

    if (collapsed && waitingCount > 0) {
      const alertDot = document.createElement("span");
      alertDot.className = "folder-rollup-waiting";
      alertDot.textContent = "!";
      alertDot.title = `${waitingCount} session${waitingCount === 1 ? "" : "s"} need you`;
      actionsWrap.appendChild(alertDot);
    }
    if (collapsed && workingCount > 0) {
      const workDot = document.createElement("span");
      workDot.className = "folder-rollup-working";
      workDot.title = `${workingCount} working`;
      actionsWrap.appendChild(workDot);
    }
    if (collapsed && hiddenCount > 0) {
      actionsWrap.appendChild(
        buildHiddenCountButton(hiddenCount, hasExposedCollapsed, () => toggleFolderCollapsed(fKey))
      );
    }

    const addBtn = document.createElement("button");
    addBtn.type = "button";
    addBtn.className = "folder-action-btn folder-add-btn";
    addBtn.textContent = "+";
    addBtn.title = `New chat in ${folderName(folderEntry.path)}`;
    addBtn.setAttribute("aria-label", `New chat in ${folderName(folderEntry.path)}`);
    addBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      actions.openDraftInFolder(folderEntry.path);
    });
    actionsWrap.appendChild(addBtn);

    const menuBtn = document.createElement("button");
    menuBtn.type = "button";
    menuBtn.className = "folder-action-btn folder-menu-btn";
    menuBtn.textContent = "⋮";
    menuBtn.title = "Folder menu";
    menuBtn.setAttribute("aria-label", "Folder menu");
    menuBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const rect = menuBtn.getBoundingClientRect();
      openFolderMenu(folderEntry, rect.right + 4, rect.top, { isSaved: true, sessions });
    });
    actionsWrap.appendChild(menuBtn);

    head.appendChild(actionsWrap);
    section.appendChild(head);

    if (!collapsed || visibleSessions.length > 0) {
      const body = document.createElement("div");
      body.className = "folder-sessions" + (collapsed ? " folder-sessions--collapsed" : "");
      if (visibleSessions.length === 0) {
        const emptyHint = document.createElement("div");
        emptyHint.className = "folder-empty-hint";
        emptyHint.textContent = "No sessions yet — click + to chat";
        emptyHint.addEventListener("click", () => actions.openDraftInFolder(folderEntry.path));
        body.appendChild(emptyHint);
      } else {
        for (const s of visibleSessions) {
          appendSession(body, s);
        }
      }
      section.appendChild(body);
    }

    return section;
  }

  // Every change builds the list anew. Between pressing the button and letting go that would lose the click, so it waits.
  let pressed = false;
  listEl.addEventListener("pointerdown", () => {
    pressed = true;
  });
  for (const kind of ["pointerup", "pointercancel", "blur"]) {
    window.addEventListener(kind, () => {
      if (!pressed) return;
      setTimeout(() => {
        pressed = false;
        renderList();
      }, 0); // the click comes first
    });
  }

  function renderList() {
    if (pressed) return;
    const all = Array.from(store.sessions.values());
    const savedFolders = getSavedFolders();
    const modelChoiceSig = Object.entries(store.harnesses || {}).map(([hn, info]) => {
      const mOpt = Array.isArray(info?.options) ? info.options.find((o) => o.name === "model") : null;
      return [hn, (mOpt?.choices || []).map((c) => [c.value, c.label])];
    });
    const sig = JSON.stringify({
      renaming: renamingSessionId,
      savedFolders,
      expandedFolders: Array.from(expandedFolders).sort(),
      modelAliases: store.settings?.model_aliases || {},
      modelChoiceSig,
      panes: store.panes.map((p) => p.session || null),
      sessions: all.map((s) => [
        s.session_id,
        s.state,
        s.unseen_done,
        s.title,
        s.folder,
        s.harness,
        s.model,
        s.last_active_at ?? null,
        s.created_at ?? null,
        s.helper ? [s.helper.lead, s.helper.open] : null,
        s.background || "",
        s.work_out,
        s.blueprint
          ? [
              s.blueprint.id,
              s.blueprint.title,
              s.blueprint.avatar?.kind,
              s.blueprint.avatar?.value,
              s.blueprint.avatar?.color,
            ]
          : null,
      ]),
    });
    if (sig === lastListSig) return;
    lastListSig = sig;

    listEl.textContent = "";

    // 1. Pinned top Needs-you strip whenever ANY session is waiting
    const waitingSessions = all.filter((s) => s.state === "waiting").sort(compareSessions);
    if (waitingSessions.length > 0) {
      const strip = document.createElement("section");
      strip.className = "session-group needs-you-strip";
      strip.dataset.group = "waiting";

      const head = document.createElement("div");
      head.className = "group-header group-needs";
      const titleSpan = document.createElement("span");
      titleSpan.textContent = "Needs you";
      const countSpan = document.createElement("span");
      countSpan.className = "group-count";
      countSpan.textContent = String(waitingSessions.length);
      head.appendChild(titleSpan);
      head.appendChild(countSpan);
      strip.appendChild(head);

      for (const s of waitingSessions) {
        strip.appendChild(buildSessionRow(s, { compactNeeds: true }));
      }
      listEl.appendChild(strip);
    }

    if (savedFolders.length === 0 && all.length === 0) {
      const empty = document.createElement("div");
      empty.className = "sessions-empty";
      const p = document.createElement("p");
      p.textContent = "Pin a project folder or start chatting right away in the draft pane.";
      empty.appendChild(p);
      const pinBtn = document.createElement("button");
      pinBtn.type = "button";
      pinBtn.className = "btn btn-primary";
      pinBtn.textContent = "+ Add folder";
      pinBtn.addEventListener("click", handleAddFolderClick);
      empty.appendChild(pinBtn);
      listEl.appendChild(empty);
      return;
    }

    // Group sessions by normalised folder path
    const sessionsByFolder = new Map();
    for (const s of all) {
      if (isNestedHelper(s)) continue; // it is shown under the chat that asked
      const k = normalizeFolderKey(s.folder);
      if (!sessionsByFolder.has(k)) sessionsByFolder.set(k, []);
      sessionsByFolder.get(k).push(s);
    }
    for (const arr of sessionsByFolder.values()) {
      arr.sort(compareSessions);
    }

    // 2. Saved folders in user-defined order
    const savedKeySet = new Set();
    for (const folderEntry of savedFolders) {
      const k = normalizeFolderKey(folderEntry.path);
      savedKeySet.add(k);
      const matching = sessionsByFolder.get(k) || [];
      listEl.appendChild(buildSavedFolderGroup(folderEntry, matching));
    }

    // 3. Other sessions whose folder is not in saved_folders (grouped with 1-click Pin)
    const otherFolders = [];
    for (const [k, items] of sessionsByFolder.entries()) {
      if (!savedKeySet.has(k)) {
        otherFolders.push({ key: k, path: items[0].folder, items });
      }
    }
    otherFolders.sort((a, b) => {
      const ta = a.items.length > 0 ? sessionActivityTs(a.items[0]) : 0;
      const tb = b.items.length > 0 ? sessionActivityTs(b.items[0]) : 0;
      if (ta !== tb) return tb - ta;
      return String(a.path || "").localeCompare(String(b.path || ""));
    });

    if (otherFolders.length > 0) {
      const otherSection = document.createElement("section");
      otherSection.className = "session-group other-sessions-group";
      otherSection.dataset.group = "other";

      const head = document.createElement("div");
      head.className = "group-header";
      const titleSpan = document.createElement("span");
      titleSpan.textContent = "Other sessions";
      const countSpan = document.createElement("span");
      countSpan.className = "group-count";
      countSpan.textContent = String(
        otherFolders.reduce((acc, g) => acc + g.items.length, 0)
      );
      head.appendChild(titleSpan);
      head.appendChild(countSpan);
      otherSection.appendChild(head);

      for (const fg of otherFolders) {
        const isCollapsed = isFolderCollapsed(fg.key);
        const visibleItems = isCollapsed ? fg.items.filter(isActiveSession) : fg.items;
        const hiddenItems = isCollapsed ? fg.items.filter((s) => !isActiveSession(s)) : [];
        const hiddenCount = hiddenItems.length;
        const hasExposedCollapsed = isCollapsed && visibleItems.length > 0;
        const waitingCount = hiddenItems.filter((s) => s.state === "waiting").length;
        const workingCount = hiddenItems.filter(
          (s) => s.state === "working" || s.state === "starting"
        ).length;

        const fgWrap = document.createElement("div");
        fgWrap.className =
          "other-folder-group" +
          (isCollapsed ? " collapsed" : "") +
          (hasExposedCollapsed ? " has-exposed-sessions" : "");
        fgWrap.dataset.folderKey = fg.key;

        fgWrap.addEventListener("dragenter", (e) => {
          if (isBacklogItemDrag(e.dataTransfer)) {
            e.preventDefault();
            showBacklogDropHighlight(fgWrap, fg.path, e.shiftKey);
          }
        });

        fgWrap.addEventListener("dragover", (e) => {
          if (isBacklogItemDrag(e.dataTransfer)) {
            e.preventDefault();
            if (e.dataTransfer) e.dataTransfer.dropEffect = e.shiftKey ? "move" : "copy";
            showBacklogDropHighlight(fgWrap, fg.path, e.shiftKey);
          }
        });

        fgWrap.addEventListener("dragleave", (e) => {
          if (!fgWrap.contains(e.relatedTarget)) {
            clearBacklogDropHighlight(fgWrap);
          }
        });

        fgWrap.addEventListener("drop", (e) => {
          if (isBacklogItemDrag(e.dataTransfer)) {
            handleBacklogDropOnFolder(e, fg.path);
          }
        });

        const subHead = document.createElement("div");
        subHead.className = "other-folder-head";
        subHead.title = fg.path;

        const toggleBtn = document.createElement("button");
        toggleBtn.type = "button";
        toggleBtn.className = "folder-toggle-btn other-folder-toggle-btn";
        toggleBtn.setAttribute("aria-expanded", String(!isCollapsed));
        toggleBtn.title = formatFolderToggleTitle(
          fg.path,
          isCollapsed,
          visibleItems.length,
          hiddenCount
        );
        toggleBtn.addEventListener("click", () => toggleFolderCollapsed(fg.key));

        const chev = document.createElement("span");
        chev.className = "folder-chevron";
        chev.setAttribute("aria-hidden", "true");
        chev.textContent = isCollapsed ? "▸" : "▾";
        toggleBtn.appendChild(chev);

        const subName = document.createElement("span");
        subName.className = "other-folder-name";
        subName.textContent = folderName(fg.path);
        toggleBtn.appendChild(subName);
        subHead.appendChild(toggleBtn);

        const subActions = document.createElement("div");
        subActions.className = "folder-header-actions";

        if (isCollapsed && waitingCount > 0) {
          const alertDot = document.createElement("span");
          alertDot.className = "folder-rollup-waiting";
          alertDot.textContent = "!";
          alertDot.title = `${waitingCount} session${waitingCount === 1 ? "" : "s"} need you`;
          subActions.appendChild(alertDot);
        }
        if (isCollapsed && workingCount > 0) {
          const workDot = document.createElement("span");
          workDot.className = "folder-rollup-working";
          workDot.title = `${workingCount} working`;
          subActions.appendChild(workDot);
        }
        if (isCollapsed && hiddenCount > 0) {
          subActions.appendChild(
            buildHiddenCountButton(hiddenCount, hasExposedCollapsed, () =>
              toggleFolderCollapsed(fg.key)
            )
          );
        }

        const pinBtn = document.createElement("button");
        pinBtn.type = "button";
        pinBtn.className = "btn-pin-folder";
        pinBtn.textContent = "Pin";
        pinBtn.title = `Pin ${fg.path} to Saved Folders`;
        pinBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          addSavedFolder(fg.path);
        });
        subActions.appendChild(pinBtn);

        const plusBtn = document.createElement("button");
        plusBtn.type = "button";
        plusBtn.className = "folder-action-btn folder-add-btn";
        plusBtn.textContent = "+";
        plusBtn.title = `New chat in ${folderName(fg.path)}`;
        plusBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          actions.openDraftInFolder(fg.path);
        });
        subActions.appendChild(plusBtn);

        const otherMenuBtn = document.createElement("button");
        otherMenuBtn.type = "button";
        otherMenuBtn.className = "folder-action-btn folder-menu-btn";
        otherMenuBtn.textContent = "⋮";
        otherMenuBtn.title = "Folder menu";
        otherMenuBtn.setAttribute("aria-label", "Folder menu");
        otherMenuBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          const rect = otherMenuBtn.getBoundingClientRect();
          openFolderMenu({ path: fg.path, collapsed: isCollapsed }, rect.right + 4, rect.top, {
            isSaved: false,
            sessions: fg.items,
          });
        });
        subActions.appendChild(otherMenuBtn);

        subHead.appendChild(subActions);
        fgWrap.appendChild(subHead);

        if (!isCollapsed || visibleItems.length > 0) {
          const body = document.createElement("div");
          body.className = "folder-sessions" + (isCollapsed ? " folder-sessions--collapsed" : "");
          for (const s of visibleItems) {
            appendSession(body, s);
          }
          fgWrap.appendChild(body);
        }

        otherSection.appendChild(fgWrap);
      }

      listEl.appendChild(otherSection);
    }
  }

  /* ---- Collapsible draggable Agents shelf ---- */
  function toggleAgentsShelf() {
    agentsShelfCollapsed = !agentsShelfCollapsed;
    try {
      localStorage.setItem(AGENTS_SHELF_COLLAPSED_KEY, agentsShelfCollapsed ? "1" : "0");
    } catch (_) {}
    lastShelfSig = "";
    renderAgentsShelf();
  }

  function launchFromShelf(bp) {
    if (!actions || typeof actions.openBlueprintLaunch !== "function") return;
    const paneIdx = store.focusedPane;
    const focusedPane = store.panes[paneIdx];
    const isLive = Boolean(focusedPane?.session);
    const folder = isLive
      ? store.sessions.get(focusedPane.session)?.folder || ""
      : focusedPane?.draft?.folder || store.blueprintFolder || store.lastFolder || "";
    const parentSessionId = isLive ? focusedPane.session : null;
    const placement = isLive && store.panes.length < 4 ? "split" : "current";
    actions.openBlueprintLaunch(bp, {
      folder,
      parentSessionId,
      targetPaneIndex: paneIdx,
      placement,
    });
  }

  function renderAgentsShelf() {
    if (!agentsShelfEl) return;
    const bps = Array.isArray(store.blueprints) ? store.blueprints : [];
    const repoFolder = store.blueprintFolder || "";
    const sig = JSON.stringify({
      collapsed: agentsShelfCollapsed,
      repoFolder,
      bps: bps.map((b) => [
        b.id,
        b.display_title || b.name,
        b.source,
        b.tagline || "",
        b.avatar?.kind,
        b.avatar?.value,
        b.avatar?.color,
      ]),
    });
    if (sig === lastShelfSig) return;
    lastShelfSig = sig;

    agentsShelfEl.textContent = "";
    agentsShelfEl.classList.toggle("collapsed", agentsShelfCollapsed);

    const head = document.createElement("div");
    head.className = "agents-shelf-header";

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "agents-shelf-toggle";
    toggleBtn.setAttribute("aria-expanded", String(!agentsShelfCollapsed));
    toggleBtn.title = agentsShelfCollapsed
      ? "Expand draggable Agents shelf"
      : "Collapse draggable Agents shelf";
    toggleBtn.addEventListener("click", toggleAgentsShelf);

    const chev = document.createElement("span");
    chev.className = "folder-chevron";
    chev.setAttribute("aria-hidden", "true");
    chev.textContent = agentsShelfCollapsed ? "▸" : "▾";
    toggleBtn.appendChild(chev);

    const title = document.createElement("span");
    title.className = "agents-shelf-title";
    title.textContent = "Agents";
    toggleBtn.appendChild(title);

    const count = document.createElement("span");
    count.className = "group-count";
    count.textContent = String(bps.length);
    toggleBtn.appendChild(count);

    const repoCount = bps.filter((b) => b.source === "repo").length;
    if (repoCount > 0 && repoFolder) {
      const repoHint = document.createElement("span");
      repoHint.className = "agents-shelf-repo-pill";
      repoHint.textContent = `+${repoCount} repo`;
      repoHint.title = `${repoCount} repo agent${repoCount === 1 ? "" : "s"} from ${repoFolder}`;
      toggleBtn.appendChild(repoHint);
    }

    head.appendChild(toggleBtn);

    const libBtn = document.createElement("button");
    libBtn.type = "button";
    libBtn.className = "folder-action-btn agents-shelf-add-btn";
    libBtn.textContent = "+";
    libBtn.title = "Open Blueprints Library";
    libBtn.setAttribute("aria-label", "Open Blueprints Library");
    libBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      if (actions && typeof actions.openBlueprintsView === "function") {
        actions.openBlueprintsView();
      }
    });
    head.appendChild(libBtn);
    agentsShelfEl.appendChild(head);

    if (agentsShelfCollapsed) return;

    const body = document.createElement("div");
    body.className = "agents-shelf-body";

    if (bps.length === 0) {
      const empty = document.createElement("div");
      empty.className = "agents-shelf-empty";
      empty.textContent = "No blueprints available";
      body.appendChild(empty);
    } else {
      const hint = document.createElement("div");
      hint.className = "agents-shelf-hint";
      hint.textContent = "Drag onto any pane or click to launch";
      body.appendChild(hint);

      const chipsWrap = document.createElement("div");
      chipsWrap.className = "agents-shelf-chips";

      for (const bp of bps) {
        const chip = document.createElement("div");
        chip.className = `agent-chip agent-chip--${bp.source || "library"}`;
        chip.dataset.blueprintId = bp.id;
        chip.draggable = true;
        chip.tabIndex = 0;
        chip.setAttribute("role", "button");
        const labelText = bp.display_title || bp.name;
        chip.title = `${labelText}${bp.tagline ? ` — ${bp.tagline}` : ""} (drag onto a pane or click to launch)`;

        chip.appendChild(renderAvatar(bp.avatar, { size: "xs" }));

        const lbl = document.createElement("span");
        lbl.className = "agent-chip-label";
        lbl.textContent = labelText;
        chip.appendChild(lbl);

        if (bp.source === "repo") {
          const tag = document.createElement("span");
          tag.className = "agent-chip-tag";
          tag.textContent = "Repo";
          chip.appendChild(tag);
        }

        chip.addEventListener("dragstart", (e) => {
          chip.classList.add("dragging");
          setDraggingBlueprint(bp);
          e.dataTransfer.effectAllowed = "copy";
          e.dataTransfer.setData("application/x-bridge-blueprint", bp.id);
          e.dataTransfer.setData("text/plain", labelText);
        });

        chip.addEventListener("dragend", () => {
          chip.classList.remove("dragging");
          setDraggingBlueprint(null);
        });

        chip.addEventListener("click", () => {
          launchFromShelf(bp);
        });

        chip.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            launchFromShelf(bp);
          }
        });

        chipsWrap.appendChild(chip);
      }

      body.appendChild(chipsWrap);
    }

    agentsShelfEl.appendChild(body);
  }

  /* ---- Fallback New Session Modal (kept available if explicitly invoked) ---- */
  function setModalError(msg) {
    if (!errorEl) return;
    if (!msg) {
      errorEl.hidden = true;
      errorEl.textContent = "";
    } else {
      errorEl.hidden = false;
      errorEl.textContent = msg;
    }
  }

  function renderModalOptions(harness) {
    if (!optionsWrap) return;
    optionsWrap.textContent = "";
    const info = store.harnesses[harness];
    if (!info) return;

    if (probingHarnesses.has(harness)) {
      const loading = document.createElement("div");
      loading.className = "modal-unavailable";
      loading.textContent = `Loading options for ${harness}…`;
      optionsWrap.appendChild(loading);
      return;
    }

    const opts = info.options;
    if (!Array.isArray(opts) || opts.length === 0) {
      const hint = document.createElement("div");
      hint.className = "modal-unavailable";
      hint.textContent = "No cached options yet. Click Refresh options to probe.";
      optionsWrap.appendChild(hint);
      return;
    }

    const selectsByName = new Map();
    const optsByName = new Map();

    function populateSelectChoices(sel, choices, preferredValues) {
      sel.textContent = "";
      const list = Array.isArray(choices) ? choices : [];
      const values = new Set(list.map((c) => String(c.value)));
      let picked = null;
      for (const pref of preferredValues) {
        if (pref != null && values.has(String(pref))) {
          picked = String(pref);
          break;
        }
      }
      if (picked == null && list.length > 0) {
        picked = String(list[0].value);
      }
      for (const c of list) {
        const o = document.createElement("option");
        o.value = String(c.value);
        o.textContent = String(c.label || c.value);
        if (String(c.value) === picked) o.selected = true;
        sel.appendChild(o);
      }
    }

    function syncDependentOptions() {
      const modelSel = selectsByName.get("model");
      const selectedModel = modelSel ? modelSel.value : "";
      for (const [name, opt] of optsByName.entries()) {
        if (!opt.choices_by_model || typeof opt.choices_by_model !== "object") continue;
        const sel = selectsByName.get(name);
        if (!sel) continue;
        const perModel = selectedModel ? opt.choices_by_model[selectedModel] : null;
        const nextChoices =
          Array.isArray(perModel) && perModel.length > 0 ? perModel : opt.choices;
        const prev = sel.value || null;
        populateSelectChoices(sel, nextChoices, [prev, opt.value, "high", "medium"]);
      }
    }

    for (const opt of opts) {
      const row = document.createElement("div");
      row.className = "form-row";

      const lbl = document.createElement("label");
      const id = `ns-opt-${opt.name}`;
      lbl.htmlFor = id;
      lbl.textContent = opt.label || opt.name;
      row.appendChild(lbl);

      const sel = document.createElement("select");
      sel.id = id;
      sel.dataset.optName = opt.name;
      populateSelectChoices(sel, opt.choices, [opt.value]);
      selectsByName.set(opt.name, sel);
      optsByName.set(opt.name, opt);
      row.appendChild(sel);
      optionsWrap.appendChild(row);
    }

    const modelSel = selectsByName.get("model");
    if (modelSel) {
      modelSel.addEventListener("change", syncDependentOptions);
    }
    syncDependentOptions();
  }

  function needsOptionsProbe(harness) {
    const info = store.harnesses[harness];
    if (!info) return false;
    if (info.options == null) return true;
    if (harness === "agy" || harness === "claude" || harness === "opencode" || harness === "codex" || harness === "vibe") {
      const effort = Array.isArray(info.options)
        ? info.options.find((o) => o.name === "effort")
        : null;
      if (effort && !effort.choices_by_model) return true;
    }
    return false;
  }

  async function probeHarness(harness) {
    if (!harness || !store.harnesses[harness]) return;
    if (probingHarnesses.has(harness)) return;
    probingHarnesses.add(harness);
    if (btnRefresh) btnRefresh.disabled = true;
    setModalError("");
    renderModalOptions(harness);
    try {
      const res = await actions.probeHarness(harness);
      setHarnessOptions(harness, res.options || []);
    } catch (err) {
      setModalError(`Could not refresh options: ${err.message}`);
    } finally {
      probingHarnesses.delete(harness);
      const cur = harnessSelect ? harnessSelect.value : "";
      if (btnRefresh) {
        btnRefresh.disabled = !cur || !store.harnesses[cur] || probingHarnesses.has(cur);
      }
      if (modal && !modal.hidden && cur === harness) {
        renderModalOptions(harness);
      }
    }
  }

  function populateHarnesses() {
    if (!harnessSelect) return;
    const prev = harnessSelect.value;
    harnessSelect.textContent = "";
    const availableNames = Object.keys(store.harnesses || {});
    const unavailEntries = Object.entries(store.unavailable || {});

    for (const name of availableNames) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.textContent = HARNESS_LABELS[name] || name;
      harnessSelect.appendChild(opt);
    }
    for (const [name, reason] of unavailEntries) {
      const opt = document.createElement("option");
      opt.value = name;
      opt.disabled = true;
      opt.textContent = `${HARNESS_LABELS[name] || name} (unavailable)`;
      opt.title = String(reason || "Unavailable");
      harnessSelect.appendChild(opt);
    }

    if (unavailEl) {
      if (unavailEntries.length > 0) {
        unavailEl.hidden = false;
        unavailEl.textContent = unavailEntries
          .map(([n, r]) => `${n}: ${r}`)
          .join(" · ");
      } else {
        unavailEl.hidden = true;
        unavailEl.textContent = "";
      }
    }

    if (prev && store.harnesses[prev]) {
      harnessSelect.value = prev;
    } else if (store.harnesses[store.defaultHarness]) {
      harnessSelect.value = store.defaultHarness;
    } else if (availableNames.length > 0) {
      harnessSelect.value = availableNames[0];
    }

    if (btnCreate) btnCreate.disabled = availableNames.length === 0;
    if (btnRefresh) {
      btnRefresh.disabled = availableNames.length === 0 || probingHarnesses.has(harnessSelect.value);
    }
  }

  function updateBrowseButton() {
    if (!btnBrowse) return;
    const hasNative = Boolean(window.pywebview && window.pywebview.api && window.pywebview.api.pick_folder);
    btnBrowse.disabled = !hasNative;
    btnBrowse.title = hasNative
      ? "Choose folder"
      : "Folder picker is available in the desktop window; type or paste a path here";
  }

  async function openModal() {
    if (!modal) return;
    setModalError("");
    if (Object.keys(store.harnesses).length === 0) {
      try {
        await actions.refreshHarnesses();
      } catch (err) {
        setModalError(`Could not load harnesses: ${err.message}`);
      }
    }
    folderInput.value = store.lastFolder || ".";
    populateHarnesses();
    updateBrowseButton();
    modal.hidden = false;

    const chosen = harnessSelect.value;
    renderModalOptions(chosen);
    if (chosen && needsOptionsProbe(chosen)) {
      probeHarness(chosen);
    }
    folderInput.focus();
    folderInput.select();
  }

  function closeModal() {
    if (!modal) return;
    modal.hidden = true;
    setModalError("");
  }

  if (btnNew) {
    btnNew.addEventListener("click", () => {
      const saved = getSavedFolders();
      const defaultFolder = store.lastFolder || (saved.length > 0 ? saved[0].path : "");
      actions.openDraftInFolder(defaultFolder);
    });
  }
  if (btnClose) btnClose.addEventListener("click", () => closeModal());
  if (btnCancel) btnCancel.addEventListener("click", () => closeModal());
  if (modal) {
    modal.addEventListener("click", (e) => {
      if (e.target === modal) closeModal();
    });
  }

  window.addEventListener("pywebviewready", updateBrowseButton);

  if (btnBrowse) {
    btnBrowse.addEventListener("click", async () => {
      if (window.pywebview?.api?.pick_folder) {
        try {
          const picked = await window.pywebview.api.pick_folder();
          if (picked) folderInput.value = picked;
        } catch (err) {
          showToast(`Folder dialog failed: ${err.message}`, "error");
        }
      }
    });
  }

  if (harnessSelect) {
    harnessSelect.addEventListener("change", () => {
      const h = harnessSelect.value;
      setModalError("");
      if (btnRefresh) btnRefresh.disabled = !h || !store.harnesses[h] || probingHarnesses.has(h);
      renderModalOptions(h);
      if (h && needsOptionsProbe(h)) {
        probeHarness(h);
      }
    });
  }

  if (btnRefresh) {
    btnRefresh.addEventListener("click", () => {
      const h = harnessSelect.value;
      if (h) probeHarness(h);
    });
  }

  if (btnCreate) {
    btnCreate.addEventListener("click", async () => {
      const folder = folderInput.value.trim();
      const harness = harnessSelect.value;
      if (!folder) {
        setModalError("Enter a folder path.");
        folderInput.focus();
        return;
      }
      if (!harness || !store.harnesses[harness]) {
        setModalError("Choose an available harness.");
        return;
      }
      const options = {};
      optionsWrap.querySelectorAll("select[data-opt-name]").forEach((sel) => {
        options[sel.dataset.optName] = sel.value;
      });

      btnCreate.disabled = true;
      setModalError("");
      try {
        saveLastFolder(folder);
        await actions.createSession(folder, harness, options);
        closeModal();
      } catch (err) {
        setModalError(err.message || "Could not start session.");
      } finally {
        btnCreate.disabled = false;
      }
    });
  }

  if (folderInput) {
    folderInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        btnCreate.click();
      }
    });
  }

  function render() {
    renderList();
    renderAgentsShelf();
  }

  return {
    render,
    openNewSessionModal: openModal,
    startRename,
  };
}
