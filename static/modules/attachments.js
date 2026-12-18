export function createAttachments({
  state, input, document, window, URL, File, Event,
  attachmentPreviews, attachmentInput, attachmentBtn, attachmentPicker, attachmentDropzone,
}) {
function autoResize() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 140) + "px";
}
input.addEventListener("input", autoResize);

function renderAttachmentPreviews() {
  attachmentPreviews.innerHTML = "";
  state.attachedFiles.forEach((file, index) => {
    const preview = document.createElement("div");
    preview.className = "attachment-preview";
    if (file.type.startsWith("image/")) {
      const image = document.createElement("img");
      image.src = URL.createObjectURL(file);
      image.alt = file.name;
      image.onload = () => URL.revokeObjectURL(image.src);
      preview.appendChild(image);
    } else {
      const fileName = document.createElement("span");
      fileName.className = "attachment-file-name";
      fileName.textContent = file.name;
      preview.appendChild(fileName);
    }
    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.setAttribute("aria-label", window.bureauI18n.t(
      "chat.attachment.remove", { name: file.name },
    ));
    removeBtn.textContent = "×";
    removeBtn.addEventListener("click", () => {
      state.attachedFiles.splice(index, 1);
      renderAttachmentPreviews();
    });
    preview.append(removeBtn);
    attachmentPreviews.appendChild(preview);
  });
}

function addAttachments(files) {
  state.attachedFiles = [...state.attachedFiles, ...files].slice(0, 5);
  attachmentInput.value = "";
  renderAttachmentPreviews();
}

attachmentBtn.addEventListener("click", () => {
  attachmentPicker.hidden = !attachmentPicker.hidden;
  attachmentBtn.setAttribute("aria-expanded", String(!attachmentPicker.hidden));
});

attachmentDropzone.addEventListener("click", () => attachmentInput.click());
attachmentDropzone.addEventListener("keydown", (event) => {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    attachmentInput.click();
  }
});
attachmentInput.addEventListener("change", () => addAttachments(attachmentInput.files));
input.addEventListener("paste", (event) => {
  const supportedExtensions = {
    "image/avif": "avif",
    "image/gif": "gif",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
  };
  const imageFiles = Array.from(event.clipboardData?.items || [])
    .filter((item) => item.kind === "file" && supportedExtensions[item.type])
    .map((item, index) => {
      const file = item.getAsFile();
      if (!file) return null;
      return new File([file], `immagine-incollata-${Date.now()}-${index + 1}.${supportedExtensions[item.type]}`, {
        type: item.type,
        lastModified: Date.now(),
      });
    })
    .filter(Boolean);
  if (!imageFiles.length) return;

  event.preventDefault();
  const pastedText = event.clipboardData.getData("text/plain");
  if (pastedText) {
    input.setRangeText(pastedText, input.selectionStart, input.selectionEnd, "end");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }
  addAttachments(imageFiles);
  attachmentPicker.hidden = false;
  attachmentBtn.setAttribute("aria-expanded", "true");
});
attachmentDropzone.addEventListener("dragover", (event) => {
  event.preventDefault();
  attachmentDropzone.classList.add("dragging");
});
attachmentDropzone.addEventListener("dragleave", () => {
  attachmentDropzone.classList.remove("dragging");
});
attachmentDropzone.addEventListener("drop", (event) => {
  event.preventDefault();
  attachmentDropzone.classList.remove("dragging");
  addAttachments(event.dataTransfer.files);
});


  return { autoResize, renderAttachmentPreviews, addAttachments };
}
