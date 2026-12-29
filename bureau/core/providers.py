"""Contenitore dei runtime provider condivisi dall'applicazione."""

import math
import uuid
from dataclasses import dataclass
from pathlib import Path

from bureau.core.service_result import LocalizedError


@dataclass(frozen=True)
class SdkChatCommand:
    name: str
    arguments: str
    skill: bool = False
    plan: bool = False


@dataclass(frozen=True)
class SdkChatRequest:
    chat_id: str
    is_new: bool
    model: str
    permissions: tuple[str, ...]
    attachments: tuple[Path, ...]
    tools: tuple[str, ...]
    servers: dict[str, dict]
    plan: bool
    working_directory: str | None
    mode: str = "agent"
    delivery_mode: str | None = None
    reasoning_effort: str | None = None
    # None: livello mai scelto; "": predefinito dopo un livello; altrimenti l'ID.
    auto_tier: str | None = None
    image_quality: str | None = None
    native_command: SdkChatCommand | None = None


class StatisticsSessionBusy(RuntimeError):
    pass


class LocalizedStatisticsSessionBusy(LocalizedError, StatisticsSessionBusy):
    pass


class RewindSessionBusy(RuntimeError):
    pass


class UnsupportedRewindSession(RuntimeError):
    pass


class RewindOperationUncertain(RuntimeError):
    pass


class DirectLineError(RuntimeError):
    def __init__(self, message, status_code=None, error_code=None):
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


class LocalizedDirectLineError(LocalizedError, DirectLineError):
    def __init__(self, key, parameters=None, status_code=None, error_code=None):
        super().__init__(key, parameters)
        self.status_code = status_code
        self.error_code = error_code


def valid_session_id(session_id):
    try:
        return str(uuid.UUID(session_id)) == session_id
    except (AttributeError, TypeError, ValueError):
        return False


def nonnegative_number(value):
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or value < 0
    ):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


class ProviderRuntimeContainer:
    """Exposes provider modules and runtimes through a single object."""

    def __init__(self, *, registry, runtimes, async_host=None):
        self.registry = registry
        self.runtimes = dict(runtimes)
        self.async_host = async_host

    def module_for(self, provider_id):
        return self.registry.module(provider_id)

    def runtime_for(self, runner):
        return self.runtimes.get(runner)
