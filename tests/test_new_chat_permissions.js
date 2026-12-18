const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

(async () => {
  const { createChatPermissions } = await import("../static/modules/chat-permissions.js");
  const modes = [{ value: "agent" }, { value: "agent" }];
  let lastPermissionMode = "agent";
  const permissions = createChatPermissions({
    permissionModeSelects: modes,
    setLastPermissionMode: (mode) => { lastPermissionMode = mode; },
  });

  permissions.prepareNewChatPermissions();
  assert.deepEqual(permissions.selectedPermissions(), ["all"]);
  assert.deepEqual(modes.map((select) => select.value), ["agent", "agent"]);
  modes[0].value = "autopilot";
  permissions.prepareNewChatPermissions();
  assert.deepEqual(permissions.selectedPermissions(), ["all"]);
  assert.equal(lastPermissionMode, "autopilot");
  assert.deepEqual(modes.map((select) => select.value), ["autopilot", "autopilot"]);
  permissions.syncPermissions([]);
  assert.equal(lastPermissionMode, "ask");
  assert.deepEqual(permissions.selectedPermissions(), []);

  const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
  assert.match(html, /<select id="providerSelect" aria-label="Provider" data-i18n-attr="aria-label=provider.label" disabled><\/select>/);
  assert.match(html, /<select data-permission-mode disabled><\/select>/);
  console.log("Nuova chat: modalità provider generate dal catalogo");
})().catch((error) => { console.error(error); process.exitCode = 1; });
