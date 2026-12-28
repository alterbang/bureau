const assert = require("node:assert/strict");

(async () => {
const { createSlashSuggestions } = await import("../static/modules/slash-suggestions.js");

class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.style = { setProperty: (name, value) => { this.style[name] = value; } };
    this.hidden = false;
    this.textContent = "";
    this.value = "";
  }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; this.renders = (this.renders || 0) + 1; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setSelectionRange(start) { this.selectionStart = start; }
  querySelector() { return null; }
  querySelectorAll() { return []; }
  focus() {}
}

let mobile = false;
let provider = "native";
let chatCommands = null;
const notices = [];
const fileRequests = [];
let fileResponse = () => ({ files: ["src/app.js", "docs/nota mia.md"] });
const settle = () => new Promise((resolve) => setTimeout(resolve, 160));
const native = ["compact", "context", "code-review", "review-pr", "init", "usage", "goal", "verify"]
  .map((name) => ({ name: `/${name}`, description: `About ${name}` }));
const input = new Element();
const panel = new Element();
panel.hidden = true;
const slashBtn = new Element();
const { updateSlashSuggestions } = createSlashSuggestions({
  window: {
    matchMedia: () => ({ matches: mobile }),
    bureauI18n: { t: (key, parameters) => (parameters ? `${key}:${parameters.count}` : key) },
  },
  document: { createElement: () => new Element() },
  input, slashSuggestions: panel, slashBtn, autoResize() {},
  canUseMcpMentions: () => false, getMcpServers: () => [],
  getCurrentChatId: () => "chat", getCurrentChatProvider: () => provider,
  getCurrentChatMetadata: () => (chatCommands ? { commands: chatCommands } : {}),
  getProviderCommands: () => native,
  getPendingChatId: () => null, getPendingChatProvider: () => null, providerSelect: {},
  providerSupports: (id, capability) => capability === "native_session_metadata"
    ? id === "native" : ["working_directory", "git_commands"].includes(capability),
  providerDefinition: () => ({ short_label: "Native", mono_icon: "/icon" }),
  showNotice: (message) => notices.push(message),
  jsonRequest: async (url) => { fileRequests.push(url); return fileResponse(url); },
});

const rows = () => panel.children[0].children[0].children;
const names = () => rows().map(({ children: [name] }) => name.textContent
  || name.children.map((part) => part.textContent ?? part).join(""));
const more = () => panel.children[0].children[1];
const tabs = () => panel.children[1].children;
const activeTab = () => tabs().findIndex((tab) => tab.attributes["aria-pressed"] === "true");
function type(value) {
  input.value = value;
  input.selectionStart = value.length;
  input.listeners.input();
}

// Bureau comes first; the provider tab is capped until expanded.
type("/");
assert.equal(activeTab(), 0);
assert.deepEqual(names(), ["/git", "/cwd", "/worktree", "/badge", "/bureau", "/autoname", "/help"]);
tabs()[1].listeners.click();
assert.equal(activeTab(), 1);
assert.equal(rows().length, 6);
assert.equal(more().textContent, "chat.commands.more:2");
more().listeners.click();
assert.equal(rows().length, 8);

// A background refresh keeps the same nodes, hence scrolling and focus.
const renders = panel.renders;
updateSlashSuggestions();
assert.equal(panel.renders, renders);

// Prefix matches come first and select their tab, unless the user picks another.
tabs()[0].listeners.click();
type("/re");
assert.equal(activeTab(), 1);
assert.deepEqual(names(), ["/review-pr", "/code-review"]);
tabs()[0].listeners.click();
assert.deepEqual(names(), ["/worktree", "/bureau"]);
type("/comp");
assert.deepEqual(names(), ["/compact"]);
assert.equal(tabs()[0].disabled, true);
rows()[0].listeners.click();
assert.equal(input.value, "/compact ");
assert.equal(panel.hidden, true);
type("/unknown");
assert.equal(panel.hidden, true);

// The button writes the slash, so typing keeps filtering; closing removes it.
type("");
slashBtn.listeners.click();
assert.equal(input.value, "/");
assert.equal(input.selectionStart, 1);
assert.equal(panel.hidden, false);
type("/comp");
assert.deepEqual(names(), ["/compact"]);
type("/");
slashBtn.listeners.click();
assert.equal(input.value, "");
assert.equal(panel.hidden, true);

// An existing draft becomes the argument of the command typed before it.
type("check auth");
assert.equal(panel.hidden, true);
slashBtn.listeners.click();
assert.equal(input.value, "/ check auth");
assert.equal(input.selectionStart, 1);
assert.equal(slashBtn.attributes["aria-expanded"], "true");
slashBtn.listeners.click();
assert.equal(input.value, "check auth");
assert.equal(panel.hidden, true);
slashBtn.listeners.click();
input.value = "/comp check auth";
input.selectionStart = 5;
input.listeners.input();
assert.deepEqual(names(), ["/compact"]);
input.value = "/ check auth";
input.selectionStart = 1;
input.listeners.input();
tabs()[1].listeners.click();
rows()[2].listeners.click();
assert.equal(input.value, "/code-review check auth");
assert.equal(panel.hidden, true);
type("/code-review check auths");
input.selectionStart = 3;
updateSlashSuggestions();
assert.equal(panel.hidden, true);

// Escape stays effective across refreshes and ends with the next edit.
type("/");
let prevented = false;
input.listeners.keydown({ key: "Escape", preventDefault() { prevented = true; } });
updateSlashSuggestions();
assert.equal(prevented, true);
assert.equal(panel.hidden, true);
type("/h");
assert.equal(panel.hidden, false);

mobile = true;
type("/");
tabs()[0].listeners.click();
assert.equal(rows().length, 4);
assert.equal(more().textContent, "chat.commands.more:3");

// Commands reported by the chat replace the provider catalog.
chatCommands = [{ name: "/project-skill", description: "" }, { name: "invalid" }];
type("/project");
assert.deepEqual(names(), ["/project-skill"]);

// Providers without native commands show no tabs.
provider = "plain";
type("/");
assert.equal(panel.children.length, 1);

// Files: only the last query is sent, and the path replaces the typed token.
type("vedi @a");
type("vedi @ap");
await settle();
assert.deepEqual(fileRequests, ["/api/project-files?query=ap&chat_id=chat"]);
assert.deepEqual(names(), ["app.js", "nota mia.md"]);
assert.equal(rows()[0].children[1].textContent, "src");
input.value = "vedi @ap e correggi";
input.selectionStart = 8;
input.listeners.input();
rows()[0].listeners.click();
assert.equal(input.value, "vedi @src/app.js e correggi");
assert.equal(input.selectionStart, 17);
assert.equal(panel.hidden, true);
type('@"nota m');
await settle();
assert.equal(fileRequests.at(-1), "/api/project-files?query=nota+m&chat_id=chat");
rows()[1].listeners.click();
assert.equal(input.value, '@"docs/nota mia.md" ');
type("scrivi a me@example");
await settle();
assert.equal(fileRequests.length, 2);
assert.equal(panel.hidden, true);
fileResponse = () => { throw new Error("cartella assente"); };
type("@x");
await settle();
assert.deepEqual(notices, ["cartella assente"]);
assert.equal(panel.hidden, true);
console.log("slash suggestions ok");
})().catch((error) => { console.error(error); process.exitCode = 1; });
