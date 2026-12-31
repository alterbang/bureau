import isolated_env
import asyncio
import gzip
import json
import socket
import tempfile
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.cookies import SimpleCookie
from pathlib import Path
from unittest.mock import patch

from itsdangerous import URLSafeTimedSerializer

from bureau.core.db import connect_db
from fake_sdk import FakeSdk
from http_support import HttpTestServer


EXPECTED_ROUTE_METHODS = {
    "/ [GET]",
    "/<path:filename> [GET]",
    "/api/autoname/settings [GET,PUT]",
    "/api/chat-transfer/settings [DELETE,GET,PUT]",
    "/api/chat-transfer/test [POST]",
    "/api/chat-transfer/token [POST]",
    "/api/chat-transfers [POST]",
    "/api/chat-transfers/test [POST]",
    "/api/chat/jobs/<job_id> [GET]",
    "/api/chat/jobs/<job_id>/abort [POST]",
    "/api/chat/jobs/<job_id>/interactions/<interaction_id>/resolve [POST]",
    "/api/chat/jobs/<job_id>/steer [POST]",
    "/api/chat/jobs/<job_id>/tasks/<task_id>/stop [POST]",
    "/api/chat/events [GET]",
    "/api/chat/plan/approve [POST]",
    "/api/chat/plan/cancel [POST]",
    "/api/chat/stream [POST]",
    "/api/chats [GET]",
    "/api/chats/search [POST]",
    "/api/chats/<chat_id> [DELETE]",
    "/api/chats/<chat_id> [GET]",
    "/api/chats/<chat_id>/auto-tier [PUT]",
    "/api/chats/<chat_id>/copy [POST]",
    "/api/chats/<chat_id>/files/<file_id> [GET]",
    "/api/chats/<chat_id>/images/<path:filename> [GET]",
    "/api/chats/<chat_id>/instructions [GET]",
    "/api/chats/<chat_id>/mcp-servers [PUT]",
    "/api/chats/<chat_id>/mcp-servers/<server_name>/toggle [PUT]",
    "/api/chats/<chat_id>/mcp-servers/<server_name>/reconnect [POST]",
    "/api/chats/<chat_id>/mcp-status [GET]",
    "/api/chats/<chat_id>/usage-status [GET]",
    "/api/chats/<chat_id>/permissions [PUT]",
    "/api/chats/<chat_id>/pin [PUT]",
    "/api/chats/<chat_id>/queue [GET,POST]",
    "/api/chats/<chat_id>/queue/<item_id>/cancel [POST]",
    "/api/chats/<chat_id>/queue/<item_id>/resume [POST]",
    "/api/chats/<chat_id>/read [PUT]",
    "/api/chats/<chat_id>/reasoning-effort [PUT]",
    "/api/chats/<chat_id>/rewind [POST]",
    "/api/chats/<chat_id>/rewind-operations/<request_id> [GET]",
    "/api/chats/<chat_id>/rewind-points [GET]",
    "/api/chats/<chat_id>/rewind/preview [POST]",
    "/api/chats/<chat_id>/send [POST]",
    "/api/chats/<chat_id>/title [PUT]",
    "/api/chats/<chat_id>/turn-settings [GET,PUT]",
    "/api/chats/<chat_id>/tool-permissions [PUT]",
    "/api/claude/browser [GET,PUT]",
    "/api/claude/suggestions [GET,PUT]",
    "/api/claude/settings [GET]",
    "/api/codex/settings [GET]",
    "/api/command [POST]",
    "/api/copilot/auto-tiers [GET]",
    "/api/directline/settings [DELETE,GET,POST]",
    "/api/directories [GET]",
    "/api/project-files [GET]",
    "/api/composer-commands [GET]",
    "/api/scheduled-tasks [GET,POST]",
    "/api/scheduled-tasks/<task_id> [DELETE,PUT]",
    "/api/scheduled-tasks/<task_id>/enabled [PUT]",
    "/api/scheduled-tasks/<task_id>/run [POST]",
    "/api/github/settings [GET,PUT]",
    "/api/local-image [GET]",
    "/api/logging/settings [GET,PUT]",
    "/api/login [POST]",
    "/api/locales [GET]",
    "/api/language [PUT]",
    "/api/logout [POST]",
    "/api/mcp-servers [GET,POST]",
    "/api/mcp-servers/<server_id> [DELETE,PUT]",
    "/api/new-chat [POST]",
    "/api/providers [GET]",
    "/api/providers/<provider_id>/icon [GET]",
    "/api/providers/<provider_id>/mono-icon [GET]",
    "/api/providers/settings [GET,PUT]",
    "/api/push/key [GET]",
    "/api/push/subscriptions [DELETE,POST]",
    "/api/push/test [POST]",
    "/api/root-access [DELETE,GET,POST]",
    "/api/service [GET]",
    "/api/service/restart [POST]",
    "/api/service/update [GET,POST]",
    "/api/skills [GET]",
    "/api/skills/add [POST]",
    "/api/skills/remove [POST]",
    "/api/skills/state [PUT]",
    "/api/statistics/account [GET]",
    "/api/statistics/claude/limits [GET]",
    "/api/statistics/codex/account [GET]",
    "/api/statistics/codex/limits [GET]",
    "/api/statistics/local [GET]",
    "/api/statistics/models [GET]",
    "/api/statistics/sessions/<session_id> [GET]",
    "/api/theme/settings [GET,PUT]",
    "/api/tls/ca [GET]",
    "/api/versions [GET]",
    "/index.html [GET]",
    "/login.html [GET]",
}


class HttpBehaviorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.server = isolated_env.create_test_http_server(home=cls.home.name)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.home.cleanup()

    def test_gzip_vary_static_etag_and_conditional_response(self):
        plain = self.server.request(
            "/app.js", headers={"Accept-Encoding": "gzip;q=0"},
        )
        self.assertEqual(plain.status, 200)
        self.assertNotIn("Content-Encoding", plain.headers)
        self.assertIn("Accept-Encoding", plain.headers.get("Vary", ""))
        self.assertIn("ETag", plain.headers)

        compressed = self.server.request(
            "/app.js", headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(compressed.status, 200)
        self.assertEqual(compressed.headers.get("Content-Encoding"), "gzip")
        self.assertIn("Accept-Encoding", compressed.headers.get("Vary", ""))
        self.assertEqual(gzip.decompress(compressed.body), plain.body)
        self.assertNotIn("ETag", compressed.headers)

        not_modified = self.server.request(
            "/app.js",
            headers={
                "Accept-Encoding": "gzip;q=0",
                "If-None-Match": plain.headers["ETag"],
            },
        )
        self.assertEqual(not_modified.status, 304)
        self.assertEqual(not_modified.body, b"")
        self.assertIn("Accept-Encoding", not_modified.headers.get("Vary", ""))
        self.assertNotIn("Content-Encoding", not_modified.headers)

    def test_route_and_method_inventory_matches_flask_baseline(self):
        def verify(backend):
            expected_routes = EXPECTED_ROUTE_METHODS.copy()
            if "codex" not in backend.ACTIVE_PROVIDER_IDS:
                expected_routes.discard("/api/statistics/codex/limits [GET]")
            if "claude" not in backend.ACTIVE_PROVIDER_IDS:
                expected_routes.difference_update({
                    "/api/chat/jobs/<job_id>/tasks/<task_id>/stop [POST]",
                    "/api/chats/<chat_id>/mcp-status [GET]",
                    "/api/statistics/claude/limits [GET]",
                    "/api/chats/<chat_id>/mcp-servers/<server_name>/toggle [PUT]",
                    "/api/chats/<chat_id>/mcp-servers/<server_name>/reconnect [POST]",
                })
            rules = [rule for router in backend.ROUTERS.values() for rule in router.routes]
            paths = [rule.path.replace("{", "<").replace(":path}", ">").replace("}", ">")
                     .replace("<filename>", "<path:filename>") for rule in rules]
            for rule in rules:
                self.assertEqual("HEAD" in rule.methods, "GET" in rule.methods)
            self.assertCountEqual(
                [
                    f"{path} [{','.join(sorted(rule.methods - {'HEAD', 'OPTIONS'}))}]"
                    for rule, path in zip(rules, paths)
                ] + ["/<path:filename> [GET]"],
                expected_routes,
            )

        verify(self.server.backend)
        home = self.enterContext(tempfile.TemporaryDirectory())
        initial = isolated_env.create_test_backend(self, home=home)
        with closing(connect_db(initial.CONFIG.db_path)) as db, db:
            db.executemany(
                "INSERT OR REPLACE INTO bureau_settings (key, value) VALUES (?, '0')",
                [(f"provider_enabled_{key}",) for key in initial.PROVIDER_REGISTRY.ids()],
            )
        backend = isolated_env.create_test_backend(self, home=home)
        self.assertFalse(backend.ACTIVE_PROVIDER_IDS)
        verify(backend)

    def test_page_and_private_api_cache_headers(self):
        page = self.server.request("/login.html")
        self.assertEqual(page.status, 200)
        self.assertEqual(page.headers["Cache-Control"], "no-cache")

        module_root = Path(__file__).resolve().parent.parent / "static" / "modules"
        modules = sorted(module_root.rglob("*.js"))
        self.assertTrue(modules)
        for path in modules:
            name = path.relative_to(module_root).as_posix()
            with self.subTest(module=name):
                module = self.server.request(f"/modules/{name}")
                self.assertEqual(module.status, 200)
                self.assertEqual(
                    module.headers.get("Content-Type", "").split(";", 1)[0],
                    "text/javascript",
                )

        settings = self.server.request("/api/theme/settings")
        self.assertEqual(settings.status, 200)
        self.assertEqual(settings.headers["Cache-Control"], "private, no-store")

    def test_web_fetch_svg_headers_are_isolated_from_active_content(self):
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h8v8z"/>'
            "</svg>"
        )
        chat_id, digest = self.server.seed_web_fetch_svg(svg)

        response = self.server.request(
            f"/api/chats/{chat_id}/images/web-fetch-{digest}.svg",
        )
        self.assertEqual(response.status, 200)
        self.assertEqual(
            response.headers.get("Content-Type", "").split(";", 1)[0],
            "image/svg+xml",
        )
        self.assertEqual(response.body.decode("utf-8"), svg)
        self.assertEqual(
            response.headers["Content-Security-Policy"],
            "default-src 'none'; sandbox",
        )
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")

    def test_hostname_is_escaped_in_page_response(self):
        with patch("socket.gethostname", return_value="<host&name>"):
            response = self.server.request("/login.html")
        body = response.body.decode("utf-8")
        self.assertEqual(response.status, 200)
        self.assertIn("@&lt;host&amp;name&gt;", body)
        self.assertNotIn("@<host&name>", body)
        self.assertNotIn("{{hostname}}", body)
        self.assertNotIn("{{in_bureau}}", body)

    def test_api_errors_remain_json_with_non_success_status(self):
        response = self.server.request(f"/api/chats/{uuid.uuid4()}")
        payload = json.loads(response.body)
        self.assertEqual(response.status, 404)
        self.assertTrue(response.headers.get("Content-Type", "").startswith(
            "application/json",
        ))
        self.assertIn("error", payload)
        self.assertEqual(payload["code"], "chat.not_found")

    def test_unauthenticated_api_returns_json_error(self):
        response = self.server.request(
            "/api/theme/settings", authenticated=False,
        )
        self.assertEqual(response.status, 401)
        self.assertTrue(response.headers.get("Content-Type", "").startswith(
            "application/json",
        ))
        self.assertIn("error", json.loads(response.body))

    def test_chat_stream_emits_sse_events_over_http(self):
        FakeSdk(self.server.backend).install(self, streaming=True)
        response = self.server.request(
            "/api/chat/stream",
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "X-Bureau-Request": "1",
            },
            body=b"message=ciao&permissions=%5B%5D",
        )
        self.assertEqual(response.status, 200)
        self.assertTrue(response.headers.get("Content-Type", "").startswith(
            "text/event-stream",
        ))
        self.assertEqual(response.headers["Cache-Control"], "no-cache")
        self.assertEqual(response.headers["X-Accel-Buffering"], "no")
        self.assertIn(b'"type": "done"', response.body)

    def test_job_events_require_auth_and_stream_live_frames(self):
        anonymous = self.server.request("/api/chat/events", authenticated=False)
        self.assertEqual(anonymous.status, 401)

        hub = self.server.backend.COMPONENTS["bureau.job_events"]
        with closing(self.server.open_stream("/api/chat/events")) as response:
            self.assertEqual(response.status, 200)
            self.assertTrue(response.headers["Content-Type"].startswith("text/event-stream"))
            self.assertEqual(response.headers["Cache-Control"], "private, no-cache, no-store")
            self.assertEqual(response.headers["X-Accel-Buffering"], "no")
            self.assertEqual(response.headers["Content-Encoding"], "identity")

            def read_event():
                lines = []
                while line := response.readline():
                    if line in {b"\r\n", b"\n"}:
                        if lines:
                            return b"".join(lines)
                    else:
                        lines.append(line)
                self.fail("Lo stream SSE si è chiuso prima del frame")

            snapshot = read_event()
            self.assertIn(b"event: snapshot", snapshot)
            snapshot_cursor = next(
                (line[4:].decode() for line in snapshot.splitlines()
                 if line.startswith(b"id: ")),
            )
            self.assertIn(b'"jobs":', snapshot)
            hub.publish_threadsafe(
                "job", {"job_id": "job-test", "status": "running"},
            )
            update = read_event()
            self.assertIn(b"event: job", update)
            self.assertIn(b'"job_id":"job-test"', update)
            update_cursor = next(
                (line[4:].decode() for line in update.splitlines()
                 if line.startswith(b"id: ")),
            )
            self.assertNotEqual(snapshot_cursor, update_cursor)

        hub.publish_threadsafe(
            "job", {"job_id": "job-test", "status": "done"},
        )
        with closing(self.server.open_stream(
            "/api/chat/events", headers={"Last-Event-ID": update_cursor},
        )) as response:
            replay = read_event()
            self.assertIn(b"event: job", replay)
            self.assertIn(b'"status":"done"', replay)

    def test_async_job_progress_is_published_before_completion(self):
        FakeSdk(self.server.backend, delay=0.3).install(self, streaming=True)
        request_id = str(uuid.uuid4())
        with closing(self.server.open_stream("/api/chat/events")) as stream:
            snapshot = []
            while line := stream.readline():
                snapshot.append(line)
                if line in {b"\r\n", b"\n"}:
                    break
            self.assertIn(b"event: snapshot", b"".join(snapshot))

            response = self.server.request(
                "/api/chat/stream",
                method="POST",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Bureau-Request": "1",
                },
                body=(
                    f"async=true&request_id={request_id}&message=ciao&permissions=%5B%5D"
                ).encode(),
            )
            self.assertEqual(response.status, 202)

            def read_event():
                lines = []
                while line := stream.readline():
                    if line in {b"\r\n", b"\n"}:
                        if lines:
                            return b"".join(lines)
                    else:
                        lines.append(line)
                self.fail("Lo stream SSE si è chiuso prima del completamento")

            observed = []
            terminal = None
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                frame = read_event()
                if b"event: job" not in frame:
                    continue
                data = json.loads(next(
                    (line[6:] for line in frame.splitlines()
                     if line.startswith(b"data: ")),
                ))
                if data.get("job_id") != request_id:
                    continue
                observed.append(data)
                if data["status"] != "running":
                    terminal = data
                    break
            self.assertTrue(any(
                event["status"] == "running"
                and (event["progress"].get("tools") or event["progress"].get("content"))
                for event in observed
            ))
            self.assertIsNotNone(terminal)
            self.assertEqual(terminal["status"], "done")

    def test_job_events_replay_interleaved_jobs_after_disconnect(self):
        hub = self.server.backend.COMPONENTS["bureau.job_events"]

        def read_frame(response):
            lines = []
            while line := response.readline():
                if line in {b"\r\n", b"\n"}:
                    if lines:
                        return b"".join(lines)
                else:
                    lines.append(line)
            self.fail("Lo stream SSE si è chiuso prima del frame")

        with closing(self.server.open_stream("/api/chat/events")) as response:
            read_frame(response)
            hub.publish_threadsafe(
                "job", {"job_id": "job-a", "chat_id": "chat-a", "status": "running"},
            )
            frame = read_frame(response)
            cursor = next(
                line[4:].decode() for line in frame.splitlines() if line.startswith(b"id: ")
            )

        self.server.backend.ASYNC_HOST.run(lambda: asyncio.sleep(0))
        hub.publish_threadsafe(
            "job", {"job_id": "job-b", "chat_id": "chat-b", "status": "running"},
        )
        hub.publish_threadsafe(
            "job", {"job_id": "job-a", "chat_id": "chat-a", "status": "done"},
        )
        self.server.backend.ASYNC_HOST.run(lambda: asyncio.sleep(0))
        with closing(self.server.open_stream(
            "/api/chat/events", headers={"Last-Event-ID": cursor},
        )) as response:
            frames = [read_frame(response), read_frame(response)]
            events = [
                json.loads(next(line[6:] for line in frame.splitlines() if line.startswith(b"data: ")))
                for frame in frames
            ]
            self.assertEqual(
                [(event["job_id"], event["status"]) for event in events],
                [("job-b", "running"), ("job-a", "done")],
            )

    def test_disconnect_closes_direct_stream_before_exhaustion(self):
        started = threading.Event()
        closed = threading.Event()

        async def held_stream(*_args, **_kwargs):
            try:
                yield self.server.backend.sse({"type": "partial"})
                started.set()
                await asyncio.Event().wait()
            finally:
                closed.set()

        body = b"message=ciao&permissions=%5B%5D"
        port = self.server.port
        client = socket.create_connection(("127.0.0.1", port), timeout=5)
        client.settimeout(5)
        try:
            with patch.object(
                self.server.backend, "dispatch_copilot_stream",
                side_effect=held_stream,
            ):
                client.sendall(
                    b"POST /api/chat/stream HTTP/1.1\r\n"
                    + f"Host: localhost:{port}\r\n".encode()
                    + f"Cookie: {self.server._cookie}\r\n".encode()
                    + b"Content-Type: application/x-www-form-urlencoded\r\n"
                    + b"X-Bureau-Request: 1\r\n"
                    + b"Connection: close\r\n"
                    + f"Content-Length: {len(body)}\r\n\r\n".encode()
                    + body
                )
                received = b""
                while b'"type": "partial"' not in received:
                    chunk = client.recv(4096)
                    if not chunk:
                        break
                    received += chunk
                self.assertIn(b"HTTP/1.1 200", received)
                self.assertIn(b'"type": "partial"', received)
                self.assertTrue(started.wait(1))
        finally:
            client.shutdown(socket.SHUT_RDWR)
            client.close()
        self.assertTrue(closed.wait(5))

    def test_accepted_job_remains_queryable_after_http_response(self):
        sdk = FakeSdk(self.server.backend, delay=0.05).install(self, streaming=True)
        job_id = str(uuid.uuid4())
        def submit():
            return self.server.request(
                "/api/chat/stream",
                method="POST",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "X-Bureau-Request": "1",
                },
                body=(
                    f"message=ciao&permissions=%5B%5D&async=true&request_id={job_id}"
                ).encode(),
            )

        response = submit()
        self.assertEqual(response.status, 202)
        payload = json.loads(response.body)
        self.assertEqual(payload["job_id"], job_id)
        duplicate = submit()
        self.assertEqual(duplicate.status, 202)
        self.assertEqual(json.loads(duplicate.body), payload)

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            job_response = self.server.request(f"/api/chat/jobs/{job_id}")
            self.assertEqual(job_response.status, 200)
            job = json.loads(job_response.body)
            if job["status"] != "running":
                break
            time.sleep(0.02)
        self.assertEqual(job["status"], "done")
        self.assertEqual(len(sdk.requests), 1)

    def test_unauthenticated_pages_redirect_to_login(self):
        response = self.server.request("/", authenticated=False)
        self.assertEqual(response.status, 302)
        self.assertEqual(response.headers["Location"], "/login.html")

        login_page = self.server.request("/login.html", authenticated=False)
        self.assertEqual(login_page.status, 200)
        self.assertIn("text/html", login_page.headers.get("Content-Type", ""))

    def test_head_options_and_unsupported_methods_match_the_baseline(self):
        head = self.server.request("/app.js", method="HEAD")
        self.assertEqual(head.status, 200)
        self.assertEqual(head.body, b"")
        self.assertEqual(head.headers["ETag"], self.server.request("/app.js").headers["ETag"])
        self.assertEqual(self.server.request("/api/command").status, 404)
        for method, status in (("OPTIONS", 200), ("TRACE", 405)):
            response = self.server.request("/api/command", method=method)
            self.assertEqual(response.status, status)
            self.assertEqual(set(response.headers["Allow"].split(", ")),
                             {"OPTIONS", "GET", "HEAD", "POST"})

    def test_invalid_command_error_uses_instance_language(self):
        response = self.server.request(
            "/api/command", method="POST",
            headers={
                "Accept-Language": "en-US", "Content-Type": "application/json",
                "X-Bureau-Request": "1",
            },
            body=b"{}",
        )
        self.assertEqual(response.status, 400)
        payload = json.loads(response.body)
        self.assertEqual(payload["error"], "Invalid command")
        self.assertIn("code", payload)

    def test_job_service_errors_are_localized_at_the_http_boundary(self):
        response = self.server.request("/api/chat/jobs/not-a-job")
        self.assertEqual(response.status, 404)
        payload = json.loads(response.body)
        self.assertEqual(payload["error"], "Request not found")
        self.assertIn("code", payload)

    def test_git_mutations_share_a_repository_lock_without_blocking_other_requests(self):
        backend = self.server.backend
        git = backend.GIT_SERVICE
        first, second = str(uuid.uuid4()), str(uuid.uuid4())
        entered, waiting, release = (threading.Event() for _ in range(3))
        order = []

        with closing(connect_db(backend.CONFIG.db_path)) as db, db:
            db.executemany(
                "INSERT INTO chats (id, title, created_at, working_directory, provider) "
                "VALUES (?, 'Prova', '2026-01-01', ?, 'copilot')",
                [(chat_id, self.home.name) for chat_id in (first, second)],
            )

        def select(chat_id):
            selection = self.server.request(f"/api/chats/{chat_id}")
            self.assertEqual(selection.status, 200)
            cookie = SimpleCookie(selection.headers["Set-Cookie"])
            return f"session={cookie['session'].value}"

        def command(cookie, text):
            return self.server.request(
                "/api/command", method="POST", authenticated=False,
                headers={"Content-Type": "application/json", "X-Bureau-Request": "1",
                         "Cookie": cookie},
                body=json.dumps({"command": text}).encode(),
            )

        def execute(data, text, chat_id, db, session_dir):
            order.append((chat_id, "inizio"))
            if chat_id == first:
                entered.set()
                self.assertTrue(release.wait(5))
            order.append((chat_id, "fine"))
            return {"reply": "ok"}, 200

        repository_lock = git.repository_operation_lock

        def lock_for(key):
            lock = repository_lock(key)
            if entered.is_set():
                waiting.set()
            return lock

        with patch.object(backend.chat_history_service(), "messages", return_value=([], 200)):
            cookies = [select(chat_id) for chat_id in (first, second)]
        with patch.object(git, "execute_command", side_effect=execute), \
                patch.object(git, "repository_operation_lock", side_effect=lock_for), \
                ThreadPoolExecutor(max_workers=2) as pool:
            original = pool.submit(command, cookies[0], "/git commit prova")
            try:
                self.assertTrue(entered.wait(5))
                queued = pool.submit(command, cookies[1], "/git pull")
                self.assertTrue(waiting.wait(5))
                self.assertEqual(self.server.request("/api/theme/settings").status, 200)
                self.assertEqual(order, [(first, "inizio")])
            finally:
                release.set()
            self.assertEqual(original.result(5).status, 200)
            self.assertEqual(queued.result(5).status, 200)
        self.assertEqual(order, [(first, "inizio"), (first, "fine"),
                                 (second, "inizio"), (second, "fine")])


class HttpSocketTlsBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        app = isolated_env.create_test_app(
            home=self.home.name, password="http-test-password",
        )
        self.server = HttpTestServer(app, tls_dir=app.state.config.tls_dir)
        self.addCleanup(self.server.close)
        self.server.start("http-test-password")

    def test_tls_login_sets_secure_cookie_and_authenticates_request(self):
        cookie = self.server.session_cookie_header.lower()
        self.assertIn("secure", cookie)
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=lax", cookie)

        response = self.server.request("/api/push/key")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertIn("public_key", json.loads(response.body))

    def test_legacy_cookie_requires_login_and_logout_clears_the_new_cookie(self):
        config = self.server.app.state.config
        secret = config.secret_file.read_text().strip()
        legacy = URLSafeTimedSerializer(
            secret, salt="cookie-session", signer_kwargs={"key_derivation": "hmac", "digest_method": "sha1"},
        ).dumps({"authenticated": True, "_permanent": True})
        response = self.server.request(
            "/api/theme/settings", authenticated=False, headers={"Cookie": f"session={legacy}"},
        )
        self.assertEqual(response.status, 401)
        response = self.server.request("/api/logout", method="POST", headers={"X-Bureau-Request": "1"})
        self.assertEqual(response.status, 200)
        self.assertIn("expires=", response.headers["Set-Cookie"].lower())
        self.assertEqual(config.secret_file.read_text().strip(), secret)

    def test_listener_shutdown_preserves_job_status_without_resending(self):
        backend = self.server.backend
        FakeSdk(backend).install(self, streaming=True)
        entered, closed = threading.Event(), threading.Event()
        job_id = str(uuid.uuid4())

        async def hold(*args, **kwargs):
            entered.set()
            try:
                await asyncio.Event().wait()
                yield backend.sse({"type": "done"})
            finally:
                closed.set()

        def submit(server):
            return server.request(
                "/api/chat/stream", method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded",
                         "X-Bureau-Request": "1"},
                body=f"message=ciao&async=true&request_id={job_id}".encode(),
            )

        with patch.object(backend, "run_copilot_stream_async", side_effect=hold) as send:
            response = submit(self.server)
            self.assertEqual(response.status, 202)
            self.assertTrue(entered.wait(5))
            self.server.close()
            self.assertTrue(closed.is_set())
            send.assert_called_once()
        self.assertFalse(backend.ASYNC_HOST.started)

        app = isolated_env.create_test_app(home=self.home.name)
        restarted = HttpTestServer(app, tls_dir=app.state.config.tls_dir)
        self.addCleanup(restarted.close)
        restarted.start("http-test-password")
        status = restarted.request(f"/api/chat/jobs/{job_id}")
        self.assertEqual(status.status, 200)
        job = json.loads(status.body)
        self.assertEqual(job["status"], "error")
        self.assertEqual(submit(restarted).body, response.body)
        self.assertFalse(restarted.backend.job_runtime_service().task_futures)


if __name__ == "__main__":
    unittest.main()
