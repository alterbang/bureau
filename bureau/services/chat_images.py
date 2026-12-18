"""Safe reading of chat attachments and web_fetch images."""

import re
from pathlib import Path

from bureau.core.service_result import localized_message
from bureau.services.generated_images import GENERATED_NAME
from web_fetch_images import WebFetchImages


class ChatImageService:
    def __init__(
        self, *, session_state_dir, valid_session_id, image_types, generated_images,
        run_sdk_operation, chat_copilot_operations, logger,
    ):
        self.session_state_dir = Path(session_state_dir)
        self.valid_session_id = valid_session_id
        self.image_types = image_types
        self.generated_images = generated_images
        self.run_sdk_operation = run_sdk_operation
        self.chat_copilot_operations = chat_copilot_operations
        self.logger = logger

    @staticmethod
    def _error(message, status):
        return {"error": message}, status

    def _web_fetch_image(self, chat_id, digest):
        if not (self.session_state_dir / chat_id).is_dir():
            return None
        images = WebFetchImages(chat_id)
        manager = self.chat_copilot_operations(chat_id)
        events = self.run_sdk_operation(
            lambda: manager.get_session_events(chat_id),
            timeout=60,
        )
        for event in events:
            if not event.agent_id and event.type.value in {
                "user.message", "tool.execution_start", "tool.execution_complete",
            }:
                images.observe(event.type.value, event.data.to_dict())
        return images.assets.get(digest)

    def get_image(self, chat_id, filename):
        if not self.valid_session_id(chat_id):
            return self._error(localized_message("api.chat.invalidSession"), 400)
        try:
            if GENERATED_NAME.fullmatch(filename):
                path = self.generated_images.path(chat_id, filename)
                if not path or not path.is_file():
                    return self._error(localized_message("api.image.notFound"), 404)
                return {"path": path, "mimetype": self.image_types[path.suffix],
                        "download": filename}, 200
            session_dir = (self.session_state_dir / chat_id).resolve()
            image_dir = (session_dir / "files").resolve()
            image_path = (image_dir / filename).resolve()
            derived = re.fullmatch(r"web-fetch-([a-f0-9]{64})\.svg", filename)
            if (
                derived
                and session_dir == self.session_state_dir.resolve() / chat_id
            ):
                content = self._web_fetch_image(chat_id, derived[1])
                if content is None:
                    return self._error(localized_message("api.image.notFound"), 404)
                return {
                    "content": content,
                    "mimetype": "image/svg+xml",
                }, 200
            if (
                session_dir != self.session_state_dir.resolve() / chat_id
                or image_dir != session_dir / "files"
                or not image_path.is_relative_to(image_dir)
                or not image_path.is_file()
            ):
                return self._error(localized_message("api.image.notFound"), 404)
            content_type = self.image_types.get(image_path.suffix.lower())
            if not content_type:
                return self._error(localized_message("api.image.unsupported"), 415)
            return {
                "path": image_path,
                "mimetype": content_type,
            }, 200
        except (
            OSError, RuntimeError, TimeoutError, ImportError,
            UnicodeDecodeError,
        ) as exc:
            self.logger.error("Impossibile leggere l'immagine: %s", exc)
            return self._error(localized_message("api.image.readFailed"), 500)
