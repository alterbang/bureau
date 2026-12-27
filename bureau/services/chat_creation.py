"""Creation of chats and native provider sessions."""

import uuid
from datetime import datetime, timezone
from pathlib import Path

from bureau.core.service_result import LocalizedError, localized_message


class ChatCreationService:
    def __init__(
        self, *, get_db, provider_registry, providers, copilot_providers,
        settings_service, chat_working_directory, provider_supports,
        valid_session_id,
        logger, worktrees=None, cwd=None, now=None, create_id=None,
    ):
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.providers = frozenset(providers)
        self.copilot_providers = frozenset(copilot_providers)
        self.settings_service = settings_service
        self.chat_working_directory = chat_working_directory
        self.provider_supports = provider_supports
        self.valid_session_id = valid_session_id
        self.logger = logger
        self.worktrees = worktrees
        self.cwd = cwd or Path.cwd
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.create_id = create_id or (lambda: str(uuid.uuid4()))

    def create(self, data):
        data = data or {}
        chat_id = self.create_id()
        provider = (
            data.get("provider", "copilot") if isinstance(data, dict)
            else "copilot"
        )
        provider = self.provider_registry.canonical_id(provider)
        if not isinstance(provider, str) or provider not in self.providers:
            return {"error": localized_message("api.chat.invalidMode")}, 400
        db = self.get_db()
        disabled = self.settings_service.provider_enabled_error(db, provider)
        if disabled:
            return {"error": disabled[0]}, disabled[1]
        source_chat_id = (
            data.get("source_chat_id") if isinstance(data, dict) else None
        )
        if source_chat_id is not None and not self._valid_session_id(source_chat_id):
            return {
                "error": localized_message("api.chat.invalidSourceChat"),
            }, 400
        if isinstance(data, dict) and "cwd" in data:
            requested_directory = data["cwd"]
            if (
                not isinstance(requested_directory, str)
                or not requested_directory.strip()
                or len(requested_directory) > 4096
                or "\x00" in requested_directory
            ):
                return {"error": localized_message("command.cwd.invalid")}, 400
            try:
                path = Path(requested_directory.strip())
                if not path.is_absolute():
                    return {"error": localized_message("command.cwd.invalid")}, 400
                path = path.resolve(strict=True)
            except (OSError, RuntimeError, ValueError):
                return {"error": localized_message("command.cwd.inaccessible")}, 400
            if not path.is_dir():
                return {"error": localized_message("command.cwd.notDirectory")}, 400
            working_directory = str(path)
        else:
            working_directory = (
                self.chat_working_directory(db, source_chat_id)
                if source_chat_id else str(self.cwd())
            )
            if not Path(working_directory).is_dir():
                working_directory = str(self.cwd())
        if isinstance(data, dict) and data.get("worktree") is True:
            if not self.provider_supports(provider, "working_directory"):
                return {"error": localized_message("worktree.unsupported")}, 409
            try:
                working_directory = self.worktrees.create(db, working_directory)
            except (OSError, RuntimeError, ValueError) as exc:
                self.logger.error("Worktree non creato: %s", exc)
                return {"error": exc.message if isinstance(exc, LocalizedError) else str(exc)}, 409
        now = self.now().isoformat()
        module = self.provider_registry.module(provider)
        if module:
            try:
                chat_id = module.create_chat(working_directory)
                module.persist_chat(db, chat_id, working_directory, now)
            except (OSError, RuntimeError, TimeoutError) as exc:
                self.logger.error("Nuova chat provider fallita: %s", exc)
                if self.worktrees:
                    self.worktrees.release(db, working_directory)
                return {
                    "error": (
                        exc.message if isinstance(exc, LocalizedError)
                        else str(exc)
                    ),
                }, getattr(exc, "status_code", None) or 503
        elif provider in self.copilot_providers:
            db.execute(
                "INSERT INTO chats "
                "(id, title, created_at, working_directory, provider, permissions, mode) "
                "VALUES (?, 'Sessione Copilot', ?, ?, ?, '[\"all\"]', 'agent')",
                (chat_id, now, working_directory, provider),
            )
            db.commit()
        else:
            return {
                "error": localized_message("api.chat.providerUnavailable"),
            }, 503
        return {
            "ok": True,
            "chat_id": chat_id,
            "provider": provider,
            "cwd": (
                working_directory
                if self.provider_supports(provider, "working_directory")
                else None
            ),
        }, 200

    def _valid_session_id(self, value):
        return self.valid_session_id(value)
