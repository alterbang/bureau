const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
const catalog = JSON.parse(fs.readFileSync(path.join(__dirname, "../bureau/locales/it.json"), "utf8"));

// Every setting has one place, and its page is the one listed here.
const pages = {
  appearance: {
    colorThemesTitle: ["colorThemeChoices", "themeCustomAccent", "themeResetAccentBtn"],
    backgroundThemesTitle: ["themeBackgroundChoices", "themeBackgroundUpload", "themeClearCustomBg",
      "themeGlassBlur", "themeBgOpacity"],
    animationThemesTitle: ["themeAnimationChoices"],
    watermarkThemesTitle: ["themeShowWatermark", "themeWatermarkOpacity"],
    languageSettingsTitle: ["instanceLanguageChoices"],
  },
  notifications: {
    notificationsSettingsTitle: ["pushNotificationToggle", "pushNotificationTest"],
  },
  agents: {
    providersSettingsTitle: ["providerTiles", "providersSettingsStatus"],
    claudeBrowserTitle: ["claudeBrowserToggle"],
    claudeSuggestionsTitle: ["claudeSuggestionsToggle"],
    directlineSettingsTitle: ["directlineSecret", "saveDirectlineSecret", "removeDirectlineSecret"],
    providerComparisonTitle: ["providerDifferencesOnly", "providerComparison"],
    rootAccessTitle: ["rootAccessStatus", "rootAccessEnable", "rootAccessRevoke"],
  },
  usage: {
    usagePageTitle: ["providerStatisticsButtons", "statisticsRefreshBtn", "accountStatisticsCard",
      "codexAccountStatisticsCard", "planLimitsCard", "localStatisticsCard",
      "sessionStatisticsDetails", "statisticsPricesCard"],
  },
  tools: {
    mcpSettingsTitle: ["mcpConfigList", "mcpAddBtn"],
    skillsSettingsTitle: ["skillsFilter", "skillsList", "skillAddForm"],
  },
  git: {
    autonameSettingsTitle: ["serviceTaskSettings"],
    githubSettingsTitle: ["githubDefaultUser", "githubSettingsSave"],
  },
  access: {
    httpsSettingsTitle: ["settingsHttpsUrl"],
    chatTransferSettingsTitle: ["chatTransferToken", "toggleChatTransferToken",
      "saveChatTransferSettings", "generateChatTransferToken", "testChatTransfer"],
  },
  service: {
    updateSettingsTitle: ["applyServiceUpdateBtn", "checkServiceUpdateBtn", "serviceUpdateNotes"],
    restartSettingsTitle: ["restartServiceBtn"],
    loggingSettingsTitle: ["logLevel"],
    versionsSettingsTitle: ["versionsTableBody"],
    guideSettingsTitle: ["startTourBtn"],
  },
};
const targets = [...html.matchAll(/data-settings-target="(\w+)"/g)].map((match) => match[1]);
const chunks = html.split('data-settings-page="').slice(1);
assert.deepEqual(targets, Object.keys(pages));
assert.deepEqual(chunks.map((chunk) => chunk.slice(0, chunk.indexOf('"'))), targets);
for (const [index, blocks] of Object.values(pages).entries()) {
  const items = chunks[index].split("</section>\r\n      </section>")[0].split(/(?=data-settings-item)/).slice(1);
  assert.deepEqual(items.map((item) => item.match(/aria-labelledby="(\w+)"/)[1]), Object.keys(blocks));
  for (const [title, ids] of Object.entries(blocks)) {
    const item = items[Object.keys(blocks).indexOf(title)];
    for (const id of ids) {
      assert.match(item, new RegExp(`id="${id}"`), `${id} belongs to ${title}`);
      assert.equal(html.split(`id="${id}"`).length, 2, `${id} appears once`);
    }
    assert.match(item, /data-keywords=settings\.search\.\w+/, `${title} can be found by keyword`);
  }
}
assert.match(html, /<button id="logoutBtn"[^>]*data-settings-item/);

// Settings open in the central panel: the sidebar and the header stay.
assert.doesNotMatch(html, /settingsCloseBtn/);
const css = fs.readFileSync(path.join(__dirname, "../static/style.css"), "utf8");
assert.doesNotMatch(css, /#settingsView:not\(\[hidden\]\)\)[^{]*(\.sidebar|header)/);

class Element {
  constructor(attributes = {}) {
    this.attributes = {};
    this.dataset = {};
    this.children = [];
    this.listeners = {};
    this.hidden = false;
    this.value = "";
    this.scrollTop = 0;
    const classes = new Set();
    this.classList = {
      add: (name) => classes.add(name), remove: (name) => classes.delete(name),
      contains: (name) => classes.has(name),
      toggle: (name, force) => (force ? classes.add(name) : classes.delete(name)),
    };
    Object.assign(this, attributes);
  }
  get textContent() {
    return this.text ?? this.children.map((child) => child.textContent ?? child).join("");
  }
  set textContent(value) { this.text = value; this.children = []; }
  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, callback) { this.listeners[type] = callback; }
  closest(selector) { return selector === "[data-settings-page]" ? this.page || null : null; }
  scrollIntoView() { this.scrolled = true; }
  focus() { document.activeElement = this; }
  cloneNode() { return new Element(); }
}

let document;
async function setup(phone = false) {
  const { createSettingsIndex } = await import("../static/modules/settings-index.js");
  const elements = new Map();
  const listeners = {};
  document = {
    activeElement: null,
    getElementById: (id) => elements.get(id),
    createElement: () => new Element(),
    addEventListener: (type, callback) => { listeners[type] = callback; },
  };
  const element = (id, attributes) => {
    elements.set(id, new Element(attributes));
    return elements.get(id);
  };
  const items = [];
  const item = (title, text, keywords, page) => {
    element(`${title}Title`, { text: title });
    const block = new Element({ text: `${title} ${text}`, page, dataset: { keywords } });
    block.attributes["aria-labelledby"] = `${title}Title`;
    items.push(block);
    return block;
  };
  const icon = new Element();
  const page = (id, title) => {
    element(`${id}Page`, { text: title });
    const section = new Element({ dataset: { settingsPage: id } });
    section.attributes["aria-labelledby"] = `${id}Page`;
    const summary = new Element();
    const entry = new Element({ dataset: { settingsTarget: id }, summary });
    entry.querySelector = (selector) => (selector === "small" ? summary : icon);
    return { section, entry, summary };
  };
  const appearance = page("appearance", "Aspetto");
  const agents = page("agents", "Agenti");
  const usage = page("usage", "Consumi");
  const palette = item("Palette", "Notte Bosco", "tema colori", appearance.section);
  const language = item("Lingua", "Scegli la città", "", appearance.section);
  const providers = item("Attivi", "Claude Codex", "provider", agents.section);
  usage.section.page = usage.section;
  usage.section.dataset.keywords = "limiti";
  items.push(usage.section);
  const logout = new Element({ text: "Disconnetti", dataset: { keywords: "esci" } });
  logout.querySelector = () => icon;
  items.push(logout);

  const back = new Element();
  const view = element("settingsView", { hidden: false });
  view.querySelectorAll = (selector) => ({
    "[data-settings-page]": [appearance, agents, usage].map((entry) => entry.section),
    "[data-settings-item]": items, ".settings-page-back": [back],
  })[selector];
  view.querySelector = () => items.find((block) => block.classList.contains("is-found")) || null;
  const sheet = element("settingsSheet");
  const nav = element("settingsNav");
  nav.querySelectorAll = () => [appearance, agents, usage].map((entry) => entry.entry);
  const results = element("settingsResults", { hidden: true });
  results.querySelectorAll = () => results.children.filter((child) => child.type === "button");
  results.querySelector = () => results.querySelectorAll()[0];
  const search = element("settingsSearch");
  const layout = { position: phone ? "absolute" : "static" };
  class ResizeObserver {
    constructor(callback) { layout.resize = callback; }
    observe(target) { assert.equal(target, view); }
  }
  const shown = [];
  const index = createSettingsIndex({
    document, ResizeObserver, onPageShown: (id) => shown.push(id),
    window: {
      bureauI18n: { t: (key) => catalog[key] },
      getComputedStyle: (target) => {
        assert.equal(target, sheet);
        return layout;
      },
    },
  });
  return {
    index, view, sheet, nav, results, search, back, shown, listeners, layout, logout,
    appearance, agents, usage, palette, language, providers, elements,
    find(text) {
      search.value = text;
      search.listeners.input();
      return results.querySelectorAll().map((entry) => entry.children[1].children[0].textContent.trim());
    },
  };
}
const key = (name, extra = {}) => ({
  key: name, target: {}, preventDefault() { this.prevented = true; }, ...extra,
});

(async () => {
  const desktop = await setup();
  const { index, view, sheet, results, search, nav } = desktop;
  index.show();
  assert.deepEqual([desktop.appearance, desktop.agents, desktop.usage].map((page) => page.section.hidden),
    [false, true, true]);
  assert.equal(desktop.appearance.entry.attributes["aria-current"], "page");

  // A page can show more than one summary; the empty ones leave no separator.
  index.setSummary("agents", "due", 1);
  assert.equal(desktop.agents.summary.textContent, "due");
  index.setSummary("agents", "uno");
  assert.equal(desktop.agents.summary.textContent, "uno · due");

  sheet.scrollTop = 90;
  desktop.agents.entry.listeners.click();
  assert.equal(desktop.agents.section.hidden, false);
  assert.equal(desktop.appearance.section.hidden, true);
  assert.equal(desktop.appearance.entry.attributes["aria-current"], undefined);
  assert.equal(sheet.scrollTop, 0);
  assert.deepEqual(desktop.shown, ["appearance", "agents"]);

  // Titles come first, then keywords, then the text; accents and case do not matter.
  assert.deepEqual(desktop.find("co"), ["Consumi", "Disconnetti", "Palette", "Attivi"]);
  assert.deepEqual(desktop.find("tema"), ["Palette"]);
  assert.deepEqual(desktop.find("ASPETTO"), ["Palette", "Lingua"]);
  assert.deepEqual(desktop.find("citta"), ["Lingua"]);
  assert.deepEqual(desktop.find("cod"), ["Attivi"], "The text matches from the start of a word");
  assert.deepEqual(desktop.find("odex"), []);
  assert.equal(results.children[0].textContent, "Nessun risultato");
  assert.deepEqual(desktop.find("limiti"), ["Consumi"]);
  assert.equal(nav.hidden, true);

  assert.deepEqual(desktop.find("lingua"), ["Lingua"]);
  results.children[0].listeners.click();
  assert.equal(desktop.appearance.section.hidden, false);
  assert.equal(desktop.language.scrolled, true);
  assert.equal(desktop.language.classList.contains("is-found"), true);
  assert.equal(document.activeElement, desktop.elements.get("LinguaTitle"));
  desktop.agents.entry.listeners.click();
  assert.equal(desktop.language.classList.contains("is-found"), false);

  // Logout is a result too: it gets the focus, it does not run.
  assert.deepEqual(desktop.find("esci"), ["Disconnetti"]);
  results.children[0].listeners.click();
  assert.equal(document.activeElement, desktop.logout);

  const escape = key("Escape");
  search.listeners.keydown(escape);
  assert.equal(escape.prevented, true);
  assert.equal(search.value, "");
  assert.deepEqual([nav.hidden, results.hidden], [false, true]);

  const slash = key("/");
  desktop.listeners.keydown(slash);
  assert.equal(slash.prevented, true);
  assert.equal(document.activeElement, search);
  document.activeElement = null;
  desktop.listeners.keydown(key("/", { target: { closest: () => ({}) } }));
  assert.equal(document.activeElement, null, "Typing a slash in a field is left alone");
  view.hidden = true;
  desktop.listeners.keydown(key("/"));
  assert.equal(document.activeElement, null);
  view.hidden = false;

  search.focus();
  search.listeners.keydown(key("ArrowDown"));
  assert.equal(document.activeElement, desktop.appearance.entry);
  nav.listeners.keydown(key("ArrowUp"));
  assert.equal(document.activeElement, desktop.usage.entry);
  nav.listeners.keydown(key("Home"));
  assert.equal(document.activeElement, desktop.appearance.entry);

  // The tour shows a page, then everything returns as it was.
  index.openPage("usage");
  sheet.scrollTop = 70;
  const restore = index.capture();
  index.openPage("agents");
  restore();
  assert.equal(desktop.usage.section.hidden, false);
  assert.equal(sheet.scrollTop, 70);

  const phone = await setup(true);
  phone.index.show();
  assert.equal(phone.view.classList.contains("is-page-open"), false, "Phones start from the index");
  phone.agents.entry.listeners.click();
  assert.equal(phone.view.classList.contains("is-page-open"), true);
  assert.equal(document.activeElement, phone.elements.get("agentsPage"));
  phone.back.listeners.click();
  assert.equal(phone.view.classList.contains("is-page-open"), false);
  assert.equal(document.activeElement, phone.agents.entry);
  phone.find("palette");
  phone.results.children[0].listeners.click();
  phone.back.listeners.click();
  assert.equal(document.activeElement, phone.results.children[0]);
  phone.layout.resize();
  assert.equal(phone.view.classList.contains("is-page-open"), false, "Still one panel at a time");
  phone.layout.position = "static";
  phone.view.hidden = true;
  phone.layout.resize();
  assert.equal(phone.view.classList.contains("is-page-open"), false, "Closed settings stay as they are");
  phone.view.hidden = false;
  phone.layout.resize();
  assert.equal(phone.view.classList.contains("is-page-open"), true, "A wider panel shows both");
  console.log("Impostazioni: indice, ricerca, tastiera e telefono verificati; ogni voce in una sola pagina");
})().catch((error) => { console.error(error); process.exitCode = 1; });
