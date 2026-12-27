const assert = require("node:assert/strict");

class Element {
  constructor(tag, document) {
    Object.assign(this, { tag, ownerDocument: document, children: [], dataset: {}, textContent: "" });
  }
  append(...children) { this.children.push(...children); }
  insertBefore(child, before) {
    this.children.splice(before ? this.children.indexOf(before) : this.children.length, 0, child);
  }
  querySelector() { return this.children.find((child) => child.className === "msg-metadata") || null; }
}

(async () => {
  const { renderJobFiles, addFileMessage } = await import("../static/modules/job-files.js");
  const document = {
    createElement: (tag) => new Element(tag, document),
    defaultView: { bureauI18n: { language: "it", t: (key, { name }) => `${key}:${name}` } },
  };
  const messagesEl = new Element("main", document);
  const addMessage = () => {
    const element = document.createElement("div");
    const metadata = document.createElement("div");
    metadata.className = "msg-metadata";
    element.append(metadata);
    messagesEl.append(element);
    return element;
  };
  const file = { url: "/api/chats/c/files/f", name: "<b>dati</b>.csv", size: 1500000 };
  const job = { progress: { files: [file] } };
  renderJobFiles(job, messagesEl, addMessage);
  renderJobFiles(job, messagesEl, addMessage);
  assert.equal(messagesEl.children.length, 1);
  const [row, metadata] = messagesEl.children[0].children;
  assert.equal(metadata.className, "msg-metadata");
  assert.deepEqual([row.children[0].href, row.children[0].download, row.children[0].textContent],
    [file.url, file.name, file.name]);
  assert.match(row.children[1].textContent, /^1,5\s?MB$/);
  const missing = addFileMessage({ url: "/x", name: "perso.txt" }, addMessage);
  assert.equal(missing.children[0].textContent, "chat.file.unavailable:perso.txt");
  console.log("File inviati: link, dimensione, deduplicazione e file mancante");
})().catch((error) => { console.error(error); process.exitCode = 1; });
