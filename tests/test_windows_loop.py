import isolated_env
import asyncio
import sys
import unittest
from unittest.mock import patch


@unittest.skipUnless(sys.platform == "win32", "Windows proactor only")
class WindowsLoopTest(unittest.TestCase):
    def serve_after_failed_accept(self, winerror):
        from bureau.services.windows_loop import new_event_loop

        native_accept = asyncio.IocpProactor.accept
        failures = [OSError(22, "accept failed", None, winerror)]

        def accept(proactor, listener):
            if failures:
                future = proactor._loop.create_future()
                future.set_exception(failures.pop())
                return future
            return native_accept(proactor, listener)

        async def scenario():
            async def handle(_reader, writer):
                writer.write(b"ok")
                writer.close()

            server = await asyncio.start_server(handle, "127.0.0.1", 0)
            async with server:
                port = server.sockets[0].getsockname()[1]
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection("127.0.0.1", port), 5,
                )
                try:
                    return await asyncio.wait_for(reader.read(), 5)
                finally:
                    writer.close()

        with patch.object(asyncio.IocpProactor, "accept", accept):
            with asyncio.Runner(loop_factory=new_event_loop) as runner:
                runner.get_loop().set_exception_handler(lambda *_args: None)
                return runner.run(scenario())

    def test_listener_survives_aborted_connection(self):
        with self.assertLogs("bureau.services.windows_loop", "WARNING"):
            self.assertEqual(self.serve_after_failed_accept(64), b"ok")

    def test_other_accept_errors_are_not_retried(self):
        with self.assertRaises((OSError, TimeoutError)):
            self.serve_after_failed_accept(5)


if __name__ == "__main__":
    unittest.main()
