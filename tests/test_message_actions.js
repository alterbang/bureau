const assert = require("node:assert/strict");

class Element {
  constructor() {
    this.children = [];
    this.handlers = {};
    this.style = {};
    this.attributes = {};
    this.isConnected = true;
  }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  closest() { return this.interactive ? this : null; }
  matches() { return !!this.open; }
  showPopover() { this.open = true; }
  hidePopover() { this.open = false; }
  getBoundingClientRect() { return { left: 20, bottom: 30, width: 100, height: 80 }; }
}

(async () => {
  const { createMessageActions } = await import("../static/modules/message-actions.js");
  let scheduled;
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
    setTimeout(callback, delay) { assert.equal(delay, 550); scheduled = callback; return 1; },
    clearTimeout() { scheduled = null; },
    Event: class { constructor(type) { this.type = type; } },
  };
  const document = { createElement: () => new Element(), createElementNS: () => new Element() };
  const { attachReceivedMessageActions } = createMessageActions({
    window, document, messagesEl, input, showNotice: (text) => { notice = text; },
  });
  const message = new Element();
  attachReceivedMessageActions(message, "**Hello**\n\nworld");
  const down = { target: message, isPrimary: true, button: 0, pointerId: 1, clientX: 290, clientY: 190 };
  message.handlers.pointerdown(down);
  message.handlers.pointermove({ pointerId: 1, clientX: 270, clientY: 190 });
  assert.equal(scheduled, null);
  message.handlers.pointerdown(down);
  messagesEl.handlers.scroll();
  assert.equal(scheduled, null);
  message.handlers.pointerdown({ ...down, target: { closest: () => true } });
  assert.equal(scheduled, null);
  message.handlers.pointerdown(down);
  scheduled();
  const panel = message.children[0];
  assert.equal(panel.open, true);
  assert.equal(panel.style.left, "192px");
  assert.equal(panel.style.top, "112px");
  assert.deepEqual(panel.children.map((button) => button.children[1].textContent),
    ["chat.message.copy", "chat.message.quote"]);
  await panel.children[0].handlers.click();
  assert.equal(copied, "**Hello**\n\nworld");
  failCopy = true;
  await panel.children[0].handlers.click();
  assert.equal(notice, "chat.message.copyFailed");
  let prevented = false;
  message.handlers.contextmenu({ target: message, clientX: 0, clientY: 0,
    preventDefault() { prevented = true; } });
  assert(prevented);
  panel.children[1].handlers.click();
  assert.equal(input.value, "draft\n\n> **Hello**\n> \n> world\n\n text");
  assert.equal(input.event.type, "input");
  assert(input.focused);
  input.disabled = true;
  message.handlers.contextmenu({ target: message, clientX: 10, clientY: 10, preventDefault() {} });
  assert(panel.children[1].disabled);
  messagesEl.handlers.scroll();
  assert.equal(panel.open, false);
  console.log("Azioni messaggio: verifiche superate");
})().catch((error) => { console.error(error); process.exitCode = 1; });
