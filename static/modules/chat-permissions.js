export function createChatPermissions({ permissionModeSelects, setLastPermissionMode }) {
  function selectedPermissions() {
    const selectedMode = permissionModeSelects[0]?.value || "agent";
    if (["agent", "autopilot", "plan", "accept_edits", "auto"].includes(selectedMode)) return ["all"];
    return [];
  }

  function syncPermissions(mode = "agent") {
    setLastPermissionMode(mode);
    permissionModeSelects.forEach((select) => { select.value = mode; });
  }

  return { selectedPermissions, syncPermissions };
}
