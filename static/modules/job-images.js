export function addImageMessage(image, addMessage) {
  const details = image.generation;
  const element = addMessage(
    image.content, details ? "bot generated-image" : "bot fetch-image",
    details?.model || null, image.ts || null,
    Number.isFinite(details?.credits) ? { ai_credits: details.credits } : null,
  );
  element.dataset.fetchImage = image.image_url;
  if (!details) return element;
  const document = element.ownerDocument;
  const i18n = document.defaultView.bureauI18n;
  const preview = element.querySelector(".message-image img");
  if (preview) preview.alt = i18n.t("chat.image.generated");
  const caption = document.createElement("div");
  caption.className = "generation-details";
  caption.textContent = [details.format, details.size, details.quality].filter(Boolean).join(" · ");
  const download = document.createElement("a");
  download.className = "markdown-link";
  download.href = `${image.image_url}?download=1`;
  download.download = image.image_url.split("/").pop();
  download.textContent = i18n.t("chat.image.download");
  caption.appendChild(download);
  if (details.prompt) {
    const prompt = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = i18n.t("chat.image.prompt");
    prompt.append(summary, details.prompt);
    caption.appendChild(prompt);
  }
  element.insertBefore(caption, element.querySelector(".msg-metadata"));
  return element;
}

export function renderJobImages(job, messagesEl, addMessage) {
  for (const image of job.progress.images || []) {
    if (!Array.from(messagesEl.children).some(
      (element) => element.dataset.fetchImage === image.image_url,
    )) {
      const element = addImageMessage(image, addMessage);
      element.dataset.jobImageJob = job.id;
    }
  }
}
