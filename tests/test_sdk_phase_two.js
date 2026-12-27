const assert = require("node:assert/strict");
const fs = require("node:fs");

class Element {
  constructor(tag = "div") {
    this.tagName = tag;
    this.children = [];
    this.dataset = {};
    this.handlers = {};
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
  }
  append(...elements) {
    for (const element of elements) {
      element.parent = this;
      this.children.push(element);
    }
  }
  replaceChildren(...elements) { this.children = []; this.append(...elements); }
  matches(selector) { return selector === ":popover-open" && !!this.open; }
  setAttribute(name, value) { this[name] = value; }
  getAttribute(name) { return this[name] ?? null; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  querySelectorAll(selector) {
    return this.children.flatMap((child) => [
      ...(selector.split(", ").includes(child.tagName) ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
}

const messages = new Element("main");
const chatUsageEl = new Element("div");
const messagesArea = new Element("div");
chatUsageEl.parentElement = messagesArea;
const calls = [];
const sendBtn = new Element("button");
const sendBtnLabel = { textContent: "" };
const steerBtn = new Element("button");
const abortBtn = new Element("button");
const abortBtnLabel = { textContent: "" };
const attachmentBtn = new Element("button");
let currentJob = null;
let apiResult = { status: "cancelled", abort_state: "confirmed" };
let reconciledJob = null;
let refreshedQueue = 0;
let listedChats = 0;
const context = {
  window: { bureauI18n: { language: "it", t: (key, parameters = {}) => ({
    "chat.send.label": "Invia",
    "chat.answer": "Rispondi",
    "chat.answer_aria": "Rispondi alla domanda",
    "chat.answer_title": "Invia la risposta alla domanda",
    "chat.queue": "Accoda",
    "chat.queue_aria": "Accoda messaggio",
    "chat.queue_title": "Accoda dopo il lavoro corrente",
    "chat.send": "Invia messaggio",
    "chat.message.placeholder": "Scrivi un messaggio...",
    "chat.answer_placeholder": "Rispondi alla domanda...",
    "job.abort": "Interrompi",
    "job.abort.confirmed": "Interrotto",
    "job.queue.queued": "In coda",
    "job.queue.paused": "In pausa",
    "job.queue.dispatching": "Consegna in corso",
    "job.queue.sent": "Inviato al runtime",
    "job.queue.completed": "Completato",
    "job.queue.cancelled": "Annullato",
    "job.queue.failed": "Fallito",
    "job.queue.uncertain": "Esito incerto",
    "job.queue.unknown": "Stato coda sconosciuto",
    "job.queue.remove": "Rimuovi dalla coda",
    "job.queue.resume": "Riprendi",
    "inspector.context.value": `Contesto ${parameters.current} / ${parameters.limit}`,
    "inspector.context.title": `Contesto corrente: ${parameters.current} di ${parameters.limit} token`,
  })[key] || key } },
  document: {
    createElement: (tag) => new Element(tag),
    querySelectorAll: () => [],
    getElementById: () => new Element(),
  },
  messagesEl: messages,
  chatUsageEl,
  sendBtn,
  sendBtnLabel,
  steerBtn,
  abortBtn,
  abortBtnLabel,
  abortSubmissions: new Set(),
  attachmentBtn,
  badgeStartBtn: new Element("button"),
  isInBureauDirectory: () => false,
  input: { disabled: false, placeholder: "", value: "" },
  currentChatJob: () => currentJob,
  isCurrentChatBusy: () => !!currentJob,
  currentChatId: "chat-1",
  pendingChatId: null,
  pendingChatProvider: "cli",
  chatProviders: new Map([["chat-1", "cli"]]),
  providerAvailability: { cli: true },
  providerSupports: (provider, capability) => ["cli", "copilot"].includes(provider) && ["abort", "steering"].includes(capability),
  renderInteractionChoices() {},
  chatCwdNames: new Map(),
  chatBranches: new Map(),
  chatBranchDirty: new Map(),
  chatUsages: new Map(),
  chatContexts: new Map(),
  formatChatUsage: () => null,
  chatQueues: new Map([["chat-1", [
    { id: "item-1", status: "queued", content: "primo" },
    { id: "item-2", status: "paused", content: "secondo" },
    { id: "item-3", status: "cancelled", content: "annullato" },
    { id: "item-4", status: "failed", content: "" },
    { id: "item-5", status: "completed", content: "già completato" },
  ]]]),
  activeJobs: new Map(),
  input: { value: "Indicazione" },
  attachedFiles: [],
  pendingPlan: false,
  busy: false,
  permissionModeSaving: false,
  newRequestId: () => "request-1",
  updateChatBusyState() {},
  autoResize() {},
  rememberJob() {},
  showNotice() {},
  addMessage: (text, role) => {
    const element = new Element();
    element.textContent = text;
    element.className = role;
    messages.append(element);
    return element;
  },
  findJobProgressElement: (job) => messages.children.find(
    (element) => element.dataset.jobControls === job.id,
  ),
  jsonRequest: async (url, method, body) => {
    calls.push({ url, method, body });
    return apiResult;
  },
  reconcileJob: async (job) => {
    reconciledJob = job;
    job.status = "cancelled";
  },
  loadChatQueue: async () => { refreshedQueue += 1; },
  loadChatList: () => { listedChats += 1; },
};

async function main() {
  const { createChatHistoryRenderer } = await import("../static/modules/chat-history.js");
  const { createChatBusyState } = await import("../static/modules/chat-busy.js");
  const { createJobProgressRenderer } = await import("../static/modules/job-progress.js");
  const { createChatStatus } = await import("../static/modules/chat-status.js");
  const { createJobGuidance } = await import("../static/modules/job-guidance.js");
  Object.assign(context, createChatStatus({
    ...context,
    getCurrentChatId: () => context.currentChatId,
    getPendingChatId: () => context.pendingChatId,
    renderInspector() {},
    loadChatQueue: (...args) => context.loadChatQueue(...args),
    loadChatList: (...args) => context.loadChatList(...args),
  }));
  Object.assign(context, createJobGuidance({
    ...context, state: context,
    updateChatBusyState: () => context.updateChatBusyState(),
    renderPendingSteerMessages: (...args) => context.renderPendingSteerMessages(...args),
  }));
  context.renderJobControls = createJobProgressRenderer({
    ...context,
    getCurrentChatId: () => context.currentChatId,
    getPendingChatId: () => context.pendingChatId,
    updateChatBusyState: () => context.updateChatBusyState(),
  }).renderJobControls;
  Object.assign(context, createChatBusyState({
    ...context,
    getCurrentChatId: () => context.currentChatId,
    getPendingChatProvider: () => context.pendingChatProvider,
    getProviderAvailability: () => context.providerAvailability,
    getPermissionModeSaving: () => context.permissionModeSaving,
    getPendingPlan: () => context.pendingPlan,
    getBusy: () => context.busy,
  }));
  context.renderPendingSteerMessages = createChatHistoryRenderer({
    ...context, getCurrentChatId: () => context.currentChatId,
  }).renderPendingSteerMessages;
  const css = fs.readFileSync("static/style.css", "utf8");
  const html = fs.readFileSync("static/index.html", "utf8");
  assert.match(html, /class="button-icon" aria-hidden="true"/);
  assert.match(css, /@media \(max-width: 700px\)[\s\S]*?\.input-bar \.button-label/);
  currentJob = { runner: "sdk", status: "running", abort_state: "none", interactions: [] };
  context.updateChatBusyState();
  assert.equal(sendBtn.dataset.mode, "queue");
  assert.equal(sendBtnLabel.textContent, "Accoda");
  assert.equal(sendBtn.getAttribute("aria-label"), "Accoda messaggio");
  assert.equal(steerBtn.hidden, false);
  currentJob.interactions.push({ status: "pending", payload: { allow_freeform: false } });
  context.updateChatBusyState();
  assert.equal(sendBtn.dataset.mode, "answer");
  assert.equal(sendBtnLabel.textContent, "Rispondi");
  assert.equal(context.input.disabled, true);
  assert.equal(steerBtn.hidden, true);
  assert.equal(attachmentBtn.disabled, true);
  currentJob.interactions[0].payload.allow_freeform = true;
  currentJob.interactions[0].payload.image_attachment_constraints = {
    allowed_mime_types: ["image/png"], max_bytes_per_image: 128, max_count: 2,
  };
  context.updateChatBusyState();
  assert.equal(attachmentBtn.disabled, false);
  currentJob = null;
  context.chatContexts.set("chat-1", { current_tokens: 4200, token_limit: 10000 });
  context.renderChatUsage();
  assert.equal(chatUsageEl.children[0].className, "chat-context");
  assert.match(chatUsageEl.children[0].textContent, /^Contesto /);
  assert.match(chatUsageEl.children[0].title, /4200 di 10\.000 token/);
  context.chatContexts.set("chat-1", { current_tokens: 12000, token_limit: 10000 });
  context.renderChatUsage();
  assert.equal(chatUsageEl.children.length, 0);

  // Contesto per categoria e limiti: letti dal provider che li dichiara.
  const future = Date.now() / 1000 + 3600;
  const statusCalls = [];
  const usageNotices = [];
  let usageResponse = {
    context: {
      current_tokens: 4200, token_limit: 10000,
      categories: [{ name: "Messages", tokens: 1200 }],
    },
    usage_limits: { updated_at: future - 3600, windows: [
      { id: "five_hour", used_percent: 41, resets_at: future },
      { id: "seven_day", used_percent: 12, resets_at: future },
      { id: "seven_day_opus", used_percent: 3, resets_at: future },
    ] },
  };
  const usageChat = { id: "chat-1" };
  const usageStatus = createChatStatus({
    ...context,
    chatContexts: new Map(),
    chatProviders: new Map([["chat-1", "limited"], ["chat-2", "cli"]]),
    providerSupports: (provider, capability) =>
      provider === "limited" && capability === "usage_limits",
    getCurrentChatId: () => usageChat.id,
    getPendingChatId: () => null,
    renderInspector() {},
    showNotice: (message) => usageNotices.push(message),
    jsonRequest: async (url) => {
      statusCalls.push(url);
      if (usageResponse instanceof Error) throw usageResponse;
      return usageResponse;
    },
  });
  await usageStatus.loadUsageStatus("chat-2");
  assert.deepEqual(statusCalls, []);
  await usageStatus.loadUsageStatus("chat-1");
  assert.deepEqual(statusCalls, ["/api/chats/chat-1/usage-status"]);
  assert.deepEqual(
    chatUsageEl.children.map((element) => [element.tagName, element.className]),
    [["button", "chat-context"], ["button", "chat-limits"]],
  );
  assert.match(chatUsageEl.children[1].textContent, /five_hour 41\s?% · .*seven_day 12\s?%$/);
  assert.equal(messagesArea.children.length, 2);
  assert.equal(messagesArea.children[0].children[0].children[0].textContent, "Messages: ");
  assert.equal(messagesArea.children[1].children.length, 4);
  // Un nuovo rendering identico conserva i pulsanti, e quindi il focus.
  const limitsButton = chatUsageEl.children[1];
  usageStatus.renderChatUsage();
  assert.equal(chatUsageEl.children[1], limitsButton);
  // Le finestre già azzerate non descrivono più il consumo.
  usageResponse = { context: null, usage_limits: { updated_at: 1, windows: [
    { id: "five_hour", used_percent: 90, resets_at: 2 },
  ] } };
  await usageStatus.loadUsageStatus("chat-1");
  assert.deepEqual(chatUsageEl.children.map((element) => element.className), ["chat-context"]);
  usageResponse = new Error("non raggiungibile");
  await usageStatus.loadUsageStatus("chat-1");
  assert.deepEqual(usageNotices, ["usage.status.loadFailed"]);
  // Una chat appena creata mostra la directory ereditata prima del primo messaggio.
  context.currentChatId = null;
  context.pendingChatId = "chat-2";
  context.chatCwdNames.set("chat-2", "bureau");
  context.renderChatUsage();
  assert.deepEqual(
    chatUsageEl.children.map((element) => [element.className, element.textContent]),
    [["chat-cwd-name", "bureau"]],
  );
  context.currentChatId = "chat-1";
  context.pendingChatId = null;

  context.renderChatQueue("chat-1");
  const panel = messages.children[0];
  assert.equal(panel.hidden, false);
  assert.match(panel.children[0].children[0].textContent, /In coda: primo/);
  assert.deepEqual(
    panel.children.map((row) => row.querySelectorAll("button").map((button) => button.textContent)),
    [["Rimuovi dalla coda"], ["Rimuovi dalla coda", "Riprendi"]],
  );
  context.chatQueues.set("chat-1", [
    { id: "item-3", status: "cancelled", content: "annullato" },
    { id: "item-4", status: "failed", content: "" },
    { id: "item-5", status: "completed", content: "già completato" },
  ]);
  context.renderChatQueue("chat-1");
  assert.equal(panel.hidden, true);
  context.chatQueues.set("chat-1", [
    { id: "item-1", status: "queued", content: "primo" },
    { id: "item-2", status: "paused", content: "secondo" },
    { id: "item-3", status: "cancelled", content: "annullato" },
    { id: "item-4", status: "failed", content: "" },
    { id: "item-5", status: "completed", content: "già completato" },
  ]);
  context.renderChatQueue("chat-1");
  await panel.children[0].querySelectorAll("button")[0].handlers.click();
  assert.equal(calls[0].url, "/api/chats/chat-1/queue/item-1/cancel");
  await panel.children[1].querySelectorAll("button")[1].handlers.click();
  assert.equal(calls[1].url, "/api/chats/chat-1/queue/item-2/resume");
  assert.equal(refreshedQueue, 2);
  assert.equal(listedChats, 1);

  const job = { id: "job-1", chat_id: "chat-1", runner: "sdk", abort_state: "none" };
  context.currentChatId = null;
  context.pendingChatId = "chat-1";
  context.renderJobControls(job);
  assert.equal(abortBtn.hidden, false);
  assert.equal(abortBtnLabel.textContent, "Interrompi");
  await abortBtn.onclick();
  assert.equal(calls.at(-1).url, "/api/chat/jobs/job-1/abort");
  assert.equal(job.status, "cancelled");
  assert.equal(job.abort_state, "confirmed");
  assert.equal(reconciledJob, job);
  context.currentChatId = "chat-1";
  context.pendingChatId = null;
  context.renderJobControls(job);
  assert.equal(abortBtnLabel.textContent, "Interrotto");

  const guidanceJob = { id: "job-2", chat_id: "chat-1", interactions: [] };
  context.activeJobs.set(guidanceJob.id, guidanceJob);
  apiResult = { status: "sent", id: "request-1", message_id: "sdk-1" };
  await context.submitGuidance(guidanceJob, "steer");
  assert.equal(calls.at(-1).url, "/api/chat/jobs/job-2/steer");
  assert.equal(calls.at(-1).body.request_id, "request-1");
  assert.equal(context.input.value, "");
  const sentMessage = messages.children.at(-1);
  assert.equal(sentMessage.className, "user");
  assert.equal(sentMessage.textContent, "Indicazione");
  assert.equal(sentMessage.dataset.messageId, "sdk-1");
  context.input.value = "Indicazione";
  apiResult.status = "observed";
  const countAfterSend = messages.children.length;
  await context.submitGuidance(guidanceJob, "steer");
  assert.equal(messages.children.length, countAfterSend);
  assert.equal(context.input.value, "");

  context.input.value = "Nuova chat";
  context.currentChatId = null;
  context.pendingChatId = "chat-1";
  apiResult = { status: "sent", id: "request-2", message_id: "sdk-2" };
  await context.submitGuidance(guidanceJob, "steer");
  assert.equal(messages.children.at(-1).textContent, "Nuova chat");
  context.currentChatId = "chat-2";
  context.pendingChatId = null;
  context.input.value = "Altra chat";
  apiResult = { status: "sent", id: "request-3", message_id: "sdk-3" };
  const countAfterPending = messages.children.length;
  await context.submitGuidance(guidanceJob, "steer");
  assert.equal(messages.children.length, countAfterPending);
  context.currentChatId = "chat-1";
  context.input.value = "Non confermato";
  apiResult = { status: "sending", id: "request-2" };
  await context.submitGuidance(guidanceJob, "steer");
  assert.equal(messages.children.length, countAfterPending);
  assert.equal(context.input.value, "Non confermato");

  context.input.value = "/cwd";
  const callCount = calls.length;
  await context.submitGuidance(guidanceJob, "queue");
  assert.equal(calls.length, callCount);
  console.log("SDK fase 2: coda, ripresa, abort e steering UI");
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
