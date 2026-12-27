export function createMcpHelpers({ window, getMcpServers, getCurrentChatId, getPendingChatProvider, chatProviders, providerSupports, permissionModeSelects }) {
  function canUseMcpMentions() {
    const provider = getCurrentChatId()
      ? chatProviders.get(getCurrentChatId()) || "copilot"
      : getPendingChatProvider();
    return providerSupports(provider, "bureau_mcp")
      && ["agent", "autopilot", "accept_edits", "auto"].includes(permissionModeSelects[0]?.value);
  }


  function parseMcpConfig(text) {
    let config;
    try {
      config = JSON.parse(text);
    } catch (_error) {
      throw new Error(window.bureauI18n.t("mcp.error.invalidJson"));
    }
    if (config?.type === "http") {
      const allowedKeys = ["type", "url", "headers", "tools"];
      let url;
      try {
        url = new URL(config.url);
      } catch (_error) {
        throw new Error(window.bureauI18n.t("mcp.error.httpUrl"));
      }
      const localHost = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
      if (Object.keys(config).some((key) => !allowedKeys.includes(key))
        || (url.protocol !== "https:" && !(url.protocol === "http:" && localHost))
        || url.username || url.password || url.hash
        || (config.headers !== undefined
          && (!config.headers || typeof config.headers !== "object" || Array.isArray(config.headers)
            || !Object.entries(config.headers).every(([key, value]) =>
              /^[!#$%&'*+.^_`|~0-9A-Za-z-]{1,256}$/.test(key)
              && typeof value === "string" && value.length <= 2048 && !/[\r\n\0]/.test(value))))
        || (config.tools !== undefined
          && (!Array.isArray(config.tools) || config.tools.length > 100
            || !config.tools.every((tool) => typeof tool === "string"
              && tool.length > 0 && tool.length <= 256 && !/[\x00-\x1f]/.test(tool))))) {
        throw new Error(window.bureauI18n.t("mcp.error.httpConfig"));
      }
      return {
        type: "http",
        url: config.url,
        headers: config.headers || {},
        tools: config.tools || ["*"],
      };
    }
    if (!config || typeof config !== "object" || Array.isArray(config)
      || typeof config.command !== "string" || !/^(\/|[A-Za-z]:[\\/])/.test(config.command)
      || !Array.isArray(config.args) || !config.args.every((arg) => typeof arg === "string")
      || !config.env || typeof config.env !== "object" || Array.isArray(config.env)
      || !Object.values(config.env).every((value) => typeof value === "string")
      || Object.keys(config).some((key) => !["command", "args", "env"].includes(key))) {
      throw new Error(window.bureauI18n.t("mcp.error.stdioConfig"));
    }
    return config;
  }

  function selectedMcpServerIds() {
    return getMcpServers().filter((server) => server.enabled).map((server) => server.id);
  }

  function extractMcpMentions(text) {
    const enabledServers = new Map(
      getMcpServers().filter((server) => server.enabled)
        .map((server) => [server.name.toLowerCase(), server.id]),
    );
    const selected = new Set();
    const message = text.replace(/(^|\s)#([a-zA-Z][a-zA-Z0-9_-]{0,60})(?=$|\s)/g,
      (mention, prefix, name) => {
        const serverId = enabledServers.get(name.toLowerCase());
        if (!serverId) return mention;
        selected.add(serverId);
        return prefix;
      }).replace(/[ \t]{2,}/g, " ").trim();
    return {
      message,
      servers: selected.size ? [...selected] : selectedMcpServerIds(),
      explicit: selected.size > 0,
    };
  }
  return { canUseMcpMentions, parseMcpConfig, selectedMcpServerIds, extractMcpMentions };
}
