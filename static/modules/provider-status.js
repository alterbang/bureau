export function createProviderStatus({ document, window, fetch, readApiResponse }) {
  // Each status belongs to its row in the provider list; a missing provider has none.
  const providerStatus = (provider) =>
    document.getElementById(`${provider}ProviderStatus`) || {};

  // Versioni e stato in sola lettura; i login si gestiscono sull'host.
  async function loadClaudeSettings() {
    const copilotSdkStatus = providerStatus("copilot");
    const claudeSdkStatus = providerStatus("claude");
    copilotSdkStatus.textContent = window.bureauI18n.t("settings.updates.loading.copilot");
    claudeSdkStatus.textContent = window.bureauI18n.t("settings.updates.loading.claude");
    try {
      const response = await fetch("/api/claude/settings", { cache: "no-store" });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) {
        throw new Error(data.error || window.bureauI18n.t("settings.sdk.statusUnavailable"));
      }
      copilotSdkStatus.textContent = data.copilot_available
        ? window.bureauI18n.t("settings.sdk.copilotReady")
        : window.bureauI18n.t("settings.sdk.copilotUnavailable", {
          error: data.copilot_error,
        });
      if (data.sdk_available) {
        const auth = data.api_key_override
          ? window.bureauI18n.t("settings.sdk.apiKeyConfigured")
          : data.auth_method
            ? window.bureauI18n.t("settings.sdk.login", { method: data.auth_method })
            : window.bureauI18n.t("settings.sdk.claudeCodeLogin");
        claudeSdkStatus.textContent = window.bureauI18n.t("settings.sdk.claudeReady", {
          auth,
        });
      } else {
        claudeSdkStatus.textContent = window.bureauI18n.t(
          "settings.sdk.claudeUnavailable", { error: data.sdk_error },
        );
      }
      if (data.error && data.sdk_available) {
        claudeSdkStatus.textContent += window.bureauI18n.t(
          "settings.sdk.accessError", { error: data.error },
        );
      }
    } catch (error) {
      copilotSdkStatus.textContent = error.message;
      claudeSdkStatus.textContent = error.message;
    }
  }

async function loadCodexSettings() {
  const status = providerStatus("codex");
  status.textContent = window.bureauI18n.t("settings.updates.loading.codex");
  try {
    const response = await fetch("/api/codex/settings", { cache: "no-store" });
    if (response.status === 401) {
      window.location.href = "/login.html";
      return;
    }
    const data = await readApiResponse(response);
    if (!response.ok) {
      throw new Error(data.error || window.bureauI18n.t("settings.codex.statusUnavailable"));
    }
    status.textContent = data.available
      ? window.bureauI18n.t("settings.codex.ready", { auth: data.auth_method })
      : window.bureauI18n.t("settings.codex.unavailable", { error: data.error });
  } catch (error) {
    status.textContent = error.message;
  }
}

  const versionsTableBody = document.getElementById("versionsTableBody");

  async function loadVersions() {
    versionsTableBody.replaceChildren();
    try {
      const response = await fetch("/api/versions", { cache: "no-store" });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) throw new Error(data.error || window.bureauI18n.t(
        "versions.unavailable",
      ));
      const labels = {
        copilot: "Copilot CLI",
        claude: "Claude Code",
        codex: "Codex CLI",
        agy: "Antigravity CLI",
        "microsoft-copilot-sdk": "Copilot SDK",
        "claude-agent-sdk": "Claude Agent SDK",
      };
      const statusLabels = {
        uguale: window.bureauI18n.t("versions.status.verified"),
        piu_nuova: window.bureauI18n.t("versions.status.newer"),
        piu_vecchia: window.bureauI18n.t("versions.status.older"),
        diversa: window.bureauI18n.t("versions.status.different"),
        assente: window.bureauI18n.t("versions.status.absent"),
        non_registrata: window.bureauI18n.t("versions.status.notRegistered"),
        errore: window.bureauI18n.t("versions.status.error"),
        disattivato: window.bureauI18n.t("versions.status.disabled"),
      };
      const statusStyles = {
        uguale: "is-ok",
        piu_nuova: "is-warning",
        piu_vecchia: "is-warning",
        diversa: "is-warning",
        non_registrata: "is-warning",
        errore: "is-error",
      };
      for (const [name, component] of Object.entries(data.components)) {
        const row = document.createElement("tr");
        const installed = component.installed ?? (
          component.status === "assente"
            ? window.bureauI18n.t("versions.component.notInstalled")
            : window.bureauI18n.t("versions.component.notDetected")
        );
        const verified = component.verified
          ?? window.bureauI18n.t("versions.component.notRegistered");
        const status = component.status === "errore"
          ? window.bureauI18n.t("versions.component.error", {
            error: component.error || window.bureauI18n.t("versions.status.unavailable"),
          })
          : statusLabels[component.status]
            || window.bureauI18n.t("versions.status.unknown");
        for (const [value, className] of [
          [labels[name] || name, ""],
          [installed, component.installed ? "component-version" : ""],
          [verified, component.verified ? "component-version" : ""],
          [status, `settings-state ${statusStyles[component.status] || ""}`],
        ]) {
          const cell = document.createElement("td");
          cell.className = className;
          cell.textContent = value;
          row.append(cell);
        }
        versionsTableBody.append(row);
      }
      if (!Object.hasOwn(data, "database_schema")) {
        throw new Error(window.bureauI18n.t("settings.database.versionUnavailable"));
      }
    } catch (error) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 4;
      cell.textContent = error.message;
      row.append(cell);
      versionsTableBody.append(row);
    }
  }
  return { loadClaudeSettings, loadCodexSettings, loadVersions };
}
