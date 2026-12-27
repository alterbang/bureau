const DISMISSED_KEY = "bureau-dismissed-suggestions";

export function createPromptSuggestion({
  document, sessionStorage, input, container, dismissButton, getCurrentChatId, isAvailable, autoResize,
}) {
  const suggestions = new Map();
  const dismissed = new Map(Object.entries(JSON.parse(sessionStorage.getItem(DISMISSED_KEY) || "{}")));
  const revisions = new Map();
  const button = document.createElement("button");
  button.type = "button";
  container.prepend(button);

  function renderPromptSuggestion() {
    const text = suggestions.get(getCurrentChatId());
    container.hidden = !text || input.value !== "" || !isAvailable();
    if (!container.hidden && button.textContent !== text) button.textContent = text;
  }

  function setDismissed(chatId, text) {
    if (text) dismissed.set(chatId, text);
    else if (!dismissed.delete(chatId)) return;
    sessionStorage.setItem(DISMISSED_KEY, JSON.stringify(Object.fromEntries(dismissed)));
  }

  function setPromptSuggestion(chatId, text) {
    revisions.set(chatId, (revisions.get(chatId) || 0) + 1);
    setDismissed(chatId, null);
    if (text) suggestions.set(chatId, text);
    else suggestions.delete(chatId);
    renderPromptSuggestion();
  }

  // The server keeps a dismissed suggestion, and a live event can overtake its response.
  function beginSuggestionSync(chatId) {
    const revision = revisions.get(chatId);
    return (text) => {
      if (revisions.get(chatId) !== revision || (text && dismissed.get(chatId) === text)) return;
      setPromptSuggestion(chatId, text);
    };
  }

  function accept() {
    input.value = button.textContent;
    input.setSelectionRange(input.value.length, input.value.length);
    input.focus();
    autoResize();
    renderPromptSuggestion();
  }

  button.addEventListener("click", accept);
  dismissButton.addEventListener("click", (event) => {
    const chatId = getCurrentChatId();
    const text = suggestions.get(chatId);
    setPromptSuggestion(chatId, null);
    setDismissed(chatId, text);
    // Keyboard activation keeps a focus target; a tap must not open the keyboard.
    if (event.detail === 0) input.focus();
  });
  input.addEventListener("input", renderPromptSuggestion);
  input.addEventListener("keydown", (event) => {
    if (container.hidden || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey
      || !["Tab", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    accept();
  });
  return { renderPromptSuggestion, setPromptSuggestion, beginSuggestionSync };
}
