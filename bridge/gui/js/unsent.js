// What is typed into a chat and not sent yet, so that a reload or another chat in the pane does not
// lose it. Bridge keeps it (bridge/unsent.py): the page's own storage is a new one at every start.
//
// A key is a session's id, or "new:<n>" for the new-chat box of the nth pane.

const PAUSE_MS = 400;
const texts = new Map();
const pending = new Set();
let tell = null; // null until Bridge has said what there is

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

export function keepUnsent(key, text) {
  const next = text.trim() ? text : "";
  if (next === unsentText(key)) return;
  if (next) texts.set(key, next);
  else texts.delete(key);
  if (!tell || pending.has(key)) return;
  // Told in short pauses and not only when the typing stops, so that little is lost if the window dies.
  pending.add(key);
  setTimeout(() => {
    pending.delete(key);
    tell(key, unsentText(key)).catch(() => {});
  }, PAUSE_MS);
}
