export function directoryName(path) {
  const directory = typeof path === "string" ? path.trim() : "";
  if (!directory) return null;
  return directory.split(/[\\/]/).filter(Boolean).at(-1) || directory;
}

export function isDirectoryPickerCommand(text) {
  return /^\/cwd\s*$/i.test(text);
}

export function createEnsureCwdChat({
  getCurrentChatId, getPendingChatId, providerSelect, providerSupports, showNotice,
  window, providerDisplayName, createNewChat, permissionModeSelects, getLastPermissionMode,
}) {
  return async function ensureCwdChat() {
    if (getCurrentChatId() || getPendingChatId()) return true;
    if (!providerSupports(providerSelect.value, "working_directory")) {
      showNotice(window.bureauI18n.t(
        "directory.unsupported", { provider: providerDisplayName(providerSelect.value) },
      ));
      return false;
    }
    return createNewChat(
      providerSelect.value,
      permissionModeSelects[0]?.value || getLastPermissionMode(),
    );
  };
}

export function createDirectoryPicker({ window, document, fetch, readApiResponse, showNotice, providerSupports, providerDisplayName, providerSelect, getCurrentChatId, getPendingChatId, getCurrentChatProvider, getPendingChatProvider, directoryPicker, directoryPickerSelect, directoryPickerCancel, directoryPickerStatus, directoryPickerCurrent, directoryPickerRoots, directoryPickerParent, directoryPickerList, copyChat, jsonRequest, chatCwdNames, directoryName, setInBureauDirectory, renderChatUsage, refreshInspector, startChatInDirectory }) {
  async function loadDirectoryPicker(path = null) {
    const chatId = directoryPicker.dataset.chatId;
    const action = directoryPicker.dataset.action;
    if (!chatId) {
      directoryPickerStatus.textContent =
        window.bureauI18n.t("directory.select_chat_first");
      directoryPickerList.replaceChildren();
      directoryPickerRoots.replaceChildren();
      directoryPickerParent.disabled = true;
      directoryPickerSelect.disabled = true;
      return;
    }

    directoryPickerStatus.textContent =
      window.bureauI18n.t("directory.loading");
    directoryPickerSelect.disabled = true;
    if (action === "copy") directoryPickerCurrent.contentEditable = "false";
    const params = new URLSearchParams();
    params.set("chat_id", chatId);
    if (path) params.set("path", path);
    try {
      const response = await fetch(`/api/directories?${params}`, { cache: "no-store" });
      if (response.status === 401) {
        window.location.href = "/login.html";
        return;
      }
      const data = await readApiResponse(response);
      if (!response.ok) {
        throw new Error(data.error || window.bureauI18n.t(
          "error.http", { status: response.status },
        ));
      }

      directoryPicker.dataset.currentPath = data.current;
      directoryPickerCurrent.textContent = data.current;
      if (action === "cwd" && data.can_change === false) {
        directoryPicker.dataset.action = "new-chat";
        directoryPickerSelect.textContent = window.bureauI18n.t("directory.new_chat_select");
      }
      directoryPickerParent.disabled = !data.parent;
      directoryPickerParent.onclick = () => loadDirectoryPicker(data.parent);
      directoryPickerSelect.disabled = false;
      directoryPickerList.replaceChildren();
      directoryPickerRoots.replaceChildren();
      for (const root of data.roots) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = root.label;
        button.title = root.path;
        button.addEventListener("click", () => loadDirectoryPicker(root.path));
        directoryPickerRoots.append(button);
      }
      for (const directory of data.directories) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "directory-picker-folder";
        button.textContent = `📁 ${directory.name}`;
        button.title = directory.path;
        button.addEventListener("click", () => loadDirectoryPicker(directory.path));
        directoryPickerList.append(button);
      }
      directoryPickerStatus.textContent = data.directories.length
        ? window.bureauI18n.t(
          "directory.subfolders", { count: data.directories.length },
        )
        : window.bureauI18n.t("directory.no_subfolders");
    } catch (error) {
      directoryPickerList.replaceChildren();
      directoryPickerStatus.textContent = error.message;
    } finally {
      if (action === "copy" && directoryPicker.dataset.action === "copy") {
        directoryPickerCurrent.contentEditable = "plaintext-only";
      }
    }
  }

  async function openDirectoryPicker(action = "cwd") {
    directoryPickerCurrent.contentEditable = action === "copy" ? "plaintext-only" : "false";
    if (action === "copy") {
      directoryPickerCurrent.setAttribute("role", "textbox");
      directoryPickerCurrent.setAttribute("aria-label", window.bureauI18n.t(
        "directory.copy.destination",
      ));
      directoryPickerCurrent.title = window.bureauI18n.t("directory.edit_path");
    } else {
      directoryPickerCurrent.removeAttribute("role");
      directoryPickerCurrent.removeAttribute("aria-label");
      directoryPickerCurrent.removeAttribute("title");
    }
    const provider = getCurrentChatId()
      ? getCurrentChatProvider()
      : getPendingChatId() ? getPendingChatProvider() : providerSelect.value;
    if (!getCurrentChatId() && !getPendingChatId()) {
      showNotice(window.bureauI18n.t("directory.select_chat_first"));
      return;
    }
    if (!providerSupports(provider, "working_directory")) {
      showNotice(window.bureauI18n.t(
        "directory.unsupported", { provider: providerDisplayName(provider) },
      ));
      return;
    }
    directoryPicker.dataset.chatId = getCurrentChatId() || getPendingChatId();
    directoryPicker.dataset.action = action;
    delete directoryPicker.dataset.currentPath;
    directoryPickerCurrent.textContent = "";
    document.getElementById("directoryPickerTitle").textContent =
      window.bureauI18n.t(action === "copy" ? "directory.copy_title" : "directory.title");
    directoryPickerSelect.textContent = window.bureauI18n.t(
      action === "copy" ? "directory.copy_select" : "directory.select",
    );
    directoryPicker.showModal();
    await loadDirectoryPicker();
  }

  directoryPickerCurrent.addEventListener("input", () => {
    if (directoryPicker.dataset.action === "copy") {
      directoryPickerSelect.disabled = !directoryPickerCurrent.textContent.trim();
    }
  });

  directoryPickerCurrent.addEventListener("keydown", (event) => {
    if (directoryPicker.dataset.action === "copy" && event.key === "Enter") {
      event.preventDefault();
      if (!directoryPickerSelect.disabled) directoryPickerSelect.click();
    }
  });

  directoryPickerSelect.addEventListener("click", async () => {
    const chatId = directoryPicker.dataset.chatId;
    const directory = directoryPicker.dataset.action === "copy"
      ? directoryPickerCurrent.textContent.trim() : directoryPicker.dataset.currentPath;
    if (!chatId || !directory) return;
    directoryPickerSelect.disabled = true;
    if (directoryPicker.dataset.action === "copy") directoryPickerCurrent.contentEditable = "false";
    try {
      if (directoryPicker.dataset.action === "copy") {
        await copyChat(chatId, directory);
        directoryPicker.close();
        return;
      }
      if (directoryPicker.dataset.action === "new-chat") {
        // Errors are shown in the chat, which the dialog would cover.
        directoryPicker.close();
        await startChatInDirectory(directory);
        return;
      }
      const result = await jsonRequest("/api/command", "POST", {
        command: `/cwd ${directory}`,
        chat_id: chatId,
      });
      directoryPicker.close();
      chatCwdNames.set(chatId, directoryName(result.cwd));
      setInBureauDirectory(chatId, result.in_bureau);
      renderChatUsage();
      refreshInspector();
      showNotice(window.bureauI18n.t("directory.projectSet", {
        cwd: result.cwd,
      }));
    } catch (error) {
      directoryPickerStatus.textContent = error.message;
    } finally {
      if (directoryPicker.dataset.action === "copy") directoryPickerCurrent.contentEditable = "plaintext-only";
      directoryPickerSelect.disabled = false;
    }
  });

  directoryPickerCancel.addEventListener("click", () => directoryPicker.close());
  return { loadDirectoryPicker, openDirectoryPicker };
}
