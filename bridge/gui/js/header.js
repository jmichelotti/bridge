// Pane header: harness, folder, state pill, mid-session option dropdowns, approval setting, context meter.

import {
  store,
  folderName,
  formatElapsed,
  formatModelLabel,
  getIncarnation,
  getLayoutModeForCount,
  toggleZoomPane,
  promotePaneToMain,
  ensurePaneDraft,
  updatePaneDraft,
  applyBlueprintToDraft,
  saveLastFolder,
  setHarnessOptions,
  showToast,
  toolName,
} from "./store.js";
import { renderAvatar, isActiveAgentState, setAvatarActive } from "./avatar.js";
import { workerLine } from "./helpers.js";
import { EXAMPLE_FOLDER } from "./system.js";

const draftProbingHarnesses = new Set();

export function needsDraftProbe(harness) {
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

function formatTokensShort(n) {
  const num = Number(n) || 0;
  if (num >= 1_000_000) {
    const val = num / 1_000_000;
    return `${val >= 10 ? val.toFixed(0) : val.toFixed(1)}M`;
  }
  if (num >= 1_000) {
    const val = num / 1_000;
    return `${val >= 100 ? val.toFixed(0) : val.toFixed(1).replace(/\.0$/, "")}k`;
  }
  return String(num);
}

export function mountHeader(headerEl, sessionId, getPaneIndex, ctx) {
  headerEl.textContent = "";

  // Build stable section shells once so context/state updates never destroy open <select> dropdowns
  const top = document.createElement("div");
  top.className = "pane-header-top";

  const identity = document.createElement("div");
  identity.className = "pane-identity";

  const right = document.createElement("div");
  right.className = "pane-header-right";
  const statePillWrap = document.createElement("span");
  statePillWrap.className = "pane-state-wrap";
  const winBtnsWrap = document.createElement("span");
  winBtnsWrap.className = "pane-win-btns";
  right.appendChild(statePillWrap);
  right.appendChild(winBtnsWrap);

  top.appendChild(identity);
  top.appendChild(right);

  const controls = document.createElement("div");
  controls.className = "pane-controls";

  const optionsWrap = document.createElement("div");
  optionsWrap.className = "pane-options-group";
  const approvalWrap = document.createElement("div");
  approvalWrap.className = "pane-approval-group";

  // Context-window meter (mutated in place)
  const meter = document.createElement("div");
  meter.className = "context-meter";
  const track = document.createElement("div");
  track.className = "meter-track";
  const fill = document.createElement("div");
  fill.className = "meter-fill";
  const meterText = document.createElement("span");
  track.appendChild(fill);
  meter.appendChild(track);
  meter.appendChild(meterText);

  controls.appendChild(optionsWrap);
  controls.appendChild(approvalWrap);
  controls.appendChild(meter);

  const workerWrap = document.createElement("div");
  workerWrap.className = "pane-worker";
  workerWrap.hidden = true;

  headerEl.appendChild(top);
  headerEl.appendChild(controls);
  headerEl.appendChild(workerWrap);

  let lastWorkerSig = "";
  let lastIdentitySig = "";
  let lastStatePillSig = "";
  let lastWinBtnsSig = "";
  let lastOptionsSig = "";
  let lastApprovalSig = "";
  let lastContextSig = "";
  let mountedBpAvatarEl = null;
  let lastAvatarActive = false;
  let workingTextEl = null;
  let workingTickTimer = null;
  let workingFallbackStartMs = null;

  function stopWorkingTimer() {
    if (workingTickTimer !== null) {
      clearInterval(workingTickTimer);
      workingTickTimer = null;
    }
  }

  function formatWorkingPillLabel(summary, log) {
    const base = summary?.state === "starting" ? "Starting" : "Working";
    const startMs =
      typeof log?.turnStartedAt === "number" && Number.isFinite(log.turnStartedAt)
        ? log.turnStartedAt
        : workingFallbackStartMs;
    if (startMs == null) return base;
    const sec = Math.max(0, Math.floor((Date.now() - startMs) / 1000));
    return `${base} · ${formatElapsed(sec)}`;
  }

  function tickWorkingPill() {
    const summary = store.sessions.get(sessionId);
    if (!summary || (summary.state !== "working" && summary.state !== "starting")) {
      stopWorkingTimer();
      workingFallbackStartMs = null;
      return;
    }
    if (!workingTextEl) return;
    const log = store.logs.get(sessionId);
    const nextText = formatWorkingPillLabel(summary, log);
    if (workingTextEl.textContent !== nextText) {
      workingTextEl.textContent = nextText;
    }
  }

  function syncWorkingTimer(summary) {
    const active = Boolean(
      summary && (summary.state === "working" || summary.state === "starting")
    );
    if (active) {
      if (workingFallbackStartMs === null) {
        workingFallbackStartMs = Date.now();
      }
      if (workingTickTimer === null) {
        workingTickTimer = setInterval(tickWorkingPill, 1000);
        if (workingTickTimer && typeof workingTickTimer.unref === "function") {
          workingTickTimer.unref();
        }
      }
    } else {
      workingFallbackStartMs = null;
      stopWorkingTimer();
    }
  }

  function isSessionDisabled(summary) {
    return (
      !summary ||
      summary.state === "stopped" ||
      summary.state === "failed" ||
      summary.state === "starting"
    );
  }

  function render() {
    const summary = store.sessions.get(sessionId);
    const log = store.logs.get(sessionId);
    const paneIdx = typeof getPaneIndex === "function" ? getPaneIndex() : 0;
    const isDisabled = isSessionDisabled(summary);
    const bp = summary?.blueprint && typeof summary.blueprint === "object" ? summary.blueprint : null;
    const bpActive = Boolean(bp && isActiveAgentState(summary?.state));

    // 1. Identity (blueprint avatar, harness, title, folder)
    const identitySig = JSON.stringify([
      summary?.harness || "",
      summary?.title || "",
      summary?.folder || "",
      bp
        ? [bp.id, bp.title, bp.tagline || "", bp.avatar?.kind, bp.avatar?.value, bp.avatar?.color]
        : null,
    ]);
    if (identitySig !== lastIdentitySig) {
      lastIdentitySig = identitySig;
      identity.textContent = "";
      mountedBpAvatarEl = null;
      lastAvatarActive = bpActive;
      if (summary) {
        if (bp) {
          mountedBpAvatarEl = renderAvatar(bp.avatar, {
            size: "sm",
            active: bpActive,
            className: "pane-bp-avatar",
          });
          mountedBpAvatarEl.title = bp.tagline ? `${bp.title} — ${bp.tagline}` : bp.title || "Agent blueprint";
          identity.appendChild(mountedBpAvatarEl);
        }

        const pill = document.createElement("span");
        pill.className = `harness-pill ${summary.harness}`;
        pill.textContent = summary.harness;
        identity.appendChild(pill);

        const folderEl = document.createElement("span");
        folderEl.className = "pane-folder";
        folderEl.textContent = summary.title || folderName(summary.folder);
        identity.appendChild(folderEl);

        const pathEl = document.createElement("span");
        pathEl.className = "pane-path";
        pathEl.textContent = summary.folder || "";
        pathEl.title = summary.folder || "";
        identity.appendChild(pathEl);
      }
    } else if (mountedBpAvatarEl && bpActive !== lastAvatarActive) {
      // Mutate active ring state in place so CSS transitions settle smoothly on working -> idle
      lastAvatarActive = bpActive;
      setAvatarActive(mountedBpAvatarEl, bpActive);
    }

    // 2. State pill
    syncWorkingTimer(summary);
    const statePillSig = summary?.state || "";
    if (statePillSig !== lastStatePillSig) {
      lastStatePillSig = statePillSig;
      statePillWrap.textContent = "";
      workingTextEl = null;
      if (summary) {
        let statePill = null;
        if (summary.state === "waiting") {
          statePill = document.createElement("button");
          statePill.type = "button";
          statePill.className = "pane-alert-pill";
          statePill.textContent = "! Needs you";
          statePill.title = "Jump to open request";
          statePill.addEventListener("click", (e) => {
            e.stopPropagation();
            const card = headerEl
              .closest(".pane")
              ?.querySelector(".chat-scroll .req-card:not(.resolved)");
            if (card) card.scrollIntoView({ behavior: "smooth", block: "center" });
          });
        } else if (summary.state === "working" || summary.state === "starting") {
          statePill = document.createElement("span");
          statePill.className = "pane-working-pill";
          const spin = document.createElement("span");
          spin.className = "pane-working-spinner";
          spin.setAttribute("aria-hidden", "true");
          workingTextEl = document.createElement("span");
          workingTextEl.className = "pane-working-text";
          workingTextEl.textContent = formatWorkingPillLabel(summary, log);
          statePill.appendChild(spin);
          statePill.appendChild(workingTextEl);
        } else if (summary.state === "failed") {
          statePill = document.createElement("span");
          statePill.className = "pane-failed-pill";
          statePill.textContent = "Failed";
        } else if (summary.state === "stopped") {
          statePill = document.createElement("span");
          statePill.className = "pane-stopped-pill";
          statePill.textContent = "Stopped";
        }
        if (statePill) statePillWrap.appendChild(statePill);
      }
    } else if (workingTextEl && (summary?.state === "working" || summary?.state === "starting")) {
      const nextText = formatWorkingPillLabel(summary, log);
      if (workingTextEl.textContent !== nextText) {
        workingTextEl.textContent = nextText;
      }
    }

    // 3. Run agent / Stop session / Promote / Focus-Zoom / Split / Close pane buttons
    const isLiveSession = Boolean(
      summary && summary.state !== "stopped" && summary.state !== "failed"
    );
    const layoutMode = getLayoutModeForCount(store.panes.length);
    const isZoomed = store.zoomedPane === paneIdx && store.panes.length >= 2;
    const showPromote =
      store.panes.length >= 3 && layoutMode === "main-stack" && paneIdx > 0 && store.zoomedPane === null;
    const winBtnsSig = `${store.panes.length}:${paneIdx}:${isLiveSession}:${isZoomed}:${showPromote}`;
    if (winBtnsSig !== lastWinBtnsSig) {
      lastWinBtnsSig = winBtnsSig;
      winBtnsWrap.textContent = "";
      if (ctx && typeof ctx.openBlueprintPicker === "function") {
        const runAgentBtn = document.createElement("button");
        runAgentBtn.type = "button";
        runAgentBtn.className = "pane-win-btn pane-run-agent-btn";
        runAgentBtn.title = "Launch an agent blueprint in this folder";
        runAgentBtn.textContent = "Run agent…";
        runAgentBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          const curIdx = typeof getPaneIndex === "function" ? getPaneIndex() : paneIdx;
          const curSummary = store.sessions.get(sessionId);
          ctx.openBlueprintPicker({
            folder: curSummary?.folder || "",
            parentSessionId: sessionId,
            targetPaneIndex: curIdx,
            placement: store.panes.length < 4 ? "split" : "current",
            anchorEl: runAgentBtn,
          });
        });
        winBtnsWrap.appendChild(runAgentBtn);
      }
      if (isLiveSession && ctx && typeof ctx.stopSession === "function") {
        const stopBtn = document.createElement("button");
        stopBtn.type = "button";
        stopBtn.className = "pane-win-btn pane-stop-btn";
        stopBtn.title = "Stop session process (can be resumed later; × only closes this pane)";
        stopBtn.setAttribute("aria-label", "Stop session");
        stopBtn.textContent = "■ Stop";
        stopBtn.addEventListener("click", async (e) => {
          e.stopPropagation();
          const curSummary = store.sessions.get(sessionId);
          if (!curSummary || curSummary.state === "stopped" || curSummary.state === "failed") {
            return;
          }
          if (
            (curSummary.state === "working" || curSummary.state === "waiting") &&
            typeof window !== "undefined" &&
            typeof window.confirm === "function"
          ) {
            const label = curSummary.title || folderName(curSummary.folder);
            const ok = window.confirm(
              `Stop active session "${label}"?\n\nAny in-progress turn will end. You can resume this session later.`
            );
            if (!ok) return;
          }
          stopBtn.disabled = true;
          stopBtn.textContent = "Stopping…";
          try {
            await ctx.stopSession(sessionId);
          } finally {
            if (stopBtn.isConnected) {
              stopBtn.disabled = false;
              stopBtn.textContent = "■ Stop";
            }
          }
        });
        winBtnsWrap.appendChild(stopBtn);
      }
      if (showPromote) {
        const promoteBtn = document.createElement("button");
        promoteBtn.type = "button";
        promoteBtn.className = "pane-win-btn pane-promote-btn";
        promoteBtn.title = "Swap this pane into the main left slot";
        promoteBtn.setAttribute("aria-label", "Promote to main pane");
        promoteBtn.textContent = "↖ Main";
        promoteBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          promotePaneToMain(typeof getPaneIndex === "function" ? getPaneIndex() : paneIdx);
        });
        winBtnsWrap.appendChild(promoteBtn);
      }
      if (store.panes.length >= 2) {
        const zoomBtn = document.createElement("button");
        zoomBtn.type = "button";
        zoomBtn.className = "pane-win-btn pane-zoom-btn" + (isZoomed ? " active" : "");
        zoomBtn.title = isZoomed
          ? "Restore split layout (Ctrl+Shift+M)"
          : "Focus-zoom this pane (Ctrl+Shift+M)";
        zoomBtn.setAttribute("aria-label", isZoomed ? "Restore split layout" : "Focus-zoom pane");
        zoomBtn.textContent = isZoomed ? "⤡" : "⤢";
        zoomBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          toggleZoomPane(typeof getPaneIndex === "function" ? getPaneIndex() : paneIdx);
        });
        winBtnsWrap.appendChild(zoomBtn);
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
        winBtnsWrap.appendChild(splitBtn);
      }
      if (ctx) {
        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "pane-win-btn pane-close-btn";
        closeBtn.title =
          store.panes.length > 1
            ? "Close pane"
            : "Close session view (return to blank chat)";
        closeBtn.setAttribute("aria-label", closeBtn.title);
        closeBtn.textContent = "×";
        closeBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          ctx.closePane(typeof getPaneIndex === "function" ? getPaneIndex() : paneIdx);
        });
        winBtnsWrap.appendChild(closeBtn);
      }
    }

    // Who does the coding work in this chat (ON-039)
    const opts = Array.isArray(log?.options) ? log.options : [];
    const worker = summary?.worker || null;
    const inAuto = (opts.find((o) => o.name === "mode")?.value || "auto") === "auto";
    const workerSig = worker ? JSON.stringify([worker, inAuto]) : "";
    if (workerSig !== lastWorkerSig) {
      lastWorkerSig = workerSig;
      workerWrap.textContent = "";
      workerWrap.hidden = !worker;
      if (worker) {
        workerWrap.appendChild(workerLine(worker, inAuto));
        const endBtn = document.createElement("button");
        endBtn.type = "button";
        endBtn.className = "btn btn-small pane-worker-end";
        endBtn.textContent = "End";
        endBtn.title = "This chat does its coding work itself again. Bridge asks you before that model gets work here.";
        endBtn.addEventListener("click", async (e) => {
          e.stopPropagation();
          endBtn.disabled = true;
          try {
            await ctx.ws.call("end_worker", { session: sessionId });
          } catch (err) {
            endBtn.disabled = false;
            showToast(err?.message || "That did not work", "error");
          }
        });
        workerWrap.appendChild(endBtn);
      }
    }

    // 4. Mid-session option selects (rebuilt ONLY when options/disabled/paneIdx/harness change)
    const optionsSig = JSON.stringify([
      opts,
      isDisabled,
      summary?.harness || "",
      paneIdx,
      store.settings?.model_aliases || {},
    ]);
    if (optionsSig !== lastOptionsSig) {
      lastOptionsSig = optionsSig;
      optionsWrap.textContent = "";
      for (const opt of opts) {
        const field = document.createElement("div");
        field.className = "hdr-field";

        const labelText = opt.label || opt.name;
        const selectId = `hdr-${sessionId}-${paneIdx}-${opt.name}`;

        const lbl = document.createElement("label");
        lbl.htmlFor = selectId;
        lbl.textContent = labelText;

        const sel = document.createElement("select");
        sel.id = selectId;
        sel.dataset.optName = opt.name;

        const choices = Array.isArray(opt.choices) ? opt.choices.slice() : [];
        const curVal = opt.value != null ? String(opt.value) : "";
        if (curVal && !choices.some((c) => String(c.value) === curVal)) {
          choices.unshift({ value: curVal, label: curVal });
        }
        for (const c of choices) {
          const o = document.createElement("option");
          o.value = String(c.value);
          o.textContent =
            opt.name === "model"
              ? formatModelLabel(summary?.harness || "", c.value) || String(c.label || c.value)
              : String(c.label || c.value);
          if (String(c.value) === curVal) o.selected = true;
          sel.appendChild(o);
        }

        if (opt.midsession === false) {
          sel.disabled = true;
          const who = summary?.harness ? `a session on ${toolName(summary.harness)}` : "this session";
          const why = `${labelText} is fixed when ${who} opens and cannot be changed mid-session.`;
          sel.title = why;
          field.title = why;
        } else if (isDisabled) {
          sel.disabled = true;
          sel.title = "Resume session to change options";
        } else {
          sel.addEventListener("change", async () => {
            const nextVal = sel.value;
            const now = store.sessions.get(sessionId);
            const inTurn = now?.state === "working" || now?.state === "waiting";
            sel.disabled = true;
            try {
              await ctx.ws.call("set_option", {
                session: sessionId,
                incarnation: getIncarnation(sessionId),
                name: opt.name,
                value: nextVal,
              });
              const note = store.harnesses[now?.harness]?.about?.change_note;
              if (inTurn && note) showToast(note);
            } catch (err) {
              sel.value = curVal;
              showToast(err.message || `Could not change ${labelText}`, "error");
            } finally {
              sel.disabled = isSessionDisabled(store.sessions.get(sessionId));
            }
          });
        }

        field.appendChild(lbl);
        field.appendChild(sel);
        optionsWrap.appendChild(field);
      }
    }

    // 5. Approval dropdown (shown only when summary.app_rules is true)
    const nativeAuto = opts.some((o) => o.name === "mode" && o.value === "native-auto");
    const approvalSig = JSON.stringify([
      nativeAuto,
      Boolean(summary?.app_rules),
      summary?.approval || "auto",
      isDisabled,
      paneIdx,
    ]);
    if (approvalSig !== lastApprovalSig) {
      lastApprovalSig = approvalSig;
      approvalWrap.textContent = "";
      if (summary?.app_rules && nativeAuto) {
        approvalWrap.textContent = "Native approvals";
        approvalWrap.title = store.harnesses[summary.harness]?.about?.mode_notes?.["native-auto"] || "";
      } else if (summary && summary.app_rules) {
        approvalWrap.title = "";
        const field = document.createElement("div");
        field.className = "hdr-field";

        const approvalId = `hdr-${sessionId}-${paneIdx}-approval`;
        const lbl = document.createElement("label");
        lbl.htmlFor = approvalId;
        lbl.textContent = "Approval";

        const sel = document.createElement("select");
        sel.id = approvalId;
        sel.dataset.control = "approval";

        const choices = [
          { value: "auto", label: "Auto" },
          { value: "ask", label: "Ask everything" },
        ];
        const curApproval = summary.approval || "auto";
        for (const c of choices) {
          const o = document.createElement("option");
          o.value = c.value;
          o.textContent = c.label;
          if (c.value === curApproval) o.selected = true;
          sel.appendChild(o);
        }

        if (isDisabled) {
          sel.disabled = true;
        } else {
          sel.addEventListener("change", async () => {
            const nextVal = sel.value;
            sel.disabled = true;
            try {
              await ctx.ws.call("set_approval", {
                session: sessionId,
                incarnation: getIncarnation(sessionId),
                approval: nextVal,
              });
            } catch (err) {
              sel.value = curApproval;
              showToast(err.message || "Could not change approval setting", "error");
            } finally {
              sel.disabled = isSessionDisabled(store.sessions.get(sessionId));
            }
          });
        }

        field.appendChild(lbl);
        field.appendChild(sel);
        approvalWrap.appendChild(field);
      }
    }

    // 6. Context-window meter (mutated in place — never disturbs focus or dropdowns)
    const ctxData = log?.context;
    const contextSig = ctxData ? `${ctxData.used}:${ctxData.size}` : "none";
    if (contextSig !== lastContextSig) {
      lastContextSig = contextSig;
      fill.classList.remove("warn", "crit");
      if (ctxData && ctxData.size > 0) {
        const used = Math.max(0, Number(ctxData.used) || 0);
        const size = Number(ctxData.size);
        const pct = Math.min(100, Math.round((used / size) * 100));
        fill.style.width = `${pct}%`;
        if (pct >= 90) fill.classList.add("crit");
        else if (pct >= 70) fill.classList.add("warn");
        meterText.textContent = `${pct}% · ${formatTokensShort(used)}/${formatTokensShort(size)}`;
        meter.title = `Context window usage: ${used.toLocaleString()} / ${size.toLocaleString()} tokens (${pct}%)`;
      } else {
        fill.style.width = "0%";
        meterText.textContent = "ctx —";
        meter.title = "Context window usage will appear after the first turn";
      }
    }
  }

  render();

  return {
    update: render,
    unmount() {
      stopWorkingTimer();
      workingTextEl = null;
    },
  };
}

export function mountDraftHeader(headerEl, getPaneIndex, ctx) {
  headerEl.textContent = "";

  const top = document.createElement("div");
  top.className = "pane-header-top";

  const identity = document.createElement("div");
  identity.className = "pane-identity draft-identity";

  const right = document.createElement("div");
  right.className = "pane-header-right";
  const winBtnsWrap = document.createElement("span");
  winBtnsWrap.className = "pane-win-btns";
  right.appendChild(winBtnsWrap);

  top.appendChild(identity);
  top.appendChild(right);

  const controls = document.createElement("div");
  controls.className = "pane-controls draft-controls";

  const harnessWrap = document.createElement("div");
  harnessWrap.className = "pane-options-group";
  const optionsWrap = document.createElement("div");
  optionsWrap.className = "pane-options-group";
  const blueprintWrap = document.createElement("div");
  blueprintWrap.className = "pane-options-group";
  const refreshWrap = document.createElement("div");
  refreshWrap.className = "pane-approval-group";

  controls.appendChild(harnessWrap);
  controls.appendChild(optionsWrap);
  controls.appendChild(blueprintWrap);
  controls.appendChild(refreshWrap);

  headerEl.appendChild(top);
  headerEl.appendChild(controls);

  let editingFolder = false;
  let lastIdentitySig = "";
  let lastWinBtnsSig = "";
  let lastHarnessSig = "";
  let lastOptionsSig = "";
  let lastBlueprintSig = "";
  let lastRefreshSig = "";

  function resolveIdx() {
    return typeof getPaneIndex === "function" ? getPaneIndex() : 0;
  }

  async function triggerProbe(harness) {
    if (!harness || !store.harnesses[harness] || !ctx || !ctx.probeHarness) return;
    if (draftProbingHarnesses.has(harness)) return;
    draftProbingHarnesses.add(harness);
    lastOptionsSig = "";
    lastRefreshSig = "";
    render();
    try {
      const res = await ctx.probeHarness(harness);
      setHarnessOptions(harness, res.options || []);
    } catch (err) {
      showToast(`Could not load ${toolName(harness)} options: ${err.message}`, "error");
    } finally {
      draftProbingHarnesses.delete(harness);
      lastOptionsSig = "";
      lastRefreshSig = "";
      render();
    }
  }

  function render() {
    const paneIdx = resolveIdx();
    const draft = ensurePaneDraft(paneIdx);
    const hasNativeBrowse = Boolean(window.pywebview?.api?.pick_folder);
    const folder = draft.folder || "";
    const showInput = editingFolder || !folder;
    const blueprints = Array.isArray(store.blueprints) ? store.blueprints : [];
    const selectedBp = draft.blueprintId
      ? blueprints.find((b) => b.id === draft.blueprintId) || null
      : null;

    // 1. Folder identity / picker
    const idSig = JSON.stringify([
      folder,
      showInput,
      hasNativeBrowse,
      selectedBp
        ? [selectedBp.id, selectedBp.display_title || selectedBp.name, selectedBp.avatar?.kind, selectedBp.avatar?.value, selectedBp.avatar?.color]
        : null,
    ]);
    if (idSig !== lastIdentitySig) {
      lastIdentitySig = idSig;
      identity.textContent = "";

      if (selectedBp) {
        const av = renderAvatar(selectedBp.avatar, { size: "xs", className: "draft-bp-avatar" });
        av.title = selectedBp.tagline
          ? `${selectedBp.display_title || selectedBp.name} — ${selectedBp.tagline}`
          : selectedBp.display_title || selectedBp.name;
        identity.appendChild(av);
      }

      const badge = document.createElement("span");
      badge.className = "draft-pill";
      badge.textContent = selectedBp ? selectedBp.display_title || selectedBp.name : "New Chat";
      identity.appendChild(badge);

      if (showInput) {
        const input = document.createElement("input");
        input.type = "text";
        input.className = "draft-folder-input";
        input.placeholder = `Folder path (e.g. ${EXAMPLE_FOLDER})`;
        input.value = folder;
        input.setAttribute("aria-label", "Target folder path");

        const commitFolder = () => {
          const val = input.value.trim();
          editingFolder = false;
          if (val !== folder) {
            if (val) saveLastFolder(val);
            updatePaneDraft(resolveIdx(), { folder: val });
          } else {
            lastIdentitySig = "";
            render();
          }
        };

        input.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            commitFolder();
          } else if (e.key === "Escape") {
            e.preventDefault();
            editingFolder = false;
            lastIdentitySig = "";
            render();
          }
        });
        input.addEventListener("blur", () => {
          if (input.value.trim()) {
            commitFolder();
          } else {
            editingFolder = false;
          }
        });
        identity.appendChild(input);

        if (hasNativeBrowse) {
          const browseBtn = document.createElement("button");
          browseBtn.type = "button";
          browseBtn.className = "pane-win-btn";
          browseBtn.textContent = "Browse…";
          browseBtn.addEventListener("mousedown", (e) => e.preventDefault());
          browseBtn.addEventListener("click", async () => {
            try {
              const picked = await window.pywebview.api.pick_folder();
              if (picked) {
                editingFolder = false;
                saveLastFolder(picked);
                updatePaneDraft(resolveIdx(), { folder: picked });
              }
            } catch (err) {
              showToast(`Folder dialog failed: ${err.message}`, "error");
            }
          });
          identity.appendChild(browseBtn);
        }
      } else {
        const nameEl = document.createElement("span");
        nameEl.className = "pane-folder";
        nameEl.textContent = folderName(folder);
        nameEl.title = folder;
        identity.appendChild(nameEl);

        const pathEl = document.createElement("span");
        pathEl.className = "pane-path";
        pathEl.textContent = folder;
        pathEl.title = folder;
        identity.appendChild(pathEl);

        const changeBtn = document.createElement("button");
        changeBtn.type = "button";
        changeBtn.className = "pane-win-btn";
        changeBtn.textContent = hasNativeBrowse ? "Browse…" : "Edit";
        changeBtn.title = "Change folder";
        changeBtn.addEventListener("click", async (e) => {
          e.stopPropagation();
          if (hasNativeBrowse) {
            try {
              const picked = await window.pywebview.api.pick_folder();
              if (picked) {
                saveLastFolder(picked);
                updatePaneDraft(resolveIdx(), { folder: picked });
              }
            } catch (err) {
              showToast(`Folder dialog failed: ${err.message}`, "error");
            }
          } else {
            editingFolder = true;
            lastIdentitySig = "";
            render();
            const inp = identity.querySelector(".draft-folder-input");
            if (inp) {
              inp.focus();
              inp.select();
            }
          }
        });
        identity.appendChild(changeBtn);
      }
    }

    // 2. Window buttons
    const draftLayoutMode = getLayoutModeForCount(store.panes.length);
    const draftIsZoomed = store.zoomedPane === paneIdx && store.panes.length >= 2;
    const draftShowPromote =
      store.panes.length >= 3 && draftLayoutMode === "main-stack" && paneIdx > 0 && store.zoomedPane === null;
    const winBtnsSig = `${store.panes.length}:${paneIdx}:${draftIsZoomed}:${draftShowPromote}`;
    if (winBtnsSig !== lastWinBtnsSig) {
      lastWinBtnsSig = winBtnsSig;
      winBtnsWrap.textContent = "";
      if (draftShowPromote) {
        const promoteBtn = document.createElement("button");
        promoteBtn.type = "button";
        promoteBtn.className = "pane-win-btn pane-promote-btn";
        promoteBtn.title = "Swap this pane into the main left slot";
        promoteBtn.setAttribute("aria-label", "Promote to main pane");
        promoteBtn.textContent = "↖ Main";
        promoteBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          promotePaneToMain(resolveIdx());
        });
        winBtnsWrap.appendChild(promoteBtn);
      }
      if (store.panes.length >= 2) {
        const zoomBtn = document.createElement("button");
        zoomBtn.type = "button";
        zoomBtn.className = "pane-win-btn pane-zoom-btn" + (draftIsZoomed ? " active" : "");
        zoomBtn.title = draftIsZoomed
          ? "Restore split layout (Ctrl+Shift+M)"
          : "Focus-zoom this pane (Ctrl+Shift+M)";
        zoomBtn.setAttribute("aria-label", draftIsZoomed ? "Restore split layout" : "Focus-zoom pane");
        zoomBtn.textContent = draftIsZoomed ? "⤡" : "⤢";
        zoomBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          toggleZoomPane(resolveIdx());
        });
        winBtnsWrap.appendChild(zoomBtn);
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
        winBtnsWrap.appendChild(splitBtn);
      }
      if (store.panes.length > 1 && ctx) {
        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "pane-win-btn";
        closeBtn.title = "Close pane";
        closeBtn.textContent = "×";
        closeBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          ctx.closePane(resolveIdx());
        });
        winBtnsWrap.appendChild(closeBtn);
      }
    }

    // 3. Harness selector
    const availableHarnesses = Object.keys(store.harnesses || {});
    const unavailableEntries = Object.entries(store.unavailable || {});
    const chosenHarness = draft.harness && store.harnesses[draft.harness]
      ? draft.harness
      : (availableHarnesses[0] || "");
    const harnessSig = JSON.stringify([chosenHarness, availableHarnesses, unavailableEntries, paneIdx]);
    if (harnessSig !== lastHarnessSig) {
      lastHarnessSig = harnessSig;
      harnessWrap.textContent = "";
      const field = document.createElement("div");
      field.className = "hdr-field";
      const id = `draft-${paneIdx}-harness`;
      const lbl = document.createElement("label");
      lbl.htmlFor = id;
      lbl.textContent = "Harness";
      const sel = document.createElement("select");
      sel.id = id;
      sel.dataset.control = "draft-harness";
      for (const name of availableHarnesses) {
        const o = document.createElement("option");
        o.value = name;
        o.textContent = toolName(name);
        if (name === chosenHarness) o.selected = true;
        sel.appendChild(o);
      }
      for (const [name, reason] of unavailableEntries) {
        const o = document.createElement("option");
        o.value = name;
        o.disabled = true;
        o.textContent = `${toolName(name)} (unavailable)`;
        o.title = String(reason || "Unavailable");
        sel.appendChild(o);
      }
      if (availableHarnesses.length === 0) {
        sel.disabled = true;
      }
      sel.addEventListener("change", () => {
        const nextH = sel.value;
        updatePaneDraft(resolveIdx(), { harness: nextH });
        if (nextH && needsDraftProbe(nextH)) {
          triggerProbe(nextH);
        }
      });
      field.appendChild(lbl);
      field.appendChild(sel);
      harnessWrap.appendChild(field);
    }

    // Auto-probe once on demand if cached options are empty
    if (chosenHarness && needsDraftProbe(chosenHarness) && !draftProbingHarnesses.has(chosenHarness)) {
      triggerProbe(chosenHarness);
    }

    // 4. Option selects (model, effort, mode)
    const info = chosenHarness ? store.harnesses[chosenHarness] : null;
    const opts = Array.isArray(info?.options) ? info.options : [];
    const probing = Boolean(chosenHarness && draftProbingHarnesses.has(chosenHarness));
    const optionsSig = JSON.stringify([
      chosenHarness,
      probing,
      opts,
      draft.options || {},
      paneIdx,
      store.settings?.model_aliases || {},
    ]);
    if (optionsSig !== lastOptionsSig) {
      lastOptionsSig = optionsSig;
      optionsWrap.textContent = "";

      if (probing) {
        const span = document.createElement("span");
        span.className = "draft-probing-hint";
        span.textContent = `Loading ${toolName(chosenHarness)} options…`;
        optionsWrap.appendChild(span);
      } else {
        const selectedModel = draft.options?.model || "";
        for (const opt of opts) {
          const field = document.createElement("div");
          field.className = "hdr-field";
          const selectId = `draft-${paneIdx}-${opt.name}`;
          const lbl = document.createElement("label");
          lbl.htmlFor = selectId;
          lbl.textContent = opt.label || opt.name;

          const sel = document.createElement("select");
          sel.id = selectId;
          sel.dataset.optName = opt.name;

          let choices = Array.isArray(opt.choices) ? opt.choices.slice() : [];
          if (selectedModel && opt.choices_by_model && typeof opt.choices_by_model === "object") {
            const perModel = opt.choices_by_model[selectedModel];
            if (Array.isArray(perModel) && perModel.length > 0) {
              choices = perModel.slice();
            }
          }

          const curVal =
            draft.options && draft.options[opt.name] != null
              ? String(draft.options[opt.name])
              : opt.value != null
              ? String(opt.value)
              : choices[0]
              ? String(choices[0].value)
              : "";

          if (curVal && !choices.some((c) => String(c.value) === curVal)) {
            choices.unshift({ value: curVal, label: curVal });
          }
          for (const c of choices) {
            const o = document.createElement("option");
            o.value = String(c.value);
            o.textContent =
              opt.name === "model"
                ? formatModelLabel(chosenHarness, c.value) || String(c.label || c.value)
                : String(c.label || c.value);
            if (String(c.value) === curVal) o.selected = true;
            sel.appendChild(o);
          }

          sel.addEventListener("change", () => {
            updatePaneDraft(resolveIdx(), { options: { [opt.name]: sel.value } });
          });

          field.appendChild(lbl);
          field.appendChild(sel);
          optionsWrap.appendChild(field);
        }
      }
    }

    // 5. Blueprint selector (Plain session or any discovered blueprint)
    const bpSig = JSON.stringify([
      draft.blueprintId || "",
      paneIdx,
      blueprints.map((b) => [b.id, b.display_title || b.name, b.source]),
    ]);
    if (bpSig !== lastBlueprintSig) {
      lastBlueprintSig = bpSig;
      blueprintWrap.textContent = "";
      const field = document.createElement("div");
      field.className = "hdr-field";
      const selectId = `draft-${paneIdx}-blueprint`;
      const lbl = document.createElement("label");
      lbl.htmlFor = selectId;
      lbl.textContent = "Blueprint";

      const sel = document.createElement("select");
      sel.id = selectId;
      sel.dataset.control = "draft-blueprint";

      const plainOpt = document.createElement("option");
      plainOpt.value = "";
      plainOpt.textContent = "Plain session";
      if (!draft.blueprintId) plainOpt.selected = true;
      sel.appendChild(plainOpt);

      for (const bp of blueprints) {
        const o = document.createElement("option");
        o.value = bp.id;
        const baseName = bp.display_title || bp.name;
        o.textContent = bp.source === "repo" ? `${baseName} (Repo)` : baseName;
        if (bp.id === draft.blueprintId) o.selected = true;
        sel.appendChild(o);
      }

      sel.addEventListener("change", () => {
        const nextId = sel.value || null;
        const nextDraft = applyBlueprintToDraft(resolveIdx(), nextId);
        if (nextDraft?.harness && needsDraftProbe(nextDraft.harness)) {
          triggerProbe(nextDraft.harness);
        }
      });

      field.appendChild(lbl);
      field.appendChild(sel);
      blueprintWrap.appendChild(field);
    }

    // 6. Refresh probe button
    const refreshSig = JSON.stringify([chosenHarness, probing]);
    if (refreshSig !== lastRefreshSig) {
      lastRefreshSig = refreshSig;
      refreshWrap.textContent = "";
      if (chosenHarness) {
        const refBtn = document.createElement("button");
        refBtn.type = "button";
        refBtn.className = "pane-win-btn draft-refresh-btn";
        refBtn.textContent = probing ? "…" : "↻";
        refBtn.title = `Refresh ${toolName(chosenHarness)} options`;
        refBtn.setAttribute("aria-label", `Refresh ${toolName(chosenHarness)} options`);
        refBtn.disabled = probing;
        refBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          triggerProbe(chosenHarness);
        });
        refreshWrap.appendChild(refBtn);
      }
    }
  }

  function onPyWebViewReady() {
    lastIdentitySig = "";
    render();
  }
  window.addEventListener("pywebviewready", onPyWebViewReady);

  render();

  return {
    update: render,
    focusFolderInput() {
      editingFolder = true;
      lastIdentitySig = "";
      render();
      const inp = identity.querySelector(".draft-folder-input");
      if (inp) {
        inp.focus();
        inp.select();
      }
    },
    unmount() {
      window.removeEventListener("pywebviewready", onPyWebViewReady);
    },
  };
}
