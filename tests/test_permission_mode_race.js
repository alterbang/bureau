const assert = require("node:assert/strict");

let handler;
let finishSave;
let finishList;
let saved;
const select = {
  value: "ask", disabled: false,
  addEventListener(_name, fn) { handler = fn; },
};
const chat = { id: "chat-1", provider: "cli", mode: "ask", permissions: [], model: "auto" };
const context = {
  window: { bureauI18n: { t: (key) => key } },
  permissionModeSelects: [select], currentChatId: null, pendingChatId: "chat-1",
  pendingChatProvider: "cli", providerSelect: { value: "cli" },
  lastPermissionMode: "ask", permissionModeSaving: false, permissionModeSavingChatId: null,
  chatListRequest: 0, chatListLoad: null,
  chatModes: new Map([["chat-1", "ask"]]), chatProviders: new Map([["chat-1", "cli"]]),
  chatModels: new Map(), chatAutoTiers: new Map(), chatReasoningEfforts: new Map(),
  chatUsages: new Map(), chatPlans: new Map(), transientClaudeUsage: new Map(),
  modelSelect: { value: "auto" },
  providerSupports: (provider, capability) => capability === "permissions" && provider !== "studio",
  listedChats: [], showNotice() {}, updateChatBusyState() {}, renderChatUsage() {},
  adoptRunningJob() {}, renderChatList() {}, setModelControls() {},
  jsonRequest: (url, method, data) => {
    saved = { url, method, data };
    return new Promise((resolve, reject) => { finishSave = { resolve, reject }; });
  },
  fetch: () => new Promise((resolve) => { finishList = resolve; }),
};
const listResponse = () => ({ status: 200, ok: true, json: async () => [chat] });

(async () => {
  const { createChatListLoader } = await import("../static/modules/chat-list-loader.js");
  const { initializePermissionMode } = await import("../static/modules/permission-mode.js");
  const { createChatPermissions } = await import("../static/modules/chat-permissions.js");
  Object.assign(context, createChatPermissions({
    permissionModeSelects: [select],
    setLastPermissionMode: (mode) => { context.lastPermissionMode = mode; },
  }));
  initializePermissionMode({ ...context, state: context });
  Object.assign(context, createChatListLoader({
    ...context,
    fetch: (...args) => context.fetch(...args),
    nextChatListRequest: () => ++context.chatListRequest,
    getChatListRequest: () => context.chatListRequest,
    getChatListLoad: () => context.chatListLoad,
    setChatListLoad: (load) => { context.chatListLoad = load; },
    getCurrentChatId: () => context.currentChatId,
    getPermissionModeSavingChatId: () => context.permissionModeSavingChatId,
    setListedChats: (chats) => { context.listedChats = chats; },
  }));
  const oldList = context.loadChatList();
  select.value = "agent";
  const change = handler();
  assert.equal(saved.url, "/api/chats/chat-1/permissions");
  assert.equal(saved.data.mode, "agent");
  assert.deepEqual(saved.data.permissions, ["all"]);
  assert.equal(select.disabled, true);
  finishList(listResponse());
  assert.equal(await oldList, null);
  assert.equal(context.chatModes.get("chat-1"), "agent");

  const duringSave = context.loadChatList();
  finishList(listResponse());
  await duringSave;
  assert.equal(context.chatModes.get("chat-1"), "agent");
  finishSave.resolve({});
  await change;
  assert.equal(select.disabled, false);
  assert.equal(context.chatModes.get("chat-1"), "agent");

  context.currentChatId = "chat-1";
  context.pendingChatId = null;
  select.value = "ask";
  const failedChange = handler();
  context.currentChatId = "chat-2";
  select.value = "agent";
  finishSave.reject(new Error("salvataggio fallito"));
  await failedChange;
  assert.equal(context.chatModes.get("chat-1"), "agent");
  assert.equal(select.value, "agent");

  // All'avvio restoreChat e il controllo trasferimenti caricano la lista
  // insieme: la chiamata superata deve attendere quella più recente.
  context.chatModes.delete("chat-1");
  const firstFetch = [];
  context.fetch = () => new Promise((resolve) => { firstFetch.push(resolve); });
  const restoring = context.loadChatList();
  const transfer = context.loadChatList(true);
  firstFetch[0](listResponse());
  await Promise.resolve();
  assert.equal(context.chatModes.has("chat-1"), false);
  firstFetch[1]({ status: 200, ok: true, json: async () => [{ ...chat, mode: "agent", permissions: ["all"] }] });
  assert.equal(await restoring, true);
  assert.equal(await transfer, true);
  assert.equal(context.chatModes.get("chat-1"), "agent");
  context.fetch = async () => { throw new TypeError("offline"); };
  assert.equal(await context.loadChatList(), false);
  assert.equal(context.chatModes.get("chat-1"), "agent");
  console.log("Modalità: chat pendente salvata e risposte obsolete ignorate");
})().catch((error) => { console.error(error); process.exitCode = 1; });
