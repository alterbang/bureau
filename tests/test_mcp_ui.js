const assert = require("node:assert/strict");

(async () => {
const { createSlashSuggestions } = await import("../static/modules/slash-suggestions.js");
const { createMcpHelpers } = await import("../static/modules/mcp-helpers.js");
const { createMcpSettings } = await import("../static/modules/mcp-settings.js");
class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.dataset = {};
    this.attributes = {};
    this.hidden = false;
    this.textContent = "";
    this.value = "";
  }
  get descendants() {
    return this.children.flatMap((child) => [child, ...(child.descendants || [])]);
  }
  contains(element) { return element === this || this.descendants.includes(element); }
  querySelectorAll() { return this.descendants.filter((item) => item.dataset.mcpControl); }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  focus() {}
  setAttribute(name, value) { this.attributes[name] = value; }
  setSelectionRange(start, end) {
    this.selectionStart = start;
    this.selectionEnd = end;
  }
}

const input = new Element();
input.value = "";
input.selectionStart = 0;
const slashSuggestions = new Element();
const context = {
  URL,
  slashBtn: new Element(),
  providerDefinition: () => null,
  window: { matchMedia: () => ({ matches: false }), bureauI18n: { t: (key) => ({
    "mcp.error.invalidJson": "Configurazione MCP: JSON non valido",
    "mcp.error.httpUrl": "Config MCP HTTP: inserisci un URL valido",
    "mcp.error.httpConfig": "Config MCP HTTP non valida: servono URL HTTPS, headers e tools validi",
    "mcp.error.stdioConfig": "Config MCP: servono command (percorso assoluto), args (stringhe) ed env (stringhe)",
  })[key] } },
  input,
  slashSuggestions,
  autoResize() {},
  currentChatId: null,
  pendingChatId: "pending",
  currentChatProvider: "cli",
  providerSelect: { value: "cli" },
  chatProviders: new Map(),
  mcpServers: [],
  pendingChatProvider: "cli",
  providerSupports: (provider, capability) => (
    capability === "bureau_mcp" && ["cli", "copilot", "claude"].includes(provider)
  ) || (capability === "live_mcp" && provider === "claude"),
  permissionModeSelects: [{ value: "agent" }],
  document: { createElement: () => new Element() },
};
Object.assign(context, createMcpHelpers({
  ...context,
  getMcpServers: () => context.mcpServers,
  getCurrentChatId: () => context.currentChatId,
  getPendingChatProvider: () => context.pendingChatProvider,
}));
Object.assign(context, createSlashSuggestions({
  ...context,
  getMcpServers: () => context.mcpServers,
  getCurrentChatId: () => context.currentChatId,
  getCurrentChatProvider: () => context.currentChatProvider,
  getPendingChatId: () => context.pendingChatId,
  getPendingChatProvider: () => context.pendingChatProvider,
}));
assert.equal(context.canUseMcpMentions(), true);
context.permissionModeSelects[0].value = "ask";
assert.equal(context.canUseMcpMentions(), false);
context.permissionModeSelects[0].value = "agent";
assert.equal(context.canUseMcpMentions(), true);
context.pendingChatProvider = "copilot";
assert.equal(context.canUseMcpMentions(), true);
context.pendingChatProvider = "studio";
assert.equal(context.canUseMcpMentions(), false);
context.pendingChatProvider = "cli";
context.permissionModeSelects[0].value = "agent";

const httpConfig = context.parseMcpConfig(JSON.stringify({
  type: "http",
  url: "https://learn.microsoft.com/api/mcp",
}));
assert.equal(httpConfig.type, "http");
assert.equal(httpConfig.url, "https://learn.microsoft.com/api/mcp");
assert.deepEqual(JSON.parse(JSON.stringify(httpConfig.headers)), {});
assert.deepEqual(JSON.parse(JSON.stringify(httpConfig.tools)), ["*"]);

const stdioConfig = context.parseMcpConfig(JSON.stringify({
  command: "/usr/bin/node",
  args: ["server.js"],
  env: {},
}));
assert.equal(stdioConfig.command, "/usr/bin/node");
const windowsCommand = "C:\\Program Files\\nodejs\\npx.cmd";
assert.equal(context.parseMcpConfig(JSON.stringify({
  command: windowsCommand, args: [], env: {},
})).command, windowsCommand);
assert.throws(() => context.parseMcpConfig(JSON.stringify({
  command: "npx", args: [], env: {},
})));

for (const config of [
  { type: "http", url: "http://example.com/mcp" },
  { type: "http", url: "https://user:pass@example.com/mcp" },
  { type: "http", url: "https://example.com/mcp", headers: { Authorization: "bad\r\nvalue" } },
]) {
  assert.throws(() => context.parseMcpConfig(JSON.stringify(config)));
}

context.mcpServers = [{ id: "enabled", enabled: true }, { id: "disabled", enabled: false }];
assert.deepEqual(JSON.parse(JSON.stringify(context.selectedMcpServerIds())), ["enabled"]);

context.mcpServers = [
  { id: "docs-id", name: "microsoft-docs-mcp", enabled: true },
  { id: "stdio-id", name: "local-tools", enabled: true },
  { id: "disabled-id", name: "disabled-server", enabled: false },
];
input.value = "Cerca #microsoft";
input.selectionStart = input.value.length;
context.updateSlashSuggestions();
assert.deepEqual(
  slashSuggestions.children[0].children[0].children.map((button) => button.children[0].textContent),
  ["#microsoft-docs-mcp"],
);
slashSuggestions.children[0].children[0].children[0].listeners.click();
assert.equal(input.value, "Cerca #microsoft-docs-mcp ");
assert.deepEqual(
  JSON.parse(JSON.stringify(context.extractMcpMentions(
    "Cerca #microsoft-docs-mcp e poi usa #local-tools",
  ))),
  { message: "Cerca e poi usa", servers: ["docs-id", "stdio-id"], explicit: true },
);
assert.deepEqual(
  JSON.parse(JSON.stringify(context.extractMcpMentions("Testo #disabled-server #unknown"))),
  {
    message: "Testo #disabled-server #unknown",
    servers: ["docs-id", "stdio-id"],
    explicit: false,
  },
);
assert.deepEqual(
  JSON.parse(JSON.stringify(context.extractMcpMentions("#microsoft-docs-mcp"))),
  {
    message: "",
    servers: ["docs-id"],
    explicit: true,
  },
);
const mcpConfigList = new Element();
const addButton = new Element();
const addForm = new Element();
const requests = [];
const summaries = [];
let failure = null;
let listFailure = false;
let confirmed = true;
let refreshed = 0;
const server = { id: "local", name: "local", enabled: true, config: stdioConfig };
context.mcpServers = [server];
const settings = createMcpSettings({
  state: context, mcpConfigList,
  window: {
    bureauDialog: { confirm: async () => confirmed },
    bureauI18n: { t: (key, parameters = {}) => key === "settings.mcp.summary"
      ? `${parameters.count} attivi` : context.window.bureauI18n.t(key) },
  },
  document: {
    createElement: () => new Element(),
    getElementById: (id) => ({ mcpAddBtn: addButton, mcpAddForm: addForm })[id],
  },
  parseMcpConfig: context.parseMcpConfig, showNotice() {},
  onSummary: (text) => summaries.push(text),
  jsonRequest: async (...args) => {
    requests.push(args);
    if (failure) throw new Error(failure);
    return { mcp_servers: [
      { name: "local", status: "connected" },
      { name: "native-only", status: "failed" },
    ] };
  },
  providerSupports: context.providerSupports,
  fetch: async () => ({ status: 200, ok: !listFailure }),
  readApiResponse: async () => listFailure ? { error: "elenco non disponibile" }
    : [{ ...server, enabled: false }],
  updateSlashSuggestions: () => { refreshed += 1; },
});
settings.renderMcpServers();
assert.equal(summaries.at(-1), "1 attivi");
const [open, enabled] = mcpConfigList.children[0].children;
assert.deepEqual(open.children.map((item) => item.textContent), ["local", "/usr/bin/node server.js"]);
assert.equal(enabled.checked, true);
enabled.checked = false;
await enabled.listeners.change();
assert.equal(summaries.at(-1), "0 attivi");
assert.equal(requests[0][0], "/api/mcp-servers/local");
assert.equal(requests[0][2].enabled, false);
assert.equal(context.mcpServers[0].enabled, false);
assert.equal(refreshed, 1);
context.currentChatId = "chat";
context.currentChatProvider = "claude";
context.mcpLiveStatus = new Map([
  ["local", { name: "local", status: "connected" }],
  ["native-only", { name: "native-only", status: "failed" }],
]);
context.mcpLiveLoading = false;
context.mcpLiveRequest = 0;
settings.renderMcpServers();
const liveRow = mcpConfigList.children[1];
assert.equal(mcpConfigList.children[2].children[0].textContent, "native-only");
const live = liveRow.children[2];
assert.equal(live.children[0].dataset.status, "connected");
await live.children[1].listeners.click();
assert.equal(requests[1][0], "/api/chats/chat/mcp-servers/local/toggle");
assert.equal(requests[1][1], "PUT");
assert.equal(requests[1][2].enabled, false);
assert.equal(context.mcpServers[0].enabled, false);
settings.renderMcpServers();
await mcpConfigList.children[1].children[2].children[2].listeners.click();
assert.equal(requests[2][0], "/api/chats/chat/mcp-servers/local/reconnect");
assert.equal(requests[2][1], "POST");
assert.equal(context.mcpServers[0].enabled, false);

// Only providers with live MCP are asked for a status; the previous one is dropped.
requests.length = 0;
await settings.loadMcpStatus("chat");
assert.deepEqual(requests.map((args) => args[0]), ["/api/chats/chat/mcp-status"]);
assert.equal(context.mcpLiveStatus.size, 2);
context.currentChatProvider = "copilot";
await settings.loadMcpStatus("chat");
context.currentChatProvider = "claude";
await settings.loadMcpStatus(null);
assert.equal(requests.length, 1);
assert.equal(context.mcpLiveStatus.size, 0);
assert.equal(context.mcpLiveLoading, false);

// The forms open in place: a new server first, then the one being edited.
context.currentChatId = null;
requests.length = 0;
const submit = (form) => form.listeners.submit({ preventDefault() {} });
addButton.listeners.click();
assert.equal(addButton.hidden, true);
const [created] = addForm.children;
let [name, kinds, http, stdio, json, , error, actions] = created.children;
assert.deepEqual([http.hidden, stdio.hidden, json.hidden], [false, true, true]);
name.value = " tools ";
kinds.children[1].listeners.click();
assert.deepEqual([http.hidden, stdio.hidden, json.hidden], [true, false, true]);
stdio.value = "node server.js";
await submit(created);
assert.equal(requests.length, 0);
assert.match(error.textContent, /percorso assoluto/);
stdio.value = "/usr/bin/node server.js --port 1";
failure = "nome già usato";
await submit(created);
assert.equal(error.textContent, "nome già usato");
assert.equal(addForm.children[0], created, "A failed save keeps what was typed");
failure = null;
await submit(created);
assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1))), ["/api/mcp-servers", "POST", {
  name: "tools", config: { command: "/usr/bin/node", args: ["server.js", "--port", "1"], env: {} },
}]);
assert.equal(addForm.children.length, 0);
assert.equal(addButton.hidden, false);

mcpConfigList.children[0].children[0].listeners.click();
const edited = mcpConfigList.children[0].children.at(-1);
assert.equal(mcpConfigList.children[0].children[0].attributes["aria-expanded"], "true");
[name, , , json, , error, actions] = edited.children;
assert.equal(name.value, "local");
json.value = JSON.stringify({ command: "/usr/bin/node", args: ["other.js"], env: {} });
settings.renderMcpServers();
assert.equal(mcpConfigList.children[0].children.at(-1), edited, "A refresh keeps the open form");
await submit(edited);
assert.equal(error.textContent, "");
assert.deepEqual(requests.at(-1).slice(0, 2), ["/api/mcp-servers/local", "PUT"]);
assert.equal(requests.at(-1)[2].enabled, false);
assert.deepEqual([...requests.at(-1)[2].config.args], ["other.js"]);
assert.equal(mcpConfigList.children[0].children.length, 2);

mcpConfigList.children[0].children[0].listeners.click();
actions = mcpConfigList.children[0].children.at(-1).children.at(-1);
requests.length = 0;
confirmed = false;
await actions.children[2].listeners.click();
assert.equal(requests.length, 0);
confirmed = true;
listFailure = true;
await actions.children[2].listeners.click();
assert.deepEqual(requests[0].slice(0, 2), ["/api/mcp-servers/local", "DELETE"]);
assert.equal(mcpConfigList.textContent, "elenco non disponibile", "The reload error stays visible");

// Reading the status resumes the session: opening a chat must not do it.
const appSource = require("node:fs").readFileSync("static/app.js", "utf8");
const bodyOf = (start) => appSource.slice(appSource.indexOf(start)).split(/\r?\n}\r?\n/)[0];
assert.doesNotMatch(bodyOf("async function openChat("), /loadMcpStatus/);
assert.match(bodyOf("function showSettings("), /loadMcpStatus\(currentChatId\)/);
})().catch((error) => { console.error(error); process.exitCode = 1; });
