const assert = require("node:assert/strict");

function response(data, status = 200) {
  return { ok: status === 200, status, async json() { return data; } };
}

function browser(server, createChatListLoader, watchChatTransfers) {
  const state = {
    calls: [], renders: [], intervals: [], documentEvents: {}, windowEvents: {},
    failList: false, failRevision: false, delayList: null, errors: [],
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
    chatNotice: notice,
    document: {
      hidden: false,
      addEventListener(name, callback) { state.documentEvents[name] = callback; },
    },
    window: {
      location: { href: "" },
      addEventListener(name, callback) { state.windowEvents[name] = callback; },
      bureauI18n: { t: (key, parameters = {}) => ({
        "chat.transfer.invalidRevision": "stato dei trasferimenti non valido",
        "chat.transfer.listUnavailable": "lista chat non disponibile",
        "chat.transfer.refreshFailed": `Aggiornamento lista chat: ${parameters.error}`,
      })[key] || key },
    },
    console: { error(message) { state.errors.push(message); } },
    setInterval(callback, delay) { state.intervals.push({ callback, delay }); },
    renderChatUsage() {},
    adoptRunningJob() {},
    setModelControls() {},
    renderChatList(preserveFolders) {
      state.renders.push({ ids: context.listedChats.map((chat) => chat.id), preserveFolders });
    },
    showNotice(message) { notice.textContent = message; },
    async readApiResponse(res) { return res.json(); },
    async fetch(url, options) {
      state.calls.push({ url, options });
      if (url === "/api/chat-transfers/revision") {
        if (state.failRevision) throw new Error("rete non disponibile");
        return response({ revision: server.revision });
      }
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
  watchChatTransfers({
    checkChatTransferUpdates: context.checkChatTransferUpdates,
    document: context.document, window: context.window, setInterval: context.setInterval,
  });
  return state;
}

const tick = () => new Promise((resolve) => setImmediate(resolve));

(async () => {
  const { createChatListLoader, watchChatTransfers } =
    await import("../static/modules/chat-list-loader.js");
  const server = { revision: "", chats: [{ id: "active", model: "auto" }] };
  const first = browser(server, createChatListLoader, watchChatTransfers);
  const second = browser(server, createChatListLoader, watchChatTransfers);
  await tick();
  for (const tab of [first, second]) {
    assert.equal(tab.intervals.length, 1);
    assert.equal(tab.intervals[0].delay, 5000);
    assert.equal(tab.calls[0].options.cache, "no-store");
    assert.deepEqual(tab.renders.at(-1), { ids: ["active"], preserveFolders: true });
    await tab.intervals[0].callback();
    assert.equal(tab.renders.length, 1);
  }

  server.revision = "prima";
  server.chats.push({ id: "received", model: "auto" });
  await Promise.all([first.intervals[0].callback(), second.intervals[0].callback()]);
  for (const tab of [first, second]) {
    assert.deepEqual(tab.renders.at(-1), {
      ids: ["active", "received"], preserveFolders: true,
    });
    assert.equal(tab.context.currentChatId, "active");
  }

  first.context.document.hidden = true;
  server.revision = "seconda";
  server.chats.push({ id: "received-2" });
  await first.intervals[0].callback();
  assert.equal(first.renders.length, 2);
  first.context.document.hidden = false;
  await first.documentEvents.visibilitychange();
  assert.deepEqual(first.renders.at(-1).ids, ["active", "received", "received-2"]);

  server.revision = "terza";
  server.chats.push({ id: "received-3" });
  first.failList = true;
  await first.intervals[0].callback();
  assert.match(first.notice.textContent, /lista chat non disponibile/);
  first.failList = false;
  await first.intervals[0].callback();
  assert.deepEqual(first.renders.at(-1).ids,
    ["active", "received", "received-2", "received-3"]);
  assert.equal(first.notice.textContent, "");

  first.failRevision = true;
  await first.intervals[0].callback();
  assert.match(first.notice.textContent, /rete non disponibile/);
  const errorCount = first.errors.length;
  await first.intervals[0].callback();
  assert.equal(first.errors.length, errorCount);
  first.context.showNotice("Avviso indipendente");
  first.failRevision = false;
  await first.intervals[0].callback();
  assert.equal(first.notice.textContent, "Avviso indipendente");

  let releaseOldRequest;
  first.delayList = new Promise((resolve) => { releaseOldRequest = resolve; });
  const olderRequest = first.context.loadChatList();
  server.revision = "quarta";
  server.chats.push({ id: "received-4" });
  await first.windowEvents.online();
  releaseOldRequest();
  assert.equal(await olderRequest, true);
  assert.deepEqual(first.renders.at(-1).ids,
    ["active", "received", "received-2", "received-3", "received-4"]);

  console.log("Trasferimento chat: aggiornamento automatico e concorrenza verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
