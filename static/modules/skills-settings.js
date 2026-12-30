export function createSkillsSettings({ document, window, skillsList, fetch, readApiResponse, jsonRequest, showNotice, onSummary = () => {} }) {
  const filter = document.getElementById("skillsFilter");
  let rows = [];
  let noMatches = null;

  function summarize() {
    onSummary(window.bureauI18n.t("settings.skills.summary", {
      count: rows.filter(({ checkbox }) => checkbox.checked).length,
    }));
  }

  function applyFilter() {
    const query = filter.value.trim().toLowerCase();
    for (const { row, entry } of rows) {
      row.hidden = !`${entry.name} ${entry.description || ""}`.toLowerCase().includes(query);
    }
    for (const group of new Set(rows.map((item) => item.group))) {
      group.hidden = rows.every((item) => item.group !== group || item.row.hidden);
    }
    if (noMatches) noMatches.hidden = rows.some(({ row }) => !row.hidden);
  }
  filter.addEventListener("input", applyFilter);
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
      summarize();
    }
  }

  function createSkillRow(kind, entry) {
    const row = document.createElement("div");
    row.className = "skill-toggle";

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.className = "settings-switch";
    checkbox.setAttribute("role", "switch");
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
    row.append(details);
    if (kind === "skills" && entry.removable) {
      const removeButton = document.createElement("button");
      removeButton.type = "button";
      removeButton.className = "settings-icon-button";
      removeButton.setAttribute(
        "aria-label", window.bureauI18n.t("skills.delete", { name: entry.name }),
      );
      removeButton.title = window.bureauI18n.t("skills.deleteTitle");
      removeButton.innerHTML = '<svg class="settings-icon" viewBox="0 0 24 24" aria-hidden="true">'
        + '<path d="M4 7h16M9.5 7V4.5h5V7M6.5 7l.8 12.5h9.4L17.5 7M10.5 11v5M13.5 11v5"/></svg>';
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
    row.append(checkbox);
    return { row, checkbox, entry };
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
      rows = [];
      noMatches = null;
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
          const item = createSkillRow(kind, entry);
          rows.push({ ...item, group });
          group.append(item.row);
        }
        skillsList.append(group);
      }
      summarize();
      if (!skillsList.childElementCount) {
        skillsList.textContent = window.bureauI18n.t("skills.empty");
        return;
      }
      noMatches = document.createElement("p");
      noMatches.className = "settings-status";
      noMatches.setAttribute("role", "status");
      noMatches.textContent = window.bureauI18n.t("settings.search.empty");
      skillsList.append(noMatches);
      applyFilter();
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
