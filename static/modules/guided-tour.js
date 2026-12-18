const STEPS = [
  ["welcome", null, "tour.welcome.title", null, null],
  ["sidebar", "sidebar", "tour.sidebar.title", "tour.sidebar.description", "tour.sidebar.example"],
  ["inspector", "inspectorPanel", "tour.inspector.title", "tour.inspector.description", "tour.inspector.example"],
  ["providers", "providerTiles", "tour.manage.title", "tour.manage.description", "tour.manage.example"],
  ["sidebar", "providerSelect", "tour.provider.title", "tour.provider.description", "tour.provider.example"],
  ["sidebar", "chatViewOptions", "tour.chats.title", "tour.chats.description", "tour.chats.example"],
  ["chat", "input", "tour.slash.title", "tour.slash.description", "tour.slash.example"],
  ["chat", "visibilityBtn", "tour.visibility.title", "tour.visibility.description", "tour.visibility.example"],
  ["chat", "messages", "tour.progress.title", "tour.progress.description", "tour.progress.example"],
  ["sidebar", "chatList", "tour.resume.title", "tour.resume.description", "tour.resume.example"],
  ["sidebar", "chatActions", "tour.sessionMenu.title", "tour.sessionMenu.description", "tour.sessionMenu.example"],
];
const SEEN_KEY = "bureau-guided-tour-seen";

export function initializeGuidedTour({
  window, document, sidebar, hasProvider, hasChats,
  messages, currentChatJob, abortBtn, steerBtn, sendBtn, beginPreview, fallbackFocus, showNotice,
}) {
  const byId = (id) => document.getElementById(id);
  const dialog = byId("tourDialog");
  const title = byId("tourTitle");
  const count = byId("tourStep");
  const description = byId("tourDescription");
  const welcome = byId("tourWelcome");
  const welcomeIntro = byId("tourWelcomeIntro");
  const welcomeDisclaimer = byId("tourWelcomeDisclaimer");
  const example = byId("tourExample");
  const exampleText = byId("tourExampleText");
  const jobControls = byId("tourJobControls");
  const back = dialog.querySelector('[data-tour-action="back"]');
  const next = dialog.querySelector('[data-tour-action="next"]');
  const t = (key, parameters) => window.bureauI18n.t(key, parameters);
  let step = 0;
  let highlighted = null;
  let frame = null;
  let observer;
  let controlsShown = "";
  let preview;
  let returnFocus;
  let started = false;

  function bounds(element, clip) {
    if (!element?.getClientRects().length || window.getComputedStyle(element).visibility !== "visible") return null;
    const rect = element.getBoundingClientRect();
    return Math.max(0, clip?.left ?? 0, rect.left) < Math.min(window.innerWidth, clip?.right ?? Infinity, rect.right)
      && Math.max(0, clip?.top ?? 0, rect.top) < Math.min(window.innerHeight, clip?.bottom ?? Infinity, rect.bottom)
      ? rect : null;
  }

  function scene(id) {
    const anchor = byId(id === "chatActions" ? "chatList" : id);
    if (id === "chatActions") {
      const target = [...anchor.querySelectorAll(".chat-actions-trigger")].find((trigger) => bounds(trigger));
      return {
        target: target || anchor,
        controls: ["tour.sessionMenu.copy", "tour.sessionMenu.forward", "tour.sessionMenu.pin"],
        sample: !target,
      };
    }
    if (id === "messages") {
      const job = currentChatJob();
      if (job) {
        const clip = messages.getBoundingClientRect();
        const target = [...messages.children].reverse().find((element) =>
          (element.dataset.jobActivity === job.id || element.dataset.jobPending === job.id)
          && bounds(element, clip));
        const controls = [];
        if (bounds(abortBtn)) controls.push(abortBtn.disabled ? "tour.progress.abortBusy" : "tour.progress.abort");
        if (bounds(steerBtn) && !steerBtn.disabled && !sendBtn.disabled && sendBtn.dataset.mode === "queue") {
          controls.push("tour.progress.guide");
        }
        if (bounds(sendBtn) && sendBtn.dataset.mode === "answer") controls.push("tour.progress.answer");
        return { target: target || anchor, controls, sample: !target };
      }
      return { target: anchor, sample: true };
    }
    const sample = id === "providerSelect" ? !hasProvider()
      : id === "chatList" ? !hasChats()
        : id === "providerTiles" ? !anchor.children.length : false;
    return { target: anchor, sample };
  }

  function setHighlight(target) {
    if (target === highlighted) return;
    highlighted?.classList.remove("tour-target");
    highlighted = target;
    highlighted?.classList.add("tour-target");
  }

  function placeCard(rect, centered = false) {
    const { width, height } = dialog.getBoundingClientRect();
    const margin = 12;
    const maxX = Math.max(margin, window.innerWidth - width - margin);
    const maxY = Math.max(margin, window.innerHeight - height - margin);
    const clampX = (x) => Math.max(margin, Math.min(maxX, x));
    const clampY = (y) => Math.max(margin, Math.min(maxY, y));
    let x = maxX;
    let y = margin;
    if (centered) {
      x = clampX((window.innerWidth - width) / 2);
      y = clampY((window.innerHeight - height) / 2);
    } else if (rect) {
      const { left, right, top, bottom } = rect;
      const centerX = clampX((left + right - width) / 2);
      const centerY = clampY((top + bottom - height) / 2);
      if (right + margin <= maxX) {
        x = right + margin; y = centerY;
      } else if (left - margin - width >= margin) {
        x = left - margin - width; y = centerY;
      } else if (bottom + margin <= maxY) {
        x = centerX; y = bottom + margin;
      } else if (top - margin - height >= margin) {
        x = centerX; y = top - margin - height;
      } else {
        x = centerX; y = top > window.innerHeight - bottom ? margin : maxY;
      }
    }
    dialog.style.left = `${x}px`;
    dialog.style.top = `${y}px`;
  }

  function updateScene() {
    const [, id] = STEPS[step];
    if (!id) {
      setHighlight(null);
      example.hidden = true;
      jobControls.hidden = true;
      placeCard(null, true);
      return;
    }
    const { target, controls = [], sample } = scene(id);
    const rect = bounds(target);
    setHighlight(rect ? target : null);
    example.hidden = Boolean(rect) && !sample;
    const controlList = controls.join(" ");
    if (controlList !== controlsShown) {
      controlsShown = controlList;
      jobControls.replaceChildren(...controls.map((control) => {
        const item = document.createElement("li");
        item.textContent = t(control);
        return item;
      }));
    }
    jobControls.hidden = !controls.length;

    placeCard(rect);
  }

  function scheduleUpdate() {
    if (frame !== null) return;
    frame = window.requestAnimationFrame(() => {
      frame = null;
      if (dialog.open) updateScene();
    });
  }

  function renderStep() {
    const [section, , titleKey, descriptionKey, exampleKey] = STEPS[step];
    preview.show(section);
    title.textContent = t(titleKey);
    const isWelcome = section === "welcome";
    description.hidden = isWelcome;
    welcome.hidden = !isWelcome;
    dialog.setAttribute(
      "aria-describedby",
      isWelcome ? "tourStep tourWelcomeIntro tourWelcomeDisclaimer" : "tourStep tourDescription",
    );
    if (isWelcome) {
      welcomeIntro.replaceChildren(...[
        "tour.welcome.intro1", "tour.welcome.intro2",
      ].map((key) => {
        const line = document.createElement("p");
        line.textContent = t(key);
        return line;
      }));
      welcomeDisclaimer.textContent = t("tour.welcome.disclaimer");
    } else {
      description.textContent = t(descriptionKey);
      exampleText.textContent = t(exampleKey);
    }
    count.textContent = t("tour.step", { step: step + 1, total: STEPS.length });
    back.disabled = step === 0;
    next.disabled = step === STEPS.length - 1;
    dialog.scrollTop = 0;
    if (dialog.open) {
      updateScene();
      title.focus({ preventScroll: true });
    }
  }

  function navigate(event) {
    const action = event.target.closest("[data-tour-action]")?.dataset.tourAction;
    if (action === "close") dialog.close();
    else if (action === "back" && step > 0) {
      step -= 1;
      renderStep();
    } else if (action === "next" && step < STEPS.length - 1) {
      step += 1;
      renderStep();
    }
  }

  function cleanup() {
    dialog.removeEventListener("click", navigate);
    window.removeEventListener("resize", scheduleUpdate);
    window.removeEventListener("scroll", scheduleUpdate, true);
    observer.disconnect();
    if (frame !== null) window.cancelAnimationFrame(frame);
    frame = null;
    setHighlight(null);
    preview.restore();
    const focus = bounds(returnFocus) && returnFocus !== document.body && !returnFocus.disabled
      ? returnFocus : fallbackFocus();
    focus.focus({ preventScroll: true });
    preview = null;
    returnFocus = null;
  }

  function openTour(source) {
    if (preview) return;
    returnFocus = source;
    preview = beginPreview();
    step = 0;
    renderStep();
    dialog.showModal();
    updateScene();
    title.focus({ preventScroll: true });
    dialog.addEventListener("click", navigate);
    dialog.addEventListener("close", cleanup, { once: true });
    window.addEventListener("resize", scheduleUpdate);
    window.addEventListener("scroll", scheduleUpdate, true);
    observer = new window.MutationObserver(scheduleUpdate);
    observer.observe(sidebar.closest(".app"), {
      childList: true, subtree: true, attributes: true,
      attributeFilter: ["class", "hidden", "disabled", "data-mode"],
    });
    started = true;
    try {
      window.localStorage.setItem(SEEN_KEY, "1");
    } catch (error) {
      showNotice(t("tour.storageError", { error: error.message }));
    }
  }

  const start = byId("startTourBtn");
  start.addEventListener("click", () => openTour(start));
  byId("bureauLogoTourBtn").addEventListener("click", () => {
    byId("bureauLogoDialog").close();
    openTour(byId("bureauLogoBtn"));
  });
  return {
    startOnFirstVisit() {
      if (started) return;
      try {
        if (window.localStorage.getItem(SEEN_KEY) === "1") return;
      } catch (error) {
        showNotice(t("tour.storageError", { error: error.message }));
        return;
      }
      if (!document.querySelector("dialog[open]")) openTour(document.activeElement);
    },
  };
}
