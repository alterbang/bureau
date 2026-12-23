const assert = require("node:assert/strict");

class FormDataMock {
  constructor() { this.fields = []; }
  append(name, value) { this.fields.push([name, value]); }
}
globalThis.FormData = FormDataMock;

class Element {
  constructor(tag = "div") {
    this.tagName = tag;
    this.children = [];
    this.dataset = {};
    this.handlers = {};
    this.attributes = {};
    this._textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.className = "";
    this.classList = {
      add: (...names) => {
        this.className = [...new Set([...this.className.split(/\s+/), ...names])].join(" ").trim();
      },
      contains: (name) => this.className.split(/\s+/).includes(name),
    };
  }
  get textContent() {
    return this._textContent + this.children.map((child) => child.textContent).join("");
  }
  set textContent(value) {
    this._textContent = String(value);
    this.replaceChildren();
  }
  get nextSibling() {
    if (!this.parent) return null;
    return this.parent.children[this.parent.children.indexOf(this) + 1] || null;
  }
  append(...elements) {
    for (const element of elements) {
      element.remove();
      element.parent = this;
      this.children.push(element);
    }
  }
  insertBefore(element, reference) {
    element.remove();
    const index = reference ? this.children.indexOf(reference) : -1;
    element.parent = this;
    this.children.splice(index < 0 ? this.children.length : index, 0, element);
  }
  replaceChildren(...elements) {
    this.children.forEach((element) => { element.parent = null; });
    this.children = [];
    this.append(...elements);
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  querySelector(selector) {
    if (selector === '[aria-pressed="true"]') {
      return this.children.find((child) => child.attributes["aria-pressed"] === "true") || null;
    }
    if (selector.startsWith(".")) {
      const name = selector.slice(1);
      return this.children.find((child) => child.classList.contains(name))
        || this.children.map((child) => child.querySelector(selector)).find(Boolean)
        || null;
    }
    return null;
  }
  querySelectorAll(selector) {
    return this.children.flatMap((child) => [
      ...(selector === "button" && child.tagName === "button" ? [child] : []),
      ...child.querySelectorAll(selector),
    ]);
  }
  remove() {
    if (this.parent) {
      this.parent.children = this.parent.children.filter((child) => child !== this);
      this.parent = null;
    }
  }
}

const messages = new Element("main");
const choices = new Element("div");
const activity = new Element("details");
activity.dataset.jobActivity = "job-1";
const pending = new Element("div");
pending.dataset.jobPending = "job-1";
messages.append(activity, pending);
const calls = [];
let reply = {
  ok: true, status: 200, data: { status: "resolving", delivered_at: Date.now() / 1000 },
};
const job = {
  id: "job-1",
  chat_id: "chat-1",
  interactions: [{
    id: "question-1",
    kind: "question",
    status: "pending",
    delivered_at: null,
    decision: null,
    payload: {
      question: "<img src=x onerror=alert(1)>",
      choices: ["Sì", "No"],
      allow_freeform: true,
    },
  }],
};
const input = { value: "testo libero" };
const context = {
  document: { createElement: (tag) => new Element(tag) },
  messagesEl: messages,
  interactionChoicesEl: choices,
  input,
  job,
  currentChatJob: () => job,
  findJobProgressElement: (current, kind) => messages.children.find(
    (element) => element.dataset[`job${kind[0].toUpperCase()}${kind.slice(1)}`] === current.id,
  ) || null,
  findJobThoughtElements: () => [],
  addMessage: (text, cls, _model, _timestamp, _usage, attachments = []) => {
    const element = new Element("div");
    element.className = `msg ${cls}`;
    element.textContent = text;
    element.attachments = attachments;
    messages.append(element);
    return element;
  },
  autoResize() {},
  updateChatBusyState() {},
  busy: false,
  interactionSubmissions: new Set(),
  wakeJobs: new Map(),
  window: { location: {}, bureauI18n: { t: (key, parameters = {}) => ({
    "job.interaction.pending": "In attesa di risposta.",
    "job.interaction.delivered": "Risposta inoltrata; attendo conferma del runtime.",
    "job.interaction.sending": "Invio della risposta in corso.",
    "job.interaction.cancelled": "Domanda annullata; interruzione del lavoro in corso.",
    "job.interaction.expired": "Richiesta scaduta; il lavoro viene interrotto.",
    "job.interaction.interrupted": "Consegna interrotta o non confermata. Nessun reinvio automatico.",
    "job.interaction.recovering": `${parameters.error} Recupero lo stato dal server, senza reinviare la decisione.`,
  })[key] || key } },
  readApiResponse: async (res) => res.data,
  fetch: async (url, options) => {
    calls.push({ url, options });
    if (reply instanceof Error) throw reply;
    return reply;
  },
};

const render = () => context.renderJobInteractions(job);
const questionMessage = (id) => messages.children.find(
  (element) => element.dataset.jobInteractionMessage === `${id}:question`,
);
const answerMessage = (id) => messages.children.find(
  (element) => element.dataset.jobInteractionMessage === `${id}:answer`,
);
const buttons = () => choices.querySelectorAll("button");

async function main() {
  const { createJobInteractions } = await import("../static/modules/job-interactions.js");
  Object.assign(context, createJobInteractions({
    ...context, setBusy: (value) => { context.busy = value; },
  }));
  render();
  assert(questionMessage("question-1").textContent.startsWith(job.interactions[0].payload.question));
  assert.equal(questionMessage("question-1").classList.contains("bot"), true);
  assert.equal(buttons().map((button) => button.textContent).join(","), "Sì,No");
  assert(messages.children.indexOf(activity) < messages.children.indexOf(questionMessage("question-1")));
  render();
  assert.equal(messages.children.filter(
    (element) => element.dataset.jobInteractionMessage === "question-1:question",
  ).length, 1);

  buttons()[0].handlers.click();
  assert.equal(answerMessage("question-1").textContent, "Sì");
  assert(messages.children.indexOf(questionMessage("question-1"))
    < messages.children.indexOf(answerMessage("question-1")));
  assert(messages.children.indexOf(answerMessage("question-1")) < messages.children.indexOf(activity));
  await new Promise(setImmediate);
  assert.equal(calls[0].url, "/api/chat/jobs/job-1/interactions/question-1/resolve");
  assert.equal(calls[0].options.headers["X-Bureau-Request"], "1");
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    action: "answer", answer: "Sì", freeform: false,
  });
  assert.match(questionMessage("question-1").querySelector(".interaction-message-status").textContent, /inoltrata/);

  job.interactions[0].status = "resolved";
  render();
  assert.equal(answerMessage("question-1").textContent, "Sì");
  assert.equal(choices.hidden, true);

  const freeform = {
    id: "question-2", kind: "question", status: "pending",
    payload: { question: "Scrivi una risposta", choices: [], allow_freeform: true },
  };
  job.interactions.push(freeform);
  render();
  await context.submitInteractionDecision(job, freeform, {
    action: "answer", answer: input.value, freeform: true,
  }, true);
  assert.equal(input.value, "");
  assert.equal(calls.length, 2);
  assert.deepEqual(JSON.parse(calls[1].options.body), {
    action: "answer", answer: "testo libero", freeform: true,
  });
  assert.equal(answerMessage("question-2").textContent, "testo libero");
  job.interactions.push({
    id: "question-multi", kind: "question", status: "pending",
    payload: { question: "Multiple", choices: ["A", "B"], choice_descriptions: { A: "First" },
      allow_freeform: true, multi_select: true },
  });
  render();
  assert.equal(buttons().length, 3);
  assert.equal(buttons()[0].textContent, "A — First");
  assert.equal(buttons()[2].disabled, true);
  buttons()[0].handlers.click();
  buttons()[1].handlers.click();
  assert.equal(buttons()[2].disabled, false);
  render();
  buttons()[2].handlers.click();
  await new Promise(setImmediate);
  assert.deepEqual(JSON.parse(calls[2].options.body), {
    action: "answer", answer: ["A", "B"], freeform: false,
  });

  const uncertain = {
    id: "question-3", kind: "question", status: "pending",
    payload: { question: "Confermi?", choices: ["Sì"], allow_freeform: false },
  };
  job.interactions.push(uncertain);
  reply = new TypeError("Connessione sospesa");
  await context.submitInteractionDecision(job, uncertain, {
    action: "answer", answer: "Sì", freeform: false,
  });
  assert.equal(calls.length, 4);
  assert.match(questionMessage("question-3").querySelector(".interaction-message-status").textContent, /senza reinviare/);
  render();
  assert.equal(calls.length, 4);
  assert.equal(buttons().length, 0);

  const imageQuestion = {
    id: "question-image", kind: "question", status: "pending",
    payload: { question: "Invia l'immagine", choices: [], allow_freeform: true },
  };
  const imageFile = { name: "robot.png", type: "image/png" };
  job.interactions.push(imageQuestion);
  reply = {
    ok: true, status: 200, data: { status: "resolving", delivered_at: Date.now() / 1000 },
  };
  await context.submitInteractionDecision(job, imageQuestion, {
    action: "answer", answer: "Eccolo, analizza l'immagine.", freeform: true,
  }, true, [imageFile]);
  assert.equal(calls.length, 5);
  assert.ok(calls[4].options.body instanceof FormDataMock);
  assert.deepEqual(calls[4].options.body.fields, [
    ["decision", JSON.stringify({
      action: "answer", answer: "Eccolo, analizza l'immagine.", freeform: true,
    })],
    ["files", imageFile],
  ]);
  assert.deepEqual(calls[4].options.headers, { "X-Bureau-Request": "1" });
  assert.deepEqual(answerMessage("question-image").attachments, [imageFile]);

  const nativeQuestion = new Element("div");
  nativeQuestion.className = "msg bot status status-question";
  nativeQuestion.textContent = "Domanda nativa: Confermi?";
  messages.append(nativeQuestion);
  const nativeInteraction = {
    id: "question-4", kind: "question", status: "pending",
    payload: { question: "Confermi?", choices: ["Sì"], allow_freeform: false },
  };
  job.interactions.push(nativeInteraction);
  render();
  assert.equal(questionMessage("question-4"), nativeQuestion);

  const nativeAnswer = new Element("div");
  nativeAnswer.className = "msg user status status-response";
  const nativeAnswerContent = new Element("div");
  nativeAnswerContent.className = "msg-status-content";
  nativeAnswerContent.textContent = "Sì";
  nativeAnswer.append(nativeAnswerContent);
  messages.append(nativeAnswer);
  nativeInteraction.status = "resolved";
  nativeInteraction.decision = { action: "answer", answer: "Sì", freeform: false };
  render();
  assert.equal(answerMessage("question-4"), nativeAnswer);
  assert.equal(messages.children.filter(
    (element) => element.dataset.jobInteractionMessage === "question-4:answer",
  ).length, 1);

  console.log("Domande SDK: messaggi, opzioni, risposte e ordine dei progressi");
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
