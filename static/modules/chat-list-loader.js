export function createChatListLoader({ fetch, window, document, console, readApiResponse, showNotice, chatNotice, nextChatListRequest, getChatListRequest, getChatListLoad, setChatListLoad, getCurrentChatId, getPermissionModeSavingChatId, setListedChats, chatModels, chatProviders, chatAutoTiers, chatReasoningEfforts, chatUsages, chatModes, chatPlans, transientClaudeUsage, providerSupports, updateSlashSuggestions, setModelControls, modelSelect, renderChatUsage, adoptRunningJob, renderChatList }) {
  function loadChatList(preserveFolders = false) {
    const request = nextChatListRequest();
    const promise = applyChatList(request, preserveFolders);
    setChatListLoad({ request, promise });
    return promise;
  }

  async function applyChatList(request, preserveFolders) {
    let res;
    try {
      res = await fetch("/api/chats");
    } catch (error) {
      if (!(error instanceof TypeError)) throw error;
      showNotice(`${window.bureauI18n.t("chat.transfer.listUnavailable")}: ${error.message}`);
      return false;
    }
    if (res.status === 401) { window.location.href = "/login.html"; return false; }
    if (!res.ok) {
      const data = await readApiResponse(res);
      showNotice(data.error || window.bureauI18n.t(
        "chat.load.failed", { status: res.status },
      ));
      return false;
    }
    const chats = await res.json();
    // Callers waiting on a stale list (e.g. restoreChat on startup) receive
    // the latest one before restoring the active chat.
    if (request !== getChatListRequest()) {
      const latest = getChatListLoad();
      return latest?.request > request ? latest.promise : null;
    }
    for (const chat of chats) {
      chatModels.set(chat.id, chat.model);
      chatProviders.set(chat.id, chat.provider || "copilot");
      if (typeof chat.auto_tier === "string") chatAutoTiers.set(chat.id, chat.auto_tier);
      if (typeof chat.reasoning_effort === "string") {
        chatReasoningEfforts.set(chat.id, chat.reasoning_effort);
      } else {
        chatReasoningEfforts.delete(chat.id);
      }
    }
    if (getCurrentChatId()
        && providerSupports(chatProviders.get(getCurrentChatId()), "model_catalog")) {
      setModelControls(chatModels.get(getCurrentChatId()) || modelSelect.value, true);
    }
    for (const chat of chats) {
      const transient = providerSupports(chat.provider, "transient_usage")
        ? transientClaudeUsage.get(chat.id) : null;
      chatUsages.set(chat.id, transient?.total || chat.usage);
    }
    renderChatUsage();
    adoptRunningJob(chats.find((chat) => chat.id === getCurrentChatId()));
    setListedChats(chats);
    for (const c of chats) {
      if (c.mode && c.id !== getPermissionModeSavingChatId()) {
        chatModes.set(c.id, c.mode);
      }
      const transient = providerSupports(c.provider, "transient_usage")
        ? transientClaudeUsage.get(c.id) : null;
      chatUsages.set(c.id, transient?.total || c.usage);
      chatPlans.set(c.id, !!c.pending_plan);
    }
    renderChatList(preserveFolders);
    updateSlashSuggestions?.();
    return true;
  }

  let chatTransferRevision = null;
  let chatTransferCheckInFlight = false;
  let chatTransferCheckError = "";

  async function checkChatTransferUpdates() {
    if (document.hidden || chatTransferCheckInFlight) return;
    chatTransferCheckInFlight = true;
    try {
      const res = await fetch("/api/chat-transfers/revision", { cache: "no-store" });
      if (res.status === 401) { window.location.href = "/login.html"; return; }
      const data = await readApiResponse(res);
      if (!res.ok) throw new Error(data.error || window.bureauI18n.t(
        "error.http", { status: res.status },
      ));
      if (typeof data.revision !== "string") {
        throw new Error(window.bureauI18n.t("chat.transfer.invalidRevision"));
      }
      if (chatTransferRevision !== data.revision) {
        const loaded = await loadChatList(true);
        if (loaded === null) return;
        if (!loaded) {
          throw new Error(window.bureauI18n.t("chat.transfer.listUnavailable"));
        }
        chatTransferRevision = data.revision;
      }
      if (chatTransferCheckError && chatNotice.textContent === chatTransferCheckError) {
        showNotice("");
      }
      chatTransferCheckError = "";
    } catch (error) {
      const message = window.bureauI18n.t("chat.transfer.refreshFailed", {
        error: error.message,
      });
      if (message !== chatTransferCheckError) {
        console.error(message);
        if (!chatTransferCheckError || chatNotice.textContent === chatTransferCheckError) {
          showNotice(message);
        }
        chatTransferCheckError = message;
      }
    } finally {
      chatTransferCheckInFlight = false;
    }
  }
  return { loadChatList, checkChatTransferUpdates };
}

export function watchChatTransfers({ checkChatTransferUpdates, document, window, setInterval = globalThis.setInterval }) {
  setInterval(checkChatTransferUpdates, 5000);
  document.addEventListener("visibilitychange", checkChatTransferUpdates);
  window.addEventListener("pageshow", checkChatTransferUpdates);
  window.addEventListener("online", checkChatTransferUpdates);
  void checkChatTransferUpdates();
}
