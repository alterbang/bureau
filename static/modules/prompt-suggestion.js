export function createPromptSuggestion({ document, input, container, getCurrentChatId, isAvailable, autoResize }) {
  const suggestions = new Map();
  const button = document.createElement("button");
  button.type = "button";
  container.append(button);

  function renderPromptSuggestion() {
    const text = suggestions.get(getCurrentChatId());
    container.hidden = !text || input.value !== "" || !isAvailable();
    if (!container.hidden && button.textContent !== text) button.textContent = text;
  }

  function setPromptSuggestion(chatId, text) {
    if (text) suggestions.set(chatId, text);
    else suggestions.delete(chatId);
    renderPromptSuggestion();
  }

  function accept() {
    input.value = button.textContent;
    input.setSelectionRange(input.value.length, input.value.length);
    input.focus();
    autoResize();
    renderPromptSuggestion();
  }

  button.addEventListener("click", accept);
  input.addEventListener("input", renderPromptSuggestion);
  input.addEventListener("keydown", (event) => {
    if (container.hidden || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey
      || !["Tab", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    accept();
  });
  return { renderPromptSuggestion, setPromptSuggestion };
}
