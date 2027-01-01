"""Reading Claude native sessions and transcripts."""

import json
import os
from datetime import datetime
from pathlib import Path

from bureau.services.shared_files import FILE_URL
from .models import (
    claude_command_output, claude_command_text, claude_iso_from_ms,
    claude_message_text, claude_session_title, claude_task_notification,
)
from .tools import SEND_FILE


def _tool_result_file(block, shared_files):
    """File sent with send_file; forks keep the link to the chat that sent it."""
    content = block.get("content")
    text = content if isinstance(content, str) else claude_message_text(content)
    try:
        result = json.loads(text)
    except ValueError:
        return None
    if not isinstance(result, dict) or not isinstance(result.get("sent"), str):
        return None
    url = result.get("url")
    match = FILE_URL.fullmatch(url) if isinstance(url, str) else None
    if not match:
        return None
    return shared_files.describe(*match.groups()) or {"name": result["sent"], "url": url}


def _file_message(file, timestamp):
    return {"role": "file", "content": file["name"], "file": file, "model": None,
            "ts": timestamp, "event_id": None}


def session_file(chat_id, projects_dir, valid_session):
    if not valid_session(chat_id) or not projects_dir.is_dir():
        return None
    for path in projects_dir.glob(f"*/{chat_id}.jsonl"):
        if path.is_file() and path.resolve().parent.parent == projects_dir.resolve():
            return path
    return None


def session_directory(info, session_file):
    """Return the session cwd even when it lies beyond the SDK head window.

    The SDK only searches the first 64 KiB of the transcript: an image attached
    to the first prompt pushes the first cwd past it.
    """
    if info.cwd:
        return str(info.cwd)
    path = session_file(info.session_id)
    if path is None:
        return None
    try:
        with path.open("rb") as transcript:
            for line in transcript:
                if b'"cwd"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                directory = entry.get("cwd") if isinstance(entry, dict) else None
                if isinstance(directory, str) and directory:
                    return directory
    except OSError:
        return None
    return None


def _lines_from_end(path, block_size=65536):
    """Yield the lines of a file from the last one, without loading it whole."""
    with path.open("rb") as file:
        position = file.seek(0, os.SEEK_END)
        pending = []
        while position:
            size = min(block_size, position)
            position -= size
            file.seek(position)
            first, *lines = file.read(size).split(b"\n")
            if lines:
                lines[-1] += b"".join(reversed(pending))
                yield from reversed(lines)
                pending = []
            pending.append(first)
        yield b"".join(reversed(pending))


def last_message_at(info, session_file):
    """Return when the last message was written.

    The CLI appends bookkeeping records whenever it resumes a session, even
    without a prompt, so the file time is only a fallback.
    """
    path = session_file(info.session_id)
    if path is not None:
        try:
            for line in _lines_from_end(path):
                if b'"timestamp"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                    if not isinstance(entry, dict) or entry.get("type") not in ("user", "assistant"):
                        continue
                    moment = datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00"))
                except (AttributeError, KeyError, ValueError):
                    continue
                if moment.tzinfo is not None:
                    return claude_iso_from_ms(moment.timestamp() * 1000)
        except OSError:
            pass
    return claude_iso_from_ms(info.last_modified)


def read_chat(chat_id, session_file, *, translate, logger, shared_files):
    """Project the native Claude transcript into Bureau history format."""
    from claude_agent_sdk import (
        get_session_info, get_session_messages, get_subagent_messages,
        list_subagents,
    )

    path = session_file(chat_id)
    if path is None:
        return None
    info = get_session_info(chat_id)
    if info is None:
        return None
    # SessionMessage does not expose timestamps: read them from transcript lines.
    # It also omits the output of local commands, stored as system entries.
    transcript_metadata = {}
    command_outputs = {}
    with path.open(encoding="utf-8") as transcript:
        for line in transcript:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(entry, dict):
                continue
            if isinstance(entry.get("uuid"), str):
                origin = entry.get("origin")
                transcript_metadata[entry["uuid"]] = {
                    "timestamp": entry.get("timestamp") or "",
                    "origin_kind": origin.get("kind") if isinstance(origin, dict) else None,
                }
                if entry.get("type") == "system" and entry.get("subtype") == "local_command":
                    output = claude_command_output(entry.get("content"))
                    if output:
                        command_outputs.setdefault(entry.get("parentUuid"), []).append({
                            "role": "bot", "content": output, "model": None,
                            "ts": entry.get("timestamp") or "", "event_id": entry["uuid"],
                        })
    session_messages = get_session_messages(chat_id)
    directory = session_directory(info, session_file)
    subagents_by_tool = {}
    try:
        for agent_id in list_subagents(chat_id, directory=directory):
            for item in get_subagent_messages(
                chat_id, agent_id, directory=directory,
            ):
                if item.type != "assistant" or not item.parent_tool_use_id:
                    continue
                payload = item.message if isinstance(item.message, dict) else {}
                text = claude_message_text(payload.get("content"))
                if text.strip():
                    subagents_by_tool.setdefault(item.parent_tool_use_id, []).append({
                        "role": "subagent", "agent_id": agent_id,
                        "parent_tool_use_id": item.parent_tool_use_id,
                        "content": text,
                    })
    except (OSError, RuntimeError, ValueError):
        logger.exception("Impossibile leggere i subagent Claude per %s", chat_id)
    messages = []
    file_calls = set()
    for item in session_messages:
        payload = item.message if isinstance(item.message, dict) else {}
        metadata = transcript_metadata.get(item.uuid, {})
        timestamp = metadata.get("timestamp", "")
        if item.type == "user":
            blocks = payload.get("content")
            for block in blocks if isinstance(blocks, list) else ():
                if isinstance(block, dict) and block.get("tool_use_id") in file_calls:
                    file = _tool_result_file(block, shared_files)
                    if file:
                        messages.append(_file_message(file, timestamp))
            text = claude_message_text(payload.get("content"))
            output = claude_command_output(text)
            if output is not None:
                if output:
                    messages.append({"role": "bot", "content": output, "model": None,
                                     "ts": timestamp, "event_id": item.uuid})
            elif text.strip():
                message = {"role": "user", "content": claude_command_text(text),
                           "model": None, "ts": timestamp, "event_id": item.uuid}
                if metadata.get("origin_kind") == "task-notification":
                    message.update(
                        role="status",
                        content=claude_task_notification(text, translate),
                        status_title=translate("provider.claude.history.taskNotification"),
                    )
                messages.append(message)
            messages.extend(command_outputs.get(item.uuid, ()))
            continue
        content = payload.get("content") if isinstance(payload.get("content"), list) else []
        thought = "\n\n".join(block["thinking"] for block in content
                              if isinstance(block, dict) and block.get("type") == "thinking"
                              and isinstance(block.get("thinking"), str)
                              and block["thinking"].strip())
        if thought:
            messages.append({"role": "thought", "content": thought, "model": None,
                             "ts": timestamp, "event_id": None})
        for block in content:
            if not isinstance(block, dict) or block.get("type") != "tool_use":
                continue
            tool_id = block.get("id")
            if block.get("name") == SEND_FILE:
                file_calls.add(tool_id)
            child_messages = subagents_by_tool.pop(tool_id, [])
            if not child_messages:
                continue
            messages.append({
                "role": "tool", "data": {
                    "toolName": block.get("name", "Agent"),
                    "toolCallId": tool_id,
                    "arguments": block.get("input") if isinstance(block.get("input"), dict) else {},
                },
            })
            messages.extend(child_messages)
        text = claude_message_text(content)
        if text.strip():
            messages.append({"role": "bot", "content": text, "model": payload.get("model"),
                             "ts": timestamp, "event_id": item.uuid})
    # Files sent by subagents are not in the main transcript.
    listed = {message["file"]["url"] for message in messages if message["role"] == "file"}
    for file in shared_files.list(chat_id):
        if file["url"] not in listed:
            index = next((index for index, message in enumerate(messages)
                          if (message.get("ts") or "") > file["ts"]), len(messages))
            messages.insert(index, _file_message(file, file["ts"]))
    created_at = claude_iso_from_ms(info.created_at) or claude_iso_from_ms(info.last_modified)
    return {
        "id": chat_id,
        "title": claude_session_title(info),
        "created_at": created_at,
        "last_message_at": last_message_at(info, session_file) or created_at,
        "cwd": directory,
        "messages": messages,
        "first_model": next((message["model"] for message in messages
                             if message["role"] == "bot" and message["model"]), None),
    }


def native_sessions(valid_session, session_file):
    from claude_agent_sdk import list_sessions

    sessions = []
    for info in list_sessions():
        if not valid_session(info.session_id):
            continue
        created_at = claude_iso_from_ms(info.created_at) or claude_iso_from_ms(info.last_modified)
        sessions.append({
            "id": info.session_id,
            "title": claude_session_title(info),
            "created_at": created_at,
            "last_message_at": last_message_at(info, session_file) or created_at,
            "cwd": session_directory(info, session_file),
        })
    return sessions


def fork_to_directory(chat_id, source_directory, target_directory, title, *,
                      valid_session, session_file, projects_dir, logger):
    from claude_agent_sdk import fork_session, project_key_for_directory

    forked_id = None
    fork_path = temp_path = target_path = None
    temp_created = target_created = False
    complete = False
    try:
        result = fork_session(
            chat_id, directory=str(source_directory), title=title,
        )
        forked_id = result.session_id
        if not valid_session(forked_id):
            raise ValueError("ID della sessione Claude copiata non valido")
        fork_path = session_file(forked_id)
        if fork_path is None:
            raise FileNotFoundError("la sessione Claude copiata non è stata creata")
        # The path must match target_path built under the resolved root:
        # aliases (8.3 short names, symlinks, "..") must resolve identically.
        fork_path = fork_path.resolve()

        projects_root = projects_dir.resolve()
        target_project = projects_root / project_key_for_directory(str(target_directory))
        target_project.mkdir(parents=True, exist_ok=True)
        if target_project.resolve() != target_project:
            raise ValueError("directory progetto Claude non valida")
        target_path = target_project / f"{forked_id}.jsonl"
        temp_path = target_project / f".{forked_id}.jsonl.tmp"

        if source_directory != target_directory:
            changed_directory = False
            with fork_path.open(encoding="utf-8") as transcript:
                entries = []
                for line in transcript:
                    entry = json.loads(line)
                    if not isinstance(entry, dict):
                        raise ValueError("cronologia Claude non valida")
                    entry_directory = entry.get("cwd")
                    if isinstance(entry_directory, str) and entry_directory:
                        try:
                            matches_source = (
                                Path(entry_directory).expanduser().resolve()
                                == source_directory
                            )
                        except (OSError, RuntimeError, ValueError):
                            matches_source = False
                        if matches_source:
                            entry["cwd"] = str(target_directory)
                            changed_directory = True
                    # Compact like the SDK, or its title reader ignores renames.
                    entries.append(json.dumps(
                        entry, ensure_ascii=False, separators=(",", ":"),
                    ))
            if not changed_directory:
                raise ValueError("la cronologia Claude non contiene la directory di origine")
            # Always write JSONL with LF, even on Windows (text mode would write CRLF).
            with temp_path.open("x", encoding="utf-8", newline="\n") as transcript:
                temp_created = True
                transcript.write("\n".join(entries) + "\n")
            os.chmod(temp_path, 0o600)
            if target_path == fork_path:
                os.replace(temp_path, fork_path)
                temp_created = False
            else:
                if target_path.exists():
                    raise FileExistsError("la sessione copiata esiste già")
                os.replace(temp_path, target_path)
                target_created = True
                temp_created = False
                fork_path.unlink()
        elif target_path != fork_path:
            if target_path.exists():
                raise FileExistsError("la sessione copiata esiste già")
            os.replace(fork_path, target_path)
            target_created = True
            fork_path = target_path

        complete = True
        return forked_id
    finally:
        if not complete:
            for path, created in (
                (temp_path, temp_created),
                (target_path, target_created),
                (fork_path, forked_id is not None),
            ):
                if path is not None and created:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        logger.exception(
                            "Impossibile rimuovere la copia Claude incompleta %s", path
                        )
