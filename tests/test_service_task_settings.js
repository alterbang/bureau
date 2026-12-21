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
    textContent: "",
    hidden: false,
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
  label: "Provider",
  provider: null,
  providers: [{ id: "studio", label: "Copilot Studio" }],
  language: null,
  languages: ["en", "it"],
};
const writes = [];
let saveError = null;
let loadError = null;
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
      : key === "settings.status.saving"
        ? "Salvataggio..."
        : key === "settings.tasks.providerUnavailable"
          ? `${parameters.provider} (non disponibile)`
          : key },
  },
  async fetch(url, options = {}) {
    assert.equal(url, "/api/autoname/settings");
    if (options.method === "PUT") {
      const body = JSON.parse(options.body);
      writes.push(body);
      if (saveError) return { status: 400, ok: false, async json() { return { error: saveError }; } };
      if (body.task === "service_language") settings.language = body.language;
      else settings.provider = body.provider;
    }
    if (options.method !== "PUT" && loadError) {
      return { status: 500, ok: false, async json() { return { error: loadError }; } };
    }
    return {
      status: 200,
      ok: true,
      async json() { return { service: settings }; },
    };
  },
  async readApiResponse(response) { return response.json(); },
};

(async () => {
  const { createServiceTaskSettings } = await import("../static/modules/service-task-settings.js");
  const { loadAutonameSettings } = createServiceTaskSettings(context);
  await loadAutonameSettings();
  assert.equal(taskContainer.children.length, 3);
  const autoname = taskContainer.children[0].children[0];
  assert.equal(taskContainer.children[0].textContent, "Provider");
  assert.deepEqual(autoname.options.map((option) => option.value), ["", "studio"]);
  assert.equal(autoname.value, "");
  assert.equal(taskContainer.children[1].textContent, "");
  assert.equal(taskContainer.children[1].hidden, true);
  const language = taskContainer.children[2].children[0];
  assert.deepEqual(language.options.map((option) => option.value), ["", "en", "it"]);
  language.value = "en";
  await language.listeners.change();
  assert.deepEqual(writes[0], { task: "service_language", language: "en" });

  autoname.value = "studio";
  await autoname.listeners.change();
  assert.deepEqual(writes[1], { task: "service", provider: "studio" });
  assert.equal(taskContainer.children[1].hidden, true);
  assert.equal(taskContainer.children[1].textContent, "");

  saveError = "Salvataggio non riuscito";
  autoname.value = "";
  await autoname.listeners.change();
  assert.equal(taskContainer.children[0].children[0].value, "studio");
  assert.equal(taskContainer.children[1].hidden, false);
  assert.equal(taskContainer.children[1].textContent, saveError);

  loadError = "Caricamento non riuscito";
  await taskContainer.children[0].children[0].listeners.change();
  assert.equal(taskContainer.children[0].textContent, loadError);
  assert.equal(taskContainer.children[1].textContent, saveError);
  console.log("Selezione unica dei compiti di servizio verificata");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
