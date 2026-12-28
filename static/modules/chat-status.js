export function createChatStatus({
  document, window, chatUsageEl, messagesEl, chatCwdNames, chatBranches,
  chatBranchDirty, chatUsages, chatContexts, chatQueues, formatChatUsage,
  getCurrentChatId, getPendingChatId, renderInspector, jsonRequest,
  loadChatQueue, loadChatList, showNotice, chatProviders, providerSupports,
  beginSuggestionSync = () => () => {},
}) {
const usagePanels = new Map();
let renderedUsage;

async function loadUsageStatus(chatId) {
  const provider = chatProviders.get(chatId);
  if (!providerSupports(provider, "usage_limits")) return;
  const syncSuggestion = beginSuggestionSync(chatId);
  try {
    const data = await jsonRequest(`/api/chats/${chatId}/usage-status`, "GET");
    if (data.context) chatContexts.set(chatId, data.context);
    syncSuggestion(data.suggestion);
  } catch (error) {
    if (getCurrentChatId() === chatId) {
      showNotice(window.bureauI18n.t("usage.status.loadFailed", { error: error.message }));
    }
    return;
  }
  if (getCurrentChatId() === chatId) renderChatUsage();
}

// Panels outlive their triggers, so a refresh does not close an open one.
function usageDetailButton(kind, label, rows) {
  let panel = usagePanels.get(kind);
  if (!panel) {
    panel = document.createElement("div");
    panel.className = "msg-metadata-popover";
    panel.setAttribute("popover", "auto");
    panel.setAttribute("role", "note");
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
  panel.replaceChildren(...rows.map(([name, value]) => {
    const row = document.createElement("div");
    const title = document.createElement("strong");
    const detail = document.createElement("span");
    title.textContent = `${name}: `;
    detail.textContent = value;
    row.append(title, detail);
    return row;
  }));
  const button = document.createElement("button");
  button.type = "button";
  button.className = `chat-${kind}`;
  button.setAttribute("aria-label", label);
  button.setAttribute("aria-expanded", String(panel.matches(":popover-open")));
  button.popoverTargetElement = panel;
  return button;
}

function labelWithIcon(className, tag, attributes, text) {
  const element = document.createElement("span");
  element.className = className;
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("class", "chat-status-icon");
  icon.setAttribute("viewBox", "0 0 24 24");
  icon.setAttribute("aria-hidden", "true");
  const glyph = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) glyph.setAttribute(name, value);
  icon.append(glyph);
  const label = document.createElement("span");
  label.textContent = text;
  element.append(icon, label);
  return element;
}

function renderChatUsage() {
  const currentChatId = getCurrentChatId();
  const pendingChatId = getPendingChatId();
  // Even a chat not yet started shows the inherited directory.
  const chatId = currentChatId || pendingChatId;
  // Unchanged content keeps its elements, and with them the keyboard focus.
  const signature = JSON.stringify([
    chatId, currentChatId, chatCwdNames.get(chatId), chatBranches.get(currentChatId),
    chatBranchDirty.get(currentChatId), chatUsages.get(currentChatId),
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
    const cwdEl = labelWithIcon("chat-cwd-name", "path", {
      d: "M3 7a2 2 0 0 1 2-2h4l2 2.5h8a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    }, cwdName);
    cwdEl.title = window.bureauI18n.t("inspector.cwd.title", {
      directory: cwdName,
    });
    chatUsageEl.append(cwdEl);
  }
  const branch = chatBranches.get(currentChatId);
  if (branch) {
    const dirty = chatBranchDirty.get(currentChatId) === true;
    const branchEl = labelWithIcon(
      "chat-branch", "use", { href: "#branchGlyph" }, `${branch}${dirty ? "*" : ""}`,
    );
    branchEl.title = window.bureauI18n.t(
      dirty ? "inspector.git.branchDirty" : "inspector.git.branch",
      { branch },
    );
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
      contextEl = usageDetailButton("context", `${window.bureauI18n.t("usage.context.aria")}: ${contextText}`,
        context.categories.map((item) => [item.name, formatTokens(item.tokens)]));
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
