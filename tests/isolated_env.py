import atexit
import os
from dataclasses import replace
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from starlette.testclient import TestClient

from bureau.core.config import Config
from bureau.web.app import create_app

ORIGINAL_HOME = Path.home()
# Su Windows TEMP può contenere nomi brevi 8.3 (RUNNER~1) mentre il backend
# confronta percorsi risolti: i test usano la forma lunga, come il backend.
TEMP_ROOT = Path(tempfile.gettempdir()).resolve()
for name in ("TEMP", "TMP", "TMPDIR"):
    os.environ[name] = str(TEMP_ROOT)
tempfile.tempdir = str(TEMP_ROOT)
TEMP_HOME = Path(tempfile.mkdtemp(prefix="bureau-tests-")).resolve()
os.environ["HOME"] = str(TEMP_HOME)
os.environ["USERPROFILE"] = str(TEMP_HOME)
os.environ["LOCALAPPDATA"] = str(TEMP_HOME / "LocalAppData")

for name in (
    "CLAUDE_CONFIG_DIR",
    "CODEX_HOME",
    "ANTIGRAVITY_DIR",
    "BUREAU_TLS_CERT",
    "BUREAU_TLS_KEY",
    "BUREAU_TRANSFER_DIRECTORY",
    "BUREAU_TRANSFER_TOKEN",
    "BUREAU_SUPERVISOR_PID",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "ANTHROPIC_API_KEY",
):
    os.environ.pop(name, None)

missing_bins = TEMP_HOME / "missing-bins"
for name in ("COPILOT_BIN", "CLAUDE_BIN", "CODEX_BIN", "ANTIGRAVITY_BIN"):
    os.environ[name] = str(missing_bins / name.lower())

# Tests replace the Copilot client, so its CLI must look installed; the
# placeholder is not executable and can never start a real runtime.
placeholder_bins = TEMP_HOME / "placeholder-bins"
placeholder_bins.mkdir()
(placeholder_bins / "copilot").touch(mode=0o600)
os.environ["COPILOT_BIN"] = str(placeholder_bins / "copilot")


TEST_PASSWORD = "bureau-test-password"
BASE_URL = "https://bureau.example"
REQUEST_HEADERS = {"X-Bureau-Request": "1", "Accept-Encoding": "identity"}


def create_test_app(
    *, home=None, environ=None, password=None, config=None, **config_overrides,
):
    if config is None and environ is None and home is not None:
        environ = {
            **os.environ,
            "HOME": str(home),
            "USERPROFILE": str(home),
            "LOCALAPPDATA": str(Path(home) / "LocalAppData"),
        }
    if config is None:
        config = Config.from_environment(
            environ=environ,
            home=Path(home) if home is not None else None,
        )
    if config_overrides:
        config = replace(config, **config_overrides)
    if password is not None or not config.auth_file.exists():
        from werkzeug.security import generate_password_hash

        config.config_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        config.auth_file.write_text(
            generate_password_hash(password or TEST_PASSWORD, method="pbkdf2:sha256:1000"),
            encoding="utf-8",
        )
    return create_app(config)


def create_test_backend(owner, **config):
    app = create_test_app(**config)
    primary = TestClient(app, base_url=BASE_URL, follow_redirects=False)
    enter = owner.enterClassContext if isinstance(owner, type) else owner.enterContext
    enter(primary)
    app.state.test_portal = primary.portal
    return app.state.runtime


def test_client(backend, *, base_url=BASE_URL, address="testclient"):
    client = TestClient(
        backend.app, base_url=base_url, headers=REQUEST_HEADERS,
        client=(address, 50000), follow_redirects=False,
    )
    client.portal = backend.app.state.test_portal
    return client


def login(client, *, base_url=None):
    url = f"{base_url or client.base_url}/api/login"
    response = client.post(url, json={"password": TEST_PASSWORD})
    if response.status_code != 200:
        raise AssertionError(f"Accesso di prova non riuscito: {response.text}")


def select_chat(client, chat_id):
    runtime = client.app.state.runtime
    with patch.object(runtime.chat_history_service(), "messages", return_value=([], 200)):
        response = client.get(f"/api/chats/{chat_id}")
        if response.status_code != 200:
            raise AssertionError(f"Selezione della chat non riuscita: {response.text}")


def create_test_http_server(*, password="http-test-password", server_tls=None, **config):
    from http_support import HttpTestServer

    app = create_test_app(password=password, **config)
    return HttpTestServer(app, tls_dir=server_tls).start(password)


atexit.register(shutil.rmtree, TEMP_HOME, ignore_errors=True)
