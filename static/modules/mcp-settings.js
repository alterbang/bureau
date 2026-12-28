export function createMcpSettings({
  state, document, window, fetch, mcpConfigList, parseMcpConfig, jsonRequest,
  readApiResponse, showNotice, updateSlashSuggestions,
  providerSupports = () => false,
}) {
const mcpStatusLabels = {
  connected: "mcp.live.status.connected",
  pending: "mcp.live.status.pending",
  failed: "mcp.live.status.failed",
  "needs-auth": "mcp.live.status.needs-auth",
  disabled: "mcp.live.status.disabled",
  unknown: "mcp.live.status.unknown",
};

function renderMcpServers() {
  mcpConfigList.replaceChildren();
  const chatId = state.currentChatId;
  const supportsLiveMcp = Boolean(chatId && providerSupports(
    state.currentChatProvider, "live_mcp",
  ));
  if (supportsLiveMcp) {
    const liveControls = document.createElement("div");
    liveControls.className = "mcp-live-controls";
    const refresh = document.createElement("button");
    refresh.type = "button";
    refresh.textContent = window.bureauI18n.t("mcp.live.refresh");
    refresh.disabled = state.mcpLiveLoading;
    refresh.addEventListener("click", () => loadMcpStatus(chatId));
    liveControls.appendChild(refresh);
    if (state.mcpLiveError) {
      const error = document.createElement("span");
      error.textContent = state.mcpLiveError;
      liveControls.appendChild(error);
    }
    mcpConfigList.appendChild(liveControls);
  }
  for (const server of state.mcpServers) {
    const row = document.createElement("div");
    row.className = "mcp-row";
    const name = document.createElement("span");
    name.textContent = server.name;
    const edit = document.createElement("button");
    edit.type = "button";
    edit.textContent = window.bureauI18n.t("mcp.edit");
    edit.addEventListener("click", async () => {
      const name = await window.bureauDialog.prompt({
        message: window.bureauI18n.t("dialog.mcp.name"),
        value: server.name,
        confirmLabel: window.bureauI18n.t("common.save"),
      });
      if (name === null) return;
      const configText = await window.bureauDialog.prompt({
        message: window.bureauI18n.t("dialog.mcp.config"),
        value: JSON.stringify(server.config),
        confirmLabel: window.bureauI18n.t("common.save"),
        multiline: true,
      });
      if (configText === null) return;
      try {
        const config = parseMcpConfig(configText);
        await jsonRequest(`/api/mcp-servers/${server.id}`, "PUT", { name, config, enabled: server.enabled });
        await loadMcpServers();
        showNotice("");
      } catch (err) {
        showNotice(err.message);
      }
    });
    const enabled = document.createElement("button");
    enabled.type = "button";
    enabled.textContent = window.bureauI18n.t(
      server.enabled ? "mcp.disable" : "mcp.enable",
    );
    enabled.addEventListener("click", async () => {
      try {
        await jsonRequest(`/api/mcp-servers/${server.id}`, "PUT", {
          name: server.name, config: server.config, enabled: !server.enabled,
        });
        await loadMcpServers();
        showNotice("");
      } catch (err) {
        showNotice(err.message);
      }
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = window.bureauI18n.t("mcp.delete");
    remove.addEventListener("click", async () => {
      if (!await window.bureauDialog.confirm({
        message: window.bureauI18n.t("dialog.mcp.remove", { name: server.name }),
        confirmLabel: window.bureauI18n.t("mcp.delete"),
      })) return;
      try {
        await jsonRequest(`/api/mcp-servers/${server.id}`, "DELETE");
        await loadMcpServers();
        showNotice("");
      } catch (err) {
        showNotice(err.message);
      }
    });
    row.append(name);
    if (supportsLiveMcp) {
      renderLiveControls(row, chatId, server.name);
    }
    row.append(edit, enabled, remove);
    mcpConfigList.append(row);
  }
  if (supportsLiveMcp) {
    for (const [serverName] of state.mcpLiveStatus) {
      if (state.mcpServers.some((server) => server.name === serverName)) continue;
      const row = document.createElement("div");
      row.className = "mcp-row";
      const name = document.createElement("span");
      name.textContent = serverName;
      row.appendChild(name);
      renderLiveControls(row, chatId, serverName);
      mcpConfigList.appendChild(row);
    }
  }
  if (!state.mcpServers.length) {
    const empty = document.createElement("span");
    empty.textContent = window.bureauI18n.t("mcp.empty");
    mcpConfigList.appendChild(empty);
  }
}

function renderLiveControls(row, chatId, serverName) {
  const liveStatus = state.mcpLiveStatus.get(serverName);
  const status = document.createElement("span");
  status.className = "mcp-live-status";
  status.textContent = window.bureauI18n.t(
    mcpStatusLabels[liveStatus?.status] || mcpStatusLabels.unknown,
  );
  if (liveStatus?.error) status.title = liveStatus.error;
  row.appendChild(status);
  const toggleLive = document.createElement("button");
  toggleLive.type = "button";
  toggleLive.textContent = window.bureauI18n.t(
    liveStatus?.status === "disabled" ? "mcp.live.enable" : "mcp.live.disable",
  );
  toggleLive.disabled = state.mcpLiveLoading || !liveStatus;
  toggleLive.addEventListener("click", async () => {
    await updateMcpServer(chatId, serverName, "toggle", {
      enabled: liveStatus.status === "disabled",
    });
  });
  const reconnect = document.createElement("button");
  reconnect.type = "button";
  reconnect.textContent = window.bureauI18n.t("mcp.live.reconnect");
  reconnect.disabled = state.mcpLiveLoading || !liveStatus;
  reconnect.addEventListener("click", () => updateMcpServer(
    chatId, serverName, "reconnect",
  ));
  row.append(toggleLive, reconnect);
}

async function loadMcpStatus(chatId) {
  const requestId = ++state.mcpLiveRequest;
  const supported = Boolean(chatId && providerSupports(state.currentChatProvider, "live_mcp"));
  state.mcpLiveLoading = supported;
  state.mcpLiveError = null;
  state.mcpLiveStatus = new Map();
  renderMcpServers();
  if (!supported) return;
  try {
    const data = await jsonRequest(`/api/chats/${chatId}/mcp-status`, "GET");
    if (requestId !== state.mcpLiveRequest || chatId !== state.currentChatId) return;
    state.mcpLiveStatus = new Map(data.mcp_servers.map((server) => [
      server.name, server,
    ]));
  } catch (error) {
    if (requestId === state.mcpLiveRequest && chatId === state.currentChatId) {
      state.mcpLiveError = error.message;
      state.mcpLiveStatus = new Map();
    }
  } finally {
    if (requestId === state.mcpLiveRequest) {
      state.mcpLiveLoading = false;
      renderMcpServers();
    }
  }
}

async function updateMcpServer(chatId, serverName, action, body) {
  const requestId = ++state.mcpLiveRequest;
  state.mcpLiveLoading = true;
  state.mcpLiveError = null;
  renderMcpServers();
  try {
    const endpoint = `/api/chats/${chatId}/mcp-servers/${encodeURIComponent(serverName)}/${action}`;
    const data = await jsonRequest(endpoint, action === "toggle" ? "PUT" : "POST", body);
    if (requestId === state.mcpLiveRequest && chatId === state.currentChatId) {
      state.mcpLiveStatus = new Map(data.mcp_servers.map((server) => [
        server.name, server,
      ]));
    }
  } catch (error) {
    if (requestId === state.mcpLiveRequest && chatId === state.currentChatId) {
      state.mcpLiveError = error.message;
    }
  } finally {
    if (requestId === state.mcpLiveRequest) {
      state.mcpLiveLoading = false;
      renderMcpServers();
    }
  }
}

async function loadMcpServers() {
  try {
    const res = await fetch("/api/mcp-servers");
    if (res.status === 401) { window.location.href = "/login.html"; return; }
    const data = await readApiResponse(res);
    if (!res.ok) {
      throw new Error(data.error || window.bureauI18n.t("mcp.error.load"));
    }
    state.mcpServers = data;
    renderMcpServers();
    updateSlashSuggestions();
  } catch (err) {
    mcpConfigList.textContent = err.message;
  }
}

document.getElementById("mcpForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    const name = document.getElementById("mcpName").value.trim();
    const config = parseMcpConfig(document.getElementById("mcpConfig").value);
    await jsonRequest("/api/mcp-servers", "POST", { name, config });
    event.target.reset();
    await loadMcpServers();
    showNotice("");
  } catch (err) {
    showNotice(err.message);
  }
});


  return { renderMcpServers, loadMcpServers, loadMcpStatus };
}
