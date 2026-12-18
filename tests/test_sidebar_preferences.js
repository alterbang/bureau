const assert = require("node:assert/strict");

async function main() {
  const { createSidebarResize } = await import("../static/modules/sidebar-resize.js");
  let storedWidth = "600";
  const sidebar = { style: { width: "" }, addEventListener() {} };
  const resize = createSidebarResize({
    sidebar,
    inspectorPanel: { addEventListener() {} },
    sidebarWidthIndicator: {},
    inspectorWidthIndicator: {},
    mobileLayout: { matches: false },
    inspectorDesktopLayout: { matches: true },
    sidebarKey: "copilot-sidebar-width",
    inspectorKey: "bureau-inspector-width",
    localStorage: {
      getItem: () => storedWidth,
      setItem: (_key, value) => { storedWidth = value; },
    },
    window: {
      innerWidth: 800,
      getComputedStyle: () => ({ width: "350px" }),
      addEventListener() {},
    },
    ResizeObserver: class { observe() {} },
    showNotice: (message) => { throw new Error(message); },
    i18n: { t: (key) => key },
  });
  resize.restoreSidebarWidth();
  assert.equal(sidebar.style.width, "400px");
  storedWidth = "140";
  sidebar.style.width = "";
  resize.restoreSidebarWidth();
  assert.equal(sidebar.style.width, "");
  resize.persistSidebarWidth();
  assert.equal(storedWidth, "350");
  console.log("Sidebar: larghezza desktop ripristinata entro il limite e salvata");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
