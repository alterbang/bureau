"""Immutable configuration for the Bureau service."""

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping

DEFAULT_TLS_PORT = 7891


def parse_https_port(value: object) -> int:
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value):
        value = int(value)
    if type(value) is not int or not 1 <= value <= 65535:
        raise ValueError("HTTPS port must be an integer from 1 to 65535")
    return value


def _read_tls_port(config_dir: Path) -> int:
    path = config_dir / "bureau_tls_port"
    try:
        return parse_https_port(path.read_text(encoding="ascii").rstrip("\n"))
    except FileNotFoundError:
        return DEFAULT_TLS_PORT
    except (OSError, ValueError) as error:
        raise ValueError(f"Invalid HTTPS port configuration at {path}: {error}") from error


def _find_windows_codex_cli() -> str | None:
    try:
        import winreg
    except ImportError:
        return None

    packages_path = (
        r"Software\Classes\Local Settings\Software\Microsoft\Windows"
        r"\CurrentVersion\AppModel\Repository\Packages"
    )
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, packages_path) as packages:
            package_count = winreg.QueryInfoKey(packages)[0]
            installations = []
            for index in range(package_count):
                package_name = winreg.EnumKey(packages, index)
                if not package_name.startswith("OpenAI.Codex_"):
                    continue
                try:
                    with winreg.OpenKey(packages, package_name) as package:
                        package_root = winreg.QueryValueEx(
                            package, "PackageRootFolder",
                        )[0]
                except FileNotFoundError:
                    continue

                cli = Path(package_root) / "app" / "resources" / "codex.exe"
                if cli.is_file():
                    version = package_name[len("OpenAI.Codex_"):].split("_", 1)[0]
                    installations.append(
                        (tuple(int(part) for part in version.split(".")), cli)
                    )
    except FileNotFoundError:
        return None

    if not installations:
        return None
    return str(max(installations, key=lambda installation: installation[0])[1])


@dataclass(frozen=True, slots=True)
class Config:
    home: Path
    config_dir: Path
    copilot_dir: Path
    session_state_dir: Path
    secret_file: Path
    auth_file: Path
    db_path: Path
    search_index_path: Path
    tls_dir: Path
    tls_ca_cert: Path
    directline_dir: Path
    directline_key_file: Path
    directline_secret_file: Path
    chat_transfer_secret_dir: Path
    chat_transfer_key_file: Path
    chat_transfer_secret_file: Path
    push_key_file: Path
    upload_dir: Path
    tls_port: int
    tls_cert_file: str | None
    tls_key_file: str | None
    chat_transfer_token: str = field(repr=False)
    chat_transfer_max_transcript_size: int
    chat_transfer_max_request_size: int
    copilot_bin: str
    claude_bin: str | None
    claude_projects_dir: Path
    codex_bin: str
    codex_home: Path
    antigravity_bin: str
    antigravity_dir: Path
    environment: Mapping[str, str] = field(repr=False)

    @classmethod
    def from_environment(
        cls,
        environ: Mapping[str, str] | None = None,
        *,
        platform_name: str | None = None,
        home: Path | None = None,
        which: Callable[[str], str | None] | None = None,
    ) -> "Config":
        environ = os.environ if environ is None else environ
        environment = MappingProxyType(dict(environ))
        environ = environment
        platform_name = sys.platform if platform_name is None else platform_name
        home = Path.home() if home is None else Path(home)
        which = shutil.which if which is None else which

        copilot_dir = home / ".copilot"
        if platform_name == "win32":
            if not environ.get("LOCALAPPDATA"):
                raise RuntimeError(
                    "LOCALAPPDATA non impostata: impossibile trovare i dati Bureau"
                )
            config_dir = Path(environ["LOCALAPPDATA"]) / "Bureau"
        else:
            config_dir = home / ".bureau"

        codex_bin = environ.get("CODEX_BIN") or which("codex")
        if not codex_bin:
            if platform_name == "win32":
                codex_bin = _find_windows_codex_cli() or str(
                    home / "AppData" / "Local" / "Programs" / "OpenAI"
                    / "Codex" / "bin" / "codex.exe"
                )
            else:
                local_codex = home / ".local" / "bin" / "codex"
                codex_bin = str(local_codex) if local_codex.is_file() else "codex"

        return cls(
            home=home,
            config_dir=config_dir,
            copilot_dir=copilot_dir,
            session_state_dir=copilot_dir / "session-state",
            secret_file=config_dir / "bureau_secret",
            auth_file=config_dir / "bureau_auth",
            db_path=config_dir / "bureau.db",
            search_index_path=config_dir / "searchindex.db",
            tls_dir=config_dir / "bureau_tls",
            tls_ca_cert=config_dir / "bureau_tls" / "ca.crt",
            directline_dir=config_dir / "bureau_directline",
            directline_key_file=config_dir / "bureau_directline" / "key",
            directline_secret_file=config_dir / "bureau_directline" / "secret.enc",
            chat_transfer_secret_dir=config_dir / "bureau_chat_transfer",
            chat_transfer_key_file=config_dir / "bureau_chat_transfer" / "key",
            chat_transfer_secret_file=config_dir / "bureau_chat_transfer" / "token.enc",
            push_key_file=config_dir / "bureau_push" / "vapid.pem",
            upload_dir=config_dir / "bureau_uploads",
            tls_port=_read_tls_port(config_dir),
            tls_cert_file=environ.get("BUREAU_TLS_CERT") or None,
            tls_key_file=environ.get("BUREAU_TLS_KEY") or None,
            chat_transfer_token=environ.get("BUREAU_TRANSFER_TOKEN", ""),
            chat_transfer_max_transcript_size=50 * 1024 * 1024,
            chat_transfer_max_request_size=51 * 1024 * 1024,
            copilot_bin=(
                environ.get("COPILOT_BIN") or which("copilot")
                or "/home/linuxbrew/.linuxbrew/bin/copilot"
            ),
            claude_bin=environ.get("CLAUDE_BIN") or None,
            claude_projects_dir=Path(
                environ.get("CLAUDE_CONFIG_DIR") or home / ".claude"
            ) / "projects",
            codex_bin=codex_bin,
            codex_home=Path(environ.get("CODEX_HOME") or home / ".codex"),
            antigravity_bin=(
                environ.get("ANTIGRAVITY_BIN") or which("agy")
                or str(home / ".local" / "bin" / "agy")
            ),
            antigravity_dir=Path(
                environ.get("ANTIGRAVITY_DIR")
                or home / ".gemini" / "antigravity-cli"
            ),
            environment=environment,
        )
