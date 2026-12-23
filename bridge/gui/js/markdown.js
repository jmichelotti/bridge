// Safe DOM-based Markdown renderer.
// Never assigns untrusted / harness text to innerHTML; all nodes use textContent.

let fileOpenerFn = null;
let linkErrorFn = null;

export function configureMarkdownLinks({ openFile, onError } = {}) {
  if (typeof openFile === "function") fileOpenerFn = openFile;
  if (typeof onError === "function") linkErrorFn = onError;
}

function notifyLinkError(msg) {
  if (typeof linkErrorFn === "function") {
    linkErrorFn(msg);
  }
}

function isSafeHttpUrl(raw) {
  try {
    const u = new URL(raw);
    return u.protocol === "http:" || u.protocol === "https:";
  } catch (_) {
    return false;
  }
}

function isSafeFileUrl(raw) {
  if (typeof raw !== "string" || !/^file:\/\//i.test(raw)) return false;
  try {
    const u = new URL(raw);
    if (u.protocol !== "file:") return false;
    if (u.hostname && u.hostname.toLowerCase() !== "localhost") return false;
    const decoded = decodeURIComponent(u.pathname || "");
    if (!decoded || decoded.startsWith("//") || decoded.startsWith("/\\") || decoded.startsWith("\\\\")) {
      return false;
    }
    return /^\/?[A-Za-z]:[/\\]/.test(decoded);
  } catch (_) {
    return false;
  }
}

// Codex links a file as C:/dir/a.py:12 or /C:/dir/a.py. Returns the file:/// form, else the target unchanged.
function localPathToFileUrl(raw) {
  const bare = raw.replace(/^<(.*)>$/, "$1");
  const m = bare.match(/^\/?([A-Za-z]:)([\\/][^<>"|?*]*?)(?::(\d+)(?::\d+)?)?$/);
  if (!m) return raw;
  let path = m[2].replace(/\\/g, "/");
  try {
    path = decodeURIComponent(path);
  } catch (_) {}
  const encoded = path.split("/").map(encodeURIComponent).join("/");
  return `file:///${m[1]}${encoded}${m[3] ? `#L${m[3]}` : ""}`;
}

function formatFileTooltip(raw) {
  try {
    const u = new URL(raw);
    let pathStr = decodeURIComponent(u.pathname || "");
    if (/^\/[A-Za-z]:/.test(pathStr)) {
      pathStr = pathStr.slice(1);
    }
    const frag = (u.hash || "").replace(/^#/, "").trim();
    if (frag) {
      return `Open ${pathStr} (${frag})`;
    }
    return `Open ${pathStr}`;
  } catch (_) {
    return raw;
  }
}

function makeExternalLink(href, labelNodes) {
  const a = document.createElement("a");
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  for (const node of labelNodes) {
    a.appendChild(node);
  }
  function openExternally(e) {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.open_external) {
      e.preventDefault();
      Promise.resolve(window.pywebview.api.open_external(href)).catch(() => {});
    }
  }
  a.addEventListener("click", openExternally);
  a.addEventListener("auxclick", (e) => {
    if (e.button === 1) openExternally(e);
  });
  return a;
}

function makeFileLink(href, labelNodes) {
  const a = document.createElement("a");
  a.className = "md-file-link";
  a.href = href;
  a.title = formatFileTooltip(href);
  a.dataset.fileUri = href;
  for (const node of labelNodes) {
    a.appendChild(node);
  }

  async function openLocalFile(e) {
    e.preventDefault();
    try {
      if (window.pywebview && window.pywebview.api && window.pywebview.api.open_file) {
        const res = await window.pywebview.api.open_file(href);
        if (res && res.ok === false) {
          notifyLinkError(res.error || "Could not open file");
        }
        return;
      }
      if (typeof fileOpenerFn === "function") {
        await fileOpenerFn(href);
        return;
      }
      notifyLinkError("File opener is not available.");
    } catch (err) {
      notifyLinkError(err?.message || "Could not open file");
    }
  }

  a.addEventListener("click", openLocalFile);
  a.addEventListener("auxclick", (e) => {
    if (e.button === 1) openLocalFile(e);
  });
  return a;
}

function renderInline(text, insideLink = false) {
  const nodes = [];
  let i = 0;
  const len = text.length;

  function pushText(str) {
    if (!str) return;
    const last = nodes[nodes.length - 1];
    if (last && last.nodeType === Node.TEXT_NODE) {
      last.nodeValue += str;
    } else {
      nodes.push(document.createTextNode(str));
    }
  }

  while (i < len) {
    const ch = text[i];

    // Escaped punctuation
    if (ch === "\\" && i + 1 < len && /[\\`*_{}[\]()#+\-.!~|>]/.test(text[i + 1])) {
      pushText(text[i + 1]);
      i += 2;
      continue;
    }

    // Inline code (`...` or ``...``)
    if (ch === "`") {
      let ticks = 1;
      while (i + ticks < len && text[i + ticks] === "`") ticks++;
      const delim = "`".repeat(ticks);
      const end = text.indexOf(delim, i + ticks);
      if (end !== -1) {
        const code = document.createElement("code");
        let content = text.slice(i + ticks, end);
        if (content.length >= 2 && content.startsWith(" ") && content.endsWith(" ") && content.trim() !== "") {
          content = content.slice(1, -1);
        }
        code.textContent = content;
        nodes.push(code);
        i = end + ticks;
        continue;
      }
      pushText(delim);
      i += ticks;
      continue;
    }

    // Markdown link [label](url)
    if (!insideLink && ch === "[") {
      const closeBracket = text.indexOf("]", i + 1);
      if (closeBracket !== -1 && text[closeBracket + 1] === "(") {
        // Find matching ')' allowing balanced parentheses inside URL
        let depth = 1;
        let j = closeBracket + 2;
        while (j < len && depth > 0) {
          if (text[j] === "(") depth++;
          else if (text[j] === ")") depth--;
          if (depth > 0) j++;
        }
        if (depth === 0) {
          const label = text.slice(i + 1, closeBracket);
          const rawUrl = localPathToFileUrl(text.slice(closeBracket + 2, j).trim());
          if (isSafeHttpUrl(rawUrl)) {
            nodes.push(makeExternalLink(rawUrl, renderInline(label, true)));
            i = j + 1;
            continue;
          }
          if (isSafeFileUrl(rawUrl)) {
            nodes.push(makeFileLink(rawUrl, renderInline(label, true)));
            i = j + 1;
            continue;
          }
        }
      }
    }

    // Bare http(s):// URL
    if (!insideLink && (ch === "h" || ch === "H") && /^https?:\/\/[^\s<>()]+/i.test(text.slice(i))) {
      const m = text.slice(i).match(/^https?:\/\/[^\s<>()]+/i);
      if (m) {
        let rawUrl = m[0];
        let trailing = "";
        while (/[.,;:!?]$/.test(rawUrl)) {
          trailing = rawUrl.slice(-1) + trailing;
          rawUrl = rawUrl.slice(0, -1);
        }
        if (isSafeHttpUrl(rawUrl)) {
          nodes.push(makeExternalLink(rawUrl, [document.createTextNode(rawUrl)]));
          if (trailing) pushText(trailing);
          i += m[0].length;
          continue;
        }
      }
    }

    // Bare file:/// URL
    if (!insideLink && (ch === "f" || ch === "F") && /^file:\/\/\/[^\s<>()]+/i.test(text.slice(i))) {
      const m = text.slice(i).match(/^file:\/\/\/[^\s<>()]+/i);
      if (m) {
        let rawUrl = m[0];
        let trailing = "";
        while (/[.,;:!?]$/.test(rawUrl)) {
          trailing = rawUrl.slice(-1) + trailing;
          rawUrl = rawUrl.slice(0, -1);
        }
        if (isSafeFileUrl(rawUrl)) {
          nodes.push(makeFileLink(rawUrl, [document.createTextNode(rawUrl)]));
          if (trailing) pushText(trailing);
          i += m[0].length;
          continue;
        }
      }
    }

    // Bold + italic ***...***
    if (text.startsWith("***", i)) {
      const end = text.indexOf("***", i + 3);
      if (end !== -1 && end > i + 3) {
        const strong = document.createElement("strong");
        const em = document.createElement("em");
        for (const n of renderInline(text.slice(i + 3, end), insideLink)) em.appendChild(n);
        strong.appendChild(em);
        nodes.push(strong);
        i = end + 3;
        continue;
      }
    }

    // Bold **...** or __...__
    if (text.startsWith("**", i) || text.startsWith("__", i)) {
      const marker = text.slice(i, i + 2);
      const end = text.indexOf(marker, i + 2);
      if (end !== -1 && end > i + 2) {
        const strong = document.createElement("strong");
        for (const n of renderInline(text.slice(i + 2, end), insideLink)) strong.appendChild(n);
        nodes.push(strong);
        i = end + 2;
        continue;
      }
    }

    // Strikethrough ~~...~~
    if (text.startsWith("~~", i)) {
      const end = text.indexOf("~~", i + 2);
      if (end !== -1 && end > i + 2) {
        const del = document.createElement("del");
        for (const n of renderInline(text.slice(i + 2, end), insideLink)) del.appendChild(n);
        nodes.push(del);
        i = end + 2;
        continue;
      }
    }

    // Italic *...* or _..._ (avoid mid-word underscores like foo_bar_baz)
    if (ch === "*" || (ch === "_" && (i === 0 || !/[A-Za-z0-9]/.test(text[i - 1])))) {
      let end = -1;
      for (let j = i + 1; j < len; j++) {
        if (text[j] === ch && text[j - 1] !== " " && text[j + 1] !== ch) {
          if (ch === "_" && j + 1 < len && /[A-Za-z0-9]/.test(text[j + 1])) continue;
          end = j;
          break;
        }
      }
      if (end !== -1 && end > i + 1 && text[i + 1] !== " ") {
        const em = document.createElement("em");
        for (const n of renderInline(text.slice(i + 1, end), insideLink)) em.appendChild(n);
        nodes.push(em);
        i = end + 1;
        continue;
      }
    }

    pushText(ch);
    i++;
  }

  return nodes;
}

function appendInline(el, text) {
  const lines = text.split("\n");
  lines.forEach((line, idx) => {
    if (idx > 0) el.appendChild(document.createElement("br"));
    for (const node of renderInline(line)) {
      el.appendChild(node);
    }
  });
}

function splitTableRow(line) {
  let trimmed = line.trim();
  if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
  if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
  const cells = [];
  let cur = "";
  for (let i = 0; i < trimmed.length; i++) {
    if (trimmed[i] === "\\" && trimmed[i + 1] === "|") {
      cur += "|";
      i++;
    } else if (trimmed[i] === "|") {
      cells.push(cur.trim());
      cur = "";
    } else {
      cur += trimmed[i];
    }
  }
  cells.push(cur.trim());
  return cells;
}

function parseTableSeparator(line) {
  if (!line || !line.includes("|")) return null;
  const cells = splitTableRow(line);
  if (cells.length === 0) return null;
  const aligns = [];
  for (const c of cells) {
    if (!/^:?-{3,}:?$/.test(c)) return null;
    if (c.startsWith(":") && c.endsWith(":")) aligns.push("center");
    else if (c.endsWith(":")) aligns.push("right");
    else aligns.push("left");
  }
  return aligns;
}

function isBlockStart(line, nextLine) {
  if (/^\s*`{3,}/.test(line)) return true;
  if (/^\s*#{1,6}\s+/.test(line)) return true;
  if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) return true;
  if (/^\s*>\s?/.test(line)) return true;
  if (/^\s*(?:[-*+]|\d+\.)\s+/.test(line)) return true;
  if (line.includes("|") && parseTableSeparator(nextLine)) return true;
  return false;
}

function copyTextToClipboard(text) {
  if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard.writeText(text);
  }
  return Promise.reject(new Error("Clipboard unavailable"));
}

const PROMPT_CANDIDATE_LANGS = new Set(["markdown", "md", "text", "txt", ""]);

const PRECEDING_PROMPT_RE =
  /\b(?:(?:handoff|hand-off|fresh[\s-]+session|next[\s-]+session|new[\s-]+session|ready[\s-]+to[\s-]+launch|copy[\s-]+paste|standalone|follow[\s-]+up|starter|implementation|coding)\s+prompt|prompt\s+(?:for|to)\s+(?:a\s+)?(?:fresh|new|next)\s+session|paste\s+(?:this\s+)?(?:prompt\s+)?into\s+(?:a\s+)?(?:fresh|new|next)\s+session|(?:here(?:'s| is)|below is|use this)\s+(?:the\s+|a\s+)?(?:full\s+|complete\s+|updated\s+|revised\s+|refined\s+)?prompt\b)/i;

const PRECEDING_PROMPT_HEADING_RE =
  /(?:^|\n)\s*(?:#{1,6}\s+|\*\*)?(?:(?:the|a|your)\s+)?(?:ready[\s-]+to[\s-]+launch\s+|handoff\s+|fresh[\s-]+session\s+|next[\s-]+session\s+)?prompt(?:\*\*)?\s*:?\s*$/i;

const PROMPT_SECTION_HEADING_RE =
  /^\s*#{1,3}\s+(?:objective|goal|context|verified\s+repo\s+context|repo\s+context|background|scope|requirements(?:\s*&\s*edge\s+cases)?|constraints|hard\s+constraints|standing\s+constraints|tasks?|deliverables?|verification|acceptance\s+criteria|before\s+writing\s+code|first\s*:)/gim;

const PROMPT_IMPERATIVE_OPENER_RE =
  /^(?:work\s+in\b|you\s+are\b|act\s+as\b|in\s+`?[A-Za-z]:[\\/]|implement\b|investigate\s+and\s+fix\b|design\s+and\s+implement\b|please\s+(?:implement|fix|build|investigate|refactor|review|design|add|update)\b)/i;

export function looksLikeHandoffPrompt(codeText, precedingText = "", { lang = "", promptOutput = false } = {}) {
  const trimmed = String(codeText || "").trim();
  if (!trimmed) return false;
  const langLower = String(lang || "").trim().toLowerCase();
  if (langLower === "bridge-prompt" || langLower === "prompt") return true;
  if (!PROMPT_CANDIDATE_LANGS.has(langLower)) return false;

  if (promptOutput && (langLower === "markdown" || langLower === "md") && trimmed.length >= 24) {
    return true;
  }
  if (trimmed.length < 24) return false;

  const prev = String(precedingText || "").trim();
  if (prev) {
    const tail = prev.slice(-260);
    if (PRECEDING_PROMPT_RE.test(tail) || PRECEDING_PROMPT_HEADING_RE.test(tail)) {
      return true;
    }
  }

  const nonEmptyLines = trimmed.split("\n").map((l) => l.trim()).filter(Boolean);
  if (nonEmptyLines.length < 3) return false;

  const headingMatches = trimmed.match(PROMPT_SECTION_HEADING_RE);
  if (headingMatches && headingMatches.length >= 2) {
    return true;
  }

  const firstContentLine = nonEmptyLines[0].replace(/^#{1,6}\s+/, "");
  const secondContentLine = nonEmptyLines[1] ? nonEmptyLines[1].replace(/^#{1,6}\s+/, "") : "";
  if (PROMPT_IMPERATIVE_OPENER_RE.test(firstContentLine) || PROMPT_IMPERATIVE_OPENER_RE.test(secondContentLine)) {
    const hasHeading = /^\s*#{1,3}\s+/m.test(trimmed);
    const bulletCount = (trimmed.match(/^\s*(?:[-*+]|\d+\.)\s+/gm) || []).length;
    if (hasHeading || bulletCount >= 2) {
      return true;
    }
  }

  return false;
}

function buildReadyPromptCard(promptText, langTag, opts) {
  const card = document.createElement("div");
  card.className = "md-prompt-card";
  card.dataset.promptFence = langTag || "bridge-prompt";

  const head = document.createElement("div");
  head.className = "md-prompt-head";

  const badgeWrap = document.createElement("div");
  badgeWrap.className = "md-prompt-badge-wrap";

  const dot = document.createElement("span");
  dot.className = "md-prompt-dot";
  dot.setAttribute("aria-hidden", "true");

  const badge = document.createElement("span");
  badge.className = "md-prompt-badge";
  badge.textContent = "Ready-to-Launch Prompt";

  badgeWrap.appendChild(dot);
  badgeWrap.appendChild(badge);

  const actions = document.createElement("div");
  actions.className = "md-prompt-actions";

  const copyBtn = document.createElement("button");
  copyBtn.type = "button";
  copyBtn.className = "btn md-prompt-copy-btn";
  copyBtn.textContent = "Copy";
  copyBtn.title = "Copy raw prompt text";
  copyBtn.addEventListener("click", () => {
    copyTextToClipboard(promptText)
      .then(() => {
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1400);
      })
      .catch(() => {});
  });

  const launchBtn = document.createElement("button");
  launchBtn.type = "button";
  launchBtn.className = "btn btn-primary md-prompt-launch-btn";
  launchBtn.textContent = "Launch fresh session…";
  if (typeof opts?.onHandoff === "function") {
    launchBtn.title = "Open in Handoff sheet to launch a fresh session";
    launchBtn.addEventListener("click", () => {
      opts.onHandoff(promptText);
    });
  } else {
    launchBtn.disabled = true;
    launchBtn.title = "Fresh-session handoff unavailable in this preview";
  }

  actions.appendChild(copyBtn);
  actions.appendChild(launchBtn);
  head.appendChild(badgeWrap);
  head.appendChild(actions);
  card.appendChild(head);

  const body = document.createElement("div");
  body.className = "md-prompt-body";
  const trimmed = String(promptText || "").trim();
  if (trimmed) {
    body.appendChild(
      renderMarkdown(promptText, { promptOutput: false, onHandoff: null, allowPromptCard: false })
    );
  } else {
    const empty = document.createElement("p");
    empty.className = "md-prompt-empty";
    empty.textContent = "(Empty prompt block)";
    body.appendChild(empty);
  }
  card.appendChild(body);
  return card;
}

export function renderMarkdown(source, opts = {}) {
  const frag = document.createDocumentFragment();
  if (!source) return frag;

  const lines = String(source).replace(/\r\n?/g, "\n").split("\n");
  let idx = 0;
  let lastProseBlock = "";

  while (idx < lines.length) {
    const line = lines[idx];

    if (line.trim() === "") {
      idx++;
      continue;
    }

    // Fenced code block (supports 3+ backticks and arbitrary info strings)
    const fenceMatch = line.match(/^\s*(`{3,})([^`]*)$/);
    if (fenceMatch) {
      const fenceLen = fenceMatch[1].length;
      const lang = (fenceMatch[2] || "").trim().split(/\s+/)[0] || "";
      const langLower = lang.toLowerCase();
      const closeRe = new RegExp(`^\\s*\`{${fenceLen},}\\s*$`);
      const codeLines = [];
      idx++;
      while (idx < lines.length && !closeRe.test(lines[idx])) {
        codeLines.push(lines[idx]);
        idx++;
      }
      if (idx < lines.length) idx++; // consume closing fence

      const codeText = codeLines.join("\n");
      const allowPromptCard = opts?.allowPromptCard !== false;
      const isPromptCard =
        allowPromptCard &&
        looksLikeHandoffPrompt(codeText, lastProseBlock, {
          lang: langLower,
          promptOutput: opts?.promptOutput === true,
        });
      lastProseBlock = "";
      if (isPromptCard) {
        frag.appendChild(buildReadyPromptCard(codeText, langLower || "markdown", opts));
        continue;
      }

      const wrap = document.createElement("div");
      wrap.className = "md-code-wrap";

      const head = document.createElement("div");
      head.className = "md-code-head";
      const langSpan = document.createElement("span");
      langSpan.textContent = lang || "code";

      const actionsWrap = document.createElement("div");
      actionsWrap.className = "md-code-actions";

      if (
        allowPromptCard &&
        PROMPT_CANDIDATE_LANGS.has(langLower) &&
        typeof opts?.onHandoff === "function" &&
        codeText.trim().length > 0
      ) {
        const launchBtn = document.createElement("button");
        launchBtn.type = "button";
        launchBtn.className = "pane-win-btn md-code-launch-btn";
        launchBtn.textContent = "Launch fresh session…";
        launchBtn.title = "Open this block in the Handoff sheet to launch a fresh session";
        launchBtn.addEventListener("click", () => {
          opts.onHandoff(codeText);
        });
        actionsWrap.appendChild(launchBtn);
      }

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "pane-win-btn";
      copyBtn.textContent = "Copy";
      copyBtn.addEventListener("click", () => {
        copyTextToClipboard(codeText)
          .then(() => {
            copyBtn.textContent = "Copied";
            setTimeout(() => { copyBtn.textContent = "Copy"; }, 1400);
          })
          .catch(() => {});
      });
      actionsWrap.appendChild(copyBtn);
      head.appendChild(langSpan);
      head.appendChild(actionsWrap);
      wrap.appendChild(head);

      const pre = document.createElement("pre");
      pre.className = "md-code-pre";
      const code = document.createElement("code");
      code.textContent = codeText;
      pre.appendChild(code);
      wrap.appendChild(pre);
      frag.appendChild(wrap);
      continue;
    }

    // Heading (strip optional closing hashes only when separated by whitespace)
    const headingMatch = line.match(/^\s*(#{1,6})\s+(.+?)(?:\s+#+)?\s*$/);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const h = document.createElement(`h${level}`);
      appendInline(h, headingMatch[2]);
      frag.appendChild(h);
      lastProseBlock = headingMatch[2];
      idx++;
      continue;
    }

    // Horizontal rule
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      frag.appendChild(document.createElement("hr"));
      idx++;
      continue;
    }

    // Table
    if (line.includes("|") && idx + 1 < lines.length) {
      const aligns = parseTableSeparator(lines[idx + 1]);
      if (aligns) {
        const headers = splitTableRow(line);
        idx += 2;
        const bodyRows = [];
        while (idx < lines.length && lines[idx].trim() !== "" && lines[idx].includes("|")) {
          bodyRows.push(splitTableRow(lines[idx]));
          idx++;
        }

        const wrap = document.createElement("div");
        wrap.className = "md-table-wrap";
        const table = document.createElement("table");
        table.className = "md-table";

        const thead = document.createElement("thead");
        const trHead = document.createElement("tr");
        headers.forEach((cell, cIdx) => {
          const th = document.createElement("th");
          if (aligns[cIdx]) th.style.textAlign = aligns[cIdx];
          appendInline(th, cell);
          trHead.appendChild(th);
        });
        thead.appendChild(trHead);
        table.appendChild(thead);

        const tbody = document.createElement("tbody");
        for (const r of bodyRows) {
          const tr = document.createElement("tr");
          const colCount = Math.max(headers.length, r.length);
          for (let c = 0; c < colCount; c++) {
            const td = document.createElement("td");
            if (aligns[c]) td.style.textAlign = aligns[c];
            appendInline(td, r[c] || "");
            tr.appendChild(td);
          }
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        frag.appendChild(wrap);
        continue;
      }
    }

    // Blockquote
    if (/^\s*>\s?/.test(line)) {
      const qLines = [];
      while (idx < lines.length && /^\s*>\s?/.test(lines[idx])) {
        qLines.push(lines[idx].replace(/^\s*>\s?/, ""));
        idx++;
      }
      const bq = document.createElement("blockquote");
      bq.appendChild(renderMarkdown(qLines.join("\n"), opts));
      frag.appendChild(bq);
      continue;
    }

    // List (unordered or ordered)
    const listMatch = line.match(/^(\s*)(?:([-*+])|(\d+)\.)\s+(.*)$/);
    if (listMatch) {
      const ordered = Boolean(listMatch[3]);
      const baseIndent = listMatch[1].length;
      const listEl = document.createElement(ordered ? "ol" : "ul");
      if (ordered && listMatch[3] !== "1") {
        listEl.start = Number(listMatch[3]);
      }

      while (idx < lines.length) {
        const cur = lines[idx];
        const m = cur.match(/^(\s*)(?:([-*+])|(\d+)\.)\s+(.*)$/);
        if (!m) break;
        const isOrd = Boolean(m[3]);
        const indent = m[1].length;
        if (indent < baseIndent || (indent === baseIndent && isOrd !== ordered)) break;

        if (indent > baseIndent) {
          // Collect nested sub-list lines and recurse into previous <li>
          const subLines = [];
          while (idx < lines.length) {
            const sub = lines[idx];
            const sm = sub.match(/^(\s*)(?:([-*+])|(\d+)\.)\s+(.*)$/);
            if (sm && sm[1].length >= indent) {
              subLines.push(sub.slice(indent));
              idx++;
            } else {
              break;
            }
          }
          const lastLi = listEl.lastElementChild;
          if (lastLi) {
            lastLi.appendChild(renderMarkdown(subLines.join("\n"), opts));
          }
          continue;
        }

        const li = document.createElement("li");
        appendInline(li, m[4]);
        listEl.appendChild(li);
        idx++;
      }

      frag.appendChild(listEl);
      continue;
    }

    // Paragraph
    const paraLines = [];
    while (
      idx < lines.length &&
      lines[idx].trim() !== "" &&
      !(paraLines.length > 0 && isBlockStart(lines[idx], lines[idx + 1] || ""))
    ) {
      paraLines.push(lines[idx]);
      idx++;
    }
    const paraText = paraLines.join("\n");
    lastProseBlock = paraText;
    const p = document.createElement("p");
    appendInline(p, paraText);
    frag.appendChild(p);
  }

  return frag;
}
