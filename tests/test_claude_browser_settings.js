const assert = require("node:assert/strict");

(async () => {
  const { createClaudeBrowserSettings } = await import("../static/modules/claude-browser-settings.js");
  const elements = {
    claudeBrowserToggle: { addEventListener(_name, handler) { this.change = handler; } },
    claudeBrowserStatus: { textContent: "" },
  };
  const { claudeBrowserToggle: toggle, claudeBrowserStatus: status } = elements;
  const calls = [];
  let fail = false;
  const { loadClaudeBrowserSettings } = createClaudeBrowserSettings({
    document: { getElementById: (id) => elements[id] },
    window: { bureauI18n: { t: (key, { error }) => `${key}:${error}` } },
    jsonRequest: async (url, method, body) => {
      calls.push([url, method, body]);
      if (fail) throw new Error("no");
      return { enabled: body?.enabled ?? false };
    },
  });
  await loadClaudeBrowserSettings();
  assert.deepEqual([toggle.checked, toggle.disabled], [false, false]);
  toggle.checked = true;
  await toggle.change();
  assert.deepEqual(calls.at(-1), ["/api/claude/browser", "PUT", { enabled: true }]);
  assert.equal(toggle.checked, true);
  fail = true;
  toggle.checked = false;
  await toggle.change();
  assert.deepEqual([toggle.checked, toggle.disabled], [true, false]);
  assert.equal(status.textContent, "settings.claudeBrowser.error:no");
  console.log("Claude nel browser: lettura, salvataggio e ripristino in caso di errore");
})().catch((error) => { console.error(error); process.exitCode = 1; });
