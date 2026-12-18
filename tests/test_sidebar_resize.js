const assert = require("node:assert/strict");
async function main() {
const { createSidebarResize } = await import("../static/modules/sidebar-resize.js");

function panel(left, width) {
  return {
    width,
    style: { width: "", removeProperty() { this.width = ""; } },
    listeners: {},
    addEventListener(type, fn) { this.listeners[type] = fn; },
    getBoundingClientRect() { return { left, right: left + this.width, bottom: 800, width: this.width }; },
  };
}
const sidebar = panel(0, 236);
const inspectorPanel = panel(914, 286);
const sidebarWidthIndicator = { hidden: true };
const inspectorWidthIndicator = { hidden: true };
const stored = new Map();
const handlers = {};
let observer;
const context = {
  sidebar, inspectorPanel, sidebarWidthIndicator, inspectorWidthIndicator,
  mobileLayout: { matches: false },
  inspectorDesktopLayout: { matches: true },
  sidebarKey: "copilot-sidebar-width",
  inspectorKey: "bureau-inspector-width",
  localStorage: {
    getItem: (key) => stored.get(key),
    setItem: (key, value) => stored.set(key, value),
  },
  window: {
    innerWidth: 1200,
    getComputedStyle: (element) => ({ width: `${element.width}px` }),
    addEventListener: (type, fn) => { handlers[type] = fn; },
  },
  ResizeObserver: class {
    constructor(callback) { observer = callback; }
    observe() {}
  },
  showNotice: (message) => { throw new Error(message); },
  i18n: { t: (key) => key },
};
const resize = createSidebarResize(context);

sidebar.listeners.pointerdown({ button: 0, clientX: 234, clientY: 798 });
assert.equal(sidebarWidthIndicator.textContent, "236 px");
sidebar.width = 352;
observer();
assert.equal(sidebarWidthIndicator.textContent, "352 px");
handlers.pointerup();
assert.equal(sidebarWidthIndicator.hidden, true);
assert.equal(stored.get("copilot-sidebar-width"), "352");

inspectorPanel.listeners.pointerdown({ button: 0, clientX: 916, clientY: 798 });
assert.equal(inspectorWidthIndicator.textContent, "286 px");
inspectorPanel.width = 410;
observer();
assert.equal(inspectorWidthIndicator.textContent, "410 px");
handlers.pointerup();
assert.equal(inspectorWidthIndicator.hidden, true);
assert.equal(stored.get("bureau-inspector-width"), "410");

context.inspectorDesktopLayout.matches = false;
resize.syncInspectorWidth();
assert.equal(inspectorPanel.style.width, "");
context.inspectorDesktopLayout.matches = true;
stored.set("bureau-inspector-width", "900");
resize.syncInspectorWidth();
assert.equal(inspectorPanel.style.width, "600px");

sidebar.listeners.pointerdown({ button: 0, clientX: 100, clientY: 200 });
assert.equal(sidebarWidthIndicator.hidden, true);
sidebar.listeners.pointerdown({ button: 0, clientX: 350, clientY: 798 });
sidebar.width = 400;
resize.cancelSidebarResize();
handlers.pointerup();
assert.equal(sidebarWidthIndicator.hidden, true);
assert.equal(stored.get("copilot-sidebar-width"), "352");
console.log("Ridimensionamento sidebar: indicatori, salvataggio e breakpoint verificati");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
