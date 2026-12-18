const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const handlers = {};
let skipWaitingCalls = 0;
let claimCalls = 0;
const fetched = [];
const openedWindows = [];
const focusedClients = [];
const notifications = [];
const errors = [];
const response = { status: 200, ok: true };
const serviceWorkerClient = {
  url: "https://bureau.example:7891/",
  focus: async () => { focusedClients.push(true); },
  postMessage: (message) => { focusedClients.push(message); },
};
let matchedClients = [serviceWorkerClient];
const context = vm.createContext({
  URL,
  self: {
    addEventListener: (type, handler) => { handlers[type] = handler; },
    skipWaiting: async () => { skipWaitingCalls += 1; },
    clients: { claim: async () => { claimCalls += 1; } },
    registration: {
      scope: "https://bureau.example:7891/",
      showNotification: async (...args) => { notifications.push(args); },
    },
  },
  console: { error: (...args) => errors.push(args) },
  fetch: async (request, options) => {
    fetched.push(options ? { request, options } : request);
    return response;
  },
});
context.self.clients.matchAll = async () => matchedClients;
context.self.clients.openWindow = async (url) => { openedWindows.push(url); };
const source = fs.readFileSync(
  path.join(__dirname, "../static/service-worker.js"),
  "utf8",
);
vm.runInContext(source, context);

async function main() {
  assert.deepEqual(
    Object.keys(handlers).sort(),
    ["activate", "fetch", "install", "notificationclick", "push", "pushsubscriptionchange"],
  );
  let lifecyclePromise;
  handlers.install({ waitUntil: (promise) => { lifecyclePromise = promise; } });
  await lifecyclePromise;
  assert.equal(skipWaitingCalls, 1);

  handlers.activate({ waitUntil: (promise) => { lifecyclePromise = promise; } });
  await lifecyclePromise;
  assert.equal(claimCalls, 1);

  const request = { url: "https://bureau.example:7891/api/chats" };
  let fetchPromise;
  handlers.fetch({
    request,
    respondWith: (promise) => { fetchPromise = promise; },
  });
  assert.equal(await fetchPromise, response);
  assert.deepEqual(fetched, [request]);
  assert.doesNotMatch(source, /\bcaches\./);

  let pushPromise;
  handlers.push({
    data: { json: () => ({
      type: "question", chat_id: "chat-123", event_id: "question-1",
      title: "bureau · Revisione push", body: "Domanda: Quale file devo modificare?",
    }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications[0][0], "bureau · Revisione push");
  assert.equal(notifications[0][1].body, "Domanda: Quale file devo modificare?");
  assert.equal(notifications[0][1].data.chatId, "chat-123");
  assert.equal(notifications[0][1].tag, "bureau-push-question-question-1");

  handlers.push({
    data: { json: () => ({
      type: "done", chat_id: "chat-123", event_id: "job-1",
      title: "bureau · Revisione push", body: "Ho applicato le modifiche.",
    }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications[1][0], "bureau · Revisione push");
  assert.equal(notifications[1][1].body, "Ho applicato le modifiche.");
  assert.equal(notifications[1][1].data.chatId, "chat-123");

  handlers.push({
    data: { json: () => ({
      type: "error", chat_id: "chat-123", event_id: "job-2",
      title: "bureau · Revisione push", body: "Errore: Connessione interrotta",
    }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications[2][0], "bureau · Revisione push");
  assert.equal(notifications[2][1].body, "Errore: Connessione interrotta");

  handlers.push({
    data: { json: () => ({
      type: "cancelled", chat_id: "chat-123", event_id: "job-3",
      title: "bureau · Revisione push", body: "Turno interrotto. Tocca per aprire la chat.",
    }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications[3][0], "bureau · Revisione push");
  assert.equal(notifications[3][1].body, "Turno interrotto. Tocca per aprire la chat.");

  handlers.push({
    data: { json: () => ({
      type: "done", chat_id: "chat-123", event_id: "old-job",
      title: "bureau · Revisione push", preview: "Risultato precedente",
    }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications[4][0], "bureau · Revisione push");
  assert.equal(notifications[4][1].body, "Risultato precedente");

  handlers.push({
    data: { json: () => ({
      type: "test", event_id: "test-1", title: "Bureau",
      body: "Notifica push di prova.",
    }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications[5][0], "Bureau");
  assert.equal(notifications[5][1].body, "Notifica push di prova.");
  assert.equal(notifications[5][1].data.chatId, null);

  handlers.push({
    data: { json: () => ({ type: "unknown", event_id: "invalid" }) },
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(notifications.length, 6);
  assert.equal(errors.length, 1);

  const newSubscription = {
    toJSON: () => ({ endpoint: "https://fcm.googleapis.com/fcm/send/new", keys: {} }),
  };
  handlers.pushsubscriptionchange({
    oldSubscription: { endpoint: "https://fcm.googleapis.com/fcm/send/old" },
    newSubscription,
    waitUntil: (promise) => { pushPromise = promise; },
  });
  await pushPromise;
  assert.equal(fetched[1].request, "/api/push/subscriptions");
  assert.equal(fetched[1].options.headers["X-Bureau-Request"], "1");
  assert.deepEqual(JSON.parse(fetched[1].options.body), {
    subscription: newSubscription.toJSON(),
    previous_endpoint: "https://fcm.googleapis.com/fcm/send/old",
  });

  let clickPromise;
  handlers.notificationclick({
    notification: {
      data: { chatId: "chat-123" },
      close() {},
    },
    waitUntil: (promise) => { clickPromise = promise; },
  });
  await clickPromise;
  assert.equal(focusedClients[0], true);
  assert.deepEqual(JSON.parse(JSON.stringify(focusedClients[1])), {
    type: "open-chat",
    chatId: "chat-123",
  });
  assert.deepEqual(openedWindows, []);

  matchedClients = [];
  handlers.notificationclick({
    notification: {
      data: { chatId: "chat-456" },
      close() {},
    },
    waitUntil: (promise) => { clickPromise = promise; },
  });
  await clickPromise;
  assert.deepEqual(openedWindows, ["https://bureau.example:7891/?chat=chat-456"]);

  handlers.notificationclick({
    notification: { data: {}, close() {} },
    waitUntil: (promise) => { clickPromise = promise; },
  });
  await clickPromise;
  assert.equal(openedWindows[1], "https://bureau.example:7891/");

  console.log("Service worker: push, rinnovo iscrizione e apertura chat");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
