export function createChatStatus({
  document, window, chatUsageEl, messagesEl, chatCwdNames, chatBranches,
  chatBranchDirty, chatUsages, chatContexts, chatQueues, formatChatUsage,
  getCurrentChatId, getPendingChatId, renderInspector, jsonRequest,
  loadChatQueue, loadChatList, showNotice,
}) {
function renderChatUsage() {
  const currentChatId = getCurrentChatId();
  const pendingChatId = getPendingChatId();
  chatUsageEl.replaceChildren();
  // Even a chat not yet started shows the inherited directory.
  const chatId = currentChatId || pendingChatId;
  if (!chatId) {
    return;
  }
  const cwdName = chatCwdNames.get(chatId);
  if (cwdName) {
    const cwdEl = document.createElement("span");
    cwdEl.className = "chat-cwd-name";
    cwdEl.textContent = cwdName;
    cwdEl.title = window.bureauI18n.t("inspector.cwd.title", {
      directory: cwdName,
    });
    chatUsageEl.append(cwdEl);
  }
  const branch = chatBranches.get(currentChatId);
  if (branch) {
    const branchEl = document.createElement("span");
    branchEl.className = "chat-branch";
    const dirty = chatBranchDirty.get(currentChatId) === true;
    branchEl.textContent = `↳ ${branch}${dirty ? "*" : ""}`;
    branchEl.title = window.bureauI18n.t(
      dirty ? "inspector.git.branchDirty" : "inspector.git.branch",
      { branch },
    );
    chatUsageEl.append(branchEl);
  }
  const usage = formatChatUsage(chatUsages.get(currentChatId));
  if (usage) {
    const usageEl = document.createElement("span");
    usageEl.className = "chat-credits";
    usageEl.textContent = `✦ ${usage}`;
    chatUsageEl.append(usageEl);
  }
  const context = chatContexts.get(currentChatId);
  if (context && Number.isInteger(context.current_tokens) && context.current_tokens >= 0
    && Number.isInteger(context.token_limit) && context.token_limit > 0
    && context.current_tokens <= context.token_limit) {
    const contextEl = document.createElement("span");
    contextEl.className = "chat-context";
    const compactTokens = new Intl.NumberFormat(window.bureauI18n.language, {
      notation: "compact", maximumFractionDigits: 1,
    });
    const currentTokens = compactTokens.format(context.current_tokens);
    const tokenLimit = compactTokens.format(context.token_limit);
    contextEl.textContent = window.bureauI18n.t("inspector.context.value", {
      current: currentTokens, limit: tokenLimit,
    });
    contextEl.title = window.bureauI18n.t("inspector.context.title", {
      current: context.current_tokens.toLocaleString(window.bureauI18n.language),
      limit: context.token_limit.toLocaleString(window.bureauI18n.language),
    });
    chatUsageEl.append(contextEl);
  }
  if (typeof renderInspector === "function") renderInspector();
}


function renderChatQueue(chatId) {
  if (getCurrentChatId() !== chatId) return;
  let panel = Array.from(messagesEl.children).find(
    (element) => element.dataset.chatQueue === chatId,
  );
  if (!panel) {
    panel = document.createElement("section");
    panel.dataset.chatQueue = chatId;
    panel.className = "job-controls chat-queue";
    messagesEl.append(panel);
  }
  panel.replaceChildren();
  const items = (chatQueues.get(chatId) || []).filter(
    (item) => !["cancelled", "failed", "completed"].includes(item.status),
  );
  for (const item of items) {
    const row = document.createElement("div");
    const label = document.createElement("span");
    const statusKeys = {
      queued: "job.queue.queued",
      paused: "job.queue.paused",
      dispatching: "job.queue.dispatching",
      sent: "job.queue.sent",
      completed: "job.queue.completed",
      cancelled: "job.queue.cancelled",
      failed: "job.queue.failed",
      uncertain: "job.queue.uncertain",
    };
    label.textContent = window.bureauI18n.t(
      statusKeys[item.status] || "job.queue.unknown",
    );
    label.textContent += `: ${item.content}`;
    row.append(label);
    if (["queued", "paused"].includes(item.status)) {
      const cancel = document.createElement("button");
      cancel.type = "button";
      cancel.textContent = window.bureauI18n.t("job.queue.remove");
      cancel.addEventListener("click", async () => {
        try {
          await jsonRequest(`/api/chats/${chatId}/queue/${item.id}/cancel`, "POST", {});
          await loadChatQueue(chatId);
        } catch (error) {
          showNotice(error.message);
        }
      });
      row.append(cancel);
    }
    if (item.status === "paused") {
      const resume = document.createElement("button");
      resume.type = "button";
      resume.textContent = window.bureauI18n.t("job.queue.resume");
      resume.addEventListener("click", async () => {
        try {
          await jsonRequest(`/api/chats/${chatId}/queue/${item.id}/resume`, "POST", {});
          await loadChatQueue(chatId);
          loadChatList();
        } catch (error) {
          showNotice(error.message);
        }
      });
      row.append(resume);
    }
    panel.append(row);
  }
  panel.hidden = !items.length;
  if (typeof renderInspector === "function") renderInspector();
}


  return { renderChatUsage, renderChatQueue };
}
