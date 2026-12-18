const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
assert.match(html, /class="header-actions"[\s\S]*?id="visibilityBtn"[\s\S]*?id="inspectorBtn"/);
assert.match(html, /<aside id="inspectorPanel"[^>]*hidden/);
assert.doesNotMatch(html, /id="inspector(?:Title|JobContent|UsageContent|CloseBtn)"/);
assert.doesNotMatch(html, /id="inspectorGitRefresh"/);

class Element {
  constructor() {
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.style = {};
    this.textContent = "";
    this.hidden = false;
  }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(key, value) { this.attributes[key] = value; }
  addEventListener(type, fn) { this.listeners[type] = fn; }
  allText() { return this.textContent + this.children.map((c) => c.allText()).join(" "); }
}

const storage = new Map();
const requests = [];
const panel = new Element();
const button = new Element();
const repo = new Element();
const tools = new Element();
const queue = new Element();
const title = new Element();
const context = {
  inspectorBtn: button,
  inspectorPanel: panel,
  inspectorRepoContent: repo,
  inspectorToolsContent: tools,
  inspectorQueueContent: queue,
  chatGitStatuses: new Map(),
  currentChatId: "chat-1",
  pendingChatId: null,
  chatCwdNames: new Map([["chat-1", "bureau"]]),
  chatBranches: new Map([["chat-1", "main"]]),
  chatBranchDirty: new Map([["chat-1", true]]),
  chatHistoricalTools: new Map(),
  chatQueues: new Map(),
  currentChatJob: () => null,
  window: {
    bureauI18n: { t: (key, parameters = {}) => ({
      "inspector.directory": "Directory",
      "inspector.gitBranch": "Branch Git",
      "inspector.git.dirty": "Modifiche locali non committate",
      "inspector.git.invalidResponse": "Risposta Git non valida",
      "inspector.repositoryEmpty": "Nessun repository o directory rilevati.",
      "inspector.git.loading": "Caricamento stato Git…",
      "inspector.git.unavailable": `Stato Git non disponibile: ${parameters.error}`,
      "inspector.git.clean": "Nessuna modifica non committata.",
      "inspector.tools.executed": `${parameters.count} strumenti eseguiti`,
      "inspector.tools.none": "Strumenti eseguiti",
      "inspector.tools.empty": "Nessuno strumento registrato in questa vista.",
      "inspector.queue.paused": `In pausa: ${parameters.content}`,
      "inspector.queue.pending": `In coda: ${parameters.content}`,
      "inspector.queue.empty": "Nessun messaggio in coda.",
    })[key] },
  },
  jsonRequest: (url, method, body) => new Promise((resolve, reject) => {
    requests.push({ url, method, body, resolve, reject });
  }),
  showNotice: () => {},
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
  },
  document: {
    createElement: () => new Element(),
    getElementById: () => title,
  },
};

(async () => {
  const { createInspector } = await import("../static/modules/inspector.js");
  Object.assign(context, createInspector({ ...context, state: context }));
  assert.equal(panel.hidden, true);
  button.listeners.click();
  assert.equal(panel.hidden, false);
  context.chatQueues.set("chat-1", [
    { status: "completed", content: "già completato" },
    { status: "queued", content: "prossimo" },
  ]);
  context.renderInspector();
  assert.match(queue.allText(), /In coda: prossimo/);
  assert.doesNotMatch(queue.allText(), /già completato/);
  assert.equal(storage.get("bureau-inspector-open"), "open");
  assert.match(repo.allText(), /Caricamento stato Git/);
  assert.equal(requests[0].body.chat_id, "chat-1");
  assert.equal(requests[0].body.command, "/git status");
  requests[0].resolve({ reply: "## main\n M file.js\n?? nuova/file.txt" });
  await new Promise(setImmediate);
  assert.match(repo.allText(), / M file\.js/);
  assert.match(repo.allText(), /\?\? nuova\/file\.txt/);
  assert.doesNotMatch(repo.allText(), /## main/);

  const executed = ["read", "edit"];
  context.chatHistoricalTools.set("chat-1", executed);
  context.renderInspector();
  const gitStatus = repo.children.find((child) => child.className === "inspector-git-status");
  const toolList = tools.children[0];
  gitStatus.scrollTop = 80;
  toolList.scrollTop = 45;
  executed.push("test");
  context.renderInspector();
  assert.ok(repo.children.includes(gitStatus));
  assert.equal(gitStatus.scrollTop, 80);
  assert.equal(tools.children[0], toolList);
  assert.equal(toolList.scrollTop, 45);
  assert.match(toolList.allText(), /read edit test/);

  const clean = context.loadInspectorGitStatus();
  assert.match(repo.allText(), / M file\.js/);
  requests[1].resolve({ reply: "## main" });
  await clean;
  assert.match(repo.allText(), /Nessuna modifica non committata/);

  const failed = context.loadInspectorGitStatus();
  requests[2].reject(new Error("repository non disponibile"));
  await failed;
  assert.match(repo.allText(), /Stato Git non disponibile: repository non disponibile/);

  const first = context.loadInspectorGitStatus();
  context.currentChatId = "chat-2";
  const second = context.loadInspectorGitStatus();
  assert.equal(tools.children[0].scrollTop, 0);
  assert.doesNotMatch(tools.allText(), /read edit test/);
  requests[4].resolve({ reply: "## main\n?? altro.txt" });
  await second;
  requests[3].resolve({ reply: "## main\n?? vecchio.txt" });
  await first;
  assert.match(repo.allText(), /altro\.txt/);
  assert.doesNotMatch(repo.allText(), /vecchio\.txt/);

  button.listeners.click();
  assert.equal(panel.hidden, true);
  assert.equal(storage.get("bureau-inspector-open"), "closed");
  console.log("Ispettore: stato Git, errori, cambio chat e chiusura verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
