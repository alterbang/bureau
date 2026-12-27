export function initializeServiceRestart({
  document, window, fetch, readApiResponse, showNotice, getNotice, isBusy,
  setTimeout = globalThis.setTimeout, clearTimeout = globalThis.clearTimeout,
}) {
  const restartServiceBtn = document.getElementById("restartServiceBtn");
  let restarting = false;
  let failureNotice = "";
  restartServiceBtn.addEventListener("click", async () => {
    if (isBusy()) {
      showNotice(window.bureauI18n.t("notice.jobs.wait.restart"));
      return;
    }
    if (!await window.bureauDialog.confirm({
      message: window.bureauI18n.t("dialog.service.restart"),
      confirmLabel: window.bureauI18n.t("settings.restart.button"),
    })) return;
    restartServiceBtn.disabled = true;
    restarting = true;
    failureNotice = "";
    showNotice(window.bureauI18n.t("service.restart.waiting"), false, true);
    let oldInstance;
    try {
      const response = await fetch("/api/service", { cache: "no-store" });
      if (response.status === 401) { window.location.href = "/login.html"; return; }
      const status = await readApiResponse(response);
      if (!response.ok || !status.instance_id) {
        throw new Error(status.error || window.bureauI18n.t("service.status.unavailable"));
      }
      oldInstance = status.instance_id;
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 10000);
      try {
        const res = await fetch("/api/service/restart", {
          method: "POST", headers: { "X-Bureau-Request": "1" },
          signal: controller.signal,
        });
        if (res.status === 401) { window.location.href = "/login.html"; return; }
        const data = await readApiResponse(res);
        if (!res.ok) throw Object.assign(new Error(data.error || window.bureauI18n.t("service.restart.failed")), { rejected: true });
      } catch (err) {
        if (err.rejected) throw err;
        // A lost response does not confirm the restart: verify the new instance.
      } finally {
        clearTimeout(timeout);
      }
      // Browsers suspend background pages: count each attempt for at most its
      // own duration, so returning to the page resumes the checks.
      let waited = 0;
      while (waited < 60000) {
        const started = Date.now();
        await new Promise((resolve) => setTimeout(resolve, 1500));
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 3000);
        try {
          const res = await fetch("/api/service", { cache: "no-store", signal: controller.signal });
          if (res.status === 401) { window.location.href = "/login.html"; return; }
          const data = await readApiResponse(res);
          if (res.ok && data.instance_id && data.instance_id !== oldInstance) {
            window.location.reload();
            return;
          }
        } catch (_error) {
          // The service may be unreachable during the restart.
        } finally {
          clearTimeout(timeout);
        }
        waited += Math.min(Date.now() - started, 4500);
      }
      throw new Error(window.bureauI18n.t("service.restart.notConfirmed"));
    } catch (err) {
      restarting = false;
      failureNotice = err.message;
      showNotice(failureNotice);
    } finally {
      restartServiceBtn.disabled = false;
    }
  });
  // Connection errors are expected while waiting and must not replace the
  // restart outcome. The state stays set through navigation on success.
  return {
    isServiceRestarting: () => restarting
      || (!!failureNotice && getNotice() === failureNotice),
  };
}
