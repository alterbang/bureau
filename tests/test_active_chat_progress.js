const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

async function main() {
const { renderJobImages: renderJobImagesModule } = await import("../static/modules/job-images.js");
const { createJobActivityElement, showActivityName } = await import("../static/modules/tool-activity.js");
const { createMessageRenderer } = await import("../static/modules/message-renderer.js");
const { getCurrentChatJob } = await import("../static/modules/chat-busy.js");
const { createJobInteractions } = await import("../static/modules/job-interactions.js");
const { createJobProgressRenderer } = await import("../static/modules/job-progress.js");
const { createJobState } = await import("../static/modules/job-state.js");

class Element {
  constructor(className = "") {
    this.className = className;
    this.children = [];
    this.dataset = {};
    this.attributes = {};
    this.textContent = "";
    this.textContentUpdates = 0;
    this.replaceChildrenCalls = 0;
    this.hidden = false;
    this.open = false;
    this.classList = {
      contains: (name) => this.className.split(" ").includes(name),
      add: (name) => {
        if (!this.classList.contains(name)) this.className += ` ${name}`;
      },
      remove: (name) => {
        this.className = this.className.split(" ").filter((item) => item !== name).join(" ");
      },
    };
  }
  get textContent() { return this._textContent || ""; }
  set textContent(value) {
    this._textContent = String(value);
    this.textContentUpdates += 1;
  }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.append(child); return child; }
  insertBefore(element, reference) {
    const existing = this.children.indexOf(element);
    if (existing >= 0) this.children.splice(existing, 1);
    const index = reference ? this.children.indexOf(reference) : -1;
    this.children.splice(index < 0 ? this.children.length : index, 0, element);
  }
  replaceChildren(...children) {
    this.replaceChildrenCalls += 1;
    this.children = children;
  }
  closest() { return this.disclosure || null; }
  addEventListener() {}
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  querySelector(selector) {
    const match = selector.match(/^\[data-job-(pending|activity)="(.+)"\]$/);
    if (match) {
      const key = `job${match[1][0].toUpperCase()}${match[1].slice(1)}`;
      return this.children.find((child) => child.dataset[key] === match[2]) || null;
    }
    if (selector === "summary") {
      return this.children.find((child) => child.tagName === "summary") || null;
    }
    if (selector.startsWith(".")) {
      return this.children.find((child) => child.className === selector.slice(1)) || null;
    }
    if (selector === ".thinking-label") {
      return this.children.find((child) => child.className === "thinking-label") || null;
    }
    if (selector === ".thinking-dots") {
      return this.children.find((child) => child.className === "thinking-dots") || null;
    }
    if (selector === ".pending-content") {
      return this.children.find((child) => child.className === "pending-content") || null;
    }
    return null;
  }
  querySelectorAll(selector) {
    const className = selector.startsWith(".") ? selector.slice(1) : "";
    const matches = [];
    const visit = (parent) => {
      for (const child of parent.children) {
        if (className && child.className === className) matches.push(child);
        visit(child);
      }
    };
    visit(this);
    return matches;
  }
  remove() {
    const parentIndex = messagesEl.children.indexOf(this);
    if (parentIndex >= 0) messagesEl.children.splice(parentIndex, 1);
  }
}

const messagesEl = new Element();
const context = {
  window: { bureauI18n: { t: (key, parameters = {}) => {
    if (key === "chat.activity.tools") {
      return `${parameters.count} ${parameters.count === 1 ? "strumento" : "strumenti"}`;
    }
    if (key === "chat.activity.summary") return `Attività${parameters.details}`;
    if (key === "chat.thought") return "Thought";
    if (key === "chat.thinkingPhrases") return "phrase zéro|phrase un|phrase deux|phrase trois";
    return key;
  } } },
  abortBtn: new Element(),
  abortBtnLabel: new Element(),
  abortSubmissions: new Set(),
  activeJobs: new Map(),
  terminalJobResults: new Map(),
  staleChats: new Set(),
  getCurrentChatJob,
  createJobInteractions,
  interactionSubmissions: new Set(),
  input: { value: "" },
  autoResize() {},
  fetch: async () => { throw new Error("richiesta inattesa"); },
  readApiResponse: async () => ({}),
  currentChatId: "chat-a",
  chatContexts: new Map(),
  interactionChoicesEl: new Element(),
  pendingChatId: null,
  document: { createElement: (tagName) => {
    const element = new Element();
    element.tagName = tagName;
    return element;
  } },
  messagesEl,
  renderJobImagesModule,
  sessionStorage: {
    values: new Map(),
    setItem(key, value) { this.values.set(key, value); },
    removeItem(key) { this.values.delete(key); },
  },
  updateChatBusyState() {},
  providerSupports: (provider, capability) => (provider === "copilot" && capability === "abort")
    || (provider === "claude" && capability === "background_tasks"),
  renderChatUsage() {},
  renderMarkdown: (text) => text.replace(
    "**formatted thought**", "<strong>formatted thought</strong>",
  ),
  addMessage: (_text, className) => {
    const pending = new Element(`msg ${className} thinking`);
    const dots = new Element("thinking-dots");
    dots.append(new Element("dot"), new Element("dot"), new Element("dot"));
    const content = new Element("pending-content");
    content.hidden = true;
    pending.append(new Element("thinking-label"), content, dots);
    messagesEl.append(pending);
    return pending;
  },
};
const messageRenderer = createMessageRenderer(context);
context.setThinkingMessage = messageRenderer.setThinkingMessage;
context.restoreThinkingState = messageRenderer.restoreThinkingState;
context.showActivityName = (container, name) => showActivityName(container, name, context.document);
context.createJobActivityElement = () => createJobActivityElement(context.document);
context.currentChatJob = () => getCurrentChatJob(
  context.activeJobs, context.currentChatId || context.pendingChatId,
);
Object.assign(context, createJobProgressRenderer({
  ...context,
  getCurrentChatId: () => context.currentChatId,
  getPendingChatId: () => context.pendingChatId,
  getModelCatalogMetadata: () => ({}),
  rememberJob: (job) => context.rememberJob(job),
  renderJobInteractions: (job) => context.renderJobInteractions(job),
}));
Object.assign(context, createJobInteractions({
  ...context, setBusy: (value) => { context.busy = value; },
}));
Object.assign(context, createJobState({
  ...context,
  getCurrentChatId: () => context.currentChatId,
  getPendingChatId: () => context.pendingChatId,
  reconcileJob: (job) => context.reconcileJob(job),
  waitForJob: (job) => context.waitForJob(job),
  loadChatList: (...args) => context.loadChatList(...args),
  showNotice: (...args) => context.showNotice(...args),
}));

const job = {
  id: "job-a",
  chat_id: "chat-a",
  progress: { content: "", tools: ["read", "grep"], thoughts: [] },
  thinkingIndex: 3,
  thinkingUpdatedAt: 1234,
};
context.activeJobs.set(job.id, job);
context.renderJobProgress(job);
let pending = messagesEl.querySelector('[data-job-pending="job-a"]');
let activity = messagesEl.querySelector('[data-job-activity="job-a"]');
assert.equal(pending.querySelector(".thinking-label").textContent, "phrase trois");
assert.equal(pending.classList.contains("thinking"), true);
assert.equal(pending.querySelector(".thinking-dots").children.length, 3);
assert.equal(activity.tagName, "details");
assert.equal(activity.open, false);
assert.equal(activity.hidden, false);
assert.equal(activity.querySelector("summary").textContent, "Attività · 2 strumenti");
assert.deepEqual(activity.querySelector(".activity-content").children.map((entry) => entry.textContent),
  ["read", "grep"]);

pending.dataset.thinkingIndex = "2";
pending.dataset.thinkingUpdatedAt = "5678";
context.storeVisibleJobState();
assert.equal(job.thinkingIndex, 2);
assert.equal(job.thinkingUpdatedAt, 5678);

job.progress.content = "Analizzo gli allegati <file>.";
job.progress.thoughts = [
  { id: "reason-1", content: "I am inspecting the attachment." },
  { id: "reason-2", content: "A **formatted thought**." },
];
activity.open = true;
activity.querySelector(".activity-content").isConnected = true;
activity.querySelector(".activity-content").disclosure = activity;
messagesEl.scrollTop = 42;
messagesEl.scrollHeight = 1000;
context.renderJobProgress(job);
assert.equal(messagesEl.scrollTop, 42);
assert.equal(activity.open, true);
assert.equal(activity.querySelector("summary").textContent,
  "Attività · 2 strumenti");
assert.deepEqual(activity.querySelector(".activity-content").children.map((entry) => entry.textContent),
  ["read", "grep"]);
assert.equal(pending.querySelector(".pending-content").textContent, "Analizzo gli allegati <file>.");
assert.equal(pending.classList.contains("pending"), true);
assert.equal(pending.classList.contains("thinking"), false);
assert.equal(pending.attributes.role, undefined);
assert.equal(pending.querySelector(".pending-content").hidden, false);
assert.equal(pending.querySelector(".thinking-dots").hidden, false);
assert.equal(pending.querySelector(".thinking-label").hidden, true);
const styles = fs.readFileSync(path.join(__dirname, "../static/style.css"), "utf8");
assert.match(styles, /\.msg\[hidden\],\s*\.pending-content\[hidden\],\s*\.thinking-dots\[hidden\]\s*\{\s*display:\s*none;/);
let thought = messagesEl.children.find((element) =>
  element.dataset.jobThought === "job-a");
assert.equal(thought.tagName, "details");
assert.equal(thought.open, false);
assert.equal(thought.querySelector("summary").textContent, "Thought");
assert.equal(
  thought.querySelector(".thought-content").innerHTML,
  "I am inspecting the attachment.\n\nA <strong>formatted thought</strong>.",
);
assert.equal(messagesEl.children.filter((element) =>
  element.dataset.jobThought === "job-a").length, 1);
assert.equal(messagesEl.children.includes(thought), true);
assert.equal(activity.children.includes(thought), false);
thought.open = true;
job.progress.thoughts[0].content = "I finished inspecting the attachment.";
context.renderJobProgress(job);
assert.equal(thought.open, true);
assert.equal(messagesEl.scrollTop, 42);
assert.equal(
  thought.querySelector(".thought-content").innerHTML,
  "I finished inspecting the attachment.\n\nA <strong>formatted thought</strong>.",
);
const pendingContent = pending.querySelector(".pending-content");
const contentUpdates = pendingContent.textContentUpdates;
const toolContent = activity.querySelector(".activity-content");
const toolReplacements = toolContent.replaceChildrenCalls;
context.renderJobProgress(job);
assert.equal(pendingContent.textContentUpdates, contentUpdates);
assert.equal(toolContent.replaceChildrenCalls, toolReplacements);
job.interactions = [{
  status: "pending",
  expires_at: 0,
  payload: { question: "Scegli una direzione", choices: [], allow_freeform: false },
}];
context.renderJobProgress(job);
assert.equal(pending.querySelector(".pending-content").textContent, "Analizzo gli allegati <file>.");
assert.equal(pending.querySelector(".thinking-dots").hidden, true);
job.interactions = [{
  status: "resolved",
  expires_at: 0,
  payload: { question: "Scegli una direzione", choices: [], allow_freeform: false },
}];
context.renderJobProgress(job);
assert.equal(pending.querySelector(".thinking-dots").hidden, false);
job.visibleSteers = [{ text: "Indicazione privata" }];
context.rememberJob(job);
const storedJobs = JSON.parse(context.sessionStorage.values.get("copilot-pending-jobs"));
assert.equal(storedJobs[0].id, job.id);
assert.equal(storedJobs[0].interactions, undefined);
assert.equal(storedJobs[0].visibleSteers, undefined);
assert.equal(storedJobs[0].progress.content, undefined);
assert.deepEqual(storedJobs[0].progress.tools, ["read", "grep"]);
assert.equal(storedJobs[0].progress.thoughts, undefined);
delete job.visibleSteers;

context.storeVisibleJobState();
assert.equal(job.thinkingIndex, 2);
assert.equal(job.thinkingUpdatedAt, 5678);

messagesEl.replaceChildren();
context.renderActiveJobProgress("chat-a");
pending = messagesEl.querySelector('[data-job-pending="job-a"]');
activity = messagesEl.querySelector('[data-job-activity="job-a"]');
assert.equal(pending.querySelector(".pending-content").textContent, "Analizzo gli allegati <file>.");
assert.equal(pending.classList.contains("thinking"), false);
assert.equal(activity.open, false);
job.progress.content = "Analisi aggiornata.";
job.progress.tools = [];
context.renderJobProgress(job);
assert.equal(pending.querySelector(".pending-content").textContent, "Analisi aggiornata.");
assert.equal(activity.hidden, true);
assert.equal(activity.querySelector(".activity-content").children.length, 0);
assert.equal(messagesEl.children.filter((element) =>
  element.dataset.jobPending === job.id).length, 1);
thought = messagesEl.children.find((element) =>
  element.dataset.jobThought === "job-a");

job.progress.content = "";
job.progress.tools = [];
job.progress.thoughts = [];
context.renderJobProgress(job);
assert.equal(activity.hidden, true);
assert.equal(messagesEl.children.includes(thought), false);
job.progress.thoughts = [{ id: "reason-1", content: "A persistent thought." }];
context.renderJobProgress(job);
thought = messagesEl.children.find((element) =>
  element.dataset.jobThought === "job-a");
context.removeJobProgress(job);
assert.equal(messagesEl.children.includes(thought), true);
assert.equal(messagesEl.children.includes(activity), false);
assert.equal(messagesEl.children.includes(pending), false);
job.progress.tools = ["read", "grep"];

messagesEl.replaceChildren();
context.currentChatId = "chat-b";
context.renderJobProgress(job);
assert.equal(messagesEl.children.length, 0);
context.currentChatId = "chat-a";
context.renderActiveJobProgress("chat-a");
pending = messagesEl.querySelector('[data-job-pending="job-a"]');
activity = messagesEl.querySelector('[data-job-activity="job-a"]');
assert.equal(pending.querySelector(".thinking-label").textContent, "phrase deux");
assert.equal(pending.classList.contains("thinking"), true);
assert.equal(pending.querySelector(".thinking-dots").children.length, 3);
assert.equal(activity.hidden, false);
assert.equal(activity.open, false);
assert.equal(activity.querySelector("summary").textContent, "Attività · 2 strumenti");
assert.deepEqual(activity.querySelector(".activity-content").children.map((entry) => entry.textContent),
  ["read", "grep"]);

messagesEl.replaceChildren();
context.currentChatId = "chat-c";
context.waitForJob = () => new Promise(() => {});
context.reconcileJob = async () => {};
context.showNotice = () => {};
context.adoptRunningJob({ id: "chat-c", job_id: "job-c" });
const adoptedJob = context.activeJobs.get("job-c");
assert.equal(adoptedJob.chat_id, "chat-c");
assert.equal(adoptedJob.accepted, true);
pending = messagesEl.querySelector('[data-job-pending="job-c"]');
activity = messagesEl.querySelector('[data-job-activity="job-c"]');
assert.equal(pending.classList.contains("thinking"), true);
assert.equal(pending.querySelector(".thinking-dots").children.length, 3);
assert.equal(activity.hidden, true);

adoptedJob.progress.tools = ["shell — npm test"];
context.renderJobProgress(adoptedJob);
assert.equal(activity.hidden, false);
assert.equal(activity.querySelector("summary").textContent, "Attività · 1 strumento");
assert.deepEqual(activity.querySelector(".activity-content").children.map((entry) => entry.textContent),
  ["shell — npm test"]);
context.adoptRunningJob({ id: "chat-c", job_id: "job-c" });
assert.equal([...context.activeJobs.values()].filter((job) => job.chat_id === "chat-c").length, 1);
adoptedJob.progress.images = [{
  image_url: "/api/chats/chat-c/images/image.png",
  content: "![immagine](/api/chats/chat-c/images/image.png)",
}];
context.renderJobProgress(adoptedJob);
context.renderJobProgress(adoptedJob);
assert.equal(messagesEl.children.filter((element) =>
  element.dataset.fetchImage === adoptedJob.progress.images[0].image_url).length, 1);

// Task e subagent restano visibili durante il turno, sotto lo strumento che li ha avviati.
adoptedJob.runner = "claude";
Object.assign(adoptedJob.progress, {
  tools: ["Agent: verifica", "Bash: attesa"], toolCallIds: ["tool-1", null],
  subagents: [{ parent_tool_use_id: "tool-1", agent_id: "agent-1", content: "Controllo" }],
  tasks: [
    { task_id: "task-1", description: "Verifica", status: "running", last_tool_name: "Bash" },
    { task_id: "task-2", description: "Attesa", status: "completed" },
  ],
});
context.renderJobProgress(adoptedJob);
const activityContent = activity.querySelector(".activity-content");
assert.deepEqual(activityContent.children.map((entry) => entry.className), [
  "tool-activity", "claude-subagent", "tool-activity",
  "tool-activity claude-task-activity", "tool-activity claude-task-activity",
]);
assert.deepEqual(activityContent.children.slice(3).map((row) => row.children.length), [2, 1]);
assert.equal(activityContent.children[3].children[0].textContent, "Verifica · Bash");
let subagentDetails = activityContent.children[1];
assert.equal(subagentDetails.children[1].textContent, "Controllo");
assert.equal(subagentDetails.open, false);
subagentDetails.open = true;
adoptedJob.progress.subagents = [{ ...adoptedJob.progress.subagents[0], content: "Controllo finito" }];
context.renderJobProgress(adoptedJob);
subagentDetails = activityContent.children[1];
assert.equal(subagentDetails.children[1].textContent, "Controllo finito");
assert.equal(subagentDetails.open, true);
context.rememberJob(adoptedJob);
const storedAdopted = JSON.parse(context.sessionStorage.values.get("copilot-pending-jobs"))
  .find((item) => item.id === "job-c");
assert.deepEqual(storedAdopted.progress.toolCallIds, ["tool-1", null]);

console.log("Progressi chat: cambio chat e adozione di job attivi ripristinano spinner e tool");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
