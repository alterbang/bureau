const assert = require("node:assert/strict");

class Element {
  constructor() {
    this.listeners = {};
    this.hidden = false;
    this.open = false;
    this.value = "";
    this.textContent = "";
    this.dataset = {};
    this.focused = false;
  }
  addEventListener(name, callback) { this.listeners[name] = callback; }
  fire(name, event = {}) { return this.listeners[name]?.({ preventDefault() {}, ...event }); }
  showModal() { this.open = true; }
  close() { this.open = false; }
  focus() { this.focused = true; }
}

const elements = new Map([
  ["bureauDialog", new Element()],
  ["bureauDialogMessage", new Element()],
  ["bureauDialogField", new Element()],
  ["bureauDialogConfirm", new Element()],
  ["bureauDialogCancel", new Element()],
]);
const window = { bureauI18n: { t: (key) => ({ "common.cancel": "Annulla" })[key] || key } };
const document = { getElementById: (id) => elements.get(id) };

(async () => {
  const { createBureauDialog } = await import("../static/modules/bureau-dialog.js");
  const dialog = createBureauDialog({ window, document });
  const dialogEl = elements.get("bureauDialog");
  const field = elements.get("bureauDialogField");
  const confirmButton = elements.get("bureauDialogConfirm");
  const cancelButton = elements.get("bureauDialogCancel");

  // Confirm: resolves true on OK, the dialog closes and the label is applied.
  let result = dialog.confirm({ message: "Elimina?", confirmLabel: "Elimina" });
  assert.equal(dialogEl.open, true);
  assert.equal(field.hidden, true);
  assert.equal(confirmButton.textContent, "Elimina");
  assert.equal(cancelButton.textContent, "Annulla");
  confirmButton.fire("click");
  assert.equal(await result, true);
  assert.equal(dialogEl.open, false);

  // Cancel button and Escape both resolve false.
  result = dialog.confirm({ message: "Elimina?", confirmLabel: "Elimina" });
  cancelButton.fire("click");
  assert.equal(await result, false);
  result = dialog.confirm({ message: "Elimina?", confirmLabel: "Elimina" });
  dialogEl.fire("cancel");
  assert.equal(await result, false);
  assert.equal(dialogEl.open, false);

  // Prompt: resolves the entered text, null on cancel; Enter submits single-line fields.
  result = dialog.prompt({ message: "Titolo", value: "Vecchio", confirmLabel: "Rinomina" });
  assert.equal(field.hidden, false);
  assert.equal(field.value, "Vecchio");
  field.value = "Nuovo";
  field.fire("keydown", { key: "Enter", shiftKey: false });
  assert.equal(await result, "Nuovo");

  result = dialog.prompt({ message: "Titolo", value: "x", confirmLabel: "Rinomina" });
  cancelButton.fire("click");
  assert.equal(await result, null);

  // Multiline fields keep Enter for line breaks.
  result = dialog.prompt({ message: "JSON", value: "{}", confirmLabel: "Salva", multiline: true });
  field.value = "{\n}";
  field.fire("keydown", { key: "Enter", shiftKey: false });
  assert.equal(dialogEl.open, true);
  confirmButton.fire("click");
  assert.equal(await result, "{\n}");

  // Opening a dialog while another is open cancels the previous one.
  const first = dialog.confirm({ message: "Primo", confirmLabel: "OK" });
  const second = dialog.confirm({ message: "Secondo", confirmLabel: "OK" });
  assert.equal(await first, false);
  confirmButton.fire("click");
  assert.equal(await second, true);

  console.log("Dialog Bureau: conferma, annullamento, Escape, testo e sostituzione verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
