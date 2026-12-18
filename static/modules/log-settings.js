export function createLogSettings({ document, window, fetch, readApiResponse }) {
  const logLevel = document.getElementById("logLevel");
  const logLevelStatus = document.getElementById("logLevelStatus");

  async function loadLogSettings() {
    logLevel.disabled = true;
    try {
      const response = await fetch("/api/logging/settings", { cache: "no-store" });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
      if (!["error", "warning", "info"].includes(data.level)) {
        throw new Error(window.bureauI18n.t("settings.log.invalidLevel"));
      }
      logLevel.value = data.level;
      logLevelStatus.textContent = window.bureauI18n.t("settings.status.active");
      logLevel.disabled = false;
    } catch (error) {
      logLevelStatus.textContent = error.message;
    }
  }

  logLevel.addEventListener("change", async () => {
    logLevel.disabled = true;
    logLevelStatus.textContent = window.bureauI18n.t("settings.status.saving");
    try {
      const response = await fetch("/api/logging/settings", {
        method: "PUT", headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
        body: JSON.stringify({ level: logLevel.value }),
      });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
      logLevel.value = data.level;
      logLevelStatus.textContent = window.bureauI18n.t("settings.status.saved");
      logLevel.disabled = false;
    } catch (error) {
      const message = error.message;
      await loadLogSettings();
      logLevelStatus.textContent = message;
    }
  });
  return { loadLogSettings };
}
