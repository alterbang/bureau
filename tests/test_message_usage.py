import isolated_env
import json
import os
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch
from bureau.services.usage_statistics import UsageStatisticsService
from providers.copilot.integration import CopilotUsageError


class MessageUsageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)
        cls.usage_db = cls.backend.COPILOT_DIR / "session-store.db"
        with closing(sqlite3.connect(cls.usage_db)) as db, db:
            db.execute("CREATE TABLE assistant_usage_events "
                       "(session_id TEXT, created_at TEXT, total_nano_aiu INTEGER)")

    def setUp(self):
        self.chat_id = str(uuid.uuid4())
        self.configure_service()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def configure_service(self, *, copilot_dir=None):
        config = replace(
            self.backend.CONFIG,
            copilot_dir=Path(copilot_dir or self.backend.CONFIG.copilot_dir),
        )
        self.backend.PROVIDER_REGISTRY.adapter(
            "copilot",
        ).session_store_db = config.copilot_dir / "session-store.db"
        self.backend.COMPONENTS["bureau.usage_statistics"] = (
            UsageStatisticsService(
                config=config,
                get_db=self.backend.get_db,
                logger=self.backend.LOGGER,
                message_timestamp=self.backend.message_timestamp,
                nonnegative_number=self.backend.nonnegative_number,
                provider_registry=self.backend.PROVIDER_REGISTRY,
            )
        )

    def write_chat(self, messages):
        folder = self.backend.SESSION_STATE_DIR / self.chat_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "events.jsonl").write_text("".join(
            json.dumps({"type": f"{role}.message", "timestamp": ts,
                        "data": {"content": content, "model": "gpt-test"}}) + "\n"
            for role, ts, content in messages
        ))

    def billing(self, rows):
        with closing(sqlite3.connect(self.usage_db)) as db, db:
            db.executemany("INSERT INTO assistant_usage_events "
                           "(session_id, created_at, total_nano_aiu) VALUES (?, ?, ?)",
                           [(self.chat_id, ts, amount) for ts, amount in rows])

    def cache_billing(self, rows):
        with closing(sqlite3.connect(self.usage_db)) as db, db:
            columns = {row[1] for row in db.execute("PRAGMA table_info(assistant_usage_events)")}
            for column in ("input_tokens", "cache_read_tokens"):
                if column not in columns:
                    db.execute(f"ALTER TABLE assistant_usage_events ADD COLUMN {column} INTEGER")
            db.executemany(
                "INSERT INTO assistant_usage_events "
                "(session_id, created_at, total_nano_aiu, input_tokens, cache_read_tokens) "
                "VALUES (?, ?, ?, ?, ?)",
                [(self.chat_id, *row) for row in rows],
            )

    def test_history_aggregates_turn_only_on_final_response(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "uno"),
            ("assistant", "2026-10-07T10:00:01Z", "lavoro"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta uno"),
            ("user", "2026-10-07T12:01:00+02:00", "due"),
            ("assistant", "2026-10-07T10:01:05Z", "risposta due"),
            ("user", "2026-10-07T10:02:00Z", "tre"),
            ("assistant", "2026-10-07T10:02:05Z", "senza consumo"),
        ])
        self.billing([
            ("2026-10-07T09:59:59Z", 9000000000),
            ("2026-10-07T10:00:01.100Z", 1000000000),
            ("2026-10-07 10:00:03", 250000000),
            ("2026-10-07T10:01:00Z", 0),
            ("2026-10-07T10:02:01Z", None),
            ("2026-10-07T10:02:02Z", -1),
            ("invalid", 1000000000),
        ])
        response = self.client.get(f"/api/chats/{self.chat_id}")
        self.assertEqual(response.status_code, 200)
        messages = response.json()
        self.assertEqual(messages[2]["usage"], {"ai_credits": 1.25})
        self.assertEqual(messages[4]["usage"], {"ai_credits": 0})
        for index in (0, 1, 3, 5, 6):
            self.assertNotIn("usage", messages[index])
        self.assertIsNone(self.backend.latest_message_usage(self.chat_id))

    def test_reloaded_history_shows_the_turn_credit_total(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "ciao"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
        ])
        self.billing([("2026-10-07T10:00:04Z", 1234567890)])
        response = self.client.get(f"/api/chats/{self.chat_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()[-1]["usage"], {"ai_credits": 1.23456789})

    def test_task_complete_after_reply_keeps_latest_reply_usage(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "ciao"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
        ])
        path = self.backend.SESSION_STATE_DIR / self.chat_id / "events.jsonl"
        with path.open("a") as events:
            events.write(json.dumps({
                "type": "session.task_complete",
                "timestamp": "2026-10-07T10:00:06Z",
                "data": {"success": True, "summary": "completato"},
            }) + "\n")
        self.billing([("2026-10-07T10:00:04Z", 1000000000)])
        self.assertEqual(self.backend.latest_message_usage(self.chat_id), {"ai_credits": 1})
        history = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertEqual(history[-1]["role"], "status")
        self.assertEqual(history[-2]["usage"], {"ai_credits": 1})

    def test_reloaded_history_uses_database_auto_model_provenance(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "ciao"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta auto"),
            ("user", "2026-10-07T10:01:00Z", "esplicito"),
            ("assistant", "2026-10-07T10:01:05Z", "risposta esplicita"),
        ])
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            self.backend.mark_auto_model_response(
                db, self.chat_id, "2026-10-07T10:00:05Z"
            )
            db.commit()
        response = self.client.get(f"/api/chats/{self.chat_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [message["auto_model"] for message in response.json()],
            [False, True, False, False],
        )

    def test_auto_provenance_normalizes_legacy_timestamps_and_rewind_keeps_it(self):
        stored_timestamp = "2026-10-07T10:00:05+00:00"
        canonical_timestamp = "2026-10-07T10:00:05.000Z"
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute(
                "INSERT INTO auto_model_responses (chat_id, message_ts) VALUES (?, ?)",
                (self.chat_id, stored_timestamp),
            )
            db.commit()
            self.assertTrue(self.backend.is_auto_model_response(
                db, self.chat_id, canonical_timestamp,
            ))
            self.backend.mark_auto_model_response(
                db, self.chat_id, canonical_timestamp,
            )
            self.backend.reconcile_rewind_metadata(db, self.chat_id, {
                "assistant_timestamps": {canonical_timestamp},
                "message_ids": set(),
            })
            rows = db.execute(
                "SELECT message_ts FROM auto_model_responses WHERE chat_id = ?",
                (self.chat_id,),
            ).fetchall()
        self.assertEqual([row["message_ts"] for row in rows], [stored_timestamp])

    def test_missing_timestamps_and_database_do_not_invent_zero(self):
        self.write_chat([("user", "", "ciao"), ("assistant", "", "risposta")])
        messages = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertTrue(all("usage" not in message for message in messages))
        self.configure_service(copilot_dir=Path(self.home.name) / "missing")
        adapter = self.backend.PROVIDER_REGISTRY.adapter("copilot")
        with self.assertRaisesRegex(CopilotUsageError, "non leggibile"):
            adapter.read_cli_usage([self.chat_id])
        with patch.object(adapter, "native_sessions", return_value=[{
            "id": self.chat_id, "first_model": None, "title": "Sessione",
            "created_at": "2026-10-07T10:00:00Z",
            "last_message_at": "2026-10-07T10:00:01Z",
        }]):
            response = self.client.get("/api/chats")
        self.assertEqual(response.status_code, 200)
        listed_chat = next(
            chat for chat in response.json() if chat["id"] == self.chat_id
        )
        self.assertIsNone(listed_chat["usage"])
        messages = [{"role": "user", "ts": "2026-10-07T10:00:00Z"},
                    {"role": "bot", "ts": "2026-10-07T10:00:01Z"}]
        self.backend.attach_message_usage(self.chat_id, messages)
        self.assertNotIn("usage", messages[-1])

    def test_pending_new_turn_does_not_reuse_previous_cost(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "uno"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
            ("user", "2026-10-07T10:01:00Z", "due"),
        ])
        self.billing([("2026-10-07T10:00:04Z", 1000000000)])
        self.assertIsNone(self.backend.latest_message_usage(self.chat_id))

    def test_subagent_messages_are_not_user_turns_or_root_replies(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "richiesta reale"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta reale"),
        ])
        path = self.backend.SESSION_STATE_DIR / self.chat_id / "events.jsonl"
        events = [json.loads(line) for line in path.read_text().splitlines()]
        events[1:1] = [
            {"type": kind, "agentId": "sottoagente",
             "timestamp": "2026-10-07T10:00:02Z",
             "data": {"content": "comunicazione interna", "source": source}}
            for kind, source in [
                ("user.message", "agent-principale"),
                ("user.message", "agent-sottoagente"),
                ("assistant.message", "agent-sottoagente"),
            ]
        ]
        path.write_text("".join(json.dumps(event) + "\n" for event in events))
        self.billing([("2026-10-07T10:00:03Z", 1250000000)])
        messages = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertEqual([message["content"] for message in messages],
                         ["richiesta reale", "risposta reale"])
        self.assertEqual(messages[-1]["usage"], {"ai_credits": 1.25})
        self.assertEqual(self.backend.read_native_chat(
            self.chat_id, include_messages=False)["title"], "richiesta reale")

    def test_cache_percentage_is_weighted_per_turn_and_survives_reload(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "uno"),
            ("assistant", "2026-10-07T10:00:01Z", "progresso"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
            ("user", "2026-10-07T10:01:00Z", "due"),
            ("assistant", "2026-10-07T10:01:05Z", "risposta due"),
        ])
        self.cache_billing([
            ("2026-10-07T09:59:59Z", 9000000000, 9000, 9000),
            ("2026-10-07T10:00:02Z", 1000000000, 100, 100),
            ("2026-10-07T10:00:03Z", 250000000, 900, 0),
            ("2026-10-07T10:01:00Z", 0, 200, 200),
        ])
        expected = [
            None, None, {"ai_credits": 1.25, "cached_percent": 10},
            None, {"ai_credits": 0, "cached_percent": 100},
        ]
        for _reload in range(2):
            messages = self.client.get(f"/api/chats/{self.chat_id}").json()
            self.assertEqual([message.get("usage") for message in messages], expected)
        self.assertEqual(self.backend.latest_message_usage(self.chat_id), expected[-1])

    def test_cache_missing_invalid_and_zero_are_distinct(self):
        cases = [
            ([(100, 0)], 0),
            ([(0, 0), (100, 50)], 50),
            ([(100, 100)], 100),
            ([(0, 0)], None),
            ([(100, None)], None),
            ([(None, 0)], None),
            ([(100, -1)], None),
            ([(100, 101)], None),
            ([(100, 50), (100, None)], None),
            ([(None, 0), (100, 50)], None),
            ([(float("inf"), 10)], None),
            ([(100, "non valido")], None),
        ]
        for rows, expected in cases:
            with self.subTest(rows=rows):
                self.chat_id = str(uuid.uuid4())
                self.write_chat([
                    ("user", "2026-10-07T10:00:00Z", "ciao"),
                    ("assistant", "2026-10-07T10:00:05Z", "risposta"),
                ])
                self.cache_billing([
                    ("2026-10-07T10:00:02Z", 1000000000, inputs, cached)
                    for inputs, cached in rows
                ])
                usage = self.backend.latest_message_usage(self.chat_id)
                self.assertEqual(usage["ai_credits"], len(rows))
                self.assertEqual(usage.get("cached_percent"), expected)

    def test_cache_does_not_require_billing_and_missing_rows_invalidate_percentage(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "ciao"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
        ])
        self.cache_billing([
            ("2026-10-07T10:00:02Z", None, 200, 150),
            ("2026-10-07T10:00:03Z", None, 100, 0),
        ])
        self.assertEqual(self.backend.latest_message_usage(self.chat_id), {"cached_percent": 50})
        self.billing([("2026-10-07T10:00:04Z", 0)])
        self.assertEqual(self.backend.latest_message_usage(self.chat_id), {"ai_credits": 0})

    def test_cache_includes_subagent_usage_once_without_rendering_internal_messages(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "richiesta"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
        ])
        path = self.backend.SESSION_STATE_DIR / self.chat_id / "events.jsonl"
        with path.open("a") as events:
            events.write(json.dumps({
                "type": "assistant.message", "agentId": "sottoagente",
                "timestamp": "2026-10-07T10:00:04Z", "data": {"content": "interno"},
            }) + "\n")
        self.cache_billing([
            ("2026-10-07T10:00:01Z", 1000000000, 100, 50),
            ("2026-10-07T10:00:03Z", 2000000000, 300, 250),
        ])
        with closing(sqlite3.connect(self.usage_db)) as db, db:
            db.execute("ALTER TABLE assistant_usage_events ADD COLUMN agent_id TEXT")
            db.execute(
                "UPDATE assistant_usage_events SET agent_id = 'sottoagente' "
                "WHERE session_id = ? AND created_at = '2026-10-07T10:00:03Z'",
                (self.chat_id,),
            )
        messages = self.client.get(f"/api/chats/{self.chat_id}").json()
        self.assertEqual(len(messages), 2)
        self.assertEqual(messages[-1]["usage"], {"ai_credits": 3, "cached_percent": 75})

    def test_legacy_usage_schema_keeps_credits_without_cache(self):
        self.write_chat([
            ("user", "2026-10-07T10:00:00Z", "ciao"),
            ("assistant", "2026-10-07T10:00:05Z", "risposta"),
        ])
        legacy = Path(self.home.name) / "legacy"
        legacy.mkdir(exist_ok=True)
        with closing(sqlite3.connect(legacy / "session-store.db")) as db, db:
            db.execute("CREATE TABLE assistant_usage_events "
                       "(session_id TEXT, created_at TEXT, total_nano_aiu INTEGER)")
            db.execute("INSERT INTO assistant_usage_events VALUES (?, ?, ?)",
                       (self.chat_id, "2026-10-07T10:00:02Z", 1000000000))
        self.configure_service(copilot_dir=legacy)
        self.assertEqual(self.backend.latest_message_usage(self.chat_id), {"ai_credits": 1})


if __name__ == "__main__":
    unittest.main()
