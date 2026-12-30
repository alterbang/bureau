export function createMessageRenderer({ window, document, messagesEl, renderMarkdown, showChatRewindDialog, attachReceivedMessageActions = () => {} }) {
  function formatMessageTime(ts) {
    const date = ts ? new Date(ts) : new Date();
    if (Number.isNaN(date.getTime())) return null;
    return date.toLocaleTimeString(window.bureauI18n.language, { hour: "2-digit", minute: "2-digit" });
  }

  function displayUserMessage(text) {
    return text === "Analizza i file allegati.\n🖼️" ? "🖼️" : text;
  }

  const thinkingPhrases = window.bureauI18n.t("chat.thinkingPhrases").split("|");

  const THINKING_PHRASE_INTERVAL_MS = 5000;

  function setThinkingMessage(pending, advance = false, now = Date.now()) {
    if (!pending.classList.contains("thinking")) return;
    const label = pending.querySelector(".thinking-label");
    if (!label) return;
    const previous = Number(pending.dataset.thinkingIndex);
    const lastUpdated = Number(pending.dataset.thinkingUpdatedAt);
    if (advance && Number.isFinite(lastUpdated)
      && now - lastUpdated < THINKING_PHRASE_INTERVAL_MS) return;
    const index = Number.isInteger(previous)
      ? advance ? (previous + 1) % thinkingPhrases.length : previous
      : Math.floor(Math.random() * thinkingPhrases.length);
    pending.dataset.thinkingIndex = String(index);
    pending.dataset.thinkingUpdatedAt = String(now);
    label.textContent = thinkingPhrases[index];
  }

  function restoreThinkingState(pending, job) {
    if (Number.isInteger(job.thinkingIndex)
      && job.thinkingIndex >= 0 && job.thinkingIndex < thinkingPhrases.length) {
      pending.dataset.thinkingIndex = String(job.thinkingIndex);
      pending.dataset.thinkingUpdatedAt = String(job.thinkingUpdatedAt || Date.now());
      pending.querySelector(".thinking-label").textContent = thinkingPhrases[job.thinkingIndex];
    } else {
      setThinkingMessage(pending);
      job.thinkingIndex = Number(pending.dataset.thinkingIndex);
      job.thinkingUpdatedAt = Number(pending.dataset.thinkingUpdatedAt);
    }
  }

  function renderUserMessage(el, text) {
    const parts = [];
    let inCodeBlock = false;
    for (const line of text.match(/[^\n]*\n|[^\n]+$/g) || []) {
      const quoted = !inCodeBlock && /^ {0,3}>/.test(line);
      const previous = parts[parts.length - 1];
      if (previous?.quoted === quoted) previous.text += line;
      else parts.push({ quoted, text: line });
      if (!quoted && (line.match(/```/g) || []).length % 2) inCodeBlock = !inCodeBlock;
    }
    if (!parts.some((part) => part.quoted)) {
      el.textContent = text;
      return;
    }
    for (const part of parts) {
      if (!part.quoted) {
        el.appendChild(document.createTextNode(part.text));
      } else {
        const quote = document.createElement("div");
        quote.className = "user-message-quote";
        quote.innerHTML = renderMarkdown(part.text.replace(/\n$/, ""));
        el.appendChild(quote);
      }
    }
  }

  function addMessage(
    text, cls, model, ts, usage, attachments = [], autoModel = false,
    eventId = null, rewindChatId = null, statusTitle = "",
  ) {
    const el = document.createElement("div");
    el.className = `msg ${cls}`;
    if (el.classList.contains("pending")) {
      el.classList.add("thinking");
      el.setAttribute("role", "status");
      const label = document.createElement("span");
      label.className = "thinking-label";
      label.textContent = text.replace(/\.{3}$/, "");
      const dots = document.createElement("span");
      dots.className = "thinking-dots";
      dots.setAttribute("aria-hidden", "true");
      for (let index = 0; index < 3; index += 1) {
        dots.appendChild(document.createElement("span"));
      }
      const content = document.createElement("span");
      content.className = "pending-content";
      content.hidden = true;
      el.append(label, content, dots);
      setThinkingMessage(el);
    } else if (cls.includes("status")) {
      const title = document.createElement("strong");
      title.className = "msg-status-title";
      title.textContent = statusTitle || window.bureauI18n.t("chat.status.title");
      const content = document.createElement("div");
      content.className = "msg-status-content";
      content.innerHTML = renderMarkdown(text);
      el.append(title, content);
    } else if (cls.includes("thought")) {
      const disclosure = document.createElement("details");
      disclosure.className = "thought-disclosure";
      const summary = document.createElement("summary");
      summary.textContent = window.bureauI18n.t("chat.thought");
      const content = document.createElement("div");
      content.className = "thought-content";
      disclosure.append(summary, content);
      content.innerHTML = renderMarkdown(text);
      el.append(disclosure);
    } else if (cls.startsWith("bot")) {
      el.innerHTML = renderMarkdown(text);
      el.querySelectorAll(".message-image img").forEach((image) => {
        image.addEventListener("error", () => {
          const error = document.createElement("span");
          error.className = "message-image-error";
          error.textContent = image.alt
            ? window.bureauI18n.t("chat.image.unavailableWithAlt", { alt: image.alt })
            : window.bureauI18n.t("chat.image.unavailable");
          image.replaceWith(error);
        }, { once: true });
      });
    } else if (cls === "user" && /^\/(?:badge|bureau)$/i.test(text)) {
      el.classList.add("badge-message");
      // A background image lets CSS follow the theme.
      const image = document.createElement("div");
      image.className = "badge-message-image";
      image.setAttribute("role", "img");
      image.setAttribute("aria-label", window.bureauI18n.t("chat.badge.image"));
      el.appendChild(image);
    } else {
      renderUserMessage(el, text);
      const imageFiles = attachments.filter((file) => file.type.startsWith("image/"));
      if (imageFiles.length) {
        const previews = document.createElement("div");
        previews.className = "message-attachment-previews";
        imageFiles.forEach((file) => {
          const image = document.createElement("img");
          const imageUrl = URL.createObjectURL(file);
          image.src = imageUrl;
          image.alt = file.name;
          image.addEventListener("load", () => URL.revokeObjectURL(imageUrl), { once: true });
          image.addEventListener("error", () => URL.revokeObjectURL(imageUrl), { once: true });
          previews.appendChild(image);
        });
        el.appendChild(previews);
      }
    }
    if (!cls.includes("pending") && !cls.includes("error") && !cls.includes("thought")) {
      const metadata = document.createElement("div");
      metadata.className = "msg-metadata";
      if (model) {
        const tag = document.createElement("button");
        tag.type = "button";
        tag.className = "model-tag";
        tag.textContent = `${model}${autoModel ? " (Auto)" : ""}`;
        metadata.appendChild(tag);
      }
      const credits = formatChatUsage(usage, true);
      const tokens = Number.isSafeInteger(usage?.total_tokens) && usage.total_tokens >= 0
        ? window.bureauI18n.t("usage.details.tokens", {
          count: new Intl.NumberFormat(window.bureauI18n.language).format(usage.total_tokens),
        }) : null;
      if (credits || tokens) {
        const cost = document.createElement("button");
        cost.type = "button";
        cost.className = "msg-credits";
        cost.textContent = credits || tokens;
        metadata.appendChild(cost);
      }
      if (Number.isFinite(usage?.cached_percent)
        && usage.cached_percent >= 0 && usage.cached_percent <= 100) {
        const cached = document.createElement("button");
        cached.type = "button";
        cached.className = "msg-cached";
        cached.textContent = `${new Intl.NumberFormat(window.bureauI18n.language, {
          maximumFractionDigits: 1,
        }).format(usage.cached_percent)}%`;
        metadata.appendChild(cached);
      }
      if (cls === "user" && eventId && rewindChatId) {
        attachMessageRewindMenu(metadata, rewindChatId, eventId);
      }
      const time = formatMessageTime(ts);
      if (time) {
        const timeEl = document.createElement("span");
        timeEl.className = "msg-time";
        timeEl.textContent = time;
        metadata.appendChild(timeEl);
      }
      if (metadata.childElementCount) {
        attachMetadataPopover(metadata, model, usage, autoModel);
        el.appendChild(metadata);
      }
    }
    if (cls === "bot") attachReceivedMessageActions(el, text);
    messagesEl.appendChild(el);
    messagesEl.scrollTop = messagesEl.scrollHeight;
    return el;
  }

  function attachMessageRewindMenu(metadata, chatId, eventId) {
    metadata.classList.add("has-rewind-actions");
    const trigger = document.createElement("button");
    trigger.type = "button";
    trigger.className = "message-actions-trigger";
    trigger.setAttribute("aria-label", window.bureauI18n.t("rewind.action.aria"));
    trigger.setAttribute("aria-expanded", "false");
    const icon = document.createElement("img");
    icon.className = "message-actions-icon";
    icon.src = "/rewind-icon.png";
    icon.alt = "";
    icon.setAttribute("aria-hidden", "true");
    trigger.appendChild(icon);
    const panel = document.createElement("div");
    panel.className = "message-actions-popover";
    panel.setAttribute("popover", "auto");
    const action = document.createElement("button");
    action.type = "button";
    action.textContent = window.bureauI18n.t("rewind.title");
    action.addEventListener("click", () => {
      panel.hidePopover();
      showChatRewindDialog(chatId, eventId, trigger);
    });
    panel.appendChild(action);
    panel.addEventListener("toggle", (event) => {
      trigger.setAttribute("aria-expanded", String(event.newState === "open"));
      if (event.newState === "open") {
        const anchor = trigger.getBoundingClientRect();
        const bounds = panel.getBoundingClientRect();
        panel.style.left = `${Math.max(8, Math.min(anchor.left, window.innerWidth - bounds.width - 8))}px`;
        panel.style.top = `${Math.max(8, Math.min(anchor.bottom + 4,
          window.innerHeight - bounds.height - 8))}px`;
      }
    });
    metadata.append(trigger, panel);
    trigger.popoverTargetElement = panel;
  }

  function attachMetadataPopover(metadata, model, usage, autoModel) {
    const triggers = Array.from(metadata.children).filter((child) =>
      ["model-tag", "msg-credits", "msg-cached"].includes(child.className));
    let panel;
    for (const trigger of triggers) {
      trigger.setAttribute("aria-expanded", "false");
      trigger.setAttribute("aria-label", window.bureauI18n.t("usage.details.aria"));
      trigger.addEventListener("click", () => {
        if (!panel) {
          panel = document.createElement("div");
          panel.className = "msg-metadata-popover";
          panel.setAttribute("popover", "auto");
          panel.setAttribute("role", "note");
          const percentage = metadata.querySelector(".msg-cached")?.textContent;
          const formattedUsage = formatChatUsage(usage);
          const rows = [
            [window.bureauI18n.t("usage.details.model"), model ? `${model}${autoModel ? " (Auto)" : ""}` : window.bureauI18n.t("common.unavailable")],
          ];
          if (formattedUsage) {
            rows.push([Number.isFinite(usage?.cost_usd) ? window.bureauI18n.t("usage.details.cost") : window.bureauI18n.t("usage.details.credits"), formattedUsage]);
          }
          for (const [key, label] of [
            ["input_tokens", "stats.token.input"], ["cached_input_tokens", "stats.token.cacheRead"],
            ["cache_write_input_tokens", "stats.token.cacheWrite"], ["output_tokens", "stats.token.output"],
            ["reasoning_output_tokens", "usage.details.reasoning"],
          ]) {
            if (Number.isSafeInteger(usage?.[key]) && usage[key] >= 0) {
              rows.push([window.bureauI18n.t(label),
                new Intl.NumberFormat(window.bureauI18n.language).format(usage[key])]);
            }
          }
          rows.push([
            window.bureauI18n.t("usage.details.cache"),
            percentage ? window.bureauI18n.t("usage.details.cachedInput", { percentage }) : window.bureauI18n.t("common.unavailable"),
          ]);
          for (const [label, value] of rows) {
            const row = document.createElement("div");
            const name = document.createElement("strong");
            const detail = document.createElement("span");
            name.textContent = `${label}: `;
            detail.textContent = value;
            row.append(name, detail);
            panel.appendChild(row);
          }
          panel.addEventListener("toggle", (event) => {
            for (const button of triggers) {
              button.setAttribute("aria-expanded", String(event.newState === "open"));
            }
            if (event.newState === "open") {
              const anchor = metadata.getBoundingClientRect();
              const bounds = panel.getBoundingClientRect();
              panel.style.left = `${Math.max(8, Math.min(anchor.left, window.innerWidth - bounds.width - 8))}px`;
              panel.style.top = `${Math.max(8, Math.min(anchor.top - bounds.height - 8,
                window.innerHeight - bounds.height - 8))}px`;
            }
          });
          metadata.appendChild(panel);
          for (const button of triggers) button.popoverTargetElement = panel;
        }
      });
    }
  }

  function formatChatUsage(usage, compact = false) {
    if (!usage) return null;
    const numberFormat = new Intl.NumberFormat(window.bureauI18n.language, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
    if (Number.isFinite(usage.ai_credits)) {
      return compact
        ? `✦ ${numberFormat.format(usage.ai_credits)}`
        : `${numberFormat.format(usage.ai_credits)} crediti AI`;
    }
    if (Number.isFinite(usage.premium_requests)) {
      return `${numberFormat.format(usage.premium_requests)} richieste premium`;
    }
    if (Number.isFinite(usage.cost_usd)) {
      // Costo stimato da Claude in dollari, distinto dai crediti AI di Copilot.
      const usdFormat = new Intl.NumberFormat(window.bureauI18n.language, {
        style: "currency", currency: "USD", currencyDisplay: "narrowSymbol",
        minimumFractionDigits: 2, maximumFractionDigits: usage.cost_usd < 0.01 ? 4 : 2,
      });
      return usdFormat.format(usage.cost_usd);
    }
    return null;
  }
  return { addMessage, displayUserMessage, setThinkingMessage, restoreThinkingState, formatChatUsage };
}
