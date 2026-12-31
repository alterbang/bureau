import isolated_env
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "deploy/macos"
LABEL = "io.github.alterbang.bureau"
# Prefer the Bash 3.2 that macOS users run.
BASH = "/bin/bash" if sys.platform == "darwin" else shutil.which("bash")

LAUNCHCTL = r"""
echo "$*" >> "$TEST_LAUNCHCTL_LOG"
domain="gui/$(id -u)"
target="$domain/io.github.alterbang.bureau"
case "$*" in
    "print $domain") exit "${TEST_NO_GUI:-0}";;
    "print-disabled $domain") echo '"io.github.alterbang.bureau" => enabled';;
    "print $target")
        [ -z "${TEST_PRINT_EXIT:-}" ] || exit "$TEST_PRINT_EXIT"
        [ -f "$TEST_LOADED" ] || exit 113
        printf '%s = {\n\tstate = x\n' "$target"
        [ -n "${TEST_NO_PID:-}" ] || printf '\tpid = %s\n' "$(cat "$TEST_LOADED")"
        printf '\tresource coalition = {\n\t\tpid = 1\n\t}\n}\n';;
    "enable $target") ;;
    "bootstrap $domain $HOME/Library/LaunchAgents/io.github.alterbang.bureau.plist") printf "%s" "$TEST_PID" > "$TEST_LOADED";;
    "bootout $target")
        if [ -n "${TEST_BOOTOUT_EXIT:-}" ]; then
            [ -z "${TEST_RESTARTED_PID:-}" ] || printf '%s' "$TEST_RESTARTED_PID" > "$TEST_LOADED"
            exit "$TEST_BOOTOUT_EXIT"
        fi
        rm -f -- "$TEST_LOADED";;
    *) echo "Unexpected launchctl: $*" >&2; exit 88;;
esac
"""


@unittest.skipUnless(
    os.name == "posix" and os.geteuid() != 0 and BASH,
    "POSIX non-root environment with bash required.",
)
class InstallMacosTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.repo = self.base / "bureau & spaces"
        for directory in ("deploy/macos", "utilities", "requirements", ".venv/bin"):
            (self.repo / directory).mkdir(parents=True)
        for name in (
            "app.py", "constraints.txt", "requirements/base.txt",
            "requirements/copilot.txt", "requirements/claude.txt",
        ):
            (self.repo / name).touch()
        for script in SCRIPTS.glob("*.sh"):
            shutil.copy2(script, self.repo / "deploy/macos" / script.name)

        self.home = self.base / "home"
        (self.home / ".bureau").mkdir(parents=True)
        (self.home / ".bureau/bureau_auth").write_text("existing-hash\n")
        self.port_file = self.home / ".bureau/bureau_tls_port"
        self.plist = self.home / f"Library/LaunchAgents/{LABEL}.plist"
        self.loaded = self.base / "loaded"
        self.python_log = self.base / "python.log"
        self.launchctl_log = self.base / "launchctl.log"

        self.bin = self.base / "bin"
        self.bin.mkdir()
        for tool in (
            "awk", "bash", "cat", "chmod", "cp", "dirname", "grep", "id",
            "mkdir", "mktemp", "mv", "rm", "sed", "sleep",
        ):
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.write_command("uname", "echo Darwin\n")
        self.write_command("git", 'echo "Unexpected Git call: $*" >&2; exit 88\n')
        self.write_command("curl", 'echo "Unexpected curl call: $*" >&2; exit 88\n')
        self.write_command("xcode-select", 'echo "$*" >> "$TEST_XCODE_LOG"\n')
        self.write_command("python3", f'exec "{sys.executable}" "$@"\n')
        self.write_command(
            "plutil",
            'test "$1 $3 $4 $5" = "-extract raw -o -" || exit 88\n'
            f'exec "{sys.executable}" -c \'import plistlib, sys; '
            'print(plistlib.load(open(sys.argv[2], "rb"))[sys.argv[1]])\' "$2" "$6"\n',
        )
        self.write_command(
            "netstat",
            'test "$*" = "-an -p tcp" || exit 88\n'
            'echo "tcp4 0 0 127.0.0.1.17891 *.* LISTEN"\n'
            'echo "tcp4 0 0 127.0.0.1.7891 127.0.0.1.5000 TIME_WAIT"\n'
            '[ -z "${TEST_BUSY_PORT:-}" ] || echo "tcp46 0 0 *.$TEST_BUSY_PORT *.* LISTEN"\n',
        )
        self.write_command("launchctl", LAUNCHCTL)
        self.write_command(
            "python",
            f'if [ "$1" = - ]; then exec "{sys.executable}" "$@"; fi\n'
            'if [ "$1" = -c ]; then exit 0; fi\n'
            'if [ "$2" = --detect-sdk-clis ]; then printf "%s" "${TEST_DETECTED_SDKS:-}"; exit 0; fi\n'
            'echo "$*" >> "$TEST_PYTHON_LOG"\n'
            'case "$1" in */update_release.py) exit 2;; esac\n'
            'if [ "$2" = pip ]; then exit "${TEST_PIP_EXIT:-0}"; fi\n',
            self.repo / ".venv/bin/python",
        )
        self.env = {
            "HOME": str(self.home),
            "PATH": str(self.bin),
            "PYTHON_BIN": str(self.bin / "python3"),
            "TEST_LOADED": str(self.loaded),
            "TEST_PID": "999999999",
            "TEST_LAUNCHCTL_LOG": str(self.launchctl_log),
            "TEST_PYTHON_LOG": str(self.python_log),
            "TEST_XCODE_LOG": str(self.base / "xcode.log"),
        }

    def write_command(self, name, body, path=None):
        path = path or self.bin / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(0o755)

    def run_script(self, name, *args, answers="\n", script=None, success=True):
        result = subprocess.run(
            [BASH, str(script or self.repo / f"deploy/macos/{name}.sh"), *args],
            cwd=self.base, env=self.env, input=answers,
            text=True, capture_output=True, timeout=30,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def changes(self):
        """Return the launchctl calls that are not queries."""
        if not self.launchctl_log.exists():
            return []
        return [
            line.split()[0] for line in self.launchctl_log.read_text().splitlines()
            if not line.startswith("print")
        ]

    def test_installs_registers_and_starts_the_agent(self):
        self.env["CLAUDE_BIN"] = "/opt/a & b/claude"
        result = self.run_script("install")
        self.assertIn("Bureau installation complete.", result.stdout)
        self.assertIn("https://localhost:7891", result.stdout)
        self.assertEqual(self.changes(), ["enable", "bootstrap"])
        self.assertIn("wait_for_service.py", self.python_log.read_text())
        self.assertFalse(self.port_file.exists())
        self.assertEqual((self.home / ".bureau/bureau_auth").read_text(), "existing-hash\n")
        job = plistlib.loads(self.plist.read_bytes())
        self.assertEqual(job["Label"], LABEL)
        self.assertEqual(job["ProgramArguments"], [
            str(self.repo / ".venv/bin/python"), str(self.repo / "app.py"),
        ])
        self.assertEqual(job["WorkingDirectory"], str(self.repo))
        self.assertEqual(job["KeepAlive"], {"SuccessfulExit": False})
        self.assertTrue(job["RunAtLoad"])
        self.assertEqual(job["EnvironmentVariables"], {
            "PATH": str(self.bin), "PYTHONUNBUFFERED": "1",
            "CLAUDE_BIN": "/opt/a & b/claude",
        })
        self.assertEqual(self.plist.stat().st_mode & 0o777, 0o644)
        self.assertEqual([path.name for path in self.plist.parent.iterdir()], [self.plist.name])

    def test_sdk_selection(self):
        for detected, args, expected in (
            ("", (), set()),
            ("claude\n", (), {"claude"}),
            ("claude\n", ("--providers", "copilot"), {"copilot", "claude"}),
            ("claude\n", ("--providers", "none"), set()),
            ("", ("--providers", "all"), {"copilot", "claude"}),
        ):
            with self.subTest(detected=detected, args=args):
                self.env["TEST_DETECTED_SDKS"] = detected
                self.loaded.unlink(missing_ok=True)
                self.python_log.unlink(missing_ok=True)
                self.run_script("install", *args)
                log = self.python_log.read_text()
                for sdk in ("copilot", "claude"):
                    self.assertEqual(log.count(f"requirements/{sdk}.txt"), int(sdk in expected))
        self.loaded.unlink()
        self.assertIn("Unsupported provider SDK", self.run_script(
            "install", "--providers", "unknown", success=False).stderr)

    def test_pip_failure_does_not_register(self):
        self.env["TEST_PIP_EXIT"] = "1"
        result = self.run_script("install", success=False)
        self.assertIn("Dependency installation failed.", result.stderr)
        self.assertFalse(self.plist.exists())
        self.assertEqual(self.changes(), [])

    def test_custom_port_and_lifecycle(self):
        self.run_script("install", "--port", "8443")
        self.assertEqual(self.port_file.read_text(), "8443\n")
        status = self.run_script("status").stdout
        self.assertIn("Service: running", status)
        self.assertIn("Startup: at sign-in", status)
        self.assertIn("https://localhost:8443", status)
        self.run_script("stop")
        self.assertFalse(self.loaded.exists())
        self.assertTrue(self.plist.exists())
        self.assertIn("Service: stopped", self.run_script("status").stdout)
        self.run_script("stop")
        self.run_script("update")
        self.assertFalse(self.loaded.exists())
        self.assertIn("HTTPS port (Enter for 8443)", self.run_script("install").stdout)
        self.assertTrue(self.loaded.exists())
        self.assertEqual(self.port_file.read_text(), "8443\n")

    def test_running_service_is_left_unchanged(self):
        self.run_script("install")
        self.launchctl_log.unlink()
        before = self.plist.read_bytes()
        self.assertIn("already running", self.run_script("install").stdout)
        self.assertIn("Stop Bureau before changing", self.run_script(
            "install", "--port", "8445", success=False).stderr)
        self.assertIn("Use Settings", self.run_script("update", success=False).stderr)
        self.assertEqual(self.changes(), [])
        self.assertEqual(self.plist.read_bytes(), before)

    def test_busy_port_blocks_installation(self):
        self.env["TEST_BUSY_PORT"] = "7891"
        result = self.run_script("install", success=False)
        self.assertIn("Port 7891 is already in use", result.stderr)
        self.assertFalse(self.plist.exists())
        self.assertFalse(self.python_log.exists())

    def test_agent_of_another_checkout_is_never_modified(self):
        self.plist.parent.mkdir(parents=True)
        self.plist.write_bytes(plistlib.dumps({"WorkingDirectory": f"{self.repo}-other"}))
        self.loaded.write_text("999999999")
        before = self.plist.read_bytes()
        for action in ("install", "start", "stop", "update", "uninstall", "status"):
            with self.subTest(action=action):
                self.assertIn("another checkout", self.run_script(action, success=False).stderr)
        self.assertEqual(self.changes(), [])
        self.assertEqual(self.plist.read_bytes(), before)

    def test_refused_or_unknown_launchd_state_is_an_error(self):
        self.run_script("install")
        self.env["TEST_BOOTOUT_EXIT"] = "1"
        self.env["TEST_RESTARTED_PID"] = "999999998"
        result = self.run_script("stop", success=False)
        self.assertIn("did not unload", result.stderr)
        self.assertNotIn("Bureau is stopped", result.stdout)
        self.env["TEST_PRINT_EXIT"] = "5"
        self.assertIn("launchctl exit code 5", self.run_script("stop", success=False).stderr)

    def test_stop_ends_the_process_when_bootout_reports_an_error(self):
        # The job disappears when its process receives SIGTERM.
        process = subprocess.Popen(
            [BASH, "-c", 'trap \'rm -f -- "$1"; exit 0\' TERM; echo ready; while :; do sleep 0.1; done',
             "service", str(self.loaded)],
            stdout=subprocess.PIPE, text=True,
        )
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        self.addCleanup(process.stdout.close)
        self.assertEqual(process.stdout.readline(), "ready\n")
        self.env["TEST_PID"] = str(process.pid)
        self.run_script("install")
        self.env["TEST_BOOTOUT_EXIT"] = "1"
        self.assertIn("Bureau is stopped", self.run_script("stop").stdout)
        self.assertEqual(process.wait(timeout=5), 0)

    def test_job_without_process_blocks_reinstall_and_can_be_stopped(self):
        self.run_script("install")
        self.env["TEST_NO_PID"] = "1"
        self.assertIn("failing to start", self.run_script("install", success=False).stderr)
        self.run_script("stop")

    def test_start_requires_a_desktop_session(self):
        self.env["TEST_NO_GUI"] = "1"
        self.assertIn("Sign in to the Mac desktop", self.run_script("install", success=False).stderr)
        self.assertEqual(self.changes(), [])

    def test_uninstall_requires_confirmation_and_keeps_data(self):
        self.run_script("install")
        self.assertIn("cancelled", self.run_script("uninstall", answers="no\n").stdout)
        self.assertTrue(self.loaded.exists())
        self.run_script("uninstall", answers="UNINSTALL\n")
        self.assertFalse(self.loaded.exists())
        self.assertFalse(self.plist.exists())
        self.assertFalse((self.repo / ".venv").exists())
        self.assertTrue((self.repo / "app.py").exists())
        self.assertTrue((self.home / ".bureau/bureau_auth").exists())

    def test_missing_git_opens_developer_tools_installation(self):
        (self.bin / "git").unlink()
        self.assertIn("Command Line Tools", self.run_script("install", success=False).stderr)
        self.assertEqual((self.base / "xcode.log").read_text(), "--install\n")
        self.assertFalse(self.python_log.exists())

    def test_other_systems_are_rejected(self):
        self.write_command("uname", "echo Linux\n")
        self.assertIn("for macOS", self.run_script("install", success=False).stderr)

    def test_standalone_installer_clones_the_latest_release(self):
        download = self.base / "downloads/install.sh"
        download.parent.mkdir()
        shutil.copy2(SCRIPTS / "install.sh", download)
        target = self.base / "Bureau install"
        self.env.update(
            BUREAU_REPOSITORY="example/bureau", TEST_REPO=str(self.repo),
            TEST_TARGET=str(target),
        )
        self.write_command(
            "curl",
            'case "$*" in *https://api.github.com/repos/example/bureau/releases/latest) '
            'echo \'{"tag_name": "v1.2.3"}\';; *) exit 88;; esac\n',
        )
        self.write_command(
            "git",
            'test "$1" = -C && test "$2" = "$TEST_TARGET" || exit 88\n'
            'shift 2\n'
            'case "$*" in "init -q"|"remote add origin https://github.com/example/bureau.git"|'
            '"fetch --no-tags origin refs/tags/v1.2.3:refs/tags/v1.2.3") ;;\n'
            '"checkout --detach refs/tags/v1.2.3") cp -R "$TEST_REPO/." "$TEST_TARGET";;\n'
            '*) exit 88;; esac\n',
        )
        result = self.run_script(
            "install", "--providers", "claude", script=download,
            answers="8443\n3\nunused/../Bureau install\n",
        )
        self.assertEqual(result.stdout.count("HTTPS port (Enter"), 1)
        self.assertIn(f"{self.home}/.local/share/bureau (default)", result.stdout)
        self.assertIn(f"{target}/requirements/claude.txt", self.python_log.read_text())
        self.assertEqual(self.port_file.read_text(), "8443\n")
        self.assertEqual(plistlib.loads(self.plist.read_bytes())["WorkingDirectory"], str(target))


if __name__ == "__main__":
    unittest.main()
