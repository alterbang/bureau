const assert = require("node:assert/strict");

class Element {
  constructor() {
    this.children = [];
    this.handlers = {};
    this.style = {};
    this.attributes = {};
    this.isConnected = true;
    this.className = "";
    this.classList = { add: (name) => { this.className += ` ${name}`; } };
  }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  closest() { return this.interactive ? this : null; }
  matches() { return !!this.open; }
  showPopover() {
    this.open = true;
    this.handlers.toggle?.({ newState: "open" });
  }
  hidePopover() {
    this.open = false;
    this.handlers.toggle?.({ newState: "closed" });
  }
  getBoundingClientRect() { return { left: 20, bottom: 30, width: 100, height: 80 }; }
}

(async () => {
  const { createMessageActions } = await import("../static/modules/message-actions.js");
  let copied;
  let notice;
  let failCopy = false;
  const messagesEl = new Element();
  const input = {
    value: "draft text", selectionStart: 5, selectionEnd: 10, disabled: false,
    setRangeText(value, start, end) {
      this.value = this.value.slice(0, start) + value + this.value.slice(end);
    },
    dispatchEvent(event) { this.event = event; },
    focus() { this.focused = true; },
  };
  const window = {
    innerWidth: 300, innerHeight: 200,
    bureauI18n: { t: (key) => key },
    navigator: { clipboard: { async writeText(text) {
      if (failCopy) throw new Error("denied");
      copied = text;
    } } },
    Event: class { constructor(type) { this.type = type; } },
  };
  const document = { createElement: () => new Element(), createElementNS: () => new Element() };
  const { attachReceivedMessageActions } = createMessageActions({
    window, document, messagesEl, input, showNotice: (text) => { notice = text; },
  });
  const message = new Element();
  attachReceivedMessageActions(message, "**Hello**\n\nworld");
  assert(message.className.includes("has-message-actions"));
  const trigger = message.children[0];
  assert.equal(trigger.type, "button");
  assert.equal(trigger.className, "message-context-trigger");
  assert.equal(trigger.attributes["aria-label"], "chat.message.actions");
  assert.equal(trigger.children[0].children.length, 3);
  trigger.handlers.click();
  const panel = message.children[1];
  assert.equal(panel.open, true);
  assert.equal(trigger.attributes["aria-expanded"], "true");
  assert.equal(panel.style.left, "20px");
  assert.equal(panel.style.top, "30px");
  assert.deepEqual(panel.children.map((button) => button.children[1].textContent),
    ["chat.message.copy", "chat.message.quote"]);
  await panel.children[0].handlers.click();
  assert.equal(copied, "**Hello**\n\nworld");
  failCopy = true;
  await panel.children[0].handlers.click();
  assert.equal(notice, "chat.message.copyFailed");
  panel.children[1].handlers.click();
  assert.equal(input.value, "draft\n\n> **Hello**\n> \n> world\n\n text");
  assert.equal(input.event.type, "input");
  assert(input.focused);
  input.disabled = true;
  trigger.handlers.click();
  assert(panel.children[1].disabled);
  messagesEl.handlers.scroll();
  assert.equal(panel.open, false);
  assert.equal(trigger.attributes["aria-expanded"], "false");
  console.log("Azioni messaggio: verifiche superate");
})().catch((error) => { console.error(error); process.exitCode = 1; });
