export function initializeLanguageSettings(document, i18n) {
  const instanceLanguageSelect = document.getElementById("instanceLanguageSelect");
  const instanceLanguageStatus = document.getElementById("instanceLanguageStatus");
  for (const language of i18n.available) {
    const option = document.createElement("option");
    option.value = language;
    option.textContent = new Intl.DisplayNames([language], { type: "language" }).of(language);
    instanceLanguageSelect.append(option);
  }
  instanceLanguageSelect.value = i18n.language;
  instanceLanguageSelect.disabled = false;
  instanceLanguageSelect.addEventListener("change", async () => {
    instanceLanguageSelect.disabled = true;
    instanceLanguageStatus.textContent = "";
    try {
      await i18n.change(instanceLanguageSelect.value);
    } catch (error) {
      instanceLanguageStatus.textContent =
        `${i18n.t("app.language.error")} ${error.message}`;
      instanceLanguageSelect.value = i18n.language;
      instanceLanguageSelect.disabled = false;
    }
  });
}
