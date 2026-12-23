// Shared modal used in place of the native confirm, prompt and alert dialogs.
// Only one dialog is open at a time: opening a new one cancels the previous one.
export function createBureauDialog({ window, document }) {
  const dialog = document.getElementById("bureauDialog");
  const messageEl = document.getElementById("bureauDialogMessage");
  const field = document.getElementById("bureauDialogField");
  const confirmButton = document.getElementById("bureauDialogConfirm");
  const cancelButton = document.getElementById("bureauDialogCancel");
  let pending = null;

  function close(result) {
    const resolve = pending;
    if (!resolve) return;
    pending = null;
    if (dialog.open) dialog.close();
    resolve(result);
  }

  function submit() {
    close(field.hidden ? true : field.value);
  }

  confirmButton.addEventListener("click", submit);
  cancelButton.addEventListener("click", () => close(null));
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close(null);
  });
  field.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.shiftKey || field.dataset.multiline === "true") return;
    event.preventDefault();
    submit();
  });

  // Resolves true (confirm) or null (cancel); with a value, resolves the text or null.
  function open({ message, confirmLabel, value = null, multiline = false }) {
    close(null);
    messageEl.textContent = message;
    confirmButton.textContent = confirmLabel;
    cancelButton.textContent = window.bureauI18n.t("common.cancel");
    field.hidden = value === null;
    field.value = value ?? "";
    field.rows = multiline ? 10 : 1;
    field.dataset.multiline = multiline ? "true" : "false";
    return new Promise((resolve) => {
      pending = resolve;
      dialog.showModal();
      (field.hidden ? confirmButton : field).focus();
    });
  }

  return {
    async confirm(options) {
      return (await open(options)) === true;
    },
    async prompt(options) {
      return open({ ...options, value: options.value ?? "" });
    },
  };
}
