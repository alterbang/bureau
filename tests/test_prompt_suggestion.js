const assert = require("node:assert/strict");

(async () => {
  const { createPromptSuggestion } = await import("../static/modules/prompt-suggestion.js");
  const element = () => ({
    handlers: {}, value: "", textContent: "",
    addEventListener(name, handler) { this.handlers[name] = handler; },
    prepend(child) { this.child = child; },
    setSelectionRange() {}, focus() { this.focused = true; },
  });
  const input = element();
  const container = element();
  const dismissButton = element();
  const stored = {};
  const sessionStorage = {
    getItem: (key) => stored[key] ?? null, setItem(key, value) { stored[key] = value; },
  };
  let chatId = "a";
  let available = true;
  const create = () => createPromptSuggestion({
    document: { createElement: element }, sessionStorage, input, container, dismissButton,
    getCurrentChatId: () => chatId, isAvailable: () => available, autoResize() {},
  });
  const { renderPromptSuggestion, setPromptSuggestion, beginSuggestionSync } = create();
  setPromptSuggestion("b", "altra chat");
  assert.equal(container.hidden, true);
  setPromptSuggestion("a", "esegui i test");
  assert.deepEqual([container.hidden, container.child.textContent], [false, "esegui i test"]);
  available = false;
  renderPromptSuggestion();
  assert.equal(container.hidden, true);
  available = true;
  input.value = "x";
  input.handlers.input();
  assert.equal(container.hidden, true);
  let prevented = 0;
  const press = (key, extra = {}) => input.handlers.keydown({
    key, preventDefault() { prevented += 1; }, ...extra,
  });
  press("Tab");
  assert.equal(prevented, 0);
  input.value = "";
  input.handlers.input();
  press("Tab", { shiftKey: true });
  assert.equal(prevented, 0);
  press("Tab");
  assert.deepEqual([prevented, input.value, container.hidden], [1, "esegui i test", true]);
  input.value = "";
  setPromptSuggestion("a", null);
  assert.equal(container.hidden, true);
  chatId = "b";
  renderPromptSuggestion();
  container.child.handlers.click();
  assert.equal(input.value, "altra chat");

  // La × chiude solo quel suggerimento, anche dopo un ricaricamento.
  input.value = "";
  input.focused = false;
  renderPromptSuggestion();
  assert.equal(container.hidden, false);
  dismissButton.handlers.click({ detail: 1 });
  assert.deepEqual([container.hidden, input.value, input.focused], [true, "", false]);
  beginSuggestionSync("b")("altra chat");
  assert.equal(container.hidden, true);
  const reloaded = create();
  reloaded.beginSuggestionSync("b")("altra chat");
  assert.equal(container.hidden, true);
  // Un nuovo turno può proporre lo stesso testo.
  reloaded.setPromptSuggestion("b", "altra chat");
  assert.equal(container.hidden, false);

  // Lo stato del server rimuove un suggerimento superato, ma non uno più recente.
  const late = reloaded.beginSuggestionSync("b");
  reloaded.setPromptSuggestion("b", "più recente");
  late(null);
  assert.deepEqual([container.hidden, container.child.textContent], [false, "più recente"]);
  reloaded.beginSuggestionSync("b")(null);
  assert.equal(container.hidden, true);
  console.log("Suggerimento: per chat, nascosto mentre si scrive, accettato con Tab o tocco, chiuso con ×");
})().catch((error) => { console.error(error); process.exitCode = 1; });
