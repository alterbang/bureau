export function promptChatTransferRecipient(window) {
  const host = window.prompt(window.bureauI18n.t("dialog.transfer.host"))?.trim();
  if (host === undefined) return null;
  if (!host) throw new Error(window.bureauI18n.t("settings.transfer.hostnameRequired"));
  const port = window.prompt(window.bureauI18n.t("dialog.transfer.port"))?.trim();
  if (port === undefined) return null;
  return port ? { host, port } : { host };
}

export function createChatTransferActions({ window, getCurrentChatId, openChat, openDirectoryPicker, jsonRequest, loadChatList, showNotice }) {
  async function copyChat(chatId, targetDirectory = null) {
    if (targetDirectory === null) {
      if (getCurrentChatId() !== chatId && !await openChat(chatId)) {
        showNotice(window.bureauI18n.t("chat.copy.openFailed"));
        return;
      }
      await openDirectoryPicker("copy");
      return;
    }
    const data = await jsonRequest(`/api/chats/${chatId}/copy`, "POST", {
      cwd: targetDirectory.trim(),
    });
    await loadChatList();
    if (!await openChat(data.chat_id)) {
      throw new Error(window.bureauI18n.t("chat.copy.openFailed"));
    }
  }

  async function sendChatToBureau(chatId, host = null) {
    const recipient = host === null ? promptChatTransferRecipient(window) : { host: host.trim() };
    if (!recipient) return;
    if (!recipient.host) {
      throw new Error(window.bureauI18n.t("settings.transfer.hostnameRequired"));
    }
    const result = await jsonRequest(`/api/chats/${chatId}/send`, "POST", recipient);
    showNotice(result.warning || window.bureauI18n.t(
      "chat.transfer.sent", { host: recipient.host },
    ), !result.warning);
    return result;
  }
  return { copyChat, sendChatToBureau };
}
