// What is typed into a chat and not sent yet, so that a reload or another chat in the pane does not
// lose it. Bridge keeps it (bridge/unsent.py): the page's own storage is a new one at every start.
//
// A key is a session's id, or "new:<box>" for a chat that does not exist yet. Every pane has a box id
// of its own (store.js), which stays with it when panes move, and while it shows another chat.

const PAUSE_MS = 400;
const WINDOW_KEY = "bridge.window";
const NEW = "new:";
const texts = new Map();
const pending = new Set();
const boxes = new Map(); // key -> the message boxes that show it: a chat can be open in two panes
let tell = null; // null until Bridge has said what there is

export function newChatKey(box) {
  return NEW + box;
}

// The same after a reload, and another one in every other window or browser: a window's texts for new
// chats are not for others as long as it is open.
export function windowId() {
  try {
    if (!sessionStorage.getItem(WINDOW_KEY)) {
      sessionStorage.setItem(WINDOW_KEY, Math.random().toString(36).slice(2));
    }
    return sessionStorage.getItem(WINDOW_KEY);
  } catch (_) {
    return "";
  }
}

export function startUnsent(known, tellBridge) {
  const typedMeanwhile = Array.from(texts);
  texts.clear();
  for (const [key, text] of Object.entries(known || {})) texts.set(key, String(text));
  tell = tellBridge;
  for (const [key, text] of typedMeanwhile) keepUnsent(key, text);
}

export function unsentIsKnown() {
  return tell !== null;
}

export function unsentText(key) {
  return texts.get(key) || "";
}

// `show(text)` is called when the text changes anywhere but in this box. Returns how to end that.
export function watchUnsent(key, show) {
  if (!boxes.has(key)) boxes.set(key, new Set());
  boxes.get(key).add(show);
  return () => {
    const left = boxes.get(key);
    if (left && left.delete(show) && left.size === 0) boxes.delete(key);
  };
}

function put(key, text, from) {
  if (text) texts.set(key, text);
  else texts.delete(key);
  for (const show of Array.from(boxes.get(key) || [])) {
    if (show !== from) show(text);
  }
}

export function keepUnsent(key, text, from = null) {
  const next = text.trim() ? text : "";
  if (next === unsentText(key)) return;
  put(key, next, from);
  if (!tell || pending.has(key)) return;
  // Told in short pauses and not only when the typing stops, so that little is lost if the window dies.
  pending.add(key);
  setTimeout(() => {
    pending.delete(key);
    tell(key, unsentText(key)).catch(() => {});
  }, PAUSE_MS);
}

// The same chat in another page, such as Bridge in an outside browser. What was typed here in this very
// moment wins: Bridge gets it next.
export function unsentElsewhere(key, text) {
  if (!key.startsWith(NEW) && !pending.has(key) && text !== unsentText(key)) put(key, text, null);
}

// Texts for new chats whose box is gone: its pane was closed while it showed another chat, or Bridge
// was started anew. `open` has the keys of the boxes there are.
export function leftovers(open) {
  return Array.from(texts.keys()).filter((key) => key.startsWith(NEW) && !open.has(key));
}

// One of them moves into the box with this key. Bridge is told at once, and in this order, so that the
// text is never nowhere.
export function takeLeftover(key, open) {
  const [old] = leftovers(open);
  if (!old) return;
  for (const [k, text] of [[key, unsentText(old)], [old, ""]]) {
    put(k, text, null);
    tell(k, text).catch(() => {});
  }
}
