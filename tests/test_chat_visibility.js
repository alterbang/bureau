const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
async function main() {
const { initializeChatVisibility, bindHeaderPopover } = await import("../static/modules/chat-header.js");
const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
const css = fs.readFileSync(path.join(__dirname, "../static/style.css"), "utf8");
const storage = new Map();

function initialize({ readError = false, writeError = false } = {}) {
  const classes = new Set();
  const notices = [];
  const controls = ["activity", "tools", "thoughts"].map((kind) => ({
    dataset: { chatVisibility: kind },
    checked: true,
    addEventListener(event, callback) {
      assert.equal(event, "change");
      this.change = callback;
    },
  }));
  initializeChatVisibility({
    i18n: { t: (key, { error }) => key === "chat.visibility.read_error"
      ? `Impossibile leggere le preferenze di visibilità: ${error}`
      : `Visibilità applicata ma non salvata nel browser: ${error}` },
    document: { querySelectorAll: () => controls },
    messagesEl: { classList: { toggle(name, enabled) {
      if (enabled) classes.add(name);
      else classes.delete(name);
    } } },
    localStorage: {
      getItem(key) {
        if (readError) throw new Error("lettura negata");
        return storage.get(key) ?? null;
      },
      setItem(key, value) {
        if (writeError) throw new Error("scrittura negata");
        storage.set(key, value);
      },
    },
    showNotice: (message) => notices.push(message),
  });
  return { controls, classes, notices };
}

let state = initialize();
assert.equal(state.classes.size, 0);
for (const control of state.controls) {
  const kind = control.dataset.chatVisibility;
  control.checked = false;
  control.change();
  assert.equal(state.classes.has(`hide-chat-${kind}`), true);
  assert.equal(storage.get(`copilot-chat-visibility-${kind}`), "disabled");
}
state = initialize();
assert.equal(state.classes.size, 3);
const tools = state.controls[1];
tools.checked = true;
tools.change();
assert.deepEqual([...state.classes], ["hide-chat-activity", "hide-chat-thoughts"]);
assert.equal(storage.get("copilot-chat-visibility-tools"), "enabled");
state = initialize();
assert.equal(state.controls[1].checked, true);
assert.equal(state.controls[0].checked, false);
assert.equal(state.controls[2].checked, false);

state = initialize({ writeError: true });
state.controls[1].checked = false;
state.controls[1].change();
assert.equal(state.classes.has("hide-chat-tools"), true);
assert.match(state.notices[0], /applicata ma non salvata/);
state = initialize({ readError: true });
assert.equal(state.classes.size, 0);
assert.equal(state.notices.length, 3);
assert.match(state.notices[0], /Impossibile leggere/);

assert.match(html, /popovertarget="visibilityPanel"/);
assert.match(html, /id="visibilityPanel"[^>]*class="chat-actions-popover visibility-panel"[^>]*popover="auto"/);
assert.match(html, /aria-label="Visibilità elementi chat"/);
for (const kind of ["activity", "tools", "thoughts"]) {
  assert.match(html, new RegExp(`type="checkbox" data-chat-visibility="${kind}" checked`));
}
assert.match(css, /\.messages\.hide-chat-activity \.msg\.pending/);
assert.match(css, /\.messages\.hide-chat-tools \.activity-log/);
assert.match(css, /\.messages\.hide-chat-thoughts \.msg\.thought/);
assert.match(css, /\.messages\.hide-chat-thoughts \.thought-progress\s*\{\s*display: none;/);

const popoverAttrs = {};
const toggleListeners = {};
const mockTrigger = {
  setAttribute(name, value) { popoverAttrs[name] = value; },
  getBoundingClientRect: () => ({ left: 300, right: 334, top: 10, bottom: 44 }),
};
const mockPanel = {
  style: {},
  addEventListener(name, cb) { toggleListeners[name] = cb; },
  getBoundingClientRect: () => ({ width: 160, height: 120 }),
};
bindHeaderPopover(mockTrigger, mockPanel, { innerWidth: 400, innerHeight: 300 });
toggleListeners.toggle({ newState: "open" });
assert.equal(popoverAttrs["aria-expanded"], "true");
assert.equal(mockPanel.style.left, "174px");
assert.equal(mockPanel.style.top, "48px");
toggleListeners.toggle({ newState: "closed" });
assert.equal(popoverAttrs["aria-expanded"], "false");

console.log("Visibilità chat: toggle indipendenti, persistenza, errori, posizionamento popover e filtri live/storico.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
