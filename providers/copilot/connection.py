"""Processo SDK condiviso dalle operazioni del provider Copilot."""

import asyncio
import math
import os
import tempfile
import threading
import time
import uuid
from datetime import datetime, timezone

from process_support import lock_exclusive_nonblocking

from bureau.core.service_result import LocalizedRuntimeError, localized_message, raise_runtime_failure
from .commands import list_commands
from .models import AUTO_TIER_CACHE_SECONDS, COPILOT_AUTO_TIER_FLAGS, nonnegative_number


class CopilotConnection:
    def __init__(self, *, profile, command, logger, host):
        self.profile = profile
        self.command = command
        self.logger = logger
        self.host = host
        self.lock = threading.Lock()
        self.loop = None
        self.thread = None
        self.client = None
        self.owner_file = None
        self.active = set()
        self.failure = None
        self.client_lock = None
        self.tasks = set()
        self.closing = False
        self.generation = str(uuid.uuid4())
        self.turns = {}
        self.sessions_by_job = {}
        self.blocked_sessions = set()
        self.auto_tiers_cache = None

    def start(self):
        with self.lock:
            if self.closing:
                raise LocalizedRuntimeError("provider.copilot.error.closing")
            if self.failure:
                raise_runtime_failure(self.failure)
            if self.loop is not None:
                return
            owner = (self.profile() / "bureau-sdk.lock").open("a")
            try:
                os.chmod(owner.name, 0o600)
                lock_exclusive_nonblocking(owner)
            except Exception:
                owner.close()
                raise
            try:
                self.host.start()
                loop, thread = self.host.loop, self.host.thread
            except BaseException:
                owner.close()
                raise
            self.owner_file, self.loop, self.thread = owner, loop, thread

    def run(self, operation, timeout=30):
        self.start()
        return self.host.run(operation, timeout=timeout)

    async def get_client(self):
        if self.client_lock is None:
            self.client_lock = asyncio.Lock()
        async with self.client_lock:
            return await self.start_client()

    async def start_client(self):
        if self.client is None:
            from copilot import CopilotClient, RuntimeConnection

            client = CopilotClient(
                mode="coding-agent",
                runtime=RuntimeConnection.for_spawned_stdio(
                    path=self.command(), base_directory=str(self.profile()),
                ),
            )
            try:
                await asyncio.wait_for(client.start(), 30)
                status = await asyncio.wait_for(client.get_status(), 10)
                if status.protocol_version != 4:
                    raise LocalizedRuntimeError(
                        "provider.copilot.error.protocol",
                        {"required": 4, "received": status.protocol_version},
                    )
            except BaseException:
                await asyncio.wait_for(client.stop(), 15)
                raise
            self.client = client
        return self.client

    def close(self):
        with self.lock:
            if self.loop is None:
                return
            self.closing = True
            try:
                async def shutdown():
                    pending = list(self.tasks)
                    for task in pending:
                        task.cancel()
                    if pending:
                        await asyncio.gather(*pending, return_exceptions=True)
                    if self.client is not None:
                        await self.client.stop()

                self.host.run(shutdown, timeout=40)
            except Exception:
                self.failure = localized_message("provider.copilot.error.closeUnconfirmed")
                self.logger.exception("Chiusura SDK non confermata")
                raise
            else:
                self.owner_file.close()
                self.loop = self.thread = self.owner_file = self.client = None
                self.client_lock = None
                self.closing = False
                self.generation = str(uuid.uuid4())

    async def list_sessions(self):
        client = await self.get_client()
        return await client.list_sessions()

    async def list_models(self):
        client = await self.get_client()
        return await client.list_models()

    async def list_commands(self, working_directory):
        from copilot import JsonRpcError
        from copilot._jsonrpc import ProcessExitedError

        client = await self.get_client()
        try:
            return await list_commands(client, working_directory, str(self.profile()))
        except (JsonRpcError, ProcessExitedError) as exc:
            raise RuntimeError(str(exc)) from exc

    async def get_account_statistics(self):
        from copilot.rpc import AccountGetQuotaRequest

        client = await self.get_client()
        result = await client.rpc.account.get_quota(AccountGetQuotaRequest())
        quotas = []
        for name, snapshot in result.quota_snapshots.items():
            if (
                snapshot.entitlement_requests < -1
                or snapshot.used_requests < 0
                or not math.isfinite(snapshot.remaining_percentage)
                or not 0 <= snapshot.remaining_percentage <= 100
                or not math.isfinite(snapshot.overage)
                or snapshot.overage < 0
            ):
                raise ValueError("snapshot della quota account non valido")
            quotas.append({
                "type": name,
                "entitlement": snapshot.entitlement_requests,
                "used": snapshot.used_requests,
                "unlimited": snapshot.is_unlimited_entitlement
                    or snapshot.entitlement_requests == -1,
                "remaining_percentage": snapshot.remaining_percentage,
                "reset_date": snapshot.reset_date,
                "overage": snapshot.overage,
                "overage_allowed": snapshot.overage_allowed_with_exhausted_quota,
                "usage_allowed": snapshot.usage_allowed_with_exhausted_quota,
            })
        return {
            "status": "disponibile" if quotas else "non_disponibile",
            "source": "Copilot SDK account.getQuota",
            "scope": localized_message("provider.copilot.stats.accountScope"),
            "unit": localized_message("provider.copilot.stats.requests"),
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "quotas": quotas,
            "message": localized_message(
                "provider.copilot.stats.accountAvailable"
                if quotas else "provider.copilot.stats.accountEmpty"
            ),
        }

    async def service_prompt(self, session_id, cwd, prompt):
        client = await self.get_client()
        handle = await client.create_session(
            model="auto", working_directory=cwd, session_id=session_id,
            config_directory=str(self.profile()), enable_config_discovery=False,
            skills={"enabled": False},
            tools={"available_tools": []},
            mcp={"disabled_servers": ["github-mcp-server", "githubiq"]},
        )
        completed = False
        try:
            try:
                response = await handle.send_and_wait(prompt, timeout=90)
            except Exception as exc:
                # session.error in the SDK uses Exception, not a dedicated error class.
                if type(exc) is not Exception:
                    raise
                raise RuntimeError(str(exc)) from exc
            completed = True
            if response is None or not isinstance(response.data.content, str) or not response.data.content:
                raise LocalizedRuntimeError("provider.copilot.error.noResponse")
            return response.data.content
        finally:
            try:
                if not completed:
                    await handle.abort()
            finally:
                try:
                    await handle.disconnect()
                finally:
                    await client.delete_session(handle.session_id)

    async def list_auto_tiers(self):
        cached = self.auto_tiers_cache
        if (cached and cached[0] == self.generation
                and time.monotonic() - cached[1] < AUTO_TIER_CACHE_SECONDS):
            return cached[2]
        client = await self.get_client()
        if self.failure:
            raise_runtime_failure(self.failure)
        # The tier catalog only exists per session: a temporary session is needed.
        with tempfile.TemporaryDirectory(prefix="bureau-auto-tiers-") as cwd:
            session_handle = await client.create_session(
                model="auto", working_directory=cwd, config_directory=str(self.profile()),
                tools={"available_tools": []},
                experiments={"flags": dict(COPILOT_AUTO_TIER_FLAGS)},
            )
            try:
                catalog = await session_handle.rpc.model.list()
            finally:
                try:
                    await session_handle.disconnect()
                finally:
                    await client.delete_session(session_handle.session_id)
        metadata = catalog.auto
        self.auto_tiers_cache = (self.generation, time.monotonic(), metadata)
        return metadata

    async def list_model_prices(self):
        from copilot.rpc import ModelsListRequest

        client = await self.get_client()
        result = await asyncio.wait_for(
            client.rpc.models.list(ModelsListRequest(), timeout=15), 20,
        )
        models = []
        for model in getattr(result, "models", []):
            billing = getattr(model, "billing", None)
            prices = getattr(billing, "token_prices", None) if billing else None
            if prices is None:
                continue
            values = {}
            for key in (
                "batch_size", "input_price", "output_price", "cache_price",
                "cache_read_price", "cache_write_price", "cache_write1_h_price",
            ):
                value = getattr(prices, key, None)
                if key == "batch_size":
                    values[key] = value if type(value) is int and value > 0 else None
                else:
                    values[key] = nonnegative_number(value)
            models.append({
                "id": model.id,
                "name": model.name,
                "billing": {
                    "multiplier": nonnegative_number(
                        getattr(billing, "multiplier", None)
                    ),
                    "discount_percent": nonnegative_number(
                        getattr(billing, "discount_percent", None)
                    ),
                    "token_prices": values,
                },
            })
        models.sort(key=lambda item: item["id"])
        return {
            "source": "Copilot SDK models.list",
            "scope": localized_message("provider.copilot.stats.modelScope"),
            "unit": localized_message("provider.copilot.stats.modelUnit"),
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "models": models,
        }
