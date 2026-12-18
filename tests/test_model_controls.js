const assert = require("node:assert/strict");

(async () => {
  const { createModelControls } = await import("../static/modules/model-controls.js");
  const select = {
    value: "auto", options: [{ value: "auto" }, { value: "gpt-test" }],
    listeners: {}, addEventListener(type, handler) { this.listeners[type] = handler; },
    append(option) { this.options.push(option); },
  };
  const reasoning = {
    value: "", listeners: {}, addEventListener(type, handler) { this.listeners[type] = handler; },
    replaceChildren() {}, append() {},
  };
  const values = new Map([["model-key", "auto"]]);
  const state = {
    autoTierCatalog: null, modelCatalogMetadata: {}, modelCatalogProvider: "copilot",
    reasoningCatalogAvailable: false, autoTierLoadError: null,
    modelUpdating: false, reasoningUpdating: false, currentChatId: null,
  };
  const controls = createModelControls({
    state, modelSelect: select, reasoningSelect: reasoning, reasoningSettings: {},
    providerSupports: () => false, activeChatProvider: () => "copilot",
    modelStorageKey: () => "model-key", document: { querySelectorAll: () => [] },
    localStorage: {
      getItem: (key) => values.get(key) || null,
      setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key),
    },
    window: { bureauI18n: { t: (key) => key } },
    AUTO_TIER_STORAGE_KEY: "tier", REASONING_EFFORT_STORAGE_KEY: "effort",
    FUSION_HIGH_SELECTION: "fusion-high", chatModels: new Map(),
    chatAutoTiers: new Map(), chatReasoningEfforts: new Map(),
  });
  assert.equal(controls.modelForSelection("fusion-high"), "auto");
  select.value = "gpt-test";
  await select.listeners.change();
  assert.equal(values.get("model-key"), "gpt-test");
  assert.equal(values.get("tier"), "");
  assert.equal(select.value, "gpt-test");
  state.modelCatalogProvider = "claude";
  state.reasoningCatalogAvailable = true;
  state.modelCatalogMetadata = {
    auto: { supported_reasoning_efforts: ["low", "high"] },
  };
  const claudeReasoning = {
    value: "", options: [], listeners: {},
    addEventListener(type, handler) { this.listeners[type] = handler; },
    replaceChildren() { this.options = []; },
    append(option) { this.options.push(option); },
  };
  const claudeControls = createModelControls({
    state, modelSelect: select, reasoningSelect: claudeReasoning, reasoningSettings: {},
    providerSupports: (provider, capability) => provider === "claude" && capability === "reasoning_effort",
    activeChatProvider: () => "claude", modelStorageKey: () => "claude-model",
    document: { querySelectorAll: () => [] },
    localStorage: {
      getItem: (key) => values.get(key) || null,
      setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key),
    },
    Option: function Option(text, value) { this.text = text; this.value = value; },
    window: { bureauI18n: { t: (key) => key } },
    AUTO_TIER_STORAGE_KEY: "tier", REASONING_EFFORT_STORAGE_KEY: "effort",
    FUSION_HIGH_SELECTION: "fusion-high", chatModels: new Map(),
    chatAutoTiers: new Map(), chatReasoningEfforts: new Map(),
  });
  select.value = "auto";
  claudeControls.syncReasoningControls();
  assert.equal(claudeReasoning.disabled, false);
  assert.deepEqual(claudeReasoning.options.map((option) => option.value), ["", "low", "high"]);
  claudeReasoning.value = "high";
  await claudeReasoning.listeners.change();
  assert.equal(values.get("effort:claude"), "high");
  assert.equal(values.get("effort"), undefined);
  console.log("Modelli: selezione salvata e mapping Fusion");
})().catch((error) => { console.error(error); process.exitCode = 1; });
