"""Regression tests for GUI stylesheet flex-collapse hazards, theme tokens, and JS helpers."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

GUI_DIR = Path(__file__).resolve().parent.parent / "bridge" / "gui"
STYLE_CSS = GUI_DIR / "style.css"
THEMES_CSS = GUI_DIR / "themes.css"

REQUIRED_MD_TOKENS = (
    "--md-heading",
    "--md-strong",
    "--md-em",
    "--md-code-text",
    "--md-code-bg",
    "--md-code-border",
    "--md-link",
    "--md-link-hover",
    "--md-file-bg",
    "--md-file-border",
    "--md-quote-border",
    "--md-quote-bg",
    "--md-list-marker",
)

REQUIRED_BACKLOG_TOKENS = (
    "--backlog-task",
    "--backlog-task-soft",
    "--backlog-dump",
    "--backlog-dump-soft",
    "--backlog-note",
    "--backlog-note-soft",
)

THEMES = ("bridge", "dark", "light", "paper", "hacker", "colorblind")


def _css_rules(css_text: str) -> list[tuple[str, str]]:
    stripped = re.sub(r"/\*.*?\*/", "", css_text, flags=re.S)
    return [
        (re.sub(r"\s+", " ", sel).strip(), body)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]+)\}", stripped)
    ]


def _selector_has_flex_shrink_zero(rules: list[tuple[str, str]], selector: str) -> bool:
    for sel, body in rules:
        parts = [p.strip() for p in sel.split(",")]
        if selector in parts:
            if re.search(r"flex-shrink\s*:\s*0\b", body) or re.search(
                r"flex\s*:\s*\S+\s+0\b", body
            ):
                return True
    return False


def test_request_cards_and_scrollable_flex_children_do_not_collapse():
    """Flex items with overflow != visible have min-height: auto -> 0 and collapse in tall chats."""
    rules = _css_rules(STYLE_CSS.read_text(encoding="utf-8"))

    # Direct safeguard on cards and nested blocks with overflow: hidden
    for sel in (".req-card", ".tool-row", ".md-code-wrap", ".md-prompt-card", ".agent-banner"):
        assert _selector_has_flex_shrink_zero(rules, sel), (
            f"{sel} must set flex-shrink: 0 so Flexbox cannot collapse it to 0px height"
        )

    # All scrolling flex-column containers must prevent child shrinking
    for sel in (
        ".chat-scroll > *",
        ".nested-children > *",
        ".plan-preview > *",
        ".md-prompt-body > *",
        ".handoff-body > *",
        "#session-list > *",
        ".session-group > *",
        ".slash-menu-list > *",
        "#usage-view > *",
        "#blueprints-view > *",
        ".bp-editor-body > *",
        ".agents-shelf-body > *",
        ".bp-picker-list > *",
        "#backlog-view > *",
        ".backlog-list-scroll > *",
        ".backlog-project-items > *",
        ".backlog-editor-scroll > *",
    ):
        assert _selector_has_flex_shrink_zero(rules, sel), (
            f"{sel} must set flex-shrink: 0 inside its scrolling flex-column container"
        )


def test_always_visible_panels_have_no_backdrop_blur():
    """A blur behind a panel is redrawn on every spinner frame (ON-035)."""
    rules = _css_rules(STYLE_CSS.read_text(encoding="utf-8"))
    panels = ("#sidebar", ".pane", "#usage-view", "#blueprints-view", "#backlog-view", ".agent-banner")
    for sel, body in rules:
        for panel in panels:
            if panel in [p.strip() for p in sel.split(",")]:
                assert "backdrop-filter" not in body, f"{panel} blurs its backdrop"


def test_render_scheduler_paces_streamed_updates_only():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    uri = (GUI_DIR / "js" / "render_scheduler.js").as_uri()
    script = f"""
import {{ createRenderScheduler, isStreamedRecord }} from {json.dumps(uri)};
const eq = (got, want, what) => {{
  if (JSON.stringify(got) !== JSON.stringify(want)) throw new Error(`${{what}}: ${{JSON.stringify(got)}} != ${{JSON.stringify(want)}}`);
}};
let now = 1000, frames = [], timers = new Map(), nextId = 1;
const renders = [];
const s = createRenderScheduler(() => renders.push(now), {{
  interval: 200,
  now: () => now,
  raf: (fn) => frames.push(fn),
  setTimer: (fn, ms) => {{ timers.set(nextId, {{ fn, at: now + ms }}); return nextId++; }},
  clearTimer: (id) => timers.delete(id),
}});
const step = (ms) => {{
  now += ms;
  for (const [id, t] of [...timers]) if (t.at <= now) {{ timers.delete(id); t.fn(); }}
  const f = frames; frames = []; f.forEach((fn) => fn());
}};

s.schedule({{ streamed: true }}); step(10);
eq(renders, [1010], "first streamed update after a quiet spell draws on the next frame");

for (let i = 0; i < 40; i++) {{ s.schedule({{ streamed: true }}); step(10); }}
eq(renders, [1010, 1210, 1410], "then at most one draw per interval");

s.schedule({{ streamed: true }});
eq(s.pending(), true, "a waiting draw counts as pending");
s.schedule(); step(10);
eq(renders.length, 4, "anything else draws on the next frame, even while a streamed draw waits");
step(500);
eq(renders.length, 4, "and the waiting draw is not repeated");

s.schedule({{ streamed: true }}); step(10); s.schedule({{ streamed: true }});
s.flush();
eq([renders.length, s.pending()], [6, false], "flush draws at once");
step(500);
eq(renders.length, 6, "and leaves nothing behind");

s.schedule(); s.schedule(); s.schedule({{ streamed: true }}); step(10);
eq(renders.length, 7, "requests in one frame share one draw");

eq(["text", "thinking", "tool_started", "tool_updated"].map((kind) => isStreamedRecord({{ kind }})), [true, true, true, true], "streamed kinds");
eq(["user_message", "request_opened", "request_closed", "state", "queued", "turn_done", "error"].map((kind) => isStreamedRecord({{ kind }})), Array(7).fill(false), "other kinds");
"""
    done = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert done.returncode == 0, done.stderr


def test_all_six_themes_define_semantic_markdown_tokens():
    rules = _css_rules(THEMES_CSS.read_text(encoding="utf-8"))
    for theme in THEMES:
        matching_bodies = [
            body
            for sel, body in rules
            if f'[data-theme="{theme}"]' in sel
        ]
        assert matching_bodies, f"Missing theme block for {theme}"
        combined = "\n".join(matching_bodies)
        for token in REQUIRED_MD_TOKENS:
            assert re.search(rf"{re.escape(token)}\s*:", combined), (
                f"Theme '{theme}' is missing semantic markdown token {token}"
            )


def test_all_six_themes_define_backlog_kind_tokens():
    rules = _css_rules(THEMES_CSS.read_text(encoding="utf-8"))
    for theme in THEMES:
        matching_bodies = [
            body
            for sel, body in rules
            if f'[data-theme="{theme}"]' in sel
        ]
        assert matching_bodies, f"Missing theme block for {theme}"
        combined = "\n".join(matching_bodies)
        for token in REQUIRED_BACKLOG_TOKENS:
            assert re.search(rf"{re.escape(token)}\s*:", combined), (
                f"Theme '{theme}' is missing backlog token {token}"
            )


def test_markdown_js_file_links_and_settings_args():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    md_uri = (GUI_DIR / "js" / "markdown.js").as_uri()
    settings_uri = (GUI_DIR / "js" / "settings.js").as_uri()

    script = f"""
import {{ renderMarkdown, configureMarkdownLinks }} from {json.dumps(md_uri)};
import {{ splitCommandArgs, formatCommandArgs }} from {json.dumps(settings_uri)};

globalThis.Node = {{ TEXT_NODE: 3 }};
class TextNode {{
  constructor(v) {{ this.nodeType = 3; this.nodeValue = String(v); }}
}}
class El {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.className = "";
    this.dataset = {{}};
    this.style = {{}};
    this.children = [];
    this.listeners = {{}};
    this.href = "";
    this.title = "";
  }}
  set textContent(v) {{ this._text = String(v); }}
  get textContent() {{
    if (this._text !== undefined) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.isFrag) this.children.push(...c.children);
    else this.children.push(c);
    return c;
  }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
}}
globalThis.window = {{}};
globalThis.document = {{
  createElement: (tag) => new El(tag),
  createTextNode: (v) => new TextNode(v),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
}};

const opened = [];
const errors = [];
configureMarkdownLinks({{
  openFile: async (uri) => {{
    opened.push(uri);
    if (uri.includes("missing")) throw new Error("File does not exist");
  }},
  onError: (msg) => errors.push(msg),
}});

const frag = renderMarkdown(
  "See [app.py](file:///E:/dev/bridge/bridge/app.py#L10-L20) and [bad](file://server/share/a.txt) and [gone](file:///E:/dev/missing.py)."
);
const p = frag.children[0];
const links = p.children.filter((c) => c.nodeType === 1 && c.tagName === "A");
if (links.length !== 2) {{
  throw new Error("Expected 2 safe file links (UNC rejected), got " + links.length);
}}
if (links[0].className !== "md-file-link") {{
  throw new Error("Expected md-file-link class, got " + links[0].className);
}}
if (!links[0].title.includes("E:/dev/bridge/bridge/app.py") || !links[0].title.includes("L10-L20")) {{
  throw new Error("Unexpected tooltip: " + links[0].title);
}}

let prevented = false;
await links[0].listeners.click[0]({{ preventDefault() {{ prevented = true; }} }});
if (!prevented || opened[0] !== "file:///E:/dev/bridge/bridge/app.py#L10-L20") {{
  throw new Error("Click did not invoke openFile cleanly");
}}
await links[1].listeners.click[0]({{ preventDefault() {{}} }});
if (errors.length !== 1 || !errors[0].includes("does not exist")) {{
  throw new Error("Expected error toast notification, got " + JSON.stringify(errors));
}}

// Settings custom command arg splitting & formatting
const parsed = splitCommandArgs('"C:\\\\Program Files\\\\Editor\\\\ed.exe" --line {{line}} {{path}}');
if (parsed.length !== 4 || parsed[0] !== "C:\\\\Program Files\\\\Editor\\\\ed.exe") {{
  throw new Error("Bad splitCommandArgs: " + JSON.stringify(parsed));
}}
const formatted = formatCommandArgs(parsed);
if (formatted !== '"C:\\\\Program Files\\\\Editor\\\\ed.exe" --line {{line}} {{path}}') {{
  throw new Error("Bad formatCommandArgs: " + formatted);
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node markdown/settings check failed:\n{proc.stdout}\n{proc.stderr}"


def test_store_draft_pane_targeting_and_statusline_formatting():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    composer_uri = (GUI_DIR / "js" / "composer.js").as_uri()

    script = f"""
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.document = {{ documentElement: {{ dataset: {{}} }} }};

const {{
  store,
  setHarnesses,
  setPaneSession,
  openDraftInFolder,
  setUsageSummary,
  normalizeFolderKey,
}} = await import({json.dumps(store_uri)});
const {{ formatStatuslineSegments }} = await import({json.dumps(composer_uri)});

// Folder key normalisation on Windows paths
if (normalizeFolderKey("E:/dev/Bridge/") !== normalizeFolderKey("e:\\\\dev\\\\bridge")) {{
  throw new Error("Folder key normalisation mismatch");
}}

setHarnesses({{
  harnesses: {{
    claude: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "claude-sonnet-4-6", choices: [{{ value: "claude-sonnet-4-6", label: "Sonnet" }}] }},
        {{ name: "effort", value: "high", choices: [{{ value: "low", label: "Low" }}, {{ value: "high", label: "High" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});

// 1. Focused pane is already a draft -> binds focused pane in place
let idx = openDraftInFolder("E:\\\\dev\\\\repoA");
if (idx !== 0 || store.panes.length !== 1 || store.panes[0].draft.folder !== "E:\\\\dev\\\\repoA") {{
  throw new Error("Expected focused draft pane binding");
}}

// 2. Make pane 0 live, openDraftInFolder -> splits into pane 1 since < 4 panes
setPaneSession(0, "s1");
idx = openDraftInFolder("E:\\\\dev\\\\repoB");
if (idx !== 1 || store.panes.length !== 2 || store.panes[1].draft.folder !== "E:\\\\dev\\\\repoB") {{
  throw new Error("Expected split into new draft pane");
}}

// 3. Focus live pane 0 while pane 1 is still a draft -> reuses existing draft pane 1
store.focusedPane = 0;
idx = openDraftInFolder("E:\\\\dev\\\\repoC");
if (idx !== 1 || store.panes.length !== 2 || store.panes[1].draft.folder !== "E:\\\\dev\\\\repoC") {{
  throw new Error("Expected reuse of existing draft pane");
}}

// 4. Fill all 4 panes with live sessions -> replaces focused pane with draft
setPaneSession(1, "s2");
openDraftInFolder("E:\\\\dev\\\\r3");
setPaneSession(2, "s3");
openDraftInFolder("E:\\\\dev\\\\r4");
setPaneSession(3, "s4");
store.focusedPane = 2;
idx = openDraftInFolder("E:\\\\dev\\\\repoD");
if (idx !== 2 || store.panes.length !== 4 || store.panes[2].session !== null || store.panes[2].draft.folder !== "E:\\\\dev\\\\repoD") {{
  throw new Error("Expected replacing focused pane when 4 panes are full");
}}

// Usage summary + statusline formatting (known + unknown + cap thresholds)
setUsageSummary({{
  today: {{ dollars: 1.5, unknown_turns: 1, turns: 3 }},
  month: {{ dollars: 1450, unknown_turns: 2, turns: 20 }},
  monthly_spend_cap: 1600,
}});
if (!store.todaySpendLabel.includes("$1.50 (+1?)")) {{
  throw new Error("Unexpected todaySpendLabel: " + store.todaySpendLabel);
}}

const segs = formatStatuslineSegments({{
  folder: "E:\\\\dev\\\\bridge",
  gitBranch: "main",
  model: "claude-opus-5-5",
  effort: "high",
  context: {{ used: 150000, size: 200000 }},
  sessionDollars: null,
  sessionUnknownTurns: 1,
  isDraft: false,
  usageSummary: store.usageSummary,
  monthlySpendCap: 1600,
}});
const byKind = Object.fromEntries(segs.map((s) => [s.kind, s]));
if (byKind.folder.text !== "bridge") throw new Error("Bad folder seg");
if (byKind.branch.text !== "⎇ main") throw new Error("Bad branch seg");
if (byKind.ctx.text !== "ctx: 75%" || byKind.ctx.tone !== "warn") throw new Error("Bad ctx seg: " + JSON.stringify(byKind.ctx));
if (byKind.session.text !== "session: — +1?" || byKind.session.tone !== "warn") throw new Error("Unknown session cost folded to zero: " + JSON.stringify(byKind.session));
if (byKind.month.text !== "month: $1450.00/1600 (91%) +2?" || byKind.month.tone !== "crit") throw new Error("Bad month seg: " + JSON.stringify(byKind.month));

// Draft statusline omits ctx & session
const draftSegs = formatStatuslineSegments({{
  folder: "E:\\\\dev\\\\bridge",
  model: "claude-sonnet-4-6",
  effort: "high",
  isDraft: true,
  usageSummary: {{ month: {{ dollars: null, unknown_turns: 0, turns: 0 }} }},
  monthlySpendCap: null,
}});
if (draftSegs.some((s) => s.kind === "ctx" || s.kind === "session")) {{
  throw new Error("Draft statusline should not include ctx/session");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node store/statusline check failed:\n{proc.stdout}\n{proc.stderr}"


def test_avatar_and_blueprints_js_helpers_and_cross_language_roundtrip():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    from bridge.blueprints import parse_blueprint_md

    avatar_uri = (GUI_DIR / "js" / "avatar.js").as_uri()
    blueprints_uri = (GUI_DIR / "js" / "blueprints.js").as_uri()
    store_uri = (GUI_DIR / "js" / "store.js").as_uri()

    script = f"""
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};

class El {{
  constructor(tag) {{
    this.tagName = tag.toUpperCase();
    this.className = "";
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{ setProperty(k, v) {{ this[k] = v; }} }};
    this.children = [];
    this.listeners = {{}};
    this.textContent = "";
    this.src = "";
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  appendChild(c) {{ this.children.push(c); return c; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
}}
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
}};

const avatarMod = await import({json.dumps(avatar_uri)});
const bpMod = await import({json.dumps(blueprints_uri)});
const storeMod = await import({json.dumps(store_uri)});

// 1. All 12 original inline SVG icons exist and render cleanly
const expectedIcons = [
  "spark", "shield", "flask", "compass", "radar", "wrench",
  "scroll", "prism", "beacon", "orbit", "terminal", "checklist",
];
const actualIcons = avatarMod.AVATAR_ICON_LIST.map((i) => i.name);
if (JSON.stringify(actualIcons) !== JSON.stringify(expectedIcons)) {{
  throw new Error("Unexpected icon list: " + JSON.stringify(actualIcons));
}}
for (const name of expectedIcons) {{
  const el = avatarMod.renderAvatar({{ kind: "icon", value: name, color: "emerald" }}, {{ size: "lg", active: true }});
  if (!el.className.includes("is-active") || !el.className.includes("bp-avatar--lg")) {{
    throw new Error("Bad avatar classes for " + name);
  }}
  const core = el.children[1];
  if (core.children[0].tagName !== "SVG" || core.children[0].children.length === 0) {{
    throw new Error("Icon did not render SVG shapes for " + name);
  }}
}}

// 2. Emoji & reserved kind:"image" seam (plus javascript: rejection)
const emEl = avatarMod.renderAvatar({{ kind: "emoji", value: "🧭", color: "amber" }});
if (emEl.children[1].children[0].textContent !== "🧭") {{
  throw new Error("Emoji avatar failed");
}}
const imgEl = avatarMod.renderAvatar({{ kind: "image", value: "https://example.com/bot.gif", color: "violet" }});
if (imgEl.children[1].children[0].tagName !== "IMG" || imgEl.children[1].children[0].src !== "https://example.com/bot.gif") {{
  throw new Error("Image avatar seam failed");
}}
const badImg = avatarMod.renderAvatar({{ kind: "image", value: "javascript:alert(1)", color: "cyan" }});
if (badImg.children[1].children[0].tagName !== "SVG") {{
  throw new Error("Unsafe javascript: image URL was not blocked");
}}

// 3. Blueprints JS helpers: slugify, makeCopySlug, filterBlueprints
if (bpMod.slugifyTitle("API Auditor! (v2)") !== "api-auditor-v2") {{
  throw new Error("Bad slugifyTitle");
}}
if (bpMod.makeCopySlug("code-reviewer", ["code-reviewer", "code-reviewer-copy"]) !== "code-reviewer-copy-2") {{
  throw new Error("Bad makeCopySlug");
}}
const sampleList = [
  {{ id: "builtin:promptify", name: "promptify", source: "builtin", overrides_builtin: false, display_title: "Promptify", description: "Brain dump" }},
  {{ id: "library:code-reviewer", name: "code-reviewer", source: "library", overrides_builtin: true, display_title: "Code Reviewer", description: "Custom diff review", tools: ["Read", "Grep"] }},
  {{ id: "repo:qa", name: "qa", source: "repo", overrides_builtin: false, display_title: "QA", description: "Repo QA" }},
];
if (bpMod.filterBlueprints(sampleList, {{ source: "builtin" }}).length !== 2) {{
  throw new Error("Customized builtin should remain visible under Built-in filter");
}}
if (bpMod.filterBlueprints(sampleList, {{ source: "library" }}).length !== 1) {{
  throw new Error("Library filter count wrong");
}}
if (bpMod.filterBlueprints(sampleList, {{ query: "grep" }}).length !== 1) {{
  throw new Error("Search by tool failed");
}}

// 4. Store view & blueprint state
storeMod.setView("blueprints");
if (storeMod.store.view !== "blueprints") throw new Error("setView('blueprints') failed");
storeMod.setBlueprints({{ blueprints: sampleList, warnings: ["bad.md: err"], folder: "E:\\\\dev\\\\repo" }});
if (storeMod.store.blueprints.length !== 3 || storeMod.store.blueprintWarnings.length !== 1) {{
  throw new Error("setBlueprints failed");
}}

// 5. JS Visual <-> Raw .md roundtrip + emit for Python cross-check
const complexBp = {{
  name: "release-auditor",
  title: "Release Auditor",
  tagline: "Check releases: tags & docs",
  description: "Audits release readiness #1 before tagging",
  tools: ["Read", "Grep", "Glob", "Bash"],
  avatar: {{ kind: "image", value: "assets/release.gif", color: "rose" }},
  harness: "claude",
  model: "haiku",
  effort: "high",
  mode: "plan",
  read_only: true,
  output_kind: "report",
  bridge_tools: ["triage"],
  inputs: [
    {{ name: "scope", label: "Scope", type: "textarea", required: false, default: "", placeholder: "git diff" }},
    {{ name: "level", label: "Level", type: "select", required: true, default: "strict", choices: ["quick", "strict"] }},
  ],
  starter_prompt: "Audit release.\\nLevel: {{{{level}}}}\\n{{{{scope}}}}",
  instructions: "You audit releases.\\n\\n- Check changelog.\\n- Check tags.",
}};
const rawMd = bpMod.serializeBlueprintToMd(complexBp);
const reparsed = bpMod.parseBlueprintMdClient(rawMd);
if (reparsed.name !== "release-auditor" || reparsed.avatar.kind !== "image" || reparsed.inputs.length !== 2) {{
  throw new Error("JS client parseBlueprintMdClient roundtrip failed: " + JSON.stringify(reparsed));
}}
if (reparsed.inputs[1].choices.join(",") !== "quick,strict") {{
  throw new Error("JS input choices lost: " + JSON.stringify(reparsed.inputs));
}}
if (reparsed.bridge_tools.join(",") !== "triage") {{
  throw new Error("JS bridge tools lost: " + JSON.stringify(reparsed));
}}
const plain = bpMod.serializeBlueprintToMd({{ name: "plain", title: "Plain" }});
if (plain.includes("bridge_tools") || bpMod.parseBlueprintMdClient(plain).bridge_tools.length !== 0) {{
  throw new Error("An agent without Bridge's tools got some: " + plain);
}}
console.log(JSON.stringify({{ rawMd }}));
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node avatar/blueprints check failed:\n{proc.stdout}\n{proc.stderr}"

    # Verify Python backend parses JS-serialized markdown identically!
    emitted = json.loads(proc.stdout.strip().splitlines()[-1])["rawMd"]
    py_bp = parse_blueprint_md(emitted, source="library")
    assert py_bp.name == "release-auditor"
    assert py_bp.title == "Release Auditor"
    assert py_bp.tagline == "Check releases: tags & docs"
    assert py_bp.description == "Audits release readiness #1 before tagging"
    assert py_bp.tools == ("Read", "Grep", "Glob", "Bash")
    assert py_bp.bridge_tools == ("triage",)
    assert py_bp.avatar.kind == "image"
    assert py_bp.avatar.value == "assets/release.gif"
    assert py_bp.avatar.color == "rose"
    assert py_bp.inputs[1].choices == ("quick", "strict")
    assert "Level: {{level}}" in py_bp.starter_prompt
    assert "- Check tags." in py_bp.instructions


def test_blueprint_drag_drop_overlay_and_launch_defaults():
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    rules = _css_rules(css_text)
    overlay_bodies = [body for sel, body in rules if ".pane-bp-drop-overlay" in sel]
    assert overlay_bodies, "Missing .pane-bp-drop-overlay CSS rule"
    assert any(
        re.search(r"pointer-events\s*:\s*none\b", body) for body in overlay_bodies
    ), ".pane-bp-drop-overlay must set pointer-events: none to prevent dragleave flicker"

    html_text = (GUI_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="agents-shelf"' in html_text
    assert 'id="blueprint-launch-modal"' in html_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    panes_uri = (GUI_DIR / "js" / "panes.js").as_uri()
    blueprints_uri = (GUI_DIR / "js" / "blueprints.js").as_uri()

    script = f"""
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.document = {{ documentElement: {{ dataset: {{}} }} }};

const storeMod = await import({json.dumps(store_uri)});
const panesMod = await import({json.dumps(panes_uri)});
const bpMod = await import({json.dumps(blueprints_uri)});

// 1. Cross-harness mode normalization + launch defaults
if (storeMod.normalizeModeForHarness("claude", "accept-edits") !== "acceptEdits") {{
  throw new Error("Expected claude accept-edits -> acceptEdits");
}}
if (storeMod.normalizeModeForHarness("agy", "acceptEdits") !== "accept-edits") {{
  throw new Error("Expected agy acceptEdits -> accept-edits");
}}
if (storeMod.normalizeModeForHarness("agy", "auto") !== "default") {{
  throw new Error("Expected agy auto -> default");
}}

storeMod.setHarnesses({{
  harnesses: {{
    claude: {{
      options: [
        {{ name: "model", value: "sonnet", choices: [{{ value: "sonnet", label: "Sonnet" }}, {{ value: "haiku", label: "Haiku" }}] }},
        {{ name: "effort", value: "medium", choices: [{{ value: "low", label: "Low" }}, {{ value: "medium", label: "Medium" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "auto", choices: [{{ value: "default", label: "Default" }}, {{ value: "acceptEdits", label: "Accept edits" }}, {{ value: "auto", label: "Auto" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
    agy: {{
      options: [
        {{ name: "model", value: "gemini-4-hydrogen", choices: [{{ value: "gemini-4-hydrogen", label: "Hydrogen" }}] }},
        {{ name: "effort", value: "medium", choices: [{{ value: "low", label: "Low" }}, {{ value: "medium", label: "Medium" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "default", choices: [{{ value: "default", label: "Default" }}, {{ value: "accept-edits", label: "Accept edits" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});

const agyEditDefaults = bpMod.computeBlueprintLaunchDefaults(
  {{ mode: "acceptEdits", effort: "high" }},
  "agy"
);
if (agyEditDefaults.mode !== "accept-edits" || agyEditDefaults.effort !== "high") {{
  throw new Error("Bad agy acceptEdits mapping: " + JSON.stringify(agyEditDefaults));
}}

const agyRoDefaults = bpMod.computeBlueprintLaunchDefaults({{ read_only: true }}, "agy");
if (agyRoDefaults.mode !== "plan") {{
  throw new Error("Expected read_only blueprint to default to plan mode: " + JSON.stringify(agyRoDefaults));
}}

// 2. setDraggingBlueprint does not notify subscribers (avoids canceling HTML5 dragstart)
let notified = 0;
const unsub = storeMod.subscribe(() => {{ notified++; }});
storeMod.setDraggingBlueprint({{ id: "builtin:code-reviewer", display_title: "Code Reviewer" }});
if (notified !== 0 || storeMod.store.draggingBlueprint?.id !== "builtin:code-reviewer") {{
  throw new Error("setDraggingBlueprint must update silently without triggering DOM rerender");
}}
storeMod.setDraggingBlueprint(null);
unsub();

// 3. buildBlueprintDropContext on draft pane, live pane (<4 panes), and full 4-pane grid
storeMod.openDraftInFolder("E:\\\\dev\\\\draft-repo");
const draftCtx = panesMod.buildBlueprintDropContext(0, storeMod.store);
if (draftCtx.isLiveTarget || draftCtx.folder !== "E:\\\\dev\\\\draft-repo" || draftCtx.parentSessionId !== null || draftCtx.placement !== "current") {{
  throw new Error("Bad draft drop context: " + JSON.stringify(draftCtx));
}}

storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\live-repo", title: "Live Repo", harness: "claude", state: "idle" }},
  {{ session_id: "s2", folder: "E:\\\\dev\\\\repo2", title: "Repo 2", harness: "claude", state: "idle" }},
  {{ session_id: "s3", folder: "E:\\\\dev\\\\repo3", title: "Repo 3", harness: "claude", state: "idle" }},
  {{ session_id: "s4", folder: "E:\\\\dev\\\\repo4", title: "Repo 4", harness: "claude", state: "idle" }},
]);
storeMod.setPaneSession(0, "s1");
const liveCtx = panesMod.buildBlueprintDropContext(0, storeMod.store);
if (!liveCtx.isLiveTarget || liveCtx.folder !== "E:\\\\dev\\\\live-repo" || liveCtx.parentSessionId !== "s1" || liveCtx.placement !== "split") {{
  throw new Error("Bad live drop context: " + JSON.stringify(liveCtx));
}}

storeMod.splitPane("s2");
storeMod.splitPane("s3");
storeMod.splitPane("s4");
const fullCtx = panesMod.buildBlueprintDropContext(2, storeMod.store);
if (fullCtx.placement !== "current" || fullCtx.parentSessionId !== "s3" || fullCtx.targetPaneIndex !== 2) {{
  throw new Error("Expected current placement when 4 panes are full: " + JSON.stringify(fullCtx));
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node drag-drop/launch check failed:\n{proc.stdout}\n{proc.stderr}"


def test_task8_agents_shelf_drag_overlay_picker_and_launch_sheet_dom():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()
    panes_uri = (GUI_DIR / "js" / "panes.js").as_uri()
    header_uri = (GUI_DIR / "js" / "header.js").as_uri()
    blueprints_uri = (GUI_DIR / "js" / "blueprints.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) {{
    return s.slice(1).split(".").every((c) => el.classList.contains(c));
  }}
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.value = "";
    this.checked = false;
    this.title = "";
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get isConnected() {{
    let p = this;
    while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
    return false;
  }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const idx = this.parentNode.children.indexOf(this);
    if (idx !== -1) this.parentNode.children.splice(idx, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (!this.listeners[ev]) return;
    this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  focus() {{ globalThis.document.activeElement = this; }}
  select() {{}}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  getBoundingClientRect() {{ return {{ left: 100, top: 40, right: 200, bottom: 64, width: 100, height: 24 }}; }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

const docListeners = {{}};
const winListeners = {{}};
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.window = {{
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener(ev, fn) {{ (winListeners[ev] ||= []).push(fn); }},
  removeEventListener() {{}},
}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}} }},
  activeElement: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  addEventListener(ev, fn) {{ (docListeners[ev] ||= []).push(fn); }},
  removeEventListener() {{}},
}};

reg("nav", "session-list");
const shelfEl = reg("section", "agents-shelf");
const workspaceEl = reg("div", "workspace-view");
const bpViewEl = reg("section", "blueprints-view");
bpViewEl.hidden = true;
const launchModal = reg("div", "blueprint-launch-modal");
launchModal.hidden = true;
reg("div", "blueprint-editor-modal").hidden = true;
reg("div", "blueprint-import-modal").hidden = true;

const storeMod = await import({json.dumps(store_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});
const panesMod = await import({json.dumps(panes_uri)});
const headerMod = await import({json.dumps(header_uri)});
const bpMod = await import({json.dumps(blueprints_uri)});

panesMod.registerPaneSlots({{
  header: headerMod.mountHeader,
  draftHeader: headerMod.mountDraftHeader,
}});

const launchedCalls = [];
let bpCtrl = null;
const actions = {{
  ws: {{ call: async () => ({{}}) }},
  focusPane: (idx) => storeMod.setFocusedPane(idx),
  splitPane: () => storeMod.splitPane(null),
  closePane: (idx) => storeMod.closePane(idx),
  assignSessionToPane: (idx, sid) => storeMod.setPaneSession(idx, sid),
  openDraftInFolder: (f) => storeMod.openDraftInFolder(f),
  openBlueprintsView: () => storeMod.setView("blueprints"),
  openBlueprintLaunch: (bp, ctx) => bpCtrl.openLaunchModal(bp, ctx),
  openBlueprintPicker: (ctx) => bpCtrl.openQuickPicker(ctx),
  loadBlueprints: async () => ({{ blueprints: storeMod.store.blueprints, warnings: [] }}),
  launchBlueprint: async (params, placementOpts) => {{
    launchedCalls.push({{ params, placementOpts }});
    return {{ session_id: "s-new", incarnation: 1, sent_starter: Boolean(params.auto_send) }};
  }},
}};

storeMod.setHarnesses({{
  harnesses: {{
    fake: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "fake-fast", choices: [{{ value: "fake-fast", label: "Fake Fast" }}] }},
        {{ name: "effort", value: "high", choices: [{{ value: "low", label: "Low" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "default", choices: [{{ value: "default", label: "Default" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
  }},
  default_harness: "fake",
}});
storeMod.setBlueprints({{
  blueprints: [
    {{
      id: "builtin:code-reviewer",
      name: "code-reviewer",
      source: "builtin",
      display_title: "Code Reviewer",
      tagline: "Sharp review of your git diff",
      avatar: {{ kind: "icon", value: "shield", color: "emerald" }},
      harness: "fake",
      effort: "high",
      mode: "plan",
      read_only: true,
      inputs: [
        {{ name: "scope", label: "Review scope", type: "text", required: true, default: "git diff", placeholder: "" }},
      ],
      starter_prompt: "Review {{{{scope}}}}",
    }},
    {{
      id: "repo:qa-bot",
      name: "qa-bot",
      source: "repo",
      display_title: "QA Bot",
      tagline: "Repo QA helper",
      avatar: {{ kind: "emoji", value: "🧪", color: "amber" }},
      inputs: [],
      starter_prompt: "",
    }},
  ],
  warnings: [],
  folder: "E:\\\\dev\\\\sample-repo",
}});
storeMod.setSessions([
  {{
    session_id: "s1",
    folder: "E:\\\\dev\\\\sample-repo",
    title: "Main Work",
    harness: "fake",
    state: "idle",
    model: "fake-fast",
  }},
]);
storeMod.setPaneSession(0, "s1");

const sessionsCtrl = sessionsMod.initSessions(actions);
const panesCtrl = panesMod.initPanes(actions);
bpCtrl = bpMod.initBlueprints(bpViewEl, actions);

sessionsCtrl.render();
panesCtrl.render();

// 1. Agents shelf renders built-in + repo chips and collapsible toggle works
const chips = shelfEl.querySelectorAll(".agent-chip");
if (chips.length !== 2) throw new Error("Expected 2 chips in Agents shelf, got " + chips.length);
const reviewerChip = chips[0];
const dtData = new Map();
const dataTransfer = {{
  types: [],
  effectAllowed: "",
  dropEffect: "",
  setData(k, v) {{ dtData.set(k, v); if (!this.types.includes(k)) this.types.push(k); }},
  getData(k) {{ return dtData.get(k) || ""; }},
}};

// 2. Drag blueprint chip onto live pane -> overlay shows "Drop to run Code Reviewer in sample-repo"
reviewerChip.dispatch("dragstart", {{ dataTransfer }});
const paneEl = workspaceEl.querySelector(".pane");
if (!paneEl) throw new Error("Missing mounted pane");
paneEl.dispatch("dragenter", {{ dataTransfer }});
paneEl.dispatch("dragover", {{ dataTransfer }});
const overlay = paneEl.querySelector(".pane-bp-drop-overlay");
if (!overlay || !overlay.textContent.includes("Drop to run Code Reviewer in sample-repo")) {{
  throw new Error("Missing or wrong Blueprint Drop Overlay: " + (overlay ? overlay.textContent : "none"));
}}

// 3. Drop onto live pane -> opens Launch Blueprint sheet with folder, parentSessionId & side-by-side default
paneEl.dispatch("drop", {{ dataTransfer }});
if (launchModal.hidden) throw new Error("Launch modal did not open on blueprint drop");
if (!launchModal.textContent.includes("Fresh session · linked to Main Work")) {{
  throw new Error("Expected linked parent-session badge in Launch modal");
}}
const launchBtn = launchModal.querySelectorAll("button").find((b) => b.textContent === "Launch");
if (!launchBtn) throw new Error("Missing Launch submit button");
await launchBtn.click();
if (launchedCalls.length !== 1) throw new Error("Expected 1 launchBlueprint call");
const call = launchedCalls[0];
if (
  call.params.blueprint_id !== "builtin:code-reviewer" ||
  call.params.folder !== "E:\\\\dev\\\\sample-repo" ||
  call.params.parent_session_id !== "s1" ||
  call.params.inputs.scope !== "git diff" ||
  call.params.auto_send !== true ||
  call.placementOpts.placement !== "split"
) {{
  throw new Error("Unexpected launch call payload: " + JSON.stringify(call));
}}

// 4. Live pane header "Run agent…" button opens Quick Picker -> clicking QA Bot opens Launch sheet
const runAgentBtn = paneEl.querySelector(".pane-run-agent-btn");
if (!runAgentBtn) throw new Error("Missing Run agent… button in live pane header");
runAgentBtn.click();
const picker = body.querySelector(".bp-quick-picker");
if (!picker) throw new Error("Quick blueprint picker did not open");
const pickerItems = picker.querySelectorAll(".bp-picker-item");
if (pickerItems.length !== 2) throw new Error("Expected 2 items in quick picker, got " + pickerItems.length);
pickerItems[1].click();
if (body.querySelector(".bp-quick-picker")) throw new Error("Quick picker did not close on selection");
if (launchModal.hidden || !launchModal.textContent.includes("Launch QA Bot")) {{
  throw new Error("Launch modal did not open for QA Bot");
}}

// 5. Collapsing Agents shelf hides chips and persists
const toggleBtn = shelfEl.querySelector(".agents-shelf-toggle");
toggleBtn.click();
if (!shelfEl.classList.contains("collapsed") || shelfEl.querySelectorAll(".agent-chip").length !== 0) {{
  throw new Error("Agents shelf did not collapse cleanly");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"Task 8 DOM integration test failed:\n{proc.stdout}\n{proc.stderr}"


def test_task9_orbital_animations_active_banner_and_draft_blueprint_picker():
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    assert "@keyframes bp-orbit-spin" in css_text
    assert "@keyframes agent-banner-scan" in css_text
    assert '.bp-avatar.is-active .bp-avatar-ring' in css_text
    assert '[data-theme="light"] .bp-avatar' in css_text
    assert '[data-theme="paper"] .bp-avatar' in css_text
    assert '[data-theme="colorblind"] .bp-avatar.is-active .bp-avatar-ring' in css_text

    reduced_idx = css_text.find("@media (prefers-reduced-motion: reduce)")
    assert reduced_idx != -1
    reduced_block = css_text[reduced_idx:]
    assert ".bp-avatar.is-active .bp-avatar-ring" in reduced_block
    assert ".agent-banner.is-running .agent-banner-scan" in reduced_block

    # Verify app.js dispatches launch_blueprint when a draft pane has blueprintId set
    app_js = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    assert 'ws.call("launch_blueprint"' in app_js
    assert "draft.blueprintId" in app_js

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    avatar_uri = (GUI_DIR / "js" / "avatar.js").as_uri()
    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()
    panes_uri = (GUI_DIR / "js" / "panes.js").as_uri()
    header_uri = (GUI_DIR / "js" / "header.js").as_uri()
    chat_uri = (GUI_DIR / "js" / "chat.js").as_uri()
    composer_uri = (GUI_DIR / "js" / "composer.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  const attrM = s.match(/^([a-z0-9_-]*)\\[([a-z0-9_-]+)=["']?([^"'\\]]+)["']?\\]$/i);
  if (attrM) {{
    const [, tag, attr, val] = attrM;
    if (tag && el.tagName.toLowerCase() !== tag.toLowerCase()) return false;
    if (attr.startsWith("data-")) {{
      const dk = attr.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      return el.dataset[dk] === val || el.attrs[attr] === val;
    }}
    return el.attrs[attr] === val;
  }}
  if (s.startsWith(".")) {{
    return s.slice(1).split(".").every((c) => el.classList.contains(c));
  }}
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.value = "";
    this.checked = false;
    this.title = "";
    this.placeholder = "";
    this.scrollTop = 0;
    this.scrollHeight = 200;
    this.clientHeight = 200;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get firstChild() {{ return this.children[0] || null; }}
  get firstElementChild() {{ return this.children[0] || null; }}
  get lastElementChild() {{ return this.children[this.children.length - 1] || null; }}
  get isConnected() {{
    let p = this;
    while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
    return false;
  }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join("");
  }}
  append(...all) {{ all.forEach((c) => this.appendChild(c)); }}
  appendChild(c) {{
    if (c.isFrag) {{
      for (const ch of c.children) this.appendChild(ch);
      return c;
    }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    if (this.tagName === "SELECT" && c.tagName === "OPTION" && c.selected) {{
      this.value = c.value;
    }}
    return c;
  }}
  insertBefore(c, ref) {{
    if (c.parentNode) c.remove();
    const idx = ref ? this.children.indexOf(ref) : -1;
    c.parentNode = this;
    if (idx === -1) this.children.push(c);
    else this.children.splice(idx, 0, c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const idx = this.parentNode.children.indexOf(this);
    if (idx !== -1) this.parentNode.children.splice(idx, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (!this.listeners[ev]) return;
    this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  focus() {{ globalThis.document.activeElement = this; }}
  select() {{}}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

globalThis.Node = {{ TEXT_NODE: 3 }};
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.window = {{
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener() {{}},
  removeEventListener() {{}},
}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}} }},
  activeElement: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
  addEventListener() {{}},
  removeEventListener() {{}},
}};

const listEl = reg("nav", "session-list");
reg("section", "agents-shelf");
const workspaceEl = reg("div", "workspace-view");

const avatarMod = await import({json.dumps(avatar_uri)});
const storeMod = await import({json.dumps(store_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});
const panesMod = await import({json.dumps(panes_uri)});
const headerMod = await import({json.dumps(header_uri)});
const chatMod = await import({json.dumps(chat_uri)});
const composerMod = await import({json.dumps(composer_uri)});

// 1. isActiveAgentState & deriveAgentTelemetry
if (!avatarMod.isActiveAgentState("starting") || !avatarMod.isActiveAgentState("working") || avatarMod.isActiveAgentState("idle") || avatarMod.isActiveAgentState("waiting")) {{
  throw new Error("Bad isActiveAgentState semantics");
}}

const tRead = chatMod.deriveAgentTelemetry(
  {{ records: [{{ kind: "tool_started", data: {{ name: "Read", shape: "read", input: {{ file_path: "E:/dev/bridge/player.py" }} }}, _toolState: {{ status: "running" }} }}] }},
  {{ state: "working" }}
);
if (tRead.mode !== "expanded" || !tRead.running || tRead.text !== "Reading player.py…") {{
  throw new Error("Bad Read telemetry: " + JSON.stringify(tRead));
}}

const tBash = chatMod.deriveAgentTelemetry(
  {{ records: [{{ kind: "tool_started", data: {{ name: "Bash", shape: "shell", input: {{ command: "git diff --stat" }} }}, _toolState: {{ status: "running" }} }}] }},
  {{ state: "working" }}
);
if (tBash.text !== "Running git diff --stat…") {{
  throw new Error("Bad Bash telemetry: " + JSON.stringify(tBash));
}}

const tIdle = chatMod.deriveAgentTelemetry(
  {{
    records: [
      {{ kind: "tool_started", data: {{ name: "Read" }}, _toolState: {{ status: "done" }} }},
      {{ kind: "tool_started", data: {{ name: "Bash" }}, _toolState: {{ status: "done" }} }},
    ],
  }},
  {{ state: "idle" }}
);
if (tIdle.mode !== "collapsed" || tIdle.running || tIdle.text !== "Ready · 2 steps") {{
  throw new Error("Bad idle telemetry: " + JSON.stringify(tIdle));
}}

// 2. Mount live blueprint session: sidebar avatar, header orbital settle in place, Active Agent Banner
panesMod.registerPaneSlots({{
  header: headerMod.mountHeader,
  draftHeader: headerMod.mountDraftHeader,
  chat: chatMod.mountChat,
  composer: composerMod.mountComposer,
  draftComposer: composerMod.mountDraftComposer,
}});

const draftSends = [];
const actions = {{
  ws: {{ call: async () => ({{}}) }},
  focusPane: (i) => storeMod.setFocusedPane(i),
  splitPane: () => storeMod.splitPane(null),
  closePane: (i) => storeMod.closePane(i),
  openDraftInFolder: (f) => storeMod.openDraftInFolder(f),
  createAndSendFromDraft: async (paneIdx, draft, text, atts) => {{
    draftSends.push({{ paneIdx, draft, text, atts }});
  }},
}};

storeMod.setHarnesses({{
  harnesses: {{
    claude: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "sonnet", choices: [{{ value: "sonnet", label: "Sonnet" }}] }},
        {{ name: "effort", value: "medium", choices: [{{ value: "low", label: "Low" }}, {{ value: "medium", label: "Medium" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "auto", choices: [{{ value: "default", label: "Default" }}, {{ value: "acceptEdits", label: "Accept edits" }}, {{ value: "auto", label: "Auto" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
    agy: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "gemini-4-hydrogen", choices: [{{ value: "gemini-4-hydrogen", label: "Hydrogen" }}] }},
        {{ name: "effort", value: "medium", choices: [{{ value: "low", label: "Low" }}, {{ value: "medium", label: "Medium" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "default", choices: [{{ value: "default", label: "Default" }}, {{ value: "accept-edits", label: "Accept edits" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});

const reviewerBp = {{
  id: "builtin:code-reviewer",
  name: "code-reviewer",
  source: "builtin",
  display_title: "Code Reviewer",
  tagline: "Sharp second pair of eyes on your git diff",
  avatar: {{ kind: "icon", value: "shield", color: "emerald" }},
  harness: "agy",
  effort: "high",
  mode: "acceptEdits",
  read_only: false,
}};
const promptifyBp = {{
  id: "builtin:promptify",
  name: "promptify",
  source: "builtin",
  display_title: "Promptify",
  tagline: "Turn brain dumps into grounded prompts",
  avatar: {{ kind: "icon", value: "spark", color: "cyan" }},
  harness: "claude",
  effort: "high",
  mode: "plan",
  read_only: true,
}};
storeMod.setBlueprints({{ blueprints: [promptifyBp, reviewerBp], warnings: [], folder: "E:\\\\dev\\\\bridge" }});

const bpSessionSummary = {{
  session_id: "s-bp",
  folder: "E:\\\\dev\\\\bridge",
  title: "Code Reviewer · bridge",
  harness: "agy",
  state: "working",
  model: "gemini-4-hydrogen",
  blueprint: {{
    id: "builtin:code-reviewer",
    name: "code-reviewer",
    title: "Code Reviewer",
    tagline: "Sharp second pair of eyes on your git diff",
    source: "builtin",
    avatar: {{ kind: "icon", value: "shield", color: "emerald" }},
    output_kind: "report",
  }},
}};
storeMod.setSessions([bpSessionSummary]);
storeMod.applyRecord("s-bp", {{
  seq: 1,
  kind: "tool_started",
  data: {{ tool_id: "t1", name: "Bash", shape: "shell", input: {{ command: "git diff" }} }},
}});
storeMod.setPaneSession(0, "s-bp");

const sessionsCtrl = sessionsMod.initSessions(actions);
const panesCtrl = panesMod.initPanes(actions);
sessionsCtrl.render();
panesCtrl.render();

const sideAv = listEl.querySelector(".session-bp-avatar");
if (!sideAv || !sideAv.classList.contains("is-active")) {{
  throw new Error("Expected active orbital blueprint avatar in sidebar session row");
}}

const paneEl = workspaceEl.querySelector(".pane");
const hdrAv = paneEl.querySelector(".pane-bp-avatar");
if (!hdrAv || !hdrAv.classList.contains("is-active")) {{
  throw new Error("Expected active orbital blueprint avatar in live pane header");
}}

const banner = paneEl.querySelector(".agent-banner");
if (!banner || !banner.classList.contains("is-running") || banner.classList.contains("is-collapsed")) {{
  throw new Error("Expected expanded running Active Agent Banner");
}}
if (!banner.textContent.includes("Running git diff…")) {{
  throw new Error("Expected live tool telemetry in banner, got: " + banner.textContent);
}}

// Transition to waiting -> sidebar keeps ! beacon alongside avatar
storeMod.setSessions([{{ ...bpSessionSummary, state: "waiting" }}]);
sessionsCtrl.render();
panesCtrl.render();
if (!listEl.querySelector(".state-icon") || !listEl.querySelector(".session-bp-avatar")) {{
  throw new Error("Waiting blueprint session must preserve ! state icon alongside avatar");
}}

// Transition to idle -> orbital ring settles IN PLACE (same header avatar & banner nodes)
storeMod.applyRecord("s-bp", {{ seq: 2, kind: "tool_updated", data: {{ tool_id: "t1", status: "done", output: "ok" }} }});
storeMod.setSessions([{{ ...bpSessionSummary, state: "idle" }}]);
sessionsCtrl.render();
panesCtrl.render();
if (paneEl.querySelector(".pane-bp-avatar") !== hdrAv || hdrAv.classList.contains("is-active")) {{
  throw new Error("Header avatar should settle in place without remounting");
}}
if (paneEl.querySelector(".agent-banner") !== banner || !banner.classList.contains("is-collapsed") || banner.classList.contains("is-running")) {{
  throw new Error("Active Agent Banner should collapse cleanly when idle");
}}

// 3. Draft pane Blueprint <select> + quick-launch chips + first-message dispatch
storeMod.openDraftInFolder("E:\\\\dev\\\\bridge");
panesCtrl.render();
const draftPaneEl = workspaceEl.querySelectorAll(".pane")[1];
const bpSel = draftPaneEl.querySelector('select[data-control="draft-blueprint"]');
if (!bpSel) throw new Error("Missing Blueprint <select> in draft pane header");
const quickChips = draftPaneEl.querySelectorAll(".draft-bp-chip");
if (quickChips.length !== 2) throw new Error("Expected 2 quick-launch blueprint chips in draft stage");

// Clicking Code Reviewer chip pre-applies harness=agy, effort=high, normalized mode=accept-edits
quickChips[1].click();
panesCtrl.render();
const updatedDraft = storeMod.store.panes[1].draft;
if (
  updatedDraft.blueprintId !== "builtin:code-reviewer" ||
  updatedDraft.harness !== "agy" ||
  updatedDraft.options.effort !== "high" ||
  updatedDraft.options.mode !== "accept-edits"
) {{
  throw new Error("Blueprint draft pre-apply mismatch: " + JSON.stringify(updatedDraft));
}}
const ta = draftPaneEl.querySelector(".composer-textarea");
if (!ta || !ta.placeholder.includes("Code Reviewer")) {{
  throw new Error("Draft composer placeholder did not reflect selected blueprint: " + (ta ? ta.placeholder : "none"));
}}

// First message send passes blueprintId to createAndSendFromDraft
ta.value = "Inspect the pane drag handlers";
const sendBtn = draftPaneEl.querySelector(".composer-input-row").querySelectorAll("button")[0];
await sendBtn.click();
if (draftSends.length !== 1 || draftSends[0].draft.blueprintId !== "builtin:code-reviewer" || draftSends[0].text !== "Inspect the pane drag handlers") {{
  throw new Error("Draft send did not pass blueprintId cleanly: " + JSON.stringify(draftSends));
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"Task 9 DOM/animation integration test failed:\n{proc.stdout}\n{proc.stderr}"


def test_task10_promptify_card_universal_handoff_and_modal():
    html_text = (GUI_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="handoff-modal"' in html_text

    app_js = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    assert "initHandoff" in app_js
    assert "setComposerTextIn" in app_js
    assert "handoffToFreshSession" in app_js

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    md_uri = (GUI_DIR / "js" / "markdown.js").as_uri()
    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    chat_uri = (GUI_DIR / "js" / "chat.js").as_uri()
    panes_uri = (GUI_DIR / "js" / "panes.js").as_uri()
    composer_uri = (GUI_DIR / "js" / "composer.js").as_uri()
    handoff_uri = (GUI_DIR / "js" / "handoff.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  const attrM = s.match(/^([a-z0-9_-]*)\\[([a-z0-9_-]+)=["']?([^"'\\]]+)["']?\\]$/i);
  if (attrM) {{
    const [, tag, attr, val] = attrM;
    if (tag && el.tagName.toLowerCase() !== tag.toLowerCase()) return false;
    if (attr.startsWith("data-")) {{
      const dk = attr.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      return el.dataset[dk] === val || el.attrs[attr] === val;
    }}
    return el.attrs[attr] === val;
  }}
  if (s.startsWith(".")) {{
    return s.slice(1).split(".").every((c) => el.classList.contains(c));
  }}
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.title = "";
    this.placeholder = "";
    this.scrollTop = 0;
    this.scrollHeight = 160;
    this.clientHeight = 160;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get firstChild() {{ return this.children[0] || null; }}
  get lastElementChild() {{ return this.children[this.children.length - 1] || null; }}
  get isConnected() {{
    let p = this;
    while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
    return false;
  }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  append(...all) {{ all.forEach((c) => this.appendChild(c)); }}
  appendChild(c) {{
    if (c.isFrag) {{
      for (const ch of c.children) this.appendChild(ch);
      return c;
    }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    if (this.tagName === "SELECT" && c.tagName === "OPTION" && c.selected) {{
      this.value = c.value;
    }}
    return c;
  }}
  insertBefore(c, ref) {{
    if (c.parentNode) c.remove();
    const idx = ref ? this.children.indexOf(ref) : -1;
    c.parentNode = this;
    if (idx === -1) this.children.push(c);
    else this.children.splice(idx, 0, c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const idx = this.parentNode.children.indexOf(this);
    if (idx !== -1) this.parentNode.children.splice(idx, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (!this.listeners[ev]) return;
    this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  focus() {{ globalThis.document.activeElement = this; }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (c.nodeType === 1) {{
          if (matchesSimple(c, sel)) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

const copied = [];
Object.defineProperty(globalThis, "navigator", {{
  configurable: true,
  value: {{
    clipboard: {{
      writeText: async (t) => {{ copied.push(t); }},
    }},
  }},
}});
globalThis.Node = {{ TEXT_NODE: 3 }};
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.window = {{
  innerWidth: 1280,
  innerHeight: 800,
  addEventListener() {{}},
  removeEventListener() {{}},
}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}} }},
  activeElement: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
  addEventListener() {{}},
  removeEventListener() {{}},
}};

const workspaceEl = reg("div", "workspace-view");
const handoffModal = reg("div", "handoff-modal");
handoffModal.hidden = true;

const mdMod = await import({json.dumps(md_uri)});
const storeMod = await import({json.dumps(store_uri)});
const chatMod = await import({json.dumps(chat_uri)});
const panesMod = await import({json.dumps(panes_uri)});
const composerMod = await import({json.dumps(composer_uri)});
const handoffMod = await import({json.dumps(handoff_uri)});

// 1. renderMarkdown: ```bridge-prompt always renders Ready-to-Launch card; ```prompt only when promptOutput===true
const handedOff = [];
const bpSrc = "Intro\\n\\n```bridge-prompt\\n# Objective\\nBuild feature X\\n```";
const bpHost = new El("div");
bpHost.appendChild(mdMod.renderMarkdown(bpSrc, {{ onHandoff: (t) => handedOff.push(t) }}));
const bpCard = bpHost.querySelector(".md-prompt-card");
if (!bpCard || !bpCard.textContent.includes("Ready-to-Launch Prompt")) {{
  throw new Error("Expected .md-prompt-card for ```bridge-prompt");
}}
if (!bpCard.querySelector("h1") || !bpCard.textContent.includes("Build feature X")) {{
  throw new Error("Expected rendered prompt body inside .md-prompt-card");
}}
await bpCard.querySelector(".md-prompt-copy-btn").click();
if (copied[0] !== "# Objective\\nBuild feature X") {{
  throw new Error("Copy button did not copy raw prompt text: " + JSON.stringify(copied));
}}
bpCard.querySelector(".md-prompt-launch-btn").click();
if (handedOff[0] !== "# Objective\\nBuild feature X") {{
  throw new Error("Launch button did not pass raw prompt text to onHandoff: " + JSON.stringify(handedOff));
}}

// ON-008: ```prompt renders a Ready-to-Launch card in ANY session (not just promptOutput:true)
const plainPromptHost = new El("div");
plainPromptHost.appendChild(mdMod.renderMarkdown("```prompt\\nHello prompt\\n```", {{ onHandoff: (t) => handedOff.push(t) }}));
if (!plainPromptHost.querySelector(".md-prompt-card")) {{
  throw new Error("```prompt in any session must render .md-prompt-card (ON-008)");
}}

// ```prompt WITH promptOutput:true renders a Ready-to-Launch card
const pfPromptHost = new El("div");
pfPromptHost.appendChild(mdMod.renderMarkdown("```prompt\\nHello promptify\\n```", {{ promptOutput: true, onHandoff: (t) => handedOff.push(t) }}));
const pfCard = pfPromptHost.querySelector(".md-prompt-card");
if (!pfCard) throw new Error("```prompt with promptOutput:true must render .md-prompt-card");
pfCard.querySelector(".md-prompt-launch-btn").click();
if (handedOff[1] !== "Hello promptify") {{
  throw new Error("promptOutput card did not pass prompt text: " + JSON.stringify(handedOff));
}}

// 2. Full Promptify chat -> Ready-to-Launch card + universal footer -> Handoff modal -> panesCtrl.setComposerTextIn
storeMod.setHarnesses({{
  harnesses: {{
    claude: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "sonnet", choices: [{{ value: "sonnet", label: "Sonnet" }}, {{ value: "haiku", label: "Haiku" }}] }},
        {{ name: "effort", value: "medium", choices: [{{ value: "low", label: "Low" }}, {{ value: "medium", label: "Medium" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "auto", choices: [{{ value: "default", label: "Default" }}, {{ value: "acceptEdits", label: "Accept edits" }}, {{ value: "auto", label: "Auto" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
    agy: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "gemini-4-hydrogen", choices: [{{ value: "gemini-4-hydrogen", label: "Hydrogen" }}] }},
        {{ name: "effort", value: "medium", choices: [{{ value: "low", label: "Low" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "default", choices: [{{ value: "default", label: "Default" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});

storeMod.setBlueprints({{
  blueprints: [
    {{
      id: "builtin:promptify",
      name: "promptify",
      source: "builtin",
      display_title: "Promptify",
      tagline: "Turn brain dumps into grounded prompts",
      avatar: {{ kind: "icon", value: "spark", color: "cyan" }},
      effort: "high",
      mode: "plan",
      read_only: true,
      output_kind: "prompt",
    }},
    {{
      id: "builtin:code-reviewer",
      name: "code-reviewer",
      source: "builtin",
      display_title: "Code Reviewer",
      tagline: "Review diff",
      avatar: {{ kind: "icon", value: "shield", color: "emerald" }},
      harness: "agy",
      effort: "high",
      mode: "plan",
      read_only: true,
      output_kind: "report",
    }},
  ],
  warnings: [],
  folder: "E:\\\\dev\\\\bridge",
}});

const handoffSubmissions = [];
let handoffCtrl = null;
const actions = {{
  ws: {{ call: async () => ({{}}) }},
  focusPane: (i) => storeMod.setFocusedPane(i),
  splitPane: () => storeMod.splitPane(null),
  closePane: (i) => storeMod.closePane(i),
  openHandoffModal: (ctx) => handoffCtrl.openHandoffModal(ctx),
  handoffToFreshSession: async (params, placementOpts) => {{
    handoffSubmissions.push({{ params, placementOpts }});
    return {{ session_id: "s-fresh", incarnation: 1 }};
  }},
}};

panesMod.registerPaneSlots({{
  chat: chatMod.mountChat,
  composer: composerMod.mountComposer,
  draftComposer: composerMod.mountDraftComposer,
}});

storeMod.setSessions([
  {{
    session_id: "s-pf",
    folder: "E:\\\\dev\\\\bridge",
    title: "Promptify · bridge",
    harness: "claude",
    state: "idle",
    model: "sonnet",
    blueprint: {{
      id: "builtin:promptify",
      name: "promptify",
      title: "Promptify",
      source: "builtin",
      avatar: {{ kind: "icon", value: "spark", color: "cyan" }},
      output_kind: "prompt",
    }},
  }},
]);
storeMod.applyRecord("s-pf", {{
  seq: 1,
  kind: "text",
  data: {{ message_id: "m1", text: "Here is your prompt:\\n\\n```prompt\\n# Objective\\nShip handoff\\n```" }},
}});
storeMod.setPaneSession(0, "s-pf");

handoffCtrl = handoffMod.initHandoff(actions);
const panesCtrl = panesMod.initPanes(actions);
panesCtrl.render();

const paneEl = workspaceEl.querySelector(".pane");
// Verify Promptify session rendered ```prompt as Ready-to-Launch card
const chatCard = paneEl.querySelector(".md-prompt-card");
if (!chatCard) throw new Error("Promptify chat did not render ```prompt as .md-prompt-card");

// Verify universal message footer exists on assistant message
const msgFooter = paneEl.querySelector(".msg-assistant-actions");
if (!msgFooter || !msgFooter.querySelector(".msg-action-copy") || !msgFooter.querySelector(".msg-action-handoff")) {{
  throw new Error("Missing universal assistant message footer action bar");
}}

// Click Ready-to-Launch card Launch button -> opens Handoff modal
chatCard.querySelector(".md-prompt-launch-btn").click();
if (handoffModal.hidden || !handoffCtrl.hasOpenModal()) {{
  throw new Error("Handoff modal did not open from Ready-to-Launch card");
}}
if (!handoffModal.textContent.includes("Fresh session · linked to Promptify · bridge")) {{
  throw new Error("Missing parent session link pill in Handoff modal");
}}
const ta = handoffModal.querySelector(".handoff-prompt-textarea");
if (!ta || ta.value !== "# Objective\\nShip handoff") {{
  throw new Error("Handoff modal prompt textarea mismatch: " + (ta ? ta.value : "none"));
}}

// Plain session defaults must use normal coding mode (auto), NOT Promptify's plan mode
const modeSel = handoffModal.querySelector('select[data-option="mode"]');
if (!modeSel || modeSel.value !== "auto") {{
  throw new Error("Expected plain coding session mode 'auto', got: " + (modeSel ? modeSel.value : "none"));
}}

// Edit prompt and click Start & send now
ta.value = "# Objective\\nShip handoff cleanly";
await handoffModal.querySelector(".handoff-btn-send").click();
if (handoffSubmissions.length !== 1) throw new Error("Expected 1 handoff submission");
const sub1 = handoffSubmissions[0];
if (
  sub1.params.folder !== "E:\\\\dev\\\\bridge" ||
  sub1.params.harness !== "claude" ||
  sub1.params.blueprintId !== null ||
  sub1.params.parentSessionId !== "s-pf" ||
  sub1.params.promptText !== "# Objective\\nShip handoff cleanly" ||
  sub1.params.sendNow !== true ||
  sub1.placementOpts.placement !== "split" ||
  !handoffModal.hidden
) {{
  throw new Error("Unexpected Start & send now submission: " + JSON.stringify(sub1));
}}

// Click universal footer Hand off button -> select Blueprint + Replace this pane -> Start & open in composer
msgFooter.querySelector(".msg-action-handoff").click();
if (handoffModal.hidden) throw new Error("Universal handoff button did not open Handoff modal");
const bpSel = handoffModal.querySelector('select[data-control="handoff-blueprint"]');
bpSel.value = "builtin:code-reviewer";
bpSel.dispatch("change");
const replaceBtn = handoffModal.querySelector('button[data-placement="current"]');
replaceBtn.click();
await handoffModal.querySelector(".handoff-btn-compose").click();
if (handoffSubmissions.length !== 2) throw new Error("Expected 2 handoff submissions");
const sub2 = handoffSubmissions[1];
if (
  sub2.params.blueprintId !== "builtin:code-reviewer" ||
  sub2.params.harness !== "agy" ||
  sub2.params.options.mode !== "plan" ||
  sub2.params.sendNow !== false ||
  sub2.placementOpts.placement !== "current" ||
  !sub2.params.promptText.includes("Here is your prompt:")
) {{
  throw new Error("Unexpected Start & open in composer submission: " + JSON.stringify(sub2));
}}

// 3. panesCtrl.setComposerTextIn populates & focuses mounted pane composer
panesCtrl.setComposerTextIn(0, "Pre-filled handoff prompt");
const paneTa = paneEl.querySelector(".composer-textarea");
if (!paneTa || paneTa.value !== "Pre-filled handoff prompt" || globalThis.document.activeElement !== paneTa) {{
  throw new Error("panesCtrl.setComposerTextIn did not populate and focus pane composer");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"Task 10 Promptify/Handoff DOM test failed:\n{proc.stdout}\n{proc.stderr}"


def test_task10b_delete_single_pane_close_model_labels_and_question_grid():
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    assert "@container question-card (min-width: 560px)" in css_text
    assert ".question-grid.multi-question" in css_text
    assert "@container question-block (min-width: 340px)" in css_text
    assert ".question-options.opts-grid" in css_text
    assert ".resume-bar-actions" in css_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()
    panes_uri = (GUI_DIR / "js" / "panes.js").as_uri()
    header_uri = (GUI_DIR / "js" / "header.js").as_uri()
    composer_uri = (GUI_DIR / "js" / "composer.js").as_uri()
    cards_uri = (GUI_DIR / "js" / "cards.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) {{
    return s.slice(1).split(".").every((c) => el.classList.contains(c));
  }}
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.title = "";
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get isConnected() {{
    let p = this;
    while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
    return false;
  }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.isFrag) {{
      for (const ch of c.children) this.appendChild(ch);
      return c;
    }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const idx = this.parentNode.children.indexOf(this);
    if (idx !== -1) this.parentNode.children.splice(idx, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (!this.listeners[ev]) return;
    this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  focus() {{ globalThis.document.activeElement = this; }}
  getBoundingClientRect() {{ return {{ left: 20, top: 20, right: 120, bottom: 44, width: 100, height: 24 }}; }}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (c.nodeType === 1) {{
          if (matchesSimple(c, sel)) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

let confirmReturn = true;
const confirmPrompts = [];
globalThis.Node = {{ TEXT_NODE: 3 }};
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.requestAnimationFrame = (fn) => fn();
globalThis.window = {{
  innerWidth: 1280,
  innerHeight: 800,
  confirm(msg) {{ confirmPrompts.push(msg); return confirmReturn; }},
  addEventListener() {{}},
  removeEventListener() {{}},
}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}} }},
  activeElement: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
  addEventListener() {{}},
  removeEventListener() {{}},
}};

const listEl = reg("nav", "session-list");
reg("section", "agents-shelf");
const workspaceEl = reg("div", "workspace-view");

const storeMod = await import({json.dumps(store_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});
const panesMod = await import({json.dumps(panes_uri)});
const headerMod = await import({json.dumps(header_uri)});
const composerMod = await import({json.dumps(composer_uri)});
const cardsMod = await import({json.dumps(cards_uri)});

// 1. Friendly model labels + settings.model_aliases
storeMod.setHarnesses({{
  absent: {{ claude: {{ name: "Claude Code" }}, codex: {{ name: "Codex" }}, opencode: {{ name: "OpenCode" }}, vibe: {{ name: "Mistral Vibe" }}, agy: {{ name: "Antigravity" }} }},
  harnesses: {{
    claude: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "opus", choices: [{{ value: "opus", label: "Opus 5.5" }}, {{ value: "sonnet", label: "Sonnet 5.5" }}] }},
      ],
    }},
    agy: {{
      capabilities: {{ images: true }},
      options: [
        {{ name: "model", value: "gemini-4-hydrogen", choices: [{{ value: "gemini-4-hydrogen", label: "Gemini 4 Hydrogen" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});

if (storeMod.formatModelLabel("claude", "opus") !== "Opus 5.5") {{
  throw new Error("Expected cached Claude label 'Opus 5.5', got " + storeMod.formatModelLabel("claude", "opus"));
}}
if (storeMod.formatModelLabel("claude", "claude-opus-5-5") !== "Opus 5.5") {{
  throw new Error("Expected fallback Claude prettifier 'Opus 5.5', got " + storeMod.formatModelLabel("claude", "claude-opus-5-5"));
}}
if (storeMod.formatModelLabel("agy", "gemini-4-neon") !== "Gemini 4 Neon") {{
  throw new Error("Expected fallback Gemini prettifier 'Gemini 4 Neon', got " + storeMod.formatModelLabel("agy", "gemini-4-neon"));
}}
storeMod.setSettings({{
  saved_folders: [{{ path: "E:\\\\dev\\\\bridge", collapsed: false }}],
  model_aliases: {{ "gemini-4-hydrogen": "Hydrogen", "claude:opus": "Opus Prime" }},
}});
if (storeMod.formatModelLabel("agy", "gemini-4-hydrogen") !== "Hydrogen") {{
  throw new Error("Expected model_aliases override 'Hydrogen'");
}}
if (storeMod.formatModelLabel("claude", "opus") !== "Opus Prime") {{
  throw new Error("Expected harness-scoped model_aliases override 'Opus Prime'");
}}
const slSegs = composerMod.formatStatuslineSegments({{
  folder: "E:\\\\dev\\\\bridge",
  harness: "agy",
  model: "gemini-4-hydrogen",
  effort: "low",
  isDraft: true,
}});
const slModel = slSegs.find((s) => s.kind === "model");
if (!slModel || slModel.text !== "Hydrogen" || !slModel.title.includes("gemini-4-hydrogen")) {{
  throw new Error("Statusline did not format model label cleanly: " + JSON.stringify(slModel));
}}

// 2. Sidebar delete session (live confirms; stopped deletes directly) + folder cleanup (saved & other)
const deletedSessions = [];
const deletedFolders = [];
const closedPanes = [];
const actions = {{
  ws: {{ call: async () => ({{}}) }},
  focusPane: (i) => storeMod.setFocusedPane(i),
  splitPane: () => storeMod.splitPane(null),
  closePane: (i) => {{ closedPanes.push(i); storeMod.closePane(i); }},
  openDraftInFolder: (f) => storeMod.openDraftInFolder(f),
  openSessionInFocusedPane: (sid) => storeMod.setPaneSession(storeMod.store.focusedPane, sid),
  resumeSession: async () => {{}},
  stopSession: async () => {{}},
  deleteSession: async (sid) => {{ deletedSessions.push(sid); }},
  deleteSessionsForFolder: async (folder, opts) => {{ deletedFolders.push({{ folder, opts }}); }},
  saveSettings: async () => {{}},
}};

storeMod.setSessions([
  {{ session_id: "s-live", folder: "E:\\\\dev\\\\bridge", title: "Live Work", harness: "claude", state: "idle", model: "opus" }},
  {{ session_id: "s-stop", folder: "E:\\\\dev\\\\bridge", title: "Old Work", harness: "agy", state: "stopped", model: "gemini-4-hydrogen" }},
  {{ session_id: "s-other", folder: "E:\\\\dev\\\\scratch", title: "Scratch", harness: "agy", state: "stopped", model: "gemini-4-neon" }},
]);
storeMod.ensureLog("s-stop");
storeMod.setPaneSession(0, "s-stop");

panesMod.registerPaneSlots({{
  header: headerMod.mountHeader,
  draftHeader: headerMod.mountDraftHeader,
  composer: composerMod.mountComposer,
  draftComposer: composerMod.mountDraftComposer,
}});

const sessionsCtrl = sessionsMod.initSessions(actions);
const panesCtrl = panesMod.initPanes(actions);
sessionsCtrl.render();
panesCtrl.render();

// Folders start collapsed on launch (ON-023); expand them to inspect stopped rows & model labels
const otherToggleInit = listEl.querySelector(".other-folder-toggle-btn");
if (!otherToggleInit || otherToggleInit.getAttribute("aria-expanded") !== "false") {{
  throw new Error("Unpinned Other sessions folder must start collapsed with a toggle button");
}}
listEl.querySelector(".folder-toggle-btn").click();
listEl.querySelector(".other-folder-toggle-btn").click();

// Check sidebar displays friendly model labels
const modelLabels = listEl.querySelectorAll(".session-model-label").map((el) => el.textContent);
if (!modelLabels.includes("Opus Prime") || !modelLabels.includes("Hydrogen") || !modelLabels.includes("Gemini 4 Neon")) {{
  throw new Error("Sidebar did not render friendly model labels: " + JSON.stringify(modelLabels));
}}

// Click stopped session menu -> Delete session (no confirm prompt needed)
const rows = listEl.querySelectorAll(".session-row");
const stopRow = rows.find((r) => r.dataset.session === "s-stop");
stopRow.querySelector(".row-menu-btn").click();
let menu = body.querySelector(".row-menu-pop");
const delStoppedBtn = menu.querySelectorAll(".row-menu-item").find((b) => b.textContent === "Delete session");
if (!delStoppedBtn) throw new Error("Missing Delete session item in session menu");
delStoppedBtn.click();
if (deletedSessions[0] !== "s-stop" || confirmPrompts.length !== 0) {{
  throw new Error("Stopped session delete behaved unexpectedly");
}}

// Click live session menu -> Delete session asks confirmation
const liveRow = rows.find((r) => r.dataset.session === "s-live");
confirmReturn = false;
liveRow.querySelector(".row-menu-btn").click();
menu = body.querySelector(".row-menu-pop");
menu.querySelectorAll(".row-menu-item").find((b) => b.textContent === "Delete session").click();
if (confirmPrompts.length !== 1 || deletedSessions.length !== 1) {{
  throw new Error("Canceled live delete should not invoke deleteSession");
}}
confirmReturn = true;
liveRow.querySelector(".row-menu-btn").click();
menu = body.querySelector(".row-menu-pop");
menu.querySelectorAll(".row-menu-item").find((b) => b.textContent === "Delete session").click();
if (deletedSessions[1] !== "s-live") {{
  throw new Error("Confirmed live delete did not invoke deleteSession");
}}

// Saved folder menu -> Delete folder & sessions
const folderMenuBtns = listEl.querySelectorAll(".folder-menu-btn");
if (folderMenuBtns.length !== 2) {{
  throw new Error("Expected folder menu buttons on both saved folder and Other sessions folder, got " + folderMenuBtns.length);
}}
folderMenuBtns[0].click();
menu = body.querySelector(".row-menu-pop");
const delSavedBtn = menu.querySelectorAll(".row-menu-item").find((b) => b.textContent === "Delete folder & sessions");
if (!delSavedBtn) throw new Error("Missing Delete folder & sessions in saved folder menu");
delSavedBtn.click();
if (deletedFolders.length !== 1 || deletedFolders[0].opts.removeSaved !== true) {{
  throw new Error("Saved folder bulk delete mismatch: " + JSON.stringify(deletedFolders));
}}

// Unpinned Other sessions folder menu -> Delete folder & sessions + collapsible toggle
folderMenuBtns[1].click();
menu = body.querySelector(".row-menu-pop");
const delOtherBtn = menu.querySelectorAll(".row-menu-item").find((b) => b.textContent === "Delete folder & sessions");
if (!delOtherBtn) throw new Error("Missing Delete folder & sessions in Other sessions folder menu");
delOtherBtn.click();
if (deletedFolders.length !== 2 || deletedFolders[1].opts.removeSaved !== false) {{
  throw new Error("Other sessions folder bulk delete mismatch: " + JSON.stringify(deletedFolders));
}}
const otherToggle = listEl.querySelector(".other-folder-toggle-btn");
if (!otherToggle || otherToggle.getAttribute("aria-expanded") !== "true") {{
  throw new Error("Unpinned Other sessions folder must have a collapse chevron button");
}}
otherToggle.click();
const collapsedOtherGroup = listEl.querySelector(".other-folder-group.collapsed");
if (!collapsedOtherGroup || collapsedOtherGroup.querySelectorAll(".session-row").length !== 0) {{
  throw new Error("Clicking Other sessions folder chevron did not collapse its sessions");
}}
// Re-expand cleanly for subsequent checks
listEl.querySelector(".other-folder-toggle-btn").click();
if (listEl.querySelector(".other-folder-group.collapsed")) {{
  throw new Error("Clicking Other sessions folder chevron again did not re-expand it");
}}

// 3. Single-pane close via header × AND via .resume-bar Close button
const paneEl = workspaceEl.querySelector(".pane");
const hdrCloseBtn = paneEl.querySelector(".pane-close-btn");
const resumeCloseBtn = paneEl.querySelector(".resume-close-btn");
if (!hdrCloseBtn) throw new Error("Missing × close button in single-pane live header");
if (!resumeCloseBtn) throw new Error("Missing Close button beside Resume in .resume-bar");

// Clicking Resume bar Close clears single pane to blank draft in session's folder
resumeCloseBtn.click();
panesCtrl.render();
if (storeMod.store.panes.length !== 1 || storeMod.store.panes[0].session !== null || storeMod.store.panes[0].draft.folder !== "E:\\\\dev\\\\bridge") {{
  throw new Error("Single-pane Close did not clear to draft in session folder: " + JSON.stringify(storeMod.store.panes));
}}
// Draft stage shows friendly model label ("Opus Prime")
const draftMeta = workspaceEl.querySelector(".draft-meta");
if (!draftMeta || !draftMeta.textContent.includes("Opus Prime")) {{
  throw new Error("Draft stage meta did not use friendly model label: " + (draftMeta ? draftMeta.textContent : "none"));
}}
// Single blank draft pane has no × close button
if (workspaceEl.querySelector(".pane-close-btn")) {{
  throw new Error("Single blank draft pane should not show × close button");
}}

// Mount again and close via header ×
storeMod.setPaneSession(0, "s-stop");
panesCtrl.render();
workspaceEl.querySelector(".pane-close-btn").click();
if (storeMod.store.panes[0].session !== null) {{
  throw new Error("Header × did not clear single pane to blank draft");
}}

// Deleting session removes its cached log from store.logs
storeMod.setSessions([]);
if (storeMod.store.logs.has("s-stop")) {{
  throw new Error("Deleted session log was not pruned from store.logs");
}}

// 4. Compact responsive Question card grids
const fourQCard = cardsMod.renderRequestCard(
  {{
    data: {{
      request_id: "q4",
      kind: "question",
      answer_by: "request",
      questions: [1, 2, 3, 4].map((n) => ({{
        header: `Q${{n}}`,
        question: `Question ${{n}}?`,
        multi: false,
        options: [
          {{ label: "Option A", description: "First" }},
          {{ label: "Option B", description: "Second" }},
          {{ label: "Option C", description: "Third" }},
          {{ label: "Option D", description: "Fourth" }},
        ],
      }})),
    }},
    _closed: null,
  }},
  "s-live",
  actions
);
const qGrid = fourQCard.querySelector(".question-grid");
if (!qGrid || !qGrid.classList.contains("multi-question") || qGrid.dataset.questionCount !== "4") {{
  throw new Error("4-question card did not render .question-grid.multi-question");
}}
const optGrids = fourQCard.querySelectorAll(".question-options.opts-grid");
if (optGrids.length !== 4) {{
  throw new Error("Expected 4 .question-options.opts-grid containers, got " + optGrids.length);
}}
const oneQCard = cardsMod.renderRequestCard(
  {{
    data: {{
      request_id: "q1",
      kind: "question",
      answer_by: "request",
      questions: [{{ question: "Single?", options: [{{ label: "Yes" }}, {{ label: "No" }}], multi: false }}],
    }},
    _closed: null,
  }},
  "s-live",
  actions
);
const singleGrid = oneQCard.querySelector(".question-grid");
if (!singleGrid || !singleGrid.classList.contains("single-question") || singleGrid.classList.contains("multi-question")) {{
  throw new Error("1-question card should have .single-question, not .multi-question");
}}

// 5. Statusline separate Claude (with cap & breakdown tooltip) vs agy estimated spend, preserving unknown != $0.00
storeMod.setUsageSummary({{
  today: {{ dollars: 1.25, unknown_turns: 0, turns: 2 }},
  month: {{ dollars: 4.25, unknown_turns: 1, turns: 5 }},
  month_by_harness: {{
    claude: {{
      dollars: 1098.10,
      unknown_turns: 0,
      turns: 410,
      bridge_dollars: 1.25,
      bridge_turns: 2,
      external_dollars: 1096.85,
      external_unknown_turns: 0,
      external_turns: 408,
    }},
    agy: {{ dollars: 3.0, unknown_turns: 1, turns: 3 }},
  }},
  monthly_spend_cap: 1600,
}});
const splitSegs = composerMod.formatStatuslineSegments({{
  folder: "E:\\\\dev\\\\bridge",
  harness: "claude",
  model: "opus",
  effort: "high",
  isDraft: false,
  usageSummary: storeMod.store.usageSummary,
  monthlySpendCap: 1600,
}});
const byK = Object.fromEntries(splitSegs.map((s) => [s.kind, s]));
if (!byK["month-claude"] || byK["month-claude"].text !== "claude: $1098.10/1600 (69%)" || byK["month-claude"].tone !== "ok") {{
  throw new Error("Bad month-claude segment: " + JSON.stringify(byK["month-claude"]));
}}
if (!byK["month-claude"].title.includes("Bridge: $1.25") || !byK["month-claude"].title.includes("Local Claude Code: $1096.85")) {{
  throw new Error("Missing breakdown in month-claude tooltip: " + byK["month-claude"].title);
}}
if (!byK["month-agy"] || byK["month-agy"].text !== "agy: ~$3.00 +1?" || byK["month-agy"].tone !== "warn") {{
  throw new Error("Bad month-agy segment: " + JSON.stringify(byK["month-agy"]));
}}

// All-unknown turns on Claude & agy must NEVER fold into $0.00
const unkSegs = composerMod.formatStatuslineSegments({{
  folder: "E:\\\\dev\\\\bridge",
  harness: "agy",
  model: "gemini-4-hydrogen",
  isDraft: true,
  usageSummary: {{
    month_by_harness: {{
      claude: {{ dollars: null, unknown_turns: 2, turns: 2 }},
      agy: {{ dollars: null, unknown_turns: 1, turns: 1 }},
    }},
    monthly_spend_cap: 1600,
  }},
  monthlySpendCap: 1600,
}});
const unkByK = Object.fromEntries(unkSegs.map((s) => [s.kind, s]));
if (unkByK["month-claude"].text !== "claude: —/1600 (?) +2?" || unkByK["month-agy"].text !== "agy: — +1?") {{
  throw new Error("Unknown spend folded into zero: " + JSON.stringify(unkByK));
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"Task 10b DOM test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on005_queued_send_now_enabled_while_working_and_guarded_on_request():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    chat_uri = (GUI_DIR / "js" / "chat.js").as_uri()

    script = f"""
globalThis.Node = {{ TEXT_NODE: 3 }};
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}
function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  return el.tagName.toLowerCase() === s.toLowerCase();
}}
class TextNode {{ constructor(v) {{ this.nodeType = 3; this.nodeValue = String(v); }} }}
class El {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{ setProperty() {{}}, removeProperty() {{}} }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.title = "";
    this.scrollTop = 0;
    this.scrollHeight = 200;
    this.clientHeight = 200;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get firstChild() {{ return this.children[0] || null; }}
  get lastElementChild() {{ return this.children[this.children.length - 1] || null; }}
  get isConnected() {{ return true; }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.isFrag) {{ for (const ch of c.children) this.appendChild(ch); return c; }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  insertBefore(c, ref) {{
    if (c.parentNode) c.remove();
    c.parentNode = this;
    const i = this.children.indexOf(ref);
    if (i === -1) this.children.push(c); else this.children.splice(i, 0, c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener() {{}}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1 && matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
  click() {{
    const ev = {{ preventDefault() {{}}, stopPropagation() {{}} }};
    for (const fn of (this.listeners.click || []).slice()) fn(ev);
  }}
}}
globalThis.localStorage = {{ _m: new Map(), getItem(k) {{ return this._m.get(k) ?? null; }}, setItem(k, v) {{ this._m.set(k, String(v)); }} }};
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  getElementById: () => null,
  createElement: (t) => new El(t),
  createTextNode: (v) => new TextNode(v),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
}};

const storeMod = await import({json.dumps(store_uri)});
const chatMod = await import({json.dumps(chat_uri)});

const wsCalls = [];
const ctx = {{
  ws: {{
    call: async (op, params) => {{
      wsCalls.push({{ op, params }});
      return {{}};
    }},
  }},
}};

storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\repo", harness: "claude", state: "working", incarnation: 1 }},
]);
storeMod.applyRecord("s1", {{ seq: 1, kind: "queued", data: {{ blocks: [{{ type: "text", text: "interrupt me" }}] }} }});

const chatEl = new El("div");
const ctrl = chatMod.mountChat(chatEl, "s1", ctx);
let sendBtn = chatEl.querySelector(".queued-send-btn");
if (!sendBtn || sendBtn.disabled) {{
  throw new Error("Expected Send now button to be enabled while working");
}}
if (!sendBtn.title.toLowerCase().includes("interrupt")) {{
  throw new Error("Expected interrupt tooltip while working, got: " + sendBtn.title);
}}

// Click Send now while working -> calls send_queued and shows Interrupting…
sendBtn.click();
await Promise.resolve();
if (wsCalls.length !== 1 || wsCalls[0].op !== "send_queued") {{
  throw new Error("Clicking Send now did not invoke send_queued: " + JSON.stringify(wsCalls));
}}
if (!sendBtn.disabled || sendBtn.textContent !== "Interrupting…") {{
  throw new Error("Expected Interrupting… disabled state after clicking while working");
}}

// If a blocking permission request opens, Send now must be disabled
storeMod.applyRecord("s1", {{ seq: 2, kind: "queued", data: {{ blocks: [{{ type: "text", text: "second" }}] }} }});
storeMod.applyRecord("s1", {{
  seq: 3,
  kind: "request_opened",
  data: {{ request_id: "r1", kind: "permission", answer_by: "request", tool: {{ name: "Bash", command: "git push" }} }},
}});
storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\repo", harness: "claude", state: "waiting", incarnation: 1 }},
]);
ctrl.update();
sendBtn = chatEl.querySelector(".queued-send-btn");
if (!sendBtn || !sendBtn.disabled) {{
  throw new Error("Send now must be disabled while a blocking request is open");
}}
ctrl.unmount();
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-005 DOM test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on001_sidebar_collapse_resize_and_persistence():
    html_text = (GUI_DIR / "index.html").read_text(encoding="utf-8")
    for token in (
        'id="btn-sidebar-collapse"',
        'id="sidebar-splitter"',
        'id="btn-sidebar-expand"',
        'id="sidebar-reopen-alert"',
        "bridge.sidebar",
    ):
        assert token in html_text, f"Missing {token} in index.html"

    css_text = STYLE_CSS.read_text(encoding="utf-8")
    for token in ("--sidebar-w", ".sidebar-splitter", ".sidebar-reopen-tab", 'data-sidebar-collapsed="true"'):
        assert token in css_text, f"Missing {token} in style.css"

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    script = f"""
const backing = new Map();
backing.set("bridge.sidebar", JSON.stringify({{ collapsed: true, width: 340 }}));
globalThis.localStorage = {{
  getItem(k) {{ return backing.has(k) ? backing.get(k) : null; }},
  setItem(k, v) {{ backing.set(k, String(v)); }},
}};
const cssProps = {{}};
globalThis.document = {{
  documentElement: {{
    dataset: {{}},
    style: {{ setProperty(k, v) {{ cssProps[k] = v; }} }},
  }},
}};

const storeMod = await import({json.dumps(store_uri)});
if (!storeMod.store.sidebar.collapsed || storeMod.store.sidebar.width !== 340) {{
  throw new Error("Did not restore persisted sidebar state: " + JSON.stringify(storeMod.store.sidebar));
}}
storeMod.applySidebarDomState();
if (cssProps["--sidebar-w"] !== "340px" || globalThis.document.documentElement.dataset.sidebarCollapsed !== "true") {{
  throw new Error("applySidebarDomState mismatch: " + JSON.stringify({{ cssProps, ds: globalThis.document.documentElement.dataset }}));
}}

// Clamping min & max width
storeMod.setSidebarWidth(50);
if (storeMod.store.sidebar.width !== storeMod.SIDEBAR_MIN_WIDTH || cssProps["--sidebar-w"] !== "190px") {{
  throw new Error("Min sidebar width clamp failed");
}}
storeMod.setSidebarWidth(999);
if (storeMod.store.sidebar.width !== storeMod.SIDEBAR_MAX_WIDTH || cssProps["--sidebar-w"] !== "480px") {{
  throw new Error("Max sidebar width clamp failed");
}}
storeMod.resetSidebarWidth();
if (storeMod.store.sidebar.width !== 256) {{
  throw new Error("resetSidebarWidth failed");
}}

// Toggle collapse persists & clears data attribute
storeMod.toggleSidebarCollapsed();
if (storeMod.store.sidebar.collapsed !== false || "sidebarCollapsed" in globalThis.document.documentElement.dataset) {{
  throw new Error("toggleSidebarCollapsed failed to expand");
}}
const saved = JSON.parse(backing.get("bridge.sidebar"));
if (saved.collapsed !== false || saved.width !== 256) {{
  throw new Error("Persisted bridge.sidebar mismatch: " + JSON.stringify(saved));
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-001 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on004_in_pane_stop_button_visibility_and_confirm_guard():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    header_uri = (GUI_DIR / "js" / "header.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}
function matchesSimple(el, sel) {{
  const s = sel.trim();
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  return el.tagName.toLowerCase() === s.toLowerCase();
}}
class El {{
  constructor(tag) {{
    this.tagName = tag.toUpperCase();
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{}};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.disabled = false;
    this.title = "";
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get isConnected() {{ return true; }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{ this.children = []; }}
  }}
  get textContent() {{ return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }}
  appendChild(c) {{ c.parentNode = this; this.children.push(c); return c; }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{ for (const c of n.children) {{ if (matchesSimple(c, sel)) out.push(c); walk(c); }} }};
    walk(this);
    return out;
  }}
  click() {{
    const ev = {{ stopPropagation() {{}}, preventDefault() {{}} }};
    for (const fn of (this.listeners.click || []).slice()) fn(ev);
  }}
}}
let confirmReply = false;
let confirmCalls = 0;
globalThis.window = {{
  confirm(msg) {{ confirmCalls++; return confirmReply; }},
}};
globalThis.localStorage = {{ _m: new Map(), getItem(k) {{ return this._m.get(k) ?? null; }}, setItem(k, v) {{ this._m.set(k, String(v)); }} }};
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  createElement: (t) => new El(t),
  createElementNS: (_ns, t) => new El(t),
}};

const storeMod = await import({json.dumps(store_uri)});
const headerMod = await import({json.dumps(header_uri)});

const stoppedIds = [];
const ctx = {{
  stopSession: async (sid) => {{ stoppedIds.push(sid); }},
  splitPane() {{}},
  closePane() {{}},
}};

// 1. Live working session shows Stop button and asks confirm before stopping
storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\repo", title: "My Session", harness: "claude", state: "working", incarnation: 1 }},
]);
const headerEl = new El("header");
const ctrl = headerMod.mountHeader(headerEl, "s1", () => 0, ctx);
let stopBtn = headerEl.querySelector(".pane-stop-btn");
if (!stopBtn || !stopBtn.textContent.includes("Stop")) {{
  throw new Error("Expected .pane-stop-btn on live working session");
}}
// Cancel confirm -> must NOT stop
confirmReply = false;
stopBtn.click();
await Promise.resolve();
if (confirmCalls !== 1 || stoppedIds.length !== 0) {{
  throw new Error("Canceling confirm should not stop active session");
}}
// Accept confirm -> stops
confirmReply = true;
stopBtn.click();
await Promise.resolve();
if (confirmCalls !== 2 || stoppedIds[0] !== "s1") {{
  throw new Error("Confirming should call stopSession('s1')");
}}

// 2. Idle session stops immediately without confirmation
storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\repo", title: "My Session", harness: "claude", state: "idle", incarnation: 1 }},
]);
ctrl.update();
stopBtn = headerEl.querySelector(".pane-stop-btn");
stopBtn.click();
await Promise.resolve();
if (confirmCalls !== 2 || stoppedIds.length !== 2) {{
  throw new Error("Idle session should stop immediately without confirm");
}}

// 3. Stopped session hides Stop button while keeping Close (×)
storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\repo", title: "My Session", harness: "claude", state: "stopped", incarnation: 1 }},
]);
ctrl.update();
if (headerEl.querySelector(".pane-stop-btn")) {{
  throw new Error("Stopped session must not render .pane-stop-btn");
}}
if (!headerEl.querySelector(".pane-close-btn")) {{
  throw new Error("Stopped session must keep Close (×) button");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-004 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on002_three_plus_pane_layouts_promote_and_focus_zoom():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    panes_uri = (GUI_DIR / "js" / "panes.js").as_uri()
    header_uri = (GUI_DIR / "js" / "header.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}
function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}
class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{ setProperty() {{}}, removeProperty() {{}} }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.title = "";
    this.scrollTop = 0;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get isConnected() {{
    let p = this;
    while (p) {{ if (p === globalThis.document.body) return true; p = p.parentNode; }}
    return false;
  }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{ return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }}
  appendChild(c) {{
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener() {{}}
  contains(o) {{ let p = o; while (p) {{ if (p === this) return true; p = p.parentNode; }} return false; }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{ for (const c of n.children) {{ if (matchesSimple(c, sel)) out.push(c); walk(c); }} }};
    walk(this);
    return out;
  }}
  click() {{
    const ev = {{ stopPropagation() {{}}, preventDefault() {{}} }};
    for (const fn of (this.listeners.click || []).slice()) fn(ev);
  }}
}}
const backing = new Map();
globalThis.localStorage = {{
  getItem(k) {{ return backing.has(k) ? backing.get(k) : null; }},
  setItem(k, v) {{ backing.set(k, String(v)); }},
}};
const body = new El("body");
const workspaceEl = new El("div", "workspace-view");
body.appendChild(workspaceEl);
globalThis.window = {{ addEventListener() {{}}, removeEventListener() {{}} }};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}} }},
  activeElement: null,
  getElementById: (id) => id === "workspace-view" ? workspaceEl : null,
  createElement: (t) => new El(t),
  createElementNS: (_ns, t) => new El(t),
}};

const storeMod = await import({json.dumps(store_uri)});
const panesMod = await import({json.dumps(panes_uri)});
const headerMod = await import({json.dumps(header_uri)});

panesMod.registerPaneSlots({{
  header: headerMod.mountHeader,
  draftHeader: headerMod.mountDraftHeader,
}});

const ctx = {{
  focusPane: (i) => storeMod.setFocusedPane(i),
  splitPane: () => storeMod.splitPane(null),
  closePane: (i) => storeMod.closePane(i),
  stopSession: async () => {{}},
}};

storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\a", title: "Alpha", harness: "claude", state: "working" }},
  {{ session_id: "s2", folder: "E:\\\\dev\\\\b", title: "Beta", harness: "agy", state: "waiting" }},
  {{ session_id: "s3", folder: "E:\\\\dev\\\\c", title: "Gamma", harness: "claude", state: "idle" }},
  {{ session_id: "s4", folder: "E:\\\\dev\\\\d", title: "Delta", harness: "agy", state: "idle" }},
]);

const ctrl = panesMod.initPanes(ctx);
storeMod.setPaneSession(0, "s1");
storeMod.splitPane("s2");
ctrl.render();

// 2 panes: workspace bar hidden, side-by-side unchanged
const bar = workspaceEl.querySelector(".workspace-bar");
if (!bar || !bar.hidden) {{
  throw new Error("Workspace bar should be hidden for unzoomed 2-pane layout");
}}

// 3 panes: default is main-stack with 1 main left + 2 stacked right
storeMod.splitPane("s3");
ctrl.render();
if (bar.hidden) throw new Error("Workspace bar should be visible for 3 panes");
if (!workspaceEl.querySelector(".pane-layout-main-stack") || !workspaceEl.querySelector(".pane-stack-col")) {{
  throw new Error("Expected main-stack layout for 3 panes by default");
}}
const promoteBtns = workspaceEl.querySelectorAll(".pane-promote-btn");
if (promoteBtns.length !== 2) {{
  throw new Error("Expected 2 Promote buttons on right stack panes, got " + promoteBtns.length);
}}
// Promote pane 2 (s3) to main slot 0
promoteBtns[1].click();
ctrl.render();
if (storeMod.store.panes[0].session !== "s3" || storeMod.store.panes[2].session !== "s1") {{
  throw new Error("Promote to main did not swap panes[2] and panes[0]");
}}

// Switch 3-pane preset to columns
storeMod.setLayoutMode("columns", 3);
ctrl.render();
if (!workspaceEl.querySelector(".pane-layout-columns.pane-columns-3")) {{
  throw new Error("Expected 3-column layout");
}}
if (workspaceEl.querySelectorAll(".pane-splitter").length !== 2) {{
  throw new Error("Expected 2 vertical splitters in 3-column layout");
}}

// Switch 3-pane preset to grid (2+1)
storeMod.setLayoutMode("grid", 3);
ctrl.render();
if (workspaceEl.querySelectorAll(".pane-row").length !== 2) {{
  throw new Error("Expected 2 rows in 3-pane grid layout");
}}

// 4 panes supports main-stack, columns, and grid independently from 3-pane choice
storeMod.splitPane("s4");
ctrl.render();
if (storeMod.getLayoutModeForCount(4) !== "grid") {{
  throw new Error("4-pane default layout should remain grid");
}}
storeMod.setLayoutMode("main-stack", 4);
ctrl.render();
if (!workspaceEl.querySelector(".pane-stack-3") || workspaceEl.querySelectorAll(".pane-splitter-h").length !== 2) {{
  throw new Error("Expected 4-pane main-stack with 3 stacked panes & 2 horizontal splitters");
}}
storeMod.setLayoutMode("columns", 4);
ctrl.render();
if (!workspaceEl.querySelector(".pane-columns-4") || workspaceEl.querySelectorAll(".pane-splitter").length !== 3) {{
  throw new Error("Expected 4-column layout with 3 vertical splitters");
}}

// Focus-Zoom shows only 1 pane + zoom tab strip with live waiting badge
storeMod.toggleZoomPane(1);
ctrl.render();
if (!workspaceEl.querySelector(".pane-row-zoomed") || workspaceEl.querySelectorAll(".pane").length !== 1) {{
  throw new Error("Focus-Zoom should render only the zoomed pane");
}}
const zoomTabs = workspaceEl.querySelectorAll(".ws-zoom-tab");
if (zoomTabs.length !== 4 || zoomTabs[1].dataset.state !== "waiting") {{
  throw new Error("Expected 4 zoom tabs with waiting state on tab 1");
}}
// Focusing another pane while zoomed follows along
storeMod.setFocusedPane(0);
ctrl.render();
if (storeMod.store.zoomedPane !== 0) {{
  throw new Error("Focusing another pane while zoomed should switch zoomedPane");
}}
// Exit Focus-Zoom restores 4-pane layout
storeMod.setZoomedPane(null);
ctrl.render();
if (workspaceEl.querySelectorAll(".pane").length !== 4) {{
  throw new Error("Exiting Focus-Zoom should restore all 4 panes");
}}

// Persistence check
const persisted = JSON.parse(backing.get("bridge.layout"));
if (persisted.layoutModes["3"] !== "grid" || persisted.layoutModes["4"] !== "columns") {{
  throw new Error("Layout modes were not persisted cleanly: " + JSON.stringify(persisted.layoutModes));
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-002 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on007_permission_plan_question_keyboard_shortcuts():
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    assert ".pane.focused .req-card.is-shortcut-target:not(.resolved) .card-kbd" in css_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    cards_uri = (GUI_DIR / "js" / "cards.js").as_uri()
    chat_uri = (GUI_DIR / "js" / "chat.js").as_uri()

    script = f"""
globalThis.Node = {{ TEXT_NODE: 3 }};
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}
function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.includes(":not(.resolved)")) {{
    const base = s.replace(":not(.resolved)", "");
    return !el.classList.contains("resolved") && matchesSimple(el, base);
  }}
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  return el.tagName.toLowerCase() === s.toLowerCase();
}}
class TextNode {{ constructor(v) {{ this.nodeType = 3; this.nodeValue = String(v); }} }}
class El {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{ setProperty() {{}}, removeProperty() {{}} }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.title = "";
    this.value = "";
    this.scrollTop = 0;
    this.scrollHeight = 100;
    this.clientHeight = 100;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get firstChild() {{ return this.children[0] || null; }}
  get lastElementChild() {{ return this.children[this.children.length - 1] || null; }}
  get isConnected() {{ return true; }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{ for (const c of this.children) c.parentNode = null; this.children = []; }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.isFrag) {{ for (const ch of c.children) this.appendChild(ch); return c; }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  replaceChild(next, prev) {{
    const i = this.children.indexOf(prev);
    if (i !== -1) {{ prev.parentNode = null; next.parentNode = this; this.children[i] = next; }}
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener() {{}}
  scrollIntoView() {{}}
  focus() {{ this._focused = true; }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1 && matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
  click() {{
    if (this.disabled) return;
    const ev = {{ preventDefault() {{}}, stopPropagation() {{}} }};
    for (const fn of (this.listeners.click || []).slice()) fn(ev);
  }}
}}
globalThis.localStorage = {{ _m: new Map(), getItem(k) {{ return this._m.get(k) ?? null; }}, setItem(k, v) {{ this._m.set(k, String(v)); }} }};
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  getElementById: () => null,
  createElement: (t) => new El(t),
  createTextNode: (v) => new TextNode(v),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
}};

const storeMod = await import({json.dumps(store_uri)});
const cardsMod = await import({json.dumps(cards_uri)});
const chatMod = await import({json.dumps(chat_uri)});

const wsCalls = [];
const ctx = {{
  ws: {{
    call: async (op, params) => {{
      wsCalls.push({{ op, params }});
      return {{}};
    }},
  }},
}};

// 1. Mount chat with 2 open permission cards (1st is agy outside-sandbox 3-button, 2nd is plain)
storeMod.setSessions([
  {{ session_id: "s-agy", folder: "E:\\\\dev\\\\r", harness: "agy", state: "waiting", incarnation: 1, app_rules: true, deny_note: false }},
]);
storeMod.applyRecord("s-agy", {{
  seq: 1,
  kind: "request_opened",
  data: {{
    request_id: "req-1",
    kind: "permission",
    answer_by: "request",
    outside_sandbox: true,
    input_hash: "h1",
    tool: {{ name: "run_command", shape: "command", command: "git tag v9" }},
  }},
}});
storeMod.applyRecord("s-agy", {{
  seq: 2,
  kind: "request_opened",
  data: {{
    request_id: "req-2",
    kind: "permission",
    answer_by: "request",
    outside_sandbox: false,
    input_hash: "h2",
    tool: {{ name: "run_command", shape: "command", command: "git push" }},
  }},
}});

const paneEl = new El("section");
paneEl.className = "pane focused";
const chatEl = new El("div");
paneEl.appendChild(chatEl);
const chatCtrl = chatMod.mountChat(chatEl, "s-agy", ctx);

const targets = chatEl.querySelectorAll(".req-card.is-shortcut-target");
if (targets.length !== 1 || targets[0].dataset.requestId !== "req-1") {{
  throw new Error("Expected only first unresolved card req-1 to have .is-shortcut-target");
}}

// Bare "1" while focused inside composer textarea must NOT trigger
const textarea = new El("textarea");
let prevented = false;
const handledInTa = cardsMod.handleRequestCardShortcut(
  {{ key: "1", code: "Digit1", altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, target: textarea, preventDefault() {{ prevented = true; }} }},
  paneEl
);
if (handledInTa || prevented || wsCalls.length !== 0) {{
  throw new Error("Bare digit inside textarea must NOT trigger permission shortcut");
}}

// Alt+2 inside textarea triggers "Allow & add to my list" on req-1!
const handledAlt2 = cardsMod.handleRequestCardShortcut(
  {{ key: "2", code: "Digit2", altKey: true, ctrlKey: false, metaKey: false, shiftKey: false, target: textarea, preventDefault() {{ prevented = true; }} }},
  paneEl
);
await Promise.resolve();
await Promise.resolve();
if (!handledAlt2 || !prevented || wsCalls[0]?.op !== "add_unsandboxed" || wsCalls[1]?.op !== "answer" || wsCalls[1]?.params?.request_id !== "req-1") {{
  throw new Error("Alt+2 did not run add_unsandboxed + answer on req-1: " + JSON.stringify(wsCalls));
}}

// Close req-1 -> req-2 becomes .is-shortcut-target, scrollToOpenRequest focuses it, bare "2" denies it
storeMod.applyRecord("s-agy", {{ seq: 3, kind: "request_closed", data: {{ request_id: "req-1", outcome: "allowed", by: "operator" }} }});
chatCtrl.update();
const focused = chatCtrl.scrollToOpenRequest({{ focusCard: true }});
if (!focused) throw new Error("scrollToOpenRequest should focus open req-2");
const req2Card = chatEl.querySelector(".req-card.is-shortcut-target");
if (!req2Card || req2Card.dataset.requestId !== "req-2" || !req2Card._focused) {{
  throw new Error("req-2 should now be the focused shortcut target");
}}
wsCalls.length = 0;
const handledBare2 = cardsMod.handleRequestCardShortcut(
  {{ key: "2", code: "Digit2", altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, target: req2Card, preventDefault() {{}} }},
  paneEl
);
await Promise.resolve();
if (!handledBare2 || wsCalls[0]?.op !== "answer" || wsCalls[0]?.params?.answer?.allow !== false) {{
  throw new Error("Bare 2 on focused 2-button permission card did not Deny: " + JSON.stringify(wsCalls));
}}

// 2. Single-question card: bare "1" selects option 1, Enter submits
const qPane = new El("section");
qPane.className = "pane focused";
const qCard = cardsMod.renderRequestCard(
  {{
    data: {{
      request_id: "q-1",
      kind: "question",
      answer_by: "request",
      input_hash: "hq1",
      questions: [{{ question: "Tab style?", multi: false, options: [{{ label: "Tabs" }}, {{ label: "Spaces" }}] }}],
    }},
    _closed: null,
  }},
  "s-agy",
  ctx
);
qCard.classList.add("is-shortcut-target");
qPane.appendChild(qCard);
wsCalls.length = 0;
cardsMod.handleRequestCardShortcut(
  {{ key: "1", code: "Digit1", altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, target: qCard, preventDefault() {{}} }},
  qPane
);
cardsMod.handleRequestCardShortcut(
  {{ key: "Enter", altKey: false, ctrlKey: false, metaKey: false, shiftKey: false, target: qCard, preventDefault() {{}} }},
  qPane
);
await Promise.resolve();
if (wsCalls[0]?.op !== "answer" || wsCalls[0]?.params?.answer?.answers?.["Tab style?"] !== "Tabs") {{
  throw new Error("Question shortcut 1 + Enter failed: " + JSON.stringify(wsCalls));
}}

// 3. Plan card: Alt+1 approves
const pPane = new El("section");
pPane.className = "pane focused";
const pCard = cardsMod.renderRequestCard(
  {{
    data: {{ request_id: "p-1", kind: "plan", answer_by: "request", input_hash: "hp1", plan: "## Plan" }},
    _closed: null,
  }},
  "s-agy",
  ctx
);
pCard.classList.add("is-shortcut-target");
pPane.appendChild(pCard);
wsCalls.length = 0;
cardsMod.handleRequestCardShortcut(
  {{ key: "1", code: "Digit1", altKey: true, ctrlKey: false, metaKey: false, shiftKey: false, target: textarea, preventDefault() {{}} }},
  pPane
);
await Promise.resolve();
if (wsCalls[0]?.op !== "answer" || wsCalls[0]?.params?.answer?.approve !== true) {{
  throw new Error("Plan shortcut Alt+1 did not approve: " + JSON.stringify(wsCalls));
}}

// 4. Cards that are taken as a message go by id and hash, in the contract's form (ON-051)
const answered = async (data, act) => {{
  const card = cardsMod.renderRequestCard({{ data, _closed: null }}, "s-agy", ctx);
  wsCalls.length = 0;
  act(card);
  await Promise.resolve();
  return wsCalls[0];
}};
const button = (card, word) => card.querySelectorAll("button").find((b) => b.textContent.includes(word));
const asked = await answered(
  {{ request_id: "mq", kind: "question", answer_by: "message", card_hash: "c1", questions: [
    {{ question: "A?", multi: false, options: [{{ label: "one" }}] }},
    {{ question: "B?", multi: true, options: [{{ label: "two" }}, {{ label: "three" }}] }},
  ] }},
  (card) => {{
    for (const label of ["one", "two", "three"]) button(card, label).click();
    button(card, "Send answer").click();
  }}
);
if (asked?.op !== "answer_card" || asked.params.card !== "mq" || asked.params.hash !== "c1"
    || JSON.stringify(asked.params.answer) !== JSON.stringify({{ kind: "answers", answers: {{ q1: ["one"], q2: ["two", "three"] }} }})) {{
  throw new Error("Message question was not answered by card: " + JSON.stringify(asked));
}}
const sentBack = await answered(
  {{ request_id: "mp", kind: "plan", answer_by: "message", card_hash: "c2", plan: "## P" }},
  (card) => button(card, "Reject").click()
);
if (sentBack?.op !== "answer_card" || JSON.stringify(sentBack.params.answer) !== JSON.stringify({{ kind: "send_back", note: null }})) {{
  throw new Error("Message plan was not answered by card: " + JSON.stringify(sentBack));
}}
const old = await answered(
  {{ request_id: "mp2", kind: "plan", answer_by: "message", plan: "## P" }},
  (card) => button(card, "Approve").click()
);
if (old?.op !== "send" || old.params.blocks[0].text !== "Approved.") {{
  throw new Error("A card without a hash must be answered as before: " + JSON.stringify(old));
}}

chatCtrl.unmount();
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-007 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on008_markdown_prompt_detection_and_code_block_launch_button():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    md_uri = (GUI_DIR / "js" / "markdown.js").as_uri()
    script = f"""
globalThis.Node = {{ TEXT_NODE: 3 }};
class TextNode {{ constructor(v) {{ this.nodeType = 3; this.nodeValue = String(v); }} }}
class El {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.className = "";
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{}};
    this.children = [];
    this.listeners = {{}};
    this.disabled = false;
    this.title = "";
    this._text = "";
  }}
  set textContent(v) {{ this._text = String(v ?? ""); if (this._text === "") this.children = []; }}
  get textContent() {{ return this.children.length ? this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("") : this._text; }}
  appendChild(c) {{ if (c.isFrag) this.children.push(...c.children); else this.children.push(c); return c; }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const cls = sel.startsWith(".") ? sel.slice(1).split(".") : null;
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1) {{
          const cset = new Set(String(c.className || "").split(/\\s+/).filter(Boolean));
          const hit = cls ? cls.every((k) => cset.has(k)) : c.tagName.toLowerCase() === sel.toLowerCase();
          if (hit) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
  click() {{ for (const fn of (this.listeners.click || []).slice()) fn({{ preventDefault() {{}} }}); }}
}}
globalThis.window = {{}};
globalThis.document = {{
  createElement: (t) => new El(t),
  createTextNode: (v) => new TextNode(v),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
}};

const mdMod = await import({json.dumps(md_uri)});
const launched = [];
const onHandoff = (txt) => launched.push(txt);

// 1. ```prompt renders Ready-to-Launch card in any normal session
const host1 = new El("div");
host1.appendChild(mdMod.renderMarkdown("```prompt\\nFix bug #42 in parser.py\\n```", {{ onHandoff }}));
if (!host1.querySelector(".md-prompt-card")) {{
  throw new Error("```prompt should always render Ready-to-Launch Prompt card");
}}

// 2. ```markdown preceded by handoff phrasing auto-upgrades to Ready-to-Launch Prompt card
const host2 = new El("div");
host2.appendChild(
  mdMod.renderMarkdown(
    "Here is a prompt for a fresh session:\\n\\n```markdown\\nWork in E:\\\\dev\\\\bridge and clean up the sidebar.\\n```",
    {{ onHandoff }}
  )
);
const card2 = host2.querySelector(".md-prompt-card");
if (!card2) throw new Error("```markdown after handoff intro should auto-upgrade to .md-prompt-card");
card2.querySelector(".md-prompt-launch-btn").click();
if (!launched[0].includes("Work in E:\\\\dev\\\\bridge")) {{
  throw new Error("Auto-upgraded markdown prompt card did not launch raw prompt");
}}

// 3. ```markdown with structured prompt sections (no intro text) auto-upgrades too
const host3 = new El("div");
host3.appendChild(
  mdMod.renderMarkdown(
    "```markdown\\n# Objective\\nRefactor the cache layer.\\n\\n# Scope\\n- Keep API stable\\n\\n# Verification\\n- Run pytest\\n```",
    {{ onHandoff }}
  )
);
if (!host3.querySelector(".md-prompt-card")) {{
  throw new Error("Structured prompt markdown block should auto-upgrade to .md-prompt-card");
}}

// 4. Ordinary README markdown snippet stays a normal code block, WITH a compact Launch fresh session button
const host4 = new El("div");
host4.appendChild(
  mdMod.renderMarkdown(
    "Update your README with:\\n\\n```markdown\\n# My Widget\\n\\nInstall with `pip install widget`.\\n```",
    {{ onHandoff }}
  )
);
if (host4.querySelector(".md-prompt-card")) {{
  throw new Error("Ordinary README snippet should not falsely upgrade to full .md-prompt-card");
}}
const codeLaunchBtn = host4.querySelector(".md-code-launch-btn");
if (!codeLaunchBtn) {{
  throw new Error("Markdown code block should still offer compact Launch fresh session button");
}}
codeLaunchBtn.click();
if (!launched[1].includes("# My Widget")) {{
  throw new Error("Compact code block Launch button did not pass block text to onHandoff");
}}

// 5. Regular programming code fence (python) does NOT get Launch fresh session button or prompt card
const host5 = new El("div");
host5.appendChild(mdMod.renderMarkdown("```python\\ndef hi():\\n    return 1\\n```", {{ onHandoff }}));
if (host5.querySelector(".md-prompt-card") || host5.querySelector(".md-code-launch-btn")) {{
  throw new Error("Python code block must not render prompt card or Launch button");
}}

// 6. Nested markdown fence inside a Ready-to-Launch Prompt card must NOT recurse into a nested prompt card
const host6 = new El("div");
host6.appendChild(
  mdMod.renderMarkdown(
    "````bridge-prompt\\n# Objective\\nWrite docs.\\n\\n```markdown\\n# Objective\\nNested\\n# Scope\\nInner\\n```\\n````",
    {{ onHandoff }}
  )
);
if (host6.querySelectorAll(".md-prompt-card").length !== 1) {{
  throw new Error("Nested fence inside prompt card should not create nested .md-prompt-card");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-008 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on009_composer_prompt_history_recall():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    composer_uri = (GUI_DIR / "js" / "composer.js").as_uri()

    script = f"""
globalThis.Node = {{ TEXT_NODE: 3 }};
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}
function matchesSimple(el, sel) {{
  const s = sel.trim();
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  return el.tagName.toLowerCase() === s.toLowerCase();
}}
class El {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{}};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.title = "";
    this.placeholder = "";
    this.value = "";
    this.scrollHeight = 32;
    this._text = "";
    if (this.tagName === "TEXTAREA") {{
      this.selectionStart = 0;
      this.selectionEnd = 0;
    }}
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  set textContent(v) {{ this._text = String(v ?? ""); if (this._text === "") {{ for (const c of this.children) c.parentNode = null; this.children = []; }} }}
  get textContent() {{ return this.children.length ? this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("") : this._text; }}
  appendChild(c) {{ if (c.parentNode) c.remove(); c.parentNode = this; this.children.push(c); return c; }}
  remove() {{ if (!this.parentNode) return; const i = this.parentNode.children.indexOf(this); if (i !== -1) this.parentNode.children.splice(i, 1); this.parentNode = null; }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{ if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn); }}
  contains(other) {{ let p = other; while (p) {{ if (p === this) return true; p = p.parentNode; }} return false; }}
  closest(sel) {{ let p = this; while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }} return null; }}
  focus() {{}}
  scrollIntoView() {{}}
  setSelectionRange(start, end) {{ this.selectionStart = start; this.selectionEnd = end; }}
  dispatch(ev, extra = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      defaultPrevented: false,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{}},
      ...extra,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1 && matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
}}
const backing = new Map();
globalThis.localStorage = {{
  getItem(k) {{ return backing.has(k) ? backing.get(k) : null; }},
  setItem(k, v) {{ backing.set(k, String(v)); }},
}};
globalThis.window = {{}};
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  getElementById: () => null,
  createElement: (t) => new El(t),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  addEventListener() {{}},
  removeEventListener() {{}},
}};

const storeMod = await import({json.dumps(store_uri)});
const composerMod = await import({json.dumps(composer_uri)});

// Verify store history API exists and caps/deduplicates properly
if (typeof storeMod.recordPromptHistory !== "function" || typeof storeMod.getPromptHistory !== "function") {{
  throw new Error("store.js must export recordPromptHistory and getPromptHistory");
}}
storeMod.recordPromptHistory("alpha", "E:\\\\dev\\\\repoA");
storeMod.recordPromptHistory("alpha", "E:\\\\dev\\\\repoA"); // consecutive dup collapsed
storeMod.recordPromptHistory("beta", "E:\\\\dev\\\\repoB");
storeMod.recordPromptHistory("gamma", "E:\\\\dev\\\\repoA");
const repoAHist = storeMod.getPromptHistory("E:\\\\dev\\\\repoA");
if (JSON.stringify(repoAHist) !== JSON.stringify(["alpha", "gamma"])) {{
  throw new Error("Expected same-folder history ['alpha','gamma'], got " + JSON.stringify(repoAHist));
}}
const otherHist = storeMod.getPromptHistory("E:\\\\dev\\\\repoC");
if (JSON.stringify(otherHist) !== JSON.stringify(["alpha", "beta", "gamma"])) {{
  throw new Error("Expected global fallback history, got " + JSON.stringify(otherHist));
}}

// 1. Live session composer: derives history from user_message records (collapsing consecutive dups)
storeMod.setHarnesses({{ harnesses: {{ claude: {{ capabilities: {{ images: true }} }} }}, default_harness: "claude" }});
storeMod.setSessions([
  {{ session_id: "s1", folder: "E:\\\\dev\\\\repoA", title: "RepoA", harness: "claude", state: "idle", incarnation: 1 }},
  {{ session_id: "s-empty", folder: "E:\\\\dev\\\\repoA", title: "Empty", harness: "claude", state: "idle", incarnation: 1 }},
]);
storeMod.applyRecord("s1", {{ seq: 1, kind: "commands", data: {{ commands: [{{ name: "compact", description: "Compact", hint: "" }}, {{ name: "clear", description: "Clear", hint: "" }}] }} }});
storeMod.applyRecord("s1", {{ seq: 2, kind: "user_message", data: {{ blocks: [{{ type: "text", text: "first prompt" }}] }} }});
storeMod.applyRecord("s1", {{ seq: 3, kind: "user_message", data: {{ blocks: [{{ type: "text", text: "line1\\nline2" }}] }} }});
storeMod.applyRecord("s1", {{ seq: 4, kind: "user_message", data: {{ blocks: [{{ type: "text", text: "line1\\nline2" }}] }} }});
storeMod.applyRecord("s1", {{ seq: 5, kind: "user_message", data: {{ blocks: [{{ type: "text", text: "/compact" }}] }} }});

const sentCalls = [];
const ctx = {{
  ws: {{ call: async (op, params) => {{ sentCalls.push({{ op, params }}); return {{}}; }} }},
  createAndSendFromDraft: async (paneIdx, draft, text) => {{ sentCalls.push({{ op: "draft_send", paneIdx, draft, text }}); }},
}};

const host1 = new El("div");
const ctrl1 = composerMod.mountComposer(host1, "s1", ctx);
const ta = host1.querySelector(".composer-textarea");
const slashMenu = host1.querySelector(".slash-menu");

// Type unsent draft, press ArrowUp -> recalls newest ("/compact"), slash menu stays closed
ta.value = "unsent draft";
ta.setSelectionRange(ta.value.length, ta.value.length);
let ev = ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (!ev.defaultPrevented || ta.value !== "/compact" || !slashMenu.hidden || ta.selectionStart !== 8) {{
  throw new Error("First ArrowUp failed: val=" + JSON.stringify(ta.value) + " hidden=" + slashMenu.hidden + " sel=" + ta.selectionStart);
}}

// Press ArrowUp again -> recalls multiline "line1\\nline2" with caret at end of line 1 (index 5)
ev = ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (!ev.defaultPrevented || ta.value !== "line1\\nline2" || ta.selectionStart !== 5 || ta.selectionEnd !== 5) {{
  throw new Error("Multiline ArrowUp recall failed: val=" + JSON.stringify(ta.value) + " sel=" + ta.selectionStart);
}}

// ArrowDown from line 1 of multiline MUST NOT hijack (lets cursor move to line 2)
ev = ta.dispatch("keydown", {{ key: "ArrowDown" }});
if (ev.defaultPrevented || ta.value !== "line1\\nline2") {{
  throw new Error("ArrowDown on line 1 of multiline should not hijack");
}}

// ArrowUp again from line 1 steps back to "first prompt" (consecutive dup collapsed!)
ev = ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (!ev.defaultPrevented || ta.value !== "first prompt") {{
  throw new Error("Expected 'first prompt' after consecutive dup collapse, got " + JSON.stringify(ta.value));
}}

// ArrowDown steps forward to "line1\\nline2", then move caret to last line, ArrowDown -> "/compact", ArrowDown -> restores "unsent draft"
ev = ta.dispatch("keydown", {{ key: "ArrowDown" }});
if (!ev.defaultPrevented || ta.value !== "line1\\nline2") throw new Error("Expected 'line1\\nline2'");
ta.setSelectionRange(ta.value.length, ta.value.length);
ev = ta.dispatch("keydown", {{ key: "ArrowDown" }});
if (!ev.defaultPrevented || ta.value !== "/compact") throw new Error("Expected '/compact'");
ev = ta.dispatch("keydown", {{ key: "ArrowDown" }});
if (!ev.defaultPrevented || ta.value !== "unsent draft") {{
  throw new Error("Expected restored unsent draft, got " + JSON.stringify(ta.value));
}}

// ArrowUp on line 2 of unsent multiline draft MUST NOT hijack
ta.value = "top\\nbottom";
ta.setSelectionRange(ta.value.length, ta.value.length);
ev = ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (ev.defaultPrevented || ta.value !== "top\\nbottom") {{
  throw new Error("ArrowUp on line 2 must not hijack");
}}

// Modifier keys or text selection MUST NOT hijack
ta.value = "hello";
ta.setSelectionRange(0, 5);
ev = ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (ev.defaultPrevented || ta.value !== "hello") throw new Error("Selection must prevent history hijack");
ta.setSelectionRange(5, 5);
ev = ta.dispatch("keydown", {{ key: "ArrowUp", shiftKey: true }});
if (ev.defaultPrevented || ta.value !== "hello") throw new Error("Shift+ArrowUp must not hijack");

// Slash menu precedence: when slash menu is open, ArrowUp navigates slash menu, not history
ta.value = "/";
ta.setSelectionRange(1, 1);
ta.dispatch("input");
if (slashMenu.hidden) throw new Error("Expected slash menu to open on '/'");
ev = ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (!ev.defaultPrevented || ta.value !== "/") {{
  throw new Error("ArrowUp while slash menu open should navigate slash menu, not replace textarea");
}}
ta.dispatch("keydown", {{ key: "Escape" }});
if (!slashMenu.hidden) throw new Error("Escape should close slash menu");

// Manual typing resets history browsing state so ArrowDown won't jump
ta.value = "";
ta.setSelectionRange(0, 0);
ta.dispatch("keydown", {{ key: "ArrowUp" }});
if (ta.value !== "/compact") throw new Error("Expected recall of '/compact'");
ta.value = "/compact edited";
ta.setSelectionRange(ta.value.length, ta.value.length);
ta.dispatch("input");
ev = ta.dispatch("keydown", {{ key: "ArrowDown" }});
if (ev.defaultPrevented || ta.value !== "/compact edited") {{
  throw new Error("Manual typing should exit history browsing mode");
}}

// Sending records into bridge.promptHistory
ta.value = "brand new prompt";
ta.setSelectionRange(ta.value.length, ta.value.length);
ta.dispatch("keydown", {{ key: "Enter" }});
await Promise.resolve();
await Promise.resolve();
if (!storeMod.getPromptHistory("E:\\\\dev\\\\repoA").includes("brand new prompt")) {{
  throw new Error("Sending live message did not record into bridge.promptHistory");
}}

// 2. Empty live session falls back to persisted bridge.promptHistory (same-folder)
const hostEmpty = new El("div");
const ctrlEmpty = composerMod.mountComposer(hostEmpty, "s-empty", ctx);
const taEmpty = hostEmpty.querySelector(".composer-textarea");
taEmpty.dispatch("keydown", {{ key: "ArrowUp" }});
if (taEmpty.value !== "brand new prompt") {{
  throw new Error("Empty live session did not fall back to same-folder promptHistory: " + JSON.stringify(taEmpty.value));
}}

// 3. Draft pane composer uses persisted promptHistory (same-folder if present, else global)
storeMod.openDraftInFolder("E:\\\\dev\\\\repoB");
const hostDraft = new El("div");
const ctrlDraft = composerMod.mountDraftComposer(hostDraft, () => 0, ctx);
const taDraft = hostDraft.querySelector(".composer-textarea");
// Simulate mock without selectionStart / setSelectionRange
delete taDraft.selectionStart;
delete taDraft.selectionEnd;
taDraft.setSelectionRange = undefined;
taDraft.dispatch("keydown", {{ key: "ArrowUp" }});
if (taDraft.value !== "beta") {{
  throw new Error("Draft composer did not recall same-folder entry 'beta': " + JSON.stringify(taDraft.value));
}}
taDraft.dispatch("keydown", {{ key: "ArrowDown" }});
if (taDraft.value !== "") {{
  throw new Error("Draft composer ArrowDown did not restore empty draft: " + JSON.stringify(taDraft.value));
}}

// Draft send records into persisted history
taDraft.value = "draft hello";
taDraft.dispatch("keydown", {{ key: "Enter" }});
await Promise.resolve();
await Promise.resolve();
const rawSaved = JSON.parse(backing.get("bridge.promptHistory") || "[]");
if (!rawSaved.some((e) => e.text === "draft hello")) {{
  throw new Error("Draft send did not persist to localStorage bridge.promptHistory");
}}

ctrl1.unmount();
ctrlEmpty.unmount();
ctrlDraft.unmount();
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-009 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on010_in_pane_progress_activity_bar_timers_and_heartbeats():
    # Flex-collapse & reduced-motion safeguards on .chat-activity-bar
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    rules = _css_rules(css_text)
    assert _selector_has_flex_shrink_zero(rules, ".chat-activity-bar"), (
        ".chat-activity-bar must set flex-shrink: 0 so Flexbox cannot collapse it"
    )
    assert ".chat-activity-spinner" in css_text
    assert ".pane-working-spinner" in css_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    chat_uri = (GUI_DIR / "js" / "chat.js").as_uri()
    header_uri = (GUI_DIR / "js" / "header.js").as_uri()
    ws_uri = (GUI_DIR / "js" / "ws.js").as_uri()

    script = f"""
globalThis.Node = {{ TEXT_NODE: 3 }};
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}
function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  return el.tagName.toLowerCase() === s.toLowerCase();
}}
class El {{
  constructor(tag) {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{ setProperty(k, v) {{ this[k] = String(v); }}, removeProperty(k) {{ delete this[k]; }} }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.open = false;
    this.title = "";
    this.value = "";
    this.scrollTop = 0;
    this.scrollHeight = 160;
    this.clientHeight = 160;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get firstChild() {{ return this.children[0] || null; }}
  get lastElementChild() {{ return this.children[this.children.length - 1] || null; }}
  get isConnected() {{ return true; }}
  set textContent(v) {{ this._text = String(v ?? ""); if (this._text === "") {{ for (const c of this.children) c.parentNode = null; this.children = []; }} }}
  get textContent() {{ return this.children.length ? this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("") : this._text; }}
  appendChild(c) {{ if (c.isFrag) {{ for (const ch of c.children) this.appendChild(ch); return c; }} if (c.parentNode) c.remove(); c.parentNode = this; this.children.push(c); return c; }}
  insertBefore(c, ref) {{ if (c.parentNode) c.remove(); const i = ref ? this.children.indexOf(ref) : -1; c.parentNode = this; if (i === -1) this.children.push(c); else this.children.splice(i, 0, c); return c; }}
  remove() {{ if (!this.parentNode) return; const i = this.parentNode.children.indexOf(this); if (i !== -1) this.parentNode.children.splice(i, 1); this.parentNode = null; }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{ if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn); }}
  closest(sel) {{ let p = this; while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }} return null; }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1) {{
          if (matchesSimple(c, sel)) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
}}

// Fake controllable interval & clock to test 1s ticking + strict cleanup on idle/unmount
let fakeNow = 1_700_000_300_000;
const origDateNow = Date.now;
Date.now = () => fakeNow;
let nextTimerId = 1;
const activeIntervals = new Map();
globalThis.setInterval = (fn, ms) => {{
  const id = nextTimerId++;
  activeIntervals.set(id, {{ fn, ms }});
  return id;
}};
globalThis.clearInterval = (id) => {{
  activeIntervals.delete(id);
}};

globalThis.localStorage = {{ _m: new Map(), getItem(k) {{ return this._m.get(k) ?? null; }}, setItem(k, v) {{ this._m.set(k, String(v)); }} }};
globalThis.window = {{ addEventListener() {{}}, removeEventListener() {{}} }};
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  getElementById: () => null,
  createElement: (t) => new El(t),
  createElementNS: (_ns, t) => new El(t),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
}};

// Test ws.js handling of "activity" frames
let createdWs = null;
globalThis.location = {{ protocol: "http:", host: "127.0.0.1:9999", search: "?token=t" }};
globalThis.WebSocket = class FakeWS {{
  static OPEN = 1;
  constructor() {{ this.readyState = 1; this.listeners = {{}}; createdWs = this; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  send() {{}}
  close() {{}}
}};

const storeMod = await import({json.dumps(store_uri)});
const chatMod = await import({json.dumps(chat_uri)});
const headerMod = await import({json.dumps(header_uri)});
const wsMod = await import({json.dumps(ws_uri)});

const wsActivities = [];
const wsConn = wsMod.connect(() => {{}}, () => {{}}, () => {{}}, (sid, act) => wsActivities.push({{ sid, act }}));
for (const fn of createdWs.listeners.message || []) {{
  fn({{ data: JSON.stringify({{ type: "activity", session: "s-plain", activity: {{ kind: "tool_progress", tool_use_id: "tu-1", tool_name: "Bash", elapsed_seconds: 15 }} }}) }});
}}
if (wsActivities.length !== 1 || wsActivities[0].sid !== "s-plain" || wsActivities[0].act.tool_name !== "Bash") {{
  throw new Error("ws.js did not forward activity frame: " + JSON.stringify(wsActivities));
}}
wsConn.close();

// 1. formatElapsed & formatToolStepLabel (shape === "command" and PowerShell)
if (storeMod.formatElapsed(5) !== "0:05" || storeMod.formatElapsed(74) !== "1m 14s" || storeMod.formatElapsed(302) !== "5m 02s") {{
  throw new Error("formatElapsed mismatch: " + [storeMod.formatElapsed(5), storeMod.formatElapsed(74), storeMod.formatElapsed(302)].join(", "));
}}
const tCmd = chatMod.deriveAgentTelemetry(
  {{ records: [{{ kind: "tool_started", data: {{ name: "PowerShell", shape: "command", input: {{ command: "uv run pytest -q" }} }}, _toolState: {{ status: "running" }} }}] }},
  {{ state: "working" }}
);
if (!tCmd.text.includes("Running") || !tCmd.text.includes("uv run pytest -q")) {{
  throw new Error("formatToolStepLabel must handle shape==='command' and PowerShell, got: " + JSON.stringify(tCmd));
}}

// 2. Plain session working with running command + queued message + Claude heartbeat
const startSec = Math.floor((fakeNow - 74_000) / 1000); // 1m 14s ago
storeMod.setSessions([
  {{ session_id: "s-plain", folder: "E:\\\\dev\\\\bridge", title: "Bridge", harness: "claude", state: "working", incarnation: 1 }},
]);
storeMod.applyRecord("s-plain", {{ seq: 1, ts: startSec, kind: "user_message", data: {{ blocks: [{{ type: "text", text: "run suite" }}] }} }});
storeMod.applyRecord("s-plain", {{ seq: 2, ts: startSec, kind: "state", data: {{ state: "working", incarnation: 1 }} }});
storeMod.applyRecord("s-plain", {{ seq: 3, ts: startSec, kind: "tool_started", data: {{ tool_id: "tu-1", name: "Bash", shape: "command", input: {{ command: "uv run pytest -q" }} }} }});
storeMod.applyRecord("s-plain", {{ seq: 4, ts: startSec + 10, kind: "queued", data: {{ blocks: [{{ type: "text", text: "next msg" }}] }} }});

const paneEl = new El("section");
paneEl.className = "pane";
const hdrEl = new El("header");
const chatEl = new El("div");
paneEl.appendChild(hdrEl);
paneEl.appendChild(chatEl);

const ctx = {{ ws: {{ call: async () => ({{}}) }} }};
const hdrCtrl = headerMod.mountHeader(hdrEl, "s-plain", () => 0, ctx);
const chatCtrl = chatMod.mountChat(chatEl, "s-plain", ctx);

// Activity bar is mounted for plain session and positioned immediately before .queued-bubble
const actBar = chatEl.querySelector(".chat-activity-bar");
const qBubble = chatEl.querySelector(".queued-bubble");
if (!actBar || !qBubble) throw new Error("Expected both .chat-activity-bar and .queued-bubble");
const kids = chatEl.children;
if (kids.indexOf(actBar) !== kids.indexOf(qBubble) - 1) {{
  throw new Error("Expected .chat-activity-bar immediately before .queued-bubble");
}}
if (!actBar.textContent.includes("uv run pytest -q") || !actBar.textContent.includes("1m 14s") || !actBar.textContent.includes("waiting for command output")) {{
  throw new Error("Unexpected activity bar content: " + actBar.textContent);
}}

// Running tool row shows elapsed time
const toolRow = chatEl.querySelector(".tool-row");
const toolStats = toolRow ? toolRow.querySelector(".tool-stats") : null;
if (!toolStats || !toolStats.textContent.includes("running · 1m 14s")) {{
  throw new Error("Running tool row did not show ticking elapsed time: " + (toolStats ? toolStats.textContent : "none"));
}}

// Header working pill has spinner + elapsed duration
const workingPill = hdrEl.querySelector(".pane-working-pill");
if (!workingPill || !workingPill.querySelector(".pane-working-spinner") || !workingPill.textContent.includes("1m 14s")) {{
  throw new Error("Header working pill missing spinner or elapsed duration: " + (workingPill ? workingPill.textContent : "none"));
}}

// Blueprint session active banner also includes live elapsed duration while running
storeMod.setSessions([
  {{ session_id: "s-plain", folder: "E:\\\\dev\\\\bridge", title: "Bridge", harness: "claude", state: "working", incarnation: 1 }},
  {{
    session_id: "s-bp-timer",
    folder: "E:\\\\dev\\\\bridge",
    title: "Reviewer",
    harness: "claude",
    state: "working",
    incarnation: 1,
    blueprint: {{ id: "builtin:code-reviewer", name: "code-reviewer", title: "Code Reviewer", source: "builtin", avatar: {{ kind: "icon", value: "shield", color: "emerald" }} }},
  }},
]);
storeMod.applyRecord("s-bp-timer", {{ seq: 1, ts: startSec, kind: "user_message", data: {{ blocks: [{{ type: "text", text: "review" }}] }} }});
storeMod.applyRecord("s-bp-timer", {{ seq: 2, ts: startSec, kind: "state", data: {{ state: "working", incarnation: 1 }} }});
const bpChatEl = new El("div");
const bpChatCtrl = chatMod.mountChat(bpChatEl, "s-bp-timer", ctx);
const bpBannerElapsed = bpChatEl.querySelector(".agent-banner-elapsed");
if (!bpBannerElapsed || bpBannerElapsed.hidden || bpBannerElapsed.textContent !== "1m 14s") {{
  throw new Error("Blueprint banner missing live elapsed duration: " + (bpBannerElapsed ? bpBannerElapsed.textContent : "none"));
}}
bpChatCtrl.unmount();

// Receive Claude tool_progress heartbeat & advance clock by 3 seconds -> ticks in place!
storeMod.setActivity("s-plain", {{ kind: "tool_progress", tool_use_id: "tu-1", tool_name: "Bash", elapsed_seconds: 74 }});
chatCtrl.update();
fakeNow += 3000;
for (const entry of Array.from(activeIntervals.values())) entry.fn();
if (!actBar.textContent.includes("1m 17s") || !actBar.textContent.includes("heartbeat 3s ago")) {{
  throw new Error("Heartbeat / 1s tick did not update activity bar: " + actBar.textContent);
}}
if (!toolStats.textContent.includes("running · 1m 17s")) {{
  throw new Error("1s tick did not update running tool row: " + toolStats.textContent);
}}
if (!workingPill.textContent.includes("1m 17s")) {{
  throw new Error("1s tick did not update header working pill: " + workingPill.textContent);
}}

// Active intervals exist while working, and MUST all clear when transitioning to idle!
if (activeIntervals.size === 0) throw new Error("Expected active 1s intervals while working");
storeMod.setSessions([
  {{ session_id: "s-plain", folder: "E:\\\\dev\\\\bridge", title: "Bridge", harness: "claude", state: "idle", incarnation: 1 }},
]);
hdrCtrl.update();
chatCtrl.update();
if (chatEl.querySelector(".chat-activity-bar")) {{
  throw new Error("Activity bar must be removed when session becomes idle");
}}
if (activeIntervals.size !== 0) {{
  throw new Error("Expected all 1s intervals cleared on idle transition, remaining: " + activeIntervals.size);
}}

// Unmount while working also clears all intervals immediately
storeMod.setSessions([
  {{ session_id: "s-plain", folder: "E:\\\\dev\\\\bridge", title: "Bridge", harness: "claude", state: "working", incarnation: 1 }},
]);
hdrCtrl.update();
chatCtrl.update();
if (activeIntervals.size === 0) throw new Error("Expected intervals restarted when working again");
hdrCtrl.unmount();
chatCtrl.unmount();
if (activeIntervals.size !== 0) {{
  throw new Error("Expected all 1s intervals cleared on unmount(), remaining: " + activeIntervals.size);
}}

Date.now = origDateNow;
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-010 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on013_format_dollars_rejects_nonfinite_negative_and_absurd_values():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    script = f"""
globalThis.localStorage = {{ _m: new Map(), getItem(k) {{ return this._m.get(k) ?? null; }}, setItem(k, v) {{ this._m.set(k, String(v)); }} }};
globalThis.document = {{ documentElement: {{ dataset: {{}} }} }};

const {{ formatDollars, setUsageSummary, store }} = await import({json.dumps(store_uri)});

const badCases = [null, undefined, "", NaN, Infinity, -Infinity, -0.01, -50, "not-a-num", true, false, 4.111111111111111e+28];
for (const v of badCases) {{
  const out = formatDollars(v);
  if (out !== "—") {{
    throw new Error("Expected '—' for " + String(v) + ", got " + JSON.stringify(out));
  }}
}}

if (formatDollars(0) !== "$0.00") throw new Error("Expected $0.00");
if (formatDollars(0.0042) !== "$0.0042") throw new Error("Expected $0.0042");
if (formatDollars(1139.87) !== "$1139.87") throw new Error("Expected $1139.87");

// setUsageSummary drops non-finite / absurd dollar figures rather than poisoning UI
setUsageSummary({{
  today: {{ dollars: Infinity, unknown_turns: 1, turns: 1 }},
  month: {{ dollars: 12.5, unknown_turns: 0, turns: 2 }},
  month_by_harness: {{
    claude: {{ dollars: 4.111111111111111e+28, unknown_turns: 0, turns: 1 }},
    agy: {{ dollars: 62.12, unknown_turns: 0, turns: 5 }},
  }},
}});
if (store.usageSummary.today.dollars !== null) {{
  throw new Error("Expected Infinity today.dollars sanitized to null");
}}
if (store.usageSummary.month_by_harness.claude.dollars !== null) {{
  throw new Error("Expected absurd claude.dollars sanitized to null");
}}
if (store.usageSummary.month_by_harness.agy.dollars !== 62.12) {{
  throw new Error("Expected valid agy.dollars preserved");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-013 test failed:\n{proc.stdout}\n{proc.stderr}"


def test_on014_backlog_store_ws_and_navigation_wiring():
    html_text = (GUI_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="btn-nav-backlog"' in html_text
    assert 'id="sidebar-backlog-meta"' in html_text
    assert 'id="backlog-view"' in html_text
    assert html_text.index('id="btn-nav-backlog"') < html_text.index('id="btn-nav-blueprints"')
    assert html_text.index('id="btn-nav-backlog"') < html_text.index('id="btn-nav-usage"')
    main_start = html_text.index('id="main-area"')
    main_end = html_text.index("</main>", main_start)
    assert 'id="backlog-view"' in html_text[main_start:main_end]

    app_text = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    assert '"backlog_list"' in app_text
    assert 'key === "b"' in app_text
    assert "toggleBacklogView" in app_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    ws_uri = (GUI_DIR / "js" / "ws.js").as_uri()

    script = f"""
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.document = {{ documentElement: {{ dataset: {{}} }} }};
globalThis.location = {{ protocol: "http:", host: "127.0.0.1:9999", search: "?token=t" }};
let createdWs = null;
globalThis.WebSocket = class FakeWS {{
  static OPEN = 1;
  constructor() {{ this.readyState = 1; this.listeners = {{}}; createdWs = this; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  send() {{}}
  close() {{}}
}};

const storeMod = await import({json.dumps(store_uri)});
const wsMod = await import({json.dumps(ws_uri)});

// 1. ws.js dispatches backlog_changed to onBacklogChanged
let changedCount = 0;
const conn = wsMod.connect(() => {{}}, () => {{}}, () => {{}}, () => {{}}, () => {{ changedCount++; }});
for (const fn of createdWs.listeners.message || []) {{
  fn({{ data: JSON.stringify({{ type: "backlog_changed" }}) }});
}}
if (changedCount !== 1) {{
  throw new Error("Expected onBacklogChanged called once, got " + changedCount);
}}
conn.close();

// 2. store.js view, backlog state, selection & last-launch persistence
storeMod.setView("backlog");
if (storeMod.store.view !== "backlog") {{
  throw new Error("Expected store.view === 'backlog', got " + storeMod.store.view);
}}

storeMod.setBacklog({{
  items: [
    {{ id: "b1", kind: "task", status: "backlog", title: "Task 1" }},
    {{ id: "b2", kind: "brain_dump", status: "backlog", title: "Dump 1" }},
    {{ id: "b3", kind: "task", status: "done", title: "Done task" }},
  ],
  counts: {{ open_tasks: 1, total: 3 }},
}});
if (storeMod.store.backlogItems.length !== 3 || storeMod.store.backlogCounts.open_tasks !== 1) {{
  throw new Error("setBacklog failed: " + JSON.stringify(storeMod.store.backlogCounts));
}}

storeMod.selectBacklogItem("b2");
if (storeMod.store.selectedBacklogId !== "b2") {{
  throw new Error("selectBacklogItem failed");
}}

// Removing selected item clears selectedBacklogId and computes fallback counts when counts omitted
storeMod.setBacklog({{
  items: [
    {{ id: "b1", kind: "task", status: "in_progress", title: "Task 1" }},
    {{ id: "b4", kind: "task", status: "archived", title: "Old" }},
  ],
}});
if (storeMod.store.selectedBacklogId !== null) {{
  throw new Error("Expected selectedBacklogId cleared when deleted");
}}
if (storeMod.store.backlogCounts.open_tasks !== 1 || storeMod.store.backlogCounts.total !== 1) {{
  throw new Error("Fallback counts mismatch: " + JSON.stringify(storeMod.store.backlogCounts));
}}

if (Object.keys(storeMod.getBacklogLastLaunch()).length !== 0) {{
  throw new Error("Expected empty initial backlog last launch");
}}
const saved = storeMod.saveBacklogLastLaunch({{
  harness: "claude",
  model: "claude-opus-5-5",
  effort: "high",
  mode: "auto",
  blueprintId: "builtin:promptify",
  ignored: "nope",
}});
const loaded = storeMod.getBacklogLastLaunch();
if (
  saved.harness !== "claude" ||
  loaded.model !== "claude-opus-5-5" ||
  loaded.blueprintId !== "builtin:promptify" ||
  "ignored" in loaded
) {{
  throw new Error("Backlog last launch persistence failed: " + JSON.stringify(loaded));
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-014 Task 3 check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on014_backlog_js_helpers_autosave_convert_and_extract():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    backlog_uri = (GUI_DIR / "js" / "backlog.js").as_uri()
    md_uri = (GUI_DIR / "js" / "markdown.js").as_uri()

    script = f"""
globalThis.Node = {{ TEXT_NODE: 3 }};

class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.includes("[")) {{
    const m = s.match(/^([^\\[]*)\\[([^=\\]]+)(?:=["']?([^"'\\]]+)["']?)?\\]$/);
    if (m) {{
      if (m[1] && !matchesSimple(el, m[1])) return false;
      const attrVal = el.getAttribute(m[2]);
      if (m[3] !== undefined) return attrVal === m[3];
      return attrVal !== null;
    }}
  }}
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.open = false;
    this.value = "";
    this.checked = false;
    this.selected = false;
    this.title = "";
    this.href = "";
    this.type = "";
    this.placeholder = "";
    this.selectionStart = 0;
    this.selectionEnd = 0;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  get firstChild() {{ return this.children[0] || null; }}
  get lastElementChild() {{ return this.children[this.children.length - 1] || null; }}
  get options() {{ return this.children.filter((c) => c.tagName === "OPTION"); }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  append(...all) {{ all.forEach((c) => this.appendChild(c)); }}
  appendChild(c) {{
    if (c.isFrag) {{
      for (const ch of c.children) this.appendChild(ch);
      return c;
    }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    if (this.tagName === "SELECT" && c.tagName === "OPTION" && c.selected) {{
      this.value = c.value;
    }}
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k.startsWith("data-")) {{
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      this.dataset[camel] = String(v);
    }}
  }}
  getAttribute(k) {{
    if (k in this.attrs) return this.attrs[k];
    if (k === "type" && this.type) return String(this.type);
    if (k.startsWith("data-")) {{
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      if (camel in this.dataset) return String(this.dataset[camel]);
    }}
    return null;
  }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (!this.listeners[ev]) return;
    this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      currentTarget: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  focus() {{ globalThis.document.activeElement = this; }}
  blur() {{
    if (globalThis.document.activeElement === this) globalThis.document.activeElement = null;
    return this.dispatch("blur");
  }}
  select() {{}}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  getBoundingClientRect() {{ return {{ left: 0, top: 0, right: 360, bottom: 600, width: 360, height: 600 }}; }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1) {{
          if (matchesSimple(c, sel)) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
}}

// Controllable timers so we verify exact 500ms autosave debounce vs immediate flush
let nextTid = 1;
const pendingTimeouts = new Map();
globalThis.setTimeout = (fn, ms) => {{
  const id = nextTid++;
  pendingTimeouts.set(id, {{ fn, ms }});
  return id;
}};
globalThis.clearTimeout = (id) => {{
  pendingTimeouts.delete(id);
}};
function runTimeoutsMatching(pred) {{
  for (const [id, entry] of Array.from(pendingTimeouts.entries())) {{
    if (pred(entry)) {{
      pendingTimeouts.delete(id);
      entry.fn();
    }}
  }}
}}

const winListeners = {{}};
const docListeners = {{}};
const body = new El("body");
const toastStack = new El("div", "toast-stack");
body.appendChild(toastStack);
const savedFiles = [];
const clipboardTexts = [];

globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
Object.defineProperty(globalThis, "navigator", {{
  configurable: true,
  value: {{
    clipboard: {{
      writeText: async (t) => {{ clipboardTexts.push(String(t)); }},
    }},
  }},
}});
globalThis.window = {{
  innerWidth: 1360,
  innerHeight: 860,
  pywebview: {{
    api: {{
      save_markdown_file: async (name, content) => {{
        savedFiles.push({{ name, content }});
        return {{ ok: true, path: "E:\\\\exports\\\\" + name }};
      }},
    }},
  }},
  addEventListener(ev, fn) {{ (winListeners[ev] ||= []).push(fn); }},
  removeEventListener(ev, fn) {{
    if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
  }},
}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}}, style: {{ setProperty() {{}} }} }},
  activeElement: null,
  getElementById: (id) => (id === "toast-stack" ? toastStack : null),
  createElement: (tag) => new El(tag),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
  addEventListener(ev, fn) {{ (docListeners[ev] ||= []).push(fn); }},
  removeEventListener(ev, fn) {{
    if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter((f) => f !== fn);
  }},
}};

const storeMod = await import({json.dumps(store_uri)});
const backlogMod = await import({json.dumps(backlog_uri)});
const mdMod = await import({json.dumps(md_uri)});

// --- Part 1: Pure helper unit tests ---

// 1a. groupItemsByProject: sidebar saved_folders order (incl. empty) -> unpinned with items -> General
const grouped = backlogMod.groupItemsByProject(
  [
    {{ id: "i1", folder: "E:\\\\dev\\\\bridge", folder_key: "e:\\\\dev\\\\bridge", position: 1000, title: "B1" }},
    {{ id: "i2", folder: null, folder_key: "", position: 1000, title: "Gen1" }},
    {{ id: "i3", folder: "E:\\\\dev\\\\unpinned-repo", folder_key: "e:\\\\dev\\\\unpinned-repo", position: 1000, title: "U1" }},
    {{ id: "i4", folder: "e:/dev/bridge/", folder_key: "e:\\\\dev\\\\bridge", position: 2000, title: "B2" }},
  ],
  [
    {{ path: "E:\\\\dev\\\\demoapp", collapsed: false }},
    {{ path: "E:\\\\dev\\\\bridge", collapsed: false }},
  ]
);
const keys = grouped.map((g) => g.key);
if (JSON.stringify(keys) !== JSON.stringify(["e:\\\\dev\\\\demoapp", "e:\\\\dev\\\\bridge", "e:\\\\dev\\\\unpinned-repo", ""])) {{
  throw new Error("Bad project grouping order: " + JSON.stringify(keys));
}}
if (grouped[0].items.length !== 0 || !grouped[0].isPinned) {{
  throw new Error("Empty pinned folder must still appear first");
}}
if (grouped[1].items.map((x) => x.id).join(",") !== "i1,i4") {{
  throw new Error("Bridge items did not merge/order cleanly");
}}
if (grouped[2].isPinned || grouped[2].isGeneral || grouped[2].items.length !== 1) {{
  throw new Error("Unpinned section metadata wrong");
}}
if (!grouped[3].isGeneral || grouped[3].items.length !== 1) {{
  throw new Error("General section wrong");
}}

// 1b. buildPromptFromItem
if (backlogMod.buildPromptFromItem({{ title: "Fix seek bar", body: "" }}) !== "Fix seek bar") {{
  throw new Error("Empty body prompt mismatch");
}}
if (
  backlogMod.buildPromptFromItem({{ title: "Fix seek bar", body: "Check HLS edge cases." }}) !==
  "# Fix seek bar\\n\\nCheck HLS edge cases."
) {{
  throw new Error("Title+body prompt mismatch");
}}
if (
  backlogMod.buildPromptFromItem({{ title: "Fix seek bar", body: "# Fix seek bar\\n\\nAlready titled." }}) !==
  "# Fix seek bar\\n\\nAlready titled."
) {{
  throw new Error("Should not duplicate leading # title heading");
}}

// 1c. parseBulletLinesForExtract
const parsedBullets = backlogMod.parseBulletLinesForExtract(`
Intro text to ignore
- Fix DVR seek bar
  Check live stream edge cases
- [ ] Add unit tests
* Wire Ctrl+Shift+B shortcut
1. Verify export
---
`);
if (parsedBullets.length !== 4) {{
  throw new Error("Expected 4 extracted bullet tasks, got " + JSON.stringify(parsedBullets));
}}
if (parsedBullets[0].title !== "Fix DVR seek bar" || !parsedBullets[0].body.includes("edge cases")) {{
  throw new Error("Nested continuation line not attached to first bullet: " + JSON.stringify(parsedBullets[0]));
}}
if (parsedBullets[1].title !== "Add unit tests" || parsedBullets[2].title !== "Wire Ctrl+Shift+B shortcut" || parsedBullets[3].title !== "Verify export") {{
  throw new Error("Bullet stripping failed: " + JSON.stringify(parsedBullets));
}}

// 1d. filterBacklogItems
const sampleItems = [
  {{ id: "a", kind: "task", status: "backlog", title: "Seek bar", body: "HLS video", folder: "E:\\\\dev\\\\demoapp" }},
  {{ id: "b", kind: "brain_dump", status: "ready", title: "Big refactor", body: "Split parser modules", folder: "E:\\\\dev\\\\bridge" }},
  {{ id: "c", kind: "note", status: "done", title: "Release notes", body: "v2 checklist", folder: "E:\\\\dev\\\\bridge" }},
  {{ id: "d", kind: "task", status: "archived", title: "Old task", body: "Archived body", folder: null }},
];
if (backlogMod.filterBacklogItems(sampleItems, {{ status: "active" }}).length !== 2) {{
  throw new Error("Active filter failed");
}}
if (backlogMod.filterBacklogItems(sampleItems, {{ status: "done" }}).map((x) => x.id).join(",") !== "c") {{
  throw new Error("Done filter failed");
}}
if (backlogMod.filterBacklogItems(sampleItems, {{ status: "archived" }}).map((x) => x.id).join(",") !== "d") {{
  throw new Error("Archived filter failed");
}}
if (backlogMod.filterBacklogItems(sampleItems, {{ status: "all", kind: "brain_dump" }}).map((x) => x.id).join(",") !== "b") {{
  throw new Error("Kind filter failed");
}}
if (backlogMod.filterBacklogItems(sampleItems, {{ status: "all", query: "parser" }}).map((x) => x.id).join(",") !== "b") {{
  throw new Error("Body query search failed");
}}

// --- Part 2: Mounted UI flows (autosave debounce & flush, convert, extract, preview, export, hooks) ---

const openedFiles = [];
mdMod.configureMarkdownLinks({{ openFile: async (uri) => {{ openedFiles.push(uri); }} }});

const wsCalls = [];
const launchCalls = [];
const openedSessions = [];
let nextCreatedId = 1;
let dbItems = [
  {{
    id: "dump1",
    folder: "E:\\\\dev\\\\bridge",
    folder_key: "e:\\\\dev\\\\bridge",
    kind: "brain_dump",
    status: "backlog",
    title: "Multi-day brain dump",
    body: "- First task\\n- Second task\\n\\nSee [app.py](file:///E:/dev/bridge/bridge/app.py#L10).",
    position: 1000,
    priority: null,
    parent_id: null,
    parent_title: null,
    children_count: 0,
    children_done_count: 0,
    default_harness: null,
    default_model: null,
    default_effort: null,
    default_mode: null,
    default_blueprint_id: null,
    sessions: [],
  }},
  {{
    id: "task1",
    folder: "E:\\\\dev\\\\demoapp",
    folder_key: "e:\\\\dev\\\\demoapp",
    kind: "task",
    status: "ready",
    title: "Fix seek bar",
    body: "Initial body",
    position: 1000,
    priority: "high",
    parent_id: null,
    parent_title: null,
    children_count: 0,
    children_done_count: 0,
    default_harness: "claude",
    default_model: null,
    default_effort: "high",
    default_mode: null,
    default_blueprint_id: null,
    sessions: [{{ session_id: "s-live", role: "work", created_at: 1, exists: true, title: "Seek fix", state: "working", harness: "claude", model: "claude-opus-5-5" }}],
  }},
];

storeMod.setSettings({{
  saved_folders: [
    {{ path: "E:\\\\dev\\\\demoapp", collapsed: false }},
    {{ path: "E:\\\\dev\\\\bridge", collapsed: false }},
  ],
}});
storeMod.setHarnesses({{
  harnesses: {{
    claude: {{
      options: [
        {{ name: "model", value: "claude-opus-5-5", choices: [{{ value: "claude-opus-5-5", label: "Opus 5.5" }}] }},
        {{ name: "effort", value: "high", choices: [{{ value: "low", label: "Low" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "auto", choices: [{{ value: "default", label: "Default" }}, {{ value: "auto", label: "Auto" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});
storeMod.setView("backlog");
storeMod.setBacklog({{ items: dbItems }});
storeMod.selectBacklogItem("dump1");

const mockActions = {{
  ws: {{
    call: async (op, params = {{}}) => {{
      wsCalls.push({{ op, params }});
      if (op === "backlog_update") {{
        if ("id" in params || !params.item_id) {{
          throw new Error("backlog_update must use item_id, never id: " + JSON.stringify(params));
        }}
        const target = dbItems.find((it) => it.id === params.item_id);
        Object.assign(target, params.patch);
        return {{ item: {{ ...target }} }};
      }}
      if (op === "backlog_extract_tasks") {{
        const parent = dbItems.find((it) => it.id === params.parent_id);
        const created = params.tasks.map((t, idx) => ({{
          id: "child-" + (idx + 1),
          folder: parent.folder,
          folder_key: parent.folder_key,
          kind: "task",
          status: "backlog",
          title: t.title,
          body: t.body || "",
          position: 3000 + idx * 1000,
          priority: null,
          parent_id: parent.id,
          parent_title: parent.title,
          children_count: 0,
          children_done_count: 0,
          sessions: [],
        }}));
        parent.children_count += created.length;
        dbItems = [...dbItems, ...created];
        return {{ items: created, parent: {{ ...parent }} }};
      }}
      if (op === "backlog_export_md") {{
        if ("id" in params) throw new Error("backlog_export_md must use item_id");
        return {{ filename: "dump1.md", markdown: "# Multi-day brain dump\\n\\nExported." }};
      }}
      if (op === "backlog_create") {{
        const created = {{
          id: "created-" + nextCreatedId++,
          folder: params.folder || null,
          folder_key: params.folder ? String(params.folder).toLowerCase() : "",
          kind: params.kind || "task",
          status: params.status || "backlog",
          title: params.title,
          body: params.body || "",
          position: 9000 + nextCreatedId * 1000,
          priority: null,
          parent_id: null,
          parent_title: null,
          children_count: 0,
          children_done_count: 0,
          default_harness: null,
          default_model: null,
          default_effort: null,
          default_mode: null,
          default_blueprint_id: null,
          sessions: [],
        }};
        dbItems = [...dbItems, created];
        return {{ item: {{ ...created }} }};
      }}
      if (op === "backlog_delete") {{
        if ("id" in params || !params.item_id) {{
          throw new Error("backlog_delete must use item_id");
        }}
        dbItems = dbItems.filter((it) => it.id !== params.item_id);
        return {{ deleted: true }};
      }}
      if (op === "backlog_open_md") {{
        if ("id" in params || !params.item_id) throw new Error("backlog_open_md must use item_id");
        return {{ opener: "vscode", path: "E:\\\\exports\\\\dump1.md" }};
      }}
      return {{}};
    }},
  }},
  loadBacklog: async () => {{
    storeMod.setBacklog({{ items: dbItems.map((x) => ({{ ...x }})) }});
  }},
  saveSettings: async (patch) => {{
    storeMod.setSettings({{ ...storeMod.store.settings, ...patch }});
  }},
  showWorkspace: () => storeMod.setView("workspace"),
  openBacklogLaunch: (itemId, opts) => launchCalls.push({{ itemId, opts }}),
  openSessionInFocusedPane: (sid) => openedSessions.push(sid),
}};

const rootEl = new El("section", "backlog-view");
body.appendChild(rootEl);
const ctrl = backlogMod.initBacklog(rootEl, mockActions);
ctrl.render();

// 2a. Debounced autosave (500ms) + does not overwrite dirty textarea on background render
const bodyTa = rootEl.querySelector(".backlog-body-textarea");
if (!bodyTa || !bodyTa.value.includes("First task")) {{
  throw new Error("Editor body textarea did not load dump1");
}}
bodyTa.focus();
bodyTa.value = bodyTa.value + "\\n- Third task";
bodyTa.dispatch("input");

const saveStatus = rootEl.querySelector(".backlog-save-status");
if (!saveStatus || !saveStatus.textContent.toLowerCase().includes("unsaved")) {{
  throw new Error("Expected Unsaved status immediately after typing, got: " + (saveStatus ? saveStatus.textContent : "none"));
}}
// Background render while dirty must not clobber textarea
ctrl.render();
if (!bodyTa.value.includes("Third task")) {{
  throw new Error("Background render clobbered unsaved editor text!");
}}
if (wsCalls.filter((c) => c.op === "backlog_update").length !== 0) {{
  throw new Error("Autosave fired before 500ms debounce!");
}}
runTimeoutsMatching((t) => t.ms === 500);
await Promise.resolve();
await Promise.resolve();
const updatesAfterDebounce = wsCalls.filter((c) => c.op === "backlog_update");
if (updatesAfterDebounce.length !== 1 || updatesAfterDebounce[0].params.item_id !== "dump1" || !updatesAfterDebounce[0].params.patch.body.includes("Third task")) {{
  throw new Error("Debounced autosave did not fire cleanly: " + JSON.stringify(updatesAfterDebounce));
}}

// 2b. Immediate flush on switching items (without waiting 500ms)
bodyTa.value = bodyTa.value + "\\n- Fourth unsaved task";
bodyTa.dispatch("input");
const taskRow = rootEl.querySelectorAll(".backlog-item-row").find((r) => r.dataset.itemId === "task1");
if (!taskRow) throw new Error("Missing task1 row");
taskRow.click();
await Promise.resolve();
await Promise.resolve();
const updatesAfterSwitch = wsCalls.filter((c) => c.op === "backlog_update");
if (
  updatesAfterSwitch.length !== 2 ||
  updatesAfterSwitch[1].params.item_id !== "dump1" ||
  !updatesAfterSwitch[1].params.patch.body.includes("Fourth unsaved task")
) {{
  throw new Error("Switching items did not immediately flush previous item's unsaved body: " + JSON.stringify(updatesAfterSwitch));
}}
if (storeMod.store.selectedBacklogId !== "task1") {{
  throw new Error("Expected task1 selected after click");
}}

// 2c. Immediate flush on beforeunload
const taskBodyTa = rootEl.querySelector(".backlog-body-textarea");
taskBodyTa.value = "Updated right before close";
taskBodyTa.dispatch("input");
for (const fn of winListeners.beforeunload || []) fn({{}});
await Promise.resolve();
const updatesAfterUnload = wsCalls.filter((c) => c.op === "backlog_update");
if (
  updatesAfterUnload.length !== 3 ||
  updatesAfterUnload[2].params.item_id !== "task1" ||
  updatesAfterUnload[2].params.patch.body !== "Updated right before close"
) {{
  throw new Error("beforeunload did not flush pending autosave");
}}

// 2d. Switch back to dump1 -> Edit/Preview toggle preserves clickable file:// links
const dumpRow = rootEl.querySelectorAll(".backlog-item-row").find((r) => r.dataset.itemId === "dump1");
dumpRow.click();
await Promise.resolve();
const previewBtn = rootEl.querySelector('[data-action="preview"]');
if (!previewBtn) throw new Error("Missing Preview toggle button");
previewBtn.click();
const previewEl = rootEl.querySelector(".backlog-body-preview");
const fileLinks = previewEl ? previewEl.querySelectorAll(".md-file-link") : [];
if (fileLinks.length !== 1) {{
  throw new Error("Expected clickable .md-file-link in preview, got " + fileLinks.length);
}}
await fileLinks[0].dispatch("click");
if (openedFiles[0] !== "file:///E:/dev/bridge/bridge/app.py#L10") {{
  throw new Error("Preview file:// link click did not invoke opener");
}}

// 2e. Extract bullets -> creates linked child tasks and shows Extracted Tasks checklist
const editBtn = rootEl.querySelector('[data-action="edit"]');
editBtn.click();
const extractBtn = rootEl.querySelector('[data-action="extract"]');
if (!extractBtn) throw new Error("Missing Extract to Task button on brain_dump");
extractBtn.click();
const extractSubmit = rootEl.querySelector('[data-action="extract-confirm"]');
if (!extractSubmit) throw new Error("Missing extract confirm button");
extractSubmit.click();
await Promise.resolve();
await Promise.resolve();
await Promise.resolve();
const extractCall = wsCalls.find((c) => c.op === "backlog_extract_tasks");
if (!extractCall || extractCall.params.parent_id !== "dump1" || extractCall.params.tasks.length < 2) {{
  throw new Error("Extract bullets did not call backlog_extract_tasks properly: " + JSON.stringify(extractCall));
}}
const childrenPanel = rootEl.querySelector(".backlog-children-panel");
if (!childrenPanel || childrenPanel.hidden || childrenPanel.querySelectorAll(".backlog-child-row").length < 2) {{
  throw new Error("Extracted Tasks checklist did not render child rows");
}}

// 2f. Convert to Task on brain_dump
const convertBtn = rootEl.querySelector('[data-action="convert-task"]');
if (!convertBtn) throw new Error("Missing Convert to Task button on brain_dump");
convertBtn.click();
await Promise.resolve();
await Promise.resolve();
const convUpdate = wsCalls.filter((c) => c.op === "backlog_update").slice(-1)[0];
if (!convUpdate || convUpdate.params.item_id !== "dump1" || convUpdate.params.patch.kind !== "task") {{
  throw new Error("Convert to Task did not send kind:'task' update");
}}

// 2g. Copy .md, Export .md, Open snapshot, and Run hook
rootEl.querySelector('[data-action="copy-md"]').click();
await Promise.resolve();
await Promise.resolve();
if (clipboardTexts.length !== 1 || !clipboardTexts[0].includes("Exported")) {{
  throw new Error("Copy .md failed");
}}
rootEl.querySelector('[data-action="export-md"]').click();
await Promise.resolve();
await Promise.resolve();
if (savedFiles.length !== 1 || savedFiles[0].name !== "dump1.md") {{
  throw new Error("Export .md did not call save_markdown_file");
}}
rootEl.querySelector('[data-action="open-md"]').click();
await Promise.resolve();
await Promise.resolve();
if (!wsCalls.some((c) => c.op === "backlog_open_md" && c.params.item_id === "dump1")) {{
  throw new Error("Open snapshot did not call backlog_open_md");
}}
rootEl.querySelector('[data-action="run-item"]').click();
await Promise.resolve();
if (launchCalls.length !== 1 || launchCalls[0].itemId !== "dump1") {{
  throw new Error("Run button did not invoke Milestone 3 openBacklogLaunch hook");
}}

// 2h. Extracted child checkbox toggle + parent link chip jump-back
const childRows = rootEl.querySelectorAll(".backlog-child-row");
const firstChildCb = childRows[0].querySelector(".backlog-check");
firstChildCb.checked = true;
firstChildCb.dispatch("change");
await Promise.resolve();
await Promise.resolve();
const progressText = rootEl.querySelector(".backlog-children-progress")?.textContent || "";
if (!progressText.startsWith("1/")) {{
  throw new Error("Expected 1/N done progress after checking first child, got: " + progressText);
}}
childRows[0].querySelector(".backlog-child-title").click();
await Promise.resolve();
if (storeMod.store.selectedBacklogId !== "child-1") {{
  throw new Error("Expected jumping to child-1");
}}
const parentChip = rootEl.querySelector(".backlog-parent-chip");
if (!parentChip || !parentChip.textContent.includes("Multi-day brain dump")) {{
  throw new Error("Parent link chip missing on child task");
}}
parentChip.click();
await Promise.resolve();
if (storeMod.store.selectedBacklogId !== "dump1") {{
  throw new Error("Clicking parent link chip did not return to parent dump1");
}}

// 2i. Inline quick-add (Enter creates item in section folder with selected kind)
const demoappSec = rootEl
  .querySelectorAll(".backlog-project-section")
  .find((s) => s.dataset.folderKey === "e:\\\\dev\\\\demoapp");
if (!demoappSec) throw new Error("Missing DemoApp project section");
const qaKind = demoappSec.querySelector(".backlog-quick-add-kind");
const qaInput = demoappSec.querySelector(".backlog-quick-add-input");
qaKind.value = "brain_dump";
qaKind.dispatch("change");
qaInput.value = "DemoApp architecture ideas";
qaInput.dispatch("keydown", {{ key: "Enter", shiftKey: false }});
await Promise.resolve();
await Promise.resolve();
const createCall = wsCalls.find((c) => c.op === "backlog_create");
if (
  !createCall ||
  createCall.params.kind !== "brain_dump" ||
  createCall.params.folder !== "E:\\\\dev\\\\demoapp" ||
  createCall.params.title !== "DemoApp architecture ideas"
) {{
  throw new Error("Quick-add did not call backlog_create cleanly: " + JSON.stringify(createCall));
}}

// 2j. Blur flush + View-switch flush + Single-task selection extraction
const newBodyTa = rootEl.querySelector(".backlog-body-textarea");
newBodyTa.value = "Alpha line\\nSelected detail here\\nOmega line";
newBodyTa.dispatch("input");
const countBeforeBlur = wsCalls.filter((c) => c.op === "backlog_update").length;
newBodyTa.blur();
await Promise.resolve();
await Promise.resolve();
if (wsCalls.filter((c) => c.op === "backlog_update").length !== countBeforeBlur + 1) {{
  throw new Error("Blur did not flush pending autosave immediately");
}}

// Highlight "Selected detail here" and click Extract -> pre-fills single-task mode
newBodyTa.selectionStart = 11;
newBodyTa.selectionEnd = 31;
rootEl.querySelector('[data-action="extract"]').click();
const singleInput = rootEl.querySelector(".backlog-extract-input");
if (!singleInput || singleInput.value !== "Selected detail here") {{
  throw new Error("Selection extract did not pre-fill single task title: " + (singleInput ? singleInput.value : "none"));
}}
rootEl.querySelector('[data-action="extract-cancel"]').click();

// View switch flush
newBodyTa.value = "Edited before leaving view";
newBodyTa.dispatch("input");
const countBeforeLeave = wsCalls.filter((c) => c.op === "backlog_update").length;
storeMod.setView("workspace");
ctrl.render();
await Promise.resolve();
if (wsCalls.filter((c) => c.op === "backlog_update").length !== countBeforeLeave + 1) {{
  throw new Error("Leaving backlog view did not flush pending autosave");
}}
storeMod.setView("backlog");
ctrl.render();

// 2k. Sticky Launch Defaults strip + Linked Sessions live chip click + Drag MIME hook
const taskRow2 = rootEl.querySelectorAll(".backlog-item-row").find((r) => r.dataset.itemId === "task1");
// Verify dragstart sets BACKLOG_ITEM_MIME and silent draggingBacklogItemId
const dragData = {{}};
taskRow2.dispatch("dragstart", {{
  dataTransfer: {{
    setData(k, v) {{ dragData[k] = v; }},
    effectAllowed: "",
  }},
}});
if (dragData[backlogMod.BACKLOG_ITEM_MIME] !== "task1" || storeMod.store.draggingBacklogItemId !== "task1") {{
  throw new Error("dragstart hook failed: " + JSON.stringify({{ dragData, dragging: storeMod.store.draggingBacklogItemId }}));
}}
taskRow2.dispatch("dragend");
if (storeMod.store.draggingBacklogItemId !== null) {{
  throw new Error("dragend did not clear draggingBacklogItemId");
}}

taskRow2.click();
await Promise.resolve();

// Sticky launch defaults update & clear
rootEl.querySelector('[data-action="toggle-defaults"]').click();
const effortSel = rootEl.querySelector('[data-default-field="default_effort"]');
effortSel.value = "low";
effortSel.dispatch("change");
await Promise.resolve();
await Promise.resolve();
const lastDefUpd = wsCalls.filter((c) => c.op === "backlog_update").slice(-1)[0];
if (!lastDefUpd || lastDefUpd.params.patch.default_effort !== "low") {{
  throw new Error("Launch defaults select did not send backlog_update");
}}
rootEl.querySelector('[data-action="clear-defaults"]').click();
await Promise.resolve();
await Promise.resolve();
const clearDefUpd = wsCalls.filter((c) => c.op === "backlog_update").slice(-1)[0];
if (!clearDefUpd || clearDefUpd.params.patch.default_harness !== null) {{
  throw new Error("Clear defaults did not reset default_* fields to null");
}}

// Clickable live linked session chip
const sessChip = rootEl.querySelector(".backlog-session-chip");
if (!sessChip || sessChip.disabled) throw new Error("Expected enabled live linked session chip on task1");
sessChip.click();
if (openedSessions[0] !== "s-live") {{
  throw new Error("Clicking linked session chip did not open session s-live");
}}

// 2l. Delete two-click confirmation guard on non-empty item
const delBtn = rootEl.querySelector('[data-action="delete-item"]');
delBtn.click();
if (wsCalls.some((c) => c.op === "backlog_delete") || !delBtn.textContent.includes("Confirm")) {{
  throw new Error("First delete click on non-empty item should arm confirmation instead of deleting");
}}
delBtn.click();
await Promise.resolve();
await Promise.resolve();
if (!wsCalls.some((c) => c.op === "backlog_delete" && c.params.item_id === "task1")) {{
  throw new Error("Second delete click did not call backlog_delete with item_id");
}}

// 2m. Project section collapse persists to localStorage
const bridgeToggle = rootEl
  .querySelectorAll(".backlog-project-section")
  .find((s) => s.dataset.folderKey === "e:\\\\dev\\\\bridge")
  .querySelector(".backlog-project-toggle");
bridgeToggle.click();
const savedCollapsed = JSON.parse(globalThis.localStorage.getItem("bridge.backlogCollapsed") || "[]");
if (!savedCollapsed.includes("e:\\\\dev\\\\bridge")) {{
  throw new Error("Section collapse state was not persisted to localStorage");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-014 Task 4 backlog.js check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on014_task5_backlog_drag_reorder_and_sidebar_folder_drops():
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    for token in (
        ".backlog-item-row.drop-before",
        ".backlog-item-row.drop-after",
        ".backlog-project-section.is-drop-target",
        ".folder-group.backlog-drop-over",
        ".other-folder-group.backlog-drop-over",
        ".folder-backlog-drop-badge",
    ):
        assert token in css_text, f"Missing Task 5 drag-drop CSS selector {token} in style.css"

    # Verify .folder-backlog-drop-badge sets pointer-events: none to avoid WebView2 dragleave flicker
    rules = _css_rules(css_text)
    badge_bodies = [
        body for sel, body in rules if ".folder-backlog-drop-badge" in [p.strip() for p in sel.split(",")]
    ]
    assert badge_bodies and any("pointer-events: none" in b or re.search(r"pointer-events\s*:\s*none", b) for b in badge_bodies), (
        ".folder-backlog-drop-badge must set pointer-events: none"
    )

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    backlog_uri = (GUI_DIR / "js" / "backlog.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.includes(",")) {{
    return s.split(",").some((part) => matchesSimple(el, part));
  }}
  if (s.includes("[")) {{
    const m = s.match(/^([^\\[]*)\\[([^=\\]]+)(?:=["']?([^"'\\]]+)["']?)?\\]$/);
    if (m) {{
      if (m[1] && !matchesSimple(el, m[1])) return false;
      const attrVal = el.getAttribute(m[2]);
      if (m[3] !== undefined) return attrVal === m[3];
      return attrVal !== null;
    }}
  }}
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.value = "";
    this.checked = false;
    this.selected = false;
    this.title = "";
    this.type = "";
    this.placeholder = "";
    this._rect = {{ left: 0, top: 0, right: 300, bottom: 40, width: 300, height: 40 }};
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get childNodes() {{ return this.children; }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  append(...all) {{ all.forEach((c) => this.appendChild(c)); }}
  appendChild(c) {{
    if (c.isFrag) {{ for (const ch of c.children) this.appendChild(ch); return c; }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    if (this.tagName === "SELECT" && c.tagName === "OPTION" && c.selected) this.value = c.value;
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k.startsWith("data-")) {{
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      this.dataset[camel] = String(v);
    }}
  }}
  getAttribute(k) {{
    if (k in this.attrs) return this.attrs[k];
    if (k === "type" && this.type) return String(this.type);
    if (k.startsWith("data-")) {{
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      if (camel in this.dataset) return String(this.dataset[camel]);
    }}
    return null;
  }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}, {{ bubbles = true }} = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      currentTarget: this,
      defaultPrevented: false,
      stopped: false,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    let node = this;
    while (node) {{
      e.currentTarget = node;
      for (const fn of (node.listeners[ev] || []).slice()) fn(e);
      if (!bubbles || e.stopped) break;
      node = node.parentNode;
    }}
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  focus() {{ globalThis.document.activeElement = this; }}
  select() {{}}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  getBoundingClientRect() {{ return this._rect; }}
  querySelector(sel) {{
    if (sel.startsWith(":scope > ")) {{
      const sub = sel.slice(":scope > ".length).trim();
      return this.children.find((c) => matchesSimple(c, sub)) || null;
    }}
    return this.querySelectorAll(sel)[0] || null;
  }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1) {{
          if (matchesSimple(c, sel)) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
}}

function makeDataTransfer(initial = {{}}) {{
  const map = new Map(Object.entries(initial));
  return {{
    effectAllowed: "all",
    dropEffect: "none",
    get types() {{ return Array.from(map.keys()); }},
    setData(k, v) {{ map.set(String(k), String(v)); }},
    getData(k) {{ return map.get(String(k)) || ""; }},
  }};
}}

const byId = new Map();
const winListeners = {{}};
const docListeners = {{}};
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

const sessionListEl = reg("nav", "session-list");
reg("section", "agents-shelf");
reg("div", "toast-stack");
const backlogRootEl = reg("section", "backlog-view");

globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.window = {{
  innerWidth: 1360,
  innerHeight: 860,
  addEventListener(ev, fn) {{ (winListeners[ev] ||= []).push(fn); }},
  removeEventListener(ev, fn) {{
    if (winListeners[ev]) winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
  }},
}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}}, style: {{ setProperty() {{}} }} }},
  activeElement: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
  addEventListener(ev, fn) {{ (docListeners[ev] ||= []).push(fn); }},
  removeEventListener(ev, fn) {{
    if (docListeners[ev]) docListeners[ev] = docListeners[ev].filter((f) => f !== fn);
  }},
}};

const storeMod = await import({json.dumps(store_uri)});
const backlogMod = await import({json.dumps(backlog_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});

const reorderCalls = [];
const launchCalls = [];
const assignCalls = [];
const savedSettingsPatches = [];

let dbItems = [
  {{ id: "c1", folder: "E:\\\\dev\\\\demoapp", folder_key: "e:\\\\dev\\\\demoapp", kind: "task", status: "backlog", title: "DemoApp 1", body: "", position: 1000, sessions: [] }},
  {{ id: "c2", folder: "E:\\\\dev\\\\demoapp", folder_key: "e:\\\\dev\\\\demoapp", kind: "task", status: "backlog", title: "DemoApp 2", body: "", position: 2000, sessions: [] }},
  {{ id: "b1", folder: "E:\\\\dev\\\\bridge", folder_key: "e:\\\\dev\\\\bridge", kind: "brain_dump", status: "backlog", title: "Bridge dump", body: "", position: 1000, sessions: [] }},
  {{ id: "g1", folder: null, folder_key: "", kind: "note", status: "backlog", title: "General note", body: "", position: 1000, sessions: [] }},
];

storeMod.setSettings({{
  saved_folders: [
    {{ path: "E:\\\\dev\\\\demoapp", collapsed: false }},
    {{ path: "E:\\\\dev\\\\bridge", collapsed: false }},
  ],
}});
storeMod.setSessions([
  {{ session_id: "s-scratch", folder: "E:\\\\dev\\\\scratch", title: "Scratch run", harness: "claude", state: "idle" }},
]);
storeMod.setView("backlog");
storeMod.setBacklog({{ items: dbItems.map((x) => ({{ ...x }})) }});

const actions = {{
  ws: {{
    call: async (op, params = {{}}) => {{
      if (op === "backlog_reorder") {{
        if ("id" in params || !params.item_id) {{
          throw new Error("backlog_reorder must use item_id, never id: " + JSON.stringify(params));
        }}
        reorderCalls.push(params);
        const it = dbItems.find((x) => x.id === params.item_id);
        if ("folder" in params) {{
          it.folder = params.folder || null;
          it.folder_key = params.folder ? storeMod.normalizeFolderKey(params.folder) : "";
        }}
        if (params.before_id) it.position = 500;
        else if (params.after_id) it.position = 2500;
        else it.position = 3000;
        return {{ item: {{ ...it }} }};
      }}
      return {{}};
    }},
  }},
  saveSettings: async (patch) => {{
    savedSettingsPatches.push(patch);
    storeMod.setSettings({{ ...storeMod.store.settings, ...patch }});
  }},
  openDraftInFolder: () => {{}},
  openSessionInFocusedPane: () => {{}},
  openBacklogLaunch: (itemId, opts) => launchCalls.push({{ itemId, opts }}),
  assignBacklogItemFolder: (itemId, folder) => assignCalls.push({{ itemId, folder }}),
}};

const backlogCtrl = backlogMod.initBacklog(backlogRootEl, actions);
const sessionsCtrl = sessionsMod.initSessions(actions);
backlogCtrl.render();
sessionsCtrl.render();

const findRow = (id) => backlogRootEl.querySelectorAll(".backlog-item-row").find((r) => r.dataset.itemId === id);
const findSec = (key) => backlogRootEl.querySelectorAll(".backlog-project-section").find((s) => s.dataset.folderKey === key);

// --- 1. Intra-backlog drag-reorder (drop-before) ---
{{
  const c1 = findRow("c1");
  const c2 = findRow("c2");
  const dt = makeDataTransfer();
  c2.dispatch("dragstart", {{ dataTransfer: dt }});
  const ov = c1.dispatch("dragover", {{ dataTransfer: dt, clientY: 8 }});
  if (!ov.defaultPrevented || !c1.classList.contains("drop-before") || c1.classList.contains("drop-after")) {{
    throw new Error("Expected drop-before indicator on top half of c1");
  }}
  c1.dispatch("drop", {{ dataTransfer: dt, clientY: 8 }});
  await Promise.resolve();
  await Promise.resolve();
  if (
    reorderCalls.length !== 1 ||
    reorderCalls[0].item_id !== "c2" ||
    reorderCalls[0].before_id !== "c1" ||
    "after_id" in reorderCalls[0]
  ) {{
    throw new Error("Intra-list drop-before payload mismatch: " + JSON.stringify(reorderCalls));
  }}
  if (c1.classList.contains("drop-before")) {{
    throw new Error("drop-before class was not cleared after drop");
  }}
}}

// --- 2. Intra-backlog drag-reorder (drop-after) ---
{{
  const c1 = findRow("c1");
  const c2 = findRow("c2");
  const dt = makeDataTransfer();
  c1.dispatch("dragstart", {{ dataTransfer: dt }});
  const ov = c2.dispatch("dragover", {{ dataTransfer: dt, clientY: 32 }});
  if (!ov.defaultPrevented || !c2.classList.contains("drop-after")) {{
    throw new Error("Expected drop-after indicator on bottom half of c2");
  }}
  c2.dispatch("drop", {{ dataTransfer: dt, clientY: 32 }});
  await Promise.resolve();
  await Promise.resolve();
  if (
    reorderCalls.length !== 2 ||
    reorderCalls[1].item_id !== "c1" ||
    reorderCalls[1].after_id !== "c2"
  ) {{
    throw new Error("Intra-list drop-after payload mismatch: " + JSON.stringify(reorderCalls));
  }}
}}

// --- 3. Cross-project section drop (pinned project & General) ---
{{
  const b1 = findRow("b1");
  const demoappSec = findSec("e:\\\\dev\\\\demoapp");
  const dt = makeDataTransfer();
  b1.dispatch("dragstart", {{ dataTransfer: dt }});
  const ov = demoappSec.dispatch("dragover", {{ dataTransfer: dt }});
  if (!ov.defaultPrevented || !demoappSec.classList.contains("is-drop-target")) {{
    throw new Error("Expected is-drop-target on cross-project section dragover");
  }}
  demoappSec.dispatch("drop", {{ dataTransfer: dt }});
  await Promise.resolve();
  await Promise.resolve();
  if (
    reorderCalls.length !== 3 ||
    reorderCalls[2].item_id !== "b1" ||
    reorderCalls[2].folder !== "E:\\\\dev\\\\demoapp"
  ) {{
    throw new Error("Cross-project section drop payload mismatch: " + JSON.stringify(reorderCalls));
  }}

  // Drop onto General (Unassigned)
  const c1 = findRow("c1");
  const genSec = findSec("");
  const dtGen = makeDataTransfer();
  c1.dispatch("dragstart", {{ dataTransfer: dtGen }});
  genSec.dispatch("dragover", {{ dataTransfer: dtGen }});
  genSec.dispatch("drop", {{ dataTransfer: dtGen }});
  await Promise.resolve();
  await Promise.resolve();
  if (
    reorderCalls.length !== 4 ||
    reorderCalls[3].item_id !== "c1" ||
    reorderCalls[3].folder !== null
  ) {{
    throw new Error("Cross-project drop onto General failed: " + JSON.stringify(reorderCalls));
  }}
}}

// --- 4. Cross-project drop onto a row inside another section (fires once, passes folder + before_id) ---
{{
  const g1 = findRow("g1");
  const b1InDemoApp = findRow("b1");
  const dt = makeDataTransfer();
  g1.dispatch("dragstart", {{ dataTransfer: dt }});
  b1InDemoApp.dispatch("dragover", {{ dataTransfer: dt, clientY: 6 }});
  b1InDemoApp.dispatch("drop", {{ dataTransfer: dt, clientY: 6 }});
  await Promise.resolve();
  await Promise.resolve();
  if (
    reorderCalls.length !== 5 ||
    reorderCalls[4].item_id !== "g1" ||
    reorderCalls[4].folder !== "E:\\\\dev\\\\demoapp" ||
    reorderCalls[4].before_id !== "b1"
  ) {{
    throw new Error("Cross-project row drop mismatch (or bubbled twice): " + JSON.stringify(reorderCalls));
  }}
}}

// --- 5. Sidebar saved-folder reorder remains completely unaffected ---
{{
  const folderGroups = sessionListEl.querySelectorAll(".folder-group");
  if (folderGroups.length !== 2) throw new Error("Expected 2 saved .folder-group elements");
  const demoappFg = folderGroups[0];
  const bridgeFg = folderGroups[1];
  const dtFolder = makeDataTransfer();
  demoappFg.querySelector(".folder-header").dispatch("dragstart", {{ dataTransfer: dtFolder }});
  const ov = bridgeFg.dispatch("dragover", {{ dataTransfer: dtFolder, clientY: 32 }});
  if (!ov.defaultPrevented || !bridgeFg.classList.contains("drop-after")) {{
    throw new Error("Saved folder reorder dragover broken");
  }}
  if (bridgeFg.classList.contains("backlog-drop-over") || bridgeFg.querySelector(".folder-backlog-drop-badge")) {{
    throw new Error("Saved folder drag must NOT show backlog drop highlight");
  }}
  bridgeFg.dispatch("drop", {{ dataTransfer: dtFolder, clientY: 32 }});
  await Promise.resolve();
  if (
    savedSettingsPatches.length !== 1 ||
    savedSettingsPatches[0].saved_folders[0].path !== "E:\\\\dev\\\\bridge" ||
    launchCalls.length !== 0 ||
    assignCalls.length !== 0
  ) {{
    throw new Error("Saved folder drop did not reorder cleanly: " + JSON.stringify({{ savedSettingsPatches, launchCalls, assignCalls }}));
  }}
  sessionsCtrl.render();
}}

// --- 6. Sidebar .folder-group normal drop (Launch) vs Shift+drop (Assign only) ---
{{
  const bridgeFg = sessionListEl.querySelectorAll(".folder-group").find((g) => g.dataset.folderKey === "e:\\\\dev\\\\bridge");
  const demoappFg = sessionListEl.querySelectorAll(".folder-group").find((g) => g.dataset.folderKey === "e:\\\\dev\\\\demoapp");
  if (!bridgeFg || !demoappFg) throw new Error("Missing sidebar .folder-group elements");

  // Normal drop -> openBacklogLaunch
  storeMod.setDraggingBacklogItem("b1");
  const dtRun = makeDataTransfer({{ [backlogMod.BACKLOG_ITEM_MIME]: "b1" }});
  const ovRun = demoappFg.dispatch("dragover", {{ dataTransfer: dtRun, shiftKey: false }});
  if (!ovRun.defaultPrevented || !demoappFg.classList.contains("backlog-drop-over")) {{
    throw new Error("Sidebar .folder-group did not highlight for backlog item dragover");
  }}
  if (demoappFg.classList.contains("drop-before") || demoappFg.classList.contains("drop-after")) {{
    throw new Error("Backlog item drag must NOT show folder-reorder drop-before/drop-after classes");
  }}
  const badge = demoappFg.querySelector(".folder-backlog-drop-badge");
  if (!badge || !badge.textContent.includes("Drop to run in demoapp") || !badge.textContent.includes("Shift")) {{
    throw new Error("Unexpected sidebar drop highlight badge text: " + (badge ? badge.textContent : "none"));
  }}
  demoappFg.dispatch("drop", {{ dataTransfer: dtRun, shiftKey: false }});
  if (
    launchCalls.length !== 1 ||
    launchCalls[0].itemId !== "b1" ||
    launchCalls[0].opts.folder !== "E:\\\\dev\\\\demoapp" ||
    assignCalls.length !== 0
  ) {{
    throw new Error("Normal sidebar drop did not call openBacklogLaunch: " + JSON.stringify({{ launchCalls, assignCalls }}));
  }}
  if (demoappFg.classList.contains("backlog-drop-over") || demoappFg.querySelector(".folder-backlog-drop-badge")) {{
    throw new Error("Sidebar drop highlight not cleared after drop");
  }}
  if (storeMod.store.draggingBacklogItemId !== null) {{
    throw new Error("draggingBacklogItemId not cleared after sidebar drop");
  }}

  // Shift+drop -> assignBacklogItemFolder (zero launch sheet)
  storeMod.setDraggingBacklogItem("g1");
  const dtAssign = makeDataTransfer({{ [backlogMod.BACKLOG_ITEM_MIME]: "g1" }});
  bridgeFg.dispatch("dragover", {{ dataTransfer: dtAssign, shiftKey: true }});
  const assignBadge = bridgeFg.querySelector(".folder-backlog-drop-badge");
  if (!bridgeFg.classList.contains("backlog-drop-assign") || !assignBadge || !assignBadge.textContent.toLowerCase().includes("assign")) {{
    throw new Error("Shift+dragover did not show assign-only highlight: " + (assignBadge ? assignBadge.textContent : "none"));
  }}
  bridgeFg.dispatch("drop", {{ dataTransfer: dtAssign, shiftKey: true }});
  if (
    assignCalls.length !== 1 ||
    assignCalls[0].itemId !== "g1" ||
    assignCalls[0].folder !== "E:\\\\dev\\\\bridge" ||
    launchCalls.length !== 1
  ) {{
    throw new Error("Shift+drop on sidebar folder mismatch: " + JSON.stringify({{ launchCalls, assignCalls }}));
  }}

  // Dragleave clears highlight cleanly
  storeMod.setDraggingBacklogItem("c1");
  const dtLeave = makeDataTransfer({{ [backlogMod.BACKLOG_ITEM_MIME]: "c1" }});
  bridgeFg.dispatch("dragover", {{ dataTransfer: dtLeave, shiftKey: false }});
  bridgeFg.dispatch("dragleave", {{ relatedTarget: null }});
  if (bridgeFg.classList.contains("backlog-drop-over") || bridgeFg.querySelector(".folder-backlog-drop-badge")) {{
    throw new Error("dragleave did not clear sidebar backlog drop highlight");
  }}
}}

// --- 7. Unpinned .other-folder-group also supports normal drop and Shift+drop ---
{{
  const scratchFg = sessionListEl.querySelectorAll(".other-folder-group").find((g) => g.dataset.folderKey === "e:\\\\dev\\\\scratch");
  if (!scratchFg) throw new Error("Missing unpinned .other-folder-group for scratch");

  storeMod.setDraggingBacklogItem("c1");
  const dt1 = makeDataTransfer({{ [backlogMod.BACKLOG_ITEM_MIME]: "c1" }});
  const ov1 = scratchFg.dispatch("dragover", {{ dataTransfer: dt1, shiftKey: false }});
  if (!ov1.defaultPrevented || !scratchFg.classList.contains("backlog-drop-over")) {{
    throw new Error("Unpinned .other-folder-group did not accept backlog dragover");
  }}
  scratchFg.dispatch("drop", {{ dataTransfer: dt1, shiftKey: false }});
  if (launchCalls.length !== 2 || launchCalls[1].itemId !== "c1" || launchCalls[1].opts.folder !== "E:\\\\dev\\\\scratch") {{
    throw new Error("Normal drop on .other-folder-group failed: " + JSON.stringify(launchCalls));
  }}

  storeMod.setDraggingBacklogItem("c2");
  const dt2 = makeDataTransfer({{ [backlogMod.BACKLOG_ITEM_MIME]: "c2" }});
  scratchFg.dispatch("dragover", {{ dataTransfer: dt2, shiftKey: true }});
  scratchFg.dispatch("drop", {{ dataTransfer: dt2, shiftKey: true }});
  if (assignCalls.length !== 2 || assignCalls[1].itemId !== "c2" || assignCalls[1].folder !== "E:\\\\dev\\\\scratch" || launchCalls.length !== 2) {{
    throw new Error("Shift+drop on .other-folder-group failed: " + JSON.stringify({{ assignCalls, launchCalls }}));
  }}
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-014 Task 5 drag-drop check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on014_task6_backlog_launch_sheet_promptify_and_linking():
    app_js = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    for token in (
        "openBacklogLaunch",
        "assignBacklogItemFolder",
        "launchFromBacklog",
        "saveBacklogLastLaunch",
        "backlog_link_session",
    ):
        assert token in app_js, f"Missing Task 6 wiring token {token} in app.js"

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    handoff_uri = (GUI_DIR / "js" / "handoff.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.includes(",")) {{
    return s.split(",").some((part) => matchesSimple(el, part));
  }}
  if (s.includes("[")) {{
    const m = s.match(/^([^\\[]*)\\[([^=\\]]+)(?:=["']?([^"'\\]]+)["']?)?\\]$/);
    if (m) {{
      if (m[1] && !matchesSimple(el, m[1])) return false;
      const attrVal = el.getAttribute(m[2]);
      if (m[3] !== undefined) return attrVal === m[3];
      return attrVal !== null;
    }}
  }}
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{ setProperty() {{}}, removeProperty() {{}} }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.checked = false;
    this.selected = false;
    this.title = "";
    this.type = "";
    this.placeholder = "";
    this.rows = 4;
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  get options() {{ return this.children.filter((c) => c.tagName === "OPTION"); }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.nodeType === 3 ? c.nodeValue : c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.isFrag) {{ for (const ch of c.children) this.appendChild(ch); return c; }}
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    if (this.tagName === "SELECT" && c.tagName === "OPTION" && c.selected) this.value = c.value;
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{
    this.attrs[k] = String(v);
    if (k === "id") this.id = String(v);
    if (k.startsWith("data-")) {{
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      this.dataset[camel] = String(v);
    }}
  }}
  getAttribute(k) {{
    if (k in this.attrs) return this.attrs[k];
    if (k === "type" && this.type) return String(this.type);
    if (k.startsWith("data-")) {{
      const camel = k.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
      if (camel in this.dataset) return String(this.dataset[camel]);
    }}
    return null;
  }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  removeEventListener(ev, fn) {{
    if (this.listeners[ev]) this.listeners[ev] = this.listeners[ev].filter((f) => f !== fn);
  }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      currentTarget: this,
      defaultPrevented: false,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{}},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{
    if (this.disabled) return;
    return this.dispatch("click");
  }}
  focus() {{ globalThis.document.activeElement = this; }}
  select() {{}}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (n) => {{
      for (const c of n.children || []) {{
        if (c.nodeType === 1) {{
          if (matchesSimple(c, sel)) out.push(c);
          walk(c);
        }}
      }}
    }};
    walk(this);
    return out;
  }}
}}

const storageMap = new Map();
globalThis.localStorage = {{
  getItem(k) {{ return storageMap.has(k) ? storageMap.get(k) : null; }},
  setItem(k, v) {{ storageMap.set(k, String(v)); }},
  removeItem(k) {{ storageMap.delete(k); }},
}};
globalThis.requestAnimationFrame = (fn) => fn();

const byId = new Map();
const body = new El("body");
const handoffModal = new El("div", "handoff-modal");
handoffModal.hidden = true;
byId.set("handoff-modal", handoffModal);
body.appendChild(handoffModal);

globalThis.window = {{}};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}}, style: {{ setProperty() {{}} }} }},
  activeElement: null,
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createTextNode: (v) => ({{ nodeType: 3, nodeValue: String(v), textContent: String(v) }}),
  createDocumentFragment: () => ({{ isFrag: true, children: [], appendChild(c) {{ this.children.push(c); }} }}),
  addEventListener() {{}},
  removeEventListener() {{}},
}};

const storeMod = await import({json.dumps(store_uri)});
const handoffMod = await import({json.dumps(handoff_uri)});

storeMod.setHarnesses({{
  harnesses: {{
    claude: {{
      options: [
        {{ name: "model", value: "opus", choices: [{{ value: "opus", label: "Opus 5.5" }}, {{ value: "sonnet", label: "Sonnet 5.5" }}] }},
        {{ name: "effort", value: "high", choices: [{{ value: "low", label: "Low" }}, {{ value: "medium", label: "Medium" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "auto", choices: [{{ value: "default", label: "Default" }}, {{ value: "auto", label: "Auto" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
    agy: {{
      options: [
        {{ name: "model", value: "gemini-4-hydrogen", choices: [{{ value: "gemini-4-hydrogen", label: "Hydrogen" }}, {{ value: "gemini-4-neon", label: "Neon" }}] }},
        {{ name: "effort", value: "low", choices: [{{ value: "low", label: "Low" }}, {{ value: "high", label: "High" }}] }},
        {{ name: "mode", value: "default", choices: [{{ value: "default", label: "Default" }}, {{ value: "accept-edits", label: "Accept edits" }}, {{ value: "plan", label: "Plan" }}] }},
      ],
    }},
  }},
  default_harness: "claude",
}});

storeMod.setBlueprints({{
  blueprints: [
    {{
      id: "builtin:promptify",
      name: "promptify",
      display_title: "Promptify",
      source: "builtin",
      harness: "",
      model: "",
      effort: "high",
      mode: "plan",
      read_only: true,
    }},
    {{
      id: "library:reviewer",
      name: "reviewer",
      display_title: "Code Reviewer",
      source: "library",
      harness: "agy",
      model: "gemini-4-neon",
      effort: "high",
      mode: "plan",
      read_only: true,
    }},
  ],
  warnings: [],
}});

const backlogLaunches = [];
const plainHandoffs = [];
const actions = {{
  handoffToFreshSession: async (params, placementOpts) => {{
    plainHandoffs.push({{ params, placementOpts }});
    return {{ session_id: "s-plain", incarnation: 1 }};
  }},
  launchFromBacklog: async (params, placementOpts) => {{
    backlogLaunches.push({{ params, placementOpts }});
    return {{ session_id: "s-bl-" + backlogLaunches.length, incarnation: 1 }};
  }},
}};

const ctrl = handoffMod.initHandoff(actions);

// 1. Item dropped onto a DIFFERENT folder: item.default_* beats lastLaunch & harness defaults,
//    title is "Run task in bridge", link-folder checkbox is shown & checked, Start button gets focus,
//    and pressing Enter launches immediately.
storeMod.saveBacklogLastLaunch({{
  harness: "claude",
  model: "sonnet",
  effort: "low",
  mode: "default",
}});

const taskWithDefaults = {{
  id: "t-def",
  kind: "task",
  status: "backlog",
  title: "Fix seek bar",
  body: "Handle HLS live edge cleanly.",
  folder: "E:\\\\dev\\\\demoapp",
  folder_key: "e:\\\\dev\\\\demoapp",
  default_harness: "agy",
  default_model: "gemini-4-neon",
  default_effort: "high",
  default_mode: "acceptEdits",
  default_blueprint_id: null,
}};

ctrl.openHandoffModal({{
  backlogItem: taskWithDefaults,
  folder: "E:\\\\dev\\\\bridge",
}});

const titleEl1 = handoffModal.querySelector("#handoff-modal-title");
if (!titleEl1 || titleEl1.textContent !== "Run task in bridge") {{
  throw new Error("Expected title 'Run task in bridge', got: " + (titleEl1 ? titleEl1.textContent : "none"));
}}
const promptTa1 = handoffModal.querySelector(".handoff-prompt-textarea");
if (!promptTa1 || promptTa1.value !== "# Fix seek bar\\n\\nHandle HLS live edge cleanly.") {{
  throw new Error("Prompt from buildPromptFromItem mismatch: " + (promptTa1 ? promptTa1.value : "none"));
}}
const linkCb1 = handoffModal.querySelector('[data-control="handoff-link-folder"]');
if (!linkCb1 || linkCb1.parentNode.hidden || !linkCb1.checked) {{
  throw new Error("Expected visible checked 'Link / move item to this folder' checkbox when folder differs");
}}
if (!handoffModal.textContent.includes("Link / move item to this folder")) {{
  throw new Error("Missing 'Link / move item to this folder' label text");
}}
const hSel1 = handoffModal.querySelector('select[data-control="handoff-harness"]');
const mSel1 = handoffModal.querySelector('select[data-option="model"]');
const eSel1 = handoffModal.querySelector('select[data-option="effort"]');
const mdSel1 = handoffModal.querySelector('select[data-option="mode"]');
if (
  hSel1?.value !== "agy" ||
  mSel1?.value !== "gemini-4-neon" ||
  eSel1?.value !== "high" ||
  mdSel1?.value !== "accept-edits"
) {{
  throw new Error("Item sticky defaults did not win precedence: " + JSON.stringify({{ h: hSel1?.value, m: mSel1?.value, e: eSel1?.value, mode: mdSel1?.value }}));
}}
const sendBtn1 = handoffModal.querySelector(".handoff-btn-send");
if (globalThis.document.activeElement !== sendBtn1) {{
  throw new Error("Expected initial focus on Start & send now button for fast Enter launch");
}}
// Pressing Enter on Start & send now launches immediately
sendBtn1.dispatch("keydown", {{ key: "Enter" }});
await Promise.resolve();
await Promise.resolve();
if (backlogLaunches.length !== 1) {{
  throw new Error("Pressing Enter on Start & send now did not submit backlog launch");
}}
const l1 = backlogLaunches[0].params;
if (
  l1.itemId !== "t-def" ||
  l1.folder !== "E:\\\\dev\\\\bridge" ||
  l1.harness !== "agy" ||
  l1.options.model !== "gemini-4-neon" ||
  l1.options.effort !== "high" ||
  l1.options.mode !== "accept-edits" ||
  l1.role !== "work" ||
  l1.sendNow !== true ||
  l1.linkFolder !== true ||
  !handoffModal.hidden
) {{
  throw new Error("Unexpected first backlog launch payload: " + JSON.stringify(l1));
}}

// 2. Item with NO sticky defaults inherits getBacklogLastLaunch() over harness defaults;
//    same folder hides link-folder checkbox; Ctrl+Enter in prompt launches immediately.
const taskNoDefaults = {{
  id: "t-last",
  kind: "task",
  status: "ready",
  title: "Polish layout",
  body: "",
  folder: "E:\\\\dev\\\\demoapp",
  folder_key: "e:\\\\dev\\\\demoapp",
  default_harness: null,
  default_model: null,
  default_effort: null,
  default_mode: null,
  default_blueprint_id: null,
}};
ctrl.openHandoffModal({{
  backlogItem: taskNoDefaults,
  folder: "E:\\\\dev\\\\demoapp",
}});
const linkCb2 = handoffModal.querySelector('[data-control="handoff-link-folder"]');
if (!linkCb2 || !linkCb2.parentNode.hidden) {{
  throw new Error("Link-folder checkbox should be hidden when target folder matches item folder");
}}
if (
  handoffModal.querySelector('select[data-control="handoff-harness"]')?.value !== "claude" ||
  handoffModal.querySelector('select[data-option="model"]')?.value !== "sonnet" ||
  handoffModal.querySelector('select[data-option="effort"]')?.value !== "low" ||
  handoffModal.querySelector('select[data-option="mode"]')?.value !== "default"
) {{
  throw new Error("Last-launch defaults did not beat harness defaults");
}}
handoffModal.querySelector(".handoff-prompt-textarea").dispatch("keydown", {{ key: "Enter", ctrlKey: true }});
await Promise.resolve();
await Promise.resolve();
if (backlogLaunches.length !== 2 || backlogLaunches[1].params.linkFolder !== false || backlogLaunches[1].params.sendNow !== true) {{
  throw new Error("Ctrl+Enter inside prompt textarea failed: " + JSON.stringify(backlogLaunches[1]));
}}

// 3. No item defaults & no lastLaunch -> falls back to harness default; empty folder focuses folder input
storageMap.delete("bridge.backlogLastLaunch");
storeMod.saveLastFolder("");
const unassignedTask = {{
  id: "t-gen",
  kind: "task",
  status: "backlog",
  title: "Unassigned idea",
  body: "Notes here",
  folder: null,
  folder_key: "",
}};
ctrl.openHandoffModal({{
  backlogItem: unassignedTask,
  folder: "",
}});
const folderInput3 = handoffModal.querySelector('input[type="text"]');
if (globalThis.document.activeElement !== folderInput3) {{
  throw new Error("Expected focus on folder input when folder is empty");
}}
if (
  handoffModal.querySelector('select[data-control="handoff-harness"]')?.value !== "claude" ||
  handoffModal.querySelector('select[data-option="model"]')?.value !== "opus" ||
  handoffModal.querySelector('select[data-option="effort"]')?.value !== "high" ||
  handoffModal.querySelector('select[data-option="mode"]')?.value !== "auto"
) {{
  throw new Error("Harness default fallback mismatch");
}}
// Typing a folder reveals checked link-folder checkbox and updates title
folderInput3.value = "E:\\\\dev\\\\demoapp";
folderInput3.dispatch("input");
if (handoffModal.querySelector("#handoff-modal-title")?.textContent !== "Run task in demoapp") {{
  throw new Error("Title did not update dynamically when folder typed");
}}
const linkCb3 = handoffModal.querySelector('[data-control="handoff-link-folder"]');
if (!linkCb3 || linkCb3.parentNode.hidden || !linkCb3.checked) {{
  throw new Error("Link-folder checkbox did not reveal after entering folder");
}}
linkCb3.checked = false;
handoffModal.querySelector(".handoff-btn-compose").click();
await Promise.resolve();
await Promise.resolve();
if (backlogLaunches.length !== 3 || backlogLaunches[2].params.sendNow !== false || backlogLaunches[2].params.linkFolder !== false) {{
  throw new Error("Start & open in composer with unchecked linkFolder mismatch: " + JSON.stringify(backlogLaunches[2]));
}}

// 4. 1-click Promptify preset on a brain_dump pre-selects builtin:promptify + plan mode + role:'promptify'
storeMod.saveBacklogLastLaunch({{ harness: "claude", model: "sonnet", effort: "low", mode: "auto" }});
const brainDump = {{
  id: "d-1",
  kind: "brain_dump",
  status: "backlog",
  title: "DVR overhaul",
  body: "- Fix scrubber\\n- Keyboard seek",
  folder: "E:\\\\dev\\\\demoapp",
  folder_key: "e:\\\\dev\\\\demoapp",
}};
ctrl.openHandoffModal({{
  backlogItem: brainDump,
  folder: "E:\\\\dev\\\\demoapp",
  preset: "promptify",
}});
if (handoffModal.querySelector("#handoff-modal-title")?.textContent !== "Promptify brain dump in demoapp") {{
  throw new Error("Promptify modal title mismatch: " + handoffModal.querySelector("#handoff-modal-title")?.textContent);
}}
if (handoffModal.querySelector('select[data-control="handoff-blueprint"]')?.value !== "builtin:promptify") {{
  throw new Error("Promptify preset did not pre-select builtin:promptify");
}}
if (handoffModal.querySelector('select[data-option="mode"]')?.value !== "plan") {{
  throw new Error("Promptify preset mode should stay 'plan', got: " + handoffModal.querySelector('select[data-option="mode"]')?.value);
}}
handoffModal.querySelector(".handoff-btn-send").click();
await Promise.resolve();
await Promise.resolve();
if (
  backlogLaunches.length !== 4 ||
  backlogLaunches[3].params.blueprintId !== "builtin:promptify" ||
  backlogLaunches[3].params.role !== "promptify" ||
  backlogLaunches[3].params.preset !== "promptify"
) {{
  throw new Error("Promptify launch payload mismatch: " + JSON.stringify(backlogLaunches[3]));
}}

// 5. Regular non-backlog handoff remains completely intact
ctrl.openHandoffModal({{
  folder: "E:\\\\dev\\\\bridge",
  promptText: "Regular handoff",
}});
if (handoffModal.querySelector('[data-control="handoff-link-folder"]')) {{
  throw new Error("Regular handoff modal must not render backlog link-folder checkbox");
}}
handoffModal.querySelector(".handoff-btn-send").click();
await Promise.resolve();
await Promise.resolve();
if (plainHandoffs.length !== 1 || backlogLaunches.length !== 4) {{
  throw new Error("Regular handoff did not route to handoffToFreshSession");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-014 Task 6 backlog launch sheet check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on019_sidebar_sorts_sessions_by_last_active_timeline_order():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.title = "";
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.window = {{ addEventListener() {{}} }};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}}, style: {{ setProperty() {{}} }} }},
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  addEventListener() {{}},
}};

const listEl = reg("div", "session-list");
reg("div", "agents-shelf");

const storeMod = await import({json.dumps(store_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});

if (typeof sessionsMod.compareSessions !== "function") {{
  throw new Error("Expected compareSessions to be exported from sessions.js");
}}

storeMod.setSettings({{
  saved_folders: [{{ path: "E:\\\\dev\\\\bridge", collapsed: false }}],
}});

storeMod.setSessions([
  // Deliberately scramble alphabetical titles and states relative to last_active_at
  {{ session_id: "s-oldest-failed", folder: "E:\\\\dev\\\\bridge", title: "AAA Old Failed", harness: "claude", state: "failed", created_at: 1000, last_active_at: 1100 }},
  {{ session_id: "s-old-idle-unseen", folder: "E:\\\\dev\\\\bridge", title: "BBB Old Idle Unseen", harness: "claude", state: "idle", unseen_done: true, created_at: 1500, last_active_at: 1600 }},
  {{ session_id: "s-recent-stopped", folder: "E:\\\\dev\\\\bridge", title: "ZZZ Recent Stopped", harness: "agy", state: "stopped", created_at: 3000, last_active_at: 3500 }},
  {{ session_id: "s-newest-working", folder: "E:\\\\dev\\\\bridge", title: "MMM Working Now", harness: "claude", state: "working", created_at: 3900, last_active_at: 4000 }},
  {{ session_id: "s-mid-waiting", folder: "E:\\\\dev\\\\bridge", title: "CCC Waiting Mid", harness: "agy", state: "waiting", created_at: 2000, last_active_at: 2500 }},
  {{ session_id: "s-tie-older-created", folder: "E:\\\\dev\\\\bridge", title: "DDD Tie A", harness: "claude", state: "stopped", created_at: 1200, last_active_at: 1400 }},
  {{ session_id: "s-tie-newer-created", folder: "E:\\\\dev\\\\bridge", title: "EEE Tie B", harness: "claude", state: "stopped", created_at: 1300, last_active_at: 1400 }},
  // Unpinned Other sessions folders (older folder first in input array, newer second)
  {{ session_id: "o-old-1", folder: "E:\\\\dev\\\\alpha-old", title: "Alpha Folder Older", harness: "claude", state: "stopped", created_at: 100, last_active_at: 200 }},
  {{ session_id: "o-new-older", folder: "E:\\\\dev\\\\zeta-recent", title: "AAA In Recent Folder", harness: "claude", state: "stopped", created_at: 500, last_active_at: 600 }},
  {{ session_id: "o-new-waiting", folder: "E:\\\\dev\\\\zeta-recent", title: "ZZZ Newer Waiting", harness: "agy", state: "waiting", created_at: 2800, last_active_at: 3200 }},
]);

const ctrl = sessionsMod.initSessions({{
  openSessionInFocusedPane() {{}},
  openDraftInFolder() {{}},
  resumeSession: async () => {{}},
  stopSession: async () => {{}},
  saveSettings: async () => {{}},
}});
ctrl.render();

// Folders start collapsed on launch (ON-023); expand them to inspect full timeline order including stopped/failed rows
listEl.querySelector(".folder-group").querySelector(".folder-toggle-btn").click();
for (const key of ["e:\\\\dev\\\\zeta-recent", "e:\\\\dev\\\\alpha-old"]) {{
  listEl
    .querySelectorAll(".other-folder-group")
    .find((g) => g.dataset.folderKey === key)
    .querySelector(".other-folder-toggle-btn")
    .click();
}}

// 1. Pinned Needs-you strip sorts waiting sessions newest-first
const needsStrip = listEl.querySelector(".needs-you-strip");
if (!needsStrip) throw new Error("Expected pinned Needs-you strip");
const needsIds = needsStrip.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(needsIds) !== JSON.stringify(["o-new-waiting", "s-mid-waiting"])) {{
  throw new Error("Needs-you strip not sorted by last_active_at desc: " + JSON.stringify(needsIds));
}}

// 2. Saved folder sorts strictly by last_active_at desc (tie-break by created_at desc)
const savedFolder = listEl.querySelector(".folder-group");
const savedIds = savedFolder.querySelectorAll(".session-row").map((r) => r.dataset.session);
const expectedSaved = [
  "s-newest-working",
  "s-recent-stopped",
  "s-mid-waiting",
  "s-old-idle-unseen",
  "s-tie-newer-created",
  "s-tie-older-created",
  "s-oldest-failed",
];
if (JSON.stringify(savedIds) !== JSON.stringify(expectedSaved)) {{
  throw new Error("Saved folder not in timeline order:\\n  got:      " + JSON.stringify(savedIds) + "\\n  expected: " + JSON.stringify(expectedSaved));
}}

// 3. Row tooltip includes formatted Last active datetime
const recentRow = savedFolder.querySelectorAll(".session-row").find((r) => r.dataset.session === "s-recent-stopped");
if (!recentRow || !recentRow.title.includes("Last active:")) {{
  throw new Error("Expected session row tooltip to include Last active datetime, got: " + (recentRow ? recentRow.title : "missing"));
}}

// 4. Other sessions folders sort by their newest session desc, and sessions inside sort by last_active_at desc
const otherGroups = listEl.querySelectorAll(".other-folder-group");
const otherFolderKeys = otherGroups.map((g) => g.dataset.folderKey);
if (JSON.stringify(otherFolderKeys) !== JSON.stringify(["e:\\\\dev\\\\zeta-recent", "e:\\\\dev\\\\alpha-old"])) {{
  throw new Error("Other sessions folders not sorted by most recent activity: " + JSON.stringify(otherFolderKeys));
}}
const recentOtherIds = otherGroups[0].querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(recentOtherIds) !== JSON.stringify(["o-new-waiting", "o-new-older"])) {{
  throw new Error("Sessions inside Other folder not sorted by last_active_at desc: " + JSON.stringify(recentOtherIds));
}}

// 5. Updating last_active_at alone (same state) invalidates render cache and reorders rows
const updated = Array.from(storeMod.store.sessions.values()).map((s) =>
  s.session_id === "s-old-idle-unseen" ? {{ ...s, last_active_at: 9999 }} : s
);
storeMod.setSessions(updated);
ctrl.render();
const reorderedIds = listEl.querySelector(".folder-group").querySelectorAll(".session-row").map((r) => r.dataset.session);
if (reorderedIds[0] !== "s-old-idle-unseen") {{
  throw new Error("Updating last_active_at alone did not reorder sidebar rows: " + JSON.stringify(reorderedIds));
}}

// 6. Legacy summaries without timestamps fall back deterministically without error
const legacy = [
  {{ session_id: "b", title: "Zeta" }},
  {{ session_id: "a", title: "Alpha" }},
];
legacy.sort(sessionsMod.compareSessions);
if (legacy.map((s) => s.session_id).join(",") !== "a,b") {{
  throw new Error("Legacy timestamp-less fallback failed: " + JSON.stringify(legacy));
}}

// 7. ON-020: formatSessionLastActive formatting (same year, midnight, noon, prior year, invalid) + inline row rendering
if (typeof sessionsMod.formatSessionLastActive !== "function") {{
  throw new Error("Expected formatSessionLastActive to be exported from sessions.js");
}}
const refNow = new Date(2026, 11, 16, 14, 4, 0);
const sameYearPm = new Date(2026, 11, 16, 14, 4, 0).getTime() / 1000;
const midnightTs = new Date(2026, 11, 16, 0, 5, 0).getTime() / 1000;
const noonTs = new Date(2026, 0, 5, 12, 0, 0).getTime() / 1000;
const priorYearTs = new Date(2025, 11, 16, 9, 8, 0).getTime() / 1000;

if (sessionsMod.formatSessionLastActive(sameYearPm, refNow) !== "12/16 2:04 PM") {{
  throw new Error("Unexpected same-year PM format: " + sessionsMod.formatSessionLastActive(sameYearPm, refNow));
}}
if (sessionsMod.formatSessionLastActive(midnightTs, refNow) !== "12/16 12:05 AM") {{
  throw new Error("Unexpected midnight format: " + sessionsMod.formatSessionLastActive(midnightTs, refNow));
}}
if (sessionsMod.formatSessionLastActive(noonTs, refNow) !== "1/5 12:00 PM") {{
  throw new Error("Unexpected noon format: " + sessionsMod.formatSessionLastActive(noonTs, refNow));
}}
if (sessionsMod.formatSessionLastActive(priorYearTs, refNow) !== "12/16/25 9:08 AM") {{
  throw new Error("Unexpected prior-year format: " + sessionsMod.formatSessionLastActive(priorYearTs, refNow));
}}
if (sessionsMod.formatSessionLastActive(null, refNow) !== "" || sessionsMod.formatSessionLastActive(0, refNow) !== "") {{
  throw new Error("Expected empty string for invalid timestamps");
}}

// Inline .session-last-active renders inside .session-row-foot alongside .state-badge
const fixedTs = new Date(new Date().getFullYear(), 11, 16, 14, 4, 0).getTime() / 1000;
storeMod.setSessions([
  {{ session_id: "s-dated", folder: "E:\\\\dev\\\\bridge", title: "Dated Session", harness: "claude", state: "stopped", model: "opus", created_at: fixedTs - 60, last_active_at: fixedTs }},
  {{ session_id: "s-nodate", folder: "E:\\\\dev\\\\bridge", title: "No Date", harness: "claude", state: "stopped", model: "opus" }},
]);
ctrl.render();
const datedRow = listEl.querySelectorAll(".session-row").find((r) => r.dataset.session === "s-dated");
const footEl = datedRow?.querySelector(".session-row-foot");
const timeEl = footEl?.querySelector(".session-last-active");
const badgeEl = footEl?.querySelector(".state-badge");
if (!footEl || !timeEl || !badgeEl) {{
  throw new Error("Expected .session-row-foot with .session-last-active and .state-badge");
}}
if (timeEl.textContent !== "12/16 2:04 PM") {{
  throw new Error("Expected inline date/time '12/16 2:04 PM', got: " + JSON.stringify(timeEl.textContent));
}}
if (badgeEl.textContent !== "Stopped") {{
  throw new Error("Expected .state-badge 'Stopped' in footer, got: " + JSON.stringify(badgeEl.textContent));
}}
const noDateRow = listEl.querySelectorAll(".session-row").find((r) => r.dataset.session === "s-nodate");
if (noDateRow.querySelector(".session-last-active")?.textContent !== "") {{
  throw new Error("Timestamp-less session should render empty .session-last-active");
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-019 sidebar timeline sort check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on022_collapsed_folder_leaves_active_sessions_exposed():
    css_text = STYLE_CSS.read_text(encoding="utf-8")
    rules = _css_rules(css_text)
    assert _selector_has_flex_shrink_zero(rules, ".other-folder-group > *"), (
        ".other-folder-group > * must set flex-shrink: 0"
    )
    assert ".folder-group.collapsed:not(.has-exposed-sessions) .folder-backlog-drop-badge" in css_text
    assert ".other-folder-group.collapsed:not(.has-exposed-sessions) .folder-backlog-drop-badge" in css_text
    assert ".folder-hidden-count" in css_text

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.title = "";
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.window = {{ addEventListener() {{}} }};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}}, style: {{ setProperty() {{}} }} }},
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  addEventListener() {{}},
}};

const listEl = reg("div", "session-list");
reg("div", "agents-shelf");

const storeMod = await import({json.dumps(store_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});

// 1. isActiveSession helper truth table
if (typeof sessionsMod.isActiveSession !== "function") {{
  throw new Error("Expected isActiveSession to be exported from sessions.js");
}}
for (const st of ["starting", "working", "waiting", "idle"]) {{
  if (!sessionsMod.isActiveSession({{ state: st }})) {{
    throw new Error("Expected state '" + st + "' to be active");
  }}
}}
for (const bad of [{{ state: "stopped" }}, {{ state: "failed" }}, {{ state: "unknown" }}, {{}}, null]) {{
  if (sessionsMod.isActiveSession(bad)) {{
    throw new Error("Expected " + JSON.stringify(bad) + " to be inactive");
  }}
}}

// Wire saveSettings so clicking collapse/expand updates store and re-renders
let ctrl = null;
const settingsCalls = [];
ctrl = sessionsMod.initSessions({{
  openSessionInFocusedPane() {{}},
  openDraftInFolder() {{}},
  resumeSession: async () => {{}},
  stopSession: async () => {{}},
  saveSettings: async (patch) => {{
    settingsCalls.push(patch);
    storeMod.setSettings({{ ...storeMod.store.settings, ...patch }});
    ctrl.render();
  }},
}});

storeMod.setSettings({{
  saved_folders: [
    {{ path: "E:\\\\dev\\\\mixed", collapsed: true }},
    {{ path: "E:\\\\dev\\\\past-only", collapsed: true }},
    {{ path: "E:\\\\dev\\\\active-only", collapsed: true }},
    {{ path: "E:\\\\dev\\\\empty", collapsed: true }},
  ],
}});

const baseSessions = [
  // mixed: 4 active (starting, working, waiting, idle) + 2 past (stopped, failed)
  {{ session_id: "m-working", folder: "E:\\\\dev\\\\mixed", title: "Working", harness: "claude", state: "working", last_active_at: 600 }},
  {{ session_id: "m-stopped-new", folder: "E:\\\\dev\\\\mixed", title: "Stopped New", harness: "claude", state: "stopped", last_active_at: 550 }},
  {{ session_id: "m-waiting", folder: "E:\\\\dev\\\\mixed", title: "Waiting", harness: "agy", state: "waiting", last_active_at: 500 }},
  {{ session_id: "m-idle", folder: "E:\\\\dev\\\\mixed", title: "Idle Done", harness: "claude", state: "idle", last_active_at: 400 }},
  {{ session_id: "m-failed", folder: "E:\\\\dev\\\\mixed", title: "Failed Past", harness: "agy", state: "failed", last_active_at: 350 }},
  {{ session_id: "m-starting", folder: "E:\\\\dev\\\\mixed", title: "Starting", harness: "claude", state: "starting", last_active_at: 300 }},
  // past-only: 0 active + 2 past
  {{ session_id: "p-stop", folder: "E:\\\\dev\\\\past-only", title: "Past Stop", harness: "claude", state: "stopped", last_active_at: 200 }},
  {{ session_id: "p-fail", folder: "E:\\\\dev\\\\past-only", title: "Past Fail", harness: "agy", state: "failed", last_active_at: 100 }},
  // active-only: 2 active + 0 past
  {{ session_id: "a-work", folder: "E:\\\\dev\\\\active-only", title: "Active Work", harness: "claude", state: "working", last_active_at: 700 }},
  {{ session_id: "a-idle", folder: "E:\\\\dev\\\\active-only", title: "Active Idle", harness: "agy", state: "idle", last_active_at: 650 }},
  // unpinned Other sessions: mixed (2 active + 2 past) and past-only (1 past)
  {{ session_id: "o-work", folder: "E:\\\\dev\\\\other-mixed", title: "Other Work", harness: "claude", state: "working", last_active_at: 800 }},
  {{ session_id: "o-stop1", folder: "E:\\\\dev\\\\other-mixed", title: "Other Stop 1", harness: "claude", state: "stopped", last_active_at: 750 }},
  {{ session_id: "o-idle", folder: "E:\\\\dev\\\\other-mixed", title: "Other Idle", harness: "agy", state: "idle", last_active_at: 720 }},
  {{ session_id: "o-fail", folder: "E:\\\\dev\\\\other-mixed", title: "Other Fail", harness: "agy", state: "failed", last_active_at: 710 }},
  {{ session_id: "o-past-only", folder: "E:\\\\dev\\\\other-past", title: "Other Past", harness: "claude", state: "stopped", last_active_at: 50 }},
];
storeMod.setSessions(baseSessions);
ctrl.render();

const getSavedGroup = (key) =>
  listEl.querySelectorAll(".folder-group").find((g) => g.dataset.folderKey === key);
const getOtherGroup = (key) =>
  listEl.querySelectorAll(".other-folder-group").find((g) => g.dataset.folderKey === key);

// 2. Saved collapsed folder with mixed sessions exposes active sessions in timeline order and hides stopped/failed
const mixedFg = getSavedGroup("e:\\\\dev\\\\mixed");
if (!mixedFg || !mixedFg.classList.contains("collapsed") || !mixedFg.classList.contains("has-exposed-sessions")) {{
  throw new Error("Collapsed mixed folder missing collapsed/has-exposed-sessions classes: " + mixedFg?.className);
}}
const mixedRows = mixedFg.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(mixedRows) !== JSON.stringify(["m-working", "m-waiting", "m-idle", "m-starting"])) {{
  throw new Error("Collapsed mixed folder exposed wrong sessions: " + JSON.stringify(mixedRows));
}}
if (!mixedFg.querySelector(".folder-sessions.folder-sessions--collapsed")) {{
  throw new Error("Expected .folder-sessions--collapsed wrapper for exposed active sessions");
}}
if (mixedFg.querySelector(".folder-rollup-waiting") || mixedFg.querySelector(".folder-rollup-working")) {{
  throw new Error("Collapsed folder should not show redundant rollup dots when active rows are already exposed");
}}
const mixedHiddenPill = mixedFg.querySelector(".folder-hidden-count");
if (!mixedHiddenPill || mixedHiddenPill.textContent !== "+2" || mixedHiddenPill.dataset.hiddenCount !== "2") {{
  throw new Error("Expected '+2' hidden count pill on mixed collapsed folder, got: " + mixedHiddenPill?.textContent);
}}

// 3. Saved collapsed folder with ONLY past sessions hides all rows and shows '2' (no '+')
const pastFg = getSavedGroup("e:\\\\dev\\\\past-only");
if (!pastFg || !pastFg.classList.contains("collapsed") || pastFg.classList.contains("has-exposed-sessions")) {{
  throw new Error("Collapsed past-only folder classes wrong: " + pastFg?.className);
}}
if (pastFg.querySelectorAll(".session-row").length !== 0 || pastFg.querySelector(".folder-sessions")) {{
  throw new Error("Collapsed past-only folder should render zero session rows and no .folder-sessions body");
}}
const pastHiddenPill = pastFg.querySelector(".folder-hidden-count");
if (!pastHiddenPill || pastHiddenPill.textContent !== "2" || pastHiddenPill.dataset.hiddenCount !== "2") {{
  throw new Error("Expected '2' hidden count pill on past-only collapsed folder, got: " + pastHiddenPill?.textContent);
}}

// 4. Saved collapsed folder with ONLY active sessions exposes both rows and shows no hidden count pill
const activeFg = getSavedGroup("e:\\\\dev\\\\active-only");
if (!activeFg || !activeFg.classList.contains("collapsed") || !activeFg.classList.contains("has-exposed-sessions")) {{
  throw new Error("Collapsed active-only folder classes wrong: " + activeFg?.className);
}}
const activeRows = activeFg.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(activeRows) !== JSON.stringify(["a-work", "a-idle"])) {{
  throw new Error("Collapsed active-only folder rows mismatch: " + JSON.stringify(activeRows));
}}
if (activeFg.querySelector(".folder-hidden-count")) {{
  throw new Error("Collapsed active-only folder with 0 hidden sessions should not render hidden count pill");
}}

// 5. Saved collapsed empty folder shows no body, no empty hint, no hidden pill; expanding reveals empty hint
const emptyFg = getSavedGroup("e:\\\\dev\\\\empty");
if (!emptyFg || emptyFg.querySelector(".folder-sessions") || emptyFg.querySelector(".folder-hidden-count")) {{
  throw new Error("Collapsed empty folder should render neither body nor hidden count");
}}
emptyFg.querySelector(".folder-toggle-btn").click();
await Promise.resolve();
if (!getSavedGroup("e:\\\\dev\\\\empty").querySelector(".folder-empty-hint")) {{
  throw new Error("Expanded empty folder should render .folder-empty-hint");
}}

// 6. Clicking '+2' hidden count pill expands the mixed saved folder to show all 6 sessions in timeline order
mixedHiddenPill.click();
await Promise.resolve();
const expandedMixed = getSavedGroup("e:\\\\dev\\\\mixed");
if (expandedMixed.classList.contains("collapsed") || expandedMixed.classList.contains("has-exposed-sessions")) {{
  throw new Error("Clicking hidden count pill did not expand saved folder");
}}
const expandedMixedRows = expandedMixed.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(expandedMixedRows) !== JSON.stringify(["m-working", "m-stopped-new", "m-waiting", "m-idle", "m-failed", "m-starting"])) {{
  throw new Error("Expanded mixed folder rows mismatch: " + JSON.stringify(expandedMixedRows));
}}
if (expandedMixed.querySelector(".folder-hidden-count")) {{
  throw new Error("Expanded folder must not render hidden count pill");
}}
// Re-collapse mixed folder for dynamic transition checks
expandedMixed.querySelector(".folder-toggle-btn").click();
await Promise.resolve();

// 7. Dynamic transitions while collapsed:
//    (a) stopping m-idle hides it (+2 -> +3)
//    (b) resuming m-stopped-new exposes it (+3 -> +2)
//    (c) creating a new starting session in past-only exposes it and flips '2' -> '+2'
const transitioned = baseSessions.map((s) => {{
  if (s.session_id === "m-idle") return {{ ...s, state: "stopped" }};
  if (s.session_id === "m-stopped-new") return {{ ...s, state: "working" }};
  return s;
}});
transitioned.push({{
  session_id: "p-new-start",
  folder: "E:\\\\dev\\\\past-only",
  title: "Fresh Starting",
  harness: "claude",
  state: "starting",
  last_active_at: 900,
}});
storeMod.setSessions(transitioned);
ctrl.render();

const mixedAfter = getSavedGroup("e:\\\\dev\\\\mixed");
const mixedAfterRows = mixedAfter.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(mixedAfterRows) !== JSON.stringify(["m-working", "m-stopped-new", "m-waiting", "m-starting"])) {{
  throw new Error("Dynamic stop/resume in collapsed folder wrong: " + JSON.stringify(mixedAfterRows));
}}
if (mixedAfter.querySelector(".folder-hidden-count")?.textContent !== "+2") {{
  throw new Error("Dynamic hidden count mismatch on mixed folder: " + mixedAfter.querySelector(".folder-hidden-count")?.textContent);
}}

const pastAfter = getSavedGroup("e:\\\\dev\\\\past-only");
if (!pastAfter.classList.contains("collapsed") || !pastAfter.classList.contains("has-exposed-sessions")) {{
  throw new Error("New starting session in collapsed past-only folder did not add has-exposed-sessions");
}}
const pastAfterRows = pastAfter.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(pastAfterRows) !== JSON.stringify(["p-new-start"])) {{
  throw new Error("New starting session did not appear under collapsed past-only folder: " + JSON.stringify(pastAfterRows));
}}
if (pastAfter.querySelector(".folder-hidden-count")?.textContent !== "+2") {{
  throw new Error("Expected past-only hidden pill to flip from '2' to '+2', got: " + pastAfter.querySelector(".folder-hidden-count")?.textContent);
}}

// 8. Unpinned Other sessions folders follow the exact same behavior (starting collapsed on launch per ON-023)
const otherMixedCollapsed = getOtherGroup("e:\\\\dev\\\\other-mixed");
if (!otherMixedCollapsed.classList.contains("collapsed") || !otherMixedCollapsed.classList.contains("has-exposed-sessions")) {{
  throw new Error("Collapsed other-mixed folder missing classes: " + otherMixedCollapsed.className);
}}
const otherMixedRows = otherMixedCollapsed.querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(otherMixedRows) !== JSON.stringify(["o-work", "o-idle"])) {{
  throw new Error("Collapsed other-mixed exposed wrong sessions: " + JSON.stringify(otherMixedRows));
}}
if (otherMixedCollapsed.querySelector(".folder-rollup-waiting") || otherMixedCollapsed.querySelector(".folder-rollup-working")) {{
  throw new Error("Collapsed other-mixed should not show redundant rollup dots");
}}
const otherHiddenPill = otherMixedCollapsed.querySelector(".folder-hidden-count");
if (!otherHiddenPill || otherHiddenPill.textContent !== "+2") {{
  throw new Error("Expected '+2' pill on collapsed other-mixed, got: " + otherHiddenPill?.textContent);
}}
// Clicking '+2' expands other-mixed back to all 4 sessions, and clicking chevron re-collapses it
otherHiddenPill.click();
const otherMixedExpanded = getOtherGroup("e:\\\\dev\\\\other-mixed");
if (otherMixedExpanded.classList.contains("collapsed") || otherMixedExpanded.querySelectorAll(".session-row").length !== 4) {{
  throw new Error("Clicking '+2' on other-mixed did not expand all 4 sessions");
}}
otherMixedExpanded.querySelector(".other-folder-toggle-btn").click();
if (!getOtherGroup("e:\\\\dev\\\\other-mixed").classList.contains("collapsed")) {{
  throw new Error("Clicking chevron on expanded other-mixed did not re-collapse it");
}}

// Unpinned past-only folder starts collapsed, hides all rows, and shows '1'
const otherPastCollapsed = getOtherGroup("e:\\\\dev\\\\other-past");
if (!otherPastCollapsed.classList.contains("collapsed") || otherPastCollapsed.classList.contains("has-exposed-sessions")) {{
  throw new Error("Collapsed other-past classes wrong: " + otherPastCollapsed.className);
}}
if (otherPastCollapsed.querySelectorAll(".session-row").length !== 0) {{
  throw new Error("Collapsed other-past should hide its stopped session");
}}
if (otherPastCollapsed.querySelector(".folder-hidden-count")?.textContent !== "1") {{
  throw new Error("Expected '1' pill on collapsed other-past, got: " + otherPastCollapsed.querySelector(".folder-hidden-count")?.textContent);
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-022 collapsed folder active-session exposure check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on023_sidebar_folders_collapsed_by_default_on_launch():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    sessions_uri = (GUI_DIR / "js" / "sessions.js").as_uri()

    script = f"""
class ClassList {{
  constructor(el) {{ this.el = el; this.set = new Set(); }}
  _syncFromStr(s) {{ this.set = new Set(String(s || "").split(/\\s+/).filter(Boolean)); }}
  _syncToStr() {{ this.el._className = Array.from(this.set).join(" "); }}
  add(...cs) {{ for (const c of cs) if (c) this.set.add(c); this._syncToStr(); }}
  remove(...cs) {{ for (const c of cs) this.set.delete(c); this._syncToStr(); }}
  contains(c) {{ return this.set.has(c); }}
  toggle(c, force) {{
    const on = force === undefined ? !this.set.has(c) : Boolean(force);
    if (on) this.set.add(c); else this.set.delete(c);
    this._syncToStr();
    return on;
  }}
}}

function matchesSimple(el, sel) {{
  const s = sel.trim().replace(/^:scope\\s*>\\s*/, "");
  if (s.startsWith(".")) return s.slice(1).split(".").every((c) => el.classList.contains(c));
  if (s.startsWith("#")) return el.id === s.slice(1);
  return el.tagName.toLowerCase() === s.toLowerCase();
}}

class El {{
  constructor(tag, id = "") {{
    this.nodeType = 1;
    this.tagName = tag.toUpperCase();
    this.id = id;
    this._className = "";
    this.classList = new ClassList(this);
    this.dataset = {{}};
    this.attrs = {{}};
    this.style = {{
      setProperty(k, v) {{ this[k] = String(v); }},
      removeProperty(k) {{ delete this[k]; }},
    }};
    this.children = [];
    this.parentNode = null;
    this.listeners = {{}};
    this.hidden = false;
    this.disabled = false;
    this.draggable = false;
    this.title = "";
    this._text = "";
  }}
  get className() {{ return this._className; }}
  set className(v) {{ this._className = String(v || ""); this.classList._syncFromStr(this._className); }}
  set textContent(v) {{
    this._text = String(v ?? "");
    if (this._text === "") {{
      for (const c of this.children) c.parentNode = null;
      this.children = [];
    }}
  }}
  get textContent() {{
    if (this.children.length === 0) return this._text;
    return this.children.map((c) => c.textContent).join("");
  }}
  appendChild(c) {{
    if (c.parentNode) c.remove();
    c.parentNode = this;
    this.children.push(c);
    return c;
  }}
  remove() {{
    if (!this.parentNode) return;
    const i = this.parentNode.children.indexOf(this);
    if (i !== -1) this.parentNode.children.splice(i, 1);
    this.parentNode = null;
  }}
  setAttribute(k, v) {{ this.attrs[k] = String(v); if (k === "id") this.id = String(v); }}
  getAttribute(k) {{ return this.attrs[k] ?? null; }}
  addEventListener(ev, fn) {{ (this.listeners[ev] ||= []).push(fn); }}
  dispatch(ev, eventObj = {{}}) {{
    const e = {{
      type: ev,
      target: this,
      preventDefault() {{ this.defaultPrevented = true; }},
      stopPropagation() {{ this.stopped = true; }},
      ...eventObj,
    }};
    for (const fn of (this.listeners[ev] || []).slice()) fn(e);
    return e;
  }}
  click() {{ return this.dispatch("click"); }}
  contains(other) {{
    let p = other;
    while (p) {{ if (p === this) return true; p = p.parentNode; }}
    return false;
  }}
  closest(sel) {{
    let p = this;
    while (p) {{ if (matchesSimple(p, sel)) return p; p = p.parentNode; }}
    return null;
  }}
  querySelector(sel) {{ return this.querySelectorAll(sel)[0] || null; }}
  querySelectorAll(sel) {{
    const out = [];
    const walk = (node) => {{
      for (const c of node.children) {{
        if (matchesSimple(c, sel)) out.push(c);
        walk(c);
      }}
    }};
    walk(this);
    return out;
  }}
}}

const byId = new Map();
const body = new El("body");
function reg(tag, id) {{
  const el = new El(tag, id);
  byId.set(id, el);
  body.appendChild(el);
  return el;
}}

const storageWrites = [];
const storageMap = new Map([
  // Pre-seed stale legacy key to verify launch ignores it
  ["bridge.collapsedOtherFolders", JSON.stringify([])],
]);
globalThis.localStorage = {{
  getItem(k) {{ return storageMap.has(k) ? storageMap.get(k) : null; }},
  setItem(k, v) {{ storageWrites.push([k, String(v)]); storageMap.set(k, String(v)); }},
}};
globalThis.window = {{ addEventListener() {{}} }};
globalThis.document = {{
  body,
  documentElement: {{ dataset: {{}}, style: {{ setProperty() {{}} }} }},
  getElementById: (id) => byId.get(id) || null,
  createElement: (tag) => new El(tag),
  createElementNS: (_ns, tag) => new El(tag),
  addEventListener() {{}},
}};

const listEl = reg("div", "session-list");
reg("div", "agents-shelf");

const storeMod = await import({json.dumps(store_uri)});
const sessionsMod = await import({json.dumps(sessions_uri)});

// Pre-seed saved_folders with legacy collapsed: false from prior settings.json
storeMod.setSettings({{
  saved_folders: [
    {{ path: "E:\\\\dev\\\\bridge", collapsed: false }},
    {{ path: "E:\\\\dev\\\\demoapp", collapsed: false }},
  ],
}});

storeMod.setSessions([
  {{ session_id: "b-work", folder: "E:\\\\dev\\\\bridge", title: "Bridge Working", harness: "claude", state: "working", last_active_at: 500 }},
  {{ session_id: "b-stop", folder: "E:\\\\dev\\\\bridge", title: "Bridge Past", harness: "claude", state: "stopped", last_active_at: 400 }},
  {{ session_id: "c-stop", folder: "E:\\\\dev\\\\demoapp", title: "DemoApp Past", harness: "agy", state: "stopped", last_active_at: 300 }},
  {{ session_id: "o-idle", folder: "E:\\\\dev\\\\other-a", title: "Other A Live", harness: "claude", state: "idle", last_active_at: 250 }},
  {{ session_id: "o-stop", folder: "E:\\\\dev\\\\other-a", title: "Other A Past", harness: "claude", state: "stopped", last_active_at: 200 }},
  {{ session_id: "p-stop", folder: "E:\\\\dev\\\\other-b", title: "Other B Past", harness: "agy", state: "stopped", last_active_at: 100 }},
]);

const settingsCalls = [];
let ctrl = null;
const makeActions = () => ({{
  openSessionInFocusedPane() {{}},
  openDraftInFolder() {{}},
  resumeSession: async () => {{}},
  stopSession: async () => {{}},
  saveSettings: async (patch) => {{
    settingsCalls.push(patch);
    storeMod.setSettings({{ ...storeMod.store.settings, ...patch }});
    ctrl.render();
  }},
}});

// --- Launch 1 ---
ctrl = sessionsMod.initSessions(makeActions());
ctrl.render();

const getSaved = (key) => listEl.querySelectorAll(".folder-group").find((g) => g.dataset.folderKey === key);
const getOther = (key) => listEl.querySelectorAll(".other-folder-group").find((g) => g.dataset.folderKey === key);

// 1. All saved folders and Other sessions folders start collapsed despite legacy collapsed: false
for (const key of ["e:\\\\dev\\\\bridge", "e:\\\\dev\\\\demoapp"]) {{
  const fg = getSaved(key);
  if (!fg || !fg.classList.contains("collapsed")) {{
    throw new Error("Expected saved folder " + key + " to start collapsed on launch");
  }}
  if (fg.querySelector(".folder-toggle-btn").getAttribute("aria-expanded") !== "false") {{
    throw new Error("Expected aria-expanded='false' on collapsed saved folder " + key);
  }}
}}
for (const key of ["e:\\\\dev\\\\other-a", "e:\\\\dev\\\\other-b"]) {{
  const og = getOther(key);
  if (!og || !og.classList.contains("collapsed")) {{
    throw new Error("Expected unpinned folder " + key + " to start collapsed on launch");
  }}
  if (og.querySelector(".other-folder-toggle-btn").getAttribute("aria-expanded") !== "false") {{
    throw new Error("Expected aria-expanded='false' on collapsed unpinned folder " + key);
  }}
}}

// Active sessions stay exposed while past sessions stay hidden behind pills
const bridgeInitRows = getSaved("e:\\\\dev\\\\bridge").querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(bridgeInitRows) !== JSON.stringify(["b-work"])) {{
  throw new Error("Expected only active b-work exposed in collapsed bridge folder, got: " + JSON.stringify(bridgeInitRows));
}}
if (getSaved("e:\\\\dev\\\\demoapp").querySelectorAll(".session-row").length !== 0) {{
  throw new Error("Expected past-only saved folder demoapp to hide stopped session on launch");
}}
const otherAInitRows = getOther("e:\\\\dev\\\\other-a").querySelectorAll(".session-row").map((r) => r.dataset.session);
if (JSON.stringify(otherAInitRows) !== JSON.stringify(["o-idle"])) {{
  throw new Error("Expected only active o-idle exposed in collapsed other-a folder, got: " + JSON.stringify(otherAInitRows));
}}
if (getOther("e:\\\\dev\\\\other-b").querySelectorAll(".session-row").length !== 0) {{
  throw new Error("Expected past-only unpinned folder other-b to hide stopped session on launch");
}}

// 2. Expanding saved and unpinned folders works during the current run without writing settings or localStorage
getSaved("e:\\\\dev\\\\bridge").querySelector(".folder-toggle-btn").click();
getSaved("e:\\\\dev\\\\demoapp").querySelector(".folder-hidden-count").click();
getOther("e:\\\\dev\\\\other-a").querySelector(".other-folder-toggle-btn").click();
getOther("e:\\\\dev\\\\other-b").querySelector(".folder-hidden-count").click();
await Promise.resolve();

if (settingsCalls.length !== 0) {{
  throw new Error("Toggling folder collapse should be ephemeral and not call saveSettings: " + JSON.stringify(settingsCalls));
}}
if (storageWrites.some(([k]) => k === "bridge.collapsedOtherFolders")) {{
  throw new Error("Toggling unpinned folder collapse should not persist to localStorage: " + JSON.stringify(storageWrites));
}}

if (getSaved("e:\\\\dev\\\\bridge").classList.contains("collapsed") || getSaved("e:\\\\dev\\\\bridge").querySelectorAll(".session-row").length !== 2) {{
  throw new Error("Expected bridge saved folder to expand with both sessions");
}}
if (getSaved("e:\\\\dev\\\\demoapp").classList.contains("collapsed") || getSaved("e:\\\\dev\\\\demoapp").querySelectorAll(".session-row").length !== 1) {{
  throw new Error("Expected demoapp saved folder to expand via hidden-count pill");
}}
if (getOther("e:\\\\dev\\\\other-a").classList.contains("collapsed") || getOther("e:\\\\dev\\\\other-a").querySelectorAll(".session-row").length !== 2) {{
  throw new Error("Expected other-a unpinned folder to expand with both sessions");
}}
if (getOther("e:\\\\dev\\\\other-b").classList.contains("collapsed") || getOther("e:\\\\dev\\\\other-b").querySelectorAll(".session-row").length !== 1) {{
  throw new Error("Expected other-b unpinned folder to expand via hidden-count pill");
}}

// 3. Pinning an unpinned folder persists collapsed: true while keeping its in-run state seamless
//    (other-b is currently expanded; collapse other-a first so we test both states)
getOther("e:\\\\dev\\\\other-a").querySelector(".other-folder-toggle-btn").click();
getOther("e:\\\\dev\\\\other-a").querySelector(".btn-pin-folder").click();
await Promise.resolve();
if (settingsCalls.length !== 1) {{
  throw new Error("Expected Pin to call saveSettings once, got " + settingsCalls.length);
}}
const pinnedOtherA = settingsCalls[0].saved_folders.find((f) => f.path === "E:\\\\dev\\\\other-a");
if (!pinnedOtherA || pinnedOtherA.collapsed !== true) {{
  throw new Error("Expected newly pinned folder to save collapsed: true, got: " + JSON.stringify(pinnedOtherA));
}}
if (!getSaved("e:\\\\dev\\\\other-a").classList.contains("collapsed")) {{
  throw new Error("Pinning a collapsed unpinned folder should keep it collapsed");
}}

getOther("e:\\\\dev\\\\other-b").querySelector(".btn-pin-folder").click();
await Promise.resolve();
if (getSaved("e:\\\\dev\\\\other-b").classList.contains("collapsed")) {{
  throw new Error("Pinning an expanded unpinned folder should keep it expanded for the current run");
}}

// --- Launch 2 (simulated app reopen with same store settings & localStorage) ---
ctrl = sessionsMod.initSessions(makeActions());
ctrl.render();

for (const key of ["e:\\\\dev\\\\bridge", "e:\\\\dev\\\\demoapp", "e:\\\\dev\\\\other-a", "e:\\\\dev\\\\other-b"]) {{
  const fg = getSaved(key);
  if (!fg || !fg.classList.contains("collapsed")) {{
    throw new Error("Expected saved folder " + key + " to reset to collapsed on app reopen");
  }}
}}
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"ON-023 collapsed-by-default launch check failed:\n{proc.stdout}\n{proc.stderr}"













def test_on024_opencode_gui_only_when_registered():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    store_uri = (GUI_DIR / "js" / "store.js").as_uri()
    composer_uri = (GUI_DIR / "js" / "composer.js").as_uri()
    usage_uri = (GUI_DIR / "js" / "usage.js").as_uri()
    labels = {
        name: (GUI_DIR / "js" / name).read_text(encoding="utf-8") for name in ("header.js", "sessions.js")
    }

    script = f"""
class El {{
  constructor(tag) {{
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = [];
    this.dataset = {{}}; this.style = {{}}; this.hidden = false; this._text = "";
    this.classList = {{ add() {{}}, remove() {{}}, toggle() {{}}, contains() {{ return false; }} }};
  }}
  set textContent(v) {{ this._text = String(v ?? ""); if (this._text === "") this.children = []; }}
  get textContent() {{ return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }}
  appendChild(c) {{ this.children.push(c); return c; }}
  setAttribute() {{}}
  addEventListener() {{}}
  walk(fn) {{ fn(this); for (const c of this.children) c.walk(fn); }}
}}
globalThis.localStorage = {{
  _m: new Map(),
  getItem(k) {{ return this._m.has(k) ? this._m.get(k) : null; }},
  setItem(k, v) {{ this._m.set(k, String(v)); }},
}};
globalThis.document = {{
  documentElement: {{ dataset: {{}} }},
  createElement: (tag) => new El(tag),
}};

const {{ store, setUsageSummary, normalizeModeForHarness }} = await import({json.dumps(store_uri)});
store.absent = {{ claude: {{ name: "Claude Code" }}, codex: {{ name: "Codex" }}, opencode: {{ name: "OpenCode" }}, vibe: {{ name: "Mistral Vibe" }}, agy: {{ name: "Antigravity" }} }};  // as the `harnesses` answer names them
const {{ formatStatuslineSegments }} = await import({json.dumps(composer_uri)});
const {{ initUsage }} = await import({json.dumps(usage_uri)});

const base = {{
  today: {{ dollars: 0, unknown_turns: 0, turns: 0 }},
  month: {{ dollars: 1, unknown_turns: 0, turns: 1 }},
  month_by_harness: {{
    claude: {{ dollars: 1, unknown_turns: 0, turns: 1 }},
    agy: {{ dollars: null, unknown_turns: 0, turns: 0 }},
  }},
}};
const statusline = (summary, extra = {{}}) => {{
  setUsageSummary(summary);
  return formatStatuslineSegments({{ folder: "E:\\\\x", harness: "claude", isDraft: false, usageSummary: store.usageSummary, ...extra }});
}};

// No opencode: no segment mentions it; the store has no opencode key.
let segs = statusline(base);
if (segs.some((s) => /opencode/i.test(s.text + " " + s.title))) throw new Error("opencode leaked into statusline");
if ("opencode" in store.usageSummary.month_by_harness) throw new Error("store invented an opencode key");
if (!store.usageSummary.month_by_harness.claude || !store.usageSummary.month_by_harness.agy) throw new Error("claude/agy dropped");

// ON-031: agy installed but unused keeps its zero segment; no agy bucket means no agy segment.
if (segs.find((s) => s.kind === "month-agy")?.text !== "agy: ~$0.00") throw new Error("agy segment lost");
segs = statusline({{ ...base, month_by_harness: {{ claude: base.month_by_harness.claude }} }});
if ("agy" in store.usageSummary.month_by_harness) throw new Error("store invented an agy key");
if (segs.some((s) => /agy/i.test(s.text + " " + s.title))) throw new Error("agy leaked into statusline");
if (!segs.some((s) => s.kind === "month-claude")) throw new Error("claude segment lost");

// With opencode (ON-042): what is used of the Go plan, in the same form as Codex and Vibe.
const resets = Math.floor(Date.now() / 1000) + 7200;
const onGo = (percents, source = "live") => ({{ source, as_of: 1, windows: [["5h", 300], ["7d", 10080], ["month", 43200]].map(([label, minutes], i) => ({{ label, minutes, used_percent: percents[i], resets_at: i === 0 && percents[0] === 0 ? null : resets }})) }});
const opencode = (month) => statusline({{ ...base, month_by_harness: {{ ...base.month_by_harness, opencode: month }} }}).find((s) => s.kind === "month-opencode");
const wants = (seg, text, tone) => {{ if (seg?.text !== text || seg.tone !== tone) throw new Error("Bad opencode seg: " + JSON.stringify(seg) + ", want " + text + " / " + tone); }};
let oc = opencode({{ quota_dollars: 6.42, unknown_turns: 0, turns: 80, limits: onGo([0, 9, 4]) }});
wants(oc, "opencode: 5h 0% used · 7d 9% used · month 4% used · ~$6.42", "ok");
if (!/7d resets /.test(oc.title) || /5h resets/.test(oc.title)) throw new Error("Bad resets: " + oc.title);
if (!oc.title.includes("all OpenCode Go use on your account") || !oc.title.includes("on this PC this month at OpenCode's list prices; not billed per turn")) throw new Error("Bad title: " + oc.title);
wants(opencode({{ quota_dollars: 6.42, unknown_turns: 0, turns: 80, limits: onGo([12, 71, 40]) }}), "opencode: 5h 12% used · 7d 71% used · month 40% used · ~$6.42", "warn");
wants(opencode({{ quota_dollars: 6.42, unknown_turns: 0, turns: 80, limits: onGo([100, 71, 40]) }}), "opencode: 5h 100% used · 7d 71% used · month 40% used · ~$6.42", "crit");
if (!/Last known limits, as of /.test(opencode({{ quota_dollars: 6.42, unknown_turns: 0, turns: 80, limits: onGo([0, 9, 4], "log") }}).title)) throw new Error("an old reading is not marked");
const over = onGo([12, 9, 4]);
over.windows[0].resets_at = resets - 9000;
wants(opencode({{ quota_dollars: 6.42, unknown_turns: 0, turns: 80, limits: over }}), "opencode: 5h — · 7d 9% used · month 4% used · ~$6.42", "ok");
// Without the key only the dollars; unknown is a dash, never a zero.
wants(opencode({{ quota_dollars: 0.42, unknown_turns: 1, turns: 3, limits: null }}), "opencode: ~$0.42 +1?", "warn");
wants(opencode({{ quota_dollars: null, unknown_turns: 2, turns: 2 }}), "opencode: — +2?", "warn");
wants(opencode({{ quota_dollars: null, unknown_turns: 0, turns: 1, limits: onGo([0, 9, 4]) }}), "opencode: 5h 0% used · 7d 9% used · month 4% used · —", "ok");
wants(opencode({{ quota_dollars: 0, unknown_turns: 0, turns: 0, limits: null }}), "opencode: ~$0.00", "");

// ON-055, ON-057: agy's account limits go in front of its dollars. Each of its two groups is named once, by a short name
// that is no other tool's, with its windows in the order the others have them, in whole percents.
const groups = ["Gemini Models", "Claude and GPT models"];
const onAgy = ([gw, g5, ow, o5], source = "live") => ({{ source, as_of: 1, windows: [[0, "weekly", 10080, gw], [0, "5h", 300, g5], [1, "weekly", 10080, ow], [1, "5h", 300, o5]]
  .map(([group, period, minutes, used_percent]) => ({{ label: `${{groups[group]}} · ${{period}}`, group: groups[group], window: period, minutes, used_percent, resets_at: group === 0 ? resets : null }})) }});
const agyOf = (month) => statusline({{ ...base, month_by_harness: {{ claude: base.month_by_harness.claude, agy: month }} }}).find((s) => s.kind === "month-agy");
const agyWants = (seg, text, tone) => {{ if (seg?.text !== text || seg.tone !== tone) throw new Error("Bad agy seg: " + JSON.stringify(seg) + ", want " + text + " / " + tone); }};
const usual = "agy: Gemini 5h 23% · weekly 6% used · other 5h 0% · weekly 0% used";
let ag = agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: onAgy([5.78, 22.94, 0, 0]) }});
agyWants(ag, `${{usual}} · ~$3.00`, "ok");
if (!/^Gemini 5h resets [^·]+ · Gemini weekly resets /.test(ag.title) || /other \S+ resets/.test(ag.title)) throw new Error("Bad agy resets: " + ag.title);
if (!ag.title.includes(" · Gemini Models: 5h 22.94% used, weekly 5.78% used · Claude and GPT models: 5h 0% used, weekly 0% used · ")) throw new Error("the tooltip lacks agy's own names or the exact figures: " + ag.title);
if (!ag.title.endsWith(" · agy month-to-date (estimated from list prices): $3.00")) throw new Error("Bad agy title: " + ag.title);
if (/Last known/.test(ag.title)) throw new Error("a fresh reading is marked old: " + ag.title);
// The tone follows the highest percent as it is, not as it is shown.
agyWants(agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: onAgy([5.78, 69.6, 0, 0]) }}), "agy: Gemini 5h 70% · weekly 6% used · other 5h 0% · weekly 0% used · ~$3.00", "ok");
agyWants(agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: onAgy([70, 22.94, 0, 0]) }}), "agy: Gemini 5h 23% · weekly 70% used · other 5h 0% · weekly 0% used · ~$3.00", "warn");
agyWants(agyOf({{ dollars: 3, unknown_turns: 1, turns: 3, limits: onAgy([5.78, 22.94, 0, 90]) }}), "agy: Gemini 5h 23% · weekly 6% used · other 5h 90% · weekly 0% used · ~$3.00 +1?", "crit");
agyWants(agyOf({{ dollars: null, unknown_turns: 2, turns: 2, limits: onAgy([5.78, 22.94, 0, 0]) }}), `${{usual}} · — +2?`, "warn");
agyWants(agyOf({{ dollars: null, unknown_turns: 0, turns: 0, limits: onAgy([5.78, 22.94, 0, 0]) }}), `${{usual}} · ~$0.00`, "ok");
// A window that has started anew since the reading has no percentage, never a zero; "used" follows the last one known.
ag = agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: onAgy([5.78, null, 0, 0]) }});
agyWants(ag, "agy: Gemini 5h — · weekly 6% used · other 5h 0% · weekly 0% used · ~$3.00", "ok");
if (!/Gemini 5h reset [^·]+, not read since/.test(ag.title) || !ag.title.includes("Gemini Models: 5h —, weekly 5.78% used")) throw new Error("an expired window is not marked: " + ag.title);
agyWants(agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: onAgy([null, 22.94, null, null]) }}), "agy: Gemini 5h 23% used · weekly — · other 5h — · weekly — · ~$3.00", "ok");
ag = agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: onAgy([5.78, 22.94, 0, 0], "log") }});
if (!/Last known limits, as of /.test(ag.title)) throw new Error("an old agy reading is not marked: " + ag.title);
// A group agy may add is named as agy names it: never left out, never taken for another.
const more = onAgy([5.78, 22.94, 0, 0]);
more.windows.push({{ label: "Llama models · 5h", group: "Llama models", window: "5h", minutes: 300, used_percent: 4, resets_at: null }});
agyWants(agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: more }}), `${{usual}} · Llama models 5h 4% used · ~$3.00`, "ok");
// The group and the window are read from their own fields: the label is for Usage & Spend.
const relabelled = onAgy([5.78, 22.94, 0, 0]);
relabelled.windows.forEach((w) => {{ w.label = "worded otherwise"; }});
agyWants(agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: relabelled }}), `${{usual}} · ~$3.00`, "ok");
// A service that has not restarted yet sends labels only: they are shown as they are, and the line still draws.
const labelsOnly = onAgy([6, 23, 0, 0]);
labelsOnly.windows.forEach((w) => {{ delete w.group; delete w.window; }});
agyWants(agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits: labelsOnly }}), "agy: Gemini Models · weekly 6% used · Gemini Models · 5h 23% used · Claude and GPT models · weekly 0% used · Claude and GPT models · 5h 0% used · ~$3.00", "ok");
// No limits: the segment as it was.
for (const limits of [null, undefined, {{ source: "live", as_of: 1, windows: [] }}]) {{
  ag = agyOf({{ dollars: 3, unknown_turns: 0, turns: 3, limits }});
  agyWants(ag, "agy: ~$3.00", "");
  if (ag.title !== "agy month-to-date (estimated from list prices): $3.00") throw new Error("agy title changed: " + ag.title);
}}

// Go-only day: no money, no unknown turns -> $0.00, not "0 unknown".
setUsageSummary({{ ...base, today: {{ dollars: null, unknown_turns: 0, turns: 3 }} }});
if (store.todaySpendLabel !== "$0.00 · today") throw new Error("Bad Go-only today label: " + store.todaySpendLabel);
setUsageSummary({{ ...base, today: {{ dollars: null, unknown_turns: 2, turns: 2 }} }});
if (store.todaySpendLabel !== "2 unknown · today") throw new Error("Unknown today label changed: " + store.todaySpendLabel);
setUsageSummary({{ ...base, today: {{ dollars: 1.5, unknown_turns: 1, turns: 3 }} }});
if (store.todaySpendLabel !== "$1.50 (+1?) · today") throw new Error("Known today label changed: " + store.todaySpendLabel);

// Session spend reads the Go figure for an opencode session.
segs = statusline(base, {{ harness: "opencode", sessionDollars: 0, sessionQuotaDollars: 0.0018 }});
const sess = segs.find((s) => s.kind === "session");
if (!sess || sess.text !== "session: $0.0018 Go") throw new Error("Bad session seg: " + JSON.stringify(sess));
segs = statusline(base, {{ harness: "claude", sessionDollars: 0.5 }});
if (segs.find((s) => s.kind === "session").text !== "session: $0.50") throw new Error("claude session changed");

if (normalizeModeForHarness("opencode", "plan") !== "plan") throw new Error("opencode mode changed");
if (normalizeModeForHarness("opencode", "build") !== "build") throw new Error("opencode build changed");

// Usage tables: Go column only when some row has quota_dollars.
async function usageHeaders(rows) {{
  const el = new El("div");
  const ctx = {{ ws: {{ call: async () => ({{ rows }}) }} }};
  const u = initUsage(el, ctx);
  await u.refresh();
  const heads = [];
  const cells = [];
  let all = "";
  el.walk((n) => {{
    if (n.tagName === "TH" && !n.hidden) heads.push(n.textContent);
    if (n.tagName === "TD") cells.push(n.textContent);
    all += ` ${{n.textContent}}`;
  }});
  return {{ heads, cells, all }};
}}
const plain = await usageHeaders([{{ key: "claude", turns: 2, input: 5, cache_read: 0, output: 3, thinking: 0, dollars: 0.5, unknown_turns: 0 }}]);
if (plain.heads.some((h) => /(Go|Plan) usage/.test(h))) throw new Error("Plan usage header without quota rows");
const go = await usageHeaders([
  {{ key: "opencode", turns: 2, untokened_turns: 2, input: null, cache_read: null, output: null, thinking: null, dollars: null, quota_dollars: 0.004, unknown_turns: 0 }},
]);
if (!go.heads.some((h) => h === "Plan usage")) throw new Error("Plan usage header missing: " + go.heads);
if (!go.cells.includes("not reported")) throw new Error("tokens should read not reported: " + go.cells);
if (!go.cells.includes("$0.0040 Go")) throw new Error("Go cell missing: " + go.cells);
// A Go turn without a price is plan use. One of another provider is unknown money (ON-042).
const unpriced = {{ key: "opencode", turns: 3, input: null, cache_read: null, output: null, thinking: null, dollars: null, quota_dollars: 0.5 }};
let kpi = await usageHeaders([{{ ...unpriced, unknown_turns: 2, unknown_go_turns: 2 }}]);
if (/unknown cost/.test(kpi.all)) throw new Error("an unpriced Go turn shown as unknown spend: " + kpi.all);
kpi = await usageHeaders([{{ ...unpriced, unknown_turns: 3, unknown_go_turns: 2 }}]);
if (!/\+1 turn unknown cost/.test(kpi.all)) throw new Error("an unpriced paid turn is not shown: " + kpi.all);
"""
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"node opencode GUI check failed:\n{proc.stdout}\n{proc.stderr}"

    for name, text in labels.items():
        assert 'harness === "opencode"' in text, name
    bp = (GUI_DIR / "js" / "blueprints.js").read_text(encoding="utf-8")
    assert (
        "removes tools by group. List all of Edit, Write, MultiEdit and NotebookEdit or none, "
        "and whole MCP servers as mcp__<server>. Read also allows MCP resource reads."
    ) in bp


def test_on032_on034_plan_limits_gui():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    uris = {name: (GUI_DIR / "js" / f"{name}.js").as_uri() for name in ("store", "composer", "usage")}
    script = """
class El {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = [];
    this.dataset = {}; this.style = {}; this.hidden = false; this._text = ""; this.className = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
  }
  set textContent(v) { this._text = String(v ?? ""); if (this._text === "") this.children = []; }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute() {}
  addEventListener() {}
  walk(fn) { fn(this); for (const c of this.children) c.walk(fn); }
}
globalThis.localStorage = { getItem() { return null; }, setItem() {} };
globalThis.document = { documentElement: { dataset: {} }, createElement: (tag) => new El(tag) };
const { store, setUsageSummary, subscribe } = await import(STORE);
store.absent = { claude: { name: "Claude Code" }, codex: { name: "Codex" }, opencode: { name: "OpenCode" }, vibe: { name: "Mistral Vibe" }, agy: { name: "Antigravity" } };  // as the `harnesses` answer names them
const { formatStatuslineSegments } = await import(COMPOSER);
const { initUsage } = await import(USAGE);
const same = (got, want, what) => {
  if (got !== want) throw new Error(`${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
};

const win = (label, minutes, used, resets) => ({ label, minutes, used_percent: used, resets_at: resets });
const soon = Math.floor(Date.now() / 1000) + 3600;
const limits = (h5, wk, source = "live") => ({
  source, as_of: soon - 7200, windows: [win("5h", 300, h5, soon), win("7d", 10080, wk, soon + 86400)],
});
const seg = (codex) => {
  const month_by_harness = { claude: { dollars: 1, unknown_turns: 0, turns: 1 } };
  month_by_harness.opencode = { quota_dollars: 0.4, unknown_turns: 0, turns: 1 };
  if (codex) month_by_harness.codex = codex;
  setUsageSummary({ today: {}, month: {}, month_by_harness });
  const segs = formatStatuslineSegments({ folder: "C:/x", harness: "claude", usageSummary: store.usageSummary });
  const i = segs.findIndex((s) => s.kind === "month-codex");
  if (codex) same(segs[i - 1].kind, "month-opencode", "segment order");
  return segs[i];
};
const known = { quota_dollars: 38.3, unknown_turns: 0, turns: 9 };

let s = seg({ ...known, limits: limits(11, 15) });
same(s.text, "codex: 5h 11% used · 7d 15% used · ~$38.30", "text");
same(s.tone, "ok", "tone");
if (!s.title.includes("at OpenAI's list prices; not billed per turn")) throw new Error("title: " + s.title);
const when = new Date(soon * 1000).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" });
if (!s.title.includes(`5h resets ${when}`)) throw new Error("no reset time: " + s.title);
if (/last known/i.test(s.title)) throw new Error("live limits called old: " + s.title);

s = seg({ ...known, limits: limits(11, 15, "log") });
if (!/Last known limits, as of /.test(s.title)) throw new Error("log limits not marked: " + s.title);

same(seg({ ...known, limits: limits(70, 15) }).tone, "warn", "70 used, 5h");
same(seg({ ...known, limits: limits(15, 70) }).tone, "warn", "70 used, week");
same(seg({ ...known, limits: limits(69, 69) }).tone, "ok", "69 used");
same(seg({ ...known, limits: limits(15, 90) }).tone, "crit", "90 used, week");
same(seg({ ...known, limits: limits(90, 70) }).tone, "crit", "90 used, 5h");

s = seg({ ...known, limits: limits(null, 15) });
same(s.text, "codex: 5h — · 7d 15% used · ~$38.30", "expired window");
same(s.tone, "ok", "expired tone");
s = seg({ ...known, limits: null });
same(s.text, "codex: ~$38.30", "no limits");
same(s.tone, "", "no limits tone");
s = seg({ quota_dollars: null, unknown_turns: 2, turns: 2, limits: limits(11, 15) });
same(s.text, "codex: 5h 11% used · 7d 15% used · — +2?", "unknown cost");
same(s.tone, "warn", "unknown cost tone");
same(seg({ quota_dollars: null, unknown_turns: 0, turns: 0, limits: null }).text, "codex: ~$0.00", "no turns");
same(seg(null), undefined, "no codex");
if ("codex" in store.usageSummary.month_by_harness) throw new Error("store invented a codex key");

// Claude: percent used before the dollars; the stronger of the limits' and the spend's tone wins.
const claudeSeg = (claude, cap = null) => {
  setUsageSummary({
    today: {}, month: {}, monthly_spend_cap: cap,
    month_by_harness: { claude: { dollars: 1, unknown_turns: 0, turns: 1, ...claude } },
  });
  return formatStatuslineSegments({ harness: "claude", usageSummary: store.usageSummary })
    .find((x) => x.kind === "month-claude");
};
s = claudeSeg({ limits: limits(34, 43) });
same(s.text, "claude: 5h 34% used · 7d 43% used · $1.00", "claude text");
same(s.tone, "ok", "claude tone");
if (!s.title.includes(`5h resets ${when}`) || !s.title.includes("Claude month-to-date: $1.00")) {
  throw new Error("claude title: " + s.title);
}
s = claudeSeg({ dollars: 80, limits: limits(34, 43) }, 100);
same(s.text, "claude: 5h 34% used · 7d 43% used · $80.00/100 (80%)", "claude cap text");
same(s.tone, "warn", "amber cap kept");
same(claudeSeg({ dollars: 80, limits: limits(34, 90) }, 100).tone, "crit", "red limit beats amber cap");
same(claudeSeg({ dollars: 95, limits: limits(70, 43) }, 100).tone, "crit", "red cap beats amber limit");
same(claudeSeg({ limits: limits(70, 43) }).tone, "warn", "70 used, claude");
s = claudeSeg({ dollars: null, unknown_turns: 2, limits: limits(34, 43) });
same(s.text, "claude: 5h 34% used · 7d 43% used · — +2?", "claude unknown cost");
same(s.tone, "warn", "claude unknown cost tone");
if (!/Last known limits, as of /.test(claudeSeg({ limits: limits(34, 43, "log") }).title)) {
  throw new Error("old claude limits not marked");
}
for (const none of [null, undefined, "x"]) {
  s = claudeSeg({ limits: none });
  same(s.text, "claude: $1.00", "claude without limits");
  same(s.tone, "", "claude without limits tone");
}

// A limit that resets while the window is open: the old figure must go without a new summary.
const shown = () => formatStatuslineSegments({ harness: "claude", usageSummary: store.usageSummary })
  .find((x) => x.kind === "month-codex").text;
const brief = limits(97, 15);
brief.windows[0].resets_at = Date.now() / 1000 + 0.5;
same(seg({ ...known, limits: brief }).text, "codex: 5h 97% used · 7d 15% used · ~$38.30", "before the reset");
let redraws = 0;
subscribe(() => { redraws += 1; });
await new Promise((r) => setTimeout(r, 900));
same(shown(), "codex: 5h — · 7d 15% used · ~$38.30", "after the reset");
same(redraws, 1, "redraws at the reset");
const both = limits(97, 43);
both.windows[0].resets_at = Date.now() / 1000 + 0.3;
claudeSeg({ limits: both }); redraws = 0;
await new Promise((r) => setTimeout(r, 600));
same(formatStatuslineSegments({ harness: "claude", usageSummary: store.usageSummary })
  .find((x) => x.kind === "month-claude").text, "claude: 5h — · 7d 43% used · $1.00", "claude after the reset");
same(redraws, 1, "redraws at claude's reset");

async function usage(rows) {
  const el = new El("div");
  await initUsage(el, { ws: { call: async (_op, p) => ({ rows: p?.group_by === "harness" ? rows : [{ ...rows[0], key: "m" }] }) } }).refresh();
  const out = { heads: [], cells: [], subtitle: "", all: el.textContent };
  el.walk((n) => {
    if (n.tagName === "TH" && !n.hidden) out.heads.push(n.textContent);
    if (n.tagName === "TD") out.cells.push(n.textContent);
    if (n.className === "usage-subtitle") out.subtitle = n.textContent;
  });
  return out;
}
const row = { key: "codex", turns: 2, input: 5, cache_read: 0, output: 3, thinking: 0, dollars: null, quota_dollars: 1.02, unknown_turns: 0 };
let u = await usage([row]);
if (!u.heads.includes("Plan usage")) throw new Error("heads: " + u.heads);
if (!u.cells.includes("~$1.02")) throw new Error("codex cell: " + u.cells);
if (!u.cells.includes("$1.02")) throw new Error("model cell: " + u.cells);
if (!/Codex/.test(u.subtitle)) throw new Error("subtitle: " + u.subtitle);
u = await usage([{ ...row, unknown_turns: 1 }, { ...row, key: "claude", dollars: 1, quota_dollars: null }]);
if (/turn unknown cost/.test(u.all)) throw new Error("unpriced Codex turn shown as unknown spend");
u = await usage([{ ...row, key: "claude", dollars: 1, quota_dollars: null }]);
if (/Codex/.test(u.subtitle)) throw new Error("subtitle names Codex without rows: " + u.subtitle);
"""
    for name, uri in uris.items():
        script = script.replace(f"import({name.upper()})", f"import({json.dumps(uri)})")
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15
    )
    assert proc.returncode == 0, f"node codex GUI check failed:\n{proc.stdout}\n{proc.stderr}"

    themes = (GUI_DIR / "themes.css").read_text(encoding="utf-8")
    assert themes.count("--harness-codex:") == themes.count("--harness-agy:") == 6
    assert themes.count("--harness-codex-soft:") == 6
    assert ".harness-pill.codex" in (GUI_DIR / "style.css").read_text(encoding="utf-8")


def test_on032_usage_changed_frame_reaches_the_app():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = """
let sock;
globalThis.WebSocket = class {
  constructor() { sock = this; this.readyState = 1; this.listeners = {}; }
  addEventListener(t, fn) { this.listeners[t] = fn; }
  send() {}
  close() {}
};
globalThis.location = new URL("http://127.0.0.1:1/?token=t");
globalThis.window = globalThis;
const { connect } = await import(WS);
let calls = 0;
const no = () => { throw new Error("wrong handler"); };
connect(no, no, no, no, no, no, () => { calls += 1; });
await new Promise((r) => setTimeout(r, 20));
const event = { data: JSON.stringify({ type: "usage_changed" }) };
(sock.onmessage || sock.listeners.message).call(sock, event);
if (calls !== 1) throw new Error("usage_changed ignored");
process.exit(0);
""".replace("import(WS)", f"import({json.dumps((GUI_DIR / 'js' / 'ws.js').as_uri())})")
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15
    )
    assert proc.returncode == 0, f"{proc.stdout}\n{proc.stderr}"


def test_app_js_sets_boot_result_in_both_branches():
    src = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")
    # window.__bridge is created before the initial-load try, and boot is assigned
    # {ok: true} at the end of the try and {ok: false, error: ...} in its catch
    assert re.search(r"boot\s*=\s*\{\s*ok:\s*true", src)
    assert re.search(r"boot\s*=\s*\{\s*ok:\s*false,\s*error:", src)
    assert src.index("window.__bridge = {") < src.index("boot = { ok: true")


def test_app_js_boot_failure_is_recorded_before_anything_that_can_throw():
    src = (GUI_DIR / "js" / "app.js").read_text(encoding="utf-8")

    start = src.rindex("} catch (err) {", 0, src.index("boot = { ok: false"))
    block = src[start : src.index("boot();", start)]
    assert block.index("boot = { ok: false") < block.index("showToast(")
    assert block.index("boot = { ok: false") < block.index("renderAll()")


def test_ws_hands_pushed_harness_options_to_the_app() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    ws_js = (Path(__file__).resolve().parent.parent / "bridge" / "gui" / "js" / "ws.js").as_uri()
    script = f"""
let sock;
globalThis.location = {{ protocol: "http:", host: "x", search: "?token=t", href: "http://x/?token=t" }};
globalThis.window = globalThis;
globalThis.WebSocket = class {{
  constructor() {{ this.h = {{}}; sock = this; }}
  addEventListener(name, fn) {{ this.h[name] = fn; }}
  send() {{}}
  close() {{}}
}};
const mod = await import({ws_js!r});
const got = [];
mod.connect(null, null, null, null, null, (h, o) => got.push([h, o]));
sock.h.message({{ data: JSON.stringify({{ type: "harness_options", harness: "claude", options: [{{ name: "model" }}] }}) }});
console.log(JSON.stringify(got));
process.exit(0);
"""
    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout) == [["claude", [{"name": "model"}]]]


def test_on036_codex_gui():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    uris = {name: (GUI_DIR / "js" / f"{name}.js").as_uri() for name in ("store", "composer", "cards")}
    script = """
class El {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = []; this.className = "";
    this.dataset = {}; this.style = {}; this.hidden = false; this._text = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
  }
  set textContent(v) { this._text = String(v ?? ""); this.children = []; }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("|") : this._text; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute() {}
  addEventListener() {}
  find(cls) {
    if (this.className.split(" ").includes(cls)) return this;
    for (const c of this.children) { const hit = c.find ? c.find(cls) : null; if (hit) return hit; }
    return null;
  }
}
class TextNode { constructor(t) { this.nodeType = 3; this.textContent = t; } }
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = {
  documentElement: { dataset: {} },
  createElement: (tag) => new El(tag),
  createTextNode: (t) => new TextNode(t),
};
const { normalizeModeForHarness } = await import(STORE);
const { store } = await import(STORE);
store.absent = { claude: { name: "Claude Code" }, codex: { name: "Codex" }, opencode: { name: "OpenCode" }, vibe: { name: "Mistral Vibe" }, agy: { name: "Antigravity" } };
const { formatStatuslineSegments } = await import(COMPOSER);
const { renderRequestCard } = await import(CARDS);
const same = (got, want, what) => { if (got !== want) throw new Error(`${what}: got ${got}, want ${want}`); };

// The pane's own cost: plan usage at list price, never plain dollars.
const session = (extra) =>
  formatStatuslineSegments({ folder: "C:\\\\x", harness: "codex", isDraft: false, ...extra }).find((s) => s.kind === "session");
let s = session({ sessionQuotaDollars: 0.04 });
same(s.text, "session: ~$0.04 plan", "session cost");
if (!s.title.includes("subagents included")) throw new Error("title: " + s.title);
same(session({ sessionQuotaDollars: 0.04, sessionUnknownTurns: 1 }).text, "session: ~$0.04 plan +1?", "unknown turns");
same(session({ sessionUnknownTurns: 2 }).text, "session: — +2?", "all unknown");
same(session({}).text, "session: ~$0.00 plan", "nothing yet");
// A turn has run but no figure has come in: unknown, never zero.
same(session({ context: { used: 5, size: 10 } }).text, "session: — plan", "cost not known");

// A blueprint's Claude mode moves over, but never into auto-review.
for (const m of ["auto", "acceptEdits", "accept-edits"]) same(normalizeModeForHarness("codex", m), "default", m);
for (const m of ["plan", "ask", "read-only", "auto-review", "default"]) same(normalizeModeForHarness("codex", m), m, m);
// And back: a Codex mode elsewhere becomes the nearest one that is no looser.
for (const h of ["claude", "agy", "opencode"]) same(normalizeModeForHarness(h, "read-only"), "plan", h);
for (const h of ["claude", "agy"]) for (const m of ["ask", "auto-review"]) same(normalizeModeForHarness(h, m), "default", h + m);

// Codex says why it asks; other harnesses send no reason and their card is unchanged.
const card = (data) => renderRequestCard({ data: { request_id: "r", kind: "permission", answer_by: "request", ...data }, _closed: null }, "s", {});
const tool = { name: "shell", shape: "command", command: "git push", raw: {} };
same(card({ tool, reason: "Push the branch?" }).find("perm-reason").textContent, "Push the branch?", "reason");
same(card({ tool }).find("perm-reason"), null, "no reason");
"""
    for name, uri in uris.items():
        script = script.replace(f"import({name.upper()})", f"import({json.dumps(uri)})")
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15
    )
    assert proc.returncode == 0, f"node codex GUI check failed:\n{proc.stdout}\n{proc.stderr}"

    for name in ("header.js", "sessions.js"):
        text = (GUI_DIR / "js" / name).read_text(encoding="utf-8")
        assert 'harness === "codex"' in text, name
    editor = (GUI_DIR / "js" / "blueprints.js").read_text(encoding="utf-8")
    assert "needs Read and Bash" in editor
    for mode in ('"ask", "Ask first"', '"read-only", "Read-only"', '"auto-review", "Auto-review"'):
        assert mode in editor


def test_on037_vibe_gui():
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    uris = {name: (GUI_DIR / "js" / f"{name}.js").as_uri() for name in ("store", "composer", "usage")}
    script = """
class El {
  constructor(tag) {
    this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = []; this.className = "";
    this.dataset = {}; this.style = {}; this.hidden = false; this._text = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } };
  }
  set textContent(v) { this._text = String(v ?? ""); this.children = []; }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute() {}
  addEventListener() {}
  walk(fn) { fn(this); for (const c of this.children) c.walk(fn); }
}
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = { documentElement: { dataset: {} }, createElement: (tag) => new El(tag) };
const { store, setUsageSummary, normalizeModeForHarness } = await import(STORE);
store.absent = { claude: { name: "Claude Code" }, codex: { name: "Codex" }, opencode: { name: "OpenCode" }, vibe: { name: "Mistral Vibe" }, agy: { name: "Antigravity" } };  // as the `harnesses` answer names them
const { formatStatuslineSegments } = await import(COMPOSER);
const { initUsage } = await import(USAGE);
const same = (got, want, what) => { if (got !== want) throw new Error(`${what}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`); };

const reset = Math.floor(Date.now() / 1000) + 9 * 86400;
const limits = (used, resets_at = reset) => ({ source: "live", as_of: 1, windows: [{ label: "month", minutes: 43200, used_percent: used, resets_at }] });
const all = (vibe) => {
  const month_by_harness = { claude: { dollars: 1, unknown_turns: 0, turns: 1 }, codex: { quota_dollars: 2, unknown_turns: 0, turns: 1, limits: null } };
  if (vibe) month_by_harness.vibe = vibe;
  setUsageSummary({ today: {}, month: {}, month_by_harness });
  return formatStatuslineSegments({ folder: "C:/x", harness: "claude", usageSummary: store.usageSummary });
};
const seg = (vibe) => all(vibe).find((s) => s.kind === "month-vibe");
const known = { quota_dollars: 0.15, unknown_turns: 0, turns: 3 };
let s = seg({ ...known, limits: limits(5) });
same(s.text, "vibe: month 5% used · ~$0.15", "text");
same(s.tone, "ok", "tone");
// More than a week away, a weekday alone would name the wrong day.
const when = new Date(reset * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
if (!s.title.includes(`month resets ${when}`)) throw new Error("title: " + s.title);
if (!s.title.includes("all Mistral Vibe use on your account") || !s.title.includes("Bridge's own Mistral Vibe turns")) throw new Error("title: " + s.title);
same(seg({ ...known, limits: limits(70) }).tone, "warn", "70 used");
same(seg({ ...known, limits: limits(90) }).tone, "crit", "90 used");
same(seg({ ...known, limits: limits(5, Date.now() / 1000 - 5) }).text, "vibe: month — · ~$0.15", "the month is over");
same(seg({ ...known, limits: null }).text, "vibe: ~$0.15", "no reading");
same(seg({ quota_dollars: null, unknown_turns: 2, turns: 2, limits: limits(5) }).text, "vibe: month 5% used · — +2?", "unknown is never zero");
same(all({ ...known, limits: null }).findIndex((x) => x.kind === "month-vibe"), all(null).findIndex((x) => x.kind === "month-codex") + 1, "order");
if (all(null).some((x) => /vibe|mistral/i.test(x.text + x.title))) throw new Error("vibe named where it is not installed");
if ("vibe" in store.usageSummary.month_by_harness) throw new Error("store invented a vibe key");

const session = (extra) => formatStatuslineSegments({ folder: "C:/x", harness: "vibe", isDraft: false, ...extra }).find((x) => x.kind === "session");
same(session({ sessionQuotaDollars: 0.04 }).text, "session: ~$0.04 plan", "session");
if (/OpenAI|Codex/.test(session({ sessionQuotaDollars: 0.04 }).title)) throw new Error("another harness's title");
same(session({ sessionQuotaDollars: 0.04, sessionUnknownTurns: 1 }).text, "session: ~$0.04 plan +1?", "unknown turns");
same(session({ sessionUnknownTurns: 2 }).text, "session: — +2?", "all unknown");
same(session({}).text, "session: ~$0.00 plan", "nothing yet");

const modes = { default: "accept-edits", auto: "accept-edits", acceptEdits: "accept-edits", "auto-review": "accept-edits", plan: "read-only", ask: "ask", "read-only": "read-only", "accept-edits": "accept-edits" };
for (const [from, to] of Object.entries(modes)) same(normalizeModeForHarness("vibe", from), to, from);
same(normalizeModeForHarness("claude", "accept-edits"), "acceptEdits", "and back");
same(normalizeModeForHarness("codex", "accept-edits"), "default", "and to Codex");

async function usage(rows) {
  const el = new El("div");
  await initUsage(el, { ws: { call: async () => ({ rows }) } }).refresh();
  const out = { cells: [], subtitle: "", all: el.textContent };
  el.walk((n) => { if (n.tagName === "TD") out.cells.push(n.textContent); if (n.className === "usage-subtitle") out.subtitle = n.textContent; });
  return out;
}
const row = { key: "vibe", turns: 2, input: 5, cache_read: 0, output: 3, thinking: 0, dollars: null, quota_dollars: 1.02, unknown_turns: 1 };
let u = await usage([row]);
if (!u.cells.includes("~$1.02")) throw new Error("cell: " + u.cells);
if (!/Vibe/.test(u.subtitle) || /Codex/.test(u.subtitle)) throw new Error("subtitle: " + u.subtitle);
if (/turn unknown cost/.test(u.all)) throw new Error("an unpriced Vibe turn shown as unknown spend");
u = await usage([{ ...row, key: "claude", dollars: 1, quota_dollars: null, unknown_turns: 0 }]);
if (/Vibe/.test(u.subtitle)) throw new Error("subtitle names Vibe without rows");
"""
    for name, uri in uris.items():
        script = script.replace(f"import({name.upper()})", f"import({json.dumps(uri)})")
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15
    )
    assert proc.returncode == 0, f"node vibe GUI check failed:\n{proc.stdout}\n{proc.stderr}"

    for name in ("header.js", "sessions.js"):
        text = (GUI_DIR / "js" / name).read_text(encoding="utf-8")
        assert 'harness === "vibe"' in text, name
    assert "searches through its shell" in (GUI_DIR / "js" / "blueprints.js").read_text(encoding="utf-8")
    themes = (GUI_DIR / "themes.css").read_text(encoding="utf-8")
    assert themes.count("--harness-vibe:") == themes.count("--harness-vibe-soft:") == 6
    assert ".harness-pill.vibe" in (GUI_DIR / "style.css").read_text(encoding="utf-8")


def test_on036_plain_windows_path_links_open_as_files():
    """Codex links files as [a.py:2](C:/r/a.py:2); they must be links, not raw text."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = """
class Node {}
globalThis.Node = Node;
class El extends Node {
  constructor(tag) { super(); this.nodeType = 1; this.tagName = tag.toUpperCase(); this.children = []; this.dataset = {}; this.style = {}; this.className = ""; this._text = "";
    this.classList = { add() {}, remove() {}, toggle() {}, contains() { return false; } }; }
  set textContent(v) { this._text = String(v ?? ""); this.children = []; }
  get textContent() { return this.children.length ? this.children.map((c) => c.textContent).join("") : this._text; }
  get childNodes() { return this.children; }
  appendChild(c) { if (c.tagName === "#FRAG") this.children.push(...c.children); else this.children.push(c); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  setAttribute() {} addEventListener() {}
  links() { return [...(this.tagName === "A" ? [this] : []), ...this.children.flatMap((c) => (c.links ? c.links() : []))]; }
}
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = {
  documentElement: { dataset: {} }, createElement: (t) => new El(t), createDocumentFragment: () => new El("#frag"),
  createTextNode: (t) => Object.assign(new Node(), { nodeType: 3, textContent: t }),
};
const { renderMarkdown } = await import(MARKDOWN);
const link = (md) => { const el = renderMarkdown(md); const a = el.links(); return a.length === 1 ? [a[0].dataset.fileUri, a[0].textContent] : a.length; };
const same = (md, want) => { const got = JSON.stringify(link(md)); if (got !== JSON.stringify(want)) throw new Error(`${md}: got ${got}, want ${JSON.stringify(want)}`); };
same("[a.py:2](C:/r/a.py:2)", ["file:///C:/r/a.py#L2", "a.py:2"]);
same("[a.py](/C:/my%20repo/a.py)", ["file:///C:/my%20repo/a.py", "a.py"]);
same("[a.py](<C:/my repo/a.py:12:5>)", ["file:///C:/my%20repo/a.py#L12", "a.py"]);
same("[a.py](C:\\\\r\\\\a#1.py)", ["file:///C:/r/a%231.py", "a.py"]);
same("[a.py](file:///C:/r/a.py#L3)", ["file:///C:/r/a.py#L3", "a.py"]);
for (const bad of ["[x](//server/share/a.py)", "[x](a.py:2)", "[x](javascript:alert)", "[x](C:)"]) same(bad, 0);
""".replace("MARKDOWN", json.dumps((GUI_DIR / "js" / "markdown.js").as_uri()))
    proc = subprocess.run(
        [node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15
    )
    assert proc.returncode == 0, f"node link check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on039_a_helper_goes_by_its_models_name():
    """The option list of its harness may not be loaded in this window, so the name Bridge gave it counts."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = """
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = { documentElement: { dataset: {} } };
const { store } = await import(STORE);
const { helperName, waitingLabel } = await import(HELPERS);
const helper = (id, model, label, open = true) => ({ session_id: id, harness: "opencode", model, state: "working", created_at: 1, helper: { lead: "L", open, label } });
const same = (got, want) => { if (got !== want) throw new Error(`got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`); };
const lead = { session_id: "L", state: "working" };
store.sessions.set("a", helper("a", "opencode-go/deepseek-v4.1-flash", "DeepSeek V4.1 Flash"));
same(helperName(store.sessions.get("a")), "DeepSeek V4.1 Flash");
same(waitingLabel(lead), "Waiting for DeepSeek V4.1 Flash");
same(waitingLabel({ ...lead, state: "idle" }), "");
store.sessions.set("b", helper("b", "opencode-go/glm-5.3", "GLM-5.3"));
same(waitingLabel(lead), "Waiting for 2 helpers");
store.sessions.set("b", helper("b", "opencode-go/glm-5.3", "GLM-5.3", false));
same(waitingLabel(lead), "Waiting for DeepSeek V4.1 Flash");
// Work that is handed over: a chat waits for it when it has nothing else to do, and not in the middle of a turn. A reviewer is the helper's affair.
const at = (kind, state, more = {}) => ({ ...helper("a", "opencode-go/deepseek-v4.1-flash", "DeepSeek V4.1 Flash"), state, helper: { lead: "L", open: true, label: "DeepSeek V4.1 Flash", kind, ...more } });
for (const state of ["working", "idle", "stopped"]) {
  store.sessions.set("a", at("work", state));
  same(waitingLabel(lead), "");
  same(waitingLabel({ ...lead, state: "idle", work_out: true }), "Waiting for DeepSeek V4.1 Flash");
}
store.sessions.set("r", { ...at("folder", "working", { reviews: "a", label: "GLM-5.3" }), session_id: "r" });
same(waitingLabel(lead), "");
same(waitingLabel({ ...lead, state: "idle", work_out: true }), "Waiting for DeepSeek V4.1 Flash");
store.sessions.delete("r");
store.sessions.delete("a");
same(waitingLabel({ ...lead, state: "idle", work_out: true }), "Waiting for its helper"); // before its session is there
same(waitingLabel({ ...lead, state: "idle" }), "");
store.sessions.set("a", helper("a", "opencode-go/deepseek-v4.1-flash", "DeepSeek V4.1 Flash"));
store.settings = { ...store.settings, model_aliases: { "opencode:opencode-go/deepseek-v4.1-flash": "Flash" } };
same(helperName(store.sessions.get("a")), "Flash"); // the operator's own name for a model wins
same(helperName({ harness: "vibe", model: "glm-5-3", title: "x", helper: { lead: "L" } }), "glm-5-3"); // from before the label
same(helperName({ harness: "vibe", model: "glm-5-3", title: "x", helper: { lead: "L", label: "GLM-5.3 (Mistral Hosted)" } }), "GLM-5.3"); // a badge has no room for remarks
store.settings = { ...store.settings, model_aliases: { "vibe:glm-5-3": "GLM (plan)" } };
same(helperName({ harness: "vibe", model: "glm-5-3", title: "x", helper: { lead: "L", label: "GLM-5.3 (Mistral Hosted)" } }), "GLM (plan)"); // but the operator's own name stays whole
"""
    for name, file in (("STORE", "store.js"), ("HELPERS", "helpers.js")):
        script = script.replace(f"import({name})", f"import({json.dumps((GUI_DIR / 'js' / file).as_uri())})")
    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"node helper name check failed:\n{proc.stdout}\n{proc.stderr}"


def test_only_codex_sends_a_reason_with_a_permission_request():
    adapters = Path(GUI_DIR).parent / "adapters"
    for name in ("claude.py", "claude_map.py", "agy.py", "agy_map.py", "opencode.py", "opencode_map.py"):
        assert '"reason"' not in (adapters / name).read_text(encoding="utf-8"), name


def test_on039_reports_are_not_what_the_operator_wrote():
    """Arrow up in the composer brings back their own messages only."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = """
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = { documentElement: { dataset: {} } };
const { store, applyRecord, getSessionPromptHistory } = await import(STORE);
store.sessions.set("L", { session_id: "L", state: "idle" });
const said = (seq, text, origin) => applyRecord("L", { seq, ts: 1, kind: "user_message", data: { blocks: [{ type: "text", text }], ...(origin ? { origin } : {}) } });
said(1, "from before", undefined);
said(2, "mine", "operator");
said(3, "[Bridge] Report from GLM", "report");
said(4, "a brief", "lead");
const got = JSON.stringify(getSessionPromptHistory("L"));
if (got !== JSON.stringify(["from before", "mine"])) throw new Error(got);
"""
    script = script.replace("import(STORE)", f"import({json.dumps((GUI_DIR / 'js' / 'store.js').as_uri())})")
    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert proc.returncode == 0, f"node history check failed:\n{proc.stdout}\n{proc.stderr}"


def test_on047_a_long_paragraph_is_drawn_at_once():
    """A text from elsewhere can be one paragraph of 200 KB. Written sign by sign it froze the window for 20 seconds."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    script = """
const written = { signs: 0, nodes: 0 };
class Text { nodeType = 3; constructor(v) { written.nodes++; this.nodeValue = v; } set nodeValue(v) { written.signs += v.length; this.v = v; } get nodeValue() { return this.v; } get textContent() { return this.v; } }
class El {
  nodeType = 1; children = []; dataset = {}; style = {}; className = "";
  constructor(tag) { this.tagName = tag; }
  set textContent(v) { this.children = v ? [new Text(v)] : []; }
  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  appendChild(c) { this.children.push(...(c.tagName === "frag" ? c.children : [c])); return c; }
  append(...cs) { cs.forEach((c) => this.appendChild(c)); }
  setAttribute() {} addEventListener() {}
}
globalThis.Node = { TEXT_NODE: 3 };
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.document = { documentElement: { dataset: {} }, createElement: (t) => new El(t), createDocumentFragment: () => new El("frag"), createTextNode: (v) => new Text(v) };
const { renderMarkdown } = await import(MARKDOWN);
const words = "Some words, a_name and more. ".repeat(7000);
const drawn = renderMarkdown(words);
if (drawn.textContent.trim() !== words.trim()) throw new Error("it is another text now");
if (written.nodes > 2 || written.signs > 2 * words.length) throw new Error(JSON.stringify(written));
const mixed = renderMarkdown("one **two** \\\\* three `four` [five");
const parts = mixed.children[0].children.map((c) => (c.nodeType === 3 ? c.nodeValue : `<${c.tagName}>${c.textContent}`));
if (JSON.stringify(parts) !== JSON.stringify(["one ", "<strong>two", " * three ", "<code>four", " [five"])) throw new Error(JSON.stringify(parts));
for (const open of ["_a b ", "a * b ", "[a](b "]) {  // signs that nothing closes: each one looked through all the rest
  const began = performance.now(), text = open.repeat(200000 / open.length);
  if (renderMarkdown(text).textContent.trim() !== text.trim()) throw new Error(`${open}: it is another text now`);
  if (performance.now() - began > 5000) throw new Error(`${open}: ${performance.now() - began} ms`);
}
const signs = (md) => renderMarkdown(md).children[0].children.map((c) => (c.nodeType === 3 ? c.nodeValue : `<${c.tagName}>${c.textContent}`));
for (const [md, want] of [["_a_ and _b", ["<em>a", " and _b"]], ["* a *b* c", ["* a ", "<em>b", " c"]], ["x *a b* and * c", ["x ", "<em>a b", " and * c"]], ["[a](b [c](https://example.org/(d)) e", ["[a](b ", "<a>c", " e"]]]) {
  if (JSON.stringify(signs("t " + md)) !== JSON.stringify([`t ${want[0].startsWith("<") ? "" : want[0]}`, ...want.slice(want[0].startsWith("<") ? 0 : 1)])) throw new Error(JSON.stringify([md, signs("t " + md)]));
}
""".replace("MARKDOWN", json.dumps((GUI_DIR / "js" / "markdown.js").as_uri()))
    done = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
