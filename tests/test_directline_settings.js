const assert = require("node:assert/strict");

(async () => {
  const { initializeDirectlineSettings } = await import("../static/modules/directline-settings.js");
  const elements = Object.fromEntries([
    "directlineForm", "directlineSecret", "directlineStatus",
    "saveDirectlineSecret", "removeDirectlineSecret",
  ].map((id) => [id, {
    listeners: {}, value: "", addEventListener(type, handler) { this.listeners[type] = handler; },
  }]));
  const requests = [];
  const window = {
    location: { protocol: "http:" }, bureauI18n: { t: (key) => key }, bureauDialog: { confirm: async () => true },
  };
  initializeDirectlineSettings({
    document: { getElementById: (id) => elements[id] }, window,
    fetch: async (url, options) => {
      requests.push({ url, options });
      return { status: 200, ok: true, data: { configured: true } };
    },
    readApiResponse: async (response) => response.data,
  });
  await new Promise(setImmediate);
  assert.match(elements.directlineStatus.className, /is-ok/);
  const submit = elements.directlineForm.listeners.submit;
  elements.directlineSecret.value = "secret-di-prova";
  await submit({ preventDefault() {} });
  assert.equal(requests.length, 1);
  assert.equal(elements.directlineStatus.textContent, "settings.directline.httpsSave");
  assert.doesNotMatch(elements.directlineStatus.className, /is-ok/);
  window.location.protocol = "https:";
  await submit({ preventDefault() {} });
  assert.equal(requests[1].options.method, "POST");
  assert.equal(JSON.parse(requests[1].options.body).secret, "secret-di-prova");
  assert.equal(elements.directlineSecret.value, "");
  await elements.removeDirectlineSecret.listeners.click();
  assert.equal(requests[3].options.method, "DELETE");
  console.log("Direct Line: HTTPS obbligatorio per salvare e rimuovere");
})().catch((error) => { console.error(error); process.exitCode = 1; });
