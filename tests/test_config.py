import isolated_env
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from bureau.core.config import Config


class ConfigTests(unittest.TestCase):
    def test_linux_defaults_and_binary_fallbacks(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            config = Config.from_environment(
                {}, platform_name="linux", home=home, which=lambda name: None,
            )

        self.assertEqual(config.config_dir, home / ".bureau")
        self.assertEqual(config.copilot_dir, home / ".copilot")
        self.assertEqual(config.session_state_dir, home / ".copilot" / "session-state")
        self.assertEqual(config.copilot_bin, "/home/linuxbrew/.linuxbrew/bin/copilot")
        self.assertEqual(config.codex_bin, "codex")
        self.assertEqual(config.antigravity_bin, str(home / ".local/bin/agy"))

    def test_environment_overrides_and_derived_data_paths(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            config = Config.from_environment(
                {
                    "BUREAU_TLS_CERT": "/cert.pem",
                    "BUREAU_TLS_KEY": "/key.pem",
                    "BUREAU_TRANSFER_TOKEN": "transfer-secret",
                    "COPILOT_BIN": "/bin/copilot-custom",
                    "CLAUDE_BIN": "/bin/claude-custom",
                    "CLAUDE_CONFIG_DIR": "/claude-data",
                    "CODEX_BIN": "/bin/codex-custom",
                    "CODEX_HOME": "/codex-data",
                    "ANTIGRAVITY_BIN": "/bin/agy-custom",
                    "ANTIGRAVITY_DIR": "/agy-data",
                },
                platform_name="linux",
                home=home,
                which=lambda name: None,
            )

        self.assertEqual(config.config_dir, home / ".bureau")
        self.assertEqual(config.tls_cert_file, "/cert.pem")
        self.assertEqual(config.tls_key_file, "/key.pem")
        self.assertEqual(config.chat_transfer_token, "transfer-secret")
        self.assertEqual(config.copilot_bin, "/bin/copilot-custom")
        self.assertEqual(config.claude_bin, "/bin/claude-custom")
        self.assertEqual(config.claude_projects_dir, Path("/claude-data/projects"))
        self.assertEqual(config.codex_bin, "/bin/codex-custom")
        self.assertEqual(config.codex_home, Path("/codex-data"))
        self.assertEqual(config.antigravity_bin, "/bin/agy-custom")
        self.assertEqual(config.antigravity_dir, Path("/agy-data"))
        self.assertEqual(config.tls_port, 7891)
        self.assertEqual(config.chat_transfer_max_transcript_size, 50 * 1024 * 1024)
        self.assertEqual(config.chat_transfer_max_request_size, 51 * 1024 * 1024)

    def test_environment_is_snapshotted_immutable_and_hidden_from_repr(self):
        source = {
            "HOME": "/tmp/bureau-home",
            "BUREAU_TRANSFER_TOKEN": "transfer-secret",
            "ANTHROPIC_API_KEY": "anthropic-secret",
        }
        config = Config.from_environment(
            source, platform_name="linux", home=Path(source["HOME"]),
            which=lambda name: None,
        )
        source["ANTHROPIC_API_KEY"] = "changed"

        self.assertEqual(
            config.environment["ANTHROPIC_API_KEY"], "anthropic-secret",
        )
        with self.assertRaises(TypeError):
            config.environment["ANTHROPIC_API_KEY"] = "changed"
        self.assertNotIn("transfer-secret", repr(config))
        self.assertNotIn("anthropic-secret", repr(config))

    def test_uses_the_persisted_port_on_either_platform(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            for platform, config_dir in (
                ("linux", home / ".bureau"), ("win32", home / "Bureau"),
            ):
                with self.subTest(platform=platform):
                    config_dir.mkdir()
                    (config_dir / "bureau_tls_port").write_bytes(b"8443\r\n")
                    config = Config.from_environment(
                        {"LOCALAPPDATA": str(home)}, platform_name=platform, home=home,
                    )
                    self.assertEqual(config.tls_port, 8443)

    def test_config_does_not_fall_back_on_an_invalid_saved_port(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            port_file = home / ".bureau" / "bureau_tls_port"
            port_file.parent.mkdir()
            for value in ("", "0", "65536", "8443\n7891", "text"):
                with self.subTest(value=value):
                    port_file.write_text(value)
                    with self.assertRaisesRegex(ValueError, "bureau_tls_port"):
                        Config.from_environment({}, platform_name="linux", home=home)

    def test_windows_paths_and_required_localappdata(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            with patch("bureau.core.config._find_windows_codex_cli", return_value=None):
                config = Config.from_environment(
                    {"LOCALAPPDATA": str(home / "local")},
                    platform_name="win32",
                    home=home,
                    which=lambda name: None,
                )

            self.assertEqual(config.config_dir, home / "local" / "Bureau")
            self.assertEqual(
                config.codex_bin,
                str(home / "AppData/Local/Programs/OpenAI/Codex/bin/codex.exe"),
            )
            with self.assertRaisesRegex(RuntimeError, "LOCALAPPDATA"):
                Config.from_environment({}, platform_name="win32", home=home)

    def test_windows_finds_codex_desktop_cli_from_registered_package(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            packages = {
                "OpenAI.Codex_26.1.2.0_x64__publisher": home / "old",
                "OpenAI.Codex_26.10.2.0_x64__publisher": home / "current",
            }
            for package_root in packages.values():
                cli = package_root / "app" / "resources" / "codex.exe"
                cli.parent.mkdir(parents=True)
                cli.touch()

            class RegistryKey:
                def __init__(self, name):
                    self.name = name

                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return False

            registry = MagicMock()
            registry.HKEY_CURRENT_USER = object()
            registry.OpenKey.side_effect = lambda _root, name: RegistryKey(name)
            registry.QueryInfoKey.side_effect = lambda _key: (len(packages), 0, 0)
            registry.EnumKey.side_effect = lambda _key, index: list(packages)[index]
            registry.QueryValueEx.side_effect = lambda key, _name: (
                str(packages[key.name]), None,
            )

            with patch.dict(sys.modules, {"winreg": registry}):
                config = Config.from_environment(
                    {"LOCALAPPDATA": str(home / "local")},
                    platform_name="win32",
                    home=home,
                    which=lambda _name: None,
                )

            self.assertEqual(
                config.codex_bin,
                str(packages["OpenAI.Codex_26.10.2.0_x64__publisher"]
                    / "app" / "resources" / "codex.exe"),
            )


if __name__ == "__main__":
    unittest.main()
