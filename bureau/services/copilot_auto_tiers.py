"""Reading the catalog of Auto tiers exposed by the Copilot SDK."""

from bureau.core.service_result import localized_message


class CopilotAutoTierService:
    def __init__(
        self, *, sdk_availability_error, provider_registry, logger,
    ):
        self.sdk_availability_error = sdk_availability_error
        self.provider_registry = provider_registry
        self.logger = logger

    def list_tiers(self):
        error = self.sdk_availability_error()
        if error:
            return {"error": error}, 503
        try:
            module = self.provider_registry.module("copilot")
            if module is None:
                return {
                    "error": localized_message("api.statistics.copilotUnavailable"),
                }, 503
            result = module.auto_tiers()
        except (OSError, RuntimeError, TimeoutError, ImportError):
            self.logger.exception(
                "Impossibile leggere i livelli Auto dal Copilot SDK",
            )
            return {
                "error": localized_message("api.copilot.autoTiersUnavailable"),
            }, 503
        except Exception:
            self.logger.exception(
                "Errore imprevisto nei livelli Auto del Copilot SDK",
            )
            return {
                "error": localized_message("api.copilot.autoTiersUnavailable"),
            }, 503
        if result is None:
            return {
                "error": localized_message("api.copilot.autoTiersUnsupported"),
            }, 503
        return result, 200
