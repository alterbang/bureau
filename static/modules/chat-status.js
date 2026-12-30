const FOLDER_ICON = "M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z";
const BRANCH_ICON = "M3.5 5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0M3.5 19a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0"
  + "M15.5 8a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0-5 0M6 7.5v9M18 10.5c0 4-12 2-12 6";

export function createChatStatus({
  document, window, chatUsageEl, messagesEl, chatCwdNames, chatBranches,
  chatBranchDirty, chatUsages, chatContexts, chatQueues, formatChatUsage,
  getCurrentChatId, getPendingChatId, renderInspector, jsonRequest,
  loadChatQueue, loadChatList, showNotice, chatProviders, providerSupports,
  beginSuggestionSync = () => () => {}, startWorktreeChat, openDirectoryPicker,
}) {
const usagePanels = new Map();
let renderedUsage;

async function loadUsageStatus(chatId) {
  const provider = chatProviders.get(chatId);
  if (!providerSupports(provider, "context_usage")) return;
  const syncSuggestion = beginSuggestionSync(chatId);
  try {
    const data = await jsonRequest(`/api/chats/${chatId}/usage-status`, "GET");
    if (data.context) chatContexts.set(chatId, data.context);
    else chatContexts.delete(chatId);
    if ("suggestion" in data) syncSuggestion(data.suggestion);
  } catch (error) {
    if (getCurrentChatId() === chatId) {
      showNotice(window.bureauI18n.t("usage.status.loadFailed", { error: error.message }));
    }
    return;
  }
  if (getCurrentChatId() === chatId) renderChatUsage();
}

// Panels outlive their triggers, so a refresh does not close an open one.
function popoverButton(kind, label, role, content) {
  let panel = usagePanels.get(kind);
  if (!panel) {
    panel = document.createElement("div");
    panel.className = "msg-metadata-popover";
    panel.setAttribute("popover", "auto");
    panel.setAttribute("role", role);
    panel.addEventListener("toggle", (event) => {
      const open = event.newState === "open";
      const trigger = chatUsageEl.querySelector(`.chat-${kind}`);
      trigger?.setAttribute("aria-expanded", String(open));
      if (!open || !trigger) return;
      const anchor = trigger.getBoundingClientRect();
      const bounds = panel.getBoundingClientRect();
      panel.style.left = `${Math.max(8, Math.min(anchor.left, window.innerWidth - bounds.width - 8))}px`;
      panel.style.top = `${Math.max(8, anchor.top - bounds.height - 8)}px`;
    });
    chatUsageEl.parentElement.append(panel);
    usagePanels.set(kind, panel);
  }
  panel.replaceChildren(...content);
  const button = document.createElement("button");
  button.type = "button";
  button.className = `chat-${kind}`;
  button.setAttribute("aria-label", label);
  button.setAttribute("aria-expanded", String(panel.matches(":popover-open")));
  button.popoverTargetElement = panel;
  return button;
}

function detailRow([name, value]) {
  const row = document.createElement("div");
  const title = document.createElement("strong");
  const detail = document.createElement("span");
  title.textContent = `${name}: `;
  detail.textContent = value;
  row.append(title, detail);
  return row;
}

function branchButton(label) {
  const action = document.createElement("button");
  action.type = "button";
  action.className = "chat-branch-action";
  action.textContent = window.bureauI18n.t("chat.worktree.start");
  action.addEventListener("click", () => {
    usagePanels.get("branch").hidePopover();
    void startWorktreeChat();
  });
  return popoverButton("branch", label, "group", [action]);
}

function addIconLabel(element, path, text) {
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("class", "chat-status-icon");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("aria-hidden", "true");
  const glyph = document.createElementNS("http://www.w3.org/2000/svg", "path");
  glyph.setAttribute("d", path);
  icon.append(glyph);
  const label = document.createElement("span");
  label.textContent = text;
  element.append(icon, label);
}

function renderChatUsage() {
  const currentChatId = getCurrentChatId();
  const pendingChatId = getPendingChatId();
  // Even a chat not yet started shows the inherited directory.
  const chatId = currentChatId || pendingChatId;
  // Unchanged content keeps its elements, and with them the keyboard focus.
  const signature = JSON.stringify([
    chatId, currentChatId, chatCwdNames.get(chatId), chatBranches.get(chatId),
    chatBranchDirty.get(chatId), chatUsages.get(currentChatId),
    chatContexts.get(currentChatId),
  ]);
  if (signature === renderedUsage) {
    if (chatId) renderInspector?.();
    return;
  }
  renderedUsage = signature;
  chatUsageEl.replaceChildren();
  if (!chatId) {
    return;
  }
  const cwdName = chatCwdNames.get(chatId);
  if (cwdName) {
    const cwdEl = document.createElement("button");
    cwdEl.type = "button";
    cwdEl.className = "chat-cwd-name";
    cwdEl.setAttribute("aria-haspopup", "dialog");
    addIconLabel(cwdEl, FOLDER_ICON, cwdName);
    cwdEl.title = window.bureauI18n.t("inspector.cwd.title", {
      directory: cwdName,
    });
    cwdEl.setAttribute("aria-label", cwdEl.title);
    cwdEl.addEventListener("click", () => openDirectoryPicker());
    chatUsageEl.append(cwdEl);
  }
  const branch = chatBranches.get(chatId);
  if (branch) {
    const dirty = chatBranchDirty.get(chatId) === true;
    const title = window.bureauI18n.t(
      dirty ? "inspector.git.branchDirty" : "inspector.git.branch",
      { branch },
    );
    const branchEl = branchButton(title);
    addIconLabel(branchEl, BRANCH_ICON, `${branch}${dirty ? "*" : ""}`);
    branchEl.title = title;
    chatUsageEl.append(branchEl);
  }
  const usage = formatChatUsage(chatUsages.get(currentChatId), true);
  if (usage) {
    const usageEl = document.createElement("span");
    usageEl.className = "chat-credits";
    usageEl.textContent = usage;
    chatUsageEl.append(usageEl);
  }
  const context = chatContexts.get(currentChatId);
  if (context && Number.isInteger(context.current_tokens) && context.current_tokens >= 0
    && Number.isInteger(context.token_limit) && context.token_limit > 0
    && context.current_tokens <= context.token_limit) {
    const compactTokens = new Intl.NumberFormat(window.bureauI18n.language, {
      notation: "compact", maximumSignificantDigits: 3,
    });
    const formatTokens = (value) => value.toLocaleString(window.bureauI18n.language);
    const contextText = `${compactTokens.format(context.current_tokens)} / ${compactTokens.format(context.token_limit)}`;
    const usedPercent = context.current_tokens / context.token_limit * 100;
    const fillEl = document.createElement("span");
    fillEl.className = "chat-context-fill";
    fillEl.style.backgroundImage = `conic-gradient(var(--context-fill, var(--accent)) ${usedPercent}%, var(--border) 0)`;
    let contextEl;
    if (context.categories?.length) {
      contextEl = popoverButton("context", `${window.bureauI18n.t("usage.context.aria")}: ${contextText}`, "note",
        context.categories.map((item) => detailRow([item.name, formatTokens(item.tokens)])));
    } else {
      contextEl = document.createElement("span");
      contextEl.className = "chat-context";
    }
    if (usedPercent >= 80) contextEl.dataset.nearlyFull = "true";
    contextEl.append(fillEl, contextText);
    contextEl.title = window.bureauI18n.t("inspector.context.title", {
      current: formatTokens(context.current_tokens),
      limit: formatTokens(context.token_limit),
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


  return { renderChatUsage, renderChatQueue, loadUsageStatus };
}
