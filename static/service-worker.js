self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  event.respondWith(fetch(event.request));
});

self.addEventListener("push", (event) => {
  event.waitUntil((async () => {
    let payload;
    try {
      payload = event.data?.json();
    } catch (error) {
      console.error("Notifica push non leggibile:", error);
      return;
    }
    const types = new Set(["question", "done", "error", "cancelled", "message", "test"]);
    if (!payload || typeof payload !== "object" || Array.isArray(payload)
        || !types.has(payload.type)) {
      console.error("Tipo o payload di notifica push non valido");
      return;
    }
    const chatId = typeof payload?.chat_id === "string"
      && /^[a-zA-Z0-9_-]{1,128}$/.test(payload.chat_id) ? payload.chat_id : null;
    const eventId = typeof payload?.event_id === "string"
      && /^[a-zA-Z0-9_-]{1,128}$/.test(payload.event_id) ? payload.event_id : null;
    if (!eventId || (payload.type !== "test" && !chatId)) {
      console.error("Identificativo della notifica push non valido");
      return;
    }
    const legacy = typeof payload.body !== "string"
      && typeof payload.preview === "string";
    const title = typeof payload.title === "string" ? payload.title.trim()
      : payload.type === "test" ? "Bureau" : "";
    const body = typeof payload.body === "string" ? payload.body.trim()
      : legacy ? payload.preview.trim() : "";
    if (!title || title.length > 200 || body.length > 500) {
      console.error("Testo della notifica push non valido");
      return;
    }
    await self.registration.showNotification(title, {
      body,
      icon: "/icon-192.png",
      badge: "/icon-192.png",
      tag: `bureau-push-${payload.type}-${eventId}`,
      renotify: false,
      requireInteraction: false,
      data: { chatId },
    });
  })());
});

self.addEventListener("pushsubscriptionchange", (event) => {
  event.waitUntil((async () => {
    const previous = event.oldSubscription;
    const subscription = event.newSubscription || (previous
      ? await self.registration.pushManager.subscribe(previous.options) : null);
    if (!subscription) throw new Error("nuova iscrizione push non disponibile");
    const response = await fetch("/api/push/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Bureau-Request": "1" },
      body: JSON.stringify({
        subscription: subscription.toJSON(), previous_endpoint: previous?.endpoint || null,
      }),
    });
    if (!response.ok) throw new Error(`registrazione push non riuscita (HTTP ${response.status})`);
  })().catch((error) => console.error("Rinnovo iscrizione push non riuscito:", error)));
});

self.addEventListener("notificationclick", (event) => {
  const value = event.notification?.data?.chatId;
  const chatId = typeof value === "string" && /^[a-zA-Z0-9_-]{1,128}$/.test(value)
    ? value : null;
  event.notification.close();
  event.waitUntil((async () => {
    const clients = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const client of clients) {
      if (!client.url.startsWith(self.registration.scope)) continue;
      await client.focus();
      if (chatId) client.postMessage({ type: "open-chat", chatId });
      return;
    }
    const path = chatId ? `/?chat=${encodeURIComponent(chatId)}` : "/";
    const chatUrl = new URL(path, self.registration.scope);
    await self.clients.openWindow(chatUrl.href);
  })());
});
