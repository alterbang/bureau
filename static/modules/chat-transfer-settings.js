import { promptChatTransferRecipient } from "./chat-transfer-actions.js";

export function createChatTransferSettings({ document, window, jsonRequest, onSummary = () => {} }) {
  const chatTransferSettingsForm = document.getElementById("chatTransferSettingsForm");
  const chatTransferToken = document.getElementById("chatTransferToken");
  const saveChatTransferSettings = document.getElementById("saveChatTransferSettings");
  const chatTransferSettingsStatus = document.getElementById("chatTransferSettingsStatus");
  let revealedChatTransferToken = null;

  function summarize(configured) {
    onSummary(window.bureauI18n.t(
      configured ? "settings.transfer.summary.configured" : "settings.transfer.summary.missing",
    ));
  }

  async function loadChatTransferSettings() {
    saveChatTransferSettings.disabled = true;
    try {
      const data = await jsonRequest("/api/chat-transfer/settings", "GET");
      if (typeof data.token_configured !== "boolean") {
        throw new Error(window.bureauI18n.t("settings.transfer.invalid"));
      }
      chatTransferToken.value = "";
      revealedChatTransferToken = null;
      chatTransferToken.type = "password";
      document.getElementById("toggleChatTransferToken").textContent =
        window.bureauI18n.t("settings.transfer.show");
      document.getElementById("toggleChatTransferToken").setAttribute("aria-pressed", "false");
      chatTransferSettingsStatus.textContent = data.token_configured
        ? window.bureauI18n.t(
          data.token_source === "environment"
            ? "settings.transfer.token.configured.environment"
            : "settings.transfer.token.configured",
        )
        : window.bureauI18n.t("settings.transfer.token.missing");
      summarize(data.token_configured);
      saveChatTransferSettings.disabled = false;
    } catch (error) {
      chatTransferSettingsStatus.textContent = error.message;
    }
  }

  document.getElementById("generateChatTransferToken").addEventListener("click", () => {
    if (!window.crypto?.getRandomValues) {
      chatTransferSettingsStatus.textContent =
        window.bureauI18n.t("settings.transfer.token.generationUnavailable");
      return;
    }
    const bytes = new Uint8Array(32);
    window.crypto.getRandomValues(bytes);
    revealedChatTransferToken = null;
    chatTransferToken.value = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
    chatTransferToken.type = "text";
    document.getElementById("toggleChatTransferToken").textContent =
      window.bureauI18n.t("settings.transfer.hide");
    document.getElementById("toggleChatTransferToken").setAttribute("aria-pressed", "true");
    chatTransferSettingsStatus.textContent =
      window.bureauI18n.t("settings.transfer.token.generated");
  });

  document.getElementById("toggleChatTransferToken").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const visible = chatTransferToken.type === "text";
    if (!visible && !chatTransferToken.value) {
      button.disabled = true;
      try {
        const data = await jsonRequest("/api/chat-transfer/token", "POST");
        if (typeof data.token !== "string" || !data.token) {
          throw new Error(window.bureauI18n.t("settings.transfer.token.invalid"));
        }
        if (chatTransferToken.value) return;
        chatTransferToken.value = data.token;
        revealedChatTransferToken = data.token;
        chatTransferSettingsStatus.textContent =
          window.bureauI18n.t("settings.transfer.token.retrieved");
      } catch (error) {
        chatTransferSettingsStatus.textContent = window.bureauI18n.t(
          "settings.transfer.token.revealError",
          { error: error.message },
        );
        return;
      } finally {
        button.disabled = false;
      }
    }
    chatTransferToken.type = visible ? "password" : "text";
    button.textContent = window.bureauI18n.t(
      visible ? "settings.transfer.show" : "settings.transfer.hide",
    );
    button.setAttribute("aria-pressed", String(!visible));
  });

  chatTransferSettingsForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    saveChatTransferSettings.disabled = true;
    chatTransferSettingsStatus.textContent = window.bureauI18n.t("settings.status.saving");
    try {
      const data = await jsonRequest("/api/chat-transfer/settings", "PUT", {
        token: chatTransferToken.value === revealedChatTransferToken ? "" : chatTransferToken.value,
      });
      chatTransferSettingsStatus.textContent = data.token_configured
        ? window.bureauI18n.t("settings.transfer.saved")
        : window.bureauI18n.t("settings.transfer.token.missing");
      summarize(data.token_configured);
    } catch (error) {
      chatTransferSettingsStatus.textContent = error.message;
    } finally {
      saveChatTransferSettings.disabled = false;
    }
  });

  document.getElementById("testChatTransfer").addEventListener("click", async (event) => {
    const button = event.currentTarget;
    try {
      const recipient = await promptChatTransferRecipient(window);
      if (!recipient) return;
      button.disabled = true;
      chatTransferSettingsStatus.textContent = window.bureauI18n.t("settings.transfer.testing");
      const data = await jsonRequest("/api/chat-transfer/test", "POST", recipient);
      if (data.ok !== true) {
        throw new Error(window.bureauI18n.t("settings.transfer.testInvalid"));
      }
      chatTransferSettingsStatus.textContent =
        window.bureauI18n.t("settings.transfer.success");
    } catch (error) {
      chatTransferSettingsStatus.textContent = window.bureauI18n.t(
        "settings.transfer.testFailed", { error: error.message },
      );
    } finally {
      button.disabled = false;
    }
  });
  return { loadChatTransferSettings };
}
