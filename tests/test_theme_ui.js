const assert = require("node:assert/strict");

(async () => {
  const { createThemeSettings } = await import("../static/modules/theme-settings.js");
  class Element {
    constructor() { this.children = []; this.dataset = {}; this.style = {}; this.listeners = {}; }
    append(...items) { this.children.push(...items); }
    setAttribute(name, value) { this[name] = value; }
    addEventListener(type, handler) { this.listeners[type] = handler; }
  }
  const choices = new Element();
  const watermarkToggle = new Element();
  const watermarkOpacity = new Element();
  const watermarkOpacityValue = new Element();
  const properties = {};
  const document = {
    documentElement: { dataset: {}, style: { setProperty: (key, value) => { properties[key] = value; } } },
    getElementById: (id) => id === "colorThemeChoices" ? choices
      : id === "themeHideWatermark" ? watermarkToggle
        : id === "themeWatermarkOpacity" ? watermarkOpacity
          : id === "themeWatermarkOpacityValue" ? watermarkOpacityValue : null,
    querySelectorAll: () => choices.children,
    createElement: () => new Element(),
  };
  const saves = [];
  const { renderColorThemes, loadThemeSettings } = createThemeSettings({
    document, window: { bureauI18n: { t: (key) => key } },
    fetch: async (_url, options) => {
      if (options.method === "PUT") { saves.push(JSON.parse(options.body)); return { ok: true }; }
      return { ok: true, json: async () => ({
        theme: {
          color_theme: "paper", glass_blur: 12, hide_watermark: true,
          watermark_opacity: 7,
        },
      }) };
    },
    showNotice: (message) => { throw new Error(message); },
  });
  renderColorThemes();
  await loadThemeSettings();
  assert.equal(document.documentElement.dataset.light, "true");
  assert.equal(document.documentElement.dataset.watermarkHidden, "true");
  assert.equal(watermarkToggle.checked, true);
  assert.equal(watermarkOpacity.value, "7");
  assert.equal(watermarkOpacityValue.textContent, "7%");
  assert.equal(properties["--watermark-opacity"], "0.07");
  assert.equal(properties["--glass-blur"], "12px");
  const emerald = choices.children.find((choice) => choice.dataset.colorTheme === "emerald");
  emerald.listeners.click();
  assert.equal(document.documentElement.dataset.light, "false");
  assert.equal(saves[0].color_theme, "emerald");
  watermarkToggle.checked = false;
  watermarkToggle.listeners.change();
  assert.equal(document.documentElement.dataset.watermarkHidden, "false");
  assert.equal(saves[1].hide_watermark, false);
  watermarkOpacity.value = "8";
  watermarkOpacity.listeners.input();
  watermarkOpacity.listeners.change();
  assert.equal(properties["--watermark-opacity"], "0.08");
  assert.equal(watermarkOpacityValue.textContent, "8%");
  assert.equal(saves[2].watermark_opacity, 8);
  console.log("Temi: caricamento e salvataggio della selezione");
})().catch((error) => { console.error(error); process.exitCode = 1; });
