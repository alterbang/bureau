export function createScheduledTasks({
  document, window, Option, view, button, jsonRequest, showView, closeView, openChat,
  getProviders, getKnownDirectories, getDefaults, confirm,
}) {
  const byId = (id) => document.getElementById(id);
  const t = (key, parameters) => window.bureauI18n.t(key, parameters);
  const list = byId("scheduleList");
  const status = byId("scheduleStatus");
  const form = byId("scheduleForm");
  const createButton = byId("scheduleCreateBtn");
  const fields = Object.fromEntries(
    ["Name", "Prompt", "Provider", "Model", "Mode", "Directory", "Kind", "Time", "Minute", "Weekday"]
      .map((name) => [name.toLowerCase(), byId(`schedule${name}`)]),
  );
  let tasks = [];
  let editing = null;
  let modelRequest = 0;

  const formatTime = (seconds) => new Date(seconds * 1000).toLocaleString(window.bureauI18n.language, {
    weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
  });
  // 5 January 1970 was a Monday, the first weekday for the server.
  const weekdayName = (day) => new Date(Date.UTC(1970, 0, 5 + day)).toLocaleDateString(
    window.bureauI18n.language, { weekday: "long", timeZone: "UTC" },
  );

  function describe({ kind, time, weekday }) {
    return {
      hourly: () => t("schedule.every.hour", { minute: time.slice(3) }),
      daily: () => t("schedule.every.day", { time }),
      weekdays: () => t("schedule.every.weekday", { time }),
      weekly: () => t("schedule.every.week", { day: weekdayName(weekday), time }),
    }[kind]();
  }

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  async function act(control, operation) {
    control.disabled = true;
    status.textContent = "";
    try {
      await operation();
    } catch (error) {
      status.textContent = error.message;
    } finally {
      control.disabled = false;
    }
  }

  function actionButton(label, operation) {
    const control = element("button", "", label);
    control.type = "button";
    control.addEventListener("click", () => act(control, operation));
    return control;
  }

  function runRow(run) {
    const row = element("li");
    const outcome = {
      running: "schedule.run.running", done: "schedule.run.done", error: "schedule.run.error",
      cancelled: "schedule.run.cancelled", started: "schedule.run.started",
      failed: "schedule.run.failed", skipped: "schedule.run.skipped",
    }[run.status];
    const text = [formatTime(run.started_at), t(outcome || "schedule.run.started")].join(" · ");
    if (run.chat_id) {
      const link = element("button", "schedule-run", text);
      link.type = "button";
      link.addEventListener("click", () => openChat(run.chat_id));
      row.append(link);
    } else {
      row.append(element("span", "", text));
    }
    if (run.error) row.append(element("small", "", run.error));
    return row;
  }

  function taskCard(task) {
    const card = element("section", "settings-card");
    card.append(element("h3", "", task.name));
    const provider = getProviders().find((item) => item.id === task.provider);
    card.append(element("p", "", [
      describe(task.schedule), provider?.label || task.provider,
      provider?.mode_labels?.[task.mode] || task.mode, task.directory,
    ].filter(Boolean).join(" · ")));
    card.append(element("p", "", task.enabled
      ? t("schedule.next", { time: formatTime(task.next_run_at) }) : t("schedule.paused")));
    const actions = element("div", "schedule-actions");
    actions.append(
      actionButton(t("schedule.runNow"), async () => {
        try {
          await jsonRequest(`/api/scheduled-tasks/${task.id}/run`, "POST", {});
        } finally {
          await load();
        }
      }),
      actionButton(t(task.enabled ? "schedule.pause" : "schedule.resume"), async () => {
        await jsonRequest(`/api/scheduled-tasks/${task.id}/enabled`, "PUT", { enabled: !task.enabled });
        await load();
      }),
      actionButton(t("schedule.edit"), async () => openForm(task)),
      actionButton(t("schedule.delete"), async () => {
        if (!await confirm({
          message: t("schedule.confirmDelete", { name: task.name }),
          confirmLabel: t("schedule.delete"),
        })) return;
        await jsonRequest(`/api/scheduled-tasks/${task.id}`, "DELETE");
        if (editing === task.id) closeForm();
        await load();
      }),
    );
    card.append(actions);
    if (task.runs.length) {
      const history = element("details");
      history.open = true;
      const runs = element("ul", "schedule-runs");
      runs.append(...task.runs.map(runRow));
      history.append(element("summary", "", t("schedule.history")), runs);
      card.append(history);
    }
    return card;
  }

  async function load() {
    tasks = (await jsonRequest("/api/scheduled-tasks", "GET")).tasks;
    list.replaceChildren(...tasks.map(taskCard));
    if (!tasks.length) list.append(element("p", "schedule-empty", t("schedule.empty")));
  }

  function syncSchedule() {
    fields.weekday.parentElement.hidden = fields.kind.value !== "weekly";
    fields.time.parentElement.hidden = fields.kind.value === "hourly";
    fields.minute.parentElement.hidden = fields.kind.value !== "hourly";
  }

  async function syncProvider(model = "auto", mode = null) {
    const provider = getProviders().find((item) => item.id === fields.provider.value);
    if (!provider) return;
    fields.mode.replaceChildren(...provider.modes.map((id) => new Option(
      provider.mode_labels?.[id] || id.charAt(0).toUpperCase() + id.slice(1), id,
    )));
    const wanted = mode || "agent";
    fields.mode.value = provider.modes.includes(wanted) ? wanted : provider.modes[0];
    const usesDirectory = provider.capabilities.includes("working_directory");
    fields.directory.parentElement.hidden = !usesDirectory;
    fields.directory.required = usesDirectory;
    const request = ++modelRequest;
    fields.model.replaceChildren(new Option(model === "auto" ? "Auto" : model, model));
    fields.model.parentElement.hidden = !provider.capabilities.includes("model_catalog");
    if (fields.model.parentElement.hidden) return;
    try {
      const data = await jsonRequest("/api/command", "POST", { command: "/model", provider: provider.id });
      if (request !== modelRequest) return;
      const models = data.models.includes(model) ? data.models : [...data.models, model];
      fields.model.replaceChildren(...models.map((id) => new Option(
        id === "auto" ? provider.auto_model_label || "Auto" : data.model_options?.[id]?.label || id, id,
      )));
      fields.model.value = model;
    } catch (error) {
      if (request === modelRequest) status.textContent = error.message;
    }
  }

  function openForm(task = null) {
    editing = task?.id || null;
    status.textContent = "";
    fields.provider.replaceChildren(...getProviders().map((item) => new Option(item.label, item.id)));
    byId("scheduleDirectories").replaceChildren(
      ...getKnownDirectories().map((directory) => new Option(directory, directory)),
    );
    const defaults = getDefaults();
    fields.name.value = task?.name || "";
    fields.prompt.value = task?.prompt || "";
    fields.provider.value = task?.provider || defaults.provider;
    fields.directory.value = task?.directory || defaults.directory || "";
    fields.kind.value = task?.schedule.kind || "daily";
    fields.time.value = task?.schedule.time || "09:00";
    fields.minute.value = String(Number((task?.schedule.time || "09:00").slice(3)));
    fields.weekday.value = String(task?.schedule.weekday ?? 0);
    syncSchedule();
    void syncProvider(task?.model, task?.mode);
    form.hidden = false;
    createButton.hidden = true;
    fields.name.focus();
  }

  function closeForm() {
    editing = null;
    form.hidden = true;
    createButton.hidden = false;
  }

  async function open() {
    showView();
    closeForm();
    await act(button, load);
  }

  fields.weekday.replaceChildren(...[...Array(7).keys()].map(
    (day) => new Option(weekdayName(day), String(day)),
  ));
  fields.kind.addEventListener("change", syncSchedule);
  fields.provider.addEventListener("change", () => void syncProvider());
  createButton.addEventListener("click", () => openForm());
  byId("scheduleCancel").addEventListener("click", closeForm);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void act(byId("scheduleSave"), async () => {
      const kind = fields.kind.value;
      await jsonRequest(
        `/api/scheduled-tasks${editing ? `/${editing}` : ""}`, editing ? "PUT" : "POST", {
          name: fields.name.value, prompt: fields.prompt.value, provider: fields.provider.value,
          model: fields.model.value, mode: fields.mode.value, directory: fields.directory.value,
          schedule: {
            kind, time: kind === "hourly"
              ? `00:${fields.minute.value.padStart(2, "0")}` : fields.time.value,
            ...(kind === "weekly" ? { weekday: Number(fields.weekday.value) } : {}),
          },
        },
      );
      closeForm();
      await load();
    });
  });
  button.addEventListener("click", () => {
    if (view.hidden) void open();
    else closeView();
  });
}
