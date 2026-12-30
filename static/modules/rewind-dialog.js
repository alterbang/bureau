export function createRewindDialog({ window, document, sessionStorage, fetch, readApiResponse, jsonRequest, showNotice, getCurrentChatId, getAttachedFiles, setAttachedFiles, input, rewindDialog, rewindFilesMode, rewindPrompt, rewindWarning, rewindFilePreview, rewindStatus, rewindApply, rewindVerify, rewindCancel, loadChatList, openChat, refreshChatMessages, renderAttachmentPreviews, attachmentPicker, attachmentBtn, autoResize, newRequestId }) {
  let rewindDialogState = null;
  const PENDING_REWIND_KEY = "copilot-pending-rewind";

  function selectedRewindMode() {
    return rewindDialog.querySelector('input[name="rewindMode"]:checked')?.value
      || "conversation";
  }

  function renderRewindFiles(files) {
    rewindFilePreview.replaceChildren();
    if (files.file_count === null) {
      rewindFilePreview.textContent =
        window.bureauI18n.t("rewind.preview.filesUnlisted");
      rewindFilePreview.hidden = false;
      return;
    }
    if (!files.files.length) {
      rewindFilePreview.textContent =
        window.bureauI18n.t("rewind.preview.noFiles");
      rewindFilePreview.hidden = false;
      return;
    }
    const summary = document.createElement("p");
    summary.textContent = window.bureauI18n.t(
      "rewind.preview.fileCount", { count: files.file_count },
    );
    const list = document.createElement("ul");
    files.files.forEach((file) => {
      const item = document.createElement("li");
      item.textContent = `${file.path} · ${file.change_type} · +${file.lines_added}/−${file.lines_removed}`;
      list.appendChild(item);
    });
    rewindFilePreview.append(summary, list);
    rewindFilePreview.hidden = false;
  }

  async function requestRewindPreview(state, mode) {
    const previewRequest = (state.previewRequest || 0) + 1;
    state.previewRequest = previewRequest;
    state.mode = mode;
    state.preview = null;
    rewindApply.disabled = true;
    rewindStatus.textContent = window.bureauI18n.t("rewind.preview.checking");
    rewindFilePreview.hidden = mode !== "conversation-and-files";
    if (mode === "conversation-and-files") rewindFilePreview.textContent = "";
    try {
      const preview = await jsonRequest(
        `/api/chats/${state.chatId}/rewind/preview`,
        "POST", { event_id: state.eventId, mode },
      );
      if (rewindDialogState !== state || state.previewRequest !== previewRequest) return;
      state.preview = preview;
      if (mode === "conversation-and-files") renderRewindFiles(preview.files);
      rewindStatus.textContent = "";
      rewindApply.textContent = window.bureauI18n.t(
        mode === "conversation-and-files"
          ? "rewind.apply.conversationAndFiles"
          : preview.fork ? "chat.new" : "rewind.apply.conversation",
      );
      rewindApply.disabled = false;
    } catch (error) {
      if (rewindDialogState !== state || state.previewRequest !== previewRequest) return;
      rewindStatus.textContent = error.message;
      rewindApply.disabled = true;
    }
  }

  async function showChatRewindDialog(chatId, eventId, origin) {
    if (getCurrentChatId() !== chatId) return;
    const pending = pendingRewindOperation();
    if (pending) {
      if (pending.chat_id === chatId) await recoverPendingRewind();
      else showNotice(window.bureauI18n.t("rewind.pending.checkFirst"));
      return;
    }
    const state = {
      chatId, eventId, origin, mode: "conversation", preview: null,
      inFlight: false, prompt: "", draftAtStart: "", filesAtStart: [],
    };
    rewindDialogState = state;
    rewindPrompt.textContent = window.bureauI18n.t("rewind.preview.loading");
    rewindWarning.textContent = "";
    rewindFilePreview.replaceChildren();
    rewindFilePreview.hidden = true;
    rewindStatus.textContent = "";
    rewindDialog.querySelectorAll('input[name="rewindMode"]').forEach((radio) => {
      radio.checked = radio.value === "conversation";
      radio.disabled = radio.value === "conversation-and-files";
    });
    rewindApply.disabled = true;
    rewindApply.hidden = false;
    rewindVerify.hidden = true;
    rewindCancel.disabled = false;
    rewindDialog.querySelector("#rewindModes").disabled = false;
    rewindDialog.querySelector("#rewindModes").hidden = false;
    rewindDialog.showModal();
    await requestRewindPreview(state, "conversation");
    if (rewindDialogState !== state || !state.preview) return;
    rewindPrompt.textContent = state.preview.prompt;
    rewindFilesMode.disabled = !state.preview.files_available;
    rewindDialog.querySelector("#rewindModes").hidden =
      Boolean(state.preview.fork && !state.preview.files_available);
    rewindWarning.textContent = window.bureauI18n.t(state.preview.warning_key)
      + (state.preview.fork ? "" : ` ${window.bureauI18n.t("rewind.warning.files")}`);
    state.draftAtStart = input.value;
    state.filesAtStart = [...getAttachedFiles()];
  }

  function hasChangedComposer(state) {
    return input.value !== state.draftAtStart
      || getAttachedFiles().length !== state.filesAtStart.length
      || getAttachedFiles().some((file, index) => file !== state.filesAtStart[index]);
  }

  function setRewindInFlight(inFlight) {
    if (rewindDialogState) rewindDialogState.inFlight = inFlight;
    rewindApply.disabled = inFlight || !rewindDialogState?.preview;
    rewindCancel.disabled = inFlight;
    rewindFilesMode.disabled = inFlight || !rewindDialogState?.preview?.files_available;
    rewindDialog.querySelectorAll('input[name="rewindMode"]').forEach((radio) => {
      radio.disabled = inFlight || (radio.value === "conversation-and-files"
        && !rewindDialogState?.preview?.files_available);
    });
  }

  function pendingRewindOperation() {
    const raw = sessionStorage.getItem(PENDING_REWIND_KEY);
    if (!raw) return null;
    const pending = JSON.parse(raw);
    if (!pending || typeof pending.chat_id !== "string"
      || typeof pending.request_id !== "string") {
      throw new Error(window.bureauI18n.t("rewind.operation.invalidState"));
    }
    return pending;
  }

  function clearPendingRewind() {
    sessionStorage.removeItem(PENDING_REWIND_KEY);
  }

  async function completeRewindOperation(operation, pending) {
    if (operation.status === "failed") {
      clearPendingRewind();
      if (rewindDialogState) rewindDialogState.inFlight = false;
      rewindCancel.disabled = false;
      rewindStatus.textContent = operation.error
        || window.bureauI18n.t("rewind.operation.notApplied");
      rewindApply.disabled = true;
      rewindVerify.hidden = true;
      showNotice(operation.error || window.bureauI18n.t("rewind.operation.notApplied"));
      return;
    }
    if (!["succeeded", "partial"].includes(operation.status)) {
      return false;
    }
    clearPendingRewind();
    const result = operation.result || {};
    let promptRestored = false;
    let refreshWarning = "";
    try {
      await loadChatList();
    } catch (error) {
      refreshWarning = window.bureauI18n.t("rewind.warning.chatListRefresh", {
        error: error.message,
      });
    }
    if (result.new_chat_id && getCurrentChatId() === operation.chat_id) {
      try {
        if (!await openChat(result.new_chat_id)) {
          throw new Error(window.bureauI18n.t("chat.history.unavailable"));
        }
      } catch (error) {
        refreshWarning = window.bureauI18n.t("rewind.warning.historyRefresh", {
          error: error.message,
        });
      }
    }
    const targetChatId = result.new_chat_id || operation.chat_id;
    if (result.conversation_truncated && getCurrentChatId() === targetChatId) {
      try {
        await refreshChatMessages(result.new_chat_id || operation.chat_id);
      } catch (error) {
        refreshWarning = window.bureauI18n.t("rewind.warning.historyRefresh", {
          error: error.message,
        });
      }
      const prompt = typeof pending?.prompt === "string" ? pending.prompt : "";
      if (prompt && getCurrentChatId() === targetChatId) {
        const changed = rewindDialogState?.chatId === operation.chat_id
          ? hasChangedComposer(rewindDialogState)
          : Boolean(input.value.trim() || getAttachedFiles().length);
        if (!changed || await window.bureauDialog.confirm({
          message: window.bureauI18n.t("dialog.rewind.restorePrompt"),
          confirmLabel: window.bureauI18n.t("common.replace"),
        })) {
          input.value = prompt;
          setAttachedFiles([]);
          renderAttachmentPreviews();
          attachmentPicker.hidden = true;
          attachmentBtn.setAttribute("aria-expanded", "false");
          autoResize();
          promptRestored = true;
        } else {
          showNotice(window.bureauI18n.t("rewind.result.draftKept"));
        }
      }
    }
    const skipped = result.skipped_files || [];
    const restored = result.restored_files || [];
    let message = window.bureauI18n.t(result.new_chat_id
      ? "rewind.result.forkCreated" : operation.status === "succeeded"
      ? promptRestored
        ? "rewind.result.promptReady" : "rewind.result.conversationRestored"
      : result.conversation_truncated
        ? "rewind.result.conversationPartial"
        : "rewind.result.filesPartial");
    if (restored.length || skipped.length) {
      message += ` ${window.bureauI18n.t("rewind.result.fileCounts", {
        restored: restored.length,
        skipped: skipped.length,
      })}`;
    }
    if (result.error) message += ` ${result.error}`;
    if (refreshWarning) message += ` ${refreshWarning}`;
    if (skipped.length && rewindDialog.open) {
      rewindFilePreview.replaceChildren();
      const heading = document.createElement("p");
      heading.textContent = window.bureauI18n.t("rewind.result.skippedFiles");
      const list = document.createElement("ul");
      skipped.forEach((file) => {
        const item = document.createElement("li");
        item.textContent = `${file.path} — motivo: ${file.reason}`;
        list.appendChild(item);
      });
      rewindFilePreview.append(heading, list);
      rewindFilePreview.hidden = false;
      rewindStatus.textContent = message;
      rewindDialog.querySelector("#rewindModes").disabled = true;
      rewindApply.hidden = true;
      rewindVerify.hidden = true;
      rewindCancel.disabled = false;
      if (rewindDialogState) rewindDialogState.inFlight = false;
      rewindCancel.focus();
      showNotice(message);
      return true;
    }
    showNotice(message);
    const origin = rewindDialogState?.origin;
    if (rewindDialog.open) rewindDialog.close();
    rewindDialogState = null;
    if (origin?.isConnected) origin.focus();
    return true;
  }

  async function checkRewindOperation(pending = pendingRewindOperation()) {
    if (!pending) return;
    rewindVerify.disabled = true;
    rewindStatus.textContent = window.bureauI18n.t("rewind.operation.recovering");
    try {
      const response = await fetch(
        `/api/chats/${pending.chat_id}/rewind-operations/${pending.request_id}`,
        { cache: "no-store" },
      );
      if (response.status === 401) {
        window.location.href = "/login.html";
        throw new Error(window.bureauI18n.t("app.auth.unauthenticated"));
      }
      const operation = await readApiResponse(response);
      if (!response.ok) {
        rewindStatus.textContent = response.status === 404
          ? window.bureauI18n.t("rewind.operation.unavailable")
          : operation.error || window.bureauI18n.t("rewind.operation.verifyFailed");
        return;
      }
      if (operation.status === "running" || operation.status === "prepared") {
        rewindStatus.textContent = window.bureauI18n.t("rewind.operation.running");
        return;
      }
      if (operation.status === "uncertain") {
        rewindStatus.textContent =
          window.bureauI18n.t("rewind.operation.uncertain");
        return;
      }
      await completeRewindOperation(operation, pending);
    } catch (error) {
      rewindStatus.textContent = window.bureauI18n.t(
        "rewind.operation.error", { error: error.message },
      );
    } finally {
      rewindVerify.disabled = false;
    }
  }

  async function submitChatRewind() {
    const state = rewindDialogState;
    if (!state?.preview || state.inFlight) return;
    if ((input.value.trim() || getAttachedFiles().length)
      && !await window.bureauDialog.confirm({
        message: window.bureauI18n.t("dialog.rewind.replaceDraft"),
        confirmLabel: window.bureauI18n.t("common.replace"),
      })) {
      return;
    }
    state.prompt = state.preview.prompt;
    state.mode = selectedRewindMode();
    const requestId = newRequestId();
    const pending = { chat_id: state.chatId, request_id: requestId, prompt: state.prompt };
    sessionStorage.setItem(PENDING_REWIND_KEY, JSON.stringify(pending));
    setRewindInFlight(true);
    rewindStatus.textContent =
      window.bureauI18n.t("rewind.operation.submitting");
    try {
      const response = await fetch(`/api/chats/${state.chatId}/rewind`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
        body: JSON.stringify({
          request_id: requestId, event_id: state.eventId,
          revision: state.preview.revision, mode: state.mode,
        }),
      });
      if (response.status === 401) {
        window.location.href = "/login.html";
        throw new Error("non autenticato");
      }
      const operation = await readApiResponse(response);
      if (operation.status === "uncertain" || operation.status === "running"
        || operation.status === "prepared") {
        rewindStatus.textContent = operation.error
          || window.bureauI18n.t("rewind.operation.uncertain");
        rewindVerify.hidden = false;
        rewindApply.disabled = true;
        state.inFlight = false;
        return;
      }
      if (!response.ok && !operation.status) {
        clearPendingRewind();
        rewindStatus.textContent = operation.error || window.bureauI18n.t(
          "error.http", { status: response.status },
        );
        setRewindInFlight(false);
        return;
      }
      await completeRewindOperation(operation, pending);
    } catch (error) {
      rewindStatus.textContent = window.bureauI18n.t(
        "rewind.operation.uncertainError", { error: error.message },
      );
      rewindVerify.hidden = false;
      rewindApply.disabled = true;
      state.inFlight = false;
      rewindCancel.disabled = false;
    }
  }

  rewindDialog.querySelectorAll('input[name="rewindMode"]').forEach((radio) => {
    radio.addEventListener("change", () => {
      if (radio.checked && rewindDialogState && !rewindDialogState.inFlight) {
        requestRewindPreview(rewindDialogState, radio.value);
      }
    });
  });
  rewindApply.addEventListener("click", submitChatRewind);
  rewindVerify.addEventListener("click", () => checkRewindOperation());
  rewindCancel.addEventListener("click", () => rewindDialog.close());
  rewindDialog.addEventListener("cancel", (event) => {
    if (rewindDialogState?.inFlight) event.preventDefault();
  });
  rewindDialog.addEventListener("close", () => {
    if (rewindDialogState?.origin?.isConnected) rewindDialogState.origin.focus();
    if (!rewindDialogState?.inFlight) rewindDialogState = null;
  });

  async function recoverPendingRewind() {
    const pending = pendingRewindOperation();
    if (!pending) return;
    rewindDialogState = {
      chatId: pending.chat_id, requestId: pending.request_id,
      prompt: pending.prompt || "", inFlight: false,
    };
    rewindPrompt.textContent = pending.prompt
      || window.bureauI18n.t("rewind.prompt.unavailable");
    rewindWarning.textContent =
      window.bureauI18n.t("rewind.operation.alreadySubmitted");
    rewindStatus.textContent =
      window.bureauI18n.t("rewind.operation.recovering");
    rewindApply.disabled = true;
    rewindApply.hidden = true;
    rewindVerify.hidden = false;
    rewindCancel.disabled = false;
    rewindDialog.showModal();
    await checkRewindOperation(pending);
  }
  return { showChatRewindDialog, recoverPendingRewind, selectedRewindMode, setRewindInFlight, completeRewindOperation };
}
