const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
assert.doesNotMatch(html, /id="notificationToggle"|id="notificationTest"|id="notificationStatus"/);
assert.match(html, /id="pushNotificationToggle"/);
assert.match(html, /id="pushNotificationTest"/);
console.log("Notifiche: mantenute solo le impostazioni e le prove push");
