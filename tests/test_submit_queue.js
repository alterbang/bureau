const assert = require("node:assert/strict");

(async () => {
  const { createChatSubmit } = await import("../static/modules/chat-submit.js");

  async function submit(provider, runner, { supported = true, abortState = "none" } = {}) {
    const job = { id: "job-1", chat_id: "chat-1", runner, abort_state: abortState, interactions: [] };
    const queued = [];
    await createChatSubmit({
      state: {
        currentChatId: "chat-1", pendingChatProvider: provider,
        providerAvailability: { [provider]: true }, attachedFiles: [],
      },
      window: { bureauI18n: { t: (key) => key } },
      input: { value: "Next step" },
      chatProviders: new Map([["chat-1", provider]]),
      currentChatJob: () => job,
      providerSupports: (id, capability) =>
        supported && id === provider && capability === "queue",
      submitGuidance: async (...args) => { queued.push(args); },
      showNotice() {},
    }).submitChat({ preventDefault() {} });
    return queued.map(([target, mode]) => [target.id, mode]);
  }

  for (const [provider, runner] of [["copilot", "sdk"], ["claude", "claude"], ["codex", "codex"]]) {
    assert.deepEqual(await submit(provider, runner), [["job-1", "queue"]], provider);
  }
  assert.deepEqual(await submit("other", "other", { supported: false }), []);
  assert.deepEqual(await submit("claude", "claude", { abortState: "requested" }), []);
  console.log("Queue submission follows the provider capability");
})().catch((error) => { console.error(error); process.exitCode = 1; });
