import isolated_env
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from bureau.core.db import connect_db
from bureau.core.migrations import (
    apply_migrations, migrate_schema_1, migrate_schema_2, migrate_schema_3,
    migrate_schema_4, migrate_schema_8,
    startup_recovery,
)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "bureau.db"

    def tearDown(self):
        self.temporary.cleanup()

    def test_migrations_run_once_and_write_user_version(self):
        calls = []

        def migration(db):
            calls.append(1)
            db.execute("CREATE TABLE sample (value TEXT)")

        self.assertEqual(apply_migrations(self.database, [migration]), 1)
        self.assertEqual(apply_migrations(self.database, [migration]), 1)
        self.assertEqual(calls, [1])
        with closing(connect_db(self.database)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")

    def test_existing_unversioned_database_is_migrated(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE existing_data (value TEXT)")
            db.execute("INSERT INTO existing_data VALUES ('preserved')")

        def migration(db):
            db.execute("CREATE TABLE IF NOT EXISTS existing_data (value TEXT)")

        apply_migrations(self.database, [migration])
        with closing(connect_db(self.database)) as db:
            self.assertEqual(
                db.execute("SELECT value FROM existing_data").fetchone()[0],
                "preserved",
            )

    def test_initial_migration_preserves_legacy_chat_and_moves_model(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript(
                """
                CREATE TABLE chats (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'cli'
                );
                INSERT INTO chats VALUES ('chat', 'Old title', 'created', 'cli');
                CREATE TABLE messages (
                    id INTEGER PRIMARY KEY, chat_id TEXT, role TEXT, model TEXT
                );
                INSERT INTO messages VALUES (1, 'chat', 'bot', 'gpt-test');
                """
            )

        apply_migrations(
            self.database, [lambda db: migrate_schema_1(db, Mock())],
        )

        with closing(connect_db(self.database)) as db:
            chat = db.execute(
                "SELECT title, provider, model FROM chats WHERE id = 'chat'"
            ).fetchone()
            self.assertEqual(
                tuple(chat), ("Sessione Copilot", "copilot", "gpt-test"),
            )
            self.assertIsNone(db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name = 'messages'"
            ).fetchone())
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_new_database_has_no_implicit_service_task_provider(self):
            apply_migrations(
                self.database,
                [
                    lambda db: migrate_schema_1(db, Mock()),
                    migrate_schema_2, migrate_schema_3, migrate_schema_4,
                ],
            )
            with closing(connect_db(self.database)) as db:
                settings = {
                    row["key"]: row["value"]
                    for row in db.execute(
                        "SELECT key, value FROM bureau_settings "
                        "WHERE key IN ('autoname_runner', 'commit_message_runner')"
                    )
                }
            self.assertEqual(settings, {})
            with closing(connect_db(self.database)) as db:
                self.assertIn(
                    "claude_turn_settings",
                    {row[1] for row in db.execute("PRAGMA table_info(chats)")},
                )

    def test_existing_database_keeps_and_copies_service_task_provider(self):
            with closing(sqlite3.connect(self.database)) as db, db:
                db.executescript(
                    """
                    CREATE TABLE chats (
                        id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL
                    );
                    CREATE TABLE bureau_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    INSERT INTO bureau_settings VALUES ('autoname_runner', 'studio');
                    PRAGMA user_version = 1;
                    """
                )
            apply_migrations(self.database, [lambda _db: None, migrate_schema_2])
            with closing(connect_db(self.database)) as db:
                settings = {
                    row["key"]: row["value"]
                    for row in db.execute(
                        "SELECT key, value FROM bureau_settings "
                        "WHERE key IN ('autoname_runner', 'commit_message_runner')"
                    )
                }
            self.assertEqual(
                settings,
                {"autoname_runner": "studio", "commit_message_runner": "studio"},
            )

    def test_approve_chats_move_to_accept_edits(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("CREATE TABLE chats (id TEXT PRIMARY KEY, mode TEXT NOT NULL)")
            db.execute("CREATE TABLE chat_queue (id TEXT PRIMARY KEY, request_json TEXT NOT NULL)")
            db.executemany("INSERT INTO chat_queue VALUES (?, ?)", [
                ("approve", '{"model": "auto", "mode": "approve"}'),
                ("agent", '{"mode": "agent"}'), ("broken", "non json"),
            ])
            db.executemany("INSERT INTO chats VALUES (?, ?)", [
                ("approve", "approve"), ("agent", "agent"), ("ask", "ask"),
            ])
        apply_migrations(self.database, [migrate_schema_8])
        with closing(connect_db(self.database)) as db:
            modes = dict(map(tuple, db.execute("SELECT id, mode FROM chats")))
            queued = dict(map(tuple, db.execute("SELECT id, request_json FROM chat_queue")))
        self.assertEqual(json.loads(queued["approve"]), {"model": "auto", "mode": "accept_edits"})
        self.assertEqual(json.loads(queued["agent"]), {"mode": "agent"})
        self.assertEqual(queued["broken"], "non json")
        self.assertEqual(modes, {"approve": "accept_edits", "agent": "agent", "ask": "ask"})

    def test_future_schema_version_blocks_startup(self):
        with closing(sqlite3.connect(self.database)) as db:
            db.execute("PRAGMA user_version = 2")
        with self.assertRaisesRegex(RuntimeError, "downgrade non consentito"):
            apply_migrations(self.database, [lambda _db: None])

    def test_startup_recovery_runs_each_time(self):
        with closing(connect_db(self.database)) as db, db:
            db.executescript(
                "CREATE TABLE chat_queue (status TEXT, owner_pid INTEGER, updated_at REAL);"
                "CREATE TABLE chat_rewind_operations ("
                "status TEXT, owner_instance TEXT, updated_at REAL, error TEXT);"
                "CREATE TABLE chat_jobs ("
                "id TEXT, chat_id TEXT, status TEXT, owner_pid INTEGER, result TEXT);"
                "CREATE TABLE job_interactions ("
                "id TEXT, job_id TEXT, status TEXT, updated_at REAL);"
                "INSERT INTO chat_queue VALUES ('queued', 99, 0);"
                "INSERT INTO chat_queue VALUES ('dispatching', 99, 0);"
                "INSERT INTO chat_rewind_operations VALUES ('running', 'old', 0, NULL);"
                "INSERT INTO chat_rewind_operations VALUES ('prepared', 'old', 0, NULL);"
                "INSERT INTO chat_jobs VALUES ('dead', 'chat-dead', 'running', 77, NULL);"
                "INSERT INTO chat_jobs VALUES ('live', 'chat-live', 'running', 88, NULL);"
                "INSERT INTO job_interactions VALUES ('dead-question', 'dead', 'pending', 0);"
            )

        for _ in range(2):
            startup_recovery(
                self.database,
                owner_pid=1,
                owner_instance="new",
                process_exists=lambda pid: pid == 88,
                logger=Mock(),
            )

        with closing(connect_db(self.database)) as db:
            self.assertEqual(
                [row[0] for row in db.execute(
                    "SELECT status FROM chat_queue ORDER BY rowid"
                )],
                ["paused", "uncertain"],
            )
            self.assertEqual(
                [row[0] for row in db.execute(
                    "SELECT status FROM chat_rewind_operations ORDER BY rowid"
                )],
                ["uncertain", "failed"],
            )
            dead_job = db.execute(
                "SELECT status, result FROM chat_jobs WHERE id = 'dead'"
            ).fetchone()
            live_job = db.execute(
                "SELECT status FROM chat_jobs WHERE id = 'live'"
            ).fetchone()
            interaction = db.execute(
                "SELECT status FROM job_interactions WHERE id = 'dead-question'"
            ).fetchone()
            self.assertEqual(dead_job["status"], "error")
            self.assertEqual(json.loads(dead_job["result"])["code"], "job.failed")
            self.assertEqual(live_job["status"], "running")
            self.assertEqual(interaction["status"], "interrupted")


if __name__ == "__main__":
    unittest.main()
