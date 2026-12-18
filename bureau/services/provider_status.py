"""Status of provider runtimes and authentication."""

import subprocess

from bureau.core.service_result import LocalizedError, localized_message


class ProviderStatusService:
    def __init__(
        self, *, codex_available, codex_bin, run_process, provider_registry,
        logger, package_version, sdk_status, claude_status,
        claude_auth_status, api_key_configured, service_revision,
        service_revision_date,
    ):
        self.codex_available = codex_available
        self.codex_bin = codex_bin
        self.run_process = run_process
        self.provider_registry = provider_registry
        self.logger = logger
        self.package_version = package_version
        self.sdk_status = sdk_status
        self.claude_status = claude_status
        self.read_claude_auth_status = claude_auth_status
        self.api_key_configured = api_key_configured
        self.service_revision = service_revision
        self.service_revision_date = service_revision_date

    def codex_settings(self):
        try:
            module = self.provider_registry().module("codex")
            if module is None:
                return {
                    "available": False,
                    "error": localized_message("provider.codex.status.moduleUnavailable"),
                }
            if not self.codex_available():
                return {
                    "available": False,
                    "error": localized_message("provider.codex.status.cliMissing"),
                }
            installed = self.run_process(
                [self.codex_bin(), "--version"],
                capture_output=True, text=True, encoding="utf-8",
                timeout=15, check=True,
            ).stdout.strip()
            account = module.account()
            return {
                "available": account is not None,
                "version": installed,
                "auth_method": account.get("type") if account else None,
                "error": (
                    None if account else
                    localized_message("provider.codex.status.notAuthenticated")
                ),
            }
        except (
            OSError, RuntimeError, TimeoutError, subprocess.SubprocessError,
        ) as exc:
            self.logger.error("Codex non disponibile: %s", exc)
            return {
                "available": False,
                "error": exc.message if isinstance(exc, LocalizedError) else str(exc),
            }

    def claude_settings(self):
        copilot_sdk_version = self.package_version("microsoft-copilot-sdk")
        copilot_runtime_version, copilot_error = self.sdk_status()
        claude_sdk_version = self.package_version("claude-agent-sdk")
        _, claude_sdk_error = self.claude_status()
        auth = None
        error = claude_sdk_error
        api_key_override = self.api_key_configured()
        if claude_sdk_error is None and not api_key_override:
            auth, error = self.read_claude_auth_status()
            if error is None and auth["loggedIn"] is not True:
                error = localized_message("provider.claude.status.notAuthenticated")
        return {
            "available": error is None,
            "error": error,
            "sdk_version": claude_sdk_version,
            "sdk_available": claude_sdk_error is None,
            "sdk_error": claude_sdk_error,
            "auth_method": auth["authMethod"] if auth else None,
            "api_provider": auth["apiProvider"] if auth else None,
            "api_key_override": api_key_override,
            "copilot_sdk_version": copilot_sdk_version,
            "copilot_runtime_version": copilot_runtime_version,
            "copilot_available": copilot_error is None,
            "copilot_error": copilot_error,
            "revision": self.service_revision,
            "revision_date": self.service_revision_date,
        }


