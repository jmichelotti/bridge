// Interactive request cards: permission, question, and plan approval.
// Also renders compact "auto-allowed: <rule>" notes for auto-approved requests.

import { store, getIncarnation, showToast } from "./store.js";
import { renderMarkdown } from "./markdown.js";
import { buildHandOver } from "./helpers.js";

function appendCardShortcutBadge(btn, keyLabel) {
  const kbd = document.createElement("kbd");
  kbd.className = "card-kbd";
  kbd.setAttribute("aria-hidden", "true");
  kbd.textContent = String(keyLabel);
  btn.appendChild(kbd);
}

function isEditableElement(target) {
  if (!target || typeof target !== "object") return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  if (target.isContentEditable) return true;
  return false;
}

function extractDigitKey(event) {
  const k = String(event?.key || "");
  if (/^[1-9]$/.test(k)) return k;
  const code = String(event?.code || "");
  const m = code.match(/^Digit([1-9])$/);
  return m ? m[1] : "";
}

export function handleRequestCardShortcut(event, focusedPaneEl) {
  if (!event || !focusedPaneEl) return false;
  if (event.isComposing || event.ctrlKey || event.metaKey || event.shiftKey) return false;

  const isAlt = Boolean(event.altKey);
  const editable = isEditableElement(event.target);
  if (!isAlt && editable) return false;

  const card =
    focusedPaneEl.querySelector(".req-card.is-shortcut-target") ||
    focusedPaneEl.querySelector(".req-card:not(.resolved)");
  if (!card || card.classList?.contains("resolved")) return false;

  const digit = extractDigitKey(event);
  if (digit) {
    const btns = card.querySelectorAll("button");
    const targetBtn = Array.from(btns).find(
      (b) => b.dataset && b.dataset.shortcutKey === digit
    );
    if (targetBtn && !targetBtn.disabled) {
      if (typeof event.preventDefault === "function") event.preventDefault();
      targetBtn.click();
      return true;
    }
    return false;
  }

  if (event.key === "Enter") {
    const btns = card.querySelectorAll("button");
    const submitBtn = Array.from(btns).find(
      (b) => b.dataset && b.dataset.shortcutSubmit === "true"
    );
    if (submitBtn && !submitBtn.disabled) {
      if (typeof event.preventDefault === "function") event.preventDefault();
      submitBtn.click();
      return true;
    }
  }

  return false;
}

function toolSummaryText(tool) {
  if (!tool || typeof tool !== "object") return "(unknown tool)";
  if (tool.command) return tool.command;
  if (tool.path) return tool.path;
  if (tool.raw && Object.keys(tool.raw).length > 0) {
    try {
      return JSON.stringify(tool.raw, null, 2);
    } catch (_) {}
  }
  return tool.name || "(tool)";
}

function closedStatusInfo(closedData) {
  const outcome = closedData?.outcome || "closed";
  const by = closedData?.by || "";
  const note = closedData?.note ? ` — ${closedData.note}` : "";

  if (outcome === "allowed") {
    return { text: `Allowed${by === "operator" ? " by operator" : ""}${note}`, cls: "" };
  }
  if (outcome === "denied") {
    return { text: `Denied${by === "operator" ? " by operator" : ""}${note}`, cls: "denied" };
  }
  if (outcome === "approved") {
    return { text: `Plan approved${note}`, cls: "" };
  }
  if (outcome === "rejected") {
    return { text: `Plan rejected${note}`, cls: "denied" };
  }
  if (outcome === "answered") {
    return { text: `Answered${note}`, cls: "" };
  }
  if (outcome === "lost") {
    return { text: "Withdrawn / no longer open", cls: "lost" };
  }
  return { text: `${outcome}${note}`, cls: "lost" };
}

export function renderRequestCard(entry, sessionId, ctx, options = {}) {
  const data = entry.data || {};
  const closed = entry._closed;
  const closedData = closed?.data || null;
  const kind = data.kind || "permission";
  const answerBy = data.answer_by || "request";
  const summary = store.sessions.get(sessionId);

  // Auto-allowed permission renders as a compact inline note, not an interactive card.
  if (kind === "permission" && closedData && closedData.by === "auto" && closedData.outcome === "allowed") {
    const note = document.createElement("div");
    note.className = "auto-allowed-note";
    note.dataset.requestId = data.request_id || "";

    const cmd = document.createElement("span");
    cmd.className = "auto-allowed-cmd";
    const toolLabel = data.tool?.name ? `${data.tool.name}: ` : "";
    cmd.textContent = `${toolLabel}${toolSummaryText(data.tool)}`;
    cmd.title = cmd.textContent;

    const tag = document.createElement("span");
    tag.className = "auto-allowed-tag";
    tag.textContent = `auto-allowed: ${closedData.rule || "rule"}`;

    note.appendChild(cmd);
    note.appendChild(tag);
    return note;
  }

  const card = document.createElement("article");
  card.className = `req-card kind-${kind}` + (closed ? " resolved" : "");
  card.dataset.card = kind;
  card.dataset.requestId = data.request_id || "";
  if (!closed) {
    card.tabIndex = -1;
  }

  // Header
  const head = document.createElement("div");
  head.className = "req-card-head";

  const title = document.createElement("span");
  const isHandOver = kind === "permission" && data.tool?.shape === "helper";
  if (isHandOver) title.textContent = data.tool.raw?.look_in === "work" ? "Give work to another model?" : "Ask another model?";
  else if (kind === "permission") title.textContent = "Permission needed";
  else if (kind === "question") title.textContent = "Question";
  else if (kind === "plan") title.textContent = "Plan approval";
  else title.textContent = "Request";
  head.appendChild(title);

  const badges = document.createElement("span");
  badges.className = "req-head-badges";

  if (data.outside_sandbox) {
    const chip = document.createElement("span");
    chip.className = "card-chip sandbox-warn";
    chip.textContent = "Outside sandbox";
    badges.appendChild(chip);
  }
  if (kind === "permission" && data.tool?.name) {
    const chip = document.createElement("span");
    chip.className = "card-chip msg-note";
    chip.textContent = data.tool.name;
    badges.appendChild(chip);
  }
  if (answerBy === "message") {
    const chip = document.createElement("span");
    chip.className = "card-chip msg-note";
    chip.textContent = "Answered by message";
    badges.appendChild(chip);
  } else if (kind === "plan") {
    const chip = document.createElement("span");
    chip.className = "card-chip msg-note";
    chip.textContent = "Plan";
    badges.appendChild(chip);
  }

  head.appendChild(badges);
  card.appendChild(head);

  const body = document.createElement("div");
  body.className = "req-card-body";
  card.appendChild(body);

  let errorEl = null;
  function showCardError(msg) {
    if (!errorEl) {
      errorEl = document.createElement("div");
      errorEl.className = "card-error";
      body.appendChild(errorEl);
    }
    errorEl.textContent = msg;
  }

  if (options.initialError) {
    showCardError(options.initialError);
  }

  async function handleRefusal(err) {
    const msg = err?.message || "Request could not be answered.";
    showToast(msg, "error");
    if (ctx.refreshSessionList) await ctx.refreshSessionList();
    if (ctx.resubscribeSession) await ctx.resubscribeSession(sessionId);
    // Redraw this card from the current log state (Task 12 Step 3)
    if (!card.parentNode) return;
    const log = store.logs.get(sessionId);
    const latestEntry = log?.requestsById?.get(data.request_id) || entry;
    const replacement = renderRequestCard(latestEntry, sessionId, ctx, {
      initialError: latestEntry._closed ? null : msg,
      onReplaced: options.onReplaced,
    });
    if (card.parentNode) {
      card.parentNode.replaceChild(replacement, card);
      if (typeof options.onReplaced === "function") {
        options.onReplaced(replacement);
      }
    }
  }

  // A card that is taken as a message is claimed by its id and the hash of its text; Bridge makes the message. A card
  // whose text could not be made has no hash and is answered with a message of the page's own.
  async function sendMessageAnswer(answer, words) {
    const base = { session: sessionId, incarnation: getIncarnation(sessionId) };
    if (data.card_hash) {
      await ctx.ws.call("answer_card", { ...base, card: data.request_id, hash: data.card_hash, answer });
    } else {
      await ctx.ws.call("send", { ...base, blocks: [{ type: "text", text: words }] });
    }
  }

  function disableButtons(container, disabled) {
    container.querySelectorAll("button, input").forEach((el) => {
      el.disabled = disabled;
    });
  }

  /* ---- 1. Permission card ---- */
  if (kind === "permission") {
    const tool = data.tool || {};
    if (isHandOver) {
      body.appendChild(buildHandOver(tool.raw || {}, summary?.harness));
    } else {
      const cmdBox = document.createElement("div");
      cmdBox.className = "perm-command";
      cmdBox.textContent = toolSummaryText(tool);
      body.appendChild(cmdBox);
    }

    if (data.reason) {
      const why = document.createElement("div");
      why.className = "perm-reason";
      why.textContent = data.reason;
      body.appendChild(why);
    }

    if (tool.shape && tool.shape !== "other" && !isHandOver) {
      const meta = document.createElement("div");
      meta.className = "perm-meta";
      if (tool.shape === "command") {
        meta.textContent = data.outside_sandbox
          ? "Shell command requesting execution outside the sandbox."
          : "Shell command request.";
      } else if (tool.shape === "edit") {
        meta.textContent = "File edit request.";
      } else if (tool.shape === "read") {
        meta.textContent = "File read request.";
      }
      body.appendChild(meta);
    }

    if (closed) {
      const info = closedStatusInfo(closedData);
      const st = document.createElement("div");
      st.className = "card-status-resolved" + (info.cls ? ` ${info.cls}` : "");
      st.textContent = info.text;
      body.appendChild(st);
    } else {
      const actionsRow = document.createElement("div");
      actionsRow.className = "req-actions";

      const allowBtn = document.createElement("button");
      allowBtn.type = "button";
      allowBtn.className = "btn btn-needs";
      allowBtn.dataset.shortcutKey = "1";
      allowBtn.title = "Allow (1 or Alt+1)";
      appendCardShortcutBadge(allowBtn, "1");
      allowBtn.appendChild(document.createTextNode("Allow"));

      let addListBtn = null;
      if (summary?.app_rules && data.outside_sandbox && tool.shape === "command" && tool.command) {
        addListBtn = document.createElement("button");
        addListBtn.type = "button";
        addListBtn.className = "btn";
        addListBtn.dataset.shortcutKey = "2";
        addListBtn.title = "Allow & add to my list (2 or Alt+2)";
        appendCardShortcutBadge(addListBtn, "2");
        addListBtn.appendChild(document.createTextNode("Allow & add to my list"));
      }

      let noteInput = null;
      if (summary?.deny_note || isHandOver) {
        noteInput = document.createElement("input");
        noteInput.type = "text";
        noteInput.className = "card-input";
        noteInput.placeholder = "Optional deny note…";
      }

      const denyKey = addListBtn ? "3" : "2";
      const denyBtn = document.createElement("button");
      denyBtn.type = "button";
      denyBtn.className = "btn btn-danger";
      denyBtn.dataset.shortcutKey = denyKey;
      denyBtn.title = `Deny (${denyKey} or Alt+${denyKey})`;
      appendCardShortcutBadge(denyBtn, denyKey);
      denyBtn.appendChild(document.createTextNode("Deny"));

      async function sendPermission(allow, addUnsandboxed = false, remember = false) {
        disableButtons(actionsRow, true);
        try {
          if (addUnsandboxed && tool.command) {
            await ctx.ws.call("add_unsandboxed", { command: tool.command });
          }
          await ctx.ws.call("answer", {
            session: sessionId,
            incarnation: getIncarnation(sessionId),
            request_id: data.request_id,
            input_hash: data.input_hash || "",
            answer: {
              allow,
              ...(remember ? { remember_exact: true } : {}),
              note: !allow && noteInput ? (noteInput.value.trim() || null) : null,
            },
          });
        } catch (err) {
          await handleRefusal(err);
        }
      }

      allowBtn.addEventListener("click", () => sendPermission(true, false));
      if (addListBtn) addListBtn.addEventListener("click", () => sendPermission(true, true));
      denyBtn.addEventListener("click", () => sendPermission(false, false));

      actionsRow.appendChild(allowBtn);
      if (addListBtn) actionsRow.appendChild(addListBtn);
      if (data.remember_exact) {
        const repeat = document.createElement("button");
        repeat.type = "button";
        repeat.className = "btn";
        repeat.textContent = "Allow exact repeats this chat";
        repeat.title = "Same command, directories and inputs until the chat stops or changes mode. Files may change.";
        repeat.addEventListener("click", () => sendPermission(true, false, true));
        actionsRow.appendChild(repeat);
      }
      if (noteInput) actionsRow.appendChild(noteInput);
      actionsRow.appendChild(denyBtn);
      body.appendChild(actionsRow);
    }

    return card;
  }

  /* ---- 2. Question card ---- */
  if (kind === "question") {
    const questions = Array.isArray(data.questions) ? data.questions : [];
    const states = questions.map((q) => ({
      question: q.question || "",
      multi: Boolean(q.multi),
      selected: new Set(),
      customInput: null,
    }));

    const questionGrid = document.createElement("div");
    questionGrid.className =
      "question-grid" + (questions.length >= 2 ? " multi-question" : " single-question");
    questionGrid.dataset.questionCount = String(questions.length);

    questions.forEach((q, qIdx) => {
      const st = states[qIdx];
      const block = document.createElement("div");
      block.className = "question-block";

      if (q.header) {
        const pill = document.createElement("span");
        pill.className = "question-header-pill";
        pill.textContent = q.header;
        block.appendChild(pill);
      }

      const prompt = document.createElement("div");
      prompt.className = "question-prompt";
      prompt.textContent = q.question || "";
      block.appendChild(prompt);

      const opts = Array.isArray(q.options) ? q.options : [];
      const buttons = [];
      if (opts.length > 0) {
        const optList = document.createElement("div");
        optList.className = "question-options" + (opts.length >= 2 ? " opts-grid" : "");
        optList.dataset.optionCount = String(opts.length);

        opts.forEach((opt, optIdx) => {
          const btn = document.createElement("button");
          btn.type = "button";
          btn.className = "q-opt";
          btn.disabled = Boolean(closed);
          if (!closed && questions.length === 1 && optIdx < 9) {
            btn.dataset.shortcutKey = String(optIdx + 1);
            btn.title = `Select option ${optIdx + 1} (${optIdx + 1} or Alt+${optIdx + 1})`;
          }

          const key = document.createElement("span");
          key.className = "q-opt-key";
          key.textContent = q.multi ? "☐" : String(optIdx + 1);

          const textWrap = document.createElement("div");
          textWrap.className = "q-opt-text";
          const lbl = document.createElement("div");
          lbl.className = "q-opt-label";
          lbl.textContent = opt.label || "";
          textWrap.appendChild(lbl);

          if (opt.description) {
            const desc = document.createElement("div");
            desc.className = "q-opt-desc";
            desc.textContent = opt.description;
            textWrap.appendChild(desc);
          }

          btn.appendChild(key);
          btn.appendChild(textWrap);

          btn.addEventListener("click", () => {
            if (closed) return;
            const val = opt.label || "";
            if (q.multi) {
              if (st.selected.has(val)) {
                st.selected.delete(val);
                btn.classList.remove("selected");
                key.textContent = "☐";
              } else {
                st.selected.add(val);
                btn.classList.add("selected");
                key.textContent = "✓";
              }
            } else {
              st.selected.clear();
              st.selected.add(val);
              buttons.forEach((b) => b.classList.remove("selected"));
              btn.classList.add("selected");
              if (st.customInput) st.customInput.value = "";
            }
          });

          buttons.push(btn);
          optList.appendChild(btn);
        });

        block.appendChild(optList);
      }

      if (!closed) {
        const custom = document.createElement("input");
        custom.type = "text";
        custom.className = "card-input";
        custom.placeholder = opts.length > 0 ? "Or type a custom answer…" : "Type your answer…";
        if (!q.multi) {
          custom.addEventListener("input", () => {
            if (custom.value.trim()) {
              st.selected.clear();
              buttons.forEach((b) => b.classList.remove("selected"));
            }
          });
        }
        st.customInput = custom;
        block.appendChild(custom);
      }

      questionGrid.appendChild(block);
    });

    body.appendChild(questionGrid);

    if (closed) {
      const info = closedStatusInfo(closedData);
      const st = document.createElement("div");
      st.className = "card-status-resolved" + (info.cls ? ` ${info.cls}` : "");
      st.textContent = info.text;
      body.appendChild(st);
    } else {
      const actionsRow = document.createElement("div");
      actionsRow.className = "req-actions";

      const sendBtn = document.createElement("button");
      sendBtn.type = "button";
      sendBtn.className = "btn btn-primary";
      sendBtn.dataset.shortcutSubmit = "true";
      sendBtn.title = "Send answer (Enter on card or Alt+Enter)";
      appendCardShortcutBadge(sendBtn, "↵");
      sendBtn.appendChild(
        document.createTextNode(answerBy === "message" ? "Send answer as message" : "Send answer")
      );

      let submitting = false;
      if (answerBy === "message") {
        card._syncSessionState = (nextSummary) => {
          const waitTurn = nextSummary?.state === "working";
          sendBtn.disabled = submitting || waitTurn;
          sendBtn.title = waitTurn ? "Waiting for turn to finish…" : "";
        };
        card._syncSessionState(summary);
      }

      sendBtn.addEventListener("click", async () => {
        const answersMap = {};
        const messageLines = [];
        const byId = {}; // q1, q2, … in their order, as Bridge numbers them (card_text.py)

        for (const [index, st] of states.entries()) {
          const customVal = st.customInput ? st.customInput.value.trim() : "";
          let chosen = Array.from(st.selected);
          if (st.multi) {
            if (customVal) chosen.push(customVal);
          } else {
            chosen = customVal ? [customVal] : chosen.slice(0, 1);
          }
          const answerStr = chosen.join(", ");
          byId[`q${index + 1}`] = chosen;
          if (!answerStr) {
            showCardError("Choose an option or enter a custom answer.");
            return;
          }
          answersMap[st.question] = answerStr;
          messageLines.push(states.length === 1 ? answerStr : `${st.question}: ${answerStr}`);
        }

        submitting = true;
        disableButtons(card, true);
        try {
          if (answerBy === "message") {
            await sendMessageAnswer({ kind: "answers", answers: byId }, messageLines.join("\n"));
          } else {
            await ctx.ws.call("answer", {
              session: sessionId,
              incarnation: getIncarnation(sessionId),
              request_id: data.request_id,
              input_hash: data.input_hash || "",
              answer: { answers: answersMap },
            });
          }
        } catch (err) {
          submitting = false;
          await handleRefusal(err);
        }
      });

      actionsRow.appendChild(sendBtn);
      body.appendChild(actionsRow);
    }

    return card;
  }

  /* ---- 3. Plan approval card ---- */
  if (kind === "plan") {
    const preview = document.createElement("div");
    preview.className = "plan-preview";
    preview.appendChild(renderMarkdown(data.plan || "(empty plan)"));
    body.appendChild(preview);

    if (closed) {
      const info = closedStatusInfo(closedData);
      const st = document.createElement("div");
      st.className = "card-status-resolved" + (info.cls ? ` ${info.cls}` : "");
      st.textContent = info.text;
      body.appendChild(st);
    } else {
      const actionsRow = document.createElement("div");
      actionsRow.className = "req-actions";

      const approveBtn = document.createElement("button");
      approveBtn.type = "button";
      approveBtn.className = "btn btn-allow";
      approveBtn.dataset.shortcutKey = "1";
      approveBtn.title = "Approve plan (1 or Alt+1)";
      appendCardShortcutBadge(approveBtn, "1");
      approveBtn.appendChild(document.createTextNode("Approve"));

      const showNote = answerBy === "message" || summary?.deny_note !== false;
      let noteInput = null;
      if (showNote) {
        noteInput = document.createElement("input");
        noteInput.type = "text";
        noteInput.className = "card-input";
        noteInput.placeholder = "Optional rejection note…";
      }

      const rejectBtn = document.createElement("button");
      rejectBtn.type = "button";
      rejectBtn.className = "btn btn-danger";
      rejectBtn.dataset.shortcutKey = "2";
      rejectBtn.title = "Reject plan (2 or Alt+2)";
      appendCardShortcutBadge(rejectBtn, "2");
      rejectBtn.appendChild(document.createTextNode("Reject"));

      let submitting = false;
      if (answerBy === "message") {
        card._syncSessionState = (nextSummary) => {
          const waitTurn = nextSummary?.state === "working";
          approveBtn.disabled = submitting || waitTurn;
          rejectBtn.disabled = submitting || waitTurn;
          const tip = waitTurn ? "Waiting for turn to finish…" : "";
          approveBtn.title = tip;
          rejectBtn.title = tip;
        };
        card._syncSessionState(summary);
      }

      async function sendPlanDecision(approve) {
        submitting = true;
        disableButtons(actionsRow, true);
        const noteVal = noteInput ? noteInput.value.trim() : "";
        try {
          if (answerBy === "message") {
            const text = approve
              ? "Approved."
              : (noteVal ? `Rejected: ${noteVal}` : "Rejected.");
            await sendMessageAnswer(
              approve ? { kind: "approve" } : { kind: "send_back", note: noteVal || null },
              text
            );
          } else {
            await ctx.ws.call("answer", {
              session: sessionId,
              incarnation: getIncarnation(sessionId),
              request_id: data.request_id,
              input_hash: data.input_hash || "",
              answer: {
                approve,
                note: !approve && noteVal ? noteVal : null,
              },
            });
          }
        } catch (err) {
          submitting = false;
          await handleRefusal(err);
        }
      }

      approveBtn.addEventListener("click", () => sendPlanDecision(true));
      rejectBtn.addEventListener("click", () => sendPlanDecision(false));

      actionsRow.appendChild(approveBtn);
      if (noteInput) actionsRow.appendChild(noteInput);
      actionsRow.appendChild(rejectBtn);
      body.appendChild(actionsRow);
    }

    return card;
  }

  return card;
}
