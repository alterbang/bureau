"""Composizione della cronologia nativa esposta dalle route chat."""

from bureau.core.badge_command import badge_display
from bureau.core.service_result import LocalizedError, localized_message


class ChatHistoryService:
    def __init__(
        self, *, get_db, provider_registry, chat_working_directory,
        logger,
    ):
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.chat_working_directory = chat_working_directory
        self.logger = logger

    def messages(self, chat_id):
        db = self.get_db()
        row = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        provider_id = row["provider"] if row else "copilot"
        module = self.provider_registry.module(provider_id)
        if module is None:
            return {
                "error": localized_message("api.chat.providerUnavailable"),
            }, 503
        cwd = self.chat_working_directory(db, chat_id)
        try:
            return [
                {**message, "content": badge_display(message["content"])}
                if message.get("role") == "user" and isinstance(message.get("content"), str)
                else message
                for message in module.history(chat_id, cwd)
            ], 200
        except (OSError, RuntimeError, TimeoutError, ValueError) as exc:
            self.logger.exception("Impossibile leggere la cronologia del provider")
            return {
                "error": (
                    exc.message if isinstance(exc, LocalizedError)
                    else str(exc) or localized_message("api.chat.historyUnavailable")
                ),
            }, getattr(exc, "status_code", None) or 503
