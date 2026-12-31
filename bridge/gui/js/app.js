// Application bootstrap: wires WebSocket, store, theme, sessions sidebar, and panes.

import { connect } from "./ws.js";
import {
  store,
  subscribe,
  applyRecord,
  ensureLog,
  resetLog,
  setActivity,
  setSessions,
  setHarnesses,
  setHarnessOptions,
  setHarnessReady,
  setSettings,
  setBlueprints,
  setBacklog,
  selectBacklogItem,
  saveBacklogLastLaunch,
  folderName,
  setTheme,
  setView,
  setConnected,
  setFocusedPane,
  setPaneSession,
  openDraftInFolder,
  getFocusedPaneFolder,
  normalizeFolderKey,
  saveLastFolder,
  applySidebarDomState,
  setSidebarWidth,
  resetSidebarWidth,
  toggleSidebarCollapsed,
  SIDEBAR_MIN_WIDTH,
  SIDEBAR_MAX_WIDTH,
  toggleZoomPane,
  splitPane,
  closePane,
  showToast,
} from "./store.js";
import { initSessions } from "./sessions.js";
import { initPanes, registerPaneSlots } from "./panes.js";
import { mountChat } from "./chat.js";
import { mountComposer, mountDraftComposer } from "./composer.js";
import { remember, startRemembering } from "./kept.js";
import { watchTyping, wouldLose } from "./losable.js";
import { leftovers, newChatKey, startUnsent, takeLeftover, unsentElsewhere, unsentText, windowId } from "./unsent.js";
import { mountHeader, mountDraftHeader } from "./header.js";
import { initUsage } from "./usage.js";
import { initDeck } from "./deck.js";
import { initComputers, todayByComputer } from "./computers.js";
import { initSettings } from "./settings.js";
import { initBacklog } from "./backlog.js";
import { initTaskSettings } from "./tasks.js";
import { initBlueprints } from "./blueprints.js";
import { initHandoff } from "./handoff.js";
import { configureMarkdownLinks } from "./markdown.js";
import { createRenderScheduler, isStreamedRecord } from "./render_scheduler.js";
import { handleRequestCardShortcut } from "./cards.js";
import { fitWords } from "./system.js";

fitWords();

registerPaneSlots({
  header: mountHeader,
  draftHeader: mountDraftHeader,
  chat: mountChat,
  composer: mountComposer,
  draftComposer: mountDraftComposer,
});

const WENT_ON_TOLD_KEY = "bridge.wentOnTold";

const subscribedSessions = new Set();

function activePaneSessionSet() {
  const s = new Set();
  for (const p of store.panes) {
    if (p.session) s.add(p.session);
  }
  return s;
}

export async function boot() {
  const themeSelect = document.getElementById("theme-select");
  const connBanner = document.getElementById("conn-banner");
  const wentOnNote = document.getElementById("went-on-note");
  const workspaceView = document.getElementById("workspace-view");
  const backlogView = document.getElementById("backlog-view");
  const deckView = document.getElementById("deck-view");
  const btnNavDeck = document.getElementById("btn-nav-deck");
  const sidebarDeckMeta = document.getElementById("sidebar-deck-meta");
  const blueprintsView = document.getElementById("blueprints-view");
  const usageView = document.getElementById("usage-view");
  const btnNavBacklog = document.getElementById("btn-nav-backlog");
  const sidebarBacklogMeta = document.getElementById("sidebar-backlog-meta");
  const btnNavBlueprints = document.getElementById("btn-nav-blueprints");
  const sidebarBlueprintsMeta = document.getElementById("sidebar-blueprints-meta");
  const btnNavUsage = document.getElementById("btn-nav-usage");
  const sidebarUsageMeta = document.getElementById("sidebar-usage-meta");
  const appEl = document.getElementById("app");
  const sidebarEl = document.getElementById("sidebar");
  const sidebarSplitter = document.getElementById("sidebar-splitter");
  const btnSidebarCollapse = document.getElementById("btn-sidebar-collapse");
  const btnSidebarExpand = document.getElementById("btn-sidebar-expand");
  const sidebarReopenAlert = document.getElementById("sidebar-reopen-alert");
  const sidebarReopenWorking = document.getElementById("sidebar-reopen-working");

  // Apply persisted theme & sidebar state immediately
  setTheme(store.theme);
  applySidebarDomState();
  themeSelect.value = store.theme;
  themeSelect.addEventListener("change", () => {
    setTheme(themeSelect.value);
  });

  if (btnSidebarCollapse) {
    btnSidebarCollapse.addEventListener("click", () => {
      toggleSidebarCollapsed();
    });
  }
  if (btnSidebarExpand) {
    btnSidebarExpand.addEventListener("click", () => {
      toggleSidebarCollapsed();
    });
  }
  if (sidebarSplitter) {
    sidebarSplitter.addEventListener("mousedown", (e) => {
      if (store.sidebar.collapsed) return;
      e.preventDefault();
      sidebarSplitter.classList.add("dragging");
      document.body.classList.add("sidebar-resizing");

      const onMove = (ev) => {
        const leftEdge = appEl ? appEl.getBoundingClientRect().left : 0;
        const maxAllowed = Math.min(
          SIDEBAR_MAX_WIDTH,
          Math.max(SIDEBAR_MIN_WIDTH, Math.floor(window.innerWidth * 0.45))
        );
        const rawW = ev.clientX - leftEdge;
        const clamped = Math.max(SIDEBAR_MIN_WIDTH, Math.min(maxAllowed, rawW));
        setSidebarWidth(clamped, { silent: true });
      };

      const onUp = () => {
        sidebarSplitter.classList.remove("dragging");
        document.body.classList.remove("sidebar-resizing");
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", onUp);
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("blur", onUp);
    });

    sidebarSplitter.addEventListener("dblclick", (e) => {
      e.preventDefault();
      resetSidebarWidth();
    });

    sidebarSplitter.addEventListener("keydown", (e) => {
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        setSidebarWidth(store.sidebar.width - 16);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setSidebarWidth(store.sidebar.width + 16);
      } else if (e.key === "Home") {
        e.preventDefault();
        resetSidebarWidth();
      }
    });
  }

  let ws = null;
  let sessionsCtrl = null;
  let panesCtrl = null;
  let backlogCtrl = null;
  let blueprintsCtrl = null;
  let handoffCtrl = null;
  let usageCtrl = null;
  let deckCtrl = null;
  let settingsCtrl = null;
  let computersCtrl = null;
  let streamedUpdate = false; // true while a streamed record is being applied
  let closing = null; // "quit" or "restart", once Bridge has said that it goes
  let lastSyncedBpFolderKey = null;

  function syncSidebarChrome() {
    applySidebarDomState();
    const collapsed = Boolean(store.sidebar?.collapsed);
    if (sidebarEl) sidebarEl.classList.toggle("collapsed", collapsed);
    if (sidebarSplitter) sidebarSplitter.hidden = collapsed;
    if (btnSidebarExpand) {
      btnSidebarExpand.hidden = !collapsed;
      if (collapsed) {
        let waitingCount = 0;
        let workingCount = 0;
        for (const s of store.sessions.values()) {
          if (s.state === "waiting") waitingCount++;
          else if (s.state === "working" || s.state === "starting") workingCount++;
        }
        btnSidebarExpand.dataset.hasNeeds = waitingCount > 0 ? "true" : "false";
        if (sidebarReopenAlert) {
          sidebarReopenAlert.hidden = waitingCount === 0;
          sidebarReopenAlert.textContent = waitingCount > 1 ? `!${waitingCount}` : "!";
        }
        if (sidebarReopenWorking) {
          sidebarReopenWorking.hidden = workingCount === 0;
        }
        const tipParts = ["Expand sidebar (Ctrl+B)"];
        if (waitingCount > 0) tipParts.push(`${waitingCount} need you`);
        if (workingCount > 0) tipParts.push(`${workingCount} working`);
        btnSidebarExpand.title = tipParts.join(" · ");
      }
    }
  }

  function renderAll() {
    syncSidebarChrome();
    connBanner.hidden = store.connected && !closing;
    if (closing) connBanner.textContent = closing === "restart" ? "Bridge is restarting." : "Bridge has quit.";
    connBanner.classList.toggle("calm", Boolean(closing));
    themeSelect.value = store.theme;
    workspaceView.hidden = store.view !== "workspace";
    if (backlogView) backlogView.hidden = store.view !== "backlog";
    if (blueprintsView) blueprintsView.hidden = store.view !== "blueprints";
    usageView.hidden = store.view !== "usage";
    deckView.hidden = store.view !== "deck";
    btnNavDeck.classList.toggle("active", store.view === "deck");
    let atWork = 0;
    for (const s of store.sessions.values()) if (["working", "waiting", "starting"].includes(s.state)) atWork += 1;
    sidebarDeckMeta.textContent = atWork === 0 ? "" : `${atWork} at work`;
    if (deckCtrl) store.view === "deck" ? deckCtrl.show() : deckCtrl.hide();
    if (btnNavBacklog) btnNavBacklog.classList.toggle("active", store.view === "backlog");
    if (btnNavBlueprints) btnNavBlueprints.classList.toggle("active", store.view === "blueprints");
    btnNavUsage.classList.toggle("active", store.view === "usage");
    if (sidebarBacklogMeta) {
      sidebarBacklogMeta.textContent = String(store.backlogCounts?.open_tasks ?? 0);
    }
    if (sidebarBlueprintsMeta) {
      sidebarBlueprintsMeta.textContent = String((store.blueprints || []).length);
    }
    sidebarUsageMeta.textContent = store.todaySpendLabel;
    btnNavUsage.title = todayByComputer(store.usageSummary);
    usageCtrl?.renderLimits?.();
    if (computersCtrl) computersCtrl.render();
    if (sessionsCtrl) sessionsCtrl.render();
    if (panesCtrl) panesCtrl.render();
    if (backlogCtrl) backlogCtrl.render();
    if (blueprintsCtrl) blueprintsCtrl.render();

    if (store.view === "workspace" && store.connected && lastSyncedBpFolderKey !== null) {
      const wsFolder = getFocusedPaneFolder() || store.lastFolder || "";
      const wsKey = normalizeFolderKey(wsFolder);
      if (wsKey !== lastSyncedBpFolderKey) {
        lastSyncedBpFolderKey = wsKey;
        actions.loadBlueprints(wsFolder).catch(() => {});
      }
    }
  }

  const renders = createRenderScheduler(renderAll);

  function scheduleRender() {
    renders.schedule({ streamed: streamedUpdate });
  }

  function focusComposerNow(paneIndex) {
    if (renders.pending()) renders.flush();
    if (panesCtrl) panesCtrl.focusComposerIn(paneIndex);
  }

  function setComposerTextNow(paneIndex, text) {
    if (renders.pending()) renders.flush();
    if (panesCtrl) panesCtrl.setComposerTextIn(paneIndex, text);
  }

  async function ensureSubscribed(sessionId, forceFromSeq = null) {
    if (!sessionId || !ws) return;
    const log = ensureLog(sessionId);
    const fromSeq = forceFromSeq != null ? forceFromSeq : log.lastSeq + 1;
    if (subscribedSessions.has(sessionId) && forceFromSeq == null) return;
    subscribedSessions.add(sessionId);
    try {
      await ws.call("subscribe", { session: sessionId, from_seq: fromSeq });
    } catch (err) {
      subscribedSessions.delete(sessionId);
      showToast(`Subscribe failed: ${err.message}`, "error");
    }
  }

  async function syncSubscriptions() {
    if (!ws) return;
    const wanted = activePaneSessionSet();
    for (const sid of Array.from(subscribedSessions)) {
      if (!wanted.has(sid)) {
        subscribedSessions.delete(sid);
        ws.call("unsubscribe", { session: sid }).catch(() => {});
      }
    }
    for (const sid of wanted) {
      if (!subscribedSessions.has(sid)) {
        ensureSubscribed(sid);
      }
    }
  }

  function markSeenIfNeeded(sessionId) {
    if (!sessionId || !ws) return;
    const summary = store.sessions.get(sessionId);
    if (summary && summary.unseen_done) {
      ws.call("seen", { session: sessionId }).catch(() => {});
    }
  }

  function flushBacklogIfActive() {
    if (store.view === "backlog" && backlogCtrl && typeof backlogCtrl.flushPendingSave === "function") {
      backlogCtrl.flushPendingSave();
    }
  }

  /** Open a chat that has just been made beside the others, or in the pane that `placementOpts` names. The number of its pane. */
  async function showNewChat(sid, placementOpts = {}) {
    const listRes = await ws.call("list");
    setSessions(listRes.sessions);
    const placement = placementOpts.placement || "split";
    let targetPane;
    if (placement === "split" && store.panes.length < 4) {
      splitPane(sid);
      targetPane = store.focusedPane;
    } else {
      targetPane =
        typeof placementOpts.targetPaneIndex === "number"
          ? Math.max(0, Math.min(store.panes.length - 1, placementOpts.targetPaneIndex))
          : store.focusedPane;
      setPaneSession(targetPane, sid);
    }
    await ensureSubscribed(sid, 1);
    syncSubscriptions();
    return targetPane;
  }

  const actions = {
    get ws() {
      return ws;
    },
    async refreshHarnesses() {
      const info = await ws.call("harnesses");
      setHarnesses(info);
    },
    async loadSettings() {
      const res = await ws.call("get_settings");
      if (res && res.settings) setSettings(res.settings);
      return store.settings;
    },
    async saveSettings(patch) {
      const res = await ws.call("save_settings", { patch });
      if (res && res.settings) setSettings(res.settings);
      if (patch && "monthly_spend_cap" in patch) {
        scheduleUsageSummaryRefresh();
      }
      return store.settings;
    },
    // What a page that is loaded anew would not have any more (losable.js).
    wouldLose: () => wouldLose([document, ...panesCtrl.elements()]),
    loadUpdateState: () => ws.call("update_state").then((res) => computersCtrl.frame(res)).catch(() => {}), // an older Bridge does not know it
    async openFile(uri) {
      return await ws.call("open_file", { uri });
    },
    async renameSession(sessionId, title) {
      const res = await ws.call("rename", { session: sessionId, title });
      return res;
    },
    openDraftInFolder(folder) {
      flushBacklogIfActive();
      const idx = openDraftInFolder(folder);
      syncSubscriptions();
      focusComposerNow(idx);
      return idx;
    },
    async createAndSendFromDraft(paneIndex, draft, text, pendingAttachments) {
      if (draft.folder) saveLastFolder(draft.folder);
      const res = draft.blueprintId
        ? await ws.call("launch_blueprint", {
            blueprint_id: draft.blueprintId,
            folder: draft.folder,
            harness: draft.harness,
            options: draft.options || {},
            auto_send: false,
          })
        : await ws.call("create", {
            folder: draft.folder,
            harness: draft.harness,
            options: draft.options || {},
          });
      const sid = res.session_id;
      const incarnation = res.incarnation;
      const listRes = await ws.call("list");
      setSessions(listRes.sessions);

      const safeIdx = Math.max(0, Math.min(store.panes.length - 1, paneIndex));
      setPaneSession(safeIdx, sid);
      try {
        await ensureSubscribed(sid, 1);
        syncSubscriptions();

        const blocks = [];
        if (text) blocks.push({ type: "text", text });
        for (const att of pendingAttachments || []) {
          if (att.type === "image") {
            blocks.push({ type: "image", media_type: att.media_type, data: att.data });
          } else if (att.type === "file") {
            blocks.push({ type: "file", path: att.path });
          } else if (att.type === "pending_upload" && att.file) {
            const uploaded = await ws.upload(sid, att.file);
            blocks.push({ type: "file", path: uploaded.path });
          }
        }

        if (blocks.length > 0) {
          await ws.call("send", { session: sid, incarnation, blocks });
        }
      } catch (err) {
        err.session = sid; // it exists, whatever became of its first message
        focusComposerNow(safeIdx);
        throw err;
      }
      focusComposerNow(safeIdx);
      return res;
    },
    async probeHarness(harness) {
      return await ws.call("probe", { harness });
    },
    async loadBlueprints(folder) {
      const targetFolder = typeof folder === "string" ? folder.trim() : "";
      lastSyncedBpFolderKey = normalizeFolderKey(targetFolder);
      const params = targetFolder ? { folder: targetFolder } : {};
      const res = await ws.call("blueprints_list", params);
      setBlueprints({
        blueprints: res?.blueprints || [],
        warnings: res?.warnings || [],
        folder: targetFolder,
      });
      return res;
    },
    openBlueprintsView() {
      flushBacklogIfActive();
      setView("blueprints");
      if (blueprintsCtrl) blueprintsCtrl.refresh();
    },
    async loadBacklog() {
      const res = await ws.call("backlog_list", { include_archived: true });
      setBacklog({
        items: res?.items || [],
        counts: res?.counts,
        source: res?.source,
        offers: res?.offers,
      });
      return res;
    },
    openBacklogView(itemId = null) {
      if (itemId) selectBacklogItem(itemId);
      setView("backlog");
      actions.loadBacklog().catch(() => {});
    },
    toggleBacklogView() {
      if (store.view === "backlog") {
        actions.showWorkspace();
      } else {
        actions.openBacklogView();
      }
    },
    async openBacklogLaunch(itemId, opts = {}) {
      if (backlogCtrl && typeof backlogCtrl.flushPendingSave === "function") {
        await backlogCtrl.flushPendingSave();
      }
      const item = (store.backlogItems || []).find((it) => it && it.id === itemId);
      if (!item) {
        showToast("Backlog item not found.", "error");
        return;
      }
      const targetFolder = opts.folder !== undefined ? String(opts.folder || "") : item.folder || "";
      if (opts.preset === "promptify" && (store.blueprints || []).length === 0 && ws) {
        await actions.loadBlueprints(targetFolder).catch(() => {});
      }
      const emptyPaneIdx = store.panes.findIndex((p) => !p.session);
      const focusedHasSession = Boolean(store.panes[store.focusedPane]?.session);
      const placement =
        opts.placement ||
        (emptyPaneIdx !== -1
          ? "current"
          : focusedHasSession && store.panes.length < 4
          ? "split"
          : "current");
      const targetPaneIndex =
        typeof opts.targetPaneIndex === "number"
          ? opts.targetPaneIndex
          : emptyPaneIdx !== -1
          ? emptyPaneIdx
          : store.focusedPane;
      actions.openHandoffModal({
        backlogItem: item,
        folder: targetFolder,
        preset: opts.preset || null,
        placement,
        targetPaneIndex,
      });
    },
    async assignBacklogItemFolder(itemId, folder) {
      if (!itemId || !ws) return null;
      if (backlogCtrl && typeof backlogCtrl.flushPendingSave === "function") {
        await backlogCtrl.flushPendingSave();
      }
      const existing = (store.backlogItems || []).find((it) => it && it.id === itemId);
      const targetFolder = folder ? String(folder).trim() : null;
      try {
        const res = await ws.call("backlog_update", {
          item_id: itemId,
          patch: { folder: targetFolder },
        });
        await actions.loadBacklog();
        const label = existing?.title || res?.item?.title || "Item";
        showToast(
          targetFolder
            ? `Assigned "${label}" to ${folderName(targetFolder)}`
            : `Moved "${label}" to General`
        );
        return res?.item || null;
      } catch (err) {
        showToast(err?.message || "Could not assign backlog item folder", "error");
        return null;
      }
    },
    async launchFromBacklog(params, placementOpts = {}) {
      const itemId = String(params?.itemId || "").trim();
      const folder = String(params?.folder || "").trim();
      const harness = String(params?.harness || "").trim();
      const options =
        params?.options && typeof params.options === "object" ? { ...params.options } : {};
      const blueprintId = params?.blueprintId || null;
      const promptText = String(params?.promptText || "");
      const sendNow = Boolean(params?.sendNow);
      const role =
        params?.role === "promptify"
          ? "promptify"
          : params?.role === "review"
          ? "review"
          : "work";
      const linkFolder = Boolean(params?.linkFolder);

      if (role !== "promptify") {
        saveBacklogLastLaunch({
          harness,
          model: options.model || "",
          effort: options.effort || "",
          mode: options.mode || "",
          blueprintId: blueprintId || "",
        });
      }

      const res = await actions.handoffToFreshSession(
        {
          folder,
          harness,
          options,
          blueprintId,
          promptText,
          sendNow,
        },
        placementOpts
      );

      const sid = res?.session_id;
      if (sid && itemId && ws) {
        const linkPayload = {
          item_id: itemId,
          session_id: sid,
          role,
          mark_in_progress: role === "work",
        };
        if (linkFolder && folder) {
          linkPayload.folder = folder;
        }
        if (role !== "promptify") {
          linkPayload.defaults = {
            default_harness: harness || null,
            default_model: options.model || null,
            default_effort: options.effort || null,
            default_mode: options.mode || null,
            default_blueprint_id: blueprintId || null,
          };
        }
        try {
          await ws.call("backlog_link_session", linkPayload);
          await actions.loadBacklog();
        } catch (err) {
          showToast(
            err?.message || "Session started, but linking back to backlog failed.",
            "error"
          );
        }
      }
      return res;
    },
    openBlueprintLaunch(bp, context = {}) {
      if (blueprintsCtrl && typeof blueprintsCtrl.openLaunchModal === "function") {
        blueprintsCtrl.openLaunchModal(bp, context);
      }
    },
    openBlueprintPicker(context = {}) {
      if (blueprintsCtrl && typeof blueprintsCtrl.openQuickPicker === "function") {
        blueprintsCtrl.openQuickPicker(context);
      }
    },
    openBlueprintPickerForFolder(folder) {
      if (blueprintsCtrl && typeof blueprintsCtrl.openQuickPicker === "function") {
        const focusedHasSession = Boolean(store.panes[store.focusedPane]?.session);
        blueprintsCtrl.openQuickPicker({
          folder: folder || "",
          targetPaneIndex: store.focusedPane,
          placement: focusedHasSession && store.panes.length < 4 ? "split" : "current",
        });
      }
    },
    async getBlueprint(blueprintId, folder) {
      const params = { blueprint_id: blueprintId };
      if (folder) params.folder = folder;
      return await ws.call("blueprint_get", params);
    },
    async saveBlueprint(payload) {
      const res = await ws.call("blueprint_save", payload);
      await actions.loadBlueprints(store.blueprintFolder);
      return res;
    },
    async deleteBlueprint(name) {
      const res = await ws.call("blueprint_delete", { name });
      await actions.loadBlueprints(store.blueprintFolder);
      return res;
    },
    async importBlueprint(payload) {
      const res = await ws.call("blueprint_import", payload);
      await actions.loadBlueprints(store.blueprintFolder);
      return res;
    },
    async launchBlueprint(params, placementOpts = {}) {
      if (params?.folder) saveLastFolder(params.folder);
      const relation = params?.parent_session_id ? { relation: "blueprint" } : {};
      const res = await ws.call("launch_blueprint", { ...params, ...relation });
      focusComposerNow(await showNewChat(res.session_id, placementOpts));
      return res;
    },
    /** What a triage has offered (handoff.js has filled the sheet). The service opens the chat, links the tasks to it, puts the
     * prompt into its message box and sends it; whatever does not work of that, the text is still there. */
    async launchOffer({ offer, folder, harness, options, blueprintId, promptText, sendNow }, placementOpts = {}) {
      if (folder) saveLastFolder(folder);
      const res = await ws.call("offer_launch", { offer, folder, harness, options, blueprint_id: blueprintId, text: promptText, send: sendNow });
      focusComposerNow(await showNewChat(res.session_id, placementOpts));
      if (res.error) showToast(`The prompt was not sent: ${res.error}`, "error");
      return res;
    },
    openHandoffModal(context = {}) {
      if (handoffCtrl && typeof handoffCtrl.openHandoffModal === "function") {
        handoffCtrl.openHandoffModal(context);
      }
    },
    async handoffToFreshSession(params, placementOpts = {}) {
      const folder = String(params?.folder || "").trim();
      const harness = String(params?.harness || "").trim();
      const options =
        params?.options && typeof params.options === "object" ? { ...params.options } : {};
      const blueprintId = params?.blueprintId || null;
      const parentSessionId = params?.parentSessionId || undefined;
      const promptText = String(params?.promptText || "");
      const sendNow = Boolean(params?.sendNow);

      if (folder) saveLastFolder(folder);

      const res = blueprintId
        ? await ws.call("launch_blueprint", {
            blueprint_id: blueprintId,
            folder,
            harness,
            options,
            parent_session_id: parentSessionId,
            relation: "handoff",
            auto_send: false,
          })
        : await ws.call("create", {
            folder,
            harness,
            options,
            parent_session_id: parentSessionId,
            relation: "handoff",
          });

      const sid = res.session_id;
      const incarnation = res.incarnation;
      const targetPane = await showNewChat(sid, placementOpts);

      if (sendNow) {
        const trimmed = promptText.trim();
        if (trimmed) {
          try {
            await ws.call("send", {
              session: sid,
              incarnation,
              blocks: [{ type: "text", text: trimmed }],
            });
          } catch (err) {
            setComposerTextNow(targetPane, promptText);
            showToast(
              err?.message || "Session opened, but send failed — prompt placed in composer.",
              "error"
            );
            return res;
          }
        }
        focusComposerNow(targetPane);
      } else {
        setComposerTextNow(targetPane, promptText);
      }
      return res;
    },
    async createSession(folder, harness, options) {
      const res = await ws.call("create", { folder, harness, options });
      const sid = res.session_id;
      const listRes = await ws.call("list");
      setSessions(listRes.sessions);

      // Prefer an empty pane, else the focused pane
      let targetPane = store.panes.findIndex((p) => !p.session);
      if (targetPane === -1) targetPane = store.focusedPane;
      setPaneSession(targetPane, sid);
      await ensureSubscribed(sid, 1);
      syncSubscriptions();
      focusComposerNow(targetPane);
      return res;
    },
    async resumeSession(sessionId) {
      try {
        const log = ensureLog(sessionId);
        const seqBefore = log.lastSeq;
        await ws.call("resume", { session: sessionId });
        const listRes = await ws.call("list");
        setSessions(listRes.sessions);
        // If not currently shown in any pane, place in focused pane
        const existingPane = store.panes.findIndex((p) => p.session === sessionId);
        if (existingPane === -1) {
          setPaneSession(store.focusedPane, sessionId);
        }
        // Re-subscribe from last seen seq so new state/incarnation arrives cleanly
        const resumeFrom = Math.max(seqBefore, log.lastSeq) + 1;
        subscribedSessions.delete(sessionId);
        await ensureSubscribed(sessionId, resumeFrom);
        syncSubscriptions();
      } catch (err) {
        showToast(err.message || "Could not resume session", "error");
      }
    },
    async stopSession(sessionId) {
      try {
        await ws.call("stop", { session: sessionId });
      } catch (err) {
        showToast(err.message || "Could not stop session", "error");
      }
    },
    async deleteSession(sessionId) {
      try {
        await ws.call("delete_session", { session: sessionId });
        subscribedSessions.delete(sessionId);
        const listRes = await ws.call("list");
        setSessions(listRes.sessions);
        syncSubscriptions();
        scheduleBacklogRefresh();
      } catch (err) {
        showToast(err.message || "Could not delete session", "error");
      }
    },
    async deleteSessionsForFolder(folderPath, { removeSaved = false } = {}) {
      const targetKey = normalizeFolderKey(folderPath);
      const matching = Array.from(store.sessions.values()).filter(
        (s) => normalizeFolderKey(s.folder) === targetKey
      );
      const errors = [];
      for (const s of matching) {
        try {
          await ws.call("delete_session", { session: s.session_id });
          subscribedSessions.delete(s.session_id);
        } catch (err) {
          errors.push(err?.message || s.session_id);
        }
      }
      if (removeSaved) {
        const curSaved = Array.isArray(store.settings?.saved_folders)
          ? store.settings.saved_folders
          : [];
        const nextSaved = curSaved.filter(
          (f) => normalizeFolderKey(f.path) !== targetKey
        );
        try {
          await actions.saveSettings({ saved_folders: nextSaved });
        } catch (err) {
          errors.push(err?.message || "Could not unpin folder");
        }
      }
      try {
        const listRes = await ws.call("list");
        setSessions(listRes.sessions);
        syncSubscriptions();
        scheduleBacklogRefresh();
      } catch (_) {}
      if (errors.length > 0) {
        showToast(`Some items could not be deleted: ${errors[0]}`, "error");
      }
    },
    openSessionInFocusedPane(sessionId) {
      flushBacklogIfActive();
      // If already in a pane, focus that pane; otherwise load into the focused pane
      const already = store.panes.findIndex((p) => p.session === sessionId);
      if (already !== -1) {
        setFocusedPane(already);
      } else {
        setPaneSession(store.focusedPane, sessionId);
      }
      syncSubscriptions();
      markSeenIfNeeded(sessionId);
      focusComposerNow(store.focusedPane);
      if (panesCtrl) panesCtrl.scrollToOpenRequestIn(store.focusedPane);
    },
    openSessionInNewPane(sessionId) {
      flushBacklogIfActive();
      if (store.panes.length < 4) {
        splitPane(sessionId);
      } else {
        setPaneSession(store.focusedPane, sessionId);
      }
      syncSubscriptions();
      markSeenIfNeeded(sessionId);
    },
    assignSessionToPane(paneIndex, sessionId) {
      flushBacklogIfActive();
      setPaneSession(paneIndex, sessionId);
      syncSubscriptions();
      markSeenIfNeeded(sessionId);
    },
    focusPane(paneIndex) {
      flushBacklogIfActive();
      setFocusedPane(paneIndex);
      const sid = store.panes[store.focusedPane]?.session;
      markSeenIfNeeded(sid);
    },
    showWorkspace() {
      flushBacklogIfActive();
      setView("workspace");
      const sid = store.panes[store.focusedPane]?.session;
      markSeenIfNeeded(sid);
    },
    jumpToNextNeedsYou() {
      flushBacklogIfActive();
      const waiting = Array.from(store.sessions.values()).filter((s) => s.state === "waiting");
      if (waiting.length === 0) {
        showToast("No sessions currently need you.");
        return;
      }
      const curSid = store.panes[store.focusedPane]?.session || null;
      const curIdx = waiting.findIndex((s) => s.session_id === curSid);
      const target = waiting[(curIdx + 1) % waiting.length];
      const existingPane = store.panes.findIndex((p) => p.session === target.session_id);
      if (existingPane !== -1) {
        setFocusedPane(existingPane);
      } else {
        setPaneSession(store.focusedPane, target.session_id);
        syncSubscriptions();
      }
      if (renders.pending()) renders.flush();
      const focusedCard = panesCtrl
        ? panesCtrl.scrollToOpenRequestIn(store.focusedPane, { focusCard: true })
        : false;
      if (!focusedCard) {
        focusComposerNow(store.focusedPane);
      }
    },
    splitPane() {
      if (splitPane(null)) {
        focusComposerNow(store.focusedPane);
      }
    },
    closePane(paneIndex) {
      const changed = closePane(paneIndex);
      syncSubscriptions();
      if (changed && store.panes.length === 1 && !store.panes[0].session) {
        focusComposerNow(0);
      }
    },
    openNewSessionModal() {
      if (sessionsCtrl) sessionsCtrl.openNewSessionModal();
    },
    async refreshSessionList() {
      try {
        const res = await ws.call("list");
        setSessions(res.sessions);
      } catch (_) {}
    },
    async resubscribeSession(sessionId) {
      if (!sessionId) return;
      const log = ensureLog(sessionId);
      subscribedSessions.delete(sessionId);
      await ensureSubscribed(sessionId, log.lastSeq + 1);
    },
  };

  let usageRefreshTimer = null;
  function scheduleUsageSummaryRefresh() {
    if (!usageCtrl) return;
    clearTimeout(usageRefreshTimer);
    usageRefreshTimer = setTimeout(() => {
      usageCtrl.refreshSidebarSummary();
      if (store.view === "usage") usageCtrl.refresh();
    }, 200);
  }

  let backlogRefreshTimer = null;
  function scheduleBacklogRefresh() {
    clearTimeout(backlogRefreshTimer);
    backlogRefreshTimer = setTimeout(() => {
      actions.loadBacklog().catch(() => {});
    }, 100);
  }

  ws = connect(
    (sessionId, record) => {
      streamedUpdate = isStreamedRecord(record);
      try {
        applyRecord(sessionId, record);
      } finally {
        streamedUpdate = false;
      }
      if (record && record.kind === "usage") {
        scheduleUsageSummaryRefresh();
      }
    },
    (sessionList) => {
      // Detect any background/off-pane session finishing a turn so usage summary stays current
      let turnEnded = false;
      for (const s of sessionList || []) {
        const prev = store.sessions.get(s.session_id);
        if (prev && prev.state === "working" && s.state !== "working") {
          turnEnded = true;
          break;
        }
      }
      setSessions(sessionList);
      syncSubscriptions();
      if (turnEnded) {
        scheduleUsageSummaryRefresh();
      }
    },
    (sessionId) => {
      resetLog(sessionId);
      subscribedSessions.delete(sessionId);
      ensureSubscribed(sessionId, 1);
    },
    (sessionId, activity) => {
      streamedUpdate = true;
      try {
        setActivity(sessionId, activity);
      } finally {
        streamedUpdate = false;
      }
    },
    () => {
      scheduleBacklogRefresh();
    },
    (harness, options) => {
      setHarnessOptions(harness, options);
    },
    () => {
      scheduleUsageSummaryRefresh();
    },
    (msg) => {
      if (deckCtrl) deckCtrl.frame(msg);
    },
    unsentElsewhere,
    (msg) => {
      if (computersCtrl) computersCtrl.frame(msg);
    },
    (why) => {
      closing = why;
      renderAll();
    },
    () => {
      wentOnNote.hidden = false;
    },
    (harness, ready) => {
      setHarnessReady(harness, ready);
    }
  );

  ws.setStatusListener((connected, isReconnect) => {
    setConnected(connected);
    if (connected && isReconnect) {
      if (Object.keys(store.harnesses).length === 0) {
        actions.refreshHarnesses().catch(() => {});
      }
      scheduleUsageSummaryRefresh();
      scheduleBacklogRefresh();
      if (deckCtrl) deckCtrl.again();
      actions.loadUpdateState();
    }
  });

  configureMarkdownLinks({
    openFile: (uri) => ws.call("open_file", { uri }),
    onError: (msg) => showToast(msg, "error"),
  });

  sessionsCtrl = initSessions(actions);
  panesCtrl = initPanes(actions);
  if (backlogView) {
    backlogCtrl = initBacklog(backlogView, actions);
  }
  if (blueprintsView) {
    blueprintsCtrl = initBlueprints(blueprintsView, actions);
  }
  handoffCtrl = initHandoff(actions);
  usageCtrl = initUsage(usageView, actions);
  deckCtrl = initDeck(deckView, actions);
  computersCtrl = initComputers(actions);
  settingsCtrl = initSettings(actions, computersCtrl, initTaskSettings(actions));

  btnNavDeck.addEventListener("click", () => {
    if (store.view === "deck") {
      actions.showWorkspace();
    } else {
      flushBacklogIfActive();
      setView("deck");
    }
  });

  // Backlog view toggle
  if (btnNavBacklog) {
    btnNavBacklog.addEventListener("click", () => {
      actions.toggleBacklogView();
    });
  }

  // Blueprints view toggle
  if (btnNavBlueprints) {
    btnNavBlueprints.addEventListener("click", () => {
      if (store.view === "blueprints") {
        actions.showWorkspace();
      } else {
        actions.openBlueprintsView();
      }
    });
  }

  document.getElementById("btn-quit").addEventListener("click", () => computersCtrl.quit());
  document.getElementById("btn-went-on-ok").addEventListener("click", () => {
    wentOnNote.hidden = true;
    remember(WENT_ON_TOLD_KEY, "1"); // once ever; not before it was read, or a page that is loaded anew would lose it
  });

  // Usage view toggle
  btnNavUsage.addEventListener("click", () => {
    if (store.view === "usage") {
      actions.showWorkspace();
    } else {
      flushBacklogIfActive();
      setView("usage");
      if (usageCtrl) usageCtrl.refresh();
      if (store.settings.other_computer) ws.call("swap_usage").catch(() => {}); // it says `usage_changed` when it is done
    }
  });

  // Prevent accidental window navigation if an OS file is dropped outside a live pane
  window.addEventListener("dragover", (e) => {
    if (e.dataTransfer && e.dataTransfer.types && e.dataTransfer.types.includes("Files")) {
      e.preventDefault();
    }
  });
  window.addEventListener("drop", (e) => {
    if (e.dataTransfer && e.dataTransfer.types && e.dataTransfer.types.includes("Files")) {
      e.preventDefault();
    }
  });

  // Global keyboard shortcuts: Ctrl+J (next needs-you), Ctrl+B (sidebar), Ctrl+Shift+B (backlog),
  // Ctrl+Shift+M (focus-zoom), Ctrl+1..4 (focus pane), Alt+1..3 / bare 1..3 (focused pane request card approval)
  const newSessionModal = document.getElementById("new-session-modal");
  const settingsModal = document.getElementById("settings-modal");
  document.addEventListener("keydown", (e) => {
    if (newSessionModal && !newSessionModal.hidden) return;
    if (settingsModal && !settingsModal.hidden) return;
    if (blueprintsCtrl && blueprintsCtrl.hasOpenModal()) return;
    if (handoffCtrl && handoffCtrl.hasOpenModal()) return;
    if (backlogCtrl && typeof backlogCtrl.hasOpenModal === "function" && backlogCtrl.hasOpenModal()) return;
    if (store.view === "workspace" && panesCtrl) {
      if (handleRequestCardShortcut(e, panesCtrl.getFocusedPaneEl())) {
        return;
      }
    }
    const key = e.key.toLowerCase();
    if (e.ctrlKey && e.shiftKey && !e.altKey && !e.metaKey && key === "b") {
      e.preventDefault();
      actions.toggleBacklogView();
      return;
    }
    if (e.ctrlKey && e.shiftKey && !e.altKey && !e.metaKey && key === "m") {
      if (store.view === "workspace" && store.panes.length >= 2) {
        e.preventDefault();
        toggleZoomPane(store.focusedPane);
      }
      return;
    }
    if (!e.ctrlKey || e.shiftKey || e.altKey || e.metaKey) return;
    if (key === "j") {
      e.preventDefault();
      actions.jumpToNextNeedsYou();
    } else if (key === "b") {
      e.preventDefault();
      toggleSidebarCollapsed();
    } else if (key === "1" || key === "2" || key === "3" || key === "4") {
      const idx = Number(key) - 1;
      if (idx < store.panes.length) {
        e.preventDefault();
        actions.focusPane(idx);
        focusComposerNow(idx);
      }
    }
  });

  // Mark currently focused pane's session seen when returning focus to the window
  window.addEventListener("focus", () => {
    if (store.view === "workspace") {
      const sid = store.panes[store.focusedPane]?.session;
      markSeenIfNeeded(sid);
    }
  });

  subscribe(scheduleRender);

  // Expose minimal debug/extension hook for Tasks 12 & 13 and the test driver;
  // `boot` is added once the initial load settles.
  window.__bridge = { actions, store, deckCtrl, panesCtrl, backlogCtrl, blueprintsCtrl, handoffCtrl, computersCtrl, unsent: unsentText, wouldLose: () => actions.wouldLose(), setUsageController(c) { usageCtrl = c; } };
  watchTyping(window);

  // Texts for new chats whose box is gone, as after a new start of Bridge, which opens with one pane:
  // every one of them gets a box to be seen in, in the order they had.
  function openPanesForLeftovers() {
    const open = () => new Set(store.panes.map((p) => newChatKey(p.box)));
    const empty = () => store.panes.filter((p) => !p.session && !unsentText(newChatKey(p.box)));
    const focused = store.focusedPane;
    let missing = leftovers(open()).length - empty().length;
    if (missing > 0) {
      while (missing > 0 && splitPane(null)) missing -= 1;
      setFocusedPane(focused);
    }
    for (const p of empty()) takeLeftover(newChatKey(p.box), open());
  }

  // Initial state load
  try {
    const [harnessesInfo, listInfo, settingsInfo, unsentInfo] = await Promise.all([
      ws.call("harnesses"),
      ws.call("list"),
      ws.call("get_settings"),
      // No reason not to start, least of all for a page that is newer than its Bridge.
      ws.call("unsent", { boxes: store.panes.map((p) => p.box), window: windowId() }).catch(() => ({ texts: {} })),
    ]);
    startUnsent(unsentInfo.texts, (key, text) => ws.call("keep_unsent", { key, text }));
    startRemembering((key, text) => ws.call("keep_page", { key, text }));
    setHarnesses(harnessesInfo);
    setSessions(listInfo.sessions);
    if (settingsInfo && settingsInfo.settings) {
      setSettings(settingsInfo.settings);
    }
    openPanesForLeftovers();

    // If single empty pane and sessions exist, keep restored layout (if sessions were restored they're already assigned)
    await syncSubscriptions();
    usageCtrl.refreshSidebarSummary();
    const initialBpFolder = getFocusedPaneFolder() || store.lastFolder || "";
    lastSyncedBpFolderKey = normalizeFolderKey(initialBpFolder);
    actions.loadBlueprints(initialBpFolder).catch(() => {});
    actions.loadBacklog().catch(() => {});
    actions.loadUpdateState();
    renderAll();
    window.__bridge.boot = { ok: true };
  } catch (err) {
    // First, so a throw below cannot leave a test driver waiting out its timeout.
    window.__bridge.boot = { ok: false, error: String(err && err.message || err) };
    showToast(`Failed to connect: ${err.message}`, "error");
    renderAll();
  }
}

boot();
