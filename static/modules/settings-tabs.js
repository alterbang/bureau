export function initializeSettingsTabs(document) {
const ids = ["generalSettings", "themesSettings", "providersSettings", "guideSettings"];
const settingsTabs = ids.map((id) => document.getElementById(`${id}Tab`));
function setSettingsTab(tab) {
  for (const [index, item] of settingsTabs.entries()) {
    const selected = item === tab;
    item.setAttribute("aria-selected", String(selected));
    item.tabIndex = selected ? 0 : -1;
    document.getElementById(`${ids[index]}Panel`).hidden = !selected;
  }
}

for (const [index, tab] of settingsTabs.entries()) {
  tab.addEventListener("click", () => setSettingsTab(tab));
  tab.addEventListener("keydown", (event) => {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft" || event.key === "Home" || event.key === "End") {
      event.preventDefault();
      const nextTab = event.key === "Home" ? settingsTabs[0]
        : event.key === "End" ? settingsTabs.at(-1)
          : settingsTabs[(index + (event.key === "ArrowRight" ? 1 : -1) + settingsTabs.length) % settingsTabs.length];
      setSettingsTab(nextTab);
      nextTab.focus();
    }
  });
}


  return { setSettingsTab };
}
