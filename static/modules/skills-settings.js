export function createSkillsSettings({ document, window, skillsList, fetch, readApiResponse, jsonRequest, showNotice }) {
  function shortSkillDescription(description) {
    const text = typeof description === "string" ? description.trim() : "";
    if (text.length <= 110) return text;
    const sentenceEnd = text.indexOf(". ");
    if (sentenceEnd > 0 && sentenceEnd < 110) return text.slice(0, sentenceEnd + 1);
    return `${text.slice(0, 107).trimEnd()}…`;
  }

  async function updateSkillState(kind, entry, checkbox) {
    const requestedState = checkbox.checked;
    checkbox.disabled = true;
    try {
      const result = await jsonRequest("/api/skills/state", "PUT", {
        kind,
        name: entry.name,
        enabled: requestedState,
      });
      checkbox.checked = result.enabled;
      checkbox.setAttribute("aria-label", window.bureauI18n.t(
        checkbox.checked ? "skills.disable" : "skills.enable", { name: entry.name },
      ));
      showNotice(window.bureauI18n.t(
        result.enabled ? "skills.enabled" : "skills.disabled",
        { name: entry.name },
      ));
    } catch (err) {
      checkbox.checked = !requestedState;
      checkbox.setAttribute("aria-label", window.bureauI18n.t(
        checkbox.checked ? "skills.disable" : "skills.enable", { name: entry.name },
      ));
      showNotice(err.message);
    } finally {
      checkbox.disabled = false;
    }
  }

  function createSkillRow(kind, entry) {
    const row = document.createElement("div");
    row.className = "skill-toggle";

    const label = document.createElement("label");
    label.className = "skill-label";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = entry.enabled !== false;
    checkbox.setAttribute("aria-label", window.bureauI18n.t(
      checkbox.checked ? "skills.disable" : "skills.enable", { name: entry.name },
    ));
    checkbox.addEventListener("change", () => updateSkillState(kind, entry, checkbox));

    const details = document.createElement("span");
    details.className = "skill-details";
    const name = document.createElement("strong");
    name.textContent = entry.name;
    details.append(name);
    const description = shortSkillDescription(entry.description);
    if (description) {
      const summary = document.createElement("small");
      summary.textContent = description;
      details.append(summary);
    }
    label.append(checkbox, details);
    row.append(label);
    if (kind === "skills" && entry.removable) {
      const removeButton = document.createElement("button");
      removeButton.type = "button";
      removeButton.className = "skill-remove";
      removeButton.setAttribute(
        "aria-label", window.bureauI18n.t("skills.delete", { name: entry.name }),
      );
      removeButton.title = window.bureauI18n.t("skills.deleteTitle");
      removeButton.textContent = "🗑";
      removeButton.addEventListener("click", async () => {
        if (!await window.bureauDialog.confirm({
          message: window.bureauI18n.t("dialog.skill.remove", { name: entry.name }),
          confirmLabel: window.bureauI18n.t("skills.deleteTitle"),
        })) {
          return;
        }
        removeButton.disabled = true;
        try {
          await jsonRequest("/api/skills/remove", "POST", { name: entry.name });
          await loadSkills();
          showNotice(window.bureauI18n.t("skills.removed", { name: entry.name }));
        } catch (err) {
          showNotice(err.message);
        } finally {
          removeButton.disabled = false;
        }
      });
      row.append(removeButton);
    }
    return row;
  }

  async function loadSkills() {
    try {
      const res = await fetch("/api/skills");
      if (res.status === 401) { window.location.href = "/login.html"; return; }
      const data = await readApiResponse(res);
      if (!res.ok) {
        throw new Error(data.error || window.bureauI18n.t("skills.unavailable"));
      }
      skillsList.replaceChildren();
      for (const [kind, title, entries] of [
        ["skills", window.bureauI18n.t("skills.group.skills"), data.skills || []],
        ["plugins", window.bureauI18n.t("skills.group.plugins"), data.plugins || []],
      ]) {
        if (!entries.length) continue;
        const group = document.createElement("section");
        group.className = "skill-group";
        const heading = document.createElement("h4");
        heading.textContent = title;
        group.append(heading);
        for (const entry of entries) {
          group.append(createSkillRow(kind, entry));
        }
        skillsList.append(group);
      }
      if (!skillsList.childElementCount) {
        skillsList.textContent = window.bureauI18n.t("skills.empty");
      }
    } catch (err) {
      skillsList.textContent = err.message;
    }
  }

  const skillAddForm = document.getElementById("skillAddForm");
  const skillSource = document.getElementById("skillSource");
  const skillAddButton = document.getElementById("skillAddButton");
  skillAddForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    skillAddButton.disabled = true;
    try {
      await jsonRequest("/api/skills/add", "POST", { source: skillSource.value.trim() });
      skillSource.value = "";
      await loadSkills();
      showNotice(window.bureauI18n.t("skills.added"));
    } catch (err) {
      showNotice(err.message);
    } finally {
      skillAddButton.disabled = false;
    }
  });
  return { loadSkills, shortSkillDescription };
}
