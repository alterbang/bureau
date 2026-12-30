const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8").replace(/\r\n/g, "\n");
const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
const functionSource = (name) => source.match(
  new RegExp(`(?:async )?function ${name}\\([^\\n]*\\{\\n[\\s\\S]*?\\n\\}`),
)[0];

const noop = () => {};
const helpers = Object.fromEntries([
  "setSearchVisible", "setScheduleVisible", "renderChatHeaderTitle", "clearTransientClaudeUsage",
  "clearSelectedFolder", "clearBranchNotice", "setProviderControls", "loadUsageStatus",
  "loadClaudeTurnSettings", "syncPermissions", "savedProviderModel", "setModelControls",
  "loadChatBranch", "renderMcpServers", "updateChatBusyState", "renderChatUsage",
  "storeVisibleJobState", "renderChatMessages", "renderPendingRelease", "renderActiveJobProgress",
  "loadChatQueue", "loadChatList", "persistActiveJobs", "recoverPendingRewind",
].map((name) => [name, noop]));

function createContext(overrides) {
  const element = () => ({ hidden: false, classList: { add: noop, toggle: noop }, setAttribute: noop });
  const body = {};
  const document = { body, activeElement: body };
  const values = {
    ...helpers, document, focused: 0,
    input: { focus() { values.focused += 1; } },
    settingsView: element(), statisticsView: element(), chatView: element(),
    settingsBtn: element(), sidebar: element(),
    window: { bureauI18n: { t: (key) => key }, location: {} },
    sessionStorage: { getItem: () => null, setItem: noop, removeItem: noop },
    chatOpenRequest: 0, currentChatId: null, permissionModeSavingChatId: null,
    chatProviders: new Map(), chatModes: new Map(), chatModels: new Map(), chatPlans: new Map(),
    staleChats: new Set(), activeJobs: new Map(), notices: [],
    showNotice: (message) => values.notices.push(message),
    providerDefinition: () => ({ modes: ["default"] }), providerSupports: () => true,
    loadChatRewindPoints: async () => new Set(),
    fetch: async () => ({
      ok: true, status: 200, json: async () => [],
      headers: { get: (name) => (name === "X-Bureau-Provider" ? "copilot" : "default") },
    }),
    ...overrides,
  };
  return vm.createContext(values);
}

(async () => {
  assert.doesNotMatch(html, /<textarea id="input"[^>]*\sautofocus/);

  const context = createContext();
  vm.runInContext(["showSettings", "openChat"].map(functionSource).join("\n"), context);
  assert.equal(await context.openChat("existing"), true);
  assert.equal(await context.openChat("existing", true), true);
  assert.deepEqual(context.notices, []);
  assert.equal(context.focused, 0, "Opening an existing chat must not focus the composer");
  context.showSettings(false);
  assert.equal(context.focused, 1, "New chats and closed views still focus the composer");

  async function restore({ stored, active }) {
    const opened = [];
    const restored = createContext({
      openChat: async (id) => { opened.push(id); return true; },
      sessionStorage: {
        getItem: (key) => (key === "copilot-current-chat" ? stored : null),
        setItem() {}, removeItem() {},
      },
    });
    if (active) restored.document.activeElement = active;
    vm.runInContext(functionSource("restoreChat"), restored);
    await restored.restoreChat();
    assert.deepEqual(restored.notices, []);
    return { opened, focused: restored.focused };
  }
  assert.deepEqual(await restore({ stored: "existing" }), { opened: ["existing"], focused: 0 });
  assert.deepEqual(await restore({ stored: null }), { opened: [], focused: 1 });
  assert.deepEqual(
    await restore({ stored: null, active: {} }), { opened: [], focused: 0 },
    "Startup must not take focus from another control",
  );
  console.log("Composer focus: existing chats, new chats, and startup verified.");
})().catch((error) => { console.error(error); process.exitCode = 1; });
