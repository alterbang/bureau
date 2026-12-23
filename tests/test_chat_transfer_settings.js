const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
const settings = html.slice(html.indexOf('<div class="settings-grid">'),
  html.indexOf('<div class="settings-footer">'));
const cards = [...settings.matchAll(/<section class="settings-card(?: [^"]*)?" aria-labelledby="([^"]+)"/g)];
assert.equal(cards.at(-3)?.[1], "chatTransferSettingsTitle");
assert.equal(cards.at(-2)?.[1], "versionsSettingsTitle");
assert.equal(cards.at(-1)?.[1], "languageSettingsTitle");
assert.doesNotMatch(html, /id="(?:chatTransferDirectory|chooseChatTransferDirectory)"/);
assert.doesNotMatch(html, /id="(?:copyChatTransferToken|removeChatTransferToken)"/);
function element() {
  return {
    value: "", type: "password", textContent: "", disabled: false, hidden: true,
    attributes: {}, listeners: {},
    addEventListener(name, callback) { this.listeners[name] = callback; },
    setAttribute(name, value) { this.attributes[name] = value; },
  };
}
const ids = [
  "chatTransferSettingsForm", "chatTransferToken",
  "saveChatTransferSettings", "chatTransferSettingsStatus",
  "generateChatTransferToken", "toggleChatTransferToken", "testChatTransfer",
];
const elements = new Map(ids.map((id) => [id, element()]));
const requests = [];
let revealResponse = { token: "saved-token" };
let testResponse = { ok: true };
let promptRecipient = " bureau.example ";
const context = {
  document: { getElementById: (id) => elements.get(id) },
  window: {
    bureauI18n: { t: (key, parameters = {}) => ({
      "settings.transfer.success": "Test riuscito: connessione HTTPS, token e protocollo compatibili. Il certificato del destinatario non è verificato. Controlla la lista chat per verificare un invio precedente.",
      "settings.transfer.saved": "Impostazioni salvate. Usa lo stesso token sull'altro Bureau.",
      "settings.transfer.token.missing": "Token non configurato.",
      "settings.transfer.token.generationUnavailable": "Generazione token non disponibile in questo browser.",
      "settings.transfer.token.generated": "Token generato: salvalo e condividilo con l'altro Bureau.",
      "settings.transfer.token.retrieved": "Token recuperato: condividilo solo con l'altro Bureau.",
      "settings.transfer.token.revealError": `Impossibile mostrare il token: ${parameters.error}`,
      "settings.transfer.token.invalid": "Token di trasferimento non valido",
      "settings.transfer.show": "Mostra",
      "settings.transfer.hide": "Nascondi",
      "settings.transfer.hostnameRequired": "Inserisci l'hostname del Bureau destinatario.",
      "settings.transfer.testing": "Verifica del destinatario...",
      "settings.transfer.testInvalid": "Risposta del test non valida",
      "settings.transfer.testFailed": `Test non riuscito: ${parameters.error}`,
    })[key] || key },
    crypto: { getRandomValues(bytes) { bytes.forEach((_value, index) => { bytes[index] = index; }); } },
    bureauDialog: {
      async prompt({ message }) {
        assert.equal(message, "dialog.transfer.recipient");
        return promptRecipient;
      },
    },
  },
  async jsonRequest(url, method, data) {
    requests.push({ url, method, data });
    if (url === "/api/chat-transfer/token") {
      if (revealResponse instanceof Error) throw revealResponse;
      return revealResponse;
    }
    if (url === "/api/chat-transfer/test") {
      if (testResponse instanceof Error) throw testResponse;
      return testResponse;
    }
    if (method === "GET") {
      return { token_configured: false, token_source: null };
    }
    return { token_configured: true };
  },
};

(async () => {
  const { promptChatTransferRecipient } = await import("../static/modules/chat-transfer-actions.js");
  const { createChatTransferSettings } = await import("../static/modules/chat-transfer-settings.js");
  assert.deepEqual(await promptChatTransferRecipient(context.window), { host: "bureau.example" });
  promptRecipient = "[2001:db8::1]:8443";
  assert.deepEqual(await promptChatTransferRecipient(context.window), { host: "2001:db8::1", port: "8443" });
  promptRecipient = " bureau.example ";
  const { loadChatTransferSettings } = createChatTransferSettings(context);
  await loadChatTransferSettings();
  assert.equal(elements.get("saveChatTransferSettings").disabled, false);
  elements.get("generateChatTransferToken").listeners.click();
  const token = elements.get("chatTransferToken").value;
  assert.equal(token, Array.from({ length: 32 }, (_value, index) =>
    index.toString(16).padStart(2, "0")).join(""));
  const formEvent = { preventDefault() {} };
  await elements.get("chatTransferSettingsForm").listeners.submit(formEvent);
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1))), {
    url: "/api/chat-transfer/settings",
    method: "PUT",
    data: { token },
  });
  assert.equal(elements.get("chatTransferToken").value, token);
  assert.equal(elements.get("chatTransferSettingsStatus").textContent,
    "Impostazioni salvate. Usa lo stesso token sull'altro Bureau.");
  await loadChatTransferSettings();
  const field = elements.get("chatTransferToken");
  const toggle = elements.get("toggleChatTransferToken");
  assert.equal(field.value, "");
  assert.equal(field.type, "password");
  await toggle.listeners.click({ currentTarget: toggle });
  assert.equal(requests.at(-1).url, "/api/chat-transfer/token");
  assert.equal(requests.at(-1).method, "POST");
  assert.equal(field.value, "saved-token");
  assert.equal(field.type, "text");
  await elements.get("chatTransferSettingsForm").listeners.submit(formEvent);
  assert.equal(requests.at(-1).data.token, "");
  field.value = "changed-token";
  await elements.get("chatTransferSettingsForm").listeners.submit(formEvent);
  assert.equal(requests.at(-1).data.token, "changed-token");
  const requestCount = requests.length;
  await toggle.listeners.click({ currentTarget: toggle });
  await toggle.listeners.click({ currentTarget: toggle });
  assert.equal(requests.length, requestCount);
  assert.equal(field.type, "text");

  await loadChatTransferSettings();
  revealResponse = new Error("richiede HTTPS");
  await toggle.listeners.click({ currentTarget: toggle });
  assert.equal(field.value, "");
  assert.equal(field.type, "password");
  assert.equal(toggle.disabled, false);
  assert.match(elements.get("chatTransferSettingsStatus").textContent, /richiede HTTPS/);

  const testButton = elements.get("testChatTransfer");
  await testButton.listeners.click({ currentTarget: testButton });
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1))), {
    url: "/api/chat-transfer/test", method: "POST", data: { host: "bureau.example" },
  });
  assert.match(elements.get("chatTransferSettingsStatus").textContent, /Controlla la lista chat/);
  assert.match(elements.get("chatTransferSettingsStatus").textContent, /certificato del destinatario non è verificato/);
  promptRecipient = " bureau.example:8443 ";
  await testButton.listeners.click({ currentTarget: testButton });
  assert.deepEqual(requests.at(-1).data, { host: "bureau.example", port: "8443" });
  testResponse = new Error("token rifiutato");
  await testButton.listeners.click({ currentTarget: testButton });
  assert.match(elements.get("chatTransferSettingsStatus").textContent, /token rifiutato/);
  assert.equal(testButton.disabled, false);
  const count = requests.length;
  promptRecipient = null;
  await testButton.listeners.click({ currentTarget: testButton });
  assert.equal(requests.length, count);

  console.log("Impostazioni trasferimento: generazione, recupero e salvataggio verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
