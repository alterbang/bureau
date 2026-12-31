const DESKTOP_LIMIT = 6;
const MOBILE_LIMIT = 4;
const FILE_SEARCH_DELAY = 120;

export function createSlashSuggestions({ window, input, slashSuggestions, slashBtn, document, autoResize, canUseMcpMentions, getMcpServers, getCurrentChatId, getCurrentChatProvider, getCurrentChatMetadata, getProviderCommands, getPendingChatId, getPendingChatProvider, providerSelect, providerSupports, providerDefinition, jsonRequest, showNotice, isRootAccessAvailable = () => false }) {
  // The tab chosen by the user; a search may temporarily show the other one.
  let preferredTab = "bureau";
  let opened = false;
  let dismissed = false;
  let expanded = false;
  let pinned = false;
  let editingCommand = false;
  let context = null;
  let rendered = null;
  let fileSearch = { key: null, files: [], timer: null };
  let commandRequest = null;
  let commandCatalog = null;

  const t = (key, parameters) => window.bureauI18n.t(key, parameters);

  function activeProvider() {
    return getCurrentChatId()
      ? getCurrentChatProvider()
      : getPendingChatId() ? getPendingChatProvider() : providerSelect.value;
  }

  function contextKey() {
    return JSON.stringify([
      input.value, getCurrentChatId(), getPendingChatId(), activeProvider(),
    ]);
  }

  // The command may precede a draft: only its own token is being searched.
  function isEditingCommand() {
    const command = input.value.match(/^\s*\/\S*/)?.[0];
    return Boolean(command)
      && (command.length === input.value.length || input.selectionStart <= command.length);
  }

  function bureauCommands(provider) {
    const command = (value, key) => ({ value, description: t(key) });
    return [
      ...(providerSupports(provider, "git_commands") ? [command("/git", "chat.commands.git")] : []),
      ...(providerSupports(provider, "image_generation") ? [command("/image ", "chat.commands.image")] : []),
      ...(providerSupports(provider, "working_directory")
        ? [command("/cwd", "chat.commands.cwd"), command("/worktree", "chat.worktree.start"), command("/badge", "chat.commands.badge"), command("/bureau", "chat.commands.badge")] : []),
      command("/autoname", "chat.commands.autoname"),
      ...(isRootAccessAvailable() ? [command("/root ", "chat.commands.root")] : []),
      command("/help", "chat.commands.help"),
    ];
  }

  function nativeCommands(provider) {
    let commands;
    if (providerSupports(provider, "composer_commands")) {
      commands = loadComposerCommands(provider);
    } else if (providerSupports(provider, "native_session_metadata")) {
      commands = getCurrentChatMetadata?.()?.commands || getProviderCommands?.(provider);
    }
    return (Array.isArray(commands) ? commands : [])
      .filter((command) => typeof command?.name === "string"
        && /^\/[A-Za-z0-9._:-]{1,80}$/.test(command.name))
      .map((command) => ({ value: `${command.name} `, description: command.description || "" }));
  }

  function composerCommandParameters(provider) {
    const chatId = getCurrentChatId() || getPendingChatId();
    return new URLSearchParams({ provider, ...(chatId ? { chat_id: chatId } : {}) }).toString();
  }

  function loadComposerCommands(provider) {
    const key = composerCommandParameters(provider);
    if (commandRequest?.key !== key) {
      const request = { key };
      commandRequest = request;
      void (async () => {
        try {
          const { commands } = await jsonRequest(`/api/composer-commands?${key}`, "GET");
          if (!Array.isArray(commands)) throw new Error(t("chat.commands.loadFailed"));
          if (commandRequest !== request || composerCommandParameters(activeProvider()) !== key) return;
          commandCatalog = { key, commands };
          request.loaded = true;
          updateSlashSuggestions();
        } catch (error) {
          if (commandRequest !== request || composerCommandParameters(activeProvider()) !== key) return;
          commandCatalog = null;
          updateSlashSuggestions();
          showNotice(error.message);
        }
      })();
    }
    return commandRequest.loaded ? commandCatalog.commands : [];
  }

  function isNativeSkill(text) {
    if (!commandCatalog) return false;
    const provider = activeProvider();
    if (commandCatalog.key !== composerCommandParameters(provider)) return false;
    const name = text.trim().split(/\s+/, 1)[0].toLowerCase();
    return commandCatalog.commands.some(
      (command) => command?.skill === true && typeof command.name === "string"
        && command.name.toLowerCase() === name,
    );
  }

  function subcommands(value, provider) {
    let commands = null;
    if (/^\/image\s/i.test(value) && providerSupports(provider, "image_generation")) {
      commands = ["/image low ", "/image medium ", "/image high "];
    } else if (providerSupports(provider, "git_commands")) {
      if (/^\/git\s+branch(?:\s|$)/i.test(value)) {
        commands = ["/git branch create ", "/git branch switch ", "/git branch delete "];
      } else if (/^\/git(?:\s|$)/i.test(value)) {
        commands = [
          "/git commit ", "/git pull", "/git push", "/git release", "/git status", "/git branch",
        ];
      }
    }
    return commands?.filter((command) => command.toLowerCase().startsWith(value.toLowerCase()))
      .map((command) => ({ value: command, description: "", nested: true })) || null;
  }

  function search(commands, query) {
    if (!query) return commands;
    const position = (command) => command.value.trim().toLowerCase().indexOf(query, 1);
    return commands.filter((command) => position(command) > 0)
      .sort((left, right) => (position(left) !== 1) - (position(right) !== 1));
  }

  function hide() {
    rendered = null;
    slashSuggestions.replaceChildren();
    slashSuggestions.hidden = true;
    slashBtn.setAttribute("aria-expanded", "false");
  }

  function render({ rows, query = "", tabs = [], activeTab = null, remaining = 0 }) {
    const key = JSON.stringify([rows, query, tabs, activeTab, remaining]);
    slashSuggestions.hidden = false;
    slashBtn.setAttribute("aria-expanded", "true");
    // Background list refreshes must not reset scrolling or keyboard focus.
    if (key === rendered) return;
    rendered = key;
    const panel = document.createElement("div");
    panel.className = "slash-panel";
    const list = document.createElement("div");
    list.className = "slash-list";
    for (const row of rows) list.append(createRow(row, query));
    panel.append(list);
    if (remaining) {
      const more = document.createElement("button");
      more.type = "button";
      more.className = "slash-more";
      more.textContent = t("chat.commands.more", { count: remaining });
      more.addEventListener("click", (event) => {
        expanded = true;
        updateSlashSuggestions();
        if (event?.detail === 0) {
          slashSuggestions.querySelectorAll(".slash-item")[rows.length]?.focus();
        }
      });
      panel.append(more);
    }
    slashSuggestions.replaceChildren(panel);
    if (!tabs.length) return;
    const tabBar = document.createElement("div");
    tabBar.className = "slash-tabs";
    tabBar.setAttribute("role", "group");
    tabBar.setAttribute("aria-label", t("chat.commands.label"));
    for (const tab of tabs) tabBar.append(createTab(tab, tab.id === activeTab));
    slashSuggestions.append(tabBar);
  }

  function createRow(row, query) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "slash-item";
    const name = document.createElement("span");
    name.className = "slash-name";
    const label = (row.label || row.value).trim();
    const start = query ? label.toLowerCase().indexOf(query, 1) : -1;
    if (start < 0) {
      name.textContent = label;
    } else {
      const match = document.createElement("mark");
      match.textContent = label.slice(start, start + query.length);
      name.append(label.slice(0, start), match, label.slice(start + query.length));
    }
    button.append(name);
    if (row.description) {
      const description = document.createElement("span");
      description.className = "slash-description";
      description.textContent = row.description;
      button.title = row.description;
      button.append(description);
    }
    button.addEventListener("click", () => {
      if (row.file) insertFile(row.file);
      else if (row.mention) insertMention(row.mention);
      else insertCommand(row);
    });
    return button;
  }

  function createTab(tab, active) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "slash-tab";
    button.setAttribute("aria-pressed", String(active));
    button.disabled = !tab.count;
    if (tab.id === "bureau" || tab.icon) {
      const icon = document.createElement("span");
      icon.className = tab.id === "bureau" ? "slash-tab-icon is-bureau" : "slash-tab-icon";
      icon.setAttribute("aria-hidden", "true");
      if (tab.icon) icon.style.setProperty("--provider-icon", `url("${tab.icon}")`);
      button.append(icon);
    }
    const label = document.createElement("span");
    label.className = "slash-tab-label";
    label.textContent = tab.label;
    const count = document.createElement("span");
    count.className = "slash-tab-count";
    count.textContent = String(tab.count);
    button.append(label, count);
    button.addEventListener("click", (event) => {
      preferredTab = tab.id;
      pinned = true;
      expanded = false;
      updateSlashSuggestions();
      if (event?.detail === 0) {
        slashSuggestions.querySelector('.slash-tab[aria-pressed="true"]')?.focus();
      }
    });
    return button;
  }

  function insertMention(name) {
    const cursor = input.selectionStart;
    const tokenStart = input.value.slice(0, cursor).lastIndexOf("#");
    const afterCursor = input.value.slice(cursor);
    const separator = afterCursor.startsWith(" ") ? "" : " ";
    input.value = `${input.value.slice(0, tokenStart)}#${name}${separator}${afterCursor}`;
    const nextCursor = tokenStart + name.length + separator.length + 1;
    input.setSelectionRange(nextCursor, nextCursor);
    input.focus();
    autoResize();
    updateSlashSuggestions();
  }

  // An open quote allows spaces, as in the text inserted for such paths.
  function fileToken() {
    const match = input.value.slice(0, input.selectionStart)
      .match(/(?:^|\s)(@(?:"([^"\n]*)|([^\s"]*)))$/);
    return match && { length: match[1].length, query: match[2] ?? match[3] };
  }

  function insertFile(path) {
    const cursor = input.selectionStart;
    const start = cursor - fileToken().length;
    const mention = /\s/.test(path) ? `@"${path}"` : `@${path}`;
    const afterCursor = input.value.slice(cursor);
    const separator = /^\s/.test(afterCursor) ? "" : " ";
    input.value = `${input.value.slice(0, start)}${mention}${separator}${afterCursor}`;
    const nextCursor = start + mention.length + 1;
    input.setSelectionRange(nextCursor, nextCursor);
    input.focus();
    autoResize();
    updateSlashSuggestions();
  }

  function renderFiles() {
    if (!fileSearch.files.length) {
      hide();
      return;
    }
    render({ rows: fileSearch.files.map((path) => {
      const separator = path.lastIndexOf("/");
      return {
        label: path.slice(separator + 1), description: path.slice(0, Math.max(separator, 0)),
        file: path,
      };
    }) });
  }

  // The previous results stay visible while the next ones load.
  function searchFiles(query) {
    const chatId = getCurrentChatId() || getPendingChatId() || "";
    const key = JSON.stringify([chatId, query]);
    if (key === fileSearch.key) {
      renderFiles();
      return;
    }
    clearTimeout(fileSearch.timer);
    const search = { key, files: fileSearch.files };
    fileSearch = search;
    renderFiles();
    search.timer = setTimeout(async () => {
      try {
        const parameters = new URLSearchParams({ query, ...(chatId ? { chat_id: chatId } : {}) });
        const data = await jsonRequest(`/api/project-files?${parameters}`, "GET");
        search.files = data.files;
      } catch (error) {
        search.files = [];
        if (fileSearch === search) showNotice(error.message);
      }
      if (fileSearch === search) updateSlashSuggestions();
    }, FILE_SEARCH_DELAY);
  }

  function insertCommand(row) {
    // Text already written after the slash becomes the command's argument.
    const text = row.nested ? "" : input.value.trim().replace(/^\/\S*\s*/, "");
    input.value = text ? `${row.value.trim()} ${text}` : row.value;
    input.setSelectionRange(input.value.length, input.value.length);
    input.focus();
    autoResize();
    updateSlashSuggestions();
    const nested = subcommands(input.value.trimStart(), activeProvider());
    if (!nested?.some((item) => item.value !== input.value)) {
      dismissed = true;
      commandRequest = null;
      hide();
    }
  }

  function updateSlashSuggestions() {
    const currentContext = contextKey();
    if (currentContext !== context) {
      context = currentContext;
      opened = dismissed = expanded = pinned = false;
      // Sampled on edits only, so a background refresh cannot open the panel.
      editingCommand = isEditingCommand();
    }
    if (dismissed) {
      commandRequest = null;
      hide();
      return;
    }
    const hashMatch = input.value.slice(0, input.selectionStart)
      .match(/(?:^|\s)#([a-zA-Z][a-zA-Z0-9_-]{0,60})?$/);
    if (!opened && hashMatch && canUseMcpMentions()) {
      const query = (hashMatch[1] || "").toLowerCase();
      const rows = getMcpServers()
        .filter((server) => server.enabled && server.name.toLowerCase().startsWith(query))
        .map((server) => ({ label: `#${server.name}`, mention: server.name }));
      if (rows.length) render({ rows });
      else hide();
      return;
    }
    const provider = activeProvider();
    const file = !opened && providerSupports(provider, "working_directory") ? fileToken() : null;
    if (file) {
      searchFiles(file.query);
      return;
    }
    clearTimeout(fileSearch.timer);
    fileSearch = { key: null, files: [], timer: null };
    const value = input.value.trimStart();
    const nested = subcommands(value, provider);
    if (nested?.length) {
      render({ rows: nested });
      return;
    }
    if (!editingCommand && !opened) {
      commandRequest = null;
      hide();
      return;
    }
    const query = editingCommand ? value.match(/^\/(\S*)/)[1].toLowerCase() : "";
    const native = nativeCommands(provider);
    const matches = {
      bureau: search(bureauCommands(provider), query), provider: search(native, query),
    };
    if (!matches.bureau.length && !matches.provider.length) {
      hide();
      return;
    }
    const isPrefix = (tab) => matches[tab][0]?.value.toLowerCase().startsWith(`/${query}`);
    let activeTab = native.length ? preferredTab : "bureau";
    const otherTab = activeTab === "bureau" ? "provider" : "bureau";
    if (!matches[activeTab].length || (!pinned && !isPrefix(activeTab) && isPrefix(otherTab))) {
      activeTab = otherTab;
    }
    const all = matches[activeTab];
    const limit = window.matchMedia("(max-width: 700px)").matches ? MOBILE_LIMIT : DESKTOP_LIMIT;
    // A button hiding a single command would take the space of that command.
    const rows = expanded || all.length <= limit + 1 ? all : all.slice(0, limit);
    const definition = providerDefinition(provider);
    render({
      rows, query, activeTab, remaining: all.length - rows.length,
      tabs: native.length ? [
        { id: "bureau", label: "Bureau", count: matches.bureau.length },
        {
          id: "provider", label: definition?.short_label || definition?.label || provider,
          icon: definition?.mono_icon, count: matches.provider.length,
        },
      ] : [],
    });
  }

  function toggle() {
    const show = slashSuggestions.hidden;
    const text = input.value.trimStart();
    if (show) {
      // Typing right after the slash filters the list.
      if (!text.startsWith("/")) input.value = text ? `/ ${text}` : "/";
      const caret = input.value.match(/^\s*\/\S*/)[0].length;
      input.focus();
      input.setSelectionRange(caret, caret);
    } else if (/^\/(?:\s|$)/.test(text)) {
      input.value = text.slice(1).trimStart();
    }
    autoResize();
    editingCommand = isEditingCommand();
    context = contextKey();
    opened = show;
    dismissed = !show;
    expanded = pinned = false;
    updateSlashSuggestions();
  }

  function closeOnEscape(event) {
    if (event.key !== "Escape" || slashSuggestions.hidden) return;
    event.preventDefault();
    opened = false;
    dismissed = true;
    commandRequest = null;
    hide();
    input.focus();
  }

  // Keep the caret, and the on-screen keyboard, while browsing commands.
  function keepInputFocus(event) {
    if (event.target.closest("button")) event.preventDefault();
  }

  input.addEventListener("input", updateSlashSuggestions);
  slashBtn.addEventListener("click", toggle);
  for (const element of [input, slashBtn, slashSuggestions]) {
    element.addEventListener("keydown", closeOnEscape);
  }
  slashBtn.addEventListener("mousedown", keepInputFocus);
  slashSuggestions.addEventListener("mousedown", keepInputFocus);
  return { updateSlashSuggestions, isNativeSkill };
}
