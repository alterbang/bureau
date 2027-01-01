"""Central registry and operational adapters for providers."""

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class ProviderRoute:
    path: str
    methods: tuple[str, ...]
    operation: str
    authenticated: bool = True
    mutation_protected: bool = True


@dataclass(frozen=True)
class ProviderDefinition:
    id: str
    label: str
    icon: str
    modes: tuple[str, ...]
    capabilities: frozenset[str]
    mode_labels: tuple[tuple[str, str], ...] = ()
    model_storage_key: str | None = None
    auto_model_label: str = "Auto"
    short_label: str | None = None
    label_key: str | None = None
    labels: tuple[tuple[str, str], ...] = ()
    settings_schema: tuple[tuple[str, dict], ...] = ()
    operations: frozenset[str] = field(default_factory=frozenset)
    capability_operations: tuple[tuple[str, tuple[str, ...]], ...] = ()
    routes: tuple[ProviderRoute, ...] = ()
    legacy_ids: tuple[str, ...] = ()
    statistics: tuple[str, ...] = ()
    mono_icon: str = ""

    def public_data(self):
        data = asdict(self)
        data["modes"] = list(self.modes)
        data["capabilities"] = sorted(self.capabilities)
        data["mode_labels"] = dict(self.mode_labels)
        data["legacy_ids"] = list(self.legacy_ids)
        data["labels"] = dict(self.labels)
        data["settings_schema"] = {
            key: dict(value) for key, value in self.settings_schema
        }
        data["statistics"] = list(self.statistics)
        data.pop("operations")
        data.pop("capability_operations")
        data["routes"] = [
            {
                "path": route.path,
                "methods": list(route.methods),
            }
            for route in self.routes
        ]
        return data


ProviderManifest = ProviderDefinition


class UnsupportedProviderOperation(RuntimeError):
    """Operation not exposed by the provider module."""


class ProviderModule:
    """Binds the declarative manifest to the operational instance."""

    def __init__(self, manifest, instance):
        if not isinstance(manifest, ProviderDefinition):
            raise TypeError("manifesto provider non valido")
        if getattr(instance, "provider_id", None) != manifest.id:
            raise ValueError("ID istanza e manifesto provider non corrispondono")
        self.manifest = manifest
        self.instance = instance

    @property
    def provider_id(self):
        return self.manifest.id

    @property
    def runner_id(self):
        return getattr(self.instance, "runner_id", self.provider_id)

    @property
    def generation(self):
        return getattr(self.instance, "generation", None)

    @property
    def runtime_manager(self):
        return getattr(self.instance, "manager", None)

    def supports(self, capability):
        return capability in self.manifest.capabilities

    def accepts_request(self, request):
        accepts = getattr(self.instance, "accepts_request", None)
        return callable(accepts) and accepts(request)

    @property
    def routes(self):
        return self.manifest.routes

    def start(self):
        start = getattr(self.instance, "start", None)
        if callable(start):
            return start()

    def health(self):
        return {"available": self.available()}

    def register_routes(self, route_factory):
        for route in self.manifest.routes:
            if not self.supports_operation(route.operation):
                raise ValueError(
                    f"route senza operazione provider: "
                    f"{self.provider_id}.{route.operation}"
                )
            route_factory(route.path, methods=route.methods)(
                getattr(self.instance, route.operation)
            )

    def available(self):
        check = getattr(self.instance, "available", None)
        if not callable(check):
            raise UnsupportedProviderOperation(
                f"stato provider non supportato: {self.provider_id}"
            )
        return bool(check())

    def supports_operation(self, operation):
        return operation in self.manifest.operations and callable(
            getattr(self.instance, operation, None)
        )

    def call(self, operation, *args, **kwargs):
        if not self.supports_operation(operation):
            raise UnsupportedProviderOperation(
                f"operazione provider non supportata: {self.provider_id}.{operation}"
            )
        return getattr(self.instance, operation)(*args, **kwargs)

    def __getattr__(self, name):
        if self.supports_operation(name):
            return getattr(self.instance, name)
        raise AttributeError(name)

    def close(self):
        close = getattr(self.instance, "close", None)
        if callable(close):
            close()

    def stop(self):
        return self.close()


PROVIDER_SETTINGS_SCHEMA = (
    ("enabled", {"type": "boolean", "label": "provider.settings.enabled"}),
)


SERVICE_TASK_OPERATIONS = (
    ("service_autoname", ("prompt",)),
    ("service_commit_message", ("prompt",)),
)
SERVICE_TASK_CAPABILITIES = frozenset(name for name, _ in SERVICE_TASK_OPERATIONS)


BUILTIN_PROVIDERS = (
    ProviderDefinition(
        "copilot", "GitHub Copilot",
        "/api/providers/copilot/icon",
        ("ask", "agent", "plan", "autopilot"),
        frozenset({
            "bureau_mcp", "images", "image_generation", "text_files", "binary_files", "model_catalog",
            "image_generation_quality",
            "auto_tier_catalog", "permissions", "plan", "abort", "rename", "rewind",
            "change_directory", "copy", "context_usage",
            "transfer", "git_commands", "image_prompt_marker", "working_directory",
            "copilot_sdk_runner", "session_instructions", "steering", "queue", "composer_commands",
            "skill_management",
            *SERVICE_TASK_CAPABILITIES,
        }),
        legacy_ids=("cli",),
        model_storage_key="copilot-model",
        statistics=("copilot_account", "local", "model_prices"),
        mono_icon="/api/providers/copilot/mono-icon",
        label_key="provider.copilot.label",
        labels=(
            ("provider.copilot.label", "provider.copilot.label"),
            ("provider.settings.enabled", "provider.settings.enabled"),
        ),
        settings_schema=PROVIDER_SETTINGS_SCHEMA,
        operations=frozenset({
            "list_chats", "history", "autoname_messages", "create_chat", "persist_chat",
            "notification_metadata", "rename", "delete_session", "model_catalog",
            "read_native_chat", "ensure_chat_import", "list_rewind_points",
            "preview_rewind", "rewind_session", "steer_turn", "abort_turn", "stream",
            "stream_async", "prompt", "usage_status",
            "account_statistics", "session_statistics", "model_prices",
            "capture_rewind_usage_exclusions", "attach_message_usage",
            "read_local_usage_events",
            "auto_tiers",
            "cli_version", "sdk_status",
            "composer_commands", "parse_chat_command",
            "is_busy", "active_directories", "copy_details", "copy_session", "transfer_session",
            "transfer_transcript_path", "validate_transfer_transcript",
            "receive_transfer", "rollback_transfer_import", "remove_transfer_staging",
        }),
        capability_operations=(
            ("rename", ("rename",)),
            ("steering", ("steer_turn",)),
            ("copy", ("copy_details", "copy_session")),
            ("model_catalog", ("model_catalog",)),
            ("auto_tier_catalog", ("auto_tiers",)),
            ("copilot_sdk_runner", ("stream",)),
            ("context_usage", ("usage_status",)),
            ("composer_commands", ("composer_commands", "parse_chat_command")),
            *SERVICE_TASK_OPERATIONS,
        ),
    ),
    ProviderDefinition(
        "studio", "Copilot Studio", "/api/providers/studio/icon",
        ("agent",), frozenset({
            "rename", "submission", *SERVICE_TASK_CAPABILITIES,
        }),
        mono_icon="/api/providers/studio/mono-icon",
        label_key="provider.studio.label",
        labels=(
            ("provider.studio.label", "provider.studio.label"),
            ("provider.settings.enabled", "provider.settings.enabled"),
        ),
        settings_schema=PROVIDER_SETTINGS_SCHEMA,
        operations=frozenset({
            "list_chats", "history", "autoname_messages", "create_chat", "persist_chat",
            "normalize_mode", "validate_submission", "create_request", "stream", "stream_async",
            "prompt", "rename", "delete_session",
        }),
        capability_operations=(
            ("rename", ("rename",)),
            ("submission", ("validate_submission", "create_request", "stream")),
            *SERVICE_TASK_OPERATIONS,
        ),
    ),
    ProviderDefinition(
        "claude", "Anthropic Claude", "/api/providers/claude/icon",
        ("ask", "agent", "plan", "accept_edits", "auto"),
        frozenset({
            "bureau_mcp", "images", "text_files", "model_catalog", "permissions",
            "abort", "rename", "copy", "transfer", "git_commands",
            "auto_model_preserves_selection", "working_directory", "transient_usage",
            "submission", "reasoning_effort", "plan", "rewind", "rewind_fork",
            "native_session_metadata", "background_tasks",
            "turn_settings", "live_mcp", "steering", "queue", "binary_files",
            "usage_limits", "context_usage",
            *SERVICE_TASK_CAPABILITIES,
        }),
        mode_labels=(
            ("accept_edits", "provider.claude.accept_edits_mode"),
            ("auto", "provider.claude.auto_mode"),
        ),
        mono_icon="/api/providers/claude/mono-icon",
        model_storage_key="claude-model",
        statistics=("plan_limits",),
        short_label="Claude",
        label_key="provider.claude.label",
        labels=(
            ("provider.claude.label", "provider.claude.label"),
            ("provider.claude.short_label", "provider.claude.short_label"),
            ("provider.claude.accept_edits_mode", "provider.claude.accept_edits_mode"),
            ("provider.claude.auto_mode", "provider.claude.auto_mode"),
            ("provider.settings.enabled", "provider.settings.enabled"),
        ),
        settings_schema=PROVIDER_SETTINGS_SCHEMA,
        operations=frozenset({
            "list_chats", "history", "is_busy", "directory_change_allowed",
            "create_chat", "persist_chat", "abort", "list_models", "rename",
            "notification_metadata", "delete_session", "copy_details", "copy_session",
            "transfer_session", "transfer_transcript_path", "remove_transfer_staging",
            "validate_transfer_transcript", "rewrite_transfer_transcript",
            "receive_transfer", "rollback_transfer_import", "submit_chat", "stream", "stream_async",
            "sdk_status", "model_catalog", "validate_reasoning_effort", "approve_plan",
            "rewind_points", "fork_rewind", "rewind_session_exists",
            "session_metadata", "stop_task", "get_turn_settings",
            "update_turn_settings",
            "mcp_status", "toggle_mcp_server", "reconnect_mcp_server", "steer_turn",
            "queue_settings", "queued_request",
            "preview_rewind", "restore_files", "prompt", "usage_status", "plan_limits",
        }),
        capability_operations=(
            ("abort", ("abort",)),
            ("steering", ("steer_turn",)),
            ("queue", ("queue_settings", "queued_request")),
            ("rename", ("rename",)),
            ("copy", ("copy_details", "copy_session")),
            ("model_catalog", ("list_models",)),
            ("submission", ("submit_chat",)),
            *SERVICE_TASK_OPERATIONS,
            ("usage_limits", ("plan_limits",)),
            ("context_usage", ("usage_status",)),
            ("native_session_metadata", ("session_metadata",)),
            ("background_tasks", ("stop_task",)),
            ("turn_settings", ("get_turn_settings", "update_turn_settings")),
            ("live_mcp", (
                "mcp_status", "toggle_mcp_server", "reconnect_mcp_server",
            )),
        ),
        routes=(
            ProviderRoute(
                "/api/chat/jobs/<job_id>/tasks/<task_id>/stop",
                ("POST",), "stop_task",
            ),
            ProviderRoute("/api/statistics/claude/limits", ("GET",), "plan_limits"),
            ProviderRoute(
                "/api/chats/<chat_id>/mcp-status", ("GET",), "mcp_status",
            ),
            ProviderRoute(
                "/api/chats/<chat_id>/mcp-servers/<server_name>/toggle",
                ("PUT",), "toggle_mcp_server",
            ),
            ProviderRoute(
                "/api/chats/<chat_id>/mcp-servers/<server_name>/reconnect",
                ("POST",), "reconnect_mcp_server",
            ),
        ),
    ),
    ProviderDefinition(
        "codex", "OpenAI Codex", "/api/providers/codex/icon",
        ("ask", "agent", "on_request"),
        frozenset({
            "images", "image_generation", "text_files", "model_catalog", "permissions", "rename",
            "abort", "change_directory", "git_commands", "auto_model_preserves_selection",
            "native_thread_metadata", "working_directory", "submission",
            "reasoning_effort", "context_usage", "usage_limits",
            "copy", "rewind", "rewind_fork",
            "steering", "queue",
            *SERVICE_TASK_CAPABILITIES,
        }),
        mode_labels=(("ask", "provider.codex.ask_mode"), ("on_request", "provider.codex.on_request_mode")),
        mono_icon="/api/providers/codex/mono-icon",
        model_storage_key="codex-model",
        statistics=("codex_account", "plan_limits"),
        auto_model_label="provider.codex.auto_model",
        short_label="Codex",
        label_key="provider.codex.label",
        labels=(
            ("provider.codex.label", "provider.codex.label"),
            ("provider.codex.short_label", "provider.codex.short_label"),
            ("provider.codex.ask_mode", "provider.codex.ask_mode"),
            ("provider.codex.on_request_mode", "provider.codex.on_request_mode"),
            ("provider.codex.auto_model", "provider.codex.auto_model"),
            ("provider.settings.enabled", "provider.settings.enabled"),
        ),
        settings_schema=PROVIDER_SETTINGS_SCHEMA,
        operations=frozenset({
            "list_chats", "history", "create_chat", "persist_chat", "validate_submission",
            "create_request", "stream", "stream_async", "abort", "delete_session", "list_models",
            "rename", "native_metadata", "account", "account_usage", "prompt",
            "model_catalog", "validate_reasoning_effort", "usage_status", "plan_limits",
            "is_busy", "copy_details", "copy_session",
            "rewind_points", "fork_rewind", "valid_rewind_event_id",
            "steering_ready", "steer_turn", "queue_settings", "queued_request",
        }),
        capability_operations=(
            ("abort", ("abort",)),
            ("steering", ("steering_ready", "steer_turn")),
            ("queue", ("queue_settings", "queued_request")),
            ("rename", ("rename",)),
            ("model_catalog", ("model_catalog",)),
            ("reasoning_effort", ("validate_reasoning_effort",)),
            ("context_usage", ("usage_status",)),
            ("usage_limits", ("plan_limits",)),
            ("submission", ("validate_submission", "create_request", "stream")),
            ("copy", ("is_busy", "copy_details", "copy_session")),
            ("rewind_fork", ("is_busy", "rewind_points", "fork_rewind")),
            *SERVICE_TASK_OPERATIONS,
        ),
        routes=(ProviderRoute("/api/statistics/codex/limits", ("GET",), "plan_limits"),),
    ),
    ProviderDefinition(
        "antigravity", "Google Antigravity",
        "/api/providers/antigravity/icon",
        ("agent",),
        frozenset({
            "images", "image_generation", "text_files", "model_catalog", "permissions", "abort",
            "git_commands", "auto_model_preserves_selection",
            "working_directory", "submission", *SERVICE_TASK_CAPABILITIES,
        }),
        model_storage_key="antigravity-model",
        auto_model_label="provider.antigravity.auto_model",
        short_label="Antigravity",
        mono_icon="/api/providers/antigravity/mono-icon",
        label_key="provider.antigravity.label",
        labels=(
            ("provider.antigravity.label", "provider.antigravity.label"),
            ("provider.antigravity.short_label", "provider.antigravity.short_label"),
            ("provider.antigravity.auto_model", "provider.antigravity.auto_model"),
            ("provider.settings.enabled", "provider.settings.enabled"),
        ),
        settings_schema=PROVIDER_SETTINGS_SCHEMA,
        operations=frozenset({
            "attach_usage", "list_chats", "history", "create_chat", "persist_chat",
            "validate_submission", "create_request", "stream", "stream_async", "abort", "delete_session",
            "list_models", "prompt",
        }),
        capability_operations=(
            ("abort", ("abort",)),
            ("model_catalog", ("list_models",)),
            ("submission", ("validate_submission", "create_request", "stream")),
            *SERVICE_TASK_OPERATIONS,
        ),
    ),
)


class ProviderRegistry:
    def __init__(self, definitions=()):
        self._definitions = {}
        self._adapters = {}
        self._modules = {}
        self._routes = {}
        for definition in definitions:
            self.register_definition(definition)

    def register_definition(self, definition):
        if not isinstance(definition, ProviderDefinition):
            raise TypeError("definizione provider non valida")
        if not isinstance(definition.id, str) or not definition.id:
            raise ValueError("ID provider non valido")
        if definition.id in self._definitions:
            raise ValueError(f"provider già registrato: {definition.id}")
        if any(
            definition.id in registered.legacy_ids
            for registered in self._definitions.values()
        ):
            raise ValueError(f"ID provider in conflitto con un alias: {definition.id}")
        if any(not isinstance(mode, str) or not mode for mode in definition.modes):
            raise ValueError(f"modalità provider non valide: {definition.id}")
        if len(set(definition.modes)) != len(definition.modes):
            raise ValueError(f"modalità provider duplicate: {definition.id}")
        if (
            any(not isinstance(item, str) or not item for item in definition.statistics)
            or len(set(definition.statistics)) != len(definition.statistics)
        ):
            raise ValueError(f"statistiche provider non valide: {definition.id}")
        if (
            any(not isinstance(alias, str) or not alias for alias in definition.legacy_ids)
            or len(set(definition.legacy_ids)) != len(definition.legacy_ids)
            or any(
                alias in self._definitions or any(
                    alias in registered.legacy_ids
                    for registered in self._definitions.values()
                )
                for alias in definition.legacy_ids
            )
        ):
            raise ValueError(f"alias provider non valido: {definition.id}")
        if definition.label_key and definition.label_key not in dict(definition.labels):
            raise ValueError(f"chiave etichetta assente: {definition.id}")
        if len(dict(definition.labels)) != len(definition.labels):
            raise ValueError(f"chiavi etichetta duplicate: {definition.id}")
        if len(dict(definition.settings_schema)) != len(definition.settings_schema):
            raise ValueError(f"campi impostazione duplicate: {definition.id}")
        for capability, operations in definition.capability_operations:
            if capability not in definition.capabilities:
                raise ValueError(
                    f"capability non dichiarata nel manifesto: {definition.id}.{capability}"
                )
            if not set(operations).issubset(definition.operations):
                raise ValueError(
                    f"operazione capability non dichiarata: {definition.id}.{capability}"
                )
        for route in definition.routes:
            if not isinstance(route, ProviderRoute):
                raise TypeError("route provider non valida")
            if (
                not isinstance(route.path, str)
                or not route.path.startswith("/api/")
                or not isinstance(route.methods, tuple)
                or not route.methods
                or not isinstance(route.operation, str)
                or not route.operation
                or any(
                    not isinstance(method, str) or not method
                    for method in route.methods
                )
            ):
                raise ValueError(
                    f"route provider non valida: {definition.id}.{route.path}"
                )
            if route.operation not in definition.operations:
                raise ValueError(
                    f"operazione route non dichiarata: "
                    f"{definition.id}.{route.operation}"
                )
            if not route.authenticated:
                raise ValueError(
                    f"route provider non protetta: {definition.id}.{route.path}"
                )
            if (
                any(method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
                    for method in route.methods)
                and not route.mutation_protected
            ):
                raise ValueError(
                    f"mutazione provider non protetta: {definition.id}.{route.path}"
                )
            normalized_methods = {method.upper() for method in route.methods}
            existing = self._routes.get(route.path, set())
            if existing.intersection(normalized_methods):
                raise ValueError(f"route provider già registrata: {route.path}")
        for route in definition.routes:
            self._routes.setdefault(route.path, set()).update(
                method.upper() for method in route.methods
            )
        self._definitions[definition.id] = definition

    def register_adapter(self, provider_id, adapter):
        if provider_id not in self._definitions or provider_id in self._adapters:
            raise ValueError(f"registrazione adapter provider non valida: {provider_id}")
        if getattr(adapter, "provider_id", None) != provider_id:
            raise ValueError("ID adapter e provider non corrispondono")
        definition = self._definitions[provider_id]
        module = ProviderModule(definition, adapter)
        missing_operations = [
            operation for operation in definition.operations
            if not callable(getattr(adapter, operation, None))
        ]
        if missing_operations:
            raise ValueError(
                f"operazioni provider non implementate: {provider_id}."
                + ", ".join(sorted(missing_operations))
            )
        for capability, operations in definition.capability_operations:
            if not all(module.supports_operation(operation) for operation in operations):
                raise ValueError(
                    f"capability senza implementazione: {provider_id}.{capability}"
                )
        self._adapters[provider_id] = adapter
        self._modules[provider_id] = module

    def register_module(self, manifest, instance):
        self.register_definition(manifest)
        try:
            self.register_adapter(manifest.id, instance)
        except Exception:
            del self._definitions[manifest.id]
            for route in manifest.routes:
                registered = self._routes.get(route.path)
                if registered is not None:
                    registered.difference_update(
                        method.upper() for method in route.methods
                    )
                    if not registered:
                        del self._routes[route.path]
            raise

    def replace_adapter(self, provider_id, adapter):
        if provider_id not in self._adapters:
            raise ValueError(f"adapter provider non registrato: {provider_id}")
        if getattr(adapter, "provider_id", None) != provider_id:
            raise ValueError("ID adapter e provider non corrispondono")
        module = ProviderModule(self._definitions[provider_id], adapter)
        missing_operations = [
            operation for operation in module.manifest.operations
            if not module.supports_operation(operation)
        ]
        if missing_operations:
            raise ValueError(
                f"operazioni provider non implementate: {provider_id}."
                + ", ".join(sorted(missing_operations))
            )
        self._adapters[provider_id] = adapter
        self._modules[provider_id] = module

    def canonical_id(self, provider_id):
        for definition in self._definitions.values():
            if provider_id in definition.legacy_ids:
                return definition.id
        return provider_id

    def definition(self, provider_id):
        return self._definitions.get(self.canonical_id(provider_id))

    def module(self, provider_id):
        return self._modules.get(self.canonical_id(provider_id))

    def adapter(self, provider_id):
        return self._adapters.get(self.canonical_id(provider_id))

    def adapter_for_request(self, request):
        for adapter in self._adapters.values():
            if adapter.accepts_request(request):
                return adapter
        return None

    def module_for_request(self, request):
        for module in self._modules.values():
            if module.accepts_request(request):
                return module
        return None

    def ids(self):
        return tuple(self._definitions)

    def public_catalog(self):
        return [definition.public_data() for definition in self._definitions.values()]

    def close_adapters(self):
        errors = []
        for module in reversed(tuple(self._modules.values())):
            try:
                module.close()
            except Exception as exc:
                errors.append(exc)
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise ExceptionGroup("Chiusura dei provider fallita", errors)
