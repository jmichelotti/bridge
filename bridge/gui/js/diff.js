// Unified diff renderer supporting both structured hunks and raw old_text / new_text.
// Builds DOM nodes strictly via textContent.

export const DIFF_PREVIEW_LINES = 160;
const DIFF_CONTEXT_LINES = 3;
const hunksCache = new WeakMap();

function splitLines(text) {
  if (text == null || text === "") return [];
  const normalized = String(text).replace(/\r\n?/g, "\n");
  const lines = normalized.split("\n");
  if (lines.length > 0 && lines[lines.length - 1] === "") {
    lines.pop();
  }
  return lines;
}

function computeLineOps(oldLines, newLines) {
  const m = oldLines.length;
  const n = newLines.length;

  // Trim identical prefix and suffix before LCS so small edits in large files
  // never trip the quadratic guard or emit full-file delete+add dumps.
  let prefix = 0;
  while (prefix < m && prefix < n && oldLines[prefix] === newLines[prefix]) {
    prefix++;
  }
  let suffix = 0;
  while (
    suffix < m - prefix &&
    suffix < n - prefix &&
    oldLines[m - 1 - suffix] === newLines[n - 1 - suffix]
  ) {
    suffix++;
  }

  const mm = m - prefix - suffix;
  const nn = n - prefix - suffix;
  if (mm === 0 && nn === 0) {
    return [];
  }

  const ops = [];
  const keepPrefix = Math.min(prefix, DIFF_CONTEXT_LINES + 1);
  for (let i = prefix - keepPrefix; i < prefix; i++) {
    ops.push({ type: "ctx", text: oldLines[i], oldLn: i + 1, newLn: i + 1 });
  }

  if (mm === 0) {
    for (let j = 0; j < nn; j++) {
      ops.push({ type: "add", text: newLines[prefix + j], oldLn: null, newLn: prefix + j + 1 });
    }
  } else if (nn === 0) {
    for (let i = 0; i < mm; i++) {
      ops.push({ type: "del", text: oldLines[prefix + i], oldLn: prefix + i + 1, newLn: null });
    }
  } else if (mm * nn > 250000) {
    // Guard against quadratic blowup when the changed middle itself is huge
    for (let i = 0; i < mm; i++) {
      ops.push({ type: "del", text: oldLines[prefix + i], oldLn: prefix + i + 1, newLn: null });
    }
    for (let j = 0; j < nn; j++) {
      ops.push({ type: "add", text: newLines[prefix + j], oldLn: null, newLn: prefix + j + 1 });
    }
  } else {
    // Standard LCS DP table over the changed middle slice only
    const dp = new Uint32Array((mm + 1) * (nn + 1));
    const stride = nn + 1;
    for (let i = mm - 1; i >= 0; i--) {
      const rowOff = i * stride;
      const nextOff = (i + 1) * stride;
      const oldLine = oldLines[prefix + i];
      for (let j = nn - 1; j >= 0; j--) {
        if (oldLine === newLines[prefix + j]) {
          dp[rowOff + j] = dp[nextOff + j + 1] + 1;
        } else {
          const a = dp[nextOff + j];
          const b = dp[rowOff + j + 1];
          dp[rowOff + j] = a >= b ? a : b;
        }
      }
    }

    let i = 0;
    let j = 0;
    while (i < mm && j < nn) {
      if (oldLines[prefix + i] === newLines[prefix + j]) {
        ops.push({
          type: "ctx",
          text: oldLines[prefix + i],
          oldLn: prefix + i + 1,
          newLn: prefix + j + 1,
        });
        i++;
        j++;
      } else if (dp[(i + 1) * stride + j] >= dp[i * stride + j + 1]) {
        ops.push({ type: "del", text: oldLines[prefix + i], oldLn: prefix + i + 1, newLn: null });
        i++;
      } else {
        ops.push({ type: "add", text: newLines[prefix + j], oldLn: null, newLn: prefix + j + 1 });
        j++;
      }
    }
    while (i < mm) {
      ops.push({ type: "del", text: oldLines[prefix + i], oldLn: prefix + i + 1, newLn: null });
      i++;
    }
    while (j < nn) {
      ops.push({ type: "add", text: newLines[prefix + j], oldLn: null, newLn: prefix + j + 1 });
      j++;
    }
  }

  const keepSuffix = Math.min(suffix, DIFF_CONTEXT_LINES + 1);
  const oldSufStart = m - suffix;
  const newSufStart = n - suffix;
  for (let k = 0; k < keepSuffix; k++) {
    ops.push({
      type: "ctx",
      text: oldLines[oldSufStart + k],
      oldLn: oldSufStart + k + 1,
      newLn: newSufStart + k + 1,
    });
  }

  return ops;
}

function opsToHunks(ops, context = 3) {
  const changeIndices = [];
  ops.forEach((op, idx) => {
    if (op.type !== "ctx") changeIndices.push(idx);
  });
  if (changeIndices.length === 0) return [];

  const ranges = [];
  for (const idx of changeIndices) {
    const start = Math.max(0, idx - context);
    const end = Math.min(ops.length - 1, idx + context);
    if (ranges.length > 0 && start <= ranges[ranges.length - 1][1] + 1) {
      ranges[ranges.length - 1][1] = Math.max(ranges[ranges.length - 1][1], end);
    } else {
      ranges.push([start, end]);
    }
  }

  return ranges.map(([start, end]) => {
    const slice = ops.slice(start, end + 1);
    const firstOld = slice.find((o) => o.oldLn != null);
    const firstNew = slice.find((o) => o.newLn != null);
    const oldLines = slice.filter((o) => o.type !== "add").length;
    const newLines = slice.filter((o) => o.type !== "del").length;
    return {
      oldStart: firstOld ? firstOld.oldLn : 1,
      oldLines,
      newStart: firstNew ? firstNew.newLn : 1,
      newLines,
      ops: slice,
    };
  });
}

function toLineNum(val, fallback) {
  if (val == null || val === "") return fallback;
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function normalizeHunks(diff) {
  if (Array.isArray(diff.hunks) && diff.hunks.length > 0) {
    return diff.hunks.map((h) => {
      const oldStart = toLineNum(h.oldStart, 1);
      const newStart = toLineNum(h.newStart, 1);
      let oldLn = oldStart;
      let newLn = newStart;
      const ops = [];
      for (const rawLine of h.lines || []) {
        const line = String(rawLine);
        if (line.startsWith("+")) {
          ops.push({ type: "add", text: line.slice(1), oldLn: null, newLn: newLn++ });
        } else if (line.startsWith("-")) {
          ops.push({ type: "del", text: line.slice(1), oldLn: oldLn++, newLn: null });
        } else if (line.startsWith(" ")) {
          ops.push({ type: "ctx", text: line.slice(1), oldLn: oldLn++, newLn: newLn++ });
        } else {
          ops.push({ type: "ctx", text: line, oldLn: null, newLn: null });
        }
      }
      return {
        oldStart,
        oldLines: toLineNum(h.oldLines, 0),
        newStart,
        newLines: toLineNum(h.newLines, 0),
        ops,
      };
    });
  }

  const oldLines = splitLines(diff.old_text ?? "");
  const newLines = splitLines(diff.new_text ?? "");
  const ops = computeLineOps(oldLines, newLines);
  return opsToHunks(ops);
}

function getNormalizedHunks(diff) {
  if (!diff || typeof diff !== "object") return [];
  let cached = hunksCache.get(diff);
  if (!cached) {
    cached = normalizeHunks(diff);
    hunksCache.set(diff, cached);
  }
  return cached;
}

export function diffStats(diff) {
  if (!diff || typeof diff !== "object") return { adds: 0, dels: 0 };
  const hunks = getNormalizedHunks(diff);
  let adds = 0;
  let dels = 0;
  for (const h of hunks) {
    for (const op of h.ops) {
      if (op.type === "add") adds++;
      else if (op.type === "del") dels++;
    }
  }
  return { adds, dels };
}

function buildHunkRows(hunks, maxLines) {
  const frag = document.createDocumentFragment();
  let shownLines = 0;
  let totalLines = 0;
  for (const h of hunks) {
    totalLines += h.ops.length;
  }

  for (const h of hunks) {
    if (shownLines >= maxLines) break;
    const header = document.createElement("div");
    header.className = "diff-hunk";
    header.textContent = `@@ -${h.oldStart},${h.oldLines} +${h.newStart},${h.newLines} @@`;
    frag.appendChild(header);

    for (const op of h.ops) {
      if (shownLines >= maxLines) break;
      const row = document.createElement("div");
      row.className = `diff-line ${op.type}`;

      const lnOld = document.createElement("span");
      lnOld.className = "diff-ln";
      lnOld.textContent = op.oldLn != null ? String(op.oldLn) : "";

      const lnNew = document.createElement("span");
      lnNew.className = "diff-ln";
      lnNew.textContent = op.newLn != null ? String(op.newLn) : "";

      const sign = document.createElement("span");
      sign.className = "diff-sign";
      sign.textContent = op.type === "add" ? "+" : op.type === "del" ? "-" : " ";

      const content = document.createElement("span");
      content.textContent = op.text;

      row.appendChild(lnOld);
      row.appendChild(lnNew);
      row.appendChild(sign);
      row.appendChild(content);
      frag.appendChild(row);
      shownLines++;
    }
  }

  return { frag, shownLines, totalLines, truncated: shownLines < totalLines };
}

export function renderDiff(diff, options = {}) {
  const block = document.createElement("div");
  block.className = "diff-block";
  if (!diff || typeof diff !== "object") return block;

  const hunks = getNormalizedHunks(diff);
  if (hunks.length === 0) {
    const empty = document.createElement("div");
    empty.className = "diff-hunk";
    empty.textContent = "No textual changes";
    block.appendChild(empty);
    return block;
  }

  const maxLines =
    typeof options.maxLines === "number" && options.maxLines > 0
      ? options.maxLines
      : DIFF_PREVIEW_LINES;
  const { frag, shownLines, totalLines, truncated } = buildHunkRows(hunks, maxLines);
  block.appendChild(frag);

  if (truncated) {
    const moreBar = document.createElement("div");
    moreBar.className = "tool-output-more";
    const note = document.createElement("span");
    note.textContent = `Showing first ${shownLines.toLocaleString()} of ${totalLines.toLocaleString()} diff lines`;
    const showBtn = document.createElement("button");
    showBtn.type = "button";
    showBtn.className = "pane-win-btn";
    showBtn.textContent = "Show full diff";
    showBtn.addEventListener("click", () => {
      const full = buildHunkRows(hunks, Infinity);
      block.textContent = "";
      block.appendChild(full.frag);
    });
    moreBar.appendChild(note);
    moreBar.appendChild(showBtn);
    block.appendChild(moreBar);
  }

  return block;
}
