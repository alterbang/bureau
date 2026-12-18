const assert = require("node:assert/strict");

async function main() {
  const { renderJobImages } = await import("../static/modules/job-images.js");
  const messagesEl = { children: [] };
  function addMessage(content, className) {
    const element = { content, className, dataset: {} };
    messagesEl.children.push(element);
    return element;
  }
  const image = {
    content: "![Logo](/api/chats/id/images/web-fetch-hash.svg)",
    image_url: "/api/chats/id/images/web-fetch-hash.svg",
  };
  const job = { id: "job-a", progress: { images: [image] } };
  renderJobImages(job, messagesEl, addMessage);
  renderJobImages(job, messagesEl, addMessage);
  assert.equal(messagesEl.children.length, 1);
  assert.equal(messagesEl.children[0].className, "bot fetch-image");
  assert.equal(messagesEl.children[0].content, image.content);
  assert.equal(messagesEl.children[0].dataset.fetchImage, image.image_url);
  assert.equal(messagesEl.children[0].dataset.jobImageJob, job.id);

  messagesEl.children = [{ dataset: { fetchImage: image.image_url } }];
  renderJobImages(job, messagesEl, addMessage);
  assert.equal(messagesEl.children.length, 1);
  messagesEl.children = [];
  renderJobImages(job, messagesEl, addMessage);
  assert.equal(messagesEl.children.length, 1);
  renderJobImages({ progress: {} }, messagesEl, addMessage);
  assert.equal(messagesEl.children.length, 1);
  const generated = {
    image_url: "/api/chats/id/images/generated-hash.png",
    generation: { format: "PNG", size: "1024×1024", quality: "high",
      model: "Flare", credits: 5.3125, prompt: "<b>Cat</b>" },
  };
  const document = {
    defaultView: { bureauI18n: { t: (key) => key } },
    createElement: () => ({
      children: [],
      appendChild(child) { this.children.push(child); },
      append(...children) { this.children.push(...children); },
    }),
  };
  let caption;
  renderJobImages({ id: "gen", progress: { images: [generated] } }, messagesEl,
    (content, cls, model, ts, usage) => {
      assert.equal(cls, "bot generated-image");
      assert.equal(model, "Flare");
      assert.equal(usage.ai_credits, 5.3125);
      return {
        dataset: {}, ownerDocument: document, querySelector: () => null,
        insertBefore(element) { caption = element; },
      };
    });
  assert.equal(caption.textContent, "PNG · 1024×1024 · high");
  assert.equal(caption.children[0].href, `${generated.image_url}?download=1`);
  assert.equal(caption.children[0].download, "generated-hash.png");
  assert.equal(caption.children[1].children[1], "<b>Cat</b>");
  console.log("Immagini web_fetch: messaggi live, deduplicazione e ripristino dopo cambio chat.");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
