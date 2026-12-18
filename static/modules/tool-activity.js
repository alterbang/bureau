export function createJobActivityElement(document = globalThis.document) {
  const activity = document.createElement("details");
  activity.className = "activity-log";
  activity.hidden = true;
  const summary = document.createElement("summary");
  const content = document.createElement("div");
  content.className = "activity-content";
  activity.append(summary, content);
  return activity;
}

export function toolActivityName(event) {
  const data = event?.data || {};
  const name = data.toolName || data.tool_name || data.name || data.tool || data.command || "tool";
  const displayName = name === "web_fetch" ? "web fetch" : String(name);
  const args = data.arguments || {};
  const detail = [
    args.description, data.description, data.toolTitle,
    args.path, args.file_path, args.command, args.pattern, args.url, args.query,
  ].find((value) => typeof value === "string" && value.trim());
  if (!detail) return `${displayName}:`;
  return `${displayName}: ${detail.replace(/\s+/g, " ").trim()}`;
}

export function showActivityName(container, name, document = globalThis.document) {
  const activity = document.createElement("div");
  activity.className = "tool-activity";
  activity.textContent = name;
  container.append(activity);
}

export function showActivity(container, event, document = globalThis.document) {
  showActivityName(container, toolActivityName(event), document);
}
