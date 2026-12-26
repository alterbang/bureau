"""Secret, conversazioni e rinomina automatica Copilot Studio."""

import json
import re
from pathlib import Path

from cryptography.fernet import InvalidToken

from bureau.core.providers import DirectLineError, LocalizedDirectLineError
from bureau.core.service_result import LocalizedValueError, localized_message
from bureau.services.secret_storage import EncryptedSecretStore


class DirectLineService:
    def __init__(
        self, *, config, logger, provider_registry, copilot_providers,
        provider_supports, read_native_chat, write_session_name,
        ensure_chat_import, session_state_dir, get_db, studio_request, studio_token,
        studio_start, studio_stream, studio_prompt, request_runner,
        timeout, sse, async_host, run_db, locale_service,
    ):
        self.secret_file = Path(config.directline_secret_file)
        self.secret_store = EncryptedSecretStore(
            config.directline_dir, config.directline_key_file,
        )
        self.api_url = "https://europe.directline.botframework.com/v3/directline"
        self.logger = logger
        self.provider_registry = provider_registry
        self.copilot_providers = set(copilot_providers)
        self.provider_supports = provider_supports
        self.read_native_chat = read_native_chat
        self.write_session_name = write_session_name
        self.ensure_chat_import = ensure_chat_import
        self.session_state_dir = Path(session_state_dir)
        self.get_db = get_db
        self.studio_request = studio_request
        self.studio_token = studio_token
        self.studio_start = studio_start
        self.studio_stream = studio_stream
        self.studio_prompt = studio_prompt
        self.request_runner = request_runner
        self.timeout = timeout
        self.sse = sse
        self.async_host = async_host
        self.run_db = run_db
        self.locale_service = locale_service

    def configured(self):
        return self.secret_file.is_file()

    def store_secret(self, secret):
        self.secret_store.store(self.secret_file, secret)

    def delete_secret(self):
        self.secret_file.unlink(missing_ok=True)

    def update_settings(self, method, data, secure):
        if method == "GET":
            return {"configured": self.configured()}, 200
        if not secure:
            return {
                "error": localized_message("api.studio.secretHttpsRequired"),
            }, 400
        if method == "DELETE":
            self.delete_secret()
            return {"ok": True, "configured": False}, 200
        secret = data.get("secret") if isinstance(data, dict) else None
        if (
            not isinstance(secret, str)
            or not secret.strip()
            or len(secret) > 4096
        ):
            return {
                "error": localized_message("api.studio.invalidSecret"),
            }, 400
        try:
            self.store_secret(secret.strip())
        except (OSError, ValueError) as exc:
            self.logger.error(
                "Impossibile salvare il secret Direct Line: %s", exc,
            )
            return {
                "error": localized_message("api.studio.secretSaveFailed"),
            }, 500
        return {"ok": True, "configured": True}, 200

    def read_secret(self):
        try:
            return self.secret_store.read(self.secret_file, create=True)
        except FileNotFoundError as exc:
            raise LocalizedDirectLineError(
                "provider.studio.validation.secret",
            ) from exc
        except (OSError, ValueError, InvalidToken) as exc:
            self.logger.error("Configurazione secret Direct Line non leggibile")
            raise LocalizedDirectLineError(
                "provider.studio.error.secretUnreadable",
            ) from exc

    def request(self, path, method, token, body=None):
        return self.studio_request(
            path, method, token, body, api_url=self.api_url, logger=self.logger,
        )

    def conversation_token(self, db, chat_id):
        return self.studio_token(
            db, chat_id, cipher=self.secret_store.cipher,
            request=self.request_runner,
            read_secret=self.read_secret, start=self.start_conversation,
        )

    def start_conversation(self, db, chat_id, token):
        return self.studio_start(
            db, chat_id, token, request=self.request_runner,
            cipher=self.secret_store.cipher,
        )

    def stream_events(self, chat_id, prompt):
        return self.studio_stream(
            chat_id, prompt, run_db=self.run_db, cipher=self.secret_store.cipher,
            read_secret=self.read_secret, request=self.request_runner,
            timeout=self.timeout, sse=self.sse,
        )

    def stream(self, chat_id, prompt):
        iterator = self.stream_events(chat_id, prompt)
        try:
            while True:
                try:
                    yield self.async_host.run(iterator.__anext__, timeout=None)
                except StopAsyncIteration:
                    return
        finally:
            self.async_host.run(iterator.aclose, timeout=25)

    def prompt(self, prompt):
        return self.async_host.run(
            lambda: self.studio_prompt(
                prompt, read_secret=self.read_secret, request=self.request_runner,
                timeout=self.timeout,
            ),
            timeout=None,
        )

    @staticmethod
    def autoname_context(messages):
        selected = []
        remaining = 12000
        for message in reversed(messages):
            if remaining <= 32:
                break
            role = (
                message.get("role") if isinstance(message, dict)
                else message["role"]
            )
            if role not in {"user", "bot"}:
                continue
            content = (
                message.get("content") if isinstance(message, dict)
                else message["content"]
            )
            if not isinstance(content, str) or not content.strip():
                continue
            content = content.strip()[:remaining - 32]
            if content:
                selected.append({
                    "role": role,
                    "content": content,
                })
                remaining -= len(content) + 32
            if remaining <= 0 or len(selected) >= 24:
                break
        selected.reverse()
        if not selected:
            raise LocalizedValueError("command.autoname.emptyChat")
        return selected

    def autoname_prompt(self, messages, language):
        context = self.autoname_context(messages)
        return self.locale_service.translate(
            "service.autoname.prompt", language,
            {"conversation": json.dumps(context, ensure_ascii=False)},
        )

    @staticmethod
    def _normalize_generated_title(reply):
        if not isinstance(reply, str):
            return None
        title = next((line.strip() for line in reply.splitlines() if line.strip()), "")
        title = re.sub(r"^#{1,6}\s*", "", title)
        title = re.sub(r"^(?:[-*]\s+)", "", title)
        if len(title) >= 2 and title[0] == title[-1] and title[0] in {"'", '"', "`"}:
            title = title[1:-1].strip()
        return re.sub(r"\s+", " ", title).strip()

    @staticmethod
    def parse_autoname_title(reply, max_length=80):
        title = DirectLineService._normalize_generated_title(reply)
        if title is None:
            raise LocalizedValueError("command.autoname.invalidTitle")
        if (
            not title or len(title) > max_length
            or re.search(r"[\x00-\x1f\x7f]", title)
        ):
            raise LocalizedDirectLineError("command.autoname.invalidTitle")
        return title

    def autoname_messages(self, db, chat_id, provider):
        module = self.provider_registry.module(provider)
        if module:
            autoname_history = getattr(module, "autoname_messages", None)
            return autoname_history(chat_id) if autoname_history else module.history(chat_id)
        if provider in self.copilot_providers:
            chat = self.read_native_chat(chat_id)
        else:
            raise LocalizedValueError("command.autoname.unsupportedProvider")
        if chat is None:
            raise LookupError("chat non trovata o senza cronologia")
        return chat["messages"]

    def rename_autonamed_chat(self, db, chat_id, provider, title, native_chat=None):
        module = self.provider_registry.module(provider)
        if module and self.provider_supports(provider, "rename"):
            module.rename(chat_id, title)
            return
        if provider in self.copilot_providers:
            if not (self.session_state_dir / chat_id / "workspace.yaml").is_file():
                raise OSError("metadati della sessione Copilot non disponibili")
            self.write_session_name(chat_id, title, user_named=True)
            if native_chat is not None:
                self.ensure_chat_import(db, native_chat)
            db.commit()
            return
        raise LocalizedValueError("command.autoname.unsupportedProvider")

    def autoname(self, db, chat_id, provider, native_chat=None):
        messages = self.autoname_messages(db, chat_id, provider)
        language = self.locale_service.service_language(db)
        prompt = self.autoname_prompt(messages, language)
        runner = self._service_task_module(db, "autoname")
        title = self.parse_autoname_title(
            runner.prompt(prompt),
        )
        if provider in self.copilot_providers and native_chat is None:
            native_chat = self.read_native_chat(chat_id)
            if native_chat is None:
                raise LookupError("chat non trovata")
        self.rename_autonamed_chat(db, chat_id, provider, title, native_chat)
        db.execute("UPDATE chats SET pending_title = NULL WHERE id = ?", (chat_id,))
        db.commit()
        return title

    def generate_commit_message(self, prompt, db):
        runner = self._service_task_module(db, "commit_message")
        generated = runner.prompt(prompt)
        if isinstance(generated, str):
            fenced = re.fullmatch(
                r"\s*```(?:text)?[ \t]*\r?\n([^\r\n]+)\r?\n```[ \t]*\s*",
                generated,
            )
            if fenced:
                generated = fenced.group(1)
            elif generated.lstrip().startswith("```"):
                raise LocalizedDirectLineError("api.git.generatedCommitInvalid")
        title = self._normalize_generated_title(generated)
        if not title or re.search(r"[\x00-\x1f\x7f]", title):
            raise LocalizedDirectLineError("api.git.generatedCommitInvalid")
        if len(title) > 72:
            raise LocalizedDirectLineError(
                "api.git.generatedCommitTooLong", {"length": len(title)},
            )
        return title

    def generate_release_notes(self, prompt, db):
        return self._service_task_module(db, "commit_message").prompt(prompt)

    def _service_task_module(self, db, task):
        setting_key, capability = {
            "autoname": ("autoname_runner", "service_autoname"),
            "commit_message": (
                "commit_message_runner", "service_commit_message",
            ),
        }[task]
        row = db.execute(
            "SELECT value FROM bureau_settings WHERE key = ?", (setting_key,),
        ).fetchone()
        provider = row["value"] if row else None
        if not provider:
            raise RuntimeError(
                f"nessun provider assegnato al compito {task} nelle Impostazioni"
            )
        module = self.provider_registry.module(provider)
        if not module or not module.supports(capability):
            raise RuntimeError(
                f"il provider assegnato al compito {task} non è disponibile"
            )
        enabled = db.execute(
            "SELECT value FROM bureau_settings WHERE key = ?",
            (f"provider_enabled_{provider}",),
        ).fetchone()
        if enabled and enabled["value"] == "0":
            raise RuntimeError(
                f"il provider assegnato al compito {task} è disattivato"
            )
        if enabled and enabled["value"] != "1":
            raise RuntimeError(
                f"impostazione del provider assegnato al compito {task} non valida"
            )
        return module
