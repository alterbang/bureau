import isolated_env
import asyncio
import threading
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from bureau.core.job_events import JobEventHub
from bureau.core.jobs import JobRuntimeService


class JobEventHubTests(unittest.TestCase):
    def test_finalization_failure_publishes_reconciled_error(self):
        async def exercise():
            service = JobRuntimeService.__new__(JobRuntimeService)
            service.active_tasks = set()
            service.logger = Mock()
            service._process_job = AsyncMock(side_effect=RuntimeError("errore simulato"))
            service.schedule_job_update = Mock()

            async def run_db(operation):
                operation(SimpleNamespace(execute=lambda *_args: SimpleNamespace(rowcount=1)))

            service.run_db = run_db
            await service._run_job("job-a", "chat-a", None, (), None)
            service.schedule_job_update.assert_called_once_with("job-a")

        asyncio.run(exercise())

    def test_slow_publication_does_not_delay_job_completion(self):
        async def exercise():
            service = JobRuntimeService.__new__(JobRuntimeService)
            service.event_hub = object()
            service.pending_job_updates = set()
            service.job_update_task = None
            service.cleanup_job_files = lambda _attachments: None
            service.database_scope = nullcontext
            service.dispatch_queued_callback = Mock()
            service._apply_pending_title = Mock()
            push = SimpleNamespace(schedule_event=Mock())
            service.web_push_service = lambda: push
            started = asyncio.Event()
            release = asyncio.Event()
            published = []

            async def publish(job_id):
                started.set()
                await release.wait()
                published.append(job_id)

            async def run_db(operation):
                operation(SimpleNamespace(execute=lambda *_args: None))

            async def events(_job_id):
                yield 'data: {"type":"done","chat_id":"chat-a"}\n\n'

            service.publish_job_update = publish
            service.run_db = run_db
            service.schedule_job_update("other-job")
            await asyncio.wait_for(started.wait(), 2)
            try:
                await asyncio.wait_for(
                    service._process_job("job-a", "chat-a", events, (), None),
                    timeout=1,
                )
                push.schedule_event.assert_called_once_with("done", "chat-a", "job-a")
                service.dispatch_queued_callback.assert_called_once_with("chat-a")
            finally:
                release.set()
                await asyncio.wait_for(service.job_update_task, 2)
            self.assertCountEqual(published, ["other-job", "job-a"])

        asyncio.run(exercise())

    def test_snapshot_does_not_replay_a_publication_read_before_it(self):
        async def exercise():
            loop = asyncio.get_running_loop()
            hub = JobEventHub(loop)
            service = JobRuntimeService.__new__(JobRuntimeService)
            service.event_hub = hub
            started = asyncio.Event()
            release = threading.Event()
            state = {"status": "running"}

            def job_snapshot(_job_id):
                captured = dict(state)
                loop.call_soon_threadsafe(started.set)
                self.assertTrue(release.wait(2))
                return {"job_id": "job-a", **captured}

            service.job_snapshot = job_snapshot
            publisher = asyncio.create_task(service.publish_job_update("job-a"))
            await asyncio.wait_for(started.wait(), 2)
            stream = hub.stream(
                lambda: asyncio.sleep(0, result={"jobs": [{"job_id": "job-a", **state}]}),
            )
            pending_snapshot = asyncio.create_task(anext(stream))
            state["status"] = "done"
            release.set()
            await asyncio.wait_for(publisher, 2)
            frame = await asyncio.wait_for(pending_snapshot, 2)
            self.assertIn(f"id: {hub.generation}:1\n", frame)
            self.assertIn('"status":"done"', frame)
            await stream.aclose()

        asyncio.run(exercise())

    def test_snapshot_and_replay_use_a_process_scoped_cursor(self):
        async def exercise():
            hub = JobEventHub(asyncio.get_running_loop())
            hub.publish("job", {"job_id": "job-a", "status": "running"})
            cursor = f"{hub.generation}:1"
            hub.publish("job", {"job_id": "job-a", "status": "done"})
            stream = hub.stream(lambda: asyncio.sleep(0, result={"jobs": []}), cursor)
            first = await anext(stream)
            self.assertIn(f"id: {hub.generation}:2\n", first)
            self.assertIn('"status":"done"', first)
            await stream.aclose()

            other = JobEventHub(asyncio.get_running_loop())
            stream = other.stream(lambda: asyncio.sleep(0, result={"jobs": []}), cursor)
            reset = await anext(stream)
            snapshot = await anext(stream)
            self.assertIn("event: resync", reset)
            self.assertIn("event: snapshot", snapshot)
            await stream.aclose()

        asyncio.run(exercise())

    def test_expired_cursor_requests_snapshot_after_overflow(self):
        async def exercise():
            hub = JobEventHub(asyncio.get_running_loop(), event_limit=1)
            hub.publish("job", {"job_id": "job-a"})
            hub.publish("job", {"job_id": "job-b"})
            stream = hub.stream(
                lambda: asyncio.sleep(0, result={"jobs": ["job-b"]}),
                f"{hub.generation}:0",
            )
            reset = await anext(stream)
            snapshot = await anext(stream)
            self.assertIn("event: resync", reset)
            self.assertIn('"jobs":["job-b"]', snapshot)
            await stream.aclose()

        asyncio.run(exercise())

    def test_oversized_cursor_requests_resync_without_parsing_it(self):
        async def exercise():
            hub = JobEventHub(asyncio.get_running_loop())
            cursor = f"{hub.generation}:" + "9" * 5000
            stream = hub.stream(
                lambda: asyncio.sleep(0, result={"jobs": []}),
                cursor,
            )
            reset = await anext(stream)
            snapshot = await anext(stream)
            self.assertIn("event: resync", reset)
            self.assertIn("event: snapshot", snapshot)
            await stream.aclose()

        asyncio.run(exercise())

    def test_overflow_after_cursor_validation_requests_resync(self):
        async def exercise():
            hub = JobEventHub(asyncio.get_running_loop(), event_limit=1)
            hub.publish("job", {"job_id": "job-a", "status": "running"})
            parse_cursor = hub._parse_cursor

            def validate_then_overflow(cursor):
                result = parse_cursor(cursor)
                hub.publish("job", {"job_id": "job-a", "status": "done"})
                hub.publish("job", {"job_id": "job-b", "status": "running"})
                return result

            hub._parse_cursor = validate_then_overflow
            stream = hub.stream(
                lambda: asyncio.sleep(0, result={"jobs": ["job-b"]}),
                f"{hub.generation}:1",
            )
            self.assertIn("event: resync", await anext(stream))
            self.assertIn('"jobs":["job-b"]', await anext(stream))
            await stream.aclose()

        asyncio.run(exercise())

    def test_snapshot_then_replays_events_published_during_snapshot(self):
        async def exercise():
            hub = JobEventHub(asyncio.get_running_loop())
            started = asyncio.Event()
            release = asyncio.Event()

            async def snapshot():
                started.set()
                await release.wait()
                return {"jobs": [{"job_id": "job-a", "status": "running"}]}

            stream = hub.stream(snapshot)
            pending_snapshot = asyncio.create_task(anext(stream))
            await started.wait()
            hub.publish("job", {"job_id": "job-a", "status": "done"})
            release.set()
            self.assertIn('"status":"running"', await pending_snapshot)
            self.assertIn('"status":"done"', await anext(stream))
            await stream.aclose()

        asyncio.run(exercise())

    def test_overflow_during_snapshot_requests_another_snapshot(self):
        async def exercise():
            hub = JobEventHub(asyncio.get_running_loop(), event_limit=1)
            started = asyncio.Event()
            release = asyncio.Event()
            calls = 0

            async def snapshot():
                nonlocal calls
                calls += 1
                if calls == 1:
                    started.set()
                    await release.wait()
                return {"version": calls}

            stream = hub.stream(snapshot)
            pending_snapshot = asyncio.create_task(anext(stream))
            await started.wait()
            hub.publish("job", {"status": "running"})
            hub.publish("job", {"status": "done"})
            release.set()
            self.assertIn('"version":1', await pending_snapshot)
            self.assertIn("event: resync", await anext(stream))
            self.assertIn('"version":2', await anext(stream))
            await stream.aclose()

        asyncio.run(exercise())
