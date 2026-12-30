const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
assert.match(html, /<section class="settings-block"[^>]*aria-labelledby="restartSettingsTitle"[^>]*>(?:(?!<\/section>)[\s\S])*id="restartServiceBtn"/);

async function scenario(responses, busy = false, confirm = true, runningJob = false, onFetch = () => {}) {
  const { initializeServiceRestart } = await import("../static/modules/service-restart.js");
  let click;
  let reloads = 0;
  let calls = 0;
  const button = { disabled: false, addEventListener: (_event, callback) => { click = callback; } };
  const status = { textContent: "" };
  const notices = [];
  const context = {
    isBusy: () => busy || runningJob,
    document: { getElementById: (id) => { assert.equal(id, "restartServiceBtn"); return button; } },
    window: {
      bureauDialog: { confirm: async () => confirm },
      bureauI18n: { t: (key) => ({
        "dialog.service.restart": "Riavviare il servizio? La pagina si ricaricherà automaticamente quando sarà di nuovo disponibile.",
        "notice.jobs.wait.restart": "Attendi che i lavori di Bureau terminino prima di riavviare.",
        "service.restart.waiting": "In attesa del servizio; la pagina si ricaricherà automaticamente.",
      })[key] },
      location: { reload: () => { reloads += 1; } },
    },
    showNotice: (message, success = false, pending = false) => {
      status.textContent = message;
      notices.push({ message, success, pending });
    },
    getNotice: () => status.textContent,
    AbortController,
    setTimeout: (callback, delay) => delay === 1500 ? setTimeout(callback, 0) : setTimeout(callback, delay),
    clearTimeout,
    readApiResponse: async (response) => response.data,
    fetch: async () => {
      onFetch(calls);
      const next = responses[calls++];
      if (next instanceof Error) throw next;
      assert(next, "Richiesta inattesa");
      return next;
    },
  };
  const { isServiceRestarting } = initializeServiceRestart(context);
  await click();
  return { reloads, calls, button, status, notices, isServiceRestarting };
}

(async () => {
  const old = { ok: true, status: 200, data: { instance_id: "old" } };
  const accepted = { ok: true, status: 202, data: { ok: true, instance_id: "old" } };
  const ready = { ok: true, status: 200, data: { instance_id: "new" } };
  const success = await scenario([old, accepted, new TypeError("Offline"), old, ready]);
  assert.equal(success.reloads, 1);
  assert.equal(success.calls, 5);
  assert.deepEqual(success.notices, [{
    message: "In attesa del servizio; la pagina si ricaricherà automaticamente.",
    success: false, pending: true,
  }]);
  assert.equal(success.isServiceRestarting(), true, "Suppression lasts through the page reload");
  // The phone suspends the page for five minutes while the service restarts.
  const realNow = Date.now;
  let offset = 0;
  Date.now = () => realNow() + offset;
  try {
    const suspended = await scenario([old, accepted, new TypeError("Suspended"), ready],
      false, true, false, (call) => { if (call === 2) offset += 300000; });
    assert.equal(suspended.reloads, 1);
    const failing = Array.from({ length: 20 }, () => new TypeError("Offline"));
    const expired = await scenario([old, accepted, ...failing],
      false, true, false, (call) => { if (call >= 2) offset += 4500; });
    assert.equal(expired.reloads, 0);
    assert.equal(expired.notices.at(-1).pending, false);
  } finally {
    Date.now = realNow;
  }
  const lostResponse = await scenario([old, new TypeError("Connection closed"), ready]);
  assert.equal(lostResponse.reloads, 1);
  const rejected = await scenario([old, { ok: false, status: 409,
    data: { error: "Copilot in esecuzione" } }]);
  assert.equal(rejected.reloads, 0);
  assert.equal(rejected.status.textContent, "Copilot in esecuzione");
  assert.equal(rejected.notices.at(-1).pending, false);
  assert.equal(rejected.isServiceRestarting(), true, "The failure must not be overwritten");
  rejected.status.textContent = "";
  assert.equal(rejected.isServiceRestarting(), false);
  assert.equal(rejected.button.disabled, false);
  for (const waiting of [await scenario([], true), await scenario([], false, true, true)]) {
    assert.equal(waiting.calls, 0);
    assert.equal(waiting.isServiceRestarting(), false);
    assert.equal(waiting.status.textContent, "Attendi che i lavori di Bureau terminino prima di riavviare.");
  }
  assert.equal((await scenario([], false, false)).calls, 0);
  console.log("Riavvio frontend: attesa nuova istanza, disconnessione e rifiuto verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
