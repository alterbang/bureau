export function createClaudeBrowserSettings({ document, window, jsonRequest }) {
  const toggle = document.getElementById("claudeBrowserToggle");
  const status = document.getElementById("claudeBrowserStatus");

  async function request(method, body) {
    toggle.disabled = true;
    try {
      const data = await jsonRequest("/api/claude/browser", method, body);
      toggle.checked = data.enabled;
      status.textContent = "";
      toggle.disabled = false;
    } catch (error) {
      if (body) {
        toggle.checked = !body.enabled;
        toggle.disabled = false;
      }
      status.textContent = window.bureauI18n.t("settings.claudeBrowser.error", { error: error.message });
    }
  }

  toggle.addEventListener("change", () => request("PUT", { enabled: toggle.checked }));
  return { loadClaudeBrowserSettings: () => request("GET") };
}
