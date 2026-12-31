import isolated_env
import os
import plistlib
import subprocess
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock
from unittest.mock import patch

from bureau.services.service_control import ServiceControlService
from service_updates import (
    apply_repository_update, inspect_update_repository, run_update_command,
)


class ServiceRestartTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.install_service()
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)
        with self.backend.DATABASE_SCOPE.open():
            db = self.backend.get_db()
            db.execute("DELETE FROM chat_jobs")
            db.commit()

    def install_service(self, **overrides):
        dependencies = {
            "directory": self.backend.SERVICE_DIRECTORY,
            "python_executable": self.backend.sys.executable,
            "logger": self.backend.LOGGER,
            "activity_error": self.backend.service_activity_error,
            "instance_id": self.backend.SERVICE_INSTANCE_ID,
            "revision": self.backend.SERVICE_REVISION,
            "platform_name": "systemd",
            "environment": os.environ,
            "process_exists": self.backend.process_exists,
            "stop_process": self.backend.stop_sdk_and_exit,
            "inspect_repository": inspect_update_repository,
            "apply_update": apply_repository_update,
            "run_command": run_update_command,
            "run_process": lambda *_args, **_kwargs: self.properties(),
            "thread_factory": threading.Thread,
            "timer_factory": threading.Timer,
            "current_pid": os.getpid(),
        }
        dependencies.update(overrides)
        self.service = ServiceControlService(**dependencies)
        self.backend.COMPONENTS["bureau.service_control"] = self.service
        return self.service

    def properties(self, pid=None, policy="on-failure"):
        return subprocess.CompletedProcess([], 0,
            f"MainPID={os.getpid() if pid is None else pid}\nRestart={policy}\n", "")

    def test_restart_requires_login(self):
        anonymous = isolated_env.test_client(self.backend)
        self.assertEqual(anonymous.get("/api/service").status_code, 401)
        self.assertEqual(anonymous.post("/api/service/restart").status_code, 401)

    def test_supervised_restart_is_delayed_and_reports_instance(self):
        before = self.client.get("/api/service").json()
        run = Mock(return_value=self.properties())
        timer = Mock()
        self.install_service(run_process=run, timer_factory=timer)
        result = self.client.post("/api/service/restart")
        self.assertEqual(result.status_code, 202)
        self.assertEqual(result.json()["instance_id"], before["instance_id"])
        timer.assert_called_once_with(1.5, self.backend.stop_sdk_and_exit, args=(1,))
        timer.return_value.start.assert_called_once()
        self.assertEqual(run.call_args.args[0], [
            "/usr/bin/systemctl", "show", "bureau.service",
            "--property=MainPID,Restart",
        ])
        self.assertTrue(self.client.get("/api/service").json()["restarting"])
        self.assertEqual(self.client.post("/api/service/restart").status_code, 409)
        self.assertEqual(self.client.post(
            "/api/chat/stream", data={"message": "ciao"}
        ).status_code, 503)
        with self.backend.DATABASE_SCOPE.open():
            result = self.backend.start_chat_job({}, str(uuid.uuid4()), lambda: [])
            self.assertEqual(result[1], 503)

    def test_manual_process_or_wrong_restart_policy_does_not_exit(self):
        for properties in (self.properties(pid=0), self.properties(policy="no")):
            timer = Mock()
            self.install_service(
                run_process=Mock(return_value=properties), timer_factory=timer
            )
            result = self.client.post("/api/service/restart")
            self.assertEqual(result.status_code, 503)
            self.assertIn("error", result.json())
            timer.assert_not_called()
            self.assertFalse(self.service.restarting)

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX only")
    def test_launchd_restart_requires_this_process_and_keep_alive(self):
        label = ServiceControlService.LAUNCHD_LABEL
        with tempfile.TemporaryDirectory() as home:
            agent = Path(home) / "Library/LaunchAgents" / f"{label}.plist"
            agent.parent.mkdir(parents=True)
            pid = os.getpid()
            for keep_alive, output, returncode, status in (
                ({"SuccessfulExit": False}, f"x = {{\n\tpid = {pid}\n}}\n", 0, 202),
                (False, f"x = {{\n\tpid = {pid}\n}}\n", 0, 503),
                (True, f"x = {{\n\tpid = 0\n\tc = {{\n\t\tpid = {pid}\n\t}}\n}}\n", 0, 503),
                (True, "", 113, 503),
            ):
                with self.subTest(keep_alive=keep_alive, output=output):
                    agent.write_bytes(plistlib.dumps({"KeepAlive": keep_alive}))
                    run = Mock(return_value=subprocess.CompletedProcess([], returncode, output, ""))
                    timer = Mock()
                    self.install_service(
                        platform_name="launchd", environment={"HOME": home},
                        run_process=run, timer_factory=timer,
                    )
                    self.assertEqual(
                        self.client.post("/api/service/restart").status_code, status,
                    )
                    self.assertEqual(timer.called, status == 202)
                    self.assertEqual(run.call_args.args[0], [
                        "/bin/launchctl", "print", f"gui/{os.getuid()}/{label}",
                    ])
            agent.unlink()
            run.return_value = subprocess.CompletedProcess([], 0, f"\tpid = {pid}\n", "")
            self.assertEqual(self.client.post("/api/service/restart").status_code, 503)

    def test_restart_requests_graceful_listener_shutdown(self):
        with patch.object(self.backend.app.state, "request_shutdown", create=True) as shutdown:
            self.backend.stop_sdk_and_exit(1)
        shutdown.assert_called_once_with(1)

    def test_running_job_blocks_restart_for_all_runners(self):
        for runner, generation in (
            ("sdk", self.backend.sdk_manager.generation),
            ("claude", self.backend.claude_manager.generation),
            ("codex", self.backend.codex_manager.generation),
            ("studio", None),
        ):
            with self.subTest(runner=runner):
                with self.backend.DATABASE_SCOPE.open():
                    db = self.backend.get_db()
                    db.execute("DELETE FROM chat_jobs")
                    db.execute(
                        "INSERT INTO chat_jobs "
                        "(id, chat_id, status, owner_pid, runner, runtime_generation) "
                        "VALUES (?, ?, 'running', ?, ?, ?)",
                        (str(uuid.uuid4()), str(uuid.uuid4()), os.getpid(), runner, generation),
                    )
                    db.commit()
                timer = Mock()
                self.install_service(timer_factory=timer)
                result = self.client.post("/api/service/restart")
                self.assertEqual(result.status_code, 409)
                self.assertEqual(
                    result.json()["error"],
                    "Wait for Bureau jobs to finish before continuing",
                )
                timer.assert_not_called()

    def test_native_cli_session_does_not_block_restart(self):
        folder = self.backend.SESSION_STATE_DIR / str(uuid.uuid4())
        folder.mkdir(parents=True)
        marker = folder / f"inuse.{os.getpid()}.lock"
        marker.touch()
        self.addCleanup(marker.unlink, missing_ok=True)
        self.assertTrue(self.backend.session_is_running(folder))
        timer = Mock()
        self.install_service(timer_factory=timer)
        result = self.client.post("/api/service/restart")
        self.assertEqual(result.status_code, 202)
        timer.assert_called_once_with(1.5, self.backend.stop_sdk_and_exit, args=(1,))
        timer.return_value.start.assert_called_once()
        self.assertTrue(marker.exists())

    def test_systemctl_and_timer_failures_are_explicit(self):
        self.install_service(run_process=Mock(side_effect=OSError("failure")))
        self.assertEqual(self.client.post("/api/service/restart").status_code, 503)
        timer = Mock()
        timer.return_value.start.side_effect = RuntimeError("failure")
        self.install_service(timer_factory=timer)
        self.assertEqual(self.client.post("/api/service/restart").status_code, 500)
        self.assertFalse(self.service.restarting)

    def post_restart_on_windows(self, supervisor, ancestors, alive=True):
        """Simula il lanciatore Windows: PID nell'ambiente, antenati e stato del processo."""
        environment = {} if supervisor is None else {
            "BUREAU_SUPERVISOR_PID": str(supervisor)
        }
        timer = Mock()
        self.install_service(
            platform_name="windows",
            environment=environment,
            process_ancestors=lambda: ancestors,
            process_exists=lambda _pid: alive,
            timer_factory=timer,
        )
        result = self.client.post("/api/service/restart")
        return result, timer

    def test_windows_restart_requires_live_launcher_among_ancestors(self):
        result, timer = self.post_restart_on_windows(4321, [os.getpid(), 4321])
        self.assertEqual(result.status_code, 202)
        timer.assert_called_once_with(1.5, self.backend.stop_sdk_and_exit, args=(1,))
        for supervisor, ancestors, alive in (
            (None, [os.getpid(), 4321], True),           # variabile assente
            (4321, [os.getpid(), 999], True),            # non è un antenato
            (4321, [os.getpid(), 4321], False),          # lanciatore non più attivo
        ):
            result, timer = self.post_restart_on_windows(supervisor, ancestors, alive)
            self.assertEqual(result.status_code, 503, (supervisor, ancestors, alive))
            timer.assert_not_called()
            self.assertFalse(self.service.restarting)

    def test_windows_restart_rejects_invalid_launcher_pid(self):
        for value in ("", "abc", "12 34"):
            timer = Mock()
            self.install_service(
                platform_name="windows",
                environment={"BUREAU_SUPERVISOR_PID": value},
                timer_factory=timer,
            )
            result = self.client.post("/api/service/restart")
            self.assertEqual(result.status_code, 503)
            timer.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "usa le API di Windows")
    def test_process_ancestors_contains_current_and_parent_process(self):
        chain = self.service.process_ancestors()
        self.assertEqual(chain[0], os.getpid())
        self.assertIn(os.getppid(), chain)


if __name__ == "__main__":
    unittest.main()
