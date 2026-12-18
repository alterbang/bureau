import isolated_env
import tempfile
import unittest

from werkzeug.security import generate_password_hash

from bureau.core.security import LoginAttemptLimiter, mutation_request_error


class LoginAttemptLimiterTests(unittest.TestCase):
    def test_limit_expires_and_success_resets_attempts(self):
        now = [100.0]
        limiter = LoginAttemptLimiter(
            max_attempts=2, window_seconds=10, clock=lambda: now[0],
        )
        self.assertIsNone(limiter.retry_after("192.0.2.1"))
        self.assertIsNone(limiter.record_failure("192.0.2.1"))
        self.assertIsNone(limiter.retry_after("192.0.2.1"))
        self.assertIsNone(limiter.record_failure("192.0.2.1"))
        self.assertEqual(limiter.retry_after("192.0.2.1"), 10)
        now[0] += 1
        self.assertIsNone(limiter.retry_after("192.0.2.2"))
        limiter.record_success("192.0.2.1")
        self.assertIsNone(limiter.retry_after("192.0.2.1"))
        now[0] += 11
        self.assertIsNone(limiter.retry_after("192.0.2.2"))


class MutationProtectionTests(unittest.TestCase):
    def test_mutation_protection_requires_header_and_same_origin(self):
        self.assertIsNone(mutation_request_error(
            "GET", "/api/chats", {}, "bureau.local",
        ))
        self.assertIsNone(mutation_request_error(
            "POST", "/api/login", {}, "bureau.local",
        ))
        self.assertIsNone(mutation_request_error(
            "POST", "/api/chat-transfers", {}, "bureau.local",
        ))
        self.assertIsNotNone(mutation_request_error(
            "PUT", "/api/theme/settings", {}, "bureau.local",
        ))
        self.assertIsNotNone(mutation_request_error(
            "PUT", "/api/theme/settings",
            {"X-Bureau-Request": "1", "Origin": "https://evil.local"},
            "bureau.local",
        ))
        self.assertIsNotNone(mutation_request_error(
            "PUT", "/api/theme/settings",
            {"X-Bureau-Request": "1", "Sec-Fetch-Site": "cross-site"},
            "bureau.local",
        ))
        self.assertIsNone(mutation_request_error(
            "PUT", "/api/theme/settings",
            {"X-Bureau-Request": "1", "Origin": "https://bureau.local"},
            "bureau.local",
        ))

    def test_all_mutating_api_routes_are_protected(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        backend = isolated_env.create_test_backend(self, home=home.name)
        client = isolated_env.test_client(backend)
        isolated_env.login(client)
        for path, (_, methods) in backend.HTTP_ROUTES.items():
            if not path.startswith("/api/"):
                continue
            for method in sorted(set(methods) & {"POST", "PUT", "PATCH", "DELETE"}):
                if path == "/api/login" or (
                    method == "POST"
                    and path in {"/api/chat-transfers", "/api/chat-transfers/test"}
                ):
                    continue
                with self.subTest(path=path, method=method):
                    response = client.request(
                        method, path, headers={"X-Bureau-Request": ""},
                    )
                    self.assertEqual(response.status_code, 403)

    def test_login_rate_limit_and_cookie_attributes(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        backend = isolated_env.create_test_backend(self, home=home.name)
        backend.PASSWORD_HASH = generate_password_hash("correct-password")
        backend.LOGIN_ATTEMPT_LIMITER = LoginAttemptLimiter()
        client = isolated_env.test_client(backend, address="203.0.113.71")
        for _ in range(5):
            response = client.post(
                "/api/login", json={"password": "wrong"},
            )
            self.assertEqual(response.status_code, 401)
        blocked = client.post(
            "/api/login", json={"password": "correct-password"},
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.headers["Retry-After"], "300")

        other = isolated_env.test_client(backend, address="203.0.113.72")
        unlocked = other.post(
            "/api/login", json={"password": "correct-password"},
        )
        self.assertEqual(unlocked.status_code, 200)
        cookie = unlocked.headers["Set-Cookie"].lower()
        self.assertIn("secure", cookie)
        self.assertIn("samesite=lax", cookie)


if __name__ == "__main__":
    unittest.main()
