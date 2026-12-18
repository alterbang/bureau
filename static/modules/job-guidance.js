export function createJobGuidance({
  state, input, window, chatProviders, newRequestId,
  updateChatBusyState, jsonRequest, loadChatQueue, showNotice, rememberJob,
  renderPendingSteerMessages, autoResize,
}) {
async function submitGuidance(job, mode) {
  if (!state.providerAvailability?.[chatProviders.get(job.chat_id) || state.pendingChatProvider]) {
    showNotice(window.bureauI18n.t("job.provider.disabled"));
    return;
  }
  const text = input.value.trim();
  if (!text || state.busy || state.permissionModeSaving || state.attachedFiles.length || state.pendingPlan
    || (job.interactions || []).some((item) => ["pending", "resolving"].includes(item.status))) {
    return;
  }
  if (text.startsWith("/")) {
    showNotice(window.bureauI18n.t("job.guidance.textOnly"));
    return;
  }
  const requestId = newRequestId();
  state.busy = true;
  updateChatBusyState();
  try {
    if (mode === "queue") {
      const item = await jsonRequest(`/api/chats/${job.chat_id}/queue`, "POST", {
        request_id: job.pendingQueueId || requestId, text,
      });
      job.pendingQueueId = null;
      await loadChatQueue(job.chat_id);
      showNotice(window.bureauI18n.t("job.queue.added"));
    } else {
      const result = await jsonRequest(`/api/chat/jobs/${job.id}/steer`, "POST", {
        request_id: job.pendingSteerId || requestId, text,
      });
      if (!["sent", "observed"].includes(result.status)) {
        job.pendingSteerId = result.id;
        rememberJob(job);
        showNotice(window.bureauI18n.t("job.steer.unconfirmed"));
        return;
      }
      if (typeof result.message_id !== "string" || !result.message_id) {
        throw new Error(window.bureauI18n.t("job.steer.missingMessageId"));
      }
      job.pendingSteerId = null;
      job.visibleSteers ||= [];
      if (!job.visibleSteers.some((steer) => steer.message_id === result.message_id)) {
        job.visibleSteers.push({ message_id: result.message_id, text });
      }
      if (state.currentChatId === job.chat_id || (!state.currentChatId && state.pendingChatId === job.chat_id)) {
        renderPendingSteerMessages(job.chat_id, [job]);
      }
      showNotice(window.bureauI18n.t("job.steer.sent"));
    }
    input.value = "";
    autoResize();
  } catch (error) {
    if (mode === "queue") job.pendingQueueId ||= requestId;
    else job.pendingSteerId ||= requestId;
    rememberJob(job);
    showNotice(window.bureauI18n.t(
      "job.submit.uncertain", { error: error.message },
    ));
  } finally {
    state.busy = false;
    updateChatBusyState();
  }
}


  return { submitGuidance };
}
