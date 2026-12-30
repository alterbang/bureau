const assert = require("node:assert/strict");

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.style = {};
    this.textContent = "";
  }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  prepend(...children) { this.children.unshift(...children); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  hidePopover() { this.hiddenPopover = true; }
  getBoundingClientRect() {
    return this.className === "chat-actions-trigger"
      ? { left: 150, right: 180, top: 170, bottom: 190 }
      : { width: 140, height: 100 };
  }
}

const calls = [];
const providerDefinitions = new Map([
  ["copilot", { label: "GitHub Copilot" }],
  ["studio", { label: "Copilot Studio" }],
  ["claude", { label: "Anthropic Claude", short_label: "Claude" }],
  ["codex", { label: "OpenAI Codex", short_label: "Codex" }],
  ["antigravity", { label: "Google Antigravity", short_label: "Antigravity" }],
]);
const context = {
  document: {
    createElement: (tag) => new Element(tag),
    createElementNS: (_namespace, tag) => new Element(tag),
  },
  window: { innerWidth: 200, innerHeight: 200, bureauI18n: { t: (key) => ({
    "chat.title.untitled": "(senza titolo)",
    "chat.pin.pinned": "Chat fissata",
    "chat.actions.forTitle": "Azioni chat",
    "chat.actions.group": "Azioni chat",
    "chat.action.copy": "Copia",
    "chat.action.forward": "Inoltra",
    "chat.action.unpin": "Sblocca",
    "chat.action.pin": "Fissa in alto",
    "chat.action.rename": "Rinomina",
    "chat.action.delete": "Elimina",
  })[key] || key } },
  currentChatId: "active",
  formatChatTimestamp: () => "",
  formatChatUsage: () => "",
  providerDefinitions,
  providerDefinition(provider) {
    return providerDefinitions.get(provider === "cli" ? "copilot" : provider) || null;
  },
  providerSupports: (provider, capability) => ({
    cli: ["copy", "transfer", "rename"],
    claude: ["copy", "transfer", "rename"],
    codex: ["copy", "rename"],
    studio: ["rename"],
    antigravity: [],
  }[provider] || []).includes(capability),
  openChat: (id) => calls.push(["open", id]),
  renameChat: (id, title) => calls.push(["rename", id, title]),
  setChatPinned: async (id, pinned) => {
    calls.push(["pin", id, pinned]);
    if (id === "pin-error") throw new Error("Pin fallito");
  },
  deleteChat: (id) => calls.push(["delete", id]),
  copyChat: async (id) => { calls.push(["copy", id]); },
  sendChatToBureau: async (id) => { calls.push(["send", id]); throw new Error("Invio fallito"); },
  showNotice: (message) => calls.push(["notice", message]),
};
context.providerDisplayName = (provider) => {
  const definition = context.providerDefinition(provider);
  return definition?.short_label || definition?.label || provider;
};

(async () => {
  const { createChatActions, installChatActionsScroll } =
    await import("../static/modules/chat-actions.js");
  Object.assign(context, createChatActions({
    ...context, getCurrentChatId: () => context.currentChatId,
  }));
  let scrollHandler;
  const openPanel = new Element("div");
  context.chatListEl = {
    addEventListener(name, callback) { if (name === "scroll") scrollHandler = callback; },
    querySelector(selector) {
      assert.equal(selector, ".chat-actions-popover:popover-open");
      return openPanel;
    },
  };
  installChatActionsScroll(context.chatListEl);
  scrollHandler();
  assert.equal(openPanel.hiddenPopover, true);

  const inactive = context.createChatListItem({ id: "inactive", title: "Altra", provider: "cli" });
  assert.equal(inactive.children.length, 3);
  const unread = context.createChatListItem({ id: "unread", title: "Altra", provider: "cli", unread: true });
  assert.equal(unread.children[0].className, "chat-unread-dot");
  const running = context.createChatListItem({
    id: "running", title: "Altra", provider: "cli", unread: true, running: true,
  });
  assert.equal(running.children.length, 3, "A running chat keeps only the running dot");
  assert.equal(inactive.children[0].children[1].textContent, "GitHub Copilot");
  const [, inactiveTrigger, inactivePanel] = inactive.children;
  let stoppedInactive = false;
  inactiveTrigger.listeners.click({ stopPropagation() { stoppedInactive = true; } });
  assert.equal(stoppedInactive, true);
  assert.equal(inactiveTrigger.popoverTargetElement, inactivePanel);
  inactivePanel.children.at(-2).listeners.click();
  assert.deepEqual(calls.shift(), ["rename", "inactive", "Altra"]);
  inactivePanel.children.at(-1).listeners.click();
  assert.deepEqual(calls.shift(), ["delete", "inactive"]);
  await inactivePanel.children[0].listeners.click();
  assert.deepEqual(calls.shift(), ["copy", "inactive"]);
  await inactivePanel.children[1].listeners.click();
  assert.deepEqual(calls.shift(), ["send", "inactive"]);
  assert.deepEqual(calls.shift(), ["notice", "Invio fallito"]);
  inactive.listeners.click();
  assert.deepEqual(calls.shift(), ["open", "inactive"]);

  for (const provider of ["cli", "claude", "codex", "studio", "antigravity"]) {
    const item = context.createChatListItem({ id: "active", title: "Progetto", provider });
    const expectedProviderName = provider === "cli" ? "GitHub Copilot" : {
      claude: "Claude", codex: "Codex", antigravity: "Antigravity",
      studio: "Copilot Studio",
    }[provider];
    assert.equal(item.children[0].children[1].textContent, expectedProviderName);
    const [, trigger, panel] = item.children;
    assert.equal(trigger.children[0].tagName, "svg");
    assert.equal(trigger.children[0].children.length, 3);
    assert.equal(trigger.popoverTargetElement, panel);
    assert.equal(panel.attributes.popover, "auto");
    const labels = panel.children.map((button) => button.children[1].textContent);
    assert.deepEqual(labels, ["cli", "claude"].includes(provider)
      ? ["Copia", "Inoltra", "Fissa in alto", "Rinomina", "Elimina"]
      : provider === "codex" ? ["Copia", "Fissa in alto", "Rinomina", "Elimina"]
      : provider === "antigravity" ? ["Fissa in alto", "Elimina"]
        : ["Fissa in alto", "Rinomina", "Elimina"]);
    assert.ok(panel.children.every((button) => button.children[0].attributes["aria-hidden"] === "true"));
    if (provider !== "antigravity") {
      const renameIcon = panel.children.at(-2).children[0].children[0];
      assert.equal(renameIcon.tagName, "svg");
      assert.equal(renameIcon.attributes.viewBox, "0 0 24 24");
      assert.equal(renameIcon.children.length, 2);
    }
    if (provider === "cli" || provider === "claude") {
      for (const index of [0, 1]) {
        const svg = panel.children[index].children[0].children[0];
        assert.equal(svg.tagName, "svg");
        assert.equal(svg.attributes.viewBox, "0 0 24 24");
        assert.equal(svg.children.length, 2);
        assert.ok(svg.children.every((path) => path.tagName === "path" && path.attributes.d));
      }
      const deleteIcon = panel.children[4].children[0].children[0];
      assert.equal(deleteIcon.children.length, 3);
    }

    let stopped = 0;
    const event = { stopPropagation() { stopped++; } };
    trigger.listeners.click(event);
    panel.listeners.click(event);
    assert.equal(stopped, 2);
    panel.listeners.toggle({ newState: "open" });
    assert.equal(trigger.attributes["aria-expanded"], "true");
    assert.equal(panel.style.left, "40px");
    assert.equal(panel.style.top, "66px");
    panel.listeners.toggle({ newState: "closed" });
    assert.equal(trigger.attributes["aria-expanded"], "false");

    if (provider !== "antigravity") {
      panel.children.at(-2).listeners.click();
      assert.equal(panel.hiddenPopover, true);
      assert.deepEqual(calls.shift(), ["rename", "active", "Progetto"]);
    }
    panel.children.at(-1).listeners.click();
    assert.deepEqual(calls.shift(), ["delete", "active"]);
    if (provider === "cli" || provider === "claude") {
      await panel.children[0].listeners.click();
      assert.deepEqual(calls.shift(), ["copy", "active"]);
      await panel.children[1].listeners.click();
      assert.deepEqual(calls.shift(), ["send", "active"]);
      assert.deepEqual(calls.shift(), ["notice", "Invio fallito"]);
    }
  }
  const pinned = context.createChatListItem({
    id: "pinned", title: "Fissata", provider: "codex", pinned: true,
  });
  assert.match(pinned.className, /\bpinned\b/);
  const pinMarker = pinned.children[0].children[0].children[0];
  assert.equal(pinMarker.tagName, "svg");
  assert.equal(pinMarker.attributes["aria-label"], "Chat fissata");
  const pinnedPanel = pinned.children[2];
  const unpin = pinnedPanel.children.find((button) => button.children[1].textContent === "Sblocca");
  await unpin.listeners.click();
  assert.deepEqual(calls.shift(), ["pin", "pinned", false]);
  const failing = context.createChatListItem({ id: "pin-error", title: "Errore", provider: "codex" });
  const pin = failing.children[2].children.find(
    (button) => button.children[1].textContent === "Fissa in alto",
  );
  await pin.listeners.click();
  assert.deepEqual(calls.shift(), ["pin", "pin-error", true]);
  assert.deepEqual(calls.shift(), ["notice", "Pin fallito"]);

  assert.deepEqual(calls, []);
  console.log("Menu azioni chat: provider, apertura, posizione e azioni verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
