"""Claude SDK questions backed by Bureau's interactive job state."""

import asyncio
import json
import time
import uuid

from bureau.core.service_result import LocalizedRuntimeError


class ClaudeInteractionTurn:
    def __init__(self, manager, chat_id, job_id):
        self.manager = manager
        self.chat_id = chat_id
        self.job_id = job_id
        self.waiters = {}
        self.resolution_lock = asyncio.Lock()
        self.creation_lock = asyncio.Lock()
        self.closed = False
        self.failure = None
        self.human_seconds = 0
        self.last_tick = time.monotonic()
        self.delivered = []
        # SDK message uuid -> Bureau steer request id, until the CLI echoes it back.
        self.steers = {}

    @property
    def abort_requested(self):
        return self.job_id in self.manager.interrupt_requested

    def account_time(self):
        now = time.monotonic()
        if self.waiters:
            self.human_seconds += now - self.last_tick
        self.last_tick = now

    def fail(self, error):
        self.failure = self.failure or error

    async def update(self, interaction_id, status):
        def write(db):
            db.execute(
                "UPDATE job_interactions SET status = ?, updated_at = ? WHERE id = ?",
                (status, time.time(), interaction_id),
            )
        await self.manager.run_db(write)
        self.manager.publish(self.job_id)

    async def ask(
        self, question, choices, multi, descriptions, *,
        allow_freeform=True, choice_labels=None,
    ):
        if not self.job_id or self.closed or self.failure:
            raise LocalizedRuntimeError("provider.claude.interaction.unavailable")
        self.account_time()
        duration = min(
            self.manager.human_request_timeout,
            self.manager.human_job_timeout - self.human_seconds,
        )
        if duration <= 0:
            raise LocalizedRuntimeError("provider.claude.interaction.expired")
        interaction_id = str(uuid.uuid4())
        now = time.time()
        future = asyncio.get_running_loop().create_future()
        self.waiters[interaction_id] = (future, time.monotonic() + duration)
        payload = {
            "question": question, "choices": choices,
            "choice_descriptions": descriptions,
            "allow_freeform": allow_freeform, "multi_select": multi,
            "choice_labels": choice_labels or {},
        }

        def insert(db):
            db.execute(
                "INSERT INTO job_interactions "
                "(id, chat_id, job_id, sdk_id, generation, kind, payload, status, "
                "expires_at, created_at, updated_at) VALUES (?, ?, ?, ?, ?, 'question', ?, 'pending', ?, ?, ?)",
                (interaction_id, self.chat_id, self.job_id, interaction_id,
                 self.manager.generation, json.dumps(payload), now + duration, now, now),
            )

        try:
            async with self.creation_lock:
                if self.closed:
                    raise LocalizedRuntimeError("provider.claude.interaction.unavailable")
                insertion = asyncio.create_task(self.manager.run_db(insert))
                try:
                    await asyncio.shield(insertion)
                except asyncio.CancelledError:
                    await insertion
                    raise
            self.manager.publish(self.job_id)
            await asyncio.to_thread(self.manager.notify, self.chat_id, interaction_id)
            decision = await asyncio.wait_for(asyncio.shield(future), duration)
            if self.failure or decision["action"] == "cancel":
                raise LocalizedRuntimeError("provider.claude.interaction.cancelled")
            return decision["answer"], interaction_id
        except TimeoutError:
            await self.update(interaction_id, "expired")
            raise LocalizedRuntimeError("provider.claude.interaction.expired") from None
        finally:
            self.account_time()
            self.waiters.pop(interaction_id, None)
            if not future.done():
                future.cancel()

    async def deliver(self, ids):
        if not ids:
            return
        def write(db):
            db.executemany(
                "UPDATE job_interactions SET delivered_at = ?, updated_at = ? "
                "WHERE id = ? AND status = 'resolving'",
                [(time.time(), time.time(), item) for item in ids],
            )
        await self.manager.run_db(write)
        self.delivered.extend(ids)
        self.manager.publish(self.job_id)

    async def confirm(self):
        ids, self.delivered = self.delivered, []
        if not ids:
            return
        def write(db):
            db.executemany(
                "UPDATE job_interactions SET status = 'resolved', confirmed_at = ?, "
                "updated_at = ? WHERE id = ? AND status = 'resolving'",
                [(time.time(), time.time(), item) for item in ids],
            )
        await self.manager.run_db(write)
        self.manager.publish(self.job_id)

    async def close(self):
        self.closed = True
        for future, _ in self.waiters.values():
            if not future.done():
                future.cancel()
        if self.job_id:
            def interrupt(db):
                db.execute(
                    "UPDATE job_interactions SET status = 'interrupted', updated_at = ? "
                    "WHERE job_id = ? AND status IN ('pending', 'resolving')",
                    (time.time(), self.job_id),
                )
            async with self.creation_lock:
                await self.manager.run_db(interrupt)
