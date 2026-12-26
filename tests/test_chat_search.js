const assert = require("node:assert/strict");

class Element {
  constructor(tagName) {
    this.tagName = tagName;
    this.children = [];
    this.dataset = {};
    this.listeners = {};
    this.textContent = "";
    this.value = "";
    this.hidden = false;
    this.classList = { add: () => {} };
  }
  append(...children) { this.children.push(...children); }
  replaceChildren() { this.children = []; }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  contains() { return false; }
  querySelectorAll() { return []; }
  focus() {}
  select() {}
}

const all = (element) => element.children.flatMap((child) => [child, ...all(child)]);
const flush = () => new Promise((resolve) => setImmediate(resolve));

(async () => {
  const { createChatSearch, findTermRanges } = await import("../static/modules/chat-search.js");
  const elements = {
    searchInput: new Element("input"), searchStatus: new Element("p"),
    searchResults: new Element("div"),
  };
  const searchView = new Element("section");
  searchView.hidden = true;
  const chatView = new Element("div");
  const searchBtn = new Element("button");
  const timers = [];
  const requests = [];
  const opened = [];
  const target = new Element("div");
  let scrolled = 0;
  target.scrollIntoView = () => { scrolled += 1; };
  const document = {
    activeElement: null,
    getElementById: (id) => elements[id],
    createElement: (tag) => new Element(tag),
    createTreeWalker: () => ({ nextNode: () => null }),
  };
  createChatSearch({
    document, searchView, chatView, searchBtn,
    window: {
      bureauI18n: { t: (key, values = {}) => `${key}${JSON.stringify(values)}` },
      setTimeout: (callback, delay) => timers.push({ callback, delay }),
      clearTimeout: (id) => { if (id) timers[id - 1].cancelled = true; },
    },
    messagesEl: { querySelector: (selector) => {
      assert.equal(selector, '[data-history-index="4"]');
      return target;
    } },
    jsonRequest: (url, method, body) => new Promise((resolve, reject) => {
      requests.push({ url, method, body, resolve, reject });
    }),
    openChat: async (id) => { opened.push(id); searchView.hidden = true; return true; },
    showNotice: assert.fail,
    showSearchView: () => { searchView.hidden = false; },
    closeView: () => { searchView.hidden = true; },
    formatChatTimestamp: () => "data", providerDisplayName: (id) => id,
  });
  const answer = (overrides = {}) => ({
    terms: ["uno"], chat_count: 1, match_count: 7,
    indexing: { running: false, done: 0, total: 0, failed: 0, list_failed: false },
    chats: [{
      id: "a", title: [{ text: "<b>", match: false }], provider: "claude", cwd: "/x",
      last_message_at: "", match_count: 7,
      matches: [{ position: 4, ts: "", snippet: [{ text: "Uno", match: true }] }],
    }],
    ...overrides,
  });
  const type = (value) => {
    elements.searchInput.value = value;
    elements.searchInput.listeners.input();
    timers.at(-1).callback();
  };

  searchBtn.listeners.click();
  assert.equal(searchView.hidden, false);
  assert.equal(requests.length, 0, "a missing query must not reach the server");
  type("un");
  type("uno");
  assert.deepEqual(requests[1].body, { query: "uno", limit: 50, expand: [] });
  requests[1].resolve(answer());
  await flush();
  requests[0].resolve(answer({ chats: [], chat_count: 0 }));
  await flush();
  let nodes = all(elements.searchResults);
  assert.equal(nodes.filter((node) => node.className === "search-chat").length, 1,
    "a late response must not replace newer results");
  assert.equal(nodes.find((node) => node.tagName === "mark").textContent, "Uno");

  nodes.find((node) => node.className === "search-more").listeners.click();
  assert.deepEqual(requests[2].body.expand, ["a"]);
  const before = timers.length;
  requests[2].resolve(answer({
    indexing: { running: true, done: 1, total: 3, failed: 0, list_failed: false },
  }));
  await flush();
  assert.equal(timers.length, before + 1, "indexing must be polled");
  assert.match(elements.searchStatus.textContent, /chat\.search\.indexing/);

  nodes = all(elements.searchResults);
  nodes.find((node) => node.className === "search-match").listeners.click();
  await flush();
  assert.deepEqual(opened, ["a"]);
  assert.equal(scrolled, 1);
  assert.equal(timers.at(-1).cancelled, true, "opening a result stops polling");

  searchBtn.listeners.click();
  requests.at(-1).reject(new Error("errore"));
  await flush();
  assert.equal(elements.searchStatus.textContent, "errore");

  // Matches ignore accents and may cross inline formatting.
  const texts = [{ data: "Così perc" }, { data: "hé no" }];
  const ranges = findTermRanges({
    createTreeWalker: () => { let index = 0; return { nextNode: () => texts[index++] || null }; },
    createRange: () => ({
      setStart(node, offset) { this.start = [node, offset]; },
      setEnd(node, offset) { this.end = [node, offset]; },
    }),
  }, {}, ["perche"]);
  assert.deepEqual(ranges.map(({ start, end }) => [start, end]),
    [[[texts[0], 5], [texts[1], 2]]]);
  console.log("OK");
})().catch((error) => { console.error(error); process.exitCode = 1; });
