export function createMessageActions({ window, document, messagesEl, input, showNotice }) {
  let cancelActivePress = null;
  let openPanel = null;
  messagesEl.addEventListener("scroll", () => {
    cancelActivePress?.();
    if (openPanel?.matches(":popover-open")) openPanel.hidePopover();
  });

  function attachReceivedMessageActions(message, text) {
    if (!text) return;
    let timer = null;
    let pointer = null;
    let panel = null;

    function cancelPress() {
      if (timer !== null) window.clearTimeout(timer);
      timer = null;
      pointer = null;
      if (cancelActivePress === cancelPress) cancelActivePress = null;
    }

    function openMenu(x, y) {
      if (!panel) {
        panel = document.createElement("div");
        panel.className = "chat-actions-popover";
        panel.setAttribute("popover", "auto");
        panel.setAttribute("role", "group");
        panel.setAttribute("aria-label", window.bureauI18n.t("chat.message.actions"));
        function createAction(label, paths) {
          const button = document.createElement("button");
          button.type = "button";
          const icon = document.createElement("span");
          icon.className = "chat-action-icon";
          icon.setAttribute("aria-hidden", "true");
          const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
          svg.setAttribute("viewBox", "0 0 24 24");
          for (const data of paths) {
            const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
            path.setAttribute("d", data);
            svg.appendChild(path);
          }
          icon.appendChild(svg);
          const caption = document.createElement("span");
          caption.textContent = window.bureauI18n.t(label);
          button.append(icon, caption);
          return button;
        }
        const copy = createAction("chat.message.copy", [
          "M8 8V5.75A1.75 1.75 0 0 1 9.75 4h8.5A1.75 1.75 0 0 1 20 5.75v11.5A1.75 1.75 0 0 1 18.25 19H16",
          "M5.75 8h8.5A1.75 1.75 0 0 1 16 9.75v10.5A1.75 1.75 0 0 1 14.25 22h-8.5A1.75 1.75 0 0 1 4 20.25V9.75A1.75 1.75 0 0 1 5.75 8Z",
        ]);
        copy.addEventListener("click", async () => {
          panel.hidePopover();
          try {
            await window.navigator.clipboard.writeText(text);
          } catch {
            showNotice(window.bureauI18n.t("chat.message.copyFailed"));
          }
        });
        const quote = createAction("chat.message.quote", [
          "M10 11H5V6h5v5c0 3-1 5-4 7",
          "M19 11h-5V6h5v5c0 3-1 5-4 7",
        ]);
        quote.addEventListener("click", () => {
          panel.hidePopover();
          const start = input.selectionStart;
          const before = input.value.slice(0, start);
          const after = input.value.slice(start);
          const prefix = before && !before.endsWith("\n\n")
            ? before.endsWith("\n") ? "\n" : "\n\n" : "";
          const quoted = text.replace(/\r\n?/g, "\n").split("\n").map((line) => `> ${line}`).join("\n");
          const suffix = after && !after.startsWith("\n\n")
            ? after.startsWith("\n") ? "\n" : "\n\n" : after ? "" : "\n\n";
          input.setRangeText(`${prefix}${quoted}${suffix}`, start, start, "end");
          input.dispatchEvent(new window.Event("input", { bubbles: true }));
          input.focus();
        });
        panel.append(copy, quote);
        message.appendChild(panel);
      }
      panel.children[1].disabled = input.disabled;
      if (panel.matches(":popover-open")) panel.hidePopover();
      panel.showPopover();
      openPanel = panel;
      const bounds = panel.getBoundingClientRect();
      panel.style.left = `${Math.max(8, Math.min(x, window.innerWidth - bounds.width - 8))}px`;
      panel.style.top = `${Math.max(8, Math.min(y, window.innerHeight - bounds.height - 8))}px`;
    }

    function isInteractive(target) {
      return !!target.closest("a, button, input, textarea, select, summary, [popover]");
    }

    message.tabIndex = 0;
    message.addEventListener("pointerdown", (event) => {
      if (!event.isPrimary || event.button !== 0 || isInteractive(event.target)) return;
      cancelActivePress?.();
      cancelPress();
      pointer = { id: event.pointerId, x: event.clientX, y: event.clientY };
      cancelActivePress = cancelPress;
      timer = window.setTimeout(() => {
        timer = null;
        if (pointer && message.isConnected) openMenu(pointer.x, pointer.y);
      }, 550);
    });
    message.addEventListener("pointermove", (event) => {
      if (pointer && event.pointerId === pointer.id
        && Math.hypot(event.clientX - pointer.x, event.clientY - pointer.y) > 10) cancelPress();
    });
    message.addEventListener("pointerup", cancelPress);
    message.addEventListener("pointercancel", cancelPress);
    message.addEventListener("pointerleave", cancelPress);
    message.addEventListener("contextmenu", (event) => {
      if (isInteractive(event.target)) return;
      event.preventDefault();
      cancelPress();
      const bounds = message.getBoundingClientRect();
      openMenu(event.clientX || bounds.left, event.clientY || bounds.bottom);
    });
  }
  return { attachReceivedMessageActions };
}
