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

function folderBaseName(cwd) {
  return cwd.split(/[\\/]/).filter(Boolean).at(-1) || cwd;
}

// Chats in a worktree stay with the project they come from.
function projectDirectory(chat) {
  const directory = chat.worktree?.source || chat.cwd;
  return typeof directory === "string" ? directory.trim() : "";
}

export function createChatList({ chatListEl, chatListViewOptions, unreadFilterBtn, localStorage, showNotice, window, document, getChatListView, setChatListViewValue, getListedChats, getCurrentChatId, renderChatHeaderTitle, createChatListItem, providerSupports, providerDisplayName }) {
  let selectedFolder = null;
  let unreadOnly = false;
  let unfilteredGroups = null;
  let filteredChatIds = new Set();

  function clearSelectedFolder() {
    selectedFolder = null;
    for (const summary of chatListEl.querySelectorAll(".chat-folder > summary")) {
      summary.classList.remove("selected");
    }
  }

  function setChatListView(view, persist = true) {
    if (view !== "folders") clearSelectedFolder();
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


  let destinationPick = null;

  function finishDestinationPick(result) {
    const pick = destinationPick;
    if (!pick) return;
    destinationPick = null;
    chatListEl.classList.remove("is-picking-destination");
    renderChatList(true);
    pick.resolve(result);
  }

  // Keeps the folder tree visible and makes each working directory selectable.
  function pickCopyDestination() {
    finishDestinationPick(null);
    return new Promise((resolve) => {
      destinationPick = { resolve };
      chatListEl.classList.add("is-picking-destination");
      renderChatList(true);
      chatListEl.querySelector(".chat-destination-banner button")?.focus();
    });
  }

  function createDestinationBanner() {
    const banner = document.createElement("div");
    banner.className = "chat-destination-banner";
    banner.addEventListener("keydown", (event) => {
      if (event.key === "Escape") finishDestinationPick(null);
    });
    const heading = document.createElement("p");
    heading.className = "chat-destination-title";
    heading.textContent = window.bureauI18n.t("chat.copy.pickDestination");
    const other = document.createElement("button");
    other.type = "button";
    other.className = "chat-destination-other";
    other.textContent = window.bureauI18n.t("chat.copy.otherFolder");
    other.addEventListener("click", () => finishDestinationPick({ other: true }));
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.textContent = window.bureauI18n.t("common.cancel");
    cancel.addEventListener("click", () => finishDestinationPick(null));
    banner.append(heading, other, cancel);
    return banner;
  }

  function makeDestinationFolder(summary, cwd) {
    summary.classList.add("chat-destination-option");
    summary.tabIndex = 0;
    summary.addEventListener("click", (event) => {
      // The chevron area keeps toggling the folder; the rest selects it.
      if (event.offsetX < 18) return;
      event.preventDefault();
      finishDestinationPick({ cwd });
    });
    summary.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      finishDestinationPick({ cwd });
    });
  }

  function readGroupState() {
    const read = (selector, key) => new Map([...chatListEl.querySelectorAll(selector)]
      .map((group) => [group.dataset[key], group.open]));
    return { folders: read(".chat-folder", "folderKey"), older: read(".chat-older", "groupKey") };
  }

  function toggleUnreadFilter() {
    unreadOnly = !unreadOnly;
    if (unreadOnly) {
      unfilteredGroups = readGroupState();
      filteredChatIds = new Set();
    }
    renderChatList();
  }
  unreadFilterBtn.addEventListener("click", toggleUnreadFilter);

  // Matches the dot in the list: a running chat is not yet to be read.
  const isUnread = (chat) => Boolean(chat.unread && !chat.running);

  function updateUnreadFilter() {
    const count = getListedChats().filter(isUnread).length;
    if (!count) unreadOnly = false;
    unreadFilterBtn.hidden = !count || Boolean(destinationPick);
    unreadFilterBtn.classList.toggle("active", unreadOnly);
    const [label, action] = unreadFilterBtn.querySelectorAll("[data-unread-filter]");
    label.textContent = window.bureauI18n.t("chat.unreadFilter.count", { count });
    action.textContent = window.bureauI18n.t(
      unreadOnly ? "chat.unreadFilter.showAll" : "chat.unreadFilter.apply",
    );
  }

  function visibleChats(filtered) {
    if (!filtered) return getListedChats();
    // A chat opened from the filtered list stays there until another one is opened.
    const chats = getListedChats().filter((chat) => isUnread(chat)
      || (chat.id === getCurrentChatId() && filteredChatIds.has(chat.id)));
    filteredChatIds = new Set(chats.map((chat) => chat.id));
    return chats;
  }

  function renderChatList(preserveFolders = false) {
    renderChatHeaderTitle();
    const scrollTop = chatListEl.scrollTop;
    updateUnreadFilter();
    const filtered = unreadOnly && !destinationPick;
    const restored = unreadOnly ? null : unfilteredGroups;
    if (restored) unfilteredGroups = null;
    const groups = restored || readGroupState();
    const folderState = preserveFolders || restored ? groups.folders : new Map();
    const olderState = groups.older;
    const listedChats = visibleChats(filtered);
    chatListEl.innerHTML = "";
    if (destinationPick) chatListEl.appendChild(createDestinationBanner());
    if (getChatListView() !== "folders" && !destinationPick) {
      appendChatListItems(chatListEl, listedChats, "history", olderState, filtered);
      if (preserveFolders) chatListEl.scrollTop = scrollTop;
      return;
    }

    const folders = new Map();
    for (const chat of listedChats) {
      const noWorkingDirectory = !providerSupports(chat.provider, "working_directory");
      const cwd = projectDirectory(chat);
      const key = noWorkingDirectory
        ? `provider:${chat.provider}` : `cwd:${cwd.toLowerCase()}`;
      if (!folders.has(key)) folders.set(key, { cwd, noWorkingDirectory, chats: [] });
      folders.get(key).chats.push(chat);
    }
    if (filtered && !folders.has(selectedFolder?.key)) selectedFolder = null;
    for (const [key, { cwd, noWorkingDirectory, chats }] of folders) {
      const folder = document.createElement("details");
      folder.className = "chat-folder";
      folder.dataset.folderKey = key;
      folder.open = folderState.has(key) ? folderState.get(key)
        : filtered || chats.some((chat) => chat.id === getCurrentChatId());
      const summary = document.createElement("summary");
      summary.textContent = noWorkingDirectory ? providerDisplayName(chats[0].provider) : cwd
        ? folderBaseName(cwd)
        : window.bureauI18n.t("chat.folder.noDirectory");
      summary.title = noWorkingDirectory
        ? window.bureauI18n.t("chat.folder.providerSessions", {
          provider: providerDisplayName(chats[0].provider),
        })
        : cwd || window.bureauI18n.t("chat.folder.noDirectoryTitle");
      if (destinationPick && !noWorkingDirectory && cwd) {
        makeDestinationFolder(summary, cwd);
      } else if (!destinationPick) {
        if (selectedFolder?.key === key) summary.classList.add("selected");
        summary.addEventListener("click", () => {
          clearSelectedFolder();
          selectedFolder = !noWorkingDirectory && cwd ? { key, cwd } : null;
          if (selectedFolder) summary.classList.add("selected");
        });
      }
      folder.appendChild(summary);
      appendChatListItems(folder, chats, key, olderState, filtered);
      chatListEl.appendChild(folder);
    }
    if (preserveFolders) chatListEl.scrollTop = scrollTop;
  }

  // The history view has no folder headings, so each chat names its own folder.
  function historyFolderName(chat) {
    if (!providerSupports(chat.provider, "working_directory")) return "";
    return folderBaseName(projectDirectory(chat));
  }

  function appendChatListItems(container, chats, key, olderState, showAll) {
    const createItem = (chat) => createChatListItem(
      chat, key === "history" ? historyFolderName(chat) : "",
    );
    // Le chat fissate restano in cima, sempre visibili, nell'ordine di recenza.
    const pinnedChats = chats.filter((chat) => chat.pinned);
    const otherChats = chats.filter((chat) => !chat.pinned);
    const recentCount = showAll ? otherChats.length : 20;
    for (const chat of [...pinnedChats, ...otherChats.slice(0, recentCount)]) {
      container.appendChild(createItem(chat));
    }
    const olderChats = otherChats.slice(recentCount);
    if (!olderChats.length) return;
    const group = document.createElement("details");
    group.className = "chat-older";
    group.dataset.groupKey = key;
    group.open = olderState.has(key) ? olderState.get(key)
      : olderChats.some((chat) => chat.id === getCurrentChatId());
    const summary = document.createElement("summary");
    summary.textContent = window.bureauI18n.t("chat.sort.oldest");
    group.appendChild(summary);
    for (const chat of olderChats) group.appendChild(createItem(chat));
    container.appendChild(group);
  }
  return {
    setChatListView, renderChatList, pickCopyDestination,
    getSelectedFolderCwd: () => selectedFolder?.cwd || null,
    clearSelectedFolder,
  };
}
