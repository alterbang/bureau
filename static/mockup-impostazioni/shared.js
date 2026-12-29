// Base comune ai mockup: stato finto, controlli e contenuti delle impostazioni.
// Nessuna chiamata alle API di Bureau: tutto resta in questa scheda del browser.
import { PALETTES, MONO, PROVIDERS, CAPABILITY_LABELS } from "./data.js";

export { PALETTES, PROVIDERS };

/* ---------- DOM ---------- */
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "html") el.innerHTML = value;
    else if (key === "value" || key === "checked" || key === "selected") el[key] = value;
    else if (key === "style" && typeof value === "object") {
      for (const [name, entry] of Object.entries(value)) el.style.setProperty(name, entry);
    } else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...kids.flat(Infinity).filter((kid) => kid !== null && kid !== undefined && kid !== false));
  return el;
}
const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const ICONS = {
  back: '<path d="m15 18-6-6 6-6"/>',
  next: '<path d="m9 18 6-6-6-6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  close: '<path d="M18 6 6 18M6 6l12 12"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  gear: '<path d="M4 7h9M19 7h1M4 17h1M11 17h9"/><circle cx="16" cy="7" r="2.6"/><circle cx="8" cy="17" r="2.6"/>',
  cog: '<circle cx="12" cy="12" r="3.2"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.08a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.08a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z"/>',
  palette: '<path d="M12 3a9 9 0 1 0 0 18c1.4 0 2-1 2-2 0-1.3-1-1.6-1-2.7 0-.9.7-1.5 1.7-1.500H17a4 4 0 0 0 4-4C21 6.4 17 3 12 3Z"/><circle cx="7.5" cy="11.5" r=".9"/><circle cx="10.5" cy="7.5" r=".9"/><circle cx="15" cy="7.5" r=".9"/>',
  bell: '<path d="M6 9a6 6 0 0 1 12 0c0 6 2.5 7 2.5 7h-17S6 15 6 9Z"/><path d="M10 20a2.2 2.2 0 0 0 4 0"/>',
  agents: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6"/><path d="M16 4.800a3.5 3.5 0 0 1 0 6.400M18.5 14.500c1.9.9 3 2.9 3 5.5"/>',
  chart: '<path d="M4 20V11M10 20V4M16 20v-7M21 20H3"/>',
  tools: '<path d="M14.5 6.500a4 4 0 0 0-5.3 5L3.5 17.200a2.3 2.3 0 0 0 3.3 3.300l5.7-5.700a4 4 0 0 0 5-5.300l-2.6 2.6-2.6-.4-.4-2.600Z"/>',
  git: '<circle cx="6" cy="5.5" r="2.3"/><circle cx="6" cy="18.5" r="2.3"/><circle cx="18" cy="9" r="2.3"/><path d="M6 7.800v8.400M18 11.300c0 3.7-6 2.7-11 5.2"/>',
  lock: '<rect x="5" y="11" width="14" height="9.5" rx="2"/><path d="M8 11V7.500a4 4 0 0 1 8 0V11"/>',
  server: '<rect x="3.5" y="4" width="17" height="7" rx="2"/><rect x="3.5" y="13" width="17" height="7" rx="2"/><path d="M7.5 7.500h.01M7.5 16.500h.01"/>',
  restart: '<path d="M20 12a8 8 0 1 1-2.4-5.700L20 8.5"/><path d="M20 4v4.500h-4.5"/>',
  download: '<path d="M12 4v11M7.5 10.5 12 15l4.5-4.500M4.5 20h15"/>',
  copy: '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5.5 15H5a1.5 1.5 0 0 1-1.5-1.500V5A1.5 1.5 0 0 1 5 3.500h8.500A1.5 1.5 0 0 1 15 5v.5"/>',
  eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/>',
  trash: '<path d="M4 7h16M9.5 7V4.500h5V7M6.5 7l.8 12.500h9.400L17.5 7M10.5 11v5M13.5 11v5"/>',
  book: '<path d="M12 6.500C10 5 7 4.5 3.5 4.500v13.500c3.5 0 6.5.5 8.5 2 2-1.5 5-2 8.5-2V4.500C17 4.5 14 5 12 6.500ZM12 6.500V20"/>',
  exit: '<path d="M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4M10 16.5 5.5 12 10 7.500M5.5 12H15"/>',
  globe: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3.5 6 3.5 9s-.5 6-3.5 9c-3-3-3.5-6-3.5-9S9 6 12 3Z"/>',
  swap: '<path d="M4 8.500h15M15 4.500l4 4-4 4M20 15.500H5M9 11.500l-4 4 4 4"/>',
  log: '<path d="M6 3.500h8.500L19 8v12.500H6z"/><path d="M9.5 12h6M9.5 16h6M9.5 8h2"/>',
  layers: '<path d="m12 3.5 9 4.8-9 4.8-9-4.800Z"/><path d="m3.5 12.5 8.5 4.5 8.5-4.500M3.5 16.5 12 21l8.5-4.5"/>',
  spark: '<path d="M12 3.500c.8 4.7 3.3 7.2 8.5 8.5-5.2 1.3-7.7 3.8-8.5 8.5-.8-4.7-3.3-7.2-8.5-8.5 5.2-1.3 7.7-3.8 8.5-8.500Z"/>',
  chat: '<path d="M4 5.500h16v11H11l-4.5 3.500v-3.500H4Z"/>',
  check: '<path d="m5 12.5 4.5 4.500L19 7.5"/>',
  alert: '<path d="M12 4 2.8 20h18.400Z"/><path d="M12 10v4.500M12 17.300h.01"/>',
  menu: '<path d="M4 7h16M4 12h16M4 17h16"/>',
  phone: '<rect x="7" y="3" width="10" height="18" rx="2.2"/><path d="M11 18h2"/>',
  key: '<circle cx="8" cy="15.5" r="4"/><path d="m11 12.5 8.5-8.500M16 7.500l2.5 2.5"/>',
  send: '<path d="M12 19V5M6 11l6-6 6 6"/>',
};
export function icon(name, size = 18) {
  return h("span", {
    class: "ico", "aria-hidden": "true",
    html: `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${ICONS[name] || ""}</svg>`,
  });
}
export function agentIcon(id, size = 18) {
  return h("span", {
    class: "agent-ico", "aria-hidden": "true",
    style: {
      "--i": `url("data:image/svg+xml,${encodeURIComponent(MONO[id])}")`,
      width: `${size}px`, height: `${size}px`,
    },
  });
}
export const provider = (id) => PROVIDERS.find((item) => item.id === id);

/* ---------- Stato ---------- */
const DEFAULTS = {
  theme: {
    palette: "obsidian", accent: null, bg: "aurora", photo: null, blur: 18, intensity: 68,
    anim: "vivid", watermark: true, wmOpacity: 4,
  },
  language: "it",
  push: false,
  providers: { copilot: true, studio: false, claude: true, codex: true, antigravity: false },
  claude: { browser: false, suggestions: true },
  directline: false,
  mcp: [
    { id: 1, name: "microsoft-learn", enabled: true, live: "connected", config: { type: "http", url: "https://learn.microsoft.com/api/mcp", tools: ["*"] } },
    { id: 2, name: "playwright", enabled: true, live: "connected", config: { command: "/usr/bin/npx", args: ["-y", "@playwright/mcp"], env: {} } },
    { id: 3, name: "postgres-lab", enabled: true, live: "failed", config: { command: "/usr/local/bin/pg-mcp", args: ["--readonly"], env: { PGDATABASE: "lab" } } },
    { id: 4, name: "home-assistant", enabled: false, live: "disabled", config: { type: "http", url: "https://casa.lan:8123/mcp", tools: ["*"] } },
  ],
  skills: [
    ["code-review", "Rivede il diff corrente e segnala i difetti.", true, false],
    ["docx", "Crea e modifica documenti Word.", true, true],
    ["frontend-design", "Progetta interfacce curate, lontane dai modelli predefiniti.", true, true],
    ["pdf", "Legge, unisce e compila file PDF.", true, true],
    ["release-notes", "Scrive le note di release dai commit.", false, true],
    ["sql-tuning", "Analizza i piani di esecuzione e propone indici.", false, true],
    ["xlsx", "Apre e modifica fogli di calcolo.", true, true],
  ].map(([name, description, enabled, removable]) => ({ kind: "skill", name, description, enabled, removable })).concat([
    ["azure-tools", "Comandi e contesto per le risorse Azure.", true],
    ["github-workflows", "Aiuta con Actions, release e pull request.", false],
  ].map(([name, description, enabled]) => ({ kind: "plugin", name, description, enabled, removable: false }))),
  github: "",
  tasks: { provider: "claude", language: "" },
  transfer: { token: "", saved: false },
  log: "warning",
  service: { version: "0.8.7", revision: "a34e508", next: "0.8.8", phase: "idle", checked: "oggi alle 09:12" },
};
const STORE = "bureau-mockup-impostazioni";
function loadState() {
  const base = structuredClone(DEFAULTS);
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORE) || "null");
    if (saved) Object.assign(base, saved);
  } catch { /* La sessione può essere bloccata: restano i valori iniziali. */ }
  base.service.phase = "idle";
  return base;
}
export const state = loadState();
const listeners = new Set();
export function on(keys, run, el) {
  listeners.add({ keys: new Set([keys].flat()), run, el, seen: false });
}
export function emit(...keys) {
  try { sessionStorage.setItem(STORE, JSON.stringify(state)); } catch { /* Foto troppo grande: non si conserva. */ }
  for (const item of [...listeners]) {
    if (item.el) {
      if (item.el.isConnected) item.seen = true;
      else if (item.seen) { listeners.delete(item); continue; }
    }
    if (keys.some((key) => item.keys.has(key))) item.run();
  }
}
export function resetState() {
  try { sessionStorage.removeItem(STORE); } catch { /* Niente da rimuovere. */ }
  location.reload();
}
// Blocco che si ridisegna quando cambia una delle chiavi, senza perdere il fuoco.
export function live(keys, render, tag = "div", props = null) {
  const el = h(tag, { class: "live", ...props });
  const draw = () => {
    const active = el.contains(document.activeElement) ? document.activeElement.dataset.fid : null;
    el.replaceChildren(...[render()].flat(Infinity).filter((kid) => kid || kid === 0));
    if (active) el.querySelector(`[data-fid="${CSS.escape(active)}"]`)?.focus({ preventScroll: true });
  };
  draw();
  on(keys, draw, el);
  return el;
}

/* ---------- Tema ---------- */
export const BACKGROUNDS = [
  ["aurora", "Aurora"], ["alpine", "Paesaggio crepuscolare"], ["topo", "Onde topografiche"],
  ["blueprint", "Griglia Blueprint"], ["nebula", "Nebulosa cosmica"], ["solid", "Tinta unita pura"],
];
export const ANIMATIONS = [
  ["off", "Spente / Istantanee"], ["soft", "Morbide e discrete"],
  ["vivid", "Vive e luminose"], ["cinema", "Elastiche (Spring)"],
];
export const palette = () => PALETTES.find((item) => item.id === state.theme.palette) || PALETTES[0];
export const backgroundName = () => (state.theme.bg === "custom" ? "Immagine caricata"
  : BACKGROUNDS.find(([id]) => id === state.theme.bg)?.[1]);
export const animationName = () => ANIMATIONS.find(([id]) => id === state.theme.anim)?.[1];
export const accent = () => state.theme.accent || palette().colors["--accent"];

let wallpaperCount = 0;
export function wallpaperMarkup(id, photo = state.theme.photo) {
  const n = ++wallpaperCount;
  if (id === "solid") return "";
  if (id === "custom") return photo ? `<img src="${photo}" alt="">` : "";
  if (id === "blueprint") return '<i class="blob b1" style="opacity:.35"></i><i class="grid"></i>';
  if (id === "alpine") {
    return `<svg viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice"><defs><linearGradient id="s${n}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#1c274c"/><stop offset=".52" stop-color="#513c6b"/><stop offset="1" stop-color="#c96d63"/></linearGradient><linearGradient id="m${n}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffbe98" stop-opacity=".35"/><stop offset="1" stop-color="#0d1324" stop-opacity=".95"/></linearGradient></defs><rect width="1200" height="800" fill="url(#s${n})"/><circle cx="860" cy="230" r="78" fill="#ffd8b5" opacity=".75"/><path d="M0 520 210 340 410 470 660 270 910 455 1080 335 1200 430V800H0Z" fill="#29274c" opacity=".85"/><path d="M0 590 170 455 390 560 590 390 830 545 1030 420 1200 535V800H0Z" fill="#191b34"/><path d="M0 655 280 545 520 640 790 510 1200 650V800H0Z" fill="url(#m${n})"/></svg>`;
  }
  if (id === "topo") {
    return '<svg viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice"><g fill="none" stroke="currentColor" stroke-opacity=".3" stroke-width="1.5"><path d="M-80 140C240 40 440 280 760 160S1120 40 1280 190M-80 230C220 120 470 360 790 240S1100 130 1280 280M-80 340C260 220 480 470 820 330S1110 240 1280 380M-80 460C250 350 520 580 840 440S1120 360 1280 500M-80 590C260 480 550 690 870 560S1130 480 1280 630"/><ellipse cx="860" cy="270" rx="220" ry="110"/><ellipse cx="860" cy="270" rx="140" ry="66"/><ellipse cx="310" cy="540" rx="250" ry="120"/><ellipse cx="310" cy="540" rx="150" ry="70"/></g></svg><i class="blob b1" style="opacity:.28"></i>';
  }
  if (id === "nebula") {
    return `<svg viewBox="0 0 1200 800" preserveAspectRatio="xMidYMid slice"><defs><radialGradient id="a${n}" cx="30%" cy="35%" r="55%"><stop offset="0" stop-color="#6d4aff" stop-opacity=".65"/><stop offset="1" stop-color="#090b14" stop-opacity="0"/></radialGradient><radialGradient id="c${n}" cx="76%" cy="62%" r="50%"><stop offset="0" stop-color="#18b2c7" stop-opacity=".55"/><stop offset="1" stop-color="#090b14" stop-opacity="0"/></radialGradient></defs><rect width="1200" height="800" fill="#070913"/><rect width="1200" height="800" fill="url(#a${n})"/><rect width="1200" height="800" fill="url(#c${n})"/><g fill="#fff" opacity=".7"><circle cx="140" cy="120" r="1.5"/><circle cx="320" cy="88" r="1.2"/><circle cx="540" cy="190" r="1.8"/><circle cx="780" cy="110" r="1.3"/><circle cx="1020" cy="164" r="2"/><circle cx="940" cy="390" r="1.2"/><circle cx="210" cy="430" r="1.6"/><circle cx="670" cy="520" r="1.4"/><circle cx="1090" cy="610" r="1.7"/></g></svg>`;
  }
  return '<i class="blob b1"></i><i class="blob b2"></i><i class="blob b3"></i>';
}
let paintedWallpaper = null;
export function applyTheme() {
  const root = document.documentElement;
  const theme = state.theme;
  for (const [name, value] of Object.entries(palette().colors)) root.style.setProperty(name, value);
  root.dataset.light = String(palette().light);
  root.dataset.anim = theme.anim;
  if (theme.accent) {
    for (const name of ["--accent", "--button-accent", "--accent-border", "--bubble-user"]) {
      root.style.setProperty(name, theme.accent);
    }
    root.style.setProperty("--bubble-user-bg", `linear-gradient(135deg, ${theme.accent}, color-mix(in srgb, ${theme.accent} 68%, #3b1d8f))`);
  }
  root.style.setProperty("--glass-blur", `${theme.blur}px`);
  root.style.setProperty("--bg-opacity", String(theme.intensity / 100));
  root.style.setProperty("--watermark-opacity", theme.watermark ? String(theme.wmOpacity / 100) : "0");
  const layer = document.getElementById("wallpaper");
  const key = theme.bg + (theme.bg === "custom" ? theme.photo?.length : "");
  if (layer && key !== paintedWallpaper) {
    layer.innerHTML = wallpaperMarkup(theme.bg);
    paintedWallpaper = key;
  }
}
export function setTheme(patch) {
  Object.assign(state.theme, patch);
  applyTheme();
  emit("theme");
}

/* ---------- Controlli ---------- */
export const button = (label, onclick, { kind = "", ico = null, ...rest } = {}) => h("button", {
  type: "button", class: `btn ${kind}`, onclick, "data-fid": `b-${label}`, ...rest,
}, ico && icon(ico, 16), h("span", null, label));
export const iconButton = (name, label, onclick, rest = {}) => h("button", {
  type: "button", class: "icon-btn", "aria-label": label, title: label, onclick, "data-fid": `i-${label}`, ...rest,
}, icon(name, 17));

export function toggle(label, keys, get, set, rest = {}) {
  const el = h("button", {
    type: "button", role: "switch", class: "switch", "aria-label": label, "data-fid": `t-${label}`,
    onclick: (event) => { event.stopPropagation(); set(!get()); }, ...rest,
  }, h("i"));
  const sync = () => el.setAttribute("aria-checked", String(Boolean(get())));
  sync();
  on(keys, sync, el);
  return el;
}
export function select(label, keys, options, get, set) {
  const el = h("select", { "aria-label": label, onchange: () => set(el.value) },
    options.map(([value, text]) => h("option", { value }, text)));
  const sync = () => { el.value = get(); };
  sync();
  on(keys, sync, el);
  return h("span", { class: "select" }, el);
}
export function segmented(label, keys, options, get, set) {
  const el = h("div", { class: "segmented", role: "radiogroup", "aria-label": label },
    options.map(([value, text, visual]) => h("button", {
      type: "button", role: "radio", "data-value": value, onclick: () => set(value),
      onkeydown: (event) => {
        const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        const all = [...el.children];
        const next = all[(all.indexOf(event.currentTarget) + step + all.length) % all.length];
        next.focus();
        next.click();
      },
    }, visual, h("span", null, text))));
  const sync = () => [...el.children].forEach((item) => {
    const active = item.dataset.value === get();
    item.setAttribute("aria-checked", String(active));
    item.tabIndex = active ? 0 : -1;
  });
  sync();
  on(keys, sync, el);
  return el;
}
export function slider(label, key, min, max, unit) {
  const output = h("output", null, "");
  const input = h("input", {
    type: "range", min, max, "aria-label": label,
    oninput: () => setTheme({ [key]: Number(input.value) }),
  });
  const sync = () => {
    input.value = state.theme[key];
    input.style.setProperty("--p", `${((state.theme[key] - min) / (max - min)) * 100}%`);
    output.textContent = `${state.theme[key]}${unit}`;
  };
  sync();
  const el = h("label", { class: "slider" }, h("span", null, label), output, input);
  on("theme", sync, el);
  return el;
}
export function row(label, control, { note = null, lead = null, wide = false, cls = "" } = {}) {
  return h("div", { class: `row ${wide ? "wide" : ""} ${cls}` },
    lead && h("div", { class: "row-lead" }, lead),
    h("div", { class: "row-main" }, h("div", { class: "row-label" }, label), note && h("div", { class: "row-note" }, note)),
    control && h("div", { class: "row-control" }, control));
}
export const status = (kind, text) => h("span", { class: `status ${kind}` },
  icon({ ok: "check", warn: "alert", bad: "alert", off: "clock" }[kind], 14), h("span", null, text));
export const more = (label, ...content) => h("details", { class: "more" },
  h("summary", null, icon("next", 15), h("span", null, label)), h("div", { class: "more-body" }, content));
const note = (text, kind = "") => h("p", { class: `note ${kind}` }, kind === "warn" && icon("alert", 15), h("span", null, text));

/* ---------- Finestre e messaggi ---------- */
export function dialog(build, cls = "") {
  return new Promise((resolve) => {
    const el = h("dialog", { class: `mock-dialog ${cls}`, onclose: () => { resolve(el.returnValue); el.remove(); } });
    el.append(...[build((value) => el.close(value))].flat());
    el.addEventListener("click", (event) => { if (event.target === el) el.close(""); });
    document.body.append(el);
    el.showModal();
  });
}
export async function confirmDialog(message, action, kind = "primary") {
  return await dialog((close) => [
    h("p", { style: "white-space:pre-line" }, message),
    h("div", { class: "dialog-actions" },
      button("Annulla", () => close("")), button(action, () => close("ok"), { kind })),
  ]) === "ok";
}
export function toast(message) {
  document.querySelector(".toast")?.remove();
  const el = h("div", { class: "toast", role: "status" }, message);
  document.body.append(el);
  setTimeout(() => el.remove(), 3200);
}
function pushPreview() {
  document.querySelector(".os-push")?.remove();
  const el = h("div", { class: "os-push", role: "status" },
    h("img", { src: "../icon-192.png", alt: "", width: 38, height: 38 }),
    h("div", null, h("strong", null, "Bureau"), h("span", null, "Notifica di prova")), h("small", null, "ora"));
  document.body.append(el);
  setTimeout(() => el.remove(), 4200);
}
const TOUR = [
  ["Benvenuto in Bureau", "Bureau riunisce in una sola finestra del browser gli agenti di programmazione che configuri su Linux o Windows."],
  ["Esplora la barra laterale", "La barra laterale è il punto di partenza: crea una chat, scegli un provider, passa da Cartelle a Cronologia o riapri una sessione."],
  ["Scopri i comandi slash", "Scrivi / nella casella del messaggio per vedere i suggerimenti. Per esempio, /help elenca i comandi e /cwd mostra o permette di scegliere la directory di lavoro."],
  ["Segui un job in corso", "La conversazione mostra i progressi man mano che arrivano. I controlli dipendono dal provider e dallo stato del job."],
];
export function startTour() {
  let step = 0;
  return dialog((close) => {
    const body = h("div", { class: "tour" });
    const draw = () => {
      const last = step === TOUR.length - 1;
      body.replaceChildren(
        h("small", null, `Passo ${step + 1} di ${TOUR.length}`), h("h2", null, TOUR[step][0]), h("p", null, TOUR[step][1]),
        h("div", { class: "dialog-actions" },
          step > 0 && button("Indietro", () => { step -= 1; draw(); }),
          button(last ? "Chiudi tour" : "Avanti", () => { if (last) close(""); else { step += 1; draw(); } }, { kind: "primary" })));
      body.querySelector(".primary")?.focus();
    };
    draw();
    return body;
  });
}

/* ---------- Servizio ---------- */
const PHASES = {
  checking: "Verifica finale del repository...", pulling: "Verifica e applicazione della release selezionata...",
  dependencies: "Installazione delle dipendenze Python...", restarting: "Riavvio di Bureau...",
};
export const isBusy = () => !["idle", "lookup"].includes(state.service.phase);
const setPhase = (phase) => { state.service.phase = phase; emit("service"); };
export async function restartService() {
  if (isBusy()) return;
  if (!await confirmDialog("Riavviare il servizio? La pagina si ricaricherà automaticamente quando sarà di nuovo disponibile.", "Riavvia servizio")) return;
  setPhase("restarting");
  await wait(2600);
  setPhase("idle");
}
export async function applyUpdate() {
  if (isBusy() || !state.service.next) return;
  if (!await confirmDialog(`Aggiornare Bureau dal commit ${state.service.revision} alla release stabile ${state.service.next} (main)?\n\nSaranno installate le dipendenze Python e riavviato il servizio. Non è previsto un rollback automatico.`, "Aggiorna e riavvia")) return;
  for (const phase of Object.keys(PHASES)) {
    setPhase(phase);
    await wait(phase === "dependencies" ? 1700 : 1000);
  }
  Object.assign(state.service, { version: state.service.next, revision: "c41d2be", next: null });
  setPhase("idle");
}
export async function checkUpdate() {
  if (isBusy()) return;
  setPhase("lookup");
  await wait(1100);
  state.service.checked = "adesso";
  setPhase("idle");
}
export async function logout() {
  if (await confirmDialog("Disconnetti da Bureau", "Disconnetti da Bureau", "danger")) toast("Qui si aprirebbe la pagina di accesso.");
}
export function serviceLine() {
  const { phase, next, version } = state.service;
  if (phase === "lookup") return "Verifica aggiornamenti...";
  if (isBusy()) return PHASES[phase];
  return next ? `Disponibile ${next}` : `Versione ${version}`;
}

/* ---------- Dati derivati ---------- */
export const setProvider = (id, enabled) => { state.providers[id] = enabled; emit("providers"); };
export const activeProviders = () => PROVIDERS.filter((item) => state.providers[item.id]);
export function providerState(id) {
  if (!state.providers[id]) return ["off", "Disattivato"];
  return {
    copilot: ["ok", "Copilot SDK pronto."],
    claude: ["ok", "Claude Agent SDK pronto · login Claude Code."],
    codex: ["ok", "Codex pronto · login ChatGPT."],
    antigravity: ["ok", "Antigravity CLI pronta."],
    studio: state.directline ? ["ok", "Secret Direct Line configurato."] : ["warn", "Nessun secret Direct Line configurato."],
  }[id];
}
export const mcpActive = () => state.mcp.filter((item) => item.enabled).length;
export const skillsActive = () => state.skills.filter((item) => item.enabled).length;
export const COMPONENTS = [
  ["Copilot CLI", "1.0.118", "1.0.118", "copilot"], ["Copilot SDK", "2.0.16", "2.0.16", "copilot"],
  ["Claude Code", "2.1.358", "2.1.337", "claude"], ["Claude Agent SDK", "0.2.205", "0.2.205", "claude"],
  ["Codex CLI", "0.169.0", "0.169.0", "codex"], ["Antigravity CLI", "1.5.19", "1.5.19", "antigravity"],
];
export function componentStatus([, installed, verified, owner]) {
  if (!state.providers[owner]) return ["off", "Disattivato"];
  return installed === verified ? ["ok", "Verificata"] : ["warn", "Più nuova"];
}
export const LIMITS = [["5 ore", 34, "18:40"], ["7 giorni", 61, "02/01, 09:00"], ["7 giorni (Opus)", 83, "02/01, 09:00"]];
const LOG_LEVELS = [["error", "Solo errori"], ["warning", "Errori e avvisi"], ["info", "Informazioni, avvisi ed errori"]];
export const logName = () => LOG_LEVELS.find(([id]) => id === state.log)[1];
const TASK_LANGUAGES = [["", "Predefinita (interfaccia; release in inglese)"], ["it", "Italiano"], ["en", "Inglese"]];

/* ---------- Contenuti: aspetto ---------- */
export function paletteChoices(light = null) {
  const list = PALETTES.filter((item) => light === null || item.light === light);
  const el = h("div", { class: "palettes", role: "group", "aria-label": "Palette colori" }, list.map((item) => {
    const c = item.colors;
    return h("button", {
      type: "button", class: "palette", "data-id": item.id, title: item.name,
      onclick: () => setTheme({ palette: item.id, accent: null }),
    }, h("span", { class: "mini", "aria-hidden": "true", style: {
      "--m-bg": c["--bg"], "--m-panel": c["--panel"], "--m-user": c["--bubble-user-bg"], "--m-bot": c["--bubble-bot"],
      "--m-line": c["--border"], "--m-muted": c["--muted"], "--m-a2": c["--accent-2"],
    } }, h("i", { class: "m-side" }, h("b"), h("b"), h("b")), h("i", { class: "m-user" }), h("i", { class: "m-bot" }, h("b"), h("b"))),
    h("span", { class: "palette-name" }, item.name));
  }));
  const sync = () => el.querySelectorAll(".palette").forEach((item) =>
    item.setAttribute("aria-pressed", String(item.dataset.id === state.theme.palette)));
  sync();
  on("theme", sync, el);
  return el;
}
export function accentControl() {
  const input = h("input", { type: "color", "aria-label": "Colore accento personalizzato", oninput: () => setTheme({ accent: input.value }) });
  const reset = iconButton("restart", "Ripristina accento palette", () => setTheme({ accent: null }));
  const el = h("div", { class: "accent" }, reset, input);
  const sync = () => { input.value = accent(); reset.hidden = !state.theme.accent; };
  sync();
  on("theme", sync, el);
  return el;
}
export function backgroundChoices() {
  const file = h("input", { type: "file", accept: "image/*", hidden: true, onchange: () => {
    const reader = new FileReader();
    reader.onload = () => setTheme({ photo: reader.result, bg: "custom" });
    if (file.files[0]) reader.readAsDataURL(file.files[0]);
  } });
  const tile = (id, name, extra = {}) => h("button", {
    type: "button", class: "scene", "data-id": id, onclick: () => setTheme({ bg: id }), title: name, ...extra,
  }, h("span", { class: "scene-view", "aria-hidden": "true" }, h("span", { class: "wallpaper-art", html: wallpaperMarkup(id) })),
  h("span", { class: "scene-name" }, name));
  const list = h("div", { class: "scenes", role: "group", "aria-label": "Sfondo" }, BACKGROUNDS.map(([id, name]) => tile(id, name)),
    live("theme", () => state.theme.photo
      ? h("div", { class: "scene-photo" }, h("button", {
        type: "button", class: "scene", "aria-pressed": String(state.theme.bg === "custom"), onclick: () => setTheme({ bg: "custom" }),
      }, h("span", { class: "scene-view" }, h("img", { src: state.theme.photo, alt: "" })), h("span", { class: "scene-name" }, "Immagine caricata")),
      iconButton("trash", "Rimuovi foto", () => setTheme({ photo: null, bg: state.theme.bg === "custom" ? "aurora" : state.theme.bg })))
      : h("button", { type: "button", class: "scene upload", onclick: () => file.click() },
        h("span", { class: "scene-view" }, icon("plus", 20)), h("span", { class: "scene-name" }, "Tua foto…"))), file);
  const sync = () => list.querySelectorAll(".scene[data-id]").forEach((item) =>
    item.setAttribute("aria-pressed", String(item.dataset.id === state.theme.bg)));
  sync();
  on("theme", sync, list);
  return list;
}
const dots = (profile) => h("span", { class: `dots ${profile}`, "aria-hidden": "true" }, h("i"), h("i"), h("i"));
export const animationChoices = () => segmented("Profilo animazioni", "theme",
  ANIMATIONS.map(([id, name]) => [id, name, dots(id)]), () => state.theme.anim, (anim) => setTheme({ anim }));

/* ---------- Contenuti: consumi ---------- */
const DAYS = [3.1, 4.8, 2.2, 6.4, .6, 0, 5.2, 7.9, 6.1, 3.3, 8.8, 1.4, .3, 4.6, 5.8, 9.7, 7.2, 6.6, 1.1, 0, 3.9, 5.1, 4.4, 1.2, 0, .8, 6.9, 4.2];
const number = (value, digits = 2) => new Intl.NumberFormat("it-IT", { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value);
let tip = null;
function showTip(event, text) {
  tip ||= document.body.appendChild(h("div", { class: "tip", role: "presentation" }));
  tip.textContent = text;
  tip.hidden = false;
  const box = event.currentTarget.getBoundingClientRect();
  tip.style.left = `${Math.max(8, Math.min(innerWidth - tip.offsetWidth - 8, box.left + box.width / 2 - tip.offsetWidth / 2))}px`;
  tip.style.top = `${box.top - tip.offsetHeight - 6}px`;
}
const hideTip = () => { if (tip) tip.hidden = true; };
export function meter(label, percent, detail) {
  return h("div", { class: `meter ${percent >= 80 ? "high" : ""}` },
    h("div", { class: "meter-head" }, h("span", null, label), h("strong", null, `${percent}%`)),
    h("div", { class: "meter-track", role: "img", "aria-label": `${label}: ${percent}%` }, h("i", { style: { width: `${percent}%` } })),
    detail && h("small", null, detail));
}
export const claudeLimits = () => h("div", { class: "meters" }, LIMITS.map(([label, value, time]) => meter(label, value, `reset ${time}`)));
export function dayChart() {
  const max = Math.max(...DAYS);
  return h("div", { class: "days", role: "group", "aria-label": "Grafico dei crediti AI registrati per giorno" },
    h("div", { class: "days-plot" }, DAYS.map((value, index) => {
      const text = `${index + 1} dicembre: ${number(value)} AI Credits`;
      return h("button", {
        type: "button", class: "day", "aria-label": text, onmouseenter: (event) => showTip(event, text), onmouseleave: hideTip,
        onfocus: (event) => showTip(event, text), onblur: hideTip,
      }, h("i", { style: { height: value ? `max(3px, ${(value / max) * 100}%)` : "0" } }), value === max && h("b", null, number(value, 1)));
    })),
    h("div", { class: "days-axis", "aria-hidden": "true" }, [1, 7, 14, 21, 28].map((day) => h("span", { style: { left: `${((day - .5) / 28) * 100}%` } }, day))));
}
const table = (head, rows) => h("div", { class: "table-wrap" }, h("table", null,
  h("thead", null, h("tr", null, head.map((cell) => h("th", { scope: "col" }, cell)))),
  h("tbody", null, rows.map((cells) => h("tr", null, cells.map((cell, index) => (index ? h("td", null, cell) : h("th", { scope: "row" }, cell))))))));
export function usagePanel(id) {
  if (id === "claude") return h("div", { class: "usage" }, claudeLimits(), h("small", { class: "muted" }, "Aggiornato: 28/12, 22:31"));
  if (id === "codex") {
    return h("div", { class: "usage" }, h("div", { class: "figures" }, [
      ["Token totali", "48.210.334"], ["Picco giornaliero", "3.904.118"], ["Giorni consecutivi", "6"], ["Record consecutivo", "19"],
    ].map(([label, value]) => h("div", null, h("span", null, label), h("strong", null, value)))));
  }
  if (id === "copilot") {
    return h("div", { class: "usage" },
      meter("Interazioni premium", 27, "412 / 1.500 richieste usate · Rinnovo: 01/01"),
      h("div", { class: "usage-head" }, h("span", null, "Consumi giornalieri locali"), h("span", { class: "muted" }, `dicembre 2026 · ${number(DAYS.reduce((sum, value) => sum + value, 0))} AI Credits`)),
      dayChart(),
      more("Valori giornalieri", table(["Giorno", "AI Credits"], DAYS.map((value, index) => [`${index + 1} dic`, number(value)]))),
      more("Ripartizione per modello", table(["Modello", "AI Credits", "Input", "Output"], [["Modello A", "71,40", "18,2 M", "1,1 M"], ["Modello B", "32,90", "9,7 M", "0,6 M"], ["Modello C", "7,30", "4,1 M", "0,2 M"]])),
      more("Sessioni con attività nel periodo", table(["Sessione", "AI Credits", "Eventi"], [["Refactoring del parser", "18,20", "64"], ["Note di release", "6,10", "21"], ["Verifica dei test HTTP", "4,70", "17"]])),
      more("Prezzi correnti dei modelli", table(["Modello", "Input", "Output"], [["Modello A", "3,00", "15,00"], ["Modello B", "1,00", "5,00"], ["Modello C", "0,25", "1,25"]])));
  }
  return null;
}
export const hasUsage = (id) => ["copilot", "claude", "codex"].includes(id);

/* ---------- Contenuti: capacità ---------- */
const GROUPS = [
  ["Durante il turno", ["permissions", "plan", "abort", "steering", "queue", "background_tasks", "turn_settings", "transient_usage", "submission"]],
  ["File e immagini", ["images", "text_files", "binary_files", "image_generation", "image_generation_quality", "image_prompt_marker"]],
  ["Sessione", ["rename", "rewind", "copy", "transfer", "working_directory", "change_directory", "session_instructions", "native_session_metadata", "native_thread_metadata"]],
  ["Modelli", ["model_catalog", "reasoning_effort", "auto_tier_catalog", "auto_model_preserves_selection", "usage_limits"]],
  ["Strumenti", ["bureau_mcp", "live_mcp", "git_commands", "service_autoname", "service_commit_message"]],
];
const MODES = { ask: "Ask", agent: "Agent", plan: "Plan", autopilot: "Autopilot", accept_edits: "Accept edits", auto: "Auto" };
export const capabilityGroups = () => [
  ["Modalità", Object.entries(MODES).map(([id, label]) => ({ label, has: (item) => item.modes.includes(id) }))],
  ...GROUPS.map(([title, ids]) => [title, ids.map((id) => ({ label: CAPABILITY_LABELS[id], has: (item) => item.capabilities.includes(id) }))]),
];
export function comparePanel(only = null) {
  let differences = false;
  const list = only ? PROVIDERS.filter((item) => only.includes(item.id)) : PROVIDERS;
  const wrap = h("div", { class: "compare", role: "region", "aria-label": "Confronto funzionalità", tabindex: "0" });
  const draw = () => wrap.replaceChildren(h("table", null,
    h("thead", null, h("tr", null, h("th", { scope: "col" }, h("span", { class: "sr" }, "Funzionalità")),
      list.map((item) => h("th", { scope: "col", title: item.label }, agentIcon(item.id, 18), h("span", null, item.short))))),
    capabilityGroups().map(([title, items]) => {
      const rows = items.filter((entry) => !differences || new Set(list.map(entry.has)).size > 1);
      return rows.length ? h("tbody", null, h("tr", { class: "group" }, h("th", { scope: "rowgroup", colspan: list.length + 1 }, title)),
        rows.map((entry) => h("tr", null, h("th", { scope: "row" }, entry.label), list.map((item) => {
          const yes = entry.has(item);
          return h("td", { class: yes ? "yes" : "no", "aria-label": yes ? "Dichiarata" : "Non dichiarata" }, yes ? icon("check", 15) : "–");
        })))) : null;
    }).filter(Boolean)));
  draw();
  return h("div", { class: "stack" },
    h("label", { class: "check" }, h("input", { type: "checkbox", onchange: (event) => { differences = event.target.checked; draw(); } }), h("span", null, "Solo le differenze")),
    wrap);
}

/* ---------- Contenuti: strumenti ---------- */
const LIVE = {
  connected: ["ok", "Connesso"], failed: ["bad", "Errore"], pending: ["off", "In attesa"], disabled: ["off", "Disattivato"],
};
const isHttp = (config) => config.type === "http";
const target = (config) => (isHttp(config) ? config.url : [config.command, ...(config.args || [])].join(" "));
function validateMcp(text) {
  let config;
  try { config = JSON.parse(text); } catch { throw new Error("Configurazione MCP: JSON non valido"); }
  if (config?.type === "http") {
    if (!/^https:\/\/[^\s/]+/.test(config.url || "")) throw new Error("Config MCP HTTP: inserisci un URL valido");
  } else if (!config?.command?.startsWith?.("/")) {
    throw new Error("Config MCP: servono command (percorso assoluto), args (stringhe) ed env (stringhe)");
  }
  return config;
}
function mcpForm(server, done) {
  const mode = server ? "json" : "http";
  const error = h("p", { class: "error", role: "alert" });
  const name = h("input", { type: "text", value: server?.name || "", placeholder: "Nome server", "aria-label": "Nome server", required: true });
  const url = h("input", { type: "url", placeholder: "https://learn.microsoft.com/api/mcp", "aria-label": "URL" });
  const command = h("input", { type: "text", placeholder: "/usr/bin/npx -y @playwright/mcp", "aria-label": "Comando" });
  const json = h("textarea", { rows: 6, spellcheck: "false", "aria-label": "Configurazione JSON MCP" });
  json.value = JSON.stringify(server?.config || { type: "http", url: "https://", tools: ["*"] }, null, 2);
  const local = { mode };
  const fields = h("div", { class: "stack" });
  const draw = () => fields.replaceChildren({ http: url, stdio: command, json }[local.mode]);
  draw();
  const kinds = h("div", { class: "segmented", role: "radiogroup", "aria-label": "Tipo di server" });
  const drawKinds = () => kinds.replaceChildren(...[["http", "HTTP"], ["stdio", "stdio"], ["json", "JSON"]].map(([id, label]) => h("button", {
    type: "button", role: "radio", "aria-checked": String(local.mode === id), onclick: () => { local.mode = id; drawKinds(); draw(); },
  }, h("span", null, label))));
  drawKinds();
  return h("form", { class: "sub-form", novalidate: true, onsubmit: (event) => {
    event.preventDefault();
    try {
      const parts = command.value.trim().split(/\s+/);
      const config = validateMcp(local.mode === "json" ? json.value : JSON.stringify(local.mode === "http"
        ? { type: "http", url: url.value.trim(), tools: ["*"] } : { command: parts[0], args: parts.slice(1), env: {} }));
      if (!name.value.trim()) throw new Error("Nome server");
      if (server) Object.assign(server, { name: name.value.trim(), config });
      else state.mcp.push({ id: Date.now(), name: name.value.trim(), enabled: true, live: "pending", config });
      done();
      emit("mcp", "mcpList");
    } catch (problem) { error.textContent = problem.message; }
  } }, name, !server && kinds, fields, error, h("div", { class: "actions" },
    button(server ? "Salva" : "Aggiungi server", null, { kind: "primary", type: "submit", onclick: null }),
    button("Annulla", done),
    server && button("Elimina", async () => {
      if (!await confirmDialog(`Eliminare il server MCP ${server.name}?`, "Elimina", "danger")) return;
      state.mcp = state.mcp.filter((item) => item !== server);
      done();
      emit("mcp", "mcpList");
    }, { kind: "danger push-right" })));
}
export function mcpPanel() {
  const ui = { edit: null, add: false };
  const redraw = () => emit("mcpList");
  return h("div", { class: "stack" }, live("mcpList", () => [
    h("div", { class: "list" }, state.mcp.map((server) => {
      const [kind, text] = LIVE[server.enabled ? server.live : "disabled"];
      return h("div", { class: "list-item" },
        h("div", { class: "list-line" },
          h("button", { type: "button", class: "list-open", "aria-expanded": String(ui.edit === server.id), "data-fid": `mcp-${server.id}`,
            onclick: () => { ui.edit = ui.edit === server.id ? null : server.id; redraw(); } },
          h("strong", null, server.name), h("span", { class: "mono" }, target(server.config))),
          state.providers.claude && status(kind, text),
          server.enabled && server.live === "failed" && iconButton("restart", "Riconnetti", async () => {
            server.live = "pending"; redraw(); await wait(1200); server.live = "connected"; redraw();
          }),
          toggle(server.name, "mcp", () => server.enabled, (enabled) => { Object.assign(server, { enabled }); emit("mcp", "mcpList"); })),
        ui.edit === server.id && mcpForm(server, () => { ui.edit = null; redraw(); }));
    }), !state.mcp.length && h("p", { class: "muted" }, "Nessun server configurato")),
    ui.add ? mcpForm(null, () => { ui.add = false; redraw(); })
      : button("Aggiungi server", () => { ui.add = true; redraw(); }, { ico: "plus" }),
  ]));
}
export function skillsPanel() {
  const ui = { query: "", add: false, error: "" };
  const list = h("div", { class: "list skills" });
  const draw = () => {
    const query = ui.query.toLowerCase();
    const found = state.skills.filter((item) => `${item.name} ${item.description}`.toLowerCase().includes(query));
    list.replaceChildren(...[["skill", "Skill"], ["plugin", "Plugin"]].flatMap(([kind, title]) => {
      const items = found.filter((item) => item.kind === kind);
      return items.length ? [h("h4", null, title), ...items.map((item) => h("div", { class: "list-item" }, h("div", { class: "list-line" },
        h("div", { class: "list-open" }, h("strong", null, item.name), h("span", null, item.description)),
        item.removable && iconButton("trash", `Elimina la skill ${item.name}`, async () => {
          if (!await confirmDialog(`Eliminare definitivamente la skill "${item.name}" dal profilo personale Copilot?`, "Elimina skill", "danger")) return;
          state.skills = state.skills.filter((entry) => entry !== item);
          emit("skills", "skillsList");
        }),
        toggle(item.name, "skills", () => item.enabled, (enabled) => { item.enabled = enabled; emit("skills"); }))))] : [];
    }));
    if (!found.length) list.append(h("p", { class: "muted" }, "Nessuna skill o plugin disponibile"));
  };
  draw();
  on("skillsList", draw, list);
  const source = h("input", { type: "text", placeholder: "https://…/SKILL.md oppure /percorso/server/skill", "aria-label": "Aggiungi una skill" });
  const error = h("p", { class: "error", role: "alert" });
  return h("div", { class: "stack" },
    h("div", { class: "field" }, icon("search", 16), h("input", { type: "search", placeholder: "Cerca", "aria-label": "Cerca tra skill e plugin", oninput: (event) => { ui.query = event.target.value; draw(); } })),
    list,
    h("form", { class: "inline-form", novalidate: true, onsubmit: (event) => {
      event.preventDefault();
      const value = source.value.trim();
      const match = /^(?:https:\/\/\S+\/|\/\S*\/?)([\w-]+)(?:\/SKILL\.md)?\/?$/.exec(value.replace(/\/SKILL\.md$/, ""));
      if (!match) { error.textContent = "Inserisci un URL HTTPS a SKILL.md o un percorso assoluto."; return; }
      error.textContent = "";
      state.skills.push({ kind: "skill", name: match[1], description: value, enabled: true, removable: true });
      source.value = "";
      emit("skills", "skillsList");
    } }, source, button("Aggiungi skill", null, { type: "submit", onclick: null })), error,
    note("Aggiunge al profilo personale: usa solo fonti fidate."));
}

/* ---------- Contenuti: account, rete, segreti ---------- */
export function githubControl() {
  const error = h("p", { class: "error", role: "alert" });
  const input = h("input", { type: "text", maxlength: 39, value: state.github, placeholder: "Nome utente GitHub", "aria-label": "Nome utente GitHub (opzionale)", autocomplete: "off", spellcheck: "false", oninput: () => { save.disabled = input.value.trim() === state.github; } });
  const save = button("Salva", null, { type: "submit", onclick: null, disabled: true });
  return h("form", { class: "inline-form", novalidate: true, onsubmit: (event) => {
    event.preventDefault();
    const value = input.value.trim();
    if (value && !/^[a-z\d](?:[a-z\d]|-(?=[a-z\d])){0,38}$/i.test(value)) { error.textContent = "Nome utente GitHub non valido"; return; }
    error.textContent = "";
    state.github = value;
    save.disabled = true;
    emit("github");
  } }, input, save, error);
}
export const taskProvider = () => select("Provider per compiti di servizio", "tasks",
  [["", "Nessun provider assegnato"], ...PROVIDERS.map((item) => [item.id, item.label])], () => state.tasks.provider,
  (value) => { state.tasks.provider = value; emit("tasks"); });
export const taskLanguage = () => select("Lingua dei compiti di servizio", "tasks", TASK_LANGUAGES, () => state.tasks.language,
  (value) => { state.tasks.language = value; emit("tasks"); });
export function directlinePanel() {
  return live("directline", () => {
    if (state.directline) {
      return h("div", { class: "actions" }, status("ok", "Secret Direct Line salvato sul server."), button("Rimuovi secret", async () => {
        if (!await confirmDialog("Rimuovere il secret Direct Line salvato sul server?", "Rimuovi secret", "danger")) return;
        state.directline = false;
        emit("directline", "providers");
      }, { kind: "danger push-right" }));
    }
    const input = h("input", { type: "password", "aria-label": "Secret Direct Line", placeholder: "Secret Direct Line", autocomplete: "off", required: true });
    return h("form", { class: "inline-form", onsubmit: (event) => {
      event.preventDefault();
      state.directline = true;
      emit("directline", "providers");
    } }, input, button("Salva secret", null, { type: "submit", onclick: null }));
  });
}
export function transferPanel() {
  const message = h("p", { class: "muted", role: "status" }, state.transfer.saved ? "Token configurato." : "Token non configurato.");
  const input = h("input", { type: "password", value: state.transfer.token, placeholder: "Incolla un token oppure generane uno", "aria-label": "Token condiviso", autocomplete: "off", spellcheck: "false" });
  const eye = iconButton("eye", "Mostra", () => {
    const hidden = input.type === "password";
    input.type = hidden ? "text" : "password";
    eye.setAttribute("aria-pressed", String(hidden));
  });
  return h("form", { class: "stack", onsubmit: (event) => {
    event.preventDefault();
    if (!input.value.trim()) return;
    state.transfer = { token: input.value.trim(), saved: true };
    message.textContent = "Impostazioni salvate. Usa lo stesso token sull'altro Bureau.";
    emit("transfer");
  } },
  h("div", { class: "field with-actions" }, input, eye, iconButton("copy", "Copia", () => { input.value && navigator.clipboard?.writeText(input.value).catch(() => {}); })),
  h("div", { class: "actions" },
    button("Genera", () => {
      input.value = [...crypto.getRandomValues(new Uint8Array(24))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
      message.textContent = "Token generato: salvalo e condividilo con l'altro Bureau.";
    }),
    button("Salva", null, { type: "submit", onclick: null, kind: "primary" }),
    button("Test", async () => {
      const host = h("input", { type: "text", placeholder: "hostname:7891", "aria-label": "Hostname del Bureau destinatario" });
      const answer = await dialog((close) => [h("p", null, "Hostname del Bureau destinatario (oppure hostname:porta HTTPS; senza porta usa la predefinita, 7891):"), host,
        h("div", { class: "dialog-actions" }, button("Annulla", () => close("")), button("Test", () => close(host.value.trim() || " "), { kind: "primary" }))]);
      if (!answer) return;
      if (!state.transfer.saved) { message.textContent = "Test non riuscito: Token non configurato."; return; }
      if (!answer.trim()) { message.textContent = "Inserisci l'hostname del Bureau destinatario."; return; }
      message.textContent = "Verifica del destinatario...";
      await wait(1100);
      message.textContent = "Test riuscito: connessione HTTPS, token e protocollo compatibili.";
    })), message,
  note("Solo rete privata fidata: il certificato del destinatario non è verificato; un impostore può intercettare token e chat.", "warn"));
}
const URL_TEXT = location.protocol === "https:" ? location.origin : "https://hostname:7891";
export const httpsControl = () => h("div", { class: "actions" }, h("code", null, URL_TEXT),
  button("Scarica certificato CA", () => toast("Qui partirebbe il download del certificato."), { ico: "download" }));

/* ---------- Contenuti: sistema ---------- */
const NOTES = [
  "Cartella, branch e consumi passano sotto la casella del messaggio.",
  "I worktree separati si avviano da /worktree o dal nome del branch.",
  "Il nome della cartella apre la scelta del progetto.",
  "Aprire una vecchia chat Claude non la riporta più in cima all'elenco.",
];
export function updatePanel() {
  return live("service", () => {
    const { version, next, revision, phase, checked } = state.service;
    const steps = Object.keys(PHASES);
    return h("div", { class: "update" },
      h("div", { class: "update-head" }, h("strong", null, version), next && [icon("next", 18), h("strong", { class: "new" }, next)]),
      h("small", { class: "muted" }, `commit ${revision} · Checkout: main · verificato ${checked}`),
      isBusy() ? h("div", { class: "stack" }, h("div", { class: "steps", "aria-hidden": "true" }, (phase === "restarting" && !next ? ["restarting"] : steps).map((step) =>
        h("i", { class: step === phase ? "now" : steps.indexOf(step) < steps.indexOf(phase) ? "done" : "" }))), h("p", { role: "status" }, PHASES[phase]))
        : [h("div", { class: "actions" }, next && button("Aggiorna e riavvia", applyUpdate, { kind: "primary" }),
          button(phase === "lookup" ? "Verifica aggiornamenti..." : "Verifica aggiornamenti", checkUpdate, { disabled: phase === "lookup", "data-fid": "check" })),
        next ? more(`Note della ${next}`, h("ul", null, NOTES.map((text) => h("li", null, text)))) : h("p", { class: "muted" }, "Nessun aggiornamento disponibile.")]);
  });
}
export const restartControl = () => live("service", () => button(state.service.phase === "restarting" ? "Riavvio di Bureau..." : "Riavvia servizio", restartService, { ico: "restart", disabled: isBusy(), "data-fid": "restart" }));
export const logControl = () => select("Livello dei log", "log", LOG_LEVELS, () => state.log, (value) => { state.log = value; emit("log"); });
export const versionsPanel = (only = null) => live("providers", () => h("div", { class: "versions" },
  COMPONENTS.filter((item) => !only || item[3] === only).map((item) => h("div", { class: "version" }, h("span", null, item[0]), h("code", null, item[1]),
    item[1] !== item[2] && h("small", null, `verificata ${item[2]}`), status(...componentStatus(item))))));
export const languageControl = () => segmented("Lingua dell'istanza", "language", [["it", "Italiano"], ["en", "English"]], () => state.language,
  (value) => { state.language = value; emit("language"); });
export const pushToggle = () => toggle("Notifiche push", "push", () => state.push, (value) => { state.push = value; emit("push"); });
export const pushTest = () => {
  const el = button("Invia push di prova", pushPreview);
  const sync = () => { el.disabled = !state.push; };
  sync();
  on("push", sync, el);
  return el;
};
export const providerToggle = (id) => toggle(provider(id).label, "providers", () => state.providers[id], (value) => setProvider(id, value));
export const claudeToggle = (key, label) => toggle(label, "claude", () => state.claude[key], (value) => { state.claude[key] = value; emit("claude"); });
const claudeOnly = (build) => live("providers", () => build(state.providers.claude));

/* ---------- Voci: ogni impostazione di Bureau, una sola volta ---------- */
export const ITEMS = {
  palette: { title: "Palette e colore accento", words: "tema colori scuro chiaro accento", build: () => [
    paletteChoices(), row("Colore accento personalizzato", accentControl())] },
  background: { title: "Sfondo e superfici in vetro", words: "foto immagine sfocatura intensità wallpaper", build: () => [
    backgroundChoices(), h("div", { class: "sliders" }, slider("Vetro", "blur", 0, 32, " px"), slider("Intensità sfondo", "intensity", 0, 100, "%"))] },
  animation: { title: "Animazioni", words: "movimento transizioni", build: () => animationChoices() },
  watermark: { title: "Logo in filigrana", words: "watermark opacità", build: () => [
    row("Mostra il logo in filigrana", toggle("Mostra il logo in filigrana", "theme", () => state.theme.watermark, (watermark) => setTheme({ watermark }))),
    slider("Opacità filigrana", "wmOpacity", 1, 10, "%")] },
  language: { title: "Lingua dell'istanza", words: "italiano english inglese", build: () => languageControl() },
  push: { title: "Notifiche push", words: "avvisi telefono schermata di blocco", build: () => [
    row("Attive su questo dispositivo", pushToggle(), { note: "Quando termina un lavoro o un agente ti fa una domanda, anche ad app chiusa. Cartella, titolo e anteprima possono comparire sulla schermata di blocco." }),
    h("div", { class: "actions" }, pushTest())] },
  providers: { title: "Agenti attivi", words: "provider copilot claude codex antigravity studio attiva disattiva", build: () => h("div", { class: "list" }, PROVIDERS.map((item) =>
    h("div", { class: "list-item" }, h("div", { class: "list-line" }, agentIcon(item.id, 20),
      h("div", { class: "list-open" }, h("strong", null, item.label), live(["providers", "directline"], () => providerState(item.id)[1], "span", { class: "" })), providerToggle(item.id))))) },
  claudeBrowser: { title: "Claude nel browser", words: "chrome edge estensione siti", build: () => claudeOnly(() => row("Consenti a Claude di usare il browser", claudeToggle("browser", "Consenti a Claude di usare il browser"),
    { note: "Usa Chrome o Edge del computer che ospita Bureau, con i tuoi accessi. In Agent e Auto può agire sui siti senza chiedere conferma. Richiede l'estensione Claude in Chrome." })) },
  claudeSuggestions: { title: "Suggerimenti di Claude", words: "prossimo messaggio prompt", build: () => row("Suggerisci il prossimo messaggio", claudeToggle("suggestions", "Suggerisci il prossimo messaggio"),
    { note: "Ogni suggerimento consuma una piccola parte dei limiti d'uso." }) },
  directline: { title: "Secret Direct Line", words: "copilot studio segreto chiave", build: () => [directlinePanel(), note("Viene cifrato sul server e non viene mai mostrato di nuovo.")] },
  usage: { title: "Consumi", words: "statistiche limiti crediti quota token prezzi", build: () => h("div", { class: "usage-all" }, PROVIDERS.filter((item) => hasUsage(item.id)).map((item) =>
    h("section", null, h("h4", null, agentIcon(item.id, 16), item.short), usagePanel(item.id)))) },
  compare: { title: "Confronto funzionalità", words: "tabella modalità capacità", build: () => comparePanel() },
  mcp: { title: "Server MCP", words: "strumenti http stdio json", build: () => mcpPanel() },
  skills: { title: "Skill e plugin", words: "copilot aggiungi skill.md", build: () => [note("Valgono per le sessioni future di Copilot, anche fuori da Bureau."), skillsPanel()] },
  tasks: { title: "Titoli, commit e note di release", words: "autoname provider compiti di servizio", build: () => [
    row("Provider", taskProvider()), row("Lingua dei compiti di servizio", taskLanguage())] },
  github: { title: "Account GitHub predefinito", words: "git commit push utente", build: () => [
    note("Per /git commit e /git push, se il proprietario del remoto non è un account autenticato in gh."), githubControl()] },
  https: { title: "HTTPS e installazione", words: "certificato ca tls url", build: () => [httpsControl(), note("Scarica la CA per fidarti del certificato HTTPS su questo dispositivo.")] },
  transfer: { title: "Trasferimento chat tra Bureau", words: "token istanza invio", build: () => transferPanel() },
  logout: { title: "Disconnetti da Bureau", words: "esci logout sessione", build: () => button("Disconnetti da Bureau", logout, { ico: "exit", kind: "danger" }) },
  updates: { title: "Aggiornamenti Bureau", words: "versione release note", build: () => updatePanel() },
  restart: { title: "Riavvio servizio", words: "systemd backend", build: () => row("Applica gli aggiornamenti del backend", restartControl()) },
  log: { title: "Log di sistema", words: "errori avvisi livello", build: () => row("Livello dei log", logControl()) },
  versions: { title: "Versioni e compatibilità", words: "cli sdk componenti", build: () => versionsPanel() },
  tour: { title: "Guida", words: "tour interattiva", build: () => button("Avvia la guida interattiva", startTour, { ico: "book" }) },
};
export function item(id) {
  return h("div", { class: `item item-${id}`, "data-item": id }, ITEMS[id].build());
}
export function searchItems(query) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  return Object.entries(ITEMS).filter(([, entry]) => words.every((word) => `${entry.title} ${entry.words}`.toLowerCase().includes(word))).map(([id]) => id);
}

/* ---------- Cornice: barra dei mockup e finestra di Bureau ---------- */
const MOCKUPS = [
  ["a-indice", "A", "Indice"], ["b-squadra", "B", "Squadra"], ["c-schema", "C", "Schema"],
  ["d-parole", "D", "In parole"], ["e-pannello", "E", "Sopra la chat"],
];
export const brand = () => h("div", { class: "brand" }, h("img", { src: "../Bureau%20Logo%20Small.png", width: 34, height: 34, alt: "" }),
  h("div", null, h("strong", null, "Bureau"), h("span", null, `@${location.hostname || "hostname"}`)));
export function chatSidebar({ onSettings = null } = {}) {
  const chats = [["bureau", [["Impostazioni da ripensare", "claude", true], ["Test HTTP su socket", "codex"], ["Note di release", "copilot"]]],
    ["casa", [["Backup del NAS", "claude"], ["Script per i sensori", "copilot"]]]];
  return h("aside", { class: "sidebar" }, brand(),
    h("div", { class: "side-actions" },
      h("span", { class: "side-new" }, icon("plus", 17), "Nuova chat"), h("span", null, icon("search", 17), "Cerca"), h("span", null, icon("clock", 17), "Pianificate"),
      h("button", { type: "button", class: "is-active", onclick: onSettings }, icon("cog", 17), "Impostazioni")),
    h("div", { class: "side-chats" }, chats.map(([folder, items]) => [h("div", { class: "side-folder" }, icon("down", 13), folder),
      items.map(([title, id, active]) => h("div", { class: `side-chat ${active ? "active" : ""}` }, agentIcon(id, 13), h("span", null, title)))])));
}
export function mount(id, app) {
  const current = MOCKUPS.find(([name]) => name === id);
  document.title = `${current[1]} · ${current[2]} · mockup impostazioni`;
  document.body.append(
    h("nav", { class: "mock-strip", "aria-label": "Mockup" }, h("span", null, "Mockup"), MOCKUPS.map(([name, letter, title]) =>
      h("a", { href: `./${name}.html`, "aria-current": name === id ? "page" : null, "aria-label": `${letter} ${title}` }, h("b", null, letter), h("em", null, title))),
    h("button", { type: "button", onclick: resetState }, "Azzera")),
    h("div", { id: "wallpaper", class: "wallpaper", "aria-hidden": "true" }), app);
  applyTheme();
  document.documentElement.dataset.ready = "true";
}
