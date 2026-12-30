"""Adattatore Bureau per il runtime Codex."""

import json
import time
from tempfile import TemporaryDirectory

from bureau.core.async_host import iterate_sync
from bureau.core.service_result import (
    LocalizedError, LocalizedProviderError, LocalizedRuntimeError, localized_message,
)
from .config import codex_model_options
from .forks import fork_thread, rewind_points, valid_event_id
from .history import read_messages
from .models import CodexChatRequest, codex_chat_metadata, codex_usage_limits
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
                "reasoning_effort": row.get("reasoning_effort"),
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
        rows = self.get_db().execute(
            "SELECT json_extract(result, '$.turn_id'), json_extract(result, '$.message_usage'), "
            "json_extract(result, '$.model') FROM chat_jobs "
            "WHERE chat_id = ? AND runner = 'codex' AND status = 'done' AND json_valid(result)",
            (chat_id,),
        )
        usage_by_turn = {
            turn_id: (json.loads(usage), model) for turn_id, usage, model in rows if turn_id and usage
        }
        return read_messages(chat_id, self.manager, usage_by_turn)

    def create_chat(self, working_directory):
        return self.manager.new_thread(working_directory)

    def is_busy(self, chat_id):
        manager = self.manager
        with manager.lock:
            return any(chat_id in group for group in (
                manager.events, manager.turns, manager.blocked_sessions, manager.pending_threads,
            ))

    def copy_details(self, chat_id, fallback_cwd):
        thread = self.manager.call("thread/read", {"threadId": chat_id})["thread"]
        if thread.get("status", {}).get("type") == "active":
            raise LocalizedProviderError("api.chat.copy.waitForJob", status_code=409)
        return fallback_cwd or thread["cwd"], thread.get("name") or thread.get("preview")

    def copy_session(self, chat_id, source_directory, target_directory, title):
        new_id = fork_thread(self.manager, chat_id, cwd=str(target_directory))
        try:
            self.rename(new_id, title)
        except (OSError, RuntimeError, ValueError):
            try:
                self.delete_session(new_id)
            except (OSError, RuntimeError, ValueError):
                self.logger.exception("Failed to remove incomplete Codex copy %s", new_id)
            raise
        return new_id

    valid_rewind_event_id = staticmethod(valid_event_id)

    def rewind_points(self, chat_id):
        return rewind_points(self.manager, chat_id)

    def fork_rewind(self, chat_id, boundary):
        if not valid_event_id(boundary):
            raise ValueError("Invalid Codex fork boundary")
        return fork_thread(self.manager, chat_id, lastTurnId=boundary)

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

    def create_request(self, chat_id, model, mode, working_directory, attachments, reasoning_effort=None):
        return CodexChatRequest(
            chat_id, model, mode, working_directory, tuple(attachments), reasoning_effort,
        )

    def stream(self, args, prompt):
        return iterate_sync(
            self.manager.host, self.stream_async(args, prompt, self.get_job_id()),
        )

    def stream_async(self, args, prompt, job_id):
        return codex_stream(
            args, prompt, manager=self.manager, run_db=self.run_db,
            job_id=job_id, sse=self.sse, logger=self.logger,
        )

    def queue_settings(self, db, chat_id, model):
        row = db.execute(
            "SELECT mode, working_directory, reasoning_effort FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        return {"model": model, **dict(row)}

    def queued_request(self, chat_id, settings):
        return CodexChatRequest(
            chat_id, settings["model"], settings["mode"], settings["working_directory"],
            reasoning_effort=settings.get("reasoning_effort"),
        )

    def steering_ready(self, job_id):
        return self.manager.steering_target(job_id) is not None

    async def steer_turn(self, job_id, request_id, content):
        message_id = await self.manager.steer_turn(job_id, request_id, content)

        def mark_sent(db):
            db.execute(
                "UPDATE job_steers SET sdk_id = ?, status = 'sent', updated_at = ? "
                "WHERE id = ? AND status = 'sending'",
                (message_id, time.time(), request_id),
            )

        await self.run_db(mark_sent)
        return message_id

    def abort(self, job_id, row, db):
        if row["abort_state"] in {"requested", "uncertain"}:
            return 202, {"status": "running", "abort_state": row["abort_state"]}
        if row["chat_id"] not in self.manager.turns:
            return 409, {
                "error": localized_message("api.job.abortNotReady"),
            }
        db.execute(
            "UPDATE chat_jobs SET abort_state = 'requested' "
            "WHERE id = ? AND status = 'running' AND abort_state = 'none'", (job_id,),
        )
        db.execute(
            "UPDATE chat_queue SET status = 'cancelled', updated_at = ? "
            "WHERE chat_id = ? AND status IN ('queued', 'paused')",
            (time.time(), row["chat_id"]),
        )
        db.commit()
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
        return 202, {"status": "running", "abort_state": "requested"}

    def delete_session(self, chat_id):
        self.manager.call("thread/delete", {"threadId": chat_id})
        self.manager.loaded.discard(chat_id)
        self.manager.context_usage.pop(chat_id, None)

    def list_models(self):
        return self.model_catalog()["models"]

    def model_catalog(self):
        options = codex_model_options(self.manager.pages("model/list", {}))
        return {
            "reply": localized_message("command.model.loaded"),
            "models": ["auto", *options], "model_options": options,
            "reasoning_available": any(item["supported_reasoning_efforts"] for item in options.values()),
        }

    def validate_reasoning_effort(self, effort, *, model):
        if effort is None:
            return True
        if not model or model == "auto" or not isinstance(effort, str):
            return False
        options = self.model_catalog()["model_options"].get(model, {})
        return effort in options.get("supported_reasoning_efforts", [])

    def usage_status(self, chat_id):
        return {"context": self.manager.context_usage.get(chat_id)}

    def plan_limits(self):
        try:
            data = self.manager.call("account/rateLimits/read", {})
            return {"usage_limits": codex_usage_limits(data, int(time.time()))}, 200
        except TimeoutError:
            return {"error": localized_message("api.statistics.codexTimeout")}, 504
        except (OSError, RuntimeError, ValueError):
            self.logger.exception("Codex account limits unavailable")
            return {"error": localized_message("api.statistics.codexAccountUnavailable")}, 503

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
