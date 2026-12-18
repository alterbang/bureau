export function initializePermissionMode({
  state, permissionModeSelects, providerSelect, chatProviders, chatModes, chatPermissions,
  providerSupports, syncPermissions, updateChatBusyState, jsonRequest, showNotice,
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
    const previous = chatId ? (chatPermissions.get(chatId)
      || (previousMode === "agent" || previousMode === "autopilot" ? ["all"] : [])) : null;
    const permissions = mode === "agent" || mode === "autopilot" ? ["all"] : [];
    state.chatListRequest += 1;
    syncPermissions(permissions, mode);
    if (chatId) {
      chatPermissions.set(chatId, permissions);
      chatModes.set(chatId, mode);
      state.permissionModeSaving = true;
      state.permissionModeSavingChatId = chatId;
      permissionModeSelects.forEach((item) => { item.disabled = true; });
      updateChatBusyState();
      try {
        await jsonRequest(`/api/chats/${chatId}/permissions`, "PUT", {
          permissions, mode,
        });
        showNotice("");
      } catch (err) {
        chatPermissions.set(chatId, previous);
        chatModes.set(chatId, previousMode);
        if ((state.currentChatId || state.pendingChatId) === chatId) {
          syncPermissions(previous, previousMode);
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
