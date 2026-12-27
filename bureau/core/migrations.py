"""Numbered migrations and startup recovery tasks."""

import json
import sqlite3
import time
from collections.abc import Callable, Sequence
from contextlib import closing, nullcontext
from pathlib import Path

from .db import connect_db, initialize_journal
from .job_results import interrupted_job_result


Migration = Callable[[sqlite3.Connection], None]


def migrate_schema_1(connection, logger, *, preserve_legacy_autoname=True):
    existing_tables = {
        row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name NOT LIKE 'sqlite_%'"
        )
    }
    with nullcontext(connection) as db:
        db.execute(
            """CREATE TABLE IF NOT EXISTS chats (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                created_at TEXT NOT NULL,
                permissions TEXT NOT NULL DEFAULT '[]',
                model TEXT,
                provider TEXT NOT NULL DEFAULT 'copilot',
                directline_conversation_id TEXT,
                directline_token_enc TEXT
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS studio_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                ts TEXT NOT NULL
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS mcp_servers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
                config_json TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
            )"""
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS bureau_settings (
                key TEXT PRIMARY KEY, value TEXT NOT NULL
            )"""
        )
        if existing_tables and preserve_legacy_autoname:
            db.execute(
                "INSERT OR IGNORE INTO bureau_settings (key, value) "
                "VALUES ('autoname_runner', 'studio')"
            )
        db.execute(
            "INSERT OR IGNORE INTO bureau_settings (key, value) "
            "VALUES ('log_level', 'error')"
        )
        db.execute("DROP TABLE IF EXISTS app_settings")
        chat_cols = [r[1] for r in db.execute("PRAGMA table_info(chats)").fetchall()]
        if "permissions" not in chat_cols:
            db.execute(
                "ALTER TABLE chats ADD COLUMN permissions TEXT NOT NULL DEFAULT '[]'"
            )
        if "model" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN model TEXT")
        if "auto_tier" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN auto_tier TEXT")
        if "reasoning_effort" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN reasoning_effort TEXT")
        if "working_directory" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN working_directory TEXT")
        if "confirm_operations" in chat_cols:
            db.execute("UPDATE chats SET confirm_operations = 0")
        if "usage" in chat_cols:
            db.execute("UPDATE chats SET usage = NULL")
        if "pending_plan" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN pending_plan TEXT")
        if "mcp_servers" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN mcp_servers TEXT NOT NULL DEFAULT '[]'")
        if "tool_permissions" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN tool_permissions TEXT NOT NULL DEFAULT '[]'")
        if "mode" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN mode TEXT NOT NULL DEFAULT 'ask'")
        if "provider" not in chat_cols:
            db.execute("UPDATE chats SET title = 'Sessione Copilot'")
            db.execute("ALTER TABLE chats ADD COLUMN provider TEXT NOT NULL DEFAULT 'copilot'")
        if "directline_conversation_id" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN directline_conversation_id TEXT")
        if "directline_token_enc" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN directline_token_enc TEXT")
        if "pinned_at" not in chat_cols:
            db.execute("ALTER TABLE chats ADD COLUMN pinned_at TEXT")
        db.execute("UPDATE chats SET title = 'Sessione Copilot' WHERE provider = 'cli'")
        db.execute(
            "INSERT INTO bureau_settings (key, value) "
            "SELECT 'provider_enabled_copilot', value FROM bureau_settings "
            "WHERE key = 'provider_enabled_cli' "
            "ON CONFLICT(key) DO NOTHING"
        )
        db.execute("DELETE FROM bureau_settings WHERE key = 'provider_enabled_cli'")
        db.execute("UPDATE chats SET provider = 'copilot' WHERE provider = 'cli'")
        db.execute(
            "UPDATE chats SET pending_plan = '1' WHERE pending_plan IS NOT NULL"
        )
        message_cols = [
            row[1] for row in db.execute("PRAGMA table_info(messages)").fetchall()
        ]
        if "model" in message_cols:
            db.execute(
                """UPDATE chats
                   SET model = (
                       SELECT model FROM messages
                       WHERE messages.chat_id = chats.id
                         AND messages.role = 'bot'
                         AND messages.model IS NOT NULL
                       ORDER BY messages.id ASC
                       LIMIT 1
                   )
                   WHERE model IS NULL"""
            )
        db.execute("DROP TABLE IF EXISTS messages")
        db.execute(
            """CREATE TABLE IF NOT EXISTS chat_jobs (
                id TEXT PRIMARY KEY, chat_id TEXT NOT NULL,
                status TEXT NOT NULL, owner_pid INTEGER NOT NULL,
                progress TEXT NOT NULL DEFAULT '{}', result TEXT
            )"""
        )
        job_cols = [row[1] for row in db.execute("PRAGMA table_info(chat_jobs)")]
        if "runner" not in job_cols:
            db.execute("ALTER TABLE chat_jobs ADD COLUMN runner TEXT NOT NULL DEFAULT 'sdk'")
        if "runtime_generation" not in job_cols:
            db.execute("ALTER TABLE chat_jobs ADD COLUMN runtime_generation TEXT")
        if "abort_state" not in job_cols:
            db.execute("ALTER TABLE chat_jobs ADD COLUMN abort_state TEXT NOT NULL DEFAULT 'none'")
        if "sdk_message_id" not in job_cols:
            db.execute("ALTER TABLE chat_jobs ADD COLUMN sdk_message_id TEXT")
        if "model" not in job_cols:
            db.execute("ALTER TABLE chat_jobs ADD COLUMN model TEXT")
        for job_id, job_result in db.execute(
            "SELECT id, result FROM chat_jobs WHERE runner = 'claude' AND result IS NOT NULL"
        ):
            try:
                result = json.loads(job_result)
            except (TypeError, json.JSONDecodeError):
                logger.warning("Risultato job Claude non valido: %s", job_id)
                db.execute("UPDATE chat_jobs SET result = NULL WHERE id = ?", (job_id,))
                continue
            if isinstance(result, dict):
                for key in ("usage", "message_usage", "session_cost_usd"):
                    result.pop(key, None)
                db.execute(
                    "UPDATE chat_jobs SET result = ? WHERE id = ?",
                    (json.dumps(result, ensure_ascii=False), job_id),
                )
        db.execute(
            """CREATE TABLE IF NOT EXISTS job_interactions (
                id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, job_id TEXT NOT NULL,
                sdk_id TEXT, generation TEXT NOT NULL, kind TEXT NOT NULL,
                payload TEXT NOT NULL, status TEXT NOT NULL,
                expires_at REAL NOT NULL, decision TEXT,
                created_at REAL NOT NULL, updated_at REAL NOT NULL,
                delivered_at REAL, confirmed_at REAL
            )"""
        )
        db.execute("CREATE INDEX IF NOT EXISTS interactions_job ON job_interactions(job_id)")
        db.execute("DELETE FROM job_interactions WHERE kind = 'permission'")
        db.execute(
            """CREATE TABLE IF NOT EXISTS push_subscriptions (
                endpoint TEXT PRIMARY KEY, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
                created_at REAL NOT NULL, updated_at REAL NOT NULL,
                invalidated INTEGER NOT NULL DEFAULT 0
            )"""
        )
        push_cols = [row[1] for row in db.execute("PRAGMA table_info(push_subscriptions)")]
        if "invalidated" not in push_cols:
            db.execute(
                "ALTER TABLE push_subscriptions ADD COLUMN invalidated INTEGER NOT NULL DEFAULT 0"
            )
        db.execute(
            """CREATE TABLE IF NOT EXISTS job_steers (
                id TEXT PRIMARY KEY, chat_id TEXT NOT NULL, job_id TEXT NOT NULL,
                content_hash TEXT NOT NULL, sdk_id TEXT, root_message_id TEXT,
                status TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
            )"""
        )
        db.execute("CREATE INDEX IF NOT EXISTS steers_job ON job_steers(job_id)")
        db.execute(
            """CREATE TABLE IF NOT EXISTS chat_queue (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                id TEXT NOT NULL UNIQUE, chat_id TEXT NOT NULL, content TEXT NOT NULL,
                request_json TEXT NOT NULL, status TEXT NOT NULL,
                owner_pid INTEGER NOT NULL, message_id TEXT,
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            )"""
        )
        queue_cols = [row[1] for row in db.execute("PRAGMA table_info(chat_queue)")]
        if "sequence" not in queue_cols:
            db.execute("ALTER TABLE chat_queue ADD COLUMN sequence INTEGER")
            next_sequence = db.execute(
                "SELECT COALESCE(MAX(sequence), 0) + 1 FROM chat_queue"
            ).fetchone()[0]
            for offset, item in enumerate(db.execute(
                "SELECT rowid FROM chat_queue WHERE sequence IS NULL "
                "ORDER BY created_at, id"
            ).fetchall()):
                db.execute(
                    "UPDATE chat_queue SET sequence = ? WHERE rowid = ?",
                    (next_sequence + offset, item[0]),
                )
        queue_order_columns = [
            row[2] for row in db.execute("PRAGMA index_info(chat_queue_order)")
        ]
        if queue_order_columns and queue_order_columns != ["chat_id", "sequence"]:
            db.execute("DROP INDEX chat_queue_order")
        db.execute(
            "CREATE INDEX IF NOT EXISTS chat_queue_order "
            "ON chat_queue(chat_id, sequence)"
        )
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS chat_queue_sequence "
            "ON chat_queue(sequence)"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS native_session_cache (
                session_id TEXT PRIMARY KEY,
                events_mtime_ns INTEGER NOT NULL,
                events_size INTEGER NOT NULL,
                workspace_mtime_ns INTEGER NOT NULL,
                workspace_size INTEGER NOT NULL,
                summary TEXT NOT NULL
            )"""
        )
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS chat_jobs_running "
            "ON chat_jobs(chat_id) WHERE status = 'running'"
        )
        db.execute(
            """CREATE TABLE IF NOT EXISTS auto_model_responses (
                chat_id TEXT NOT NULL,
                message_ts TEXT NOT NULL,
                PRIMARY KEY (chat_id, message_ts)
            )"""
        )
        db.execute("DROP TABLE IF EXISTS claude_turn_usage")
        db.execute(
            """CREATE TABLE IF NOT EXISTS chat_rewind_previews (
                revision TEXT PRIMARY KEY, chat_id TEXT NOT NULL,
                event_id TEXT NOT NULL, mode TEXT NOT NULL,
                points_digest TEXT NOT NULL, preview_digest TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL
            )"""
        )
        preview_cols = {
            row[1] for row in db.execute("PRAGMA table_info(chat_rewind_previews)")
        }
        if "preview_digest" not in preview_cols:
            db.execute(
                "ALTER TABLE chat_rewind_previews ADD COLUMN "
                "preview_digest TEXT NOT NULL DEFAULT ''"
            )
        db.execute(
            """CREATE TABLE IF NOT EXISTS chat_rewind_operations (
                request_id TEXT PRIMARY KEY, chat_id TEXT NOT NULL,
                event_id TEXT NOT NULL, mode TEXT NOT NULL,
                revision TEXT NOT NULL, payload_hash TEXT NOT NULL,
                status TEXT NOT NULL, owner_pid INTEGER NOT NULL,
                owner_instance TEXT NOT NULL DEFAULT '',
                usage_exclusions TEXT NOT NULL DEFAULT '[]',
                result TEXT, error TEXT,
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            )"""
        )
        rewind_operation_cols = {
            row[1] for row in db.execute(
                "PRAGMA table_info(chat_rewind_operations)"
            )
        }
        if "owner_instance" not in rewind_operation_cols:
            db.execute(
                "ALTER TABLE chat_rewind_operations ADD COLUMN "
                "owner_instance TEXT NOT NULL DEFAULT ''"
            )
        db.execute(
            "CREATE INDEX IF NOT EXISTS rewind_operations_chat "
            "ON chat_rewind_operations(chat_id, created_at)"
        )
        db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS rewind_operation_active "
            "ON chat_rewind_operations(chat_id) "
            "WHERE status IN ('prepared', 'running', 'uncertain')"
        )


def migrate_schema_2(connection):
    runner = connection.execute(
        "SELECT value FROM bureau_settings WHERE key = 'autoname_runner'"
    ).fetchone()
    if runner is not None:
        connection.execute(
            "INSERT OR IGNORE INTO bureau_settings (key, value) "
            "VALUES ('commit_message_runner', ?)",
            (runner["value"],),
        )


def migrate_schema_3(connection):
    chat_cols = {
        row[1] for row in connection.execute("PRAGMA table_info(chats)").fetchall()
    }
    if "claude_turn_settings" not in chat_cols:
        connection.execute(
            "ALTER TABLE chats ADD COLUMN claude_turn_settings "
            "TEXT NOT NULL DEFAULT '{}'"
        )


def migrate_schema_4(connection):
    chat_cols = {
        row[1] for row in connection.execute("PRAGMA table_info(chats)").fetchall()
    }
    if "claude_files_from" not in chat_cols:
        # First user message uuid of the first Claude turn with file checkpoints.
        connection.execute("ALTER TABLE chats ADD COLUMN claude_files_from TEXT")


def migrate_schema_5(connection):
    connection.execute("ALTER TABLE chats ADD COLUMN instruction_sources TEXT")


def migrate_schema_6(connection):
    # NULL: nothing to do; empty: /badge opened the chat; text: title to apply.
    connection.execute("ALTER TABLE chats ADD COLUMN pending_title TEXT")


def migrate_schema_7(connection):
    connection.execute(
        "ALTER TABLE chat_jobs ADD COLUMN unread INTEGER NOT NULL DEFAULT 0"
    )
    connection.execute(
        "CREATE INDEX chat_jobs_unread ON chat_jobs(chat_id) WHERE unread = 1"
    )


def migrate_schema_8(connection):
    # Claude's Approve mode was replaced by Accept edits. Queued messages keep
    # their own mode, and an unknown one would run without asking.
    connection.execute("UPDATE chats SET mode = 'accept_edits' WHERE mode = 'approve'")
    connection.execute(
        "UPDATE chat_queue SET request_json = json_set(request_json, '$.mode', 'accept_edits') "
        "WHERE json_valid(request_json) AND json_extract(request_json, '$.mode') = 'approve'"
    )


def migrate_schema_9(connection):
    connection.execute(
        """CREATE TABLE worktrees (
            path TEXT PRIMARY KEY, repository TEXT NOT NULL, source TEXT NOT NULL,
            branch TEXT NOT NULL, created_at REAL NOT NULL
        )"""
    )


def migrate_schema_10(connection):
    connection.execute(
        """CREATE TABLE scheduled_tasks (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, prompt TEXT NOT NULL,
            provider TEXT NOT NULL, model TEXT NOT NULL, mode TEXT NOT NULL,
            directory TEXT, schedule TEXT NOT NULL, enabled INTEGER NOT NULL,
            next_run_at REAL, created_at REAL NOT NULL
        )"""
    )
    connection.execute(
        """CREATE TABLE scheduled_runs (
            task_id TEXT NOT NULL, chat_id TEXT, job_id TEXT, started_at REAL NOT NULL,
            status TEXT NOT NULL, error TEXT
        )"""
    )
    connection.execute("CREATE INDEX scheduled_runs_task ON scheduled_runs(task_id, started_at)")


def apply_migrations(path: Path, migrations: Sequence[Migration]) -> int:
    initialize_journal(path)
    with closing(connect_db(path)) as db:
        current = db.execute("PRAGMA user_version").fetchone()[0]
        if current > len(migrations):
            raise RuntimeError(
                f"Schema database {current} più recente del massimo supportato "
                f"({len(migrations)}); downgrade non consentito"
            )
        for index in range(current, len(migrations)):
            db.execute("BEGIN IMMEDIATE")
            try:
                migrations[index](db)
                db.execute(f"PRAGMA user_version = {index + 1}")
                db.commit()
            except BaseException:
                db.rollback()
                raise
        return len(migrations)


def startup_recovery(
    path: Path,
    *,
    owner_pid: int,
    owner_instance: str,
    process_exists: Callable[[int], bool],
    logger,
) -> None:
    now = time.time()
    with closing(connect_db(path)) as db, db:
        for job in db.execute(
            "SELECT id, chat_id, owner_pid FROM chat_jobs WHERE status = 'running'"
        ):
            if process_exists(job["owner_pid"]):
                continue
            result = interrupted_job_result(job["chat_id"])
            db.execute(
                "UPDATE chat_jobs SET status = 'error', result = ? "
                "WHERE id = ? AND status = 'running'",
                (json.dumps(result), job["id"]),
            )
            db.execute(
                "UPDATE job_interactions SET status = 'interrupted', updated_at = ? "
                "WHERE job_id = ? AND status IN ('pending', 'resolving')",
                (now, job["id"]),
            )
            logger.warning("Lavoro Copilot interrotto all'avvio: %s", job["id"])
        db.execute(
            "UPDATE chat_queue SET status = 'paused', updated_at = ? "
            "WHERE status = 'queued' AND owner_pid != ?",
            (now, owner_pid),
        )
        db.execute(
            "UPDATE chat_queue SET status = 'uncertain', updated_at = ? "
            "WHERE status = 'dispatching' AND owner_pid != ?",
            (now, owner_pid),
        )
        db.execute(
            "UPDATE chat_rewind_operations SET status = 'uncertain', updated_at = ? "
            "WHERE status = 'running' AND owner_instance != ?",
            (now, owner_instance),
        )
        db.execute(
            "UPDATE chat_rewind_operations SET status = 'failed', "
            "error = 'operazione non avviata prima dell''arresto del servizio', "
            "updated_at = ? WHERE status = 'prepared' AND owner_instance != ?",
            (now, owner_instance),
        )
