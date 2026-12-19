export function initializePermissionMode({
  state, permissionModeSelects, providerSelect, chatProviders, chatModes,
  providerSupports, syncPermissions, selectedPermissions, updateChatBusyState, jsonRequest, showNotice,
}) {
permissionModeSelects.forEach((select) => {
  select.addEventListener("change", async () => {
    const mode = select.value;
    const chatId = state.currentChatId || state.pendingChatId;
    const activeProvider = state.currentChatId
      ? chatProviders.get(chatId) || "copilot"
      : state.pendingChatId ? state.pendingChatProvider : providerSelect.value;
    if (!providerSupports(activeProvider, "permissions")) return;
    const previousMode = chatId
      ? chatModes.get(chatId) || state.lastPermissionMode
      : state.lastPermissionMode;
    state.chatListRequest += 1;
    syncPermissions(mode);
    if (chatId) {
      chatModes.set(chatId, mode);
      state.permissionModeSaving = true;
      state.permissionModeSavingChatId = chatId;
      permissionModeSelects.forEach((item) => { item.disabled = true; });
      updateChatBusyState();
      try {
        await jsonRequest(`/api/chats/${chatId}/permissions`, "PUT", {
          permissions: selectedPermissions(), mode,
        });
        showNotice("");
      } catch (err) {
        chatModes.set(chatId, previousMode);
        if ((state.currentChatId || state.pendingChatId) === chatId) {
          syncPermissions(previousMode);
        }
        showNotice(err.message);
      } finally {
        state.chatListRequest += 1;
        state.permissionModeSaving = false;
        state.permissionModeSavingChatId = null;
        const provider = state.currentChatId
          ? chatProviders.get(state.currentChatId) || "copilot"
          : state.pendingChatId ? state.pendingChatProvider : providerSelect.value;
        permissionModeSelects.forEach((item) => {
          item.disabled = !providerSupports(provider, "permissions");
        });
        updateChatBusyState();
      }
    }
  });
});


}
