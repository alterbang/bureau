"""Accesso ai valori semplici persistiti in bureau_settings."""

import re
import time

from bureau.core.service_result import localized_message


class SettingsService:
    SERVICE_TASKS = {
        "autoname": (
            "autoname_runner", "service_autoname", "Provider per i titoli",
        ),
        "commit_message": (
            "commit_message_runner", "service_commit_message",
            "Provider per i messaggi di commit",
        ),
    }

    def __init__(
        self, *, providers=(), copilot_providers=(), provider_registry=None,
        logger=None, activation_error=None, provider_load_error=None,
        clock=time.time,
    ):
        self.providers = frozenset(providers)
        self.copilot_providers = frozenset(copilot_providers)
        self.provider_registry = provider_registry
        self.logger = logger
        self.activation_error = activation_error
        self.provider_load_error = provider_load_error
        self.clock = clock

    @staticmethod
    def get(db, key, default=None):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = ?", (key,),
        ).fetchone()
        return row["value"] if row else default

    @staticmethod
    def set(db, key, value):
        db.execute(
            "INSERT INTO bureau_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        db.commit()

    def provider_enabled_error(self, db, provider):
        if self.provider_registry:
            provider = self.provider_registry.canonical_id(provider)
        if self.provider_registry and provider not in self.providers:
            return localized_message("api.providers.manifestUnavailable"), 503
        value = self.get(db, f"provider_enabled_{provider}", "1")
        if value not in {"0", "1"}:
            if self.logger:
                self.logger.error("Impostazione provider non valida: %s", provider)
            return localized_message("api.providers.settingUnavailable"), 503
        if value == "0":
            return localized_message("api.providers.disabled"), 409
        if (
            self.provider_registry
            and self.provider_registry.definition(provider)
            and self.provider_registry.module(provider) is None
        ):
            load_error = (
                self.provider_load_error(provider)
                if self.provider_load_error else None
            )
            if load_error:
                messages = {
                    "module_missing": "api.providers.moduleFilesMissing",
                    "dependency_missing": "api.providers.dependencyMissing",
                    "internal_error": "api.providers.moduleLoadFailed",
                }
                detail_key = messages.get(
                    load_error.get("kind"), "api.providers.moduleLoadFailed",
                )
                return (
                    localized_message(
                        "api.providers.loadFailed",
                        {"reason": localized_message(detail_key)},
                    ),
                    503,
                )
            return (
                localized_message("api.providers.moduleUnavailable"),
                503,
            )
        return None

    def provider_settings(self, db, update=None, *, update_requested=False):
        if update_requested:
            provider = update.get("provider") if isinstance(update, dict) else None
            enabled = update.get("enabled") if isinstance(update, dict) else None
            if (not isinstance(provider, str) or provider not in self.providers
                    or type(enabled) is not bool):
                return {
                    "error": localized_message("api.providers.invalidSetting"),
                }, 400
            if enabled and self.activation_error:
                message = self.activation_error(provider)
                if message:
                    return {"error": message}, 503
            db.execute(
                "INSERT INTO bureau_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (f"provider_enabled_{provider}", "1" if enabled else "0"),
            )
            if provider in self.copilot_providers and not enabled:
                db.execute(
                    "UPDATE chat_queue SET status = 'paused', updated_at = ? "
                    "WHERE status = 'queued' AND chat_id IN "
                    "(SELECT id FROM chats WHERE provider = ?)",
                    (self.clock(), provider),
                )
            db.commit()

        rows = db.execute(
            "SELECT key, value FROM bureau_settings WHERE key LIKE 'provider_enabled_%'"
        ).fetchall()
        values = {row["key"]: row["value"] for row in rows}
        providers = {}
        for provider in self.providers:
            value = values.get(f"provider_enabled_{provider}", "1")
            if value not in {"0", "1"}:
                if self.logger:
                    self.logger.error("Impostazione provider non valida: %s", provider)
                return {
                    "error": localized_message("api.providers.settingUnavailable"),
                }, 503
            providers[provider] = value == "1"
        return {"providers": providers}, 200

    def autoname_settings(self, db, method, data=None):
        capabilities = tuple(
            definition[1] for definition in self.SERVICE_TASKS.values()
        )
        if method == "GET":
            tasks = {}
            for task, (setting_key, capability, label) in self.SERVICE_TASKS.items():
                selected = self.get(db, setting_key)
                definition = (
                    self.provider_registry.definition(selected)
                    if selected and self.provider_registry else None
                )
                if selected and (
                    not definition or capability not in definition.capabilities
                ):
                    if self.logger:
                        self.logger.error(
                            "Provider assegnato al compito %s non supportato: %s",
                            task, selected,
                        )
                    return {
                        "error": localized_message("api.providers.taskProviderUnavailable"),
                    }, 503
                tasks[task] = {
                    "label": label,
                    "provider": selected,
                    "providers": self._service_task_providers(db, capability),
                }
            providers = self._service_task_providers(db, capabilities)
            selected = next(
                (
                    task["provider"] for task in tasks.values()
                    if task["provider"]
                ),
                None,
            )
            return {
                "runner": tasks["autoname"]["provider"],
                "tasks": tasks,
                "service": {
                    "provider": selected,
                    "providers": providers,
                },
            }, 200

        if not isinstance(data, dict):
            return {
                "error": localized_message("api.providers.invalidTaskSetting"),
            }, 400
        task = data.get("task", "autoname" if "runner" in data else None)
        if task == "service":
            providers = self._service_task_providers(db, capabilities)
            provider = data.get("provider")
            if provider is not None and not any(
                candidate["id"] == provider for candidate in providers
            ):
                return {
                    "error": localized_message(
                        "api.providers.taskProviderUnsupported",
                    ),
                }, 400
            if provider is None:
                db.executemany(
                    "DELETE FROM bureau_settings WHERE key = ?",
                    (
                        (setting_key,)
                        for setting_key, _, _ in self.SERVICE_TASKS.values()
                    ),
                )
            else:
                db.executemany(
                    "INSERT INTO bureau_settings (key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (
                        (setting_key, provider)
                        for setting_key, _, _ in self.SERVICE_TASKS.values()
                    ),
                )
            db.commit()
            return {"ok": True, "task": task, "provider": provider}, 200

        if task not in self.SERVICE_TASKS:
            return {
                "error": localized_message("api.providers.invalidServiceTask"),
            }, 400
        setting_key, capability, _ = self.SERVICE_TASKS[task]
        provider = data.get("provider", data.get("runner"))
        if provider is not None:
            definition = (
                self.provider_registry.definition(provider)
                if isinstance(provider, str) and self.provider_registry else None
            )
            if (
                not definition
                or capability not in definition.capabilities
                or not any(
                    candidate["id"] == provider
                    for candidate in self._service_task_providers(db, capability)
                )
            ):
                return {
                    "error": localized_message(
                        "api.providers.taskProviderUnsupported",
                    ),
                }, 400
        if provider is None:
            db.execute(
                "DELETE FROM bureau_settings WHERE key = ?", (setting_key,),
            )
            db.commit()
        else:
            self.set(db, setting_key, provider)
        return {
            "ok": True, "task": task, "provider": provider,
            **({"runner": provider} if task == "autoname" else {}),
        }, 200

    def _service_task_providers(self, db, capabilities):
        if not self.provider_registry:
            return []
        if isinstance(capabilities, str):
            capabilities = (capabilities,)
        providers = []
        for provider in self.provider_registry.ids():
            if provider not in self.providers:
                continue
            definition = self.provider_registry.definition(provider)
            if (
                definition and all(
                    capability in definition.capabilities
                    for capability in capabilities
                )
                and not self.provider_enabled_error(db, provider)
            ):
                providers.append({
                    "id": provider,
                    "label": definition.label,
                })
        return providers

    @staticmethod
    def validate_github_default_user(value):
        if not isinstance(value, str):
            return None
        user = value.strip()
        if user and not re.fullmatch(
            r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?", user,
        ):
            return None
        return user
