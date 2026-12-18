const form = document.getElementById("loginForm");
const errEl = document.getElementById("err");
const notificationChatId = new URLSearchParams(window.location.search).get("chat");
if (notificationChatId && /^[a-zA-Z0-9_-]{1,128}$/.test(notificationChatId)) {
  sessionStorage.setItem("copilot-notification-chat", notificationChatId);
}
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.addEventListener("message", (event) => {
    if (event.data?.type === "open-chat" && typeof event.data.chatId === "string"
      && /^[a-zA-Z0-9_-]{1,128}$/.test(event.data.chatId)) {
      sessionStorage.setItem("copilot-notification-chat", event.data.chatId);
    }
  });
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const password = document.getElementById("password").value;
  errEl.textContent = "";
  try {
    const res = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password }),
    });
    if (res.ok) {
      const chatId = sessionStorage.getItem("copilot-notification-chat");
      window.location.href = chatId && /^[a-zA-Z0-9_-]{1,128}$/.test(chatId)
        ? `/?chat=${encodeURIComponent(chatId)}` : "/";
    } else {
      const result = await res.json().catch(() => ({}));
      errEl.textContent = result.error || window.bureauI18n.t("auth.login.password_invalid");
    }
  } catch {
    errEl.textContent = window.bureauI18n.t("login.error.network");
  }
});
