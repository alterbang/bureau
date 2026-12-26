export function createSlashSuggestions({ input, slashSuggestions, document, autoResize, canUseMcpMentions, getMcpServers, getCurrentChatId, getCurrentChatProvider, getCurrentChatMetadata, getPendingChatId, getPendingChatProvider, providerSelect, providerSupports }) {
  function updateSlashSuggestions() {
    const cursor = input.selectionStart;
    const beforeCursor = input.value.slice(0, cursor);
    const hashMatch = beforeCursor.match(/(?:^|\s)#([a-zA-Z][a-zA-Z0-9_-]{0,60})?$/);
    if (hashMatch && canUseMcpMentions()) {
      const query = hashMatch[1] || "";
      const matches = getMcpServers().filter((server) => server.enabled
        && server.name.toLowerCase().startsWith(query.toLowerCase()));
      slashSuggestions.replaceChildren();
      matches.forEach((server) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = `#${server.name}`;
        button.addEventListener("click", () => {
          const tokenStart = beforeCursor.lastIndexOf("#");
          const afterCursor = input.value.slice(cursor);
          const separator = afterCursor.startsWith(" ") ? "" : " ";
          input.value = `${input.value.slice(0, tokenStart)}#${server.name}${separator}${afterCursor}`;
          const nextCursor = tokenStart + server.name.length + separator.length + 1;
          input.setSelectionRange(nextCursor, nextCursor);
          input.focus();
          autoResize();
          updateSlashSuggestions();
        });
        slashSuggestions.append(button);
      });
      slashSuggestions.hidden = matches.length === 0;
      return;
    }
    const value = input.value.trimStart();
    const provider = getCurrentChatId()
      ? getCurrentChatProvider()
      : getPendingChatId() ? getPendingChatProvider() : providerSelect.value;
    const nativeMetadata = providerSupports(provider, "native_session_metadata")
      ? getCurrentChatMetadata?.() || {} : {};
    const nativeCommands = [
      ...(Array.isArray(nativeMetadata.slash_commands) ? nativeMetadata.slash_commands : []),
      ...(Array.isArray(nativeMetadata.skills) ? nativeMetadata.skills : []),
    ].filter((command) => typeof command === "string"
      && /^[A-Za-z0-9._:-]{1,80}$/.test(command))
      .map((command) => command.startsWith("/") ? command : `/${command}`);
    const rootCommands = [
      "/help",
      ...(providerSupports(provider, "image_generation") ? ["/image "] : []),
      ...(providerSupports(provider, "working_directory") ? ["/cwd"] : []),
      ...(providerSupports(provider, "git_commands") ? ["/git"] : []),
      ...(providerSupports(provider, "working_directory") ? ["/badge", "/bureau"] : []),
      "/autoname",
      ...new Set(nativeCommands),
    ];
    const gitCommands = [
      "/git commit ", "/git pull", "/git push", "/git release", "/git status", "/git branch",
    ];
    const gitBranchCommands = [
      "/git branch create ", "/git branch switch ", "/git branch delete ",
    ];
    const commands = /^\/image\s/i.test(value)
      ? providerSupports(provider, "image_generation")
        ? ["/image low ", "/image medium ", "/image high "] : []
      : !providerSupports(provider, "git_commands")
      ? rootCommands
      : /^\/git\s+branch(?:\s|$)/i.test(value)
      ? gitBranchCommands
      : /^\/git(?:\s|$)/i.test(value)
        ? gitCommands
        : rootCommands;
    const matches = value.startsWith("/")
      ? commands.filter((command) => command.toLowerCase().startsWith(value.toLowerCase())
        || value === "/")
      : [];
    slashSuggestions.replaceChildren();
    matches.forEach((command) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = command.trim();
      button.addEventListener("click", () => {
        input.value = command;
        input.focus();
        autoResize();
        updateSlashSuggestions();
      });
      slashSuggestions.append(button);
    });
    slashSuggestions.hidden = matches.length === 0;
  }
  input.addEventListener("input", updateSlashSuggestions);
  return { updateSlashSuggestions };
}
