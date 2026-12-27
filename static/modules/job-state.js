export function createJobState({ window, sessionStorage, activeJobs, chatContexts, terminalJobResults, staleChats, getCurrentChatId, getPendingChatId, settingsView, statisticsView, searchView, renderJobProgress, removeJobProgress, updateChatBusyState, renderChatUsage, reconcileJob, waitForJob, loadChatList, openChat, showNotice }) {
  function adoptRunningJob(chat) {
    if (!chat?.job_id || activeJobs.has(chat.job_id)
      || [...activeJobs.values()].some((job) => job.chat_id === chat.id)) return;
    const job = {
      id: chat.job_id, chat_id: chat.id, accepted: true, progress: { content: "", tools: [] },
    };
    rememberJob(job);
    restorePendingJob(job);
  }


  function persistActiveJobs() {
    const storedJobs = [...activeJobs.values()].map((activeJob) => {
      const { progress, interactions, visibleSteers, ...storedJob } = activeJob;
      if (progress) storedJob.progress = {
        tools: progress.tools || [], toolCallIds: progress.toolCallIds || [],
        tasks: progress.tasks || [],
        subagents: progress.subagents || [],
      };
      return storedJob;
    });
    sessionStorage.setItem("copilot-pending-jobs", JSON.stringify(storedJobs));
  }

  function rememberJob(job) {
    activeJobs.set(job.id, job);
    persistActiveJobs();
    sessionStorage.removeItem("copilot-pending-job");
    updateChatBusyState();
  }

  function clearJob(job) {
    activeJobs.delete(job.id);
    chatContexts.delete(job.chat_id);
    removeJobProgress(job);
    persistActiveJobs();
    updateChatBusyState();
    if (getCurrentChatId() === job.chat_id) renderChatUsage();
  }


  async function restorePendingJob(job) {
    job.progress ||= { content: "", tools: [] };
    renderJobProgress(job);
    try {
      if (!terminalJobResults.has(job.id)) {
        try {
          await reconcileJob(job);
        } catch (error) {
          if (!error.recoverable) throw error;
          showNotice(window.bureauI18n.t("job.request.connectionSuspended"));
        }
      }
      const data = await waitForJob(job);
      await loadChatList();
      if (getCurrentChatId() === data.chat_id && settingsView.hidden && statisticsView.hidden
          && (searchView?.hidden ?? true)) {
        await openChat(data.chat_id, true);
      } else {
        staleChats.add(data.chat_id);
      }
    } catch (err) {
      if (getCurrentChatId() === job.chat_id || getPendingChatId() === job.chat_id) {
        showNotice(err.message);
      }
    } finally {
      removeJobProgress(job);
      updateChatBusyState();
    }
  }
  return { adoptRunningJob, persistActiveJobs, rememberJob, clearJob, restorePendingJob };
}
