export function initializeDirectlineSettings({
  document, window, fetch, readApiResponse,
}) {
const directlineForm = document.getElementById("directlineForm");
const directlineSecret = document.getElementById("directlineSecret");
const directlineStatus = document.getElementById("directlineStatus");
const saveDirectlineSecret = document.getElementById("saveDirectlineSecret");
const removeDirectlineSecret = document.getElementById("removeDirectlineSecret");

function showStatus(text, saved = false) {
  directlineStatus.textContent = text;
  directlineStatus.className = saved ? "settings-status settings-state is-ok" : "settings-status";
}

async function loadDirectlineSettings() {
  try {
    const response = await fetch("/api/directline/settings", { cache: "no-store" });
    if (response.status === 401) {
      window.location.href = "/login.html";
      return;
    }
    const data = await readApiResponse(response);
    if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
    showStatus(data.configured
      ? window.bureauI18n.t("settings.directline.saved")
      : window.bureauI18n.t("settings.directline.notConfigured"), data.configured);
    removeDirectlineSecret.hidden = !data.configured;
  } catch (error) {
    showStatus(error.message);
  }
}

directlineForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (window.location.protocol !== "https:") {
    showStatus(window.bureauI18n.t("settings.directline.httpsSave"));
    return;
  }
  saveDirectlineSecret.disabled = true;
  showStatus(window.bureauI18n.t("settings.status.saving"));
  try {
    const response = await fetch("/api/directline/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
      body: JSON.stringify({ secret: directlineSecret.value }),
    });
    if (response.status === 401) {
      window.location.href = "/login.html";
      return;
    }
    const data = await readApiResponse(response);
    if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
    directlineSecret.value = "";
    await loadDirectlineSettings();
  } catch (error) {
    showStatus(error.message);
  } finally {
    saveDirectlineSecret.disabled = false;
  }
});

removeDirectlineSecret.addEventListener("click", async () => {
  if (!await window.bureauDialog.confirm({
    message: window.bureauI18n.t("dialog.directline.remove"),
    confirmLabel: window.bureauI18n.t("settings.directline.remove"),
  })) return;
  if (window.location.protocol !== "https:") {
    showStatus(window.bureauI18n.t("settings.directline.httpsRemove"));
    return;
  }
  removeDirectlineSecret.disabled = true;
  try {
    const response = await fetch("/api/directline/settings", {
      method: "DELETE", headers: { "X-Bureau-Request": "1" },
    });
    if (response.status === 401) {
      window.location.href = "/login.html";
      return;
    }
    const data = await readApiResponse(response);
    if (!response.ok) throw new Error(data.error || window.bureauI18n.t("common.httpError", { status: response.status }));
    await loadDirectlineSettings();
  } catch (error) {
    showStatus(error.message);
  } finally {
    removeDirectlineSecret.disabled = false;
  }
});

loadDirectlineSettings();


}
