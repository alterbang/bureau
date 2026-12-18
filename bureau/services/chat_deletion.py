"""Deletion of native sessions and associated metadata."""

import subprocess

from bureau.core.service_result import LocalizedError, localized_message


class ChatDeletionService:
    def __init__(
        self, *, get_db, provider_registry, running_chat_job,
        logger,
    ):
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.running_chat_job = running_chat_job
        self.logger = logger

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def delete(self, chat_id):
        if self.running_chat_job(chat_id):
            return self._error(localized_message("command.autoname.sessionBusy"), 409)
        db = self.get_db()
        row = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        provider_id = row["provider"] if row else "copilot"
        module = self.provider_registry.module(provider_id)
        if module is None:
            return self._error(localized_message("api.chat.providerUnavailable"), 503)
        try:
            module.delete_session(chat_id)
        except ValueError as exc:
            return self._error(str(exc), 400)
        except (
            OSError, RuntimeError, TimeoutError, subprocess.SubprocessError,
        ) as exc:
            self.logger.error("Eliminazione sessione provider fallita: %s", exc)
            return self._error(
                exc.message if isinstance(exc, LocalizedError)
                else str(exc) or localized_message("api.chat.deleteFailed"),
                getattr(exc, "status_code", None) or 503,
            )
        for table in (
            "chat_jobs", "job_interactions", "auto_model_responses", "chats",
        ):
            db.execute(
                f"DELETE FROM {table} WHERE "
                f"{'id' if table == 'chats' else 'chat_id'} = ?",
                (chat_id,),
            )
        db.commit()
        return {"ok": True}, 200
