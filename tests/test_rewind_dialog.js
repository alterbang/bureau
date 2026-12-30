const assert = require("node:assert/strict");

class Element {
  constructor(value = "") {
    this.value = value;
    this.disabled = false;
    this.checked = false;
    this.hidden = false;
    this.textContent = "";
    this.handlers = {};
  }
  addEventListener(name, callback) { this.handlers[name] = callback; }
  replaceChildren() {}
  append() {}
  focus() {}
}

(async () => {
  const { createRewindDialog } = await import("../static/modules/rewind-dialog.js");
  const conversation = new Element("conversation");
  const files = new Element("conversation-and-files");
  conversation.checked = true;
  const modes = new Element();
  const dialog = new Element();
  dialog.open = false;
  dialog.querySelectorAll = () => [conversation, files];
  dialog.querySelector = (selector) => selector === "#rewindModes"
    ? modes : [conversation, files].find((radio) => radio.checked);
  dialog.showModal = () => { dialog.open = true; };
  dialog.close = () => { dialog.open = false; dialog.handlers.close(); };
  const previewRequests = [];
  let filesAvailable = true;
  let canOpenChat = true;
  const notices = [];
  const storage = new Map();
  const context = {
    rewindDialog: dialog, rewindFilesMode: files,
    rewindPrompt: new Element(), rewindWarning: new Element(),
    rewindFilePreview: new Element(), rewindStatus: new Element(),
    rewindApply: new Element(), rewindVerify: new Element(), rewindCancel: new Element(),
    currentChatId: "chat-1",
    input: { value: "" }, attachedFiles: [],
    document: { createElement: () => new Element() },
    sessionStorage: {
      getItem: (key) => storage.get(key) || null,
      setItem: (key, value) => storage.set(key, value),
      removeItem: (key) => storage.delete(key),
    },
    jsonRequest: async (_url, _method, body) => {
      previewRequests.push(body.mode);
      return {
        prompt: "Prompt", warning_key: "rewind.warning.preview", revision: "revision",
        files_available: filesAvailable, files: { files: [], file_count: 0 }, fork: !filesAvailable,
      };
    },
    loadChatList: async () => {},
    openChat: async (chatId) => {
      if (!canOpenChat) return false;
      context.currentChatId = chatId;
      return true;
    },
    refreshChatMessages: async () => {},
    renderAttachmentPreviews: () => {},
    attachmentPicker: {}, attachmentBtn: { setAttribute() {} }, autoResize() {},
    showNotice: (message) => notices.push(message),
    window: { bureauI18n: { t: (key) => key } },
  };
  Object.assign(context, createRewindDialog({
    ...context,
    getCurrentChatId: () => context.currentChatId,
    getAttachedFiles: () => context.attachedFiles,
    setAttachedFiles: (files) => { context.attachedFiles = files; },
  }));

  await context.showChatRewindDialog("chat-1", "event-1", null);
  assert.equal(conversation.checked, true);
  assert.equal(conversation.disabled, false);
  assert.equal(files.disabled, false);
  context.setRewindInFlight(true);
  assert.equal(conversation.disabled, true);
  assert.equal(files.disabled, true);
  await context.completeRewindOperation({
    status: "succeeded", chat_id: "chat-1", result: {},
  }, {});
  assert.equal(dialog.open, false);

  await context.showChatRewindDialog("chat-1", "event-2", null);
  assert.equal(conversation.checked, true);
  assert.equal(conversation.disabled, false);
  assert.equal(files.disabled, false);
  conversation.checked = false;
  files.checked = true;
  files.handlers.change();
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(previewRequests.at(-1), "conversation-and-files");
  assert.equal(context.selectedRewindMode(), "conversation-and-files");
  dialog.close();

  filesAvailable = false;
  await context.showChatRewindDialog("chat-1", "event-3", null);
  assert.equal(conversation.checked, true);
  assert.equal(conversation.disabled, false);
  assert.equal(files.checked, false);
  assert.equal(files.disabled, true);
  assert.equal(modes.hidden, true);
  assert.equal(context.rewindApply.textContent, "chat.new");
  assert.equal(context.selectedRewindMode(), "conversation");
  await context.completeRewindOperation({
    status: "succeeded", chat_id: "chat-1",
    result: { new_chat_id: "fork-1", conversation_truncated: true },
  }, { prompt: "Prompt" });
  assert.equal(context.currentChatId, "fork-1");
  assert.equal(context.input.value, "Prompt");
  context.currentChatId = "chat-1";
  context.input.value = "Existing draft";
  canOpenChat = false;
  filesAvailable = true;
  await context.showChatRewindDialog("chat-1", "event-4", null);
  assert.equal(modes.hidden, false);
  await context.completeRewindOperation({
    status: "succeeded", chat_id: "chat-1",
    result: { new_chat_id: "fork-2", conversation_truncated: true },
  }, { prompt: "Prompt" });
  assert.equal(context.currentChatId, "chat-1");
  assert.equal(context.input.value, "Existing draft");
  assert.match(notices.at(-1), /rewind.warning.historyRefresh/);
  console.log("Rewind: modalità riabilitate alla riapertura e disponibilità file rispettata");
})().catch((error) => { console.error(error); process.exitCode = 1; });
