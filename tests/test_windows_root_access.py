import isolated_env
import json
import logging
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from bureau.services import root_helper
from bureau.services.windows_root_access import (
    ElevationCancelled, WindowsRootAccessService,
)

SCRIPT = root_helper.__file__


class WindowsRootAccessTests(unittest.TestCase):
    """The real helper and protocol, started without elevation."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.config = self.root / "Bureau"
        self.config.mkdir()
        self.helpers = []
        self.environment = {**os.environ, "LOCALAPPDATA": str(self.root)}
        self.service = self.make()
        self.addCleanup(self.stop_helpers)

    def make(self, **options):
        return WindowsRootAccessService(**{
            "logger": logging.getLogger("test.windows_root"),
            "config_dir": self.config, "elevate": self.elevate,
            "asks_confirmation": lambda: True, "python": sys.executable, **options,
        })

    def elevate(self, command):
        self.helpers.append(subprocess.Popen(command))

    def stop_helpers(self):
        self.command("stop")
        for helper in self.helpers:
            try:
                helper.wait(5)
            except subprocess.TimeoutExpired:
                helper.kill()
                helper.wait()

    def command(self, *arguments, **options):
        return subprocess.run(
            [sys.executable, "-I", SCRIPT, *arguments], capture_output=True,
            timeout=20, env=self.environment, **options,
        )

    def python(self, code, *arguments, **options):
        return self.command("run", sys.executable, "-c", code, *arguments, **options)

    def error(self, result):
        return result[0]["error"]["$bureau_message"], result[1]

    def test_session_window_runs_commands_and_survives_a_bureau_restart(self):
        self.assertEqual(self.service.status()[0]["remaining_seconds"], 0)
        self.assertEqual(self.service.open({"duration": "session"}), ({
            "available": True, "confirmation": "uac", "remaining_seconds": None,
        }, 200))
        self.assertFalse(self.service.pending_file.exists())
        result = self.python(
            "import os,sys; print(os.getcwd()); print(sys.argv[1:]);"
            "print('bad', file=sys.stderr); sys.exit(7)",
            "a b", 'quo"te', "", "è", cwd=self.root,
        )
        self.assertEqual(result.returncode, 7)
        output = result.stdout.decode(errors="replace").splitlines()
        self.assertEqual(Path(output[0]), self.root)
        self.assertIn("'a b', 'quo\"te', ''", output[1])
        self.assertEqual(result.stderr.strip(), b"bad")

        self.service.shutdown()
        restarted = self.make()
        self.assertIsNone(restarted.status()[0]["remaining_seconds"])
        self.assertEqual(restarted.close()[0]["remaining_seconds"], 0)
        self.helpers[0].wait(5)
        self.assertFalse(self.service.state_file.exists())
        refused = self.python("print('never')")
        self.assertEqual((refused.returncode, refused.stdout), (1, b""))
        self.assertIn(b"/root", refused.stderr)

    def test_large_output_is_complete(self):
        self.service.open({"duration": "1h"})
        result = self.python("import sys; sys.stdout.write('x' * 3000000)")
        self.assertEqual(
            (result.returncode, len(result.stdout)), (0, 3000000), result.stderr,
        )

    def test_exit_status_is_delivered_before_connection_closes(self):
        helper = root_helper.Helper("ab" * 32, None)
        server, client = socket.socketpair()
        client.settimeout(5)
        thread = threading.Thread(target=helper._run, args=(server, {
            "argv": [sys.executable, "-c", "print('done')"],
            "cwd": str(self.root), "env": self.environment,
        }), daemon=True)
        thread.start()
        try:
            output = b""
            while True:
                kind, data = root_helper.receive_frame(client)
                if kind == root_helper.MESSAGE:
                    self.assertEqual(json.loads(data), {"exit": 0})
                    break
                self.assertEqual(kind, root_helper.OUTPUT)
                output += data
            self.assertEqual(output.splitlines(), [b"done"])
            self.assertEqual(client.recv(1), b"")
        finally:
            client.close()
            thread.join(5)
            server.close()
            helper.listener.close()
        self.assertFalse(thread.is_alive())

    def test_new_window_replaces_the_previous_helper(self):
        self.service.open({"duration": "session"})
        opened = self.service.open({"duration": "15m"})[0]
        self.assertAlmostEqual(opened["remaining_seconds"], 900, delta=5)
        self.helpers[0].wait(5)
        self.assertIsNone(self.helpers[1].poll())

    def test_refused_confirmation_keeps_the_current_window(self):
        def cancel(_command):
            raise ElevationCancelled

        self.service.open({"duration": "15m"})
        self.assertEqual(
            self.error(self.make(elevate=cancel).open({"duration": "session"})),
            ("api.rootAccess.uacCancelled", 403),
        )
        self.assertGreater(self.service.status()[0]["remaining_seconds"], 890)
        self.assertFalse(self.service.pending_file.exists())

    def test_rejected_before_asking_for_elevation(self):
        for duration in ("31d", "", None, 5):
            self.assertEqual(self.service.open({"duration": duration})[1], 400)
        self.assertEqual(self.service.open(None)[1], 400)
        silent = self.make(asks_confirmation=lambda: False)
        self.assertEqual(
            self.error(silent.open({"duration": "1h"})), ("api.rootAccess.uacDisabled", 409),
        )
        with self.service.lock:
            self.assertEqual(self.service.open({"duration": "1h"})[1], 409)
        self.assertEqual(self.helpers, [])

    def test_window_expires_but_a_started_command_finishes(self):
        key = "ab" * 32
        helper = root_helper.Helper(key, 1)
        thread = threading.Thread(target=helper.serve)
        thread.start()
        state = {"key": key, "port": helper.port}
        self.service.state_file.write_text(json.dumps(state), encoding="utf-8")
        result = self.python("import time; time.sleep(2); print('done')")
        thread.join(5)
        self.assertEqual(result.stdout.strip(), b"done")
        self.assertEqual(self.service.status()[0]["remaining_seconds"], 0)

    def test_wrong_key_is_refused(self):
        self.service.open({"duration": "session"})
        state = root_helper.load_state(self.service.state_file)
        with self.assertRaises(root_helper.AuthenticationError):
            root_helper.call({**state, "key": "00" * 32}, {"op": "status"})
        # An unauthenticated connection does not block the others.
        with socket.create_connection((root_helper.HOST, state["port"])):
            self.assertEqual(self.service.status()[1], 200)

    def test_stopping_the_client_stops_its_command(self):
        self.service.open({"duration": "session"})
        self.check_command_ends(lambda client: client.kill())

    def test_stop_script_ends_running_commands(self):
        self.service.open({"duration": "session"})
        self.check_command_ends(lambda _client: self.command("stop"))
        self.helpers[0].wait(5)

    def check_command_ends(self, stop):
        beat = self.root / "beat"
        client = subprocess.Popen([
            sys.executable, "-I", SCRIPT, "run", sys.executable, "-c",
            "import sys,time,pathlib\n"
            "while True: pathlib.Path(sys.argv[1]).write_text(str(time.time())); time.sleep(.05)",
            str(beat),
        ], env=self.environment, stderr=subprocess.DEVNULL)
        self.addCleanup(client.wait)
        self.addCleanup(client.kill)
        deadline = time.monotonic() + 10
        while not beat.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue(beat.exists())
        stop(client)
        time.sleep(1)
        last = beat.read_text()
        time.sleep(0.3)
        self.assertEqual(beat.read_text(), last)

    def test_missing_program_and_usage(self):
        self.assertEqual(self.command("run", "no-such-program").returncode, 127)
        self.assertEqual(self.command("run").returncode, 2)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_shim_returns_output_and_exit_code(self):
        self.service.open({"duration": "session"})
        shim = Path(SCRIPT).parents[2] / "deploy" / "windows" / "bin" / "bureau-root.cmd"
        result = subprocess.run(
            [str(shim), "cmd", "/c", "exit 5"], env=self.environment, timeout=20,
        )
        self.assertEqual(result.returncode, 5)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_uac_policy_is_readable(self):
        from bureau.services.windows_root_access import uac_asks_confirmation

        self.assertIsInstance(uac_asks_confirmation(), bool)


if __name__ == "__main__":
    unittest.main()
