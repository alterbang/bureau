const assert = require("node:assert/strict");

async function main() {
  const { createJobReconciler, pendingJobChatId } = await import("../static/modules/job-reconcile.js");
  const newJob = { id: "new", new_chat_pending: true, chat_id: "new-chat" };
  assert.equal(pendingJobChatId(newJob, null, null), "new-chat");
  assert.equal(pendingJobChatId(newJob, "other-chat", null), null);
  assert.equal(pendingJobChatId(newJob, null, "other-pending"), "other-pending");
  assert.equal(pendingJobChatId({ chat_id: "existing-chat" }, null, null), null);
  const pending = [];
  const applied = [];
  const cleared = [];
  const versions = new WeakMap();
  const jobReconciliations = new Map();
  const reconcile = createJobReconciler({
    jobReconciliations,
    jobFetch(job, url) {
      return new Promise((resolve) => pending.push({ job, url, resolve }));
    },
    window: { location: {}, bureauI18n: { t: (key) => key } },
    showNotice() {},
    clearJob: (job) => cleared.push(job.id),
    applyIncomingJobState: (data) => applied.push(data),
    getEventVersion: (job) => versions.get(job) || 0,
  });

  const a = { id: "a", accepted: true };
  const b = { id: "b", accepted: true };
  const first = reconcile(a);
  const duplicate = reconcile(a);
  const second = reconcile(b);
  assert.equal(pending.length, 2);
  assert.equal(pending[0].url, "/api/chat/jobs/a");
  versions.set(a, 1);
  pending[0].resolve({ res: { ok: true, status: 200 }, data: { status: "running" } });
  pending[1].resolve({ res: { ok: true, status: 200 }, data: { status: "done" } });
  await Promise.all([first, duplicate, second]);
  assert.deepEqual(applied, [{ status: "done" }]);
  assert.equal(jobReconciliations.size, 0);

  const missing = reconcile(a);
  versions.set(a, 2);
  pending[2].resolve({ res: { ok: false, status: 404 }, data: {} });
  await missing;
  assert.deepEqual(cleared, []);

  const terminal = reconcile(a);
  versions.set(a, 3);
  pending[3].resolve({ res: { ok: true, status: 200 }, data: { status: "done" } });
  await terminal;
  assert.equal(applied.length, 2);
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
