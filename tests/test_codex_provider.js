const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const { createProviderSettings } = await import("../static/modules/provider-settings.js");
  const { createChatPermissions } = await import("../static/modules/chat-permissions.js");
  const { createProviderStatus } = await import("../static/modules/provider-status.js");
  const { createModelCatalog, modelStorageKey } = await import("../static/modules/model-catalog.js");
  const { loadChatRewindPoints } = await import("../static/modules/rewind-points.js");
  const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
  const modes = [0, 1].map(() => ({
    value: "agent", options: [],
    replaceChildren(...options) { this.options = options; this.value = ""; },
  }));
  const elements = { modelSettings: {}, codexProviderStatus: { textContent: "" } };
  const definitions = new Map([
    ["copilot", { id: "copilot", modes: ["ask", "agent", "autopilot"],
      capabilities: ["permissions", "model_catalog", "images", "text_files"],
      model_storage_key: "copilot-model" }],
    ["codex", { id: "codex", modes: ["ask", "agent", "on_request"],
      mode_labels: { ask: "Ask (sola lettura)", on_request: "Agent (chiedi approvazione)" },
      capabilities: ["permissions", "model_catalog", "images", "text_files"],
      model_storage_key: "codex-model" }],
    ["antigravity", { id: "antigravity", modes: ["agent"],
      capabilities: ["permissions", "model_catalog", "images"],
      model_storage_key: "antigravity-model" }],
  ]);
  const providerDefinition = (provider) =>
    definitions.get(provider === "cli" ? "copilot" : provider) || null;
  const providerSupports = (provider, capability) =>
    Boolean(providerDefinition(provider)?.capabilities.includes(capability));
  const state = {
    providerToggles: [], providerAvailability: null, configuredProviders: null,
    providerSettingsBusy: false, modelCatalogProvider: "codex", modelCatalogReadyProvider: "codex",
    currentChatId: null, permissionModeSaving: false, attachedFiles: [],
  };
  const window = {
    location: {},
    bureauI18n: { t: (key, parameters = {}) => ({
      "settings.updates.loading.codex": "Verifica Codex CLI...",
      "settings.codex.statusUnavailable": "Stato Codex non disponibile",
      "settings.codex.ready": `Codex pronto · login ${parameters.auth}.`,
      "settings.codex.unavailable": `Codex non disponibile: ${parameters.error}.`,
    })[key] },
  };
  const document = { getElementById: (id) => elements[id], addEventListener() {} };
  const Option = function Option(text, value) { this.text = text; this.value = value; };
  const providerSelect = { options: [] };
  const settings = createProviderSettings({
    state, document, window, Option, providerDefinition, providerSupports, providerSelect,
    newChatBtn: {}, permissionModeSelects: modes, modelSelect: { disabled: false },
    reasoningSettings: {}, attachmentBtn: { setAttribute() {} }, attachmentPicker: {},
    providersSettingsStatus: {}, updateChatBusyState() {}, renderAttachmentPreviews() {},
    loadModels() { throw new Error("Catalogo gia' caricato"); },
  });
  settings.setProviderControls("codex");
  settings.setModeSelection("codex", "autopilot");
  assert.equal(providerSelect.value, "codex");
  assert.equal(modelStorageKey("codex", providerDefinition), "codex-model");
  for (const mode of modes) {
    assert.equal(mode.value, "agent");
    assert.deepEqual(mode.options.map((option) => option.value), ["ask", "agent", "on_request"]);
    assert.equal(mode.options[0].text, "Ask (sola lettura)");
    assert.equal(mode.options[2].text, "Agent (chiedi approvazione)");
  }
  const permissions = createChatPermissions({
    permissionModeSelects: modes, setLastPermissionMode: (mode) => { state.lastPermissionMode = mode; },
  });
  permissions.syncPermissions("on_request");
  assert.deepEqual(permissions.selectedPermissions(), []);
  assert.equal(state.lastPermissionMode, "on_request");
  assert.ok(modes.every((mode) => mode.value === "on_request"));
  state.modelCatalogProvider = "cli";
  settings.setProviderControls("cli");
  assert.deepEqual(modes[0].options.map((option) => option.value), ["ask", "agent", "autopilot"]);
  state.modelCatalogProvider = "antigravity";
  settings.setProviderControls("antigravity");
  settings.setModeSelection("antigravity", "ask");
  assert.equal(modelStorageKey("antigravity", providerDefinition), "antigravity-model");
  assert.equal(modes[0].value, "agent");

  let selectedTier;
  const { loadModels } = createModelCatalog({
    state, window, Option, providerDefinition,
    isCopilotProvider: (provider) => providerSupports(provider, "auto_tier_catalog"),
    savedProviderModel: () => "auto",
    jsonRequest: async () => ({ models: ["auto", "gemini-test"] }),
    localStorage: { getItem: () => "hydrafusion" }, AUTO_TIER_STORAGE_KEY: "tier",
    modelSelect: { replaceChildren() {}, append() {} }, autoTiersAvailable: () => false,
    modelSelectionForChat: (model) => model,
    setModelControls: (_model, _chat, tier) => { selectedTier = tier; },
    syncReasoningControls() {}, showNotice() {}, chatModels: new Map(), chatAutoTiers: new Map(),
  });
  await loadModels("antigravity");
  assert.equal(selectedTier, "");

  const rendered = [];
  const { loadModels: loadLabelledModels } = createModelCatalog({
    state, window, Option, providerDefinition,
    isCopilotProvider: () => false, savedProviderModel: () => "sonnet",
    jsonRequest: async () => ({
      models: ["auto", "sonnet", "plain"],
      model_options: { sonnet: { label: "Sonnet Test" } },
    }),
    localStorage: { getItem: () => null }, AUTO_TIER_STORAGE_KEY: "tier",
    modelSelect: { replaceChildren() {}, append: (option) => rendered.push(option) },
    autoTiersAvailable: () => false, modelSelectionForChat: (model) => model,
    setModelControls() {}, syncReasoningControls() {}, showNotice() {},
    chatModels: new Map(), chatAutoTiers: new Map(),
  });
  await loadLabelledModels("claude");
  assert.deepEqual(rendered.slice(1).map((option) => [option.value, option.text]),
    [["sonnet", "Sonnet Test"], ["plain", "plain"]]);

  let fetch = async () => ({
    ok: true, status: 200, data: { available: true, version: "codex-cli test", auth_method: "chatgpt" },
  });
  const readApiResponse = async (response) => response.data;
  const { loadCodexSettings } = createProviderStatus({
    document, window, fetch: (...args) => fetch(...args), readApiResponse,
  });
  await loadCodexSettings();
  assert.match(elements.codexProviderStatus.textContent, /Codex pronto.*chatgpt/);
  fetch = async () => ({ ok: true, status: 200, data: { available: false, error: "Esegui codex login" } });
  await loadCodexSettings();
  assert.match(elements.codexProviderStatus.textContent, /Esegui codex login/);
  fetch = async () => { throw new Error("Rete assente"); };
  await loadCodexSettings();
  assert.equal(elements.codexProviderStatus.textContent, "Rete assente");
  fetch = async () => ({ ok: true, data: { points: [{ event_id: "user:2" }] } });
  assert.deepEqual(await loadChatRewindPoints("codex-chat", { fetch, window, readApiResponse }),
    new Set(["user:2"]));
  fetch = async () => ({ ok: false, status: 409, data: { error: "Codex occupato" } });
  await assert.rejects(loadChatRewindPoints("codex-chat", { fetch, window, readApiResponse }),
    /Codex occupato/);
  assert.match(html, /<select id="providerSelect" aria-label="Provider" data-i18n-attr="aria-label=provider.label" disabled><\/select>/);
  console.log("Codex: catalogo separato, permessi, modalita' e stato CLI");
})().catch((error) => { console.error(error); process.exitCode = 1; });
