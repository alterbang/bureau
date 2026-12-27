export function createClaudeToggleSetting({ window, jsonRequest, toggle, status, url }) {
  async function request(method, body) {
    toggle.disabled = true;
    try {
      const data = await jsonRequest(url, method, body);
      toggle.checked = data.enabled;
      status.textContent = "";
      toggle.disabled = false;
    } catch (error) {
      if (body) {
        toggle.checked = !body.enabled;
        toggle.disabled = false;
      }
      status.textContent = window.bureauI18n.t("settings.claudeToggle.error", { error: error.message });
    }
  }

  toggle.addEventListener("change", () => request("PUT", { enabled: toggle.checked }));
  return { load: () => request("GET") };
}
