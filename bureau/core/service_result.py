"""Dati di esito prodotti dai servizi, indipendenti dal framework web."""

from dataclasses import dataclass


def localized_message(key, parameters=None):
    return {
        "$bureau_message": key,
        "parameters": parameters or {},
    }


def resolve_localized_value(value, translate):
    if isinstance(value, list):
        return [resolve_localized_value(item, translate) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"$bureau_message", "parameters"}:
        if translate is None:
            raise RuntimeError("traduttore API non disponibile")
        return translate(
            value["$bureau_message"],
            resolve_localized_value(value["parameters"], translate),
        )
    return {
        key: resolve_localized_value(item, translate) for key, item in value.items()
    }


class LocalizedError:
    def __init__(self, key, parameters=None):
        self.message = localized_message(key, parameters)
        super().__init__(key)


class LocalizedValueError(LocalizedError, ValueError):
    pass


class LocalizedRuntimeError(LocalizedError, RuntimeError):
    pass


class LocalizedTimeoutError(LocalizedError, TimeoutError):
    pass


def raise_runtime_failure(failure):
    if isinstance(failure, dict) and set(failure) == {"$bureau_message", "parameters"}:
        raise LocalizedRuntimeError(failure["$bureau_message"], failure["parameters"])
    raise RuntimeError(failure)


class LocalizedProviderError(LocalizedRuntimeError):
    def __init__(self, key, parameters=None, status_code=None):
        super().__init__(key, parameters)
        self.status_code = status_code


@dataclass(slots=True)
class ServicePayload:
    data: dict
    no_store: bool = False
