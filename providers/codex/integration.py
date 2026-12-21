"""Adattatore Bureau per il runtime Codex."""

import json
import re
from tempfile import TemporaryDirectory

from bureau.core.async_host import iterate_sync
from bureau.core.service_result import LocalizedError, LocalizedRuntimeError, localized_message
from .history import read_messages
from .models import CodexChatRequest, codex_chat_metadata
from .stream import stream as codex_stream


class CodexProvider:
    provider_id = "codex"

    def __init__(
        self, *, manager, available, chat_rows_by_ids, get_db, get_job_id,
        sse, logger, modes, mode_permissions, image_types, run_db,
    ):
        self._manager = manager
        self.available = available
        self.chat_rows_by_ids = chat_rows_by_ids
        self.get_db = get_db
        self.get_job_id = get_job_id
        self.sse = sse
        self.logger = logger
        self.modes = modes
        self.mode_permissions = mode_permissions
        self.image_types = image_types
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
        return isinstance(request, CodexChatRequest)

    def list_chats(self, db, running_chat_ids, running_job_ids):
        threads = list(self.manager.pages("thread/list", {
            "sortKey": "updated_at", "sourceKinds": ["cli", "vscode", "exec", "appServer"],
        }))
        rows = self.chat_rows_by_ids(db, [thread["id"] for thread in threads])
        chats = []
        for thread in threads:
            metadata = codex_chat_metadata(thread)
            row = rows.get(thread["id"])
            if row is None:
                db.execute(
                    "INSERT OR IGNORE INTO chats "
                    "(id, title, created_at, provider, working_directory, permissions, mode) "
                    "VALUES (?, ?, ?, 'codex', ?, '[\"all\"]', 'agent')",
                    (thread["id"], metadata["title"], metadata["created_at"], metadata["cwd"]),
                )
                row = {
                    "provider": "codex", "permissions": '["all"]', "mode": "agent",
                    "model": None, "working_directory": None,
                }
            if row["provider"] != self.provider_id:
                continue
            chats.append({
                **metadata, "provider": self.provider_id, "model": row["model"],
                "cwd": row["working_directory"] or metadata["cwd"],
                "permissions": json.loads(row["permissions"]),
                "mode": row["mode"], "usage": None, "pending_plan": False,
                "mcp_servers": [], "tool_permissions": [],
                "running": thread["id"] in running_chat_ids
                    or thread.get("status", {}).get("type") == "active",
                "job_id": running_job_ids.get(thread["id"]),
            })
        return chats

    def history(self, chat_id, working_directory=None):
        return read_messages(chat_id, self.manager)

    def create_chat(self, working_directory):
        return self.manager.new_thread(working_directory)

    def prompt(self, prompt):
        manager = self.manager
        with TemporaryDirectory() as cwd:
            options = manager.thread_options("ask", cwd)
            result = manager.call("thread/start", {**options, "ephemeral": True})
            thread_id = result["thread"]["id"]
            with manager.lock:
                manager.loaded.add(thread_id)
            try:
                request = self.create_request(thread_id, "auto", "ask", cwd, ())
                reply = None
                terminal = None
                for event in manager.stream(request, prompt):
                    params = event["params"]
                    if event["method"] == "item/completed":
                        item = params["item"]
                        if item["type"] == "agentMessage" and item.get("phase") != "commentary":
                            reply = item["text"]
                    elif event["method"] == "turn/completed":
                        terminal = params["turn"]
                if terminal and terminal["status"] != "completed":
                    detail = (terminal.get("error") or {}).get("message")
                    if detail:
                        raise RuntimeError(detail)
                    raise LocalizedRuntimeError("provider.codex.error.turnFailed")
                if not terminal or not reply:
                    raise LocalizedRuntimeError("provider.codex.error.noResponse")
                return reply
            finally:
                with manager.lock:
                    manager.loaded.discard(thread_id)
                    manager.blocked_sessions.discard(thread_id)
                manager.call("thread/unsubscribe", {"threadId": thread_id})

    def persist_chat(self, db, chat_id, working_directory, created_at):
        db.execute(
            "INSERT INTO chats "
            "(id, title, created_at, provider, working_directory, permissions, mode) "
            "VALUES (?, 'Chat Codex', ?, 'codex', ?, '[\"all\"]', 'agent')",
            (chat_id, created_at, working_directory),
        )
        db.commit()

    def validate_submission(
        self, *, plan, mode, permissions, async_request, selected_servers,
        requested_tools, attachments, image_types=None, has_uploads=False,
    ):
        if plan or mode not in self.modes:
            return localized_message("provider.codex.validation.modes")
        if not async_request:
            return localized_message("provider.codex.validation.async")
        if tuple(permissions) != self.mode_permissions[mode]:
            return localized_message("api.chat.modePermissionsMismatch")
        if selected_servers or requested_tools:
            return localized_message("provider.codex.validation.tools")
        supported_images = image_types or self.image_types
        if any(path.suffix.lower() not in supported_images for path in attachments):
            return localized_message("provider.codex.validation.attachments")
        return None

    def create_request(self, chat_id, model, mode, working_directory, attachments):
        return CodexChatRequest(chat_id, model, mode, working_directory, tuple(attachments))

    def stream(self, args, prompt):
        return iterate_sync(
            self.manager.host, self.stream_async(args, prompt, self.get_job_id()),
        )

    def stream_async(self, args, prompt, job_id):
        return codex_stream(
            args, prompt, manager=self.manager, run_db=self.run_db,
            job_id=job_id, sse=self.sse, logger=self.logger,
        )

    def abort(self, job_id, row, db):
        if row["abort_state"] in {"requested", "uncertain"}:
            return 202, {"status": "running", "abort_state": row["abort_state"]}
        if row["chat_id"] not in self.manager.turns:
            return 409, {
                "error": localized_message("api.job.abortNotReady"),
            }
        try:
            self.manager.interrupt(row["chat_id"])
        except (OSError, RuntimeError, TimeoutError) as exc:
            self.logger.error("Interruzione Codex non confermata: %s", exc)
            db.execute(
                "UPDATE chat_jobs SET abort_state = 'uncertain' WHERE id = ? AND status = 'running'",
                (job_id,),
            )
            db.commit()
            return 503, {
                "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                "abort_state": "uncertain",
            }
        db.execute(
            "UPDATE chat_jobs SET abort_state = 'requested' "
            "WHERE id = ? AND status = 'running' AND abort_state = 'none'", (job_id,),
        )
        db.commit()
        return 202, {"status": "running", "abort_state": "requested"}

    def delete_session(self, chat_id):
        self.manager.call("thread/delete", {"threadId": chat_id})
        self.manager.loaded.discard(chat_id)

    def list_models(self):
        catalog = list(self.manager.pages("model/list", {}))
        models = list(dict.fromkeys(
            item["model"] for item in catalog if not item.get("hidden")
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", item.get("model", ""))
        ))
        if not models:
            raise RuntimeError("catalogo modelli Codex vuoto")
        return ["auto", *models]

    def rename(self, chat_id, title):
        self.manager.call("thread/name/set", {"threadId": chat_id, "name": title})

    def native_metadata(self, chat_id):
        thread = self.manager.call(
            "thread/read", {"threadId": chat_id}, timeout=5, start=False,
        )["thread"]
        return codex_chat_metadata(thread)

    def account(self):
        return self.manager.call("account/read", {}).get("account")

    def account_usage(self):
        return self.manager.call("account/usage/read", {})
