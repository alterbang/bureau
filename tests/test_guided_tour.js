const assert = require("node:assert/strict");
const { getEventListeners } = require("node:events");
const en = require("../bureau/locales/en.json");

(async () => {
  const { initializeGuidedTour } = await import("../static/modules/guided-tour.js");
  let focus;
  class Element extends EventTarget {
    constructor() {
      super();
      const classes = new Set();
      this.classList = { add: (name) => classes.add(name), remove: (name) => classes.delete(name), contains: (name) => classes.has(name) };
      this.dataset = {};
      this.style = {};
      this.hidden = false;
      this.children = [];
      this.attributes = {};
    }
    focus() { focus = this; }
    setAttribute(name, value) { this.attributes[name] = value; }
    getClientRects() { return this.hidden ? [] : [this.getBoundingClientRect()]; }
    getBoundingClientRect() { return this.rect || { left: 20, right: 125, top: 20, bottom: 120, height: 100, width: 105 }; }
    querySelectorAll() { return this.menuTriggers || []; }
    replaceChildren(...children) { this.children = children; }
  }
  const ids = ["tourDialog", "tourTitle", "tourStep", "tourDescription", "tourWelcome",
    "tourWelcomeIntro", "tourWelcomeDisclaimer", "tourExample",
    "tourExampleText", "tourJobControls", "startTourBtn", "providerTiles", "providerSelect",
    "chatViewOptions", "chatList", "input", "visibilityBtn", "messages",
    "bureauLogoTourBtn", "bureauLogoDialog", "bureauLogoBtn"];
  ids.push("inspectorPanel");
  const nodes = Object.fromEntries(ids.map((id) => [id, new Element()]));
  const { tourDialog, tourTitle, tourStep, startTourBtn, tourWelcome, tourWelcomeIntro,
    tourWelcomeDisclaimer, tourExample, tourJobControls,
    providerSelect, chatList, messages } = nodes;
  const steps = { back: new Element(), next: new Element(), close: new Element() };
  tourDialog.open = false;
  tourDialog.showModal = () => { tourDialog.open = true; };
  tourDialog.close = () => { tourDialog.open = false; tourDialog.dispatchEvent(new Event("close")); };
  tourDialog.querySelector = (selector) => steps[selector.split('"')[1]];
  const press = (action) => {
    const event = new Event("click");
    Object.defineProperty(event, "target", { value: { closest: () => ({ dataset: { tourAction: action } }) } });
    tourDialog.dispatchEvent(event);
  };
  const document = { getElementById: (id) => nodes[id], createElement: () => new Element(),
    querySelector: () => null, activeElement: nodes.input };
  const window = new EventTarget();
  let observer;
  const frames = new Map();
  let frameId = 0;
  const flush = () => {
    for (const [id, callback] of frames) { frames.delete(id); callback(); }
  };
  const fail = () => assert.fail("The tour tried to perform a real action");
  const storage = new Map();
  Object.assign(window, {
    innerWidth: 900, innerHeight: 800,
    getComputedStyle: () => ({ visibility: "visible" }),
    requestAnimationFrame: (callback) => { frames.set(++frameId, callback); return frameId; },
    cancelAnimationFrame: (id) => frames.delete(id),
    MutationObserver: class {
      constructor(callback) { this.callback = callback; observer = this; }
      observe() { this.connected = true; }
      disconnect() { this.connected = false; }
    },
    bureauI18n: { t: (key, parameters = {}) => en[key].replace(/\{(\w+)\}/g, (_, name) => parameters[name]), change: fail },
    fetch: fail, EventSource: fail,
    localStorage: { getItem: (key) => storage.get(key), setItem(key, value) {
      assert.equal(key, "bureau-guided-tour-seen");
      storage.set(key, value);
    } },
  });
  const [sidebar, abortBtn, steerBtn, sendBtn] = Array.from({ length: 4 }, () => new Element());
  nodes.sidebar = sidebar;
  sidebar.closest = () => sidebar;
  const state = { provider: "sample", chat: "chat-1", draft: "unfinished message", streams: 1, job: null };
  Object.defineProperty(providerSelect, "value", { get: () => state.provider, set: fail });
  for (const element of [providerSelect, chatList, abortBtn, steerBtn, sendBtn]) element.click = fail;
  const readOnlyState = () => [state.provider, state.chat, state.draft, state.streams];
  const initial = readOnlyState();
  const visited = [];
  let restored = 0;
  const dependencies = {
    window, document, sidebar, messages, abortBtn, steerBtn, sendBtn,
    hasProvider: () => state.available, hasChats: () => Boolean(state.chat), currentChatJob: () => state.job,
    beginPreview: () => ({ show: (section) => visited.push(section), restore: () => { restored += 1; } }),
    fallbackFocus: () => nodes.input, showNotice: fail,
  };
  const { startOnFirstVisit } = initializeGuidedTour(dependencies);
  assert.equal(tourDialog.open, false);
  startOnFirstVisit();
  assert.equal(tourDialog.open, true);
  assert.equal(focus, tourTitle);
  assert.equal(tourStep.textContent, "Step 1 of 11");
  assert.equal(tourTitle.textContent, en["tour.welcome.title"]);
  assert.equal(tourWelcome.hidden, false);
  assert.deepEqual(tourWelcomeIntro.children.map((line) => line.textContent), [
    en["tour.welcome.intro1"], en["tour.welcome.intro2"],
  ]);
  assert.equal(tourWelcomeDisclaimer.textContent, en["tour.welcome.disclaimer"]);
  assert.equal(tourDialog.attributes["aria-describedby"], "tourStep tourWelcomeIntro tourWelcomeDisclaimer");
  press("next");
  assert.equal(tourTitle.textContent, en["tour.sidebar.title"]);
  assert.equal(tourWelcome.hidden, true);
  assert.equal(tourDialog.attributes["aria-describedby"], "tourStep tourDescription");
  press("next");
  assert.equal(tourTitle.textContent, en["tour.inspector.title"]);
  assert.equal(nodes.inspectorPanel.classList.contains("tour-target"), true);
  press("close");
  assert.equal(focus, nodes.input);
  startOnFirstVisit();
  assert.equal(tourDialog.open, false);
  for (let index = 0; index < 11; index += 1) {
    startTourBtn.dispatchEvent(new Event("click"));
    assert.equal(tourDialog.open, true);
    assert.equal(tourStep.textContent, "Step 1 of 11");
    assert.equal(focus, tourTitle);
    assert.equal(steps.back.disabled, true);
    assert.equal(tourExample.hidden, true);
    assert.equal(getEventListeners(tourDialog, "click").length, 1);
    for (let j = 0; j < index; j += 1) press("next");
    assert.equal(tourStep.textContent, `Step ${index + 1} of 11`);
    assert.equal(steps.next.disabled, index === 10);
    if (index === 10) {
      press("back");
      assert.equal(tourStep.textContent, "Step 10 of 11");
      press("next");
      assert.deepEqual(tourJobControls.children.map((element) => element.textContent), [
        en["tour.sessionMenu.copy"], en["tour.sessionMenu.forward"], en["tour.sessionMenu.pin"],
      ]);
      assert.equal(tourExample.hidden, false, "Show an explanation when no session menu is visible");
    }
    press("close");
    assert.equal(focus, startTourBtn);
    assert.equal(tourDialog.open, false);
    assert.equal(observer.connected, false);
    assert.equal(getEventListeners(tourDialog, "click").length, 0);
    assert.equal(getEventListeners(window, "resize").length, 0);
  }

  state.available = true;
  startTourBtn.dispatchEvent(new Event("click"));
  press("next");
  assert.equal(nodes.sidebar.classList.contains("tour-target"), true);
  press("next");
  assert.equal(nodes.inspectorPanel.classList.contains("tour-target"), true);
  press("next");
  const providerCardLeft = tourDialog.style.left;
  assert.equal(nodes.providerTiles.classList.contains("tour-target"), true);
  press("next");
  assert.equal(providerSelect.classList.contains("tour-target"), true);
  press("next");
  assert.equal(nodes.chatViewOptions.classList.contains("tour-target"), true);
  nodes.input.rect = { left: 600, right: 800, top: 720, bottom: 765 };
  press("next");
  assert.equal(nodes.input.classList.contains("tour-target"), true);
  assert.notEqual(tourDialog.style.left, providerCardLeft);
  press("next");
  assert.equal(nodes.visibilityBtn.classList.contains("tour-target"), true);
  nodes.visibilityBtn.hidden = true;
  window.dispatchEvent(new Event("resize"));
  flush();
  assert.equal(nodes.visibilityBtn.classList.contains("tour-target"), false);
  assert.equal(tourExample.hidden, false);
  press("next");
  assert.equal(tourExample.hidden, false);
  state.job = { id: "job-1" };
  const progress = new Element();
  progress.dataset.jobPending = state.job.id;
  messages.children.push(progress);
  steerBtn.hidden = true;
  observer.callback();
  flush();
  assert.equal(progress.classList.contains("tour-target"), true);
  assert.deepEqual(tourJobControls.children.map((element) => element.textContent), [en["tour.progress.abort"]]);
  steerBtn.hidden = false;
  sendBtn.dataset.mode = "queue";
  observer.callback();
  flush();
  assert.deepEqual(tourJobControls.children.map((element) => element.textContent), [
    en["tour.progress.abort"], en["tour.progress.guide"],
  ]);
  progress.textContent = "More job output";
  observer.callback();
  flush();
  assert.equal(progress.textContent, "More job output");
  state.job = null;
  messages.children = [];
  observer.callback();
  flush();
  assert.equal(tourExample.hidden, false);
  assert.equal(progress.classList.contains("tour-target"), false);
  press("next");
  assert.equal(chatList.classList.contains("tour-target"), true);
  const hiddenMenuTrigger = new Element();
  hiddenMenuTrigger.hidden = true;
  const menuTrigger = new Element();
  nodes.chatList.menuTriggers = [hiddenMenuTrigger, menuTrigger];
  press("next");
  assert.equal(menuTrigger.classList.contains("tour-target"), true);
  assert.deepEqual(tourJobControls.children.map((element) => element.textContent), [
    en["tour.sessionMenu.copy"], en["tour.sessionMenu.forward"], en["tour.sessionMenu.pin"],
  ]);
  tourDialog.close(); // Native dismissal, e.g. Escape.
  assert.deepEqual(readOnlyState(), initial);
  assert.equal(focus, startTourBtn);
  assert.equal(restored, 13);
  assert.deepEqual(visited.slice(-11), [
    "welcome", "sidebar", "inspector", "providers", "sidebar", "sidebar",
    "chat", "chat", "chat", "sidebar", "sidebar",
  ]);
  const { bureauLogoTourBtn, bureauLogoDialog, bureauLogoBtn } = nodes;
  bureauLogoDialog.open = true;
  bureauLogoDialog.close = () => { bureauLogoDialog.open = false; };
  tourDialog.showModal = () => {
    assert.equal(bureauLogoDialog.open, false);
    tourDialog.open = true;
  };
  bureauLogoTourBtn.dispatchEvent(new Event("click"));
  assert.equal(tourDialog.open, true);
  assert.equal(tourTitle.textContent, en["tour.welcome.title"]);
  press("close");
  assert.equal(focus, bureauLogoBtn);

  initializeGuidedTour(dependencies).startOnFirstVisit();
  assert.equal(tourDialog.open, false, "A fresh instance must honor the saved marker");
  console.log("Tour starts once, highlights live controls, and restores view and focus on exit.");
})().catch((error) => { console.error(error); process.exitCode = 1; });
