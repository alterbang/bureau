const assert = require("node:assert/strict");
async function main() {
const context = await import("../static/modules/sidebar-gestures.js");

assert.equal(context.isSidebarCloseSwipe(180, 100, 90, 108), true);
assert.equal(context.isSidebarCloseSwipe(180, 100, 110, 180), false);
assert.equal(context.isSidebarCloseSwipe(180, 100, 130, 102), false);
assert.equal(context.isSidebarCloseSwipe(180, 100, 260, 104), false);

const sidebar = { contains: (target) => target === "sidebar" };
const menuButton = { contains: (target) => target === "menu" };
assert.equal(context.isSidebarOutsideTap("chat", true, true, sidebar, menuButton), true);
assert.equal(context.isSidebarOutsideTap("sidebar", true, true, sidebar, menuButton), false);
assert.equal(context.isSidebarOutsideTap("menu", true, true, sidebar, menuButton), false);
assert.equal(context.isSidebarOutsideTap("chat", false, true, sidebar, menuButton), false);
assert.equal(context.isSidebarOutsideTap("chat", true, false, sidebar, menuButton), false);

console.log("Sidebar: swipe e tap esterno chiudono solo su mobile quando aperta");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
