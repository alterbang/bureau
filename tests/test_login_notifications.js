const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/login.js"), "utf8");

function loginPage(search) {
  const stored = new Map();
  const handlers = {};
  const workerHandlers = {};
  const location = { search, href: "" };
  const context = vm.createContext({
    URLSearchParams,
    window: { location },
    navigator: { serviceWorker: {
      addEventListener: (type, handler) => { workerHandlers[type] = handler; },
    } },
    sessionStorage: {
      getItem: (key) => stored.get(key) || null,
      setItem: (key, value) => stored.set(key, value),
    },
    document: { getElementById: (id) => {
      if (id === "loginForm") return {
        addEventListener: (type, handler) => { handlers[type] = handler; },
      };
      if (id === "password") return { value: "password" };
      return { textContent: "" };
    } },
    fetch: async () => ({ ok: true }),
  });
  vm.runInContext(source, context);
  return { stored, handlers, workerHandlers, location };
}

async function main() {
  const closed = loginPage("?chat=chat-123");
  await closed.handlers.submit({ preventDefault() {} });
  assert.equal(closed.location.href, "/?chat=chat-123");

  const opened = loginPage("");
  opened.workerHandlers.message({ data: { type: "open-chat", chatId: "chat-456" } });
  opened.workerHandlers.message({ data: { type: "open-chat", chatId: "../invalid" } });
  await opened.handlers.submit({ preventDefault() {} });
  assert.equal(opened.location.href, "/?chat=chat-456");

  const invalid = loginPage("?chat=https%3A%2F%2Fevil.invalid");
  await invalid.handlers.submit({ preventDefault() {} });
  assert.equal(invalid.location.href, "/");
  console.log("Login: apertura sicura della chat dopo una notifica");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
