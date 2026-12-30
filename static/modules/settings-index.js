function normalize(text) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

// The index lists the pages with their live status and finds single settings.
// Where there is no room for both, the chosen page slides over the index.
export function createSettingsIndex({ document, window, ResizeObserver, onPageShown = () => {} }) {
  const view = document.getElementById("settingsView");
  const sheet = document.getElementById("settingsSheet");
  const nav = document.getElementById("settingsNav");
  const results = document.getElementById("settingsResults");
  const search = document.getElementById("settingsSearch");
  const pages = new Map([...view.querySelectorAll("[data-settings-page]")]
    .map((page) => [page.dataset.settingsPage, page]));
  const entries = new Map([...nav.querySelectorAll("[data-settings-target]")]
    .map((entry) => [entry.dataset.settingsTarget, entry]));
  const summaries = new Map();
  let current = pages.keys().next().value;

  const heading = (element) => {
    const id = element.getAttribute("aria-labelledby");
    return id ? document.getElementById(id) : element;
  };
  const pageOf = (item) => item.closest("[data-settings-page]");
  // The stylesheet decides, from the room left by the sidebar.
  const showsOnePanel = () => window.getComputedStyle(sheet).position === "absolute";

  function setSummary(page, text, part = 0) {
    const parts = summaries.get(page) || [];
    parts[part] = text;
    summaries.set(page, parts);
    entries.get(page).querySelector("small").textContent = parts.filter(Boolean).join(" · ");
  }

  function select(id) {
    current = id;
    for (const [name, page] of pages) page.hidden = name !== id;
    for (const [name, entry] of entries) {
      if (name === id) entry.setAttribute("aria-current", "page");
      else entry.removeAttribute("aria-current");
    }
    view.querySelector(".is-found")?.classList.remove("is-found");
  }

  function openPage(id, target = null) {
    select(id);
    view.classList.add("is-page-open");
    onPageShown(id);
    if (target && target !== pages.get(id)) {
      target.classList.add("is-found");
      target.scrollIntoView({ block: "start" });
      heading(target).focus({ preventScroll: true });
      return;
    }
    sheet.scrollTop = 0;
    // A covered index would keep the focus.
    if (target || showsOnePanel()) heading(pages.get(id)).focus({ preventScroll: true });
  }

  function clearSearch() {
    search.value = "";
    renderResults();
  }

  function show() {
    clearSearch();
    if (showsOnePanel()) {
      select(current);
      view.classList.remove("is-page-open");
    } else openPage(current);
  }

  function showIndex() {
    view.classList.remove("is-page-open");
    const entry = results.hidden ? entries.get(current) : results.querySelector("button");
    (entry || search).focus();
  }

  function findItems(words) {
    const found = [];
    for (const item of view.querySelectorAll("[data-settings-item]")) {
      const page = pageOf(item);
      const title = normalize(heading(item).textContent);
      const topics = `${title} ${normalize(
        `${item.dataset.keywords || ""} ${page ? heading(page).textContent : ""}`,
      )}`;
      const body = ` ${normalize(item.textContent).replace(/[^\p{L}\p{N}/.]+/gu, " ")}`;
      const rank = [
        (word) => title.includes(word),
        (word) => topics.includes(word),
        (word) => topics.includes(word) || body.includes(` ${word}`),
      ].findIndex((matches) => words.every(matches));
      if (rank >= 0) found.push([rank, item]);
    }
    // The sort is stable: within each group the settings keep the page order.
    return found.sort((left, right) => left[0] - right[0]).map(([, item]) => item);
  }

  function highlighted(text, word) {
    const start = normalize(text).indexOf(word);
    if (start < 0 || normalize(text).length !== text.length) return [text];
    const mark = document.createElement("mark");
    mark.textContent = text.slice(start, start + word.length);
    return [text.slice(0, start), mark, text.slice(start + word.length)];
  }

  function resultEntry(item, word) {
    const page = pageOf(item);
    const id = page?.dataset.settingsPage;
    const entry = document.createElement("button");
    entry.type = "button";
    entry.className = "settings-entry";
    const icon = (page ? entries.get(id) : item).querySelector("svg").cloneNode(true);
    const text = document.createElement("span");
    const title = document.createElement("strong");
    title.append(...highlighted(heading(item).textContent.trim(), word));
    text.append(title);
    if (page && page !== item) {
      const section = document.createElement("small");
      section.textContent = heading(page).textContent;
      text.append(section);
    }
    entry.append(icon, text);
    entry.addEventListener("click", () => {
      if (page) openPage(id, item);
      else item.focus();
    });
    return entry;
  }

  function renderResults() {
    const words = normalize(search.value).split(/\s+/).filter(Boolean);
    nav.hidden = words.length > 0;
    results.hidden = !words.length;
    if (!words.length) {
      results.replaceChildren();
      return;
    }
    const items = findItems(words);
    if (items.length) {
      results.replaceChildren(...items.map((item) => resultEntry(item, words[0])));
      return;
    }
    const empty = document.createElement("p");
    empty.setAttribute("role", "status");
    empty.textContent = window.bureauI18n.t("settings.search.empty");
    results.replaceChildren(empty);
  }

  function moveFocus(event) {
    const list = [...(results.hidden ? nav : results).querySelectorAll("button")];
    const index = list.indexOf(document.activeElement);
    const next = {
      ArrowDown: index + 1, ArrowUp: index < 0 ? list.length - 1 : index - 1,
      Home: 0, End: list.length - 1,
    }[event.key];
    if (next === undefined || !list.length) return;
    event.preventDefault();
    list[(next + list.length) % list.length].focus();
  }

  for (const [id, entry] of entries) entry.addEventListener("click", () => openPage(id));
  for (const list of [nav, results]) list.addEventListener("keydown", moveFocus);
  for (const button of view.querySelectorAll(".settings-page-back")) {
    button.addEventListener("click", showIndex);
  }
  search.addEventListener("input", renderResults);
  search.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && search.value) {
      event.preventDefault();
      clearSearch();
    } else if (event.key === "ArrowDown") moveFocus(event);
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "/" || view.hidden || event.ctrlKey || event.metaKey || event.altKey
        || event.target.closest?.("input, textarea, select, dialog")) return;
    event.preventDefault();
    if (showsOnePanel()) view.classList.remove("is-page-open");
    search.focus();
  });
  new ResizeObserver(() => {
    if (!view.hidden && !view.classList.contains("is-page-open") && !showsOnePanel()) {
      openPage(current);
    }
  }).observe(view);
  select(current);

  // The tour shows a page and then puts everything back as it was.
  function capture() {
    const page = current;
    const open = view.classList.contains("is-page-open");
    const scroll = sheet.scrollTop;
    return () => {
      select(page);
      view.classList.toggle("is-page-open", open);
      sheet.scrollTop = scroll;
    };
  }

  return { capture, openPage, setSummary, show };
}
