const assert = require("node:assert/strict");
(async () => {
  const { createLogSettings } = await import("../static/modules/log-settings.js");
  let change;
  const select = {
    disabled: true, value: "",
    addEventListener: (_event, handler) => { change = handler; },
  };
  const status = { textContent: "" };
  let responses = [];
  const calls = [];
  const context = {
    document: { getElementById: (id) => id === "logLevel" ? select : status },
    window: {
      location: { href: "" },
      bureauI18n: { t: (key) => ({
        "settings.status.active": "Impostazione attiva.",
        "settings.status.saving": "Salvataggio...",
        "settings.status.saved": "Impostazione salvata.",
        "settings.log.invalidLevel": "Livello log non valido",
      })[key] },
    },
    fetch: async (url, options) => {
      calls.push({ url, options });
      return responses.shift();
    },
    readApiResponse: async (response) => response.data,
  };
  const { loadLogSettings } = createLogSettings(context);
  responses = [{ ok: true, data: { level: "error" } }];
  await loadLogSettings();
  assert.equal(select.value, "error");
  assert.equal(select.disabled, false);

  select.value = "warning";
  responses = [{ ok: true, data: { level: "warning" } }];
  await change();
  assert.equal(JSON.parse(calls.at(-1).options.body).level, "warning");
  assert.equal(status.textContent, "Impostazione salvata.");

  select.value = "info";
  responses = [
    { ok: false, status: 500, data: { error: "Salvataggio fallito" } },
    { ok: true, data: { level: "warning" } },
  ];
  await change();
  assert.equal(select.value, "warning");
  assert.equal(status.textContent, "Salvataggio fallito");
  assert.equal(select.disabled, false);
  console.log("Impostazioni log: caricamento, salvataggio e errore verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
