const CHAT_LIST_VIEW_STORAGE_KEY = "copilot-chat-list-view-v2";

export function restoreChatListView({ localStorage, showNotice, window }) {
  let view = "folders";
  try {
    const saved = localStorage.getItem(CHAT_LIST_VIEW_STORAGE_KEY);
    if (saved === "history" || saved === "folders") view = saved;
    else localStorage.setItem(CHAT_LIST_VIEW_STORAGE_KEY, view);
  } catch (error) {
    showNotice(window.bureauI18n.t("chat.view.storageError", { error: error.message }));
  }
  return view;
}

export function createChatList({ chatListEl, chatListViewOptions, localStorage, showNotice, window, document, getChatListView, setChatListViewValue, getListedChats, getCurrentChatId, renderChatHeaderTitle, createChatListItem, providerSupports, providerDisplayName }) {
  function setChatListView(view, persist = true) {
    setChatListViewValue(view);
    for (const option of chatListViewOptions) {
      option.setAttribute("aria-pressed", String(option.dataset.chatListView === view));
    }
    if (persist) {
      try {
        localStorage.setItem(CHAT_LIST_VIEW_STORAGE_KEY, view);
      } catch (error) {
        showNotice(window.bureauI18n.t("chat.view.saveError", {
          error: error.message,
        }));
      }
    }
    renderChatList();
  }


  function renderChatList(preserveFolders = false) {
    renderChatHeaderTitle();
    const scrollTop = chatListEl.scrollTop;
    const folderState = preserveFolders
      ? new Map([...chatListEl.querySelectorAll(".chat-folder")]
        .map((folder) => [folder.dataset.folderKey, folder.open]))
      : new Map();
    const olderState = new Map([...chatListEl.querySelectorAll(".chat-older")]
      .map((group) => [group.dataset.groupKey, group.open]));
    chatListEl.innerHTML = "";
    if (getChatListView() !== "folders") {
      appendChatListItems(chatListEl, getListedChats(), "history", olderState);
      if (preserveFolders) chatListEl.scrollTop = scrollTop;
      return;
    }

    const folders = new Map();
    for (const chat of getListedChats()) {
      const noWorkingDirectory = !providerSupports(chat.provider, "working_directory");
      const cwd = typeof chat.cwd === "string" ? chat.cwd.trim() : "";
      const key = noWorkingDirectory
        ? `provider:${chat.provider}` : `cwd:${cwd.toLowerCase()}`;
      if (!folders.has(key)) folders.set(key, { cwd, noWorkingDirectory, chats: [] });
      folders.get(key).chats.push(chat);
    }
    for (const [key, { cwd, noWorkingDirectory, chats }] of folders) {
      const folder = document.createElement("details");
      folder.className = "chat-folder";
      folder.dataset.folderKey = key;
      folder.open = folderState.has(key) ? folderState.get(key)
        : chats.some((chat) => chat.id === getCurrentChatId());
      const summary = document.createElement("summary");
      summary.textContent = noWorkingDirectory ? providerDisplayName(chats[0].provider) : cwd
        ? cwd.split(/[\\/]/).filter(Boolean).at(-1) || cwd
        : window.bureauI18n.t("chat.folder.noDirectory");
      summary.title = noWorkingDirectory
        ? window.bureauI18n.t("chat.folder.providerSessions", {
          provider: providerDisplayName(chats[0].provider),
        })
        : cwd || window.bureauI18n.t("chat.folder.noDirectoryTitle");
      folder.appendChild(summary);
      appendChatListItems(folder, chats, key, olderState);
      chatListEl.appendChild(folder);
    }
    if (preserveFolders) chatListEl.scrollTop = scrollTop;
  }

  function appendChatListItems(container, chats, key, olderState) {
    // Le chat fissate restano in cima, sempre visibili, nell'ordine di recenza.
    const pinnedChats = chats.filter((chat) => chat.pinned);
    const otherChats = chats.filter((chat) => !chat.pinned);
    for (const chat of [...pinnedChats, ...otherChats.slice(0, 20)]) {
      container.appendChild(createChatListItem(chat));
    }
    const olderChats = otherChats.slice(20);
    if (!olderChats.length) return;
    const group = document.createElement("details");
    group.className = "chat-older";
    group.dataset.groupKey = key;
    group.open = olderState.has(key) ? olderState.get(key)
      : olderChats.some((chat) => chat.id === getCurrentChatId());
    const summary = document.createElement("summary");
    summary.textContent = window.bureauI18n.t("chat.sort.oldest");
    group.appendChild(summary);
    for (const chat of olderChats) group.appendChild(createChatListItem(chat));
    container.appendChild(group);
  }
  return { setChatListView, renderChatList };
}
