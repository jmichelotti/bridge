// What the page looks like and remembers from one start of Bridge to the next: the theme, widths, what is folded, earlier
// messages. The page's own storage is a new one at every start, because Bridge's address is. So Bridge keeps these as well
// (`keep_page` in bridge/server.py) and puts them back before the page is drawn (index.html). The panes are not among
// them: Bridge opens with one.

const PAUSE_MS = 400;
const values = new Map();
const untold = new Set(); // the keys whose value Bridge does not have yet
let tell = null; // null until the page is connected
let timer = null;

export function remember(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch (_) {}
  values.set(key, value);
  untold.add(key);
  // In short pauses: a width changes with every move of the mouse.
  if (tell) timer ??= setTimeout(tellAll, PAUSE_MS);
}

export function startRemembering(tellBridge) {
  tell = tellBridge;
  tellAll();
}

function tellAll() {
  timer = null;
  for (const key of Array.from(untold)) {
    untold.delete(key);
    tell(key, values.get(key)).catch(() => untold.add(key)); // it goes with the next one
  }
}
