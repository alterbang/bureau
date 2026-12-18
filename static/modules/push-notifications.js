const PUSH_NOTIFICATIONS_STORAGE_KEY = "bureau-push-notifications";
const PUSH_ENDPOINT_STORAGE_KEY = "bureau-push-endpoint";
const PUSH_PENDING_REMOVAL_STORAGE_KEY = "bureau-push-pending-removal";

export function createPushNotifications({ window, navigator, localStorage, Notification, pushNotificationToggle, pushNotificationTest, pushNotificationStatus, jsonRequest, atob = globalThis.atob }) {
  let pushNotificationReady = false;
  let pushNotificationBusy = false;
  let pushNotificationSync = null;

  function supportsPushNotifications() {
    return "Notification" in window && "serviceWorker" in navigator
      && "PushManager" in window && window.isSecureContext;
  }

  function updatePushNotificationSettings(message = null) {
    const supported = supportsPushNotifications();
    const enabled = localStorage.getItem(PUSH_NOTIFICATIONS_STORAGE_KEY) === "enabled";
    pushNotificationToggle.disabled = !supported || pushNotificationBusy;
    pushNotificationTest.disabled = !supported || !enabled || !pushNotificationReady
      || pushNotificationBusy || Notification.permission !== "granted";
    pushNotificationToggle.textContent = window.bureauI18n.t(
      enabled ? "push.settings.disable" : "push.settings.enable",
    );
    if (message) {
      pushNotificationStatus.textContent = message;
    } else if (!supported) {
      pushNotificationStatus.textContent =
        window.bureauI18n.t("push.settings.requiresHttps");
    } else if (Notification.permission === "denied") {
      pushNotificationStatus.textContent =
        window.bureauI18n.t("push.settings.permissionDenied");
    } else if (enabled && pushNotificationReady) {
      pushNotificationStatus.textContent =
        window.bureauI18n.t("push.settings.active");
    } else if (enabled) {
      pushNotificationStatus.textContent =
        window.bureauI18n.t("push.settings.unverified");
    } else {
      pushNotificationStatus.textContent =
        window.bureauI18n.t("push.settings.disabled");
    }
  }

  function pushApplicationKey(value) {
    const padded = value.replace(/-/g, "+").replace(/_/g, "/")
      + "=".repeat((4 - value.length % 4) % 4);
    return Uint8Array.from(atob(padded), (character) => character.charCodeAt(0));
  }

  function pushKeyMatches(subscription, publicKey) {
    const key = subscription.options?.applicationServerKey;
    if (!key) return false;
    const current = new Uint8Array(key);
    const expected = pushApplicationKey(publicKey);
    return current.length === expected.length
      && current.every((byte, index) => byte === expected[index]);
  }

  async function pushRegistration() {
    const registration = await navigator.serviceWorker.register("/service-worker.js");
    if (registration.active) return registration;
    let timer;
    try {
      return await Promise.race([
        navigator.serviceWorker.ready,
        new Promise((_resolve, reject) => {
          timer = setTimeout(() => reject(new Error(
            window.bureauI18n.t("push.error.workerNotReady"),
          )), 10000);
        }),
      ]);
    } finally {
      clearTimeout(timer);
    }
  }

  async function removePendingPushSubscriptions(currentEndpoint = null) {
    const saved = localStorage.getItem(PUSH_PENDING_REMOVAL_STORAGE_KEY);
    if (!saved) return;
    const pending = JSON.parse(saved);
    if (!Array.isArray(pending) || pending.length > 2
      || pending.some((endpoint) => typeof endpoint !== "string" || !endpoint)) {
      throw new Error(window.bureauI18n.t("push.error.pendingSubscriptionsInvalid"));
    }
    const endpoints = [...new Set(pending)].filter((endpoint) => endpoint !== currentEndpoint);
    if (endpoints.length) {
      await jsonRequest("/api/push/subscriptions", "DELETE", { endpoints });
    }
    localStorage.removeItem(PUSH_PENDING_REMOVAL_STORAGE_KEY);
  }

  async function syncPushNotificationSettings() {
    if (!supportsPushNotifications()) {
      updatePushNotificationSettings();
      return;
    }
    if (pushNotificationSync) return pushNotificationSync;
    const operation = (async () => {
      const enabled = localStorage.getItem(PUSH_NOTIFICATIONS_STORAGE_KEY) === "enabled";
      const previous = localStorage.getItem(PUSH_ENDPOINT_STORAGE_KEY);
      if (!enabled) {
        pushNotificationReady = false;
        if (localStorage.getItem(PUSH_PENDING_REMOVAL_STORAGE_KEY)) {
          await removePendingPushSubscriptions();
        } else if (previous) {
          await jsonRequest("/api/push/subscriptions", "DELETE", { endpoints: [previous] });
        }
        localStorage.removeItem(PUSH_ENDPOINT_STORAGE_KEY);
        return;
      }
      if (Notification.permission !== "granted") {
        throw new Error(window.bureauI18n.t("push.error.permissionUnavailable"));
      }
      const registration = await pushRegistration();
      const subscription = await registration.pushManager.getSubscription();
      if (!subscription) {
        throw new Error(window.bureauI18n.t("push.error.subscriptionExpired"));
      }
      const { public_key: publicKey } = await jsonRequest("/api/push/key", "GET");
      if (!pushKeyMatches(subscription, publicKey)) {
        throw new Error(window.bureauI18n.t("push.error.keyChanged"));
      }
      await jsonRequest("/api/push/subscriptions", "POST", {
        subscription: subscription.toJSON(), previous_endpoint: previous || null,
      });
      localStorage.setItem(PUSH_ENDPOINT_STORAGE_KEY, subscription.endpoint);
      await removePendingPushSubscriptions(subscription.endpoint);
      pushNotificationReady = true;
    })();
    pushNotificationSync = operation.then(() => {
      updatePushNotificationSettings();
    }, (error) => {
      pushNotificationReady = false;
      updatePushNotificationSettings(window.bureauI18n.t(
        "push.settings.verificationFailed", { error: error.message },
      ));
    });
    try {
      await pushNotificationSync;
    } finally {
      pushNotificationSync = null;
    }
  }

  async function setPushNotificationsEnabled(enabled) {
    if (enabled) {
      const permission = Notification.permission === "default"
        ? await Notification.requestPermission() : Notification.permission;
      if (permission !== "granted") {
        throw new Error(window.bureauI18n.t("push.error.permissionNotGranted"));
      }
    }
    if (pushNotificationSync) await pushNotificationSync;
    const registration = await pushRegistration();
    let subscription = await registration.pushManager.getSubscription();
    const previous = localStorage.getItem(PUSH_ENDPOINT_STORAGE_KEY)
      || subscription?.endpoint || null;
    if (!enabled) {
      const endpoints = [...new Set([subscription?.endpoint, previous].filter(Boolean))];
      if (endpoints.length) {
        localStorage.setItem(PUSH_PENDING_REMOVAL_STORAGE_KEY, JSON.stringify(endpoints));
      }
      if (subscription && !await subscription.unsubscribe()) {
        throw new Error(window.bureauI18n.t("push.error.unsubscribeFailed"));
      }
      localStorage.removeItem(PUSH_NOTIFICATIONS_STORAGE_KEY);
      pushNotificationReady = false;
      await removePendingPushSubscriptions();
      localStorage.removeItem(PUSH_ENDPOINT_STORAGE_KEY);
      return;
    }
    const { public_key: publicKey } = await jsonRequest("/api/push/key", "GET");
    if (subscription && !pushKeyMatches(subscription, publicKey)) {
      if (!await subscription.unsubscribe()) {
        throw new Error(window.bureauI18n.t("push.error.subscriptionUpdateFailed"));
      }
      subscription = null;
    }
    if (!subscription) {
      subscription = await registration.pushManager.subscribe({
        userVisibleOnly: true, applicationServerKey: pushApplicationKey(publicKey),
      });
    }
    localStorage.setItem(PUSH_NOTIFICATIONS_STORAGE_KEY, "enabled");
    if (!previous) localStorage.setItem(PUSH_ENDPOINT_STORAGE_KEY, subscription.endpoint);
    await jsonRequest("/api/push/subscriptions", "POST", {
      subscription: subscription.toJSON(), previous_endpoint: previous,
    });
    localStorage.setItem(PUSH_ENDPOINT_STORAGE_KEY, subscription.endpoint);
    await removePendingPushSubscriptions(subscription.endpoint);
    pushNotificationReady = true;
  }

  pushNotificationToggle.addEventListener("click", async () => {
    pushNotificationBusy = true;
    updatePushNotificationSettings();
    let message = null;
    try {
      await setPushNotificationsEnabled(
        localStorage.getItem(PUSH_NOTIFICATIONS_STORAGE_KEY) !== "enabled",
      );
    } catch (error) {
      pushNotificationReady = false;
      message = window.bureauI18n.t("push.settings.updateFailed", {
        error: error.message,
      });
    } finally {
      pushNotificationBusy = false;
      updatePushNotificationSettings(message);
    }
  });

  pushNotificationTest.addEventListener("click", async () => {
    pushNotificationBusy = true;
    updatePushNotificationSettings();
    let message;
    try {
      const registration = await pushRegistration();
      const subscription = await registration.pushManager.getSubscription();
      if (!subscription) {
        throw new Error(window.bureauI18n.t("push.error.subscriptionUnavailable"));
      }
      await jsonRequest("/api/push/test", "POST", { endpoint: subscription.endpoint });
      message = window.bureauI18n.t("push.settings.testAccepted");
    } catch (error) {
      message = window.bureauI18n.t("push.settings.testFailed", {
        error: error.message,
      });
    } finally {
      pushNotificationBusy = false;
      updatePushNotificationSettings(message);
    }
  });

  updatePushNotificationSettings();
  syncPushNotificationSettings();
  window.addEventListener("online", syncPushNotificationSettings);
  return { syncPushNotificationSettings };
}
