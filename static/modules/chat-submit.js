export function createChatSubmit({ state, window, document, sessionStorage, FormData = globalThis.FormData, input, modelSelect, reasoningSelect, permissionModeSelects, attachmentPicker, attachmentBtn, messagesEl, chatProviders, chatModels, chatAutoTiers, chatReasoningEfforts, chatUsages, chatPlans, showNotice, currentChatJob, submitInteractionDecision, submitGuidance, isCurrentChatBusy, ensureCwdChat, isDirectoryPickerCommand, openDirectoryPicker, modelForSelection, autoTiersAvailable, tierForSelection, reasoningControlsAvailable, selectedPermissions, canUseMcpMentions, extractMcpMentions, providerSupports, selectedMcpServerIds, renderMcpServers, updateChatBusyState, addMessage, autoResize, renderAttachmentPreviews, createJobActivityElement, sendCommand, hasPendingRelease = () => false, canRevisePendingRelease, revisePendingRelease, newRequestId, rememberJob, streamChat, refreshChatMessages, loadChatList, rememberTransientClaudeUsage, setProviderControls, setModelControls, renderChatUsage, attachPlanActions, openChat, updateSlashSuggestions, isNativeSkill, startWorktreeChat, runRootCommand }) {
  async function submitChat(e) {
    e.preventDefault();
    // Independent of the chat: it also works during a turn.
    if (/^\/root(?:\s|$)/i.test(input.value.trim())) {
      if (runRootCommand(input.value.trim())) {
        input.value = "";
        autoResize();
        updateSlashSuggestions();
      }
      return;
    }
    const selectedProvider = state.currentChatId
      ? chatProviders.get(state.currentChatId) || "copilot" : state.pendingChatProvider;
    if (!state.providerAvailability?.[selectedProvider]) {
      showNotice(window.bureauI18n.t("chat.provider.disabled"));
      return;
    }
    if (state.busy || state.permissionModeSaving || state.pendingPlan) {
      if (state.pendingPlan) showNotice(window.bureauI18n.t("chat.plan.pending"));
      return;
    }
    const text = input.value.trim();
    const imageCommand = /^\/image(?:\s|$)/i.test(text);
    const nativeSkill = isNativeSkill?.(text);
    const activeJob = currentChatJob();
    // Also while the agent works: the new chat does not touch its files.
    if (/^\/worktree(?:\s|$)/i.test(text) && providerSupports(selectedProvider, "working_directory")
      && !activeJob?.interactions?.some((item) => item.status === "pending")) {
      if (/\s/.test(text) || state.attachedFiles.length) {
        showNotice(window.bureauI18n.t("chat.worktree.syntax"));
      } else if (await startWorktreeChat() && input.value.trim() === text) {
        input.value = "";
        autoResize();
        updateSlashSuggestions();
      }
      return;
    }
    if (activeJob && hasPendingRelease()) {
      showNotice(window.bureauI18n.t("command.git.releaseJobBusy"));
      return;
    }
    if (imageCommand && activeJob) {
      showNotice(window.bureauI18n.t("chat.image.command.busy"));
      return;
    }
    if (activeJob) {
      const interaction = activeJob.interactions?.find((item) => item.status === "pending");
      if (interaction) {
        const files = state.attachedFiles;
        if ((!text && !files.length) || !interaction.payload.allow_freeform) return;
        const constraints = interaction.payload.image_attachment_constraints;
        if (files.length && (
          !constraints
          || files.length > constraints.max_count
          || files.some((file) => !constraints.allowed_mime_types.includes(file.type)
            || file.size > constraints.max_bytes_per_image)
        )) {
          showNotice(window.bureauI18n.t("chat.answer.attachmentsUnsupported"));
          return;
        }
        const answer = files.length
          ? text
            ? window.bureauI18n.t("chat.prompt.analyzeAttachmentsWithPrompt", {
              prompt: text,
            })
            : window.bureauI18n.t("chat.prompt.analyzeAttachmentsAlone")
          : text;
        const resolved = await submitInteractionDecision(activeJob, interaction, {
          action: "answer", answer, freeform: true,
        }, true, files);
        if (resolved && files.length) {
          state.attachedFiles = [];
          renderAttachmentPreviews();
          attachmentPicker.hidden = true;
          attachmentBtn.setAttribute("aria-expanded", "false");
        }
        return;
      }
      if (!providerSupports(selectedProvider, "queue") || activeJob.abort_state !== "none") return;
      await submitGuidance(activeJob, "queue");
      return;
    }
    if (isCurrentChatBusy()) return;
    if (hasPendingRelease()) {
      if (!canRevisePendingRelease()) return;
      if (state.attachedFiles.length) {
        showNotice(window.bureauI18n.t("command.git.releaseRevisionAttachments"));
        return;
      }
      if (!text) return;
      state.busy = true;
      updateChatBusyState();
      addMessage(text, "user");
      const releaseChatId = state.currentChatId || state.pendingChatId;
      try {
        if (await revisePendingRelease(text)
            && (state.currentChatId || state.pendingChatId) === releaseChatId
            && input.value.trim() === text) {
          input.value = "";
          autoResize();
        }
      } catch (error) {
        showNotice(error.message);
      } finally {
        state.busy = false;
        updateChatBusyState();
      }
      return;
    }
    if (!text && state.attachedFiles.length === 0) return;
    if (/^\/cwd(?:\s+.+)?$/i.test(text) && state.attachedFiles.length === 0
      && !state.currentChatId && !state.pendingChatId) {
      if (!await ensureCwdChat()) return;
    }
    if (isDirectoryPickerCommand(text) && state.attachedFiles.length === 0) {
      await openDirectoryPicker();
      return;
    }
    if (/^\/(?:badge|bureau)(?:\s|$)/i.test(text)
      && (/\s/.test(text) || state.attachedFiles.length)) {
      showNotice(window.bureauI18n.t("chat.badge.syntax"));
      return;
    }
    const submittedChatId = state.currentChatId || state.pendingChatId;
    const submittedWithoutChat = !submittedChatId;
    const modelSelection = modelSelect.value;
    const submittedModel = modelForSelection(modelSelection);
    const submittedAutoTier = autoTiersAvailable() && submittedModel === "auto"
      ? tierForSelection(modelSelection) : null;
    const submittedReasoningEffort = reasoningControlsAvailable()
      ? reasoningSelect.value : null;
    const submittedPermissions = selectedPermissions();
    const submittedMode = permissionModeSelects[0]?.value || state.lastPermissionMode;
    const activeProvider = state.currentChatId
      ? chatProviders.get(state.currentChatId) || "copilot"
      : state.pendingChatProvider;
    const isSubmittedChatSelected = (chatId) => state.currentChatId === chatId
      || (!state.currentChatId && state.pendingChatId === chatId)
      || (submittedWithoutChat && !state.currentChatId && !state.pendingChatId);
    const submittedFiles = state.attachedFiles;
    const mcpSelection = !imageCommand && canUseMcpMentions()
      ? extractMcpMentions(text)
      : {
        message: text,
        servers: providerSupports(activeProvider, "bureau_mcp") ? selectedMcpServerIds() : [],
        explicit: false,
      };
    const promptText = mcpSelection.message
      || (mcpSelection.explicit
        ? window.bureauI18n.t("chat.prompt.useSelectedMcp")
        : "");
    const imageFiles = submittedFiles.filter((file) => file.type.startsWith("image/"));
    const prompt = imageFiles.length && !imageCommand
      ? `${promptText
        ? window.bureauI18n.t("chat.prompt.analyzeAttachmentsWithPrompt", {
          prompt: promptText,
        })
        : window.bureauI18n.t("chat.prompt.analyzeAttachmentsAlone")}${providerSupports(activeProvider, "image_prompt_marker") ? "\n🖼️" : ""}`
      : promptText;

    state.busy = true;
    renderMcpServers();
    updateChatBusyState();
    const isCommand = state.attachedFiles.length === 0 && (
      /^\/autoname(?:\s|$)/i.test(text)
      || (providerSupports(activeProvider, "git_commands")
        && /^\/git(?:\s|$)/i.test(text))
      || /^\/help\s*$/i.test(text)
      || (providerSupports(activeProvider, "working_directory")
        && /^\/cwd\s+.+$/i.test(text))
    );
    const displayText = promptText || (imageFiles.length ? "" : window.bureauI18n.t(
      "chat.attachments", { count: submittedFiles.length },
    ));
    addMessage(displayText, "user", null, new Date().toISOString(), null, submittedFiles);
    // Text has already been captured for the request; clear the input even if
    // the response fails or streaming is interrupted.
    input.value = "";
    autoResize();
    state.attachedFiles = [];
    renderAttachmentPreviews();
    attachmentPicker.hidden = true;
    attachmentBtn.setAttribute("aria-expanded", "false");
    const activity = createJobActivityElement();
    if (!isCommand) messagesEl.append(activity);
    const pending = isCommand ? null : addMessage(
      window.bureauI18n.t("chat.thinking"), "bot pending",
    );

    try {
      if (isCommand) {
        await sendCommand(text);
        return;
      }
      const formData = new FormData();
      formData.append("message", prompt);
      if (nativeSkill) formData.append("native_skill", "true");
      formData.append("chat_id", submittedChatId || "");
      if (!submittedChatId && activeProvider === "copilot") {
        formData.append("provider", activeProvider);
      }
      formData.append("model", submittedModel);
      if (submittedAutoTier !== null) formData.append("auto_tier", submittedAutoTier);
      if (submittedReasoningEffort !== null) {
        formData.append("reasoning_effort", submittedReasoningEffort);
      }
      formData.append("permissions", JSON.stringify(submittedPermissions));
      formData.append("mode", submittedMode);
      formData.append("mcp_servers", JSON.stringify(mcpSelection.servers));
      formData.append("tool_permissions", "[]");
      submittedFiles.forEach((file) => formData.append("files", file));
      const job = {
        id: newRequestId(), chat_id: submittedChatId, accepted: false,
        text: prompt || `[Allegati ${submittedFiles.length} file]`,
        new_chat_pending: submittedWithoutChat,
      };
      rememberJob(job);
      state.busy = false;
      updateChatBusyState();
      const data = await streamChat(formData, pending, activity, job);
      pending.remove();
      if (data.type === "cancelled") {
        if (data.chat_id && isSubmittedChatSelected(data.chat_id)) {
          state.currentChatId = data.chat_id;
          state.currentChatProvider = chatProviders.get(data.chat_id) || activeProvider;
          state.pendingChatId = null;
          sessionStorage.setItem("copilot-current-chat", data.chat_id);
          try {
            await refreshChatMessages(data.chat_id);
          } catch (error) {
            showNotice(window.bureauI18n.t(
              "chat.history.interruptedRefreshFailed", { error: error.message },
            ));
          }
        }
        loadChatList();
        return;
      }
      if (data.chat_id) {
        const responseChatId = data.chat_id;
        const chatSelected = isSubmittedChatSelected(responseChatId);
        const chatModel = data.chat_model || data.model || submittedModel;
        rememberTransientClaudeUsage(responseChatId, data);
        chatModels.set(responseChatId, chatModel);
        chatAutoTiers.set(responseChatId, submittedAutoTier || "");
        if (submittedReasoningEffort) {
          chatReasoningEfforts.set(responseChatId, submittedReasoningEffort);
        } else {
          chatReasoningEfforts.delete(responseChatId);
        }
        if (!data.native_command) {
          chatUsages.set(responseChatId, data.usage);
          chatPlans.set(responseChatId, !!data.pending_plan);
        }
        chatProviders.set(responseChatId, data.provider || activeProvider);
        if (chatSelected) {
          state.currentChatId = responseChatId;
          state.currentChatProvider = data.provider || activeProvider;
          state.pendingChatId = null;
          sessionStorage.setItem("copilot-current-chat", responseChatId);
          setProviderControls(state.currentChatProvider);
          if (providerSupports(state.currentChatProvider, "auto_model_preserves_selection")) {
            // Auto stays Auto: the effective model appears only on the reply.
            setModelControls(submittedModel, true);
          } else if (providerSupports(state.currentChatProvider, "model_catalog")) {
            setModelControls(chatModel, true);
          }
          if (!data.native_command) state.pendingPlan = !!data.pending_plan;
          renderMcpServers();
          renderChatUsage();
        }
        loadChatList();
      }
      let historyRefreshFailed = false;
      if (isSubmittedChatSelected(data.chat_id)) {
        if (data.native_command) {
          if (data.reply) addMessage(data.reply, "bot");
        } else {
          const reply = data.reply || !imageCommand || state.pendingPlan ? addMessage(
            data.reply || "", "bot", data.model, data.ts, data.message_usage, [],
            data.auto_model === true,
          ) : null;
          if (state.pendingPlan) {
            reply.classList.add("pending-plan-message");
            attachPlanActions(reply);
          }
          try {
            await refreshChatMessages(data.chat_id);
          } catch (err) {
            historyRefreshFailed = true;
            showNotice(window.bureauI18n.t(
              "chat.history.refreshFailed", { error: err.message },
            ));
          }
        }
      }
      if (isSubmittedChatSelected(data.chat_id) && !historyRefreshFailed) {
        showNotice("");
      }
    } catch (err) {
      pending?.remove();
      // Keep the user message visible even on error: it is saved server-side
      // before invoking Copilot, so removing it from the UI would be misleading.
      const errorChatId = err.chat_id || submittedChatId;
      const chatSelected = isSubmittedChatSelected(errorChatId);
      if (err.chat_id && err.usage) chatUsages.set(err.chat_id, err.usage);
      if (chatSelected && err.chat_id) {
        state.currentChatId = err.chat_id;
        state.currentChatProvider = chatProviders.get(err.chat_id) || activeProvider;
        state.pendingChatId = null;
        setProviderControls(state.currentChatProvider);
        if (providerSupports(state.currentChatProvider, "model_catalog")) {
          setModelControls(chatModels.get(err.chat_id) || submittedModel, true);
        }
        renderChatUsage();
      }
      loadChatList();
      if (err.unconfirmed) {
        showNotice(err.message);
        return;
      }
      if (!chatSelected) {
        showNotice(window.bureauI18n.t(
          "chat.background.error", { error: err.message },
        ));
        return;
      }
      const errorMessage = addMessage(window.bureauI18n.t(
        "chat.error.message", { error: err.message },
      ), "error");
      if (err.chat_id) {
        const reloadBtn = document.createElement("button");
        reloadBtn.type = "button";
        reloadBtn.className = "reload-chat-btn";
        reloadBtn.textContent = window.bureauI18n.t("chat.history.reload");
        reloadBtn.addEventListener("click", async () => {
          await loadChatList();
          await openChat(err.chat_id);
        });
        errorMessage.append(reloadBtn);
      }
    } finally {
      activity.remove();
      state.busy = false;
      renderMcpServers();
      updateChatBusyState();
      updateSlashSuggestions();
    }
  }
  return { submitChat };
}
