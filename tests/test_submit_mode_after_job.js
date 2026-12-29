const assert = require("node:assert/strict");

async function run(result, viaEvents = false, skill = false) {
  const { createChatSubmit } = await import("../static/modules/chat-submit.js");
  let finish;
  const messages = [];
  const formFields = new Map();
  let refreshes = 0;
  let submissions = 0;
  let focusCalls = 0;
  const modeSelect = { value: "ask" };
  const chatModes = new Map([["chat-1", "ask"]]);
  const chatPermissions = new Map([["chat-1", []]]);
  const node = () => ({ remove() {}, classList: { add() {} } });
  const context = {
    window: { bureauI18n: { t: (key) => ({
      "chat.thinking": "Copilot sta pensando...",
      "chat.prompt.useSelectedMcp": "Usa i server MCP selezionati per aiutarmi.",
      "chat.prompt.analyzeAttachmentsAlone": "Analizza i file allegati.",
    })[key] || key } },
    busy: false, permissionModeSaving: false, pendingPlan: false,
    currentChatId: "chat-1", pendingChatId: null,
    currentChatProvider: "cli", pendingChatProvider: "cli", lastPermissionMode: "ask",
    providerAvailability: { cli: true },
    input: { value: skill ? "/project-check docs" : "Messaggio", focus() { focusCalls += 1; } },
    attachedFiles: [],
    modelSelect: { value: "auto" }, reasoningSelect: { value: "" },
    permissionModeSelects: [modeSelect], chatModes, chatPermissions,
    chatProviders: new Map([["chat-1", "cli"]]), chatModels: new Map(),
    chatAutoTiers: new Map(), chatReasoningEfforts: new Map(), chatUsages: new Map(),
    chatPlans: new Map(), messagesEl: { append() {} },
    attachmentPicker: {}, attachmentBtn: { setAttribute() {} },
    settingsView: { hidden: true }, statisticsView: { hidden: true },
    document: { hidden: false }, sessionStorage: { setItem() {} },
    FormData: class { append(name, value) { formFields.set(name, value); } },
    currentChatJob: () => null, isCurrentChatBusy: () => false,
    isDirectoryPickerCommand: () => false, modelForSelection: (value) => value,
    autoTiersAvailable: () => false, reasoningControlsAvailable: () => false,
    rememberTransientClaudeUsage() {},
    selectedPermissions: () => modeSelect.value === "agent" ? ["all"] : [],
    canUseMcpMentions: () => false, selectedMcpServerIds: () => [],
    providerSupports: () => false,
    showNotice() {}, renderMcpServers() {}, updateChatBusyState() {}, autoResize() {},
    renderAttachmentPreviews() {}, updateSlashSuggestions() {}, renderChatUsage() {},
    isNativeSkill: (text) => text.startsWith("/project-check "),
    createJobActivityElement: node, newRequestId: () => "job-1", rememberJob() {},
    addMessage: (text, role) => { messages.push({ text, role }); return node(); },
    streamChat: () => new Promise((resolve, reject) => {
      finish = (value) => value instanceof Error ? reject(value) : resolve(value);
    }),
    loadChatList: async () => true,
    refreshChatMessages: async () => { refreshes += 1; },
    setProviderControls() {}, setModelControls() {},
  };
  if (viaEvents) {
    const { createJobController } = await import("../static/modules/job-controller.js");
    const activeJobs = new Map();
    const controller = createJobController({
      window: context.window, activeJobs, jobEventWaiters: new Map(),
      terminalJobResults: new Map(), jobReconciliations: new Map(), jobEventVersions: new WeakMap(),
      completedJobIds: new Set(), completedJobOrder: [], chatQueues: new Map(),
      getCurrentChatId: () => context.currentChatId,
      getPendingChatId: () => context.pendingChatId,
      setPendingChatId: (value) => { context.pendingChatId = value; },
      rememberJob: (job) => activeJobs.set(job.id, job),
      clearJob: (job) => activeJobs.delete(job.id),
      restorePendingJob() { throw new Error("job già noto"); },
      jobFetch: async (job, _url, options) => {
        assert.equal(options.method, "POST");
        submissions += 1;
        return { res: { ok: true, status: 202 }, data: { job_id: job.id, chat_id: "chat-1" } };
      },
      showNotice() {}, toolActivityName: (item) => item, findJobProgressElement: () => null,
      renderJobProgress() {}, renderChatQueue() {}, loadChatList() {},
      loadChatQueue: async () => {}, loadChatBranch: async () => {},
      loadUsageStatus: async () => {},
    });
    context.rememberJob = (job) => activeJobs.set(job.id, job);
    context.streamChat = async (_formData, _pending, _activity, job) => {
      finish = (data) => {
        const event = { job_id: job.id, chat_id: data.chat_id, status: "done", result: data };
        controller.applyIncomingJobState(event, true);
        controller.applyIncomingJobState(event, true);
      };
      await controller.startJobRequest("/api/chat/stream", { method: "POST" }, job);
      return controller.waitForJob(job);
    };
  }
  Object.assign(context, createChatSubmit({ ...context, state: context }));
  const submission = context.submitChat({ preventDefault() {} });
  assert.equal(typeof finish, "function");
  modeSelect.value = "agent";
  chatModes.set("chat-1", "agent");
  chatPermissions.set("chat-1", ["all"]);
  finish(result);
  await submission;
  assert.equal(chatModes.get("chat-1"), "agent");
  assert.deepEqual(chatPermissions.get("chat-1"), ["all"]);
  assert.equal(modeSelect.value, "agent");
  assert.equal(focusCalls, 0, "il completamento non deve spostare il focus sul composer");
  return { messages, refreshes, submissions, formFields };
}

(async () => {
  const { createChatSubmit } = await import("../static/modules/chat-submit.js");
  let finishRevision;
  const revisions = [];
  const revisionMessages = [];
  const revisionContext = {
    currentChatId: "chat-1", pendingChatId: null, pendingChatProvider: "cli",
    providerAvailability: { cli: true }, attachedFiles: [], busy: false,
    chatProviders: new Map([["chat-1", "cli"]]), input: { value: "Make it shorter" },
    window: { bureauI18n: { t: (key) => key } },
    showNotice() {}, currentChatJob: () => null, isCurrentChatBusy: () => false,
    hasPendingRelease: () => true, canRevisePendingRelease: () => true,
    revisePendingRelease: (text) => {
      revisions.push(text);
      return new Promise((resolve) => { finishRevision = resolve; });
    },
    updateChatBusyState() {}, autoResize() {},
    addMessage: (text, role) => revisionMessages.push({ text, role }),
  };
  const worktree = async (text, { created = true, job = null } = {}) => {
    const calls = [];
    const state = {
      currentChatId: "chat-1", chatProviders: new Map([["chat-1", "cli"]]),
      providerAvailability: { cli: true }, attachedFiles: [], input: { value: text },
      window: { bureauI18n: { t: (key) => key } }, providerSupports: () => true,
      showNotice: (message) => calls.push(message), currentChatJob: () => job,
      hasPendingRelease: () => false, isCurrentChatBusy: () => Boolean(job),
      submitInteractionDecision: async () => { calls.push("answer"); },
      startWorktreeChat: async () => { calls.push("start"); return created; },
      autoResize() {}, updateSlashSuggestions() {},
    };
    await createChatSubmit({ ...state, state }).submitChat({ preventDefault() {} });
    return [calls, state.input.value];
  };
  const running = { runner: "sdk", abort_state: "none", interactions: [] };
  assert.deepEqual(await worktree("/worktree"), [["start"], ""]);
  assert.deepEqual(await worktree("/worktree", { job: running }), [["start"], ""]);
  assert.deepEqual(await worktree("/worktree", { created: false }), [["start"], "/worktree"]);
  assert.deepEqual(await worktree("/worktree x"), [["chat.worktree.syntax"], "/worktree x"]);
  const asking = { ...running, interactions: [{ status: "pending", payload: { allow_freeform: true } }] };
  assert.deepEqual((await worktree("/worktree", { job: asking }))[0], ["answer"]);
  const revisionSubmit = createChatSubmit({ ...revisionContext, state: revisionContext });
  const revision = revisionSubmit.submitChat({ preventDefault() {} });
  assert.deepEqual(revisions, ["Make it shorter"]);
  assert.deepEqual(revisionMessages, [{ text: "Make it shorter", role: "user" }]);
  revisionContext.currentChatId = "other-chat";
  revisionContext.input.value = "another draft";
  finishRevision(true);
  await revision;
  assert.equal(revisionContext.input.value, "another draft");

  for (const [text, files] of [["/badge ciao", []], ["/bureau", [{ type: "image/png" }]]]) {
    const notices = [];
    const badgeContext = {
      ...revisionContext, currentChatId: "chat-1", busy: false,
      input: { value: text }, attachedFiles: files,
      hasPendingRelease: () => false, isDirectoryPickerCommand: () => false,
      showNotice: (notice) => notices.push(notice),
    };
    await createChatSubmit({ ...badgeContext, state: badgeContext }).submitChat({ preventDefault() {} });
    assert.deepEqual(notices, ["chat.badge.syntax"]);
    assert.equal(badgeContext.input.value, text, "il testo non va perso");
  }

  let busyNotice = "";
  const blockedContext = {
    ...revisionContext, currentChatId: "chat-1", busy: false,
    currentChatJob: () => ({ runner: "sdk", abort_state: "none" }),
    showNotice: (message) => { busyNotice = message; },
    submitGuidance: () => { throw new Error("release revision sent to job"); },
  };
  await createChatSubmit({ ...blockedContext, state: blockedContext })
    .submitChat({ preventDefault() {} });
  assert.equal(busyNotice, "command.git.releaseJobBusy");

  const { createJobState } = await import("../static/modules/job-state.js");
  const cancelled = await run({ type: "cancelled", chat_id: "chat-1" });
  assert.equal(cancelled.messages.filter((message) => message.role === "bot").length, 0);
  assert.equal(cancelled.refreshes, 1);
  const done = await run({ type: "done", chat_id: "chat-1", reply: "Fatto" });
  assert.equal(done.messages.filter((message) => message.role === "bot").length, 1);
  assert.equal(done.refreshes, 1);
  const replayed = await run({ type: "done", chat_id: "chat-1", reply: "Fatto" }, true);
  assert.equal(replayed.submissions, 1);
  assert.equal(replayed.messages.filter((message) => message.role === "bot").length, 1);
  assert.equal(replayed.refreshes, 1);
  const command = await run({
    type: "done", chat_id: "chat-1", reply: "Session usage", native_command: true,
  }, true);
  assert.deepEqual(command.messages.filter((message) => message.role === "bot"), [
    { text: "Session usage", role: "bot" },
  ]);
  assert.equal(command.refreshes, 0);
  const skill = await run({ type: "done", chat_id: "chat-1", reply: "Checked" }, false, true);
  assert.equal(skill.formFields.get("message"), "/project-check docs");
  assert.equal(skill.formFields.get("native_skill"), "true");
  assert.equal(done.formFields.has("native_skill"), false);
  const failed = await run(new Error("Errore di rete"));
  assert.equal(failed.messages.filter((message) => message.role === "error").length, 1);

  const restored = {
    currentChatId: "chat-1", pendingChatId: null,
    settingsView: { hidden: true }, statisticsView: { hidden: true },
    renderJobProgress() {}, removeJobProgress() {}, updateChatBusyState() {},
    reconcileJob: async () => {}, terminalJobResults: new Map(), staleChats: new Set(),
    waitForJob: async () => ({ type: "cancelled", chat_id: "chat-1" }),
    loadChatList: async () => true, openChat: async () => true,
  };
  Object.assign(restored, createJobState({
    ...restored,
    getCurrentChatId: () => restored.currentChatId,
    getPendingChatId: () => restored.pendingChatId,
  }));
  await restored.restorePendingJob({ id: "job-1", chat_id: "chat-1" });
  console.log("La modalità scelta durante il job resta invariata dopo interruzione e risposta");
})().catch((error) => { console.error(error); process.exitCode = 1; });
