"""Copying native sessions into a working directory."""

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from bureau.core.service_result import LocalizedError, localized_message


class ChatCopyService:
    def __init__(
        self, *, get_db, provider_registry, provider_supports,
        copilot_providers, running_chat_job, chat_working_directory,
        logger, translate, now=None,
    ):
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.provider_supports = provider_supports
        self.copilot_providers = set(copilot_providers)
        self.running_chat_job = running_chat_job
        self.chat_working_directory = chat_working_directory
        self.logger = logger
        self.translate = translate
        self.now = now or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def copy(self, chat_id, data):
        if not isinstance(data, dict):
            return self._error(localized_message("api.chat.copy.invalidDirectory"), 400)
        requested_directory = data.get("cwd")
        if (
            not isinstance(requested_directory, str)
            or not requested_directory.strip()
            or len(requested_directory) > 4096
            or "\x00" in requested_directory
        ):
            return self._error(localized_message("api.chat.copy.invalidDirectory"), 400)

        db = self.get_db()
        chat = db.execute(
            "SELECT * FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if not chat:
            return self._error(localized_message("api.chat.notFound"), 404)
        provider = chat["provider"]
        module = self.provider_registry.module(provider)
        if not self.provider_supports(provider, "copy"):
            return self._error(
                localized_message("api.chat.copy.unsupported"),
                409,
            )
        if module is None:
            return self._error(localized_message("api.chat.providerUnavailable"), 503)
        if self.running_chat_job(chat_id) or (
            module.is_busy(chat_id)
        ):
            return self._error(
                localized_message("api.chat.copy.waitForJob"), 409,
            )
        try:
            source_cwd, native_title = module.copy_details(
                chat_id, self.chat_working_directory(db, chat_id),
            )
        except (
            OSError, RuntimeError, TimeoutError, ValueError, ImportError,
        ) as exc:
            self.logger.exception(
                "Impossibile leggere la sessione provider %s", chat_id,
            )
            return self._error(
                exc.message if isinstance(exc, LocalizedError)
                else str(exc) or localized_message("api.chat.copy.readFailed"),
                getattr(exc, "status_code", None) or 503,
            )
        try:
            # The source may have been moved or deleted: only the target must exist.
            source_directory = Path(source_cwd).expanduser().resolve()
            target_path = Path(requested_directory.strip()).expanduser()
            if not target_path.is_absolute():
                target_path = source_directory / target_path
            target_directory = target_path.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return self._error(
                localized_message("api.chat.copy.directoryInaccessible"), 400,
            )
        if not target_directory.is_dir():
            return self._error(
                localized_message("command.cwd.notDirectory"), 400,
            )
        title = re.sub(r"\s+", " ", native_title or "").strip()[:120]
        title = title or self.translate(db, "api.chat.untitled")
        if source_directory == target_directory:
            title = self.translate(db, "api.chat.copy.title", {"title": title})[:120]

        copied_id = None
        try:
            copied_id = module.copy_session(
                chat_id, source_directory, target_directory, title,
            )
            created_at = self.now().isoformat()
            db.execute(
                """INSERT INTO chats
                   (id, title, created_at, permissions, model, provider,
                    working_directory, auto_tier, reasoning_effort, pending_plan,
                    mcp_servers, tool_permissions, mode, claude_turn_settings)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    copied_id, title, created_at, chat["permissions"],
                    chat["model"], provider, str(target_directory),
                    chat["auto_tier"], chat["reasoning_effort"],
                    chat["pending_plan"], chat["mcp_servers"],
                    chat["tool_permissions"], chat["mode"],
                    chat["claude_turn_settings"],
                ),
            )
            if provider in self.copilot_providers:
                db.execute(
                    "INSERT INTO auto_model_responses (chat_id, message_ts) "
                    "SELECT ?, message_ts FROM auto_model_responses WHERE chat_id = ?",
                    (copied_id, chat_id),
                )
            db.commit()
        except FileNotFoundError:
            return self._error(localized_message("api.chat.notFound"), 404)
        except ValueError as exc:
            return self._error(str(exc), 409)
        except FileExistsError:
            return self._error(localized_message("api.chat.copy.alreadyExists"), 409)
        except (
            OSError, RuntimeError, TimeoutError, ImportError, sqlite3.Error,
        ) as exc:
            db.rollback()
            self.logger.exception("Impossibile copiare la chat %s", chat_id)
            if copied_id:
                try:
                    module.delete_session(copied_id)
                except (
                    OSError, RuntimeError, TimeoutError, ValueError, ImportError,
                ):
                    self.logger.exception(
                        "Impossibile rimuovere la copia incompleta %s", copied_id,
                    )
            return self._error(
                exc.message if isinstance(exc, LocalizedError)
                else str(exc) or localized_message("api.chat.copy.failed"),
                getattr(exc, "status_code", None) or 503,
            )
        return {
            "ok": True,
            "chat_id": copied_id,
            "title": title,
            "cwd": str(target_directory),
        }, 200
