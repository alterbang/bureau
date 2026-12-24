export function createModelControls({
  state, providerSupports, activeChatProvider, modelStorageKey, jsonRequest, loadChatList,
  document, window, fetch, readApiResponse, showNotice, localStorage, Option,
  modelSelect, reasoningSelect, reasoningSettings, chatModels, chatAutoTiers,
  chatReasoningEfforts, AUTO_TIER_STORAGE_KEY, REASONING_EFFORT_STORAGE_KEY,
  FUSION_HIGH_SELECTION,
}) {
function isCopilotProvider(provider) {
  return providerSupports(provider, "auto_tier_catalog");
}

function autoTiersAvailable() {
  return Boolean(state.autoTierCatalog) && isCopilotProvider(activeChatProvider());
}

function reasoningControlsAvailable() {
  return state.reasoningCatalogAvailable && (isCopilotProvider(state.modelCatalogProvider)
    || providerSupports(state.modelCatalogProvider, "reasoning_effort"))
    && activeChatProvider() === state.modelCatalogProvider;
}

function reasoningStorageKey() {
  const provider = activeChatProvider();
  return providerSupports(provider, "reasoning_effort")
    ? `${REASONING_EFFORT_STORAGE_KEY}:${provider}` : REASONING_EFFORT_STORAGE_KEY;
}

function fusionHighTierId() {
  return state.autoTierCatalog?.tiers?.find((tier) => tier.fusion_tier === "high"
    || tier.id === "hydrafusion")?.id || null;
}

function modelForSelection(selection) {
  return selection === FUSION_HIGH_SELECTION ? "auto" : selection;
}

function tierForSelection(selection) {
  if (selection === FUSION_HIGH_SELECTION) return fusionHighTierId() || "";
  return selection === "auto" ? "" : null;
}

function modelSelectionForChat(model, tier) {
  return model === "auto" && tier && tier === fusionHighTierId()
    ? FUSION_HIGH_SELECTION : model || "auto";
}

function setModelControls(model, isChat = Boolean(state.currentChatId), tierOverride = undefined) {
  const tier = tierOverride !== undefined ? tierOverride : isChat && state.currentChatId
    ? chatAutoTiers.get(state.currentChatId) || ""
    : localStorage.getItem(AUTO_TIER_STORAGE_KEY) || "";
  const selection = modelSelectionForChat(model, tier);
  if (![...modelSelect.options].some((option) => option.value === selection)) {
    const option = document.createElement("option");
    option.value = selection;
    option.textContent = state.modelCatalogMetadata?.[selection]?.label || selection;
    modelSelect.append(option);
  }
  modelSelect.value = selection;
  document.querySelectorAll("[data-model-label]").forEach((label) => {
    label.textContent = window.bureauI18n.t(
      isChat ? "model.chatLabel" : "model.newChatLabel",
    );
  });
  syncReasoningControls();
}

function modelReasoningInfo(selection = modelSelect.value) {
  return state.modelCatalogMetadata[modelForSelection(selection)] || null;
}

function syncReasoningControls() {
  const available = reasoningControlsAvailable();
  reasoningSettings.hidden = !available;
  if (!available) return;
  const model = modelForSelection(modelSelect.value);
  const info = modelReasoningInfo();
  reasoningSelect.replaceChildren();
  if (model === "auto" && !providerSupports(state.modelCatalogProvider, "reasoning_effort")) {
    const option = new Option(window.bureauI18n.t(
      autoTiersAvailable() ? "model.reasoning.autoFusion" : "model.reasoning.autoCopilot",
    ), "");
    reasoningSelect.append(option);
    reasoningSelect.disabled = true;
    return;
  }
  const supported = Array.isArray(info?.supported_reasoning_efforts)
    ? info.supported_reasoning_efforts : [];
  if (!supported.length) {
    reasoningSelect.append(new Option(
      window.bureauI18n.t("model.reasoning.unsupported"), "",
    ));
    reasoningSelect.disabled = true;
    return;
  }
  const defaultEffort = supported.includes(info.default_reasoning_effort)
    ? info.default_reasoning_effort : "";
  reasoningSelect.append(new Option(
    defaultEffort
      ? window.bureauI18n.t("model.reasoning.defaultWithEffort", {
        effort: defaultEffort,
      })
      : window.bureauI18n.t("model.reasoning.default"),
    defaultEffort,
  ));
  for (const effort of supported) {
    if (effort !== defaultEffort) reasoningSelect.append(new Option(effort, effort));
  }
  const saved = state.currentChatId
    ? chatReasoningEfforts.get(state.currentChatId)
    : localStorage.getItem(reasoningStorageKey());
  reasoningSelect.value = supported.includes(saved) ? saved : defaultEffort;
  reasoningSelect.disabled = state.reasoningUpdating || state.modelUpdating;
}

async function loadAutoTiers() {
  state.autoTierLoadError = null;
  try {
    const res = await fetch("/api/copilot/auto-tiers");
    if (res.status === 401) { window.location.href = "/login.html"; return; }
    const data = await readApiResponse(res);
    if (res.status === 409) {
      state.autoTierCatalog = null;
      return false;
    }
    if (!res.ok) throw new Error(data.error || window.bureauI18n.t(
      "error.http", { status: res.status },
    ));
    if (!Array.isArray(data.tiers)) {
      throw new Error(window.bureauI18n.t("model.fusion.invalidCatalog"));
    }
    state.autoTierCatalog = data;
    return true;
  } catch (err) {
    state.autoTierCatalog = null;
    state.autoTierLoadError = err.message;
    return false;
  }
}

reasoningSelect.addEventListener("change", async () => {
  if (state.reasoningUpdating || state.modelUpdating) return;
  const effort = reasoningSelect.value || null;
  if (!state.currentChatId) {
    localStorage.setItem(reasoningStorageKey(), effort || "");
    return;
  }
  const chatId = state.currentChatId;
  const previous = chatReasoningEfforts.get(chatId) || null;
  state.reasoningUpdating = true;
  reasoningSelect.disabled = true;
  try {
    const data = await jsonRequest(
      `/api/chats/${chatId}/reasoning-effort`, "PUT",
      { reasoning_effort: effort },
    );
    if (data.reasoning_effort) chatReasoningEfforts.set(chatId, data.reasoning_effort);
    else chatReasoningEfforts.delete(chatId);
  } catch (err) {
    if (previous) chatReasoningEfforts.set(chatId, previous);
    else chatReasoningEfforts.delete(chatId);
    showNotice(err.message);
  } finally {
    state.reasoningUpdating = false;
    syncReasoningControls();
  }
});


modelSelect.addEventListener("change", async () => {
  if (state.modelUpdating) return;
  const storageKey = modelStorageKey();
  const effortStorageKey = reasoningStorageKey();
  const previousDefault = localStorage.getItem(storageKey) || "auto";
  const previousSelection = state.currentChatId
    ? modelSelectionForChat(chatModels.get(state.currentChatId) || "auto",
      chatAutoTiers.get(state.currentChatId) || "")
    : modelSelectionForChat(previousDefault, localStorage.getItem(AUTO_TIER_STORAGE_KEY) || "");
  const previousTier = state.currentChatId
    ? chatAutoTiers.get(state.currentChatId) || ""
    : localStorage.getItem(AUTO_TIER_STORAGE_KEY) || "";
  const previousEffort = state.currentChatId
    ? chatReasoningEfforts.get(state.currentChatId) || null
    : localStorage.getItem(effortStorageKey) || null;
  const selection = modelSelect.value;
  const model = modelForSelection(selection);
  const tier = tierForSelection(selection);
  const info = state.modelCatalogMetadata[model];
  const supported = info?.supported_reasoning_efforts || [];
  const defaultEffort = supported.includes(info?.default_reasoning_effort)
    ? info.default_reasoning_effort : "";
  const effort = model === "auto" && !providerSupports(activeChatProvider(), "reasoning_effort") ? null
    : supported.includes(previousEffort) ? previousEffort : defaultEffort || null;
  setModelControls(model, Boolean(state.currentChatId), tier || "");
  if (!state.currentChatId) {
    localStorage.setItem(storageKey, model);
    localStorage.setItem(AUTO_TIER_STORAGE_KEY, tier || "");
    if (effort) localStorage.setItem(effortStorageKey, effort);
    else localStorage.removeItem(effortStorageKey);
    syncReasoningControls();
    return;
  }

  const chatId = state.currentChatId;
  state.modelUpdating = true;
  modelSelect.disabled = true;
  syncReasoningControls();
  try {
    if ((chatModels.get(chatId) || "auto") !== model) {
      const data = await jsonRequest("/api/command", "POST", {
        command: `/model ${model}`,
      });
      chatModels.set(chatId, data.model);
      showNotice(data.reply);
    }
    if (isCopilotProvider(activeChatProvider())) {
      const data = await jsonRequest(`/api/chats/${chatId}/auto-tier`, "PUT", {
        auto_tier: tier || "",
      });
      chatAutoTiers.set(chatId, data.auto_tier);
    }
    const data = await jsonRequest(`/api/chats/${chatId}/reasoning-effort`, "PUT", {
      reasoning_effort: effort,
    });
    if (data.reasoning_effort) chatReasoningEfforts.set(chatId, data.reasoning_effort);
    else chatReasoningEfforts.delete(chatId);
    localStorage.setItem(storageKey, model);
    localStorage.setItem(AUTO_TIER_STORAGE_KEY, tier || "");
    if (effort) localStorage.setItem(effortStorageKey, effort);
    else localStorage.removeItem(effortStorageKey);
    loadChatList();
  } catch (err) {
    if (state.currentChatId === chatId) {
      chatModels.set(chatId, modelForSelection(previousSelection));
      chatAutoTiers.set(chatId, previousTier);
      if (previousEffort) chatReasoningEfforts.set(chatId, previousEffort);
      else chatReasoningEfforts.delete(chatId);
      setModelControls(chatModels.get(chatId), true, previousTier);
    }
    localStorage.setItem(storageKey, previousDefault);
    localStorage.setItem(AUTO_TIER_STORAGE_KEY, previousTier);
    if (previousEffort) localStorage.setItem(effortStorageKey, previousEffort);
    else localStorage.removeItem(effortStorageKey);
    showNotice(err.message);
  } finally {
    state.modelUpdating = false;
    modelSelect.disabled = false;
    syncReasoningControls();
  }
});


  return { isCopilotProvider, autoTiersAvailable, reasoningControlsAvailable,
    fusionHighTierId, modelForSelection, tierForSelection, modelSelectionForChat,
    setModelControls, syncReasoningControls, loadAutoTiers };
}
