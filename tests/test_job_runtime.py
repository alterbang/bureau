import isolated_env
import json
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from bureau.core.jobs import JobRuntimeService


class JobRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(
            """
            CREATE TABLE chat_jobs (
                id TEXT PRIMARY KEY, chat_id TEXT, status TEXT, owner_pid INTEGER,
                runner TEXT, runtime_generation INTEGER, model TEXT, result TEXT,
                progress TEXT, abort_state TEXT NOT NULL DEFAULT 'none'
            );
            CREATE TABLE job_interactions (
                id TEXT PRIMARY KEY, job_id TEXT, status TEXT, updated_at REAL
            );
            """
        )
        self.registry = Mock()
        self.registry.adapter.return_value = None
        self.registry.module.return_value = None
        self.registry.module_for_request.return_value = None
        self.logger = Mock()
        self.service = JobRuntimeService(
            logger=self.logger,
            process_exists=lambda _pid: False,
            provider_registry=self.registry,
            runtime_for=lambda _runner: None,
            database_scope=lambda: _Context(),
            get_db=lambda: self.db,
            human_job_timeout=1800,
            interaction_text_limit=16000,
            clock=lambda: 123.0,
            monotonic=lambda: 10.0,
        )
        self.addCleanup(self.db.close)

    def test_refresh_recovers_dead_job_and_interactions(self):
        self.db.execute(
            "INSERT INTO chat_jobs "
            "(id, chat_id, status, owner_pid, runner, progress, abort_state) "
            "VALUES ('job', 'chat', 'running', 77, 'sdk', '{}', 'none')"
        )
        self.db.execute(
            "INSERT INTO job_interactions (id, job_id, status) "
            "VALUES ('question', 'job', 'pending')"
        )
        self.db.commit()

        row = self.service.refresh_job(self.db, "job")

        self.assertEqual(row["status"], "error")
        result = json.loads(row["result"])
        self.assertEqual(result["error_key"], "job.interrupted")
        self.assertEqual(result["error_params"], {})
        self.assertEqual(result["code"], "job.failed")
        interaction = self.db.execute(
            "SELECT status, updated_at FROM job_interactions WHERE id = 'question'"
        ).fetchone()
        self.assertEqual(tuple(interaction), ("interrupted", 123.0))

    def test_question_validation_enforces_choices_and_freeform_policy(self):
        row = {
            "kind": "question",
            "payload": '{"choices":["uno","due"],"allow_freeform":false}',
        }

        self.assertEqual(
            self.service.validate_interaction_decision(
                row, {"action": "answer", "answer": "uno", "freeform": False},
            ),
            {"action": "answer", "answer": "uno", "freeform": False},
        )
        self.assertIsNone(self.service.validate_interaction_decision(
            row, {"action": "answer", "answer": "altro", "freeform": False},
        ))
        self.assertIsNone(self.service.validate_interaction_decision(
            row, {"action": "answer", "answer": "altro", "freeform": True},
        ))
        self.assertEqual(
            self.service.validate_interaction_decision(row, {"action": "cancel"}),
            {"action": "cancel"},
        )

    def test_queue_and_interaction_payloads_decode_json_columns(self):
        interaction = {
            "id": "i", "chat_id": "c", "job_id": "j", "sdk_id": "s",
            "kind": "question", "payload": '{"choices":["yes"]}', "status": "pending",
            "expires_at": 1.0, "decision": None, "delivered_at": None,
            "confirmed_at": None,
        }
        queue = {
            "id": "q", "chat_id": "c", "content": "test", "status": "queued",
            "message_id": None, "created_at": 1.0, "updated_at": 1.0,
            "request_json": "{}",
        }

        self.assertEqual(self.service.interaction_payload(interaction)["payload"], {
            "choices": ["yes"],
        })
        self.assertNotIn("request_json", self.service.queue_payload(queue))

    def test_transient_results_are_bounded_and_locks_are_keyed(self):
        lock_a = self.service.operation_lock("chat")
        self.assertIs(lock_a, self.service.operation_lock("chat"))
        for index in range(129):
            self.service.retain_transient_result(str(index), {"index": index})

        self.assertIsNone(self.service.transient_result("0"))
        self.assertEqual(self.service.transient_result("128"), {"index": 128})

    def test_enqueue_is_idempotent_and_persists_dispatch_arguments(self):
        self.db.executescript(
            """
            CREATE TABLE chats (
                id TEXT PRIMARY KEY, permissions TEXT, tool_permissions TEXT,
                working_directory TEXT, mode TEXT, auto_tier TEXT,
                reasoning_effort TEXT
            );
            CREATE TABLE chat_queue (
                sequence INTEGER, id TEXT PRIMARY KEY, chat_id TEXT, content TEXT,
                request_json TEXT, status TEXT, owner_pid INTEGER, message_id TEXT,
                created_at REAL, updated_at REAL
            );
            """
        )
        self.db.execute(
            "INSERT INTO chat_jobs "
            "(id, chat_id, status, owner_pid, runner, runtime_generation) "
            "VALUES ('active', 'chat', 'running', 77, 'sdk', 1)"
        )
        self.db.execute(
            "INSERT INTO chats VALUES ('chat', '[\"write\"]', '[\"shell\"]', "
            "'/repo', 'agent', 'high', 'medium')"
        )
        self.db.commit()
        self.registry.adapter.return_value = None

        service = JobRuntimeService(
            logger=self.logger,
            process_exists=lambda _pid: True,
            provider_registry=self.registry,
            runtime_for=lambda _runner: SimpleNamespace(generation=1),
            database_scope=lambda: _Context(),
            get_db=lambda: self.db,
            human_job_timeout=1800,
            interaction_text_limit=16000,
            valid_session_id=lambda value: value in {"chat", "request", "late"},
            provider_disabled_error=lambda _db, _provider: None,
            chat_provider=lambda _db, _chat_id: "copilot",
            copilot_providers={"copilot"},
            active_message_limit=16000,
            queue_limit=5,
            chat_args=lambda *args, **kwargs: SimpleNamespace(
                model="gpt-test", permissions=("write",), tools=("shell",),
                servers={}, working_directory=kwargs["working_directory"],
                mode=kwargs["mode"], auto_tier=kwargs["auto_tier"],
                reasoning_effort=kwargs["reasoning_effort"],
            ),
            selected_mcp_servers=lambda _db, _chat_id: [],
            process_id=77,
            dispatch_next_queued_chat=Mock(),
        )
        data = {"request_id": "request", "text": " messaggio "}

        first, first_status = service.enqueue("chat", data)
        second, second_status = service.enqueue("chat", data)

        self.assertEqual(first_status, 202)
        self.assertEqual(second_status, 200)
        self.assertEqual(first.data["status"], "queued")
        self.assertEqual(second.data["id"], "request")
        saved = self.db.execute(
            "SELECT content, request_json FROM chat_queue WHERE id = 'request'"
        ).fetchone()
        self.assertEqual(saved["content"], "messaggio")
        self.assertEqual(
            json.loads(saved["request_json"])["working_directory"],
            "/repo",
        )
        self.db.execute("UPDATE chat_jobs SET abort_state = 'requested' WHERE id = 'active'")
        self.db.commit()
        _, status = service.enqueue("chat", {"request_id": "late", "text": "late"})
        self.assertEqual(status, 409)


class _Context:
    def __enter__(self):
        return self

    def __exit__(self, _kind, _value, _traceback):
        return False


if __name__ == "__main__":
    unittest.main()
