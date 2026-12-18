export function createInspector({
  state, inspectorBtn, inspectorPanel, inspectorRepoContent, inspectorToolsContent,
  inspectorQueueContent, chatGitStatuses, chatCwdNames, chatBranches, chatBranchDirty,
  chatHistoricalTools, chatQueues, currentChatJob, window, document, localStorage,
  jsonRequest, showNotice,
}) {
let inspectorGitRequest = 0;
let renderedChatId;
const repoDetails = document.createElement("div");
repoDetails.className = "inspector-card-body";
const status = document.createElement("div");
status.className = "inspector-git-status";
const list = document.createElement("div");
list.className = "inspector-tool-list";
const INSPECTOR_STORAGE_KEY = "bureau-inspector-open";

function setInspectorOpen(open, persist = true) {
  if (!inspectorPanel || !inspectorBtn) return;
  inspectorPanel.hidden = !open;
  if (!open) inspectorGitRequest += 1;
  inspectorBtn.setAttribute("aria-expanded", String(open));
  inspectorBtn.setAttribute("aria-pressed", String(open));
  if (persist) {
    try {
      localStorage.setItem(INSPECTOR_STORAGE_KEY, open ? "open" : "closed");
    } catch (error) {
      showNotice(window.bureauI18n.t("inspector.storage.saveError", {
        error: error.message,
      }));
    }
  }
  if (open && typeof renderInspector === "function") {
    renderInspector();
    void loadInspectorGitStatus();
  }
}

function initializeInspector() {
  if (!inspectorPanel || !inspectorBtn) return;
  inspectorRepoContent.replaceChildren(repoDetails, status);
  inspectorToolsContent.replaceChildren(list);
  let initialOpen = false;
  try {
    initialOpen = localStorage.getItem(INSPECTOR_STORAGE_KEY) === "open";
  } catch (error) {
    showNotice(window.bureauI18n.t("inspector.storage.readError", {
      error: error.message,
    }));
  }
  setInspectorOpen(initialOpen, false);
  inspectorBtn.addEventListener("click", () => {
    setInspectorOpen(inspectorPanel.hidden);
  });
}
initializeInspector();

async function loadInspectorGitStatus() {
  const chatId = state.currentChatId || state.pendingChatId;
  const request = ++inspectorGitRequest;
  if (!chatId || inspectorPanel.hidden) return;
  if (!chatGitStatuses.get(chatId)?.lines) {
    chatGitStatuses.set(chatId, { loading: true });
  }
  renderInspector();
  try {
    const result = await jsonRequest("/api/command", "POST", {
      command: "/git status", chat_id: chatId,
    });
    if (typeof result.reply !== "string") {
      throw new Error(window.bureauI18n.t("inspector.git.invalidResponse"));
    }
    if (request !== inspectorGitRequest || (state.currentChatId || state.pendingChatId) !== chatId) return;
    const lines = result.reply.split(/\r?\n/).filter((line) => line && !line.startsWith("## "));
    chatGitStatuses.set(chatId, { lines });
  } catch (error) {
    if (request !== inspectorGitRequest || (state.currentChatId || state.pendingChatId) !== chatId) return;
    chatGitStatuses.set(chatId, { error: error.message });
  }
  renderInspector();
}

function renderInspector() {
  if (!inspectorPanel || inspectorPanel.hidden) return;
  const chatId = state.currentChatId || state.pendingChatId;
  const job = typeof currentChatJob === "function" ? currentChatJob() : null;
  if (renderedChatId !== chatId) {
    renderedChatId = chatId;
    status.scrollTop = 0;
    list.scrollTop = 0;
  }
  repoDetails.replaceChildren();
  const cwdName = chatId ? chatCwdNames.get(chatId) : null;
  const branch = state.currentChatId ? chatBranches.get(state.currentChatId) : null;
  const dirty = state.currentChatId ? chatBranchDirty.get(state.currentChatId) === true : false;
  if (cwdName) {
    const cwdRow = document.createElement("div");
    cwdRow.className = "inspector-kv";
    const k = document.createElement("span");
    k.textContent = window.bureauI18n.t("inspector.directory");
    const v = document.createElement("strong");
    v.textContent = cwdName;
    cwdRow.append(k, v);
    repoDetails.append(cwdRow);
  }
  if (branch) {
    const branchRow = document.createElement("div");
    branchRow.className = "inspector-kv";
    const k = document.createElement("span");
    k.textContent = window.bureauI18n.t("inspector.gitBranch");
    const v = document.createElement("strong");
    v.textContent = `${branch}${dirty ? " *" : ""}`;
    branchRow.append(k, v);
    repoDetails.append(branchRow);
    if (dirty) {
      const dirtyNote = document.createElement("div");
      dirtyNote.className = "inspector-muted";
      dirtyNote.textContent = window.bureauI18n.t("inspector.git.dirty");
      repoDetails.append(dirtyNote);
    }
  }
  if (!repoDetails.children.length) {
    const empty = document.createElement("span");
    empty.className = "inspector-muted";
    empty.textContent = window.bureauI18n.t("inspector.repositoryEmpty");
    repoDetails.append(empty);
  }
  const gitStatus = chatId ? chatGitStatuses.get(chatId) : null;
  if (gitStatus) {
    let text;
    if (gitStatus.loading) {
      text = window.bureauI18n.t("inspector.git.loading");
    } else if (gitStatus.error) {
      text = window.bureauI18n.t(
        "inspector.git.unavailable", { error: gitStatus.error },
      );
    } else {
      text = gitStatus.lines.length
        ? gitStatus.lines.join("\n")
        : window.bureauI18n.t("inspector.git.clean");
    }
    if (status.textContent !== text) status.textContent = text;
  }
  status.hidden = !gitStatus;

  const liveTools = Array.isArray(job?.progress?.tools) ? job.progress.tools : [];
  const pastTools = state.currentChatId ? (chatHistoricalTools.get(state.currentChatId) || []) : [];
  const tools = liveTools.length ? liveTools : pastTools.slice(-12);
  const toolsTitle = document.getElementById("inspectorToolsTitle");
  if (toolsTitle) {
    const totalCount = liveTools.length || pastTools.length;
    toolsTitle.textContent = totalCount
      ? window.bureauI18n.t("inspector.tools.executed", { count: totalCount })
      : window.bureauI18n.t("inspector.tools.none");
  }
  if (tools.length) {
    for (const [index, name] of tools.entries()) {
      const item = list.children[index] || document.createElement("div");
      item.className = "inspector-tool-item";
      if (item.textContent !== name) item.textContent = name;
      if (!list.children[index]) list.append(item);
    }
    while (list.children.length > tools.length) list.lastElementChild.remove();
  } else {
    const empty = document.createElement("span");
    empty.className = "inspector-muted";
    empty.textContent = window.bureauI18n.t("inspector.tools.empty");
    list.replaceChildren(empty);
  }

  inspectorQueueContent.replaceChildren();
  const queueItems = state.currentChatId
    ? (chatQueues.get(state.currentChatId) || []).filter(
      (item) => !["cancelled", "failed", "completed"].includes(item.status),
    )
    : [];
  if (queueItems.length) {
    for (const item of queueItems) {
      const row = document.createElement("div");
      row.textContent = window.bureauI18n.t(
        item.status === "paused" ? "inspector.queue.paused" : "inspector.queue.pending",
        { content: item.content },
      );
      inspectorQueueContent.append(row);
    }
  } else {
    const empty = document.createElement("span");
    empty.className = "inspector-muted";
    empty.textContent = window.bureauI18n.t("inspector.queue.empty");
    inspectorQueueContent.append(empty);
  }
}


  return { setInspectorOpen, loadInspectorGitStatus, renderInspector };
}
