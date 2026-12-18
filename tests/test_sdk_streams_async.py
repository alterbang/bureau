import isolated_env
import asyncio
import logging
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bureau.core.async_host import AsyncHost
from providers.claude.runtime import ClaudeSdkManager
from providers.copilot.runtime import CopilotProvider


class AsyncSdkStreamTests(unittest.TestCase):
    def test_claude_failed_shutdown_can_be_retried(self):
        host = AsyncHost()
        self.addCleanup(host.close)
        manager = ClaudeSdkManager(
            cli_bin=lambda: None, options=lambda request: None, job_id=lambda: None,
            logger=logging.getLogger(__name__), model_cache_seconds=60, host=host,
            run_db=None, notify=None, publish=None, human_request_timeout=1,
            human_job_timeout=1, interaction_text_limit=100,
        )
        self.addCleanup(manager.close)
        manager.start()
        loop = manager.loop
        with patch.object(host, "run", side_effect=TimeoutError("timeout")):
            with self.assertRaises(TimeoutError):
                manager.close()
        self.assertIs(manager.loop, loop)
        self.assertTrue(manager.closing)
        manager.close()
        self.assertIsNone(manager.loop)

    def test_async_iterators_cancel_their_own_turn_when_closed(self):
        async def exercise(provider, tasks):
            cancelled = asyncio.Event()

            async def execute(_request, _prompt, emit, job_id=None):
                try:
                    emit({"type": "first", "job_id": job_id})
                    await asyncio.Event().wait()
                finally:
                    cancelled.set()

            provider.execute = execute
            stream = provider.stream_events(None, "prompt", job_id="job")
            self.assertEqual(await anext(stream), {"type": "first", "job_id": "job"})
            await stream.aclose()
            self.assertTrue(cancelled.is_set())
            self.assertEqual(tasks, set())

        host = AsyncHost()
        self.addCleanup(host.close)
        copilot_tasks = set()
        copilot = CopilotProvider(
            lambda: SimpleNamespace(tasks=copilot_tasks),
            SimpleNamespace(timeout=2, logger=logging.getLogger(__name__)),
        )
        claude = ClaudeSdkManager(
            cli_bin=lambda: None, options=lambda request: None, job_id=lambda: None,
            logger=logging.getLogger(__name__), model_cache_seconds=60, host=host,
            run_db=None, notify=None, publish=None, human_request_timeout=1,
            human_job_timeout=1, interaction_text_limit=100,
        )
        host.run(lambda: exercise(copilot, copilot_tasks))
        host.run(lambda: exercise(claude, claude.tasks))
