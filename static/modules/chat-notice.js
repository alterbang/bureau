export function showChatNotice(chatNotice, message, success = false) {
  chatNotice.textContent = message;
  chatNotice.hidden = !message;
  chatNotice.classList.toggle("is-success", success);
}
