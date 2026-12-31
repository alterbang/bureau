const UNITS = { m: "m", h: "h", d: "d", g: "d" };
const REMAINING_KEYS = {
  m: "rootAccess.remaining.m", h: "rootAccess.remaining.h", d: "rootAccess.remaining.d",
};
const RENDER_INTERVAL = 15000;
const REFRESH_INTERVAL = 60000;

// "15m", "2h", "3d" or the Italian "3g": the server only knows the first three.
export function parseRootDuration(text) {
  const match = text.trim().match(/^(\d{1,5})\s*([mhdg])$/i);
  return match && Number(match[1]) > 0
    ? { count: Number(match[1]), unit: UNITS[match[2].toLowerCase()] } : null;
}

export function createRootAccess({
  document, window, jsonRequest, showNotice, now = Date.now,
  setInterval = globalThis.setInterval,
}) {
  const element = (id) => document.getElementById(id);
  const indicator = element("rootAccessIndicator");
  const block = element("rootAccessBlock");
  const status = element("rootAccessStatus");
  const enableButton = element("rootAccessEnable");
  const revokeButton = element("rootAccessRevoke");
  const passwordless = element("rootAccessPasswordless");
  const dialog = element("rootAccessDialog");
  const form = element("rootAccessForm");
  const count = element("rootAccessCount");
  const unit = element("rootAccessUnit");
  const password = element("rootAccessPassword");
  const dialogStatus = element("rootAccessDialogStatus");
  const confirmButton = element("rootAccessConfirm");
  const cancelButton = element("rootAccessCancel");
  const t = (key, parameters) => window.bureauI18n.t(key, parameters);
  let available = false;
  let deadline = 0;
  let lastRefresh = 0;
  let request = 0;

  function remainingText() {
    const minutes = Math.ceil((deadline - now()) / 60000);
    const parts = minutes >= 1440
      ? [["d", Math.floor(minutes / 1440)], ["h", Math.floor(minutes % 1440 / 60)]]
      : [["h", Math.floor(minutes / 60)], ["m", minutes % 60]];
    return parts.filter(([, value]) => value)
      .map(([name, value]) => t(REMAINING_KEYS[name], { count: value })).join(" ");
  }

  function render() {
    const active = deadline > now();
    const time = active ? remainingText() : "";
    block.hidden = !available;
    indicator.hidden = !active;
    revokeButton.hidden = !active;
    status.textContent = active ? t("rootAccess.active", { time }) : t("rootAccess.inactive");
    if (!active) return;
    indicator.textContent = `root ${time}`;
    const label = t("rootAccess.indicator", { time });
    indicator.setAttribute("aria-label", label);
    indicator.title = label;
  }

  function apply(data) {
    available = data.available;
    deadline = data.remaining_seconds ? now() + data.remaining_seconds * 1000 : 0;
    if (typeof data.passwordless === "boolean") passwordless.hidden = !data.passwordless;
    render();
  }

  // A slow status response must not undo a later change.
  async function send(method, body, query = "") {
    const id = ++request;
    const data = await jsonRequest(`/api/root-access${query}`, method, body);
    if (id === request) apply(data);
  }

  async function loadRootAccess(checkPasswordless = false) {
    lastRefresh = now();
    try {
      await send("GET", undefined, checkPasswordless ? "?check=1" : "");
    } catch (error) {
      status.textContent = error.message;
    }
  }

  function openDialog(duration = null) {
    if (duration) {
      count.value = String(duration.count);
      unit.value = duration.unit;
    }
    password.value = "";
    dialogStatus.textContent = "";
    if (!dialog.open) dialog.showModal();
    password.focus();
  }

  async function revoke() {
    revokeButton.disabled = indicator.disabled = true;
    try {
      await send("DELETE");
    } catch (error) {
      showNotice(error.message);
      await loadRootAccess();
    } finally {
      revokeButton.disabled = indicator.disabled = false;
    }
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (confirmButton.disabled) return;
    const body = { duration: `${count.value}${unit.value}`, password: password.value };
    password.value = "";
    dialogStatus.textContent = "";
    confirmButton.disabled = cancelButton.disabled = true;
    try {
      await send("POST", body);
      dialog.close();
    } catch (error) {
      dialogStatus.textContent = error.message;
    } finally {
      confirmButton.disabled = cancelButton.disabled = false;
      if (dialog.open) password.focus();
    }
  });
  dialog.addEventListener("cancel", (event) => {
    if (confirmButton.disabled) event.preventDefault();
  });
  dialog.addEventListener("close", () => { password.value = ""; });
  cancelButton.addEventListener("click", () => dialog.close());
  enableButton.addEventListener("click", () => openDialog());
  revokeButton.addEventListener("click", revoke);
  indicator.addEventListener("click", async () => {
    if (await window.bureauDialog.confirm({
      message: t("rootAccess.revokeConfirm"), confirmLabel: t("rootAccess.revoke"),
    })) await revoke();
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) void loadRootAccess();
  });
  setInterval(() => {
    if (document.hidden) return;
    const expired = deadline && deadline <= now();
    if (expired || now() - lastRefresh >= REFRESH_INTERVAL) void loadRootAccess();
    else if (deadline) render();
  }, RENDER_INTERVAL);

  // Returns true when the command was accepted and can leave the composer.
  function runRootCommand(text) {
    const argument = text.replace(/^\/root/i, "").trim();
    const duration = parseRootDuration(argument);
    if (!available) showNotice(t("api.rootAccess.unavailable"));
    else if (/^off$/i.test(argument)) {
      void revoke();
      return true;
    } else if (!argument || duration) {
      openDialog(duration);
      return true;
    } else showNotice(t("rootAccess.syntax"));
    return false;
  }

  return { loadRootAccess, runRootCommand, isRootAccessAvailable: () => available };
}
