"""Bureau: private web frontend for Copilot, Copilot Studio, Claude, and Codex.

Exposes a web interface that invokes the Copilot SDK, Copilot Studio via
Direct Line, Claude via the Claude Agent SDK, and Codex via app-server,
preserving conversation continuity over native sessions.
Designed to be reached only from private networks.
"""
import asyncio
import concurrent.futures
import hashlib
import html
import io
import ipaddress
import json
import logging
import mimetypes
import os
import re
import queue
import shutil
import sqlite3
import socket
import subprocess
import sys
import shlex
import threading
import time
import uuid
import urllib.request
from contextlib import aclosing, closing
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, distribution, version
from pathlib import Path
from urllib.parse import urlparse
from contextvars import ContextVar
from stat import S_ISREG

import anyio
from fastapi import APIRouter, Request
from starlette.background import BackgroundTask
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route, compile_path
from starlette.staticfiles import StaticFiles
from werkzeug.local import LocalProxy

app = globals()["_BUREAU_APP"]
LOGGER = logging.getLogger("bureau.web.runtime")
COMPONENTS = app.state.services
ACTIVE_PROVIDER_IDS = frozenset(globals()["_BUREAU_ACTIVE_PROVIDER_IDS"])
PROVIDER_LOAD_ERRORS = {}
PROVIDER_IMPORT_GLOBALS = {
    "copilot": (
        "copilot_history", "CopilotConnection", "assistant_reasoning_text",
        "session_timeline_status", "session_yaml_string", "CopilotProvider",
        "CopilotServices", "CopilotBureauAdapter", "modular_copilot_stream",
        "modular_copilot_stream_async",
    ),
    "codex": ("CodexRuntime", "CodexProvider", "codex_build_options"),
    "claude": (
        "ClaudeRuntime", "ClaudeProvider", "claude_build_options",
        "claude_fork_to_directory", "claude_stream", "claude_list_sessions",
        "claude_read_chat", "claude_find_session_file",
    ),
    "antigravity": ("AntigravityProvider",),
    "studio": (
        "studio_request", "StudioProvider", "studio_token", "studio_start",
        "studio_stream", "studio_prompt",
    ),
}


def record_provider_load_error(provider_id, error):
    module_name = getattr(error, "name", None)
    if isinstance(error, ModuleNotFoundError):
        if module_name == f"providers.{provider_id}" or (
            isinstance(module_name, str)
            and module_name.startswith(f"providers.{provider_id}.")
        ):
            kind = "module_missing"
        else:
            kind = "dependency_missing"
    else:
        kind = "internal_error"
    PROVIDER_LOAD_ERRORS[provider_id] = {
        "kind": kind,
        "message": str(error),
    }
    LOGGER.exception("Impossibile caricare il modulo provider %s", provider_id)
    for name in tuple(sys.modules):
        if name == f"providers.{provider_id}" or name.startswith(
            f"providers.{provider_id}."
        ):
            del sys.modules[name]
    for name in PROVIDER_IMPORT_GLOBALS[provider_id]:
        globals().pop(name, None)


def provider_is_loaded(provider_id):
    return (
        provider_id in ACTIVE_PROVIDER_IDS
        and provider_id not in PROVIDER_LOAD_ERRORS
    )


from bureau.core.providers import (  # noqa: E402
    DirectLineError, ProviderRuntimeContainer, RewindOperationUncertain,
    RewindSessionBusy, SdkChatRequest, StatisticsSessionBusy, UnsupportedRewindSession,
    nonnegative_number, valid_session_id,
)
from providers.registry import BUILTIN_PROVIDERS, ProviderRegistry
from bureau.core.session import session_is_running
from bureau.core.timestamps import message_timestamp, normalized_event_timestamp

if "copilot" in ACTIVE_PROVIDER_IDS:
    try:
        from providers.copilot import history as copilot_history
        from providers.copilot.connection import CopilotConnection
        from providers.copilot.history import (
            assistant_reasoning_text, session_timeline_status, session_yaml_string,
        )
        from providers.copilot.models import COPILOT_AUTO_TIER_FLAGS
        from providers.copilot.runtime import CopilotProvider, CopilotServices
        from providers.copilot.integration import CopilotBureauAdapter
        from providers.copilot.stream import stream as modular_copilot_stream
        from providers.copilot.stream import stream_async as modular_copilot_stream_async
    except Exception as exc:
        record_provider_load_error("copilot", exc)

if "codex" in ACTIVE_PROVIDER_IDS:
    try:
        from providers.codex.runtime import CodexManager as CodexRuntime
        from providers.codex.integration import CodexProvider
        from providers.codex.config import codex_thread_options as codex_build_options
    except Exception as exc:
        record_provider_load_error("codex", exc)

if "claude" in ACTIVE_PROVIDER_IDS:
    try:
        from providers.claude.runtime import ClaudeSdkManager as ClaudeRuntime
        from providers.claude.integration import ClaudeProvider
        from providers.claude.config import claude_options as claude_build_options
        from providers.claude.history import (
            fork_to_directory as claude_fork_to_directory,
        )
        from providers.claude.stream import stream as claude_stream
        from providers.claude.history import (
            native_sessions as claude_list_sessions, read_chat as claude_read_chat,
            session_file as claude_find_session_file,
        )
    except Exception as exc:
        record_provider_load_error("claude", exc)

if "antigravity" in ACTIVE_PROVIDER_IDS:
    try:
        from providers.antigravity.integration import AntigravityProvider
    except Exception as exc:
        record_provider_load_error("antigravity", exc)

if "studio" in ACTIVE_PROVIDER_IDS:
    try:
        from providers.studio.directline import directline_request as studio_request
        from providers.studio.integration import StudioProvider
        from providers.studio.conversation import (
            conversation_token as studio_token,
            start_conversation as studio_start,
            stream as studio_stream,
            prompt_text as studio_prompt,
        )
    except Exception as exc:
        record_provider_load_error("studio", exc)

from bureau.core import db as database
from bureau.core.migrations import (
    apply_migrations, migrate_schema_1, migrate_schema_2, migrate_schema_3,
    migrate_schema_4, migrate_schema_5, migrate_schema_6, migrate_schema_7,
    migrate_schema_8, migrate_schema_9, migrate_schema_10,
    startup_recovery,
)
from bureau.core.jobs import JobRuntimeService
from bureau.core.job_events import JobEventHub
from bureau.core.rewind import RewindService
from bureau.core.security import LoginAttemptLimiter, mutation_request_error
from bureau.services.git import GitService
from bureau.services.logging import LoggingService
from bureau.services.locales import LocaleService
from bureau.services.settings import SettingsService
from bureau.services.chat_commands import ChatCommandService
from bureau.services.chat_creation import ChatCreationService
from bureau.services.chat_metadata import ChatMetadataService
from bureau.services.chat_listing import ChatListingService
from bureau.services.directory_browser import DirectoryBrowserService
from bureau.services.chat_history import ChatHistoryService
from bureau.services.chat_search import ChatSearchService
from bureau.services.chat_copy import ChatCopyService
from bureau.services.chat_deletion import ChatDeletionService
from bureau.services.skills import SkillManagementService
from bureau.services.mcp_servers import McpServerService
from bureau.services.chat_plans import ChatPlanService
from bureau.services.copilot_auto_tiers import CopilotAutoTierService
from bureau.services.provider_status import ProviderStatusService
from bureau.services.chat_images import ChatImageService
from bureau.services.generated_images import GeneratedImages
from bureau.services.project_files import ProjectFilesService
from bureau.services.scheduled_tasks import ScheduledTaskService
from bureau.services.shared_files import SharedFiles
from bureau.services.worktrees import WorktreeService
from bureau.services.chat_submission import (
    ChatSubmissionService, ChatSubmissionValidator,
)
from bureau.services.root_access import RootAccessService
from bureau.services.service_control import ServiceControlService
from bureau.services.theme_settings import ThemeSettingsService
from bureau.services.versions import VersionService
from bureau.services.windows_root_access import WindowsRootAccessService
from service_updates import (
    apply_repository_update, inspect_update_repository, run_update_command, update_git,
)
from process_support import process_exists
from bureau.services.chat_transfer import ChatTransferService
from bureau.core.config import DEFAULT_TLS_PORT, parse_https_port
from bureau.services.directline import DirectLineService
from bureau.services.web_push import PushDeliveryError, WebPushService
from bureau.services.usage_statistics import UsageStatisticsService
from bureau.web.http import EventStream, RequestData, as_response, localize_error_fields, send_file as send_http_file
from bureau.core.service_result import (
    LocalizedError, LocalizedValueError, ServicePayload, localized_message,
    resolve_localized_value,
)
from werkzeug.security import check_password_hash

# Windows reads MIME types from the registry: force the expected ones for static files.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")

SERVICE_DIRECTORY = Path(__file__).resolve().parents[2]
STATIC_DIRECTORY = SERVICE_DIRECTORY / "static"
STATIC_FILES = StaticFiles(directory=STATIC_DIRECTORY)
LOCALE_SERVICE = LocaleService(
    SERVICE_DIRECTORY / "bureau" / "locales",
    (
        SERVICE_DIRECTORY / "providers" / provider_id / "locales"
        for provider_id in (
            path.name for path in (SERVICE_DIRECTORY / "providers").iterdir()
            if path.is_dir()
        )
    ),
)
COMPONENTS["bureau.locales"] = LOCALE_SERVICE
ROUTERS = {}
HTTP_ROUTES = {}
_request = ContextVar("bureau_request")
request = LocalProxy(_request)
session = LocalProxy(lambda: request.raw.session)
request_state = LocalProxy(lambda: request.raw.state)
jsonify = JSONResponse


def route(rule, *, methods=("GET",)):
    if rule in {"/api/login", "/api/logout"}:
        name = "auth"
    elif (
        rule.startswith("/api/chat/jobs/")
        or "/queue" in rule
        or "/rewind" in rule
    ):
        name = "jobs"
    elif rule == "/api/command":
        name = "commands"
    elif rule.startswith("/api/statistics/"):
        name = "statistics"
    elif rule.startswith("/api/push/"):
        name = "push"
    elif rule.startswith("/api/chat-transfer"):
        name = "transfers"
    elif rule.startswith("/api/service/") or rule.startswith("/api/") and (
        rule.endswith("/settings") or rule in {"/api/versions", "/api/language"}
        or rule == "/api/providers"
    ):
        name = "settings"
    elif rule == "/api/tls/ca":
        name = "settings"
    elif rule in {"/", "/index.html", "/login.html"}:
        name = "static"
    else:
        name = "chat"
    path = re.sub(r"<(?:(path):)?(\w+)>", lambda match: (
        f"{{{match[2]}:path}}" if match[1] else f"{{{match[2]}}}"
    ), rule)
    if name not in ROUTERS:
        ROUTERS[name] = APIRouter()
    methods = set(methods)
    if "GET" in methods:
        methods.add("HEAD")

    def register(handler):
        endpoint_name = f"{name}.{handler.__name__}"
        pattern, _, _ = compile_path(path)
        HTTP_ROUTES.setdefault(path, (pattern, {}))[1].update(
            (method, endpoint_name) for method in methods
        )

        async def endpoint(incoming: Request):
            return await dispatch_request(incoming, handler, endpoint_name)

        ROUTERS[name].add_api_route(
            path, endpoint, methods=sorted(methods), name=endpoint_name,
        )
        return handler

    return register


async def dispatch_request(incoming, handler, endpoint):
    data = RequestData(incoming, endpoint)

    def execute():
        token = _request.set(data)
        try:
            response = None
            with DATABASE_SCOPE.open():
                try:
                    if incoming.session.get("authenticated"):
                        LOCALE_SERVICE.initialize_instance_language(
                            get_db(), incoming.headers.get("accept-language"),
                        )
                    for protect in (
                        protect_service_update, protect_chat_job, protect_session_mutations,
                    ):
                        error = protect()
                        if error is not None:
                            response = as_response(
                                error, data.endpoint, data,
                                translate_error=translate_api_error,
                            )
                            break
                    if response is None:
                        response = as_response(
                            handler(**incoming.path_params), data.endpoint, data,
                            translate_error=translate_api_error,
                        )
                except HTTPException as error:
                    response = as_response(
                        (jsonify({"error": error.detail}, headers=error.headers),
                         error.status_code),
                        data.endpoint, data, translate_error=translate_api_error,
                    )
                except ClientDisconnect:
                    response = Response(status_code=400)
                except Exception:
                    LOGGER.exception("Errore interno nella richiesta %s", data.path)
                    response = as_response(
                        ({
                            "error": localized_message("api.internalError"),
                        }, 500),
                        data.endpoint, data,
                        translate_error=translate_api_error,
                    )
                finally:
                    try:
                        release_session_mutation_locks()
                    finally:
                        finish_service_mutation()
            try:
                publish_job_events(data, response)
            except Exception:
                LOGGER.exception("Impossibile pubblicare l'aggiornamento del job")
                JOB_EVENT_HUB.publish_threadsafe("resync", {})
            return response
        finally:
            _request.reset(token)

    async def process():
        try:
            return await anyio.to_thread.run_sync(execute)
        finally:
            await data.close()

    worker = asyncio.create_task(process())
    app.state.request_workers.add(worker)
    worker.add_done_callback(app.state.request_workers.discard)
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        response = await asyncio.shield(worker)
        if isinstance(response, EventStream):
            await response.close_stream()
        raise


def send_file(path, **options):
    return send_http_file(request, path, **options)


def service_control_service():
    return COMPONENTS["bureau.service_control"]


def job_runtime_service():
    return COMPONENTS["bureau.jobs"]


def publish_job_events(data, response):
    if data.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return
    if data.path.startswith("/api/chat/jobs/"):
        job_id = data.path.split("/")[4]
        job_runtime_service().publish_current_job(job_id)
        return
    if data.path.startswith("/api/chats/") and "/queue" in data.path:
        chat_id = data.path.split("/")[3]
        job_runtime_service().publish_chat_job(chat_id)
        return
    if data.path == "/api/chat-transfers":
        if response.status_code == 201:
            with DATABASE_SCOPE.open():
                revision = CHAT_TRANSFER_SERVICE.revision(get_db())
            JOB_EVENT_HUB.publish_threadsafe("chats", {"revision": revision})
        return
    if data.path not in {"/api/chat/stream", "/api/chat/plan/approve"} \
            or response.status_code != 202:
        return
    payload = json.loads(response.body)
    if isinstance(payload, dict) and isinstance(payload.get("job_id"), str):
        job_runtime_service().publish_current_job(payload["job_id"])


def provider_runtime_container():
    return COMPONENTS["bureau.providers"]


ACCESS_LOGGER = logging.getLogger("bureau.access")
LOG_LEVELS = LoggingService.LEVELS
CONFIG = globals()["_BUREAU_CONFIG"]
COMPONENTS["bureau.config"] = CONFIG
ASYNC_HOST = globals()["_BUREAU_ASYNC_HOST"]
COMPONENTS["bureau.async_host"] = ASYNC_HOST
JOB_EVENT_HUB = JobEventHub(ASYNC_HOST.loop)
COMPONENTS["bureau.job_events"] = JOB_EVENT_HUB
LOGIN_ATTEMPT_LIMITER = LoginAttemptLimiter()
COMPONENTS["bureau.login_attempt_limiter"] = LOGIN_ATTEMPT_LIMITER
LOGGING_SERVICE = LoggingService(LOGGER, ACCESS_LOGGER)
COMPONENTS["bureau.logging"] = LOGGING_SERVICE


def apply_log_level(level):
    LOGGING_SERVICE.apply_level(level)


COPILOT_DIR = CONFIG.copilot_dir
CONFIG_DIR = CONFIG.config_dir
GENERATED_IMAGES = GeneratedImages(CONFIG_DIR / "generated-images", LOGGER)
SHARED_FILES = SharedFiles(CONFIG_DIR / "shared-files", LOGGER)
WORKTREES = WorktreeService(
    root=CONFIG_DIR / "worktrees", run_process=lambda *args, **kwargs: subprocess.run(*args, **kwargs),
    logger=LOGGER,
)

CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
COPILOT_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)


# Persistent session key on disk so cookies remain valid across service restarts.
SECRET_FILE = CONFIG.secret_file
if not SECRET_FILE.exists():
    SECRET_FILE.write_text(uuid.uuid4().hex, encoding="utf-8")
SESSION_SECRET = SECRET_FILE.read_text(encoding="utf-8").strip()

AUTH_FILE = CONFIG.auth_file
PASSWORD_HASH = AUTH_FILE.read_text(encoding="utf-8").strip() if AUTH_FILE.exists() else None

DB_PATH = CONFIG.db_path
TLS_DIR = CONFIG.tls_dir
TLS_CA_CERT = CONFIG.tls_ca_cert
TLS_PORT = CONFIG.tls_port
TLS_CERT_FILE = CONFIG.tls_cert_file
TLS_KEY_FILE = CONFIG.tls_key_file
COPILOT_BIN = CONFIG.copilot_bin
# Claude provider: Claude Agent SDK using the Claude Code login of the service profile.
CLAUDE_BIN = CONFIG.claude_bin
CLAUDE_PROJECTS_DIR = CONFIG.claude_projects_dir
CLAUDE_MODES = {"ask", "agent", "plan", "accept_edits", "auto"}
CLAUDE_MODEL_CACHE_SECONDS = 600


CODEX_BIN = CONFIG.codex_bin
CODEX_HOME = CONFIG.codex_home
CODEX_MODES = {"ask", "agent", "on_request"}
ANTIGRAVITY_BIN = CONFIG.antigravity_bin
ANTIGRAVITY_DIR = CONFIG.antigravity_dir


COPILOT_PROVIDERS = {"cli", "copilot"}
INTEGRATED_PROVIDERS = tuple(
    provider for provider in BUILTIN_PROVIDERS
    if (SERVICE_DIRECTORY / "providers" / provider.id).is_dir()
)
PROVIDER_REGISTRY = ProviderRegistry(INTEGRATED_PROVIDERS)
COMPONENTS["bureau.provider_registry"] = PROVIDER_REGISTRY
PROVIDERS = set(PROVIDER_REGISTRY.ids())


def provider_install_command(requirement):
    command = [
        sys.executable, "-m", "pip", "install", "-r",
        f"requirements/{requirement}.txt", "-c", "constraints.txt",
    ]
    return (
        subprocess.list2cmdline(command)
        if sys.platform == "win32" else shlex.join(command)
    )


def provider_activation_error(provider_id):
    if not (SERVICE_DIRECTORY / "providers" / provider_id).is_dir():
        return "file del modulo provider mancanti; ripristina la directory del provider"
    load_error = PROVIDER_LOAD_ERRORS.get(provider_id)
    if load_error and load_error["kind"] == "module_missing":
        return "file del modulo provider mancanti; ripristina la directory del provider"
    if load_error and load_error["kind"] == "internal_error":
        return "errore interno nel caricamento del provider; controlla i log"
    if load_error and load_error["kind"] == "dependency_missing":
        requirement = provider_id if provider_id in {"copilot", "claude"} else "base"
        return (
            "Dipendenza del provider mancante. Installala nel virtualenv con: "
            f"{provider_install_command(requirement)}"
        )
    packages = {
        "copilot": ("microsoft-copilot-sdk", "copilot"),
        "claude": ("claude-agent-sdk", "claude"),
    }
    if provider_id in packages:
        package, requirement = packages[provider_id]
        try:
            version(package)
        except PackageNotFoundError:
            return (
                f"Dipendenza {package} mancante. Installala nel virtualenv con: "
                f"{provider_install_command(requirement)}"
            )
    if provider_id == "codex" and not (
        shutil.which(CODEX_BIN) or Path(CODEX_BIN).is_file()
    ):
        return "CLI Codex non disponibile; installala o configura CODEX_BIN."
    if provider_id == "antigravity" and not (
        shutil.which(ANTIGRAVITY_BIN) or Path(ANTIGRAVITY_BIN).is_file()
    ):
        return "CLI Antigravity non disponibile; installala o configura ANTIGRAVITY_BIN."
    return None


def provider_module_status(provider_id, enabled):
    load_error = PROVIDER_LOAD_ERRORS.get(provider_id)
    if load_error:
        return {**load_error, "state": load_error["kind"]}
    if not enabled:
        return {"state": "disabled"}
    if PROVIDER_REGISTRY.module(provider_id) is None:
        return {"state": "restart_required"}
    return {"state": "loaded"}


SETTINGS_SERVICE = SettingsService(
    providers=PROVIDERS,
    provider_registry=PROVIDER_REGISTRY,
    logger=LOGGER,
    activation_error=provider_activation_error,
    provider_load_error=lambda provider_id: PROVIDER_LOAD_ERRORS.get(provider_id),
)
COMPONENTS["bureau.settings"] = SETTINGS_SERVICE


def provider_supports(provider_id, capability):
    definition = PROVIDER_REGISTRY.definition(provider_id)
    return bool(definition and capability in definition.capabilities)


TIMEOUT_SECONDS = 300
HUMAN_REQUEST_TIMEOUT = 15 * 60
HUMAN_JOB_TIMEOUT = 30 * 60
INTERACTION_TEXT_LIMIT = 16000
ACTIVE_MESSAGE_LIMIT = 16000
CHAT_QUEUE_LIMIT = 5
ABORT_CONFIRMATION_TIMEOUT = 15
MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024
MAX_ATTACHMENTS_PER_MESSAGE = 5
MAX_TEXT_ATTACHMENT_SIZE = 1 * 1024 * 1024
UPLOAD_DIR = CONFIG.upload_dir
SESSION_STATE_DIR = CONFIG.session_state_dir
IMAGE_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".avif": "image/avif",
}
PERMISSIONS = {"shell", "write", "all"}
CHAT_MODES = {"ask", "agent", "autopilot", "plan", "accept_edits", "auto", "on_request"}
CHAT_MODE_PERMISSIONS = {
    "ask": (), "on_request": (),
    "agent": ("all",), "autopilot": ("all",), "plan": ("all",),
    "accept_edits": ("all",), "auto": ("all",),
}
TOOL_PATTERN = re.compile(
    r"^(?:shell\([a-zA-Z0-9_./ :*-]{1,100}\)|"
    r"write\([a-zA-Z0-9_./ -]{1,150}\)|"
    r"url\((?:https?://)?[a-zA-Z0-9.*:-]{1,150}\)|"
    r"[a-zA-Z][a-zA-Z0-9_-]{0,60}\([a-zA-Z0-9_-]{1,80}\))$"
)
ENV_NAME = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
SERVICE_INSTANCE_ID = uuid.uuid4().hex
VERSION_COMPATIBILITY_FILE = SERVICE_DIRECTORY / "compatibility.json"
VERSION_SERVICE = VersionService(SERVICE_DIRECTORY)
COMPONENTS["bureau.versions"] = VERSION_SERVICE
try:
    SERVICE_REVISION = update_git(SERVICE_DIRECTORY, "rev-parse", "HEAD")
except RuntimeError as exc:
    SERVICE_REVISION = None
    LOGGER.warning("Versione Git di Bureau non disponibile: %s", exc)
SERVICE_REVISION_DATE = None
if SERVICE_REVISION:
    try:
        SERVICE_REVISION_DATE = update_git(
            SERVICE_DIRECTORY, "show", "-s", "--format=%cI", SERVICE_REVISION,
        )
    except RuntimeError as exc:
        LOGGER.warning("Data del commit di Bureau non disponibile: %s", exc)
REWIND_PREVIEW_TTL = 5 * 60
EVENT_ID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)



def in_bureau_directory(directory):
    """Agents working here already learn about Bureau from the repository."""
    return bool(directory) and Path(directory).resolve().is_relative_to(SERVICE_DIRECTORY)


def render_static_page(name):
    """Serve a static page replacing its server-side placeholders."""
    page = (STATIC_DIRECTORY / name).read_text(encoding="utf-8")
    response = Response(
        page.replace("{{hostname}}", html.escape(socket.gethostname()))
        .replace("{{in_bureau}}", str(in_bureau_directory(Path.cwd())).lower()),
        media_type="text/html",
    )
    response.headers["Cache-Control"] = "no-cache"
    return response


def current_language(db=None, accept_language=None):
    return LOCALE_SERVICE.instance_language(
        db or get_db(),
        accept_language if accept_language is not None else request.headers.get(
            "accept-language",
        ),
    )


def localized_api_error(key, status, *, parameters=None, extra=None):
    payload = {
        "error": LOCALE_SERVICE.translate(key, current_language(), parameters),
    }
    if extra:
        payload.update(extra)
    return jsonify(payload), status


def translate_api_error(key, parameters):
    return LOCALE_SERVICE.translate(key, current_language(), parameters)


DATABASE_SCOPE = database.DatabaseScope(DB_PATH)


def get_db():
    return DATABASE_SCOPE.connection()


COMPONENTS["bureau.usage_statistics"] = UsageStatisticsService(
    config=CONFIG,
    get_db=get_db,
    logger=LOGGER,
    message_timestamp=message_timestamp,
    nonnegative_number=nonnegative_number,
    sdk_availability_error=lambda: sdk_availability_error(),
    run_sdk_operation=lambda operation, timeout=30: run_sdk_operation(
        operation, timeout=timeout,
    ),
    provider_registry=PROVIDER_REGISTRY,
    valid_session_id=valid_session_id,
    session_statistics_busy=(StatisticsSessionBusy,),
)


def web_push_service():
    return COMPONENTS["bureau.web_push"]


COMPONENTS["bureau.web_push"] = WebPushService(
    key_file=CONFIG.push_key_file,
    get_db=lambda: get_db(),
    database_scope=DATABASE_SCOPE.open,
    logger=LOGGER,
    provider_registry=PROVIDER_REGISTRY,
    copilot_providers=COPILOT_PROVIDERS,
    read_native_chat=lambda chat_id, include_messages=False: read_native_chat(
        chat_id, include_messages=include_messages,
    ),
    provider_supports=provider_supports,
    human_request_timeout=HUMAN_REQUEST_TIMEOUT,
    locale_service=LOCALE_SERVICE,
)


def valid_permissions(permissions):
    if (
        not isinstance(permissions, list)
        or any(
            not isinstance(permission, str) or permission not in PERMISSIONS
            for permission in permissions
        )
        or len(set(permissions)) != len(permissions)
    ):
        return None
    if "all" in permissions:
        return ["all"]
    return ["shell", "write"] if permissions else []


def valid_tool_permissions(tools):
    if (
        not isinstance(tools, list)
        or len(tools) > 20
        or any(not isinstance(tool, str) or not TOOL_PATTERN.fullmatch(tool) for tool in tools)
        or len(set(tools)) != len(tools)
    ):
        return None
    return tools


def save_attachments(files: list[UploadFile]):
    if len(files) > MAX_ATTACHMENTS_PER_MESSAGE:
        raise LocalizedValueError(
            "api.attachment.tooMany", {"count": MAX_ATTACHMENTS_PER_MESSAGE},
        )

    attachments = []
    try:
        for uploaded_file in files:
            data = uploaded_file.file.read(MAX_ATTACHMENT_SIZE + 1)
            if not data:
                raise LocalizedValueError("api.attachment.empty")
            if len(data) > MAX_ATTACHMENT_SIZE:
                raise LocalizedValueError("api.attachment.tooLarge")
            filename = Path(uploaded_file.filename or "")
            suffix = filename.suffix if len(filename.suffix) <= 20 else ""
            UPLOAD_DIR.mkdir(mode=0o700, exist_ok=True)
            path = UPLOAD_DIR / f"{uuid.uuid4().hex}{suffix}"
            path.write_bytes(data)
            attachments.append(path)
    except (OSError, ValueError):
        for path in attachments:
            path.unlink(missing_ok=True)
        raise
    return attachments


def prepare_attachments(attachments: list[Path]):
    """Embed text attachments in the prompt and pass the rest to Copilot."""
    copilot_attachments = []
    text_attachments = []
    for attachment in attachments:
        content_type = mimetypes.guess_type(attachment.name)[0] or ""
        if content_type.startswith("text/") or attachment.suffix.lower() in {
            ".csv",
            ".json",
            ".md",
            ".rst",
            ".toml",
            ".tsv",
            ".xml",
            ".yaml",
            ".yml",
        }:
            data = attachment.read_bytes()
            if len(data) > MAX_TEXT_ATTACHMENT_SIZE:
                raise LocalizedValueError(
                    "api.attachment.textTooLarge", {"name": attachment.name},
                )
            try:
                text = data.decode("utf-8").replace("\x00", "\\0")
                text_attachments.append(
                    f"\n\n--- File allegato: {attachment.name} ---\n"
                    f"{text}"
                )
            except UnicodeDecodeError as exc:
                raise LocalizedValueError(
                    "api.attachment.invalidUtf8", {"name": attachment.name},
                ) from exc
        else:
            copilot_attachments.append(attachment)
    return copilot_attachments, text_attachments


def init_db(connection=None):
    if connection is not None:
        return migrate_schema_1(connection, LOGGER)
    with closing(database.connect_db(DB_PATH)) as db, db:
        return migrate_schema_1(
            db, LOGGER, preserve_legacy_autoname=False,
        )


def migrate_database():
    schema_version = apply_migrations(
        DB_PATH, [
            lambda db: migrate_schema_1(db, LOGGER),
            migrate_schema_2,
            migrate_schema_3,
            migrate_schema_4,
            migrate_schema_5,
            migrate_schema_6,
            migrate_schema_7,
            migrate_schema_8,
            migrate_schema_9,
            migrate_schema_10,
        ],
    )
    startup_recovery(
        DB_PATH,
        owner_pid=os.getpid(),
        owner_instance=SERVICE_INSTANCE_ID,
        process_exists=process_exists,
        logger=LOGGER,
    )
    return schema_version


def load_log_level():
    return LOGGING_SERVICE.load_level(get_db())


def usage_statistics_service():
    return COMPONENTS["bureau.usage_statistics"]





def statistics_timezone():
    return usage_statistics_service().statistics_timezone()


def current_statistics_month(tz):
    return usage_statistics_service().current_statistics_month(tz)


def validate_statistics_month(value, tz):
    return usage_statistics_service().validate_statistics_month(value, tz)


def ai_credits_from_nano_aiu(value):
    return usage_statistics_service().ai_credits_from_nano_aiu(value)


def local_statistics(month, force_refresh=False):
    return usage_statistics_service().local_statistics(
        month, force_refresh=force_refresh,
    )


def read_session_metadata(path):
    return copilot_history.read_session_metadata(path, logger=LOGGER)


def capture_rewind_usage_exclusions(session_id, boundary_timestamp):
    return usage_statistics_service().capture_rewind_usage_exclusions(
        session_id, boundary_timestamp,
    )


def attach_message_usage(session_id, messages):
    return usage_statistics_service().attach_message_usage(session_id, messages)


def latest_message_usage(session_id):
    chat = read_native_chat(session_id)
    if chat is None:
        return None
    return usage_statistics_service().latest_message_usage(chat["messages"])


def mark_auto_model_response(db, chat_id, message_ts):
    if message_ts:
        message_ts = normalized_event_timestamp(message_ts)
        if message_ts in auto_model_response_timestamps(db, chat_id):
            return
        db.execute(
            "INSERT OR IGNORE INTO auto_model_responses (chat_id, message_ts) "
            "VALUES (?, ?)",
            (chat_id, message_ts),
        )


def auto_model_response_timestamps(db, chat_id):
    return {
        normalized_event_timestamp(row["message_ts"])
        for row in db.execute(
            "SELECT message_ts FROM auto_model_responses WHERE chat_id = ?",
            (chat_id,),
        )
    }


def is_auto_model_response(db, chat_id, message_ts):
    if not message_ts:
        return False
    return normalized_event_timestamp(message_ts) in auto_model_response_timestamps(
        db, chat_id
    )


def history_language():
    if DATABASE_SCOPE.active():
        return LOCALE_SERVICE.instance_language(get_db())
    with DATABASE_SCOPE.open():
        return LOCALE_SERVICE.instance_language(get_db())


def read_native_chat(session_id, include_messages=True):
    language = history_language()
    return copilot_history.read_native_chat(
        session_id, include_messages, session_state=SESSION_STATE_DIR, logger=LOGGER,
        generated_images=GENERATED_IMAGES,
        attach_message_usage=attach_message_usage,
        translate=LOCALE_SERVICE.translator(language),
    )


def sdk_history_messages(session_id, events=None):
    if events is None:
        manager = copilot_operations(chat_provider(get_db(), session_id))
        events = run_sdk_operation(
            lambda: manager.get_session_events(session_id),
            timeout=60,
        )
    language = history_language()
    return copilot_history.sdk_history_messages(
        session_id, events, session_state=SESSION_STATE_DIR, logger=LOGGER,
        generated_images=GENERATED_IMAGES,
        attach_message_usage=attach_message_usage,
        translate=LOCALE_SERVICE.translator(language),
    )


def attach_expired_interaction_status(db, chat_id, messages):
    expired_ids = set()
    for row in db.execute(
        "SELECT sdk_message_id, result FROM chat_jobs "
        "WHERE chat_id = ? AND status = 'error' AND sdk_message_id IS NOT NULL "
        "AND EXISTS (SELECT 1 FROM job_interactions "
        "WHERE job_interactions.job_id = chat_jobs.id AND status = 'expired')",
        (chat_id,),
    ):
        try:
            result = json.loads(row["result"])
        except (TypeError, json.JSONDecodeError):
            LOGGER.warning("Risultato job non valido per la chat %s", chat_id)
            continue
        if isinstance(result, dict):
            error = result.get("error")
            if (
                error == "Richiesta scaduta: elaborazione SDK interrotta"
                or isinstance(error, dict)
                and error.get("$bureau_message") == "provider.copilot.interaction.expired"
            ):
                expired_ids.add(row["sdk_message_id"])
    language = LOCALE_SERVICE.instance_language(db)
    current_message_id = None
    for message in messages:
        if message["role"] == "user":
            current_message_id = message.get("message_id")
        elif message.get("status_kind") == "abort":
            if (message.get("abort_reason") == "user_initiated"
                    and current_message_id in expired_ids):
                message["content"] = LOCALE_SERVICE.translate(
                    "provider.copilot.history.interactionExpired", language,
                    {"content": message["content"]},
                )
            current_message_id = None


def native_sessions():
    sessions = []
    metadata = run_sdk_operation(sdk_manager.list_sessions)
    session_ids = {
        item.session_id for item in metadata
        if not item.is_remote and valid_session_id(item.session_id)
    }
    session_dirs = [SESSION_STATE_DIR / session_id for session_id in session_ids]
    db = get_db()
    cached = {
        row["session_id"]: row
        for row in db.execute("SELECT * FROM native_session_cache")
    }
    seen = set()
    for session_dir in session_dirs:
        if not session_dir.is_dir():
            continue
        session_id = session_dir.name
        if not valid_session_id(session_id):
            continue
        try:
            if session_dir.resolve().parent != SESSION_STATE_DIR.resolve():
                continue
        except (OSError, RuntimeError):
            continue
        seen.add(session_id)
        events_path = session_dir / "events.jsonl"
        workspace_path = session_dir / "workspace.yaml"
        try:
            events_stat = events_path.stat()
        except FileNotFoundError:
            if session_id in cached:
                db.execute(
                    "DELETE FROM native_session_cache WHERE session_id = ?", (session_id,)
                )
            continue
        except OSError as exc:
            LOGGER.warning("Impossibile verificare la sessione Copilot %s: %s",
                               session_id, exc)
            continue
        if not events_path.is_file():
            if session_id in cached:
                db.execute(
                    "DELETE FROM native_session_cache WHERE session_id = ?", (session_id,)
                )
            continue
        try:
            workspace_stat = workspace_path.stat()
        except FileNotFoundError:
            workspace_stat = None
        except OSError as exc:
            LOGGER.warning("Impossibile verificare i metadati Copilot %s: %s",
                               session_id, exc)
            continue
        if workspace_stat is None:
            workspace_mtime_ns, workspace_size = 0, 0
        else:
            workspace_mtime_ns = workspace_stat.st_mtime_ns
            workspace_size = workspace_stat.st_size
        existing = cached.get(session_id)
        signature_matches = (
            existing is not None
            and existing["events_mtime_ns"] == events_stat.st_mtime_ns
            and existing["events_size"] == events_stat.st_size
            and existing["workspace_mtime_ns"] == workspace_mtime_ns
            and existing["workspace_size"] == workspace_size
        )
        chat = None
        if signature_matches:
            try:
                chat = json.loads(existing["summary"])
                if (
                    not isinstance(chat, dict)
                    or chat.get("id") != session_id
                    or not isinstance(chat.get("created_at"), str)
                    or not isinstance(chat.get("title"), str)
                    or not isinstance(chat.get("last_message_at"), str)
                    or "cwd" not in chat
                ):
                    chat = None
            except (json.JSONDecodeError, TypeError):
                chat = None
        if chat is None:
            chat = read_native_chat(session_id, include_messages=False)
            if chat is not None:
                try:
                    current_events_stat = events_path.stat()
                except FileNotFoundError:
                    continue
                except OSError:
                    continue
                try:
                    current_workspace_stat = workspace_path.stat()
                except FileNotFoundError:
                    current_workspace_stat = None
                except OSError:
                    continue
                if (
                    current_events_stat.st_mtime_ns != events_stat.st_mtime_ns
                    or current_events_stat.st_size != events_stat.st_size
                    or (current_workspace_stat.st_mtime_ns if current_workspace_stat else 0)
                    != workspace_mtime_ns
                    or (current_workspace_stat.st_size if current_workspace_stat else 0)
                    != workspace_size
                ):
                    continue
                db.execute(
                    """INSERT INTO native_session_cache
                       (session_id, events_mtime_ns, events_size,
                        workspace_mtime_ns, workspace_size, summary)
                       VALUES (?, ?, ?, ?, ?, ?)
                       ON CONFLICT(session_id) DO UPDATE SET
                         events_mtime_ns = excluded.events_mtime_ns,
                         events_size = excluded.events_size,
                         workspace_mtime_ns = excluded.workspace_mtime_ns,
                         workspace_size = excluded.workspace_size,
                         summary = excluded.summary""",
                    (session_id, events_stat.st_mtime_ns, events_stat.st_size,
                     workspace_mtime_ns, workspace_size, json.dumps(chat)),
                )
        if chat:
            sessions.append(chat)
        elif existing is not None:
            db.execute(
                "DELETE FROM native_session_cache WHERE session_id = ?", (session_id,)
            )
    for session_id in cached.keys() - seen:
        db.execute(
            "DELETE FROM native_session_cache WHERE session_id = ?", (session_id,)
        )
    sessions.sort(key=lambda chat: chat["created_at"], reverse=True)
    return sessions


def ensure_chat_import(db, chat):
    first_model = chat["first_model"] or None
    inserted = db.execute(
        "INSERT OR IGNORE INTO chats (id, title, created_at, model, provider, permissions, mode) "
        "VALUES (?, 'Sessione Copilot', ?, ?, 'copilot', '[\"all\"]', 'agent')",
        (chat["id"], chat["created_at"], first_model),
    )
    if inserted.rowcount:
        return True
    if first_model:
        updated = db.execute(
            "UPDATE chats SET model = ? WHERE id = ? AND model IS NULL",
            (first_model, chat["id"]),
        )
        return updated.rowcount > 0
    return False


def chat_rows_by_ids(db, chat_ids):
    rows = {}
    chat_ids = list(dict.fromkeys(chat_ids))
    for offset in range(0, len(chat_ids), 900):
        batch = chat_ids[offset:offset + 900]
        placeholders = ",".join("?" for _ in batch)
        for row in db.execute(
            f"SELECT * FROM chats WHERE id IN ({placeholders})", batch,
        ):
            rows[row["id"]] = dict(row)
    return rows


def write_session_name(session_id, title, user_named=False):
    return copilot_history.write_session_name(
        session_id, title, user_named, session_state=SESSION_STATE_DIR,
    )


def has_direct_chat_stream(chat_id):
    return job_runtime_service().has_direct_stream(chat_id)


def create_copilot_provider():
    connection = CopilotConnection(
        profile=lambda: COPILOT_DIR, command=lambda: COPILOT_BIN, logger=LOGGER,
        host=ASYNC_HOST,
    )
    return CopilotProvider(
        lambda: connection,
        CopilotServices(
            context=DATABASE_SCOPE.open, get_db=lambda: get_db(),
            job_id=lambda: None,
            logger=LOGGER,
            notify=lambda *args: web_push_service().schedule_event(*args),
            session_state=lambda: SESSION_STATE_DIR,
            generated_images=GENERATED_IMAGES,
            has_direct_stream=has_direct_chat_stream,
            credits=ai_credits_from_nano_aiu,
            timeout=TIMEOUT_SECONDS, human_request_timeout=HUMAN_REQUEST_TIMEOUT,
            human_job_timeout=HUMAN_JOB_TIMEOUT, interaction_text_limit=INTERACTION_TEXT_LIMIT,
            run_db=lambda operation: database.run_async(DB_PATH, operation),
        ),
    )


if provider_is_loaded("copilot"):
    sdk_manager = create_copilot_provider()
    copilot_provider = sdk_manager
else:
    sdk_manager = None
    copilot_provider = None


def chat_provider(db, chat_id):
    row = db.execute("SELECT provider FROM chats WHERE id = ?", (chat_id,)).fetchone()
    return row["provider"] if row else "copilot"


def copilot_operations(provider):
    return provider_runtime_container().runtime_for("sdk")


def chat_copilot_operations(chat_id):
    return copilot_operations(chat_provider(get_db(), chat_id))


def run_sdk_operation(operation, timeout=30, runner="sdk"):
    sdk_manager = provider_runtime_container().runtime_for(runner)
    return sdk_manager.run(operation, timeout=timeout)


def copilot_available():
    return bool(shutil.which(COPILOT_BIN) or Path(COPILOT_BIN).is_file())


def create_copilot_adapter():
    return CopilotBureauAdapter(
        manager=lambda: sdk_manager,
        available=lambda: copilot_available(),
        native_sessions=lambda: native_sessions(),
        read_native_chat=lambda *args, **kwargs: read_native_chat(*args, **kwargs),
        sdk_history_messages=lambda *args, **kwargs: sdk_history_messages(*args, **kwargs),
        chat_rows_by_ids=lambda db, ids: chat_rows_by_ids(db, ids),
        session_store_db=CONFIG.copilot_dir / "session-store.db",
        bureau_database_path=CONFIG.db_path,
        message_timestamp=message_timestamp,
        has_database_scope=DATABASE_SCOPE.active,
        nonnegative_number=nonnegative_number,
        ensure_chat_import=lambda db, chat: ensure_chat_import(db, chat),
        get_db=lambda: get_db(),
        run_sdk=lambda operation, timeout=30: run_sdk_operation(operation, timeout),
        session_state=lambda: SESSION_STATE_DIR,
        session_is_running=lambda path: session_is_running(path),
        read_session_metadata=lambda path: read_session_metadata(path),
        attach_expired_interaction_status=lambda db, chat_id, messages:
            attach_expired_interaction_status(db, chat_id, messages),
        auto_model_response_timestamps=lambda db, chat_id:
            auto_model_response_timestamps(db, chat_id),
        valid_session=lambda session_id: valid_session_id(session_id),
        write_session_name=lambda *args, **kwargs: write_session_name(*args, **kwargs),
        logger=LOGGER,
        session_yaml_string=session_yaml_string,
        normalized_event_timestamp=normalized_event_timestamp,
        dispatch_stream=lambda provider, *args, **kwargs:
            run_copilot_stream(*args, **kwargs),
        dispatch_stream_async=lambda provider, *args, **kwargs:
            run_copilot_stream_async(*args, **kwargs),
        copilot_bin=COPILOT_BIN,
        package_version=lambda package: version(package),
        run_process=lambda *args, **kwargs: subprocess.run(*args, **kwargs),
    )


if provider_is_loaded("copilot"):
    PROVIDER_REGISTRY.register_adapter("copilot", create_copilot_adapter())


def copilot_cli_version():
    module = PROVIDER_REGISTRY.module("copilot")
    return module.cli_version() if module else None


def sdk_status():
    module = PROVIDER_REGISTRY.module("copilot")
    if module is None:
        return None, localized_message("api.statistics.copilotUnavailable")
    return module.sdk_status(cli_version=lambda: copilot_cli_version())


def sdk_availability_error():
    return sdk_status()[1]


def provider_status_service():
    service = COMPONENTS.get("bureau.provider_status")
    if service is None:
        service = ProviderStatusService(
            codex_available=lambda: codex_available(),
            codex_bin=lambda: CODEX_BIN,
            run_process=lambda *args, **kwargs: subprocess.run(*args, **kwargs),
            provider_registry=lambda: PROVIDER_REGISTRY,
            logger=LOGGER,
            package_version=lambda name: package_version(name),
            sdk_status=lambda: sdk_status(),
            claude_status=lambda: claude_status(),
            claude_auth_status=lambda: claude_auth_status(),
            api_key_configured=lambda: bool(
                CONFIG.environment.get("ANTHROPIC_API_KEY"),
            ),
            service_revision=SERVICE_REVISION,
            service_revision_date=SERVICE_REVISION_DATE,
        )
        COMPONENTS["bureau.provider_status"] = service
    return service


@route("/api/copilot/auto-tiers", methods=["GET"])
def copilot_auto_tiers():
    service = COMPONENTS.get("bureau.copilot_auto_tiers")
    if service is None:
        service = CopilotAutoTierService(
            sdk_availability_error=sdk_availability_error,
            provider_registry=PROVIDER_REGISTRY,
            logger=LOGGER,
        )
        COMPONENTS["bureau.copilot_auto_tiers"] = service
    result, status = service.list_tiers()
    response = jsonify(result)
    response.status_code = status
    if status == 200:
        response.headers["Cache-Control"] = "private, no-store"
    return response


def stop_sdk_and_exit(code):
    app.state.request_shutdown(code)


def shutdown_runtime():
    root_access = COMPONENTS.get("bureau.root_access")
    if root_access is not None:
        root_access.shutdown()
    search = COMPONENTS.get("bureau.chat_search")
    if search is not None:
        search.close()
    try:
        jobs = COMPONENTS.get("bureau.jobs")
        if jobs is not None:
            jobs.close()
    finally:
        JOB_EVENT_HUB.close()
        try:
            registry = globals().get("PROVIDER_REGISTRY")
            if registry is not None:
                registry.close_adapters()
        finally:
            try:
                # Closed adapters have already failed any history read in progress.
                if search is not None:
                    search.join()
                push = COMPONENTS.get("bureau.web_push")
                if push is not None:
                    push.executor.shutdown(wait=True)
            finally:
                ASYNC_HOST.close()


@route("/api/codex/settings")
def codex_settings():
    response = jsonify(provider_status_service().codex_settings())
    response.headers["Cache-Control"] = "private, no-store"
    return response


def claude_auth_status():
    """Claude Code login status read from the CLI without sending prompts."""
    command = CLAUDE_BIN
    if command is None:
        from claude_agent_sdk import __file__ as sdk_file

        bundled = Path(sdk_file).parent / "_bundled" / ("claude.exe" if sys.platform == "win32" else "claude")
        command = str(bundled) if bundled.is_file() else shutil.which("claude")
    if command is None:
        return None, localized_message("provider.claude.status.cliMissing")
    try:
        result = subprocess.run([command, "auth", "status"], capture_output=True,
                                text=True, encoding="utf-8", timeout=20)
        status = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        LOGGER.exception("Impossibile leggere lo stato del login Claude")
        return None, localized_message("provider.claude.status.authUnreadable")
    if not isinstance(status, dict):
        return None, localized_message("provider.claude.status.authInvalid")
    return {key: status.get(key) for key in ("loggedIn", "authMethod", "apiProvider")}, None


@route("/api/claude/settings", methods=["GET"])
def claude_settings():
    response = jsonify(provider_status_service().claude_settings())
    response.headers["Cache-Control"] = "private, no-store"
    return response


def claude_browser_enabled(db):
    return SETTINGS_SERVICE.get(db, "claude_browser", "0") == "1"


def claude_suggestions_enabled(db):
    return SETTINGS_SERVICE.get(db, "claude_suggestions", "1") == "1"


def claude_toggle_response(key, enabled):
    db = get_db()
    if request.method == "PUT":
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or type(data.get("enabled")) is not bool:
            return localized_api_error("settings.claudeToggle.invalid", 400)
        SETTINGS_SERVICE.set(db, key, "1" if data["enabled"] else "0")
    response = jsonify({"enabled": enabled(db)})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/claude/browser", methods=["GET", "PUT"])
def claude_browser_settings():
    return claude_toggle_response("claude_browser", claude_browser_enabled)


@route("/api/claude/suggestions", methods=["GET", "PUT"])
def claude_suggestions_settings():
    return claude_toggle_response("claude_suggestions", claude_suggestions_enabled)


def package_version(package_name):
    return VERSION_SERVICE.package_version(package_name)


def load_version_compatibility():
    return VERSION_SERVICE.load_compatibility()


def read_constraint_version(package_name):
    return VERSION_SERVICE.read_constraint_version(package_name)


def compare_component_versions(installed, verified, error=None):
    return VERSION_SERVICE.compare(installed, verified, error)


def claude_cli_command():
    if CLAUDE_BIN:
        return CLAUDE_BIN
    try:
        claude_distribution = distribution("claude-agent-sdk")
    except PackageNotFoundError:
        return shutil.which("claude")
    bundled = Path(claude_distribution.locate_file(
        Path("claude_agent_sdk") / "_bundled" / (
            "claude.exe" if sys.platform == "win32" else "claude"
        ),
    ))
    return str(bundled) if bundled.is_file() else shutil.which("claude")


def detect_cli_version(command, *options):
    return VERSION_SERVICE.detect_cli_version(command, *options)


@route("/api/versions", methods=["GET"])
def component_versions():
    try:
        active_providers = {
            provider_id for provider_id in PROVIDER_REGISTRY.ids()
            if PROVIDER_REGISTRY.module(provider_id) is not None
        }
        # Copilot usa lo stesso flag dell'SDK, evitando l'aggiornamento automatico.
        cli_commands = {
            "copilot": (
                (COPILOT_BIN, "--no-auto-update")
                if "copilot" in active_providers else None
            ),
            "claude": (
                (claude_cli_command(),)
                if "claude" in active_providers else None
            ),
            "codex": (CODEX_BIN,) if "codex" in active_providers else None,
            "agy": (
                (ANTIGRAVITY_BIN,)
                if "antigravity" in active_providers else None
            ),
        }
        result = VERSION_SERVICE.components(
            cli_commands,
            ("microsoft-copilot-sdk", "claude-agent-sdk"),
            lambda: get_db().execute(
                "PRAGMA user_version",
            ).fetchone()[0],
            active_providers=active_providers,
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        LOGGER.exception("Impossibile leggere le versioni verificate")
        response = jsonify({
            "error": LOCALE_SERVICE.translate(
                "api.versions.unavailable",
                current_language(),
                {"detail": str(exc)},
            ),
        })
        response.status_code = 503
        response.headers["Cache-Control"] = "private, no-store"
        return response
    response = jsonify(result)
    response.headers["Cache-Control"] = "private, no-store"
    return response


def authorize(connection):
    open_paths = {
        "/login", "/api/login", "/login.html", "/login.css", "/login.js",
        "/api/locales", "/i18n-bootstrap.js",
        "/manifest.webmanifest", "/pwa.js", "/service-worker.js",
        "/icon-180.png", "/icon-192.png", "/icon-512.png",
        "/icon-maskable-512.png",
    }
    path = connection.url.path
    secure_transfer = (
        path in {"/api/chat-transfers", "/api/chat-transfers/test"}
        and connection.url.scheme == "https"
    )
    connection.session.mark_accessed()
    if path not in open_paths and not secure_transfer and not connection.session.get("authenticated"):
        if path.startswith("/api/"):
            return {"error": localized_message("api.auth.unauthenticated")}, 401
        return RedirectResponse("/login.html", status_code=302)
    error = mutation_request_error(
        connection.method, path, connection.headers,
        connection.headers.get("host") or connection.url.netloc,
    )
    if error:
        return {"error": error}, 403
    return None


def chat_transfer_token_ready():
    return CHAT_TRANSFER_SERVICE.token_ready()


def chat_transfer_authorized():
    return CHAT_TRANSFER_SERVICE.authorized(request.headers)


def normalize_chat_transfer_host(value):
    return CHAT_TRANSFER_SERVICE.normalize_host(value)


def protect_service_update():
    if (not session.get("authenticated")
            or request.method not in {"POST", "PUT", "PATCH", "DELETE"}
            or request.path in {"/api/service/update", "/api/service/restart",
                                "/api/login", "/api/logout"}):
        return None
    with service_control_service().restart_lock:
        if service_control_service().update_active:
            return localized_api_error("service.update.active", 503)
        service_control_service().active_mutations += 1
        request_state.service_mutation_active = True
    return None


def finish_service_mutation():
    if getattr(request_state, "service_mutation_active", False):
        with service_control_service().restart_lock:
            service_control_service().active_mutations -= 1


def protect_chat_job():
    if not session.get("authenticated") or request.method != "POST":
        return None
    if request.path not in {
        "/api/chat/stream", "/api/chat/plan/approve",
        "/api/chat/plan/cancel",
    }:
        return None
    if service_control_service().restarting:
        return localized_api_error("service.restarting", 503)
    data = (request.get_json(silent=True) if request.is_json else request.form) or {}
    if data.get("async") in (True, "true"):
        job_id = data.get("request_id")
        if not valid_session_id(job_id):
            return localized_api_error("job.request.invalidId", 400)
        row = get_db().execute("SELECT chat_id FROM chat_jobs WHERE id = ?", (job_id,)).fetchone()
        if row:
            session["copilot_session_id"] = row["chat_id"]
            return jsonify({"job_id": job_id, "chat_id": row["chat_id"]}), 202
    chat_id = data.get("chat_id") or session.get("copilot_session_id")
    if chat_id and running_chat_job(chat_id):
        return localized_api_error(
            "job.chat.alreadyRunning", 409, extra={"chat_id": chat_id},
        )


def chat_working_directory(db, chat_id):
    row = db.execute(
        "SELECT working_directory FROM chats WHERE id = ?", (chat_id,)
    ).fetchone()
    configured = row["working_directory"] if row else None
    if configured:
        return configured
    session_dir = SESSION_STATE_DIR / chat_id
    metadata = read_session_metadata(session_dir) if session_dir.is_dir() else {}
    return metadata.get("cwd") or str(Path.cwd())


def request_chat_id():
    if request.view_args and request.view_args.get("chat_id"):
        return request.view_args["chat_id"]
    if request.path.startswith("/api/chat/jobs/"):
        job_id = (request.view_args or {}).get("job_id")
        row = (get_db().execute(
            "SELECT chat_id FROM chat_jobs WHERE id = ?", (job_id,)
        ).fetchone() if job_id else None)
        if row:
            return row["chat_id"]
    if request.path in {
        "/api/chat/stream", "/api/chat/plan/approve",
        "/api/chat/plan/cancel",
    }:
        data = (request.get_json(silent=True) if request.is_json else request.form) or {}
        if "chat_id" in data:
            return data.get("chat_id") or None
        return session.get("copilot_session_id")
    if request.path == "/api/command":
        return session.get("copilot_session_id")
    return None


def protect_session_mutations():
    if not session.get("authenticated") or request.method not in {
        "POST", "PUT", "PATCH", "DELETE",
    }:
        return None
    chat_id = request_chat_id()
    if not chat_id:
        return None
    lock = job_runtime_service().operation_lock(chat_id)
    lock.acquire()
    request_state.chat_operation_lock = lock
    if request.path != f"/api/chats/{chat_id}/rewind":
        active = get_db().execute(
            "SELECT request_id FROM chat_rewind_operations WHERE chat_id = ? "
            "AND status IN ('prepared', 'running', 'uncertain') LIMIT 1",
            (chat_id,),
        ).fetchone()
        if active:
            return localized_api_error(
                "rewind.sessionBlocked", 409,
                extra={"request_id": active["request_id"]},
            )
    if request.path == "/api/command":
        data = request.get_json(silent=True) or {}
        command_text = data.get("command")
        if isinstance(command_text, str):
            parts = command_text.strip().split()
            mutating_git = (
                len(parts) >= 2 and parts[0].lower() == "/git"
                and (
                    parts[1].lower() in {"commit", "pull", "push", "release"}
                    or (parts[1].lower() == "branch" and len(parts) >= 3
                        and parts[2].lower() in {"create", "switch", "delete"})
                )
            )
            if mutating_git:
                db = get_db()
                repo_key = GIT_SERVICE.repository_operation_key(
                    GIT_SERVICE.chat_working_directory(db, chat_id, SESSION_STATE_DIR)
                )
                repo_lock = GIT_SERVICE.repository_operation_lock(repo_key)
                repo_lock.acquire()
                request_state.repository_operation_lock = repo_lock
                if GIT_SERVICE.active_rewind_in_repository(
                    db, repo_key, SESSION_STATE_DIR, exclude_chat=chat_id,
                ):
                    return localized_api_error("rewind.repositoryBlocked", 409)
    return None


def release_session_mutation_locks():
    repo_lock = getattr(request_state, "repository_operation_lock", None)
    try:
        if repo_lock:
            repo_lock.release()
    finally:
        chat_lock = getattr(request_state, "chat_operation_lock", None)
        if chat_lock:
            chat_lock.release()


def running_chat_job(chat_id):
    return job_runtime_service().running_job(get_db(), chat_id, refresh_job)


def refresh_job(job_id):
    return job_runtime_service().refresh_job(get_db(), job_id)


def cleanup_job_files(attachments):
    for attachment in attachments:
        attachment.unlink(missing_ok=True)


def start_chat_job(data, chat_id, events, attachments=(), args=()):
    return job_runtime_service().start_chat_job(
        data, chat_id, events, attachments, args,
    )


def launch_chat_job_worker(job_id, chat_id, events, attachments=(), args=(), queue_id=None):
    return job_runtime_service().launch_worker(
        job_id, chat_id, events, attachments, args, queue_id,
    )


def create_chat_job(data, chat_id, events, attachments, args):
    return job_runtime_service().create_chat_job(
        data, chat_id, events, attachments, args,
    )


def dispatch_next_queued_chat(chat_id):
    return job_runtime_service().dispatch_next_queued_chat(chat_id)


def chat_queue_payload(row):
    return job_runtime_service().queue_payload(row)


@route("/api/chats/<chat_id>/queue", methods=["GET", "POST"])
def chat_queue(chat_id):
    service = job_runtime_service()
    if request.method == "GET":
        return service.list_queue(chat_id)
    return service.enqueue(chat_id, request.get_json(silent=True))


@route("/api/chats/<chat_id>/queue/<item_id>/cancel", methods=["POST"])
def cancel_queued_chat(chat_id, item_id):
    return job_runtime_service().cancel_queue_item(chat_id, item_id)


@route("/api/chats/<chat_id>/queue/<item_id>/resume", methods=["POST"])
def resume_queued_chat(chat_id, item_id):
    return job_runtime_service().resume_queue_item(chat_id, item_id)


@route("/api/chat/jobs/<job_id>")
def get_chat_job(job_id):
    response = job_runtime_service().job_response(job_id)
    if isinstance(response, ServicePayload):
        data = response.data
        data["result"] = localized_job_result(
            data.get("result"), current_language(get_db()),
        )
    return response


def localized_job_result(result, language):
    if not isinstance(result, dict):
        return result
    result = dict(result)
    result.pop("_bureau_localize_error", None)
    key = result.pop("error_key", None)
    parameters = result.pop("error_params", {})
    if key:
        result["error"] = LOCALE_SERVICE.translate(key, language, parameters)
    elif (
        result.get("code") == "job.failed"
        and result.get("error") == (
            "elaborazione interrotta dal riavvio del server; "
            "controlla la cronologia prima di riprovare"
        )
    ):
        result["error"] = LOCALE_SERVICE.translate("job.interrupted", language)
    return result


def localized_job_event(data):
    payload = dict(data)
    payload["result"] = localized_job_result(
        payload.get("result"), current_language(get_db(), ""),
    )
    return payload


def snapshot_running_jobs():
    with DATABASE_SCOPE.open():
        db = get_db()
        job_ids = [
            row["id"] for row in db.execute(
                "SELECT id FROM chat_jobs WHERE status = 'running' "
                "ORDER BY rowid",
            )
        ]
        jobs = []
        for job_id in job_ids:
            response = job_runtime_service().job_response(job_id)
            if isinstance(response, ServicePayload):
                jobs.append(localized_job_event(response.data))
        return {
            "jobs": jobs,
            "chat_revision": CHAT_TRANSFER_SERVICE.revision(db),
        }


@route("/api/chat/events")
def chat_job_events():
    async def snapshot():
        return await anyio.to_thread.run_sync(snapshot_running_jobs)

    response = EventStream(
        JOB_EVENT_HUB.stream(
            snapshot, request.headers.get("last-event-id"),
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "private, no-cache, no-store",
            "X-Accel-Buffering": "no",
            "Content-Encoding": "identity",
        },
    )
    return response


@route("/api/chat/jobs/<job_id>/interactions/<interaction_id>/resolve", methods=["POST"])
def resolve_interaction(job_id, interaction_id):
    saved_attachments = []
    try:
        if request.mimetype == "multipart/form-data":
            try:
                decision = json.loads(request.form.get("decision", ""))
            except json.JSONDecodeError:
                return ServicePayload({
                    "error": localized_message("api.invalidJson"),
                }), 400
            uploaded = request.files("files")
            try:
                saved_attachments = save_attachments(uploaded)
                images = []
                for uploaded_file, path in zip(uploaded, saved_attachments):
                    mime_type = IMAGE_TYPES.get(path.suffix.lower())
                    if mime_type is None:
                        return ServicePayload({
                            "error": localized_message(
                                "api.interaction.attachmentsUnsupported",
                            ),
                        }), 400
                    filename = Path(uploaded_file.filename.replace("\\", "/")).name
                    images.append({
                        "type": "image",
                        "data": path.read_bytes(),
                        "mimeType": mime_type,
                        "displayName": filename[:255] or "image",
                    })
            except LocalizedValueError as error:
                return ServicePayload({"error": error.message}), 400
            except OSError:
                LOGGER.exception("Impossibile leggere l'allegato della risposta")
                return ServicePayload({
                    "error": localized_message("api.chat.attachmentSaveFailed"),
                }), 500
            return job_runtime_service().resolve_interaction_request(
                job_id, interaction_id, decision, images,
            )
        return job_runtime_service().resolve_interaction_request(
            job_id, interaction_id, request.get_json(silent=True),
        )
    finally:
        cleanup_job_files(saved_attachments)


@route("/api/chat/jobs/<job_id>/abort", methods=["POST"])
def abort_chat_job(job_id):
    return job_runtime_service().abort_job(job_id)


@route("/api/chat/jobs/<job_id>/steer", methods=["POST"])
def steer_chat_job(job_id):
    return job_runtime_service().steer_job(
        job_id, request.get_json(silent=True),
    )


def legacy_image_response_suffix(chat_id):
    return copilot_history.legacy_image_response_suffix(chat_id, SESSION_STATE_DIR)


def chat_args(chat_id, is_new, model, permissions, attachments, tools, servers,
              plan, working_directory=None,
              mode="agent", auto_tier=None, reasoning_effort=None):
    mcp_servers = {}
    if permissions and not plan:
        for row in servers:
            config = json.loads(row["config_json"])
            mcp_servers[row["name"]] = (
                config if config.get("type") == "http"
                else {"type": "local", "tools": ["*"], **config}
            )
    return SdkChatRequest(
        chat_id, is_new, model, tuple(permissions), tuple(attachments), tuple(tools),
        mcp_servers,
        plan, working_directory, mode=mode, auto_tier=auto_tier,
        reasoning_effort=reasoning_effort,
    )


def sse(event):
    payload = dict(event)
    localize_error = payload.pop("_bureau_localize_error", False)
    if localize_error:
        payload["_bureau_localize_error"] = True
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def localize_sse_events(events, language):
    async with aclosing(events):
        async for event in events:
            if not isinstance(event, str) or not event.startswith("data: "):
                yield event
                continue
            try:
                payload = json.loads(event.removeprefix("data: ").strip())
            except json.JSONDecodeError:
                yield event
                continue
            if not isinstance(payload, dict):
                yield event
                continue
            localize_error = payload.pop("_bureau_localize_error", False)
            localize_title = payload.pop("_bureau_localize_title", False)
            if localize_error:
                message = payload.get("error")
                if not isinstance(message, dict) or set(message) != {
                    "$bureau_message", "parameters",
                }:
                    raise ValueError("messaggio SSE localizzato non valido")
                payload = localize_error_fields(
                    payload, lambda key, parameters: LOCALE_SERVICE.translate(
                        key, language, parameters,
                    ),
                )
            if localize_title:
                title = payload.get("title")
                if not isinstance(title, dict) or set(title) != {
                    "$bureau_message", "parameters",
                }:
                    raise ValueError("titolo SSE localizzato non valido")
                payload["title"] = LOCALE_SERVICE.translate(
                    title["$bureau_message"], language, title["parameters"],
                )
            if not localize_error and not localize_title:
                yield event
                continue
            yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def dispatch_copilot_stream(provider, args, prompt, chat_id, model, plan, attachments,
                            *, auto_model=False):
    return run_copilot_stream_async(
        args, prompt, chat_id, model, plan, attachments,
        job_id=None, auto_model=auto_model,
    )


def run_copilot_stream(args, prompt, chat_id, model, plan, attachments,
                       auto_model=False):
    return modular_copilot_stream(
        args, prompt, chat_id, model, plan, attachments,
        manager=sdk_manager, run_db=lambda operation: database.run_async(DB_PATH, operation),
        mark_auto_model_response=mark_auto_model_response,
        latest_message_usage=latest_message_usage,
        cleanup_job_files=cleanup_job_files, sse=sse, logger=LOGGER,
        auto_model=auto_model,
        job_id=None,
    )


def run_copilot_stream_async(args, prompt, chat_id, model, plan, attachments,
                             *, job_id, auto_model=False):
    return modular_copilot_stream_async(
        args, prompt, chat_id, model, plan, attachments,
        manager=sdk_manager, run_db=lambda operation: database.run_async(DB_PATH, operation),
        mark_auto_model_response=mark_auto_model_response,
        latest_message_usage=latest_message_usage,
        cleanup_job_files=cleanup_job_files, sse=sse, logger=LOGGER,
        auto_model=auto_model, job_id=job_id,
    )


def codex_available():
    return bool(shutil.which(CODEX_BIN) or Path(CODEX_BIN).is_file())


def codex_thread_options(mode, cwd, model="auto"):
    return codex_build_options(mode, cwd, model)


def question_notification(chat_id, interaction_id):
    with DATABASE_SCOPE.open():
        web_push_service().schedule_event("question", chat_id, interaction_id)


if provider_is_loaded("codex"):
    class CodexManager(CodexRuntime):
        def __init__(self):
            super().__init__(
                command=lambda: CODEX_BIN,
                home=lambda: CODEX_HOME,
                generated_images=GENERATED_IMAGES,
                available=lambda: codex_available(),
                thread_options=lambda *args: codex_thread_options(*args),
                logger=LOGGER,
                run_db=lambda operation: database.run_async(DB_PATH, operation),
                notify=question_notification,
                publish=lambda job_id: COMPONENTS["bureau.jobs"].schedule_job_update(job_id),
                human_request_timeout=HUMAN_REQUEST_TIMEOUT,
                interaction_text_limit=INTERACTION_TEXT_LIMIT,
                abort_confirmation_timeout=ABORT_CONFIRMATION_TIMEOUT,
                human_job_timeout=HUMAN_JOB_TIMEOUT,
                host=ASYNC_HOST,
            )

    codex_manager = CodexManager()
else:
    codex_manager = None


def create_codex_provider():
    return CodexProvider(
        manager=lambda: codex_manager, available=lambda: codex_available(),
        chat_rows_by_ids=chat_rows_by_ids, get_db=get_db,
        get_job_id=lambda: None, sse=sse,
        logger=LOGGER, modes=CODEX_MODES, mode_permissions=CHAT_MODE_PERMISSIONS,
        image_types=IMAGE_TYPES,
        run_db=lambda operation: database.run_async(DB_PATH, operation),
    )


if provider_is_loaded("codex"):
    PROVIDER_REGISTRY.register_adapter("codex", create_codex_provider())






def create_antigravity_provider():
    return AntigravityProvider(
        command=lambda: ANTIGRAVITY_BIN, directory=lambda: ANTIGRAVITY_DIR,
        generated_images=GENERATED_IMAGES,
        available=lambda: bool(shutil.which(ANTIGRAVITY_BIN)
                               or Path(ANTIGRAVITY_BIN).is_file()),
        valid_session=valid_session_id,
        normalize_timestamp=normalized_event_timestamp,
        human_timeout=lambda: HUMAN_JOB_TIMEOUT, logger=LOGGER,
        get_db=get_db, get_job_id=lambda: None,
        sse=sse, chat_rows_by_ids=chat_rows_by_ids, host=ASYNC_HOST,
        run_db=lambda operation: database.run_async(DB_PATH, operation),
    )


if provider_is_loaded("antigravity"):
    PROVIDER_REGISTRY.register_adapter("antigravity", create_antigravity_provider())

def claude_status():
    module = PROVIDER_REGISTRY.module("claude")
    if module is None:
        return None, localized_message("provider.claude.status.moduleUnavailable")
    return module.sdk_status()


def claude_mcp_servers(rows):
    servers = {}
    for row in rows:
        config = json.loads(row["config_json"])
        if config.get("type") == "http":
            servers[row["name"]] = {"type": "http", "url": config["url"],
                                    "headers": config.get("headers", {})}
        else:
            servers[row["name"]] = {"type": "stdio", "command": config["command"],
                                    "args": config.get("args", []),
                                    "env": config.get("env", {})}
    return tuple(servers.items())


def claude_options(request):
    return claude_build_options(request, cli_bin=CLAUDE_BIN)

if provider_is_loaded("claude"):
    class ClaudeSdkManager(ClaudeRuntime):
        def __init__(self):
            super().__init__(
                cli_bin=lambda: CLAUDE_BIN,
                options=lambda request: claude_options(request),
                job_id=lambda: None,
                logger=LOGGER,
                model_cache_seconds=CLAUDE_MODEL_CACHE_SECONDS,
                host=ASYNC_HOST,
                run_db=lambda operation: database.run_async(DB_PATH, operation),
                notify=question_notification,
                publish=lambda job_id: COMPONENTS["bureau.jobs"].schedule_job_update(job_id),
                human_request_timeout=HUMAN_REQUEST_TIMEOUT,
                human_job_timeout=HUMAN_JOB_TIMEOUT,
                interaction_text_limit=INTERACTION_TEXT_LIMIT,
                share_file=SHARED_FILES.share,
                push_message=claude_push_message,
                publish_suggestion=lambda chat_id, text: JOB_EVENT_HUB.publish(
                    "suggestion", {"chat_id": chat_id, "text": text},
                ),
            )

    def claude_push_message(chat_id, message):
        with DATABASE_SCOPE.open():
            return web_push_service().schedule_message(chat_id, message)

    claude_manager = ClaudeSdkManager()
else:
    claude_manager = None

_antigravity_provider = PROVIDER_REGISTRY.module("antigravity")
provider_runtimes = {}
if sdk_manager is not None:
    provider_runtimes["sdk"] = sdk_manager
if claude_manager is not None:
    provider_runtimes["claude"] = claude_manager
if codex_manager is not None:
    provider_runtimes["codex"] = codex_manager
if _antigravity_provider is not None:
    provider_runtimes["antigravity"] = _antigravity_provider.runtime_manager
COMPONENTS["bureau.providers"] = ProviderRuntimeContainer(
    registry=PROVIDER_REGISTRY,
    runtimes=provider_runtimes,
    async_host=ASYNC_HOST,
)
COMPONENTS["bureau.jobs"] = JobRuntimeService(
    logger=LOGGER,
    process_exists=process_exists,
    provider_registry=provider_runtime_container().registry,
    runtime_for=provider_runtime_container().runtime_for,
    database_scope=DATABASE_SCOPE.open,
    get_db=get_db,
    human_job_timeout=HUMAN_JOB_TIMEOUT,
    interaction_text_limit=INTERACTION_TEXT_LIMIT,
    valid_session_id=valid_session_id,
    provider_disabled_error=lambda db, provider:
        provider_disabled_error(db, provider),
    chat_provider=chat_provider,
    copilot_providers=COPILOT_PROVIDERS,
    active_message_limit=ACTIVE_MESSAGE_LIMIT,
    queue_limit=CHAT_QUEUE_LIMIT,
    chat_args=lambda *args, **kwargs: chat_args(*args, **kwargs),
    selected_mcp_servers=lambda db, chat_id: selected_mcp_servers(db, chat_id),
    process_id=os.getpid(),
    dispatch_next_queued_chat=lambda chat_id:
        job_runtime_service().dispatch_next_queued_chat(chat_id),
    cleanup_job_files=cleanup_job_files,
    web_push_service=web_push_service,
    async_host=ASYNC_HOST,
    run_db=lambda operation: database.run_async(DB_PATH, operation),
    service_control=service_control_service,
    is_claude_request=lambda args: (
        (module := provider_runtime_container().registry.module_for_request(args))
        is not None and module.supports("transient_usage")
    ),
    sdk_chat_request=SdkChatRequest,
    steering_timeout=10,
    provider_supports=provider_supports,
    abort_confirmation_timeout=ABORT_CONFIRMATION_TIMEOUT,
    clock=time.time,
    event_hub=JOB_EVENT_HUB,
    event_localizer=localized_job_event,
)
COMPONENTS["bureau.rewind"] = RewindService(
    logger=LOGGER,
    provider_registry=provider_runtime_container().registry,
    provider_supports=provider_supports,
    valid_session_id=valid_session_id,
    run_sdk_operation=run_sdk_operation,
    get_db=get_db,
    running_chat_job=running_chat_job,
    session_is_running=session_is_running,
    session_state_dir=SESSION_STATE_DIR,
    sdk_runtime=lambda: provider_runtime_container().runtime_for("sdk"),
    job_runtime=job_runtime_service(),
    message_timestamp=message_timestamp,
    normalize_timestamp=normalized_event_timestamp,
    event_id_pattern=EVENT_ID_RE,
    clock=time.time,
    git_service=lambda: GIT_SERVICE,
    service_control=service_control_service,
    service_instance_id=SERVICE_INSTANCE_ID,
    process_id=os.getpid(),
    capture_usage_exclusions=lambda chat_id, boundary:
        capture_rewind_usage_exclusions(chat_id, boundary),
    preview_ttl=REWIND_PREVIEW_TTL,
    uncertain_exception=RewindOperationUncertain,
    busy_exception=RewindSessionBusy,
)


def run_claude_stream(request, prompt, attachments):
    return claude_stream(
        request, prompt, attachments, manager=claude_manager,
        run_db=lambda operation: database.run_async(DB_PATH, operation),
        job_id=None,
        sse=sse, logger=LOGGER,
    )

def claude_session_file(chat_id):
    return claude_find_session_file(chat_id, CLAUDE_PROJECTS_DIR, valid_session_id)

def fork_claude_session_to_directory(chat_id, source_directory, target_directory, title):
    return claude_fork_to_directory(
        chat_id, source_directory, target_directory, title, valid_session=valid_session_id,
        session_file=claude_session_file, projects_dir=CLAUDE_PROJECTS_DIR, logger=LOGGER,
    )

def read_claude_chat(chat_id):
    language = history_language()
    return claude_read_chat(
        chat_id, claude_session_file,
        translate=LOCALE_SERVICE.translator(language),
        logger=LOGGER,
        shared_files=SHARED_FILES,
    )


def claude_native_sessions():
    return claude_list_sessions(valid_session_id, claude_session_file)

def selected_mcp_servers(db, chat_id):
    row = db.execute("SELECT mcp_servers FROM chats WHERE id = ?", (chat_id,)).fetchone()
    selected = json.loads(row["mcp_servers"]) if row else []
    if not selected:
        return []
    rows = db.execute(
        f"SELECT name, config_json FROM mcp_servers WHERE enabled = 1 "
        f"AND id IN ({','.join('?' for _ in selected)})", selected
    ).fetchall()
    return rows


def create_claude_provider():
    return ClaudeProvider(
        manager=lambda: claude_manager,
        package_version=lambda package: version(package),
        status=lambda: claude_status(),
        session_file=lambda chat_id: claude_session_file(chat_id),
        read_chat=lambda chat_id: read_claude_chat(chat_id),
        native_sessions=lambda: claude_native_sessions(),
        chat_rows_by_ids=chat_rows_by_ids,
        get_db=get_db,
        get_job_id=lambda: None,
        sse=sse, logger=LOGGER, modes=CLAUDE_MODES,
        browser_enabled=claude_browser_enabled,
        suggestions_enabled=claude_suggestions_enabled,
        mode_permissions=CHAT_MODE_PERMISSIONS, image_types=IMAGE_TYPES,
        mcp_servers=lambda rows: claude_mcp_servers(rows),
        selected_mcp_servers=lambda db, chat_id: selected_mcp_servers(db, chat_id),
        start_chat_job=start_chat_job, cleanup_files=cleanup_job_files,
        working_directory=lambda: str(Path.cwd()),
        transient_job_results=job_runtime_service().transient_results,
        transient_job_results_lock=job_runtime_service().transient_results_lock,
        valid_session=valid_session_id, projects_dir=lambda: CLAUDE_PROJECTS_DIR,
        abort_timeout=ABORT_CONFIRMATION_TIMEOUT,
        run_db=lambda operation: database.run_async(DB_PATH, operation),
        get_request_json=lambda: request.get_json(silent=True),
    )


if provider_is_loaded("claude"):
    PROVIDER_REGISTRY.register_adapter("claude", create_claude_provider())


def validate_mcp_config(config):
    if not isinstance(config, dict):
        return None
    if config.get("type") == "http":
        if set(config) - {"type", "url", "headers", "tools"}:
            return None
        url = config.get("url")
        headers = config.get("headers", {})
        tools = config.get("tools", ["*"])
        if (not isinstance(url, str) or len(url) > 2048
                or any(ord(char) < 32 or char.isspace() for char in url)):
            return None
        try:
            parsed_url = urlparse(url)
            hostname = parsed_url.hostname
            is_loopback = hostname == "localhost"
            if hostname:
                try:
                    is_loopback = is_loopback or ipaddress.ip_address(hostname).is_loopback
                except ValueError:
                    pass
            valid_scheme = (
                parsed_url.scheme == "https"
                or parsed_url.scheme == "http" and is_loopback
            )
            parsed_url.port
        except ValueError:
            return None
        if (not valid_scheme or not hostname or parsed_url.username is not None
                or parsed_url.password is not None or parsed_url.fragment):
            return None
        if (not isinstance(headers, dict) or len(headers) > 30
                or any(not isinstance(key, str)
                       or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]{1,256}", key)
                       or not isinstance(value, str) or len(value) > 2048
                       or any(char in value for char in "\r\n\x00")
                       for key, value in headers.items())
                or not isinstance(tools, list) or len(tools) > 100
                or any(not isinstance(tool, str) or not tool or len(tool) > 256
                       or any(ord(char) < 32 for char in tool) for tool in tools)):
            return None
        return {"type": "http", "url": url, "headers": headers, "tools": tools}
    if config.get("type") is not None or set(config) - {"command", "args", "env"}:
        return None
    command = config.get("command")
    args = config.get("args", [])
    env = config.get("env", {})
    if (not isinstance(command, str)
            or not (command.startswith("/") or os.path.isabs(command))
            or len(command) > 256 or "\x00" in command
            or not isinstance(args, list) or len(args) > 30
            or any(not isinstance(arg, str) or len(arg) > 1024 or "\x00" in arg for arg in args)
            or not isinstance(env, dict) or len(env) > 30
            or any(not isinstance(key, str) or not ENV_NAME.fullmatch(key)
                   or not isinstance(value, str) or len(value) > 2048 or "\x00" in value
                   for key, value in env.items())):
        return None
    return {"command": command, "args": args, "env": env}


def chat_image_service():
    service = COMPONENTS.get("bureau.chat_images")
    if service is None:
        service = ChatImageService(
            generated_images=GENERATED_IMAGES,
            session_state_dir=SESSION_STATE_DIR,
            valid_session_id=valid_session_id,
            image_types=IMAGE_TYPES,
            run_sdk_operation=lambda operation, timeout=30: (
                run_sdk_operation(operation, timeout)
            ),
            chat_copilot_operations=chat_copilot_operations,
            logger=LOGGER,
        )
        COMPONENTS["bureau.chat_images"] = service
    return service


@route("/api/chats/<chat_id>/images/<path:filename>")
def chat_image(chat_id, filename):
    result, status = chat_image_service().get_image(chat_id, filename)
    if status != 200:
        return jsonify(result), status
    if "content" in result:
        response = Response(result["content"], media_type=result["mimetype"])
    else:
        response = send_file(
            result["path"], media_type=result["mimetype"], conditional=True,
        )
    response.headers["Cache-Control"] = "private, no-store"
    if result.get("download") and request.args.get("download") == "1":
        response.headers["Content-Disposition"] = f'attachment; filename="{result["download"]}"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@route("/api/chats/<chat_id>/files/<file_id>")
def chat_file(chat_id, file_id):
    path = SHARED_FILES.find(chat_id, file_id)
    if path is None:
        return localized_api_error("api.file.notFound", 404)
    # Always a download: the content comes from an agent and must not run in this origin.
    response = send_file(
        path, media_type="application/octet-stream", download_name=path.name, conditional=False,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@route("/api/local-image")
def local_image():
    result, status = chat_image_service().get_local_image(request.args.get("source"))
    if status != 200:
        return jsonify(result), status
    response = Response(result["content"], media_type=result["mimetype"])
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@route("/")
@route("/index.html")
def index():
    return render_static_page("index.html")


@route("/login.html")
def login_page():
    return render_static_page("login.html")


@route("/api/locales")
def locales():
    language = current_language(accept_language=request.headers.get("accept-language"))
    response = jsonify({
        "language": language,
        "available": list(LOCALE_SERVICE.available_languages()),
        "messages": LOCALE_SERVICE.catalog(language),
    })
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Accept-Language, Cookie"
    return response


@route("/api/language", methods=["PUT"])
def update_language():
    data = request.get_json(silent=True)
    language = data.get("language") if isinstance(data, dict) else None
    selected = LOCALE_SERVICE.set_instance_language(get_db(), language)
    if selected is None:
        return localized_api_error("language.unavailable", 400)
    return jsonify({"ok": True, "language": selected})


@route("/api/login", methods=["POST"])
def login():
    client_ip = request.remote_addr or ""
    retry_after = LOGIN_ATTEMPT_LIMITER.retry_after(client_ip)
    if retry_after is not None:
        response = jsonify({
            "error": LOCALE_SERVICE.translate(
                "auth.login.too_many_attempts", current_language(),
            ),
            "code": "auth.rate_limited",
        })
        response.status_code = 429
        response.headers["Retry-After"] = str(retry_after)
        return response
    data = request.get_json(force=True) or {}
    password = data.get("password") or ""
    if not PASSWORD_HASH or not check_password_hash(PASSWORD_HASH, password):
        retry_after = LOGIN_ATTEMPT_LIMITER.record_failure(client_ip)
        response = jsonify({
            "error": LOCALE_SERVICE.translate(
                "auth.login.password_invalid", current_language(),
            ),
            "code": "auth.unauthorized",
        })
        response.status_code = 429 if retry_after is not None else 401
        if retry_after is not None:
            response.headers["Retry-After"] = str(retry_after)
        return response
    LOGIN_ATTEMPT_LIMITER.record_success(client_ip)
    LOCALE_SERVICE.initialize_instance_language(
        get_db(), request.headers.get("accept-language"),
    )
    session["authenticated"] = True
    return jsonify({"ok": True})


@route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"ok": True})


def push_request_error():
    if not request.is_secure:
        return localized_api_error("push.httpsRequired", 400)
    return None


@route("/api/push/key")
def get_push_key():
    error = push_request_error()
    if error:
        return error
    try:
        public_key = web_push_service().public_key(create=True)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        LOGGER.error("Chiave push non disponibile: %s", exc)
        return jsonify({"error": localized_message(
            "push.key.unavailable",
            {"error": exc.message if isinstance(exc, LocalizedError) else str(exc)},
        )}), 503
    response = jsonify({"public_key": public_key})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/push/subscriptions", methods=["POST", "DELETE"])
def push_subscriptions():
    error = push_request_error()
    if error:
        return error
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return localized_api_error("push.subscription.invalid", 400)
    db = get_db()
    try:
        result = web_push_service().update_subscriptions(request.method, data, db)
    except (OSError, ValueError, RuntimeError) as exc:
        LOGGER.error("Chiave push non disponibile: %s", exc)
        return localized_api_error("api.push.keyUnavailable", 503)
    if result:
        message, status = result
        return jsonify({"error": message}), status
    response = jsonify({"ok": True})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/push/test", methods=["POST"])
def test_push():
    error = push_request_error()
    if error:
        return error
    data = request.get_json(silent=True)
    endpoint = data.get("endpoint") if isinstance(data, dict) else None
    service = web_push_service()
    if not service.valid_endpoint(endpoint):
        return localized_api_error("push.subscription.invalid", 400)
    subscription, message, status = service.find_subscription(endpoint, get_db())
    if message:
        return jsonify({"error": message}), status
    try:
        language = current_language(get_db())
        service.deliver_push(
            subscription, {
                "type": "test", "event_id": str(uuid.uuid4()),
                "title": LOCALE_SERVICE.translate("push.test.title", language),
                "body": LOCALE_SERVICE.translate("push.test.body", language),
            }, 300,
        )
    except PushDeliveryError as exc:
        return jsonify({"error": exc.message}), exc.status
    response = jsonify({"ok": True})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/service", methods=["GET"])
def service_status():
    response = jsonify({"instance_id": SERVICE_INSTANCE_ID,
                        "restarting": service_control_service().restarting,
                        "revision": SERVICE_REVISION})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/tls/ca")
def download_tls_ca():
    if not TLS_CA_CERT.is_file():
        return localized_api_error("tls.ca.unavailable", 503)
    hostname = re.sub(r"[^a-zA-Z0-9._-]", "_", socket.gethostname()).strip(".") or "host"
    response = send_file(
        TLS_CA_CERT, media_type="application/x-pem-file",
        download_name=f"bureau-ca-{hostname}.crt",
        conditional=False,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def studio_module_unavailable(*_args, **_kwargs):
    raise RuntimeError("modulo Copilot Studio non disponibile")


def create_directline_service(config=CONFIG):
    return DirectLineService(
        config=config, logger=LOGGER, provider_registry=PROVIDER_REGISTRY,
        copilot_providers=COPILOT_PROVIDERS, provider_supports=provider_supports,
        read_native_chat=lambda *args, **kwargs: read_native_chat(*args, **kwargs),
        write_session_name=lambda *args, **kwargs: write_session_name(*args, **kwargs),
        ensure_chat_import=lambda *args, **kwargs: ensure_chat_import(*args, **kwargs),
        session_state_dir=config.session_state_dir,
        get_db=lambda: get_db(),
        studio_request=(
            studio_request if provider_is_loaded("studio")
            else studio_module_unavailable
        ),
        studio_token=(
            studio_token if provider_is_loaded("studio")
            else studio_module_unavailable
        ),
        studio_start=(
            studio_start if provider_is_loaded("studio")
            else studio_module_unavailable
        ),
        studio_stream=(
            studio_stream if provider_is_loaded("studio")
            else studio_module_unavailable
        ),
        studio_prompt=(
            studio_prompt if provider_is_loaded("studio")
            else studio_module_unavailable
        ),
        request_runner=lambda *args, **kwargs: directline_request(*args, **kwargs),
        timeout=TIMEOUT_SECONDS, sse=sse, async_host=ASYNC_HOST,
        run_db=lambda operation: database.run_async(config.db_path, operation),
        locale_service=LOCALE_SERVICE,
    )


DIRECTLINE_SERVICE = create_directline_service()
COMPONENTS["bureau.directline"] = DIRECTLINE_SERVICE


def directline_cipher():
    return DIRECTLINE_SERVICE.secret_store.cipher()


def store_directline_secret(secret):
    return DIRECTLINE_SERVICE.store_secret(secret)


def read_directline_secret():
    return DIRECTLINE_SERVICE.read_secret()


def directline_request(path, method, token, body=None):
    return DIRECTLINE_SERVICE.request(path, method, token, body)


def directline_token(db, chat_id):
    return DIRECTLINE_SERVICE.conversation_token(db, chat_id)


def start_directline_conversation(db, chat_id, token):
    return DIRECTLINE_SERVICE.start_conversation(db, chat_id, token)


def run_directline_stream(chat_id, prompt):
    return DIRECTLINE_SERVICE.stream(chat_id, prompt)


def create_studio_provider():
    return StudioProvider(
        get_db=get_db, configured=lambda: DIRECTLINE_SERVICE.configured(),
        stream=lambda chat_id, prompt: DIRECTLINE_SERVICE.stream(chat_id, prompt),
        stream_async=lambda chat_id, prompt: DIRECTLINE_SERVICE.stream_events(chat_id, prompt),
        prompt=lambda text: DIRECTLINE_SERVICE.prompt(text),
        sse=sse,
    )


if provider_is_loaded("studio"):
    PROVIDER_REGISTRY.register_adapter("studio", create_studio_provider())


def autoname_context(messages):
    return DIRECTLINE_SERVICE.autoname_context(messages)


def autoname_prompt(messages):
    return DIRECTLINE_SERVICE.autoname_prompt(messages, current_language())


def parse_autoname_title(reply, max_length=80):
    return DIRECTLINE_SERVICE.parse_autoname_title(reply, max_length)


def autoname_messages(db, chat_id, provider):
    return DIRECTLINE_SERVICE.autoname_messages(db, chat_id, provider)


def rename_autonamed_chat(db, chat_id, provider, title, native_chat=None):
    return DIRECTLINE_SERVICE.rename_autonamed_chat(
        db, chat_id, provider, title, native_chat,
    )


@route("/api/directline/settings", methods=["GET", "POST", "DELETE"])
def directline_settings():
    payload, status = DIRECTLINE_SERVICE.update_settings(
        request.method,
        request.get_json(silent=True) if request.method == "POST" else None,
        request.is_secure,
    )
    response = jsonify(payload)
    response.status_code = status
    if status == 200:
        response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/chat-transfer/settings", methods=["GET", "PUT", "DELETE"])
def chat_transfer_settings():
    payload, status = CHAT_TRANSFER_SERVICE.update_token_settings(
        request.method,
        request.get_json(silent=True) if request.method == "PUT" else None,
        request.is_secure,
    )
    response = jsonify(payload)
    response.status_code = status
    if status == 200:
        response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/chat-transfer/token", methods=["POST"])
def reveal_chat_transfer_token():
    if not request.is_secure:
        payload, status = {
            "error": LOCALE_SERVICE.translate(
                "transfer.token.httpsRequired", current_language(),
            ),
        }, 400
    else:
        payload, status = CHAT_TRANSFER_SERVICE.reveal_token()
    response = jsonify(payload)
    response.status_code = status
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/logging/settings", methods=["GET", "PUT"])
def logging_settings():
    if request.method == "GET":
        response = jsonify({"level": load_log_level()})
        response.headers["Cache-Control"] = "private, no-store"
        return response
    data = request.get_json(silent=True)
    level = data.get("level") if isinstance(data, dict) else None
    if not isinstance(level, str) or level not in LOG_LEVELS:
        return localized_api_error("settings.logging.invalidLevel", 400)
    LOGGING_SERVICE.save_level(get_db(), level)
    return jsonify({"ok": True, "level": level})


def provider_disabled_error(db, provider):
    result = SETTINGS_SERVICE.provider_enabled_error(db, provider)
    return (ServicePayload({"error": result[0]}), result[1]) if result else None


@route("/api/providers/settings", methods=["GET", "PUT"])
def provider_settings():
    db = get_db()
    data = request.get_json(silent=True) if request.method == "PUT" else None
    payload, status = SETTINGS_SERVICE.provider_settings(
        db, data, update_requested=request.method == "PUT",
    )
    if status != 200:
        return jsonify(payload), status
    payload["module_status"] = {
        provider_id: provider_module_status(provider_id, enabled)
        for provider_id, enabled in payload["providers"].items()
    }
    response = jsonify(payload)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/providers")
def provider_catalog():
    language = current_language(get_db())
    catalog = []
    for provider in PROVIDER_REGISTRY.public_catalog():
        labels = provider["labels"]
        provider["label"] = LOCALE_SERVICE.translate(
            provider["label_key"], language,
        )
        if provider.get("short_label"):
            provider["short_label"] = LOCALE_SERVICE.translate(
                f"provider.{provider['id']}.short_label", language,
            )
        if f"provider.{provider['id']}.auto_model" in labels:
            provider["auto_model_label"] = LOCALE_SERVICE.translate(
                f"provider.{provider['id']}.auto_model", language,
            )
        provider["mode_labels"] = {
            mode: LOCALE_SERVICE.translate(
                key, language,
            )
            for mode, key in provider["mode_labels"].items()
        }
        provider["labels"] = {
            key: LOCALE_SERVICE.translate(value, language)
            for key, value in labels.items()
        }
        for schema in provider["settings_schema"].values():
            schema["label"] = LOCALE_SERVICE.translate(schema["label"], language)
        catalog.append(provider)
    response = jsonify({"providers": catalog})
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _provider_icon_response(provider_id, *filenames):
    if PROVIDER_REGISTRY.definition(provider_id) is None:
        return localized_api_error("providers.notFound", 404)
    folder = Path(__file__).resolve().parents[2] / "providers" / provider_id
    icon_path = next(
        (folder / name for name in filenames if (folder / name).is_file()), None,
    )
    if icon_path is None:
        return localized_api_error("providers.iconUnavailable", 404)
    media_type = "image/svg+xml" if icon_path.suffix == ".svg" else "image/x-icon"
    response = send_file(icon_path, media_type=media_type, conditional=True)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response


@route("/api/providers/<provider_id>/icon")
def provider_icon(provider_id):
    return _provider_icon_response(provider_id, "icon.svg", "icon.ico")


@route("/api/providers/<provider_id>/mono-icon")
def provider_mono_icon(provider_id):
    return _provider_icon_response(provider_id, "icon-mono.svg")


THEME_SETTINGS_SERVICE = ThemeSettingsService()
COMPONENTS["bureau.theme_settings"] = THEME_SETTINGS_SERVICE
THEME_COLOR_IDS = ThemeSettingsService.COLOR_IDS
THEME_BACKGROUND_STYLES = ThemeSettingsService.BACKGROUND_STYLES
THEME_ANIMATION_PROFILES = ThemeSettingsService.ANIMATION_PROFILES
THEME_HEX_COLOR_RE = ThemeSettingsService.HEX_COLOR_RE
THEME_CUSTOM_BG_MAX_CHARS = ThemeSettingsService.CUSTOM_BG_MAX_CHARS
THEME_DEFAULTS = dict(ThemeSettingsService.DEFAULTS)


def _validate_theme_patch(payload, base):
    return THEME_SETTINGS_SERVICE.validate_patch(payload, base)


def _load_theme_settings(db):
    return THEME_SETTINGS_SERVICE.load(db)


@route("/api/theme/settings", methods=["GET", "PUT"])
def theme_settings():
    db = get_db()
    current, err = _load_theme_settings(db)
    if err:
        LOGGER.error("Impostazioni tema non valide: %s", err)
        return localized_api_error("settings.theme.unavailable", 503)
    if request.method == "PUT":
        data = request.get_json(silent=True)
        updated, err = THEME_SETTINGS_SERVICE.save(db, data, current)
        if err:
            return jsonify({"error": err}), 400
        current = updated
    response = jsonify({"theme": current})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/autoname/settings", methods=["GET", "PUT"])
def autoname_settings():
    if request.method == "PUT":
        data = request.get_json(silent=True)
        if isinstance(data, dict) and data.get("task") == "service_language":
            if "language" not in data:
                return localized_api_error("language.unavailable", 400)
            language = data.get("language")
            if language is None:
                get_db().execute("DELETE FROM bureau_settings WHERE key = 'service_language'")
                get_db().commit()
            elif (not isinstance(language, str)
                  or language not in LOCALE_SERVICE.available_languages()):
                return localized_api_error("language.unavailable", 400)
            else:
                SETTINGS_SERVICE.set(get_db(), "service_language", language)
            return jsonify({"ok": True, "language": language})
    payload, status = SETTINGS_SERVICE.autoname_settings(
        get_db(), request.method,
        request.get_json(silent=True) if request.method == "PUT" else None,
    )
    if status == 200 and request.method == "GET":
        language = current_language(get_db())
        payload["service"]["language"] = SETTINGS_SERVICE.get(get_db(), "service_language")
        payload["service"]["languages"] = list(LOCALE_SERVICE.available_languages())
        if payload["service"]["language"] is not None:
            LOCALE_SERVICE.service_language(get_db())
        payload["service"]["label"] = LOCALE_SERVICE.translate(
            "settings.task.service", language,
        )
        for task_name, task in payload["tasks"].items():
            task["label"] = LOCALE_SERVICE.translate(
                f"settings.task.{task_name}", language,
            )
            for provider in task["providers"]:
                definition = PROVIDER_REGISTRY.definition(provider["id"])
                provider["label"] = LOCALE_SERVICE.translate(
                    definition.label_key, language,
                )
        for provider in payload["service"]["providers"]:
            definition = PROVIDER_REGISTRY.definition(provider["id"])
            provider["label"] = LOCALE_SERVICE.translate(
                definition.label_key, language,
            )
    response = jsonify(payload)
    response.status_code = status
    if request.method == "GET" and status == 200:
        response.headers["Cache-Control"] = "private, no-store"
    return response


def load_github_default_user(db=None):
    return SETTINGS_SERVICE.get(db if db is not None else get_db(), "github_default_user", "")


def generate_git_commit_message(prompt, db):
    return DIRECTLINE_SERVICE.generate_commit_message(prompt, db)


def build_git_commit_prompt(diff, db):
    language = LOCALE_SERVICE.service_language(db)
    return LOCALE_SERVICE.translate(
        "service.commit.prompt", language, {"diff": diff},
    )


def build_git_commit_diff_context(diff, summary, db):
    language = LOCALE_SERVICE.service_language(db)
    if summary is None:
        return LOCALE_SERVICE.translate(
            "service.commit.diff", language, {"diff": diff},
        )
    return LOCALE_SERVICE.translate(
        "service.commit.abbreviatedDiff", language,
        {"summary": summary, "diff": diff},
    )


def generate_git_release_notes(prompt, db):
    return DIRECTLINE_SERVICE.generate_release_notes(prompt, db)


def build_git_release_prompt(tag, previous_tag, commits, db):
    language = LOCALE_SERVICE.service_language(db, release=True)
    return LOCALE_SERVICE.translate(
        "service.release.prompt", language,
        {"tag": tag, "previous_tag": previous_tag, "commits": commits},
    )


def build_git_commit_revision_prompt(draft, user_request, db):
    return LOCALE_SERVICE.translate(
        "service.commit.revision", LOCALE_SERVICE.service_language(db),
        {"draft": draft, "user_request": user_request},
    )


def build_git_release_revision_prompt(draft, user_request, db):
    return LOCALE_SERVICE.translate(
        "service.release.revision", LOCALE_SERVICE.service_language(db, release=True),
        {"draft": draft, "user_request": user_request},
    )


def create_git_service(
    *, run_process=None, environment=None, generate_commit_message=None,
    generate_release_notes=None,
):
    return GitService(
        async_host=ASYNC_HOST,
        run_process=subprocess.run if run_process is None else run_process,
        environment=CONFIG.environment if environment is None else environment,
        logger=LOGGER,
        read_session_metadata=read_session_metadata,
        provider_registry=PROVIDER_REGISTRY,
        refresh_job=refresh_job,
        generate_commit_message=(
            generate_git_commit_message
            if generate_commit_message is None else generate_commit_message
        ),
        build_commit_prompt=build_git_commit_prompt,
        build_commit_diff_context=build_git_commit_diff_context,
        build_commit_revision_prompt=build_git_commit_revision_prompt,
        build_release_revision_prompt=build_git_release_revision_prompt,
        generate_release_notes=(
            generate_git_release_notes
            if generate_release_notes is None else generate_release_notes
        ),
        build_release_prompt=build_git_release_prompt,
        load_default_user=load_github_default_user,
        valid_session_id=valid_session_id,
        supports_git=lambda provider_id: provider_supports(
            provider_id, "git_commands"
        ),
    )


GIT_SERVICE = create_git_service()


def chat_command_service():
    service = COMPONENTS.get("bureau.chat_commands")
    if service is None:
        service = ChatCommandService(
            provider_registry=PROVIDER_REGISTRY,
            git_service=lambda: GIT_SERVICE,
            session_state_dir=SESSION_STATE_DIR,
            valid_session_id=valid_session_id,
            running_chat_job=running_chat_job,
            provider_supports=provider_supports,
            directline_service=lambda: DIRECTLINE_SERVICE,
            copilot_providers=COPILOT_PROVIDERS,
            logger=LOGGER,
        )
        COMPONENTS["bureau.chat_commands"] = service
    return service


def chat_creation_service():
    service = COMPONENTS.get("bureau.chat_creation")
    if service is None:
        service = ChatCreationService(
            get_db=get_db,
            provider_registry=PROVIDER_REGISTRY,
            providers=PROVIDERS,
            copilot_providers=COPILOT_PROVIDERS,
            settings_service=SETTINGS_SERVICE,
            chat_working_directory=chat_working_directory,
            provider_supports=provider_supports,
            valid_session_id=valid_session_id,
            logger=LOGGER,
            worktrees=WORKTREES,
        )
        COMPONENTS["bureau.chat_creation"] = service
    return service


def chat_metadata_service():
    service = COMPONENTS.get("bureau.chat_metadata")
    if service is None:
        service = ChatMetadataService(
            get_db=get_db,
            provider_registry=PROVIDER_REGISTRY,
            provider_supports=provider_supports,
            valid_permissions=valid_permissions,
            chat_modes=CHAT_MODES,
            chat_mode_permissions=CHAT_MODE_PERMISSIONS,
            copilot_providers=COPILOT_PROVIDERS,
            logger=LOGGER,
        )
        COMPONENTS["bureau.chat_metadata"] = service
    return service


CHAT_LISTING_LOCK = threading.Lock()


def chat_listing_service():
    service = COMPONENTS.get("bureau.chat_listing")
    if service is None:
        service = ChatListingService(
            get_db=get_db,
            provider_registry=PROVIDER_REGISTRY,
            refresh_job=refresh_job,
            badge_title=lambda db: LOCALE_SERVICE.translate(
                "chat.badge.title", current_language(db),
            ),
            logger=LOGGER,
            lock=CHAT_LISTING_LOCK,
            annotate=WORKTREES.annotate,
        )
        COMPONENTS["bureau.chat_listing"] = service
    return service


def directory_browser_service():
    service = COMPONENTS.get("bureau.directory_browser")
    if service is None:
        service = DirectoryBrowserService(
            get_db=get_db,
            valid_session_id=valid_session_id,
            read_session_metadata=read_session_metadata,
            session_state_dir=SESSION_STATE_DIR,
        )
        COMPONENTS["bureau.directory_browser"] = service
    return service


def project_files_service():
    service = COMPONENTS.get("bureau.project_files")
    if service is None:
        service = ProjectFilesService(run_process=subprocess.run, logger=LOGGER)
        COMPONENTS["bureau.project_files"] = service
    return service


def chat_history_service():
    service = COMPONENTS.get("bureau.chat_history")
    if service is None:
        service = ChatHistoryService(
            get_db=get_db,
            provider_registry=PROVIDER_REGISTRY,
            chat_working_directory=chat_working_directory,
            logger=LOGGER,
        )
        COMPONENTS["bureau.chat_history"] = service
    return service


def create_chat_search_service():
    # Indexing runs outside HTTP requests, where only the instance language is known.
    listing = ChatListingService(
        get_db=get_db,
        provider_registry=PROVIDER_REGISTRY,
        refresh_job=refresh_job,
        badge_title=lambda db: LOCALE_SERVICE.translate(
            "chat.badge.title", LOCALE_SERVICE.instance_language(db),
        ),
        logger=LOGGER,
        lock=CHAT_LISTING_LOCK,
    )
    return ChatSearchService(
        path=CONFIG.search_index_path,
        database_scope=DATABASE_SCOPE.open,
        list_chats=listing.list_chats,
        read_messages=lambda chat_id: chat_history_service().messages(chat_id),
        logger=LOGGER,
    )


COMPONENTS["bureau.chat_search"] = create_chat_search_service()


def chat_copy_service():
    service = COMPONENTS.get("bureau.chat_copy")
    if service is None:
        service = ChatCopyService(
            get_db=get_db,
            provider_registry=PROVIDER_REGISTRY,
            provider_supports=provider_supports,
            copilot_providers=COPILOT_PROVIDERS,
            running_chat_job=running_chat_job,
            chat_working_directory=chat_working_directory,
            logger=LOGGER,
            translate=lambda db, key, parameters=None: LOCALE_SERVICE.translate(
                key, LOCALE_SERVICE.instance_language(db), parameters,
            ),
        )
        COMPONENTS["bureau.chat_copy"] = service
    return service


def chat_deletion_service():
    service = COMPONENTS.get("bureau.chat_deletion")
    if service is None:
        service = ChatDeletionService(
            get_db=get_db,
            provider_registry=PROVIDER_REGISTRY,
            running_chat_job=running_chat_job,
            logger=LOGGER,
        )
        COMPONENTS["bureau.chat_deletion"] = service
    return service


@route("/api/github/settings", methods=["GET", "PUT"])
def github_settings():
    if request.method == "GET":
        response = jsonify({"default_user": load_github_default_user()})
        response.headers["Cache-Control"] = "private, no-store"
        return response
    data = request.get_json(silent=True)
    user = SETTINGS_SERVICE.validate_github_default_user(
        data.get("default_user") if isinstance(data, dict) else None,
    )
    if user is None:
        return localized_api_error("settings.github.invalidUser", 400)
    db = get_db()
    SETTINGS_SERVICE.set(db, "github_default_user", user)
    return jsonify({"ok": True, "default_user": user})


SERVICE_MANAGER = {"win32": "windows", "darwin": "launchd"}.get(sys.platform, "systemd")


def service_activity_error():
    if service_control_service().active_mutations:
        return LOCALE_SERVICE.translate(
            "service.activity.mutation", current_language(),
        ), 409
    db = get_db()
    if db.execute(
            "SELECT 1 FROM chat_rewind_operations "
            "WHERE status IN ('prepared', 'running', 'uncertain') LIMIT 1"
    ).fetchone():
        return LOCALE_SERVICE.translate(
            "service.activity.rewind", current_language(),
        ), 409
    running = db.execute("SELECT id FROM chat_jobs WHERE status = 'running'").fetchall()
    if any(refresh_job(row["id"])["status"] == "running" for row in running):
        return LOCALE_SERVICE.translate(
            "service.activity.jobs", current_language(),
        ), 409
    if job_runtime_service().has_direct_streams():
        return LOCALE_SERVICE.translate(
            "service.activity.stream", current_language(),
        ), 409
    if db.execute(
        "SELECT 1 FROM chat_queue WHERE status IN ('queued', 'dispatching') LIMIT 1"
    ).fetchone():
        return LOCALE_SERVICE.translate(
            "service.activity.queue", current_language(),
        ), 409
    return None


def active_update_requirement_files():
    with DATABASE_SCOPE.open():
        db = get_db()
        enabled = {
            row["key"]: row["value"]
            for row in db.execute(
                "SELECT key, value FROM bureau_settings "
                "WHERE key LIKE 'provider_enabled_%'"
            )
        }
    files = ["requirements/base.txt"]
    for provider_id in ("copilot", "claude"):
        if enabled.get(f"provider_enabled_{provider_id}", "1") == "1":
            files.append(f"requirements/{provider_id}.txt")
    return files


def create_service_control_service():
    return ServiceControlService(
        directory=SERVICE_DIRECTORY,
        python_executable=sys.executable,
        logger=LOGGER,
        activity_error=service_activity_error,
        instance_id=SERVICE_INSTANCE_ID,
        revision=SERVICE_REVISION,
        platform_name=SERVICE_MANAGER,
        environment=CONFIG.environment,
        process_exists=process_exists,
        stop_process=stop_sdk_and_exit,
        inspect_repository=inspect_update_repository,
        apply_update=apply_repository_update,
        run_command=run_update_command,
        requirements_files=active_update_requirement_files,
        run_process=subprocess.run,
        current_pid=os.getpid(),
        thread_factory=threading.Thread,
        timer_factory=threading.Timer,
        clock=time.time,
    )


COMPONENTS["bureau.service_control"] = create_service_control_service()


def service_update_payload():
    return service_control_service().status_payload()


def service_update_response(status=None):
    data = service_update_payload()
    response = jsonify(data)
    response.status_code = status or (
        500 if data["phase"] == "failed" else 503 if data.get("error") else 200
    )
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/service/update", methods=["GET", "POST"])
def service_update():
    service = service_control_service()
    if request.method == "GET":
        service.check_for_updates(refresh=request.args.get("refresh") == "1")
        return service_update_response()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return localized_api_error("service.update.invalidConfirmation", 400)
    result, status = service.request_update(data)
    if status != 202:
        return jsonify(result), status
    return service_update_response(status)


@route("/api/service/restart", methods=["POST"])
def restart_service():
    result, status = service_control_service().request_restart()
    return jsonify(result), status


COMPONENTS["bureau.root_access"] = (
    WindowsRootAccessService(logger=LOGGER, config_dir=CONFIG_DIR)
    if sys.platform == "win32" else RootAccessService(
        logger=LOGGER, available=RootAccessService.supported(sys.platform),
    )
)


@route("/api/root-access", methods=["GET", "POST", "DELETE"])
def root_access():
    service = COMPONENTS["bureau.root_access"]
    if request.method == "POST":
        result, status = service.open(request.get_json(silent=True))
    elif request.method == "DELETE":
        result, status = service.close()
    else:
        result, status = service.status(
            check_passwordless=request.args.get("check") == "1",
        )
    response = jsonify(result)
    response.status_code = status
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/chats", methods=["GET"])
def list_chats():
    payload, status = chat_listing_service().list_chats()
    response = jsonify(payload)
    return response if status == 200 else (response, status)


# POST keeps the searched text out of URLs and access logs.
@route("/api/chats/search", methods=["POST"])
def search_chats():
    payload, status = COMPONENTS["bureau.chat_search"].search(
        request.get_json(silent=True),
    )
    response = jsonify(payload)
    response.status_code = status
    response.headers["Cache-Control"] = "private, no-store"
    return response


def statistics_response(data, status=200, *, localize_metadata=False):
    if localize_metadata:
        data = dict(data)
        language = current_language(get_db())
        for field in ("scope", "unit"):
            value = data.get(field)
            if isinstance(value, dict) and set(value) == {"$bureau_message", "parameters"}:
                data[field] = resolve_localized_value(
                    value, lambda key, parameters: LOCALE_SERVICE.translate(
                        key, language, parameters,
                    ),
                )
    response = jsonify(data)
    response.status_code = status
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/statistics/account")
def account_statistics():
    data, status = usage_statistics_service().account_statistics_response()
    return statistics_response(data, status, localize_metadata=True)


@route("/api/statistics/local")
def local_statistics_api():
    data, status = usage_statistics_service().local_statistics_response(
        request.args.get("month"),
        request.args.get("page", "1"),
        request.args.get("page_size", "20"),
        request.args.get("refresh", "0"),
    )
    return statistics_response(data, status, localize_metadata=True)


@route("/api/statistics/codex/account")
def codex_account_statistics_api():
    data, status = usage_statistics_service().codex_account_statistics_response()
    return statistics_response(data, status)


@route("/api/statistics/sessions/<session_id>")
def session_statistics_api(session_id):
    data, status = usage_statistics_service().session_statistics_response(session_id)
    return statistics_response(data, status, localize_metadata=True)


@route("/api/statistics/models")
def model_statistics_api():
    data, status = usage_statistics_service().model_statistics_response(
        request.args.get("refresh", "0"),
    )
    return statistics_response(data, status, localize_metadata=True)


def rewind_point_payload(point):
    return COMPONENTS["bureau.rewind"].point_payload(point)


def rewind_points_payload(result):
    return COMPONENTS["bureau.rewind"].points_payload(result)


def rewind_file_preview_payload(result):
    return COMPONENTS["bureau.rewind"].file_preview_payload(result)


def local_rewind_chat(chat_id):
    chat_id, error, status = COMPONENTS["bureau.rewind"].local_chat(chat_id)
    return chat_id, (jsonify(error), status) if error else None


def current_rewind_points(chat_id):
    return COMPONENTS["bureau.rewind"].current_points(chat_id)


def rewind_state_error(chat_id):
    return COMPONENTS["bureau.rewind"].state_error(chat_id)


def rewind_operation_payload(row):
    return COMPONENTS["bureau.rewind"].operation_payload(row)


def store_rewind_operation(db, request_id, status, result=None, error=None):
    COMPONENTS["bureau.rewind"].store_operation(
        db, request_id, status, result, error,
    )


def reconcile_rewind_metadata(db, chat_id, reconciliation):
    COMPONENTS["bureau.rewind"].reconcile_metadata(
        db, chat_id, reconciliation,
    )


@route("/api/chats/<chat_id>/rewind-points", methods=["GET"])
def get_rewind_points(chat_id):
    return COMPONENTS["bureau.rewind"].get_points(chat_id)


@route("/api/chats/<chat_id>/rewind/preview", methods=["POST"])
def preview_chat_rewind(chat_id):
    return COMPONENTS["bureau.rewind"].create_preview(
        chat_id, request.get_json(silent=True),
    )


@route("/api/chats/<chat_id>/rewind", methods=["POST"])
def rewind_chat(chat_id):
    return COMPONENTS["bureau.rewind"].execute_rewind(
        chat_id, request.get_json(silent=True),
    )


@route(
    "/api/chats/<chat_id>/rewind-operations/<request_id>", methods=["GET"]
)
def get_chat_rewind_operation(chat_id, request_id):
    return COMPONENTS["bureau.rewind"].operation_status(
        chat_id, request_id,
    )


@route("/api/project-files", methods=["GET"])
def search_project_files():
    chat_id, query = request.args.get("chat_id"), request.args.get("query") or ""
    if (chat_id and not valid_session_id(chat_id)) or len(query) > 200:
        return localized_api_error("command.invalidSelectedChat", 400)
    directory = chat_working_directory(get_db(), chat_id) if chat_id else str(Path.cwd())
    try:
        files = project_files_service().search(directory, query)
    except (OSError, RuntimeError, ValueError):
        return localized_api_error("command.cwd.inaccessible", 404)
    response = jsonify({"files": files})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/composer-commands", methods=["GET"])
def composer_commands():
    provider = PROVIDER_REGISTRY.canonical_id(request.args.get("provider"))
    chat_id = request.args.get("chat_id")
    db = get_db()
    if chat_id:
        if not valid_session_id(chat_id):
            return localized_api_error("command.invalidSelectedChat", 400)
        row = db.execute("SELECT provider FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if row is None:
            return localized_api_error("api.chat.notFound", 404)
        if provider != PROVIDER_REGISTRY.canonical_id(row["provider"]):
            return localized_api_error("command.invalidSelectedChat", 400)
    if not provider_supports(provider, "composer_commands"):
        return localized_api_error("command.unsupported", 400)
    if error := provider_disabled_error(db, provider):
        return error
    directory = chat_working_directory(db, chat_id) if chat_id else str(Path.cwd())
    module = PROVIDER_REGISTRY.module(provider)
    if module is None:
        return localized_api_error("api.chat.providerUnavailable", 503)
    try:
        commands = module.composer_commands(directory)
    except (OSError, RuntimeError, TimeoutError, ImportError):
        LOGGER.exception("Unable to load composer commands for %s", provider)
        return localized_api_error("chat.commands.loadFailed", 503)
    return ServicePayload({"commands": commands}, no_store=True)


@route("/api/directories", methods=["GET"])
def browse_directories():
    chat_id = request.args.get("chat_id") or session.get("copilot_session_id")
    payload, status = directory_browser_service().browse(
        purpose=request.args.get("purpose"),
        chat_id=chat_id,
        selected_chat_id=session.get("copilot_session_id"),
        requested_path=request.args.get("path"),
    )
    if status == 200:
        row = get_db().execute("SELECT provider FROM chats WHERE id = ?", (chat_id,)).fetchone()
        payload["can_change"] = (
            row is None or chat_command_service().can_change_directory(row["provider"], chat_id)
        )
    response = jsonify(payload)
    response.status_code = status
    if status == 200:
        response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/chats/<chat_id>", methods=["GET"])
def get_chat(chat_id):
    payload, status = chat_history_service().messages(chat_id)
    if status != 200:
        return jsonify(payload), status
    session["copilot_session_id"] = chat_id
    response = jsonify(payload)
    row = get_db().execute(
        "SELECT provider, mode FROM chats WHERE id = ?", (chat_id,),
    ).fetchone()
    if row:
        response.headers["X-Bureau-Provider"] = row["provider"]
        response.headers["X-Bureau-Mode"] = row["mode"]
    return response


@route("/api/chats/<chat_id>/usage-status", methods=["GET"])
def get_chat_usage_status(chat_id):
    row = get_db().execute(
        "SELECT provider FROM chats WHERE id = ?", (chat_id,),
    ).fetchone() if valid_session_id(chat_id) else None
    if row is None:
        return localized_api_error("api.chat.notFound", 404)
    if not provider_supports(row["provider"], "context_usage"):
        return localized_api_error("api.chat.usageStatusUnsupported", 409)
    module = PROVIDER_REGISTRY.module(row["provider"])
    if module is None:
        return localized_api_error("api.chat.providerUnavailable", 503)
    data = resolve_localized_value(module.usage_status(chat_id), translate_api_error)
    return ServicePayload(data, no_store=True)


@route("/api/chats/<chat_id>/instructions", methods=["GET"])
def get_chat_instructions(chat_id):
    row = get_db().execute(
        "SELECT provider, instruction_sources FROM chats WHERE id = ?", (chat_id,),
    ).fetchone() if valid_session_id(chat_id) else None
    if row is None:
        return localized_api_error("api.chat.notFound", 404)
    if not provider_supports(row["provider"], "session_instructions"):
        payload = {"status": "unsupported"}
    elif row["instruction_sources"] is None:
        payload = {"status": "not_recorded"}
    else:
        payload = {"status": "available", "sources": json.loads(row["instruction_sources"])}
    response = jsonify(payload)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@route("/api/chats/<chat_id>/permissions", methods=["PUT"])
def update_chat_permissions(chat_id):
    data = request.get_json(force=True) or {}
    payload, status = chat_metadata_service().update_permissions(chat_id, data)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/auto-tier", methods=["PUT"])
def update_chat_auto_tier(chat_id):
    data = request.get_json(force=True) or {}
    payload, status = chat_metadata_service().update_auto_tier(chat_id, data)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/reasoning-effort", methods=["PUT"])
def update_chat_reasoning_effort(chat_id):
    data = request.get_json(silent=True)
    payload, status = chat_metadata_service().update_reasoning_effort(
        chat_id, data,
    )
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/turn-settings", methods=["GET", "PUT"])
def update_chat_turn_settings(chat_id):
    service = chat_metadata_service()
    if request.method == "GET":
        payload, status = service.turn_settings(chat_id)
    else:
        payload, status = service.update_turn_settings(
            chat_id, request.get_json(silent=True),
        )
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/pin", methods=["PUT"])
def update_chat_pin(chat_id):
    data = request.get_json(silent=True)
    payload, status = chat_metadata_service().update_pin(chat_id, data)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/read", methods=["PUT"])
def mark_chat_read(chat_id):
    payload, status = chat_metadata_service().mark_read(chat_id)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/title", methods=["PUT"])
def update_chat_title(chat_id):
    data = request.get_json(force=True) or {}
    payload, status = chat_metadata_service().update_title(chat_id, data)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


@route("/api/chats/<chat_id>/copy", methods=["POST"])
def copy_chat(chat_id):
    data = request.get_json(silent=True)
    payload, status = chat_copy_service().copy(chat_id, data)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


def create_chat_transfer_service(config=CONFIG):
    return ChatTransferService(
        config=config, logger=LOGGER, provider_registry=PROVIDER_REGISTRY,
        copilot_providers=COPILOT_PROVIDERS, provider_supports=provider_supports,
        valid_session_id=valid_session_id,
        running_chat_job=lambda chat_id: running_chat_job(chat_id),
        chat_working_directory=lambda db, chat_id: chat_working_directory(db, chat_id),
        get_db=lambda: get_db(),
        translate=lambda db, key, parameters=None: LOCALE_SERVICE.translate(
            key, LOCALE_SERVICE.instance_language(db), parameters,
        ),
    )


CHAT_TRANSFER_SERVICE = create_chat_transfer_service()
COMPONENTS["bureau.chat_transfer"] = CHAT_TRANSFER_SERVICE


def normalize_chat_transfer_source_host(value):
    return CHAT_TRANSFER_SERVICE.normalize_source_host(value)


def chat_transfer_directory(source_host):
    return CHAT_TRANSFER_SERVICE.transfer_directory(source_host)


def validate_chat_transfer_transcript(provider, transcript, directory=None):
    return CHAT_TRANSFER_SERVICE.validate_transcript(provider, transcript, directory)


def receive_chat_transfer(provider, chat_id, title, transcript, directory, db):
    return CHAT_TRANSFER_SERVICE.receive_transfer(
        provider, chat_id, title, transcript, directory, db,
    )


@route("/api/chat-transfers", methods=["POST"])
def receive_chat_transfer_route():
    result, status = CHAT_TRANSFER_SERVICE.receive_request(
        secure=request.is_secure, mimetype=request.mimetype,
        content_length=request.content_length,
        metadata=request.headers.get("X-Bureau-Transfer-Metadata", ""),
        body=request.read_transfer, headers=request.headers,
    )
    return jsonify(result), status


@route("/api/chat-transfers/test", methods=["POST"])
def receive_chat_transfer_test():
    result, status = CHAT_TRANSFER_SERVICE.receive_test(
        secure=request.is_secure, headers=request.headers,
    )
    response = jsonify(result)
    if status != 200:
        return response, status
    response.headers["Cache-Control"] = "private, no-store"
    return response


def chat_transfer_recipient():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or "host" not in data or data.keys() - {"host", "port"}:
        raise LocalizedValueError("transfer.hostOnly")
    try:
        host = normalize_chat_transfer_host(data["host"])
    except ValueError as error:
        raise LocalizedValueError("api.transfer.invalidHost") from error
    try:
        port = parse_https_port(data.get("port", DEFAULT_TLS_PORT))
    except ValueError as error:
        raise LocalizedValueError("api.transfer.invalidPort") from error
    return host, port


@route("/api/chat-transfer/test", methods=["POST"])
def test_chat_transfer_connection():
    try:
        host, port = chat_transfer_recipient()
    except LocalizedValueError as error:
        return jsonify({"error": error.message}), 400
    result, status = CHAT_TRANSFER_SERVICE.test_connection(
        host, socket.gethostname(), port=port,
    )
    return jsonify(result), status


def chat_transfer_opener():
    return CHAT_TRANSFER_SERVICE.connection_opener()


def send_chat_transfer_request(host, payload, transcript, *, port=DEFAULT_TLS_PORT):
    return CHAT_TRANSFER_SERVICE.send_request(host, payload, transcript, port=port)


def remove_chat_transfer_staging(provider, staging_id, source_directory):
    return CHAT_TRANSFER_SERVICE.remove_staging(provider, staging_id, source_directory)


@route("/api/chats/<chat_id>/send", methods=["POST"])
def send_chat_to_bureau(chat_id):
    try:
        host, port = chat_transfer_recipient()
    except LocalizedValueError as error:
        return jsonify({"error": error.message}), 400
    if not chat_transfer_token_ready():
        return localized_api_error("transfer.tokenRequired", 503)
    try:
        source_host = normalize_chat_transfer_source_host(socket.gethostname())
    except ValueError:
        return localized_api_error("api.transfer.invalidSourceHost", 400)
    result, status = CHAT_TRANSFER_SERVICE.prepare_and_send_chat(
        get_db(), chat_id, host, source_host, port=port,
        send_request=send_chat_transfer_request,
        remove_staging=remove_chat_transfer_staging,
    )
    return jsonify(result), status


@route("/api/chats/<chat_id>", methods=["DELETE"])
def delete_chat(chat_id):
    row = get_db().execute(
        "SELECT working_directory FROM chats WHERE id = ?", (chat_id,),
    ).fetchone()
    payload, status = chat_deletion_service().delete(chat_id)
    if status == 200:
        kept = WORKTREES.release(get_db(), row["working_directory"] if row else None)
        if kept:
            payload["worktree_kept"] = kept
        GENERATED_IMAGES.discard(chat_id)
        SHARED_FILES.discard(chat_id)
        COMPONENTS["bureau.chat_search"].remove(chat_id)
    if status == 200 and session.get("copilot_session_id") == chat_id:
        session.pop("copilot_session_id", None)
    response = jsonify(payload)
    return response if status == 200 else (response, status)


def mcp_server_service():
    service = COMPONENTS.get("bureau.mcp_servers")
    if service is None:
        service = McpServerService()
        COMPONENTS["bureau.mcp_servers"] = service
    return service


@route("/api/mcp-servers", methods=["GET", "POST"])
def mcp_servers():
    service = mcp_server_service()
    if request.method == "GET":
        result, status = service.list(get_db())
    else:
        result, status = service.create(
            get_db(), request.get_json(silent=True), validate_mcp_config,
        )
    return jsonify(result), status


@route("/api/mcp-servers/<server_id>", methods=["PUT", "DELETE"])
def edit_mcp_server(server_id):
    service = mcp_server_service()
    if request.method == "DELETE":
        result, status = service.delete(get_db(), server_id)
    else:
        result, status = service.update(
            get_db(), server_id, request.get_json(silent=True),
            validate_mcp_config,
        )
    return jsonify(result), status


@route("/api/chats/<chat_id>/mcp-servers", methods=["PUT"])
def update_chat_mcp(chat_id):
    result, status = mcp_server_service().update_chat_servers(
        get_db(), chat_id, request.get_json(silent=True),
    )
    return jsonify(result), status


@route("/api/chats/<chat_id>/tool-permissions", methods=["PUT"])
def update_chat_tools(chat_id):
    result, status = mcp_server_service().update_chat_tools(
        get_db(), chat_id, request.get_json(silent=True), valid_tool_permissions,
    )
    return jsonify(result), status


def skill_management_service():
    service = COMPONENTS.get("bureau.skills")
    if service is None:
        service = SkillManagementService(
            copilot_bin=lambda: COPILOT_BIN,
            run_process=lambda *args, **kwargs: subprocess.run(*args, **kwargs),
            logger=LOGGER,
        )
        COMPONENTS["bureau.skills"] = service
    return service


@route("/api/skills")
def skills():
    result, status = skill_management_service().list_skills_and_plugins()
    return jsonify(result), status


@route("/api/skills/add", methods=["POST"])
def add_skill():
    result, status = skill_management_service().add_skill(
        request.get_json(silent=True),
    )
    return jsonify(result), status


@route("/api/skills/remove", methods=["POST"])
def remove_skill():
    result, status = skill_management_service().remove_skill(
        request.get_json(silent=True),
    )
    return jsonify(result), status


@route("/api/skills/state", methods=["PUT"])
def update_skill_state():
    result, status = skill_management_service().update_state(
        request.get_json(silent=True),
    )
    return jsonify(result), status


def chat_submission_service():
    service = COMPONENTS.get("bureau.chat_submission")
    if service is None:
        validator = ChatSubmissionValidator()
        service = ChatSubmissionService(
            validator=validator,
            database_factory=get_db,
            valid_permissions=valid_permissions,
            valid_tool_permissions=valid_tool_permissions,
            chat_modes=CHAT_MODES,
            mode_permissions=CHAT_MODE_PERMISSIONS,
            save_attachments=save_attachments,
            prepare_attachments=prepare_attachments,
            cleanup_attachments=cleanup_job_files,
            valid_session_id=valid_session_id,
            session_state_dir=SESSION_STATE_DIR,
            copilot_providers=COPILOT_PROVIDERS,
            provider_enabled_error=(
                lambda db, provider: SETTINGS_SERVICE.provider_enabled_error(
                    db, provider,
                )
            ),
            provider_registry=lambda: PROVIDER_REGISTRY,
            provider_supports=provider_supports,
            image_types=IMAGE_TYPES,
            run_sdk_operation=lambda operation, timeout=30: (
                run_sdk_operation(operation, timeout)
            ),
            list_sdk_models=lambda: sdk_manager.list_models,
            build_chat_args=lambda *args, **kwargs: chat_args(*args, **kwargs),
            selected_mcp_servers=lambda db, chat_id: selected_mcp_servers(
                db, chat_id,
            ),
            start_chat_job=lambda *args, **kwargs: start_chat_job(
                *args, **kwargs,
            ),
            dispatch_copilot_stream=lambda *args, **kwargs: (
                dispatch_copilot_stream(*args, **kwargs)
            ),
            sse=sse,
            service_control=service_control_service,
            job_runtime=job_runtime_service,
            logger=LOGGER,
            current_directory=lambda: str(Path.cwd()),
            create_chat_id=lambda: str(uuid.uuid4()),
            awareness_file=SERVICE_DIRECTORY / "docs" / "awareness.md",
            badge_language=lambda db: LOCALE_SERVICE.translate(
                "service.badge.language", current_language(db),
            ),
        )
        COMPONENTS["bureau.chat_submission"] = service
    return service


@route("/api/chat/stream", methods=["POST"])
def chat_stream():
    data = request.form
    result = chat_submission_service().submit(
        data, request.files("files"), session.get("copilot_session_id"),
        lambda chat_id: session.__setitem__("copilot_session_id", chat_id),
    )
    if result.response is not None:
        return result.response
    if result.events is not None:
        response = EventStream(
            localize_sse_events(result.events, current_language()),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            background=BackgroundTask(result.on_close),
        )
        return response
    return jsonify(result.payload), result.status


def chat_plan_service():
    service = COMPONENTS.get("bureau.chat_plans")
    if service is None:
        service = ChatPlanService(
            provider_enabled_error=(
                lambda db, provider: SETTINGS_SERVICE.provider_enabled_error(
                    db, provider,
                )
            ),
            provider_registry=PROVIDER_REGISTRY,
            is_auto_model_response=(
                lambda db, chat_id, message_ts: is_auto_model_response(
                    db, chat_id, message_ts,
                )
            ),
            build_chat_args=lambda *args, **kwargs: chat_args(*args, **kwargs),
            selected_mcp_servers=lambda db, chat_id: selected_mcp_servers(
                db, chat_id,
            ),
            start_chat_job=lambda *args, **kwargs: start_chat_job(
                *args, **kwargs,
            ),
        )
        COMPONENTS["bureau.chat_plans"] = service
    return service


@route("/api/chat/plan/approve", methods=["POST"])
def approve_plan():
    result, status = chat_plan_service().approve(
        get_db(), request.get_json(silent=True),
        session.get("copilot_session_id"),
    )
    return result if status is None else (jsonify(result), status)


@route("/api/chat/plan/cancel", methods=["POST"])
def cancel_plan():
    return job_runtime_service().cancel_plan(
        session.get("copilot_session_id"),
    )


@route("/api/command", methods=["POST"])
def command():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return localized_api_error("command.invalid", 400)
    text = data.get("command")
    if not isinstance(text, str):
        return localized_api_error("command.invalid", 400)
    result, status = chat_command_service().execute(
        data, text, session.get("copilot_session_id"), get_db(),
    )
    if status == 200 and "cwd" in result:
        result["in_bureau"] = in_bureau_directory(result["cwd"])
    response = jsonify(result)
    return response if status == 200 else (response, status)


@route("/api/new-chat", methods=["POST"])
def new_chat():
    data = request.get_json(silent=True) or {}
    payload, status = chat_creation_service().create(data)
    if status != 200:
        return jsonify(payload), status
    session["copilot_session_id"] = payload["chat_id"]
    payload["in_bureau"] = in_bureau_directory(payload["cwd"])
    return jsonify(payload)


def submit_scheduled_message(data):
    """Submit outside a request: there is no session to update nor stream to return."""
    result = chat_submission_service().submit(data, [], None, lambda _chat_id: None)
    if result.response is None:
        return result.payload or {}, result.status
    response, status = (
        result.response if isinstance(result.response, tuple) else (result.response, 200)
    )
    return response.data if isinstance(response, ServicePayload) else response, status


SCHEDULED_TASKS = ScheduledTaskService(
    database_scope=DATABASE_SCOPE.open, get_db=get_db, provider_registry=PROVIDER_REGISTRY,
    create_chat=lambda data: chat_creation_service().create(data),
    submit=submit_scheduled_message, logger=LOGGER,
)


@route("/api/scheduled-tasks", methods=["GET", "POST"])
def scheduled_tasks():
    if request.method == "POST":
        payload, status = SCHEDULED_TASKS.save(request.get_json(silent=True))
    else:
        payload, status = SCHEDULED_TASKS.list_tasks()
    return jsonify(payload), status


@route("/api/scheduled-tasks/<task_id>", methods=["PUT", "DELETE"])
def scheduled_task(task_id):
    payload, status = (
        SCHEDULED_TASKS.delete(task_id) if request.method == "DELETE"
        else SCHEDULED_TASKS.save(request.get_json(silent=True), task_id)
    )
    return jsonify(payload), status


@route("/api/scheduled-tasks/<task_id>/enabled", methods=["PUT"])
def scheduled_task_enabled(task_id):
    data = request.get_json(silent=True)
    payload, status = SCHEDULED_TASKS.set_enabled(
        task_id, data.get("enabled") if isinstance(data, dict) else None,
    )
    return jsonify(payload), status


@route("/api/scheduled-tasks/<task_id>/run", methods=["POST"])
def run_scheduled_task(task_id):
    payload, status = SCHEDULED_TASKS.run_now(task_id)
    return jsonify(payload), status


for provider_id in PROVIDER_REGISTRY.ids():
    module = PROVIDER_REGISTRY.module(provider_id)
    if module:
        module.register_routes(route)

def allowed_routes(path):
    allowed = {}
    for pattern, methods in HTTP_ROUTES.values():
        if pattern.fullmatch(path):
            allowed.update(methods)
    return allowed


def serve_static(filename):
    if request.method not in {"GET", "HEAD"}:
        allowed = set(allowed_routes(request.path)) | {"GET", "HEAD", "OPTIONS"}
        return Response(status_code=200 if request.method == "OPTIONS" else 405, headers={
            "Allow": ", ".join(sorted(allowed)),
        })
    if filename == "manifest.webmanifest":
        language = current_language()
        manifest_path = STATIC_DIRECTORY / filename
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["description"] = LOCALE_SERVICE.translate(
            "manifest.description", language,
        )
        response = Response(
            json.dumps(manifest, ensure_ascii=False),
            media_type="application/manifest+json",
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["Vary"] = "Accept-Language, Cookie"
        return response
    try:
        path, info = STATIC_FILES.lookup_path(filename)
    except ValueError:
        info = None
    if not info or not S_ISREG(info.st_mode):
        return Response(status_code=404)
    return send_file(path)


class StaticEndpoint:
    async def __call__(self, scope, receive, send):
        response = await dispatch_request(Request(scope, receive), serve_static, "static")
        await response(scope, receive, send)


for router in ROUTERS.values():
    app.include_router(router)
app.router.routes.append(Route("/{filename:path}", StaticEndpoint(), name="static"))

