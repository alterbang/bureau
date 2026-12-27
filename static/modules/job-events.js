export function createJobEventCursor() {
  let generation = null;
  let sequence = 0;
  return (event, { allowCurrent = false } = {}) => {
    const [nextGeneration, rawSequence] = (event.lastEventId || "").split(":");
    const nextSequence = Number(rawSequence);
    if (!nextGeneration || !Number.isSafeInteger(nextSequence) || nextSequence < 0) {
      return true;
    }
    if (nextGeneration === generation
      && (nextSequence < sequence || (nextSequence === sequence && !allowCurrent))) {
      return false;
    }
    if (nextGeneration !== generation) {
      generation = nextGeneration;
      sequence = 0;
    }
    sequence = nextSequence;
    return true;
  };
}

export function createJobConnectionStatus({
  window, navigator, fetch, showNotice, getNotice, hasPendingJobs, now = Date.now,
  isServiceRestarting = () => false,
}) {
  let lastAuthCheck = 0;
  let generation = 0;
  let connectionNotice = null;
  function clearNotice() {
    if (connectionNotice && getNotice() === connectionNotice) showNotice("");
    connectionNotice = null;
  }
  function onOpen() {
    generation += 1;
    clearNotice();
  }
  function showPendingJobNotice() {
    if (!hasPendingJobs()) return;
    connectionNotice = window.bureauI18n.t("job.connection.suspended");
    showNotice(connectionNotice);
  }
  function onError() {
    if (isServiceRestarting()) return;
    showPendingJobNotice();
    if (!navigator.onLine || now() - lastAuthCheck < 5000) return;
    lastAuthCheck = now();
    const requestGeneration = generation;
    fetch("/api/chats", { headers: { "X-Bureau-Request": "1" } })
      .then((response) => {
        if (response.status === 401) window.location.href = "/login.html";
        else if (!response.ok && generation === requestGeneration) showPendingJobNotice();
      })
      .catch(() => {
        if (generation === requestGeneration) showPendingJobNotice();
      });
  }
  return { onOpen, onError, clearNotice };
}

export function openJobEventStream({
  onSnapshot,
  onJob,
  onChats = () => {},
  onSuggestion = () => {},
  onResync,
  onOpen = () => {},
  onError = () => {},
  onRecover = () => {},
  EventSourceClass = globalThis.EventSource,
  setTimer = globalThis.setTimeout,
  clearTimer = globalThis.clearTimeout,
}) {
  if (typeof EventSourceClass !== "function") {
    throw new Error("EventSource is unavailable");
  }
  let stream;
  let timer = null;
  let attempts = 0;
  let connected = false;
  let closed = false;
  let reconnecting = false;
  function scheduleRecovery() {
    if (closed || connected || timer !== null) return;
    const delay = attempts < 5 ? 5000 : 30000;
    timer = setTimer(() => {
      timer = null;
      if (closed || connected) return;
      attempts = Math.min(attempts + 1, 5);
      void onRecover();
      stream.close();
      connect();
      scheduleRecovery();
    }, delay);
  }
  function connect() {
    stream = new EventSourceClass("/api/chat/events", { withCredentials: true });
    const source = stream;
    source.addEventListener("snapshot", (event) => {
      if (source === stream && !closed) onSnapshot(JSON.parse(event.data), event);
    });
    source.addEventListener("job", (event) => {
      if (source === stream && !closed) onJob(JSON.parse(event.data), event);
    });
    source.addEventListener("chats", (event) => {
      if (source === stream && !closed) onChats(JSON.parse(event.data), event);
    });
    source.addEventListener("suggestion", (event) => {
      if (source === stream && !closed) onSuggestion(JSON.parse(event.data), event);
    });
    source.addEventListener("resync", () => {
      if (source === stream && !closed) onResync();
    });
    source.addEventListener("open", () => {
      if (source !== stream || closed) return;
      connected = true;
      attempts = 0;
      if (timer !== null) clearTimer(timer);
      timer = null;
      onOpen();
      if (reconnecting) void onRecover();
      reconnecting = false;
    });
    source.addEventListener("error", () => {
      if (source !== stream || closed) return;
      connected = false;
      reconnecting = true;
      onError();
      scheduleRecovery();
    });
  }
  connect();
  return {
    isConnected() {
      return connected;
    },
    recover() {
      if (closed) return;
      void onRecover();
      connected = false;
      reconnecting = true;
      attempts = 0;
      if (timer !== null) clearTimer(timer);
      timer = null;
      stream.close();
      connect();
      scheduleRecovery();
    },
    close() {
      closed = true;
      if (timer !== null) clearTimer(timer);
      stream.close();
    },
  };
}
