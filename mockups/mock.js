/* Interactive mockup driver for Bridge look review (no backend needed). */

(() => {
  const root = document.documentElement;
  const themeSelect = document.getElementById("theme-select");
  const workspaceView = document.getElementById("workspace-view");
  const usageView = document.getElementById("usage-view");
  const btnNavUsage = document.getElementById("btn-nav-usage");
  const btnBackWorkspace = document.getElementById("btn-back-workspace");
  const pane1 = document.getElementById("pane-1");
  const pane2 = document.getElementById("pane-2");
  const splitter = document.getElementById("pane-splitter");
  const slashMenu = document.getElementById("slash-menu");
  const slashList = document.getElementById("slash-menu-list");
  const btnSlashToggle = document.getElementById("btn-slash-toggle");
  const p1Input = document.getElementById("p1-input");
  const rowUnseenDone = document.getElementById("row-unseen-done");
  const btnReplayDone = document.getElementById("btn-replay-done");
  const newSessionModal = document.getElementById("new-session-modal");
  const btnNewSession = document.getElementById("btn-new-session");
  const btnModalClose = document.getElementById("btn-modal-close");
  const btnModalCancel = document.getElementById("btn-modal-cancel");
  const btnModalCreate = document.getElementById("btn-modal-create");

  /* ---- 1. Theme switcher ---- */
  function applyTheme(name) {
    root.dataset.theme = name;
    themeSelect.value = name;
  }

  themeSelect.addEventListener("change", () => {
    applyTheme(themeSelect.value);
  });

  /* ---- 2. Workspace <-> Usage view ---- */
  function showUsage(show) {
    workspaceView.hidden = show;
    usageView.hidden = !show;
    btnNavUsage.classList.toggle("active", show);
  }

  btnNavUsage.addEventListener("click", () => {
    showUsage(usageView.hidden);
  });

  btnBackWorkspace.addEventListener("click", () => showUsage(false));

  /* ---- 3. Focus panes & keyboard shortcuts ---- */
  function focusPane(paneEl) {
    showUsage(false);
    pane1.classList.toggle("focused", paneEl === pane1);
    pane2.classList.toggle("focused", paneEl === pane2);
  }

  pane1.addEventListener("mousedown", () => focusPane(pane1));
  pane2.addEventListener("mousedown", () => focusPane(pane2));

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!newSessionModal.hidden) {
        newSessionModal.hidden = true;
      } else if (!slashMenu.hidden) {
        setSlashOpen(false);
      }
      return;
    }
    if (e.ctrlKey && !e.shiftKey && !e.altKey) {
      if (e.key.toLowerCase() === "j") {
        e.preventDefault();
        focusPane(pane2);
      } else if (e.key === "1") {
        e.preventDefault();
        focusPane(pane1);
      } else if (e.key === "2") {
        e.preventDefault();
        focusPane(pane2);
      }
    }
  });

  /* ---- 4. Resizable pane splitter ---- */
  let dragging = false;

  splitter.addEventListener("mousedown", (e) => {
    e.preventDefault();
    dragging = true;
    splitter.classList.add("dragging");
    document.body.style.cursor = "col-resize";
  });

  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const rect = workspaceView.getBoundingClientRect();
    const minPx = 340;
    const clamped = Math.max(minPx, Math.min(rect.width - minPx - 10, e.clientX - rect.left));
    const pct = (clamped / rect.width) * 100;
    pane1.style.flex = `0 0 ${pct.toFixed(2)}%`;
    pane2.style.flex = "1 1 0";
  });

  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    splitter.classList.remove("dragging");
    document.body.style.cursor = "";
  });

  /* ---- 5. Slash command menu ---- */
  const slashItems = Array.from(slashList.querySelectorAll(".slash-item"));

  function setSlashOpen(open) {
    slashMenu.hidden = !open;
    btnSlashToggle.classList.toggle("active", open);
  }

  btnSlashToggle.addEventListener("click", () => {
    setSlashOpen(slashMenu.hidden);
    if (!slashMenu.hidden) p1Input.focus();
  });

  p1Input.addEventListener("input", () => {
    const val = p1Input.value;
    if (val.startsWith("/")) {
      setSlashOpen(true);
      const q = val.toLowerCase();
      let firstVisible = null;
      slashItems.forEach((btn) => {
        const match = btn.dataset.cmd.toLowerCase().includes(q);
        btn.hidden = !match;
        btn.classList.remove("active");
        if (match && !firstVisible) firstVisible = btn;
      });
      if (firstVisible) firstVisible.classList.add("active");
    } else {
      setSlashOpen(false);
    }
  });

  slashItems.forEach((btn) => {
    btn.addEventListener("click", () => {
      p1Input.value = btn.dataset.cmd + " ";
      setSlashOpen(false);
      p1Input.focus();
    });
  });

  /* ---- 6. Session list interactions & "Done · New" replay ---- */
  function markUnseenDone(unseen) {
    rowUnseenDone.dataset.unseen = unseen ? "true" : "false";
    const badge = rowUnseenDone.querySelector(".state-badge");
    if (badge) badge.textContent = unseen ? "Done · New" : "Done";
  }

  rowUnseenDone.addEventListener("click", () => {
    markUnseenDone(false);
  });

  btnReplayDone.addEventListener("click", () => {
    markUnseenDone(false);
    void rowUnseenDone.offsetWidth;
    markUnseenDone(true);
  });

  document.querySelectorAll('.session-row[data-session="demoapp"]').forEach((el) => {
    el.addEventListener("click", () => focusPane(pane1));
  });
  document.querySelectorAll('.session-row[data-session="sample_repo"]').forEach((el) => {
    el.addEventListener("click", () => focusPane(pane2));
  });

  /* ---- 7. Interactive Question & Request cards ---- */
  document.querySelectorAll(".q-opt").forEach((opt) => {
    opt.addEventListener("click", () => {
      const group = opt.closest(".question-options");
      if (!group) return;
      group.querySelectorAll(".q-opt").forEach((o) => o.classList.remove("selected"));
      opt.classList.add("selected");
    });
  });

  document.querySelectorAll("[data-resolve]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const card = btn.closest(".req-card");
      if (!card) return;
      const body = card.querySelector(".req-card-body");
      let status = body.querySelector(".card-status-resolved");
      if (!status) {
        status = document.createElement("div");
        status.className = "card-status-resolved";
        body.appendChild(status);
      }
      status.textContent = `Preview action: ${btn.dataset.resolve}`;
    });
  });

  /* ---- 8. New session modal ---- */
  btnNewSession.addEventListener("click", () => { newSessionModal.hidden = false; });
  btnModalClose.addEventListener("click", () => { newSessionModal.hidden = true; });
  btnModalCancel.addEventListener("click", () => { newSessionModal.hidden = true; });
  btnModalCreate.addEventListener("click", () => { newSessionModal.hidden = true; });
  newSessionModal.addEventListener("click", (e) => {
    if (e.target === newSessionModal) newSessionModal.hidden = true;
  });

  /* ---- 9. Usage view data & range switching ---- */
  const usageData = {
    today: {
      spend: "$4.82",
      unknown: "+3 turns unknown cost",
      turns: "38",
      split: "22 Claude · 16 agy",
      input: "1.94M",
      cache: "1.48M cache reads",
      output: "164k",
      think: "58k thinking tokens",
      byHarness: [
        { key: "claude", badge: "claude", turns: 22, input: "1,120,400", cache: "910,200", output: "88,100", thinking: "14,200", dollars: "$3.41", unknown: 0 },
        { key: "agy", badge: "agy", turns: 16, input: "821,900", cache: "574,000", output: "75,900", thinking: "43,800", dollars: "$1.41 est.", unknown: 3 },
      ],
      byModel: [
        { key: "claude-opus-4-6", turns: 14, input: "780,200", cache: "640,000", output: "61,400", thinking: "12,100", dollars: "$2.94", unknown: 0 },
        { key: "claude-sonnet-4-6", turns: 8, input: "340,200", cache: "270,200", output: "26,700", thinking: "2,100", dollars: "$0.47", unknown: 0 },
        { key: "gemini-4-neon", turns: 11, input: "610,500", cache: "430,000", output: "58,200", thinking: "38,400", dollars: "$1.41 est.", unknown: 1 },
        { key: "gemini-4-hydrogen", turns: 5, input: "211,400", cache: "144,000", output: "17,700", thinking: "5,400", dollars: "—", unknown: 2 },
      ],
      byFolder: [
        { key: "E:\\dev\\demoapp", turns: 16, input: "842,100", cache: "688,000", output: "68,900", thinking: "13,000", dollars: "$2.78", unknown: 0 },
        { key: "E:\\dev\\sample_repo", turns: 13, input: "675,200", cache: "462,200", output: "63,400", thinking: "39,600", dollars: "$1.57", unknown: 1 },
        { key: "E:\\dev\\bridge", turns: 9, input: "425,000", cache: "334,000", output: "31,700", thinking: "5,400", dollars: "$0.47", unknown: 2 },
      ],
    },
    "7d": {
      spend: "$29.64",
      unknown: "+9 turns unknown cost",
      turns: "214",
      split: "131 Claude · 83 agy",
      input: "11.8M",
      cache: "9.12M cache reads",
      output: "940k",
      think: "318k thinking tokens",
      byHarness: [
        { key: "claude", badge: "claude", turns: 131, input: "7,110,000", cache: "5,820,000", output: "548,000", thinking: "92,000", dollars: "$21.48", unknown: 0 },
        { key: "agy", badge: "agy", turns: 83, input: "4,690,000", cache: "3,300,000", output: "392,000", thinking: "226,000", dollars: "$8.16 est.", unknown: 9 },
      ],
      byModel: [
        { key: "claude-opus-4-6", turns: 79, input: "4,820,000", cache: "3,990,000", output: "372,000", thinking: "78,000", dollars: "$17.90", unknown: 0 },
        { key: "claude-sonnet-4-6", turns: 52, input: "2,290,000", cache: "1,830,000", output: "176,000", thinking: "14,000", dollars: "$3.58", unknown: 0 },
        { key: "gemini-4-neon", turns: 61, input: "3,740,000", cache: "2,680,000", output: "310,000", thinking: "194,000", dollars: "$8.16 est.", unknown: 3 },
        { key: "gemini-4-hydrogen", turns: 22, input: "950,000", cache: "620,000", output: "82,000", thinking: "32,000", dollars: "—", unknown: 6 },
      ],
      byFolder: [
        { key: "E:\\dev\\demoapp", turns: 88, input: "5,120,000", cache: "4,140,000", output: "410,000", thinking: "82,000", dollars: "$15.20", unknown: 1 },
        { key: "E:\\dev\\sample_repo", turns: 74, input: "4,230,000", cache: "3,090,000", output: "344,000", thinking: "198,000", dollars: "$10.42", unknown: 4 },
        { key: "E:\\dev\\beta-app", turns: 31, input: "1,510,000", cache: "1,190,000", output: "112,000", thinking: "18,000", dollars: "$2.68", unknown: 0 },
        { key: "E:\\dev\\bridge", turns: 21, input: "940,000", cache: "700,000", output: "74,000", thinking: "20,000", dollars: "$1.34", unknown: 4 },
      ],
    },
    "30d": {
      spend: "$112.40",
      unknown: "+27 turns unknown cost",
      turns: "842",
      split: "518 Claude · 324 agy",
      input: "46.2M",
      cache: "36.5M cache reads",
      output: "3.71M",
      think: "1.22M thinking tokens",
      byHarness: [
        { key: "claude", badge: "claude", turns: 518, input: "28,400,000", cache: "23,100,000", output: "2,190,000", thinking: "360,000", dollars: "$82.10", unknown: 0 },
        { key: "agy", badge: "agy", turns: 324, input: "17,800,000", cache: "13,400,000", output: "1,520,000", thinking: "860,000", dollars: "$30.30 est.", unknown: 27 },
      ],
      byModel: [
        { key: "claude-opus-4-6", turns: 312, input: "19,200,000", cache: "15,800,000", output: "1,490,000", thinking: "305,000", dollars: "$68.40", unknown: 0 },
        { key: "claude-sonnet-4-6", turns: 206, input: "9,200,000", cache: "7,300,000", output: "700,000", thinking: "55,000", dollars: "$13.70", unknown: 0 },
        { key: "gemini-4-neon", turns: 244, input: "14,300,000", cache: "10,900,000", output: "1,210,000", thinking: "740,000", dollars: "$30.30 est.", unknown: 8 },
        { key: "gemini-4-hydrogen", turns: 80, input: "3,500,000", cache: "2,500,000", output: "310,000", thinking: "120,000", dollars: "—", unknown: 19 },
      ],
      byFolder: [
        { key: "E:\\dev\\demoapp", turns: 341, input: "19,800,000", cache: "16,100,000", output: "1,580,000", thinking: "310,000", dollars: "$56.90", unknown: 4 },
        { key: "E:\\dev\\sample_repo", turns: 289, input: "16,500,000", cache: "12,400,000", output: "1,350,000", thinking: "760,000", dollars: "$39.80", unknown: 12 },
        { key: "E:\\dev\\beta-app", turns: 128, input: "6,200,000", cache: "5,100,000", output: "480,000", thinking: "80,000", dollars: "$10.60", unknown: 2 },
        { key: "E:\\dev\\bridge", turns: 84, input: "3,700,000", cache: "2,900,000", output: "300,000", thinking: "70,000", dollars: "$5.10", unknown: 9 },
      ],
    },
  };

  function fillTable(tbodyId, rows) {
    const tbody = document.getElementById(tbodyId);
    tbody.textContent = "";
    rows.forEach((r) => {
      const tr = document.createElement("tr");

      const tdKey = document.createElement("td");
      if (r.badge) {
        const pill = document.createElement("span");
        pill.className = `harness-pill ${r.badge}`;
        pill.textContent = r.key;
        tdKey.appendChild(pill);
      } else {
        tdKey.textContent = r.key;
        tdKey.style.fontFamily = "var(--mono)";
        tdKey.style.fontSize = "12px";
      }
      tr.appendChild(tdKey);

      [r.turns, r.input, r.cache, r.output, r.thinking].forEach((val) => {
        const td = document.createElement("td");
        td.className = "num";
        td.textContent = String(val);
        tr.appendChild(td);
      });

      const tdCost = document.createElement("td");
      tdCost.className = "num";
      const wrap = document.createElement("span");
      wrap.className = "cost-cell";
      const amt = document.createElement("span");
      amt.textContent = r.dollars;
      wrap.appendChild(amt);
      if (r.unknown > 0) {
        const unk = document.createElement("span");
        unk.className = "unknown-pill";
        unk.textContent = `+${r.unknown} unknown`;
        wrap.appendChild(unk);
      }
      tdCost.appendChild(wrap);
      tr.appendChild(tdCost);

      tbody.appendChild(tr);
    });
  }

  function renderUsage(rangeKey) {
    const d = usageData[rangeKey];
    document.getElementById("kpi-spend").textContent = d.spend;
    document.getElementById("kpi-unknown").textContent = d.unknown;
    document.getElementById("kpi-turns").textContent = d.turns;
    document.getElementById("kpi-split").textContent = d.split;
    document.getElementById("kpi-input").textContent = d.input;
    document.getElementById("kpi-cache").textContent = d.cache;
    document.getElementById("kpi-output").textContent = d.output;
    document.getElementById("kpi-think").textContent = d.think;
    fillTable("usage-by-harness", d.byHarness);
    fillTable("usage-by-model", d.byModel);
    fillTable("usage-by-folder", d.byFolder);
  }

  document.querySelectorAll("[data-range]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-range]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderUsage(btn.dataset.range);
    });
  });

  renderUsage("today");
})();
