"""Bureau adapter for Claude Agent SDK and native sessions."""

import base64
import hashlib
import json
import os
import re
import uuid
from contextlib import aclosing
from importlib.metadata import PackageNotFoundError
from pathlib import Path

from bureau.core.service_result import LocalizedProviderError, ServicePayload, localized_message

from .history import fork_to_directory
from .models import CLAUDE_REASONING_EFFORTS, ClaudeChatRequest, claude_session_title


class ClaudeProviderError(RuntimeError):
    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


class ClaudeProvider:
    provider_id = "claude"

    def __init__(
        self, *, manager, package_version, status, session_file, read_chat, native_sessions,
        chat_rows_by_ids, get_db, get_job_id, sse, logger, modes,
        mode_permissions, image_types, mcp_servers, selected_mcp_servers,
        start_chat_job, cleanup_files, working_directory, transient_job_results,
        transient_job_results_lock, valid_session, projects_dir, abort_timeout, run_db,
    ):
        self._manager = manager
        self.package_version = package_version
        self.status = status
        self.session_file = session_file
        self.read_chat = read_chat
        self.native_sessions = native_sessions
        self.chat_rows_by_ids = chat_rows_by_ids
        self.get_db = get_db
        self.get_job_id = get_job_id
        self.sse = sse
        self.logger = logger
        self.modes = modes
        self.mode_permissions = mode_permissions
        self.image_types = image_types
        self.mcp_servers = mcp_servers
        self.selected_mcp_servers = selected_mcp_servers
        self.start_chat_job = start_chat_job
        self.cleanup_files = cleanup_files
        self.working_directory = working_directory
        self.transient_job_results = transient_job_results
        self.transient_job_results_lock = transient_job_results_lock
        self.valid_session = valid_session
        self.projects_dir = projects_dir
        self.abort_timeout = abort_timeout
        self.run_db = run_db

    @property
    def manager(self):
        return self._manager()

    @property
    def generation(self):
        return self.manager.generation

    def close(self):
        self.manager.close()

    def accepts_request(self, request):
        return isinstance(request, ClaudeChatRequest)

    def available(self):
        return self.status()[0] is not None

    def sdk_status(self):
        try:
            installed = self.package_version("claude-agent-sdk")
        except PackageNotFoundError:
            return None, localized_message("provider.claude.status.sdkMissing")
        return installed, self.manager.failure

    def list_chats(self, db, running_chat_ids, running_job_ids):
        sessions = self.native_sessions()
        native_ids = {item["id"] for item in sessions}
        for row in db.execute(
            "SELECT c.id, c.title, c.created_at, c.working_directory "
            "FROM chats c JOIN chat_rewind_operations r "
            "ON c.id = json_extract(r.result, '$.new_chat_id') "
            "WHERE c.provider = ? AND r.status = 'succeeded'",
            (self.provider_id,),
        ):
            if row["id"] not in native_ids and self.session_file(row["id"]) is None:
                sessions.append({
                    "id": row["id"], "title": row["title"],
                    "created_at": row["created_at"], "last_message_at": row["created_at"],
                    "cwd": row["working_directory"],
                })
        rows = self.chat_rows_by_ids(db, [chat["id"] for chat in sessions])
        chats = []
        for item in sessions:
            row = rows.get(item["id"])
            if row is None:
                db.execute(
                    "INSERT OR IGNORE INTO chats "
                    "(id, title, created_at, provider, working_directory, permissions, mode) "
                    "VALUES (?, 'Chat Claude', ?, 'claude', ?, '[\"all\"]', 'agent')",
                    (item["id"], item["created_at"], item["cwd"]),
                )
                row = {
                    "provider": self.provider_id, "permissions": '["all"]', "model": None,
                    "mcp_servers": "[]", "mode": "agent", "reasoning_effort": None,
                    "pending_plan": None,
                }
            if row["provider"] != self.provider_id:
                continue
            chats.append({
                **item,                 "permissions": json.loads(row["permissions"]),
                "mode": row["mode"] if row["mode"] in self.modes else "agent",
                "reasoning_effort": row["reasoning_effort"],
                "model": row["model"], "provider": self.provider_id, "usage": None,
                "pending_plan": bool(row.get("pending_plan")),
                "running": item["id"] in running_chat_ids or item["id"] in self.manager.active,
                "job_id": running_job_ids.get(item["id"]),
                "mcp_servers": json.loads(row["mcp_servers"]),
                "tool_permissions": [],
            })
        return chats

    def history(self, chat_id, working_directory=None):
        if self.session_file(chat_id) is None:
            return []
        chat = self.read_chat(chat_id)
        messages = chat["messages"] if chat else []
        row = self.get_db().execute(
            "SELECT pending_plan FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if row and row["pending_plan"]:
            for message in reversed(messages):
                if message["role"] == "bot":
                    message["role"] = "plan"
                    break
        return messages

    def rewind_session_exists(self, chat_id):
        return self.session_file(chat_id) is not None

    def rewind_points(self, chat_id):
        from claude_agent_sdk import get_session_messages

        path = self.session_file(chat_id)
        if path is None:
            return {"points": [], "history_revision": None}
        history = self.read_chat(chat_id)
        if history is None:
            raise RuntimeError("Claude session unavailable")
        user_messages = {
            message["event_id"]: message for message in history["messages"]
            if message["role"] == "user"
        }
        points = []
        previous = None
        for item in get_session_messages(chat_id):
            message = user_messages.get(item.uuid)
            if message:
                points.append({
                    "event_id": item.uuid, "timestamp": message["ts"],
                    "user_message": message["content"], "can_restore_files": False,
                    "turn_changed_files": False, "file_count": 0,
                    "lines_added": 0, "lines_removed": 0,
                    "fork_boundary": previous,
                })
            previous = item.uuid
        return {
            "points": points,
            "history_revision": hashlib.sha256(path.read_bytes()).hexdigest(),
        }

    def fork_rewind(self, chat_id, boundary):
        if boundary is None:
            return str(uuid.uuid4())
        from claude_agent_sdk import fork_session

        result = fork_session(chat_id, up_to_message_id=boundary)
        if not self.valid_session(result.session_id):
            raise ValueError("Invalid forked Claude session ID")
        return result.session_id

    def is_busy(self, chat_id):
        return chat_id in self.manager.active

    def directory_change_allowed(self, chat_id):
        return self.session_file(chat_id) is None

    def create_chat(self, working_directory):
        error = self.status()[1]
        if error:
            if isinstance(error, dict) and set(error) == {"$bureau_message", "parameters"}:
                raise LocalizedProviderError(
                    error["$bureau_message"], error["parameters"], status_code=409,
                )
            raise ClaudeProviderError(error, 409)
        return str(uuid.uuid4())

    def persist_chat(self, db, chat_id, working_directory, created_at):
        db.execute(
            "INSERT INTO chats "
            "(id, title, created_at, provider, working_directory, permissions, mode) "
            "VALUES (?, 'Chat Claude', ?, 'claude', ?, '[\"all\"]', 'agent')",
            (chat_id, created_at, working_directory),
        )
        db.commit()

    def abort(self, job_id, row, db):
        if row["abort_state"] in {"requested", "confirmed"}:
            return 202, {"status": "running", "abort_state": row["abort_state"]}
        if job_id not in self.manager.clients:
            return 409, {
                "error": localized_message("api.job.abortNotReady"),
            }
        db.execute(
            "UPDATE chat_jobs SET abort_state = 'requested' WHERE id = ? AND status = 'running'",
            (job_id,),
        )
        db.commit()
        try:
            self.manager.run(lambda: self.manager.interrupt(job_id),
                             timeout=self.abort_timeout)
        except (RuntimeError, OSError, TimeoutError):
            self.logger.warning("Interruzione Claude non riuscita per %s", job_id, exc_info=True)
            db.execute(
                "UPDATE chat_jobs SET abort_state = 'uncertain' "
                "WHERE id = ? AND status = 'running'", (job_id,),
            )
            db.commit()
            return 503, {
                "error": localized_message("api.job.abortUnconfirmedNoRetry"),
                "abort_state": "uncertain",
            }
        updated = db.execute(
            "SELECT status, abort_state FROM chat_jobs WHERE id = ?", (job_id,),
        ).fetchone()
        return 202, {"status": updated["status"], "abort_state": updated["abort_state"]}

    def list_models(self):
        error = self.status()[1]
        if error:
            raise RuntimeError(error)
        try:
            catalog = self.manager.run(self.manager.list_models, timeout=60)
        except Exception as exc:
            self.logger.exception("Impossibile leggere i modelli Claude")
            raise RuntimeError("impossibile caricare i modelli Claude") from exc
        model_ids = list(dict.fromkeys(
            item["value"] for item in catalog
            if isinstance(item.get("value"), str) and item["value"] != "default"
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", item["value"])
        ))
        if not model_ids:
            raise RuntimeError("elenco modelli Claude vuoto")
        return ["auto", *model_ids]

    def model_catalog(self):
        models = self.list_models()
        return {
            "reply": localized_message("command.model.loaded"),
            "models": models,
            "reasoning_available": True,
            "model_options": {
                model: {"supported_reasoning_efforts": list(CLAUDE_REASONING_EFFORTS)}
                for model in models
            },
        }

    def validate_reasoning_effort(self, effort):
        return effort is None or (
            isinstance(effort, str) and effort in CLAUDE_REASONING_EFFORTS
        )

    def rename(self, chat_id, title):
        if self.session_file(chat_id) is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        try:
            from claude_agent_sdk import rename_session

            rename_session(chat_id, title)
        except (OSError, ValueError, ImportError) as exc:
            raise LocalizedProviderError(
                "api.chat.renameFailed", status_code=500,
            ) from exc

    def notification_metadata(self, chat_id):
        from claude_agent_sdk import get_session_info

        info = get_session_info(chat_id)
        if info is None:
            raise RuntimeError("sessione Claude non disponibile")
        return {
            "title": claude_session_title(info),
            "cwd": str(info.cwd) if info.cwd else None,
        }

    def delete_session(self, chat_id):
        if chat_id in self.manager.active:
            raise LocalizedProviderError("provider.claude.error.sessionBusy", status_code=409)
        if self.session_file(chat_id) is not None:
            try:
                from claude_agent_sdk import delete_session

                delete_session(chat_id)
            except (OSError, ValueError, ImportError) as exc:
                raise LocalizedProviderError(
                    "api.chat.deleteFailed", status_code=500,
                ) from exc
        with self.manager.session_costs_lock, self.transient_job_results_lock:
            self.manager.session_costs.pop(chat_id, None)
            db = self.get_db()
            job_ids = [
                row["id"] for row in db.execute(
                    "SELECT id FROM chat_jobs WHERE chat_id = ?", (chat_id,),
                )
            ]
            for job_id in job_ids:
                self.transient_job_results.pop(job_id, None)

    def copy_details(self, chat_id, fallback_cwd):
        if self.session_file(chat_id) is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        try:
            from claude_agent_sdk import get_session_info

            info = get_session_info(chat_id)
        except (OSError, RuntimeError, ValueError, ImportError) as exc:
            raise LocalizedProviderError("api.chat.copy.readFailed", status_code=503) from exc
        if info is None:
            raise LocalizedProviderError("api.chat.notFound", status_code=404)
        return info.cwd or fallback_cwd, info.custom_title or info.summary

    def copy_session(self, chat_id, source_directory, target_directory, title):
        return fork_to_directory(
            chat_id, source_directory, target_directory, title,
            valid_session=self.valid_session, session_file=self.session_file,
            projects_dir=self.projects_dir(), logger=self.logger,
        )

    def transfer_session(self, chat_id, directory, title):
        from claude_agent_sdk import fork_session

        return fork_session(chat_id, directory=str(directory), title=title).session_id

    def transfer_transcript_path(self, chat_id):
        return self.session_file(chat_id)

    def remove_transfer_staging(self, chat_id, directory):
        from claude_agent_sdk import delete_session

        delete_session(chat_id, directory=str(directory))

    @staticmethod
    def _transfer_entries(transcript):
        if not isinstance(transcript, bytes) or not transcript:
            raise ValueError("cronologia nativa vuota")
        entries = [
            json.loads(line) for line in transcript.splitlines() if line.strip()
        ]
        if not entries or any(not isinstance(entry, dict) for entry in entries):
            raise ValueError("cronologia nativa non valida")
        return entries

    @classmethod
    def validate_transfer_transcript(cls, transcript):
        cls._transfer_entries(transcript)
        return transcript

    def rewrite_transfer_transcript(self, transcript, directory):
        entries = self._transfer_entries(transcript)
        for entry in entries:
            entry["cwd"] = str(directory)
        return ("\n".join(
            json.dumps(entry, ensure_ascii=False) for entry in entries
        ) + "\n").encode("utf-8")

    def receive_transfer(self, chat_id, title, transcript, directory, created_at):
        from claude_agent_sdk import project_key_for_directory

        transcript = self.rewrite_transfer_transcript(transcript, directory)
        projects_root = self.projects_dir().resolve()
        projects_root.mkdir(parents=True, exist_ok=True)
        project_key = project_key_for_directory(str(directory))
        target_project = projects_root / project_key
        target_project.mkdir(parents=True, exist_ok=True)
        if target_project.resolve().parent != projects_root:
            raise ValueError("directory progetto Claude non valida")
        target_path = target_project / f"{chat_id}.jsonl"
        if target_path.exists():
            raise FileExistsError("la chat è già presente")
        temporary_path = target_project / f".{chat_id}.{uuid.uuid4().hex}.tmp"
        try:
            with temporary_path.open("xb") as transcript_file:
                transcript_file.write(transcript)
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, target_path)
        except BaseException:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                self.logger.exception("Impossibile rimuovere il trasferimento temporaneo Claude")
            raise
        return target_path

    def rollback_transfer_import(self, transcript_path):
        projects_root = self.projects_dir().resolve()
        target = Path(transcript_path)
        target_path = target.resolve()
        if (
            target.is_symlink() or target_path.parent.parent != projects_root
            or not self.valid_session(target_path.stem)
        ):
            raise ValueError("file trasferimento Claude non valido")
        target_path.unlink(missing_ok=True)

    def submit_chat(
        self, data, db, row, chat_id, message, mode, permissions, selected_servers,
        model, plan, attachments, binary_attachments, text_attachments,
    ):
        def reject(error, status=400):
            self.cleanup_files(attachments)
            return ServicePayload({"error": error}), status

        if plan:
            return reject(localized_message("provider.claude.validation.plan"))
        if row["pending_plan"]:
            return reject(localized_message("api.chat.pendingPlan"), 409)
        if data.get("async") != "true":
            return reject(localized_message("provider.claude.validation.async"))
        if mode not in self.modes:
            return reject(localized_message("provider.claude.validation.mode"))
        if tuple(permissions) != self.mode_permissions[mode]:
            return reject(localized_message("api.chat.modePermissionsMismatch"))
        submitted_effort = data.get("reasoning_effort")
        effort = row["reasoning_effort"] if submitted_effort is None else submitted_effort or None
        if not self.validate_reasoning_effort(effort):
            return reject(localized_message("api.chat.reasoningEffortUnsupported"))
        error = self.status()[1]
        if error:
            return reject(error, 409)
        images = []
        for path in binary_attachments:
            media_type = self.image_types.get(path.suffix.lower())
            if media_type is None or media_type == "image/avif":
                return reject(
                    localized_message("provider.claude.validation.attachments"),
                )
            images.append((media_type, base64.b64encode(path.read_bytes()).decode("ascii")))
        if "mcp_servers" not in data:
            selected_servers = json.loads(row["mcp_servers"])
        db.execute(
            "UPDATE chats SET permissions = ?, mode = ?, mcp_servers = ?, reasoning_effort = ? WHERE id = ?",
            (json.dumps(permissions), mode, json.dumps(selected_servers), effort, chat_id),
        )
        db.commit()
        request = ClaudeChatRequest(
            chat_id=chat_id, is_new=self.session_file(chat_id) is None,
            model=model, mode=mode,
            working_directory=row["working_directory"] or self.working_directory(),
            servers=(self.mcp_servers(self.selected_mcp_servers(db, chat_id))
                     if mode != "ask" else ()),
            images=tuple(images),
            reasoning_effort=effort,
        )
        prompt = (message or "Analizza i file allegati.") + "".join(text_attachments)

        async def events(job_id):
            yield self.sse({
                "type": "chat_created", "chat_id": chat_id,
                "title": message[:60] or localized_message("chat.attachment.title"),
                **({"_bureau_localize_title": True} if not message else {}),
            })
            async with aclosing(self.stream_async(request, prompt, attachments, job_id)) as stream:
                async for event in stream:
                    yield event

        return self.start_chat_job(data, chat_id, events, attachments, request)

    def approve_plan(self, data, db, row, chat_id):
        if data.get("async") is not True:
            return ServicePayload({"error": localized_message("provider.claude.validation.async")}), 400
        request = ClaudeChatRequest(
            chat_id=chat_id, is_new=False, model=row["model"] or "auto", mode="agent",
            working_directory=row["working_directory"] or self.working_directory(),
            servers=self.mcp_servers(self.selected_mcp_servers(db, chat_id)),
            reasoning_effort=row["reasoning_effort"],
        )
        prompt = "The plan is approved. Proceed with implementation."
        response, status = self.start_chat_job(
            data, chat_id,
            lambda job_id: self.stream_async(request, prompt, (), job_id),
            args=request,
        )
        if status == 202:
            db.execute("UPDATE chats SET pending_plan = NULL WHERE id = ?", (chat_id,))
            db.commit()
        return response, status

    def stream(self, request, prompt, attachments):
        from .stream import stream

        return stream(
            request, prompt, attachments, manager=self.manager, run_db=self.run_db,
            job_id=self.get_job_id(), sse=self.sse, logger=self.logger,
        )

    def stream_async(self, request, prompt, attachments, job_id):
        from .stream import stream_async

        return stream_async(
            request, prompt, attachments, manager=self.manager, run_db=self.run_db,
            job_id=job_id, sse=self.sse, logger=self.logger,
        )

