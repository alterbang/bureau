const assert = require("node:assert/strict");
const fs = require("node:fs");

const translations = JSON.parse(fs.readFileSync("bureau/locales/it.json", "utf8"));
const html = fs.readFileSync("static/index.html", "utf8");
const card = html.match(/<section class="settings-block"[^>]*aria-labelledby="versionsSettingsTitle"[^>]*>([\s\S]*?)<\/section>/)?.[1];
assert(card);
for (const label of ["Componente", "Installata", "Verificata", "Stato"]) {
  assert.match(card, new RegExp(label));
}
assert.match(card, /id="versionsTableBody"/);

function setup(response, createProviderStatus) {
  const rows = [];
  const body = {
    replaceChildren() { rows.length = 0; },
    append(row) { rows.push(row); },
  };
  const document = {
    getElementById(id) { return id === "versionsTableBody" ? body : null; },
    createElement(tag) {
      return {
        tag,
        children: [],
        append(child) { this.children.push(child); },
      };
    },
  };
  const context = {
    document,
    window: {
      location: {},
      bureauI18n: {
        t(key, parameters = {}) {
          return Object.entries(parameters).reduce(
            (text, [name, value]) => text.replaceAll(`{${name}}`, value),
            translations[key] || key,
          );
        },
      },
    },
    fetch: async () => response,
    readApiResponse: async (res) => res.data,
  };
  return { context: createProviderStatus(context), rows, body };
}

(async () => {
  const { createProviderStatus } = await import("../static/modules/provider-status.js");
  const { context, rows } = setup({
    ok: true,
    status: 200,
    data: {
      components: {
        copilot: { installed: "1.0.0", verified: "1.0.0", status: "uguale" },
        claude: { installed: "2.0.1", verified: "2.0.0", status: "piu_nuova" },
        codex: { installed: null, verified: "3.0.0", status: "assente" },
        agy: { installed: null, verified: "4.0.0", status: "errore", error: "timeout" },
        "microsoft-copilot-sdk": { installed: "2.0.0", verified: null, status: "non_registrata" },
        "claude-agent-sdk": { installed: null, verified: "1.0.0", status: "disattivato" },
      },
      database_schema: null,
    },
  }, createProviderStatus);
  await context.loadVersions();
  assert.equal(rows.length, 6);
  assert.deepEqual(rows[0].children.map((cell) => cell.textContent),
    ["Copilot CLI", "1.0.0", "1.0.0", "Verificata"]);
  assert.equal(rows[1].children[3].textContent, "Più nuova");
  for (const [status, label] of [["piu_vecchia", "Più vecchia"], ["diversa", "Non allineato"]]) {
    const other = setup({
      ok: true, status: 200,
      data: {
        components: { claude: { installed: "1.0.0", verified: "2.0.0", status } },
        database_schema: null,
      },
    }, createProviderStatus);
    await other.context.loadVersions();
    assert.equal(other.rows[0].children[3].textContent, label);
  }
  // The icon next to each status depends on these classes.
  assert.deepEqual(rows.map((row) => row.children[3].className.trim()), [
    "settings-state is-ok", "settings-state is-warning", "settings-state",
    "settings-state is-error", "settings-state is-warning", "settings-state",
  ]);
  assert.equal(rows[2].children[1].textContent, "non installata");
  assert.equal(rows[3].children[3].textContent, "Errore: timeout");
  assert.deepEqual(rows[4].children.map((cell) => cell.textContent),
    ["Copilot SDK", "2.0.0", "non registrata", "Mai verificata"]);
  assert.deepEqual(rows[5].children.map((cell) => cell.textContent),
    ["Claude Agent SDK", "non rilevata", "1.0.0", "Disattivato"]);

  const failure = setup({
    ok: false, status: 503, data: { error: "registro non disponibile" },
  }, createProviderStatus);
  await failure.context.loadVersions();
  assert.equal(failure.rows.length, 1);
  assert.equal(failure.rows[0].children[0].textContent, "registro non disponibile");
  console.log("Versioni: tabella informativa, stati, errori e output testuale verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
