const assert = require("node:assert/strict");
class TestOption {
  constructor(text, value, defaultSelected = false, selected = false) {
    this.textContent = text;
    this.value = value;
    this.defaultSelected = defaultSelected;
    this.selected = selected;
  }
}

function select() {
  return {
    options: [],
    listeners: {},
    attributes: {},
    disabled: false,
    value: "",
    replaceChildren(...options) { this.options = options; },
    add(option) { this.options.push(option); },
    addEventListener(type, callback) { this.listeners[type] = callback; },
    setAttribute(name, value) { this.attributes[name] = value; },
    get selectedOptions() {
      return this.options.filter((option) => option.value === this.value);
    },
  };
}

function element() {
  return {
    children: [],
    listeners: {},
    append(...children) { this.children.push(...children); },
    appendChild(child) { this.children.push(child); },
    addEventListener(type, callback) { this.listeners[type] = callback; },
    replaceChildren(...children) { this.children = children; },
    setAttribute() {},
  };
}
const taskContainer = element();
const elements = new Map([["serviceTaskSettings", taskContainer]]);
let settings = {
  autoname: {
    label: "Provider per i titoli",
    provider: null,
    providers: [{ id: "studio", label: "Copilot Studio" }],
  },
  commit_message: {
    label: "Provider per i messaggi di commit",
    provider: null,
    providers: [{ id: "studio", label: "Copilot Studio" }],
  },
};
const writes = [];
const context = {
  document: {
    getElementById: (id) => elements.get(id) || element(),
    createElement: (tag) => tag === "select" ? select() : element(),
  },
  Option: TestOption,
  window: {
    location: { href: "" },
    bureauI18n: { t: (key, parameters = {}) => key === "settings.tasks.noProviderOption"
      ? "Nessun provider assegnato"
      : key === "settings.tasks.noProvider"
        ? "Nessun provider assegnato."
        : key === "settings.status.saving"
          ? "Salvataggio..."
          : key === "settings.status.saved"
            ? "Impostazione salvata."
            : key === "settings.tasks.providerUnavailable"
              ? `${parameters.provider} (non disponibile)`
              : key === "settings.tasks.providerSelected"
                ? `Provider ${parameters.provider} selezionato.`
                : key },
  },
  async fetch(url, options = {}) {
    assert.equal(url, "/api/autoname/settings");
    if (options.method === "PUT") {
      const body = JSON.parse(options.body);
      writes.push(body);
      settings[body.task].provider = body.provider;
    }
    return {
      status: 200,
      ok: true,
      async json() { return { tasks: settings }; },
    };
  },
  async readApiResponse(response) { return response.json(); },
};

(async () => {
  const { createServiceTaskSettings } = await import("../static/modules/service-task-settings.js");
  const { loadAutonameSettings } = createServiceTaskSettings(context);
  await loadAutonameSettings();
  assert.equal(taskContainer.children.length, 4);
  const autoname = taskContainer.children[0].children[0];
  const commit = taskContainer.children[2].children[0];
  assert.equal(taskContainer.children[0].textContent, "Provider per i titoli");
  assert.equal(taskContainer.children[2].textContent, "Provider per i messaggi di commit");
  assert.deepEqual(autoname.options.map((option) => option.value), ["", "studio"]);
  assert.deepEqual(commit.options.map((option) => option.value), ["", "studio"]);
  assert.equal(autoname.value, "");
  assert.equal(commit.value, "");

  autoname.value = "studio";
  await autoname.listeners.change();
  assert.deepEqual(writes[0], { task: "autoname", provider: "studio" });
  commit.value = "";
  await commit.listeners.change();
  assert.deepEqual(writes[1], { task: "commit_message", provider: null });
  console.log("Assegnazione indipendente dei compiti di servizio verificata");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
