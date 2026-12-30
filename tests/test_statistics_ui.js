const assert = require("node:assert/strict");

class Element {
  constructor(tag = "") {
    this.tag = tag;
    this.children = [];
    this.dataset = {};
    this.style = {};
    this.attributes = {};
    this.listeners = {};
    this.classes = new Set();
    this.classList = { add: (name) => this.classes.add(name) };
    this.textContent = "";
    this.value = "";
  }
  append(...items) { this.children.push(...items); }
  appendChild(item) { this.children.push(item); }
  replaceChildren(...items) { this.children = items; }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name]; }
  addEventListener(type, callback) { this.listeners[type] = callback; }
  focus() {}
  querySelectorAll() { return [new Element(), new Element(), new Element()]; }
}

const tokens = { input: 10, output: 2, cache_read: 0, cache_write: 0 };
const complete = { input: false, output: false, cache_read: false, cache_write: false };
const later = Math.floor(Date.now() / 1000) + 3600;
const day = (date, credits) => ({ date, credits, events: 1, cost_partial: false });
const session = (id, title) => ({
  session_id: id, title, credits: 1, events: 1, cost_partial: false,
});
const responses = {
  "/api/statistics/local": {
    period: { month: "2026-12" }, scope: "s", timezone: "Europe/Rome", events: 2,
    coverage: { status: "parziale", message: "m", invalid_timestamps: 0 },
    total: { credits: 3, cost_partial: false, tokens, tokens_partial: complete },
    days: [day("2026-12-01", 1), day("2026-12-02", 4), day("2026-12-03", null)],
    models: [], sessions: [session("known", ""), session("other", "Dal catalogo")],
    pagination: { page: 1, pages: 1, total: 2 },
  },
  "/api/statistics/claude/limits": {
    usage_limits: {
      updated_at: later - 3600,
      windows: [
        { id: "five_hour", used_percent: 20, resets_at: later - 7200 },
        { id: "seven_day", used_percent: 85, resets_at: later },
      ],
    },
  },
};

(async () => {
  const { createStatistics } = await import("../static/modules/statistics.js");
  const elements = new Map();
  const element = (id) => {
    if (!elements.has(id)) elements.set(id, new Element());
    return elements.get(id);
  };
  const providers = [
    { id: "copilot", statistics: ["local"] },
    { id: "claude", statistics: ["plan_limits"] },
    { id: "studio", statistics: [] },
  ];
  let available = new Set(["copilot"]);
  let summary = null;
  const requests = [];
  const { showStatistics, openStatistics, loadUsageSummary } = createStatistics({
    document: {
      getElementById: element, createElement: (tag) => new Element(tag), querySelectorAll: () => [],
      querySelector: () => new Element(),
    },
    window: {
      location: {},
      bureauI18n: { language: "it", t: (key, values = {}) => [key, ...Object.values(values)].join("|") },
    },
    fetch: async (url) => {
      requests.push(url);
      return { ok: true, status: 200, json: async () => responses[url.split("?")[0]] };
    },
    getProviders: () => providers,
    providerDefinition: (id) => providers.find((provider) => provider.id === id),
    providerDisplayName: (id) => id,
    isProviderAvailable: (id) => available.has(id),
    getListedChats: () => [{ id: "known", title: "Titolo della barra laterale" }],
    statisticsMonth: element("month"), statisticsChart: element("chart"),
    statisticsDaysTable: element("days"), statisticsModelsTable: element("models"),
    statisticsSessionsTable: element("sessions"), statisticsPricesTable: element("prices"),
    sessionStatisticsDetails: element("details"),
    onSummary: (text) => { summary = text; },
  });
  const settle = () => new Promise((resolve) => setTimeout(resolve, 10));

  showStatistics();
  await settle();
  assert.equal(element("localStatisticsStatus").textContent, "stats.local.events|2");
  assert.deepEqual(element("sessions").children.map((row) => row.children[0].textContent),
    ["Titolo della barra laterale", "Dal catalogo"]);
  assert.deepEqual(element("chart").children.map((column) => column.classes.has("is-max")),
    [false, true, false]);
  assert.equal(element("chart").children[2].children[1].classes.has("is-unavailable"), true);
  assert.equal(element("planLimitsCard").hidden, true);

  openStatistics("claude");
  await settle();
  assert.equal(element("localStatisticsCard").hidden, true);
  const meters = element("planLimitsSummary").children;
  assert.equal(meters.length, 1, "A window that has already reset is not shown");
  assert.equal(meters[0].classes.has("is-high"), true);
  assert.equal(meters[0].children[1].children[0].style.width, "85%");

  requests.length = 0;
  await loadUsageSummary();
  assert.equal(summary, "copilot");
  assert.equal(requests.length, 0, "Limits are not read for a provider that is off");
  available = new Set(["copilot", "claude"]);
  await loadUsageSummary();
  assert.match(summary, /^usage\.limits\.summary\|claude\|usage\.limits\.seven_day\|85\s?%$/);
  providers.push({ id: "codex", statistics: ["plan_limits"] });
  responses["/api/statistics/codex/limits"] = { usage_limits: {
    updated_at: later - 3600, windows: [
      { id: "primary", duration_minutes: 60, name: "Test", used_percent: 0, resets_at: null },
    ],
  } };
  openStatistics("codex");
  await settle();
  assert.equal(element("planLimitsSummary").children[0].children[0].children[0].textContent,
    "Test · usage.limits.minutes|60");
  assert.equal(element("planLimitsSummary").children[0].children[2].textContent, "");
  console.log("Consumi: sessioni, grafico, limiti e riepilogo nell'indice verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
