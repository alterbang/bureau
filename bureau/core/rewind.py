"""Persistent state and shared checks for rewind operations."""

import hashlib
import json
import sqlite3
import uuid
from contextlib import ExitStack

from .service_result import ServicePayload, localized_message


class RewindService:
    """Manages metadata, checks, and payloads for rewind operations."""

    def __init__(
        self, *, logger, provider_registry, provider_supports, valid_session_id,
        run_sdk_operation, get_db, running_chat_job, session_is_running,
        session_state_dir, sdk_runtime, job_runtime, message_timestamp,
        normalize_timestamp, event_id_pattern, clock,
        git_service=None, service_control=None,
        service_instance_id=None, process_id=None, capture_usage_exclusions=None,
        preview_ttl=300,
        uncertain_exception=RuntimeError, busy_exception=RuntimeError,
    ):
        self.logger = logger
        self.provider_registry = provider_registry
        self.provider_supports = provider_supports
        self.valid_session_id = valid_session_id
        self.run_sdk_operation = run_sdk_operation
        self.get_db = get_db
        self.running_chat_job = running_chat_job
        self.session_is_running = session_is_running
        self.session_state_dir = session_state_dir
        self.sdk_runtime = sdk_runtime
        self.job_runtime = job_runtime
        self.message_timestamp = message_timestamp
        self.normalize_timestamp = normalize_timestamp
        self.event_id_pattern = event_id_pattern
        self.clock = clock
        self.git_service = git_service
        self.service_control = service_control
        self.service_instance_id = service_instance_id
        self.process_id = process_id
        self.capture_usage_exclusions = capture_usage_exclusions
        self.preview_ttl = preview_ttl
        self.uncertain_exception = uncertain_exception
        self.busy_exception = busy_exception

    def copilot_module(self):
        module = self.provider_registry.module("copilot")
        if module is None:
            raise RuntimeError("modulo Copilot non disponibile")
        return module

    def chat_module(self, chat_id):
        row = self.get_db().execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        module = self.provider_registry.module(row["provider"] if row else "copilot")
        if module is None:
            raise RuntimeError("modulo provider della chat non disponibile")
        return module

    @staticmethod
    def point_payload(point):
        return {
            "event_id": point.event_id,
            "timestamp": point.timestamp,
            "user_message": point.user_message,
            "can_restore_files": point.can_restore_files,
            "turn_changed_files": point.turn_changed_files,
            "file_count": point.file_count,
            "lines_added": point.lines_added,
            "lines_removed": point.lines_removed,
        }

    def points_payload(self, result):
        points = [
            self.point_payload(point)
            for point in result.points
            if (
                not point.is_autopilot_continuation
                and isinstance(point.user_message, str)
                and self.event_id_pattern.fullmatch(point.event_id)
            )
        ]
        snapshot = {
            "file_change_tracking_enabled": result.file_change_tracking_enabled,
            "unavailable_reason": (
                result.unavailable_reason.value if result.unavailable_reason else None
            ),
            "points": points,
        }
        digest = hashlib.sha256(json.dumps(
            snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        return snapshot, digest

    @staticmethod
    def file_preview_payload(result):
        files = [{
            "path": item.path,
            "change_type": item.change_type.value,
            "lines_added": item.lines_added,
            "lines_removed": item.lines_removed,
        } for item in result.files]
        payload = {
            "available": result.available,
            "file_count": result.file_count,
            "files": files,
            "reason": result.reason.value if result.reason else None,
        }
        digest = hashlib.sha256(json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        return payload, digest

    def local_chat(self, chat_id, db=None):
        if not self.valid_session_id(chat_id):
            return None, {
                "error": localized_message("api.rewind.invalidChatId"),
            }, 400
        db = db or self.get_db()
        chat = db.execute(
            "SELECT provider, pending_plan, working_directory FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        if chat and not self.provider_supports(chat["provider"], "rewind"):
            definition = self.provider_registry.definition(chat["provider"])
            if definition:
                return None, {
                    "error": localized_message(
                        "api.rewind.providerUnsupported",
                        {"provider": definition.label},
                    ),
                }, 409
        selected = self.provider_registry.module(chat["provider"]) if chat else None
        if selected and selected.supports("rewind_fork"):
            return chat_id, None, None
        module = self.provider_registry.module("copilot")
        if module is None:
            return None, {
                "error": localized_message("api.rewind.copilotUnavailable"),
            }, 503
        native_chat = module.read_native_chat(chat_id, include_messages=False)
        if native_chat is None:
            return None, {
                "error": localized_message("api.rewind.localSessionNotFound"),
            }, 404
        module.ensure_chat_import(db, native_chat)
        db.commit()
        return chat_id, None, None

    def current_points(self, chat_id):
        row = self.get_db().execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        module = self.provider_registry.module(row["provider"]) if row else None
        if module and module.supports("rewind_fork"):
            result = module.rewind_points(chat_id)
            snapshot = {
                "file_change_tracking_enabled": False, "unavailable_reason": None,
                "points": result["points"], "history_revision": result["history_revision"],
                "fork": True,
            }
            digest = hashlib.sha256(json.dumps(
                snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            return snapshot, digest
        module = self.copilot_module()
        result = self.run_sdk_operation(
            lambda: module.list_rewind_points(chat_id),
            timeout=35,
        )
        return self.points_payload(result)

    def state_error(self, chat_id, db=None):
        db = db or self.get_db()
        chat = db.execute(
            "SELECT pending_plan, provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if not chat:
            return localized_message("api.chat.notFound")
        operation = db.execute(
            "SELECT status FROM chat_rewind_operations WHERE chat_id = ? "
            "AND status IN ('prepared', 'running', 'uncertain') LIMIT 1",
            (chat_id,),
        ).fetchone()
        if operation:
            if operation["status"] == "uncertain":
                return localized_message("api.rewind.outcomeUncertain")
            return localized_message("api.rewind.alreadyRunning")
        if self.running_chat_job(chat_id):
            return localized_message("api.rewind.waitForJob")
        if chat["pending_plan"]:
            return localized_message("api.rewind.pendingPlan")
        if db.execute(
            "SELECT 1 FROM job_interactions WHERE chat_id = ? "
            "AND status IN ('pending', 'resolving') LIMIT 1",
            (chat_id,),
        ).fetchone():
            return localized_message("api.rewind.pendingQuestion")
        if db.execute(
            "SELECT 1 FROM job_steers WHERE chat_id = ? "
            "AND status IN ('sending', 'uncertain') LIMIT 1",
            (chat_id,),
        ).fetchone():
            return localized_message("api.rewind.pendingSteering")
        if db.execute(
            "SELECT 1 FROM chat_queue WHERE chat_id = ? "
            "AND status IN ('queued', 'paused', 'dispatching', 'uncertain') LIMIT 1",
            (chat_id,),
        ).fetchone():
            return localized_message("api.rewind.pendingQueue")
        module = self.provider_registry.module(chat["provider"])
        if module and module.supports("rewind_fork") and module.is_busy(chat_id):
            return localized_message("api.rewind.sessionBusy")
        sdk_runtime = self.sdk_runtime()
        if (
            (sdk_runtime is not None and chat_id in sdk_runtime.active)
            or (sdk_runtime is not None and chat_id in sdk_runtime.blocked_sessions)
            or self.session_is_running(self.session_state_dir / chat_id)
        ):
            return localized_message("api.rewind.sessionBusy")
        if self.job_runtime.has_direct_stream(chat_id):
            return localized_message("api.rewind.waitForStream")
        return None

    def operation_payload(self, row):
        try:
            result = json.loads(row["result"]) if row["result"] else None
        except json.JSONDecodeError:
            self.logger.error("Risultato rewind non valido: %s", row["request_id"])
            result = None
        error = row["error"]
        if error:
            try:
                decoded_error = json.loads(error)
            except (TypeError, json.JSONDecodeError):
                decoded_error = None
            if (
                isinstance(decoded_error, dict)
                and set(decoded_error) == {"$bureau_message", "parameters"}
            ):
                error = decoded_error
        return {
            "request_id": row["request_id"],
            "chat_id": row["chat_id"],
            "status": row["status"],
            "result": result,
            "error": error,
        }

    def store_operation(self, db, request_id, status, result=None, error=None):
        db.execute(
            "UPDATE chat_rewind_operations SET status = ?, result = ?, error = ?, "
            "updated_at = ? WHERE request_id = ?",
            (
                status, json.dumps(result, ensure_ascii=False)
                if result is not None else None,
                json.dumps(error, ensure_ascii=False)
                if isinstance(error, dict) else error,
                self.clock(), request_id,
            ),
        )
        db.commit()

    def reconcile_metadata(self, db, chat_id, reconciliation):
        db.execute("DELETE FROM native_session_cache WHERE session_id = ?", (chat_id,))
        surviving_timestamps = {
            self.normalize_timestamp(timestamp)
            for timestamp in reconciliation["assistant_timestamps"]
        }
        for row in db.execute(
            "SELECT message_ts FROM auto_model_responses WHERE chat_id = ?",
            (chat_id,),
        ).fetchall():
            if self.normalize_timestamp(row["message_ts"]) not in surviving_timestamps:
                db.execute(
                    "DELETE FROM auto_model_responses WHERE chat_id = ? AND message_ts = ?",
                    (chat_id, row["message_ts"]),
                )
        surviving_message_ids = reconciliation["message_ids"]
        removed_jobs = [
            row["id"] for row in db.execute(
                "SELECT id, sdk_message_id FROM chat_jobs "
                "WHERE chat_id = ? AND sdk_message_id IS NOT NULL",
                (chat_id,),
            ).fetchall()
            if row["sdk_message_id"] not in surviving_message_ids
        ]
        for job_id in removed_jobs:
            db.execute(
                "UPDATE chat_jobs SET status = 'rewound', progress = '{}', result = ? "
                "WHERE id = ? AND status != 'running'",
                (json.dumps({"type": "rewound", "chat_id": chat_id}), job_id),
            )
            db.execute("DELETE FROM job_interactions WHERE job_id = ?", (job_id,))
            db.execute("DELETE FROM job_steers WHERE job_id = ?", (job_id,))
        db.execute("DELETE FROM chat_rewind_previews WHERE chat_id = ?", (chat_id,))

    def get_points(self, chat_id):
        _, error, status = self.local_chat(chat_id)
        if error:
            return ServicePayload(error), status
        operation = self.get_db().execute(
            "SELECT status FROM chat_rewind_operations WHERE chat_id = ? "
            "AND status IN ('prepared', 'running', 'uncertain') LIMIT 1",
            (chat_id,),
        ).fetchone()
        if operation:
            return ServicePayload({
                "error": localized_message(
                    "api.rewind.outcomeUncertain"
                    if operation["status"] == "uncertain"
                    else "api.rewind.alreadyRunning"
                ),
            }), 409
        try:
            snapshot, digest = self.current_points(chat_id)
        except (OSError, RuntimeError, TimeoutError, ImportError):
            self.logger.exception("Impossibile leggere i punti rewind per %s", chat_id)
            return ServicePayload({
                "error": localized_message("api.rewind.pointsUnavailable"),
            }), 503
        response = ServicePayload({**snapshot, "revision": digest})
        response.no_store = True
        return response

    def valid_event_id(self, chat_id, event_id):
        if not isinstance(event_id, str):
            return False
        if self.event_id_pattern.fullmatch(event_id):
            return True
        row = self.get_db().execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        module = self.provider_registry.module(row["provider"]) if row else None
        return bool(module and module.supports_operation("valid_rewind_event_id")
                    and module.valid_rewind_event_id(event_id))

    def create_preview(self, chat_id, data):
        _, error, status = self.local_chat(chat_id)
        if error:
            return ServicePayload(error), status
        if (
            not isinstance(data, dict)
            or not self.valid_event_id(chat_id, data.get("event_id"))
            or not isinstance(data.get("mode"), str)
            or data.get("mode") not in {"conversation", "conversation-and-files"}
        ):
            return ServicePayload({
                "error": localized_message("api.rewind.invalidPointOrMode"),
            }), 400
        state_error = self.state_error(chat_id)
        if state_error:
            return ServicePayload({"error": state_error}), 409
        try:
            snapshot, points_digest = self.current_points(chat_id)
            point = next(
                (item for item in snapshot["points"]
                 if item["event_id"] == data["event_id"]),
                None,
            )
            if point is None:
                return ServicePayload({
                    "error": localized_message("api.rewind.pointUnavailable"),
                }), 409
            files = {
                "available": point["can_restore_files"], "file_count": 0,
                "files": [], "reason": None,
            }
            preview_digest = ""
            if data["mode"] == "conversation-and-files":
                if not point["can_restore_files"]:
                    return ServicePayload({
                        "error": localized_message(
                            "api.rewind.runtimeCannotRestoreFiles",
                        ),
                    }), 409
                module = self.chat_module(chat_id)
                preview_result = self.run_sdk_operation(
                    lambda: module.preview_rewind(chat_id, data["event_id"]),
                    timeout=35, runner=module.runner_id,
                )
                files, preview_digest = self.file_preview_payload(preview_result)
                if not files["available"]:
                    return ServicePayload({
                        "error": localized_message(
                            "api.rewind.filePreviewUnavailable",
                        ),
                        "reason": files["reason"],
                    }), 409
            revision = str(uuid.uuid4())
            now = self.clock()
            db = self.get_db()
            db.execute(
                "DELETE FROM chat_rewind_previews WHERE expires_at <= ?", (now,),
            )
            db.execute(
                "INSERT INTO chat_rewind_previews "
                "(revision, chat_id, event_id, mode, points_digest, preview_digest, "
                "created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    revision, chat_id, data["event_id"], data["mode"],
                    points_digest, preview_digest, now, now + self.preview_ttl,
                ),
            )
            db.commit()
        except (OSError, RuntimeError, TimeoutError, ImportError, ValueError):
            self.logger.exception("Anteprima rewind fallita per %s", chat_id)
            return ServicePayload({
                "error": localized_message("api.rewind.previewUnavailable"),
            }), 503
        response = ServicePayload({
            "revision": revision,
            "event_id": data["event_id"],
            "mode": data["mode"],
            "prompt": point["user_message"],
            "file_change_tracking_enabled": snapshot["file_change_tracking_enabled"],
            "files_available": point["can_restore_files"],
            "files": files,
            "warning_key": "rewind.warning.preview",
            "fork": bool(snapshot.get("fork")),
        })
        if snapshot.get("fork"):
            response.data["warning_key"] = "rewind.warning.fork"
        response.no_store = True
        return response

    def execute_rewind(self, chat_id, data):
        with ExitStack() as locks:
            return self._execute_rewind(chat_id, data, locks)

    def _execute_rewind(self, chat_id, data, locks):
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("request_id"), str)
            or not self.valid_session_id(data["request_id"])
            or not self.valid_event_id(chat_id, data.get("event_id"))
            or not isinstance(data.get("revision"), str)
            or not self.valid_session_id(data["revision"])
            or not isinstance(data.get("mode"), str)
            or data.get("mode") not in {"conversation", "conversation-and-files"}
        ):
            return ServicePayload({
                "error": localized_message("api.rewind.invalidRequest"),
            }), 400
        request_id = data["request_id"]
        payload_hash = hashlib.sha256(json.dumps({
            "chat_id": chat_id, "event_id": data["event_id"],
            "revision": data["revision"], "mode": data["mode"],
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        db = self.get_db()
        existing = db.execute(
            "SELECT * FROM chat_rewind_operations WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if existing:
            if existing["payload_hash"] != payload_hash:
                return ServicePayload({
                    "error": localized_message("api.job.requestIdConflict"),
                }), 409
            payload = self.operation_payload(existing)
            response = ServicePayload(payload)
            response.no_store = True
            return response, (
                202 if existing["status"] in {"prepared", "running"}
                else 503 if existing["status"] == "uncertain"
                else 409 if existing["status"] == "failed"
                else 200
            )
        _, error, error_status = self.local_chat(chat_id)
        if error:
            return ServicePayload(error), error_status
        preview = db.execute(
            "SELECT * FROM chat_rewind_previews WHERE revision = ? AND chat_id = ?",
            (data["revision"], chat_id),
        ).fetchone()
        if (
            not preview or preview["expires_at"] <= self.clock()
            or preview["event_id"] != data["event_id"]
            or preview["mode"] != data["mode"]
        ):
            return ServicePayload({
                "error": localized_message("api.rewind.previewExpired"),
            }), 409
        state_error = self.state_error(chat_id)
        if state_error:
            return ServicePayload({"error": state_error}), 409
        try:
            snapshot, points_digest = self.current_points(chat_id)
            point = next(
                (item for item in snapshot["points"]
                 if item["event_id"] == data["event_id"]),
                None,
            )
            if point is None or points_digest != preview["points_digest"]:
                return ServicePayload({
                    "error": localized_message("api.rewind.chatChanged"),
                }), 409
            if data["mode"] == "conversation-and-files":
                module = self.chat_module(chat_id)
                current_preview = self.run_sdk_operation(
                    lambda: module.preview_rewind(chat_id, data["event_id"]),
                    timeout=35, runner=module.runner_id,
                )
                files, current_preview_digest = self.file_preview_payload(current_preview)
                if (
                    not files["available"]
                    or current_preview_digest != preview["preview_digest"]
                ):
                    return ServicePayload({
                        "error": localized_message("api.rewind.filesChanged"),
                        "reason": files["reason"],
                    }), 409
            if snapshot.get("fork"):
                usage_exclusions = []
            else:
                boundary_timestamp = self.message_timestamp(point["timestamp"])
                if boundary_timestamp is None:
                    return ServicePayload({
                        "error": localized_message("api.rewind.invalidTimestamp"),
                    }), 409
                usage_exclusions = self.capture_usage_exclusions(
                    chat_id, boundary_timestamp,
                )
        except (OSError, RuntimeError, TimeoutError, ImportError, ValueError):
            self.logger.exception("Verifica pre-rewind fallita per %s", request_id)
            return ServicePayload({
                "error": localized_message(
                    "api.rewind.preconditionsUnavailable",
                ),
            }), 503

        now = self.clock()
        repository_key = None
        if data["mode"] == "conversation-and-files":
            git = self.git_service()
            repository_key = git.repository_operation_key(
                git.chat_working_directory(db, chat_id, self.session_state_dir),
            )
            locks.enter_context(git.repository_operation_lock(repository_key))
            try:
                locked_snapshot, locked_points_digest = self.current_points(chat_id)
                locked_point = next(
                    (item for item in locked_snapshot["points"]
                     if item["event_id"] == data["event_id"]),
                    None,
                )
                if (
                    locked_point is None
                    or locked_points_digest != preview["points_digest"]
                ):
                    return ServicePayload({
                        "error": localized_message("api.rewind.chatChanged"),
                    }), 409
                module = self.chat_module(chat_id)
                locked_preview = self.run_sdk_operation(
                    lambda: module.preview_rewind(chat_id, data["event_id"]),
                    timeout=35, runner=module.runner_id,
                )
                locked_files, locked_preview_digest = self.file_preview_payload(
                    locked_preview,
                )
                if (
                    not locked_files["available"]
                    or locked_preview_digest != preview["preview_digest"]
                ):
                    return ServicePayload({
                        "error": localized_message("api.rewind.filesChanged"),
                        "reason": locked_files["reason"],
                    }), 409
            except (OSError, RuntimeError, TimeoutError, ImportError, ValueError):
                self.logger.exception(
                    "Rivalidazione file rewind fallita per %s", chat_id,
                )
                return ServicePayload({
                    "error": localized_message(
                        "api.rewind.fileRevalidationUnavailable",
                    ),
                }), 503

        control = self.service_control()
        with control.restart_lock:
            if control.restarting:
                return ServicePayload({
                    "error": localized_message("api.rewind.serviceRestarting"),
                }), 503
            state_error = self.state_error(chat_id)
            if state_error:
                return ServicePayload({"error": state_error}), 409
            if (
                repository_key and self.git_service().active_rewind_in_repository(
                    db, repository_key, self.session_state_dir,
                    exclude_chat=chat_id,
                )
            ):
                return ServicePayload({
                    "error": localized_message("api.rewind.repositoryBlocked"),
                }), 409
            db.execute("BEGIN IMMEDIATE")
            active = db.execute(
                "SELECT request_id FROM chat_rewind_operations WHERE chat_id = ? "
                "AND status IN ('prepared', 'running', 'uncertain') LIMIT 1",
                (chat_id,),
            ).fetchone()
            if active:
                db.rollback()
                return ServicePayload({
                    "error": localized_message("api.rewind.sessionBlocked"),
                    "request_id": active["request_id"],
                }), 409
            try:
                db.execute(
                    "INSERT INTO chat_rewind_operations "
                    "(request_id, chat_id, event_id, mode, revision, payload_hash, "
                    "status, owner_pid, owner_instance, usage_exclusions, created_at, "
                    "updated_at) VALUES (?, ?, ?, ?, ?, ?, 'running', ?, ?, ?, ?, ?)",
                    (
                        request_id, chat_id, data["event_id"], data["mode"],
                        data["revision"], payload_hash, self.process_id,
                        self.service_instance_id, json.dumps(usage_exclusions),
                        now, now,
                    ),
                )
                db.execute(
                    "DELETE FROM chat_rewind_previews WHERE revision = ?",
                    (data["revision"],),
                )
                db.commit()
            except sqlite3.IntegrityError:
                db.rollback()
                existing = db.execute(
                    "SELECT * FROM chat_rewind_operations WHERE request_id = ?",
                    (request_id,),
                ).fetchone()
                if existing and existing["payload_hash"] == payload_hash:
                    return ServicePayload(self.operation_payload(existing)), 202
                return ServicePayload({
                    "error": localized_message(
                        "api.rewind.operationAlreadyRegistered",
                    ),
                }), 409

        try:
            if snapshot.get("fork"):
                try:
                    source = db.execute(
                        "SELECT * FROM chats WHERE id = ?", (chat_id,),
                    ).fetchone()
                    module = self.provider_registry.module(source["provider"])
                    if data["mode"] == "conversation-and-files":
                        # Files are restored first: a failure leaves the conversation untouched.
                        self.run_sdk_operation(
                            lambda: module.restore_files(chat_id, data["event_id"]),
                            timeout=140, runner=module.runner_id,
                        )
                    new_id = module.fork_rewind(chat_id, point["fork_boundary"])
                    db.execute(
                        "INSERT INTO chats (id, title, created_at, provider, working_directory, "
                        "permissions, mode, model, mcp_servers, tool_permissions, reasoning_effort, "
                        "claude_turn_settings) "
                        "SELECT ?, title, ?, provider, working_directory, permissions, mode, model, "
                        "mcp_servers, tool_permissions, reasoning_effort, claude_turn_settings "
                        "FROM chats WHERE id = ?",
                        (new_id, self.normalize_timestamp(point["timestamp"]), chat_id),
                    )
                    self.store_operation(db, request_id, "succeeded", {
                        "new_chat_id": new_id, "conversation_truncated": True,
                        "restored_files": [], "skipped_files": [],
                    })
                except (OSError, RuntimeError, ImportError, ValueError, sqlite3.Error):
                    db.rollback()
                    self.logger.exception("Esito fork rewind incerto per %s", request_id)
                    self.store_operation(db, request_id, "uncertain", error=localized_message(
                        "api.rewind.operationUncertainNoRetry",
                    ))
                operation = db.execute(
                    "SELECT * FROM chat_rewind_operations WHERE request_id = ?", (request_id,),
                ).fetchone()
                response = ServicePayload(self.operation_payload(operation))
                response.no_store = True
                return response, 200 if operation["status"] == "succeeded" else 503
            module = self.copilot_module()
            reconciliation = self.run_sdk_operation(
                lambda: module.rewind_session(
                    chat_id, data["event_id"], data["mode"],
                ),
                timeout=140,
            )
            runtime = reconciliation["runtime_result"]
            outcome = runtime.outcome.value
            restored_files = list(runtime.restored_files)
            skipped_files = [{
                "path": item.path, "reason": item.reason.value,
            } for item in runtime.skipped_files]
            boundary_present = reconciliation["boundary_present"]
            if boundary_present:
                if restored_files or outcome in {
                    "truncation-failed", "rollback-incomplete",
                }:
                    status = "partial"
                elif outcome in {
                    "session-busy", "file-change-tracking-disabled",
                    "unsupported-remote-session",
                }:
                    status = "failed"
                else:
                    status = "uncertain"
            elif (
                outcome in {"success", "files-rolled-back"}
                and not skipped_files and not runtime.error
            ):
                status = "succeeded"
            else:
                status = "partial"
            result = {
                "outcome": outcome,
                "events_removed": runtime.events_removed,
                "restored_files": restored_files,
                "skipped_files": skipped_files,
                "error": runtime.error,
                "conversation_truncated": not boundary_present,
            }
            if not boundary_present:
                self.reconcile_metadata(db, chat_id, reconciliation)
            if status == "uncertain":
                self.sdk_runtime().blocked_sessions.add(chat_id)
            self.store_operation(db, request_id, status, result)
        except (self.uncertain_exception, TimeoutError) as exc:
            self.logger.error("Esito rewind incerto per %s: %s", request_id, exc)
            self.sdk_runtime().blocked_sessions.add(chat_id)
            self.store_operation(
                db, request_id, "uncertain", error=(
                    localized_message(
                        "api.rewind.operationUncertainNoRetry",
                    )
                ),
            )
        except self.busy_exception as exc:
            self.store_operation(db, request_id, "failed", error=str(exc))
        except (OSError, RuntimeError, ImportError, ValueError) as exc:
            self.logger.warning("Rewind non eseguito per %s: %s", request_id, exc)
            self.store_operation(db, request_id, "failed", error=str(exc))

        operation = db.execute(
            "SELECT * FROM chat_rewind_operations WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        payload = self.operation_payload(operation)
        response = ServicePayload(payload)
        response.no_store = True
        return response, (
            200 if operation["status"] in {"succeeded", "partial"}
            else 503 if operation["status"] == "uncertain"
            else 409
        )

    def operation_status(self, chat_id, request_id):
        if not self.valid_session_id(chat_id) or not self.valid_session_id(request_id):
            return ServicePayload({
                "error": localized_message(
                    "api.rewind.invalidOperationId",
                ),
            }), 400
        row = self.get_db().execute(
            "SELECT * FROM chat_rewind_operations "
            "WHERE request_id = ? AND chat_id = ?",
            (request_id, chat_id),
        ).fetchone()
        if not row:
            return ServicePayload({
                "error": localized_message("api.rewind.operationNotFound"),
            }), 404
        response = ServicePayload(self.operation_payload(row))
        response.no_store = True
        return response
