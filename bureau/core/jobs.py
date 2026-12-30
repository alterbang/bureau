"""Shared state for jobs, interactions, and sessions."""

import asyncio
import hashlib
import json
import sqlite3
import threading
import time
from contextlib import aclosing

from .job_results import interrupted_job_result
from .badge_command import is_badge_command, message_title
from .image_commands import ImageCommand
from .operation_lock import OperationLock
from .service_result import LocalizedError, LocalizedRuntimeError, ServicePayload, localized_message


class JobRuntimeService:
    """Manages in-memory state and common job transitions."""

    def __init__(
        self, *, logger, process_exists, provider_registry, runtime_for,
        database_scope, get_db, human_job_timeout, interaction_text_limit,
        valid_session_id=None, provider_disabled_error=None, chat_provider=None,
        copilot_providers=(), active_message_limit=None, queue_limit=None,
        chat_args=None, selected_mcp_servers=None, process_id=None,
        dispatch_next_queued_chat=None, cleanup_job_files=None,
        web_push_service=None, async_host=None, run_db=None,
        service_control=None, is_claude_request=None,
        sdk_chat_request=None,
        steering_timeout=10,
        provider_supports=None, abort_confirmation_timeout=15,
        clock=time.time,
        monotonic=time.monotonic,
        event_hub=None,
        event_localizer=None,
    ):
        self.logger = logger
        self.process_exists = process_exists
        self.provider_registry = provider_registry
        self.runtime_for = runtime_for
        self.database_scope = database_scope
        self.get_db = get_db
        self.human_job_timeout = human_job_timeout
        self.interaction_text_limit = interaction_text_limit
        self.valid_session_id = valid_session_id
        self.provider_disabled_error = provider_disabled_error
        self.chat_provider = chat_provider
        self.copilot_providers = set(copilot_providers)
        self.active_message_limit = active_message_limit
        self.queue_limit = queue_limit
        self.chat_args = chat_args
        self.selected_mcp_servers = selected_mcp_servers
        self.process_id = process_id
        self.dispatch_queued_callback = dispatch_next_queued_chat
        self.cleanup_job_files = cleanup_job_files
        self.web_push_service = web_push_service
        self.async_host = async_host
        self.run_db = run_db
        self.service_control = service_control
        self.is_claude_request = is_claude_request
        self.sdk_chat_request = sdk_chat_request
        self.steering_timeout = steering_timeout
        self.provider_supports = provider_supports
        self.abort_confirmation_timeout = abort_confirmation_timeout
        self.clock = clock
        self.monotonic = monotonic
        self.event_hub = event_hub
        self.event_localizer = event_localizer or (lambda payload: payload)
        self.operation_locks_lock = threading.Lock()
        self.operation_locks = {}
        self.direct_streams_lock = threading.Lock()
        self.direct_streams = set()
        self.transient_results_lock = threading.Lock()
        self.transient_results = {}
        self.task_lock = threading.Lock()
        self.close_lock = threading.Lock()
        self.task_futures = {}
        self.active_tasks = set()
        self.pending_job_updates = set()
        self.job_update_task = None
        self.closing = False

    def operation_lock(self, key):
        with self.operation_locks_lock:
            if key not in self.operation_locks:
                self.operation_locks[key] = OperationLock(self.async_host)
            return self.operation_locks[key]

    def add_direct_stream(self, chat_id):
        with self.direct_streams_lock:
            self.direct_streams.add(chat_id)

    def remove_direct_stream(self, chat_id):
        with self.direct_streams_lock:
            self.direct_streams.discard(chat_id)

    def has_direct_stream(self, chat_id):
        with self.direct_streams_lock:
            return chat_id in self.direct_streams

    def has_direct_streams(self):
        with self.direct_streams_lock:
            return bool(self.direct_streams)

    def clear_direct_streams(self):
        with self.direct_streams_lock:
            self.direct_streams.clear()

    def retain_transient_result(self, job_id, result):
        with self.transient_results_lock:
            self.transient_results[job_id] = result
            while len(self.transient_results) > 128:
                del self.transient_results[next(iter(self.transient_results))]

    def launch_worker(
        self, job_id, chat_id, events, attachments=(), args=(), queue_id=None,
    ):
        try:
            with self.task_lock:
                if self.closing:
                    raise RuntimeError("servizio lavori in chiusura")
                future = self.async_host.submit(
                    lambda: self._run_job(job_id, chat_id, events, attachments, queue_id),
                )
                self.task_futures[job_id] = future
            future.add_done_callback(lambda completed: self._job_finished(job_id, completed))
            return True
        except Exception:
            self.logger.exception("Impossibile avviare il lavoro Copilot")
            self.cleanup_job_files(attachments)
            with self.database_scope():
                db = self.get_db()
                db.execute(
                    "UPDATE chat_jobs SET status = 'error', result = ? WHERE id = ?",
                    (
                        json.dumps({
                            "type": "error", "chat_id": chat_id,
                            "error_key": "job.start_failed", "error_params": {},
                            "code": "job.failed",
                        }),
                        job_id,
                    ),
                )
                if queue_id:
                    db.execute(
                        "UPDATE chat_queue SET status = 'uncertain', updated_at = ? "
                        "WHERE id = ?",
                        (self.clock(), queue_id),
                    )
                db.commit()
                self.publish_current_job(job_id)
            return False

    def _job_finished(self, job_id, future):
        with self.task_lock:
            self.task_futures.pop(job_id, None)
        if future.cancelled():
            self.logger.error("Task del lavoro %s cancellato senza conferma", job_id)
        elif error := future.exception():
            self.logger.error("Task del lavoro %s terminato con errore", job_id, exc_info=error)

    async def _run_job(self, job_id, chat_id, events, attachments, queue_id):
        task = asyncio.current_task()
        self.active_tasks.add(task)
        try:
            try:
                await self._process_job(job_id, chat_id, events, attachments, queue_id)
            except Exception:
                self.logger.exception("Finalizzazione del lavoro %s fallita", job_id)

                def reconcile(db):
                    result = {
                        "type": "error", "chat_id": chat_id,
                        "error_key": "job.finalize_failed", "error_params": {},
                        "code": "job.failed",
                    }
                    updated = db.execute(
                        "UPDATE chat_jobs SET status = 'error', result = ? "
                        "WHERE id = ? AND status = 'running'",
                        (json.dumps(result), job_id),
                    )
                    if updated.rowcount and queue_id:
                        db.execute(
                            "UPDATE chat_queue SET status = 'uncertain', updated_at = ? "
                            "WHERE id = ? AND status IN ('dispatching', 'sent')",
                            (self.clock(), queue_id),
                        )
                await self.run_db(reconcile)
                self.schedule_job_update(job_id)
        finally:
            self.active_tasks.discard(task)

    async def _process_job(self, job_id, chat_id, events, attachments, queue_id):
        progress = {"content": "", "tools": [], "thoughts": []}
        outcome = None
        interrupted = False
        try:
            async with aclosing(events(job_id)) as iterator:
                async for event in iterator:
                    if not event.startswith("data: "):
                        continue
                    payload = json.loads(event.removeprefix("data: ").strip())
                    kind = payload.get("type")
                    if kind in ("done", "error", "cancelled"):
                        outcome = payload
                    elif kind == "assistant.message.delta":
                        progress["content"] += payload.get("content") or ""
                    elif kind == "tool.execution_start":
                        progress["tools"] = (progress["tools"] + [payload])[-100:]
                    elif kind in {
                        "claude.task.started", "claude.task.progress",
                        "claude.task.updated", "claude.task.notification",
                    }:
                        task_id = payload.get("task_id")
                        if isinstance(task_id, str) and task_id:
                            tasks = progress.setdefault("tasks", [])
                            task = next(
                                (item for item in tasks if item["task_id"] == task_id),
                                None,
                            )
                            if task is None:
                                task = {"task_id": task_id}
                                tasks.append(task)
                            for key in ("description", "status", "last_tool_name"):
                                value = payload.get(key)
                                # Progress and notifications describe a step or the outcome:
                                # the task keeps the name it started with.
                                if (
                                    key == "description" and key in task
                                    and kind in {"claude.task.progress", "claude.task.notification"}
                                ):
                                    continue
                                if isinstance(value, str):
                                    task[key] = value
                            progress["tasks"] = tasks[-100:]
                    elif kind == "claude.subagent.message":
                        parent_tool_use_id = payload.get("parent_tool_use_id")
                        agent_id = payload.get("agent_id")
                        content = payload.get("content")
                        if (
                            isinstance(parent_tool_use_id, str)
                            and isinstance(agent_id, str)
                            and isinstance(content, str)
                        ):
                            subagents = progress.setdefault("subagents", [])
                            subagent = next(
                                (item for item in subagents
                                 if item["parent_tool_use_id"] == parent_tool_use_id
                                 and item["agent_id"] == agent_id),
                                None,
                            )
                            if subagent is None:
                                subagent = {
                                    "parent_tool_use_id": parent_tool_use_id,
                                    "agent_id": agent_id, "content": "",
                                }
                                subagents.append(subagent)
                            subagent["content"] = (
                                subagent["content"] + content
                            )[-10000:]
                            progress["subagents"] = subagents[-100:]
                    elif kind == "tool.file":
                        progress["files"] = (progress.get("files", []) + [payload["file"]])[-100:]
                    elif kind == "tool.image":
                        progress["images"] = (progress.get("images", []) + [payload["image"]])[-100:]
                    elif kind in ("assistant.reasoning.delta", "assistant.reasoning"):
                        reasoning_id = payload.get("reasoning_id")
                        if not isinstance(reasoning_id, str):
                            continue
                        thought = next(
                            (item for item in progress["thoughts"] if item["id"] == reasoning_id),
                            None,
                        )
                        if thought is None:
                            thought = {"id": reasoning_id, "content": ""}
                            progress["thoughts"].append(thought)
                        content = payload.get("content")
                        if isinstance(content, str):
                            if kind == "assistant.reasoning":
                                thought["content"] = content
                            else:
                                thought["content"] += content
                        progress["thoughts"] = progress["thoughts"][-100:]
                    elif kind == "sdk.context":
                        context = payload.get("context")
                        current_tokens = context.get("current_tokens") if isinstance(context, dict) else None
                        token_limit = context.get("token_limit") if isinstance(context, dict) else None
                        if (
                            isinstance(current_tokens, int) and not isinstance(current_tokens, bool)
                            and current_tokens >= 0 and isinstance(token_limit, int)
                            and not isinstance(token_limit, bool) and token_limit > 0
                            and current_tokens <= token_limit
                        ):
                            progress["context"] = {
                                "current_tokens": current_tokens, "token_limit": token_limit,
                            }
                    elif kind == "sdk.model.selected":
                        model = payload.get("model")
                        if isinstance(model, str) and model.strip():
                            progress["model"] = model

                    def save_progress(db):
                        if kind == "sdk.turn.accepted" and queue_id:
                            db.execute(
                                "UPDATE chat_queue SET status = 'sent', message_id = ?, "
                                "updated_at = ? WHERE id = ? AND status = 'dispatching'",
                                (payload.get("message_id"), self.clock(), queue_id),
                            )
                        db.execute(
                            "UPDATE chat_jobs SET progress = ? WHERE id = ?",
                            (json.dumps(progress), job_id),
                        )
                    await self.run_db(save_progress)
                    self.schedule_job_update(job_id)
            if outcome is None:
                raise RuntimeError("nessuna risposta ricevuta da Copilot")
            if outcome.get("type") == "error" and not outcome.get("code"):
                outcome["code"] = "job.failed"
        except asyncio.CancelledError:
            interrupted = True
            outcome = {
                "type": "error", "chat_id": chat_id,
                "error_key": "job.shutdown", "error_params": {},
                "code": "job.failed",
            }
        except Exception:
            self.logger.exception("Errore nel lavoro Copilot %s", job_id)
            outcome = {
                "type": "error", "chat_id": chat_id,
                "error_key": "job.internal_error", "error_params": {},
                "code": "job.failed",
            }
        finally:
            await asyncio.to_thread(self.cleanup_job_files, attachments)

        status = outcome["type"]
        if status == "done" and outcome.get("provider") == "claude":
            transient = {
                key: outcome.pop(key)
                for key in ("usage", "message_usage", "message_uuid")
                if key in outcome
            }
            self.retain_transient_result(job_id, transient)

        if not interrupted:
            try:
                await asyncio.to_thread(self._apply_pending_title, chat_id)
            except Exception:
                self.logger.exception("Titolo della chat %s non aggiornato", chat_id)

        def finish(db):
            db.execute(
                "UPDATE chat_jobs SET status = ?, result = ?, unread = ? WHERE id = ?",
                (status, json.dumps(outcome), int(status == "done"), job_id),
            )
            if queue_id:
                queue_row = db.execute(
                    "SELECT status FROM chat_queue WHERE id = ?", (queue_id,),
                ).fetchone()
                queue_status = (
                    "completed" if status == "done"
                    else "cancelled" if status == "cancelled"
                    else "failed" if status == "error" and queue_row["status"] == "sent"
                    else "uncertain"
                )
                db.execute(
                    "UPDATE chat_queue SET status = ?, updated_at = ? WHERE id = ?",
                    (queue_status, self.clock(), queue_id),
                )
        await self.run_db(finish)
        self.schedule_job_update(job_id)

        def notify():
            with self.database_scope():
                self.web_push_service().schedule_event(status, chat_id, job_id)
                if status == "done" and not interrupted:
                    self.dispatch_queued_callback(chat_id)
        await asyncio.to_thread(notify)

    async def publish_job_update(self, job_id):
        if self.event_hub is None:
            return
        async with self.event_hub.delivery_lock:
            payload = await asyncio.to_thread(self.job_snapshot, job_id)
            if payload is not None:
                self.event_hub.publish("job", payload)

    def schedule_job_update(self, job_id):
        if self.event_hub is None:
            return
        self.pending_job_updates.add(job_id)
        if self.job_update_task is None or self.job_update_task.done():
            self.job_update_task = asyncio.create_task(self.flush_job_updates())

    async def flush_job_updates(self):
        while self.pending_job_updates:
            await asyncio.sleep(0.025)
            job_ids = tuple(self.pending_job_updates)
            self.pending_job_updates.clear()
            for job_id in job_ids:
                try:
                    await self.publish_job_update(job_id)
                except Exception:
                    self.logger.exception(
                        "Pubblicazione dello stato del lavoro %s fallita",
                        job_id,
                    )
                    self.event_hub.publish("resync", {})

    def publish_current_job(self, job_id):
        if self.event_hub is None:
            return
        self.event_hub.loop.call_soon_threadsafe(self.schedule_job_update, job_id)

    def job_snapshot(self, job_id):
        with self.database_scope():
            response = self.job_response(job_id)
            return (
                self.event_localizer(response.data)
                if isinstance(response, ServicePayload) else None
            )

    def publish_chat_job(self, chat_id):
        with self.database_scope():
            row = self.get_db().execute(
                "SELECT id FROM chat_jobs WHERE chat_id = ? "
                "AND status = 'running' ORDER BY rowid DESC LIMIT 1",
                (chat_id,),
            ).fetchone()
        if row:
            self.publish_current_job(row["id"])

    def close(self):
        with self.close_lock:
            self._close()

    def _close(self):
        with self.task_lock:
            self.closing = True
            has_tasks = bool(
                self.task_futures or (
                    self.job_update_task is not None
                    and not self.job_update_task.done()
                )
            )
        if not has_tasks:
            return

        async def shutdown():
            await asyncio.sleep(0)
            tasks = list(self.active_tasks)
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            if self.job_update_task is not None:
                await asyncio.gather(self.job_update_task, return_exceptions=True)

        self.async_host.run(shutdown, timeout=40)

    def transient_result(self, job_id):
        with self.transient_results_lock:
            return self.transient_results.get(job_id)

    def running_job(self, db, chat_id, refresh):
        row = db.execute(
            "SELECT id FROM chat_jobs WHERE chat_id = ? AND status = 'running'",
            (chat_id,),
        ).fetchone()
        if row:
            refresh(row["id"])
            return db.execute(
                "SELECT id FROM chat_jobs WHERE id = ? AND status = 'running'",
                (row["id"],),
            ).fetchone()
        return None

    def cancel_plan(self, chat_id):
        db = self.get_db()
        result = db.execute(
            "UPDATE chats SET pending_plan = NULL "
            "WHERE id = ? AND pending_plan IS NOT NULL",
            (chat_id,),
        )
        if not result.rowcount:
            return ServicePayload({
                "error": localized_message("api.job.noPendingPlan"),
            }), 409
        db.commit()
        if self.queue_module(self.chat_provider(db, chat_id)):
            self.dispatch_queued_callback(chat_id)
        return ServicePayload({"ok": True})

    def job_response(self, job_id):
        row = self.refresh_job(self.get_db(), job_id)
        if row is None:
            return ServicePayload({
                "error": localized_message("api.job.requestNotFound"),
            }), 404
        db = self.get_db()
        interactions = [
            self.interaction_payload(item) for item in db.execute(
                "SELECT * FROM job_interactions WHERE job_id = ? "
                "ORDER BY created_at, id",
                (job_id,),
            )
        ]
        phase = "running"
        if any(item["status"] == "pending" for item in interactions):
            phase = "waiting_for_user"
        elif any(item["status"] == "resolving" for item in interactions):
            phase = "delivering_response"
        steers = [dict(item) for item in db.execute(
            "SELECT id, chat_id, job_id, sdk_id, status, created_at, updated_at "
            "FROM job_steers WHERE job_id = ? ORDER BY created_at, id",
            (job_id,),
        )]
        queued = [dict(item) for item in db.execute(
            "SELECT id, chat_id, content, status, message_id, created_at, updated_at "
            "FROM chat_queue WHERE chat_id = ? ORDER BY sequence",
            (row["chat_id"],),
        )]
        result = json.loads(row["result"]) if row["result"] else None
        if row["runner"] == "claude" and isinstance(result, dict):
            transient = self.transient_result(job_id)
            if transient:
                result.update(transient)
        response = ServicePayload({
            "job_id": job_id, "chat_id": row["chat_id"],
            "status": row["status"], "progress": json.loads(row["progress"]),
            "phase": phase if row["status"] == "running" else row["status"],
            "runner": row["runner"], "abort_state": row["abort_state"],
            "interactions": interactions, "steers": steers, "queue": queued,
            "result": result,
        })
        response.no_store = True
        return response

    def start_chat_job(self, data, chat_id, events, attachments=(), args=()):
        control = self.service_control()
        with control.restart_lock:
            if control.restarting:
                self.cleanup_job_files(attachments)
                return ServicePayload({
                    "error": localized_message("api.job.serviceRestarting"),
                }), 503
            return self.create_chat_job(data, chat_id, events, attachments, args)

    def create_chat_job(self, data, chat_id, events, attachments, args):
        job_id = data.get("request_id")
        db = self.get_db()
        provider = self.chat_provider(db, chat_id)
        module = self.provider_registry.module_for_request(args)
        runner = module.runner_id if module else (
            "claude" if self.is_claude_request(args) else "sdk"
        )
        runtime = self.runtime_for(runner)
        runtime_generation = (
            module.generation if module else
            runtime.generation if runtime is not None else None
        )
        db.execute("BEGIN IMMEDIATE")
        error = self.provider_disabled_error(db, provider)
        if error:
            db.rollback()
            self.cleanup_job_files(attachments)
            return error
        if db.execute(
            "SELECT 1 FROM chat_rewind_operations WHERE chat_id = ? "
            "AND status IN ('prepared', 'running', 'uncertain') LIMIT 1",
            (chat_id,),
        ).fetchone():
            db.rollback()
            self.cleanup_job_files(attachments)
            return ServicePayload({
                "error": localized_message("api.job.rewindSessionBlocked"),
            }), 409
        try:
            db.execute(
                "INSERT INTO chat_jobs "
                "(id, chat_id, status, owner_pid, runner, runtime_generation, model) "
                "VALUES (?, ?, 'running', ?, ?, ?, ?)",
                (
                    job_id, chat_id, self.process_id, runner, runtime_generation,
                    getattr(args, "model", None),
                ),
            )
            self._track_title(
                db, chat_id, data.get("message"), data.get("opens_chat") is True,
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            self.cleanup_job_files(attachments)
            existing = db.execute(
                "SELECT chat_id FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()
            if existing:
                return ServicePayload({
                    "job_id": job_id, "chat_id": existing["chat_id"],
                }), 202
            return ServicePayload({
                "error": localized_message("job.chat.alreadyRunning"),
                "chat_id": chat_id,
            }), 409
        if not self.launch_worker(job_id, chat_id, events, attachments, args):
            return ServicePayload({
                "error": localized_message("job.start_failed"),
            }), 500
        return ServicePayload({"job_id": job_id, "chat_id": chat_id}), 202

    @staticmethod
    def _track_title(db, chat_id, message, opens_chat=False):
        if not isinstance(message, str):
            return
        if is_badge_command(message):
            if opens_chat:
                db.execute(
                    "UPDATE chats SET pending_title = '' WHERE id = ?", (chat_id,),
                )
            return
        title = message_title(message)
        if title:
            db.execute(
                "UPDATE chats SET pending_title = ? "
                "WHERE id = ? AND pending_title IS NOT NULL",
                (title, chat_id),
            )

    def _apply_pending_title(self, chat_id):
        with self.database_scope():
            db = self.get_db()
            row = db.execute(
                "SELECT provider, pending_title FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
            if not row or not row["pending_title"]:
                return
            # One attempt only: a failed rename keeps the current title.
            db.execute(
                "UPDATE chats SET pending_title = NULL WHERE id = ?", (chat_id,),
            )
            db.commit()
            module = self.provider_registry.module(row["provider"])
            if module and self.provider_supports(row["provider"], "rename"):
                module.rename(chat_id, row["pending_title"])

    def queue_module(self, provider):
        """Module preparing its own queued requests; None for the Copilot runner."""
        if provider in self.copilot_providers:
            return None
        module = self.provider_registry.module(provider)
        return module if module and module.supports("queue") else None

    def dispatch_next_queued_chat(self, chat_id):
        with self.database_scope():
            db = self.get_db()
            try:
                db.execute("BEGIN IMMEDIATE")
                provider = self.chat_provider(db, chat_id)
                queue_module = self.queue_module(provider)
                if provider not in self.copilot_providers and queue_module is None:
                    db.rollback()
                    return
                if self.provider_disabled_error(db, provider):
                    db.execute(
                        "UPDATE chat_queue SET status = 'paused', updated_at = ? "
                        "WHERE chat_id = ? AND status = 'queued'",
                        (self.clock(), chat_id),
                    )
                    db.commit()
                    return
                if db.execute(
                    "SELECT 1 FROM chat_rewind_operations WHERE chat_id = ? "
                    "AND status IN ('prepared', 'running', 'uncertain') LIMIT 1",
                    (chat_id,),
                ).fetchone():
                    db.rollback()
                    return
                if db.execute(
                    "SELECT 1 FROM chat_jobs WHERE chat_id = ? AND status = 'running'",
                    (chat_id,),
                ).fetchone():
                    db.rollback()
                    return
                # The queue resumes when the plan is approved or cancelled.
                if queue_module and db.execute(
                    "SELECT 1 FROM chats WHERE id = ? AND pending_plan IS NOT NULL",
                    (chat_id,),
                ).fetchone():
                    db.rollback()
                    return
                item = db.execute(
                    "SELECT * FROM chat_queue WHERE chat_id = ? AND status = 'queued' "
                    "ORDER BY sequence LIMIT 1",
                    (chat_id,),
                ).fetchone()
                if not item:
                    db.commit()
                    return
                updated = db.execute(
                    "UPDATE chat_queue SET status = 'dispatching', owner_pid = ?, "
                    "updated_at = ? WHERE id = ? AND status = 'queued'",
                    (self.process_id, self.clock(), item["id"]),
                )
                if not updated.rowcount:
                    db.rollback()
                    return
                db.execute(
                    "INSERT INTO chat_jobs "
                    "(id, chat_id, status, owner_pid, runner, runtime_generation, model) "
                    "VALUES (?, ?, 'running', ?, ?, ?, ?)",
                    (
                        item["id"], chat_id, self.process_id,
                        queue_module.runner_id if queue_module else "sdk",
                        queue_module.generation if queue_module
                        else self.runtime_for("sdk").generation,
                        json.loads(item["request_json"])["model"],
                    ),
                )
                self._track_title(db, chat_id, item["content"])
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                return

            saved = json.loads(item["request_json"])
            if queue_module:
                async def module_events(job_id):
                    request = await asyncio.to_thread(
                        queue_module.queued_request, chat_id, saved,
                    )
                    async with aclosing(queue_module.stream_async(
                        request, item["content"], job_id=job_id,
                    )) as stream:
                        async for event in stream:
                            yield event

                self.launch_worker(
                    item["id"], chat_id, module_events, queue_id=item["id"],
                )
                self.publish_current_job(item["id"])
                return
            args = self.sdk_chat_request(
                chat_id=chat_id, is_new=False, model=saved["model"],
                permissions=tuple(saved["permissions"]), attachments=(),
                tools=tuple(saved["tools"]), servers=saved["servers"], plan=False,
                working_directory=saved["working_directory"],
                mode=saved.get("mode", "agent"), delivery_mode="enqueue",
                auto_tier=saved.get("auto_tier"),
                reasoning_effort=saved.get("reasoning_effort"),
            )

            module = self.provider_registry.module("copilot")

            async def events(job_id):
                if module is None:
                    raise RuntimeError("modulo Copilot non disponibile")
                async with aclosing(module.stream_async(
                    provider, args, item["content"], chat_id, args.model, False,
                    (), job_id=job_id, auto_model=args.model == "auto",
                )) as stream:
                    async for event in stream:
                        yield event

            self.launch_worker(
                item["id"], chat_id, events, args=args, queue_id=item["id"],
            )
            self.publish_current_job(item["id"])

    def refresh_job(self, db, job_id):
        row = db.execute("SELECT * FROM chat_jobs WHERE id = ?", (job_id,)).fetchone()
        if row and row["status"] == "running":
            module = self.provider_registry.module(row["runner"])
            runtime = self.runtime_for(row["runner"])
            current_generation = (
                module.generation if module else
                runtime.generation if runtime is not None else None
            )
            runtime_lost = (
                current_generation is not None and row["runtime_generation"]
                and row["runtime_generation"] != current_generation
            )
            try:
                if runtime_lost or not self.process_exists(row["owner_pid"]):
                    raise ProcessLookupError
            except ProcessLookupError:
                result = interrupted_job_result(row["chat_id"])
                self.logger.warning("Lavoro Copilot interrotto: %s", job_id)
                db.execute(
                    "UPDATE chat_jobs SET status = 'error', result = ? WHERE id = ?",
                    (json.dumps(result), job_id),
                )
                db.execute(
                    "UPDATE job_interactions SET status = 'interrupted', updated_at = ? "
                    "WHERE job_id = ? AND status IN ('pending', 'resolving')",
                    (self.clock(), job_id),
                )
                db.commit()
                row = db.execute(
                    "SELECT * FROM chat_jobs WHERE id = ?", (job_id,),
                ).fetchone()
            except PermissionError:
                pass
        return row

    @staticmethod
    def interaction_payload(row):
        return {
            key: json.loads(row[key])
            if key in {"payload", "decision"} and row[key] else row[key]
            for key in (
                "id", "chat_id", "job_id", "sdk_id", "kind", "payload", "status",
                "expires_at", "decision", "delivered_at", "confirmed_at",
            )
        }

    @staticmethod
    def queue_payload(row):
        return {
            key: row[key] for key in (
                "id", "chat_id", "content", "status", "message_id",
                "created_at", "updated_at",
            )
        }

    def list_queue(self, chat_id):
        if not self.valid_session_id(chat_id):
            return ServicePayload({
                "error": localized_message("api.queue.invalidSession"),
            }), 400
        rows = self.get_db().execute(
            "SELECT id, chat_id, content, status, message_id, created_at, updated_at "
            "FROM chat_queue WHERE chat_id = ? ORDER BY sequence",
            (chat_id,),
        ).fetchall()
        response = ServicePayload({"items": [self.queue_payload(row) for row in rows]})
        response.no_store = True
        return response

    def enqueue(self, chat_id, data):
        db = self.get_db()
        if not self.valid_session_id(chat_id):
            return ServicePayload({
                "error": localized_message("api.queue.invalidSession"),
            }), 400
        provider = self.chat_provider(db, chat_id)
        queue_module = self.queue_module(provider)
        if provider not in self.copilot_providers and queue_module is None:
            return ServicePayload({
                "error": localized_message("api.queue.sdkOnly"),
            }), 409
        error = self.provider_disabled_error(db, provider)
        if error:
            return error
        request_id = data.get("request_id") if isinstance(data, dict) else None
        content = data.get("text") if isinstance(data, dict) else None
        if (
            not self.valid_session_id(request_id) or not isinstance(content, str)
            or not content.strip() or len(content) > self.active_message_limit
            or "\x00" in content
        ):
            return ServicePayload({
                "error": localized_message("api.queue.invalidMessage"),
            }), 400
        content = content.strip()
        if ImageCommand.parse(content):
            return ServicePayload({"error": localized_message("chat.image.command.busy")}), 409
        active = self.running_job(
            db, chat_id, lambda job_id: self.refresh_job(db, job_id),
        )
        if not active:
            return ServicePayload({
                "error": localized_message("api.queue.activeJobRequired"),
            }), 409
        existing = db.execute(
            "SELECT * FROM chat_queue WHERE id = ?", (request_id,),
        ).fetchone()
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if existing:
            existing_digest = hashlib.sha256(
                existing["content"].encode("utf-8")
            ).hexdigest()
            if existing["chat_id"] != chat_id or existing_digest != digest:
                return ServicePayload({
                    "error": localized_message(
                        "api.queue.requestIdMessageConflict",
                    ),
                }), 409
            return ServicePayload(self.queue_payload(existing)), 200
        db.execute("BEGIN IMMEDIATE")
        try:
            error = self.provider_disabled_error(db, provider)
            if error:
                db.rollback()
                return error
            active_job = db.execute(
                "SELECT runner, model FROM chat_jobs WHERE id = ? AND chat_id = ? "
                "AND status = 'running' AND abort_state = 'none'", (active["id"], chat_id),
            ).fetchone()
            if not active_job:
                db.rollback()
                return ServicePayload({
                    "error": localized_message("api.queue.jobEnded"),
                }), 409
            if active_job["runner"] != (queue_module.runner_id if queue_module else "sdk"):
                db.rollback()
                return ServicePayload({
                    "error": localized_message("api.queue.sdkOnly"),
                }), 409
            existing = db.execute(
                "SELECT * FROM chat_queue WHERE id = ?", (request_id,),
            ).fetchone()
            if existing:
                db.rollback()
                existing_digest = hashlib.sha256(
                    existing["content"].encode("utf-8")
                ).hexdigest()
                if existing["chat_id"] != chat_id or existing_digest != digest:
                    return ServicePayload({
                        "error": localized_message(
                            "api.queue.requestIdDataConflict",
                        ),
                    }), 409
                return ServicePayload(self.queue_payload(existing)), 200
            chat = db.execute(
                "SELECT permissions, tool_permissions, working_directory, mode, auto_tier, "
                "reasoning_effort FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
            if not chat:
                db.rollback()
                return ServicePayload({
                    "error": localized_message("api.chat.notFound"),
                }), 404
            if db.execute(
                "SELECT 1 FROM job_interactions WHERE job_id = ? "
                "AND status IN ('pending', 'resolving')", (active["id"],),
            ).fetchone():
                db.rollback()
                return ServicePayload({
                    "error": localized_message(
                        "api.queue.pendingInteraction",
                    ),
                }), 409
            pending_count = db.execute(
                "SELECT COUNT(*) FROM chat_queue WHERE chat_id = ? "
                "AND status IN ('queued', 'paused', 'dispatching', 'uncertain')",
                (chat_id,),
            ).fetchone()[0]
            if pending_count >= self.queue_limit:
                db.rollback()
                return ServicePayload({
                    "error": localized_message(
                        "api.queue.full", {"maximum": self.queue_limit},
                    ),
                }), 409
            model = active_job["model"] or "auto"
            if queue_module:
                settings = queue_module.queue_settings(db, chat_id, model)
            else:
                saved_args = self.chat_args(
                    chat_id, False, model,
                    json.loads(chat["permissions"]), (), json.loads(chat["tool_permissions"]),
                    self.selected_mcp_servers(db, chat_id), False,
                    working_directory=chat["working_directory"],
                    mode=chat["mode"], auto_tier=chat["auto_tier"],
                    reasoning_effort=chat["reasoning_effort"],
                )
                settings = {
                    "model": saved_args.model, "permissions": saved_args.permissions,
                    "tools": saved_args.tools, "servers": saved_args.servers,
                    "working_directory": saved_args.working_directory,
                    "mode": saved_args.mode, "auto_tier": saved_args.auto_tier,
                    "reasoning_effort": saved_args.reasoning_effort,
                }
            now = self.clock()
            db.execute(
                "INSERT INTO chat_queue "
                "(sequence, id, chat_id, content, request_json, status, owner_pid, "
                "created_at, updated_at) "
                "VALUES ((SELECT COALESCE(MAX(sequence), 0) + 1 FROM chat_queue), "
                "?, ?, ?, ?, 'queued', ?, ?, ?)",
                (request_id, chat_id, content, json.dumps(settings),
                 self.process_id, now, now),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            existing = db.execute(
                "SELECT * FROM chat_queue WHERE id = ?", (request_id,),
            ).fetchone()
            if existing and existing["chat_id"] == chat_id and existing["content"] == content:
                return ServicePayload(self.queue_payload(existing)), 200
            return ServicePayload({
                "error": localized_message("api.queue.requestIdRegistered"),
            }), 409
        except BaseException:
            db.rollback()
            raise
        response = ServicePayload(self.queue_payload(db.execute(
            "SELECT id, chat_id, content, status, message_id, created_at, updated_at "
            "FROM chat_queue WHERE id = ?", (request_id,),
        ).fetchone()))
        response.no_store = True
        return response, 202

    def cancel_queue_item(self, chat_id, item_id):
        if not self.valid_session_id(chat_id) or not self.valid_session_id(item_id):
            return ServicePayload({
                "error": localized_message("api.queue.invalidId"),
            }), 400
        db = self.get_db()
        row = db.execute(
            "SELECT * FROM chat_queue WHERE id = ? AND chat_id = ?",
            (item_id, chat_id),
        ).fetchone()
        if not row:
            return ServicePayload({
                "error": localized_message("api.queue.itemNotFound"),
            }), 404
        if row["status"] == "cancelled":
            response = ServicePayload(self.queue_payload(row))
            response.no_store = True
            return response, 200
        if row["status"] not in {"queued", "paused"}:
            return ServicePayload({
                "error": localized_message("api.queue.itemAlreadyDelivered"),
            }), 409
        updated = db.execute(
            "UPDATE chat_queue SET status = 'cancelled', updated_at = ? "
            "WHERE id = ? AND status IN ('queued', 'paused')",
            (self.clock(), item_id),
        )
        if not updated.rowcount:
            db.rollback()
            return ServicePayload({
                "error": localized_message("api.queue.itemAlreadyDelivered"),
            }), 409
        db.commit()
        response = ServicePayload(self.queue_payload(db.execute(
            "SELECT id, chat_id, content, status, message_id, created_at, updated_at "
            "FROM chat_queue WHERE id = ?", (item_id,),
        ).fetchone()))
        response.no_store = True
        return response

    def resume_queue_item(self, chat_id, item_id):
        if not self.valid_session_id(chat_id) or not self.valid_session_id(item_id):
            return ServicePayload({
                "error": localized_message("api.queue.invalidId"),
            }), 400
        db = self.get_db()
        db.execute("BEGIN IMMEDIATE")
        error = self.provider_disabled_error(db, self.chat_provider(db, chat_id))
        if error:
            db.rollback()
            return error
        row = db.execute(
            "SELECT id, status FROM chat_queue WHERE id = ? AND chat_id = ? "
            "AND status IN ('paused', 'queued')", (item_id, chat_id),
        ).fetchone()
        if not row:
            db.rollback()
            return ServicePayload({
                "error": localized_message("api.queue.pausedItemNotFound"),
            }), 404
        if row["status"] == "queued":
            db.rollback()
            return ServicePayload({"id": item_id, "status": "queued"}), 200
        earlier = db.execute(
            "SELECT 1 FROM chat_queue WHERE chat_id = ? AND sequence < "
            "(SELECT sequence FROM chat_queue WHERE id = ?) "
            "AND status IN ('queued', 'paused', 'dispatching', 'uncertain') LIMIT 1",
            (chat_id, item_id),
        ).fetchone()
        if earlier:
            db.rollback()
            return ServicePayload({
                "error": localized_message("api.queue.previousPending"),
            }), 409
        db.execute(
            "UPDATE chat_queue SET status = 'queued', owner_pid = ?, updated_at = ? "
            "WHERE id = ? AND status = 'paused'",
            (self.process_id, self.clock(), item_id),
        )
        db.commit()
        if not self.running_job(
            db, chat_id, lambda job_id: self.refresh_job(db, job_id),
        ):
            self.dispatch_queued_callback(chat_id)
        response = ServicePayload({"id": item_id, "status": "queued"})
        response.no_store = True
        return response, 202

    def validate_interaction_decision(self, row, data, *, has_attachments=False):
        if not isinstance(data, dict) or row["kind"] != "question":
            return None
        action = data.get("action")
        if action == "cancel":
            if has_attachments:
                return None
            return {"action": action}
        payload = json.loads(row["payload"])
        answer, freeform = data.get("answer"), data.get("freeform")
        if payload.get("multi_select") and isinstance(answer, list):
            if (
                action != "answer" or freeform is not False or not answer
                or any(not isinstance(item, str) or item not in payload["choices"] for item in answer)
                or len(answer) != len(set(answer))
            ):
                return None
            return {"action": action, "answer": answer, "freeform": False}
        if (
            action != "answer" or not isinstance(answer, str)
            or (not answer.strip() and not has_attachments)
            or len(answer) > self.interaction_text_limit
            or not isinstance(freeform, bool)
        ):
            return None
        if has_attachments and not freeform:
            return None
        if freeform and not payload["allow_freeform"]:
            return None
        if not freeform and answer not in payload["choices"]:
            return None
        return {"action": action, "answer": answer, "freeform": freeform}

    @staticmethod
    def valid_interaction_attachments(row, attachments):
        if not attachments:
            return True
        payload = json.loads(row["payload"])
        constraints = payload.get("image_attachment_constraints")
        if not isinstance(constraints, dict):
            return False
        allowed_mime_types = constraints.get("allowed_mime_types")
        max_bytes_per_image = constraints.get("max_bytes_per_image")
        max_count = constraints.get("max_count")
        if (
            not isinstance(allowed_mime_types, list)
            or not isinstance(max_bytes_per_image, int)
            or isinstance(max_bytes_per_image, bool)
            or max_bytes_per_image < 1
            or not isinstance(max_count, int)
            or isinstance(max_count, bool)
            or max_count < 1
            or len(attachments) > max_count
        ):
            return False
        return all(
            isinstance(attachment, dict)
            and attachment.get("type") == "image"
            and attachment.get("mimeType") in allowed_mime_types
            and isinstance(attachment.get("data"), bytes)
            and 0 < len(attachment["data"]) <= max_bytes_per_image
            and isinstance(attachment.get("displayName"), str)
            for attachment in attachments
        )

    async def resolve_sdk_interaction(
        self, job_id, interaction_id, data, sdk_manager, attachments=(),
    ):
        turn = getattr(sdk_manager, "interaction_turns", sdk_manager.turns).get(job_id)
        if turn is not None:
            async with turn.resolution_lock:
                return await self._resolve_sdk_interaction(
                    job_id, interaction_id, data, sdk_manager, attachments,
                )
        return await self._resolve_sdk_interaction(
            job_id, interaction_id, data, sdk_manager, attachments,
        )

    async def _resolve_sdk_interaction(
        self, job_id, interaction_id, data, sdk_manager, attachments=(),
    ):
        def read(db):
            row = db.execute(
                "SELECT * FROM job_interactions WHERE id = ? AND job_id = ?",
                (interaction_id, job_id),
            ).fetchone()
            job = db.execute(
                "SELECT * FROM chat_jobs WHERE id = ?", (job_id,),
            ).fetchone()
            return (dict(row) if row else None, dict(job) if job else None)

        row, job = await self.run_db(read)
        if not row:
            return {"error": localized_message("api.interaction.notFound")}, 404
        if not self.valid_interaction_attachments(row, attachments):
            return {
                "error": localized_message(
                    "api.interaction.attachmentsUnsupported",
                ),
            }, 400
        decision = self.validate_interaction_decision(
            row, data, has_attachments=bool(attachments),
        )
        if decision is None:
            return {"error": localized_message("api.interaction.invalidDecision")}, 400
        turn = getattr(sdk_manager, "interaction_turns", sdk_manager.turns).get(job_id)
        if row["status"] == "expired":
            return {
                "error": localized_message("api.interaction.expired"),
                "code": "interaction_expired",
            }, 410
        if row["status"] == "resolved":
            if json.loads(row["decision"]) == decision:
                return self.interaction_payload(row), 200
            return {
                "error": localized_message("api.interaction.differentDecision"),
            }, 409
        if row["status"] == "cancelled":
            if json.loads(row["decision"]) == decision:
                return self.interaction_payload(row), 200
            return {"error": localized_message("api.interaction.cancelled")}, 409
        if (
            not turn or turn.closed or turn.failure or not job
            or job["status"] != "running" or row["chat_id"] != job["chat_id"]
            or row["generation"] != sdk_manager.generation
            or job["runtime_generation"] != row["generation"]
        ):
            def mark_interrupted(db):
                db.execute(
                    "UPDATE job_interactions SET status = 'interrupted', updated_at = ? "
                    "WHERE id = ? AND status IN ('pending', 'resolving')",
                    (self.clock(), interaction_id),
                )
            await self.run_db(mark_interrupted)
            return {
                "error": localized_message("api.runtime.unavailable"),
                "code": "runtime_lost",
            }, 409
        if row["status"] == "resolving":
            if json.loads(row["decision"]) == decision:
                return self.interaction_payload(row), 200
            return {
                "error": localized_message("api.interaction.decisionRecorded"),
            }, 409
        waiter = turn.waiters.get(interaction_id)
        if row["status"] != "pending" or not waiter or waiter[0].done():
            return {
                "error": localized_message("api.interaction.callbackUnavailable"),
                "code": "runtime_lost",
            }, 409
        turn.account_time()
        if self.monotonic() >= waiter[1] or turn.human_seconds >= self.human_job_timeout:
            await turn.update(interaction_id, "expired")
            turn.fail("Richiesta scaduta: elaborazione SDK interrotta")
            return {
                "error": localized_message("api.interaction.expired"),
                "code": "interaction_expired",
            }, 410
        status = "cancelled" if decision["action"] == "cancel" else "resolving"

        def record_decision(db):
            updated = db.execute(
                "UPDATE job_interactions SET status = ?, decision = ?, updated_at = ? "
                "WHERE id = ? AND status = 'pending' AND EXISTS "
                "(SELECT 1 FROM chat_jobs WHERE id = ? AND status = 'running' "
                "AND runtime_generation = ?)",
                (status, json.dumps(decision), self.clock(), interaction_id,
                 job_id, row["generation"]),
            )
            saved = db.execute(
                "SELECT * FROM job_interactions WHERE id = ?", (interaction_id,),
            ).fetchone()
            return updated.rowcount, dict(saved) if saved else None

        updated, saved = await self.run_db(record_decision)
        if not updated:
            return {
                "error": localized_message("api.interaction.decisionRecorded"),
            }, 409
        if turn.closed or turn.waiters.get(interaction_id) != waiter or waiter[0].done():
            return {
                "error": localized_message("api.interaction.deliveryUnconfirmed"),
                "code": "delivery_uncertain",
            }, 503
        if status == "cancelled":
            turn.fail("Domanda annullata dall'utente: elaborazione SDK interrotta")
        waiter[0].set_result({
            **decision,
            **({"attachments": attachments} if attachments else {}),
        })
        return self.interaction_payload(saved), 200

    def resolve_interaction_request(self, job_id, interaction_id, data, attachments=()):
        row = self.refresh_job(self.get_db(), job_id)
        if row is None:
            return ServicePayload({
                "error": localized_message("api.job.notFound"),
            }), 404
        sdk_manager = self.runtime_for(row["runner"])
        if not sdk_manager or not sdk_manager.loop or sdk_manager.closing:
            return ServicePayload({
                "error": localized_message("api.runtime.sdkUnavailable"),
                "code": "delivery_uncertain",
            }), 503
        try:
            result, status = sdk_manager.run(
                lambda: self.resolve_sdk_interaction(
                    job_id, interaction_id, data, sdk_manager, attachments,
                ),
                timeout=5,
            )
        except TimeoutError:
            self.logger.error(
                "Consegna decisione SDK non confermata: %s", interaction_id,
            )
            return ServicePayload({
                "error": localized_message(
                    "api.interaction.deliveryUnconfirmed",
                ),
                "code": "delivery_uncertain",
            }), 503
        response = ServicePayload(result)
        response.no_store = True
        return response, status

    def steer_job(self, job_id, data):
        if not self.valid_session_id(job_id):
            return ServicePayload({
                "error": localized_message("api.job.invalidId"),
            }), 400
        if not isinstance(data, dict):
            return ServicePayload({
                "error": localized_message("api.job.invalidRequest"),
            }), 400
        request_id, content = data.get("request_id"), data.get("text")
        if (
            not self.valid_session_id(request_id) or not isinstance(content, str)
            or not content.strip() or len(content) > self.active_message_limit
            or "\x00" in content
        ):
            return ServicePayload({
                "error": localized_message("api.job.invalidTextOrId"),
            }), 400
        content = content.strip()
        if ImageCommand.parse(content):
            return ServicePayload({"error": localized_message("chat.image.command.busy")}), 409
        row = self.refresh_job(self.get_db(), job_id)
        if row is None:
            return ServicePayload({
                "error": localized_message("api.job.notFound"),
            }), 404
        db = self.get_db()
        provider = self.chat_provider(db, row["chat_id"])
        if row["status"] != "running" or not self.provider_supports(provider, "steering"):
            return ServicePayload({
                "error": localized_message("api.job.steeringSdkOnly"),
            }), 409
        sdk_manager = self.runtime_for(row["runner"])
        error = self.provider_disabled_error(db, provider)
        if error:
            return error
        if row["abort_state"] != "none":
            return ServicePayload({
                "error": localized_message("api.job.abortUncertain"),
            }), 409
        if db.execute(
            "SELECT 1 FROM job_interactions WHERE job_id = ? "
            "AND status IN ('pending', 'resolving')", (job_id,),
        ).fetchone():
            return ServicePayload({
                "error": localized_message("api.job.pendingInteraction"),
            }), 409
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        existing = db.execute(
            "SELECT * FROM job_steers WHERE id = ?", (request_id,),
        ).fetchone()
        if existing:
            if existing["job_id"] != job_id or existing["content_hash"] != digest:
                return ServicePayload({
                    "error": localized_message("api.job.requestIdConflict"),
                }), 409
            response = ServicePayload({
                "id": existing["id"], "status": existing["status"],
                "message_id": existing["sdk_id"],
            })
            response.no_store = True
            return response, (
                200 if existing["status"] in {"sent", "observed"} else 202
            )
        module = self.provider_registry.module(provider)
        if module and module.supports_operation("steering_ready"):
            ready = module.steering_ready(job_id)
        else:
            turn = sdk_manager.turns.get(job_id)
            ready = turn and not turn.closed and not turn.abort_requested
        if not ready:
            return ServicePayload({
                "error": localized_message("api.job.sdkNoLongerActive"),
            }), 409
        now = self.clock()
        try:
            db.execute(
                "INSERT INTO job_steers "
                "(id, chat_id, job_id, content_hash, status, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, 'sending', ?, ?)",
                (request_id, row["chat_id"], job_id, digest, now, now),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            return ServicePayload({
                "error": localized_message("api.job.requestAlreadyRegistered"),
            }), 409

        def mark_uncertain():
            db.execute(
                "UPDATE job_steers SET status = 'uncertain', updated_at = ? "
                "WHERE id = ? AND status = 'sending'",
                (self.clock(), request_id),
            )
            db.commit()

        if not sdk_manager.loop or sdk_manager.closing:
            mark_uncertain()
            return ServicePayload({
                "error": localized_message("api.job.runtimeUncertainNoRetry"),
            }), 503
        try:
            if module is None:
                raise LocalizedRuntimeError("api.runtime.sdkUnavailable")
            sdk_id = sdk_manager.run(
                lambda: module.call("steer_turn", job_id, request_id, content),
                timeout=self.steering_timeout,
            )
        except TimeoutError:
            mark_uncertain()
            self.logger.warning("ACK steering SDK incerto: %s", request_id)
            return ServicePayload({
                "error": localized_message("api.job.outcomeUncertainNoRetry"),
                "id": request_id, "status": "uncertain",
            }), 503
        except (RuntimeError, OSError) as exc:
            mark_uncertain()
            self.logger.warning(
                "Steering SDK non riuscito per %s: %s", request_id, exc,
            )
            return ServicePayload({
                "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                "id": request_id, "status": "uncertain",
            }), 503
        response = ServicePayload({
            "id": request_id, "status": "sent", "message_id": sdk_id,
        })
        response.no_store = True
        return response, 202

    def abort_job(self, job_id):
        if not self.valid_session_id(job_id):
            return ServicePayload({
                "error": localized_message("api.job.invalidId"),
            }), 400
        row = self.refresh_job(self.get_db(), job_id)
        if row is None:
            return ServicePayload({
                "error": localized_message("api.job.notFound"),
            }), 404
        if row["status"] == "cancelled":
            return ServicePayload({
                "status": "cancelled", "abort_state": row["abort_state"],
            })
        if row["status"] != "running":
            return ServicePayload({
                "error": localized_message("api.job.notActive"),
            }), 409
        module = self.provider_registry.module(row["runner"])
        if module and self.provider_supports(row["runner"], "abort"):
            status, result = module.abort(job_id, row, self.get_db())
            response = ServicePayload(result)
            response.no_store = True
            return response, status
        if row["runner"] != "sdk":
            return ServicePayload({
                "error": localized_message("api.job.abortSdkOnly"),
            }), 409
        if row["abort_state"] in {"requested", "uncertain"}:
            return ServicePayload({
                "status": "running", "abort_state": row["abort_state"],
            }), 202
        sdk_manager = self.runtime_for("sdk")
        if not sdk_manager.loop or sdk_manager.closing:
            sdk_manager.blocked_sessions.add(row["chat_id"])
            db = self.get_db()
            db.execute(
                "UPDATE chat_jobs SET abort_state = 'uncertain' WHERE id = ? "
                "AND status = 'running'",
                (job_id,),
            )
            db.commit()
            return ServicePayload({
                "error": localized_message("api.runtime.sdkUnavailable"),
                "abort_state": "uncertain",
            }), 503
        try:
            module = self.provider_registry.module("copilot")
            if module is None:
                raise LocalizedRuntimeError("api.statistics.copilotUnavailable")
            sdk_manager.run(
                lambda: module.abort_turn(job_id),
                timeout=self.abort_confirmation_timeout,
            )
        except TimeoutError:
            self.logger.warning("ACK abort SDK incerto: %s", job_id)
            with self.database_scope():
                db = self.get_db()
                db.execute(
                    "UPDATE chat_jobs SET abort_state = 'uncertain' WHERE id = ?",
                    (job_id,),
                )
                db.commit()
            return ServicePayload({
                "status": "running", "abort_state": "uncertain",
                "error": localized_message("api.job.abortUnconfirmedNoRetry"),
            }), 503
        except (RuntimeError, OSError) as exc:
            self.logger.warning("Abort SDK non riuscito per %s: %s", job_id, exc)
            sdk_manager.blocked_sessions.add(row["chat_id"])
            db = self.get_db()
            db.execute(
                "UPDATE chat_jobs SET abort_state = 'uncertain' WHERE id = ? "
                "AND status = 'running'",
                (job_id,),
            )
            db.commit()
            return ServicePayload({
                "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
                "abort_state": "uncertain",
            }), 503
        updated = self.get_db().execute(
            "SELECT status, abort_state FROM chat_jobs WHERE id = ?", (job_id,),
        ).fetchone()
        response = ServicePayload({
            "status": updated["status"], "abort_state": updated["abort_state"],
        })
        response.no_store = True
        return response, 202
