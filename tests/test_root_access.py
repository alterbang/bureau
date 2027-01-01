import isolated_env
import logging
import subprocess
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from bureau.services import root_access
from bureau.services.root_access import RootAccessService, parse_duration

PASSWORD = "system-secret"


class FakeSudo:
    """Imitates the sudo credential cache."""

    def __init__(self, *, shared=True):
        self.cached = False
        self.shared = shared
        self.revokes = True
        self.commands = []

    def __call__(self, command, **options):
        self.commands.append(command)
        assert PASSWORD not in " ".join(command)
        if command[0] == "/bin/sh":
            ok = self.cached and self.shared
        elif command[1] == "-K":
            ok = self.revokes
            self.cached = self.cached and not ok
        elif "-S" in command:
            ignore_cache = "-k" in command
            correct = options["input"] == f"{PASSWORD}\n"
            ok = correct or (self.cached and not ignore_cache)
            if ok and not ignore_cache:
                self.cached = True
        elif "-k" in command:
            ok = False
        else:
            ok = self.cached
        return SimpleNamespace(
            returncode=0 if ok else 1, stdout="",
            stderr="" if ok else "sudo: 1 incorrect password attempt",
        )


class RootAccessServiceTests(unittest.TestCase):
    def make(self, sudo, **options):
        self.now = 1000
        service = RootAccessService(
            logger=logging.getLogger("test.root_access"), available=True,
            run_process=sudo, clock=lambda: self.now, **options,
        )
        self.addCleanup(service.shutdown)
        return service

    def open(self, service, duration="15m", password=PASSWORD):
        return service.open({"duration": duration, "password": password})

    def test_durations(self):
        self.assertEqual(parse_duration("15m"), 900)
        self.assertEqual(parse_duration("2h"), 7200)
        self.assertEqual(parse_duration("30d"), 30 * 86400)
        for value in ("31d", "0m", "5", "5g", "-1h", "1h\n", "٣h", "", None, 5):
            self.assertIsNone(parse_duration(value), value)

    def test_open_status_and_revoke(self):
        sudo = FakeSudo()
        service = self.make(sudo)
        self.assertEqual(self.open(service, "2h"), (
            {"available": True, "confirmation": "password", "remaining_seconds": 7200}, 200,
        ))
        self.now += 60
        self.assertEqual(service.status()[0]["remaining_seconds"], 7140)
        self.assertEqual(service.close()[0]["remaining_seconds"], 0)
        self.assertFalse(sudo.cached)

    def test_wrong_password_neither_opens_nor_extends_the_window(self):
        service = self.make(FakeSudo())
        self.assertEqual(self.open(service, password="bad")[1], 403)
        self.assertIsNone(service.deadline)
        self.open(service)
        self.assertEqual(self.open(service, "30d", "bad")[1], 403)
        self.assertEqual(service.status()[0]["remaining_seconds"], 900)

    def test_invalid_input_never_reaches_sudo(self):
        sudo = FakeSudo()
        service = self.make(sudo)
        self.assertEqual(service.open(None)[1], 400)
        self.assertEqual(self.open(service, "1y")[1], 400)
        for password in ("", None, "a\nb", "a\0b", "x" * 1025):
            self.assertEqual(self.open(service, password=password)[1], 403)
        self.assertEqual(sudo.commands, [])

    def test_cache_not_shared_with_agents_is_revoked(self):
        sudo = FakeSudo(shared=False)
        result, status = self.open(self.make(sudo))
        self.assertEqual(status, 409)
        self.assertEqual(result["error"]["$bureau_message"], "api.rootAccess.notShared")
        self.assertFalse(sudo.cached)

    def test_failed_revocation_is_reported(self):
        sudo = FakeSudo()
        service = self.make(sudo)
        self.open(service)
        sudo.revokes = False
        self.assertEqual(service.close()[1], 503)

    def keep(self, sudo, waits):
        """Run the renewal loop on this thread, with a scripted clock."""
        service = self.make(sudo, thread_factory=lambda **_options: SimpleNamespace(
            start=lambda: None,
        ))
        self.open(service, "10m")

        class Stop(threading.Event):
            def wait(event, timeout):
                waits.append(timeout)
                self.now += timeout
                return event.is_set()

        service.stop = Stop()
        service._keep(service.stop, service.deadline)
        return service

    def test_renews_until_the_deadline_then_revokes(self):
        sudo, waits = FakeSudo(), []
        service = self.keep(sudo, waits)
        self.assertEqual(waits, [240, 240, 120])
        self.assertEqual(sudo.commands.count(("/usr/bin/sudo", "-n", "-v")), 2)
        self.assertEqual(sudo.commands[-1], ("/usr/bin/sudo", "-K"))
        self.assertIsNone(service.deadline)
        self.assertFalse(sudo.cached)

    def test_window_closes_when_sudo_no_longer_renews(self):
        class Expired(FakeSudo):
            def __call__(self, command, **options):
                if command[1:] == ("-n", "-v"):
                    self.cached = False
                return super().__call__(command, **options)

        waits = []
        self.assertIsNone(self.keep(Expired(), waits).deadline)
        self.assertEqual(waits, [240])

    def test_sudo_errors_are_reported_without_the_password(self):
        def timeout(command, **_options):
            raise subprocess.TimeoutExpired(command, 30)

        service = self.make(timeout)
        with self.assertLogs("test.root_access", logging.ERROR) as logs:
            self.assertEqual(self.open(service)[1], 503)
            self.assertEqual(service.status(check_passwordless=True)[1], 503)
        self.assertNotIn(PASSWORD, "\n".join(logs.output))

    def test_supported_on_linux_and_macos_for_regular_users(self):
        with patch.object(root_access.os, "access", return_value=True), \
                patch.object(root_access.os, "geteuid", return_value=1000, create=True):
            for platform in ("linux", "darwin"):
                self.assertTrue(RootAccessService.supported(platform), platform)
            self.assertFalse(RootAccessService.supported("win32"))
            with patch.object(root_access.os, "geteuid", return_value=0, create=True):
                self.assertFalse(RootAccessService.supported("darwin"))
            with patch.object(root_access.os, "access", return_value=False):
                self.assertFalse(RootAccessService.supported("darwin"))

    def test_clock_counts_suspension_on_each_platform(self):
        for platform, expected in (("linux", "boottime"), ("darwin", "monotonic")):
            clocks = SimpleNamespace(
                CLOCK_MONOTONIC="monotonic", clock_gettime=lambda clock: clock,
            )
            if platform == "linux":  # Missing from Python on macOS.
                clocks.CLOCK_BOOTTIME = "boottime"
            with patch.object(root_access, "time", clocks), \
                    patch.object(root_access.sys, "platform", platform):
                self.assertEqual(root_access.boot_clock(), expected)


class RootAccessRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.service = RootAccessService(
            logger=self.backend.LOGGER, available=True, run_process=FakeSudo(),
            clock=lambda: 0,
        )
        replaced = patch.dict(
            self.backend.COMPONENTS, {"bureau.root_access": self.service},
        )
        replaced.start()
        self.addCleanup(replaced.stop)
        self.addCleanup(self.service.shutdown)
        self.client = isolated_env.test_client(self.backend)

    def test_requires_login(self):
        for method in ("get", "post", "delete"):
            self.assertEqual(getattr(self.client, method)("/api/root-access").status_code, 401)

    def test_open_check_and_revoke(self):
        isolated_env.login(self.client)
        wrong = self.client.post("/api/root-access", json={"duration": "1h", "password": "bad"})
        self.assertEqual(wrong.status_code, 403)
        self.assertIsInstance(wrong.json()["error"], str)
        opened = self.client.post(
            "/api/root-access", json={"duration": "1h", "password": PASSWORD},
        )
        self.assertEqual(opened.json()["remaining_seconds"], 3600)
        self.assertIn("no-store", opened.headers["Cache-Control"])
        self.assertIs(self.client.get("/api/root-access?check=1").json()["passwordless"], False)
        self.assertEqual(self.client.delete("/api/root-access").json()["remaining_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
