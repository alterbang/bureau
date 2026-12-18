export function createGithubSettings({ document, window, jsonRequest }) {
  const githubSettingsForm = document.getElementById("githubSettingsForm");
  const githubDefaultUser = document.getElementById("githubDefaultUser");
  const githubSettingsSave = document.getElementById("githubSettingsSave");
  const githubSettingsStatus = document.getElementById("githubSettingsStatus");

  async function loadGithubSettings() {
    githubDefaultUser.disabled = true;
    githubSettingsSave.disabled = true;
    try {
      const data = await jsonRequest("/api/github/settings", "GET");
      if (typeof data.default_user !== "string") {
        throw new Error(window.bureauI18n.t("settings.github.invalid"));
      }
      githubDefaultUser.value = data.default_user;
      githubSettingsStatus.textContent = window.bureauI18n.t("settings.status.active");
      githubDefaultUser.disabled = false;
      githubSettingsSave.disabled = false;
    } catch (error) {
      githubSettingsStatus.textContent = error.message;
    }
  }

  githubSettingsForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    githubDefaultUser.disabled = true;
    githubSettingsSave.disabled = true;
    githubSettingsStatus.textContent = window.bureauI18n.t("settings.status.saving");
    try {
      const data = await jsonRequest("/api/github/settings", "PUT", {
        default_user: githubDefaultUser.value,
      });
      githubDefaultUser.value = data.default_user;
      githubSettingsStatus.textContent = window.bureauI18n.t("settings.status.saved");
    } catch (error) {
      githubSettingsStatus.textContent = error.message;
    } finally {
      githubDefaultUser.disabled = false;
      githubSettingsSave.disabled = false;
    }
  });
  return { loadGithubSettings };
}
