const assert = require("node:assert/strict");

(async () => {
  const { createAttachments } = await import("../static/modules/attachments.js");
  class Element {
    constructor() { this.children = []; this.listeners = {}; this.style = {}; this.value = ""; }
    addEventListener(type, handler) { this.listeners[type] = handler; }
    append(...items) { this.children.push(...items); }
    appendChild(item) { this.children.push(item); }
    setAttribute(name, value) { this[name] = value; }
    set innerHTML(_value) { this.children = []; }
  }
  const input = new Element();
  const previews = new Element();
  const picker = new Element();
  const button = new Element();
  const attachmentInput = new Element();
  const dropzone = new Element();
  const state = { attachedFiles: [] };
  const { addAttachments } = createAttachments({
    state, input, attachmentPreviews: previews, attachmentPicker: picker,
    attachmentInput, attachmentBtn: button, attachmentDropzone: dropzone,
    document: { createElement: () => new Element() },
    window: { bureauI18n: { t: (_key, { name }) => `Rimuovi ${name}` } },
    URL: { createObjectURL: () => "blob:test", revokeObjectURL() {} },
  });
  addAttachments(Array.from({ length: 6 }, (_, index) => ({
    name: `file-${index}`, type: index === 0 ? "image/png" : "text/plain",
  })));
  assert.equal(state.attachedFiles.length, 5);
  assert.equal(previews.children.length, 5);
  assert.equal(previews.children[0].children[0].src, "blob:test");
  assert.equal(previews.children[1].children[0].textContent, "file-1");
  previews.children[0].children[1].listeners.click();
  assert.equal(state.attachedFiles.length, 4);
  assert.equal(previews.children[0].children[0].textContent, "file-1");
  button.listeners.click();
  assert.equal(picker.hidden, true);
  assert.equal(button["aria-expanded"], "false");
  console.log("Allegati: limite, anteprime e rimozione verificati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
