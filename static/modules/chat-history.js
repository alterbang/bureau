import { addFileMessage } from "./job-files.js";
import { addImageMessage } from "./job-images.js";

export function createChatHistoryRenderer({ messagesEl, window, getCurrentChatId, chatHistoricalTools, toolActivityName, createJobActivityElement, showActivity, displayUserMessage, transientClaudeUsage, addMessage, attachPlanActions, activeJobs, renderChatQueue, renderInspector }) {
  function renderChatMessages(messages, hasPendingPlan, rewindPointIds = new Set()) {
    messagesEl.replaceChildren();
    if (getCurrentChatId()) {
      const toolLabels = messages
        .filter((message) => message.role === "tool")
        .map((message) => typeof toolActivityName === "function"
          ? toolActivityName(message)
          : (message.content || window.bureauI18n.t("chat.activity.unknownTool")));
      chatHistoricalTools.set(getCurrentChatId(), toolLabels);
    }
    const lastPlanIndex = messages.findLastIndex((message) => message.role === "plan");
    for (let index = 0; index < messages.length; index += 1) {
      const message = messages[index];
      if (message.role === "image") {
        addImageMessage(message, addMessage);
        continue;
      }
      if (message.role === "file") {
        addFileMessage({ ...message.file, ts: message.ts }, addMessage);
        continue;
      }
      if (message.role === "tool") {
        const activity = createJobActivityElement();
        const content = activity.querySelector(".activity-content");
        const toolCallIds = [];
        let count = 0;
        do {
          showActivity(content, messages[index]);
          const toolCallId = messages[index].data?.toolCallId;
          if (typeof toolCallId === "string") toolCallIds.push(toolCallId);
          count += 1;
          if (messages[index + 1]?.role !== "tool") break;
          index += 1;
        } while (index < messages.length);
        while (messages[index + 1]?.role === "subagent"
          && toolCallIds.includes(messages[index + 1].parent_tool_use_id)) {
          index += 1;
          const subagent = messages[index];
          const details = document.createElement("details");
          details.className = "claude-subagent";
          const summary = document.createElement("summary");
          summary.textContent = window.bureauI18n.t("chat.subagent.title", {
            agent: subagent.agent_id,
          });
          const transcript = document.createElement("div");
          transcript.className = "subagent-transcript";
          transcript.textContent = subagent.content;
          details.append(summary, transcript);
          content.append(details);
        }
        activity.hidden = false;
        activity.querySelector("summary").textContent = window.bureauI18n.t(
          "chat.activity.summary", {
            details: ` · ${window.bureauI18n.t("chat.activity.tools", { count })}`,
          },
        );
        messagesEl.appendChild(activity);
        continue;
      }
      let messageContent = message.content;
      if (message.role === "thought") {
        const thoughts = [message.content];
        while (messages[index + 1]?.role === "thought") {
          thoughts.push(messages[index + 1].content);
          index += 1;
        }
        messageContent = thoughts.join("\n\n");
      }
      const content = message.role === "user"
        ? displayUserMessage(messageContent) : messageContent;
      const messageClass = message.role === "user" ? "user"
        : message.role === "status" && message.status_level === "response" ? "user status status-response"
        : message.role === "status" ? `bot status${["error", "question", "response"].includes(message.status_level) ? ` status-${message.status_level}` : ""}`
          : message.role === "thought" ? "bot thought" : "bot";
      const transientUsage = transientClaudeUsage.get(getCurrentChatId())?.messages.get(message.event_id);
      const element = addMessage(
        content, messageClass, message.model,
        message.ts, message.usage ?? transientUsage, [], message.auto_model === true,
        message.event_id, rewindPointIds.has(message.event_id) ? getCurrentChatId() : null,
        message.status_title,
      );
      element.dataset.historyIndex = String(index);
      if (message.role === "user" && message.message_id) {
        element.dataset.messageId = message.message_id;
      }
      if (index === lastPlanIndex && hasPendingPlan) {
        element.classList.add("pending-plan-message");
        attachPlanActions(element);
      }
    }
    renderPendingSteerMessages(getCurrentChatId());
    if (getCurrentChatId()) renderChatQueue(getCurrentChatId());
    renderInspector();
  }

  function renderPendingSteerMessages(chatId, jobs = activeJobs.values()) {
    for (const job of jobs) {
      if (job.chat_id !== chatId || !job.visibleSteers) continue;
      job.visibleSteers = job.visibleSteers.filter((steer) => {
        const existing = Array.from(messagesEl.children).find(
          (element) => element.dataset.messageId === steer.message_id,
        );
        if (existing) return existing.dataset.pendingSteer === "true";
        const message = addMessage(steer.text, "user");
        message.dataset.messageId = steer.message_id;
        message.dataset.pendingSteer = "true";
        return true;
      });
    }
  }
  return { renderChatMessages, renderPendingSteerMessages };
}
