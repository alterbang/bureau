function formatSize(size, language) {
  const units = ["byte", "kilobyte", "megabyte"];
  let unit = 0;
  while (size >= 1000 && unit < units.length - 1) {
    size /= 1000;
    unit += 1;
  }
  return new Intl.NumberFormat(language, {
    style: "unit", unit: units[unit], maximumFractionDigits: 1,
  }).format(size);
}

export function addFileMessage(file, addMessage) {
  const element = addMessage("", "bot shared-file", null, file.ts || null);
  element.dataset.sharedFile = file.url;
  const document = element.ownerDocument;
  const i18n = document.defaultView.bureauI18n;
  const row = document.createElement("div");
  row.className = "generation-details";
  if (Number.isFinite(file.size)) {
    const link = document.createElement("a");
    link.className = "markdown-link";
    link.href = file.url;
    link.download = file.name;
    link.textContent = file.name;
    const size = document.createElement("span");
    size.textContent = formatSize(file.size, i18n.language);
    row.append(link, size);
  } else {
    row.textContent = i18n.t("chat.file.unavailable", { name: file.name });
  }
  element.insertBefore(row, element.querySelector(".msg-metadata"));
  return element;
}

export function renderJobFiles(job, messagesEl, addMessage) {
  for (const file of job.progress.files || []) {
    if (!Array.from(messagesEl.children).some(
      (element) => element.dataset.sharedFile === file.url,
    )) addFileMessage(file, addMessage);
  }
}
