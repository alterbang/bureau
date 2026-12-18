const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
const { createEnsureCwdChat, directoryName, isDirectoryPickerCommand } =
  await import("../static/modules/directory-picker.js");
const { createChatSubmit } = await import("../static/modules/chat-submit.js");
assert.equal(isDirectoryPickerCommand("/cwd"), true);
assert.equal(isDirectoryPickerCommand("/CWD   "), true);
assert.equal(isDirectoryPickerCommand("/cwd /home/user/project"), false);
assert.equal(isDirectoryPickerCommand("/cwdx"), false);

const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
const sidebar = html.match(/<aside id="sidebar"[\s\S]*?<\/aside>/)?.[0] || "";
assert.doesNotMatch(sidebar, /projectPickerBtn|Scegli progetto/);
assert.match(html, /<dialog id="directoryPicker"/);

const setup = {
  window: { bureauI18n: { t: (_key, { provider }) =>
    `La selezione della directory non è disponibile per ${provider}.` } },
  currentChatId: null,
  pendingChatId: null,
  providerSelect: { value: "cli" },
  providerSupports: (provider) => provider !== "studio",
  providerDisplayName: (provider) => provider === "studio" ? "Copilot Studio" : provider,
  permissionModeSelects: [{ value: "agent" }],
  lastPermissionMode: "ask",
  showNotice: (message) => { setup.notice = message; },
  createNewChat: async (provider, mode) => {
    setup.createdChat = { provider, mode };
    setup.pendingChatId = "chat-created-for-cwd";
    return true;
  },
};
setup.ensureCwdChat = createEnsureCwdChat({
  ...setup,
  getCurrentChatId: () => setup.currentChatId,
  getPendingChatId: () => setup.pendingChatId,
  getLastPermissionMode: () => setup.lastPermissionMode,
});
  assert.equal(await setup.ensureCwdChat(), true);
  assert.deepEqual(
    JSON.parse(JSON.stringify(setup.createdChat)),
    { provider: "cli", mode: "agent" },
  );
  assert.equal(setup.pendingChatId, "chat-created-for-cwd");
  assert.equal(await setup.ensureCwdChat(), true);
  assert.deepEqual(
    JSON.parse(JSON.stringify(setup.createdChat)),
    { provider: "cli", mode: "agent" },
    "Una chat già pendente non va ricreata.",
  );

  setup.currentChatId = null;
  setup.pendingChatId = null;
  setup.providerSelect.value = "copilot";
  assert.equal(await setup.ensureCwdChat(), true);
  assert.equal(setup.createdChat.provider, "copilot");

  setup.pendingChatId = null;
  setup.providerSelect.value = "studio";
  assert.equal(await setup.ensureCwdChat(), false);
  assert.match(setup.notice, /non è disponibile per Copilot Studio/);

  const calls = [];
  const state = {
    currentChatId: null, pendingChatId: null, pendingChatProvider: "cli",
    providerAvailability: { cli: true }, attachedFiles: [], busy: false,
    permissionModeSaving: false, pendingPlan: false, lastPermissionMode: "agent",
  };
  const input = { value: "/cwd", focus() {} };
  const { submitChat } = createChatSubmit({
    state, input, window: { bureauI18n: { t: (key) => key } },
    document: { hidden: false }, settingsView: { hidden: true },
    statisticsView: { hidden: true }, chatProviders: new Map(),
    modelSelect: { value: "auto" }, reasoningSelect: { value: "" },
    permissionModeSelects: [{ value: "agent" }],
    attachmentPicker: {}, attachmentBtn: { setAttribute() {} }, messagesEl: { append() {} },
    currentChatJob: () => null, isCurrentChatBusy: () => false,
    ensureCwdChat: async () => { calls.push("ensure"); state.pendingChatId = "created"; return true; },
    isDirectoryPickerCommand,
    openDirectoryPicker: async () => { calls.push("picker"); },
    providerSupports: (_provider, capability) => capability === "working_directory",
    modelForSelection: (value) => value, autoTiersAvailable: () => false,
    reasoningControlsAvailable: () => false, selectedPermissions: () => ["all"],
    canUseMcpMentions: () => false, renderMcpServers() {}, updateChatBusyState() {},
    addMessage: () => ({ remove() {} }), autoResize() {}, renderAttachmentPreviews() {},
    createJobActivityElement: () => ({ remove() {} }), updateSlashSuggestions() {},
    sendCommand: async (text) => { calls.push(text); },
  });
  await submitChat({ preventDefault() {} });
  assert.deepEqual(calls, ["ensure", "picker"]);
  calls.length = 0;
  state.pendingChatId = null;
  input.value = "/cwd /home/project";
  await submitChat({ preventDefault() {} });
  assert.deepEqual(calls, ["ensure", "/cwd /home/project"]);

  assert.equal(directoryName("/home/utente/bureau"), "bureau");
  assert.equal(directoryName("C:\\progetti\\bureau\\"), "bureau");
  assert.equal(directoryName("/"), "/");
  assert.equal(directoryName("  "), null);
  assert.equal(directoryName(null), null);

  console.log("Comando /cwd: crea una chat CLI vuota prima di aprire il selettore o impostare il percorso");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
