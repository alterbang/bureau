"""Correlazione e consegna delle risposte interattive nei turni Copilot modulari."""

import asyncio
import base64
import json
import sqlite3
import time
import uuid

from bureau.core.service_result import LocalizedError, LocalizedRuntimeError


class SdkInteractionTurn:
    """Local futures and durable operational state, never an alternative history."""

    def __init__(self, manager, request, job_id):
        self.manager, self.request, self.job_id = manager, request, job_id
        self.services = manager.services
        self.waiters = {}
        self.native_requests = []
        self.native_request_ready = asyncio.Event()
        self.failure = None
        self.last_tick = time.monotonic()
        self.human_seconds = 0
        self.closed = False
        self.abort_requested = False
        self.autopilot_complete = False
        self.autopilot_stop_reason = None
        self.abort_called = False
        self.abort_confirmed = False
        self.idle_generation = 0
        self.changed = asyncio.Event()
        self.root_message_id = None
        self.root_observed = False
        self.user_message_ids = set()
        self.steers = {}
        self.steers_in_flight = 0
        self.abort_state = "none"
        self.message_ready = asyncio.Event()
        self.resolution_lock = asyncio.Lock()
        self.creation_lock = asyncio.Lock()

    def account_time(self):
        now = time.monotonic()
        elapsed = now - self.last_tick
        if self.waiters:
            self.human_seconds += elapsed
        self.last_tick = now

    def fail(self, message):
        self.failure = self.failure or message

    def raise_failure(self):
        if isinstance(self.failure, LocalizedError):
            raise self.failure
        raise RuntimeError(self.failure)

    async def confirm(self, sdk_id):
        if not self.job_id or not sdk_id:
            return
        try:
            def operation(db):
                db.execute(
                    "UPDATE job_interactions SET status = CASE "
                    "WHEN delivered_at IS NOT NULL THEN 'resolved' ELSE status END, "
                    "confirmed_at = ?, updated_at = ? WHERE job_id = ? AND sdk_id = ? "
                    "AND status IN ('pending', 'resolving')",
                    (time.time(), time.time(), self.job_id, sdk_id),
                )
            await self.services.run_db(operation)
        except sqlite3.Error:
            self.fail(LocalizedRuntimeError("provider.copilot.interaction.confirmationFailed"))
            self.services.logger.exception("Impossibile registrare la conferma del runtime")

    async def deliver(self, interaction_id):
        def operation(db):
            db.execute(
                "UPDATE job_interactions SET status = CASE "
                "WHEN confirmed_at IS NOT NULL THEN 'resolved' ELSE 'resolving' END, "
                "delivered_at = ?, updated_at = ? WHERE id = ?",
                (time.time(), time.time(), interaction_id),
            )
        await self.services.run_db(operation)

    async def update(self, interaction_id, status, **fields):
        def operation(db):
            assignments = ", ".join(f"{key} = ?" for key in fields)
            db.execute(
                "UPDATE job_interactions SET status = ?, updated_at = ?"
                + (", " + assignments if assignments else "") + " WHERE id = ?",
                (status, time.time(), *fields.values(), interaction_id),
            )
        await self.services.run_db(operation)

    def register_native_request(self, kind, detail, sdk_id):
        self.native_requests.append((kind, detail, sdk_id))
        self.native_request_ready.set()

    async def observe_user_message(self, sdk_id):
        if not sdk_id:
            return
        self.user_message_ids.add(sdk_id)
        if sdk_id == self.root_message_id:
            self.root_observed = True
        steer = self.steers.get(sdk_id)
        if steer is not None and steer["observed_idle_generation"] is None:
            steer["observed_idle_generation"] = self.idle_generation
            def operation(db):
                db.execute(
                    "UPDATE job_steers SET status = 'observed', updated_at = ? "
                    "WHERE job_id = ? AND sdk_id = ? AND status = 'sent'",
                    (time.time(), self.job_id, sdk_id),
                )
            await self.services.run_db(operation)
        self.changed.set()

    async def register_steer(self, sdk_id, idle_generation):
        self.steers[sdk_id] = {
            "idle_generation": idle_generation,
            "observed_idle_generation": None,
        }
        if sdk_id in self.user_message_ids:
            await self.observe_user_message(sdk_id)

    def can_finish(self):
        return self.steers_in_flight == 0 and all(
            steer["observed_idle_generation"] is not None
            and self.idle_generation > steer["observed_idle_generation"]
            for steer in self.steers.values()
        )

    async def native_id(self, kind, detail):
        # Il callback RPC puo precedere la notifica dell'evento corrispondente.
        async def matching_request():
            while True:
                for index, (request_kind, request_detail, sdk_id) in enumerate(self.native_requests):
                    if request_kind == kind and request_detail == detail:
                        self.native_requests.pop(index)
                        return sdk_id
                self.native_request_ready.clear()
                await self.native_request_ready.wait()

        try:
            return await asyncio.wait_for(matching_request(), 5)
        except TimeoutError:
            raise LocalizedRuntimeError("provider.copilot.interaction.correlationFailed") from None

    async def ask(self, kind, payload, sdk_id=None):
        if not self.job_id or self.closed or self.failure:
            raise LocalizedRuntimeError("provider.copilot.interaction.unavailable")
        if not sdk_id:
            raise LocalizedRuntimeError("provider.copilot.interaction.correlationFailed")
        self.account_time()
        duration = min(self.services.human_request_timeout, self.services.human_job_timeout - self.human_seconds)
        if duration <= 0:
            self.fail(LocalizedRuntimeError("provider.copilot.error.humanTimeout"))
            self.raise_failure()
        interaction_id = str(uuid.uuid4())
        now = time.time()
        future = asyncio.get_running_loop().create_future()
        deadline = time.monotonic() + duration
        def insert(db):
            db.execute(
                "INSERT INTO job_interactions "
                "(id, chat_id, job_id, sdk_id, generation, kind, payload, status, "
                "expires_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)",
                (interaction_id, self.request.chat_id, self.job_id, sdk_id,
                 self.manager.connection.generation, kind, json.dumps(payload), now + duration, now, now),
            )
        self.waiters[interaction_id] = (future, deadline)
        try:
            async with self.creation_lock:
                if self.closed:
                    raise LocalizedRuntimeError("provider.copilot.interaction.unavailable")
                insertion = asyncio.create_task(self.services.run_db(insert))
                try:
                    await asyncio.shield(insertion)
                except asyncio.CancelledError:
                    await insertion
                    raise
            def notify():
                with self.services.context():
                    self.services.notify("question", self.request.chat_id, interaction_id)
            await asyncio.to_thread(notify)
            decision = await asyncio.wait_for(asyncio.shield(future), duration)
            if self.closed or self.failure or decision["action"] == "cancel":
                if self.failure:
                    self.raise_failure()
                raise LocalizedRuntimeError("provider.copilot.interaction.cancelled")
            await self.deliver(interaction_id)
            return decision
        except TimeoutError:
            await self.update(interaction_id, "expired")
            self.fail(LocalizedRuntimeError("provider.copilot.interaction.expired"))
            self.raise_failure()
        finally:
            self.account_time()
            self.waiters.pop(interaction_id, None)
            if not future.done():
                future.cancel()

    async def user_input(self, request, invocation):
        question, choices = request.get("question"), request.get("choices") or []
        freeform = request.get("allowFreeform", True)
        if (not isinstance(question, str) or not question or len(question) > self.services.interaction_text_limit
                or not isinstance(choices, list) or len(choices) > 100
                or any(not isinstance(choice, str) or not choice or
                       len(choice) > self.services.interaction_text_limit for choice in choices)
                or not isinstance(freeform, bool) or (not choices and not freeform)):
            self.fail(LocalizedRuntimeError("provider.copilot.interaction.invalidQuestion"))
            self.raise_failure()
        try:
            constraints = request.get("imageAttachmentConstraints")
            if constraints is not None:
                def value(name, camel_name):
                    if isinstance(constraints, dict):
                        return constraints.get(camel_name, constraints.get(name))
                    return getattr(constraints, name, None)

                allowed_mime_types = value("allowed_mime_types", "allowedMimeTypes")
                max_bytes_per_image = value("max_bytes_per_image", "maxBytesPerImage")
                max_count = value("max_count", "maxCount")
                if (
                    not isinstance(allowed_mime_types, list)
                    or any(not isinstance(item, str) or not item for item in allowed_mime_types)
                    or not isinstance(max_bytes_per_image, int)
                    or isinstance(max_bytes_per_image, bool)
                    or max_bytes_per_image < 1
                    or not isinstance(max_count, int)
                    or isinstance(max_count, bool)
                    or max_count < 1
                ):
                    self.fail(LocalizedRuntimeError(
                        "provider.copilot.interaction.invalidQuestion",
                    ))
                    self.raise_failure()
                image_constraints = {
                    "allowed_mime_types": allowed_mime_types,
                    "max_bytes_per_image": max_bytes_per_image,
                    "max_count": max_count,
                }
            else:
                image_constraints = None
            decision = await self.ask("question", {
                "question": question, "choices": choices, "allow_freeform": freeform,
                **(
                    {"image_attachment_constraints": image_constraints}
                    if image_constraints else {}
                ),
            }, await self.native_id("question", question))
            response = {
                "answer": decision["answer"],
                "wasFreeform": decision["freeform"],
            }
            if decision.get("attachments"):
                response["attachments"] = [
                    {
                        "type": "image",
                        "data": base64.b64encode(attachment["data"]).decode("ascii"),
                        "mimeType": attachment["mimeType"],
                        "displayName": attachment["displayName"],
                    }
                    for attachment in decision["attachments"]
                ]
            return response
        except Exception as exc:
            self.fail(exc if isinstance(exc, LocalizedError) else str(exc))
            raise

    async def close(self):
        self.closed = True
        for future, _deadline in self.waiters.values():
            if not future.done():
                future.cancel()
        if self.job_id:
            def operation(db):
                db.execute(
                    "UPDATE job_interactions SET status = 'interrupted', updated_at = ? "
                    "WHERE job_id = ? AND status IN ('pending', 'resolving')",
                    (time.time(), self.job_id),
                )
            async with self.creation_lock:
                await self.services.run_db(operation)
