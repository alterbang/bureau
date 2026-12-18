export function createMcpSettings({
  state, document, window, fetch, mcpConfigList, parseMcpConfig, jsonRequest,
  readApiResponse, showNotice, updateSlashSuggestions,
}) {
function renderMcpServers() {
  mcpConfigList.replaceChildren();
  for (const server of state.mcpServers) {
    const row = document.createElement("div");
    row.className = "mcp-row";
    const name = document.createElement("span");
    name.textContent = server.name;
    const edit = document.createElement("button");
    edit.type = "button";
    edit.textContent = window.bureauI18n.t("mcp.edit");
    edit.addEventListener("click", async () => {
      const name = window.prompt(window.bureauI18n.t("dialog.mcp.name"), server.name);
      if (name === null) return;
      const configText = window.prompt(
        window.bureauI18n.t("dialog.mcp.config"),
        JSON.stringify(server.config),
      );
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
      if (!window.confirm(window.bureauI18n.t("dialog.mcp.remove", { name: server.name }))) return;
      try {
        await jsonRequest(`/api/mcp-servers/${server.id}`, "DELETE");
        await loadMcpServers();
        showNotice("");
      } catch (err) {
        showNotice(err.message);
      }
    });
    row.append(name, edit, enabled, remove);
    mcpConfigList.append(row);
  }
  if (!state.mcpServers.length) {
    mcpConfigList.textContent = window.bureauI18n.t("mcp.empty");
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


  return { renderMcpServers, loadMcpServers };
}
