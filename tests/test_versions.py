import isolated_env
import tempfile
import unittest
from unittest.mock import patch


class VersionEndpointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.home.cleanup)
        cls.backend = isolated_env.create_test_backend(cls, home=cls.home.name)

    def setUp(self):
        self.client = isolated_env.test_client(self.backend)
        isolated_env.login(self.client)

    def test_cli_and_sdk_versions_report_equal_different_absent_and_error(self):
        compatibility = {
            "cli": {
                "copilot": "1.2.3", "claude": "2.0.0",
                "codex": "3.0.0", "agy": "4.0.0",
            },
            "database_schema": None,
        }
        installed = {
            "microsoft-copilot-sdk": "5.0.0",
            "claude-agent-sdk": "6.0.0",
        }
        with (
            patch.object(self.backend.VERSION_SERVICE, "load_compatibility",
                         return_value=compatibility),
            patch.object(self.backend.VERSION_SERVICE, "read_constraint_version",
                         side_effect={"microsoft-copilot-sdk": "5.0.0",
                                      "claude-agent-sdk": "6.1.0"}.get),
            patch.object(self.backend.VERSION_SERVICE, "package_version",
                         side_effect=installed.get),
            patch.object(self.backend.VERSION_SERVICE, "detect_cli_version", side_effect=[
                ("1.2.3", None), ("2.0.1", None), (None, None),
                (None, "tempo scaduto"),
            ]) as detect,
        ):
            response = self.client.get("/api/versions")

        # Copilot va interrogato come lo avvia l'SDK, senza aggiornamento automatico.
        self.assertEqual(detect.call_args_list[0].args,
                         (self.backend.COPILOT_BIN, "--no-auto-update"))

        self.assertEqual(response.status_code, 200)
        components = response.json()["components"]
        self.assertEqual(components["copilot"]["status"], "uguale")
        self.assertEqual(components["claude"]["status"], "piu_nuova")
        self.assertEqual(components["codex"]["status"], "assente")
        self.assertEqual(components["agy"]["status"], "errore")
        self.assertEqual(components["agy"]["error"], "tempo scaduto")
        self.assertEqual(components["microsoft-copilot-sdk"]["status"], "uguale")
        self.assertEqual(components["claude-agent-sdk"]["status"], "diversa")
        self.assertEqual(response.json()["database_schema"], 10)
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_cli_comparison_distinguishes_newer_and_older(self):
        service = self.backend.VERSION_SERVICE
        for installed, verified, status in (
            ("2.1.10", "2.1.9", "piu_nuova"),
            ("2.1.9", "2.1.10", "piu_vecchia"),
            ("1.0.0-beta.2", "1.0.0", "piu_vecchia"),
            ("1.0.0-beta.10", "1.0.0-beta.2", "piu_nuova"),
            ("1.0", "1.0.0", "uguale"),
            ("1.0.0+build.2", "1.0.0", "uguale"),
            ("1.0.1", "unknown", "diversa"),
        ):
            with self.subTest(installed=installed, verified=verified):
                self.assertEqual(
                    service.compare_cli(installed, verified)["status"], status,
                )

    def test_unregistered_verified_version_is_not_an_error(self):
        compatibility = {
            "cli": {"copilot": None, "claude": None, "codex": None, "agy": None},
            "database_schema": None,
        }
        with (
            patch.object(self.backend.VERSION_SERVICE, "load_compatibility",
                         return_value=compatibility),
            patch.object(self.backend.VERSION_SERVICE, "detect_cli_version", side_effect=[
                ("1.0.118", None), (None, None), (None, "tempo scaduto"),
                ("1.0.0", None),
            ]),
        ):
            response = self.client.get("/api/versions")

        components = response.json()["components"]
        self.assertEqual(components["copilot"]["status"], "non_registrata")
        self.assertIsNone(components["copilot"]["error"])
        self.assertEqual(components["claude"]["status"], "assente")
        self.assertEqual(components["codex"]["status"], "errore")

    def test_disabled_provider_versions_are_not_probed(self):
        service = self.backend.VERSION_SERVICE
        compatibility = {
            "cli": {
                "copilot": "1.0.0", "claude": "2.0.0",
                "codex": "3.0.0", "agy": "4.0.0",
            },
            "database_schema": None,
        }
        with (
            patch.object(service, "load_compatibility", return_value=compatibility),
            patch.object(service, "read_constraint_version", return_value="1.0.0"),
            patch.object(service, "detect_cli_version", return_value=(None, None)) as detect,
            patch.object(service, "package_version") as package_version,
        ):
            result = service.components(
                {"copilot": ("copilot",), "claude": ("claude",),
                 "codex": ("codex",), "agy": ("agy",)},
                ("microsoft-copilot-sdk", "claude-agent-sdk"),
                lambda: 2,
                active_providers={"codex"},
            )
        self.assertEqual(result["components"]["codex"]["status"], "assente")
        for name in ("copilot", "claude", "agy",
                     "microsoft-copilot-sdk", "claude-agent-sdk"):
            self.assertEqual(result["components"][name]["status"], "disattivato")
        detect.assert_called_once_with("codex")
        package_version.assert_not_called()

    def test_version_endpoint_does_not_resolve_disabled_cli(self):
        service = self.backend.VERSION_SERVICE
        compatibility = {
            "cli": {
                "copilot": "1.0.0", "claude": "2.0.0",
                "codex": "3.0.0", "agy": "4.0.0",
            },
            "database_schema": None,
        }

        def loaded_module(provider_id):
            return object() if provider_id == "codex" else None

        with (
            patch.object(self.backend.PROVIDER_REGISTRY, "module",
                         side_effect=loaded_module),
            patch.object(service, "load_compatibility", return_value=compatibility),
            patch.object(service, "read_constraint_version", return_value="1.0.0"),
            patch.object(service, "detect_cli_version", return_value=(None, None)) as detect,
            patch.object(self.backend, "claude_cli_command",
                         side_effect=AssertionError("Claude CLI deve restare inattivo")),
            patch.object(service, "package_version",
                         side_effect=AssertionError("SDK disattivati non vanno interrogati")),
        ):
            response = self.client.get("/api/versions")

        self.assertEqual(response.status_code, 200)
        components = response.json()["components"]
        self.assertEqual(components["claude"]["status"], "disattivato")
        self.assertEqual(components["claude-agent-sdk"]["status"], "disattivato")
        detect.assert_called_once_with(self.backend.CODEX_BIN)

    def test_cli_version_passes_options_before_version_flag(self):
        completed = self.backend.subprocess.CompletedProcess(
            [], 0, stdout="GitHub Copilot CLI 1.0.118.\n", stderr="",
        )
        with (
            patch.object(self.backend.shutil, "which", return_value="/bin/copilot"),
            patch.object(self.backend.subprocess, "run", return_value=completed) as run,
        ):
            result = self.backend.detect_cli_version("copilot", "--no-auto-update")
        self.assertEqual(result, ("1.0.118", None))
        self.assertEqual(run.call_args.args[0],
                         ["copilot", "--no-auto-update", "--version"])

    def test_version_registry_errors_are_explicit(self):
        with patch.object(
            self.backend.VERSION_SERVICE, "load_compatibility",
            side_effect=OSError("file mancante"),
        ):
            response = self.client.get("/api/versions")
        self.assertEqual(response.status_code, 503)
        self.assertIn("file mancante", response.json()["error"])

    def test_cli_version_error_follows_instance_language(self):
        service = self.backend.VERSION_SERVICE
        completed = self.backend.subprocess.CompletedProcess([], 7, stdout="", stderr="")
        with (
            patch.object(self.backend.shutil, "which", return_value="/bin/codex"),
            patch.object(self.backend.subprocess, "run", return_value=completed),
        ):
            _, error = service.detect_cli_version("codex")
        with patch.object(service, "detect_cli_version", return_value=(None, error)):
            self.client.put("/api/language", json={"language": "en"})
            english = self.client.get("/api/versions").json()
            self.client.put("/api/language", json={"language": "it"})
            italian = self.client.get("/api/versions").json()
        self.assertEqual(
            english["components"]["codex"]["error"], "--version exited with code 7",
        )
        self.assertEqual(
            italian["components"]["codex"]["error"],
            "--version terminato con codice 7",
        )
        self.assertEqual(english["components"]["codex"]["status"], "errore")
        self.assertEqual(italian["components"]["codex"]["status"], "errore")

    def test_endpoint_requires_login(self):
        response = isolated_env.test_client(self.backend).get("/api/versions")
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main()
