const assert = require("node:assert/strict");
const fs = require("node:fs");

const html = fs.readFileSync("static/index.html", "utf8");
assert.match(html, /id="serviceUpdateIndicator"[^>]*hidden/);
assert.match(html, /id="applyServiceUpdateBtn"[^>]*disabled/);
assert.match(html, /id="applyServiceUpdateBtn"[^>]*hidden/);
const updateCard = html.match(/<section class="settings-block"[^>]*aria-labelledby="updateSettingsTitle"[^>]*>([\s\S]*?)<\/section>/)?.[1];
assert(updateCard);
for (const id of ["serviceVersionInstalled", "serviceVersionAvailable", "serviceUpdateVersion",
  "serviceUpdateSteps", "serviceUpdateStatus", "serviceUpdateNotes"]) {
  assert.match(updateCard, new RegExp(`id="${id}"`));
}

const info = {
  instance_id: "old", revision: "a".repeat(40),
  repository: "example-owner/bureau", release_id: 42, tag: "v1.0.1",
  version: "1.0.1", installed_version: "1.0.0",
  head: "a".repeat(40), target: "b".repeat(40),
  branch: "main", available: true, blocked: null, state: "available",
  phase: "idle", checked_at: 1700000000, notes: "Release notes\n<script>alert(1)</script>",
};
const response = (data, status = 200) => ({ data, status, ok: status < 400 });
const running = (phase = "pulling") => ({ ...info, phase, message: phase });
const ready = response({ instance_id: "new", revision: info.target });
const old = response({ instance_id: "old", revision: info.head });

function setup(createServiceUpdates, responses = [], options = {}) {
  const elements = new Map();
  const calls = [];
  let reloads = 0;
  let settingsOpened = false;
  let summary = "";
  let now = 0;
  function element(id) {
    if (!elements.has(id)) {
      elements.set(id, {
        disabled: false, hidden: true, textContent: "", dataset: {}, handlers: {},
        addEventListener(event, handler) { this.handlers[event] = handler; },
        scrollIntoView() {},
      });
    }
    return elements.get(id);
  }
  const context = {
    document: { getElementById: element },
    settingsBtn: element("settingsBtn"),
    isBusy: () => !!options.busy || !!options.job,
    showUpdates: () => { settingsOpened = true; },
    onSummary: (text) => { summary = text; },
    showNotice: (message) => { element("serviceUpdateStatus").textContent = message; },
    window: {
      bureauDialog: { confirm: async () => options.confirm !== false },
      bureauI18n: { language: "it", t: (key, parameters = {}) => ({
        "notice.jobs.wait.update": "Attendi che i lavori di Bureau terminino prima di aggiornare Bureau.",
        "service.revisionUnavailable": "non disponibile",
        "service.versionUnknown": "release non identificata",
        "service.detachedHead": "HEAD scollegato",
        "service.revision": `commit ${parameters.revision}`,
        "service.summary.available": `Disponibile ${parameters.version}`,
        "service.summary.installed": `Versione ${parameters.version}`,
        "service.releaseNotes": `Note della ${parameters.version}`,
        "service.branch": `Checkout: ${parameters.branch}`,
        "service.currentRevision": `In esecuzione: ${parameters.revision}`,
        "service.upstream": `${parameters.branch} → ${parameters.upstream}`,
        "service.runningRevision": `processo in esecuzione: ${parameters.revision}`,
        "service.checked": `verificato ${parameters.date}`,
        "service.updates.available": "Release stabile disponibile.",
        "service.updates.noRelease": "Nessuna release stabile.",
        "service.updates.ahead": "Checkout oltre la release stabile.",
        "service.updates.none": "Nessun aggiornamento disponibile.",
        "service.updates.checking": "Verifica aggiornamenti...",
        "service.updates.checkFailed": `Verifica non riuscita: ${parameters.error}`,
        "service.update.unreachable": `Servizio non raggiungibile: ${parameters.error}`,
        "service.update.wrongRevision": "Il commit atteso non è in esecuzione.",
        "service.update.statusUnavailable": `Stato aggiornamento non disponibile: ${parameters.error}`,
        "service.update.notConfirmed": "Aggiornamento non confermato dal servizio.",
        "service.update.notAccepted": "nessun aggiornamento risulta in corso",
        "service.update.deadline": "Aggiornamento non confermato entro 20 minuti.",
        "service.update.deadlineWithError": `Aggiornamento non confermato entro 20 minuti. ${parameters.error}`,
        "service.update.requesting": "Richiesta di aggiornamento...",
        "service.update.checkingUnconfirmed": "Verifica dello stato...",
        "app.auth.expired": "Sessione scaduta: accedi di nuovo.",
        "error.http": `Errore HTTP ${parameters.status}`,
      })[key] || key },
      location: { href: "https://bureau/", reload: () => { reloads += 1; } },
    },
    AbortController,
    Date: class extends Date { static now() { return now; } },
    setTimeout(callback, delay) {
      if (delay === 2000) {
        now += options.expire ? 20 * 60 * 1000 : delay;
        return setTimeout(callback, 0);
      }
      return null;
    },
    clearTimeout,
    readApiResponse: async (res) => res.data,
    fetch: async (url, request) => {
      calls.push({ url, request });
      const next = responses.shift();
      if (!next) throw Object.assign(new Error("Richiesta inattesa"), { rejected: true });
      if (next instanceof Error) throw next;
      return next;
    },
  };
  Object.assign(context, createServiceUpdates(context));
  context.renderServiceUpdate(info);
  return {
    context, calls, elements, element,
    click: () => element("applyServiceUpdateBtn").handlers.click(),
    get reloads() { return reloads; },
    get settingsOpened() { return settingsOpened; },
    get summary() { return summary; },
  };
}

async function main() {
  const { createServiceUpdates } = await import("../static/modules/service-updates.js");
  const display = setup(createServiceUpdates);
  assert.equal(display.element("serviceUpdateIndicator").hidden, false);
  assert.equal(display.element("applyServiceUpdateBtn").disabled, false);
  assert.equal(display.element("serviceUpdateNotes").textContent, info.notes);
  assert.equal(display.element("serviceUpdateNotesDetails").hidden, false);
  assert.equal(display.element("serviceUpdateNotesTitle").textContent, "Note della 1.0.1");
  assert.equal(display.element("serviceVersionInstalled").textContent, "1.0.0");
  assert.equal(display.element("serviceVersionNext").hidden, false);
  assert.equal(display.element("serviceVersionAvailable").textContent, "1.0.1");
  assert.match(display.element("serviceUpdateVersion").textContent, /commit aaaaaaaa.*main/);
  assert.equal(display.element("settingsUpdateDot").hidden, false);
  assert.equal(display.element("applyServiceUpdateBtn").hidden, false);
  assert.equal(display.element("serviceUpdateSteps").hidden, true);
  assert.equal(display.summary, "Disponibile 1.0.1");
  display.context.renderServiceUpdate(running("dependencies"));
  assert.equal(display.element("serviceUpdateSteps").hidden, false);
  assert.equal(display.element("serviceUpdateSteps").dataset.step, "3");
  assert.equal(display.element("applyServiceUpdateBtn").disabled, true);
  display.context.renderServiceUpdate({ ...info, revision: "c".repeat(40) });
  assert.match(display.element("serviceUpdateVersion").textContent, /commit aaaaaaaa/);
  assert.match(display.element("serviceUpdateVersion").textContent, /processo in esecuzione: cccccccc/);
  display.context.renderServiceUpdate(info);
  display.context.renderServiceUpdate({ ...info, blocked: "Modifiche locali" });
  assert.equal(display.element("applyServiceUpdateBtn").disabled, true);
  assert.match(display.element("serviceUpdateStatus").textContent, /Modifiche locali/);
  display.context.renderServiceUpdate({
    ...info, available: false, head: info.target,
    installed_version: "1.0.1", state: "up_to_date",
  });
  assert.equal(display.element("serviceUpdateIndicator").hidden, true);
  assert.equal(display.element("settingsUpdateDot").hidden, true);
  assert.equal(display.element("applyServiceUpdateBtn").hidden, true);
  assert.equal(display.element("serviceVersionInstalled").textContent, "1.0.1");
  assert.equal(display.element("serviceVersionNext").hidden, true);
  assert.equal(display.summary, "Versione 1.0.1");
  display.context.renderServiceUpdate(info);
  display.element("serviceUpdateIndicator").handlers.click();
  assert.equal(display.settingsOpened, true);

  const success = setup(createServiceUpdates, [
    response(running("checking"), 202), old, response(running("dependencies")),
    new TypeError("Offline"), ready,
  ]);
  const updating = success.click();
  await success.click();
  await updating;
  assert.equal(success.reloads, 1);
  assert.equal(success.calls.filter((call) => call.request.method === "POST").length, 1);
  assert.deepEqual(JSON.parse(success.calls[0].request.body), {
    repository: info.repository, branch: info.branch, head: info.head,
    release_id: info.release_id, tag: info.tag, version: info.version,
    target: info.target,
  });
  assert.equal(success.calls[0].request.headers["X-Bureau-Request"], "1");
  assert.equal(success.calls[0].request.cache, "no-store");

  const lost = setup(createServiceUpdates, [new TypeError("Risposta persa"), old, response(running()), ready]);
  await lost.click();
  assert.equal(lost.reloads, 1);
  assert.equal(lost.calls.filter((call) => call.request.method === "POST").length, 1);

  const rejected = setup(createServiceUpdates, [response({ error: "Lavoro attivo" }, 409)]);
  await rejected.click();
  assert.equal(rejected.reloads, 0);
  assert.equal(rejected.calls.length, 1);
  assert.equal(rejected.element("serviceUpdateStatus").textContent, "Lavoro attivo");
  assert.equal(rejected.element("applyServiceUpdateBtn").disabled, true);
  assert.equal(rejected.element("checkServiceUpdateBtn").disabled, false);

  const failure = { ...running(), phase: "failed", error: "pip fallito: verifica sul server" };
  const failed = setup(createServiceUpdates, [response(running(), 202), old, response(failure, 500)]);
  await failed.click();
  assert.equal(failed.reloads, 0);
  assert.equal(failed.element("serviceUpdateStatus").textContent, failure.error);
  assert.equal(failed.element("applyServiceUpdateBtn").disabled, true);

  const restoredFailure = setup(createServiceUpdates, [response(failure, 500)]);
  await restoredFailure.context.loadServiceUpdate();
  assert.equal(restoredFailure.element("serviceUpdateStatus").textContent, failure.error);
  assert.equal(restoredFailure.element("applyServiceUpdateBtn").disabled, true);

  const restored = setup(createServiceUpdates, [response(running()), ready]);
  await restored.context.loadServiceUpdate();
  assert.equal(restored.reloads, 1);
  assert.equal(restored.calls.filter((call) => call.request.method === "POST").length, 0);

  const wrong = setup(createServiceUpdates, [response(running(), 202), response({ instance_id: "new", revision: info.head })]);
  await wrong.click();
  assert.equal(wrong.reloads, 0);
  assert.match(wrong.element("serviceUpdateStatus").textContent, /commit atteso/);

  const notAccepted = setup(createServiceUpdates, [new TypeError("Risposta persa"), old, response(info)]);
  await notAccepted.click();
  assert.match(notAccepted.element("serviceUpdateStatus").textContent, /nessun aggiornamento risulta in corso/);

  const expired = setup(createServiceUpdates, [response(running(), 202), new TypeError("Offline")], { expire: true });
  await expired.click();
  assert.match(expired.element("serviceUpdateStatus").textContent, /20 minuti/);
  assert.equal(expired.reloads, 0);

  for (const options of [{ busy: true }, { job: true }, { confirm: false }]) {
    const idle = setup(createServiceUpdates, [], options);
    await idle.click();
    assert.equal(idle.calls.length, 0);
    if (options.busy || options.job) {
      assert.equal(idle.element("serviceUpdateStatus").textContent,
        "Attendi che i lavori di Bureau terminino prima di aggiornare Bureau.");
    }
  }

  const network = setup(createServiceUpdates, [response({ error: "Rete assente", revision: info.revision,
    phase: "idle", available: false }, 503)]);
  await network.context.loadServiceUpdate(true);
  assert.match(network.element("serviceUpdateStatus").textContent, /Verifica non riuscita: Rete assente/);
  assert.equal(network.element("applyServiceUpdateBtn").disabled, true);
  assert.equal(network.element("serviceUpdateIndicator").hidden, true);
  assert.match(network.element("serviceUpdateVersion").textContent, /aaaaaaaa/);
  assert.equal(network.calls[0].url, "/api/service/update?refresh=1");

  const login = setup(createServiceUpdates, [response(running(), 202), response({ error: "non autenticato" }, 401)]);
  await login.click();
  assert.equal(login.context.window.location.href, "/login.html");
  assert.equal(login.calls.length, 2);

  console.log("Aggiornamenti UI: conferma, singolo invio, recupero, errori e verifica del commit dopo il riavvio");
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
