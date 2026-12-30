export function createServiceUpdates({ document, window, fetch, readApiResponse, showUpdates, showNotice, settingsBtn, isBusy, onSummary = () => {}, Date = globalThis.Date, setTimeout = globalThis.setTimeout, clearTimeout = globalThis.clearTimeout }) {
  const serviceUpdateIndicator = document.getElementById("serviceUpdateIndicator");
  const checkServiceUpdateBtn = document.getElementById("checkServiceUpdateBtn");
  const applyServiceUpdateBtn = document.getElementById("applyServiceUpdateBtn");
  const serviceUpdateVersion = document.getElementById("serviceUpdateVersion");
  const serviceUpdateStatus = document.getElementById("serviceUpdateStatus");
  const serviceUpdateNotes = document.getElementById("serviceUpdateNotes");
  const serviceUpdateSteps = document.getElementById("serviceUpdateSteps");
  const UPDATE_PHASES = ["checking", "pulling", "dependencies", "restarting"];
  let serviceUpdateInfo = null;
  let serviceUpdatePending = false;
  let serviceUpdateWatching = false;

  async function serviceUpdateRequest(url, options = {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), options.method === "POST"
      ? 10000 : url === "/api/service" ? 3000 : 90000);
    try {
      const response = await fetch(url, {
        cache: "no-store",
        ...options,
        headers: { ...options.headers, "X-Bureau-Request": "1" },
        signal: controller.signal,
      });
      if (response.status === 401) {
        window.location.href = "/login.html";
        throw Object.assign(new Error(window.bureauI18n.t("app.auth.expired")), {
          rejected: true,
        });
      }
      const data = await readApiResponse(response);
      if (!response.ok) {
        throw Object.assign(new Error(data.error || window.bureauI18n.t(
          "error.http", { status: response.status },
        )),
          { rejected: true, data });
      }
      return data;
    } finally {
      clearTimeout(timeout);
    }
  }

  function renderServiceUpdate(data) {
    serviceUpdateInfo = data;
    serviceUpdateIndicator.hidden = !data.available;
    document.getElementById("settingsUpdateDot").hidden = !data.available;
    const revision = data.head?.slice(0, 8)
      || data.revision?.slice(0, 8)
      || window.bureauI18n.t("service.revisionUnavailable");
    const installedVersion = data.installed_version
      || window.bureauI18n.t("service.versionUnknown");
    const branch = data.branch || window.bureauI18n.t("service.detachedHead");
    document.getElementById("serviceVersionInstalled").textContent = installedVersion;
    document.getElementById("serviceVersionNext").hidden = !data.available;
    document.getElementById("serviceVersionAvailable").textContent = data.version || "";
    onSummary(data.available
      ? window.bureauI18n.t("service.summary.available", { version: data.version })
      : window.bureauI18n.t("service.summary.installed", { version: installedVersion }));
    serviceUpdateVersion.textContent = window.bureauI18n.t("service.revision", { revision });
    serviceUpdateVersion.textContent += ` · ${window.bureauI18n.t(
      "service.branch", { branch },
    )}`;
    if (data.head && data.revision && data.head !== data.revision) {
      serviceUpdateVersion.textContent += ` · ${window.bureauI18n.t(
        "service.runningRevision", { revision: data.revision.slice(0, 8) },
      )}`;
    }
    if (data.checked_at) {
      serviceUpdateVersion.textContent += ` · ${window.bureauI18n.t(
        "service.checked", {
          date: new Date(data.checked_at * 1000).toLocaleString(window.bureauI18n.language),
        },
      )}`;
    }
    serviceUpdateNotes.textContent = data.notes || "";
    document.getElementById("serviceUpdateNotesDetails").hidden = !data.notes;
    document.getElementById("serviceUpdateNotesTitle").textContent = window.bureauI18n.t(
      "service.releaseNotes", { version: data.version || "" },
    );
    const active = !["idle", "failed"].includes(data.phase);
    serviceUpdateSteps.hidden = !active;
    serviceUpdateSteps.dataset.step = String(UPDATE_PHASES.indexOf(data.phase) + 1);
    applyServiceUpdateBtn.hidden = !data.available;
    applyServiceUpdateBtn.disabled = serviceUpdatePending || serviceUpdateWatching
      || active || data.phase === "failed" || !data.available || !!data.blocked;
    const statusKey = data.state === "no_release" ? "service.updates.noRelease"
      : data.available ? "service.updates.available"
        : data.state === "up_to_date" && data.version !== data.installed_version
          ? "service.updates.ahead" : "service.updates.none";
    serviceUpdateStatus.textContent = data.error || (active ? data.message
      : [window.bureauI18n.t(statusKey), data.blocked].filter(Boolean).join(" "));
  }

  async function loadServiceUpdate(refresh = false) {
    if (serviceUpdatePending || serviceUpdateWatching) return;
    serviceUpdatePending = true;
    checkServiceUpdateBtn.disabled = applyServiceUpdateBtn.disabled = true;
    serviceUpdateStatus.textContent = window.bureauI18n.t("service.updates.checking");
    try {
      const data = await serviceUpdateRequest(`/api/service/update${refresh ? "?refresh=1" : ""}`);
      serviceUpdatePending = false;
      renderServiceUpdate(data);
      if (!["idle", "failed"].includes(data.phase)) {
        await watchServiceUpdate(data.instance_id, data.target);
      }
    } catch (error) {
      if (error.data?.phase === "failed") {
        renderServiceUpdate(error.data);
        return;
      }
      if (error.data) renderServiceUpdate(error.data);
      serviceUpdateInfo = null;
      serviceUpdateIndicator.hidden = true;
      applyServiceUpdateBtn.disabled = true;
      document.getElementById("settingsUpdateDot").hidden = true;
      serviceUpdateStatus.textContent = window.bureauI18n.t(
        "service.updates.checkFailed", { error: error.message },
      );
    } finally {
      serviceUpdatePending = false;
      checkServiceUpdateBtn.disabled = false;
    }
  }

  async function watchServiceUpdate(oldInstance, target, accepted = true) {
    serviceUpdateWatching = true;
    checkServiceUpdateBtn.disabled = applyServiceUpdateBtn.disabled = true;
    const deadline = Date.now() + 20 * 60 * 1000;
    let lastError = "";
    try {
      while (Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        let service;
        try {
          service = await serviceUpdateRequest("/api/service");
        } catch (error) {
          if (error.rejected) throw error;
          lastError = error.message;
          serviceUpdateStatus.textContent = window.bureauI18n.t(
            "service.update.unreachable", { error: lastError },
          );
          continue;
        }
        if (service.instance_id !== oldInstance) {
          if (service.revision !== target) {
            throw new Error(window.bureauI18n.t(
              "service.update.wrongRevision",
            ));
          }
          window.location.reload();
          return;
        }
        let data;
        try {
          data = await serviceUpdateRequest("/api/service/update");
        } catch (error) {
          if (error.data?.phase === "failed") {
            renderServiceUpdate(error.data);
            throw error;
          }
          if (error.rejected) throw error;
          lastError = error.message;
          serviceUpdateStatus.textContent = window.bureauI18n.t(
            "service.update.statusUnavailable", { error: lastError },
          );
          continue;
        }
        renderServiceUpdate(data);
        if (data.phase === "failed") throw new Error(data.error);
        if (data.phase === "idle") {
          throw new Error(window.bureauI18n.t(
            accepted ? "service.update.notConfirmed" : "service.update.notAccepted",
          ));
        }
      }
      throw new Error(window.bureauI18n.t(
        lastError ? "service.update.deadlineWithError" : "service.update.deadline",
        lastError ? { error: lastError } : {},
      ));
    } finally {
      serviceUpdateWatching = false;
      checkServiceUpdateBtn.disabled = false;
    }
  }

  serviceUpdateIndicator.addEventListener("click", () => {
    showUpdates();
    loadServiceUpdate();
  });
  settingsBtn.addEventListener("click", () => loadServiceUpdate());
  checkServiceUpdateBtn.addEventListener("click", () => loadServiceUpdate(true));
  applyServiceUpdateBtn.addEventListener("click", async () => {
    if (serviceUpdatePending || serviceUpdateWatching || !serviceUpdateInfo?.available
        || serviceUpdateInfo.blocked || serviceUpdateInfo.phase !== "idle") return;
    if (isBusy()) {
      showNotice(window.bureauI18n.t("notice.jobs.wait.update"));
      return;
    }
    const expected = serviceUpdateInfo;
    const branch = expected.branch || window.bureauI18n.t("service.detachedHead");
    serviceUpdatePending = true;
    const confirmed = await window.bureauDialog.confirm({
      message: window.bureauI18n.t("dialog.service.update", {
        from: expected.head.slice(0, 8),
        to: `${expected.version} (${expected.tag})`,
        branch,
      }),
      confirmLabel: window.bureauI18n.t("settings.updates.apply"),
    });
    if (!confirmed) {
      serviceUpdatePending = false;
      return;
    }
    checkServiceUpdateBtn.disabled = applyServiceUpdateBtn.disabled = true;
    serviceUpdateStatus.textContent = window.bureauI18n.t("service.update.requesting");
    let accepted = false;
    let oldInstance = expected.instance_id;
    try {
      try {
        const data = await serviceUpdateRequest("/api/service/update", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
          body: JSON.stringify({
            repository: expected.repository,
            branch: expected.branch,
            head: expected.head,
            release_id: expected.release_id,
            tag: expected.tag,
            version: expected.version,
            target: expected.target,
          }),
        });
        accepted = true;
        oldInstance = data.instance_id;
        renderServiceUpdate(data);
      } catch (error) {
        if (error.rejected) throw error;
        serviceUpdateStatus.textContent = window.bureauI18n.t(
          "service.update.checkingUnconfirmed",
        );
      }
      await watchServiceUpdate(oldInstance, expected.target, accepted);
    } catch (error) {
      serviceUpdateStatus.textContent = error.message;
    } finally {
      serviceUpdatePending = false;
      checkServiceUpdateBtn.disabled = false;
    }
  });
  return { loadServiceUpdate, renderServiceUpdate };
}
