// Resizable 1..4 pane workspace manager + mountPane(el, sessionId) slot host.

import {
  store,
  folderName,
  formatModelLabel,
  ensurePaneDraft,
  applyBlueprintToDraft,
  getIncarnation,
  getLayoutModeForCount,
  setLayoutMode,
  toggleZoomPane,
  setZoomedPane,
  promotePaneToMain,
  setDraggingBlueprint,
  setSplits,
  showToast,
} from "./store.js";
import { renderAvatar, resolveAvatarColor, applyBlueprintAccentVars } from "./avatar.js";

const BLUEPRINT_MIME = "application/x-bridge-blueprint";
const SESSION_MIME = "application/x-bridge-session";

function hasTransferType(dt, mime) {
  if (!dt || !dt.types) return false;
  return Array.from(dt.types).includes(mime);
}

export function buildBlueprintDropContext(paneIndex, storeRef = store) {
  const panes = Array.isArray(storeRef?.panes) ? storeRef.panes : [];
  const safeIdx = Math.max(0, Math.min(Math.max(0, panes.length - 1), Number(paneIndex) || 0));
  const pane = panes[safeIdx] || null;
  const isLiveTarget = Boolean(pane && pane.session);
  const summary = isLiveTarget && storeRef?.sessions ? storeRef.sessions.get(pane.session) : null;
  const folder = isLiveTarget
    ? String(summary?.folder || "")
    : String(pane?.draft?.folder || "");
  const parentSessionId = isLiveTarget ? pane.session : null;
  const parentTitle = isLiveTarget ? String(summary?.title || folderName(folder)) : "";
  const canSplit = panes.length < 4;
  const placement = isLiveTarget && canSplit ? "split" : "current";
  return {
    folder,
    parentSessionId,
    parentTitle,
    targetPaneIndex: safeIdx,
    placement,
    isLiveTarget,
  };
}

let workspaceCtx = null;

// Plug-in slot renderers populated by app.js.
const slotRenderers = {
  header: null,
  draftHeader: null,
  chat: null,
  composer: null,
  draftComposer: null,
};

export function registerPaneSlots(renderers) {
  if (renderers.header) slotRenderers.header = renderers.header;
  if (renderers.draftHeader) slotRenderers.draftHeader = renderers.draftHeader;
  if (renderers.chat) slotRenderers.chat = renderers.chat;
  if (renderers.composer) slotRenderers.composer = renderers.composer;
  if (renderers.draftComposer) slotRenderers.draftComposer = renderers.draftComposer;
}

/* ---- Minimal fallback slot renderers used in Task 11 before Tasks 12-13 plug in ---- */
function defaultHeaderSlot(headerEl, sessionId, getPaneIndex, ctx) {
  let lastSig = "";
  function resolveIdx() {
    return typeof getPaneIndex === "function" ? getPaneIndex() : (Number(getPaneIndex) || 0);
  }
  function update() {
    const paneIndex = resolveIdx();
    const summary = sessionId ? store.sessions.get(sessionId) : null;
    const sig = JSON.stringify([
      paneIndex,
      store.panes.length,
      summary?.state || "",
      summary?.title || "",
      summary?.folder || "",
      summary?.harness || "",
    ]);
    if (sig === lastSig) return;
    lastSig = sig;

    headerEl.textContent = "";
    const top = document.createElement("div");
    top.className = "pane-header-top";

    const idWrap = document.createElement("div");
    idWrap.className = "pane-identity";
    if (summary) {
      const pill = document.createElement("span");
      pill.className = `harness-pill ${summary.harness}`;
      pill.textContent = summary.harness;
      idWrap.appendChild(pill);

      const name = document.createElement("span");
      name.className = "pane-folder";
      name.textContent = summary.title || folderName(summary.folder);
      idWrap.appendChild(name);

      const path = document.createElement("span");
      path.className = "pane-path";
      path.textContent = summary.folder;
      path.title = summary.folder;
      idWrap.appendChild(path);
    } else {
      const name = document.createElement("span");
      name.className = "pane-folder";
      name.textContent = `Pane ${paneIndex + 1}`;
      idWrap.appendChild(name);
    }
    top.appendChild(idWrap);

    const right = document.createElement("div");
    right.className = "pane-header-right";
    if (summary) {
      const statePill = document.createElement("span");
      if (summary.state === "waiting") {
        statePill.className = "pane-alert-pill";
        statePill.textContent = "! Needs you";
      } else if (summary.state === "working" || summary.state === "starting") {
        statePill.className = "pane-working-pill";
        statePill.textContent = summary.state === "starting" ? "Starting" : "Working";
      } else if (summary.state === "failed") {
        statePill.className = "pane-failed-pill";
        statePill.textContent = "Failed";
      } else if (summary.state === "stopped") {
        statePill.className = "pane-stopped-pill";
        statePill.textContent = "Stopped";
      }
      if (statePill.className) right.appendChild(statePill);
    }

    if (store.panes.length < 4 && ctx) {
      const splitBtn = document.createElement("button");
      splitBtn.type = "button";
      splitBtn.className = "pane-win-btn";
      splitBtn.title = "Split pane";
      splitBtn.textContent = "+ Split";
      splitBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        ctx.splitPane();
      });
      right.appendChild(splitBtn);
    }

    if ((store.panes.length > 1 || sessionId) && ctx) {
      const closeBtn = document.createElement("button");
      closeBtn.type = "button";
      closeBtn.className = "pane-win-btn pane-close-btn";
      closeBtn.title =
        store.panes.length > 1
          ? "Close pane"
          : "Close session view (return to blank chat)";
      closeBtn.textContent = "×";
      closeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        ctx.closePane(resolveIdx());
      });
      right.appendChild(closeBtn);
    }

    top.appendChild(right);
    headerEl.appendChild(top);
  }
  update();
  return { update, unmount() {} };
}

function defaultChatSlot(chatEl, sessionId) {
  let lastVersion = -1;
  function update() {
    const log = store.logs.get(sessionId);
    const version = log ? log.version : 0;
    if (version === lastVersion) return;
    lastVersion = version;

    chatEl.textContent = "";
    if (!log || log.records.length === 0) {
      const empty = document.createElement("div");
      empty.className = "chat-empty";
      empty.textContent = "Session ready. Send a prompt below.";
      chatEl.appendChild(empty);
      return;
    }

    for (const rec of log.records) {
      const row = document.createElement("div");
      if (rec.kind === "user_message") {
        row.className = "msg-user";
        const line = document.createElement("div");
        line.className = "msg-user-line";
        const chev = document.createElement("span");
        chev.className = "prompt-chevron";
        chev.textContent = ">";
        const body = document.createElement("span");
        body.textContent = (rec.data.blocks || [])
          .filter((b) => b.type === "text")
          .map((b) => b.text)
          .join("\n");
        line.appendChild(chev);
        line.appendChild(body);
        row.appendChild(line);
      } else if (rec.kind === "text") {
        row.className = "msg-assistant";
        const p = document.createElement("p");
        p.textContent = rec.data.text || "";
        row.appendChild(p);
      } else if (rec.kind === "error") {
        row.className = "error-card";
        const title = document.createElement("div");
        title.className = "error-title";
        title.textContent = "Error";
        const msg = document.createElement("div");
        msg.className = "error-msg";
        msg.textContent = rec.data.message || "Error";
        row.appendChild(title);
        row.appendChild(msg);
      } else if (rec.kind === "history_cleared") {
        row.className = "history-divider";
        row.textContent = rec.data.how === "compact" ? "Context compacted" : "History cleared";
      } else {
        row.className = "turn-note";
        row.textContent = `[${rec.kind}] ${JSON.stringify(rec.data)}`;
      }
      chatEl.appendChild(row);
    }
    chatEl.scrollTop = chatEl.scrollHeight;
  }
  update();
  return { update, unmount() {} };
}

function defaultComposerSlot(composerEl, sessionId, ctx) {
  composerEl.textContent = "";
  const inputRow = document.createElement("div");
  inputRow.className = "composer-input-row";

  const prompt = document.createElement("span");
  prompt.className = "composer-prompt";
  prompt.textContent = ">";

  const ta = document.createElement("textarea");
  ta.className = "composer-textarea";
  ta.rows = 1;
  ta.placeholder = "Type a message…";

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "btn btn-primary";
  btn.textContent = "Send";

  async function doSend() {
    const text = ta.value.trim();
    if (!text || !ctx) return;
    ta.value = "";
    try {
      await ctx.ws.call("send", {
        session: sessionId,
        incarnation: getIncarnation(sessionId),
        blocks: [{ type: "text", text }],
      });
    } catch (err) {
      showToast(err.message || "Send failed", "error");
    }
  }

  btn.addEventListener("click", doSend);
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      doSend();
    }
  });

  inputRow.appendChild(prompt);
  inputRow.appendChild(ta);
  inputRow.appendChild(btn);
  composerEl.appendChild(inputRow);

  function update() {
    const summary = store.sessions.get(sessionId);
    const disabled = !summary || summary.state === "stopped" || summary.state === "failed" || summary.state === "starting";
    composerEl.classList.toggle("disabled", disabled);
    ta.disabled = disabled;
    btn.disabled = disabled;
  }
  update();
  return { update, focus() { ta.focus(); }, unmount() {} };
}

/* ---- Required export: mountPane(el, sessionId) ---- */
export function mountPane(el, sessionId, options = {}) {
  const ctx = options.ctx || workspaceCtx;
  const paneIndex = typeof options.paneIndex === "number" ? options.paneIndex : 0;

  el.textContent = "";
  el.dataset.session = sessionId || "";

  if (!sessionId) {
    el.dataset.state = "draft";
    let currentPaneIndex = paneIndex;
    const getPaneIndex = () => currentPaneIndex;

    const headerEl = document.createElement("header");
    headerEl.className = "pane-header pane-header-draft";

    const stageEl = document.createElement("div");
    stageEl.className = "chat-scroll draft-stage";

    const composerEl = document.createElement("div");
    composerEl.className = "composer-wrap";

    el.appendChild(headerEl);
    el.appendChild(stageEl);
    el.appendChild(composerEl);

    const headerCtrl = slotRenderers.draftHeader
      ? slotRenderers.draftHeader(headerEl, getPaneIndex, ctx)
      : defaultHeaderSlot(headerEl, null, getPaneIndex, ctx);

    const composerCtrl = slotRenderers.draftComposer
      ? slotRenderers.draftComposer(composerEl, getPaneIndex, ctx, {
          onNeedFolder() {
            if (headerCtrl && headerCtrl.focusFolderInput) headerCtrl.focusFolderInput();
          },
        })
      : null;

    let lastStageSig = "";
    function updateDraftStage() {
      const draft = ensurePaneDraft(currentPaneIndex);
      const folder = (draft.folder || "").trim();
      const harness = draft.harness || "";
      const model = draft.options?.model || "";
      const modelLabel = formatModelLabel(harness, model);
      const effort = draft.options?.effort || "";
      const mode = draft.options?.mode || "";
      const blueprintId = draft.blueprintId || "";
      const blueprints = Array.isArray(store.blueprints) ? store.blueprints : [];
      const selectedBp = blueprintId
        ? blueprints.find((b) => b.id === blueprintId) || null
        : null;
      const sig = JSON.stringify([
        folder,
        harness,
        model,
        modelLabel,
        effort,
        mode,
        blueprintId,
        blueprints.map((b) => [
          b.id,
          b.display_title || b.name,
          b.source,
          b.tagline || "",
          b.avatar?.kind,
          b.avatar?.value,
          b.avatar?.color,
        ]),
      ]);
      if (sig === lastStageSig) return;
      lastStageSig = sig;

      stageEl.textContent = "";
      const card = document.createElement("div");
      card.className = "draft-welcome" + (selectedBp ? " has-blueprint" : "");
      if (selectedBp) {
        applyBlueprintAccentVars(card, selectedBp.avatar);
        const avWrap = document.createElement("div");
        avWrap.className = "draft-bp-hero-avatar";
        avWrap.appendChild(renderAvatar(selectedBp.avatar, { size: "lg" }));
        card.appendChild(avWrap);
      }

      const kicker = document.createElement("div");
      kicker.className = "draft-kicker";
      kicker.textContent = selectedBp
        ? folder
          ? `Agent blueprint · ${folderName(folder)}`
          : "Agent blueprint selected"
        : folder
        ? "Ready in workspace"
        : "New draft session";
      card.appendChild(kicker);

      const heading = document.createElement("div");
      heading.className = "draft-heading";
      heading.textContent = selectedBp
        ? selectedBp.display_title || selectedBp.name
        : folder
        ? folderName(folder)
        : "Choose a folder to begin";
      card.appendChild(heading);

      if (selectedBp && selectedBp.tagline) {
        const tagEl = document.createElement("div");
        tagEl.className = "draft-bp-tagline";
        tagEl.textContent = selectedBp.tagline;
        card.appendChild(tagEl);
      }

      if (folder) {
        const pathEl = document.createElement("div");
        pathEl.className = "draft-path";
        pathEl.textContent = folder;
        card.appendChild(pathEl);
      }

      const metaParts = [harness, modelLabel, effort, mode].filter(Boolean);
      if (metaParts.length > 0) {
        const metaEl = document.createElement("div");
        metaEl.className = "draft-meta";
        metaEl.textContent = metaParts.join(" · ");
        card.appendChild(metaEl);
      }

      const sub = document.createElement("p");
      sub.className = "draft-sub";
      if (selectedBp) {
        sub.textContent = folder
          ? `Defaults pre-applied for ${selectedBp.display_title || selectedBp.name}. Send your first message below to launch via this blueprint.`
          : `Pick a folder above, then type your first message below to launch ${selectedBp.display_title || selectedBp.name}.`;
      } else {
        sub.textContent = folder
          ? "Pick your harness, model, effort, and mode above, or choose an agent below — then send your first message."
          : "Click + on any saved folder in the sidebar, or enter/browse for a folder above, then type below to start.";
      }
      card.appendChild(sub);

      if (selectedBp) {
        const bpActions = document.createElement("div");
        bpActions.className = "draft-bp-actions";
        if (selectedBp.starter_prompt && selectedBp.starter_prompt.trim() && ctx?.openBlueprintLaunch) {
          const runStarterBtn = document.createElement("button");
          runStarterBtn.type = "button";
          runStarterBtn.className = "btn btn-primary";
          runStarterBtn.textContent = "Configure & run starter…";
          runStarterBtn.addEventListener("click", () => {
            ctx.openBlueprintLaunch(selectedBp, {
              folder,
              parentSessionId: null,
              targetPaneIndex: currentPaneIndex,
              placement: "current",
            });
          });
          bpActions.appendChild(runStarterBtn);
        }
        const clearBtn = document.createElement("button");
        clearBtn.type = "button";
        clearBtn.className = "btn btn-ghost";
        clearBtn.textContent = "Use plain session";
        clearBtn.addEventListener("click", () => {
          applyBlueprintToDraft(currentPaneIndex, null);
        });
        bpActions.appendChild(clearBtn);
        card.appendChild(bpActions);
      }

      if (blueprints.length > 0) {
        const quickSection = document.createElement("div");
        quickSection.className = "draft-bp-section";

        const quickTitle = document.createElement("div");
        quickTitle.className = "draft-bp-section-title";
        quickTitle.textContent = "Quick-launch agents";
        quickSection.appendChild(quickTitle);

        const chipGrid = document.createElement("div");
        chipGrid.className = "draft-bp-chips";
        for (const bp of blueprints) {
          const isSelected = bp.id === blueprintId;
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "draft-bp-chip" + (isSelected ? " active" : "");
          btn.dataset.blueprintId = bp.id;
          btn.title = `${bp.display_title || bp.name}${bp.tagline ? ` — ${bp.tagline}` : ""}`;
          applyBlueprintAccentVars(btn, bp.avatar);

          btn.appendChild(renderAvatar(bp.avatar, { size: "xs" }));

          const lbl = document.createElement("span");
          lbl.className = "draft-bp-chip-label";
          lbl.textContent = bp.display_title || bp.name;
          btn.appendChild(lbl);

          if (bp.source === "repo") {
            const tag = document.createElement("span");
            tag.className = "agent-chip-tag";
            tag.textContent = "Repo";
            btn.appendChild(tag);
          }

          btn.addEventListener("click", () => {
            applyBlueprintToDraft(currentPaneIndex, isSelected ? null : bp.id);
            if (composerCtrl && composerCtrl.focus) composerCtrl.focus();
          });
          chipGrid.appendChild(btn);
        }
        quickSection.appendChild(chipGrid);
        card.appendChild(quickSection);
      }

      stageEl.appendChild(card);
    }

    updateDraftStage();

    const draftCtrl = {
      el,
      sessionId: null,
      paneIndex: currentPaneIndex,
      slots: { header: headerEl, chat: stageEl, composer: composerEl, resumeBar: null },
      update(nextIndex) {
        if (typeof nextIndex === "number" && nextIndex !== currentPaneIndex) {
          currentPaneIndex = nextIndex;
          draftCtrl.paneIndex = nextIndex;
        }
        if (headerCtrl && headerCtrl.update) headerCtrl.update();
        updateDraftStage();
        if (composerCtrl && composerCtrl.update) composerCtrl.update();
      },
      focusComposer() {
        if (composerCtrl && composerCtrl.focus) composerCtrl.focus();
      },
      setComposerText(text) {
        if (composerCtrl && composerCtrl.setText) composerCtrl.setText(text);
      },
      scrollToOpenRequest() {
        return false;
      },
      unmount(how) {
        if (headerCtrl && headerCtrl.unmount) headerCtrl.unmount();
        if (composerCtrl && composerCtrl.unmount) composerCtrl.unmount(how);
      },
    };
    return draftCtrl;
  }

  const headerEl = document.createElement("header");
  headerEl.className = "pane-header";

  const chatEl = document.createElement("div");
  chatEl.className = "chat-scroll";

  const resumeBar = document.createElement("div");
  resumeBar.className = "resume-bar";
  resumeBar.hidden = true;

  const resumeMsg = document.createElement("span");
  const resumeActions = document.createElement("div");
  resumeActions.className = "resume-bar-actions";

  const resumeBtn = document.createElement("button");
  resumeBtn.type = "button";
  resumeBtn.className = "btn btn-primary";
  resumeBtn.textContent = "Resume";
  resumeBtn.addEventListener("click", async () => {
    if (!ctx) return;
    resumeBtn.disabled = true;
    resumeBtn.textContent = "Resuming…";
    try {
      await ctx.resumeSession(sessionId);
    } finally {
      resumeBtn.disabled = false;
      resumeBtn.textContent = "Resume";
    }
  });

  const resumeCloseBtn = document.createElement("button");
  resumeCloseBtn.type = "button";
  resumeCloseBtn.className = "btn btn-ghost resume-close-btn";
  resumeCloseBtn.textContent = "Close";
  resumeCloseBtn.title = "Close this session pane";
  resumeCloseBtn.addEventListener("click", () => {
    if (ctx && typeof ctx.closePane === "function") {
      ctx.closePane(currentPaneIndex);
    }
  });

  resumeActions.appendChild(resumeBtn);
  resumeActions.appendChild(resumeCloseBtn);
  resumeBar.appendChild(resumeMsg);
  resumeBar.appendChild(resumeActions);

  const composerEl = document.createElement("div");
  composerEl.className = "composer-wrap";

  el.appendChild(headerEl);
  el.appendChild(chatEl);
  el.appendChild(resumeBar);
  el.appendChild(composerEl);

  let currentPaneIndex = paneIndex;
  const getPaneIndex = () => currentPaneIndex;

  const headerCtrl = slotRenderers.header
    ? slotRenderers.header(headerEl, sessionId, getPaneIndex, ctx)
    : defaultHeaderSlot(headerEl, sessionId, getPaneIndex, ctx);

  const chatCtrl = slotRenderers.chat
    ? slotRenderers.chat(chatEl, sessionId, ctx)
    : defaultChatSlot(chatEl, sessionId, ctx);

  const composerCtrl = slotRenderers.composer
    ? slotRenderers.composer(composerEl, sessionId, ctx)
    : defaultComposerSlot(composerEl, sessionId, ctx);

  let paneCtrl = null;

  function update(nextIndex) {
    if (typeof nextIndex === "number") {
      currentPaneIndex = nextIndex;
      if (paneCtrl) paneCtrl.paneIndex = nextIndex;
    }
    const summary = store.sessions.get(sessionId);
    const state = summary ? summary.state : "stopped";
    el.dataset.state = state;

    const isStopped = state === "stopped" || state === "failed";
    resumeBar.hidden = !isStopped;
    resumeBar.classList.toggle("failed", state === "failed");
    if (isStopped) {
      resumeMsg.textContent =
        state === "failed"
          ? "This session failed. Resume to continue."
          : "This session is stopped. Resume to continue.";
    }

    if (headerCtrl && headerCtrl.update) headerCtrl.update();
    if (chatCtrl && chatCtrl.update) chatCtrl.update();
    if (composerCtrl && composerCtrl.update) composerCtrl.update();
  }

  paneCtrl = {
    el,
    sessionId,
    paneIndex: currentPaneIndex,
    slots: { header: headerEl, chat: chatEl, composer: composerEl, resumeBar },
    update,
    focusComposer() {
      if (composerCtrl && composerCtrl.focus) composerCtrl.focus();
    },
    setComposerText(text) {
      if (composerCtrl && composerCtrl.setText) composerCtrl.setText(text);
    },
    scrollToOpenRequest(opts) {
      if (chatCtrl && chatCtrl.scrollToOpenRequest) return chatCtrl.scrollToOpenRequest(opts);
      return false;
    },
    unmount(how) {
      if (headerCtrl && headerCtrl.unmount) headerCtrl.unmount();
      if (chatCtrl && chatCtrl.unmount) chatCtrl.unmount();
      if (composerCtrl && composerCtrl.unmount) composerCtrl.unmount(how);
    },
  };

  update(paneIndex);
  return paneCtrl;
}

/* ---- Workspace 1..4 Pane Layout Manager ---- */
export function initPanes(ctx) {
  workspaceCtx = ctx;
  const rootEl = document.getElementById("workspace-view");

  // Mounted controllers aligned 1:1 with store.panes indices
  let mounted = [];
  let lastGridSig = "";
  let lastBarSig = "";

  const workspaceBarEl = document.createElement("div");
  workspaceBarEl.className = "workspace-bar";
  workspaceBarEl.hidden = true;

  const gridHostEl = document.createElement("div");
  gridHostEl.className = "workspace-grid-host";

  function ensureShellMounted() {
    if (workspaceBarEl.parentNode !== rootEl) {
      rootEl.appendChild(workspaceBarEl);
    }
    if (gridHostEl.parentNode !== rootEl) {
      rootEl.appendChild(gridHostEl);
    }
  }

  function paneTabLabel(pane, idx) {
    if (pane.session) {
      const s = store.sessions.get(pane.session);
      const title = s?.title || (s?.folder ? folderName(s.folder) : pane.session);
      return {
        label: `P${idx + 1} · ${title}`,
        state: s?.state || "stopped",
        unseen: Boolean(s?.unseen_done),
        title: s?.folder ? `${title} (${s.folder})` : title,
      };
    }
    const folder = pane.draft?.folder ? folderName(pane.draft.folder) : "New chat";
    return {
      label: `P${idx + 1} · ${folder}`,
      state: "draft",
      unseen: false,
      title: pane.draft?.folder || "Blank draft pane",
    };
  }

  function renderWorkspaceBar() {
    ensureShellMounted();
    const count = store.panes.length;
    const isZoomed = store.zoomedPane !== null && store.zoomedPane < count && count >= 2;
    const showBar = count >= 3 || isZoomed;
    workspaceBarEl.hidden = !showBar;
    if (!showBar) {
      lastBarSig = "";
      return;
    }

    const layoutMode = getLayoutModeForCount(count);
    const tabsData = store.panes.map((p, idx) => paneTabLabel(p, idx));
    const barSig = JSON.stringify([
      count,
      isZoomed ? store.zoomedPane : null,
      store.focusedPane,
      layoutMode,
      tabsData,
    ]);
    if (barSig === lastBarSig) return;
    lastBarSig = barSig;

    workspaceBarEl.textContent = "";

    const left = document.createElement("div");
    left.className = "ws-bar-left";

    if (isZoomed) {
      const tabsWrap = document.createElement("div");
      tabsWrap.className = "ws-zoom-tabs";
      tabsWrap.setAttribute("role", "tablist");
      tabsWrap.setAttribute("aria-label", "Open panes");

      tabsData.forEach((info, idx) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.role = "tab";
        btn.className = "ws-zoom-tab" + (idx === store.zoomedPane ? " active" : "");
        btn.dataset.state = info.state;
        btn.dataset.paneIndex = String(idx);
        btn.setAttribute("aria-selected", String(idx === store.zoomedPane));
        btn.title = info.title;

        const dot = document.createElement("span");
        dot.className = "ws-zoom-dot";
        dot.setAttribute("aria-hidden", "true");
        if (info.state === "waiting") dot.textContent = "!";
        btn.appendChild(dot);

        const lbl = document.createElement("span");
        lbl.className = "ws-zoom-tab-label";
        lbl.textContent = info.label;
        btn.appendChild(lbl);

        btn.addEventListener("click", () => {
          ctx.focusPane(idx);
          focusComposerIn(idx);
        });
        tabsWrap.appendChild(btn);
      });
      left.appendChild(tabsWrap);

      const exitBtn = document.createElement("button");
      exitBtn.type = "button";
      exitBtn.className = "pane-win-btn ws-exit-zoom-btn";
      exitBtn.textContent = "⤡ Exit focus";
      exitBtn.title = "Restore multi-pane layout (Ctrl+Shift+M)";
      exitBtn.addEventListener("click", () => {
        setZoomedPane(null);
      });
      left.appendChild(exitBtn);
    } else {
      const hint = document.createElement("span");
      hint.className = "ws-bar-hint";
      hint.textContent = `${count} panes open`;
      left.appendChild(hint);
    }

    workspaceBarEl.appendChild(left);

    if (count >= 3) {
      const right = document.createElement("div");
      right.className = "ws-bar-right";

      const lbl = document.createElement("span");
      lbl.className = "ws-layout-label";
      lbl.textContent = "Layout";
      right.appendChild(lbl);

      const seg = document.createElement("div");
      seg.className = "ws-layout-seg";
      seg.setAttribute("role", "group");
      seg.setAttribute("aria-label", "Pane layout presets");

      const presets = [
        { id: "main-stack", label: "Main + Stack", title: "1 tall primary pane left + stacked panes right" },
        { id: "columns", label: "Columns", title: `${count} full-height side-by-side columns` },
        { id: "grid", label: count === 3 ? "2+1 Grid" : "2×2 Grid", title: count === 3 ? "2 panes on top, 1 wide pane below" : "2×2 grid layout" },
      ];
      for (const p of presets) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "ws-layout-btn" + (!isZoomed && layoutMode === p.id ? " active" : "");
        b.dataset.layoutMode = p.id;
        b.textContent = p.label;
        b.title = p.title;
        b.addEventListener("click", () => {
          setLayoutMode(p.id, count);
        });
        seg.appendChild(b);
      }
      right.appendChild(seg);
      workspaceBarEl.appendChild(right);
    }
  }

  function clearBlueprintOverlay(paneEl) {
    paneEl.classList.remove("bp-drag-over");
    paneEl.style.removeProperty("--bp-drop-color");
    paneEl.style.removeProperty("--bp-drop-soft");
    const existing = paneEl.querySelector(":scope > .pane-bp-drop-overlay");
    if (existing) existing.remove();
  }

  function clearAllBlueprintOverlays() {
    for (const ctrl of mounted) {
      if (ctrl && ctrl.el) {
        clearBlueprintOverlay(ctrl.el);
        ctrl.el.classList.remove("drag-over");
      }
    }
  }

  function showBlueprintOverlay(paneEl, paneIdx) {
    const bp = store.draggingBlueprint || {
      id: "",
      display_title: "Agent",
      avatar: { kind: "icon", value: "spark", color: "cyan" },
    };
    const dropCtx = buildBlueprintDropContext(paneIdx, store);
    const bpTitle = bp.display_title || bp.title || bp.name || "Agent";
    const targetLabel = dropCtx.folder ? folderName(dropCtx.folder) : "new folder";
    const color = resolveAvatarColor(bp.avatar?.color);
    const sig = `${bp.id || bpTitle}|${dropCtx.folder}|${dropCtx.placement}|${dropCtx.isLiveTarget}`;

    paneEl.classList.add("bp-drag-over");
    paneEl.style.setProperty("--bp-drop-color", color.hex);
    paneEl.style.setProperty("--bp-drop-soft", color.soft);

    let overlay = paneEl.querySelector(":scope > .pane-bp-drop-overlay");
    if (overlay && overlay.dataset.sig === sig) return;

    if (!overlay) {
      overlay = document.createElement("div");
      overlay.className = "pane-bp-drop-overlay";
      overlay.setAttribute("aria-hidden", "true");
      paneEl.appendChild(overlay);
    }
    overlay.dataset.sig = sig;
    overlay.textContent = "";

    const card = document.createElement("div");
    card.className = "pane-bp-drop-card";
    card.appendChild(renderAvatar(bp.avatar, { size: "lg", active: true }));

    const titleEl = document.createElement("div");
    titleEl.className = "pane-bp-drop-title";
    titleEl.textContent = `Drop to run ${bpTitle} in ${targetLabel}`;
    card.appendChild(titleEl);

    const subEl = document.createElement("div");
    subEl.className = "pane-bp-drop-sub";
    if (dropCtx.isLiveTarget && dropCtx.placement === "split") {
      subEl.textContent = "Opens Launch sheet · side-by-side fresh session";
    } else if (dropCtx.isLiveTarget) {
      subEl.textContent = "Opens Launch sheet · fresh session linked to this pane";
    } else {
      subEl.textContent = "Opens Launch sheet in this pane";
    }
    card.appendChild(subEl);

    overlay.appendChild(card);
  }

  window.addEventListener("dragend", clearAllBlueprintOverlays);

  function attachPaneInteractions(paneEl, getIdx) {
    paneEl.addEventListener("mousedown", () => {
      ctx.focusPane(getIdx());
    });

    paneEl.addEventListener("focusin", () => {
      ctx.focusPane(getIdx());
    });

    paneEl.addEventListener("dragenter", (e) => {
      if (hasTransferType(e.dataTransfer, BLUEPRINT_MIME)) {
        e.preventDefault();
        paneEl.classList.remove("drag-over");
        showBlueprintOverlay(paneEl, getIdx());
      }
    });

    paneEl.addEventListener("dragover", (e) => {
      if (hasTransferType(e.dataTransfer, BLUEPRINT_MIME)) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
        paneEl.classList.remove("drag-over");
        showBlueprintOverlay(paneEl, getIdx());
      } else if (hasTransferType(e.dataTransfer, SESSION_MIME)) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "move";
        paneEl.classList.add("drag-over");
      }
    });

    paneEl.addEventListener("dragleave", (e) => {
      if (!paneEl.contains(e.relatedTarget)) {
        paneEl.classList.remove("drag-over");
        clearBlueprintOverlay(paneEl);
      }
    });

    paneEl.addEventListener("drop", (e) => {
      paneEl.classList.remove("drag-over");
      if (hasTransferType(e.dataTransfer, BLUEPRINT_MIME)) {
        e.preventDefault();
        clearAllBlueprintOverlays();
        const bpId =
          e.dataTransfer?.getData(BLUEPRINT_MIME) || store.draggingBlueprint?.id || "";
        const dragged = store.draggingBlueprint;
        setDraggingBlueprint(null);
        const bp =
          (store.blueprints || []).find((b) => b.id === bpId) ||
          (dragged && (!bpId || dragged.id === bpId) ? dragged : null);
        if (!bp) {
          showToast("Blueprint not found.", "error");
          return;
        }
        const dropCtx = buildBlueprintDropContext(getIdx(), store);
        if (ctx && typeof ctx.openBlueprintLaunch === "function") {
          ctx.openBlueprintLaunch(bp, dropCtx);
        }
        return;
      }
      clearBlueprintOverlay(paneEl);
      const sid = e.dataTransfer?.getData(SESSION_MIME);
      if (sid) {
        e.preventDefault();
        ctx.assignSessionToPane(getIdx(), sid);
      }
    });
  }

  function applyPairFlex(firstEl, secondEl, pct) {
    firstEl.style.flex = `${pct.toFixed(2)} 1 0`;
    secondEl.style.flex = `${(100 - pct).toFixed(2)} 1 0`;
  }

  function makeVerticalSplitter(rowEl, leftEl, rightEl, splitKey) {
    const splitter = document.createElement("div");
    splitter.className = "pane-splitter";
    splitter.setAttribute("role", "separator");
    splitter.setAttribute("aria-orientation", "vertical");
    splitter.setAttribute("aria-label", "Resize panes");
    splitter.tabIndex = 0;

    splitter.addEventListener("mousedown", (e) => {
      e.preventDefault();
      splitter.classList.add("dragging");
      document.body.style.cursor = "col-resize";

      const onMove = (ev) => {
        const rect = rowEl.getBoundingClientRect();
        if (rect.width <= 0) return;
        const pct = Math.max(20, Math.min(80, ((ev.clientX - rect.left) / rect.width) * 100));
        applyPairFlex(leftEl, rightEl, pct);
        setSplits({ [splitKey]: pct });
      };

      const onUp = () => {
        splitter.classList.remove("dragging");
        document.body.style.cursor = "";
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", onUp);
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("blur", onUp);
    });

    return splitter;
  }

  function makeHorizontalSplitter(containerEl, topRowEl, bottomRowEl, splitKey = "rowPct") {
    const splitter = document.createElement("div");
    splitter.className = "pane-splitter-h";
    splitter.setAttribute("role", "separator");
    splitter.setAttribute("aria-orientation", "horizontal");
    splitter.setAttribute("aria-label", "Resize pane rows");
    splitter.tabIndex = 0;

    splitter.addEventListener("mousedown", (e) => {
      e.preventDefault();
      splitter.classList.add("dragging");
      document.body.style.cursor = "row-resize";

      const onMove = (ev) => {
        const rect = containerEl.getBoundingClientRect();
        if (rect.height <= 0) return;
        const pct = Math.max(20, Math.min(80, ((ev.clientY - rect.top) / rect.height) * 100));
        applyPairFlex(topRowEl, bottomRowEl, pct);
        setSplits({ [splitKey]: pct });
      };

      const onUp = () => {
        splitter.classList.remove("dragging");
        document.body.style.cursor = "";
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", onUp);
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("blur", onUp);
    });

    return splitter;
  }

  function makeMultiSplitter(containerEl, els, splitArrayKey, pairIdx, orientation, minPct = 18) {
    const isVert = orientation === "vertical";
    const splitter = document.createElement("div");
    splitter.className = isVert ? "pane-splitter" : "pane-splitter-h";
    splitter.setAttribute("role", "separator");
    splitter.setAttribute("aria-orientation", orientation);
    splitter.setAttribute("aria-label", isVert ? "Resize columns" : "Resize stacked panes");
    splitter.tabIndex = 0;

    splitter.addEventListener("mousedown", (e) => {
      e.preventDefault();
      splitter.classList.add("dragging");
      document.body.style.cursor = isVert ? "col-resize" : "row-resize";

      const startPos = isVert ? e.clientX : e.clientY;
      const startPcts = (store.splits[splitArrayKey] || []).slice();
      const totalPair = (startPcts[pairIdx] || 0) + (startPcts[pairIdx + 1] || 0);

      const onMove = (ev) => {
        const rect = containerEl.getBoundingClientRect();
        const span = isVert ? rect.width : rect.height;
        if (span <= 0) return;
        const deltaPct = (((isVert ? ev.clientX : ev.clientY) - startPos) / span) * 100;
        const nextFirst = Math.max(
          minPct,
          Math.min(totalPair - minPct, startPcts[pairIdx] + deltaPct)
        );
        const nextSecond = totalPair - nextFirst;
        const nextArr = startPcts.slice();
        nextArr[pairIdx] = nextFirst;
        nextArr[pairIdx + 1] = nextSecond;
        els[pairIdx].style.flex = `${nextFirst.toFixed(2)} 1 0`;
        els[pairIdx + 1].style.flex = `${nextSecond.toFixed(2)} 1 0`;
        setSplits({ [splitArrayKey]: nextArr });
      };

      const onUp = () => {
        splitter.classList.remove("dragging");
        document.body.style.cursor = "";
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", onUp);
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("blur", onUp);
    });

    return splitter;
  }

  function makeEdgeSplitHandle() {
    const handle = document.createElement("div");
    handle.className = "pane-edge-split";
    handle.title = "Drag left to split into two panes";
    handle.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const startX = e.clientX;
      handle.classList.add("dragging");
      document.body.style.cursor = "col-resize";

      const onMove = (ev) => {
        if (startX - ev.clientX >= 72) {
          onUp();
          ctx.splitPane();
        }
      };

      const onUp = () => {
        handle.classList.remove("dragging");
        document.body.style.cursor = "";
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", onUp);
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("blur", onUp);
    });
    return handle;
  }

  function createPaneElement(index, sessionId, paneUid) {
    const paneEl = document.createElement("section");
    paneEl.className = "pane";
    paneEl.dataset.paneIndex = String(index);
    const holder = { index };
    attachPaneInteractions(paneEl, () => holder.index);
    const ctrl = mountPane(paneEl, sessionId, { ctx, paneIndex: index });
    ctrl._indexHolder = holder;
    ctrl._paneUid = paneUid;
    return ctrl;
  }

  function rebuildGrid() {
    ensureShellMounted();
    const count = store.panes.length;
    const layoutMode = getLayoutModeForCount(count);
    const isZoomed = store.zoomedPane !== null && store.zoomedPane < count && count >= 2;

    // Remember scroll positions (preserving cached scrollTop for panes hidden during zoom)
    mounted.forEach((ctrl) => {
      if (ctrl.slots?.chat && ctrl.slots.chat.isConnected) {
        ctrl._savedScrollTop = ctrl.slots.chat.scrollTop;
      }
    });
    const prevActive = document.activeElement;
    const activeInsideSurviving =
      prevActive && mounted.some((ctrl) => ctrl.el.contains(prevActive));

    gridHostEl.textContent = "";

    // Reset flex on all panes before placing
    for (const ctrl of mounted) {
      ctrl.el.style.flex = "1 1 0";
      ctrl.el.classList.remove("pane-main-slot", "pane-stack-slot");
    }

    if (isZoomed) {
      const row = document.createElement("div");
      row.className = "pane-row pane-row-zoomed";
      const zoomedCtrl = mounted[store.zoomedPane];
      if (zoomedCtrl) {
        row.appendChild(zoomedCtrl.el);
      }
      gridHostEl.appendChild(row);
    } else if (count === 1) {
      const row = document.createElement("div");
      row.className = "pane-row";
      row.appendChild(mounted[0].el);
      row.appendChild(makeEdgeSplitHandle());
      gridHostEl.appendChild(row);
    } else if (count === 2) {
      const row = document.createElement("div");
      row.className = "pane-row";
      applyPairFlex(mounted[0].el, mounted[1].el, store.splits.topColPct);
      row.appendChild(mounted[0].el);
      row.appendChild(makeVerticalSplitter(row, mounted[0].el, mounted[1].el, "topColPct"));
      row.appendChild(mounted[1].el);
      gridHostEl.appendChild(row);
    } else if (count === 3 && layoutMode === "main-stack") {
      const row = document.createElement("div");
      row.className = "pane-row pane-layout-main-stack";

      const stackCol = document.createElement("div");
      stackCol.className = "pane-stack-col";
      applyPairFlex(mounted[1].el, mounted[2].el, store.splits.stackRowPct);
      mounted[0].el.classList.add("pane-main-slot");
      mounted[1].el.classList.add("pane-stack-slot");
      mounted[2].el.classList.add("pane-stack-slot");
      stackCol.appendChild(mounted[1].el);
      stackCol.appendChild(makeHorizontalSplitter(stackCol, mounted[1].el, mounted[2].el, "stackRowPct"));
      stackCol.appendChild(mounted[2].el);

      applyPairFlex(mounted[0].el, stackCol, store.splits.mainColPct);
      row.appendChild(mounted[0].el);
      row.appendChild(makeVerticalSplitter(row, mounted[0].el, stackCol, "mainColPct"));
      row.appendChild(stackCol);
      gridHostEl.appendChild(row);
    } else if (count === 3 && layoutMode === "columns") {
      const row = document.createElement("div");
      row.className = "pane-row pane-layout-columns pane-columns-3";
      const pcts = store.splits.col3Pcts || [33.34, 33.33, 33.33];
      const els = [mounted[0].el, mounted[1].el, mounted[2].el];
      els.forEach((el, i) => {
        el.style.flex = `${pcts[i].toFixed(2)} 1 0`;
        row.appendChild(el);
        if (i < els.length - 1) {
          row.appendChild(makeMultiSplitter(row, els, "col3Pcts", i, "vertical", 18));
        }
      });
      gridHostEl.appendChild(row);
    } else if (count === 3) {
      // Classic 2+1 grid
      const topRow = document.createElement("div");
      topRow.className = "pane-row";
      applyPairFlex(mounted[0].el, mounted[1].el, store.splits.topColPct);
      topRow.appendChild(mounted[0].el);
      topRow.appendChild(makeVerticalSplitter(topRow, mounted[0].el, mounted[1].el, "topColPct"));
      topRow.appendChild(mounted[1].el);

      const bottomRow = document.createElement("div");
      bottomRow.className = "pane-row";
      bottomRow.appendChild(mounted[2].el);

      applyPairFlex(topRow, bottomRow, store.splits.rowPct);
      gridHostEl.appendChild(topRow);
      gridHostEl.appendChild(makeHorizontalSplitter(gridHostEl, topRow, bottomRow, "rowPct"));
      gridHostEl.appendChild(bottomRow);
    } else if (layoutMode === "main-stack") {
      // 4-pane Main + 3 stacked on right
      const row = document.createElement("div");
      row.className = "pane-row pane-layout-main-stack";

      const stackCol = document.createElement("div");
      stackCol.className = "pane-stack-col pane-stack-3";
      const pcts = store.splits.stack4Pcts || [33.34, 33.33, 33.33];
      const stackEls = [mounted[1].el, mounted[2].el, mounted[3].el];
      mounted[0].el.classList.add("pane-main-slot");
      stackEls.forEach((el, i) => {
        el.classList.add("pane-stack-slot");
        el.style.flex = `${pcts[i].toFixed(2)} 1 0`;
        stackCol.appendChild(el);
        if (i < stackEls.length - 1) {
          stackCol.appendChild(makeMultiSplitter(stackCol, stackEls, "stack4Pcts", i, "horizontal", 18));
        }
      });

      applyPairFlex(mounted[0].el, stackCol, store.splits.mainColPct);
      row.appendChild(mounted[0].el);
      row.appendChild(makeVerticalSplitter(row, mounted[0].el, stackCol, "mainColPct"));
      row.appendChild(stackCol);
      gridHostEl.appendChild(row);
    } else if (layoutMode === "columns") {
      // 4 full-height columns
      const row = document.createElement("div");
      row.className = "pane-row pane-layout-columns pane-columns-4";
      const pcts = store.splits.col4Pcts || [25, 25, 25, 25];
      const els = [mounted[0].el, mounted[1].el, mounted[2].el, mounted[3].el];
      els.forEach((el, i) => {
        el.style.flex = `${pcts[i].toFixed(2)} 1 0`;
        row.appendChild(el);
        if (i < els.length - 1) {
          row.appendChild(makeMultiSplitter(row, els, "col4Pcts", i, "vertical", 15));
        }
      });
      gridHostEl.appendChild(row);
    } else {
      // 4-pane 2×2 grid
      const topRow = document.createElement("div");
      topRow.className = "pane-row";
      applyPairFlex(mounted[0].el, mounted[1].el, store.splits.topColPct);
      topRow.appendChild(mounted[0].el);
      topRow.appendChild(makeVerticalSplitter(topRow, mounted[0].el, mounted[1].el, "topColPct"));
      topRow.appendChild(mounted[1].el);

      const bottomRow = document.createElement("div");
      bottomRow.className = "pane-row";
      applyPairFlex(mounted[2].el, mounted[3].el, store.splits.bottomColPct);
      bottomRow.appendChild(mounted[2].el);
      bottomRow.appendChild(makeVerticalSplitter(bottomRow, mounted[2].el, mounted[3].el, "bottomColPct"));
      bottomRow.appendChild(mounted[3].el);

      applyPairFlex(topRow, bottomRow, store.splits.rowPct);
      gridHostEl.appendChild(topRow);
      gridHostEl.appendChild(makeHorizontalSplitter(gridHostEl, topRow, bottomRow, "rowPct"));
      gridHostEl.appendChild(bottomRow);
    }

    // Restore chat scroll positions and focus across surviving panes moved in the DOM
    mounted.forEach((ctrl) => {
      if (ctrl.slots?.chat && ctrl.slots.chat.isConnected && ctrl._savedScrollTop != null) {
        ctrl.slots.chat.scrollTop = ctrl._savedScrollTop;
      }
    });
    if (activeInsideSurviving && prevActive && prevActive.isConnected && typeof prevActive.focus === "function") {
      try { prevActive.focus({ preventScroll: true }); } catch (_) {}
    }

    lastGridSig = `${mounted.map((c) => c._paneUid).join(",")}|${layoutMode || ""}|${isZoomed ? store.zoomedPane : ""}`;
  }

  function render() {
    const desired = store.panes;
    const prevByUid = new Map();
    for (const ctrl of mounted) {
      if (ctrl._paneUid != null) prevByUid.set(ctrl._paneUid, ctrl);
    }

    const nextMounted = [];
    for (let i = 0; i < desired.length; i++) {
      const pane = desired[i];
      const targetSid = pane.session || null;
      const uid = pane._uid ?? `idx-${i}`;
      let cur = prevByUid.get(uid);
      if (cur) {
        prevByUid.delete(uid);
        if (cur.sessionId !== targetSid) {
          cur.unmount();
          const nextCtrl = mountPane(cur.el, targetSid, { ctx, paneIndex: i });
          nextCtrl._indexHolder = cur._indexHolder;
          nextCtrl._indexHolder.index = i;
          nextCtrl._paneUid = uid;
          cur = nextCtrl;
        } else {
          cur._indexHolder.index = i;
          cur.el.dataset.paneIndex = String(i);
        }
        nextMounted.push(cur);
      } else {
        nextMounted.push(createPaneElement(i, targetSid, uid));
      }
    }

    // Unmount removed panes
    for (const removed of prevByUid.values()) {
      removed.unmount({ closed: true });
    }

    mounted = nextMounted;
    const layoutMode = getLayoutModeForCount(mounted.length);
    const isZoomed = store.zoomedPane !== null && store.zoomedPane < mounted.length && mounted.length >= 2;
    const gridSig = `${mounted.map((c) => c._paneUid).join(",")}|${layoutMode || ""}|${isZoomed ? store.zoomedPane : ""}`;
    if (gridSig !== lastGridSig) {
      rebuildGrid();
    }
    renderWorkspaceBar();

    // Update focus classes and per-pane state/content
    for (let i = 0; i < mounted.length; i++) {
      const ctrl = mounted[i];
      ctrl.el.classList.toggle("focused", i === store.focusedPane);
      ctrl.update(i);
    }
  }

  function remountAll() {
    for (const ctrl of mounted) ctrl.unmount();
    mounted = [];
    lastGridSig = "";
    render();
  }

  function focusComposerIn(paneIndex) {
    const ctrl = mounted[paneIndex];
    if (ctrl && ctrl.focusComposer) ctrl.focusComposer();
  }

  function setComposerTextIn(paneIndex, text) {
    const ctrl = mounted[paneIndex];
    if (ctrl && ctrl.setComposerText) ctrl.setComposerText(text);
  }

  function scrollToOpenRequestIn(paneIndex, opts) {
    const ctrl = mounted[paneIndex];
    if (ctrl && ctrl.scrollToOpenRequest) return ctrl.scrollToOpenRequest(opts);
    return false;
  }

  function getFocusedPaneEl() {
    const ctrl = mounted[store.focusedPane];
    return ctrl ? ctrl.el : null;
  }

  return {
    render,
    remountAll,
    focusComposerIn,
    setComposerTextIn,
    scrollToOpenRequestIn,
    getFocusedPaneEl,
    elements: () => mounted.map((ctrl) => ctrl.el), // also those that a zoomed pane has taken out of the page
  };
}
