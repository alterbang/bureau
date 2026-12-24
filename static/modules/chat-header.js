export function initializeBureauLogo(document) {
  const trigger = document.getElementById("bureauLogoBtn");
  const dialog = document.getElementById("bureauLogoDialog");
  trigger.addEventListener("click", () => {
    if (!dialog.open) dialog.showModal();
  });
  dialog.addEventListener("click", (event) => {
    if (event.target !== dialog) return;
    const bounds = dialog.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right
      || event.clientY < bounds.top || event.clientY > bounds.bottom) {
      dialog.close();
    }
  });
}

export function initializeChatVisibility({ document, messagesEl, localStorage, showNotice, i18n }) {
  const controls = document.querySelectorAll("[data-chat-visibility]");
  for (const control of controls) {
    const kind = control.dataset.chatVisibility;
    const key = `copilot-chat-visibility-${kind}`;
    const apply = () => messagesEl.classList.toggle(`hide-chat-${kind}`, !control.checked);
    try {
      control.checked = localStorage.getItem(key) !== "disabled";
    } catch (error) {
      showNotice(i18n.t("chat.visibility.read_error", { error: error.message }));
    }
    apply();
    control.addEventListener("change", () => {
      apply();
      try {
        localStorage.setItem(key, control.checked ? "enabled" : "disabled");
      } catch (error) {
        showNotice(i18n.t("chat.visibility.save_error", { error: error.message }));
      }
    });
  }
}

export function bindHeaderPopover(trigger, panel, window) {
  if (!trigger || !panel) return;
  panel.addEventListener("toggle", (event) => {
    trigger.setAttribute("aria-expanded", String(event.newState === "open"));
    if (event.newState === "open") {
      const anchor = trigger.getBoundingClientRect();
      const bounds = panel.getBoundingClientRect();
      panel.style.left = `${Math.max(8, Math.min(anchor.right - bounds.width, window.innerWidth - bounds.width - 8))}px`;
      const top = anchor.bottom + 4 + bounds.height <= window.innerHeight - 8
        ? anchor.bottom + 4 : anchor.top - bounds.height - 4;
      panel.style.top = `${Math.max(8, Math.min(top, window.innerHeight - bounds.height - 8))}px`;
    }
  });
}

export function renderChatHeaderTitle({
  heading, actionsBtn, actionsPanel, currentChatId, listedChats, document,
  basePageTitle, i18n, populateChatActionsMenu, sectionTitle,
}) {
  // A section such as Settings replaces the chat in the top bar.
  const activeChat = !sectionTitle && currentChatId
    ? listedChats.find((chat) => chat.id === currentChatId)
    : null;
  const activeTitle = activeChat ? (activeChat.title || i18n.t("chat.title.untitled")) : "";
  if (heading) {
    if (activeChat) {
      heading.textContent = activeTitle;
      heading.title = activeTitle;
      heading.classList.remove("is-placeholder");
    } else if (sectionTitle) {
      heading.textContent = sectionTitle;
      heading.title = "";
      heading.classList.remove("is-placeholder");
    } else {
      heading.textContent = i18n.t("chat.newHeading");
      heading.title = "";
      heading.classList.add("is-placeholder");
    }
  }
  const baseTitle = basePageTitle || document.title || "Bureau";
  document.title = activeChat ? `${activeTitle} | ${baseTitle}` : baseTitle;
  if (actionsBtn && actionsPanel) {
    if (activeChat) {
      actionsBtn.hidden = false;
      actionsBtn.setAttribute("aria-label", i18n.t(
        "chat.actions.forTitle", { title: activeChat.title || "" },
      ));
      populateChatActionsMenu(actionsPanel, activeChat);
    } else {
      actionsBtn.hidden = true;
      actionsBtn.setAttribute("aria-expanded", "false");
      if (actionsPanel.matches?.(":popover-open")) actionsPanel.hidePopover();
      actionsPanel.replaceChildren?.();
    }
  }
}
