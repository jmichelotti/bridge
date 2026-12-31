// WebSocket client with request/reply RPC, upload helper, and auto-reconnect.

export function getToken() {
  return new URLSearchParams(location.search).get("token") || "";
}

export async function uploadFile(sessionId, file) {
  const token = getToken();
  const fd = new FormData();
  fd.append("file", file, file.name || "attachment");
  const url = `/upload?token=${encodeURIComponent(token)}&session=${encodeURIComponent(sessionId)}`;
  const res = await fetch(url, { method: "POST", body: fd });
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    throw new Error(text || `Upload failed (${res.status})`);
  }
  return await res.json();
}

export function connect(
  onEvent,
  onSessions,
  onGap,
  onActivity,
  onBacklogChanged,
  onHarnessOptions,
  onUsageChanged,
  onDeck,
  onUnsent,
  onUpdateState,
  onClosing,
  onWentOn,
  onHarnessReady
) {
  const token = getToken();
  const wsProto = location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${wsProto}//${location.host}/ws?token=${encodeURIComponent(token)}`;

  let ws = null;
  let nextId = 1;
  let closedByUser = false;
  let hasOpenedOnce = false;
  let reconnectDelay = 300;
  let reconnectTimer = null;
  let statusListener = null;

  const pending = new Map();       // id -> { resolve, reject }
  const outbox = [];               // queued calls while socket is opening
  const subscriptions = new Map(); // sessionId -> { lastSeq }

  function setStatus(connected, isReconnect = false) {
    if (typeof statusListener === "function") {
      try { statusListener(connected, isReconnect); } catch (_) {}
    }
  }

  function flushOutbox() {
    while (outbox.length > 0 && ws && ws.readyState === WebSocket.OPEN) {
      const item = outbox.shift();
      pending.set(item.id, { resolve: item.resolve, reject: item.reject });
      try {
        ws.send(item.payload);
      } catch (err) {
        pending.delete(item.id);
        item.reject(err);
      }
    }
  }

  function rawCall(op, params = {}) {
    const id = String(nextId++);
    const payload = JSON.stringify({ id, op, ...params });
    return new Promise((resolve, reject) => {
      if (ws && ws.readyState === WebSocket.OPEN) {
        pending.set(id, { resolve, reject });
        try {
          ws.send(payload);
        } catch (err) {
          pending.delete(id);
          reject(err);
        }
      } else if (!closedByUser) {
        outbox.push({ id, payload, resolve, reject });
      } else {
        reject(new Error("WebSocket is closed"));
      }
    });
  }

  function call(op, params = {}) {
    if (op === "subscribe" && params.session) {
      const fromSeq = Number(params.from_seq || 1);
      const prev = subscriptions.get(params.session);
      const tracked = Math.max(0, fromSeq - 1);
      subscriptions.set(params.session, {
        lastSeq: prev ? Math.max(prev.lastSeq, tracked) : tracked,
      });
    } else if (op === "unsubscribe" && params.session) {
      subscriptions.delete(params.session);
    }
    return rawCall(op, params);
  }

  async function resubscribeAll() {
    try {
      const res = await rawCall("list", {});
      if (res && Array.isArray(res.sessions) && typeof onSessions === "function") {
        onSessions(res.sessions);
      }
    } catch (_) {}

    for (const [sid, sub] of subscriptions.entries()) {
      const fromSeq = (sub.lastSeq || 0) + 1;
      rawCall("subscribe", { session: sid, from_seq: fromSeq }).catch(() => {});
    }
  }

  function openSocket() {
    if (closedByUser) return;
    ws = new WebSocket(wsUrl);

    ws.addEventListener("open", () => {
      const isReconnect = hasOpenedOnce;
      hasOpenedOnce = true;
      reconnectDelay = 300;
      setStatus(true, isReconnect);
      flushOutbox();
      if (isReconnect) {
        resubscribeAll();
      }
    });

    ws.addEventListener("message", (ev) => {
      let msg;
      try {
        msg = JSON.parse(ev.data);
      } catch (_) {
        return;
      }
      if (!msg || typeof msg !== "object") return;

      if (msg.type === "reply" && msg.id != null && pending.has(msg.id)) {
        const { resolve, reject } = pending.get(msg.id);
        pending.delete(msg.id);
        if (msg.ok) {
          resolve(msg.result);
        } else {
          reject(new Error(msg.error || "Request failed"));
        }
        return;
      }

      if (msg.type === "event" && msg.session && msg.record) {
        const sub = subscriptions.get(msg.session);
        if (sub && typeof msg.record.seq === "number") {
          sub.lastSeq = Math.max(sub.lastSeq, msg.record.seq);
        }
        if (typeof onEvent === "function") {
          onEvent(msg.session, msg.record);
        }
        return;
      }

      if (msg.type === "sessions" && Array.isArray(msg.sessions)) {
        if (typeof onSessions === "function") {
          onSessions(msg.sessions);
        }
        return;
      }

      if (msg.type === "activity" && msg.session) {
        if (typeof onActivity === "function") {
          onActivity(msg.session, msg.activity ?? null);
        }
        return;
      }

      if (msg.type === "backlog_changed") {
        if (typeof onBacklogChanged === "function") {
          onBacklogChanged(msg);
        }
        return;
      }

      if (msg.type === "harness_options" && msg.harness && Array.isArray(msg.options)) {
        if (typeof onHarnessOptions === "function") {
          onHarnessOptions(msg.harness, msg.options);
        }
        return;
      }

      if (msg.type === "deck") {
        try {
          if (onDeck) onDeck(msg);
        } catch (err) {
          console.error("Error handling a change on the deck", err);
        }
        return;
      }

      if (msg.type === "unsent") {
        if (onUnsent) onUnsent(msg.key, msg.text);
        return;
      }

      if (msg.type === "update_state") {
        if (onUpdateState) onUpdateState(msg);
        return;
      }

      if (msg.type === "closing") {
        closedByUser = true; // the next Bridge, if there is one, has another address
        if (onClosing) onClosing(msg.why);
        return;
      }

      if (msg.type === "went_on") {
        if (onWentOn) onWentOn();
        return;
      }

      if (msg.type === "harness_ready" && msg.harness && msg.ready) {
        if (onHarnessReady) onHarnessReady(msg.harness, msg.ready);
        return;
      }

      if (msg.type === "usage_changed") {
        if (typeof onUsageChanged === "function") {
          onUsageChanged();
        }
        return;
      }

      if (msg.type === "gap" && msg.session) {
        if (subscriptions.has(msg.session)) {
          subscriptions.set(msg.session, { lastSeq: 0 });
        }
        if (typeof onGap === "function") {
          onGap(msg.session);
        }
      }
    });

    ws.addEventListener("close", () => {
      setStatus(false);
      for (const [id, entry] of pending.entries()) {
        pending.delete(id);
        entry.reject(new Error("Connection closed"));
      }
      if (closedByUser) return;
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(() => {
        reconnectDelay = Math.min(reconnectDelay * 1.7, 3000);
        openSocket();
      }, reconnectDelay);
    });

    ws.addEventListener("error", () => {
      // Close event handles reconnect.
    });
  }

  openSocket();

  return {
    call,
    upload: uploadFile,
    getToken,
    setStatusListener(fn) {
      statusListener = fn;
      if (ws && ws.readyState === WebSocket.OPEN) {
        setStatus(true);
      }
    },
    setTrackedSeq(sessionId, seq) {
      if (subscriptions.has(sessionId)) {
        subscriptions.set(sessionId, { lastSeq: Math.max(0, Number(seq) || 0) });
      }
    },
    close() {
      closedByUser = true;
      clearTimeout(reconnectTimer);
      if (ws) ws.close();
    },
  };
}
