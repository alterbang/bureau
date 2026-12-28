const assert = require("node:assert/strict");

(async () => {
const { createSlashSuggestions } = await import("../static/modules/slash-suggestions.js");
const { createMcpHelpers } = await import("../static/modules/mcp-helpers.js");
const { createMcpSettings } = await import("../static/modules/mcp-settings.js");
class Element {
  constructor() {
    this.children = [];
    this.listeners = {};
    this.hidden = false;
    this.textContent = "";
  }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  focus() {}
  setAttribute() {}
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
const form = new Element();
const requests = [];
let refreshed = 0;
const server = { id: "local", name: "local", enabled: true, config: stdioConfig };
context.mcpServers = [server];
const settings = createMcpSettings({
  state: context, window: context.window, mcpConfigList,
  document: { createElement: () => new Element(), getElementById: () => form },
  parseMcpConfig: context.parseMcpConfig, showNotice() {},
  jsonRequest: async (...args) => {
    requests.push(args);
    return { mcp_servers: [
      { name: "local", status: "connected" },
      { name: "native-only", status: "failed" },
    ] };
  },
  providerSupports: context.providerSupports,
  fetch: async () => ({ status: 200, ok: true }),
  readApiResponse: async () => [{ ...server, enabled: false }],
  updateSlashSuggestions: () => { refreshed += 1; },
});
settings.renderMcpServers();
await mcpConfigList.children[0].children[2].listeners.click();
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
await liveRow.children[2].listeners.click();
assert.equal(requests[1][0], "/api/chats/chat/mcp-servers/local/toggle");
assert.equal(requests[1][1], "PUT");
assert.equal(requests[1][2].enabled, false);
assert.equal(context.mcpServers[0].enabled, false);
settings.renderMcpServers();
await mcpConfigList.children[1].children[3].listeners.click();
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

// Reading the status resumes the session: opening a chat must not do it.
const appSource = require("node:fs").readFileSync("static/app.js", "utf8");
const bodyOf = (start) => appSource.slice(appSource.indexOf(start)).split(/\r?\n}\r?\n/)[0];
assert.doesNotMatch(bodyOf("async function openChat("), /loadMcpStatus/);
assert.match(bodyOf("function showSettings("), /loadMcpStatus\(currentChatId\)/);
})().catch((error) => { console.error(error); process.exitCode = 1; });
