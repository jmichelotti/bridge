// Extensible Blueprint avatar renderer: 12 original inline SVGs, emoji, and reserved image/GIF seam.

const SVG_NS = "http://www.w3.org/2000/svg";

export const AVATAR_COLORS = [
  { name: "cyan", label: "Ice Cyan", hex: "#38BDF8", soft: "rgba(56, 189, 248, 0.16)" },
  { name: "emerald", label: "Emerald", hex: "#34D399", soft: "rgba(52, 211, 153, 0.16)" },
  { name: "amber", label: "Amber", hex: "#F59E0B", soft: "rgba(245, 158, 11, 0.17)" },
  { name: "violet", label: "Violet", hex: "#A78BFA", soft: "rgba(167, 139, 250, 0.17)" },
  { name: "rose", label: "Rose", hex: "#FB7185", soft: "rgba(251, 113, 133, 0.16)" },
  { name: "sky", label: "Sky Blue", hex: "#60A5FA", soft: "rgba(96, 165, 250, 0.16)" },
  { name: "orange", label: "Signal Orange", hex: "#FB923C", soft: "rgba(251, 146, 60, 0.17)" },
  { name: "slate", label: "Silver Slate", hex: "#94A3B8", soft: "rgba(148, 163, 184, 0.17)" },
];

const COLOR_MAP = new Map(AVATAR_COLORS.map((c) => [c.name, c]));

export const AVATAR_EMOJI_PRESETS = [
  "✨",
  "🧭",
  "🛡️",
  "🧪",
  "📡",
  "🛠️",
  "📜",
  "🔍",
  "⚡",
  "🚀",
  "🧠",
  "📋",
];

// 12 original geometric 24x24 icons (no franchise names or third-party artwork).
export const AVATAR_ICONS = {
  spark: {
    label: "Spark",
    shapes: [
      {
        tag: "path",
        attrs: {
          d: "M12 2.5L14.3 9.7L21.5 12L14.3 14.3L12 21.5L9.7 14.3L2.5 12L9.7 9.7Z",
        },
      },
      { tag: "circle", attrs: { cx: "18.5", cy: "5.5", r: "1.2", fill: "currentColor", stroke: "none" } },
      { tag: "circle", attrs: { cx: "5.5", cy: "18.5", r: "1", fill: "currentColor", stroke: "none" } },
    ],
  },
  shield: {
    label: "Shield",
    shapes: [
      {
        tag: "path",
        attrs: { d: "M12 2.8L19.5 5.8V11.6C19.5 16.4 16.3 19.9 12 21.5C7.7 19.9 4.5 16.4 4.5 11.6V5.8L12 2.8Z" },
      },
      { tag: "path", attrs: { d: "M9 12.2L11.2 14.4L15.4 9.8" } },
    ],
  },
  flask: {
    label: "Flask",
    shapes: [
      { tag: "path", attrs: { d: "M9.2 3.5H14.8" } },
      { tag: "path", attrs: { d: "M10.2 3.5V9.2L5.2 18.2C4.6 19.3 5.4 20.5 6.6 20.5H17.4C18.6 20.5 19.4 19.3 18.8 18.2L13.8 9.2V3.5" } },
      { tag: "path", attrs: { d: "M7.6 15.2H16.4" } },
      { tag: "circle", attrs: { cx: "10.8", cy: "17.7", r: "0.9", fill: "currentColor", stroke: "none" } },
      { tag: "circle", attrs: { cx: "13.7", cy: "12.5", r: "0.9", fill: "currentColor", stroke: "none" } },
    ],
  },
  compass: {
    label: "Compass",
    shapes: [
      { tag: "circle", attrs: { cx: "12", cy: "12", r: "8.8" } },
      { tag: "polygon", attrs: { points: "15.8,8.2 13.7,13.7 8.2,15.8 10.3,10.3" } },
      { tag: "circle", attrs: { cx: "12", cy: "12", r: "1.1", fill: "currentColor", stroke: "none" } },
    ],
  },
  radar: {
    label: "Radar",
    shapes: [
      { tag: "circle", attrs: { cx: "12", cy: "12", r: "8.8" } },
      { tag: "circle", attrs: { cx: "12", cy: "12", r: "4.8", opacity: "0.65" } },
      { tag: "path", attrs: { d: "M12 12L18.1 6.3" } },
      { tag: "circle", attrs: { cx: "12", cy: "12", r: "1.4", fill: "currentColor", stroke: "none" } },
      { tag: "circle", attrs: { cx: "16.4", cy: "14.4", r: "1.2", fill: "currentColor", stroke: "none" } },
    ],
  },
  wrench: {
    label: "Wrench",
    shapes: [
      {
        tag: "path",
        attrs: {
          d: "M14.7 6.3A4.6 4.6 0 0 0 11.2 12.1L5.2 18.1A1.7 1.7 0 0 0 7.6 20.5L13.6 14.5A4.6 4.6 0 0 0 19.4 11L16.5 11.8L14.2 9.5L15 6.6Z",
        },
      },
    ],
  },
  scroll: {
    label: "Scroll",
    shapes: [
      { tag: "path", attrs: { d: "M7 4.2H17.5A2.2 2.2 0 0 1 19.7 6.4V8H17.2V17.4A2.4 2.4 0 0 1 14.8 19.8H6.5A2.2 2.2 0 0 1 4.3 17.6V16.2H12.8" } },
      { tag: "path", attrs: { d: "M7 4.2A2.2 2.2 0 0 0 4.8 6.4V16.2" } },
      { tag: "path", attrs: { d: "M8.3 8.8H14" } },
      { tag: "path", attrs: { d: "M8.3 12.2H14" } },
    ],
  },
  prism: {
    label: "Prism",
    shapes: [
      { tag: "polygon", attrs: { points: "12,3.4 20.2,18.8 3.8,18.8" } },
      { tag: "path", attrs: { d: "M12 3.4V18.8", opacity: "0.55" } },
      { tag: "path", attrs: { d: "M3 12.2L8.4 11.2" } },
      { tag: "path", attrs: { d: "M15.6 11.2L21 9.6" } },
      { tag: "path", attrs: { d: "M16.4 13.2L21 13.6" } },
    ],
  },
  beacon: {
    label: "Beacon",
    shapes: [
      { tag: "circle", attrs: { cx: "12", cy: "10.5", r: "2.1", fill: "currentColor", stroke: "none" } },
      { tag: "path", attrs: { d: "M12 12.6V20.4" } },
      { tag: "path", attrs: { d: "M8.4 20.4H15.6" } },
      { tag: "path", attrs: { d: "M8 6.8A5.4 5.4 0 0 0 8 14.2" } },
      { tag: "path", attrs: { d: "M16 6.8A5.4 5.4 0 0 1 16 14.2" } },
      { tag: "path", attrs: { d: "M5.2 4.4A9 9 0 0 0 5.2 16.6", opacity: "0.6" } },
      { tag: "path", attrs: { d: "M18.8 4.4A9 9 0 0 1 18.8 16.6", opacity: "0.6" } },
    ],
  },
  orbit: {
    label: "Orbit",
    shapes: [
      { tag: "circle", attrs: { cx: "12", cy: "12", r: "3.4" } },
      { tag: "ellipse", attrs: { cx: "12", cy: "12", rx: "9.4", ry: "4.1", transform: "rotate(-28 12 12)" } },
      { tag: "circle", attrs: { cx: "18.8", cy: "7.8", r: "1.4", fill: "currentColor", stroke: "none" } },
    ],
  },
  terminal: {
    label: "Terminal",
    shapes: [
      { tag: "rect", attrs: { x: "3.2", y: "4.6", width: "17.6", height: "14.8", rx: "2.4" } },
      { tag: "path", attrs: { d: "M7.4 9.5L10.4 12.2L7.4 14.9" } },
      { tag: "path", attrs: { d: "M12.4 14.9H16.6" } },
    ],
  },
  checklist: {
    label: "Checklist",
    shapes: [
      { tag: "path", attrs: { d: "M4.5 7.4L6.1 9L8.8 6.2" } },
      { tag: "path", attrs: { d: "M11.6 7.8H19.5" } },
      { tag: "path", attrs: { d: "M4.5 12.4L6.1 14L8.8 11.2" } },
      { tag: "path", attrs: { d: "M11.6 12.8H19.5" } },
      { tag: "path", attrs: { d: "M4.5 17.4L6.1 19L8.8 16.2" } },
      { tag: "path", attrs: { d: "M11.6 17.8H19.5" } },
    ],
  },
};

export const AVATAR_ICON_LIST = Object.entries(AVATAR_ICONS).map(([name, def]) => ({
  name,
  label: def.label,
}));

export function normalizeAvatar(avatar) {
  if (!avatar) {
    return { kind: "icon", value: "spark", color: "cyan" };
  }
  if (typeof avatar === "string") {
    const s = avatar.trim();
    if (!s) return { kind: "icon", value: "spark", color: "cyan" };
    if (AVATAR_ICONS[s]) return { kind: "icon", value: s, color: "cyan" };
    return { kind: "emoji", value: s, color: "cyan" };
  }
  const kind = ["icon", "emoji", "image"].includes(avatar.kind) ? avatar.kind : "icon";
  const value = String(avatar.value || (kind === "emoji" ? "✨" : "spark")).trim();
  const color = String(avatar.color || "cyan").trim() || "cyan";
  return { kind, value, color };
}

export function resolveAvatarColor(colorName) {
  const key = String(colorName || "cyan").trim().toLowerCase();
  if (COLOR_MAP.has(key)) return COLOR_MAP.get(key);
  if (/^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(key)) {
    return { name: key, label: key, hex: key, soft: `color-mix(in srgb, ${key} 16%, transparent)` };
  }
  return COLOR_MAP.get("cyan");
}

export function isSafeImageSrc(src) {
  const s = String(src || "").trim();
  if (!s) return false;
  const low = s.toLowerCase();
  if (low.startsWith("javascript:") || low.startsWith("vbscript:")) return false;
  if (low.startsWith("data:")) {
    return /^data:image\/(png|jpeg|jpg|gif|webp|avif);base64,/i.test(s);
  }
  return (
    low.startsWith("https://") ||
    low.startsWith("http://") ||
    low.startsWith("/") ||
    low.startsWith("./") ||
    low.startsWith("../") ||
    /^[a-z0-9._/-]+\.(png|jpe?g|gif|webp|svg|avif)(\?.*)?$/i.test(s)
  );
}

function createIconSvg(iconName) {
  const def = AVATAR_ICONS[iconName] || AVATAR_ICONS.spark;
  const createSvgEl = (tag) =>
    typeof document.createElementNS === "function"
      ? document.createElementNS(SVG_NS, tag)
      : document.createElement(tag);

  const svg = createSvgEl("svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.9");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "bp-avatar-svg");

  for (const shape of def.shapes) {
    const el = createSvgEl(shape.tag);
    for (const [k, v] of Object.entries(shape.attrs)) {
      el.setAttribute(k, v);
    }
    svg.appendChild(el);
  }
  return svg;
}

export function isActiveAgentState(state) {
  return state === "starting" || state === "working";
}

export function setAvatarActive(avatarEl, active) {
  if (!avatarEl || !avatarEl.classList) return;
  avatarEl.classList.toggle("is-active", Boolean(active));
}

export function applyBlueprintAccentVars(el, avatar) {
  if (!el || !el.style) return;
  const norm = normalizeAvatar(avatar);
  const color = resolveAvatarColor(norm.color);
  if (typeof el.style.setProperty === "function") {
    el.style.setProperty("--bp-color", color.hex);
    el.style.setProperty("--bp-color-soft", color.soft);
  } else {
    el.style["--bp-color"] = color.hex;
    el.style["--bp-color-soft"] = color.soft;
  }
}

export function renderAvatar(avatar, opts = {}) {
  const norm = normalizeAvatar(avatar);
  const color = resolveAvatarColor(norm.color);
  const size = ["xs", "sm", "md", "lg"].includes(opts.size) ? opts.size : "md";

  const root = document.createElement("span");
  const classes = ["bp-avatar", `bp-avatar--${size}`, `bp-avatar--${norm.kind}`];
  if (opts.active) classes.push("is-active");
  if (opts.className) classes.push(opts.className);
  root.className = classes.join(" ");
  root.dataset.avatarKind = norm.kind;
  root.dataset.avatarValue = norm.value;
  root.dataset.avatarColor = color.name;
  if (root.style && typeof root.style.setProperty === "function") {
    root.style.setProperty("--bp-color", color.hex);
    root.style.setProperty("--bp-color-soft", color.soft);
  } else if (root.style) {
    root.style["--bp-color"] = color.hex;
    root.style["--bp-color-soft"] = color.soft;
  }

  // Orbital / radar ring element (dormant at rest; animated when .is-active is toggled in Task 9)
  const ring = document.createElement("span");
  ring.className = "bp-avatar-ring";
  ring.setAttribute("aria-hidden", "true");
  root.appendChild(ring);

  const core = document.createElement("span");
  core.className = "bp-avatar-core";

  if (norm.kind === "emoji") {
    const glyph = document.createElement("span");
    glyph.className = "bp-avatar-emoji";
    glyph.textContent = norm.value || "✨";
    core.appendChild(glyph);
  } else if (norm.kind === "image" && isSafeImageSrc(norm.value)) {
    const img = document.createElement("img");
    img.className = "bp-avatar-img";
    img.src = norm.value;
    img.alt = "";
    img.draggable = false;
    img.addEventListener("error", () => {
      core.textContent = "";
      core.appendChild(createIconSvg("spark"));
    });
    core.appendChild(img);
  } else {
    core.appendChild(createIconSvg(norm.kind === "icon" ? norm.value : "spark"));
  }

  root.appendChild(core);
  return root;
}
