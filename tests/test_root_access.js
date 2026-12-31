const assert = require("node:assert/strict");

(async () => {
const { createRootAccess, parseRootDuration } = await import("../static/modules/root-access.js");

assert.deepEqual(parseRootDuration("15m"), { count: 15, unit: "m" });
assert.deepEqual(parseRootDuration("2H"), { count: 2, unit: "h" });
assert.deepEqual(parseRootDuration("3g"), { count: 3, unit: "d" });
assert.deepEqual(parseRootDuration("3d"), { count: 3, unit: "d" });
for (const text of ["", "0m", "5", "5y", "off"]) assert.equal(parseRootDuration(text), null);

const elements = new Map();
const element = (id) => {
  if (!elements.has(id)) {
    const listeners = {};
    elements.set(id, {
      listeners, hidden: true, value: "", textContent: "", disabled: false, open: false,
      addEventListener: (type, callback) => { listeners[type] = callback; },
      setAttribute() {}, focus() {},
      showModal() { this.open = true; },
      close() { this.open = false; listeners.close?.(); },
    });
  }
  return elements.get(id);
};
const catalog = { "rootAccess.remaining.m": "m", "rootAccess.remaining.h": "h", "rootAccess.remaining.d": "d" };
let time = 1000;
let tick;
let confirmed = true;
let respond;
const requests = [];
const notices = [];
const { loadRootAccess, runRootCommand, isRootAccessAvailable } = createRootAccess({
  document: { hidden: false, getElementById: element, addEventListener() {} },
  window: {
    bureauI18n: { t: (key, parameters) => (catalog[key]
      ? `${parameters.count}${catalog[key]}` : key) },
    bureauDialog: { confirm: async () => confirmed },
  },
  jsonRequest: async (url, method, body) => {
    requests.push([method, url, body]);
    return respond(method);
  },
  showNotice: (message) => notices.push(message),
  now: () => time, setInterval: (callback) => { tick = callback; },
});
const state = (remaining, extra = {}) => () => ({
  available: true, remaining_seconds: remaining, ...extra,
});
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const indicator = element("rootAccessIndicator");
const dialog = element("rootAccessDialog");

// Unsupported hosts keep the setting hidden and explain the command.
respond = () => ({ available: false, remaining_seconds: 0 });
await loadRootAccess();
assert.equal(element("rootAccessBlock").hidden, true);
assert.equal(runRootCommand("/root 1h"), false);
assert.deepEqual(notices, ["api.rootAccess.unavailable"]);

respond = state(0, { passwordless: true });
await loadRootAccess(true);
assert.equal(requests.at(-1)[1], "/api/root-access?check=1");
assert.equal(isRootAccessAvailable(), true);
assert.equal(element("rootAccessBlock").hidden, false);
assert.equal(element("rootAccessPasswordless").hidden, false);
assert.equal(indicator.hidden, true);

assert.equal(runRootCommand("/root soon"), false);
assert.equal(notices.at(-1), "rootAccess.syntax");
assert.equal(dialog.open, false);

// The command only opens the dialog: the password never goes through the chat.
const before = requests.length;
assert.equal(runRootCommand("/root 3g"), true);
assert.equal(dialog.open, true);
assert.equal(requests.length, before);
assert.equal(element("rootAccessCount").value, "3");
assert.equal(element("rootAccessUnit").value, "d");

const submit = () => element("rootAccessForm").listeners.submit({ preventDefault() {} });
element("rootAccessPassword").value = "bad";
respond = () => { throw new Error("wrong password"); };
await submit();
assert.equal(dialog.open, true);
assert.equal(element("rootAccessDialogStatus").textContent, "wrong password");
assert.equal(element("rootAccessPassword").value, "");

element("rootAccessPassword").value = "secret";
respond = state(3 * 86400);
await submit();
assert.deepEqual(requests.at(-1), ["POST", "/api/root-access", { duration: "3d", password: "secret" }]);
assert.equal(dialog.open, false);
assert.equal(element("rootAccessPassword").value, "");
assert.equal(indicator.hidden, false);
assert.equal(indicator.textContent, "root 3d");
time += 30 * 60 * 1000;
respond = state(3 * 86400 - 1800);
tick();
await settle();
assert.equal(indicator.textContent, "root 2d 23h");

// Revocation from the header asks first; /root off does not.
confirmed = false;
await indicator.listeners.click();
assert.notEqual(requests.at(-1)[0], "DELETE");
respond = state(0);
assert.equal(runRootCommand("/root off"), true);
await settle();
assert.equal(requests.at(-1)[0], "DELETE");
assert.equal(indicator.hidden, true);

// A late status response does not hide a window opened in the meantime.
let release;
respond = (method) => (method === "GET"
  ? new Promise((resolve) => { release = () => resolve(state(0)()); }) : state(600)());
const late = loadRootAccess();
await submit();
release();
await late;
assert.equal(indicator.textContent, "root 10m");
console.log("Accesso root temporaneo verificato");
})().catch((error) => { console.error(error); process.exitCode = 1; });
