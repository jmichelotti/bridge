// Decides when the page redraws (ON-035). A streamed reply arrives in many small pieces, and
// drawing each one lays out the chat again, so streamed updates share one draw per interval.
// Everything else (clicks, request cards, state changes) draws on the next animation frame.

export const STREAM_RENDER_MS = 200;

const STREAMED_KINDS = new Set(["text", "thinking", "tool_started", "tool_updated"]);

export function isStreamedRecord(record) {
  return STREAMED_KINDS.has(record?.kind);
}

export function createRenderScheduler(render, {
  interval = STREAM_RENDER_MS,
  now = () => performance.now(),
  raf = (fn) => requestAnimationFrame(fn),
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (id) => clearTimeout(id),
} = {}) {
  let frameQueued = false;
  let timer = null;
  let lastRender = -Infinity;

  function cancelTimer() {
    if (timer !== null) {
      clearTimer(timer);
      timer = null;
    }
  }

  function flush() {
    frameQueued = false;
    cancelTimer();
    lastRender = now();
    render();
  }

  function queueFrame() {
    cancelTimer();
    if (frameQueued) return;
    frameQueued = true;
    raf(() => {
      // A flush() since then has already drawn this.
      if (frameQueued) flush();
    });
  }

  function schedule({ streamed = false } = {}) {
    if (frameQueued) return;
    const wait = streamed ? lastRender + interval - now() : 0;
    if (wait <= 0) {
      queueFrame();
    } else if (timer === null) {
      timer = setTimer(() => {
        timer = null;
        queueFrame();
      }, wait);
    }
  }

  return { schedule, flush, pending: () => frameQueued || timer !== null };
}
