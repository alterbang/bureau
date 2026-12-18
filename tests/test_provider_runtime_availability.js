const assert = require("node:assert/strict");

(async () => {
  const { createProviderSettings } = await import("../static/modules/provider-settings.js");
  const state = {
    providerToggles: [
      { dataset: { providerEnabled: "copilot" }, checked: false, disabled: true },
      { dataset: { providerEnabled: "claude" }, checked: false, disabled: true },
    ],
    providerAvailability: null, configuredProviders: null, providerSettingsBusy: false,
    currentChatId: null, pendingChatId: null, lastPermissionMode: "ask",
    providerDefinitions: new Map([
      ["copilot", { label: "GitHub Copilot" }],
      ["claude", { label: "Anthropic Claude" }],
    ]),
  };
  const providerSelect = {
    value: "copilot", disabled: false,
    options: [
      { value: "copilot", hidden: false, disabled: false },
      { value: "claude", hidden: false, disabled: false },
    ],
  };
  const providersSettingsStatus = { textContent: "" };
  const { applyProviderAvailability } = createProviderSettings({
    state, providerSelect, providersSettingsStatus, newChatBtn: {},
    document: { addEventListener() {} }, updateChatBusyState() {},
    window: { bureauI18n: { t: (key, parameters = {}) => ({
      "settings.providers.restartRequired": "Provider attivo dopo il riavvio di Bureau.",
      "settings.providers.providerUnavailable": `${parameters.provider}: ${parameters.status}`,
    })[key] } },
  });
  applyProviderAvailability(
    { copilot: true, claude: true },
    { copilot: { state: "loaded" }, claude: { state: "restart_required" } },
  );
  assert.deepEqual(state.providerAvailability, { copilot: true, claude: false });
  assert.deepEqual(state.configuredProviders, { copilot: true, claude: true });
  assert.deepEqual(state.providerToggles.map((toggle) => toggle.checked), [true, true]);
  assert.equal(providerSelect.options[1].disabled, true);
  assert.match(providersSettingsStatus.textContent, /Anthropic Claude.*riavvio/);
  console.log("Stato moduli e disponibilità runtime provider verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
