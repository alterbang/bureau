export function createChatCommand({
  state, window, localStorage, AUTO_TIER_STORAGE_KEY, REASONING_EFFORT_STORAGE_KEY,
  jsonRequest, addMessage, loadChatList, chooseGitCommitScope, isCopilotProvider,
  chatProviders, chatAutoTiers, chatReasoningEfforts, setModelControls,
  modelStorageKey, chatModels, loadChatBranch, chatCwdNames, directoryName,
  renderChatUsage, loadInspectorGitStatus, inspectorPanel, chatUsages, showNotice,
}) {
async function sendCommand(text) {
  if (/^\/autoname(?:\s|$)/i.test(text)) {
    const chatId = state.currentChatId || state.pendingChatId;
    const data = await jsonRequest("/api/command", "POST", {
      command: text, chat_id: chatId,
    });
    addMessage(data.reply || window.bureauI18n.t("command.autoname.updated"), "bot");
    await loadChatList();
    return true;
  }
  const command = text.match(/^\/help\s*$/i)
    || text.match(/^\/cwd\s+.+$/i)
    || text.match(/^\/git(?:\s|$)/i);
  if (!command) return false;
  const chatId = state.currentChatId || state.pendingChatId;
  let data = await jsonRequest("/api/command", "POST", {
    command: text, chat_id: chatId,
  });
  if (data.release_confirmation) {
    const release = data.release_confirmation;
    const preview = window.bureauI18n.t("command.git.releaseConfirm", {
      repository: release.repository, branch: release.branch, head: release.head,
      tag: release.tag, message: release.message,
    });
    const creditNotice = release.generated
      ? `\n\n${window.bureauI18n.t("command.git.releaseGeneratedNotice")}` : "";
    if (!window.confirm(`${preview}${creditNotice}`)) {
      addMessage(window.bureauI18n.t("command.git.releaseCancelled"), "bot");
      return true;
    }
    data = await jsonRequest("/api/command", "POST", {
      command: text, chat_id: chatId, release_confirmation: release,
    });
  }
  if (data.commit_scope_required) {
    const commitScope = await chooseGitCommitScope();
    if (!commitScope) {
      addMessage(window.bureauI18n.t("command.git.commitCancelled"), "bot");
      return true;
    }
    data = await jsonRequest("/api/command", "POST", {
      command: text, chat_id: chatId, commit_scope: commitScope,
    });
  }
  if (data.model) {
    if (data.model !== "auto") {
      localStorage.setItem(AUTO_TIER_STORAGE_KEY, "");
      localStorage.removeItem(REASONING_EFFORT_STORAGE_KEY);
    }
    if (data.model !== "auto" && state.currentChatId
      && isCopilotProvider(chatProviders.get(state.currentChatId) || "copilot")) {
      try {
        await jsonRequest(`/api/chats/${state.currentChatId}/auto-tier`, "PUT", { auto_tier: "" });
        chatAutoTiers.set(state.currentChatId, "");
      } catch (err) {
        showNotice(err.message);
        return false;
      }
    }
    if (data.model !== "auto" && state.currentChatId) {
      try {
        await jsonRequest(`/api/chats/${state.currentChatId}/reasoning-effort`, "PUT", {
          reasoning_effort: null,
        });
        chatReasoningEfforts.delete(state.currentChatId);
      } catch (err) {
        showNotice(err.message);
        return false;
      }
    }
    setModelControls(data.model);
    localStorage.setItem(modelStorageKey(), data.model);
    if (state.currentChatId) chatModels.set(state.currentChatId, data.model);
  }
  if (/^\/git(?:\s|$)/i.test(text) && chatId) {
    await loadChatBranch(chatId);
  }
  if (Object.hasOwn(data, "cwd") && !Object.hasOwn(data, "branch")) {
    const cwdChatId = state.currentChatId || state.pendingChatId;
    if (cwdChatId) {
      chatCwdNames.set(cwdChatId, directoryName(data.cwd));
      renderChatUsage();
      if (typeof loadInspectorGitStatus === "function" && !inspectorPanel.hidden) void loadInspectorGitStatus();
    }
  }
  if (data.usage && state.currentChatId) chatUsages.set(state.currentChatId, data.usage);
  if (data.notice) {
    addMessage(data.notice, "bot status", null, null, null, [], false, null, null, window.bureauI18n.t("chat.notice.title"));
  }
  renderChatUsage();
  addMessage(data.reply || window.bureauI18n.t("command.executed"), "bot", data.model);
  return true;
}


  return { sendCommand };
}
