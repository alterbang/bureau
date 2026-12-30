export function initializeLanguageSettings(document, i18n) {
  const choices = document.getElementById("instanceLanguageChoices");
  const status = document.getElementById("instanceLanguageStatus");
  const buttons = i18n.available.map((language) => {
    const button = document.createElement("button");
    button.type = "button";
    button.lang = language;
    button.textContent = new Intl.DisplayNames([language], { type: "language" }).of(language);
    button.addEventListener("click", () => change(language));
    return button;
  });
  choices.append(...buttons);

  function select(language, disabled = false) {
    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(button.lang === language));
      button.disabled = disabled;
    }
  }

  async function change(language) {
    if (language === i18n.language) return;
    select(language, true);
    status.textContent = "";
    try {
      await i18n.change(language);
    } catch (error) {
      status.textContent = `${i18n.t("app.language.error")} ${error.message}`;
      select(i18n.language);
    }
  }
  select(i18n.language);
}
