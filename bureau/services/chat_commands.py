"""Execution of chat commands managed by Bureau."""

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from bureau.core.providers import DirectLineError
from bureau.core.service_result import LocalizedError, localized_message


class ChatCommandService:
    def __init__(
        self, *, provider_registry, git_service, session_state_dir,
        valid_session_id, running_chat_job, provider_supports,
        directline_service, settings_service,
        copilot_providers, logger, cwd=None, now=None,
    ):
        self.provider_registry = provider_registry
        self.git_service = git_service
        self.session_state_dir = Path(session_state_dir)
        self.valid_session_id = valid_session_id
        self.running_chat_job = running_chat_job
        self.provider_supports = provider_supports
        self.directline_service = directline_service
        self.settings_service = settings_service
        self.copilot_providers = set(copilot_providers)
        self.logger = logger
        self.cwd = cwd or Path.cwd
        self.now = now or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def execute(self, data, text, chat_id, db):
        if not isinstance(data, dict) or not isinstance(text, str):
            return self._error(localized_message("command.invalid"), 400)
        parts = text.strip().split(maxsplit=1)
        if not parts:
            return self._error(localized_message("command.invalid"), 400)

        if parts[0] == "/autoname":
            return self._autoname(parts, data, chat_id, db)
        if parts[0] == "/cwd":
            return self._cwd(parts, data, chat_id, db)
        if parts[0] == "/git":
            git_service = (
                self.git_service() if callable(self.git_service) else self.git_service
            )
            body, status = git_service.execute_command(
                data, text, chat_id, db, self.session_state_dir,
            )
            return body, status
        if parts[0] == "/model":
            return self._model(parts, data, chat_id, db)
        if parts[0] == "/help" and len(parts) == 1:
            provider_row = db.execute(
                "SELECT provider FROM chats WHERE id = ?", (chat_id,),
            ).fetchone()
            if provider_row and provider_row["provider"] == "codex":
                return {
                    "reply": localized_message("command.help.codex"),
                }, 200
            return {
                "reply": localized_message("command.help.available"),
            }, 200
        return self._error(localized_message("command.unsupported"), 400)

    def _autoname(self, parts, data, chat_id, db):
        if len(parts) != 1:
            return self._error(localized_message("command.autoname.syntax"), 400)
        requested_chat_id = data.get("chat_id") or chat_id
        if (
            not requested_chat_id
            or not self.valid_session_id(requested_chat_id)
            or requested_chat_id != chat_id
        ):
            return self._error(localized_message("command.selectValidChat"), 409)
        chat_row = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (requested_chat_id,),
        ).fetchone()
        native_chat = None
        provider = chat_row["provider"] if chat_row else None
        if provider is None:
            module = self.provider_registry.module("copilot")
            if module is None:
                return self._error(localized_message("api.statistics.copilotUnavailable"), 503)
            native_chat = module.read_native_chat(requested_chat_id)
            if native_chat is None:
                return self._error(localized_message("api.chat.notFound"), 404)
            module.ensure_chat_import(db, native_chat)
            provider = "copilot"
        if self.running_chat_job(requested_chat_id):
            return self._error(localized_message("command.autoname.waitForJob"), 409)
        if provider in self.copilot_providers:
            module = self.provider_registry.module("copilot")
            if module is None:
                return self._error(localized_message("api.statistics.copilotUnavailable"), 503)
            if module.is_busy(requested_chat_id):
                return self._error(localized_message("command.autoname.sessionBusy"), 409)
        runner = self.settings_service.get(db, "autoname_runner", "studio")
        if runner != "studio":
            self.logger.error("Runner autoname non supportato: %s", runner)
            return self._error(localized_message("command.autoname.runnerUnavailable"), 503)
        try:
            directline_service = (
                self.directline_service()
                if callable(self.directline_service) else self.directline_service
            )
            title = directline_service.autoname(
                db, requested_chat_id, provider, native_chat,
            )
        except LookupError as exc:
            return self._error(str(exc), 404)
        except ValueError as exc:
            return self._error(
                exc.message if isinstance(exc, LocalizedError) else str(exc), 409,
            )
        except DirectLineError as exc:
            self.logger.warning("Richiesta /autoname non completata: %s", exc)
            return self._error(
                exc.message if isinstance(exc, LocalizedError) else str(exc), 502,
            )
        except (OSError, RuntimeError, ImportError, TimeoutError, sqlite3.Error):
            self.logger.exception(
                "Rinomina automatica fallita per %s", requested_chat_id,
            )
            return self._error(
                localized_message("command.autoname.failed"), 503,
            )
        return {
            "reply": localized_message("command.autoname.renamed", {"title": title}),
            "title": title,
        }, 200

    def _cwd(self, parts, data, chat_id, db):
        requested_chat_id = data.get("chat_id", chat_id)
        if requested_chat_id is not None and (
            not self.valid_session_id(requested_chat_id)
            or requested_chat_id != chat_id
        ):
            return self._error(localized_message("command.invalidSelectedChat"), 400)
        target_chat_id = requested_chat_id
        row = (
            db.execute(
                "SELECT working_directory FROM chats WHERE id = ?",
                (target_chat_id,),
            ).fetchone()
            if target_chat_id else None
        )
        if target_chat_id and not row:
            module = self.provider_registry.module("copilot")
            if module is None:
                return self._error(localized_message("api.statistics.copilotUnavailable"), 503)
            native_chat = module.read_native_chat(
                target_chat_id, include_messages=False,
            )
            if native_chat:
                module.ensure_chat_import(db, native_chat)
                row = db.execute(
                    "SELECT working_directory FROM chats WHERE id = ?",
                    (target_chat_id,),
                ).fetchone()
        metadata_cwd = None
        if target_chat_id and row and not row["working_directory"]:
            provider_row = db.execute(
                "SELECT provider FROM chats WHERE id = ?", (target_chat_id,),
            ).fetchone()
            if provider_row and provider_row["provider"] in self.copilot_providers:
                module = self.provider_registry.module("copilot")
                if module is None:
                    return self._error(localized_message("api.statistics.copilotUnavailable"), 503)
                native_chat = module.read_native_chat(
                    target_chat_id, include_messages=False,
                )
                metadata_cwd = native_chat.get("cwd") if native_chat else None
        current_directory = (
            row["working_directory"] if row and row["working_directory"]
            else metadata_cwd or str(self.cwd())
        )
        if len(parts) == 1:
            return {
                "reply": localized_message(
                    "command.cwd.current", {"directory": current_directory},
                ),
                "cwd": current_directory,
            }, 200
        if not target_chat_id:
            return self._error(
                localized_message("command.cwd.selectChat"), 409,
            )
        provider_row = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (target_chat_id,),
        ).fetchone()
        provider_module = (
            self.provider_registry.module(provider_row["provider"])
            if provider_row else None
        )
        can_change_directory = getattr(
            provider_module, "directory_change_allowed", None,
        )
        if (
            provider_row and provider_module
            and not self.provider_supports(
                provider_row["provider"], "change_directory",
            )
            and not (
                can_change_directory and can_change_directory(target_chat_id)
            )
        ):
            definition = self.provider_registry.definition(provider_row["provider"])
            return self._error(
                localized_message(
                    "command.cwd.changeUnsupported", {"provider": definition.label},
                ),
                409,
            )
        requested_directory = parts[1].strip()
        if len(requested_directory) > 4096 or "\x00" in requested_directory:
            return self._error(localized_message("command.cwd.invalid"), 400)
        requested_path = Path(requested_directory).expanduser()
        if not requested_path.is_absolute():
            requested_path = Path(current_directory) / requested_path
        try:
            resolved_directory = requested_path.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return self._error(
                localized_message("command.cwd.inaccessible"), 400,
            )
        if not resolved_directory.is_dir():
            return self._error(
                localized_message("command.cwd.notDirectory"), 400,
            )
        now = self.now().isoformat()
        db.execute(
            "INSERT OR IGNORE INTO chats "
            "(id, title, created_at, working_directory, provider, permissions, mode) "
            "VALUES (?, ?, ?, ?, 'copilot', '[\"all\"]', 'agent')",
            (target_chat_id, "Sessione Copilot", now, str(resolved_directory)),
        )
        db.execute(
            "UPDATE chats SET working_directory = ? WHERE id = ?",
            (str(resolved_directory), target_chat_id),
        )
        db.commit()
        return {
            "reply": localized_message(
                "command.cwd.updated", {"directory": str(resolved_directory)},
            ),
            "cwd": str(resolved_directory),
        }, 200

    def _model(self, parts, data, chat_id, db):
        provider_id = data.get("provider")
        if provider_id is None and len(parts) == 1:
            provider_id = "copilot"
        provider_module = (
            self.provider_registry.module(provider_id)
            if isinstance(provider_id, str) else None
        )
        if len(parts) == 1:
            if provider_module is None:
                return self._error(localized_message("api.chat.providerUnavailable"), 503)
            if not self.provider_supports(provider_id, "model_catalog"):
                return self._error(localized_message("command.model.unsupported"), 409)
            try:
                model_catalog = getattr(provider_module, "model_catalog", None)
                if callable(model_catalog):
                    return model_catalog(), 200
                return {
                    "reply": localized_message("command.model.loaded"),
                    "models": provider_module.list_models(),
                }, 200
            except (OSError, RuntimeError, TimeoutError, ImportError, ValueError):
                self.logger.exception("Impossibile leggere il catalogo modelli")
                return self._error(localized_message("command.model.loadFailed"), 503)
        if len(parts) == 2:
            model = parts[1].strip()
            if not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", model):
                return self._error(localized_message("api.chat.invalidModel"), 400)
            if chat_id:
                result = db.execute(
                    "UPDATE chats SET model = ? WHERE id = ?", (model, chat_id),
                )
                if not result.rowcount:
                    return self._error(localized_message("api.chat.notFound"), 404)
                db.commit()
            return {
                "reply": localized_message("command.model.updated", {"model": model}),
                "model": model,
            }, 200
        return self._error(localized_message("command.unsupported"), 400)
