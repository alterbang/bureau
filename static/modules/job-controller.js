import { createJobReconciler, pendingJobChatId } from "./job-reconcile.js";

export function createJobController({ window, jobFetch, showNotice, clearJob, rememberJob, activeJobs, restorePendingJob, getCurrentChatId, getPendingChatId, setPendingChatId, jobEventWaiters, terminalJobResults, jobReconciliations, jobEventVersions, completedJobIds, completedJobOrder, toolActivityName, chatQueues, findJobProgressElement, setThinkingMessage, renderJobProgress, renderChatQueue, loadChatList, loadChatQueue, loadChatBranch, loadUsageStatus, setPromptSuggestion = () => {}, reconcileIntervalMs = 5000, canClearNotice = () => true }) {
  async function startJobRequest(url, options, job) {
    let res;
    let data;
    try {
      ({ res, data } = await jobFetch(job, url, options));
    } catch (_error) {
      showNotice(window.bureauI18n.t("job.request.connectionSuspended"));
      return;
    }
    if (res.status === 401) {
      window.location.href = "/login.html";
      throw new Error(window.bureauI18n.t("app.auth.unauthenticated"));
    }
    if (!res.ok) {
      clearJob(job);
      throw Object.assign(new Error(data.error || window.bureauI18n.t(
        "error.http", { status: res.status },
      )), data);
    }
    if (data.job_id !== job.id || !data.chat_id) {
      showNotice(window.bureauI18n.t("job.request.unreadableConfirmation"));
      return;
    }
    job.accepted = true;
    job.chat_id = data.chat_id;
    setPendingChatId(pendingJobChatId(job, getCurrentChatId(), getPendingChatId()));
    rememberJob(job);
    loadChatList();
  }

  function applyIncomingJobState(data, fromEvent = false) {
    if (!data?.job_id || !data.chat_id
      || !["running", "done", "error", "cancelled"].includes(data.status)
      || (data.status !== "running" && !data.result)) {
      showNotice(window.bureauI18n.t("job.response.unreadable"));
      return;
    }
    if (completedJobIds.has(data.job_id)) return;
    let job = activeJobs.get(data.job_id);
    if (!job) {
      job = {
        id: data.job_id, chat_id: data.chat_id, accepted: true,
        progress: { content: "", tools: [] },
      };
      rememberJob(job);
      void restorePendingJob(job);
    }
    if (fromEvent) jobEventVersions.set(job, (jobEventVersions.get(job) || 0) + 1);
    applyJobState(job, data);
    if (data.status === "running") setPromptSuggestion(job.chat_id, null);
    if (data.status !== "running") {
      terminalJobResults.set(job.id, data);
      jobEventWaiters.get(job.id)?.resolve(data);
    }
  }

  function applyJobState(job, data) {
    job.accepted = true;
    job.chat_id = data.chat_id;
    setPendingChatId(pendingJobChatId(job, getCurrentChatId(), getPendingChatId()));
    if (canClearNotice() && (getCurrentChatId() === job.chat_id
      || (!getCurrentChatId() && getPendingChatId() === job.chat_id))) {
      showNotice("");
    }
    job.progress = {
      content: data.progress?.content || "",
      tools: (data.progress?.tools || []).map(toolActivityName),
      // Parallel to tools: subagents are shown under the call that started them.
      toolCallIds: (data.progress?.tools || []).map((tool) => tool?.data?.toolCallId || null),
      tasks: Array.isArray(data.progress?.tasks) ? data.progress.tasks : [],
      subagents: Array.isArray(data.progress?.subagents) ? data.progress.subagents : [],
      thoughts: Array.isArray(data.progress?.thoughts) ? data.progress.thoughts : [],
      images: Array.isArray(data.progress?.images) ? data.progress.images : [],
      files: Array.isArray(data.progress?.files) ? data.progress.files : [],
      model: typeof data.progress?.model === "string" ? data.progress.model : "",
      context: data.progress?.context || null,
    };
    job.runner = data.runner;
    job.abort_state = data.abort_state || "none";
    job.status = data.status;
    job.phase = data.phase;
    job.queue = data.queue || [];
    chatQueues.set(job.chat_id, job.queue);
    job.interactions = data.interactions || [];
    const pending = findJobProgressElement(job, "pending");
    if (pending?.classList.contains("thinking") && !job.progress.content) {
      setThinkingMessage(pending, true);
      job.thinkingIndex = Number(pending.dataset.thinkingIndex);
      job.thinkingUpdatedAt = Number(pending.dataset.thinkingUpdatedAt);
    }
    rememberJob(job);
    renderJobProgress(job);
    renderChatQueue(job.chat_id);
    if (data.status === "running" && !job.sidebarUpdated
      && (data.progress?.content || data.progress?.tools?.length
        || data.progress?.thoughts?.length)) {
      job.sidebarUpdated = true;
      rememberJob(job);
      loadChatList();
    }
  }

  const reconcileJob = createJobReconciler({
    jobReconciliations, jobFetch, window, showNotice, clearJob, applyIncomingJobState,
    getEventVersion: (job) => jobEventVersions.get(job) || 0,
  });

  async function recoverKnownJobs() {
    await Promise.all([...activeJobs.values()].map(async (job) => {
      try {
        await reconcileJob(job);
      } catch (error) {
        showNotice(error.recoverable
          ? window.bureauI18n.t("job.request.connectionSuspended") : error.message);
      }
    }));
  }

  async function finishJob(job, data) {
    jobEventWaiters.delete(job.id);
    terminalJobResults.delete(job.id);
    completedJobIds.add(job.id);
    completedJobOrder.push(job.id);
    if (completedJobOrder.length > 256) {
      completedJobIds.delete(completedJobOrder.shift());
    }
    clearJob(job);
    void loadUsageStatus(job.chat_id);
    await loadChatQueue(job.chat_id);
    if (getCurrentChatId() === job.chat_id) await loadChatBranch(job.chat_id);
    if (data.status === "cancelled") {
      showNotice(data.result?.error || window.bureauI18n.t("job.abort.confirmed"));
      return data.result;
    }
    if (data.status === "error") {
      throw Object.assign(new Error(
        data.result?.error || window.bureauI18n.t("job.processing.error"),
      ), data.result);
    }
    return data.result;
  }

  async function waitForJob(job) {
    if (!job.accepted && !terminalJobResults.has(job.id)) {
      try {
        await reconcileJob(job);
      } catch (error) {
        if (!error.recoverable) throw error;
        showNotice(window.bureauI18n.t("job.request.connectionSuspended"));
      }
    }
    const completed = terminalJobResults.get(job.id);
    if (completed) return finishJob(job, completed);
    if (!activeJobs.has(job.id)) return undefined;
    let reconciliationTimer;
    const scheduleReconciliation = () => {
      if (!activeJobs.has(job.id) || terminalJobResults.has(job.id)) return;
      reconciliationTimer = setTimeout(async () => {
        reconciliationTimer = undefined;
        try {
          await reconcileJob(job);
        } catch (error) {
          if (!error.recoverable) {
            jobEventWaiters.get(job.id)?.reject(error);
            return;
          }
          showNotice(window.bureauI18n.t("job.request.connectionSuspended"));
        }
        scheduleReconciliation();
      }, reconcileIntervalMs);
    };
    const result = new Promise((resolve, reject) => {
      jobEventWaiters.set(job.id, { resolve, reject });
    });
    scheduleReconciliation();
    try {
      return await finishJob(job, await result);
    } finally {
      if (reconciliationTimer !== undefined) clearTimeout(reconciliationTimer);
    }
  }
  return { startJobRequest, applyIncomingJobState, reconcileJob, recoverKnownJobs, waitForJob };
}
