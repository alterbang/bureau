const assert = require("node:assert/strict");

(async () => {
const { createSlashSuggestions } = await import("../static/modules/slash-suggestions.js");
const { createChatStatus } = await import("../static/modules/chat-status.js");
const { createChatCommand } = await import("../static/modules/chat-command.js");
class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.hidden = false;
    this.textContent = "";
  }
  replaceChildren(...children) { this.children = children; }
  append(child) { this.children.push(child); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  focus() {}
}

const input = {
  value: "",
  selectionStart: 0,
  addEventListener() {},
  setSelectionRange(start, end) {
    this.selectionStart = start;
    this.selectionEnd = end;
  },
  focus() {},
};
const slashSuggestions = new Element();
const context = {
  window: { bureauI18n: { language: "it", t: (key, parameters = {}) => ({
    "inspector.git.branch": `Branch Git: ${parameters.branch}`,
    "inspector.git.branchDirty": `Branch Git: ${parameters.branch} (modifiche non committate)`,
    "chat.notice.title": "Notifica Bureau",
    "command.executed": "Comando eseguito",
    "command.git.releaseConfirm": `Release ${parameters.tag}\nNote: ${parameters.message}`,
    "command.git.releaseGeneratedNotice": "Note AI: usa crediti",
  })[key] || key } },
  input,
  slashSuggestions,
  document: { createElement: () => new Element() },
  canUseMcpMentions: () => false,
  autoResize() {},
  currentChatId: null,
  pendingChatId: "pending",
  chatProviders: new Map(),
  pendingChatProvider: "cli",
  currentChatProvider: "cli",
  providerSelect: { value: "cli" },
  providerSupports(provider, capability) {
    return provider !== "studio"
      && ["working_directory", "git_commands"].includes(capability);
  },
  chatUsageEl: new Element(),
  chatBranches: new Map(),
  chatBranchDirty: new Map(),
  chatCwdNames: new Map(),
  chatUsages: new Map(),
  chatContexts: new Map(),
  formatChatUsage: () => null,
};
Object.assign(context, createSlashSuggestions({
  ...context,
  getMcpServers: () => [],
  getCurrentChatId: () => context.currentChatId,
  getCurrentChatProvider: () => context.currentChatProvider,
  getPendingChatId: () => context.pendingChatId,
  getPendingChatProvider: () => context.pendingChatProvider,
}));

function suggestionsFor(value) {
  input.value = value;
  input.selectionStart = value.length;
  context.updateSlashSuggestions();
  return slashSuggestions.children.map((button) => button.textContent);
}

assert.deepEqual(suggestionsFor("/"), [
  "/help", "/cwd", "/git", "/autoname",
]);
context.pendingChatProvider = "studio";
assert.deepEqual(suggestionsFor("/"), ["/help", "/autoname"]);
context.pendingChatProvider = "cli";
assert.deepEqual(suggestionsFor("/git"), [
  "/git commit", "/git pull", "/git push", "/git release", "/git status", "/git branch",
]);
assert.deepEqual(suggestionsFor("/git branch"), [
  "/git branch create", "/git branch switch", "/git branch delete",
]);
suggestionsFor("/");
slashSuggestions.children.find((button) => button.textContent === "/git")
  .listeners.click();
assert.equal(input.value, "/git");
assert.deepEqual(slashSuggestions.children.map((button) => button.textContent), [
  "/git commit", "/git pull", "/git push", "/git release", "/git status", "/git branch",
]);
// Le chat Claude non propongono i comandi esclusivi Copilot.
context.pendingChatProvider = "claude";
assert.deepEqual(suggestionsFor("/"), [
  "/help", "/cwd", "/git", "/autoname",
]);
assert.deepEqual(suggestionsFor("/copy"), []);
context.pendingChatProvider = "cli";

Object.assign(context, createChatStatus({
  ...context,
  getCurrentChatId: () => context.currentChatId,
  getPendingChatId: () => context.pendingChatId,
  renderInspector() {},
}));
context.currentChatId = "chat";
context.chatBranches.set("chat", "main");
context.chatBranchDirty.set("chat", true);
context.renderChatUsage();
let branchLabel = context.chatUsageEl.children.find((item) => item.className === "chat-branch");
assert.equal(branchLabel.textContent, "↳ main*");
assert.match(branchLabel.title, /modifiche non committate/);
context.chatBranchDirty.set("chat", false);
context.renderChatUsage();
branchLabel = context.chatUsageEl.children.find((item) => item.className === "chat-branch");
assert.equal(branchLabel.textContent, "↳ main");

const notices = [];
const copies = [];
context.currentChatId = "claude-chat";
context.chatProviders.set("claude-chat", "claude");
context.copyChat = async (...args) => copies.push(args);
context.showNotice = (notice) => notices.push(notice);
Object.assign(context, createChatCommand({
  ...context, state: context,
  addMessage: (...args) => context.addMessage(...args),
  jsonRequest: (...args) => context.jsonRequest(...args),
  loadChatBranch: (...args) => context.loadChatBranch(...args),
  showNotice: (...args) => context.showNotice(...args),
  renderChatUsage: () => context.renderChatUsage(),
}));

  assert.equal(await context.sendCommand("/usage"), false);
  assert.equal(await context.sendCommand("/model gpt-6-sol"), false);
  assert.equal(await context.sendCommand("/copy ../bureau-ui"), false);
  assert.equal(await context.sendCommand("/copy"), false);
  assert.deepEqual(copies, []);
  context.currentChatId = "cli-chat";
  context.chatProviders.set("cli-chat", "cli");
  assert.equal(await context.sendCommand("/copy ../bureau-ui"), false);
  context.chatProviders.set("cli-chat", "studio");
  assert.equal(await context.sendCommand("/copy ../bureau-ui"), false);
  context.chatProviders.set("cli-chat", "cli");
  const messages = [];
  context.addMessage = (...args) => messages.push(args);
  context.loadChatBranch = async () => {};
  const notice = "Account GitHub selezionato con gh auth switch: alterbang (remoto origin).";
  context.jsonRequest = async () => ({ reply: "Push completato", notice });
  const noticeCount = notices.length;
  await context.sendCommand("/git push");
  assert.equal(notices.length, noticeCount);
  assert.equal(messages.length, 2);
  assert.equal(messages[0][0], notice);
  assert.equal(messages[0][1], "bot status");
  assert.equal(messages[0][9], "Notifica Bureau");
  assert.equal(messages[1][0], "Push completato");
  context.jsonRequest = async () => ({});
  await context.sendCommand("/git status");
  assert.equal(messages[2][0], "Comando eseguito");
  const proposal = {
    repository: "owner/repo", branch: "main", head: "abc", tag: "v0.1.0",
    message: "### Added\n\n- Notes", generated: true,
  };
  const releaseRequests = [];
  let releasePreview = "";
  context.window.confirm = (text) => { releasePreview = text; return true; };
  context.jsonRequest = async (_url, _method, data) => {
    releaseRequests.push(data);
    return releaseRequests.length === 1 ? { release_confirmation: proposal } : { reply: "Published" };
  };
  await context.sendCommand("/git release");
  assert.equal(releaseRequests.length, 2);
  assert.deepEqual(releaseRequests[1].release_confirmation, proposal);
  assert.match(releasePreview, /### Added\n\n- Notes/);
  assert.match(releasePreview, /Note AI: usa crediti/);
  context.window.confirm = () => false;
  context.jsonRequest = async () => ({ release_confirmation: proposal });
  await context.sendCommand("/git release");
  assert.equal(messages.at(-1)[0], "command.git.releaseCancelled");
  console.log("Suggerimenti slash e inoltro dei comandi non gestiti verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
