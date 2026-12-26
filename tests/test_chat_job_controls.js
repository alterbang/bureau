const assert = require("node:assert/strict");

(async () => {
const { createChatBusyState, getCurrentChatJob, isChatBusy } =
  await import("../static/modules/chat-busy.js");
const planButton = { disabled: false, dataset: { planApprove: "true" } };
const providerNotice = { hidden: true };
const context = {
  window: { bureauI18n: { t: (key) => key } },
  activeJobs: new Map(),
  currentChatId: "chat-b",
  chatProviders: new Map([["chat-a", "cli"], ["chat-b", "cli"]]),
  pendingChatProvider: "cli",
  providerAvailability: { cli: true },
  supported: [],
  providerSupports: (_provider, capability) => context.supported.includes(capability),
  pendingChatId: null,
  pendingPlan: false,
  busy: false,
  permissionModeSaving: false,
  input: { disabled: false, placeholder: "" },
  sendBtn: {
    dataset: {},
    disabled: false,
    setAttribute() {},
  },
  sendBtnLabel: { textContent: "" },
  abortBtn: { hidden: true, disabled: false, setAttribute() {} },
  abortBtnLabel: { textContent: "" },
  abortSubmissions: new Set(),
  attachmentBtn: { disabled: false },
  badgeStartBtn: { hidden: true },
  inBureau: false,
  isInBureauDirectory: () => context.inBureau,
  steerBtn: { hidden: true, disabled: false },
  renderInteractionChoices() {},
  renderJobControls() {},
  document: { querySelectorAll: () => [planButton], getElementById: () => providerNotice },
};
context.currentChatJob = () => getCurrentChatJob(
  context.activeJobs, context.currentChatId || context.pendingChatId,
);
context.isCurrentChatBusy = () => isChatBusy(
  context.activeJobs, context.currentChatId || context.pendingChatId,
);
Object.assign(context, createChatBusyState({
  ...context,
  getCurrentChatId: () => context.currentChatId,
  getPendingChatProvider: () => context.pendingChatProvider,
  getProviderAvailability: () => context.providerAvailability,
  getPermissionModeSaving: () => context.permissionModeSaving,
  getPendingPlan: () => context.pendingPlan,
  getBusy: () => context.busy,
}));
context.activeJobs.set("job-a", { id: "job-a", chat_id: "chat-a" });

context.updateChatBusyState();
assert.equal(context.isCurrentChatBusy(), false);
assert.equal(context.sendBtn.disabled, false);
assert.equal(context.attachmentBtn.disabled, false);
assert.equal(planButton.disabled, false);

context.permissionModeSaving = true;
context.updateChatBusyState();
assert.equal(context.sendBtn.disabled, true);
assert.equal(context.steerBtn.disabled, true);
context.permissionModeSaving = false;

context.currentChatId = "chat-a";
context.updateChatBusyState();
assert.equal(context.isCurrentChatBusy(), true);
assert.equal(context.sendBtn.disabled, true);
assert.equal(context.attachmentBtn.disabled, true);
assert.equal(planButton.disabled, true);

context.providerAvailability.cli = false;
context.activeJobs.clear();
context.updateChatBusyState();
assert.equal(context.sendBtn.disabled, true);
assert.equal(planButton.disabled, true);
assert.equal(providerNotice.hidden, false);
context.providerAvailability.cli = true;
context.updateChatBusyState();
assert.equal(context.sendBtn.disabled, false);
assert.equal(providerNotice.hidden, true);

context.currentChatId = null;
context.updateChatBusyState();
assert.equal(context.badgeStartBtn.hidden, true, "il provider deve lavorare su questo host");
context.supported = ["working_directory"];
context.updateChatBusyState();
assert.equal(context.badgeStartBtn.hidden, false);
context.inBureau = true;
context.updateChatBusyState();
assert.equal(context.badgeStartBtn.hidden, true, "superfluo nella cartella di Bureau");
context.inBureau = false;
context.busy = true;
context.updateChatBusyState();
assert.equal(context.badgeStartBtn.hidden, true);
context.busy = false;
context.currentChatId = "chat-b";
context.updateChatBusyState();
assert.equal(context.badgeStartBtn.hidden, true, "solo nelle chat nuove");

console.log("Job chat: solo la chat occupata disabilita invio e azioni piano");
})().catch((error) => { console.error(error); process.exitCode = 1; });
