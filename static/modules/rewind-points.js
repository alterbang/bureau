export async function loadChatRewindPoints(chatId, { fetch, window, readApiResponse }) {
  const response = await fetch(`/api/chats/${chatId}/rewind-points`);
  if (response.status === 401) {
    window.location.href = "/login.html";
    throw new Error("non autenticato");
  }
  const data = await readApiResponse(response);
  if (!response.ok) {
    if (response.status === 409
      && /Copilot Studio|Claude|Codex/.test(data.error || "")) {
      return new Set();
    }
    throw new Error(data.error || window.bureauI18n.t("rewind.points.unavailable"));
  }
  if (!Array.isArray(data.points)) {
    throw new Error(window.bureauI18n.t("rewind.points.invalidResponse"));
  }
  const pointIds = new Set(data.points
    .map((point) => point.event_id)
    .filter((eventId) => typeof eventId === "string"));
  return pointIds;
}

