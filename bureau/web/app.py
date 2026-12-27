"""Factory ASGI e inizializzazione dell'applicazione Bureau."""

import asyncio
import importlib.util
import logging
import sys
import uuid
from contextlib import asynccontextmanager, closing
from pathlib import Path

import anyio
from fastapi import FastAPI
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request

from bureau.core.async_host import AsyncHost
from bureau.core.config import Config
from bureau.core.db import connect_db
from bureau.core.migrations import (
    apply_migrations, migrate_schema_1, migrate_schema_2, migrate_schema_3,
    migrate_schema_4, migrate_schema_5, migrate_schema_6, migrate_schema_7,
    migrate_schema_8, migrate_schema_9, migrate_schema_10,
)
from bureau.web.http import as_response
from providers.registry import BUILTIN_PROVIDERS


RUNTIME_FILE = Path(__file__).with_name("runtime.py")
SERVICE_DIRECTORY = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger("bureau.web.runtime")


def initialize_runtime(config, app, host):
    config.config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    apply_migrations(
        config.db_path,
        [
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
    with closing(connect_db(config.db_path)) as db:
        settings = {
            row["key"]: row["value"]
            for row in db.execute(
                "SELECT key, value FROM bureau_settings "
                "WHERE key LIKE 'provider_enabled_%'"
            )
        }
    active_provider_ids = tuple(
        provider.id
        for provider in BUILTIN_PROVIDERS
        if (
            (SERVICE_DIRECTORY / "providers" / provider.id).is_dir()
            and settings.get(f"provider_enabled_{provider.id}", "1") == "1"
        )
    )
    module_name = f"bureau.web._runtime_{uuid.uuid4().hex}"
    spec = importlib.util.spec_from_file_location(module_name, RUNTIME_FILE)
    if spec is None or spec.loader is None:
        raise RuntimeError("impossibile caricare il runtime Bureau")
    runtime = importlib.util.module_from_spec(spec)
    runtime._BUREAU_CONFIG = config
    runtime._BUREAU_APP = app
    runtime._BUREAU_ASYNC_HOST = host
    runtime._BUREAU_ACTIVE_PROVIDER_IDS = active_provider_ids
    sys.modules[module_name] = runtime
    try:
        spec.loader.exec_module(runtime)
        runtime.migrate_database()
        with runtime.DATABASE_SCOPE.open():
            runtime.apply_log_level(runtime.load_log_level())
        return runtime
    except BaseException:
        if hasattr(runtime, "shutdown_runtime"):
            runtime.shutdown_runtime()
        raise
    finally:
        sys.modules.pop(module_name, None)


class BureauSessionMiddleware:
    def __init__(self, app):
        self.app = app
        self.runtime = None
        self.session_app = None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        runtime = scope["app"].state.runtime
        if self.runtime is not runtime:
            self.session_app = SessionMiddleware(
                self.dispatch, secret_key=runtime.SESSION_SECRET,
                session_cookie="session", max_age=30 * 24 * 60 * 60,
                https_only=True, same_site="lax",
            )
            self.runtime = runtime
        await self.session_app(scope, receive, send)

    async def dispatch(self, scope, receive, send):
        request = Request(scope, receive=receive)
        runtime = scope["app"].state.runtime

        async def log_start(message):
            if message["type"] == "http.response.start":
                status = message["status"]
                runtime.ACCESS_LOGGER.log(
                    logging.ERROR if status >= 400 else logging.INFO,
                    "%s %s %s %s", request.client.host if request.client else "",
                    request.method, request.url.path + (
                        f"?{request.url.query}" if request.url.query else ""
                    ), status,
                )
            await send(message)

        failure = runtime.authorize(request)
        if failure is not None:
            endpoint = runtime.allowed_routes(request.url.path).get(request.method)
            def read_language():
                with runtime.DATABASE_SCOPE.open():
                    return runtime.current_language(
                        runtime.get_db(),
                        request.headers.get("accept-language", ""),
                    )

            language = await anyio.to_thread.run_sync(read_language)
            response = as_response(
                failure,
                endpoint,
                translate_error=lambda key, parameters: (
                    runtime.LOCALE_SERVICE.translate(
                        key, language, parameters,
                    )
                ),
            )
            await response(scope, receive, log_start)
            return
        await self.app(scope, receive, log_start)


def create_app(config: Config) -> FastAPI:
    """Build the app without accessing the user profile before lifespan."""

    @asynccontextmanager
    async def lifespan(app):
        host = AsyncHost.from_running_loop()
        runtime = None
        route_count = len(app.router.routes)
        app.state.services = {}
        app.state.request_workers = set()
        try:
            runtime = await anyio.to_thread.run_sync(initialize_runtime, config, app, host)
            app.state.runtime = runtime
            app.state.close_event_streams = runtime.JOB_EVENT_HUB.close
            runtime.SCHEDULED_TASKS.start()
            yield
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    if app.state.request_workers:
                        await asyncio.gather(*app.state.request_workers, return_exceptions=True)
                    if runtime is not None:
                        await runtime.SCHEDULED_TASKS.stop()
                        await anyio.to_thread.run_sync(runtime.shutdown_runtime)
                    else:
                        await anyio.to_thread.run_sync(host.close)
                finally:
                    del app.router.routes[route_count:]

    app = FastAPI(
        lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
        redirect_slashes=False,
    )
    app.state.config = config
    app.add_middleware(BureauSessionMiddleware)
    return app
