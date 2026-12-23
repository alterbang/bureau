import isolated_env
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "deploy/linux"


@unittest.skipUnless(
    os.name == "posix" and hasattr(os, "geteuid") and os.geteuid() != 0 and shutil.which("bash"),
    "POSIX non-root environment with bash required.",
)
class InstallLinuxTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "bureau with spaces"
        self.repo.mkdir()
        (self.repo / "deploy/linux").mkdir(parents=True)
        (self.repo / "utilities").mkdir()
        (self.repo / "requirements").mkdir()
        (self.repo / "app.py").touch()
        (self.repo / "constraints.txt").touch()
        (self.repo / "requirements/base.txt").touch()
        (self.repo / "requirements/copilot.txt").touch()
        (self.repo / "requirements/claude.txt").touch()
        for script in SCRIPTS.glob("*.sh"):
            shutil.copy2(script, self.repo / "deploy/linux" / script.name)
        (self.repo / "deploy/linux/_register-service.sh").write_text(
            "#!/bin/sh\n: > \"$TEST_REGISTERED\"\n", encoding="utf-8"
        )
        for name in ("wait_for_service.py", "provider_readiness.py"):
            (self.repo / "utilities" / name).write_text(
                "raise SystemExit(0)\n", encoding="utf-8"
            )

        self.fake_home = self.base / "home"
        self.fake_home.mkdir()
        (self.fake_home / ".bureau").mkdir()
        (self.fake_home / ".bureau/bureau_auth").write_text("existing-hash\n", encoding="utf-8")

        self.pip_log = self.base / "pip_calls.log"
        self.registered = self.base / "registered"
        self.service_state = self.base / "service_started"
        self.privileged_calls = self.base / "sudo.log"
        self.port_checks = self.base / "port-checks.log"
        self.port_file = self.fake_home / ".bureau" / "bureau_tls_port"
        venv_py = self.repo / ".venv/bin/python"
        venv_py.parent.mkdir(parents=True)
        venv_py.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"-c\" ]; then exit 0; fi\n"
            'if [ "$2" = "--detect-sdk-clis" ]; then\n'
            '  if [ "${TEST_DETECT_FAIL:-0}" = 1 ]; then exit 1; fi\n'
            '  printf "%s" "${TEST_DETECTED_SDKS:-}"\n'
            "  exit 0\n"
            "fi\n"
            "echo \"$*\" >> \"$TEST_PIP_LOG\"\n"
            'case "$1" in */update_release.py) exit "${TEST_UPDATE_EXIT:-0}";; esac\n'
            "exit \"${TEST_PIP_EXIT:-0}\"\n",
            encoding="utf-8",
        )
        venv_py.chmod(0o755)

        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.bash = shutil.which("bash")
        for tool in ("bash", "cat", "chmod", "cp", "dirname", "id", "mkdir", "mktemp", "mv", "realpath", "rm"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        self.write_command("git", 'echo "Unexpected Git call: $*" >&2; exit 88\n')
        self.write_command("python3", 'test "$1" = "-c"\n')
        self.write_command(
            "ss",
            'printf "%s\\n" "$3" >> "$TEST_PORT_CHECKS"\n'
            'case "${TEST_PORT_IN_USE:-}:$3" in\n'
            '  "1:"*|*"sport = :${TEST_BUSY_PORT:-none}") echo LISTEN;;\n'
            'esac\n',
        )
        self.write_command(
            "systemctl",
            'if test "$*" = "is-enabled --quiet bureau.service"; then exit 0; fi\n'
            'test "$1" = show || { echo "Unexpected systemctl: $*" >&2; exit 88; }\n'
            'if test -f "$TEST_REGISTERED"; then\n'
            '  printf "LoadState=loaded\\nUser=%s\\nWorkingDirectory=%s\\n" '
            '    "$(id -un)" "${TEST_UNIT_DIRECTORY:-$TEST_REPO}"\n'
            'else echo "LoadState=not-found"; fi\n'
            'if test -f "$TEST_SERVICE_STATE"; then echo ActiveState=active; '
            'else echo ActiveState=inactive; fi\n',
        )
        self.write_command(
            "sudo",
            'echo "$*" >> "$TEST_SUDO_LOG"\n'
            'case "$*" in "systemctl enable bureau.service") exit 0;; '
            '"systemctl start bureau.service") : > "$TEST_SERVICE_STATE";; '
            '"systemctl stop bureau.service") rm -f -- "$TEST_SERVICE_STATE";; '
            '*) echo "Unexpected sudo: $*" >&2; exit 88;; esac\n',
        )

        self.env = {
            "HOME": str(self.fake_home),
            "PATH": str(self.bin),
            "TEST_PIP_LOG": str(self.pip_log),
            "TEST_REPO": str(self.repo),
            "TEST_REGISTERED": str(self.registered),
            "TEST_SERVICE_STATE": str(self.service_state),
            "TEST_SUDO_LOG": str(self.privileged_calls),
            "TEST_PORT_CHECKS": str(self.port_checks),
            "PYTHON_BIN": str(self.bin / "python3"),
        }

    def run_installer(self, *args):
        return self.run_script("install", *args)

    def run_script(self, name, *args):
        return subprocess.run(
            [self.bash, str(self.repo / "deploy/linux" / f"{name}.sh"), *args],
            cwd=self.base,
            env=self.env,
            text=True,
            input="\n",
            capture_output=True,
            check=False,
            timeout=10,
        )

    def write_command(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)

    def test_base_only_preserves_existing_password(self):
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.pip_log.read_text(encoding="utf-8")
        self.assertIn("requirements/base.txt", log)
        self.assertNotIn("copilot.txt", log)
        self.assertNotIn("claude.txt", log)
        self.assertIn("Bureau installation complete.", result.stdout)
        self.assertIn("Service management:", result.stdout)
        self.assertIn("HTTPS port (Enter for 7891): ", result.stdout)
        self.assertNotIn("Installation directory:", result.stdout)
        self.assertEqual(
            (self.fake_home / ".bureau/bureau_auth").read_text(encoding="utf-8"),
            "existing-hash\n",
        )

    def test_selected_sdks_installed_with_constraints(self):
        result = self.run_installer("--providers", "copilot,claude")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.pip_log.read_text(encoding="utf-8")
        self.assertIn("requirements/base.txt", log)
        self.assertIn("requirements/copilot.txt", log)
        self.assertIn("requirements/claude.txt", log)
        self.assertIn("constraints.txt", log)

    def test_detected_sdks_are_added_to_explicit_selection_without_duplicates(self):
        self.env["TEST_DETECTED_SDKS"] = "copilot\nclaude\n"
        result = self.run_installer("--providers", "copilot")
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.pip_log.read_text()
        self.assertEqual(log.count("requirements/copilot.txt"), 1)
        self.assertEqual(log.count("requirements/claude.txt"), 1)
        self.assertIn("Detected claude CLI", result.stdout)

    def test_detects_only_the_available_cli_by_default(self):
        self.env["TEST_DETECTED_SDKS"] = "claude\n"
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.pip_log.read_text()
        self.assertIn("requirements/claude.txt", log)
        self.assertNotIn("requirements/copilot.txt", log)

    def test_none_disables_auto_detection_and_rejects_mixed_selection(self):
        self.env["TEST_DETECTED_SDKS"] = "copilot\nclaude\n"
        self.env["TEST_DETECT_FAIL"] = "1"
        result = self.run_installer("--providers", "none")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("copilot.txt", self.pip_log.read_text())
        self.assertNotIn("claude.txt", self.pip_log.read_text())
        result = self.run_installer("--providers", "none,claude")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot be combined", result.stderr)

    def test_detection_failure_stops_install(self):
        self.env["TEST_DETECT_FAIL"] = "1"
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Provider CLI detection failed", result.stderr)
        self.assertFalse(self.pip_log.exists())

    def test_running_service_is_not_modified_for_detected_cli(self):
        self.registered.touch()
        self.service_state.touch()
        self.env["TEST_DETECTED_SDKS"] = "copilot\n"
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Stop Bureau and rerun", result.stdout)
        self.assertNotIn("-m pip", self.pip_log.read_text())
        self.assertFalse(self.privileged_calls.exists())

    def test_unknown_provider_fails_before_pip(self):
        result = self.run_installer("--providers", "unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsupported provider SDK", result.stderr)
        self.assertFalse(self.pip_log.exists())

    def test_pip_failure_does_not_print_success(self):
        self.env["TEST_PIP_EXIT"] = "1"
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Dependency installation failed.", result.stderr)
        self.assertNotIn("Bureau installation complete.", result.stdout)

    def test_installs_and_starts_system_service_by_default(self):
        result = self.run_installer()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.service_state.exists())
        self.assertIn("systemctl start bureau.service", self.privileged_calls.read_text())
        self.assertIn("wait_for_service.py", self.pip_log.read_text())
        self.assertIn("https://localhost:7891", result.stdout)
        self.assertFalse(self.port_file.exists())
        self.assertEqual(set(self.port_checks.read_text().splitlines()), {"sport = :7891"})

    def test_custom_port_persists_through_status_stop_update_and_reinstall(self):
        result = self.run_installer("--port", "8443")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("https://localhost:8443", result.stdout)
        self.assertEqual(self.port_file.read_text().strip(), "8443")
        for action in ("status", "stop", "update", "install", "status"):
            with self.subTest(action=action):
                result = self.run_script(action)
                self.assertEqual(result.returncode, 0, result.stderr)
                if action in {"status", "install"}:
                    self.assertIn("https://localhost:8443", result.stdout)
        self.assertEqual(self.port_file.read_text().strip(), "8443")
        self.assertEqual(set(self.port_checks.read_text().splitlines()), {"sport = :8443"})

    def test_interactive_port_reprompts_and_uses_saved_default(self):
        self.port_file.write_text("8444\n")
        result = subprocess.run(
            [self.bash, str(self.repo / "deploy/linux/install.sh")],
            cwd=self.base, env=self.env, input="0\n65536\n8443.5\n\n",
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("HTTPS port (Enter for 8444): "), 4)
        self.assertEqual(result.stdout.count("Enter an integer from 1 to 65535."), 3)
        self.assertIn("https://localhost:8444", result.stdout)
        self.assertEqual(self.port_file.read_text(), "8444\n")

    def test_closed_port_input_does_not_install(self):
        result = subprocess.run(
            [self.bash, str(self.repo / "deploy/linux/install.sh")],
            cwd=self.base, env=self.env, input="", text=True, capture_output=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("HTTPS port input was closed.", result.stderr)
        self.assertFalse(self.privileged_calls.exists())

    def test_invalid_saved_port_is_rejected_before_prompt(self):
        self.port_file.write_text("invalid\n")
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Invalid HTTPS port", result.stderr)
        self.assertNotIn("HTTPS port (Enter", result.stdout)
        self.assertFalse(self.privileged_calls.exists())

    def test_standalone_directory_choices_and_closed_input(self):
        download = self.base / "downloads/session/install.sh"
        download.parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS / "install.sh", download)
        default = self.base / "default"
        current = self.base / "bureau"
        custom = self.base / "custom directory"
        for path in (default, current, custom):
            path.mkdir()
        self.env["BUREAU_INSTALL_DIR"] = str(default)
        for answers, target in (
            ("\n\n", default),
            ("\n2\n", current),
            ("\ninvalid\n3\n   \n3\ncustom directory\n", custom),
            (f"\n3\n{custom}\n", custom),
        ):
            with self.subTest(answers=answers):
                result = subprocess.run(
                    [self.bash, str(download)], cwd=self.base, env=self.env,
                    input=answers, text=True, capture_output=True, timeout=10,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(f"Install directory already exists and is not Bureau: {target}", result.stderr)
                self.assertIn(f"  1. {default} (default)", result.stdout)
                self.assertIn(f"  2. {current}", result.stdout)
                self.assertIn("  3. Choose a directory", result.stdout)
                self.assertIn("Choose 1, 2, or 3 (Enter for 1): ", result.stdout)
                if "invalid" in answers:
                    self.assertIn("Choose 1, 2, or 3.", result.stdout)
                    self.assertIn("Enter a directory path.", result.stdout)
        result = subprocess.run(
            [self.bash, str(download)], cwd=self.base, env=self.env,
            input="\n3\n", text=True, capture_output=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Installation directory input was closed.", result.stderr)
        self.assertFalse(self.privileged_calls.exists())

    def test_standalone_offers_linux_default_directory(self):
        download = self.base / "downloads/session/install.sh"
        download.parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS / "install.sh", download)
        default = self.fake_home / ".local/share/bureau"
        default.mkdir(parents=True)
        result = subprocess.run(
            [self.bash, str(download)], cwd=self.base, env=self.env,
            input="\n\n", text=True, capture_output=True, timeout=10,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(f"  1. {default} (default)", result.stdout)
        self.assertIn(f"Install directory already exists and is not Bureau: {default}", result.stderr)

    def test_rejects_invalid_occupied_or_active_port_changes_without_writing(self):
        self.port_file.write_text("8443\n")
        for value in ("", "0", "65536", "8443.5", "not-a-port"):
            with self.subTest(value=value):
                result = self.run_installer("--port", value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("integer from 1 to 65535", result.stderr)
        self.env["TEST_BUSY_PORT"] = "8444"
        result = self.run_installer("--port", "8444")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Port 8444 is already in use", result.stderr)
        self.registered.touch()
        self.service_state.touch()
        result = self.run_installer("--port", "8445")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Stop Bureau before changing its HTTPS port", result.stderr)
        self.assertEqual(self.port_file.read_text(), "8443\n")
        self.assertFalse(self.privileged_calls.exists())
        self.assertFalse(self.pip_log.exists())

    def test_does_not_register_service_when_port_is_already_in_use(self):
        self.env["TEST_PORT_IN_USE"] = "1"
        result = self.run_installer()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Port 7891 is already in use", result.stderr)
        self.assertFalse(self.registered.exists())
        self.assertNotIn("Bureau installation complete.", result.stdout)

    def test_foreign_service_is_never_modified_from_another_checkout(self):
        self.registered.touch()
        self.service_state.touch()
        self.env["TEST_UNIT_DIRECTORY"] = f"{self.repo}-other"
        for action in ("install", "start", "stop", "update", "uninstall"):
            with self.subTest(action=action):
                result = self.run_script(action)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("another checkout or user", result.stderr)
        self.assertFalse(self.privileged_calls.exists())
        self.assertFalse(self.pip_log.exists())

    def test_update_never_stops_the_running_service(self):
        self.registered.touch()
        self.service_state.touch()
        result = self.run_script("update")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Use Settings", result.stderr)
        self.assertFalse(self.privileged_calls.exists())
        self.assertFalse(self.pip_log.exists())

    def test_explicit_stop_fails_if_port_is_still_occupied(self):
        self.registered.touch()
        self.service_state.touch()
        self.env["TEST_PORT_IN_USE"] = "1"
        result = self.run_script("stop")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Port 7891 is already in use", result.stderr)
        self.assertFalse(self.service_state.exists())
        self.assertEqual(self.privileged_calls.read_text().splitlines(), ["systemctl stop bureau.service"])

    def test_offline_update_uses_checkout_venv_without_service_changes(self):
        self.registered.touch()
        self.env["TEST_UPDATE_EXIT"] = "2"
        result = self.run_script("update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.pip_log.read_text().strip(),
            str(self.repo / "utilities/update_release.py"),
        )
        self.assertFalse(self.privileged_calls.exists())

    def test_standalone_installer_fetches_release_tag_and_forwards_sdk_and_port(self):
        download = self.base / "downloads/session/install.sh"
        download.parent.mkdir(parents=True)
        shutil.copy2(SCRIPTS / "install.sh", download)
        target = self.base / "Bureau install"
        git_log = self.base / "git.log"
        self.env.update(
            BUREAU_REPOSITORY="example/bureau",
            BUREAU_INSTALL_DIR=str(target),
            TEST_GIT_LOG=str(git_log),
            TEST_UNIT_DIRECTORY=str(target),
        )
        self.write_command(
            "gh",
            'test "$*" = "api repos/example/bureau/releases/latest --jq .tag_name" || exit 88\n'
            "echo v1.2.3\n",
        )
        self.write_command(
            "git",
            'test "$1" = -C && test "$2" = "$BUREAU_INSTALL_DIR" || exit 88\n'
            'dir=$2; shift 2\n'
            'echo "$*" >> "$TEST_GIT_LOG"\n'
            'case "$*" in "init -q"|"remote add origin https://github.com/example/bureau.git"|'
            '"fetch --no-tags origin refs/tags/v1.2.3:refs/tags/v1.2.3") exit 0;;\n'
            '"checkout --detach refs/tags/v1.2.3") cp -R "$TEST_REPO/." "$dir";;\n'
            '*) exit 88;; esac\n',
        )
        result = subprocess.run(
            [self.bash, str(download), "--providers", "claude"],
            cwd=self.base, env=self.env, input="8443\n\n", text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("HTTPS port (Enter for 7891): "), 1)
        self.assertIn("fetch --no-tags origin refs/tags/v1.2.3:refs/tags/v1.2.3", git_log.read_text())
        self.assertIn(f"{target}/requirements/claude.txt", self.pip_log.read_text())
        self.assertIn("https://localhost:8443", result.stdout)
        self.assertEqual(self.port_file.read_text().strip(), "8443")
        self.assertTrue(self.service_state.exists())


if __name__ == "__main__":
    unittest.main()
