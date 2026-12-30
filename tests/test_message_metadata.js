const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const translations = JSON.parse(fs.readFileSync(
  path.join(__dirname, "../bureau/locales/it.json"), "utf8",
));

class Element {
  constructor() {
    this.children = [];
    this.attributes = {};
    this.handlers = {};
    this.style = {};
    this.open = false;
    this.className = "";
    this.classList = {
      contains: (name) => this.className.split(" ").includes(name),
      add: (name) => { this.className += ` ${name}`; },
      remove: (name) => { this.className = this.className.split(" ").filter((item) => item !== name).join(" "); },
    };
    this.dataset = {};
  }
  get childElementCount() { return this.children.length; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(name, handler) { this.handlers[name] = handler; }
  click() {
    this.handlers.click();
    const panel = this.popoverTargetElement;
    if (panel.open) panel.hidePopover();
    else panel.showPopover();
  }
  showPopover() {
    this.open = true;
    this.handlers.toggle({ newState: "open" });
  }
  hidePopover() {
    this.open = false;
    this.handlers.toggle({ newState: "closed" });
  }
  getBoundingClientRect() { return { left: 24, top: 200, width: 250, height: 80 }; }
  append(...children) { this.children.push(...children); }
  appendChild(child) { this.children.push(child); }
  querySelector(selector) {
    const className = selector.startsWith(".") ? selector.slice(1) : selector;
    return this.children.find((child) => child.className === className) || null;
  }
  querySelectorAll() { return []; }
}

(async () => {
const { createMessageRenderer } = await import("../static/modules/message-renderer.js");
const context = {
  document: {
    createElement: () => new Element(),
    createTextNode: (text) => ({ textContent: text }),
  },
  messagesEl: new Element(),
  renderMarkdown: (text) => text,
  window: {
    innerWidth: 390, innerHeight: 800,
    bureauI18n: {
      language: "it",
      t: (key, parameters = {}) => (({
        "rewind.title": "Torna prima di questo messaggio…",
        "rewind.action.aria": "Ripristina da questo messaggio",
        "usage.details.aria": "Mostra dettagli di modello, crediti e cache",
        "chat.status.title": "Stato Copilot",
      })[key] || translations[key] || key).replace(
        /\{(\w+)\}/g, (_match, name) => String(parameters[name]),
      ),
    },
  },
  showChatRewindDialog: (...args) => { context.rewindAction = args; },
  attachReceivedMessageActions: (element, text) => { element.actionText = text; },
  Intl,
};
Object.assign(context, createMessageRenderer(context));

const reply = context.addMessage("Risposta", "bot", "gpt-test",
  "2026-10-07T10:00:00Z", { ai_credits: 1.25 });
assert.equal(reply.children.length, 1);
assert.equal(reply.actionText, "Risposta");
const metadata = reply.children[0];
assert.equal(metadata.className, "msg-metadata");
assert.deepEqual(metadata.children.map((child) => child.className),
  ["model-tag", "msg-credits", "msg-time"]);
const automatic = context.addMessage("Risposta", "bot", "gpt-6-luna",
  "2026-10-07T10:00:00Z", null, [], true);
assert.equal(automatic.children[0].children[0].textContent, "gpt-6-luna (Auto)");
assert.equal(metadata.children[1].textContent, "✦ 1,25");
assert.equal(context.formatChatUsage({ ai_credits: 19.01 }, true), "✦ 19,01");
assert.equal(context.formatChatUsage({ ai_credits: 19.01 }), "19,01 crediti AI");
assert.equal(context.formatChatUsage({ cost_usd: 3.2829 }, true).replace(/\s/g, " "), "3,28 $");
assert.equal(context.formatChatUsage({ cost_usd: 0.0042 }, true).replace(/\s/g, " "), "0,0042 $");
assert.equal(context.formatChatUsage({ cost_usd: 1.5 }).replace(/\s/g, " "), "1,50 $");
for (const command of ["/badge", "/BUREAU"]) {
  const badge = context.addMessage(command, "user", null, "2026-10-07T10:00:00Z");
  assert.equal(badge.classList.contains("badge-message"), true);
  assert.equal(badge.children[0].className, "badge-message-image");
  assert.equal(badge.children[0].attributes.role, "img");
  assert.equal(badge.children[0].attributes["aria-label"], translations["chat.badge.image"]);
}
assert.equal(context.addMessage("/badge", "bot").classList.contains("badge-message"), false);
assert.equal(context.addMessage("/badge ciao", "user").classList.contains("badge-message"), false);
const user = context.addMessage("Ciao", "user", null, "2026-10-07T10:00:00Z");
assert.equal(user.actionText, undefined);
assert.deepEqual(user.children[0].children.map((child) => child.className), ["msg-time"]);
const { renderMarkdown } = await import("../static/modules/markdown.js");
context.renderMarkdown = renderMarkdown;
const quoteRenderer = createMessageRenderer(context);
const quotedUser = quoteRenderer.addMessage(
  "Prima **letterale**\n\n> Una **citazione**\n> seconda riga\n\nDopo <test>",
  "user",
);
assert.equal(quotedUser.children[0].textContent, "Prima **letterale**\n\n");
assert.equal(quotedUser.children[1].className, "user-message-quote");
assert.equal(quotedUser.children[1].innerHTML,
  "<blockquote>Una <strong>citazione</strong><br>seconda riga</blockquote>");
assert.equal(quotedUser.children[2].textContent, "\nDopo <test>");
const unsafeQuote = quoteRenderer.addMessage("> <script>alert(1)</script>", "user");
assert.equal(unsafeQuote.children[0].innerHTML,
  "<blockquote>&lt;script&gt;alert(1)&lt;/script&gt;</blockquote>");
const codeUser = quoteRenderer.addMessage("```\n> non è una citazione\n```", "user");
assert.equal(codeUser.textContent, "```\n> non è una citazione\n```");
assert.equal(codeUser.children[0].className, "msg-metadata");
const status = context.addMessage(
  "Riepilogo del task", "bot status", null, "2026-10-07T10:00:01Z",
  null, [], false, null, null, "Task complete",
);
assert.deepEqual(status.children.slice(0, 2).map((child) => child.className),
  ["msg-status-title", "msg-status-content"]);
assert.equal(status.children[0].textContent, "Task complete");
assert.equal(status.children[1].innerHTML, "Riepilogo del task");
assert.equal(status.actionText, undefined);
const rewindable = context.addMessage(
  "Richiesta", "user", null, "2026-10-07T10:00:00Z", null, [], false,
  "native-event-id", "chat-id",
);
const rewindMetadata = rewindable.children[0];
assert.ok(rewindMetadata.classList.contains("has-rewind-actions"));
assert.deepEqual(rewindMetadata.children.map((child) => child.className),
  ["message-actions-trigger", "message-actions-popover", "msg-time"]);
const rewindTrigger = rewindMetadata.children[0];
assert.equal(rewindTrigger.attributes["aria-label"], "Ripristina da questo messaggio");
assert.equal(rewindTrigger.children[0].src, "/rewind-icon.png");
assert.equal(rewindTrigger.children[0].alt, "");
const rewindMenu = rewindMetadata.querySelector(".message-actions-popover");
assert.equal(rewindMenu.attributes.popover, "auto");
assert.equal(rewindMenu.children[0].textContent, "Torna prima di questo messaggio…");
rewindMenu.children[0].handlers.click();
assert.deepEqual(context.rewindAction.slice(0, 2), ["chat-id", "native-event-id"]);
const unknown = context.addMessage("Risposta", "bot", "gpt-test");
assert.equal(unknown.children[0].children.length, 2);
const free = context.addMessage("Risposta", "bot", "gpt-test", null, { ai_credits: 0 });
assert.equal(free.children[0].children[1].textContent, "✦ 0,00");
const cached = context.addMessage("Risposta", "bot", "gpt-test",
  "2026-10-07T10:00:00Z", { ai_credits: 1.25, cached_percent: 87.654 });
assert.deepEqual(cached.children[0].children.map((child) => child.className),
  ["model-tag", "msg-credits", "msg-cached", "msg-time"]);
assert.equal(cached.children[0].children[2].textContent, "87,7%");
for (const percent of [0, 100]) {
  const element = context.addMessage("Risposta", "bot", null, null,
    { ai_credits: 0, cached_percent: percent });
  assert.equal(element.children[0].children[1].textContent, `${percent}%`);
}
for (const percent of [undefined, null, -1, 101, NaN, Infinity, "50"]) {
  const element = context.addMessage("Risposta", "bot", null, null,
    { ai_credits: 1, cached_percent: percent });
  assert.equal(element.children[0].querySelector(".msg-cached"), null);
}
const cacheOnly = context.addMessage("Risposta", "bot", null, null, { cached_percent: 50 });
assert.equal(cacheOnly.children[0].children[0].textContent, "50%");
const cachedMetadata = cached.children[0];
const tokenMetadata = context.addMessage("Risposta", "bot", null, null, {
  total_tokens: 45, input_tokens: 40, cached_input_tokens: 10, output_tokens: 5,
  reasoning_output_tokens: 2, cached_percent: 25,
}).children[0];
assert.equal(tokenMetadata.children[0].textContent, "45 token");
tokenMetadata.children[0].click();
assert.deepEqual(tokenMetadata.querySelector(".msg-metadata-popover").children.slice(1)
  .map((row) => row.children[1].textContent), ["40", "10", "5", "2", "25% dei token di input del turno"]);
const triggers = cachedMetadata.children.slice(0, 3);
for (const trigger of triggers) {
  assert.equal(trigger.type, "button");
  assert.equal(trigger.attributes["aria-expanded"], "false");
  trigger.click();
  const panel = cachedMetadata.querySelector(".msg-metadata-popover");
  assert.equal(panel.attributes.popover, "auto");
  assert.equal(panel.open, true);
  assert.deepEqual(panel.children.map((row) => row.children[0].textContent),
    ["Modello: ", "Crediti: ", "Cache: "]);
  assert.deepEqual(panel.children.map((row) => row.children[1].textContent),
    ["gpt-test", "1,25 crediti AI", "87,7% dei token di input del turno"]);
  assert.equal(panel.style.left, "24px");
  assert.equal(panel.style.top, "112px");
  assert(triggers.every((button) => button.attributes["aria-expanded"] === "true"));
  trigger.click();
  assert.equal(panel.open, false);
  assert(triggers.every((button) => button.attributes["aria-expanded"] === "false"));
}
assert.equal(cachedMetadata.children.filter((child) =>
  child.className === "msg-metadata-popover").length, 1);
automatic.children[0].children[0].click();
const autoPanel = automatic.children[0].querySelector(".msg-metadata-popover");
assert.deepEqual(autoPanel.children.map((row) => row.children[0].textContent),
  ["Modello: ", "Cache: "]);
assert.deepEqual(autoPanel.children.map((row) => row.children[1].textContent),
  ["gpt-6-luna (Auto)", "Non disponibile"]);
autoPanel.hidePopover();
assert.equal(automatic.children[0].children[0].attributes["aria-expanded"], "false");
cacheOnly.children[0].children[0].click();
const cacheOnlyPanel = cacheOnly.children[0].querySelector(".msg-metadata-popover");
assert.deepEqual(cacheOnlyPanel.children.map((row) => row.children[0].textContent),
  ["Modello: ", "Cache: "]);
assert.deepEqual(cacheOnlyPanel.children.map((row) => row.children[1].textContent),
  ["Non disponibile", "50% dei token di input del turno"]);
assert.equal(user.children[0].children[0].handlers.click, undefined);
const pending = context.addMessage("Copilot sta pensando...", "bot pending");
assert.equal(pending.actionText, undefined);
assert(pending.classList.contains("thinking"));
assert.equal(pending.children[1].className, "pending-content");
assert.equal(pending.children[1].hidden, true);
assert.equal(pending.children[2].className, "thinking-dots");
assert.equal(pending.children[2].children.length, 3);
assert.equal(pending.children.filter((child) => child.className === "msg-metadata").length, 0);
const phrases = translations["chat.thinkingPhrases"].split("|");
assert(phrases.length >= 50);
assert.equal(new Set(phrases).size, phrases.length);
const thinkingLabel = pending.children[0];
const firstPhrase = thinkingLabel.textContent;
assert.notEqual(firstPhrase, "Copilot sta pensando...");
const firstPhraseTime = Number(pending.dataset.thinkingUpdatedAt);
const phraseInterval = 5000;
context.setThinkingMessage(pending, true, firstPhraseTime + phraseInterval - 1);
assert.equal(thinkingLabel.textContent, firstPhrase);
context.setThinkingMessage(pending, true, firstPhraseTime + phraseInterval);
assert.notEqual(thinkingLabel.textContent, firstPhrase);
pending.classList.remove("thinking");
const finalPhrase = thinkingLabel.textContent;
context.setThinkingMessage(pending, true);
assert.equal(thinkingLabel.textContent, finalPhrase);
console.log("Metadati messaggi: verifiche superate");
})().catch((error) => { console.error(error); process.exitCode = 1; });
