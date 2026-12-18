(() => {
  const script = document.currentScript;
  const entry = script?.dataset.entry;

  function loadEntry() {
    if (!entry) return;
    const application = document.createElement("script");
    application.type = "module";
    application.src = entry;
    application.onerror = () => {
      fail(new Error(`Unable to load ${entry}`));
    };
    document.body.append(application);
  }

  function fail(error) {
    console.error("Unable to load Bureau language catalog:", error);
    document.body.style.visibility = "visible";
    const notice = document.createElement("p");
    notice.setAttribute("role", "alert");
    notice.textContent = `Unable to load the language catalog: ${error.message}`;
    document.body.prepend(notice);
  }

  function translate(catalog, language, key, parameters = {}) {
    if (!Object.hasOwn(catalog, key)) {
      throw new Error(`Missing translation key: ${key}`);
    }
    let value = catalog[key];
    if (value && typeof value === "object") {
      const count = parameters.count;
      if (typeof count !== "number" || !Number.isFinite(count)) {
        throw new Error(`Plural translation requires a numeric count: ${key}`);
      }
      const category = new Intl.PluralRules(language).select(count);
      value = value[category] ?? value.other;
    }
    if (typeof value !== "string") {
      throw new Error(`Invalid translation value: ${key}`);
    }
    const names = [...value.matchAll(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g)]
      .map((match) => match[1]);
    const expected = [...new Set(names)].sort();
    const provided = Object.keys(parameters).sort();
    if (expected.join("\0") !== provided.join("\0")) {
      throw new Error(`Translation parameters do not match: ${key}`);
    }
    return value.replace(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g, (_match, name) =>
      String(parameters[name]));
  }

  function applyTranslations() {
    document.documentElement.lang = window.bureauI18n.language;
    for (const element of document.querySelectorAll("[data-i18n]")) {
      const parameters = {};
      if (element.dataset.i18nHostname !== undefined) {
        parameters.hostname = element.dataset.i18nHostname;
      }
      if (element.dataset.i18nUnit !== undefined) {
        parameters.unit = element.dataset.i18nUnit;
      }
      element.textContent = window.bureauI18n.t(element.dataset.i18n, parameters);
    }
    for (const element of document.querySelectorAll("[data-i18n-attr]")) {
      for (const setting of element.dataset.i18nAttr.split(";")) {
        const [attribute, key] = setting.split("=", 2).map((part) => part.trim());
        if (attribute && key) element.setAttribute(attribute, window.bureauI18n.t(key));
      }
    }
    document.body.style.visibility = "visible";
  }

  fetch("/api/locales", { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then((data) => {
      if (typeof data.language !== "string" || !Array.isArray(data.available)
          || !data.available.includes(data.language) || !data.messages
          || typeof data.messages !== "object" || Array.isArray(data.messages)) {
        throw new Error("Invalid language catalog response");
      }
      let catalog = data.messages;
      window.bureauI18n = {
        language: data.language,
        available: data.available,
        t(key, parameters) {
          return translate(catalog, this.language, key, parameters);
        },
        apply() {
          applyTranslations();
        },
        async change(language) {
          const response = await fetch("/api/language", {
            method: "PUT",
            headers: {
              "Content-Type": "application/json",
              "X-Bureau-Request": "1",
            },
            body: JSON.stringify({ language }),
          });
          if (!response.ok) {
            const result = await response.json().catch(() => ({}));
            throw new Error(result.error || `HTTP ${response.status}`);
          }
          const refreshed = await fetch("/api/locales", { cache: "no-store" });
          if (!refreshed.ok) throw new Error(`HTTP ${refreshed.status}`);
          const updated = await refreshed.json();
          catalog = updated.messages;
          this.language = updated.language;
          this.available = updated.available;
          this.apply();
          window.location.reload();
        },
      };
      window.bureauI18n.locale = data.language;
      window.bureauI18n.apply();
      loadEntry();
    })
    .catch(fail);
})();
