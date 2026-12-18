export function createSidebarResize({
  sidebar, inspectorPanel, sidebarWidthIndicator, inspectorWidthIndicator,
  mobileLayout, inspectorDesktopLayout, localStorage, window, ResizeObserver,
  showNotice, i18n, sidebarKey, inspectorKey,
}) {
  function restoreSidebarWidth() {
    try {
      const width = Number.parseFloat(localStorage.getItem(sidebarKey));
      if (Number.isFinite(width) && width >= 180) {
        sidebar.style.width = `${Math.min(width, window.innerWidth * 0.5)}px`;
      }
    } catch (error) {
      showNotice(i18n.t("sidebar.width.readError", { error: error.message }));
    }
  }

  function persistSidebarWidth() {
    const width = Number.parseFloat(window.getComputedStyle(sidebar).width);
    if (!Number.isFinite(width) || width < 180) return;
    try {
      localStorage.setItem(sidebarKey, String(width));
    } catch (error) {
      showNotice(i18n.t("sidebar.width.saveError", { error: error.message }));
    }
  }

  function syncInspectorWidth() {
    if (!inspectorDesktopLayout.matches) {
      inspectorPanel.style.removeProperty("width");
      return;
    }
    try {
      const width = Number.parseFloat(localStorage.getItem(inspectorKey));
      if (Number.isFinite(width) && width >= 180) {
        inspectorPanel.style.width = `${Math.min(width, window.innerWidth * 0.5)}px`;
      }
    } catch (error) {
      showNotice(i18n.t("inspector.width.readError", { error: error.message }));
    }
  }

  function persistInspectorWidth() {
    const width = Number.parseFloat(window.getComputedStyle(inspectorPanel).width);
    if (!Number.isFinite(width) || width < 180) return;
    try {
      localStorage.setItem(inspectorKey, String(width));
    } catch (error) {
      showNotice(i18n.t("inspector.width.saveError", { error: error.message }));
    }
  }

  let sidebarResizeStartWidth = null;
  let inspectorResizeStartWidth = null;
  function showSidebarWidth(panel, indicator) {
    indicator.textContent = `${Math.round(panel.getBoundingClientRect().width)} px`;
    indicator.hidden = false;
  }

  const sidebarWidthObserver = new ResizeObserver(() => {
    if (sidebarResizeStartWidth !== null) showSidebarWidth(sidebar, sidebarWidthIndicator);
    if (inspectorResizeStartWidth !== null) showSidebarWidth(inspectorPanel, inspectorWidthIndicator);
  });
  sidebarWidthObserver.observe(sidebar);
  sidebarWidthObserver.observe(inspectorPanel);

  sidebar.addEventListener("pointerdown", (event) => {
    if (mobileLayout.matches || event.button !== 0) return;
    const bounds = sidebar.getBoundingClientRect();
    if (event.clientX >= bounds.right - 16 && event.clientY >= bounds.bottom - 16) {
      sidebarResizeStartWidth = Number.parseFloat(window.getComputedStyle(sidebar).width);
      showSidebarWidth(sidebar, sidebarWidthIndicator);
    } else {
      sidebarResizeStartWidth = null;
    }
  });
  inspectorPanel.addEventListener("pointerdown", (event) => {
    if (!inspectorDesktopLayout.matches || event.button !== 0) return;
    const bounds = inspectorPanel.getBoundingClientRect();
    if (event.clientX <= bounds.left + 16 && event.clientY >= bounds.bottom - 16) {
      inspectorResizeStartWidth = Number.parseFloat(window.getComputedStyle(inspectorPanel).width);
      showSidebarWidth(inspectorPanel, inspectorWidthIndicator);
    } else {
      inspectorResizeStartWidth = null;
    }
  });
  window.addEventListener("pointerup", () => {
    sidebarWidthIndicator.hidden = true;
    inspectorWidthIndicator.hidden = true;
    if (sidebarResizeStartWidth !== null) {
      const initialWidth = sidebarResizeStartWidth;
      sidebarResizeStartWidth = null;
      const width = Number.parseFloat(window.getComputedStyle(sidebar).width);
      if (!mobileLayout.matches && Number.isFinite(width) && Math.abs(width - initialWidth) > 1) {
        persistSidebarWidth();
      }
    }
    if (inspectorResizeStartWidth !== null) {
      const initialWidth = inspectorResizeStartWidth;
      inspectorResizeStartWidth = null;
      const width = Number.parseFloat(window.getComputedStyle(inspectorPanel).width);
      if (inspectorDesktopLayout.matches && Number.isFinite(width)
        && Math.abs(width - initialWidth) > 1) {
        persistInspectorWidth();
      }
    }
  });
  function cancelSidebarResize() {
    sidebarResizeStartWidth = null;
    inspectorResizeStartWidth = null;
    sidebarWidthIndicator.hidden = true;
    inspectorWidthIndicator.hidden = true;
  }
  window.addEventListener("blur", cancelSidebarResize);

  return { restoreSidebarWidth, persistSidebarWidth, syncInspectorWidth, cancelSidebarResize };
}
