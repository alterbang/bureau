const assert = require("node:assert/strict");

async function main() {
  const { createJobConnectionStatus, createJobEventCursor, openJobEventStream } = await import(
    "../static/modules/job-events.js"
  );
  const accept = createJobEventCursor();
  assert.equal(accept({ lastEventId: "generation:0" }), true);
  assert.equal(accept({ lastEventId: "generation:0" }), false);
  assert.equal(accept({ lastEventId: "generation:0" }, { allowCurrent: true }), true);
  assert.equal(accept({ lastEventId: "generation:1" }), true);
  assert.equal(accept({ lastEventId: "generation:1" }), false);
  assert.equal(accept({ lastEventId: "new-generation:0" }), true);
  const instances = [];
  class FakeEventSource {
    constructor(url, options) {
      this.url = url;
      this.options = options;
      this.listeners = new Map();
      this.closed = false;
      instances.push(this);
    }
    addEventListener(name, callback) {
      this.listeners.set(name, callback);
    }
    close() {
      this.closed = true;
    }
    emit(name, event = {}) {
      this.listeners.get(name)?.(event);
    }
  }
  const received = [];
  const stream = openJobEventStream({
    EventSourceClass: FakeEventSource,
    onSnapshot: (data) => received.push(["snapshot", data]),
    onJob: (data, event) => received.push(["job", data, event.lastEventId]),
    onChats: (data, event) => received.push(["chats", data, event.lastEventId]),
    onResync: () => received.push(["resync"]),
  });
  assert.equal(instances.length, 1);
  assert.equal(instances[0].url, "/api/chat/events");
  assert.equal(instances[0].options.withCredentials, true);
  instances[0].emit("snapshot", { data: '{"jobs":[]}' });
  instances[0].emit("job", {
    data: '{"job_id":"job-a"}', lastEventId: "generation:1",
  });
  instances[0].emit("chats", {
    data: '{"revision":"a"}', lastEventId: "generation:2",
  });
  instances[0].emit("resync");
  assert.deepEqual(received, [
    ["snapshot", { jobs: [] }],
    ["job", { job_id: "job-a" }, "generation:1"],
    ["chats", { revision: "a" }, "generation:2"],
    ["resync"],
  ]);
  stream.close();
  assert.equal(instances[0].closed, true);

  let notice = "";
  let time = 10_000;
  let pendingJobs = true;
  const requests = [];
  const browser = { location: {}, bureauI18n: { t: (key) => key } };
  const network = { onLine: true };
  const connection = createJobConnectionStatus({
    window: browser, navigator: network, now: () => time,
    showNotice: (message) => { notice = message; }, getNotice: () => notice,
    hasPendingJobs: () => pendingJobs,
    fetch: () => new Promise((resolve, reject) => requests.push({ resolve, reject })),
  });
  connection.onError();
  assert.equal(notice, "job.connection.suspended");
  assert.equal(requests.length, 1);
  connection.onOpen();
  assert.equal(notice, "");
  requests[0].reject(new Error("ritardo della verifica"));
  await new Promise(setImmediate);
  assert.equal(notice, "");
  network.onLine = false;
  connection.onError();
  assert.equal(notice, "job.connection.suspended");
  assert.equal(requests.length, 1);
  notice = "altro avviso";
  connection.onOpen();
  assert.equal(notice, "altro avviso");
  network.onLine = true;
  time += 6000;
  connection.onError();
  assert.equal(notice, "job.connection.suspended");
  pendingJobs = false;
  connection.clearNotice();
  assert.equal(notice, "");
  requests[1].reject(new Error("failed auth check after the last job completed"));
  await new Promise(setImmediate);
  assert.equal(notice, "");

  notice = "altro avviso";
  time += 6000;
  connection.onError();
  assert.equal(notice, "altro avviso");
  requests[2].resolve({ ok: false, status: 503 });
  await new Promise(setImmediate);
  assert.equal(notice, "altro avviso");
  network.onLine = false;
  connection.onError();
  assert.equal(notice, "altro avviso");
  assert.equal(requests.length, 3);

  network.onLine = true;
  time += 6000;
  connection.onError();
  assert.equal(notice, "altro avviso");
  requests[3].resolve({ status: 401 });
  await new Promise(setImmediate);
  assert.equal(browser.location.href, "/login.html");

  let restarting = true;
  notice = "restart";
  const duringRestart = createJobConnectionStatus({
    window: browser, navigator: { onLine: false }, fetch: () => assert.fail("unexpected request"),
    showNotice: (message) => { notice = message; }, getNotice: () => notice,
    hasPendingJobs: () => true, isServiceRestarting: () => restarting,
  });
  duringRestart.onError();
  assert.equal(notice, "restart");
  restarting = false;
  duringRestart.onError();
  assert.equal(notice, "job.connection.suspended");

  const timers = new Map();
  let nextTimer = 0;
  let recoveries = 0;
  let opened = 0;
  let errors = 0;
  const retryStream = openJobEventStream({
    EventSourceClass: FakeEventSource,
    setTimer: (callback, delay) => {
      const id = ++nextTimer;
      timers.set(id, { callback, delay });
      return id;
    },
    clearTimer: (id) => timers.delete(id),
    onSnapshot() {},
    onJob() {},
    onResync() {},
    onOpen: () => { opened += 1; },
    onError: () => { errors += 1; },
    onRecover: () => { recoveries += 1; },
  });
  let source = instances.at(-1);
  source.emit("open");
  source.emit("error");
  source.emit("error");
  assert.equal(timers.size, 1);
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const [id, { callback, delay }] = timers.entries().next().value;
    assert.equal(delay, 5000);
    timers.delete(id);
    callback();
    assert.equal(source.closed, true);
    source.emit("open");
    source = instances.at(-1);
  }
  assert.equal(recoveries, 5);
  assert.equal(timers.size, 1);
  assert.equal(timers.values().next().value.delay, 30000);
  assert.equal(opened, 1);
  assert.equal(errors, 2);
  const [slowId, slowTimer] = timers.entries().next().value;
  timers.delete(slowId);
  slowTimer.callback();
  assert.equal(recoveries, 6);
  assert.equal(timers.values().next().value.delay, 30000);
  source = instances.at(-1);
  retryStream.recover();
  assert.equal(recoveries, 7);
  assert.equal(source.closed, true);
  source = instances.at(-1);
  source.emit("open");
  assert.equal(retryStream.isConnected(), true);
  assert.equal(recoveries, 8);
  assert.equal(timers.size, 0);
  source.emit("error");
  assert.equal(timers.size, 1);
  retryStream.close();
  assert.equal(timers.size, 0);
  source.emit("open");
  assert.equal(opened, 2);
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
