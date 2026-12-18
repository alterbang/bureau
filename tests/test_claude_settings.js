const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
assert.match(html, /<select id="providerSelect" aria-label="Provider" data-i18n-attr="aria-label=provider.label" disabled><\/select>/);
assert.match(html, /id="copilotSdkStatus"/);
assert.match(html, /id="claudeSdkStatus"/);
assert.doesNotMatch(html, /id="appRevisionStatus"/);
assert.doesNotMatch(html, /sessionsSettingsTitle/);

function setup(response, createProviderStatus) {
  const statuses = Object.fromEntries(
    ["copilotSdkStatus", "claudeSdkStatus"]
      .map((id) => [id, { textContent: "" }]),
  );
  const context = {
    document: { getElementById: (id) => statuses[id] },
    window: {
      location: {},
      bureauI18n: { t: (key, parameters = {}) => ({
        "settings.updates.loading.copilot": "Verifica Copilot SDK...",
        "settings.updates.loading.claude": "Verifica Claude Agent SDK...",
        "settings.sdk.statusUnavailable": "Stato SDK non disponibile",
        "settings.sdk.copilotReady": "Copilot SDK pronto.",
        "settings.sdk.copilotUnavailable": `Copilot SDK non disponibile: ${parameters.error}.`,
        "settings.sdk.apiKeyConfigured": "ANTHROPIC_API_KEY configurata",
        "settings.sdk.login": `login ${parameters.method}`,
        "settings.sdk.claudeCodeLogin": "login Claude Code",
        "settings.sdk.claudeReady": `Claude Agent SDK pronto · ${parameters.auth}.`,
        "settings.sdk.claudeUnavailable": `Claude Agent SDK non disponibile: ${parameters.error}.`,
        "settings.sdk.accessError": ` Accesso: ${parameters.error}.`,
      })[key] },
    },
    readApiResponse: async (res) => res.data,
    fetch: async () => {
      if (response instanceof Error) throw response;
      return response;
    },
  };
  return { context: createProviderStatus(context), statuses };
}

(async () => {
  const { createProviderStatus } = await import("../static/modules/provider-status.js");
  let { context, statuses } = setup({
    ok: true, status: 200,
    data: {
      copilot_available: true, copilot_sdk_version: "1.0.34",
      copilot_runtime_version: "1.0.105",
      sdk_available: true, sdk_version: "0.2.182",
      auth_method: "claude.ai", api_key_override: false,
      revision: "a".repeat(40), revision_date: "2026-11-03T20:30:00+00:00",
    },
  }, createProviderStatus);
  await context.loadClaudeSettings();
  assert.equal(statuses.copilotSdkStatus.textContent,
    "Copilot SDK pronto.");
  assert.equal(statuses.claudeSdkStatus.textContent,
    "Claude Agent SDK pronto · login claude.ai.");

  ({ context, statuses } = setup({
    ok: true, status: 200,
    data: {
      copilot_available: false, copilot_sdk_version: null,
      copilot_error: "SDK non installato",
      sdk_available: true, sdk_version: "0.2.182", api_key_override: true,
      revision: null, revision_date: null,
    },
  }, createProviderStatus));
  await context.loadClaudeSettings();
  assert.match(statuses.copilotSdkStatus.textContent, /SDK non installato/);
  assert.match(statuses.claudeSdkStatus.textContent, /ANTHROPIC_API_KEY configurata/);

  ({ context, statuses } = setup({
    ok: true, status: 200, data: {
      available: false, error: "Claude Code non è autenticato",
      sdk_available: true, sdk_version: "0.2.182", sdk_error: null,
    },
  }, createProviderStatus));
  await context.loadClaudeSettings();
  assert.match(statuses.claudeSdkStatus.textContent, /Accesso: Claude Code non è autenticato/);

  ({ context, statuses } = setup(new Error("rete non raggiungibile"), createProviderStatus));
  await context.loadClaudeSettings();
  assert.equal(statuses.copilotSdkStatus.textContent, "rete non raggiungibile");
  assert.equal(statuses.claudeSdkStatus.textContent, "rete non raggiungibile");
  console.log("Impostazioni: versioni SDK ed errori espliciti senza commit duplicato");
})().catch((error) => { console.error(error); process.exitCode = 1; });
