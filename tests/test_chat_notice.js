const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../static/app.js"), "utf8").replace(/\r\n/g, "\n");
const html = fs.readFileSync(path.join(__dirname, "../static/index.html"), "utf8");
function section(start, end) {
  const from = source.indexOf(start);
  const to = source.indexOf(end, from);
  assert(from >= 0 && to > from, `${start} not found`);
  return source.slice(from, to);
}

(async () => {
  assert.match(html, /id="chatNoticeClose"[^>]*data-i18n-attr="aria-label=common\.close"/);
  const { showChatNotice } = await import("../static/modules/chat-notice.js");
  const chatNotice = { textContent: "", hidden: true, classList: { toggle() {} } };
  let close;
  const context = vm.createContext({
    showChatNotice, chatNotice, currentChatId: "moved",
    document: { getElementById: () => ({ addEventListener: (_name, handler) => { close = handler; } }) },
    window: { bureauI18n: { t: (key, { error }) => `${key}: ${error}` } },
    chatBranches: new Map(), chatBranchDirty: new Map(), chatCwdNames: new Map(),
    renderChatUsage() {}, inspectorPanel: { hidden: true },
    jsonRequest: async () => { throw new Error("missing directory"); },
  });
  vm.runInContext(section("function showNotice(", "function syncChatFeatures("), context);
  vm.runInContext(section("async function loadChatBranch(", "const { autoResize"), context);

  await context.loadChatBranch("moved");
  assert.equal(chatNotice.hidden, false);
  assert.match(chatNotice.textContent, /missing directory/);
  close();
  assert.equal(chatNotice.hidden, true);

  await context.loadChatBranch("moved");
  context.clearBranchNotice();
  assert.equal(chatNotice.hidden, true, "The branch error must not follow another chat");

  await context.loadChatBranch("moved");
  context.showNotice("other error");
  context.clearBranchNotice();
  assert.equal(chatNotice.textContent, "other error", "Unrelated notices must be kept");

  const openChat = section("async function openChat(", "showSettings(false, false);");
  assert.match(openChat, /currentChatId = chatId;\n  clearBranchNotice\(\);/);
  console.log("Notices: dismissal and per-chat branch errors verified.");
})().catch((error) => { console.error(error); process.exitCode = 1; });
