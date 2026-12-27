export function modelStorageKey(provider, providerDefinition) {
  return providerDefinition(provider)?.model_storage_key || "copilot-model";
}

export function createModelCatalog({
  state, activeChatProvider, jsonRequest, window, providerDisplayName,
  isCopilotProvider, loadAutoTiers, savedProviderModel, chatModels, chatAutoTiers,
  localStorage, AUTO_TIER_STORAGE_KEY, modelSelect, autoTiersAvailable, Option,
  fusionHighTierId, FUSION_HIGH_SELECTION, providerDefinition, modelSelectionForChat,
  setModelControls, syncReasoningControls, showNotice, setProviderCommands,
}) {
async function loadModels(provider = activeChatProvider()) {
  state.modelCatalogProvider = provider;
  try {
    const data = await jsonRequest("/api/command", "POST", { command: "/model", provider });
    if (state.modelCatalogProvider !== provider) return;
    if (!Array.isArray(data.models) || !data.models.length
      || data.models.some((model) => typeof model !== "string")) {
      throw new Error(window.bureauI18n.t("model.list.invalid", {
        provider: providerDisplayName(provider),
      }));
    }
    if (isCopilotProvider(provider)) await loadAutoTiers();
    if (state.modelCatalogProvider !== provider) return;
    state.modelCatalogMetadata = data.model_options || {};
    setProviderCommands?.(provider, data.commands || []);
    state.reasoningCatalogAvailable = data.reasoning_available === true;
    const selectedModel = state.currentChatId
      ? chatModels.get(state.currentChatId) || savedProviderModel(provider)
      : savedProviderModel(provider);
    const selectedTier = !isCopilotProvider(provider) ? "" : state.currentChatId
      ? chatAutoTiers.get(state.currentChatId) || ""
      : localStorage.getItem(AUTO_TIER_STORAGE_KEY) || "";
    modelSelect.replaceChildren();
    for (const id of data.models) {
      if (id === "auto" && autoTiersAvailable()) {
        modelSelect.append(new Option(window.bureauI18n.t("model.fusion.standard"), "auto"));
        const highTier = fusionHighTierId();
        if (highTier) {
          const tier = state.autoTierCatalog.tiers.find((item) => item.id === highTier);
          const highOption = new Option(
            window.bureauI18n.t("model.fusion.high"), FUSION_HIGH_SELECTION,
          );
          highOption.disabled = tier?.enabled === false;
          if (tier?.message) highOption.title = tier.message;
          modelSelect.append(highOption);
        }
      } else {
        modelSelect.append(new Option(
          id === "auto" ? providerDefinition(provider)?.auto_model_label || "Auto"
            : state.modelCatalogMetadata[id]?.label || id, id,
        ));
      }
    }
    if (!data.models.includes(selectedModel)) {
      modelSelect.append(new Option(
        state.modelCatalogMetadata[selectedModel]?.label || selectedModel, selectedModel,
      ));
    }
    modelSelect.value = modelSelectionForChat(selectedModel, selectedTier);
    state.modelCatalogReadyProvider = provider;
    modelSelect.disabled = false;
    setModelControls(selectedModel, Boolean(state.currentChatId), selectedTier);
    syncReasoningControls();
    showNotice(isCopilotProvider(provider) && state.autoTierLoadError
      ? window.bureauI18n.t("model.fusion.levelsUnavailable", {
        error: state.autoTierLoadError,
      }) : "");
  } catch (err) {
    state.modelCatalogReadyProvider = null;
    modelSelect.disabled = true;
    state.reasoningCatalogAvailable = false;
    syncReasoningControls();
    showNotice(err.message);
  }
}

  return { loadModels };
}
