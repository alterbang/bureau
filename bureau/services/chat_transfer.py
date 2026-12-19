"""Trasferimento cifrato di cronologie chat tra istanze Bureau."""

import base64
import gzip
import hmac
import io
import ipaddress
import json
import re
import sqlite3
import ssl
import urllib.error
import urllib.request
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from cryptography.fernet import InvalidToken

from bureau.core.config import DEFAULT_TLS_PORT
from bureau.core.service_result import LocalizedError, localized_message
from bureau.services.secret_storage import EncryptedSecretStore


class ChatTransferTooLarge(ValueError):
    def __init__(self, limit):
        self.limit = limit
        super().__init__(limit)


class NoChatTransferRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request_, response, code, message, headers, new_url):
        return None


class ChatTransferService:
    def __init__(
        self, *, config, logger, provider_registry, copilot_providers,
        provider_supports, valid_session_id, running_chat_job,
        chat_working_directory, get_db, translate,
    ):
        self.config_dir = Path(config.config_dir)
        self.secret_file = Path(config.chat_transfer_secret_file)
        self.secret_store = EncryptedSecretStore(
            config.chat_transfer_secret_dir, config.chat_transfer_key_file,
        )
        self.token_env = config.chat_transfer_token
        self.max_transcript_size = config.chat_transfer_max_transcript_size
        self.max_request_size = config.chat_transfer_max_request_size
        self.logger = logger
        self.translate = translate
        self.provider_registry = provider_registry
        self.copilot_providers = set(copilot_providers)
        self.provider_supports = provider_supports
        self.valid_session_id = valid_session_id
        self.running_chat_job = running_chat_job
        self.chat_working_directory = chat_working_directory
        self.get_db = get_db

    def read_token(self):
        if self.secret_file.is_file():
            try:
                return self.secret_store.read(
                    self.secret_file, create=False, encoding="ascii",
                )
            except (OSError, UnicodeDecodeError, InvalidToken, ValueError) as exc:
                self.logger.exception("Token trasferimento chat non leggibile")
                raise RuntimeError(
                    "configurazione token trasferimento non leggibile"
                ) from exc
        return self.token_env

    def token_ready(self):
        try:
            token = self.read_token()
        except RuntimeError:
            return False
        return (
            isinstance(token, str) and len(token) >= 32 and token.isascii()
            and not any(character.isspace() for character in token)
        )

    def authorized(self, headers):
        try:
            token = self.read_token()
        except RuntimeError:
            return False
        if (not isinstance(token, str) or len(token) < 32 or not token.isascii()
                or any(character.isspace() for character in token)):
            return False
        authorization = headers.get("Authorization", "")
        if not authorization.startswith("Bearer "):
            return False
        return hmac.compare_digest(authorization[7:], token)

    def token_info(self):
        source = (
            "settings" if self.secret_file.is_file()
            else "environment" if self.token_env
            else None
        )
        return {"token_configured": self.token_ready(), "token_source": source}

    def reveal_token(self):
        try:
            token = self.read_token()
        except RuntimeError:
            return {
                "error": localized_message("api.transfer.tokenUnreadable"),
            }, 500
        if token:
            return {"token": token}, 200
        return {
            "error": localized_message("api.transfer.tokenNotConfigured"),
        }, 404

    def store_token(self, token):
        if token:
            self.secret_store.store(
                self.secret_file, token, encoding="ascii",
            )

    def delete_token(self):
        self.secret_file.unlink(missing_ok=True)

    def update_token_settings(self, method, data, secure):
        if method == "GET":
            return self.token_info(), 200
        if not secure:
            return {
                "error": localized_message("api.transfer.httpsRequired"),
            }, 400
        if method == "DELETE":
            try:
                self.delete_token()
            except OSError:
                self.logger.exception(
                    "Impossibile rimuovere il token di trasferimento",
                )
                return {
                    "error": localized_message("api.transfer.tokenRemoveFailed"),
                }, 500
            return {
                "ok": True,
                "token_configured": self.token_ready(),
            }, 200
        if not isinstance(data, dict) or set(data) != {"token"}:
            return {
                "error": localized_message("api.transfer.invalidConfiguration"),
            }, 400
        token = data["token"]
        if not isinstance(token, str):
            return {"error": localized_message("api.transfer.invalidToken")}, 400
        token = token.strip()
        if token and (
            len(token) < 32 or not token.isascii()
            or any(character.isspace() for character in token)
        ):
            return {
                "error": localized_message("api.transfer.invalidTokenFormat"),
            }, 400
        try:
            self.store_token(token)
        except (OSError, ValueError):
            self.logger.exception(
                "Impossibile salvare le impostazioni di trasferimento",
            )
            return {
                "error": localized_message("api.transfer.tokenSaveFailed"),
            }, 500
        return {"ok": True, **self.token_info()}, 200

    @staticmethod
    def normalize_host(value):
        if not isinstance(value, str):
            raise ValueError("hostname non valido")
        host = value.strip()
        if (not host or len(host) > 253 or any(
                character.isspace() or character in "/\\?#@%" or ord(character) < 32
                for character in host)):
            raise ValueError("inserisci solo il nome host, senza schema o porta")
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            try:
                parsed = urlparse(f"//{host}")
                hostname = parsed.hostname
                port = parsed.port
            except ValueError as exc:
                raise ValueError("hostname non valido") from exc
            if (not hostname or port is not None or parsed.path or parsed.query
                    or parsed.fragment or host.endswith(":")):
                raise ValueError("inserisci solo il nome host, senza schema o porta")
            try:
                hostname = hostname.rstrip(".").encode("idna").decode("ascii").lower()
            except UnicodeError as exc:
                raise ValueError("hostname non valido") from exc
            labels = hostname.split(".")
            if (not hostname or len(hostname) > 253
                    or any(not re.fullmatch(
                        r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label,
                    ) for label in labels)
                    or all(label.isdigit() for label in labels)):
                raise ValueError("hostname non valido")
            return hostname
        if address.version == 6:
            return f"[{address.compressed}]"
        return address.compressed

    @classmethod
    def normalize_source_host(cls, value):
        host = cls.normalize_host(value)
        if len(host) > 248 or not re.fullmatch(r"[a-z0-9.-]+", host):
            raise ValueError("hostname mittente non valido")
        return host

    def transfer_directory(self, source_host):
        root = self.config_dir.resolve(strict=True)
        directory = root / f"bureau@{source_host}"
        if directory.is_symlink():
            raise ValueError("la directory di trasferimento non può essere un collegamento")
        directory.mkdir(mode=0o700, exist_ok=True)
        if not directory.is_dir() or directory.resolve(strict=True).parent != root:
            raise ValueError("directory di trasferimento non valida")
        return directory

    def validate_transcript(self, provider, transcript, directory=None):
        if not transcript or len(transcript) > self.max_transcript_size:
            raise ValueError("dimensione della cronologia non valida")
        provider_id = self.provider_registry.canonical_id(provider)
        module = self.provider_registry.module(provider_id)
        if module is None or not self.provider_supports(provider_id, "transfer"):
            raise ValueError("modulo di trasferimento provider non disponibile")
        validate = getattr(module, "validate_transfer_transcript", None)
        if not callable(validate):
            raise ValueError("validazione della cronologia non supportata")
        transcript = validate(transcript)
        rewrite = getattr(module, "rewrite_transfer_transcript", None)
        return (
            rewrite(transcript, directory)
            if rewrite and directory is not None else transcript
        )

    def receive_transfer(self, provider, chat_id, title, transcript, directory, db):
        created_path = None
        created_at = datetime.now(timezone.utc)
        provider_id = self.provider_registry.canonical_id(provider)
        module = self.provider_registry.module(provider_id)
        try:
            if module is None:
                raise ValueError("modulo di trasferimento provider non disponibile")
            created_path = module.receive_transfer(
                chat_id, title, transcript, directory, created_at,
            )
            db.execute(
                """INSERT INTO chats (id, title, created_at, provider, working_directory, permissions, mode)
                   VALUES (?, ?, ?, ?, ?, '["all"]', 'agent')""",
                (chat_id, title, created_at.isoformat(), module.provider_id, str(directory)),
            )
            db.execute(
                "INSERT INTO bureau_settings (key, value) VALUES ('chat_transfer_revision', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (uuid.uuid4().hex,),
            )
            db.commit()
        except BaseException:
            db.rollback()
            if created_path is not None and module is not None:
                try:
                    module.rollback_transfer_import(created_path)
                except (OSError, RuntimeError, ValueError, ImportError):
                    self.logger.exception("Impossibile rimuovere la chat trasferita incompleta")
            raise

    def receive_request(self, *, secure, mimetype, content_length, metadata, body,
                        headers):
        if not secure:
            return {"error": localized_message("api.transfer.httpsRequired")}, 426
        if not self.authorized(headers):
            return {"error": localized_message("api.transfer.senderUnauthorized")}, 401
        if mimetype != "application/gzip":
            return {
                "error": localized_message("api.transfer.formatUnsupported"),
            }, 415
        if content_length is not None and content_length > self.max_request_size:
            return {
                "error": localized_message(
                    "api.transfer.historyTooLarge",
                    {"limit": self._format_size(self.max_request_size)},
                ),
            }, 413
        if not metadata or len(metadata) > 4096:
            return {"error": localized_message("api.transfer.invalidMetadata")}, 400
        try:
            decoded_metadata = base64.b64decode(
                metadata, altchars=b"-_", validate=True,
            )
            data = json.loads(decoded_metadata)
        except (UnicodeDecodeError, ValueError):
            return {"error": localized_message("api.transfer.invalidMetadata")}, 400
        if not isinstance(data, dict) or set(data) != {
                "version", "provider", "chat_id", "title", "source_host"}:
            return {"error": localized_message("api.transfer.invalidRequest")}, 400
        provider, chat_id = data["provider"], data["chat_id"]
        if (type(data["version"]) is not int or data["version"] != 3
                or not isinstance(provider, str)):
            return {"error": localized_message("api.transfer.runnerUnsupported")}, 409
        provider_id = self.provider_registry.canonical_id(provider)
        if not self.provider_supports(provider_id, "transfer"):
            return {"error": localized_message("api.transfer.runnerUnsupported")}, 409
        if self.provider_registry.module(provider_id) is None:
            return {
                "error": localized_message("api.chat.providerUnavailable"),
            }, 503
        try:
            source_host = self.normalize_source_host(data["source_host"])
        except ValueError:
            return {"error": localized_message("api.transfer.invalidSourceHost")}, 400
        if not self.valid_session_id(chat_id):
            return {"error": localized_message("api.transfer.invalidChatId")}, 400
        raw_title = data["title"]
        if not isinstance(raw_title, str):
            return {"error": localized_message("api.transfer.invalidTitle")}, 400
        title = re.sub(r"\s+", " ", raw_title).strip()
        title = "".join(character for character in title if ord(character) >= 32)[:120]
        if not title:
            title = "Chat trasferita"
        try:
            raw_body = body(self.max_request_size + 1)
            if len(raw_body) > self.max_request_size:
                return {
                    "error": localized_message(
                        "api.transfer.historyTooLarge",
                        {"limit": self._format_size(self.max_request_size)},
                    ),
                }, 413
            with gzip.GzipFile(fileobj=io.BytesIO(raw_body), mode="rb") as compressed:
                transcript = compressed.read(self.max_transcript_size + 1)
            if len(transcript) > self.max_transcript_size:
                return {"error": localized_message(
                    "api.transfer.decompressedHistoryTooLarge",
                    {"limit": self._format_size(self.max_transcript_size)},
                )}, 413
            self.validate_transcript(provider, transcript)
        except (OSError, EOFError, ValueError, UnicodeDecodeError, zlib.error):
            return {"error": localized_message("api.transfer.invalidHistory")}, 400
        db = self.get_db()
        if db.execute("SELECT 1 FROM chats WHERE id = ?", (chat_id,)).fetchone():
            return {"error": localized_message("api.transfer.chatAlreadyExists")}, 409
        try:
            directory = self.transfer_directory(source_host)
        except (OSError, RuntimeError, ValueError) as exc:
            self.logger.error("Directory trasferimento chat non disponibile: %s", exc)
            return {
                "error": localized_message("api.transfer.receiveDirectoryUnavailable"),
            }, 503
        try:
            self.receive_transfer(provider, chat_id, title, transcript, directory, db)
        except FileExistsError:
            return {"error": localized_message("api.transfer.chatAlreadyExists")}, 409
        except (OSError, RuntimeError, ValueError, sqlite3.Error, ImportError):
            self.logger.exception("Impossibile importare la chat trasferita %s", chat_id)
            return {
                "error": localized_message("api.transfer.importFailed"),
            }, 503
        return {"chat_id": chat_id, "title": title, "provider": provider}, 201

    @staticmethod
    def connection_opener():
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=context),
            NoChatTransferRedirect(),
        )

    def send_request(self, host, payload, transcript, *, port=DEFAULT_TLS_PORT):
        url = f"https://{host}:{port}/api/chat-transfers"
        metadata = base64.urlsafe_b64encode(
            json.dumps(payload).encode("utf-8"),
        ).decode("ascii")
        body = gzip.compress(transcript, mtime=0)
        if len(body) > self.max_request_size:
            raise ChatTransferTooLarge(self.max_request_size)
        token = self.read_token()
        request_ = urllib.request.Request(
            url, data=body, method="POST",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/gzip",
                "X-Bureau-Transfer-Metadata": metadata,
            },
        )
        with self.connection_opener().open(request_, timeout=60) as response:
            raw_response = response.read(64 * 1024 + 1)
            if len(raw_response) > 64 * 1024:
                raise ValueError("risposta del Bureau destinatario troppo grande")
            result = json.loads(raw_response)
            if (response.status != 201 or not isinstance(result, dict)
                    or result.get("chat_id") != payload["chat_id"]):
                raise ValueError("risposta del Bureau destinatario non valida")
            return result

    def remove_staging(self, provider, staging_id, source_directory):
        provider_id = self.provider_registry.canonical_id(provider)
        module = self.provider_registry.module(provider_id)
        if module is None:
            raise RuntimeError("modulo di trasferimento provider non disponibile")
        module.remove_transfer_staging(staging_id, source_directory)

    def revision(self, db):
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = 'chat_transfer_revision'"
        ).fetchone()
        return row["value"] if row else ""

    def receive_test(self, *, secure, headers):
        if not secure:
            return {"error": localized_message("api.transfer.httpsRequired")}, 426
        if not self.authorized(headers):
            return {"error": localized_message("api.transfer.senderUnauthorized")}, 401
        return {"protocol": 3}, 200

    def test_connection(self, host, source_host, *, port=DEFAULT_TLS_PORT):
        try:
            self.normalize_source_host(source_host)
        except ValueError:
            return {"error": localized_message("api.transfer.invalidHost")}, 400
        if not self.token_ready():
            return {
                "error": localized_message("api.transfer.tokenNotConfigured"),
            }, 503
        try:
            request_ = urllib.request.Request(
                f"https://{host}:{port}/api/chat-transfers/test",
                data=b"", method="POST",
                headers={
                    "Accept": "application/json",
                    "Authorization": f"Bearer {self.read_token()}",
                },
            )
            with self.connection_opener().open(request_, timeout=10) as response:
                raw_response = response.read(64 * 1024 + 1)
                if len(raw_response) > 64 * 1024:
                    raise ValueError("risposta troppo grande")
                result = json.loads(raw_response)
                if (response.status != 200 or not isinstance(result, dict)
                        or result.get("protocol") != 3):
                    raise ValueError("protocollo di trasferimento non compatibile")
        except urllib.error.HTTPError as exc:
            if exc.code in {401, 403}:
                return {
                    "error": localized_message("api.transfer.test.authRejected"),
                }, 401
            if exc.code in {404, 405}:
                return {
                    "error": localized_message("api.transfer.test.unavailable"),
                }, 409
            self.logger.warning("Test trasferimento verso %s: HTTP %s", host, exc.code)
            return {
                "error": localized_message(
                    "api.transfer.test.httpRejected", {"status": exc.code},
                ),
            }, 502
        except RuntimeError:
            return {
                "error": localized_message("api.transfer.tokenUnreadable"),
            }, 500
        except (OSError, ValueError, urllib.error.URLError) as exc:
            self.logger.warning("Test trasferimento verso %s non riuscito: %s", host, exc)
            if isinstance(exc, (ValueError, UnicodeDecodeError)):
                return {
                    "error": localized_message("api.transfer.test.invalidResponse"),
                }, 502
            return {
                "error": localized_message("api.transfer.test.unreachable"),
            }, 502
        return {"ok": True}, 200

    def prepare_and_send_chat(self, db, chat_id, host, source_host, *,
                              port=DEFAULT_TLS_PORT, send_request=None, remove_staging=None):
        send_request = self.send_request if send_request is None else send_request
        remove_staging = self.remove_staging if remove_staging is None else remove_staging
        chat = db.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
        if not chat or not self.valid_session_id(chat_id):
            return {"error": localized_message("api.chat.notFound")}, 404
        provider = chat["provider"]
        provider_id = self.provider_registry.canonical_id(provider)
        provider_module = self.provider_registry.module(provider_id)
        if not self.provider_supports(provider_id, "transfer"):
            return {
                "error": localized_message("api.transfer.unsupportedProvider"),
            }, 409
        if provider_module is None:
            return {
                "error": localized_message("api.chat.providerUnavailable"),
            }, 503
        if (self.running_chat_job(chat_id)
                or provider_module.is_busy(chat_id)):
            return {
                "error": localized_message("api.transfer.waitForJob"),
            }, 409

        try:
            source_cwd, native_title = provider_module.copy_details(
                chat_id, self.chat_working_directory(db, chat_id),
            )
        except (OSError, RuntimeError, TimeoutError, ValueError, ImportError) as exc:
            self.logger.exception("Impossibile leggere la sessione provider %s", chat_id)
            return {
                "error": exc.message if isinstance(exc, LocalizedError)
                else str(exc) or localized_message(
                    "api.transfer.sessionReadFailed",
                ),
            }, getattr(exc, "status_code", None) or 503
        try:
            source_directory = Path(source_cwd).expanduser().resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            return {
                "error": localized_message("api.transfer.chatDirectoryUnavailable"),
            }, 409
        if not source_directory.is_dir():
            return {
                "error": localized_message("api.transfer.chatDirectoryUnavailable"),
            }, 409
        title = re.sub(r"\s+", " ", native_title or "").strip()[:120]
        title = title or self.translate(db, "api.chat.untitled")

        staging_id = None
        result = None
        transfer_error = None
        transfer_started = False
        try:
            staging_id = provider_module.transfer_session(
                chat_id, source_directory, title,
            )
            if not self.valid_session_id(staging_id) or staging_id == chat_id:
                raise ValueError("ID della copia temporanea non valido")
            transcript_path = provider_module.transfer_transcript_path(staging_id)
            if transcript_path is None or not transcript_path.is_file():
                raise FileNotFoundError("cronologia della copia temporanea non trovata")
            if transcript_path.stat().st_size > self.max_transcript_size:
                raise ChatTransferTooLarge(self.max_transcript_size)
            transcript = transcript_path.read_bytes()
            if len(transcript) > self.max_transcript_size:
                raise ChatTransferTooLarge(self.max_transcript_size)
            wire_provider = "cli" if provider in self.copilot_providers else provider
            self.validate_transcript(wire_provider, transcript)
            payload = {
                "version": 3,
                "provider": wire_provider,
                "chat_id": staging_id,
                "title": title,
                "source_host": source_host,
            }
            transfer_started = True
            result = send_request(host, payload, transcript, port=port)
        except urllib.error.HTTPError as exc:
            if not transfer_started:
                self.logger.exception("Preparazione della chat %s non riuscita", chat_id)
                transfer_error = (
                    503, "api.transfer.prepareFailed", {},
                )
            elif exc.code in {401, 403}:
                transfer_error = (
                    401, "api.transfer.destinationUnauthorized", {},
                )
            elif exc.code in {400, 409, 413}:
                transfer_error = (
                    exc.code, "api.transfer.destinationRejected", {},
                )
            else:
                transfer_error = (502, "api.transfer.destinationFailed", {})
        except ChatTransferTooLarge as exc:
            transfer_error = (
                413, "api.transfer.historyTooLarge",
                {"limit": self._format_size(exc.limit)},
            )
        except (OSError, RuntimeError, TimeoutError, ValueError, ImportError,
                urllib.error.URLError, json.JSONDecodeError) as exc:
            self.logger.exception(
                "Invio della chat %s al Bureau %s non riuscito", chat_id, host,
            )
            if not transfer_started:
                transfer_error = (
                503, "api.transfer.prepareFailed", {},
                )
            else:
                transfer_error = (
                502, "api.transfer.deliveryUnconfirmed", {},
                )

        cleanup_warning = None
        if self.valid_session_id(staging_id) and staging_id != chat_id:
            try:
                remove_staging(provider, staging_id, source_directory)
            except (OSError, RuntimeError, TimeoutError, ValueError, ImportError):
                self.logger.exception(
                    "Impossibile rimuovere la copia temporanea %s", staging_id,
                )
                cleanup_warning = localized_message(
                    "api.transfer.stagingCleanupFailed",
                )
        if transfer_error:
            status, message_key, parameters = transfer_error
            error = localized_message(message_key, parameters)
            if cleanup_warning:
                error = localized_message(
                    "api.transfer.errorWithCleanup",
                    {"error": error, "warning": cleanup_warning},
                )
            return {"error": error}, status
        response = {"ok": True, "title": title, "chat_id": result["chat_id"]}
        if cleanup_warning:
            response["warning"] = localized_message(
                "api.transfer.completedWithCleanup",
                {"warning": cleanup_warning},
            )
        return response, 200

    @staticmethod
    def _format_size(size):
        for unit, divisor in (("MiB", 1024 * 1024), ("KiB", 1024)):
            if size >= divisor and size % divisor == 0:
                return f"{size // divisor} {unit}"
        return f"{size} B"
