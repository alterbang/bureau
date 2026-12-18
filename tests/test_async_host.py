import isolated_env
import asyncio
import contextvars
import sys
import threading
import time
import unittest

from bureau.core.async_host import (
    AsyncHost, AsyncHostClosedError, AsyncHostError, AsyncHostTimeoutError,
)


class AsyncHostTests(unittest.TestCase):
    def test_hosts_are_lazy_isolated_and_close_idempotently(self):
        first = AsyncHost(name="test-async-host-first")
        second = AsyncHost(name="test-async-host-second")
        self.addCleanup(second.close)
        self.addCleanup(first.close)

        self.assertFalse(first.started)
        self.assertFalse(second.started)

        async def identify():
            return asyncio.get_running_loop(), threading.current_thread()

        first_loop, first_thread = first.run(identify)
        self.assertIs(first.loop, first_loop)
        self.assertIs(first.thread, first_thread)
        self.assertNotEqual(first_thread, threading.current_thread())
        self.assertFalse(second.started)

        second_loop, second_thread = second.run(identify)
        self.assertIsNot(first_loop, second_loop)
        self.assertIsNot(first_thread, second_thread)

        first.close()
        first.close()
        self.assertFalse(first.started)
        with self.assertRaises(AsyncHostClosedError):
            first.run(identify)

    def test_bridge_rejects_sync_wait_on_its_own_loop(self):
        host = AsyncHost(name="test-async-host-self-wait")
        self.addCleanup(host.close)

        async def identify():
            with self.assertRaises(AsyncHostError):
                host.run(asyncio.sleep(0))

        host.run(identify)

    def test_bridge_does_not_transfer_caller_context(self):
        host = AsyncHost(name="test-async-host-context")
        self.addCleanup(host.close)
        variable = contextvars.ContextVar("request_context", default=None)
        token = variable.set("caller")
        try:
            self.assertIsNone(host.run(lambda: asyncio.sleep(0, result=variable.get())))
        finally:
            variable.reset(token)

    def test_concurrent_close_waits_for_the_same_shutdown(self):
        host = AsyncHost(name="test-async-host-concurrent-close")
        self.addCleanup(host.close)
        running = threading.Event()
        cancelling = threading.Event()
        release = threading.Event()
        errors = []

        async def work():
            running.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelling.set()
                await asyncio.to_thread(release.wait)

        def close():
            try:
                host.close()
            except Exception as exc:
                errors.append(exc)

        future = host.submit(work)
        self.assertTrue(running.wait(5))
        first = threading.Thread(target=close)
        second = threading.Thread(target=close)
        first.start()
        try:
            self.assertTrue(cancelling.wait(5))
            second.start()
        finally:
            release.set()
            first.join(10)
            if second.ident is not None:
                second.join(10)
        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(errors, [])
        self.assertTrue(future.done())
        self.assertFalse(host.started)

    def test_subprocess_pipes_and_termination_on_host_loop(self):
        host = AsyncHost(name="test-async-host-subprocess")
        self.addCleanup(host.close)

        async def exercise():
            loop = asyncio.get_running_loop()
            if sys.platform == "win32":
                self.assertIsInstance(loop, asyncio.ProactorEventLoop)
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-c",
                "import sys,time; "
                "sys.stdout.buffer.write(b'o'*100000); sys.stdout.flush(); "
                "sys.stderr.buffer.write(b'e'*100000); sys.stderr.flush(); "
                "time.sleep(30)",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(asyncio.gather(
                    child.stdout.readexactly(100000),
                    child.stderr.readexactly(100000),
                ), timeout=10)
                self.assertEqual(stdout, b"o" * 100000)
                self.assertEqual(stderr, b"e" * 100000)
                self.assertIsNone(child.returncode)
            finally:
                if child.returncode is None:
                    child.terminate()
                await asyncio.wait_for(child.wait(), timeout=10)
            self.assertIsNotNone(child.returncode)

        host.run(exercise, timeout=25)

    def test_timeout_is_explicit_and_cancels_waiter(self):
        host = AsyncHost(name="test-async-host-timeout")
        self.addCleanup(host.close)
        cancelled = threading.Event()

        async def wait_forever():
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with self.assertRaises(AsyncHostTimeoutError):
            host.run(wait_forever, timeout=0.01)
        host.run(lambda: asyncio.sleep(0), timeout=1)
        self.assertTrue(cancelled.wait(1))

    def test_operation_timeout_is_not_reported_as_bridge_timeout(self):
        host = AsyncHost(name="test-async-host-operation-timeout")
        self.addCleanup(host.close)

        async def fail():
            raise TimeoutError("timeout del provider")

        with self.assertRaisesRegex(TimeoutError, "timeout del provider") as raised:
            host.run(fail, timeout=1)
        self.assertNotIsInstance(raised.exception, AsyncHostTimeoutError)

    def test_simultaneous_start_shares_single_loop(self):
        release = threading.Event()
        entered = threading.Event()
        created = []

        def delayed_thread(*, target, **kwargs):
            def delayed_target():
                entered.set()
                if not release.wait(5):
                    return
                target()
            thread = threading.Thread(target=delayed_target, **kwargs)
            created.append(thread)
            return thread

        host = AsyncHost(thread_factory=delayed_thread)
        self.addCleanup(host.close)
        results, errors = [], []

        def run():
            try:
                results.append(host.run(lambda: asyncio.sleep(
                    0, result=asyncio.get_running_loop(),
                )))
            except Exception as exc:
                errors.append(exc)

        first = threading.Thread(target=run)
        second = threading.Thread(target=run)
        first.start()
        self.assertTrue(entered.wait(2))
        second.start()
        release.set()
        first.join(5)
        second.join(5)
        self.assertFalse(first.is_alive())
        self.assertFalse(second.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(created), 1)
        self.assertEqual(results, [host.loop, host.loop])

    def test_close_during_start_waits_for_starting_thread(self):
        release = threading.Event()
        entered = threading.Event()

        def delayed_thread(*, target, **kwargs):
            def delayed_target():
                entered.set()
                if release.wait(5):
                    target()
            return threading.Thread(target=delayed_target, **kwargs)

        host = AsyncHost(thread_factory=delayed_thread)
        errors = []

        def start():
            try:
                host.start()
            except Exception as exc:
                errors.append(exc)

        starter = threading.Thread(target=start)
        starter.start()
        self.assertTrue(entered.wait(2))
        closer = threading.Thread(target=host.close)
        closer.start()
        deadline = time.monotonic() + 2
        while not host.closing and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertTrue(host.closing)
        release.set()
        starter.join(5)
        closer.join(5)
        self.assertFalse(starter.is_alive())
        self.assertFalse(closer.is_alive())
        self.assertFalse(host.started)
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], AsyncHostClosedError)

