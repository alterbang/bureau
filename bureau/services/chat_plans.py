"""Coordinamento dell'approvazione dei piani di chat."""

import json
from datetime import datetime, timezone

from bureau.core.service_result import localized_message


class ChatPlanService:
    def __init__(
        self, *, provider_enabled_error, provider_registry,
        is_auto_model_response, build_chat_args, selected_mcp_servers,
        start_chat_job,
    ):
        self.provider_enabled_error = provider_enabled_error
        self.provider_registry = provider_registry
        self.is_auto_model_response = is_auto_model_response
        self.build_chat_args = build_chat_args
        self.selected_mcp_servers = selected_mcp_servers
        self.start_chat_job = start_chat_job

    def approve(self, db, data, session_chat_id):
        data = data or {}
        chat_id = data.get("chat_id") or session_chat_id
        row = (
            db.execute(
                "SELECT model, permissions, pending_plan, tool_permissions, "
                "working_directory, auto_tier, reasoning_effort, provider, "
                "claude_turn_settings "
                "FROM chats WHERE id = ?",
                (chat_id,),
            ).fetchone()
            if chat_id else None
        )
        if not row or not row["pending_plan"]:
            return {"error": localized_message("api.job.noPendingPlan")}, 409
        provider = row["provider"]
        error = self.provider_enabled_error(db, provider)
        if error:
            return {"error": error[0]}, error[1]
        provider_id = self.provider_registry.canonical_id(provider)
        module = self.provider_registry.module(provider_id)
        if module is None:
            return {
                "error": localized_message("api.chat.providerUnavailable"),
            }, 503
        if not module.supports("plan"):
            return {
                "error": localized_message("api.chat.planApprovalUnsupported"),
            }, 409
        if module.supports_operation("approve_plan"):
            return module.approve_plan(data, db, row, chat_id), None
        model = row["model"] or "auto"
        native_chat = module.read_native_chat(chat_id)
        if native_chat is None:
            return {"error": localized_message("api.chat.notFound")}, 404
        plan_ts = next(
            (
                message["ts"]
                for message in reversed(native_chat["messages"])
                if message["role"] == "bot"
            ),
            None,
        )
        auto_model = self.is_auto_model_response(db, chat_id, plan_ts)
        now = datetime.now(timezone.utc).isoformat()
        prompt = "Approvo il piano proposto. Procedi con l'implementazione."
        args = self.build_chat_args(
            chat_id, False, model, json.loads(row["permissions"]), [],
            json.loads(row["tool_permissions"]),
            self.selected_mcp_servers(db, chat_id), False,
            working_directory=row["working_directory"],
            auto_tier=row["auto_tier"],
            reasoning_effort=row["reasoning_effort"],
        )
        if data.get("async") is True:
            response = self.start_chat_job(
                data, chat_id,
                lambda job_id: module.stream_async(
                    provider, args, prompt, chat_id, model, False, [],
                    job_id=job_id, auto_model=auto_model,
                ),
                args=args,
            )
            return response, None
        outcome = None
        for event in module.stream(
            provider, args, prompt, chat_id, model, False, [],
            auto_model=auto_model,
        ):
            if not event.startswith("data: "):
                continue
            payload = json.loads(event.removeprefix("data: ").strip())
            if payload["type"] in ("done", "error"):
                outcome = payload
        if outcome is None or outcome["type"] == "error":
            return {
                "error": (
                    localized_message("api.chat.noResponse")
                    if outcome is None else outcome["error"]
                ),
                "chat_id": chat_id,
                "usage": outcome.get("usage") if outcome else None,
            }, 500
        outcome.pop("type")
        outcome["user_ts"] = now
        return outcome, 200
