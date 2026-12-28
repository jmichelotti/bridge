// What a new page would not have any more (ON-045). When the window needs a fresh engine, Bridge asks here
// first (bridge/webview_guard.py). Texts in the message boxes are not among it: Bridge keeps them (unsent.js).

const STILL_TYPING_MS = 10000;
const OPEN_EXTRACT = ".backlog-extract-panel:not([hidden])";
const FIELDS = `.card-input, .backlog-quick-add-input, ${OPEN_EXTRACT} .backlog-extract-input, ${OPEN_EXTRACT} .backlog-extract-textarea`;
const CHOICES = ".question-options .selected";

let sending = 0;
let typedAt = null;
let clock = () => performance.now();

// A message is on its way until `work` is done: for a new chat that takes seconds, and its box is empty by then.
export async function whileSending(work) {
  sending += 1;
  try {
    return await work();
  } finally {
    sending -= 1;
  }
}

// Only what is typed into a field counts. Clicks do not: in a window that is not drawn any more people click around.
export function watchTyping(target, now = clock) {
  clock = now;
  target.addEventListener("input", () => { typedAt = clock(); }, true);
}

// null, or what it is in words for the operator; `passing` when it will soon be over by itself. `places` are the
// page and every pane, seen or not: a view that is hidden still has what was typed in it, and so has a pane that
// another one, zoomed, has taken out of the page.
export function wouldLose(places = [document]) {
  const find = (selector) => places.flatMap((place) => Array.from(place.querySelectorAll(selector)));
  if (sending > 0) return { what: "a message that is being sent", passing: true };
  if (find(".composer-attachments:not([hidden])").length) return { what: "an attached file or picture", passing: false };
  if (find(".modal-backdrop:not([hidden])").length) return { what: "what is in the open dialog", passing: false };
  if (find("[data-unsaved]").length) return { what: "a text in the Backlog that could not be saved", passing: false };
  if (find(CHOICES).length || find(FIELDS).some((el) => String(el.value || "").trim())) {
    return { what: "an answer or a text that is not sent", passing: false };
  }
  if (typedAt !== null && clock() - typedAt < STILL_TYPING_MS) return { what: "what you are typing", passing: true };
  return null;
}
