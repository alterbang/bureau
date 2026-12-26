export function createChatCommand({
  state, window, document, localStorage, AUTO_TIER_STORAGE_KEY, REASONING_EFFORT_STORAGE_KEY,
  jsonRequest, addMessage, loadChatList, isCopilotProvider,
  chatProviders, chatAutoTiers, chatReasoningEfforts, setModelControls,
  modelStorageKey, chatModels, loadChatBranch, chatCwdNames, directoryName, setInBureauDirectory,
  renderChatUsage, loadInspectorGitStatus, inspectorPanel, chatUsages, showNotice,
  currentChatJob = () => null,
}) {
const pendingReleases = new Map();
const currentChatId = () => state.currentChatId || state.pendingChatId;

function renderPendingRelease() {
  const chatId = currentChatId();
  const pending = pendingReleases.get(chatId);
  if (!pending || pending.element?.isConnected) return;
  if (pending.kind === "commit-scope") {
    renderCommitScopeChoices(chatId, pending);
    return;
  }
  const release = pending.proposal;
  const isCommit = pending.kind === "commit";
  const preview = isCommit ? window.bureauI18n.t("command.git.commitConfirm", {
    message: release.message,
  }) : window.bureauI18n.t("command.git.releaseConfirm", {
    repository: release.repository, branch: release.branch, head: release.head,
    tag: release.tag, message: release.message,
  });
  const message = addMessage(
    `${window.bureauI18n.t(isCommit ? "command.git.commitGeneratedNotice" : "command.git.releaseGeneratedNotice")}\n\n${preview}`,
    "bot",
  );
  const actions = document.createElement("div");
  actions.className = "interaction-choices inline-choices";
  actions.setAttribute("role", "group");
  actions.setAttribute("aria-label", window.bureauI18n.t("command.git.releaseRevisionHint"));
  for (const [label, approve] of [
    ["command.git.releaseApprove", true], ["command.git.releaseCancel", false],
  ]) {
    const button = document.createElement("button");
    button.type = "button";
    if (approve) button.className = "primary";
    button.textContent = window.bureauI18n.t(label);
    button.disabled = pending.inFlight;
    button.addEventListener("click", () => void finishRelease(chatId, pending, approve));
    actions.append(button);
  }
  message.insertBefore(actions, message.querySelector(".msg-metadata"));
  pending.element = message;
  pending.actions = actions;
}

function renderCommitScopeChoices(chatId, pending) {
  const message = addMessage(window.bureauI18n.t("git.commit_scope.description"), "bot");
  const actions = document.createElement("div");
  actions.className = "interaction-choices inline-choices";
  actions.setAttribute("role", "group");
  actions.setAttribute("aria-label", window.bureauI18n.t("git.commit_scope.description"));
  for (const [label, scope] of [
    ["git.commit_scope.staged", "staged"], ["git.commit_scope.all", "all"], ["common.cancel", null],
  ]) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = window.bureauI18n.t(label);
    button.disabled = pending.inFlight;
    button.addEventListener("click", () => void chooseCommitScope(chatId, pending, scope));
    actions.append(button);
  }
  message.insertBefore(actions, message.querySelector(".msg-metadata"));
  pending.element = message;
  pending.actions = actions;
}

async function chooseCommitScope(chatId, pending, scope) {
  if (pending.inFlight || state.busy || pendingReleases.get(chatId) !== pending) return;
  if (scope && currentChatJob()) {
    showNotice(window.bureauI18n.t("command.git.releaseJobBusy"));
    return;
  }
  if (!scope) {
    pendingReleases.delete(chatId);
    if (currentChatId() === chatId) addMessage(window.bureauI18n.t("command.git.commitCancelled"), "bot");
    return;
  }
  pending.inFlight = true;
  pending.actions?.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  try {
    const data = await jsonRequest("/api/command", "POST", {
      command: pending.command, chat_id: chatId, commit_scope: scope,
    });
    if (!data.commit_confirmation) throw new Error(window.bureauI18n.t("command.git.releaseRevisionFailed"));
    pendingReleases.set(chatId, {
      command: pending.command, kind: "commit", proposal: data.commit_confirmation,
    });
    if (currentChatId() === chatId) renderPendingRelease();
  } catch (error) {
    pending.inFlight = false;
    pending.actions?.querySelectorAll("button").forEach((button) => { button.disabled = false; });
    showNotice(error.message);
  }
}

function hasPendingRelease() {
  return pendingReleases.has(currentChatId());
}

function canRevisePendingRelease() {
  const pending = pendingReleases.get(currentChatId());
  return !!pending && !pending.inFlight && pending.kind !== "commit-scope";
}

async function finishRelease(chatId, pending, approve) {
  if (pending.inFlight || state.busy || pendingReleases.get(chatId) !== pending) return;
  if (approve && currentChatJob()) {
    showNotice(window.bureauI18n.t("command.git.releaseJobBusy"));
    return;
  }
  pending.inFlight = true;
  pending.actions?.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  if (!approve) {
    pendingReleases.delete(chatId);
    if (currentChatId() === chatId) addMessage(window.bureauI18n.t(
      pending.kind === "commit" ? "command.git.commitPreviewCancelled" : "command.git.releaseCancelled",
    ), "bot");
    return;
  }
  try {
    const data = await jsonRequest("/api/command", "POST", {
      command: pending.command, chat_id: chatId,
      [pending.kind === "commit" ? "commit_confirmation" : "release_confirmation"]: pending.proposal,
    });
    if (currentChatId() === chatId) {
      if (data.notice) addMessage(data.notice, "bot status", null, null, null, [], false, null, null, window.bureauI18n.t("chat.notice.title"));
      addMessage(data.reply || window.bureauI18n.t("command.executed"), "bot");
      await loadChatBranch(chatId);
    } else {
      showNotice(data.reply || window.bureauI18n.t("command.executed"));
    }
  } catch (error) {
    showNotice(error.message);
  } finally {
    pendingReleases.delete(chatId);
  }
}

async function revisePendingRelease(text) {
  const chatId = currentChatId();
  const pending = pendingReleases.get(chatId);
  if (!pending || pending.inFlight || pending.kind === "commit-scope") return false;
  pending.inFlight = true;
  pending.actions?.querySelectorAll("button").forEach((button) => { button.disabled = true; });
  try {
    const data = await jsonRequest("/api/command", "POST", {
      command: pending.command, chat_id: chatId,
      [pending.kind === "commit" ? "commit_confirmation" : "release_confirmation"]: pending.proposal,
      [pending.kind === "commit" ? "commit_revision" : "release_revision"]: text,
    });
    const proposal = pending.kind === "commit" ? data.commit_confirmation : data.release_confirmation;
    if (!proposal) throw new Error(window.bureauI18n.t("command.git.releaseRevisionFailed"));
    pending.proposal = proposal;
    pending.element = null;
    return true;
  } finally {
    pending.inFlight = false;
    if (currentChatId() === chatId) {
      if (pending.element?.isConnected) {
        pending.actions.querySelectorAll("button").forEach((button) => { button.disabled = false; });
      } else {
        renderPendingRelease();
      }
    }
  }
}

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
  const data = await jsonRequest("/api/command", "POST", {
    command: text, chat_id: chatId,
  });
  if (data.commit_scope_required) {
    pendingReleases.set(chatId, { command: text, kind: "commit-scope" });
    if (currentChatId() === chatId) renderPendingRelease();
    return true;
  }
  if (data.release_confirmation || data.commit_confirmation) {
    const kind = data.commit_confirmation ? "commit" : "release";
    pendingReleases.set(chatId, {
      command: text, kind, proposal: data.commit_confirmation || data.release_confirmation,
    });
    if (currentChatId() === chatId) renderPendingRelease();
    return true;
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
      setInBureauDirectory(cwdChatId, data.in_bureau);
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


  return { sendCommand, hasPendingRelease, canRevisePendingRelease, revisePendingRelease, renderPendingRelease };
}
