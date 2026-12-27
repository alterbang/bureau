const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.className = "";
    this.textContent = "";
    this.title = "";
    this.open = false;
    this.dataset = {};
    this.listeners = {};
    this.classList = {
      names: new Set(), add(n) { this.names.add(n); },
      remove(n) { this.names.delete(n); }, has(n) { return this.names.has(n); },
    };
  }
  appendChild(child) { this.children.push(child); }
  append(...children) { this.children.push(...children); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
}

const chatListEl = {
  children: [],
  scrollTop: 0,
  set innerHTML(_value) { this.children = []; this.scrollTop = 0; },
  appendChild(child) { this.children.push(child); },
  querySelector() { return null; },
  querySelectorAll(selector) {
    if (selector === ".chat-folder > summary") {
      return this.children.filter((child) => child.className === "chat-folder")
        .map((folder) => folder.children[0]);
    }
    const className = selector.slice(1);
    const descendants = (children) => children.flatMap((child) => [
      ...(child.className === className ? [child] : []),
      ...descendants(child.children || []),
    ]);
    return descendants(this.children);
  },
};
const savedPreferences = new Map();
const chatListViewOptions = ["folders", "history"].map((view) => ({
  dataset: { chatListView: view },
  attributes: {},
  addEventListener() {},
  setAttribute(name, value) { this.attributes[name] = value; },
}));
const unreadLabels = [new Element("span"), new Element("span")];
const unreadFilterBtn = Object.assign(new Element("button"), {
  hidden: true, querySelectorAll: () => unreadLabels,
});
unreadFilterBtn.classList.toggle = function (name, on) { on ? this.add(name) : this.remove(name); };
(async () => {
const { createChatList, restoreChatListView } = await import("../static/modules/chat-list.js");
const context = {
  chatListEl,
  chatListViewOptions,
  unreadFilterBtn,
  currentChatId: "chat-2",
  renderChatHeaderTitle() {},
  window: { bureauI18n: { t: (key, parameters = {}) => {
    if (key === "chat.sort.oldest") return "Meno recenti";
    if (key === "chat.folder.noDirectory") return "Senza cartella";
    if (key === "chat.folder.providerSessions") {
      return `Sessioni ${parameters.provider}`;
    }
    return `${key}: ${parameters.error || ""}`;
  } } },
  localStorage: {
    setItem: (key, value) => savedPreferences.set(key, value),
  },
  document: { createElement: (tagName) => new Element(tagName) },
  createChatListItem: (chat, folderName) => ({ chatId: chat.id, folderName }),
  chatListView: "history",
  providerSupports: (provider, capability) =>
    !(provider === "studio" && capability === "working_directory"),
  providerDisplayName: (provider) => provider === "studio" ? "Copilot Studio" : provider,
  listedChats: [
    { id: "chat-1", cwd: "/progetti/uno" },
    { id: "chat-2", cwd: "/progetti/due" },
    { id: "chat-3", cwd: "/altro/uno/" },
    { id: "chat-4", cwd: "/" },
    { id: "chat-5" },
    { id: "chat-6", cwd: "/PROGETTI/UNO" },
    { id: "chat-7", provider: "studio" },
    { id: "chat-8", provider: "studio", cwd: "/progetti/uno" },
  ],
};
const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
assert.match(html, /<div id="chatViewOptions" class="chat-view-options" role="group" aria-label="Vista chat"[^>]*>[\s\S]*?data-chat-list-view="folders" aria-pressed="true"[\s\S]*?data-chat-list-view="history" aria-pressed="false"[\s\S]*?<\/div>/);
assert.doesNotMatch(html, /id="chatViewMenu"/);
const storage = new Map([["copilot-chat-list-view", "history"]]);
const notices = [];
const storageContext = {
  window: { bureauI18n: { t: (key, parameters = {}) =>
    `${key}: ${parameters.error || ""}` } },
  localStorage: {
    getItem: (key) => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
  },
  showNotice: (message) => notices.push(message),
};
const restore = () => restoreChatListView(storageContext);
assert.equal(restore(), "folders");
assert.equal(storage.get("copilot-chat-list-view-v2"), "folders");
storage.set("copilot-chat-list-view-v2", "history");
assert.equal(restore(), "history");
storageContext.localStorage.getItem = () => { throw new Error("accesso negato"); };
assert.equal(restore(), "folders");
assert.match(notices[0], /accesso negato/);
Object.assign(context, createChatList({
  ...context,
  getChatListView: () => context.chatListView,
  setChatListViewValue: (view) => { context.chatListView = view; },
  getListedChats: () => context.listedChats,
  getCurrentChatId: () => context.currentChatId,
}));

context.setChatListView("folders");
assert.equal(chatListViewOptions[0].attributes["aria-pressed"], "true");
assert.equal(chatListViewOptions[1].attributes["aria-pressed"], "false");
assert.equal(savedPreferences.get("copilot-chat-list-view-v2"), "folders");
context.renderChatList();
assert.deepEqual(chatListEl.children.map((folder) => folder.children[0].textContent), [
  "uno", "due", "uno", "/", "Senza cartella", "Copilot Studio",
]);
assert.equal(chatListEl.children[0].children[0].title, "/progetti/uno");
assert.equal(chatListEl.children[2].children[0].title, "/altro/uno/");
assert.equal(chatListEl.children[5].children[0].title, "Sessioni Copilot Studio");
assert.deepEqual(chatListEl.children.map((folder) => folder.children.slice(1).map((item) => item.chatId)), [
  ["chat-1", "chat-6"], ["chat-2"], ["chat-3"], ["chat-4"], ["chat-5"], ["chat-7", "chat-8"],
]);
assert.equal(chatListEl.children[1].open, true);
assert.equal(chatListEl.children[0].children[1].folderName, "");

chatListEl.children[0].children[0].listeners.click();
assert.equal(context.getSelectedFolderCwd(), "/progetti/uno");
assert.equal(chatListEl.children[0].children[0].classList.has("selected"), true);
chatListEl.children[2].children[0].listeners.click();
assert.equal(context.getSelectedFolderCwd(), "/altro/uno/");
assert.equal(chatListEl.children[0].children[0].classList.has("selected"), false);
context.renderChatList(true);
assert.equal(chatListEl.children[2].children[0].classList.has("selected"), true);
chatListEl.children[5].children[0].listeners.click();
assert.equal(context.getSelectedFolderCwd(), null);
chatListEl.children[0].children[0].listeners.click();
context.clearSelectedFolder();
assert.equal(context.getSelectedFolderCwd(), null);
assert.equal(chatListEl.children[0].children[0].classList.has("selected"), false);

chatListEl.children[0].open = true;
chatListEl.children[1].open = false;
chatListEl.scrollTop = 40;
context.listedChats.push({ id: "received", cwd: "/progetti/uno" });
context.renderChatList(true);
assert.equal(chatListEl.children[0].open, true);
assert.equal(chatListEl.children[1].open, false);
assert.equal(chatListEl.scrollTop, 40);
assert.deepEqual(chatListEl.children[0].children.slice(1).map((item) => item.chatId),
  ["chat-1", "chat-6", "received"]);

context.setChatListView("history");
assert.equal(context.getSelectedFolderCwd(), null);
assert.equal(chatListViewOptions[0].attributes["aria-pressed"], "false");
assert.equal(chatListViewOptions[1].attributes["aria-pressed"], "true");
assert.equal(savedPreferences.get("copilot-chat-list-view-v2"), "history");
assert.deepEqual(chatListEl.children.map((item) => item.chatId), [
  "chat-1", "chat-2", "chat-3", "chat-4", "chat-5", "chat-6", "chat-7", "chat-8", "received",
]);
assert.deepEqual(chatListEl.children.map((item) => item.folderName), [
  "uno", "due", "uno", "/", "", "UNO", "", "", "uno",
]);
chatListEl.scrollTop = 25;
context.renderChatList(true);
assert.equal(chatListEl.scrollTop, 25);

context.currentChatId = "other";
context.listedChats = Array.from({ length: 20 }, (_, i) => ({
  id: `recent-${i}`, cwd: "/progetti/uno",
}));
context.renderChatList();
assert.equal(chatListEl.children.length, 20);
context.listedChats.push(
  { id: "older-1", cwd: "/progetti/uno" },
  { id: "older-2", cwd: "/progetti/uno" },
);
context.renderChatList();
assert.deepEqual(chatListEl.children.slice(0, 20).map((item) => item.chatId),
  context.listedChats.slice(0, 20).map((chat) => chat.id));
let older = chatListEl.children[20];
assert.equal(older.children[0].textContent, "Meno recenti");
assert.equal(older.open, false);
assert.deepEqual(older.children.slice(1).map((item) => item.chatId), ["older-1", "older-2"]);
older.open = true;
context.renderChatList();
assert.equal(chatListEl.children[20].open, true);
chatListEl.children[20].open = false;
context.renderChatList(true);
assert.equal(chatListEl.children[20].open, false);

context.currentChatId = "older-1";
context.setChatListView("folders");
let folder = chatListEl.children[0];
older = folder.children[21];
assert.equal(folder.open, true);
assert.equal(older.open, true);
assert.deepEqual(older.children.slice(1).map((item) => item.chatId), ["older-1", "older-2"]);
context.listedChats.push(...Array.from({ length: 21 }, (_, i) => ({
  id: `second-${i}`, cwd: "/progetti/due",
})));
older.open = false;
context.renderChatList(true);
folder = chatListEl.children[0];
assert.equal(folder.children[21].open, false);
assert.equal(chatListEl.children[1].children[21].open, false);
assert.deepEqual(chatListEl.children[1].children[21].children.slice(1).map((item) => item.chatId),
  ["second-20"]);

// Le chat fissate salgono in cima alla cartella o alla cronologia e non
// finiscono mai tra le «Meno recenti».
context.currentChatId = "other";
context.listedChats = [
  ...Array.from({ length: 21 }, (_, i) => ({ id: `uno-${i}`, cwd: "/progetti/uno" })),
  { id: "due-0", cwd: "/progetti/due" },
  { id: "due-1", cwd: "/progetti/due", pinned: true },
  { id: "uno-pinned", cwd: "/progetti/uno", pinned: true },
];
context.listedChats[20].pinned = true;
context.renderChatList();
assert.deepEqual(chatListEl.children.map((item) => item.children[0].textContent), ["uno", "due"]);
folder = chatListEl.children[0];
assert.deepEqual(folder.children.slice(1, 4).map((item) => item.chatId),
  ["uno-20", "uno-pinned", "uno-0"]);
assert.equal(folder.children.length, 1 + 2 + 20);
assert.deepEqual(chatListEl.children[1].children.slice(1).map((item) => item.chatId),
  ["due-1", "due-0"]);
context.setChatListView("history");
assert.deepEqual(chatListEl.children.slice(0, 4).map((item) => item.chatId),
  ["uno-20", "due-1", "uno-pinned", "uno-0"]);
assert.deepEqual(chatListEl.children[23].children.slice(1).map((item) => item.chatId),
  ["due-0"]);

context.listedChats = [
  { id: "a", cwd: "/progetti/uno" },
  { id: "b", cwd: "/PROGETTI/UNO" },
  { id: "c", cwd: "/progetti/due" },
  { id: "d" },
  { id: "e", provider: "studio", cwd: "/studio" },
];
context.setChatListView("folders");
chatListEl.classList = {
  names: new Set(),
  add(name) { this.names.add(name); },
  remove(name) { this.names.delete(name); },
};
const picks = [];
const pick = () => context.pickCopyDestination().then((result) => picks.push(result));
const banner = () => chatListEl.children[0];
const folders = () => chatListEl.children.slice(1);
const selectable = () => folders().filter(
  (folder) => folder.children[0].classList?.has("chat-destination-option"));
const click = (summary, offsetX = 40) => {
  let prevented = false;
  summary.listeners.click({ offsetX, preventDefault() { prevented = true; } });
  return prevented;
};
let pending = pick();
assert.equal(chatListEl.classList.names.has("is-picking-destination"), true);
assert.equal(banner().className, "chat-destination-banner");
assert.deepEqual(folders().map((folder) => folder.className), Array(4).fill("chat-folder"));
assert.deepEqual(selectable().map((folder) => folder.children[0].title), [
  "/progetti/uno", "/progetti/due",
]);
context.renderChatList(true);
assert.equal(banner().className, "chat-destination-banner");
const summary = selectable()[1].children[0];
assert.equal(click(summary, 5), false);
assert.equal(click(summary), true);
await pending;
assert.deepEqual(picks.pop(), { cwd: "/progetti/due" });
assert.equal(chatListEl.children[0].className, "chat-folder");
assert.equal(chatListEl.classList.names.has("is-picking-destination"), false);

pending = pick();
banner().children[1].listeners.click();
await pending;
assert.deepEqual(picks.pop(), { other: true });

pending = pick();
banner().children[2].listeners.click();
await pending;
assert.equal(picks.pop(), null);

pending = pick();
banner().listeners.keydown({ key: "Escape" });
await pending;
assert.equal(picks.pop(), null);

pending = pick();
let keyPrevented = false;
selectable()[0].children[0].listeners.keydown({ key: "Enter", preventDefault() { keyPrevented = true; } });
await pending;
assert.equal(keyPrevented, true);
assert.deepEqual(picks.pop(), { cwd: "/progetti/uno" });

context.setChatListView("history");
const first = context.pickCopyDestination();
assert.equal(chatListEl.children[0].className, "chat-destination-banner");
assert.equal(chatListEl.children[1].className, "chat-folder");
const second = pick();
assert.equal(await first, null);
banner().children[2].listeners.click();
await second;
assert.equal(picks.pop(), null);

context.setChatListView("folders");
chatListEl.children[1].children[0].listeners.click();
const app = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8");
const creation = app.slice(app.indexOf("async function createNewChat("),
  app.indexOf("\ninitializePermissionMode(", app.indexOf("async function createNewChat(")));
const handler = app.slice(app.indexOf('newChatBtn.addEventListener("click"'),
  app.indexOf('\nlogoutBtn.addEventListener("click"'));
const requests = [];
let newChatHandler;
const browser = {
  chatOpenRequest: 0, currentChatId: "active-chat", pendingChatId: null,
  chatProviders: new Map([["active-chat", "copilot"]]),
  pendingChatProvider: "copilot", lastPermissionMode: "agent",
  providerAvailability: { copilot: true }, providerSelect: { value: "copilot" },
  providerSupports: () => true,
  getSelectedFolderCwd: context.getSelectedFolderCwd,
  defaultProviderMode: () => "agent",
  storeVisibleJobState() {}, showNotice() {}, setModeSelection() {}, setProviderControls() {},
  window: context.window,
  fetch: async (_url, options) => {
    requests.push(JSON.parse(options.body));
    return { ok: false };
  },
  readApiResponse: async () => ({ error: "test" }),
  newChatBtn: { addEventListener(_event, callback) { newChatHandler = callback; } },
};
vm.runInNewContext(`${creation}\n${handler}`, browser);
await newChatHandler();
assert.deepEqual(requests.pop(), { provider: "copilot", cwd: "/progetti/due" });
context.clearSelectedFolder();
await newChatHandler();
assert.deepEqual(requests.pop(), { provider: "copilot", source_chat_id: "active-chat" });

const chat = (id, project, state = {}) => ({ id, cwd: `/progetti/${project}`, ...state });
const shownFolders = () => chatListEl.children.map((folder) => [
  folder.children[0].textContent, folder.open, folder.children.slice(1).map((item) => item.chatId),
]);
const toggleFilter = () => unreadFilterBtn.listeners.click();
context.currentChatId = "a1";
context.listedChats = [chat("a1", "alfa"), chat("a2", "alfa", { unread: true }),
  chat("b1", "beta", { unread: true }), chat("b2", "beta", { unread: true, running: true }),
  chat("c1", "gamma", { pinned: true })];
context.setChatListView("folders");
assert.equal(unreadFilterBtn.hidden, false);
assert.equal(shownFolders().length, 3);
chatListEl.children[0].open = false;
chatListEl.children[2].open = true;
chatListEl.children[2].children[0].listeners.click();
toggleFilter();
assert.equal(unreadFilterBtn.classList.has("active"), true);
assert.deepEqual(shownFolders(), [["alfa", true, ["a2"]], ["beta", true, ["b1"]]]);
assert.equal(context.getSelectedFolderCwd(), null);
context.setChatListView("history");
assert.deepEqual(chatListEl.children.map((item) => item.chatId), ["a2", "b1"]);

// The opened chat stays listed until another one is opened.
context.listedChats[1].unread = false;
context.currentChatId = "a2";
context.renderChatList();
context.renderChatList(true);
assert.deepEqual(chatListEl.children.map((item) => item.chatId), ["a2", "b1"]);
context.currentChatId = "c1";
context.renderChatList();
assert.deepEqual(chatListEl.children.map((item) => item.chatId), ["b1"]);

// Copying a chat needs every folder, even with the filter on.
const filteredPick = context.pickCopyDestination();
assert.equal(chatListEl.children.length, 4);
assert.equal(unreadFilterBtn.hidden, true);
chatListEl.children[0].children[2].listeners.click();
assert.equal(await filteredPick, null);
assert.deepEqual(chatListEl.children.map((item) => item.chatId), ["b1"]);

// Reading the last reply ends the filter and restores the folders as they were.
context.setChatListView("folders");
context.listedChats[2].unread = false;
context.renderChatList(true);
assert.equal(unreadFilterBtn.hidden, true);
assert.equal(unreadFilterBtn.classList.has("active"), false);
assert.deepEqual(shownFolders().map(([name, open]) => [name, open]),
  [["alfa", false], ["beta", false], ["gamma", true]]);
context.listedChats[2].unread = true;
context.renderChatList(true);
assert.equal(unreadFilterBtn.hidden, false);
assert.equal(shownFolders().length, 3);

context.listedChats = Array.from({ length: 25 }, (_, i) => chat(`u${i}`, "alfa", { unread: true }));
toggleFilter();
assert.equal(chatListEl.children[0].children.length, 26);
assert.match(html, /id="unreadFilterBtn"[^>]*hidden/);

console.log("Sidebar: cronologia, raggruppamento per cwd e chat fissate");
})().catch((error) => { console.error(error); process.exitCode = 1; });
