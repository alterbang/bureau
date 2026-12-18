"""Composition of the provider chat list."""

from bureau.core.service_result import localized_message


class ChatListingService:
    def __init__(self, *, get_db, provider_registry, refresh_job, logger):
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.refresh_job = refresh_job
        self.logger = logger

    def list_chats(self):
        db = self.get_db()
        running_chat_ids = set()
        running_job_ids = {}
        running_jobs = db.execute(
            "SELECT id, chat_id FROM chat_jobs WHERE status = 'running'"
        ).fetchall()
        for job in running_jobs:
            if self.refresh_job(job["id"])["status"] == "running":
                running_chat_ids.add(job["chat_id"])
                running_job_ids[job["chat_id"]] = job["id"]
        chats = []
        for provider_id in self.provider_registry.ids():
            provider_module = self.provider_registry.module(provider_id)
            if not provider_module or not provider_module.available():
                continue
            try:
                chats.extend(provider_module.list_chats(
                    db, running_chat_ids, running_job_ids,
                ))
            except ValueError:
                self.logger.exception("Metadati sessione provider non validi")
                message = (
                    localized_message("api.chat.copilotSessionsUnavailable")
                    if provider_id == "copilot"
                    else localized_message("api.chat.invalidProviderMetadata")
                )
                return {"error": message}, 503
            except (OSError, RuntimeError, TimeoutError):
                self.logger.exception(
                    "Impossibile caricare le sessioni del provider",
                )
                message = (
                    localized_message("api.chat.copilotSessionsUnavailable")
                    if provider_id == "copilot"
                    else localized_message("api.chat.sessionsUnavailable")
                )
                return {"error": message}, 503
        if db.in_transaction:
            db.commit()
        pinned_ids = {
            row["id"] for row in db.execute(
                "SELECT id FROM chats WHERE pinned_at IS NOT NULL",
            )
        }
        for chat in chats:
            chat["pinned"] = chat["id"] in pinned_ids
        chats.sort(key=lambda chat: chat["last_message_at"], reverse=True)
        return chats, 200
