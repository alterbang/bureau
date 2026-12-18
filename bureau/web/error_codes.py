"""Stable codes for errors returned by the API."""

AREAS = (
    "api", "auth", "chat", "command", "job", "page", "push",
    "service", "settings", "statistics", "transfer",
)
REASONS = (
    "conflict", "expired", "forbidden", "internal_error", "invalid_request",
    "not_found", "rate_limited", "too_large", "unauthorized",
    "unavailable", "unsupported_media_type", "upgrade_required",
    "upstream_failure", "request_failed",
)
STATUS_REASONS = {
    400: "invalid_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    410: "expired",
    413: "too_large",
    415: "unsupported_media_type",
    426: "upgrade_required",
    429: "rate_limited",
    500: "internal_error",
    502: "upstream_failure",
    503: "unavailable",
}
DECLARED_ERROR_CODES = tuple(
    f"{area}.{reason}" for area in AREAS for reason in REASONS
) + (
    "job.failed",
    "interaction_expired",
    "runtime_lost",
    "delivery_uncertain",
)
ERROR_CODES = frozenset(DECLARED_ERROR_CODES)


def error_code_for(endpoint, status):
    blueprint = endpoint.partition(".")[0] if isinstance(endpoint, str) else ""
    area = {
        "auth": "auth",
        "chat": "chat",
        "commands": "command",
        "jobs": "job",
        "push": "push",
        "settings": "settings",
        "statistics": "statistics",
        "static": "page",
        "transfers": "transfer",
    }.get(blueprint, "api")
    return f"{area}.{STATUS_REASONS.get(status, 'request_failed')}"
