const assert = require("node:assert/strict");
const fs = require("node:fs");
const translations = JSON.parse(fs.readFileSync("bureau/locales/it.json", "utf8"));
const html = fs.readFileSync("static/index.html", "utf8");
const ids = ["copilot", "studio", "claude", "codex", "antigravity"];
const labels = ["GitHub Copilot", "Copilot Studio", "Anthropic Claude", "OpenAI Codex", "Google Antigravity"];
const comparisonLabels = ["GitHub Copilot", "Claude", "Codex", "Antigravity", "Copilot Studio"];
const providers = ids.map((id, index) => ({
  id, label: labels[index], icon: `${id}.svg`,
  legacy_ids: id === "copilot" ? ["cli"] : [],
  short_label: ["claude", "codex", "antigravity"].includes(id)
    ? { claude: "Claude", codex: "Codex", antigravity: "Antigravity" }[id] : null,
  modes: id === "copilot" ? ["ask", "agent", "plan", "autopilot"]
    : ["studio", "antigravity"].includes(id) ? ["agent"]
      : id === "claude" ? ["ask", "agent", "plan"] : ["ask", "agent"],
  mode_labels: id === "codex" ? { ask: "Ask (sola lettura)" } : {},
  statistics: id === "copilot" ? ["local", "model_prices"]
    : id === "codex" ? ["codex_account"] : [],
  capabilities: id === "studio" ? ["rename"]
    : ["permissions", "images", "text_files", "model_catalog",
      "working_directory",
      ...(id === "claude" ? [] : ["image_generation"]),
      ...(id === "copilot" ? ["image_generation_quality", "copilot_sdk_runner"] : []),
      ...(id === "copilot" || id === "claude" ? ["plan"] : []),
      ...(id === "claude" ? ["rewind_fork"] : [])],
}));
class TestOption {
  constructor(text, value) { this.text = text; this.value = value; this.disabled = false; }
}
function element(tag) {
  return {
    tag, children: [], dataset: {}, listeners: {}, attributes: {},
    setAttribute(name, value) { this.attributes[name] = value; },
    addEventListener(type, callback) {
      this.listeners[type] = callback;
      if (type === "change") this.change = callback;
    },
    append(...items) { this.children.push(...items); },
    appendChild(item) { this.children.push(item); },
    replaceChildren(...items) { this.children = items; },
    querySelectorAll() {
      return this.children.flatMap((child) => child.children.filter((item) => item.dataset?.providerEnabled));
    },
    get text() {
      return this.textContent ?? this.children.map((child) => child.text).join("");
    },
  };
}
const tiles = element("div");
const modeSelect = element("select");
modeSelect.replaceChildren = function replaceChildren(...items) {
  this.children = items;
  this.options = items;
  this.value = "";
};
const providerSelect = {
  value: "copilot", options: [], disabled: true,
  replaceChildren(...items) {
    this.options = items;
    this.value = items[0]?.value || "";
  },
};
const newChatBtn = { disabled: true };
const status = { textContent: "" };
const comparison = element("table");
const statisticsButtons = element("div");
const capabilityLogos = ["bureau_mcp", "plan"].map((providerCapability) => {
  const logos = element("span");
  logos.dataset = { providerCapability };
  return logos;
});
let saved = Object.fromEntries(ids.map((id) => [id, true]));
let failure = null;
const requests = [];
let context;
context = {
  window: { bureauI18n: { t: (key, parameters = {}) => key === "providers.comparison.feature"
      ? "Funzionalità" : key === "settings.providers.loadError"
        ? `Impossibile caricare i provider: ${parameters.error}`
        : key === "settings.providers.saveError"
          ? `Impossibile salvare: ${parameters.error}`
          : key === "settings.status.saving" ? "Salvataggio..."
            : key === "settings.status.saved" ? "Impostazione salvata."
              : translations[key] || key } },
  document: {
    getElementById: (id) => id === "providerComparison" ? comparison
      : id === "providerTiles" ? tiles
        : id === "providerStatisticsButtons" ? statisticsButtons : status,
    createElement: element,
    querySelectorAll: (selector) => selector === "[data-provider-capability]" ? capabilityLogos : [],
    addEventListener() {},
  },
  Option: TestOption,
  providerDefinitions: new Map(),
  providerAliases: new Map(),
  providerToggles: [], providerAvailability: null,
  configuredProviders: null, providerSettingsBusy: false,
  providerDefinition(id) {
    return context.providerDefinitions.get(context.providerAliases.get(id) || id) || null;
  },
  providerSupports(id, capability) {
    return Boolean(context.providerDefinition(id)?.capabilities.includes(capability));
  },
  providerSelect, newChatBtn,
  modelSelect: { disabled: true },
  modelCatalogProvider: null,
  modelCatalogReadyProvider: null,
  permissionModeSelects: [modeSelect],
  permissionModeSaving: false,
  reasoningSettings: { hidden: true },
  attachmentBtn: { hidden: false, setAttribute() {} },
  attachmentPicker: { hidden: false },
  attachedFiles: [],
  renderAttachmentPreviews() {},
  loadModels(provider) { context.modelCatalogProvider = provider; },
  currentChatId: null, pendingChatId: null, pendingChatProvider: "copilot",
  lastPermissionMode: "agent",
  updateChatBusyState() {},
  setModeSelection() {},
  showNotice(message) { context.notice = message; },
  async jsonRequest(url, method, data) {
    requests.push([url, method]);
    if (failure) throw new Error(failure);
    if (url === "/api/providers") return { providers };
    if (method === "PUT") saved[data.provider] = data.enabled;
    return {
      providers: { ...saved },
      module_status: Object.fromEntries(ids.map((id) => [
        id, { state: saved[id] ? "loaded" : "disabled" },
      ])),
    };
  },
  openStatistics(provider) { context.openedStatisticsProvider = provider; },
};

(async () => {
  const { createProviderSettings, providerDisplayName } =
    await import("../static/modules/provider-settings.js");
  context.providerDisplayName = (id) => providerDisplayName(id, context.providerDefinition);
  Object.assign(context, createProviderSettings({
    ...context, state: context, providersSettingsStatus: status,
    onSummary: (text) => { context.summary = text; },
    loadModels: (provider) => context.loadModels(provider),
  }));
  await context.loadProviderCatalog();
  const toggles = context.providerToggles;
  const options = providerSelect.options;
  assert.match(html, /<div id="providerTiles" class="settings-list"><\/div>/);
  assert.match(html, /id="providerComparison"[^>]*aria-labelledby="providerComparisonTitle"/);
  assert.deepEqual(Array.from(toggles, (toggle) => toggle.dataset.providerEnabled), ids);
  assert.deepEqual(Array.from(options, (option) => option.value), ids);
  assert.deepEqual(Array.from(options, (option) => option.text),
    ["GitHub Copilot", "Copilot Studio", "Claude", "Codex", "Antigravity"]);
  assert.deepEqual(capabilityLogos.map((logos) => logos.children.map((logo) => logo.alt)),
    [[], ["GitHub Copilot", "Anthropic Claude"]], "Logos follow the declared capabilities");
  assert.deepEqual(Array.from(statisticsButtons.children, (button) => button.textContent),
    ["GitHub Copilot", "Codex"]);
  assert.deepEqual(Array.from(statisticsButtons.children, (button) => button.dataset.statisticsProvider),
    ["copilot", "codex"]);
  statisticsButtons.children[1].listeners.click();
  assert.equal(context.openedStatisticsProvider, "codex");
  assert.deepEqual(Array.from(ids, (id) => context.providerDisplayName(id)),
    ["GitHub Copilot", "Copilot Studio", "Claude", "Codex", "Antigravity"]);
  assert.deepEqual(Array.from(tiles.children, (tile) => tile.children[1].children[0].textContent), labels);
  assert.deepEqual(Array.from(tiles.children, (tile) => tile.children[1].children[1].id),
    ids.map((id) => `${id}ProviderStatus`));
  const [head, ...groups] = comparison.children;
  assert.deepEqual(Array.from(head.children[0].children, (cell) => cell.text),
    ["Funzionalità", ...comparisonLabels]);
  assert.deepEqual(groups.map((group) => group.children[0].children[0].textContent),
    ["Modalità", "Durante il turno", "File e immagini", "Sessione", "Modelli"]);
  function comparisonRow(label) {
    return groups.flatMap((group) => group.children.slice(1))
      .find((row) => row.children[0].textContent === label);
  }
  assert.deepEqual(Array.from(comparisonRow("Autopilot").children.slice(1),
    (cell) => cell.textContent), ["✓", "-", "-", "-", "-"]);
  assert.deepEqual(Array.from(comparisonRow("Plan").children.slice(1),
    (cell) => cell.textContent), ["✓", "✓", "-", "-", "-"]);
  // The rows that every provider shares are the ones the filter hides.
  assert.equal(comparisonRow("Plan").className, "is-different");
  assert.equal(comparisonRow("Agent").className, undefined);
  assert.deepEqual(Array.from(comparisonRow("Piano").children.slice(1),
    (cell) => cell.textContent), ["✓", "✓", "-", "-", "-"]);
  assert.equal(comparisonRow("Copilot SDK runner"), undefined);
  assert.equal(comparisonRow("rewind_fork"), undefined);
  assert.deepEqual(Array.from(comparisonRow("Generazione immagini").children.slice(1),
    (cell) => cell.textContent), ["✓", "-", "✓", "✓", "-"]);
  const attachments = comparisonRow("Immagini allegate");
  assert.deepEqual(Array.from(attachments.children.slice(1),
    (cell) => cell.textContent), ["✓", "✓", "✓", "✓", "-"]);
  assert.match(attachments.children[1].className, /\bis-supported\b/);
  assert.doesNotMatch(attachments.children[5].className, /\bis-supported\b/);
  assert.equal(attachments.children[1].attributes["aria-label"], "Dichiarata");
  assert.equal(attachments.children[5].attributes["aria-label"], "Non dichiarata");
  assert.equal(attachments.children[0].scope, "row");
  assert.deepEqual(requests[0], ["/api/providers", "GET"]);
  assert.match(html, /<select id="providerSelect" aria-label="Provider" data-i18n-attr="aria-label=provider.label" disabled><\/select>/);
  assert.doesNotMatch(html, /embedded/);
  context.setProviderControls("copilot");
  assert.deepEqual(Array.from(modeSelect.options, (option) => option.value),
    ["ask", "agent", "plan", "autopilot"]);
  context.setProviderControls("antigravity");
  assert.deepEqual(Array.from(modeSelect.options, (option) => option.value), ["agent"]);
  assert.equal(modeSelect.disabled, false);
  assert.equal(context.attachmentBtn.hidden, false);
  modeSelect.value = "agent";
  context.setProviderControls("codex");
  assert.equal(modeSelect.value, "agent");
  context.setProviderControls("studio");
  assert.deepEqual(Array.from(modeSelect.options, (option) => option.value), ["agent"]);
  assert.equal(modeSelect.value, "agent");
  assert.equal(modeSelect.disabled, true);
  assert.equal(context.modelSelect.disabled, true);
  assert.equal(context.attachmentBtn.hidden, true);
  providerSelect.value = "copilot";
  await context.loadProviderSettings();
  assert.equal(newChatBtn.disabled, false);
  assert.ok(toggles.every((toggle) => toggle.checked && !toggle.disabled));
  assert.equal(context.summary, "GitHub Copilot, Copilot Studio, Claude, Codex, Antigravity");
  toggles[0].checked = false;
  await toggles[0].change();
  assert.equal(providerSelect.value, "studio");
  assert.equal(context.pendingChatProvider, "studio");
  assert.equal(options[0].disabled, true);
  assert.equal(options[0].hidden, true);
  assert.equal(options[1].hidden, false);
  assert.deepEqual(Array.from(head.children[0].children.slice(1), (cell) => cell.text),
    comparisonLabels);
  context.currentChatId = "existing";
  providerSelect.value = "copilot";
  toggles[1].checked = false;
  await toggles[1].change();
  assert.equal(providerSelect.value, "copilot");
  assert.equal(options[0].hidden, true);
  assert.equal(newChatBtn.disabled, true);
  for (const toggle of toggles.slice(2)) {
    toggle.checked = false;
    await toggle.change();
  }
  assert.equal(providerSelect.disabled, true);
  assert.ok(options.every((option) => option.hidden));
  assert.equal(context.summary, "Nessuno attivo");
  failure = "rete non disponibile";
  toggles[0].checked = true;
  await toggles[0].change();
  assert.equal(toggles[0].checked, false);
  assert.match(status.textContent, /rete non disponibile/);
  assert.equal(newChatBtn.disabled, true);
  failure = null;
  toggles[0].checked = true;
  await toggles[0].change();
  assert.equal(providerSelect.disabled, false);
  assert.equal(options[0].disabled, false);
  assert.equal(options[0].hidden, false);
  context.providerAvailability = null;
  failure = "caricamento fallito";
  await context.loadProviderSettings();
  assert.equal(newChatBtn.disabled, true);
  assert.match(context.notice, /caricamento fallito/);

  const newProvider = {
    id: "nuovo", label: "<Nuovo>", icon: "nuovo.svg",
    modes: ["speciale"],
    capabilities: ["nuova_funzione", "permissions", "images", "model_catalog"],
  };
  context.renderProviderCatalog([...providers, newProvider]);
  assert.equal(context.providerDefinition("cli").id, "copilot");
  context.setProviderControls("nuovo");
  assert.equal(modeSelect.value, "speciale");
  assert.equal(modeSelect.disabled, false);
  assert.equal(context.attachmentBtn.hidden, false);
  assert.equal(context.modelCatalogProvider, "nuovo");
  const newRows = comparison.children.slice(1).flatMap((group) => group.children);
  assert.equal(comparison.children.at(-1).children[0].children[0].textContent, "Altro");
  const newFeature = newRows.find((row) => row.children[0].textContent === "nuova_funzione");
  const newMode = newRows.find((row) => row.children[0].textContent === "speciale");
  assert.deepEqual(Array.from(newFeature.children.slice(1), (cell) => cell.textContent),
    ["-", "-", "-", "-", "✓", "-"]);
  assert.equal(newMode.children[5].textContent, "✓");
  assert.deepEqual(Array.from(comparison.children[0].children[0].children.slice(1),
    (cell) => cell.text),
  ["GitHub Copilot", "Claude", "Codex", "Antigravity", "<Nuovo>", "Copilot Studio"]);

  const { createSlashSuggestions } = await import("../static/modules/slash-suggestions.js");
  const input = element("input");
  const suggestions = element("div");
  const selector = { value: "copilot" };
  const { updateSlashSuggestions } = createSlashSuggestions({
    window: { ...context.window, matchMedia: () => ({ matches: false }) },
    input, slashSuggestions: suggestions, slashBtn: element("button"), document: context.document,
    providerDefinition: () => null,
    canUseMcpMentions: () => false, getCurrentChatId: () => null,
    getPendingChatId: () => null, providerSelect: selector,
    providerSupports: context.providerSupports,
  });
  function slashOptions(text) {
    input.value = text;
    input.selectionStart = text.length;
    updateSlashSuggestions();
    const list = suggestions.children[0]?.children[0];
    return (list?.children || []).map(({ children: [name] }) => name.textContent
      || name.children.map((part) => part.textContent ?? part).join(""));
  }
  assert.deepEqual(slashOptions("/im"), ["/image"]);
  assert.deepEqual(slashOptions("/image "), ["/image low", "/image medium", "/image high"]);
  for (const id of ["codex", "antigravity"]) {
    selector.value = id;
    assert.deepEqual(slashOptions("/im"), ["/image"]);
    assert.deepEqual(slashOptions("/image "), ["/image low", "/image medium", "/image high"]);
  }
  selector.value = "claude";
  assert.deepEqual(slashOptions("/im"), []);
  assert.deepEqual(slashOptions("/ba"), ["/badge"]);
  assert.deepEqual(slashOptions("/bu"), ["/bureau"]);
  selector.value = "studio";
  assert.deepEqual(slashOptions("/ba"), []);

  const { createChatSubmit } = await import("../static/modules/chat-submit.js");
  const submitContext = {
    window: { bureauI18n: { t: (key) => ({
      "chat.provider.disabled": "Provider disattivato: riattivalo nelle impostazioni per inviare messaggi.",
    })[key] || key } },
    currentChatId: null, pendingChatId: null, pendingChatProvider: "copilot",
    providerAvailability: { copilot: false },
    chatProviders: new Map(), input: { value: "" },
    showNotice: (message) => { submitContext.notice = message; },
  };
  Object.assign(submitContext, createChatSubmit({ ...submitContext, state: submitContext }));
  await submitContext.submitChat({ preventDefault() {} });
  assert.match(submitContext.notice, /Provider disattivato/);
  context.renderProviderCatalog([]);
  assert.equal(providerSelect.options.length, 0);
  assert.equal(tiles.children.length, 0);
  assert.equal(comparison.children.length, 0);
  submitContext.currentChatId = "existing";
  submitContext.chatProviders.set("existing", "claude");
  await submitContext.submitChat({ preventDefault() {} });
  assert.match(submitContext.notice, /Provider disattivato/);
  console.log("Impostazioni provider verificate");
})().catch((error) => { console.error(error); process.exitCode = 1; });
