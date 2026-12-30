const assert = require("node:assert/strict");

function button() {
  return {
    disabled: false,
    textContent: "",
    addEventListener(type, callback) {
      if (type === "click") this.click = callback;
      if (type === "change") {
        this.toggle = () => { this.checked = !this.checked; return callback(); };
      }
    },
  };
}

const stored = new Map();
const calls = [];
let currentSubscription = null;
let failMethod = null;
let failMessage = "rete non disponibile";
let permissionCalls = 0;
const publicKey = Buffer.from(Uint8Array.from({ length: 65 }, (_, i) => i)).toString("base64url");
const toggle = button();
const test = button();
const status = { textContent: "" };
let summary = "";
const permission = {
  permission: "default",
  async requestPermission() {
    permissionCalls += 1;
    this.permission = "granted";
    return this.permission;
  },
};
const registration = {
  active: {},
  pushManager: {
    async getSubscription() { return currentSubscription; },
    async subscribe(options) {
      assert.equal(options.userVisibleOnly, true);
      currentSubscription = {
        endpoint: "https://fcm.googleapis.com/fcm/send/new",
        options: { applicationServerKey: options.applicationServerKey.buffer },
        toJSON() { return { endpoint: this.endpoint, keys: { auth: "auth", p256dh: "key" } }; },
        async unsubscribe() { currentSubscription = null; return true; },
      };
      return currentSubscription;
    },
  },
};
const context = {
  pushNotificationToggle: toggle,
  pushNotificationTest: test,
  pushNotificationStatus: status,
  onSummary: (text) => { summary = text; },
  Notification: permission,
  navigator: { serviceWorker: {
    ready: Promise.resolve(registration), register: async () => registration,
  } },
  window: {
    Notification: true, PushManager: true, isSecureContext: true,
    addEventListener() {},
    bureauI18n: { t: (key, parameters = {}) => ({
      "settings.notifications.enabled": "Attive",
      "settings.notifications.disabled": "Disattivate",
      "push.settings.requiresHttps": "Le notifiche push richiedono HTTPS e un browser compatibile.",
      "push.settings.permissionDenied": "Permesso negato: abilita le notifiche nelle impostazioni del browser.",
      "push.settings.unverified": "Iscrizione push non ancora verificata.",
      "push.settings.verificationFailed": `Notifiche push non verificate: ${parameters.error}`,
      "push.settings.updateFailed": `Impossibile aggiornare le notifiche push: ${parameters.error}`,
      "push.settings.testAccepted": "Push accettata dal servizio: verifica la ricezione su questo dispositivo.",
      "push.settings.testFailed": `Impossibile inviare il push di prova: ${parameters.error}`,
      "push.error.workerNotReady": "service worker non pronto",
      "push.error.pendingSubscriptionsInvalid": "elenco delle iscrizioni da rimuovere non valido",
      "push.error.permissionUnavailable": "permesso non disponibile; disattiva e riattiva le notifiche",
      "push.error.subscriptionExpired": "iscrizione scaduta; disattiva e riattiva le notifiche",
      "push.error.keyChanged": "chiave push cambiata; disattiva e riattiva le notifiche",
      "push.error.permissionNotGranted": "permesso per le notifiche non concesso",
      "push.error.unsubscribeFailed": "impossibile disattivare l'iscrizione nel browser",
      "push.error.subscriptionUpdateFailed": "impossibile aggiornare l'iscrizione nel browser",
      "push.error.subscriptionUnavailable": "iscrizione push non disponibile",
    })[key] },
  },
  localStorage: {
    getItem: (key) => stored.get(key) || null,
    setItem: (key, value) => stored.set(key, value),
    removeItem: (key) => stored.delete(key),
  },
  atob: (value) => Buffer.from(value, "base64").toString("binary"),
  Uint8Array,
  console,
  async jsonRequest(url, method, body) {
    calls.push({ url, method, body });
    if (failMethod === method) {
      failMethod = null;
      throw new Error(failMessage);
    }
    if (url === "/api/push/key") return { public_key: publicKey };
    return { ok: true };
  },
};

async function main() {
  const { createPushNotifications } = await import("../static/modules/push-notifications.js");
  Object.assign(context, createPushNotifications(context));
  await context.syncPushNotificationSettings();
  assert.equal(toggle.checked, false);
  assert.equal(summary, "Disattivate");
  assert.equal(status.textContent, "");
  assert.equal(test.disabled, true);
  const enabling = toggle.toggle();
  assert.equal(permissionCalls, 1);
  await enabling;
  assert.equal(stored.get("bureau-push-notifications"), "enabled");
  assert.equal(stored.get("bureau-push-endpoint"), currentSubscription.endpoint);
  assert.equal(toggle.checked, true);
  assert.equal(summary, "Attive");
  assert.equal(test.disabled, false);
  assert.equal(calls.find((call) => call.method === "POST").body.subscription.endpoint,
    currentSubscription.endpoint);

  await test.click();
  assert.match(status.textContent, /accettata dal servizio/);
  assert.equal(calls.at(-1).url, "/api/push/test");

  failMethod = "POST";
  failMessage = "iscrizione push scaduta: disattiva e riattiva le notifiche";
  await context.syncPushNotificationSettings();
  assert.match(status.textContent, /iscrizione push scaduta/);
  assert.equal(test.disabled, true);

  await toggle.toggle();
  assert.equal(currentSubscription, null);
  assert.equal(stored.has("bureau-push-notifications"), false);
  assert.equal(stored.has("bureau-push-endpoint"), false);
  assert.equal(calls.at(-1).method, "DELETE");

  failMethod = "POST";
  failMessage = "rete non disponibile";
  await toggle.toggle();
  assert.match(status.textContent, /rete non disponibile/);
  assert.equal(stored.get("bureau-push-notifications"), "enabled");
  assert.equal(test.disabled, true);
  await context.syncPushNotificationSettings();
  assert.equal(test.disabled, false);
  assert.equal(status.textContent, "");

  stored.set("bureau-push-endpoint", "https://fcm.googleapis.com/fcm/send/old");
  failMethod = "DELETE";
  await toggle.toggle();
  assert.equal(currentSubscription, null);
  assert.equal(stored.has("bureau-push-notifications"), false);
  assert.equal(stored.has("bureau-push-endpoint"), true);
  assert.equal(JSON.parse(stored.get("bureau-push-pending-removal")).length, 2);
  assert.match(status.textContent, /rete non disponibile/);
  await context.syncPushNotificationSettings();
  assert.equal(stored.has("bureau-push-endpoint"), false);
  assert.equal(stored.has("bureau-push-pending-removal"), false);
  assert.equal(calls.at(-1).body.endpoints.length, 2);

  console.log("Notifiche push: attivazione, prova simulata, disattivazione e recupero errori");
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
