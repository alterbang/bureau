const assert = require("node:assert/strict");
async function main() {
const { createGithubSettings } = await import("../static/modules/github-settings.js");
const elements = {
  githubSettingsForm: { addEventListener: (_event, handler) => { elements.submit = handler; } },
  githubDefaultUser: { value: "", disabled: true },
  githubSettingsSave: { disabled: true },
  githubSettingsStatus: { textContent: "" },
};
let requests = [];
let failure = null;
const context = {
  document: { getElementById: (id) => elements[id] },
  window: { bureauI18n: { t: (key) => ({
    "settings.status.active": "Impostazione attiva.",
    "settings.status.saving": "Salvataggio...",
    "settings.status.saved": "Impostazione salvata.",
    "settings.github.invalid": "Impostazione GitHub non valida",
  })[key] || key } },
  jsonRequest: async (url, method, data) => {
    requests.push({ url, method, data });
    if (failure) throw new Error(failure);
    return { default_user: method === "GET" ? "personale" : data.default_user.trim() };
  },
};
const { loadGithubSettings } = createGithubSettings(context);

  await loadGithubSettings();
  assert.equal(elements.githubDefaultUser.value, "personale");
  assert.equal(elements.githubSettingsSave.disabled, false);
  elements.githubDefaultUser.value = " altro ";
  await elements.submit({ preventDefault() {} });
  assert.equal(requests.at(-1).method, "PUT");
  assert.equal(requests.at(-1).data.default_user, " altro ");
  assert.equal(elements.githubDefaultUser.value, "altro");
  assert.equal(elements.githubSettingsStatus.textContent, "Impostazione salvata.");
  failure = "Salvataggio fallito";
  await elements.submit({ preventDefault() {} });
  assert.equal(elements.githubSettingsStatus.textContent, failure);
  assert.equal(elements.githubSettingsSave.disabled, false);
  console.log("Impostazioni GitHub verificate");
}
main().catch((error) => { console.error(error); process.exitCode = 1; });
