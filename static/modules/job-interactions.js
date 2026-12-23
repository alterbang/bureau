export function createJobInteractions({ window, document, messagesEl, interactionChoicesEl, interactionSubmissions, input, currentChatJob, findJobProgressElement, findJobThoughtElements, addMessage, autoResize, setBusy, updateChatBusyState, fetch, readApiResponse }) {
  function renderJobInteractions(job) {
    const interactions = job.interactions || [];
    findJobProgressElement(job, "interactions")?.remove();
    for (const interaction of interactions) {
      const transcript = Array.from(messagesEl.children);
      let question = Array.from(messagesEl.children).find(
        (element) => element.dataset.jobInteractionMessage === `${interaction.id}:question`,
      );
      if (!question) {
        const lastUserIndex = transcript.findLastIndex(
          (element) => element.classList.contains("user")
            && !element.classList.contains("status-response"),
        );
        question = transcript.find((element, index) => index > lastUserIndex
          && element.classList.contains("status-question")
          && !element.dataset.jobInteractionMessage
          && element.textContent.includes(interaction.payload.question));
        const isTransient = !question;
        if (!question) question = addMessage(interaction.payload.question, "bot");
        question.classList.add("job-interaction");
        if (isTransient) question.dataset.jobInteractionJob = job.id;
        question.dataset.jobInteractionMessage = `${interaction.id}:question`;
        if (!question.querySelector(".interaction-message-status")) {
          const status = document.createElement("span");
          status.className = "interaction-message-status";
          status.setAttribute("role", "status");
          question.append(status);
        }
      }
      const status = question.querySelector(".interaction-message-status");
      const labels = {
        pending: "job.interaction.pending",
        resolving: interaction.delivered_at
          ? "job.interaction.delivered" : "job.interaction.sending",
        cancelled: "job.interaction.cancelled",
        expired: "job.interaction.expired",
        interrupted: "job.interaction.interrupted",
      };
      status.textContent = labels[interaction.status]
        ? window.bureauI18n.t(labels[interaction.status]) : "";
      status.hidden = !status.textContent;

      const decision = interaction.decision;
      if (decision?.action === "answer" && (typeof decision.answer === "string"
        || Array.isArray(decision.answer))) {
        const answerText = Array.isArray(decision.answer)
          ? decision.answer.join(", ") : decision.answer;
        const answerExists = Array.from(messagesEl.children).some(
          (element) => element.dataset.jobInteractionMessage === `${interaction.id}:answer`,
        );
        if (!answerExists) {
          const questionIndex = Array.from(messagesEl.children).indexOf(question);
          const nativeAnswer = Array.from(messagesEl.children).find((element, index) => {
            if (index <= questionIndex || !element.classList.contains("status-response")) return false;
            const content = element.querySelector(".msg-status-content");
            return content?.textContent.includes(answerText);
          });
          const answer = nativeAnswer || addMessage(
            answerText, "user", null, new Date().toISOString(), null,
            interaction.localAttachments || [],
          );
          answer.classList.add("job-interaction");
          if (!nativeAnswer) answer.dataset.jobInteractionJob = job.id;
          answer.dataset.jobInteractionMessage = `${interaction.id}:answer`;
        }
      }
    }
    const latest = interactions.at(-1);
    if (latest && latest.status !== "pending") {
      const question = Array.from(messagesEl.children).find(
        (element) => element.dataset.jobInteractionMessage === `${latest.id}:question`,
      );
      const answer = Array.from(messagesEl.children).find(
        (element) => element.dataset.jobInteractionMessage === `${latest.id}:answer`,
      );
      const anchor = answer || question;
      if (anchor) {
        const progress = [
          findJobProgressElement(job, "activity"),
          findJobProgressElement(job, "pending"),
          ...findJobThoughtElements(job),
          ...Array.from(messagesEl.children).filter(
            (element) => element.dataset.jobImageJob === job.id,
          ),
        ].filter(Boolean);
        let next = anchor.nextSibling;
        for (const element of progress) {
          // Moving a node already in place detaches and re-inserts it,
          // restarting the entrance animation on every job update.
          if (element !== next) messagesEl.insertBefore(element, next);
          next = element.nextSibling;
        }
      }
    }
    renderInteractionChoices();
  }

  function renderInteractionChoices() {
    const job = currentChatJob();
    const interaction = job?.interactions?.find((item) => item.status === "pending");
    const choices = interaction?.payload.choices || [];
    const choiceLabels = interaction?.payload.choice_labels || {};
    if (!interaction || !choices.length) {
      interactionChoicesEl.replaceChildren();
      interactionChoicesEl.hidden = true;
      interactionChoicesEl.dataset.signature = "";
      return;
    }
    interactionChoicesEl.hidden = false;
    const descriptions = interaction.payload.choice_descriptions || {};
    const signature = `${job.id}:${interaction.id}:${JSON.stringify([choices, descriptions, choiceLabels])}`;
    if (interactionChoicesEl.dataset.signature === signature) {
      interactionChoicesEl.querySelectorAll("button").forEach((button) => {
        button.disabled = interactionSubmissions.has(interaction.id)
          || (button.dataset.multiSubmit === "true"
            && !interactionChoicesEl.querySelector('[aria-pressed="true"]'));
      });
      return;
    }
    interactionChoicesEl.dataset.signature = signature;
    interactionChoicesEl.replaceChildren();
    const selected = new Set();
    let submit = null;
    if (interaction.payload.multi_select) {
      submit = document.createElement("button");
      submit.type = "button";
      submit.className = "primary";
      submit.dataset.multiSubmit = "true";
      submit.textContent = window.bureauI18n.t("job.interaction.submitChoices");
      submit.disabled = true;
      submit.addEventListener("click", () => submitInteractionDecision(job, interaction, {
        action: "answer", answer: [...selected], freeform: false,
      }));
    }
    for (const choice of choices) {
      const button = document.createElement("button");
      button.type = "button";
      const label = choiceLabels[choice]
        ? window.bureauI18n.t(choiceLabels[choice]) : choice;
      button.textContent = descriptions[choice]
        ? `${label} — ${descriptions[choice]}` : label;
      button.disabled = interactionSubmissions.has(interaction.id);
      if (submit) button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", () => {
        if (submit) {
          if (selected.has(choice)) selected.delete(choice);
          else selected.add(choice);
          button.setAttribute("aria-pressed", String(selected.has(choice)));
          submit.disabled = !selected.size;
        } else {
          submitInteractionDecision(job, interaction, {
            action: "answer", answer: choice, freeform: false,
          });
        }
      });
      interactionChoicesEl.append(button);
    }
    if (submit) interactionChoicesEl.append(submit);
  }

  async function submitInteractionDecision(
    job, interaction, decision, clearComposer = false, attachments = [],
  ) {
    if (interactionSubmissions.has(interaction.id) || interaction.status !== "pending") return false;
    interactionSubmissions.add(interaction.id);
    interaction.status = "resolving";
    interaction.decision = decision;
    interaction.localAttachments = attachments;
    if (clearComposer) {
      input.value = "";
      autoResize();
    }
    setBusy(true);
    renderJobInteractions(job);
    updateChatBusyState();
    try {
      let body = JSON.stringify(decision);
      let headers = {
        "Content-Type": "application/json", "X-Bureau-Request": "1",
      };
      if (attachments.length) {
        const formData = new FormData();
        formData.append("decision", JSON.stringify(decision));
        attachments.forEach((file) => formData.append("files", file));
        body = formData;
        headers = { "X-Bureau-Request": "1" };
      }
      const res = await fetch(
        `/api/chat/jobs/${job.id}/interactions/${interaction.id}/resolve`, {
          method: "POST",
          headers,
          body,
        },
      );
      if (res.status === 401) { window.location.href = "/login.html"; return false; }
      const data = await readApiResponse(res);
      if (!res.ok) throw new Error(data.error || window.bureauI18n.t(
        "error.http", { status: res.status },
      ));
      interaction.status = data.status;
      interaction.delivered_at = data.delivered_at;
      renderJobInteractions(job);
      return true;
    } catch (error) {
      const question = Array.from(messagesEl.children).find(
        (element) => element.dataset.jobInteractionMessage === `${interaction.id}:question`,
      );
      const status = question?.querySelector(".interaction-message-status");
      if (status) {
        status.textContent = window.bureauI18n.t(
          "job.interaction.recovering", { error: error.message },
        );
        status.hidden = false;
      }
      return false;
    } finally {
      interactionSubmissions.delete(interaction.id);
      setBusy(false);
      renderInteractionChoices();
      updateChatBusyState();
    }
  }
  return { renderJobInteractions, renderInteractionChoices, submitInteractionDecision };
}
