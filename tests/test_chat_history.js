const assert = require("node:assert/strict");

async function main() {
const { createJobActivityElement, showActivity, toolActivityName } = await import("../static/modules/tool-activity.js");
const { createMessageRenderer } = await import("../static/modules/message-renderer.js");
const { createChatHistoryRenderer } = await import("../static/modules/chat-history.js");
const rendered = [];
class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this.textContent = "";
    this.innerHTML = "";
    this.open = false;
    this.classList = {
      contains: (name) => this.className.split(" ").includes(name),
      add: (name) => { this.className += ` ${name}`; },
    };
  }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  querySelector(selector) {
    return this.children.find((child) => selector.startsWith(".")
      ? child.className === selector.slice(1) : child.tagName === selector);
  }
  setAttribute() {}
}
const messagesEl = {
  get children() { return rendered; },
  scrollHeight: 0,
  replaceChildren() { rendered.length = 0; },
  appendChild(element) { rendered.push(element); },
};
const context = {
  window: { bureauI18n: { t: (key, parameters = {}) => {
    if (key === "chat.activity.tools") {
      return `${parameters.count} ${parameters.count === 1 ? "strumento" : "strumenti"}`;
    }
    if (key === "chat.activity.summary") return `Attività${parameters.details}`;
    if (key === "chat.thought") return "Thought";
    return key;
  } } },
  currentChatId: "chat-1",
  chatHistoricalTools: new Map(),
  activeJobs: new Map(),
  transientClaudeUsage: new Map(),
  messagesEl,
  document: { createElement: (tagName) => new Element(tagName) },
  renderChatQueue() {},
  formatChatUsage: () => "",
  formatMessageTime: () => "",
  displayUserMessage: (text) => text,
  renderMarkdown: (text) => text.replace(
    "**formatted thought**", "<strong>formatted thought</strong>",
  ),
  addMessage: (text, role, model, timestamp, usage, attachments, autoModel, eventId, rewindChatId,
    statusTitle) => {
    const element = {
      dataset: {},
      classList: { add() {} },
      message: {
        text, role, className: role, model, timestamp, usage, attachments, autoModel,
        eventId, rewindChatId,
        statusTitle,
      },
    };
    rendered.push(element);
    return element;
  },
  attachPlanActions() {},
};
context.toolActivityName = toolActivityName;
context.showActivity = (container, event) => showActivity(container, event, context.document);
context.createJobActivityElement = () => createJobActivityElement(context.document);
Object.assign(context, createChatHistoryRenderer({
  ...context, getCurrentChatId: () => context.currentChatId, renderInspector() {},
}));
const addThoughtMessage = createMessageRenderer(context).addMessage;

context.renderChatMessages([
  { role: "user", content: "Richiesta", event_id: "event-1", message_id: "sdk-1" },
  { role: "user", content: "Senza punto", event_id: "event-2" },
  { role: "thought", content: "I inspected the attached file." },
  { role: "thought", content: "A **formatted thought**." },
  { role: "bot", content: "Primo messaggio" },
  { role: "bot", content: "Risposta finale" },
  { role: "status", status_title: "Task complete", content: "Riepilogo completamento" },
  { role: "status", status_title: "Informazione Copilot", content: "Informazione" },
  { role: "status", status_title: "Avviso Copilot", content: "Avviso" },
  { role: "status", status_title: "Errore Copilot", content: "Errore di prova" },
  { role: "status", status_title: "Operation aborted by user", status_level: "error",
    content: "Domanda interrotta" },
], false, new Set(["event-1"]));
assert.deepEqual(rendered.map((entry) => entry.message.text),
  [
    "Richiesta", "Senza punto",
    "I inspected the attached file.\n\nA **formatted thought**.",
    "Primo messaggio", "Risposta finale",
    "Riepilogo completamento", "Informazione", "Avviso", "Errore di prova",
    "Domanda interrotta",
  ]);
assert.equal(rendered[0].message.eventId, "event-1");
assert.equal(rendered[0].dataset.messageId, "sdk-1");
assert.equal(rendered[0].message.rewindChatId, "chat-1");
assert.equal(rendered[1].message.eventId, "event-2");
assert.equal(rendered[1].message.rewindChatId, null);
assert.equal(rendered[2].message.className, "bot thought");
for (const [index, title] of [
  [5, "Task complete"],
  [6, "Informazione Copilot"],
  [7, "Avviso Copilot"],
  [8, "Errore Copilot"],
]) {
  assert.equal(rendered[index].message.role, "bot status");
  assert.equal(rendered[index].message.statusTitle, title);
}
assert.equal(rendered[9].message.role, "bot status status-error");
assert.equal(rendered[9].message.statusTitle, "Operation aborted by user");
context.renderChatMessages([
  { role: "status", status_title: "Asked user", status_level: "question",
    content: "Possiamo aggiungere una modalità ibrida?" },
  { role: "status", status_title: "Risposta", status_level: "response",
    content: "non ho capito che link ti serve." },
  { role: "status", status_title: "Asked user", status_level: "question",
    content: "Mi serve il link della sezione." },
  { role: "status", status_title: "Errore risposta utente", status_level: "error",
    content: "The user was unable to respond due to an error" },
]);
assert.deepEqual(rendered.map((entry) => entry.message.className), [
  "bot status status-question", "user status status-response",
  "bot status status-question", "bot status status-error",
]);
assert.deepEqual(rendered.map((entry) => entry.message.statusTitle), [
  "Asked user", "Risposta", "Asked user", "Errore risposta utente",
]);
assert.equal(rendered[1].message.text, "non ho capito che link ti serve.");
assert.equal(rendered[3].message.text, "The user was unable to respond due to an error");

const activeJob = {
  chat_id: "chat-1",
  visibleSteers: [{ message_id: "steer-1", text: "Indicazione immediata" }],
};
context.activeJobs.set("job-1", activeJob);
context.renderChatMessages([{ role: "user", content: "Richiesta" }]);
assert.equal(rendered[1].message.text, "Indicazione immediata");
assert.equal(rendered[1].dataset.pendingSteer, "true");
context.renderChatMessages([
  { role: "user", content: "Richiesta" },
  { role: "user", content: "Indicazione immediata", message_id: "steer-1" },
]);
assert.equal(rendered.length, 2);
assert.equal(activeJob.visibleSteers.length, 0);
context.activeJobs.clear();

context.renderChatMessages([
  { role: "user", content: "Disegna un logo" },
  ...Array.from({ length: 4 }, () => ({
    role: "tool",
    data: {
      toolName: "web_fetch", toolTitle: "Fetching web content",
      arguments: { url: "https://example.com/logo.svg" },
    },
  })),
  { role: "thought", content: "Controllo le icone" },
  { role: "tool", data: { toolName: "view", arguments: { path: "logo.png" } } },
  { role: "bot", content: "Logo pronto" },
]);
assert.equal(rendered.length, 5);
const activity = rendered[1];
assert.equal(activity.className, "activity-log");
assert.equal(activity.open, false);
assert.equal(activity.hidden, false);
assert.equal(activity.querySelector("summary").textContent, "Attività · 4 strumenti");
assert.equal(activity.querySelector(".activity-content").children.length, 4);
assert.equal(
  activity.querySelector(".activity-content").children[0].textContent,
  "web fetch: Fetching web content",
);
assert.equal(rendered[2].message.role, "bot thought");
assert.equal(rendered[3].querySelector("summary").textContent, "Attività · 1 strumento");
assert.equal(rendered[4].message.text, "Logo pronto");

context.renderChatMessages([{
  role: "image", content: "![Logo](/api/chats/chat-1/images/web-fetch-hash.svg)",
  image_url: "/api/chats/chat-1/images/web-fetch-hash.svg",
}]);
assert.equal(rendered[0].message.role, "bot fetch-image");
assert.equal(rendered[0].dataset.fetchImage, "/api/chats/chat-1/images/web-fetch-hash.svg");

rendered.length = 0;
const thoughtMessage = addThoughtMessage("I reviewed the attachment.", "bot thought");
const disclosure = thoughtMessage.children[0];
assert.equal(disclosure.tagName, "details");
assert.equal(disclosure.open, false);
assert.equal(disclosure.children[0].textContent, "Thought");
assert.equal(disclosure.children[1].innerHTML, "I reviewed the attachment.");
const formattedThought = addThoughtMessage(
  "A **formatted thought**.", "bot thought",
).children[0].children[1];
assert.equal(formattedThought.innerHTML, "A <strong>formatted thought</strong>.");
const abortedMessage = addThoughtMessage(
  "Domanda interrotta", "bot status status-error", null, null, null, [], false,
  null, null, "Operation aborted by user",
);
assert.equal(abortedMessage.children[0].textContent, "Operation aborted by user");
assert.equal(abortedMessage.children[1].innerHTML, "Domanda interrotta");
const questionMessage = addThoughtMessage(
  "A **formatted thought**.", "bot status status-question",
  null, null, null, [], false, null, null, "Asked user",
);
assert.equal(questionMessage.children[0].textContent, "Asked user");
assert.equal(questionMessage.children[1].innerHTML, "A <strong>formatted thought</strong>.");
assert.equal(questionMessage.children.some((child) => child.tagName === "details"), false);

context.transientClaudeUsage.set("chat-1", {
  messages: new Map([["live-message", { cost_usd: 0.125, cached_percent: 80 }]]),
});
context.renderChatMessages([{
  role: "bot", content: "Risposta live", event_id: "live-message",
}]);
assert.deepEqual(rendered[0].message.usage, {
  cost_usd: 0.125, cached_percent: 80,
});
console.log("Cronologia chat: tutti i messaggi nativi vengono renderizzati");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
