const assert = require("node:assert/strict");

function response(data, status = 200) {
  return { ok: status === 200, status, async json() { return data; } };
}

function browser(server, createChatListLoader) {
  const state = {
    calls: [], renders: [], failList: false, delayList: null,
    visible: false, read: [],
  };
  const notice = { textContent: "" };
  const context = {
    chatListRequest: 0,
    chatListLoad: null,
    permissionModeSavingChatId: null,
    currentChatId: "active",
    listedChats: [],
    chatModels: new Map(),
    chatProviders: new Map(),
    chatAutoTiers: new Map(),
    chatReasoningEfforts: new Map(),
    chatUsages: new Map(),
    chatPermissions: new Map(),
    chatModes: new Map(),
    chatPlans: new Map(),
    transientClaudeUsage: new Map(),
    providerSupports(provider, capability) {
      return (provider === "copilot" || provider === "cli")
        && capability === "model_catalog";
    },
    modelSelect: { value: "auto" },
    window: {
      location: { href: "" },
      bureauI18n: { t: (key) => key },
    },
    renderChatUsage() {},
    isChatVisible: () => state.visible,
    markChatRead: (chatId) => { state.read.push(chatId); },
    adoptRunningJob() {},
    setModelControls() {},
    renderChatList(preserveFolders) {
      state.renders.push({ ids: context.listedChats.map((chat) => chat.id), preserveFolders });
    },
    showNotice(message) { notice.textContent = message; },
    async readApiResponse(res) { return res.json(); },
    async fetch(url) {
      state.calls.push(url);
      assert.equal(url, "/api/chats");
      if (state.failList) return response({ error: "non disponibile" }, 503);
      const current = response(server.chats.map((chat) => ({ ...chat })));
      if (state.delayList) {
        const delay = state.delayList;
        state.delayList = null;
        await delay;
      }
      return current;
    },
  };
  state.context = context;
  state.notice = notice;
  Object.assign(context, createChatListLoader({
    ...context,
    nextChatListRequest: () => ++context.chatListRequest,
    getChatListRequest: () => context.chatListRequest,
    getChatListLoad: () => context.chatListLoad,
    setChatListLoad: (load) => { context.chatListLoad = load; },
    getCurrentChatId: () => context.currentChatId,
    getPermissionModeSavingChatId: () => context.permissionModeSavingChatId,
    setListedChats: (chats) => { context.listedChats = chats; },
  }));
  return state;
}

(async () => {
  const { createChatListLoader } = await import("../static/modules/chat-list-loader.js");
  const server = { chats: [{ id: "active", model: "auto" }] };
  const first = browser(server, createChatListLoader);
  const second = browser(server, createChatListLoader);
  for (const tab of [first, second]) {
    await tab.context.syncChatRevision("");
    assert.deepEqual(tab.renders.at(-1), { ids: ["active"], preserveFolders: true });
    await tab.context.syncChatRevision("");
    await tab.context.syncChatRevision(undefined);
    assert.equal(tab.calls.length, 1, "An unchanged revision must not reload the list");
  }

  server.chats.push({ id: "received", model: "auto" });
  for (const tab of [first, second]) {
    await tab.context.syncChatRevision("prima");
    assert.deepEqual(tab.renders.at(-1), {
      ids: ["active", "received"], preserveFolders: true,
    });
    assert.equal(tab.context.currentChatId, "active");
  }

  server.chats.push({ id: "received-2" });
  first.failList = true;
  await first.context.syncChatRevision("seconda");
  assert.equal(first.notice.textContent, "non disponibile");
  first.failList = false;
  await first.context.syncChatRevision("seconda");
  assert.deepEqual(first.renders.at(-1).ids, ["active", "received", "received-2"]);

  let releaseOldRequest;
  first.delayList = new Promise((resolve) => { releaseOldRequest = resolve; });
  const olderRequest = first.context.syncChatRevision("terza");
  server.chats.push({ id: "received-3" });
  await first.context.syncChatRevision("quarta");
  releaseOldRequest();
  await olderRequest;
  assert.deepEqual(first.renders.at(-1).ids,
    ["active", "received", "received-2", "received-3"]);
  const calls = first.calls.length;
  await first.context.syncChatRevision("quarta");
  assert.equal(first.calls.length, calls, "An older load must not restore its revision");

  const unreadServer = {
    chats: [{ id: "active", unread: true }, { id: "other", unread: true }],
  };
  const reader = browser(unreadServer, createChatListLoader);
  await reader.context.loadChatList();
  assert.deepEqual(reader.read, [], "A hidden chat must stay unread");
  assert.equal(reader.context.listedChats[0].unread, true);
  reader.visible = true;
  await reader.context.loadChatList();
  assert.deepEqual(reader.read, ["active"]);
  assert.deepEqual(reader.context.listedChats.map((chat) => chat.unread), [false, true]);

  console.log("Trasferimento chat: aggiornamento automatico e concorrenza verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
