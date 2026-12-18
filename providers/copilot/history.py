"""Local metadata and translation of native Copilot history."""

import json
import re
from datetime import datetime, timezone

from bureau.core.timestamps import message_timestamp
from bureau.core.image_commands import image_command_display
from bureau.core.session import session_is_running
from process_support import process_exists
from .images import CopilotImages

from .models import valid_session_id


def read_session_metadata(path, *, logger):
    metadata = {}
    try:
        lines = (path / "workspace.yaml").read_text(encoding="utf-8").splitlines()
        index = 0
        while index < len(lines):
            line = lines[index]
            key, separator, value = line.partition(":")
            if separator:
                key, value = key.strip(), value.strip()
                if key == "name" and re.fullmatch(r"[|>][+-]?", value):
                    block = []
                    index += 1
                    while index < len(lines) and (
                        not lines[index].strip() or lines[index][0].isspace()
                    ):
                        block.append(lines[index])
                        index += 1
                    indentation = min(
                        (len(item) - len(item.lstrip()) for item in block if item.strip()),
                        default=0,
                    )
                    block = [item[indentation:] if item.strip() else "" for item in block]
                    value = " ".join(part.strip() for part in block if part.strip()) \
                        if value.startswith(">") else "\n".join(block).strip()
                    metadata[key] = value
                    continue
                if key in {"name", "cwd"} and value.startswith('"'):
                    try:
                        value = json.loads(value)
                    except json.JSONDecodeError as exc:
                        logger.warning(
                            "Metadato sessione %s non decodificabile %s: %s", key, path, exc,
                        )
                metadata[key] = value
            index += 1
    except (OSError, UnicodeDecodeError):
        return metadata
    return metadata


def normalized_event_timestamp(value):
    if isinstance(value, datetime):
        timestamp = value
    elif isinstance(value, str):
        timestamp = message_timestamp(value)
        if timestamp is None:
            return value
    else:
        return ""
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc).isoformat(
        timespec="milliseconds"
    ).replace("+00:00", "Z")


def session_display_name(name):
    return name.removeprefix("webchat:").strip()


def assistant_reasoning_text(data):
    if isinstance(data, dict):
        content = data.get("reasoningText", data.get("reasoning_text"))
    else:
        content = getattr(data, "reasoning_text", None)
    return content if isinstance(content, str) and content.strip() else None


def tool_activity_label(data, translate):
    name = data.get("toolName")
    if not isinstance(name, str) or not name.strip():
        return None
    display_name = "web fetch" if name == "web_fetch" else name
    arguments = data.get("arguments")
    details = [
        arguments.get("question") if name == "ask_user" and isinstance(arguments, dict) else None,
        arguments.get("description") if isinstance(arguments, dict) else None,
        data.get("description"), data.get("toolTitle"),
    ]
    if isinstance(arguments, dict):
        details.extend(arguments.get(key) for key in (
            "path", "file_path", "command", "pattern", "url", "query",
        ))
    detail = next(
        (value for value in details if isinstance(value, str) and value.strip()),
        None,
    )
    label = display_name
    if detail:
        prefix = translate("provider.copilot.history.question") if name == "ask_user" else label
        label = f"{prefix}: {' '.join(detail.split())[:180]}"
    return label


class ActiveToolActivities:
    def __init__(self, translate):
        self.active = {}
        self.translate = translate

    def observe(self, kind, data):
        if kind == "tool.execution_start":
            tool_id = data.get("toolCallId")
            label = tool_activity_label(data, self.translate)
            if isinstance(tool_id, str) and label:
                self.active[tool_id] = label
        elif kind == "tool.execution_complete":
            tool_id = data.get("toolCallId")
            if isinstance(tool_id, str):
                self.active.pop(tool_id, None)

    def labels(self):
        return list(self.active.values())


def session_timeline_status(kind, data, active_tools=(), *, translate):
    def field(name):
        return data.get(name) if isinstance(data, dict) else getattr(data, name, None)

    if kind == "session.task_complete":
        content = field("summary")
        success = field("success")
        title = translate(
            "provider.copilot.history.taskComplete" if success is True
            else "provider.copilot.history.taskIncomplete" if success is False
            else "provider.copilot.history.taskStatus"
        )
    elif kind == "session.info":
        content, title = field("message"), translate("provider.copilot.history.info")
    elif kind == "session.warning":
        content, title = field("message"), translate("provider.copilot.history.warning")
    elif kind == "session.error":
        content, title = field("message"), translate("provider.copilot.history.error")
    elif kind == "abort":
        reason = field("reason")
        reason = reason.strip() if isinstance(reason, str) and reason.strip() else None
        if reason == "user_initiated":
            content = translate("provider.copilot.history.abortUser")
        elif reason == "remote_command":
            content = translate("provider.copilot.history.abortRemote")
        elif reason == "user_abort":
            content = translate("provider.copilot.history.abortMcp")
        elif reason == "autopilot_credit_limit":
            content = translate("provider.copilot.history.abortCreditLimit")
        elif reason:
            content = translate("provider.copilot.history.abortReason", {"reason": reason})
        else:
            content = translate("provider.copilot.history.abortNoReason")
        if active_tools:
            details = "; ".join(active_tools[:3])
            if len(active_tools) > 3:
                details = translate(
                    "provider.copilot.history.moreActivities",
                    {"details": details, "count": len(active_tools) - 3},
                )
            content = translate(
                "provider.copilot.history.abortActivities",
                {"content": content, "details": details},
            )
        return {
            "role": "status", "status_title": translate("provider.copilot.history.interrupted"),
            "status_level": "error", "status_kind": "abort",
            "abort_reason": reason, "content": content,
        }
    elif kind == "assistant.fusion_phase_failed" and field("status") == "cancelled":
        reason = field("reason")
        content = translate("provider.copilot.history.fusionCancelled")
        if isinstance(reason, str) and reason and reason != "cancelled":
            content = translate("provider.copilot.history.fusionReason",
                                {"content": content, "reason": reason})
        detail = field("errorMessage")
        if isinstance(detail, str) and detail.strip():
            content = translate("provider.copilot.history.fusionDetail",
                                {"content": content, "detail": detail.strip()})
        return {
            "role": "status", "status_title": translate("provider.copilot.history.fusionTitle"),
            "status_level": "error", "content": content,
        }
    else:
        return None
    if not isinstance(content, str) or not content.strip():
        return None
    return {
        "role": "status",
        "status_title": title,
        "content": content.strip(),
    }


class NativeUserInteractions:
    def __init__(self, translate):
        self.pending = {}
        self.translate = translate

    def observe(self, kind, data, timestamp):
        if kind == "tool.execution_start" and data.get("toolName") == "ask_user":
            tool_id = data.get("toolCallId")
            arguments = data.get("arguments")
            question = arguments.get("question") if isinstance(arguments, dict) else None
            if isinstance(tool_id, str) and isinstance(question, str) and question.strip():
                self.pending[tool_id] = question.strip()
                return [{
                    "role": "status", "status_title": self.translate("provider.copilot.history.askedUser"),
                    "status_level": "question", "content": question.strip(),
                    "model": None, "ts": timestamp, "event_id": None,
                }]
        elif kind == "tool.execution_complete":
            tool_id = data.get("toolCallId")
            if not isinstance(tool_id, str) or self.pending.pop(tool_id, None) is None:
                return []
            result = data.get("result")
            content = result.get("content") if isinstance(result, dict) else None
            error = data.get("error")
            failed = data.get("success") is False
            if failed and isinstance(error, dict):
                content = error.get("message") or content
            if isinstance(content, str) and content.strip():
                content = content.removeprefix("User responded: ").strip()
                failed = failed or content == "The user was unable to respond due to an error"
                if content:
                    return [{
                        "role": "status",
                        "status_title": self.translate(
                            "provider.copilot.history.responseError" if failed
                            else "provider.copilot.history.response"
                        ),
                        "status_level": "error" if failed else "response",
                        "content": content, "model": None,
                        "ts": timestamp, "event_id": None,
                    }]
        elif kind == "abort":
            questions = list(self.pending.values())
            self.pending.clear()
            if data.get("reason") == "user_initiated":
                return [{
                    "role": "status", "status_title": self.translate("provider.copilot.history.operationAborted"),
                    "status_level": "error", "content": question,
                    "model": None, "ts": timestamp, "event_id": None,
                } for question in questions]
        return []


def session_tool_activity(data, timestamp, *, logger):
    name = data.get("toolName")
    if name == "ask_user":
        return None
    if not isinstance(name, str) or not name.strip():
        logger.warning("Attività tool nativa senza nome valido")
        return None
    arguments = data.get("arguments")
    preview = {
        key: value for key, value in arguments.items()
        if key in {"description", "path", "file_path", "command", "pattern", "url", "query"}
        and isinstance(value, str)
    } if isinstance(arguments, dict) else {}
    activity = {"toolName": name, "arguments": preview}
    for key in ("toolTitle", "description"):
        if isinstance(data.get(key), str):
            activity[key] = data[key]
    return {
        "role": "tool", "content": name, "data": activity,
        "model": None, "ts": timestamp, "event_id": None,
    }


def read_native_chat(session_id, include_messages=True, *, session_state, logger, attach_message_usage,
                     translate, generated_images):
    if not valid_session_id(session_id):
        return None
    session_dir = session_state / session_id
    if session_dir.resolve().parent != session_state.resolve():
        return None
    events_path = session_dir / "events.jsonl"
    if not events_path.is_file():
        return None

    metadata = read_session_metadata(session_dir, logger=logger)
    name = metadata.get("name", "")

    messages = []
    fetch_images = CopilotImages(session_id, session_state, generated_images)
    interactions = NativeUserInteractions(translate)
    active_tools = ActiveToolActivities(translate)
    turn_thoughts = set()
    first_user = None
    first_model = None
    last_message_at = None
    try:
        with events_path.open(encoding="utf-8") as events_file:
            for line in events_file:
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    logger.warning("Evento sessione non valido: %s", events_path)
                    continue
                if not isinstance(event, dict):
                    continue
                if event.get("agentId"):
                    continue
                event_data = event.get("data")
                if not isinstance(event_data, dict):
                    continue
                kind = event.get("type")
                event_timestamp = event.get("timestamp") or ""
                timestamp = normalized_event_timestamp(event_timestamp)
                if kind in {"tool.execution_start", "tool.execution_complete"}:
                    active_tools.observe(kind, event_data)
                if include_messages and kind in {
                    "user.message", "tool.execution_start", "tool.execution_complete",
                }:
                    image = fetch_images.observe(kind, event_data, timestamp)
                    if image:
                        messages.append(image)
                if include_messages:
                    interaction_statuses = interactions.observe(kind, event_data, timestamp)
                    messages.extend(interaction_statuses)
                    if interaction_statuses and event_timestamp:
                        last_message_at = event_timestamp
                if kind == "tool.execution_start":
                    if include_messages:
                        activity = session_tool_activity(
                            event_data, timestamp, logger=logger,
                        )
                        if activity:
                            messages.append(activity)
                    continue
                if kind == "user.message":
                    turn_thoughts.clear()
                status = session_timeline_status(
                    kind, event_data,
                    active_tools.labels() if kind == "abort" else (),
                    translate=translate,
                )
                role = (
                    "user" if event.get("type") == "user.message"
                    else "bot" if event.get("type") == "assistant.message"
                    else "thought" if event.get("type") == "assistant.reasoning"
                    else "status" if status else None
                )
                content = status["content"] if status else event_data.get("content")
                if role == "bot" and include_messages:
                    content = fetch_images.reply(content)
                    reasoning = assistant_reasoning_text(event_data)
                    if reasoning and reasoning not in turn_thoughts:
                        messages.append({
                            "role": "thought", "content": reasoning,
                            "model": None, "ts": timestamp,
                            "event_id": None,
                        })
                        turn_thoughts.add(reasoning)
                if not role or not isinstance(content, str) or not content.strip():
                    continue
                if role == "user":
                    content = image_command_display(
                        content.removesuffix(legacy_image_response_suffix(session_id, session_state)),
                    )
                if role == "thought":
                    if content in turn_thoughts:
                        continue
                    turn_thoughts.add(content)
                event_id = event.get("id")
                model = event_data.get("model") if role == "bot" else None
                if event_timestamp:
                    last_message_at = event_timestamp
                if role == "user" and first_user is None:
                    first_user = {
                        "content": content,
                        "ts": event_timestamp,
                    }
                if role == "bot" and first_model is None and isinstance(model, str):
                    first_model = model
                if include_messages:
                    message = {
                        "role": role,
                        "content": content,
                        "model": model,
                        "ts": timestamp,
                        "event_id": (
                            event_id if role == "user" and isinstance(event_id, str)
                            else None
                        ),
                    }
                    if status:
                        message.update({key: value for key, value in status.items()
                                        if key not in {"role", "content"}})
                    if role == "user" and isinstance(event_data.get("messageId"), str):
                        message["message_id"] = event_data["messageId"]
                    messages.append(message)
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("Sessione non leggibile %s: %s", events_path, exc)
        return None

    if first_user is None:
        return None
    if include_messages:
        attach_message_usage(session_id, messages)
    try:
        modified_at = datetime.fromtimestamp(
            events_path.stat().st_mtime, timezone.utc
        ).isoformat()
    except OSError as exc:
        logger.warning("Impossibile leggere i metadati sessione %s: %s", events_path, exc)
        return None
    created_at = metadata.get("created_at") or first_user["ts"] or modified_at
    display_name = re.sub(r"\s+", " ", session_display_name(name)).strip()
    if not display_name or display_name == session_id:
        display_name = re.sub(r"\s+", " ", first_user["content"]).strip()[:60]
    return {
        "id": session_id,
        "title": display_name[:120],
        "created_at": created_at,
        "last_message_at": last_message_at or created_at,
        "messages": messages,
        "first_model": first_model,
        "cwd": metadata.get("cwd"),
    }


def sdk_history_messages(session_id, events, *, session_state, logger, attach_message_usage,
                         translate, generated_images):
    messages = []
    fetch_images = CopilotImages(session_id, session_state, generated_images)
    interactions = NativeUserInteractions(translate)
    active_tools = ActiveToolActivities(translate)
    turn_thoughts = set()
    for event in events:
        if event.agent_id:
            continue
        kind = event.type.value
        timestamp = normalized_event_timestamp(event.timestamp)
        if kind == "user.message":
            turn_thoughts.clear()
        data = event.data
        if kind in {"tool.execution_start", "tool.execution_complete"}:
            active_tools.observe(kind, data.to_dict())
        if kind in {"tool.execution_start", "tool.execution_complete", "abort"}:
            messages.extend(interactions.observe(kind, data.to_dict(), timestamp))
        if kind in {"user.message", "tool.execution_start", "tool.execution_complete"}:
            image = fetch_images.observe(
                kind, data.to_dict(), timestamp,
            )
            if image:
                messages.append(image)
        if kind == "tool.execution_start":
            activity = session_tool_activity(
                data.to_dict(), timestamp, logger=logger,
            )
            if activity:
                messages.append(activity)
            continue
        status = session_timeline_status(
            kind, data.to_dict(),
            active_tools.labels() if kind == "abort" else (),
            translate=translate,
        ) if kind in {
            "session.task_complete", "session.info", "session.warning", "session.error",
            "abort", "assistant.fusion_phase_failed",
        } else None
        role = (
            "user" if kind == "user.message"
            else "bot" if kind == "assistant.message"
            else "thought" if kind == "assistant.reasoning"
            else "status" if status else None
        )
        content = (
            status["content"] if status
            else getattr(data, "content", None)
        )
        if role == "bot":
            content = fetch_images.reply(content)
            reasoning = assistant_reasoning_text(data)
            if reasoning and reasoning not in turn_thoughts:
                messages.append({
                    "role": "thought", "content": reasoning,
                    "model": None, "ts": timestamp,
                    "event_id": None,
                })
                turn_thoughts.add(reasoning)
        if role is None or not isinstance(content, str) or not content.strip():
            continue
        if role == "user":
            content = image_command_display(
                content.removesuffix(legacy_image_response_suffix(session_id, session_state)),
            )
        if role == "thought":
            if content in turn_thoughts:
                continue
            turn_thoughts.add(content)
        message = {
            "role": role,
            "content": content,
            "model": getattr(data, "model", None) if role == "bot" else None,
            "ts": timestamp,
            "event_id": str(event.id) if role == "user" else None,
        }
        if status:
            message.update({key: value for key, value in status.items()
                            if key not in {"role", "content"}})
        if role == "user":
            message_id = getattr(data, "message_id", None)
            if isinstance(message_id, str):
                message["message_id"] = message_id
        messages.append(message)
    attach_message_usage(session_id, messages)
    return messages


def session_yaml_string(value):
    # Il parser YAML Copilot non accetta le coppie surrogate emesse da JSON ASCII.
    return re.sub(
        r"[\x7f-\x9f\u2028\u2029]",
        lambda match: f"\\u{ord(match[0]):04x}",
        json.dumps(value, ensure_ascii=False),
    )


def write_session_name(session_id, title, user_named=False, *, session_state):
    if not valid_session_id(session_id):
        return
    path = session_state / session_id / "workspace.yaml"
    if not path.is_file():
        return
    lines = path.read_text(encoding="utf-8").splitlines()
    name_line = f"name: {session_yaml_string(title)}"
    name_written = False
    for index, line in enumerate(lines):
        if line.startswith("name:"):
            end = index + 1
            # Also remove continuation lines from a previous multiline YAML name.
            while end < len(lines) and (
                not lines[end].strip() or lines[end][0].isspace()
            ):
                end += 1
            lines[index:end] = [name_line]
            name_written = True
            break
    if not name_written:
        lines.insert(0, name_line)
    if user_named:
        for index, line in enumerate(lines):
            if line.startswith("user_named:"):
                lines[index] = "user_named: true"
                break
        else:
            lines.append("user_named: true")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def legacy_image_response_suffix(chat_id, session_state):
    """Recognize the legacy reminder on read only, without sending it to Copilot."""
    image_dir = session_state / chat_id / "files"
    return (
        "\n\n[Interfaccia Bureau: puoi mostrare immagini con "
        "![descrizione](https://...). Per immagini locali create su richiesta, "
        f"salvale in {image_dir}/ (crea la directory se necessario) e usa "
        f"![descrizione](/api/chats/{chat_id}/images/nome-file.png). "
        "Formati locali supportati: PNG, JPEG, GIF, WebP, AVIF; non SVG. "
        "Codifica spazi e caratteri speciali nel percorso URL. "
        "Non usare percorsi locali o file:// nei messaggi. "
        "Non creare immagini se non richieste e rispetta i permessi disponibili.]"
    )
