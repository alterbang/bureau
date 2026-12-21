"""Adattatore Bureau per il runtime nativo Antigravity."""

import re
import subprocess
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from bureau.core.async_host import iterate_sync
from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, localized_message
from .history import attach_usage
from .models import (
    AntigravityChatRequest, antigravity_cached_percent, antigravity_turn_usage,
)
from .runtime import AntigravityManager
from .stream import stream as antigravity_stream


class AntigravityProvider:
    provider_id = "antigravity"

    def __init__(
        self, *, command, directory, available, valid_session, normalize_timestamp,
        human_timeout, logger, get_db, get_job_id, sse, chat_rows_by_ids, host, run_db,
        generated_images,
    ):
        self.command = command
        self.directory = directory
        self.valid_session = valid_session
        self.normalize_timestamp = normalize_timestamp
        self.logger = logger
        self.get_db = get_db
        self.get_job_id = get_job_id
        self.sse = sse
        self.chat_rows_by_ids = chat_rows_by_ids
        self.run_db = run_db
        self.service_sessions = set()

        def attach(chat_id, messages):
            attach_usage(
                chat_id, messages, directory=self.directory(),
                valid_session=self.valid_session,
                normalize_timestamp=self.normalize_timestamp, logger=self.logger,
            )

        self.manager = AntigravityManager(
            directory=directory, generated_images=generated_images,
            command=self.command, available=available, valid_session=valid_session,
            attach_usage=attach, human_timeout=human_timeout, logger=logger, host=host,
        )
        self._attach_usage = attach

    @property
    def generation(self):
        return self.manager.generation

    def close(self):
        self.manager.close()

    def accepts_request(self, request):
        return isinstance(request, AntigravityChatRequest)

    def available(self):
        return self.manager.available()

    def attach_usage(self, chat_id, messages):
        self._attach_usage(chat_id, messages)

    def list_chats(self, db, running_chat_ids, running_job_ids):
        sessions = list(self.manager.sessions())
        if any(not isinstance(item, dict) or not self.valid_session(item.get("sessionId"))
               for item in sessions):
            raise ValueError("metadati sessione provider non validi")
        sessions = [item for item in sessions if item["sessionId"] not in self.service_sessions]
        rows = self.chat_rows_by_ids(db, [item["sessionId"] for item in sessions])
        chats = []
        for item in sessions:
            chat_id = item["sessionId"]
            cwd = item.get("cwd")
            timestamp = item.get("updatedAt")
            if not isinstance(cwd, str) or not isinstance(timestamp, str):
                raise ValueError("metadati sessione provider non validi")
            title = item.get("title") or "Chat Antigravity"
            row = rows.get(chat_id)
            if row is None:
                db.execute(
                    "INSERT OR IGNORE INTO chats "
                    "(id, title, created_at, provider, working_directory, permissions, mode) "
                    "VALUES (?, ?, ?, ?, ?, '[\"all\"]', 'agent')",
                    (chat_id, title, timestamp, self.provider_id, cwd),
                )
                row = {"provider": self.provider_id, "model": None, "working_directory": cwd}
            if row["provider"] != self.provider_id:
                continue
            chats.append({
                "id": chat_id, "title": title, "created_at": timestamp,
                "last_message_at": timestamp, "cwd": row["working_directory"] or cwd,
                "provider": self.provider_id, "model": row["model"],
                "permissions": ["all"], "mode": "agent", "usage": None,
                "pending_plan": False, "mcp_servers": [], "tool_permissions": [],
                "running": chat_id in running_chat_ids,
                "job_id": running_job_ids.get(chat_id),
            })
        return chats

    def history(self, chat_id, working_directory):
        return self.manager.history(chat_id, working_directory)

    def create_chat(self, working_directory):
        result = self.manager.new_session(working_directory)
        return result["sessionId"]

    def prompt(self, prompt):
        with TemporaryDirectory() as cwd:
            session_id = None
            try:
                with closing(self.manager.independent_reader()) as reader:
                    session_id = reader.new_session(cwd)["sessionId"]
                    self.service_sessions.add(session_id)
                    request = self.create_request(session_id, "auto", "agent", cwd, ())
                    reply = self._service_reply(reader, request, prompt)
                    reader.call("session/close", {"sessionId": session_id})
                    return reply
            finally:
                if session_id:
                    try:
                        self.delete_session(session_id)
                    except subprocess.SubprocessError as exc:
                        raise RuntimeError(str(exc)) from exc
                    finally:
                        self.service_sessions.discard(session_id)

    @staticmethod
    def _service_reply(reader, request, prompt):
        parts = []
        with closing(reader.stream(request, prompt, None)) as events:
            for event in events:
                method = event["method"]
                params = event.get("params") or {}
                if method == "session/request_permission":
                    reader.send({"id": event["id"], "result": {
                        "outcome": {"outcome": "cancelled"},
                    }})
                    raise LocalizedRuntimeError("provider.antigravity.error.turnFailed")
                if "id" in event:
                    raise LocalizedRuntimeError(
                        "provider.antigravity.error.unsupportedRequest", {"method": method},
                    )
                if method == "bureau/result":
                    if params.get("stopReason") != "end_turn":
                        raise LocalizedRuntimeError("provider.antigravity.error.turnFailed")
                    if parts:
                        return "".join(parts)
                elif method == "session/update":
                    update = params.get("update") or {}
                    content = update.get("content") or {}
                    if (update.get("sessionUpdate") == "agent_message_chunk"
                            and content.get("type") == "text"):
                        parts.append(content["text"])
        raise LocalizedRuntimeError("provider.antigravity.error.noResponse")

    def persist_chat(self, db, chat_id, working_directory, created_at):
        db.execute(
            "INSERT INTO chats "
            "(id, title, created_at, provider, working_directory, permissions, mode) "
            "VALUES (?, ?, ?, ?, ?, '[\"all\"]', 'agent')",
            (chat_id, "Chat Antigravity", created_at, self.provider_id, working_directory),
        )
        db.commit()

    def validate_submission(
        self, *, plan, mode, permissions, async_request, selected_servers,
        requested_tools, attachments, image_types, has_uploads=False,
    ):
        if plan or mode != "agent" or tuple(permissions) != ("all",):
            return localized_message("provider.antigravity.validation.mode")
        if not async_request:
            return localized_message("provider.antigravity.validation.async")
        if selected_servers or requested_tools:
            return localized_message("provider.antigravity.validation.tools")
        if any(path.suffix.lower() not in image_types for path in attachments):
            return localized_message("provider.antigravity.validation.attachments")
        return None

    def create_request(self, chat_id, model, mode, working_directory, attachments):
        return AntigravityChatRequest(
            chat_id, model, mode, working_directory, tuple(attachments),
        )

    def stream(self, args, prompt):
        return iterate_sync(
            self.manager.host, self.stream_async(args, prompt, self.get_job_id()),
        )

    def stream_async(self, args, prompt, job_id):
        return antigravity_stream(
            args, prompt, manager=self.manager, permission=self._grant_permission,
            run_db=self.run_db, job_id=job_id, sse=self.sse, logger=self.logger,
        )

    async def _grant_permission(self, event):
        params = event.get("params") or {}
        options = params.get("options")
        if not isinstance(options, list) or not options or any(
            not isinstance(item, dict) or not isinstance(item.get("optionId"), str)
            or not isinstance(item.get("name"), str) for item in options
        ):
            raise LocalizedRuntimeError("provider.antigravity.error.invalidPermission")
        option = next((item for item in options if item.get("kind") == "allow_once"), None)
        if not option:
            raise LocalizedRuntimeError("provider.antigravity.error.noTemporaryPermission")
        await self.manager.send_async({"id": event["id"], "result": {
            "outcome": {"outcome": "selected", "optionId": option["optionId"]},
        }})

    def abort(self, job_id, row, db):
        if row["abort_state"] in {"requested", "uncertain"}:
            return 202, {"status": "running", "abort_state": row["abort_state"]}
        if row["chat_id"] not in self.manager.turns:
            return 409, {
                "error": localized_message("api.job.abortNotReady"),
            }
        db.execute(
            "UPDATE chat_jobs SET abort_state = 'requested' "
            "WHERE id = ? AND status = 'running'", (job_id,),
        )
        db.commit()
        try:
            self.manager.interrupt(row["chat_id"])
        except (OSError, RuntimeError) as exc:
            db.execute(
                "UPDATE chat_jobs SET abort_state = 'uncertain' "
                "WHERE id = ? AND status = 'running'", (job_id,),
            )
            db.commit()
            return 503, {
                "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                "abort_state": "uncertain",
            }
        return 202, {"status": "running", "abort_state": "requested"}

    def delete_session(self, chat_id):
        if not self.valid_session(chat_id):
            raise ValueError("identificativo chat non valido")
        if chat_id in self.manager.loaded:
            self.manager.call("session/close", {"sessionId": chat_id})
        if chat_id not in self.manager.pending_threads:
            result = subprocess.run(
                [self.command(), "conversations", "clean", "--yes", chat_id],
                capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
            )
            if "Deleted 1 conversation" not in result.stdout:
                raise RuntimeError("eliminazione della sessione non confermata")
        self.manager.loaded.discard(chat_id)
        self.manager.pending_threads.discard(chat_id)

    def list_models(self):
        temporary = self.manager.independent_reader()
        try:
            result = temporary.new_session(str(Path.cwd()))
            catalog = result.get("models", {}).get("availableModels", [])
            models = list(dict.fromkeys(
                item["modelId"] for item in catalog
                if isinstance(item, dict) and isinstance(item.get("modelId"), str)
                and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", item["modelId"])
            ))
            temporary.call("session/close", {"sessionId": result["sessionId"]})
            if not models:
                raise RuntimeError("catalogo modelli provider vuoto")
            return ["auto", *models]
        finally:
            temporary.close()


__all__ = ["AntigravityProvider", "antigravity_cached_percent", "antigravity_turn_usage"]
