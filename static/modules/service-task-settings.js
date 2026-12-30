export function createServiceTaskSettings({
  document, window, fetch, readApiResponse, Option, onSummary = () => {},
}) {
  const serviceTaskSettingsContainer = document.getElementById("serviceTaskSettings");
  const serviceTaskSettings = [];

  function summarize(select) {
    onSummary(select.value
      ? window.bureauI18n.t("settings.tasks.summary", {
        provider: [...select.options].find((option) => option.value === select.value).textContent,
      })
      : window.bureauI18n.t("settings.tasks.noProviderOption"));
  }
  async function loadAutonameSettings() {
    try {
      const response = await fetch("/api/autoname/settings", { cache: "no-store" });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
      serviceTaskSettings.length = 0;
      serviceTaskSettingsContainer.replaceChildren();
      const taskData = data.service;
      if (!taskData || typeof taskData.label !== "string"
          || !Array.isArray(taskData.providers)) {
        throw new Error(window.bureauI18n.t("settings.tasks.invalid"));
      }
      const label = document.createElement("label");
      label.className = "settings-row";
      label.textContent = taskData.label;
      const select = document.createElement("select");
      select.setAttribute("aria-label", taskData.label);
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.setAttribute("aria-live", "polite");
      status.className = "settings-status";
      status.hidden = true;
      label.appendChild(select);
      serviceTaskSettingsContainer.append(label, status);
      const setting = { select, status };
      serviceTaskSettings.push(setting);
      select.addEventListener("change", () => saveServiceTaskSetting(setting));
      select.replaceChildren(new Option(
        window.bureauI18n.t("settings.tasks.noProviderOption"), "",
      ));
      for (const provider of taskData.providers) {
        select.add(new Option(provider.label, provider.id));
      }
      if (taskData.provider && !taskData.providers.some(
        (provider) => provider.id === taskData.provider,
      )) {
        select.add(new Option(
          window.bureauI18n.t("settings.tasks.providerUnavailable", {
            provider: taskData.provider,
          }), taskData.provider, false, true,
        ));
      }
      select.value = taskData.provider || "";
      summarize(select);
      if (!Array.isArray(taskData.languages)
          || (taskData.language !== null && !taskData.languages.includes(taskData.language))) {
        throw new Error(window.bureauI18n.t("settings.tasks.invalid"));
      }
      const languageLabel = document.createElement("label");
      languageLabel.className = "settings-row";
      languageLabel.textContent = window.bureauI18n.t("settings.tasks.language");
      const languageSelect = document.createElement("select");
      languageSelect.setAttribute("aria-label", languageLabel.textContent);
      languageSelect.add(new Option(window.bureauI18n.t("settings.tasks.languageDefault"), ""));
      const languageNames = new Intl.DisplayNames(
        [window.bureauI18n.language || "en"], { type: "language" },
      );
      for (const language of taskData.languages) {
        languageSelect.add(new Option(languageNames.of(language), language));
      }
      languageSelect.value = taskData.language || "";
      languageLabel.appendChild(languageSelect);
      serviceTaskSettingsContainer.append(languageLabel);
      languageSelect.addEventListener("change", () => saveServiceTaskSetting({
        select: languageSelect, status, language: true,
      }));
      return setting;
    } catch (error) {
      serviceTaskSettingsContainer.replaceChildren();
      const status = document.createElement("p");
      status.setAttribute("role", "status");
      status.setAttribute("aria-live", "polite");
      status.className = "settings-error";
      status.textContent = error.message;
      serviceTaskSettingsContainer.appendChild(status);
    }
  }

  async function saveServiceTaskSetting(setting) {
    setting.select.disabled = true;
    setting.status.hidden = false;
    setting.status.textContent = window.bureauI18n.t("settings.status.saving");
    try {
      const response = await fetch("/api/autoname/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
        body: JSON.stringify(setting.language
          ? { task: "service_language", language: setting.select.value || null }
          : { task: "service", provider: setting.select.value || null }),
      });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
      setting.status.textContent = "";
      setting.status.hidden = true;
      if (!setting.language) summarize(setting.select);
    } catch (error) {
      const restored = await loadAutonameSettings();
      if (restored) {
        restored.status.textContent = error.message;
        restored.status.hidden = false;
      } else {
        const status = document.createElement("p");
        status.setAttribute("role", "status");
        status.setAttribute("aria-live", "polite");
        status.className = "settings-error";
        status.textContent = error.message;
        serviceTaskSettingsContainer.appendChild(status);
      }
    } finally {
      setting.select.disabled = false;
    }
  }

  return { loadAutonameSettings };
}
