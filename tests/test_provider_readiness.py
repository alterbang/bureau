import isolated_env
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bureau.core.config import Config
from utilities import provider_readiness


class ProviderReadinessTests(unittest.TestCase):
    def test_cli_detection_is_independent_of_sdks_and_respects_configured_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Config.from_environment(
                home=Path(directory),
                environ={"LOCALAPPDATA": directory, "COPILOT_BIN": "custom-copilot",
                         "CLAUDE_BIN": "custom-claude"},
                which=lambda name: None,
            )
            with patch.object(provider_readiness, "executable",
                              side_effect=lambda command: command == "custom-copilot"):
                with patch.object(provider_readiness, "package_installed",
                                  side_effect=AssertionError("SDK must not be checked")):
                    self.assertEqual(provider_readiness.detected_sdk_clis(config), ["copilot"])
            with patch.object(provider_readiness, "executable", return_value=True):
                self.assertEqual(provider_readiness.detected_sdk_clis(config), ["copilot", "claude"])
            with patch.object(provider_readiness, "executable", return_value=False):
                self.assertEqual(provider_readiness.detected_sdk_clis(config), [])

    def test_cli_detection_output_does_not_run_provider_readiness(self):
        with patch("sys.argv", ["provider_readiness.py", "--detect-sdk-clis"]):
            with patch.object(provider_readiness, "detected_sdk_clis", return_value=["claude"]):
                with patch.object(provider_readiness, "providers",
                                  side_effect=AssertionError("Readiness must not be checked")):
                    with patch("builtins.print") as print_mock:
                        self.assertEqual(provider_readiness.main(), 0)
        print_mock.assert_called_once_with("claude")

    def test_cli_detection_falls_back_to_path_for_claude(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Config.from_environment(
                home=Path(directory),
                environ={"LOCALAPPDATA": directory},
                which=lambda name: None,
            )
            with patch.object(provider_readiness, "executable",
                              side_effect=lambda command: command == "claude"):
                self.assertEqual(provider_readiness.detected_sdk_clis(config), ["claude"])

    def test_detects_cli_providers_only_with_required_sdk(self):
        with patch.dict(os.environ, {
            "COPILOT_BIN": "copilot",
            "CLAUDE_BIN": "claude",
            "CODEX_BIN": "codex",
            "ANTIGRAVITY_BIN": "agy",
        }):
            with patch.object(provider_readiness, "executable", side_effect=lambda value: value):
                with patch.object(
                    provider_readiness, "package_installed",
                    side_effect=lambda name: name == "microsoft-copilot-sdk",
                ):
                    ready = provider_readiness.providers(Config.from_environment())
        self.assertTrue(ready["GitHub Copilot"])
        self.assertFalse(ready["Claude"])
        self.assertTrue(ready["Codex"])
        self.assertTrue(ready["Antigravity"])
        self.assertFalse(ready["Copilot Studio"])

    def test_detects_configured_studio_without_cli_or_sdk(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Config.from_environment(home=Path(directory), environ={"LOCALAPPDATA": directory})
            config.directline_dir.mkdir(parents=True)
            config.directline_secret_file.write_bytes(b"encrypted")
            config.directline_key_file.write_bytes(b"key material")
            with patch.object(provider_readiness, "executable", return_value=False):
                with patch.object(provider_readiness, "package_installed", return_value=False):
                    ready = provider_readiness.providers(config)
        self.assertTrue(ready["Copilot Studio"])
        self.assertFalse(any(value for name, value in ready.items() if name != "Copilot Studio"))

    def test_empty_install_reports_all_providers_unavailable(self):
        with patch.object(provider_readiness, "providers", return_value={
            name: False for name in (
                "GitHub Copilot", "Claude", "Codex", "Antigravity", "Copilot Studio"
            )
        }):
            with patch("sys.argv", ["provider_readiness.py"]):
                with patch("builtins.print") as print_mock:
                    self.assertEqual(provider_readiness.main(), 0)
        self.assertIn("WARNING: No supported provider", print_mock.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
