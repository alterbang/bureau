"""Management of VAPID keys and push notifications."""

import base64
import concurrent.futures
import json
import os
import re
import sqlite3
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid, VapidException
from pywebpush import WebPushException, webpush

from bureau.core.badge_command import is_badge_title
from bureau.core.service_result import (
    LocalizedError, LocalizedRuntimeError, LocalizedValueError, localized_message,
    resolve_localized_value,
)


class PushDeliveryError(LocalizedError, RuntimeError):
    def __init__(self, key, status=502):
        super().__init__(key)
        self.status = status


class PushHttpSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


class WebPushService:
    """Gestisce chiavi, iscrizioni e invio delle notifiche push."""

    def __init__(
        self, *, key_file, get_db, database_scope, logger, provider_registry,
        copilot_providers, read_native_chat, provider_supports,
        human_request_timeout, locale_service, webpush_sender=webpush,
        webpush_exception=WebPushException, request_exception=requests.RequestException,
        vapid_exception=VapidException, executor=None,
    ):
        self.key_file = Path(key_file)
        self.get_db = get_db
        self.database_scope = database_scope
        self.logger = logger
        self.provider_registry = provider_registry
        self.copilot_providers = set(copilot_providers)
        self.read_native_chat = read_native_chat
        self.provider_supports = provider_supports
        self.human_request_timeout = human_request_timeout
        self.locale_service = locale_service
        self.webpush_sender = webpush_sender
        self.webpush_exception = webpush_exception
        self.request_exception = request_exception
        self.vapid_exception = vapid_exception
        self.key_lock = threading.Lock()
        self.executor = (
            executor if executor is not None else
            concurrent.futures.ThreadPoolExecutor(
                max_workers=2, thread_name_prefix="bureau-push",
            )
        )

    @staticmethod
    def valid_endpoint(endpoint):
        if (not isinstance(endpoint, str) or not 1 <= len(endpoint) <= 2048
                or not re.fullmatch(r"[!-~]+", endpoint)):
            return False
        try:
            parsed = urlparse(endpoint)
            hostname = parsed.hostname
            allowed_host = (
                hostname in {"fcm.googleapis.com", "updates.push.services.mozilla.com"}
                or (hostname is not None and hostname.endswith(".push.apple.com"))
            )
            return bool(
                parsed.scheme == "https" and allowed_host and parsed.port in (None, 443)
                and not parsed.username and not parsed.password and parsed.path.startswith("/")
                and not parsed.fragment
            )
        except ValueError:
            return False

    @staticmethod
    def decode_key(value, length):
        if not isinstance(value, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]+={0,2}", value,
        ):
            return None
        try:
            decoded = base64.b64decode(
                value + "=" * (-len(value) % 4), altchars=b"-_", validate=True,
            )
        except ValueError:
            return None
        return decoded if len(decoded) == length else None

    @classmethod
    def validate_subscription(cls, subscription):
        if (not isinstance(subscription, dict)
                or not cls.valid_endpoint(subscription.get("endpoint"))):
            return None
        keys = subscription.get("keys")
        if not isinstance(keys, dict):
            return None
        public_key = cls.decode_key(keys.get("p256dh"), 65)
        auth = cls.decode_key(keys.get("auth"), 16)
        if public_key is None or auth is None:
            return None
        try:
            ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), public_key)
        except ValueError:
            return None
        return {
            "endpoint": subscription["endpoint"],
            "p256dh": keys["p256dh"],
            "auth": keys["auth"],
        }

    def public_key(self, create=False):
        with self.key_lock:
            if not self.key_file.is_file():
                if not create:
                    raise LocalizedRuntimeError("push.key.missing")
                if self.get_db().execute(
                    "SELECT 1 FROM push_subscriptions WHERE invalidated = 0 LIMIT 1"
                ).fetchone():
                    raise LocalizedRuntimeError("push.key.missingWithSubscriptions")
                self.key_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                self.key_file.parent.chmod(0o700)
                private_key = ec.generate_private_key(ec.SECP256R1())
                pem = private_key.private_bytes(
                    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                    serialization.NoEncryption(),
                )
                temporary = None
                try:
                    with tempfile.NamedTemporaryFile(
                        mode="wb", dir=self.key_file.parent, prefix=".vapid-", delete=False,
                    ) as output:
                        temporary = Path(output.name)
                        output.write(pem)
                    temporary.chmod(0o600)
                    os.replace(temporary, self.key_file)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
            self.key_file.chmod(0o600)
            key = serialization.load_pem_private_key(self.key_file.read_bytes(), password=None)
            if (not isinstance(key, ec.EllipticCurvePrivateKey)
                    or not isinstance(key.curve, ec.SECP256R1)):
                raise LocalizedValueError("push.key.invalid")
            public = key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint,
            )
            return base64.urlsafe_b64encode(public).rstrip(b"=").decode("ascii")

    def update_subscriptions(self, method, data, db):
        if not isinstance(data, dict):
            return localized_message("push.subscription.invalid"), 400
        if method == "DELETE":
            endpoints = data.get("endpoints")
            if (not isinstance(endpoints, list) or not 1 <= len(endpoints) <= 2
                    or any(not self.valid_endpoint(item) for item in endpoints)):
                return localized_message("push.subscription.invalid"), 400
            db.executemany(
                "DELETE FROM push_subscriptions WHERE endpoint = ?",
                [(endpoint,) for endpoint in endpoints],
            )
        else:
            subscription = self.validate_subscription(data.get("subscription"))
            previous = data.get("previous_endpoint")
            if (subscription is None
                    or (previous is not None and not self.valid_endpoint(previous))):
                return localized_message("push.subscription.invalidOrUnsupported"), 400
            self.public_key()
            now = time.time()
            saved = db.execute(
                "INSERT INTO push_subscriptions "
                "(endpoint, p256dh, auth, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(endpoint) DO UPDATE SET "
                "p256dh = excluded.p256dh, auth = excluded.auth, "
                "updated_at = excluded.updated_at "
                "WHERE push_subscriptions.invalidated = 0",
                (
                    subscription["endpoint"], subscription["p256dh"],
                    subscription["auth"], now, now,
                ),
            )
            if not saved.rowcount:
                db.rollback()
                return localized_message("push.error.subscriptionExpired"), 410
            if previous and previous != subscription["endpoint"]:
                db.execute(
                    "DELETE FROM push_subscriptions WHERE endpoint = ?", (previous,),
                )
        db.commit()
        return None

    def find_subscription(self, endpoint, db):
        if not self.valid_endpoint(endpoint):
            return None, localized_message("push.subscription.invalid"), 400
        subscription = db.execute(
            "SELECT endpoint, p256dh, auth, invalidated "
            "FROM push_subscriptions WHERE endpoint = ?", (endpoint,)
        ).fetchone()
        if not subscription:
            return None, localized_message("push.subscription.notRegistered"), 404
        if subscription["invalidated"]:
            return None, localized_message("push.error.subscriptionExpired"), 410
        return subscription, None, None

    def deliver_push(self, subscription, payload, ttl):
        info = {
            "endpoint": subscription["endpoint"],
            "keys": {"p256dh": subscription["p256dh"], "auth": subscription["auth"]},
        }
        try:
            private_key = serialization.load_pem_private_key(
                self.key_file.read_bytes(), password=None,
            )
            if (not isinstance(private_key, ec.EllipticCurvePrivateKey)
                    or not isinstance(private_key.curve, ec.SECP256R1)):
                raise ValueError("chiave push non valida")
            # py-vapid rejects HTTPS URIs with a path, even though they are valid VAPID contacts.
            vapid = Vapid(private_key=private_key, conf={"no-strict": True})
            with PushHttpSession() as http:
                self.webpush_sender(
                    subscription_info=info, data=json.dumps(payload, ensure_ascii=False),
                    vapid_private_key=vapid,
                    vapid_claims={"sub": "https://github.com/alterbang/bureau"},
                    ttl=ttl, timeout=10,
                    headers={"Urgency": "high" if payload["type"] == "question" else "normal"},
                    requests_session=http,
                )
        except self.webpush_exception as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status in (404, 410):
                db = self.get_db()
                db.execute(
                    "UPDATE push_subscriptions SET invalidated = 1 "
                    "WHERE endpoint = ? AND p256dh = ? AND auth = ?",
                    (subscription["endpoint"], subscription["p256dh"], subscription["auth"]),
                )
                db.commit()
                self.logger.error(
                    "Iscrizione push scaduta (HTTP %s), disattivata", status,
                )
                raise PushDeliveryError(
                    "push.error.subscriptionExpired", 410,
                ) from None
            self.logger.error(
                "Invio push non riuscito (HTTP %s)", status or "non disponibile",
            )
            raise PushDeliveryError("push.delivery.failed") from None
        except (
            self.request_exception, OSError, ValueError, self.vapid_exception,
        ) as exc:
            self.logger.error("Invio push non riuscito: %s", type(exc).__name__)
            raise PushDeliveryError("push.delivery.failed") from None

    @staticmethod
    def display_text(value, limit):
        if not isinstance(value, str):
            return ""
        text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", value).split())
        text = text.encode("utf-8", errors="replace").decode("utf-8")
        return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"

    def chat_title(self, db, chat_id, language):
        row = db.execute(
            "SELECT provider, title, working_directory FROM chats WHERE id = ?", (chat_id,)
        ).fetchone()
        if not row:
            self.logger.warning(
                "Metadati non disponibili per la notifica della chat %s", chat_id,
            )
            return ""
        provider, title, cwd = row["provider"], row["title"], row["working_directory"]
        try:
            if provider in self.copilot_providers:
                provider_module = self.provider_registry.module("copilot")
                native = (
                    provider_module.notification_metadata(chat_id)
                    if provider_module else
                    self.read_native_chat(chat_id, include_messages=False)
                )
                if native:
                    title, cwd = native["title"], cwd or native.get("cwd")
                else:
                    self.logger.warning(
                        "Titolo nativo non disponibile per la chat %s", chat_id,
                    )
            else:
                provider_module = self.provider_registry.module(provider)
                if provider_module is None:
                    raise RuntimeError("modulo provider non disponibile")
                metadata = getattr(provider_module, "notification_metadata", None)
                if metadata:
                    native = metadata(chat_id)
                    title, cwd = native["title"], native["cwd"]
                elif self.provider_supports(provider, "native_thread_metadata"):
                    native = provider_module.native_metadata(chat_id)
                    title, cwd = native["title"], cwd or native["cwd"]
        except (
            OSError, RuntimeError, TimeoutError, ValueError, ImportError,
            KeyError, TypeError,
        ) as exc:
            self.logger.warning(
                "Metadati nativi non disponibili per la notifica della chat %s (%s)",
                chat_id, type(exc).__name__,
            )
        if (self.provider_supports(provider, "working_directory")
                and isinstance(cwd, str) and cwd.strip()):
            cwd = cwd.strip()
            folder = next((part for part in reversed(re.split(r"[\\/]", cwd)) if part), cwd)
        else:
            definition = self.provider_registry.definition(provider)
            folder = (
                self.locale_service.translate(definition.label_key, language)
                if definition and definition.label_key and not self.provider_supports(
                    provider, "working_directory",
                ) else self.locale_service.translate("push.no_folder", language)
            )
        folder = self.display_text(folder, 80) or self.locale_service.translate(
            "push.no_folder", language,
        )
        if is_badge_title(title):
            title = self.locale_service.translate("chat.badge.title", language)
        title = self.display_text(title, 120) or self.locale_service.translate(
            "push.no_title", language,
        )
        return self.display_text(f"{folder} · {title}", 200)

    def notification_body(self, kind, preview, language):
        body_keys = {
            "question": ("push.question.body", "push.question.preview"),
            "done": ("push.done.body", "push.done.preview"),
            "error": ("push.error.body", "push.error.preview"),
            "cancelled": ("push.cancelled.body", "push.cancelled.preview"),
        }
        body_key, preview_key = body_keys[kind]
        if preview:
            return self.locale_service.translate(
                preview_key, language, {"preview": preview},
            )
        return self.locale_service.translate(body_key, language)

    def send_event(self, kind, chat_id, event_id):
        with self.database_scope():
            db = self.get_db()
            if kind == "question":
                current = db.execute(
                    "SELECT expires_at, payload FROM job_interactions "
                    "WHERE id = ? AND chat_id = ? AND status = 'pending'",
                    (event_id, chat_id),
                ).fetchone()
            else:
                current = db.execute(
                    "SELECT result FROM chat_jobs "
                    "WHERE id = ? AND chat_id = ? AND status = ?",
                    (event_id, chat_id, kind),
                ).fetchone()
            if not current:
                return
            subscriptions = db.execute(
                "SELECT endpoint, p256dh, auth FROM push_subscriptions "
                "WHERE invalidated = 0"
            ).fetchall()
            if not subscriptions:
                return
            language = self.locale_service.instance_language(db)
            payload = {"type": kind, "chat_id": chat_id, "event_id": event_id}
            title = self.chat_title(db, chat_id, language)
            if title:
                payload["title"] = title
            raw = current["payload"] if kind == "question" else current["result"]
            try:
                content = json.loads(raw) if raw else {}
                if not isinstance(content, dict):
                    raise ValueError("contenuto non valido")
            except (TypeError, ValueError):
                self.logger.warning(
                    "Contenuto non leggibile per la notifica dell'evento %s", event_id,
                )
                content = {}
            field = "question" if kind == "question" else "error" if kind == "error" else "reply"
            preview = content.get(field)
            if kind == "error" and isinstance(preview, dict) and set(preview) == {
                "$bureau_message", "parameters",
            }:
                preview = resolve_localized_value(
                    preview,
                    lambda key, parameters: self.locale_service.translate(
                        key, language, parameters,
                    ),
                )
            if kind == "error" and isinstance(content.get("error_key"), str):
                preview = self.locale_service.translate(
                    content["error_key"], language,
                    content.get("error_params", {}),
                )
            preview = self.display_text(preview, 240)
            payload["body"] = self.notification_body(kind, preview, language)
            for subscription in subscriptions:
                if kind == "question":
                    current = db.execute(
                        "SELECT expires_at FROM job_interactions "
                        "WHERE id = ? AND chat_id = ? AND status = 'pending'",
                        (event_id, chat_id),
                    ).fetchone()
                    ttl = (
                        min(self.human_request_timeout, int(current["expires_at"] - time.time()))
                        if current else 0
                    )
                    if ttl <= 0:
                        break
                else:
                    ttl = 86400
                try:
                    self.deliver_push(subscription, payload, ttl)
                except PushDeliveryError:
                    continue

    def _active_subscriptions(self, db):
        return db.execute(
            "SELECT endpoint, p256dh, auth FROM push_subscriptions WHERE invalidated = 0"
        ).fetchall()

    def schedule_message(self, chat_id, text):
        """Queue a message written by the agent; False when no device can receive it."""
        if not self._active_subscriptions(self.get_db()):
            return False
        self._submit(self.send_message, chat_id, str(uuid.uuid4()), text)
        return True

    def send_message(self, chat_id, event_id, text):
        with self.database_scope():
            db = self.get_db()
            payload = {
                "type": "message", "chat_id": chat_id, "event_id": event_id,
                "title": self.chat_title(db, chat_id, self.locale_service.instance_language(db)),
                "body": self.display_text(text, 240),
            }
            for subscription in self._active_subscriptions(db):
                try:
                    self.deliver_push(subscription, payload, 86400)
                except PushDeliveryError:
                    continue

    def schedule_event(self, kind, chat_id, event_id):
        try:
            if not self.get_db().execute(
                "SELECT 1 FROM push_subscriptions WHERE invalidated = 0 LIMIT 1"
            ).fetchone():
                return
            self._submit(self.send_event, kind, chat_id, event_id)
        except (sqlite3.Error, RuntimeError):
            self.logger.exception("Impossibile accodare la notifica push")

    def _submit(self, send, *arguments):
        future = self.executor.submit(send, *arguments)

        def log_failure(completed):
            try:
                completed.result()
            except Exception:
                self.logger.exception("Errore inatteso durante l'invio push")

        future.add_done_callback(log_failure)
