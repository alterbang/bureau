const assert = require("node:assert/strict");

(async () => {
  const { createPromptSuggestion } = await import("../static/modules/prompt-suggestion.js");
  const element = () => ({
    handlers: {}, value: "", textContent: "",
    addEventListener(name, handler) { this.handlers[name] = handler; },
    append(child) { this.child = child; },
    setSelectionRange() {}, focus() {},
  });
  const input = element();
  const container = element();
  let chatId = "a";
  let available = true;
  const { renderPromptSuggestion, setPromptSuggestion } = createPromptSuggestion({
    document: { createElement: element }, input, container,
    getCurrentChatId: () => chatId, isAvailable: () => available, autoResize() {},
  });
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
  console.log("Suggerimento: per chat, nascosto mentre si scrive, accettato con Tab o tocco");
})().catch((error) => { console.error(error); process.exitCode = 1; });
