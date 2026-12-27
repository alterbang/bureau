const assert = require("node:assert/strict");

(async () => {
  const { createWorktreeStart } = await import("../static/modules/worktree-start.js");
  const button = { addEventListener(_name, handler) { this.click = handler; } };
  let pending = "a";
  let allowed = true;
  let started = 0;
  const replies = [];
  const notices = [];
  const { renderWorktreeStart, refreshWorktreeStart } = createWorktreeStart({
    button, getPendingChatId: () => pending, isAllowed: () => allowed,
    showNotice: (message) => notices.push(message),
    startWorktreeChat: async () => { started += 1; assert.equal(button.disabled, true); },
    jsonRequest: (url) => new Promise((resolve, reject) => replies.push({ url, resolve, reject })),
  });
  const first = refreshWorktreeStart();
  assert.equal(button.hidden, true);
  pending = null;
  const second = refreshWorktreeStart();
  assert.deepEqual(replies.map(({ url }) => url), ["/api/worktree?chat_id=a", "/api/worktree"]);
  replies[1].resolve({ available: false });
  replies[0].resolve({ available: true });
  await Promise.all([first, second]);
  assert.equal(button.hidden, true, "una risposta superata non conta");
  const third = refreshWorktreeStart();
  replies[2].resolve({ available: true });
  await third;
  assert.equal(button.hidden, false);
  await button.click();
  assert.deepEqual([started, button.disabled], [1, false]);
  allowed = false;
  renderWorktreeStart();
  assert.equal(button.hidden, true);
  const failed = refreshWorktreeStart();
  replies[3].reject(new Error("no"));
  await failed;
  assert.deepEqual(notices, ["no"]);
  console.log("Worktree: disponibilità per cartella, risposte superate e avvio singolo");
})().catch((error) => { console.error(error); process.exitCode = 1; });
