export function createChatActions({ document, window, getCurrentChatId, formatChatTimestamp, formatChatUsage, providerDisplayName, providerDefinition, providerSupports, openChat, renameChat, setChatPinned, deleteChat, copyChat, sendChatToBureau, showNotice }) {
  function createChatListItem(c, folderName = "") {
    // Icona piena: lo stile la riempie invece di tracciarne il contorno.
    const pinIcon = ["M17 4a2 2 0 0 0-2-2H9c-1.1 0-2 .9-2 2v7l-2 3v2h6v5l1 1 1-1v-5h6v-2l-2-3z"];
    const item = document.createElement("div");
    item.className = "chat-item" + (c.id === getCurrentChatId() ? " active" : "")
      + (c.running ? " running" : "") + (c.pinned ? " pinned" : "");
    const titleWrap = document.createElement("span");
    titleWrap.className = "chat-title-wrap";
    const title = document.createElement("span");
    title.className = "chat-title";
    title.textContent = c.title || window.bureauI18n.t("chat.title.untitled");
    if (c.pinned) {
      const pin = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      pin.setAttribute("class", "chat-pin-icon");
      pin.setAttribute("viewBox", "0 0 24 24");
      pin.setAttribute("aria-label", window.bureauI18n.t("chat.pin.pinned"));
      pin.setAttribute("role", "img");
      for (const pathData of pinIcon) {
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", pathData);
        pin.appendChild(path);
      }
      title.prepend(pin);
    }
    titleWrap.appendChild(title);
    const timestamp = formatChatTimestamp(c.last_message_at);
    const usage = formatChatUsage(c.usage, true);
    const providerLabel = providerDisplayName(c.provider || "copilot");
    const iconUrl = providerDefinition(c.provider || "copilot")?.mono_icon;
    const metadata = document.createElement("span");
    metadata.className = "chat-metadata";
    // Providers without a monochrome icon keep their name as text.
    metadata.textContent = [iconUrl ? null : providerLabel, folderName, timestamp, usage, c.worktree?.branch]
      .filter(Boolean).join(" · ");
    if (iconUrl) {
      const icon = document.createElement("span");
      icon.className = "chat-provider-icon";
      icon.style.setProperty("--provider-icon", `url("${iconUrl}")`);
      icon.title = providerLabel;
      icon.setAttribute("role", "img");
      icon.setAttribute("aria-label", providerLabel);
      metadata.prepend(icon);
    }
    titleWrap.appendChild(metadata);
    if (c.unread && !c.running) {
      const unread = document.createElement("span");
      unread.className = "chat-unread-dot";
      unread.setAttribute("role", "img");
      unread.setAttribute("aria-label", window.bureauI18n.t("chat.unread"));
      item.append(unread);
    }
    item.append(titleWrap);
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "chat-actions-trigger";
    const triggerIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    triggerIcon.setAttribute("width", "18");
    triggerIcon.setAttribute("height", "18");
    triggerIcon.setAttribute("viewBox", "0 0 24 24");
    triggerIcon.setAttribute("fill", "currentColor");
    triggerIcon.setAttribute("aria-hidden", "true");
    for (const cy of ["5", "12", "19"]) {
      const dot = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      dot.setAttribute("cx", "12");
      dot.setAttribute("cy", cy);
      dot.setAttribute("r", "2");
      triggerIcon.appendChild(dot);
    }
    trigger.appendChild(triggerIcon);
    trigger.setAttribute("aria-label", window.bureauI18n.t(
      "chat.actions.forTitle", { title: c.title || "" },
    ));
    trigger.setAttribute("aria-expanded", "false");
    trigger.addEventListener("click", (event) => event.stopPropagation());

    const panel = document.createElement("div");
    panel.className = "chat-actions-popover";
    panel.setAttribute("popover", "auto");
    panel.setAttribute("role", "group");
    panel.setAttribute("aria-label", window.bureauI18n.t("chat.actions.group"));
    panel.addEventListener("click", (event) => event.stopPropagation());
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
    populateChatActionsMenu(panel, c);
    item.append(trigger, panel);
    trigger.popoverTargetElement = panel;
    item.addEventListener("click", () => openChat(c.id));
    return item;
  }

  function populateChatActionsMenu(panel, c) {
    const pinIcon = ["M17 4a2 2 0 0 0-2-2H9c-1.1 0-2 .9-2 2v7l-2 3v2h6v5l1 1 1-1v-5h6v-2l-2-3z"];
    panel.replaceChildren?.();
    const addAction = (icon, label, action, className = "") => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = className;
      const symbol = document.createElement("span");
      symbol.className = "chat-action-icon";
      symbol.setAttribute("aria-hidden", "true");
      if (Array.isArray(icon)) {
        const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("viewBox", "0 0 24 24");
        for (const pathData of icon) {
          const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
          path.setAttribute("d", pathData);
          svg.appendChild(path);
        }
        symbol.appendChild(svg);
      } else {
        symbol.textContent = icon;
      }
      const text = document.createElement("span");
      text.textContent = label;
      button.append(symbol, text);
      button.addEventListener("click", () => {
        panel.hidePopover();
        return action();
      });
      panel.appendChild(button);
    };
    if (providerSupports(c.provider || "cli", "copy")) {
      addAction([
        "M8 8V5.75A1.75 1.75 0 0 1 9.75 4h8.5A1.75 1.75 0 0 1 20 5.75v11.5A1.75 1.75 0 0 1 18.25 19H16",
        "M5.75 8h8.5A1.75 1.75 0 0 1 16 9.75v10.5A1.75 1.75 0 0 1 14.25 22h-8.5A1.75 1.75 0 0 1 4 20.25V9.75A1.75 1.75 0 0 1 5.75 8Z",
      ], window.bureauI18n.t("chat.action.copy"), async () => {
        try {
          await copyChat(c.id);
        } catch (error) {
          showNotice(error.message);
        }
      });
    }
    if (providerSupports(c.provider || "cli", "transfer")) {
      addAction([
        "M14 5l7 7-7 7",
        "M21 12H9a5 5 0 0 0-5 5v2",
      ], window.bureauI18n.t("chat.action.forward"), async () => {
        try {
          await sendChatToBureau(c.id);
        } catch (error) {
          showNotice(error.message);
        }
      });
    }
    addAction(pinIcon, window.bureauI18n.t(
      c.pinned ? "chat.action.unpin" : "chat.action.pin",
    ), async () => {
      try {
        await setChatPinned(c.id, !c.pinned);
      } catch (error) {
        showNotice(error.message);
      }
    }, "pin-chat-action");
    if (providerSupports(c.provider || "copilot", "rename")) {
      addAction([
        "M4 16L16 4a2.1 2.1 0 0 1 3 0l1 1a2.1 2.1 0 0 1 0 3L8 20H4Z",
        "M14 6l4 4",
      ], window.bureauI18n.t("chat.action.rename"), () => renameChat(c.id, c.title || ""));
    }
    addAction([
      "M3 6h18",
      "M9 6V4h6v2",
      "M6 6l1 15h10l1-15",
    ], window.bureauI18n.t("chat.action.delete"), () => deleteChat(c.id), "delete-chat-action");
  }
  return { createChatListItem, populateChatActionsMenu };
}

export function installChatActionsScroll(chatListEl) {
  chatListEl.addEventListener("scroll", () => {
    chatListEl.querySelector(".chat-actions-popover:popover-open")?.hidePopover();
  });
}
