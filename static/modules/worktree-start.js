export function createWorktreeStart({ button, jsonRequest, showNotice, getPendingChatId, isAllowed, startWorktreeChat }) {
  let available = false;
  let request = 0;
  let starting = false;

  function renderWorktreeStart() {
    button.hidden = !available || !isAllowed();
    button.disabled = starting;
  }

  async function refreshWorktreeStart() {
    const current = ++request;
    const chatId = getPendingChatId();
    available = false;
    renderWorktreeStart();
    try {
      const data = await jsonRequest(
        `/api/worktree${chatId ? `?chat_id=${encodeURIComponent(chatId)}` : ""}`, "GET",
      );
      if (current !== request) return;
      available = data.available;
    } catch (error) {
      if (current === request) showNotice(error.message);
    }
    renderWorktreeStart();
  }

  button.addEventListener("click", async () => {
    starting = true;
    renderWorktreeStart();
    try {
      await startWorktreeChat();
    } finally {
      starting = false;
      renderWorktreeStart();
    }
  });
  return { renderWorktreeStart, refreshWorktreeStart };
}
