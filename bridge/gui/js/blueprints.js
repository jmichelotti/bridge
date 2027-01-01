// Agent Blueprints Library view, synced Visual + Raw .md editor, .md import/export, and Launch sheet.

import {
  store,
  setView,
  folderName,
  defaultOptionsForHarness,
  normalizeFolderKey,
  normalizeModeForHarness,
  setHarnessOptions,
  showToast,
  toolName,
} from "./store.js";
import {
  AVATAR_ICON_LIST,
  AVATAR_COLORS,
  AVATAR_EMOJI_PRESETS,
  normalizeAvatar,
  renderAvatar,
} from "./avatar.js";
import { EXAMPLE_FOLDER } from "./system.js";

const SLUG_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const INPUT_NAME_RE = /^[A-Za-z_][A-Za-z0-9_-]{0,63}$/;
const YAML_KEYWORDS = new Set(["true", "false", "null", "~", "yes", "no", "on", "off"]);

// ---------------------------------------------------------------------------
// Pure helpers (exported for unit tests & Visual <-> Raw .md sync)
// ---------------------------------------------------------------------------

export function slugifyTitle(raw) {
  const cleaned = String(raw || "")
    .toLowerCase()
    .replace(/\.md$/i, "")
    .replace(/[^a-z0-9_-]+/g, "-")
    .replace(/-{2,}/g, "-")
    .replace(/^[-_]+|[-_]+$/g, "");
  return cleaned.slice(0, 64);
}

export function makeCopySlug(baseSlug, existingNames = []) {
  const existing = new Set(Array.from(existingNames, (n) => String(n || "").toLowerCase()));
  const root = (slugifyTitle(baseSlug) || "blueprint").slice(0, 56);
  const first = `${root}-copy`;
  if (!existing.has(first)) return first;
  for (let i = 2; i < 1000; i++) {
    const candidate = `${root}-copy-${i}`.slice(0, 64);
    if (!existing.has(candidate)) return candidate;
  }
  return `${root}-${Date.now().toString(36).slice(-4)}`.slice(0, 64);
}

function needsYamlQuotes(value) {
  if (value === "") return true;
  if (value !== value.trim()) return true;
  if (YAML_KEYWORDS.has(value.toLowerCase())) return true;
  if (/^[#\-?\[\]{},&*!|>'\"%@`]/.test(value)) return true;
  if (value.includes(": ") || value.endsWith(":") || value.includes(" #")) return true;
  if (/[\n\r\t]/.test(value)) return true;
  return false;
}

function formatYamlScalar(value) {
  const s = String(value ?? "");
  return needsYamlQuotes(s) ? JSON.stringify(s) : s;
}

function emitMultilineYaml(lines, indent, key, value) {
  const norm = String(value ?? "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  if (norm.includes("\n")) {
    const first = norm.split("\n", 1)[0];
    const header = first.startsWith(" ") ? "|2" : "|";
    lines.push(`${indent}${key}: ${header}`);
    const subIndent = `${indent}  `;
    for (const sub of norm.split("\n")) {
      lines.push(sub ? `${subIndent}${sub}` : "");
    }
  } else {
    lines.push(`${indent}${key}: ${formatYamlScalar(norm)}`);
  }
}

export function serializeBlueprintToMd(bp) {
  const name = String(bp?.name || "").trim();
  const description = String(bp?.description || "").trim();
  const tools = Array.isArray(bp?.tools)
    ? bp.tools.map((t) => String(t).trim()).filter(Boolean)
    : String(bp?.tools || "")
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean);
  const avatar = normalizeAvatar(bp?.avatar);
  const isDefaultAvatar =
    avatar.kind === "icon" && avatar.value === "spark" && avatar.color === "cyan";

  const title = String(bp?.title || "").trim();
  const tagline = String(bp?.tagline || "").trim();
  const harness = String(bp?.harness || "").trim();
  const model = String(bp?.model || "").trim();
  const effort = String(bp?.effort || "").trim();
  const mode = String(bp?.mode || "").trim();
  const readOnly = Boolean(bp?.read_only);
  const outputKind = String(bp?.output_kind || "").trim().toLowerCase();
  const bridgeTools = Array.isArray(bp?.bridge_tools) ? bp.bridge_tools : [];
  const inputs = Array.isArray(bp?.inputs) ? bp.inputs : [];
  const starterPrompt = String(bp?.starter_prompt || "").replace(/\r\n/g, "\n").replace(/\n+$/, "");

  const lines = ["---"];
  lines.push(`name: ${name}`);
  if (description) {
    emitMultilineYaml(lines, "", "description", description);
  } else {
    lines.push('description: ""');
  }
  if (tools.length > 0) {
    lines.push(`tools: ${tools.join(", ")}`);
  }

  const hasBridge = Boolean(
    title ||
      tagline ||
      !isDefaultAvatar ||
      harness ||
      model ||
      effort ||
      mode ||
      readOnly ||
      outputKind ||
      bridgeTools.length > 0 ||
      inputs.length > 0 ||
      starterPrompt
  );

  if (hasBridge) {
    lines.push("bridge:");
    if (title) lines.push(`  title: ${formatYamlScalar(title)}`);
    if (tagline) lines.push(`  tagline: ${formatYamlScalar(tagline)}`);
    if (!isDefaultAvatar) {
      lines.push("  avatar:");
      lines.push(`    kind: ${formatYamlScalar(avatar.kind)}`);
      lines.push(`    value: ${formatYamlScalar(avatar.value)}`);
      lines.push(`    color: ${formatYamlScalar(avatar.color)}`);
    }
    if (harness) lines.push(`  harness: ${formatYamlScalar(harness)}`);
    if (model) lines.push(`  model: ${formatYamlScalar(model)}`);
    if (effort) lines.push(`  effort: ${formatYamlScalar(effort)}`);
    if (mode) lines.push(`  mode: ${formatYamlScalar(mode)}`);
    if (readOnly) lines.push("  read_only: true");
    if (outputKind) lines.push(`  output_kind: ${formatYamlScalar(outputKind)}`);
    if (bridgeTools.length > 0) lines.push(`  bridge_tools: ${bridgeTools.join(", ")}`);
    if (inputs.length > 0) {
      lines.push("  inputs:");
      for (const inp of inputs) {
        const iName = String(inp?.name || "").trim();
        const iLabel = String(inp?.label || "").trim() || iName;
        const iType = String(inp?.type || "text").trim();
        const iReq = Boolean(inp?.required);
        const iDef = String(inp?.default ?? "");
        const iPh = String(inp?.placeholder ?? "");
        const iChoices = Array.isArray(inp?.choices)
          ? inp.choices.map((c) => String(c).trim()).filter(Boolean)
          : [];
        lines.push(`    - name: ${formatYamlScalar(iName)}`);
        lines.push(`      label: ${formatYamlScalar(iLabel)}`);
        if (iType !== "text") lines.push(`      type: ${formatYamlScalar(iType)}`);
        if (iReq) lines.push("      required: true");
        if (iDef !== "") lines.push(`      default: ${formatYamlScalar(iDef)}`);
        if (iPh !== "") lines.push(`      placeholder: ${formatYamlScalar(iPh)}`);
        if (iChoices.length > 0) {
          lines.push("      choices:");
          for (const ch of iChoices) {
            lines.push(`        - ${formatYamlScalar(ch)}`);
          }
        }
      }
    }
    if (starterPrompt) {
      emitMultilineYaml(lines, "  ", "starter_prompt", starterPrompt);
    }
  }

  lines.push("---");
  const body = String(bp?.instructions || "").replace(/\r\n/g, "\n").trim();
  return body ? `${lines.join("\n")}\n\n${body}\n` : `${lines.join("\n")}\n`;
}

// Lightweight client-side YAML-subset parser (mirrors bridge/blueprints.py for instant Visual <-> Raw sync)
function stripInlineCommentJs(raw) {
  let quote = null;
  for (let i = 0; i < raw.length; i++) {
    const ch = raw[i];
    if (quote === '"') {
      if (ch === "\\" && i + 1 < raw.length) {
        i++;
        continue;
      }
      if (ch === '"') quote = null;
    } else if (quote === "'") {
      if (ch === "'" && raw[i + 1] === "'") {
        i++;
        continue;
      }
      if (ch === "'") quote = null;
    } else {
      if ((ch === '"' || ch === "'") && (i === 0 || /[\s\[{,:]/.test(raw[i - 1]))) {
        quote = ch;
      } else if (ch === "#" && (i === 0 || raw[i - 1] === " " || raw[i - 1] === "\t")) {
        return raw.slice(0, i).trimEnd();
      }
    }
  }
  return raw.trimEnd();
}

function splitFlowItemsJs(inner, lineno) {
  const items = [];
  let buf = "";
  let quote = null;
  let depth = 0;
  for (let i = 0; i < inner.length; i++) {
    const ch = inner[i];
    if (quote === '"') {
      buf += ch;
      if (ch === "\\" && i + 1 < inner.length) {
        buf += inner[++i];
        continue;
      }
      if (ch === '"') quote = null;
      continue;
    }
    if (quote === "'") {
      buf += ch;
      if (ch === "'" && inner[i + 1] === "'") {
        buf += inner[++i];
        continue;
      }
      if (ch === "'") quote = null;
      continue;
    }
    if (ch === '"' || ch === "'") {
      quote = ch;
      buf += ch;
    } else if (ch === "[" || ch === "{") {
      depth++;
      buf += ch;
    } else if (ch === "]" || ch === "}") {
      depth--;
      if (depth < 0) throw new Error(`Frontmatter line ${lineno}: mismatched bracket.`);
      buf += ch;
    } else if (ch === "," && depth === 0) {
      items.push(buf.trim());
      buf = "";
    } else {
      buf += ch;
    }
  }
  if (quote !== null || depth !== 0) {
    throw new Error(`Frontmatter line ${lineno}: unclosed flow collection or quote.`);
  }
  if (buf.trim()) items.push(buf.trim());
  return items;
}

function parseScalarJs(raw, lineno) {
  const s = stripInlineCommentJs(String(raw || "").trim());
  if (!s) return "";
  if (s.startsWith('"')) {
    if (s.length < 2 || !s.endsWith('"')) {
      throw new Error(`Frontmatter line ${lineno}: unclosed double-quoted string.`);
    }
    try {
      return String(JSON.parse(s));
    } catch (_) {
      throw new Error(`Frontmatter line ${lineno}: invalid double-quoted string.`);
    }
  }
  if (s.startsWith("'")) {
    if (s.length < 2 || !s.endsWith("'")) {
      throw new Error(`Frontmatter line ${lineno}: unclosed single-quoted string.`);
    }
    return s.slice(1, -1).replace(/''/g, "'");
  }
  if (s.startsWith("[")) {
    if (!s.endsWith("]")) throw new Error(`Frontmatter line ${lineno}: unclosed list.`);
    const inner = s.slice(1, -1).trim();
    return inner ? splitFlowItemsJs(inner, lineno).map((it) => parseScalarJs(it, lineno)) : [];
  }
  if (s.startsWith("{")) {
    if (!s.endsWith("}")) throw new Error(`Frontmatter line ${lineno}: unclosed mapping.`);
    const inner = s.slice(1, -1).trim();
    const out = {};
    if (inner) {
      for (const item of splitFlowItemsJs(inner, lineno)) {
        const [k, v] = splitKeyValueJs(item, lineno);
        out[k] = parseScalarJs(v, lineno);
      }
    }
    return out;
  }
  const low = s.toLowerCase();
  if (low === "true") return true;
  if (low === "false") return false;
  if (low === "null" || low === "~") return null;
  return s;
}

function splitKeyValueJs(text, lineno) {
  const colon = text.indexOf(":");
  if (colon <= 0) throw new Error(`Frontmatter line ${lineno}: expected 'key: value'.`);
  const key = text.slice(0, colon).trim().replace(/^["']|["']$/g, "");
  const after = text.slice(colon + 1);
  if (after && after[0] !== " " && after[0] !== "\t") {
    throw new Error(`Frontmatter line ${lineno}: expected space after ':'.`);
  }
  return [key, after.trim()];
}

const BLOCK_SCALAR_RE = /^([|>])(?:([+-])(\d+)?|(\d+)([+-])?)?\s*(?:#.*)?$/;

function lineIndentJs(line, lineno) {
  let indent = 0;
  for (const ch of line) {
    if (ch === " ") indent++;
    else if (ch === "\t") throw new Error(`Frontmatter line ${lineno}: tab indentation not allowed.`);
    else break;
  }
  return indent;
}

function nextMeaningfulJs(lines, idx) {
  while (idx < lines.length) {
    const trimmed = lines[idx].trim();
    if (trimmed && !trimmed.startsWith("#")) return idx;
    idx++;
  }
  return -1;
}

function isSeqLineJs(stripped) {
  return stripped === "-" || stripped.startsWith("- ") || stripped.startsWith("-\t");
}

function parseBlockScalarJs(lines, startIdx, parentIndent, header, lineno) {
  const m = BLOCK_SCALAR_RE.exec(header.trim());
  if (!m) throw new Error(`Frontmatter line ${lineno}: invalid block scalar header.`);
  const style = m[1];
  const chomp = m[2] || m[5] || "";
  const expStr = m[3] || m[4];
  let blockIndent = expStr ? parentIndent + Number(expStr) : null;
  const collected = [];
  let idx = startIdx;

  while (idx < lines.length) {
    const line = lines[idx];
    if (line.trim() === "") {
      collected.push(line);
      idx++;
      continue;
    }
    const ind = lineIndentJs(line, idx + 2);
    if (blockIndent === null) {
      if (ind <= parentIndent) break;
      blockIndent = ind;
    } else if (ind < blockIndent) {
      break;
    }
    collected.push(line);
    idx++;
  }

  let trailing = 0;
  while (collected.length > 0 && collected[collected.length - 1].trim() === "") {
    collected.pop();
    trailing++;
  }
  if (collected.length === 0 || blockIndent === null) {
    return [chomp === "+" ? "\n".repeat(trailing) : "", idx];
  }
  const dedented = collected.map((ln) => (ln.trim() === "" ? "" : ln.slice(blockIndent)));
  let body;
  if (style === "|") {
    body = dedented.join("\n");
  } else {
    const parts = [];
    for (let i = 0; i < dedented.length; i++) {
      const cur = dedented[i];
      if (cur === "") {
        parts.push("\n");
      } else if (cur.startsWith(" ")) {
        if (parts.length && !parts[parts.length - 1].endsWith("\n")) parts.push("\n");
        parts.push(cur);
        if (i + 1 < dedented.length) parts.push("\n");
      } else {
        if (parts.length && !parts[parts.length - 1].endsWith("\n")) parts.push(" ");
        parts.push(cur);
      }
    }
    body = parts.join("");
  }
  if (chomp === "-") return [body, idx];
  if (chomp === "+") return [body + "\n" + "\n".repeat(trailing), idx];
  return [body + "\n", idx];
}

function parseBlockValueJs(lines, idx, parentIndent) {
  const nxt = nextMeaningfulJs(lines, idx);
  if (nxt === -1) return [null, lines.length];
  const nxtIndent = lineIndentJs(lines[nxt], nxt + 2);
  const nxtStripped = lines[nxt].slice(nxtIndent);
  if (isSeqLineJs(nxtStripped) && nxtIndent >= parentIndent) {
    return parseSeqJs(lines, nxt, nxtIndent);
  }
  if (nxtIndent > parentIndent) {
    return parseMapJs(lines, nxt, nxtIndent);
  }
  return [null, idx];
}

function looksLikeMapEntryJs(text) {
  const colon = text.indexOf(":");
  if (colon <= 0) return false;
  const key = text.slice(0, colon).trim();
  if (!/^[A-Za-z_][A-Za-z0-9_.-]*$/.test(key)) return false;
  return colon + 1 === text.length || text[colon + 1] === " " || text[colon + 1] === "\t";
}

function parseSeqJs(lines, idx, seqIndent) {
  const items = [];
  while (true) {
    const nxt = nextMeaningfulJs(lines, idx);
    if (nxt === -1) return [items, lines.length];
    const line = lines[nxt];
    const indent = lineIndentJs(line, nxt + 2);
    if (indent < seqIndent) return [items, nxt];
    if (indent > seqIndent) throw new Error(`Frontmatter line ${nxt + 2}: unexpected list indent.`);
    const stripped = line.slice(indent);
    if (!isSeqLineJs(stripped)) return [items, nxt];

    const afterDash = stripped.slice(1);
    const restL = afterDash.replace(/^ +/, "");
    const restCol = indent + 1 + (afterDash.length - restL.length);
    const rest = restL.trim();
    idx = nxt + 1;

    if (!rest || rest.startsWith("#")) {
      const [val, nextIdx] = parseBlockValueJs(lines, idx, indent);
      items.push(val);
      idx = nextIdx;
      continue;
    }

    if (!/^[[\{|>]/.test(rest) && looksLikeMapEntryJs(rest)) {
      const [k, vStr] = splitKeyValueJs(rest, nxt + 2);
      const obj = {};
      if (!vStr || vStr.startsWith("#")) {
        const [val, nextIdx] = parseBlockValueJs(lines, idx, restCol);
        obj[k] = val;
        idx = nextIdx;
      } else if ((vStr[0] === "|" || vStr[0] === ">") && BLOCK_SCALAR_RE.test(vStr)) {
        const [val, nextIdx] = parseBlockScalarJs(lines, idx, restCol, vStr, nxt + 2);
        obj[k] = val;
        idx = nextIdx;
      } else {
        obj[k] = parseScalarJs(vStr, nxt + 2);
      }
      const subNxt = nextMeaningfulJs(lines, idx);
      if (subNxt !== -1 && lineIndentJs(lines[subNxt], subNxt + 2) > indent) {
        const [more, nextIdx] = parseMapJs(lines, subNxt, lineIndentJs(lines[subNxt], subNxt + 2));
        Object.assign(obj, more);
        idx = nextIdx;
      }
      items.push(obj);
      continue;
    }

    if ((rest[0] === "|" || rest[0] === ">") && BLOCK_SCALAR_RE.test(rest)) {
      const [val, nextIdx] = parseBlockScalarJs(lines, idx, indent, rest, nxt + 2);
      items.push(val);
      idx = nextIdx;
      continue;
    }
    items.push(parseScalarJs(rest, nxt + 2));
  }
}

function parseMapJs(lines, idx, mapIndent) {
  const out = {};
  while (true) {
    const nxt = nextMeaningfulJs(lines, idx);
    if (nxt === -1) return [out, lines.length];
    const line = lines[nxt];
    const indent = lineIndentJs(line, nxt + 2);
    if (indent < mapIndent) return [out, nxt];
    if (indent > mapIndent) {
      throw new Error(`Frontmatter line ${nxt + 2}: unexpected indentation.`);
    }
    const stripped = line.slice(indent).trimEnd();
    if (isSeqLineJs(stripped)) return [out, nxt];

    const [k, vStr] = splitKeyValueJs(stripped, nxt + 2);
    idx = nxt + 1;

    if (!vStr || vStr.startsWith("#")) {
      const [val, nextIdx] = parseBlockValueJs(lines, idx, indent);
      out[k] = val;
      idx = nextIdx;
    } else if ((vStr[0] === "|" || vStr[0] === ">") && BLOCK_SCALAR_RE.test(vStr)) {
      const [val, nextIdx] = parseBlockScalarJs(lines, idx, indent, vStr, nxt + 2);
      out[k] = val;
      idx = nextIdx;
    } else {
      out[k] = parseScalarJs(vStr, nxt + 2);
    }
  }
}

export function parseBlueprintMdClient(rawText, fallbackName = "") {
  const cleaned = String(rawText || "").replace(/^\uFEFF/, "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const lines = cleaned.split("\n");
  if (!lines.length || lines[0].trim() !== "---") {
    throw new Error("Missing opening '---' YAML frontmatter delimiter.");
  }
  let closeIdx = -1;
  for (let i = 1; i < lines.length; i++) {
    const t = lines[i].trim();
    if (t === "---" || t === "...") {
      closeIdx = i;
      break;
    }
  }
  if (closeIdx === -1) {
    throw new Error("Missing closing '---' YAML frontmatter delimiter.");
  }
  const fmLines = lines.slice(1, closeIdx);
  const body = lines.slice(closeIdx + 1).join("\n").trim();

  const first = nextMeaningfulJs(fmLines, 0);
  const fm = first === -1 ? {} : parseMapJs(fmLines, first, 0)[0];

  const name = String(fm.name ?? "").trim() || slugifyTitle(fallbackName);
  if (!name) throw new Error("Frontmatter is missing required 'name' field.");
  if (!SLUG_RE.test(name)) {
    throw new Error(`Invalid blueprint name "${name}" (use lowercase letters, numbers, - or _).`);
  }

  const namesIn = (raw) =>
    (Array.isArray(raw) ? raw : typeof raw === "string" ? raw.split(",") : []).map((t) => String(t).trim()).filter(Boolean);
  const tools = namesIn(fm.tools);

  const bridgeCfg = fm.bridge && typeof fm.bridge === "object" && !Array.isArray(fm.bridge) ? fm.bridge : {};
  const rawAvatar = bridgeCfg.avatar;
  let avatar;
  if (typeof rawAvatar === "string") {
    const s = rawAvatar.trim();
    if (/^(https?:\/\/|data:image\/|\/|\.\.?\/)/i.test(s) || /\.(png|jpe?g|gif|webp|svg|avif)$/i.test(s)) {
      avatar = { kind: "image", value: s, color: "cyan" };
    } else if (/^[a-z0-9][a-z0-9_-]*$/.test(s)) {
      avatar = { kind: "icon", value: s, color: "cyan" };
    } else {
      avatar = { kind: "emoji", value: s, color: "cyan" };
    }
  } else {
    avatar = normalizeAvatar(rawAvatar);
  }

  const rawInputs = Array.isArray(bridgeCfg.inputs) ? bridgeCfg.inputs : [];
  const inputs = rawInputs
    .filter((it) => it && typeof it === "object")
    .map((it) => ({
      name: String(it.name || "").trim(),
      label: String(it.label || it.name || "").trim(),
      type: ["text", "textarea", "select"].includes(String(it.type || "text").toLowerCase())
        ? String(it.type || "text").toLowerCase()
        : "text",
      required: Boolean(it.required),
      default: String(it.default ?? ""),
      placeholder: String(it.placeholder ?? ""),
      choices: Array.isArray(it.choices)
        ? it.choices.map((c) => String(c).trim()).filter(Boolean)
        : typeof it.choices === "string"
        ? it.choices.split(",").map((c) => c.trim()).filter(Boolean)
        : [],
    }));

  const title = String(bridgeCfg.title ?? "").trim();
  const displayTitle =
    title ||
    name
      .split(/[-_]+/)
      .filter(Boolean)
      .map((p) => p[0].toUpperCase() + p.slice(1))
      .join(" ");

  return {
    name,
    title,
    display_title: displayTitle,
    tagline: String(bridgeCfg.tagline ?? "").trim(),
    description: String(fm.description ?? "").trim(),
    tools,
    avatar,
    harness: String(bridgeCfg.harness ?? "").trim(),
    model: String(bridgeCfg.model ?? fm.model ?? "").trim(),
    effort: String(bridgeCfg.effort ?? "").trim(),
    mode: String(bridgeCfg.mode ?? "").trim(),
    read_only: Boolean(bridgeCfg.read_only),
    output_kind: String(bridgeCfg.output_kind ?? "").trim().toLowerCase(),
    bridge_tools: namesIn(bridgeCfg.bridge_tools),
    inputs,
    starter_prompt: String(bridgeCfg.starter_prompt ?? "").replace(/\n+$/, ""),
    instructions: body,
  };
}

export function filterBlueprints(list, { query = "", source = "all" } = {}) {
  const q = String(query || "").trim().toLowerCase();
  const src = String(source || "all").toLowerCase();
  return (list || []).filter((bp) => {
    if (src === "builtin") {
      if (bp.source !== "builtin" && !bp.overrides_builtin) return false;
    } else if (src === "library") {
      if (bp.source !== "library") return false;
    } else if (src === "repo") {
      if (bp.source !== "repo") return false;
    }
    if (!q) return true;
    const hay = [
      bp.name,
      bp.title,
      bp.display_title,
      bp.tagline,
      bp.description,
      bp.harness,
      bp.model,
      ...(bp.tools || []),
    ]
      .filter(Boolean)
      .join(" ")
      .toLowerCase();
    return hay.includes(q);
  });
}

export function computeBlueprintLaunchDefaults(bp, harness) {
  const rawMode = bp?.mode ? bp.mode : bp?.read_only ? "plan" : "";
  const normMode = normalizeModeForHarness(harness, rawMode);
  const overrides = {
    ...(bp?.model ? { model: bp.model } : {}),
    ...(bp?.effort ? { effort: bp.effort } : {}),
    ...(normMode ? { mode: normMode } : {}),
  };
  return defaultOptionsForHarness(harness, overrides);
}

// ---------------------------------------------------------------------------
// Desktop / Browser file helpers
// ---------------------------------------------------------------------------

async function copyTextToClipboard(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  ta.remove();
}

async function exportMarkdownFile(filename, content) {
  const api = window.pywebview?.api;
  if (api && typeof api.save_markdown_file === "function") {
    const res = await api.save_markdown_file(filename, content);
    if (res && res.ok) {
      showToast(`Exported to ${res.path}`);
      return true;
    }
    if (res && res.cancelled) return false;
    throw new Error(res?.error || "Could not export markdown file.");
  }

  // Browser fallback: download Blob as .md
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename.endsWith(".md") ? filename : `${filename}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`Downloaded ${a.download}`);
  return true;
}

function pickMarkdownFilesFromBrowser() {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ".md,.markdown,text/markdown";
    input.multiple = true;
    input.addEventListener("change", async () => {
      const files = Array.from(input.files || []);
      const results = [];
      for (const file of files) {
        try {
          const content = await file.text();
          results.push({ filename: file.name, content });
        } catch (err) {
          results.push({ filename: file.name, error: err?.message || "Read failed" });
        }
      }
      resolve(results);
    });
    input.click();
  });
}

async function pickMarkdownFiles() {
  const api = window.pywebview?.api;
  if (api && typeof api.pick_markdown_files === "function") {
    return (await api.pick_markdown_files()) || [];
  }
  return await pickMarkdownFilesFromBrowser();
}

async function pickFolderNative() {
  const api = window.pywebview?.api;
  if (api && typeof api.pick_folder === "function") {
    try {
      return await api.pick_folder();
    } catch (_) {
      return null;
    }
  }
  return null;
}

// ---------------------------------------------------------------------------
// Main Blueprints Library + Editor + Import + Launch controller
// ---------------------------------------------------------------------------

function makeBlankBlueprint() {
  return {
    id: null,
    name: "",
    source: "library",
    title: "",
    display_title: "",
    tagline: "",
    description: "",
    tools: [],
    avatar: { kind: "icon", value: "spark", color: "cyan" },
    harness: "",
    model: "",
    effort: "",
    mode: "",
    read_only: false,
    output_kind: "",
    bridge_tools: [],
    inputs: [],
    starter_prompt: "",
    instructions: "",
    overrides_builtin: false,
  };
}

function sourceBadgeInfo(bp) {
  if (bp.source === "repo") {
    return { label: "Repo", cls: "repo", title: "Read-only agent from repository .claude/agents/" };
  }
  if (bp.overrides_builtin) {
    return { label: "Customized", cls: "customized", title: "Library override of a built-in blueprint" };
  }
  if (bp.source === "builtin") {
    return { label: "Built-in", cls: "builtin", title: "Bundled Bridge blueprint" };
  }
  return { label: "Library", cls: "library", title: "Saved in your global Bridge library" };
}

function gatherKnownFolders() {
  const out = [];
  const seen = new Set();
  const push = (f) => {
    const clean = String(f || "").trim();
    if (!clean) return;
    const key = normalizeFolderKey(clean);
    if (seen.has(key)) return;
    seen.add(key);
    out.push(clean);
  };
  const focusedPane = store.panes[store.focusedPane];
  if (focusedPane?.session) {
    push(store.sessions.get(focusedPane.session)?.folder);
  } else if (focusedPane?.draft?.folder) {
    push(focusedPane.draft.folder);
  }
  if (store.blueprintFolder) push(store.blueprintFolder);
  for (const sf of store.settings?.saved_folders || []) push(sf.path);
  for (const s of store.sessions.values()) push(s.folder);
  if (store.lastFolder) push(store.lastFolder);
  return out;
}

export function initBlueprints(viewEl, actions) {
  const editorBackdrop = document.getElementById("blueprint-editor-modal");
  const importBackdrop = document.getElementById("blueprint-import-modal");
  const launchBackdrop = document.getElementById("blueprint-launch-modal");

  let searchQuery = "";
  let sourceFilter = "all";
  let selectedFolder = "";

  // Static Library shell
  viewEl.textContent = "";

  const dropOverlay = document.createElement("div");
  dropOverlay.className = "bp-drop-overlay";
  dropOverlay.hidden = true;
  const dropOverlayInner = document.createElement("div");
  dropOverlayInner.className = "bp-drop-overlay-box";
  dropOverlayInner.textContent = "Drop .md blueprint file(s) to import into your library";
  dropOverlay.appendChild(dropOverlayInner);
  viewEl.appendChild(dropOverlay);

  const header = document.createElement("div");
  header.className = "bp-header";

  const titleGroup = document.createElement("div");
  titleGroup.className = "bp-title-group";
  const h1 = document.createElement("h1");
  h1.textContent = "Agent Blueprints";
  const subtitle = document.createElement("p");
  subtitle.className = "bp-subtitle";
  subtitle.textContent =
    "Reusable .md agent definitions compatible with .claude/agents/*.md. Share as a single file over Slack or email.";
  titleGroup.appendChild(h1);
  titleGroup.appendChild(subtitle);

  const headerActions = document.createElement("div");
  headerActions.className = "bp-header-actions";

  const btnImport = document.createElement("button");
  btnImport.type = "button";
  btnImport.className = "btn";
  btnImport.textContent = "Import .md";
  btnImport.addEventListener("click", () => openImportModal());

  const btnNew = document.createElement("button");
  btnNew.type = "button";
  btnNew.className = "btn btn-primary";
  btnNew.textContent = "+ New Blueprint";
  btnNew.addEventListener("click", () => openEditorModal(makeBlankBlueprint(), { isNew: true }));

  const btnRefresh = document.createElement("button");
  btnRefresh.type = "button";
  btnRefresh.className = "btn btn-ghost";
  btnRefresh.textContent = "Refresh";
  btnRefresh.addEventListener("click", () => refresh());

  const btnBack = document.createElement("button");
  btnBack.type = "button";
  btnBack.className = "btn";
  btnBack.textContent = "Back to Panes";
  btnBack.addEventListener("click", () => {
    if (actions?.showWorkspace) actions.showWorkspace();
    else setView("workspace");
  });

  headerActions.appendChild(btnImport);
  headerActions.appendChild(btnNew);
  headerActions.appendChild(btnRefresh);
  headerActions.appendChild(btnBack);
  header.appendChild(titleGroup);
  header.appendChild(headerActions);
  viewEl.appendChild(header);

  // Toolbar: search + filter pills + active repo folder selector
  const toolbar = document.createElement("div");
  toolbar.className = "bp-toolbar";

  const searchInput = document.createElement("input");
  searchInput.type = "search";
  searchInput.className = "bp-search";
  searchInput.placeholder = "Search blueprints by name, description, or tool…";
  searchInput.setAttribute("aria-label", "Search blueprints");
  searchInput.addEventListener("input", () => {
    searchQuery = searchInput.value;
    renderCards();
  });

  const filterGroup = document.createElement("div");
  filterGroup.className = "seg bp-filter-seg";
  filterGroup.setAttribute("role", "group");
  filterGroup.setAttribute("aria-label", "Filter blueprint source");

  const filterDefs = [
    { key: "all", label: "All" },
    { key: "builtin", label: "Built-in" },
    { key: "library", label: "Library" },
    { key: "repo", label: "Repo" },
  ];
  const filterBtns = new Map();
  for (const def of filterDefs) {
    const b = document.createElement("button");
    b.type = "button";
    b.dataset.source = def.key;
    b.textContent = def.label;
    if (def.key === sourceFilter) b.classList.add("active");
    b.addEventListener("click", () => {
      sourceFilter = def.key;
      for (const [k, btn] of filterBtns.entries()) {
        btn.classList.toggle("active", k === sourceFilter);
      }
      renderCards();
    });
    filterBtns.set(def.key, b);
    filterGroup.appendChild(b);
  }

  const folderContext = document.createElement("div");
  folderContext.className = "bp-folder-context";
  const folderLbl = document.createElement("span");
  folderLbl.className = "bp-folder-label";
  folderLbl.textContent = "Repo agents:";
  const folderSelect = document.createElement("select");
  folderSelect.className = "bp-folder-select";
  folderSelect.setAttribute("aria-label", "Active repository folder for repo agents");
  folderSelect.addEventListener("change", () => {
    selectedFolder = folderSelect.value;
    refresh(selectedFolder);
  });
  const btnFolderBrowse = document.createElement("button");
  btnFolderBrowse.type = "button";
  btnFolderBrowse.className = "btn btn-ghost";
  btnFolderBrowse.textContent = "Browse…";
  btnFolderBrowse.addEventListener("click", async () => {
    const picked = await pickFolderNative();
    if (picked) {
      selectedFolder = picked;
      refresh(selectedFolder);
    } else {
      const entered = window.prompt("Repository folder to scan for .claude/agents/*.md:", selectedFolder || "");
      if (entered && entered.trim()) {
        selectedFolder = entered.trim();
        refresh(selectedFolder);
      }
    }
  });
  folderContext.appendChild(folderLbl);
  folderContext.appendChild(folderSelect);
  folderContext.appendChild(btnFolderBrowse);

  toolbar.appendChild(searchInput);
  toolbar.appendChild(filterGroup);
  toolbar.appendChild(folderContext);
  viewEl.appendChild(toolbar);

  const warningsBox = document.createElement("div");
  warningsBox.className = "bp-warnings";
  warningsBox.hidden = true;
  viewEl.appendChild(warningsBox);

  const gridEl = document.createElement("div");
  gridEl.className = "bp-grid";
  viewEl.appendChild(gridEl);

  // Drag-and-drop .md files directly onto #blueprints-view
  let dragDepth = 0;
  viewEl.addEventListener("dragenter", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    dragDepth++;
    dropOverlay.hidden = false;
  });
  viewEl.addEventListener("dragover", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = "copy";
  });
  viewEl.addEventListener("dragleave", (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) dropOverlay.hidden = true;
  });
  viewEl.addEventListener("drop", async (e) => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    dragDepth = 0;
    dropOverlay.hidden = true;
    const files = Array.from(e.dataTransfer.files || []).filter(
      (f) => f.name.toLowerCase().endsWith(".md") || f.type === "text/markdown" || f.type === "text/plain"
    );
    if (files.length === 0) {
      showToast("Drop one or more .md blueprint files to import.", "error");
      return;
    }
    const items = [];
    for (const file of files) {
      try {
        items.push({ filename: file.name, content: await file.text() });
      } catch (err) {
        showToast(`Could not read ${file.name}: ${err.message}`, "error");
      }
    }
    await handleDroppedOrPickedFiles(items);
  });

  function resolveEffectiveFolder() {
    if (selectedFolder) return selectedFolder;
    const known = gatherKnownFolders();
    return known[0] || "";
  }

  function renderFolderSelect() {
    const known = gatherKnownFolders();
    const cur = resolveEffectiveFolder();
    if (cur && !known.some((f) => normalizeFolderKey(f) === normalizeFolderKey(cur))) {
      known.unshift(cur);
    }
    folderSelect.textContent = "";
    const noneOpt = document.createElement("option");
    noneOpt.value = "";
    noneOpt.textContent = known.length ? "(No repo folder)" : "(Pick a repo folder…)";
    folderSelect.appendChild(noneOpt);
    for (const f of known) {
      const opt = document.createElement("option");
      opt.value = f;
      opt.textContent = `${folderName(f)} — ${f}`;
      if (cur && normalizeFolderKey(f) === normalizeFolderKey(cur)) {
        opt.selected = true;
      }
      folderSelect.appendChild(opt);
    }
  }

  function renderWarnings() {
    const warnings = store.blueprintWarnings || [];
    if (warnings.length === 0) {
      warningsBox.hidden = true;
      warningsBox.textContent = "";
      return;
    }
    warningsBox.hidden = false;
    warningsBox.textContent = "";
    const title = document.createElement("div");
    title.className = "bp-warnings-title";
    title.textContent = `Skipped ${warnings.length} malformed blueprint ${warnings.length === 1 ? "file" : "files"}:`;
    warningsBox.appendChild(title);
    for (const w of warnings) {
      const line = document.createElement("div");
      line.className = "bp-warnings-item";
      line.textContent = w;
      warningsBox.appendChild(line);
    }
  }

  function updateFilterCounts() {
    const all = store.blueprints || [];
    const counts = {
      all: all.length,
      builtin: all.filter((b) => b.source === "builtin" || b.overrides_builtin).length,
      library: all.filter((b) => b.source === "library").length,
      repo: all.filter((b) => b.source === "repo").length,
    };
    for (const def of filterDefs) {
      const btn = filterBtns.get(def.key);
      if (btn) btn.textContent = `${def.label} (${counts[def.key]})`;
    }
  }

  function renderCards() {
    updateFilterCounts();
    renderWarnings();
    renderFolderSelect();

    const filtered = filterBlueprints(store.blueprints, {
      query: searchQuery,
      source: sourceFilter,
    });

    gridEl.textContent = "";
    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "bp-empty";
      if (sourceFilter === "repo" && !resolveEffectiveFolder()) {
        empty.textContent = "Choose a repository folder above to discover .claude/agents/*.md files.";
      } else if (sourceFilter === "repo") {
        empty.textContent = `No .claude/agents/*.md blueprints found in ${folderName(resolveEffectiveFolder())}.`;
      } else if (searchQuery.trim()) {
        empty.textContent = `No blueprints match "${searchQuery.trim()}".`;
      } else {
        empty.textContent = "No blueprints in this category yet. Click '+ New Blueprint' or 'Import .md' to add one.";
      }
      gridEl.appendChild(empty);
      return;
    }

    for (const bp of filtered) {
      gridEl.appendChild(buildBlueprintCard(bp));
    }
  }

  function buildBlueprintCard(bp) {
    const card = document.createElement("article");
    card.className = `bp-card bp-card--${bp.source}`;
    card.dataset.blueprintId = bp.id;

    const top = document.createElement("div");
    top.className = "bp-card-top";
    top.appendChild(renderAvatar(bp.avatar, { size: "lg" }));

    const headText = document.createElement("div");
    headText.className = "bp-card-head-text";

    const titleRow = document.createElement("div");
    titleRow.className = "bp-card-title-row";
    const titleEl = document.createElement("h2");
    titleEl.className = "bp-card-title";
    titleEl.textContent = bp.display_title || bp.name;
    titleRow.appendChild(titleEl);

    const badge = sourceBadgeInfo(bp);
    const badgeEl = document.createElement("span");
    badgeEl.className = `bp-source-badge ${badge.cls}`;
    badgeEl.textContent =
      bp.source === "repo" && resolveEffectiveFolder()
        ? `Repo · ${folderName(resolveEffectiveFolder())}`
        : badge.label;
    badgeEl.title = badge.title;
    titleRow.appendChild(badgeEl);
    headText.appendChild(titleRow);

    const slugEl = document.createElement("div");
    slugEl.className = "bp-card-slug";
    slugEl.textContent = `${bp.name}.md`;
    headText.appendChild(slugEl);

    if (bp.tagline) {
      const tagEl = document.createElement("div");
      tagEl.className = "bp-card-tagline";
      tagEl.textContent = bp.tagline;
      headText.appendChild(tagEl);
    }
    top.appendChild(headText);
    card.appendChild(top);

    if (bp.description) {
      const desc = document.createElement("p");
      desc.className = "bp-card-desc";
      desc.textContent = bp.description;
      card.appendChild(desc);
    }

    // Metadata chips
    const meta = document.createElement("div");
    meta.className = "bp-card-meta";
    const addChip = (text, cls = "", title = "") => {
      const chip = document.createElement("span");
      chip.className = `bp-meta-chip${cls ? ` ${cls}` : ""}`;
      chip.textContent = text;
      if (title) chip.title = title;
      meta.appendChild(chip);
    };
    if (bp.output_kind === "prompt") addChip("Prompt workflow", "accent");
    if (bp.output_kind === "report") addChip("Review report", "accent");
    if (bp.read_only) addChip("Read-only");
    if (bp.harness) addChip(bp.harness, `harness-${bp.harness}`);
    if (bp.model) addChip(bp.model);
    if (bp.effort) addChip(`effort: ${bp.effort}`);
    if (bp.mode) addChip(`mode: ${bp.mode}`);
    if (Array.isArray(bp.tools) && bp.tools.length > 0) {
      addChip(
        `${bp.tools.length} ${bp.tools.length === 1 ? "tool" : "tools"}`,
        "",
        `Tools: ${bp.tools.join(", ")}`
      );
    }
    if (Array.isArray(bp.inputs) && bp.inputs.length > 0) {
      addChip(
        `${bp.inputs.length} ${bp.inputs.length === 1 ? "input" : "inputs"}`,
        "",
        bp.inputs.map((i) => i.label || i.name).join(", ")
      );
    }
    if (meta.childNodes.length > 0) {
      card.appendChild(meta);
    }

    // Card actions
    const actRow = document.createElement("div");
    actRow.className = "bp-card-actions";

    const btnLaunch = document.createElement("button");
    btnLaunch.type = "button";
    btnLaunch.className = "btn btn-primary";
    btnLaunch.textContent = "Launch";
    btnLaunch.addEventListener("click", () => {
      openLaunchModal(bp, { folder: resolveEffectiveFolder() });
    });

    const btnEdit = document.createElement("button");
    btnEdit.type = "button";
    btnEdit.className = "btn";
    btnEdit.textContent =
      bp.source === "repo" ? "Inspect" : bp.source === "builtin" ? "Customize" : "Edit";
    btnEdit.addEventListener("click", async () => {
      try {
        const res = await actions.getBlueprint(bp.id, resolveEffectiveFolder());
        openEditorModal(res.blueprint, { isNew: false, rawMd: res.raw_md });
      } catch (err) {
        showToast(`Could not load blueprint: ${err.message}`, "error");
      }
    });

    const btnCopy = document.createElement("button");
    btnCopy.type = "button";
    btnCopy.className = "btn btn-ghost";
    btnCopy.textContent = "Copy .md";
    btnCopy.addEventListener("click", async () => {
      try {
        const res = await actions.getBlueprint(bp.id, resolveEffectiveFolder());
        await copyTextToClipboard(res.raw_md);
        showToast(`Copied ${bp.name}.md to clipboard`);
      } catch (err) {
        showToast(`Could not copy: ${err.message}`, "error");
      }
    });

    const btnExport = document.createElement("button");
    btnExport.type = "button";
    btnExport.className = "btn btn-ghost";
    btnExport.textContent = "Export";
    btnExport.addEventListener("click", async () => {
      try {
        const res = await actions.getBlueprint(bp.id, resolveEffectiveFolder());
        await exportMarkdownFile(`${bp.name}.md`, res.raw_md);
      } catch (err) {
        showToast(`Export failed: ${err.message}`, "error");
      }
    });

    actRow.appendChild(btnLaunch);
    actRow.appendChild(btnEdit);
    actRow.appendChild(btnCopy);
    actRow.appendChild(btnExport);
    card.appendChild(actRow);
    return card;
  }

  // -------------------------------------------------------------------------
  // Blueprint Editor Modal (Synced Visual + Raw .md)
  // -------------------------------------------------------------------------

  function closeEditorModal() {
    if (!editorBackdrop) return;
    editorBackdrop.hidden = true;
    editorBackdrop.textContent = "";
  }

  function openEditorModal(initialBp, { isNew = false, rawMd = "" } = {}) {
    if (!editorBackdrop) return;
    const isRepo = !isNew && initialBp.source === "repo";
    const isBuiltin = !isNew && initialBp.source === "builtin";
    let activeTab = "visual";
    let slugTouched = !isNew && Boolean(initialBp.name);

    let draft = {
      name: initialBp.name || "",
      title: initialBp.title || "",
      tagline: initialBp.tagline || "",
      description: initialBp.description || "",
      tools: Array.isArray(initialBp.tools) ? [...initialBp.tools] : [],
      avatar: normalizeAvatar(initialBp.avatar),
      harness: initialBp.harness || "",
      model: initialBp.model || "",
      effort: initialBp.effort || "",
      mode: initialBp.mode || "",
      read_only: Boolean(initialBp.read_only),
      output_kind: initialBp.output_kind || "",
      bridge_tools: Array.isArray(initialBp.bridge_tools) ? [...initialBp.bridge_tools] : [],
      inputs: Array.isArray(initialBp.inputs)
        ? initialBp.inputs.map((inp) => ({
            name: inp.name || "",
            label: inp.label || "",
            type: inp.type || "text",
            required: Boolean(inp.required),
            default: inp.default || "",
            placeholder: inp.placeholder || "",
            choices: Array.isArray(inp.choices) ? [...inp.choices] : [],
          }))
        : [],
      starter_prompt: initialBp.starter_prompt || "",
      instructions: initialBp.instructions || "",
    };
    let rawBuffer = rawMd || serializeBlueprintToMd(draft);

    editorBackdrop.textContent = "";
    const modal = document.createElement("div");
    modal.className = "modal modal-editor";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");

    // Modal header
    const head = document.createElement("div");
    head.className = "modal-head bp-editor-head";

    const headLeft = document.createElement("div");
    headLeft.className = "bp-editor-head-left";
    const avatarPreviewHost = document.createElement("span");
    avatarPreviewHost.className = "bp-editor-avatar-host";
    const h3 = document.createElement("h3");
    h3.textContent = isNew
      ? "New Blueprint"
      : isRepo
      ? `Inspect Repo Agent: ${initialBp.display_title || initialBp.name}`
      : isBuiltin
      ? `Customize Built-in: ${initialBp.display_title || initialBp.name}`
      : `Edit Blueprint: ${initialBp.display_title || initialBp.name}`;
    headLeft.appendChild(avatarPreviewHost);
    headLeft.appendChild(h3);

    const headRight = document.createElement("div");
    headRight.className = "bp-editor-head-right";

    const tabSeg = document.createElement("div");
    tabSeg.className = "seg";
    const btnTabVisual = document.createElement("button");
    btnTabVisual.type = "button";
    btnTabVisual.textContent = "Visual";
    btnTabVisual.classList.add("active");
    const btnTabRaw = document.createElement("button");
    btnTabRaw.type = "button";
    btnTabRaw.textContent = "Raw .md";
    tabSeg.appendChild(btnTabVisual);
    tabSeg.appendChild(btnTabRaw);

    const btnClose = document.createElement("button");
    btnClose.type = "button";
    btnClose.className = "btn btn-ghost";
    btnClose.textContent = "×";
    btnClose.setAttribute("aria-label", "Close");
    btnClose.addEventListener("click", closeEditorModal);

    headRight.appendChild(tabSeg);
    headRight.appendChild(btnClose);
    head.appendChild(headLeft);
    head.appendChild(headRight);
    modal.appendChild(head);

    if (isRepo) {
      const banner = document.createElement("div");
      banner.className = "bp-repo-banner";
      banner.textContent =
        "Repository agents under .claude/agents/ are read-only in Bridge. Use 'Copy to my library' below to create an editable copy in your global library.";
      modal.appendChild(banner);
    }

    const bodyHost = document.createElement("div");
    bodyHost.className = "bp-editor-body";
    modal.appendChild(bodyHost);

    const visualPane = document.createElement("div");
    visualPane.className = "bp-editor-visual";
    const rawPane = document.createElement("div");
    rawPane.className = "bp-editor-raw";
    rawPane.hidden = true;
    bodyHost.appendChild(visualPane);
    bodyHost.appendChild(rawPane);

    const errorEl = document.createElement("div");
    errorEl.className = "modal-error";
    errorEl.hidden = true;
    modal.appendChild(errorEl);

    function setError(msg) {
      if (!msg) {
        errorEl.hidden = true;
        errorEl.textContent = "";
      } else {
        errorEl.hidden = false;
        errorEl.textContent = msg;
      }
    }

    function refreshAvatarPreview() {
      avatarPreviewHost.textContent = "";
      avatarPreviewHost.appendChild(renderAvatar(draft.avatar, { size: "md" }));
    }

    // --- Raw .md pane ---
    const rawToolbar = document.createElement("div");
    rawToolbar.className = "bp-raw-toolbar";
    const rawStatus = document.createElement("span");
    rawStatus.className = "bp-raw-status";
    const btnRawCopy = document.createElement("button");
    btnRawCopy.type = "button";
    btnRawCopy.className = "btn btn-ghost";
    btnRawCopy.textContent = "Copy .md";
    btnRawCopy.addEventListener("click", async () => {
      try {
        await copyTextToClipboard(rawTextarea.value);
        showToast("Copied raw .md to clipboard");
      } catch (err) {
        showToast(`Copy failed: ${err.message}`, "error");
      }
    });
    rawToolbar.appendChild(rawStatus);
    rawToolbar.appendChild(btnRawCopy);

    const rawTextarea = document.createElement("textarea");
    rawTextarea.className = "bp-raw-textarea";
    rawTextarea.spellcheck = false;
    rawTextarea.readOnly = isRepo;
    rawTextarea.value = rawBuffer;
    rawTextarea.addEventListener("input", () => {
      rawBuffer = rawTextarea.value;
      updateRawStatus();
    });

    rawPane.appendChild(rawToolbar);
    rawPane.appendChild(rawTextarea);

    function updateRawStatus() {
      try {
        const parsed = parseBlueprintMdClient(rawTextarea.value);
        rawStatus.textContent = `Valid .md · ${parsed.name}.md`;
        rawStatus.className = "bp-raw-status ok";
      } catch (err) {
        rawStatus.textContent = err.message;
        rawStatus.className = "bp-raw-status bad";
      }
    }

    // --- Visual form pane (rendered cleanly from `draft`) ---
    function renderVisualForm() {
      visualPane.textContent = "";
      refreshAvatarPreview();

      // 1. Identity section
      const secId = makeEditorSection("Identity");
      const idCols = document.createElement("div");
      idCols.className = "form-cols";

      const titleRow = makeFormField("Display Title", (id) => {
        const inp = document.createElement("input");
        inp.id = id;
        inp.type = "text";
        inp.className = "settings-input";
        inp.placeholder = "e.g. Release Notes Writer";
        inp.value = draft.title;
        inp.disabled = isRepo;
        inp.addEventListener("input", () => {
          draft.title = inp.value;
          if (!slugTouched && isNew) {
            draft.name = slugifyTitle(inp.value);
            slugInput.value = draft.name;
          }
        });
        return inp;
      });

      let slugInput;
      const slugRow = makeFormField("Slug (filename without .md)", (id) => {
        slugInput = document.createElement("input");
        slugInput.id = id;
        slugInput.type = "text";
        slugInput.className = "settings-input";
        slugInput.placeholder = "e.g. release-notes-writer";
        slugInput.value = draft.name;
        slugInput.disabled = isRepo || isBuiltin;
        slugInput.addEventListener("input", () => {
          slugTouched = true;
          draft.name = slugInput.value.trim();
        });
        return slugInput;
      });
      idCols.appendChild(titleRow);
      idCols.appendChild(slugRow);
      secId.appendChild(idCols);

      secId.appendChild(
        makeFormField("Tagline (short one-liner on cards)", (id) => {
          const inp = document.createElement("input");
          inp.id = id;
          inp.type = "text";
          inp.className = "settings-input";
          inp.placeholder = "e.g. Draft clear changelogs from git commits";
          inp.value = draft.tagline;
          inp.disabled = isRepo;
          inp.addEventListener("input", () => {
            draft.tagline = inp.value;
          });
          return inp;
        })
      );

      secId.appendChild(
        makeFormField(`Description (also read by ${toolName("claude")})`, (id) => {
          const ta = document.createElement("textarea");
          ta.id = id;
          ta.className = "bp-textarea bp-textarea-sm";
          ta.rows = 2;
          ta.placeholder = "What this agent does and when to use it.";
          ta.value = draft.description;
          ta.disabled = isRepo;
          ta.addEventListener("input", () => {
            draft.description = ta.value;
          });
          return ta;
        })
      );
      visualPane.appendChild(secId);

      // 2. Avatar & Personality
      const secAv = makeEditorSection("Avatar & Personality");
      const avKindRow = document.createElement("div");
      avKindRow.className = "bp-avatar-picker-bar";

      const kindSeg = document.createElement("div");
      kindSeg.className = "seg";
      const avDetailHost = document.createElement("div");
      avDetailHost.className = "bp-avatar-detail";

      const renderAvatarDetail = () => {
        avDetailHost.textContent = "";
        if (draft.avatar.kind === "icon") {
          const iconGrid = document.createElement("div");
          iconGrid.className = "bp-icon-grid";
          for (const item of AVATAR_ICON_LIST) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "bp-icon-choice" + (draft.avatar.value === item.name ? " active" : "");
            btn.title = item.label;
            btn.disabled = isRepo;
            btn.appendChild(
              renderAvatar({ kind: "icon", value: item.name, color: draft.avatar.color }, { size: "sm" })
            );
            const lbl = document.createElement("span");
            lbl.textContent = item.label;
            btn.appendChild(lbl);
            btn.addEventListener("click", () => {
              draft.avatar = { ...draft.avatar, kind: "icon", value: item.name };
              refreshAvatarPreview();
              renderAvatarDetail();
            });
            iconGrid.appendChild(btn);
          }
          avDetailHost.appendChild(iconGrid);
        } else if (draft.avatar.kind === "emoji") {
          const emojiWrap = document.createElement("div");
          emojiWrap.className = "bp-emoji-wrap";
          const emojiInp = document.createElement("input");
          emojiInp.type = "text";
          emojiInp.className = "settings-input bp-emoji-input";
          emojiInp.placeholder = "Paste any emoji (e.g. 🧭)";
          emojiInp.value = draft.avatar.value;
          emojiInp.disabled = isRepo;
          emojiInp.addEventListener("input", () => {
            draft.avatar = { ...draft.avatar, kind: "emoji", value: emojiInp.value.trim() || "✨" };
            refreshAvatarPreview();
          });
          emojiWrap.appendChild(emojiInp);

          const presets = document.createElement("div");
          presets.className = "bp-emoji-presets";
          for (const em of AVATAR_EMOJI_PRESETS) {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "bp-emoji-btn" + (draft.avatar.value === em ? " active" : "");
            b.textContent = em;
            b.disabled = isRepo;
            b.addEventListener("click", () => {
              draft.avatar = { ...draft.avatar, kind: "emoji", value: em };
              emojiInp.value = em;
              refreshAvatarPreview();
              renderAvatarDetail();
            });
            presets.appendChild(b);
          }
          emojiWrap.appendChild(presets);
          avDetailHost.appendChild(emojiWrap);
        } else {
          const imgWrap = document.createElement("div");
          imgWrap.className = "form-row";
          const imgInp = document.createElement("input");
          imgInp.type = "text";
          imgInp.className = "settings-input";
          imgInp.placeholder = "https://… or relative image/GIF path (reserved seam)";
          imgInp.value = draft.avatar.value;
          imgInp.disabled = isRepo;
          imgInp.addEventListener("input", () => {
            draft.avatar = { ...draft.avatar, kind: "image", value: imgInp.value.trim() };
            refreshAvatarPreview();
          });
          const help = document.createElement("span");
          help.className = "settings-help";
          help.textContent = "Supports PNG, WebP, SVG, or animated GIF URLs; falls back cleanly to an icon if unreachable.";
          imgWrap.appendChild(imgInp);
          imgWrap.appendChild(help);
          avDetailHost.appendChild(imgWrap);
        }
      };

      const kindBtns = [];
      for (const kd of [
        { key: "icon", label: "Icon" },
        { key: "emoji", label: "Emoji" },
        { key: "image", label: "Image URL" },
      ]) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = kd.label;
        b.disabled = isRepo;
        if (draft.avatar.kind === kd.key) b.classList.add("active");
        b.addEventListener("click", () => {
          const nextVal =
            kd.key === "icon"
              ? AVATAR_ICON_LIST.some((i) => i.name === draft.avatar.value)
                ? draft.avatar.value
                : "spark"
              : kd.key === "emoji"
              ? draft.avatar.kind === "emoji"
                ? draft.avatar.value
                : "✨"
              : draft.avatar.kind === "image"
              ? draft.avatar.value
              : "";
          draft.avatar = { ...draft.avatar, kind: kd.key, value: nextVal };
          kindBtns.forEach((x) => x.btn.classList.toggle("active", x.key === kd.key));
          refreshAvatarPreview();
          renderAvatarDetail();
        });
        kindBtns.push({ key: kd.key, btn: b });
        kindSeg.appendChild(b);
      }

      const colorRow = document.createElement("div");
      colorRow.className = "bp-color-swatches";
      const swatchBtns = [];
      for (const col of AVATAR_COLORS) {
        const sw = document.createElement("button");
        sw.type = "button";
        sw.className = "bp-color-swatch" + (draft.avatar.color === col.name ? " active" : "");
        sw.style.background = col.hex;
        sw.title = col.label;
        sw.setAttribute("aria-label", col.label);
        sw.disabled = isRepo;
        sw.addEventListener("click", () => {
          draft.avatar = { ...draft.avatar, color: col.name };
          swatchBtns.forEach((x) => x.btn.classList.toggle("active", x.name === col.name));
          refreshAvatarPreview();
          renderAvatarDetail();
        });
        swatchBtns.push({ name: col.name, btn: sw });
        colorRow.appendChild(sw);
      }

      avKindRow.appendChild(kindSeg);
      avKindRow.appendChild(colorRow);
      secAv.appendChild(avKindRow);
      secAv.appendChild(avDetailHost);
      renderAvatarDetail();
      visualPane.appendChild(secAv);

      // 3. Harness & Execution Defaults
      const secExec = makeEditorSection("Harness & Execution Defaults");
      const execCols1 = document.createElement("div");
      execCols1.className = "form-cols";

      const toolsHint = document.createElement("div");
      toolsHint.className = "settings-help";
      const TOOLS_HINTS = {
        opencode: (name) =>
          `${name} removes tools by group. List all of Edit, Write, MultiEdit and NotebookEdit or none, and whole MCP servers as mcp__<server>. Read also allows MCP resource reads.`,
        codex: (name) =>
          `${name} needs Read and Bash. List all of Edit, Write, MultiEdit and NotebookEdit, or none to keep the session read-only. List WebSearch and WebFetch together, and whole MCP servers as mcp__<server>. Skill allows your own skills; plugins and apps stay off.`,
        vibe: (name) =>
          `${name} searches through its shell, so Grep, Glob and LS need Bash. List WebSearch and WebFetch together. An MCP server is mcp__<server>, one of its tools mcp__<server>__<tool>. A tool that is not listed is refused when ${name} tries it.`,
      };
      function syncToolsHint() {
        toolsHint.textContent = TOOLS_HINTS[draft.harness]?.(toolName(draft.harness)) || "";
        toolsHint.hidden = !TOOLS_HINTS[draft.harness];
      }
      syncToolsHint();
      const harnessNames = Array.from(
        new Set(["claude", "agy", ...Object.keys(store.harnesses || {}), ...(draft.harness ? [draft.harness] : [])])
      );
      execCols1.appendChild(
        makeFormField("Default Harness", (id) => {
          const sel = document.createElement("select");
          sel.id = id;
          sel.disabled = isRepo;
          addSelectOpt(sel, "", "Any (use workspace default)", draft.harness === "");
          for (const hn of harnessNames) {
            addSelectOpt(sel, hn, toolName(hn), draft.harness === hn);
          }
          sel.addEventListener("change", () => {
            draft.harness = sel.value;
            syncToolsHint();
          });
          return sel;
        })
      );

      execCols1.appendChild(
        makeFormField("Default Model (optional)", (id) => {
          const wrap = document.createElement("div");
          const listId = `${id}-list`;
          const inp = document.createElement("input");
          inp.id = id;
          inp.type = "text";
          inp.className = "settings-input";
          inp.setAttribute("list", listId);
          inp.placeholder = "Leave blank for harness default";
          inp.value = draft.model;
          inp.disabled = isRepo;
          inp.addEventListener("input", () => {
            draft.model = inp.value.trim();
          });
          const dl = document.createElement("datalist");
          dl.id = listId;
          const seenModels = new Set();
          for (const hInfo of Object.values(store.harnesses || {})) {
            const mOpt = (hInfo?.options || []).find((o) => o.name === "model");
            for (const c of mOpt?.choices || []) {
              if (!seenModels.has(c.value)) {
                seenModels.add(c.value);
                const opt = document.createElement("option");
                opt.value = c.value;
                dl.appendChild(opt);
              }
            }
          }
          wrap.appendChild(inp);
          wrap.appendChild(dl);
          return wrap;
        })
      );
      secExec.appendChild(execCols1);

      const execCols2 = document.createElement("div");
      execCols2.className = "form-cols bp-cols-3";
      execCols2.appendChild(
        makeFormField("Effort", (id) => {
          const sel = document.createElement("select");
          sel.id = id;
          sel.disabled = isRepo;
          for (const [v, lbl] of [
            ["", "Any"],
            ["low", "Low"],
            ["medium", "Medium"],
            ["high", "High"],
            ["xhigh", "Extra High"],
            ["max", "Max"],
          ]) {
            addSelectOpt(sel, v, lbl, draft.effort === v);
          }
          sel.addEventListener("change", () => {
            draft.effort = sel.value;
          });
          return sel;
        })
      );
      execCols2.appendChild(
        makeFormField("Mode", (id) => {
          const sel = document.createElement("select");
          sel.id = id;
          sel.disabled = isRepo;
          const ownModes = [
            ["ask", "Ask first", ["codex", "vibe"]],
            ["read-only", "Read-only", ["codex", "vibe"]],
            ["auto-review", "Auto-review", ["codex"]],
          ].flatMap(([v, lbl, owners]) => {
            const here = owners.filter((h) => store.harnesses?.[h]);
            if (here.length === 0 && draft.mode !== v) return [];
            const names = (here.length ? here : ["codex"]).map((h) => toolName(h));
            return [[v, `${lbl} (${names.join(", ")})`]];
          });
          for (const [v, lbl] of [
            ["", "Any"],
            ["default", "Default"],
            ["acceptEdits", "Accept edits"],
            ["auto", "Auto"],
            ["plan", "Plan"],
            ...ownModes,
          ]) {
            addSelectOpt(sel, v, lbl, draft.mode === v);
          }
          sel.addEventListener("change", () => {
            draft.mode = sel.value;
          });
          return sel;
        })
      );
      execCols2.appendChild(
        makeFormField("Output Kind", (id) => {
          const sel = document.createElement("select");
          sel.id = id;
          sel.disabled = isRepo;
          for (const [v, lbl] of [
            ["", "Standard"],
            ["prompt", "Prompt handoff"],
            ["report", "Review report"],
          ]) {
            addSelectOpt(sel, v, lbl, draft.output_kind === v);
          }
          sel.addEventListener("change", () => {
            draft.output_kind = sel.value;
          });
          return sel;
        })
      );
      secExec.appendChild(execCols2);

      const roLabel = document.createElement("label");
      roLabel.className = "settings-check-row";
      const roChk = document.createElement("input");
      roChk.type = "checkbox";
      roChk.checked = draft.read_only;
      roChk.disabled = isRepo;
      roChk.addEventListener("change", () => {
        draft.read_only = roChk.checked;
      });
      const roText = document.createElement("span");
      roText.textContent = "Read-only agent (defaults to plan mode when no mode is specified)";
      roLabel.appendChild(roChk);
      roLabel.appendChild(roText);
      secExec.appendChild(roLabel);
      if (draft.bridge_tools.includes("triage")) {
        const own = document.createElement("div");
        own.className = "settings-help";
        own.textContent = `Has Bridge's triage tools: it can look at your tasks, keep the lists of a triage, and offer you chats. These tools require an unrestricted tool list.`;
        secExec.appendChild(own);
      }

      let toolsInput;
      const toolsRow = document.createElement("div");
      toolsRow.className = "form-row";
      const toolsLbl = document.createElement("label");
      toolsLbl.textContent = "Allowed Tools (Claude tool restriction; leave blank for all)";
      const toolsInline = document.createElement("div");
      toolsInline.className = "form-row-inline";
      toolsInput = document.createElement("input");
      toolsInput.type = "text";
      toolsInput.placeholder = "Read, Grep, Glob, Bash";
      toolsInput.value = draft.tools.join(", ");
      toolsInput.disabled = isRepo;
      toolsInput.addEventListener("input", () => {
        draft.tools = toolsInput.value
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean);
      });
      toolsInline.appendChild(toolsInput);
      if (!isRepo) {
        const btnPresetRo = document.createElement("button");
        btnPresetRo.type = "button";
        btnPresetRo.className = "btn";
        btnPresetRo.textContent = "Read-only set";
        btnPresetRo.addEventListener("click", () => {
          draft.tools = ["Read", "Grep", "Glob", "Bash"];
          toolsInput.value = draft.tools.join(", ");
        });
        toolsInline.appendChild(btnPresetRo);
      }
      toolsRow.appendChild(toolsLbl);
      toolsRow.appendChild(toolsInline);
      toolsRow.appendChild(toolsHint);
      secExec.appendChild(toolsRow);
      visualPane.appendChild(secExec);

      // 4. Input parameters builder
      const secInputs = makeEditorSection("Launch Inputs (Optional)");
      const inputsListEl = document.createElement("div");
      inputsListEl.className = "bp-inputs-builder";
      const starterChipsHost = document.createElement("div");
      starterChipsHost.className = "bp-var-chips";
      let starterTa;

      const renderStarterChips = () => {
        starterChipsHost.textContent = "";
        const valid = draft.inputs.filter((i) => i.name && INPUT_NAME_RE.test(i.name));
        if (valid.length === 0) return;
        const lbl = document.createElement("span");
        lbl.className = "bp-var-chips-label";
        lbl.textContent = "Insert variable:";
        starterChipsHost.appendChild(lbl);
        for (const inp of valid) {
          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = "bp-var-chip";
          chip.textContent = `{{${inp.name}}}`;
          chip.disabled = isRepo;
          chip.addEventListener("click", () => {
            if (!starterTa) return;
            const token = `{{${inp.name}}}`;
            const start = starterTa.selectionStart ?? starterTa.value.length;
            const end = starterTa.selectionEnd ?? starterTa.value.length;
            starterTa.value =
              starterTa.value.slice(0, start) + token + starterTa.value.slice(end);
            draft.starter_prompt = starterTa.value;
            starterTa.focus();
            starterTa.selectionStart = starterTa.selectionEnd = start + token.length;
          });
          starterChipsHost.appendChild(chip);
        }
      };

      const renderInputsBuilder = () => {
        inputsListEl.textContent = "";
        if (draft.inputs.length === 0) {
          const none = document.createElement("div");
          none.className = "settings-ext-empty";
          none.textContent = "No launch inputs declared. Add inputs to prompt the user for parameters before launching.";
          inputsListEl.appendChild(none);
        } else {
          draft.inputs.forEach((inp, idx) => {
            const box = document.createElement("div");
            box.className = "bp-input-item";

            const row1 = document.createElement("div");
            row1.className = "bp-input-item-row";

            const nameInp = document.createElement("input");
            nameInp.type = "text";
            nameInp.className = "settings-input";
            nameInp.placeholder = "var_name";
            nameInp.value = inp.name;
            nameInp.disabled = isRepo;
            nameInp.addEventListener("input", () => {
              inp.name = nameInp.value.trim();
              renderStarterChips();
            });

            const lblInp = document.createElement("input");
            lblInp.type = "text";
            lblInp.className = "settings-input";
            lblInp.placeholder = "Friendly label";
            lblInp.value = inp.label;
            lblInp.disabled = isRepo;
            lblInp.addEventListener("input", () => {
              inp.label = lblInp.value;
            });

            const typeSel = document.createElement("select");
            typeSel.disabled = isRepo;
            for (const [tv, tl] of [
              ["text", "Text"],
              ["textarea", "Textarea"],
              ["select", "Select"],
            ]) {
              addSelectOpt(typeSel, tv, tl, inp.type === tv);
            }
            typeSel.addEventListener("change", () => {
              inp.type = typeSel.value;
              renderInputsBuilder();
            });

            const reqLbl = document.createElement("label");
            reqLbl.className = "bp-inline-check";
            const reqChk = document.createElement("input");
            reqChk.type = "checkbox";
            reqChk.checked = Boolean(inp.required);
            reqChk.disabled = isRepo;
            reqChk.addEventListener("change", () => {
              inp.required = reqChk.checked;
            });
            const reqSpan = document.createElement("span");
            reqSpan.textContent = "Req";
            reqLbl.appendChild(reqChk);
            reqLbl.appendChild(reqSpan);

            row1.appendChild(nameInp);
            row1.appendChild(lblInp);
            row1.appendChild(typeSel);
            row1.appendChild(reqLbl);

            if (!isRepo) {
              const rm = document.createElement("button");
              rm.type = "button";
              rm.className = "btn btn-ghost";
              rm.textContent = "×";
              rm.title = "Remove input";
              rm.addEventListener("click", () => {
                draft.inputs.splice(idx, 1);
                renderInputsBuilder();
                renderStarterChips();
              });
              row1.appendChild(rm);
            }
            box.appendChild(row1);

            const row2 = document.createElement("div");
            row2.className = "form-cols";

            const defInp = document.createElement("input");
            defInp.type = "text";
            defInp.className = "settings-input";
            defInp.placeholder = "Default value (optional)";
            defInp.value = inp.default || "";
            defInp.disabled = isRepo;
            defInp.addEventListener("input", () => {
              inp.default = defInp.value;
            });

            const phInp = document.createElement("input");
            phInp.type = "text";
            phInp.className = "settings-input";
            phInp.placeholder = "Placeholder hint (optional)";
            phInp.value = inp.placeholder || "";
            phInp.disabled = isRepo;
            phInp.addEventListener("input", () => {
              inp.placeholder = phInp.value;
            });

            row2.appendChild(defInp);
            row2.appendChild(phInp);
            box.appendChild(row2);

            if (inp.type === "select") {
              const chInp = document.createElement("input");
              chInp.type = "text";
              chInp.className = "settings-input";
              chInp.placeholder = "Choices (comma-separated, e.g. quick, standard, strict)";
              chInp.value = (inp.choices || []).join(", ");
              chInp.disabled = isRepo;
              chInp.addEventListener("input", () => {
                inp.choices = chInp.value
                  .split(",")
                  .map((c) => c.trim())
                  .filter(Boolean);
              });
              box.appendChild(chInp);
            }
            inputsListEl.appendChild(box);
          });
        }
        renderStarterChips();
      };

      secInputs.appendChild(inputsListEl);
      if (!isRepo) {
        const btnAddInp = document.createElement("button");
        btnAddInp.type = "button";
        btnAddInp.className = "btn";
        btnAddInp.textContent = "+ Add input";
        btnAddInp.style.alignSelf = "flex-start";
        btnAddInp.addEventListener("click", () => {
          draft.inputs.push({
            name: `param_${draft.inputs.length + 1}`,
            label: "",
            type: "text",
            required: false,
            default: "",
            placeholder: "",
            choices: [],
          });
          renderInputsBuilder();
        });
        secInputs.appendChild(btnAddInp);
      }
      visualPane.appendChild(secInputs);

      // 5. Starter prompt
      const secStarter = makeEditorSection("Starter Prompt (Optional)");
      secStarter.appendChild(starterChipsHost);
      starterTa = document.createElement("textarea");
      starterTa.className = "bp-textarea";
      starterTa.rows = 3;
      starterTa.placeholder =
        "Sent automatically on launch (supports {{input_name}}). Leave blank to open directly in the chat composer.";
      starterTa.value = draft.starter_prompt;
      starterTa.disabled = isRepo;
      starterTa.addEventListener("input", () => {
        draft.starter_prompt = starterTa.value;
      });
      secStarter.appendChild(starterTa);
      visualPane.appendChild(secStarter);

      renderInputsBuilder();

      // 6. Instructions (Markdown system prompt body)
      const secInstr = makeEditorSection("Instructions (Appended System Prompt)");
      const instrTa = document.createElement("textarea");
      instrTa.className = "bp-textarea bp-textarea-lg";
      instrTa.rows = 9;
      instrTa.placeholder =
        `Markdown instructions injected natively as the agent's appended system prompt on both ${toolName("claude")} and ${toolName("agy")}.`;
      instrTa.value = draft.instructions;
      instrTa.disabled = isRepo;
      instrTa.addEventListener("input", () => {
        draft.instructions = instrTa.value;
      });
      secInstr.appendChild(instrTa);
      visualPane.appendChild(secInstr);
    }

    function switchTab(nextTab) {
      if (nextTab === activeTab) return;
      setError("");
      if (nextTab === "raw") {
        if (!isRepo) {
          rawBuffer = serializeBlueprintToMd(draft);
          rawTextarea.value = rawBuffer;
        }
        updateRawStatus();
        activeTab = "raw";
      } else {
        if (!isRepo) {
          try {
            const parsed = parseBlueprintMdClient(rawTextarea.value);
            draft = { ...draft, ...parsed };
          } catch (err) {
            setError(`Fix raw .md before switching to Visual: ${err.message}`);
            return;
          }
        }
        renderVisualForm();
        activeTab = "visual";
      }
      btnTabVisual.classList.toggle("active", activeTab === "visual");
      btnTabRaw.classList.toggle("active", activeTab === "raw");
      visualPane.hidden = activeTab !== "visual";
      rawPane.hidden = activeTab !== "raw";
    }

    btnTabVisual.addEventListener("click", () => switchTab("visual"));
    btnTabRaw.addEventListener("click", () => switchTab("raw"));

    // Footer actions
    const footer = document.createElement("div");
    footer.className = "modal-actions";

    if (isRepo) {
      const btnCopyLib = document.createElement("button");
      btnCopyLib.type = "button";
      btnCopyLib.className = "btn btn-primary modal-actions-left";
      btnCopyLib.textContent = "Copy to my library";
      btnCopyLib.addEventListener("click", async () => {
        setError("");
        const existingLibNames = (store.blueprints || [])
          .filter((b) => b.source === "library")
          .map((b) => b.name);
        let targetName = draft.name;
        if (existingLibNames.includes(targetName)) {
          targetName = makeCopySlug(targetName, existingLibNames);
        }
        btnCopyLib.disabled = true;
        try {
          const payload = { ...draft, name: targetName };
          await actions.saveBlueprint({ blueprint: payload, overwrite: false });
          closeEditorModal();
          showToast(`Copied "${targetName}" to your global library`);
        } catch (err) {
          setError(err?.message || "Could not copy blueprint.");
        } finally {
          btnCopyLib.disabled = false;
        }
      });
      footer.appendChild(btnCopyLib);
    } else if (!isNew && initialBp.source === "library") {
      const btnDel = document.createElement("button");
      btnDel.type = "button";
      btnDel.className = "btn btn-danger modal-actions-left";
      btnDel.textContent = initialBp.overrides_builtin ? "Reset to built-in" : "Delete";
      btnDel.addEventListener("click", async () => {
        const promptMsg = initialBp.overrides_builtin
          ? `Reset "${initialBp.display_title || initialBp.name}" back to the built-in version? Your custom override will be removed.`
          : `Delete "${initialBp.display_title || initialBp.name}" from your global library?`;
        if (!window.confirm(promptMsg)) return;
        btnDel.disabled = true;
        try {
          await actions.deleteBlueprint(initialBp.name);
          closeEditorModal();
          showToast(
            initialBp.overrides_builtin
              ? `Reset "${initialBp.name}" to built-in`
              : `Deleted "${initialBp.name}"`
          );
        } catch (err) {
          setError(err?.message || "Delete failed.");
        } finally {
          btnDel.disabled = false;
        }
      });
      footer.appendChild(btnDel);
    }

    const btnCancel = document.createElement("button");
    btnCancel.type = "button";
    btnCancel.className = "btn";
    btnCancel.textContent = isRepo ? "Close" : "Cancel";
    btnCancel.addEventListener("click", closeEditorModal);
    footer.appendChild(btnCancel);

    if (!isRepo) {
      const btnSave = document.createElement("button");
      btnSave.type = "button";
      btnSave.className = "btn btn-primary";
      btnSave.textContent = isBuiltin ? "Save customization" : "Save to library";
      btnSave.addEventListener("click", async () => {
        setError("");
        btnSave.disabled = true;
        try {
          if (activeTab === "raw") {
            await actions.saveBlueprint({ raw_md: rawTextarea.value, overwrite: !isNew });
          } else {
            if (!draft.name || !SLUG_RE.test(draft.name)) {
              setError("Enter a valid slug (lowercase letters, digits, '-' or '_').");
              btnSave.disabled = false;
              return;
            }
            for (const inp of draft.inputs) {
              if (!inp.name || !INPUT_NAME_RE.test(inp.name)) {
                setError(`Invalid input variable name "${inp.name}".`);
                btnSave.disabled = false;
                return;
              }
            }
            await actions.saveBlueprint({ blueprint: draft, overwrite: !isNew });
          }
          closeEditorModal();
          showToast(`Saved blueprint "${draft.name || "blueprint"}"`);
        } catch (err) {
          setError(err?.message || "Could not save blueprint.");
        } finally {
          btnSave.disabled = false;
        }
      });
      footer.appendChild(btnSave);
    }

    modal.appendChild(footer);
    editorBackdrop.appendChild(modal);
    renderVisualForm();
    editorBackdrop.hidden = false;
  }

  // -------------------------------------------------------------------------
  // Blueprint Import Modal (File Picker / Drop / Paste .md + Conflict flow)
  // -------------------------------------------------------------------------

  function closeImportModal() {
    if (!importBackdrop) return;
    importBackdrop.hidden = true;
    importBackdrop.textContent = "";
  }

  async function handleDroppedOrPickedFiles(items) {
    if (!items || items.length === 0) return;
    const valid = [];
    for (const it of items) {
      if (it.error) {
        showToast(`${it.filename}: ${it.error}`, "error");
      } else if (typeof it.content === "string") {
        valid.push(it);
      }
    }
    if (valid.length === 0) return;
    if (valid.length === 1) {
      openImportModal({
        initialTab: "paste",
        rawMd: valid[0].content,
        filename: valid[0].filename,
      });
      return;
    }

    let importedCount = 0;
    const conflicts = [];
    const errors = [];
    for (const item of valid) {
      try {
        await actions.importBlueprint({
          raw_md: item.content,
          filename: item.filename,
          overwrite: false,
        });
        importedCount++;
      } catch (err) {
        const msg = err?.message || "Import failed";
        if (msg.toLowerCase().includes("already exists")) {
          conflicts.push(item);
        } else {
          errors.push(`${item.filename}: ${msg}`);
        }
      }
    }
    if (importedCount > 0) {
      showToast(`Imported ${importedCount} ${importedCount === 1 ? "blueprint" : "blueprints"}`);
    }
    for (const e of errors) showToast(e, "error");
    if (conflicts.length > 0) {
      openImportModal({
        initialTab: "paste",
        rawMd: conflicts[0].content,
        filename: conflicts[0].filename,
        conflictMessage: `A blueprint from "${conflicts[0].filename}" already exists in your library.`,
      });
    }
  }

  function openImportModal({
    initialTab = "file",
    rawMd = "",
    filename = "",
    conflictMessage = "",
  } = {}) {
    if (!importBackdrop) return;
    let tab = initialTab;
    let currentFilename = filename;
    let currentRaw = rawMd;

    importBackdrop.textContent = "";
    const modal = document.createElement("div");
    modal.className = "modal modal-wide";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");

    const head = document.createElement("div");
    head.className = "modal-head";
    const h3 = document.createElement("h3");
    h3.textContent = "Import Blueprint (.md)";
    const btnClose = document.createElement("button");
    btnClose.type = "button";
    btnClose.className = "btn btn-ghost";
    btnClose.textContent = "×";
    btnClose.setAttribute("aria-label", "Close");
    btnClose.addEventListener("click", closeImportModal);
    head.appendChild(h3);
    head.appendChild(btnClose);
    modal.appendChild(head);

    const seg = document.createElement("div");
    seg.className = "seg";
    const btnFileTab = document.createElement("button");
    btnFileTab.type = "button";
    btnFileTab.textContent = "Choose / Drop File";
    const btnPasteTab = document.createElement("button");
    btnPasteTab.type = "button";
    btnPasteTab.textContent = "Paste .md (Slack / Email)";
    seg.appendChild(btnFileTab);
    seg.appendChild(btnPasteTab);
    modal.appendChild(seg);

    const filePane = document.createElement("div");
    filePane.className = "bp-import-file-pane";
    const dropBox = document.createElement("div");
    dropBox.className = "bp-import-dropzone";
    const dropLabel = document.createElement("p");
    dropLabel.textContent = "Drop a .md blueprint file here, or pick one from disk.";
    const btnPick = document.createElement("button");
    btnPick.type = "button";
    btnPick.className = "btn btn-primary";
    btnPick.textContent = "Choose .md file(s)…";
    btnPick.addEventListener("click", async () => {
      const picked = await pickMarkdownFiles();
      if (!picked || picked.length === 0) return;
      if (picked.length === 1 && !picked[0].error) {
        currentFilename = picked[0].filename || "";
        currentRaw = picked[0].content || "";
        fnInput.value = currentFilename;
        pasteTa.value = currentRaw;
        setTab("paste");
        renderPreview();
      } else {
        closeImportModal();
        await handleDroppedOrPickedFiles(picked);
      }
    });
    dropBox.appendChild(dropLabel);
    dropBox.appendChild(btnPick);
    dropBox.addEventListener("dragover", (e) => {
      e.preventDefault();
      dropBox.classList.add("drag-over");
    });
    dropBox.addEventListener("dragleave", () => dropBox.classList.remove("drag-over"));
    dropBox.addEventListener("drop", async (e) => {
      e.preventDefault();
      dropBox.classList.remove("drag-over");
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length === 0) return;
      if (files.length === 1) {
        currentFilename = files[0].name;
        currentRaw = await files[0].text();
        fnInput.value = currentFilename;
        pasteTa.value = currentRaw;
        setTab("paste");
        renderPreview();
      } else {
        const items = [];
        for (const f of files) items.push({ filename: f.name, content: await f.text() });
        closeImportModal();
        await handleDroppedOrPickedFiles(items);
      }
    });
    filePane.appendChild(dropBox);
    modal.appendChild(filePane);

    const pastePane = document.createElement("div");
    pastePane.className = "form-grid";

    const fnRow = document.createElement("div");
    fnRow.className = "form-row";
    const fnLbl = document.createElement("label");
    fnLbl.textContent = "Filename hint (optional, used if frontmatter omits 'name')";
    const fnInput = document.createElement("input");
    fnInput.type = "text";
    fnInput.className = "settings-input";
    fnInput.placeholder = "e.g. qa-reviewer.md";
    fnInput.value = currentFilename;
    fnInput.addEventListener("input", () => {
      currentFilename = fnInput.value.trim();
      renderPreview();
    });
    fnRow.appendChild(fnLbl);
    fnRow.appendChild(fnInput);

    const pasteRow = document.createElement("div");
    pasteRow.className = "form-row";
    const pasteLbl = document.createElement("label");
    pasteLbl.textContent = "Blueprint Markdown (.md)";
    const pasteTa = document.createElement("textarea");
    pasteTa.className = "bp-raw-textarea bp-import-ta";
    pasteTa.spellcheck = false;
    pasteTa.placeholder = "---\nname: my-agent\ndescription: What this agent does\n---\n\nAgent instructions here...";
    pasteTa.value = currentRaw;
    pasteTa.addEventListener("input", () => {
      currentRaw = pasteTa.value;
      conflictBox.hidden = true;
      setError("");
      renderPreview();
    });
    pasteRow.appendChild(pasteLbl);
    pasteRow.appendChild(pasteTa);

    const previewBox = document.createElement("div");
    previewBox.className = "bp-import-preview";
    pastePane.appendChild(fnRow);
    pastePane.appendChild(pasteRow);
    pastePane.appendChild(previewBox);
    modal.appendChild(pastePane);

    const conflictBox = document.createElement("div");
    conflictBox.className = "bp-conflict-box";
    conflictBox.hidden = !conflictMessage;
    const conflictText = document.createElement("div");
    conflictText.className = "bp-conflict-text";
    conflictText.textContent = conflictMessage;
    const conflictBtns = document.createElement("div");
    conflictBtns.className = "bp-conflict-actions";
    const btnOverwrite = document.createElement("button");
    btnOverwrite.type = "button";
    btnOverwrite.className = "btn btn-danger";
    btnOverwrite.textContent = "Overwrite existing";
    const btnSaveCopy = document.createElement("button");
    btnSaveCopy.type = "button";
    btnSaveCopy.className = "btn btn-primary";
    btnSaveCopy.textContent = "Save as copy";
    conflictBtns.appendChild(btnOverwrite);
    conflictBtns.appendChild(btnSaveCopy);
    conflictBox.appendChild(conflictText);
    conflictBox.appendChild(conflictBtns);
    modal.appendChild(conflictBox);

    const errorEl = document.createElement("div");
    errorEl.className = "modal-error";
    errorEl.hidden = true;
    modal.appendChild(errorEl);

    function setError(msg) {
      errorEl.hidden = !msg;
      errorEl.textContent = msg || "";
    }

    let lastParsed = null;
    function renderPreview() {
      previewBox.textContent = "";
      lastParsed = null;
      if (!currentRaw.trim()) {
        previewBox.hidden = true;
        return;
      }
      previewBox.hidden = false;
      try {
        const parsed = parseBlueprintMdClient(currentRaw, currentFilename);
        lastParsed = parsed;
        previewBox.className = "bp-import-preview valid";
        const row = document.createElement("div");
        row.className = "bp-import-preview-row";
        row.appendChild(renderAvatar(parsed.avatar, { size: "sm" }));
        const info = document.createElement("div");
        const t = document.createElement("strong");
        t.textContent = `${parsed.display_title} (${parsed.name}.md)`;
        const d = document.createElement("div");
        d.className = "settings-help";
        d.textContent = parsed.description || "Ready to import into your global library.";
        info.appendChild(t);
        info.appendChild(d);
        row.appendChild(info);
        previewBox.appendChild(row);
      } catch (err) {
        previewBox.className = "bp-import-preview invalid";
        previewBox.textContent = err.message;
      }
    }

    function setTab(next) {
      tab = next;
      btnFileTab.classList.toggle("active", tab === "file");
      btnPasteTab.classList.toggle("active", tab === "paste");
      filePane.hidden = tab !== "file";
      pastePane.hidden = tab !== "paste";
      if (tab === "paste") renderPreview();
    }
    btnFileTab.addEventListener("click", () => setTab("file"));
    btnPasteTab.addEventListener("click", () => setTab("paste"));

    async function runImport(overwrite) {
      setError("");
      if (!currentRaw.trim()) {
        setError("Paste or choose a .md blueprint first.");
        return;
      }
      btnDoImport.disabled = true;
      btnOverwrite.disabled = true;
      btnSaveCopy.disabled = true;
      try {
        const res = await actions.importBlueprint({
          raw_md: currentRaw,
          filename: currentFilename || undefined,
          overwrite,
        });
        closeImportModal();
        showToast(`Imported "${res.blueprint?.display_title || res.blueprint?.name}"`);
      } catch (err) {
        const msg = err?.message || "Import failed.";
        if (!overwrite && msg.toLowerCase().includes("already exists")) {
          conflictText.textContent = msg;
          conflictBox.hidden = false;
          const existing = (store.blueprints || [])
            .filter((b) => b.source === "library")
            .map((b) => b.name);
          const copySlug = makeCopySlug(lastParsed?.name || currentFilename || "blueprint", existing);
          btnSaveCopy.textContent = `Save as "${copySlug}"`;
        } else {
          setError(msg);
        }
      } finally {
        btnDoImport.disabled = false;
        btnOverwrite.disabled = false;
        btnSaveCopy.disabled = false;
      }
    }

    btnOverwrite.addEventListener("click", () => runImport(true));
    btnSaveCopy.addEventListener("click", async () => {
      setError("");
      try {
        const parsed = lastParsed || parseBlueprintMdClient(currentRaw, currentFilename);
        const existing = (store.blueprints || [])
          .filter((b) => b.source === "library")
          .map((b) => b.name);
        const copySlug = makeCopySlug(parsed.name, existing);
        const copyPayload = { ...parsed, name: copySlug };
        await actions.saveBlueprint({ blueprint: copyPayload, overwrite: false });
        closeImportModal();
        showToast(`Imported as "${copySlug}"`);
      } catch (err) {
        setError(err?.message || "Could not save copy.");
      }
    });

    const footer = document.createElement("div");
    footer.className = "modal-actions";
    const btnCancel = document.createElement("button");
    btnCancel.type = "button";
    btnCancel.className = "btn";
    btnCancel.textContent = "Cancel";
    btnCancel.addEventListener("click", closeImportModal);
    const btnDoImport = document.createElement("button");
    btnDoImport.type = "button";
    btnDoImport.className = "btn btn-primary";
    btnDoImport.textContent = "Import to library";
    btnDoImport.addEventListener("click", () => runImport(false));
    footer.appendChild(btnCancel);
    footer.appendChild(btnDoImport);
    modal.appendChild(footer);

    importBackdrop.appendChild(modal);
    setTab(tab);
    importBackdrop.hidden = false;
  }

  // -------------------------------------------------------------------------
  // Quick Blueprint Picker (for live pane header "Run agent…" & folder menu)
  // -------------------------------------------------------------------------

  let activePickerEl = null;

  function closeQuickPicker() {
    if (activePickerEl) {
      activePickerEl.remove();
      activePickerEl = null;
    }
  }

  function openQuickPicker(context = {}) {
    closeQuickPicker();
    const targetFolder = String(context.folder || "").trim();

    const pop = document.createElement("div");
    pop.className = "bp-quick-picker";
    pop.setAttribute("role", "dialog");
    pop.setAttribute("aria-label", "Choose an agent blueprint");

    const head = document.createElement("div");
    head.className = "bp-picker-head";
    const headTitle = document.createElement("span");
    headTitle.className = "bp-picker-title";
    headTitle.textContent = targetFolder
      ? `Run agent in ${folderName(targetFolder)}`
      : "Run agent blueprint";
    const headClose = document.createElement("button");
    headClose.type = "button";
    headClose.className = "btn btn-ghost bp-picker-close";
    headClose.textContent = "×";
    headClose.setAttribute("aria-label", "Close picker");
    headClose.addEventListener("click", closeQuickPicker);
    head.appendChild(headTitle);
    head.appendChild(headClose);
    pop.appendChild(head);

    const searchWrap = document.createElement("div");
    searchWrap.className = "bp-picker-search-wrap";
    const searchInput = document.createElement("input");
    searchInput.type = "search";
    searchInput.className = "bp-picker-search";
    searchInput.placeholder = "Filter agents…";
    searchInput.setAttribute("aria-label", "Filter agent blueprints");
    searchWrap.appendChild(searchInput);
    pop.appendChild(searchWrap);

    const listEl = document.createElement("div");
    listEl.className = "bp-picker-list";
    pop.appendChild(listEl);

    const foot = document.createElement("div");
    foot.className = "bp-picker-foot";
    const btnLib = document.createElement("button");
    btnLib.type = "button";
    btnLib.className = "btn btn-ghost bp-picker-lib-btn";
    btnLib.textContent = "Open Blueprints Library…";
    btnLib.addEventListener("click", () => {
      closeQuickPicker();
      if (targetFolder) selectedFolder = targetFolder;
      setView("blueprints");
      refresh(targetFolder || undefined);
    });
    foot.appendChild(btnLib);
    pop.appendChild(foot);

    function renderPickerItems() {
      const q = searchInput.value.trim();
      const filtered = filterBlueprints(store.blueprints, { query: q, source: "all" });
      listEl.textContent = "";
      if (filtered.length === 0) {
        const empty = document.createElement("div");
        empty.className = "bp-picker-empty";
        empty.textContent = q
          ? `No blueprints matching "${q}".`
          : "No blueprints available yet.";
        listEl.appendChild(empty);
        return;
      }

      for (const bp of filtered) {
        const item = document.createElement("button");
        item.type = "button";
        item.className = "bp-picker-item";

        item.appendChild(renderAvatar(bp.avatar, { size: "sm" }));

        const info = document.createElement("div");
        info.className = "bp-picker-item-info";
        const topRow = document.createElement("div");
        topRow.className = "bp-picker-item-top";
        const nameEl = document.createElement("span");
        nameEl.className = "bp-picker-item-name";
        nameEl.textContent = bp.display_title || bp.name;
        topRow.appendChild(nameEl);

        const badge = sourceBadgeInfo(bp);
        const badgeEl = document.createElement("span");
        badgeEl.className = `bp-source-badge ${badge.cls}`;
        badgeEl.textContent = badge.label;
        topRow.appendChild(badgeEl);
        info.appendChild(topRow);

        if (bp.tagline || bp.description) {
          const sub = document.createElement("div");
          sub.className = "bp-picker-item-sub";
          sub.textContent = bp.tagline || bp.description;
          info.appendChild(sub);
        }
        item.appendChild(info);

        item.addEventListener("click", () => {
          closeQuickPicker();
          openLaunchModal(bp, {
            folder: targetFolder,
            parentSessionId: context.parentSessionId || null,
            targetPaneIndex: context.targetPaneIndex,
            placement: context.placement,
          });
        });

        listEl.appendChild(item);
      }
    }

    searchInput.addEventListener("input", renderPickerItems);
    renderPickerItems();

    document.body.appendChild(pop);
    activePickerEl = pop;

    // Position near anchorEl (clamped inside viewport) or centered nicely near top
    const popRect = pop.getBoundingClientRect();
    if (context.anchorEl && typeof context.anchorEl.getBoundingClientRect === "function") {
      const aRect = context.anchorEl.getBoundingClientRect();
      const left = Math.min(
        window.innerWidth - popRect.width - 12,
        Math.max(12, aRect.right - popRect.width)
      );
      const below = aRect.bottom + 6;
      const top =
        below + popRect.height <= window.innerHeight - 12
          ? below
          : Math.max(12, aRect.top - popRect.height - 6);
      pop.style.left = `${left}px`;
      pop.style.top = `${top}px`;
    } else {
      const left = Math.max(12, Math.round((window.innerWidth - popRect.width) / 2));
      const top = Math.max(18, Math.round(window.innerHeight * 0.16));
      pop.style.left = `${left}px`;
      pop.style.top = `${top}px`;
    }

    requestAnimationFrame(() => {
      if (searchInput.isConnected) searchInput.focus();
    });

    // Ensure Repo agents for this folder are loaded if folder changed
    if (
      targetFolder &&
      normalizeFolderKey(targetFolder) !== normalizeFolderKey(store.blueprintFolder) &&
      actions?.loadBlueprints
    ) {
      actions
        .loadBlueprints(targetFolder)
        .then(() => {
          if (activePickerEl === pop && pop.isConnected) {
            renderPickerItems();
          }
        })
        .catch(() => {});
    }
  }

  document.addEventListener("mousedown", (e) => {
    if (!activePickerEl) return;
    if (activePickerEl.contains(e.target)) return;
    if (e.target.closest && e.target.closest(".pane-run-agent-btn")) return;
    closeQuickPicker();
  });

  // -------------------------------------------------------------------------
  // Launch Blueprint Sheet (used by Library Launch, Drag-drop & Run agent…)
  // -------------------------------------------------------------------------

  function closeLaunchModal() {
    if (!launchBackdrop) return;
    launchBackdrop.hidden = true;
    launchBackdrop.textContent = "";
  }

  /** `context.options` go before what the agent asks for, and `context.onLaunched` hears what was chosen. */
  async function openLaunchModal(bp, context = {}) {
    if (!launchBackdrop) return;
    closeQuickPicker();
    launchBackdrop.textContent = "";

    const modal = document.createElement("div");
    modal.className = "modal modal-wide";
    modal.setAttribute("role", "dialog");
    modal.setAttribute("aria-modal", "true");

    const head = document.createElement("div");
    head.className = "modal-head bp-editor-head";
    const headLeft = document.createElement("div");
    headLeft.className = "bp-editor-head-left";
    headLeft.appendChild(renderAvatar(bp.avatar, { size: "md" }));
    const headTitles = document.createElement("div");
    const h3 = document.createElement("h3");
    h3.textContent = `Launch ${bp.display_title || bp.name}`;
    headTitles.appendChild(h3);
    if (bp.tagline) {
      const sub = document.createElement("div");
      sub.className = "settings-help";
      sub.textContent = bp.tagline;
      headTitles.appendChild(sub);
    }
    headLeft.appendChild(headTitles);
    const btnClose = document.createElement("button");
    btnClose.type = "button";
    btnClose.className = "btn btn-ghost";
    btnClose.textContent = "×";
    btnClose.setAttribute("aria-label", "Close");
    btnClose.addEventListener("click", closeLaunchModal);
    head.appendChild(headLeft);
    head.appendChild(btnClose);
    modal.appendChild(head);

    const grid = document.createElement("div");
    grid.className = "form-grid";

    if (context.parentSessionId) {
      const parentSummary = store.sessions.get(context.parentSessionId);
      const parentLabel =
        parentSummary?.title ||
        (parentSummary?.folder ? folderName(parentSummary.folder) : context.parentSessionId);
      const linkPill = document.createElement("div");
      linkPill.className = "bp-launch-parent-pill";
      linkPill.textContent = `Fresh session · linked to ${parentLabel}`;
      grid.appendChild(linkPill);
    }

    // Target folder
    const folderRow = document.createElement("div");
    folderRow.className = "form-row";
    const fLbl = document.createElement("label");
    fLbl.textContent = "Target Folder";
    const fInline = document.createElement("div");
    fInline.className = "form-row-inline";
    const fInput = document.createElement("input");
    fInput.type = "text";
    fInput.placeholder = EXAMPLE_FOLDER;
    fInput.value = context.folder || resolveEffectiveFolder() || store.lastFolder || "";
    const fBrowse = document.createElement("button");
    fBrowse.type = "button";
    fBrowse.className = "btn";
    fBrowse.textContent = "Browse…";
    fBrowse.addEventListener("click", async () => {
      const picked = await pickFolderNative();
      if (picked) fInput.value = picked;
    });
    fInline.appendChild(fInput);
    fInline.appendChild(fBrowse);
    folderRow.appendChild(fLbl);
    folderRow.appendChild(fInline);
    grid.appendChild(folderRow);

    // Harness selector
    const availableHarnesses = Object.keys(store.harnesses || {});
    let chosenHarness =
      (context.harness && store.harnesses[context.harness] ? context.harness : "") ||
      (bp.harness && store.harnesses[bp.harness] ? bp.harness : "") ||
      (store.defaultHarness && store.harnesses[store.defaultHarness] ? store.defaultHarness : "") ||
      availableHarnesses[0] ||
      "";

    const hRow = document.createElement("div");
    hRow.className = "form-row";
    const hLbl = document.createElement("label");
    hLbl.textContent = "Harness";
    const hSel = document.createElement("select");
    for (const hn of availableHarnesses) {
      addSelectOpt(hSel, hn, hn, hn === chosenHarness);
    }
    hRow.appendChild(hLbl);
    hRow.appendChild(hSel);
    grid.appendChild(hRow);

    // Dynamic options (Model / Effort / Mode) pre-filled from blueprint defaults
    const optsHost = document.createElement("div");
    optsHost.className = "form-cols bp-cols-3";
    grid.appendChild(optsHost);

    const currentOptions = {};
    const wanted = Object.fromEntries(Object.entries(context.options || {}).filter(([, value]) => value));
    const applyBlueprintOptDefaults = (hName) => {
      const defaults = computeBlueprintLaunchDefaults(context.harness && context.harness !== hName ? bp : { ...bp, ...wanted }, hName);
      for (const k of Object.keys(currentOptions)) delete currentOptions[k];
      Object.assign(currentOptions, defaults);
    };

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
            makeFormField(label, (id) => {
              const s = document.createElement("select");
              s.id = id;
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
          makeFormField(opt.label || opt.name, (id) => {
            const sel = document.createElement("select");
            sel.id = id;
            const curVal = currentOptions[opt.name] ?? opt.value ?? "";
            for (const c of choices) {
              addSelectOpt(sel, c.value, c.label || c.value, String(c.value) === String(curVal));
            }
            if (choices.length > 0 && !choices.some((c) => String(c.value) === String(curVal))) {
              currentOptions[opt.name] = String(choices[0].value);
            }
            sel.addEventListener("change", () => {
              currentOptions[opt.name] = sel.value;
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
            if (chosenHarness === hName && launchBackdrop && !launchBackdrop.hidden) {
              applyBlueprintOptDefaults(hName);
              renderHarnessOpts();
            }
          }
        })
        .catch(() => {});
    };

    if (chosenHarness) {
      applyBlueprintOptDefaults(chosenHarness);
      renderHarnessOpts();
      maybeProbeHarness(chosenHarness);
    }

    hSel.addEventListener("change", () => {
      chosenHarness = hSel.value;
      applyBlueprintOptDefaults(chosenHarness);
      renderHarnessOpts();
      maybeProbeHarness(chosenHarness);
    });

    // Declared blueprint inputs
    const inputValues = {};
    const inputEls = new Map();
    if (Array.isArray(bp.inputs) && bp.inputs.length > 0) {
      const inpSec = makeEditorSection("Blueprint Inputs");
      for (const inp of bp.inputs) {
        inputValues[inp.name] = inp.default || "";
        const labelTxt = `${inp.label || inp.name}${inp.required ? " *" : ""}`;
        inpSec.appendChild(
          makeFormField(labelTxt, (id) => {
            if (inp.type === "textarea") {
              const ta = document.createElement("textarea");
              ta.id = id;
              ta.className = "bp-textarea bp-textarea-sm";
              ta.rows = 3;
              ta.placeholder = inp.placeholder || "";
              ta.value = inputValues[inp.name];
              ta.addEventListener("input", () => {
                inputValues[inp.name] = ta.value;
              });
              inputEls.set(inp.name, ta);
              return ta;
            }
            if (inp.type === "select") {
              const sel = document.createElement("select");
              sel.id = id;
              if (!inp.required) addSelectOpt(sel, "", "(choose…)", inputValues[inp.name] === "");
              for (const ch of inp.choices || []) {
                addSelectOpt(sel, ch, ch, inputValues[inp.name] === ch);
              }
              if (inp.required && !inputValues[inp.name] && inp.choices?.length) {
                inputValues[inp.name] = inp.choices[0];
              }
              sel.addEventListener("change", () => {
                inputValues[inp.name] = sel.value;
              });
              inputEls.set(inp.name, sel);
              return sel;
            }
            const field = document.createElement("input");
            field.id = id;
            field.type = "text";
            field.className = "settings-input";
            field.placeholder = inp.placeholder || "";
            field.value = inputValues[inp.name];
            field.addEventListener("input", () => {
              inputValues[inp.name] = field.value;
            });
            field.addEventListener("keydown", (e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                btnGo.click();
              }
            });
            inputEls.set(inp.name, field);
            return field;
          })
        );
      }
      grid.appendChild(inpSec);
    }

    // Placement & auto-send options
    const canSplit = store.panes.length < 4;
    const focusedHasSession = Boolean(store.panes[store.focusedPane]?.session);
    const requestedPlacement =
      context.placement || (canSplit && focusedHasSession ? "split" : "current");
    let placement = !canSplit && requestedPlacement === "split" ? "current" : requestedPlacement;

    const placeRow = document.createElement("div");
    placeRow.className = "bp-launch-placement";
    const placeLbl = document.createElement("span");
    placeLbl.className = "bp-folder-label";
    placeLbl.textContent = "Open in:";
    const placeSeg = document.createElement("div");
    placeSeg.className = "seg";
    const btnSplit = document.createElement("button");
    btnSplit.type = "button";
    btnSplit.textContent = "Open side-by-side";
    btnSplit.disabled = !canSplit;
    const btnCurrent = document.createElement("button");
    btnCurrent.type = "button";
    btnCurrent.textContent = "Current pane";
    const syncPlace = () => {
      btnSplit.classList.toggle("active", placement === "split");
      btnCurrent.classList.toggle("active", placement === "current");
    };
    btnSplit.addEventListener("click", () => {
      if (!canSplit) return;
      placement = "split";
      syncPlace();
    });
    btnCurrent.addEventListener("click", () => {
      placement = "current";
      syncPlace();
    });
    syncPlace();
    placeSeg.appendChild(btnSplit);
    placeSeg.appendChild(btnCurrent);
    placeRow.appendChild(placeLbl);
    placeRow.appendChild(placeSeg);
    grid.appendChild(placeRow);

    let autoSend = Boolean(bp.starter_prompt && bp.starter_prompt.trim());
    if (autoSend) {
      const asLbl = document.createElement("label");
      asLbl.className = "settings-check-row";
      const asChk = document.createElement("input");
      asChk.type = "checkbox";
      asChk.checked = true;
      asChk.addEventListener("change", () => {
        autoSend = asChk.checked;
      });
      const asTxt = document.createElement("span");
      asTxt.textContent = "Send starter prompt automatically on launch";
      asLbl.appendChild(asChk);
      asLbl.appendChild(asTxt);
      grid.appendChild(asLbl);
    }

    const errEl = document.createElement("div");
    errEl.className = "modal-error";
    errEl.hidden = true;
    grid.appendChild(errEl);
    modal.appendChild(grid);

    const footer = document.createElement("div");
    footer.className = "modal-actions";
    const btnCancel = document.createElement("button");
    btnCancel.type = "button";
    btnCancel.className = "btn";
    btnCancel.textContent = "Cancel";
    btnCancel.addEventListener("click", closeLaunchModal);

    const btnGo = document.createElement("button");
    btnGo.type = "button";
    btnGo.className = "btn btn-primary";
    btnGo.textContent = "Launch";
    btnGo.addEventListener("click", async () => {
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
      if (autoSend && Array.isArray(bp.inputs)) {
        for (const inp of bp.inputs) {
          if (inp.required && !String(inputValues[inp.name] ?? "").trim()) {
            errEl.textContent = `Please fill in required input "${inp.label || inp.name}".`;
            errEl.hidden = false;
            const fieldEl = inputEls.get(inp.name);
            if (fieldEl && typeof fieldEl.focus === "function") fieldEl.focus();
            return;
          }
        }
      }
      btnGo.disabled = true;
      try {
        await actions.launchBlueprint(
          {
            blueprint_id: bp.id,
            folder: targetFolder,
            harness: chosenHarness,
            options: { ...currentOptions },
            inputs: { ...inputValues },
            parent_session_id: context.parentSessionId || undefined,
            auto_send: autoSend,
          },
          { placement, targetPaneIndex: context.targetPaneIndex }
        );
        closeLaunchModal();
        context.onLaunched?.({ folder: targetFolder, harness: chosenHarness, options: { ...currentOptions } });
      } catch (err) {
        errEl.textContent = err?.message || "Could not launch blueprint.";
        errEl.hidden = false;
      } finally {
        btnGo.disabled = false;
      }
    });
    footer.appendChild(btnCancel);
    footer.appendChild(btnGo);
    modal.appendChild(footer);

    launchBackdrop.appendChild(modal);
    launchBackdrop.hidden = false;

    // Focus the first input field if present, else folder if empty, else Launch button
    requestAnimationFrame(() => {
      if (!fInput.value.trim()) {
        fInput.focus();
      } else if (Array.isArray(bp.inputs) && bp.inputs.length > 0) {
        const firstEl = inputEls.get(bp.inputs[0].name);
        if (firstEl && typeof firstEl.focus === "function") firstEl.focus();
      } else {
        btnGo.focus();
      }
    });
  }

  // Backdrop click & Escape key close handlers
  for (const [el, closer] of [
    [editorBackdrop, closeEditorModal],
    [importBackdrop, closeImportModal],
    [launchBackdrop, closeLaunchModal],
  ]) {
    if (!el) continue;
    el.addEventListener("click", (e) => {
      if (e.target === el) closer();
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (activePickerEl) closeQuickPicker();
    else if (launchBackdrop && !launchBackdrop.hidden) closeLaunchModal();
    else if (importBackdrop && !importBackdrop.hidden) closeImportModal();
    else if (editorBackdrop && !editorBackdrop.hidden) closeEditorModal();
  });

  async function refresh(folderOverride) {
    const folder =
      folderOverride !== undefined ? folderOverride : resolveEffectiveFolder();
    selectedFolder = folder || "";
    try {
      await actions.loadBlueprints(selectedFolder);
    } catch (err) {
      showToast(`Could not load blueprints: ${err.message}`, "error");
    }
    renderCards();
  }

  function render() {
    if (!viewEl.hidden) {
      renderCards();
    }
  }

  return {
    refresh,
    render,
    openLaunchModal,
    openQuickPicker,
    closeQuickPicker,
    openEditorModal,
    openImportModal,
    hasOpenModal: () =>
      Boolean(
        activePickerEl ||
          (editorBackdrop && !editorBackdrop.hidden) ||
          (importBackdrop && !importBackdrop.hidden) ||
          (launchBackdrop && !launchBackdrop.hidden)
      ),
  };
}

let fieldCounter = 1;
function makeFormField(labelText, buildControl) {
  const row = document.createElement("div");
  row.className = "form-row";
  const id = `bp-field-${fieldCounter++}`;
  const lbl = document.createElement("label");
  lbl.setAttribute("for", id);
  lbl.textContent = labelText;
  row.appendChild(lbl);
  row.appendChild(buildControl(id));
  return row;
}

function makeEditorSection(title) {
  const sec = document.createElement("section");
  sec.className = "settings-section";
  const head = document.createElement("div");
  head.className = "settings-section-title";
  head.textContent = title;
  sec.appendChild(head);
  return sec;
}

function addSelectOpt(selectEl, value, label, selected = false) {
  const opt = document.createElement("option");
  opt.value = value;
  opt.textContent = label;
  if (selected) opt.selected = true;
  selectEl.appendChild(opt);
}
