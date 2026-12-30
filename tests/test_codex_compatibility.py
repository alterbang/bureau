import isolated_env
import asyncio
import json
import os
import shutil
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from bureau.core.async_host import iterate_sync
from providers.codex.forks import fork_thread, rewind_points
from providers.codex.history import read_messages
from providers.codex.models import CodexChatRequest
from providers.codex.stream import stream


class LocalResponses(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def emit(name, **data):
            payload = json.dumps({"type": name, **data})
            self.wfile.write(f"event: {name}\ndata: {payload}\n\n".encode())
            self.wfile.flush()

        emit("response.created", response={"id": "r1", "status": "in_progress"})
        item = {"type": "message", "role": "assistant", "id": "a1", "content": []}
        emit("response.output_item.added", item=item)
        emit("response.output_text.delta", delta="OK")
        self.server.started.set()
        if not self.server.release.wait(15):
            return
        item["content"] = [{"type": "output_text", "text": "OK"}]
        try:
            emit("response.output_item.done", item=item)
            emit("response.completed", response={
                "id": "r1", "status": "completed", "output": [item],
                "usage": {"input_tokens": 20, "output_tokens": 5, "total_tokens": 25},
            })
        except (BrokenPipeError, ConnectionResetError):
            # An interrupted turn closes the response stream.
            return


@unittest.skipUnless(os.environ.get("BUREAU_TEST_CODEX_CLI") == "1", "Codex CLI opt-in")
class CodexCompatibilityTests(unittest.TestCase):
    def test_native_turns_restart_forks_steering_and_stop(self):
        binary = os.environ.get("BUREAU_TEST_CODEX_BIN") or shutil.which("codex")
        self.assertTrue(binary, "Codex CLI not found")
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cwd = self.enterContext(tempfile.TemporaryDirectory())
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), LocalResponses))
        server.release = threading.Event()
        server.started = threading.Event()
        server.release.set()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.release.set)
        (home / "config.toml").write_text(
            'model_provider = "localtest"\nmodel = "gpt-5.4"\n'
            '[model_providers.localtest]\nname = "localtest"\n'
            f'base_url = "http://127.0.0.1:{server.server_port}/v1"\nwire_api = "responses"\n',
            encoding="utf-8",
        )
        backend = isolated_env.create_test_backend(self, home=home, codex_home=home, codex_bin=binary)
        spawn = asyncio.create_subprocess_exec

        async def isolated_spawn(*args, **kwargs):
            kwargs["env"] = {
                "HOME": str(home), "USERPROFILE": str(home), "CODEX_HOME": str(home),
                "PATH": os.environ["PATH"],
            }
            return await spawn(*args, cwd=cwd, **kwargs)

        def start():
            manager = backend.CodexManager()
            self.addCleanup(manager.close)
            manager.human_job_timeout = 20
            with patch.object(asyncio, "create_subprocess_exec", isolated_spawn):
                manager.start()
            return manager

        manager = start()
        options = manager.thread_options("ask", cwd)
        thread_id = manager.call("thread/start", options)["thread"]["id"]
        manager.loaded.add(thread_id)
        request = CodexChatRequest(thread_id, "auto", "ask", cwd, reasoning_effort="low")

        def run(action=None):
            if action:
                server.release.clear()
                server.started.clear()
            events = stream(
                request, "Hello", manager=manager, run_db=manager.run_db, job_id="test-job",
                sse=lambda event: event, logger=manager.logger,
            )
            for event in iterate_sync(manager.host, events):
                if action and event["type"] == "sdk.turn.accepted":
                    self.assertTrue(server.started.wait(10))
                    action()
                    server.release.set()
                if event["type"] == "done":
                    if not action:
                        self.assertEqual(event["message_usage"]["total_tokens"], 25)
                    return event["turn_id"]
                if event["type"] == "cancelled":
                    return None
                if event["type"] == "error":
                    self.fail(event["error"])
            self.fail("Missing terminal event")

        first = run()
        self.assertTrue(first)
        manager.close()
        manager = start()
        self.assertTrue(run())
        self.assertTrue(manager.call("thread/read", {"threadId": thread_id})["thread"]["model"])
        self.assertIn(thread_id, {thread["id"] for thread in manager.pages("thread/list", {})})
        manager.call("thread/name/set", {"threadId": thread_id, "name": "Test"})
        self.assertEqual(manager.call("thread/read", {"threadId": thread_id})["thread"]["name"], "Test")
        points = rewind_points(manager, thread_id)["points"]
        self.assertEqual([point["fork_boundary"] for point in points], [first])
        for params, count in (({"lastTurnId": first}, 1), ({}, 2)):
            fork_id = fork_thread(manager, thread_id, **options, **params)
            history = read_messages(fork_id, manager)
            self.assertEqual([m["content"] for m in history if m["role"] == "bot"], ["OK"] * count)
            manager.call("thread/delete", {"threadId": fork_id})

        def steer():
            manager.run(lambda: manager.steer_turn("test-job", "test-steer", "Continue"))

        self.assertTrue(run(steer))
        self.assertIn(("test-steer", "Continue"), [
            (m.get("message_id"), m["content"]) for m in read_messages(thread_id, manager)
        ])
        self.assertIsNone(run(lambda: manager.interrupt(thread_id)))
        manager.call("thread/delete", {"threadId": thread_id})
