export function providerDisplayName(provider, providerDefinition) {
  const definition = providerDefinition(provider);
  return definition?.short_label || definition?.label || provider;
}

const COMPARISON_GROUPS = [
  ["providers.group.turn", ["permissions", "plan", "abort", "steering", "queue",
    "background_tasks", "turn_settings", "transient_usage", "submission"]],
  ["providers.group.files", ["images", "text_files", "binary_files", "image_generation",
    "image_generation_quality", "image_prompt_marker"]],
  ["providers.group.session", ["rename", "rewind", "copy", "transfer", "working_directory",
    "change_directory", "session_instructions", "native_session_metadata",
    "native_thread_metadata"]],
  ["providers.group.models", ["model_catalog", "reasoning_effort", "auto_tier_catalog",
    "auto_model_preserves_selection", "context_usage", "usage_limits"]],
  ["providers.group.tools", ["bureau_mcp", "live_mcp", "git_commands", "service_autoname",
    "service_commit_message"]],
];

export function createProviderSettings({
  state, document, window, Option, providerDefinition, providerDisplayName,
  providerSupports, providerSelect, newChatBtn, permissionModeSelects,
  modelSelect, reasoningSettings, claudeTurnSettings, attachmentBtn, attachmentPicker,
  renderAttachmentPreviews, loadModels, openStatistics, updateChatBusyState,
  providersSettingsStatus, jsonRequest, showNotice, onSummary = () => {},
}) {
function defaultProviderMode(provider) {
  const modes = providerDefinition(provider)?.modes || [];
  return modes.includes("agent") ? "agent" : modes[0] || "agent";
}

function setProviderControls(provider) {
  providerSelect.value = provider;
  syncProviderAvailability();
  const definition = providerDefinition(provider);
  permissionModeSelects.forEach((select) => {
    const modes = definition?.modes || [];
    const selectedMode = select.value;
    select.replaceChildren(...modes.map((mode) => new Option(
      definition.mode_labels?.[mode] || {
        ask: "Ask", agent: "Agent", autopilot: "Autopilot",
      }[mode] || mode,
      mode,
    )));
    select.value = modes.includes(selectedMode) ? selectedMode : defaultProviderMode(provider);
    select.disabled = !providerSupports(provider, "permissions") || state.permissionModeSaving;
  });
  const supportsModels = providerSupports(provider, "model_catalog");
  if (claudeTurnSettings) {
    claudeTurnSettings.hidden = !providerSupports(provider, "turn_settings")
      || !(state.currentChatId || state.pendingChatId);
  }
  document.getElementById("modelSettings").hidden = !supportsModels;
  modelSelect.disabled = !supportsModels || state.modelCatalogReadyProvider !== provider;
  reasoningSettings.hidden = true;
  if (supportsModels && state.modelCatalogProvider !== provider) loadModels(provider);
  const supportsAttachments = ["images", "text_files", "binary_files"]
    .some((capability) => providerSupports(provider, capability));
  attachmentBtn.hidden = !supportsAttachments;
  if (!supportsAttachments) {
    state.attachedFiles = [];
    attachmentPicker.hidden = true;
    attachmentBtn.setAttribute("aria-expanded", "false");
    renderAttachmentPreviews();
  }
}

function renderProviderComparison(providers) {
  const capabilityLabels = {
    bureau_mcp: "provider.capability.bureauMcp",
    images: "provider.capability.images",
    image_generation: "provider.capability.imageGeneration",
    image_generation_quality: "provider.capability.imageGenerationQuality",
    text_files: "provider.capability.textFiles",
    binary_files: "provider.capability.binaryFiles",
    model_catalog: "provider.capability.modelCatalog",
    permissions: "provider.capability.permissions",
    plan: "provider.capability.plan",
    abort: "provider.capability.abort",
    rename: "provider.capability.rename",
    rewind: "provider.capability.rewind",
    change_directory: "provider.capability.changeDirectory",
    copy: "provider.capability.copy",
    transfer: "provider.capability.transfer",
    git_commands: "provider.capability.gitCommands",
    image_prompt_marker: "provider.capability.imagePromptMarker",
    working_directory: "provider.capability.workingDirectory",
    auto_model_preserves_selection: "provider.capability.autoModelPreservesSelection",
    native_thread_metadata: "provider.capability.nativeThreadMetadata",
    transient_usage: "provider.capability.transientUsage",
    submission: "provider.capability.submission",
    native_session_metadata: "provider.capability.nativeSessionMetadata",
    session_instructions: "inspector.instructions",
    background_tasks: "provider.capability.backgroundTasks",
    turn_settings: "provider.capability.turnSettings",
    live_mcp: "provider.capability.liveMcp",
    steering: "provider.capability.steering",
    queue: "inspector.queue",
    context_usage: "provider.capability.contextUsage",
    usage_limits: "provider.capability.usageLimits",
    reasoning_effort: "chat.reasoning",
    auto_tier_catalog: "provider.capability.autoTierCatalog",
    service_autoname: "provider.capability.serviceAutoname",
    service_commit_message: "provider.capability.serviceCommitMessage",
  };
  const modeLabels = {
    ask: "Ask", agent: "Agent", plan: "Plan", autopilot: "Autopilot",
    accept_edits: "Accept edits", auto: "Auto",
  };
  const comparisonCapabilities = (provider) =>
    provider.capabilities.filter((capability) =>
      !["copilot_sdk_runner", "rewind_fork", "composer_commands", "skill_management"].includes(capability));
  const comparisonProviders = [...providers].sort((left, right) =>
    right.modes.length + comparisonCapabilities(right).length
      - left.modes.length - comparisonCapabilities(left).length);
  const modes = [...new Set(comparisonProviders.flatMap((provider) => provider.modes))];
  const capabilities = [...new Set(comparisonProviders.flatMap(comparisonCapabilities))];
  const table = document.getElementById("providerComparison");
  if (!providers.length) {
    table.replaceChildren();
    return;
  }
  const head = document.createElement("thead");
  const header = document.createElement("tr");
  const featureHeader = document.createElement("th");
  featureHeader.scope = "col";
  featureHeader.textContent = window.bureauI18n.t("providers.comparison.feature");
  header.appendChild(featureHeader);
  for (const provider of comparisonProviders) {
    const cell = document.createElement("th");
    cell.scope = "col";
    if (provider.mono_icon) cell.append(providerIcon(provider));
    const name = document.createElement("span");
    name.textContent = provider.short_label || provider.label;
    cell.append(name);
    header.appendChild(cell);
  }
  head.appendChild(header);
  const grouped = new Set(COMPARISON_GROUPS.flatMap(([, ids]) => ids));
  const groups = [
    ["schedule.mode", modes.map((mode) => ({
      label: modeLabels[mode] || comparisonProviders.find((provider) =>
        provider.mode_labels?.[mode])?.mode_labels[mode] || mode,
      supports: (provider) => provider.modes.includes(mode),
    }))],
    ...[...COMPARISON_GROUPS,
      ["providers.group.other", capabilities.filter((capability) => !grouped.has(capability))],
    ].map(([title, ids]) => [title, ids.filter((id) => capabilities.includes(id))
      .map((capability) => ({
        label: capabilityLabels[capability]
          ? window.bureauI18n.t(capabilityLabels[capability]) : capability,
        supports: (provider) => provider.capabilities.includes(capability),
      }))]),
  ].filter(([, rows]) => rows.length);
  table.replaceChildren(head, ...groups.map(([title, rows]) => {
    const body = document.createElement("tbody");
    const titleRow = document.createElement("tr");
    const titleCell = document.createElement("th");
    titleCell.scope = "rowgroup";
    titleCell.colSpan = comparisonProviders.length + 1;
    titleCell.textContent = window.bureauI18n.t(title);
    titleRow.className = "provider-comparison-group";
    titleRow.append(titleCell);
    body.append(titleRow);
    for (const row of rows) {
      const tr = document.createElement("tr");
      const label = document.createElement("th");
      label.scope = "row";
      label.textContent = row.label;
      tr.appendChild(label);
      const supports = comparisonProviders.map(row.supports);
      if (new Set(supports).size > 1) tr.className = "is-different";
      for (const supported of supports) {
        const cell = document.createElement("td");
        cell.className = supported ? "provider-comparison-mark is-supported" : "provider-comparison-mark";
        cell.textContent = supported ? "✓" : "-";
        cell.setAttribute("aria-label", window.bureauI18n.t(
          supported ? "providers.feature.declared" : "providers.feature.notDeclared",
        ));
        tr.appendChild(cell);
      }
      body.appendChild(tr);
    }
    return body;
  }));
}

function providerIcon(provider) {
  const icon = document.createElement("span");
  icon.className = "chat-provider-icon";
  icon.style.setProperty("--provider-icon", `url("${provider.mono_icon}")`);
  icon.setAttribute("aria-hidden", "true");
  return icon;
}

function renderProviderCatalog(providers) {
  if (!Array.isArray(providers) || providers.some((provider) =>
    !provider || typeof provider.id !== "string" || typeof provider.label !== "string"
      || typeof provider.icon !== "string" || !Array.isArray(provider.modes)
      || !Array.isArray(provider.capabilities)
      || (provider.legacy_ids !== undefined && !Array.isArray(provider.legacy_ids)))) {
    throw new Error(window.bureauI18n.t("providers.error.invalidCatalog"));
  }
  state.providerDefinitions = new Map(providers.map((provider) => [provider.id, provider]));
  if (state.providerDefinitions.size !== providers.length) {
    throw new Error(window.bureauI18n.t("providers.error.duplicateCatalog"));
  }
  state.providerAliases = new Map(providers.flatMap((provider) =>
    (provider.legacy_ids || []).map((alias) => [alias, provider.id])));
  if (state.providerAliases.size !== providers.reduce(
    (count, provider) => count + (provider.legacy_ids || []).length, 0,
  ) || [...state.providerAliases.keys()].some((alias) => state.providerDefinitions.has(alias))) {
    throw new Error(window.bureauI18n.t("providers.error.duplicateAlias"));
  }
  // Browsers without a customizable select keep the plain text list.
  const richSelect = Boolean(window.CSS?.supports("appearance", "base-select"));
  const options = providers.map((provider) => {
    const option = new Option(providerDisplayName(provider.id), provider.id);
    if (richSelect && provider.mono_icon) option.prepend(providerIcon(provider));
    return option;
  });
  if (richSelect) {
    const button = document.createElement("button");
    button.append(document.createElement("selectedcontent"));
    options.unshift(button);
  }
  providerSelect.replaceChildren(...options);
  const statisticsButtons = document.getElementById("providerStatisticsButtons");
  statisticsButtons.replaceChildren();
  for (const provider of providers) {
    if (!Array.isArray(provider.statistics) || provider.statistics.length === 0) continue;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = provider.short_label || provider.label;
    if (provider.mono_icon) button.prepend(providerIcon(provider));
    button.dataset.statisticsProvider = provider.id;
    button.addEventListener("click", () => openStatistics(provider.id));
    statisticsButtons.appendChild(button);
  }
  const tiles = document.getElementById("providerTiles");
  tiles.replaceChildren();
  for (const provider of providers) {
    const label = document.createElement("label");
    label.className = "provider-tile";
    const icon = document.createElement("img");
    icon.src = provider.icon;
    icon.alt = "";
    icon.referrerPolicy = "no-referrer";
    const text = document.createElement("span");
    const name = document.createElement("strong");
    name.textContent = provider.label;
    const status = document.createElement("small");
    status.id = `${provider.id}ProviderStatus`;
    text.append(name, status);
    const toggle = document.createElement("input");
    toggle.type = "checkbox";
    toggle.className = "settings-switch";
    toggle.setAttribute("role", "switch");
    toggle.setAttribute("aria-label", provider.label);
    toggle.dataset.providerEnabled = provider.id;
    toggle.disabled = true;
    toggle.addEventListener("change", () => saveProviderToggle(toggle));
    label.append(icon, text, toggle);
    tiles.appendChild(label);
  }
  for (const logos of document.querySelectorAll("[data-provider-capability]")) {
    logos.replaceChildren(...providers
      .filter((provider) => provider.capabilities.includes(logos.dataset.providerCapability))
      .map((provider) => {
        const logo = document.createElement("img");
        logo.src = provider.icon;
        logo.alt = provider.label;
        logo.title = provider.label;
        logo.referrerPolicy = "no-referrer";
        return logo;
      }));
  }
  state.providerToggles = [...tiles.querySelectorAll("[data-provider-enabled]")];
  renderProviderComparison(providers);
}

async function loadProviderCatalog() {
  const data = await jsonRequest("/api/providers", "GET");
  renderProviderCatalog(data.providers);
  if (!state.providerDefinitions.has(providerSelect.value)) {
    providerSelect.value = state.providerDefinitions.has("copilot")
      ? "copilot" : data.providers[0]?.id || "";
  }
}

function syncProviderAvailability() {
  const available = state.providerAvailability || {};
  for (const option of providerSelect.options) {
    option.hidden = option.disabled = !available[option.value];
  }
  providerSelect.disabled = !Object.values(available).some(Boolean);
  newChatBtn.disabled = !available[providerSelect.value];
  for (const toggle of state.providerToggles) {
    toggle.checked = Boolean(state.configuredProviders?.[toggle.dataset.providerEnabled]);
    toggle.disabled = state.providerSettingsBusy || !state.providerAvailability;
  }
  updateChatBusyState();
}

function applyProviderAvailability(providers, moduleStatus) {
  const ids = state.providerToggles.map((toggle) => toggle.dataset.providerEnabled);
  if (!providers || !moduleStatus || ids.some((id) =>
    typeof providers[id] !== "boolean" || typeof moduleStatus[id]?.state !== "string")) {
    throw new Error(window.bureauI18n.t("providers.error.invalidSettings"));
  }
  state.configuredProviders = providers;
  state.providerAvailability = Object.fromEntries(ids.map((id) => [
    id, providers[id] && moduleStatus[id].state === "loaded",
  ]));
  onSummary(ids.filter((id) => state.providerAvailability[id])
    .map((id) => providerDisplayName(id)).join(", ")
    || window.bureauI18n.t("settings.providers.noneActive"));
  if (!ids.length) {
    providersSettingsStatus.textContent =
      window.bureauI18n.t("settings.providers.none");
    syncProviderAvailability();
    return;
  }
  if (!state.currentChatId && !state.pendingChatId && !state.providerAvailability[providerSelect.value]) {
    const first = ids.find((id) => state.providerAvailability[id]);
    if (first) {
      state.pendingChatProvider = first;
      setProviderControls(first);
      setModeSelection(first, state.lastPermissionMode);
    }
  }
  const unavailable = ids.find((id) =>
    providers[id] && moduleStatus[id].state !== "loaded");
  if (!unavailable) {
    providersSettingsStatus.textContent = "";
  } else {
    const stateKeys = {
      restart_required: "settings.providers.restartRequired",
      module_missing: "settings.providers.moduleMissing",
      dependency_missing: "settings.providers.dependencyMissing",
      internal_error: "settings.providers.internalError",
    };
    const provider = state.providerDefinitions.get(unavailable);
    const stateKey = stateKeys[moduleStatus[unavailable].state]
      || "settings.providers.unavailable";
    providersSettingsStatus.textContent = window.bureauI18n.t(
      "settings.providers.providerUnavailable",
      {
        provider: provider?.label || unavailable,
        status: window.bureauI18n.t(stateKey),
      },
    );
  }
  syncProviderAvailability();
}

async function loadProviderSettings() {
  if (state.providerSettingsBusy) return;
  state.providerSettingsBusy = true;
  syncProviderAvailability();
  try {
    const data = await jsonRequest("/api/providers/settings", "GET");
    applyProviderAvailability(data.providers, data.module_status);
  } catch (error) {
    providersSettingsStatus.textContent = window.bureauI18n.t(
      "settings.providers.loadError", { error: error.message },
    );
    showNotice(providersSettingsStatus.textContent);
  } finally {
    state.providerSettingsBusy = false;
    syncProviderAvailability();
  }
}

async function saveProviderToggle(toggle) {
  if (state.providerSettingsBusy || !state.providerAvailability) return;
  state.providerSettingsBusy = true;
  const enabled = toggle.checked;
  syncProviderAvailability();
  providersSettingsStatus.textContent = window.bureauI18n.t("settings.status.saving");
  try {
    const data = await jsonRequest("/api/providers/settings", "PUT", {
      provider: toggle.dataset.providerEnabled, enabled,
    });
    applyProviderAvailability(data.providers, data.module_status);
    if (enabled && state.providerAvailability?.[toggle.dataset.providerEnabled]) {
      providersSettingsStatus.textContent = window.bureauI18n.t("settings.status.saved");
    }
  } catch (error) {
    providersSettingsStatus.textContent = window.bureauI18n.t(
      "settings.providers.saveError", { error: error.message },
    );
  } finally {
    state.providerSettingsBusy = false;
    syncProviderAvailability();
  }
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) loadProviderSettings();
});

function setModeSelection(provider, mode = defaultProviderMode(provider)) {
  const availableModes = providerDefinition(provider)?.modes || [];
  const selectedMode = availableModes.includes(mode) ? mode : defaultProviderMode(provider);
  permissionModeSelects.forEach((select) => {
    if (availableModes.includes(selectedMode)) select.value = selectedMode;
  });
}


  return { defaultProviderMode, setProviderControls, setModeSelection,
    renderProviderCatalog, loadProviderCatalog, syncProviderAvailability,
    applyProviderAvailability, loadProviderSettings };
}
