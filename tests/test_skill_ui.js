const assert = require("node:assert/strict");

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.checked = false;
    this.disabled = false;
    this.childElementCount = 0;
    this.textContent = "";
    this.value = "";
  }
  append(...children) {
    this.children.push(...children);
    this.childElementCount = this.children.length;
  }
  replaceChildren(...children) {
    this.children = children;
    this.childElementCount = children.length;
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
}

const skillsList = new Element("div");
const skillAddForm = new Element("form");
const skillSource = new Element("input");
const skillAddButton = new Element("button");
const skillsFilter = new Element("input");
let summary = "";
let request;
let requestError = null;
let confirmResult = true;
let confirmMessage = "";
const notices = [];
const context = {
  document: {
    createElement: (tag) => new Element(tag),
    getElementById: (id) => ({
      skillAddForm,
      skillSource,
      skillAddButton,
      skillsFilter,
    })[id],
  },
  skillsList,
  onSummary: (text) => { summary = text; },
  jsonRequest: async (...args) => {
    request = args;
    if (requestError) throw requestError;
    return { enabled: args[2].enabled };
  },
  showNotice: (notice) => notices.push(notice),
  fetch: async () => ({ status: 200, ok: true }),
  readApiResponse: async () => ({
    skills: [{
      name: "web-tests",
      description: "A very long description ".repeat(20),
      enabled: true,
      removable: true,
    }, {
      name: "builtin-example",
      description: "Built in skill",
      enabled: false,
      removable: false,
    }],
    plugins: [],
  }),
  window: {
    location: {},
    bureauI18n: {
      t: (key, parameters = {}) => ({
        "dialog.skill.remove": `Eliminare definitivamente la skill "${parameters.name}" dal profilo personale Copilot?`,
        "skills.disable": `Disattiva ${parameters.name}`,
        "skills.enable": `Attiva ${parameters.name}`,
        "skills.enabled": `${parameters.name}: attivata per le prossime sessioni Copilot`,
        "skills.disabled": `${parameters.name}: disattivata per le prossime sessioni Copilot`,
        "skills.delete": `Elimina la skill ${parameters.name}`,
        "skills.deleteTitle": "Elimina skill",
        "skills.removed": `Skill ${parameters.name} eliminata`,
        "skills.unavailable": "Skill non disponibili",
        "skills.group.skills": "Skill",
        "skills.group.plugins": "Plugin",
        "skills.empty": "Nessuna skill o plugin disponibile",
        "settings.search.empty": "Nessun risultato",
        "settings.skills.summary": `${parameters.count} attive`,
        "skills.added": "Skill aggiunta al profilo personale Copilot",
      })[key] || key,
    },
    bureauDialog: {
      confirm: async ({ message }) => {
        confirmMessage = message;
        return confirmResult;
      },
    },
  },
};

async function main() {
  const { createSkillsSettings } = await import("../static/modules/skills-settings.js");
  Object.assign(context, createSkillsSettings(context));
  const shortDescription = context.shortSkillDescription("Copilot helps. ".repeat(20));
  assert.ok(shortDescription.length <= 110);

  await context.loadSkills();
  const [group, noMatches] = skillsList.children;
  assert.equal(skillsList.children.length, 2);
  assert.equal(noMatches.textContent, "Nessun risultato");
  assert.equal(noMatches.hidden, true);
  assert.equal(summary, "1 attive");
  assert.equal(group.children[0].textContent, "Skill");
  const row = group.children[1];
  const [details, removeButton, checkbox] = row.children;
  assert.equal(checkbox.checked, true);
  assert.match(checkbox.attributes["aria-label"], /Disattiva/);
  assert.ok(details.children[1].textContent.length <= 110);
  assert.match(removeButton.attributes["aria-label"], /web-tests/);
  const builtin = group.children[2];
  assert.equal(builtin.children.length, 2, "A built-in skill cannot be removed");

  skillsFilter.value = " BUILT ";
  skillsFilter.listeners.input();
  assert.deepEqual([row.hidden, builtin.hidden, group.hidden, noMatches.hidden],
    [true, false, false, true]);
  skillsFilter.value = "missing";
  skillsFilter.listeners.input();
  assert.deepEqual([builtin.hidden, group.hidden, noMatches.hidden], [true, true, false]);
  skillsFilter.value = "";
  skillsFilter.listeners.input();
  assert.deepEqual([row.hidden, group.hidden, noMatches.hidden], [false, false, true]);

  checkbox.checked = false;
  await checkbox.listeners.change();
  assert.equal(JSON.stringify(request), JSON.stringify(["/api/skills/state", "PUT", {
    kind: "skills", name: "web-tests", enabled: false,
  }]));
  assert.equal(checkbox.checked, false);
  assert.match(checkbox.attributes["aria-label"], /Attiva/);
  assert.equal(checkbox.disabled, false);
  assert.match(notices[0], /disattivata/);
  assert.equal(summary, "0 attive");

  requestError = new Error("errore CLI");
  checkbox.checked = true;
  await checkbox.listeners.change();
  assert.equal(checkbox.checked, false);
  assert.match(checkbox.attributes["aria-label"], /Attiva/);
  assert.equal(checkbox.disabled, false);
  assert.equal(notices[1], "errore CLI");

  requestError = null;
  skillSource.value = "https://example.org/skills/SKILL.md";
  await skillAddForm.listeners.submit({ preventDefault() {} });
  assert.equal(JSON.stringify(request), JSON.stringify([
    "/api/skills/add", "POST", { source: "https://example.org/skills/SKILL.md" },
  ]));
  assert.equal(skillSource.value, "");
  assert.equal(skillAddButton.disabled, false);
  assert.match(notices[2], /aggiunta/);

  requestError = new Error("skill rifiutata");
  skillSource.value = "/tmp/SKILL.md";
  await skillAddForm.listeners.submit({ preventDefault() {} });
  assert.equal(skillSource.value, "/tmp/SKILL.md");
  assert.equal(skillAddButton.disabled, false);
  assert.equal(notices[3], "skill rifiutata");

  confirmResult = false;
  await removeButton.listeners.click();
  assert.match(confirmMessage, /Eliminare definitivamente/);
  assert.equal(request[0], "/api/skills/add");

  confirmResult = true;
  requestError = null;
  await removeButton.listeners.click();
  assert.equal(JSON.stringify(request), JSON.stringify([
    "/api/skills/remove", "POST", { name: "web-tests" },
  ]));
  assert.equal(removeButton.disabled, false);
  assert.match(notices[4], /eliminata/);

  requestError = new Error("rimozione negata");
  await removeButton.listeners.click();
  assert.equal(removeButton.disabled, false);
  assert.equal(notices[5], "rimozione negata");

  console.log("Skill UI: aggiunta, checkbox, descrizioni brevi ed errori verificati");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
