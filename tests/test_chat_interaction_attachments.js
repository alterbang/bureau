const assert = require("node:assert/strict");

(async () => {
  const { createChatSubmit } = await import("../static/modules/chat-submit.js");
  const file = { name: "robot.png", size: 12, type: "image/png" };
  const job = {
    interactions: [{
      id: "question-1",
      status: "pending",
      payload: {
        allow_freeform: true,
        image_attachment_constraints: {
          allowed_mime_types: ["image/png"],
          max_bytes_per_image: 128,
          max_count: 2,
        },
      },
    }],
  };
  const state = {
    currentChatId: "chat-1",
    pendingChatId: null,
    pendingChatProvider: "copilot",
    providerAvailability: { copilot: true },
    busy: false,
    permissionModeSaving: false,
    pendingPlan: false,
    attachedFiles: [file],
  };
  let submitted;
  let notice = "";
  let renderedPreviews = 0;
  const attachmentPicker = { hidden: false };
  const attachmentBtn = { setAttribute() {} };
  const context = {
    state,
    window: { bureauI18n: { t: (key, values = {}) => {
      if (key === "chat.prompt.analyzeAttachmentsWithPrompt") {
        return `${values.prompt} e analizza i file allegati.`;
      }
      return ({
        "chat.prompt.analyzeAttachmentsAlone": "Analizza i file allegati.",
        "chat.answer.attachmentsUnsupported": "Allegato non supportato",
      })[key] || key;
    } } },
    input: { value: "Eccolo" },
    chatProviders: new Map([["chat-1", "copilot"]]),
    currentChatJob: () => job,
    submitInteractionDecision: async (...args) => {
      submitted = args;
      return true;
    },
    attachmentPicker,
    attachmentBtn,
    renderAttachmentPreviews: () => { renderedPreviews += 1; },
    showNotice: (message) => { notice = message; },
  };
  await createChatSubmit(context).submitChat({ preventDefault() {} });
  assert.deepEqual(submitted[2], {
    action: "answer",
    answer: "Eccolo e analizza i file allegati.",
    freeform: true,
  });
  assert.equal(submitted[4][0], file);
  assert.deepEqual(state.attachedFiles, []);
  assert.equal(attachmentPicker.hidden, true);
  assert.equal(renderedPreviews, 1);

  state.attachedFiles = [file];
  job.interactions[0].payload.image_attachment_constraints = undefined;
  submitted = null;
  await createChatSubmit(context).submitChat({ preventDefault() {} });
  assert.equal(submitted, null);
  assert.equal(notice, "Allegato non supportato");
  assert.deepEqual(state.attachedFiles, [file]);
  console.log("Risposta interattiva: immagine inoltrata e limiti rispettati");
})().catch((error) => { console.error(error); process.exitCode = 1; });
