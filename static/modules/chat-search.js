const SEARCH_DELAY_MS = 250;
const INDEXING_POLL_MS = 1000;
const MIN_QUERY_LENGTH = 2;
const CHAT_PAGE = 50;
const HIGHLIGHT_NAME = "chat-search-match";

// Mirrors the folding of bureau/services/chat_search.py.
function foldCharacter(character) {
  if (/\s/u.test(character)) return " ";
  return character.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
}

// Text ranges of the terms inside an element, even across inline formatting.
export function findTermRanges(document, element, terms) {
  const walker = document.createTreeWalker(element, 4 /* NodeFilter.SHOW_TEXT */);
  let folded = "";
  const points = [];
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    let offset = 0;
    for (const character of node.data) {
      const value = foldCharacter(character);
      for (let index = 0; index < value.length; index += 1) {
        points.push({ node, start: offset, end: offset + character.length });
      }
      folded += value;
      offset += character.length;
    }
  }
  const found = [];
  for (const term of terms) {
    for (let at = folded.indexOf(term); at >= 0; at = folded.indexOf(term, at + term.length)) {
      found.push([at, at + term.length - 1]);
    }
  }
  return found.sort((left, right) => left[0] - right[0]).map(([first, last]) => {
    const range = document.createRange();
    range.setStart(points[first].node, points[first].start);
    range.setEnd(points[last].node, points[last].end);
    return range;
  });
}

export function createChatSearch({ document, window, searchView, chatView, searchBtn, messagesEl, jsonRequest, openChat, showNotice, showSearchView, closeView, formatChatTimestamp, providerDisplayName }) {
  const input = document.getElementById("searchInput");
  const status = document.getElementById("searchStatus");
  const results = document.getElementById("searchResults");
  const t = (key, parameters) => window.bureauI18n.t(key, parameters);
  let timer = null;
  let request = 0;
  let limit = CHAT_PAGE;
  let expanded = new Set();
  let rendered = "";

  function cancelPending() {
    request += 1;
    window.clearTimeout(timer);
  }

  function reset() {
    limit = CHAT_PAGE;
    expanded = new Set();
  }

  function schedule(delay) {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => { void run(); }, delay);
  }

  async function run() {
    cancelPending();
    const query = input.value.trim();
    if (query.length < MIN_QUERY_LENGTH) {
      results.replaceChildren();
      rendered = "";
      status.textContent = "";
      return;
    }
    const current = request;
    try {
      const data = await jsonRequest("/api/chats/search", "POST", {
        query, limit, expand: [...expanded],
      });
      if (current !== request || searchView.hidden) return;
      renderStatus(data);
      renderResults(data);
      if (data.indexing.running) schedule(INDEXING_POLL_MS);
    } catch (error) {
      if (current !== request) return;
      results.replaceChildren();
      rendered = "";
      status.textContent = error.message;
    }
  }

  function renderStatus({ chat_count: chats, match_count: matches, indexing }) {
    const parts = [];
    if (chats) parts.push(t("chat.search.results", { matches, chats }));
    else if (!indexing.running) parts.push(t("chat.search.empty"));
    if (indexing.running) {
      parts.push(indexing.total
        ? t("chat.search.indexing", { done: indexing.done, total: indexing.total })
        : t("chat.search.preparing"));
    }
    if (indexing.failed) parts.push(t("chat.search.unreadable", { count: indexing.failed }));
    if (indexing.list_failed) parts.push(t("chat.search.listFailed"));
    const text = parts.join(" · ");
    if (status.textContent !== text) status.textContent = text;
  }

  function appendSegments(element, segments) {
    for (const segment of segments) {
      const part = document.createElement(segment.match ? "mark" : "span");
      part.textContent = segment.text;
      element.append(part);
    }
  }

  function createButton(className, focusKey, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.dataset.focusKey = focusKey;
    button.addEventListener("click", action);
    return button;
  }

  function renderResults(data) {
    // Polling must not disturb focus or selection when nothing changed.
    const signature = JSON.stringify([data.terms, data.chats, data.chat_count]);
    if (signature === rendered) return;
    rendered = signature;
    const focusKey = results.contains(document.activeElement)
      ? document.activeElement.dataset.focusKey : null;
    results.replaceChildren();
    for (const chat of data.chats) {
      const item = document.createElement("section");
      item.className = "search-chat";
      const title = createButton("search-chat-title", `chat:${chat.id}`, () => {
        void openResult(chat.id);
      });
      appendSegments(title, chat.title);
      const meta = document.createElement("p");
      meta.className = "search-meta";
      meta.textContent = [
        providerDisplayName(chat.provider), chat.cwd, formatChatTimestamp(chat.last_message_at),
      ].filter(Boolean).join(" · ");
      item.append(title, meta);
      for (const match of chat.matches) {
        const button = createButton(
          "search-match", `match:${chat.id}:${match.position}`,
          () => { void openResult(chat.id, match.position, data.terms); },
        );
        const snippet = document.createElement("span");
        snippet.className = "search-snippet";
        appendSegments(snippet, match.snippet);
        button.append(snippet);
        const timestamp = formatChatTimestamp(match.ts);
        if (timestamp) {
          const time = document.createElement("span");
          time.className = "search-meta";
          time.textContent = timestamp;
          button.append(time);
        }
        item.append(button);
      }
      if (chat.match_count > chat.matches.length && !expanded.has(chat.id)) {
        const more = createButton("search-more", `more:${chat.id}`, () => {
          expanded.add(chat.id);
          void run();
        });
        more.textContent = t("chat.search.showAll", { count: chat.match_count });
        item.append(more);
      }
      results.append(item);
    }
    if (data.chat_count > data.chats.length) {
      const more = createButton("search-more", "chats", () => {
        limit += CHAT_PAGE;
        void run();
      });
      more.textContent = t("chat.search.moreChats");
      results.append(more);
    }
    if (focusKey) {
      [...results.querySelectorAll("[data-focus-key]")]
        .find((element) => element.dataset.focusKey === focusKey)?.focus();
    }
  }

  async function openResult(chatId, position = null, terms = []) {
    cancelPending();
    const opening = request;
    let opened;
    try {
      opened = await openChat(chatId);
    } catch (error) {
      showNotice(error.message);
      return;
    }
    if (opened) {
      if (position !== null) revealMessage(position, terms);
    } else if (opening === request && !searchView.hidden) {
      status.textContent = t("chat.history.unavailable");
    }
  }

  function revealMessage(position, terms) {
    if (chatView.hidden) return;
    const element = messagesEl.querySelector(`[data-history-index="${position}"]`);
    if (!element) {
      showNotice(t("chat.history.unavailable"));
      return;
    }
    const ranges = findTermRanges(document, element, terms);
    const highlights = window.CSS?.highlights;
    if (highlights && window.Highlight) {
      highlights.set(HIGHLIGHT_NAME, new window.Highlight(...ranges));
    }
    element.classList.add("search-target");
    element.tabIndex = -1;
    element.focus({ preventScroll: true });
    // A long message is centered on the match, not on its own middle.
    const box = ranges.map((range) => range.getBoundingClientRect())
      .find((bounds) => bounds.height > 0);
    if (!box) {
      element.scrollIntoView({ block: "start" });
      return;
    }
    const view = messagesEl.getBoundingClientRect();
    messagesEl.scrollTop += box.top - view.top - (view.height - box.height) / 2;
  }

  input.addEventListener("input", () => {
    cancelPending();
    reset();
    schedule(SEARCH_DELAY_MS);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.isComposing) void run();
  });
  searchBtn.addEventListener("click", () => {
    if (!searchView.hidden) {
      closeView();
      return;
    }
    showSearchView();
    input.focus();
    input.select();
    void run();
  });
}
