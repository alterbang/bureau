const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
async function main() {
const { initializeBureauLogo, renderChatHeaderTitle } = await import("../static/modules/chat-header.js");
const read = (file) => fs.readFileSync(path.join(__dirname, "..", "static", file), "utf8");
const html = read("index.html");
const events = {};
const trigger = { addEventListener: (name, callback) => { events[`trigger:${name}`] = callback; } };
const dialog = {
  open: false,
  opens: 0,
  closes: 0,
  addEventListener: (name, callback) => { events[`dialog:${name}`] = callback; },
  showModal() { this.open = true; this.opens++; },
  close() { this.open = false; this.closes++; },
  getBoundingClientRect: () => ({ left: 10, right: 810, top: 20, bottom: 620 }),
};
const logoDocument = {
  getElementById(id) {
    assert.ok(["bureauLogoBtn", "bureauLogoDialog"].includes(id));
    return id === "bureauLogoBtn" ? trigger : dialog;
  },
};
initializeBureauLogo(logoDocument);
events["trigger:click"]();
assert.equal(dialog.open, true);
assert.equal(dialog.opens, 1);
events["trigger:click"]();
assert.equal(dialog.opens, 1);
events["dialog:click"]({ target: {}, clientX: 0, clientY: 0 });
events["dialog:click"]({ target: dialog, clientX: 100, clientY: 100 });
assert.equal(dialog.closes, 0);
for (const [clientX, clientY] of [[0, 100], [820, 100], [100, 0], [100, 630]]) {
  events["trigger:click"]();
  events["dialog:click"]({ target: dialog, clientX, clientY });
  assert.equal(dialog.open, false);
}
assert.equal(dialog.closes, 4);
assert.match(html, /<button id="bureauLogoBtn"[\s\S]*?aria-haspopup="dialog"[\s\S]*?<img[^>]+src="\/Bureau%20Logo%20Small\.png"[\s\S]*?<span>Bureau<\/span>\s*<\/button>/);
const logoDialog = html.match(/<dialog id="bureauLogoDialog"[\s\S]*?<\/dialog>/)?.[0] || "";
assert.match(logoDialog, /aria-labelledby="bureauLogoTitle" aria-describedby="bureauLogoIntro"/);
assert.match(logoDialog, /<h2 id="bureauLogoTitle">Bureau <span data-i18n="chat.logo.claim">[^—<][^<]*<\/span><\/h2>/);
assert.match(logoDialog, /<p id="bureauLogoIntro" data-i18n="chat.logo.intro">[^<]+<\/p>/);
assert.match(html, /<form method="dialog" class="bureau-logo-dialog-bar">[\s\S]*?<button type="submit" autofocus/);
assert.equal((html.match(/src="\/Bureau%20Logo\.png"/g) || []).length, 1);
assert.match(html, /<dialog id="bureauLogoDialog"[\s\S]*?<img src="\/Bureau%20Logo\.png" width="512" height="512"/);
assert.match(html, /<img class="bureau-logo" src="\/Bureau%20Logo%20Small\.png" width="48" height="48"/);
assert.match(html, /<img src="\/Bureau%20Logo%20Small\.png" width="72" height="72"/);
for (const [file, size] of [["Bureau Logo Small.png", 512], ["Bureau Logo.png", 2048]]) {
  const image = fs.readFileSync(path.join(__dirname, "..", "static", file));
  assert.equal(image.readUInt32BE(16), size);
  assert.equal(image.readUInt32BE(20), size);
}

const sidebarHtml = html.match(/<aside id="sidebar"[\s\S]*?<\/aside>/)?.[0] || "";
const headerHtml = html.match(/<header>[\s\S]*?<\/header>/)?.[0] || "";
assert.match(sidebarHtml, /id="bureauLogoBtn"[\s\S]*?class="bureau-hostname">@\{\{hostname\}\}<\/span>[\s\S]*?class="sidebar-actions"/);
assert.doesNotMatch(headerHtml, /bureauLogoBtn|bureau-hostname/);
assert.match(headerHtml, /<h1 id="chatHeaderTitle" class="chat-header-title is-placeholder" data-i18n="chat.newHeading">Nuova chat<\/h1>/);
assert.match(headerHtml, /<div class="header-actions">\s*<button id="chatHeaderActionsBtn"[\s\S]*?popovertarget="chatHeaderActionsPanel"[\s\S]*?<button id="visibilityBtn"/);
assert.match(headerHtml, /<div id="chatHeaderActionsPanel" class="chat-actions-popover" popover="auto"/);

const headerTitleClasses = new Set(["is-placeholder"]);
const chatHeaderTitle = {
  textContent: "Nuova chat",
  title: "",
  classList: {
    add: (name) => headerTitleClasses.add(name),
    remove: (name) => headerTitleClasses.delete(name),
  },
};
const headerActionsAttrs = {};
const chatHeaderActionsBtn = {
  hidden: true,
  setAttribute(name, value) { headerActionsAttrs[name] = value; },
};
let populatedWith = null;
let clearedPanel = 0;
let hidPopover = 0;
let popoverOpen = false;
const chatHeaderActionsPanel = {
  matches: (selector) => selector === ":popover-open" && popoverOpen,
  hidePopover() { hidPopover += 1; popoverOpen = false; },
  replaceChildren() { clearedPanel += 1; },
};
const headerContext = {
  i18n: { t: (key, parameters = {}) => ({
    "chat.newHeading": "Nuova chat",
    "chat.title.untitled": "(senza titolo)",
    "chat.actions.forTitle": `Azioni chat ${parameters.title}`,
  })[key] || key },
  document: { title: "Bureau @host-di-prova" },
  basePageTitle: "Bureau @host-di-prova",
  heading: chatHeaderTitle,
  actionsBtn: chatHeaderActionsBtn,
  actionsPanel: chatHeaderActionsPanel,
  populateChatActionsMenu: (panel, chat) => { populatedWith = { panel, chat }; },
  currentChatId: null,
  listedChats: [
    { id: "chat-1", title: "Sessione di prova" },
    { id: "chat-2", title: "" },
  ],
};

renderChatHeaderTitle(headerContext);
assert.equal(chatHeaderTitle.textContent, "Nuova chat");
assert.equal(chatHeaderTitle.title, "");
assert.equal(headerTitleClasses.has("is-placeholder"), true);
assert.equal(chatHeaderActionsBtn.hidden, true);
assert.equal(headerContext.document.title, "Bureau @host-di-prova");

headerContext.currentChatId = "chat-1";
renderChatHeaderTitle(headerContext);
assert.equal(chatHeaderTitle.textContent, "Sessione di prova");
assert.equal(chatHeaderTitle.title, "Sessione di prova");
assert.equal(headerTitleClasses.has("is-placeholder"), false);
assert.equal(chatHeaderActionsBtn.hidden, false);
assert.equal(headerActionsAttrs["aria-label"], "Azioni chat Sessione di prova");
assert.equal(populatedWith?.panel, chatHeaderActionsPanel);
assert.equal(populatedWith?.chat?.id, "chat-1");
assert.equal(headerContext.document.title, "Sessione di prova | Bureau @host-di-prova");

headerContext.currentChatId = "chat-2";
renderChatHeaderTitle(headerContext);
assert.equal(chatHeaderTitle.textContent, "(senza titolo)");
assert.equal(chatHeaderTitle.title, "(senza titolo)");
assert.equal(headerTitleClasses.has("is-placeholder"), false);
assert.equal(chatHeaderActionsBtn.hidden, false);
assert.equal(headerContext.document.title, "(senza titolo) | Bureau @host-di-prova");

popoverOpen = true;
headerContext.currentChatId = null;
renderChatHeaderTitle(headerContext);
assert.equal(chatHeaderActionsBtn.hidden, true);
assert.equal(hidPopover, 1);
assert.ok(clearedPanel >= 2);
assert.equal(headerContext.document.title, "Bureau @host-di-prova");

headerContext.currentChatId = "chat-1";
renderChatHeaderTitle({ ...headerContext, sectionTitle: "Impostazioni" });
assert.equal(chatHeaderTitle.textContent, "Impostazioni");
assert.equal(headerTitleClasses.has("is-placeholder"), false);
assert.equal(chatHeaderActionsBtn.hidden, true);

console.log("Logo Bureau: apertura, chiusura, asset compatti e ingranditi, posizionamento in sidebar e titolo sessione in intestazione.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
