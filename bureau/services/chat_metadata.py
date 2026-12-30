"""Updates to chat preferences and metadata."""

import json
import re
from datetime import datetime, timezone

from bureau.core.service_result import LocalizedError, localized_message


class ChatMetadataService:
    def __init__(
        self, *, get_db, provider_registry, provider_supports,
        valid_permissions, chat_modes, chat_mode_permissions,
        copilot_providers, logger,
        now=None,
    ):
        self.get_db = get_db
        self.provider_registry = provider_registry
        self.provider_supports = provider_supports
        self.valid_permissions = valid_permissions
        self.chat_modes = set(chat_modes)
        self.chat_mode_permissions = chat_mode_permissions
        self.copilot_providers = set(copilot_providers)
        self.logger = logger
        self.now = now or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def update_permissions(self, chat_id, data):
        data = data or {}
        permissions = self.valid_permissions(data.get("permissions"))
        mode = data.get("mode") or (
            "agent" if permissions and "all" in permissions else "ask"
        )
        if (
            permissions is None or not isinstance(mode, str)
            or mode not in self.chat_modes
            or tuple(permissions) != self.chat_mode_permissions[mode]
        ):
            return self._error(localized_message("api.chat.invalidPermissions"), 400)
        db = self.get_db()
        chat = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        module = self.provider_registry.module(chat["provider"]) if chat else None
        if chat and module and not self.provider_supports(
            chat["provider"], "permissions",
        ):
            definition = self.provider_registry.definition(chat["provider"])
            return self._error(
                localized_message("api.chat.permissionsUnsupported",
                                  {"provider": definition.label}),
                409,
            )
        definition = (
            self.provider_registry.definition(chat["provider"]) if chat else None
        )
        if module and definition and mode not in definition.modes:
            return self._error(
                localized_message("api.chat.modeUnsupported",
                                  {"provider": definition.label}), 400,
            )
        result = db.execute(
            "UPDATE chats SET permissions = ?, mode = ? WHERE id = ?",
            (json.dumps(permissions), mode, chat_id),
        )
        if result.rowcount == 0:
            return self._error(localized_message("api.chat.notFound"), 404)
        db.commit()
        return {"ok": True}, 200

    def update_auto_tier(self, chat_id, data):
        data = data or {}
        tier = data.get("auto_tier")
        if (
            not isinstance(tier, str)
            or (tier and not re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", tier))
        ):
            return self._error(localized_message("api.chat.invalidAutoTier"), 400)
        db = self.get_db()
        chat = db.execute(
            "SELECT provider, auto_tier FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if not chat:
            return self._error(localized_message("api.chat.notFound"), 404)
        if chat["provider"] not in self.copilot_providers:
            return self._error(
                localized_message("api.chat.autoTierCopilotOnly"), 409,
            )
        # "" stays NULL until the chat has used a tier: no internal flags.
        if tier or chat["auto_tier"] is not None:
            db.execute(
                "UPDATE chats SET auto_tier = ? WHERE id = ?", (tier, chat_id),
            )
            db.commit()
        return {"auto_tier": tier}, 200

    def update_reasoning_effort(self, chat_id, data):
        if not isinstance(data, dict):
            return self._error(localized_message("api.chat.invalidReasoningEffort"), 400)
        effort = data.get("reasoning_effort")
        if effort is not None and (
            not isinstance(effort, str)
            or not re.fullmatch(r"[a-zA-Z0-9._-]{1,32}", effort)
        ):
            return self._error(localized_message("api.chat.invalidReasoningEffort"), 400)
        db = self.get_db()
        chat = db.execute(
            "SELECT provider, model FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if not chat:
            return self._error(localized_message("api.chat.notFound"), 404)
        module = self.provider_registry.module(chat["provider"])
        if module and module.supports("reasoning_effort"):
            try:
                supported = module.validate_reasoning_effort(effort, model=chat["model"])
            except (OSError, RuntimeError, TimeoutError, ValueError):
                self.logger.exception("Cannot verify reasoning effort")
                return self._error(localized_message("api.chat.modelVerificationUnavailable"), 503)
            if not supported:
                return self._error(
                    localized_message("api.chat.reasoningEffortUnsupported"), 400,
                )
        elif (
            chat["provider"] not in self.copilot_providers
            or chat["model"] in (None, "auto")
        ):
            if effort is not None:
                return self._error(
                    localized_message("api.chat.reasoningEffortInapplicable"), 409,
                )
        elif effort is not None:
            try:
                module = self.provider_registry.module(chat["provider"])
                if module is None:
                    return self._error(localized_message("api.statistics.copilotUnavailable"), 503)
                catalog = module.model_catalog()
                model_info = catalog.get("model_options", {}).get(chat["model"])
            except (OSError, RuntimeError, TimeoutError, ImportError):
                self.logger.exception(
                    "Impossibile validare lo sforzo di ragionamento",
                )
                return self._error(
                    localized_message("api.chat.modelVerificationUnavailable"), 503,
                )
            if (
                not model_info
                or effort not in model_info.get("supported_reasoning_efforts", [])
            ):
                return self._error(
                    localized_message("api.chat.reasoningEffortUnsupported"), 400,
                )
        db.execute(
            "UPDATE chats SET reasoning_effort = ? WHERE id = ?",
            (effort, chat_id),
        )
        db.commit()
        return {"reasoning_effort": effort}, 200

    def turn_settings(self, chat_id):
        db = self.get_db()
        chat = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if not chat:
            return self._error(localized_message("api.chat.notFound"), 404)
        provider_id = chat["provider"]
        if not self.provider_supports(provider_id, "turn_settings"):
            return self._error(
                localized_message("api.chat.turnSettingsUnsupported"), 409,
            )
        module = self.provider_registry.module(provider_id)
        return module.get_turn_settings(chat_id)

    def update_turn_settings(self, chat_id, data):
        db = self.get_db()
        chat = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if not chat:
            return self._error(localized_message("api.chat.notFound"), 404)
        provider_id = chat["provider"]
        if not self.provider_supports(provider_id, "turn_settings"):
            return self._error(
                localized_message("api.chat.turnSettingsUnsupported"), 409,
            )
        module = self.provider_registry.module(provider_id)
        return module.update_turn_settings(chat_id, data)

    def update_pin(self, chat_id, data):
        pinned = data.get("pinned") if isinstance(data, dict) else None
        if not isinstance(pinned, bool):
            return self._error(localized_message("api.chat.invalidPin"), 400)
        db = self.get_db()
        result = db.execute(
            "UPDATE chats SET pinned_at = ? WHERE id = ?",
            (self.now().isoformat() if pinned else None, chat_id),
        )
        if result.rowcount == 0:
            return self._error(localized_message("api.chat.notFound"), 404)
        db.commit()
        return {"pinned": pinned}, 200

    def mark_read(self, chat_id):
        db = self.get_db()
        db.execute(
            "UPDATE chat_jobs SET unread = 0 WHERE chat_id = ? AND unread = 1",
            (chat_id,),
        )
        db.commit()
        return {"unread": False}, 200

    def update_title(self, chat_id, data):
        data = data or {}
        title = (data.get("title") or "").strip()
        if not title:
            return self._error(localized_message("api.chat.emptyTitle"), 400)
        if len(title) > 120:
            return self._error(
                localized_message("api.chat.titleTooLong"), 400,
            )
        db = self.get_db()
        chat_row = db.execute(
            "SELECT provider FROM chats WHERE id = ?", (chat_id,),
        ).fetchone()
        if chat_row and not self.provider_supports(chat_row["provider"], "rename"):
            definition = self.provider_registry.definition(chat_row["provider"])
            if definition:
                return self._error(
                    localized_message("api.chat.renameUnsupported",
                                      {"provider": definition.label}), 409,
                )
        provider_id = chat_row["provider"] if chat_row else "copilot"
        module = self.provider_registry.module(provider_id)
        if module is None:
            return self._error(localized_message("api.chat.providerUnavailable"), 503)
        try:
            module.rename(chat_id, title)
        except (OSError, RuntimeError, TimeoutError) as exc:
            self.logger.error("Rinomina sessione provider fallita: %s", exc)
            return self._error(
                exc.message if isinstance(exc, LocalizedError)
                else str(exc) or localized_message("api.chat.renameFailed"),
                getattr(exc, "status_code", None) or 503,
            )
        db.execute("UPDATE chats SET pending_title = NULL WHERE id = ?", (chat_id,))
        db.commit()
        return {"ok": True, "title": title}, 200
