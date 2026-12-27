// Promptify & universal "Hand off to fresh session" modal.

import {
  store,
  folderName,
  defaultOptionsForHarness,
  getBacklogLastLaunch,
  normalizeFolderKey,
  normalizeModeForHarness,
  setHarnessOptions,
} from "./store.js";
import { computeBlueprintLaunchDefaults } from "./blueprints.js";
import { buildPromptFromItem } from "./backlog.js";
import { offerLine, sheetFor, sinceOffered } from "./offers.js";
import { EXAMPLE_FOLDER } from "./system.js";

const BACKLOG_KIND_NOUN = {
  task: "task",
  brain_dump: "brain dump",
  note: "note",
};

const BACKLOG_KIND_LABEL = {
  task: "Task",
  brain_dump: "Brain dump",
  note: "Note",
};

let handoffFieldCounter = 1;

function addSelectOpt(selectEl, value, label, selected = false) {
  const opt = document.createElement("option");
  opt.value = value;
  opt.textContent = label;
  if (selected) opt.selected = true;
  selectEl.appendChild(opt);
}

function makeField(labelText, buildControl) {
  const row = document.createElement("div");
  row.className = "form-row";
  const id = `handoff-field-${handoffFieldCounter++}`;
  const lbl = document.createElement("label");
  lbl.setAttribute("for", id);
  lbl.textContent = labelText;
  row.appendChild(lbl);
  row.appendChild(buildControl(id));
  return row;
}

async function pickFolderNative() {
  if (window.pywebview?.api?.pick_folder) {
    try {
      const p = await window.pywebview.api.pick_folder();
      return p ? String(p) : null;
    } catch (_) {
      return null;
    }
  }
  return null;
}

function formatPromptStats(text) {
  const raw = String(text || "");
  const trimmed = raw.trim();
  if (!trimmed) return "0 lines · 0 chars";
  const lines = raw.replace(/\r\n?/g, "\n").split("\n").length;
  return `${lines} ${lines === 1 ? "line" : "lines"} · ${raw.length.toLocaleString()} chars`;
}

export function resolveDefaultHandoffHarness(sourceHarness = "", storeRef = store) {
  const harnesses = storeRef?.harnesses || {};
  const available = Object.keys(harnesses);
  if (sourceHarness && harnesses[sourceHarness]) return sourceHarness;
  if (storeRef?.defaultHarness && harnesses[storeRef.defaultHarness]) {
    return storeRef.defaultHarness;
  }
  return available[0] || "";
}

export function computeHandoffOptions(harness, blueprint = null) {
  if (blueprint && typeof blueprint === "object") {
    return computeBlueprintLaunchDefaults(blueprint, harness);
  }
  return defaultOptionsForHarness(harness);
}

function findPromptifyBlueprint(storeRef = store) {
  const bps = Array.isArray(storeRef?.blueprints) ? storeRef.blueprints : [];
  return (
    bps.find((b) => b && b.id === "builtin:promptify") ||
    bps.find((b) => b && b.name === "promptify") ||
    null
  );
}

export function resolveBacklogLaunchDefaults(
  backlogItem,
  { preset = null, lastLaunch = null, storeRef = store } = {}
) {
  const item = backlogItem && typeof backlogItem === "object" ? backlogItem : {};
  const last =
    lastLaunch && typeof lastLaunch === "object"
      ? lastLaunch
      : getBacklogLastLaunch();
  const harnesses = storeRef?.harnesses || {};
  const bps = Array.isArray(storeRef?.blueprints) ? storeRef.blueprints : [];
  const isPromptify = preset === "promptify";

  let blueprintId = "";
  let selectedBp = null;

  if (isPromptify) {
    selectedBp = findPromptifyBlueprint(storeRef);
    blueprintId = selectedBp ? selectedBp.id : "builtin:promptify";
  } else if (item.default_blueprint_id) {
    blueprintId = String(item.default_blueprint_id);
    selectedBp = bps.find((b) => b && b.id === blueprintId) || null;
  } else if (last.blueprintId && last.blueprintId !== "builtin:promptify") {
    const found = bps.find((b) => b && b.id === last.blueprintId) || null;
    if (found) {
      blueprintId = found.id;
      selectedBp = found;
    }
  }

  let harness = "";
  if (item.default_harness && harnesses[item.default_harness]) {
    harness = item.default_harness;
  } else if (
    (isPromptify || item.default_blueprint_id) &&
    selectedBp?.harness &&
    harnesses[selectedBp.harness]
  ) {
    harness = selectedBp.harness;
  } else if (last.harness && harnesses[last.harness]) {
    harness = last.harness;
  } else if (selectedBp?.harness && harnesses[selectedBp.harness]) {
    harness = selectedBp.harness;
  } else {
    harness = resolveDefaultHandoffHarness("", storeRef);
  }

  const overrides = {};
  // 1. Blueprint defaults (lowest priority override)
  if (selectedBp) {
    if (selectedBp.model) overrides.model = selectedBp.model;
    if (selectedBp.effort) overrides.effort = selectedBp.effort;
    const bpRawMode = selectedBp.mode ? selectedBp.mode : selectedBp.read_only ? "plan" : "";
    const bpMode = normalizeModeForHarness(harness, bpRawMode);
    if (bpMode) overrides.mode = bpMode;
  } else if (isPromptify) {
    overrides.mode = normalizeModeForHarness(harness, "plan");
  }

  // 2. Persisted last backlog launch defaults (middle priority)
  const lastModelMatchesHarness = !last.harness || last.harness === harness;
  if (last.model && lastModelMatchesHarness) {
    overrides.model = last.model;
  }
  if (last.effort && (!isPromptify || !selectedBp?.effort)) {
    overrides.effort = last.effort;
  }
  if (last.mode && !isPromptify && !selectedBp?.read_only) {
    const normLastMode = normalizeModeForHarness(harness, last.mode);
    if (normLastMode) overrides.mode = normLastMode;
  }

  // 3. Sticky per-item defaults (highest priority)
  const itemModelMatchesHarness = !item.default_harness || item.default_harness === harness;
  if (item.default_model && itemModelMatchesHarness) {
    overrides.model = item.default_model;
  }
  if (item.default_effort) {
    overrides.effort = item.default_effort;
  }
  if (item.default_mode && !isPromptify) {
    const normItemMode = normalizeModeForHarness(harness, item.default_mode);
    if (normItemMode) overrides.mode = normItemMode;
  }

  return {
    harness,
    blueprintId,
    options: defaultOptionsForHarness(harness, overrides),
  };
}

export function initHandoff(actions) {
  const backdrop = document.getElementById("handoff-modal");

  function closeHandoffModal() {
    if (!backdrop) return;
    backdrop.hidden = true;
    backdrop.textContent = "";
  }

  function hasOpenModal() {
    return Boolean(backdrop && !backdrop.hidden);
  }

  function openHandoffModal(context = {}) {
    if (!backdrop) return;
    backdrop.textContent = "";

    const backlogItem =
      context.backlogItem && typeof context.backlogItem === "object"
        ? context.backlogItem
        : null;
    // What a triage offers (offers.js). The service launches it, so that a second click or window cannot do it again.
    const offer = context.offer && typeof context.offer === "object" ? context.offer : null;
    const sheet = offer ? sheetFor(offer, store.harnesses) : null;
    let useOffer = Boolean(offer);
    const isPromptifyPreset = Boolean(backlogItem && context.preset === "promptify");
    const itemFolderKey = backlogItem ? normalizeFolderKey(backlogItem.folder || "") : "";

    const sourceSessionId = context.sourceSessionId || null;
    const sourceSummary = sourceSessionId ? store.sessions.get(sourceSessionId) : null;
    const sourceTitle =
      context.sourceTitle ||
      sourceSummary?.title ||
      (sourceSummary?.folder ? folderName(sourceSummary.folder) : sourceSessionId || "");
    const initialFolder = String(
      context.folder ||
        sheet?.folder ||
        backlogItem?.folder ||
        sourceSummary?.folder ||
        (backlogItem?.outside ? "" : store.lastFolder) || // a task to sort is asked for its folder, and gets its tag
        ""
    ).trim();
    const initialPrompt = sheet
      ? sheet.text
      : context.promptText !== undefined
        ? String(context.promptText)
        : backlogItem
        ? buildPromptFromItem(backlogItem, store.taskSource)
        : "";

    const computeModalTitle = (targetFolderStr) => {
      if (backlogItem) {
        const noun = BACKLOG_KIND_NOUN[backlogItem.kind] || "task";
        const fLabel = targetFolderStr ? folderName(targetFolderStr) : "";
        if (isPromptifyPreset) {
          return fLabel ? `Promptify ${noun} in ${fLabel}` : `Promptify ${noun}`;
        }
        return fLabel ? `Run ${noun} in ${fLabel}` : `Run ${noun}`;
      }
      if (offer) return "Launch the offered session";
      return context.fromPromptCard
        ? "Launch fresh session from Prompt"
        : "Hand off to fresh session";
    };

    const modal = document.createElement("div");
    modal.className = "modal modal-wide handoff-modal";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");
    modal.setAttribute("aria-labelledby", "handoff-modal-title");

    // Header
    const head = document.createElement("div");
    head.className = "modal-head";
    const headTitles = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.id = "handoff-modal-title";
    h3.textContent = computeModalTitle(initialFolder);
    headTitles.appendChild(h3);
    const sub = document.createElement("div");
    sub.className = "settings-help";
    if (isPromptifyPreset) {
      sub.textContent =
        "Launches Bridge's Promptify blueprint in read-only plan mode to turn this item into a grounded fresh-session prompt, linked back to the backlog.";
    } else if (offer) {
      sub.textContent =
        "Starts a fresh session with what the triage offers, and links its tasks to it. Press Enter to start, or change anything first.";
    } else if (backlogItem) {
      sub.textContent =
        "Starts a fresh coding session linked to this backlog item. Press Enter to start immediately, or adjust the prompt, folder, or model first.";
    } else {
      sub.textContent =
        "Starts a brand-new coding session with zero prior chat history. Edit the prompt or pick a different harness/model before launching.";
    }
    headTitles.appendChild(sub);

    const btnClose = document.createElement("button");
    btnClose.type = "button";
    btnClose.className = "btn btn-ghost";
    btnClose.textContent = "×";
    btnClose.setAttribute("aria-label", "Close");
    btnClose.addEventListener("click", closeHandoffModal);

    head.appendChild(headTitles);
    head.appendChild(btnClose);
    modal.appendChild(head);

    const grid = document.createElement("div");
    grid.className = "form-grid handoff-body";

    let offerWarning = null;
    if (offer) {
      const pill = document.createElement("div");
      pill.className = "bp-launch-parent-pill handoff-offer-pill";
      pill.textContent = offerLine(offer);
      grid.appendChild(pill);
      const since = sinceOffered(offer, store.backlogItems);
      if (since.length > 0) {
        const line = document.createElement("div");
        line.className = "settings-help is-warn handoff-offer-since";
        line.textContent = since.join(" ");
        grid.appendChild(line);
      }
      offerWarning = document.createElement("div");
      offerWarning.className = "settings-help is-warn handoff-offer-warning";
      grid.appendChild(offerWarning);
    } else if (backlogItem) {
      const itemPill = document.createElement("div");
      itemPill.className = "bp-launch-parent-pill handoff-backlog-pill";
      const outside = backlogItem.outside;
      const kindLbl = outside ? `${outside.label} #${outside.key}` : `Backlog ${BACKLOG_KIND_LABEL[backlogItem.kind] || "Item"}`;
      itemPill.textContent = `${kindLbl} · ${backlogItem.title || backlogItem.id}`;
      grid.appendChild(itemPill);
      if (outside?.stage) {
        const taken = document.createElement("div");
        taken.className = "settings-help is-warn";
        taken.textContent = `This task is in the column “${outside.stage}”. A chat may be at work on it.`;
        grid.appendChild(taken);
      }
    } else if (sourceSessionId) {
      const linkPill = document.createElement("div");
      linkPill.className = "bp-launch-parent-pill";
      linkPill.textContent = `Fresh session · linked to ${sourceTitle || sourceSessionId}`;
      grid.appendChild(linkPill);
    }

    // Editable prompt textarea
    const promptRow = document.createElement("div");
    promptRow.className = "form-row";
    const promptHeadRow = document.createElement("div");
    promptHeadRow.className = "handoff-prompt-label-row";
    const promptLbl = document.createElement("label");
    const promptId = `handoff-field-${handoffFieldCounter++}`;
    promptLbl.setAttribute("for", promptId);
    promptLbl.textContent = "Prompt";
    const promptStats = document.createElement("span");
    promptStats.className = "handoff-prompt-stats";
    promptStats.textContent = formatPromptStats(initialPrompt);
    promptHeadRow.appendChild(promptLbl);
    promptHeadRow.appendChild(promptStats);

    const promptTa = document.createElement("textarea");
    promptTa.id = promptId;
    promptTa.className = "bp-textarea handoff-prompt-textarea";
    promptTa.rows = 10;
    promptTa.placeholder = "Prompt to send to the fresh session…";
    promptTa.value = initialPrompt;
    promptTa.addEventListener("input", () => {
      promptStats.textContent = formatPromptStats(promptTa.value);
    });
    promptRow.appendChild(promptHeadRow);
    promptRow.appendChild(promptTa);
    grid.appendChild(promptRow);

    // Target folder + Browse (+ Link / move checkbox in backlog launch mode)
    const folderRow = document.createElement("div");
    folderRow.className = "form-row";
    const folderId = `handoff-field-${handoffFieldCounter++}`;
    const fLbl = document.createElement("label");
    fLbl.setAttribute("for", folderId);
    fLbl.textContent = "Target Folder";
    const fInline = document.createElement("div");
    fInline.className = "form-row-inline";
    const fInput = document.createElement("input");
    fInput.id = folderId;
    fInput.type = "text";
    fInput.dataset.control = "handoff-folder";
    fInput.placeholder = EXAMPLE_FOLDER;
    fInput.value = initialFolder;
    const fBrowse = document.createElement("button");
    fBrowse.type = "button";
    fBrowse.className = "btn";
    fBrowse.textContent = "Browse…";

    let linkFolderRow = null;
    let linkFolderCb = null;

    const syncFolderDerivedUi = () => {
      const curFolder = fInput.value.trim();
      if (backlogItem) {
        h3.textContent = computeModalTitle(curFolder);
        if (linkFolderRow) {
          const targetKey = normalizeFolderKey(curFolder);
          const differs = Boolean(targetKey) && targetKey !== itemFolderKey;
          linkFolderRow.hidden = !differs;
        }
      }
    };

    fBrowse.addEventListener("click", async () => {
      const picked = await pickFolderNative();
      if (picked) {
        fInput.value = picked;
        syncFolderDerivedUi();
      }
    });
    fInput.addEventListener("input", syncFolderDerivedUi);
    fInline.appendChild(fInput);
    fInline.appendChild(fBrowse);
    folderRow.appendChild(fLbl);
    folderRow.appendChild(fInline);

    if (backlogItem) {
      linkFolderRow = document.createElement("label");
      linkFolderRow.className = "handoff-link-folder-row";
      linkFolderCb = document.createElement("input");
      linkFolderCb.type = "checkbox";
      linkFolderCb.className = "backlog-check";
      linkFolderCb.dataset.control = "handoff-link-folder";
      linkFolderCb.checked = true;
      const linkLblSpan = document.createElement("span");
      linkLblSpan.textContent = backlogItem.outside ? `Sort the task into this folder, also in ${backlogItem.outside.label}` : "Link / move item to this folder";
      linkFolderRow.appendChild(linkFolderCb);
      linkFolderRow.appendChild(linkLblSpan);
      folderRow.appendChild(linkFolderRow);
      syncFolderDerivedUi();
    }

    grid.appendChild(folderRow);

    // Harness + optional Blueprint row
    const availableHarnesses = Object.keys(store.harnesses || {});
    const resolvedBacklog = backlogItem
      ? resolveBacklogLaunchDefaults(backlogItem, {
          preset: context.preset || null,
          storeRef: store,
        })
      : null;

    let chosenHarness = sheet
      ? sheet.harness
      : resolvedBacklog
      ? resolvedBacklog.harness
      : resolveDefaultHandoffHarness(
          context.sourceHarness || sourceSummary?.harness || "",
          store
        );
    let selectedBlueprintId = resolvedBacklog ? resolvedBacklog.blueprintId : "";
    let useBacklogDefaults = Boolean(backlogItem);

    const getSelectedBlueprint = () =>
      selectedBlueprintId
        ? (store.blueprints || []).find((b) => b.id === selectedBlueprintId) || null
        : null;

    const topSelectors = document.createElement("div");
    topSelectors.className = "form-cols";

    let hSel = null;
    topSelectors.appendChild(
      makeField("Harness", (id) => {
        hSel = document.createElement("select");
        hSel.id = id;
        hSel.dataset.control = "handoff-harness";
        for (const hn of availableHarnesses) {
          addSelectOpt(hSel, hn, hn, hn === chosenHarness);
        }
        return hSel;
      })
    );

    let bpSel = null;
    topSelectors.appendChild(
      makeField("Blueprint (optional)", (id) => {
        bpSel = document.createElement("select");
        bpSel.id = id;
        bpSel.dataset.control = "handoff-blueprint";
        addSelectOpt(bpSel, "", "Plain session (no blueprint)", !selectedBlueprintId);
        const seenBp = new Set();
        for (const bp of store.blueprints || []) {
          seenBp.add(bp.id);
          const srcTag =
            bp.source === "builtin"
              ? "Built-in"
              : bp.source === "repo"
              ? "Repo"
              : "Library";
          addSelectOpt(
            bpSel,
            bp.id,
            `${bp.display_title || bp.name} (${srcTag})`,
            bp.id === selectedBlueprintId
          );
        }
        if (selectedBlueprintId && !seenBp.has(selectedBlueprintId)) {
          const fallbackLabel =
            selectedBlueprintId === "builtin:promptify"
              ? "Promptify (Built-in)"
              : selectedBlueprintId;
          addSelectOpt(bpSel, selectedBlueprintId, fallbackLabel, true);
        }
        bpSel.value = selectedBlueprintId || "";
        return bpSel;
      })
    );
    grid.appendChild(topSelectors);

    // Dynamic options (Model / Effort / Mode)
    const optsHost = document.createElement("div");
    optsHost.className = "form-cols bp-cols-3";
    grid.appendChild(optsHost);

    const currentOptions = {};
    let missing = ""; // what was offered and is not there any more
    const applyDefaultsForSelection = (hName) => {
      const offered = useOffer ? sheetFor(offer, store.harnesses) : null;
      if (offerWarning) {
        offerWarning.textContent = offered?.warning || "";
        offerWarning.hidden = !offered?.warning;
      }
      missing = offered?.missing || "";
      const defaults = offered
        ? { ...offered.options, ...(getSelectedBlueprint() ? { mode: modeOf(hName) } : {}) }
        : useBacklogDefaults && backlogItem
          ? resolveBacklogLaunchDefaults(backlogItem, {
              preset: context.preset || null,
              storeRef: store,
            }).options
          : computeHandoffOptions(hName, getSelectedBlueprint());
      for (const k of Object.keys(currentOptions)) delete currentOptions[k];
      Object.assign(currentOptions, defaults);
    };

    /** The mode of the chosen agent. An offer names none, and one that only reads must not run in Auto. */
    const modeOf = (hName) => computeHandoffOptions(hName, getSelectedBlueprint()).mode;

    const renderHarnessOpts = () => {
      optsHost.textContent = "";
      const hInfo = store.harnesses?.[chosenHarness];
      const opts = Array.isArray(hInfo?.options) ? hInfo.options : [];
      if (opts.length === 0) {
        for (const [k, label, vals] of [
          ["effort", "Effort", ["", "low", "medium", "high"]],
          ["mode", "Mode", ["", "default", "acceptEdits", "auto", "plan"]],
        ]) {
          optsHost.appendChild(
            makeField(label, (id) => {
              const s = document.createElement("select");
              s.id = id;
              s.dataset.option = k;
              for (const v of vals) {
                addSelectOpt(s, v, v || "(default)", (currentOptions[k] || "") === v);
              }
              s.addEventListener("change", () => {
                currentOptions[k] = s.value;
              });
              return s;
            })
          );
        }
        return;
      }

      for (const opt of opts) {
        let choices = Array.isArray(opt.choices) ? opt.choices : [];
        if (
          opt.name !== "model" &&
          currentOptions.model &&
          opt.choices_by_model &&
          Array.isArray(opt.choices_by_model[currentOptions.model])
        ) {
          choices = opt.choices_by_model[currentOptions.model];
        }
        optsHost.appendChild(
          makeField(opt.label || opt.name, (id) => {
            const sel = document.createElement("select");
            sel.id = id;
            sel.dataset.option = opt.name;
            const curVal = currentOptions[opt.name] ?? opt.value ?? "";
            for (const c of choices) {
              addSelectOpt(sel, c.value, c.label || c.value, String(c.value) === String(curVal));
            }
            if (choices.length > 0 && !choices.some((c) => String(c.value) === String(curVal))) {
              currentOptions[opt.name] = String(choices[0].value);
            }
            sel.addEventListener("change", () => {
              currentOptions[opt.name] = sel.value;
              if (offerWarning && ["model", missing].includes(opt.name)) offerWarning.hidden = true; // another one is chosen
              if (opt.name === "model") renderHarnessOpts();
            });
            return sel;
          })
        );
      }
    };

    const maybeProbeHarness = (hName) => {
      if (!hName || store.harnesses[hName]?.options || !actions?.probeHarness) return;
      actions
        .probeHarness(hName)
        .then((res) => {
          if (res?.options) {
            setHarnessOptions(hName, res.options);
            if (chosenHarness === hName && hasOpenModal()) {
              applyDefaultsForSelection(hName);
              renderHarnessOpts();
            }
          }
        })
        .catch(() => {});
    };

    if (chosenHarness) {
      applyDefaultsForSelection(chosenHarness);
      renderHarnessOpts();
      maybeProbeHarness(chosenHarness);
    }

    hSel.addEventListener("change", () => {
      useOffer = false;
      useBacklogDefaults = false;
      chosenHarness = hSel.value;
      applyDefaultsForSelection(chosenHarness);
      renderHarnessOpts();
      maybeProbeHarness(chosenHarness);
    });

    bpSel.addEventListener("change", () => {
      useBacklogDefaults = false;
      selectedBlueprintId = bpSel.value;
      const bp = getSelectedBlueprint();
      if (offer) {
        currentOptions.mode = modeOf(chosenHarness); // folder, model and effort stay as they were offered, or as they were chosen since
        renderHarnessOpts();
        return;
      }
      if (bp && bp.harness && store.harnesses[bp.harness]) {
        chosenHarness = bp.harness;
        hSel.value = chosenHarness;
      }
      applyDefaultsForSelection(chosenHarness);
      renderHarnessOpts();
      maybeProbeHarness(chosenHarness);
    });

    // Placement toggle (Open side-by-side vs Replace this pane)
    const canSplit = store.panes.length < 4;
    const requestedPlacement = context.placement || (canSplit ? "split" : "current");
    let placement = !canSplit && requestedPlacement === "split" ? "current" : requestedPlacement;

    const placeRow = document.createElement("div");
    placeRow.className = "bp-launch-placement";
    const placeLbl = document.createElement("span");
    placeLbl.className = "bp-folder-label";
    placeLbl.textContent = "Placement:";
    const placeSeg = document.createElement("div");
    placeSeg.className = "seg";

    const btnSplit = document.createElement("button");
    btnSplit.type = "button";
    btnSplit.dataset.placement = "split";
    btnSplit.textContent = "Open side-by-side";
    btnSplit.disabled = !canSplit;
    if (!canSplit) btnSplit.title = "Maximum 4 panes already open";

    const btnReplace = document.createElement("button");
    btnReplace.type = "button";
    btnReplace.dataset.placement = "current";
    btnReplace.textContent = "Replace this pane";

    const syncPlace = () => {
      btnSplit.classList.toggle("active", placement === "split");
      btnReplace.classList.toggle("active", placement === "current");
    };
    btnSplit.addEventListener("click", () => {
      if (!canSplit) return;
      placement = "split";
      syncPlace();
    });
    btnReplace.addEventListener("click", () => {
      placement = "current";
      syncPlace();
    });
    syncPlace();

    placeSeg.appendChild(btnSplit);
    placeSeg.appendChild(btnReplace);
    placeRow.appendChild(placeLbl);
    placeRow.appendChild(placeSeg);
    grid.appendChild(placeRow);

    const errEl = document.createElement("div");
    errEl.className = "modal-error";
    errEl.hidden = true;
    grid.appendChild(errEl);
    modal.appendChild(grid);

    // Footer actions
    const footer = document.createElement("div");
    footer.className = "modal-actions handoff-actions";

    const btnCancel = document.createElement("button");
    btnCancel.type = "button";
    btnCancel.className = "btn modal-actions-left";
    btnCancel.textContent = "Cancel";
    btnCancel.addEventListener("click", closeHandoffModal);

    const btnCompose = document.createElement("button");
    btnCompose.type = "button";
    btnCompose.className = "btn handoff-btn-compose";
    btnCompose.textContent = "Start & open in composer";
    btnCompose.title = "Create the fresh session and place this prompt in the composer so you can attach images or files first";

    const btnSendNow = document.createElement("button");
    btnSendNow.type = "button";
    btnSendNow.className = "btn btn-primary handoff-btn-send";
    btnSendNow.textContent = "Start & send now";
    btnSendNow.title = "Create the fresh session and send this prompt immediately (Ctrl+Enter)";

    async function submitHandoff(sendNow) {
      if (btnSendNow.disabled || btnCompose.disabled) return;
      errEl.hidden = true;
      const targetFolder = fInput.value.trim();
      if (!targetFolder) {
        errEl.textContent = "Choose a target folder first.";
        errEl.hidden = false;
        fInput.focus();
        return;
      }
      if (!chosenHarness) {
        errEl.textContent = "No harness is available.";
        errEl.hidden = false;
        return;
      }
      const promptValue = promptTa.value;
      if (sendNow && !promptValue.trim()) {
        errEl.textContent = "Prompt cannot be empty when sending immediately.";
        errEl.hidden = false;
        promptTa.focus();
        return;
      }

      btnCompose.disabled = true;
      btnSendNow.disabled = true;
      try {
        if (offer) {
          await actions.launchOffer(
            {
              offer: offer.offer,
              folder: targetFolder,
              harness: chosenHarness,
              options: { ...currentOptions },
              blueprintId: selectedBlueprintId || null,
              promptText: promptValue,
              sendNow,
            },
            { placement, targetPaneIndex: context.targetPaneIndex }
          );
        } else if (backlogItem && typeof actions.launchFromBacklog === "function") {
          const selectedBp = getSelectedBlueprint();
          const role =
            isPromptifyPreset ||
            selectedBlueprintId === "builtin:promptify" ||
            selectedBp?.name === "promptify"
              ? "promptify"
              : "work";
          const linkFolder = Boolean(
            linkFolderRow && !linkFolderRow.hidden && linkFolderCb && linkFolderCb.checked
          );
          await actions.launchFromBacklog(
            {
              itemId: backlogItem.id,
              item: backlogItem,
              folder: targetFolder,
              harness: chosenHarness,
              options: { ...currentOptions },
              blueprintId: selectedBlueprintId || null,
              promptText: promptValue,
              sendNow,
              role,
              preset: context.preset || null,
              linkFolder,
            },
            {
              placement,
              targetPaneIndex: context.targetPaneIndex,
            }
          );
        } else {
          await actions.handoffToFreshSession(
            {
              folder: targetFolder,
              harness: chosenHarness,
              options: { ...currentOptions },
              blueprintId: selectedBlueprintId || null,
              parentSessionId: sourceSessionId || undefined,
              promptText: promptValue,
              sendNow,
            },
            {
              placement,
              targetPaneIndex: context.targetPaneIndex,
            }
          );
        }
        closeHandoffModal();
      } catch (err) {
        errEl.textContent = err?.message || "Could not start fresh session.";
        errEl.hidden = false;
      } finally {
        btnCompose.disabled = false;
        btnSendNow.disabled = false;
      }
    }

    btnCompose.addEventListener("click", () => submitHandoff(false));
    btnSendNow.addEventListener("click", () => submitHandoff(true));
    btnSendNow.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        if (!e.repeat) submitHandoff(true); // the key that has opened this sheet may still be held
      }
    });
    fInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.altKey) {
        e.preventDefault();
        submitHandoff(true);
      }
    });
    promptTa.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        submitHandoff(true);
      }
    });

    footer.appendChild(btnCancel);
    footer.appendChild(btnCompose);
    footer.appendChild(btnSendNow);
    modal.appendChild(footer);

    backdrop.appendChild(modal);
    backdrop.hidden = false;

    requestAnimationFrame(() => {
      if (!fInput.value.trim()) {
        fInput.focus();
      } else if (offerWarning && !offerWarning.hidden) {
        optsHost.querySelector("select")?.focus(); // Enter must not start it with something else than was offered
      } else if ((backlogItem || offer) && promptTa.value.trim()) {
        btnSendNow.focus();
      } else {
        promptTa.focus();
      }
    });
  }

  if (backdrop) {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeHandoffModal();
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && hasOpenModal()) {
      closeHandoffModal();
    }
  });

  return {
    openHandoffModal,
    closeHandoffModal,
    hasOpenModal,
  };
}
