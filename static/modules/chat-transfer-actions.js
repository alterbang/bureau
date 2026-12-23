export async function promptChatTransferRecipient(window) {
  const entered = await window.bureauDialog.prompt({
    message: window.bureauI18n.t("dialog.transfer.recipient"),
    confirmLabel: window.bureauI18n.t("chat.send"),
  });
  const recipient = entered?.trim();
  if (recipient === undefined) return null;
  if (!recipient) throw new Error(window.bureauI18n.t("settings.transfer.hostnameRequired"));

  let host = recipient;
  let port;
  const bracketedIpv6 = /^\[([^\]]+)\](?::(.*))?$/.exec(recipient);
  if (bracketedIpv6) {
    [, host] = bracketedIpv6;
    port = bracketedIpv6[2];
  } else {
    const colon = recipient.indexOf(":");
    if (colon >= 0 && colon === recipient.lastIndexOf(":")) {
      host = recipient.slice(0, colon);
      port = recipient.slice(colon + 1);
    }
  }
  if (!host) throw new Error(window.bureauI18n.t("settings.transfer.hostnameRequired"));
  return port === undefined ? { host } : { host, port };
}

export function createChatTransferActions({ window, getCurrentChatId, openChat, openDirectoryPicker, pickCopyDestination, jsonRequest, loadChatList, showNotice }) {
  async function copyChat(chatId, targetDirectory = null) {
    if (targetDirectory === null) {
      const destination = await pickCopyDestination();
      if (!destination) return;
      if (!destination.other) return copyChat(chatId, destination.cwd);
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
    const recipient = host === null ? await promptChatTransferRecipient(window) : { host: host.trim() };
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
