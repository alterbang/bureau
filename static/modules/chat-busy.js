export function getCurrentChatJob(activeJobs, chatId) {
  return [...activeJobs.values()].find((job) => job.chat_id === chatId) || null;
}

export function isChatBusy(activeJobs, chatId) {
  return [...activeJobs.values()].some((job) => job.chat_id === chatId);
}

export function createChatBusyState({ window, document, currentChatJob, isCurrentChatBusy, getCurrentChatId, getPendingChatProvider, getProviderAvailability, providerSupports, getPermissionModeSaving, getPendingPlan, getBusy, chatProviders, input, sendBtn, sendBtnLabel, steerBtn, attachmentBtn, badgeStartBtn, isInBureauDirectory, renderJobControls, renderInteractionChoices, renderInspector }) {
  function updateChatBusyState() {
    const chatBusy = isCurrentChatBusy();
    const job = currentChatJob();
    const provider = getCurrentChatId()
      ? chatProviders.get(getCurrentChatId()) || "copilot" : getPendingChatProvider();
    const providerEnabled = Boolean(getProviderAvailability()?.[provider]);
    document.getElementById("providerDisabledNotice").hidden =
      !getProviderAvailability() || providerEnabled;
    const canGuide = providerEnabled && !!job && providerSupports(provider, "steering") && job.status !== "cancelled"
      && job.abort_state === "none" && !(job.interactions || []).some(
        (item) => ["pending", "resolving"].includes(item.status),
      );
    const waitingForAnswer = providerEnabled && !!job && job.abort_state === "none"
      && (job.interactions || []).some((item) => item.status === "pending");
    const activeQuestion = waitingForAnswer
      ? job.interactions.find((item) => item.status === "pending") : null;
    const canTypeAnswer = !!activeQuestion?.payload.allow_freeform;
    const canAttachImageAnswer = canTypeAnswer
      && !!activeQuestion?.payload.image_attachment_constraints;
    const sendLabel = window.bureauI18n.t(
      waitingForAnswer ? "chat.answer" : canGuide ? "chat.queue" : "chat.send.label",
    );
    sendBtn.dataset.mode = waitingForAnswer ? "answer" : canGuide ? "queue" : "send";
    sendBtnLabel.textContent = sendLabel;
    sendBtn.setAttribute("aria-label", window.bureauI18n.t(
      waitingForAnswer ? "chat.answer_aria" : canGuide ? "chat.queue_aria" : "chat.send",
    ));
    sendBtn.title = window.bureauI18n.t(
      waitingForAnswer ? "chat.answer_title" : canGuide ? "chat.queue_title" : "chat.send",
    );
    sendBtn.disabled = !providerEnabled || getBusy() || getPermissionModeSaving() || getPendingPlan()
      || (chatBusy && !canGuide && !waitingForAnswer)
      || (waitingForAnswer && !canTypeAnswer);
    badgeStartBtn.hidden = !!getCurrentChatId() || sendBtn.disabled
      || !providerSupports(provider, "working_directory") || isInBureauDirectory();
    input.disabled = waitingForAnswer && !canTypeAnswer;
    input.placeholder = waitingForAnswer
      ? canTypeAnswer ? window.bureauI18n.t("chat.answer_placeholder")
        : window.bureauI18n.t("chat.answer.choose")
      : window.bureauI18n.t("chat.message.placeholder");
    steerBtn.hidden = !canGuide;
    steerBtn.disabled = getBusy() || getPermissionModeSaving() || !canGuide;
    attachmentBtn.disabled = !providerEnabled || getBusy()
      || (chatBusy && !canAttachImageAnswer) || getPendingPlan();
    document.querySelectorAll(".plan-actions button").forEach((button) => {
      button.disabled = getBusy() || chatBusy || (!providerEnabled && button.dataset.planApprove === "true");
    });
    renderJobControls(job);
    renderInteractionChoices();
    renderInspector?.();
  }
  return { updateChatBusyState };
}
