"""Validation of submission parameters for a Copilot chat."""

import json
import re
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from bureau.core.badge_command import badge_prompt, has_badge_arguments, is_badge_command
from bureau.core.image_commands import ImageCommand
from bureau.core.service_result import LocalizedValueError, localized_message


class ChatSubmissionValidator:
    def validate(
        self, data, uploaded, database_factory, *, valid_permissions,
        valid_tool_permissions, chat_modes,
    ):
        message = (data.get("message") or "").strip()
        if not message and not uploaded:
            return None, ({"error": localized_message("api.chat.emptyMessage")}, 400)
        try:
            permissions = valid_permissions(
                json.loads(data.get("permissions", "[]")),
            )
        except json.JSONDecodeError:
            permissions = None
        if permissions is None:
            return None, ({"error": localized_message("api.chat.invalidPermissions")}, 400)
        requested_mode = data.get("mode")
        if requested_mode is not None and (
            not isinstance(requested_mode, str)
            or requested_mode not in chat_modes
        ):
            return None, ({"error": localized_message("api.chat.invalidMode")}, 400)
        try:
            selected_servers = json.loads(data.get("mcp_servers", "[]"))
            requested_tools = json.loads(data.get("tool_permissions", "[]"))
        except json.JSONDecodeError:
            return None, ({"error": localized_message("api.chat.invalidSettings")}, 400)
        if (
            not isinstance(selected_servers, list)
            or len(selected_servers) > 20
            or any(not isinstance(server, str) for server in selected_servers)
            or len(set(selected_servers)) != len(selected_servers)
            or valid_tool_permissions(requested_tools) is None
        ):
            return None, ({"error": localized_message("api.chat.invalidSettings")}, 400)
        db = database_factory()
        known_servers = {
            row["id"] for row in db.execute("SELECT id FROM mcp_servers")
        }
        if any(server not in known_servers for server in selected_servers):
            return None, ({"error": localized_message("api.chat.mcpServersNotFound")}, 400)
        model = (data.get("model") or "auto").strip() or "auto"
        if len(model) > 80 or not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
            return None, ({"error": localized_message("api.chat.invalidModel")}, 400)
        submitted_auto_tier = data.get("auto_tier")
        if submitted_auto_tier is not None:
            submitted_auto_tier = submitted_auto_tier.strip()
            if submitted_auto_tier and not re.fullmatch(
                r"[a-zA-Z0-9._-]{1,80}", submitted_auto_tier,
            ):
                return None, ({"error": localized_message("api.chat.invalidAutoTier")}, 400)
        if "fleet" in data:
            return None, ({"error": localized_message("api.chat.fleetUnsupported")}, 400)
        return {
            "message": message,
            "permissions": permissions,
            "requested_mode": requested_mode,
            "selected_servers": selected_servers,
            "requested_tools": requested_tools,
            "model": model,
            "submitted_auto_tier": submitted_auto_tier,
            "plan": data.get("plan") == "true",
            "db": db,
        }, None


@dataclass
class ChatSubmissionResult:
    payload: dict | None = None
    status: int = 200
    response: object | None = None
    events: object | None = None
    on_close: object | None = None


class ChatSubmissionService:
    def __init__(
        self, *, validator, database_factory, valid_permissions,
        valid_tool_permissions, chat_modes, mode_permissions,
        save_attachments, prepare_attachments, cleanup_attachments,
        valid_session_id, session_state_dir, copilot_providers,
        provider_enabled_error, provider_registry, provider_supports,
        image_types, run_sdk_operation, list_sdk_models, build_chat_args,
        selected_mcp_servers, start_chat_job, dispatch_copilot_stream, sse,
        service_control, job_runtime, logger, current_directory, create_chat_id,
        awareness_file, badge_language,
    ):
        self.validator = validator
        self.database_factory = database_factory
        self.valid_permissions = valid_permissions
        self.valid_tool_permissions = valid_tool_permissions
        self.chat_modes = chat_modes
        self.mode_permissions = mode_permissions
        self.save_attachments = save_attachments
        self.prepare_attachments = prepare_attachments
        self.cleanup_attachments = cleanup_attachments
        self.valid_session_id = valid_session_id
        self.session_state_dir = Path(session_state_dir)
        self.copilot_providers = set(copilot_providers)
        self.provider_enabled_error = provider_enabled_error
        self.provider_registry = provider_registry
        self.provider_supports = provider_supports
        self.image_types = image_types
        self.run_sdk_operation = run_sdk_operation
        self.list_sdk_models = list_sdk_models
        self.build_chat_args = build_chat_args
        self.selected_mcp_servers = selected_mcp_servers
        self.start_chat_job = start_chat_job
        self.dispatch_copilot_stream = dispatch_copilot_stream
        self.sse = sse
        self.service_control = service_control
        self.job_runtime = job_runtime
        self.logger = logger
        self.current_directory = current_directory
        self.create_chat_id = create_chat_id
        self.awareness_file = awareness_file
        self.badge_language = badge_language

    @staticmethod
    def _json(payload, status=200):
        return ChatSubmissionResult(payload=payload, status=status)

    def submit(self, data, uploaded, session_chat_id, set_session_chat):
        submission, error = self.validator.validate(
            data, uploaded, self.database_factory,
            valid_permissions=self.valid_permissions,
            valid_tool_permissions=self.valid_tool_permissions,
            chat_modes=self.chat_modes,
        )
        if error:
            return self._json(*error)
        message = submission["message"]
        image_command = ImageCommand.parse(message)
        permissions = submission["permissions"]
        requested_mode = submission["requested_mode"]
        selected_servers = submission["selected_servers"]
        requested_tools = submission["requested_tools"]
        model = submission["model"]
        submitted_auto_tier = submission["submitted_auto_tier"]
        plan = submission["plan"]
        db = submission["db"]
        attachments = []
        try:
            attachments = self.save_attachments(uploaded)
            copilot_attachments, text_attachments = self.prepare_attachments(
                attachments,
            )
        except (ValueError, OSError) as exc:
            self.cleanup_attachments(attachments)
            if isinstance(exc, OSError):
                self.logger.error("Impossibile salvare l'allegato: %s", exc)
                return self._json(
                    {"error": localized_message("api.chat.attachmentSaveFailed")}, 500,
                )
            return self._json({
                "error": exc.message if isinstance(exc, LocalizedValueError) else str(exc),
            }, 400)
        new_provider = data.get("provider")
        if isinstance(new_provider, str):
            new_provider = self.provider_registry().canonical_id(new_provider)
        if new_provider is not None and (
            new_provider not in self.copilot_providers or data.get("chat_id")
        ):
            self.cleanup_attachments(attachments)
            return self._json(
                {"error": localized_message("api.chat.invalidNewCopilotProvider")},
                400,
            )
        chat_id = (
            None if new_provider
            else data.get("chat_id") or session_chat_id
        )
        if chat_id and not self.valid_session_id(chat_id):
            self.cleanup_attachments(attachments)
            return self._json({"error": localized_message("api.chat.invalidSession")}, 400)
        if not chat_id:
            chat_id = self.create_chat_id()
        set_session_chat(chat_id)
        is_new = not (self.session_state_dir / chat_id).is_dir()
        row = db.execute(
            "SELECT model, pending_plan, tool_permissions, mcp_servers, "
            "working_directory, provider, mode, auto_tier, reasoning_effort, "
            "claude_turn_settings "
            "FROM chats WHERE id = ?",
            (chat_id,),
        ).fetchone()
        provider = row["provider"] if row else new_provider or "copilot"
        error = self.provider_enabled_error(db, provider)
        if error:
            self.cleanup_attachments(attachments)
            return self._json({"error": error[0]}, error[1])
        if "permissions" in data:
            mode = requested_mode or ("agent" if "all" in permissions else "ask")
        else:
            mode = requested_mode or (row["mode"] if row else "agent")
            if mode not in self.mode_permissions:
                self.cleanup_attachments(attachments)
                return self._json({"error": localized_message("api.chat.invalidMode")}, 400)
            permissions = list(self.mode_permissions[mode])
        model = row["model"] or model if row else model
        working_directory = (
            row["working_directory"] if row else
            self.current_directory() if is_new else None
        )
        module = self.provider_registry().module(provider)
        if module is None:
            self.cleanup_attachments(attachments)
            return self._json({
                "error": localized_message("api.chat.providerUnavailable"),
            }, 503)
        if hasattr(module, "normalize_mode"):
            mode = module.normalize_mode(mode)
        native_command = None
        if module.supports_operation("parse_chat_command"):
            try:
                native_command = module.parse_chat_command(
                    message, has_attachments=bool(uploaded), skill=data.get("native_skill") == "true",
                )
            except LocalizedValueError as exc:
                self.cleanup_attachments(attachments)
                return self._json({"error": exc.message}, 400)
            if native_command and native_command.plan:
                plan = True
        if is_badge_command(message):
            error = None
            # The context describes this host: remote agents cannot use it.
            if not module.supports("working_directory"):
                error = "chat.badge.unsupported"
            elif has_badge_arguments(message) or uploaded:
                error = "chat.badge.syntax"
            if error:
                self.cleanup_attachments(attachments)
                return self._json({"error": localized_message(error)}, 400)
            message = badge_prompt(self.awareness_file, self.badge_language(db))
            data = {**data, "opens_chat": (
                is_new if module.supports("copilot_sdk_runner")
                else not module.history(chat_id, working_directory)
            )}
        if image_command:
            error = None
            if not module.supports("image_generation"):
                error = "chat.image.command.unsupported"
            elif plan or mode not in {"agent", "autopilot"}:
                error = "chat.image.command.mode"
            if error:
                self.cleanup_attachments(attachments)
                return self._json({"error": localized_message(error)}, 400)

        native_quality = module.supports("image_generation_quality")

        def image_events(events):
            if not image_command:
                return events
            return image_command.require_image(events, chat_id, self.sse, native_quality=native_quality)

        def turn_prompt(prompt):
            prompt += "".join(text_attachments)
            return image_command.prompt(prompt, native_quality=native_quality) if image_command else prompt

        if module.supports_operation("submit_chat"):
            response = module.submit_chat(
                data, db, row, chat_id, message, mode, permissions,
                selected_servers, model, plan, attachments,
                copilot_attachments, text_attachments,
            )
            return ChatSubmissionResult(response=response)
        if module.supports("submission"):
            error = module.validate_submission(
                plan=plan, mode=mode, permissions=permissions,
                async_request=data.get("async") == "true",
                selected_servers=selected_servers,
                requested_tools=requested_tools,
                attachments=copilot_attachments,
                image_types=self.image_types,
                has_uploads=bool(uploaded),
            )
            if error:
                self.cleanup_attachments(attachments)
                status, message_error = (
                    error if isinstance(error, tuple) else (400, error)
                )
                return self._json({"error": message_error}, status)
            request_options = {}
            effort = row["reasoning_effort"] if row else None
            if module.supports("reasoning_effort"):
                effort = data.get("reasoning_effort", effort) or None
                try:
                    supported = module.validate_reasoning_effort(effort, model=model)
                except (OSError, RuntimeError, TimeoutError, ValueError):
                    self.logger.exception("Cannot verify reasoning effort")
                    self.cleanup_attachments(attachments)
                    return self._json({
                        "error": localized_message("api.chat.modelVerificationUnavailable"),
                    }, 503)
                if not supported:
                    self.cleanup_attachments(attachments)
                    return self._json({
                        "error": localized_message("api.chat.reasoningEffortUnsupported"),
                    }, 400)
                request_options["reasoning_effort"] = effort
            if self.provider_supports(provider, "permissions"):
                db.execute(
                    "UPDATE chats SET permissions = ?, mode = ?, model = ?, reasoning_effort = ? "
                    "WHERE id = ?",
                    (json.dumps(permissions), mode, model, effort, chat_id),
                )
                db.commit()
            args = module.create_request(
                chat_id, model, mode, working_directory, copilot_attachments, **request_options,
            )
            prompt = turn_prompt(message or "Analizza i file allegati.")
            response = self.start_chat_job(
                data, chat_id,
                lambda job_id: image_events(module.stream_async(args, prompt, job_id)),
                attachments, args,
            )
            return ChatSubmissionResult(response=response)
        if mode == "plan" and module.supports("plan"):
            plan = True
        if not module.supports("copilot_sdk_runner"):
            self.cleanup_attachments(attachments)
            return self._json(
                {"error": localized_message("api.chat.submissionUnsupported")},
                400,
            )
        if row and row["pending_plan"]:
            self.cleanup_attachments(attachments)
            return self._json(
                {"error": localized_message("api.chat.pendingPlan")},
                409,
            )
        if row and "mcp_servers" not in data:
            selected_servers = json.loads(row["mcp_servers"])
        if row and "tool_permissions" not in data:
            requested_tools = json.loads(row["tool_permissions"])
        auto_tier = row["auto_tier"] if row else None
        reasoning_effort = row["reasoning_effort"] if row else None
        submitted_reasoning_effort = data.get("reasoning_effort")
        if submitted_reasoning_effort is not None:
            if not isinstance(submitted_reasoning_effort, str):
                self.cleanup_attachments(attachments)
                return self._json(
                    {"error": localized_message("api.chat.invalidReasoningEffort")},
                    400,
                )
            submitted_reasoning_effort = submitted_reasoning_effort.strip()
            if submitted_reasoning_effort:
                if model == "auto":
                    self.cleanup_attachments(attachments)
                    return self._json(
                        {
                            "error": localized_message(
                                "api.chat.reasoningEffortInapplicable",
                            ),
                        },
                        400,
                    )
                try:
                    model_info = next(
                        (
                            item for item in self.run_sdk_operation(
                                self.list_sdk_models(), timeout=30,
                            )
                            if item.id == model
                        ),
                        None,
                    )
                except (OSError, RuntimeError, TimeoutError, ImportError):
                    self.logger.exception(
                        "Impossibile validare lo sforzo di ragionamento",
                    )
                    self.cleanup_attachments(attachments)
                    return self._json(
                        {
                            "error": localized_message(
                                "api.chat.modelVerificationUnavailable",
                            ),
                        },
                        503,
                    )
                if not model_info or submitted_reasoning_effort not in (
                    model_info.supported_reasoning_efforts or []
                ):
                    self.cleanup_attachments(attachments)
                    return self._json(
                        {
                            "error": localized_message(
                                "api.chat.reasoningEffortUnsupported",
                            ),
                        },
                        400,
                    )
                reasoning_effort = submitted_reasoning_effort
            else:
                reasoning_effort = None
        if submitted_auto_tier or (
            submitted_auto_tier == "" and auto_tier is not None
        ):
            auto_tier = submitted_auto_tier
        if mode not in self.chat_modes:
            self.cleanup_attachments(attachments)
            return self._json({
                "error": localized_message("api.chat.invalidMode"),
            }, 400)
        if tuple(permissions) != self.mode_permissions[mode]:
            self.cleanup_attachments(attachments)
            return self._json(
                {
                    "error": localized_message(
                        "api.chat.modePermissionsMismatch",
                    ),
                },
                400,
            )
        now = datetime.now(timezone.utc).isoformat()
        db.execute(
            "INSERT OR IGNORE INTO chats "
            "(id, title, created_at, permissions, working_directory, mode, "
            "provider) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                chat_id, "Sessione Copilot", now, json.dumps(permissions),
                working_directory, mode, provider,
            ),
        )
        db.execute(
            "UPDATE chats SET permissions = ?, mode = ?, mcp_servers = ?, "
            "tool_permissions = ?, model = ?, auto_tier = ?, reasoning_effort = ? "
            "WHERE id = ?",
            (
                json.dumps(permissions), mode, json.dumps(selected_servers),
                json.dumps(requested_tools), model, auto_tier, reasoning_effort,
                chat_id,
            ),
        )
        try:
            args = self.build_chat_args(
                chat_id, is_new, model, permissions, copilot_attachments,
                requested_tools, self.selected_mcp_servers(db, chat_id), plan,
                working_directory=working_directory,
                mode="plan" if native_command and native_command.plan else mode,
                auto_tier=auto_tier, reasoning_effort=reasoning_effort,
            )
        except OSError as exc:
            self.cleanup_attachments(attachments)
            self.logger.error("Impossibile preparare Copilot: %s", exc)
            return self._json(
                {"error": localized_message("job.start_failed")}, 500,
            )
        db.commit()
        if image_command and native_quality and image_command.quality:
            args = replace(args, image_quality=image_command.quality)
        if native_command:
            args = replace(args, native_command=native_command)
        prompt = turn_prompt(message or "Analizza i file allegati.")
        if plan:
            prompt += (
                "\n\nPrepara solo un piano; non modificare file "
                "e non eseguire comandi."
            )

        async def stream_with_chat():
            yield self.sse({
                "type": "chat_created",
                "chat_id": chat_id,
                "title": message[:60] or localized_message("chat.attachment.title"),
                **({"_bureau_localize_title": True} if not message else {}),
            })
            async with aclosing(image_events(self.dispatch_copilot_stream(
                provider, args, prompt, chat_id, model, plan, attachments,
                auto_model=model == "auto",
            ))) as events:
                async for event in events:
                    yield event

        if data.get("async") == "true":
            async def async_events(job_id):
                yield self.sse({
                    "type": "chat_created",
                    "chat_id": chat_id,
                    "title": message[:60] or localized_message("chat.attachment.title"),
                    **({"_bureau_localize_title": True} if not message else {}),
                })
                async with aclosing(image_events(module.stream_async(
                    provider, args, prompt, chat_id, model, plan, attachments,
                    job_id=job_id, auto_model=model == "auto",
                ))) as stream:
                    async for event in stream:
                        yield event

            response = self.start_chat_job(
                data, chat_id, async_events, attachments, args,
            )
            return ChatSubmissionResult(response=response)
        service_control = self.service_control()
        with service_control.restart_lock:
            if service_control.restarting:
                self.cleanup_attachments(attachments)
                return self._json(
                    {"error": localized_message("api.chat.serviceRestarting")},
                    503,
                )
            self.job_runtime().add_direct_stream(chat_id)

        def release_direct_stream():
            self.job_runtime().remove_direct_stream(chat_id)

        def finish_stream():
            try:
                self.cleanup_attachments(attachments)
            finally:
                release_direct_stream()

        return ChatSubmissionResult(
            events=stream_with_chat(), on_close=finish_stream,
        )
