import isolated_env
import re
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from bureau.core.rewind import RewindService


class RewindServiceTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE chat_rewind_operations (
                request_id TEXT PRIMARY KEY, chat_id TEXT, status TEXT, result TEXT,
                error TEXT, updated_at REAL
            );
            CREATE TABLE chats (id TEXT PRIMARY KEY, pending_plan TEXT, provider TEXT);
            """
        )
        self.service = RewindService(
            logger=Mock(),
            provider_registry=Mock(),
            provider_supports=lambda _provider, _capability: True,
            valid_session_id=lambda value: value == "chat",
            run_sdk_operation=Mock(),
            get_db=lambda: self.db,
            running_chat_job=lambda _chat_id: None,
            session_is_running=lambda _path: False,
            session_state_dir=Path("."),
            sdk_runtime=lambda: SimpleNamespace(active=set(), blocked_sessions=set()),
            job_runtime=SimpleNamespace(has_direct_stream=lambda _chat_id: False),
            message_timestamp=lambda value: value,
            normalize_timestamp=lambda value: value,
            event_id_pattern=re.compile(
                r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                r"[0-9a-f]{4}-[0-9a-f]{12}$"
            ),
            clock=lambda: 12.5,
        )
        self.addCleanup(self.db.close)

    def test_points_snapshot_filters_invalid_events_and_digest_is_stable(self):
        valid = SimpleNamespace(
            event_id="12345678-1234-1234-1234-123456789abc",
            timestamp="now", user_message="prompt", can_restore_files=True,
            turn_changed_files=(), file_count=0, lines_added=1, lines_removed=0,
            is_autopilot_continuation=False,
        )
        invalid = SimpleNamespace(
            **{
                **vars(valid),
                "event_id": "not-an-event",
            }
        )
        continuation = SimpleNamespace(
            **{
                **vars(valid),
                "is_autopilot_continuation": True,
            }
        )
        result = SimpleNamespace(
            points=[valid, invalid, continuation],
            file_change_tracking_enabled=True,
            unavailable_reason=None,
        )

        snapshot, digest = self.service.points_payload(result)
        again, same_digest = self.service.points_payload(result)

        self.assertEqual(len(snapshot["points"]), 1)
        self.assertEqual(snapshot, again)
        self.assertEqual(digest, same_digest)

    def test_operation_storage_and_payload_preserve_status_and_error(self):
        self.db.execute(
            "INSERT INTO chat_rewind_operations "
            "(request_id, chat_id, status) VALUES ('request', 'chat', 'running')"
        )

        self.service.store_operation(
            self.db, "request", "uncertain", error="ack incerto",
        )
        row = self.db.execute(
            "SELECT * FROM chat_rewind_operations WHERE request_id = 'request'"
        ).fetchone()

        self.assertEqual(
            self.service.operation_payload(row),
            {
                "request_id": "request", "chat_id": "chat", "status": "uncertain",
                "result": None, "error": "ack incerto",
            },
        )
        self.assertEqual(row["updated_at"], 12.5)

    def test_missing_chat_blocks_rewind_without_provider_or_sdk_calls(self):
        self.assertEqual(
            self.service.state_error("missing"),
            {"$bureau_message": "api.chat.notFound", "parameters": {}},
        )

    def test_persisted_localized_error_is_read_as_a_translation_key(self):
        self.db.execute(
            "INSERT INTO chat_rewind_operations "
            "(request_id, chat_id, status) VALUES ('request', 'chat', 'running')"
        )
        error = {
            "$bureau_message": "api.rewind.operationUncertainNoRetry",
            "parameters": {},
        }
        self.service.store_operation(
            self.db, "request", "uncertain", error=error,
        )
        row = self.db.execute(
            "SELECT * FROM chat_rewind_operations WHERE request_id = 'request'"
        ).fetchone()
        self.assertEqual(self.service.operation_payload(row)["error"], error)


if __name__ == "__main__":
    unittest.main()
