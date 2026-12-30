"""Translate app-server requests into Bureau job questions."""

import asyncio
import json

from bureau.core.service_result import LocalizedRuntimeError
from providers.interaction_turn import InteractionTurn


USER_INPUT = "item/tool/requestUserInput"
COMMAND = "item/commandExecution/requestApproval"
FILE_CHANGE = "item/fileChange/requestApproval"
PERMISSIONS = "item/permissions/requestApproval"


def unsupported(method):
    return LocalizedRuntimeError("provider.codex.error.unsupportedRequest", {"method": method})


class CodexInteractionTurn(InteractionTurn):
    unavailable = "provider.codex.interaction.unavailable"
    expired = "provider.codex.interaction.expired"
    cancelled = "provider.codex.interaction.cancelled"

    def __init__(self, manager, args, job_id, events):
        super().__init__(manager, args.chat_id, job_id)
        self.events = events
        self.approvals = args.mode == "on_request"
        self.requests = {}
        self.pending = set()
        self.confirmations = {}
        self.serial = asyncio.Lock()
        self.changes = {}

    def observe(self, method, params):
        if params.get("turnId") and not self.active(params):
            return
        item = params.get("item") or {}
        if method == "item/started" and item.get("type") == "fileChange":
            self.changes[item["id"]] = item.get("changes")
        elif method == "item/fileChange/patchUpdated":
            self.changes[params["itemId"]] = params.get("changes")
        elif method == "serverRequest/resolved":
            request_id = params.get("requestId")
            confirmation = self.confirmations.get(request_id)
            if confirmation and not confirmation.done():
                confirmation.set_result(True)
            elif request_id in self.pending and self.chat_id not in self.manager.interrupting:
                failure = LocalizedRuntimeError(self.unavailable)
                self.fail(failure)
                self.events.put_nowait({"method": "bureau/error", "params": {"failure": failure}})

    def start(self, message):
        request_id = message["id"]
        if type(request_id) not in (int, str) or request_id in self.requests:
            return False
        self.pending.add(request_id)
        self.requests[request_id] = asyncio.create_task(self.respond(message))
        return True

    def active(self, params):
        return (
            not self.closed and not self.failure and not self.manager.failure and not self.manager.closing
            and self.manager.turns.get(self.chat_id) == params["turnId"]
            and self.chat_id not in self.manager.interrupting
        )

    async def respond(self, message):
        request_id, method, params = message["id"], message["method"], message["params"]
        try:
            async with self.serial:
                if not self.active(params):
                    return
                if method == USER_INPUT:
                    result, ids = await self.questions(params.get("questions"))
                else:
                    result, ids = await self.approve(method, params)
                if not self.active(params):
                    return
                self.pending.remove(request_id)
                confirmation = asyncio.get_running_loop().create_future()
                self.confirmations[request_id] = confirmation
                await self.manager.send_async({"id": request_id, "result": result})
                await self.deliver(ids)
            if ids and await confirmation:
                await self.confirm(ids)
        except Exception as exc:
            if not isinstance(exc, LocalizedRuntimeError):
                self.manager.logger.exception("Codex request failed: %s", method)
                exc = LocalizedRuntimeError(self.unavailable)
            self.fail(exc)
            self.events.put_nowait({"method": "bureau/error", "params": {"failure": exc}})
            if request_id in self.pending:
                self.pending.remove(request_id)
                await self.manager.send_async({
                    "id": request_id, "error": {"code": -32602, "message": str(exc)},
                })

    def text(self, value):
        return isinstance(value, str) and value.strip() and len(value) <= self.manager.interaction_text_limit

    async def questions(self, questions):
        if not isinstance(questions, list) or not 1 <= len(questions) <= 10:
            raise unsupported(USER_INPUT)
        prompts = {}
        for question in questions:
            if (not isinstance(question, dict) or question.get("isSecret", False) is not False
                    or not self.text(question.get("question")) or not self.text(question.get("id"))
                    or question["id"] in prompts):
                raise unsupported(USER_INPUT)
            options = question.get("options")
            if options is not None and (not isinstance(options, list) or len(options) > 50):
                raise unsupported(USER_INPUT)
            descriptions = {}
            for option in options or []:
                if not isinstance(option, dict) or not self.text(option.get("label")):
                    raise unsupported(USER_INPUT)
                label, description = option["label"], option.get("description", "")
                if label in descriptions or (description != "" and not self.text(description)):
                    raise unsupported(USER_INPUT)
                descriptions[label] = description
            prompts[question["id"]] = (
                question["question"], descriptions, not options or question.get("isOther") is True,
            )
        answers, ids = {}, []
        for key, (text, descriptions, freeform) in prompts.items():
            answer, interaction_id = await self.ask(
                text, list(descriptions), False, descriptions, allow_freeform=freeform,
            )
            answers[key] = {"answers": [answer]}
            ids.append(interaction_id)
        return {"answers": answers}, ids

    async def approve(self, method, params):
        denied = {"permissions": {}, "scope": "turn"} if method == PERMISSIONS else {"decision": "decline"}
        if not self.approvals:
            return denied, []
        details = {k: v for k, v in params.items() if v is not None and k not in {
            "threadId", "turnId", "itemId", "startedAtMs", "approvalId", "commandActions",
            "proposedExecpolicyAmendment", "proposedNetworkPolicyAmendments", "availableDecisions",
        }}
        if method == COMMAND:
            decisions = params.get("availableDecisions")
            if (params.get("kind", "command") != "command" or not self.text(params.get("command"))
                    or (decisions is not None and (not isinstance(decisions, list) or "accept" not in decisions))):
                return denied, []
        elif method == FILE_CHANGE:
            changes = self.changes.get(params["itemId"])
            if (not isinstance(changes, list) or not changes or params.get("grantRoot")
                    or any(not isinstance(change, dict) or not self.text(change.get("path"))
                           for change in changes)):
                return denied, []
            details["changes"] = changes
        elif method == PERMISSIONS:
            profile = params.get("permissions")
            if (not isinstance(profile, dict) or not any(profile.values())
                    or set(profile) - {"network", "fileSystem"}
                    or any(value is not None and not isinstance(value, dict) for value in profile.values())):
                return denied, []
            details["scope"] = "turn"
        else:
            raise unsupported(method)
        # A fenced JSON block keeps untrusted commands and diffs out of Markdown.
        encoded = json.dumps(details, ensure_ascii=False, indent=2).replace("`", "\\u0060")
        question = f"{method}\n\n```json\n{encoded}\n```"
        if not self.text(question):
            raise unsupported(method)
        answer, interaction_id = await self.ask(
            question, ["allow", "deny"], False, {}, allow_freeform=False,
            choice_labels={"allow": "job.interaction.allow", "deny": "job.interaction.deny"},
        )
        if answer != "allow":
            return denied, [interaction_id]
        if method == FILE_CHANGE and changes != self.changes.get(params["itemId"]):
            return denied, [interaction_id]
        if method == PERMISSIONS:
            return {"permissions": profile, "scope": "turn"}, [interaction_id]
        return {"decision": "accept"}, [interaction_id]

    async def close(self):
        self.closed = True
        for request_id in self.pending:
            self.requests[request_id].cancel()
        for confirmation in self.confirmations.values():
            if not confirmation.done():
                confirmation.set_result(False)
        await asyncio.gather(*self.requests.values(), return_exceptions=True)
        if self.requests:
            await super().close()
