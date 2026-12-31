// Usage & Spend view: Today / 7 Days / 30 Days with By Harness, By Model, and By Folder tables.
// Unknown-cost turns are always kept separate from dollar totals, never folded into zero.

import { setView, setUsageSummary, formatDollars, formatWhen, showToast, store, toolName } from "./store.js";

function rangeStartSeconds(rangeKey) {
  const now = new Date();
  if (rangeKey === "today") {
    return new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000;
  }
  if (rangeKey === "7d") {
    return Date.now() / 1000 - 7 * 86400;
  }
  return Date.now() / 1000 - 30 * 86400;
}

function formatCompact(n) {
  const num = Number(n) || 0;
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(2)}M`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}k`;
  return String(num);
}

function formatExact(n) {
  return (Number(n) || 0).toLocaleString();
}

const SUBTITLE =
  "Sessions run in Bridge. Claude dollars are reported; agy dollars are list-price estimates. Unknown-cost turns are never folded into zero.";
const codexNote = (name) => ` ${name} rows cover every ${name} session on this PC; their plan usage is a list-price estimate, not a bill.`;

const vibeNote = (name) => ` ${name}'s plan usage is a list-price estimate, not a bill.`;

// Only the harness table knows whose plan an amount belongs to.
function formatPlanUsage(row, byHarness) {
  if (row.quota_dollars == null) return "—";
  const amount = formatDollars(row.quota_dollars);
  if (byHarness && (row.key === "codex" || row.key === "vibe")) return `~${amount}`;
  if (byHarness && row.key === "opencode") return `${amount} Go`;
  return amount;
}

export function initUsage(usageEl, ctx) {
  let currentRange = "today";
  let whose = "*"; // which computer's: "*" is all of them, null this one, else the number of another
  let refreshSeq = 0;

  // Build static shell once
  usageEl.textContent = "";

  const header = document.createElement("div");
  header.className = "usage-header";

  const h1 = document.createElement("h1");
  h1.textContent = "Usage & Spend";
  const subtitle = document.createElement("p");
  subtitle.className = "usage-subtitle";
  subtitle.textContent = SUBTITLE;

  const headerActions = document.createElement("div");
  headerActions.className = "usage-header-actions";

  const seg = document.createElement("div");
  seg.className = "seg";
  seg.setAttribute("role", "group");
  seg.setAttribute("aria-label", "Date range");

  const rangeButtons = [
    { key: "today", label: "Today" },
    { key: "7d", label: "7 Days" },
    { key: "30d", label: "30 Days" },
  ].map((item) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.dataset.range = item.key;
    btn.textContent = item.label;
    if (item.key === currentRange) btn.classList.add("active");
    btn.addEventListener("click", () => {
      currentRange = item.key;
      rangeButtons.forEach((b) => b.classList.toggle("active", b.dataset.range === currentRange));
      refresh();
    });
    seg.appendChild(btn);
    return btn;
  });

  const btnRefresh = document.createElement("button");
  btnRefresh.type = "button";
  btnRefresh.className = "btn btn-ghost";
  btnRefresh.textContent = "Refresh";
  btnRefresh.addEventListener("click", () => refresh());

  const btnBack = document.createElement("button");
  btnBack.type = "button";
  btnBack.id = "btn-back-workspace";
  btnBack.className = "btn";
  btnBack.textContent = "Back to Panes";
  btnBack.addEventListener("click", () => {
    if (ctx && ctx.showWorkspace) ctx.showWorkspace();
    else setView("workspace");
  });

  // Whose usage, as soon as there is another computer.
  const computersSeg = document.createElement("div");
  computersSeg.className = "seg";
  computersSeg.id = "usage-computers";
  computersSeg.setAttribute("role", "group");
  computersSeg.setAttribute("aria-label", "Computer");
  computersSeg.hidden = true;
  let drawnComputers = "";

  function renderComputers() {
    const others = store.usageSummary.computers.filter((c) => c.id !== null);
    if (whose !== "*" && whose !== null && !others.some((c) => c.id === whose)) whose = "*";
    computersSeg.hidden = others.length === 0;
    if (others.length === 0) return others;
    const choices = [["*", "All computers"], [null, "This computer"], ...others.map((c) => [c.id, c.name])];
    const now = JSON.stringify(choices);
    if (now !== drawnComputers) {
      drawnComputers = now;
      computersSeg.replaceChildren(
        ...choices.map(([id, label]) => {
          const btn = Object.assign(document.createElement("button"), { type: "button", textContent: label });
          btn.addEventListener("click", () => {
            whose = id;
            renderComputers();
            refresh();
          });
          return btn;
        })
      );
    }
    choices.forEach(([id], i) => {
      const other = others.find((c) => c.id === id);
      computersSeg.children[i].classList.toggle("active", id === whose);
      computersSeg.children[i].title = other ? `As of ${formatWhen(other.at)}` : "";
    });
    return others;
  }

  headerActions.appendChild(computersSeg);
  headerActions.appendChild(seg);
  headerActions.appendChild(btnRefresh);
  headerActions.appendChild(btnBack);
  header.appendChild(h1);
  header.appendChild(headerActions);
  header.appendChild(subtitle); // below the buttons: its length changes, and they must not move under the mouse
  usageEl.appendChild(header);

  // KPI Grid
  const kpiGrid = document.createElement("div");
  kpiGrid.className = "kpi-grid";

  function makeKpi(label, grid = kpiGrid) {
    const card = document.createElement("div");
    card.className = "kpi-card";
    const lbl = document.createElement("span");
    lbl.className = "kpi-label";
    lbl.textContent = label;
    const val = document.createElement("span");
    val.className = "kpi-value";
    val.textContent = "—";
    const sub = document.createElement("span");
    sub.className = "kpi-sub";
    card.appendChild(lbl);
    card.appendChild(val);
    card.appendChild(sub);
    grid.appendChild(card);
    return { val, sub };
  }

  const kpiSpend = makeKpi("Known Spend");
  const kpiTurns = makeKpi("Turns Recorded");
  const kpiInput = makeKpi("Input / Cached");
  const kpiOutput = makeKpi("Output + Thinking");
  usageEl.appendChild(kpiGrid);

  const quota = document.createElement("section");
  quota.id = "usage-agy-limits";
  quota.className = "usage-section";
  quota.hidden = true;
  usageEl.appendChild(quota);
  let lastLimits;

  function renderLimits() {
    const limits = store.usageSummary.month_by_harness?.agy?.limits;
    if (limits === lastLimits) return;
    lastLimits = limits;
    quota.textContent = "";
    quota.hidden = !limits?.windows?.length;
    if (quota.hidden) return;
    const heading = document.createElement("h2");
    const status = limits.source === "log" ? "Last known" : "As of";
    heading.textContent = `${toolName("agy")} · Account limits · ${status} ${new Date(limits.as_of * 1000).toLocaleString()}`;
    quota.appendChild(heading);
    const grid = document.createElement("div");
    grid.className = "kpi-grid";
    for (const w of limits.windows) {
      const { val, sub } = makeKpi(w.label, grid);
      val.textContent = w.used_percent == null ? "—" : `${w.used_percent}% used`;
      sub.textContent = w.resets_at ? `Resets ${new Date(w.resets_at * 1000).toLocaleString()}` : "Reset time unavailable";
    }
    quota.appendChild(grid);
  }

  const planHeaders = [];

  function makeTableSection(title, firstColHeader, id) {
    const section = document.createElement("div");
    section.className = "usage-section";
    const h2 = document.createElement("h2");
    h2.textContent = title;
    section.appendChild(h2);

    const table = document.createElement("table");
    table.className = "usage-table";

    const thead = document.createElement("thead");
    const tr = document.createElement("tr");
    [firstColHeader, "Turns", "Input", "Cache Read", "Output", "Thinking", "Dollars"].forEach((col, i) => {
      const th = document.createElement("th");
      if (i > 0) th.className = "num";
      th.textContent = col;
      tr.appendChild(th);
    });
    const planTh = document.createElement("th");
    planTh.className = "num";
    planTh.textContent = "Plan usage";
    planTh.hidden = true;
    tr.appendChild(planTh);
    planHeaders.push(planTh);
    thead.appendChild(tr);
    table.appendChild(thead);

    const tbody = document.createElement("tbody");
    tbody.id = id;
    table.appendChild(tbody);
    const tableWrap = document.createElement("div");
    tableWrap.className = "usage-table-wrap";
    tableWrap.appendChild(table);
    section.appendChild(tableWrap);
    usageEl.appendChild(section);
    return tbody;
  }

  const tbodyHarness = makeTableSection("By Harness", "Harness", "usage-by-harness");
  const tbodyModel = makeTableSection("By Model", "Model", "usage-by-model");
  const tbodyFolder = makeTableSection("By Folder", "Folder", "usage-by-folder");

  function fillTable(tbody, rows, asHarnessBadge) {
    tbody.textContent = "";
    const showPlan = (rows || []).some((r) => r.quota_dollars != null);
    const planTh = planHeaders[tbody === tbodyHarness ? 0 : tbody === tbodyModel ? 1 : 2];
    if (planTh) planTh.hidden = !showPlan;
    if (!rows || rows.length === 0) {
      const tr = document.createElement("tr");
      const td = document.createElement("td");
      td.colSpan = 7;
      td.className = "usage-empty-cell";
      td.textContent = "No turns recorded in this period.";
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    for (const r of rows) {
      const tr = document.createElement("tr");

      const tdKey = document.createElement("td");
      if (asHarnessBadge) {
        const pill = document.createElement("span");
        pill.className = `harness-pill ${r.key}`;
        pill.textContent = r.key || "(unknown)";
        tdKey.appendChild(pill);
      } else {
        tdKey.textContent = r.key || "(unknown)";
        tdKey.className = "usage-key-cell";
        tdKey.style.fontFamily = "var(--mono)";
        tdKey.style.fontSize = "12px";
      }
      tr.appendChild(tdKey);

      [
        formatExact(r.turns),
        formatExact(r.input),
        formatExact(r.cache_read),
        formatExact(r.output),
        formatExact(r.thinking),
      ].forEach((val, i) => {
        const td = document.createElement("td");
        td.className = "num";
        const untokened = Number(r.untokened_turns) || 0;
        td.textContent = i > 0 && untokened > 0 && untokened === Number(r.turns) ? "not reported" : val;
        tr.appendChild(td);
      });

      const tdCost = document.createElement("td");
      tdCost.className = "num";
      const wrap = document.createElement("span");
      wrap.className = "cost-cell";

      const amt = document.createElement("span");
      amt.textContent = formatDollars(r.dollars);
      wrap.appendChild(amt);

      if ((r.unknown_turns || 0) > 0) {
        const unk = document.createElement("span");
        unk.className = "unknown-pill";
        unk.textContent = `+${r.unknown_turns} unknown`;
        wrap.appendChild(unk);
      }

      tdCost.appendChild(wrap);
      tr.appendChild(tdCost);

      if (showPlan) {
        const tdPlan = document.createElement("td");
        tdPlan.className = "num";
        tdPlan.textContent = formatPlanUsage(r, asHarnessBadge);
        tr.appendChild(tdPlan);
      }
      tbody.appendChild(tr);
    }
  }

  function renderKpis(harnessRows) {
    let totalTurns = 0;
    let totalInput = 0;
    let totalCache = 0;
    let totalOutput = 0;
    let totalThinking = 0;
    let knownDollars = 0;
    let hasAnyKnownDollars = false;
    let totalUnknown = 0;

    for (const r of harnessRows || []) {
      totalTurns += Number(r.turns) || 0;
      totalInput += Number(r.input) || 0;
      totalCache += Number(r.cache_read) || 0;
      totalOutput += Number(r.output) || 0;
      totalThinking += Number(r.thinking) || 0;
      // Codex, Vibe and OpenCode Go are plan usage: their unpriced turns show on their own rows, not as unknown spend.
      if (r.key !== "codex" && r.key !== "vibe") totalUnknown += (Number(r.unknown_turns) || 0) - (Number(r.unknown_go_turns) || 0);
      if (r.dollars != null) {
        knownDollars += Number(r.dollars);
        hasAnyKnownDollars = true;
      }
    }

    if (totalTurns === 0) {
      kpiSpend.val.textContent = "$0.00";
    } else if (hasAnyKnownDollars) {
      kpiSpend.val.textContent = formatDollars(knownDollars);
    } else {
      kpiSpend.val.textContent = "—";
    }

    kpiSpend.sub.textContent = "";
    if (totalUnknown > 0) {
      const pill = document.createElement("span");
      pill.className = "unknown-pill";
      pill.textContent = `+${totalUnknown} ${totalUnknown === 1 ? "turn" : "turns"} unknown cost`;
      kpiSpend.sub.appendChild(pill);
    } else {
      kpiSpend.sub.textContent = totalTurns > 0 ? "All turns priced" : "No spend recorded";
    }

    kpiTurns.val.textContent = formatExact(totalTurns);
    kpiTurns.sub.textContent =
      harnessRows && harnessRows.length > 0
        ? harnessRows.map((r) => `${r.turns} ${r.key}`).join(" · ")
        : "0 turns";

    kpiInput.val.textContent = formatCompact(totalInput);
    kpiInput.sub.textContent = `${formatCompact(totalCache)} cache reads`;

    kpiOutput.val.textContent = formatCompact(totalOutput + totalThinking);
    kpiOutput.sub.textContent = `${formatCompact(totalThinking)} thinking tokens`;
  }

  let harnessRows = []; // as the table shows them

  function renderSubtitle() {
    const has = (key) => harnessRows.some((r) => r.key === key);
    const shown = store.usageSummary.computers.filter((c) => c.id !== null && (whose === "*" || c.id === whose));
    const where = shown.length === 0 ? "on this PC" : whose === "*" ? "on all your computers" : `on ${shown[0].name}`;
    subtitle.textContent =
      SUBTITLE +
      (has("codex") ? codexNote(toolName("codex")).replace("on this PC", where) : "") +
      (has("vibe") ? vibeNote(toolName("vibe")) : "") +
      shown.map((c) => ` The figures of ${c.name} are as of ${formatWhen(c.at)}.`).join("");
  }

  async function refreshSidebarSummary() {
    try {
      const res = await ctx.ws.call("usage_summary");
      setUsageSummary(res);
      renderComputers();
      renderSubtitle(); // it may be the first time that there is another computer
    } catch (_) {}
  }

  async function refresh() {
    const seq = ++refreshSeq;
    const range = currentRange;
    const since = rangeStartSeconds(range);
    const others = renderComputers();
    const asked = others.length > 0 ? { since, computer: whose } : { since };
    try {
      const [byHarness, byModel, byFolder] = await Promise.all([
        ctx.ws.call("usage", { ...asked, group_by: "harness" }),
        ctx.ws.call("usage", { ...asked, group_by: "model" }),
        ctx.ws.call("usage", { ...asked, group_by: "folder" }),
      ]);
      if (seq !== refreshSeq) return;
      renderKpis(byHarness.rows || []);
      harnessRows = byHarness.rows || [];
      renderSubtitle();
      fillTable(tbodyHarness, byHarness.rows || [], true);
      fillTable(tbodyModel, byModel.rows || [], false);
      fillTable(tbodyFolder, byFolder.rows || [], false);
      if (range === "today") {
        refreshSidebarSummary();
      }
    } catch (err) {
      if (seq === refreshSeq) {
        showToast(`Could not load usage: ${err.message}`, "error");
      }
    }
  }

  return {
    refresh,
    renderLimits,
    refreshSidebarSummary,
  };
}
