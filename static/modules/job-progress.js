import { renderJobFiles } from "./job-files.js";

export function createJobProgressRenderer({ window, document, messagesEl, interactionChoicesEl, activeJobs, chatContexts, abortBtn, abortBtnLabel, abortSubmissions, getCurrentChatId, getPendingChatId, getModelCatalogMetadata, providerSupports, renderJobImagesModule, addMessage, renderMarkdown, rememberJob, restoreThinkingState, createJobActivityElement, showActivityName, renderChatUsage, renderJobInteractions, renderInspector, jsonRequest, reconcileJob, showNotice, updateChatBusyState }) {
  const taskStopSubmissions = new Set();
  function findJobThoughtElements(job) {
    return Array.from(messagesEl.children).filter(
      (element) => element.dataset.jobThought === job.id,
    );
  }

  function renderJobImages(job) {
    renderJobImagesModule(job, messagesEl, addMessage);
  }

  function renderJobThoughts(job, thoughts) {
    const disclosure = findJobThoughtElements(job)[0];
    const content = thoughts
      .filter((thought) => thought && typeof thought.content === "string" && thought.content)
      .map((thought) => thought.content)
      .join("\n\n");
    if (!content) {
      disclosure?.remove();
      return;
    }
    const controls = findJobProgressElement(job, "controls");
    const element = disclosure || document.createElement("details");
    if (!disclosure) {
      element.className = "thought-progress";
      element.dataset.jobThought = job.id;
      const summary = document.createElement("summary");
      summary.textContent = window.bureauI18n.t("chat.thought");
      const thoughtContent = document.createElement("div");
      thoughtContent.className = "thought-content";
      element.append(summary, thoughtContent);
      messagesEl.insertBefore(element, controls || null);
    }
    element.querySelector(".thought-content").innerHTML = renderMarkdown(content);
  }


  function rememberJobProgressElement(job, pending, activity) {
    job.progress ||= { content: "", tools: [] };
    pending.dataset.jobPending = job.id;
    activity.dataset.jobActivity = job.id;
    if (pending.classList.contains("thinking")) {
      job.thinkingIndex = Number(pending.dataset.thinkingIndex);
      job.thinkingUpdatedAt = Number(pending.dataset.thinkingUpdatedAt);
    }
    rememberJob(job);
  }

  function findJobProgressElement(job, kind) {
    const key = `job${kind[0].toUpperCase()}${kind.slice(1)}`;
    return Array.from(messagesEl.children).find((element) => element.dataset[key] === job.id) || null;
  }


  function renderJobControls(job) {
    if (!job) {
      abortBtn.hidden = true;
      abortBtn.disabled = true;
      abortBtn.onclick = null;
      return;
    }
    const isCurrent = job.chat_id && (getCurrentChatId() === job.chat_id
      || (getCurrentChatId() === null && getPendingChatId() === job.chat_id));
    const provider = job.runner === "sdk" ? "copilot" : job.runner;
    const canAbort = isCurrent && providerSupports(provider, "abort");
    const abortState = job.abort_state || "none";
    const abortPending = abortSubmissions.has(job.id);
    const labelKey = abortState === "confirmed" ? "job.abort.confirmed"
      : abortState === "uncertain" ? "job.abort.uncertain"
        : abortState === "requested" ? "job.abort.requested"
          : abortPending ? "job.abort.requesting" : "job.abort";
    const label = window.bureauI18n.t(labelKey);
    abortBtn.hidden = !canAbort;
    abortBtn.disabled = !canAbort || abortState !== "none" || abortPending;
    abortBtnLabel.textContent = label;
    abortBtn.setAttribute("aria-label", labelKey === "job.abort"
      ? window.bureauI18n.t("job.abort") : label);
    abortBtn.onclick = async () => {
      if (!canAbort || (job.abort_state || "none") !== "none"
        || abortSubmissions.has(job.id)) return;
      abortSubmissions.add(job.id);
      abortBtn.disabled = true;
      abortBtnLabel.textContent = window.bureauI18n.t("job.abort.requesting");
      try {
        const data = await jsonRequest(`/api/chat/jobs/${job.id}/abort`, "POST", {});
        job.abort_state = data.abort_state;
        if (data.status === "cancelled") {
          try {
            await reconcileJob(job);
          } catch (error) {
            showNotice(error.message);
          }
        }
      } catch (error) {
        job.abort_state = "uncertain";
        showNotice(window.bureauI18n.t("job.abort.recovering", {
          error: error.message,
        }));
      } finally {
        abortSubmissions.delete(job.id);
        renderJobControls(job);
        updateChatBusyState();
      }
    };
  }

  function renderJobProgress(job) {
    if (!job.chat_id || (getCurrentChatId() !== job.chat_id
      && !(getCurrentChatId() === null && getPendingChatId() === job.chat_id))) return;
    job.progress ||= { content: "", tools: [] };
    const context = job.progress.context;
    if (context && Number.isInteger(context.current_tokens) && context.current_tokens >= 0
      && Number.isInteger(context.token_limit) && context.token_limit > 0
      && context.current_tokens <= context.token_limit) {
      chatContexts.set(job.chat_id, context);
    }
    if (getCurrentChatId() === job.chat_id) renderChatUsage();
    let pending = findJobProgressElement(job, "pending");
    let activity = findJobProgressElement(job, "activity");
    if (!pending) {
      pending = addMessage(window.bureauI18n.t("chat.thinking"), "bot pending");
      pending.dataset.jobPending = job.id;
      restoreThinkingState(pending, job);
    }
    if (!activity) {
      activity = createJobActivityElement();
      activity.dataset.jobActivity = job.id;
      messagesEl.append(activity);
    }
    const hasContent = !!job.progress.content;
    const toolCount = job.progress.tools.length;
    const thoughts = Array.isArray(job.progress.thoughts) ? job.progress.thoughts : [];
    const tasks = Array.isArray(job.progress.tasks) ? job.progress.tasks : [];
    const subagents = Array.isArray(job.progress.subagents) ? job.progress.subagents : [];
    activity.hidden = !toolCount && !tasks.length;
    const waitingForInteraction = (job.interactions || [])
      .some((interaction) => ["pending", "resolving"].includes(interaction.status));
    const isRunning = !["done", "error", "cancelled"].includes(job.status);
    const dots = pending.querySelector(".thinking-dots");
    dots.hidden = waitingForInteraction || !isRunning;
    const label = pending.querySelector(".thinking-label");
    const selectedModel = typeof job.progress.model === "string" ? job.progress.model : "";
    if (selectedModel) {
      const modelName = getModelCatalogMetadata()[selectedModel]?.name;
      const displayName = typeof modelName === "string" && modelName.trim()
        ? modelName : selectedModel;
      label.textContent = window.bureauI18n.t(
        "job.model.selected", { model: displayName },
      );
    }
    if (pending.classList.contains("thinking")) {
      label.hidden = waitingForInteraction;
      pending.hidden = waitingForInteraction;
    } else {
      pending.hidden = false;
    }
    const summary = activity.querySelector("summary");
    const summaryParts = [];
    if (toolCount) summaryParts.push(window.bureauI18n.t(
      "chat.activity.tools", { count: toolCount },
    ));
    if (tasks.length) summaryParts.push(window.bureauI18n.t(
      "job.task.count", { count: tasks.length },
    ));
    const summaryText = window.bureauI18n.t("chat.activity.summary", {
      details: summaryParts.length ? ` · ${summaryParts.join(" · ")}` : "",
    });
    if (summary.textContent !== summaryText) summary.textContent = summaryText;
    const content = activity.querySelector(".activity-content");
    const toolsSignature = JSON.stringify(job.progress.tools);
    const tasksSignature = JSON.stringify(tasks);
    const subagentsSignature = JSON.stringify(subagents);
    if (content.dataset.toolsSignature !== toolsSignature
        || content.dataset.tasksSignature !== tasksSignature
        || content.dataset.subagentsSignature !== subagentsSignature) {
      content.dataset.toolsSignature = toolsSignature;
      content.dataset.tasksSignature = tasksSignature;
      content.dataset.subagentsSignature = subagentsSignature;
      const openSubagents = new Set(
        [...content.querySelectorAll(".claude-subagent")]
          .filter((details) => details.open).map((details) => details.dataset.subagent),
      );
      content.replaceChildren();
      for (const [index, tool] of job.progress.tools.entries()) {
        showActivityName(content, tool);
        const toolCallId = job.progress.toolCallIds?.[index];
        for (const subagent of toolCallId ? subagents.filter(
          (item) => item.parent_tool_use_id === toolCallId,
        ) : []) {
          const details = document.createElement("details");
          details.className = "claude-subagent";
          details.dataset.subagent = `${toolCallId}:${subagent.agent_id}`;
          details.open = openSubagents.has(details.dataset.subagent);
          const title = document.createElement("summary");
          title.textContent = window.bureauI18n.t("chat.subagent.title", {
            agent: subagent.agent_id,
          });
          const transcript = document.createElement("div");
          transcript.className = "subagent-transcript";
          transcript.textContent = subagent.content;
          details.append(title, transcript);
          content.appendChild(details);
        }
      }
      const provider = job.runner === "sdk" ? "copilot" : job.runner;
      for (const task of tasks) {
        const row = document.createElement("div");
        row.className = "tool-activity claude-task-activity";
        const label = document.createElement("span");
        label.textContent = task.description || task.task_id;
        if (task.last_tool_name) label.textContent += ` · ${task.last_tool_name}`;
        row.appendChild(label);
        if (providerSupports(provider, "background_tasks")
            && ["pending", "running"].includes(task.status)) {
          const stop = document.createElement("button");
          stop.type = "button";
          stop.textContent = window.bureauI18n.t("job.task.stop");
          stop.setAttribute("aria-label", window.bureauI18n.t("job.task.stop"));
          stop.disabled = taskStopSubmissions.has(task.task_id);
          stop.addEventListener("click", async () => {
            if (taskStopSubmissions.has(task.task_id)) return;
            taskStopSubmissions.add(task.task_id);
            stop.disabled = true;
            try {
              await jsonRequest(
                `/api/chat/jobs/${job.id}/tasks/${encodeURIComponent(task.task_id)}/stop`,
                "POST", {},
              );
              task.status = "stopping";
              rememberJob(job);
            } catch (error) {
              showNotice(error.message);
            } finally {
              taskStopSubmissions.delete(task.task_id);
              renderJobProgress(job);
            }
          });
          row.appendChild(stop);
        }
        content.appendChild(row);
      }
    }
    if (hasContent) {
      pending.classList.remove("thinking");
      pending.classList.add("has-progress");
      pending.removeAttribute("role");
      label.hidden = waitingForInteraction || !selectedModel;
      pending.hidden = false;
      const pendingContent = pending.querySelector(".pending-content");
      pendingContent.hidden = false;
      if (pendingContent.textContent !== job.progress.content) {
        pendingContent.textContent = job.progress.content;
      }
    }
    renderJobThoughts(job, thoughts);
    renderJobImages(job);
    renderJobFiles(job, messagesEl, addMessage);
    renderJobInteractions(job);
    renderJobControls(job);
    renderInspector?.();
  }

  function renderActiveJobProgress(chatId) {
    for (const job of activeJobs.values()) {
      if (job.chat_id === chatId) renderJobProgress(job);
    }
  }

  function storeVisibleJobState() {
    for (const job of activeJobs.values()) {
      const pending = findJobProgressElement(job, "pending");
      if (pending?.classList.contains("thinking")) {
        job.thinkingIndex = Number(pending.dataset.thinkingIndex);
        job.thinkingUpdatedAt = Number(pending.dataset.thinkingUpdatedAt);
        rememberJob(job);
      }
    }
  }


  function removeJobProgress(job) {
    findJobProgressElement(job, "pending")?.remove();
    findJobProgressElement(job, "activity")?.remove();
    findJobProgressElement(job, "interactions")?.remove();
    findJobProgressElement(job, "controls")?.remove();
    Array.from(messagesEl.children)
      .filter((element) => element.dataset.jobInteractionJob === job.id)
      .forEach((element) => element.remove());
    if (interactionChoicesEl.dataset.signature.startsWith(`${job.id}:`)) {
      interactionChoicesEl.replaceChildren();
      interactionChoicesEl.hidden = true;
      interactionChoicesEl.dataset.signature = "";
    }
  }
  return { findJobThoughtElements, findJobProgressElement, rememberJobProgressElement, renderJobControls, renderJobProgress, renderActiveJobProgress, storeVisibleJobState, removeJobProgress };
}
