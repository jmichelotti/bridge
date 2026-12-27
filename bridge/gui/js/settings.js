// Settings modal: per-extension file:// openers, bottom statusline toggle, monthly spend cap, who does the coding work in new chats.
// The section "Computers" belongs to computers.js, "Tasks from elsewhere" to tasks.js.

import { store, formatModelLabel, setHarnessOptions, showToast } from "./store.js";
import { needsDraftProbe } from "./header.js";
import { EXAMPLE_COMMAND, openerLabels } from "./system.js";

const OPENER_PRESETS = [
  ...Object.entries(openerLabels).map(([value, label]) => ({ value, label })),
  { value: "custom", label: "Custom command…" },
];

const PRESET_SET = new Set(Object.keys(openerLabels));

export function splitCommandArgs(raw) {
  const s = String(raw || "").trim();
  if (!s) return [];
  const args = [];
  let cur = "";
  let quote = null;
  for (let i = 0; i < s.length; i++) {
    const ch = s[i];
    if (quote) {
      if (ch === quote) {
        quote = null;
      } else {
        cur += ch;
      }
    } else if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (/\s/.test(ch)) {
      if (cur) {
        args.push(cur);
        cur = "";
      }
    } else {
      cur += ch;
    }
  }
  if (cur) args.push(cur);
  return args;
}

export function formatCommandArgs(argv) {
  if (!Array.isArray(argv)) return "";
  return argv
    .map((part) => {
      const s = String(part);
      return /\s/.test(s) ? `"${s}"` : s;
    })
    .join(" ");
}

export function initSettings(actions, computers, tasks) {
  const btnOpen = document.getElementById("btn-open-settings");
  const modal = document.getElementById("settings-modal");
  const btnClose = document.getElementById("btn-settings-close");
  const btnCancel = document.getElementById("btn-settings-cancel");
  const btnSave = document.getElementById("btn-settings-save");
  const chkStatusline = document.getElementById("set-show-statusline");
  const capInput = document.getElementById("set-monthly-cap");
  const defaultSel = document.getElementById("set-opener-default");
  const defaultCustomInput = document.getElementById("set-opener-default-custom");
  const extListEl = document.getElementById("set-ext-list");
  const btnAddExt = document.getElementById("btn-settings-add-ext");
  const errorEl = document.getElementById("set-error");

  const work = Object.fromEntries(
    ["", "-model", "-effort", "-effort-row", "-reviewer", "-reviewer-row"].map((part) => [part, document.getElementById(`set-work${part}`)])
  );

  if (!modal) {
    return { open() {}, close() {}, isOpen: () => false };
  }

  let extRows = [];
  let worker = null; // who does the coding work in new chats, as it will be saved: { harness, model, effort, reviewer }
  let workLoaded = false; // the models are there, so what the lists show may be saved

  function setError(msg) {
    if (!msg) {
      errorEl.hidden = true;
      errorEl.textContent = "";
    } else {
      errorEl.hidden = false;
      errorEl.textContent = msg;
    }
  }

  function syncDefaultCustomVisibility() {
    defaultCustomInput.hidden = defaultSel.value !== "custom";
  }

  function renderExtRows() {
    extListEl.textContent = "";
    if (extRows.length === 0) {
      const empty = document.createElement("div");
      empty.className = "settings-ext-empty";
      empty.textContent = "No per-extension overrides. All file links will use the default opener.";
      extListEl.appendChild(empty);
      return;
    }

    extRows.forEach((entry, idx) => {
      const row = document.createElement("div");
      const isCustom = entry.mode === "custom";
      row.className = "settings-ext-row" + (isCustom ? " has-custom" : "");

      const extInput = document.createElement("input");
      extInput.type = "text";
      extInput.className = "settings-input";
      extInput.placeholder = ".txt";
      extInput.value = entry.ext;
      extInput.setAttribute("aria-label", "File extension");
      extInput.addEventListener("input", () => {
        entry.ext = extInput.value;
      });
      row.appendChild(extInput);

      const sel = document.createElement("select");
      sel.setAttribute("aria-label", "Opener for extension");
      for (const opt of OPENER_PRESETS) {
        const o = document.createElement("option");
        o.value = opt.value;
        o.textContent = opt.label;
        if (opt.value === entry.mode) o.selected = true;
        sel.appendChild(o);
      }
      sel.addEventListener("change", () => {
        entry.mode = sel.value;
        renderExtRows();
      });
      row.appendChild(sel);

      if (isCustom) {
        const cmdInput = document.createElement("input");
        cmdInput.type = "text";
        cmdInput.className = "settings-input";
        cmdInput.placeholder = EXAMPLE_COMMAND;
        cmdInput.value = entry.customCmd;
        cmdInput.setAttribute("aria-label", "Custom command");
        cmdInput.addEventListener("input", () => {
          entry.customCmd = cmdInput.value;
        });
        row.appendChild(cmdInput);
      }

      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "btn btn-ghost";
      rmBtn.title = "Remove rule";
      rmBtn.setAttribute("aria-label", "Remove rule");
      rmBtn.textContent = "×";
      rmBtn.addEventListener("click", () => {
        extRows.splice(idx, 1);
        renderExtRows();
      });
      row.appendChild(rmBtn);

      extListEl.appendChild(row);
    });
  }

  function populateFromSettings(settings) {
    setError("");
    chkStatusline.checked = settings.show_statusline !== false;
    capInput.value =
      settings.monthly_spend_cap != null && Number.isFinite(Number(settings.monthly_spend_cap))
        ? String(settings.monthly_spend_cap)
        : "";

    const fo = settings.file_openers || {};
    const def = fo.default ?? "vscode";
    if (Array.isArray(def)) {
      defaultSel.value = "custom";
      defaultCustomInput.value = formatCommandArgs(def);
    } else if (typeof def === "string" && PRESET_SET.has(def.toLowerCase())) {
      defaultSel.value = def.toLowerCase();
      defaultCustomInput.value = "";
    } else {
      defaultSel.value = "vscode";
      defaultCustomInput.value = "";
    }
    syncDefaultCustomVisibility();

    const byExt = fo.by_extension && typeof fo.by_extension === "object" ? fo.by_extension : {};
    extRows = Object.entries(byExt)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([ext, val]) => {
        if (Array.isArray(val)) {
          return { ext, mode: "custom", customCmd: formatCommandArgs(val) };
        }
        const preset = typeof val === "string" && PRESET_SET.has(val.toLowerCase()) ? val.toLowerCase() : "vscode";
        return { ext, mode: preset, customCmd: "" };
      });
    renderExtRows();
  }

  // ---- who does the coding work in new Claude chats (ON-039) ----

  function choicesOf(harness, name) {
    const options = store.harnesses[harness]?.options;
    return (Array.isArray(options) ? options : []).find((o) => o.name === name) || {};
  }

  function fill(select, entries, chosen) {
    select.textContent = "";
    const all = entries.some(([value]) => value === chosen) ? entries : [...entries, [chosen, `${chosen.split("|").pop()} (not there now)`]];
    for (const [value, label] of all) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.appendChild(option);
    }
    select.value = chosen;
  }

  function renderWork() {
    const harnesses = Object.keys(store.harnesses || {}).filter((name) => store.harnesses[name].works);
    work[""].hidden = harnesses.length === 0;
    if (harnesses.length === 0) return;
    work["-model"].disabled = !workLoaded;
    if (!workLoaded) {
      fill(work["-model"], [["", "Loading models…"]], "");
    } else {
      const models = harnesses.flatMap((name) =>
        (choicesOf(name, "model").choices || []).filter((c) => c.value).map((c) => [`${name}|${c.value}`, formatModelLabel(name, c.value) || c.label])
      );
      fill(work["-model"], [["", "Claude does it"], ...models], worker ? `${worker.harness}|${worker.model}` : "");
    }
    const efforts = worker && workLoaded ? choicesOf(worker.harness, "effort") : {};
    const given = (efforts.choices_by_model?.[worker?.model] || efforts.choices || []).filter((c) => c.value);
    work["-effort-row"].hidden = given.length === 0;
    if (given.length > 0) fill(work["-effort"], [["", "Default"], ...given.map((c) => [String(c.value), c.label || c.value])], worker.effort || "");
    work["-reviewer-row"].hidden = !worker || !workLoaded;
    if (worker && workLoaded) {
      const others = (choicesOf(worker.harness, "model").choices || []).filter((c) => c.value && c.value !== worker.model);
      fill(work["-reviewer"], [["", "Nobody"], ...others.map((c) => [String(c.value), formatModelLabel(worker.harness, c.value) || c.label])], worker.reviewer?.model || "");
    }
  }

  async function loadWork() {
    const saved = store.settings.new_chat_worker;
    worker = saved ? { ...saved } : null;
    const missing = Object.keys(store.harnesses || {}).filter((name) => store.harnesses[name].works && needsDraftProbe(name));
    workLoaded = missing.length === 0;
    renderWork();
    if (workLoaded) return;
    try {
      for (const name of missing) {
        const res = await actions.probeHarness(name);
        setHarnessOptions(name, res.options || []);
      }
      workLoaded = true;
    } catch (err) {
      setError(`Could not load the models for coding work: ${err?.message || "unknown error"}`);
    }
    renderWork();
  }

  work["-model"]?.addEventListener("change", () => {
    const [harness, ...rest] = work["-model"].value.split("|");
    const model = rest.join("|");
    worker = model ? { harness, model, effort: null, reviewer: worker?.reviewer?.model === model ? null : worker?.reviewer || null } : null;
    renderWork();
  });
  work["-effort"]?.addEventListener("change", () => {
    worker = { ...worker, effort: work["-effort"].value || null };
  });
  work["-reviewer"]?.addEventListener("change", () => {
    const model = work["-reviewer"].value;
    worker = { ...worker, reviewer: model ? { model, effort: null } : null };
  });

  async function open() {
    if (actions && actions.loadSettings) {
      try {
        await actions.loadSettings();
      } catch (_) {}
    }
    populateFromSettings(store.settings);
    computers.fill(store.settings);
    tasks.fill(store.settings, store.taskSource);
    modal.hidden = false;
    if (work[""]) await loadWork();
  }

  function close() {
    modal.hidden = true;
    setError("");
  }

  async function save() {
    setError("");

    let monthlyCap = null;
    const rawCap = capInput.value.trim();
    if (rawCap !== "") {
      const num = Number(rawCap);
      if (!Number.isFinite(num) || num <= 0) {
        setError("Monthly spend cap must be a positive number (or leave blank).");
        capInput.focus();
        return;
      }
      monthlyCap = num;
    }

    let defaultOpener = defaultSel.value;
    if (defaultOpener === "custom") {
      const argv = splitCommandArgs(defaultCustomInput.value);
      if (argv.length === 0) {
        setError("Enter a custom command for the default opener.");
        defaultCustomInput.focus();
        return;
      }
      defaultOpener = argv;
    }

    const byExtension = {};
    for (const row of extRows) {
      const rawExt = String(row.ext || "").trim().toLowerCase();
      if (!rawExt) continue;
      const ext = rawExt.startsWith(".") ? rawExt : `.${rawExt}`;
      if (ext === "." || /[/\\\s]/.test(ext)) {
        setError(`Invalid file extension: "${row.ext}"`);
        return;
      }
      if (row.mode === "custom") {
        const argv = splitCommandArgs(row.customCmd);
        if (argv.length === 0) {
          setError(`Enter a custom command for ${ext}.`);
          return;
        }
        byExtension[ext] = argv;
      } else {
        byExtension[ext] = row.mode;
      }
    }

    btnSave.disabled = true;
    try {
      if (!(await tasks.ready())) return;
      await actions.saveSettings({
        show_statusline: Boolean(chkStatusline.checked),
        monthly_spend_cap: monthlyCap,
        file_openers: {
          default: defaultOpener,
          by_extension: byExtension,
        },
        ...(workLoaded ? { new_chat_worker: worker } : {}),
        ...computers.patch(),
        ...tasks.patch(),
      });
      close();
      showToast("Settings saved");
    } catch (err) {
      setError(err?.message || "Could not save settings.");
    } finally {
      btnSave.disabled = false;
    }
  }

  if (btnOpen) btnOpen.addEventListener("click", () => open());
  if (btnClose) btnClose.addEventListener("click", () => close());
  if (btnCancel) btnCancel.addEventListener("click", () => close());
  if (btnSave) btnSave.addEventListener("click", () => save());
  if (defaultSel) defaultSel.addEventListener("change", syncDefaultCustomVisibility);
  if (btnAddExt) {
    btnAddExt.addEventListener("click", () => {
      extRows.push({ ext: "", mode: "vscode", customCmd: "" });
      renderExtRows();
      const inputs = extListEl.querySelectorAll("input.settings-input");
      if (inputs.length > 0) inputs[inputs.length - 1].focus();
    });
  }

  modal.addEventListener("click", (e) => {
    if (e.target === modal) close();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !modal.hidden) {
      close();
    }
  });

  return {
    open,
    close,
    isOpen: () => !modal.hidden,
  };
}
