const assert = require("node:assert/strict");

(async () => {
  const { createJobController } = await import("../static/modules/job-controller.js");
  const activeJobs = new Map();
  const calls = [];
  const cleared = [];
  const queued = [];
  const branches = [];
  const usageStatuses = [];
  const rendered = [];
  const polledStates = [];
  let currentChatId = null;
  let pendingChatId = null;
  let finishGet;
  const controller = createJobController({
    window: { location: {}, bureauI18n: { t: (key) => key } },
    jobFetch: async (job, url, options = {}) => {
      calls.push({ id: job.id, url, method: options.method || "GET" });
      if (options.method === "POST") throw new Error("202 persa");
      if (url.endsWith("/request-4")) {
        return {
          res: { status: 200, ok: true },
          data: polledStates.shift(),
        };
      }
      return new Promise((resolve) => { finishGet = resolve; });
    },
    showNotice() {},
    rememberJob: (job) => activeJobs.set(job.id, job),
    clearJob: (job) => { activeJobs.delete(job.id); cleared.push(job.id); },
    activeJobs,
    restorePendingJob: () => { throw new Error("job già noto adottato di nuovo"); },
    getCurrentChatId: () => currentChatId,
    getPendingChatId: () => pendingChatId,
    setPendingChatId: (chatId) => { pendingChatId = chatId; },
    jobEventWaiters: new Map(),
    terminalJobResults: new Map(),
    jobReconciliations: new Map(),
    jobEventVersions: new WeakMap(),
    completedJobIds: new Set(),
    completedJobOrder: [],
    toolActivityName: (item) => item,
    chatQueues: new Map(),
    findJobProgressElement: () => null,
    setThinkingMessage() {},
    renderJobProgress: (job) => rendered.push({
      id: job.id, interactions: job.interactions, context: job.progress.context,
      progress: job.progress,
    }),
    renderChatQueue() {},
    loadChatList() {},
    loadChatQueue: async (id) => { queued.push(id); },
    loadChatBranch: async (id) => { branches.push(id); },
    loadUsageStatus: async (id) => { usageStatuses.push(id); },
    reconcileIntervalMs: 100,
  });

  const newJob = { id: "request-1", chat_id: null, accepted: false, new_chat_pending: true };
  const otherJob = { id: "request-2", chat_id: "chat-2", accepted: true };
  activeJobs.set(newJob.id, newJob);
  activeJobs.set(otherJob.id, otherJob);
  await controller.startJobRequest("/api/chat/stream", { method: "POST" }, newJob);
  const firstWait = controller.waitForJob(newJob);
  const secondWait = controller.waitForJob(otherJob);

  const question = { id: "question-1", status: "pending", payload: { allow_freeform: true } };
  controller.applyIncomingJobState({
    job_id: newJob.id, chat_id: "chat-1", status: "running",
    interactions: [question], progress: {},
  }, true);
  assert.equal(pendingChatId, "chat-1");
  const { progress: emptyProgress, ...firstRender } = rendered.at(-1);
  assert.deepEqual(firstRender, { id: newJob.id, interactions: [question], context: null });
  assert.deepEqual(
    [emptyProgress.toolCallIds, emptyProgress.tasks, emptyProgress.subagents], [[], [], []],
  );
  finishGet({ res: { status: 404, ok: false }, data: {} });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(activeJobs.has(newJob.id), true);

  currentChatId = "elsewhere";
  pendingChatId = null;
  const terminal = (job, chat) => ({
    job_id: job.id, chat_id: chat, status: "done", result: { chat_id: chat, type: "done" },
  });
  controller.applyIncomingJobState(terminal(otherJob, "chat-2"), true);
  assert.deepEqual(await secondWait, { chat_id: "chat-2", type: "done" });
  controller.applyIncomingJobState(terminal(newJob, "chat-1"), true);
  assert.deepEqual(await firstWait, { chat_id: "chat-1", type: "done" });
  const renderCount = rendered.length;
  controller.applyIncomingJobState(terminal(newJob, "chat-1"), true);

  assert.equal(rendered.length, renderCount);
  assert.deepEqual(cleared, ["request-2", "request-1"]);
  assert.deepEqual(queued, ["chat-2", "chat-1"]);
  assert.deepEqual(branches, []);
  assert.deepEqual(calls, [
    { id: "request-1", url: "/api/chat/stream", method: "POST" },
    { id: "request-1", url: "/api/chat/jobs/request-1", method: "GET" },
  ]);

  const { openJobEventStream } = await import("../static/modules/job-events.js");
  const disconnectedJob = { id: "request-3", chat_id: "chat-3", accepted: true };
  activeJobs.set(disconnectedJob.id, disconnectedJob);
  currentChatId = "chat-3";
  const disconnectedWait = controller.waitForJob(disconnectedJob);
  let timer;
  let recovery;
  class DisconnectedEventSource {
    constructor() { this.listeners = new Map(); }
    addEventListener(name, callback) { this.listeners.set(name, callback); }
    emit(name) { this.listeners.get(name)?.(); }
    close() {}
  }
  let source;
  class TestEventSource extends DisconnectedEventSource {
    constructor() { super(); source = this; }
  }
  const stream = openJobEventStream({
    EventSourceClass: TestEventSource,
    setTimer: (callback) => { timer = callback; return 1; },
    clearTimer: () => { timer = null; },
    onSnapshot() {}, onJob() {}, onResync() {},
    onRecover: () => { recovery = controller.recoverKnownJobs(); },
  });
  source.emit("open");
  source.emit("error");
  timer();
  finishGet({ res: { status: 200, ok: true }, data: terminal(disconnectedJob, "chat-3") });
  await recovery;
  assert.deepEqual(await disconnectedWait, { chat_id: "chat-3", type: "done" });
  assert.deepEqual(branches, ["chat-3"]);
  assert.deepEqual(calls.at(-1), {
    id: "request-3", url: "/api/chat/jobs/request-3", method: "GET",
  });
  stream.close();

  const missedEventJob = {
    id: "request-4", chat_id: "chat-4", accepted: true,
    progress: { content: "", tools: [] },
  };
  activeJobs.set(missedEventJob.id, missedEventJob);
  polledStates.push(
    {
      job_id: missedEventJob.id, chat_id: "chat-4", status: "running",
      runner: "claude", abort_state: "requested", queue: [],
      progress: {
        context: { current_tokens: 7, token_limit: 100 },
        tools: [{ data: { toolName: "Agent", toolCallId: "tool-1" } }, { data: { toolName: "Bash" } }],
        tasks: [{ task_id: "task-1", status: "running" }],
        subagents: [{ parent_tool_use_id: "tool-1", agent_id: "agent-1", content: "Controllo" }],
      },
    },
    {
      job_id: missedEventJob.id, chat_id: "chat-4", status: "cancelled",
      runner: "claude", abort_state: "confirmed", progress: {}, queue: [],
      result: { chat_id: "chat-4", type: "cancelled" },
    },
  );
  assert.deepEqual(
    await controller.waitForJob(missedEventJob),
    { chat_id: "chat-4", type: "cancelled" },
  );
  assert.equal(activeJobs.has(missedEventJob.id), false);
  assert.deepEqual(
    rendered.find((job) => job.id === "request-4").context,
    { current_tokens: 7, token_limit: 100 },
  );
  assert.equal(usageStatuses.at(-1), "chat-4");
  const { progress } = rendered.find((job) => job.id === "request-4");
  assert.deepEqual(progress.toolCallIds, ["tool-1", null]);
  assert.deepEqual(progress.tasks, [{ task_id: "task-1", status: "running" }]);
  assert.equal(progress.subagents[0].content, "Controllo");
  console.log("Job: 202 persa, domanda pendente, due chat e terminali senza reinvio");
})().catch((error) => { console.error(error); process.exitCode = 1; });
