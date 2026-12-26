export function showChatNotice(chatNotice, message, success = false, pending = false) {
  chatNotice.textContent = message;
  chatNotice.hidden = !message;
  chatNotice.classList.toggle("is-success", success);
  chatNotice.classList.toggle("is-pending", pending);
}
