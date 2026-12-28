const assert = require("node:assert/strict");
function element() {
  return {
    dataset: {}, textContent: "", disabled: false, listeners: {}, open: false,
    addEventListener(name, callback) { this.listeners[name] = callback; },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
    replaceChildren() {},
    showModal() { this.open = true; },
    close() { this.open = false; },
  };
}
const picker = element();
const select = element();
const cancel = element();
const title = element();
const status = element();
const current = element();
const noticeClasses = new Set();
const notice = {
  textContent: "", hidden: true,
  classList: {
    toggle(name, enabled) {
      if (enabled) noticeClasses.add(name);
      else noticeClasses.delete(name);
    },
  },
};
const requests = [];
const browsed = [];
const opened = [];
let failCopy = false;
let failBrowse = false;
let canChange = true;
const startedIn = [];
let sendWarning = "";
const context = {
  window: { bureauI18n: { t: (key) => ({
    "directory.copy_title": "Scegli la cartella della copia",
    "directory.copy_select": "Copia in questa directory",
    "directory.title": "Scegli progetto",
    "directory.select": "Usa questa directory",
    "chat.transfer.sent": `Chat inviata a ${"bureau.example"}.`,
  })[key] || key } },
  URLSearchParams,
  currentChatId: "other-chat",
  pendingChatId: null,
  currentChatProvider: "cli",
  pendingChatProvider: "cli",
  providerSelect: { value: "cli" },
  providerSupports: () => true,
  directoryPicker: picker,
  directoryPickerSelect: select,
  directoryPickerCancel: cancel,
  directoryPickerStatus: status,
  directoryPickerCurrent: current,
  directoryPickerRoots: element(),
  directoryPickerParent: element(),
  directoryPickerList: element(),
  chatNotice: notice,
  document: { getElementById: () => title },
  chatCwdNames: new Map(),
  directoryName: (directory) => directory.split("/").at(-1),
  renderChatUsage() {},
  async openChat(id) {
    opened.push(id);
    context.currentChatId = id;
    return true;
  },
  async loadChatList() {},
  async fetch(url) {
    browsed.push(url);
    if (failBrowse) throw new Error("Navigazione non disponibile");
    return { ok: true, status: 200 };
  },
  async readApiResponse() {
    return { current: "/projects/bureau", parent: "/projects", roots: [], directories: [], can_change: canChange };
  },
  async jsonRequest(url, method, data) {
    requests.push({ url, method, data });
    if (failCopy) throw new Error("Copia non disponibile");
    if (url.endsWith("/send") && sendWarning) return { warning: sendWarning };
    return url === "/api/command" ? { cwd: data.command.slice(5) } : { chat_id: "copied" };
  },
};

(async () => {
  const { createDirectoryPicker } = await import("../static/modules/directory-picker.js");
  const { createChatTransferActions } = await import("../static/modules/chat-transfer-actions.js");
  const { showChatNotice } = await import("../static/modules/chat-notice.js");
  context.showNotice = (message, success) => showChatNotice(notice, message, success);
  Object.assign(context, createDirectoryPicker({
    ...context,
    getCurrentChatId: () => context.currentChatId,
    getPendingChatId: () => context.pendingChatId,
    getCurrentChatProvider: () => context.currentChatProvider,
    getPendingChatProvider: () => context.pendingChatProvider,
    copyChat: (...args) => context.copyChat(...args),
    refreshInspector() {},
    setInBureauDirectory() {},
    startChatInDirectory: async (directory) => { startedIn.push(directory); },
  }));
  let destination = { other: true };
  Object.assign(context, createChatTransferActions({
    ...context, getCurrentChatId: () => context.currentChatId,
    pickCopyDestination: async () => destination,
  }));
  await context.copyChat("source");
  assert.equal(picker.open, true);
  assert.equal(picker.dataset.chatId, "source");
  assert.equal(picker.dataset.action, "copy");
  assert.equal(title.textContent, "Scegli la cartella della copia");
  assert.equal(select.textContent, "Copia in questa directory");
  assert.match(browsed.at(-1), /chat_id=source/);
  assert.equal(new URLSearchParams(browsed.at(-1).split("?")[1]).has("path"), false);
  assert.equal(picker.dataset.currentPath, "/projects/bureau");
  assert.equal(current.contentEditable, "plaintext-only");
  assert.equal(current.textContent, "/projects/bureau");
  assert.deepEqual(opened, ["source"]);
  assert.equal(requests.length, 0);

  current.textContent = "  /outside roots/bureau-ui  ";
  current.listeners.input();
  context.currentChatId = "another-chat";
  failCopy = true;
  await select.listeners.click();
  assert.equal(status.textContent, "Copia non disponibile");
  assert.equal(picker.open, true);
  assert.equal(select.disabled, false);
  assert.equal(requests.at(-1).url, "/api/chats/source/copy");
  failCopy = false;
  await select.listeners.click();
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1))), {
    url: "/api/chats/source/copy", method: "POST", data: { cwd: "/outside roots/bureau-ui" },
  });
  assert.equal(picker.open, false);
  assert.equal(opened.at(-1), "copied");
  assert.equal(requests.some((request) => request.url === "/api/command"), false);

  await context.sendChatToBureau("source", "bureau.example");
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1))), {
    url: "/api/chats/source/send", method: "POST", data: { host: "bureau.example" },
  });
  assert.equal(notice.textContent, "Chat inviata a bureau.example.");
  assert.equal(notice.hidden, false);
  assert.equal(noticeClasses.has("is-success"), true);

  const recipient = " [2001:db8::1]:8443 ";
  context.window.bureauDialog = { prompt: async () => recipient };
  await context.sendChatToBureau("source");
  assert.deepEqual(requests.at(-1).data, { host: "2001:db8::1", port: "8443" });

  sendWarning = "Invio completato, ma la copia temporanea non è stata rimossa";
  await context.sendChatToBureau("source", "bureau.example");
  assert.equal(notice.textContent, sendWarning);
  assert.equal(noticeClasses.has("is-success"), false);
  sendWarning = "";
  await context.sendChatToBureau("source", "bureau.example");
  context.showNotice("Invio fallito");
  assert.equal(noticeClasses.has("is-success"), false);
  context.showNotice("");
  assert.equal(notice.hidden, true);

  await context.copyChat("source");
  const count = requests.length;
  cancel.listeners.click();
  assert.equal(picker.open, false);
  assert.equal(requests.length, count);

  await context.openDirectoryPicker();
  assert.equal(picker.dataset.action, "cwd");
  assert.equal(current.contentEditable, "false");
  assert.equal(title.textContent, "Scegli progetto");
  assert.equal(select.textContent, "Usa questa directory");
  assert.equal(new URLSearchParams(browsed.at(-1).split("?")[1]).has("path"), false);
  assert.equal(picker.dataset.currentPath, "/projects/bureau");
  await select.listeners.click();
  assert.equal(requests.at(-1).url, "/api/command");
  assert.equal(requests.at(-1).data.command, "/cwd /projects/bureau");
  assert.equal(context.chatCwdNames.get("source"), "bureau");
  assert.equal(picker.open, false);

  // Una chat che non può cambiare directory ne apre una nuova; la copia resta tale.
  canChange = false;
  const commands = requests.length;
  await context.openDirectoryPicker();
  assert.equal(select.textContent, "directory.new_chat_select");
  await select.listeners.click();
  assert.deepEqual([startedIn, requests.length, picker.open], [["/projects/bureau"], commands, false]);
  await context.copyChat("source");
  assert.equal(select.textContent, "Copia in questa directory");
  canChange = true;
  await context.openDirectoryPicker();
  assert.equal(select.textContent, "Usa questa directory");

  await context.copyChat("source");
  assert.equal(picker.dataset.currentPath, "/projects/bureau");
  assert.equal(select.disabled, false);
  current.textContent = "  ";
  current.listeners.input();
  assert.equal(select.disabled, true);
  current.textContent = "../bureau-ui";
  current.listeners.input();
  assert.equal(select.disabled, false);
  let prevented = false;
  select.click = () => { select.clicked = true; };
  current.listeners.keydown({ key: "Enter", preventDefault() { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(select.clicked, true);
  await select.listeners.click();
  assert.equal(requests.at(-1).url, "/api/chats/source/copy");
  assert.equal(requests.at(-1).data.cwd, "../bureau-ui");
  assert.equal(picker.open, false);

  failBrowse = true;
  await context.copyChat("source");
  assert.equal(current.textContent, "");
  assert.equal(status.textContent, "Navigazione non disponibile");
  assert.equal(current.contentEditable, "plaintext-only");
  current.textContent = "/accessibile";
  current.listeners.input();
  await select.listeners.click();
  assert.equal(requests.at(-1).data.cwd, "/accessibile");
  assert.equal(picker.open, false);

  const countBefore = requests.length;
  destination = null;
  await context.copyChat("source");
  assert.equal(requests.length, countBefore);
  assert.equal(picker.open, false);

  destination = { cwd: "/projects/known" };
  await context.copyChat("source");
  assert.deepEqual(JSON.parse(JSON.stringify(requests.at(-1))), {
    url: "/api/chats/source/copy", method: "POST", data: { cwd: "/projects/known" },
  });
  assert.equal(picker.open, false);

  console.log("Selettore /cwd, copia e invio chat: flussi ed errori verificati");
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
