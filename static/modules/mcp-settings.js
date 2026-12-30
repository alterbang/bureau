export function createMcpSettings({
  state, document, window, fetch, mcpConfigList, parseMcpConfig, jsonRequest,
  readApiResponse, showNotice, updateSlashSuggestions,
  providerSupports = () => false, onSummary = () => {},
}) {
const mcpStatusLabels = {
  connected: "mcp.live.status.connected",
  pending: "mcp.live.status.pending",
  failed: "mcp.live.status.failed",
  "needs-auth": "mcp.live.status.needs-auth",
  disabled: "mcp.live.status.disabled",
  unknown: "mcp.live.status.unknown",
};

// The form being filled in survives the re-renders of the list.
let openForm = null;

function serverTarget(config) {
  return config.type === "http" ? config.url : [config.command, ...(config.args || [])].join(" ");
}

function closeForm() {
  const id = openForm?.id;
  openForm = null;
  document.getElementById("mcpAddBtn").hidden = false;
  document.getElementById("mcpAddForm").replaceChildren();
  renderMcpServers();
  if (id === null) document.getElementById("mcpAddBtn").focus();
  else focusControl(`${id}:open`);
}

function focusControl(key) {
  [...mcpConfigList.querySelectorAll("[data-mcp-control]")]
    .find((control) => control.dataset.mcpControl === key)?.focus();
}

function field(tag, label, properties) {
  const input = document.createElement(tag);
  Object.assign(input, properties);
  input.setAttribute("aria-label", label);
  return input;
}

function formButton(label, properties, onClick) {
  const button = document.createElement("button");
  button.type = "button";
  Object.assign(button, properties);
  button.textContent = window.bureauI18n.t(label);
  if (onClick) button.addEventListener("click", onClick);
  return button;
}

// A new server can be described by its URL or its command; JSON covers every option.
function createServerForm(server = null) {
  const { t } = window.bureauI18n;
  const form = document.createElement("form");
  form.className = "mcp-form";
  const name = field("input", t("settings.mcp.name"), {
    type: "text", value: server?.name || "", placeholder: t("settings.mcp.name"), required: true,
  });
  const inputs = {
    http: field("input", "URL", {
      type: "text", inputMode: "url", placeholder: "https://learn.microsoft.com/api/mcp",
      spellcheck: false,
    }),
    stdio: field("input", t("settings.mcp.command"), {
      type: "text", placeholder: "/usr/bin/npx -y @playwright/mcp", spellcheck: false,
    }),
    json: field("textarea", t("settings.mcp.config"), {
      rows: 6, spellcheck: false,
      value: JSON.stringify(server?.config || { type: "http", url: "https://", tools: ["*"] }, null, 2),
    }),
  };
  let kind = server ? "json" : "http";
  const kinds = document.createElement("div");
  kinds.className = "settings-segmented";
  kinds.setAttribute("role", "group");
  kinds.setAttribute("aria-label", t("settings.mcp.kind"));
  const kindButtons = [["http", "HTTP"], ["stdio", "stdio"], ["json", "JSON"]].map(([id, label]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = label;
    button.addEventListener("click", () => selectKind(id));
    kinds.append(button);
    return [id, button];
  });
  function selectKind(id) {
    kind = id;
    for (const [other, button] of kindButtons) {
      button.setAttribute("aria-pressed", String(other === id));
      inputs[other].hidden = other !== id;
    }
  }
  selectKind(kind);
  const details = document.createElement("p");
  details.className = "settings-note";
  details.textContent = t("settings.mcp.details");
  const error = document.createElement("p");
  error.className = "settings-error";
  error.setAttribute("role", "alert");
  const save = formButton(server ? "common.save" : "settings.mcp.add", {
    type: "submit", className: "is-primary",
  });
  const actions = document.createElement("div");
  actions.className = "settings-actions";
  actions.append(save, formButton("common.cancel", {}, closeForm));
  if (server) {
    actions.append(formButton("mcp.delete", { className: "is-danger" }, () => removeServer(server)));
  }
  form.append(name, ...(server ? [] : [kinds]), ...Object.values(inputs), details, error, actions);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    error.textContent = "";
    try {
      const [command, ...args] = inputs.stdio.value.trim().split(/\s+/);
      const config = parseMcpConfig(kind === "json" ? inputs.json.value : JSON.stringify(
        kind === "http" ? { type: "http", url: inputs.http.value.trim(), tools: ["*"] }
          : { command, args, env: {} },
      ));
      const body = { name: name.value.trim(), config };
      if (server) {
        const enabled = state.mcpServers.find((item) => item.id === server.id)?.enabled
          ?? server.enabled;
        await jsonRequest(`/api/mcp-servers/${server.id}`, "PUT", { ...body, enabled });
      } else await jsonRequest("/api/mcp-servers", "POST", body);
      if (await loadMcpServers()) closeForm();
    } catch (err) {
      error.textContent = err.message;
    } finally {
      save.disabled = false;
    }
  });
  return { form, name };
}

function showForm(server = null) {
  openForm = { id: server?.id ?? null, ...createServerForm(server) };
  document.getElementById("mcpAddBtn").hidden = !server;
  document.getElementById("mcpAddForm").replaceChildren(...(server ? [] : [openForm.form]));
  renderMcpServers();
  openForm.name.focus();
}

async function removeServer(server) {
  if (!await window.bureauDialog.confirm({
    message: window.bureauI18n.t("dialog.mcp.remove", { name: server.name }),
    confirmLabel: window.bureauI18n.t("mcp.delete"),
  })) return;
  try {
    await jsonRequest(`/api/mcp-servers/${server.id}`, "DELETE");
    if (await loadMcpServers()) closeForm();
    showNotice("");
  } catch (err) {
    showNotice(err.message);
  }
}

async function setServerEnabled(server, toggle) {
  toggle.disabled = true;
  try {
    await jsonRequest(`/api/mcp-servers/${server.id}`, "PUT", {
      name: server.name, config: server.config, enabled: toggle.checked,
    });
    await loadMcpServers();
    showNotice("");
  } catch (err) {
    renderMcpServers();
    showNotice(err.message);
  }
  focusControl(`${server.id}:enabled`);
}

function renderServer(server) {
  const row = document.createElement("div");
  row.className = "mcp-row";
  const editing = openForm?.id === server.id;
  const open = document.createElement("button");
  open.type = "button";
  open.className = "mcp-open";
  open.dataset.mcpControl = `${server.id}:open`;
  open.setAttribute("aria-expanded", String(editing));
  const name = document.createElement("strong");
  name.textContent = server.name;
  const target = document.createElement("small");
  target.textContent = serverTarget(server.config);
  open.append(name, target);
  open.addEventListener("click", () => {
    if (openForm?.id === server.id) closeForm();
    else showForm(server);
  });
  const enabled = document.createElement("input");
  enabled.type = "checkbox";
  enabled.className = "settings-switch";
  enabled.checked = server.enabled;
  enabled.dataset.mcpControl = `${server.id}:enabled`;
  enabled.setAttribute("role", "switch");
  enabled.setAttribute("aria-label", server.name);
  enabled.addEventListener("change", () => setServerEnabled(server, enabled));
  row.append(open, enabled);
  return row;
}

function renderMcpServers() {
  const focused = openForm?.form.contains(document.activeElement) ? document.activeElement : null;
  mcpConfigList.replaceChildren();
  onSummary(window.bureauI18n.t("settings.mcp.summary", {
    count: state.mcpServers.filter((server) => server.enabled).length,
  }));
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
    const row = renderServer(server);
    if (supportsLiveMcp) renderLiveControls(row, chatId, server.name);
    if (openForm?.id === server.id) row.append(openForm.form);
    mcpConfigList.append(row);
  }
  if (supportsLiveMcp) {
    for (const [serverName] of state.mcpLiveStatus) {
      if (state.mcpServers.some((server) => server.name === serverName)) continue;
      const row = document.createElement("div");
      row.className = "mcp-row";
      const name = document.createElement("strong");
      name.textContent = serverName;
      row.appendChild(name);
      renderLiveControls(row, chatId, serverName);
      mcpConfigList.appendChild(row);
    }
  }
  if (!state.mcpServers.length) {
    const empty = document.createElement("p");
    empty.className = "settings-status";
    empty.textContent = window.bureauI18n.t("mcp.empty");
    mcpConfigList.appendChild(empty);
  }
  focused?.focus();
}

const mcpStatusStyles = {
  connected: "is-ok", "needs-auth": "is-warning", failed: "is-error",
};

function renderLiveControls(row, chatId, serverName) {
  const liveStatus = state.mcpLiveStatus.get(serverName);
  const live = document.createElement("div");
  live.className = "mcp-live";
  const status = document.createElement("span");
  status.className = `mcp-live-status settings-state ${mcpStatusStyles[liveStatus?.status] || ""}`;
  status.textContent = window.bureauI18n.t(
    mcpStatusLabels[liveStatus?.status] || mcpStatusLabels.unknown,
  );
  if (liveStatus?.status) status.dataset.status = liveStatus.status;
  if (liveStatus?.error) status.title = liveStatus.error;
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
  live.append(status, toggleLive, reconnect);
  row.append(live);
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
    return true;
  } catch (err) {
    mcpConfigList.textContent = err.message;
    return false;
  }
}

document.getElementById("mcpAddBtn").addEventListener("click", () => showForm());

  return { renderMcpServers, loadMcpServers, loadMcpStatus };
}
