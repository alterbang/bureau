export function createThemeSettings({
  document, window, fetch, showNotice, FileReader, onSummary = () => {},
}) {
const BACKGROUND_LABELS = {
  aurora: "themes.background.aurora", alpine: "themes.background.alpine",
  topo: "themes.background.topo", blueprint: "themes.background.blueprint",
  nebula: "themes.background.nebula", solid: "themes.background.solid",
  custom: "themes.background.custom",
};
const BACKGROUND_STYLES = Object.keys(BACKGROUND_LABELS);
const ANIMATION_PROFILES = ["off", "soft", "vivid", "cinema"];
const COLOR_THEMES = [
  { id: "obsidian", labelKey: "themes.colors.obsidian", light: false, colors: {
    "--bg": "#0b0e16", "--panel": "#141927", "--panel-glass": "rgba(20, 25, 39, 0.78)",
    "--bubble-user": "#3867e0", "--bubble-user-bg": "linear-gradient(135deg, #3867e0, #6652e8)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#181e2e",
    "--bubble-bot-glass": "rgba(24, 30, 46, 0.80)", "--text": "#eef2fb", "--muted": "#94a0bc",
    "--accent": "#5b8cff", "--accent-2": "#9b7bff", "--button-accent": "#5b8cff",
    "--accent-border": "#7ea4ff", "--border": "#2a334d", "--control-bg": "#20283e",
    "--control-hover": "#2b3552",
  } },
  { id: "emerald", labelKey: "themes.colors.emerald", light: false, colors: {
    "--bg": "#071514", "--panel": "#0d211f", "--panel-glass": "rgba(13, 33, 31, 0.78)",
    "--bubble-user": "#0f9b78", "--bubble-user-bg": "linear-gradient(135deg, #0f9b78, #19769f)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#0f2623",
    "--bubble-bot-glass": "rgba(15, 38, 35, 0.82)", "--text": "#e9fbf7", "--muted": "#8ab5ad",
    "--accent": "#20c997", "--accent-2": "#38bdf8", "--button-accent": "#20c997",
    "--accent-border": "#57dfba", "--border": "#1f4540", "--control-bg": "#15332f",
    "--control-hover": "#1d423d",
  } },
  { id: "amber", labelKey: "themes.colors.amber", light: false, colors: {
    "--bg": "#15100d", "--panel": "#211814", "--panel-glass": "rgba(33, 24, 20, 0.80)",
    "--bubble-user": "#c76a15", "--bubble-user-bg": "linear-gradient(135deg, #c76a15, #b83b2a)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#261c17",
    "--bubble-bot-glass": "rgba(38, 28, 23, 0.84)", "--text": "#fbf2ea", "--muted": "#b89f8d",
    "--accent": "#f59e0b", "--accent-2": "#ef4444", "--button-accent": "#d97706",
    "--accent-border": "#fbbf24", "--border": "#463329", "--control-bg": "#33251e",
    "--control-hover": "#423027",
  } },
  { id: "velvet", labelKey: "themes.colors.velvet", light: false, colors: {
    "--bg": "#130b1e", "--panel": "#1e122e", "--panel-glass": "rgba(30, 18, 46, 0.78)",
    "--bubble-user": "#b83280", "--bubble-user-bg": "linear-gradient(135deg, #b83280, #6d3fd1)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#221434",
    "--bubble-bot-glass": "rgba(34, 20, 52, 0.82)", "--text": "#f8eefc", "--muted": "#b59bc6",
    "--accent": "#e855a0", "--accent-2": "#8b5cf6", "--button-accent": "#d9468f",
    "--accent-border": "#f472b6", "--border": "#432864", "--control-bg": "#2f1c47",
    "--control-hover": "#3d255b",
  } },
  { id: "nord", labelKey: "themes.colors.nord", light: false, colors: {
    "--bg": "#18202c", "--panel": "#212b3a", "--panel-glass": "rgba(33, 43, 58, 0.80)",
    "--bubble-user": "#0284c7", "--bubble-user-bg": "linear-gradient(135deg, #0284c7, #4f46e5)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#242f40",
    "--bubble-bot-glass": "rgba(36, 47, 64, 0.84)", "--text": "#ecf3fa", "--muted": "#9cb0c9",
    "--accent": "#38bdf8", "--accent-2": "#818cf8", "--button-accent": "#0ea5e9",
    "--accent-border": "#7dd3fc", "--border": "#384961", "--control-bg": "#2c394d",
    "--control-hover": "#37475f",
  } },
  { id: "paper", labelKey: "themes.colors.paper", light: true, colors: {
    "--bg": "#f4efe6", "--panel": "#fffcf6", "--panel-glass": "rgba(255, 252, 246, 0.82)",
    "--bubble-user": "#b84d28", "--bubble-user-bg": "linear-gradient(135deg, #b84d28, #9b3b1e)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#efe7da",
    "--bubble-bot-glass": "rgba(255, 252, 247, 0.88)", "--text": "#241e18", "--muted": "#6f6356",
    "--accent": "#c25934", "--accent-2": "#d97706", "--button-accent": "#c25934",
    "--accent-border": "#b84d28", "--border": "#d8cbb8", "--control-bg": "#ece4d6",
    "--control-hover": "#e2d7c5",
  } },
  { id: "dayglass", labelKey: "themes.colors.dayglass", light: true, colors: {
    "--bg": "#e9f0fa", "--panel": "#ffffff", "--panel-glass": "rgba(255, 255, 255, 0.80)",
    "--bubble-user": "#2563eb", "--bubble-user-bg": "linear-gradient(135deg, #2563eb, #3b82f6)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#eef3fb",
    "--bubble-bot-glass": "rgba(255, 255, 255, 0.88)", "--text": "#162033", "--muted": "#556581",
    "--accent": "#2563eb", "--accent-2": "#06b6d4", "--button-accent": "#2563eb",
    "--accent-border": "#1d4ed8", "--border": "#cbd7ea", "--control-bg": "#e4ecf8",
    "--control-hover": "#d7e3f4",
  } },
  { id: "sage", labelKey: "themes.colors.sage", light: true, colors: {
    "--bg": "#e6eee8", "--panel": "#fafdfa", "--panel-glass": "rgba(250, 253, 250, 0.82)",
    "--bubble-user": "#276e52", "--bubble-user-bg": "linear-gradient(135deg, #276e52, #1f5e5b)",
    "--bubble-user-text": "#ffffff", "--bubble-bot": "#eaf2ec",
    "--bubble-bot-glass": "rgba(252, 255, 252, 0.88)", "--text": "#16261f", "--muted": "#51695e",
    "--accent": "#2b7a5b", "--accent-2": "#0d9488", "--button-accent": "#2b7a5b",
    "--accent-border": "#216147", "--border": "#c5d6cb", "--control-bg": "#deebe2",
    "--control-hover": "#d1e2d6",
  } },
];
const DEFAULT_COLOR_THEME = COLOR_THEMES[0];

const DEFAULT_THEME_SETTINGS = {
  color_theme: DEFAULT_COLOR_THEME.id,
  custom_accent: null,
  background_style: "aurora",
  custom_background: null,
  glass_blur: 18,
  bg_opacity: 68,
  animation_profile: "vivid",
  hide_watermark: false,
  watermark_opacity: 4,
};
const themeSettingsState = { ...DEFAULT_THEME_SETTINGS };
let themeSaveTimer = null;

async function persistThemeSettings(patch) {
  if (typeof fetch !== "function") return;
  try {
    const response = await fetch("/api/theme/settings", {
      method: "PUT",
      headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
      body: JSON.stringify(patch),
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error || `HTTP ${response.status}`);
    }
  } catch (error) {
    if (typeof showNotice === "function") {
      showNotice(window.bureauI18n.t("theme.saveError", {
        error: error.message,
      }));
    }
  }
}

function scheduleThemeSave(patch, delayMs = 0) {
  if (themeSaveTimer) {
    clearTimeout(themeSaveTimer);
    themeSaveTimer = null;
  }
  if (delayMs > 0) {
    themeSaveTimer = setTimeout(() => {
      themeSaveTimer = null;
      persistThemeSettings(patch);
    }, delayMs);
    return;
  }
  persistThemeSettings(patch);
}

function updateSummary() {
  const theme = COLOR_THEMES.find((item) => item.id === themeSettingsState.color_theme);
  onSummary([theme.labelKey, BACKGROUND_LABELS[themeSettingsState.background_style]]
    .map((key) => window.bureauI18n.t(key)).join(" · "));
}

function syncAccentReset() {
  const reset = document.getElementById("themeResetAccentBtn");
  if (reset) reset.hidden = !themeSettingsState.custom_accent;
}

function applyCustomAccentOverride(hexColor) {
  const valid = typeof hexColor === "string" && /^#[0-9a-f]{6}$/i.test(hexColor);
  const picker = document.getElementById("themeCustomAccent");
  if (!valid) return false;
  document.documentElement.style.setProperty("--accent", hexColor);
  document.documentElement.style.setProperty("--button-accent", hexColor);
  document.documentElement.style.setProperty("--accent-border", hexColor);
  document.documentElement.style.setProperty("--bubble-user", hexColor);
  document.documentElement.style.setProperty(
    "--bubble-user-bg",
    `linear-gradient(135deg, ${hexColor}, color-mix(in srgb, ${hexColor} 68%, #3b1d8f))`,
  );
  document.documentElement.style.setProperty("--bubble-user-text", "#ffffff");
  if (picker) picker.value = hexColor;
  return true;
}

function applyColorTheme(themeId, { keepCustomAccent = false, save = false } = {}) {
  const theme = COLOR_THEMES.find((item) => item.id === themeId) || DEFAULT_COLOR_THEME;
  for (const [property, value] of Object.entries(theme.colors)) {
    document.documentElement.style.setProperty(property, value);
  }
  document.documentElement.dataset.light = String(Boolean(theme.light));
  document.querySelectorAll("[data-color-theme]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.colorTheme === theme.id));
  });
  themeSettingsState.color_theme = theme.id;
  const picker = document.getElementById("themeCustomAccent");
  if (!keepCustomAccent) {
    themeSettingsState.custom_accent = null;
    if (picker) picker.value = theme.colors["--accent"];
  } else {
    if (!applyCustomAccentOverride(themeSettingsState.custom_accent) && picker) {
      picker.value = theme.colors["--accent"];
    }
  }
  syncAccentReset();
  updateSummary();
  if (save) {
    scheduleThemeSave({
      color_theme: themeSettingsState.color_theme,
      custom_accent: themeSettingsState.custom_accent,
    });
  }
}

function wallpaperMarkup(effective, suffix = "") {
  if (effective === "solid") return "";
  if (effective === "blueprint") {
    return '<div class="wallpaper-blob b1" style="opacity:.35"></div>'
      + '<div class="wallpaper-grid"></div>';
  }
  if (effective === "alpine") {
    return '<svg viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
      + '<defs><linearGradient id="bureauSky' + suffix + '" x1="0" y1="0" x2="0" y2="1">'
      + '<stop offset="0%" stop-color="#1c274c"/><stop offset="52%" stop-color="#513c6b"/>'
      + '<stop offset="100%" stop-color="#c96d63"/></linearGradient>'
      + '<linearGradient id="bureauMist' + suffix + '" x1="0" y1="0" x2="0" y2="1">'
      + '<stop offset="0%" stop-color="#ffbe98" stop-opacity=".35"/>'
      + '<stop offset="100%" stop-color="#0d1324" stop-opacity=".95"/></linearGradient></defs>'
      + '<rect width="1200" height="800" fill="url(#bureauSky' + suffix + ')"/>'
      + '<circle cx="860" cy="230" r="78" fill="#ffd8b5" opacity=".75"/>'
      + '<path d="M0 520 L210 340 L410 470 L660 270 L910 455 L1080 335 L1200 430 L1200 800 L0 800 Z" fill="#29274c" opacity=".85"/>'
      + '<path d="M0 590 L170 455 L390 560 L590 390 L830 545 L1030 420 L1200 535 L1200 800 L0 800 Z" fill="#191b34"/>'
      + '<path d="M0 655 L280 545 L520 640 L790 510 L1200 650 L1200 800 L0 800 Z" fill="url(#bureauMist' + suffix + ')"/>'
      + "</svg>";
  }
  if (effective === "topo") {
    return '<svg viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
      + '<g fill="none" stroke="currentColor" stroke-opacity=".22" stroke-width="1.5">'
      + '<path d="M-80 140 C 240 40, 440 280, 760 160 S 1120 40, 1280 190"/>'
      + '<path d="M-80 230 C 220 120, 470 360, 790 240 S 1100 130, 1280 280"/>'
      + '<path d="M-80 340 C 260 220, 480 470, 820 330 S 1110 240, 1280 380"/>'
      + '<path d="M-80 460 C 250 350, 520 580, 840 440 S 1120 360, 1280 500"/>'
      + '<path d="M-80 590 C 260 480, 550 690, 870 560 S 1130 480, 1280 630"/>'
      + '<ellipse cx="860" cy="270" rx="220" ry="110"/><ellipse cx="860" cy="270" rx="140" ry="66"/>'
      + '<ellipse cx="310" cy="540" rx="250" ry="120"/><ellipse cx="310" cy="540" rx="150" ry="70"/>'
      + '</g></svg><div class="wallpaper-blob b1" style="opacity:.28"></div>';
  }
  if (effective === "nebula") {
    return '<svg viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
      + '<defs><radialGradient id="bureauN1' + suffix + '" cx="30%" cy="35%" r="55%">'
      + '<stop offset="0%" stop-color="#6d4aff" stop-opacity=".65"/>'
      + '<stop offset="100%" stop-color="#090b14" stop-opacity="0"/></radialGradient>'
      + '<radialGradient id="bureauN2' + suffix + '" cx="76%" cy="62%" r="50%">'
      + '<stop offset="0%" stop-color="#18b2c7" stop-opacity=".55"/>'
      + '<stop offset="100%" stop-color="#090b14" stop-opacity="0"/></radialGradient></defs>'
      + '<rect width="1200" height="800" fill="#070913"/>'
      + '<rect width="1200" height="800" fill="url(#bureauN1' + suffix + ')"/>'
      + '<rect width="1200" height="800" fill="url(#bureauN2' + suffix + ')"/>'
      + '<g fill="#ffffff" opacity=".7">'
      + '<circle cx="140" cy="120" r="1.5"/><circle cx="320" cy="88" r="1.2"/>'
      + '<circle cx="540" cy="190" r="1.8"/><circle cx="780" cy="110" r="1.3"/>'
      + '<circle cx="1020" cy="164" r="2"/><circle cx="940" cy="390" r="1.2"/>'
      + '<circle cx="210" cy="430" r="1.6"/><circle cx="670" cy="520" r="1.4"/>'
      + '<circle cx="1090" cy="610" r="1.7"/><circle cx="430" cy="670" r="1.3"/>'
      + "</g></svg>";
  }
  return '<div class="wallpaper-blob b1"></div>'
    + '<div class="wallpaper-blob b2"></div>'
    + '<div class="wallpaper-blob b3"></div>'
    + '<div class="wallpaper-noise"></div>';
}

function renderWallpaper(styleId) {
  const layer = document.getElementById("wallpaperLayer");
  if (!layer) return;
  const customImage = themeSettingsState.custom_background;
  if (styleId === "custom" && customImage && /^data:image\//i.test(customImage)) {
    const img = document.createElement("img");
    img.src = customImage;
    img.alt = "";
    layer.replaceChildren(img);
    return;
  }
  layer.innerHTML = wallpaperMarkup(styleId);
}

function syncRange(id, value, unit) {
  const slider = document.getElementById(id);
  const label = document.getElementById(`${id}Value`);
  if (slider) {
    slider.value = String(value);
    slider.style.setProperty(
      "--filled", `${((value - slider.min) / (slider.max - slider.min)) * 100}%`,
    );
  }
  if (label) label.textContent = `${value}${unit}`;
}

function applyGlassBlur(value, { save = false, delayMs = 0 } = {}) {
  const numeric = Math.min(32, Math.max(0, Number.isFinite(Number(value)) ? Number(value) : 18));
  document.documentElement.style.setProperty("--glass-blur", `${numeric}px`);
  syncRange("themeGlassBlur", numeric, " px");
  themeSettingsState.glass_blur = numeric;
  if (save) scheduleThemeSave({ glass_blur: numeric }, delayMs);
}

function applyBackgroundOpacity(value, { save = false, delayMs = 0 } = {}) {
  const numeric = Math.min(100, Math.max(0, Number.isFinite(Number(value)) ? Number(value) : 68));
  document.documentElement.style.setProperty("--bg-opacity", String(numeric / 100));
  syncRange("themeBgOpacity", numeric, "%");
  themeSettingsState.bg_opacity = numeric;
  if (save) scheduleThemeSave({ bg_opacity: numeric }, delayMs);
}

function applyAnimationProfile(profile, { save = false } = {}) {
  const effective = ANIMATION_PROFILES.includes(profile) ? profile : "vivid";
  document.documentElement.dataset.anim = effective;
  for (const radio of document.getElementById("themeAnimationChoices")?.elements || []) {
    radio.checked = radio.value === effective;
  }
  themeSettingsState.animation_profile = effective;
  if (save) scheduleThemeSave({ animation_profile: effective });
}

function applyWatermarkVisibility(hidden, { save = false } = {}) {
  const effective = Boolean(hidden);
  document.documentElement.dataset.watermarkHidden = String(effective);
  const toggle = document.getElementById("themeShowWatermark");
  if (toggle) toggle.checked = !effective;
  themeSettingsState.hide_watermark = effective;
  if (save) scheduleThemeSave({ hide_watermark: effective });
}

function applyWatermarkOpacity(value, { save = false, delayMs = 0 } = {}) {
  const numeric = Math.min(10, Math.max(1, Number.isFinite(Number(value)) ? Number(value) : 4));
  document.documentElement.style.setProperty("--watermark-opacity", String(numeric / 100));
  syncRange("themeWatermarkOpacity", numeric, "%");
  themeSettingsState.watermark_opacity = numeric;
  if (save) scheduleThemeSave({ watermark_opacity: numeric }, delayMs);
}

function applyBackgroundStyle(styleId, customDataUrl = undefined, { save = false } = {}) {
  if (customDataUrl !== undefined) {
    themeSettingsState.custom_background = customDataUrl || null;
  }
  const hasCustom = Boolean(themeSettingsState.custom_background);
  let effective = BACKGROUND_STYLES.includes(styleId) ? styleId : "aurora";
  if (effective === "custom" && !hasCustom) effective = "aurora";
  const photo = document.getElementById("themeCustomBg");
  if (photo) {
    photo.hidden = !hasCustom;
    document.getElementById("themeCustomBgPreview").src = themeSettingsState.custom_background || "";
  }
  document.querySelectorAll("[data-background]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.background === effective));
  });
  themeSettingsState.background_style = effective;
  renderWallpaper(effective);
  updateSummary();
  if (save) {
    const patch = { background_style: effective };
    if (customDataUrl !== undefined) patch.custom_background = themeSettingsState.custom_background;
    scheduleThemeSave(patch);
  }
}

function applyThemeSettings(theme) {
  if (!theme || typeof theme !== "object") return;
  themeSettingsState.custom_accent = theme.custom_accent || null;
  themeSettingsState.custom_background = theme.custom_background || null;
  applyColorTheme(theme.color_theme || DEFAULT_COLOR_THEME.id, { keepCustomAccent: true });
  applyGlassBlur(theme.glass_blur ?? 18);
  applyBackgroundOpacity(theme.bg_opacity ?? 68);
  applyAnimationProfile(theme.animation_profile || "vivid");
  applyWatermarkVisibility(theme.hide_watermark ?? false);
  applyWatermarkOpacity(theme.watermark_opacity ?? 4);
  applyBackgroundStyle(theme.background_style || "aurora", themeSettingsState.custom_background);
}

async function loadThemeSettings() {
  if (typeof fetch !== "function") return;
  try {
    const response = await fetch("/api/theme/settings", { cache: "no-store" });
    if (!response.ok) return;
    const data = await response.json();
    if (data && data.theme) applyThemeSettings(data.theme);
  } catch (_error) {
    // Keep the default theme if a network error occurs at startup.
  }
}

function choiceButton(label, preview, onClick) {
  const button = document.createElement("button");
  const name = document.createElement("span");
  button.type = "button";
  button.className = "theme-choice";
  button.setAttribute("aria-pressed", "false");
  preview.setAttribute("aria-hidden", "true");
  name.textContent = label;
  button.append(preview, name);
  button.addEventListener("click", onClick);
  return button;
}

// A small Bureau window drawn with the palette colors.
function palettePreview(colors) {
  const preview = document.createElement("span");
  preview.className = "palette-preview";
  for (const [name, property] of [
    ["--preview-bg", "--bg"], ["--preview-panel", "--panel"], ["--preview-glow", "--accent-2"],
    ["--preview-user", "--bubble-user-bg"], ["--preview-bot", "--bubble-bot"],
    ["--preview-line", "--border"], ["--preview-muted", "--muted"],
  ]) preview.style.setProperty(name, colors[property]);
  preview.innerHTML = "<i><b></b><b></b><b></b></i><i></i><i><b></b><b></b></i>";
  return preview;
}

function renderBackgrounds() {
  const container = document.getElementById("themeBackgroundChoices");
  if (!container) return;
  const choices = BACKGROUND_STYLES.filter((style) => style !== "custom").map((style) => {
    const preview = document.createElement("span");
    const art = document.createElement("span");
    preview.className = "background-preview";
    art.className = "background-preview-art";
    art.innerHTML = wallpaperMarkup(style, `-${style}`);
    preview.append(art);
    const button = choiceButton(
      window.bureauI18n.t(BACKGROUND_LABELS[style]), preview,
      () => applyBackgroundStyle(style, undefined, { save: true }),
    );
    button.dataset.background = style;
    return button;
  });
  container.prepend(...choices);
}

function renderColorThemes() {
  const container = document.getElementById("colorThemeChoices");
  if (container) {
    for (const theme of COLOR_THEMES) {
      const button = choiceButton(
        window.bureauI18n.t(theme.labelKey), palettePreview(theme.colors),
        () => applyColorTheme(theme.id, { save: true }),
      );
      button.dataset.colorTheme = theme.id;
      container.append(button);
    }
  }
  renderBackgrounds();
  applyThemeSettings(DEFAULT_THEME_SETTINGS);

  const accentPicker = document.getElementById("themeCustomAccent");
  const resetAccentBtn = document.getElementById("themeResetAccentBtn");
  const photoChoice = document.querySelector('[data-background="custom"]');
  const bgUploadBtn = document.getElementById("themeUploadBtn");
  const bgUpload = document.getElementById("themeBackgroundUpload");
  const clearCustomBg = document.getElementById("themeClearCustomBg");
  const blurRange = document.getElementById("themeGlassBlur");
  const opacityRange = document.getElementById("themeBgOpacity");
  const animationChoices = document.getElementById("themeAnimationChoices");
  const showWatermark = document.getElementById("themeShowWatermark");
  const watermarkOpacity = document.getElementById("themeWatermarkOpacity");

  accentPicker?.addEventListener("input", () => {
    if (applyCustomAccentOverride(accentPicker.value)) {
      themeSettingsState.custom_accent = accentPicker.value;
      syncAccentReset();
      scheduleThemeSave({ custom_accent: accentPicker.value }, 250);
    }
  });
  accentPicker?.addEventListener("change", () => {
    if (applyCustomAccentOverride(accentPicker.value)) {
      themeSettingsState.custom_accent = accentPicker.value;
      syncAccentReset();
      scheduleThemeSave({ custom_accent: accentPicker.value });
    }
  });
  resetAccentBtn?.addEventListener("click", () => {
    applyColorTheme(themeSettingsState.color_theme || DEFAULT_COLOR_THEME.id, { save: true });
  });
  photoChoice?.addEventListener("click", () => {
    applyBackgroundStyle("custom", undefined, { save: true });
  });
  bgUploadBtn?.addEventListener("click", () => bgUpload.click());
  bgUpload?.addEventListener("change", () => {
    const file = bgUpload.files && bgUpload.files[0];
    if (!file) return;
    if (file.size > 4 * 1024 * 1024) {
      if (typeof showNotice === "function") {
        showNotice(window.bureauI18n.t("theme.background.tooLarge"));
      }
      bgUpload.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const dataUrl = typeof reader.result === "string" ? reader.result : "";
      if (!/^data:image\//i.test(dataUrl)) return;
      applyBackgroundStyle("custom", dataUrl, { save: true });
    };
    reader.readAsDataURL(file);
  });
  clearCustomBg?.addEventListener("click", () => {
    if (bgUpload) bgUpload.value = "";
    applyBackgroundStyle("aurora", null, { save: true });
  });
  blurRange?.addEventListener("input", () => applyGlassBlur(Number(blurRange.value), { save: true, delayMs: 250 }));
  blurRange?.addEventListener("change", () => applyGlassBlur(Number(blurRange.value), { save: true }));
  opacityRange?.addEventListener("input", () => applyBackgroundOpacity(Number(opacityRange.value), { save: true, delayMs: 250 }));
  opacityRange?.addEventListener("change", () => applyBackgroundOpacity(Number(opacityRange.value), { save: true }));
  animationChoices?.addEventListener("change", (event) => {
    applyAnimationProfile(event.target.value, { save: true });
  });
  showWatermark?.addEventListener("change", () => {
    applyWatermarkVisibility(!showWatermark.checked, { save: true });
  });
  watermarkOpacity?.addEventListener("input", () => {
    applyWatermarkOpacity(Number(watermarkOpacity.value), { save: true, delayMs: 250 });
  });
  watermarkOpacity?.addEventListener("change", () => {
    applyWatermarkOpacity(Number(watermarkOpacity.value), { save: true });
  });
}


  return { renderColorThemes, loadThemeSettings };
}
