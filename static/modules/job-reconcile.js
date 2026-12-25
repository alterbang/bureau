export function pendingJobChatId(job, currentChatId, pendingChatId) {
  if (job.new_chat_pending && job.chat_id && !currentChatId && !pendingChatId) {
    return job.chat_id;
  }
  return pendingChatId;
}

export function createJobReconciler({
  jobReconciliations, jobFetch, window, showNotice, clearJob, applyIncomingJobState,
  getEventVersion,
}) {
  async function reconcileJob(job) {
    if (jobReconciliations.has(job.id)) return jobReconciliations.get(job.id);
    const reconciliation = (async () => {
      let retriedAbort = false;
      for (let attempt = 0; attempt < 5; attempt += 1) {
        let response;
        const eventVersion = getEventVersion(job);
        try {
          response = await jobFetch(job, `/api/chat/jobs/${job.id}`);
        } catch (error) {
          // A suspended page expires the request timeout: this read is safe to repeat.
          if (error.name === "AbortError" && !retriedAbort && attempt < 4) {
            retriedAbort = true;
            continue;
          }
          throw Object.assign(new Error(error.message, { cause: error }), { recoverable: true });
        }
        const { res, data } = response;
        if (res.status === 401) {
          window.location.href = "/login.html";
          throw new Error(window.bureauI18n.t("app.auth.unauthenticated"));
        }
        if (res.status === 404) {
          if (getEventVersion(job) !== eventVersion) return undefined;
          if (!job.accepted && attempt < 4) {
            showNotice(window.bureauI18n.t("job.request.connectionSuspended"));
            await new Promise((resolve) => setTimeout(resolve, 500));
            continue;
          }
          clearJob(job);
          throw Object.assign(new Error(window.bureauI18n.t("job.request.unconfirmed")), {
            unconfirmed: true,
          });
        }
        if (!res.ok) {
          throw Object.assign(new Error(data.error || window.bureauI18n.t(
            "job.response.unavailable", { status: res.status },
          )), { recoverable: true });
        }
        if (data.status !== "running" || getEventVersion(job) === eventVersion) {
          applyIncomingJobState(data);
        }
        return data;
      }
      return undefined;
    })();
    jobReconciliations.set(job.id, reconciliation);
    try {
      return await reconciliation;
    } finally {
      if (jobReconciliations.get(job.id) === reconciliation) {
        jobReconciliations.delete(job.id);
      }
    }
  }
  return reconcileJob;
}
