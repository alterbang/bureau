export function createChatPermissions({ permissionModeSelects, setLastPermissionMode }) {
  function selectedPermissions() {
    const selectedMode = permissionModeSelects[0]?.value || "agent";
    if (["agent", "autopilot", "plan"].includes(selectedMode)) return ["all"];
    return [];
  }

  function syncPermissions(permissions, mode = null) {
    const selectedMode = ["autopilot", "plan"].includes(mode) ? mode
      : permissions.includes("all") ? "agent" : "ask";
    setLastPermissionMode(selectedMode);
    permissionModeSelects.forEach((select) => { select.value = selectedMode; });
  }

  function prepareNewChatPermissions() {
    syncPermissions(selectedPermissions(), permissionModeSelects[0]?.value);
  }

  return { selectedPermissions, syncPermissions, prepareNewChatPermissions };
}
