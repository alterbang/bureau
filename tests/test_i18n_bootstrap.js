const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const script = { dataset: { entry: "/app.js" } };
const title = {
  dataset: { i18n: "login.title", i18nHostname: "bureau.local" },
  textContent: "",
};
const input = {
  dataset: { i18nAttr: "placeholder=login.password" },
  attributes: {},
  setAttribute(name, value) { this.attributes[name] = value; },
};
const appended = [];
const prefixed = [];
const reloads = [];
const document = {
  currentScript: script,
  documentElement: { lang: "" },
  body: {
    style: { visibility: "hidden" },
    append(element) { appended.push(element); },
    prepend(element) { prefixed.push(element); },
  },
  createElement() {
    return {
      dataset: {},
      setAttribute(name, value) { this[name] = value; },
    };
  },
  querySelectorAll(selector) {
    if (selector === "[data-i18n]") return [title];
    if (selector === "[data-i18n-attr]") return [input];
    return [];
  },
};
const catalogs = {
  en: {
    "login.title": "Sign in - Bureau @{hostname}",
    "login.password": "Password",
    "items.count": { one: "{count} item", other: "{count} items" },
  },
  it: {
    "login.title": "Login - Bureau @{hostname}",
    "login.password": "Password",
    "items.count": { one: "{count} elemento", other: "{count} elementi" },
  },
};
let language = "en";
let localeRequests = 0;
const context = vm.createContext({
  Object,
  Intl,
  Promise,
  console: { error() {} },
  document,
  window: { location: { reload: () => reloads.push(true) } },
  fetch: async (url) => {
    if (url === "/api/language") return { ok: true, json: async () => ({}) };
    localeRequests += 1;
    return {
      ok: true,
      json: async () => ({
        language, available: ["en", "it"], messages: catalogs[language],
      }),
    };
  },
});
const source = fs.readFileSync(
  path.join(__dirname, "../static/i18n-bootstrap.js"), "utf8",
);
vm.runInContext(source, context);

async function checkPageBootstrap(page, language) {
  const html = fs.readFileSync(path.join(__dirname, "../static", page), "utf8");
  const elements = [];
  for (const tag of html.matchAll(/<[a-z][^>]*\bdata-i18n(?:-attr)?="[^"]*"[^>]*>/gi)) {
    const attributes = Object.fromEntries(
      [...tag[0].matchAll(/\b(data-i18n(?:-[a-z]+)?)="([^"]*)"/g)]
        .map((match) => [match[1], match[2]]),
    );
    elements.push({
      dataset: {
        ...(attributes["data-i18n"] && { i18n: attributes["data-i18n"] }),
        ...(attributes["data-i18n-attr"] && { i18nAttr: attributes["data-i18n-attr"] }),
        ...(attributes["data-i18n-hostname"] && { i18nHostname: "bureau.local" }),
        ...(attributes["data-i18n-unit"] && { i18nUnit: attributes["data-i18n-unit"] }),
      },
      setAttribute() {},
    });
  }
  assert.ok(elements.length, `${page}: no translated elements found`);
  const messages = JSON.parse(fs.readFileSync(
    path.join(__dirname, "../bureau/locales", `${language}.json`), "utf8",
  ));
  for (const provider of fs.readdirSync(path.join(__dirname, "../providers"))) {
    const file = path.join(__dirname, "../providers", provider, "locales", `${language}.json`);
    if (fs.existsSync(file)) Object.assign(messages, JSON.parse(fs.readFileSync(file, "utf8")));
  }
  const loaded = [];
  const errors = [];
  const pageDocument = {
    currentScript: { dataset: { entry: page === "index.html" ? "/app.js" : "/login.js" } },
    documentElement: {},
    body: {
      style: { visibility: "hidden" },
      append: (element) => loaded.push({ src: element.src, type: element.type }),
      prepend: (element) => errors.push(element.textContent),
    },
    createElement: () => ({ setAttribute() {} }),
    querySelectorAll: (selector) => elements.filter((element) =>
      selector === "[data-i18n]" ? element.dataset.i18n : element.dataset.i18nAttr),
  };
  const pageContext = vm.createContext({
    Object, Intl, Promise, document: pageDocument, window: {},
    console: { error() {} },
    fetch: async () => ({
      ok: true, json: async () => ({ language, available: ["en", "it"], messages }),
    }),
  });
  vm.runInContext(source, pageContext);
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(errors, [], `${page} ${language}: ${errors.join(", ")}`);
  assert.equal(loaded.length, 1, `${page} ${language}: entry script not loaded`);
  assert.equal(loaded[0].src, page === "index.html" ? "/app.js" : "/login.js");
  assert.equal(loaded[0].type, "module");
  assert.equal(pageDocument.body.style.visibility, "visible");
}

async function main() {
  for (const page of ["index.html", "login.html"]) {
    for (const language of ["en", "it"]) await checkPageBootstrap(page, language);
  }
  for (let attempt = 0; attempt < 10 && !context.window.bureauI18n; attempt += 1) {
    await new Promise((resolve) => setImmediate(resolve));
  }
  const i18n = context.window.bureauI18n;
  assert.ok(i18n);
  assert.equal(document.documentElement.lang, "en");
  assert.equal(document.body.style.visibility, "visible");
  assert.equal(title.textContent, "Sign in - Bureau @bureau.local");
  assert.equal(input.attributes.placeholder, "Password");
  assert.equal(i18n.t("items.count", { count: 0 }), "0 items");
  assert.equal(i18n.t("items.count", { count: 1 }), "1 item");
  assert.equal(i18n.t("items.count", { count: 4 }), "4 items");
  assert.throws(() => i18n.t("missing.key"), /Missing translation key/);
  assert.throws(() => i18n.t("items.count"), /numeric count/);
  assert.throws(() => i18n.t("login.password", { extra: true }), /parameters/);
  assert.equal(appended[0].src, "/app.js");
  assert.equal(appended[0].type, "module");

  language = "it";
  await i18n.change("it");
  assert.equal(localeRequests, 2);
  assert.equal(document.documentElement.lang, "it");
  assert.equal(title.textContent, "Login - Bureau @bureau.local");
  assert.equal(i18n.t("items.count", { count: 1 }), "1 elemento");
  assert.equal(reloads.length, 1);
  assert.equal(prefixed.length, 0);
  assert.equal(appended[0].type, "module");

  const options = [];
  const choices = { append: (...items) => options.push(...items) };
  const status = {};
  const settingsDocument = {
    getElementById: (id) => id === "instanceLanguageChoices" ? choices : status,
    createElement: () => ({
      addEventListener(name, callback) { this[name] = callback; },
      setAttribute(name, value) { this[name] = value; },
    }),
  };
  const settingsI18n = {
    available: ["en", "zz"], language: "en",
    t: () => "Language error",
    change: async () => { throw new Error("offline"); },
  };
  const { initializeLanguageSettings } = await import("../static/modules/language-settings.js");
  initializeLanguageSettings(settingsDocument, settingsI18n);
  assert.deepEqual(options.map((option) => option.lang), ["en", "zz"]);
  assert.equal(options[1].textContent, "zz");
  assert.deepEqual(options.map((option) => option["aria-pressed"]), ["true", "false"]);
  await options[0].click();
  assert.equal(status.textContent, undefined, "The current language does nothing");
  const failure = options[1].click();
  assert.deepEqual(options.map((option) => option.disabled), [true, true]);
  assert.deepEqual(options.map((option) => option["aria-pressed"]), ["false", "true"]);
  await failure;
  assert.deepEqual(options.map((option) => option["aria-pressed"]), ["true", "false"]);
  assert.deepEqual(options.map((option) => option.disabled), [false, false]);
  assert.equal(status.textContent, "Language error offline");
  console.log("Bootstrap multilingua: caricamento, chiavi, parametri e plurali verificati");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
