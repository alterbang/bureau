"""Safe reading of chat attachments and web_fetch images."""

import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from bureau.core.service_result import localized_message
from bureau.services.generated_images import GENERATED_NAME, MAX_BYTES, image_format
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

    def get_local_image(self, source):
        if not isinstance(source, str) or not source.startswith("file:///"):
            return self._error(localized_message("api.image.notFound"), 404)
        try:
            url = urlsplit(source)
            if url.scheme != "file" or url.netloc or url.query or url.fragment:
                return self._error(localized_message("api.image.notFound"), 404)
            name = unquote(url.path, errors="strict")
            if "\x00" in name or name.startswith(("//", "/\\")):
                return self._error(localized_message("api.image.notFound"), 404)
            if re.match(r"^/[A-Za-z]:/", name):
                name = name[1:]
            path = Path(name)
            if (
                not path.is_absolute()
                or path.resolve(strict=True) != path.absolute()
                or not path.is_file()
                or path.suffix.lower() not in self.image_types
            ):
                return self._error(localized_message("api.image.notFound"), 404)
            with path.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                return self._error(localized_message("api.image.unsupported"), 415)
            suffix = path.suffix.lower()
            if suffix == ".gif":
                valid = data.startswith((b"GIF87a", b"GIF89a")) and data.endswith(b";")
            elif suffix == ".avif":
                valid = len(data) >= 16 and data[4:8] == b"ftyp" and (
                    data[8:12] in (b"avif", b"avis")
                )
            else:
                valid = image_format(data) == {".jpg": "jpg", ".jpeg": "jpg"}.get(
                    suffix, suffix.removeprefix("."),
                )
            if not valid:
                return self._error(localized_message("api.image.unsupported"), 415)
            return {"content": data, "mimetype": self.image_types[suffix]}, 200
        except (ValueError, UnicodeDecodeError, FileNotFoundError, NotADirectoryError):
            return self._error(localized_message("api.image.notFound"), 404)
        except OSError as exc:
            self.logger.error("Impossibile leggere l'immagine locale: %s", exc)
            return self._error(localized_message("api.image.readFailed"), 500)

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
