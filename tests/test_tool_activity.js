const assert = require("node:assert/strict");
async function main() {
const { showActivity, showActivityName, toolActivityName } = await import("../static/modules/tool-activity.js");
class Element {
  constructor() {
    this.className = "";
    this.textContent = "";
  }
}

const appended = [];
const messagesEl = { scrollTop: 4, scrollHeight: 100 };
const document = { createElement: () => new Element() };
showActivity({ append: (activity) => appended.push(activity) }, {
  data: {
    toolName: "view",
    toolTitle: "Read file",
    arguments: { path: "/private/project/file.txt" },
  },
}, document);
assert.equal(appended[0].textContent, "view: Read file");
assert.equal(appended[0].className, "tool-activity");

showActivity({ append: (activity) => appended.push(activity) }, {
  data: {
    toolName: "web_fetch",
    toolTitle: "Fetching web content",
    arguments: { url: "https://example.com" },
  },
}, document);
assert.equal(appended[1].textContent, "web fetch: Fetching web content");

showActivity({ append: (activity) => appended.push(activity) }, {
  data: { name: "legacy-tool" },
}, document);
assert.equal(appended[2].textContent, "legacy-tool:");

for (const disclosure of [null, { open: false }, { open: true }]) {
  const container = {
    isConnected: true,
    closest: () => disclosure,
    append: (activity) => appended.push(activity),
  };
  for (let update = 0; update < 3; update += 1) {
    showActivityName(container, "view", document);
    assert.equal(messagesEl.scrollTop, 4);
  }
}

const label = toolActivityName({
  data: { toolName: "shell", arguments: { description: "a".repeat(51) } },
});
assert.equal(label, `shell: ${"a".repeat(51)}`);
assert.equal(toolActivityName({
  data: { toolName: "view", arguments: { path: "/progetto/app.py" } },
}), "view: /progetto/app.py");
assert.equal(toolActivityName({
  data: { toolName: "web_search", arguments: { query: "icone Copilot" } },
}), "web_search: icone Copilot");
assert.equal(toolActivityName({
  data: {
    toolName: "web_fetch", toolTitle: "Fetching web content",
    arguments: { url: "https://example.com/logo.svg" },
  },
}), "web fetch: Fetching web content");
assert.equal(toolActivityName({
  data: {
    toolName: "shell",
    arguments: { description: "Controllo\n  sintassi", command: "node --check app.js" },
  },
}), "shell: Controllo sintassi");
assert.equal(toolActivityName({
  data: { toolName: "shell", arguments: { token: "non mostrare" } },
}), "shell:");
assert.equal(toolActivityName({
  data: { toolName: "view", arguments: { description: "😀".repeat(51) } },
}), `view: ${"😀".repeat(51)}`);

console.log("Etichette tool: nome, due punti e dettaglio completo");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
