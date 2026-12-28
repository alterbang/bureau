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
  append(...children) { this.children.push(...children); }
  querySelector() { return null; }
  matches() { return false; }
  hidePopover() { this.closed = true; }
  insertBefore(child, reference) {
    const index = reference ? this.children.indexOf(reference) : -1;
    if (index < 0) this.children.push(child); else this.children.splice(index, 0, child);
  }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  setAttribute(name, value) { this[name] = value; }
  querySelectorAll(selector) {
    if (selector !== "button") return [];
    return this.children.flatMap((child) => child.type === "button"
      ? [child] : child.querySelectorAll(selector));
  }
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
  slashBtn: new Element(),
  providerDefinition: () => null,
  window: { matchMedia: () => ({ matches: false }), bureauI18n: { language: "it", t: (key, parameters = {}) => ({
    "inspector.git.branch": `Branch Git: ${parameters.branch}`,
    "inspector.git.branchDirty": `Branch Git: ${parameters.branch} (modifiche non committate)`,
    "chat.notice.title": "Notifica Bureau",
    "command.executed": "Comando eseguito",
    "command.git.releaseConfirm": `Release ${parameters.tag}\nNote: ${parameters.message}`,
    "command.git.commitConfirm": `Commit: ${parameters.message}`,
    "command.git.releaseGeneratedNotice": "Note AI: usa crediti",
  })[key] || key } },
  input,
  slashSuggestions,
  document: { createElement: () => new Element(), createElementNS: () => new Element() },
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

function suggestionNames(container) {
  const list = container.children[0]?.children[0];
  return (list?.children || []).map((button) => button.children[0].textContent
    || button.children[0].children.map((part) => part.textContent ?? part).join(""));
}

function suggestionsFor(value) {
  input.value = value;
  input.selectionStart = value.length;
  context.updateSlashSuggestions();
  return suggestionNames(slashSuggestions);
}

assert.deepEqual(suggestionsFor("/"), [
  "/git", "/cwd", "/worktree", "/badge", "/bureau", "/autoname", "/help",
]);
context.pendingChatProvider = "studio";
assert.deepEqual(suggestionsFor("/"), ["/autoname", "/help"]);
context.pendingChatProvider = "cli";
assert.deepEqual(suggestionsFor("/git"), [
  "/git commit", "/git pull", "/git push", "/git release", "/git status", "/git branch",
]);
assert.deepEqual(suggestionsFor("/git branch"), [
  "/git branch create", "/git branch switch", "/git branch delete",
]);
suggestionsFor("/");
slashSuggestions.children[0].children[0].children.find((button) => button.children[0].textContent === "/git")
  .listeners.click();
assert.equal(input.value, "/git");
assert.deepEqual(suggestionNames(slashSuggestions), [
  "/git commit", "/git pull", "/git push", "/git release", "/git status", "/git branch",
]);
// Le chat Claude non propongono i comandi esclusivi Copilot.
context.pendingChatProvider = "claude";
assert.deepEqual(suggestionsFor("/"), [
  "/git", "/cwd", "/worktree", "/badge", "/bureau", "/autoname", "/help",
]);
assert.deepEqual(suggestionsFor("/copy"), []);
context.pendingChatProvider = "cli";

context.chatUsageEl.parentElement = new Element();
let worktreeChats = 0;
let pickers = 0;
Object.assign(context, createChatStatus({
  ...context,
  startWorktreeChat: async () => { worktreeChats += 1; },
  openDirectoryPicker: async () => { pickers += 1; },
  getCurrentChatId: () => context.currentChatId,
  getPendingChatId: () => context.pendingChatId,
  renderInspector() {},
}));
context.currentChatId = "chat";
context.chatBranches.set("chat", "main");
context.chatBranchDirty.set("chat", true);
context.renderChatUsage();
let branchLabel = context.chatUsageEl.children.find((item) => item.className === "chat-branch");
assert.equal(branchLabel.children[1].textContent, "main*");
assert.match(branchLabel.title, /modifiche non committate/);
context.chatBranchDirty.set("chat", false);
context.renderChatUsage();
branchLabel = context.chatUsageEl.children.find((item) => item.className === "chat-branch");
assert.equal(branchLabel.children[1].textContent, "main");
const branchPanel = branchLabel.popoverTargetElement;
assert.equal(context.chatUsageEl.parentElement.children[0], branchPanel);
branchPanel.children[0].listeners.click();
assert.deepEqual([worktreeChats, branchPanel.closed], [1, true]);
// Anche una chat non ancora avviata mostra il proprio branch.
context.currentChatId = null;
context.chatBranches.set("pending", "bureau/chat-1");
context.renderChatUsage();
branchLabel = context.chatUsageEl.children.find((item) => item.className === "chat-branch");
assert.equal(branchLabel.children[1].textContent, "bureau/chat-1");
context.chatCwdNames.set("pending", "bureau");
context.renderChatUsage();
context.chatUsageEl.children.find((item) => item.className === "chat-cwd-name").listeners.click();
assert.equal(pickers, 1);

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
  chooseGitCommitScope: (...args) => context.chooseGitCommitScope(...args),
  loadChatBranch: (...args) => context.loadChatBranch(...args),
  loadUsageStatus: async () => {},
  showNotice: (...args) => context.showNotice(...args),
  renderChatUsage: () => context.renderChatUsage(),
  setInBureauDirectory() {},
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
  const messageElements = [];
  context.addMessage = (...args) => {
    messages.push(args);
    const element = new Element();
    element.isConnected = true;
    messageElements.push(element);
    return element;
  };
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
  context.jsonRequest = async (_url, _method, data) => {
    releaseRequests.push(data);
    if (data.release_revision) {
      return { release_confirmation: { ...proposal, message: "### Changed\n\n- Revised" } };
    }
    return data.release_confirmation ? { reply: "Published" } : { release_confirmation: proposal };
  };
  await context.sendCommand("/git release");
  assert.equal(releaseRequests.length, 1);
  assert.match(messages.at(-1)[0], /### Added\n\n- Notes/);
  assert.match(messages.at(-1)[0], /Note AI: usa crediti/);
  assert.equal(context.hasPendingRelease(), true);
  const firstPreview = messageElements.at(-1);
  context.jsonRequest = async () => { throw new Error("revision failed"); };
  await assert.rejects(context.revisePendingRelease("Fail"), /revision failed/);
  assert(firstPreview.querySelectorAll("button").every((button) => !button.disabled));
  context.jsonRequest = async (_url, _method, data) => {
    releaseRequests.push(data);
    if (data.release_revision) {
      return { release_confirmation: { ...proposal, message: "### Changed\n\n- Revised" } };
    }
    return data.release_confirmation ? { reply: "Published" } : { release_confirmation: proposal };
  };
  assert.equal(await context.revisePendingRelease("Make it shorter"), true);
  assert.equal(releaseRequests[1].release_revision, "Make it shorter");
  assert.deepEqual(releaseRequests[1].release_confirmation, proposal);
  assert.match(messages.at(-1)[0], /### Changed\n\n- Revised/);
  assert(firstPreview.querySelectorAll("button").every((button) => button.disabled));
  context.currentChatId = "other-chat";
  assert.equal(context.hasPendingRelease(), false);
  context.currentChatId = "cli-chat";
  const revisedPreview = messageElements.at(-1);
  revisedPreview.querySelectorAll("button")[0].listeners.click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(releaseRequests.length, 3);
  assert.equal(releaseRequests[2].release_confirmation.message, "### Changed\n\n- Revised");
  assert.equal(context.hasPendingRelease(), false);
  await context.sendCommand("/git release");
  messageElements.at(-1).querySelectorAll("button")[1].listeners.click();
  assert.equal(messages.at(-1)[0], "command.git.releaseCancelled");
  assert.equal(releaseRequests.length, 4);
  const commitRequests = [];
  const commitProposal = { tree: "abc", message: "Initial subject" };
  context.jsonRequest = async (_url, _method, data) => {
    commitRequests.push(data);
    if (data.commit_revision) {
      return { commit_confirmation: { ...commitProposal, message: "Revised subject" } };
    }
    if (data.commit_confirmation) return { reply: "Committed" };
    if (!data.commit_scope) return { commit_scope_required: true };
    return { commit_confirmation: commitProposal };
  };
  await context.sendCommand("/git commit");
  assert.equal(commitRequests.length, 1);
  assert.equal(context.canRevisePendingRelease(), false);
  assert.equal(await context.revisePendingRelease("ignored"), false);
  messageElements.at(-1).querySelectorAll("button")[2].listeners.click();
  assert.equal(messages.at(-1)[0], "command.git.commitCancelled");
  assert.equal(context.hasPendingRelease(), false);
  await context.sendCommand("/git commit");
  assert.equal(commitRequests.length, 2);
  messageElements.at(-1).querySelectorAll("button")[0].listeners.click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(commitRequests.length, 3);
  assert.equal(commitRequests[2].commit_scope, "staged");
  assert.match(messages.at(-1)[0], /Initial subject/);
  await context.revisePendingRelease("Shorten");
  assert.equal(commitRequests[3].commit_revision, "Shorten");
  assert.match(messages.at(-1)[0], /Revised subject/);
  messageElements.at(-1).querySelectorAll("button")[0].listeners.click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(commitRequests[4].commit_confirmation.message, "Revised subject");
  await context.sendCommand("/git commit");
  messageElements.at(-1).querySelectorAll("button")[0].listeners.click();
  await new Promise((resolve) => setImmediate(resolve));
  messageElements.at(-1).querySelectorAll("button")[1].listeners.click();
  assert.equal(messages.at(-1)[0], "command.git.commitPreviewCancelled");
  console.log("Suggerimenti slash e inoltro dei comandi non gestiti verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
