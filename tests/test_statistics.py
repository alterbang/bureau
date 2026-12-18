import isolated_env
import asyncio
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo
from bureau.core.service_result import localized_message
from bureau.services.usage_statistics import UsageStatisticsService


class StatisticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)
        cls.usage_db = cls.backend.COPILOT_DIR / "session-store.db"
        with closing(sqlite3.connect(cls.usage_db)) as db, db:
            db.execute(
                "CREATE TABLE assistant_usage_events ("
                "id INTEGER PRIMARY KEY, session_id TEXT, created_at TEXT, "
                "total_nano_aiu INTEGER, model TEXT, input_tokens INTEGER, "
                "output_tokens INTEGER, cache_read_tokens INTEGER, "
                "cache_write_tokens INTEGER)"
            )

    def setUp(self):
        with closing(sqlite3.connect(self.usage_db)) as db, db:
            db.execute("DELETE FROM assistant_usage_events")
        self.configure_service()
        with self.backend.DATABASE_SCOPE.open():
            self.backend.get_db().commit()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)
        self.addCleanup(self.client.put, "/api/language", json={"language": "en"})

    def configure_service(self, *, copilot_dir=None, timezone_resolver=None):
        config = replace(
            self.backend.CONFIG,
            copilot_dir=Path(copilot_dir or self.backend.CONFIG.copilot_dir),
        )
        self.backend.PROVIDER_REGISTRY.adapter(
            "copilot",
        ).session_store_db = config.copilot_dir / "session-store.db"
        service = UsageStatisticsService(
            config=config,
            get_db=self.backend.get_db,
            logger=self.backend.LOGGER,
            message_timestamp=self.backend.message_timestamp,
            nonnegative_number=self.backend.nonnegative_number,
            timezone_resolver=timezone_resolver,
            sdk_availability_error=lambda: self.backend.sdk_availability_error(),
            run_sdk_operation=lambda operation, timeout=30: self.backend.run_sdk_operation(
                operation, timeout=timeout,
            ),
            provider_registry=self.backend.PROVIDER_REGISTRY,
            valid_session_id=self.backend.valid_session_id,
            session_statistics_busy=(self.backend.StatisticsSessionBusy,),
        )
        self.backend.COMPONENTS["bureau.usage_statistics"] = service
        self.service = service

    def add_events(self, rows):
        with closing(sqlite3.connect(self.usage_db)) as db, db:
            db.executemany(
                "INSERT INTO assistant_usage_events "
                "(session_id, created_at, total_nano_aiu, model, input_tokens, "
                "output_tokens, cache_read_tokens, cache_write_tokens) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )

    def test_local_month_uses_server_timezone_and_integer_nano_aiu_sums(self):
        session_id = str(uuid.uuid4())
        self.add_events([
            (session_id, "2025-09-30T22:30:00Z", 1_000_000_001,
             "model-a", 100, 20, 50, 5),
            (session_id, "2025-10-25T22:30:00Z", 500_000_000,
             "model-a", 200, 30, 100, 10),
            (session_id, "2025-10-26T01:30:00Z", 250_000_000,
             None, 300, 40, 150, 15),
            (session_id, "2025-10-26T02:00:00Z", None,
             "model-a", 400, 50, 200, 20),
            (session_id, "2025-10-31T23:30:00Z", 9_000_000_000,
             "outside", 900, 90, 450, 45),
            (str(uuid.uuid4()), "2025-09-30T21:59:00Z", 8_000_000_000,
             "outside", 800, 80, 400, 40),
        ])

        self.configure_service(timezone_resolver=lambda: ZoneInfo("Europe/Rome"))
        response = self.client.get("/api/statistics/local?month=2025-10")

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["timezone"], "Europe/Rome")
        self.assertEqual(data["events"], 4)
        self.assertEqual(data["total"]["credits"], "1.750000001")
        self.assertTrue(data["total"]["cost_partial"])
        self.assertEqual(data["total"]["tokens"]["input"], 1000)
        self.assertEqual(data["total"]["tokens"]["cache_read"], 500)
        self.assertEqual(data["coverage"]["status"], "parziale")
        self.assertEqual(data["scope"], "local sessions present in the native database")
        self.client.put("/api/language", json={"language": "it"})
        italian = self.client.get("/api/statistics/local?month=2025-10").json()
        self.assertEqual(italian["coverage"]["status"], data["coverage"]["status"])
        self.assertEqual(italian["scope"], "sessioni locali presenti nel database nativo")
        self.assertNotEqual(italian["coverage"]["message"], data["coverage"]["message"])
        self.assertEqual(data["pagination"]["total"], 1)
        self.assertEqual(data["sessions"][0]["session_id"], session_id)
        self.assertEqual(data["sessions"][0]["events"], 4)
        self.assertEqual(data["days"][0]["date"], "2025-10-01")
        self.assertEqual(data["days"][0]["credits"], "1.000000001")
        self.assertEqual(data["days"][25]["date"], "2025-10-26")
        self.assertTrue(data["days"][25]["cost_partial"])
        self.assertEqual(data["days"][25]["events"], 3)
        self.assertEqual(
            [model["credits"] for model in data["models"]],
            ["1.500000001", "0.25"],
        )
        missing_model = next(model for model in data["models"] if model["model"] is None)
        self.assertEqual(missing_model["credits"], "0.25")
        self.assertNotIn("prompt", str(data).lower())
        self.assertNotIn("outside", str(data))
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")

    def test_empty_readable_period_is_zero_local_activity_not_account_usage(self):
        self.configure_service(timezone_resolver=lambda: ZoneInfo("UTC"))
        response = self.client.get("/api/statistics/local?month=2025-11")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"]["credits"], "0")
        self.assertEqual(response.json()["events"], 0)
        self.assertTrue(all(day["credits"] == "0" for day in response.json()["days"]))

    def test_unparseable_native_timestamps_never_become_daily_zeroes(self):
        self.add_events([
            (str(uuid.uuid4()), "2025-10-03Tbad", 1_000_000_000,
             "model-a", 100, 20, 50, 5),
        ])
        self.configure_service(timezone_resolver=lambda: ZoneInfo("UTC"))
        response = self.client.get("/api/statistics/local?month=2025-10")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["coverage"]["invalid_timestamps"], 1)
        self.assertIsNone(response.json()["total"]["credits"])
        self.assertTrue(response.json()["total"]["cost_partial"])
        self.assertTrue(all(
            day["credits"] is None and day["cost_partial"]
            for day in response.json()["days"]
        ))

    def account_snapshot(self, **overrides):
        fields = dict(
            entitlement_requests=20000, used_requests=1620,
            is_unlimited_entitlement=False, remaining_percentage=91.9,
            reset_date="2026-12-01T00:00:00Z", overage=0.0,
            overage_allowed_with_exhausted_quota=True,
            usage_allowed_with_exhausted_quota=True,
        )
        return SimpleNamespace(**(fields | overrides))

    def test_account_quota_reads_sdk_without_creating_a_session(self):
        snapshot = self.account_snapshot()
        rpc = SimpleNamespace(get_quota=AsyncMock(return_value=SimpleNamespace(
            quota_snapshots={"premium_interactions": snapshot},
        )))
        client = SimpleNamespace(rpc=SimpleNamespace(account=rpc))
        provider = self.backend.create_copilot_provider()
        with patch.object(provider.connection, "get_client", new=AsyncMock(return_value=client)):
            data = asyncio.run(provider.get_account_statistics())
        rpc.get_quota.assert_awaited_once()
        self.assertEqual(data["unit"], localized_message("provider.copilot.stats.requests"))
        self.assertEqual(data["quotas"][0], {
            "type": "premium_interactions", "entitlement": 20000,
            "used": 1620, "unlimited": False, "remaining_percentage": 91.9,
            "reset_date": snapshot.reset_date, "overage": 0.0,
            "overage_allowed": True, "usage_allowed": True,
        })
        with patch.object(self.backend, "sdk_availability_error", return_value=None), \
                patch.object(self.backend, "run_sdk_operation", return_value=data) as run:
            response = self.client.get("/api/statistics/account")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["unit"], "requests")
        self.assertIn("not AI Credits", response.json()["message"])
        self.assertEqual(response.json()["status"], data["status"])
        self.assertEqual(response.json()["quotas"], data["quotas"])
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        run.assert_called_once_with(
            self.backend.PROVIDER_REGISTRY.module("copilot").account_statistics,
            timeout=30,
        )
        self.client.put("/api/language", json={"language": "it"})
        with patch.object(self.backend, "sdk_availability_error", return_value=None), \
                patch.object(self.backend, "run_sdk_operation", return_value=data):
            italian = self.client.get("/api/statistics/account").json()
        self.assertEqual(italian["unit"], "richieste")
        self.assertEqual(italian["status"], response.json()["status"])
        self.assertIn("non in AI Credits", italian["message"])

    def test_account_unlimited_empty_and_invalid_snapshots(self):
        rpc = SimpleNamespace(get_quota=AsyncMock())
        client = SimpleNamespace(rpc=SimpleNamespace(account=rpc))
        provider = self.backend.create_copilot_provider()
        with patch.object(provider.connection, "get_client", new=AsyncMock(return_value=client)):
            for snapshot in (
                self.account_snapshot(entitlement_requests=-1),
                self.account_snapshot(entitlement_requests=0, is_unlimited_entitlement=True),
            ):
                rpc.get_quota.return_value = SimpleNamespace(quota_snapshots={"chat": snapshot})
                self.assertTrue(asyncio.run(provider.get_account_statistics())["quotas"][0]["unlimited"])
            rpc.get_quota.return_value = SimpleNamespace(quota_snapshots={})
            data = asyncio.run(provider.get_account_statistics())
            self.assertEqual(data["status"], "non_disponibile")
            self.assertEqual(data["quotas"], [])
            for value in (float("nan"), -1, 101):
                rpc.get_quota.return_value = SimpleNamespace(quota_snapshots={
                    "chat": self.account_snapshot(remaining_percentage=value),
                })
                with self.assertRaises(ValueError):
                    asyncio.run(provider.get_account_statistics())

    def test_account_errors_are_explicit(self):
        with patch.object(self.backend, "sdk_availability_error", return_value="offline"):
            self.assertEqual(self.client.get("/api/statistics/account").status_code, 503)
        with patch.object(self.backend, "sdk_availability_error", return_value=None):
            for error, status in ((TimeoutError(), 504), (RuntimeError("offline"), 503)):
                with patch.object(self.backend, "run_sdk_operation", side_effect=error):
                    response = self.client.get("/api/statistics/account")
                self.assertEqual(response.status_code, status)
                self.assertIn("error", response.json())
                self.assertNotIn("quotas", response.json())
        response = isolated_env.test_client(self.backend).get("/api/statistics/account")
        self.assertEqual(response.status_code, 401)

    def test_missing_local_database_error_follows_instance_language(self):
        self.configure_service(copilot_dir=Path(self.home.name) / "missing")
        response = self.client.get("/api/statistics/local")
        self.assertEqual(response.status_code, 503)
        english = response.json()
        self.assertEqual(english["error"], "Native usage database unavailable")
        self.client.put("/api/language", json={"language": "it"})
        response = self.client.get("/api/statistics/local")
        self.assertEqual(response.status_code, 503)
        italian = response.json()
        self.assertEqual(italian["error"], "Database nativo dei consumi non disponibile")
        self.assertEqual(italian["status"], english["status"])

    def test_local_statistics_require_login(self):
        response = isolated_env.test_client(self.backend).get("/api/statistics/local")
        self.assertEqual(response.status_code, 401)
        self.assertIn("error", response.json())

    def test_month_and_pagination_validation(self):
        invalid_month = self.client.get("/api/statistics/local?month=2025-13")
        self.assertEqual(invalid_month.status_code, 400)
        self.assertIn("month", invalid_month.json()["error"])
        invalid_year = self.client.get("/api/statistics/local?month=0000-01")
        self.assertEqual(invalid_year.status_code, 400)
        future_month = self.client.get("/api/statistics/local?month=2999-01")
        self.assertEqual(future_month.status_code, 400)
        invalid_page = self.client.get("/api/statistics/local?page=0")
        self.assertEqual(invalid_page.status_code, 400)
        invalid_size = self.client.get("/api/statistics/local?page_size=51")
        self.assertEqual(invalid_size.status_code, 400)

    def test_local_read_failure_is_explicit_and_not_cached_as_zero(self):
        self.configure_service(copilot_dir=Path(self.home.name) / "missing")
        response = self.client.get("/api/statistics/local?month=2025-11")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["status"], "non_disponibile")
        self.assertNotIn("total", response.json())

    def test_missing_native_columns_is_not_a_success_shaped_empty_result(self):
        legacy_dir = Path(self.home.name) / "legacy"
        legacy_dir.mkdir(exist_ok=True)
        with closing(sqlite3.connect(legacy_dir / "session-store.db")) as db, db:
            db.execute("CREATE TABLE assistant_usage_events (session_id TEXT)")
        self.configure_service(copilot_dir=legacy_dir)
        response = self.client.get("/api/statistics/local?month=2025-11")
        self.assertEqual(response.status_code, 503)
        self.assertIn("schema", response.json()["error"])

    def test_refresh_bypasses_short_cache(self):
        self.configure_service(timezone_resolver=lambda: ZoneInfo("UTC"))
        with patch.object(
            self.service, "_load_local_statistics",
            wraps=self.service._load_local_statistics,
        ) as loader:
            first = self.client.get("/api/statistics/local?month=2025-11")
            cached = self.client.get("/api/statistics/local?month=2025-11")
            refreshed = self.client.get(
                "/api/statistics/local?month=2025-11&refresh=1"
            )
        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()["cached"])
        self.assertTrue(cached.json()["cached"])
        self.assertFalse(refreshed.json()["cached"])
        self.assertEqual(loader.call_count, 2)

    def test_invalid_session_identifier_is_rejected_without_sdk_start(self):
        with patch.object(self.backend, "sdk_availability_error") as availability:
            response = self.client.get("/api/statistics/sessions/not-valid")
        self.assertEqual(response.status_code, 400)
        availability.assert_not_called()

    def test_busy_session_error_follows_instance_language(self):
        from bureau.core.providers import LocalizedStatisticsSessionBusy

        original = self.client.get("/api/locales").json()["language"]
        session_id = str(uuid.uuid4())
        try:
            with (
                patch.object(self.service, "sdk_availability_error", return_value=None),
                patch.object(self.service, "run_sdk_operation", side_effect=
                             LocalizedStatisticsSessionBusy("provider.copilot.statistics.sessionBusy")),
            ):
                self.client.put("/api/language", json={"language": "en"})
                english = self.client.get(f"/api/statistics/sessions/{session_id}")
                self.client.put("/api/language", json={"language": "it"})
                italian = self.client.get(f"/api/statistics/sessions/{session_id}")
            self.assertEqual(english.status_code, 409)
            self.assertEqual(italian.status_code, 409)
            self.assertEqual(english.json()["error"],
                             "Session is in use; SDK details are temporarily unavailable")
            self.assertEqual(italian.json()["error"],
                             "Sessione in uso; dettaglio SDK temporaneamente indisponibile")
        finally:
            self.client.put("/api/language", json={"language": original})

    def test_sdk_model_error_is_explicit_and_not_cached(self):
        with patch.object(self.backend, "sdk_availability_error", return_value="SDK offline"):
            response = self.client.get("/api/statistics/models")
        self.assertEqual(response.status_code, 503)
        self.assertIn("SDK offline", response.json()["error"])
        self.assertNotIn("models", response.json())

    def test_model_catalog_cache_is_owned_by_service_and_refreshable(self):
        catalog = {"models": [{"id": "model-a"}]}
        with patch.object(
            self.backend, "sdk_availability_error", return_value=None,
        ), patch.object(
            self.backend, "run_sdk_operation", return_value=catalog,
        ) as load_catalog:
            first = self.client.get("/api/statistics/models")
            cached = self.client.get("/api/statistics/models")
            refreshed = self.client.get("/api/statistics/models?refresh=1")

        self.assertEqual(first.status_code, 200)
        self.assertFalse(first.json()["cached"])
        self.assertTrue(cached.json()["cached"])
        self.assertFalse(refreshed.json()["cached"])
        self.assertEqual(load_catalog.call_count, 2)

    def test_session_sdk_metrics_are_lifetime_read_only_and_disconnect(self):
        usage = SimpleNamespace(
            get_metrics=AsyncMock(return_value=SimpleNamespace(
                total_nano_aiu=1_234_567_891,
                session_start_time=datetime(2025, 10, 1, tzinfo=timezone.utc),
                model_metrics={
                    "model-a": SimpleNamespace(
                        total_nano_aiu=1_234_567_891,
                        usage=SimpleNamespace(input_tokens=100, output_tokens=20),
                    ),
                },
            )),
        )
        context = SimpleNamespace(
            context_info=AsyncMock(return_value=SimpleNamespace(context_info=None)),
        )
        session_handle = SimpleNamespace(
            rpc=SimpleNamespace(usage=usage, metadata=context),
            disconnect=AsyncMock(),
        )
        client = SimpleNamespace(resume_session=AsyncMock(return_value=session_handle))
        provider = self.backend.create_copilot_provider()
        session_id = str(uuid.uuid4())
        with patch.object(provider.connection, "get_client", new=AsyncMock(return_value=client)), \
                patch.object(self.backend, "session_is_running", return_value=False):
            result = asyncio.run(provider.get_session_statistics(session_id))

        self.assertEqual(result["scope"], localized_message("provider.copilot.stats.sessionScope"))
        self.assertEqual(result["credits"], "1.234567891")
        self.assertEqual(result["tokens"], {"input": 100, "output": 20})
        self.assertEqual(result["context"], {"status": "non_inizializzato", "data": None})
        self.assertEqual(len(result["models"]), 1)
        client.resume_session.assert_awaited_once_with(
            session_id, continue_pending_work=False, allow_transcript_recovery=False,
        )
        usage.get_metrics.assert_awaited_once()
        context.context_info.assert_awaited_once()
        session_handle.disconnect.assert_awaited_once()
        self.assertNotIn(session_id, provider.active)

    def test_model_catalog_returns_only_current_whitelisted_prices(self):
        model = SimpleNamespace(
            id="model-a",
            name="Modello A",
            billing=SimpleNamespace(
                multiplier=1.5,
                discount_percent=10,
                token_prices=SimpleNamespace(
                    batch_size=1000,
                    input_price=2.5,
                    output_price=5,
                    cache_price=0.5,
                    cache_read_price=0.25,
                    cache_write_price=None,
                    cache_write1_h_price=None,
                ),
            ),
        )
        models = SimpleNamespace(list=AsyncMock(
            return_value=SimpleNamespace(models=[model]),
        ))
        provider = self.backend.create_copilot_provider()
        with patch.object(
            provider.connection, "get_client",
            new=AsyncMock(return_value=SimpleNamespace(rpc=SimpleNamespace(models=models))),
        ):
            result = asyncio.run(provider.list_model_prices())
        self.assertEqual(result["models"], [{
            "id": "model-a",
            "name": "Modello A",
            "billing": {
                "multiplier": 1.5,
                "discount_percent": 10,
                "token_prices": {
                    "batch_size": 1000,
                    "input_price": 2.5,
                    "output_price": 5,
                    "cache_price": 0.5,
                    "cache_read_price": 0.25,
                    "cache_write_price": None,
                    "cache_write1_h_price": None,
                },
            },
        }])
        self.assertEqual(result["unit"], localized_message("provider.copilot.stats.modelUnit"))
        models.list.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
