const assert = require("node:assert/strict");

(async () => {
  const { createThemeSettings } = await import("../static/modules/theme-settings.js");
  class Element {
    constructor() {
      this.children = []; this.dataset = {}; this.listeners = {};
      this.style = { setProperty: (name, value) => { this.style[name] = value; } };
    }
    append(...items) { this.children.push(...items); }
    prepend(...items) { this.children.unshift(...items); }
    setAttribute(name, value) { this[name] = value; }
    addEventListener(type, handler) { this.listeners[type] = handler; }
  }
  const choices = new Element();
  const backgrounds = new Element();
  const animations = Object.assign(new Element(), {
    elements: ["off", "soft", "vivid", "cinema"].map((value) => ({ value, checked: false })),
  });
  const watermarkToggle = new Element();
  const watermarkOpacity = new Element();
  const watermarkOpacityValue = new Element();
  const properties = {};
  const document = {
    documentElement: { dataset: {}, style: { setProperty: (key, value) => { properties[key] = value; } } },
    getElementById: (id) => ({
      colorThemeChoices: choices, themeBackgroundChoices: backgrounds,
      themeShowWatermark: watermarkToggle, themeWatermarkOpacity: watermarkOpacity,
      themeWatermarkOpacityValue: watermarkOpacityValue, themeAnimationChoices: animations,
    })[id] || null,
    querySelector: () => null,
    querySelectorAll: (selector) => selector.includes("data-background")
      ? backgrounds.children : choices.children,
    createElement: () => new Element(),
  };
  const saves = [];
  let summary = "";
  const { renderColorThemes, loadThemeSettings } = createThemeSettings({
    document, window: { bureauI18n: { t: (key) => key } },
    fetch: async (_url, options) => {
      if (options.method === "PUT") { saves.push(JSON.parse(options.body)); return { ok: true }; }
      return { ok: true, json: async () => ({
        theme: {
          color_theme: "paper", glass_blur: 12, hide_watermark: true,
          watermark_opacity: 7, background_style: "nebula", animation_profile: "soft",
        },
      }) };
    },
    showNotice: (message) => { throw new Error(message); },
    onSummary: (text) => { summary = text; },
  });
  renderColorThemes();
  await loadThemeSettings();
  assert.equal(document.documentElement.dataset.light, "true");
  assert.equal(document.documentElement.dataset.watermarkHidden, "true");
  assert.equal(watermarkToggle.checked, false, "The switch shows the logo, the setting hides it");
  assert.equal(watermarkOpacity.value, "7");
  assert.equal(watermarkOpacityValue.textContent, "7%");
  assert.equal(properties["--watermark-opacity"], "0.07");
  assert.equal(properties["--glass-blur"], "12px");
  assert.equal(summary, "themes.colors.paper · themes.background.nebula");
  assert.deepEqual(animations.elements.map((option) => option.checked), [false, true, false, false]);
  const nebula = backgrounds.children.find((choice) => choice.dataset.background === "nebula");
  assert.equal(nebula["aria-pressed"], "true");
  assert.equal(backgrounds.children.filter((choice) => choice["aria-pressed"] === "true").length, 1);
  const emerald = choices.children.find((choice) => choice.dataset.colorTheme === "emerald");
  emerald.listeners.click();
  assert.equal(document.documentElement.dataset.light, "false");
  assert.equal(saves[0].color_theme, "emerald");
  watermarkToggle.checked = true;
  watermarkToggle.listeners.change();
  assert.equal(document.documentElement.dataset.watermarkHidden, "false");
  assert.equal(saves[1].hide_watermark, false);
  watermarkOpacity.value = "8";
  watermarkOpacity.listeners.input();
  watermarkOpacity.listeners.change();
  assert.equal(properties["--watermark-opacity"], "0.08");
  assert.equal(watermarkOpacityValue.textContent, "8%");
  assert.equal(saves[2].watermark_opacity, 8);
  animations.listeners.change({ target: { value: "cinema" } });
  assert.equal(document.documentElement.dataset.anim, "cinema");
  assert.equal(saves[3].animation_profile, "cinema");
  backgrounds.children.find((choice) => choice.dataset.background === "aurora").listeners.click();
  assert.equal(saves[4].background_style, "aurora");
  assert.match(summary, /aurora$/);
  console.log("Temi: caricamento e salvataggio della selezione");
})().catch((error) => { console.error(error); process.exitCode = 1; });
