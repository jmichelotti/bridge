"""Page-side helpers for ``Sandbox``: scripts, desktop stubs and key codes (ON-025).

Every value that goes into a script is passed through ``json.dumps``, so a
selector or a text with quotes cannot break out of its string.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

# --- desktop stubs -------------------------------------------------------

# The page's bridges to native dialogs and other programs (spec, O4).
API_STUBS = (
    "pick_folder",
    "pick_files",
    "pick_markdown_files",
    "save_markdown_file",
    "open_external",
    "open_file",
    "open_crash_log",
)
DIALOG_STUBS = ("confirm", "alert", "prompt")
STUB_NAMES = frozenset(API_STUBS + DIALOG_STUBS)


def default_returns(work: str) -> dict[str, Any]:
    """Scripted values; ``alert`` has none, so it returns ``undefined``."""
    return {
        "pick_folder": work,
        "pick_files": [],
        "pick_markdown_files": [],
        "save_markdown_file": {"ok": False, "cancelled": True},
        "open_external": False,
        "open_file": {"ok": True},
        "open_crash_log": {"ok": True},
        "confirm": True,
        "prompt": None,
    }


# Runs at the start of every new document and once after each boot. The
# dialogs are replaced at once; pywebview creates ``window.pywebview.api``
# empty and fills it later (finish.js), so the API members are replaced
# once they exist, by polling and on ``pywebviewready``. Re-running it only
# refreshes the scripted values.
_STUB_SCRIPT = """(() => {
  const w = window;
  const RETURNS = %(returns)s;
  const API = %(api)s;
  const st = w.__bridgeTestDesktop || (w.__bridgeTestDesktop = { patched: false });
  st.returns = RETURNS;
  if (!Array.isArray(w.__bridgeTestDesktopCalls)) w.__bridgeTestDesktopCalls = [];
  const record = (name, args) => {
    let copy;
    try { copy = JSON.parse(JSON.stringify(Array.from(args))); } catch (_) { copy = []; }
    w.__bridgeTestDesktopCalls.push({ name, args: copy });
  };
  const value = (name, fallback) => {
    if (!Object.prototype.hasOwnProperty.call(st.returns, name)) return fallback;
    const v = st.returns[name];
    return v === undefined ? undefined : JSON.parse(JSON.stringify(v));
  };
  if (!st.dialogs) {
    st.dialogs = true;
    w.confirm = function () { record("confirm", arguments); return value("confirm", true); };
    w.alert = function () { record("alert", arguments); return value("alert", undefined); };
    w.prompt = function () { record("prompt", arguments); return value("prompt", null); };
  }
  const patch = () => {
    const api = w.pywebview && w.pywebview.api;
    if (!api || !API.some((n) => typeof api[n] === "function")) return false;
    for (const name of API) {
      if (api[name] && api[name].__bridgeTestStub) continue;
      const stub = function () {
        record(name, arguments);
        return Promise.resolve(value(name, undefined));
      };
      stub.__bridgeTestStub = true;
      api[name] = stub;
    }
    st.patched = true;
    return true;
  };
  if (!st.watching) {
    st.watching = true;
    w.addEventListener("pywebviewready", () => { patch(); st.ready = true; });
    const timer = setInterval(() => { if (patch()) clearInterval(timer); }, 20);
  }
  patch();
  return st.patched;
})()"""


def stub_script(returns: Mapping[str, Any]) -> str:
    return _STUB_SCRIPT % {
        "returns": json.dumps(dict(returns), ensure_ascii=False),
        "api": json.dumps(list(API_STUBS)),
    }


# Not before the page has heard that pywebview is there: it draws its header again then, and what the driver has
# typed into it would be gone.
STUBS_PATCHED = (
    "!!(window.__bridgeTestDesktop && window.__bridgeTestDesktop.patched && window.__bridgeTestDesktop.ready"
    " && window.pywebview && window.pywebview.api"
    " && window.pywebview.api.pick_folder && window.pywebview.api.pick_folder.__bridgeTestStub)"
)
DESKTOP_CALLS = "Array.isArray(window.__bridgeTestDesktopCalls) ? window.__bridgeTestDesktopCalls : []"


def set_return(name: str, value: Any) -> str:
    """Change one scripted value in the current document only."""
    return (
        "(() => { const st = window.__bridgeTestDesktop; if (!st) return false; "
        f"st.returns[{json.dumps(name)}] = {json.dumps(value, ensure_ascii=False)}; return true; }})()"
    )


# --- reads and the click rule ---------------------------------------------


def js_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def query_text(selector: str | None) -> str:
    if selector is None:
        return "document.body ? document.body.innerText : ''"
    return (
        f"(() => {{ const el = document.querySelector({js_str(selector)}); "
        "return el ? { found: true, text: el.innerText } : { found: false }; })()"
    )


def query_exists(selector: str) -> str:
    return f"!!document.querySelector({js_str(selector)})"


def query_box(selector: str) -> str:
    return (
        f"(() => {{ const el = document.querySelector({js_str(selector)}); if (!el) return null; "
        "const r = el.getBoundingClientRect(); "
        "return { x: r.x, y: r.y, width: r.width, height: r.height }; })()"
    )


# Scroll into view, require a positive size inside the viewport, and the
# element (or something inside it) as the hit target at its centre.
_AIM = """(() => {
  const el = document.querySelector(%(selector)s);
  if (!el) return { state: "missing" };
  el.scrollIntoView({ block: "center", inline: "center" });
  const r = el.getBoundingClientRect();
  if (!(r.width > 0 && r.height > 0)) return { state: "hidden" };
  const x = r.left + r.width / 2;
  const y = r.top + r.height / 2;
  if (x < 0 || y < 0 || x >= window.innerWidth || y >= window.innerHeight) {
    return { state: "hidden" };
  }
  const hit = document.elementFromPoint(x, y);
  if (!hit || !(hit === el || el.contains(hit))) return { state: "covered" };
  return { state: "ok", x, y };
})()"""


def aim(selector: str) -> str:
    return _AIM % {"selector": js_str(selector)}


# The smallest visible element whose trimmed text is ``text``: its whole
# text first, else its own text nodes (a button with a shortcut badge reads
# "1Allow" whole and "Allow" on its own). Buttons, links and labels win
# over other elements. The winner is marked so the click rule can find it.
_MARK_TEXT = """(() => {
  const want = %(text)s;
  const mark = %(mark)s;
  const root = %(within)s === null ? document.body : document.querySelector(%(within)s);
  if (!root) return { state: "no-root" };
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return 0;
    const cs = getComputedStyle(el);
    if (cs.visibility === "hidden" || cs.display === "none") return 0;
    return r.width * r.height;
  };
  const own = (el) => Array.from(el.childNodes)
    .filter((n) => n.nodeType === 3).map((n) => n.textContent).join("").trim();
  const preferred = (el) => el.matches("button, [role=button], label, a, summary, option");
  const all = [root, ...root.querySelectorAll("*")];
  for (const read of [(el) => (el.innerText || "").trim(), own]) {
    let best = null;
    for (const el of all) {
      if (read(el) !== want) continue;
      const area = visible(el);
      if (!area) continue;
      const rank = [preferred(el) ? 0 : 1, area];
      if (!best || rank[0] < best.rank[0] || (rank[0] === best.rank[0] && rank[1] < best.rank[1])) {
        best = { el, rank };
      }
    }
    if (best) {
      best.el.setAttribute("data-bridge-test-click", mark);
      return { state: "ok" };
    }
  }
  return { state: "missing" };
})()"""


def mark_text(text: str, within: str | None, mark: str) -> str:
    return _MARK_TEXT % {
        "text": js_str(text),
        "mark": js_str(mark),
        "within": "null" if within is None else js_str(within),
    }


def unmark(mark: str) -> str:
    return (
        f"(() => {{ for (const el of document.querySelectorAll({js_str(marked(mark))})) "
        "el.removeAttribute('data-bridge-test-click'); })()"
    )


def marked(mark: str) -> str:
    return f'[data-bridge-test-click="{mark}"]'

# After a click on it: is it an enabled, editable field, now focused and
# with its contents selected?
_PREPARE_FILL = """(() => {
  const el = document.querySelector(%(selector)s);
  if (!el) return "missing";
  const field = el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement;
  if (!field && !el.isContentEditable) return "not editable";
  if (el.disabled || el.readOnly) return "disabled";
  if (document.activeElement !== el) el.focus();
  if (document.activeElement !== el) return "not focused";
  if (field) {
    el.select();
  } else {
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
  }
  return "ok";
})()"""


def prepare_fill(selector: str) -> str:
    return _PREPARE_FILL % {"selector": js_str(selector)}


def field_value(selector: str) -> str:
    return (
        f"(() => {{ const el = document.querySelector({js_str(selector)}); if (!el) return null; "
        "return 'value' in el ? el.value : el.innerText; })()"
    )


# --- Bridge's own state, read from window.__bridge.store -------------------

FOCUSED_PANE = """(() => {
  const s = window.__bridge && window.__bridge.store;
  if (!s || !Array.isArray(s.panes)) return null;
  const p = s.panes[s.focusedPane];
  if (!p) return null;
  return {
    index: s.focusedPane,
    session: p.session || null,
    folder: p.draft ? (p.draft.folder || "") : null,
    harness: p.draft ? (p.draft.harness || "") : null,
    view: s.view,
  };
})()"""

KNOWN_SESSIONS = (
    "(() => { const s = window.__bridge && window.__bridge.store; "
    "return s && s.sessions ? Array.from(s.sessions.keys()) : []; })()"
)


def pane(index: int) -> str:
    return f'.pane[data-pane-index="{int(index)}"]'


def session_pane(session_id: str) -> str:
    return f".pane[data-session={js_str(session_id)}]"


def composer_ready(selector: str) -> str:
    return (
        f"(() => {{ const el = document.querySelector({js_str(selector)}); "
        "return !!el && !el.disabled; })()"
    )


def choose_harness(index: int, harness: str) -> str:
    """Pick a harness in a draft's select (a native popup cannot be driven)."""
    selector = pane(index) + ' select[data-control="draft-harness"]'
    return (
        f"(() => {{ const sel = document.querySelector({js_str(selector)}); "
        "if (!sel) return false; "
        f"sel.value = {js_str(harness)}; "
        "sel.dispatchEvent(new Event('change', { bubbles: true })); return true; })()"
    )


# --- keys -------------------------------------------------------------------

MODIFIER_BITS = {"alt": 1, "control": 2, "ctrl": 2, "meta": 4, "command": 4, "shift": 8}

# key: (code, windowsVirtualKeyCode, text)
_NAMED_KEYS: dict[str, tuple[str, int, str]] = {
    "Enter": ("Enter", 13, "\r"),
    "Escape": ("Escape", 27, ""),
    "Tab": ("Tab", 9, ""),
    "Backspace": ("Backspace", 8, ""),
    "Delete": ("Delete", 46, ""),
    "ArrowUp": ("ArrowUp", 38, ""),
    "ArrowDown": ("ArrowDown", 40, ""),
    "ArrowLeft": ("ArrowLeft", 37, ""),
    "ArrowRight": ("ArrowRight", 39, ""),
    "Home": ("Home", 36, ""),
    "End": ("End", 35, ""),
    "PageUp": ("PageUp", 33, ""),
    "PageDown": ("PageDown", 34, ""),
    " ": ("Space", 32, " "),
}

_PUNCTUATION: dict[str, tuple[str, int]] = {
    ";": ("Semicolon", 186), ":": ("Semicolon", 186),
    "=": ("Equal", 187), "+": ("Equal", 187),
    ",": ("Comma", 188), "<": ("Comma", 188),
    "-": ("Minus", 189), "_": ("Minus", 189),
    ".": ("Period", 190), ">": ("Period", 190),
    "/": ("Slash", 191), "?": ("Slash", 191),
    "`": ("Backquote", 192), "~": ("Backquote", 192),
    "[": ("BracketLeft", 219), "{": ("BracketLeft", 219),
    "\\": ("Backslash", 220), "|": ("Backslash", 220),
    "]": ("BracketRight", 221), "}": ("BracketRight", 221),
    "'": ("Quote", 222), '"': ("Quote", 222),
}
_SHIFTED_DIGITS = dict(zip(")!@#$%^&*(", "0123456789"))


def modifier_mask(modifiers: Sequence[str]) -> int:
    mask = 0
    for name in modifiers:
        bit = MODIFIER_BITS.get(str(name).lower())
        if bit is None:
            raise ValueError(f"unknown modifier: {name!r} (use Alt, Control, Meta or Shift)")
        mask |= bit
    return mask


def key_events(key: str, mask: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """``Input.dispatchKeyEvent`` params for the key's press and release."""
    if key in _NAMED_KEYS:
        code, vk, text = _NAMED_KEYS[key]
    elif len(key) == 1:
        if key.isascii() and key.isalpha():
            code, vk = f"Key{key.upper()}", ord(key.upper())
        elif key.isdigit() and key.isascii():
            code, vk = f"Digit{key}", ord(key)
        elif key in _SHIFTED_DIGITS:
            digit = _SHIFTED_DIGITS[key]
            code, vk = f"Digit{digit}", ord(digit)
        elif key in _PUNCTUATION:
            code, vk = _PUNCTUATION[key]
        else:
            code, vk = "", 0
        text = key
    else:
        raise ValueError(f"unknown key: {key!r}")
    # A chord with Control, Alt or Meta types nothing.
    if mask & (1 | 2 | 4):
        text = ""
    base = {
        "modifiers": mask,
        "key": key,
        "code": code,
        "windowsVirtualKeyCode": vk,
        "nativeVirtualKeyCode": vk,
    }
    down = {**base, "type": "keyDown" if text else "rawKeyDown"}
    if text:
        down["text"] = text
        down["unmodifiedText"] = text
    up = {**base, "type": "keyUp"}
    return down, up
